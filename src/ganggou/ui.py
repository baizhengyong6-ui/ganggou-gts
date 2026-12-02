"""钢构图算桌面界面。"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QAction, QColor, QFont, QFontDatabase, QPainter, QPen, QBrush, QPolygonF
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDockWidget,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QSplitter,
    QStackedWidget,
    QStatusBar,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QToolBar,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from . import __version__
from .drawing import explode_dim, explode_hatch, ortho_point
from .export_dxf import export_dxf
from .export_pdf import export_drawing_pdf, export_report_pdf
from .pipeline import build_project
from .projectio import load_project, save_project
from .samples import SAMPLES
from .sections import library
from .validate import InputError, frame_defaults, trestle_defaults, workshop_defaults

APP_QSS = """
QMainWindow, QWidget { background: #f4f6f8; color: #1c2430; font-size: 13px; }
QFrame#Header { background: #1b3a4b; }
QLabel#Title { color: white; font-size: 18px; font-weight: 600; }
QLabel#Sub { color: #d5e2ea; }
QPushButton { background: white; border: 1px solid #c5ced6; border-radius: 4px; padding: 6px 12px; }
QPushButton:hover { border-color: #c45c26; }
QPushButton#Primary { background: #c45c26; color: white; border: none; font-weight: 600; }
QPushButton#Primary:hover { background: #a84b1c; }
QToolBar { background: #243842; spacing: 6px; padding: 4px; border: none; }
QToolBar QToolButton, QToolBar QPushButton { color: white; background: transparent; border: 1px solid transparent; }
QTreeWidget, QTableWidget, QTextEdit, QListWidget { background: white; border: 1px solid #d5dde3; }
QHeaderView::section { background: #e7eef2; padding: 4px; border: none; }
QLineEdit, QComboBox, QDoubleSpinBox, QSpinBox { background: white; border: 1px solid #c5ced6; padding: 4px; border-radius: 3px; }
QStatusBar { background: #e7eef2; }
"""


class DrawingView(QWidget):
    def __init__(self):
        super().__init__()
        self.doc = None
        self.scale = 1.0
        self.ox = 30.0
        self.oy = 30.0
        self.tool = "select"
        self.ortho = False
        self.snap_on = True
        self.snap_modes = {"endpoint", "midpoint", "intersection", "grid"}
        self.grid = 5.0
        self.selected: set[str] = set()
        self._anchor = None
        self._cursor = None
        self._pan = None
        self._move = None
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMinimumSize(480, 320)

    def set_document(self, doc):
        self.doc = doc
        self.selected.clear()
        self._anchor = None
        self.fit()
        self.update()

    def fit(self):
        if not self.doc or self.width() < 20:
            return
        m = 24
        self.scale = min((self.width() - 2 * m) / self.doc.page_w, (self.height() - 2 * m) / self.doc.page_h)
        self.scale = max(self.scale, 0.05)
        self.ox = m
        self.oy = m
        self.update()

    def w2s(self, x, y):
        return self.ox + x * self.scale, self.height() - (self.oy + y * self.scale)

    def s2w(self, sx, sy):
        return (sx - self.ox) / self.scale, (self.height() - sy - self.oy) / self.scale

    def _snap(self, x, y):
        if not self.doc or not self.snap_on:
            return x, y
        tol = 8.0 / self.scale
        hit = self.doc.snap(x, y, tol, self.snap_modes, self.grid)
        if hit:
            return hit[0], hit[1]
        return x, y

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.fillRect(self.rect(), QColor("#dfe6ec"))
        if not self.doc:
            p.setPen(QColor("#5c6b76"))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "生成施工图后在这里查看和修改")
            return
        x0, y0 = self.w2s(0, 0)
        x1, y1 = self.w2s(self.doc.page_w, self.doc.page_h)
        p.fillRect(int(min(x0, x1)), int(min(y0, y1)), int(abs(x1 - x0)), int(abs(y1 - y0)), QColor("white"))
        p.setPen(QPen(QColor("#9aa7b2"), 1))
        p.drawRect(int(min(x0, x1)), int(min(y0, y1)), int(abs(x1 - x0)), int(abs(y1 - y0)))
        for ent in self.doc.visible_entities():
            layer = self.doc.layers.get(ent.layer)
            color = QColor(layer.color if layer else "#222")
            if ent.eid in self.selected:
                color = QColor("#c45c26")
            pen = QPen(color, max(1.0, (layer.lineweight if layer else 0.3) * self.scale * 0.35))
            if ent.geom.get("dash") == "dash":
                pen.setStyle(Qt.PenStyle.DashLine)
            elif ent.geom.get("dash") == "center":
                pen.setStyle(Qt.PenStyle.DashDotLine)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            g = ent.geom
            if ent.kind == "line":
                p.drawLine(*self._qp(g["x1"], g["y1"]), *self._qp(g["x2"], g["y2"]))
            elif ent.kind == "polyline":
                poly = QPolygonF([QPoint(*self._qpi(x, y)) for x, y in g["points"]])
                if g.get("closed"):
                    p.drawPolygon(poly)
                else:
                    p.drawPolyline(poly)
            elif ent.kind == "circle":
                cx, cy = self.w2s(g["cx"], g["cy"])
                r = g["r"] * self.scale
                p.drawEllipse(int(cx - r), int(cy - r), int(2 * r), int(2 * r))
            elif ent.kind == "text":
                self._paint_text(p, g["text"], g["x"], g["y"], g.get("h", 3.5), g.get("align", "left"), color)
            elif ent.kind == "dim":
                p.setPen(QPen(color, 1))
                for prim in explode_dim(g):
                    if prim["kind"] == "line":
                        p.drawLine(*self._qp(prim["x1"], prim["y1"]), *self._qp(prim["x2"], prim["y2"]))
                    else:
                        self._paint_text(p, prim["text"], prim["x"], prim["y"], prim["h"], prim.get("align", "middle"), color)
            elif ent.kind == "hatch":
                p.setPen(QPen(color, 1))
                for x1, y1, x2, y2 in explode_hatch(g):
                    p.drawLine(*self._qp(x1, y1), *self._qp(x2, y2))
        if self._anchor and self._cursor and self.tool in ("line", "rect", "circle", "dim", "polyline"):
            p.setPen(QPen(QColor("#c45c26"), 1, Qt.PenStyle.DashLine))
            p.drawLine(*self._qp(*self._anchor), *self._qp(*self._cursor))
        p.end()

    def _qp(self, x, y):
        sx, sy = self.w2s(x, y)
        return int(sx), int(sy)

    def _qpi(self, x, y):
        sx, sy = self.w2s(x, y)
        return int(sx), int(sy)

    def _paint_text(self, p, text, x, y, h, align, color):
        p.setPen(QPen(color))
        font = p.font()
        font.setPixelSize(max(8, int(h * self.scale)))
        p.setFont(font)
        sx, sy = self.w2s(x, y)
        # 世界坐标 y 向上，文字基线
        p.drawText(int(sx), int(sy), text)

    def wheelEvent(self, event):
        if not self.doc:
            return
        old = self.s2w(event.position().x(), event.position().y())
        factor = 1.15 if event.angleDelta().y() > 0 else 1 / 1.15
        self.scale = min(20.0, max(0.05, self.scale * factor))
        sx, sy = self.w2s(*old)
        self.ox += event.position().x() - sx
        self.oy += (self.height() - event.position().y()) - (self.oy + old[1] * self.scale)
        # 重新计算 oy 使光标下的世界点不动
        self.ox += event.position().x() - self.w2s(*old)[0]
        self.oy += (self.height() - event.position().y()) - self.w2s(*old)[1]
        self.update()

    def mousePressEvent(self, event):
        if not self.doc:
            return
        if event.button() == Qt.MouseButton.MiddleButton:
            self._pan = (event.position().x(), event.position().y(), self.ox, self.oy)
            return
        wx, wy = self.s2w(event.position().x(), event.position().y())
        wx, wy = self._snap(wx, wy)
        if self.ortho and self._anchor:
            wx, wy = ortho_point(self._anchor[0], self._anchor[1], wx, wy, True)
        if self.tool == "select" and event.button() == Qt.MouseButton.LeftButton:
            hit = self.doc.hit(wx, wy, 6 / self.scale)
            if hit and event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                self.selected.symmetric_difference_update({hit})
            elif hit:
                self.selected = {hit}
                self._move = (wx, wy)
            else:
                self.selected.clear()
            self.update()
            return
        if event.button() == Qt.MouseButton.RightButton and self.tool == "polyline" and len(self._anchor or []) >= 2:
            self.doc.add_polyline(self._anchor, "标注")
            self._anchor = None
            self.update()
            return
        if event.button() != Qt.MouseButton.LeftButton:
            return
        if self.tool == "text":
            text, ok = QInputDialog.getText(self, "文字", "内容")
            if ok and text:
                self.doc.add_text(wx, wy, text, 3.5, "文字")
            self.update()
            return
        if self.tool == "polyline":
            if self._anchor is None:
                self._anchor = [(wx, wy)]
            else:
                self._anchor.append((wx, wy))
            self.update()
            return
        if self._anchor is None:
            self._anchor = (wx, wy)
            self.update()
            return
        x0, y0 = self._anchor
        self._commit(x0, y0, wx, wy)
        self._anchor = None
        self.update()

    def _commit(self, x0, y0, x1, y1):
        if self.tool == "line":
            self.doc.add_line(x0, y0, x1, y1, "标注")
        elif self.tool == "rect":
            self.doc.add_rect(min(x0, x1), min(y0, y1), abs(x1 - x0), abs(y1 - y0), "标注")
        elif self.tool == "circle":
            r = ((x1 - x0) ** 2 + (y1 - y0) ** 2) ** 0.5
            if r > 0.2:
                self.doc.add_circle(x0, y0, r, "标注")
        elif self.tool == "dim":
            self.doc.add_dim(x0, y0, x1, y1, offset=8, layer="尺寸")

    def mouseMoveEvent(self, event):
        if not self.doc:
            return
        if self._pan:
            x, y, ox, oy = self._pan
            self.ox = ox + (event.position().x() - x)
            self.oy = oy - (event.position().y() - y)
            self.update()
            return
        wx, wy = self.s2w(event.position().x(), event.position().y())
        wx, wy = self._snap(wx, wy)
        if self.ortho and self._anchor and not isinstance(self._anchor, list):
            wx, wy = ortho_point(self._anchor[0], self._anchor[1], wx, wy, True)
        self._cursor = (wx, wy)
        if self._move and self.selected and self.tool == "select" and event.buttons() & Qt.MouseButton.LeftButton:
            dx, dy = wx - self._move[0], wy - self._move[1]
            self.doc.move(self.selected, dx, dy)
            self._move = (wx, wy)
        self.update()

    def mouseReleaseEvent(self, event):
        self._pan = None
        self._move = None

    def mouseDoubleClickEvent(self, event):
        if not self.doc or self.tool != "select":
            return
        wx, wy = self.s2w(event.position().x(), event.position().y())
        hit = self.doc.hit(wx, wy, 8 / self.scale)
        if not hit:
            return
        ent = next((e for e in self.doc.entities if e.eid == hit), None)
        if ent and ent.kind in ("text", "dim"):
            current = ent.geom.get("text") or ""
            text, ok = QInputDialog.getText(self, "修改文字", "内容", text=current)
            if ok:
                self.doc.set_text(hit, text)
                self.update()

    def keyPressEvent(self, event):
        if not self.doc:
            return
        if event.key() == Qt.Key.Key_Escape:
            self._anchor = None
            self.tool = "select"
            self.update()
        elif event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            self.doc.delete(self.selected)
            self.selected.clear()
            self.update()
        elif event.key() == Qt.Key.Key_Z and event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.doc.undo()
            self.update()
        elif event.key() == Qt.Key.Key_Y and event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.doc.redo()
            self.update()
        elif event.key() == Qt.Key.Key_Return and self.tool == "polyline" and isinstance(self._anchor, list) and len(self._anchor) >= 2:
            self.doc.add_polyline(self._anchor, "标注")
            self._anchor = None
            self.update()


class SectionLibraryDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("截面库")
        self.resize(760, 480)
        layout = QVBoxLayout(self)
        row = QHBoxLayout()
        self.kind = QComboBox()
        self.kind.addItem("热轧 H 型钢", "rolled")
        self.kind.addItem("焊接 H 形", "welded")
        self.kind.addItem("冷弯 C 形", "c")
        self.kind.addItem("冷弯 Z 形", "z")
        self.kind.addItem("圆钢管", "chs")
        self.kind.addItem("双角钢", "2l")
        self.kind.currentIndexChanged.connect(self.reload)
        row.addWidget(QLabel("类别"))
        row.addWidget(self.kind)
        row.addStretch(1)
        layout.addLayout(row)
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(["名称", "高 mm", "宽 mm", "面积 cm²", "惯性矩 cm4", "单重 kg/m"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.table)
        note = QLabel("热轧型钢特性按翼缘腹板矩形组合，未计轧制圆角。焊接截面为常用尺寸组合，不是某一本手册的扫描件。")
        note.setWordWrap(True)
        layout.addWidget(note)
        self.reload()

    def reload(self):
        secs = library(self.kind.currentData())
        # 焊接截面很多，只列出前 80 个较轻的，避免刷屏；仍可代表库的范围
        show = secs[:80] if self.kind.currentData() == "welded" else secs
        self.table.setRowCount(len(show))
        for i, s in enumerate(show):
            vals = [s.name, f"{s.h:.0f}", f"{s.b:.0f}", f"{s.A/100:.1f}", f"{s.Ix/1e4:.0f}", f"{s.weight:.1f}"]
            for c, v in enumerate(vals):
                self.table.setItem(i, c, QTableWidgetItem(v))


def _spin(value, lo, hi, step=0.1, decimals=2):
    w = QDoubleSpinBox()
    w.setRange(lo, hi)
    w.setDecimals(decimals)
    w.setSingleStep(step)
    w.setValue(value)
    return w


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"钢构图算 GTS {__version__}")
        self.resize(1280, 800)
        self.module = "workshop"
        self.params = workshop_defaults()
        self.result = None
        self.sheets: list = []
        self._build()
        self._fill_form()
        self.statusBar().showMessage("新建厂房工程。填写长度、跨度、檐口高度和地震、风、雪后即可计算。")

    def _build(self):
        header = QFrame()
        header.setObjectName("Header")
        hl = QHBoxLayout(header)
        title = QLabel("钢构图算")
        title.setObjectName("Title")
        sub = QLabel("轻钢厂房 · 钢框架 · 栈桥    计算与施工图")
        sub.setObjectName("Sub")
        hl.addWidget(title)
        hl.addWidget(sub)
        hl.addStretch(1)
        self.header_project = QLabel("未命名厂房")
        self.header_project.setObjectName("Sub")
        hl.addWidget(self.header_project)

        self.tabs = QStackedWidget()
        self.tabs.addWidget(self._page_params())
        self.tabs.addWidget(self._page_model())
        self.tabs.addWidget(self._page_calc())
        self.tabs.addWidget(self._page_draw())
        self.tabs.addWidget(self._page_export())

        central = QWidget()
        vl = QVBoxLayout(central)
        vl.setContentsMargins(0, 0, 0, 0)
        vl.setSpacing(0)
        vl.addWidget(header)
        bar = QToolBar()
        for i, name in enumerate(["1 参数", "2 模型", "3 计算", "4 施工图", "5 导出"]):
            act = QAction(name, self)
            act.triggered.connect(lambda checked=False, idx=i: self.tabs.setCurrentIndex(idx))
            bar.addAction(act)
        vl.addWidget(bar)
        vl.addWidget(self.tabs, 1)
        self.setCentralWidget(central)

        self._menus()
        self._docks()
        self.setStatusBar(QStatusBar())

    def _menus(self):
        file_m = self.menuBar().addMenu("文件")
        file_m.addAction("新建厂房", lambda: self.new_project("workshop"))
        file_m.addAction("新建框架", lambda: self.new_project("frame"))
        file_m.addAction("新建栈桥", lambda: self.new_project("trestle"))
        samples = file_m.addMenu("打开示例")
        for name in SAMPLES:
            samples.addAction(name, lambda checked=False, n=name: self.load_sample(n))
        file_m.addAction("打开工程…", self.open_project)
        file_m.addAction("保存工程…", self.save_project_as)
        file_m.addSeparator()
        file_m.addAction("退出", self.close)
        calc_m = self.menuBar().addMenu("计算")
        calc_m.addAction("运行计算", self.calculate)
        draw_m = self.menuBar().addMenu("施工图")
        draw_m.addAction("生成施工图", self.generate_drawings)
        draw_m.addAction("打印预览", self.print_preview)
        tool_m = self.menuBar().addMenu("工具")
        tool_m.addAction("截面库", self.show_library)
        help_m = self.menuBar().addMenu("帮助")
        help_m.addAction("关于", self.about)

    def _docks(self):
        self.tree = QTreeWidget()
        self.tree.setHeaderLabel("工程")
        self.tree.itemClicked.connect(self._tree_clicked)
        dock = QDockWidget("工程", self)
        dock.setWidget(self.tree)
        self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, dock)
        self.prop = QTextEdit()
        self.prop.setReadOnly(True)
        dock2 = QDockWidget("属性", self)
        dock2.setWidget(self.prop)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, dock2)
        self._refresh_tree()

    def _page_params(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        self.forms = QStackedWidget()
        self.form_w = self._workshop_form()
        self.form_f = self._frame_form()
        self.form_t = self._trestle_form()
        self.forms.addWidget(self.form_w)
        self.forms.addWidget(self.form_f)
        self.forms.addWidget(self.form_t)
        layout.addWidget(self.forms)
        btn = QPushButton("用这些参数计算")
        btn.setObjectName("Primary")
        btn.clicked.connect(self.calculate)
        layout.addWidget(btn)
        return page

    def _workshop_form(self):
        w = QWidget()
        form = QFormLayout(w)
        d = workshop_defaults()
        self.w_name = QLineEdit(d["name"])
        self.w_len = _spin(d["length_m"], 6, 300, 1)
        self.w_spans = QLineEdit(d["spans"])
        self.w_h = _spin(d["eave_h_m"], 3, 30, 0.1)
        self.w_slope = _spin(d["slope"], 0.02, 0.5, 0.01, 3)
        self.w_bay = _spin(d["bay_m"], 3, 15, 0.5)
        self.w_end = _spin(d["end_bay_m"], 3, 15, 0.5)
        self.w_int = QComboBox(); self.w_int.addItems(["6", "7", "8", "9"])
        self.w_acc = QComboBox(); self.w_acc.addItems(["0.05", "0.10", "0.15", "0.20", "0.30", "0.40"])
        self.w_site = QComboBox(); self.w_site.addItems(["I0", "I1", "II", "III", "IV"])
        self.w_grp = QComboBox(); self.w_grp.addItems(["1", "2", "3"])
        self.w_w0 = _spin(d["w0"], 0.05, 2, 0.05)
        self.w_ter = QComboBox(); self.w_ter.addItems(["A", "B", "C", "D"])
        self.w_s0 = _spin(d["s0"], 0, 2, 0.05)
        self.w_gd = _spin(d["roof_dead"], 0.05, 2, 0.05)
        self.w_gl = _spin(d["roof_live"], 0, 3, 0.05)
        self.w_wd = _spin(d["wall_dead"], 0, 3, 0.05)
        self.w_grade = QComboBox(); self.w_grade.addItems(["Q235B", "Q355B", "Q390B", "Q420B"])
        self.w_pur = _spin(d["purlin_spacing_m"], 0.6, 3, 0.1)
        self.w_girt = _spin(d["girt_spacing_m"], 0.6, 3, 0.1)
        self.w_base = QComboBox(); self.w_base.addItem("铰接", "pinned"); self.w_base.addItem("刚接", "fixed")
        self.w_tap = QCheckBox("变截面刚架"); self.w_tap.setChecked(True)
        self.w_crane = QCheckBox("设置桥式吊车")
        self.w_ct = _spin(d["crane_t"], 1, 50, 1, 0)
        self.w_rail = _spin(d["rail_h_m"], 2, 25, 0.1)
        self.w_op = QComboBox(); self.w_op.addItem("地面操作", "ground"); self.w_op.addItem("司机室", "cab")
        self.w_wall = QComboBox(); self.w_wall.addItem("轻型钢墙板", "light"); self.w_wall.addItem("砌体墙", "masonry")
        self.w_safe = QComboBox(); self.w_safe.addItems(["一级", "二级", "三级"])
        for label, widget in [
            ("工程名称", self.w_name), ("厂房长度 m", self.w_len), ("跨度布置", self.w_spans),
            ("檐口高度 m", self.w_h), ("屋面坡度 升/跨", self.w_slope), ("中间柱距 m", self.w_bay),
            ("端跨柱距 m", self.w_end), ("设防烈度", self.w_int), ("地震加速度 g", self.w_acc),
            ("场地类别", self.w_site), ("设计地震分组", self.w_grp), ("基本风压 kN/m²", self.w_w0),
            ("地面粗糙度", self.w_ter), ("基本雪压 kN/m²", self.w_s0), ("屋面恒载 kN/m²", self.w_gd),
            ("屋面活载 kN/m²", self.w_gl), ("墙面恒载 kN/m²", self.w_wd), ("钢材", self.w_grade),
            ("檩距 m", self.w_pur), ("墙梁间距 m", self.w_girt), ("柱脚", self.w_base),
            ("截面", self.w_tap), ("吊车", self.w_crane), ("吊车吨位 t", self.w_ct),
            ("轨顶高度 m", self.w_rail), ("吊车操作", self.w_op), ("墙板", self.w_wall), ("安全等级", self.w_safe),
        ]:
            form.addRow(label, widget)
        return w

    def _frame_form(self):
        w = QWidget()
        form = QFormLayout(w)
        d = frame_defaults()
        self.f_name = QLineEdit(d["name"])
        self.f_x = QLineEdit(d["x_spans"])
        self.f_y = QLineEdit(d["y_spans"])
        self.f_h = QLineEdit(d["story_heights"])
        self.f_fd = _spin(d["floor_dead"], 1, 15, 0.1)
        self.f_fl = _spin(d["floor_live"], 0.5, 20, 0.1)
        self.f_rd = _spin(d["roof_dead"], 0.5, 12, 0.1)
        self.f_rl = _spin(d["roof_live"], 0, 5, 0.1)
        self.f_s0 = _spin(d["s0"], 0, 2, 0.05)
        self.f_w0 = _spin(d["w0"], 0.05, 2, 0.05)
        self.f_ter = QComboBox(); self.f_ter.addItems(["A", "B", "C", "D"])
        self.f_int = QComboBox(); self.f_int.addItems(["6", "7", "8", "9"])
        self.f_acc = QComboBox(); self.f_acc.addItems(["0.05", "0.10", "0.15", "0.20", "0.30", "0.40"])
        self.f_site = QComboBox(); self.f_site.addItems(["I0", "I1", "II", "III", "IV"])
        self.f_grp = QComboBox(); self.f_grp.addItems(["1", "2", "3"])
        self.f_grade = QComboBox(); self.f_grade.addItems(["Q235B", "Q355B", "Q390B", "Q420B"])
        self.f_safe = QComboBox(); self.f_safe.addItems(["一级", "二级", "三级"])
        self.f_brace = QCheckBox("端跨设置柱间支撑")
        for label, widget in [
            ("工程名称", self.f_name), ("X 向跨度", self.f_x), ("Y 向跨度", self.f_y), ("层高", self.f_h),
            ("楼面恒载", self.f_fd), ("楼面活载", self.f_fl), ("屋面恒载", self.f_rd), ("屋面活载", self.f_rl),
            ("基本雪压", self.f_s0), ("基本风压", self.f_w0), ("粗糙度", self.f_ter), ("烈度", self.f_int),
            ("加速度 g", self.f_acc), ("场地", self.f_site), ("地震分组", self.f_grp), ("钢材", self.f_grade),
            ("安全等级", self.f_safe), ("支撑", self.f_brace),
        ]:
            form.addRow(label, widget)
        return w

    def _trestle_form(self):
        w = QWidget()
        form = QFormLayout(w)
        d = trestle_defaults()
        self.t_name = QLineEdit(d["name"])
        self.t_spans = QLineEdit(d["spans"])
        self.t_w = _spin(d["width_m"], 1.5, 12, 0.1)
        self.t_h = _spin(d["pier_h_m"], 2, 30, 0.1)
        self.t_dd = _spin(d["deck_dead"], 0.2, 15, 0.1)
        self.t_dl = _spin(d["deck_live"], 0, 10, 0.1)
        self.t_eq = _spin(d["equipment_kN_m"], 0, 80, 0.5)
        self.t_walk = QCheckBox("两侧走道"); self.t_walk.setChecked(True)
        self.t_ww = _spin(d["walkway_m"], 0.6, 2, 0.1)
        self.t_s0 = _spin(d["s0"], 0, 2, 0.05)
        self.t_w0 = _spin(d["w0"], 0.05, 2, 0.05)
        self.t_ter = QComboBox(); self.t_ter.addItems(["A", "B", "C", "D"])
        self.t_int = QComboBox(); self.t_int.addItems(["6", "7", "8", "9"])
        self.t_acc = QComboBox(); self.t_acc.addItems(["0.05", "0.10", "0.15", "0.20", "0.30", "0.40"])
        self.t_site = QComboBox(); self.t_site.addItems(["I0", "I1", "II", "III", "IV"])
        self.t_grp = QComboBox(); self.t_grp.addItems(["1", "2", "3"])
        self.t_grade = QComboBox(); self.t_grade.addItems(["Q235B", "Q355B", "Q390B", "Q420B"])
        self.t_safe = QComboBox(); self.t_safe.addItems(["一级", "二级", "三级"])
        for label, widget in [
            ("工程名称", self.t_name), ("跨度布置", self.t_spans), ("桥面宽度 m", self.t_w),
            ("支架高度 m", self.t_h), ("桥面恒载", self.t_dd), ("桥面活载", self.t_dl),
            ("设备线荷载 kN/m", self.t_eq), ("走道", self.t_walk), ("走道宽 m", self.t_ww),
            ("雪压", self.t_s0), ("风压", self.t_w0), ("粗糙度", self.t_ter), ("烈度", self.t_int),
            ("加速度 g", self.t_acc), ("场地", self.t_site), ("地震分组", self.t_grp),
            ("钢材", self.t_grade), ("安全等级", self.t_safe),
        ]:
            form.addRow(label, widget)
        return w

    def _page_model(self):
        self.model_text = QTextEdit()
        self.model_text.setReadOnly(True)
        self.model_text.setPlainText("计算完成后，这里显示几何、荷载和采用的简化假定。施工图在第 4 步打开。")
        return self.model_text

    def _page_calc(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        btn = QPushButton("运行计算")
        btn.setObjectName("Primary")
        btn.clicked.connect(self.calculate)
        layout.addWidget(btn)
        self.calc_table = QTableWidget(0, 6)
        self.calc_table.setHorizontalHeaderLabels(["构件", "截面", "N (kN)", "M (kN·m)", "应力比", "控制"])
        self.calc_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.calc_table, 1)
        self.calc_text = QTextEdit()
        self.calc_text.setReadOnly(True)
        layout.addWidget(self.calc_text, 1)
        return page

    def _page_draw(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        tools = QHBoxLayout()
        gen = QPushButton("生成施工图")
        gen.setObjectName("Primary")
        gen.clicked.connect(self.generate_drawings)
        tools.addWidget(gen)
        self.sheet_list = QListWidget()
        self.sheet_list.currentRowChanged.connect(self._show_sheet)
        for name, tool in [
            ("选择", "select"), ("直线", "line"), ("多段线", "polyline"), ("矩形", "rect"),
            ("圆", "circle"), ("文字", "text"), ("标注", "dim"),
        ]:
            b = QPushButton(name)
            b.clicked.connect(lambda checked=False, t=tool: self._set_tool(t))
            tools.addWidget(b)
        self.chk_ortho = QCheckBox("正交")
        self.chk_ortho.toggled.connect(lambda v: setattr(self.view, "ortho", v))
        self.chk_snap = QCheckBox("捕捉")
        self.chk_snap.setChecked(True)
        self.chk_snap.toggled.connect(lambda v: setattr(self.view, "snap_on", v))
        undo_b = QPushButton("撤销")
        undo_b.clicked.connect(self._undo)
        redo_b = QPushButton("重做")
        redo_b.clicked.connect(self._redo)
        del_b = QPushButton("删除")
        del_b.clicked.connect(self._delete_sel)
        preview = QPushButton("打印预览")
        preview.clicked.connect(self.print_preview)
        for w in (self.chk_ortho, self.chk_snap, undo_b, redo_b, del_b, preview):
            tools.addWidget(w)
        tools.addStretch(1)
        layout.addLayout(tools)
        split = QSplitter()
        split.addWidget(self.sheet_list)
        self.view = DrawingView()
        split.addWidget(self.view)
        split.setStretchFactor(1, 1)
        layout.addWidget(split, 1)
        return page

    def _page_export(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.addWidget(QLabel("导出当前工程的全部施工图和计算书。DXF 为 AutoCAD 2013（R2013）格式，可用中望、浩辰和 AutoCAD 直接打开。不把 DXF 改名为 DWG。"))
        for text, slot in [
            ("导出全部图纸 DXF…", self.export_dxf),
            ("导出图纸 PDF…", self.export_pdf_drawings),
            ("导出计算书 PDF…", self.export_pdf_report),
        ]:
            b = QPushButton(text)
            b.clicked.connect(slot)
            layout.addWidget(b)
        layout.addStretch(1)
        return page

    def _set_tool(self, tool):
        self.view.tool = tool
        self.view._anchor = None
        self.statusBar().showMessage(f"工具：{tool}。Esc 回到选择。")

    def _undo(self):
        if self.view.doc:
            self.view.doc.undo()
            self.view.update()

    def _redo(self):
        if self.view.doc:
            self.view.doc.redo()
            self.view.update()

    def _delete_sel(self):
        if self.view.doc:
            self.view.doc.delete(self.view.selected)
            self.view.selected.clear()
            self.view.update()

    def new_project(self, module):
        self.module = module
        self.params = {"workshop": workshop_defaults, "frame": frame_defaults, "trestle": trestle_defaults}[module]()
        self.result = None
        self.sheets = []
        self.forms.setCurrentIndex({"workshop": 0, "frame": 1, "trestle": 2}[module])
        self._fill_form()
        self._refresh_tree()
        self.tabs.setCurrentIndex(0)
        self.header_project.setText(self.params.get("name", ""))
        self.statusBar().showMessage("已新建工程。")

    def load_sample(self, name):
        spec = SAMPLES[name]
        self.module = spec["module"]
        self.params = dict(spec["params"])
        self.result = None
        self.sheets = []
        self.forms.setCurrentIndex({"workshop": 0, "frame": 1, "trestle": 2}[self.module])
        self._fill_form()
        self.header_project.setText(self.params.get("name", name))
        self._refresh_tree()
        self.statusBar().showMessage(f"已打开示例：{name}")

    def _fill_form(self):
        p = self.params
        if self.module == "workshop":
            self._set(self.w_name, p.get("name", ""))
            self.w_len.setValue(float(p.get("length_m", 60)))
            self.w_spans.setText(str(p.get("spans", "24")))
            self.w_h.setValue(float(p.get("eave_h_m", 7.5)))
            self.w_slope.setValue(float(p.get("slope", 0.1)))
            self.w_bay.setValue(float(p.get("bay_m", 6)))
            self.w_end.setValue(float(p.get("end_bay_m", 6)))
            self.w_int.setCurrentText(str(int(p.get("intensity", 7))))
            self.w_acc.setCurrentText(f"{float(p.get('acc_g', 0.1)):.2f}")
            self.w_site.setCurrentText(p.get("site", "II"))
            self.w_grp.setCurrentText(str(int(p.get("seismic_group", 2))))
            self.w_w0.setValue(float(p.get("w0", 0.45)))
            self.w_ter.setCurrentText(p.get("terrain", "B"))
            self.w_s0.setValue(float(p.get("s0", 0.4)))
            self.w_gd.setValue(float(p.get("roof_dead", 0.25)))
            self.w_gl.setValue(float(p.get("roof_live", 0.5)))
            self.w_wd.setValue(float(p.get("wall_dead", 0.2)))
            self.w_grade.setCurrentText(p.get("grade", "Q355B"))
            self.w_pur.setValue(float(p.get("purlin_spacing_m", 1.5)))
            self.w_girt.setValue(float(p.get("girt_spacing_m", 1.5)))
            self.w_base.setCurrentIndex(0 if p.get("base", "pinned") == "pinned" else 1)
            self.w_tap.setChecked(bool(p.get("tapered", True)))
            self.w_crane.setChecked(bool(p.get("crane", False)))
            self.w_ct.setValue(float(p.get("crane_t", 10)))
            self.w_rail.setValue(float(p.get("rail_h_m", 6)))
            self.w_op.setCurrentIndex(0 if p.get("crane_op", "ground") == "ground" else 1)
            self.w_wall.setCurrentIndex(0 if p.get("wall_type", "light") == "light" else 1)
            self.w_safe.setCurrentText(p.get("safety", "二级"))
        elif self.module == "frame":
            self.f_name.setText(p.get("name", ""))
            self.f_x.setText(str(p.get("x_spans", "7.2*3")))
            self.f_y.setText(str(p.get("y_spans", "7.2*2")))
            self.f_h.setText(str(p.get("story_heights", "3.6")))
            self.f_fd.setValue(float(p.get("floor_dead", 4)))
            self.f_fl.setValue(float(p.get("floor_live", 2.5)))
            self.f_rd.setValue(float(p.get("roof_dead", 3.5)))
            self.f_rl.setValue(float(p.get("roof_live", 0.5)))
            self.f_s0.setValue(float(p.get("s0", 0.3)))
            self.f_w0.setValue(float(p.get("w0", 0.4)))
            self.f_ter.setCurrentText(p.get("terrain", "B"))
            self.f_int.setCurrentText(str(int(p.get("intensity", 7))))
            self.f_acc.setCurrentText(f"{float(p.get('acc_g', 0.1)):.2f}")
            self.f_site.setCurrentText(p.get("site", "II"))
            self.f_grp.setCurrentText(str(int(p.get("seismic_group", 2))))
            self.f_grade.setCurrentText(p.get("grade", "Q355B"))
            self.f_safe.setCurrentText(p.get("safety", "二级"))
            self.f_brace.setChecked(bool(p.get("brace", False)))
        else:
            self.t_name.setText(p.get("name", ""))
            self.t_spans.setText(str(p.get("spans", "18*4")))
            self.t_w.setValue(float(p.get("width_m", 3.5)))
            self.t_h.setValue(float(p.get("pier_h_m", 8)))
            self.t_dd.setValue(float(p.get("deck_dead", 1.5)))
            self.t_dl.setValue(float(p.get("deck_live", 2)))
            self.t_eq.setValue(float(p.get("equipment_kN_m", 6)))
            self.t_walk.setChecked(bool(p.get("walkway", True)))
            self.t_ww.setValue(float(p.get("walkway_m", 0.9)))
            self.t_s0.setValue(float(p.get("s0", 0.35)))
            self.t_w0.setValue(float(p.get("w0", 0.45)))
            self.t_ter.setCurrentText(p.get("terrain", "B"))
            self.t_int.setCurrentText(str(int(p.get("intensity", 7))))
            self.t_acc.setCurrentText(f"{float(p.get('acc_g', 0.1)):.2f}")
            self.t_site.setCurrentText(p.get("site", "II"))
            self.t_grp.setCurrentText(str(int(p.get("seismic_group", 2))))
            self.t_grade.setCurrentText(p.get("grade", "Q355B"))
            self.t_safe.setCurrentText(p.get("safety", "二级"))

    def _set(self, widget, text):
        widget.setText(text)

    def collect_params(self) -> dict:
        if self.module == "workshop":
            return {
                "name": self.w_name.text().strip() or "未命名厂房",
                "length_m": self.w_len.value(),
                "spans": self.w_spans.text().strip(),
                "eave_h_m": self.w_h.value(),
                "slope": self.w_slope.value(),
                "bay_m": self.w_bay.value(),
                "end_bay_m": self.w_end.value(),
                "intensity": int(self.w_int.currentText()),
                "acc_g": float(self.w_acc.currentText()),
                "site": self.w_site.currentText(),
                "seismic_group": int(self.w_grp.currentText()),
                "w0": self.w_w0.value(),
                "terrain": self.w_ter.currentText(),
                "s0": self.w_s0.value(),
                "roof_dead": self.w_gd.value(),
                "roof_live": self.w_gl.value(),
                "wall_dead": self.w_wd.value(),
                "grade": self.w_grade.currentText(),
                "purlin_spacing_m": self.w_pur.value(),
                "girt_spacing_m": self.w_girt.value(),
                "base": self.w_base.currentData(),
                "tapered": self.w_tap.isChecked(),
                "crane": self.w_crane.isChecked(),
                "crane_t": self.w_ct.value(),
                "rail_h_m": self.w_rail.value(),
                "crane_op": self.w_op.currentData(),
                "wall_type": self.w_wall.currentData(),
                "safety": self.w_safe.currentText(),
            }
        if self.module == "frame":
            return {
                "name": self.f_name.text().strip() or "未命名钢框架",
                "x_spans": self.f_x.text().strip(),
                "y_spans": self.f_y.text().strip(),
                "story_heights": self.f_h.text().strip(),
                "floor_dead": self.f_fd.value(),
                "floor_live": self.f_fl.value(),
                "roof_dead": self.f_rd.value(),
                "roof_live": self.f_rl.value(),
                "s0": self.f_s0.value(),
                "w0": self.f_w0.value(),
                "terrain": self.f_ter.currentText(),
                "intensity": int(self.f_int.currentText()),
                "acc_g": float(self.f_acc.currentText()),
                "site": self.f_site.currentText(),
                "seismic_group": int(self.f_grp.currentText()),
                "grade": self.f_grade.currentText(),
                "safety": self.f_safe.currentText(),
                "brace": self.f_brace.isChecked(),
            }
        return {
            "name": self.t_name.text().strip() or "未命名栈桥",
            "spans": self.t_spans.text().strip(),
            "width_m": self.t_w.value(),
            "pier_h_m": self.t_h.value(),
            "deck_dead": self.t_dd.value(),
            "deck_live": self.t_dl.value(),
            "equipment_kN_m": self.t_eq.value(),
            "walkway": self.t_walk.isChecked(),
            "walkway_m": self.t_ww.value(),
            "s0": self.t_s0.value(),
            "w0": self.t_w0.value(),
            "terrain": self.t_ter.currentText(),
            "intensity": int(self.t_int.currentText()),
            "acc_g": float(self.t_acc.currentText()),
            "site": self.t_site.currentText(),
            "seismic_group": int(self.t_grp.currentText()),
            "grade": self.t_grade.currentText(),
            "safety": self.t_safe.currentText(),
        }

    def calculate(self):
        self.params = self.collect_params()
        try:
            self.result, self.sheets = build_project(self.module, self.params)
        except InputError as exc:
            QMessageBox.warning(self, "参数没有通过检查", "\n".join(exc.errors))
            self.statusBar().showMessage("参数有误。")
            return
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "计算没有完成", str(exc))
            self.statusBar().showMessage("计算失败。")
            return
        self._show_result()
        self.tabs.setCurrentIndex(2)
        state = "全部验算通过" if self.result.get("ok") else "有构件或变形超过限值"
        self.statusBar().showMessage(f"计算完成，{state}。用钢量 {self.result['totals']['steel_kg']/1000:.2f} t。")

    def _show_result(self):
        r = self.result
        self.header_project.setText(r["project_name"])
        members = [m for m in r["members"] if m["role"] != "sag"]
        self.calc_table.setRowCount(len(members))
        for i, m in enumerate(members):
            vals = [m["name"], m["section"], f"{m['N_kN']:.1f}", f"{m['M_kNm']:.1f}", f"{m['util']:.3f}", m["governing"]]
            for c, v in enumerate(vals):
                item = QTableWidgetItem(v)
                if c == 4:
                    u = m["util"]
                    item.setBackground(QColor("#d9ead3") if u <= 0.9 else QColor("#fff2cc") if u <= 1 else QColor("#f4cccc"))
                self.calc_table.setItem(i, c, item)
        lines = []
        if r.get("warnings"):
            lines.append("需要注意：")
            lines += ["- " + w for w in r["warnings"]]
        lines.append("")
        lines += r["assumptions"]
        lines.append("")
        lines += r["report"][:40]
        self.calc_text.setPlainText("\n".join(lines))
        self.model_text.setPlainText("\n".join(r["assumptions"] + ["", f"平衡误差 {r.get('equilibrium_error', 0):.3%}", f"用钢量 {r['totals']['steel_kg']/1000:.2f} t"]))
        self.prop.setPlainText(self._summary())
        self._fill_sheets()
        self._refresh_tree()

    def _summary(self):
        if not self.result:
            return "还没有计算结果。"
        r = self.result
        bits = [r["project_name"], f"模块 {r['module']}", f"验算 {'通过' if r['ok'] else '有超限'}"]
        loads = r.get("loads") or {}
        for k, v in loads.items():
            if isinstance(v, float):
                bits.append(f"{k} = {v:.4g}")
        return "\n".join(bits)

    def generate_drawings(self):
        if not self.result:
            self.calculate()
            if not self.result:
                return
        # 重新出图会覆盖手工修改
        self.result, self.sheets = build_project(self.module, self.params)
        self._show_result()
        self.tabs.setCurrentIndex(3)
        self.statusBar().showMessage(f"已生成 {len(self.sheets)} 张图纸。")

    def _fill_sheets(self):
        self.sheet_list.blockSignals(True)
        self.sheet_list.clear()
        for s in self.sheets:
            self.sheet_list.addItem(f"{s.number}  {s.name}")
        self.sheet_list.blockSignals(False)
        if self.sheets:
            self.sheet_list.setCurrentRow(0)
            self.view.set_document(self.sheets[0])

    def _show_sheet(self, row):
        if 0 <= row < len(self.sheets):
            self.view.set_document(self.sheets[row])
            self.prop.setPlainText(f"{self.sheets[row].number} {self.sheets[row].name}\n比例 1:{self.sheets[row].scale_denom}\n图元 {len(self.sheets[row].entities)} 个")

    def _refresh_tree(self):
        self.tree.clear()
        root = QTreeWidgetItem([self.params.get("name", "工程")])
        root.addChild(QTreeWidgetItem(["参数"]))
        root.addChild(QTreeWidgetItem(["计算结果"]))
        drawings = QTreeWidgetItem(["施工图"])
        for s in self.sheets:
            drawings.addChild(QTreeWidgetItem([f"{s.number} {s.name}"]))
        root.addChild(drawings)
        self.tree.addTopLevelItem(root)
        self.tree.expandAll()

    def _tree_clicked(self, item, _col):
        text = item.text(0)
        if text == "参数":
            self.tabs.setCurrentIndex(0)
        elif text == "计算结果":
            self.tabs.setCurrentIndex(2)
        elif text.startswith("结施"):
            self.tabs.setCurrentIndex(3)
            for i, s in enumerate(self.sheets):
                if text.startswith(s.number):
                    self.sheet_list.setCurrentRow(i)
                    break

    def save_project_as(self):
        path, _ = QFileDialog.getSaveFileName(self, "保存工程", "工程.gtsproj", "钢构图算工程 (*.gtsproj)")
        if not path:
            return
        self.params = self.collect_params()
        save_project(path, self.module, self.params, self.result, self.sheets)
        self.statusBar().showMessage(f"已保存 {path}")

    def open_project(self):
        path, _ = QFileDialog.getOpenFileName(self, "打开工程", "", "钢构图算工程 (*.gtsproj)")
        if not path:
            return
        module, params, result, sheets = load_project(path)
        self.module = module
        self.params = params
        self.result = result
        self.sheets = sheets
        self.forms.setCurrentIndex({"workshop": 0, "frame": 1, "trestle": 2}[module])
        self._fill_form()
        if result:
            self._show_result()
        else:
            self._refresh_tree()
        self.statusBar().showMessage(f"已打开 {path}")

    def export_dxf(self):
        if not self.sheets:
            self.generate_drawings()
            if not self.sheets:
                return
        folder = QFileDialog.getExistingDirectory(self, "选择 DXF 输出文件夹")
        if not folder:
            return
        self._write_dxf(Path(folder))

    def _write_dxf(self, folder: Path):
        folder.mkdir(parents=True, exist_ok=True)
        paths = []
        for s in self.sheets:
            paths.append(export_dxf(s, folder / f"{s.number}_{s.name}.dxf"))
        self.statusBar().showMessage(f"已写出 {len(paths)} 个 DXF。")
        return paths

    def export_pdf_drawings(self):
        if not self.sheets:
            self.generate_drawings()
            if not self.sheets:
                return
        path, _ = QFileDialog.getSaveFileName(self, "图纸 PDF", "施工图.pdf", "PDF (*.pdf)")
        if path:
            export_drawing_pdf(self.sheets, path)
            self.statusBar().showMessage(f"已写出 {path}")

    def export_pdf_report(self):
        if not self.result:
            self.calculate()
            if not self.result:
                return
        path, _ = QFileDialog.getSaveFileName(self, "计算书 PDF", "计算书.pdf", "PDF (*.pdf)")
        if path:
            export_report_pdf(self.result["report"], path, self.result["project_name"] + " 计算书")
            self.statusBar().showMessage(f"已写出 {path}")

    def print_preview(self):
        if not self.sheets:
            self.generate_drawings()
            if not self.sheets:
                return
        dlg = QDialog(self)
        dlg.setWindowTitle("打印预览")
        dlg.resize(1000, 700)
        layout = QVBoxLayout(dlg)
        view = DrawingView()
        view.set_document(self.sheets[self.sheet_list.currentRow() if self.sheet_list.currentRow() >= 0 else 0])
        view.tool = "select"
        layout.addWidget(QLabel(f"{view.doc.number}  {view.doc.name}    纸张 {view.doc.paper}    比例 1:{view.doc.scale_denom}"))
        layout.addWidget(view, 1)
        dlg.show()
        view.fit()
        dlg.exec()

    def show_library(self):
        SectionLibraryDialog(self).exec()

    def about(self):
        QMessageBox.information(
            self,
            "关于钢构图算",
            "钢构图算 GTS "
            + __version__
            + "\n\n面向门式刚架厂房、多层钢框架和钢栈桥的计算与施工图。"
            + "\n计算依据 GB 55001-2021、GB/T 50011-2010（2024 年版）、GB 50009-2012、GB 50017-2017、GB 51022-2015。"
            + "\n变截面刚度、风振和部分节点按程序内标明的简化方法。"
            + "\n正式施工图应由注册结构工程师审核。",
        )


def main():
    import sys

    app = QApplication(sys.argv)
    # 安装包自带字体。Windows 上通常没有文泉驿，不注册时界面会退回无中文的默认字体。
    font_file = Path(__file__).resolve().parent / "resources" / "fonts" / "wqy-microhei.ttc"
    if font_file.is_file():
        QFontDatabase.addApplicationFont(str(font_file))
    app.setFont(QFont("WenQuanYi Micro Hei", 10))
    app.setStyleSheet(APP_QSS)
    win = MainWindow()
    win.show()
    return app.exec()
