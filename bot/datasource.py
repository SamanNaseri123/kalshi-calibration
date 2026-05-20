"""
Data source abstraction.

The strategy + fee + sizing code is identical for backtest and live trading.
What differs is *where the ticks come from*. This module defines a thin
protocol so the backtest engine can take either:

  - A `CSVDataSource` (replays historical candles from kalshi_data/*.csv)
  - A `KalshiLiveDataSource` (live WebSocket feed — stub, wired up in
    bot/run_live.py)

A DataSource yields `MarketView` objects — a snapshot of one market with
all the rows currently available. The backtest passes the FULL row series
in a single MarketView per market (post-settlement). The live source
builds up a MarketView incrementally and emits it when the rule fires.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Iterator, List, Optional, Protocol, Tuple

import pandas as pd

from bot.data import MarketData, load_for_backtest


@dataclass
class MarketView:
    """What the strategy sees: market metadata + currently-available rows.

    The split into 'static' (start_ts, scheduled_end_ts, ticker) and
    'progressive' (rows up to now) mirrors the live API: scheduled close
    is known at market creation; rows accumulate as candles tick in.

    `effective_end_ts` and `outcome` are only set in backtest mode (we
    know them post hoc). Live, they're None until settlement.
    """
    ticker: str
    category: str
    start_ts: float
    scheduled_end_ts: float
    rows: pd.DataFrame                      # ts, price, vol — chronological
    total_volume: float
    effective_end_ts: Optional[float] = None  # last candle ts, or None for in-flight
    outcome: Optional[int] = None             # 0/1 once settled, else None

    @classmethod
    def from_market_data(cls, m: MarketData) -> "MarketView":
        return cls(
            ticker=m.ticker,
            category=m.category,
            start_ts=m.start_ts,
            scheduled_end_ts=m.scheduled_end_ts,
            rows=m.rows,
            total_volume=m.total_volume,
            effective_end_ts=m.effective_end_ts,
            outcome=m.outcome,
        )


class DataSource(Protocol):
    """Iterates over completed-or-in-flight market views.

    Backtest sources yield each market exactly once with its full history.
    Live sources yield repeatedly as new ticks arrive (the loop in
    run_live.py is responsible for de-duping entries — one trade per
    market max).
    """

    def __iter__(self) -> Iterator[MarketView]: ...


# ---------------------------------------------------------------------------
# Historical replay
# ---------------------------------------------------------------------------

class CSVDataSource:
    """Backtest data source — yields one MarketView per CSV file.

    Markets that fail to load (no outcome, all-zero prices, etc.) are
    silently skipped. The caller (run_backtest) records the skip count.
    """

    def __init__(self, csv_paths: Iterable[Path]):
        self.csv_paths: List[Path] = list(csv_paths)

    def __iter__(self) -> Iterator[MarketView]:
        for path in self.csv_paths:
            m = load_for_backtest(path)
            if m is None:
                continue
            yield MarketView.from_market_data(m)


# ---------------------------------------------------------------------------
# Live (stub — implemented by run_live.py in Task 8)
# ---------------------------------------------------------------------------

class KalshiLiveDataSource:
    """Live Kalshi WebSocket feed — stub.

    The actual implementation lives in bot/run_live.py and uses a
    callback-driven loop rather than synchronous iteration. This class
    exists to assert the symmetry of the abstraction at the type level
    and to fail loudly if anything tries to drive the backtest engine
    from live data without wiring up the loop.
    """

    def __init__(self, *args, **kwargs):
        pass

    def __iter__(self) -> Iterator[MarketView]:
        raise NotImplementedError(
            "KalshiLiveDataSource is a stub — use bot/run_live.py for the "
            "actual WebSocket-driven trading loop."
        )


# ---------------------------------------------------------------------------
# Coercion helper — accept either a DataSource or a list of paths
# ---------------------------------------------------------------------------

def coerce_to_source(arg) -> DataSource:
    """Backwards-compat: existing callers pass a list of paths."""
    if hasattr(arg, "__iter__") and not isinstance(arg, (list, tuple)):
        # Already a DataSource (has __iter__ but isn't a path list)
        return arg
    # Treat as iterable of paths
    return CSVDataSource(arg)
