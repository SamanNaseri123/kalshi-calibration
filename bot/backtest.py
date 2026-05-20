"""
Backtest engine for the crypto undervaluation bot.

Walks each market's hourly candles in chronological order, fires the
StrategyConfig entry rule on the first qualifying row, holds to settlement,
and records P&L net of Kalshi taker fees and configurable slippage.

One position per market max (no re-entry after exit).

Usage:
    from pathlib import Path
    from bot.backtest import run_backtest, BacktestConfig
    from bot.strategy import StrategyConfig

    csvs = sorted(Path("kalshi_data/Crypto").glob("*.csv"))
    trades = run_backtest(csvs, StrategyConfig(), BacktestConfig())
    print(trades.head())
    print(f"Net P&L: ${trades['net_pnl'].sum():.2f}")
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Optional

import pandas as pd

from bot.data import MarketData, load_for_backtest
from bot.datasource import CSVDataSource, DataSource, MarketView
from bot.fees import trading_fee, fee_rate_for_ticker
from bot.strategy import StrategyConfig, should_enter


@dataclass
class BacktestConfig:
    """Knobs that aren't part of the strategy rule itself."""
    position_size: int = 100        # contracts per trade
    slippage_dollars: float = 0.01  # added to candle mean to model crossing the spread
    maker: bool = False             # taker fees by default — matches "fill at mean + slippage"
    min_total_volume: float = 200.0 # reject markets with thin lifetime liquidity
    min_rows: int = 10              # need enough candles to assign deciles meaningfully
    use_effective_end: bool = True  # True: decile fraction uses last candle ts (matches calibration plot).
                                    # False: uses scheduled expiration_time (live-equivalent).
                                    # Crypto markets often resolve early, so scheduled-end deciles
                                    # never reach late values for early-resolving markets.


@dataclass
class Trade:
    ticker: str
    category: str
    entry_ts: float
    entry_price: float        # candle_mean + slippage, capped at 0.99
    contracts: int
    fee: float                # entry fee in dollars
    cost: float               # contracts * entry_price + fee
    outcome: int              # 0 or 1
    settlement: float         # contracts * outcome (YES pays $1 each)
    settlement_ts: float      # when capital is returned (= effective end of market)
    hold_seconds: float       # settlement_ts - entry_ts
    gross_pnl: float          # settlement - contracts * entry_price
    net_pnl: float            # settlement - cost
    return_pct: float         # net_pnl / cost  (per-trade ROI, not annualized)
    # Diagnostics
    decile_at_entry: int
    rows_in_market: int
    market_lifetime_hours: float


# ---------------------------------------------------------------------------
# Per-market backtest
# ---------------------------------------------------------------------------

def backtest_market(market, strategy: StrategyConfig,
                    config: BacktestConfig) -> Optional[Trade]:
    """Run the strategy on one market (MarketData or MarketView). Returns Trade or None."""
    if market.total_volume < config.min_total_volume:
        return None
    if len(market.rows) < config.min_rows:
        return None

    rate = fee_rate_for_ticker(market.ticker)

    # Pick which "end" to use for decile fractions. See BacktestConfig.use_effective_end.
    if config.use_effective_end and market.effective_end_ts is not None:
        end_ts = market.effective_end_ts
    else:
        end_ts = market.scheduled_end_ts

    for row in market.rows.itertuples(index=False):
        ts, mean_price, _vol = float(row.ts), float(row.price), float(row.vol)

        # Adjusted entry price = mean + slippage (taker crosses the spread).
        # The rule itself is checked on the *adjusted* price so we never
        # "enter" on a paper price we couldn't actually fill at.
        entry_price = mean_price + config.slippage_dollars
        if entry_price >= 1.0:
            continue  # can't buy a contract at $1+

        if not should_enter(ts, entry_price, market.start_ts, end_ts, strategy):
            continue

        # --- We have an entry ---
        n = config.position_size
        fee = trading_fee(n, entry_price, maker=config.maker, taker_rate=rate)
        cost = n * entry_price + fee
        settlement = n * float(market.outcome)  # YES pays $1, NO pays $0
        gross_pnl = settlement - n * entry_price
        net_pnl = settlement - cost
        return_pct = net_pnl / cost if cost > 0 else 0.0

        # Diagnostic decile (re-uses strategy's wall-clock logic implicitly)
        from bot.strategy import current_decile
        decile = current_decile(ts, market.start_ts, end_ts, strategy.n_deciles)

        lifetime_hours = (end_ts - market.start_ts) / 3600.0
        hold_seconds = market.effective_end_ts - ts

        return Trade(
            ticker=market.ticker,
            category=market.category,
            entry_ts=ts,
            entry_price=entry_price,
            contracts=n,
            fee=fee,
            cost=cost,
            outcome=market.outcome,
            settlement=settlement,
            settlement_ts=market.effective_end_ts,
            hold_seconds=hold_seconds,
            gross_pnl=gross_pnl,
            net_pnl=net_pnl,
            return_pct=return_pct,
            decile_at_entry=decile,
            rows_in_market=len(market.rows),
            market_lifetime_hours=lifetime_hours,
        )

    return None  # no row in this market triggered the rule


