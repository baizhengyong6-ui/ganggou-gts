"""荷载与地震作用系数。条款以现行版本为准，并在返回值中带上引用文字。"""

from __future__ import annotations

import math

# GB 50009-2012 表 8.2.1 风压高度变化系数 μz
_MUZ_Z = [5, 10, 15, 20, 30, 40, 50, 60, 70, 80, 90, 100, 150, 200]
_MUZ = {
    "A": [1.09, 1.28, 1.42, 1.52, 1.67, 1.79, 1.89, 1.97, 2.05, 2.12, 2.18, 2.23, 2.46, 2.64],
    "B": [1.00, 1.00, 1.13, 1.23, 1.39, 1.52, 1.62, 1.71, 1.79, 1.87, 1.93, 2.00, 2.25, 2.46],
    "C": [0.65, 0.65, 0.65, 0.74, 0.88, 1.00, 1.10, 1.20, 1.28, 1.36, 1.43, 1.50, 1.79, 2.03],
    "D": [0.51, 0.51, 0.51, 0.51, 0.51, 0.60, 0.69, 0.77, 0.84, 0.91, 0.98, 1.04, 1.33, 1.58],
}

# GB/T 50011-2010 表 5.1.4-2 特征周期（2024 年版沿用该表）
_TG = {
    1: {"I0": 0.20, "I1": 0.25, "II": 0.35, "III": 0.45, "IV": 0.65},
    2: {"I0": 0.25, "I1": 0.30, "II": 0.40, "III": 0.55, "IV": 0.75},
    3: {"I0": 0.30, "I1": 0.35, "II": 0.45, "III": 0.65, "IV": 0.90},
}

# 表 5.1.4-1 多遇地震水平地震影响系数最大值
_ALPHA = {
    (6, 0.05): 0.04,
    (7, 0.10): 0.08,
    (7, 0.15): 0.12,
    (8, 0.20): 0.16,
    (8, 0.30): 0.24,
    (9, 0.40): 0.32,
}

ALLOWED_ACC = {
    6: (0.05,),
    7: (0.10, 0.15),
    8: (0.20, 0.30),
    9: (0.40,),
}


def muz(terrain: str, z_m: float) -> float:
    """GB 50009-2012 表 8.2.1，线性插值。低于表列最低高度时取该档平台值。"""
    terrain = terrain.upper()
    if terrain not in _MUZ:
        raise KeyError(f"地面粗糙度应为 A/B/C/D，收到 {terrain}")
    z = max(0.0, z_m)
    xs = _MUZ_Z
    ys = _MUZ[terrain]
    if z <= xs[0]:
        return ys[0]
    if z >= xs[-1]:
        return ys[-1]
    for i in range(1, len(xs)):
        if z <= xs[i]:
            t = (z - xs[i - 1]) / (xs[i] - xs[i - 1])
            return ys[i - 1] + t * (ys[i] - ys[i - 1])
    return ys[-1]


def mus_windward_roof(alpha_deg: float) -> float:
    """GB 50009-2012 表 8.3.1 项次 2，封闭式双坡屋面迎风坡。

    α≤15° 取 -0.6，30° 取 0，≥60° 取 +0.8，中间线性插值。
    绝对值小于 0.1 时抬到 0.1，符号取插值符号；恰为零时返回 -0.1，
    调用方对零值附近另作 +0.1 的包络。
    """
    a = alpha_deg
    if a <= 15.0:
        v = -0.6
    elif a <= 30.0:
        v = -0.6 + 0.6 * (a - 15.0) / 15.0
    elif a <= 60.0:
        v = 0.8 * (a - 30.0) / 30.0
    else:
        v = 0.8
    if abs(v) < 0.1:
        if v == 0.0:
            return -0.1
        return math.copysign(0.1, v)
    return v


def snow_mu(alpha_deg: float) -> float:
    """GB 50009-2012 表 7.2.1 单跨双坡屋面均匀分布。

    α≤25° 时 μr=1.0；α≥60° 时 μr=0；其间线性插值。
    """
    a = alpha_deg
    if a <= 25.0:
        return 1.0
    if a >= 60.0:
        return 0.0
    return (60.0 - a) / 35.0


def characteristic_period(group: int, site: str) -> float:
    return _TG[int(group)][site]


def alpha_max(intensity: int, acc_g: float) -> float:
    key = (int(intensity), round(float(acc_g), 2))
    if key not in _ALPHA:
        raise KeyError(f"烈度与加速度组合不在表 5.1.4-1 中：{key}")
    return _ALPHA[key]


def spectrum_alpha(T: float, alpha_max_value: float, Tg: float, zeta: float = 0.04) -> float:
    """GB/T 50011-2010 第 5.1.5 条地震影响系数曲线。

    钢结构多遇地震阻尼比默认 0.04（第 8.2.2 条，高度不大于 50 m）。
    """
    T = max(T, 0.0)
    eta2 = 1.0 + (0.05 - zeta) / (0.08 + 1.6 * zeta)
    gamma = 0.9 + (0.05 - zeta) / (0.3 + 6.0 * zeta)
    eta1 = 0.02 + (0.05 - zeta) / (4.0 + 32.0 * zeta)
    eta1 = max(0.0, eta1)
    amax = alpha_max_value
    if T <= 0.1:
        return (0.45 + 10.0 * (eta2 - 0.45) * T) * amax
    if T <= Tg:
        return eta2 * amax
    if T <= 5.0 * Tg:
        return (Tg / T) ** gamma * eta2 * amax
    # 直线下降段，T 超过 6 s 时仍按 6 s 封顶并在外部给出提示
    Tuse = min(T, 6.0)
    return (eta2 * (0.2**gamma) - eta1 * (Tuse - 5.0 * Tg)) * amax


