"""多层钢框架。两个主轴方向分别按平面刚架做一阶弹性分析。"""

from __future__ import annotations

import math

from . import __version__, loads
from .checks import member_check
from .fem import Member, Model, Node, sample_forces, solve, superpose
from .materials import E_MPA, design_strength, fy_nominal, grade_note, shear_strength
from .sections import Section, chs_library, frame_beam_candidates, frame_column_candidates
from .validate import InputError, frame_defaults, gamma0_of, merge_defaults, parse_series, validate_frame

E_KN = E_MPA * 1000.0
RHO_G = 7850.0 * 9.81 / 1000.0


def design_frame(params: dict | None = None) -> dict:
    p = merge_defaults(frame_defaults(), params)
    errors = validate_frame(p)
    if errors:
        raise InputError(errors)
    x_spans = parse_series(p["x_spans"])
    y_spans = parse_series(p["y_spans"])
    heights = parse_series(p["story_heights"])
    grade = p["grade"]
    g0 = gamma0_of(p["safety"])
    gq_floor = 1.4 if float(p["floor_live"]) > 4.0 else 1.5
    brace = bool(p.get("brace"))
    assumptions = [
        "两个主轴方向分别取一榀平面框架做一阶弹性分析（GB 50017-2017 第 5.3 节），楼板按刚性隔板把层剪力分到各柱。",
        "柱截面两个方向共用，按两个方向应力比的较大值选用；梁按各自方向、各自楼层分别选用。",
        "边柱、角柱按中柱截面采用，偏安全。",
        f"柱计算长度系数：{'有支撑时按无侧移取 1.0' if brace else '无支撑时底层 1.5、其余层 1.25'}，未按附录 E 图表查取（简化）。",
        "梁平面外计算长度取 3 m，假定楼板或檩条能约束受压翼缘。",
        "楼面活荷载大于 4 kN/m² 时，分项系数按 GB 55001-2021 第 3.1.13 条第 3 款取 1.4，否则取 1.5。",
        grade_note(grade),
    ]
    if brace:
        assumptions.append("支撑布置在每层端跨，按交叉杆件进入整体刚度，能受压。")

    col_cat = frame_column_candidates()
    beam_cat = frame_beam_candidates()
    pipes = chs_library()
    n_story = len(heights)
    cols = {i: col_cat[min(8, len(col_cat) - 1)] for i in range(n_story)}
    beams_x = {i: beam_cat[min(6, len(beam_cat) - 1)] for i in range(1, n_story + 1)}
    beams_y = {i: beam_cat[min(6, len(beam_cat) - 1)] for i in range(1, n_story + 1)}
    br_x = {i: pipes[4] for i in range(n_story)}
    br_y = {i: pipes[4] for i in range(n_story)}
    min_Ix = {i: 0.0 for i in range(n_story)}

    # 中榀负荷宽度
    def trib_of(spans):
        """一榀框架的负荷宽度。只有一跨时两榀各承担一半，多跨时取中榀。"""
        if len(spans) == 1:
            return spans[0] / 2.0
        mids = [0.5 * (spans[i] + spans[i + 1]) for i in range(len(spans) - 1)]
        return max([spans[0] / 2.0, spans[-1] / 2.0, *mids])

    trib_x = trib_of(y_spans)  # X 向框架的负荷宽度是 Y 向柱距
    trib_y = trib_of(x_spans)
    warnings: list[str] = []
    pack_x = pack_y = None
    for _it in range(5):
        pack_x = _analyze_line("X", x_spans, heights, trib_x, p, cols, beams_x, br_x, brace, g0, gq_floor)
        pack_y = _analyze_line("Y", y_spans, heights, trib_y, p, cols, beams_y, br_y, brace, g0, gq_floor)
        changed = False
        for s in range(n_story):
            samples = pack_x["col_samples"][s] + pack_y["col_samples"][s]
            drift_r = max(pack_x["drift_ratio"][s], pack_y["drift_ratio"][s])
            if drift_r > 1.0:
                min_Ix[s] = max(min_Ix[s], cols[s].Ix * min(drift_r, 2.5))
            pick, ok = _pick(col_cat, samples, grade, min_Ix[s], 150.0, _col_lengths(heights[s], brace, s == 0))
            if pick.name != cols[s].name:
                changed = True
            cols[s] = pick
            if not ok:
                warnings.append(f"第 {s+1} 层柱应力比大于 1。")
        for direction, beams, pack, dspans, dtrib in (
            ("X", beams_x, pack_x, x_spans, trib_x),
            ("Y", beams_y, pack_y, y_spans, trib_y),
        ):
            for lv, samples in pack["beam_samples"].items():
                span = max(dspans)
                pick, ok = _pick(beam_cat, samples, grade, _beam_min_ix(lv, n_story, span, dtrib, p), 200.0, (span * 1000, 3000, 3000))
                if pick.name != beams[lv].name:
                    changed = True
                beams[lv] = pick
                if not ok:
                    warnings.append(f"{direction} 向第 {lv} 层梁应力比大于 1。")
        if brace:
            for s in range(n_story):
                for store, br in ((pack_x, br_x), (pack_y, br_y)):
                    samples = store["brace_samples"].get(s, [])
                    if not samples:
                        continue
                    L = samples[0]["Lx"]
                    pick, ok = _pick(pipes, samples, grade, 0.0, 200.0, (L, L, L))
                    if pick.name != br[s].name:
                        changed = True
                    br[s] = pick
        if not changed:
            break
        warnings.clear()

    assert pack_x and pack_y
    # 最终再算一次，警告只保留最终
    warnings.clear()
    pack_x = _analyze_line("X", x_spans, heights, trib_x, p, cols, beams_x, br_x, brace, g0, gq_floor)
    pack_y = _analyze_line("Y", y_spans, heights, trib_y, p, cols, beams_y, br_y, brace, g0, gq_floor)
    members = []
    ok_all = True
    for s in range(n_story):
        samples = pack_x["col_samples"][s] + pack_y["col_samples"][s]
        _sec, u, detail, ok = _evaluate(cols[s], samples, grade, 150.0, _col_lengths(heights[s], brace, s == 0))
        ok_all = ok_all and ok
        if not ok:
            warnings.append(f"第 {s+1} 层柱应力比 {u.max_util:.2f} 大于 1。")
        n_x = len(x_spans) + 1
        n_y = len(y_spans) + 1
        count = n_x * n_y
        members.append(_row(f"Z{s+1}", f"第{s+1}层柱", "column", cols[s], count, heights[s], u, detail, grade))
    for direction, beams, pack, spans in (
        ("X", beams_x, pack_x, x_spans),
        ("Y", beams_y, pack_y, y_spans),
    ):
        for lv, sec in beams.items():
            samples = pack["beam_samples"][lv]
            span = max(spans)
            _s, u, detail, ok = _evaluate(sec, samples, grade, 200.0, (span * 1000, 3000, 3000))
            ok_all = ok_all and ok
            if not ok:
                warnings.append(f"{direction} 向 {lv} 层梁应力比 {u.max_util:.2f} 大于 1。")
            n_bays = len(spans)
            n_frames = (len(y_spans) + 1) if direction == "X" else (len(x_spans) + 1)
            # 每根梁长取该方向各跨的实际长度之和的平均：按跨分别计数
            total_len = sum(spans) * n_frames
            count = n_bays * n_frames
            avg_len = total_len / count
            # 重量按各跨真实长度
            weight = sec.weight * total_len
            row = _row(f"L{direction}{lv}", f"{direction}向{lv}层梁", "beam", sec, count, avg_len, u, detail, grade)
            row["weight_kg"] = weight
            members.append(row)
    if brace:
        for s in range(n_story):
            for tag, br, pack, spans, other in (
                ("X", br_x, pack_x, x_spans, y_spans),
                ("Y", br_y, pack_y, y_spans, x_spans),
            ):
                samples = pack["brace_samples"].get(s, [])
                if not samples:
                    continue
                Lmm = samples[0]["Lx"]
                _s, u, detail, ok = _evaluate(br[s], samples, grade, 200.0, (Lmm, Lmm, Lmm))
                ok_all = ok_all and ok
                bay = spans[0]
                L = math.hypot(bay, heights[s])
                n_lines = len(other) + 1
                row = _row(f"ZC{tag}{s+1}", f"{tag}向第{s+1}层支撑", "brace", br[s], n_lines * 2, L, u, detail, grade)
                members.append(row)

    drift = {
        "x": pack_x["drift"],
        "y": pack_y["drift"],
        "ok": pack_x["drift_ok"] and pack_y["drift_ok"],
    }
    if not drift["ok"]:
        ok_all = False
        warnings.append("层间位移超过限值，见计算书。")
    beam_def_ok = pack_x["beam_defl_ok"] and pack_y["beam_defl_ok"]
    if not beam_def_ok:
        ok_all = False
        warnings.append("有框架梁挠度超过 L/400。")

    reactions = pack_x["reactions"] + pack_y["reactions"]
    total_kg = sum(m["weight_kg"] for m in members)
    area = sum(x_spans) * sum(y_spans)
    report = _report(p, x_spans, y_spans, heights, assumptions, members, pack_x, pack_y, g0, gq_floor, total_kg, area, warnings, brace)
    geometry = {
        "x_spans": x_spans,
        "y_spans": y_spans,
        "heights": heights,
        "grade": grade,
        "brace": brace,
        "columns": {str(i): {"name": cols[i].name, "h": cols[i].h, "b": cols[i].b, "tw": cols[i].tw, "tf": cols[i].tf} for i in cols},
        "beams_x": {str(i): {"name": beams_x[i].name, "h": beams_x[i].h, "b": beams_x[i].b, "tw": beams_x[i].tw, "tf": beams_x[i].tf} for i in beams_x},
        "beams_y": {str(i): {"name": beams_y[i].name, "h": beams_y[i].h, "b": beams_y[i].b, "tw": beams_y[i].tw, "tf": beams_y[i].tf} for i in beams_y},
        "brace_x": {str(i): br_x[i].name for i in br_x} if brace else {},
        "brace_y": {str(i): br_y[i].name for i in br_y} if brace else {},
        "width_x": sum(x_spans),
        "width_y": sum(y_spans),
        "total_h": sum(heights),
    }
    return {
        "module": "frame",
        "project_name": p["name"],
        "ok": ok_all and drift["ok"] and beam_def_ok,
        "warnings": warnings,
        "assumptions": assumptions,
        "report": report,
        "members": members,
        "reactions": reactions,
        "drift": drift,
        "totals": {"steel_kg": total_kg, "steel_kg_per_m2": total_kg / max(area, 1) / max(n_story, 1), "area_m2": area},
        "geometry": geometry,
        "loads": {
            "T_x": pack_x["T"],
            "T_y": pack_y["T"],
            "alpha_x": pack_x["alpha"],
            "alpha_y": pack_y["alpha"],
            "Fek_x": pack_x["Fek"],
            "Fek_y": pack_y["Fek"],
            "beta_x": pack_x["beta"],
        },
        "equilibrium_error": max(abs(pack_x["eq"]), abs(pack_y["eq"])),
        "params": p,
    }


