"""
Trading rule for the crypto undervaluation bot.

Pure functions only — no I/O, no DataFrame ops. The same rule must run
unchanged on a historical CSV row and on a live WebSocket tick.

Decile is computed from wall-clock fraction of the *scheduled* market
lifetime (start_ts -> close_ts), so the signal is computable live.
This intentionally diverges from process_markets.py, which uses
find_effective_end (a backward scan from the known outcome) — that
shortcut is research-only and would leak future info into a live bot.
"""

from dataclasses import dataclass

N_DECILES = 10


@dataclass
class StrategyConfig:
    price_min: float = 0.20      # strict >: enter only when price > price_min
    price_max: float = 1.00      # strict <: enter only when price < price_max
    decile_min: int = 7          # inclusive: enter only in deciles {decile_min..N_DECILES}
    n_deciles: int = N_DECILES


def current_decile(row_ts: float, start_ts: float, end_ts: float,
                   n_deciles: int = N_DECILES) -> int:
    """1-indexed decile of `row_ts` within the scheduled market window.

    decile 1 covers fractions [0.0, 0.1), decile 7 covers [0.6, 0.7),
    decile 10 covers [0.9, 1.0]. Out-of-range timestamps clamp to 1 or 10.
    """
    if end_ts <= start_ts:
        return n_deciles
    frac = (row_ts - start_ts) / (end_ts - start_ts)
    if frac <= 0:
        return 1
    if frac >= 1:
        return n_deciles
    return min(int(frac * n_deciles) + 1, n_deciles)


def should_enter(row_ts: float, price: float,
                 start_ts: float, end_ts: float,
                 config: StrategyConfig = None) -> bool:
    """Return True if this candle qualifies for a YES entry."""
    config = config or StrategyConfig()
    if not (config.price_min < price < config.price_max):
        return False
    return current_decile(row_ts, start_ts, end_ts, config.n_deciles) >= config.decile_min
