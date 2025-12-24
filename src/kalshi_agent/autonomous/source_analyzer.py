"""
Source Speed Analyzer - Measures which news sources are faster than the market.

Tracks:
1. Which source detected news first (when multiple sources report same news)
2. Whether source detected news before market moved (speed advantage)
3. Source performance metrics (average speed, reliability, accuracy)
4. Automatic source prioritization based on actual performance
"""

import sqlite3
from datetime import datetime, timezone, timedelta
from typing import Dict, List, Optional, Tuple
from dataclasses import dataclass, field
from pathlib import Path
import json

from .types import NewsEvent


@dataclass
class SourcePerformance:
    """Performance metrics for a news source."""
    source_name: str
    sport: str
    
    # Speed metrics
    total_detections: int = 0
    first_detections: int = 0  # How many times this source was first
    avg_speed_advantage_minutes: float = 0.0  # Average minutes before market moved
    
    # Market timing
    detected_before_market_move: int = 0  # News detected before price moved
    detected_after_market_move: int = 0  # News detected after price moved
    
    # Reliability
    true_positives: int = 0  # News led to profitable trades
    false_positives: int = 0  # News didn't lead to profitable trades
    
    # Last updated
    last_updated: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    
    @property
    def first_detection_rate(self) -> float:
        """Percentage of times this source was first."""
        if self.total_detections == 0:
            return 0.0
        return self.first_detections / self.total_detections
    
    @property
    def speed_score(self) -> float:
        """Combined speed score (higher = faster)."""
        # Weight: first detection rate (50%) + speed advantage (50%)
        detection_score = self.first_detection_rate * 0.5
        speed_score = min(self.avg_speed_advantage_minutes / 10.0, 1.0) * 0.5  # Cap at 10 min = 1.0
        return detection_score + speed_score
    
    def to_dict(self) -> Dict:
        return {
            'source_name': self.source_name,
            'sport': self.sport,
            'total_detections': self.total_detections,
            'first_detections': self.first_detections,
            'first_detection_rate': self.first_detection_rate,
            'avg_speed_advantage_minutes': self.avg_speed_advantage_minutes,
            'detected_before_market_move': self.detected_before_market_move,
            'detected_after_market_move': self.detected_after_market_move,
            'speed_score': self.speed_score,
            'true_positives': self.true_positives,
            'false_positives': self.false_positives,
            'last_updated': self.last_updated.isoformat(),
        }


