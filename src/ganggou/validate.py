"""参数校验与默认值。"""

from __future__ import annotations

import re


class InputError(ValueError):
    def __init__(self, errors: list[str]):
        self.errors = errors
        super().__init__("；".join(errors))


def parse_series(text: str) -> list[float]:
    """解析 18+21、6*4、7.2×3 这类跨度或层高串。"""
    if isinstance(text, (int, float)):
        val = float(text)
        if val <= 0:
            raise ValueError("数值必须大于 0")
        return [val]
    raw = str(text).strip().replace("，", "+").replace(",", "+").replace(" ", "")
    raw = raw.replace("×", "*").replace("x", "*").replace("X", "*")
    if not raw:
        raise ValueError("内容为空")
    out: list[float] = []
    for part in raw.split("+"):
        if not part:
            continue
        if "*" in part:
            a, b = part.split("*", 1)
            n = int(b)
            if n <= 0 or n > 40:
                raise ValueError(f"重复次数不合理：{part}")
            out.extend([float(a)] * n)
        else:
            out.append(float(part))
    if not out or any(v <= 0 for v in out):
        raise ValueError("必须为正数")
    return out


def _num(p: dict, key: str, errors: list[str], lo: float, hi: float, label: str) -> float:
    try:
        v = float(p[key])
    except (KeyError, TypeError, ValueError):
        errors.append(f"{label}缺失或不是数字")
        return 0.0
    if not (lo <= v <= hi):
        errors.append(f"{label}应在 {lo:g}～{hi:g} 之间，当前为 {v:g}")
    return v


def workshop_defaults() -> dict:
    return {
        "name": "未命名厂房",
        "length_m": 60.0,
        "spans": "24",
        "eave_h_m": 7.5,
        "slope": 0.10,
        "bay_m": 6.0,
        "end_bay_m": 6.0,
        "intensity": 7,
        "acc_g": 0.10,
        "site": "II",
        "seismic_group": 2,
        "w0": 0.45,
        "terrain": "B",
        "s0": 0.40,
        "roof_dead": 0.25,
        "roof_live": 0.50,
        "wall_dead": 0.20,
        "grade": "Q355B",
        "purlin_spacing_m": 1.5,
        "girt_spacing_m": 1.5,
        "base": "pinned",
        "tapered": True,
        "crane": False,
        "crane_t": 10.0,
        "rail_h_m": 6.0,
        "crane_op": "ground",
        "safety": "二级",
        "wall_type": "light",
    }


def frame_defaults() -> dict:
    return {
        "name": "未命名钢框架",
        "x_spans": "7.2*3",
        "y_spans": "7.2*2",
        "story_heights": "3.9+3.6+3.6",
        "floor_dead": 4.0,
        "floor_live": 2.5,
        "roof_dead": 3.5,
        "roof_live": 0.50,
        "s0": 0.30,
        "intensity": 7,
        "acc_g": 0.10,
        "site": "II",
        "seismic_group": 2,
        "w0": 0.40,
        "terrain": "B",
        "grade": "Q355B",
        "safety": "二级",
        "brace": False,
    }


def trestle_defaults() -> dict:
    return {
        "name": "未命名栈桥",
        "spans": "18*4",
        "width_m": 3.5,
        "pier_h_m": 8.0,
        "deck_dead": 1.5,
        "deck_live": 2.0,
        "equipment_kN_m": 6.0,
        "walkway": True,
        "walkway_m": 0.9,
        "s0": 0.35,
        "intensity": 7,
        "acc_g": 0.10,
        "site": "II",
        "seismic_group": 2,
        "w0": 0.45,
        "terrain": "B",
        "grade": "Q355B",
        "safety": "二级",
    }


def merge_defaults(defaults: dict, params: dict | None) -> dict:
    out = dict(defaults)
    for k, v in (params or {}).items():
        if v is not None:
            out[k] = v
    return out


def _seismic_fields(p: dict, errors: list[str]) -> None:
    from .loads import ALLOWED_ACC

    try:
        inten = int(p["intensity"])
    except (KeyError, TypeError, ValueError):
        errors.append("抗震设防烈度应为 6、7、8 或 9")
        return
    if inten not in (6, 7, 8, 9):
        errors.append("抗震设防烈度应为 6、7、8 或 9")
        return
    try:
        acc = round(float(p["acc_g"]), 2)
    except (KeyError, TypeError, ValueError):
        errors.append("设计基本地震加速度缺失")
        return
    if acc not in ALLOWED_ACC[inten]:
        allowed = "、".join(f"{a:.2f}g" for a in ALLOWED_ACC[inten])
        errors.append(f"{inten} 度对应的设计基本地震加速度只能是 {allowed}")
    site = str(p.get("site", "")).upper().replace("Ⅰ", "I").replace("Ⅱ", "II").replace("Ⅲ", "III").replace("Ⅳ", "IV")
    p["site"] = site
    if site not in ("I0", "I1", "II", "III", "IV"):
        errors.append("场地类别应为 I0、I1、II、III 或 IV")
    try:
        grp = int(p["seismic_group"])
    except (KeyError, TypeError, ValueError):
        errors.append("设计地震分组应为第一、二或三组")
        return
    if grp not in (1, 2, 3):
        errors.append("设计地震分组应为 1、2 或 3")
    p["terrain"] = str(p.get("terrain", "B")).upper()
    if p["terrain"] not in ("A", "B", "C", "D"):
        errors.append("地面粗糙度应为 A、B、C 或 D")
    if str(p.get("grade")) not in ("Q235B", "Q355B", "Q390B", "Q420B"):
        errors.append("钢材牌号应为 Q235B、Q355B、Q390B 或 Q420B")
    if str(p.get("safety", "二级")) not in ("一级", "二级", "三级"):
        errors.append("安全等级应为一级、二级或三级")


