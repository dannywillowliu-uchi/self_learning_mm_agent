"""
Position Manager - Track positions across 50+ markets.

Handles:
1. Position tracking for all active markets
2. Risk limit enforcement
3. P&L calculation
4. Position aging (how long we've held)
"""
import os
import json
from datetime import datetime, timezone, timedelta
from typing import Dict, List, Optional, Any, Tuple
from dataclasses import dataclass, field, asdict
from pathlib import Path

from .memory import TradeRecord


@dataclass
class MarketPosition:
    """Position in a single market."""
    ticker: str
    title: str
    sport: str
    teams: List[str]

    # Position details
    side: str  # 'yes' or 'no'
    size: int  # Number of contracts
    avg_entry_price: int  # Average entry price in cents
    entry_time: datetime

    # Current state
    current_price: int = 50  # Last known price
    unrealized_pnl_cents: int = 0

    # Related trade
    trade_id: str = ""

    @property
    def value_cents(self) -> int:
        """Current position value."""
        return self.size * self.current_price

    @property
    def cost_cents(self) -> int:
        """Original cost."""
        return self.size * self.avg_entry_price

    @property
    def minutes_held(self) -> float:
        """How long we've held this position."""
        return (datetime.now(timezone.utc) - self.entry_time).total_seconds() / 60

    def update_price(self, new_price: int):
        """Update current price and calculate unrealized P&L."""
        self.current_price = new_price
        if self.side == 'yes':
            self.unrealized_pnl_cents = (new_price - self.avg_entry_price) * self.size
        else:
            # For NO positions, we profit when YES price goes down
            self.unrealized_pnl_cents = (self.avg_entry_price - new_price) * self.size

    def to_dict(self) -> Dict:
        return {
            **asdict(self),
            'entry_time': self.entry_time.isoformat(),
        }

    @classmethod
    def from_dict(cls, data: Dict) -> 'MarketPosition':
        data = data.copy()
        data['entry_time'] = datetime.fromisoformat(data['entry_time'])
        return cls(**data)


