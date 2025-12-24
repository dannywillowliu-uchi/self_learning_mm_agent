#!/bin/bash
# Start trading system with logging

cd "$(dirname "$0")"

# Create logs directory
mkdir -p logs

# Generate log filename with timestamp
LOG_FILE="logs/trading_$(date +%Y%m%d_%H%M%S).log"

echo "Starting trading system..."
echo "Logging to: $LOG_FILE"
echo "Press Ctrl+C to stop"
echo ""

# Run with logging (tee to both display and file)
python3 run_simple_evolution.py 2>&1 | tee "$LOG_FILE"

