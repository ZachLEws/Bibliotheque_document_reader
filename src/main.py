#!/usr/bin/env python3
"""Backward-compatible launcher for the desktop PDF library."""
# Path from repository root: src/main.py
import sys
from pathlib import Path

project_root = Path(__file__).resolve().parent.parent
if str(project_root) not in sys.path:
    sys.path.insert(0, str(project_root))

from bureau import i18n
i18n.choose()  # before the labels built at import time
from bureau.app import *
from bureau.app import run

if __name__ == "__main__":
    run()
