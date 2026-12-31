#!/usr/bin/env python3
"""Backward-compatible launcher for the desktop PDF library."""
# Path from repository root: main.py
from bureau import i18n
i18n.choose()  # before the labels built at import time
from bureau.app import *
from bureau.app import run

if __name__ == "__main__":
    run()
