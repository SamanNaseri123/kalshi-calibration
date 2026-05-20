"""
Kalshi Market Data Processor

Translates the R calibration analysis to Python for mass processing of ~5000 markets.

Generates two types of plots per group (category or tag):
  1. Calibration curve  - x=price, y=E[outcome|price], one line per temporal decile
  2. Price trajectory   - x=decile (1-10), y=avg price, split by YES/NO outcome

Run modes (set at top of config):
  GROUP_BY = 'category'  -->  one plot per TARGET_CATEGORY
  GROUP_BY = 'tags'      -->  one plot per CUSTOM_TAG
  WEIGHTED = True        -->  volume-weighted averages
  WEIGHTED = False       -->  uniform averages

Output folders:
  kalshi_plots/by_category_weighted/calibration/
  kalshi_plots/by_category_weighted/price_trajectory/
  (etc. for each GROUP_BY + WEIGHTED combination)
"""

import sys
import warnings
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use('Agg')  # Non-interactive backend for batch saving to disk
import matplotlib.pyplot as plt
import matplotlib.cm as cm
from pathlib import Path
from typing import Optional

# Add kalshi dir to path so we can import tag_config
SCRIPT_DIR = Path(__file__).parent
sys.path.insert(0, str(SCRIPT_DIR))
from tag_config import CUSTOM_TAGS

# ============================================================================
# CONFIGURATION
# ============================================================================

# --- Mode ---
GROUP_BY = 'category'   # 'category', 'tags', or 'all' (combines all markets into one graph)
WEIGHTED = False         # True = volume-weighted averages, False = uniform average
FILTER_GROUP = 'Crypto'      # Set to a specific name to only process that group, e.g. 'Politics' or 'fed-rates'
                         # None = process all groups

# --- Date range (filter by expiration_time; None = no filter) ---
DATE_START = '2025-09-01'       # e.g. '2024-01-01'
DATE_END   = None       # e.g. '2025-06-01'

# --- Market limit (set low for debugging, high for production) ---
MAX_MARKETS = 50000000       # e.g. 5 to debug, 1_000_000 to process all

# --- Volume filter ---
MIN_VOLUME = 200       # Minimum total lifetime volume; None = no minimum
MAX_VOLUME = None       # Maximum total lifetime volume; None = no maximum

# --- Market length filter (duration from first to last data point) ---
MIN_MARKET_LENGTH_HOURS = None   # Minimum market duration in hours; None = no minimum
                                  # e.g. 168 for markets lasting at least 7 days
MAX_MARKET_LENGTH_HOURS = None   # Maximum market duration in hours; None = no maximum
                                  # e.g. 720 for markets lasting at most 30 days

# --- Effective end detection (Brier-based price stability cutoff) ---
UPPER_THRESH    = 0.965         # Price near $1 — market essentially resolved YES
LOWER_THRESH    = 0.035         # Price near $0 — market essentially resolved NO
WINDOW_HOURS    = 168           # Stable zone must persist this long (7 days)
BRIER_THRESHOLD = 0.035 ** 2   # (~3.5 cent error from outcome) squared

# --- Temporal deciles ---
N_DECILES = 10

# --- Calibration curve (local linear, Page & Clemen method) ---
CAL_GRID      = np.linspace(0.01, 0.99, 99)  # Price grid to evaluate curve on
CAL_BANDWIDTH = 0.10                          # Epanechnikov kernel bandwidth
CAL_MIN_EFF_N = 5                             # Min neighbors required per estimate

# --- Bootstrap confidence intervals (for calibration curves) ---
BOOTSTRAP_CI = True    # Set True to add shaded CI bands (slow with many markets)
BOOTSTRAP_B  = 100      # Number of bootstrap resamples if CI enabled

# --- 3D calibration plot (calibration surface across temporal deciles) ---
PLOT_3D_CALIBRATION = False  # Set True to generate 3D surface plots showing how calibration evolves over time
CONTOUR_Z_OPACITY = 0.1     # Opacity for Z-contours (constant calibration lines): 0.0 = invisible, 1.0 = solid
CONTOUR_XY_OPACITY = 0.1    # Opacity for X/Y-contours (constant decile/price lines): 0.0 = invisible, 1.0 = solid
CONTOUR_Z_SPACING = 0.1     # Spacing between Z-contours (e.g., 0.1 = lines at 0.0, 0.1, 0.2, ..., 1.0)
CONTOUR_Y_SPACING = 0.1     # Spacing between Y-contours (price levels, e.g., 0.1 = lines at 0.1, 0.2, ..., 0.9)
CONTOUR_X_SPACING = 1       # Spacing between X-contours (decile levels, e.g., 1 = lines at each decile)

# --- Paths ---
DATA_DIR   = SCRIPT_DIR / "kalshi_data"
OUTPUT_DIR = SCRIPT_DIR / "kalshi_plots"

# Target categories — should match kalshi_data_fetcher.py
TARGET_CATEGORIES = [
    'Politics', 'Finance', 'Crypto', 'Entertainment',
    'Economics', 'Science', 'Mentions', 'Sports'
]

# ============================================================================
# STEP 1 — LOAD & PREPROCESS ONE MARKET CSV
# ============================================================================

