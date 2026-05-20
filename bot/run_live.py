"""
Live paper-trading loop.

Three modes:
  --mode mock    Drives the loop from a synthetic tick stream. Used to
                 verify the trader fires correctly without going to the
                 network. Default.
  --mode poll    Polls Kalshi's public REST /markets endpoint every N
                 seconds for live crypto market prices. Requires no
                 authentication. Loops until interrupted.
  --mode ws      WebSocket — STUB. Requires API key + RSA private key
                 for Kalshi's authenticated WS feed. See notes below.

Output:
  bot/results/live_paper.csv  — append-only log of virtual trades.

LIVE-VS-BACKTEST DIVERGENCE
---------------------------
Live cannot know `effective_end_ts` (when trading actually stops). We
fall back to scheduled close_time for decile fractions. For crypto
markets that resolve early, the live signal will fire LATER than the
backtest version — sometimes never. This is intentional, and quantifying
how often it kicks in vs the backtest's effective-end signal is a TODO.

Usage:
  py -m bot.run_live                     # default mock-mode self-test
  py -m bot.run_live --mode poll         # real polling (Ctrl-C to stop)
  py -m bot.run_live --mode poll --interval 60 --duration 600   # 10-min run
"""

import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator, Tuple

import requests

from bot.live_paper import LiveMarket, LivePaperTrader, Tick
from bot.split import KALSHI_DIR
from bot.strategy import StrategyConfig


REST_MARKETS_URL = "https://api.elections.kalshi.com/trade-api/v2/markets"
LIVE_LOG = KALSHI_DIR / "bot" / "results" / "live_paper.csv"


def iso_to_unix(s: str) -> float:
    return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()


# ---------------------------------------------------------------------------
# Mock mode — drives the trader with synthetic ticks for testing
# ---------------------------------------------------------------------------

def mock_stream() -> Iterator[Tuple[LiveMarket, Tick]]:
    """Yields a hand-crafted sequence of (market, tick) pairs that
    exercises both the negative path (rule does NOT fire) and the
    positive path (rule fires)."""
    now = time.time()

    # Market A: lifetime = 100 hours, currently at hour 75 (decile 8).
    # Our default StrategyConfig fires when price > 0.20 in decile >= 7.
    market_a = LiveMarket(
        ticker="MOCK-CRYPTO-A",
        category="Crypto",
        start_ts=now - 75 * 3600,
        scheduled_end_ts=now + 25 * 3600,  # 100h total, 75% elapsed
    )

    # Tick A1: price too low — no fire
    yield market_a, Tick(ts=now, price=0.15, volume=0)

    # Tick A2: price qualifies, decile qualifies — should FIRE
    yield market_a, Tick(ts=now, price=0.42, volume=0)

    # Tick A3: same market, would qualify again — but should be skipped
    # because LivePaperTrader prevents re-entry per market.
    yield market_a, Tick(ts=now + 60, price=0.48, volume=0)

    # Market B: only 10% into lifetime — too early, no fire even at $0.50
    market_b = LiveMarket(
        ticker="MOCK-CRYPTO-B",
        category="Crypto",
        start_ts=now - 10 * 3600,
        scheduled_end_ts=now + 90 * 3600,
    )
    yield market_b, Tick(ts=now, price=0.50, volume=0)


def run_mock(trader: LivePaperTrader) -> int:
    print("[MOCK] Driving trader with synthetic ticks...")
    fired = 0
    for market, tick in mock_stream():
        rec = trader.on_tick(market, tick)
        status = "FIRE" if rec else "skip"
        print(f"  {market.ticker}  ts={tick.ts:.0f}  price=${tick.price:.4f}  -> {status}")
        if rec:
            fired += 1
    print(f"[MOCK] Done. {fired} virtual trade(s) logged.")
    return fired


# ---------------------------------------------------------------------------
# Poll mode — fetches /markets every N seconds, evaluates the rule
# ---------------------------------------------------------------------------

