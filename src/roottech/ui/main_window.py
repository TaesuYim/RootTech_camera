"""주 창 1024×768: 탭 바(위, 132) + 본문(584) + 상태 바(아래, 52). docs/UI_설계.md 3장.

모양은 충진기 HMI와 맞춘다: 위쪽 검은 입체 탭, 선택한 탭은 주황, 회색 점무늬 바탕.
"""

from __future__ import annotations

import time

from PySide6.QtCore import QEvent, QObject, Qt, QTimer
from PySide6.QtWidgets import QHBoxLayout, QLabel, QMainWindow, QStackedWidget, QVBoxLayout, QWidget

from roottech.ui import widgets as W
from roottech.ui.context import AppContext
from roottech.ui.style import BAD, OK, SIM, STATUS_H, TABBAR_H, WARN

COLORS = {"ok": OK, "bad": BAD, "warn": WARN, "sim": SIM, "off": "#d0d0d0"}   # off: 조명 꺼짐 (회색, 오류 아님)


class StatusBar(QWidget):
    def __init__(self, ctx: AppContext, on_lock):
        super().__init__()
        self.ctx = ctx
        self.setObjectName("StatusBar")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setFixedHeight(STATUS_H)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 0, 4, 0)
        lay.setSpacing(6)
        self.product = QLabel()
        self.product.setStyleSheet("font-weight: bold;")
        lay.addWidget(self.product, 1)
        self.dev_btns = {}
        for key, name in (("camera", "카메라"), ("light", "조명"), ("plc", "PLC")):
            b = W.button(name, h=STATUS_H - 4)
            b.setMinimumWidth(60)
            b.setFixedWidth(180 if key != "plc" else 220)
            b.clicked.connect(lambda _=False, k=key, n=name: self._explain(k, n))
            self.dev_btns[key] = (b, name)
            lay.addWidget(b)
        self.clock = QLabel()
        self.clock.setFixedWidth(64)
        self.clock.setAlignment(Qt.AlignCenter)
        lay.addWidget(self.clock)
        self.lock_btn = W.button("", h=STATUS_H - 4)
        self.lock_btn.setFixedWidth(120)
        self.lock_btn.clicked.connect(on_lock)
        lay.addWidget(self.lock_btn)
        ctx.device_changed.connect(self.refresh)
        ctx.product_changed.connect(self.refresh)
        ctx.lock_changed.connect(lambda _: self.refresh())
        t = QTimer(self, interval=1000)
        t.timeout.connect(self._tick)
        t.start()
        self._tick()
        self.refresh()

    def _tick(self):
        self.clock.setText(time.strftime("%H:%M"))

    def refresh(self):
        p = self.ctx.products.current
        self.product.setText(f"품목 {p.no}  {p.name}" if p else "품목 선택 안 됨")
        for key, (b, name) in self.dev_btns.items():
            s = self.ctx.states[key]
            b.setText(f"{name} ● {s.text}")
            b.setStyleSheet(f"color: {self._light(COLORS.get(s.state, BAD))}; font-weight: bold;")
        self.lock_btn.setText("🔓 잠그기" if self.ctx.unlocked else "🔒 잠김")

    @staticmethod
    def _light(color: str) -> str:
        # 어두운 상태 바 위에서 읽히도록 밝은 색으로 바꾼다
        return {OK: "#7ee787", BAD: "#ff8a80", WARN: "#ffcc66", SIM: "#ffe066"}.get(color, color)

    def _explain(self, key, name):
        s = self.ctx.states[key]
        W.message(self, f"{name} 상태: {s.text}", s.detail or s.text)


class IdleFilter(QObject):
    """누르기·키 입력이 있을 때마다 관리자 잠금 시간을 다시 센다."""

    def __init__(self, ctx: AppContext):
        super().__init__()
        self.ctx = ctx

    def eventFilter(self, obj, ev):
        if ev.type() in (QEvent.MouseButtonPress, QEvent.TouchBegin, QEvent.KeyPress):
            self.ctx.touch()
        return False


