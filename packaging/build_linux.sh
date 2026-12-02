#!/usr/bin/env bash
# 用 PyInstaller 打 Linux x64 目录包，并压缩到 release/。
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
if [[ ! -d .venv ]]; then
  python3 -m venv .venv
  .venv/bin/pip install -r requirements.txt pyinstaller
fi
.venv/bin/pip install -q pyinstaller
export PYTHONPATH="$ROOT/src"
.venv/bin/pyinstaller --noconfirm --clean --name ganggou --windowed \
  --paths "$ROOT/src" \
  --add-data "$ROOT/src/ganggou/resources:ganggou/resources" \
  --collect-all PySide6 \
  --collect-all ezdxf \
  --collect-all reportlab \
  "$ROOT/src/ganggou/__main__.py"
mkdir -p "$ROOT/release"
tar -C "$ROOT/dist" -czf "$ROOT/release/钢构图算-GTS-0.1.0-linux-x64.tar.gz" ganggou
ls -lh "$ROOT/release/钢构图算-GTS-0.1.0-linux-x64.tar.gz"
echo "解压后运行 dist/ganggou/ganggou"
