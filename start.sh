#!/bin/bash
# Start script for Simple Evolution Trading Agent

# Load environment variables from .env if it exists
if [ -f .env ]; then
    export $(cat .env | grep -v '^#' | xargs)
fi

# Check if API key is set
if [ -z "$ANTHROPIC_API_KEY" ]; then
    echo "ERROR: ANTHROPIC_API_KEY not set"
    echo "Please set it in .env file or export it:"
    echo "  export ANTHROPIC_API_KEY='your-key'"
    exit 1
fi

# Run readiness check
echo "Running readiness check..."
python check_readiness.py

# Start the trading engine
echo ""
echo "Starting trading engine..."
python run_simple_evolution.py
