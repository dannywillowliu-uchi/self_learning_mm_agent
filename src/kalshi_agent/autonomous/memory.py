"""
Trade Memory - Tracks all trades and outcomes for learning.

This is the "genetic memory" that allows the LLM to learn from past attempts.
It stores:
1. Every trade decision made
2. The context at decision time (news, prices, reasoning)
3. The outcome (P&L, whether prediction was correct)
4. Patterns that emerge (what works, what doesn't)

The LLM uses this history to reason about new decisions.
"""
import os
import json
from datetime import datetime, timezone, timedelta
from typing import Dict, List, Optional, Any, Tuple
from dataclasses import dataclass, field, asdict
from pathlib import Path
from enum import Enum


class OutcomeStatus(str, Enum):
    """Status of a trade's outcome."""
    PENDING = "pending"  # Position still open
    WIN = "win"  # Correct prediction, positive P&L
    LOSS = "loss"  # Wrong prediction, negative P&L
    SCRATCH = "scratch"  # Exited at ~breakeven
    EXPIRED = "expired"  # Market closed, position expired


@dataclass
class TradeRecord:
    """A single trade decision and its context."""
    # Identity
    trade_id: str
    timestamp: datetime

    # Market info
    ticker: str
    sport: str
    teams: List[str]
    game_time: Optional[datetime]

    # Decision
    action: str  # 'buy_yes', 'buy_no', 'exit', 'hold'
    size: int
    entry_price: int  # cents
    limit_price: Optional[int]

    # Context at decision time
    news_events: List[str]  # Event IDs that triggered this
    market_price_yes: int  # Market price when decided
    market_price_no: int
    spread: int
    reasoning: str  # LLM's reasoning for this trade
    confidence: float  # 0-1

    # Strategy context
    strategy_version: str
    strategy_rules_applied: List[str]

    # Current state (updated as trade progresses)
    status: OutcomeStatus = OutcomeStatus.PENDING
    exit_price: Optional[int] = None
    exit_time: Optional[datetime] = None
    exit_reason: Optional[str] = None

    # Final outcome (filled when market settles or we exit)
    pnl_cents: int = 0
    was_correct: Optional[bool] = None  # Did our prediction come true?

    def to_dict(self) -> Dict:
        return {
            **asdict(self),
            'timestamp': self.timestamp.isoformat(),
            'game_time': self.game_time.isoformat() if self.game_time else None,
            'exit_time': self.exit_time.isoformat() if self.exit_time else None,
            'status': self.status.value,
        }

    @classmethod
    def from_dict(cls, data: Dict) -> 'TradeRecord':
        data = data.copy()
        data['timestamp'] = datetime.fromisoformat(data['timestamp'])
        if data.get('game_time'):
            data['game_time'] = datetime.fromisoformat(data['game_time'])
        if data.get('exit_time'):
            data['exit_time'] = datetime.fromisoformat(data['exit_time'])
        data['status'] = OutcomeStatus(data.get('status', 'pending'))
        return cls(**data)


@dataclass
class TradeOutcome:
    """Summary of a completed trade for learning."""
    trade_id: str
    ticker: str
    sport: str
    action: str
    entry_price: int
    exit_price: Optional[int]
    pnl_cents: int
    was_correct: bool
    news_type: str  # What type of news triggered this
    confidence: float
    reasoning: str
    time_held_minutes: float
    market_moved_cents: int  # How much did price move after entry?


@dataclass
class LearningPattern:
    """A pattern the system has learned from past trades."""
    pattern_id: str
    description: str

    # What triggers this pattern
    news_types: List[str]
    sports: List[str]
    conditions: Dict[str, Any]  # e.g., {'impact': 'critical', 'time_to_game': '<60min'}

    # What we learned
    win_rate: float
    avg_pnl_cents: float
    sample_size: int

    # Recommended action
    recommended_action: str
    recommended_confidence: float

    # When discovered/updated
    first_seen: datetime
    last_updated: datetime
    successful_trades: List[str]  # Trade IDs
    failed_trades: List[str]


