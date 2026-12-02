"""钢材设计指标。

Q235 取 GB 50017-2017 表 4.4.1。
Q355 在 GB/T 1591-2018 中替代 Q345，本程序的强度设计值按表 4.4.1 中 Q345 分组采用，
并在计算书中明示这一对应关系。Q390、Q420 取表 4.4.1。
"""

from __future__ import annotations

E_MPA = 206000.0  # N/mm²，GB 50017-2017 第 4.4.3 条量级（弹性模量 2.06×10^5）
G_MPA = 79000.0
DENSITY = 7850.0  # kg/m³
G_ACCEL = 9.81  # m/s²

# (f, fv) N/mm² 按最大厚度分档：(t_max_inclusive, f, fv)
_TABLE = {
    "Q235B": [(16, 215, 125), (40, 205, 120), (100, 200, 115)],
    "Q355B": [(16, 305, 175), (35, 295, 170), (50, 265, 155), (100, 250, 145)],
    "Q390B": [(16, 345, 200), (35, 330, 190), (50, 310, 180), (100, 295, 170)],
    "Q420B": [(16, 375, 215), (35, 355, 205), (50, 335, 195), (100, 315, 185)],
}

# 角焊缝强度设计值 ffw，GB 50017-2017 表 4.4.5 的常用配对（E43/E50）
_WELD = {
    "Q235B": 160.0,
    "Q355B": 200.0,
    "Q390B": 200.0,
    "Q420B": 200.0,
}

GRADES = list(_TABLE.keys())


def thickness_band(grade: str, t_mm: float) -> tuple[float, float]:
    if grade not in _TABLE:
        raise KeyError(f"不支持的钢材牌号：{grade}")
    t = max(t_mm, 0.1)
    for tmax, f, fv in _TABLE[grade]:
        if t <= tmax + 1e-6:
            return float(f), float(fv)
    f, fv = _TABLE[grade][-1][1:]
    return float(f), float(fv)


def design_strength(grade: str, t_mm: float) -> float:
    return thickness_band(grade, t_mm)[0]


def shear_strength(grade: str, t_mm: float) -> float:
    return thickness_band(grade, t_mm)[1]


def weld_strength(grade: str) -> float:
    return _WELD[grade]


def fy_nominal(grade: str) -> float:
    """屈服强度名义值，用于稳定系数与宽厚比 ε。Q355 取 355。"""
    return {"Q235B": 235.0, "Q355B": 355.0, "Q390B": 390.0, "Q420B": 420.0}[grade]


def epsilon(grade: str) -> float:
    return (235.0 / fy_nominal(grade)) ** 0.5


def grade_note(grade: str) -> str:
    if grade == "Q355B":
        return (
            "Q355B 的屈服强度按 GB/T 1591-2018 取 355 N/mm²；"
            "抗拉、抗压、抗弯强度设计值按 GB 50017-2017 表 4.4.1 中 Q345 的厚度分组采用"
            "（该表尚未单列 Q355）。"
        )
    return f"{grade} 的强度设计值按 GB 50017-2017 表 4.4.1 取值。"
