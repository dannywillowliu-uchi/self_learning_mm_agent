#!/bin/bash
# Cost Optimization: Max $10/Day Budget
# This configuration targets ~$4-8/day average cost

# ============================================================================
# CRITICAL COMPONENTS (Keep High Quality)
# ============================================================================

# LLMStrategist - Core trading decisions (HIGHEST IMPORTANCE)
export STRATEGIST_MODEL="claude-sonnet-4-20250514"  # Keep Sonnet for quality
export STRATEGIST_THINKING_BUDGET=3000              # Reduced: 3k tokens (was 10k)
export STRATEGIST_MAX_TOKENS=4000                   # Reduced: 4k tokens (was 16k)
export USE_THINKING_MIN_CONFIDENCE=0.85             # Only use thinking for high-confidence opportunities

# FastFilterLLM - Prevents expensive calls (ALREADY OPTIMIZED)
export FAST_FILTER_MODEL="claude-3-haiku-20240307"  # Keep Haiku (cheap)
export FAST_FILTER_MIN_CONFIDENCE=0.80              # Higher threshold (filter more aggressively)

# ============================================================================
# HIGH IMPORTANCE (Optimize Aggressively)
# ============================================================================

# PricedInAnalyzer - Price movement analysis
export PRICED_IN_MODEL="claude-sonnet-4-20250514"   # Default model
export PRICED_IN_HAIKU_MODEL="claude-3-haiku-20240307"  # Use for simple cases
export PRICED_IN_THINKING_BUDGET=2000               # Reduced: 2k tokens (was 4k)
export PRICED_IN_MAX_TOKENS=2000                    # Reduced: 2k tokens (was 5k)
export PRICED_IN_SKIP_THRESHOLD=10.0                # Skip analysis if price moved >10 cents
export PRICED_IN_SIMPLE_THRESHOLD=2.0               # Use Haiku if price moved <2 cents

# ============================================================================
# MEDIUM IMPORTANCE (Reduce Frequency)
# ============================================================================

# StrategyEvolver - Strategy evolution
export EVOLVER_MODEL="claude-sonnet-4-20250514"
export EVOLVER_INTERVAL_HOURS=0.5                   # Every 30 minutes (was 12 hours)
export EVOLVER_THINKING_BUDGET=2000                 # Reduced: 2k tokens (was 10k)
export EVOLVER_MAX_TOKENS=4000                      # Reduced: 4k tokens (was 16k)

# Strategist throttling (reduce LLM calls)
export STRATEGIST_CALL_INTERVAL_MINUTES=5.0         # Call strategist every 5 minutes (was: on every news event)

# Rule perturbation (natural variation)
export RULE_PERTURBATION_INTERVAL_MINUTES=30.0      # Perturb rules every 30 minutes

# ============================================================================
# LOW IMPORTANCE (Disable or Reduce)
# ============================================================================

# ReasoningEvolver - Meta-learning (can disable in simple mode)
export REASONING_EVOLVER_ENABLED=false              # Disable to save costs

# ============================================================================
# USAGE
# ============================================================================
# source env_max_10_dollars.sh
# python run_simple_evolution.py
#
# Expected cost: $4-8/day (well under $10/day budget)
# Savings: 70-85% compared to default settings
