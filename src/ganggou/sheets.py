"""由计算结果生成成套施工图。"""

from __future__ import annotations

import math

from . import __version__
from .drawing import DrawingDocument, add_title_block


def _nice_scale(raw: float) -> int:
    nice = [10, 15, 20, 25, 30, 40, 50, 60, 80, 100, 120, 150, 200, 250, 300, 400, 500, 600]
    for n in nice:
        if n >= raw:
            return n
    return int(math.ceil(raw / 100.0) * 100)


def _fit(box, real_w, real_h, margin=12):
    x0, y0, x1, y1 = box
    bw = max(x1 - x0 - 2 * margin, 20)
    bh = max(y1 - y0 - 2 * margin, 20)
    raw = max(real_w * 1000.0 / bw, real_h * 1000.0 / bh, 1.0)
    denom = _nice_scale(raw * 1.05)
    ox = x0 + margin + (bw - real_w * 1000.0 / denom) / 2.0
    oy = y0 + margin + (bh - real_h * 1000.0 / denom) / 2.0

    def X(xm):
        return ox + xm * 1000.0 / denom

    def Y(ym):
        return oy + ym * 1000.0 / denom

    return X, Y, denom


def _content_box(doc: DrawingDocument):
    return (32, 64, doc.page_w - 16, doc.page_h - 16)


def _new(name, number, scale):
    return DrawingDocument(name, number, "A1", scale)


def _finish(doc, project, scale_denom):
    add_title_block(doc, project, doc.name, doc.number, f"1:{scale_denom}")
    doc.scale_denom = scale_denom
    return doc


def _axis_bubble(doc, x, y, label, layer="轴号"):
    doc.add_circle(x, y, 4.2, layer)
    doc.add_text(x, y - 1.4, str(label), 3.2, layer, align="middle")


def _dim_chain_x(doc, X, xs, y_paper, scale):
    if len(xs) < 2:
        return
    y = y_paper
    for a, b in zip(xs, xs[1:]):
        doc.add_dim(X(a), y, X(b), y, offset=-7, text=str(int(round((b - a) * 1000))))
    doc.add_dim(X(xs[0]), y - 10, X(xs[-1]), y - 10, offset=-7, text=str(int(round((xs[-1] - xs[0]) * 1000))))


def build_sheets(result: dict) -> list[DrawingDocument]:
    module = result.get("module")
    if module == "workshop":
        return _workshop(result)
    if module == "frame":
        return _frame(result)
    if module == "trestle":
        return _trestle(result)
    return []