def load_and_preprocess(csv_path: Path) -> Optional[pd.DataFrame]:
    """
    Load one market CSV, clean it, apply all filters, and assign temporal deciles.
    Returns None if the market should be skipped for any reason.

    Key steps:
    - Forward-fill zero prices: price=0 means no trades that period, so the
      true price is whatever it was last — this prevents false price drops to 0.
    - Normalize price to [0, 1] in case it was stored in cents.
    - Apply volume, market length, and date filters.
    - Find the effective end time (when price locks in close to final outcome)
      and truncate the series there, removing the flat tail.
    - Assign 10 temporal deciles to the remaining rows.
    """
    try:
        df = pd.read_csv(csv_path)
    except Exception as e:
        return None

    # --- Validate required columns ---
    required = ['end_period_ts', 'price_mean_dollars', 'outcome',
                'volume', 'total_volume', 'expiration_time', 'category']
    if any(c not in df.columns for c in required):
        return None

    if df.empty:
        return None

    # --- Parse timestamps ---
    df['time'] = pd.to_datetime(df['end_period_ts'], unit='s', utc=True)
    df = df.sort_values('time').reset_index(drop=True)

    # --- Forward-fill zero prices ---
    # price=0 indicates no trading volume for that period, not an actual $0 price.
    # Replace with NaN then forward-fill from the last valid (non-zero) price.
    price = pd.to_numeric(df['price_mean_dollars'], errors='coerce')
    price = price.where(price != 0, other=np.nan)

    first_valid = price.first_valid_index()
    if first_valid is None:
        return None  # entire series has no valid price

    # Trim leading rows before first valid price, then forward-fill
    price = price.loc[first_valid:].ffill()
    df = df.loc[first_valid:].copy()
    df['price'] = price.values
    df = df[df['price'].notna()].copy()

    if df.empty:
        return None

    # --- Normalize price to [0, 1] (in case it was stored as cents 0-100) ---
    if df['price'].max() > 1.0001:
        df['price'] = df['price'] / 100.0

    # --- Extract market outcome (must be a single constant 0 or 1) ---
    valid_outcomes = df['outcome'].dropna().unique()
    valid_outcomes = [o for o in valid_outcomes if o in (0, 1, 0.0, 1.0)]
    if len(valid_outcomes) != 1:
        return None
    outcome = float(valid_outcomes[0])
    df['outcome_val'] = outcome

    # --- Per-period volume ---
    df['vol'] = pd.to_numeric(df['volume'], errors='coerce').fillna(0).clip(lower=0)

    # --- Total lifetime volume filter ---
    # Use the API-provided total_volume (first row), not the sum of period volumes
    total_vol = pd.to_numeric(df['total_volume'].iloc[0], errors='coerce')
    if pd.isna(total_vol):
        total_vol = df['vol'].sum()

    if MIN_VOLUME is not None and total_vol < MIN_VOLUME:
        return None
    if MAX_VOLUME is not None and total_vol > MAX_VOLUME:
        return None

    df['total_volume_market'] = total_vol

    # --- Market length filter (duration from first to last timestamp) ---
    # Calculate in hours before truncation by effective end
    if len(df) > 0:
        market_length_hours = (df['time'].iloc[-1] - df['time'].iloc[0]).total_seconds() / 3600
        if MIN_MARKET_LENGTH_HOURS is not None and market_length_hours < MIN_MARKET_LENGTH_HOURS:
            return None
        if MAX_MARKET_LENGTH_HOURS is not None and market_length_hours > MAX_MARKET_LENGTH_HOURS:
            return None
        df['market_length_hours'] = market_length_hours
    else:
        return None

    # --- Date range filter (by expiration_time) ---
    exp_raw = df['expiration_time'].iloc[0]
    if pd.notna(exp_raw) and (DATE_START is not None or DATE_END is not None):
        try:
            exp_dt = pd.to_datetime(exp_raw, utc=True)
            if DATE_START is not None and exp_dt < pd.to_datetime(DATE_START, utc=True):
                return None
            if DATE_END is not None and exp_dt > pd.to_datetime(DATE_END, utc=True):
                return None
        except Exception:
            pass

    # --- Find effective end and truncate ---
    # Pass unix timestamps (seconds) to avoid tz-awareness issues
    unix_times = df['end_period_ts'].astype(float).values
    eff_end_unix = find_effective_end(
        unix_times,
        df['price'].values,
        outcome,
        brier_threshold=BRIER_THRESHOLD
    )
    df = df[df['end_period_ts'].astype(float) <= eff_end_unix].copy()

    if len(df) < N_DECILES:
        return None  # too few points to split into deciles

    # --- Assign temporal deciles ---
    # D1 = earliest rows, D10 = latest rows in the market lifetime
    labels = [f'D{i}' for i in range(1, N_DECILES + 1)]
    df['temporal_decile'] = pd.qcut(
        np.arange(len(df)), q=N_DECILES, labels=labels
    ).astype(str)

    df['market_id'] = csv_path.stem
    df['category']  = str(df['category'].iloc[0])
    df['tags']      = str(df['tags'].iloc[0]) if 'tags' in df.columns else ''

    return df


def find_effective_end(times, prices, outcome, brier_threshold):
    """
    Find the cutoff point by scanning backward from the end and finding the first
    point where price deviates from the outcome by more than brier_threshold.

    The cutoff is at index i+1 (one point after the deviation).

    This clips the flat 'priced-in' tail from markets, which would skew
    the calibration curves if included (price stays at 0.97 or 0.03 for weeks).

    Returns the cutoff timestamp (unix seconds as float).
    """
    n = len(times)
    if n == 0:
        return times[-1]

    brier  = (prices - outcome) ** 2
    stable = brier <= brier_threshold

    # Scan backward from end to find first deviation point
    i = n - 1
    while i >= 0 and stable[i]:
        i -= 1

    # i is now the last index where price deviated (or -1 if all stable)
    # Cutoff at i+1 (first stable point after deviation)
    cutoff_index = i + 1

    if cutoff_index >= n:
        return float(times[-1])  # No stable tail found — keep full series

    if cutoff_index <= 0:
        return float(times[-1])  # Entire series is stable — keep it

    return float(times[cutoff_index])  # Truncate at first stable point after deviation


