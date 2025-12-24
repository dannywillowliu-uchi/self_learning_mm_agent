#!/usr/bin/env python3
"""
Simple Parameter Evolution Mode

Trades on injury news using basic parameter evolution (StrategyEvolver).
No HexMachina - just evolves trading parameters based on performance.

Focus:
- Injury news only (ESPN)
- Parameter evolution (confidence thresholds, position sizing)
- Simple rule-based strategy
- Fast iteration and learning
"""

import os
import sys
import signal
from datetime import datetime, timezone

# Add src to path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), 'src'))

from kalshi_agent.autonomous.engine import AutonomousTradingEngine
from kalshi_agent.api.client import KalshiClient


def main():
    """Run simple parameter evolution trading system."""
    print("=" * 70)
    print("SIMPLE PARAMETER EVOLUTION MODE")
    print("=" * 70)
    print("Focus: Injury news trading with parameter evolution")
    print("Evolution: StrategyEvolver (text rules + parameters)")
    print("No HexMachina - simplified learning system")
    print("=" * 70)
    print()

    # Configuration
    paper_mode = os.getenv('PAPER_MODE', 'true').lower() == 'true'
    kalshi_email = os.getenv('KALSHI_EMAIL')
    kalshi_password = os.getenv('KALSHI_PASSWORD')
    
    # Initialize Kalshi client (optional for paper mode)
    kalshi_client = None
    if not paper_mode and kalshi_email and kalshi_password:
        try:
            kalshi_client = KalshiClient(email=kalshi_email, password=kalshi_password)
            print("[Config] Connected to Kalshi (LIVE mode)")
        except Exception as e:
            print(f"[Config] Warning: Could not connect to Kalshi: {e}")
            print("[Config] Falling back to paper mode")
            paper_mode = True
    else:
        print("[Config] Running in PAPER mode")

    # Configuration from environment
    sports_filter = os.getenv('SPORTS_FILTER', 'NBA,NFL,SOCCER').split(',')
    markets_limit = int(os.getenv('MARKETS_LIMIT', '50'))
    position_exit_minutes = int(os.getenv('POSITION_EXIT_MINUTES', '30'))  # Exit positions after X minutes
    
    # Create engine with SIMPLE mode configuration
    engine = AutonomousTradingEngine(
        kalshi_client=kalshi_client,
        paper_mode=paper_mode,
        
        # Market configuration
        sports_filter=sports_filter,
        entry_only_mode=False,  # Allow exits (time-based)
        pre_game_only=True,  # Pre-game markets only
        
        # Evolution settings (StrategyEvolver only, no HexMachina)
        hexmachina_enabled=False,  # Disable HexMachina
        code_evolution_enabled=False,  # Disable code evolution
        reasoning_evolution_enabled=True,  # Enable reasoning evolution
        strategy_evolution_enabled=True,  # Enable strategy evolution
        
        # Data collection
        data_collection_enabled=True,
        data_db_path='data/simple_evolution.db',
    )

    # Load markets
    print(f"\n[Engine] Loading markets (sports: {sports_filter}, limit: {markets_limit})...")
    engine.load_markets_from_kalshi(sports=sports_filter, limit=markets_limit)
    print(f"[Engine] Loaded {len(engine.markets)} markets")

    # Setup signal handler for graceful shutdown
    def signal_handler(sig, frame):
        print("\n[Engine] Shutdown signal received...")
        engine.stop()
        sys.exit(0)

    signal.signal(signal.SIGINT, signal_handler)
    signal.signal(signal.SIGTERM, signal_handler)

    # Start engine
    print("\n[Engine] Starting simple evolution trading system...")
    engine.start()

    try:
        # Keep running
        print("\n[Engine] System running. Press Ctrl+C to stop.")
        print("\n[Stats] Monitoring:")
        print("  - News: ESPN injury reports")
        print("  - Evolution: StrategyEvolver (parameters + rules)")
        print("  - Focus: Injury news → Trading decisions")
        print()

        # Print status periodically
        import time
        while engine.running:
            time.sleep(60)  # Print status every minute
            status = engine.get_status()
            print(f"\n[Stats] {datetime.now(timezone.utc).strftime('%H:%M:%S')}")
            print(f"  Markets: {status['markets_monitored']}")
            print(f"  Decisions: {status['decisions_made']}")
            print(f"  Trades: {status['trades_executed']}")
            print(f"  Win Rate: {status['memory']['win_rate']:.1%}")
            print(f"  P&L: ${status['memory']['total_pnl']/100:.2f}")

    except KeyboardInterrupt:
        print("\n[Engine] Shutting down...")
    finally:
        engine.stop()
        print("[Engine] Stopped")


if __name__ == '__main__':
    main()

