"""有限元与稳定系数的基准。"""

import math
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from ganggou.checks import phi_axial
from ganggou.fem import Member, Model, Node, peak_forces, sample_forces, solve
from ganggou.materials import E_MPA


def _E_kNm2():
    # 2.06e5 N/mm² = 2.06e8 kN/m²
    return E_MPA * 1000.0


def test_phi_matches_table():
    # GB 50017-2017 表 D.0.2，Q235，b 类，表列值由 D.0.5 生成
    assert phi_axial(60, 235, "b") == pytest_approx(0.807, 0.003)
    assert phi_axial(80, 235, "b") == pytest_approx(0.688, 0.003)
    assert phi_axial(100, 235, "b") == pytest_approx(0.555, 0.003)
    assert phi_axial(120, 235, "b") == pytest_approx(0.437, 0.004)
    # a 类应高于 b 类
    assert phi_axial(100, 235, "a") > phi_axial(100, 235, "b")
    assert phi_axial(100, 235, "c") < phi_axial(100, 235, "b")


def pytest_approx(val, tol):
    class _A:
        def __eq__(self, other):
            return abs(other - val) <= tol

        def __repr__(self):
            return f"approx {val} ± {tol}"

    return _A()


def test_simply_supported_beam():
    L = 6.0
    q = 10.0  # kN/m 向下
    I = 2.0e-4  # m4
    A = 0.02
    E = _E_kNm2()
    nodes = [Node(0, 0), Node(L / 2, 0), Node(L, 0)]
    members = [
        Member(0, 1, E, A, I, qy=-q, group="b"),
        Member(1, 2, E, A, I, qy=-q, group="b"),
    ]
    restraints = [(True, True, False), (False, False, False), (False, True, False)]
    loads = [(0, 0, 0), (0, 0, 0), (0, 0, 0)]
    sol = solve(Model(nodes, members, restraints, loads))
    # 跨中挠度 5qL^4/384EI
    EI = E * I
    delta = 5 * q * L**4 / (384 * EI)
    assert sol.displacements[1][1] == pytest_approx(-delta, delta * 0.02)
    # 支座反力各 qL/2 向上
    assert sol.reactions[0][1] == pytest_approx(q * L / 2, 0.05)
    assert sol.reactions[2][1] == pytest_approx(q * L / 2, 0.05)
    # 水平反力之和约 0，竖向反力之和等于总荷载
    assert abs(sol.reactions[0][0] + sol.reactions[1][0] + sol.reactions[2][0]) < 1e-6
    assert sol.reactions[0][1] + sol.reactions[1][1] + sol.reactions[2][1] == pytest_approx(q * L, 0.05)
    # 跨中弯矩。两段杆在跨中节点的弯矩应连续且接近 0（铰接节点无外力矩），
    # 杆内最大弯矩应接近 qL^2/8 的一半？每段是 L/2，荷载 q，
    # 整根梁跨中弯矩 qL^2/8 出现在中点，即两段杆的端部。
    m_target = q * L**2 / 8
    mids = []
    for mf in sol.members:
        _nc, _nt, mabs, _v = peak_forces(mf)
        mids.append(mabs)
        samples = sample_forces(mf)
        # 简支梁弯矩不应出现很大的负值
        assert min(s[1] for s in samples) > -1.0
    assert max(mids) == pytest_approx(m_target, m_target * 0.03)


def test_cantilever_point_load():
    L = 4.0
    P = 20.0
    I = 1.5e-4
    A = 0.02
    E = _E_kNm2()
    nodes = [Node(0, 0), Node(L, 0)]
    members = [Member(0, 1, E, A, I)]
    restraints = [(True, True, True), (False, False, False)]
    loads = [(0, 0, 0), (0, -P, 0)]
    sol = solve(Model(nodes, members, restraints, loads))
    EI = E * I
    delta = P * L**3 / (3 * EI)
    theta = P * L**2 / (2 * EI)
    assert sol.displacements[1][1] == pytest_approx(-delta, delta * 0.01)
    assert sol.displacements[1][2] == pytest_approx(-theta, theta * 0.01)
    # 支座竖向反力向上。端部向下的力对固定端之矩为顺时针（负），
    # 故支座反力矩为逆时针正值 +P·L。
    assert sol.reactions[0][1] == pytest_approx(P, 0.05)
    assert sol.reactions[0][2] == pytest_approx(P * L, 0.05)
    _nc, _nt, mabs, _v = peak_forces(sol.members[0])
    assert mabs == pytest_approx(P * L, 0.05)


def test_portal_gravity_equilibrium():
    """对称门架在竖向均布荷载下，水平反力平衡，竖向反力等于总荷载。"""
    span = 24.0
    H = 8.0
    q = 6.0  # kN/m 沿斜梁的竖向分量，这里直接加在水平投影上：用斜梁实际长度
    E = _E_kNm2()
    I = 8e-4
    A = 0.02
    ridge_h = H + span / 2 * 0.1
    nodes = [Node(0, 0), Node(0, H), Node(span / 2, ridge_h), Node(span, H), Node(span, 0)]
    # 斜梁上的竖向均布（整体 y）按水平投影 q_horiz 换算到沿斜长：
    # 这里直接令 qy = -q_surface，q_surface 为沿杆长的竖向荷载
    q_along = 8.0
    members = [
        Member(0, 1, E, A, I, group="col"),
        Member(1, 2, E, A, I, qy=-q_along, group="raf"),
        Member(2, 3, E, A, I, qy=-q_along, group="raf"),
        Member(3, 4, E, A, I, group="col"),
    ]
    # 柱脚刚接
    restraints = [
        (True, True, True),
        (False, False, False),
        (False, False, False),
        (False, False, False),
        (True, True, True),
    ]
    loads = [(0, 0, 0)] * 5
    sol = solve(Model(nodes, members, restraints, loads))
    Lraf = math.hypot(span / 2, ridge_h - H)
    total_v = 2 * q_along * Lraf
    sum_ry = sum(r[1] for r in sol.reactions)
    sum_rx = sum(r[0] for r in sol.reactions)
    assert sum_ry == pytest_approx(total_v, total_v * 0.01)
    assert abs(sum_rx) < 0.05
    # 对称，两柱脚竖向接近
    assert sol.reactions[0][1] == pytest_approx(sol.reactions[4][1], 0.2)
    # 屋脊向下
    assert sol.displacements[2][1] < -1e-6
    for d in sol.displacements:
        assert all(math.isfinite(v) for v in d)


def test_column_self_weight_axial():
    H = 8.0
    w = 2.0  # kN/m 向下
    E = _E_kNm2()
    nodes = [Node(0, 0), Node(0, H)]
    members = [Member(0, 1, E, 0.02, 2e-4, qy=-w)]
    sol = solve(Model(nodes, members, [(True, True, True), (False, False, False)], [(0, 0, 0), (0, 0, 0)]))
    assert sol.reactions[0][1] == pytest_approx(w * H, 0.02)
    nc, nt, _m, _v = peak_forces(sol.members[0])
    assert nc == pytest_approx(w * H, 0.05)
    assert nt < 0.05
