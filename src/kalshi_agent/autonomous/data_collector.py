"""
Historical Data Collector for Backtesting.

Collects and stores:
1. Orderbook snapshots with full depth (millisecond precision)
2. Trade tape (all trades on the exchange)
3. News events from multiple sources
4. Market settlements for outcome verification

Data Sources:
1. Kalshi API - orderbooks, trades, settlements
2. ESPN API - injuries, game updates (FREE, no auth)
3. Sportradar - comprehensive sports data (PAID, enterprise)
4. Twitter/X API - breaking news from insiders (PAID)
5. SportsDataIO - injuries, lineups, projections (FREE trial)
6. MySportsFeeds - injuries, lineups (FREE for personal)
7. BALLDONTLIE - NBA/NFL stats (FREE tier available)

Recommended Stack by Budget:
- FREE: ESPN + BALLDONTLIE + MySportsFeeds personal tier
- LOW ($50-100/mo): SportsDataIO + API-Sports
- PRO ($500+/mo): Sportradar for enterprise-grade data

Twitter/X is critical for fastest news (Woj/Shams for NBA,
Schefter/Rapoport for NFL) but requires API access ($100+/mo).
"""

import os
import json
import time
import sqlite3
import threading
import requests
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Dict, List, Optional, Any, Callable
from queue import Queue


# =============================================================================
# DATA STRUCTURES
# =============================================================================

@dataclass
class OrderbookDepthSnapshot:
    """Full orderbook depth at a point in time."""
    ticker: str
    timestamp_ms: int  # Millisecond precision

    # Full depth: list of (price, size) tuples
    yes_bids: List[tuple]  # [(price, size), ...]
    no_bids: List[tuple]

    # Best prices for quick access
    best_yes_bid: int = 0
    best_yes_ask: int = 0
    best_no_bid: int = 0
    best_no_ask: int = 0

    # Total sizes
    yes_bid_size: int = 0
    yes_ask_size: int = 0
    no_bid_size: int = 0
    no_ask_size: int = 0


@dataclass
class TradeRecord:
    """A trade that occurred on the exchange."""
    trade_id: str
    ticker: str
    timestamp_ms: int
    yes_price: int
    count: int
    taker_side: str  # 'yes' or 'no'


@dataclass
class NewsRecord:
    """A news event with all metadata."""
    event_id: str
    timestamp_ms: int
    source: str
    news_type: str
    impact: str

    headline: str
    raw_text: str

    sport: str
    teams: List[str]
    players: List[str]

    # Market matching
    affected_tickers: List[str] = field(default_factory=list)

    # Source-specific metadata
    source_url: str = ""
    author: str = ""


@dataclass
class SettlementRecord:
    """Market settlement outcome."""
    ticker: str
    title: str
    settled_at_ms: int
    outcome: str  # 'yes' or 'no'
    settlement_price: int  # 100 or 0


# =============================================================================
# DATABASE STORAGE
# =============================================================================

