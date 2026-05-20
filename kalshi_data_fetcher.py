"""
Kalshi Market Data Fetcher

Fetches market data and trade history from Kalshi API and saves to CSV files.
Organized by series category (Politics, Sports, Entertainment, etc.).
"""

import requests
import json
import pandas as pd
from pathlib import Path
from typing import List, Dict, Any
import time
import random
from tag_config import CUSTOM_TAGS, OLLAMA_MODEL, OLLAMA_URL, OLLAMA_TIMEOUT

# ============================================================================
# CONFIGURATION
# ============================================================================

MARKETS_PER_CATEGORY = 3000  # Set to higher number for production
TARGET_CATEGORIES = [
    'Politics',
    'Finance',
    'Crypto',
    'Entertainment',
    'Economics',
    'Science',
    'Mentions',
    'Sports'
]
# Get the directory where this script is located
SCRIPT_DIR = Path(__file__).parent
OUTPUT_DIR = SCRIPT_DIR / "kalshi_data"
BASE_URL = "https://api.elections.kalshi.com/trade-api/v2"

# ============================================================================
# TAG CLASSIFICATION
# ============================================================================

def classify_tags_with_ollama(title: str, subtitle: str = "") -> str:
    """
    Use local Ollama LLM to classify market title with relevant tags.

    Args:
        title: Market title
        subtitle: Optional subtitle for additional context

    Returns:
        Comma-separated string of lowercase tags
    """
    # Combine title and subtitle for context
    full_text = f"{title} {subtitle}".strip()

    # Create prompt for tag classification
    tags_list = ", ".join(CUSTOM_TAGS)
    prompt = f"""You are a tag classifier. Given a prediction market title, identify ALL relevant tags from this list that apply.

Available tags: {tags_list}

Rules:
1. Only use tags from the provided list
2. Return ONLY the matching tags as a comma-separated list
3. Use lowercase
4. If no tags match, return "none"
5. Be generous - include all relevant tags

Market title: {full_text}

Relevant tags:"""

    try:
        response = requests.post(
            OLLAMA_URL,
            json={
                "model": OLLAMA_MODEL,
                "prompt": prompt,
                "stream": False,
                "options": {
                    "temperature": 0.1,  # Low temperature for consistent results
                    "num_predict": 50     # Limit response length
                }
            },
            timeout=OLLAMA_TIMEOUT
        )
        response.raise_for_status()
        result = response.json()

        # Extract the response text
        tags_response = result.get('response', '').strip().lower()

        # Clean up the response - remove any extra text
        # Split by newlines and take first line
        tags_response = tags_response.split('\n')[0].strip()

        # Remove any common prefixes
        for prefix in ['tags:', 'relevant tags:', 'answer:']:
            if tags_response.startswith(prefix):
                tags_response = tags_response[len(prefix):].strip()

        # Handle "none" case
        if tags_response == "none" or not tags_response:
            return ""

        # Validate that returned tags are in our list
        returned_tags = [t.strip() for t in tags_response.split(',')]
        valid_tags = [t for t in returned_tags if t in CUSTOM_TAGS]

        return ','.join(valid_tags)

    except Exception as e:
        print(f"      [!] Tag classification error: {e}")
        return ""  # Return empty string on error

# ============================================================================
# API FUNCTIONS
# ============================================================================

def fetch_markets(status: str = None, limit: int = 100, cursor: str = None, retries: int = 3) -> tuple[List[Dict[str, Any]], str]:
    """
    Fetch markets from Kalshi API.

    Note: Fetches open/active markets because trade history is only available
    for currently trading markets.

    Args:
        status: Market status (None to get all open markets, 'settled' for closed)
        limit: Number of markets to fetch per request
        cursor: Cursor for pagination
        retries: Number of retry attempts on failure

    Returns:
        Tuple of (list of market dictionaries, next cursor)
    """
    params = {
        "limit": limit,
    }

    # Only add status filter if specified
    if status:
        params["status"] = status

    # Add cursor if provided
    if cursor:
        params["cursor"] = cursor

    for attempt in range(retries):
        try:
            response = requests.get(f"{BASE_URL}/markets", params=params, timeout=30)
            response.raise_for_status()
            data = response.json()
            return data.get('markets', []), data.get('cursor')

        except requests.exceptions.Timeout:
            if attempt < retries - 1:
                print(f"    [!] Timeout, retrying ({attempt + 1}/{retries})...")
                time.sleep(2)
            else:
                print(f"    [X] Failed after {retries} attempts")
                return [], None

        except Exception as e:
            print(f"    [X] Error fetching markets: {e}")
            return [], None

    return [], None


