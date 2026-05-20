"""
Explore Kalshi API structure to understand available endpoints and data format.
"""

import requests
import json

# Kalshi API base URL (public API, no auth needed for public data)
BASE_URL = "https://api.elections.kalshi.com/trade-api/v2"

print("=" * 80)
print("EXPLORING KALSHI API")
print("=" * 80)

# Test 1: Get list of markets
print("\n1. Fetching list of markets...")
try:
    response = requests.get(f"{BASE_URL}/markets", timeout=30)
    print(f"   Status: {response.status_code}")

    if response.status_code == 200:
        data = response.json()
        markets = data.get('markets', [])
        print(f"   ✓ Got {len(markets)} markets")

        if markets:
            print(f"\n   Sample market structure:")
            sample = markets[0]
            for key, value in sample.items():
                if isinstance(value, str) and len(str(value)) > 100:
                    print(f"      {key}: {str(value)[:100]}...")
                else:
                    print(f"      {key}: {value}")
    else:
        print(f"   Error: {response.text}")

except Exception as e:
    print(f"   ✗ Error: {e}")

# Test 2: Check if there are categories/filters
print("\n2. Testing market filters...")
try:
    # Try with status filter
    params = {
        "status": "open",
        "limit": 5
    }
    response = requests.get(f"{BASE_URL}/markets", params=params, timeout=30)
    print(f"   Status with 'open' filter: {response.status_code}")

    if response.status_code == 200:
        data = response.json()
        markets = data.get('markets', [])
        print(f"   ✓ Got {len(markets)} open markets")

        if markets:
            print(f"\n   Available fields in market:")
            print(f"      {list(markets[0].keys())}")

            # Check for category/series information
            m = markets[0]
            print(f"\n   Sample market details:")
            print(f"      Ticker: {m.get('ticker', 'N/A')}")
            print(f"      Title: {m.get('title', 'N/A')[:60]}")
            print(f"      Category: {m.get('category', 'N/A')}")
            print(f"      Series: {m.get('series_ticker', 'N/A')}")
            print(f"      Status: {m.get('status', 'N/A')}")
            print(f"      Close time: {m.get('close_time', 'N/A')}")

except Exception as e:
    print(f"   ✗ Error: {e}")

# Test 3: Check historical price data for a market
print("\n3. Testing historical price data...")
try:
    # First get a market ticker
    response = requests.get(f"{BASE_URL}/markets", params={"limit": 1}, timeout=30)
    if response.status_code == 200:
        data = response.json()
        markets = data.get('markets', [])

        if markets:
            ticker = markets[0].get('ticker')
            print(f"   Using market ticker: {ticker}")

            # Try to get price history
            history_url = f"{BASE_URL}/markets/{ticker}/history"
            response = requests.get(history_url, timeout=30)
            print(f"   History endpoint status: {response.status_code}")

            if response.status_code == 200:
                history_data = response.json()
                print(f"   ✓ History data structure:")
                print(f"      {json.dumps(history_data, indent=6)[:500]}...")
            else:
                print(f"   Response: {response.text[:200]}")

except Exception as e:
    print(f"   ✗ Error: {e}")

# Test 4: Check for series/events
print("\n4. Checking for series/events grouping...")
try:
    response = requests.get(f"{BASE_URL}/series", timeout=30)
    print(f"   Series endpoint status: {response.status_code}")

    if response.status_code == 200:
        data = response.json()
        series = data.get('series', [])
        print(f"   ✓ Got {len(series)} series")

        if series:
            print(f"\n   Sample series:")
            for i, s in enumerate(series[:5]):
                print(f"      {i+1}. {s.get('ticker', 'N/A')}: {s.get('title', 'N/A')[:60]}")
                print(f"         Category: {s.get('category', 'N/A')}")
    else:
        print(f"   Response: {response.text[:200]}")

except Exception as e:
    print(f"   ✗ Error: {e}")

print("\n" + "=" * 80)
print("EXPLORATION COMPLETE")
print("=" * 80)
