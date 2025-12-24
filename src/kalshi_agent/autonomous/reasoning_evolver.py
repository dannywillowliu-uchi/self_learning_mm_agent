"""
ReasoningEvolver - Self-improving reasoning system.

This component tracks the QUALITY of the LLM's reasoning, not just trade outcomes.
It analyzes:
1. What reasoning patterns led to good decisions
2. What cognitive biases caused bad decisions
3. What information was used/missed
4. How confidence calibration compares to reality

The LLM can then evolve its own reasoning process by:
- Identifying recurring mistakes in thinking
- Discovering what factors are actually predictive
- Improving how it weights different signals
- Correcting overconfidence/underconfidence
"""

import os
import json
import hashlib
from datetime import datetime, timezone, timedelta
from typing import Dict, List, Optional, Any, Tuple
from dataclasses import dataclass, field, asdict
from pathlib import Path
from enum import Enum
import anthropic


class ReasoningFlaw(str, Enum):
    """Types of reasoning flaws."""
    OVERCONFIDENCE = "overconfidence"  # High confidence, wrong outcome
    UNDERCONFIDENCE = "underconfidence"  # Low confidence, right outcome
    MISSED_SIGNAL = "missed_signal"  # Didn't consider key info
    FALSE_SIGNAL = "false_signal"  # Weighted irrelevant info
    RECENCY_BIAS = "recency_bias"  # Over-weighted recent events
    ANCHORING = "anchoring"  # Stuck on initial estimate
    CONFIRMATION_BIAS = "confirmation_bias"  # Only saw supporting evidence
    LOSS_AVERSION = "loss_aversion"  # Risk-averse when should be aggressive
    OVERTRADING = "overtrading"  # Acted when should have waited
    UNDERTRADING = "undertrading"  # Waited when should have acted


class ReasoningStrength(str, Enum):
    """Types of reasoning strengths."""
    GOOD_SIGNAL_DETECTION = "good_signal_detection"
    CORRECT_CONFIDENCE = "correct_confidence"
    PROPER_RISK_SIZING = "proper_risk_sizing"
    TIMELY_ENTRY = "timely_entry"
    TIMELY_EXIT = "timely_exit"
    PATTERN_RECOGNITION = "pattern_recognition"
    CONTRARIAN_THINKING = "contrarian_thinking"


@dataclass
class ReasoningAnalysis:
    """Analysis of reasoning quality for a single trade."""
    trade_id: str
    timestamp: datetime

    # The original reasoning
    original_reasoning: str
    stated_confidence: float
    key_factors_stated: List[str]

    # What actually happened
    outcome_correct: Optional[bool]
    actual_vs_expected: str  # What differed from expectation

    # Quality assessment
    confidence_calibration: float  # How well confidence matched outcome
    information_usage_score: float  # Did we use available info well?
    timing_score: float  # Did we act at the right time?

    # Identified flaws
    flaws: List[ReasoningFlaw]
    flaw_explanations: Dict[str, str]

    # Identified strengths
    strengths: List[ReasoningStrength]
    strength_explanations: Dict[str, str]

    # Learning
    lesson_learned: str
    what_to_do_differently: str

    # Meta-analysis from LLM
    llm_self_critique: Optional[str] = None

    def to_dict(self) -> Dict:
        return {
            **asdict(self),
            'timestamp': self.timestamp.isoformat(),
            'flaws': [f.value for f in self.flaws],
            'strengths': [s.value for s in self.strengths],
        }


@dataclass
class ReasoningRule:
    """A rule about how to reason about trading decisions."""
    rule_id: str
    description: str
    category: str  # 'signal_detection', 'confidence', 'timing', 'risk'

    # When this rule applies
    conditions: Dict[str, Any]

    # What to do
    action: str  # The instruction for future reasoning

    # Evidence
    supporting_trades: List[str]
    contradicting_trades: List[str]
    confidence: float  # How confident we are in this rule

    # Meta
    created_at: datetime
    updated_at: datetime
    version: int

    def to_dict(self) -> Dict:
        return {
            **asdict(self),
            'created_at': self.created_at.isoformat(),
            'updated_at': self.updated_at.isoformat(),
        }


