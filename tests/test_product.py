"""参数、三个模块、图纸、编辑、DXF 与 PDF。"""

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from ganggou.drawing import DrawingDocument
from ganggou.export_dxf import export_dxf, read_back
from ganggou.export_pdf import export_drawing_pdf, export_report_pdf
from ganggou.pipeline import build_project
from ganggou.projectio import load_project, save_project
from ganggou.samples import SAMPLES
from ganggou.validate import InputError, validate_workshop


def test_validation_rejects_bad_seismic_and_span():
    from ganggou.validate import workshop_defaults

    p = workshop_defaults()
    p["intensity"] = 7
    p["acc_g"] = 0.40
    errors = validate_workshop(p)
    assert any("加速度" in e for e in errors)
    p = workshop_defaults()
    p["spans"] = "0"
    assert validate_workshop(p)
    p = workshop_defaults()
    p["eave_h_m"] = -1
    assert validate_workshop(p)


def test_editor_draw_move_delete_undo_snap():
    doc = DrawingDocument("测试", "结施-00", "A3", 100)
    line = doc.add_line(0, 0, 100, 0, "梁")
    doc.add_line(100, 0, 100, 40, "梁")
    assert len(doc.entities) == 2
    hit = doc.snap(101, 1, tol=5, modes={"endpoint", "midpoint", "intersection", "grid"}, grid=10)
    assert hit is not None
    assert abs(hit[0] - 100) < 1e-6 and abs(hit[1] - 0) < 1e-6
    doc.move([line.eid], 5, 0)
    assert doc.entities[0].geom["x1"] == 5
    doc.undo()
    assert doc.entities[0].geom["x1"] == 0
    doc.redo()
    assert doc.entities[0].geom["x1"] == 5
    doc.undo()
    new_ids = doc.copy_entities([line.eid], 0, 10)
    assert len(new_ids) == 1
    assert len(doc.entities) == 3
    doc.delete(new_ids)
    assert len(doc.entities) == 2
    doc.undo()
    assert len(doc.entities) == 3
    text = doc.add_text(10, 10, "柱网", 4, "文字")
    assert doc.set_text(text.eid, "抗风柱")
    assert text.geom["text"] == "抗风柱"


@pytest.mark.parametrize("name", list(SAMPLES))
def test_sample_projects(name, tmp_path):
    spec = SAMPLES[name]
    result, sheets = build_project(spec["module"], spec["params"])
    assert result["ok"], result["warnings"]
    assert abs(result["equilibrium_error"]) < 0.02
    assert result["totals"]["steel_kg"] > 100
    assert all(m["util"] == m["util"] and m["util"] < 1.05 for m in result["members"])
    assert len(sheets) >= 5
    for sheet in sheets:
        assert len(sheet.entities) >= 15
        x0, y0, x1, y1 = sheet.bbox()
        assert x1 > x0 and y1 > y0
    # 中文进入计算书
    blob = "\n".join(result["report"])
    assert "GB" in blob or "规范" in blob
    assert "简化" in blob
    dxf_path = export_dxf(sheets[0], tmp_path / f"{name}.dxf")
    info = read_back(dxf_path)
    assert info["entities"] > 20
    assert dxf_path.suffix == ".dxf"
    assert any(any("\u4e00" <= ch <= "\u9fff" for ch in t) for t in info["texts"])
    pdf_d = export_drawing_pdf(sheets, tmp_path / "draw.pdf")
    pdf_r = export_report_pdf(result["report"], tmp_path / "report.pdf", result["project_name"])
    assert pdf_d.read_bytes().startswith(b"%PDF")
    assert pdf_r.read_bytes().startswith(b"%PDF")
    assert pdf_d.stat().st_size > 8000
    assert pdf_r.stat().st_size > 4000
    from pypdf import PdfReader

    text = "\n".join((p.extract_text() or "") for p in PdfReader(str(pdf_r)).pages)
    assert "钢" in text
    assert any(ch.isdigit() for ch in text)
    save_project(tmp_path / "p.gtsproj", spec["module"], spec["params"], result, sheets)
    module, params, loaded, loaded_sheets = load_project(tmp_path / "p.gtsproj")
    assert module == spec["module"]
    assert len(loaded_sheets) == len(sheets)
    # 改一个文字后仍能保存
    loaded_sheets[0].add_text(30, 30, "复核", 3, "文字")
    save_project(tmp_path / "p2.gtsproj", module, params, loaded, loaded_sheets)
    _, _, _, again = load_project(tmp_path / "p2.gtsproj")
    assert any(e.kind == "text" and e.geom.get("text") == "复核" for e in again[0].entities)


def test_gui_smoke(tmp_path):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    from ganggou.ui import MainWindow

    app = QApplication.instance() or QApplication([])
    win = MainWindow()
    win.load_sample("单跨轻钢厂房")
    win.calculate()
    assert win.result and win.result["ok"]
    assert len(win.sheets) >= 5
    win.view.set_document(win.sheets[0])
    before = len(win.sheets[0].entities)
    win.view.doc.add_line(40, 80, 120, 80, "标注")
    assert len(win.sheets[0].entities) == before + 1
    win.view.doc.undo()
    assert len(win.sheets[0].entities) == before
    paths = win._write_dxf(tmp_path)
    assert paths and paths[0].stat().st_size > 1000
    win.close()