def _workshop(result: dict) -> list[DrawingDocument]:
    g = result["geometry"]
    project = result["project_name"]
    length = g["length_m"]
    width = g["width_m"]
    H = g["eave_h_m"]
    spans = g["spans_m"]
    bay_xs = g["bay_xs"]
    col_xs = g["col_xs"]
    slope = g["slope"]
    letters = g["axis_letters"]
    sec = g["sections"]
    sheets = []

    # 1 柱网
    doc = _new("柱网布置图", "结施-01", 100)
    box = _content_box(doc)
    X, Y, denom = _fit(box, length, width)
    for x in bay_xs:
        doc.add_line(X(x), Y(0) - 6, X(x), Y(width) + 6, "轴线", "center")
    for i, y in enumerate(col_xs):
        doc.add_line(X(0) - 6, Y(y), X(length) + 6, Y(y), "轴线", "center")
    cw, cd = 0.45, 0.45
    hw = (X(cw) - X(0)) / 2.0
    hd = (Y(cd) - Y(0)) / 2.0
    for x in bay_xs:
        for y in col_xs:
            doc.add_rect(X(x) - hw, Y(y) - hd, hw * 2, hd * 2, "柱")
    for i, x in enumerate(bay_xs):
        _axis_bubble(doc, X(x), Y(0) - 16, i + 1)
    for i, y in enumerate(col_xs):
        _axis_bubble(doc, X(0) - 16, Y(y), letters[i])
    _dim_chain_x(doc, X, bay_xs, Y(0) - 28, denom)
    # 跨度尺寸画在右侧竖向：用旋转不方便，改画在上方水平标注跨度（把宽度方向的尺寸画成沿纸面 Y 的尺寸）
    acc = 0.0
    for i, sp in enumerate(spans):
        doc.add_dim(X(length) + 12, Y(acc), X(length) + 12, Y(acc + sp), offset=8, text=str(int(round(sp * 1000))))
        acc += sp
    doc.add_text(X(length * 0.3), Y(width) + 8, f"檐口标高 {H:.2f} m    柱脚{'刚接' if g['base']=='fixed' else '铰接'}    钢材 {g['grade']}", 3.5, "文字")
    doc.add_text(40, 78, "说明：未注明尺寸单位为毫米。轴线编号沿厂房长度方向为 1、2、3…，跨度方向为 A、B、C。", 3.0, "文字")
    sheets.append(_finish(doc, project, denom))

    # 2 屋面
    doc = _new("屋面结构布置图", "结施-02", 100)
    X, Y, denom = _fit(_content_box(doc), length, width)
    cos_a = math.cos(math.atan(slope))
    for x in bay_xs:
        doc.add_line(X(x), Y(-0.2), X(x), Y(width + 0.2), "轴线", "center")
        # 刚架斜梁在平面上是横线
        doc.add_line(X(x), Y(0), X(x), Y(width), "梁")
    acc = 0.0
    spacing = g["purlin_spacing_m"]
    for sp in spans:
        slope_len = math.hypot(sp / 2, sp / 2 * slope)
        n = max(1, int(round(slope_len / spacing)))
        for side in (0, 1):
            for k in range(n + 1):
                s = slope_len * k / n
                horiz = s * cos_a
                y = acc + horiz if side == 0 else acc + sp - horiz
                if side == 1 and k == n:
                    continue
                doc.add_line(X(0), Y(y), X(length), Y(y), "檩条")
        # 支撑
        for bi in g["bracing_bays"]:
            if bi >= len(bay_xs) - 1:
                continue
            x1, x2 = bay_xs[bi], bay_xs[bi + 1]
            y_e = acc
            y_r = acc + sp / 2
            doc.add_line(X(x1), Y(y_e), X(x2), Y(y_r), "支撑")
            doc.add_line(X(x2), Y(y_e), X(x1), Y(y_r), "支撑")
            doc.add_line(X(x1), Y(acc + sp), X(x2), Y(y_r), "支撑")
            doc.add_line(X(x2), Y(acc + sp), X(x1), Y(y_r), "支撑")
        acc += sp
    doc.add_text(X(2), Y(width) + 6, f"檩条 {g['purlin_section']}    支撑见开间 {g['bracing_bays']}", 3.2, "文字")
    for i, x in enumerate(bay_xs):
        _axis_bubble(doc, X(x), Y(-0.4) - 10, i + 1)
    sheets.append(_finish(doc, project, denom))

    # 3 纵墙
    doc = _new("纵墙结构布置图", "结施-03", 100)
    X, Y, denom = _fit(_content_box(doc), length, H * 1.15)
    doc.add_line(X(0), Y(0), X(length), Y(0), "轴线")
    doc.add_line(X(0), Y(H), X(length), Y(H), "梁")
    for x in bay_xs:
        doc.add_line(X(x), Y(0), X(x), Y(H), "柱")
        _axis_bubble(doc, X(x), Y(0) - 12, bay_xs.index(x) + 1)
    for z in g["girt_zs"]:
        doc.add_line(X(0), Y(z), X(length), Y(z), "墙梁")
    for bi in g["bracing_bays"]:
        if bi >= len(bay_xs) - 1:
            continue
        x1, x2 = bay_xs[bi], bay_xs[bi + 1]
        doc.add_line(X(x1), Y(0), X(x2), Y(H), "支撑")
        doc.add_line(X(x2), Y(0), X(x1), Y(H), "支撑")
    door = g["door"]
    if bay_xs[1] - bay_xs[0] > door["width_m"] + 0.4:
        x1 = bay_xs[0] + 0.6
        doc.add_rect(X(x1), Y(0), X(door["width_m"]) - X(0), Y(door["height_m"]) - Y(0), "标注")
        doc.add_text(X(x1), Y(door["height_m"]) + 2, f"门 {int(door['width_m']*1000)}×{int(door['height_m']*1000)}", 3, "文字")
    doc.add_text(X(1), Y(H) + 4, f"墙梁 {g['girt_section']}    檐口 {H:.2f} m", 3.2, "文字")
    _dim_chain_x(doc, X, bay_xs, Y(0) - 24, denom)
    doc.add_dim(X(0) - 10, Y(0), X(0) - 10, Y(H), offset=-8, text=str(int(round(H * 1000))))
    sheets.append(_finish(doc, project, denom))

    # 4 山墙
    doc = _new("山墙结构布置图", "结施-04", 100)
    ridge = g["ridge_h_m"]
    X, Y, denom = _fit(_content_box(doc), width, ridge * 1.15)
    # 屋面折线
    acc = 0.0
    roof = [(0.0, H)]
    for sp in spans:
        roof.append((acc + sp / 2, H + sp / 2 * slope))
        roof.append((acc + sp, H))
        acc += sp
    doc.add_polyline([(X(x), Y(y)) for x, y in roof], "梁")
    doc.add_line(X(0), Y(0), X(width), Y(0), "轴线")
    for i, x in enumerate(col_xs):
        yh = _roof_at(spans, H, slope, x)
        doc.add_line(X(x), Y(0), X(x), Y(yh), "柱")
        _axis_bubble(doc, X(x), Y(0) - 12, letters[i])
    for x in g["wind_col_xs"]:
        yh = _roof_at(spans, H, slope, x)
        doc.add_line(X(x), Y(0), X(x), Y(yh), "柱", "dash")
        doc.add_text(X(x) + 1, Y(yh * 0.5), "抗风柱", 2.6, "文字", angle=90)
    for z in g["girt_zs"]:
        # 墙梁只画到该高度处的屋面宽度内
        doc.add_line(X(0), Y(z), X(width), Y(z), "墙梁")
    doc.add_text(X(0.2), Y(ridge) + 3, f"抗风柱 {g['wind_col_section']}", 3.2, "文字")
    sheets.append(_finish(doc, project, denom))

    # 5 刚架
    doc = _new("刚架立面图", "结施-05", 100)
    X, Y, denom = _fit(_content_box(doc), width * 1.05, ridge * 1.2)
    _draw_portal(doc, X, Y, spans, H, slope, sec, g["tapered"])
    acc = 0.0
    for i, sp in enumerate(spans):
        doc.add_dim(X(acc), Y(-0.4), X(acc + sp), Y(-0.4), offset=-8, text=str(int(sp * 1000)))
        acc += sp
    doc.add_dim(X(-0.5), Y(0), X(-0.5), Y(H), offset=-8, text=str(int(H * 1000)))
    if g.get("crane"):
        rh = g["crane"]["rail_h_m"]
        doc.add_line(X(0.4), Y(rh), X(width - 0.4), Y(rh), "吊车梁")
        doc.add_text(X(width * 0.3), Y(rh) + 2, f"吊车梁 {g['crane']['section']}  轨顶 {rh:.2f} m  {g['crane']['tonnage']:.0f} t", 3, "文字")
    ce, ci, rf = sec["col_ext"], sec["col_int"], sec["raf"]
    doc.add_text(X(0.2), Y(ridge) + 4, f"边柱 {ce['name']}   中柱 {ci['name']}   斜梁 {rf['name']}", 3.2, "文字")
    doc.add_text(X(0.2), Y(-1.3), f"柱脚{'刚接' if g['base']=='fixed' else '铰接'}    本图尺寸除标高为米外均为毫米", 3, "文字")
    sheets.append(_finish(doc, project, denom))

    # 6 剖面
    doc = _new("横剖面图", "结施-06", 50)
    X, Y, denom = _fit(_content_box(doc), width, ridge * 1.15)
    _draw_portal(doc, X, Y, spans, H, slope, sec, g["tapered"])
    # 檩条短线
    acc = 0.0
    for sp in spans:
        slope_len = math.hypot(sp / 2, sp / 2 * slope)
        n = max(1, int(round(slope_len / g["purlin_spacing_m"])))
        for side, x0, y0, x1, y1 in (
            (1, acc, H, acc + sp / 2, H + sp / 2 * slope),
            (1, acc + sp / 2, H + sp / 2 * slope, acc + sp, H),
        ):
            for k in range(n + 1):
                t = k / n
                x = x0 + (x1 - x0) * t
                y = y0 + (y1 - y0) * t
                doc.add_line(X(x) - 2, Y(y), X(x) + 2, Y(y) + 3, "檩条")
        acc += sp
    doc.add_hatch([(X(-0.6), Y(-0.4)), (X(width + 0.6), Y(-0.4)), (X(width + 0.6), Y(0)), (X(-0.6), Y(0))], 1.5, 45, "填充")
    doc.add_text(X(0), Y(-0.9), "1-1 剖面（示意）  室内地面", 3.2, "文字")
    sheets.append(_finish(doc, project, denom))

    # 7 节点
    sheets.append(_nodes_sheet(project, g, result))

    # 8 材料表
    sheets.append(_schedule_sheet(project, "结施-08", result, _workshop_notes(result)))
    return sheets


