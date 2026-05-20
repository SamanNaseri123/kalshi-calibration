"""
Test various Kalshi API endpoints to find historical price data.
"""

import requests
import json

BASE_URL = "https://api.elections.kalshi.com/trade-api/v2"

print("=" * 80)
print("TESTING KALSHI PRICE DATA ENDPOINTS")
print("=" * 80)

# Step 1: Get a settled market
print("\n1. Looking for settled/closed markets...")
try:
    # Try different status values
    for status in ["settled", "closed", "finalized", "expired"]:
        params = {"status": status, "limit": 5}
        response = requests.get(f"{BASE_URL}/markets", params=params, timeout=30)

        if response.status_code == 200:
            data = response.json()
            markets = data.get('markets', [])
            print(f"   Status '{status}': {len(markets)} markets")

            if markets and len(markets) > 0:
                print(f"   ✓ Found settled markets with status='{status}'")
                sample = markets[0]
                print(f"      Sample: {sample.get('title', 'N/A')[:60]}")
                print(f"      Ticker: {sample.get('ticker')}")
                print(f"      Status: {sample.get('status')}")
                print(f"      Result: {sample.get('result')}")
                print(f"      Expiration: {sample.get('expiration_time')}")
                break
        else:
            print(f"   Status '{status}': {response.status_code}")

except Exception as e:
    print(f"   ✗ Error: {e}")

# Step 2: Try different price history endpoints
print("\n2. Testing various price history endpoints...")

# Get an active market ticker for testing
response = requests.get(f"{BASE_URL}/markets", params={"status": "active", "limit": 1}, timeout=30)
if response.status_code == 200:
    markets = response.json().get('markets', [])
    if markets:
        ticker = markets[0].get('ticker')
        print(f"   Using active market ticker: {ticker}")

        # Try various endpoint patterns
        endpoints_to_try = [
            f"/markets/{ticker}/history",
            f"/markets/{ticker}/candlesticks",
            f"/markets/{ticker}/trades",
            f"/markets/{ticker}/orderbook/history",
            f"/markets/{ticker}/prices",
            f"/markets/ticker/{ticker}/history",
            f"/candlesticks",
            f"/trades",
            f"/market-history/{ticker}",
        ]

        for endpoint in endpoints_to_try:
            try:
                url = BASE_URL + endpoint
                response = requests.get(url, timeout=30)
                print(f"\n   {endpoint}")
                print(f"      Status: {response.status_code}")

                if response.status_code == 200:
                    data = response.json()
                    print(f"      ✓ SUCCESS! Response keys: {list(data.keys())}")
                    print(f"      Sample data: {json.dumps(data, indent=6)[:300]}...")
                elif response.status_code != 404:
                    print(f"      Response: {response.text[:100]}")

            except Exception as e:
                print(f"      ✗ Error: {e}")

# Step 3: Check the events endpoint for more details
print("\n3. Checking events endpoint for price data...")
try:
    # Get an event ticker
    response = requests.get(f"{BASE_URL}/markets", params={"limit": 1}, timeout=30)
    if response.status_code == 200:
        markets = response.json().get('markets', [])
        if markets:
            event_ticker = markets[0].get('event_ticker')
            print(f"   Using event ticker: {event_ticker}")

            # Try event-based endpoints
            event_endpoints = [
                f"/events/{event_ticker}",
                f"/events/{event_ticker}/markets",
                f"/events/{event_ticker}/history",
            ]

            for endpoint in event_endpoints:
                try:
                    url = BASE_URL + endpoint
                    response = requests.get(url, timeout=30)
                    print(f"\n   {endpoint}")
                    print(f"      Status: {response.status_code}")

                    if response.status_code == 200:
                        data = response.json()
                        print(f"      ✓ Response keys: {list(data.keys())}")

                except Exception as e:
                    print(f"      ✗ Error: {e}")

except Exception as e:
    print(f"   ✗ Error: {e}")

# Step 4: Check the series endpoint for aggregated data
print("\n4. Checking series endpoint...")
try:
    response = requests.get(f"{BASE_URL}/series", params={"limit": 1}, timeout=30)
    if response.status_code == 200:
        series_list = response.json().get('series', [])
        if series_list:
            series_ticker = series_list[0].get('ticker')
            print(f"   Using series ticker: {series_ticker}")

            # Get series detail
            response = requests.get(f"{BASE_URL}/series/{series_ticker}", timeout=30)
            print(f"   Series detail status: {response.status_code}")

            if response.status_code == 200:
                data = response.json()
                print(f"   ✓ Series structure: {json.dumps(data, indent=6)[:500]}...")

except Exception as e:
    print(f"   ✗ Error: {e}")

# Step 5: Look at the full market detail
print("\n5. Getting full market detail...")
try:
    response = requests.get(f"{BASE_URL}/markets", params={"limit": 1}, timeout=30)
    if response.status_code == 200:
        markets = response.json().get('markets', [])
        if markets:
            ticker = markets[0].get('ticker')

            response = requests.get(f"{BASE_URL}/markets/{ticker}", timeout=30)
            print(f"   Market detail status: {response.status_code}")

            if response.status_code == 200:
                data = response.json()
                market = data.get('market', {})

                print(f"\n   ✓ Full market structure:")
                for key in sorted(market.keys()):
                    value = market[key]
                    if isinstance(value, str) and len(value) > 60:
                        print(f"      {key}: {value[:60]}...")
                    elif isinstance(value, (list, dict)):
                        print(f"      {key}: {type(value).__name__} with {len(value)} items")
                    else:
                        print(f"      {key}: {value}")

except Exception as e:
    print(f"   ✗ Error: {e}")

print("\n" + "=" * 80)
print("RECOMMENDATIONS")
print("=" * 80)
print("""
Based on the results above:
1. If we found a price history endpoint, we can use that for historical data
2. If not, we may need to use current bid/ask prices or look for websocket APIs
3. Check Kalshi documentation for official historical data access methods
""")