def fetch_all_markets(status: str = "settled", max_markets: int = 1000) -> List[Dict[str, Any]]:
    """
    Fetch markets with pagination (up to a limit).

    Note: Fetches settled/closed markets to get historical candlestick data.

    Args:
        status: Market status to filter by ('settled' for closed markets)
        max_markets: Maximum number of markets to fetch

    Returns:
        List of market dictionaries
    """
    all_markets = []
    limit = 100
    cursor = None

    status_text = status if status else "all"
    print(f"Fetching {status_text} markets (up to {max_markets})...")

    # Use cursor-based pagination to fetch multiple pages
    while len(all_markets) < max_markets:
        markets, next_cursor = fetch_markets(status=status, limit=min(limit, max_markets - len(all_markets)), cursor=cursor)

        if not markets:
            break

        all_markets.extend(markets)
        print(f"  Fetched {len(all_markets)} markets so far...")

        # If no cursor, we've reached the end
        if not next_cursor:
            break

        cursor = next_cursor

        # Small delay to avoid rate limiting
        time.sleep(0.1)

    print(f"[OK] Total {status_text} markets fetched: {len(all_markets)}\n")
    return all_markets


def fetch_series_info() -> Dict[str, Dict[str, Any]]:
    """
    Fetch all series and organize by category.

    Returns:
        Dictionary mapping series ticker to series info
    """
    try:
        response = requests.get(f"{BASE_URL}/series", timeout=30)
        response.raise_for_status()
        data = response.json()
        series_list = data.get('series', [])

        # Create lookup dict
        series_dict = {}
        for series in series_list:
            ticker = series.get('ticker')
            if ticker:
                series_dict[ticker] = series

        return series_dict

    except Exception as e:
        print(f"[X] Error fetching series info: {e}")
        return {}


def get_market_category(market: Dict[str, Any], series_dict: Dict[str, Dict[str, Any]]) -> str:
    """
    Get the category for a market by looking up its series.

    Args:
        market: Market dictionary
        series_dict: Series lookup dictionary

    Returns:
        Category name or 'Other'
    """
    # Try to get event ticker to find series
    event_ticker = market.get('event_ticker', '')

    # Extract series ticker from event ticker (usually prefix before hyphen)
    if event_ticker:
        # Event tickers often look like: KXPARDONANYONE-2025JAN
        # Series ticker would be: KXPARDONANYONE
        parts = event_ticker.split('-')
        if len(parts) > 0:
            potential_series = parts[0]

            # Look up in series dict
            if potential_series in series_dict:
                category = series_dict[potential_series].get('category', 'Other')
                return category

    return 'Other'


def organize_markets_by_category(markets: List[Dict[str, Any]], series_dict: Dict[str, Dict[str, Any]]) -> Dict[str, List[Dict[str, Any]]]:
    """
    Organize markets by category, filtering to only TARGET_CATEGORIES.

    Args:
        markets: List of market dictionaries
        series_dict: Series lookup dictionary

    Returns:
        Dictionary mapping category names to lists of markets
    """
    by_category = {}

    for market in markets:
        category = get_market_category(market, series_dict)

        # Filter to only TARGET_CATEGORIES
        if TARGET_CATEGORIES and category not in TARGET_CATEGORIES:
            continue

        if category not in by_category:
            by_category[category] = []

        by_category[category].append(market)

    return by_category


