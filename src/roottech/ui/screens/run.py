"""운전 화면 (docs/UI_설계.md 4장): 측정 준비(미리보기) → 측정 → 확인 → PLC 전송 → 측정 준비."""

from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import datetime

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QVBoxLayout, QWidget

from roottech.measure.fill import FILL_KEYS, FillPlan, plan_fill
from roottech.measure.silhouette import MeasureResult
from roottech.storage import HistoryRow, new_record_id
from roottech.ui import widgets as W
from roottech.ui.context import AppContext
from roottech.ui.imageview import CurvePlot, ImageView, overlay_dict, roi_overlay
from roottech.ui.style import BAD, BODY_H, GAP_TIGHT, MUTED, OK, TOUCH, WARN

# 상태. 측정 준비(IDLE)와 측정 실패에서만 실시간 미리보기를 보인다
IDLE, MEASURING, DONE, FAILED, SENDING, SENT, SEND_FAILED = (
    "측정 준비", "측정 중", "측정 완료", "측정 실패", "전송 중", "전송 완료", "전송 실패")
GUIDE_WAIT_NOTE = "충진기가 값을 받았습니다. 가이드 이동을 기다리는 중"
RESULT_STATES = (DONE, SENT, SEND_FAILED)     # 측정 결과(정지 영상)를 보이는 상태: 버튼이 [측정 준비]
READY_TEXT = "용기를 조명 가운데에 붙여 놓고 [측정]을 누르세요"


@dataclass
class SendItem:
    """[PLC 전송] 한 번에 보내는 항목 하나."""
    key: str                  # 맵 key
    value: float | None
    label: str                # 화면 이름
    why: str | None           # 못 보내는 이유. 보낼 수 있으면 None


def _first_sentence(text: str) -> str:
    return text.split(". ")[0].rstrip(".")


