#!/usr/bin/env bash
# 在仓库根目录启动钢构图算。
set -euo pipefail
cd "$(dirname "$0")"
if [[ ! -d .venv ]]; then
  python3 -m venv .venv
  .venv/bin/pip install -r requirements.txt
fi
export PYTHONPATH="${PWD}/src${PYTHONPATH:+:$PYTHONPATH}"
exec .venv/bin/python -m ganggou "$@"