def fetch_markets_by_category(series_dict: Dict[str, Dict[str, Any]], markets_per_category: int = 3) -> Dict[str, List[Dict[str, Any]]]:
    """
    Fetch settled markets organized by category.

    Instead of fetching all settled markets (which might all be one category),
    this iterates through series in target categories to get diverse markets.

    Args:
        series_dict: Series lookup dictionary
        markets_per_category: Number of markets to fetch per category

    Returns:
        Dictionary mapping category names to lists of markets
    """
    markets_by_category = {}

    # Group series by category
    series_by_category = {}
    for series_ticker, series_info in series_dict.items():
        category = series_info.get('category', 'Other')
        if category not in TARGET_CATEGORIES:
            continue

        if category not in series_by_category:
            series_by_category[category] = []
        series_by_category[category].append(series_ticker)

    print(f"Found series in {len(series_by_category)} target categories")

    # Fetch markets for each category
    for category in TARGET_CATEGORIES:
        if category not in series_by_category:
            continue

        # Check if we already have enough markets for this category
        existing_count = count_existing_markets(category)
        markets_needed = max(0, markets_per_category - existing_count)

        if markets_needed == 0:
            print(f"\n[Skip] {category}: Already have {existing_count}/{markets_per_category} markets")
            continue

        print(f"\nFetching markets for {category}...")
        print(f"  Existing: {existing_count}, Need: {markets_needed} more")
        markets_by_category[category] = []

        # Try series in this category until we get enough markets
        # Fetch extra to account for duplicates and failed fetches
        target_fetch = markets_needed * 5
        for series_ticker in series_by_category[category]:
            if len(markets_by_category[category]) >= target_fetch:
                break

            # Fetch settled markets for this specific series
            try:
                params = {"series_ticker": series_ticker, "status": "settled", "limit": 10}
                response = requests.get(f"{BASE_URL}/markets", params=params, timeout=30)
                response.raise_for_status()
                data = response.json()
                series_markets = data.get('markets', [])

                if series_markets:
                    markets_by_category[category].extend(series_markets)
                    print(f"  Found {len(series_markets)} markets from {series_ticker}")

                # Small delay to avoid rate limiting
                time.sleep(0.05)

            except Exception as e:
                pass  # Skip series with errors

        print(f"  Total: {len(markets_by_category[category])} markets for {category}")

    return markets_by_category


def fetch_candlesticks(series_ticker: str, ticker: str, market: Dict[str, Any], period_interval: int = 60, retries: int = 3) -> List[Dict[str, Any]]:
    """
    Fetch candlestick (OHLC) data for a specific market.

    Args:
        series_ticker: Series ticker (extracted from event_ticker)
        ticker: Market ticker
        market: Market dictionary containing open_time and close_time
        period_interval: Time interval in minutes (1, 60, or 1440)
        retries: Number of retry attempts

    Returns:
        List of candlestick dictionaries
    """
    from datetime import datetime

    # Use the market's actual open and close times
    open_time = market.get('open_time')
    close_time = market.get('close_time') or market.get('settlement_time')

    if not open_time or not close_time:
        return []

    # Convert ISO timestamps to Unix timestamps
    def iso_to_unix(iso_str):
        dt = datetime.fromisoformat(iso_str.replace("Z", "+00:00"))
        return int(dt.timestamp())

    start_ts = iso_to_unix(open_time)
    end_ts = iso_to_unix(close_time)

    params = {
        "period_interval": period_interval,
        "start_ts": start_ts,
        "end_ts": end_ts
    }

    endpoint = f"/series/{series_ticker}/markets/{ticker}/candlesticks"

    for attempt in range(retries):
        try:
            response = requests.get(f"{BASE_URL}{endpoint}", params=params, timeout=30)
            response.raise_for_status()
            data = response.json()
            candlesticks = data.get('candlesticks', [])
            return candlesticks

        except requests.exceptions.Timeout:
            if attempt < retries - 1:
                print(f"      [!] Timeout, retrying ({attempt + 1}/{retries})...")
                time.sleep(2)
            else:
                return []

        except Exception as e:
            if attempt < retries - 1:
                time.sleep(1)
            else:
                print(f"      [X] Error: {e}")
                return []

    return []


