"""计算并生成图纸的统一入口。"""

from __future__ import annotations

from .design_frame import design_frame
from .design_trestle import design_trestle
from .design_workshop import design_workshop
from .sheets import build_sheets

_RUN = {
    "workshop": design_workshop,
    "frame": design_frame,
    "trestle": design_trestle,
}


def run_design(module: str, params: dict) -> dict:
    if module not in _RUN:
        raise KeyError(module)
    return _RUN[module](params)


def build_project(module: str, params: dict):
    result = run_design(module, params)
    sheets = build_sheets(result)
    return result, sheets
