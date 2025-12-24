"""
Order Executor - Places and tracks orders on Kalshi.

Handles:
1. Order placement (live or paper)
2. Order monitoring and fill detection
3. Order cancellation
4. Integration with position manager
"""
import time
from datetime import datetime, timezone
from typing import Dict, List, Optional, Any, Tuple
from dataclasses import dataclass, field
from enum import Enum

from .positions import PositionManager, get_position_manager
from .memory import TradeMemory, TradeRecord, OutcomeStatus, get_trade_memory
from .strategist import TradeDecision, TradeAction


class OrderStatus(str, Enum):
    """Order status."""
    PENDING = "pending"
    OPEN = "open"
    FILLED = "filled"
    PARTIALLY_FILLED = "partially_filled"
    CANCELLED = "cancelled"
    EXPIRED = "expired"
    REJECTED = "rejected"


@dataclass
class Order:
    """An order placed on Kalshi."""
    order_id: str
    ticker: str
    side: str  # 'yes' or 'no'
    action: str  # 'buy' or 'sell'
    size: int
    price: int  # Limit price in cents

    # Status
    status: OrderStatus = OrderStatus.PENDING
    filled_size: int = 0
    avg_fill_price: int = 0

    # Timing
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    filled_at: Optional[datetime] = None

    # Link to decision
    trade_id: str = ""
    decision_reasoning: str = ""