# ============================================================================
# STEP 2 — SUMMARISE EACH MARKET INTO DECILE BINS
# ============================================================================

def summarise_by_decile(df: pd.DataFrame) -> pd.DataFrame:
    """
    Collapse each market's time series into N_DECILES rows, one per temporal bin.
    Per decile computes:
      - n_obs:           number of time steps
      - total_volume:    sum of per-period volume in this decile
      - avg_price_vol_w: volume-weighted average price
      - emp_freq_vol_w:  volume-weighted empirical outcome frequency
      - avg_price_unw:   simple (unweighted) average price
    """
    def decile_stats(g):
        vol   = g['vol'].values
        price = g['price'].values
        out   = g['outcome_val'].values[0]
        total = vol.sum()

        if total > 0:
            avg_price_w = (price * vol).sum() / total
            emp_freq_w  = (out   * vol).sum() / total  # outcome is constant per market
        else:
            avg_price_w = price.mean()
            emp_freq_w  = float(out)

        return pd.Series({
            'n_obs':           len(g),
            'total_volume':    total,
            'avg_price_vol_w': avg_price_w,
            'emp_freq_vol_w':  emp_freq_w,
            'avg_price_unw':   price.mean(),
        })

    group_cols = ['market_id', 'temporal_decile', 'outcome_val',
                  'total_volume_market', 'category', 'tags']

    with warnings.catch_warnings():
        warnings.simplefilter('ignore')
        summary = (
            df.groupby(group_cols, observed=True)
              .apply(decile_stats)
              .reset_index()
        )

    return summary


# ============================================================================
# STEP 3 — CALIBRATION CURVE (local linear, Epanechnikov kernel)
# ============================================================================

def _epanechnikov(u: np.ndarray) -> np.ndarray:
    """Epanechnikov kernel: 0.75*(1-u^2) for |u|<=1, else 0."""
    k = np.zeros_like(u, dtype=float)
    inside = np.abs(u) <= 1
    k[inside] = 0.75 * (1.0 - u[inside] ** 2)
    return k


def _local_linear_at(p0, p, y, w, h, min_eff_n):
    """
    Local linear estimate of E[Y | price = p0] using Epanechnikov kernel.
    Closed-form weighted least squares; falls back to Nadaraya-Watson if singular.
    """
    u = (p - p0) / h
    k = _epanechnikov(u)
    weights = k * w

    eff = weights > 0
    if eff.sum() < min_eff_n:
        return np.nan

    x  = p[eff] - p0
    wi = weights[eff]
    yi = y[eff]

    S0 = wi.sum()
    S1 = (wi * x).sum()
    S2 = (wi * x ** 2).sum()
    T0 = (wi * yi).sum()
    T1 = (wi * x * yi).sum()

    det = S0 * S2 - S1 ** 2
    if not np.isfinite(det) or abs(det) < 1e-12:
        return T0 / S0  # Nadaraya-Watson fallback

    return float((S2 * T0 - S1 * T1) / det)


def compute_calibration_curves(df_raw: pd.DataFrame,
                                weighted: bool) -> pd.DataFrame:
    """
    For each temporal decile compute the calibration curve on CAL_GRID.

    Uses individual hourly price observations (one row per time step) so the
    estimator has hundreds of data points per decile — the same approach as
    Page & Clemen (2013).  Each observation is (price_t, outcome_m) where
    outcome_m is the final binary outcome of the market that produced price_t.

    Returns a DataFrame with columns: temporal_decile, price, ehat
    """
    rows = []
    for decile in [f'D{i}' for i in range(1, N_DECILES + 1)]:
        sub = df_raw[df_raw['temporal_decile'] == decile]
        if len(sub) < CAL_MIN_EFF_N:
            continue

        p = sub['price'].values
        y = sub['outcome_val'].values          # binary 0/1 final outcome
        w = sub['vol'].values if weighted else np.ones(len(sub))
        w = np.where(w > 0, w, 1.0)           # treat 0-volume periods as weight=1

        mask = np.isfinite(p) & np.isfinite(y) & np.isfinite(w)
        p, y, w = p[mask], y[mask], w[mask]
        if len(p) < CAL_MIN_EFF_N:
            continue

        for p0 in CAL_GRID:
            ehat = _local_linear_at(p0, p, y, w, CAL_BANDWIDTH, CAL_MIN_EFF_N)
            rows.append({'temporal_decile': decile, 'price': p0, 'ehat': ehat})

    return pd.DataFrame(rows)


def _bootstrap_calibration_ci(df_raw: pd.DataFrame,
                               weighted: bool, B: int) -> pd.DataFrame:
    """
    Clustered bootstrap confidence intervals for calibration curves.
    Resamples whole markets (clusters) from the raw per-timestep data to
    preserve within-market correlation.
    """
    markets = df_raw['market_id'].unique()
    boot_all = []

    for b in range(B):
        sampled = np.random.choice(markets, size=len(markets), replace=True)
        boot_df = pd.concat(
            [df_raw[df_raw['market_id'] == m] for m in sampled],
            ignore_index=True
        )
        curve = compute_calibration_curves(boot_df, weighted)
        curve['b'] = b
        boot_all.append(curve)

    if not boot_all:
        return pd.DataFrame()

    combined = pd.concat(boot_all, ignore_index=True)
    ci = (
        combined.groupby(['temporal_decile', 'price'])['ehat']
                .quantile([0.025, 0.975])
                .unstack()
                .reset_index()
    )
    ci.columns = ['temporal_decile', 'price', 'lower', 'upper']
    return ci