def _beam_min_ix(level: int, n_story: int, span: float, trib: float, p: dict) -> float:
    """连续梁挠度 qL^4/185EI ≤ L/400 所需要的惯性矩，mm4。"""
    if level == n_story:
        q = (float(p["roof_dead"]) + max(float(p["roof_live"]), float(p["s0"]))) * trib
    else:
        q = (float(p["floor_dead"]) + float(p["floor_live"])) * trib
    i_m4 = q * span**3 * 400.0 / (185.0 * E_KN)
    return i_m4 * 1e12


def _col_lengths(h_m: float, brace: bool, bottom: bool):
    mu = 1.0 if brace else (1.5 if bottom else 1.25)
    L = mu * h_m * 1000.0
    Ly = h_m * 1000.0
    return L, Ly, Ly


def _analyze_line(tag, spans, heights, trib, p, cols, beams, braces, brace_on, g0, gq_floor):
    xs = [0.0]
    for s in spans:
        xs.append(xs[-1] + s)
    ys = [0.0]
    for h in heights:
        ys.append(ys[-1] + h)
    n_bay = len(spans)
    n_story = len(heights)
    nodes: list[Node] = []
    grid: dict[tuple[int, int], int] = {}

    def add(x, y):
        grid_key = None
        nodes.append(Node(x, y))
        return len(nodes) - 1

    for iy, y in enumerate(ys):
        for ix, x in enumerate(xs):
            grid[(ix, iy)] = add(x, y)
    mids: dict[tuple[int, int], int] = {}
    for iy in range(1, n_story + 1):
        for ix in range(n_bay):
            mids[(ix, iy)] = add(0.5 * (xs[ix] + xs[ix + 1]), ys[iy])

    topos = []  # dicts
    for s in range(n_story):
        sec = cols[s]
        for ix in range(n_bay + 1):
            topos.append({"i": grid[(ix, s)], "j": grid[(ix, s + 1)], "group": f"col{s}", "sec": sec, "qy_kind": "col", "level": s, "span": 0.0})
    for lv in range(1, n_story + 1):
        sec = beams[lv]
        for ix, sp in enumerate(spans):
            a = grid[(ix, lv)]
            m = mids[(ix, lv)]
            b = grid[(ix + 1, lv)]
            for n1, n2 in ((a, m), (m, b)):
                topos.append({"i": n1, "j": n2, "group": f"beam{lv}", "sec": sec, "qy_kind": "roof" if lv == n_story else "floor", "level": lv, "span": sp})
    if brace_on:
        for s in range(n_story):
            sec = braces[s]
            a = grid[(0, s)]
            b = grid[(1, s + 1)]
            c = grid[(1, s)]
            d = grid[(0, s + 1)]
            topos.append({"i": a, "j": b, "group": f"brace{s}", "sec": sec, "qy_kind": "brace", "level": s, "span": spans[0], "truss": True})
            topos.append({"i": c, "j": d, "group": f"brace{s}", "sec": sec, "qy_kind": "brace", "level": s, "span": spans[0], "truss": True})

    base_ids = {grid[(ix, 0)] for ix in range(n_bay + 1)}

    def section_of(tp):
        if tp["group"].startswith("col"):
            return cols[tp["level"]]
        if tp["group"].startswith("beam"):
            return beams[tp["level"]]
        return braces[tp["level"]]

    def build(kind, wind_beta=1.0, seismic=None):
        mems = []
        for tp in topos:
            sec = section_of(tp)
            n1, n2 = nodes[tp["i"]], nodes[tp["j"]]
            qx = 0.0
            qy = 0.0
            sw = -(sec.A * 1e-6) * RHO_G
            if kind == "D":
                qy = sw
                if tp["qy_kind"] == "floor":
                    qy += -float(p["floor_dead"]) * trib
                elif tp["qy_kind"] == "roof":
                    qy += -float(p["roof_dead"]) * trib
            elif kind == "L":
                if tp["qy_kind"] == "floor":
                    qy = -float(p["floor_live"]) * trib
                elif tp["qy_kind"] == "roof":
                    qy = -float(p["roof_live"]) * trib
            elif kind == "S" and tp["qy_kind"] == "roof":
                qy = -float(p["s0"]) * trib
            mems.append(
                Member(
                    tp["i"], tp["j"], E_KN, sec.A * 1e-6, 0.0 if tp.get("truss") else max(sec.Ix * 1e-12, 1e-12),
                    qx, qy, truss=bool(tp.get("truss")), group=tp["group"], tag=kind,
                )
            )
        restraints = [(True, True, True) if i in base_ids else (False, False, False) for i in range(len(nodes))]
        nodal = [(0.0, 0.0, 0.0) for _ in nodes]
        if kind in ("Wp", "Wn") and wind_beta:
            sign = 1.0 if kind == "Wp" else -1.0
            for iy in range(1, n_story + 1):
                h_story = heights[iy - 1]
                z = ys[iy] - 0.5 * h_story
                wref = wind_beta * loads.muz(p["terrain"], z) * float(p["w0"])
                F = sign * 1.3 * wref * h_story * trib
                ids = [grid[(ix, iy)] for ix in range(n_bay + 1)]
                share = F / len(ids)
                for i in ids:
                    nodal[i] = (nodal[i][0] + share, 0.0, 0.0)
        if seismic:
            for i, fx in seismic.items():
                nodal[i] = (nodal[i][0] + fx, nodal[i][1], nodal[i][2])
        return Model(nodes, mems, restraints, nodal)

    solved = {}
    for kind in ("D", "L", "S"):
        solved[kind] = solve(build(kind))

    # 质量
    G_level = []
    for iy in range(1, n_story + 1):
        if iy == n_story:
            q = float(p["roof_dead"]) + 0.5 * float(p["s0"])
        else:
            q = float(p["floor_dead"]) + 0.5 * float(p["floor_live"])
        # 本榀面积
        G_level.append(q * sum(spans) * trib)
    # 加上构件自重的一半到楼层
    for tp in topos:
        sec = section_of(tp)
        n1, n2 = nodes[tp["i"]], nodes[tp["j"]]
        w = (sec.A * 1e-6) * RHO_G * math.hypot(n2.x - n1.x, n2.y - n1.y)
        # 归到较高一端所在层
        top_y = max(n1.y, n2.y)
        for iy in range(1, n_story + 1):
            if abs(top_y - ys[iy]) < 1e-4:
                G_level[iy - 1] += w * 0.5
                break
    Geq_raw = sum(G_level)
    Geq = 0.85 * Geq_raw if n_story >= 2 else Geq_raw
    # 瑞利
    masses_nodes = {}
    for iy in range(1, n_story + 1):
        ids = [grid[(ix, iy)] for ix in range(n_bay + 1)]
        share = G_level[iy - 1] / len(ids)
        for i in ids:
            masses_nodes[i] = share
    loads_h = [(masses_nodes.get(i, 0.0) / 9.81, 0.0, 0.0) for i in range(len(nodes))]
    mems_k = []
    for tp in topos:
        sec = section_of(tp)
        mems_k.append(Member(tp["i"], tp["j"], E_KN, sec.A * 1e-6, 0.0 if tp.get("truss") else max(sec.Ix * 1e-12, 1e-12), truss=bool(tp.get("truss")), group=tp["group"]))
    restraints = [(True, True, True) if i in base_ids else (False, False, False) for i in range(len(nodes))]
    ray = solve(Model(nodes, mems_k, restraints, loads_h))
    ms = [masses_nodes[i] / 9.81 for i in masses_nodes]
    ds = [ray.displacements[i][0] for i in masses_nodes]
    T = loads.rayleigh_period(ms, ds)
    if T < 0.08:
        T = 0.3
    beta, beta_note = loads.beta_z(T, ys[-1])
    amax = loads.alpha_max(int(p["intensity"]), float(p["acc_g"]))
    Tg = loads.characteristic_period(int(p["seismic_group"]), p["site"])
    alpha = loads.spectrum_alpha(min(T, 6.0), amax, Tg, 0.04)
    Fek = alpha * Geq
    dn = loads.delta_n(T, Tg)
    Hsum = [ys[iy] for iy in range(1, n_story + 1)]
    weights = [G_level[i] * Hsum[i] for i in range(n_story)]
    wsum = sum(weights) or 1.0
    seismic = {}
    for iy in range(1, n_story + 1):
        Fi = Fek * (1.0 - dn) * weights[iy - 1] / wsum
        if iy == n_story:
            Fi += dn * Fek
        ids = [grid[(ix, iy)] for ix in range(n_bay + 1)]
        for i in ids:
            seismic[i] = Fi / len(ids)
    solved["Wp"] = solve(build("Wp", wind_beta=beta))
    solved["Wn"] = solve(build("Wn", wind_beta=beta))
    solved["Ep"] = solve(build("Ep", seismic=seismic))
    solved["En"] = solve(build("En", seismic={i: -v for i, v in seismic.items()}))

    uls = [
        ("1.3恒+楼面活", [(1.3 * g0, "D"), (gq_floor * g0, "L")], False),
        ("1.3恒+1.5雪", [(1.3 * g0, "D"), (1.5 * g0, "S")], False),
        ("1.3恒+1.5风→", [(1.3 * g0, "D"), (1.5 * g0, "Wp")], False),
        ("1.3恒+1.5风←", [(1.3 * g0, "D"), (1.5 * g0, "Wn")], False),
        ("1.3GE+1.4地震→", [(1.3 * g0, "D"), (0.5 * 1.3 * g0, "L"), (1.4 * g0, "Ep")], True),
        ("1.3GE+1.4地震←", [(1.3 * g0, "D"), (0.5 * 1.3 * g0, "L"), (1.4 * g0, "En")], True),
    ]
    # 屋面活荷载不进入地震代表值，楼面活荷载组合值 0.5 已写入。雪另计在代表值里，这里用 0.5 雪补到 GE。
    uls.append(("1.3GE雪+1.4地震→", [(1.3 * g0, "D"), (0.5 * 1.3 * g0, "S"), (1.4 * g0, "Ep")], True))

    def samples_for(group_prefix, length_fn):
        bucket: dict[int, list] = {}
        for name, factors, seismic_flag in uls:
            sol = superpose([(fac, solved[k]) for fac, k in factors])
            for mf, tp in zip(sol.members, topos):
                if not tp["group"].startswith(group_prefix):
                    continue
                key = tp["level"]
                Lx, Ly, lb = length_fn(tp)
                for N, M, V in sample_forces(mf, n=5):
                    bucket.setdefault(key, []).append(
                        {"N": N, "M": M, "V": V, "Lx": Lx, "Ly": Ly, "lb": lb, "combo": name, "seismic": seismic_flag, "part": "deep"}
                    )
        return bucket

    def col_len(_tp):
        s = _tp["level"]
        return _col_lengths(heights[s], brace_on, s == 0)

    def beam_len(tp):
        return (tp["span"] * 1000.0, 3000.0, 3000.0)

    def brace_len(tp):
        L = math.hypot(tp["span"], heights[tp["level"]]) * 1000.0
        return (L, L, L)

    col_samples = samples_for("col", col_len)
    beam_samples = samples_for("beam", beam_len)
    brace_samples = samples_for("brace", brace_len) if brace_on else {}

    # 位移
    def story_drift(sol):
        ratios = []
        for s in range(n_story):
            du = []
            for ix in range(n_bay + 1):
                top = sol.displacements[grid[(ix, s + 1)]][0]
                bot = sol.displacements[grid[(ix, s)]][0]
                du.append(abs(top - bot) / heights[s])
            ratios.append(max(du) if du else 0.0)
        return ratios

    drift_e = story_drift(superpose([(1, solved["Ep"])]))
    drift_w = story_drift(superpose([(1, solved["Wp"])]))
    # 地震 1/250，风 1/400
    drift_ratio = []
    drift_rows = []
    drift_ok = True
    for s in range(n_story):
        lim_e = 1.0 / 250.0
        lim_w = 1.0 / 400.0
        r = max(drift_e[s] / lim_e, drift_w[s] / lim_w)
        drift_ratio.append(r)
        ok_s = drift_e[s] <= lim_e * 1.02 and drift_w[s] <= lim_w * 1.02
        drift_ok = drift_ok and ok_s
        drift_rows.append({"story": s + 1, "seismic": drift_e[s], "wind": drift_w[s], "ok": ok_s})

    # 梁挠度 D+L
    sol_dl = superpose([(1, solved["D"]), (1, solved["L"])])
    beam_defl_ok = True
    for ix, sp in enumerate(spans):
        for lv in range(1, n_story + 1):
            left = sol_dl.displacements[grid[(ix, lv)]][1]
            right = sol_dl.displacements[grid[(ix + 1, lv)]][1]
            mid = sol_dl.displacements[mids[(ix, lv)]][1]
            sag = (left + right) / 2.0 - mid
            if sag > sp / 400.0 * 1.05:
                beam_defl_ok = False

    # 平衡
    total_qy = 0.0
    for mf in solved["D"].members:
        n1, n2 = nodes[mf.i], nodes[mf.j]
        dx, dy = n2.x - n1.x, n2.y - n1.y
        L = math.hypot(dx, dy) or 1.0
        c, s = dx / L, dy / L
        qy = mf.q_ax * s + mf.q_tr * c
        total_qy += qy * L
    sum_ry = sum(r[1] for r in solved["D"].reactions)
    eq = 0.0 if abs(total_qy) < 1e-6 else (sum_ry + total_qy) / total_qy

    reactions = []
    for name, factors, _se in uls[:4]:
        sol = superpose([(a, solved[k]) for a, k in factors])
        for ix in range(n_bay + 1):
            Rx, Ry, Rm = sol.reactions[grid[(ix, 0)]]
            reactions.append({"name": f"{tag}向{ix+1}轴", "combo": name, "Rx_kN": Rx, "Ry_kN": Ry, "N_down_kN": Ry, "M_kNm": Rm})

    return {
        "col_samples": col_samples,
        "beam_samples": beam_samples,
        "brace_samples": brace_samples,
        "drift_ratio": drift_ratio,
        "drift": drift_rows,
        "drift_ok": drift_ok,
        "beam_defl_ok": beam_defl_ok,
        "T": T,
        "alpha": alpha,
        "beta": beta,
        "beta_note": beta_note,
        "Fek": Fek,
        "Geq": Geq,
        "eq": eq,
        "reactions": reactions,
        "Tg": Tg,
        "alpha_max": amax,
    }


