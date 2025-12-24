#!/usr/bin/env python3
"""
View source performance metrics and analyze which sources are fastest.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / 'src'))

from kalshi_agent.autonomous.source_analyzer import get_source_analyzer


def main():
    analyzer = get_source_analyzer()
    
    print("=" * 70)
    print("SOURCE PERFORMANCE ANALYSIS")
    print("=" * 70)
    
    # Get all source performance
    all_perf = analyzer.get_all_source_performance()
    
    if not all_perf:
        print("\nNo source performance data yet.")
        print("The system will start tracking once news is detected.")
        return
    
    # Group by sport
    by_sport = {}
    for perf in all_perf:
        if perf.sport not in by_sport:
            by_sport[perf.sport] = []
        by_sport[perf.sport].append(perf)
    
    for sport, sources in by_sport.items():
        print(f"\n{'=' * 70}")
        print(f"{sport} SOURCES")
        print(f"{'=' * 70}\n")
        
        # Sort by speed score
        sources.sort(key=lambda p: p.speed_score, reverse=True)
        
        print(f"{'Source':<20} {'Detections':<12} {'First Rate':<12} {'Speed Adv':<12} {'Score':<10}")
        print("-" * 70)
        
        for perf in sources:
            print(f"{perf.source_name:<20} {perf.total_detections:<12} "
                  f"{perf.first_detection_rate*100:>5.1f}%      "
                  f"{perf.avg_speed_advantage_minutes:>6.1f}m    "
                  f"{perf.speed_score:>6.3f}")
        
        print(f"\n🏆 FASTEST SOURCE: {sources[0].source_name}")
        print(f"   Speed Score: {sources[0].speed_score:.3f}")
        print(f"   First Detection Rate: {sources[0].first_detection_rate*100:.1f}%")
        print(f"   Avg Speed Advantage: {sources[0].avg_speed_advantage_minutes:.1f} minutes")
    
    # Analyze duplicate news
    print(f"\n{'=' * 70}")
    print("DUPLICATE NEWS ANALYSIS (Last 24 hours)")
    print(f"{'=' * 70}\n")
    
    duplicates = analyzer.analyze_duplicate_news(hours=24)
    
    if not duplicates:
        print("No duplicate news detected (multiple sources reporting same news).")
    else:
        print(f"Found {len(duplicates)} news events reported by multiple sources:\n")
        
        for dup in duplicates[:10]:  # Show top 10
            print(f"News: {dup['headline'][:60]}...")
            print(f"Teams: {', '.join(dup['teams'])}")
            print(f"First Source: @{dup['first_source']}")
            print("Source Timing:")
            for td in dup['time_differences']:
                if td['minutes_after_first'] == 0:
                    print(f"  🏆 @{td['source']}: FIRST")
                else:
                    print(f"  @{td['source']}: +{td['minutes_after_first']:.1f} minutes")
            print()


if __name__ == '__main__':
    main()

