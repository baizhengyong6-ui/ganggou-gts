#!/usr/bin/env python3
"""仓库根目录下的自检入口。"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from ganggou.cli import run_self_check

if __name__ == "__main__":
    raise SystemExit(run_self_check())
