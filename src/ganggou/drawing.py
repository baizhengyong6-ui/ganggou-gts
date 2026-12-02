"""施工图文档模型：图层、图元、捕捉、撤销。与界面无关，便于测试。"""

from __future__ import annotations

import copy
import math
import uuid
from dataclasses import dataclass, field


LAYER_COLORS = {
    "图框": "#102033",
    "轴线": "#C0392B",
    "轴号": "#C0392B",
    "柱": "#1F4E79",
    "梁": "#1F4E79",
    "檩条": "#2E6B4E",
    "墙梁": "#3D6B4F",
    "支撑": "#B86E00",
    "吊车梁": "#6A3A7A",
    "标注": "#333333",
    "文字": "#1A1A1A",
    "尺寸": "#333333",
    "节点": "#6B3A2A",
    "填充": "#8AA0B2",
    "表格": "#1A1A1A",
    "剖切": "#1A1A1A",
}

DEFAULT_LAYERS = [
    ("图框", 0.70),
    ("轴线", 0.15),
    ("轴号", 0.25),
    ("柱", 0.50),
    ("梁", 0.35),
    ("檩条", 0.18),
    ("墙梁", 0.18),
    ("支撑", 0.25),
    ("吊车梁", 0.35),
    ("标注", 0.13),
    ("文字", 0.18),
    ("尺寸", 0.13),
    ("节点", 0.35),
    ("填充", 0.13),
    ("表格", 0.18),
    ("剖切", 0.50),
]


@dataclass
class Layer:
    name: str
    color: str
    visible: bool = True
    locked: bool = False
    lineweight: float = 0.25

    def to_dict(self):
        return self.__dict__.copy()

    @classmethod
    def from_dict(cls, d):
        return cls(**d)


@dataclass
class Entity:
    eid: str
    kind: str
    layer: str
    geom: dict
    color: str = ""
    lineweight: float = 0.25

    def to_dict(self):
        return {"eid": self.eid, "kind": self.kind, "layer": self.layer, "geom": copy.deepcopy(self.geom), "color": self.color, "lineweight": self.lineweight}

    @classmethod
    def from_dict(cls, d):
        return cls(d["eid"], d["kind"], d["layer"], copy.deepcopy(d["geom"]), d.get("color", ""), d.get("lineweight", 0.25))


def text_width(text: str, height: float) -> float:
    w = 0.0
    for ch in text:
        w += height if ord(ch) > 127 else height * 0.55
    return w


