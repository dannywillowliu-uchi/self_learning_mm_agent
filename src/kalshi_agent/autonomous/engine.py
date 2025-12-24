"""
Autonomous Trading Engine - The main orchestrator.

This is the main entry point that ties all components together:
1. Two-tier filtering: fast Haiku filter + deep Sonnet reasoning
2. Engine matches news to markets with team normalization
3. OrderExecutor executes trades with cooldown protection
4. PositionManager tracks positions with Kelly sizing
5. TradeMemory learns from outcomes
6. StrategyEvolver improves over time

Note: FastNewsMonitor (Twitter/Reddit/ESPN scraping) has been removed.

Pre-game only: We only trade markets before games start.
"""
import os
import time
import threading
import concurrent.futures
from datetime import datetime, timezone, timedelta
from typing import Dict, List, Optional, Any, Tuple, Callable
from dataclasses import dataclass, field
from pathlib import Path

from .types import NewsEvent, NewsType, ImpactLevel
from .teams import TeamNormalizer, get_team_normalizer
from .strategist import LLMStrategist, TradeDecision, TradeAction, MarketState, get_strategist
from .memory import TradeMemory, get_trade_memory
from .evolver import StrategyEvolver, get_evolver
from .positions import PositionManager, get_position_manager
from .executor import OrderExecutor, get_executor
from .reasoning_evolver import ReasoningEvolver, get_reasoning_evolver
# FastNewsMonitor removed - all scrapers (Nitter, Reddit, ESPN) don't work
from .data_collector import DataCollector, DataStorage
from .fast_filter import FastFilterLLM
from .news_monitor import NewsMonitor

# Import data client for fetching real prices without auth
from ..api.client import KalshiDataClient


@dataclass
class PriceSnapshot:
    """A single price observation."""
    timestamp: datetime
    yes_bid: int
    yes_ask: int
    mid_price: float
    trigger: str = "poll"  # "poll", "news", "decision"


@dataclass
class PriceMovementLog:
    """Log of price movement around a news/decision event."""
    event_id: str
    ticker: str
    event_type: str  # "news_detected", "decision_made", "trade_executed"
    event_time: datetime

    # Price at event time
    price_at_event: float

    # Price context
    price_1min_before: Optional[float] = None
    price_5min_before: Optional[float] = None
    price_at_news: Optional[float] = None  # For decisions, what was price when news broke

    # Movement analysis
    move_since_news: Optional[float] = None  # cents moved since news
    move_pct_since_news: Optional[float] = None  # % of expected move already happened

    # Timing
    latency_ms: Optional[float] = None  # Time from news to this event

    def to_dict(self) -> Dict:
        return {
            'event_id': self.event_id,
            'ticker': self.ticker,
            'event_type': self.event_type,
            'event_time': self.event_time.isoformat(),
            'price_at_event': self.price_at_event,
            'price_1min_before': self.price_1min_before,
            'price_5min_before': self.price_5min_before,
            'price_at_news': self.price_at_news,
            'move_since_news': self.move_since_news,
            'move_pct_since_news': self.move_pct_since_news,
            'latency_ms': self.latency_ms,
        }


@dataclass
class ActiveMarket:
    """A market we're actively monitoring."""
    ticker: str
    title: str
    sport: str
    teams: List[str]
    game_time: Optional[datetime]

    # Current state
    yes_bid: int = 50
    yes_ask: int = 50
    no_bid: int = 50
    no_ask: int = 50

    # Tracking
    last_update: Optional[datetime] = None
    news_events: List[str] = None  # Event IDs affecting this market

    # Price history (rolling window for movement detection)
    price_history: List[PriceSnapshot] = None
    max_history_minutes: int = 30  # Keep 30 min of history

    def __post_init__(self):
        if self.news_events is None:
            self.news_events = []
        if self.price_history is None:
            self.price_history = []

    def record_price(self, trigger: str = "poll"):
        """Record current price to history."""
        now = datetime.now(timezone.utc)
        snapshot = PriceSnapshot(
            timestamp=now,
            yes_bid=self.yes_bid,
            yes_ask=self.yes_ask,
            mid_price=self.mid_price,
            trigger=trigger,
        )
        self.price_history.append(snapshot)

        # Trim old history
        cutoff = now - timedelta(minutes=self.max_history_minutes)
        self.price_history = [p for p in self.price_history if p.timestamp > cutoff]

    def get_price_at(self, minutes_ago: float) -> Optional[float]:
        """Get price from N minutes ago (approximate)."""
        if not self.price_history:
            return None

        target_time = datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)

        # Find closest price to target time
        closest = None
        closest_diff = float('inf')

        for snapshot in self.price_history:
            diff = abs((snapshot.timestamp - target_time).total_seconds())
            if diff < closest_diff:
                closest_diff = diff
                closest = snapshot.mid_price

        # Only return if within 2 minutes of target
        if closest_diff < 120:
            return closest
        return None

    def get_recent_movement(self, minutes: float = 5) -> Optional[Dict]:
        """Get price movement over last N minutes."""
        current = self.mid_price
        past = self.get_price_at(minutes)

        if past is None:
            return None

        move = current - past
        return {
            'current': current,
            'past': past,
            'move_cents': move,
            'move_pct': (move / past * 100) if past > 0 else 0,
            'minutes': minutes,
        }

    @property
    def spread(self) -> int:
        return self.yes_ask - self.yes_bid

    @property
    def mid_price(self) -> float:
        return (self.yes_bid + self.yes_ask) / 2

    @property
    def minutes_until_game(self) -> Optional[float]:
        if not self.game_time:
            return None
        delta = self.game_time - datetime.now(timezone.utc)
        return delta.total_seconds() / 60

    @property
    def is_pre_game(self) -> bool:
        """Check if we're before game start."""
        if not self.game_time:
            return True  # Assume pre-game if unknown
        return datetime.now(timezone.utc) < self.game_time
    
    @property
    def is_live(self) -> bool:
        """Check if game is currently live (has started)."""
        if not self.game_time:
            return False  # Assume not live if unknown
        return datetime.now(timezone.utc) >= self.game_time

    def to_market_state(self, position: int = 0) -> MarketState:
        """Convert to MarketState for strategist."""
        return MarketState(
            ticker=self.ticker,
            title=self.title,
            sport=self.sport,
            teams=self.teams,
            yes_bid=self.yes_bid,
            yes_ask=self.yes_ask,
            no_bid=self.no_bid,
            no_ask=self.no_ask,
            mid_price=self.mid_price,
            spread=self.spread,
            game_time=self.game_time,
            minutes_until_game=self.minutes_until_game,
            position=position,
            position_value_cents=abs(position) * int(self.mid_price),
            unrealized_pnl_cents=0,  # Will be calculated by position manager
        )