def create_market_dataframe(market: Dict[str, Any], candlesticks: List[Dict[str, Any]], category: str) -> pd.DataFrame:
    """
    Create a DataFrame from market data and candlesticks.

    Args:
        market: Market dictionary
        candlesticks: List of candlestick dictionaries
        category: Category name

    Returns:
        DataFrame with candlestick (OHLC) history
    """
    if not candlesticks:
        return None

    # Extract market metadata
    ticker = market.get('ticker', '')
    title = market.get('title', '')
    subtitle = market.get('subtitle', '')
    status = market.get('status', '')
    result_raw = market.get('result', '')
    volume = market.get('volume', 0)
    created_time = market.get('created_time', '')
    expiration_time = market.get('expiration_time', '')

    # Convert result to outcome (1 for yes, 0 for no)
    outcome = None
    if isinstance(result_raw, str):
        if result_raw.lower() == "yes":
            outcome = 1
        elif result_raw.lower() == "no":
            outcome = 0

    # Classify tags using Ollama
    tags = classify_tags_with_ollama(title, subtitle)

    # Convert candlesticks to DataFrame
    rows = []
    for candle in candlesticks:
        # Get price data
        price_obj = candle.get('price', {})
        price_mean = price_obj.get('mean_dollars', 0) if isinstance(price_obj, dict) else 0

        row = {
            'end_period_ts': candle.get('end_period_ts') or candle.get('ts'),
            'price_mean_dollars': price_mean,
            'volume': candle.get('volume', 0),
            'outcome': outcome,
            'ticker': ticker,
            'title': title,
            'category': category,
            'status': status,
            'result': result_raw,
            'total_volume': volume,
            'created_time': created_time,
            'expiration_time': expiration_time,
            'tags': tags,
        }
        rows.append(row)

    df = pd.DataFrame(rows)

    # Sort by timestamp
    if not df.empty:
        df = df.sort_values('end_period_ts')

    return df


# ============================================================================
# FILE OPERATIONS
# ============================================================================

def get_existing_tickers(category: str) -> set:
    """
    Get set of tickers that already have CSV files in a category.

    Args:
        category: Category name

    Returns:
        Set of existing ticker names (without .csv extension)
    """
    safe_category = sanitize_filename(category).replace(' ', '_')
    category_dir = OUTPUT_DIR / safe_category

    if not category_dir.exists():
        return set()

    # Get all CSV filenames without extension
    existing_tickers = set()
    for csv_file in category_dir.glob('*.csv'):
        # Remove .csv extension to get ticker
        ticker = csv_file.stem
        existing_tickers.add(ticker)

    return existing_tickers


def count_existing_markets(category: str) -> int:
    """
    Count how many CSV files already exist for a category.

    Args:
        category: Category name

    Returns:
        Number of existing CSV files
    """
    return len(get_existing_tickers(category))


def market_already_exists(category: str, ticker: str) -> bool:
    """
    Check if a CSV file already exists for this market.

    Args:
        category: Category name
        ticker: Market ticker

    Returns:
        True if CSV file exists, False otherwise
    """
    safe_ticker = sanitize_filename(ticker)
    existing_tickers = get_existing_tickers(category)
    return safe_ticker in existing_tickers


def sanitize_filename(filename: str) -> str:
    """
    Sanitize a string to be safe for Windows filenames.

    Windows doesn't allow these characters: < > : " / \\ | ? *

    Args:
        filename: Original filename/ticker

    Returns:
        Sanitized filename safe for Windows
    """
    replacements = {
        '<': '(',
        '>': ')',
        ':': '-',
        '"': "'",
        '/': '-',
        '\\': '-',
        '|': '-',
        '?': '',
        '*': ''
    }

    safe_name = filename
    for old_char, new_char in replacements.items():
        safe_name = safe_name.replace(old_char, new_char)

    return safe_name

def save_market_csv(df: pd.DataFrame, category: str, ticker: str):
    """
    Save market DataFrame to CSV file.

    Args:
        df: DataFrame to save
        category: Category name
        ticker: Market ticker
    """
    # Create category directory (sanitize category name too)
    safe_category = sanitize_filename(category).replace(' ', '_')
    category_dir = OUTPUT_DIR / safe_category
    category_dir.mkdir(parents=True, exist_ok=True)

    # Sanitize ticker for filename
    safe_ticker = sanitize_filename(ticker)

    # Create filename
    filename = f"{safe_ticker}.csv"
    filepath = category_dir / filename

    # Save CSV
    df.to_csv(filepath, index=False)