class DrawingDocument:
    def __init__(self, name: str = "图纸", number: str = "结施-01", paper: str = "A1", scale_denom: int = 100):
        self.name = name
        self.number = number
        self.paper = paper
        self.scale_denom = int(scale_denom)
        self.layers: dict[str, Layer] = {}
        for name_, lw in DEFAULT_LAYERS:
            self.layers[name_] = Layer(name_, LAYER_COLORS.get(name_, "#222222"), lineweight=lw)
        self.entities: list[Entity] = []
        self._undo: list = []
        self._redo: list = []
        self.page_w, self.page_h = _paper_size(paper)

    def _snap(self):
        self._undo.append(self._snapshot())
        self._redo.clear()
        if len(self._undo) > 80:
            self._undo.pop(0)

    def _snapshot(self):
        return {
            "entities": [e.to_dict() for e in self.entities],
            "layers": {k: v.to_dict() for k, v in self.layers.items()},
        }

    def _restore(self, snap):
        self.entities = [Entity.from_dict(e) for e in snap["entities"]]
        self.layers = {k: Layer.from_dict(v) for k, v in snap["layers"].items()}

    def undo(self) -> bool:
        if not self._undo:
            return False
        self._redo.append(self._snapshot())
        self._restore(self._undo.pop())
        return True

    def redo(self) -> bool:
        if not self._redo:
            return False
        self._undo.append(self._snapshot())
        self._restore(self._redo.pop())
        return True

    def add_layer(self, name: str, color: str | None = None, lineweight: float = 0.25):
        if name not in self.layers:
            self._snap()
            self.layers[name] = Layer(name, color or LAYER_COLORS.get(name, "#222"), lineweight=lineweight)
        return self.layers[name]

    def _add(self, kind, layer, geom, lineweight=None) -> Entity:
        self._snap()
        if layer not in self.layers:
            self.layers[layer] = Layer(layer, LAYER_COLORS.get(layer, "#222"))
        lw = self.layers[layer].lineweight if lineweight is None else lineweight
        ent = Entity(uuid.uuid4().hex[:10], kind, layer, geom, "", lw)
        self.entities.append(ent)
        return ent

    def add_line(self, x1, y1, x2, y2, layer="梁", dash="solid"):
        return self._add("line", layer, {"x1": x1, "y1": y1, "x2": x2, "y2": y2, "dash": dash})

    def add_polyline(self, points, layer="梁", closed=False):
        return self._add("polyline", layer, {"points": [[float(x), float(y)] for x, y in points], "closed": closed})

    def add_rect(self, x, y, w, h, layer="柱"):
        return self.add_polyline([(x, y), (x + w, y), (x + w, y + h), (x, y + h)], layer, closed=True)

    def add_circle(self, cx, cy, r, layer="轴号"):
        return self._add("circle", layer, {"cx": cx, "cy": cy, "r": r})

    def add_arc(self, cx, cy, r, a0, a1, layer="节点"):
        return self._add("arc", layer, {"cx": cx, "cy": cy, "r": r, "a0": a0, "a1": a1})

    def add_text(self, x, y, text, height=3.5, layer="文字", align="left", angle=0.0):
        return self._add("text", layer, {"x": x, "y": y, "text": str(text), "h": height, "align": align, "angle": angle})

    def add_dim(self, x1, y1, x2, y2, offset=8.0, layer="尺寸", text=None):
        return self._add(
            "dim",
            layer,
            {"x1": x1, "y1": y1, "x2": x2, "y2": y2, "offset": offset, "text": text, "scale": self.scale_denom},
        )

    def add_hatch(self, points, spacing=2.0, angle=45.0, layer="填充"):
        return self._add("hatch", layer, {"points": [[float(x), float(y)] for x, y in points], "spacing": spacing, "angle": angle})

    def delete(self, eids) -> int:
        eids = set(eids)
        if not any(e.eid in eids for e in self.entities):
            return 0
        self._snap()
        before = len(self.entities)
        self.entities = [e for e in self.entities if e.eid not in eids or self._locked(e.layer)]
        return before - len(self.entities)

    def move(self, eids, dx, dy) -> int:
        eids = set(eids)
        targets = [e for e in self.entities if e.eid in eids and not self._locked(e.layer)]
        if not targets or (abs(dx) < 1e-12 and abs(dy) < 1e-12):
            return 0
        self._snap()
        for e in self.entities:
            if e.eid in eids and not self._locked(e.layer):
                _translate(e.geom, dx, dy)
        return len(targets)

    def copy_entities(self, eids, dx, dy) -> list[str]:
        eids = set(eids)
        src = [e for e in self.entities if e.eid in eids]
        if not src:
            return []
        self._snap()
        new_ids = []
        for e in src:
            geom = copy.deepcopy(e.geom)
            _translate(geom, dx, dy)
            ent = Entity(uuid.uuid4().hex[:10], e.kind, e.layer, geom, e.color, e.lineweight)
            self.entities.append(ent)
            new_ids.append(ent.eid)
        return new_ids

    def _locked(self, name: str) -> bool:
        layer = self.layers.get(name)
        return bool(layer and layer.locked)

    def set_text(self, eid, text) -> bool:
        for e in self.entities:
            if e.eid == eid and e.kind == "text":
                self._snap()
                e.geom["text"] = str(text)
                return True
            if e.eid == eid and e.kind == "dim":
                self._snap()
                e.geom["text"] = str(text)
                return True
        return False

    def to_dict(self):
        return {
            "name": self.name,
            "number": self.number,
            "paper": self.paper,
            "scale_denom": self.scale_denom,
            "page_w": self.page_w,
            "page_h": self.page_h,
            "layers": {k: v.to_dict() for k, v in self.layers.items()},
            "entities": [e.to_dict() for e in self.entities],
        }

    @classmethod
    def from_dict(cls, d):
        doc = cls(d.get("name", "图纸"), d.get("number", ""), d.get("paper", "A1"), d.get("scale_denom", 100))
        doc.layers = {k: Layer.from_dict(v) for k, v in d.get("layers", {}).items()}
        doc.entities = [Entity.from_dict(e) for e in d.get("entities", [])]
        return doc

    def visible_entities(self):
        for e in self.entities:
            layer = self.layers.get(e.layer)
            if layer is None or layer.visible:
                yield e

    def bbox(self):
        xs, ys = [], []
        for e in self.entities:
            for x, y in _points_of(e):
                xs.append(x)
                ys.append(y)
        if not xs:
            return (0, 0, self.page_w, self.page_h)
        return (min(xs), min(ys), max(xs), max(ys))

    def hit(self, x, y, tol):
        best = None
        best_d = tol
        for e in reversed(list(self.visible_entities())):
            layer = self.layers.get(e.layer)
            if layer and layer.locked:
                continue
            d = _distance_to(e, x, y)
            if d is not None and d < best_d:
                best_d = d
                best = e.eid
        return best

    def snap(self, x, y, tol, modes, grid=5.0):
        """返回 (sx, sy, kind) 或 None。优先级：端点、中点、交点、圆心、网格。"""
        modes = set(modes or [])
        best = None
        best_d = tol
        segs = []
        for e in self.visible_entities():
            if e.kind == "line":
                g = e.geom
                segs.append(((g["x1"], g["y1"]), (g["x2"], g["y2"])))
            elif e.kind == "polyline":
                pts = e.geom["points"]
                for a, b in zip(pts, pts[1:]):
                    segs.append((tuple(a), tuple(b)))
                if e.geom.get("closed") and len(pts) > 2:
                    segs.append((tuple(pts[-1]), tuple(pts[0])))
        if "endpoint" in modes or "midpoint" in modes:
            for a, b in segs:
                cands = []
                if "endpoint" in modes:
                    cands += [("endpoint", a), ("endpoint", b)]
                if "midpoint" in modes:
                    cands.append(("midpoint", ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)))
                for kind, p in cands:
                    d = math.hypot(p[0] - x, p[1] - y)
                    if d < best_d:
                        best_d = d
                        best = (p[0], p[1], kind)
        if "center" in modes:
            for e in self.visible_entities():
                if e.kind in ("circle", "arc"):
                    p = (e.geom["cx"], e.geom["cy"])
                    d = math.hypot(p[0] - x, p[1] - y)
                    if d < best_d:
                        best_d = d
                        best = (p[0], p[1], "center")
        if "intersection" in modes:
            for i in range(len(segs)):
                for j in range(i + 1, len(segs)):
                    ip = _seg_intersect(segs[i][0], segs[i][1], segs[j][0], segs[j][1])
                    if ip is None:
                        continue
                    d = math.hypot(ip[0] - x, ip[1] - y)
                    if d < best_d:
                        best_d = d
                        best = (ip[0], ip[1], "intersection")
        if best:
            return best
        if "grid" in modes and grid > 0:
            gx = round(x / grid) * grid
            gy = round(y / grid) * grid
            if math.hypot(gx - x, gy - y) <= tol:
                return (gx, gy, "grid")
        return None