class SourceSpeedAnalyzer:
    """
    Analyzes which news sources are faster than the market.
    
    Tracks source performance and can automatically prioritize sources
    based on actual speed measurements.
    """
    
    def __init__(self, db_path: str = "data/source_performance.db"):
        """Initialize source speed analyzer."""
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self._init_schema()
        
        # Cache for performance metrics
        self._performance_cache: Dict[str, SourcePerformance] = {}
    
    def _init_schema(self):
        """Initialize database schema."""
        cursor = self.conn.cursor()
        
        # News detections table - tracks when each source detected news
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS news_detections (
                detection_id TEXT PRIMARY KEY,
                news_event_id TEXT NOT NULL,
                source_name TEXT NOT NULL,
                detected_at TEXT NOT NULL,
                headline TEXT NOT NULL,
                sport TEXT NOT NULL,
                teams TEXT,
                players TEXT,
                news_type TEXT,
                impact TEXT,
                is_first_detection INTEGER DEFAULT 0,
                first_detection_time TEXT,
                market_move_time TEXT,
                speed_advantage_minutes REAL,
                price_at_detection REAL,
                price_after_move REAL,
                move_magnitude_cents REAL
            )
        """)
        
        # Source performance summary table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS source_performance (
                source_name TEXT,
                sport TEXT,
                total_detections INTEGER DEFAULT 0,
                first_detections INTEGER DEFAULT 0,
                avg_speed_advantage_minutes REAL DEFAULT 0.0,
                detected_before_market_move INTEGER DEFAULT 0,
                detected_after_market_move INTEGER DEFAULT 0,
                true_positives INTEGER DEFAULT 0,
                false_positives INTEGER DEFAULT 0,
                last_updated TEXT NOT NULL,
                PRIMARY KEY (source_name, sport)
            )
        """)
        
        # Duplicate news tracking - same news reported by multiple sources
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS duplicate_news (
                news_id TEXT PRIMARY KEY,
                headline_hash TEXT NOT NULL,
                teams TEXT NOT NULL,
                players TEXT,
                first_source TEXT NOT NULL,
                first_detection_time TEXT NOT NULL,
                all_sources TEXT NOT NULL,
                time_differences TEXT
            )
        """)
        
        # Create indexes
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_detections_event ON news_detections(news_event_id)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_detections_source ON news_detections(source_name)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_detections_time ON news_detections(detected_at)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_duplicates_hash ON duplicate_news(headline_hash)")
        
        self.conn.commit()
    
    def record_detection(
        self,
        news_event: NewsEvent,
        price_at_detection: Optional[float] = None,
    ):
        """
        Record that a source detected news.
        
        Args:
            news_event: The news event detected
            price_at_detection: Market price when news was detected
        """
        import uuid
        detection_id = str(uuid.uuid4())
        
        cursor = self.conn.cursor()
        
        # Check if this is duplicate news (same headline/teams/players from different source)
        is_first, first_detection_time = self._check_duplicate(news_event)
        
        cursor.execute("""
            INSERT INTO news_detections (
                detection_id, news_event_id, source_name, detected_at,
                headline, sport, teams, players, news_type, impact,
                is_first_detection, first_detection_time, price_at_detection
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            detection_id,
            news_event.event_id,
            news_event.source,
            news_event.detected_at.isoformat(),
            news_event.headline,
            news_event.sport,
            json.dumps(news_event.teams),
            json.dumps(news_event.players),
            news_event.news_type.value,
            news_event.impact.value,
            1 if is_first else 0,
            first_detection_time.isoformat() if first_detection_time else None,
            price_at_detection,
        ))
        
        self.conn.commit()
        
        # Update performance cache
        self._update_performance_cache(news_event.source, news_event.sport, is_first)
    
    def record_market_movement(
        self,
        news_event_id: str,
        ticker: str,
        move_time: datetime,
        price_after_move: float,
        move_magnitude_cents: float,
    ):
        """
        Record that the market moved in response to news.
        
        Args:
            news_event_id: The news event that caused the move
            move_time: When the market moved
            price_after_move: Price after the move
            move_magnitude_cents: How much the price moved (cents)
        """
        cursor = self.conn.cursor()
        
        # Find all detections for this news event
        cursor.execute("""
            SELECT detection_id, source_name, detected_at, price_at_detection
            FROM news_detections
            WHERE news_event_id = ?
        """, (news_event_id,))
        
        detections = cursor.fetchall()
        
        for detection in detections:
            detection_time = datetime.fromisoformat(detection['detected_at'])
            speed_advantage = (move_time - detection_time).total_seconds() / 60
            
            # Update detection with market movement info
            cursor.execute("""
                UPDATE news_detections
                SET market_move_time = ?,
                    price_after_move = ?,
                    move_magnitude_cents = ?,
                    speed_advantage_minutes = ?
                WHERE detection_id = ?
            """, (
                move_time.isoformat(),
                price_after_move,
                move_magnitude_cents,
                speed_advantage,
                detection['detection_id'],
            ))
            
            # Update performance metrics
            source_name = detection['source_name']
            sport = self._extract_sport_from_event_id(news_event_id)
            
            if speed_advantage > 0:
                # Source detected before market moved
                self._increment_metric(source_name, sport, 'detected_before_market_move')
            else:
                # Source detected after market moved
                self._increment_metric(source_name, sport, 'detected_after_market_move')
            
            # Update average speed advantage
            self._update_speed_advantage(source_name, sport, speed_advantage)
        
        self.conn.commit()
    
    def _check_duplicate(self, news_event: NewsEvent) -> Tuple[bool, Optional[datetime]]:
        """
        Check if this news was already detected by another source.
        
        Returns:
            (is_first, first_detection_time)
        """
        # Create a hash of the news content for duplicate detection
        headline_hash = str(hash(news_event.headline[:100] + str(news_event.teams)))
        
        cursor = self.conn.cursor()
        
        # Check for similar news in last 24 hours
        cutoff = (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat()
        
        cursor.execute("""
            SELECT first_detection_time, all_sources
            FROM duplicate_news
            WHERE headline_hash = ?
            AND first_detection_time > ?
            LIMIT 1
        """, (headline_hash, cutoff))
        
        existing = cursor.fetchone()
        
        if existing:
            # This is duplicate news
            first_time = datetime.fromisoformat(existing['first_detection_time'])
            sources = json.loads(existing['all_sources'])
            
            # Add this source to the list
            if news_event.source not in sources:
                sources.append(news_event.source)
                cursor.execute("""
                    UPDATE duplicate_news
                    SET all_sources = ?
                    WHERE headline_hash = ? AND first_detection_time > ?
                """, (json.dumps(sources), headline_hash, cutoff))
                self.conn.commit()
            
            return False, first_time
        
        # This is first detection - create duplicate tracking record
        import uuid
        news_id = str(uuid.uuid4())
        
        cursor.execute("""
            INSERT INTO duplicate_news (
                news_id, headline_hash, teams, players,
                first_source, first_detection_time, all_sources
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (
            news_id,
            headline_hash,
            json.dumps(news_event.teams),
            json.dumps(news_event.players),
            news_event.source,
            news_event.detected_at.isoformat(),
            json.dumps([news_event.source]),
        ))
        
        self.conn.commit()
        return True, news_event.detected_at
    
    def _extract_sport_from_event_id(self, event_id: str) -> str:
        """Extract sport from event ID."""
        if 'nba' in event_id.lower():
            return 'NBA'
        elif 'nfl' in event_id.lower():
            return 'NFL'
        elif 'soccer' in event_id.lower() or 'premier' in event_id.lower():
            return 'SOCCER'
        return 'UNKNOWN'
    
    def _update_performance_cache(self, source_name: str, sport: str, is_first: bool):
        """Update performance cache."""
        key = f"{source_name}_{sport}"
        
        if key not in self._performance_cache:
            self._performance_cache[key] = SourcePerformance(
                source_name=source_name,
                sport=sport,
            )
        
        perf = self._performance_cache[key]
        perf.total_detections += 1
        if is_first:
            perf.first_detections += 1
        perf.last_updated = datetime.now(timezone.utc)
    
    def _increment_metric(self, source_name: str, sport: str, metric: str):
        """Increment a performance metric."""
        cursor = self.conn.cursor()
        cursor.execute(f"""
            UPDATE source_performance
            SET {metric} = {metric} + 1
            WHERE source_name = ? AND sport = ?
        """, (source_name, sport))
        
        # Insert if doesn't exist
        if cursor.rowcount == 0:
            cursor.execute("""
                INSERT INTO source_performance (
                    source_name, sport, {metric}, last_updated
                ) VALUES (?, ?, 1, ?)
            """.format(metric=metric), (
                source_name,
                sport,
                datetime.now(timezone.utc).isoformat(),
            ))
        
        self.conn.commit()
    
    def _update_speed_advantage(self, source_name: str, sport: str, speed_advantage: float):
        """Update average speed advantage."""
        cursor = self.conn.cursor()
        
        # Get current average
        cursor.execute("""
            SELECT avg_speed_advantage_minutes, detected_before_market_move
            FROM source_performance
            WHERE source_name = ? AND sport = ?
        """, (source_name, sport))
        
        row = cursor.fetchone()
        
        if row:
            current_avg = row['avg_speed_advantage_minutes'] or 0.0
            count = row['detected_before_market_move'] or 0
            
            # Calculate new average
            new_avg = ((current_avg * count) + speed_advantage) / (count + 1)
            
            cursor.execute("""
                UPDATE source_performance
                SET avg_speed_advantage_minutes = ?
                WHERE source_name = ? AND sport = ?
            """, (new_avg, source_name, sport))
        else:
            cursor.execute("""
                INSERT INTO source_performance (
                    source_name, sport, avg_speed_advantage_minutes,
                    detected_before_market_move, last_updated
                ) VALUES (?, ?, ?, 1, ?)
            """, (
                source_name,
                sport,
                speed_advantage,
                datetime.now(timezone.utc).isoformat(),
            ))
        
        self.conn.commit()
    
    def get_source_performance(self, source_name: str, sport: str) -> Optional[SourcePerformance]:
        """Get performance metrics for a source."""
        cursor = self.conn.cursor()
        cursor.execute("""
            SELECT * FROM source_performance
            WHERE source_name = ? AND sport = ?
        """, (source_name, sport))
        
        row = cursor.fetchone()
        if not row:
            return None
        
        return SourcePerformance(
            source_name=row['source_name'],
            sport=row['sport'],
            total_detections=row['total_detections'],
            first_detections=row['first_detections'],
            avg_speed_advantage_minutes=row['avg_speed_advantage_minutes'] or 0.0,
            detected_before_market_move=row['detected_before_market_move'],
            detected_after_market_move=row['detected_after_market_move'],
            true_positives=row['true_positives'],
            false_positives=row['false_positives'],
            last_updated=datetime.fromisoformat(row['last_updated']),
        )
    
    def get_all_source_performance(self, sport: str = None) -> List[SourcePerformance]:
        """Get performance for all sources."""
        cursor = self.conn.cursor()
        
        if sport:
            cursor.execute("""
                SELECT * FROM source_performance
                WHERE sport = ?
            """, (sport,))
        else:
            cursor.execute("""
                SELECT * FROM source_performance
                ORDER BY sport
            """)
        
        results = []
        for row in cursor.fetchall():
            results.append(SourcePerformance(
                source_name=row['source_name'],
                sport=row['sport'],
                total_detections=row['total_detections'],
                first_detections=row['first_detections'],
                avg_speed_advantage_minutes=row['avg_speed_advantage_minutes'] or 0.0,
                detected_before_market_move=row['detected_before_market_move'],
                detected_after_market_move=row['detected_after_market_move'],
                true_positives=row['true_positives'],
                false_positives=row['false_positives'],
                last_updated=datetime.fromisoformat(row['last_updated']),
            ))
        
        return results
    
    def get_recommended_sources(self, sport: str, limit: int = 10) -> List[str]:
        """
        Get recommended sources based on performance.
        
        Returns list of source names sorted by speed score.
        """
        performance = self.get_all_source_performance(sport=sport)
        
        # Sort by speed score (descending)
        performance.sort(key=lambda p: p.speed_score, reverse=True)
        
        return [p.source_name for p in performance[:limit]]
    
    def analyze_duplicate_news(self, hours: int = 24) -> List[Dict]:
        """
        Analyze which sources detected news first for duplicate reports.
        
        Returns list of duplicate news events with source timing.
        """
        cutoff = (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat()
        
        cursor = self.conn.cursor()
        cursor.execute("""
            SELECT 
                d.news_event_id,
                d.headline,
                d.teams,
                d.source_name,
                d.detected_at,
                d.is_first_detection,
                d.first_detection_time,
                d.speed_advantage_minutes,
                d.market_move_time
            FROM news_detections d
            WHERE d.detected_at > ?
            ORDER BY d.first_detection_time DESC, d.detected_at ASC
        """, (cutoff,))
        
        results = []
        current_event_id = None
        event_sources = []
        
        for row in cursor.fetchall():
            if row['news_event_id'] != current_event_id:
                if current_event_id and len(event_sources) > 1:
                    # Multiple sources detected this news
                    results.append({
                        'news_event_id': current_event_id,
                        'headline': event_sources[0]['headline'],
                        'teams': json.loads(event_sources[0]['teams']),
                        'sources': event_sources,
                        'first_source': next(s['source_name'] for s in event_sources if s['is_first']),
                        'time_differences': [
                            {
                                'source': s['source_name'],
                                'minutes_after_first': s['minutes_after_first'],
                            }
                            for s in event_sources
                        ],
                    })
                
                current_event_id = row['news_event_id']
                event_sources = []
            
            first_time = datetime.fromisoformat(row['first_detection_time'])
            detected_time = datetime.fromisoformat(row['detected_at'])
            minutes_after = (detected_time - first_time).total_seconds() / 60
            
            event_sources.append({
                'source_name': row['source_name'],
                'detected_at': row['detected_at'],
                'is_first': bool(row['is_first_detection']),
                'minutes_after_first': minutes_after,
                'speed_advantage_minutes': row['speed_advantage_minutes'],
                'headline': row['headline'],
                'teams': row['teams'],
            })
        
        # Add last event
        if current_event_id and len(event_sources) > 1:
            results.append({
                'news_event_id': current_event_id,
                'headline': event_sources[0]['headline'],
                'teams': json.loads(event_sources[0]['teams']),
                'sources': event_sources,
                'first_source': next(s['source_name'] for s in event_sources if s['is_first']),
                'time_differences': [
                    {
                        'source': s['source_name'],
                        'minutes_after_first': s['minutes_after_first'],
                    }
                    for s in event_sources
                ],
            })
        
        return results
    
    def close(self):
        """Close database connection."""
        self.conn.close()


# Singleton
_source_analyzer: Optional[SourceSpeedAnalyzer] = None

def get_source_analyzer(db_path: str = "data/source_performance.db") -> SourceSpeedAnalyzer:
    """Get or create source analyzer singleton."""
    global _source_analyzer
    if _source_analyzer is None:
        _source_analyzer = SourceSpeedAnalyzer(db_path)
    return _source_analyzer

