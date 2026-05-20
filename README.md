# Kalshi Market Toolkit

A research and trading toolkit for [Kalshi](https://kalshi.com) prediction markets. It has two halves:

1. **Data + analysis** — fetch historical market data from the Kalshi API, classify it with a local LLM, and study price *calibration* (do market prices match real outcome frequencies?).
2. **Trading bot** — a backtested, paper-trading bot that exploits a calibration inefficiency in crypto markets: in the late stage of a market's life, YES contracts priced above ~$0.25 tend to be *undervalued*.

> **Disclaimer.** This is an educational research project. The bot is **paper-trading only** — it never places real orders. Nothing here is financial advice. Prediction-market trading carries risk; backtested edges routinely fail to survive live. Use at your own risk.

---

## The research finding

Following [Page & Clemen (2013)](45.PredictionMarkets-Page&Clemen-EJ-2013.pdf), `process_markets.py` builds *calibration curves* — for each price level `p`, it estimates `E[outcome | price = p]`. A perfectly calibrated market sits on the diagonal (`E[outcome|p] = p`).

The calibration plots for Kalshi **crypto** markets show that, in the **late deciles of a market's lifetime**, prices above ~$0.20 sit *below* the diagonal — i.e. the market underprices YES. The bot is a direct, fee-aware test of whether that gap is large enough to trade.

**Headline backtest results** (params chosen on a 70% train split, evaluated once on the held-out 30%):

| Metric                  | Train (502 markets) | Test (206 markets, held out) |
|-------------------------|--------------------:|-----------------------------:|
| Trades fired            | 102                 | 52                           |
| Win rate                | 76.5%               | 71.2%                        |
| Net P&L (after fees)    | +$2,427             | +$425                        |
| ROI on capital deployed | +45.2%              | +13.0%                       |
| **Annualized return**   | **+35.0%**          | **+9.0%**                    |
| Per-trade Sharpe        | +0.61               | +0.20                        |

Picked parameters: buy YES when `price ∈ (0.25, 0.85)` during decile 8+ of the market's *effective* trading lifetime. The edge survives out-of-sample, with the expected overfitting drop. See [crypto-undervaluation-bot.md](crypto-undervaluation-bot.md) for the full build log and caveats.

---

## Repository layout

```
kalshi/
├── README.md                      This file
├── CLAUDE.md                      Architecture notes / quick orientation
├── crypto-undervaluation-bot.md   Trading-bot build log + results
├── pyproject.toml                 uv project config
├── .python-version                Pinned Python (3.13)
│
├── bot/                           The crypto calibration trading bot
│   ├── strategy.py                Entry rule (pure functions)
│   ├── fees.py                    Kalshi fee model (verified vs official PDF)
│   ├── data.py                    Live-safe CSV loader (no lookahead)
│   ├── datasource.py              DataSource abstraction (CSV / live)
│   ├── backtest.py                Backtest engine
│   ├── split.py                   Train/test split by expiration date
│   ├── param_search.py            Grid search on the train set
│   ├── evaluate.py                Held-out test evaluation + equity curve
│   ├── live_paper.py              Paper-trading core (logs virtual trades)
│   ├── run_live.py                Live loop — mock / REST-poll modes
│   └── tests.py                   Unit tests (strategy + fees)
│
├── kalshi_data_fetcher.py         Fetch market data from the Kalshi API
├── update_existing_csvs.py        Backfill schema on existing CSVs
├── tag_config.py                  Tag list + Ollama config
├── validate_tags.py               Tag-config validator
├── process_markets.py             Calibration analysis + plots
├── market_length_histogram.py     Market-duration analysis
├── volume_histogram.py            Volume analysis
├── explore_kalshi_api.py          API exploration script
├── test_*.py                      Kalshi API endpoint probes
├── Kalshi Project 2.R             Original R calibration analysis
├── 45.PredictionMarkets-...pdf    Page & Clemen (2013) reference paper
│
├── kalshi_data/   [gitignored]    Fetched market CSVs (~1.3 GB)
└── kalshi_plots/  [gitignored]    Generated plots (~170 MB)
```

`kalshi_data/` and `kalshi_plots/` are **not** in the repo — they're too large for git. Regenerate them with the fetcher and the analysis script (see below).

---

## Setup (uv)

This project uses [uv](https://docs.astral.sh/uv/) for environment management.

### 1. Install uv

```powershell
# Windows (PowerShell)
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```
```bash
# macOS / Linux
curl -LsSf https://astral.sh/uv/install.sh | sh
```

### 2. Create the environment

```bash
cd kalshi
uv sync                      # core dependencies
uv sync --extra plots3d      # also install the optional 3D-plot stack
```

`uv sync` creates `.venv/`, installs everything from `pyproject.toml`, and writes `uv.lock` (commit the lockfile for reproducible installs).

### 3. Run things

Prefix commands with `uv run`, or activate the venv (`.venv\Scripts\activate` on Windows):

```bash
uv run python -m bot.tests          # run the unit tests
uv run python -m bot.evaluate       # evaluate the bot on the test set
```

### Optional: Ollama (only for the data fetcher)

`kalshi_data_fetcher.py` and `update_existing_csvs.py` classify market titles with a local LLM via [Ollama](https://ollama.com). This is only needed if you fetch fresh data.

```bash
ollama pull llama3.2:3b      # model configured in tag_config.py
```

---

## Workflows

### A. Run the trading bot (on existing data)

The bot needs market CSVs in `kalshi_data/Crypto/`. If you have them, the full pipeline is:

```bash
uv run python -m bot.split          # 1. build the 70/30 train/test split
uv run python -m bot.param_search   # 2. grid-search params on the train set
uv run python -m bot.evaluate       # 3. evaluate picked params on held-out test
uv run python -m bot.run_live       # 4. paper-trade (mock mode self-test)
```

Outputs land in `bot/results/` — `param_search.csv`, `picked_params.json`, `test_eval_trades.csv`, and an equity-curve PNG.

Live paper trading against the real Kalshi API (no auth, no real orders):

```bash
uv run python -m bot.run_live --mode poll --interval 60 --duration 600
```

### B. Fetch fresh market data

```bash
# (start Ollama first — see Setup)
uv run python kalshi_data_fetcher.py     # fetch settled markets -> kalshi_data/
uv run python update_existing_csvs.py    # backfill tags on older CSVs
```

### C. Run the calibration analysis

```bash
uv run python process_markets.py         # writes plots to kalshi_plots/
```

Edit the `CONFIGURATION` block at the top of `process_markets.py` to change grouping (`category` / `tags` / `all`), weighting, and filters.

---

## CSV data schema

Each market is one CSV in `kalshi_data/{Category}/{Ticker}.csv`. Rows are hourly candlesticks.

| Column                | Description                                            |
|-----------------------|--------------------------------------------------------|
| `end_period_ts`       | Unix timestamp — end of the candlestick period         |
| `price_mean_dollars`  | Mean YES price in dollars during the period            |
| `volume`              | Trading volume for the period                          |
| `outcome`             | Final result (1 = YES, 0 = NO, blank = unsettled)      |
| `ticker`              | Market ticker / identifier                             |
| `title`               | Market question                                        |
| `category`            | Kalshi category (Politics, Crypto, …)                  |
| `status`              | Market status                                          |
| `result`              | Raw result string from the API                         |
| `total_volume`        | Lifetime volume of the market                          |
| `created_time`        | Market creation timestamp (ISO 8601)                   |
| `expiration_time`     | Scheduled expiration (ISO 8601)                        |
| `tags`                | Comma-separated LLM-classified tags                    |

---

## How the bot works

- **Strategy** ([bot/strategy.py](bot/strategy.py)) — buy YES when `price_min < price < price_max` and the market is in decile `decile_min`+ of its lifetime. Pure functions, identical for backtest and live.
- **Fees** ([bot/fees.py](bot/fees.py)) — Kalshi's fee model, verified against the official Feb 2026 schedule: taker `ceil(0.07·C·P·(1−P))`, maker = 25% of that. Settlement is free.
- **No lookahead** — [bot/data.py](bot/data.py) reimplements only the *live-safe* preprocessing from `process_markets.py`. It never uses `find_effective_end` (which scans backward from the known outcome) as a trading signal.
- **Honest evaluation** — params are chosen on the train split only; the test split is touched exactly once.

**Known caveat:** the backtest measures deciles against a market's *effective* trading life (last candle). Live, only the *scheduled* close time is knowable, so the live signal fires later and on fewer markets than the backtest. See [crypto-undervaluation-bot.md](crypto-undervaluation-bot.md) for the full divergence note.

---

## Troubleshooting

| Problem | Fix |
|---|---|
| `ModuleNotFoundError` | Run inside the uv env: `uv run python -m bot.…`, or `uv sync` first. |
| Bot reports "No trades" | `kalshi_data/Crypto/` is empty — fetch data first (Workflow B). |
| `Ollama is not running` | Start Ollama; only the fetcher needs it. |
| `uv: command not found` | Install uv (see Setup), then restart your shell. |

---

## License

MIT. For personal and educational use with Kalshi's public API.
