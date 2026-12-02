"""工程文件 .gtsproj，JSON。"""

from __future__ import annotations

import json
from pathlib import Path

from . import __version__
from .drawing import DrawingDocument


def save_project(path: str | Path, module: str, params: dict, result: dict | None, sheets: list[DrawingDocument] | None):
    path = Path(path)
    data = {
        "format": "gtsproj",
        "version": __version__,
        "module": module,
        "params": params,
        "result": result,
        "sheets": [s.to_dict() for s in sheets] if sheets else [],
    }
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def load_project(path: str | Path):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    sheets = [DrawingDocument.from_dict(s) for s in data.get("sheets") or []]
    return data["module"], data.get("params") or {}, data.get("result"), sheets
