"""
24/7 News Monitor for Sports Events.

Polls multiple sources for news that could affect pre-game markets:
- ESPN API (injuries, game status, headlines)
- Rotowire (detailed injury reports)
- Twitter/X (beat reporters - future)

Parses raw news into structured events that can be matched to markets.
"""
import os
import re
import json
import time
import threading
import requests
import anthropic
from datetime import datetime, timezone, timedelta
from typing import Dict, List, Optional, Tuple, Any, Callable
from dataclasses import dataclass, field, asdict
from queue import Queue, Empty
from enum import Enum
from pathlib import Path

from .teams import get_team_normalizer


class NewsType(str, Enum):
    """Types of news events we track."""
    INJURY = "injury"
    LINEUP = "lineup"
    WEATHER = "weather"
    SUSPENSION = "suspension"
    TRADE = "trade"  # Player traded
    REST = "rest"  # Load management
    COVID = "covid"
    GENERAL = "general"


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
    source: str  # 'espn', 'rotowire', 'twitter'
    news_type: NewsType
    impact: ImpactLevel

    # Content
    headline: str
    raw_text: str

    # Who's affected
    sport: str  # 'NBA', 'NFL', etc.
    teams: List[str]  # Team abbreviations
    players: List[str]  # Player names

    # Timing
    detected_at: datetime
    game_time: Optional[datetime] = None  # When the affected game starts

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


