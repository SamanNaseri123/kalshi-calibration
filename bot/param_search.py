"""
Parameter search on the training set.

Grid over (price_min, price_max, decile_min). Position size is fixed at 100
contracts — it doesn't change the per-trade *edge*, only absolute dollar P&L
and the small fee-rounding penalty at very low position sizes.

Selection rule:
    1. Filter out combos with n_trades < MIN_TRADES (avoid flukes).
    2. Among the rest, pick the highest net P&L on the training set.
    Per-trade Sharpe is reported but not used as a hard threshold —
    binary settlement makes it inherently low (typically 0.0-0.2),
    so a "Sharpe >= 0.5" filter would reject every real strategy.

Outputs:
    bot/results/param_search.csv      full grid
    bot/results/param_search_top.csv  ranked, n_trades >= MIN_TRADES
    Picked params printed to stdout.

Usage:
    py -m bot.param_search
"""

import itertools
from pathlib import Path
from typing import Dict, List

import pandas as pd

from bot.backtest import BacktestConfig, run_backtest
from bot.split import KALSHI_DIR, load_split
from bot.strategy import StrategyConfig


# --- Grid (60 raw combos, ~50 valid after price_min < price_max filter) ---
PRICE_MIN_GRID  = [0.20, 0.25, 0.30, 0.35, 0.40]
PRICE_MAX_GRID  = [0.85, 0.90, 0.95, 1.00]
DECILE_MIN_GRID = [6, 7, 8]
POSITION_SIZE   = 100
SLIPPAGE        = 0.01

MIN_TRADES = 20  # reject combos that fired so few trades they're statistically meaningless

RESULTS_DIR  = KALSHI_DIR / "bot" / "results"
FULL_CSV     = RESULTS_DIR / "param_search.csv"
TOP_CSV      = RESULTS_DIR / "param_search_top.csv"
PICKED_JSON  = RESULTS_DIR / "picked_params.json"


SECONDS_PER_YEAR = 365.25 * 24 * 3600


def metrics(trades: pd.DataFrame) -> Dict[str, float]:
    """Summary stats for a trades DataFrame.

    Annualized return is "money-weighted" with a conservative assumption:
    capital_invested = sum of all per-trade costs (treats trades as
    sequential — no capital re-use). For a strategy whose trades may
    overlap in time, this is a lower bound on the achievable annualized
    return. The formula:
        annualized = (1 + total_net / total_cost) ^ (year / span_seconds) - 1
    where span = (latest settlement) - (earliest entry).
    """
    if trades.empty:
        return {
            'n_trades': 0, 'net_pnl': 0.0, 'gross_pnl': 0.0, 'fees': 0.0,
            'win_rate': 0.0, 'mean_pnl': 0.0, 'std_pnl': 0.0,
            'sharpe_per_trade': 0.0, 'max_drawdown': 0.0,
            'total_cost': 0.0, 'roi_total': 0.0,
            'span_days': 0.0, 'annualized_return': 0.0,
            'avg_hold_days': 0.0,
        }
    pnl = trades['net_pnl']
    cumulative = pnl.cumsum()
    drawdown = cumulative - cumulative.cummax()
    std = float(pnl.std()) if len(pnl) > 1 else 0.0

    total_cost = float(trades['cost'].sum())
    total_net  = float(pnl.sum())
    roi_total  = total_net / total_cost if total_cost > 0 else 0.0

    span_seconds = float(trades['settlement_ts'].max() - trades['entry_ts'].min())
    if span_seconds > 0 and total_cost > 0:
        # Compound annualized formula. Floor at -0.999 so we don't take
        # the root of a negative number when total_net < -total_cost
        # (which would mean losing more than we deployed — impossible
        # since net_pnl >= -cost per trade, but defensive).
        growth = max(1.0 + roi_total, 0.001)
        annualized = growth ** (SECONDS_PER_YEAR / span_seconds) - 1.0
    else:
        annualized = 0.0

    return {
        'n_trades':          len(trades),
        'net_pnl':           total_net,
        'gross_pnl':         float(trades['gross_pnl'].sum()),
        'fees':              float(trades['fee'].sum()),
        'win_rate':          float((trades['outcome'] == 1).mean()),
        'mean_pnl':          float(pnl.mean()),
        'std_pnl':           std,
        'sharpe_per_trade':  float(pnl.mean() / std) if std > 0 else 0.0,
        'max_drawdown':      float(drawdown.min()),
        'total_cost':        total_cost,
        'roi_total':         roi_total,
        'span_days':         span_seconds / 86400.0,
        'annualized_return': annualized,
        'avg_hold_days':     float(trades['hold_seconds'].mean() / 86400.0),
    }


