"""
Team Name Normalization and Mapping.

Handles all variations of team names across different sources:
- Kalshi tickers use abbreviations (LAL, BOS)
- News sources use full names (Lakers, Celtics)
- Some use city names (Los Angeles, Boston)
"""
from typing import Dict, List, Set, Optional


# NBA Teams - all variations map to canonical name
NBA_TEAMS: Dict[str, List[str]] = {
    # Canonical: [variations]
    "Lakers": ["LAL", "Los Angeles Lakers", "LA Lakers", "L.A. Lakers"],
    "Clippers": ["LAC", "Los Angeles Clippers", "LA Clippers", "L.A. Clippers"],
    "Warriors": ["GSW", "GS", "Golden State Warriors", "Golden State", "Dubs"],
    "Celtics": ["BOS", "Boston Celtics", "Boston"],
    "Bucks": ["MIL", "Milwaukee Bucks", "Milwaukee"],
    "76ers": ["PHI", "Philadelphia 76ers", "Philadelphia", "Sixers", "Philly"],
    "Heat": ["MIA", "Miami Heat", "Miami"],
    "Nuggets": ["DEN", "Denver Nuggets", "Denver"],
    "Suns": ["PHX", "Phoenix Suns", "Phoenix"],
    "Mavericks": ["DAL", "Dallas Mavericks", "Dallas", "Mavs"],
    "Cavaliers": ["CLE", "Cleveland Cavaliers", "Cleveland", "Cavs"],
    "Knicks": ["NYK", "New York Knicks", "New York"],
    "Nets": ["BKN", "Brooklyn Nets", "Brooklyn"],
    "Bulls": ["CHI", "Chicago Bulls", "Chicago"],
    "Raptors": ["TOR", "Toronto Raptors", "Toronto"],
    "Hawks": ["ATL", "Atlanta Hawks", "Atlanta"],
    "Wizards": ["WAS", "Washington Wizards", "Washington"],
    "Magic": ["ORL", "Orlando Magic", "Orlando"],
    "Hornets": ["CHA", "Charlotte Hornets", "Charlotte"],
    "Pacers": ["IND", "Indiana Pacers", "Indiana"],
    "Pistons": ["DET", "Detroit Pistons", "Detroit"],
    "Grizzlies": ["MEM", "Memphis Grizzlies", "Memphis"],
    "Pelicans": ["NOP", "New Orleans Pelicans", "New Orleans"],
    "Spurs": ["SAS", "San Antonio Spurs", "San Antonio"],
    "Rockets": ["HOU", "Houston Rockets", "Houston"],
    "Thunder": ["OKC", "Oklahoma City Thunder", "Oklahoma City"],
    "Timberwolves": ["MIN", "Minnesota Timberwolves", "Minnesota", "Wolves"],
    "Trail Blazers": ["POR", "Portland Trail Blazers", "Portland", "Blazers"],
    "Jazz": ["UTA", "Utah Jazz", "Utah"],
    "Kings": ["SAC", "Sacramento Kings", "Sacramento"],
}

# NFL Teams
NFL_TEAMS: Dict[str, List[str]] = {
    "Chiefs": ["KC", "Kansas City Chiefs", "Kansas City"],
    "49ers": ["SF", "San Francisco 49ers", "San Francisco", "Niners"],
    "Cowboys": ["DAL", "Dallas Cowboys", "Dallas"],
    "Eagles": ["PHI", "Philadelphia Eagles", "Philadelphia", "Philly"],
    "Bills": ["BUF", "Buffalo Bills", "Buffalo"],
    "Dolphins": ["MIA", "Miami Dolphins", "Miami"],
    "Ravens": ["BAL", "Baltimore Ravens", "Baltimore"],
    "Bengals": ["CIN", "Cincinnati Bengals", "Cincinnati"],
    "Lions": ["DET", "Detroit Lions", "Detroit"],
    "Packers": ["GB", "Green Bay Packers", "Green Bay"],
    "Bears": ["CHI", "Chicago Bears", "Chicago"],
    "Vikings": ["MIN", "Minnesota Vikings", "Minnesota"],
    "Texans": ["HOU", "Houston Texans", "Houston"],
    "Colts": ["IND", "Indianapolis Colts", "Indianapolis"],
    "Jaguars": ["JAX", "Jacksonville Jaguars", "Jacksonville"],
    "Titans": ["TEN", "Tennessee Titans", "Tennessee"],
    "Broncos": ["DEN", "Denver Broncos", "Denver"],
    "Chargers": ["LAC", "Los Angeles Chargers", "LA Chargers"],
    "Raiders": ["LV", "Las Vegas Raiders", "Las Vegas"],
    "Seahawks": ["SEA", "Seattle Seahawks", "Seattle"],
    "Cardinals": ["ARI", "Arizona Cardinals", "Arizona"],
    "Rams": ["LAR", "Los Angeles Rams", "LA Rams"],
    "Patriots": ["NE", "New England Patriots", "New England"],
    "Jets": ["NYJ", "New York Jets"],
    "Giants": ["NYG", "New York Giants"],
    "Commanders": ["WAS", "Washington Commanders", "Washington"],
    "Steelers": ["PIT", "Pittsburgh Steelers", "Pittsburgh"],
    "Browns": ["CLE", "Cleveland Browns", "Cleveland"],
    "Falcons": ["ATL", "Atlanta Falcons", "Atlanta"],
    "Panthers": ["CAR", "Carolina Panthers", "Carolina"],
    "Saints": ["NO", "New Orleans Saints", "New Orleans"],
    "Buccaneers": ["TB", "Tampa Bay Buccaneers", "Tampa Bay", "Bucs"],
}

