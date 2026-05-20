"""
Volume Histogram

Scans all market CSV files and generates a histogram showing the distribution
of total trading volume across markets. Useful for choosing sensible MIN_VOLUME
and MAX_VOLUME thresholds in process_markets.py.

Output: kalshi_plots/volume_histogram.png
"""

import csv
import numpy as np
import pandas as pd  # still used for DataFrame + plotting helpers
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from pathlib import Path

SCRIPT_DIR = Path(__file__).parent
DATA_DIR   = SCRIPT_DIR / "kalshi_data"
OUTPUT_DIR = SCRIPT_DIR / "kalshi_plots"

# Optional: group by category on the histogram
GROUP_BY_CATEGORY = True  # True = stacked/colored bars by category

TARGET_CATEGORIES = [
    'Politics', 'Finance', 'Crypto', 'Entertainment',
    'Economics', 'Science', 'Mentions', 'Sports'
]


def main():
    print("=" * 60)
    print("VOLUME HISTOGRAM")
    print("=" * 60)

    all_csvs = sorted(DATA_DIR.glob("**/*.csv"))
    print(f"Found {len(all_csvs)} CSV files\n")

    records = []
    for csv_path in all_csvs:
        try:
            # Read only the header + first data row using the csv module (fast, no pandas overhead)
            with open(csv_path, 'r', encoding='utf-8', errors='replace') as f:
                reader = csv.reader(f)
                headers = next(reader, None)
                first_row = next(reader, None)
            if not headers or not first_row:
                continue
            row_dict = dict(zip(headers, first_row))
            raw_vol = row_dict.get('total_volume', '')
            try:
                vol = float(raw_vol)
            except (ValueError, TypeError):
                continue
            cat = row_dict.get('category', 'Unknown') or 'Unknown'
            if vol > 0:
                records.append({'volume': vol, 'category': cat})
        except Exception:
            continue

    if not records:
        print("[X] No volume data found.")
        return

    data = pd.DataFrame(records)
    volumes = data['volume'].values
    print(f"Loaded volume for {len(volumes):,} markets\n")

    # --- Summary statistics ---
    print("Volume statistics:")
    print(f"  Count:   {len(volumes):>12,}")
    print(f"  Min:     {volumes.min():>12,.0f}")
    print(f"  Median:  {np.median(volumes):>12,.0f}")
    print(f"  Mean:    {np.mean(volumes):>12,.0f}")
    print(f"  p75:     {np.percentile(volumes, 75):>12,.0f}")
    print(f"  p90:     {np.percentile(volumes, 90):>12,.0f}")
    print(f"  p95:     {np.percentile(volumes, 95):>12,.0f}")
    print(f"  Max:     {volumes.max():>12,.0f}")

    # --- Build log-spaced bins (better for volume which spans many orders of magnitude) ---
    log_min = np.log10(max(volumes.min(), 1))
    log_max = np.log10(volumes.max())
    log_bins = np.logspace(log_min, log_max, 50)

    # --- Figure with single subplot (log scale only) ---
    fig, ax = plt.subplots(1, 1, figsize=(10, 6))
    fig.suptitle(f'Market Volume Distribution  (n = {len(volumes):,} markets)',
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

    # ---- Log scale histogram (reveals the full distribution shape) ----

    if GROUP_BY_CATEGORY:
        cat_data = [data[data['category'] == c]['volume'].values
                    for c in TARGET_CATEGORIES if c in data['category'].values]
        cat_labels = [c for c in TARGET_CATEGORIES if c in data['category'].values]
        cat_colors = [category_colors.get(c, '#aec7e8') for c in cat_labels]
        ax.hist(cat_data, bins=log_bins, stacked=True,
                color=cat_colors, label=cat_labels, edgecolor='none', alpha=0.85)
        ax.legend(fontsize=8, loc='upper right')
    else:
        ax.hist(volumes, bins=log_bins, color='steelblue',
                edgecolor='white', linewidth=0.3)

    ax.set_xscale('log')
    ax.set_xlabel('Total Volume  (log scale)', fontsize=11)
    ax.set_ylabel('Number of Markets', fontsize=11)
    ax.set_title('Log Scale', fontsize=12)
    ax.grid(True, alpha=0.3, axis='y')
    ax.yaxis.set_major_formatter(plt.FuncFormatter(lambda x, _: f'{int(x):,}'))

    # Annotate useful percentile cutoffs on the log plot
    for pct, color in [(25, '#999999'), (50, '#555555'), (75, '#222222'), (90, '#000000')]:
        val = np.percentile(volumes, pct)
        ax.axvline(val, color=color, linestyle='--', linewidth=1, alpha=0.6)
        ax.text(val * 1.05, ax.get_ylim()[1] * 0.9,
                f'p{pct}\n{val:,.0f}', fontsize=7, color=color, va='top')

    # Stats box
    stats = (f"n = {len(volumes):,}\n"
             f"Median = {np.median(volumes):,.0f}\n"
             f"Mean   = {np.mean(volumes):,.0f}\n"
             f"Min    = {volumes.min():,.0f}\n"
             f"Max    = {volumes.max():,.0f}")
    ax.text(0.01, 0.98, stats, transform=ax.transAxes,
            ha='left', va='top', fontsize=8,
            bbox=dict(boxstyle='round', facecolor='white', alpha=0.85))

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    out_path = OUTPUT_DIR / "volume_histogram.png"
    fig.tight_layout()
    fig.savefig(out_path, dpi=150, bbox_inches='tight')
    plt.close(fig)

    print(f"\n[OK] Saved: {out_path}")
    print("\nTip: use these percentiles to set MIN_VOLUME / MAX_VOLUME in process_markets.py")


if __name__ == "__main__":
    main()