def validate_workshop(params: dict) -> list[str]:
    p = params
    errors: list[str] = []
    _num(p, "length_m", errors, 6, 300, "厂房长度 (m)")
    _num(p, "eave_h_m", errors, 3, 30, "檐口高度 (m)")
    _num(p, "slope", errors, 0.02, 0.5, "屋面坡度（升/跨）")
    _num(p, "bay_m", errors, 3, 15, "中间柱距 (m)")
    _num(p, "end_bay_m", errors, 3, 15, "端跨柱距 (m)")
    _num(p, "w0", errors, 0.05, 2.0, "基本风压 (kN/m²)")
    _num(p, "s0", errors, 0.0, 2.0, "基本雪压 (kN/m²)")
    _num(p, "roof_dead", errors, 0.05, 2.0, "屋面恒载 (kN/m²)")
    _num(p, "roof_live", errors, 0.0, 3.0, "屋面活载 (kN/m²)")
    _num(p, "wall_dead", errors, 0.0, 3.0, "墙面恒载 (kN/m²)")
    _num(p, "purlin_spacing_m", errors, 0.6, 3.0, "檩距 (m)")
    _num(p, "girt_spacing_m", errors, 0.6, 3.0, "墙梁间距 (m)")
    _seismic_fields(p, errors)
    if str(p.get("base")) not in ("pinned", "fixed"):
        errors.append("柱脚应为铰接或刚接")
    if str(p.get("wall_type", "light")) not in ("light", "masonry"):
        errors.append("墙板类型应为轻型钢板或砌体")
    if str(p.get("crane_op", "ground")) not in ("ground", "cab"):
        errors.append("吊车操作方式应为地面或司机室")
    try:
        spans = parse_series(p.get("spans", ""))
    except ValueError as exc:
        errors.append(f"跨度布置无法识别：{exc}")
        spans = []
    if spans and sum(spans) > 120:
        errors.append("总跨度超过 120 m，超出本程序门式刚架适用范围")
    if spans and any(s < 6 or s > 48 for s in spans):
        errors.append("单跨跨度应在 6～48 m 之间")
    if p.get("crane"):
        _num(p, "crane_t", errors, 1, 50, "吊车吨位 (t)")
        rail = _num(p, "rail_h_m", errors, 2, 25, "轨顶高度 (m)")
        if rail >= float(p.get("eave_h_m") or 0) - 0.4:
            errors.append("轨顶高度应至少低于檐口 0.4 m")
    try:
        length = float(p.get("length_m") or 0)
        bay = float(p.get("bay_m") or 1)
        if length > 0 and bay > length + 1e-6:
            errors.append("柱距不能大于厂房长度")
    except (TypeError, ValueError):
        pass
    return errors


def validate_frame(params: dict) -> list[str]:
    p = params
    errors: list[str] = []
    for key, label in (("x_spans", "X 向跨度"), ("y_spans", "Y 向跨度"), ("story_heights", "层高")):
        try:
            series = parse_series(p.get(key, ""))
        except ValueError as exc:
            errors.append(f"{label}无法识别：{exc}")
            series = []
        if key == "story_heights" and series and (len(series) > 8 or any(h < 2.4 or h > 8 for h in series)):
            errors.append("层高应在 2.4～8 m，层数不超过 8")
        if key != "story_heights" and series and (len(series) > 8 or any(s < 3 or s > 18 for s in series)):
            errors.append(f"{label}每跨应在 3～18 m，跨数不超过 8")
    _num(p, "floor_dead", errors, 1.0, 15, "楼面恒载")
    _num(p, "floor_live", errors, 0.5, 20, "楼面活载")
    _num(p, "roof_dead", errors, 0.5, 12, "屋面恒载")
    _num(p, "roof_live", errors, 0.0, 5, "屋面活载")
    _num(p, "s0", errors, 0.0, 2, "基本雪压")
    _num(p, "w0", errors, 0.05, 2, "基本风压")
    _seismic_fields(p, errors)
    return errors


def validate_trestle(params: dict) -> list[str]:
    p = params
    errors: list[str] = []
    try:
        spans = parse_series(p.get("spans", ""))
    except ValueError as exc:
        errors.append(f"跨度布置无法识别：{exc}")
        spans = []
    if spans and (any(s < 6 or s > 40 for s in spans) or len(spans) > 12):
        errors.append("栈桥单跨应在 6～40 m，跨数不超过 12")
    _num(p, "width_m", errors, 1.5, 12, "桥面宽度")
    _num(p, "pier_h_m", errors, 2, 30, "支架高度")
    _num(p, "deck_dead", errors, 0.2, 15, "桥面恒载")
    _num(p, "deck_live", errors, 0.0, 10, "桥面活载")
    _num(p, "equipment_kN_m", errors, 0.0, 80, "设备或输送机线荷载")
    _num(p, "s0", errors, 0.0, 2, "基本雪压")
    _num(p, "w0", errors, 0.05, 2, "基本风压")
    if p.get("walkway"):
        _num(p, "walkway_m", errors, 0.6, 2.0, "走道宽度")
    _seismic_fields(p, errors)
    return errors


def gamma0_of(safety: str) -> float:
    return {"一级": 1.1, "二级": 1.0, "三级": 0.9}.get(safety, 1.0)
