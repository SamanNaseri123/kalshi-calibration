"""
Stateful paper-trading core.

Takes ticks from any data source, applies the strategy rule, and logs
"virtual trades" to a CSV. Never places real orders. One paper trade
per market max — re-runs of the loop don't double-enter as long as the
log file is preserved.

Reused by run_live.py (REST polling), run_live.py --mock (testing), and
any future WebSocket adapter.
"""

import csv
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional, Set

from bot.fees import fee_rate_for_ticker, trading_fee
from bot.strategy import StrategyConfig, current_decile, should_enter


@dataclass
class Tick:
    """One observation arriving at the trader."""
    ts: float
    price: float
    volume: float = 0.0


@dataclass
class LiveMarket:
    """Live-known market metadata (no outcome, no effective end)."""
    ticker: str
    category: str
    start_ts: float
    scheduled_end_ts: float


@dataclass
class LivePaperTrader:
    """Stateful trader. Call on_tick() per data event.

    Live cannot use effective-end deciles (we don't know when trading
    will actually stop). The strategy fires later in live than in backtest
    for early-resolving markets — see [crypto-undervaluation-bot.md] for
    the full divergence note.
    """
    strategy: StrategyConfig
    log_path: Path
    position_size: int = 100
    slippage_dollars: float = 0.01
    maker: bool = False
    entered: Set[str] = field(default_factory=set)

    def __post_init__(self) -> None:
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        # Append-only log; write header if new
        if not self.log_path.exists() or self.log_path.stat().st_size == 0:
            with self.log_path.open("w", newline="", encoding="utf-8") as f:
                csv.writer(f).writerow([
                    "entry_ts", "ticker", "category", "decile_at_entry",
                    "mean_price", "entry_price", "contracts", "fee", "cost",
                    "scheduled_end_ts", "note",
                ])
        else:
            # Pre-populate `entered` from existing log so reruns don't
            # double-trade markets we've already paper-entered.
            with self.log_path.open("r", encoding="utf-8") as f:
                reader = csv.DictReader(f)
                for row in reader:
                    self.entered.add(row["ticker"])

    def on_tick(self, market: LiveMarket, tick: Tick) -> Optional[dict]:
        """Evaluate the rule on this tick. Returns the logged trade dict
        if one fired, else None."""
        if market.ticker in self.entered:
            return None

        entry_price = tick.price + self.slippage_dollars
        if entry_price >= 1.0 or entry_price <= 0.0:
            return None

        if not should_enter(tick.ts, entry_price,
                            market.start_ts, market.scheduled_end_ts,
                            self.strategy):
            return None

        # Fire — log a virtual trade
        decile = current_decile(tick.ts, market.start_ts, market.scheduled_end_ts,
                                self.strategy.n_deciles)
        rate = fee_rate_for_ticker(market.ticker)
        fee = trading_fee(self.position_size, entry_price,
                          maker=self.maker, taker_rate=rate)
        cost = self.position_size * entry_price + fee

        record = {
            "entry_ts": tick.ts,
            "ticker": market.ticker,
            "category": market.category,
            "decile_at_entry": decile,
            "mean_price": tick.price,
            "entry_price": entry_price,
            "contracts": self.position_size,
            "fee": fee,
            "cost": cost,
            "scheduled_end_ts": market.scheduled_end_ts,
            "note": "paper",
        }
        with self.log_path.open("a", newline="", encoding="utf-8") as f:
            csv.writer(f).writerow([record[k] for k in [
                "entry_ts", "ticker", "category", "decile_at_entry",
                "mean_price", "entry_price", "contracts", "fee", "cost",
                "scheduled_end_ts", "note",
            ]])

        self.entered.add(market.ticker)
        return record
