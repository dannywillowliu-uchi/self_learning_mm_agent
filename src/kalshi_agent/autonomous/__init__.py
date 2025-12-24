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
