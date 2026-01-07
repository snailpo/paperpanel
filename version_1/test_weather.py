#!/usr/bin/env python3
"""
Test script to render dashboard without hardware dependencies
"""
import sys
import os

# Mock the hardware import to avoid GPIO errors
sys.modules['waveshare_epd'] = type(sys)('waveshare_epd')
sys.modules['waveshare_epd.epd7in3e'] = type(sys)('epd7in3e')

# Now import the task manager
from task_manager import main

if __name__ == "__main__":
    print("Running dashboard renderer (test mode, no hardware)...")
    main()

