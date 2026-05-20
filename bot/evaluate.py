"""
Evaluate the picked parameters on the held-out test set.

Reads bot/results/picked_params.json (produced by bot.param_search), runs
the backtest on bot/splits/crypto_test.txt exactly ONCE, and reports the
honest out-of-sample metrics.

Outputs:
    bot/results/test_eval_trades.csv   one row per trade
    bot/results/test_eval_summary.csv  one row of summary metrics
    bot/results/test_eval_equity.png   cumulative net P&L curve

Usage:
    py -m bot.evaluate
"""

import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd

from bot.backtest import BacktestConfig, run_backtest
from bot.param_search import metrics
from bot.split import KALSHI_DIR, load_split
from bot.strategy import StrategyConfig


PICKED_JSON   = KALSHI_DIR / "bot" / "results" / "picked_params.json"
TRADES_CSV    = KALSHI_DIR / "bot" / "results" / "test_eval_trades.csv"
SUMMARY_CSV   = KALSHI_DIR / "bot" / "results" / "test_eval_summary.csv"
EQUITY_PNG    = KALSHI_DIR / "bot" / "results" / "test_eval_equity.png"


def main() -> None:
    if not PICKED_JSON.exists():
        raise SystemExit(f"Missing {PICKED_JSON} — run `py -m bot.param_search` first")
    picked = json.loads(PICKED_JSON.read_text())

    train, test = load_split()
    print(f"Held-out test set: {len(test)} markets")
    print(f"Picked params: price_min={picked['price_min']}, "
          f"price_max={picked['price_max']}, "
          f"decile_min={picked['decile_min']}\n")

    strat = StrategyConfig(
        price_min=picked['price_min'],
        price_max=picked['price_max'],
        decile_min=int(picked['decile_min']),
    )
    bt = BacktestConfig(
        position_size=int(picked['position_size']),
        slippage_dollars=float(picked['slippage_dollars']),
    )
    trades = run_backtest(test, strategy=strat, config=bt, verbose=True)

    if trades.empty:
        print("\n[!] No trades fired on test set. Strategy did not engage.")
        return

    m = metrics(trades)

    # --- Reporting -------------------------------------------------------
    print(f"\n{'=' * 80}")
    print("TEST-SET RESULTS  (out-of-sample, params frozen from train)")
    print('=' * 80)
    print(f"  trades             : {m['n_trades']}")
    print(f"  win rate           : {m['win_rate']:.1%}")
    print(f"  gross P&L          : ${m['gross_pnl']:+,.2f}")
    print(f"  fees paid          : ${m['fees']:,.2f}")
    print(f"  net P&L            : ${m['net_pnl']:+,.2f}")
    print(f"  total cost          : ${m['total_cost']:,.2f}")
    print(f"  ROI on deployed     : {m['roi_total']:+.2%}")
    print(f"  span (days)         : {m['span_days']:.1f}")
    print(f"  ANNUALIZED RETURN   : {m['annualized_return']:+.2%}")
    print(f"  avg hold (days)     : {m['avg_hold_days']:.1f}")
    print(f"  mean P&L / trade   : ${m['mean_pnl']:+,.2f}")
    print(f"  std  P&L / trade   : ${m['std_pnl']:,.2f}")
    print(f"  sharpe (per trade) : {m['sharpe_per_trade']:+.3f}")
    print(f"  max drawdown       : ${m['max_drawdown']:+,.2f}")

    # Compare against train metrics for context
    train_m = picked.get('train_metrics', {})
    if train_m:
        print(f"\n  Train (for reference): "
              f"trades={int(train_m.get('n_trades', 0))}  "
              f"net=${train_m.get('net_pnl', 0):+,.2f}  "
              f"win={train_m.get('win_rate', 0):.1%}  "
              f"sharpe={train_m.get('sharpe_per_trade', 0):+.3f}")
        delta = m['net_pnl'] - float(train_m.get('net_pnl', 0))
        print(f"  Net P&L delta (test - train): ${delta:+,.2f}")

    # --- Save artifacts --------------------------------------------------
    trades.to_csv(TRADES_CSV, index=False)
    pd.DataFrame([m]).to_csv(SUMMARY_CSV, index=False)

    # Equity curve — markets ordered by entry time
    trades_sorted = trades.sort_values('entry_ts').reset_index(drop=True)
    cumulative = trades_sorted['net_pnl'].cumsum()

    fig, (ax_eq, ax_pnl) = plt.subplots(2, 1, figsize=(11, 7), sharex=True,
                                         gridspec_kw={'height_ratios': [3, 1]})
    ax_eq.plot(range(1, len(cumulative) + 1), cumulative.values,
               linewidth=2, color='#1f77b4')
    ax_eq.axhline(0, color='black', linewidth=0.6, alpha=0.5)
    ax_eq.fill_between(range(1, len(cumulative) + 1), cumulative.values, 0,
                       where=cumulative.values >= 0, alpha=0.15, color='green')
    ax_eq.fill_between(range(1, len(cumulative) + 1), cumulative.values, 0,
                       where=cumulative.values < 0, alpha=0.15, color='red')
    ax_eq.set_ylabel("Cumulative net P&L  ($)")
    ax_eq.set_title(
        f"Test-set equity curve  —  pmin={strat.price_min} pmax={strat.price_max} dmin={strat.decile_min}\n"
        f"{m['n_trades']} trades  |  win rate {m['win_rate']:.0%}  |  "
        f"net ${m['net_pnl']:+,.2f}  |  ROI {m['roi_total']:+.1%}  |  "
        f"annualized {m['annualized_return']:+.1%}",
        fontsize=11, fontweight='bold'
    )
    ax_eq.grid(alpha=0.25)

    # Per-trade P&L bars (color by outcome)
    colors = ['#2ca02c' if o == 1 else '#d62728' for o in trades_sorted['outcome']]
    ax_pnl.bar(range(1, len(cumulative) + 1), trades_sorted['net_pnl'].values,
               color=colors, alpha=0.85, width=0.85)
    ax_pnl.axhline(0, color='black', linewidth=0.6, alpha=0.5)
    ax_pnl.set_xlabel("Trade #  (chronological)")
    ax_pnl.set_ylabel("Per-trade P&L")
    ax_pnl.grid(alpha=0.25)

    fig.tight_layout()
    fig.savefig(EQUITY_PNG, dpi=140, bbox_inches='tight')
    plt.close(fig)

    print(f"\nSaved:")
    print(f"  {TRADES_CSV.relative_to(KALSHI_DIR)}")
    print(f"  {SUMMARY_CSV.relative_to(KALSHI_DIR)}")
    print(f"  {EQUITY_PNG.relative_to(KALSHI_DIR)}")


if __name__ == "__main__":
    main()
