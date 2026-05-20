"""
Test if Kalshi has a trades/orderbook snapshot endpoint that could give us price data.
"""

import requests
import json

BASE_URL = "https://api.elections.kalshi.com/trade-api/v2"

print("=" * 80)
print("TESTING TRADES AND ORDERBOOK ENDPOINTS")
print("=" * 80)

# Get a settled market
print("\n1. Getting a settled market...")
response = requests.get(f"{BASE_URL}/markets", params={"status": "settled", "limit": 1}, timeout=30)

if response.status_code == 200:
    markets = response.json().get('markets', [])
    if markets:
        settled_ticker = markets[0].get('ticker')
        print(f"   Settled market: {settled_ticker}")
        print(f"   Title: {markets[0].get('title', 'N/A')[:60]}")
        print(f"   Status: {markets[0].get('status')}")
        print(f"   Result: {markets[0].get('result')}")

        # Try trades endpoint
        print(f"\n2. Testing trades endpoint...")
        endpoints = [
            f"/markets/trades",  # Generic trades
            f"/trades",
            f"/markets/{settled_ticker}/trades",
            f"/portfolio/fills",  # Might need auth
        ]

        for endpoint in endpoints:
            try:
                # Try with ticker as param if not in path
                if settled_ticker not in endpoint:
                    params = {"ticker": settled_ticker, "limit": 10}
                else:
                    params = {"limit": 10}

                url = BASE_URL + endpoint
                response = requests.get(url, params=params, timeout=30)

                print(f"\n   {endpoint}")
                print(f"      Status: {response.status_code}")

                if response.status_code == 200:
                    data = response.json()
                    print(f"      ✓ SUCCESS! Keys: {list(data.keys())}")
                    print(f"      Data preview: {json.dumps(data, indent=6)[:400]}...")

                    # If we got trades, show the structure
                    if 'trades' in data or 'fills' in data:
                        trades_key = 'trades' if 'trades' in data else 'fills'
                        trades = data[trades_key]
                        if trades and len(trades) > 0:
                            print(f"\n      Trade structure:")
                            for key, value in trades[0].items():
                                print(f"         {key}: {value}")

                elif response.status_code != 404:
                    print(f"      Error: {response.text[:150]}")

            except Exception as e:
                print(f"      ✗ Error: {e}")

# Get an active market
print("\n\n3. Testing with active market...")
response = requests.get(f"{BASE_URL}/markets", params={"status": "active", "limit": 1}, timeout=30)

if response.status_code == 200:
    markets = response.json().get('markets', [])
    if markets:
        active_ticker = markets[0].get('ticker')
        print(f"   Active market: {active_ticker}")
        print(f"   Title: {markets[0].get('title', 'N/A')[:60]}")

        # Try orderbook endpoint
        print(f"\n4. Testing orderbook endpoint...")
        orderbook_endpoints = [
            f"/markets/{active_ticker}/orderbook",
            f"/orderbook/{active_ticker}",
            f"/markets/{active_ticker}/book",
        ]

        for endpoint in orderbook_endpoints:
            try:
                url = BASE_URL + endpoint
                response = requests.get(url, timeout=30)

                print(f"\n   {endpoint}")
                print(f"      Status: {response.status_code}")

                if response.status_code == 200:
                    data = response.json()
                    print(f"      ✓ SUCCESS! Keys: {list(data.keys())}")
                    print(f"      Data preview: {json.dumps(data, indent=6)[:400]}...")

            except Exception as e:
                print(f"      ✗ Error: {e}")

# Check if there's a public trades feed
print("\n\n5. Checking for public market data feeds...")
public_endpoints = [
    "/markets/tickers",
    "/public/markets",
    "/exchange/markets",
    "/market-snapshots",
    "/candlesticks",
]

for endpoint in public_endpoints:
    try:
        url = BASE_URL + endpoint
        response = requests.get(url, params={"limit": 1}, timeout=30)

        print(f"\n   {endpoint}")
        print(f"      Status: {response.status_code}")

        if response.status_code == 200:
            data = response.json()
            print(f"      ✓ SUCCESS! Keys: {list(data.keys())}")

    except Exception as e:
        print(f"      ✗ Error: {e}")

print("\n" + "=" * 80)
print("SUMMARY")
print("=" * 80)
print("""
If we found a trades or orderbook endpoint, we can use that.
Otherwise, we may need to:
1. Use only current bid/ask prices from market snapshots
2. Check if Kalshi requires authentication for historical data
3. Look into their WebSocket API for real-time data collection
""")
