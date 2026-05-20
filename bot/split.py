"""
Train / test split for the bot.

Sorts crypto market CSVs by `expiration_time` (ascending) and splits 70/30.
The split is by market — every row of a given market lands in exactly one
half. Train markets all settle BEFORE any test market settles, so there's
no temporal leakage in parameter selection.

The split is persisted to text files (paths relative to the kalshi/ folder)
so a later run reproduces the same train/test partition even after new CSVs
arrive.

Usage:
    python -m bot.split            # build + save the default Crypto split
    from bot.split import load_split
    train, test = load_split()
"""

from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Tuple

import pandas as pd


# kalshi/ directory (parent of bot/)
KALSHI_DIR = Path(__file__).resolve().parent.parent
DEFAULT_DATA_DIR  = KALSHI_DIR / "kalshi_data" / "Crypto"
DEFAULT_SPLIT_DIR = KALSHI_DIR / "bot" / "splits"
DEFAULT_TRAIN_FILE = DEFAULT_SPLIT_DIR / "crypto_train.txt"
DEFAULT_TEST_FILE  = DEFAULT_SPLIT_DIR / "crypto_test.txt"


@dataclass
class SplitStats:
    n_total: int
    n_train: int
    n_test: int
    train_first_exp: pd.Timestamp
    train_last_exp:  pd.Timestamp
    test_first_exp:  pd.Timestamp
    test_last_exp:   pd.Timestamp


def market_expiration(csv_path: Path) -> Optional[float]:
    """Return the market's expiration as unix seconds, or None on failure.

    Reads only the first row's `expiration_time` cell — fast across many CSVs.
    """
    try:
        df = pd.read_csv(csv_path, nrows=1, usecols=['expiration_time'])
        if df.empty or pd.isna(df['expiration_time'].iloc[0]):
            return None
        ts = pd.to_datetime(df['expiration_time'].iloc[0], utc=True)
        return float(ts.timestamp())
    except Exception:
        return None


def make_split(csv_paths: List[Path],
               train_frac: float = 0.70
               ) -> Tuple[List[Path], List[Path]]:
    """Sort by expiration, split into (train, test) by market count.

    Markets whose expiration_time is missing or unparseable are dropped
    from BOTH halves. Returns paths in expiration-ascending order within
    each half.

    Tie handling: many Kalshi crypto markets share an expiration (e.g.
    62 markets all expiring 2025-12-31 23:59:59 UTC). Splitting through
    a tie would put markets with identical settlement on both sides, so
    we walk the boundary to the nearest tie-free index — whichever of
    forward/backward lands closer to the target ratio.
    """
    if not 0.0 < train_frac < 1.0:
        raise ValueError(f"train_frac must be in (0, 1), got {train_frac}")

    pairs: List[Tuple[float, Path]] = []
    for p in csv_paths:
        exp = market_expiration(p)
        if exp is not None:
            pairs.append((exp, p))

    pairs.sort(key=lambda x: x[0])
    n = len(pairs)
    target = int(n * train_frac)

    # A split index k is "valid" if k == 0, k == n, or exps[k-1] < exps[k].
    def is_valid(k: int) -> bool:
        if k == 0 or k == n:
            return True
        return pairs[k - 1][0] < pairs[k][0]

    if is_valid(target):
        n_train = target
    else:
        # Walk backward and forward to nearest valid boundaries
        back = target
        while back > 0 and not is_valid(back):
            back -= 1
        fwd = target
        while fwd < n and not is_valid(fwd):
            fwd += 1
        # Pick the boundary closer to the target ratio
        n_train = back if (target - back) <= (fwd - target) else fwd

    train = [p for _, p in pairs[:n_train]]
    test  = [p for _, p in pairs[n_train:]]
    return train, test


def split_stats(train_paths: List[Path],
                test_paths:  List[Path]) -> SplitStats:
    """Sanity stats on a split. Raises AssertionError if the invariants
    a train/test split should satisfy are violated.
    """
    assert len(train_paths) > 0, "empty train split"
    assert len(test_paths)  > 0, "empty test split"

    train_set = set(map(str, train_paths))
    test_set  = set(map(str, test_paths))
    overlap   = train_set & test_set
    assert not overlap, f"overlap between train/test: {len(overlap)} files"

    train_exps = sorted(market_expiration(p) for p in train_paths)
    test_exps  = sorted(market_expiration(p) for p in test_paths)

    train_max = train_exps[-1]
    test_min  = test_exps[0]
    assert train_max < test_min, (
        f"train.max(exp)={train_max} >= test.min(exp)={test_min} — "
        "split is not temporally separable"
    )

    to_ts = lambda x: pd.to_datetime(x, unit='s', utc=True)
    return SplitStats(
        n_total=len(train_paths) + len(test_paths),
        n_train=len(train_paths),
        n_test=len(test_paths),
        train_first_exp=to_ts(train_exps[0]),
        train_last_exp=to_ts(train_max),
        test_first_exp=to_ts(test_min),
        test_last_exp=to_ts(test_exps[-1]),
    )


# ---------------------------------------------------------------------------
# Persistence — relative paths so the split is portable
# ---------------------------------------------------------------------------

def _to_relative(p: Path) -> str:
    """Path relative to the kalshi/ folder, with forward slashes for portability."""
    try:
        return str(Path(p).resolve().relative_to(KALSHI_DIR)).replace("\\", "/")
    except ValueError:
        return str(p)  # outside kalshi/ — store absolute as fallback


def _from_relative(s: str) -> Path:
    """Inverse of _to_relative — resolve against KALSHI_DIR if relative."""
    p = Path(s)
    return p if p.is_absolute() else (KALSHI_DIR / p)


def save_split(train_paths: List[Path], test_paths: List[Path],
               train_file: Path = DEFAULT_TRAIN_FILE,
               test_file:  Path = DEFAULT_TEST_FILE) -> None:
    train_file.parent.mkdir(parents=True, exist_ok=True)
    train_file.write_text("\n".join(_to_relative(p) for p in train_paths) + "\n")
    test_file.write_text( "\n".join(_to_relative(p) for p in test_paths)  + "\n")


def load_split(train_file: Path = DEFAULT_TRAIN_FILE,
               test_file:  Path = DEFAULT_TEST_FILE
               ) -> Tuple[List[Path], List[Path]]:
    train = [_from_relative(s) for s in train_file.read_text().splitlines() if s.strip()]
    test  = [_from_relative(s) for s in test_file.read_text().splitlines()  if s.strip()]
    return train, test


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    csvs = sorted(DEFAULT_DATA_DIR.glob("*.csv"))
    print(f"Building 70/30 split from {len(csvs)} files in {DEFAULT_DATA_DIR}")

    train, test = make_split(csvs, train_frac=0.70)
    stats = split_stats(train, test)

    print(f"\n  Total (with parseable expiration): {stats.n_total}")
    print(f"  Train: {stats.n_train}  ({stats.train_first_exp.date()} -> {stats.train_last_exp.date()})")
    print(f"  Test:  {stats.n_test}  ({stats.test_first_exp.date()}  -> {stats.test_last_exp.date()})")
    print(f"  Gap:   train.last_exp < test.first_exp ? "
          f"{stats.train_last_exp < stats.test_first_exp}")

    save_split(train, test)
    print(f"\nSaved:")
    print(f"  {DEFAULT_TRAIN_FILE.relative_to(KALSHI_DIR)}")
    print(f"  {DEFAULT_TEST_FILE.relative_to(KALSHI_DIR)}")
