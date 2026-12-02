"""平面梁柱有限元，直接刚度法。

单位：kN、m、rad。整体坐标 x 向右、y 向上，弯矩以逆时针为正。
分布荷载为沿杆长的整体坐标分量 (qx, qy)，kN/m。

杆端力约定（局部坐标，x 从 i 指向 j，y 为 x 逆时针转 90°）：
q_on_element 为节点作用在杆件上的力。
i 端轴向分量以压为正的轴力 N(x) = q0 + q_ax * x。
弯矩采样公式与简支梁跨中 ql²/8、固端梁端部 ql²/12 一致，
使正弯矩对应水平梁的下侧受拉。
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np


class SingularError(ValueError):
    pass


@dataclass
class Node:
    x: float
    y: float


@dataclass
class Member:
    i: int
    j: int
    E: float
    A: float
    I: float
    qx: float = 0.0
    qy: float = 0.0
    truss: bool = False
    group: str = ""
    tag: str = ""


@dataclass
class Model:
    nodes: list[Node]
    members: list[Member]
    restraints: list[tuple[bool, bool, bool]]
    loads: list[tuple[float, float, float]]


@dataclass
class MemberForce:
    index: int
    group: str
    tag: str
    i: int
    j: int
    L: float
    q_on_element: tuple[float, float, float, float, float, float]
    q_tr: float
    q_ax: float


@dataclass
class SolvedCase:
    displacements: list[tuple[float, float, float]]
    reactions: list[tuple[float, float, float]]
    members: list[MemberForce]


def _solve_linear(K: list[list[float]], F: list[float]) -> list[float]:
    try:
        sol = np.linalg.solve(np.asarray(K, dtype=float), np.asarray(F, dtype=float))
    except np.linalg.LinAlgError as exc:
        raise SingularError("结构刚度矩阵奇异：几何可变或约束不足") from exc
    return [float(v) for v in sol]


def solve(model: Model) -> SolvedCase:
    nodes = model.nodes
    nm = len(nodes)
    if len(model.restraints) != nm or len(model.loads) != nm:
        raise ValueError("节点、约束与节点荷载数量不一致")
    free: list[tuple[int, int]] = []
    for i in range(nm):
        for k in range(3):
            if not model.restraints[i][k]:
                free.append((i, k))
    if not free:
        raise SingularError("没有自由自由度")
    n = len(free)
    idx = {dof: c for c, dof in enumerate(free)}
    K = [[0.0] * n for _ in range(n)]
    F = [0.0] * n

    def add_K(a, b, val: float) -> None:
        ia = idx.get(a)
        ib = idx.get(b)
        if ia is not None and ib is not None:
            K[ia][ib] += val

    def add_F(a, val: float) -> None:
        ia = idx.get(a)
        if ia is not None:
            F[ia] += val

    for ni, (fx, fy, mz) in enumerate(model.loads):
        add_F((ni, 0), fx)
        add_F((ni, 1), fy)
        add_F((ni, 2), mz)

    prepared = []
    for ei, m in enumerate(model.members):
        ni, nj = nodes[m.i], nodes[m.j]
        dx = nj.x - ni.x
        dy = nj.y - ni.y
        L = math.hypot(dx, dy)
        if L < 1e-9:
            raise ValueError("存在零长度杆件")
        c = dx / L
        s = dy / L
        q_ax = m.qx * c + m.qy * s
        q_tr = m.qx * (-s) + m.qy * c
        EA_L = m.E * m.A / L
        truss = m.truss or m.I <= 0.0
        k = [[0.0] * 6 for _ in range(6)]
        k[0][0] = EA_L
        k[0][3] = -EA_L
        k[3][0] = -EA_L
        k[3][3] = EA_L
        if truss:
            fe = [q_ax * L / 2, 0.0, 0.0, q_ax * L / 2, 0.0, 0.0]
        else:
            EI = m.E * m.I
            a = 12.0 * EI / L**3
            b = 6.0 * EI / L**2
            cc = 4.0 * EI / L
            d = 2.0 * EI / L
            k[1][1] = a
            k[1][2] = b
            k[1][4] = -a
            k[1][5] = b
            k[2][1] = b
            k[2][2] = cc
            k[2][4] = -b
            k[2][5] = d
            k[4][1] = -a
            k[4][2] = -b
            k[4][4] = a
            k[4][5] = -b
            k[5][1] = b
            k[5][2] = d
            k[5][4] = -b
            k[5][5] = cc
            # 一致节点荷载：∫ N_i q ds。与三次形函数配套时，
            # 横向荷载 q_tr（局部 +y）的固端等效力矩为 ±q_tr L²/12。
            fe = [
                q_ax * L / 2.0,
                q_tr * L / 2.0,
                q_tr * L**2 / 12.0,
                q_ax * L / 2.0,
                q_tr * L / 2.0,
                -q_tr * L**2 / 12.0,
            ]
        T = [
            [c, s, 0.0, 0.0, 0.0, 0.0],
            [-s, c, 0.0, 0.0, 0.0, 0.0],
            [0.0, 0.0, 1.0, 0.0, 0.0, 0.0],
            [0.0, 0.0, 0.0, c, s, 0.0],
            [0.0, 0.0, 0.0, -s, c, 0.0],
            [0.0, 0.0, 0.0, 0.0, 0.0, 1.0],
        ]
        kT = [[sum(k[r][p] * T[p][col] for p in range(6)) for col in range(6)] for r in range(6)]
        Kg = [[sum(T[p][r] * kT[p][col] for p in range(6)) for col in range(6)] for r in range(6)]
        Feq = [sum(T[p][r] * fe[p] for p in range(6)) for r in range(6)]
        dofs = [(m.i, 0), (m.i, 1), (m.i, 2), (m.j, 0), (m.j, 1), (m.j, 2)]
        for a_i in range(6):
            add_F(dofs[a_i], Feq[a_i])
            for b_i in range(6):
                add_K(dofs[a_i], dofs[b_i], Kg[a_i][b_i])
        prepared.append((ei, m, L, T, k, fe, q_tr, q_ax, dofs))

    u_free = _solve_linear(K, F)
    disp = [[0.0, 0.0, 0.0] for _ in range(nm)]
    for (node, comp), val in zip(free, u_free):
        disp[node][comp] = val

    f_elem = [[0.0, 0.0, 0.0] for _ in range(nm)]
    member_forces: list[MemberForce] = []
    for ei, m, L, T, k, fe, q_tr, q_ax, dofs in prepared:
        ug = [disp[node][comp] for node, comp in dofs]
        ul = [sum(T[r][col] * ug[col] for col in range(6)) for r in range(6)]
        kul = [sum(k[r][c] * ul[c] for c in range(6)) for r in range(6)]
        # 节点作用于杆件的局部力
        q_on = tuple(kul[r] - fe[r] for r in range(6))
        f_on_node = [fe[r] - kul[r] for r in range(6)]
        f_glob = [sum(T[p][r] * f_on_node[p] for p in range(6)) for r in range(6)]
        for a_i, (node, comp) in enumerate(dofs):
            f_elem[node][comp] += f_glob[a_i]
        member_forces.append(
            MemberForce(
                index=ei,
                group=m.group,
                tag=m.tag,
                i=m.i,
                j=m.j,
                L=L,
                q_on_element=q_on,  # type: ignore[arg-type]
                q_tr=q_tr,
                q_ax=q_ax,
            )
        )

    reactions = []
    for i in range(nm):
        fx, fy, mz = model.loads[i]
        reactions.append((-f_elem[i][0] - fx, -f_elem[i][1] - fy, -f_elem[i][2] - mz))
    displacements = [(disp[i][0], disp[i][1], disp[i][2]) for i in range(nm)]
    return SolvedCase(displacements, reactions, member_forces)


def superpose(parts: list[tuple[float, SolvedCase]]) -> SolvedCase:
    if not parts:
        raise ValueError("没有可叠加的工况")
    base = parts[0][1]
    nm = len(base.displacements)
    ne = len(base.members)
    disp = [(0.0, 0.0, 0.0) for _ in range(nm)]
    reac = [(0.0, 0.0, 0.0) for _ in range(nm)]
    acc_q = [[0.0] * 6 for _ in range(ne)]
    acc_tr = [0.0] * ne
    acc_ax = [0.0] * ne
    for factor, case in parts:
        if len(case.displacements) != nm or len(case.members) != ne:
            raise ValueError("工况自由度不一致，不能叠加")
        for i in range(nm):
            disp[i] = tuple(disp[i][k] + factor * case.displacements[i][k] for k in range(3))  # type: ignore[assignment]
            reac[i] = tuple(reac[i][k] + factor * case.reactions[i][k] for k in range(3))  # type: ignore[assignment]
        for e in range(ne):
            q = case.members[e].q_on_element
            for k in range(6):
                acc_q[e][k] += factor * q[k]
            acc_tr[e] += factor * case.members[e].q_tr
            acc_ax[e] += factor * case.members[e].q_ax
    members = []
    for e, src in enumerate(base.members):
        members.append(
            MemberForce(
                index=src.index,
                group=src.group,
                tag=src.tag,
                i=src.i,
                j=src.j,
                L=src.L,
                q_on_element=tuple(acc_q[e]),  # type: ignore[arg-type]
                q_tr=acc_tr[e],
                q_ax=acc_ax[e],
            )
        )
    return SolvedCase(disp, reac, members)


def sample_forces(mf: MemberForce, n: int = 11) -> list[tuple[float, float, float]]:
    """沿杆长采样 (N, M, V)。N 以受压为正（kN），M 以水平梁下侧受拉为正（kN·m）。"""
    q = mf.q_on_element
    N0 = q[0]
    S0 = q[1]
    M0 = q[2]
    xs = [i * mf.L / (n - 1) for i in range(n)]
    if abs(mf.q_tr) > 1e-12:
        x_star = -S0 / mf.q_tr
        if 0.0 < x_star < mf.L:
            xs.append(x_star)
    out = []
    for x in xs:
        N = N0 + mf.q_ax * x
        # 对左段关于切面取矩，并令下侧受拉为正，与简支梁跨中 +ql²/8 一致。
        M = -M0 + S0 * x + mf.q_tr * x * x / 2.0
        V = S0 + mf.q_tr * x
        out.append((N, M, V))
    return out


def peak_forces(mf: MemberForce) -> tuple[float, float, float, float]:
    """返回 (最大压力, 最大拉力, 最大绝对弯矩, 最大绝对剪力)。拉力为正值。"""
    samples = sample_forces(mf)
    n_comp = max(s[0] for s in samples)
    n_ten = max(-s[0] for s in samples)
    m_abs = max(abs(s[1]) for s in samples)
    v_abs = max(abs(s[2]) for s in samples)
    return max(n_comp, 0.0), max(n_ten, 0.0), m_abs, v_abs
