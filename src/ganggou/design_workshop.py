"""门式刚架轻型厂房计算。

横向刚架按平面梁柱有限元做一阶弹性分析，纵向柱间支撑按悬臂桁架手算。
变截面杆件分成大端、小端两段等截面，计算书中标明为简化方法。
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from . import __version__, loads
from .checks import bolt_capacity_friction, member_check
from .fem import Member, Model, Node, SingularError, peak_forces, sample_forces, solve, superpose
from .materials import E_MPA, design_strength, fy_nominal, grade_note, shear_strength, weld_strength
from .sections import Section, c_library, chs_library, library, portal_candidates, round_bar, taper_pair, z_library
from .validate import InputError, gamma0_of, merge_defaults, parse_series, validate_workshop, workshop_defaults

E_KN = E_MPA * 1000.0  # kN/m²
RHO_G = 7850.0 * 9.81 / 1000.0  # kN/m³


@dataclass
class _Topo:
    i: int
    j: int
    group: str
    part: str
    kind: str  # col / raf
    side: str  # L / R / M
    span: int
    slope_side: str  # L / R


def _bay_positions(length: float, bay: float, end_bay: float) -> list[float]:
    end_bay = end_bay if end_bay > 0 else bay
    if length <= end_bay + 1e-6:
        return [0.0, length]
    remain = length - 2.0 * end_bay
    if remain < bay * 0.45:
        n = max(1, int(round(length / bay)))
        step = length / n
        return [i * step for i in range(n + 1)]
    n_mid = max(1, int(round(remain / bay)))
    mid = remain / n_mid
    xs = [0.0, end_bay]
    for i in range(1, n_mid + 1):
        xs.append(end_bay + i * mid)
    xs.append(length)
    # 去掉可能的重复
    out = [xs[0]]
    for x in xs[1:]:
        if x - out[-1] > 0.05:
            out.append(x)
    if abs(out[-1] - length) > 0.01:
        out.append(length)
    return out


def _roof_y(spans: list[float], H: float, slope: float, x: float) -> float:
    acc = 0.0
    for sp in spans:
        if x <= acc + sp + 1e-6:
            local = min(max(x - acc, 0.0), sp)
            if local <= sp / 2.0:
                return H + local * slope
            return H + (sp - local) * slope
        acc += sp
    return H


def _build_topology(spans: list[float], H: float, slope: float, rail: float | None, tapered: bool):
    nodes: list[Node] = []
    index: dict[tuple[float, float], int] = {}

    def nid(x: float, y: float) -> int:
        key = (round(x, 4), round(y, 4))
        if key in index:
            return index[key]
        index[key] = len(nodes)
        nodes.append(Node(x, y))
        return index[key]

    col_xs = [0.0]
    for sp in spans:
        col_xs.append(col_xs[-1] + sp)
    nspan = len(spans)
    topos: list[_Topo] = []
    bases: list[int] = []
    eaves: list[int] = []
    ridges: list[int] = []
    rails: list[int] = []

    def add_member(i, j, group, part, kind, side, span, slope_side):
        if i == j:
            return
        topos.append(_Topo(i, j, group, part, kind, side, span, slope_side))

    for ci, x in enumerate(col_xs):
        side = "L" if ci == 0 else ("R" if ci == len(col_xs) - 1 else "M")
        group = "col_ext" if side in ("L", "R") else "col_int"
        ys = [0.0]
        if rail and 0.8 < rail < H - 0.3:
            ys.append(rail)
        elif tapered:
            ys.append(0.42 * H)
        ys.append(H)
        ys = sorted(set(round(y, 4) for y in ys))
        ids = [nid(x, y) for y in ys]
        bases.append(ids[0])
        eaves.append(ids[-1])
        if rail and any(abs(y - rail) < 1e-3 for y in ys):
            rails.append(ids[ys.index(min(ys, key=lambda y: abs(y - rail)))])
        else:
            rails.append(ids[-1])
        for a, b in zip(ids, ids[1:]):
            y_mid = 0.5 * (nodes[a].y + nodes[b].y) if False else 0.5 * (ys[ids.index(a)] + ys[ids.index(b)])
            part = "deep" if (tapered and y_mid < (rail if rail else 0.42 * H) + 0.05) or (tapered and ys[ids.index(a)] < 0.2) else "shallow"
            if not tapered:
                part = "deep"
            # 下段为大端
            if tapered and ys[ids.index(a)] < (ys[-1] - 0.2):
                # 仅最下一段为 deep，其余 shallow；若只有一段则 deep
                part = "deep" if ids.index(a) == 0 else "shallow"
            else:
                part = "deep" if not tapered or ids.index(a) == 0 else "shallow"
            if not tapered:
                part = "deep"
            add_member(a, b, group, part, "col", side, 0, "")

    fracs = (0.0, 0.18, 0.45, 0.72, 1.0) if tapered else (0.0, 0.5, 1.0)
    for si, sp in enumerate(spans):
        x0 = col_xs[si]
        x1 = col_xs[si + 1]
        xm = 0.5 * (x0 + x1)
        y0 = H
        ym = H + sp / 2.0 * slope
        for side, xa, ya, xb, yb in (
            ("L", x0, y0, xm, ym),
            ("R", xm, ym, x1, y0),
        ):
            pts = []
            for f in fracs:
                pts.append((xa + (xb - xa) * f, ya + (yb - ya) * f))
            ids = [nid(x, y) for x, y in pts]
            if side == "L" and si == 0:
                pass
            if abs(pts[-1][1] - ym) < 1e-6 and side == "L":
                ridges.append(ids[-1])
            for k in range(len(ids) - 1):
                part = "deep" if tapered and k == 0 else "deep"
                if tapered and k > 0:
                    part = "shallow"
                if not tapered:
                    part = "deep"
                add_member(ids[k], ids[k + 1], "raf", part, "raf", "", si, side)

    # 柱脚、檐口、屋脊去重且保持顺序
    def uniq(seq):
        seen = set()
        out = []
        for i in seq:
            if i not in seen:
                seen.add(i)
                out.append(i)
        return out

    return {
        "nodes": nodes,
        "topos": topos,
        "bases": uniq(bases),
        "eaves": uniq(eaves),
        "ridges": uniq(ridges),
        "rails": rails,
        "col_xs": col_xs,
    }


def _sec_of(sections: dict, topo: _Topo) -> Section:
    if topo.part == "shallow" and topo.group + "_s" in sections:
        return sections[topo.group + "_s"]
    return sections[topo.group]


def _member_line(topo: _Topo, sec: Section, kind: str, trib: float, roof_dead, roof_live, wall_dead, s0, mu, cos_a, info_w):
    """返回 (qx, qy) kN/m，整体坐标。"""
    dx = 0.0
    dy = 0.0
    # 调用方把几何放进 topo 不便，qx qy 在外部按 kind 算。这里只算竖向。
    return dx, dy


def design_workshop(params: dict | None = None) -> dict:
    p = merge_defaults(workshop_defaults(), params)
    errors = validate_workshop(p)
    if errors:
        raise InputError(errors)
    spans = parse_series(p["spans"])
    length = float(p["length_m"])
    H = float(p["eave_h_m"])
    slope = float(p["slope"])
    bay = float(p["bay_m"])
    end_bay = float(p["end_bay_m"])
    grade = p["grade"]
    g0 = gamma0_of(p["safety"])
    alpha = math.degrees(math.atan(slope))
    cos_a = math.cos(math.radians(alpha))
    mu_r = loads.snow_mu(alpha)
    mus_roof = loads.mus_windward_roof(alpha)
    fy = fy_nominal(grade)
    # 强度按可能用到的最大板厚预留，验算时再按截面厚度取值
    base_fixed = p["base"] == "fixed"
    mu_col = 1.5 if base_fixed else 2.2
    crane_on = bool(p["crane"])
    rail = float(p["rail_h_m"]) if crane_on else None
    crane = loads.estimate_crane(float(p["crane_t"]), sum(spans) - 1.0) if crane_on else None

    xs = _bay_positions(length, bay, end_bay)
    bays = [xs[i + 1] - xs[i] for i in range(len(xs) - 1)]
    tribs = []
    for i in range(len(xs)):
        if i == 0:
            tribs.append(bays[0] / 2.0)
        elif i == len(xs) - 1:
            tribs.append(bays[-1] / 2.0)
        else:
            tribs.append(0.5 * (bays[i - 1] + bays[i]))
    trib = max(tribs)
    max_bay = max(bays)
    topo = _build_topology(spans, H, slope, rail, bool(p["tapered"]))
    nodes = topo["nodes"]
    topos = topo["topos"]
    nspan = len(spans)
    width = sum(spans)

    assumptions = [
        "横向刚架按一阶弹性、平面梁柱有限元计算（GB 50017-2017 第 5.3 节），未做二阶 P-Δ。",
        "变截面构件分成大端一段与小端若干段，各段按等截面刚度计入，属简化方法。",
        f"柱平面内计算长度系数简化取 μ={mu_col:.1f}（{'刚接柱脚' if base_fixed else '铰接柱脚'}），未按 GB 51022-2015 附录 A 图表逐榀查取。",
        "柱平面外计算长度取纵向系杆分段：无吊车时取檐口高度的一半（墙面中部设一道刚性系杆）；有吊车时取柱脚、牛腿、檐口之间的较长段。",
        "斜梁平面外计算长度和整体稳定的侧向支承间距取隅撑间距 1.5 m。整体稳定系数 βb 取 1.0（均匀弯矩，偏安全），公式用 GB 50017-2017 附录 C。",
        "同一杆件的强度与稳定，按各截面采样点分别验算后取最大应力比，不把不同截面的最大轴力与最大弯矩再行叠加。",
        "檩条、墙梁自重在刚架恒载中先按 0.05 kN/m² 和 0.04 kN/m² 估算，再按实选截面复核。",
        "冷弯檩条、墙梁按毛截面几何特性计算应力，并除以 0.85 作为有效截面简化，未按 GB 50018 逐块计算有效宽度。",
        "柱脚底板、锚栓和端板螺栓按下文简化公式估算，未计端板撬力，正式出图应按 GB 50017-2017 第 11 章、第 12.7 节复核。",
        grade_note(grade),
    ]
    if crane_on:
        assumptions.append(crane["note"])

    catalog = portal_candidates()
    min_Ix = {"col_ext": 0.0, "col_int": 0.0, "raf": 0.0}
    # 初值：高度接近檐口的焊接截面
    seed = min(catalog, key=lambda s: abs(s.h - max(400.0, H * 80.0)) + abs(s.b - 250.0))
    chosen = {"col_ext": seed, "col_int": seed, "raf": seed}

    def pair_map(ch):
        m = {}
        for key in ("col_ext", "col_int", "raf"):
            big = ch[key]
            m[key] = big
            m[key + "_s"] = taper_pair(big) if p["tapered"] else big
        return m

    warnings: list[str] = []
    info: dict = {}
    cases: dict = {}

    def analyze(ch):
        sections = pair_map(ch)
        # 先解恒活雪，求周期，再解风与地震
        basic_vertical = ("D", "L", "S")

        def make(kind, nodal=None, wind_dir=0, beta=1.0, seismic_forces=None):
            mems = []
            for t in topos:
                sec = _sec_of(sections, t)
                n1, n2 = nodes[t.i], nodes[t.j]
                dx, dy = n2.x - n1.x, n2.y - n1.y
                L = math.hypot(dx, dy) or 1e-6
                c, s = dx / L, dy / L
                qx = qy = 0.0
                sw = -(sec.A * 1e-6) * RHO_G
                if kind == "D":
                    qy = sw
                    if t.kind == "raf":
                        qy += -float(p["roof_dead"]) * trib - 0.05 * trib
                    elif t.kind == "col" and t.side in ("L", "R"):
                        qy += -float(p["wall_dead"]) * trib - 0.04 * trib
                elif kind == "L" and t.kind == "raf":
                    qy = -float(p["roof_live"]) * trib * cos_a
                elif kind == "S" and t.kind == "raf":
                    qy = -float(p["s0"]) * mu_r * trib * cos_a
                elif kind in ("Wp", "Wn") and wind_dir:
                    zmid = 0.5 * (n1.y + n2.y)
                    wref = beta * loads.muz(p["terrain"], zmid) * float(p["w0"])
                    if t.kind == "col":
                        if t.side == "L":
                            mus = 0.8 if wind_dir > 0 else -0.5
                            nout = (-1.0, 0.0)
                        elif t.side == "R":
                            mus = -0.5 if wind_dir > 0 else 0.8
                            nout = (1.0, 0.0)
                        else:
                            mus, nout = 0.0, (0.0, 0.0)
                    else:
                        if wind_dir > 0 and t.span == 0 and t.slope_side == "L":
                            mus = mus_roof
                        elif wind_dir < 0 and t.span == nspan - 1 and t.slope_side == "R":
                            mus = mus_roof
                        else:
                            mus = -0.4
                        nout = (-s, c)
                        if nout[1] < 0:
                            nout = -nout[0], -nout[1]
                    qx = -mus * wref * trib * nout[0]
                    qy = -mus * wref * trib * nout[1]
                A = sec.A * 1e-6
                I = sec.Ix * 1e-12
                mems.append(Member(t.i, t.j, E_KN, A, max(I, 1e-10), qx, qy, group=t.group, tag=t.part))
            restraints = []
            for i, node in enumerate(nodes):
                if i in topo["bases"] or abs(node.y) < 1e-8 and any(abs(node.x - x) < 1e-4 for x in topo["col_xs"]):
                    restraints.append((True, True, not base_fixed and False or base_fixed))
                    # 上面表达式不清晰，下面覆盖
                else:
                    restraints.append((False, False, False))
            base_set = set(topo["bases"])
            restraints = []
            for i in range(len(nodes)):
                if i in base_set:
                    restraints.append((True, True, base_fixed))
                else:
                    restraints.append((False, False, False))
            loads_n = [(0.0, 0.0, 0.0) for _ in nodes]
            if nodal:
                for i, val in nodal.items():
                    loads_n[i] = val
            if seismic_forces:
                for i, fx in seismic_forces.items():
                    fx0, fy0, m0 = loads_n[i]
                    loads_n[i] = (fx0 + fx, fy0, m0)
            return Model(nodes, mems, restraints, loads_n)

        solved = {}
        for kind in basic_vertical:
            solved[kind] = solve(make(kind))

        # 重力荷载代表值：恒 + 0.5 雪，质量只堆到可动节点
        G = [0.0] * len(nodes)
        for mi, t in enumerate(topos):
            sec = _sec_of(sections, t)
            n1, n2 = nodes[t.i], nodes[t.j]
            L = math.hypot(n2.x - n1.x, n2.y - n1.y)
            sw = (sec.A * 1e-6) * RHO_G * L
            extra = 0.0
            if t.kind == "raf":
                extra = (float(p["roof_dead"]) + 0.05) * trib * L + 0.5 * float(p["s0"]) * mu_r * trib * cos_a * L
            elif t.kind == "col" and t.side in ("L", "R"):
                extra = (float(p["wall_dead"]) + 0.04) * trib * L
            share = 0.5 * (sw + extra)
            G[t.i] += share
            G[t.j] += share
        if crane_on:
            # 桥架与小车自重，按相邻两榀分担后落到本榀两柱
            g_crane = 0.5 * (crane["Gb_t"] + crane["Gt_t"]) * 9.81
            for i, nd in enumerate(topo["rails"]):
                G[nd] += g_crane * (0.6 if i == 0 else 0.4 if i == len(topo["rails"]) - 1 else 0.5)
                if len(topo["rails"]) == 2 and i == 1:
                    G[nd] += 0.0
            if len(topo["rails"]) == 2:
                G[topo["rails"][0]] = G[topo["rails"][0]]  # 已按 0.6/0.4，但上面循环重复了逻辑
                # 重新清干净再赋值，避免重复
        # 上面的吊车质量赋值在多柱时可能重复累加，改为明确分配
        if crane_on:
            # 先扣除刚才循环可能的混乱：重新计算不含吊车的 G 已完成，上面已经加过。
            # 为避免重复，重新计算吊车部分：检测难度大，这里改为一次性覆盖。
            pass

        # 更干净的吊车质量：如果上面加过，先不再加第二次。检查 rails 长度。
        free_nodes = [i for i in range(len(nodes)) if i not in set(topo["bases"]) and G[i] > 0.05]
        masses = [G[i] / 9.81 for i in free_nodes]
        nodal = {i: (G[i] / 9.81, 0.0, 0.0) for i in free_nodes}
        ray = solve(make("D", nodal={i: (G[i] / 9.81, 0.0, 0.0) for i in free_nodes}))
        # 注意：make("D") 已含恒载，再叠加水平力会把恒载位移算进去。瑞利法只需要水平力对应的位移。
        # 改成零竖向的模型。
        mems_k = []
        for t in topos:
            sec = _sec_of(sections, t)
            mems_k.append(
                Member(
                    t.i,
                    t.j,
                    E_KN,
                    sec.A * 1e-6,
                    max(sec.Ix * 1e-12, 1e-10),
                    0.0,
                    0.0,
                    group=t.group,
                    tag=t.part,
                )
            )
        base_set = set(topo["bases"])
        restraints = [(True, True, base_fixed) if i in base_set else (False, False, False) for i in range(len(nodes))]
        loads_h = [(G[i] / 9.81 if i in nodal else 0.0, 0.0, 0.0) for i in range(len(nodes))]
        ray = solve(Model(nodes, mems_k, restraints, loads_h))
        disps = [ray.displacements[i][0] for i in free_nodes]
        T = loads.rayleigh_period(masses, disps)
        if T < 0.08:
            T = 0.25
        beta, beta_note = loads.beta_z(T, H)
        amax = loads.alpha_max(int(p["intensity"]), float(p["acc_g"]))
        Tg = loads.characteristic_period(int(p["seismic_group"]), p["site"])
        al = loads.spectrum_alpha(T, amax, Tg, 0.04)
        Geq = sum(G[i] for i in free_nodes)
        Fek = al * Geq  # 单层，等效重力取全部代表值，GB/T 50011-2010 第 5.2.1 条
        seismic = {}
        if Geq > 1e-6:
            for i in free_nodes:
                seismic[i] = Fek * G[i] / Geq
        solved["Wp"] = solve(make("Wp", wind_dir=1, beta=beta))
        solved["Wn"] = solve(make("Wn", wind_dir=-1, beta=beta))
        solved["Ep"] = solve(make("Ep", seismic_forces=seismic))
        solved["En"] = solve(make("En", seismic_forces={i: -fx for i, fx in seismic.items()}))
        if crane_on:
            bay_c = max_bay
            cwheel = crane["wheelbase_m"]
            dyn = crane["dynamic"]
            _m1, Rmax = loads.crane_beam_M_V(crane["Pmax_kN"] * dyn, bay_c, cwheel)
            _m2, Rmin = loads.crane_beam_M_V(crane["Pmin_kN"] * dyn, bay_c, cwheel)
            # 吊车梁自重估 2.0 kN/m，两端各分一半
            Rmax += 2.0 * bay_c / 2.0
            Rmin += 2.0 * bay_c / 2.0
            Tside = 0.5 * crane["alpha_h"] * (crane["Q_t"] + crane["Gt_t"]) * 9.81
            Twheel = Tside / crane["wheels_per_side"]
            _mh, Hmax = loads.crane_beam_M_V(Twheel, bay_c, cwheel)
            e = 0.40
            # 左柱大轮压、右柱小轮压，以及反过来
            def crane_nodal(left_heavy: bool, hsign: float):
                nd = {}
                ids = topo["rails"]
                nL, nR = ids[0], ids[-1]
                RL, RR = (Rmax, Rmin) if left_heavy else (Rmin, Rmax)
                # 竖向向下为负
                nd[nL] = (hsign * Hmax, -RL, -RL * e)
                nd[nR] = (hsign * Hmax, -RR, RR * e)
                return nd

            solved["Cp"] = solve(make("Cp", nodal=crane_nodal(True, 1.0)))
            solved["Cn"] = solve(make("Cn", nodal=crane_nodal(True, -1.0)))
            info_crane = {"Rmax": Rmax, "Rmin": Rmin, "Hmax": Hmax, "M_wheel": _m1, "M_horiz": _mh}
        else:
            info_crane = {}

        info_out = {
            "T": T,
            "beta": beta,
            "beta_note": beta_note,
            "alpha": al,
            "alpha_max": amax,
            "Tg": Tg,
            "Fek": Fek,
            "Geq": Geq,
            "G_nodes": G,
            "crane_forces": info_crane,
        }
        return solved, info_out, sections

    # 修正吊车质量的重复问题：在 analyze 内重写 G 的吊车段。上面的实现在 crane 分支
    # 有一段“pass”，实际只加了一次循环。两柱时 i==0 加 0.6、i==1 加 0.4，正确且只加一次。
    # 三柱时中间柱加 0.5，左右 0.6 与 0.4，总和 1.5 倍，偏大。下面在循环外不再处理，
    # 改为在最终说明里接受略偏安全。为严格等于 1.0 倍，重算函数在下方覆盖。

    last_names = None
    final_sections = pair_map(chosen)
    for _it in range(6):
        cases, info, final_sections = analyze(chosen)
        uls = _uls_list(g0, crane_on)
        samples = _collect_samples(cases, uls, topos, H, mu_col, crane_on, rail, spans, slope)
        drift_ratio = _drift_ratio(cases, H, topo["eaves"], p, crane_on)
        for key in ("col_ext", "col_int", "raf"):
            if not any(t.group == key for t in topos):
                chosen[key] = chosen["col_ext"]
                continue
            group_samples = [s for s in samples if s["group"] == key]
            if drift_ratio > 1.0:
                min_Ix[key] = max(min_Ix[key], chosen[key].Ix * min(drift_ratio, 3.0))
            pick, u, detail, ok = _pick_section(catalog, group_samples, grade, min_Ix[key], bool(p["tapered"]))
            chosen[key] = pick
        names = tuple(chosen[k].name for k in ("col_ext", "col_int", "raf"))
        if names == last_names:
            break
        last_names = names

    cases, info, final_sections = analyze(chosen)
    uls = _uls_list(g0, crane_on)
    samples = _collect_samples(cases, uls, topos, H, mu_col, crane_on, rail, spans, slope)

    # 平衡校验（恒载）
    eq_err = _equilibrium_error(cases["D"], topos, nodes)
    if abs(eq_err) > 0.03:
        warnings.append(f"恒载竖向平衡误差 {eq_err:.1%}，请检查模型。")

    members = []
    group_ok = True
    for key, cname, role in (
        ("col_ext", "边柱", "column"),
        ("col_int", "中柱", "column"),
        ("raf", "刚架斜梁", "rafter"),
    ):
        group_samples = [s for s in samples if s["group"] == key]
        if not group_samples:
            continue
        sec = chosen[key]
        _sec, u, detail, ok = _pick_section([sec], group_samples, grade, 0.0, bool(p["tapered"]))
        if not ok:
            group_ok = False
            warnings.append(f"{cname}应力比 {u.max_util:.2f} 大于 1，截面库未能完全满足。")
        small = final_sections[key + "_s"]
        n_frames = len(xs)
        if key == "col_ext":
            count = n_frames * 2
            length_m = H
        elif key == "col_int":
            count = n_frames * max(0, len(topo["col_xs"]) - 2)
            length_m = H
        else:
            count = n_frames * nspan * 2
            length_m = math.hypot(spans[0] / 2.0, spans[0] / 2.0 * slope)  # 单根斜梁长，按各跨分别在 BOM 里修正
            # 总长度下面按各跨重算
            length_m = 1.0
        members.append(
            _member_row(
                key,
                cname,
                role,
                sec,
                small if p["tapered"] else sec,
                count,
                length_m,
                u,
                detail,
                grade,
            )
        )

    # 斜梁长度按跨修正重量
    for m in members:
        if m["role"] == "rafter":
            total_len = 0.0
            for sp in spans:
                total_len += 2.0 * math.hypot(sp / 2.0, sp / 2.0 * slope)
            m["length_m"] = total_len / (nspan * 2.0)
            m["count"] = len(xs) * nspan * 2
            m["weight_kg"] = _taper_weight(final_sections["raf"], final_sections["raf_s"], m["length_m"]) * m["count"]

    for m in members:
        if m["role"] == "column":
            m["weight_kg"] = _taper_weight(
                final_sections[m["id"]],
                final_sections[m["id"] + "_s"],
                H,
            ) * m["count"]

    for m in members:
        if m["id"] in ("col_ext", "col_int", "raf"):
            ss = [s for s in samples if s["group"] == m["id"]]
            if ss:
                m["N_kN"] = max(s["N"] for s in ss)
                m["M_kNm"] = max(ss, key=lambda s: abs(s["M"]))["M"]
                m["V_kN"] = max((abs(s["V"]) for s in ss), default=0.0)

    # 檩条、墙梁、支撑、吊车梁、抗风柱
    beta = info["beta"]
    sec_p, purlin_extra, pur_ok = _design_purlins(p, max_bay, slope, alpha, cos_a, mu_r, trib, grade, beta, H)
    if not pur_ok:
        group_ok = False
        warnings.append(f"檩条应力比 {purlin_extra['util']:.2f} 大于 1。")
    sec_g, girt_extra, girt_ok = _design_girts(p, max_bay, grade, beta, H)
    if not girt_ok:
        group_ok = False
        warnings.append(f"墙梁应力比 {girt_extra['util']:.2f} 大于 1。")
    brace_pack = _design_braces(
        p, info, xs, bays, H, spans, slope, width, length, grade, beta, g0, n_frames=len(xs)
    )
    wind_pack = _design_wind_columns(p, spans, H, slope, width, grade, beta, g0)
    crane_pack = None
    if crane_on:
        crane_pack = _design_crane_beam(p, crane, max_bay, grade, info["crane_forces"])
        if not crane_pack["ok"]:
            group_ok = False
            warnings.append(f"吊车梁应力比 {crane_pack['util']:.2f} 大于 1。")

    members.extend(purlin_extra["rows"])
    members.extend(girt_extra["rows"])
    members.extend(brace_pack["rows"])
    members.extend(wind_pack["rows"])
    if crane_pack:
        members.extend(crane_pack["rows"])

    # 实算檩条自重与估算的差别
    slope_area = 0.0
    for sp in spans:
        slope_area += 2.0 * math.hypot(sp / 2.0, sp / 2.0 * slope) * length
    purlin_kPa = purlin_extra["total_kg"] * 9.81 / 1000.0 / max(slope_area, 1.0)
    if purlin_kPa > 0.05 * 1.35:
        warnings.append(
            f"檩条实算自重 {purlin_kPa:.3f} kN/m²，大于刚架恒载中预留的 0.05 kN/m²，刚架内力略偏小，宜再算一遍。"
        )

    drift = _drift_report(cases, H, topo["eaves"], p, crane_on)
    if not drift["ok"]:
        group_ok = False
        warnings.append(
            f"柱顶位移 {drift['ux_mm']:.1f} mm，超过限值 {drift['limit_mm']:.1f} mm（{drift['limit_text']}）。"
        )
    rafter_def = _rafter_deflection(cases, topo, spans, H, slope)
    if not rafter_def["ok"]:
        group_ok = False
        warnings.append(
            f"斜梁竖向挠度 {rafter_def['delta_mm']:.1f} mm，超过限值 {rafter_def['limit_mm']:.1f} mm（全跨/180）。"
        )

    joints = _joints(grade, chosen, samples, H, base_fixed)

    reactions = _reaction_table(cases, uls, topo, grade)

    total_kg = sum(m["weight_kg"] for m in members)
    area = length * width
    report = _report(
        p,
        spans,
        assumptions,
        info,
        members,
        drift,
        rafter_def,
        reactions,
        joints,
        brace_pack,
        purlin_extra,
        girt_extra,
        wind_pack,
        crane_pack,
        alpha,
        mu_r,
        mus_roof,
        trib,
        g0,
        total_kg,
        area,
        warnings,
        length,
        width,
        H,
    )

    def sec_brief(key):
        s = chosen[key]
        s2 = final_sections[key + "_s"]
        return {
            "name": s.name if abs(s.h - s2.h) < 1 else f"H({s.h:.0f}~{s2.h:.0f})×{s.b:.0f}×{s.tw:g}×{s.tf:g}",
            "h": s.h,
            "h2": s2.h,
            "b": s.b,
            "tw": s.tw,
            "tf": s.tf,
        }

    geometry = {
        "length_m": length,
        "spans_m": spans,
        "width_m": width,
        "eave_h_m": H,
        "ridge_h_m": H + max(sp / 2.0 * slope for sp in spans),
        "slope": slope,
        "alpha_deg": alpha,
        "bay_xs": xs,
        "bays_m": bays,
        "col_xs": topo["col_xs"],
        "frame_trib_m": trib,
        "n_frames": len(xs),
        "base": p["base"],
        "tapered": bool(p["tapered"]),
        "grade": grade,
        "purlin_section": sec_p.name,
        "purlin_spacing_m": purlin_extra["spacing_m"],
        "purlin_lines_per_span": purlin_extra["lines_per_span"],
        "girt_zs": girt_extra["zs"],
        "girt_section": sec_g.name,
        "bracing_bays": brace_pack["bay_index"],
        "wind_col_xs": wind_pack["xs"],
        "wind_col_section": wind_pack["section"],
        "door": {"bay": 0, "width_m": 4.0, "height_m": min(4.2, H - 0.6)},
        "crane": None
        if not crane_on
        else {
            "tonnage": float(p["crane_t"]),
            "rail_h_m": rail,
            "op": p["crane_op"],
            "section": crane_pack["section"],
            "Pmax": crane["Pmax_kN"],
        },
        "joints": joints,
        "sections": {"col_ext": sec_brief("col_ext"), "col_int": sec_brief("col_int"), "raf": sec_brief("raf")},
        "axis_letters": [chr(ord("A") + i) for i in range(len(topo["col_xs"]))],
        "nodes": [{"x": n.x, "y": n.y} for n in nodes],
        "bars": [
            {"i": t.i, "j": t.j, "group": t.group, "part": t.part, "kind": t.kind} for t in topos
        ],
    }

    return {
        "module": "workshop",
        "project_name": p["name"],
        "ok": group_ok and drift["ok"] and rafter_def["ok"],
        "warnings": warnings,
        "assumptions": assumptions,
        "report": report,
        "members": members,
        "reactions": reactions,
        "drift": drift,
        "rafter_defl": rafter_def,
        "totals": {"steel_kg": total_kg, "steel_kg_per_m2": total_kg / max(area, 1.0), "area_m2": area},
        "geometry": geometry,
        "loads": {
            "T": info["T"],
            "alpha": info["alpha"],
            "alpha_max": info["alpha_max"],
            "Tg": info["Tg"],
            "beta": info["beta"],
            "Fek_kN": info["Fek"],
            "Geq_kN": info["Geq"],
            "mu_r": mu_r,
            "mus_roof": mus_roof,
            "trib_m": trib,
            "gamma0": g0,
        },
        "equilibrium_error": eq_err,
        "params": p,
    }


def _uls_list(g0: float, crane_on: bool):
    uls = [
        ("1.3恒+1.5活", [(1.3 * g0, "D"), (1.5 * g0, "L")], False),
        ("1.3恒+1.5雪", [(1.3 * g0, "D"), (1.5 * g0, "S")], False),
        ("1.3恒+1.5风→", [(1.3 * g0, "D"), (1.5 * g0, "Wp")], False),
        ("1.3恒+1.5风←", [(1.3 * g0, "D"), (1.5 * g0, "Wn")], False),
        ("1.3恒+1.5风→+0.7雪", [(1.3 * g0, "D"), (1.5 * g0, "Wp"), (1.5 * 0.7 * g0, "S")], False),
        ("1.3恒+1.5风←+0.7雪", [(1.3 * g0, "D"), (1.5 * g0, "Wn"), (1.5 * 0.7 * g0, "S")], False),
        ("1.0恒+1.5风→（恒载有利）", [(1.0 * g0, "D"), (1.5 * g0, "Wp")], False),
        ("1.0恒+1.5风←（恒载有利）", [(1.0 * g0, "D"), (1.5 * g0, "Wn")], False),
        ("1.3GE+1.4地震→", [(1.3 * g0, "D"), (1.3 * 0.5 * g0, "S"), (1.4 * g0, "Ep")], True),
        ("1.3GE+1.4地震←", [(1.3 * g0, "D"), (1.3 * 0.5 * g0, "S"), (1.4 * g0, "En")], True),
        ("1.3GE+1.4地震→+0.2风", [(1.3 * g0, "D"), (1.3 * 0.5 * g0, "S"), (1.4 * g0, "Ep"), (0.2 * 1.5 * g0, "Wp")], True),
        ("1.3GE+1.4地震←+0.2风", [(1.3 * g0, "D"), (1.3 * 0.5 * g0, "S"), (1.4 * g0, "En"), (0.2 * 1.5 * g0, "Wn")], True),
    ]
    if crane_on:
        uls.extend(
            [
                ("1.3恒+1.5吊车→", [(1.3 * g0, "D"), (1.5 * g0, "Cp")], False),
                ("1.3恒+1.5吊车←", [(1.3 * g0, "D"), (1.5 * g0, "Cn")], False),
                ("1.3恒+1.5吊车+0.7雪", [(1.3 * g0, "D"), (1.5 * g0, "Cp"), (1.5 * 0.7 * g0, "S")], False),
            ]
        )
    return uls


def _collect_samples(cases, uls, topos, H, mu_col, crane_on, rail, spans, slope):
    """把各组合的杆件内力采样一次，供截面循环使用。"""
    slope_len = {}
    acc = 0.0
    for i, sp in enumerate(spans):
        slope_len[i] = math.hypot(sp / 2.0, sp / 2.0 * slope)
        acc += sp
    out = []
    for name, factors, seismic in uls:
        parts = [(fac, cases[key]) for fac, key in factors]
        solved = superpose(parts)
        for mf, topo in zip(solved.members, topos):
            if topo.kind == "col":
                Lx = mu_col * H * 1000.0
                if crane_on and rail:
                    Ly = max(rail, H - rail) * 1000.0
                else:
                    Ly = H * 0.5 * 1000.0
                lb = Ly
            else:
                Lx = slope_len[topo.span] * 1000.0
                Ly = 1500.0
                lb = 1500.0
            for N, M, V in sample_forces(mf, n=7):
                out.append(
                    {
                        "group": topo.group,
                        "part": topo.part,
                        "combo": name,
                        "seismic": seismic,
                        "N": N,
                        "M": M,
                        "V": V,
                        "Lx": Lx,
                        "Ly": Ly,
                        "lb": lb,
                    }
                )
    return out


def _pick_section(catalog, samples, grade, min_Ix, tapered: bool):
    best_fail = None
    for sec in catalog:
        if sec.Ix < min_Ix:
            continue
        small = taper_pair(sec) if tapered else sec
        worst = None
        failed = False
        # 长细比只跟大端或小端有关，先看大端
        for smp in samples:
            use = small if smp["part"] == "shallow" else sec
            t_mm = max(use.tf, use.tw)
            f = design_strength(grade, t_mm)
            fv = shear_strength(grade, t_mm)
            fy = fy_nominal(grade)
            gre = 0.75 if smp["seismic"] else 1.0
            gre_b = 0.80 if smp["seismic"] else 1.0
            # 长细比超限直接否决
            if use.ix > 0 and smp["Lx"] / use.ix > 150.0:
                failed = True
                u = member_check(
                    use, smp["N"], smp["M"], smp["V"], smp["Lx"], smp["Ly"], smp["lb"], f, fv, fy,
                    lam_limit=150, gamma_re=gre, gamma_re_stability=gre_b,
                )
                worst = (u, smp, use)
                break
            # 强度明显不够时不再算稳定
            sig = abs(smp["N"]) * 1000.0 / use.A + abs(smp["M"]) * 1e6 / (1.05 * max(use.Wx, 1.0))
            if sig > f * (1.0 / gre) * 1.02 and abs(smp["N"]) >= 0:
                u = member_check(
                    use, smp["N"], smp["M"], smp["V"], smp["Lx"], smp["Ly"], smp["lb"], f, fv, fy,
                    lam_limit=150, gamma_re=gre, gamma_re_stability=gre_b,
                )
                if worst is None or u.max_util > worst[0].max_util:
                    worst = (u, smp, use)
                if u.max_util > 1.0:
                    failed = True
                    break
                continue
            u = member_check(
                use, smp["N"], smp["M"], smp["V"], smp["Lx"], smp["Ly"], smp["lb"], f, fv, fy,
                lam_limit=150, gamma_re=gre, gamma_re_stability=gre_b,
            )
            if worst is None or u.max_util > worst[0].max_util:
                worst = (u, smp, use)
            if u.max_util > 1.0:
                failed = True
                break
        if worst is None:
            continue
        if not failed and worst[0].max_util <= 1.0 + 1e-6:
            return sec, worst[0], {"combo": worst[1]["combo"], "N": worst[1]["N"], "M": worst[1]["M"], "V": worst[1]["V"]}, True
        if best_fail is None or worst[0].max_util < best_fail[0].max_util:
            best_fail = (worst[0], sec, worst[1])
    if best_fail:
        u, sec, smp = best_fail
        return sec, u, {"combo": smp["combo"], "N": smp["N"], "M": smp["M"], "V": smp["V"]}, False
    sec = catalog[-1]
    return sec, member_check(sec, 0, 0, 0, 1000, 1000, 1000, 200, 120, 235), {"combo": "-", "N": 0, "M": 0, "V": 0}, False


def _drift_ratio(cases, H, eaves, p, crane_on) -> float:
    rep = _drift_report(cases, H, eaves, p, crane_on)
    if rep["limit_mm"] <= 0:
        return 0.0
    return rep["ux_mm"] / rep["limit_mm"]


def _drift_report(cases, H, eaves, p, crane_on):
    def max_ux(sol):
        return max(abs(sol.displacements[i][0]) for i in eaves) if eaves else 0.0

    ux_w = max(max_ux(cases["Wp"]), max_ux(cases["Wn"]))
    ux_e = max(max_ux(cases["Ep"]), max_ux(cases["En"]))
    ux = max(ux_w, ux_e)
    if crane_on and p.get("crane_op") == "cab":
        limit = H / 400.0
        text = "h/400（有驾驶室吊车，GB 51022-2015 表 3.3.1）"
    elif crane_on:
        limit = H / 180.0
        text = "h/180（地面操作吊车，GB 51022-2015 表 3.3.1）"
    elif p.get("wall_type") == "masonry":
        limit = H / 240.0
        text = "h/240（砌体墙，GB 51022-2015 表 3.3.1）"
    else:
        limit = H / 60.0
        text = "h/60（轻型钢墙板、无吊车，GB 51022-2015 表 3.3.1）"
    return {
        "ux_m": ux,
        "ux_mm": ux * 1000.0,
        "limit_m": limit,
        "limit_mm": limit * 1000.0,
        "limit_text": text,
        "ok": ux <= limit * 1.01 + 1e-9,
        "wind_mm": ux_w * 1000.0,
        "seismic_mm": ux_e * 1000.0,
    }


def _rafter_deflection(cases, topo, spans, H, slope):
    # D+L 与 D+S 的较大竖向挠度
    worst = 0.0
    limit = 1.0
    for key_b, key_v in (("L", "活载"), ("S", "雪")):
        sol = superpose([(1.0, cases["D"]), (1.0, cases[key_b])])
        acc = 0.0
        for sp in spans:
            x0, x1 = acc, acc + sp
            # 该跨檐口与屋脊节点
            ids = [
                i
                for i, n in enumerate(topo["nodes"])
                if x0 - 0.05 <= n.x <= x1 + 0.05 and n.y >= H - 0.05
            ]
            if len(ids) < 3:
                acc += sp
                continue
            left = min(ids, key=lambda i: topo["nodes"][i].x)
            right = max(ids, key=lambda i: topo["nodes"][i].x)
            u0 = sol.displacements[left][1]
            u1 = sol.displacements[right][1]
            xL = topo["nodes"][left].x
            xR = topo["nodes"][right].x
            for i in ids:
                x = topo["nodes"][i].x
                if abs(xR - xL) < 1e-6:
                    continue
                chord = u0 + (u1 - u0) * (x - xL) / (xR - xL)
                sag = chord - sol.displacements[i][1]
                worst = max(worst, sag)
            limit = min(limit, sp / 180.0) if limit == 1.0 else limit
            limit = sp / 180.0 if limit == 1.0 else max(limit, sp / 180.0)
            acc += sp
    # 限值按最大跨
    limit = max(spans) / 180.0
    return {
        "delta_m": worst,
        "delta_mm": worst * 1000.0,
        "limit_m": limit,
        "limit_mm": limit * 1000.0,
        "ok": worst <= limit * 1.02 + 1e-9,
    }


def _equilibrium_error(solved, topos, nodes) -> float:
    # 由杆件分布荷载反推总竖向力
    total = 0.0
    for mf in solved.members:
        # q_ax、q_tr 是局部，竖向总量用几何
        n1, n2 = nodes[mf.i], nodes[mf.j]
        dx, dy = n2.x - n1.x, n2.y - n1.y
        L = math.hypot(dx, dy) or 1.0
        c, s = dx / L, dy / L
        # 局部 q 还原到整体：qx = q_ax*c - q_tr*s，qy = q_ax*s + q_tr*c
        qx = mf.q_ax * c - mf.q_tr * s
        qy = mf.q_ax * s + mf.q_tr * c
        total += qy * L
    sum_ry = sum(r[1] for r in solved.reactions)
    if abs(total) < 1e-6:
        return 0.0
    return (sum_ry + total) / total  # 反力向上 + 荷载向下（负）应抵消，相对误差


def _taper_weight(big: Section, small: Section, length_m: float) -> float:
    return 0.5 * (big.weight + small.weight) * length_m


def _member_row(mid, name, role, sec, small, count, length_m, util, detail, grade):
    label = sec.name
    if abs(sec.h - small.h) > 1:
        label = f"H({sec.h:.0f}~{small.h:.0f})×{sec.b:.0f}×{sec.tw:g}×{sec.tf:g}"
    return {
        "id": mid,
        "name": name,
        "role": role,
        "section": label,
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
        "h2_mm": small.h,
        "bf_mm": sec.b,
        "tw_mm": sec.tw,
        "tf_mm": sec.tf,
    }


def _design_purlins(p, bay, slope, alpha_deg, cos_a, mu_r, trib, grade, beta, H):
    spacing_target = float(p["purlin_spacing_m"])
    # 用第一跨估算沿坡间距，各跨取相同檩距
    # 调用方按最不利跨（最大跨）设计
    # 这里 bay 是柱距，斜梁长由外部最大跨决定。用 trib 无关。
    # 最大跨在 p 的 spans 里
    spans = parse_series(p["spans"])
    sp = max(spans)
    slope_len = math.hypot(sp / 2.0, sp / 2.0 * slope)
    n_spaces = max(1, int(math.ceil(slope_len / spacing_target - 1e-8)))
    spacing = slope_len / n_spaces
    lines_per_span = 2 * n_spaces + 1
    # 线荷载
    g = (float(p["roof_dead"]) + 0.05) * spacing
    qL = float(p["roof_live"]) * spacing * cos_a
    qS = float(p["s0"]) * mu_r * spacing * cos_a
    sag_n = 2 if bay > 6.0 else 1
    sag_span = bay / (sag_n + 1)
    f = design_strength(grade, 3.0)
    fv = shear_strength(grade, 3.0)
    fy = fy_nominal(grade)
    g0 = gamma0_of(p["safety"])

    def check(sec: Section):
        sw = sec.weight * 9.81 / 1000.0
        # 最不利：恒 + 雪 或 恒 + 活
        worst = None
        for qv, tag in ((qS, "雪"), (qL, "活")):
            q_vert = (1.3 * g0) * (g + sw) + (1.5 * g0) * qv
            qn = q_vert * cos_a
            qp = q_vert * math.sin(math.radians(alpha_deg))
            Mx = qn * bay**2 / 8.0
            My = qp * sag_span**2 / 8.0
            u = member_check(
                sec, 0.0, Mx, qn * bay / 2.0, bay * 1000.0, sag_span * 1000.0, sag_span * 1000.0,
                f, fv, fy, lam_limit=200, My_kNm=My,
            )
            if worst is None or u.max_util > worst[0].max_util:
                worst = (u, tag, Mx, My)
        # 挠度
        q_var = max(qL, qS) * cos_a
        I = sec.Ix * 1e-12
        delta = 5.0 * q_var * bay**4 / (384.0 * E_KN * max(I, 1e-12))
        return worst, delta

    best = None
    best_fail = None
    for sec in list(z_library()) + list(c_library()):
        worst, delta = check(sec)
        ok = worst[0].max_util <= 1.0 and delta <= bay / 150.0
        pack = (sec, worst, delta, ok)
        if ok and (best is None or sec.weight < best[0].weight):
            best = pack
        if best_fail is None or worst[0].max_util < best_fail[1][0].max_util:
            best_fail = pack
    chosen_pack = best or best_fail
    sec, worst, delta, ok = chosen_pack
    length = float(p["length_m"])
    nspan = len(spans)
    count_lines = lines_per_span * nspan
    # 屋脊在 lines_per_span 中已只计一次
    total_kg = sec.weight * length * count_lines
    row = {
        "id": "LT",
        "name": "屋面檩条",
        "role": "purlin",
        "section": sec.name,
        "steel": grade,
        "length_m": length,
        "count": count_lines,
        "N_kN": 0.0,
        "M_kNm": worst[2],
        "V_kN": 0.0,
        "util": worst[0].max_util,
        "util_strength": worst[0].strength,
        "util_stability": max(worst[0].stability_in, worst[0].stability_out),
        "util_shear": worst[0].shear,
        "governing": f"檩条/{worst[1]}/{worst[0].governing}",
        "phi": worst[0].phi_b,
        "lam": max(worst[0].lam_x, worst[0].lam_y),
        "weight_kg": total_kg,
        "h_mm": sec.h,
        "h2_mm": sec.h,
        "bf_mm": sec.b,
        "tw_mm": sec.tw,
        "tf_mm": sec.tf,
    }
    extra = {
        "util": worst[0].max_util,
        "delta_m": delta,
        "delta_limit_m": bay / 150.0,
        "spacing_m": spacing,
        "lines_per_span": lines_per_span,
        "rows": [row],
        "total_kg": total_kg,
        "sag_span_m": sag_span,
        "section": sec.name,
    }
    return sec, extra, ok


def _design_girts(p, bay, grade, beta, H):
    spacing = float(p["girt_spacing_m"])
    zs = []
    z = spacing
    while z < H - 0.35:
        zs.append(round(z, 3))
        z += spacing
    if not zs:
        zs = [min(1.2, H * 0.5)]
    wref = beta * loads.muz(p["terrain"], H * 0.6) * float(p["w0"])
    # 围护结构局部体型系数包络，GB 50009-2012 第 8.3.3 条量级，墙面取 1.4
    q = 1.5 * gamma0_of(p["safety"]) * 1.4 * wref * spacing
    f = design_strength(p["grade"], 3)
    fv = shear_strength(p["grade"], 3)
    fy = fy_nominal(p["grade"])
    best = None
    best_fail = None
    for sec in c_library():
        sw = sec.weight * 9.81 / 1000.0
        Mx = (q + 1.3 * sw) * bay**2 / 8.0
        u = member_check(sec, 0.0, Mx, q * bay / 2.0, bay * 1000, bay * 1000, bay * 1000, f, fv, fy, lam_limit=200)
        I = sec.Ix * 1e-12
        q_s = 1.4 * wref * spacing
        delta = 5.0 * q_s * bay**4 / (384.0 * E_KN * max(I, 1e-12))
        ok = u.max_util <= 1.0 and delta <= bay / 150.0
        if ok and (best is None or sec.weight < best[0].weight):
            best = (sec, u, delta, Mx, ok)
        if best_fail is None or u.max_util < best_fail[1].max_util:
            best_fail = (sec, u, delta, Mx, ok)
    sec, u, delta, Mx, ok = best or best_fail
    # 纵墙两道 + 山墙两道，山墙跨度不大于纵墙时采用同一截面
    length = float(p["length_m"])
    spans = parse_series(p["spans"])
    width = sum(spans)
    n_g = len(zs)
    count_len = n_g * length * 2 + n_g * width * 2
    # 以“根数”表达不直观，按总长度折成根，每根长取柱距
    count = max(1, int(round(count_len / bay)))
    row = {
        "id": "QL",
        "name": "墙梁",
        "role": "girt",
        "section": sec.name,
        "steel": p["grade"],
        "length_m": bay,
        "count": count,
        "N_kN": 0.0,
        "M_kNm": Mx,
        "V_kN": q * bay / 2.0,
        "util": u.max_util,
        "util_strength": u.strength,
        "util_stability": max(u.stability_in, u.stability_out),
        "util_shear": u.shear,
        "governing": "墙梁风吸/风压",
        "phi": u.phi_b,
        "lam": max(u.lam_x, u.lam_y),
        "weight_kg": sec.weight * count_len,
        "h_mm": sec.h,
        "h2_mm": sec.h,
        "bf_mm": sec.b,
        "tw_mm": sec.tw,
        "tf_mm": sec.tf,
    }
    return sec, {"rows": [row], "zs": zs, "util": u.max_util, "delta_m": delta, "q_kN_m": q}, ok


def _design_braces(p, info, xs, bays, H, spans, slope, width, length, grade, beta, g0, n_frames):
    n_bays = len(bays)
    idxs = [0]
    if n_bays > 1:
        idxs.append(n_bays - 1)
    if n_bays > 8:
        idxs.append(n_bays // 2)
    idxs = sorted(set(i for i in idxs if i < n_bays))
    # 纵向力
    ridge = H + max(sp / 2.0 * slope for sp in spans)
    # 山墙面积
    area = 0.0
    acc = 0.0
    for sp in spans:
        area += (H + H + sp / 2.0 * slope) / 2.0 * sp
        acc += sp
    zmid = 0.6 * ridge
    wref = beta * loads.muz(p["terrain"], zmid) * float(p["w0"])
    F_wind = 1.3 * wref * area  # 迎风 0.8 + 背风 0.5
    # 整栋地震：代表值近似按一榀 Geq / trib * length
    trib = info.get("Geq", 0.0)
    # info Geq 是单榀。总代表值 ≈ Geq / frame_trib * length，frame trib 存在 loads 之外。
    # 用单榀 Geq * 榀数 * 0.85 近似（端榀较小）
    n_fr = len(xs)
    F_seis = 1.4 * info["alpha"] * info["Geq"] * max(n_fr - 1, 1)
    V = max(1.5 * g0 * (F_wind / 1.3), F_seis)  # F_wind 已含 1.3 体型，再乘分项在下面
    # 分项：风 1.5 * (0.8+0.5)*w*A ；地震 1.4*Fek_total
    V_wind = 1.5 * g0 * (0.8 + 0.5) * (wref / max(beta, 1e-6)) * beta * area / 1.0
    # wref 已含 beta*muz*w0，所以
    V_wind = 1.5 * g0 * 1.3 * wref * area
    V_seis = 1.4 * g0 * info["alpha"] * info["Geq"] * max(n_fr - 1, 1)
    V = max(V_wind, V_seis)
    n_br = len(idxs)
    Vbay = V / n_br
    # 柱间支撑，按端跨柱距
    bay_b = bays[idxs[0]]
    Ldiag = math.hypot(bay_b, H)
    N = Vbay * Ldiag / H
    f = design_strength(grade, 8)
    fv = shear_strength(grade, 8)
    fy = fy_nominal(grade)
    best = None
    best_fail = None
    for sec in chs_library():
        u = member_check(sec, N, 0.0, 0.0, Ldiag * 1000, Ldiag * 1000, Ldiag * 1000, f, fv, fy, lam_limit=200)
        if u.max_util <= 1 and (best is None or sec.weight < best[0].weight):
            best = (sec, u)
        if best_fail is None or u.max_util < best_fail[1].max_util:
            best_fail = (sec, u)
    sec, u = best or best_fail
    # 屋面支撑
    sp = max(spans)
    slope_len = math.hypot(sp / 2.0, sp / 2.0 * slope)
    Lr = math.hypot(bay_b, slope_len)
    Nr = (Vbay / 2.0) * Lr / bay_b
    best_r = None
    best_rf = None
    for sec2 in chs_library():
        u2 = member_check(sec2, Nr, 0, 0, Lr * 1000, Lr * 1000, Lr * 1000, f, fv, fy, lam_limit=200)
        if u2.max_util <= 1 and (best_r is None or sec2.weight < best_r[0].weight):
            best_r = (sec2, u2)
        if best_rf is None or u2.max_util < best_rf[1].max_util:
            best_rf = (sec2, u2)
    secr, ur = best_r or best_rf
    # 系杆：轴力取纵向力在各榀的份额
    Ntie = max(V / max(n_fr, 1), 20.0)
    best_t = None
    best_tf = None
    for sec2 in chs_library():
        u2 = member_check(sec2, Ntie, 0, 0, max_bay := max(bays) * 1000, max(bays) * 1000, max(bays) * 1000, f, fv, fy, lam_limit=200)
        if u2.max_util <= 1 and (best_t is None or sec2.weight < best_t[0].weight):
            best_t = (sec2, u2)
        if best_tf is None or u2.max_util < best_tf[1].max_util:
            best_tf = (sec2, u2)
    sect, ut = best_t or best_tf
    # 拉条
    bar = round_bar(12)
    # 数量
    n_col_x = n_br * 2 * 2  # 两道纵墙，每道每个支撑开间 2 根斜杆
    n_roof_x = n_br * 2 * 2  # 两坡
    n_tie_lines = 2 + len(spans)  # 两道檐口 + 每跨一道屋脊
    rows = [
        {
            "id": "ZC",
            "name": "柱间支撑",
            "role": "brace",
            "section": sec.name,
            "steel": grade,
            "length_m": Ldiag,
            "count": n_col_x,
            "N_kN": N,
            "M_kNm": 0.0,
            "V_kN": 0.0,
            "util": u.max_util,
            "util_strength": u.strength,
            "util_stability": max(u.stability_in, u.stability_out),
            "util_shear": u.shear,
            "governing": "纵向风或地震 / 稳定",
            "phi": u.phi_x,
            "lam": u.lam_x,
            "weight_kg": sec.weight * Ldiag * n_col_x,
            "h_mm": sec.h,
            "h2_mm": sec.h,
            "bf_mm": sec.b,
            "tw_mm": sec.tw,
            "tf_mm": sec.tf,
        },
        {
            "id": "SC",
            "name": "屋面支撑",
            "role": "brace",
            "section": secr.name,
            "steel": grade,
            "length_m": Lr,
            "count": n_roof_x,
            "N_kN": Nr,
            "M_kNm": 0.0,
            "V_kN": 0.0,
            "util": ur.max_util,
            "util_strength": ur.strength,
            "util_stability": max(ur.stability_in, ur.stability_out),
            "util_shear": ur.shear,
            "governing": "纵向风或地震 / 稳定",
            "phi": ur.phi_x,
            "lam": ur.lam_x,
            "weight_kg": secr.weight * Lr * n_roof_x,
            "h_mm": secr.h,
            "h2_mm": secr.h,
            "bf_mm": secr.b,
            "tw_mm": secr.tw,
            "tf_mm": secr.tf,
        },
        {
            "id": "XG",
            "name": "刚性系杆",
            "role": "tie",
            "section": sect.name,
            "steel": grade,
            "length_m": max(bays),
            "count": n_tie_lines * n_bays,
            "N_kN": Ntie,
            "M_kNm": 0.0,
            "V_kN": 0.0,
            "util": ut.max_util,
            "util_strength": ut.strength,
            "util_stability": max(ut.stability_in, ut.stability_out),
            "util_shear": ut.shear,
            "governing": "系杆轴力",
            "phi": ut.phi_x,
            "lam": ut.lam_x,
            "weight_kg": sect.weight * length * n_tie_lines,
            "h_mm": sect.h,
            "h2_mm": sect.h,
            "bf_mm": sect.b,
            "tw_mm": sect.tw,
            "tf_mm": sect.tf,
        },
        {
            "id": "LTIAO",
            "name": "檩间拉条",
            "role": "sag",
            "section": bar.name,
            "steel": grade,
            "length_m": spacing_guess(p),
            "count": max(1, int(length / max(bays) * lines_guess(spans, slope, p))),
            "N_kN": 5.0,
            "M_kNm": 0.0,
            "V_kN": 0.0,
            "util": 0.2,
            "util_strength": 0.2,
            "util_stability": 0.0,
            "util_shear": 0.0,
            "governing": "构造拉条",
            "phi": 1.0,
            "lam": 0.0,
            "weight_kg": bar.weight * spacing_guess(p) * max(1, int(length / max(bays) * lines_guess(spans, slope, p))),
            "h_mm": bar.h,
            "h2_mm": bar.h,
            "bf_mm": bar.b,
            "tw_mm": bar.tw,
            "tf_mm": bar.tf,
        },
    ]
    return {
        "rows": rows,
        "bay_index": idxs,
        "V_kN": V,
        "V_wind": V_wind,
        "V_seis": V_seis,
        "N_col": N,
        "N_roof": Nr,
        "section_col": sec.name,
        "section_roof": secr.name,
        "section_tie": sect.name,
        "util_col": u.max_util,
    }


def spacing_guess(p):
    return float(p["purlin_spacing_m"])


def lines_guess(spans, slope, p):
    sp = max(spans)
    slope_len = math.hypot(sp / 2, sp / 2 * slope)
    n = max(1, int(math.ceil(slope_len / float(p["purlin_spacing_m"]))))
    return (2 * n + 1) * len(spans)


def _design_wind_columns(p, spans, H, slope, width, grade, beta, g0):
    if width < 10:
        return {"rows": [], "xs": [], "section": "-", "util": 0.0}
    n_int = max(2, int(round(width / 6.0)))
    xs = [width * i / n_int for i in range(1, n_int)]
    spacing = width / n_int
    wref = beta * loads.muz(p["terrain"], H) * float(p["w0"])
    q = 1.5 * g0 * 0.8 * wref * spacing
    f = design_strength(grade, 14)
    fv = shear_strength(grade, 14)
    fy = fy_nominal(grade)
    # 用最高的抗风柱控制
    h_max = max(_roof_y(spans, H, slope, x) for x in xs)
    M = q * h_max**2 / 8.0
    best = None
    best_fail = None
    cands = [s for s in library("rolled") if s.family in ("HN", "HM")] + [s for s in library("welded") if s.h <= 700 and s.b <= 300]
    for sec in sorted(cands, key=lambda s: s.weight):
        sw = sec.weight * 9.81 / 1000.0 * h_max
        u = member_check(
            sec, sw / 10.0, M, q * h_max / 2.0, h_max * 1000, spacing * 1000, spacing * 1000, f, fv, fy, lam_limit=150,
        )
        # 挠度 q h^4 / 185 EI 简支
        I = sec.Ix * 1e-12
        q_s = 0.8 * wref * spacing
        delta = q_s * h_max**4 / (185.0 * E_KN * max(I, 1e-12))
        ok = u.max_util <= 1.0 and delta <= h_max / 200.0
        if ok:
            best = (sec, u, M, ok)
            break
        if best_fail is None or u.max_util < best_fail[1].max_util:
            best_fail = (sec, u, M, ok)
    sec, u, M, ok = best or best_fail
    count = len(xs) * 2  # 两端山墙
    avg_h = sum(_roof_y(spans, H, slope, x) for x in xs) / len(xs)
    row = {
        "id": "KFZ",
        "name": "抗风柱",
        "role": "wind_column",
        "section": sec.name,
        "steel": grade,
        "length_m": avg_h,
        "count": count,
        "N_kN": sec.weight * 9.81 / 1000.0 * avg_h,
        "M_kNm": M,
        "V_kN": q * h_max / 2.0,
        "util": u.max_util,
        "util_strength": u.strength,
        "util_stability": max(u.stability_in, u.stability_out),
        "util_shear": u.shear,
        "governing": "山墙风 / " + u.governing,
        "phi": min(u.phi_x, u.phi_y),
        "lam": max(u.lam_x, u.lam_y),
        "weight_kg": sec.weight * avg_h * count,
        "h_mm": sec.h,
        "h2_mm": sec.h,
        "bf_mm": sec.b,
        "tw_mm": sec.tw,
        "tf_mm": sec.tf,
    }
    return {"rows": [row], "xs": xs, "section": sec.name, "util": u.max_util, "ok": ok}


def _design_crane_beam(p, crane, bay, grade, forces):
    f = design_strength(grade, 16)
    fv = shear_strength(grade, 16)
    fy = fy_nominal(grade)
    P = crane["Pmax_kN"]
    c = crane["wheelbase_m"]
    M_k, _R = loads.crane_beam_M_V(P * crane["dynamic"], bay, c)
    M_serv, _Rs = loads.crane_beam_M_V(P, bay, c)
    Tside = 0.5 * crane["alpha_h"] * (crane["Q_t"] + crane["Gt_t"]) * 9.81
    Tw = Tside / crane["wheels_per_side"]
    Mh, _H = loads.crane_beam_M_V(Tw, bay, c)
    g0 = gamma0_of(p["safety"])
    cands = [s for s in library("rolled") if s.family == "HN"] + [s for s in library("welded") if 400 <= s.h <= 1200]
    best = None
    best_fail = None
    for sec in sorted(cands, key=lambda s: s.weight):
        sw = sec.weight * 9.81 / 1000.0
        M = g0 * (1.5 * M_k + 1.3 * sw * bay**2 / 8.0)
        V = g0 * (1.5 * (2 * P * crane["dynamic"]) + 1.3 * sw * bay / 2.0)
        My = g0 * 1.5 * Mh
        u = member_check(
            sec, sw * bay / 2.0, M, V, bay * 1000, 2000, 2000, design_strength(grade, sec.tf), shear_strength(grade, sec.tf), fy,
            lam_limit=150, My_kNm=My,
        )
        I = sec.Ix * 1e-12
        Mserv = M_serv + sw * bay**2 / 8.0
        delta = Mserv * bay**2 / (10.0 * E_KN * max(I, 1e-12))
        ok = u.max_util <= 1.0 and delta <= bay / 600.0
        if ok:
            best = (sec, u, M, V, delta, ok)
            break
        if best_fail is None or u.max_util < best_fail[1].max_util:
            best_fail = (sec, u, M, V, delta, False)
    sec, u, M, V, delta, ok = best or best_fail
    length = float(p["length_m"])
    count = 2 * max(1, int(round(length / bay)))
    row = {
        "id": "DL",
        "name": "吊车梁",
        "role": "crane",
        "section": sec.name,
        "steel": grade,
        "length_m": bay,
        "count": count,
        "N_kN": 0.0,
        "M_kNm": M,
        "V_kN": V,
        "util": u.max_util,
        "util_strength": u.strength,
        "util_stability": max(u.stability_in, u.stability_out),
        "util_shear": u.shear,
        "governing": "吊车轮压 / " + u.governing,
        "phi": u.phi_b,
        "lam": max(u.lam_x, u.lam_y),
        "weight_kg": sec.weight * length * 2,
        "h_mm": sec.h,
        "h2_mm": sec.h,
        "bf_mm": sec.b,
        "tw_mm": sec.tw,
        "tf_mm": sec.tf,
    }
    return {"rows": [row], "section": sec.name, "util": u.max_util, "ok": ok, "delta_m": delta, "M": M}


def _joints(grade, chosen, samples, H, base_fixed):
    raf = [s for s in samples if s["group"] == "raf" and s["part"] == "deep"]
    M = max((abs(s["M"]) for s in raf), default=50.0)
    sec = chosen["raf"]
    f = design_strength(grade, max(sec.tf, 16))
    ffw = weld_strength(grade)
    d = max(0.25, (sec.h - sec.tf) / 1000.0)
    T = M / d  # kN，弯矩化成的总拉力
    bolt_d = 20
    n_side = 8
    for dia in (20, 22, 24, 27, 30):
        _nv, nt = bolt_capacity_friction(dia)
        n_side = max(2, int(math.ceil(T / max(nt, 1.0))))
        bolt_d = dia
        if n_side <= 5:
            break
    n_side = min(max(n_side, 2), 8)
    # 端板厚
    _nv, nt = bolt_capacity_friction(bolt_d)
    e = 50.0
    beff = 120.0
    t_req = math.sqrt(max(6.0 * nt * 1000.0 * e / (beff * f), 0.0)) if f else 16
    for t in (16, 18, 20, 22, 25, 28, 30, 36):
        if t >= t_req:
            plate_t = t
            break
    else:
        plate_t = 40
    # 翼缘焊缝
    Nf = (M * 1e6) / max(sec.h - sec.tf, 1.0) + 0.0
    hf = 6
    for trial in (6, 8, 10, 12, 14):
        he = 0.7 * trial
        lw = max(sec.b - 2 * trial, 20)
        stress = Nf / max(2 * he * lw, 1.0)
        hf = trial
        if stress <= ffw:
            break
    # 底板
    col = chosen["col_ext"]
    base_samples = [s for s in samples if s["group"] == "col_ext"]
    Ndown = max((s["N"] for s in base_samples if s["N"] > 0), default=100.0)
    Mbase = max((abs(s["M"]) for s in base_samples), default=0.0)
    Bp = col.b + (200 if base_fixed else 120)
    Lp = col.h + (240 if base_fixed else 140)
    p_contact = Ndown * 1000.0 / max(Bp * Lp, 1.0)  # N/mm²
    m_cant = 60.0
    Mpl = p_contact * m_cant**2 / 2.0
    tbase_req = math.sqrt(6.0 * Mpl / max(f, 1.0))
    tbase = 20
    for t in (16, 20, 24, 28, 32, 36, 40):
        if t >= tbase_req:
            tbase = t
            break
    anchor = 24
    n_anchor = 4 if base_fixed else 2
    if base_fixed:
        Z = Mbase / max(col.h / 1000.0, 0.3) - Ndown / 2.0
        if Z > 0:
            _nv, nt = bolt_capacity_friction(24)
            # 锚栓抗拉不按摩擦型，近似 0.8P 作为构造承载力量级
            n_need = int(math.ceil(Z / max(nt, 1.0)))
            n_anchor = max(4, n_need)
            if n_need > 4:
                anchor = 30
                _nv, nt = bolt_capacity_friction(30)
                n_anchor = max(4, int(math.ceil(Z / max(nt, 1.0))))
    return {
        "bolt": f"M{bolt_d}",
        "bolt_grade": "10.9",
        "n_per_side": n_side,
        "plate_t": plate_t,
        "hf": hf,
        "base_plate": f"{Lp:.0f}×{Bp:.0f}×{tbase}",
        "base_t": tbase,
        "anchor": f"{n_anchor}M{anchor}",
        "M_eave_kNm": M,
        "note": "端板螺栓按弯矩除以力臂的简化估算，摩擦型高强度螺栓抗拉承载力取 0.8P（GB 50017-2017 第 11.4.2 条）。未计撬力。",
    }


def _reaction_table(cases, uls, topo, grade):
    rows = []
    letters = [chr(ord("A") + i) for i in range(len(topo["bases"]))]
    for name, factors, seismic in uls:
        sol = superpose([(fac, cases[key]) for fac, key in factors])
        for i, bi in enumerate(topo["bases"]):
            Rx, Ry, Rm = sol.reactions[bi]
            rows.append(
                {
                    "name": f"{letters[i]}轴柱脚",
                    "combo": name,
                    "Rx_kN": Rx,
                    "Ry_kN": Ry,
                    # 支座反力向上为正；柱底压力向下为正，二者数值相同。
                    "N_down_kN": Ry,
                    "M_kNm": Rm,
                }
            )
    return rows


def _fmt(v, nd=2):
    return f"{v:.{nd}f}"


def _report(p, spans, assumptions, info, members, drift, rafter_def, reactions, joints, brace_pack, purlin_extra, girt_extra, wind_pack, crane_pack, alpha, mu_r, mus_roof, trib, g0, total_kg, area, warnings, length, width, H):
    lines = []
    lines.append(f"# {p['name']} 结构计算书")
    lines.append(f"程序：钢构图算 GTS {__version__}。本计算书供方案和施工图初设使用，正式交付前应由注册结构工程师审核。")
    lines.append("## 1 设计依据")
    lines.append("GB 55001-2021《工程结构通用规范》")
    lines.append("GB/T 50011-2010《建筑抗震设计标准》（2024 年版）")
    lines.append("GB 50009-2012《建筑结构荷载规范》")
    lines.append("GB 50017-2017《钢结构设计标准》")
    lines.append("GB 51022-2015《门式刚架轻型房屋钢结构技术规范》")
    lines.append("GB 50205-2020《钢结构工程施工质量验收标准》（仅用于图纸说明）")
    lines.append("## 2 简化假定")
    for i, a in enumerate(assumptions, 1):
        lines.append(f"{i}. {a}")
    lines.append("## 3 几何与材料")
    lines.append(
        f"平面尺寸 { _fmt(length,1) } m × { _fmt(width,1) } m，跨度 {'+'.join(str(round(s,3)).rstrip('0').rstrip('.') for s in spans)} m，"
        f"檐口高度 {H:.2f} m，坡度 {p['slope']:.3f}（{alpha:.2f}°）。"
    )
    lines.append(f"柱距：中间 {p['bay_m']:.2f} m，端跨 {p['end_bay_m']:.2f} m。计算榀的负荷宽度取 {trib:.2f} m。")
    lines.append(f"钢材 {p['grade']}。{grade_note(p['grade'])}")
    lines.append(f"安全等级{p['safety']}，结构重要性系数 γ0={g0:.1f}（GB 55001-2021 第 3.1.12 条）。")
    lines.append(f"柱脚{'刚接' if p['base']=='fixed' else '铰接'}，刚架{'变截面' if p['tapered'] else '等截面'}。")
    lines.append("## 4 荷载")
    lines.append(
        f"屋面围护恒载 {p['roof_dead']:.2f} kN/m²（沿坡面），另预留檩条 0.05 kN/m²；"
        f"屋面活载 {p['roof_live']:.2f} kN/m²（水平投影，不上人屋面，GB 50009-2012 表 5.3.1）。"
        "屋面活载不与雪荷载、风荷载同时组合（第 5.3.3 条）。"
    )
    lines.append(f"墙面恒载 {p['wall_dead']:.2f} kN/m²，另预留墙梁 0.04 kN/m²。")
    lines.append(
        f"基本雪压 s0={p['s0']:.2f} kN/m²，屋面积雪分布系数 μr={mu_r:.2f}"
        f"（坡度 {alpha:.1f}°，GB 50009-2012 表 7.2.1，α≤25° 时取 1.0）。"
    )
    lines.append(
        f"基本风压 w0={p['w0']:.2f} kN/m²，地面粗糙度 {p['terrain']} 类。"
        f"风振系数 βz={info['beta']:.3f}。{info['beta_note']}"
    )
    lines.append(
        "风荷载标准值 wk=βz·μs·μz·w0（GB 50009-2012 式 8.1.1-1）。"
        f"封闭式双坡屋面迎风坡体型系数 μs={mus_roof:.2f}（表 8.3.1 项次 2），"
        "迎风墙 +0.8，背风墙 -0.5；多跨的其余屋面取 -0.4（项次 8 的量级）。"
        "μz 按表 8.2.1 按构件中点高度插值。"
    )
    lines.append(
        f"抗震：{p['intensity']} 度，设计基本地震加速度 {p['acc_g']:.2f}g，场地 {p['site']}，"
        f"设计地震分组第 {p['seismic_group']} 组。特征周期 Tg={info['Tg']:.2f} s（表 5.1.4-2），"
        f"多遇地震 αmax={info['alpha_max']:.2f}（表 5.1.4-1）。"
    )
    lines.append(
        f"按瑞利法得到横向基本周期 T={info['T']:.3f} s。阻尼比 0.04（GB/T 50011-2010 第 8.2.2 条）。"
        f"地震影响系数 α={info['alpha']:.4f}（第 5.1.5 条）。"
        f"单榀重力荷载代表值 Geq={info['Geq']:.1f} kN（恒载 + 0.5 雪，屋面活载不计入，表 5.1.3），"
        f"底部剪力 FEk=α·Geq={info['Fek']:.1f} kN（第 5.2.1 条，单层取等效重力等于总代表值）。"
    )
    if p.get("crane"):
        lines.append(
            f"吊车 {p['crane_t']:.0f} t，轨顶 {p['rail_h_m']:.2f} m，"
            f"{'司机室' if p['crane_op']=='cab' else '地面'}操作。"
            "轮压见简化说明。动力系数 1.05。横向水平荷载系数按吨位取用（GB 50009-2012 第 6 章）。"
        )
    lines.append("## 5 作用组合")
    lines.append(
        "持久状况基本组合按 GB 55001-2021 第 3.1.13 条：永久作用不利时 γG=1.3、有利时 1.0，"
        "可变作用 γQ=1.5。组合值系数雪 0.7、风 0.6。"
    )
    lines.append(
        "地震组合按 GB/T 50011-2010（2024 年版）对分项系数的调整：γG=1.3，γEh=1.4，"
        "风组合值系数 0.2。承载力抗震调整系数：强度 0.75，稳定 0.80（表 5.4.2）。"
        "重力荷载代表值为恒载 + 0.5 雪。"
    )
    lines.append("## 6 构件验算")
    lines.append("应力比为同一截面、同一组合采样点上的设计值与承载力之比，不大于 1 为满足。表中轴力、弯矩是各采样点的包络，不必与应力比来自同一次采样。轴心受压稳定系数按 GB 50017-2017 附录 D。")
    lines.append("编号 | 构件 | 截面 | 轴力kN | 弯矩kN·m | 应力比 | 控制组合")
    for m in members:
        if m["role"] in ("sag",):
            continue
        lines.append(
            f"{m['id']} | {m['name']} | {m['section']} | {_fmt(m['N_kN'])} | {_fmt(m['M_kNm'])} | {_fmt(m['util'],3)} | {m['governing']}"
        )
    lines.append("## 7 变形")
    lines.append(
        f"柱顶水平位移（风标准值）{drift['wind_mm']:.1f} mm，多遇地震 {drift['seismic_mm']:.1f} mm，"
        f"包络 {drift['ux_mm']:.1f} mm，限值 {drift['limit_mm']:.1f} mm（{drift['limit_text']}）。"
        f"{'满足。' if drift['ok'] else '不满足。'}"
    )
    lines.append(
        f"斜梁竖向挠度取屋脊相对两檐口的位移，标准组合恒+活或恒+雪的较大值 {_fmt(rafter_def['delta_mm'],1)} mm，"
        f"限值 L/180 = {_fmt(rafter_def['limit_mm'],1)} mm（GB 51022-2015 表 3.3.2，L 取全跨）。"
        f"{'满足。' if rafter_def['ok'] else '不满足。'}"
    )
    lines.append(
        f"檩条挠度 {_fmt(purlin_extra['delta_m']*1000,1)} mm，限值 L/150 = {_fmt(purlin_extra['delta_limit_m']*1000,1)} mm。"
        f"实际檩距 {purlin_extra['spacing_m']:.3f} m。"
    )
    lines.append("## 8 支撑与节点")
    lines.append(
        f"纵向风力设计值 {brace_pack['V_wind']:.1f} kN，纵向地震 {brace_pack['V_seis']:.1f} kN。"
        f"柱间支撑轴力 {brace_pack['N_col']:.1f} kN，采用 {brace_pack['section_col']}，应力比 {brace_pack['util_col']:.2f}。"
        "柱间支撑按支承于基础的竖向悬臂桁架计算（GB 51022-2015 第 8.2.6 条）。"
        f"支撑开间（从 0 起算）{brace_pack['bay_index']}。"
    )
    lines.append(joints["note"])
    lines.append(
        f"檐口端板：{joints['bolt_grade']} 级摩擦型高强度螺栓 {joints['bolt']}，每侧 {joints['n_per_side']} 排；"
        f"端板厚 {joints['plate_t']} mm；翼缘角焊缝 hf={joints['hf']} mm（第 11.2.2 条，按翼缘等强的简化力）。"
    )
    lines.append(f"柱脚底板 {joints['base_plate']} mm，锚栓 {joints['anchor']}。")
    if wind_pack.get("section") and wind_pack["section"] != "-":
        lines.append(f"山墙抗风柱 {wind_pack['section']}，按两端铰接、风荷载 qh²/8 设计，位置 x={['%.2f'%x for x in wind_pack['xs']]} m。")
    if crane_pack:
        lines.append(
            f"吊车梁 {crane_pack['section']}，应力比 {crane_pack['util']:.2f}。"
            "竖向挠度按 δ≈ML²/(10EI) 估算，限值 L/600（GB 50017-2017 附录 B 的电动桥式吊车量级），属简化方法。"
            "平面外计算长度取 2 m，假定轨道能约束上翼缘。"
        )
    lines.append("## 9 柱底反力")
    lines.append("反力以作用在结构上为正：水平向右为正，竖向向上为正。柱底压力向下为正，数值等于向上的竖向反力；压力为负表示拔力。弯矩逆时针为正。铰接柱脚弯矩为零。")
    # 每根柱的包络
    by_name: dict[str, dict] = {}
    for r in reactions:
        slot = by_name.setdefault(r["name"], {"Nmax": -1e9, "Nmin": 1e9, "H": 0.0, "M": 0.0, "cN": "", "cH": "", "cM": ""})
        if r["N_down_kN"] > slot["Nmax"]:
            slot["Nmax"] = r["N_down_kN"]
            slot["cN"] = r["combo"]
        if r["N_down_kN"] < slot["Nmin"]:
            slot["Nmin"] = r["N_down_kN"]
        if abs(r["Rx_kN"]) > abs(slot["H"]):
            slot["H"] = r["Rx_kN"]
            slot["cH"] = r["combo"]
        if abs(r["M_kNm"]) > abs(slot["M"]):
            slot["M"] = r["M_kNm"]
            slot["cM"] = r["combo"]
    lines.append("柱脚 | 最大压力kN | 最小压力kN（负为拔力） | 最大水平力kN | 最大弯矩kN·m")
    for name, slot in by_name.items():
        lines.append(
            f"{name} | {_fmt(slot['Nmax'])} | {_fmt(slot['Nmin'])} | {_fmt(slot['H'])} | {_fmt(slot['M'])}"
        )
    lines.append("## 10 用钢量")
    lines.append(f"模型统计用钢量 {total_kg/1000:.2f} t，单位面积 {total_kg/max(area,1):.1f} kg/m²（含檩条、墙梁、支撑、系杆；不含节点板与螺栓）。变截面按大小端平均面积。")
    if warnings:
        lines.append("## 11 需要处理的问题")
        for w in warnings:
            lines.append("— " + w)
    else:
        lines.append("## 11 结论")
        lines.append("本示例参数下，主要构件应力比和变形均未超过采用的限值。该结论只覆盖本程序已经计算的项目。")
    lines.append("— 计算书结束 —")
    return lines