# ---------------------------------------------------------------------------
# Cross-market driver
# ---------------------------------------------------------------------------

def run_backtest(source,
                 strategy: StrategyConfig = None,
                 config: BacktestConfig = None,
                 verbose: bool = False) -> pd.DataFrame:
    """Run the backtest. Returns trades as DataFrame.

    `source` may be either:
      - a DataSource (e.g. CSVDataSource) — preferred
      - an iterable of CSV Paths — backwards-compat shortcut

    Strategy + fee + sizing code is unchanged; only the iteration over
    markets is abstracted. Markets that fail to load OR fail the
    backtest-config filters (min_total_volume, min_rows) OR never
    trigger the rule are silently skipped — the count is reported when
    `verbose=True`.
    """
    strategy = strategy or StrategyConfig()
    config = config or BacktestConfig()

    # Backwards compat: a bare list/tuple of Paths gets wrapped so we can
    # count load failures separately. Anything else is treated as a
    # DataSource (any iterable of MarketView objects).
    skipped_load = 0
    if isinstance(source, (list, tuple)) and source and isinstance(source[0], Path):
        paths = list(source)
        def _iter():
            nonlocal skipped_load
            for p in paths:
                m = load_for_backtest(p)
                if m is None:
                    skipped_load += 1
                    continue
                yield MarketView.from_market_data(m)
        market_iter = _iter()
        total_inputs = len(paths)
    else:
        market_iter = iter(source)
        total_inputs = None  # unknown for general DataSources

    trades = []
    loaded = 0
    no_trade = 0

    for market in market_iter:
        loaded += 1
        trade = backtest_market(market, strategy, config)
        if trade is None:
            no_trade += 1
            continue
        trades.append(trade)

    if verbose:
        if total_inputs is not None:
            print(f"  Loaded:    {loaded}")
            print(f"  Skipped:   {skipped_load}  (load failed / bad outcome)")
        else:
            print(f"  Yielded:   {loaded}  (markets emitted by data source)")
        print(f"  No trade:  {no_trade}     (rule never fired or filtered out)")
        print(f"  Trades:    {len(trades)}")

    if not trades:
        return pd.DataFrame()

    return pd.DataFrame([t.__dict__ for t in trades])


# ---------------------------------------------------------------------------
# Smoke test: run on a small slice of Crypto and print one trade's math
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    SCRIPT_DIR = Path(__file__).resolve().parent.parent
    crypto_dir = SCRIPT_DIR / "kalshi_data" / "Crypto"
    csvs = sorted(crypto_dir.glob("*.csv"))[:5]

    print(f"Running backtest on {len(csvs)} Crypto CSVs...")
    print(f"Files: {[p.name for p in csvs]}\n")

    trades = run_backtest(csvs, verbose=True)

    if trades.empty:
        print("\nNo trades fired on this slice.")
    else:
        print("\nTrades:")
        print(trades[['ticker', 'entry_price', 'contracts', 'fee',
                      'outcome', 'net_pnl', 'decile_at_entry']].to_string(index=False))
        print(f"\nTotal net P&L: ${trades['net_pnl'].sum():.2f}")

        # Manual sanity check on the first trade
        t = trades.iloc[0]
        print("\nSanity check on first trade:")
        print(f"  ticker:      {t['ticker']}")
        print(f"  entry_price: ${t['entry_price']:.4f}")
        print(f"  contracts:   {t['contracts']}")
        print(f"  fee:         ${t['fee']:.2f}  "
              f"(expect ceil(0.07*{t['contracts']}*{t['entry_price']:.4f}*"
              f"{1-t['entry_price']:.4f}) = "
              f"${trading_fee(t['contracts'], t['entry_price']):.2f})")
        print(f"  cost:        ${t['cost']:.2f}  "
              f"(= {t['contracts']} * {t['entry_price']:.4f} + {t['fee']:.2f})")
        print(f"  outcome:     {t['outcome']}")
        print(f"  settlement:  ${t['settlement']:.2f}  "
              f"(= {t['contracts']} * {t['outcome']})")
        print(f"  net P&L:     ${t['net_pnl']:.2f}  "
              f"(= {t['settlement']:.2f} - {t['cost']:.2f})")
