"""钢栈桥：纵向连续梁 + 横向支架 + 纵向支撑。"""

from __future__ import annotations

import math

from . import __version__, loads
from .checks import member_check
from .fem import Member, Model, Node, sample_forces, solve, superpose
from .materials import E_MPA, design_strength, fy_nominal, grade_note, shear_strength
from .sections import chs_library, frame_beam_candidates, frame_column_candidates
from .validate import InputError, gamma0_of, merge_defaults, parse_series, trestle_defaults, validate_trestle

E_KN = E_MPA * 1000.0
RHO_G = 7850.0 * 9.81 / 1000.0


def design_trestle(params: dict | None = None) -> dict:
    p = merge_defaults(trestle_defaults(), params)
    errors = validate_trestle(p)
    if errors:
        raise InputError(errors)
    spans = parse_series(p["spans"])
    width = float(p["width_m"])
    H = float(p["pier_h_m"])
    grade = p["grade"]
    g0 = gamma0_of(p["safety"])
    walk = bool(p.get("walkway"))
    walk_w = float(p.get("walkway_m") or 0.0) if walk else 0.0
    assumptions = [
        "纵向主梁按多跨连续梁、一阶弹性计算，支架不参与纵向弯曲刚度。",
        "横向支架取最大支座反力所在的一榀，按门形刚架（柱脚刚接）计算。",
        "设备或输送机荷载按永久线荷载，分项系数 1.3。",
        "敞开式栈桥风荷载体型系数按迎风 0.8、背风 0.5 合计 1.3，挡风高度取梁高方向 1.5 m 加支架全高的纵横向分别计算，未按桁架充实率修正（简化）。",
        "走道活荷载取 2.0 kN/m²，并入桥面活荷载（工业操作平台量级，GB 50009-2012 第 5.2 节，具体工艺荷载以输入为准）。",
        grade_note(grade),
    ]
    xs = [0.0]
    for s in spans:
        xs.append(xs[-1] + s)
    length = xs[-1]
    # 每根纵梁分担一半桥面。设备线荷载是整桥的。
    q_dead_one = (float(p["deck_dead"]) * width + float(p["equipment_kN_m"])) / 2.0
    q_live_one = (float(p["deck_live"]) * width + (2.0 * walk_w * 2.0 if walk else 0.0)) / 2.0
    q_snow_one = float(p["s0"]) * width / 2.0
    beam_cat = [s for s in frame_beam_candidates() if s.h >= 300]
    col_cat = frame_column_candidates()
    pipes = chs_library()
    girder = beam_cat[min(10, len(beam_cat) - 1)]
    column = col_cat[min(6, len(col_cat) - 1)]
    cap = beam_cat[min(4, len(beam_cat) - 1)]
    brace = pipes[5]
    warnings: list[str] = []
    result_pack = None
    for _it in range(5):
        result_pack = _analyze(spans, xs, width, H, p, girder, column, cap, brace, q_dead_one, q_live_one, q_snow_one, g0)
        changed = False
        g2, okg = _pick(beam_cat, result_pack["girder_samples"], grade, _min_i_girder(q_dead_one + q_live_one + q_snow_one, max(spans)), 150)
        if g2.name != girder.name:
            changed = True
        girder = g2
        c2, okc = _pick(col_cat, result_pack["col_samples"], grade, 0.0, 150)
        if c2.name != column.name:
            changed = True
        column = c2
        b2, okb = _pick(beam_cat, result_pack["cap_samples"], grade, 0.0, 200)
        if b2.name != cap.name:
            changed = True
        cap = b2
        p2, okp = _pick(pipes, result_pack["brace_samples"], grade, 0.0, 200)
        if p2.name != brace.name:
            changed = True
        brace = p2
        if not changed:
            break
    assert result_pack
    result_pack = _analyze(spans, xs, width, H, p, girder, column, cap, brace, q_dead_one, q_live_one, q_snow_one, g0)
    members = []
    ok_all = True
    for sec, samples, name, role, mid, count, length_m, lam in (
        (girder, result_pack["girder_samples"], "纵梁", "girder", "ZL", 2 * len(spans), sum(spans) / len(spans), 150),
        (column, result_pack["col_samples"], "支架柱", "column", "ZZ", 2 * (len(spans) + 1), H, 150),
        (cap, result_pack["cap_samples"], "支架横梁", "beam", "HL", len(spans) + 1, width, 200),
        (brace, result_pack["brace_samples"], "纵向支撑", "brace", "ZC", 4, result_pack["brace_len"], 200),
    ):
        _s, u, detail, ok = _evaluate(sec, samples, grade, lam)
        ok_all = ok_all and ok
        if not ok:
            warnings.append(f"{name}应力比 {u.max_util:.2f} 大于 1。")
        # 纵梁总长是整桥长度 × 2 根
        if role == "girder":
            count = 2
            length_m = length
            weight = sec.weight * length * 2
        elif role == "brace":
            weight = sec.weight * result_pack["brace_len"] * count
        else:
            weight = sec.weight * length_m * count
        row = {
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
            "util": u.max_util,
            "util_strength": u.strength,
            "util_stability": max(u.stability_in, u.stability_out),
            "util_shear": u.shear,
            "governing": f"{detail['combo']} / {u.governing}",
            "phi": min(u.phi_x, u.phi_y),
            "lam": max(u.lam_x, u.lam_y),
            "weight_kg": weight,
            "h_mm": sec.h,
            "h2_mm": sec.h,
            "bf_mm": sec.b,
            "tw_mm": sec.tw,
            "tf_mm": sec.tf,
        }
        members.append(row)
    if walk:
        # 走道梁，简支于横梁，跨度取最大跨的一半（跨中有横梁）
        span_w = max(spans) / 2.0
        q = 1.3 * g0 * 0.3 * walk_w + 1.5 * g0 * 2.0 * walk_w
        M = q * span_w**2 / 8.0
        best = None
        for sec in beam_cat:
            u = member_check(
                sec, 0, M, q * span_w / 2, span_w * 1000, 2000, 2000,
                design_strength(grade, sec.tf), shear_strength(grade, sec.tf), fy_nominal(grade), lam_limit=200,
            )
            I = sec.Ix * 1e-12
            delta = 5 * (2.0 * walk_w) * span_w**4 / (384 * E_KN * max(I, 1e-12))
            if u.max_util <= 1 and delta <= span_w / 250 and (best is None or sec.weight < best.weight):
                best = sec
                best_u = u
        if best is None:
            best = beam_cat[0]
            best_u = member_check(best, 0, M, 0, span_w * 1000, 2000, 2000, 200, 120, 235)
            ok_all = False
            warnings.append("走道梁应力比大于 1。")
        n_walk = 2 * (len(spans) * 2)
        members.append(
            {
                "id": "ZD",
                "name": "走道梁",
                "role": "walkway",
                "section": best.name,
                "steel": grade,
                "length_m": span_w,
                "count": n_walk,
                "N_kN": 0.0,
                "M_kNm": M,
                "V_kN": q * span_w / 2,
                "util": best_u.max_util,
                "util_strength": best_u.strength,
                "util_stability": max(best_u.stability_in, best_u.stability_out),
                "util_shear": best_u.shear,
                "governing": "走道活载",
                "phi": best_u.phi_b,
                "lam": best_u.lam_x,
                "weight_kg": best.weight * span_w * n_walk,
                "h_mm": best.h,
                "h2_mm": best.h,
                "bf_mm": best.b,
                "tw_mm": best.tw,
                "tf_mm": best.tf,
            }
        )
    total_kg = sum(m["weight_kg"] for m in members)
    defl_ok = result_pack["defl"] <= max(spans) / 400.0
    if not defl_ok:
        ok_all = False
        warnings.append(f"纵梁挠度 {result_pack['defl']*1000:.1f} mm 超过 L/400。")
    report = _report(p, spans, width, H, assumptions, members, result_pack, g0, total_kg, length, warnings, walk)
    geometry = {
        "spans_m": spans,
        "xs": xs,
        "length_m": length,
        "width_m": width,
        "pier_h_m": H,
        "walkway": walk,
        "walkway_m": walk_w,
        "grade": grade,
        "girder": {"name": girder.name, "h": girder.h, "b": girder.b, "tw": girder.tw, "tf": girder.tf},
        "column": {"name": column.name, "h": column.h, "b": column.b, "tw": column.tw, "tf": column.tf},
        "cap": {"name": cap.name, "h": cap.h, "b": cap.b, "tw": cap.tw, "tf": cap.tf},
        "brace": brace.name,
        "brace_bays": [0, len(spans) - 1] if len(spans) > 1 else [0],
    }
    return {
        "module": "trestle",
        "project_name": p["name"],
        "ok": ok_all and defl_ok and abs(result_pack["eq"]) < 0.05,
        "warnings": warnings,
        "assumptions": assumptions,
        "report": report,
        "members": members,
        "reactions": result_pack["reactions"],
        "drift": {"girder_defl_mm": result_pack["defl"] * 1000, "limit_mm": max(spans) / 400 * 1000, "ok": defl_ok},
        "totals": {"steel_kg": total_kg, "steel_kg_per_m2": total_kg / max(length * (width + 2 * walk_w), 1)},
        "geometry": geometry,
        "loads": {"Fek": result_pack["Fek"], "alpha": result_pack["alpha"], "T": result_pack["T"], "V_long": result_pack["Vlong"]},
        "equilibrium_error": result_pack["eq"],
        "params": p,
    }


