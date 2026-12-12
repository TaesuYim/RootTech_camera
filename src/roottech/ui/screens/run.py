"""운전 화면 (docs/UI_설계.md 4장): 측정 → 확인 → PLC 전송."""

from __future__ import annotations

import time
from datetime import datetime

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QFrame, QGridLayout, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from roottech.measure.silhouette import MeasureResult
from roottech.storage import HistoryRow, new_record_id
from roottech.ui import widgets as W
from roottech.ui.context import AppContext
from roottech.ui.imageview import CurvePlot, ImageView, overlay_dict, roi_overlay
from roottech.ui.style import BAD, BODY_H, GAP, MUTED, OK, TOUCH, WARN

# 상태
IDLE, MEASURING, DONE, FAILED, SENDING, SENT, SEND_FAILED = (
    "대기", "측정 중", "측정 완료", "측정 실패", "전송 중", "전송 완료", "전송 실패")


class RunScreen(QWidget):
    def __init__(self, ctx: AppContext):
        super().__init__()
        self.ctx = ctx
        self.state = IDLE
        self.result: MeasureResult | None = None
        self.record: HistoryRow | None = None
        self.sent_value: float | None = None
        self.guide_deadline: float | None = None
        self._sent_text = ""
        self.active = True

        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.view = ImageView(430, BODY_H)
        lay.addWidget(self.view)

        right = QVBoxLayout()
        right.setContentsMargins(12, 6, 12, 4)
        right.setSpacing(6)

        # ---- 위: 제품 No.(누르면 품목 바꾸기) · 제품명 · 가이드 현재위치 (충진기 HMI 운전 화면과 같은 배치)
        top = QHBoxLayout()
        top.setSpacing(10)
        self.b_no = W.in_box("", w=130, h=TOUCH, font=24)
        self.b_no.clicked.connect(self.pick_product)
        top.addWidget(self.b_no)
        name_col = QVBoxLayout()
        name_col.setSpacing(0)
        name_col.addWidget(W.name_tag("제품명", h=36))
        self.name_box = W.label("", "InBoxLabel", align=Qt.AlignCenter)
        self.name_box.setFixedHeight(TOUCH - 36)
        name_col.addWidget(self.name_box)
        top.addLayout(name_col, 1)
        guide_col = QVBoxLayout()
        guide_col.setSpacing(0)
        self.guide_tag = W.name_tag("가이드 현재위치", blue=True, w=200, h=36)
        guide_col.addWidget(self.guide_tag)
        self.guide_box = W.out_box("-", w=200, h=TOUCH - 36)
        guide_col.addWidget(self.guide_box)
        top.addLayout(guide_col)
        right.addLayout(top)

        # ---- 가운데: 측정값 표 (검은 칸 = 읽기 전용)
        grid = QGridLayout()
        grid.setSpacing(0)
        RH = 36
        for c, (t, w) in enumerate((("측정 항목", 180), ("측정값 (mm)", 0), ("기준", 95), ("차이", 95))):
            grid.addWidget(W.cell(t, head=True, w=w or None, h=RH), 0, c)
        self.vals = {}
        rows = [("guide_d", "가이드 지름"), ("max_od", "최대 외경"), ("height", "전체 높이"), ("neck_d", "입구 지름")]
        for i, (key, name) in enumerate(rows, start=1):
            n = W.cell(name, w=180, h=RH)
            if key == "guide_d":
                n.setText("가이드 지름(전송)")
                n.setStyleSheet("background: #ffe082; font-weight: bold;")
            v = W.out_box("-", h=RH)
            v.setStyleSheet("font-size: 28px;")
            ref = W.cell("", w=95, h=RH)
            diff = W.cell("", w=95, h=RH)
            for c, wdg in enumerate((n, v, ref, diff)):
                grid.addWidget(wdg, i, c)
            self.vals[key] = (v, ref, diff)
        grid.addWidget(W.cell("기준 핀", w=180, h=RH), 5, 0)
        self.pin_label = W.cell("-", h=RH, align=Qt.AlignLeft | Qt.AlignVCenter)
        grid.addWidget(self.pin_label, 5, 1, 1, 3)
        grid.setColumnStretch(1, 1)
        right.addLayout(grid)

        self.status_label = W.label("", "StatusLine", wrap=True)
        self.status_label.setFixedHeight(48)
        right.addWidget(self.status_label)
        right.addStretch(1)

        # ---- 아래: 버튼 (측정은 노란 기능 버튼)
        btns = QHBoxLayout()
        btns.setSpacing(GAP)
        self.b_measure = W.button("측정", primary=True)
        self.b_send = W.button("PLC 전송")
        self.b_curve = W.button("곡선 보기")
        for b in (self.b_measure, self.b_send, self.b_curve):
            b.setStyleSheet("font-size: 27px;")
            btns.addWidget(b)
        right.addLayout(btns)
        self.reason = W.label("", "Muted", wrap=True)
        self.reason.setFixedHeight(24)
        self.reason.setStyleSheet("font-size: 17px;")
        right.addWidget(self.reason)
        lay.addLayout(right, 1)

        self.b_measure.clicked.connect(self.start_measure)
        self.b_send.clicked.connect(self.send)
        self.b_curve.clicked.connect(self.show_curve)
        ctx.dev.frame.connect(self._on_frame)
        ctx.dev.measured.connect(self._on_measured)
        ctx.plc.written.connect(self._on_written)
        ctx.plc_values.connect(self._on_plc_values)
        ctx.device_changed.connect(self._update_buttons)
        ctx.product_changed.connect(self._show_values)
        ctx.notice.connect(self._on_notice)
        self.guide_timer = QTimer(self, interval=200)
        self.guide_timer.timeout.connect(self._check_guide)
        self._set_state(IDLE, "용기를 벽과 옆 스토퍼에 붙여 놓고 [측정]을 누르세요")
        self._show_values()

    # ------------------------------------------------------------------ 화면 전환
    def set_active(self, on: bool):
        self.active = on
        if on:
            self.ctx.dev.req_live.emit(self.state in (IDLE, FAILED), False)

    # ------------------------------------------------------------------ 상태
    def _set_state(self, state: str, text: str, color: str | None = None):
        self.state = state
        self.status_label.setText(f"상태: {text}")
        self.status_label.setStyleSheet(f"color: {color or '#101010'};")
        live = state in (IDLE, FAILED)
        if self.active:
            self.ctx.dev.req_live.emit(live, False)
        self._update_buttons()

    def send_block_reason(self) -> str | None:
        r = self.result
        if self.state in (MEASURING, SENDING):
            return "처리 중입니다"
        if r is None or not r.ok:
            return "측정이 성공해야 보낼 수 있습니다"
        if r.low_for_guide or r.guide_d is None:
            return f"용기가 가이드 높이({self.ctx.config['measure']['guide_height_mm']:g} mm)보다 낮아 보낼 값이 없습니다"
        if (r.pin is not None and r.pin.status == "block"
                and self.ctx.measure_settings().pin_check == "block"):
            return "기준 핀 확인 실패: 관리자에게 보정을 요청하세요"
        if self.ctx.states["plc"].state not in ("ok", "sim"):
            return "PLC가 연결되어 있지 않습니다"
        why = self.ctx.plc.write_block_reason("container_od")
        if why:
            return why
        return None

    def _update_buttons(self):
        busy = self.state in (MEASURING, SENDING)
        self.b_measure.setEnabled(not busy)
        self.b_measure.setText("다시 측정" if self.state in (DONE, SENT, SEND_FAILED) else "측정")
        why = self.send_block_reason()
        self.b_send.setEnabled(why is None)
        self.b_send.setText("다시 전송" if self.state == SEND_FAILED else "PLC 전송")
        self.b_send.setProperty("primary", why is None and self.state == DONE)
        self.b_send.style().unpolish(self.b_send)
        self.b_send.style().polish(self.b_send)
        self.b_curve.setEnabled(not busy and self.result is not None and self.result.ok)
        self.reason.setText(f"PLC 전송 불가: {why}" if why and self.state not in (IDLE, MEASURING) else "")

    # ------------------------------------------------------------------ 측정
    def start_measure(self):
        self.result = None
        self.record = None
        self.guide_timer.stop()
        self._show_values()
        self._set_state(MEASURING, "측정 중…")
        self.ctx.dev.req_measure.emit(self.ctx.light_level(), self.ctx.exposure_us())

    def _on_frame(self, img, sharp):
        if self.state in (IDLE, FAILED) and self.active:
            self.view.set_frame(img, self.ctx.dev.full_size, roi_overlay(self.ctx.measure_settings()))

    def _on_measured(self, res: MeasureResult, img):
        if self.state != MEASURING:
            return
        self.result = res
        settings = self.ctx.measure_settings()
        ov = overlay_dict(res, settings)
        if img is not None:
            import cv2
            small = cv2.resize(img, (self.view.width(), int(img.shape[0] * self.view.width() / img.shape[1])),
                               interpolation=cv2.INTER_AREA)
            self.view.set_frame(small, (img.shape[1], img.shape[0]), ov)
        self._show_values()
        if not res.ok:
            self._set_state(FAILED, res.message, BAD)
            return
        self._save_record(res, img, ov)
        if res.low_for_guide:
            self._set_state(DONE, "측정 완료. 용기가 가이드 높이보다 낮아 PLC로 보낼 값이 없습니다", WARN)
        elif res.pin is not None and res.pin.status == "block":
            self._set_state(DONE, "기준 핀 확인 실패. 관리자에게 보정을 요청하세요", BAD)
        elif res.pin is not None and res.pin.status == "warn":
            self._set_state(DONE, "측정 완료 (기준 핀: 보정 권장). 값을 확인하고 전송하세요", WARN)
        else:
            self._set_state(DONE, "측정 완료. 값을 확인하고 전송하세요")

    def _show_values(self):
        r = self.result
        p = self.ctx.products.current
        self.b_no.setText(f"제품 No.\n{p.no}" if p else "제품 No.\n-")
        self.name_box.setText(p.name if p else "품목 선택 안 됨")
        refs = {"max_od": p.ref_max_od if p else None, "height": p.ref_height if p else None,
                "neck_d": p.ref_neck if p else None}
        for key, (v, ref_c, diff_c) in self.vals.items():
            val = getattr(r, key) if r is not None and r.ok else None
            v.setText("-" if val is None else f"{val:.1f}")
            ref = refs.get(key)
            if key == "guide_d":
                gh = self.ctx.config["measure"]["guide_height_mm"]
                ref_c.setText(f"높이 {gh:g}")
                low = r is not None and r.ok and r.low_for_guide
                diff_c.setText("용기 낮음" if low else "")
            else:
                ref_c.setText("-" if ref is None else f"{ref:.1f}")
                diff_c.setText(f"{val - ref:+.1f}" if val is not None and ref is not None else "")
        if r is not None and r.pin is not None:
            color = {"ok": OK, "warn": WARN, "block": BAD}[r.pin.status]
            self.pin_label.setText(f"<b style='color:{color}'>{r.pin.label}</b>  "
                                   f"<span style='color:{MUTED}'>({r.pin.message})</span>")
        else:
            off = self.ctx.measure_settings().pin_check == "off"
            self.pin_label.setText(f"<span style='color:{MUTED}'>확인 안 함 (설정 → 측정)</span>" if off else "-")

    def pick_product(self):
        """제품 No. 칸을 누르면 번호를 받아 품목을 바꾼다 (충진기 HMI와 같은 방법)."""
        if self.state in (MEASURING, SENDING):
            return
        cur = self.ctx.products.current
        no = W.ask_number(self, "제품 No. (1~100)", cur.no if cur else None, decimals=0, lo=1, hi=100)
        if no is None:
            return
        no = int(no)
        if no not in self.ctx.products.products:
            W.message(self, "제품 No.", f"{no}번 품목이 없습니다. [품목 설정]에서 먼저 만드세요.")
            return
        self.ctx.products.select(no)
        self.ctx.product_changed.emit()
        p = self.ctx.products.current
        self.ctx.notice.emit(f"품목 {p.no} {p.name}(으)로 운전합니다")

    def _save_record(self, res: MeasureResult, img, ov: dict):
        p = self.ctx.products.current
        now = datetime.now().replace(microsecond=0)
        rec = HistoryRow(new_record_id(now), now, p.no if p else None, p.name if p else "", res.guide_h,
                         res.guide_d, res.max_od, res.height, res.neck_d, res.pin.label if res.pin else "",
                         res.pin.width_dev_pct if res.pin else None)
        try:
            if img is not None:
                rec.image = self.ctx.history.save_image(rec.id, img, ov)
            self.ctx.history.add(rec)
            if p:
                p.last_measured = now.strftime("%Y-%m-%d %H:%M")
                self.ctx.products.save()
        except OSError as e:
            self.ctx.notice.emit(f"이력 저장 실패: {e}")
        self.record = rec

    # ------------------------------------------------------------------ 전송
    def send(self):
        why = self.send_block_reason()
        if why:
            W.message(self, "PLC 전송", why)
            return
        r = self.result
        gh = self.ctx.config["measure"]["guide_height_mm"]
        sim = self.ctx.states["plc"].state == "sim"
        text = (f"용기 직경(높이 {gh:g} mm) {r.guide_d:.1f} mm → 충진기(D2100)\n\n"
                "충진기 용기설정이 자동선택인지 확인하세요.")
        if sim:
            text += "\n\n(지금은 PLC 시뮬레이터에 연결되어 있습니다)"
        if not W.confirm(self, "PLC 전송", text, ok_text="전송"):
            return
        self.sent_value = round(r.guide_d, 1)
        self._set_state(SENDING, "전송 중…")
        self.ctx.plc.req_write.emit("container_od", self.sent_value)

    def _on_written(self, ok: bool, msg: str, back):
        if self.state != SENDING:
            return
        t = time.strftime("%H:%M:%S")
        if self.record:
            self.record.sent = "성공" if ok else f"실패: {msg}"[:80]
            self.record.sent_value = self.sent_value
            self.record.sent_time = t
            try:
                self.ctx.history.update(self.record)
            except OSError:
                pass
        if not ok:
            self._set_state(SEND_FAILED, f"전송 실패: {msg}", BAD)
            return
        auto = self.ctx.plc_vals.get("guide_auto")
        text = f"전송 완료 {t}. {back:.1f} mm 다시 읽어 일치 확인"
        if auto == 0:
            self._set_state(SENT, text + ". 충진기 용기설정이 자동선택이 아닙니다 (가이드가 움직이지 않음)", WARN)
            return
        self._sent_text = text
        self._set_state(SENT, text + ". 가이드 이동 확인 중…", OK)
        self.guide_deadline = time.monotonic() + float(self.ctx.config["plc"].get("guide_wait_s", 10))
        self.guide_timer.start()

    def _on_plc_values(self, vals: dict):
        g = vals.get("guide_pos")
        auto = vals.get("guide_auto")
        self.guide_box.setText("-" if g is None else f"{g:.1f}")
        if auto == 0:
            self.guide_tag.setText("가이드 · 수동선택")
            self.guide_tag.setStyleSheet(f"color: {BAD}; font-weight: bold;")
        else:
            self.guide_tag.setText("가이드 현재위치")
            self.guide_tag.setStyleSheet("")
        self._update_buttons()

    def _check_guide(self):
        if self.state != SENT or self.sent_value is None:
            self.guide_timer.stop()
            return
        g = self.ctx.plc_vals.get("guide_pos")
        tol = float(self.ctx.config["plc"].get("guide_tolerance_mm", 0.2))
        base = self._sent_text
        if g is not None and abs(g - self.sent_value) <= tol:
            self.guide_timer.stop()
            self._set_state(SENT, f"{base}. 가이드 도달 {g:.1f} mm", OK)
        elif time.monotonic() > (self.guide_deadline or 0):
            self.guide_timer.stop()
            self._set_state(SENT, f"{base}. 가이드가 {self.sent_value:.1f} mm에 도달하지 않았습니다 (충진기 확인)", WARN)

    def _on_notice(self, text: str):
        if self.state in (IDLE, FAILED):
            self.reason.setText(text)

    # ------------------------------------------------------------------ 곡선
    def show_curve(self):
        r = self.result
        if not r or not r.ok:
            return
        d = W.TouchDialog(self, 1000, 740)
        d.body.addWidget(W.label("높이별 지름 곡선", "Title"))
        d.body.addWidget(CurvePlot(r.profile_h, r.profile_d, r.guide_h if r.guide_d is not None else None), 1)
        row = QHBoxLayout()
        row.addWidget(W.label("나중에 노즐 상승 속도·피스톤 전환 위치 자동 설정에 쓸 자료입니다", "Muted"), 1)
        b = W.button("닫기", w=260)
        b.clicked.connect(d.accept)
        row.addWidget(b)
        d.body.addLayout(row)
        d.exec()
