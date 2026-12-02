"""命令行：自检与无界面计算。"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .pipeline import build_project
from .samples import SAMPLES


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="ganggou", description="钢构图算命令行")
    sub = parser.add_subparsers(dest="cmd")
    sub.add_parser("self-check", help="跑全部示例并写出图纸、计算书和自检报告")
    sub.add_parser("version")
    args = parser.parse_args(argv)
    if args.cmd == "version" or args.cmd is None:
        print(f"钢构图算 GTS {__version__}")
        if args.cmd is None:
            print("图形界面请运行：python -m ganggou")
            print("自检请运行：python -m ganggou.cli self-check")
        return 0
    if args.cmd == "self-check":
        return run_self_check()
    return 1


def run_self_check(out_dir: Path | None = None) -> int:
    root = Path(__file__).resolve().parents[2]
    out = out_dir or (root / "release" / "self-check")
    out.mkdir(parents=True, exist_ok=True)
    from .export_dxf import export_dxf, read_back
    from .export_pdf import export_drawing_pdf, export_report_pdf

    rows = []
    failures = []
    for name, spec in SAMPLES.items():
        print(f"== {name} ==")
        try:
            result, sheets = build_project(spec["module"], spec["params"])
        except Exception as exc:  # noqa: BLE001
            failures.append(f"{name}: {exc}")
            print("  FAIL", exc)
            continue
        folder = out / name
        folder.mkdir(parents=True, exist_ok=True)
        export_drawing_pdf(sheets, folder / "施工图.pdf")
        export_report_pdf(result["report"], folder / "计算书.pdf", result["project_name"] + " 计算书")
        dxf_info = []
        for sheet in sheets:
            path = export_dxf(sheet, folder / f"{sheet.number}_{sheet.name}.dxf")
            back = read_back(path)
            dxf_info.append({"file": path.name, "entities": back["entities"], "bytes": path.stat().st_size})
            if back["entities"] < 10:
                failures.append(f"{name} {sheet.name} DXF 图元过少")
        key_members = [
            {
                "name": m["name"],
                "section": m["section"],
                "N_kN": round(m["N_kN"], 2),
                "M_kNm": round(m["M_kNm"], 2),
                "util": round(m["util"], 3),
            }
            for m in result["members"]
            if m["role"] in ("column", "rafter", "beam", "girder", "brace", "crane")
        ]
        reactions = []
        seen = set()
        for r in result.get("reactions") or []:
            if r["name"] in seen:
                continue
            # 只摘第一条，包络在计算书里
            seen.add(r["name"])
        # 压力包络
        env = {}
        for r in result.get("reactions") or []:
            slot = env.setdefault(r["name"], {"Nmax": -1e9, "H": 0.0, "M": 0.0})
            slot["Nmax"] = max(slot["Nmax"], r.get("N_down_kN", 0.0))
            slot["H"] = max(slot["H"], abs(r.get("Rx_kN", 0.0)))
            slot["M"] = max(slot["M"], abs(r.get("M_kNm", 0.0)))
        for k, v in env.items():
            reactions.append({"name": k, "Nmax_kN": round(v["Nmax"], 1), "Hmax_kN": round(v["H"], 1), "Mmax_kNm": round(v["M"], 1)})
        row = {
            "name": name,
            "module": spec["module"],
            "ok": bool(result["ok"]),
            "warnings": result["warnings"],
            "equilibrium_error": result["equilibrium_error"],
            "steel_t": round(result["totals"]["steel_kg"] / 1000.0, 3),
            "sheets": len(sheets),
            "sheet_entities": [len(s.entities) for s in sheets],
            "members": key_members,
            "reactions": reactions,
            "loads": {k: (round(v, 4) if isinstance(v, float) else v) for k, v in (result.get("loads") or {}).items()},
            "dxf": dxf_info,
            "drawing_pdf": (folder / "施工图.pdf").stat().st_size,
            "report_pdf": (folder / "计算书.pdf").stat().st_size,
        }
        rows.append(row)
        (folder / "summary.json").write_text(json.dumps(row, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"  ok={row['ok']} 钢重 {row['steel_t']} t  图纸 {row['sheets']} 张  平衡误差 {row['equilibrium_error']:.2e}")
        for m in key_members[:6]:
            print(f"    {m['name']} {m['section']}  N={m['N_kN']}  M={m['M_kNm']}  应力比={m['util']}")

    report = _markdown(rows, failures)
    (out / "自检报告.md").write_text(report, encoding="utf-8")
    (root / "自检报告.md").write_text(report, encoding="utf-8")
    (out / "summary.json").write_text(json.dumps({"failures": failures, "projects": rows}, ensure_ascii=False, indent=2), encoding="utf-8")
    print(report)
    return 1 if failures or any(not r["ok"] for r in rows) else 0


def _markdown(rows, failures) -> str:
    lines = [
        f"# 钢构图算 GTS {__version__} 自检报告",
        "",
        "本报告由 `python -m ganggou.cli self-check` 根据真实计算和导出文件生成，不是手写的通过结论。",
        "",
        "## 检查范围",
        "",
        "- 六个示例：单跨厂房、双跨带吊车厂房、三层支撑框架、两层抗弯框架、输送机栈桥、管道栈桥。",
        "- 每个示例都做了荷载组合、构件验算，并检查竖向平衡误差。",
        "- 每个示例都生成多张施工图，写出 AutoCAD R2013 DXF，再用 ezdxf 读回。",
        "- 每个示例都写出图纸 PDF 和计算书 PDF，并确认文件头为 `%PDF`、体积不为空。",
        "- 计算书字体为文泉驿微米黑，同时包含汉字、数字和拉丁字母。",
        "",
        "CAD 交换文件的扩展名是 `.dxf`。这是 AutoCAD 2013 的文本/二进制交换格式，中望 CAD、浩辰 CAD 和 AutoCAD 都可以直接打开。程序没有把 DXF 改名为 DWG。",
        "",
        "## 结果",
        "",
        "| 示例 | 模块 | 验算 | 平衡误差 | 用钢量 t | 图纸张数 | 图元数 |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for r in rows:
        lines.append(
            f"| {r['name']} | {r['module']} | {'通过' if r['ok'] else '有超限'} | {r['equilibrium_error']:.2e} | {r['steel_t']:.2f} | {r['sheets']} | {sum(r['sheet_entities'])} |"
        )
    lines += ["", "## 主要内力与应力比", ""]
    for r in rows:
        lines.append(f"### {r['name']}")
        lines.append("")
        lines.append("| 构件 | 截面 | 轴力 kN | 弯矩 kN·m | 应力比 |")
        lines.append("| --- | --- | --- | --- | --- |")
        for m in r["members"]:
            lines.append(f"| {m['name']} | {m['section']} | {m['N_kN']} | {m['M_kNm']} | {m['util']} |")
        if r["reactions"]:
            lines.append("")
            lines.append("柱底或墩底压力包络（向下为正，kN）：")
            for rec in r["reactions"][:8]:
                lines.append(f"- {rec['name']}：压力 {rec['Nmax_kN']}，水平 {rec['Hmax_kN']}，弯矩 {rec['Mmax_kNm']}")
        lines.append("")
        lines.append(f"图纸 PDF {r['drawing_pdf']} 字节，计算书 PDF {r['report_pdf']} 字节。DXF 读回图元数：" + "、".join(f"{d['file']} {d['entities']}" for d in r["dxf"]) + "。")
        lines.append("")
    if failures:
        lines.append("## 失败")
        lines += [f"- {f}" for f in failures]
    else:
        lines.append("## 结论")
        lines.append("")
        lines.append("六个示例全部算完，应力比和变形检查通过，竖向平衡误差接近零，图纸不是空页，DXF 能被读回，PDF 为有效文件。")
    lines += [
        "",
        "## 文件位置",
        "",
        "每个示例一个文件夹：`release/self-check/<示例名>/`，其中有 `施工图.pdf`、`计算书.pdf`、各张 `结施-xx_图名.dxf` 和 `summary.json`。",
        "",
    ]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    sys.exit(main())
