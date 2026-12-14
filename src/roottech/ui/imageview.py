"""카메라 영상과 측정 겹침 표시, 높이별 지름 곡선."""

from __future__ import annotations

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget

from roottech.ui.style import ACCENT


def to_qimage(img: np.ndarray) -> QImage:
    img = np.ascontiguousarray(img)
    h, w = img.shape[:2]
    return QImage(img.data, w, h, img.strides[0], QImage.Format_Grayscale8).copy()


def overlay_dict(res, settings) -> dict:
    """MeasureResult → 저장·표시용 겹침 정보 (영상 좌표)."""
    if res is None or not res.ok:
        d = {}
    else:
        d = {
            "rows": res.edge_rows.tolist(), "left": res.edge_left.tolist(), "right": res.edge_right.tolist(),
            "top_row": res.top_row, "guide_row": res.guide_row if res.guide_d is not None else None,
            "max_row": res.max_row, "neck_row": res.neck_row,
            "guide_d": res.guide_d, "max_od": res.max_od, "height": res.height, "neck_d": res.neck_d,
        }
    d["base_row"] = settings.base_row_px
    d["mm_per_px"] = settings.mm_per_px
    d.update(roi_overlay(settings))
    if res is not None and res.pin is not None:
        d["pin_status"] = res.pin.status
    return d


def roi_overlay(settings) -> dict:
    """측정에 쓰는 영역 상자 (영상 좌표). 미리보기에 겹쳐 그린다."""
    c0, c1 = settings.container_cols_px
    d = {"container_box": [c0, c1, 0, int(settings.row_of(settings.ignore_bottom_mm))]}
    if settings.pin_check != "off" or (settings.scale_model == "center" and settings.center_depth == "rod"):
        d["pin_roi"] = list(settings.pin_roi_px)
    return d


class ImageView(QWidget):
    def __init__(self, w: int = 515, h: int = 612):
        super().__init__()
        self.setFixedSize(w, h)
        self.image: QImage | None = None
        self.src_size: tuple[int, int] | None = None   # 원본 영상 (폭, 높이). 겹침 좌표 환산용
        self.overlay: dict = {}
        self.center_line = False
        self.placeholder = "영상 없음"

    def set_frame(self, img: np.ndarray | None, src_size=None, overlay: dict | None = None):
        self.image = to_qimage(img) if img is not None else None
        self.src_size = src_size
        self.overlay = overlay or {}
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#20262b"))
        if self.image is None:
            p.setPen(QColor("#bbbbbb"))
            p.drawText(self.rect(), Qt.AlignCenter, self.placeholder)
            return
        iw, ih = self.image.width(), self.image.height()
        s = min(self.width() / iw, self.height() / ih)
        dw, dh = iw * s, ih * s
        ox, oy = (self.width() - dw) / 2, (self.height() - dh) / 2
        p.drawImage(QRectF(ox, oy, dw, dh), self.image)
        if self.center_line:
            p.setPen(QPen(QColor("#00e5ff"), 1, Qt.DashLine))
            p.drawLine(QPointF(ox + dw / 2, oy), QPointF(ox + dw / 2, oy + dh))
            p.drawLine(QPointF(ox, oy + dh / 2), QPointF(ox + dw, oy + dh / 2))
        ov = self.overlay
        if not ov or not self.src_size:
            return
        k = dw / self.src_size[0]          # 원본 화소 → 화면

        def X(x):
            return ox + x * k

        def Y(y):
            return oy + y * k

        p.setRenderHint(QPainter.Antialiasing)
        rows = ov.get("rows") or []
        if rows:
            for side in ("left", "right"):
                path = QPainterPath()
                pts = ov[side]
                path.moveTo(X(pts[0]), Y(rows[0]))
                for x, y in zip(pts[1:], rows[1:]):
                    path.lineTo(X(x), Y(y))
                p.setPen(QPen(QColor("#00e676"), 2))
                p.drawPath(path)
            lx, rx = min(ov["left"]), max(ov["right"])
            font = QFont(self.font())
            font.setPixelSize(15)
            font.setBold(True)
            p.setFont(font)

            def hline(row, color, text):
                if row is None:
                    return
                p.setPen(QPen(QColor(color), 2))
                p.drawLine(QPointF(X(lx) - 10, Y(row)), QPointF(X(rx) + 10, Y(row)))
                p.drawText(QPointF(X(rx) + 14, Y(row) + 5), text)

            hline(ov.get("guide_row"), "#ffb300", f"가이드 {ov['guide_d']:.1f}" if ov.get("guide_d") else "")
            hline(ov.get("max_row"), "#40c4ff", f"최대 {ov['max_od']:.1f}" if ov.get("max_od") else "")
            hline(ov.get("neck_row"), "#ea80fc", f"입구 {ov['neck_d']:.1f}" if ov.get("neck_d") else "")
            # 높이 치수선
            top, base = ov.get("top_row"), ov.get("base_row")
            if top is not None and base is not None:
                x = X(lx) - 26
                p.setPen(QPen(QColor("#ff5252"), 2))
                p.drawLine(QPointF(x, Y(top)), QPointF(x, Y(base)))
                p.drawLine(QPointF(x - 8, Y(top)), QPointF(x + 8, Y(top)))
                p.drawLine(QPointF(x - 8, Y(base)), QPointF(x + 8, Y(base)))
                if ov.get("height"):
                    p.save()
                    p.translate(x - 6, (Y(top) + Y(base)) / 2)
                    p.rotate(-90)
                    p.drawText(QPointF(-30, 0), f"{ov['height']:.1f}")
                    p.restore()
        font = QFont(self.font())
        font.setPixelSize(15)
        font.setBold(True)
        p.setFont(font)
        box = ov.get("container_box")
        if box:
            x0, x1, y0, y1 = box
            p.setPen(QPen(QColor("#ffd600"), 2, Qt.DashLine))
            p.setBrush(Qt.NoBrush)
            p.drawRect(QRectF(X(x0), Y(y0), (x1 - x0) * k, (y1 - y0) * k))
            p.drawText(QPointF(X(x0) + 6, Y(y1) - 8), "측정 영역")
        roi = ov.get("pin_roi")
        if roi:
            color = {"ok": "#00e676", "warn": "#ffb300", "block": "#ff5252"}.get(ov.get("pin_status"), "#ffffff")
            p.setPen(QPen(QColor(color), 2, Qt.DashLine))
            p.setBrush(Qt.NoBrush)
            x0, x1, y0, y1 = roi
            p.drawRect(QRectF(X(x0), Y(y0), (x1 - x0) * k, (y1 - y0) * k))
            p.drawText(QPointF(X(x0), Y(y0) - 6), "기준 핀")