# ============================================================================
# STEP 4 — PLOTTING
# ============================================================================

def _get_decile_colors():
    """Return N_DECILES colors spanning green (early) to red (late)."""
    cmap = plt.colormaps.get_cmap('RdYlGn_r').resampled(N_DECILES)
    return [cmap(i / (N_DECILES - 1)) for i in range(N_DECILES)]


def plot_calibration(df_raw: pd.DataFrame, group_name: str,
                     weighted: bool, out_dir: Path):
    """
    Calibration plot — 10 subplots (2 rows x 5 cols), one per temporal decile.

    Each subplot:
      x = market price p  (0–1)
      y = estimated E[outcome | p]  (local linear regression on individual observations)
      Dashed diagonal = perfect calibration reference.
      Shaded band = bootstrap CI (if BOOTSTRAP_CI=True).

    Data: individual hourly observations (price_t, outcome_m) per time step,
    matching the Page & Clemen (2013) methodology.
    D1 = earliest part of market lifetime, D10 = closest to expiration.
    """
    curves = compute_calibration_curves(df_raw, weighted)
    if curves.empty:
        print(f"    [!] Not enough data for calibration: {group_name}")
        return

    colors        = _get_decile_colors()
    n_markets     = df_raw['market_id'].nunique()
    w_label       = 'Volume-weighted' if weighted else 'Unweighted'
    decile_labels = [f'D{i}' for i in range(1, N_DECILES + 1)]

    # Observation counts per decile (individual time steps)
    obs_counts = df_raw.groupby('temporal_decile').size()

    # Optional bootstrap CI bands
    ci = pd.DataFrame()
    if BOOTSTRAP_CI and n_markets >= 5:
        ci = _bootstrap_calibration_ci(df_raw, weighted, BOOTSTRAP_B)

    fig, axes = plt.subplots(2, 5, figsize=(18, 7), sharex=True, sharey=True)
    fig.suptitle(
        f'Calibration of Kalshi Prices  —  {group_name}\n'
        f'{w_label}  |  n = {n_markets} markets  (D1 = early, D10 = late)',
        fontsize=12, fontweight='bold'
    )

    for i, decile in enumerate(decile_labels):
        ax     = axes.flat[i]
        color  = colors[i]
        sub    = curves[curves['temporal_decile'] == decile].dropna(subset=['ehat'])
        n_obs  = int(obs_counts.get(decile, 0))

        # Diagonal perfect-calibration reference
        ax.plot([0, 1], [0, 1], color='black', linestyle='--',
                linewidth=0.9, alpha=0.45)

        # CI band
        if not ci.empty:
            ci_sub = ci[ci['temporal_decile'] == decile]
            if not ci_sub.empty:
                ax.fill_between(ci_sub['price'], ci_sub['lower'], ci_sub['upper'],
                                color=color, alpha=0.20)

        # Calibration curve
        if not sub.empty:
            ax.plot(sub['price'], sub['ehat'],
                    color=color, linewidth=2.0, solid_capstyle='round')

        ax.set_xlim(0, 1)
        ax.set_ylim(0, 1)
        ax.set_aspect('equal')
        ax.set_title(f'{decile}  ({n_obs:,} obs)', fontsize=9)
        ax.grid(True, alpha=0.20)
        ax.tick_params(labelsize=7)

    # Axis labels on edges only
    for ax in axes[1]:
        ax.set_xlabel('Price  p', fontsize=8)
    for ax in axes[:, 0]:
        ax.set_ylabel('Estimated E[y | p]', fontsize=8)

    fig.tight_layout()
    safe = group_name.replace(' ', '_').replace('/', '-')
    fig.savefig(out_dir / f'{safe}.png', dpi=150, bbox_inches='tight')
    plt.close(fig)
    print(f"    [OK] Calibration: {safe}.png")