def fetch_open_crypto_markets(max_pages: int = 50) -> Iterator[Tuple[LiveMarket, Tick]]:
    """One pass: hit /markets, filter to open Crypto markets, yield each
    as (market, tick) where tick uses the current yes_ask_dollars price.
    yes_ask is the taker buy price — the most realistic paper-trade signal.

    Kalshi has thousands of open markets; we cap at `max_pages * 100`
    to keep poll cycles bounded. Bump max_pages if you want full coverage.
    """
    cursor = None
    fetched = 0
    pages = 0
    while pages < max_pages:
        pages += 1
        params = {"status": "open", "limit": 100}
        if cursor:
            params["cursor"] = cursor
        try:
            r = requests.get(REST_MARKETS_URL, params=params, timeout=20)
            r.raise_for_status()
            data = r.json()
        except Exception as e:
            print(f"  [!] REST error: {e}")
            return
        markets = data.get("markets", [])
        cursor = data.get("cursor")
        for m in markets:
            # The /markets list doesn't include category; use ticker prefix
            # heuristics or fetch /series for proper categorization. For a
            # quick filter we look for crypto-like prefixes.
            ticker = m.get("ticker", "")
            if not _looks_crypto(ticker, m):
                continue

            open_iso  = m.get("open_time")
            close_iso = m.get("close_time") or m.get("expiration_time")
            # Kalshi 2026 schema returns prices as strings in dollars,
            # e.g. "0.4500". yes_ask = the taker buy price.
            yes_ask   = m.get("yes_ask_dollars")
            if not (open_iso and close_iso and yes_ask):
                continue
            try:
                start_ts = iso_to_unix(open_iso)
                end_ts   = iso_to_unix(close_iso)
                price = float(yes_ask)
            except Exception:
                continue
            if price <= 0:
                continue  # market has no live ask — skip
            yield (
                LiveMarket(ticker=ticker, category="Crypto",
                           start_ts=start_ts, scheduled_end_ts=end_ts),
                Tick(ts=time.time(), price=price, volume=0.0),
            )
            fetched += 1
        if not cursor:
            break
    print(f"  [poll] yielded {fetched} crypto markets across {pages} page(s)")


def _looks_crypto(ticker: str, market_dict: dict) -> bool:
    """Best-effort filter for crypto markets without /series lookup."""
    t = ticker.upper()
    if any(t.startswith(p) for p in (
        "BTC", "ETH", "SOL", "DOGE", "KXBTC", "KXETH", "KXSOL", "KXDOGE",
        "KXAIRDROP", "BTCMAX", "BTCATH", "BTCETHATH",
    )):
        return True
    title = (market_dict.get("title") or "").lower()
    return any(w in title for w in ("bitcoin", "ethereum", "solana", "crypto", "btc", "eth"))


def run_poll(trader: LivePaperTrader, interval: int, duration: int, max_pages: int) -> int:
    deadline = time.time() + duration if duration > 0 else float("inf")
    fired = 0
    cycle = 0
    while time.time() < deadline:
        cycle += 1
        print(f"\n[poll cycle {cycle}  utc={datetime.now(timezone.utc).isoformat()}]", flush=True)
        for market, tick in fetch_open_crypto_markets(max_pages=max_pages):
            rec = trader.on_tick(market, tick)
            if rec:
                fired += 1
                print(f"  FIRE  {market.ticker}  decile={rec['decile_at_entry']}  "
                      f"price=${rec['entry_price']:.4f}  fee=${rec['fee']:.2f}")
        print(f"  cycle {cycle} complete; total fires so far: {fired}")
        if time.time() + interval >= deadline:
            break
        time.sleep(interval)
    print(f"\n[poll] done. {fired} virtual trades logged this run.")
    return fired


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main() -> int:
    ap = argparse.ArgumentParser(description="Live paper-trader for Kalshi crypto markets.")
    ap.add_argument("--mode", choices=("mock", "poll", "ws"), default="mock")
    ap.add_argument("--interval", type=int, default=60,
                    help="poll mode: seconds between REST polls (default 60)")
    ap.add_argument("--duration", type=int, default=0,
                    help="poll mode: total run time in seconds (0 = run until Ctrl-C)")
    ap.add_argument("--max-pages", type=int, default=50,
                    help="poll mode: max /markets pages per cycle (50 pages * 100 = 5000 markets)")
    ap.add_argument("--params", type=Path,
                    default=KALSHI_DIR / "bot" / "results" / "picked_params.json",
                    help="Path to picked_params.json from param search")
    args = ap.parse_args()

    if args.mode == "ws":
        print("[!] WebSocket mode is a stub.")
        print("    Kalshi's WebSocket feed requires API key + RSA-signed auth.")
        print("    The polling mode delivers the same signal at 60s resolution.")
        return 1

    picked = json.loads(args.params.read_text()) if args.params.exists() else {
        "price_min": 0.20, "price_max": 1.00, "decile_min": 7,
        "position_size": 100, "slippage_dollars": 0.01,
    }
    strat = StrategyConfig(
        price_min=float(picked["price_min"]),
        price_max=float(picked["price_max"]),
        decile_min=int(picked["decile_min"]),
    )
    trader = LivePaperTrader(
        strategy=strat,
        log_path=LIVE_LOG,
        position_size=int(picked["position_size"]),
        slippage_dollars=float(picked["slippage_dollars"]),
    )

    print(f"Strategy: price_min={strat.price_min}  price_max={strat.price_max}  "
          f"decile_min={strat.decile_min}")
    print(f"Log:      {LIVE_LOG.relative_to(KALSHI_DIR)}")
    print(f"Mode:     {args.mode}\n")

    if args.mode == "mock":
        fired = run_mock(trader)
        # Verification: at least one trade should fire on the mock stream.
        # If zero, exit non-zero so the test fails loudly.
        return 0 if fired >= 1 else 2
    else:
        return 0 if run_poll(trader, args.interval, args.duration, args.max_pages) >= 0 else 1


if __name__ == "__main__":
    sys.exit(main())
