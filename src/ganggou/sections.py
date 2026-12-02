"""截面库与截面特性。

热轧 H 型钢外形尺寸取自 GB/T 11263 的常用规格。
截面面积、惯性矩按翼缘与腹板的矩形组合计算，不计轧制圆角，
与型钢表列值通常相差在数个百分点以内，计算书中加以说明。
冷弯 C、Z 形截面按板件中线矩形组合，并计算惯性积，用于斜弯曲应力。
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field


@dataclass
class Section:
    name: str
    kind: str  # HI, HI_TAPER_NOTE, CHS, ANGLE2, C, Z, BAR, PLATE
    h: float  # mm 外轮廓高
    b: float  # mm 翼缘宽或管径
    tw: float
    tf: float
    A: float  # mm²
    Ix: float  # mm4 绕强轴（几何轴）
    Iy: float
    ix: float
    iy: float
    Wx: float  # mm³ 弹性模量（强轴，按最外纤维）
    Wy: float
    weight: float  # kg/m
    note: str = ""
    # 冷弯截面附加
    Ixy: float = 0.0
    cx: float = 0.0  # 形心，相对截面局部原点
    cy: float = 0.0
    corners: list = field(default_factory=list)  # (x,y) mm 相对形心，用于应力取样
    # 分类
    rolled: bool = False
    family: str = ""  # HW HM HN WELD C Z CHS 2L BAR
    # 变截面配对时的小端高度；等截面等于 h
    h2: float = 0.0

    def __post_init__(self) -> None:
        if self.h2 <= 0:
            self.h2 = self.h

    @property
    def weight_per_m(self) -> float:
        return self.weight


def _mass(A_mm2: float) -> float:
    return A_mm2 * 1e-6 * 7850.0


def welded_I(h: float, b: float, tw: float, tf: float, name: str | None = None) -> Section:
    """焊接工字形。h 为截面总高，b 为翼缘宽，单位 mm。"""
    hw = h - 2 * tf
    if hw <= 1 or tw <= 0 or tf <= 0 or b <= tw:
        raise ValueError("焊接工字形尺寸不成立")
    A = 2 * b * tf + hw * tw
    Ix = (b * h**3 - (b - tw) * hw**3) / 12.0
    Iy = 2 * (tf * b**3) / 12.0 + (hw * tw**3) / 12.0
    Wx = Ix / (h / 2.0)
    Wy = Iy / (b / 2.0)
    nm = name or f"H{int(round(h))}×{int(round(b))}×{tw:g}×{tf:g}"
    return Section(
        name=nm,
        kind="HI",
        h=h,
        b=b,
        tw=tw,
        tf=tf,
        A=A,
        Ix=Ix,
        Iy=Iy,
        ix=math.sqrt(Ix / A),
        iy=math.sqrt(Iy / A),
        Wx=Wx,
        Wy=Wy,
        weight=_mass(A),
        family="WELD",
        note="焊接H形截面",
    )


def rolled_H(family: str, h: float, b: float, tw: float, tf: float) -> Section:
    sec = welded_I(h, b, tw, tf, name=f"{family}{int(h)}×{int(b)}×{tw:g}×{tf:g}")
    sec.rolled = True
    sec.family = family
    sec.note = f"热轧{family}型钢，特性未计圆角"
    return sec


def chs(D: float, t: float) -> Section:
    d = D - 2 * t
    if d <= 0:
        raise ValueError("钢管壁厚过大")
    A = math.pi / 4.0 * (D**2 - d**2)
    I = math.pi / 64.0 * (D**4 - d**4)
    i = math.sqrt(I / A)
    W = I / (D / 2.0)
    return Section(
        name=f"φ{D:g}×{t:g}",
        kind="CHS",
        h=D,
        b=D,
        tw=t,
        tf=t,
        A=A,
        Ix=I,
        Iy=I,
        ix=i,
        iy=i,
        Wx=W,
        Wy=W,
        weight=_mass(A),
        family="CHS",
        note="圆钢管",
    )


def round_bar(d: float) -> Section:
    A = math.pi * d**2 / 4.0
    I = math.pi * d**4 / 64.0
    i = d / 4.0
    return Section(
        name=f"φ{d:g}",
        kind="BAR",
        h=d,
        b=d,
        tw=d,
        tf=d,
        A=A,
        Ix=I,
        Iy=I,
        ix=i,
        iy=i,
        Wx=I / (d / 2),
        Wy=I / (d / 2),
        weight=_mass(A),
        family="BAR",
        note="圆钢",
    )


def equal_angle(leg: float, t: float) -> tuple[float, float, float, float, float]:
    """单个等边角钢（中线近似）返回 A, Ix(关于形心平行于一边), iy_min 的粗算。"""
    # 两个矩形相减重叠
    A = t * (2 * leg - t)
    # 形心距肢背
    xc = (leg**2 + leg * t - t**2) / (2 * (2 * leg - t))  # 更精确的公式略
    # 使用常见近似：形心 xc = (leg + t) / 4? 标准公式：
    xc = (leg * t * (leg / 2) + (leg - t) * t * (t / 2)) / A
    Ix_back = t * leg**3 / 3.0 + t**3 * (leg - t) / 3.0
    Ix = Ix_back - A * xc**2
    # 最小回转半径约 0.195*leg 量级，这里用 Ix 对应的 i（平行轴，不是主轴最小）
    i_parallel = math.sqrt(max(Ix, 1.0) / A)
    # 主轴最小惯性矩近似 0.15 倍平行轴（等边角钢 i_v ≈ 0.195 b，i_x≈0.3 b）
    i_min = 0.195 * (leg - t / 2)
    Imin = A * i_min**2
    return A, Ix, i_parallel, i_min, Imin


def double_angle(leg: float, t: float, gap: float = 10.0) -> Section:
    """双等边角钢，肢背间距 gap，用于支撑。长边组成的组合截面。"""
    A1, Ix1, _ip, i_min, Imin = equal_angle(leg, t)
    A = 2 * A1
    # 绕两角钢对称轴（垂直于垫板、穿过间隙）：每个角钢形心离组合形心约 (gap/2 + xc)
    xc = (leg * t * (leg / 2.0) + (leg - t) * t * (t / 2.0)) / A1
    dist = gap / 2.0 + xc
    I_gap = 2 * (Imin + A1 * dist**2)  # 保守地用单肢最小惯矩移轴，偏安全
    I_flat = 2 * Ix1  # 两肢平行方向的惯性矩（各自绕自身形心后，组合轴与该轴重合时不移轴）
    # 取较小者作为 iy 控制
    Ix = max(I_gap, I_flat)
    Iy = min(I_gap, I_flat)
    ix = math.sqrt(Ix / A)
    iy = math.sqrt(Iy / A)
    # 模量近似
    Wx = Ix / (leg / 2 + gap / 2)
    Wy = Iy / (leg / 2)
    return Section(
        name=f"2L{leg:g}×{t:g}",
        kind="ANGLE2",
        h=leg,
        b=2 * leg + gap,
        tw=t,
        tf=t,
        A=A,
        Ix=Ix,
        Iy=Iy,
        ix=ix,
        iy=iy,
        Wx=Wx,
        Wy=Wy,
        weight=_mass(A),
        family="2L",
        note=f"双等边角钢，肢背间隙 {gap:g} mm，回转半径按简化移轴",
    )


def _accumulate(rects: list[tuple[float, float, float, float]]):
    """rects: (cx, cy, w, h) 矩形。返回 A, cx, cy, Ix, Iy, Ixy（关于形心）。"""
    A = 0.0
    sx = 0.0
    sy = 0.0
    for cx, cy, w, h in rects:
        a = w * h
        A += a
        sx += a * cx
        sy += a * cy
    if A <= 0:
        raise ValueError("空截面")
    xbar = sx / A
    ybar = sy / A
    Ix = Iy = Ixy = 0.0
    for cx, cy, w, h in rects:
        a = w * h
        Ix += w * h**3 / 12.0 + a * (cy - ybar) ** 2
        Iy += h * w**3 / 12.0 + a * (cx - xbar) ** 2
        Ixy += a * (cx - xbar) * (cy - ybar)
    return A, xbar, ybar, Ix, Iy, Ixy


def _corners_of(rects, xbar, ybar):
    pts = []
    for cx, cy, w, h in rects:
        for dx in (-w / 2, w / 2):
            for dy in (-h / 2, h / 2):
                pts.append((cx + dx - xbar, cy + dy - ybar))
    return pts


def c_section(H: float, B: float, C: float, t: float) -> Section:
    """冷弯 C 形钢，外轮廓 H×B，卷边 C，壁厚 t。翼缘沿 +x，腹板在 x=0。"""
    web_h = H - t
    flg_w = B - t
    lip_h = max(C - t / 2.0, t)
    yf = (H - t) / 2.0
    rects = [
        (0.0, 0.0, t, web_h),
        (flg_w / 2.0, yf, flg_w, t),
        (flg_w / 2.0, -yf, flg_w, t),
        (flg_w - t / 2.0, yf - lip_h / 2.0, t, lip_h),
        (flg_w - t / 2.0, -yf + lip_h / 2.0, t, lip_h),
    ]
    A, xbar, ybar, Ix, Iy, Ixy = _accumulate(rects)
    corners = _corners_of(rects, xbar, ybar)
    # 最外纤维
    ys = [abs(p[1]) for p in corners] or [H / 2]
    xs = [abs(p[0]) for p in corners] or [B / 2]
    ymax = max(ys)
    xmax = max(xs)
    Wx = Ix / ymax
    Wy = Iy / xmax
    return Section(
        name=f"C{H:g}×{B:g}×{C:g}×{t:g}",
        kind="C",
        h=H,
        b=B,
        tw=t,
        tf=t,
        A=A,
        Ix=Ix,
        Iy=Iy,
        ix=math.sqrt(Ix / A),
        iy=math.sqrt(Iy / A),
        Wx=Wx,
        Wy=Wy,
        weight=_mass(A),
        Ixy=Ixy,
        cx=xbar,
        cy=ybar,
        corners=corners,
        family="C",
        note="冷弯卷边C形钢，板件中线矩形组合",
    )


def z_section(H: float, B: float, C: float, t: float) -> Section:
    """冷弯 Z 形钢。上翼缘指向 +x，下翼缘指向 -x。"""
    web_h = H - t
    flg_w = B - t
    lip_h = max(C - t / 2.0, t)
    yf = (H - t) / 2.0
    rects = [
        (0.0, 0.0, t, web_h),
        (flg_w / 2.0, yf, flg_w, t),
        (-flg_w / 2.0, -yf, flg_w, t),
        (flg_w - t / 2.0, yf - lip_h / 2.0, t, lip_h),
        (-(flg_w - t / 2.0), -yf + lip_h / 2.0, t, lip_h),
    ]
    A, xbar, ybar, Ix, Iy, Ixy = _accumulate(rects)
    corners = _corners_of(rects, xbar, ybar)
    ys = [abs(p[1]) for p in corners] or [H / 2]
    xs = [abs(p[0]) for p in corners] or [B / 2]
    Wx = Ix / max(ys)
    Wy = Iy / max(xs)
    return Section(
        name=f"Z{H:g}×{B:g}×{C:g}×{t:g}",
        kind="Z",
        h=H,
        b=B,
        tw=t,
        tf=t,
        A=A,
        Ix=Ix,
        Iy=Iy,
        ix=math.sqrt(max(Ix, 1e-6) / A),
        iy=math.sqrt(max(Iy, 1e-6) / A),
        Wx=Wx,
        Wy=Wy,
        weight=_mass(A),
        Ixy=Ixy,
        cx=xbar,
        cy=ybar,
        corners=corners,
        family="Z",
        note="冷弯卷边Z形钢，板件中线矩形组合",
    )


def cold_stress(sec: Section, Mx_nmm: float, My_nmm: float) -> float:
    """斜弯曲正应力最大值，N/mm²。Mx、My 单位 N·mm，几何轴。"""
    delta = sec.Ix * sec.Iy - sec.Ixy**2
    if delta <= 1.0 or not sec.corners:
        return abs(Mx_nmm) / max(sec.Wx, 1.0) + abs(My_nmm) / max(sec.Wy, 1.0)
    worst = 0.0
    for x, y in sec.corners:
        sig = ((Mx_nmm * sec.Iy - My_nmm * sec.Ixy) * y + (My_nmm * sec.Ix - Mx_nmm * sec.Ixy) * x) / delta
        worst = max(worst, abs(sig))
    return worst


# ---------- 库 ----------

_ROLLED_RAW = [
    ("HW", 200, 200, 8, 12),
    ("HW", 250, 250, 9, 14),
    ("HW", 300, 300, 10, 15),
    ("HW", 350, 350, 12, 19),
    ("HW", 400, 400, 13, 21),
    ("HM", 194, 150, 6, 9),
    ("HM", 244, 175, 7, 11),
    ("HM", 294, 200, 8, 12),
    ("HM", 340, 250, 9, 14),
    ("HM", 390, 300, 10, 16),
    ("HM", 440, 300, 11, 18),
    ("HM", 488, 300, 11, 18),
    ("HM", 582, 300, 12, 17),
    ("HM", 594, 302, 14, 23),
    ("HN", 200, 100, 5.5, 8),
    ("HN", 250, 125, 6, 9),
    ("HN", 300, 150, 6.5, 9),
    ("HN", 350, 175, 7, 11),
    ("HN", 400, 200, 8, 13),
    ("HN", 450, 200, 9, 14),
    ("HN", 500, 200, 10, 16),
    ("HN", 550, 200, 10, 16),
    ("HN", 600, 200, 11, 17),
    ("HN", 700, 300, 13, 24),
]

_CHS_RAW = [
    (89, 4),
    (114, 4),
    (140, 4.5),
    (159, 6),
    (180, 6),
    (219, 6),
    (219, 8),
    (245, 6.5),
    (273, 6),
    (273, 8),
    (299, 8),
    (325, 8),
    (351, 8),
    (377, 9),
    (402, 10),
    (426, 10),
]

_COLD = [
    (120, 50, 20, 2.0),
    (140, 50, 20, 2.0),
    (140, 60, 20, 2.2),
    (160, 60, 20, 2.0),
    (160, 60, 20, 2.5),
    (180, 70, 20, 2.2),
    (180, 70, 20, 2.5),
    (200, 70, 20, 2.5),
    (220, 75, 20, 2.5),
    (250, 75, 20, 2.5),
    (250, 80, 20, 3.0),
    (280, 80, 20, 3.0),
    (300, 80, 20, 3.0),
    (300, 100, 20, 3.0),
]


def rolled_library() -> list[Section]:
    return [rolled_H(*row) for row in _ROLLED_RAW]


def chs_library() -> list[Section]:
    return [chs(D, t) for D, t in _CHS_RAW]


def c_library() -> list[Section]:
    return [c_section(*row) for row in _COLD]


def z_library() -> list[Section]:
    return [z_section(*row) for row in _COLD]


def bar_library() -> list[Section]:
    return [round_bar(d) for d in (12, 14, 16, 18, 20, 22, 25, 28, 30)]


def double_angle_library() -> list[Section]:
    return [double_angle(leg, t) for leg, t in ((63, 6), (70, 6), (75, 6), (80, 8), (90, 8), (100, 8), (100, 10), (125, 10), (140, 12), (160, 12))]


def welded_library() -> list[Section]:
    secs: list[Section] = []
    flanges = [
        (160, 8),
        (180, 8),
        (200, 10),
        (220, 10),
        (250, 12),
        (280, 12),
        (300, 14),
        (320, 14),
        (350, 16),
        (400, 16),
        (450, 18),
        (500, 20),
    ]
    for h in range(250, 1301, 50):
        for bf, tf in flanges:
            if bf < h / 5.5 or bf > h * 0.95:
                continue
            for tw in (6, 8, 10, 12, 14, 16):
                if tw > tf + 4:
                    continue
                hw = h - 2 * tf
                if hw <= 80:
                    continue
                if hw / tw > 130:
                    continue
                if (bf / 2) / tf > 16:
                    continue
                secs.append(welded_I(float(h), float(bf), float(tw), float(tf)))
    secs.sort(key=lambda s: (s.weight, s.h, s.b))
    return secs


_CACHE: dict[str, list[Section]] = {}


def library(kind: str) -> list[Section]:
    if kind not in _CACHE:
        _CACHE[kind] = {
            "rolled": rolled_library(),
            "welded": welded_library(),
            "chs": chs_library(),
            "c": c_library(),
            "z": z_library(),
            "bar": bar_library(),
            "2l": double_angle_library(),
        }[kind]
    return _CACHE[kind]


def all_named() -> dict[str, Section]:
    out: dict[str, Section] = {}
    for kind in ("rolled", "welded", "chs", "c", "z", "bar", "2l"):
        for s in library(kind):
            out[s.name] = s
    return out


def frame_column_candidates() -> list[Section]:
    secs = [s for s in library("rolled") if s.family in ("HW", "HM")]
    secs += [s for s in library("welded") if s.h >= 300]
    secs.sort(key=lambda s: s.weight)
    return secs


def frame_beam_candidates() -> list[Section]:
    secs = [s for s in library("rolled") if s.family in ("HN", "HM")]
    secs += [s for s in library("welded") if 300 <= s.h <= 1000 and s.b <= 400]
    secs.sort(key=lambda s: s.weight)
    return secs


def portal_candidates() -> list[Section]:
    return library("welded")


def taper_pair(base: Section, ratio: float = 0.62) -> Section:
    """由大端截面生成小端焊接截面，翼缘与腹板厚度不变，高度缩小。"""
    h2 = max(250.0, round((base.h * ratio) / 50.0) * 50.0)
    h2 = min(h2, base.h)
    if abs(h2 - base.h) < 1:
        return base
    small = welded_I(h2, base.b, base.tw, base.tf)
    return small
