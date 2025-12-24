#!/bin/bash
# Complete setup script for simple evolution workspace

set -e

echo "Setting up Simple Evolution Workspace..."
echo ""

# Run workspace creation
./create_workspace.sh

# Clean up imports
echo ""
echo "Cleaning up imports..."
python cleanup_imports.py

# Create simplified __init__.py
echo ""
echo "Creating simplified __init__.py..."
cat > src/kalshi_agent/autonomous/__init__.py << 'EOF'
"""
Simple Trade Evolution - Autonomous Trading System

Focused on parameter evolution and injury news trading.
No HexMachina dependencies.
"""

from .engine import AutonomousTradingEngine
from .strategist import LLMStrategist, TradeDecision, TradeAction, MarketState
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
    'TradeDecision',
    'TradeAction',
    'MarketState',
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
]
EOF

echo ""
echo "✅ Setup complete!"
echo ""
echo "Workspace structure:"
tree -L 3 -I '__pycache__|*.pyc' || find . -type f -name "*.py" | head -20
echo ""
echo "Next steps:"
echo "  1. cd simple_evolution"
echo "  2. pip install -r requirements.txt"
echo "  3. export ANTHROPIC_API_KEY=your_key"
echo "  4. python run_simple_evolution.py"
echo ""