def plot_price_trajectory(df_raw: pd.DataFrame, group_name: str,
                          out_dir: Path):
    """
    Price trajectory plot — 10 subplots (2 rows x 5 cols), one per temporal decile.

    Each subplot:
      x = normalized position within that decile window [0, 1]
      y = price [0, 1]
      Individual market lines: thin, semi-transparent, green=YES / red=NO outcome.
      Thick mean lines (all / YES / NO) summarise the distribution.
    """
    N_MEAN_BINS   = 25   # x-bins used to compute the mean lines
    n_markets     = df_raw['market_id'].nunique()
    decile_labels = [f'D{i}' for i in range(1, N_DECILES + 1)]
    bin_edges     = np.linspace(0, 1, N_MEAN_BINS + 1)
    bin_mids      = (bin_edges[:-1] + bin_edges[1:]) / 2

    fig, axes = plt.subplots(2, 5, figsize=(20, 8), sharex=True, sharey=True)
    fig.suptitle(
        f'Price Trajectory Within Each Temporal Decile\n'
        f'{group_name}  (n = {n_markets} markets)',
        fontsize=13, fontweight='bold'
    )

    for i, decile in enumerate(decile_labels):
        ax = axes.flat[i]
        sub = df_raw[df_raw['temporal_decile'] == decile]

        if sub.empty:
            ax.set_title(f'D{i + 1} (no data)', fontsize=9)
            continue

        bin_all = [[] for _ in range(N_MEAN_BINS)]
        bin_yes = [[] for _ in range(N_MEAN_BINS)]
        bin_no  = [[] for _ in range(N_MEAN_BINS)]

        for _, m_data in sub.groupby('market_id'):
            m_data  = m_data.sort_values('end_period_ts').reset_index(drop=True)
            n       = len(m_data)
            if n == 0:
                continue
            x       = np.linspace(0, 1, n)
            prices  = m_data['price'].values
            outcome = float(m_data['outcome_val'].iloc[0])
            color   = '#2ca02c' if outcome == 1.0 else '#d62728'

            ax.plot(x, prices, color=color, alpha=0.12, linewidth=0.6, rasterized=True)

            # Accumulate into bins for mean lines
            valid = np.isfinite(prices)
            idxs  = np.clip((x[valid] * N_MEAN_BINS).astype(int), 0, N_MEAN_BINS - 1)
            for bi, pi in zip(idxs, prices[valid]):
                bin_all[bi].append(pi)
                (bin_yes if outcome == 1.0 else bin_no)[bi].append(pi)

        # Draw mean lines
        for bins, color, lw in [
            (bin_all, 'black',   2.2),
            (bin_yes, '#2ca02c', 1.6),
            (bin_no,  '#d62728', 1.6),
        ]:
            means = np.array([np.mean(b) if b else np.nan for b in bins])
            ok    = np.isfinite(means)
            if ok.sum() >= 2:
                ax.plot(bin_mids[ok], means[ok], color=color, linewidth=lw,
                        zorder=5, alpha=0.9)

        n_sub = sub['market_id'].nunique()
        ax.set_title(f'D{i + 1}  (n={n_sub})', fontsize=9)
        ax.axhline(0.5, color='gray', linestyle=':', linewidth=0.8, alpha=0.4)
        ax.set_xlim(0, 1)
        ax.set_ylim(-0.02, 1.02)
        ax.grid(True, alpha=0.15)
        ax.tick_params(labelsize=7)

    # Axis labels on edge subplots only
    for ax in axes[1]:
        ax.set_xlabel('Position within decile window', fontsize=8)
    for ax in axes[:, 0]:
        ax.set_ylabel('Price', fontsize=8)

    # Shared legend
    from matplotlib.lines import Line2D
    legend_elements = [
        Line2D([0], [0], color='#2ca02c', linewidth=2.0, label='YES outcome (mean)'),
        Line2D([0], [0], color='#d62728', linewidth=2.0, label='NO outcome (mean)'),
        Line2D([0], [0], color='black',   linewidth=2.2, label='All markets (mean)'),
    ]
    fig.legend(handles=legend_elements, loc='lower center', ncol=3,
               fontsize=9, bbox_to_anchor=(0.5, -0.01))

    fig.tight_layout(rect=[0, 0.05, 1, 1])
    safe = group_name.replace(' ', '_').replace('/', '-')
    fig.savefig(out_dir / f'{safe}.png', dpi=150, bbox_inches='tight')
    plt.close(fig)
    print(f"    [OK] Trajectory:  {safe}.png")


def plot_calibration_3d(df_raw: pd.DataFrame, group_name: str,
                        weighted: bool, out_dir: Path):
    """
    Interactive 3D surface plot showing how calibration evolves across temporal deciles.

    X-axis: Temporal position (D1=early to D10=late)
    Y-axis: Market price (0-1)
    Z-axis: E[outcome | price] (calibration)

    This visualizes whether markets become better or worse calibrated as they
    approach expiration. Plot is saved and displayed interactively for rotation.

    Uses Plotly for better 3D rendering. Falls back to matplotlib if Plotly unavailable.
    """
    from scipy.interpolate import interp1d

    # Try Plotly first (better 3D rendering)
    try:
        import plotly.graph_objects as go
        use_plotly = True
    except ImportError:
        use_plotly = False
        print("    [!] Plotly not installed, using matplotlib (install with: pip install plotly)")

    if use_plotly:
        _plot_calibration_3d_plotly(df_raw, group_name, weighted, out_dir)
    else:
        _plot_calibration_3d_matplotlib(df_raw, group_name, weighted, out_dir)


