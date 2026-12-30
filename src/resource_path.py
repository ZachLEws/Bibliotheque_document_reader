# Path from repository root: src/resource_path.py
import sys
from pathlib import Path


def resource_path(relative_path: str | Path) -> str:
    """Return the absolute path to a bundled resource or its source-tree copy."""
    base_path = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    return str(base_path / relative_path)
