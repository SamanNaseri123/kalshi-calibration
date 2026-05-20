"""
Kalshi fee model — verified against the official Feb 5, 2026 schedule
(kalshi-fee-schedule.pdf).

Standard markets (crypto, politics, etc.):
    taker fee = round_up_to_cent(0.07   * C * P * (1 - P))
    maker fee = round_up_to_cent(0.0175 * C * P * (1 - P))   (= 25% of taker)

Special-rate markets — S&P 500 and NASDAQ-100 only — use HALF rates:
    taker fee = round_up_to_cent(0.035  * C * P * (1 - P))
    Tickers: anything starting with INX* (S&P) or NASDAQ100*

Other fees:
  - Settlement: $0 (in-the-money YES pays $1 at expiry, no fee)
  - Membership: $0
  - ACH deposits/withdrawals: $0
  - Wire deposits: $0 (Kalshi side); withdrawals only above $500k
  - Debit card deposits: up to 2%
  - Crypto deposit/withdrawal: third-party processor fees apply

Slippage from the order book is modeled separately in backtest.py
(entry_price = candle_mean + slippage_cents). This module covers ONLY
the trading fee component.

Source: https://kalshi.com/docs/kalshi-fee-schedule.pdf  (Feb 5, 2026)
"""

import math

KALSHI_TAKER_RATE_STANDARD = 0.07     # general markets
KALSHI_TAKER_RATE_INDEX    = 0.035    # S&P 500 (INX*) and NASDAQ-100 markets
KALSHI_MAKER_DISCOUNT      = 0.25     # maker fee = taker fee * this (PDF: 0.0175 = 0.07 * 0.25)


def fee_rate_for_ticker(ticker: str) -> float:
    """Return the taker fee rate for a given Kalshi market ticker.

    Per PDF page 6: S&P500 (INX*) and NASDAQ-100 (NASDAQ100*) markets get
    the half-rate (0.035). Everything else uses the standard rate (0.07).
    """
    if not ticker:
        return KALSHI_TAKER_RATE_STANDARD
    t = ticker.upper()
    if t.startswith("INX") or t.startswith("NASDAQ100"):
        return KALSHI_TAKER_RATE_INDEX
    return KALSHI_TAKER_RATE_STANDARD


def trading_fee(n_contracts: int, price: float,
                maker: bool = False,
                taker_rate: float = KALSHI_TAKER_RATE_STANDARD,
                maker_discount: float = KALSHI_MAKER_DISCOUNT) -> float:
    """Trading fee in dollars, rounded UP to the next cent (per the PDF).

    Args:
        n_contracts: contract count, must be > 0 to incur a fee.
        price: trade price in (0, 1). At 0 or 1 there's no risk so fee is 0.
        maker: if True, apply the maker discount (resting limit orders).
               Default False = taker (crossing-the-spread fills).
        taker_rate: rate constant. Default 0.07 (standard markets).
                    Pass 0.035 for INX*/NASDAQ100*, or use
                    `fee_rate_for_ticker(ticker)` to pick automatically.
        maker_discount: maker fee = taker fee * this (default 0.25).

    Returns:
        Dollars as float, e.g. 1.75 for $1.75.
    """
    if n_contracts <= 0 or price <= 0 or price >= 1:
        return 0.0
    rate = taker_rate * (maker_discount if maker else 1.0)
    raw_cents = rate * n_contracts * price * (1.0 - price) * 100.0
    # Absorb IEEE-754 noise (e.g. 175.00000000000003) before ceil rounds it up.
    raw_cents = round(raw_cents, 9)
    return math.ceil(raw_cents) / 100.0