def _roof_at(spans, H, slope, x):
    acc = 0.0
    for sp in spans:
        if x <= acc + sp + 1e-6:
            local = min(max(x - acc, 0.0), sp)
            if local <= sp / 2:
                return H + local * slope
            return H + (sp - local) * slope
        acc += sp
    return H


def _draw_portal(doc, X, Y, spans, H, slope, sec, tapered):
    col = sec["col_ext"]
    col_i = sec["col_int"]
    raf = sec["raf"]
    acc = 0.0
    xs = [0.0]
    for sp in spans:
        xs.append(acc + sp)
        acc += sp
    for i, x in enumerate(xs):
        sc = col if i in (0, len(xs) - 1) else col_i
        h0 = sc["h"] / 1000.0
        h1 = (sc["h2"] if tapered else sc["h"]) / 1000.0
        y_top = H
        # 柱外形
        doc.add_line(X(x - h0 / 2), Y(0), X(x - h1 / 2), Y(y_top), "柱")
        doc.add_line(X(x + h0 / 2), Y(0), X(x + h1 / 2), Y(y_top), "柱")
        doc.add_line(X(x - h0 / 2), Y(0), X(x + h0 / 2), Y(0), "柱")
    acc = 0.0
    for sp in spans:
        for x0, y0, x1, y1, h_a, h_b in (
            (acc, H, acc + sp / 2, H + sp / 2 * slope, raf["h"], raf["h2"] if tapered else raf["h"]),
            (acc + sp / 2, H + sp / 2 * slope, acc + sp, H, raf["h2"] if tapered else raf["h"], raf["h"]),
        ):
            _offset_member(doc, X, Y, x0, y0, x1, y1, h_a / 1000.0, h_b / 1000.0, "梁")
        acc += sp
    doc.add_line(X(-0.3), Y(0), X(xs[-1] + 0.3), Y(0), "轴线")