def _min_i_girder(q, span):
    """连续梁 qL^4/185EI ≤ L/400。"""
    # 端跨比内跨更柔，惯性矩再放大 1.5
    i_m4 = 1.5 * q * span**3 * 400.0 / (185.0 * E_KN)
    return i_m4 * 1e12


def _analyze(spans, xs, width, H, p, girder, column, cap, brace, q_dead, q_live, q_snow, g0):
    length = xs[-1]
    # 连续纵梁，支座在桥墩，跨中设节点
    nodes = []
    pier_ids = []
    mid_ids = []

    def add(x, y=0.0):
        nodes.append(Node(x, y))
        return len(nodes) - 1

    for i, x in enumerate(xs):
        pier_ids.append(add(x, 0.0))
        if i < len(xs) - 1:
            mid_ids.append(add(0.5 * (xs[i] + xs[i + 1]), 0.0))
    topos = []
    for i, sp in enumerate(spans):
        a = pier_ids[i]
        m = mid_ids[i]
        b = pier_ids[i + 1]
        for n1, n2 in ((a, m), (m, b)):
            topos.append((n1, n2, "girder"))
    base_fix = {pier_ids[0]}  # 纵向只约束一个水平位移，竖向全部支座

    def build_girder(kind):
        mems = []
        for n1, n2, group in topos:
            qy = 0.0
            sw = -(girder.A * 1e-6) * RHO_G
            if kind == "D":
                qy = sw - q_dead
            elif kind == "L":
                qy = -q_live
            elif kind == "S":
                qy = -q_snow
            mems.append(Member(n1, n2, E_KN, girder.A * 1e-6, max(girder.Ix * 1e-12, 1e-12), 0.0, qy, group=group))
        restraints = []
        pier_set = set(pier_ids)
        for i in range(len(nodes)):
            if i in pier_set:
                restraints.append((i in base_fix, True, False))
            else:
                restraints.append((False, False, False))
        loads_n = [(0.0, 0.0, 0.0)] * len(nodes)
        return Model(nodes, mems, restraints, loads_n)

    gsolved = {k: solve(build_girder(k)) for k in ("D", "L", "S")}
    # 平衡
    total = 0.0
    for mf in gsolved["D"].members:
        n1, n2 = nodes[mf.i], nodes[mf.j]
        L = abs(n2.x - n1.x) or 1.0
        total += mf.q_tr * L  # 水平梁，q_tr 即 qy
    sum_ry = sum(gsolved["D"].reactions[i][1] for i in pier_ids)
    eq = 0.0 if abs(total) < 1e-6 else (sum_ry + total) / total
    # 最大支座反力（两根纵梁）
    reactions = []
    uls_g = [
        ("1.3恒+1.5活", [(1.3 * g0, "D"), (1.5 * g0, "L")], False),
        ("1.3恒+1.5雪", [(1.3 * g0, "D"), (1.5 * g0, "S")], False),
        ("1.0恒+1.5活（恒载有利不用于梁跨中）", [(1.3 * g0, "D"), (1.5 * g0, "L")], False),
    ]
    Rmax = 0.0
    for name, factors, seismic in uls_g:
        sol = superpose([(a, gsolved[k]) for a, k in factors])
        for i, pid in enumerate(pier_ids):
            Ry = sol.reactions[pid][1]
            Rmax = max(Rmax, Ry)
            reactions.append({"name": f"墩{i+1}", "combo": name, "Rx_kN": 0.0, "Ry_kN": Ry * 2, "N_down_kN": Ry * 2, "M_kNm": 0.0})
    # 挠度
    sol_s = superpose([(1, gsolved["D"]), (1, gsolved["L"])])
    defl = 0.0
    for i, sp in enumerate(spans):
        left = sol_s.displacements[pier_ids[i]][1]
        right = sol_s.displacements[pier_ids[i + 1]][1]
        mid = sol_s.displacements[mid_ids[i]][1]
        defl = max(defl, (left + right) / 2 - mid)

    # 纵梁内力采样。计算长度取跨度。
    girder_samples = []
    for name, factors, seismic in uls_g:
        sol = superpose([(a, gsolved[k]) for a, k in factors])
        for mf, (n1, n2, group) in zip(sol.members, topos):
            # 该半跨所属全跨
            span = max(abs(nodes[n2].x - nodes[n1].x) * 2, 1.0)
            for N, M, V in sample_forces(mf, n=7):
                girder_samples.append({"N": N, "M": M, "V": V, "Lx": span * 1000, "Ly": 3000, "lb": 3000, "combo": name, "seismic": False})

    # 横向支架
    R_one_pier = max(Rmax, 10.0)  # 一根纵梁的反力，两根就是 2R，作用在横梁上
    col_s, cap_s, brace_s, Fek, alpha, T, Vlong, brace_len = _pier(
        width, H, spans, p, column, cap, brace, R_one_pier * 2, q_dead, q_live, q_snow, g0, length
    )
    return {
        "girder_samples": girder_samples,
        "col_samples": col_s,
        "cap_samples": cap_s,
        "brace_samples": brace_s,
        "reactions": reactions,
        "defl": defl,
        "eq": eq,
        "Rmax": Rmax * 2,
        "Fek": Fek,
        "alpha": alpha,
        "T": T,
        "Vlong": Vlong,
        "brace_len": brace_len,
    }