class RunScreen(QWidget):
    def __init__(self, ctx: AppContext):
        super().__init__()
        self.ctx = ctx
        self.state = IDLE
        self.result: MeasureResult | None = None
        self.fill: FillPlan | None = None       # 충진 속도 3단계 (임시 계산)
        self.fill_why = ""                      # 계산하지 못한 이유
        self.record: HistoryRow | None = None
        self.sent_value: float | None = None
        self._queue: list[tuple[str, float, str]] = []   # 전송 중: 남은 (key, 값, 이름)
        self._done: list[str] = []                       # 전송 중: 써서 확인한 key
        self.guide_deadline: float | None = None
        self._sent_text = ""
        self._sent_note = ""      # 전송 완료 때 버튼 아래 줄: 써서 확인한 주소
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

        # ---- 가운데: 측정값 표 (검은 칸 = 읽기 전용). 7줄이 본문 높이에 들어가게 줄 높이 31
        grid = QGridLayout()
        grid.setSpacing(0)
        RH = 31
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
            v.setStyleSheet("font-size: 26px;")
            ref = W.cell("", w=95, h=RH)
            diff = W.cell("", w=95, h=RH)
            for c, wdg in enumerate((n, v, ref, diff)):
                grid.addWidget(wdg, i, c)
            self.vals[key] = (v, ref, diff)
        grid.addWidget(W.cell("기준 핀", w=180, h=RH), 5, 0)
        self.pin_label = W.cell("-", h=RH, align=Qt.AlignLeft | Qt.AlignVCenter)
        grid.addWidget(self.pin_label, 5, 1, 1, 3)
        # 충진 속도 1·2·3차 (임시 계산, 전송값) | PLC에서 읽은 지금 값
        n = W.cell("충진 속도(전송)", w=180, h=RH)
        n.setStyleSheet("background: #ffe082; font-weight: bold;")
        self.fill_val = W.out_box("-", h=RH)
        self.fill_val.setStyleSheet("font-size: 20px;")      # 1024 폭에서 "20.0·20.0·20.0"까지 들어가게
        self.fill_cur = W.cell("", h=RH)
        grid.addWidget(n, 6, 0)
        grid.addWidget(self.fill_val, 6, 1)
        grid.addWidget(self.fill_cur, 6, 2, 1, 2)
        grid.setColumnStretch(1, 1)
        right.addLayout(grid)

        self.status_label = W.label("", "StatusLine", wrap=True)
        self.status_label.setFixedHeight(44)
        right.addWidget(self.status_label)
        right.addStretch(1)

        # ---- 아래: 버튼 4개 (측정은 노란 기능 버튼, 조명은 켜져 있으면 노랑). 126 px 4개라 간격은 20 px
        btns = QHBoxLayout()
        btns.setSpacing(GAP_TIGHT)
        self.b_measure = W.button("측정", primary=True)
        self.b_send = W.button("PLC 전송")
        self.b_curve = W.button("곡선 보기")
        self.b_light = W.button("조명 켜기", checkable=True)
        for b in (self.b_measure, self.b_send, self.b_curve, self.b_light):
            b.setStyleSheet("font-size: 24px; padding: 4px 2px;")
            btns.addWidget(b)
        right.addLayout(btns)
        self.reason = W.label("", "Muted", wrap=True)
        self.reason.setFixedHeight(24)
        self.reason.setStyleSheet("font-size: 17px;")
        right.addWidget(self.reason)
        lay.addLayout(right, 1)

        self.b_measure.clicked.connect(self.measure_button)
        self.b_send.clicked.connect(self.send)
        self.b_curve.clicked.connect(self.show_curve)
        self.b_light.clicked.connect(self.toggle_light)
        ctx.dev.frame.connect(self._on_frame)
        ctx.dev.measured.connect(self._on_measured)
        ctx.plc.written.connect(self._on_written)
        ctx.plc_values.connect(self._on_plc_values)
        ctx.device_changed.connect(self._update_buttons)
        ctx.product_changed.connect(self._show_values)
        ctx.notice.connect(self._on_notice)
        self.guide_timer = QTimer(self, interval=200)
        self.guide_timer.timeout.connect(self._check_guide)
        self._set_state(IDLE, READY_TEXT)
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

    def _send_plan(self) -> list[SendItem]:
        """[PLC 전송]으로 보낼 항목: 가이드 지름(D2050)과 충진 속도 1·2·3차. 측정이 성공했을 때만 부른다.
        실제 PLC 모드에서는 맵의 쓰기 보류(hold) 항목이 막힌다 (설정 plc.allow_write에 적은 항목은 보낸다)."""
        r = self.result
        gh = self.ctx.config["measure"]["guide_height_mm"]
        plc = self.ctx.plc
        name = f"용기 직경(높이 {gh:g} mm)"
        if r.low_for_guide or r.guide_d is None:
            items = [SendItem("container_od", None, name, f"용기가 가이드 높이({gh:g} mm)보다 낮아 보낼 값이 없습니다")]
        else:
            items = [SendItem("container_od", round(r.guide_d, 1), name, plc.write_block_reason("container_od"))]
        for i, key in enumerate(FILL_KEYS):
            label = f"{i + 1}차 충진 속도"
            if self.fill is None:
                items.append(SendItem(key, None, label, f"충진 속도를 계산하지 못했습니다 ({self.fill_why})"))
            else:
                items.append(SendItem(key, float(self.fill.speeds[i]), label, plc.write_block_reason(key)))
        return items

    def send_block_reason(self) -> str | None:
        r = self.result
        if self.state in (MEASURING, SENDING):
            return "처리 중입니다"
        if r is None or not r.ok:
            return "측정이 성공해야 보낼 수 있습니다"
        if (r.pin is not None and r.pin.status == "block"
                and self.ctx.measure_settings().pin_check == "block"):
            return "기준 핀 확인 실패: 관리자에게 보정을 요청하세요"
        if self.ctx.states["plc"].state not in ("ok", "sim"):
            return "PLC가 연결되어 있지 않습니다"
        plan = self._send_plan()
        if all(it.why for it in plan):
            return plan[0].why          # 가이드 지름의 이유를 먼저 보여 준다
        return None

    @staticmethod
    def _skipped_text(skipped: list[SendItem]) -> str:
        names = []
        if any(it.key == "container_od" for it in skipped):
            names.append("용기 직경")
        if any(it.key in FILL_KEYS for it in skipped):
            names.append("충진 속도")
        return f"{'·'.join(names)}는 보내지 않음: {_first_sentence(skipped[0].why or '')}"

    def _update_buttons(self):
        busy = self.state in (MEASURING, SENDING)
        self.b_measure.setEnabled(not busy)
        self.b_measure.setText("측정 준비" if self.state in RESULT_STATES else "측정")
        why = self.send_block_reason()
        self.b_send.setEnabled(why is None)
        self.b_send.setText("다시 전송" if self.state == SEND_FAILED else "PLC 전송")
        self.b_send.setProperty("primary", why is None and self.state == DONE)
        self.b_send.style().unpolish(self.b_send)
        self.b_send.style().polish(self.b_send)
        self.b_curve.setEnabled(not busy and self.result is not None and self.result.ok)
        on = bool(self.ctx.states["light"].on)
        self.b_light.setChecked(on)
        self.b_light.setText("조명 끄기" if on else "조명 켜기")
        self.b_light.setEnabled(not busy)
        if self.state == SENT:
            self.reason.setText(self._sent_note)
        elif why and self.state not in (IDLE, MEASURING):
            self.reason.setText(f"전송 불가: {_first_sentence(why)}")
        elif why is None and self.state == DONE:
            skipped = [it for it in self._send_plan() if it.why]
            self.reason.setText(self._skipped_text(skipped) if skipped else "")
        elif self.state != IDLE:
            self.reason.setText("")

    # ------------------------------------------------------------------ 조명
    def toggle_light(self):
        """켜기는 품목 밝기로 켠다 (미리보기가 측정 때와 같은 밝기). 상태는 조명 스레드의 응답으로 다시 그린다."""
        on = bool(self.ctx.states["light"].on)
        self._update_buttons()       # 누르는 순간 바뀐 체크 표시를 실제 상태로 되돌린다
        if on:
            self.ctx.dev.req_light.emit("off", None)
        else:
            self.ctx.dev.req_light.emit("on", self.ctx.light_level())

    # ------------------------------------------------------------------ 측정
    def measure_button(self):
        """결과를 보고 있으면 [측정 준비]: 미리보기로 돌아간다. 준비 상태(또는 실패)면 [측정]."""
        if self.state in RESULT_STATES:
            self.prepare()
        elif self.state in (IDLE, FAILED):
            self.start_measure()

    def prepare(self):
        """측정 결과를 지우고 실시간 미리보기로 돌아간다. 용기 위치·조명을 보고 맞춘 뒤 [측정]을 누른다.
        지운 결과는 이력에 이미 저장돼 있고, 지난 값을 [PLC 전송]으로 보내는 일이 없게 표도 비운다."""
        self.result = None
        self.fill, self.fill_why = None, ""
        self.record = None
        self.guide_timer.stop()
        self._sent_note = ""
        self.reason.setText("")
        self._show_values()
        self._set_state(IDLE, READY_TEXT)

    def start_measure(self):
        self.result = None
        self.fill, self.fill_why = None, ""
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
        self.fill, self.fill_why = None, ""
        if res.ok:
            try:
                self.fill, self.fill_why = plan_fill(res, self.ctx.fill_settings())
            except ValueError as e:
                self.fill_why = f"설정 오류: {e}"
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
        self.fill_val.setText(self.fill.text("·") if self.fill is not None else "-")
        self._show_fill_current()
        if r is not None and r.pin is not None:
            color = {"ok": OK, "warn": WARN, "block": BAD}[r.pin.status]
            self.pin_label.setText(f"<b style='color:{color}'>{r.pin.label}</b>  "
                                   f"<span style='color:{MUTED}'>({r.pin.message})</span>")
        else:
            off = self.ctx.measure_settings().pin_check == "off"
            self.pin_label.setText(f"<span style='color:{MUTED}'>확인 안 함 (설정 → 측정)</span>" if off else "-")

    def _show_fill_current(self):
        """PLC에 지금 들어 있는 1·2·3차 속도."""
        cur = [self.ctx.plc_vals.get(k) for k in FILL_KEYS]
        text = "·".join("-" if v is None else f"{v:.1f}" for v in cur) if any(v is not None for v in cur) else "-"
        self.fill_cur.setText(f"PLC {text}")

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
                         res.pin.width_dev_pct if res.pin else None,
                         fill_speeds=self.fill.text("/") if self.fill is not None else "")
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
        plan = self._send_plan()
        todo = [it for it in plan if it.why is None]
        skipped = [it for it in plan if it.why]
        addr = self.ctx.plc.addr
        guide = next((it for it in todo if it.key == "container_od"), None)
        fills = [it for it in todo if it.key in FILL_KEYS]
        lines = []
        if guide:
            lines.append(f"{guide.label} {guide.value:.1f} mm → {addr(guide.key)}")
        if fills:
            lines.append(f"충진 속도 {'·'.join(f'{it.value:.1f}' for it in fills)} → "
                         f"{'·'.join(addr(it.key) for it in fills)} (임시 계산)")
        if skipped:
            lines.append(self._skipped_text(skipped))
        if guide:
            lines.append("충진기 용기설정이 자동선택인지 확인하세요.")
            lines.append("가이드가 움직일 수 있습니다. 주변에 손이 없는지 확인하세요.")
        if self.ctx.states["plc"].state == "sim":
            lines.append("(지금은 PLC 시뮬레이터에 연결되어 있습니다)")
        if not W.confirm(self, "PLC 전송", "\n".join(lines), ok_text="전송"):
            return
        self.sent_value = guide.value if guide else None
        self._queue = [(it.key, float(it.value), it.label) for it in todo]
        self._done = []
        self._set_state(SENDING, "전송 중…")
        self._send_next()

    def _send_next(self):
        """항목을 하나씩 쓴다 (쓰고 다시 읽어 확인한 뒤 다음). 하나라도 실패하면 멈춘다."""
        key, value, _ = self._queue[0]
        self.ctx.plc.req_write.emit(key, value)

    def _on_written(self, ok: bool, msg: str, back):
        if self.state != SENDING or not self._queue:
            return
        key, _, label = self._queue.pop(0)
        if ok:
            self._done.append(key)
            if self._queue:
                self._send_next()
                return
        else:
            self._queue = []
        t = time.strftime("%H:%M:%S")
        guide_sent = "container_od" in self._done
        if self.record:
            self.record.sent = "성공" if ok else f"실패: {label}: {msg}"[:80]
            self.record.sent_value = self.sent_value if guide_sent else None
            self.record.sent_items = " ".join(self.ctx.plc.addr(k) for k in self._done)
            self.record.sent_time = t
            try:
                self.ctx.history.update(self.record)
            except OSError:
                pass
        if not ok:
            done = f" (앞의 {len(self._done)}개는 써서 확인함)" if self._done else ""
            self._set_state(SEND_FAILED, f"전송 실패 ({label}): {msg}{done}", BAD)
            return
        # 상태 줄은 한 줄(약 26자)이라 써서 확인한 주소는 버튼 아래 줄에 쓴다
        self._sent_note = f"{'·'.join(self.ctx.plc.addr(k) for k in self._done)}에 쓰고 다시 읽어 확인했습니다"
        text = f"전송 완료 {t}"
        if not guide_sent:
            self._set_state(SENT, text, OK)
            return
        auto = self.ctx.plc_vals.get("guide_auto")
        if auto == 0:
            self._set_state(SENT, text + ". 충진기가 자동선택이 아님", WARN)
            self._sent_note = "충진기 용기설정이 자동선택이 아니라 가이드가 움직이지 않습니다"
            self._update_buttons()
            return
        self._sent_text = text
        self._set_state(SENT, text + ". 가이드 이동 확인 중…", OK)
        self.guide_deadline = time.monotonic() + float(self.ctx.config["plc"].get("guide_wait_s", 10))
        self.guide_timer.start()

    def _on_plc_values(self, vals: dict):
        g = vals.get("guide_pos")
        auto = vals.get("guide_auto")
        self.guide_box.setText("-" if g is None else f"{g:.1f}")
        self._show_fill_current()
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
            return
        # 충진기는 값을 받으면 가이드 목표(D460)를 바로 바꾸지만 가이드는 바로 움직이지 않을 수 있다 (2026-12-28).
        # 목표가 바뀌었으면 전송은 된 것이다
        t = self.ctx.plc_vals.get("guide_target")
        applied = t is not None and abs(t - self.sent_value) <= tol
        if time.monotonic() <= (self.guide_deadline or 0):
            if applied and self._sent_note != GUIDE_WAIT_NOTE:
                self._sent_note = GUIDE_WAIT_NOTE
                self._set_state(SENT, f"{base}. 가이드 목표 {t:.1f} 적용", OK)
            return
        self.guide_timer.stop()
        now = "-" if g is None else f"{g:.1f}"
        if applied:
            self._sent_note = f"가이드가 아직 움직이지 않았습니다 (지금 {now} mm)"
            self._set_state(SENT, f"{base}. 가이드 목표 {t:.1f} 적용", OK)
        else:
            self._sent_note = f"가이드 목표가 {self.sent_value:.1f} mm로 바뀌지 않았습니다. 충진기가 자동선택인지 확인하세요"
            self._set_state(SENT, f"{base}. 가이드 미적용 (충진기 확인)", WARN)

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
        f = self.fill
        stages = ([(lo, hi, f"{i + 1}차 {v}") for i, ((lo, hi), v) in enumerate(zip(f.bands, f.speeds))]
                  if f is not None else None)
        d.body.addWidget(CurvePlot(r.profile_h, r.profile_d, r.guide_h if r.guide_d is not None else None, stages), 1)
        row = QHBoxLayout()
        if f is not None:
            try:
                fs = self.ctx.fill_settings()
                note = (f"충진 속도 (임시 계산): 높이 {fs.stage_split_pct[0]:g}·{fs.stage_split_pct[1]:g} %에서 1·2·3차 구간을 "
                        f"나누고, 기본 속도 {'·'.join(str(v) for v in fs.base_speed)}에 구간 단면적 비율(1차 구간 기준)을 "
                        "곱했습니다. 업체 답(피스톤 ml 환산·속도 단위)을 받으면 계산식을 바꿉니다")
            except ValueError as e:
                note = f"충진 속도 설정 오류: {e}"
        else:
            note = f"충진 속도를 계산하지 못했습니다 ({self.fill_why})"
        lb = W.label(note, "Muted", wrap=True)
        lb.setStyleSheet("font-size: 18px;")
        row.addWidget(lb, 1)
        b = W.button("닫기", w=260)
        b.clicked.connect(d.accept)
        row.addWidget(b)
        d.body.addLayout(row)
        d.exec()