def delta_n(T1: float, Tg: float) -> float:
    """GB/T 50011-2010 表 5.2.1 顶部附加地震作用系数。"""
    if T1 <= 1.4 * Tg:
        return 0.0
    if Tg <= 0.35:
        val = 0.08 * T1 + 0.07
    elif Tg <= 0.55:
        val = 0.08 * T1 + 0.01
    else:
        val = 0.08 * T1 - 0.02
    return max(0.0, val)


def beta_z(period_s: float, height_m: float) -> tuple[float, str]:
    """风振系数。

    基本自振周期不大于 0.25 s 时，按 GB 50009-2012 第 8.4.1 条取 βz=1.0。
    超过该范围时采用明示的简化式，不展开第 8.4.3～8.4.6 条的随机风振计算。
    """
    if period_s <= 0.25:
        return 1.0, "基本自振周期 T≤0.25 s，按 GB 50009-2012 第 8.4.1 条取风振系数 βz=1.0。"
    bz = min(1.80, 1.0 + 0.45 * (period_s - 0.25))
    note = (
        f"简化方法：T={period_s:.3f} s＞0.25 s，未按 GB 50009-2012 第 8.4.3～8.4.6 条"
        f"进行随机风振计算，取 βz=min(1.8, 1+0.45(T-0.25))={bz:.3f}。"
    )
    if height_m > 30.0:
        note += " 檐口高度超过 30 m，正式设计应复核风振。"
    return bz, note


def rayleigh_period(masses: list[float], displacements: list[float]) -> float:
    """瑞利法。masses 为吨（kN / 9.81），displacements 为与质量向量对应的水平位移 m。

    外力按 Fi = mi × 1 m/s² 施加后得到 δi，则 ω² = Σ mi δi / Σ mi δi²。
    """
    num = 0.0
    den = 0.0
    for m, d in zip(masses, displacements):
        if m <= 0:
            continue
        num += m * d
        den += m * d * d
    if den <= 1e-16 or num <= 0:
        return 0.25
    omega = math.sqrt(num / den)
    if omega < 1e-8:
        return 6.0
    return 2.0 * math.pi / omega


def crane_horizontal_factor(tonnage: float) -> float:
    """软钩吊车横向水平荷载系数，GB 50009-2012 第 6 章。"""
    if tonnage <= 10:
        return 0.12
    if tonnage <= 50:
        return 0.10
    return 0.08


def estimate_crane(tonnage_t: float, span_m: float) -> dict:
    """没有制造厂轮压资料时的简化轮压。

    桥架与小车质量按跨度与吨位估算，再乘 1.15 的放大，计算书中明示为简化值，
    正式设计应换成样本轮压。
    """
    Q = tonnage_t
    Lk = max(span_m, 6.0)
    Gt = (0.40 if Q <= 10 else 0.30 if Q <= 20 else 0.24) * Q  # t
    Gb = (0.55 + 0.045 * Lk) * Q  # t
    approach = min(1.5, 0.08 * Lk)
    g = 9.81
    amp = 1.15
    R_near = amp * ((Q + Gt) * g * (Lk - approach) / Lk + Gb * g / 2.0)
    R_far = amp * ((Q + Gt) * g * approach / Lk + Gb * g / 2.0)
    wheels = 2  # 一侧轨道两个轮
    Pmax = R_near / wheels
    Pmin = R_far / wheels
    wheelbase = min(0.45 * Lk, 2.8 + 0.06 * Q + 0.05 * Lk)
    return {
        "Q_t": Q,
        "Lk_m": Lk,
        "Gt_t": Gt,
        "Gb_t": Gb,
        "Pmax_kN": Pmax,
        "Pmin_kN": Pmin,
        "wheelbase_m": wheelbase,
        "wheels_per_side": wheels,
        "dynamic": 1.05,
        "alpha_h": crane_horizontal_factor(Q),
        "note": (
            "吊车轮压为简化估算（桥架、小车质量按吨位与跨度估计，并乘 1.15），"
            "不是制造厂样本。竖向动力系数按软钩、工作级别不高于 A5 取 1.05"
            "（GB 50009-2012 第 6 章）。正式施工图应采用样本最大轮压。"
        ),
    }


def crane_beam_M_V(P_kN: float, L_m: float, c_m: float) -> tuple[float, float]:
    """两台相等轮压在简支吊车梁上的最大弯矩与支座反力（也是柱的最大竖向力）。"""
    if c_m >= L_m - 1e-6:
        return P_kN * L_m / 4.0, P_kN
    M = P_kN * (2.0 * L_m - c_m) ** 2 / (8.0 * L_m)
    R = P_kN * (2.0 * L_m - c_m) / L_m
    return M, R