def _pier(width, H, spans, p, column, cap, brace, R_total, q_dead, q_live, q_snow, g0, length):
    nodes = [Node(0, 0), Node(0, H), Node(width, H), Node(width, 0), Node(width / 2, H)]
    # 0 左柱脚 1 左柱顶 2 右柱顶 3 右柱脚 4 横梁跨中
    topos = [
        (0, 1, "col", column, False),
        (3, 2, "col", column, False),
        (1, 4, "cap", cap, False),
        (4, 2, "cap", cap, False),
    ]
    # 风：支架全高，负荷宽度取相邻跨平均
    trib = max(spans) / 2 if len(spans) == 1 else max(spans)
    # 更合理：墩的负荷长度
    trib = max(0.5 * (spans[i] + spans[min(i + 1, len(spans) - 1)]) for i in range(len(spans)))
    beta, _note = loads.beta_z(0.4, H)
    wref = beta * loads.muz(p["terrain"], H * 0.6) * float(p["w0"])
    F_wind = 1.3 * wref * H * trib

    def build(kind, wind_sign=0.0, seismic_fx=0.0):
        mems = []
        for n1, n2, group, sec, truss in topos:
            qy = -(sec.A * 1e-6) * RHO_G if kind == "D" else 0.0
            mems.append(Member(n1, n2, E_KN, sec.A * 1e-6, max(sec.Ix * 1e-12, 1e-12), 0.0, qy, truss=truss, group=group))
        restraints = [(True, True, True), (False, False, False), (False, False, False), (True, True, True), (False, False, False)]
        nodal = [(0.0, 0.0, 0.0) for _ in nodes]
        if kind == "R":
            nodal[4] = (0.0, -R_total, 0.0)
        if wind_sign:
            nodal[1] = (wind_sign * F_wind / 2, 0.0, 0.0)
            nodal[2] = (wind_sign * F_wind / 2, nodal[2][1], 0.0)
        if seismic_fx:
            nodal[1] = (nodal[1][0] + seismic_fx / 2, nodal[1][1], 0.0)
            nodal[2] = (nodal[2][0] + seismic_fx / 2, nodal[2][1], 0.0)
        return Model(nodes, mems, restraints, nodal)

    # 质量：桥面代表值摊到最大墩
    G = (q_dead + 0.5 * q_snow + 0.5 * q_live) * trib * 2 + (column.A * 1e-6) * RHO_G * H
    # q_dead 已经是单根梁的线荷载，乘 trib 不对。支座反力本身来自连续梁，质量用线荷载 × 负荷长度。
    G = (q_dead + 0.5 * q_live + 0.5 * q_snow) * trib * 2
    amax = loads.alpha_max(int(p["intensity"]), float(p["acc_g"]))
    Tg = loads.characteristic_period(int(p["seismic_group"]), p["site"])
    # 支架周期简化为悬臂 T≈0.3~0.6，用侧移刚度
    kmodel = build("D")
    # 用单位水平力
    unit = build("D")
    unit.loads[1] = (0.5, 0.0, 0.0)
    unit.loads[2] = (0.5, 0.0, 0.0)
    us = solve(unit)
    dx = 0.5 * (us.displacements[1][0] + us.displacements[2][0])
    K = 1.0 / dx if abs(dx) > 1e-9 else 1e6
    T = 2 * math.pi * math.sqrt(max(G, 1.0) / 9.81 / K)
    T = min(max(T, 0.15), 2.0)
    alpha = loads.spectrum_alpha(T, amax, Tg, 0.04)
    Fek = alpha * G
    solved = {
        "R": solve(build("R")),
        "Wp": solve(build("Wp", wind_sign=1.0)),
        "Wn": solve(build("Wn", wind_sign=-1.0)),
        "Ep": solve(build("Ep", seismic_fx=Fek)),
        "En": solve(build("En", seismic_fx=-Fek)),
        "D": solve(build("D")),
    }
    uls = [
        ("恒+支座反力", [(1.0, "R"), (1.0, "D")], False),
        ("反力+风→", [(1.0, "R"), (1.5 * g0, "Wp")], False),
        ("反力+风←", [(1.0, "R"), (1.5 * g0, "Wn")], False),
        ("1.3GE+1.4地震→", [(1.0, "R"), (1.4 * g0 / max(g0, 0.1) * 0 + 1.4, "Ep")], True),
        ("1.3GE+1.4地震←", [(1.0, "R"), (1.4, "En")], True),
    ]
    # R 已经是设计反力（含分项），不再乘 γ。风另乘 1.5。地震用标准剪力再乘 1.4。
    col_s, cap_s = [], []
    for name, factors, seismic in uls:
        sol = superpose([(a, solved[k]) for a, k in factors])
        for mf, (n1, n2, group, sec, truss) in zip(sol.members, topos):
            bucket = col_s if group == "col" else cap_s
            L = H if group == "col" else width / 2
            mu = 1.5 if group == "col" else 1.0
            for N, M, V in sample_forces(mf, n=5):
                bucket.append(
                    {
                        "N": N,
                        "M": M,
                        "V": V,
                        "Lx": mu * L * 1000,
                        "Ly": L * 1000,
                        "lb": L * 1000,
                        "combo": name,
                        "seismic": seismic,
                    }
                )
    # 纵向支撑：端跨
    bay = spans[0]
    Lbr = math.hypot(bay, H)
    V_wind_long = 1.5 * g0 * 1.3 * wref * 1.5 * length
    V_seis = 1.4 * alpha * (q_dead + 0.5 * q_live + 0.5 * q_snow) * length * 2
    V = max(V_wind_long, V_seis)
    n_br = 2 if len(spans) > 1 else 1
    Nbr = (V / n_br) * Lbr / H
    brace_s = [
        {"N": Nbr, "M": 0.0, "V": 0.0, "Lx": Lbr * 1000, "Ly": Lbr * 1000, "lb": Lbr * 1000, "combo": "纵向风或地震", "seismic": False}
    ]
    return col_s, cap_s, brace_s, Fek, alpha, T, V, Lbr


