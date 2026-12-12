"""알람 이력 화면. 충진기 HMI의 [알람 이력]처럼 장치 끊김·복구, 측정 실패, 기준 핀 실패,
PLC 전송 실패를 새것부터 보여 준다. 표 줄은 보기만 하고 누르지 않는다 (장갑 규칙은 버튼에만 적용)."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QVBoxLayout, QWidget

from roottech.ui import widgets as W
from roottech.ui.context import AppContext
from roottech.ui.style import GAP, GAP_TIGHT, TOUCH

ROWS = 11
ROW_H = 44
KIND_COLOR = {"발생": "#ff5252", "측정": "#ff5252", "핀": "#ff5252", "전송": "#ff5252",
              "경고": "#ffb300", "복구": "#43d36b"}


class AlarmScreen(QWidget):
    def __init__(self, ctx: AppContext):
        super().__init__()
        self.ctx = ctx
        self.page = 0
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(GAP)

        table = QGridLayout()
        table.setSpacing(0)
        widths = (190, 80, 0)
        for c, (t, w) in enumerate(zip(("일시", "구분", "내용"), widths)):
            table.addWidget(W.cell(t, head=True, w=w or None, h=ROW_H), 0, c)
        self.cells = []
        for r in range(ROWS):
            row = []
            for c, w in enumerate(widths):
                lb = W.cell("", w=w or None, h=ROW_H,
                            align=(Qt.AlignLeft | Qt.AlignVCenter) if c == 2 else Qt.AlignCenter)
                table.addWidget(lb, r + 1, c)
                row.append(lb)
            self.cells.append(row)
        table.setColumnStretch(2, 1)
        left = QVBoxLayout()
        left.addLayout(table)
        self.info = W.label("", "Muted")
        left.addWidget(self.info)
        left.addStretch(1)
        lay.addLayout(left, 1)

        side = QVBoxLayout()
        side.setSpacing(GAP_TIGHT)
        self.b_up = W.button("▲", w=TOUCH + 40)
        self.b_down = W.button("▼", w=TOUCH + 40)
        self.b_new = W.button("최신으로", w=TOUCH + 40)
        self.b_clear = W.button("전체 지우기", w=TOUCH + 40, danger=True)
        for b in (self.b_up, self.b_down):
            b.setStyleSheet("font-size: 34px;")
        self.b_up.clicked.connect(lambda: self._go(-1))
        self.b_down.clicked.connect(lambda: self._go(1))
        self.b_new.clicked.connect(lambda: self._go(-10**6))
        self.b_clear.clicked.connect(self.clear)
        side.addWidget(self.b_up)
        side.addWidget(self.b_down)
        side.addWidget(self.b_new)
        side.addStretch(1)
        side.addWidget(self.b_clear)
        lay.addLayout(side)

        ctx.alarms_changed.connect(self.refresh)
        ctx.lock_changed.connect(lambda _: self.refresh())
        self.refresh()

    def set_active(self, on: bool):
        if on:
            self.refresh()

    def _pages(self) -> int:
        return max(1, (len(self.ctx.alarms.rows) + ROWS - 1) // ROWS)

    def _go(self, d: int):
        self.page = min(max(self.page + d, 0), self._pages() - 1)
        self.refresh()

    def refresh(self):
        rows = self.ctx.alarms.recent()
        self.page = min(self.page, self._pages() - 1)
        part = rows[self.page * ROWS:(self.page + 1) * ROWS]
        for i, cells in enumerate(self.cells):
            if i < len(part):
                a = part[i]
                cells[0].setText(a.time.strftime("%m-%d %H:%M:%S"))
                cells[1].setText(a.kind)
                cells[1].setStyleSheet(f"background: #202122; color: {KIND_COLOR.get(a.kind, '#ffffff')}; "
                                       "font-weight: bold; border: 1px solid #5a5d60;")
                cells[2].setText(a.text)
                cells[2].setToolTip(a.text)
            else:
                for c in cells:
                    c.setText("")
                cells[1].setStyleSheet("")
        n = len(rows)
        self.info.setText(f"{self.page + 1} / {self._pages()} 쪽   알람 {n}건 (최근 {self.ctx.alarms.max_rows}건까지 보관)"
                          if n else "알람이 없습니다")
        self.b_up.setEnabled(self.page > 0)
        self.b_new.setEnabled(self.page > 0)
        self.b_down.setEnabled(self.page < self._pages() - 1)
        self.b_clear.setEnabled(self.ctx.unlocked and n > 0)

    def clear(self):
        if W.confirm(self, "알람 이력 지우기", "알람 이력을 모두 지웁니다.", ok_text="지우기", danger=True):
            self.ctx.alarms.clear()
            self.page = 0
            self.refresh()