class ESPNNewsSource:
    """Fetch news from ESPN API."""

    ENDPOINTS = {
        'NBA': {
            'scoreboard': 'https://site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard',
            'news': 'https://site.api.espn.com/apis/site/v2/sports/basketball/nba/news',
            'injuries': 'https://site.api.espn.com/apis/site/v2/sports/basketball/nba/injuries',
        },
        'NFL': {
            'scoreboard': 'https://site.api.espn.com/apis/site/v2/sports/football/nfl/scoreboard',
            'news': 'https://site.api.espn.com/apis/site/v2/sports/football/nfl/news',
            'injuries': 'https://site.api.espn.com/apis/site/v2/sports/football/nfl/injuries',
        },
        'NHL': {
            'scoreboard': 'https://site.api.espn.com/apis/site/v2/sports/hockey/nhl/scoreboard',
            'news': 'https://site.api.espn.com/apis/site/v2/sports/hockey/nhl/news',
        },
        'MLB': {
            'scoreboard': 'https://site.api.espn.com/apis/site/v2/sports/baseball/mlb/scoreboard',
            'news': 'https://site.api.espn.com/apis/site/v2/sports/baseball/mlb/news',
        },
    }

    # Known star players by team (for impact assessment)
    STAR_PLAYERS = {
        'NBA': {
            'LAL': ['LeBron James', 'Anthony Davis'],
            'MIL': ['Giannis Antetokounmpo', 'Damian Lillard'],
            'BOS': ['Jayson Tatum', 'Jaylen Brown'],
            'DEN': ['Nikola Jokic', 'Jamal Murray'],
            'PHX': ['Kevin Durant', 'Devin Booker'],
            'DAL': ['Luka Doncic', 'Kyrie Irving'],
            'PHI': ['Joel Embiid', 'Tyrese Maxey'],
            'MIA': ['Jimmy Butler', 'Bam Adebayo'],
            'NYK': ['Jalen Brunson', 'Julius Randle'],
            'CLE': ['Donovan Mitchell', 'Darius Garland'],
            'GS': ['Stephen Curry', 'Draymond Green'],
            'LAC': ['Kawhi Leonard', 'Paul George'],
            'MIN': ['Anthony Edwards', 'Karl-Anthony Towns'],
            'OKC': ['Shai Gilgeous-Alexander', 'Chet Holmgren'],
            'SAC': ['De\'Aaron Fox', 'Domantas Sabonis'],
        },
        'NFL': {
            'KC': ['Patrick Mahomes', 'Travis Kelce'],
            'SF': ['Brock Purdy', 'Christian McCaffrey'],
            'DAL': ['Dak Prescott', 'CeeDee Lamb'],
            'PHI': ['Jalen Hurts', 'A.J. Brown'],
            'BUF': ['Josh Allen', 'Stefon Diggs'],
            'MIA': ['Tua Tagovailoa', 'Tyreek Hill'],
            'BAL': ['Lamar Jackson', 'Mark Andrews'],
            'CIN': ['Joe Burrow', 'Ja\'Marr Chase'],
        },
    }

    def __init__(self):
        self._cache: Dict[str, Tuple[datetime, Any]] = {}
        self._cache_ttl = timedelta(seconds=30)  # Short TTL for news
        self._seen_headlines: set = set()  # Track what we've seen
        self.team_normalizer = get_team_normalizer()  # For extracting teams from text
        
        # LLM client for team extraction (use Haiku for speed/cost)
        api_key = os.environ.get('ANTHROPIC_API_KEY')
        self.llm_client = anthropic.Anthropic(api_key=api_key) if api_key else None
        
        # Track ESPN data freshness for debugging
        self._espn_timestamps: Dict[str, datetime] = {}  # event_id -> published_at
        
        # INCREMENTAL: Track last seen timestamp per source (for incremental fetching)
        # Format: {source_type: {item_id: last_seen_timestamp}}
        self._last_seen_timestamps: Dict[str, Dict[str, datetime]] = {
            'injuries': {},
            'news': {},
            'updates': {},
        }
        
        # Persist last seen state
        self._state_file = Path('data/espn_last_seen.json')
        self._load_espn_last_seen_state()
    
    def _load_espn_last_seen_state(self):
        """Load last seen timestamps from disk."""
        if self._state_file.exists():
            try:
                with open(self._state_file, 'r') as f:
                    data = json.load(f)
                    for source_type in ['injuries', 'news', 'updates']:
                        if source_type in data:
                            self._last_seen_timestamps[source_type] = {
                                item_id: datetime.fromisoformat(timestamp)
                                for item_id, timestamp in data[source_type].items()
                            }
            except Exception as e:
                print(f"[ESPN] Error loading last seen state: {e}")
    
    def _save_espn_last_seen_state(self):
        """Save last seen timestamps to disk."""
        try:
            # Ensure directory exists
            self._state_file.parent.mkdir(parents=True, exist_ok=True)
            
            # Convert to JSON-serializable format
            data = {}
            for source_type in ['injuries', 'news', 'updates']:
                data[source_type] = {
                    item_id: timestamp.isoformat()
                    for item_id, timestamp in self._last_seen_timestamps[source_type].items()
                }
            
            with open(self._state_file, 'w') as f:
                json.dump(data, f, indent=2)
        except Exception as e:
            print(f"[ESPN] Error saving last seen state: {e}")

    def _fetch(self, url: str, use_cache: bool = True) -> Optional[Dict]:
        """Fetch URL with optional caching."""
        if use_cache and url in self._cache:
            cached_time, data = self._cache[url]
            if datetime.now(timezone.utc) - cached_time < self._cache_ttl:
                return data

        try:
            resp = requests.get(url, timeout=10)
            resp.raise_for_status()
            data = resp.json()
            self._cache[url] = (datetime.now(timezone.utc), data)
            return data
        except Exception as e:
            print(f"[ESPN] Error fetching {url}: {e}")
            return None

    def get_injuries(self, sport: str, limit: int = 10) -> List[NewsEvent]:
        """Get injury reports for a sport.
        
        Args:
            sport: Sport type
            limit: Maximum number of injuries to process (default: 10, optimized for frequent polling)
        """
        events = []
        endpoints = self.ENDPOINTS.get(sport, {})

        if 'injuries' not in endpoints:
            return events

        data = self._fetch(endpoints['injuries'], use_cache=False)
        if not data:
            return events

        # Process injuries, but limit total number processed
        total_processed = 0
        for team_data in data.get('injuries', []):
            if total_processed >= limit:
                break
                
            team_name = team_data.get('team', {}).get('abbreviation', 'UNK')
            team_display_name = team_data.get('team', {}).get('displayName', '')

            for injury in team_data.get('injuries', []):
                if total_processed >= limit:
                    break
                player = injury.get('athlete', {}).get('displayName', 'Unknown')
                status = injury.get('status', 'unknown')
                details = injury.get('details', {})
                injury_type = details.get('type', 'unknown')
                
                # Extract timestamp from injury data (if available)
                published_at = None
                date_str = injury.get('date', '') or details.get('date', '')
                if date_str:
                    try:
                        published_at = datetime.fromisoformat(date_str.replace('Z', '+00:00'))
                    except:
                        pass

                # If team abbreviation is missing, use LLM to extract from context
                if team_name == 'UNK':
                    team_name = self._extract_team_with_llm(
                        sport=sport,
                        player=player,
                        team_display_name=team_display_name,
                        status=status,
                        injury_type=injury_type,
                    )

                # Create unique ID
                event_id = f"espn_injury_{sport}_{team_name}_{player}_{status}".replace(' ', '_')
                
                # INCREMENTAL: Check if we've already seen this exact injury
                if event_id in self._seen_headlines:
                    continue
                
                # INCREMENTAL: Check last seen timestamp for this injury
                last_seen = self._last_seen_timestamps['injuries'].get(event_id)
                if last_seen and published_at and published_at <= last_seen:
                    continue  # Already processed this exact injury
                
                # Check if injury is old (more than 5 minutes old)
                now = datetime.now(timezone.utc)
                if published_at:
                    age_seconds = (now - published_at).total_seconds()
                    age_minutes = age_seconds / 60
                    # Skip if older than 5 minutes
                    if age_seconds > 300:  # 5 minutes = 300 seconds
                        print(f"[ESPN] Skipping old injury (age: {age_minutes:.1f}min): {player} ({team_name}) - {status}")
                        continue
                    # Log timestamp for debugging (only process if within 5 minutes)
                    self._espn_timestamps[event_id] = published_at
                    print(f"[ESPN] NEW injury age: {age_minutes:.1f}min - {player} ({team_name}) - {status}")
                else:
                    # If no timestamp, skip it (can't verify freshness)
                    print(f"[ESPN] Skipping injury without timestamp: {player} ({team_name}) - {status}")
                    continue

                # Mark as seen
                self._seen_headlines.add(event_id)
                # Update last seen timestamp
                if published_at:
                    self._last_seen_timestamps['injuries'][event_id] = published_at
                    self._save_espn_last_seen_state()

                # Assess impact
                impact = self._assess_player_impact(sport, team_name, player, status)

                headline = f"{player} ({team_name}) - {status}"
                if injury_type and injury_type != 'unknown':
                    headline += f" ({injury_type})"

                events.append(NewsEvent(
                    event_id=event_id,
                    source='espn',
                    news_type=NewsType.INJURY,
                    impact=impact,
                    headline=headline,
                    raw_text=json.dumps(injury),
                    sport=sport,
                    teams=[team_name],
                    players=[player],
                    detected_at=datetime.now(timezone.utc),
                ))
                total_processed += 1

        return events

    def get_news(self, sport: str, limit: int = 1) -> List[NewsEvent]:
        """Get recent news headlines.
        
        Args:
            sport: Sport type
            limit: Maximum number of articles to process (default: 1, optimized for frequent polling)
        """
        events = []
        endpoints = self.ENDPOINTS.get(sport, {})

        if 'news' not in endpoints:
            return events

        data = self._fetch(endpoints['news'], use_cache=False)
        if not data:
            return events

        # Process only most recent article (limit=1 for frequent polling)
        for article in data.get('articles', [])[:limit]:
            headline = article.get('headline', '')
            description = article.get('description', '')
            
            # Extract published timestamp from ESPN API
            published_at = None
            published_str = article.get('published', '') or article.get('publishedAt', '')
            if published_str:
                try:
                    # ESPN uses ISO format: "2024-01-15T10:30:00Z"
                    published_at = datetime.fromisoformat(published_str.replace('Z', '+00:00'))
                except:
                    pass
            
            # Check if article is old (more than 5 minutes old)
            now = datetime.now(timezone.utc)
            if published_at:
                age_seconds = (now - published_at).total_seconds()
                age_minutes = age_seconds / 60
                # Skip if older than 5 minutes
                if age_seconds > 300:  # 5 minutes = 300 seconds
                    print(f"[ESPN] Skipping old news article (age: {age_minutes:.1f}min): {headline[:60]}...")
                    continue
                # Log timestamp for debugging (only process if within 1 minute)
                event_id = f"espn_news_{hash(headline) % 1000000}"
                self._espn_timestamps[event_id] = published_at
                print(f"[ESPN] Article age: {age_minutes:.1f}min - {headline[:60]}...")
            else:
                # If no timestamp, skip it (can't verify freshness)
                print(f"[ESPN] Skipping article without timestamp: {headline[:60]}...")
                continue

            # INCREMENTAL: Skip if seen
            if headline in self._seen_headlines:
                continue
            
            # INCREMENTAL: Check last seen timestamp for this article
            last_seen = self._last_seen_timestamps['news'].get(headline)
            if last_seen and published_at and published_at <= last_seen:
                continue  # Already processed this exact article
            
            # Mark as seen
            self._seen_headlines.add(headline)
            # Update last seen timestamp
            if published_at:
                self._last_seen_timestamps['news'][headline] = published_at
                self._save_espn_last_seen_state()

            # Parse teams and players from headline
            teams, players = self._extract_entities(sport, headline + ' ' + description)

            # If trade news and no teams found, use LLM extraction
            text_lower = (headline + ' ' + description).lower()
            is_trade = any(w in text_lower for w in ['trade', 'traded', 'acquired', 'deal'])
            if is_trade and not teams and self.llm_client:
                teams = self._extract_teams_from_trade_llm(headline, description, sport)

            # Determine news type from content
            news_type, impact = self._classify_news(headline, description, teams, players, sport)

            event_id = f"espn_news_{hash(headline) % 1000000}"

            events.append(NewsEvent(
                event_id=event_id,
                source='espn',
                news_type=news_type,
                impact=impact,
                headline=headline,
                raw_text=description,
                sport=sport,
                teams=teams,
                players=players,
                detected_at=datetime.now(timezone.utc),
            ))

        return events

    def get_game_updates(self, sport: str, limit: int = 5) -> List[NewsEvent]:
        """Get game status updates (postponements, delays, etc.).
        
        Args:
            sport: Sport type
            limit: Maximum number of game events to process (default: 5, optimized for frequent polling)
        """
        events = []
        endpoints = self.ENDPOINTS.get(sport, {})

        if 'scoreboard' not in endpoints:
            return events

        data = self._fetch(endpoints['scoreboard'], use_cache=False)
        if not data:
            return events

        # Process only most recent game events (limit)
        for event in data.get('events', [])[:limit]:
            status = event.get('status', {}).get('type', {})
            status_name = status.get('name', 'unknown')

            # Only care about non-normal statuses
            if status_name in ['STATUS_SCHEDULED', 'STATUS_IN_PROGRESS', 'STATUS_FINAL']:
                continue

            competitors = event.get('competitions', [{}])[0].get('competitors', [])
            teams = [c.get('team', {}).get('abbreviation', '') for c in competitors]

            headline = f"Game status: {status.get('description', status_name)}"
            event_id = f"espn_status_{event.get('id', 'unknown')}"

            if event_id in self._seen_headlines:
                continue
            self._seen_headlines.add(event_id)

            # Parse game time
            game_time = None
            date_str = event.get('date', '')
            if date_str:
                try:
                    game_time = datetime.fromisoformat(date_str.replace('Z', '+00:00'))
                except:
                    pass

            events.append(NewsEvent(
                event_id=event_id,
                source='espn',
                news_type=NewsType.GENERAL,
                impact=ImpactLevel.HIGH,
                headline=headline,
                raw_text=json.dumps(status),
                sport=sport,
                teams=[t for t in teams if t],
                players=[],
                detected_at=datetime.now(timezone.utc),
                game_time=game_time,
            ))

        return events

    def _assess_player_impact(self, sport: str, team: str, player: str, status: str) -> ImpactLevel:
        """Assess how impactful a player's status is."""
        # Check if star player
        stars = self.STAR_PLAYERS.get(sport, {}).get(team, [])
        is_star = any(star.lower() in player.lower() for star in stars)

        # Status keywords
        status_lower = status.lower()
        is_out = any(w in status_lower for w in ['out', 'ruled out', 'will not play', 'doubtful'])
        is_questionable = any(w in status_lower for w in ['questionable', 'game-time', 'uncertain'])
        is_probable = any(w in status_lower for w in ['probable', 'likely', 'expected'])

        if is_star and is_out:
            return ImpactLevel.CRITICAL
        elif is_star and is_questionable:
            return ImpactLevel.HIGH
        elif is_star and is_probable:
            return ImpactLevel.MEDIUM
        elif is_out:
            return ImpactLevel.HIGH
        elif is_questionable:
            return ImpactLevel.MEDIUM
        else:
            return ImpactLevel.LOW

    def _extract_team_with_llm(
        self,
        sport: str,
        player: str,
        team_display_name: str = '',
        status: str = '',
        injury_type: str = '',
    ) -> str:
        """
        Use LLM to quickly extract team abbreviation from context.
        
        Returns team abbreviation (e.g., 'LAL', 'BOS') or 'UNK' if not found.
        """
        if not self.llm_client:
            # Fallback to rule-based if no API key
            return self._extract_team_rule_based(sport, player, team_display_name, status, injury_type)
        
        # Build context for LLM
        context_parts = []
        if team_display_name:
            context_parts.append(f"Team: {team_display_name}")
        if player:
            context_parts.append(f"Player: {player}")
        if status:
            context_parts.append(f"Status: {status}")
        if injury_type:
            context_parts.append(f"Injury: {injury_type}")
        
        context = " | ".join(context_parts)
        
        prompt = f"""Extract the NBA team abbreviation from this injury report.

Context: {context}

Return ONLY the 3-letter team abbreviation (e.g., LAL, BOS, GSW, WAS) or "UNK" if unclear.

Examples:
- "Los Angeles Lakers" → LAL
- "Boston Celtics" → BOS  
- "Golden State Warriors" → GSW
- "Washington Wizards" → WAS
- "Jayson Tatum" → BOS (Celtics)
- "LeBron James" → LAL (Lakers)

Team abbreviation:"""

        try:
            response = self.llm_client.messages.create(
                model="claude-3-haiku-20240307",  # Fast and cheap
                max_tokens=10,
                temperature=0.0,
                messages=[{"role": "user", "content": prompt}]
            )
            
            abbrev = response.content[0].text.strip().upper()
            
            # Validate it's a valid NBA abbreviation
            valid_abbrevs = ['LAL', 'LAC', 'GSW', 'GS', 'BOS', 'MIL', 'PHI', 'MIA', 'DEN', 'PHX',
                           'DAL', 'CLE', 'NYK', 'BKN', 'ATL', 'CHI', 'TOR', 'MIN', 'OKC', 'SAC',
                           'IND', 'ORL', 'CHA', 'WAS', 'DET', 'HOU', 'SAS', 'POR', 'UTA', 'NOP', 'MEM']
            
            if abbrev in valid_abbrevs:
                return abbrev
            
            # Try rule-based fallback
            return self._extract_team_rule_based(sport, player, team_display_name, status, injury_type)
            
        except Exception as e:
            print(f"[ESPN] LLM team extraction error: {e}")
            # Fallback to rule-based
            return self._extract_team_rule_based(sport, player, team_display_name, status, injury_type)
    
    def _extract_team_rule_based(
        self,
        sport: str,
        player: str,
        team_display_name: str = '',
        status: str = '',
        injury_type: str = '',
    ) -> str:
        """Rule-based fallback for team extraction."""
        # Try to extract team from display name
        if team_display_name:
            extracted_teams = self.team_normalizer.extract_teams_from_text(team_display_name, sport)
            if extracted_teams:
                canonical = extracted_teams[0]
                abbrev = self.team_normalizer.get_abbreviation(canonical, sport)
                if abbrev:
                    return abbrev
        
        # Try extracting from player name + status text
        context_text = f"{player} {status} {injury_type}"
        extracted_teams = self.team_normalizer.extract_teams_from_text(context_text, sport)
        if extracted_teams:
            canonical = extracted_teams[0]
            abbrev = self.team_normalizer.get_abbreviation(canonical, sport)
            if abbrev:
                return abbrev
        
        return 'UNK'
    
    def _extract_teams_from_trade_llm(self, headline: str, description: str, sport: str) -> List[str]:
        """
        Use LLM to extract teams from trade news when rule-based extraction fails.
        
        Returns list of team abbreviations (e.g., ['LAL', 'BOS']).
        """
        if not self.llm_client:
            return []
        
        text = f"{headline} {description}".strip()
        
        prompt = f"""Extract ALL NBA team abbreviations mentioned in this trade news.

Text: {text}

Return a JSON array of 3-letter team abbreviations (e.g., ["LAL", "BOS", "GSW"]).
Include both source teams (where player came from) and destination teams (where player is going).
If no teams found, return empty array [].

Examples:
- "Lakers acquire LeBron James from Cavaliers" → ["LAL", "CLE"]
- "Three-team trade: Lakers, Celtics, Warriors" → ["LAL", "BOS", "GSW"]
- "Player traded to Miami" → ["MIA"]

Team abbreviations:"""

        try:
            response = self.llm_client.messages.create(
                model="claude-3-haiku-20240307",
                max_tokens=50,
                temperature=0.0,
                messages=[{"role": "user", "content": prompt}]
            )
            
            import json
            response_text = response.content[0].text.strip()
            
            # Parse JSON array
            if '[' in response_text:
                json_str = response_text[response_text.index('['):response_text.rindex(']')+1]
                teams = json.loads(json_str)
                
                # Validate teams are valid NBA abbreviations
                valid_abbrevs = ['LAL', 'LAC', 'GSW', 'GS', 'BOS', 'MIL', 'PHI', 'MIA', 'DEN', 'PHX',
                               'DAL', 'CLE', 'NYK', 'BKN', 'ATL', 'CHI', 'TOR', 'MIN', 'OKC', 'SAC',
                               'IND', 'ORL', 'CHA', 'WAS', 'DET', 'HOU', 'SAS', 'POR', 'UTA', 'NOP', 'MEM']
                
                return [t for t in teams if t in valid_abbrevs]
            
            return []
            
        except Exception as e:
            print(f"[ESPN] LLM trade team extraction error: {e}")
            return []

    def _extract_entities(self, sport: str, text: str) -> Tuple[List[str], List[str]]:
        """Extract team and player names from text."""
        teams = []
        players = []

        # Team patterns by sport
        team_abbrevs = {
            'NBA': ['LAL', 'LAC', 'GS', 'GSW', 'BOS', 'MIL', 'PHI', 'MIA', 'DEN', 'PHX',
                   'DAL', 'CLE', 'NYK', 'BKN', 'ATL', 'CHI', 'TOR', 'MIN', 'OKC', 'SAC',
                   'IND', 'ORL', 'CHA', 'WAS', 'DET', 'HOU', 'SAS', 'POR', 'UTA', 'NOP', 'MEM'],
            'NFL': ['KC', 'SF', 'DAL', 'PHI', 'BUF', 'MIA', 'BAL', 'CIN', 'JAX', 'HOU',
                   'CLE', 'PIT', 'TEN', 'IND', 'LAC', 'LV', 'DEN', 'NYJ', 'NE', 'GB',
                   'DET', 'MIN', 'CHI', 'TB', 'NO', 'ATL', 'CAR', 'SEA', 'LAR', 'ARI', 'NYG', 'WAS'],
        }

        text_upper = text.upper()
        for abbrev in team_abbrevs.get(sport, []):
            if abbrev in text_upper:
                teams.append(abbrev)

        # Player names - check against known stars
        for team_players in self.STAR_PLAYERS.get(sport, {}).values():
            for player in team_players:
                if player.lower() in text.lower():
                    players.append(player)

        return teams, players

    def _classify_news(self, headline: str, description: str, teams: List[str],
                       players: List[str], sport: str) -> Tuple[NewsType, ImpactLevel]:
        """Classify news type and impact from content."""
        text = (headline + ' ' + description).lower()

        # Injury keywords
        if any(w in text for w in ['injury', 'injured', 'hurt', 'out', 'sidelined', 'ankle', 'knee', 'hamstring']):
            # Check if star player mentioned
            for player in players:
                stars = self.STAR_PLAYERS.get(sport, {})
                for team_stars in stars.values():
                    if player in team_stars:
                        if any(w in text for w in ['out', 'ruled out', 'will miss']):
                            return NewsType.INJURY, ImpactLevel.CRITICAL
                        return NewsType.INJURY, ImpactLevel.HIGH
            return NewsType.INJURY, ImpactLevel.MEDIUM

        # Lineup keywords
        if any(w in text for w in ['starting', 'lineup', 'start', 'bench', 'rotation']):
            return NewsType.LINEUP, ImpactLevel.MEDIUM

        # Trade keywords
        if any(w in text for w in ['trade', 'traded', 'acquired', 'deal']):
            return NewsType.TRADE, ImpactLevel.HIGH

        # Rest/load management
        if any(w in text for w in ['rest', 'load management', 'sitting out', 'maintenance']):
            return NewsType.REST, ImpactLevel.MEDIUM

        # Weather (mainly for outdoor sports)
        if any(w in text for w in ['weather', 'rain', 'snow', 'wind', 'postponed', 'delayed']):
            return NewsType.WEATHER, ImpactLevel.HIGH

        # Default
        return NewsType.GENERAL, ImpactLevel.LOW


