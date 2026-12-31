"""Build KB script: python scripts/build_kb.py"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.rag.pipeline import build_kb

if __name__ == "__main__":
    count = build_kb()
    print("[OK] KB built, chunks =", count)