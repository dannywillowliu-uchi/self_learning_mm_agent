# Setup Guide for Paper Trading

## Prerequisites

1. **Docker Desktop** - For Nitter instance
2. **Python 3.8+** - For running the system
3. **Environment Variables** - API keys and configuration

## Quick Start

### 1. Start Nitter Instance

```bash
cd deploy/nitter
docker compose up -d
```

Verify it's running:
```bash
curl http://localhost:8080/ShamsCharania/rss
```

### 2. Install Dependencies

```bash
cd simple_evolution
pip install -r requirements.txt
```

### 3. Set Environment Variables

**Required:**
```bash
export ANTHROPIC_API_KEY=your_anthropic_api_key
```

**Optional (for paper trading, defaults are fine):**
```bash
export PAPER_MODE=true  # Default: true
export SPORTS_FILTER=NBA  # Default: NBA,NFL,SOCCER
export MARKETS_LIMIT=50  # Default: 50
export NITTER_BASE_URL=http://localhost:8080  # Default: http://localhost:8080
export NEWS_POLL_INTERVAL=10  # Default: 10 seconds
```

### 4. Check Readiness

```bash
python check_readiness.py
```

This will verify:
- Environment variables are set
- Nitter is accessible
- All imports work
- Components can initialize

### 5. Run Paper Trading

```bash
python run_simple_evolution.py
```

## What's Configured

### News Sources (35 total)
- **Tier 1**: @ShamsCharania, @TheSteinLine
- **Tier 2**: @ESPNNBA, @wojespn, @mcten + 30 NBA team accounts

### Polling
- **Nitter**: 1 tweet per source (35 sources) = 35 tweets per poll
- **ESPN**: 1 article + 10 injuries + 5 game updates = 16 items per poll
- **Frequency**: Every 10 seconds
- **Total**: ~50 items per poll cycle

### Trading System
- **Mode**: Paper trading (no real money)
- **Focus**: Pre-game markets only
- **Entry-only**: Only enters positions, never exits
- **Sports**: NBA, NFL, SOCCER (configurable)
- **Evolution**: StrategyEvolver + ReasoningEvolver

### LLM Pipeline
1. **FastFilterLLM** (Haiku) - Quick filter for tradable/relevant/novel news
2. **PricedInAnalyzer** (Sonnet) - Check if news already priced in
3. **LLMStrategist** (Sonnet) - Thorough analysis and trading decisions

### Database Logging
- **Trades**: All trade records
- **Decisions**: All LLM decisions (even if not executed)
- **Strategy Evolution**: Strategy version history
- **Performance**: Snapshots every 5 minutes
- **Source Performance**: Which sources are fastest

## Troubleshooting

### Nitter not accessible
```bash
# Check if containers are running
docker compose -f deploy/nitter/docker-compose.yml ps

# Check logs
docker compose -f deploy/nitter/docker-compose.yml logs nitter

# Restart if needed
docker compose -f deploy/nitter/docker-compose.yml restart
```

### Missing API Key
```bash
export ANTHROPIC_API_KEY=your_key_here
```

### Import Errors
```bash
# Make sure you're in simple_evolution directory
cd simple_evolution

# Reinstall dependencies
pip install -r requirements.txt
```

### No Markets Found
- Check if markets exist for your sports filter
- Try increasing MARKETS_LIMIT
- Check Kalshi API is accessible (for market data)

## Monitoring

The system prints status every minute:
- Markets monitored
- Decisions made
- Trades executed
- Win rate
- P&L

Database files are in `data/`:
- `simple_evolution.db` - Trade memory
- `simple_evolution_log.db` - All logs
- `source_performance.db` - Source speed metrics