@dataclass
class CalibrationStats:
    """Tracks confidence calibration over time."""
    total_predictions: int = 0

    # Bucketed by confidence level
    confidence_buckets: Dict[str, Dict] = field(default_factory=lambda: {
        '0.5-0.6': {'predictions': 0, 'correct': 0},
        '0.6-0.7': {'predictions': 0, 'correct': 0},
        '0.7-0.8': {'predictions': 0, 'correct': 0},
        '0.8-0.9': {'predictions': 0, 'correct': 0},
        '0.9-1.0': {'predictions': 0, 'correct': 0},
    })

    # By sport
    sport_calibration: Dict[str, Dict] = field(default_factory=dict)

    # By news type
    news_type_calibration: Dict[str, Dict] = field(default_factory=dict)

    def get_bucket(self, confidence: float) -> str:
        if confidence < 0.6:
            return '0.5-0.6'
        elif confidence < 0.7:
            return '0.6-0.7'
        elif confidence < 0.8:
            return '0.7-0.8'
        elif confidence < 0.9:
            return '0.8-0.9'
        else:
            return '0.9-1.0'

    def add_prediction(self, confidence: float, was_correct: bool, sport: str = None, news_type: str = None):
        self.total_predictions += 1

        bucket = self.get_bucket(confidence)
        self.confidence_buckets[bucket]['predictions'] += 1
        if was_correct:
            self.confidence_buckets[bucket]['correct'] += 1

        if sport:
            if sport not in self.sport_calibration:
                self.sport_calibration[sport] = {'predictions': 0, 'correct': 0, 'avg_confidence': 0}
            self.sport_calibration[sport]['predictions'] += 1
            if was_correct:
                self.sport_calibration[sport]['correct'] += 1

        if news_type:
            if news_type not in self.news_type_calibration:
                self.news_type_calibration[news_type] = {'predictions': 0, 'correct': 0}
            self.news_type_calibration[news_type]['predictions'] += 1
            if was_correct:
                self.news_type_calibration[news_type]['correct'] += 1

    def get_calibration_report(self) -> str:
        lines = ["=== CONFIDENCE CALIBRATION ==="]

        for bucket, stats in self.confidence_buckets.items():
            if stats['predictions'] > 0:
                actual_rate = stats['correct'] / stats['predictions']
                expected_midpoint = (float(bucket.split('-')[0]) + float(bucket.split('-')[1])) / 2
                diff = actual_rate - expected_midpoint

                status = ""
                if abs(diff) < 0.1:
                    status = "✓ Well calibrated"
                elif diff > 0.1:
                    status = "↑ Underconfident (could be more aggressive)"
                else:
                    status = "↓ Overconfident (should be more cautious)"

                lines.append(
                    f"  {bucket}: {stats['correct']}/{stats['predictions']} = "
                    f"{actual_rate*100:.0f}% actual vs {expected_midpoint*100:.0f}% expected | {status}"
                )

        return "\n".join(lines)


