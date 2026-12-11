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
from roottech.ui.style import BAD, MUTED, OK, WARN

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
        self.view = ImageView(515, 616)
        lay.addWidget(self.view)

        right = QVBoxLayout()
        right.setContentsMargins(26, 12, 26, 12)
        right.setSpacing(4)
        grid = QGridLayout()
        grid.setHorizontalSpacing(16)
        grid.setVerticalSpacing(0)
        self.vals = {}
        rows = [("guide_d", "가이드 지름"), ("max_od", "최대 외경"), ("height", "전체 높이"), ("neck_d", "입구 지름")]
        for i, (key, name) in enumerate(rows):
            n = W.label(name)
            n.setStyleSheet("font-size: 24px;")
            v = W.label("-", "Value" if key == "guide_d" else "ValueSmall", align=Qt.AlignRight | Qt.AlignVCenter)
            v.setMinimumWidth(260)
            note = W.label("", "Muted")
            grid.addWidget(n, i, 0)
            grid.addWidget(v, i, 1)
            grid.addWidget(note, i, 2)
            self.vals[key] = (v, note)
        grid.setColumnStretch(2, 1)
        right.addLayout(grid)
        line = QFrame()
        line.setFrameShape(QFrame.HLine)
        line.setStyleSheet("color: #c5cbd3;")
        right.addWidget(line)
        self.pin_label = W.label("기준 핀  -")
        self.guide_label = W.label("가이드 현재 위치  -")
        self.status_label = W.label("", wrap=True)
        self.status_label.setStyleSheet("font-size: 24px; font-weight: bold;")
        self.status_label.setMinimumHeight(66)
        right.addWidget(self.pin_label)
        right.addWidget(self.guide_label)
        right.addWidget(self.status_label)
        right.addStretch(1)
        btns = QHBoxLayout()
        btns.setSpacing(30)
        self.b_measure = W.button("측정", primary=True, h=130)
        self.b_send = W.button("PLC 전송", h=130)
        self.b_curve = W.button("곡선 보기", h=130)
        for b in (self.b_measure, self.b_send, self.b_curve):
            b.setStyleSheet("font-size: 30px;")
            btns.addWidget(b)
        right.addLayout(btns)
        self.reason = W.label("", "Muted", wrap=True)
        self.reason.setMinimumHeight(30)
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

    # ------------------------------------------------------------------ 화면 전환
    def set_active(self, on: bool):
        self.active = on
        if on:
            self.ctx.dev.req_live.emit(self.state in (IDLE, FAILED), False)

    # ------------------------------------------------------------------ 상태
    def _set_state(self, state: str, text: str, color: str | None = None):
        self.state = state
        self.status_label.setText(f"상태: {text}")
        self.status_label.setStyleSheet(f"font-size: 24px; font-weight: bold; color: {color or '#1b1b1b'};")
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
        if r.pin is None or r.pin.status == "block":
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
        elif res.pin.status == "block":
            self._set_state(DONE, "기준 핀 확인 실패. 관리자에게 보정을 요청하세요", BAD)
        elif res.pin.status == "warn":
            self._set_state(DONE, "측정 완료 (기준 핀: 보정 권장). 값을 확인하고 전송하세요", WARN)
        else:
            self._set_state(DONE, "측정 완료. 값을 확인하고 전송하세요")

    def _show_values(self):
        r = self.result
        p = self.ctx.products.current
        refs = {"max_od": p.ref_max_od if p else None, "height": p.ref_height if p else None,
                "neck_d": p.ref_neck if p else None}
        for key, (v, note) in self.vals.items():
            val = getattr(r, key) if r is not None and r.ok else None
            v.setText("-" if val is None else f"{val:.1f} mm")
            if key == "guide_d":
                gh = self.ctx.config["measure"]["guide_height_mm"]
                note.setText(f"높이 {gh:g} mm, 전송값" if not (r and r.ok and r.low_for_guide) else "용기가 낮음")
            elif refs.get(key) is not None:
                ref = refs[key]
                note.setText(f"기준 {ref:.1f}  {val - ref:+.1f}" if val is not None else f"기준 {ref:.1f}")
            else:
                note.setText("")
        if r is not None and r.pin is not None:
            color = {"ok": OK, "warn": WARN, "block": BAD}[r.pin.status]
            self.pin_label.setText(f"기준 핀  <b style='color:{color}'>{r.pin.label}</b>  "
                                   f"<span style='color:{MUTED}'>({r.pin.message})</span>")
        else:
            self.pin_label.setText("기준 핀  -")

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
        txt = "가이드 현재 위치  " + ("-" if g is None else f"<b>{g:.1f} mm</b>") + "  <span style='color:#666'>(PLC에서 읽음)</span>"
        if auto is not None:
            txt += "   자동선택 " + ("<b>켜짐</b>" if auto == 1 else f"<b style='color:{BAD}'>꺼짐</b>")
        self.guide_label.setText(txt)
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
        d = W.TouchDialog(self, 1200, 760)
        d.body.addWidget(W.label("높이별 지름 곡선", "Title"))
        d.body.addWidget(CurvePlot(r.profile_h, r.profile_d, r.guide_h if r.guide_d is not None else None), 1)
        row = QHBoxLayout()
        row.addWidget(W.label("나중에 노즐 상승 속도·피스톤 전환 위치 자동 설정에 쓸 자료입니다", "Muted"), 1)
        b = W.button("닫기", w=260)
        b.clicked.connect(d.accept)
        row.addWidget(b)
        d.body.addLayout(row)
        d.exec()
