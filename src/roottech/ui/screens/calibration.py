"""보정 화면 (관리자, docs/UI_설계.md 6장).

지금 되는 것: 설치 보조(기준선, 선명도, 측정 영역 상자), 기준 핀 확인·등록,
기준 용기 보정, 보정 이력. 기준 용기 보정은 지금 배율 방식을 따른다:
- wall(2026-12-15 현장 배치, 기본): 지름을 아는 용기를 조명에 붙여 조명면 거리를 구한다 (8.8장)
- center(2026-12-13 배치): 기준 봉 + 지름을 아는 용기, 중심이 같은 깊이 (8.6장)
카메라 내부 보정(체커보드)은 아직 없다.
"""

from __future__ import annotations

from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget

from roottech.measure.silhouette import NOMINAL_FOCAL_PX, calibrate_center, calibrate_wall, check_pin
from roottech.ui import widgets as W
from roottech.ui.context import AppContext
from roottech.ui.imageview import ImageView, roi_overlay
from roottech.ui.style import BODY_H, GAP


class CalibrationScreen(QWidget):
    def __init__(self, ctx: AppContext):
        super().__init__()
        self.ctx = ctx
        self.active = False
        self.best_sharp = 0.0
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.view = ImageView(430, BODY_H)
        self.view.center_line = True
        lay.addWidget(self.view)

        right = QVBoxLayout()
        right.setContentsMargins(16, 8, 16, 8)
        right.setSpacing(8)
        head = QHBoxLayout()
        head.addWidget(W.label("설치 보조 — 선명도", "Title"))
        head.addStretch(1)
        self.sharp = W.label("-", "ValueSmall")
        head.addWidget(self.sharp)
        right.addLayout(head)
        self.sharp_note = W.label("", "Muted", wrap=True)
        right.addWidget(self.sharp_note)
        right.addSpacing(10)
        right.addWidget(W.label("기준 핀", "Title"))
        self.pin_info = W.label("[핀 확인]을 누르면 지금 영상에서 핀을 찾습니다", "Muted", wrap=True)
        self.pin_info.setMinimumHeight(56)
        right.addWidget(self.pin_info)
        row = QHBoxLayout()
        row.setSpacing(GAP)
        self.b_pin_check = W.button("핀 확인")
        self.b_pin_reg = W.button("핀 등록")
        self.b_pin_d = W.button("핀 실측 지름")
        row.addWidget(self.b_pin_check)
        row.addWidget(self.b_pin_reg)
        row.addWidget(self.b_pin_d)
        right.addLayout(row)
        right.addSpacing(10)
        row2 = QHBoxLayout()
        row2.setSpacing(GAP)
        self.b_cont = W.button("기준 용기 보정")
        row2.addWidget(self.b_cont)
        self.model_info = W.label("", "Muted", wrap=True)
        row2.addWidget(self.model_info, 1)
        right.addLayout(row2)
        self.log = W.label("", "Muted", wrap=True)
        right.addWidget(self.log)
        right.addStretch(1)
        lay.addLayout(right, 1)

        self.b_pin_check.clicked.connect(self.pin_check)
        self.b_pin_reg.clicked.connect(self.pin_register)
        self.b_pin_d.clicked.connect(self.pin_diameter)
        self.b_cont.clicked.connect(self.container_calib)
        ctx.dev.frame.connect(self._on_frame)
        self._show_log()

    def set_active(self, on: bool):
        self.active = on
        if on:
            self.best_sharp = 0.0
            self.ctx.dev.req_live.emit(True, True)
            self._show_log()

    def _on_frame(self, img, sharp):
        if not self.active:
            return
        self.view.set_frame(img, self.ctx.dev.full_size, roi_overlay(self.ctx.measure_settings()))
        if sharp >= 0:
            self.best_sharp = max(self.best_sharp, sharp)
            self.sharp.setText(f"{sharp:.0f}")
            self.sharp_note.setText(f"이 화면을 연 뒤 최고 {self.best_sharp:.0f}. 하늘색 점선은 영상 가운데 기준선입니다. "
                                    "초점링을 돌려 선명도가 가장 큰 곳에서 고정하세요.")

    def _last_image(self):
        img = self.ctx.dev.last_full
        if img is None:
            W.message(self, "기준 핀", "카메라 영상이 아직 없습니다")
        return img

    def pin_check(self):
        img = self._last_image()
        if img is None:
            return
        pc = check_pin(img, self.ctx.measure_settings())
        if pc.center_px is None:
            self.pin_info.setText(f"<b>{pc.label}</b>: {pc.message}")
            return
        s = self.ctx.measure_settings()
        self.pin_info.setText(
            f"<b>{pc.label}</b>  {pc.message}<br>중심 {pc.center_px:.1f} px (등록 {s.pin_ref_center_px:.1f}), "
            f"겉보기 지름 {pc.width_px:.2f} px (등록 {s.pin_ref_width_px:.2f})")

    def pin_register(self):
        img = self._last_image()
        if img is None:
            return
        pc = check_pin(img, self.ctx.measure_settings())
        if pc.center_px is None:
            W.message(self, "핀 등록", f"핀을 찾지 못했습니다: {pc.message}")
            return
        if not W.confirm(self, "기준 핀 등록",
                         f"지금 영상의 핀을 기준으로 등록합니다.\n중심 {pc.center_px:.1f} px, 겉보기 지름 {pc.width_px:.2f} px\n\n"
                         "카메라·핀을 설치하고 초점을 고정한 뒤에만 등록하세요."):
            return
        self.ctx.calib.set("기준 핀 등록", {"pin_ref_center_px": pc.center_px, "pin_ref_width_px": pc.width_px})
        self.ctx.apply_config()
        self.pin_check()
        self._show_log()

    def pin_diameter(self):
        s = self.ctx.measure_settings()
        v = W.ask_number(self, "기준 핀 실측 지름 (mm, 마이크로미터)", s.pin_diameter_mm, decimals=3, lo=1, hi=50)
        if v is not None:
            self.ctx.calib.set("핀 실측 지름", {"pin_diameter_mm": float(v)})
            self.ctx.apply_config()
            self._show_log()

    def container_calib(self):
        img = self._last_image()
        if img is None:
            return
        s = self.ctx.measure_settings()
        d = W.ask_number(self, "기준 용기 실측 지름 (mm, 카메라에서 보이는 좌우 폭)", 75.0, decimals=2, lo=5, hi=150)
        if d is None:
            return
        center = s.scale_model == "center"
        try:
            c = calibrate_center(img, s, float(d)) if center else calibrate_wall(img, s, float(d))
        except ValueError as e:
            W.message(self, "기준 용기 보정", str(e))
            return
        if center:
            text = (f"봉 Ø{s.pin_diameter_mm:g} mm와 용기 Ø{float(d):g} mm로 보정합니다.\n"
                    f"봉 {c.pin_width_px:.2f} px, 용기 {c.cont_width_px:.1f} px (행 {c.rows[0]}~{c.rows[1]})\n"
                    f"→ 중심 깊이 {c.center_z_mm:.1f} mm, 윤곽 치우침 {c.edge_bias_px:+.2f} px\n\n"
                    "용기 중심이 봉과 같은 센터 라인에 있어야 합니다. 봉 위치·크기도 지금 영상으로 다시 등록합니다.")
            note = f"용기 {float(d):g} mm, 봉 {s.pin_diameter_mm:g} mm"
        else:
            text = (f"조명에 붙인 용기 Ø{float(d):g} mm로 보정합니다.\n"
                    f"용기 {c.cont_width_px:.1f} px (행 {c.rows[0]}~{c.rows[1]}), 초점거리 {c.focal_px:.0f} px\n"
                    f"→ 조명면까지 {c.wall_z_mm:.1f} mm\n\n"
                    "용기 뒷면이 조명에 닿아 있어야 합니다. 봉 위치·크기도 지금 영상으로 다시 등록합니다.")
            note = f"용기 {float(d):g} mm, 조명에 붙임"
        if not W.confirm(self, "기준 용기 보정", text):
            return
        self.ctx.calib.set("기준 용기 보정", c.values(), note=note)
        self.ctx.apply_config()
        self.pin_check()
        self._show_log()

    def _show_log(self):
        s = self.ctx.measure_settings()
        if s.scale_model == "center":
            how = "측정마다 봉으로 거리" if s.center_depth == "rod" else "보정 때 거리"
            text = f"원근 보정(센터 라인) 사용 중: 중심 깊이 {s.center_z_mm:.1f} mm, 윤곽 치우침 {s.edge_bias_px:+.2f} px, {how}"
        elif s.scale_model == "wall":
            text = (f"원근 보정(용기를 조명에 붙임) 사용 중: 조명면까지 {s.wall_z_mm:.1f} mm, "
                    f"초점거리 {s.focal_px or NOMINAL_FOCAL_PX:.0f} px")
        else:
            text = f"고정 배율 {s.mm_per_px:g} mm/px (보정 전). 지름을 아는 용기를 조명에 붙여 놓고 누르세요"
        self.model_info.setText(text)
        days = self.ctx.calib.days_since_last()
        lines = [f"마지막 보정 뒤 {days}일" if days is not None else "보정 기록 없음"]
        for e in self.ctx.calib.log[-3:][::-1]:
            vals = ", ".join(f"{k} {v}" for k, v in e["values"].items())
            lines.append(f"{e['time']}  {e['kind']}  ({vals})")
        self.log.setText("<br>".join(lines))