def _evaluate(sec, samples, grade, lam_limit):
    worst = None
    for smp in samples:
        f = design_strength(grade, max(sec.tf, sec.tw))
        fv = shear_strength(grade, max(sec.tf, sec.tw))
        fy = fy_nominal(grade)
        gre = 0.75 if smp.get("seismic") else 1.0
        gre_b = 0.80 if smp.get("seismic") else 1.0
        u = member_check(
            sec, smp["N"], smp["M"], smp["V"], smp["Lx"], smp["Ly"], smp["lb"], f, fv, fy,
            lam_limit=lam_limit, gamma_re=gre, gamma_re_stability=gre_b,
        )
        if worst is None or u.max_util > worst[0].max_util:
            worst = (u, smp)
    if worst is None:
        u = member_check(sec, 0, 0, 0, 1000, 1000, 1000, 215, 125, 235, lam_limit=lam_limit)
        return sec, u, {"combo": "-", "N": 0, "M": 0, "V": 0}, True
    return sec, worst[0], worst[1], worst[0].max_util <= 1.0 + 1e-6


def _pick(catalog, samples, grade, min_Ix, lam_limit):
    best = None
    for sec in catalog:
        if getattr(sec, "Ix", 0) < min_Ix * 0.98 and min_Ix > 0:
            continue
        _s, u, detail, ok = _evaluate(sec, samples, grade, lam_limit)
        if ok:
            return sec, True
        if best is None or u.max_util < best[1]:
            best = (sec, u.max_util)
    if best:
        return best[0], False
    return catalog[-1], False