def _offset_member(doc, X, Y, x0, y0, x1, y1, d0, d1, layer):
    dx, dy = x1 - x0, y1 - y0
    L = math.hypot(dx, dy) or 1.0
    nx, ny = -dy / L, dx / L
    p1 = (x0 + nx * d0 / 2, y0 + ny * d0 / 2)
    p2 = (x1 + nx * d1 / 2, y1 + ny * d1 / 2)
    p3 = (x1 - nx * d1 / 2, y1 - ny * d1 / 2)
    p4 = (x0 - nx * d0 / 2, y0 - ny * d0 / 2)
    doc.add_polyline([(X(p[0]), Y(p[1])) for p in (p1, p2, p3, p4)], layer, closed=True)


def _nodes_sheet(project, g, result):
    doc = _new("节点详图", "结施-07", 10)
    j = g["joints"]
    w, h = doc.page_w, doc.page_h
    boxes = [
        (40, 330, 400, 560, "檐口节点"),
        (430, 330, 800, 560, "屋脊节点"),
        (40, 80, 400, 310, "柱脚节点"),
        (430, 80, 800, 310, "支撑节点"),
    ]
    for x0, y0, x1, y1, title in boxes:
        doc.add_rect(x0, y0, x1 - x0, y1 - y0, "标注")
        doc.add_text(x0 + 6, y1 - 12, title, 4, "文字")
    # 檐口：柱头 + 斜梁 + 端板 + 螺栓
    _eave_detail(doc, 70, 360, j, g)
    _ridge_detail(doc, 470, 380, j)
    _base_detail(doc, 70, 110, j, g)
    _brace_detail(doc, 480, 120, g)
    doc.add_text(40, 70, j["note"], 2.8, "文字")
    return _finish(doc, project, 10)


def _eave_detail(doc, x, y, j, g):
    doc.add_rect(x, y, 18, 140, "柱")
    doc.add_line(x + 18, y + 140, x + 180, y + 180, "梁")
    doc.add_line(x + 36, y + 150, x + 190, y + 192, "梁")
    doc.add_rect(x + 14, y + 120, 8, 40, "节点")
    for i in range(j["n_per_side"]):
        doc.add_circle(x + 18, y + 128 + i * 8, 1.6, "节点")
    doc.add_text(x + 50, y + 20, f"端板 t={j['plate_t']}  螺栓 {j['bolt_grade']}级 {j['bolt']}  每侧{j['n_per_side']}排", 3, "文字")
    doc.add_text(x + 50, y + 8, f"角焊缝 hf={j['hf']}", 3, "文字")
    doc.add_dim(x, y, x, y + 140, offset=-8, text="柱高见立面")


