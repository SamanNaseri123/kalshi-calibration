"""
Kalshi CSV Maintenance Script

This script updates all existing CSV files in the kalshi_data folder to match
the current data fetcher schema. It adds missing columns (like tags) and ensures
all CSVs have consistent structure.
"""

import pandas as pd
import requests
from pathlib import Path
from typing import List
import time
from tag_config import CUSTOM_TAGS, OLLAMA_MODEL, OLLAMA_URL, OLLAMA_TIMEOUT

# ============================================================================
# CONFIGURATION
# ============================================================================

# Get the directory where this script is located
SCRIPT_DIR = Path(__file__).parent
DATA_DIR = SCRIPT_DIR / "kalshi_data"

# Expected columns in the current schema
EXPECTED_COLUMNS = [
    'end_period_ts',
    'price_mean_dollars',
    'volume',
    'outcome',
    'ticker',
    'title',
    'category',
    'status',
    'result',
    'total_volume',
    'created_time',
    'expiration_time',
    'tags'
]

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
        print(f"    [!] Tag classification error: {e}")
        return ""  # Return empty string on error

# ============================================================================
# CSV UPDATE FUNCTIONS
# ============================================================================

def find_all_csvs() -> List[Path]:
    """Find all CSV files in the data directory."""
    return list(DATA_DIR.glob("**/*.csv"))

def update_csv(csv_path: Path, dry_run: bool = False) -> bool:
    """
    Update a single CSV file to match current schema.

    Args:
        csv_path: Path to CSV file
        dry_run: If True, only report what would change without modifying

    Returns:
        True if updated, False if skipped
    """
    try:
        # Read CSV
        df = pd.read_csv(csv_path)

        # Check if tags column exists
        if 'tags' in df.columns:
            # Check if tags are already populated
            if df['tags'].notna().any() and (df['tags'] != '').any():
                print(f"  [Skip] {csv_path.relative_to(DATA_DIR)} (tags already exist)")
                return False

        # Get title from first row (all rows should have same title)
        if df.empty:
            print(f"  [Skip] {csv_path.relative_to(DATA_DIR)} (empty file)")
            return False

        title = df['title'].iloc[0] if 'title' in df.columns else ''
        subtitle = df['subtitle'].iloc[0] if 'subtitle' in df.columns else ''

        if not title:
            print(f"  [Skip] {csv_path.relative_to(DATA_DIR)} (no title)")
            return False

        # Classify tags
        print(f"  [Processing] {csv_path.relative_to(DATA_DIR)}")
        print(f"    Title: {title[:60]}...")

        tags = classify_tags_with_ollama(title, subtitle)
        print(f"    Tags: {tags if tags else '(none)'}")

        if dry_run:
            print(f"    [Dry run] Would add tags: {tags}")
            return True

        # Add or update tags column
        df['tags'] = tags

        # Ensure column order matches expected schema
        # Add any missing columns with default values
        for col in EXPECTED_COLUMNS:
            if col not in df.columns:
                df[col] = ''

        # Reorder columns to match expected schema
        df = df[EXPECTED_COLUMNS]

        # Save updated CSV
        df.to_csv(csv_path, index=False)
        print(f"    [OK] Updated")

        # Small delay to avoid overloading Ollama
        time.sleep(0.5)

        return True

    except Exception as e:
        print(f"  [X] Error updating {csv_path.relative_to(DATA_DIR)}: {e}")
        return False

# ============================================================================
# MAIN EXECUTION
# ============================================================================

def main():
    """Main execution function."""
    print("=" * 80)
    print("KALSHI CSV MAINTENANCE SCRIPT")
    print("=" * 80)
    print(f"\nData directory: {DATA_DIR}")
    print(f"Ollama model: {OLLAMA_MODEL}")
    print()

    # Check if Ollama is running
    try:
        response = requests.get("http://localhost:11434/api/tags", timeout=5)
        response.raise_for_status()
        print("[OK] Ollama is running\n")
    except Exception as e:
        print(f"[X] Error: Ollama is not running or not accessible")
        print(f"    Please start Ollama first")
        print(f"    Error: {e}\n")
        return

    # Find all CSVs
    csv_files = find_all_csvs()
    print(f"Found {len(csv_files)} CSV files\n")

    if not csv_files:
        print("No CSV files to update!")
        return

    # Display what the script will do
    print("This script will:")
    print("  1. Read each CSV file")
    print("  2. Check if 'tags' column exists and is populated")
    print("  3. If not, classify tags using Ollama LLM")
    print("  4. Update the CSV with tags column")
    print("  5. Ensure all columns match current schema")
    print()

    print("Processing CSVs...\n")

    # Update each CSV
    updated_count = 0
    skipped_count = 0

    for csv_path in csv_files:
        was_updated = update_csv(csv_path, dry_run=False)
        if was_updated:
            updated_count += 1
        else:
            skipped_count += 1

    # Summary
    print("\n" + "=" * 80)
    print("SUMMARY")
    print("=" * 80)
    print(f"Total files: {len(csv_files)}")
    print(f"Updated: {updated_count}")
    print(f"Skipped: {skipped_count}")
    print("\n[OK] Done!")

if __name__ == "__main__":
    main()
