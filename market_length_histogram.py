"""
Market Length Histogram

Scans all market CSV files and generates a histogram showing the distribution
of market durations (in hours). Useful for choosing sensible MIN_MARKET_LENGTH_HOURS
and MAX_MARKET_LENGTH_HOURS thresholds in process_markets.py.

Output: kalshi_plots/market_length_histogram.png
"""

import csv
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from pathlib import Path

SCRIPT_DIR = Path(__file__).parent
DATA_DIR   = SCRIPT_DIR / "kalshi_data"
OUTPUT_DIR = SCRIPT_DIR / "kalshi_plots"

# Optional: group by category on the histogram
GROUP_BY_CATEGORY = True  # True = stacked/colored bars by category

# X-axis scaling
USE_LOG_SCALE = True  # True = log scale (better for wide range), False = linear scale

TARGET_CATEGORIES = [
    'Politics', 'Finance', 'Crypto', 'Entertainment',
    'Economics', 'Science', 'Mentions', 'Sports'
]


def main():
    print("=" * 60)
    print("MARKET LENGTH HISTOGRAM")
    print("=" * 60)

    all_csvs = sorted(DATA_DIR.glob("**/*.csv"))
    print(f"Found {len(all_csvs)} CSV files\n")

    records = []
    for csv_path in all_csvs:
        try:
            # Read the CSV to get timestamps
            df = pd.read_csv(csv_path)
            if 'end_period_ts' not in df.columns or len(df) == 0:
                continue

            # Calculate market length in hours
            timestamps = pd.to_datetime(df['end_period_ts'], unit='s', utc=True)
            timestamps = timestamps.dropna().sort_values()

            if len(timestamps) < 2:
                continue

            duration_hours = (timestamps.iloc[-1] - timestamps.iloc[0]).total_seconds() / 3600

            if duration_hours <= 0:
                continue

            # Get category
            cat = df['category'].iloc[0] if 'category' in df.columns else 'Unknown'
            cat = cat or 'Unknown'

            records.append({'length_hours': duration_hours, 'category': cat})
        except Exception as e:
            continue

    if not records:
        print("[X] No market length data found.")
        return

    data = pd.DataFrame(records)
    lengths = data['length_hours'].values
    print(f"Loaded duration data for {len(lengths):,} markets\n")

    # Convert some stats to days for easier reading
    def hours_to_days(h):
        return h / 24

    # --- Summary statistics ---
    print("Market Length Statistics (in hours and days):")
    print(f"  Count:      {len(lengths):>12,}")
    print(f"  Min:        {lengths.min():>12,.1f}h  ({hours_to_days(lengths.min()):.1f} days)")
    print(f"  Median:     {np.median(lengths):>12,.1f}h  ({hours_to_days(np.median(lengths)):.1f} days)")
    print(f"  Mean:       {np.mean(lengths):>12,.1f}h  ({hours_to_days(np.mean(lengths)):.1f} days)")
    print(f"  p75:        {np.percentile(lengths, 75):>12,.1f}h  ({hours_to_days(np.percentile(lengths, 75)):.1f} days)")
    print(f"  p90:        {np.percentile(lengths, 90):>12,.1f}h  ({hours_to_days(np.percentile(lengths, 90)):.1f} days)")
    print(f"  p95:        {np.percentile(lengths, 95):>12,.1f}h  ({hours_to_days(np.percentile(lengths, 95)):.1f} days)")
    print(f"  Max:        {lengths.max():>12,.1f}h  ({hours_to_days(lengths.max()):.1f} days)")

    # --- Build bins based on scale setting ---
    if USE_LOG_SCALE:
        log_min = np.log10(max(lengths.min(), 0.1))
        log_max = np.log10(lengths.max())
        bins = np.logspace(log_min, log_max, 50)
        scale_label = 'Log Scale'
        xlabel = 'Market Duration (hours, log scale)'
    else:
        bins = np.linspace(0, lengths.max(), 50)
        scale_label = 'Linear Scale'
        xlabel = 'Market Duration (hours)'

    # --- Figure with single subplot ---
    fig, ax = plt.subplots(1, 1, figsize=(10, 6))
    fig.suptitle(f'Market Length Distribution  (n = {len(lengths):,} markets)',
                 fontsize=14, fontweight='bold')

    category_colors = {
        'Politics':     '#1f77b4',
        'Crypto':       '#ff7f0e',
        'Sports':       '#2ca02c',
        'Entertainment':'#d62728',
        'Economics':    '#9467bd',
        'Finance':      '#8c564b',
        'Mentions':     '#e377c2',
        'Science':      '#7f7f7f',
    }

    # ---- Histogram ----
    if GROUP_BY_CATEGORY:
        cat_data = [data[data['category'] == c]['length_hours'].values
                    for c in TARGET_CATEGORIES if c in data['category'].values]
        cat_labels = [c for c in TARGET_CATEGORIES if c in data['category'].values]
        cat_colors = [category_colors.get(c, '#aec7e8') for c in cat_labels]
        ax.hist(cat_data, bins=bins, stacked=True,
                color=cat_colors, label=cat_labels, edgecolor='none', alpha=0.85)
        ax.legend(fontsize=8, loc='upper right')
    else:
        ax.hist(lengths, bins=bins, color='steelblue',
                edgecolor='white', linewidth=0.3)

    if USE_LOG_SCALE:
        ax.set_xscale('log')
    ax.set_xlabel(xlabel, fontsize=11)
    ax.set_ylabel('Number of Markets', fontsize=11)
    ax.set_title(scale_label, fontsize=12)
    ax.grid(True, alpha=0.3, axis='y')
    ax.yaxis.set_major_formatter(plt.FuncFormatter(lambda x, _: f'{int(x):,}'))

    # Annotate useful time thresholds
    threshold_lines = [
        (24, '1 day', '#999999'),
        (168, '1 week', '#666666'),
        (720, '30 days', '#333333'),
        (8760, '1 year', '#000000'),
    ]

    y_max = ax.get_ylim()[1]
    for hours, label, color in threshold_lines:
        if hours >= lengths.min() and hours <= lengths.max():
            ax.axvline(hours, color=color, linestyle='--', linewidth=1, alpha=0.6)
            if USE_LOG_SCALE:
                x_offset = hours * 1.1
            else:
                x_offset = hours + (lengths.max() * 0.02)
            ax.text(x_offset, y_max * 0.85, f'{label}\n({hours}h)',
                    fontsize=7, color=color, va='top', rotation=0)

    # Annotate percentiles
    for pct, color in [(25, '#ff9999'), (50, '#ff6666'), (75, '#ff3333'), (90, '#cc0000')]:
        val = np.percentile(lengths, pct)
        ax.axvline(val, color=color, linestyle=':', linewidth=1.2, alpha=0.7)
        if USE_LOG_SCALE:
            x_offset = val * 0.9
        else:
            x_offset = val - (lengths.max() * 0.01)
        ax.text(x_offset, y_max * 0.95,
                f'p{pct}\n{val:.0f}h\n({hours_to_days(val):.1f}d)',
                fontsize=7, color=color, va='top', ha='right')

    # Stats box
    stats = (f"n = {len(lengths):,}\n"
             f"Median = {np.median(lengths):.1f}h ({hours_to_days(np.median(lengths)):.1f}d)\n"
             f"Mean   = {np.mean(lengths):.1f}h ({hours_to_days(np.mean(lengths)):.1f}d)\n"
             f"Min    = {lengths.min():.1f}h ({hours_to_days(lengths.min()):.1f}d)\n"
             f"Max    = {lengths.max():.1f}h ({hours_to_days(lengths.max()):.1f}d)")
    ax.text(0.01, 0.65, stats, transform=ax.transAxes,
            ha='left', va='top', fontsize=8,
            bbox=dict(boxstyle='round', facecolor='white', alpha=0.85))

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    out_path = OUTPUT_DIR / "market_length_histogram.png"
    fig.tight_layout()
    fig.savefig(out_path, dpi=150, bbox_inches='tight')
    plt.close(fig)

    scale_type = "log scale" if USE_LOG_SCALE else "linear scale"
    print(f"\n[OK] Saved: {out_path} ({scale_type})")
    print("\nCommon thresholds:")
    print("  Short markets:   MAX_MARKET_LENGTH_HOURS = 168  (1 week)")
    print("  Medium markets:  MIN = 168, MAX = 720  (1 week to 30 days)")
    print("  Long markets:    MIN_MARKET_LENGTH_HOURS = 720  (30+ days)")
    print("\nTip: use these values to set MIN/MAX_MARKET_LENGTH_HOURS in process_markets.py")


if __name__ == "__main__":
    main()