class AutonomousTradingEngine:
    """
    The main trading engine.

    Orchestrates all components to run autonomous, news-driven trading.
    """

    def __init__(
        self,
        kalshi_client=None,
        paper_mode: bool = True,
        min_minutes_before_game: int = 30,
        max_markets: int = 50,
        data_collection_enabled: bool = True,
        data_db_path: str = "data/backtest.db",
        # Project isolation settings
        sports_filter: List[str] = None,  # None = all sports, or ['NBA', 'NFL', 'SOCCER'] for specific
        pre_game_only: bool = True,  # Only trade before game starts
        entry_only_mode: bool = True,  # Only enter positions, never exit
        # Evolution settings
        hexmachina_enabled: bool = False,  # Always disabled in simple mode
        code_evolution_enabled: bool = None,  # None = use default, True/False = override
        strategy_evolution_enabled: bool = None,  # None = use default, True/False = override
        reasoning_evolution_enabled: bool = None,  # None = use default, True/False = override
    ):
        self.client = kalshi_client
        self.paper_mode = paper_mode
        self.min_minutes_before_game = min_minutes_before_game
        self.max_markets = max_markets
        
        # Project isolation settings
        # Support multiple sports: NBA, NFL, SOCCER (Premier League)
        self.sports_filter = sports_filter or ['NBA', 'NFL', 'SOCCER']  # Default: all three
        self.pre_game_only = pre_game_only
        self.entry_only_mode = entry_only_mode
        
        # Exit configuration
        self.position_exit_minutes = int(os.getenv('POSITION_EXIT_MINUTES', '30'))  # Exit positions after X minutes
        
        # Blacklist configuration
        # Can be set via MARKET_BLACKLIST env var (comma-separated) or blacklist.txt file
        self.blacklist_path = Path(data_db_path).parent / 'blacklist.txt' if 'data' in data_db_path else Path('data/blacklist.txt')
        self.blacklist_path.parent.mkdir(parents=True, exist_ok=True)
        self.blacklist: set = set()  # Will be loaded in _load_blacklist()
        
        # Backward compatibility: if nba_only was used, convert to sports_filter
        # (This is handled by checking if sports_filter is None above)

        # Data client for fetching real prices (no auth needed)
        self.data_client = KalshiDataClient()

        # Initialize components
        self.memory = get_trade_memory()
        self.strategist = get_strategist(memory=self.memory)
        self.evolver = get_evolver(memory=self.memory)
        self.positions = get_position_manager()
        self.executor = get_executor(
            kalshi_client=kalshi_client,
            position_manager=self.positions,
            memory=self.memory,
            paper_mode=paper_mode,
        )
        self.reasoning_evolver = get_reasoning_evolver()
        
        # Database logger
        from .db_logger import get_db_logger
        db_path = data_db_path.replace('.db', '_log.db') if data_db_path.endswith('.db') else 'data/trading_log.db'
        self.db_logger = get_db_logger(db_path=db_path)
        
        # Source speed analyzer
        from .source_analyzer import get_source_analyzer
        self.source_analyzer = get_source_analyzer()

        # Fast filter LLM (two-tier architecture)
        self.fast_filter = FastFilterLLM(
            model=os.getenv('FAST_FILTER_MODEL', 'claude-3-haiku-20240307'),
            min_confidence=float(os.getenv('FAST_FILTER_MIN_CONFIDENCE', '0.7')),
        )
        
        # Priced-in analyzer (LLM-based, learns from outcomes)
        from .priced_in_analyzer import get_priced_in_analyzer
        self.priced_in_analyzer = get_priced_in_analyzer(memory=self.memory)

        # News monitor (with Nitter RSS integration)
        # Use sports_filter for news sources, or default to NBA if not set
        news_sports = sports_filter if sports_filter else ['NBA']
        self.news_monitor = NewsMonitor(
            poll_interval=int(os.getenv('NEWS_POLL_INTERVAL', '10')),
            sports=news_sports,
            enable_nitter=True,  # Can be disabled via env var if needed
            nitter_base_url=os.getenv('NITTER_BASE_URL', 'http://localhost:8080'),
        )
        # Set callback to process news events
        self.news_monitor.on_news = self.process_news_event

        # Price movement logging
        self.price_movement_logs: List[PriceMovementLog] = []
        self._news_prices: Dict[str, Dict[str, float]] = {}  # news_id -> {ticker: price_at_news}
        
        # Load blacklist
        self.blacklist = self._load_blacklist()

        # Data collection for backtesting
        self.data_collection_enabled = data_collection_enabled
        self.data_db_path = data_db_path
        self.data_collector: Optional[DataCollector] = None
        if data_collection_enabled:
            self.data_collector = DataCollector(
                db_path=data_db_path,
                kalshi_client=kalshi_client,
            )

        # Team name normalization
        self.team_normalizer = get_team_normalizer()

        # Trade cooldown protection (market ticker -> last trade time)
        self._trade_cooldowns: Dict[str, datetime] = {}
        self.trade_cooldown_minutes = 5  # Minimum minutes between trades on same market

        # Parallel processing
        self._executor_pool = concurrent.futures.ThreadPoolExecutor(max_workers=4)

        # Code evolution disabled in simple mode
        self.code_evolution_enabled = False
        self.code_evolution_interval_hours = 6
        self._last_code_evolution: Optional[datetime] = None
        self._code_evolution_thread: Optional[threading.Thread] = None

        # Reasoning evolution settings
        self.reasoning_evolution_enabled = (
            reasoning_evolution_enabled 
            if reasoning_evolution_enabled is not None 
            else True
        )
        self.reasoning_evolution_interval_hours = 4  # Evolve reasoning rules every 4 hours
        
        # Strategy evolution settings
        if strategy_evolution_enabled is not None:
            # Strategy evolution is controlled by StrategyEvolver itself
            # We can disable it by not starting background evolution
            self.strategy_evolution_enabled = strategy_evolution_enabled
        else:
            self.strategy_evolution_enabled = True

        # Active markets we're monitoring
        self.markets: Dict[str, ActiveMarket] = {}

        # Engine state
        self.running = False
        self._stop_event = threading.Event()
        self._main_thread: Optional[threading.Thread] = None

        # Stats
        self.start_time: Optional[datetime] = None
        self.decisions_made = 0
        self.trades_executed = 0
        self.news_filtered = 0  # News rejected by fast filter
        self.news_processed = 0  # News that passed to full analysis
        
        # Strategist call throttling (reduce LLM calls)
        self._strategist_call_interval_minutes = float(os.getenv('STRATEGIST_CALL_INTERVAL_MINUTES', '5.0'))  # Call strategist every 5 minutes
        self._last_strategist_call: Optional[datetime] = None
        self._pending_news_events: List[Tuple[NewsEvent, ActiveMarket]] = []  # Queue for news events waiting for strategist
        
        # Rule perturbation (natural variation)
        self._rule_perturbation_interval_minutes = float(os.getenv('RULE_PERTURBATION_INTERVAL_MINUTES', '30.0'))  # Perturb rules every 30 minutes
        self._last_rule_perturbation: Optional[datetime] = None

    def add_market(
        self,
        ticker: str,
        title: str,
        sport: str,
        teams: List[str],
        game_time: Optional[datetime] = None,
    ):
        """Add a market to monitor. Checks blacklist before adding."""
        # Check blacklist first
        if self.is_blacklisted(ticker):
            print(f"[Engine] Skipping {ticker}: blacklisted")
            return False
        
        # Filter 1: Sports filter (NBA, NFL, SOCCER)
        # Filter 1: Sports filter (NBA, NFL, SOCCER)
        if self.sports_filter and sport not in self.sports_filter:
            print(f"[Engine] Skipping {ticker}: sport {sport} not in filter {self.sports_filter}")
            return False
        
        # Filter 2: Pre-game only (if enabled)
        if self.pre_game_only:
            if not game_time:
                print(f"[Engine] Skipping {ticker}: no game_time (pre-game only mode)")
                return False
            
            now = datetime.now(timezone.utc)
            minutes_until_game = (game_time - now).total_seconds() / 60
            
            # Only add if game is in the future and we're before game start
            if minutes_until_game < 0:
                print(f"[Engine] Skipping {ticker}: game already started ({minutes_until_game:.1f}m ago)")
                return False
            
            # Only add if we have enough time before game (min_minutes_before_game)
            if minutes_until_game < self.min_minutes_before_game:
                print(f"[Engine] Skipping {ticker}: too close to game start ({minutes_until_game:.1f}m < {self.min_minutes_before_game}m)")
                return False
        
        # Filter 3: Market limit
        if len(self.markets) >= self.max_markets:
            print(f"[Engine] At max markets ({self.max_markets})")
            return False

        self.markets[ticker] = ActiveMarket(
            ticker=ticker,
            title=title,
            sport=sport,
            teams=teams,
            game_time=game_time,
        )

        # Add to data collector for orderbook tracking
        if self.data_collector:
            self.data_collector.add_tickers([ticker])

        print(f"[Engine] Added market: {ticker} (sport={sport}, game_time={game_time})")
        return True

    def remove_market(self, ticker: str):
        """Remove a market from monitoring."""
        if ticker in self.markets:
            del self.markets[ticker]
            print(f"[Engine] Removed market: {ticker}")

    def start(self):
        """Start the trading engine."""
        if self.running:
            return

        print("[Engine] Starting autonomous trading engine...")
        print(f"[Engine] Mode: {'PAPER' if self.paper_mode else 'LIVE'}")
        print(f"[Engine] Markets: {len(self.markets)}")
        print(f"[Engine] Data collection: {'ENABLED' if self.data_collection_enabled else 'DISABLED'}")

        self.running = True
        self._stop_event.clear()
        self.start_time = datetime.now(timezone.utc)

        # Start news monitor (with fast polling)
        self.news_monitor.start()
        print(f"[Engine] NewsMonitor started (poll interval: {self.news_monitor.poll_interval}s)")

        # Start data collection for backtesting
        if self.data_collector:
            self.data_collector.start()
            print(f"[Engine] Data collector started -> {self.data_db_path}")

        # Start strategy evolution (if enabled)
        if self.strategy_evolution_enabled:
            self.evolver.start_background_evolution()

        # Sync strategist rules with evolver
        self.strategist.update_strategy_rules(self.evolver.get_current_rules())

        # Start main loop
        self._main_thread = threading.Thread(target=self._main_loop, daemon=True)
        self._main_thread.start()

        print("[Engine] Started successfully")

    def stop(self):
        """Stop the trading engine."""
        if not self.running:
            return

        print("[Engine] Stopping...")
        self.running = False
        self._stop_event.set()

        # Stop components
        self.news_monitor.stop()
        self.evolver.stop_background_evolution()
        
        # Print filter stats
        filter_stats = self.fast_filter.get_stats()
        print(f"[Engine] Fast filter stats: {filter_stats}")

        # Stop data collection
        if self.data_collector:
            self.data_collector.stop()
            print(f"[Engine] Data collector stats: {self.data_collector.get_stats()}")
        
        # Close database logger
        if hasattr(self, 'db_logger'):
            self.db_logger.close()

        if self._main_thread:
            self._main_thread.join(timeout=10)

        if self._code_evolution_thread:
            self._code_evolution_thread.join(timeout=10)

        print("[Engine] Stopped")

    def _main_loop(self):
        """Main trading loop."""
        settlement_check_counter = 0

        while not self._stop_event.is_set():
            try:
                # 1. Update market prices
                self._update_market_prices()

                # 2. Check existing positions for exits
                self._check_position_exits()

                # 3. Sync strategy rules with evolver (throttled)
                self._update_strategy_rules_throttled()
                
                # 4. Process pending news events if strategist is ready
                self._process_pending_news_events()

                # 5. Check live order fills (if live mode)
                if not self.paper_mode:
                    self.executor.check_live_fills()

                # 6. Check for settlements periodically (every ~5 minutes)
                settlement_check_counter += 1
                if settlement_check_counter >= 60:  # Every 60 iterations (5 sec * 60 = 5 min)
                    self._check_settlements()
                    settlement_check_counter = 0
                    
                    # Log performance snapshot every 5 minutes
                    try:
                        status = self.get_status()
                        self.db_logger.log_performance_snapshot(
                            total_trades=status['memory']['total_trades'],
                            wins=status['memory']['wins'],
                            losses=status['memory']['losses'],
                            win_rate=status['memory']['win_rate'],
                            total_pnl_cents=status['memory']['total_pnl'],
                            avg_pnl_cents=status['memory'].get('avg_pnl', 0),
                            positions_count=len(self.positions.get_position_map()),
                            markets_monitored=len(self.markets),
                        )
                    except Exception as e:
                        print(f"[Engine] Error logging performance snapshot: {e}")

            except Exception as e:
                print(f"[Engine] Error in main loop: {e}")

            # Wait before next iteration
            self._stop_event.wait(5)  # 5 second cycle
    
    def _update_strategy_rules_throttled(self):
        """Update strategy rules with throttling and periodic perturbation."""
        now = datetime.now(timezone.utc)
        
        # Check if it's time for rule perturbation (every 30 minutes)
        should_perturb = False
        if self._last_rule_perturbation is None:
            should_perturb = True
        else:
            minutes_since_perturbation = (now - self._last_rule_perturbation).total_seconds() / 60
            if minutes_since_perturbation >= self._rule_perturbation_interval_minutes:
                should_perturb = True
        
        if should_perturb:
            # Apply natural perturbation to rules
            self._perturb_strategy_rules()
            self._last_rule_perturbation = now
        
        # Always sync with evolver (but perturbation may have changed them)
        self.strategist.update_strategy_rules(self.evolver.get_current_rules())
    
    def _perturb_strategy_rules(self):
        """Apply natural perturbation to strategy rules to prevent stagnation.
        
        This adds small random variations to keep the strategy evolving naturally,
        even when the evolver isn't making major changes.
        """
        current_rules = self.evolver.get_current_rules()
        if not current_rules:
            return
        
        import random
        
        # Small probability of adding/removing/modifying a rule
        perturbation_chance = 0.3  # 30% chance of perturbation
        
        if random.random() < perturbation_chance:
            perturbation_type = random.choice(['add', 'modify', 'reorder'])
            
            if perturbation_type == 'add' and len(current_rules) < 15:
                # Add a slight variation of an existing rule
                base_rule = random.choice(current_rules)
                variations = [
                    base_rule.replace("Prioritize", "Strongly prioritize"),
                    base_rule.replace("Avoid", "Minimize"),
                    base_rule.replace("Enter", "Consider entering"),
                    f"Apply {base_rule.lower()} with increased caution",
                ]
                new_rule = random.choice(variations)
                if new_rule not in current_rules:
                    current_rules.append(new_rule)
                    print(f"[Engine] Rule perturbation: Added variation - {new_rule[:60]}...")
            
            elif perturbation_type == 'modify' and len(current_rules) > 3:
                # Modify an existing rule slightly
                idx = random.randint(0, len(current_rules) - 1)
                old_rule = current_rules[idx]
                modifications = {
                    "high-impact": "very high-impact",
                    "information edge": "significant information edge",
                    "30 minutes": "45 minutes",
                    "confidence": "high confidence",
                    "larger size": "moderate size",
                }
                new_rule = old_rule
                for old_phrase, new_phrase in modifications.items():
                    if old_phrase in old_rule.lower():
                        new_rule = old_rule.replace(old_phrase, new_phrase)
                        break
                
                if new_rule != old_rule:
                    current_rules[idx] = new_rule
                    print(f"[Engine] Rule perturbation: Modified - {old_rule[:50]}... → {new_rule[:50]}...")
            
            elif perturbation_type == 'reorder' and len(current_rules) > 2:
                # Reorder rules (changes priority)
                random.shuffle(current_rules)
                print(f"[Engine] Rule perturbation: Reordered {len(current_rules)} rules")
            
            # Update evolver's current version with perturbed rules
            if self.evolver.current_version:
                self.evolver.current_version.rules = current_rules.copy()
                self.evolver._save()
    
    def _process_pending_news_events(self):
        """Process queued news events when strategist throttling allows."""
        if not self._pending_news_events:
            return
        
        now = datetime.now(timezone.utc)
        if self._last_strategist_call is None:
            return
        
        minutes_since_last_call = (now - self._last_strategist_call).total_seconds() / 60
        if minutes_since_last_call < self._strategist_call_interval_minutes:
            return
        
        # Process pending events (batch them)
        print(f"[Engine] Processing {len(self._pending_news_events)} pending news events")
        
        # Process up to 5 events per batch to avoid overwhelming
        batch_size = 5
        events_to_process = self._pending_news_events[:batch_size]
        self._pending_news_events = self._pending_news_events[batch_size:]
        
        # Update timestamp once for this batch
        self._last_strategist_call = now
        
        for event, market in events_to_process:
            # Re-check if market is still valid
            if market.ticker not in self.markets:
                continue
            
            # Get updated market reference
            updated_market = self.markets.get(market.ticker)
            if not updated_market:
                continue
            
            # Process the event (bypass throttling since we already checked)
            try:
                # Temporarily bypass throttling for this call
                old_last_call = self._last_strategist_call
                self._last_strategist_call = now  # Set to now to bypass throttling check
                self._analyze_and_trade(event, updated_market)
                self._last_strategist_call = old_last_call  # Restore
            except Exception as e:
                print(f"[Engine] Error processing pending event: {e}")
                self._last_strategist_call = old_last_call  # Restore on error

    def _code_evolution_loop(self):
        """Background loop for code evolution (disabled in simple mode)."""
        while not self._stop_event.is_set():
            # Code evolution disabled in simple mode
            self._stop_event.wait(3600)  # Wait 1 hour before next check
    
    def _run_code_evolution(self):
        """Run code evolution (disabled in simple mode)."""
        print("[Engine] Code evolution disabled in simple mode")
    
    def _run_evolution_cycle(self):
        """Run a single evolution cycle."""
        # First, evolve reasoning rules based on accumulated analyses
        if self.reasoning_evolution_enabled:
            print("[Engine] Evolving reasoning rules...")
            old_rules = self.reasoning_evolver.rules.copy()
            new_rules = self.reasoning_evolver.evolve_rules()
            if new_rules:
                print(f"[Engine] Evolved {len(new_rules)} reasoning rules")
                # Log reasoning evolution to database
                try:
                    self.db_logger.log_reasoning_evolution(
                        rules_before=old_rules,
                        rules_after=new_rules,
                        flaw_counts=self.reasoning_evolver.flaw_counts.copy(),
                        calibration_data={
                            'confidence_buckets': {
                                k: {
                                    'predictions': v['predictions'],
                                    'correct': v['correct'],
                                }
                                for k, v in self.reasoning_evolver.calibration.confidence_buckets.items()
                            }
                        },
                        reasoning=f"Evolved {len(new_rules)} reasoning rules based on performance analysis",
                    )
                except Exception as e:
                    print(f"[Engine] Error logging reasoning evolution: {e}")
        
        # Evolve priced-in analyzer reasoning
        try:
            self.priced_in_analyzer.evolve_reasoning()
        except Exception as e:
            print(f"[Engine] Error evolving priced-in analyzer: {e}")

        # Gather performance data
        performance_data = {
            'total_trades': self.memory.stats['total_trades'],
            'win_rate': self.memory.stats['win_rate'],
            'total_pnl_cents': self.memory.stats['total_pnl_cents'],
            'best_trade_pnl': self.memory.stats.get('best_trade_pnl', 0),
            'worst_trade_pnl': self.memory.stats.get('worst_trade_pnl', 0),
            'avg_confidence': self.memory.stats.get('avg_confidence', 0),
            'decisions_made': self.decisions_made,
            'trades_executed': self.trades_executed,
            'positions': self.positions.get_stats(),
        }

        # Add reasoning quality data
        reasoning_meta = self.reasoning_evolver.get_meta_analysis()
        performance_data['reasoning_analysis'] = reasoning_meta

        # Get trade history for context
        trade_history = [t.to_dict() for t in self.memory.get_recent_trades(limit=50)]

        # Determine goal based on BOTH performance AND reasoning quality
        goals = []

        # Performance-based goals
        if performance_data['win_rate'] < 0.5:
            goals.append("Improve win rate - we are losing too many trades.")

        if performance_data['total_pnl_cents'] < 0:
            goals.append("Improve profitability - we are net negative.")

        # Reasoning-based goals
        top_flaw = max(self.reasoning_evolver.flaw_counts.items(), key=lambda x: x[1], default=(None, 0))
        if top_flaw[1] > 3:
            goals.append(f"Fix reasoning flaw: {top_flaw[0]} (occurred {top_flaw[1]} times)")

        # Check calibration
        calibration = self.reasoning_evolver.calibration
        for bucket, stats in calibration.confidence_buckets.items():
            if stats['predictions'] >= 5:
                expected = (float(bucket.split('-')[0]) + float(bucket.split('-')[1])) / 2
                actual = stats['correct'] / stats['predictions'] if stats['predictions'] > 0 else 0
                if abs(actual - expected) > 0.15:
                    if actual > expected:
                        goals.append(f"Fix underconfidence in {bucket} range - actual win rate {actual:.0%} vs stated {expected:.0%}")
                    else:
                        goals.append(f"Fix overconfidence in {bucket} range - actual win rate {actual:.0%} vs stated {expected:.0%}")

        if not goals:
            goals.append("Optimize further - maintain good performance while improving reasoning quality.")

        goal = " | ".join(goals)

        # Code evolution disabled in simple mode
        print("[Engine] Code evolution disabled in simple mode")

    def trigger_code_evolution(self, goal: str = None):
        """Manually trigger a code evolution session."""
        if not self.code_evolution_enabled:
            print("[Engine] Code evolution is disabled")
            return None

        if goal:
            # Custom goal
            performance_data = self.get_status()
            trade_history = [t.to_dict() for t in self.memory.get_recent_trades(limit=50)]

            print("[Engine] Code evolution disabled in simple mode")
            return None
        else:
            self._run_code_evolution()

    def _update_market_prices(self):
        """Update prices for all monitored markets using real Kalshi data."""
        for ticker, market in list(self.markets.items()):
            try:
                # Check if market is live (game started)
                if market.is_live:
                    # Keep monitoring live markets for position exits, but don't remove yet
                    # (we need to track prices for exiting positions)
                    # Only remove if we have no positions in this market
                    position = self.positions.get_position(ticker)
                    if not position:
                        print(f"[Engine] Market {ticker} game started - removing (no positions)")
                        self.remove_market(ticker)
                        continue
                    else:
                        # Keep market but mark as live (won't trade on it)
                        print(f"[Engine] Market {ticker} game started - keeping for position exit tracking")
                        continue

                # Check if too close to game
                mins = market.minutes_until_game
                if mins is not None and mins < self.min_minutes_before_game:
                    print(f"[Engine] Market {ticker} too close to game ({mins:.0f} min) - removing")
                    self.remove_market(ticker)
                    continue

                # Get real market data from Kalshi (no auth needed)
                market_data = self.data_client.get_market(ticker)

                if market_data:
                    # Extract prices from market data
                    market.yes_bid = market_data.get('yes_bid', market.yes_bid)
                    market.yes_ask = market_data.get('yes_ask', market.yes_ask)
                    market.no_bid = market_data.get('no_bid', market.no_bid)
                    market.no_ask = market_data.get('no_ask', market.no_ask)

                    # Record price history for movement detection
                    old_price = market.mid_price
                    market.record_price(trigger="poll")
                    new_price = market.mid_price
                    
                    # Calculate price movements
                    price_change_1min = None
                    price_change_5min = None
                    price_change_15min = None
                    if market.price_history:
                        price_1min = market.get_price_at(1)
                        price_5min = market.get_price_at(5)
                        price_15min = market.get_price_at(15)
                        if price_1min:
                            price_change_1min = new_price - price_1min
                        if price_5min:
                            price_change_5min = new_price - price_5min
                        if price_15min:
                            price_change_15min = new_price - price_15min
                    
                    # Get our position size
                    position = self.positions.get_position(ticker)
                    our_position_size = position.size if position else 0
                    
                    # Extract volume and order book data from market_data
                    volume_24h = market_data.get('volume_24h') or market_data.get('volume')
                    open_interest = market_data.get('open_interest') or market_data.get('oi')
                    bid_depth = market_data.get('yes_bid_size') or market_data.get('bid_size')
                    ask_depth = market_data.get('yes_ask_size') or market_data.get('ask_size')
                    
                    # Log trading activity (polling)
                    self.db_logger.log_trading_activity(
                        ticker=ticker,
                        sport=market.sport,
                        yes_bid=market.yes_bid,
                        yes_ask=market.yes_ask,
                        no_bid=market.no_bid,
                        no_ask=market.no_ask,
                        mid_price=new_price,
                        spread=market.spread,
                        activity_type='poll',
                        volume_24h=volume_24h,
                        open_interest=open_interest,
                        our_position_size=our_position_size,
                        price_change_1min=price_change_1min,
                        price_change_5min=price_change_5min,
                        price_change_15min=price_change_15min,
                        bid_depth_size=bid_depth,
                        ask_depth_size=ask_depth,
                    )
                    
                    # Check for significant price movement (potential news reaction)
                    if old_price > 0:
                        price_move = abs(new_price - old_price)
                        if price_move >= 2:  # 2+ cent move suggests news reaction
                            # Check if we have recent news events for this market
                            recent_news = [
                                event_id for event_id in market.news_events
                                if event_id in self._news_prices
                            ]
                            
                            if recent_news:
                                # Record market movement for source analysis
                                for event_id in recent_news[-1:]:  # Most recent news
                                    move_time = datetime.now(timezone.utc)
                                    self.source_analyzer.record_market_movement(
                                        news_event_id=event_id,
                                        ticker=ticker,
                                        move_time=move_time,
                                        price_after_move=new_price,
                                        move_magnitude_cents=price_move,
                                    )

                    # Update game time if available
                    close_time = market_data.get('close_time')
                    if close_time and not market.game_time:
                        try:
                            market.game_time = datetime.fromisoformat(close_time.replace('Z', '+00:00'))
                        except:
                            pass

                    market.last_update = datetime.now(timezone.utc)

            except Exception as e:
                # Don't spam logs for expected 404s on invalid tickers
                if '404' not in str(e):
                    print(f"[Engine] Error updating {ticker}: {e}")

    def process_news_event(self, news_event: NewsEvent):
        """
        Process a news event with two-tier LLM filtering.
        
        Flow:
        1. Fast filter (Haiku) - quick decision if tradable/relevant/novel
        2. If passes filter, thorough analysis (Sonnet) - deep reasoning and execution
        """
        # Get monitored teams/sport for fast filter context
        monitored_teams = []
        monitored_sport = None
        for market in self.markets.values():
            monitored_teams.extend(market.teams)
            if not monitored_sport:
                monitored_sport = market.sport
        
        # Tier 1: Fast filter
        filter_result = self.fast_filter.is_tradable(
            news_event=news_event,
            monitored_teams=list(set(monitored_teams)) if monitored_teams else None,
            monitored_sport=monitored_sport,
        )
        
        if not filter_result.is_tradable or filter_result.confidence < self.fast_filter.min_confidence:
            self.news_filtered += 1
            source_display = news_event.source
            if source_display.startswith('nitter_'):
                source_display = f"@{source_display.replace('nitter_', '')}"
            print(f"[Engine] Fast filter rejected [{source_display}]: {news_event.headline[:60]}... (confidence: {filter_result.confidence:.2f})")
            return
        
        # Fast filter passed - proceed to thorough analysis
        source_display = news_event.source
        if source_display.startswith('nitter_'):
            source_display = f"@{source_display.replace('nitter_', '')}"
        print(f"[Engine] Fast filter passed [{source_display}]: {news_event.headline[:60]}... (confidence: {filter_result.confidence:.2f})")
        self.news_processed += 1
        
        # Cost optimization: Store filter confidence for conditional thinking
        self._last_filter_confidence = filter_result.confidence
        
        # Find affected markets (with normalized team matching)
        affected_markets = self._match_news_to_markets(news_event)

        if not affected_markets:
            source_display = news_event.source
            if source_display.startswith('nitter_'):
                source_display = f"@{source_display.replace('nitter_', '')}"
            print(f"[Engine] Fast filter passed [{source_display}] but no matching markets for: {news_event.headline[:60]}...")
            print(f"         News teams: {news_event.teams}, Monitored markets: {list(self.markets.keys())}")
            return

        # Filter out live markets and blacklisted markets
        # Live markets have live traders who will price in news immediately
        pre_game_markets = []
        live_markets = []
        blacklisted_markets = []
        
        for market in affected_markets:
            # Check blacklist first
            if self.is_blacklisted(market.ticker):
                blacklisted_markets.append(market)
                print(f"[Engine] Skipping {market.ticker}: blacklisted")
                continue
            
            # Check if game is live
            if market.is_live:
                live_markets.append(market)
                print(f"[Engine] Skipping {market.ticker}: game is live (started at {market.game_time.strftime('%H:%M:%S') if market.game_time else 'unknown'})")
            else:
                pre_game_markets.append(market)
        
        if not pre_game_markets:
            reasons = []
            if blacklisted_markets:
                reasons.append(f"{len(blacklisted_markets)} blacklisted")
            if live_markets:
                reasons.append(f"{len(live_markets)} live")
            print(f"[Engine] All {len(affected_markets)} affected markets filtered out ({', '.join(reasons)}) - skipping trading")
            return
        
        affected_markets = pre_game_markets  # Only trade on pre-game, non-blacklisted markets

        # Record price at news time BEFORE checking if already priced in
        news_time = datetime.now(timezone.utc)
        self._news_prices[news_event.event_id] = {}
        for market in affected_markets:
            market.record_price(trigger="news")
            price_at_news = market.mid_price
            self._news_prices[news_event.event_id][market.ticker] = price_at_news

        # Check if news is already priced in using LLM-based analyzer
        tradeable_markets = []
        now = datetime.now(timezone.utc)
        for market in affected_markets:
            # Filter 1: Cooldown check
            last_trade = self._trade_cooldowns.get(market.ticker)
            if last_trade:
                minutes_since = (now - last_trade).total_seconds() / 60
                if minutes_since < self.trade_cooldown_minutes:
                    print(f"[Engine] {market.ticker} on cooldown ({minutes_since:.1f}m < {self.trade_cooldown_minutes}m)")
                    continue
            
            # Filter 2: LLM-based priced-in analysis
            price_at_news = self._news_prices[news_event.event_id].get(market.ticker)
            
            # Prepare price history for analyzer
            price_history = []
            for snapshot in market.price_history:
                price_history.append({
                    'timestamp': snapshot.timestamp,
                    'price': snapshot.mid_price,
                    'mid_price': snapshot.mid_price,
                })
            
            # Calculate market volatility (std dev of recent prices)
            recent_prices = [s.mid_price for s in market.price_history[-20:]]
            volatility = None
            if len(recent_prices) > 5:
                import statistics
                volatility = statistics.stdev(recent_prices) if len(recent_prices) > 1 else 0
            
            # LLM analyzes if news is already priced in
            # Cost optimization: Use Haiku for simple cases (no significant price movement)
            priced_in_analysis = self.priced_in_analyzer.analyze(
                news_event=news_event,
                market_ticker=market.ticker,
                current_price=market.mid_price,
                price_history=price_history,
                market_volatility=volatility,
                use_haiku_for_simple=True,  # Use Haiku for simple cases to save costs
            )
            
            if priced_in_analysis.is_priced_in and priced_in_analysis.confidence >= 0.7:
                # LLM determined news is already priced in
                print(f"[Engine] {market.ticker} - News already priced in (confidence: {priced_in_analysis.confidence:.2f})")
                print(f"         Reasoning: {priced_in_analysis.reasoning[:100]}...")
                
                # Still log the news detection but skip trading
                log = PriceMovementLog(
                    event_id=news_event.event_id,
                    ticker=market.ticker,
                    event_type="news_detected",
                    event_time=news_time,
                    price_at_event=market.mid_price,
                    price_1min_before=market.get_price_at(1),
                    price_5min_before=market.get_price_at(5),
                    move_since_news=None,
                )
                self.price_movement_logs.append(log)
                continue
            
            # LLM says proceed (or low confidence - proceed with caution)
            if priced_in_analysis.recommendation == "skip":
                print(f"[Engine] {market.ticker} - LLM recommends skipping: {priced_in_analysis.reasoning[:100]}...")
                continue
            
            tradeable_markets.append(market)

        if not tradeable_markets:
            print(f"[Engine] All {len(affected_markets)} affected markets filtered out (cooldown or already priced in)")
            return

        print(f"[Engine] Tier 2: Analyzing {len(tradeable_markets)} markets with thorough LLM")

        # Log news detection for tradeable markets and record source detection
        for market in tradeable_markets:
            price_at_news = self._news_prices[news_event.event_id][market.ticker]
            log = PriceMovementLog(
                event_id=news_event.event_id,
                ticker=market.ticker,
                event_type="news_detected",
                event_time=news_time,
                price_at_event=price_at_news,
                price_1min_before=market.get_price_at(1),
                price_5min_before=market.get_price_at(5),
            )
            self.price_movement_logs.append(log)
            
            # Record source detection for speed analysis
            self.source_analyzer.record_detection(
                news_event=news_event,
                price_at_detection=price_at_news,
            )
            
            # Log trading activity for news detection
            position = self.positions.get_position(market.ticker)
            our_position_size = position.size if position else 0
            price_change_1min = None
            price_change_5min = None
            price_change_15min = None
            if market.price_history:
                price_1min = market.get_price_at(1)
                price_5min = market.get_price_at(5)
                price_15min = market.get_price_at(15)
                if price_1min:
                    price_change_1min = price_at_news - price_1min
                if price_5min:
                    price_change_5min = price_at_news - price_5min
                if price_15min:
                    price_change_15min = price_at_news - price_15min
            
            # Get market data for volume
            market_data = self.data_client.get_market(market.ticker)
            volume_24h = market_data.get('volume_24h') or market_data.get('volume') if market_data else None
            open_interest = market_data.get('open_interest') or market_data.get('oi') if market_data else None
            
            self.db_logger.log_trading_activity(
                ticker=market.ticker,
                sport=market.sport,
                yes_bid=market.yes_bid,
                yes_ask=market.yes_ask,
                no_bid=market.no_bid,
                no_ask=market.no_ask,
                mid_price=price_at_news,
                spread=market.spread,
                activity_type='news',
                volume_24h=volume_24h,
                open_interest=open_interest,
                our_position_size=our_position_size,
                price_change_1min=price_change_1min,
                price_change_5min=price_change_5min,
                price_change_15min=price_change_15min,
                news_event_id=news_event.event_id,
            )

        # Analyze markets in parallel
        futures = []
        for market in tradeable_markets:
            future = self._executor_pool.submit(
                self._analyze_and_trade, news_event, market, news_time
            )
            futures.append((market.ticker, future))

        # Collect results (non-blocking - fire and forget for now)
        # Could add result tracking if needed

    def _map_news_type(self, news_type: str):
        """Map fast news type to NewsType enum."""
        mapping = {
            'injury': NewsType.INJURY,
            'trade': NewsType.TRADE,
            'lineup': NewsType.LINEUP,
            'general': NewsType.OTHER,
        }
        return mapping.get(news_type, NewsType.OTHER)

    def _map_impact(self, impact: str):
        """Map fast news impact to ImpactLevel enum."""
        mapping = {
            'critical': ImpactLevel.CRITICAL,
            'high': ImpactLevel.HIGH,
            'medium': ImpactLevel.MEDIUM,
            'low': ImpactLevel.LOW,
        }
        return mapping.get(impact, ImpactLevel.LOW)

    def _match_news_to_markets(self, event: NewsEvent) -> List[ActiveMarket]:
        """Match a news event to affected markets using normalized team names."""
        affected = []

        for market in self.markets.values():
            # Check sport match
            if event.sport and market.sport != event.sport:
                continue

            # Check team match with normalization
            if event.teams:
                match_found = False
                for news_team in event.teams:
                    for market_team in market.teams:
                        if self.team_normalizer.teams_match(news_team, market_team, event.sport):
                            match_found = True
                            break
                    if match_found:
                        break
                if not match_found:
                    continue

            affected.append(market)

        return affected

    def _analyze_and_trade(self, event: NewsEvent, market: ActiveMarket, news_time: datetime = None):
        """Analyze a news event for a market and potentially trade."""
        try:
            decision_start = datetime.now(timezone.utc)

            # Get current position
            position_map = self.positions.get_position_map()
            current_position = position_map.get(market.ticker, 0)

            # Get price movement context for LLM
            price_at_news = self._news_prices.get(event.event_id, {}).get(market.ticker)
            current_price = market.mid_price
            move_since_news = current_price - price_at_news if price_at_news else None
            move_5min = market.get_recent_movement(5)

            # Convert to market state with price movement context
            market_state = market.to_market_state(position=current_position)

            # Tier 2: Thorough LLM analysis (THROTTLED - only call every 5 minutes)
            # Check if we should call strategist now or queue it
            now = datetime.now(timezone.utc)
            should_call_now = False
            
            if self._last_strategist_call is None:
                # First call - allow it
                should_call_now = True
            else:
                minutes_since_last_call = (now - self._last_strategist_call).total_seconds() / 60
                if minutes_since_last_call >= self._strategist_call_interval_minutes:
                    should_call_now = True
            
            if should_call_now:
                # Call strategist now
                self._last_strategist_call = now
                
                # Cost optimization: Pass fast filter confidence for conditional thinking
                price_context_dict = {
                    'price_at_news': price_at_news,
                    'current_price': current_price,
                    'move_since_news': move_since_news,
                    'move_5min': move_5min,
                    'fast_filter_confidence': getattr(self, '_last_filter_confidence', 1.0),  # Pass filter confidence
                } if price_at_news else {'fast_filter_confidence': getattr(self, '_last_filter_confidence', 1.0)}
                
                decision = self.strategist.analyze_opportunity(
                    news_event=event,
                    market_state=market_state,
                    all_positions=position_map,
                    price_context=price_context_dict,
                )
            else:
                # Queue for later processing
                minutes_until_next = self._strategist_call_interval_minutes - (now - self._last_strategist_call).total_seconds() / 60
                print(f"[Engine] Strategist throttled - queuing event (next call in {minutes_until_next:.1f}min)")
                self._pending_news_events.append((event, market))
                # Return early - will process when throttling allows
                return

            decision_end = datetime.now(timezone.utc)
            self.decisions_made += 1

            # Calculate latency
            latency_ms = None
            if news_time:
                latency_ms = (decision_end - news_time).total_seconds() * 1000

            # Log decision event with price context
            log = PriceMovementLog(
                event_id=event.event_id,
                ticker=market.ticker,
                event_type="decision_made",
                event_time=decision_end,
                price_at_event=current_price,
                price_1min_before=market.get_price_at(1),
                price_5min_before=market.get_price_at(5),
                price_at_news=price_at_news,
                move_since_news=move_since_news,
                latency_ms=latency_ms,
            )
            self.price_movement_logs.append(log)

            # Log decision to database
            price_context = {
                'price_at_news': price_at_news,
                'current_price': current_price,
                'move_since_news': move_since_news,
                'move_5min': move_5min,
            }
            decision_id = self.db_logger.log_decision(
                decision=decision,
                news_event_id=event.event_id,
                ticker=market.ticker,
                price_context=price_context,
                was_executed=False,  # Will update if executed
            )
            
            # Log trading activity for decision
            position = self.positions.get_position(market.ticker)
            our_position_size = position.size if position else 0
            price_change_1min = None
            price_change_5min = None
            price_change_15min = None
            if market.price_history:
                price_1min = market.get_price_at(1)
                price_5min = market.get_price_at(5)
                price_15min = market.get_price_at(15)
                if price_1min:
                    price_change_1min = current_price - price_1min
                if price_5min:
                    price_change_5min = current_price - price_5min
                if price_15min:
                    price_change_15min = current_price - price_15min
            
            # Get market data for volume
            market_data = self.data_client.get_market(market.ticker)
            volume_24h = market_data.get('volume_24h') or market_data.get('volume') if market_data else None
            open_interest = market_data.get('open_interest') or market_data.get('oi') if market_data else None
            
            self.db_logger.log_trading_activity(
                ticker=market.ticker,
                sport=market.sport,
                yes_bid=market.yes_bid,
                yes_ask=market.yes_ask,
                no_bid=market.no_bid,
                no_ask=market.no_ask,
                mid_price=current_price,
                spread=market.spread,
                activity_type='decision',
                volume_24h=volume_24h,
                open_interest=open_interest,
                our_position_size=our_position_size,
                price_change_1min=price_change_1min,
                price_change_5min=price_change_5min,
                price_change_15min=price_change_15min,
                news_event_id=event.event_id,
                decision_id=decision_id,
            )

            # Log decision
            move_str = f" | Moved {move_since_news:+.1f}c since news" if move_since_news else ""
            latency_str = f" | Latency: {latency_ms:.0f}ms" if latency_ms else ""
            print(f"[Engine] Decision for {market.ticker}: {decision.action.value}{move_str}{latency_str}")
            print(f"[Engine] Confidence: {decision.confidence:.2f}")
            print(f"[Engine] Reasoning: {decision.reasoning[:100]}...")

            # Execute if actionable (entry-only mode: skip EXIT actions)
            if decision.action == TradeAction.EXIT:
                if self.entry_only_mode:
                    print(f"[Engine] Skipping EXIT action (entry-only mode enabled)")
                    # Update decision log
                    self.db_logger.log_decision(
                        decision=decision,
                        news_event_id=event.event_id,
                        ticker=market.ticker,
                        price_context=price_context,
                        was_executed=False,
                        execution_reason="entry_only_mode enabled",
                    )
                    return
                # Allow EXIT if entry_only_mode is False
            
            if decision.action in [TradeAction.BUY_YES, TradeAction.BUY_NO, TradeAction.EXIT]:
                min_conf = self.evolver.get_current_parameters().get('min_confidence_to_trade', 0.6)
                if decision.confidence >= min_conf:
                    # Apply Kelly criterion for position sizing
                    kelly_size = self._calculate_kelly_size(decision, market)
                    if kelly_size > 0:
                        decision.size = kelly_size

                    market_info = {
                        'ticker': market.ticker,
                        'title': market.title,
                        'sport': market.sport,
                        'teams': market.teams,
                        'game_time': market.game_time,
                        'yes_bid': market.yes_bid,
                        'yes_ask': market.yes_ask,
                        'no_bid': market.no_bid,
                        'no_ask': market.no_ask,
                        'spread': market.spread,
                    }

                    order = self.executor.execute_decision(decision, market_info)

                    if order:
                        self.trades_executed += 1
                        market.news_events.append(event.event_id)
                        # Set cooldown for this market
                        trade_time = datetime.now(timezone.utc)
                        self._trade_cooldowns[market.ticker] = trade_time

                        # Log trade execution
                        trade_log = PriceMovementLog(
                            event_id=event.event_id,
                            ticker=market.ticker,
                            event_type="trade_executed",
                            event_time=trade_time,
                            price_at_event=market.mid_price,
                            price_at_news=price_at_news,
                            move_since_news=market.mid_price - price_at_news if price_at_news else None,
                            latency_ms=(trade_time - news_time).total_seconds() * 1000 if news_time else None,
                        )
                        self.price_movement_logs.append(trade_log)
                        
                        # Update decision log with execution
                        self.db_logger.log_decision(
                            decision=decision,
                            news_event_id=event.event_id,
                            ticker=market.ticker,
                            price_context=price_context,
                            was_executed=True,
                            execution_reason="Order placed",
                            trade_id=order.trade_id if hasattr(order, 'trade_id') else None,
                        )
                        
                        # Log trade to database (will be updated when outcome is known)
                        trade_record = self.memory.trades.get(order.trade_id) if hasattr(order, 'trade_id') else None
                        if trade_record:
                            self.db_logger.log_trade(trade_record)
                        
                        # Log trading activity for trade execution
                        position = self.positions.get_position(market.ticker)
                        our_position_size = position.size if position else 0
                        trade_price_change_1min = None
                        trade_price_change_5min = None
                        trade_price_change_15min = None
                        if market.price_history:
                            price_1min = market.get_price_at(1)
                            price_5min = market.get_price_at(5)
                            price_15min = market.get_price_at(15)
                            if price_1min:
                                trade_price_change_1min = market.mid_price - price_1min
                            if price_5min:
                                trade_price_change_5min = market.mid_price - price_5min
                            if price_15min:
                                trade_price_change_15min = market.mid_price - price_15min
                        
                        # Get market data for volume
                        market_data = self.data_client.get_market(market.ticker)
                        volume_24h = market_data.get('volume_24h') or market_data.get('volume') if market_data else None
                        open_interest = market_data.get('open_interest') or market_data.get('oi') if market_data else None
                        bid_depth = market_data.get('yes_bid_size') or market_data.get('bid_size') if market_data else None
                        ask_depth = market_data.get('yes_ask_size') or market_data.get('ask_size') if market_data else None
                        
                        trade_id = order.trade_id if hasattr(order, 'trade_id') else None
                        self.db_logger.log_trading_activity(
                            ticker=market.ticker,
                            sport=market.sport,
                            yes_bid=market.yes_bid,
                            yes_ask=market.yes_ask,
                            no_bid=market.no_bid,
                            no_ask=market.no_ask,
                            mid_price=market.mid_price,
                            spread=market.spread,
                            activity_type='trade',
                            volume_24h=volume_24h,
                            open_interest=open_interest,
                            our_position_size=our_position_size,
                            price_change_1min=trade_price_change_1min,
                            price_change_5min=trade_price_change_5min,
                            price_change_15min=trade_price_change_15min,
                            bid_depth_size=bid_depth,
                            ask_depth_size=ask_depth,
                            news_event_id=event.event_id,
                            trade_id=trade_id,
                            decision_id=decision_id,
                        )

        except Exception as e:
            print(f"[Engine] Error analyzing {market.ticker}: {e}")

    def _calculate_kelly_size(self, decision: TradeDecision, market: ActiveMarket) -> int:
        """
        Calculate position size using Kelly criterion.

        Kelly fraction = (p * b - q) / b
        where:
        - p = probability of winning (our confidence)
        - q = probability of losing (1 - p)
        - b = odds (payout ratio)

        We use a fractional Kelly (default 0.25) for safety.
        """
        # Get Kelly parameters from evolver (evolvable!)
        params = self.evolver.get_current_parameters()
        kelly_fraction = params.get('kelly_fraction', 0.25)  # Quarter Kelly default
        max_position_pct = params.get('max_position_pct', 0.10)  # Max 10% of bankroll
        min_size = params.get('min_position_size', 1)
        max_size = params.get('max_position_size', 100)

        # Estimate bankroll (simplified - use available cash + position value)
        bankroll = 10000  # Default $100 in cents, should come from actual balance

        # Calculate odds based on price
        if decision.action == TradeAction.BUY_YES:
            entry_price = market.yes_ask
            payout = 100 - entry_price  # What we win if YES settles at 100
        elif decision.action == TradeAction.BUY_NO:
            entry_price = market.no_ask
            payout = 100 - entry_price
        else:
            return decision.size  # Exit - use existing size

        if entry_price <= 0 or payout <= 0:
            return min_size

        # Kelly calculation
        p = decision.confidence  # Our estimated probability
        q = 1 - p
        b = payout / entry_price  # Odds ratio

        kelly = (p * b - q) / b

        # Apply fractional Kelly
        kelly = kelly * kelly_fraction

        # Convert to position size (in contracts)
        if kelly <= 0:
            return 0  # Don't bet if Kelly is negative

        position_value = kelly * bankroll
        position_size = int(position_value / entry_price)

        # Apply limits
        max_from_bankroll = int(max_position_pct * bankroll / entry_price)
        position_size = min(position_size, max_from_bankroll, max_size)
        position_size = max(position_size, min_size)

        return position_size

    def _check_position_exits(self):
        """Check if any positions should be exited."""
        now = datetime.now(timezone.utc)
        
        for ticker, position in self.positions.get_all_positions().items():
            if ticker not in self.markets:
                continue

            market = self.markets[ticker]

            # Update position price
            position.update_price(market.yes_bid if position.side == 'yes' else market.no_bid)

            # Get trade record
            trade_record = None
            for trade in self.memory.get_pending_trades():
                if trade.ticker == ticker:
                    trade_record = trade
                    break

            if not trade_record:
                continue

            # Check time-based exit (configurable minutes after entry)
            time_held = (now - trade_record.timestamp).total_seconds() / 60
            if time_held >= self.position_exit_minutes:
                print(f"[Engine] Exiting {ticker}: held for {time_held:.1f}m (>= {self.position_exit_minutes}m)")
                
                # Create exit decision
                exit_price = market.yes_bid if position.side == 'yes' else market.no_bid
                exit_decision = TradeDecision(
                    action=TradeAction.EXIT,
                    ticker=ticker,
                    reasoning=f"Time-based exit: held for {time_held:.1f} minutes (limit: {self.position_exit_minutes}m)",
                    confidence=1.0,
                )
                
                market_info = {
                    'ticker': market.ticker,
                    'title': market.title,
                    'sport': market.sport,
                    'teams': market.teams,
                    'game_time': market.game_time,
                    'yes_bid': market.yes_bid,
                    'yes_ask': market.yes_ask,
                    'no_bid': market.no_bid,
                    'no_ask': market.no_ask,
                    'spread': market.spread,
                }

                self.executor.execute_decision(exit_decision, market_info)
                continue

            # Skip LLM exit evaluation if entry-only mode is enabled
            if self.entry_only_mode:
                continue

            # Fast news monitoring removed - scrapers don't work
            new_events = []

            # Get LLM exit decision (for non-time-based exits)
            # Note: evaluate_exit may not exist in simple mode, skip if not available
            if hasattr(self.strategist, 'evaluate_exit'):
                market_state = market.to_market_state(position=position.size)
                exit_decision = self.strategist.evaluate_exit(
                    market_state=market_state,
                    trade_record=trade_record,
                    new_events=new_events,
                    entry_only_mode=self.entry_only_mode,
                )

                if exit_decision.action == TradeAction.EXIT:
                    market_info = {
                        'ticker': market.ticker,
                        'title': market.title,
                        'sport': market.sport,
                        'teams': market.teams,
                        'game_time': market.game_time,
                        'yes_bid': market.yes_bid,
                        'yes_ask': market.yes_ask,
                        'no_bid': market.no_bid,
                        'no_ask': market.no_ask,
                        'spread': market.spread,
                    }

                    self.executor.execute_decision(exit_decision, market_info)

    def _load_blacklist(self) -> set:
        """Load blacklist from file or environment variable."""
        blacklist = set()
        
        # Check environment variable first (comma-separated)
        env_blacklist = os.getenv('MARKET_BLACKLIST', '')
        if env_blacklist:
            for item in env_blacklist.split(','):
                item = item.strip().upper()
                if item:
                    blacklist.add(item)
        
        # Load from file if it exists
        if self.blacklist_path.exists():
            try:
                with open(self.blacklist_path, 'r') as f:
                    for line in f:
                        line = line.strip().upper()
                        if line and not line.startswith('#'):
                            blacklist.add(line)
            except Exception as e:
                print(f"[Engine] Error loading blacklist: {e}")
        
        if blacklist:
            print(f"[Engine] Loaded {len(blacklist)} items in blacklist: {', '.join(sorted(blacklist)[:10])}{'...' if len(blacklist) > 10 else ''}")
        
        return blacklist
    
    def add_to_blacklist(self, ticker: str):
        """Add a ticker to the blacklist."""
        ticker = ticker.strip().upper()
        self.blacklist.add(ticker)
        self._save_blacklist()
        print(f"[Engine] Added {ticker} to blacklist")
    
    def remove_from_blacklist(self, ticker: str):
        """Remove a ticker from the blacklist."""
        ticker = ticker.strip().upper()
        if ticker in self.blacklist:
            self.blacklist.remove(ticker)
            self._save_blacklist()
            print(f"[Engine] Removed {ticker} from blacklist")
        else:
            print(f"[Engine] {ticker} not in blacklist")
    
    def _save_blacklist(self):
        """Save blacklist to file."""
        try:
            with open(self.blacklist_path, 'w') as f:
                f.write("# Market blacklist - one ticker per line\n")
                f.write("# Lines starting with # are ignored\n")
                for ticker in sorted(self.blacklist):
                    f.write(f"{ticker}\n")
        except Exception as e:
            print(f"[Engine] Error saving blacklist: {e}")
    
    def is_blacklisted(self, ticker: str) -> bool:
        """Check if a ticker is blacklisted."""
        return ticker.strip().upper() in self.blacklist
    
    def _check_settlements(self):
        """
        Check for settled markets and update trade outcomes.

        This verifies our trades against actual market settlements from Kalshi
        and updates the memory with win/loss outcomes.
        """
        if not self.client:
            return

        # Get all pending trades that need outcome verification
        pending_trades = self.memory.get_pending_trades()
        if not pending_trades:
            return

        for trade in pending_trades:
            try:
                # Get market status from Kalshi
                market = self.client.get_market(trade.ticker)

                if market.get('status') != 'settled':
                    continue  # Market not settled yet

                result = market.get('result', '')
                if not result:
                    continue

                # Determine if we won or lost
                # trade.action is 'buy_yes' or 'buy_no'
                outcome = 'yes' if result == 'yes' else 'no'
                we_bet_yes = trade.action == 'buy_yes'
                was_correct = (outcome == 'yes' and we_bet_yes) or (outcome == 'no' and not we_bet_yes)

                # Calculate P&L
                if was_correct:
                    # We win: payout is (100 - entry_price) * size
                    exit_price = 100
                    pnl_cents = (100 - trade.entry_price) * trade.size
                else:
                    # We lose: lose our entry cost
                    exit_price = 0
                    pnl_cents = -trade.entry_price * trade.size

                # Update trade outcome in memory
                from .memory import OutcomeStatus
                status = OutcomeStatus.WIN if was_correct else OutcomeStatus.LOSS

                self.memory.update_trade_outcome(
                    trade_id=trade.trade_id,
                    status=status,
                    exit_price=exit_price,
                    pnl_cents=pnl_cents,
                    was_correct=was_correct,
                )
                
                # Update priced-in analyzer with outcome for learning
                if trade.news_events:
                    for news_event_id in trade.news_events:
                        self.priced_in_analyzer.update_from_outcome(
                            news_event_id=news_event_id,
                            market_ticker=trade.ticker,
                            trade_outcome={
                                'was_correct': was_correct,
                                'pnl_cents': pnl_cents,
                                'entry_price': trade.entry_price,
                                'exit_price': exit_price,
                            },
                        )

                # Store settlement in data collector
                if self.data_collector:
                    from .data_collector import SettlementRecord
                    import time

                    # Parse settlement time
                    settled_at_ms = int(time.time() * 1000)
                    close_time = market.get('close_time', '')
                    if close_time:
                        try:
                            dt = datetime.fromisoformat(close_time.replace('Z', '+00:00'))
                            settled_at_ms = int(dt.timestamp() * 1000)
                        except:
                            pass

                    settlement = SettlementRecord(
                        ticker=trade.ticker,
                        title=market.get('title', trade.ticker),
                        settled_at_ms=settled_at_ms,
                        outcome=outcome,
                        settlement_price=100 if outcome == 'yes' else 0,
                    )
                    self.data_collector.kalshi.storage.store_settlement(settlement)

                # Update reasoning evolver with outcome
                self.reasoning_evolver.calibration.add_prediction(
                    confidence=trade.confidence,
                    correct=was_correct,
                    sport=trade.sport,
                )

                print(f"[Engine] Settlement verified: {trade.ticker} -> {outcome.upper()}")
                print(f"[Engine] Trade outcome: {'WIN' if was_correct else 'LOSS'} ${pnl_cents/100:.2f}")

            except Exception as e:
                print(f"[Engine] Error checking settlement for {trade.ticker}: {e}")

    def load_markets_from_kalshi(self, sports: List[str] = None, limit: int = 50):
        """Load active pre-game markets from Kalshi."""
        # Apply sports filter if enabled
        if self.sports_filter:
            sports = self.sports_filter
        else:
            sports = sports or ['NBA', 'NFL', 'SOCCER']

        for sport in sports:
            try:
                # Search for active sports markets using data client (no auth needed)
                series_ticker = f"KX{sport}GAME"
                markets = self.data_client.search_markets(
                    series_ticker=series_ticker,
                    status='open',
                    limit=limit // len(sports),
                )

                for m in markets:
                    ticker = m.get('ticker', '')
                    title = m.get('title', '')

                    # Parse teams from ticker
                    # Format: KXNBAGAME-DDMMMYY<TEAM1><TEAM2>-<WINNER>
                    teams = self._parse_teams_from_ticker(ticker, sport)

                    # Parse game time
                    game_time = None
                    close_time = m.get('close_time')
                    if close_time:
                        try:
                            game_time = datetime.fromisoformat(close_time.replace('Z', '+00:00'))
                        except:
                            pass

                    self.add_market(
                        ticker=ticker,
                        title=title,
                        sport=sport,
                        teams=teams,
                        game_time=game_time,
                    )

                    # Set initial prices from the search results
                    if ticker in self.markets:
                        market = self.markets[ticker]
                        market.yes_bid = m.get('yes_bid', 50)
                        market.yes_ask = m.get('yes_ask', 50)
                        market.no_bid = m.get('no_bid', 50)
                        market.no_ask = m.get('no_ask', 50)

            except Exception as e:
                print(f"[Engine] Error loading {sport} markets: {e}")

        print(f"[Engine] Loaded {len(self.markets)} markets")

    def _parse_teams_from_ticker(self, ticker: str, sport: str) -> List[str]:
        """Parse team abbreviations from ticker using TeamNormalizer."""
        teams = []
        
        # Get all team abbreviations for this sport from TeamNormalizer
        if sport == 'NBA':
            from .teams import NBA_TEAMS
            team_dict = NBA_TEAMS
        elif sport == 'NFL':
            from .teams import NFL_TEAMS
            team_dict = NFL_TEAMS
        else:
            # Fallback: try to extract using TeamNormalizer
            team_dict = {}
        
        # Collect all abbreviations
        all_abbrevs = []
        for canonical, variations in team_dict.items():
            all_abbrevs.extend(variations)
        
        # Find all team abbreviations that appear in the ticker
        ticker_upper = ticker.upper()
        found_teams = set()
        
        for abbrev in all_abbrevs:
            abbrev_upper = abbrev.upper()
            # Check if abbreviation appears in ticker
            if abbrev_upper in ticker_upper:
                # Normalize to get canonical abbreviation
                normalized = self.team_normalizer.normalize(abbrev, sport)
                if normalized:
                    abbrev_canonical = self.team_normalizer.get_abbreviation(normalized, sport) or abbrev
                else:
                    abbrev_canonical = abbrev
                
                if abbrev_canonical:
                    found_teams.add(abbrev_canonical)
        
        teams = list(found_teams)[:2]  # Max 2 teams
        return teams

    def get_status(self) -> Dict:
        """Get engine status."""
        uptime_minutes = 0
        if self.start_time:
            uptime_minutes = (datetime.now(timezone.utc) - self.start_time).total_seconds() / 60

        status = {
            'running': self.running,
            'paper_mode': self.paper_mode,
            'uptime_minutes': uptime_minutes,
            'markets_monitored': len(self.markets),
            'decisions_made': self.decisions_made,
            'trades_executed': self.trades_executed,
            'news_filtered': self.news_filtered,
            'news_processed': self.news_processed,
            'markets_on_cooldown': len(self._trade_cooldowns),
            'positions': self.positions.get_stats(),
            'memory': {
                'total_trades': self.memory.stats['total_trades'],
                'win_rate': self.memory.stats['win_rate'],
                'total_pnl': self.memory.stats['total_pnl_cents'],
            },
            'news': {'total_news': 0, 'by_source': {}, 'by_impact': {}},  # Fast news removed
            'kelly_params': {
                'fraction': self.evolver.get_current_parameters().get('kelly_fraction', 0.25),
                'max_position_pct': self.evolver.get_current_parameters().get('max_position_pct', 0.10),
            },
            'strategy_version': self.evolver.current_version.version_id if self.evolver.current_version else 'none',
        }

        # Add data collection stats
        if self.data_collector:
            status['data_collection'] = self.data_collector.get_stats()
        else:
            status['data_collection'] = {'enabled': False}

        return status

    def get_summary(self) -> str:
        """Get human-readable summary."""
        status = self.get_status()

        lines = [
            "=== AUTONOMOUS TRADING ENGINE ===",
            f"Status: {'RUNNING' if status['running'] else 'STOPPED'}",
            f"Mode: {'PAPER' if status['paper_mode'] else 'LIVE'}",
            f"Uptime: {status['uptime_minutes']:.0f} minutes",
            "",
            f"Markets monitored: {status['markets_monitored']}",
            f"Decisions made: {status['decisions_made']}",
            f"Trades executed: {status['trades_executed']}",
            "",
            "=== POSITIONS ===",
            self.positions.get_summary(),
            "",
            "=== LEARNING ===",
            self.memory.get_learning_summary(),
        ]

        return "\n".join(lines)

    def get_price_movement_summary(self) -> Dict:
        """Get summary of price movements around news/decision events."""
        if not self.price_movement_logs:
            return {
                'total_events': 0,
                'news_detected': 0,
                'decisions_made': 0,
                'trades_executed': 0,
                'avg_latency_ms': 0,
                'avg_move_at_decision': 0,
                'missed_moves': [],
            }

        news_events = [l for l in self.price_movement_logs if l.event_type == "news_detected"]
        decisions = [l for l in self.price_movement_logs if l.event_type == "decision_made"]
        trades = [l for l in self.price_movement_logs if l.event_type == "trade_executed"]

        # Calculate average latency
        latencies = [d.latency_ms for d in decisions if d.latency_ms is not None]
        avg_latency = sum(latencies) / len(latencies) if latencies else 0

        # Calculate average move by decision time
        moves = [d.move_since_news for d in decisions if d.move_since_news is not None]
        avg_move = sum(abs(m) for m in moves) / len(moves) if moves else 0

        # Find missed moves (where price moved a lot before we decided)
        missed = []
        for d in decisions:
            if d.move_since_news and abs(d.move_since_news) >= 3:
                missed.append({
                    'ticker': d.ticker,
                    'event_id': d.event_id,
                    'move': d.move_since_news,
                    'latency_ms': d.latency_ms,
                })

        return {
            'total_events': len(self.price_movement_logs),
            'news_detected': len(news_events),
            'decisions_made': len(decisions),
            'trades_executed': len(trades),
            'avg_latency_ms': avg_latency,
            'avg_move_at_decision': avg_move,
            'missed_moves': missed,
            'logs': [l.to_dict() for l in self.price_movement_logs[-20:]],  # Last 20
        }

    def export_price_logs(self, filepath: str = None) -> str:
        """Export price movement logs to JSON file."""
        import json

        filepath = filepath or f"data/price_logs_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"

        data = {
            'exported_at': datetime.now(timezone.utc).isoformat(),
            'summary': self.get_price_movement_summary(),
            'logs': [l.to_dict() for l in self.price_movement_logs],
        }

        with open(filepath, 'w') as f:
            json.dump(data, f, indent=2)

        print(f"[Engine] Exported {len(self.price_movement_logs)} price logs to {filepath}")
        return filepath


# Singleton
_engine: Optional[AutonomousTradingEngine] = None

def get_engine(**kwargs) -> AutonomousTradingEngine:
    """Get or create engine singleton."""
    global _engine
    if _engine is None:
        _engine = AutonomousTradingEngine(**kwargs)
    return _engine