class NitterNewsSource:
    """Fetch news from Nitter RSS feeds."""
    
    def __init__(self, nitter_base_url: str = None):
        from .nitter_parser import NitterRSSParser
        self.parser = NitterRSSParser(nitter_base_url=nitter_base_url)
    
    def get_news(self, sport: str) -> List[NewsEvent]:
        """Get news events from Nitter RSS feeds."""
        return self.parser.poll_all_sources(sport=sport)


class NewsMonitor:
    """
    24/7 background monitor for sports news.

    Runs in a background thread, polling news sources and pushing
    events to a queue for the strategist to process.
    """

    def __init__(
        self,
        poll_interval: int = 10,  # seconds between polls (reduced for faster news detection)
        sports: List[str] = None,
        enable_nitter: bool = True,
        nitter_base_url: str = None,
    ):
        self.poll_interval = poll_interval
        self.sports = sports or ['NBA', 'NFL', 'NHL']

        # Sources
        self.espn = ESPNNewsSource()
        self.nitter = NitterNewsSource(nitter_base_url=nitter_base_url) if enable_nitter else None

        # Event queue - strategist pulls from this
        self.event_queue: Queue[NewsEvent] = Queue()

        # All events (for history)
        self.all_events: List[NewsEvent] = []
        self.events_by_id: Dict[str, NewsEvent] = {}

        # Callbacks
        self.on_news: Optional[Callable[[NewsEvent], None]] = None

        # Background thread
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        
        # Skip first wave of news (guaranteed to be old)
        self._first_poll = True
        self._first_poll_skip_minutes = int(os.getenv('FIRST_POLL_SKIP_MINUTES', '5'))  # Skip first 5 minutes of news

    def start(self):
        """Start background monitoring."""
        if self._thread and self._thread.is_alive():
            return

        self._stop_event.clear()
        self._thread = threading.Thread(target=self._poll_loop, daemon=True)
        self._thread.start()
        print(f"[NewsMonitor] Started monitoring {', '.join(self.sports)}")

    def stop(self):
        """Stop background monitoring."""
        self._stop_event.set()
        if self._thread:
            self._thread.join(timeout=5)
        print("[NewsMonitor] Stopped")

    def _poll_loop(self):
        """Main polling loop."""
        first_poll_start_time = datetime.now(timezone.utc)
        
        while not self._stop_event.is_set():
            try:
                # Skip first wave of news (guaranteed to be old)
                if self._first_poll:
                    elapsed_minutes = (datetime.now(timezone.utc) - first_poll_start_time).total_seconds() / 60
                    if elapsed_minutes < self._first_poll_skip_minutes:
                        print(f"[NewsMonitor] Skipping first wave (waiting {self._first_poll_skip_minutes - elapsed_minutes:.1f} more minutes)...")
                        self._stop_event.wait(self.poll_interval)
                        continue
                    else:
                        self._first_poll = False
                        print(f"[NewsMonitor] First wave skip complete, now processing live news")
                
                self._poll_all_sources()
            except Exception as e:
                print(f"[NewsMonitor] Poll error: {e}")

            # Wait for next poll
            self._stop_event.wait(self.poll_interval)

    def _poll_all_sources(self):
        """Poll all sources for all sports. Nitter first (primary), ESPN as fallback.
        
        Only processes items with timestamps within 5 minutes of current time.
        This happens BEFORE any filtering to save LLM costs.
        """
        now = datetime.now(timezone.utc)
        cutoff_time = now - timedelta(minutes=5)  # 5 minute threshold
        
        for sport in self.sports:
            # Nitter RSS sources (PRIMARY - fastest breaking news)
            if self.nitter:
                # Nitter parser now uses 5-minute threshold internally
                nitter_events = self.nitter.get_news(sport)
                for event in nitter_events:
                    # Double-check timestamp BEFORE processing (defense in depth)
                    if event.detected_at >= cutoff_time:
                        self._process_event(event)
                    else:
                        age_seconds = (now - event.detected_at).total_seconds()
                        print(f"[NewsMonitor] Skipping old Nitter event (age: {age_seconds:.0f}s): {event.headline[:50]}...")
            
            # ESPN sources (FALLBACK - only if Nitter didn't catch it or for verification)
            # Only fetch newest items, timestamp-checked within 5 minutes
            injuries = self.espn.get_injuries(sport, limit=10)  # Limit to 10 most recent injuries
            for event in injuries:
                # Timestamp check happens in ESPN parser, but verify here too
                if event.detected_at >= cutoff_time:
                    self._process_event(event)
                else:
                    age_seconds = (now - event.detected_at).total_seconds()
                    print(f"[NewsMonitor] Skipping old ESPN injury (age: {age_seconds:.0f}s): {event.headline[:50]}...")

            news = self.espn.get_news(sport, limit=1)  # Only newest article
            for event in news:
                if event.detected_at >= cutoff_time:
                    self._process_event(event)
                else:
                    age_seconds = (now - event.detected_at).total_seconds()
                    print(f"[NewsMonitor] Skipping old ESPN news (age: {age_seconds:.0f}s): {event.headline[:50]}...")

            updates = self.espn.get_game_updates(sport, limit=5)  # Only 5 most recent game events
            for event in updates:
                if event.detected_at >= cutoff_time:
                    self._process_event(event)
                else:
                    age_seconds = (now - event.detected_at).total_seconds()
                    print(f"[NewsMonitor] Skipping old ESPN update (age: {age_seconds:.0f}s): {event.headline[:50]}...")

    def _process_event(self, event: NewsEvent):
        """Process a new event.
        
        STRICT: Only processes events that have already passed timestamp checks.
        This ensures we only process NEW information (within 5 minutes).
        """
        # Skip if already seen (by event_id)
        if event.event_id in self.events_by_id:
            return
        
        # Final timestamp check (defense in depth)
        now = datetime.now(timezone.utc)
        age_seconds = (now - event.detected_at).total_seconds()
        if age_seconds > 300:  # 5 minute threshold (300 seconds)
            print(f"[NewsMonitor] Rejecting old event in _process_event (age: {age_seconds:.0f}s): {event.headline[:50]}...")
            return

        # Store
        self.events_by_id[event.event_id] = event
        self.all_events.append(event)

        # Queue for strategist (only NEW events within 5 minutes)
        self.event_queue.put(event)

        # Callback
        if self.on_news:
            self.on_news(event)

        # Log with source information
        source_display = event.source
        if source_display.startswith('nitter_'):
            source_display = f"@{source_display.replace('nitter_', '')}"
        print(f"[NewsMonitor] New [{event.impact.value}] from {source_display}: {event.headline}")

    def get_pending_events(self, max_events: int = 10) -> List[NewsEvent]:
        """Get pending events from queue."""
        events = []
        while len(events) < max_events:
            try:
                event = self.event_queue.get_nowait()
                events.append(event)
            except Empty:
                break
        return events

    def get_events_for_teams(self, teams: List[str], since_minutes: int = 60) -> List[NewsEvent]:
        """Get recent events affecting specific teams."""
        cutoff = datetime.now(timezone.utc) - timedelta(minutes=since_minutes)

        return [
            e for e in self.all_events
            if e.detected_at >= cutoff and any(t in e.teams for t in teams)
        ]

    def get_high_impact_events(self, since_minutes: int = 30) -> List[NewsEvent]:
        """Get high/critical impact events."""
        cutoff = datetime.now(timezone.utc) - timedelta(minutes=since_minutes)

        return [
            e for e in self.all_events
            if e.detected_at >= cutoff and e.impact in [ImpactLevel.HIGH, ImpactLevel.CRITICAL]
        ]

    def get_stats(self) -> Dict:
        """Get monitoring stats."""
        return {
            'total_events': len(self.all_events),
            'pending_queue': self.event_queue.qsize(),
            'sports_monitored': self.sports,
            'poll_interval': self.poll_interval,
            'events_by_type': {
                t.value: sum(1 for e in self.all_events if e.news_type == t)
                for t in NewsType
            },
            'events_by_impact': {
                i.value: sum(1 for e in self.all_events if e.impact == i)
                for i in ImpactLevel
            },
        }


# Singleton
_monitor: Optional[NewsMonitor] = None

def get_news_monitor(sports: List[str] = None) -> NewsMonitor:
    """Get or create news monitor singleton."""
    global _monitor
    if _monitor is None:
        _monitor = NewsMonitor(sports=sports)
    return _monitor