class CurvePlot(QWidget):
    """세로축 높이, 가로축 지름. 가이드 높이에 선을 긋는다.
    stages: 충진 구간 [(아래 높이, 위 높이, "1차 200"), ...]. 구간 경계에 선을 긋고 오른쪽에 이름을 쓴다."""

    def __init__(self, heights, diameters, guide_h: float | None, stages=None):
        super().__init__()
        self.h = np.asarray(heights, dtype=float)
        self.d = np.asarray(diameters, dtype=float)
        self.guide_h = guide_h
        self.stages = stages or []

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor("white"))
        if self.h.size < 2:
            p.drawText(self.rect(), Qt.AlignCenter, "곡선 자료 없음")
            return
        ml, mr, mt, mb = 90, 30, 20, 60
        W, H = self.width() - ml - mr, self.height() - mt - mb
        hmax = max(10.0, np.ceil(self.h.max() / 10) * 10)
        dmax = max(10.0, np.ceil(self.d.max() / 10) * 10)

        def P(d, h):
            return QPointF(ml + d / dmax * W, mt + H - h / hmax * H)

        grid = QPen(QColor("#e0e0e0"), 1)
        p.setPen(grid)
        font = QFont(self.font())
        font.setPixelSize(18)
        p.setFont(font)
        step_h = 10 if hmax <= 100 else 20
        for hv in np.arange(0, hmax + 0.1, step_h):
            p.setPen(grid)
            p.drawLine(P(0, hv), P(dmax, hv))
            p.setPen(QColor("#555"))
            p.drawText(QRectF(0, P(0, hv).y() - 12, ml - 10, 24), Qt.AlignRight | Qt.AlignVCenter, f"{hv:g}")
        step_d = 10 if dmax <= 100 else 20
        for dv in np.arange(0, dmax + 0.1, step_d):
            p.setPen(grid)
            p.drawLine(P(dv, 0), P(dv, hmax))
            p.setPen(QColor("#555"))
            p.drawText(QRectF(P(dv, 0).x() - 30, mt + H + 6, 60, 24), Qt.AlignCenter, f"{dv:g}")
        p.drawText(QRectF(ml, mt + H + 30, W, 26), Qt.AlignCenter, "지름 (mm)")
        p.save()
        p.translate(18, mt + H / 2)
        p.rotate(-90)
        p.drawText(QRectF(-80, -12, 160, 24), Qt.AlignCenter, "높이 (mm)")
        p.restore()
        green = QColor("#2e7d32")
        for i, (lo, hi, text) in enumerate(self.stages):
            if i < len(self.stages) - 1:
                p.setPen(QPen(green, 2, Qt.DotLine))
                p.drawLine(P(0, hi), P(dmax, hi))
            y = P(0, (lo + hi) / 2).y()
            box = QRectF(ml + W - 130, y - 14, 120, 28)
            p.fillRect(box, QColor(255, 255, 255, 210))
            p.setPen(green)
            p.drawText(box, Qt.AlignRight | Qt.AlignVCenter, text)
        if self.guide_h is not None:
            p.setPen(QPen(QColor("#ff8f00"), 2, Qt.DashLine))
            p.drawLine(P(0, self.guide_h), P(dmax, self.guide_h))
            p.drawText(P(dmax, self.guide_h) + QPointF(-160, -8), f"가이드 높이 {self.guide_h:g}")
        path = QPainterPath()
        path.moveTo(P(self.d[0], self.h[0]))
        for dv, hv in zip(self.d[1:], self.h[1:]):
            path.lineTo(P(dv, hv))
        p.setPen(QPen(QColor(ACCENT), 3))
        p.drawPath(path)