class DataStorage:
    """SQLite storage for historical data with millisecond precision."""

    def __init__(self, db_path: str):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _init_db(self):
        """Initialize database schema."""
        conn = sqlite3.connect(str(self.db_path))
        cursor = conn.cursor()

        # Orderbook snapshots with full depth
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS orderbook_snapshots (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ticker TEXT NOT NULL,
                timestamp_ms INTEGER NOT NULL,
                timestamp TEXT NOT NULL,

                best_yes_bid INTEGER,
                best_yes_ask INTEGER,
                best_no_bid INTEGER,
                best_no_ask INTEGER,

                yes_bid_size INTEGER,
                yes_ask_size INTEGER,
                no_bid_size INTEGER,
                no_ask_size INTEGER,

                yes_depth TEXT,  -- JSON array of [price, size]
                no_depth TEXT,   -- JSON array of [price, size]

                UNIQUE(ticker, timestamp_ms)
            )
        """)

        cursor.execute("""
            CREATE INDEX IF NOT EXISTS idx_ob_ticker_time
            ON orderbook_snapshots(ticker, timestamp_ms)
        """)

        # Trades
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS trades (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                trade_id TEXT UNIQUE NOT NULL,
                ticker TEXT NOT NULL,
                timestamp_ms INTEGER NOT NULL,
                timestamp TEXT NOT NULL,
                yes_price INTEGER NOT NULL,
                count INTEGER NOT NULL,
                taker_side TEXT NOT NULL
            )
        """)

        cursor.execute("""
            CREATE INDEX IF NOT EXISTS idx_trades_ticker_time
            ON trades(ticker, timestamp_ms)
        """)

        # News events
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS news_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                event_id TEXT UNIQUE NOT NULL,
                timestamp_ms INTEGER NOT NULL,
                timestamp TEXT NOT NULL,

                source TEXT NOT NULL,
                news_type TEXT NOT NULL,
                impact TEXT NOT NULL,

                headline TEXT NOT NULL,
                raw_text TEXT,

                sport TEXT,
                teams TEXT,  -- JSON array
                players TEXT,  -- JSON array
                affected_tickers TEXT,  -- JSON array

                source_url TEXT,
                author TEXT
            )
        """)

        cursor.execute("""
            CREATE INDEX IF NOT EXISTS idx_news_time
            ON news_events(timestamp_ms)
        """)

        cursor.execute("""
            CREATE INDEX IF NOT EXISTS idx_news_sport
            ON news_events(sport, timestamp_ms)
        """)

        # Settlements
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS settlements (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ticker TEXT UNIQUE NOT NULL,
                title TEXT,
                settled_at_ms INTEGER NOT NULL,
                settled_at TEXT NOT NULL,
                outcome TEXT NOT NULL,
                settlement_price INTEGER NOT NULL
            )
        """)

        conn.commit()
        conn.close()

    def store_orderbook(self, snapshot: OrderbookDepthSnapshot):
        """Store an orderbook snapshot."""
        conn = sqlite3.connect(str(self.db_path))
        cursor = conn.cursor()

        try:
            cursor.execute("""
                INSERT OR REPLACE INTO orderbook_snapshots (
                    ticker, timestamp_ms, timestamp,
                    best_yes_bid, best_yes_ask, best_no_bid, best_no_ask,
                    yes_bid_size, yes_ask_size, no_bid_size, no_ask_size,
                    yes_depth, no_depth
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                snapshot.ticker,
                snapshot.timestamp_ms,
                datetime.fromtimestamp(snapshot.timestamp_ms / 1000, tz=timezone.utc).isoformat(),
                snapshot.best_yes_bid,
                snapshot.best_yes_ask,
                snapshot.best_no_bid,
                snapshot.best_no_ask,
                snapshot.yes_bid_size,
                snapshot.yes_ask_size,
                snapshot.no_bid_size,
                snapshot.no_ask_size,
                json.dumps(snapshot.yes_bids),
                json.dumps(snapshot.no_bids),
            ))
            conn.commit()
        except Exception as e:
            print(f"[Storage] Error storing orderbook: {e}")
        finally:
            conn.close()

    def store_trade(self, trade: TradeRecord):
        """Store a trade."""
        conn = sqlite3.connect(str(self.db_path))
        cursor = conn.cursor()

        try:
            cursor.execute("""
                INSERT OR IGNORE INTO trades (
                    trade_id, ticker, timestamp_ms, timestamp,
                    yes_price, count, taker_side
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """, (
                trade.trade_id,
                trade.ticker,
                trade.timestamp_ms,
                datetime.fromtimestamp(trade.timestamp_ms / 1000, tz=timezone.utc).isoformat(),
                trade.yes_price,
                trade.count,
                trade.taker_side,
            ))
            conn.commit()
        except Exception as e:
            print(f"[Storage] Error storing trade: {e}")
        finally:
            conn.close()

    def store_news(self, news: NewsRecord):
        """Store a news event."""
        conn = sqlite3.connect(str(self.db_path))
        cursor = conn.cursor()

        try:
            cursor.execute("""
                INSERT OR IGNORE INTO news_events (
                    event_id, timestamp_ms, timestamp,
                    source, news_type, impact,
                    headline, raw_text,
                    sport, teams, players, affected_tickers,
                    source_url, author
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                news.event_id,
                news.timestamp_ms,
                datetime.fromtimestamp(news.timestamp_ms / 1000, tz=timezone.utc).isoformat(),
                news.source,
                news.news_type,
                news.impact,
                news.headline,
                news.raw_text,
                news.sport,
                json.dumps(news.teams),
                json.dumps(news.players),
                json.dumps(news.affected_tickers),
                news.source_url,
                news.author,
            ))
            conn.commit()
        except Exception as e:
            print(f"[Storage] Error storing news: {e}")
        finally:
            conn.close()

    def store_settlement(self, settlement: SettlementRecord):
        """Store a settlement."""
        conn = sqlite3.connect(str(self.db_path))
        cursor = conn.cursor()

        try:
            cursor.execute("""
                INSERT OR REPLACE INTO settlements (
                    ticker, title, settled_at_ms, settled_at, outcome, settlement_price
                ) VALUES (?, ?, ?, ?, ?, ?)
            """, (
                settlement.ticker,
                settlement.title,
                settlement.settled_at_ms,
                datetime.fromtimestamp(settlement.settled_at_ms / 1000, tz=timezone.utc).isoformat(),
                settlement.outcome,
                settlement.settlement_price,
            ))
            conn.commit()
        except Exception as e:
            print(f"[Storage] Error storing settlement: {e}")
        finally:
            conn.close()

    def get_stats(self) -> Dict:
        """Get storage statistics."""
        conn = sqlite3.connect(str(self.db_path))
        cursor = conn.cursor()

        stats = {}

        cursor.execute("SELECT COUNT(*) FROM orderbook_snapshots")
        stats['orderbook_snapshots'] = cursor.fetchone()[0]

        cursor.execute("SELECT COUNT(*) FROM trades")
        stats['trades'] = cursor.fetchone()[0]

        cursor.execute("SELECT COUNT(*) FROM news_events")
        stats['news_events'] = cursor.fetchone()[0]

        cursor.execute("SELECT COUNT(*) FROM settlements")
        stats['settlements'] = cursor.fetchone()[0]

        conn.close()
        return stats


# =============================================================================
# NEWS COLLECTORS
# =============================================================================

class ESPNCollector:
    """
    Collect news from ESPN (FREE, no auth required).

    Endpoints:
    - Injuries: /v2/sports/{sport}/{league}/injuries
    - News: /v2/sports/{sport}/{league}/news
    - Scoreboard: /v2/sports/{sport}/{league}/scoreboard

    Rate limits: Be respectful, ~1 request/second max
    """

    SPORTS = {
        'NBA': ('basketball', 'nba'),
        'NFL': ('football', 'nfl'),
        'NHL': ('hockey', 'nhl'),
        'MLB': ('baseball', 'mlb'),
    }

    BASE_URL = "https://site.api.espn.com/apis/site/v2/sports"

    # Star players for impact assessment
    STAR_PLAYERS = {
        'NBA': [
            'LeBron James', 'Stephen Curry', 'Kevin Durant', 'Giannis Antetokounmpo',
            'Nikola Jokic', 'Luka Doncic', 'Joel Embiid', 'Jayson Tatum',
            'Anthony Davis', 'Damian Lillard', 'Jimmy Butler', 'Kyrie Irving',
            'Kawhi Leonard', 'Paul George', 'Anthony Edwards', 'Ja Morant',
        ],
        'NFL': [
            'Patrick Mahomes', 'Josh Allen', 'Joe Burrow', 'Lamar Jackson',
            'Jalen Hurts', 'Travis Kelce', 'Tyreek Hill', 'Justin Jefferson',
            'CeeDee Lamb', 'Christian McCaffrey', 'Derrick Henry', 'Davante Adams',
        ],
    }

    def __init__(self, storage: DataStorage):
        self.storage = storage
        self._seen_ids: set = set()

    def collect_all(self, sports: List[str] = None):
        """Collect from all endpoints for specified sports."""
        sports = sports or list(self.SPORTS.keys())

        for sport in sports:
            if sport not in self.SPORTS:
                continue

            sport_path, league = self.SPORTS[sport]

            # Injuries
            self._collect_injuries(sport, sport_path, league)
            time.sleep(0.5)

            # News
            self._collect_news(sport, sport_path, league)
            time.sleep(0.5)

            # Game updates
            self._collect_game_updates(sport, sport_path, league)
            time.sleep(0.5)

    def _collect_injuries(self, sport: str, sport_path: str, league: str):
        """Collect injury reports."""
        url = f"{self.BASE_URL}/{sport_path}/{league}/injuries"

        try:
            resp = requests.get(url, timeout=10)
            resp.raise_for_status()
            data = resp.json()

            timestamp_ms = int(time.time() * 1000)

            for team_data in data.get('injuries', []):
                team = team_data.get('team', {}).get('abbreviation', 'UNK')

                for injury in team_data.get('injuries', []):
                    player = injury.get('athlete', {}).get('displayName', 'Unknown')
                    status = injury.get('status', 'unknown')
                    details = injury.get('details', {})
                    injury_type = details.get('type', '')

                    event_id = f"espn_injury_{sport}_{team}_{player}_{status}".replace(' ', '_')

                    if event_id in self._seen_ids:
                        continue
                    self._seen_ids.add(event_id)

                    # Assess impact
                    impact = self._assess_impact(sport, player, status)

                    headline = f"{player} ({team}) - {status}"
                    if injury_type:
                        headline += f" ({injury_type})"

                    news = NewsRecord(
                        event_id=event_id,
                        timestamp_ms=timestamp_ms,
                        source='espn',
                        news_type='injury',
                        impact=impact,
                        headline=headline,
                        raw_text=json.dumps(injury),
                        sport=sport,
                        teams=[team],
                        players=[player],
                    )

                    self.storage.store_news(news)

        except Exception as e:
            print(f"[ESPN] Error collecting injuries for {sport}: {e}")

    def _collect_news(self, sport: str, sport_path: str, league: str):
        """Collect news headlines."""
        url = f"{self.BASE_URL}/{sport_path}/{league}/news"

        try:
            resp = requests.get(url, timeout=10)
            resp.raise_for_status()
            data = resp.json()

            timestamp_ms = int(time.time() * 1000)

            for article in data.get('articles', [])[:20]:
                headline = article.get('headline', '')
                description = article.get('description', '')
                link = article.get('links', {}).get('web', {}).get('href', '')

                event_id = f"espn_news_{hash(headline) % 10000000}"

                if event_id in self._seen_ids:
                    continue
                self._seen_ids.add(event_id)

                # Parse entities
                teams, players = self._extract_entities(sport, headline + ' ' + description)

                # Classify
                news_type, impact = self._classify(headline, description, sport, players)

                news = NewsRecord(
                    event_id=event_id,
                    timestamp_ms=timestamp_ms,
                    source='espn',
                    news_type=news_type,
                    impact=impact,
                    headline=headline,
                    raw_text=description,
                    sport=sport,
                    teams=teams,
                    players=players,
                    source_url=link,
                )

                self.storage.store_news(news)

        except Exception as e:
            print(f"[ESPN] Error collecting news for {sport}: {e}")

    def _collect_game_updates(self, sport: str, sport_path: str, league: str):
        """Collect game status updates."""
        url = f"{self.BASE_URL}/{sport_path}/{league}/scoreboard"

        try:
            resp = requests.get(url, timeout=10)
            resp.raise_for_status()
            data = resp.json()

            timestamp_ms = int(time.time() * 1000)

            for event in data.get('events', []):
                status = event.get('status', {}).get('type', {})
                status_name = status.get('name', 'unknown')

                # Only care about non-normal statuses
                if status_name in ['STATUS_SCHEDULED', 'STATUS_IN_PROGRESS', 'STATUS_FINAL']:
                    continue

                event_id = f"espn_status_{event.get('id', 'unknown')}"

                if event_id in self._seen_ids:
                    continue
                self._seen_ids.add(event_id)

                competitors = event.get('competitions', [{}])[0].get('competitors', [])
                teams = [c.get('team', {}).get('abbreviation', '') for c in competitors]

                headline = f"Game status: {status.get('description', status_name)}"

                news = NewsRecord(
                    event_id=event_id,
                    timestamp_ms=timestamp_ms,
                    source='espn',
                    news_type='game_status',
                    impact='high',
                    headline=headline,
                    raw_text=json.dumps(status),
                    sport=sport,
                    teams=[t for t in teams if t],
                    players=[],
                )

                self.storage.store_news(news)

        except Exception as e:
            print(f"[ESPN] Error collecting game updates for {sport}: {e}")

    def _assess_impact(self, sport: str, player: str, status: str) -> str:
        """Assess impact level of injury."""
        stars = self.STAR_PLAYERS.get(sport, [])
        is_star = any(star.lower() in player.lower() for star in stars)

        status_lower = status.lower()
        is_out = any(w in status_lower for w in ['out', 'ruled out', 'doubtful'])

        if is_star and is_out:
            return 'critical'
        elif is_star:
            return 'high'
        elif is_out:
            return 'high'
        else:
            return 'medium'

    def _extract_entities(self, sport: str, text: str) -> tuple:
        """Extract teams and players from text."""
        teams = []
        players = []

        # Check for star players
        for player in self.STAR_PLAYERS.get(sport, []):
            if player.lower() in text.lower():
                players.append(player)

        return teams, players

    def _classify(self, headline: str, description: str, sport: str, players: List[str]) -> tuple:
        """Classify news type and impact."""
        text = (headline + ' ' + description).lower()

        if any(w in text for w in ['injury', 'injured', 'hurt', 'out', 'sidelined']):
            stars = self.STAR_PLAYERS.get(sport, [])
            for player in players:
                if player in stars:
                    return 'injury', 'critical' if 'out' in text else 'high'
            return 'injury', 'medium'

        if any(w in text for w in ['trade', 'traded', 'acquired']):
            return 'trade', 'high'

        if any(w in text for w in ['starting', 'lineup', 'rotation']):
            return 'lineup', 'medium'

        if any(w in text for w in ['rest', 'load management']):
            return 'rest', 'medium'

        return 'general', 'low'


class SportsDataIOCollector:
    """
    Collect from SportsDataIO (FREE trial, then paid).

    Features:
    - Projected lineups with injuries
    - Real-time injury updates
    - Game status

    Get API key from: https://sportsdata.io/developers/api-documentation
    """

    BASE_URL = "https://api.sportsdata.io/v3"

    def __init__(self, storage: DataStorage, api_key: str = None):
        self.storage = storage
        self.api_key = api_key or os.environ.get('SPORTSDATA_API_KEY', '')
        self._seen_ids: set = set()

    def collect_injuries(self, sport: str = 'NBA'):
        """Collect injury data."""
        if not self.api_key:
            print("[SportsDataIO] No API key configured")
            return

        sport_lower = sport.lower()
        url = f"{self.BASE_URL}/{sport_lower}/scores/json/Injuries"

        try:
            resp = requests.get(
                url,
                headers={'Ocp-Apim-Subscription-Key': self.api_key},
                timeout=10
            )
            resp.raise_for_status()
            injuries = resp.json()

            timestamp_ms = int(time.time() * 1000)

            for injury in injuries:
                player = injury.get('Name', 'Unknown')
                team = injury.get('Team', 'UNK')
                status = injury.get('Status', 'unknown')
                body_part = injury.get('BodyPart', '')

                event_id = f"sportsdata_injury_{sport}_{player}_{status}".replace(' ', '_')

                if event_id in self._seen_ids:
                    continue
                self._seen_ids.add(event_id)

                headline = f"{player} ({team}) - {status}"
                if body_part:
                    headline += f" ({body_part})"

                news = NewsRecord(
                    event_id=event_id,
                    timestamp_ms=timestamp_ms,
                    source='sportsdataio',
                    news_type='injury',
                    impact='high' if status.lower() == 'out' else 'medium',
                    headline=headline,
                    raw_text=json.dumps(injury),
                    sport=sport,
                    teams=[team],
                    players=[player],
                )

                self.storage.store_news(news)

        except Exception as e:
            print(f"[SportsDataIO] Error collecting injuries: {e}")


class BALLDONTLIECollector:
    """
    Collect from BALLDONTLIE API (FREE tier available).

    Covers: NBA, NFL, MLB, NHL, EPL
    Features: Stats, games, players, teams

    Docs: https://www.balldontlie.io/
    """

    BASE_URL = "https://api.balldontlie.io/v1"

    def __init__(self, storage: DataStorage, api_key: str = None):
        self.storage = storage
        self.api_key = api_key or os.environ.get('BALLDONTLIE_API_KEY', '')

    def collect_games(self, sport: str = 'nba', date: str = None):
        """Collect game schedules and scores."""
        if date is None:
            date = datetime.now().strftime('%Y-%m-%d')

        url = f"{self.BASE_URL}/{sport}/games"
        params = {'dates[]': date}
        headers = {'Authorization': self.api_key} if self.api_key else {}

        try:
            resp = requests.get(url, params=params, headers=headers, timeout=10)
            resp.raise_for_status()
            data = resp.json()

            for game in data.get('data', []):
                print(f"[BALLDONTLIE] Game: {game}")

        except Exception as e:
            print(f"[BALLDONTLIE] Error: {e}")


# =============================================================================
# KALSHI DATA COLLECTOR
# =============================================================================

class KalshiDataCollector:
    """
    Collect orderbook and trade data from Kalshi.

    Requires authenticated Kalshi client.
    """

    def __init__(self, storage: DataStorage, kalshi_client=None):
        self.storage = storage
        self.client = kalshi_client
        self._last_trade_ids: Dict[str, str] = {}  # ticker -> last trade id

    def collect_orderbook(self, ticker: str):
        """Collect current orderbook with full depth."""
        if not self.client:
            return

        try:
            orderbook = self.client.get_orderbook(ticker)
            timestamp_ms = int(time.time() * 1000)

            yes_bids = [(l['price'], l['quantity']) for l in orderbook.get('yes', [])]
            no_bids = [(l['price'], l['quantity']) for l in orderbook.get('no', [])]

            snapshot = OrderbookDepthSnapshot(
                ticker=ticker,
                timestamp_ms=timestamp_ms,
                yes_bids=yes_bids,
                no_bids=no_bids,
                best_yes_bid=max((p for p, _ in yes_bids), default=0),
                best_no_bid=max((p for p, _ in no_bids), default=0),
                yes_bid_size=sum(s for _, s in yes_bids),
                no_bid_size=sum(s for _, s in no_bids),
            )

            # Calculate asks
            if snapshot.best_no_bid:
                snapshot.best_yes_ask = 100 - snapshot.best_no_bid
            if snapshot.best_yes_bid:
                snapshot.best_no_ask = 100 - snapshot.best_yes_bid

            self.storage.store_orderbook(snapshot)

        except Exception as e:
            print(f"[Kalshi] Error collecting orderbook for {ticker}: {e}")

    def collect_trades(self, ticker: str, limit: int = 100):
        """Collect recent trades."""
        if not self.client:
            return

        try:
            trades = self.client.get_trades(ticker, limit=limit)
            last_id = self._last_trade_ids.get(ticker)

            for trade in trades.get('trades', []):
                trade_id = trade.get('trade_id')

                # Skip already seen
                if last_id and trade_id <= last_id:
                    continue

                # Parse timestamp
                created_time = trade.get('created_time', '')
                try:
                    dt = datetime.fromisoformat(created_time.replace('Z', '+00:00'))
                    timestamp_ms = int(dt.timestamp() * 1000)
                except:
                    timestamp_ms = int(time.time() * 1000)

                record = TradeRecord(
                    trade_id=trade_id,
                    ticker=ticker,
                    timestamp_ms=timestamp_ms,
                    yes_price=trade.get('yes_price', 50),
                    count=trade.get('count', 1),
                    taker_side=trade.get('taker_side', 'unknown'),
                )

                self.storage.store_trade(record)

            # Update last seen
            if trades.get('trades'):
                self._last_trade_ids[ticker] = trades['trades'][0].get('trade_id', '')

        except Exception as e:
            print(f"[Kalshi] Error collecting trades for {ticker}: {e}")

    def collect_settlement(self, ticker: str):
        """Collect settlement outcome for a market."""
        if not self.client:
            return

        try:
            market = self.client.get_market(ticker)

            if market.get('status') != 'settled':
                return

            result = market.get('result', '')
            if not result:
                return

            outcome = 'yes' if result == 'yes' else 'no'

            # Parse settlement time
            settled_time = market.get('close_time', '')
            try:
                dt = datetime.fromisoformat(settled_time.replace('Z', '+00:00'))
                settled_at_ms = int(dt.timestamp() * 1000)
            except:
                settled_at_ms = int(time.time() * 1000)

            settlement = SettlementRecord(
                ticker=ticker,
                title=market.get('title', ticker),
                settled_at_ms=settled_at_ms,
                outcome=outcome,
                settlement_price=100 if outcome == 'yes' else 0,
            )

            self.storage.store_settlement(settlement)

        except Exception as e:
            print(f"[Kalshi] Error collecting settlement for {ticker}: {e}")


# =============================================================================
# UNIFIED COLLECTOR
# =============================================================================

class DataCollector:
    """
    Unified data collector that runs all sources.

    Usage:
        collector = DataCollector(db_path="data/backtest.db")
        collector.add_tickers(["KXNBA-...", "KXNFL-..."])
        collector.start()  # Runs in background
        ...
        collector.stop()
    """

    def __init__(
        self,
        db_path: str,
        kalshi_client=None,
        sportsdata_api_key: str = None,
        balldontlie_api_key: str = None,
    ):
        self.storage = DataStorage(db_path)

        # Initialize collectors
        self.espn = ESPNCollector(self.storage)
        self.sportsdata = SportsDataIOCollector(self.storage, sportsdata_api_key)
        self.balldontlie = BALLDONTLIECollector(self.storage, balldontlie_api_key)
        self.kalshi = KalshiDataCollector(self.storage, kalshi_client)

        # Tickers to monitor
        self.tickers: List[str] = []

        # Collection settings
        self.news_poll_interval = 30  # seconds
        self.orderbook_poll_interval = 1  # seconds (for active markets)

        # Threading
        self._stop_event = threading.Event()
        self._threads: List[threading.Thread] = []

    def add_tickers(self, tickers: List[str]):
        """Add tickers to monitor."""
        self.tickers.extend(tickers)

    def start(self):
        """Start collection in background threads."""
        self._stop_event.clear()

        # News collection thread
        news_thread = threading.Thread(target=self._news_loop, daemon=True)
        news_thread.start()
        self._threads.append(news_thread)

        # Orderbook collection thread
        if self.tickers:
            ob_thread = threading.Thread(target=self._orderbook_loop, daemon=True)
            ob_thread.start()
            self._threads.append(ob_thread)

        print(f"[Collector] Started with {len(self.tickers)} tickers")

    def stop(self):
        """Stop all collection."""
        self._stop_event.set()
        for thread in self._threads:
            thread.join(timeout=5)
        print("[Collector] Stopped")

    def _news_loop(self):
        """Background loop for news collection."""
        while not self._stop_event.is_set():
            try:
                # Collect from all sports
                self.espn.collect_all(['NBA', 'NFL'])

                # SportsDataIO if configured
                if self.sportsdata.api_key:
                    self.sportsdata.collect_injuries('NBA')
                    self.sportsdata.collect_injuries('NFL')

            except Exception as e:
                print(f"[Collector] News error: {e}")

            self._stop_event.wait(self.news_poll_interval)

    def _orderbook_loop(self):
        """Background loop for orderbook collection."""
        while not self._stop_event.is_set():
            try:
                for ticker in self.tickers:
                    self.kalshi.collect_orderbook(ticker)
                    self.kalshi.collect_trades(ticker)

                    # Small delay between tickers
                    if self._stop_event.is_set():
                        break
                    time.sleep(0.1)

            except Exception as e:
                print(f"[Collector] Orderbook error: {e}")

            self._stop_event.wait(self.orderbook_poll_interval)

    def get_stats(self) -> Dict:
        """Get collection statistics."""
        return self.storage.get_stats()


# =============================================================================
# CONVENIENCE FUNCTIONS
# =============================================================================

def create_collector(
    db_path: str = "data/backtest.db",
    kalshi_client=None,
) -> DataCollector:
    """Create a configured data collector."""
    return DataCollector(
        db_path=db_path,
        kalshi_client=kalshi_client,
        sportsdata_api_key=os.environ.get('SPORTSDATA_API_KEY'),
        balldontlie_api_key=os.environ.get('BALLDONTLIE_API_KEY'),
    )
