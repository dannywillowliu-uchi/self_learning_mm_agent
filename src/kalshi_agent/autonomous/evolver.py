"""
Strategy Evolver - Genetic/Evolutionary Learning System.

This component evolves the trading strategy over time by:
1. Analyzing trade outcomes (what worked, what didn't)
2. Identifying patterns and insights
3. Generating improved strategy rules
4. Testing new strategies before deployment

The key insight: Instead of evolving code, we evolve the PROMPTS and RULES
that guide the LLM's decision-making. This is more robust and interpretable.
"""
import os
import json
import hashlib
from datetime import datetime, timezone, timedelta
from typing import Dict, List, Optional, Any, Tuple
from dataclasses import dataclass, field, asdict
from pathlib import Path
import threading

from .memory import TradeMemory, TradeRecord, OutcomeStatus, get_trade_memory


@dataclass
class StrategyVersion:
    """A version of the trading strategy."""
    version_id: str
    created_at: datetime
    parent_version: Optional[str]  # What version this evolved from

    # The strategy itself
    rules: List[str]  # High-level rules for the LLM
    parameters: Dict[str, Any]  # Numeric parameters

    # Performance during this version
    trades_count: int = 0
    wins: int = 0
    losses: int = 0
    total_pnl_cents: int = 0
    hours_active: float = 0.0

    # Evolution metadata
    reasoning: str = ""  # Why this version was created
    changes_from_parent: List[str] = field(default_factory=list)

    @property
    def win_rate(self) -> float:
        if self.trades_count == 0:
            return 0.0
        return self.wins / self.trades_count

    @property
    def avg_pnl(self) -> float:
        if self.trades_count == 0:
            return 0.0
        return self.total_pnl_cents / self.trades_count

    def to_dict(self) -> Dict:
        return {
            **asdict(self),
            'created_at': self.created_at.isoformat(),
        }

    @classmethod
    def from_dict(cls, data: Dict) -> 'StrategyVersion':
        data = data.copy()
        data['created_at'] = datetime.fromisoformat(data['created_at'])
        return cls(**data)


@dataclass
class EvolutionRecord:
    """Record of a strategy evolution attempt."""
    timestamp: datetime
    from_version: str
    to_version: str
    trigger: str  # What triggered evolution
    analysis: str  # LLM analysis
    changes: List[str]
    outcome: Optional[str] = None  # 'success', 'failure', 'pending'