class OrderExecutor:
    """
    Executes trading decisions.

    Supports both live trading (via Kalshi API) and paper trading.
    """

    def __init__(
        self,
        kalshi_client=None,
        position_manager: PositionManager = None,
        memory: TradeMemory = None,
        paper_mode: bool = True,
    ):
        self.client = kalshi_client
        self.positions = position_manager or get_position_manager()
        self.memory = memory or get_trade_memory()
        self.paper_mode = paper_mode

        # Track orders
        self.orders: Dict[str, Order] = {}
        self.order_counter = 0

        # Paper trading fill simulation
        self.paper_fills_enabled = True

    def execute_decision(
        self,
        decision: TradeDecision,
        market_info: Dict,
    ) -> Optional[Order]:
        """
        Execute a trading decision.

        Args:
            decision: The LLM's trade decision
            market_info: Current market state (ticker, title, sport, teams, prices)

        Returns:
            Order object if order was placed
        """
        if decision.action == TradeAction.SKIP:
            return None

        if decision.action == TradeAction.HOLD:
            return None

        if decision.action == TradeAction.EXIT:
            return self._execute_exit(decision, market_info)

        # Buy action
        return self._execute_buy(decision, market_info)

    def _execute_buy(
        self,
        decision: TradeDecision,
        market_info: Dict,
    ) -> Optional[Order]:
        """Execute a buy order."""
        ticker = decision.ticker
        size = decision.size
        limit_price = decision.limit_price

        if size <= 0:
            return None

        # Determine side
        if decision.action == TradeAction.BUY_YES:
            side = 'yes'
            action = 'buy'
            price = limit_price or market_info.get('yes_ask', 50)
        else:  # BUY_NO
            side = 'no'
            action = 'buy'
            price = limit_price or market_info.get('no_ask', 50)

        # Check if we can open position
        can_open, reason = self.positions.can_open_position(ticker, size, price)
        if not can_open:
            print(f"[Executor] Cannot place order: {reason}")
            return None

        # Create order
        self.order_counter += 1
        order_id = f"order_{self.order_counter}_{int(time.time())}"

        order = Order(
            order_id=order_id,
            ticker=ticker,
            side=side,
            action=action,
            size=size,
            price=price,
            trade_id=f"trade_{self.order_counter}_{int(time.time())}",
            decision_reasoning=decision.reasoning,
        )

        self.orders[order_id] = order

        if self.paper_mode:
            # Simulate fill in paper mode
            order = self._simulate_fill(order, market_info)
        else:
            # Place live order
            order = self._place_live_order(order)

        # If filled, update positions and memory
        if order.status == OrderStatus.FILLED:
            self._record_fill(order, decision, market_info)

        return order

    def _execute_exit(
        self,
        decision: TradeDecision,
        market_info: Dict,
    ) -> Optional[Order]:
        """Execute an exit (sell) order."""
        ticker = decision.ticker
        position = self.positions.get_position(ticker)

        if not position:
            print(f"[Executor] No position to exit for {ticker}")
            return None

        # Determine exit price
        if position.side == 'yes':
            exit_price = market_info.get('yes_bid', 50)
            side = 'yes'
            action = 'sell'
        else:
            exit_price = market_info.get('no_bid', 50)
            side = 'no'
            action = 'sell'

        # Create order
        self.order_counter += 1
        order_id = f"order_{self.order_counter}_{int(time.time())}"

        order = Order(
            order_id=order_id,
            ticker=ticker,
            side=side,
            action=action,
            size=position.size,
            price=exit_price,
            trade_id=position.trade_id,
            decision_reasoning=decision.reasoning,
        )

        self.orders[order_id] = order

        if self.paper_mode:
            order = self._simulate_fill(order, market_info)
        else:
            order = self._place_live_order(order)

        # If filled, close position
        if order.status == OrderStatus.FILLED:
            pnl = self.positions.close_position(
                ticker,
                exit_price=order.avg_fill_price,
                reason=decision.reasoning[:100],
            )

            # Update memory
            if pnl is not None:
                self.memory.update_trade_outcome(
                    trade_id=position.trade_id,
                    status=OutcomeStatus.WIN if pnl > 0 else OutcomeStatus.LOSS,
                    exit_price=order.avg_fill_price,
                    pnl_cents=pnl,
                    was_correct=pnl > 0,
                    exit_reason=decision.reasoning,
                )

        return order

    def _simulate_fill(self, order: Order, market_info: Dict) -> Order:
        """Simulate order fill in paper mode."""
        # For paper trading, we assume immediate fill at limit price
        # In reality, fills depend on liquidity and queue position

        order.status = OrderStatus.FILLED
        order.filled_size = order.size
        order.avg_fill_price = order.price
        order.filled_at = datetime.now(timezone.utc)

        print(f"[Executor] Paper fill: {order.action} {order.size} {order.side}@{order.price}¢ on {order.ticker}")

        return order

    def _place_live_order(self, order: Order) -> Order:
        """Place order via Kalshi API."""
        if not self.client:
            print("[Executor] No Kalshi client - cannot place live order")
            order.status = OrderStatus.REJECTED
            return order

        try:
            response = self.client.create_order(
                ticker=order.ticker,
                side=order.side,
                action=order.action,
                count=order.size,
                type='limit',
                yes_price=order.price if order.side == 'yes' else None,
                no_price=order.price if order.side == 'no' else None,
            )

            kalshi_order_id = response.get('order', {}).get('order_id')
            if kalshi_order_id:
                order.order_id = kalshi_order_id
                order.status = OrderStatus.OPEN
                print(f"[Executor] Live order placed: {kalshi_order_id}")
            else:
                order.status = OrderStatus.REJECTED
                print(f"[Executor] Order rejected: {response}")

        except Exception as e:
            print(f"[Executor] Error placing order: {e}")
            order.status = OrderStatus.REJECTED

        return order

    def _record_fill(
        self,
        order: Order,
        decision: TradeDecision,
        market_info: Dict,
    ):
        """Record a fill in positions and memory."""
        # Open position
        position = self.positions.open_position(
            ticker=order.ticker,
            title=market_info.get('title', order.ticker),
            sport=market_info.get('sport', 'unknown'),
            teams=market_info.get('teams', []),
            side=order.side,
            size=order.filled_size,
            price=order.avg_fill_price,
            trade_id=order.trade_id,
        )

        # Record trade in memory
        trade_record = TradeRecord(
            trade_id=order.trade_id,
            timestamp=datetime.now(timezone.utc),
            ticker=order.ticker,
            sport=market_info.get('sport', 'unknown'),
            teams=market_info.get('teams', []),
            game_time=market_info.get('game_time'),
            action=f"{order.action}_{order.side}",
            size=order.filled_size,
            entry_price=order.avg_fill_price,
            limit_price=order.price,
            news_events=decision.news_events,
            market_price_yes=market_info.get('yes_bid', 50),
            market_price_no=market_info.get('no_bid', 50),
            spread=market_info.get('spread', 10),
            reasoning=decision.reasoning,
            confidence=decision.confidence,
            strategy_version="",
            strategy_rules_applied=[],
        )

        self.memory.record_trade(trade_record)

    def check_live_fills(self) -> List[Order]:
        """Check for fills on live orders."""
        if self.paper_mode or not self.client:
            return []

        filled_orders = []

        for order_id, order in list(self.orders.items()):
            if order.status not in [OrderStatus.OPEN, OrderStatus.PARTIALLY_FILLED]:
                continue

            try:
                response = self.client.get_order(order_id)
                kalshi_order = response.get('order', {})

                status = kalshi_order.get('status', 'unknown')
                filled_count = kalshi_order.get('filled_count', 0)

                if status == 'closed' and filled_count > 0:
                    order.status = OrderStatus.FILLED
                    order.filled_size = filled_count
                    order.avg_fill_price = kalshi_order.get('price', order.price)
                    order.filled_at = datetime.now(timezone.utc)
                    filled_orders.append(order)

                elif status == 'cancelled':
                    order.status = OrderStatus.CANCELLED

                elif status == 'expired':
                    order.status = OrderStatus.EXPIRED

            except Exception as e:
                print(f"[Executor] Error checking order {order_id}: {e}")

        return filled_orders

    def cancel_order(self, order_id: str) -> bool:
        """Cancel an open order."""
        if order_id not in self.orders:
            return False

        order = self.orders[order_id]

        if order.status not in [OrderStatus.OPEN, OrderStatus.PENDING]:
            return False

        if self.paper_mode:
            order.status = OrderStatus.CANCELLED
            return True

        if self.client:
            try:
                self.client.cancel_order(order_id)
                order.status = OrderStatus.CANCELLED
                return True
            except Exception as e:
                print(f"[Executor] Error cancelling order: {e}")
                return False

        return False

    def cancel_all_orders(self) -> int:
        """Cancel all open orders."""
        cancelled = 0
        for order_id in list(self.orders.keys()):
            if self.cancel_order(order_id):
                cancelled += 1
        return cancelled

    def get_open_orders(self) -> List[Order]:
        """Get all open orders."""
        return [
            o for o in self.orders.values()
            if o.status in [OrderStatus.OPEN, OrderStatus.PENDING, OrderStatus.PARTIALLY_FILLED]
        ]

    def get_stats(self) -> Dict:
        """Get executor stats."""
        orders_by_status = {}
        for order in self.orders.values():
            status = order.status.value
            orders_by_status[status] = orders_by_status.get(status, 0) + 1

        return {
            'total_orders': len(self.orders),
            'paper_mode': self.paper_mode,
            'orders_by_status': orders_by_status,
        }


# Singleton
_executor: Optional[OrderExecutor] = None

def get_executor(**kwargs) -> OrderExecutor:
    """Get or create executor singleton."""
    global _executor
    if _executor is None:
        _executor = OrderExecutor(**kwargs)
    return _executor
