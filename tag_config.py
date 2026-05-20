"""
Tag Configuration

Master configuration file for custom tags used in market classification.
This file is referenced by both kalshi_data_fetcher.py and update_existing_csvs.py
to ensure consistency across all scripts.
"""

# ============================================================================
# CUSTOM TAGS
# ============================================================================

CUSTOM_TAGS = [
    'election',
    'president',
    'congress',
    'senate',
    'vote',
    'government',
    'biden',
    'trump',
    'bitcoin',
    'ethereum',
    'cryptocurrency',
    'blockchain',
    'btc',
    'eth',
    'token',
    'nfl',
    'nba',
    'superbowl',
    'championship',
    'game',
    'team',
    'player',
    'win',
    'federal reserve',
    'interest rate',
    'fomc',
    'powell',
    'monetary policy',
    'apple',
    'google',
    'microsoft',
    'ai',
    'software',
    'startup',
    'ipo',
    'emmys',
    'grammys',
    'music',
    'basketball',
    'football',
    'soccer',
    'tennis',
    'olympics',
    'climate change',
    'global warming',
    'environment',
    'sustainability',
    'renewable energy',
    'economy',
    'recession',
    'inflation',
    'stock market',
    'unemployment'
]

# ============================================================================
# OLLAMA CONFIGURATION
# ============================================================================

OLLAMA_MODEL = "llama3.2:3b"
OLLAMA_URL = "http://localhost:11434/api/generate"
OLLAMA_TIMEOUT = 60  # seconds
