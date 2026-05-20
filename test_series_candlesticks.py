"""
Test the correct Kalshi candlestick endpoint with series ticker.
Based on official documentation: /series/{series_ticker}/markets/{ticker}/candlesticks
"""

import requests
import json
from datetime import datetime, timedelta

BASE_URL = "https://api.elections.kalshi.com/trade-api/v2"

print("=" * 80)
print("TESTING KALSHI CANDLESTICK ENDPOINT (WITH SERIES)")
print("=" * 80)

# Step 1: Get a market with its event/series info
print("\n1. Getting a settled market with event info...")
response = requests.get(f"{BASE_URL}/markets", params={"status": "settled", "limit": 10}, timeout=30)

if response.status_code == 200:
    markets = response.json().get('markets', [])
    print(f"   Found {len(markets)} settled markets")

    if markets:
        market = markets[0]
        ticker = market.get('ticker')
        event_ticker = market.get('event_ticker')

        print(f"\n   Market details:")
        print(f"   Ticker: {ticker}")
        print(f"   Event ticker: {event_ticker}")
        print(f"   Title: {market.get('title', 'N/A')[:60]}")
        print(f"   Status: {market.get('status')}")

        # Extract series ticker from event ticker
        # Event tickers often look like: KXPARDONANYONE-2025JAN
        # Series ticker would be: KXPARDONANYONE
        if event_ticker:
            series_ticker = event_ticker.split('-')[0]
            print(f"   Series ticker (extracted): {series_ticker}")

            # Step 2: Test the correct endpoint format
            print(f"\n2. Testing candlestick endpoint with series...")

            # Calculate time range (last 30 days)
            end_ts = int(datetime.now().timestamp())
            start_ts = int((datetime.now() - timedelta(days=30)).timestamp())

            # Try different endpoint formats based on documentation
            test_patterns = [
                f"/series/{series_ticker}/markets/{ticker}/candlesticks",
                f"/markets/{ticker}/candlesticks",  # Maybe it works without series too
            ]

            for endpoint in test_patterns:
                print(f"\n   Testing: {endpoint}")

                # Try different time intervals
                for period_interval in [1, 60, 1440]:
                    params = {
                        "period_interval": period_interval,
                        "start_ts": start_ts,
                        "end_ts": end_ts
                    }

                    try:
                        url = BASE_URL + endpoint
                        response = requests.get(url, params=params, timeout=30)

                        print(f"      Period {period_interval} min: Status {response.status_code}")

                        if response.status_code == 200:
                            data = response.json()
                            print(f"      ✓ SUCCESS!")
                            print(f"      Response keys: {list(data.keys())}")

                            # Check for candlesticks
                            if 'candlesticks' in data:
                                candles = data['candlesticks']
                                print(f"      ✓ Got {len(candles)} candlesticks!")

                                if candles:
                                    print(f"\n      First candlestick:")
                                    print(f"      {json.dumps(candles[0], indent=6)}")

                                    if len(candles) > 1:
                                        print(f"\n      Last candlestick:")
                                        print(f"      {json.dumps(candles[-1], indent=6)}")

                                    # Success! Break out
                                    break
                        elif response.status_code != 404:
                            print(f"      Error: {response.text[:200]}")

                    except Exception as e:
                        print(f"      ✗ Error: {e}")

                # If we got success, try without time params
                print(f"\n   Testing without time parameters...")
                try:
                    url = BASE_URL + endpoint
                    response = requests.get(url, timeout=30)

                    print(f"      Status: {response.status_code}")

                    if response.status_code == 200:
                        data = response.json()
                        print(f"      ✓ SUCCESS!")
                        print(f"      Keys: {list(data.keys())}")

                        if 'candlesticks' in data:
                            candles = data['candlesticks']
                            print(f"      ✓ Got {len(candles)} candlesticks (default params)")

                except Exception as e:
                    print(f"      ✗ Error: {e}")

# Step 3: Test with active market
print("\n\n3. Testing with active market...")
response = requests.get(f"{BASE_URL}/markets", params={"limit": 5}, timeout=30)

if response.status_code == 200:
    markets = response.json().get('markets', [])
    print(f"   Found {len(markets)} open markets")

    if markets:
        market = markets[0]
        ticker = market.get('ticker')
        event_ticker = market.get('event_ticker')

        print(f"\n   Market: {ticker}")
        print(f"   Event: {event_ticker}")
        print(f"   Title: {market.get('title', 'N/A')[:60]}")

        if event_ticker:
            series_ticker = event_ticker.split('-')[0]
            print(f"   Series: {series_ticker}")

            # Try the endpoint
            endpoint = f"/series/{series_ticker}/markets/{ticker}/candlesticks"
            url = BASE_URL + endpoint

            print(f"\n   Testing: {endpoint}")

            # Try with 1 hour interval and proper time range
            end_ts = int(datetime.now().timestamp())
            start_ts = int((datetime.now() - timedelta(days=7)).timestamp())  # Last 7 days

            params = {
                "period_interval": 60,
                "start_ts": start_ts,
                "end_ts": end_ts
            }

            try:
                response = requests.get(url, params=params, timeout=30)
                print(f"      Status: {response.status_code}")

                if response.status_code == 200:
                    data = response.json()
                    print(f"      ✓ SUCCESS!")
                    print(f"      Keys: {list(data.keys())}")

                    if 'candlesticks' in data:
                        candles = data['candlesticks']
                        print(f"      ✓ Got {len(candles)} candlesticks!")

                        if candles:
                            print(f"      Sample: {candles[0]}")
                else:
                    print(f"      Response: {response.text[:200]}")

            except Exception as e:
                print(f"      ✗ Error: {e}")

print("\n" + "=" * 80)
print("DOCUMENTATION REFERENCE")
print("=" * 80)
print("""
Official endpoint format:
  GET /series/{series_ticker}/markets/{ticker}/candlesticks

Parameters:
  - period_interval: 1 (1 min), 60 (1 hour), 1440 (1 day)
  - start_ts: Unix timestamp (optional)
  - end_ts: Unix timestamp (optional)

Source: https://docs.kalshi.com/api-reference/market/get-market-candlesticks
""")
