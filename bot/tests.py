"""
Quick unit tests for strategy + fees. No pytest dependency.
Run from the kalshi/ folder:
    py -m bot.tests
or directly:
    py bot/tests.py
"""

import sys
from pathlib import Path

# Allow running directly with `py bot/tests.py`
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from bot.strategy import current_decile, should_enter, StrategyConfig
from bot.fees import trading_fee, fee_rate_for_ticker, KALSHI_TAKER_RATE_INDEX


# ---------------------------------------------------------------------------
# current_decile
# ---------------------------------------------------------------------------
# 100-second market: start_ts=0, end_ts=100. Decile k covers [10*(k-1), 10*k).
assert current_decile(0,    0, 100) == 1
assert current_decile(9,    0, 100) == 1
assert current_decile(10,   0, 100) == 2
assert current_decile(59,   0, 100) == 6
assert current_decile(60,   0, 100) == 7   # decile 7 boundary
assert current_decile(69,   0, 100) == 7
assert current_decile(70,   0, 100) == 8
assert current_decile(99,   0, 100) == 10
assert current_decile(100,  0, 100) == 10  # frac == 1 clamps to last decile
assert current_decile(150,  0, 100) == 10  # past end clamps
assert current_decile(-5,   0, 100) == 1   # before start clamps
# Degenerate range: end <= start
assert current_decile(50,   100, 100) == 10
assert current_decile(50,   100, 50)  == 10
print("[OK] current_decile")


# ---------------------------------------------------------------------------
# should_enter (default config: price_min=0.20, price_max=1.00, decile_min=7)
# ---------------------------------------------------------------------------
# Late market (decile 8), price 0.50 -> enter
assert should_enter(80, 0.50, 0, 100) is True
# Early market (decile 3), price 0.50 -> no
assert should_enter(20, 0.50, 0, 100) is False
# Late market, price 0.15 -> no (below threshold)
assert should_enter(80, 0.15, 0, 100) is False
# Late market, exactly 0.20 -> no (strict >)
assert should_enter(80, 0.20, 0, 100) is False
# Late market, 0.21 -> yes
assert should_enter(80, 0.21, 0, 100) is True
# Decile 7 (lower boundary) -> yes
assert should_enter(60, 0.50, 0, 100) is True
# Decile 6 (just below boundary) -> no
assert should_enter(59, 0.50, 0, 100) is False
# Decile 10 (deep late) -> yes
assert should_enter(95, 0.30, 0, 100) is True
# Price exactly 1.0 -> no (strict <)
assert should_enter(80, 1.00, 0, 100) is False
# Price 0.99 -> yes
assert should_enter(80, 0.99, 0, 100) is True

# Custom config: tighter price band
strict = StrategyConfig(price_min=0.30, price_max=0.80, decile_min=8)
assert should_enter(80, 0.50, 0, 100, strict) is True
assert should_enter(70, 0.50, 0, 100, strict) is True   # decile 8 boundary
assert should_enter(69, 0.50, 0, 100, strict) is False  # decile 7 fails strict.decile_min
assert should_enter(80, 0.85, 0, 100, strict) is False  # above price_max
assert should_enter(80, 0.25, 0, 100, strict) is False  # below price_min
print("[OK] should_enter")


# ---------------------------------------------------------------------------
# trading_fee
# ---------------------------------------------------------------------------
# 100 contracts at $0.50:
#   raw = 0.07 * 100 * 0.5 * 0.5 * 100 = 175.0  ->  ceil/100 = $1.75
assert trading_fee(100, 0.50) == 1.75, trading_fee(100, 0.50)

# 1 contract at $0.20:
#   raw = 0.07 * 1 * 0.2 * 0.8 * 100 = 1.12  ->  ceil/100 = $0.02
assert trading_fee(1, 0.20) == 0.02, trading_fee(1, 0.20)

# 100 contracts at $0.20:
#   raw = 0.07 * 100 * 0.2 * 0.8 * 100 = 112.0  ->  $1.12
assert trading_fee(100, 0.20) == 1.12, trading_fee(100, 0.20)

# 100 contracts at $0.95:
#   raw = 0.07 * 100 * 0.95 * 0.05 * 100 = 33.25  ->  ceil/100 = $0.34
assert trading_fee(100, 0.95) == 0.34, trading_fee(100, 0.95)

