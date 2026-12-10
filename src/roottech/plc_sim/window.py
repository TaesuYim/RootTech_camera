"""PLC 시뮬레이터 창 (PC 모니터에서 마우스로 쓰는 개발 도구). 사양서 6장."""

from __future__ import annotations

import time

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from roottech.plc_map import PlcMapError
from roottech.plc_sim.server import PlcSimulator

COL_LABEL, COL_ADDR, COL_REG, COL_RAW, COL_VALUE, COL_ASSUMED = range(6)


class GuideBar(QWidget):
    """가이드 현재 위치와 목표를 막대로 보여 준다."""

    def __init__(self, lo: float, hi: float):
        super().__init__()
        self.lo, self.hi = lo, hi
        self.cur: float | None = None
        self.target: float | None = None
        self.setMinimumHeight(70)

    def set_values(self, cur, target):
        self.cur, self.target = cur, target
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        x0, x1, y = 10, w - 10, h / 2
        p.setPen(QPen(QColor("#888"), 6))
        p.drawLine(x0, y, x1, y)

        def xpos(v):
            v = min(max(v, self.lo), self.hi)
            return x0 + (v - self.lo) / (self.hi - self.lo) * (x1 - x0)

        p.setPen(QColor("#444"))
        p.drawText(QRectF(x0, y + 8, 60, 20), Qt.AlignLeft, f"{self.lo:g}")
        p.drawText(QRectF(x1 - 60, y + 8, 60, 20), Qt.AlignRight, f"{self.hi:g} mm")
        if self.target is not None:
            p.setPen(QPen(QColor("#d08000"), 2, Qt.DashLine))
            xt = xpos(self.target)
            p.drawLine(xt, y - 22, xt, y + 22)
        if self.cur is not None:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#1060c0"))
            xc = xpos(self.cur)
            p.drawRect(QRectF(xc - 5, y - 18, 10, 36))
            p.setPen(QColor("#1060c0"))
            p.drawText(QRectF(xc - 50, 0, 100, 16), Qt.AlignCenter, f"{self.cur:.1f}")