def grid_search(train_paths: List[Path],
                position_size: int = POSITION_SIZE,
                slippage: float = SLIPPAGE) -> pd.DataFrame:
    grid = list(itertools.product(PRICE_MIN_GRID, PRICE_MAX_GRID, DECILE_MIN_GRID))
    print(f"Testing {len(grid)} configs on {len(train_paths)} markets")
    print(f"  price_min  in {PRICE_MIN_GRID}")
    print(f"  price_max  in {PRICE_MAX_GRID}")
    print(f"  decile_min in {DECILE_MIN_GRID}")
    print(f"  position_size = {position_size},  slippage = ${slippage:.2f}\n")

    results = []
    for i, (pmin, pmax, dmin) in enumerate(grid, 1):
        if pmin >= pmax:
            continue
        strat = StrategyConfig(price_min=pmin, price_max=pmax, decile_min=dmin)
        bt    = BacktestConfig(position_size=position_size, slippage_dollars=slippage)
        trades = run_backtest(train_paths, strategy=strat, config=bt)

        m = metrics(trades)
        m.update({'price_min': pmin, 'price_max': pmax, 'decile_min': dmin})
        results.append(m)

        print(f"  [{i:2d}/{len(grid)}]  pmin={pmin:.2f}  pmax={pmax:.2f}  dmin={dmin}  "
              f"trades={m['n_trades']:3d}  net=${m['net_pnl']:+9.2f}  "
              f"win={m['win_rate']:.1%}  sharpe={m['sharpe_per_trade']:+.3f}")

    return pd.DataFrame(results)


def pick_best(results: pd.DataFrame, min_trades: int = MIN_TRADES) -> Dict:
    eligible = results[results['n_trades'] >= min_trades]
    if eligible.empty:
        print(f"\n[!] No combos have >= {min_trades} trades on the train set.")
        print(f"    Falling back to the highest-trade-count combo.")
        eligible = results.sort_values('n_trades', ascending=False).head(1)
    best = eligible.sort_values('net_pnl', ascending=False).iloc[0]
    return best.to_dict()


if __name__ == "__main__":
    import json

    train, test = load_split()
    print(f"Loaded split: {len(train)} train, {len(test)} test (test untouched)\n")

    results = grid_search(train)
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    results.to_csv(FULL_CSV, index=False)

    # Filter and rank
    eligible = results[results['n_trades'] >= MIN_TRADES].copy()
    eligible = eligible.sort_values('net_pnl', ascending=False)
    eligible.to_csv(TOP_CSV, index=False)

    print(f"\n{'=' * 80}")
    print(f"FULL GRID  (sorted by net P&L)")
    print('=' * 80)
    cols = ['price_min', 'price_max', 'decile_min', 'n_trades',
            'net_pnl', 'roi_total', 'annualized_return',
            'win_rate', 'sharpe_per_trade', 'max_drawdown']
    print(results.sort_values('net_pnl', ascending=False)[cols].head(15).to_string(index=False))

    print(f"\n{'=' * 80}")
    print(f"ELIGIBLE  (n_trades >= {MIN_TRADES})  sorted by net P&L")
    print('=' * 80)
    if eligible.empty:
        print("(none)")
    else:
        print(eligible[cols].head(10).to_string(index=False))

    picked = pick_best(results, min_trades=MIN_TRADES)
    print(f"\n{'=' * 80}")
    print("PICKED PARAMETERS")
    print('=' * 80)
    print(f"  price_min        : {picked['price_min']}")
    print(f"  price_max        : {picked['price_max']}")
    print(f"  decile_min       : {picked['decile_min']}")
    print(f"  n_trades (train)        : {int(picked['n_trades'])}")
    print(f"  net P&L  (train)        : ${picked['net_pnl']:+,.2f}")
    print(f"  total cost deployed     : ${picked['total_cost']:,.2f}")
    print(f"  ROI on deployed capital : {picked['roi_total']:+.2%}")
    print(f"  span (days)             : {picked['span_days']:.1f}")
    print(f"  ANNUALIZED RETURN       : {picked['annualized_return']:+.2%}")
    print(f"  avg hold (days)         : {picked['avg_hold_days']:.1f}")
    print(f"  win rate (train)        : {picked['win_rate']:.1%}")
    print(f"  sharpe per trade        : {picked['sharpe_per_trade']:+.3f}")

    PICKED_JSON.write_text(json.dumps({
        'price_min':  picked['price_min'],
        'price_max':  picked['price_max'],
        'decile_min': int(picked['decile_min']),
        'position_size': POSITION_SIZE,
        'slippage_dollars': SLIPPAGE,
        'train_metrics': {k: picked[k] for k in cols if k in picked},
    }, indent=2))

    print(f"\nSaved:")
    print(f"  {FULL_CSV.relative_to(KALSHI_DIR)}")
    print(f"  {TOP_CSV.relative_to(KALSHI_DIR)}")
    print(f"  {PICKED_JSON.relative_to(KALSHI_DIR)}")