def _evaluate(sec: Section, samples, grade, lam_limit, lengths):
    if not samples:
        u = member_check(sec, 0, 0, 0, lengths[0], lengths[1], lengths[2], design_strength(grade, sec.tf), shear_strength(grade, sec.tf), fy_nominal(grade), lam_limit=lam_limit)
        return sec, u, {"combo": "-", "N": 0, "M": 0, "V": 0}, True
    worst = None
    for smp in samples:
        f = design_strength(grade, max(sec.tf, sec.tw))
        fv = shear_strength(grade, max(sec.tf, sec.tw))
        fy = fy_nominal(grade)
        gre = 0.75 if smp["seismic"] else 1.0
        gre_b = 0.80 if smp["seismic"] else 1.0
        u = member_check(
            sec, smp["N"], smp["M"], smp["V"], smp["Lx"], smp["Ly"], smp["lb"], f, fv, fy,
            lam_limit=lam_limit, gamma_re=gre, gamma_re_stability=gre_b,
        )
        if worst is None or u.max_util > worst[0].max_util:
            worst = (u, smp)
    assert worst
    return sec, worst[0], {"combo": worst[1]["combo"], "N": worst[1]["N"], "M": worst[1]["M"], "V": worst[1]["V"]}, worst[0].max_util <= 1.0 + 1e-6


