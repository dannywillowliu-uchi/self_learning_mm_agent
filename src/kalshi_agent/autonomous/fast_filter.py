"""
Fast Filter LLM - Quick decision on whether news is worth analyzing.

Uses Claude Haiku (fast, cheap) to quickly determine if news is:
- Tradable: Affects a market we're monitoring
- Relevant: High enough impact to matter
- Novel: Not already priced in or stale

This filters out 80%+ of news events before expensive thorough analysis.
"""

import os
import json
from datetime import datetime, timezone
from typing import Dict, Optional, Tuple
from dataclasses import dataclass

import anthropic

from .types import NewsEvent


@dataclass
class FilterResult:
    """Result from fast filter."""
    is_tradable: bool
    confidence: float  # 0.0 to 1.0
    reasoning: str
    checks: Dict[str, bool]  # Individual checks (tradable, relevant, novel)


class FastFilterLLM:
    """
    Fast news filter using Claude Haiku.
    
    Quickly determines if news is worth sending to thorough analysis.
    """

    def __init__(
        self,
        model: str = "claude-3-haiku-20240307",
        min_confidence: float = 0.7,
        api_key: str = None,
    ):
        """
        Initialize fast filter.
        
        Args:
            model: Claude model to use (default: Haiku for speed)
            min_confidence: Minimum confidence to proceed (0.0-1.0)
            api_key: Anthropic API key (defaults to env var)
        """
        # Cost optimization: Allow min_confidence to be configured via env var (filter more aggressively)
        self.model = model or os.getenv('FAST_FILTER_MODEL', 'claude-3-haiku-20240307')
        self.min_confidence = min_confidence or float(os.getenv('FAST_FILTER_MIN_CONFIDENCE', '0.75'))  # Increased default: 0.75 instead of 0.7
        self.api_key = api_key or os.environ.get('ANTHROPIC_API_KEY')
        
        if not self.api_key:
            print("[FastFilterLLM] Warning: No ANTHROPIC_API_KEY set")
        
        self.client = anthropic.Anthropic(api_key=self.api_key) if self.api_key else None
        
        # Rate limiting (prevent 429 errors)
        self._last_call_time = 0.0
        self._min_call_interval = 0.1  # Minimum 100ms between calls (10 calls/second max)
        
        # Stats
        self.calls_made = 0
        self.filtered_out = 0
        self.passed_through = 0
        self.rate_limit_hits = 0

    def is_tradable(
        self,
        news_event: NewsEvent,
        monitored_teams: list = None,
        monitored_sport: str = None,
    ) -> FilterResult:
        """
        Quickly determine if news is worth analyzing.
        
        Args:
            news_event: News event to filter
            monitored_teams: List of team abbreviations we're monitoring (optional)
            monitored_sport: Sport we're monitoring (optional)
            
        Returns:
            FilterResult with is_tradable, confidence, reasoning
        """
        if not self.client:
            # If no API key, default to passing through (fail open)
            return FilterResult(
                is_tradable=True,
                confidence=0.5,
                reasoning="No API key - defaulting to pass through",
                checks={'tradable': True, 'relevant': True, 'novel': True},
            )

        self.calls_made += 1

        # Rate limiting
        import time
        time_since_last_call = time.time() - self._last_call_time
        if time_since_last_call < self._min_call_interval:
            time.sleep(self._min_call_interval - time_since_last_call)
        self._last_call_time = time.time()

        # Build prompt
        prompt = self._build_filter_prompt(news_event, monitored_teams, monitored_sport)

        try:
            # Call Haiku (fast, cheap)
            response = self.client.messages.create(
                model=self.model,
                max_tokens=200,  # Short response
                messages=[
                    {
                        "role": "user",
                        "content": prompt,
                    }
                ],
            )

            # Parse response
            result = self._parse_response(response.content[0].text, news_event)
            
            # Track stats
            if result.is_tradable:
                self.passed_through += 1
            else:
                self.filtered_out += 1

            return result

        except Exception as e:
            error_str = str(e)
            # Check for rate limit errors
            if '429' in error_str or 'rate_limit' in error_str.lower():
                self.rate_limit_hits += 1
                # For rate limits, fail open but log
                if self.rate_limit_hits % 10 == 1:  # Log every 10th hit
                    print(f"[FastFilterLLM] Rate limit hit ({self.rate_limit_hits} total) - failing open")
            else:
                print(f"[FastFilterLLM] Error: {e}")
            
            # Fail open - if filter fails, pass through to thorough analysis
            return FilterResult(
                is_tradable=True,
                confidence=0.5,
                reasoning=f"Filter error: {e}",
                checks={'tradable': True, 'relevant': True, 'novel': True},
            )

    def _build_filter_prompt(
        self,
        news_event: NewsEvent,
        monitored_teams: list = None,
        monitored_sport: str = None,
    ) -> str:
        """Build prompt for fast filter."""
        
        # Format news event
        news_text = f"""
News Event:
- Headline: {news_event.headline}
- Type: {news_event.news_type.value}
- Impact: {news_event.impact.value}
- Sport: {news_event.sport}
- Teams: {', '.join(news_event.teams) if news_event.teams else 'None'}
- Players: {', '.join(news_event.players) if news_event.players else 'None'}
- Detected: {news_event.detected_at.strftime('%Y-%m-%d %H:%M:%S UTC')}
"""

        # Add context about what we're monitoring
        context = ""
        if monitored_sport:
            context += f"\nWe are monitoring: {monitored_sport} markets"
        if monitored_teams:
            context += f"\nMonitored teams: {', '.join(monitored_teams)}"

        prompt = f"""You are a fast news filter for NBA prediction markets trading.

{news_text}
{context}

Quickly determine if this news is worth analyzing for trading:

1. **Tradable**: Does this news affect a market outcome we might trade?
   - Injuries to players in games we're monitoring
   - Lineup changes affecting game outcomes
   - Trades affecting team strength
   - Weather/postponements affecting games

2. **Relevant**: Is the impact high enough to matter?
   - Star player injuries = high relevance
   - Depth player injuries = low relevance
   - Major lineup changes = high relevance
   - Minor news = low relevance

3. **Novel**: Is this news new and actionable?
   - Just broke (< 5 minutes) = novel
   - Already known/stale = not novel
   - Already priced in = not novel (check price movements - if market moved 3+ cents in last 5min, likely priced in)

Respond with JSON only:
{{
  "is_tradable": true/false,
  "confidence": 0.0-1.0,
  "reasoning": "brief explanation",
  "checks": {{
    "tradable": true/false,
    "relevant": true/false,
    "novel": true/false
  }}
}}

Be strict - only mark as tradable if all three checks pass and confidence > 0.7."""

        return prompt

    def _parse_response(self, response_text: str, news_event: NewsEvent) -> FilterResult:
        """Parse LLM response into FilterResult."""
        try:
            # Extract JSON from response (handle markdown code blocks)
            response_text = response_text.strip()
            if '```json' in response_text:
                response_text = response_text.split('```json')[1].split('```')[0].strip()
            elif '```' in response_text:
                response_text = response_text.split('```')[1].split('```')[0].strip()
            
            data = json.loads(response_text)
            
            return FilterResult(
                is_tradable=data.get('is_tradable', False),
                confidence=float(data.get('confidence', 0.0)),
                reasoning=data.get('reasoning', ''),
                checks=data.get('checks', {}),
            )
            
        except Exception as e:
            print(f"[FastFilterLLM] Parse error: {e}, response: {response_text[:200]}")
            # Fail open - if we can't parse, pass through
            return FilterResult(
                is_tradable=True,
                confidence=0.5,
                reasoning=f"Parse error: {e}",
                checks={'tradable': True, 'relevant': True, 'novel': True},
            )

    def get_stats(self) -> Dict:
        """Get filter statistics."""
        total = self.calls_made
        if total == 0:
            return {
                'calls_made': 0,
                'filtered_out': 0,
                'passed_through': 0,
                'filter_rate': 0.0,
                'rate_limit_hits': 0,
            }
        
        return {
            'calls_made': self.calls_made,
            'filtered_out': self.filtered_out,
            'passed_through': self.passed_through,
            'filter_rate': self.filtered_out / total,
            'rate_limit_hits': self.rate_limit_hits,
        }

