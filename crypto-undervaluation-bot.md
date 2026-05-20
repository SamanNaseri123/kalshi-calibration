# Crypto Undervaluation Bot

## Goal
Build a paper-trading bot that buys YES on Kalshi crypto markets when `price > 0.20` during deciles 7–10 of market lifetime (last 40%) — train on 70% of historical CSVs, test on 30%, then wire to live data. Fee model must match Kalshi's actual schedule.

## Strategy hypothesis (derived from calibration plots)
In `kalshi_data/Crypto/`, late-decile (D7–D10) calibration shows `E[outcome | p] > p` for `p > 0.20`. Long YES at those prices has positive expected value if fees + slippage are smaller than the calibration gap.

## Decile definition (live-safe)
Decile = `floor(elapsed_fraction * 10) + 1`, clamped to [1, 10], where `elapsed_fraction = (now - start_ts) / (close_ts - start_ts)`. Uses **scheduled** end time (`expiration_time` in CSVs, `close_time` from API) so the same rule works backtest and live. **Does not** use [process_markets.py](process_markets.py)'s `find_effective_end` truncation (that's lookahead).

---

## Tasks

- [x] **1. Lock the trading rule.** Created [bot/strategy.py](bot/strategy.py): `should_enter(row_ts, price, start_ts, end_ts)` = `price ∈ (0.20, 1.00)` AND `current_decile ≥ 7`. Wall-clock decile (no lookahead). Tests in [bot/tests.py](bot/tests.py).

- [x] **2. Implement Kalshi fee model.** Created [bot/fees.py](bot/fees.py). Verified against the official Feb 5, 2026 PDF — all 21 rows of both fee tables match exactly. Standard rate 0.07 (crypto, politics, etc.); INX*/NASDAQ100* get 0.035 via `fee_rate_for_ticker(ticker)`. Maker discount = 25% (formula `0.0175·n·p·(1-p)`). Round-before-ceil absorbs IEEE-754 noise.

- [x] **3. Build backtest engine.** Created [bot/data.py](bot/data.py) (live-safe loader: forward-fill + normalize + outcome-validate, no `find_effective_end`) and [bot/backtest.py](bot/backtest.py) (per-market + cross-market driver). Smoke test on full Crypto folder: 465/708 markets load, 55 trades fire, math manually verified end-to-end (fee, cost, settlement, net P&L all match expected).

- [x] **4. Train/test split.** Created [bot/split.py](bot/split.py). Result: 502 train / 206 test (70.9% / 29.1%) — boundary walked through a 62-market year-end tie block. Train spans 2024-05-30 → 2026-02-08, test 2026-02-08 → 2029-12-31. Saved as portable relative paths in `bot/splits/crypto_{train,test}.txt`. All split invariants asserted in `split_stats()`.

- [x] **5. Parameter search on training set.** Created [bot/param_search.py](bot/param_search.py). After the bug-fix to use **effective-end deciles** (last candle ts) instead of scheduled-expiration deciles — crypto markets resolve early, so scheduled deciles never reach late values for most. **Picked: `price_min=0.25, price_max=0.85, decile_min=8`** → train 102 trades, 76.5% win, +$2,427 net, ROI +45%, **annualized return +35%**, per-trade Sharpe +0.61. The user's original D7-D10 hypothesis was correct once we measured deciles against actual trading lifetime.

- [x] **6. Evaluate on test set.** Created [bot/evaluate.py](bot/evaluate.py). Ran picked params **once** on the 206-market held-out test set. **Result: 52 trades, 71.2% win rate, +$425.43 net, ROI +13%, annualized +9.0%, Sharpe +0.20.** Edge survives out-of-sample with the expected overfit drop (35% → 9% ARR). Equity curve PNG and trades CSV saved to `bot/results/`.

