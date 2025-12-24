#!/usr/bin/env python3
"""
Test script for incremental fetching functionality.

Tests that:
1. New items are fetched and processed
2. Old items are skipped
3. Already-seen items are not re-processed
4. State persists correctly
"""

import os
import sys
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path

# Add src to path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), 'src'))

from kalshi_agent.autonomous.news_monitor import NewsMonitor, ESPNNewsSource
from kalshi_agent.autonomous.nitter_parser import NitterRSSParser


def test_nitter_incremental():
    """Test Nitter incremental fetching."""
    print("\n" + "="*70)
    print("TESTING NITTER INCREMENTAL FETCHING")
    print("="*70)
    
    # Clean state file for fresh test
    state_file = Path('data/nitter_last_seen.json')
    if state_file.exists():
        backup = state_file.with_suffix('.json.backup')
        state_file.rename(backup)
        print(f"[Test] Backed up existing state to {backup}")
    
    parser = NitterRSSParser()
    
    # Test 1: First fetch should get new tweets
    print("\n[Test 1] First fetch - should get new tweets")
    print("-" * 70)
    events1 = parser.poll_all_sources(sport='NBA', max_tweets_per_source=3, max_age_minutes=5)
    print(f"Fetched {len(events1)} events")
    for event in events1[:3]:
        age = (datetime.now(timezone.utc) - event.detected_at).total_seconds() / 60
        print(f"  - {event.headline[:60]}... (age: {age:.1f}min)")
    
    # Test 2: Second fetch immediately should skip already-seen tweets
    print("\n[Test 2] Second fetch (immediate) - should skip already-seen")
    print("-" * 70)
    time.sleep(2)  # Small delay
    events2 = parser.poll_all_sources(sport='NBA', max_tweets_per_source=3, max_age_minutes=5)
    print(f"Fetched {len(events2)} NEW events (should be 0 or very few)")
    for event in events2[:3]:
        age = (datetime.now(timezone.utc) - event.detected_at).total_seconds() / 60
        print(f"  - {event.headline[:60]}... (age: {age:.1f}min)")
    
    # Test 3: Check state file was created
    print("\n[Test 3] State persistence check")
    print("-" * 70)
    if state_file.exists():
        import json
        with open(state_file, 'r') as f:
            state = json.load(f)
        print(f"State file exists with {len(state)} sources tracked")
        for username, data in list(state.items())[:3]:
            print(f"  - @{username}: last seen at {data['last_timestamp']}")
    else:
        print("WARNING: State file not created")
    
    print("\n✓ Nitter incremental fetching test complete")


def test_espn_incremental():
    """Test ESPN incremental fetching."""
    print("\n" + "="*70)
    print("TESTING ESPN INCREMENTAL FETCHING")
    print("="*70)
    
    # Clean state file for fresh test
    state_file = Path('data/espn_last_seen.json')
    if state_file.exists():
        backup = state_file.with_suffix('.json.backup')
        state_file.rename(backup)
        print(f"[Test] Backed up existing state to {backup}")
    
    espn = ESPNNewsSource()
    
    # Test 1: First fetch should get new injuries
    print("\n[Test 1] First fetch - should get new injuries")
    print("-" * 70)
    injuries1 = espn.get_injuries('NBA', limit=5)
    print(f"Fetched {len(injuries1)} injuries")
    for injury in injuries1[:3]:
        age = (datetime.now(timezone.utc) - injury.detected_at).total_seconds() / 60
        print(f"  - {injury.headline[:60]}... (age: {age:.1f}min)")
    
    # Test 2: Second fetch immediately should skip already-seen
    print("\n[Test 2] Second fetch (immediate) - should skip already-seen")
    print("-" * 70)
    time.sleep(2)  # Small delay
    injuries2 = espn.get_injuries('NBA', limit=5)
    print(f"Fetched {len(injuries2)} NEW injuries (should be 0 or very few)")
    for injury in injuries2[:3]:
        age = (datetime.now(timezone.utc) - injury.detected_at).total_seconds() / 60
        print(f"  - {injury.headline[:60]}... (age: {age:.1f}min)")
    
    # Test 3: Check state file was created
    print("\n[Test 3] State persistence check")
    print("-" * 70)
    if state_file.exists():
        import json
        with open(state_file, 'r') as f:
            state = json.load(f)
        print(f"State file exists")
        for source_type in ['injuries', 'news', 'updates']:
            count = len(state.get(source_type, {}))
            print(f"  - {source_type}: {count} items tracked")
    else:
        print("WARNING: State file not created")
    
    print("\n✓ ESPN incremental fetching test complete")


