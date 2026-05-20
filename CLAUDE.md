# Kalshi Toolkit — Notes for Claude

Quick orientation to what matters when working in this folder. The README covers usage; this file covers the **non-obvious** behavior, gotchas, and analysis methodology.

---

## Pipeline at a glance

```
kalshi_data_fetcher.py   →  pulls candlesticks + writes one CSV per market
update_existing_csvs.py  →  back-fills new schema columns (esp. `tags`) on already-saved CSVs
process_markets.py       →  loads all CSVs, filters, computes calibration & trajectory plots
tag_config.py            →  single source of truth for CUSTOM_TAGS + Ollama settings
```

All three scripts import from [tag_config.py](tag_config.py). Edit tags **only** there.

---

## CSV schema (per market)

One file per market in `kalshi_data/{Category}/{Ticker}.csv`. Each row is a 60-minute candlestick over the market's lifetime.

Columns: `end_period_ts, price_mean_dollars, volume, outcome, ticker, title, category, status, result, total_volume, created_time, expiration_time, tags`

- `outcome` is **constant per file** (1 yes / 0 no / null pending). `process_markets` rejects files where it isn't.
- `total_volume` is the API's lifetime volume from row 0; `volume` is the per-period (hourly) volume.
- `price_mean_dollars` may be in dollars (≤1) or cents (0–100); `process_markets` auto-detects via `max > 1.0001` and divides by 100.
- `tags` is a comma-separated lowercase string. Empty string when no match.

---

## Fetcher: [kalshi_data_fetcher.py](kalshi_data_fetcher.py)

