#!/bin/bash
# Script to create isolated simple evolution workspace

set -e

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SIMPLE_DIR="$PROJECT_ROOT/simple_evolution"

echo "Creating isolated simple evolution workspace..."
echo "Source: $PROJECT_ROOT"
echo "Target: $SIMPLE_DIR"
echo ""

# Create directories
mkdir -p "$SIMPLE_DIR/src/kalshi_agent/autonomous"
mkdir -p "$SIMPLE_DIR/src/kalshi_agent/api"
mkdir -p "$SIMPLE_DIR/data"
mkdir -p "$SIMPLE_DIR/tests"

# Copy core autonomous files (excluding HexMachina)
echo "Copying core files..."

# Core trading components
cp "$PROJECT_ROOT/src/kalshi_agent/autonomous/engine.py" "$SIMPLE_DIR/src/kalshi_agent/autonomous/"
cp "$PROJECT_ROOT/src/kalshi_agent/autonomous/strategist.py" "$SIMPLE_DIR/src/kalshi_agent/autonomous/"
cp "$PROJECT_ROOT/src/kalshi_agent/autonomous/evolver.py" "$SIMPLE_DIR/src/kalshi_agent/autonomous/"
cp "$PROJECT_ROOT/src/kalshi_agent/autonomous/memory.py" "$SIMPLE_DIR/src/kalshi_agent/autonomous/"
cp "$PROJECT_ROOT/src/kalshi_agent/autonomous/news_monitor.py" "$SIMPLE_DIR/src/kalshi_agent/autonomous/"
cp "$PROJECT_ROOT/src/kalshi_agent/autonomous/executor.py" "$SIMPLE_DIR/src/kalshi_agent/autonomous/"
cp "$PROJECT_ROOT/src/kalshi_agent/autonomous/positions.py" "$SIMPLE_DIR/src/kalshi_agent/autonomous/"
cp "$PROJECT_ROOT/src/kalshi_agent/autonomous/fast_filter.py" "$SIMPLE_DIR/src/kalshi_agent/autonomous/"
cp "$PROJECT_ROOT/src/kalshi_agent/autonomous/teams.py" "$SIMPLE_DIR/src/kalshi_agent/autonomous/"
cp "$PROJECT_ROOT/src/kalshi_agent/autonomous/types.py" "$SIMPLE_DIR/src/kalshi_agent/autonomous/"

# Copy API client
echo "Copying API client..."
cp -r "$PROJECT_ROOT/src/kalshi_agent/api/"* "$SIMPLE_DIR/src/kalshi_agent/api/" 2>/dev/null || true

# Copy entry point
cp "$PROJECT_ROOT/run_simple_evolution.py" "$SIMPLE_DIR/"

# Create __init__.py files
echo "Creating __init__.py files..."
touch "$SIMPLE_DIR/src/__init__.py"
touch "$SIMPLE_DIR/src/kalshi_agent/__init__.py"
touch "$SIMPLE_DIR/src/kalshi_agent/autonomous/__init__.py"
touch "$SIMPLE_DIR/src/kalshi_agent/api/__init__.py"

# Create minimal __init__.py for autonomous
cat > "$SIMPLE_DIR/src/kalshi_agent/autonomous/__init__.py" << 'EOF'
"""
Simple Trade Evolution - Autonomous Trading System

Focused on parameter evolution and injury news trading.
No HexMachina dependencies.
"""

from .engine import AutonomousTradingEngine
from .strategist import LLMStrategist
from .evolver import StrategyEvolver
from .memory import TradeMemory, TradeRecord, OutcomeStatus, get_trade_memory
from .news_monitor import NewsMonitor, NewsEvent, NewsType, ImpactLevel
from .executor import OrderExecutor
from .positions import PositionManager
from .fast_filter import FastFilterLLM
from .teams import TeamNormalizer, get_team_normalizer
from .types import MarketState, TradeAction, TradeDecision

__all__ = [
    'AutonomousTradingEngine',
    'LLMStrategist',
    'StrategyEvolver',
    'TradeMemory',
    'TradeRecord',
    'OutcomeStatus',
    'get_trade_memory',
    'NewsMonitor',
    'NewsEvent',
    'NewsType',
    'ImpactLevel',
    'OrderExecutor',
    'PositionManager',
    'FastFilterLLM',
    'TeamNormalizer',
    'get_team_normalizer',
    'MarketState',
    'TradeAction',
    'TradeDecision',
]
EOF

# Copy requirements if exists
if [ -f "$PROJECT_ROOT/requirements.txt" ]; then
    echo "Copying requirements.txt..."
    cp "$PROJECT_ROOT/requirements.txt" "$SIMPLE_DIR/"
else
    echo "Creating minimal requirements.txt..."
    cat > "$SIMPLE_DIR/requirements.txt" << 'EOF'
anthropic>=0.18.0
requests>=2.31.0
python-dotenv>=1.0.0
EOF
fi

# Copy .gitignore
cp "$SIMPLE_DIR/.gitignore" "$SIMPLE_DIR/.gitignore" 2>/dev/null || true

echo ""
echo "✅ Simple evolution workspace created!"
echo ""
echo "Next steps:"
echo "  1. cd simple_evolution"
echo "  2. pip install -r requirements.txt"
echo "  3. export ANTHROPIC_API_KEY=your_key"
echo "  4. python run_simple_evolution.py"
echo ""

