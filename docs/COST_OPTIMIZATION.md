# Claude API Cost Optimization Guide

## Current Cost Breakdown

### High-Cost Components (Sonnet-4 with Extended Thinking)

1. **LLMStrategist** (Main Trading Decisions)
   - Model: `claude-sonnet-4-20250514`
   - Thinking Budget: 10,000 tokens
   - Max Tokens: 16,000
   - Frequency: Every tradable news event (~10-50/day)
   - **Cost per call: ~$0.15-0.30** (with thinking)

2. **PricedInAnalyzer** (Price Movement Analysis)
   - Model: `claude-sonnet-4-20250514`
   - Thinking Budget: 4,000 tokens
   - Max Tokens: 5,000
   - Frequency: Every news event per market (~50-200/day)
   - **Cost per call: ~$0.08-0.15** (with thinking)

3. **StrategyEvolver** (Strategy Evolution)
   - Model: `claude-sonnet-4-20250514`
   - Thinking Budget: 10,000 tokens
   - Max Tokens: 16,000
   - Frequency: Every 4 hours (~6/day)
   - **Cost per call: ~$0.15-0.30**

4. **ReasoningEvolver** (Meta-Learning)
   - Model: `claude-sonnet-4-20250514`
   - Thinking Budget: 5,000 tokens
   - Max Tokens: 4,000
   - Frequency: Periodic (~1-2/day)
   - **Cost per call: ~$0.10-0.20**

### Low-Cost Components (Haiku)

1. **FastFilterLLM** ✓
   - Model: `claude-3-haiku-20240307`
   - Max Tokens: 200
   - Frequency: Every news event (~100-500/day)
   - **Cost per call: ~$0.0001-0.0003**

2. **NewsMonitor Team Extraction** ✓
   - Model: `claude-3-haiku-20240307`
   - Max Tokens: 10-50
   - Frequency: Occasional (~10-50/day)
   - **Cost per call: ~$0.0001**

## Estimated Daily Costs

**Current (with Sonnet-4 + Thinking):**
- LLMStrategist: $1.50 - $15.00/day
- PricedInAnalyzer: $4.00 - $30.00/day
- StrategyEvolver: $0.90 - $1.80/day
- ReasoningEvolver: $0.10 - $0.40/day
- FastFilterLLM: $0.01 - $0.15/day
- **Total: ~$6.50 - $47.35/day**

**Optimized (with reduced thinking + Haiku where possible):**
- LLMStrategist: $0.30 - $3.00/day (reduce thinking budget)
- PricedInAnalyzer: $0.20 - $1.50/day (use Haiku or reduce thinking)
- StrategyEvolver: $0.30 - $0.60/day (reduce thinking budget)
- ReasoningEvolver: $0.05 - $0.10/day (reduce thinking budget)
- FastFilterLLM: $0.01 - $0.15/day (unchanged)
- **Total: ~$0.86 - $5.35/day** (85-90% reduction)

## Optimization Strategies

### 1. Reduce Thinking Budgets
- **Current**: 10k tokens for strategist
- **Optimized**: 2k-5k tokens (still deep thinking, but more focused)
- **Savings**: 50-80% per call

### 2. Use Haiku for Simpler Decisions
- **PricedInAnalyzer**: Can use Haiku for simple cases, Sonnet only for complex
- **Exit Decisions**: Use Haiku (simpler than entry decisions)
- **Savings**: 90%+ per call

### 3. Reduce Max Tokens
- **Current**: 16k tokens for strategist
- **Optimized**: 4k-8k tokens (sufficient for most decisions)
- **Savings**: 30-50% per call

### 4. Add Response Caching
- Cache similar news events (same teams, similar headlines)
- Cache priced-in analysis for similar price patterns
- **Savings**: 20-40% of calls

### 5. Reduce Call Frequency
- Increase fast filter confidence threshold (filter more aggressively)
- Skip priced-in analysis if price hasn't moved significantly
- **Savings**: 30-50% of calls

### 6. Conditional Thinking
- Only use extended thinking for high-confidence opportunities
- Use simple mode for low-confidence or routine decisions
- **Savings**: 50-70% of thinking costs

## Implementation Priority

1. **High Impact, Easy**:
   - Reduce thinking budgets (5 min)
   - Reduce max_tokens (5 min)
   - Add environment variables for easy tuning (10 min)

2. **High Impact, Medium Effort**:
   - Use Haiku for PricedInAnalyzer simple cases (30 min)
   - Conditional thinking based on confidence (30 min)
   - Skip priced-in analysis for obvious cases (20 min)

3. **Medium Impact, Higher Effort**:
   - Add response caching (2-3 hours)
   - Optimize prompts to be shorter (1-2 hours)

## Environment Variables for Cost Control

Add these to easily tune costs:

```bash
# Model selection
export STRATEGIST_MODEL="claude-sonnet-4-20250514"  # or "claude-3-haiku-20240307"
export PRICED_IN_MODEL="claude-sonnet-4-20250514"   # or "claude-3-haiku-20240307"

# Thinking budgets
export STRATEGIST_THINKING_BUDGET=5000  # Default: 10000
export PRICED_IN_THINKING_BUDGET=2000   # Default: 4000
export EVOLVER_THINKING_BUDGET=5000     # Default: 10000

# Max tokens
export STRATEGIST_MAX_TOKENS=8000       # Default: 16000
export PRICED_IN_MAX_TOKENS=3000       # Default: 5000

# Conditional thinking
export USE_THINKING_MIN_CONFIDENCE=0.8  # Only use thinking for high-confidence opportunities

# Fast filter threshold
export FAST_FILTER_MIN_CONFIDENCE=0.75  # Default: 0.7 (filter more aggressively)
```