- Only fetches `status=settled` markets — it needs the final outcome and full history. Open markets are skipped by design.
- Walks **series → markets** (not the global `/markets` feed). Without this, one or two big categories would dominate the sample. See `fetch_markets_by_category` ([line 297](kalshi_data_fetcher.py#L297)).
- Idempotent: `count_existing_markets` + `get_existing_tickers` short-circuit categories that already hit `MARKETS_PER_CATEGORY`. Re-running adds new markets only.
- Tag classification calls **local Ollama** (`llama3.2:3b` on `localhost:11434`). Each market = ~1–3s of LLM time, so a full fetch is LLM-bound, not API-bound.
- Ticker filenames are sanitized for Windows (`< > : " / \ | ? *` → safe chars). See `sanitize_filename` ([line 565](kalshi_data_fetcher.py#L565)). When checking duplicates, **always** use the sanitized form.

---

## Updater: [update_existing_csvs.py](update_existing_csvs.py)

- Pure back-fill tool: **does not refetch market data**, only re-runs the LLM tag classifier on existing CSVs and rewrites them with `EXPECTED_COLUMNS` order.
- Skips a file if `tags` already exists and has any non-empty value. To force re-tagging, blank that column first.
- Hard-fails up front if Ollama isn't reachable (`localhost:11434/api/tags`).
- Has its own copy of `classify_tags_with_ollama` duplicated from the fetcher — keep both in sync if you change the prompt.

---

## Analyzer: [process_markets.py](process_markets.py) — read this carefully

This is where the actual research lives. It's a Python port of the R calibration analysis (Page & Clemen 2013 methodology).

### Configuration block ([lines 38–99](process_markets.py#L38-L99))

All knobs are top-of-file constants. The interesting ones:

| Flag | Effect |
|---|---|
| `GROUP_BY` | `'category'` / `'tags'` / `'all'` — what to slice plots by |
| `WEIGHTED` | `True` = volume-weighted averages |
| `FILTER_GROUP` | name to process just one group (e.g. `'Crypto'`) |
| `MIN_VOLUME` | drops thin markets (default 200) |
| `BOOTSTRAP_CI` | clustered bootstrap CI bands; **slow** with many markets |
| `PLOT_3D_CALIBRATION` | switches matplotlib backend to `TkAgg`, uses Plotly if available |

### Preprocessing pipeline ([`load_and_preprocess`, line 105](process_markets.py#L105))

In order:
1. Parse `end_period_ts` → UTC datetime, sort.
2. **Forward-fill zero prices.** `price=0` in the data means "no trades this hour", not "$0". Without this, calibration curves would show fake price collapses to zero. See [line 137](process_markets.py#L137).
3. Trim leading rows before the first valid (non-zero) price.
4. Normalize price to [0, 1] if stored as cents.
5. Reject the file if `outcome` isn't a single constant 0 or 1.
6. Apply volume / market-length / expiration-date filters.
7. **Truncate the priced-in tail** (see below).
8. Reject if fewer than `N_DECILES` (10) rows remain.
9. Assign temporal deciles `D1`–`D10` evenly across the surviving rows.

### "Effective end" detection ([`find_effective_end`, line 236](process_markets.py#L236))

Markets often sit at 0.97 or 0.03 for **weeks** after the outcome is effectively decided. Including that flat tail crushes the late-decile calibration estimates. The fix:

- Scan **backward** from the last row.
- Define `stable[i]` as `(price - outcome)^2 ≤ BRIER_THRESHOLD` (≈3.5¢ from the truth).
- Stop at the first non-stable index — truncate everything after the next index.
- All-stable or never-stable series fall through to keeping the full series.

If you tune calibration plots and the late deciles look weird, this is the first place to look.

### Calibration estimator ([`compute_calibration_curves`, line 364](process_markets.py#L364))

- Per decile, fits **local linear regression** on the *individual hourly observations* (price_t, outcome_m), evaluated on `CAL_GRID` (99 points from 0.01 to 0.99).
- Epanechnikov kernel, bandwidth `CAL_BANDWIDTH = 0.10`. Closed-form weighted least squares with a Nadaraya–Watson fallback when the design matrix is singular.
- Bootstrap CI **resamples whole markets, not rows** ([line 399](process_markets.py#L399)). This preserves within-market correlation — using i.i.d. row resampling would give artificially tight bands.

### Two plot types per group

- **Calibration grid** — 2×5 subplots, one per decile. x = price, y = E[outcome | price], dashed diagonal = perfect. Optional bootstrap CI shading. ([`plot_calibration`, line 443](process_markets.py#L443))
- **Price trajectory** — 2×5 subplots, individual market lines colored by outcome (green=YES, red=NO), with mean lines overlaid in 25 bins. ([`plot_price_trajectory`, line 525](process_markets.py#L525))
- **Optional 3D calibration surface** — Plotly preferred, matplotlib fallback. Note the matplotlib path **switches backend to TkAgg** and blocks on `input()` at the end of `main()` ([line 1103](process_markets.py#L1103)). Don't enable in a headless run.

### Output layout

```
kalshi_plots/by_{category|tags|all}_{weighted|unweighted}/
    calibration/{group}.png
    price_trajectory/{group}.png
    calibration_3d/{group}.{html,png}   # only if PLOT_3D_CALIBRATION=True
```

---

## Categories vs. tags

- **Category** comes from the Kalshi series. Hardcoded to: `Politics, Finance, Crypto, Entertainment, Economics, Science, Mentions, Sports`. Already-fetched data lives under: `Crypto, Economics, Entertainment, Mentions, Politics, Sports`.
- **Tag** is LLM-assigned per market title from a 50-ish item list in [tag_config.py](tag_config.py). One market can have multiple comma-separated tags. `process_markets` matches by exact tag membership in the comma-split list ([line 1047](process_markets.py#L1047)).

If you change `CUSTOM_TAGS`, run `update_existing_csvs.py` to back-fill before re-running `process_markets.py` with `GROUP_BY='tags'`.

---

## Common pitfalls

- **Don't trust `volume.sum()` as lifetime volume** — use `total_volume` from row 0. The summed periods can drift due to API quirks.
- **Forward-fill before any analysis on price.** Zero-as-missing is the single biggest data-hygiene issue.
- **Tail truncation is mandatory** for calibration plots — without it, the latest deciles converge to the trivial "price ≈ outcome" line and obscure real signal.
- **Bootstrap CI is slow** (clusters × B resamples × 99 grid points × 10 deciles). Disable for quick iteration.
- **Ollama must be running** for the fetcher and updater. Both fail at the start with a clear message; nothing will silently skip tagging.
- The fetcher and updater each have their **own copy** of `classify_tags_with_ollama`. Edit both if you change the prompt.