class TradeMemory:
    """
    Long-term memory of all trades and outcomes.

    This is the core learning component - it tracks everything we've done
    and provides context for future decisions.
    """

    def __init__(self, storage_path: str = "trade_memory.json"):
        self.storage_path = Path(storage_path)

        # All trades
        self.trades: Dict[str, TradeRecord] = {}
        self.trades_by_ticker: Dict[str, List[str]] = {}  # ticker -> trade_ids
        self.trades_by_sport: Dict[str, List[str]] = {}  # sport -> trade_ids

        # Learned patterns
        self.patterns: Dict[str, LearningPattern] = {}

        # Summary stats
        self.stats = {
            'total_trades': 0,
            'total_pnl_cents': 0,
            'wins': 0,
            'losses': 0,
            'scratches': 0,
            'pending': 0,
            'win_rate': 0.0,
            'avg_pnl_cents': 0.0,
        }

        self._load()

    def _load(self):
        """Load memory from disk."""
        if not self.storage_path.exists():
            return

        try:
            with open(self.storage_path) as f:
                data = json.load(f)

            for trade_data in data.get('trades', []):
                trade = TradeRecord.from_dict(trade_data)
                self.trades[trade.trade_id] = trade

                if trade.ticker not in self.trades_by_ticker:
                    self.trades_by_ticker[trade.ticker] = []
                self.trades_by_ticker[trade.ticker].append(trade.trade_id)

                if trade.sport not in self.trades_by_sport:
                    self.trades_by_sport[trade.sport] = []
                self.trades_by_sport[trade.sport].append(trade.trade_id)

            # Load patterns
            for pattern_data in data.get('patterns', []):
                pattern_data['first_seen'] = datetime.fromisoformat(pattern_data['first_seen'])
                pattern_data['last_updated'] = datetime.fromisoformat(pattern_data['last_updated'])
                pattern = LearningPattern(**pattern_data)
                self.patterns[pattern.pattern_id] = pattern

            self._update_stats()
            print(f"[TradeMemory] Loaded {len(self.trades)} trades, {len(self.patterns)} patterns")

        except Exception as e:
            print(f"[TradeMemory] Error loading: {e}")

    def _save(self):
        """Save memory to disk."""
        data = {
            'trades': [t.to_dict() for t in self.trades.values()],
            'patterns': [
                {**asdict(p), 'first_seen': p.first_seen.isoformat(), 'last_updated': p.last_updated.isoformat()}
                for p in self.patterns.values()
            ],
            'stats': self.stats,
        }

        with open(self.storage_path, 'w') as f:
            json.dump(data, f, indent=2)

    def _update_stats(self):
        """Update summary statistics."""
        completed = [t for t in self.trades.values() if t.status != OutcomeStatus.PENDING]

        self.stats['total_trades'] = len(self.trades)
        self.stats['total_pnl_cents'] = sum(t.pnl_cents for t in self.trades.values())
        self.stats['wins'] = sum(1 for t in completed if t.status == OutcomeStatus.WIN)
        self.stats['losses'] = sum(1 for t in completed if t.status == OutcomeStatus.LOSS)
        self.stats['scratches'] = sum(1 for t in completed if t.status == OutcomeStatus.SCRATCH)
        self.stats['pending'] = sum(1 for t in self.trades.values() if t.status == OutcomeStatus.PENDING)

        if completed:
            self.stats['win_rate'] = self.stats['wins'] / len(completed)
            self.stats['avg_pnl_cents'] = self.stats['total_pnl_cents'] / len(completed)

    def record_trade(self, trade: TradeRecord):
        """Record a new trade."""
        self.trades[trade.trade_id] = trade

        if trade.ticker not in self.trades_by_ticker:
            self.trades_by_ticker[trade.ticker] = []
        self.trades_by_ticker[trade.ticker].append(trade.trade_id)

        if trade.sport not in self.trades_by_sport:
            self.trades_by_sport[trade.sport] = []
        self.trades_by_sport[trade.sport].append(trade.trade_id)

        self._update_stats()
        self._save()
        
        # Also log to database
        try:
            from .db_logger import get_db_logger
            db_logger = get_db_logger()
            db_logger.log_trade(trade)
        except Exception as e:
            print(f"[TradeMemory] Error logging to database: {e}")

        print(f"[TradeMemory] Recorded trade {trade.trade_id}: {trade.action} {trade.size}@{trade.entry_price}")

    def update_trade_outcome(
        self,
        trade_id: str,
        status: OutcomeStatus,
        exit_price: Optional[int] = None,
        pnl_cents: int = 0,
        was_correct: Optional[bool] = None,
        exit_reason: Optional[str] = None,
    ):
        """Update a trade's outcome."""
        if trade_id not in self.trades:
            print(f"[TradeMemory] Trade {trade_id} not found")
            return

        trade = self.trades[trade_id]
        trade.status = status
        trade.exit_price = exit_price
        trade.exit_time = datetime.now(timezone.utc)
        trade.exit_reason = exit_reason
        trade.pnl_cents = pnl_cents
        trade.was_correct = was_correct

        self._update_stats()
        self._update_patterns_from_trade(trade)
        self._save()
        
        # Also update database
        try:
            from .db_logger import get_db_logger
            db_logger = get_db_logger()
            db_logger.log_trade(trade)
        except Exception as e:
            print(f"[TradeMemory] Error updating database: {e}")

        outcome = "WIN" if was_correct else "LOSS" if was_correct is False else "UNKNOWN"
        print(f"[TradeMemory] Trade {trade_id} outcome: {outcome}, P&L: ${pnl_cents/100:.2f}")

    def _update_patterns_from_trade(self, trade: TradeRecord):
        """Update patterns based on a completed trade."""
        if trade.status == OutcomeStatus.PENDING:
            return

        # Create pattern key from trade characteristics
        pattern_key = f"{trade.sport}_{trade.action}"
        if trade.news_events:
            # Add news type to pattern
            pattern_key += "_news"

        if pattern_key not in self.patterns:
            self.patterns[pattern_key] = LearningPattern(
                pattern_id=pattern_key,
                description=f"Trades on {trade.sport} with action {trade.action}",
                news_types=[],
                sports=[trade.sport],
                conditions={},
                win_rate=0.0,
                avg_pnl_cents=0.0,
                sample_size=0,
                recommended_action=trade.action,
                recommended_confidence=0.5,
                first_seen=datetime.now(timezone.utc),
                last_updated=datetime.now(timezone.utc),
                successful_trades=[],
                failed_trades=[],
            )

        pattern = self.patterns[pattern_key]

        # Update pattern stats
        if trade.was_correct:
            pattern.successful_trades.append(trade.trade_id)
        else:
            pattern.failed_trades.append(trade.trade_id)

        pattern.sample_size = len(pattern.successful_trades) + len(pattern.failed_trades)
        pattern.win_rate = len(pattern.successful_trades) / pattern.sample_size

        # Calculate avg P&L for this pattern
        pattern_trades = [
            self.trades[tid] for tid in pattern.successful_trades + pattern.failed_trades
            if tid in self.trades
        ]
        pattern.avg_pnl_cents = sum(t.pnl_cents for t in pattern_trades) / len(pattern_trades)

        pattern.last_updated = datetime.now(timezone.utc)

        # Update recommended confidence based on win rate
        pattern.recommended_confidence = pattern.win_rate

    def get_similar_trades(
        self,
        sport: str = None,
        action: str = None,
        news_type: str = None,
        limit: int = 10,
    ) -> List[TradeRecord]:
        """Get similar past trades for context."""
        trades = list(self.trades.values())

        if sport:
            trades = [t for t in trades if t.sport == sport]

        if action:
            trades = [t for t in trades if t.action == action]

        # Sort by recency
        trades.sort(key=lambda t: t.timestamp, reverse=True)

        return trades[:limit]

    def get_trades_for_ticker(self, ticker: str) -> List[TradeRecord]:
        """Get all trades on a specific ticker."""
        trade_ids = self.trades_by_ticker.get(ticker, [])
        return [self.trades[tid] for tid in trade_ids if tid in self.trades]

    def get_pending_trades(self) -> List[TradeRecord]:
        """Get all pending (open) trades."""
        return [t for t in self.trades.values() if t.status == OutcomeStatus.PENDING]

    def get_recent_trades(self, limit: int = 50) -> List[TradeRecord]:
        """Get the most recent trades, sorted by timestamp."""
        trades = list(self.trades.values())
        trades.sort(key=lambda t: t.timestamp, reverse=True)
        return trades[:limit]

    def get_recent_outcomes(self, hours: int = 24) -> List[TradeOutcome]:
        """Get recent trade outcomes for learning context."""
        cutoff = datetime.now(timezone.utc) - timedelta(hours=hours)

        outcomes = []
        for trade in self.trades.values():
            if trade.status == OutcomeStatus.PENDING:
                continue
            if trade.exit_time and trade.exit_time < cutoff:
                continue

            time_held = 0
            if trade.exit_time:
                time_held = (trade.exit_time - trade.timestamp).total_seconds() / 60

            outcomes.append(TradeOutcome(
                trade_id=trade.trade_id,
                ticker=trade.ticker,
                sport=trade.sport,
                action=trade.action,
                entry_price=trade.entry_price,
                exit_price=trade.exit_price,
                pnl_cents=trade.pnl_cents,
                was_correct=trade.was_correct or False,
                news_type=trade.news_events[0] if trade.news_events else 'unknown',
                confidence=trade.confidence,
                reasoning=trade.reasoning[:200],
                time_held_minutes=time_held,
                market_moved_cents=abs(trade.exit_price - trade.entry_price) if trade.exit_price else 0,
            ))

        return outcomes

    def get_patterns_for_context(
        self,
        sport: str = None,
        min_sample_size: int = 5,
    ) -> List[LearningPattern]:
        """Get relevant patterns for decision context."""
        patterns = list(self.patterns.values())

        if sport:
            patterns = [p for p in patterns if sport in p.sports]

        patterns = [p for p in patterns if p.sample_size >= min_sample_size]

        # Sort by win rate
        patterns.sort(key=lambda p: p.win_rate, reverse=True)

        return patterns

    def get_learning_summary(self) -> str:
        """Get a summary of what we've learned for LLM context."""
        lines = ["=== TRADING HISTORY SUMMARY ==="]

        # Overall stats
        lines.append(f"\nTotal trades: {self.stats['total_trades']}")
        lines.append(f"Win rate: {self.stats['win_rate']*100:.1f}%")
        lines.append(f"Total P&L: ${self.stats['total_pnl_cents']/100:.2f}")
        lines.append(f"Avg P&L per trade: ${self.stats['avg_pnl_cents']/100:.2f}")

        # Best patterns
        best_patterns = [p for p in self.patterns.values() if p.sample_size >= 5]
        best_patterns.sort(key=lambda p: p.avg_pnl_cents, reverse=True)

        if best_patterns:
            lines.append("\n=== TOP PERFORMING PATTERNS ===")
            for p in best_patterns[:5]:
                lines.append(
                    f"- {p.description}: {p.win_rate*100:.0f}% win rate, "
                    f"${p.avg_pnl_cents/100:.2f} avg P&L ({p.sample_size} trades)"
                )

        # Worst patterns (to avoid)
        worst_patterns = [p for p in self.patterns.values() if p.sample_size >= 5]
        worst_patterns.sort(key=lambda p: p.avg_pnl_cents)

        if worst_patterns and worst_patterns[0].avg_pnl_cents < 0:
            lines.append("\n=== PATTERNS TO AVOID ===")
            for p in worst_patterns[:3]:
                if p.avg_pnl_cents < 0:
                    lines.append(
                        f"- {p.description}: {p.win_rate*100:.0f}% win rate, "
                        f"${p.avg_pnl_cents/100:.2f} avg P&L ({p.sample_size} trades)"
                    )

        # Recent performance
        recent = self.get_recent_outcomes(hours=24)
        if recent:
            recent_pnl = sum(o.pnl_cents for o in recent)
            recent_wins = sum(1 for o in recent if o.was_correct)
            lines.append(f"\n=== LAST 24 HOURS ===")
            lines.append(f"Trades: {len(recent)} | Wins: {recent_wins} | P&L: ${recent_pnl/100:.2f}")

        return "\n".join(lines)

    def format_trades_for_prompt(self, trades: List[TradeRecord], max_trades: int = 5) -> str:
        """Format recent trades for LLM prompt context."""
        lines = []

        for trade in trades[:max_trades]:
            status = trade.status.value.upper()
            pnl = f"${trade.pnl_cents/100:.2f}" if trade.status != OutcomeStatus.PENDING else "pending"

            lines.append(
                f"- {trade.timestamp.strftime('%m/%d %H:%M')} | {trade.ticker} | "
                f"{trade.action} {trade.size}@{trade.entry_price}¢ | {status} | {pnl}"
            )
            if trade.reasoning:
                lines.append(f"  Reasoning: {trade.reasoning[:100]}...")

        return "\n".join(lines)


# Singleton
_memory: Optional[TradeMemory] = None

def get_trade_memory(storage_path: str = None) -> TradeMemory:
    """Get or create trade memory singleton."""
    global _memory
    if _memory is None:
        _memory = TradeMemory(storage_path or "trade_memory.json")
    return _memory