def _paper_size(paper: str):
    return {"A0": (1189, 841), "A1": (841, 594), "A2": (594, 420), "A3": (420, 297)}.get(paper, (841, 594))


def _translate(geom, dx, dy):
    for k in ("x", "y", "x1", "y1", "x2", "y2", "cx", "cy"):
        if k in geom and k.startswith("x"):
            geom[k] = geom[k] + dx
        elif k in geom and k.startswith("y"):
            geom[k] = geom[k] + dy
        elif k in geom and k.startswith("c"):
            geom[k] = geom[k] + (dx if k == "cx" else dy)
    if "points" in geom:
        geom["points"] = [[p[0] + dx, p[1] + dy] for p in geom["points"]]


def _points_of(e: Entity):
    g = e.geom
    if e.kind == "line":
        return [(g["x1"], g["y1"]), (g["x2"], g["y2"])]
    if e.kind in ("polyline", "hatch"):
        return [tuple(p) for p in g["points"]]
    if e.kind == "circle":
        return [(g["cx"] - g["r"], g["cy"]), (g["cx"] + g["r"], g["cy"])]
    if e.kind == "arc":
        return [(g["cx"], g["cy"])]
    if e.kind == "text":
        return [(g["x"], g["y"])]
    if e.kind == "dim":
        return [(g["x1"], g["y1"]), (g["x2"], g["y2"])]
    return []


