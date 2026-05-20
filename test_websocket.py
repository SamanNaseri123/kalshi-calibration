"""
Test Kalshi WebSocket connection for real-time price data collection.
"""

import asyncio
import websockets
import json
from datetime import datetime

# Common WebSocket endpoints to try
WS_URLS = [
    "wss://api.elections.kalshi.com/trade-api/ws",
    "wss://api.elections.kalshi.com/ws",
    "wss://trading-api.kalshi.com/v2/ws",
    "wss://demo-api.elections.kalshi.com/trade-api/ws",
]

async def test_websocket_connection(url: str):
    """
    Test WebSocket connection to Kalshi.

    Args:
        url: WebSocket URL to test
    """
    print(f"\nTesting: {url}")
    try:
        async with websockets.connect(url, timeout=10) as websocket:
            print(f"  ✓ Connected!")

            # Try to receive initial message
            try:
                message = await asyncio.wait_for(websocket.recv(), timeout=5)
                print(f"  Initial message: {message[:200]}...")

                # Try to subscribe to market updates
                subscribe_messages = [
                    {"type": "subscribe", "channel": "ticker"},
                    {"type": "subscribe", "channel": "trades"},
                    {"action": "subscribe", "channel": "market_updates"},
                    {"cmd": "subscribe", "args": ["trades"]},
                ]

                for sub_msg in subscribe_messages:
                    try:
                        await websocket.send(json.dumps(sub_msg))
                        print(f"  Sent: {sub_msg}")

                        response = await asyncio.wait_for(websocket.recv(), timeout=3)
                        print(f"  Response: {response[:200]}...")
                    except asyncio.TimeoutError:
                        print(f"  No response to subscription")
                    except Exception as e:
                        print(f"  Error: {e}")

            except asyncio.TimeoutError:
                print(f"  No initial message received")

    except websockets.exceptions.InvalidStatusCode as e:
        print(f"  ✗ Invalid status code: {e.status_code}")
    except Exception as e:
        print(f"  ✗ Connection failed: {e}")

async def main():
    """Main test function."""
    print("=" * 80)
    print("TESTING KALSHI WEBSOCKET CONNECTIONS")
    print("=" * 80)

    for url in WS_URLS:
        await test_websocket_connection(url)

    print("\n" + "=" * 80)
    print("WEBSOCKET IMPLEMENTATION NOTES")
    print("=" * 80)
    print("""
If a WebSocket connection works, here's what you'd need to do:

1. CONTINUOUS COLLECTION (runs 24/7):
   - Create a long-running script that connects to WebSocket
   - Subscribe to market updates/trades for markets you care about
   - Save each price update to a database (SQLite, PostgreSQL) or append to CSV
   - Handle reconnections if the connection drops
   - Run on a server or always-on computer

2. DATA STORAGE:
   - SQLite: Simple, file-based database (good for personal use)
   - PostgreSQL: More robust (good for larger datasets)
   - CSV: Append each update to files (simple but can get large)

3. COMPLEXITY:
   - Easy: If Kalshi has good WebSocket documentation
   - Medium: Need to handle reconnections and error cases
   - Ongoing: Must run continuously to collect data over time

4. ALTERNATIVE - SCHEDULED SNAPSHOTS:
   - Instead of real-time WebSocket, run a cron job every N minutes
   - Fetch current prices via REST API
   - Save snapshots to build price history
   - Less complex, but lower resolution (e.g., 1 minute intervals vs real-time)

The WebSocket approach gives you tick-by-tick data but requires continuous operation.
The snapshot approach is simpler but gives you lower time resolution.
""")

if __name__ == "__main__":
    asyncio.run(main())