class SimWindow(QWidget):
    def __init__(self, sim: PlcSimulator):
        super().__init__()
        self.sim = sim
        self.setWindowTitle(f"PLC 시뮬레이터 — {sim.host}:{sim.port}")
        self.resize(1200, 780)
        self._editing = False
        self._log_count = 0
        self._warn_count = 0

        # ---- 위: 서버 상태
        self.status = QLabel()
        self.status.setFont(QFont(self.font().family(), 11))
        self.btn_server = QPushButton("서버 정지")
        self.btn_server.clicked.connect(self._toggle_server)
        top = QHBoxLayout()
        top.addWidget(self.status, 1)
        top.addWidget(self.btn_server)

        # ---- 가운데: 레지스터 표
        items = list(sim.map.items.values())
        self.keys = [it.key for it in items]
        self.table = QTableWidget(len(items), 6)
        self.table.setHorizontalHeaderLabels(["이름", "D주소", "레지스터", "원시값(워드)", "변환값", "가정"])
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(COL_LABEL, QHeaderView.Stretch)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed)
        for row, it in enumerate(items):
            regs = sim.map.registers_of(it)
            assumed = "주소 가정" if it.assumed else ("배율 가정" if it.assumed_scale else "")
            direction = {"to_plc": " ← 비전", "from_plc": " → 비전"}.get(it.dir or "", "")
            cells = [it.label + direction, it.addr, f"{regs[0]}" + (f"~{regs[-1]}" if len(regs) > 1 else ""),
                     "", "", assumed]
            for col, text in enumerate(cells):
                c = QTableWidgetItem(text)
                if col not in (COL_RAW, COL_VALUE):
                    c.setFlags(c.flags() & ~Qt.ItemIsEditable)
                if it.any_assumed:
                    c.setForeground(QColor("#888"))
                self.table.setItem(row, col, c)
        self.table.itemChanged.connect(self._on_edit)
        self.table.itemDoubleClicked.connect(lambda *_: setattr(self, "_editing", True))

        # ---- 오른쪽: 가이드, 오류 주입
        self.guide = GuideBar(*sim.guide_range)
        self.guide_label = QLabel()
        self.chk_auto = QCheckBox("자동선택 (guide_auto = 1)")
        self.chk_auto.toggled.connect(lambda on: self._set_value("guide_auto", 1 if on else 0))
        g_box = QGroupBox("용기 가이드")
        gl = QVBoxLayout(g_box)
        gl.addWidget(self.guide)
        gl.addWidget(self.guide_label)
        if "guide_auto" in sim.map.items:
            gl.addWidget(self.chk_auto)

        f_box = QGroupBox("오류 주입")
        fl = QVBoxLayout(f_box)
        b = QPushButton("연결 끊기")
        b.clicked.connect(sim.disconnect_clients)
        fl.addWidget(b)
        row = QHBoxLayout()
        self.spin_delay = QSpinBox()
        self.spin_delay.setRange(0, 10000)
        self.spin_delay.setSuffix(" ms")
        self.spin_delay.setSingleStep(100)
        self.spin_delay.valueChanged.connect(sim.set_delay)
        row.addWidget(QLabel("응답 지연"))
        row.addWidget(self.spin_delay)
        fl.addLayout(row)
        row = QHBoxLayout()
        self.spin_silent = QSpinBox()
        self.spin_silent.setRange(1, 600)
        self.spin_silent.setValue(10)
        self.spin_silent.setSuffix(" 초")
        b = QPushButton("무응답 시작")
        b.clicked.connect(lambda: sim.set_no_response(self.spin_silent.value()))
        row.addWidget(b)
        row.addWidget(self.spin_silent)
        fl.addLayout(row)
        row = QHBoxLayout()
        self.cmb_reject = QComboBox()
        for it in items:
            if it.dir == "to_plc":
                self.cmb_reject.addItem(f"{it.addr} {it.label}", it.key)
        self.chk_reject = QCheckBox("쓰기 거부 (예외 04)")
        self.chk_reject.toggled.connect(self._toggle_reject)
        row.addWidget(self.chk_reject)
        row.addWidget(self.cmb_reject, 1)
        fl.addLayout(row)
        self.chk_stuck = QCheckBox("가이드 멈춤")
        self.chk_stuck.toggled.connect(sim.set_guide_stuck)
        fl.addWidget(self.chk_stuck)
        b = QPushButton("오류 주입 모두 해제")
        b.clicked.connect(self._clear_faults)
        fl.addWidget(b)

        right = QVBoxLayout()
        right.addWidget(g_box)
        right.addWidget(f_box)
        right.addStretch(1)
        right_w = QWidget()
        right_w.setLayout(right)
        right_w.setFixedWidth(380)

        mid = QHBoxLayout()
        mid.addWidget(self.table, 1)
        mid.addWidget(right_w)
        mid_w = QWidget()
        mid_w.setLayout(mid)

        # ---- 아래: 요청 기록
        self.log_view = QPlainTextEdit(readOnly=True)
        self.log_view.setMaximumBlockCount(200)
        self.log_view.setFont(QFont("monospace", 9))
        self.warn_view = QPlainTextEdit(readOnly=True)
        self.warn_view.setMaximumBlockCount(200)
        self.warn_view.setFont(QFont("monospace", 9))
        btn_clear = QPushButton("기록 지우기")
        btn_clear.clicked.connect(self._clear_log)
        logs = QHBoxLayout()
        lv = QVBoxLayout()
        lv.addWidget(QLabel("요청 기록 (최근 200줄)"))
        lv.addWidget(self.log_view)
        wv = QVBoxLayout()
        wv.addWidget(QLabel("알림 (연결, 경고, 범위 밖)"))
        wv.addWidget(self.warn_view)
        wv.addWidget(btn_clear)
        logs.addLayout(lv, 3)
        logs.addLayout(wv, 2)
        logs_w = QWidget()
        logs_w.setLayout(logs)

        split = QSplitter(Qt.Vertical)
        split.addWidget(mid_w)
        split.addWidget(logs_w)
        split.setSizes([480, 260])

        lay = QVBoxLayout(self)
        lay.addLayout(top)
        lay.addWidget(split, 1)

        self.timer = QTimer(self, interval=100)
        self.timer.timeout.connect(self.refresh)
        self.timer.start()
        self.refresh()

    # ------------------------------------------------------------------
    def refresh(self):
        sim = self.sim
        last = time.strftime("%H:%M:%S", time.localtime(sim.last_request)) if sim.last_request else "-"
        state = "실행 중" if sim.running else "정지"
        self.status.setText(f"서버 {state}  |  {sim.host}:{sim.port}  |  국번 {sim.map.conversion.unit_id}  |  "
                            f"연결 {sim.client_count}  |  마지막 요청 {last}  |  "
                            f"워드 순서 {sim.map.conversion.word_order}, d_offset {sim.map.conversion.d_offset}")
        self.btn_server.setText("서버 정지" if sim.running else "서버 시작")

        if not self._editing and self.table.state() != QAbstractItemView.EditingState:
            self.table.blockSignals(True)
            for row, key in enumerate(self.keys):
                it = sim.map[key]
                words = sim.get_words(key)
                self.table.item(row, COL_RAW).setText(", ".join(str(w) for w in words))
                self.table.item(row, COL_VALUE).setText(
                    sim.map.format_value(it, sim.get(key)) + (f" {it.unit}" if it.unit and it.unit != "raw" else ""))
            self.table.blockSignals(False)

        if "guide_pos" in sim.map.items:
            cur, tgt = sim.get("guide_pos"), sim.guide_target
            self.guide.set_values(cur, tgt)
            txt = f"현재 {cur:.1f} mm"
            txt += f"  →  목표 {tgt:.1f} mm" if tgt is not None else "  (정지)"
            if sim.faults.guide_stuck:
                txt += "  [멈춤 오류]"
            self.guide_label.setText(txt)
        if "guide_auto" in sim.map.items:
            self.chk_auto.blockSignals(True)
            self.chk_auto.setChecked(sim.get("guide_auto") == 1)
            self.chk_auto.blockSignals(False)

        with sim._lock:
            entries, total = list(sim.log), sim.log_total
            warns, wtotal = list(sim.warnings), sim.warn_total
        for e in entries[len(entries) - min(total - self._log_count, len(entries)):]:
            self.log_view.appendPlainText(e.format())
        self._log_count = total
        for w in warns[len(warns) - min(wtotal - self._warn_count, len(warns)):]:
            self.warn_view.appendPlainText(w)
        self._warn_count = wtotal

    def _on_edit(self, cell: QTableWidgetItem):
        self._editing = False
        key = self.keys[cell.row()]
        text = cell.text().strip()
        try:
            if cell.column() == COL_RAW:
                words = [int(t) for t in text.replace(" ", "").split(",")]
                if len(words) != self.sim.map[key].nregs:
                    raise ValueError(f"워드 {self.sim.map[key].nregs}개를 쉼표로 적으세요")
                self.sim.set_words(key, words)
            elif cell.column() == COL_VALUE:
                self.sim.set(key, float(text.split()[0]))
        except (ValueError, PlcMapError) as e:
            QMessageBox.warning(self, "값 오류", str(e))
        self.refresh()

    def _set_value(self, key, value):
        try:
            self.sim.set(key, value)
        except PlcMapError as e:
            QMessageBox.warning(self, "값 오류", str(e))

    def _toggle_server(self):
        if self.sim.running:
            self.sim.stop_server()
        else:
            try:
                self.sim.start_server()
            except OSError as e:
                QMessageBox.warning(self, "서버 시작 실패", str(e))

    def _toggle_reject(self, on):
        self.sim.set_reject_write(None)
        if on and self.cmb_reject.currentData():
            self.sim.set_reject_write(self.cmb_reject.currentData(), True)

    def _clear_faults(self):
        self.spin_delay.setValue(0)
        self.sim.set_no_response(0)
        self.chk_reject.setChecked(False)
        self.chk_stuck.setChecked(False)
        self.sim.set_reject_write(None)
        self.sim.set_guide_stuck(False)

    def _clear_log(self):
        self.sim.clear_log()
        self.log_view.clear()
        self.warn_view.clear()
        self._log_count = 0
        self._warn_count = 0

    def closeEvent(self, e):
        self.timer.stop()
        super().closeEvent(e)
