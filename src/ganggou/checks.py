"""GB 50017-2017 构件验算。"""

from __future__ import annotations

import math
from dataclasses import dataclass

from .materials import E_MPA, epsilon, fy_nominal
from .sections import Section, cold_stress

# GB 50017-2017 附录 D 表 D.0.5
_ALPHA = {
    "a": (0.41, 0.986, 0.152),
    "b": (0.65, 0.965, 0.300),
    "c": (0.73, 0.906, 0.595),
    "d": (1.35, 0.868, 0.915),
}


def phi_axial(lam: float, fy: float, curve: str) -> float:
    """附录 D.0.5。λ 为长细比，fy 为 N/mm²。

    φ = [(λn² + ε0) - sqrt((λn²+ε0)² - 4λn²)] / (2λn²)，ε0 = α2 + α3 λn。
    λn ≤ 0.215 时 φ = 1 - α1 λn²。
    """
    lam = max(lam, 0.1)
    a1, a2, a3 = _ALPHA[curve]
    lam_n = (lam / math.pi) * math.sqrt(fy / E_MPA)
    if lam_n <= 0.215:
        return 1.0 - a1 * lam_n**2
    e0 = a2 + a3 * lam_n
    disc = (lam_n**2 + e0) ** 2 - 4.0 * lam_n**2
    disc = max(disc, 0.0)
    val = ((lam_n**2 + e0) - math.sqrt(disc)) / (2.0 * lam_n**2)
    return max(0.01, min(1.0, val))


def buckling_curve(sec: Section, axis: str) -> str:
    """表 7.2.1-1 的常用归类（板厚 < 40 mm）。板厚 ≥ 40 mm 时降一档。"""
    axis = axis.lower()
    thick = max(sec.tf, sec.tw)
    if sec.kind == "CHS":
        curve = "a"
    elif sec.kind in ("C", "Z", "BAR"):
        curve = "b"
    elif sec.kind == "ANGLE2":
        curve = "b"
    elif sec.rolled and sec.family in ("HW", "HM", "HN"):
        wide = sec.b >= 0.8 * sec.h
        if axis == "x":
            curve = "b"
        else:
            curve = "b" if wide else "c"
    else:
        # 焊接工字形，翼缘为剪切边：强轴 b，弱轴 c
        curve = "b" if axis == "x" else "c"
    if thick >= 40 and curve != "d":
        curve = {"a": "b", "b": "c", "c": "d"}[curve]
    return curve


def phi_b_beam(sec: Section, lb_mm: float, fy: float, beta_b: float = 1.0) -> float:
    """受弯构件整体稳定系数，GB 50017-2017 附录 C 式 C.0.1 的双轴对称工字形简化式。

    βb 默认 1.0（均匀弯矩，偏安全）。φb>0.6 时按 φb' = 1.07 - 0.282/φb 修正。
    """
    if sec.kind == "CHS":
        return 1.0
    iy = max(sec.iy, 1.0)
    lam_y = lb_mm / iy
    lam_y = max(lam_y, 1.0)
    h = max(sec.h, 1.0)
    tf = max(sec.tf, 0.5)
    if lam_y <= 120.0 * math.sqrt(235.0 / fy):
        phi = beta_b * (4320.0 / lam_y**2) * (sec.A * h / max(sec.Wx, 1.0)) * math.sqrt(1.0 + (lam_y * tf / (4.4 * h)) ** 2) * (235.0 / fy)
    else:
        phi = beta_b * (4320.0 / lam_y**2) * (sec.A * h / max(sec.Wx, 1.0)) * (235.0 / fy) * 1.1
    if phi > 0.6:
        phi = min(1.0, 1.07 - 0.282 / max(phi, 0.1))
    return max(0.05, min(1.0, phi))


def gamma_x(sec: Section, grade_fy: float) -> float:
    """塑性发展系数的简化判别。满足翼缘、腹板宽厚比时取 1.05，否则 1.00。"""
    if sec.kind in ("C", "Z", "BAR", "CHS", "ANGLE2"):
        return 1.0
    eps = math.sqrt(235.0 / grade_fy)
    hw = max(sec.h - 2 * sec.tf, 1.0)
    flange = (sec.b / 2.0) / max(sec.tf, 0.1)
    web = hw / max(sec.tw, 0.1)
    if flange <= 13.0 * eps and web <= 80.0 * eps:
        return 1.05
    return 1.0


@dataclass
class UtilResult:
    strength: float
    stability_in: float
    stability_out: float
    shear: float
    slenderness: float
    phi_x: float
    phi_y: float
    phi_b: float
    lam_x: float
    lam_y: float
    governing: str

    @property
    def max_util(self) -> float:
        return max(self.strength, self.stability_in, self.stability_out, self.shear, self.slenderness)

    @property
    def governing_name(self) -> str:
        pairs = [
            ("强度", self.strength),
            ("平面内稳定", self.stability_in),
            ("平面外稳定", self.stability_out),
            ("抗剪", self.shear),
            ("长细比", self.slenderness),
        ]
        return max(pairs, key=lambda p: p[1])[0]


