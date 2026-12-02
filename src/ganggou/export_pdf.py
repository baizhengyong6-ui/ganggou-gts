"""矢量 PDF：施工图与计算书。嵌入可显示简体中文的字体。"""

from __future__ import annotations

from pathlib import Path

from reportlab.lib.pagesizes import A1, A4, landscape
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

from . import __version__
from .drawing import explode_dim, explode_hatch, text_width

_FONT_READY = False
FONT_NAME = "GTSChinese"


def font_path() -> Path:
    here = Path(__file__).resolve().parent / "resources" / "fonts" / "wqy-microhei.ttc"
    if here.is_file():
        return here
    fallback = Path("/usr/share/fonts/truetype/wqy/wqy-microhei.ttc")
    if fallback.is_file():
        return fallback
    raise FileNotFoundError("找不到中文字体文泉驿微米黑")


def ensure_font() -> str:
    global _FONT_READY
    if not _FONT_READY:
        pdfmetrics.registerFont(TTFont(FONT_NAME, str(font_path()), subfontIndex=0))
        _FONT_READY = True
    return FONT_NAME


def _page_pt(doc):
    mm = 72.0 / 25.4
    return doc.page_w * mm, doc.page_h * mm, mm


def _set_color(c, hex_color: str):
    h = hex_color.lstrip("#")
    if len(h) != 6:
        c.setStrokeColorRGB(0.1, 0.1, 0.1)
        c.setFillColorRGB(0.1, 0.1, 0.1)
        return
    r, g, b = int(h[0:2], 16) / 255, int(h[2:4], 16) / 255, int(h[4:6], 16) / 255
    c.setStrokeColorRGB(r, g, b)
    c.setFillColorRGB(r, g, b)


def export_drawing_pdf(documents: list, path: str | Path) -> Path:
    path = Path(path)
    ensure_font()
    if not documents:
        raise ValueError("没有图纸")
    first = documents[0]
    pw, ph, mm = _page_pt(first)
    c = canvas.Canvas(str(path), pagesize=(pw, ph))
    c.setTitle("钢构图算施工图")
    for doc in documents:
        pw, ph, mm = _page_pt(doc)
        c.setPageSize((pw, ph))
        for ent in doc.visible_entities():
            layer = doc.layers.get(ent.layer)
            color = layer.color if layer else "#222222"
            _set_color(c, color)
            lw = max((layer.lineweight if layer else 0.25) * mm * 0.6, 0.3)
            c.setLineWidth(lw)
            g = ent.geom
            if ent.kind == "line":
                _dash(c, g.get("dash"))
                c.line(g["x1"] * mm, g["y1"] * mm, g["x2"] * mm, g["y2"] * mm)
                c.setDash()
            elif ent.kind == "polyline":
                pts = g["points"]
                if len(pts) >= 2:
                    p = c.beginPath()
                    p.moveTo(pts[0][0] * mm, pts[0][1] * mm)
                    for x, y in pts[1:]:
                        p.lineTo(x * mm, y * mm)
                    if g.get("closed"):
                        p.close()
                    c.drawPath(p, stroke=1, fill=0)
            elif ent.kind == "circle":
                c.circle(g["cx"] * mm, g["cy"] * mm, g["r"] * mm, stroke=1, fill=0)
            elif ent.kind == "arc":
                c.arc(
                    (g["cx"] - g["r"]) * mm,
                    (g["cy"] - g["r"]) * mm,
                    (g["cx"] + g["r"]) * mm,
                    (g["cy"] + g["r"]) * mm,
                    g["a0"],
                    g["a1"],
                )
            elif ent.kind == "text":
                _draw_text(c, g["text"], g["x"] * mm, g["y"] * mm, g.get("h", 3.5) * mm, g.get("align", "left"))
            elif ent.kind == "dim":
                c.setLineWidth(0.4)
                for prim in explode_dim(g):
                    if prim["kind"] == "line":
                        c.line(prim["x1"] * mm, prim["y1"] * mm, prim["x2"] * mm, prim["y2"] * mm)
                    else:
                        _draw_text(c, prim["text"], prim["x"] * mm, prim["y"] * mm, prim["h"] * mm, prim.get("align", "middle"))
            elif ent.kind == "hatch":
                c.setLineWidth(0.2)
                for x1, y1, x2, y2 in explode_hatch(g):
                    c.line(x1 * mm, y1 * mm, x2 * mm, y2 * mm)
        c.showPage()
    c.save()
    return path


def _dash(c, kind):
    if kind == "dash":
        c.setDash(6, 3)
    elif kind == "center":
        c.setDash([10, 2, 2, 2])
    else:
        c.setDash()


def _draw_text(c, text, x, y, h, align):
    c.setFont(FONT_NAME, max(h, 2))
    w = text_width(text, h) * 0.95
    if align == "middle":
        x -= w / 2
        y -= h * 0.35
    elif align == "center":
        x -= w / 2
    elif align == "right":
        x -= w
    c.drawString(x, y, text)


def export_report_pdf(lines: list[str], path: str | Path, title: str) -> Path:
    path = Path(path)
    ensure_font()
    c = canvas.Canvas(str(path), pagesize=A4)
    c.setTitle(title)
    width, height = A4
    left, right, top, bottom = 42, 42, 48, 42
    y = height - top
    c.setFont(FONT_NAME, 9)

    def new_page():
        nonlocal y
        c.showPage()
        c.setFont(FONT_NAME, 9)
        y = height - top
        c.setFillColorRGB(0.4, 0.4, 0.4)
        c.drawString(left, 22, f"钢构图算 GTS {__version__}    {title}")
        c.drawRightString(width - right, 22, f"第 {c.getPageNumber()} 页")
        c.setFillColorRGB(0, 0, 0)

    c.setFillColorRGB(0.4, 0.4, 0.4)
    c.drawString(left, 22, f"钢构图算 GTS {__version__}")
    c.setFillColorRGB(0, 0, 0)
    for line in lines:
        size = 9
        if line.startswith("# "):
            size = 14
            text = line[2:]
            y -= 6
        elif line.startswith("## "):
            size = 12
            text = line[3:]
            y -= 4
        else:
            text = line
        if y < bottom + size + 8:
            new_page()
        c.setFont(FONT_NAME, size)
        # 简单折行
        max_w = width - left - right
        buf = ""
        for ch in text:
            trial = buf + ch
            if c.stringWidth(trial, FONT_NAME, size) > max_w and buf:
                c.drawString(left, y, buf)
                y -= size + 3
                if y < bottom + size:
                    new_page()
                    c.setFont(FONT_NAME, size)
                buf = ch
            else:
                buf = trial
        c.drawString(left, y, buf)
        y -= size + 4
    c.save()
    return path
