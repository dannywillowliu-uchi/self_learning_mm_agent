# Market Blacklist

The system supports blacklisting specific markets/tickers to prevent trading on them.

## Usage

### Method 1: Environment Variable

```bash
export MARKET_BLACKLIST="TICKER1,TICKER2,TICKER3"
```

### Method 2: Blacklist File

Create `data/blacklist.txt`:

```
# Market blacklist - one ticker per line
# Lines starting with # are ignored
TICKER1
TICKER2
TICKER3
```

### Method 3: Runtime API

```python
from kalshi_agent.autonomous.engine import AutonomousTradingEngine

engine = AutonomousTradingEngine(...)

# Add to blacklist
engine.add_to_blacklist('TICKER-NAME')

# Remove from blacklist
engine.remove_from_blacklist('TICKER-NAME')

# Check if blacklisted
if engine.is_blacklisted('TICKER-NAME'):
    print('This ticker is blacklisted')
```

## Behavior

- **Market Loading**: Blacklisted markets are skipped when loading from Kalshi
- **News Processing**: News events affecting blacklisted markets are filtered out
- **Case Insensitive**: All tickers are normalized to uppercase
- **Persistent**: Blacklist is saved to `data/blacklist.txt`

## Example

```bash
# Blacklist specific markets
export MARKET_BLACKLIST="LAL-WIN-2025-12-23,GSW-WIN-2025-12-24"

# Run system
python run_simple_evolution.py
```

The system will skip these markets even if news affects them.

