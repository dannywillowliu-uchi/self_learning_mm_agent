# Simple Trade Evolution

## Core Components

- engine.py - Trading engine
- strategist.py - LLM trading decisions
- evolver.py - StrategyEvolver (parameter evolution)
- memory.py - Trade memory
- news_monitor.py - ESPN news monitoring
- executor.py - Trade execution
- positions.py - Position management
- fast_filter.py - Two-tier LLM filtering
- teams.py - Team normalization
- types.py - Type definitions
- api/client.py - Kalshi API client

## Features

- Injury news trading (ESPN + Nitter RSS)
- Parameter evolution (StrategyEvolver)
- Strategy rule evolution (text-based)
- Paper trading support