def _plot_calibration_3d_plotly(df_raw: pd.DataFrame, group_name: str,
                                 weighted: bool, out_dir: Path):
    """Plotly-based 3D calibration plot with superior rendering and interactivity."""
    import plotly.graph_objects as go
    from scipy.interpolate import interp1d

    # Compute calibration curves for all deciles
    curves = compute_calibration_curves(df_raw, weighted)
    if curves.empty:
        print(f"    [!] Not enough data for 3D calibration: {group_name}")
        return

    n_markets = df_raw['market_id'].nunique()
    w_label = 'Volume-weighted' if weighted else 'Unweighted'
    decile_labels = [f'D{i}' for i in range(1, N_DECILES + 1)]

    # Build meshgrid for surface plot
    # X = decile numbers (1-10), Y = price grid (AXES FLIPPED)
    prices_unique = np.sort(curves['price'].unique())
    decile_nums = np.arange(1, N_DECILES + 1)

    # Create a matrix: rows = deciles, cols = prices
    Z = np.full((N_DECILES, len(prices_unique)), np.nan)

    for i, decile in enumerate(decile_labels):
        sub = curves[curves['temporal_decile'] == decile]
        if not sub.empty:
            # Interpolate to align with common price grid
            valid = sub.dropna(subset=['ehat'])
            if len(valid) > 1:
                # Sort by price
                valid = valid.sort_values('price')
                interp_func = interp1d(
                    valid['price'].values,
                    valid['ehat'].values,
                    kind='linear',
                    bounds_error=False,
                    fill_value=np.nan
                )
                Z[i, :] = interp_func(prices_unique)

    # Create meshgrid with FLIPPED axes: X=deciles, Y=prices
    X, Y = np.meshgrid(decile_nums, prices_unique)
    Z_transposed = Z.T  # Transpose Z to match flipped meshgrid

    # Create Plotly figure
    fig = go.Figure()

    # Add calibration surface with contour lines
    colorg = 70
    fig.add_trace(go.Surface(
        x=X, y=Y, z=Z_transposed,
        colorscale='Viridis',
        opacity=0.9,
        name='Calibration',
        showscale=True,
        colorbar=dict(title='E[Outcome|Price]', x=1.1),
        contours=dict(
            z=dict(
                show=CONTOUR_Z_OPACITY > 0,
                usecolormap=False,
                color=f'rgba({colorg},{colorg},{colorg},{CONTOUR_Z_OPACITY})',
                width=2,
                highlightcolor=f'rgba({colorg},{colorg},{colorg},{CONTOUR_Z_OPACITY})',
                highlightwidth=3,
                project=dict(z=False),
                start=0.0,
                end=1.0,
                size=CONTOUR_Z_SPACING
            ),
            y=dict(
                show=CONTOUR_XY_OPACITY > 0,
                usecolormap=False,
                color=f'rgba({colorg},{colorg},{colorg},{CONTOUR_XY_OPACITY})',
                width=1,
                highlightcolor=f'rgba({colorg},{colorg},{colorg},{CONTOUR_XY_OPACITY})',
                highlightwidth=2,
                project=dict(y=False),
                start=0.0,
                end=1.0,
                size=CONTOUR_Y_SPACING
            ),
            x=dict(
                show=CONTOUR_XY_OPACITY > 0,
                usecolormap=False,
                color=f'rgba({colorg},{colorg},{colorg},{CONTOUR_XY_OPACITY})',
                width=1,
                highlightcolor=f'rgba({colorg},{colorg},{colorg},{CONTOUR_XY_OPACITY})',
                highlightwidth=2,
                project=dict(x=False),
                start=1,
                end=N_DECILES,
                size=CONTOUR_X_SPACING
            )
        )
    ))

    # Add perfect calibration reference plane
    X_diag, Y_diag = np.meshgrid(decile_nums, prices_unique)
    Z_diag = Y_diag  # Perfect calibration: Z = Y
    fig.add_trace(go.Surface(
        x=X_diag, y=Y_diag, z=Z_diag,
        colorscale=[[0, 'rgba(255,0,0,0.2)'], [1, 'rgba(255,0,0,0.2)']],
        showscale=False,
        name='Perfect Calibration',
        opacity=0.3
    ))

    # Add grid lines on reference plane
    # Horizontal lines (constant price levels)
    price_levels = np.linspace(0.1, 0.9, 9)
    for price_level in price_levels:
        fig.add_trace(go.Scatter3d(
            x=decile_nums,
            y=np.full_like(decile_nums, price_level, dtype=float),
            z=np.full_like(decile_nums, price_level, dtype=float),
            mode='lines',
            line=dict(color='darkred', width=4),
            showlegend=False,
            hoverinfo='skip'
        ))

    # Vertical lines (constant decile lines)
    for decile in decile_nums:
        y_line = np.linspace(0, 1, 30)
        fig.add_trace(go.Scatter3d(
            x=np.full_like(y_line, decile),
            y=y_line,
            z=y_line,
            mode='lines',
            line=dict(color='black', width=3),
            showlegend=False,
            hoverinfo='skip'
        ))

    # Update layout
    fig.update_layout(
        title=dict(
            text=f'3D Calibration Surface — {group_name}<br>{w_label} | n = {n_markets:,} markets',
            x=0.5, xanchor='center'
        ),
        scene=dict(
            xaxis=dict(title='Temporal Decile (D1=early → D10=late)', range=[1, N_DECILES]),
            yaxis=dict(title='Market Price', range=[0, 1]),
            zaxis=dict(title='E[Outcome | Price]', range=[0, 1]),
            camera=dict(eye=dict(x=1.5, y=1.5, z=1.3)),
            aspectmode='cube'
        ),
        width=1200,
        height=800,
        showlegend=False
    )

    # Save as HTML (interactive) and PNG (static)
    out_dir.mkdir(parents=True, exist_ok=True)
    safe = group_name.replace(' ', '_').replace('/', '-')

    html_path = out_dir / f'{safe}.html'
    fig.write_html(str(html_path))
    print(f"    [OK] 3D Cal:      {safe}.html (interactive HTML)")

    # Also save static PNG
    try:
        png_path = out_dir / f'{safe}.png'
        fig.write_image(str(png_path), width=1200, height=800)
        print(f"    [OK] 3D Cal:      {safe}.png (static image)")
    except Exception:
        print(f"    [!] Could not save PNG (install kaleido: pip install kaleido)")

    # Show interactive plot
    fig.show()


