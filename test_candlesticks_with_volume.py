"""
Find markets with actual trading volume and fetch their candlestick data.
"""

import requests
import json
from datetime import datetime, timedelta

BASE_URL = "https://api.elections.kalshi.com/trade-api/v2"

print("=" * 80)
print("FINDING MARKETS WITH CANDLESTICK DATA")
print("=" * 80)

# Step 1: Fetch more markets and find ones with volume
print("\n1. Searching for markets with trading volume...")

total_checked = 0
markets_with_volume = []

# Fetch multiple batches
for batch in range(5):  # Check up to 500 markets
    response = requests.get(f"{BASE_URL}/markets", params={"limit": 100, "offset": batch * 100}, timeout=30)

    if response.status_code != 200:
        break

    markets = response.json().get('markets', [])
    if not markets:
        break

    total_checked += len(markets)

    # Find markets with volume
    for market in markets:
        volume = market.get('volume', 0)
        volume_24h = market.get('volume_24h', 0)

        if volume > 0 or volume_24h > 0:
            markets_with_volume.append(market)

    print(f"   Checked {total_checked} markets, found {len(markets_with_volume)} with volume...")

    if len(markets_with_volume) >= 10:
        break

print(f"\n✓ Found {len(markets_with_volume)} markets with trading volume")

if not markets_with_volume:
    print("\n❌ No markets with volume found!")
    exit()

# Step 2: Try to fetch candlesticks for the top markets
print("\n2. Fetching candlesticks for top markets by volume...\n")

# Sort by volume
markets_with_volume.sort(key=lambda x: x.get('volume', 0) + x.get('volume_24h', 0), reverse=True)

# Calculate time range - last 30 days
end_ts = int(datetime.now().timestamp())
start_ts = int((datetime.now() - timedelta(days=30)).timestamp())

found_candlesticks = False

for i, market in enumerate(markets_with_volume[:10]):
    ticker = market.get('ticker')
    event_ticker = market.get('event_ticker')
    volume = market.get('volume', 0)
    volume_24h = market.get('volume_24h', 0)

    print(f"Market {i+1}:")
    print(f"  Title: {market.get('title', 'N/A')[:60]}")
    print(f"  Ticker: {ticker}")
    print(f"  Event: {event_ticker}")
    print(f"  Volume: {volume}, 24h Volume: {volume_24h}")
    print(f"  Status: {market.get('status')}")

    if not event_ticker:
        print(f"  ✗ No event ticker\n")
        continue

    # Extract series ticker
    series_ticker = event_ticker.split('-')[0]

    # Try to fetch candlesticks
    endpoint = f"/series/{series_ticker}/markets/{ticker}/candlesticks"
    url = BASE_URL + endpoint

    # Try 1 hour intervals
    params = {
        "period_interval": 60,
        "start_ts": start_ts,
        "end_ts": end_ts
    }

    try:
        response = requests.get(url, params=params, timeout=30)

        if response.status_code == 200:
            data = response.json()
            candles = data.get('candlesticks', [])

            print(f"  ✓ Candlestick API call successful: {len(candles)} candlesticks")

            if candles:
                found_candlesticks = True
                print(f"\n  🎉 FOUND CANDLESTICK DATA!")
                print(f"  Number of candlesticks: {len(candles)}")
                print(f"\n  First candlestick:")
                print(f"  {json.dumps(candles[0], indent=4)}")

                if len(candles) > 1:
                    print(f"\n  Last candlestick:")
                    print(f"  {json.dumps(candles[-1], indent=4)}")

                print(f"\n  Time range:")
                if 'ts' in candles[0]:
                    first_time = datetime.fromtimestamp(candles[0]['ts'])
                    last_time = datetime.fromtimestamp(candles[-1]['ts'])
                    print(f"  From: {first_time}")
                    print(f"  To: {last_time}")

                break
            else:
                print(f"  ⚠ No candlestick data despite volume")
        else:
            print(f"  ✗ API error: {response.status_code} - {response.text[:100]}")

    except Exception as e:
        print(f"  ✗ Error: {e}")

    print()

if not found_candlesticks:
    print("\n⚠ No markets with actual candlestick data found.")
    print("This might mean:")
    print("  1. Markets are too new to have candlestick history")
    print("  2. Candlesticks are only generated after significant trading")
    print("  3. Need to check different market types or time ranges")

print("\n" + "=" * 80)
print("COMPLETE")
print("=" * 80)
