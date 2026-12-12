"""이력 화면 (docs/UI_설계.md 8장)."""

from __future__ import annotations

import getpass
import os
from pathlib import Path

import cv2
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget

from roottech.storage import HistoryRow, period_start
from roottech.ui import widgets as W
from roottech.ui.context import AppContext
from roottech.ui.imageview import ImageView
from roottech.ui.style import GAP, TOUCH

PER_PAGE = 3
WIDTHS = [115, 0, 80, 85, 70, 70, 60, 60]
TITLES = ["일시", "품목", "가이드", "최대 외경", "높이", "입구", "전송", "이미지"]
PERIODS = [("today", "오늘"), ("7d", "7일"), ("all", "전체")]


def usb_mounts() -> list[Path]:
    """꽂힌 USB 메모리 (우분투 자동 마운트 위치 /media/<사용자>/*)."""
    base = Path("/media") / getpass.getuser()
    if not base.exists():
        return []
    return [p for p in sorted(base.iterdir()) if p.is_dir() and os.access(p, os.W_OK)]


class HistoryScreen(QWidget):
    def __init__(self, ctx: AppContext):
        super().__init__()
        self.ctx = ctx
        self.page = 0
        self.period = "today"
        self.only_current = False
        self.rows_data: list[HistoryRow] = []

        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(8)
        top = QHBoxLayout()
        top.setSpacing(GAP)
        self.period_btns = {}
        for key, name in PERIODS:
            b = W.button(name, w=110, checkable=True)
            b.clicked.connect(lambda _=False, k=key: self._set_period(k))
            self.period_btns[key] = b
            top.addWidget(b)
        self.b_prod = W.button("", w=210, checkable=True)
        self.b_prod.clicked.connect(self._toggle_product)
        top.addWidget(self.b_prod)
        top.addStretch(1)
        self.b_export = W.button("USB로\n내보내기", w=200)
        self.b_export.clicked.connect(self.export)
        top.addWidget(self.b_export)
        lay.addLayout(top)

        mid = QHBoxLayout()
        mid.setSpacing(GAP)
        col = QVBoxLayout()
        col.setSpacing(0)
        col.addWidget(W.header_row(TITLES, WIDTHS))
        self.rows = []
        for _ in range(PER_PAGE):
            b = W.RowButton(WIDTHS, height=TOUCH, font=20)
            b.setCheckable(False)
            b.clicked.connect(lambda _=False, b=b: self._open(b))
            col.addWidget(b)
            col.addSpacing(4)
            self.rows.append(b)
        col.addStretch(1)
        mid.addLayout(col, 1)
        nav = QVBoxLayout()
        self.b_up = W.button("▲", w=TOUCH)
        self.b_down = W.button("▼", w=TOUCH)
        self.b_up.clicked.connect(lambda: self._go(-1))
        self.b_down.clicked.connect(lambda: self._go(1))
        # 쪽 정보는 ▲ ▼ 사이에 둔다 (표 아래에 둘 높이가 없다)
        self.info = W.label("", "Muted", wrap=True, align=Qt.AlignCenter)
        self.info.setFixedWidth(TOUCH)
        self.info.setStyleSheet("font-size: 17px;")
        nav.addWidget(self.b_up)
        nav.addStretch(1)
        nav.addWidget(self.info)
        nav.addStretch(1)
        nav.addWidget(self.b_down)
        mid.addLayout(nav)
        lay.addLayout(mid, 1)

        ctx.lock_changed.connect(lambda _: self._buttons())
        ctx.product_changed.connect(self.reload)

    def set_active(self, on: bool):
        if on:
            self.reload()

    def _set_period(self, k):
        self.period = k
        self.page = 0
        self.reload()

    def _toggle_product(self):
        self.only_current = not self.only_current
        self.page = 0
        self.reload()

    def _go(self, d):
        self.page = max(0, min(self.page + d, self._pages() - 1))
        self._fill()

    def _pages(self):
        return max(1, (len(self.rows_data) + PER_PAGE - 1) // PER_PAGE)

    def reload(self):
        cur = self.ctx.products.current_no
        prod = cur if self.only_current and cur else None
        self.rows_data = self.ctx.history.query(period_start(self.period), prod)
        self._fill()

    def _fill(self):
        self.page = min(self.page, self._pages() - 1)
        start = self.page * PER_PAGE
        f = lambda v: "-" if v is None else f"{v:.1f}"
        for i, b in enumerate(self.rows):
            k = start + i
            if k < len(self.rows_data):
                r = self.rows_data[k]
                sent = "성공" if r.sent == "성공" else ("실패" if r.sent.startswith("실패") else "안 함")
                b.set_cells([r.time.strftime("%m-%d %H:%M"), f"{r.product_no or ''} {r.product_name}".strip() or "-",
                             f(r.guide_d), f(r.max_od), f(r.height), f(r.neck_d), sent,
                             "있음" if r.image and (self.ctx.history.img_dir / r.image).exists() else "-"])
                b.setProperty("idx", k)
                b.setVisible(True)
            else:
                b.setVisible(False)
        n = len(self.rows_data)
        self.info.setText(f"{self.page + 1} / {self._pages()} 쪽\n{n}건\n\n줄을 누르면\n상세 보기" if n
                          else "기록이 없습니다")
        self.b_up.setEnabled(self.page > 0)
        self.b_down.setEnabled(self.page < self._pages() - 1)
        self._buttons()

    def _buttons(self):
        for k, b in self.period_btns.items():
            b.setChecked(k == self.period)
        p = self.ctx.products.current
        self.b_prod.setChecked(self.only_current)
        self.b_prod.setText(f"품목: {p.no}번만" if self.only_current and p else "품목: 전체")
        self.b_prod.setEnabled(p is not None)
        self.b_export.setEnabled(self.ctx.unlocked)

    def _open(self, b):
        r = self.rows_data[b.property("idx")]
        HistoryDetail(self, self.ctx, r).exec()

    def export(self):
        if not self.ctx.unlocked:
            return
        mounts = usb_mounts()
        if not mounts:
            W.message(self, "USB로 내보내기", "USB 메모리를 찾지 못했습니다. 꽂은 뒤 다시 누르세요.")
            return
        dest = mounts[0]
        if len(mounts) > 1:
            dest = W.ask_choice(self, "어느 USB에 저장할까요?", [(p.name, p) for p in mounts])
            if dest is None:
                return
        name = dict(PERIODS)[self.period]
        if not W.confirm(self, "USB로 내보내기", f"{name} 기간의 측정 기록과 이미지를\n{dest} 에 복사합니다."):
            return
        try:
            n = self.ctx.history.export(dest, period_start(self.period))
            os.sync()
            W.message(self, "USB로 내보내기", f"{n}건을 복사했습니다. 이제 USB를 뽑아도 됩니다.")
        except OSError as e:
            W.message(self, "USB로 내보내기", f"복사하지 못했습니다: {e}")


class HistoryDetail(W.TouchDialog):
    def __init__(self, parent, ctx: AppContext, r: HistoryRow):
        super().__init__(parent, 1000, 740)
        lay = QHBoxLayout()
        view = ImageView(400, 560)
        img, ov = ctx.history.load_image(r.image)
        if img is not None:
            small = cv2.resize(img, (view.width(), int(img.shape[0] * view.width() / img.shape[1])),
                               interpolation=cv2.INTER_AREA)
            view.set_frame(small, (img.shape[1], img.shape[0]), ov)
        else:
            view.placeholder = "이미지 없음 (오래된 이미지는 지워집니다)"
        lay.addWidget(view)
        info = QVBoxLayout()
        info.addWidget(W.label(f"{r.time:%Y-%m-%d %H:%M:%S}", "Title"))
        info.addWidget(W.label(f"품목 {r.product_no or '-'} {r.product_name}"))
        f = lambda v: "-" if v is None else f"{v:.1f} mm"
        for name, v in (("가이드 지름", r.guide_d), ("최대 외경", r.max_od), ("전체 높이", r.height), ("입구 지름", r.neck_d)):
            row = QHBoxLayout()
            row.addWidget(W.label(name))
            row.addStretch(1)
            row.addWidget(W.label(f(v), "ValueSmall"))
            info.addLayout(row)
        if r.guide_h is not None:
            info.addWidget(W.label(f"가이드 높이 {r.guide_h:g} mm", "Muted"))
        dev = f" (편차 {r.pin_dev:+.2f} %)" if r.pin_dev is not None else ""
        info.addWidget(W.label(f"기준 핀 {r.pin}{dev}"))
        sent = r.sent + (f"  {r.sent_value:.1f} mm  {r.sent_time}" if r.sent_value is not None and r.sent != "안 함" else "")
        info.addWidget(W.label(f"PLC 전송: {sent}", wrap=True))
        info.addStretch(1)
        close = W.button("닫기", w=240)
        close.clicked.connect(self.accept)
        h = QHBoxLayout()
        h.addStretch(1)
        h.addWidget(close)
        info.addLayout(h)
        lay.addSpacing(GAP)
        lay.addLayout(info, 1)
        self.body.addLayout(lay)
