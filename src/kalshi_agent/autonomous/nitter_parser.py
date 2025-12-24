"""
Nitter RSS Parser - Core Parser for Twitter News via Nitter.

Fetches RSS feeds from Nitter instance and parses tweets for injury/breaking news.
Uses evolvable workspace files for sources and parsing rules.
"""

import os
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from typing import Dict, List, Optional, Tuple
from dataclasses import dataclass
import requests
from pathlib import Path

from .types import NewsEvent, NewsType, ImpactLevel
from .teams import TeamNormalizer, STAR_PLAYERS


@dataclass
class Tweet:
    """Parsed tweet from Nitter RSS."""
    id: str
    username: str
    text: str
    published_at: datetime
    url: str


class NitterRSSParser:
    """
    Core parser for Nitter RSS feeds.
    
    Stable implementation that can be extended via evolvable workspace files.
    """
    
    def __init__(
        self,
        nitter_base_url: str = None,
        workspace_root: Path = None,
    ):
        """
        Initialize parser.
        
        Args:
            nitter_base_url: Base URL for Nitter instance (default: localhost:8080)
            workspace_root: Path to HexMachina workspace (for evolvable files)
        """
        self.nitter_base_url = nitter_base_url or os.getenv('NITTER_BASE_URL', 'http://localhost:8080')
        self.workspace_root = workspace_root or Path('data/hexmachina_workspace')
        
        # Load evolvable sources and rules
        self._load_sources()
        self._load_rules()
        
        # Team normalizer for entity extraction
        self.team_normalizer = TeamNormalizer()
        
        # Cache for seen tweets (prevent duplicates)
        self._seen_tweet_ids: set = set()
    
    def _load_sources(self):
        """Load evolvable source list from workspace."""
        sources_file = self.workspace_root / 'adapters' / 'nitter_sources.py'
        
        if sources_file.exists():
            # Dynamically import the sources module
            import importlib.util
            spec = importlib.util.spec_from_file_location("nitter_sources", sources_file)
            if spec and spec.loader:
                sources_module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(sources_module)
                
                self.tier1_sources = getattr(sources_module, 'TIER1_SOURCES', [])
                self.tier2_sources = getattr(sources_module, 'TIER2_SOURCES', [])
                self.tier3_sources = getattr(sources_module, 'TIER3_SOURCES', [])
                self.all_sources = self.tier1_sources + self.tier2_sources + self.tier3_sources
            else:
                self._load_default_sources()
        else:
            self._load_default_sources()
    
    def _load_default_sources(self):
        """Load default sources if workspace file doesn't exist."""
        self.tier1_sources = [
            {'username': 'ShamsCharania', 'priority': 10, 'sport': 'NBA'},
            {'username': 'WojVerticalNBA', 'priority': 10, 'sport': 'NBA'},
            {'username': 'TheSteinLine', 'priority': 9, 'sport': 'NBA'},
        ]
        self.tier2_sources = []
        self.tier3_sources = []
        self.all_sources = self.tier1_sources
    
    def _load_rules(self):
        """Load evolvable parsing rules from workspace."""
        rules_file = self.workspace_root / 'analyzers' / 'nitter_rules.py'
        
        if rules_file.exists():
            import importlib.util
            spec = importlib.util.spec_from_file_location("nitter_rules", rules_file)
            if spec and spec.loader:
                rules_module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(rules_module)
                
                self.injury_keywords = getattr(rules_module, 'INJURY_KEYWORDS', [])
                self.body_parts = getattr(rules_module, 'BODY_PARTS', [])
                self.lineup_keywords = getattr(rules_module, 'LINEUP_KEYWORDS', [])
                self.trade_keywords = getattr(rules_module, 'TRADE_KEYWORDS', [])
                self.rest_keywords = getattr(rules_module, 'REST_KEYWORDS', [])
                self.suspension_keywords = getattr(rules_module, 'SUSPENSION_KEYWORDS', [])
                self.weather_keywords = getattr(rules_module, 'WEATHER_KEYWORDS', [])
            else:
                self._load_default_rules()
        else:
            self._load_default_rules()
    
    def _load_default_rules(self):
        """Load default parsing rules."""
        self.injury_keywords = [
            'out', 'injured', 'ruled out', 'will miss', 'sidelined',
            'doubtful', 'questionable', 'indefinitely', 'day-to-day',
        ]
        self.body_parts = ['ankle', 'knee', 'shoulder', 'hamstring', 'back', 'concussion']
        self.lineup_keywords = ['starting', 'lineup', 'will start', 'benched']
        self.trade_keywords = ['trade', 'traded', 'acquired', 'deal']
        self.rest_keywords = ['rest', 'load management', 'sitting out']
        self.suspension_keywords = ['suspended', 'suspension', 'ejected']
        self.weather_keywords = ['postponed', 'delayed', 'weather', 'rain', 'snow']
    
    def fetch_feed(self, username: str, max_tweets: int = 20) -> List[Tweet]:
        """
        Fetch RSS feed for a Twitter username.
        
        Args:
            username: Twitter username (without @)
            max_tweets: Maximum number of tweets to fetch
            
        Returns:
            List of parsed Tweet objects
        """
        rss_url = f"{self.nitter_base_url}/{username}/rss"
        
        try:
            response = requests.get(rss_url, timeout=10)
            response.raise_for_status()
            
            # Parse RSS XML
            root = ET.fromstring(response.content)
            
            tweets = []
            items = root.findall('.//item')
            for item in items[:max_tweets]:
                tweet = self._parse_tweet_item(item, username)
                if tweet:
                    tweets.append(tweet)
            
            return tweets
            
        except Exception as e:
            print(f"[NitterParser] Error fetching feed for @{username}: {e}")
            return []
    
    def _parse_tweet_item(self, item: ET.Element, username: str) -> Optional[Tweet]:
        """Parse a single RSS item into a Tweet object."""
        try:
            # RSS 2.0 elements - iterate through children directly
            # (find() sometimes fails with certain XML structures)
            title_elem = None
            description_elem = None
            pub_date_elem = None
            guid_elem = None
            link_elem = None
            
            for child in item:
                tag = child.tag.split('}')[-1]  # Remove namespace prefix if present
                if tag == 'title':
                    title_elem = child
                elif tag == 'description':
                    description_elem = child
                elif tag == 'pubDate':
                    pub_date_elem = child
                elif tag == 'guid':
                    guid_elem = child
                elif tag == 'link':
                    link_elem = child
            
            if title_elem is None:
                return None
            if not title_elem.text:
                return None
            
            # Extract text (title usually contains tweet text)
            text = title_elem.text.strip()
            
            # Parse description for additional context (may contain HTML)
            description = ""
            if description_elem is not None and description_elem.text:
                description = description_elem.text.strip()
                # Remove HTML tags
                description = re.sub(r'<[^>]+>', '', description)
            
            # Use description if it's longer/more complete
            if len(description) > len(text):
                text = description
            
            # Parse publication date
            pub_date = datetime.now(timezone.utc)
            if pub_date_elem is not None and pub_date_elem.text:
                try:
                    from email.utils import parsedate_to_datetime
                    pub_date = parsedate_to_datetime(pub_date_elem.text)
                except:
                    pass
            
            # Extract tweet ID from GUID or link
            tweet_id = ""
            if guid_elem is not None and guid_elem.text:
                # GUID format: "2003555452064539011" or URL
                tweet_id = guid_elem.text.split('/')[-1].split('#')[0]
            elif link_elem is not None and link_elem.text:
                tweet_id = link_elem.text.split('/')[-1].split('#')[0]
            
            if not tweet_id:
                # Generate ID from text hash
                tweet_id = str(hash(text))[:16]
            
            # Get URL
            url = link_elem.text if link_elem is not None else f"{self.nitter_base_url}/{username}/status/{tweet_id}"
            
            return Tweet(
                id=tweet_id,
                username=username,
                text=text,
                published_at=pub_date,
                url=url,
            )
            
        except Exception as e:
            print(f"[NitterParser] Error parsing tweet item: {e}")
            import traceback
            traceback.print_exc()
            return None
    
    def extract_entities(self, text: str, sport: str = 'NBA') -> Tuple[List[str], List[str]]:
        """
        Extract team and player names from text.
        
        Args:
            text: Tweet text
            sport: Sport type ('NBA', 'NFL', etc.)
            
        Returns:
            Tuple of (teams, players) lists
        """
        # Extract teams using TeamNormalizer
        teams = self.team_normalizer.extract_teams_from_text(text, sport)
        
        # Extract players using TeamNormalizer
        players = self.team_normalizer.extract_players_from_text(text, sport)
        
        # Also check for team abbreviations in the extracted teams and convert to abbreviations
        # (NewsEvent expects abbreviations like 'WAS', 'LAL', etc.)
        team_abbrevs = []
        for team in teams:
            abbrev = self.team_normalizer.get_abbreviation(team, sport)
            if abbrev:
                team_abbrevs.append(abbrev)
            else:
                # Fallback: use canonical name
                team_abbrevs.append(team)
        
        # Remove duplicates while preserving order
        teams = list(dict.fromkeys(team_abbrevs))
        players = list(dict.fromkeys(players))
        
        return teams, players
    
    def classify_news(
        self,
        text: str,
        teams: List[str],
        players: List[str],
        sport: str = 'NBA',
    ) -> Tuple[NewsType, ImpactLevel]:
        """
        Classify news type and impact level.
        
        Args:
            text: Tweet text
            teams: Extracted team names
            players: Extracted player names
            sport: Sport type
            
        Returns:
            Tuple of (NewsType, ImpactLevel)
        """
        text_lower = text.lower()
        
        # Check injury keywords
        if any(keyword in text_lower for keyword in self.injury_keywords):
            # Assess impact based on player and status
            impact = self._assess_injury_impact(text_lower, players, teams, sport)
            return NewsType.INJURY, impact
        
        # Check lineup keywords
        if any(keyword in text_lower for keyword in self.lineup_keywords):
            return NewsType.LINEUP, ImpactLevel.MEDIUM
        
        # Check trade keywords
        if any(keyword in text_lower for keyword in self.trade_keywords):
            return NewsType.TRADE, ImpactLevel.HIGH
        
        # Check rest keywords
        if any(keyword in text_lower for keyword in self.rest_keywords):
            return NewsType.REST, ImpactLevel.MEDIUM
        
        # Check suspension keywords
        if any(keyword in text_lower for keyword in self.suspension_keywords):
            return NewsType.SUSPENSION, ImpactLevel.HIGH
        
        # Check weather keywords
        if any(keyword in text_lower for keyword in self.weather_keywords):
            return NewsType.WEATHER, ImpactLevel.HIGH
        
        # Default
        return NewsType.GENERAL, ImpactLevel.LOW
    
    def _assess_injury_impact(
        self,
        text: str,
        players: List[str],
        teams: List[str],
        sport: str,
    ) -> ImpactLevel:
        """Assess impact level of an injury."""
        text_lower = text.lower()
        
        # Check if star player
        is_star = False
        if players:
            star_players_dict = STAR_PLAYERS.get(sport, {})
            for team_name, player_list in star_players_dict.items():
                for player in player_list:
                    if any(p.lower() in player.lower() for p in players):
                        is_star = True
                        break
                if is_star:
                    break
        
        # Check status severity
        is_out = any(keyword in text_lower for keyword in ['out', 'ruled out', 'will miss', 'sidelined', 'indefinitely'])
        is_doubtful = 'doubtful' in text_lower
        is_questionable = 'questionable' in text_lower or 'day-to-day' in text_lower
        
        # Critical: Star player out
        if is_star and is_out:
            return ImpactLevel.CRITICAL
        
        # High: Star player doubtful/questionable OR any player out
        if (is_star and (is_doubtful or is_questionable)) or is_out:
            return ImpactLevel.HIGH
        
        # Medium: Star player questionable OR any player doubtful
        if (is_star and is_questionable) or is_doubtful:
            return ImpactLevel.MEDIUM
        
        # Low: Everything else
        return ImpactLevel.LOW
    
    def parse_to_news_events(
        self,
        username: str,
        max_tweets: int = 20,
        sport: str = 'NBA',
    ) -> List[NewsEvent]:
        """
        Fetch and parse tweets into NewsEvent objects.
        
        Args:
            username: Twitter username to fetch
            max_tweets: Maximum tweets to fetch
            sport: Sport type
            
        Returns:
            List of NewsEvent objects
        """
        tweets = self.fetch_feed(username, max_tweets)
        events = []
        
        for tweet in tweets:
            # Skip if already seen
            if tweet.id in self._seen_tweet_ids:
                continue
            
            # Extract entities
            teams, players = self.extract_entities(tweet.text, sport)
            
            # Skip if no relevant entities found (likely not sports news)
            if not teams and not players:
                continue
            
            # Classify news
            news_type, impact = self.classify_news(tweet.text, teams, players, sport)
            
            # Skip low-impact general news
            if news_type == NewsType.GENERAL and impact == ImpactLevel.LOW:
                continue
            
            # Create NewsEvent
            event_id = f"nitter_{username}_{tweet.id}"
            event = NewsEvent(
                event_id=event_id,
                source=f'nitter_{username}',
                news_type=news_type,
                impact=impact,
                headline=tweet.text[:200],  # Truncate long tweets
                raw_text=tweet.text,
                sport=sport,
                teams=teams,
                players=players,
                detected_at=tweet.published_at,
            )
            
            events.append(event)
            self._seen_tweet_ids.add(tweet.id)
        
        return events
    
    def poll_all_sources(self, sport: str = 'NBA') -> List[NewsEvent]:
        """
        Poll all configured sources for a sport.
        
        Args:
            sport: Sport type to poll for
            
        Returns:
            List of NewsEvent objects from all sources
        """
        all_events = []
        
        # Get sources for this sport
        sources = [s for s in self.all_sources if s.get('sport') == sport]
        
        # Sort by priority (higher first)
        sources.sort(key=lambda x: x.get('priority', 0), reverse=True)
        
        for source in sources:
            username = source.get('username')
            if not username:
                continue
            
            try:
                events = self.parse_to_news_events(username, max_tweets=20, sport=sport)
                all_events.extend(events)
                print(f"[NitterParser] Fetched {len(events)} events from @{username}")
            except Exception as e:
                print(f"[NitterParser] Error polling @{username}: {e}")
        
        return all_events