# ============================================================================
# MAIN EXECUTION
# ============================================================================

def main():
    """Main execution function."""

    print("=" * 80)
    print("KALSHI DATA FETCHER")
    print("=" * 80)
    print(f"\nConfiguration:")
    print(f"  Markets per category: {MARKETS_PER_CATEGORY}")
    print(f"  Target categories: {TARGET_CATEGORIES}")
    print(f"  Data type: Candlestick (60 min intervals)")
    print(f"  History: Full market lifetime (open to close)")
    print(f"  Market status: Settled/Closed only")
    print(f"  Output directory: {OUTPUT_DIR}")
    print()

    # Step 1: Fetch series information
    print("Step 1: Fetching series information...")
    series_dict = fetch_series_info()
    print(f"[OK] Loaded {len(series_dict)} series\n")

    # Step 2: Fetch markets by category
    print("Step 2: Fetching settled markets by category...")
    print("Note: Fetching markets from series in each target category\n")
    markets_by_category = fetch_markets_by_category(series_dict, markets_per_category=MARKETS_PER_CATEGORY)

    if not markets_by_category:
        print("[X] No markets found!")
        return

    print(f"\nCategories found:")
    for category, markets in markets_by_category.items():
        print(f"  {category}: {len(markets)} markets")
    print()

    # Step 3: Process each category
    total_saved = 0

    for category, markets in markets_by_category.items():
        print("=" * 80)
        print(f"Category: {category}")
        print("=" * 80)

        # Check how many markets already exist for this category
        existing_count = count_existing_markets(category)
        print(f"Existing markets in {category}: {existing_count}")

        # Calculate how many more markets we need
        markets_needed = max(0, MARKETS_PER_CATEGORY - existing_count)

        if markets_needed == 0:
            print(f"[OK] Already have {existing_count}/{MARKETS_PER_CATEGORY} markets for {category}, skipping\n")
            continue

        print(f"Need {markets_needed} more markets to reach target of {MARKETS_PER_CATEGORY}")

        # Get set of existing tickers to avoid duplicates
        existing_tickers = get_existing_tickers(category)

        # Shuffle markets for random sampling
        markets_copy = markets.copy()
        random.shuffle(markets_copy)

        print(f"Sampling {markets_needed} new markets from {len(markets)} available...\n")

        saved_count = 0
        market_index = 0
        max_attempts = min(len(markets), markets_needed * 5)  # Try up to 5x the target

        while saved_count < markets_needed and market_index < max_attempts:
            if market_index >= len(markets_copy):
                break

            market = markets_copy[market_index]
            market_index += 1

            ticker = market.get('ticker', '')
            event_ticker = market.get('event_ticker', '')
            title = market.get('title', 'Unknown')

            # Check if this market already exists (using sanitized ticker)
            safe_ticker = sanitize_filename(ticker)
            if safe_ticker in existing_tickers:
                print(f"  [Skip] {title[:60]}... (already exists)")
                continue

            print(f"  Processing: {title[:60]}...")

            # Extract series ticker from event ticker
            if not event_ticker:
                print(f"  [X] No event ticker for {ticker}")
                continue

            series_ticker = event_ticker.split('-')[0]

            # Fetch candlesticks (OHLC data) using market's open/close times
            candlesticks = fetch_candlesticks(series_ticker, ticker, market, period_interval=60)

            if not candlesticks:
                print(f"  [X] No candlestick data for {ticker}")
                continue

            # Create DataFrame
            df = create_market_dataframe(market, candlesticks, category)

            if df is None or df.empty:
                print(f"  [X] No data for {ticker}")
                continue

            # Save CSV
            save_market_csv(df, category, ticker)
            print(f"  [OK] Saved {len(df)} candlesticks")

            saved_count += 1

        print(f"\n[OK] Saved {saved_count}/{markets_needed} new markets for category '{category}'\n")
        total_saved += saved_count

    # Summary
    print("=" * 80)
    print("SUMMARY")
    print("=" * 80)
    print(f"\nTotal markets saved: {total_saved}")
    print(f"Data saved to: {OUTPUT_DIR.absolute()}")
    print("\n[OK] Done!")


if __name__ == "__main__":
    main()