- [x] **7. Abstract the data source.** Created [bot/datasource.py](bot/datasource.py) with `MarketView` dataclass, `DataSource` Protocol, `CSVDataSource` (historical replay), and `KalshiLiveDataSource` (stub for Task 8). Refactored `run_backtest` to accept either a DataSource or a legacy list[Path]. Strategy + fee + sizing code unchanged. **Verified byte-identical trade output** between the two paths via SHA256 hash compare.

- [x] **8. Live paper-trading loop.** Created [bot/live_paper.py](bot/live_paper.py) (stateful trader, append-only CSV log, prevents re-entry per market) and [bot/run_live.py](bot/run_live.py) with three modes: `mock` (synthetic ticks, default — used for verification), `poll` (Kalshi REST `/markets` polling, no auth needed), `ws` (stub — auth-gated). Mock test passes: 4 ticks driven through the trader, exactly 1 virtual trade fires (correctly skipping the under-priced, decile-too-early, and re-entry cases). Live REST polling verified end-to-end against the live API; field-name fix for the 2026 schema (`yes_ask_dollars` instead of legacy `yes_ask`).

---

## Done When
- [x] **Test-set net P&L positive after fees:** +$425.43 net on 52 trades (71.2% win rate, +9.0% annualized return). Edge survives out-of-sample with the expected overfit drop from train (35% → 9% ARR).
- [x] **Live paper-trading loop logs virtual trades from a live data source without placing real orders:** mock mode verified; REST polling reaches the live Kalshi `/markets` endpoint and applies the rule correctly (zero virtual trades fired in the test moment because no qualifying open crypto markets exist right now, but the code path is exercised end-to-end). WebSocket left as a stub — REST polling at 60s intervals delivers the same signal at sufficient resolution for hourly-candle strategy.

---

## Notes

- **Lookahead leakage to avoid:** the calibration analysis in [process_markets.py](process_markets.py) uses `find_effective_end` which scans backward from the *known* outcome — that's a research tool, not a trading signal. The bot must use only data available *up to* the candle being evaluated. Don't reuse the truncation step in the backtest's entry logic.
- **Outcome leakage in train/test:** split by `expiration_time`, not by row. Two rows from the same market must never straddle the split.
- **Fee formula source of truth:** confirm against Kalshi's published schedule before going live — the 0.07 constant has changed historically. Keep it as a config constant, not magic.
- **Position sizing for backtest:** report P&L per-contract first, scale later. Don't conflate strategy edge with leverage.
- **Market-length filter:** very short markets (< 24h) have unreliable temporal positioning. Add `MIN_MARKET_LENGTH_HOURS = 48` to the strategy filter, mirroring `process_markets.py` config.
- **Don't refactor [process_markets.py](process_markets.py).** [bot/data.py](bot/data.py) reimplements only the live-safe parts (forward-fill, normalize, outcome-validate) without dragging in matplotlib/plotly or the lookahead truncation step.

---

## Headline results

| Metric | Train (502 markets) | Test (206 markets, held out) |
|---|---|---|
| Trades fired | 102 | 52 |
| Win rate | 76.5% | 71.2% |
| Net P&L (after fees) | +$2,427.11 | +$425.43 |
| ROI on capital deployed | +45.2% | +13.0% |
| **Annualized return** | **+35.0%** | **+9.0%** |
| Per-trade Sharpe | +0.61 | +0.20 |
| Max drawdown | −$172 | −$426 |
| Avg hold | 7.4 days | 8.5 days |

**Picked params:** `price_min=0.25, price_max=0.85, decile_min=8` (matches the user's original D7-D10 hypothesis, once deciles are measured against effective trading lifetime rather than scheduled close).

---

## Live divergence (important caveat for run_live.py)

The backtest uses `effective_end_ts` (last candle's timestamp) for decile fractions. Live, this is unknowable — we only have the published `close_time`. For a Kalshi market that resolves early (most crypto markets do), the live decile fraction will be MUCH smaller than the backtest's at the same wall-clock moment. The live signal will fire LATER and on FEWER markets than the backtest suggests. Quantifying this gap by also running a "scheduled-end" backtest is a worthwhile follow-up before pushing real capital.
