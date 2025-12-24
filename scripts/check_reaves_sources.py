#!/usr/bin/env python3
"""
Check which sources first reported Austin Reaves injury news.

This script searches Nitter RSS feeds for the Reaves injury story
and compares detection times to see which source was first.
"""

import sys
import os
from pathlib import Path
from datetime import datetime, timezone

# Add src to path
sys.path.insert(0, str(Path(__file__).parent.parent / 'src'))

from kalshi_agent.autonomous.nitter_parser import NitterRSSParser


def search_for_reaves_news():
    """Search multiple sources for Reaves injury news."""
    parser = NitterRSSParser()
    
    # Sources to check
    sources_to_check = [
        'ShamsCharania',
        'WojVerticalNBA',
        'TheSteinLine',
        'mcten',  # Dave McMenamin (ESPN Lakers reporter - mentioned in article)
        'wojespn',  # Alternative Woj handle
        'Lakers',  # Lakers official account
    ]
    
    print("Searching for Austin Reaves injury news...")
    print("=" * 70)
    
    results = []
    
    for username in sources_to_check:
        try:
            print(f"\nChecking @{username}...")
            tweets = parser.fetch_feed(username, max_tweets=50)
            
            for tweet in tweets:
                text_lower = tweet.text.lower()
                # Look for Reaves + injury keywords
                if 'reaves' in text_lower and any(kw in text_lower for kw in ['calf', 'strain', 'injury', 'out', 'miss']):
                    results.append({
                        'source': username,
                        'text': tweet.text,
                        'published_at': tweet.published_at,
                        'url': tweet.url,
                    })
                    print(f"  ✓ Found: {tweet.text[:80]}...")
                    print(f"    Published: {tweet.published_at.strftime('%Y-%m-%d %H:%M:%S UTC')}")
                    print(f"    URL: {tweet.url}")
        except Exception as e:
            print(f"  ✗ Error: {e}")
    
    print("\n" + "=" * 70)
    print("\nRESULTS SUMMARY:")
    print("=" * 70)
    
    if not results:
        print("No Reaves injury news found in checked sources.")
        print("\nNote: The news article mentions @mcten (Dave McMenamin) tweeted about it.")
        print("Try checking: http://localhost:8080/mcten/rss")
        return
    
    # Sort by publication time
    results.sort(key=lambda x: x['published_at'])
    
    print(f"\nFound {len(results)} reports:")
    print()
    
    for i, result in enumerate(results, 1):
        print(f"{i}. @{result['source']}")
        print(f"   Time: {result['published_at'].strftime('%Y-%m-%d %H:%M:%S UTC')}")
        print(f"   Text: {result['text'][:100]}...")
        print(f"   URL: {result['url']}")
        print()
    
    if len(results) > 1:
        first = results[0]
        print(f"\n🏆 FIRST SOURCE: @{first['source']}")
        print(f"   Detected at: {first['published_at'].strftime('%Y-%m-%d %H:%M:%S UTC')}")
        
        for result in results[1:]:
            time_diff = (result['published_at'] - first['published_at']).total_seconds() / 60
            print(f"\n@{result['source']} was {time_diff:.1f} minutes later")


if __name__ == '__main__':
    search_for_reaves_news()

