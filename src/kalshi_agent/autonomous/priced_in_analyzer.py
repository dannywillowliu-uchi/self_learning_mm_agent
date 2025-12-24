"""
Priced-In Analyzer - LLM-based detection of whether news is already priced into markets.

Uses LLM reasoning to determine if news is already reflected in market prices based on:
- Price movements before news detection
- Timing of news vs price movements
- Market volatility context
- Historical patterns

Learns from trade outcomes to improve its reasoning over time.
"""

import os
import json
from datetime import datetime, timezone, timedelta
from typing import Dict, List, Optional, Tuple
from dataclasses import dataclass, field

import anthropic

from .types import NewsEvent
from .memory import TradeMemory, get_trade_memory


# Singleton
_priced_in_analyzer: Optional['PricedInAnalyzer'] = None


@dataclass
class PricedInAnalysis:
    """Result of priced-in analysis."""
    is_priced_in: bool
    confidence: float  # 0.0 to 1.0
    reasoning: str
    price_movement_evidence: Dict  # Details about price movements
    timing_evidence: Dict  # Details about timing
    recommendation: str  # "skip", "proceed", "proceed_with_caution"


class PricedInAnalyzer:
    """
    Analyzes whether news is already priced into markets using LLM reasoning.
    
    Learns from trade outcomes to improve its analysis over time.
    """
    
    def __init__(
        self,
        model: str = None,  # Default from env var
        api_key: str = None,
        memory: TradeMemory = None,
    ):
        """
        Initialize priced-in analyzer.
        
        Args:
            model: Claude model to use for analysis
            api_key: Anthropic API key (defaults to env var)
            memory: Trade memory for learning from outcomes
        """
        # Cost optimization: Allow model to be configured via env var (can use Haiku for simpler cases)
        self.model = model or os.getenv('PRICED_IN_MODEL', 'claude-sonnet-4-20250514')
        self.api_key = api_key or os.environ.get('ANTHROPIC_API_KEY')
        self.memory = memory or get_trade_memory()
        
        if not self.api_key:
            print("[PricedInAnalyzer] Warning: No ANTHROPIC_API_KEY set")
        
        self.client = anthropic.Anthropic(api_key=self.api_key) if self.api_key else None
        
        # Learning: Track analysis outcomes
        self.analysis_history: List[Dict] = []
        
        # Evolvable reasoning patterns (learned from outcomes)
        self.reasoning_patterns: Dict[str, float] = {
            'movement_threshold_5min': 3.0,  # Cents - evolves based on outcomes
            'movement_threshold_10min': 5.0,  # Cents
            'timing_window_minutes': 10.0,  # How far back to look
            'volatility_adjustment': 1.0,  # Multiplier for volatile markets
        }
    
    def analyze(
        self,
        news_event: NewsEvent,
        market_ticker: str,
        current_price: float,
        price_history: List[Dict],  # List of {timestamp, price} dicts
        market_volatility: Optional[float] = None,
        use_haiku_for_simple: bool = True,  # Cost optimization: Use Haiku for simple cases
    ) -> PricedInAnalysis:
        """
        Analyze if news is already priced into the market.
        
        Args:
            news_event: The news event to analyze
            market_ticker: Market ticker
            current_price: Current mid price
            price_history: Price history with timestamps
            market_volatility: Optional volatility measure (std dev of recent prices)
            
        Returns:
            PricedInAnalysis with reasoning
        """
        if not self.client:
            # Fallback: default to not priced in if no API
            return PricedInAnalysis(
                is_priced_in=False,
                confidence=0.5,
                reasoning="No API key - defaulting to not priced in",
                price_movement_evidence={},
                timing_evidence={},
                recommendation="proceed",
            )
        
        # Calculate price movements
        price_movements = self._calculate_movements(price_history, current_price)
        
        # Cost optimization: Skip analysis for obvious cases
        skip_threshold = float(os.getenv('PRICED_IN_SKIP_THRESHOLD', '10.0'))  # Skip if moved >10 cents
        move_10min_cents = abs(price_movements.get('move_10min', {}).get('move_cents', 0))
        if move_10min_cents > skip_threshold:
            # Obvious: Price moved significantly, likely priced in
            return PricedInAnalysis(
                is_priced_in=True,
                confidence=0.95,
                reasoning=f"Price moved {move_10min_cents:.1f} cents in last 10 minutes - likely already priced in",
                price_movement_evidence=price_movements,
                timing_evidence={},
                recommendation="skip",
            )
        
        # Cost optimization: Use Haiku for simple cases (no significant movement)
        simple_threshold = float(os.getenv('PRICED_IN_SIMPLE_THRESHOLD', '2.0'))  # Use Haiku if moved <2 cents
        is_simple_case = move_10min_cents < simple_threshold
        
        # Override model for simple cases if enabled
        original_model = self.model
        if use_haiku_for_simple and is_simple_case and 'haiku' not in self.model.lower():
            # Temporarily use Haiku for this simple case
            self.model = os.getenv('PRICED_IN_HAIKU_MODEL', 'claude-3-haiku-20240307')
        
        # Get learning context from past trades
        learning_context = self._get_learning_context(market_ticker, news_event.sport)
        
        # Build prompt
        prompt = self._build_analysis_prompt(
            news_event=news_event,
            market_ticker=market_ticker,
            current_price=current_price,
            price_movements=price_movements,
            market_volatility=market_volatility,
            learning_context=learning_context,
        )
        
        try:
            # Cost optimization: Reduce thinking budget and max_tokens (configurable via env var)
            thinking_budget = int(os.getenv('PRICED_IN_THINKING_BUDGET', '2000'))  # Reduced default: 2k instead of 4k
            max_tokens = int(os.getenv('PRICED_IN_MAX_TOKENS', str(max(thinking_budget + 1000, 3000))))  # Must be > budget_tokens
            
            # Only use thinking for Sonnet, not Haiku (Haiku doesn't support thinking)
            use_thinking = ('sonnet' in self.model.lower() or 'opus' in self.model.lower()) and thinking_budget > 0
            
            body_params = {
                'model': self.model,
                'max_tokens': max_tokens,
                'messages': [
                    {
                        "role": "user",
                        "content": prompt,
                    }
                ],
            }
            
            if use_thinking:
                body_params['thinking'] = {
                    'type': 'enabled',
                    'budget_tokens': thinking_budget,
                }
            
            response = self.client.messages.create(**body_params)
            
            # Parse response
            # Handle extended thinking response format
            # When using thinking, response.content contains TextBlock objects
            response_text = ""
            for block in response.content:
                # TextBlock has .text attribute
                if hasattr(block, 'text'):
                    response_text += block.text
                # Handle other block types
                elif hasattr(block, 'type'):
                    if block.type == 'text' and hasattr(block, 'text'):
                        response_text += block.text
            
            if not response_text and response.content:
                # Last resort: convert to string
                response_text = str(response.content[-1])
            
            analysis = self._parse_response(
                response_text,
                price_movements,
                news_event,
            )
            
            # Store for learning
            self.analysis_history.append({
                'timestamp': datetime.now(timezone.utc).isoformat(),
                'news_event_id': news_event.event_id,
                'market_ticker': market_ticker,
                'analysis': analysis,
                'outcome': None,  # Will be updated when trade completes
            })
            
            # Restore original model
            self.model = original_model
            
            return analysis
            
        except Exception as e:
            # Restore original model on error
            self.model = original_model
            print(f"[PricedInAnalyzer] Error: {e}")
            # Fail open - if we can't analyze, proceed
            return PricedInAnalysis(
                is_priced_in=False,
                confidence=0.5,
                reasoning=f"Analysis error: {e}",
                price_movement_evidence=price_movements,
                timing_evidence={},
                recommendation="proceed",
            )
    
    def _calculate_movements(self, price_history: List[Dict], current_price: float) -> Dict:
        """Calculate price movements over different time windows."""
        if not price_history:
            return {
                '5min': None,
                '10min': None,
                '15min': None,
                '30min': None,
            }
        
        now = datetime.now(timezone.utc)
        movements = {}
        
        for window_minutes in [5, 10, 15, 30]:
            cutoff = now - timedelta(minutes=window_minutes)
            
            # Find closest price to cutoff time
            past_price = None
            min_diff = float('inf')
            
            for entry in price_history:
                if isinstance(entry, dict):
                    timestamp_str = entry.get('timestamp')
                    if isinstance(timestamp_str, str):
                        try:
                            timestamp = datetime.fromisoformat(timestamp_str.replace('Z', '+00:00'))
                        except:
                            continue
                    else:
                        timestamp = entry.get('timestamp')
                    
                    diff = abs((timestamp - cutoff).total_seconds())
                    if diff < min_diff:
                        min_diff = diff
                        past_price = entry.get('price') or entry.get('mid_price')
            
            if past_price and min_diff < window_minutes * 60:
                move_cents = current_price - past_price
                move_pct = (move_cents / past_price * 100) if past_price > 0 else 0
                movements[f'{window_minutes}min'] = {
                    'move_cents': move_cents,
                    'move_pct': move_pct,
                    'past_price': past_price,
                    'current_price': current_price,
                    'time_diff_seconds': min_diff,
                }
            else:
                movements[f'{window_minutes}min'] = None
        
        return movements
    
    def _get_learning_context(self, ticker: str, sport: str) -> Dict:
        """Get learning context from past trades."""
        # Get recent trades on this ticker or similar markets
        recent_trades = self.memory.get_recent_trades(limit=20)
        similar_trades = [t for t in recent_trades if t.sport == sport][:10]
        
        # Analyze outcomes where we traded after news
        outcomes = []
        for trade in similar_trades:
            if trade.news_events and trade.status.value != 'pending':
                outcomes.append({
                    'entry_price': trade.entry_price,
                    'exit_price': trade.exit_price,
                    'pnl_cents': trade.pnl_cents,
                    'was_correct': trade.was_correct,
                    'confidence': trade.confidence,
                })
        
        return {
            'recent_trades_count': len(similar_trades),
            'outcomes': outcomes[:5],  # Last 5 outcomes
            'win_rate': sum(1 for o in outcomes if o.get('was_correct')) / len(outcomes) if outcomes else None,
        }
    
    def _build_analysis_prompt(
        self,
        news_event: NewsEvent,
        market_ticker: str,
        current_price: float,
        price_movements: Dict,
        market_volatility: Optional[float],
        learning_context: Dict,
    ) -> str:
        """Build prompt for LLM analysis."""
        
        # Format price movements
        movements_str = ""
        for window, data in price_movements.items():
            if data:
                movements_str += f"\n{window}: {data['move_cents']:+.1f}¢ ({data['move_pct']:+.1f}%)"
                movements_str += f" | Past: {data['past_price']:.1f}¢ → Current: {data['current_price']:.1f}¢"
            else:
                movements_str += f"\n{window}: No data"
        
        # Format learning context
        learning_str = ""
        if learning_context.get('recent_trades_count', 0) > 0:
            learning_str = f"\nRecent similar trades: {learning_context['recent_trades_count']}"
            if learning_context.get('win_rate') is not None:
                learning_str += f" | Win rate: {learning_context['win_rate']:.1%}"
            if learning_context.get('outcomes'):
                learning_str += "\nRecent outcomes:"
                for outcome in learning_context['outcomes'][:3]:
                    result = "WIN" if outcome.get('was_correct') else "LOSS"
                    learning_str += f"\n  - {result}: {outcome.get('pnl_cents', 0):+.0f}¢"
        
        prompt = f"""You are analyzing whether news is ALREADY PRICED INTO a prediction market.

=== NEWS EVENT ===
Headline: {news_event.headline}
Type: {news_event.news_type.value}
Impact: {news_event.impact.value}
Sport: {news_event.sport}
Teams: {', '.join(news_event.teams)}
Detected at: {news_event.detected_at.strftime('%Y-%m-%d %H:%M:%S UTC')}

=== MARKET ===
Ticker: {market_ticker}
Current price: {current_price:.1f}¢
{f"Volatility: {market_volatility:.2f} (std dev)" if market_volatility else ""}

=== PRICE MOVEMENTS (BEFORE NEWS DETECTION) ===
{movements_str}

=== LEARNING FROM PAST TRADES ===
{learning_str if learning_str else "No recent similar trades"}

=== YOUR TASK ===
Determine if this news is ALREADY PRICED INTO the market by analyzing:

1. **Price Movement Timing**: Did the price move BEFORE we detected the news?
   - If price moved significantly 5-15 minutes BEFORE news detection, it's likely already priced in
   - If price moved AFTER news detection, it's reacting to the news (not priced in yet)
   - Consider the timing: news might have broken on Twitter before we detected it

2. **Movement Magnitude**: How significant was the movement?
   - Small movements (< 2¢) might be noise
   - Medium movements (2-5¢) suggest partial pricing
   - Large movements (> 5¢) suggest full pricing
   - Consider market volatility: volatile markets have larger normal movements

3. **Direction Consistency**: Does the movement direction match what the news would cause?
   - Injury to Team A → Team A price should go DOWN
   - If price went UP instead, news might not be priced in OR there's other information

4. **Historical Patterns**: What did we learn from past trades?
   - If we've been wrong about "priced in" before, be more conservative
   - If we've been right, trust the pattern

Respond with JSON:
{{
    "is_priced_in": true/false,
    "confidence": 0.0-1.0,
    "reasoning": "Detailed explanation of your analysis",
    "price_movement_evidence": {{
        "movement_5min": {{
            "cents": <float>,
            "direction": "up/down/neutral",
            "significance": "high/medium/low"
        }},
        "movement_10min": {{
            "cents": <float>,
            "direction": "up/down/neutral",
            "significance": "high/medium/low"
        }}
    }},
    "timing_evidence": {{
        "news_detected_at": "{news_event.detected_at.isoformat()}",
        "price_moved_before_news": true/false,
        "estimated_news_break_time": "<ISO timestamp or null>",
        "time_difference_minutes": <float or null>
    }},
    "recommendation": "skip" | "proceed" | "proceed_with_caution"
}}

Be thorough in your reasoning. Consider all evidence before deciding."""
        
        return prompt
    
    def _parse_response(
        self,
        response_text: str,
        price_movements: Dict,
        news_event: NewsEvent,
    ) -> PricedInAnalysis:
        """Parse LLM response into PricedInAnalysis."""
        try:
            # Extract JSON
            response_text = response_text.strip()
            if '```json' in response_text:
                response_text = response_text.split('```json')[1].split('```')[0].strip()
            elif '```' in response_text:
                response_text = response_text.split('```')[1].split('```')[0].strip()
            
            data = json.loads(response_text)
            
            return PricedInAnalysis(
                is_priced_in=data.get('is_priced_in', False),
                confidence=float(data.get('confidence', 0.5)),
                reasoning=data.get('reasoning', ''),
                price_movement_evidence=data.get('price_movement_evidence', {}),
                timing_evidence=data.get('timing_evidence', {}),
                recommendation=data.get('recommendation', 'proceed'),
            )
            
        except Exception as e:
            print(f"[PricedInAnalyzer] Parse error: {e}, response: {response_text[:200]}")
            # Fail open
            return PricedInAnalysis(
                is_priced_in=False,
                confidence=0.5,
                reasoning=f"Parse error: {e}",
                price_movement_evidence=price_movements,
                timing_evidence={},
                recommendation="proceed",
            )
    
    def update_from_outcome(
        self,
        news_event_id: str,
        market_ticker: str,
        trade_outcome: Dict,  # {was_correct, pnl_cents, entry_price, exit_price}
    ):
        """
        Update analyzer based on trade outcome.
        
        This allows the analyzer to learn from whether its "priced in" decisions
        were correct or not.
        """
        # Find the analysis for this news event
        for analysis_record in self.analysis_history:
            if (analysis_record['news_event_id'] == news_event_id and
                analysis_record['market_ticker'] == market_ticker):
                
                analysis_record['outcome'] = trade_outcome
                
                # If we said "priced in" and skipped, but news wasn't actually priced in,
                # we missed an opportunity. If we said "not priced in" and traded, but lost,
                # we might have been wrong.
                
                # This feedback will be used in future analyses via learning_context
                break
    
    def evolve_reasoning(self):
        """
        Evolve reasoning patterns based on analysis outcomes.
        
        Called periodically to update the analyzer's approach based on what worked.
        """
        # Analyze outcomes
        outcomes = [a for a in self.analysis_history if a.get('outcome')]
        
        if len(outcomes) < 10:
            return  # Need more data
        
        # Calculate performance metrics
        correct_skips = sum(1 for o in outcomes 
                          if o['analysis'].recommendation == 'skip' and 
                          o['outcome'].get('was_correct') is False)  # Skipped and it was right to skip
        
        incorrect_skips = sum(1 for o in outcomes
                             if o['analysis'].recommendation == 'skip' and
                             o['outcome'].get('was_correct') is True)  # Skipped but should have traded
        
        # Update thresholds based on performance
        # If we're skipping too much and missing opportunities, lower thresholds
        # If we're not skipping enough and losing money, raise thresholds
        
        skip_accuracy = correct_skips / (correct_skips + incorrect_skips) if (correct_skips + incorrect_skips) > 0 else 0.5
        
        if skip_accuracy < 0.6:  # We're wrong too often
            # Adjust thresholds (simplified - could use LLM to evolve)
            self.reasoning_patterns['movement_threshold_5min'] *= 0.9
            self.reasoning_patterns['movement_threshold_10min'] *= 0.9
        elif skip_accuracy > 0.8:  # We're right most of the time
            # Can be more aggressive
            self.reasoning_patterns['movement_threshold_5min'] *= 1.1
            self.reasoning_patterns['movement_threshold_10min'] *= 1.1
        
        print(f"[PricedInAnalyzer] Evolved reasoning: skip_accuracy={skip_accuracy:.2%}, "
              f"thresholds={self.reasoning_patterns['movement_threshold_5min']:.1f}/{self.reasoning_patterns['movement_threshold_10min']:.1f}¢")


def get_priced_in_analyzer(**kwargs) -> 'PricedInAnalyzer':
    """Get or create priced-in analyzer singleton."""
    global _priced_in_analyzer
    if _priced_in_analyzer is None:
        _priced_in_analyzer = PricedInAnalyzer(**kwargs)
    return _priced_in_analyzer