class PositionManager:
    """
    Manages positions across all markets.

    Provides:
    - Real-time position tracking
    - Risk limit enforcement
    - Aggregated P&L
    - Position aging
    """

    def __init__(
        self,
        storage_path: str = "positions.json",
        max_position_per_market: int = 5000,  # $50 in cents
        max_total_exposure: int = 50000,  # $500 in cents
        max_markets: int = 50,
    ):
        self.storage_path = Path(storage_path)
        self.max_position_per_market = max_position_per_market
        self.max_total_exposure = max_total_exposure
        self.max_markets = max_markets

        # Positions by ticker
        self.positions: Dict[str, MarketPosition] = {}

        # Closed positions (for history)
        self.closed_positions: List[Dict] = []

        # Stats
        self.realized_pnl_cents: int = 0
        self.total_trades: int = 0

        self._load()

    def _load(self):
        """Load positions from disk."""
        if not self.storage_path.exists():
            return

        try:
            with open(self.storage_path) as f:
                data = json.load(f)

            for pos_data in data.get('positions', []):
                pos = MarketPosition.from_dict(pos_data)
                self.positions[pos.ticker] = pos

            self.closed_positions = data.get('closed_positions', [])[-100:]  # Keep last 100
            self.realized_pnl_cents = data.get('realized_pnl_cents', 0)
            self.total_trades = data.get('total_trades', 0)

            print(f"[PositionManager] Loaded {len(self.positions)} open positions")

        except Exception as e:
            print(f"[PositionManager] Error loading: {e}")

    def _save(self):
        """Save positions to disk."""
        data = {
            'positions': [p.to_dict() for p in self.positions.values()],
            'closed_positions': self.closed_positions[-100:],
            'realized_pnl_cents': self.realized_pnl_cents,
            'total_trades': self.total_trades,
        }

        with open(self.storage_path, 'w') as f:
            json.dump(data, f, indent=2)

    def get_position(self, ticker: str) -> Optional[MarketPosition]:
        """Get position for a ticker."""
        return self.positions.get(ticker)

    def get_all_positions(self) -> Dict[str, MarketPosition]:
        """Get all open positions."""
        return self.positions.copy()

    def get_position_map(self) -> Dict[str, int]:
        """Get map of ticker -> net position (contracts)."""
        return {
            ticker: pos.size * (1 if pos.side == 'yes' else -1)
            for ticker, pos in self.positions.items()
        }

    def get_total_exposure(self) -> int:
        """Get total exposure in cents."""
        return sum(pos.value_cents for pos in self.positions.values())

    def get_total_unrealized_pnl(self) -> int:
        """Get total unrealized P&L in cents."""
        return sum(pos.unrealized_pnl_cents for pos in self.positions.values())

    def can_open_position(self, ticker: str, size: int, price: int) -> Tuple[bool, str]:
        """Check if we can open a new position."""
        # Check if already have position in this market
        if ticker in self.positions:
            return False, "Already have position in this market"

        # Check market limit
        if len(self.positions) >= self.max_markets:
            return False, f"At max markets limit ({self.max_markets})"

        # Check position size limit
        position_value = size * price
        if position_value > self.max_position_per_market:
            return False, f"Position value ${position_value/100:.2f} exceeds max ${self.max_position_per_market/100:.2f}"

        # Check total exposure
        new_total = self.get_total_exposure() + position_value
        if new_total > self.max_total_exposure:
            return False, f"Would exceed total exposure limit ${self.max_total_exposure/100:.2f}"

        return True, "OK"

    def open_position(
        self,
        ticker: str,
        title: str,
        sport: str,
        teams: List[str],
        side: str,
        size: int,
        price: int,
        trade_id: str = "",
    ) -> Optional[MarketPosition]:
        """Open a new position."""
        # Validate
        can_open, reason = self.can_open_position(ticker, size, price)
        if not can_open:
            print(f"[PositionManager] Cannot open position: {reason}")
            return None

        position = MarketPosition(
            ticker=ticker,
            title=title,
            sport=sport,
            teams=teams,
            side=side,
            size=size,
            avg_entry_price=price,
            entry_time=datetime.now(timezone.utc),
            current_price=price,
            trade_id=trade_id,
        )

        self.positions[ticker] = position
        self.total_trades += 1
        self._save()

        print(f"[PositionManager] Opened: {side.upper()} {size}@{price}¢ on {ticker}")
        return position

    def close_position(
        self,
        ticker: str,
        exit_price: int,
        reason: str = "",
    ) -> Optional[int]:
        """Close a position and return realized P&L."""
        if ticker not in self.positions:
            return None

        position = self.positions[ticker]

        # Calculate P&L
        if position.side == 'yes':
            pnl = (exit_price - position.avg_entry_price) * position.size
        else:
            pnl = (position.avg_entry_price - exit_price) * position.size

        # Record closed position
        self.closed_positions.append({
            **position.to_dict(),
            'exit_price': exit_price,
            'exit_time': datetime.now(timezone.utc).isoformat(),
            'realized_pnl': pnl,
            'reason': reason,
        })

        self.realized_pnl_cents += pnl

        # Remove from active positions
        del self.positions[ticker]
        self._save()

        print(f"[PositionManager] Closed {ticker}: P&L ${pnl/100:.2f} ({reason})")
        return pnl

    def update_prices(self, prices: Dict[str, int]):
        """Update current prices for positions."""
        for ticker, price in prices.items():
            if ticker in self.positions:
                self.positions[ticker].update_price(price)
        self._save()

    def get_positions_by_sport(self, sport: str) -> List[MarketPosition]:
        """Get positions for a specific sport."""
        return [p for p in self.positions.values() if p.sport == sport]

    def get_old_positions(self, min_minutes: int = 120) -> List[MarketPosition]:
        """Get positions held longer than min_minutes."""
        return [
            p for p in self.positions.values()
            if p.minutes_held >= min_minutes
        ]

    def get_losing_positions(self, min_loss_cents: int = 500) -> List[MarketPosition]:
        """Get positions with significant losses."""
        return [
            p for p in self.positions.values()
            if p.unrealized_pnl_cents < -min_loss_cents
        ]

    def get_stats(self) -> Dict:
        """Get position manager stats."""
        positions_by_sport = {}
        for p in self.positions.values():
            if p.sport not in positions_by_sport:
                positions_by_sport[p.sport] = 0
            positions_by_sport[p.sport] += 1

        return {
            'open_positions': len(self.positions),
            'total_exposure_cents': self.get_total_exposure(),
            'unrealized_pnl_cents': self.get_total_unrealized_pnl(),
            'realized_pnl_cents': self.realized_pnl_cents,
            'total_trades': self.total_trades,
            'positions_by_sport': positions_by_sport,
            'max_position_per_market': self.max_position_per_market,
            'max_total_exposure': self.max_total_exposure,
            'max_markets': self.max_markets,
        }

    def get_summary(self) -> str:
        """Get human-readable summary."""
        lines = ["=== POSITION SUMMARY ==="]
        lines.append(f"Open positions: {len(self.positions)}")
        lines.append(f"Total exposure: ${self.get_total_exposure()/100:.2f}")
        lines.append(f"Unrealized P&L: ${self.get_total_unrealized_pnl()/100:.2f}")
        lines.append(f"Realized P&L: ${self.realized_pnl_cents/100:.2f}")

        if self.positions:
            lines.append("\n--- Open Positions ---")
            for ticker, pos in self.positions.items():
                lines.append(
                    f"  {ticker}: {pos.side.upper()} {pos.size}@{pos.avg_entry_price}¢ "
                    f"(now {pos.current_price}¢, P&L: ${pos.unrealized_pnl_cents/100:.2f}, "
                    f"{pos.minutes_held:.0f}min)"
                )

        return "\n".join(lines)


# Singleton
_manager: Optional[PositionManager] = None

def get_position_manager(**kwargs) -> PositionManager:
    """Get or create position manager singleton."""
    global _manager
    if _manager is None:
        _manager = PositionManager(**kwargs)
    return _manager
