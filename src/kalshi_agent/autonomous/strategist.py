"""
LLM Strategist - The brain of the autonomous trading system.

Uses Claude with extended thinking to:
1. Analyze news events and their market impact
2. Decide whether to trade and how
3. Learn from past outcomes
4. Reason about complex multi-factor decisions

The LLM has FULL AUTONOMY to decide:
- What to trade
- When to trade
- How much to trade
- When to exit
"""
import os
import json
import time
import requests
from datetime import datetime, timezone, timedelta
from typing import Dict, List, Optional, Any, Tuple
from dataclasses import dataclass, field, asdict
from enum import Enum

from .types import NewsEvent, ImpactLevel, NewsType
from .memory import TradeMemory, TradeRecord, OutcomeStatus, get_trade_memory


class TradeAction(str, Enum):
    """Possible trade actions."""
    BUY_YES = "buy_yes"
    BUY_NO = "buy_no"
    EXIT = "exit"
    HOLD = "hold"
    SKIP = "skip"


@dataclass
class MarketState:
    """Current state of a market."""
    ticker: str
    title: str
    sport: str
    teams: List[str]

    # Prices
    yes_bid: int
    yes_ask: int
    no_bid: int
    no_ask: int
    mid_price: float
    spread: int

    # Timing
    game_time: Optional[datetime]
    minutes_until_game: Optional[float]

    # Our position
    position: int  # + = long YES, - = long NO
    position_value_cents: int
    unrealized_pnl_cents: int


@dataclass
class TradeDecision:
    """The LLM's decision on what to do."""
    action: TradeAction
    ticker: str

    # Trade details (if action is buy)
    size: int = 0
    limit_price: Optional[int] = None

    # Reasoning
    confidence: float = 0.0
    reasoning: str = ""
    key_factors: List[str] = field(default_factory=list)

    # Risk management
    stop_loss_price: Optional[int] = None
    take_profit_price: Optional[int] = None
    max_hold_minutes: Optional[int] = None

    # Context that led to this decision
    news_events: List[str] = field(default_factory=list)  # Event IDs
    similar_past_trades: List[str] = field(default_factory=list)  # Trade IDs

    def to_dict(self) -> Dict:
        return {
            **asdict(self),
            'action': self.action.value,
        }