def _report(p, spans, width, H, assumptions, members, pack, g0, total_kg, length, warnings, walk):
    lines = [f"# {p['name']} 结构计算书", f"程序：钢构图算 GTS {__version__}。正式交付前应由注册结构工程师审核。", "## 1 设计依据"]
    lines += [
        "GB 55001-2021《工程结构通用规范》",
        "GB/T 50011-2010《建筑抗震设计标准》（2024 年版）",
        "GB 50009-2012《建筑结构荷载规范》",
        "GB 50017-2017《钢结构设计标准》",
        "栈桥构造参照工业输送机通廊的常用做法：纵梁、横梁、支架、柱间支撑和走道。",
        "## 2 简化假定",
    ]
    lines += [f"{i}. {a}" for i, a in enumerate(assumptions, 1)]
    lines.append("## 3 几何与荷载")
    lines.append(f"跨度 {'+'.join(f'{s:g}' for s in spans)} m，总长 {length:.1f} m，桥面宽 {width:.2f} m，支架高 {H:.2f} m。")
    lines.append(
        f"桥面恒载 {p['deck_dead']} kN/m²，活载 {p['deck_live']} kN/m²，设备线荷载 {p['equipment_kN_m']} kN/m，雪压 {p['s0']} kN/m²。"
    )
    lines.append(f"风压 {p['w0']} kN/m²，{p['terrain']} 类。抗震 {p['intensity']} 度 {p['acc_g']:.2f}g，场地 {p['site']}，第 {p['seismic_group']} 组。")
    lines.append(f"支架周期约 {pack['T']:.3f} s，α={pack['alpha']:.4f}，墩上地震剪力 {pack['Fek']:.1f} kN。纵向支撑设计剪力 {pack['Vlong']:.1f} kN。γ0={g0:.1f}。")
    lines.append("纵梁为连续梁。支座反力已按基本组合放大后作用到横向支架，支架风、地震按 GB 55001-2021 与 2024 年版抗震标准的分项系数另计。")
    lines.append("## 4 构件")
    lines.append("编号 | 构件 | 截面 | 轴力kN | 弯矩kN·m | 应力比 | 控制")
    for m in members:
        lines.append(f"{m['id']} | {m['name']} | {m['section']} | {m['N_kN']:.1f} | {m['M_kNm']:.1f} | {m['util']:.3f} | {m['governing']}")
    lines.append("## 5 变形与反力")
    lines.append(
        f"纵梁在恒载加活载标准值下的跨中挠度 {pack['defl']*1000:.1f} mm，限值 L/400 = {max(spans)/400*1000:.1f} mm"
        "（按主梁，GB 50017-2017 附录 B）。"
    )
    lines.append(f"单墩两根纵梁的最大压力合计约 {pack['Rmax']:.1f} kN。")
    lines.append(f"## 6 用钢量")
    lines.append(f"统计 {total_kg/1000:.2f} t。")
    if warnings:
        lines.append("## 7 问题")
        lines += ["— " + w for w in warnings]
    else:
        lines.append("## 7 结论")
        lines.append("本参数下已算构件的应力比和纵梁挠度未超过采用的限值。")
    lines.append("— 计算书结束 —")
    return lines