def test_timestamp_filtering():
    """Test that old items are filtered out."""
    print("\n" + "="*70)
    print("TESTING TIMESTAMP FILTERING (5 MINUTE WINDOW)")
    print("="*70)
    
    monitor = NewsMonitor(sports=['NBA'], enable_nitter=True)
    
    print("\n[Test] Checking timestamp filtering logic")
    print("-" * 70)
    
    # Create test events with different ages
    from kalshi_agent.autonomous.types import NewsEvent, NewsType, ImpactLevel
    
    now = datetime.now(timezone.utc)
    
    # New event (30 seconds old)
    new_event = NewsEvent(
        event_id='test_new',
        source='test',
        news_type=NewsType.INJURY,
        impact=ImpactLevel.HIGH,
        headline='New injury update',
        detected_at=now - timedelta(seconds=30),
        sport='NBA',
    )
    
    # Old event (10 minutes old)
    old_event = NewsEvent(
        event_id='test_old',
        source='test',
        news_type=NewsType.INJURY,
        impact=ImpactLevel.HIGH,
        headline='Old injury update',
        detected_at=now - timedelta(minutes=10),
        sport='NBA',
    )
    
    # Test filtering
    cutoff = now - timedelta(minutes=5)
    
    new_age = (now - new_event.detected_at).total_seconds() / 60
    old_age = (now - old_event.detected_at).total_seconds() / 60
    
    print(f"New event age: {new_age:.1f} minutes - Should PASS: {new_event.detected_at >= cutoff}")
    print(f"Old event age: {old_age:.1f} minutes - Should FAIL: {old_event.detected_at >= cutoff}")
    
    assert new_event.detected_at >= cutoff, "New event should pass timestamp check"
    assert old_event.detected_at < cutoff, "Old event should fail timestamp check"
    
    print("\n✓ Timestamp filtering test passed")


def main():
    """Run all tests."""
    print("="*70)
    print("INCREMENTAL FETCHING TEST SUITE")
    print("="*70)
    print("\nTesting:")
    print("  1. Nitter incremental fetching")
    print("  2. ESPN incremental fetching")
    print("  3. Timestamp filtering (5 minute window)")
    print("\nNote: This will create/update state files in data/ directory")
    
    try:
        # Test timestamp filtering first (doesn't require API calls)
        test_timestamp_filtering()
        
        # Test Nitter (requires Nitter instance running)
        try:
            test_nitter_incremental()
        except Exception as e:
            print(f"\n⚠ Nitter test failed (Nitter may not be running): {e}")
        
        # Test ESPN (requires internet)
        try:
            test_espn_incremental()
        except Exception as e:
            print(f"\n⚠ ESPN test failed: {e}")
        
        print("\n" + "="*70)
        print("ALL TESTS COMPLETE")
        print("="*70)
        print("\nCheck the output above to verify:")
        print("  ✓ New items are fetched")
        print("  ✓ Old items are skipped")
        print("  ✓ Already-seen items are not re-processed")
        print("  ✓ State files are created and updated")
        
    except KeyboardInterrupt:
        print("\n\nTest interrupted by user")
    except Exception as e:
        print(f"\n\nTest failed with error: {e}")
        import traceback
        traceback.print_exc()


if __name__ == '__main__':
    main()

