"""
Common types used across the autonomous trading system.
"""
from datetime import datetime, timezone
from typing import Dict, List, Optional
from dataclasses import dataclass, field, asdict
from enum import Enum


class NewsType(str, Enum):
    """Types of news events we track."""
    INJURY = "injury"
    LINEUP = "lineup"
    WEATHER = "weather"
    SUSPENSION = "suspension"
    TRADE = "trade"
    REST = "rest"
    COVID = "covid"
    GENERAL = "general"
    OTHER = "other"


class ImpactLevel(str, Enum):
    """How much this news might affect the market."""
    CRITICAL = "critical"  # Star player out, major weather
    HIGH = "high"  # Starter out, significant news
    MEDIUM = "medium"  # Rotation player, minor news
    LOW = "low"  # Depth player, rumor
    UNKNOWN = "unknown"


@dataclass
class NewsEvent:
    """A structured news event that could affect markets."""
    # Core info
    event_id: str
    source: str  # 'nitter', 'reddit', 'espn_rss'
    news_type: NewsType
    impact: ImpactLevel

    # Content
    headline: str
    raw_text: str = ""

    # Who's affected
    sport: str = ""  # 'NBA', 'NFL', etc.
    teams: List[str] = field(default_factory=list)
    players: List[str] = field(default_factory=list)

    # Timing
    detected_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    game_time: Optional[datetime] = None

    # Status tracking
    processed: bool = False
    matched_markets: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict:
        return {
            **asdict(self),
            'detected_at': self.detected_at.isoformat(),
            'game_time': self.game_time.isoformat() if self.game_time else None,
            'news_type': self.news_type.value,
            'impact': self.impact.value,
        }

    def to_prompt_string(self) -> str:
        """Format for LLM consumption."""
        lines = [
            f"[{self.impact.value.upper()}] {self.news_type.value.upper()}: {self.headline}",
            f"Sport: {self.sport} | Teams: {', '.join(self.teams)}",
        ]
        if self.players:
            lines.append(f"Players: {', '.join(self.players)}")
        if self.game_time:
            mins_until = (self.game_time - datetime.now(timezone.utc)).total_seconds() / 60
            lines.append(f"Game in: {mins_until:.0f} minutes")
        lines.append(f"Source: {self.source} | Detected: {self.detected_at.strftime('%H:%M:%S')}")
        return "\n".join(lines)