def member_check(
    sec: Section,
    N_comp_kN: float,
    M_kNm: float,
    V_kN: float,
    Lx_mm: float,
    Ly_mm: float,
    lb_mm: float,
    f: float,
    fv: float,
    fy: float,
    *,
    lam_limit: float = 150.0,
    gamma_re: float = 1.0,
    gamma_re_stability: float | None = None,
    beta_mx: float = 1.0,
    beta_tx: float = 1.0,
    My_kNm: float = 0.0,
) -> UtilResult:
    """压弯（或拉弯）验算。N_comp_kN>0 为压力。γRE 已体现在承载力上（除以 γRE）。

    强度：GB 50017-2017 第 8.1.1 条（N/A + M/γW）。
    平面内稳定：第 8.2.1 条，βmx 由调用方按有无侧移取值。
    平面外稳定：第 8.2.1 条，φb 按附录 C。
    抗剪：第 6.1.2 条，τ = V/(hw tw) 的简化（工字形）。
    """
    N = N_comp_kN * 1000.0  # N，压为正
    M = abs(M_kNm) * 1e6  # N·mm
    My = abs(My_kNm) * 1e6
    V = abs(V_kN) * 1000.0  # N
    gre_b = gamma_re if gamma_re_stability is None else gamma_re_stability
    f_s = f / gamma_re
    f_b = f / gre_b
    fv_d = fv / gamma_re
    gx = gamma_x(sec, fy)
    ix = max(sec.ix, 0.1)
    iy = max(sec.iy, 0.1)
    lam_x = Lx_mm / ix
    lam_y = Ly_mm / iy
    curve_x = buckling_curve(sec, "x")
    curve_y = buckling_curve(sec, "y")
    phi_x = phi_axial(lam_x, fy, curve_x)
    phi_y = phi_axial(lam_y, fy, curve_y)
    phi_b = phi_b_beam(sec, lb_mm, fy)
    lam_u = max(lam_x, lam_y) / lam_limit if lam_limit > 0 else 0.0

    if sec.kind in ("C", "Z") and (M > 0 or My > 0):
        sig_b = cold_stress(sec, M, My) / 0.85  # 简化有效截面
        sig = abs(N) / sec.A + sig_b
    else:
        sig = abs(N) / sec.A + M / (gx * max(sec.Wx, 1.0)) + My / (max(gx, 1.0) * max(sec.Wy, 1.0))
    util_s = sig / f_s

    hw = max(sec.h - 2 * sec.tf, sec.tw)
    if sec.kind == "CHS":
        # 圆管平均剪应力近似 2V/A
        tau = 2.0 * V / max(sec.A, 1.0)
    elif sec.kind in ("C", "Z", "BAR"):
        tau = V / max(sec.h * sec.tw, 1.0)
    else:
        tau = V / max(hw * sec.tw, 1.0)
    util_v = tau / fv_d

    tension = N < 0
    N_abs = abs(N)
    if tension:
        util_in = M / (gx * max(sec.Wx, 1.0) * f_b) if M else 0.0
        util_out = (beta_tx * M) / (phi_b * max(sec.Wx, 1.0) * f_b) if M else N_abs / (sec.A * f_s)
        # 受拉强度已含在 util_s
    else:
        Nex = math.pi**2 * E_MPA * sec.A / (1.1 * max(lam_x, 1.0) ** 2)
        factor = 1.0 - 0.8 * N_abs / Nex
        if factor < 0.05:
            util_in = 9.0
        else:
            util_in = (N_abs / (phi_x * sec.A) + beta_mx * M / (gx * max(sec.Wx, 1.0) * factor)) / f_b
        util_out = (N_abs / (phi_y * sec.A) + beta_tx * M / (phi_b * max(sec.Wx, 1.0))) / f_b

    res = UtilResult(
        strength=util_s,
        stability_in=util_in,
        stability_out=util_out,
        shear=util_v,
        slenderness=lam_u,
        phi_x=phi_x,
        phi_y=phi_y,
        phi_b=phi_b,
        lam_x=lam_x,
        lam_y=lam_y,
        governing="",
    )
    res.governing = res.governing_name
    return res


def select_lightest(candidates: list[Section], check) -> tuple[Section, UtilResult, bool]:
    """check(section) -> UtilResult。返回 (截面, 结果, 是否满足 util≤1)。"""
    best_fail: tuple[Section, UtilResult] | None = None
    best_ok: tuple[Section, UtilResult] | None = None
    for sec in candidates:
        u = check(sec)
        if u.max_util <= 1.0 + 1e-6:
            if best_ok is None or sec.weight < best_ok[0].weight - 1e-9:
                best_ok = (sec, u)
            elif abs(sec.weight - best_ok[0].weight) <= 1e-9 and u.max_util < best_ok[1].max_util:
                best_ok = (sec, u)
        else:
            if best_fail is None or u.max_util < best_fail[1].max_util - 1e-9:
                best_fail = (sec, u)
    if best_ok:
        return best_ok[0], best_ok[1], True
    assert best_fail is not None
    return best_fail[0], best_fail[1], False


def bolt_capacity_friction(diameter: int, mu: float = 0.45) -> tuple[float, float]:
    """摩擦型高强度螺栓 10.9 级。返回 (抗剪 kN, 抗拉 kN)。

    GB 50017-2017 第 11.4.2 条：Nv = 0.9 nf μ P，Nt = 0.8 P。单摩擦面。
    """
    pretension = {16: 100.0, 20: 155.0, 22: 190.0, 24: 225.0, 27: 290.0, 30: 355.0}
    P = pretension[diameter]
    return 0.9 * 1.0 * mu * P, 0.8 * P