def _pick(catalog, samples, grade, min_Ix, lam_limit, lengths_unused):
    best_fail = None
    for sec in catalog:
        if sec.Ix < min_Ix * 0.98:
            continue
        _s, u, detail, ok = _evaluate(sec, samples, grade, lam_limit, (0, 0, 0))
        if ok and u.max_util <= 1.0:
            return sec, True
        if best_fail is None or u.max_util < best_fail[1]:
            best_fail = (sec, u.max_util)
    if best_fail:
        return best_fail[0], False
    return catalog[-1], False


def _row(mid, name, role, sec, count, length_m, util, detail, grade):
    return {
        "id": mid,
        "name": name,
        "role": role,
        "section": sec.name,
        "steel": grade,
        "length_m": length_m,
        "count": count,
        "N_kN": detail["N"],
        "M_kNm": detail["M"],
        "V_kN": detail["V"],
        "util": util.max_util,
        "util_strength": util.strength,
        "util_stability": max(util.stability_in, util.stability_out),
        "util_shear": util.shear,
        "governing": f"{detail['combo']} / {util.governing}",
        "phi": min(util.phi_x, util.phi_y),
        "lam": max(util.lam_x, util.lam_y),
        "weight_kg": sec.weight * length_m * count,
        "h_mm": sec.h,
        "h2_mm": sec.h,
        "bf_mm": sec.b,
        "tw_mm": sec.tw,
        "tf_mm": sec.tf,
    }


