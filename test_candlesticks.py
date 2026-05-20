"""
Test Kalshi candlestick/OHLC endpoints for historical price data.
"""

import requests
import json

BASE_URL = "https://api.elections.kalshi.com/trade-api/v2"

print("=" * 80)
print("TESTING KALSHI CANDLESTICK ENDPOINTS")
print("=" * 80)

# Step 1: Get any market (don't filter by volume first)
print("\n1. Getting a settled market...")
response = requests.get(f"{BASE_URL}/markets", params={"status": "settled", "limit": 10}, timeout=30)

if response.status_code == 200:
    markets = response.json().get('markets', [])
    print(f"   Found {len(markets)} settled markets")

    if markets:
        # Just use the first one
        market = markets[0]
        ticker = market.get('ticker')

        print(f"   Testing market: {ticker}")
        print(f"   Title: {market.get('title', 'N/A')[:60]}")
        print(f"   Volume: {market.get('volume', 0)}")
        print(f"   Status: {market.get('status')}")

        # Step 2: Try various candlestick endpoint patterns
        print("\n2. Testing candlestick endpoints...")

        candlestick_endpoints = [
            # Direct ticker endpoints
            (f"/markets/{ticker}/candlesticks", {}),
            (f"/markets/{ticker}/ohlc", {}),
            (f"/markets/{ticker}/klines", {}),
            (f"/candlesticks/{ticker}", {}),

            # With time parameters
            (f"/markets/{ticker}/candlesticks", {"period": "1h"}),
            (f"/markets/{ticker}/candlesticks", {"interval": "1h"}),
            (f"/markets/{ticker}/candlesticks", {"timeframe": "1h"}),
            (f"/markets/{ticker}/candlesticks", {"resolution": "60"}),

            # Different time periods
            (f"/markets/{ticker}/candlesticks", {"period": "1d"}),
            (f"/markets/{ticker}/candlesticks", {"period": "5m"}),
            (f"/markets/{ticker}/candlesticks", {"interval": "day"}),
            (f"/markets/{ticker}/candlesticks", {"interval": "hour"}),

            # Generic endpoints with ticker param
            ("/candlesticks", {"ticker": ticker}),
            ("/candlesticks", {"market": ticker}),
            ("/candlesticks", {"ticker": ticker, "interval": "1h"}),

            # Series-based candlesticks
            ("/series/candlesticks", {"ticker": ticker}),
        ]

        for endpoint, params in candlestick_endpoints:
            try:
                url = BASE_URL + endpoint
                response = requests.get(url, params=params, timeout=30)

                param_str = f"?{params}" if params else ""
                print(f"\n   {endpoint}{param_str}")
                print(f"      Status: {response.status_code}")

                if response.status_code == 200:
                    data = response.json()
                    print(f"      ✓ SUCCESS! Response keys: {list(data.keys())}")

                    # Show structure
                    print(f"      Data preview:")
                    print(f"      {json.dumps(data, indent=6)[:500]}...")

                    # If we found candlesticks, show the structure
                    if 'candlesticks' in data or 'candles' in data or 'data' in data:
                        key = 'candlesticks' if 'candlesticks' in data else ('candles' if 'candles' in data else 'data')
                        candles = data[key]
                        if candles and len(candles) > 0:
                            print(f"\n      ✓ Found {len(candles)} candlesticks!")
                            print(f"      First candle: {candles[0]}")
                            if len(candles) > 1:
                                print(f"      Last candle: {candles[-1]}")
                            break

                elif response.status_code == 404:
                    pass  # Expected for wrong endpoints
                else:
                    print(f"      Response: {response.text[:200]}")

            except Exception as e:
                print(f"      ✗ Error: {e}")

# Step 3: Try with an active market
print("\n\n3. Testing with active market...")
response = requests.get(f"{BASE_URL}/markets", params={"limit": 10}, timeout=30)

if response.status_code == 200:
    markets = response.json().get('markets', [])
    print(f"   Found {len(markets)} open markets")

    if markets:
        market = markets[0]
        ticker = market.get('ticker')

        print(f"   Active market: {ticker}")
        print(f"   Title: {market.get('title', 'N/A')[:60]}")
        print(f"   Volume: {market.get('volume', 0)}")

        # Try the most common patterns
        test_endpoints = [
            (f"/markets/{ticker}/candlesticks", {}),
            (f"/markets/{ticker}/candlesticks", {"period": "1h"}),
            ("/candlesticks", {"ticker": ticker}),
        ]

        for endpoint, params in test_endpoints:
            try:
                url = BASE_URL + endpoint
                response = requests.get(url, params=params, timeout=30)

                param_str = f"?{params}" if params else ""
                print(f"\n   {endpoint}{param_str}")
                print(f"      Status: {response.status_code}")

                if response.status_code == 200:
                    data = response.json()
                    print(f"      ✓ SUCCESS! Keys: {list(data.keys())}")
                    print(f"      {json.dumps(data, indent=6)[:400]}...")

            except Exception as e:
                print(f"      ✗ Error: {e}")

print("\n" + "=" * 80)
print("CONCLUSION")
print("=" * 80)
print("""
If candlestick endpoints exist, they would provide:
- OHLC data (Open, High, Low, Close prices)
- Volume information
- Aggregated time intervals (1m, 5m, 1h, 1d, etc.)

This is much better than individual trades for historical analysis!
""")