class MainWindow(QMainWindow):
    TABS = [("run", "운전 화면", False), ("products", "품목 설정", False), ("calibration", "보정", True),
            ("settings", "설정", True), ("history", "측정 이력", False), ("alarms", "알람 이력", False)]

    def __init__(self, ctx: AppContext):
        super().__init__()
        from roottech.ui.screens.alarms import AlarmScreen
        from roottech.ui.screens.calibration import CalibrationScreen
        from roottech.ui.screens.history import HistoryScreen
        from roottech.ui.screens.products import ProductsScreen
        from roottech.ui.screens.run import RunScreen
        from roottech.ui.screens.settings import SettingsScreen

        self.ctx = ctx
        self.setWindowTitle("RootTech 용기 측정")
        central = W.DottedBackground()
        central.setObjectName("Body")
        self.setCentralWidget(central)
        lay = QVBoxLayout(central)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        bar = QWidget()
        bar.setObjectName("TabBar")
        bar.setAttribute(Qt.WA_StyledBackground, True)
        bar.setFixedHeight(TABBAR_H)
        bl = QHBoxLayout(bar)
        bl.setContentsMargins(4, 0, 4, 0)
        bl.setSpacing(4)
        self.tab_btns = {}
        for key, name, locked in self.TABS:
            b = W.button(name, checkable=True, h=TABBAR_H - 6)
            b.setProperty("tab", True)
            b.clicked.connect(lambda _=False, k=key: self.go(k))
            self.tab_btns[key] = (b, name, locked)
            bl.addWidget(b)
        lay.addWidget(bar)

        self.stack = QStackedWidget()
        self.screens = {
            "run": RunScreen(ctx),
            "products": ProductsScreen(ctx),
            "calibration": CalibrationScreen(ctx),
            "settings": SettingsScreen(ctx),
            "history": HistoryScreen(ctx),
            "alarms": AlarmScreen(ctx),
        }
        for s in self.screens.values():
            self.stack.addWidget(s)
        lay.addWidget(self.stack, 1)
        self.status = StatusBar(ctx, self.toggle_lock)
        lay.addWidget(self.status)

        ctx.lock_changed.connect(self._on_lock_changed)
        self._on_lock_changed(ctx.unlocked)
        self.go("run")

    def go(self, key: str) -> None:
        b, name, locked = self.tab_btns[key]
        if locked and not self.ctx.unlocked and not self.ask_unlock():
            self._mark(self.current)
            return
        self.current = key
        self._mark(key)
        for k, s in self.screens.items():
            if hasattr(s, "set_active"):
                s.set_active(k == key)
        self.stack.setCurrentWidget(self.screens[key])

    def _mark(self, key):
        for k, (b, _, _) in self.tab_btns.items():
            b.setChecked(k == key)

    def _on_lock_changed(self, unlocked: bool):
        for k, (b, name, locked) in self.tab_btns.items():
            b.setText(f"🔒 {name}" if locked and not unlocked else name)
        if not unlocked and getattr(self, "current", "run") in ("calibration", "settings"):
            self.go("run")

    def toggle_lock(self):
        if self.ctx.unlocked:
            self.ctx.lock()
        else:
            self.ask_unlock()

    def ask_unlock(self) -> bool:
        """관리자 비밀번호. 처음이면 새 비밀번호를 두 번 받아 정한다."""
        ctx = self.ctx
        if not ctx.admin.is_set:
            W.message(self, "관리자 비밀번호 설정", "관리자 비밀번호가 아직 없습니다. 숫자 4자리로 정하세요.")
            p1 = W.ask_password(self, "새 비밀번호 (숫자 4자리)")
            if p1 is None:
                return False
            p2 = W.ask_password(self, "새 비밀번호 한 번 더")
            if p1 != p2 or len(p1) != 4:
                W.message(self, "비밀번호", "두 번 입력한 값이 다르거나 4자리가 아닙니다.")
                return False
            ctx.admin.set_password(p1)
            ctx.unlock()
            return True
        pw = W.ask_password(self)
        if pw is None:
            return False
        if ctx.admin.check(pw):
            ctx.unlock()
            return True
        W.message(self, "비밀번호", "비밀번호가 맞지 않습니다.")
        return False

    def closeEvent(self, e):
        self.ctx.shutdown()
        super().closeEvent(e)
