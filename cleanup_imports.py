#!/usr/bin/env python3
"""
Script to clean up imports in simple evolution workspace.

Removes HexMachina and code evolution dependencies from copied files.
"""

import os
import re
from pathlib import Path

SIMPLE_DIR = Path(__file__).parent

def remove_hexmachina_imports(file_path: Path):
    """Remove HexMachina imports from a file."""
    if not file_path.exists():
        return
    
    content = file_path.read_text()
    original = content
    
    # Remove HexMachina imports
    content = re.sub(r'from \.hexmachina.*\n', '', content)
    content = re.sub(r'    content = re.sub(r'from \.code_evolver.*\n', '', content)
    content = re.sub(r'from \.strategy_loader.*\n', '', content)
    
    # Remove HexMachina-related code blocks
    content = re.sub(r'    content = re.sub(r'self\.hexmachina.*?\n', '', content)
    content = re.sub(r'self\.code_evolver.*?\n', '', content)
    
    if content != original:
        file_path.write_text(content)
        print(f"Cleaned: {file_path}")

def simplify_engine():
    """Simplify engine.py for simple mode."""
    engine_path = SIMPLE_DIR / "src/kalshi_agent/autonomous/engine.py"
    if not engine_path.exists():
        return
    
    content = engine_path.read_text()
    
    # Remove HexMachina imports
    content = re.sub(r'from \.code_evolver import.*\n', '', content)
    content = re.sub(r'from \.hexmachina import.*\n', '', content)
    content = re.sub(r'from \.strategy_loader import.*\n', '', content)
    
    # Remove code_evolver initialization
    content = re.sub(r'self\.code_evolver = get_code_evolver\(\)\n', '', content)
    
    # Remove HexMachina initialization blocks
    content = re.sub(r'if self\.hexmachina_enabled:.*?print\(.*?HexMachina.*?\)\n', '', content, flags=re.DOTALL)
    
    # Remove code evolution thread
    content = re.sub(r'if self\.code_evolution_enabled:.*?self\._code_evolution_thread\.start\(\)\n', '', content, flags=re.DOTALL)
    
    # Remove _feed_performance_to_hexmachina method
    content = re.sub(r'def _feed_performance_to_hexmachina\(self\):.*?print\(.*?\)\n', '', content, flags=re.DOTALL)
    
    # Remove code evolution loop
    content = re.sub(r'def _code_evolution_loop\(self\):.*?self\._stop_event\.wait\(3600\)\n', '', content, flags=re.DOTALL)
    
    # Remove _run_code_evolution method
    content = re.sub(r'def _run_code_evolution\(self\):.*?print\(.*?\)\n', '', content, flags=re.DOTALL)
    
    engine_path.write_text(content)
    print(f"Simplified: {engine_path}")

def simplify_strategist():
    """Remove StrategyLoader from strategist.py."""
    strategist_path = SIMPLE_DIR / "src/kalshi_agent/autonomous/strategist.py"
    if not strategist_path.exists():
        return
    
    content = strategist_path.read_text()
    
    # Remove StrategyLoader import
    content = re.sub(r'from \.strategy_loader import.*\n', '', content)
    
    # Remove StrategyLoader initialization
    content = re.sub(r'self\.strategy_loader = get_strategy_loader\(\)\n', '', content)
    content = re.sub(r'self\.use_hexmachina_strategy = .*\n', '', content)
    
    # Remove HexMachina strategy usage
    content = re.sub(r'if self\.use_hexmachina_strategy:.*?else:\n', '', content, flags=re.DOTALL)
    
    strategist_path.write_text(content)
    print(f"Simplified: {strategist_path}")

def main():
    """Clean up all files."""
    print("Cleaning up simple evolution workspace...")
    
    # Clean engine.py
    simplify_engine()
    
    # Clean strategist.py
    simplify_strategist()
    
    # Clean other files
    for py_file in SIMPLE_DIR.rglob("*.py"):
        if "hexmachina" in str(py_file) or "code_evolver" in str(py_file):
            continue
        remove_hexmachina_imports(py_file)
    
    print("✅ Cleanup complete!")

if __name__ == '__main__':
    main()

