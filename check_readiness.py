#!/usr/bin/env python3
"""
Check system readiness for paper trading.
"""

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / 'src'))

print("=" * 70)
print("SYSTEM READINESS CHECK")
print("=" * 70)
print()

# Check 1: Environment Variables
print("1. ENVIRONMENT VARIABLES")
print("-" * 70)
required = {
    'ANTHROPIC_API_KEY': 'Required for LLM calls (FastFilter, Strategist, PricedInAnalyzer)',
}
optional = {
    'KALSHI_EMAIL': 'Optional - only needed for live trading',
    'KALSHI_PASSWORD': 'Optional - only needed for live trading',
    'PAPER_MODE': 'Optional - defaults to true',
    'SPORTS_FILTER': 'Optional - defaults to NBA,NFL,SOCCER',
    'MARKETS_LIMIT': 'Optional - defaults to 50',
    'NITTER_BASE_URL': 'Optional - defaults to http://localhost:8080',
    'NEWS_POLL_INTERVAL': 'Optional - defaults to 10 seconds',
}

all_ok = True
for var, desc in required.items():
    value = os.getenv(var)
    if value:
        print(f"  ✓ {var}: Set ({len(value)} chars)")
    else:
        print(f"  ✗ {var}: NOT SET")
        print(f"    {desc}")
        all_ok = False

print()
for var, desc in optional.items():
    value = os.getenv(var)
    if value:
        print(f"  • {var}: {value}")
    else:
        print(f"  • {var}: Not set (using default)")

print()

# Check 2: Nitter Connection
print("2. NITTER INSTANCE")
print("-" * 70)
try:
    import requests
    nitter_url = os.getenv('NITTER_BASE_URL', 'http://localhost:8080')
    response = requests.get(f"{nitter_url}/ShamsCharania/rss", timeout=5)
    if response.status_code == 200:
        print(f"  ✓ Nitter accessible at {nitter_url}")
    else:
        print(f"  ✗ Nitter returned status {response.status_code}")
        all_ok = False
except Exception as e:
    print(f"  ✗ Cannot connect to Nitter: {e}")
    print(f"    Make sure Docker containers are running: docker compose -f deploy/nitter/docker-compose.yml ps")
    all_ok = False

print()

# Check 3: Python Imports
print("3. PYTHON IMPORTS")
print("-" * 70)
try:
    from kalshi_agent.autonomous.engine import AutonomousTradingEngine
    from kalshi_agent.autonomous.news_monitor import NewsMonitor
    from kalshi_agent.autonomous.nitter_parser import NitterRSSParser
    from kalshi_agent.autonomous.source_analyzer import SourceSpeedAnalyzer
    from kalshi_agent.autonomous.priced_in_analyzer import PricedInAnalyzer
    from kalshi_agent.autonomous.db_logger import DatabaseLogger
    from kalshi_agent.autonomous.fast_filter import FastFilterLLM
    from kalshi_agent.autonomous.strategist import LLMStrategist
    print("  ✓ All core imports successful")
except ImportError as e:
    print(f"  ✗ Import error: {e}")
    all_ok = False

print()

# Check 4: Database Directories
print("4. DATA DIRECTORIES")
print("-" * 70)
data_dir = Path('data')
data_dir.mkdir(exist_ok=True)
if data_dir.exists():
    print(f"  ✓ Data directory exists: {data_dir.absolute()}")
else:
    print(f"  ✗ Cannot create data directory")
    all_ok = False

print()

# Check 5: Component Initialization
print("5. COMPONENT INITIALIZATION")
print("-" * 70)
try:
    # Test component initialization (without API calls)
    from kalshi_agent.autonomous.nitter_parser import NitterRSSParser
    parser = NitterRSSParser()
    print(f"  ✓ NitterRSSParser: {len(parser.all_sources)} sources configured")
    
    from kalshi_agent.autonomous.db_logger import get_db_logger
    db_logger = get_db_logger('data/test.db')
    print("  ✓ DatabaseLogger initialized")
    
    from kalshi_agent.autonomous.source_analyzer import get_source_analyzer
    analyzer = get_source_analyzer('data/test.db')
    print("  ✓ SourceSpeedAnalyzer initialized")
    
except Exception as e:
    print(f"  ✗ Component initialization error: {e}")
    all_ok = False

print()

# Check 6: LLM Components (if API key set)
print("6. LLM COMPONENTS")
print("-" * 70)
if os.getenv('ANTHROPIC_API_KEY'):
    try:
        from kalshi_agent.autonomous.fast_filter import FastFilterLLM
        fast_filter = FastFilterLLM()
        print("  ✓ FastFilterLLM initialized")
        
        from kalshi_agent.autonomous.priced_in_analyzer import get_priced_in_analyzer
        priced_in = get_priced_in_analyzer()
        print("  ✓ PricedInAnalyzer initialized")
        
        from kalshi_agent.autonomous.strategist import get_strategist
        strategist = get_strategist()
        print("  ✓ LLMStrategist initialized")
    except Exception as e:
        print(f"  ✗ LLM component error: {e}")
        all_ok = False
else:
    print("  ⚠ ANTHROPIC_API_KEY not set - LLM components will fail")

print()

# Summary
print("=" * 70)
if all_ok and os.getenv('ANTHROPIC_API_KEY'):
    print("✓ SYSTEM READY FOR PAPER TRADING")
    print()
    print("To start:")
    print("  python run_simple_evolution.py")
else:
    print("✗ SYSTEM NOT READY")
    print()
    if not os.getenv('ANTHROPIC_API_KEY'):
        print("Missing:")
        print("  - ANTHROPIC_API_KEY (required)")
        print()
        print("Set it with:")
        print("  export ANTHROPIC_API_KEY=your_key_here")
print("=" * 70)