def _distance_to(e: Entity, x, y) -> float | None:
    if e.kind == "line":
        return _pt_seg(x, y, e.geom["x1"], e.geom["y1"], e.geom["x2"], e.geom["y2"])
    if e.kind == "polyline":
        pts = e.geom["points"]
        best = None
        seq = list(zip(pts, pts[1:]))
        if e.geom.get("closed") and len(pts) > 2:
            seq.append((pts[-1], pts[0]))
        for a, b in seq:
            d = _pt_seg(x, y, a[0], a[1], b[0], b[1])
            best = d if best is None else min(best, d)
        return best
    if e.kind == "circle":
        return abs(math.hypot(x - e.geom["cx"], y - e.geom["cy"]) - e.geom["r"])
    if e.kind == "text":
        return math.hypot(x - e.geom["x"], y - e.geom["y"])
    if e.kind == "dim":
        return _pt_seg(x, y, e.geom["x1"], e.geom["y1"], e.geom["x2"], e.geom["y2"])
    return None


def _pt_seg(px, py, x1, y1, x2, y2):
    vx, vy = x2 - x1, y2 - y1
    l2 = vx * vx + vy * vy
    if l2 < 1e-12:
        return math.hypot(px - x1, py - y1)
    t = max(0.0, min(1.0, ((px - x1) * vx + (py - y1) * vy) / l2))
    return math.hypot(px - (x1 + t * vx), py - (y1 + t * vy))


def _seg_intersect(a, b, c, d):
    def cross(u, v):
        return u[0] * v[1] - u[1] * v[0]

    r = (b[0] - a[0], b[1] - a[1])
    s = (d[0] - c[0], d[1] - c[1])
    denom = cross(r, s)
    if abs(denom) < 1e-12:
        return None
    qp = (c[0] - a[0], c[1] - a[1])
    t = cross(qp, s) / denom
    u = cross(qp, r) / denom
    if 0 <= t <= 1 and 0 <= u <= 1:
        return (a[0] + t * r[0], a[1] + t * r[1])
    return None


def explode_dim(geom) -> list[dict]:
    """把尺寸拆成线段和文字，供屏幕、PDF、DXF 共用。"""
    x1, y1, x2, y2 = geom["x1"], geom["y1"], geom["x2"], geom["y2"]
    dx, dy = x2 - x1, y2 - y1
    L = math.hypot(dx, dy) or 1.0
    nx, ny = -dy / L, dx / L
    off = geom.get("offset", 8.0)
    ax, ay = x1 + nx * off, y1 + ny * off
    bx, by = x2 + nx * off, y2 + ny * off
    scale = geom.get("scale") or 1
    dist_mm = L * scale
    label = geom.get("text") or str(int(round(dist_mm)))
    tick = 1.6
    ang = math.radians(45)
    tx, ty = math.cos(ang) * tick, math.sin(ang) * tick
    h = 2.5
    mx, my = (ax + bx) / 2, (ay + by) / 2
    # 文字离开尺寸线一点
    primitives = [
        {"kind": "line", "x1": x1, "y1": y1, "x2": ax + nx * 1.2, "y2": ay + ny * 1.2},
        {"kind": "line", "x1": x2, "y1": y2, "x2": bx + nx * 1.2, "y2": by + ny * 1.2},
        {"kind": "line", "x1": ax, "y1": ay, "x2": bx, "y2": by},
        {"kind": "line", "x1": ax - tx, "y1": ay - ty, "x2": ax + tx, "y2": ay + ty},
        {"kind": "line", "x1": bx - tx, "y1": by - ty, "x2": bx + tx, "y2": by + ty},
        {"kind": "text", "x": mx + nx * 1.2, "y": my + ny * 1.2, "text": label, "h": h, "align": "middle"},
    ]
    return primitives


def explode_hatch(geom) -> list[tuple[float, float, float, float]]:
    pts = geom.get("points") or []
    if len(pts) < 3:
        return []
    spacing = max(float(geom.get("spacing") or 2.0), 0.4)
    angle = math.radians(float(geom.get("angle") or 45.0))
    ca, sa = math.cos(-angle), math.sin(-angle)

    def rot(p, c, s):
        return (p[0] * c - p[1] * s, p[0] * s + p[1] * c)

    local = [rot(p, ca, sa) for p in pts]
    ys = [p[1] for p in local]
    y0, y1 = min(ys), max(ys)
    lines = []
    y = y0 + spacing * 0.5
    n = len(local)
    while y < y1 - 1e-6:
        xs = []
        for i in range(n):
            a = local[i]
            b = local[(i + 1) % n]
            if abs(a[1] - b[1]) < 1e-9:
                continue
            if (a[1] <= y < b[1]) or (b[1] <= y < a[1]):
                t = (y - a[1]) / (b[1] - a[1])
                xs.append(a[0] + t * (b[0] - a[0]))
        xs.sort()
        for i in range(0, len(xs) - 1, 2):
            p = rot((xs[i], y), ca, -sa)  # inverse rotation: cos(+angle)
            # rot with -angle then inverse is rot with +angle. ca,sa were for -angle.
            # inverse of rot(c,s) is rot(c,-s) but c,s already are cos(-a), sin(-a).
            # inverse: cos(a)=ca, sin(a)=-sa? cos(-a)=ca, sin(-a)=sa, inverse uses cos(a)=ca, sin(a)=-sa.
            c2, s2 = ca, -sa
            p1 = (xs[i] * c2 - y * s2, xs[i] * s2 + y * c2)
            p2 = (xs[i + 1] * c2 - y * s2, xs[i + 1] * s2 + y * c2)
            lines.append((p1[0], p1[1], p2[0], p2[1]))
        y += spacing
        if len(lines) > 800:
            break
    return lines