class ReasoningEvolver:
    """
    Evolves the LLM's reasoning process based on outcome analysis.

    This is meta-learning: the LLM learns how to think better, not just what to think.
    """

    def __init__(
        self,
        storage_path: str = "reasoning_evolution.json",
        model: str = "claude-sonnet-4-20250514",
    ):
        self.storage_path = Path(storage_path)
        self.model = model
        self.client = anthropic.Anthropic()

        # Stored analyses
        self.analyses: Dict[str, ReasoningAnalysis] = {}

        # Evolved rules
        self.rules: Dict[str, ReasoningRule] = {}

        # Calibration tracking
        self.calibration = CalibrationStats()

        # Flaw frequency tracking
        self.flaw_counts: Dict[str, int] = {f.value: 0 for f in ReasoningFlaw}

        # Strength frequency tracking
        self.strength_counts: Dict[str, int] = {s.value: 0 for s in ReasoningStrength}

        self._load()
        self._init_default_rules()

    def _load(self):
        """Load from disk."""
        if not self.storage_path.exists():
            return

        try:
            with open(self.storage_path) as f:
                data = json.load(f)

            for analysis_data in data.get('analyses', []):
                analysis_data['timestamp'] = datetime.fromisoformat(analysis_data['timestamp'])
                analysis_data['flaws'] = [ReasoningFlaw(f) for f in analysis_data.get('flaws', [])]
                analysis_data['strengths'] = [ReasoningStrength(s) for s in analysis_data.get('strengths', [])]
                analysis = ReasoningAnalysis(**analysis_data)
                self.analyses[analysis.trade_id] = analysis

            for rule_data in data.get('rules', []):
                rule_data['created_at'] = datetime.fromisoformat(rule_data['created_at'])
                rule_data['updated_at'] = datetime.fromisoformat(rule_data['updated_at'])
                rule = ReasoningRule(**rule_data)
                self.rules[rule.rule_id] = rule

            self.flaw_counts = data.get('flaw_counts', self.flaw_counts)
            self.strength_counts = data.get('strength_counts', self.strength_counts)

            calibration_data = data.get('calibration', {})
            if calibration_data:
                self.calibration.total_predictions = calibration_data.get('total_predictions', 0)
                self.calibration.confidence_buckets = calibration_data.get('confidence_buckets', self.calibration.confidence_buckets)
                self.calibration.sport_calibration = calibration_data.get('sport_calibration', {})
                self.calibration.news_type_calibration = calibration_data.get('news_type_calibration', {})

            print(f"[ReasoningEvolver] Loaded {len(self.analyses)} analyses, {len(self.rules)} rules")

        except Exception as e:
            print(f"[ReasoningEvolver] Error loading: {e}")

    def _save(self):
        """Save to disk."""
        data = {
            'analyses': [a.to_dict() for a in self.analyses.values()],
            'rules': [r.to_dict() for r in self.rules.values()],
            'flaw_counts': self.flaw_counts,
            'strength_counts': self.strength_counts,
            'calibration': {
                'total_predictions': self.calibration.total_predictions,
                'confidence_buckets': self.calibration.confidence_buckets,
                'sport_calibration': self.calibration.sport_calibration,
                'news_type_calibration': self.calibration.news_type_calibration,
            },
        }

        with open(self.storage_path, 'w') as f:
            json.dump(data, f, indent=2)

    def _init_default_rules(self):
        """Initialize with default reasoning rules."""
        if self.rules:
            return

        default_rules = [
            ReasoningRule(
                rule_id="rule_confidence_injury_critical",
                description="For CRITICAL injury news (star player OUT), high confidence is warranted if acting within 10 minutes",
                category="confidence",
                conditions={'news_type': 'injury', 'impact': 'critical', 'minutes_since_news': '<10'},
                action="Set confidence 0.75-0.85 for CRITICAL injury news on star players. The market takes ~5-10 minutes to fully price in major news.",
                supporting_trades=[],
                contradicting_trades=[],
                confidence=0.7,
                created_at=datetime.now(timezone.utc),
                updated_at=datetime.now(timezone.utc),
                version=1,
            ),
            ReasoningRule(
                rule_id="rule_avoid_stale_news",
                description="Avoid trading on news older than 15 minutes",
                category="timing",
                conditions={'minutes_since_news': '>15'},
                action="If news is >15 minutes old, assume market has priced it in. Reduce confidence by 50% or skip the trade.",
                supporting_trades=[],
                contradicting_trades=[],
                confidence=0.8,
                created_at=datetime.now(timezone.utc),
                updated_at=datetime.now(timezone.utc),
                version=1,
            ),
            ReasoningRule(
                rule_id="rule_spread_threshold",
                description="Wide spreads indicate uncertainty - be more cautious",
                category="risk",
                conditions={'spread': '>10'},
                action="When spread is >10 cents, the market is uncertain. Reduce position size and confidence by 20%.",
                supporting_trades=[],
                contradicting_trades=[],
                confidence=0.7,
                created_at=datetime.now(timezone.utc),
                updated_at=datetime.now(timezone.utc),
                version=1,
            ),
            ReasoningRule(
                rule_id="rule_contrarian_when_oversold",
                description="Consider contrarian positions when market overreacts",
                category="signal_detection",
                conditions={'price_move': '>20', 'minutes_since_news': '<5'},
                action="When price moves >20 cents within 5 minutes of news, the market may be overreacting. Consider if a partial reversal is likely.",
                supporting_trades=[],
                contradicting_trades=[],
                confidence=0.5,
                created_at=datetime.now(timezone.utc),
                updated_at=datetime.now(timezone.utc),
                version=1,
            ),
        ]

        for rule in default_rules:
            self.rules[rule.rule_id] = rule

        self._save()

    def analyze_trade_reasoning(
        self,
        trade_id: str,
        original_reasoning: str,
        stated_confidence: float,
        key_factors: List[str],
        outcome_correct: bool,
        actual_outcome: str,
        available_info: Dict[str, Any],
        sport: str = None,
        news_type: str = None,
    ) -> ReasoningAnalysis:
        """
        Analyze the quality of reasoning for a completed trade.

        This is where the LLM reflects on its own thinking.
        """
        # Update calibration
        self.calibration.add_prediction(stated_confidence, outcome_correct, sport, news_type)

        # Calculate confidence calibration score
        # Perfect calibration: 70% confidence should be right 70% of the time
        calibration_score = 1.0 - abs(stated_confidence - (1.0 if outcome_correct else 0.0))

        # Have the LLM analyze its own reasoning
        analysis = self._llm_self_analyze(
            original_reasoning=original_reasoning,
            stated_confidence=stated_confidence,
            key_factors=key_factors,
            outcome_correct=outcome_correct,
            actual_outcome=actual_outcome,
            available_info=available_info,
        )

        # Create the analysis record
        reasoning_analysis = ReasoningAnalysis(
            trade_id=trade_id,
            timestamp=datetime.now(timezone.utc),
            original_reasoning=original_reasoning,
            stated_confidence=stated_confidence,
            key_factors_stated=key_factors,
            outcome_correct=outcome_correct,
            actual_vs_expected=actual_outcome,
            confidence_calibration=calibration_score,
            information_usage_score=analysis.get('info_score', 0.5),
            timing_score=analysis.get('timing_score', 0.5),
            flaws=analysis.get('flaws', []),
            flaw_explanations=analysis.get('flaw_explanations', {}),
            strengths=analysis.get('strengths', []),
            strength_explanations=analysis.get('strength_explanations', {}),
            lesson_learned=analysis.get('lesson', ''),
            what_to_do_differently=analysis.get('improvement', ''),
            llm_self_critique=analysis.get('self_critique', ''),
        )

        # Update flaw/strength counts
        for flaw in reasoning_analysis.flaws:
            self.flaw_counts[flaw.value] = self.flaw_counts.get(flaw.value, 0) + 1

        for strength in reasoning_analysis.strengths:
            self.strength_counts[strength.value] = self.strength_counts.get(strength.value, 0) + 1

        # Store and save
        self.analyses[trade_id] = reasoning_analysis
        self._save()

        return reasoning_analysis

    def _llm_self_analyze(
        self,
        original_reasoning: str,
        stated_confidence: float,
        key_factors: List[str],
        outcome_correct: bool,
        actual_outcome: str,
        available_info: Dict[str, Any],
    ) -> Dict:
        """Have the LLM analyze its own reasoning."""
        prompt = f"""You are analyzing your past trading decision to learn from it.

=== YOUR ORIGINAL REASONING ===
{original_reasoning}

Stated confidence: {stated_confidence:.0%}
Key factors you identified: {', '.join(key_factors)}

=== WHAT ACTUALLY HAPPENED ===
Outcome: {'CORRECT' if outcome_correct else 'INCORRECT'}
{actual_outcome}

=== AVAILABLE INFORMATION AT THE TIME ===
{json.dumps(available_info, indent=2)}

=== ANALYZE YOUR REASONING ===

1. FLAWS - What reasoning mistakes did you make? Choose from:
   - overconfidence: Were you too confident given the uncertainty?
   - underconfidence: Were you not confident enough given the evidence?
   - missed_signal: Did you miss important information?
   - false_signal: Did you weight irrelevant information too highly?
   - recency_bias: Did you over-weight recent events?
   - anchoring: Did you stick too closely to an initial estimate?
   - confirmation_bias: Did you only see evidence that supported your view?
   - loss_aversion: Were you too risk-averse?
   - overtrading: Should you have waited?
   - undertrading: Should you have acted sooner or bigger?

2. STRENGTHS - What did you do well? Choose from:
   - good_signal_detection: Correctly identified important info
   - correct_confidence: Confidence matched reality
   - proper_risk_sizing: Position size was appropriate
   - timely_entry: Entered at the right time
   - timely_exit: Exited at the right time
   - pattern_recognition: Recognized a useful pattern
   - contrarian_thinking: Correctly went against the crowd

3. LESSON - What is the key takeaway?

4. IMPROVEMENT - How should you reason differently next time?

Format your response as JSON:
{{
  "flaws": ["flaw1", "flaw2"],
  "flaw_explanations": {{"flaw1": "explanation..."}},
  "strengths": ["strength1"],
  "strength_explanations": {{"strength1": "explanation..."}},
  "info_score": 0.0-1.0,
  "timing_score": 0.0-1.0,
  "lesson": "The key lesson...",
  "improvement": "Next time I should...",
  "self_critique": "Overall assessment of my reasoning..."
}}"""

        try:
            response = self.client.messages.create(
                model=self.model,
                max_tokens=2000,
                messages=[{"role": "user", "content": prompt}],
            )

            # Parse JSON response
            text = response.content[0].text

            # Find JSON in response
            start = text.find('{')
            end = text.rfind('}') + 1
            if start != -1 and end > start:
                data = json.loads(text[start:end])

                # Convert string flaws to enums
                flaw_strs = data.get('flaws', [])
                data['flaws'] = []
                for f in flaw_strs:
                    try:
                        data['flaws'].append(ReasoningFlaw(f))
                    except ValueError:
                        pass

                strength_strs = data.get('strengths', [])
                data['strengths'] = []
                for s in strength_strs:
                    try:
                        data['strengths'].append(ReasoningStrength(s))
                    except ValueError:
                        pass

                return data

        except Exception as e:
            print(f"[ReasoningEvolver] Error in self-analysis: {e}")

        return {
            'flaws': [],
            'strengths': [],
            'info_score': 0.5,
            'timing_score': 0.5,
            'lesson': 'Unable to analyze',
            'improvement': '',
            'self_critique': '',
        }

    def evolve_rules(self) -> List[ReasoningRule]:
        """
        Evolve reasoning rules based on accumulated analyses.

        This is where we update HOW to think based on what worked.
        """
        if len(self.analyses) < 10:
            print("[ReasoningEvolver] Need at least 10 trades to evolve rules")
            return []

        # Gather analysis data
        recent_analyses = list(self.analyses.values())[-50:]  # Last 50

        # Build context for LLM
        flaw_summary = ", ".join(
            f"{k}: {v}" for k, v in sorted(self.flaw_counts.items(), key=lambda x: -x[1])[:5]
        )

        strength_summary = ", ".join(
            f"{k}: {v}" for k, v in sorted(self.strength_counts.items(), key=lambda x: -x[1])[:5]
        )

        lessons = [a.lesson_learned for a in recent_analyses if a.lesson_learned][-10:]

        prompt = f"""You are evolving your own reasoning rules based on what you've learned.

=== CURRENT REASONING RULES ===
{json.dumps([r.to_dict() for r in self.rules.values()], indent=2)}

=== ANALYSIS SUMMARY ===
Total trades analyzed: {len(self.analyses)}
Most common flaws: {flaw_summary}
Most common strengths: {strength_summary}

{self.calibration.get_calibration_report()}

=== RECENT LESSONS ===
{chr(10).join(f"- {l}" for l in lessons)}

=== YOUR TASK ===
Based on this data, propose updates to your reasoning rules:

1. MODIFY existing rules that aren't working well
2. ADD new rules based on patterns you've discovered
3. REMOVE rules that are contradicted by evidence

For each rule change, provide:
- rule_id: A unique identifier
- description: What this rule is about
- category: 'signal_detection', 'confidence', 'timing', or 'risk'
- conditions: When this rule applies
- action: What to do when the rule applies
- confidence: How confident you are in this rule (0-1)

Format as JSON array:
[
  {{
    "operation": "modify" | "add" | "remove",
    "rule_id": "...",
    "description": "...",
    "category": "...",
    "conditions": {{}},
    "action": "...",
    "confidence": 0.7
  }}
]"""

        try:
            response = self.client.messages.create(
                model=self.model,
                max_tokens=4000,
                thinking={
                    'type': 'enabled',
                    'budget_tokens': 5000,
                },
                messages=[{"role": "user", "content": prompt}],
            )

            # Parse response
            text = ""
            for block in response.content:
                if block.type == "text":
                    text = block.text
                    break

            # Find JSON array
            start = text.find('[')
            end = text.rfind(']') + 1
            if start != -1 and end > start:
                changes = json.loads(text[start:end])

                new_rules = []
                for change in changes:
                    op = change.get('operation', 'add')
                    rule_id = change.get('rule_id')

                    if op == 'remove' and rule_id in self.rules:
                        del self.rules[rule_id]
                        print(f"[ReasoningEvolver] Removed rule: {rule_id}")

                    elif op in ['add', 'modify']:
                        rule = ReasoningRule(
                            rule_id=rule_id or f"rule_{hashlib.md5(str(change).encode()).hexdigest()[:8]}",
                            description=change.get('description', ''),
                            category=change.get('category', 'signal_detection'),
                            conditions=change.get('conditions', {}),
                            action=change.get('action', ''),
                            supporting_trades=[],
                            contradicting_trades=[],
                            confidence=change.get('confidence', 0.5),
                            created_at=datetime.now(timezone.utc),
                            updated_at=datetime.now(timezone.utc),
                            version=1,
                        )

                        self.rules[rule.rule_id] = rule
                        new_rules.append(rule)
                        print(f"[ReasoningEvolver] {op.title()} rule: {rule.rule_id}")

                self._save()
                return new_rules

        except Exception as e:
            print(f"[ReasoningEvolver] Error evolving rules: {e}")

        return []

    def get_reasoning_guidance(self, context: Dict[str, Any]) -> str:
        """
        Get reasoning guidance for a new decision based on learned rules.

        This is what the LLM uses to reason better.
        """
        lines = ["=== REASONING GUIDANCE (from past experience) ==="]

        # Applicable rules
        applicable = []
        for rule in self.rules.values():
            # Simple condition matching (could be more sophisticated)
            applies = True
            for key, value in rule.conditions.items():
                if key in context:
                    if isinstance(value, str) and value.startswith('<'):
                        threshold = float(value[1:])
                        if context[key] >= threshold:
                            applies = False
                    elif isinstance(value, str) and value.startswith('>'):
                        threshold = float(value[1:])
                        if context[key] <= threshold:
                            applies = False
                    elif context[key] != value:
                        applies = False

            if applies:
                applicable.append(rule)

        if applicable:
            lines.append("\nAPPLICABLE RULES:")
            for rule in sorted(applicable, key=lambda r: -r.confidence):
                lines.append(f"\n  [{rule.confidence:.0%} confidence] {rule.description}")
                lines.append(f"    Action: {rule.action}")

        # Calibration warnings
        lines.append("\n" + self.calibration.get_calibration_report())

        # Common mistakes to avoid
        top_flaws = sorted(self.flaw_counts.items(), key=lambda x: -x[1])[:3]
        if top_flaws and top_flaws[0][1] > 0:
            lines.append("\nCOMMON MISTAKES TO AVOID:")
            for flaw, count in top_flaws:
                lines.append(f"  - {flaw} ({count} occurrences)")

        return "\n".join(lines)

    def get_meta_analysis(self) -> str:
        """Get a meta-analysis of reasoning patterns for the CodeEvolver."""
        lines = [
            "=== META-ANALYSIS: REASONING QUALITY ===",
            f"\nTotal trades analyzed: {len(self.analyses)}",
            f"Total reasoning rules: {len(self.rules)}",
        ]

        # Flaw analysis
        lines.append("\n--- FLAW FREQUENCY ---")
        for flaw, count in sorted(self.flaw_counts.items(), key=lambda x: -x[1]):
            if count > 0:
                lines.append(f"  {flaw}: {count}")

        # Strength analysis
        lines.append("\n--- STRENGTH FREQUENCY ---")
        for strength, count in sorted(self.strength_counts.items(), key=lambda x: -x[1]):
            if count > 0:
                lines.append(f"  {strength}: {count}")

        # Calibration
        lines.append("\n--- CONFIDENCE CALIBRATION ---")
        lines.append(self.calibration.get_calibration_report())

        # Rule effectiveness
        lines.append("\n--- RULE CONFIDENCE ---")
        for rule in sorted(self.rules.values(), key=lambda r: -r.confidence):
            evidence = len(rule.supporting_trades) + len(rule.contradicting_trades)
            lines.append(f"  [{rule.confidence:.0%}] {rule.description} ({evidence} evidence)")

        # Recent lessons
        recent = list(self.analyses.values())[-10:]
        if recent:
            lines.append("\n--- RECENT LESSONS ---")
            for a in recent:
                if a.lesson_learned:
                    lines.append(f"  - {a.lesson_learned[:100]}")

        return "\n".join(lines)


# Singleton
_reasoning_evolver: Optional[ReasoningEvolver] = None

def get_reasoning_evolver(storage_path: str = None) -> ReasoningEvolver:
    """Get or create reasoning evolver singleton."""
    global _reasoning_evolver
    if _reasoning_evolver is None:
        _reasoning_evolver = ReasoningEvolver(storage_path or "reasoning_evolution.json")
    return _reasoning_evolver
