# Trading Logic & Paper Trading Implementation

## Trading Flow

### 1. News Detection (Every 10 seconds)
- **Nitter**: Polls 35 sources (1 newest tweet each)
- **ESPN**: Fetches 1 article + 10 injuries + 5 game updates
- Creates `NewsEvent` objects with teams, players, impact level

### 2. Fast Filter (Tier 1 - Haiku)
**Purpose**: Quick filter to avoid wasting compute on irrelevant news

**Checks**:
- Is news **tradable**? (affects a market we're monitoring)
- Is news **relevant**? (high enough impact)
- Is news **novel**? (not stale, just broke)

**Output**: `is_tradable: bool, confidence: float`

**If rejected**: Skip to next news event (saves ~$0.01 per call)

### 3. Market Matching
- Match news teams to monitored markets using `TeamNormalizer`
- Only considers markets we're actively monitoring
- Filters by sport (NBA/NFL/SOCCER)

### 4. Priced-In Analysis (Tier 2 - Sonnet)
**Purpose**: Check if news is already priced into the market

**Analyzes**:
- Price movement timing (did price move BEFORE we detected news?)
- Movement magnitude (how significant was the move?)
- Direction consistency (does movement match what news would cause?)
- Historical patterns (what did we learn from past trades?)

**Output**: `is_priced_in: bool, confidence: float, reasoning: str`

**If priced in**: Skip trading (news already reflected in price)

### 5. Trading Decision (Tier 2 - Sonnet)
**Purpose**: Deep analysis and trading decision

**LLM Prompt Includes**:
- News event details (headline, teams, players, impact)
- Current market state (prices, spread, minutes until game)
- Price movement context (price at news, current price, move since news)
- Similar past trades (what worked/didn't work)
- Learning summary (patterns we've learned)
- Current positions (exposure limits)
- Strategy rules (evolved over time)

**LLM Decides**:
- **Action**: BUY_YES, BUY_NO, SKIP, HOLD, EXIT
- **Size**: Number of contracts (based on confidence)
- **Limit Price**: Maximum price willing to pay
- **Reasoning**: Why this decision

**Strategy Rules** (evolved by StrategyEvolver):
- Prioritize high-impact news (injuries to star players)
- Enter when we have information edge (news not priced in)
- Avoid trading within 30 minutes of game start
- Size positions based on confidence
- Learn from past trades

### 6. Order Execution

**Paper Mode** (`_simulate_fill`):
```python
# Immediate fill at limit price
order.status = OrderStatus.FILLED
order.filled_size = order.size
order.avg_fill_price = order.price
```

**Live Mode** (`_place_live_order`):
- Places limit order via Kalshi API
- Order status: OPEN (waiting for fill)
- Periodically checks for fills (`check_live_fills()`)

### 7. Position Management
- Opens position in `PositionManager`
- Records trade in `TradeMemory`
- Logs to database (`DatabaseLogger`)
- Tracks P&L

### 8. Exit Logic (Currently Disabled)
- `entry_only_mode=True` means we never exit positions
- Positions are held until market settles
- P&L calculated at settlement time

## Paper Trading Implementation

### How It Works

**Paper Mode** (`paper_mode=True`):
1. **No Real Orders**: Never calls Kalshi API
2. **Immediate Fills**: Assumes all orders fill instantly at limit price
3. **Real Prices**: Uses real market prices from Kalshi (read-only, no auth needed)
4. **Simulated Execution**: Creates `Order` objects with `FILLED` status immediately

**Key Code** (`executor.py:234-246`):
```python
def _simulate_fill(self, order: Order, market_info: Dict) -> Order:
    """Simulate order fill in paper mode."""
    # For paper trading, we assume immediate fill at limit price
    # In reality, fills depend on liquidity and queue position
    
    order.status = OrderStatus.FILLED
    order.filled_size = order.size
    order.avg_fill_price = order.price
    order.filled_at = datetime.now(timezone.utc)
    
    print(f"[Executor] Paper fill: {order.action} {order.size} {order.side}@{order.price}¢")
    return order
```

### What's Simulated vs Real

**Real**:
- Market prices (from Kalshi API, read-only)
- News detection (actual tweets/articles)
- Market matching (real team names)
- LLM decisions (actual API calls)

**Simulated**:
- Order fills (assumed instant at limit price)
- Order rejections (never happens in paper mode)
- Partial fills (always full fills)
- Queue position (assumed we're first in queue)

### Limitations of Paper Trading

1. **No Slippage**: Assumes we always get limit price
2. **No Rejections**: Orders never rejected (in reality, might be rejected)
3. **No Partial Fills**: Always full fills (reality: might be partial)
4. **No Queue Position**: Assumes immediate fill (reality: might wait in queue)
5. **No Liquidity Issues**: Assumes infinite liquidity (reality: might not be able to fill)

### What Gets Tracked

**In Paper Mode**:
- All trades recorded in `TradeMemory`
- Positions tracked in `PositionManager`
- P&L calculated at settlement
- Performance metrics (win rate, avg P&L)
- Strategy evolution based on outcomes

**Database Logging**:
- Every trade (entry price, size, reasoning)
- Every decision (even if not executed)
- Strategy versions (how rules evolved)
- Performance snapshots (every 5 minutes)
- Source performance (which sources are fastest)

## Example Flow

1. **News Detected**: "LeBron James out with ankle injury"
   - Source: @ShamsCharania
   - Teams: ['LAL']
   - Impact: CRITICAL

2. **Fast Filter**: ✅ Passes (confidence: 0.95)
   - Tradable: Yes (affects Lakers markets)
   - Relevant: Yes (star player injury)
   - Novel: Yes (just broke)

3. **Market Match**: Found market "LAL-WIN-2025-12-23"

4. **Priced-In Check**: ❌ Not priced in (confidence: 0.85)
   - Price hasn't moved yet
   - News just detected

5. **LLM Decision**: BUY_NO (Lakers less likely to win)
   - Size: 50 contracts
   - Limit Price: 45¢
   - Confidence: 0.88
   - Reasoning: "Star player injury significantly reduces win probability..."

6. **Execution** (Paper Mode):
   - Order created: BUY 50 NO @ 45¢
   - **Immediately filled** at 45¢
   - Position opened: -50 NO (short NO = bet against Lakers)
   - Trade recorded in memory

7. **Settlement** (when game ends):
   - Market settles: Lakers lost → NO = 100¢
   - P&L: (100 - 45) * 50 = +$27.50
   - Trade marked as WIN
   - Strategy learns: "Star player injuries → profitable trades"

## Current Configuration

- **Mode**: Entry-only (never exits positions)
- **Markets**: Pre-game only (removed when game starts)
- **Sports**: NBA, NFL, SOCCER (configurable)
- **Evolution**: StrategyEvolver + ReasoningEvolver
- **Risk Limits**: Max $50 per market, $500 total exposure

