"""
Live-safe data loading for the bot.

Mirrors only the parts of process_markets.py's load_and_preprocess() that
are valid in a live setting (no future information). Specifically:
  - parse + sort by timestamp
  - forward-fill zero prices  (zero = no trades that period, not a real price)
  - normalize price to [0, 1]
  - validate outcome is a single constant 0 or 1

Does NOT do:
  - find_effective_end (backward scan from outcome — lookahead)
  - decile assignment by row count (uses post-truncation length)
  - module-level config filtering (MIN_VOLUME etc. live in BacktestConfig instead)

The output is a MarketData object with the row-level series plus the
metadata a strategy needs (start_ts, scheduled end_ts, total_volume, outcome).
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import numpy as np
import pandas as pd


REQUIRED_COLUMNS = [
    'end_period_ts', 'price_mean_dollars', 'outcome',
    'volume', 'total_volume', 'expiration_time', 'ticker',
]


@dataclass
class MarketData:
    """One market's full historical series, ready for the backtest engine.

    Two different "end" timestamps:
      - scheduled_end_ts: the market's published expiration_time. This is
        what a LIVE bot can compute decile fractions against.
      - effective_end_ts: the timestamp of the last candle in the file.
        For early-resolving markets (which is most of crypto), this can
        be MONTHS before scheduled_end_ts. The calibration signal in
        process_markets.py is on this effective lifetime, not the
        scheduled one. Backtests should default to using this; live bots
        cannot know it ahead of time.

    `end_ts` (alias) defaults to effective_end_ts so existing callers get
    research-correct deciles, while live code can ignore it and use
    scheduled_end_ts directly.
    """
    ticker: str
    category: str
    outcome: int                  # 0 or 1
    total_volume: float           # API-reported lifetime volume
    start_ts: float               # unix seconds — first candle's end_period_ts
    scheduled_end_ts: float       # unix seconds — published expiration_time
    effective_end_ts: float       # unix seconds — last candle's end_period_ts
    rows: pd.DataFrame            # columns: ts (float), price (float in [0,1]), vol (float)

    @property
    def end_ts(self) -> float:
        """Default end for backtest decile calcs — effective end."""
        return self.effective_end_ts


def load_for_backtest(csv_path: Path) -> Optional[MarketData]:
    """Load and clean one market CSV. Returns None if unusable.

    Rejects markets with: missing columns, empty file, no valid prices,
    ambiguous outcome (not exactly one of {0, 1}), or no expiration_time.
    """
    try:
        df = pd.read_csv(csv_path)
    except Exception:
        return None

    if df.empty:
        return None
    if any(c not in df.columns for c in REQUIRED_COLUMNS):
        return None

    df = df.sort_values('end_period_ts').reset_index(drop=True)

    # --- Forward-fill zero prices ---
    # price=0 means no trading volume that period, not an actual $0 price.
    price = pd.to_numeric(df['price_mean_dollars'], errors='coerce')
    price = price.where(price != 0, other=np.nan)

    first_valid = price.first_valid_index()
    if first_valid is None:
        return None  # entire series is zero/NaN

    price = price.loc[first_valid:].ffill()
    df = df.loc[first_valid:].copy()
    df['price'] = price.values
    df = df[df['price'].notna()].copy()
    if df.empty:
        return None

    # --- Normalize price to [0, 1] (some CSVs may have stored cents) ---
    if df['price'].max() > 1.0001:
        df['price'] = df['price'] / 100.0

    # --- Outcome must be a single constant 0 or 1 ---
    valid_outcomes = df['outcome'].dropna().unique()
    valid_outcomes = [o for o in valid_outcomes if o in (0, 1, 0.0, 1.0)]
    if len(valid_outcomes) != 1:
        return None
    outcome = int(valid_outcomes[0])

    # --- Volume ---
    df['vol'] = pd.to_numeric(df['volume'], errors='coerce').fillna(0).clip(lower=0)
    total_vol = pd.to_numeric(df['total_volume'].iloc[0], errors='coerce')
    if pd.isna(total_vol):
        total_vol = float(df['vol'].sum())

    # --- Timestamps ---
    df['ts'] = pd.to_numeric(df['end_period_ts'], errors='coerce')
    df = df[df['ts'].notna()].copy()
    if df.empty:
        return None

    start_ts = float(df['ts'].iloc[0])
    effective_end_ts = float(df['ts'].iloc[-1])  # last candle = effective end of trading

    # Scheduled end = expiration_time (ISO 8601) parsed to unix seconds.
    # This is what's available LIVE; effective_end_ts is research-only.
    exp_raw = df['expiration_time'].iloc[0]
    try:
        scheduled_end_ts = float(pd.to_datetime(exp_raw, utc=True).timestamp())
    except Exception:
        scheduled_end_ts = effective_end_ts  # fall back to effective end
    if scheduled_end_ts <= start_ts:
        scheduled_end_ts = effective_end_ts
    if effective_end_ts <= start_ts:
        return None  # malformed lifetime — only one candle

    ticker   = str(df['ticker'].iloc[0])
    category = str(df['category'].iloc[0]) if 'category' in df.columns else ''

    rows = df[['ts', 'price', 'vol']].reset_index(drop=True)

    return MarketData(
        ticker=ticker,
        category=category,
        outcome=outcome,
        total_volume=float(total_vol),
        start_ts=start_ts,
        scheduled_end_ts=scheduled_end_ts,
        effective_end_ts=effective_end_ts,
        rows=rows,
    )