# Edge prices: exactly 0 or 1 -> no fee (no risk)
assert trading_fee(100, 0.0) == 0.0
assert trading_fee(100, 1.0) == 0.0

# Zero / negative contracts -> no fee
assert trading_fee(0, 0.5) == 0.0
assert trading_fee(-10, 0.5) == 0.0

# --- Cross-check the PDF's taker fee table for 100 contracts (page 4-5) ---
# (price -> expected $ fee for 100 contracts, from the official table)
pdf_taker_100 = {
    0.01: 0.07, 0.05: 0.34, 0.10: 0.63, 0.15: 0.90, 0.20: 1.12,
    0.25: 1.32, 0.30: 1.47, 0.35: 1.60, 0.40: 1.68, 0.45: 1.74,
    0.50: 1.75, 0.55: 1.74, 0.60: 1.68, 0.65: 1.60, 0.70: 1.47,
    0.75: 1.32, 0.80: 1.12, 0.85: 0.90, 0.90: 0.63, 0.95: 0.34, 0.99: 0.07,
}
for p, expected in pdf_taker_100.items():
    got = trading_fee(100, p)
    assert got == expected, f"taker 100@${p}: expected ${expected}, got ${got}"
print(f"[OK] trading_fee taker 100ct table ({len(pdf_taker_100)} rows match PDF)")

# --- Maker fee: PDF formula is 0.0175 * C * P * (1-P) (= 25% of taker) ---
# 100 contracts at $0.50, maker: 0.0175 * 100 * 0.5 * 0.5 = 0.4375 -> $0.44
assert trading_fee(100, 0.50, maker=True) == 0.44
# 100 contracts at $0.20, maker: 0.0175 * 100 * 0.2 * 0.8 = 0.28 -> $0.28
assert trading_fee(100, 0.20, maker=True) == 0.28
# Maker should always be <= 25%-rounded-up of taker
for n, p in [(100, 0.50), (100, 0.20), (100, 0.95), (1, 0.50)]:
    taker = trading_fee(n, p, maker=False)
    maker = trading_fee(n, p, maker=True)
    assert maker <= taker, f"maker > taker at {n}@${p}"
print("[OK] trading_fee maker discount")

# --- Index markets (S&P 500 / NASDAQ-100): half-rate per PDF page 6-7 ---
pdf_index_100 = {
    0.01: 0.04, 0.05: 0.17, 0.10: 0.32, 0.15: 0.45, 0.20: 0.56,
    0.25: 0.66, 0.30: 0.74, 0.35: 0.80, 0.40: 0.84, 0.45: 0.87,
    0.50: 0.88, 0.55: 0.87, 0.60: 0.84, 0.65: 0.80, 0.70: 0.74,
    0.75: 0.66, 0.80: 0.56, 0.85: 0.45, 0.90: 0.32, 0.95: 0.17, 0.99: 0.04,
}
for p, expected in pdf_index_100.items():
    got = trading_fee(100, p, taker_rate=KALSHI_TAKER_RATE_INDEX)
    assert got == expected, f"index 100@${p}: expected ${expected}, got ${got}"
print(f"[OK] trading_fee index 100ct table ({len(pdf_index_100)} rows match PDF)")

# --- fee_rate_for_ticker dispatch ---
assert fee_rate_for_ticker("BTCATH-24-APR30-73265.12") == 0.07    # crypto = standard
assert fee_rate_for_ticker("KXPRES-2028") == 0.07                  # politics = standard
assert fee_rate_for_ticker("INXD-25DEC31-6000") == 0.035           # S&P
assert fee_rate_for_ticker("INXM-25DEC-5500") == 0.035             # S&P monthly
assert fee_rate_for_ticker("NASDAQ100D-25DEC31") == 0.035          # NASDAQ
assert fee_rate_for_ticker("inxd-foo") == 0.035                    # case-insensitive
assert fee_rate_for_ticker("") == 0.07                             # empty -> default
assert fee_rate_for_ticker(None) == 0.07                           # None -> default
print("[OK] fee_rate_for_ticker dispatch")


print("\nAll tests passed.")