def _plot_calibration_3d_matplotlib(df_raw: pd.DataFrame, group_name: str,
                                    weighted: bool, out_dir: Path):
    """Matplotlib-based 3D calibration plot (fallback if Plotly unavailable)."""
    from scipy.interpolate import interp1d

    # Compute calibration curves for all deciles
    curves = compute_calibration_curves(df_raw, weighted)
    if curves.empty:
        print(f"    [!] Not enough data for 3D calibration: {group_name}")
        return

    n_markets = df_raw['market_id'].nunique()
    w_label = 'Volume-weighted' if weighted else 'Unweighted'
    decile_labels = [f'D{i}' for i in range(1, N_DECILES + 1)]

    # Build meshgrid for surface plot
    # X = decile numbers (1-10), Y = price grid (AXES FLIPPED)
    prices_unique = np.sort(curves['price'].unique())
    decile_nums = np.arange(1, N_DECILES + 1)

    # Create a matrix: rows = deciles, cols = prices
    Z = np.full((N_DECILES, len(prices_unique)), np.nan)

    for i, decile in enumerate(decile_labels):
        sub = curves[curves['temporal_decile'] == decile]
        if not sub.empty:
            # Interpolate to align with common price grid
            valid = sub.dropna(subset=['ehat'])
            if len(valid) > 1:
                # Sort by price
                valid = valid.sort_values('price')
                interp_func = interp1d(
                    valid['price'].values,
                    valid['ehat'].values,
                    kind='linear',
                    bounds_error=False,
                    fill_value=np.nan
                )
                Z[i, :] = interp_func(prices_unique)

    # Create meshgrid with FLIPPED axes: X=deciles, Y=prices
    X, Y = np.meshgrid(decile_nums, prices_unique)
    Z_transposed = Z.T  # Transpose Z to match flipped meshgrid

    # MATPLOTLIB 3D PLOT (COMMENTED OUT - rendering issues, kept for fallback)
    # Create 3D plot
    fig = plt.figure(figsize=(12, 8))
    ax = fig.add_subplot(111, projection='3d')

    # Plot surface with smooth shading
    surf = ax.plot_surface(X, Y, Z_transposed, cmap='viridis', alpha=0.95,
                           edgecolor='none', antialiased=True)

    # Add contour lines on the bottom plane for reference
    ax.contour(X, Y, Z_transposed, levels=10, colors='gray', alpha=0.5,
               linestyles='solid', linewidths=0.5, offset=0)

    # Plot diagonal reference plane (perfect calibration) with prominent grid
    # For perfect calibration: Z = Y (price)
    X_diag, Y_diag = np.meshgrid(decile_nums, prices_unique)
    Z_diag = Y_diag  # Perfect calibration: E[outcome|price] = price
    ax.plot_surface(X_diag, Y_diag, Z_diag, alpha=0.15, color='red',
                    edgecolor='none', antialiased=True,
                    label='Perfect calibration')

    # Add grid lines on the reference plane for visibility and to show intersection
    # Horizontal lines (constant price levels)
    price_levels = np.linspace(0.1, 0.9, 9)
    for price_level in price_levels:
        x_line = decile_nums
        y_line = np.full_like(x_line, price_level)
        z_line = y_line  # On reference plane, Z = Y
        ax.plot(x_line, y_line, z_line, color='darkred', linewidth=2,
                alpha=0.8, linestyle='-', zorder=5)

    # Vertical lines (constant decile lines)
    for decile in decile_nums:
        y_line = np.linspace(0, 1, 30)
        x_line = np.full_like(y_line, decile)
        z_line = y_line  # On reference plane, Z = Y
        ax.plot(x_line, y_line, z_line, color='black', linewidth=1.5,
                alpha=0.6, linestyle='-', zorder=5)

    # Labels and title (FLIPPED)
    ax.set_xlabel('Temporal Decile (D1=early → D10=late)', fontsize=10, labelpad=10)
    ax.set_ylabel('Market Price', fontsize=10, labelpad=10)
    ax.set_zlabel('E[Outcome | Price]', fontsize=10, labelpad=10)
    ax.set_title(
        f'3D Calibration Surface  —  {group_name}\n'
        f'{w_label}  |  n = {n_markets:,} markets  |  Interactive: rotate to explore',
        fontsize=11, fontweight='bold', pad=20
    )

    # Set axis limits (FLIPPED)
    ax.set_xlim(1, N_DECILES)
    ax.set_ylim(0, 1)
    ax.set_zlim(0, 1)

    # Customize viewing angle for better visibility
    ax.view_init(elev=25, azim=45)

    # Add colorbar
    fig.colorbar(surf, ax=ax, shrink=0.5, aspect=10, pad=0.1,
                 label='E[Outcome | Price]')

    # Grid
    ax.grid(True, alpha=0.3)

    # Save
    out_dir.mkdir(parents=True, exist_ok=True)
    safe = group_name.replace(' ', '_').replace('/', '-')
    fig.savefig(out_dir / f'{safe}.png', dpi=150, bbox_inches='tight')

    print(f"    [OK] 3D Cal:      {safe}.png (matplotlib, interactive window opened)")

    # Show interactive plot (will open in new window for rotation)
    plt.show(block=False)  # Non-blocking so script continues


# ============================================================================
# MAIN
# ============================================================================