class StrategyEvolver:
    """
    Evolves the trading strategy over time.

    Uses a genetic/evolutionary approach:
    1. Track performance of current strategy
    2. Periodically analyze and evolve
    3. Keep history of what worked
    4. Rollback if new version performs poorly
    """

    # Default starting strategy
    DEFAULT_RULES = [
        "Prioritize high-impact news (injuries to star players, major lineup changes)",
        "Enter positions when we have information edge (news not yet priced in)",
        "Target markets where news hasn't moved the price yet",
        "Avoid trading within 30 minutes of game start (prices usually efficient)",
        "Size positions based on confidence (higher confidence = larger size)",
        "Exit positions if new contrary information emerges",
        "Cut losses early if thesis is invalidated",
        "Take profits when price moves 10+ cents in our favor",
        "Never risk more than $50 on a single trade",
        "Learn from past trades - avoid patterns that have lost money",
    ]

    DEFAULT_PARAMETERS = {
        'min_confidence_to_trade': 0.6,
        'max_position_per_market_cents': 5000,
        'max_total_exposure_cents': 50000,
        'min_minutes_before_game': 30,
        'take_profit_cents': 10,
        'stop_loss_cents': 15,
        'max_hold_minutes': 240,
    }

    def __init__(
        self,
        memory: TradeMemory = None,
        storage_path: str = "strategy_versions.json",
        evolution_interval_hours: float = None,  # Default from env var
        min_trades_to_evolve: int = 10,
    ):
        self.memory = memory or get_trade_memory()
        self.storage_path = Path(storage_path)
        # Cost optimization: Allow evolution interval to be configured (longer = fewer calls)
        # Default: 30 minutes (0.5 hours) for more frequent but lighter evolution
        self.evolution_interval_hours = evolution_interval_hours or float(os.getenv('EVOLVER_INTERVAL_HOURS', '0.5'))  # Default: 30min instead of 12h
        self.min_trades_to_evolve = min_trades_to_evolve

        # Version history
        self.versions: List[StrategyVersion] = []
        self.current_version: Optional[StrategyVersion] = None
        self.evolution_history: List[EvolutionRecord] = []

        # Background evolution
        self.last_evolution: Optional[datetime] = None
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None

        self._load()

    def _load(self):
        """Load strategy versions from disk."""
        if not self.storage_path.exists():
            self._create_initial_version()
            return

        try:
            with open(self.storage_path) as f:
                data = json.load(f)

            for v_data in data.get('versions', []):
                self.versions.append(StrategyVersion.from_dict(v_data))

            current_id = data.get('current_version_id')
            if current_id:
                for v in self.versions:
                    if v.version_id == current_id:
                        self.current_version = v
                        break

            if not self.current_version and self.versions:
                self.current_version = self.versions[-1]

            print(f"[StrategyEvolver] Loaded {len(self.versions)} versions, current: {self.current_version.version_id if self.current_version else 'none'}")

        except Exception as e:
            print(f"[StrategyEvolver] Error loading: {e}")
            self._create_initial_version()

    def _save(self):
        """Save strategy versions to disk."""
        data = {
            'current_version_id': self.current_version.version_id if self.current_version else None,
            'versions': [v.to_dict() for v in self.versions[-50:]],  # Keep last 50
            'evolution_history': [
                {**asdict(e), 'timestamp': e.timestamp.isoformat()}
                for e in self.evolution_history[-100:]
            ],
        }

        with open(self.storage_path, 'w') as f:
            json.dump(data, f, indent=2)

    def _create_initial_version(self):
        """Create the initial strategy version."""
        version = StrategyVersion(
            version_id=f"v0_{datetime.now().strftime('%Y%m%d%H%M%S')}",
            created_at=datetime.now(timezone.utc),
            parent_version=None,
            rules=self.DEFAULT_RULES.copy(),
            parameters=self.DEFAULT_PARAMETERS.copy(),
            reasoning="Initial default strategy",
        )

        self.versions.append(version)
        self.current_version = version
        self._save()

        print("[StrategyEvolver] Created initial strategy version")

    def get_current_rules(self) -> List[str]:
        """Get current strategy rules."""
        if self.current_version:
            return self.current_version.rules
        return self.DEFAULT_RULES.copy()

    def get_current_parameters(self) -> Dict[str, Any]:
        """Get current strategy parameters."""
        if self.current_version:
            return self.current_version.parameters
        return self.DEFAULT_PARAMETERS.copy()

    def record_trade_outcome(
        self,
        trade: TradeRecord,
        was_win: bool,
        pnl_cents: int,
    ):
        """Record a trade outcome for the current version."""
        if not self.current_version:
            return

        self.current_version.trades_count += 1
        if was_win:
            self.current_version.wins += 1
        else:
            self.current_version.losses += 1
        self.current_version.total_pnl_cents += pnl_cents

        self._save()

    def start_background_evolution(self):
        """Start background evolution thread."""
        if self._thread and self._thread.is_alive():
            return

        self._stop_event.clear()
        self._thread = threading.Thread(target=self._evolution_loop, daemon=True)
        self._thread.start()
        interval_display = f"{self.evolution_interval_hours * 60:.0f}min" if self.evolution_interval_hours < 1 else f"{self.evolution_interval_hours}h"
        print(f"[StrategyEvolver] Background evolution started (every {interval_display})")

    def stop_background_evolution(self):
        """Stop background evolution."""
        self._stop_event.set()
        if self._thread:
            self._thread.join(timeout=5)

    def _evolution_loop(self):
        """Background evolution loop."""
        while not self._stop_event.is_set():
            try:
                # Check if it's time to evolve
                should_evolve = False

                if self.last_evolution is None:
                    # First evolution after 1 hour of trading
                    should_evolve = self.current_version and self.current_version.trades_count >= self.min_trades_to_evolve
                else:
                    hours_since = (datetime.now(timezone.utc) - self.last_evolution).total_seconds() / 3600
                    should_evolve = hours_since >= self.evolution_interval_hours

                if should_evolve and self._should_evolve():
                    self.evolve()

            except Exception as e:
                print(f"[StrategyEvolver] Evolution error: {e}")

            # Wait before next check
            self._stop_event.wait(300)  # Check every 5 minutes

    def _should_evolve(self) -> bool:
        """Check if we have enough data to evolve."""
        if not self.current_version:
            return False

        # Need minimum trades
        if self.current_version.trades_count < self.min_trades_to_evolve:
            return False

        return True

    def evolve(self, force: bool = False) -> Optional[StrategyVersion]:
        """
        Evolve the strategy based on recent performance.

        Uses LLM to analyze what worked and generate improved rules.
        """
        if not self.current_version and not force:
            return None

        print("[StrategyEvolver] Starting evolution...")

        # Gather performance data
        recent_trades = self.memory.get_recent_outcomes(hours=24)
        patterns = self.memory.get_patterns_for_context()
        learning_summary = self.memory.get_learning_summary()

        # Current version stats
        current_stats = {
            'win_rate': self.current_version.win_rate if self.current_version else 0,
            'avg_pnl': self.current_version.avg_pnl if self.current_version else 0,
            'trades': self.current_version.trades_count if self.current_version else 0,
        }

        # Build evolution prompt
        prompt = self._build_evolution_prompt(
            current_rules=self.get_current_rules(),
            current_parameters=self.get_current_parameters(),
            current_stats=current_stats,
            recent_trades=recent_trades,
            patterns=patterns,
            learning_summary=learning_summary,
        )

        # Call LLM
        response = self._call_evolution_llm(prompt)

        if not response:
            print("[StrategyEvolver] Evolution failed - no LLM response")
            return None

        # Parse and create new version
        parse_result = self._parse_evolution_response(response)
        if not parse_result or parse_result[0] is None:
            print("[StrategyEvolver] Evolution failed - couldn't parse response")
            return None
        
        new_version, short_description = parse_result

        # Add to history
        self.versions.append(new_version)
        old_version = self.current_version
        old_version_id = old_version.version_id if old_version else "none"
        
        # Store old rules/params for comparison
        old_rules = old_version.rules.copy() if old_version else []
        old_params = old_version.parameters.copy() if old_version else {}
        
        self.current_version = new_version
        self.last_evolution = datetime.now(timezone.utc)

        # Record evolution
        self.evolution_history.append(EvolutionRecord(
            timestamp=datetime.now(timezone.utc),
            from_version=old_version_id,
            to_version=new_version.version_id,
            trigger="scheduled" if not force else "forced",
            analysis=new_version.reasoning,
            changes=new_version.changes_from_parent,
        ))

        self._save()
        
        # Use short_description from parsing, or generate fallback
        if not short_description:
            # Fallback: generate from changes
            if new_version.changes_from_parent:
                if len(new_version.changes_from_parent) == 1:
                    short_description = new_version.changes_from_parent[0][:200]
                elif len(new_version.changes_from_parent) <= 3:
                    short_description = "; ".join([c[:60] for c in new_version.changes_from_parent[:3]])
                else:
                    short_description = f"{len(new_version.changes_from_parent)} changes: " + "; ".join([c[:40] for c in new_version.changes_from_parent[:2]]) + "..."
            elif new_version.reasoning:
                # Extract first sentence or first 150 chars
                first_sentence = new_version.reasoning.split('.')[0] if '.' in new_version.reasoning else new_version.reasoning[:150]
                short_description = first_sentence[:200]
        
        # Log to database
        try:
            from .db_logger import get_db_logger
            db_logger = get_db_logger()
            db_logger.log_strategy_version(new_version)
            db_logger.log_strategy_evolution(
                from_version=old_version_id,
                to_version=new_version.version_id,
                trigger="scheduled" if not force else "forced",
                short_description=short_description,
                analysis=new_version.reasoning[:1000] if new_version.reasoning else None,
                changes=new_version.changes_from_parent,
                outcome="pending",
            )
        except Exception as e:
            print(f"[StrategyEvolver] Error logging to database: {e}")

        print(f"[StrategyEvolver] Evolved to {new_version.version_id}")
        print(f"[StrategyEvolver] === STRATEGY EVOLUTION SUMMARY ===")
        print(f"[StrategyEvolver] From: {old_version_id} → To: {new_version.version_id}")
        if short_description:
            print(f"[StrategyEvolver] Short description: {short_description}")
        
        # Show rule changes
        if old_rules != new_version.rules:
            print(f"[StrategyEvolver] === RULE CHANGES ===")
            old_set = set(old_rules)
            new_set = set(new_version.rules)
            added = new_set - old_set
            removed = old_set - new_set
            
            if removed:
                print(f"[StrategyEvolver] REMOVED RULES:")
                for rule in removed:
                    print(f"[StrategyEvolver]   - {rule}")
            
            if added:
                print(f"[StrategyEvolver] ADDED RULES:")
                for rule in added:
                    print(f"[StrategyEvolver]   + {rule}")
            
            print(f"[StrategyEvolver] === ALL CURRENT RULES ({len(new_version.rules)}) ===")
            for i, rule in enumerate(new_version.rules, 1):
                marker = "  " if rule in old_set else "+ "
                print(f"[StrategyEvolver]   {marker}{i}. {rule}")
        else:
            print(f"[StrategyEvolver] Rules unchanged ({len(new_version.rules)} rules)")
        
        # Show parameter changes
        param_changes = False
        for key, value in new_version.parameters.items():
            old_value = old_params.get(key)
            if old_value != value:
                if not param_changes:
                    print(f"[StrategyEvolver] === PARAMETER CHANGES ===")
                    param_changes = True
                print(f"[StrategyEvolver]   {key}: {old_value} → {value}")
        
        if not param_changes:
            print(f"[StrategyEvolver] Parameters unchanged")
        
        if new_version.changes_from_parent:
            print(f"[StrategyEvolver] === LLM REPORTED CHANGES ===")
            for change in new_version.changes_from_parent:
                print(f"[StrategyEvolver]   • {change}")

        return new_version

    def _build_evolution_prompt(
        self,
        current_rules: List[str],
        current_parameters: Dict[str, Any],
        current_stats: Dict,
        recent_trades: List,
        patterns: List,
        learning_summary: str,
    ) -> str:
        """Build the evolution prompt."""

        # Format recent trades
        trades_str = ""
        if recent_trades:
            for t in recent_trades[:10]:
                outcome = "WIN" if t.was_correct else "LOSS"
                trades_str += f"  - {t.ticker}: {t.action} @ {t.entry_price}¢ -> {outcome} (${t.pnl_cents/100:.2f})\n"
                trades_str += f"    Reasoning: {t.reasoning[:100]}...\n"
        else:
            trades_str = "  No recent trades\n"

        # Format patterns
        patterns_str = ""
        if patterns:
            for p in patterns[:5]:
                patterns_str += f"  - {p.description}: {p.win_rate*100:.0f}% win rate, ${p.avg_pnl_cents/100:.2f} avg P&L\n"
        else:
            patterns_str = "  No patterns identified yet\n"

        prompt = f"""You are evolving a trading strategy for Kalshi prediction markets.
Your goal is to analyze what's working and what's not, then generate improved strategy rules.

=== CURRENT STRATEGY ===
Rules:
{chr(10).join(f'  {i+1}. {rule}' for i, rule in enumerate(current_rules))}

Parameters:
{json.dumps(current_parameters, indent=2)}

=== CURRENT PERFORMANCE ===
Win Rate: {current_stats['win_rate']*100:.1f}%
Avg P&L: ${current_stats['avg_pnl']/100:.2f}
Total Trades: {current_stats['trades']}

=== RECENT TRADES ===
{trades_str}

=== PATTERNS IDENTIFIED ===
{patterns_str}

=== LEARNING SUMMARY ===
{learning_summary}

=== YOUR TASK ===
Analyze the performance and generate an IMPROVED strategy.

Consider:
1. What types of trades are winning? Losing?
2. Are there patterns we should exploit more?
3. Are there patterns we should avoid?
4. Should we adjust position sizing or risk limits?
5. Are the current rules being followed? Should they be clarified?

Generate updated rules and parameters. Be specific and actionable.

Respond with JSON:
{{
    "analysis": "Your analysis of what's working and what's not",
    "rules": [
        "Rule 1",
        "Rule 2",
        ...
    ],
    "parameters": {{
        "min_confidence_to_trade": <0.0-1.0>,
        "max_position_per_market_cents": <int>,
        "max_total_exposure_cents": <int>,
        "min_minutes_before_game": <int>,
        "take_profit_cents": <int>,
        "stop_loss_cents": <int>,
        "max_hold_minutes": <int>
    }},
    "changes": [
        "Change 1 from previous version",
        "Change 2 from previous version"
    ],
    "short_description": "Brief 1-2 sentence summary of key changes (max 200 chars)",
    "expected_improvement": "What improvement you expect from these changes"
}}
"""
        return prompt

    def _call_evolution_llm(self, prompt: str) -> Optional[str]:
        """Call LLM for evolution."""
        import requests

        api_key = os.environ.get('ANTHROPIC_API_KEY')
        if not api_key:
            return None

        try:
            # Cost optimization: Reduce thinking budget and max_tokens (configurable via env var)
            thinking_budget = int(os.getenv('EVOLVER_THINKING_BUDGET', '5000'))  # Reduced default: 5k instead of 10k
            max_tokens = int(os.getenv('EVOLVER_MAX_TOKENS', '8000'))  # Reduced default: 8k instead of 16k
            
            response = requests.post(
                'https://api.anthropic.com/v1/messages',
                headers={
                    'x-api-key': api_key,
                    'anthropic-version': '2023-06-01',
                    'content-type': 'application/json',
                },
                json={
                    'model': os.getenv('EVOLVER_MODEL', 'claude-sonnet-4-20250514'),
                    'max_tokens': max_tokens,
                    'thinking': {
                        'type': 'enabled',
                        'budget_tokens': thinking_budget,
                    },
                    'messages': [{'role': 'user', 'content': prompt}],
                },
                timeout=120,
            )
            response.raise_for_status()

            content = response.json().get('content', [])
            for block in content:
                if block.get('type') == 'text':
                    return block.get('text', '')

            return None

        except Exception as e:
            print(f"[StrategyEvolver] LLM error: {e}")
            return None

    def _parse_evolution_response(self, response: str) -> Tuple[Optional[StrategyVersion], Optional[str]]:
        """Parse evolution response into new version. Returns (version, short_description)."""
        try:
            # Extract JSON
            if '```json' in response:
                response = response.split('```json')[1].split('```')[0]
            elif '```' in response:
                response = response.split('```')[1].split('```')[0]

            data = json.loads(response.strip())

            version_id = f"v{len(self.versions)}_{datetime.now().strftime('%Y%m%d%H%M%S')}"

            # Extract short_description from LLM response
            short_description = data.get('short_description', None)
            if short_description:
                short_description = short_description[:200]  # Enforce max length

            version = StrategyVersion(
                version_id=version_id,
                created_at=datetime.now(timezone.utc),
                parent_version=self.current_version.version_id if self.current_version else None,
                rules=data.get('rules', self.DEFAULT_RULES),
                parameters=data.get('parameters', self.DEFAULT_PARAMETERS),
                reasoning=data.get('analysis', ''),
                changes_from_parent=data.get('changes', []),
            )

            return version, short_description

        except Exception as e:
            print(f"[StrategyEvolver] Parse error: {e}")
            print(f"[StrategyEvolver] Response: {response[:500]}")
            return None, None

    def rollback(self) -> bool:
        """Rollback to previous version."""
        if len(self.versions) < 2:
            print("[StrategyEvolver] No previous version to rollback to")
            return False

        # Find previous version
        current_idx = self.versions.index(self.current_version)
        if current_idx == 0:
            return False

        previous = self.versions[current_idx - 1]
        self.current_version = previous

        self._save()
        print(f"[StrategyEvolver] Rolled back to {previous.version_id}")
        return True

    def get_version_history(self) -> List[Dict]:
        """Get version history summary."""
        return [
            {
                'version_id': v.version_id,
                'created_at': v.created_at.isoformat(),
                'trades': v.trades_count,
                'win_rate': v.win_rate,
                'total_pnl': v.total_pnl_cents,
                'is_current': v == self.current_version,
            }
            for v in self.versions[-20:]
        ]


# Singleton
_evolver: Optional[StrategyEvolver] = None

def get_evolver(**kwargs) -> StrategyEvolver:
    """Get or create evolver singleton."""
    global _evolver
    if _evolver is None:
        _evolver = StrategyEvolver(**kwargs)
    return _evolver