def add_title_block(doc: DrawingDocument, project: str, drawing: str, number: str, scale_text: str, date: str = "2026-12"):
    """A 系列图纸的图框、标题栏和会签栏。坐标单位 mm，原点在左下。"""
    w, h = doc.page_w, doc.page_h
    doc.add_rect(0, 0, w, h, "图框")
    doc.add_rect(25, 10, w - 35, h - 20, "图框")
    # 标题栏 180 × 48，内框右下
    x0, y0 = w - 10 - 180, 10
    doc.add_rect(x0, y0, 180, 48, "表格")
    # 横线
    for i, yy in enumerate((12, 12, 12, 12)):
        y = y0 + i * 12
        doc.add_line(x0, y, x0 + 180, y, "表格")
    doc.add_line(x0 + 22, y0, x0 + 22, y0 + 48, "表格")
    doc.add_line(x0 + 70, y0 + 24, x0 + 70, y0 + 48, "表格")
    doc.add_line(x0 + 92, y0 + 24, x0 + 92, y0 + 48, "表格")
    doc.add_line(x0 + 118, y0 + 24, x0 + 118, y0 + 48, "表格")
    doc.add_line(x0 + 140, y0 + 24, x0 + 140, y0 + 48, "表格")
    labels = [
        (x0 + 2, y0 + 38, "工程"),
        (x0 + 24, y0 + 38, project[:18]),
        (x0 + 2, y0 + 26, "图名"),
        (x0 + 24, y0 + 26, drawing[:16]),
        (x0 + 72, y0 + 38, "图号"),
        (x0 + 94, y0 + 38, number),
        (x0 + 120, y0 + 38, "比例"),
        (x0 + 142, y0 + 38, scale_text),
        (x0 + 72, y0 + 26, "日期"),
        (x0 + 94, y0 + 26, date),
        (x0 + 120, y0 + 26, "阶段"),
        (x0 + 142, y0 + 26, "施工图"),
        (x0 + 2, y0 + 14, "设计"),
        (x0 + 24, y0 + 14, ""),
        (x0 + 2, y0 + 2, "审核"),
        (x0 + 72, y0 + 14, "校对"),
        (x0 + 120, y0 + 14, "专业"),
        (x0 + 142, y0 + 14, "结构"),
        (x0 + 72, y0 + 2, "软件"),
        (x0 + 94, y0 + 2, "钢构图算 GTS"),
    ]
    for x, y, t in labels:
        doc.add_text(x, y, t, 2.6, "文字")
    # 会签栏
    hx = x0 - 90
    doc.add_rect(hx, y0 + 24, 88, 24, "表格")
    doc.add_line(hx, y0 + 36, hx + 88, y0 + 36, "表格")
    doc.add_line(hx + 22, y0 + 24, hx + 22, y0 + 48, "表格")
    doc.add_line(hx + 55, y0 + 24, hx + 55, y0 + 48, "表格")
    for x, y, t in (
        (hx + 2, y0 + 39, "会签"),
        (hx + 24, y0 + 39, "签名"),
        (hx + 58, y0 + 39, "日期"),
        (hx + 2, y0 + 27, "工艺"),
    ):
        doc.add_text(x, y, t, 2.4, "文字")
    doc.add_text(30, h - 16, f"{project}  {drawing}  {number}  {scale_text}", 3.2, "文字")


def ortho_point(x0, y0, x1, y1, enabled: bool):
    if not enabled:
        return x1, y1
    if abs(x1 - x0) >= abs(y1 - y0):
        return x1, y0
    return x0, y1