# NHL Teams
NHL_TEAMS: Dict[str, List[str]] = {
    "Oilers": ["EDM", "Edmonton Oilers", "Edmonton"],
    "Panthers": ["FLA", "Florida Panthers", "Florida"],
    "Stars": ["DAL", "Dallas Stars", "Dallas"],
    "Avalanche": ["COL", "Colorado Avalanche", "Colorado"],
    "Golden Knights": ["VGK", "Vegas Golden Knights", "Vegas"],
    "Maple Leafs": ["TOR", "Toronto Maple Leafs", "Toronto"],
    "Bruins": ["BOS", "Boston Bruins", "Boston"],
    "Rangers": ["NYR", "New York Rangers"],
    "Islanders": ["NYI", "New York Islanders"],
    "Devils": ["NJD", "New Jersey Devils", "New Jersey"],
    "Penguins": ["PIT", "Pittsburgh Penguins", "Pittsburgh"],
    "Capitals": ["WSH", "Washington Capitals", "Washington"],
    "Hurricanes": ["CAR", "Carolina Hurricanes", "Carolina"],
    "Lightning": ["TBL", "Tampa Bay Lightning", "Tampa Bay"],
    "Red Wings": ["DET", "Detroit Red Wings", "Detroit"],
    "Blackhawks": ["CHI", "Chicago Blackhawks", "Chicago"],
    "Blues": ["STL", "St. Louis Blues", "St. Louis"],
    "Wild": ["MIN", "Minnesota Wild", "Minnesota"],
    "Jets": ["WPG", "Winnipeg Jets", "Winnipeg"],
    "Predators": ["NSH", "Nashville Predators", "Nashville"],
    "Flames": ["CGY", "Calgary Flames", "Calgary"],
    "Canucks": ["VAN", "Vancouver Canucks", "Vancouver"],
    "Kraken": ["SEA", "Seattle Kraken", "Seattle"],
    "Sharks": ["SJS", "San Jose Sharks", "San Jose"],
    "Kings": ["LAK", "Los Angeles Kings", "LA Kings"],
    "Ducks": ["ANA", "Anaheim Ducks", "Anaheim"],
    "Coyotes": ["ARI", "Arizona Coyotes", "Arizona"],
    "Senators": ["OTT", "Ottawa Senators", "Ottawa"],
    "Canadiens": ["MTL", "Montreal Canadiens", "Montreal", "Habs"],
    "Sabres": ["BUF", "Buffalo Sabres", "Buffalo"],
    "Blue Jackets": ["CBJ", "Columbus Blue Jackets", "Columbus"],
}

# Star players by team (for entity extraction)
STAR_PLAYERS: Dict[str, Dict[str, List[str]]] = {
    "NBA": {
        "Lakers": ["LeBron", "LeBron James", "AD", "Anthony Davis"],
        "Warriors": ["Curry", "Stephen Curry", "Steph", "Draymond", "Klay"],
        "Celtics": ["Tatum", "Jayson Tatum", "Brown", "Jaylen Brown"],
        "Bucks": ["Giannis", "Giannis Antetokounmpo", "Dame", "Damian Lillard"],
        "Nuggets": ["Jokic", "Nikola Jokic", "Murray", "Jamal Murray"],
        "Suns": ["Booker", "Devin Booker", "KD", "Kevin Durant"],
        "Mavericks": ["Luka", "Luka Doncic", "Kyrie", "Kyrie Irving"],
        "76ers": ["Embiid", "Joel Embiid", "Maxey", "Tyrese Maxey"],
        "Heat": ["Butler", "Jimmy Butler", "Bam", "Bam Adebayo"],
        "Clippers": ["Kawhi", "Kawhi Leonard", "PG", "Paul George"],
        "Knicks": ["Brunson", "Jalen Brunson"],
        "Cavaliers": ["Mitchell", "Donovan Mitchell", "Garland"],
        "Thunder": ["SGA", "Shai Gilgeous-Alexander", "Chet", "Holmgren"],
        "Timberwolves": ["Edwards", "Anthony Edwards", "KAT", "Towns"],
    },
    "NFL": {
        "Chiefs": ["Mahomes", "Patrick Mahomes", "Kelce", "Travis Kelce"],
        "Eagles": ["Hurts", "Jalen Hurts", "AJ Brown", "DeVonta Smith"],
        "Bills": ["Allen", "Josh Allen", "Diggs", "Stefon Diggs"],
        "49ers": ["Purdy", "Brock Purdy", "CMC", "McCaffrey", "Kittle"],
        "Cowboys": ["Prescott", "Dak Prescott", "CeeDee", "Lamb"],
        "Dolphins": ["Tua", "Tua Tagovailoa", "Tyreek", "Hill"],
        "Ravens": ["Lamar", "Lamar Jackson", "Henry", "Derrick Henry"],
        "Lions": ["Goff", "Jared Goff", "St. Brown", "Amon-Ra"],
        "Bengals": ["Burrow", "Joe Burrow", "Chase", "Ja'Marr Chase"],
        "Packers": ["Love", "Jordan Love"],
        "Texans": ["Stroud", "CJ Stroud", "Collins", "Nico Collins"],
    },
}