class LLMStrategist:
    """
    The autonomous trading brain.

    Uses Claude with extended thinking to make trading decisions.
    Learns from past outcomes and adapts strategy over time.
    """

    def __init__(
        self,
        memory: TradeMemory = None,
        model: str = None,  # Default from env var
        use_extended_thinking: bool = True,
        thinking_budget: int = None,  # Default from env var
        max_position_per_market: int = 5000,  # $50 max per market
        max_total_exposure: int = 50000,  # $500 total
    ):
        self.memory = memory or get_trade_memory()
        # Cost optimization: Allow model and thinking budget to be configured via env vars
        self.model = model or os.getenv('STRATEGIST_MODEL', 'claude-sonnet-4-20250514')
        self.use_extended_thinking = use_extended_thinking
        self.thinking_budget = thinking_budget or int(os.getenv('STRATEGIST_THINKING_BUDGET', '5000'))  # Reduced default: 5k instead of 10k

        # Risk limits
        self.max_position_per_market = max_position_per_market
        self.max_total_exposure = max_total_exposure

        # API
        self.api_key = os.environ.get('ANTHROPIC_API_KEY')
        if not self.api_key:
            print("[LLMStrategist] Warning: No ANTHROPIC_API_KEY set")

        # Strategy context (evolved over time)
        self.strategy_rules: List[str] = [
            "Prioritize high-impact news (injuries to star players, major lineup changes)",
            "Enter positions when we have information edge (news not yet priced in)",
            "Avoid trading within 30 minutes of game start (prices usually efficient by then)",
            "Size positions based on confidence (higher confidence = larger size)",
            "Exit positions if new contrary information emerges",
            "Learn from past trades - avoid patterns that have lost money",
        ]
        
        # Simple mode: Use StrategyEvolver rules only
        print("[LLMStrategist] Using StrategyEvolver rules (simple mode)")

        # Stats
        self.decisions_made = 0
        self.api_calls = 0

    def analyze_opportunity(
        self,
        news_event: NewsEvent,
        market_state: MarketState,
        all_positions: Dict[str, int],
        price_context: Optional[Dict] = None,
    ) -> TradeDecision:
        """
        Analyze a news event and market to decide on trading action.

        This is the main entry point - called when we detect news
        that might affect a market.

        Args:
            price_context: Optional dict with price movement info:
                - price_at_news: Price when news was detected
                - current_price: Current mid price
                - move_since_news: Cents moved since news
                - move_5min: Dict with 5min movement info
        """
        # Get context from memory
        similar_trades = self.memory.get_similar_trades(
            sport=market_state.sport,
            limit=5,
        )
        learning_summary = self.memory.get_learning_summary()
        pending_trades = self.memory.get_pending_trades()

        # Calculate current exposure
        total_exposure = sum(abs(pos) for pos in all_positions.values())
        market_position = all_positions.get(market_state.ticker, 0)

        # Build prompt
        prompt = self._build_analysis_prompt(
            news_event=news_event,
            market_state=market_state,
            similar_trades=similar_trades,
            learning_summary=learning_summary,
            pending_trades=pending_trades,
            market_position=market_position,
            total_exposure=total_exposure,
            price_context=price_context,
        )

        # Cost optimization: Check if we should use thinking based on fast filter confidence
        # This is passed via price_context if available
        use_thinking_for_this_call = self.use_extended_thinking
        if price_context and 'fast_filter_confidence' in price_context:
            min_confidence = float(os.getenv('USE_THINKING_MIN_CONFIDENCE', '0.0'))
            if min_confidence > 0 and price_context['fast_filter_confidence'] < min_confidence:
                use_thinking_for_this_call = False
        
        # Call LLM
        response = self._call_llm(prompt, use_thinking=use_thinking_for_this_call)

        if not response:
            return TradeDecision(
                action=TradeAction.SKIP,
                ticker=market_state.ticker,
                reasoning="LLM call failed",
            )

        # Parse response
        decision = self._parse_decision(response, market_state, news_event)
        
        # Simple mode: No HexMachina strategy validation (removed)
        
        return decision

        # Time held
        time_held = datetime.now(timezone.utc) - trade_record.timestamp
        minutes_held = time_held.total_seconds() / 60

        prompt = f"""You are evaluating whether to EXIT an existing position.

=== CURRENT POSITION ===
Ticker: {market_state.ticker}
Entry: {trade_record.action} {trade_record.size} contracts @ {trade_record.entry_price}¢
Entry time: {trade_record.timestamp.strftime('%Y-%m-%d %H:%M')} ({minutes_held:.0f} minutes ago)
Original reasoning: {trade_record.reasoning}

=== CURRENT MARKET ===
YES: {market_state.yes_bid}¢ / {market_state.yes_ask}¢
NO: {market_state.no_bid}¢ / {market_state.no_ask}¢
Minutes until game: {market_state.minutes_until_game or 'unknown'}

=== CURRENT P&L ===
Unrealized P&L: ${unrealized_pnl/100:.2f}

=== NEW EVENTS ===
"""
        if new_events:
            for event in new_events:
                prompt += f"- {event.to_prompt_string()}\n"
        else:
            prompt += "No new events since entry.\n"

        prompt += """
=== DECISION ===
Should we EXIT this position or HOLD?

Consider:
1. Has the thesis changed? (new contrary information)
2. Is the profit sufficient to take? (don't be greedy)
3. Is the loss acceptable or should we cut? (risk management)
4. Is game starting soon? (liquidity concerns)

Respond with JSON:
{
    "action": "exit" or "hold",
    "reasoning": "why",
    "confidence": 0.0-1.0
}
"""

        response = self._call_llm(prompt, use_thinking=False)  # Simple decision, no thinking needed

        if not response:
            return TradeDecision(action=TradeAction.HOLD, ticker=market_state.ticker)

        try:
            # Parse JSON
            if '```json' in response:
                response = response.split('```json')[1].split('```')[0]
            elif '```' in response:
                response = response.split('```')[1].split('```')[0]

            data = json.loads(response.strip())

            action = TradeAction.EXIT if data.get('action') == 'exit' else TradeAction.HOLD

            return TradeDecision(
                action=action,
                ticker=market_state.ticker,
                reasoning=data.get('reasoning', ''),
                confidence=data.get('confidence', 0.5),
            )

        except Exception as e:
            print(f"[LLMStrategist] Error parsing exit decision: {e}")
            return TradeDecision(action=TradeAction.HOLD, ticker=market_state.ticker)

    def _build_analysis_prompt(
        self,
        news_event: NewsEvent,
        market_state: MarketState,
        similar_trades: List[TradeRecord],
        learning_summary: str,
        pending_trades: List[TradeRecord],
        market_position: int,
        total_exposure: int,
        price_context: Optional[Dict] = None,
    ) -> str:
        """Build the analysis prompt for the LLM."""

        # Format similar trades
        similar_trades_str = ""
        if similar_trades:
            similar_trades_str = self.memory.format_trades_for_prompt(similar_trades)
        else:
            similar_trades_str = "No similar past trades found."

        # Format pending trades
        pending_str = ""
        if pending_trades:
            pending_str = f"You have {len(pending_trades)} open positions:\n"
            for t in pending_trades[:5]:
                pending_str += f"  - {t.ticker}: {t.action} {t.size}@{t.entry_price}¢\n"
        else:
            pending_str = "No open positions."

        # Format price movement context
        price_movement_str = ""
        if price_context:
            price_at_news = price_context.get('price_at_news')
            current_price = price_context.get('current_price')
            move_since_news = price_context.get('move_since_news')
            move_5min = price_context.get('move_5min')

            price_movement_str = "\n=== PRICE MOVEMENT (CRITICAL FOR TIMING) ===\n"
            if price_at_news and move_since_news is not None:
                direction = "UP" if move_since_news > 0 else "DOWN" if move_since_news < 0 else "UNCHANGED"
                price_movement_str += f"Price when news broke: {price_at_news:.1f}¢\n"
                price_movement_str += f"Current price: {current_price:.1f}¢\n"
                price_movement_str += f"Movement since news: {move_since_news:+.1f}¢ ({direction})\n"

                # Warn if significant movement already happened
                if abs(move_since_news) >= 3:
                    price_movement_str += f"⚠️ WARNING: Price has ALREADY moved {abs(move_since_news):.1f}¢ - news may be priced in!\n"
                elif abs(move_since_news) >= 1:
                    price_movement_str += f"Note: Price has started to move ({abs(move_since_news):.1f}¢)\n"

            if move_5min:
                price_movement_str += f"\n5-minute movement: {move_5min['move_cents']:+.1f}¢ ({move_5min['move_pct']:+.1f}%)\n"

        prompt = f"""You are an autonomous trading agent for Kalshi prediction markets.
Your goal is to profit from news/information that hasn't been fully priced into markets.

=== BREAKING NEWS ===
{news_event.to_prompt_string()}

=== AFFECTED MARKET ===
Ticker: {market_state.ticker}
Title: {market_state.title}
Teams: {', '.join(market_state.teams)}
Sport: {market_state.sport}

Current Prices:
  YES: {market_state.yes_bid}¢ bid / {market_state.yes_ask}¢ ask
  NO: {market_state.no_bid}¢ bid / {market_state.no_ask}¢ ask
  Spread: {market_state.spread}¢
  Mid: {market_state.mid_price:.1f}¢
{price_movement_str}
Timing:
  Game starts in: {f'{market_state.minutes_until_game:.0f}' if market_state.minutes_until_game is not None else 'unknown'} minutes

=== YOUR CURRENT STATE ===
Position in this market: {market_position} contracts (+ = long YES, - = long NO)
Total exposure across all markets: ${total_exposure/100:.2f}
Max allowed per market: ${self.max_position_per_market/100:.2f}
Max total exposure: ${self.max_total_exposure/100:.2f}

{pending_str}

=== LEARNING FROM PAST TRADES ===
{learning_summary}

=== SIMILAR PAST TRADES ===
{similar_trades_str}

=== STRATEGY RULES ===
{chr(10).join(f'{i+1}. {rule}' for i, rule in enumerate(self.strategy_rules))}

=== YOUR TASK ===
Analyze this news and decide:
1. Does this news create a trading opportunity?
2. If yes, what action should we take?
3. What size and price?
4. What's our confidence level?

Consider:
- Is the news already priced in? CHECK THE PRICE MOVEMENT SECTION ABOVE!
- If price has already moved significantly, the edge may be gone
- How much should prices move based on this news?
- What's the risk/reward?
- What have similar trades done in the past?
- Are we already exposed in this market or related markets?

Respond with JSON:
{{
    "action": "buy_yes" | "buy_no" | "hold" | "skip",
    "size": <number of contracts, 0-100>,
    "limit_price": <price in cents to place order>,
    "confidence": <0.0-1.0>,
    "reasoning": "<detailed reasoning>",
    "key_factors": ["factor1", "factor2", ...],
    "expected_price_move": <how many cents you expect the market to move>,
    "already_priced_in_pct": <0-100, how much of expected move already happened>,
    "risk_reward_ratio": <expected reward / risk>
}}

Output ONLY the JSON, no other text.
"""
        return prompt

    def _call_llm(self, prompt: str, use_thinking: bool = None) -> Optional[str]:
        """Call the Anthropic API."""
        if not self.api_key:
            print("[LLMStrategist] No API key")
            return None

        use_thinking = use_thinking if use_thinking is not None else self.use_extended_thinking
        
        # Cost optimization: Conditional thinking - only use for high-confidence opportunities
        # This is handled at the call site (engine.py) based on fast filter confidence
        # For now, respect the use_thinking parameter
        
        try:
            headers = {
                'x-api-key': self.api_key,
                'anthropic-version': '2023-06-01',
                'content-type': 'application/json',
            }

            # Cost optimization: Reduce max_tokens (configurable via env var)
            default_max_tokens = 8000 if use_thinking else 2000
            max_tokens = int(os.getenv('STRATEGIST_MAX_TOKENS', str(default_max_tokens)))
            
            body = {
                'model': self.model,
                'max_tokens': max_tokens,
                'messages': [{'role': 'user', 'content': prompt}],
            }

            if use_thinking:
                body['thinking'] = {
                    'type': 'enabled',
                    'budget_tokens': self.thinking_budget,
                }

            response = requests.post(
                'https://api.anthropic.com/v1/messages',
                headers=headers,
                json=body,
                timeout=120 if use_thinking else 60,
            )
            response.raise_for_status()

            self.api_calls += 1

            # Extract text from response
            content = response.json().get('content', [])
            for block in content:
                if block.get('type') == 'text':
                    return block.get('text', '')

            return None

        except Exception as e:
            print(f"[LLMStrategist] API error: {e}")
            return None

    def _parse_decision(
        self,
        response: str,
        market_state: MarketState,
        news_event: NewsEvent,
    ) -> TradeDecision:
        """Parse LLM response into TradeDecision."""
        try:
            # Extract JSON
            if '```json' in response:
                response = response.split('```json')[1].split('```')[0]
            elif '```' in response:
                response = response.split('```')[1].split('```')[0]

            data = json.loads(response.strip())

            # Map action
            action_str = data.get('action', 'skip').lower()
            if action_str == 'buy_yes':
                action = TradeAction.BUY_YES
            elif action_str == 'buy_no':
                action = TradeAction.BUY_NO
            elif action_str == 'exit':
                action = TradeAction.EXIT
            elif action_str == 'hold':
                action = TradeAction.HOLD
            else:
                action = TradeAction.SKIP

            # Validate size against limits
            size = int(data.get('size', 0))
            max_size = self.max_position_per_market // max(1, market_state.mid_price)
            size = min(size, max_size, 100)  # Cap at 100 contracts

            return TradeDecision(
                action=action,
                ticker=market_state.ticker,
                size=size,
                limit_price=data.get('limit_price'),
                confidence=float(data.get('confidence', 0.5)),
                reasoning=data.get('reasoning', ''),
                key_factors=data.get('key_factors', []),
                news_events=[news_event.event_id],
            )

        except Exception as e:
            print(f"[LLMStrategist] Error parsing decision: {e}")
            print(f"[LLMStrategist] Response was: {response[:500]}")

            return TradeDecision(
                action=TradeAction.SKIP,
                ticker=market_state.ticker,
                reasoning=f"Failed to parse LLM response: {e}",
            )

    def update_strategy_rules(self, new_rules: List[str]):
        """Update strategy rules (called by evolver)."""
        old_rules = self.strategy_rules.copy()
        self.strategy_rules = new_rules
        
        # Show what changed
        if old_rules != new_rules:
            print(f"[LLMStrategist] Strategy rules updated: {len(new_rules)} rules")
            print(f"[LLMStrategist] === CURRENT STRATEGY RULES ===")
            for i, rule in enumerate(new_rules, 1):
                print(f"[LLMStrategist]   {i}. {rule}")
            
            # Show what changed
            old_set = set(old_rules)
            new_set = set(new_rules)
            added = new_set - old_set
            removed = old_set - new_set
            
            if added:
                print(f"[LLMStrategist] === NEW RULES ADDED ===")
                for rule in added:
                    print(f"[LLMStrategist]   + {rule}")
            
            if removed:
                print(f"[LLMStrategist] === RULES REMOVED ===")
                for rule in removed:
                    print(f"[LLMStrategist]   - {rule}")
        else:
            print(f"[LLMStrategist] Strategy rules unchanged: {len(new_rules)} rules")
    
    # HexMachina strategy application removed in simple mode

    def get_stats(self) -> Dict:
        """Get strategist stats."""
        return {
            'decisions_made': self.decisions_made,
            'api_calls': self.api_calls,
            'model': self.model,
            'use_extended_thinking': self.use_extended_thinking,
            'thinking_budget': self.thinking_budget,
            'strategy_rules': self.strategy_rules,
        }


# Singleton
_strategist: Optional[LLMStrategist] = None

def get_strategist(**kwargs) -> LLMStrategist:
    """Get or create strategist singleton."""
    global _strategist
    if _strategist is None:
        _strategist = LLMStrategist(**kwargs)
    return _strategist
