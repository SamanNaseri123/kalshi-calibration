"""
Test the /markets/trades endpoint with different parameters to get historical data.
"""

import requests
import json

BASE_URL = "https://api.elections.kalshi.com/trade-api/v2"

print("=" * 80)
print("TESTING /markets/trades ENDPOINT")
print("=" * 80)

# Test 1: Get trades for active markets with high volume
print("\n1. Finding active markets with volume...")
response = requests.get(
    f"{BASE_URL}/markets",
    params={"status": "active", "limit": 20},
    timeout=30
)

if response.status_code == 200:
    markets = response.json().get('markets', [])

    # Find markets with volume
    markets_with_volume = [m for m in markets if m.get('volume', 0) > 0]
    print(f"   Found {len(markets_with_volume)} markets with volume > 0")

    if markets_with_volume:
        # Sort by volume
        markets_with_volume.sort(key=lambda x: x.get('volume', 0), reverse=True)

        print(f"\n   Top 3 markets by volume:")
        for i, m in enumerate(markets_with_volume[:3]):
            print(f"      {i+1}. {m.get('title', 'N/A')[:60]}")
            print(f"         Ticker: {m.get('ticker')}")
            print(f"         Volume: {m.get('volume')}")
            print(f"         Volume 24h: {m.get('volume_24h')}")

        # Test trades endpoint with the highest volume market
        print(f"\n2. Getting trades for highest volume market...")
        ticker = markets_with_volume[0].get('ticker')

        # Try different parameter combinations
        param_combinations = [
            {"ticker": ticker},
            {"ticker": ticker, "limit": 100},
            {"ticker": ticker, "limit": 1000},
            {"market_ticker": ticker, "limit": 100},
            {"cursor": "", "limit": 100, "ticker": ticker},
        ]

        for params in param_combinations:
            try:
                response = requests.get(f"{BASE_URL}/markets/trades", params=params, timeout=30)
                print(f"\n   Params: {params}")
                print(f"   Status: {response.status_code}")

                if response.status_code == 200:
                    data = response.json()
                    trades = data.get('trades', [])
                    cursor = data.get('cursor', '')

                    print(f"   ✓ Got {len(trades)} trades")
                    print(f"   Cursor: {cursor}")

                    if trades:
                        print(f"\n   First trade structure:")
                        for key, value in trades[0].items():
                            print(f"      {key}: {value}")

                        print(f"\n   Last trade structure:")
                        for key, value in trades[-1].items():
                            print(f"      {key}: {value}")
                        break
                else:
                    print(f"   Error: {response.text[:150]}")

            except Exception as e:
                print(f"   ✗ Error: {e}")
    else:
        print(f"   ✗ No markets with volume found!")

# Test 2: Try without ticker filter to see all recent trades
print("\n\n3. Getting all recent trades (no ticker filter)...")
try:
    response = requests.get(
        f"{BASE_URL}/markets/trades",
        params={"limit": 100},
        timeout=30
    )

    print(f"   Status: {response.status_code}")

    if response.status_code == 200:
        data = response.json()
        trades = data.get('trades', [])

        print(f"   ✓ Got {len(trades)} trades across all markets")

        if trades:
            print(f"\n   Sample trade:")
            sample = trades[0]
            for key, value in sample.items():
                print(f"      {key}: {value}")

            # Group by ticker to see which markets have trades
            tickers = {}
            for trade in trades:
                ticker = trade.get('ticker')
                if ticker:
                    tickers[ticker] = tickers.get(ticker, 0) + 1

            print(f"\n   Trades by market (top 5):")
            sorted_tickers = sorted(tickers.items(), key=lambda x: x[1], reverse=True)
            for ticker, count in sorted_tickers[:5]:
                print(f"      {ticker}: {count} trades")

except Exception as e:
    print(f"   ✗ Error: {e}")

# Test 3: Check if we can get trades for settled markets
print("\n\n4. Testing trades for settled markets...")
response = requests.get(
    f"{BASE_URL}/markets",
    params={"status": "settled", "limit": 10},
    timeout=30
)

if response.status_code == 200:
    settled_markets = response.json().get('markets', [])

    # Find one with volume
    markets_with_volume = [m for m in settled_markets if m.get('volume', 0) > 0]

    if markets_with_volume:
        ticker = markets_with_volume[0].get('ticker')
        print(f"   Testing settled market: {ticker}")
        print(f"   Volume: {markets_with_volume[0].get('volume')}")

        response = requests.get(
            f"{BASE_URL}/markets/trades",
            params={"ticker": ticker, "limit": 100},
            timeout=30
        )

        print(f"   Status: {response.status_code}")

        if response.status_code == 200:
            data = response.json()
            trades = data.get('trades', [])
            print(f"   ✓ Got {len(trades)} trades for settled market")

            if trades:
                print(f"\n   First trade: {trades[0]}")
                print(f"   Last trade: {trades[-1]}")

print("\n" + "=" * 80)
print("CONCLUSION")
print("=" * 80)
print("""
Based on the trades endpoint:
- If we can get historical trades, we can reconstruct price history
- Each trade has a timestamp and price
- We can build a time series from the trades data
""")