class TeamNormalizer:
    """Normalize team names across different sources."""

    def __init__(self):
        # Build reverse lookup: any variation -> canonical name
        self._nba_lookup: Dict[str, str] = {}
        self._nfl_lookup: Dict[str, str] = {}
        self._nhl_lookup: Dict[str, str] = {}

        for canonical, variations in NBA_TEAMS.items():
            self._nba_lookup[canonical.lower()] = canonical
            for var in variations:
                self._nba_lookup[var.lower()] = canonical

        for canonical, variations in NFL_TEAMS.items():
            self._nfl_lookup[canonical.lower()] = canonical
            for var in variations:
                self._nfl_lookup[var.lower()] = canonical

        for canonical, variations in NHL_TEAMS.items():
            self._nhl_lookup[canonical.lower()] = canonical
            for var in variations:
                self._nhl_lookup[var.lower()] = canonical

    def normalize(self, team: str, sport: str = None) -> Optional[str]:
        """
        Normalize a team name to its canonical form.

        Args:
            team: Any variation of team name
            sport: Optional sport to narrow search

        Returns:
            Canonical team name or None if not found
        """
        team_lower = team.lower().strip()

        if sport == "NBA" or sport is None:
            if team_lower in self._nba_lookup:
                return self._nba_lookup[team_lower]

        if sport == "NFL" or sport is None:
            if team_lower in self._nfl_lookup:
                return self._nfl_lookup[team_lower]

        if sport == "NHL" or sport is None:
            if team_lower in self._nhl_lookup:
                return self._nhl_lookup[team_lower]

        return None

    def get_all_variations(self, canonical: str, sport: str) -> List[str]:
        """Get all variations of a canonical team name."""
        teams_dict = {"NBA": NBA_TEAMS, "NFL": NFL_TEAMS, "NHL": NHL_TEAMS}.get(sport, {})
        if canonical in teams_dict:
            return [canonical] + teams_dict[canonical]
        return [canonical]

    def teams_match(self, team1: str, team2: str, sport: str = None) -> bool:
        """Check if two team names refer to the same team."""
        norm1 = self.normalize(team1, sport)
        norm2 = self.normalize(team2, sport)
        if norm1 and norm2:
            return norm1 == norm2
        # Fallback to substring matching
        return team1.lower() in team2.lower() or team2.lower() in team1.lower()

    def extract_teams_from_text(self, text: str, sport: str) -> List[str]:
        """Extract team names from text."""
        teams_dict = {"NBA": NBA_TEAMS, "NFL": NFL_TEAMS, "NHL": NHL_TEAMS}.get(sport, {})
        found = set()

        text_lower = text.lower()
        for canonical, variations in teams_dict.items():
            if canonical.lower() in text_lower:
                found.add(canonical)
            for var in variations:
                if var.lower() in text_lower:
                    found.add(canonical)
                    break

        return list(found)

    def extract_players_from_text(self, text: str, sport: str) -> List[str]:
        """Extract player names from text."""
        players_dict = STAR_PLAYERS.get(sport, {})
        found = set()

        text_lower = text.lower()
        for team, players in players_dict.items():
            for player in players:
                if player.lower() in text_lower:
                    found.add(player)

        return list(found)

    def get_abbreviation(self, canonical: str, sport: str) -> Optional[str]:
        """Get the abbreviation for a canonical team name."""
        teams_dict = {"NBA": NBA_TEAMS, "NFL": NFL_TEAMS, "NHL": NHL_TEAMS}.get(sport, {})
        if canonical in teams_dict:
            variations = teams_dict[canonical]
            # First variation is usually the abbreviation
            for var in variations:
                if len(var) <= 3 and var.isupper():
                    return var
        return None


# Singleton
_normalizer: Optional[TeamNormalizer] = None


def get_team_normalizer() -> TeamNormalizer:
    """Get or create team normalizer singleton."""
    global _normalizer
    if _normalizer is None:
        _normalizer = TeamNormalizer()
    return _normalizer