def _ridge_detail(doc, x, y, j):
    doc.add_line(x, y + 40, x + 90, y + 70, "梁")
    doc.add_line(x, y + 55, x + 90, y + 85, "梁")
    doc.add_line(x + 180, y + 40, x + 90, y + 70, "梁")
    doc.add_line(x + 180, y + 55, x + 90, y + 85, "梁")
    doc.add_rect(x + 84, y + 60, 12, 30, "节点")
    for i in range(min(4, j["n_per_side"] + 1)):
        doc.add_circle(x + 90, y + 66 + i * 6, 1.5, "节点")
    doc.add_text(x + 10, y, f"屋脊端板连接，螺栓 {j['bolt']}，hf={j['hf']}", 3, "文字")


def _base_detail(doc, x, y, j, g):
    doc.add_rect(x + 40, y + 30, 16, 90, "柱")
    doc.add_rect(x + 10, y + 18, 80, 12, "节点")
    doc.add_hatch([(x, y), (x + 100, y), (x + 100, y + 18), (x, y + 18)], 2, 45, "填充")
    n = 2 if "2M" in j["anchor"] else 4
    for i in range(n):
        doc.add_circle(x + 22 + (i % 2) * 56, y + 24 + (i // 2) * 0, 2.2, "节点")
    doc.add_text(x, y + 130, f"底板 {j['base_plate']}    锚栓 {j['anchor']}", 3, "文字")
    doc.add_text(x, y + 118, "二次浇灌层 50 mm（构造）", 3, "文字")
    doc.add_dim(x + 10, y + 18, x + 90, y + 18, offset=-8, text=j["base_plate"].split("×")[0])


def _brace_detail(doc, x, y, g):
    doc.add_line(x + 20, y + 20, x + 20, y + 130, "柱")
    doc.add_line(x + 20, y + 20, x + 140, y + 120, "支撑")
    doc.add_rect(x + 8, y + 110, 28, 28, "节点")
    doc.add_circle(x + 22, y + 124, 2, "节点")
    doc.add_text(x + 40, y + 10, "柱间支撑节点（示意图）", 3, "文字")
    doc.add_text(x + 40, y, "连接板 t=10，安装螺栓 M20，现场焊缝 hf=6", 3, "文字")


def _schedule_sheet(project, number, result, notes):
    doc = _new("材料表及设计说明", number, 1)
    doc.add_text(40, doc.page_h - 28, "材料表", 6, "文字")
    headers = ["编号", "名称", "截面", "材质", "长度m", "数量", "单重kg", "总重kg", "应力比"]
    xs = [40, 80, 150, 330, 390, 450, 500, 560, 630]
    y = doc.page_h - 42
    for x, h in zip(xs, headers):
        doc.add_text(x, y, h, 3, "表格")
    doc.add_line(36, y - 2, 720, y - 2, "表格")
    y -= 8
    for m in result["members"]:
        if y < 200:
            doc.add_text(40, y, "（其余构件见计算书）", 3, "文字")
            break
        vals = [
            m["id"],
            m["name"],
            m["section"][:22],
            m["steel"],
            f"{m['length_m']:.2f}",
            str(m["count"]),
            f"{m['weight_kg']/max(m['count'],1):.1f}",
            f"{m['weight_kg']:.0f}",
            f"{m['util']:.2f}",
        ]
        for x, v in zip(xs, vals):
            doc.add_text(x, y, v, 2.7, "文字")
        y -= 6.2
    y -= 6
    doc.add_text(40, y, f"合计约 {result['totals']['steel_kg']/1000:.2f} t", 3.5, "文字")
    y -= 12
    doc.add_text(40, y, "设计说明", 5, "文字")
    y -= 8
    for line in notes:
        if y < 70:
            break
        doc.add_text(40, y, line, 2.8, "文字")
        y -= 5.5
    return _finish(doc, project, 1)


def _workshop_notes(result):
    g = result["geometry"]
    ld = result["loads"]
    p = result["params"]
    return [
        "1. 本图尺寸以毫米计，标高以米计。",
        f"2. 钢材 {g['grade']}。未注明角焊缝 hf=6。高强度螺栓 10.9 级摩擦型，抗滑移系数 0.45（喷砂）。",
        f"3. 抗震 {p['intensity']} 度 {p['acc_g']:.2f}g，场地 {p['site']}，设计分组第 {p['seismic_group']} 组。风压 {p['w0']} kN/m²（{p['terrain']} 类），雪压 {p['s0']} kN/m²。",
        f"4. 横向周期约 {ld['T']:.2f} s，地震影响系数 {ld['alpha']:.3f}。柱顶位移限值见计算书。",
        "5. 除锈 Sa2.5，底漆、中间漆、面漆配套，干膜总厚度不小于 125 μm。现场焊缝补涂。",
        "6. 施工及验收执行 GB 50205-2020。安装时支撑应随刚架及时形成稳定单元。",
        "7. 本图由钢构图算 GTS " + __version__ + " 生成。变截面按分段等截面简化，节点按构造示意图绘制，",
        "   正式施工前应由注册结构工程师核对计算书、节点与基础反力。",
    ]


def _frame(result: dict) -> list[DrawingDocument]:
    g = result["geometry"]
    project = result["project_name"]
    xs, ys, hs = g["x_spans"], g["y_spans"], g["heights"]
    Wx, Wy, Ht = g["width_x"], g["width_y"], g["total_h"]
    xgrid = _cumsum(xs)
    ygrid = _cumsum(ys)
    zgrid = _cumsum(hs)
    sheets = []

    doc = _new("基础柱网平面", "结施-01", 100)
    X, Y, denom = _fit(_content_box(doc), Wx, Wy)
    for x in xgrid:
        doc.add_line(X(x), Y(-0.4), X(x), Y(Wy + 0.4), "轴线", "center")
    for y in ygrid:
        doc.add_line(X(-0.4), Y(y), X(Wx + 0.4), Y(y), "轴线", "center")
    for x in xgrid:
        for y in ygrid:
            doc.add_rect(X(x) - 3, Y(y) - 3, 6, 6, "柱")
    for i, x in enumerate(xgrid):
        _axis_bubble(doc, X(x), Y(-1.0), i + 1)
    for i, y in enumerate(ygrid):
        _axis_bubble(doc, X(-1.0), Y(y), chr(ord("A") + i))
    _dim_chain_x(doc, X, xgrid, Y(-1.6), denom)
    doc.add_text(X(0.2), Y(Wy) + 6, "柱截面自下而上：" + "，".join(g["columns"][str(i)]["name"] for i in range(len(hs))), 3, "文字")
    sheets.append(_finish(doc, project, denom))

    doc = _new("标准层结构平面", "结施-02", 100)
    X, Y, denom = _fit(_content_box(doc), Wx, Wy)
    for x in xgrid:
        doc.add_line(X(x), Y(0), X(x), Y(Wy), "梁")
    for y in ygrid:
        doc.add_line(X(0), Y(y), X(Wx), Y(y), "梁")
    for x in xgrid:
        for y in ygrid:
            doc.add_rect(X(x) - 2.5, Y(y) - 2.5, 5, 5, "柱")
    if g["brace"]:
        doc.add_line(X(xgrid[0]), Y(ygrid[0]), X(xgrid[1]), Y(ygrid[1]), "支撑")
        doc.add_line(X(xgrid[1]), Y(ygrid[0]), X(xgrid[0]), Y(ygrid[1]), "支撑")
    b1 = g["beams_x"].get("1") or next(iter(g["beams_x"].values()))
    b2 = g["beams_y"].get("1") or next(iter(g["beams_y"].values()))
    doc.add_text(X(0.2), Y(Wy) + 5, f"X向梁 {b1['name']}    Y向梁 {b2['name']}", 3.2, "文字")
    sheets.append(_finish(doc, project, denom))

    doc = _new("横向框架立面", "结施-03", 100)
    X, Y, denom = _fit(_content_box(doc), Wx, Ht * 1.15)
    _frame_elev(doc, X, Y, xgrid, zgrid, g["columns"], g["beams_x"], g["brace"], g.get("brace_x"))
    for i, x in enumerate(xgrid):
        _axis_bubble(doc, X(x), Y(-0.5), i + 1)
    doc.add_dim(X(0) - 8, Y(0), X(0) - 8, Y(Ht), offset=-8, text=str(int(Ht * 1000)))
    sheets.append(_finish(doc, project, denom))

    doc = _new("纵向框架立面", "结施-04", 100)
    X, Y, denom = _fit(_content_box(doc), Wy, Ht * 1.15)
    _frame_elev(doc, X, Y, ygrid, zgrid, g["columns"], g["beams_y"], g["brace"], g.get("brace_y"))
    for i, y in enumerate(ygrid):
        _axis_bubble(doc, X(y), Y(-0.5), chr(ord("A") + i))
    sheets.append(_finish(doc, project, denom))

    doc = _new("梁柱节点详图", "结施-05", 10)
    doc.add_rect(80, 220, 20, 160, "柱")
    doc.add_rect(40, 300, 220, 16, "梁")
    for i, px in enumerate((70, 90, 110)):
        doc.add_circle(px, 308, 2.2, "节点")
    doc.add_text(80, 180, "梁柱刚接节点（示意）：柱贯通，梁翼缘熔透焊，腹板高强度螺栓。", 3.5, "文字")
    doc.add_text(80, 168, "未注明加劲肋厚度同梁翼缘。施工焊缝质量等级二级。", 3.2, "文字")
    if g["brace"]:
        doc.add_line(400, 240, 560, 400, "支撑")
        doc.add_rect(384, 224, 32, 32, "节点")
        doc.add_text(400, 180, "支撑节点：节点板与柱翼缘焊接，支撑端部螺栓连接。", 3.2, "文字")
    sheets.append(_finish(doc, project, 10))
    sheets.append(_schedule_sheet(project, "结施-06", result, _frame_notes(result)))
    return sheets


def _cumsum(spans):
    xs = [0.0]
    for s in spans:
        xs.append(xs[-1] + s)
    return xs


def _frame_elev(doc, X, Y, grid, zgrid, columns, beams, brace, brace_secs):
    for x in grid:
        for s in range(len(zgrid) - 1):
            doc.add_line(X(x), Y(zgrid[s]), X(x), Y(zgrid[s + 1]), "柱")
    for z in zgrid[1:]:
        doc.add_line(X(grid[0]), Y(z), X(grid[-1]), Y(z), "梁")
    if brace and len(grid) > 1:
        for s in range(len(zgrid) - 1):
            doc.add_line(X(grid[0]), Y(zgrid[s]), X(grid[1]), Y(zgrid[s + 1]), "支撑")
            doc.add_line(X(grid[1]), Y(zgrid[s]), X(grid[0]), Y(zgrid[s + 1]), "支撑")
    doc.add_line(X(grid[0] - 0.4), Y(0), X(grid[-1] + 0.4), Y(0), "轴线")
    # 截面文字
    for s, z0 in enumerate(zgrid[:-1]):
        name = columns[str(s)]["name"]
        doc.add_text(X(grid[0]) + 2, Y((z0 + zgrid[s + 1]) / 2), name, 2.6, "文字")


def _frame_notes(result):
    p = result["params"]
    ld = result["loads"]
    return [
        "1. 尺寸以毫米计，标高以米计。",
        f"2. 钢材 {p['grade']}。柱脚刚接。未注明焊缝 hf=6，翼缘对接焊缝质量等级二级。",
        f"3. 抗震 {p['intensity']} 度 {p['acc_g']:.2f}g，场地 {p['site']}，设计分组第 {p['seismic_group']} 组。",
        f"4. X 向周期 {ld['T_x']:.2f} s，Y 向 {ld['T_y']:.2f} s。层间位移见计算书。",
        "5. 楼板钢筋桁架或现浇板与钢梁按设计连接，施工阶段应设置临时支撑。",
        "6. 本图由钢构图算 GTS 生成，正式施工前应由注册结构工程师审核。",
    ]


def _trestle(result: dict) -> list[DrawingDocument]:
    g = result["geometry"]
    project = result["project_name"]
    spans = g["spans_m"]
    xs = g["xs"]
    length = g["length_m"]
    width = g["width_m"]
    H = g["pier_h_m"]
    walk = g["walkway_m"] if g["walkway"] else 0.0
    total_w = width + 2 * walk
    sheets = []

    doc = _new("栈桥平面布置图", "结施-01", 100)
    X, Y, denom = _fit(_content_box(doc), length, total_w * 1.4)
    y0 = 0.2
    doc.add_rect(X(0), Y(y0), X(length) - X(0), Y(total_w) - Y(0), "梁")
    # 两根纵梁
    yg1 = y0 + walk + 0.15
    yg2 = y0 + walk + width - 0.15
    doc.add_line(X(0), Y(yg1), X(length), Y(yg1), "梁")
    doc.add_line(X(0), Y(yg2), X(length), Y(yg2), "梁")
    for x in xs:
        doc.add_line(X(x), Y(y0), X(x), Y(y0 + total_w), "柱")
    for i, x in enumerate(xs):
        _axis_bubble(doc, X(x), Y(y0) - 12, i + 1)
    _dim_chain_x(doc, X, xs, Y(y0) - 24, denom)
    doc.add_text(X(1), Y(y0 + total_w) + 6, f"纵梁 {g['girder']['name']}    桥面宽 {width:.2f} m", 3.2, "文字")
    if g["walkway"]:
        doc.add_text(X(1), Y(y0 + total_w) + 12, f"两侧走道各 {g['walkway_m']:.2f} m", 3, "文字")
    sheets.append(_finish(doc, project, denom))

    doc = _new("栈桥纵立面图", "结施-02", 100)
    girder_h = g["girder"]["h"] / 1000.0
    X, Y, denom = _fit(_content_box(doc), length, H + girder_h + 1.5)
    for i in range(len(xs)):
        doc.add_line(X(xs[i]), Y(0), X(xs[i]), Y(H), "柱")
        _axis_bubble(doc, X(xs[i]), Y(-0.5), i + 1)
    doc.add_line(X(0), Y(H), X(length), Y(H), "梁")
    doc.add_line(X(0), Y(H + girder_h), X(length), Y(H + girder_h), "梁")
    for bi in g["brace_bays"]:
        if bi >= len(xs) - 1:
            continue
        doc.add_line(X(xs[bi]), Y(0), X(xs[bi + 1]), Y(H), "支撑")
        doc.add_line(X(xs[bi + 1]), Y(0), X(xs[bi]), Y(H), "支撑")
    doc.add_line(X(-0.4), Y(0), X(length + 0.4), Y(0), "轴线")
    doc.add_dim(X(0) - 8, Y(0), X(0) - 8, Y(H), offset=-8, text=str(int(H * 1000)))
    doc.add_text(X(1), Y(H + girder_h) + 3, f"支架柱 {g['column']['name']}    支撑 {g['brace']}", 3.2, "文字")
    sheets.append(_finish(doc, project, denom))

    doc = _new("支架横剖面", "结施-03", 50)
    X, Y, denom = _fit(_content_box(doc), total_w * 1.4, H + 2)
    xL, xR = 0.3, 0.3 + width
    doc.add_line(X(xL), Y(0), X(xL), Y(H), "柱")
    doc.add_line(X(xR), Y(0), X(xR), Y(H), "柱")
    doc.add_line(X(xL), Y(H), X(xR), Y(H), "梁")
    doc.add_line(X(xL - 0.15), Y(H + girder_h), X(xR + 0.15), Y(H + girder_h), "梁")
    doc.add_line(X(xL), Y(0), X(xR), Y(H * 0.7), "支撑")
    doc.add_line(X(xR), Y(0), X(xL), Y(H * 0.7), "支撑")
    if walk:
        doc.add_line(X(xL - walk), Y(H + girder_h), X(xL), Y(H + girder_h), "梁")
        doc.add_line(X(xR), Y(H + girder_h), X(xR + walk), Y(H + girder_h), "梁")
    doc.add_text(X(0), Y(H + girder_h) + 0.4, f"横梁 {g['cap']['name']}", 3, "文字")
    doc.add_dim(X(xL), Y(-0.4), X(xR), Y(-0.4), offset=-8, text=str(int(width * 1000)))
    sheets.append(_finish(doc, project, denom))

    doc = _new("支座节点图", "结施-04", 10)
    doc.add_rect(120, 160, 24, 180, "柱")
    doc.add_rect(70, 150, 140, 16, "节点")
    doc.add_hatch([(60, 120), (220, 120), (220, 150), (60, 150)], 2, 45, "填充")
    doc.add_circle(90, 158, 2.5, "节点")
    doc.add_circle(190, 158, 2.5, "节点")
    doc.add_text(80, 110, "支架柱脚：刚接，底板与锚栓按计算书反力由基础设计配合。", 3.2, "文字")
    doc.add_text(80, 98, f"柱 {g['column']['name']}    纵梁 {g['girder']['name']}", 3.2, "文字")
    doc.add_line(360, 180, 560, 180, "梁")
    doc.add_line(360, 200, 560, 200, "梁")
    doc.add_rect(400, 168, 40, 44, "节点")
    doc.add_text(360, 150, "纵梁与横梁叠接，连接板螺栓连接（示意）。", 3.2, "文字")
    sheets.append(_finish(doc, project, 10))
    notes = [
        "1. 尺寸以毫米计，标高以米计。",
        f"2. 钢材 {g['grade']}。设备荷载、桥面荷载以计算书输入为准。",
        "3. 纵梁按连续梁设计，支座按最大反力控制。",
        "4. 高空安装应先形成稳定的支架与支撑单元，再吊装纵梁。",
        "5. 本图由钢构图算 GTS 生成，正式施工前应由注册结构工程师审核。",
    ]
    sheets.append(_schedule_sheet(project, "结施-05", result, notes))
    return sheets
