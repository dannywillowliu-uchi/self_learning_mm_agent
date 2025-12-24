"""
Configuration for the self-learning trading agent.
"""
import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

# Paths
PROJECT_ROOT = Path(__file__).parent.parent.parent.parent
DATA_DIR = PROJECT_ROOT / "data"
DB_PATH = DATA_DIR / "market_data.db"
LOGS_DIR = PROJECT_ROOT / "logs"

# Ensure directories exist
DATA_DIR.mkdir(exist_ok=True)
LOGS_DIR.mkdir(exist_ok=True)

# Kalshi API Configuration
KALSHI_API_BASE = os.getenv('KALSHI_API_BASE', 'https://api.elections.kalshi.com/trade-api/v2')
KALSHI_API_KEY_ID = os.getenv('KALSHI_API_KEY_ID')
KALSHI_PRIVATE_KEY = os.getenv('KALSHI_PRIVATE_KEY')

# Data Collection Settings
ORDERBOOK_POLL_INTERVAL_SECONDS = 5
MAX_MARKETS_TO_TRACK = 50

# Fee Structure (Kalshi)
MAKER_FEE_BPS = 0  # Maker fee in basis points
TAKER_FEE_BPS = 7  # Taker fee in basis points (0.07 cents per contract)

# Paper Trading Fill Simulation
FILL_PROBABILITY_AT_TOUCH = 0.3  # Probability when price touches our level
FILL_PROBABILITY_THROUGH = 0.8  # Probability when price moves through
QUEUE_POSITION_ASSUMPTION = 0.7  # Assume we're 70% back in queue (conservative)

# Strategy Defaults
DEFAULT_BASE_SPREAD_CENTS = 4
DEFAULT_INVENTORY_LIMIT = 200
DEFAULT_QUOTE_SIZE = 25
DEFAULT_MIN_EDGE_CENTS = 2

# Risk Controls
MAX_POSITION_PER_MARKET = 500  # Max contracts per side per market
MAX_TOTAL_EXPOSURE = 5000  # Max total contracts across all markets
DAILY_LOSS_LIMIT_CENTS = 10000  # $100 daily loss limit
SINGLE_TRADE_LIMIT = 100  # Max contracts per single order

# Alerting
ALERT_EMAIL = os.getenv('ALERT_EMAIL')
SMTP_SERVER = os.getenv('SMTP_SERVER', 'smtp.gmail.com')
SMTP_PORT = int(os.getenv('SMTP_PORT', '587'))
SMTP_USER = os.getenv('SMTP_USER')
SMTP_PASSWORD = os.getenv('SMTP_PASSWORD')

# Market Categories
MARKET_CATEGORIES = {
    'sports': ['NFL', 'NBA', 'MLB', 'NHL', 'NCAAF', 'NCAAB', 'UFC', 'BOXING'],
    'politics': ['PRES', 'SEN', 'GOV', 'HOUSE', 'SCOTUS', 'FED'],
    'economics': ['CPI', 'GDP', 'JOBS', 'FOMC', 'RATE'],
    'entertainment': ['OSCAR', 'EMMY', 'GRAMMY', 'BILLBOARD', 'TIME'],
    'weather': ['TEMP', 'RAIN', 'SNOW', 'HURRICANE'],
}
