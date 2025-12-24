# Cost Optimization Plan: Max $10/Day Budget

## Component Importance Analysis

### 🔴 CRITICAL (Must Keep High Quality)
1. **FastFilterLLM** - Cost: $0.01-0.15/day
   - **Importance**: HIGHEST - Prevents expensive downstream calls
   - **Current**: Haiku (cheap) ✓
   - **Action**: Keep as-is (already optimized)
   - **Impact**: Saves 80-90% by filtering early

2. **LLMStrategist** - Cost: $1.50-15.00/day
   - **Importance**: HIGHEST - Core trading decisions
   - **Current**: Sonnet-4 with 10k thinking → Optimized to 5k thinking
   - **Action**: Keep Sonnet, reduce thinking to 2k-3k, reduce max_tokens to 4k
   - **Impact**: 60-70% cost reduction while maintaining quality

### 🟡 HIGH (Important but Can Optimize)
3. **PricedInAnalyzer** - Cost: $4.00-30.00/day
   - **Importance**: HIGH - Prevents trading on already-priced-in news
   - **Current**: Sonnet-4 with 4k thinking → Optimized to 2k thinking
   - **Action**: Use Haiku for simple cases (no price movement), Sonnet only for complex
   - **Impact**: 70-90% cost reduction (most cases are simple)

### 🟢 MEDIUM (Can Reduce Frequency/Quality)
4. **StrategyEvolver** - Cost: $0.90-1.80/day
   - **Importance**: MEDIUM - Improves strategy over time
   - **Current**: Every 4 hours (6x/day) with 10k thinking → Optimized to 5k thinking
   - **Action**: Reduce frequency to every 8-12 hours, reduce thinking to 2k-3k
   - **Impact**: 60-75% cost reduction

5. **ReasoningEvolver** - Cost: $0.10-0.40/day
   - **Importance**: LOW-MEDIUM - Meta-learning, nice-to-have
   - **Current**: Periodic with 5k thinking
   - **Action**: Reduce frequency or disable in simple mode
   - **Impact**: Can save 100% if disabled

## Optimization Strategy for $10/Day Budget

### Target Cost Breakdown
- FastFilterLLM: $0.10/day (keep as-is)
- LLMStrategist: $3.00-5.00/day (reduced thinking, keep Sonnet)
- PricedInAnalyzer: $1.00-3.00/day (use Haiku for 80% of cases)
- StrategyEvolver: $0.30-0.60/day (reduce frequency + thinking)
- ReasoningEvolver: $0.00/day (disable in simple mode)
- **Total: ~$4.40-8.70/day** ✅ Under $10/day

### Implementation Plan

#### Phase 1: Quick Wins (Immediate 60-70% reduction)
1. **PricedInAnalyzer**: Use Haiku for simple cases
   - If price movement < 2 cents in last 10 min → Use Haiku
   - If price movement > 2 cents → Use Sonnet with reduced thinking
   - **Savings**: ~70% of PricedInAnalyzer costs

2. **LLMStrategist**: Reduce thinking budget
   - From 5k → 2k-3k tokens (still deep thinking)
   - Reduce max_tokens from 8k → 4k
   - **Savings**: ~50% of Strategist costs

3. **StrategyEvolver**: Reduce frequency
   - From every 4 hours → every 12 hours (2x/day instead of 6x/day)
   - Reduce thinking from 5k → 2k-3k
   - **Savings**: ~70% of Evolver costs

#### Phase 2: Conditional Optimization (Additional 20-30% reduction)
4. **Conditional Thinking**: Only use extended thinking for high-confidence opportunities
   - If fast filter confidence < 0.85 → Use simple mode (no thinking)
   - If fast filter confidence >= 0.85 → Use extended thinking
   - **Savings**: ~40% of Strategist thinking costs

5. **Skip PricedInAnalyzer** for obvious cases
   - If price hasn't moved at all → Skip analysis (assume not priced in)
   - If price moved > 10 cents → Skip (obviously priced in)
   - **Savings**: ~20% of PricedInAnalyzer calls

#### Phase 3: Advanced (Optional, if still over budget)
6. **Response Caching**: Cache similar analyses
   - Cache priced-in analysis for similar price patterns
   - Cache strategist decisions for similar news events
   - **Savings**: ~15-25% of total calls

## Recommended Configuration for $10/Day Budget

```bash
# Critical: Keep high quality
export STRATEGIST_MODEL="claude-sonnet-4-20250514"  # Keep Sonnet for quality
export STRATEGIST_THINKING_BUDGET=3000              # Reduced from 5k
export STRATEGIST_MAX_TOKENS=4000                   # Reduced from 8k

# High: Optimize aggressively
export PRICED_IN_MODEL="claude-3-haiku-20240307"   # Use Haiku (90% cheaper)
export PRICED_IN_THINKING_BUDGET=0                 # Haiku doesn't support thinking
export PRICED_IN_MAX_TOKENS=2000                   # Reduced

# Medium: Reduce frequency
export EVOLVER_INTERVAL_HOURS=12                    # Every 12h instead of 4h
export EVOLVER_THINKING_BUDGET=2000                 # Reduced from 5k
export EVOLVER_MAX_TOKENS=4000                      # Reduced from 8k

# Low: Disable or reduce
export REASONING_EVOLVER_ENABLED=false              # Disable in simple mode

# Filtering: More aggressive
export FAST_FILTER_MIN_CONFIDENCE=0.80              # Higher threshold (filter more)
```

## Expected Results

**Before Optimization:**
- Daily cost: $6.50 - $47.35/day
- Average: ~$20/day

**After Optimization:**
- Daily cost: $4.40 - $8.70/day
- Average: ~$6/day
- **Savings: 70-85%**

## Risk Assessment

### Low Risk Optimizations ✓
- Reduce thinking budgets (still deep thinking, just more focused)
- Use Haiku for PricedInAnalyzer (simple cases don't need Sonnet)
- Reduce StrategyEvolver frequency (still evolves, just slower)
- Increase fast filter threshold (filters low-quality news)

### Medium Risk Optimizations ⚠️
- Reduce Strategist thinking too much (might miss edge cases)
- Disable ReasoningEvolver (loses meta-learning capability)

### Monitoring Recommendations
- Track win rate before/after optimization
- Monitor if decision quality degrades
- Adjust thinking budgets if needed

## Implementation Priority

1. **Immediate** (5 min): Apply Phase 1 optimizations
2. **Short-term** (30 min): Implement conditional thinking
3. **Medium-term** (2-3 hours): Add response caching if needed

