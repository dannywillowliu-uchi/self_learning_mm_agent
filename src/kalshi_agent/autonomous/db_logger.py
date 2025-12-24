"""
Database Logger - Logs all trades, decisions, and strategy changes to SQLite.

Stores:
1. Trade records (with full context)
2. Trading decisions (even if not executed)
3. Strategy evolution changes
4. Reasoning evolution changes
5. Performance metrics over time
"""

import sqlite3
import json
from datetime import datetime, timezone
from typing import Dict, List, Optional, Any
from pathlib import Path
from dataclasses import asdict

from .memory import TradeRecord, OutcomeStatus
from .strategist import TradeDecision, TradeAction
from .evolver import StrategyVersion


class DatabaseLogger:
    """Logs all trading activity to SQLite database."""
    
    def __init__(self, db_path: str = "data/trading_log.db"):
        """Initialize database logger."""
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self._init_schema()
    
    def _init_schema(self):
        """Initialize database schema."""
        cursor = self.conn.cursor()
        
        # Trades table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS trades (
                trade_id TEXT PRIMARY KEY,
                timestamp TEXT NOT NULL,
                ticker TEXT NOT NULL,
                sport TEXT NOT NULL,
                teams TEXT NOT NULL,
                game_time TEXT,
                action TEXT NOT NULL,
                size INTEGER NOT NULL,
                entry_price INTEGER NOT NULL,
                limit_price INTEGER,
                news_events TEXT NOT NULL,
                market_price_yes INTEGER NOT NULL,
                market_price_no INTEGER NOT NULL,
                spread INTEGER NOT NULL,
                reasoning TEXT NOT NULL,
                confidence REAL NOT NULL,
                strategy_version TEXT NOT NULL,
                strategy_rules TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                exit_price INTEGER,
                exit_time TEXT,
                exit_reason TEXT,
                pnl_cents INTEGER DEFAULT 0,
                was_correct INTEGER
            )
        """)
        
        # Decisions table (all decisions, even if not executed)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS decisions (
                decision_id TEXT PRIMARY KEY,
                timestamp TEXT NOT NULL,
                news_event_id TEXT NOT NULL,
                ticker TEXT NOT NULL,
                action TEXT NOT NULL,
                confidence REAL NOT NULL,
                reasoning TEXT NOT NULL,
                size INTEGER,
                price_at_news REAL,
                current_price REAL,
                move_since_news REAL,
                move_5min_cents REAL,
                was_executed INTEGER NOT NULL DEFAULT 0,
                execution_reason TEXT,
                trade_id TEXT
            )
        """)
        
        # Strategy versions table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS strategy_versions (
                version_id TEXT PRIMARY KEY,
                created_at TEXT NOT NULL,
                parent_version TEXT,
                rules TEXT NOT NULL,
                parameters TEXT NOT NULL,
                trades_count INTEGER DEFAULT 0,
                wins INTEGER DEFAULT 0,
                losses INTEGER DEFAULT 0,
                total_pnl_cents INTEGER DEFAULT 0,
                hours_active REAL DEFAULT 0.0,
                reasoning TEXT,
                changes_from_parent TEXT
            )
        """)
        
        # Strategy evolution log
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS strategy_evolution (
                evolution_id TEXT PRIMARY KEY,
                timestamp TEXT NOT NULL,
                from_version TEXT NOT NULL,
                to_version TEXT,
                trigger TEXT NOT NULL,
                short_description TEXT,
                analysis TEXT,
                changes TEXT,
                outcome TEXT
            )
        """)
        
        # Reasoning evolution log
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS reasoning_evolution (
                evolution_id TEXT PRIMARY KEY,
                timestamp TEXT NOT NULL,
                rules_before TEXT,
                rules_after TEXT,
                flaw_counts TEXT,
                calibration_data TEXT,
                reasoning TEXT
            )
        """)
        
        # Performance snapshots (periodic metrics)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS performance_snapshots (
                snapshot_id TEXT PRIMARY KEY,
                timestamp TEXT NOT NULL,
                total_trades INTEGER NOT NULL,
                wins INTEGER NOT NULL,
                losses INTEGER NOT NULL,
                win_rate REAL NOT NULL,
                total_pnl_cents INTEGER NOT NULL,
                avg_pnl_cents REAL NOT NULL,
                positions_count INTEGER NOT NULL,
                markets_monitored INTEGER NOT NULL
            )
        """)
        
        # Trading activity log (volume, price movements, market activity)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS trading_activity (
                activity_id TEXT PRIMARY KEY,
                timestamp TEXT NOT NULL,
                ticker TEXT NOT NULL,
                sport TEXT NOT NULL,
                
                -- Price data
                yes_bid INTEGER NOT NULL,
                yes_ask INTEGER NOT NULL,
                no_bid INTEGER NOT NULL,
                no_ask INTEGER NOT NULL,
                mid_price REAL NOT NULL,
                spread INTEGER NOT NULL,
                
                -- Volume data
                volume_24h INTEGER,
                open_interest INTEGER,
                our_position_size INTEGER DEFAULT 0,
                our_position_value_cents INTEGER DEFAULT 0,
                
                -- Price movements
                price_change_1min REAL,
                price_change_5min REAL,
                price_change_15min REAL,
                
                -- Order book depth (simplified)
                bid_depth_size INTEGER,
                ask_depth_size INTEGER,
                
                -- Market activity context
                activity_type TEXT NOT NULL,  -- 'poll', 'news', 'trade', 'decision'
                news_event_id TEXT,
                trade_id TEXT,
                decision_id TEXT
            )
        """)
        
        # Create indexes
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_trades_ticker ON trades(ticker)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_trades_timestamp ON trades(timestamp)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_trades_status ON trades(status)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_decisions_ticker ON decisions(ticker)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_decisions_timestamp ON decisions(timestamp)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_decisions_news_event ON decisions(news_event_id)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_activity_ticker ON trading_activity(ticker)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_activity_timestamp ON trading_activity(timestamp)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_activity_type ON trading_activity(activity_type)")
        
        self.conn.commit()
    
    def log_trade(self, trade: TradeRecord):
        """Log a trade record."""
        cursor = self.conn.cursor()
        cursor.execute("""
            INSERT OR REPLACE INTO trades (
                trade_id, timestamp, ticker, sport, teams, game_time,
                action, size, entry_price, limit_price, news_events,
                market_price_yes, market_price_no, spread, reasoning,
                confidence, strategy_version, strategy_rules, status,
                exit_price, exit_time, exit_reason, pnl_cents, was_correct
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            trade.trade_id,
            trade.timestamp.isoformat(),
            trade.ticker,
            trade.sport,
            json.dumps(trade.teams),
            trade.game_time.isoformat() if trade.game_time else None,
            trade.action,
            trade.size,
            trade.entry_price,
            trade.limit_price,
            json.dumps(trade.news_events),
            trade.market_price_yes,
            trade.market_price_no,
            trade.spread,
            trade.reasoning,
            trade.confidence,
            trade.strategy_version,
            json.dumps(trade.strategy_rules_applied),
            trade.status.value,
            trade.exit_price,
            trade.exit_time.isoformat() if trade.exit_time else None,
            trade.exit_reason,
            trade.pnl_cents,
            trade.was_correct,
        ))
        self.conn.commit()
    
    def log_decision(
        self,
        decision: TradeDecision,
        news_event_id: str,
        ticker: str,
        price_context: Optional[Dict] = None,
        was_executed: bool = False,
        execution_reason: Optional[str] = None,
        trade_id: Optional[str] = None,
    ):
        """Log a trading decision (even if not executed)."""
        import uuid
        decision_id = str(uuid.uuid4())
        
        cursor = self.conn.cursor()
        cursor.execute("""
            INSERT INTO decisions (
                decision_id, timestamp, news_event_id, ticker, action,
                confidence, reasoning, size, price_at_news, current_price,
                move_since_news, move_5min_cents, was_executed, execution_reason, trade_id
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            decision_id,
            datetime.now(timezone.utc).isoformat(),
            news_event_id,
            ticker,
            decision.action.value,
            decision.confidence,
            decision.reasoning,
            decision.size,
            price_context.get('price_at_news') if price_context else None,
            price_context.get('current_price') if price_context else None,
            price_context.get('move_since_news') if price_context else None,
            price_context.get('move_5min', {}).get('move_cents') if price_context and price_context.get('move_5min') else None,
            1 if was_executed else 0,
            execution_reason,
            trade_id,
        ))
        self.conn.commit()
        return decision_id
    
    def log_strategy_version(self, version: StrategyVersion):
        """Log a strategy version."""
        cursor = self.conn.cursor()
        cursor.execute("""
            INSERT OR REPLACE INTO strategy_versions (
                version_id, created_at, parent_version, rules, parameters,
                trades_count, wins, losses, total_pnl_cents, hours_active,
                reasoning, changes_from_parent
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            version.version_id,
            version.created_at.isoformat(),
            version.parent_version,
            json.dumps(version.rules),
            json.dumps(version.parameters),
            version.trades_count,
            version.wins,
            version.losses,
            version.total_pnl_cents,
            version.hours_active,
            version.reasoning,
            json.dumps(version.changes_from_parent),
        ))
        self.conn.commit()
    
    def log_strategy_evolution(
        self,
        from_version: str,
        to_version: Optional[str],
        trigger: str,
        short_description: Optional[str] = None,
        analysis: Optional[str] = None,
        changes: Optional[List[str]] = None,
        outcome: Optional[str] = None,
    ):
        """Log a strategy evolution event."""
        import uuid
        evolution_id = str(uuid.uuid4())
        
        # Generate short description if not provided
        if not short_description and changes:
            # Create a concise summary from changes
            if len(changes) == 1:
                short_description = changes[0][:200]  # First change, truncated
            elif len(changes) <= 3:
                short_description = "; ".join([c[:60] for c in changes[:3]])  # First 3 changes, truncated
            else:
                short_description = f"{len(changes)} changes: " + "; ".join([c[:40] for c in changes[:2]]) + "..."
        elif not short_description and analysis:
            # Extract first sentence or first 150 chars from analysis
            first_sentence = analysis.split('.')[0] if '.' in analysis else analysis[:150]
            short_description = first_sentence[:200]
        
        cursor = self.conn.cursor()
        cursor.execute("""
            INSERT INTO strategy_evolution (
                evolution_id, timestamp, from_version, to_version,
                trigger, short_description, analysis, changes, outcome
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            evolution_id,
            datetime.now(timezone.utc).isoformat(),
            from_version,
            to_version,
            trigger,
            short_description,
            analysis,
            json.dumps(changes) if changes else None,
            outcome,
        ))
        self.conn.commit()
    
    def log_reasoning_evolution(
        self,
        rules_before: List[str],
        rules_after: List[str],
        flaw_counts: Dict[str, int],
        calibration_data: Dict,
        reasoning: str,
    ):
        """Log a reasoning evolution event."""
        import uuid
        evolution_id = str(uuid.uuid4())
        
        cursor = self.conn.cursor()
        cursor.execute("""
            INSERT INTO reasoning_evolution (
                evolution_id, timestamp, rules_before, rules_after,
                flaw_counts, calibration_data, reasoning
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (
            evolution_id,
            datetime.now(timezone.utc).isoformat(),
            json.dumps(rules_before),
            json.dumps(rules_after),
            json.dumps(flaw_counts),
            json.dumps(calibration_data),
            reasoning,
        ))
        self.conn.commit()
    
    def log_performance_snapshot(
        self,
        total_trades: int,
        wins: int,
        losses: int,
        win_rate: float,
        total_pnl_cents: int,
        avg_pnl_cents: float,
        positions_count: int,
        markets_monitored: int,
    ):
        """Log a performance snapshot."""
        import uuid
        snapshot_id = str(uuid.uuid4())
        
        cursor = self.conn.cursor()
        cursor.execute("""
            INSERT INTO performance_snapshots (
                snapshot_id, timestamp, total_trades, wins, losses,
                win_rate, total_pnl_cents, avg_pnl_cents,
                positions_count, markets_monitored
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            snapshot_id,
            datetime.now(timezone.utc).isoformat(),
            total_trades,
            wins,
            losses,
            win_rate,
            total_pnl_cents,
            avg_pnl_cents,
            positions_count,
            markets_monitored,
        ))
        self.conn.commit()
    
    def log_trading_activity(
        self,
        ticker: str,
        sport: str,
        yes_bid: int,
        yes_ask: int,
        no_bid: int,
        no_ask: int,
        mid_price: float,
        spread: int,
        activity_type: str,  # 'poll', 'news', 'trade', 'decision'
        volume_24h: Optional[int] = None,
        open_interest: Optional[int] = None,
        our_position_size: int = 0,
        price_change_1min: Optional[float] = None,
        price_change_5min: Optional[float] = None,
        price_change_15min: Optional[float] = None,
        bid_depth_size: Optional[int] = None,
        ask_depth_size: Optional[int] = None,
        news_event_id: Optional[str] = None,
        trade_id: Optional[str] = None,
        decision_id: Optional[str] = None,
    ):
        """Log trading activity with volume and price data."""
        import uuid
        activity_id = str(uuid.uuid4())
        
        our_position_value = our_position_size * int(mid_price) if our_position_size > 0 else 0
        
        cursor = self.conn.cursor()
        cursor.execute("""
            INSERT INTO trading_activity (
                activity_id, timestamp, ticker, sport,
                yes_bid, yes_ask, no_bid, no_ask, mid_price, spread,
                volume_24h, open_interest, our_position_size, our_position_value_cents,
                price_change_1min, price_change_5min, price_change_15min,
                bid_depth_size, ask_depth_size,
                activity_type, news_event_id, trade_id, decision_id
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            activity_id,
            datetime.now(timezone.utc).isoformat(),
            ticker,
            sport,
            yes_bid,
            yes_ask,
            no_bid,
            no_ask,
            mid_price,
            spread,
            volume_24h,
            open_interest,
            our_position_size,
            our_position_value,
            price_change_1min,
            price_change_5min,
            price_change_15min,
            bid_depth_size,
            ask_depth_size,
            activity_type,
            news_event_id,
            trade_id,
            decision_id,
        ))
        self.conn.commit()
        return activity_id
    
    def close(self):
        """Close database connection."""
        self.conn.close()


# Singleton
_db_logger: Optional[DatabaseLogger] = None

def get_db_logger(db_path: str = "data/trading_log.db") -> DatabaseLogger:
    """Get or create database logger singleton."""
    global _db_logger
    if _db_logger is None:
        _db_logger = DatabaseLogger(db_path)
    return _db_logger