def main():
    # Enable interactive backend for 3D plots if needed
    if PLOT_3D_CALIBRATION:
        original_backend = matplotlib.get_backend()
        plt.switch_backend('TkAgg')  # Interactive backend

    mode = f"by_{GROUP_BY}_{'weighted' if WEIGHTED else 'unweighted'}"

    print("=" * 80)
    print("KALSHI MARKET DATA PROCESSOR")
    print("=" * 80)
    print(f"  Mode:             {mode}")
    print(f"  Filter group:     {FILTER_GROUP or 'all'}")
    print(f"  Max markets:      {MAX_MARKETS}")
    print(f"  Volume filter:    {MIN_VOLUME} - {MAX_VOLUME}")
    print(f"  Market length:    {MIN_MARKET_LENGTH_HOURS or 'any'}h - {MAX_MARKET_LENGTH_HOURS or 'any'}h")
    print(f"  Date range:       {DATE_START or 'any'} to {DATE_END or 'any'}")
    print(f"  Stability window: {WINDOW_HOURS}h  (Brier threshold: {BRIER_THRESHOLD:.6f})")
    print(f"  Temporal deciles: {N_DECILES}")
    print(f"  Bootstrap CI:     {BOOTSTRAP_CI}" +
          (f" (B={BOOTSTRAP_B})" if BOOTSTRAP_CI else ""))
    print(f"  3D Calibration:   {PLOT_3D_CALIBRATION}")
    print()

    # --- Set up output directories ---
    cal_dir  = OUTPUT_DIR / mode / "calibration"
    traj_dir = OUTPUT_DIR / mode / "price_trajectory"
    cal_3d_dir = OUTPUT_DIR / mode / "calibration_3d"
    cal_dir.mkdir(parents=True, exist_ok=True)
    traj_dir.mkdir(parents=True, exist_ok=True)
    if PLOT_3D_CALIBRATION:
        cal_3d_dir.mkdir(parents=True, exist_ok=True)

    # --- Find all CSV files ---
    all_csvs = sorted(DATA_DIR.glob("**/*.csv"))
    print(f"Found {len(all_csvs)} CSV files in {DATA_DIR}")
    print("Loading and preprocessing markets...\n")

    all_summaries = []
    all_raw_dfs   = []
    processed = 0
    skipped   = 0

    for csv_path in all_csvs:
        if processed >= MAX_MARKETS:
            break

        df = load_and_preprocess(csv_path)
        if df is None:
            skipped += 1
            continue

        summary = summarise_by_decile(df)
        if summary.empty:
            skipped += 1
            continue

        all_summaries.append(summary)
        all_raw_dfs.append(
            df[['end_period_ts', 'price', 'vol', 'outcome_val',
                'temporal_decile', 'market_id', 'category', 'tags']].copy()
        )
        processed += 1

        if processed % 100 == 0:
            print(f"  {processed} markets loaded...")

    print(f"\n[OK] Loaded {processed} markets  |  Skipped {skipped}")

    if not all_summaries:
        print("[X] No valid markets — nothing to plot.")
        return

    combined = pd.concat(all_summaries, ignore_index=True)
    all_raw  = pd.concat(all_raw_dfs,   ignore_index=True)

    # --- Show category distribution ---
    print("\nCategory distribution in loaded markets:")
    category_counts = combined.groupby('category')['market_id'].nunique().sort_values(ascending=False)
    for cat, count in category_counts.items():
        print(f"  {cat:<20} {count:>5} markets")
    print()

    # --- Define groups and how to filter them ---
    if GROUP_BY == 'category':
        groups = TARGET_CATEGORIES

        def get_group_df(g):
            return combined[combined['category'] == g]

        def get_group_raw_df(g):
            return all_raw[all_raw['category'] == g]

    elif GROUP_BY == 'tags':
        groups = CUSTOM_TAGS

        def get_group_df(g):
            # A market can have multiple comma-separated tags
            mask = combined['tags'].fillna('').apply(
                lambda t: g in [x.strip() for x in t.split(',') if x.strip()]
            )
            return combined[mask]

        def get_group_raw_df(g):
            mask = all_raw['tags'].fillna('').apply(
                lambda t: g in [x.strip() for x in t.split(',') if x.strip()]
            )
            return all_raw[mask]

    elif GROUP_BY == 'all':
        groups = ['All Markets']

        def get_group_df(_g):
            # Return all markets regardless of group
            return combined

        def get_group_raw_df(_g):
            # Return all markets regardless of group
            return all_raw

    else:
        raise ValueError(f"Invalid GROUP_BY value: {GROUP_BY}. Must be 'category', 'tags', or 'all'.")

    # --- Filter to a specific group if requested ---
    if FILTER_GROUP is not None:
        groups = [g for g in groups if g == FILTER_GROUP]
        if not groups:
            print(f"[X] FILTER_GROUP='{FILTER_GROUP}' not found in {GROUP_BY} groups.")
            return

    # --- Generate plots for each group ---
    print(f"\nGenerating plots grouped by {GROUP_BY}...\n")

    for group in groups:
        group_df = get_group_df(group)
        n = group_df['market_id'].nunique() if not group_df.empty else 0

        if group_df.empty or n == 0:
            print(f"  [Skip] {group}: no markets")
            continue

        print(f"  {group}  ({n} markets)")
        plot_calibration(     get_group_raw_df(group), group, WEIGHTED, cal_dir  )
        plot_price_trajectory(get_group_raw_df(group), group,          traj_dir)
        if PLOT_3D_CALIBRATION:
            plot_calibration_3d(get_group_raw_df(group), group, WEIGHTED, cal_3d_dir)

    print(f"\n[OK] All plots saved to: {OUTPUT_DIR / mode}")
    print("     calibration/      - E[outcome|price] curves per decile")
    print("     price_trajectory/ - Average price across deciles")
    if PLOT_3D_CALIBRATION:
        print("     calibration_3d/   - 3D surface plots showing calibration evolution")
        print("\n3D plot windows are open - close them manually when done exploring.")
        print("Press Enter to continue and close all windows...")
        input()  # Wait for user to press Enter
        plt.close('all')  # Close all matplotlib windows
        plt.switch_backend(original_backend)  # Restore original backend


if __name__ == "__main__":
    main()