def _report(p, x_spans, y_spans, heights, assumptions, members, pack_x, pack_y, g0, gq_floor, total_kg, area, warnings, brace):
    lines = [f"# {p['name']} 结构计算书", f"程序：钢构图算 GTS {__version__}。正式交付前应由注册结构工程师审核。", "## 1 设计依据"]
    lines += [
        "GB 55001-2021《工程结构通用规范》",
        "GB/T 50011-2010《建筑抗震设计标准》（2024 年版）",
        "GB 50009-2012《建筑结构荷载规范》",
        "GB 50017-2017《钢结构设计标准》",
        "## 2 简化假定",
    ]
    lines += [f"{i}. {a}" for i, a in enumerate(assumptions, 1)]
    lines.append("## 3 几何")
    lines.append(
        f"X 向跨度 {'+'.join(f'{s:g}' for s in x_spans)} m，Y 向 {'+'.join(f'{s:g}' for s in y_spans)} m，"
        f"层高 {'+'.join(f'{h:g}' for h in heights)} m，总高 {sum(heights):.2f} m。"
    )
    lines.append(f"钢材 {p['grade']}。楼面恒载 {p['floor_dead']} kN/m²，活载 {p['floor_live']} kN/m²（分项 {gq_floor}）。")
    lines.append(f"屋面恒载 {p['roof_dead']}，活载 {p['roof_live']}，雪压 {p['s0']} kN/m²。风压 {p['w0']} kN/m²，粗糙度 {p['terrain']}。")
    lines.append(
        f"抗震 {p['intensity']} 度 {p['acc_g']:.2f}g，场地 {p['site']}，第 {p['seismic_group']} 组。"
        f"X 向 T={pack_x['T']:.3f} s，α={pack_x['alpha']:.4f}，FEk={pack_x['Fek']:.1f} kN；"
        f"Y 向 T={pack_y['T']:.3f} s，α={pack_y['alpha']:.4f}，FEk={pack_y['Fek']:.1f} kN。"
    )
    lines.append(pack_x["beta_note"])
    lines.append(
        "地震作用按底部剪力法，等效重力荷载多质点取 0.85 倍代表值（第 5.2.1 条）。"
        "楼面活荷载组合值系数 0.5，屋面活荷载不计入，雪取 0.5（表 5.1.3）。"
        f"γ0={g0:.1f}。地震分项 γG=1.3、γEh=1.4（2024 年版）。"
    )
    lines.append("风荷载 wk=βz·μz·w0，体型系数按迎风 +0.8、背风 -0.5 合计 1.3（GB 50009-2012 表 8.3.1），由本榀负荷宽度承担。")
    lines.append("## 4 构件")
    lines.append("编号 | 构件 | 截面 | 轴力kN | 弯矩kN·m | 应力比 | 控制")
    for m in members:
        lines.append(f"{m['id']} | {m['name']} | {m['section']} | {m['N_kN']:.1f} | {m['M_kNm']:.1f} | {m['util']:.3f} | {m['governing']}")
    lines.append("## 5 位移")
    lines.append("多遇地震层间位移角限值 1/250（GB/T 50011-2010 表 5.5.1，多高层钢结构）。风荷载层间位移角按 1/400 控制（简化，参照 GB 50017-2017 附录 B 的量级）。")
    for tag, pack in (("X", pack_x), ("Y", pack_y)):
        for row in pack["drift"]:
            def _ang(v: float) -> str:
                if v < 1e-8:
                    return "很小"
                return f"1/{1.0/v:.0f}"

            lines.append(
                f"{tag} 向第 {row['story']} 层：地震位移角 {_ang(row['seismic'])}，风 {_ang(row['wind'])}，{'满足' if row['ok'] else '不满足'}。"
            )
    lines.append("梁挠度按恒载加活载标准值，限值 L/400（GB 50017-2017 附录 B，主梁）。")
    lines.append(f"## 6 用钢量")
    lines.append(f"统计 {total_kg/1000:.2f} t，按建筑面积 {area:.0f} m²、{len(heights)} 层折合 {total_kg/max(area,1)/max(len(heights),1):.1f} kg/m²·层（不含节点板）。")
    if warnings:
        lines.append("## 7 问题")
        lines += ["— " + w for w in warnings]
    else:
        lines.append("## 7 结论")
        lines.append("本参数下已算构件的应力比和位移未超过采用的限值。")
    lines.append("— 计算书结束 —")
    return lines
