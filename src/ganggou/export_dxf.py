"""把图纸写成 AutoCAD R2013 DXF（UTF-8）。扩展名必须是 .dxf，不伪装成 DWG。"""

from __future__ import annotations

from pathlib import Path

import ezdxf
from ezdxf import units

from .drawing import explode_dim, explode_hatch


ACI = {
    "图框": 7,
    "轴线": 1,
    "轴号": 1,
    "柱": 5,
    "梁": 4,
    "檩条": 3,
    "墙梁": 3,
    "支撑": 2,
    "吊车梁": 6,
    "标注": 7,
    "文字": 7,
    "尺寸": 7,
    "节点": 30,
    "填充": 8,
    "表格": 7,
    "剖切": 7,
}


def export_dxf(doc_draw, path: str | Path) -> Path:
    path = Path(path)
    if path.suffix.lower() != ".dxf":
        path = path.with_suffix(".dxf")
    dxf = ezdxf.new("R2013")
    dxf.units = units.MM
    dxf.styles.add("CN", font="simsun.ttf")
    for name, layer in doc_draw.layers.items():
        if name not in dxf.layers:
            dxf.layers.add(name, color=ACI.get(name, 7))
    msp = dxf.modelspace()
    for ent in doc_draw.entities:
        layer = ent.layer if ent.layer in dxf.layers else "0"
        g = ent.geom
        if ent.kind == "line":
            msp.add_line((g["x1"], g["y1"]), (g["x2"], g["y2"]), dxfattribs={"layer": layer})
        elif ent.kind == "polyline":
            pts = [(p[0], p[1]) for p in g["points"]]
            msp.add_lwpolyline(pts, close=bool(g.get("closed")), dxfattribs={"layer": layer})
        elif ent.kind == "circle":
            msp.add_circle((g["cx"], g["cy"]), g["r"], dxfattribs={"layer": layer})
        elif ent.kind == "arc":
            msp.add_arc((g["cx"], g["cy"]), g["r"], g["a0"], g["a1"], dxfattribs={"layer": layer})
        elif ent.kind == "text":
            msp.add_text(
                g["text"],
                height=g.get("h", 3.5),
                dxfattribs={"layer": layer, "style": "CN", "insert": (g["x"], g["y"])},
            )
        elif ent.kind == "dim":
            for prim in explode_dim(g):
                if prim["kind"] == "line":
                    msp.add_line((prim["x1"], prim["y1"]), (prim["x2"], prim["y2"]), dxfattribs={"layer": layer})
                else:
                    msp.add_text(prim["text"], height=prim["h"], dxfattribs={"layer": layer, "style": "CN", "insert": (prim["x"], prim["y"])})
        elif ent.kind == "hatch":
            lines = explode_hatch(g)
            for x1, y1, x2, y2 in lines:
                msp.add_line((x1, y1), (x2, y2), dxfattribs={"layer": layer})
            if g.get("points"):
                msp.add_lwpolyline([(p[0], p[1]) for p in g["points"]], close=True, dxfattribs={"layer": layer})
    path.parent.mkdir(parents=True, exist_ok=True)
    dxf.saveas(str(path))
    return path


def read_back(path: str | Path):
    dxf = ezdxf.readfile(str(path))
    msp = dxf.modelspace()
    texts = []
    n = 0
    for e in msp:
        n += 1
        if e.dxftype() in ("TEXT", "MTEXT"):
            texts.append(e.dxf.text if e.dxftype() == "TEXT" else e.text)
    return {"entities": n, "texts": texts, "layers": [layer.dxf.name for layer in dxf.layers]}
