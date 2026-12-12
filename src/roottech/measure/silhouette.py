"""실루엣 영상에서 용기 치수를 잰다.

배율 방식(scale_model) 두 가지:
- fixed: 고정 배율(mm_per_px). 보정 전 임시
- wall: 용기와 기준 핀이 같은 뒷면(조명면)에 붙어 있다고 보고 원근 식으로 지름을 구한다
  (docs/보정_지그_설계.md 4장 식). 초점거리(화소)와 뒷면까지 거리는 calibrate_wall()로
  지름을 아는 용기 두 개(또는 핀과 용기)로 구한다 (8.3·8.4장). 초점거리를 알면 용기 하나로
  뒷면 거리만 다시 구한다. 카메라 숙임은 아직 보정하지 않는다.

흐름: 이진화(Otsu) → 행마다 왼쪽·오른쪽 윤곽(서브픽셀) → 높이별 지름 곡선 →
가이드 높이 지름, 최대 외경, 전체 높이, 입구 지름. 기준 핀은 따로 확인한다.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import cv2
import numpy as np

# 실패 코드 → 화면 문장 (docs/UI_설계.md 4장)
ERRORS = {
    "no_container": "용기가 없습니다. 받침판에 용기를 놓으세요",
    "out_of_range": "용기가 측정 범위를 벗어났습니다. 벽과 옆 스토퍼에 붙여 놓으세요",
    "broken_contour": "용기 윤곽을 찾지 못했습니다",
    "pin": "기준 핀 확인 실패. 관리자에게 보정을 요청하세요",
    "camera": "카메라가 응답하지 않습니다",
    "light": "조명 통신 오류로 측정할 수 없습니다",
}


@dataclass
class PinCheck:
    status: str                  # "ok" | "warn" | "block"
    width_dev_pct: float | None  # 겉보기 지름 차이 %
    shift_px: float | None       # 중심 위치 차이 (화소)
    center_px: float | None = None
    width_px: float | None = None
    message: str = ""

    @property
    def label(self) -> str:
        return {"ok": "정상", "warn": "보정 권장", "block": "보정 필요"}[self.status]


@dataclass
class MeasureResult:
    ok: bool
    error: str | None = None             # ERRORS의 키
    message: str = ""
    guide_d: float | None = None         # 가이드 높이 지름 (PLC 전송값)
    guide_h: float | None = None
    max_od: float | None = None
    max_od_h: float | None = None
    height: float | None = None
    neck_d: float | None = None
    profile_h: np.ndarray = field(default_factory=lambda: np.zeros(0))
    profile_d: np.ndarray = field(default_factory=lambda: np.zeros(0))
    pin: PinCheck | None = None
    low_for_guide: bool = False          # 용기가 가이드 높이보다 낮음
    top_cut: bool = False                # 용기 윗부분이 영상 밖 (높이·입구 지름 없음)
    # 겹쳐 그리기용 (영상 좌표)
    edge_rows: np.ndarray = field(default_factory=lambda: np.zeros(0))
    edge_left: np.ndarray = field(default_factory=lambda: np.zeros(0))
    edge_right: np.ndarray = field(default_factory=lambda: np.zeros(0))
    top_row: float | None = None
    guide_row: float | None = None
    max_row: float | None = None
    neck_row: float | None = None

    def summary(self) -> dict:
        return {k: getattr(self, k) for k in ("guide_d", "guide_h", "max_od", "height", "neck_d")}


@dataclass
class MeasureSettings:
    mm_per_px: float = 0.12
    base_row_px: float = 2057
    container_cols_px: tuple[int, int] = (0, 1400)
    guide_height_mm: float = 30.0
    guide_band_mm: float = 2.0
    ignore_bottom_mm: float = 10.0
    neck_band_mm: float = 3.0
    min_height_mm: float = 15.0
    pin_diameter_mm: float = 16.0
    pin_roi_px: tuple[int, int, int, int] = (1440, 1700, 1000, 1450)
    pin_ref_center_px: float = 1565.67
    pin_ref_width_px: float = 133.33
    pin_warn_pct: float = 0.125
    pin_block_pct: float = 0.5
    pin_warn_px: float = 2.0
    pin_block_px: float = 5.0
    # 측정마다 기준 핀 확인: "off"(안 함, 기본) | "warn"(결과만 표시) | "block"(차단이면 PLC 전송 막음).
    # 핀은 셋업 때 기준을 잡는 용도이고 모든 측정에 필요한 것은 아니다 (2026-12-12 사용자 결정)
    pin_check: str = "off"
    # wall 모델 (calibrate_wall 결과)
    scale_model: str = "fixed"           # "fixed" | "wall"
    focal_px: float = 0.0                # 유효 초점거리 (화소)
    wall_z_mm: float = 0.0               # 카메라 투영 중심 → 뒷면(조명면) 거리
    center_col_px: float = -1.0          # 광축 열. 음수면 영상 가운데

    @classmethod
    def from_config(cls, cfg: dict, calib: dict | None = None) -> "MeasureSettings":
        s = cls()
        merged = dict(cfg)
        merged.update({k: v for k, v in (calib or {}).items() if v is not None})
        for name in s.__dataclass_fields__:
            if name not in merged:
                continue
            default, v = getattr(s, name), merged[name]
            setattr(s, name, tuple(v) if isinstance(default, tuple) else type(default)(v))
        return s

    def row_of(self, h_mm: float) -> float:
        return self.base_row_px - h_mm / self.mm_per_px

    def h_of(self, row: float) -> float:
        return (self.base_row_px - row) * self.mm_per_px


def threshold(img: np.ndarray) -> float:
    """밝은 배경과 어두운 실루엣의 중간 밝기.

    Otsu로 두 무리를 나눈 뒤 각 무리의 중앙값 사이 가운데를 쓴다. 윤곽 화소는 덮인 비율만큼 어두우므로
    중간 밝기를 지나는 곳이 실제 윤곽이다. Otsu 값을 그대로 쓰면 어두운 면적에 따라 윤곽이 치우친다.
    """
    small = img[::4, ::4]
    t, _ = cv2.threshold(small, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    dark, bright = small[small <= t], small[small > t]
    if dark.size == 0 or bright.size == 0:
        return float(t)
    return (float(np.median(dark)) + float(np.median(bright))) / 2


def _row_edges(row: np.ndarray, thr: float) -> tuple[float, float] | None:
    """한 행에서 가장 바깥쪽 어두운 구간의 왼쪽·오른쪽 윤곽(서브픽셀). 없으면 None."""
    dark = row < thr
    idx = np.flatnonzero(dark)
    if idx.size == 0:
        return None
    i0, i1 = idx[0], idx[-1]

    def cross(a, b):
        # 화소 a(밝음)와 b(어두움) 사이에서 값이 thr이 되는 위치
        va, vb = float(row[a]), float(row[b])
        if va == vb:
            return (a + b) / 2
        return a + (va - thr) / (va - vb) * (b - a)

    xl = cross(i0 - 1, i0) + 0.5 if i0 > 0 else 0.0
    xr = cross(i1, i1 + 1) + 0.5 if i1 < row.size - 1 else float(row.size)
    return xl, xr


def _wall_diameter(xl, xr, s: MeasureSettings, width: int):
    """윤곽 열(xl, xr) → 지름(mm). 원통 뒷면이 거리 wall_z_mm인 면에 닿아 있다고 본다.

    r = Zc·sinα / cosθc (4장 식), Zc = Zw − r  →  r = Zw·q / (1 + q),  q = sinα / cosθc
    """
    u0 = s.center_col_px if s.center_col_px >= 0 else width / 2
    tl = np.arctan((np.asarray(xl, float) - u0) / s.focal_px)
    tr = np.arctan((np.asarray(xr, float) - u0) / s.focal_px)
    q = np.sin((tr - tl) / 2) / np.cos((tr + tl) / 2)
    return 2 * s.wall_z_mm * q / (1 + q)


def _solve_wall(pin_lr, cont_lr, pin_d, cont_d, width, u0=-1.0):
    """핀과 용기 윤곽(열)과 실제 지름으로 초점거리(화소)와 뒷면 거리를 구한다. 이분법."""
    def predict(f):
        t = MeasureSettings(scale_model="wall", focal_px=f, wall_z_mm=1.0, center_col_px=u0)
        qp = _wall_diameter(*pin_lr, t, width) / 2      # Zw=1일 때 r/Zw = q/(1+q)
        zw = (pin_d / 2) / qp
        return zw, float(_wall_diameter(*cont_lr, MeasureSettings(scale_model="wall", focal_px=f, wall_z_mm=zw,
                                                                 center_col_px=u0), width))
    lo, hi = 300.0, 50000.0
    if not predict(lo)[1] < cont_d < predict(hi)[1]:
        raise ValueError(f"용기 지름 {cont_d} mm가 이 영상으로 맞출 수 있는 범위 "
                         f"({predict(lo)[1]:.1f}~{predict(hi)[1]:.1f} mm) 밖입니다")
    for _ in range(80):
        mid = (lo + hi) / 2
        if predict(mid)[1] < cont_d:
            lo = mid
        else:
            hi = mid
    f = (lo + hi) / 2
    return f, predict(f)[0]


@dataclass
class WallCalib:
    focal_px: float
    wall_z_mm: float
    pin_center_px: float
    pin_width_px: float
    cont_width_px: float
    rows: tuple[int, int]

    def values(self) -> dict:
        return {"scale_model": "wall", "focal_px": self.focal_px, "wall_z_mm": self.wall_z_mm,
                "pin_ref_center_px": self.pin_center_px, "pin_ref_width_px": self.pin_width_px}


def calibrate_wall(img: np.ndarray, s: MeasureSettings, container_d_mm: float) -> WallCalib:
    """기준 핀(pin_diameter_mm)과 지름을 아는 용기 하나로 wall 모델 값을 구한다.

    용기 지름은 핀 ROI와 같은 행 범위에서 잰다 (카메라 숙임 영향을 줄이려고).
    """
    if img.ndim != 2:
        img = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    thr = threshold(img)
    pc = check_pin(img, s, thr)
    if pc.center_px is None:
        raise ValueError(f"기준 핀을 찾지 못했습니다: {pc.message}")
    _, _, y0, y1 = s.pin_roi_px
    c0, c1 = s.container_cols_px
    region = img[:, c0:c1].astype(np.float32)
    ls, rs = [], []
    for r in range(y0, y1):
        e = _row_edges(region[r], thr)
        if e is None or e[0] <= 0.5 or e[1] >= region.shape[1] - 0.5:
            continue
        ls.append(e[0] + c0)
        rs.append(e[1] + c0)
    if len(ls) < 0.5 * (y1 - y0):
        raise ValueError("핀과 같은 높이에서 용기 윤곽을 찾지 못했습니다 (측정 영역 안에 용기가 있어야 합니다)")
    xl, xr = float(np.median(ls)), float(np.median(rs))
    if s.focal_px > 0:
        # 초점거리를 이미 알면(두 용기로 구함) 기준 용기 하나로 뒷면 거리만 다시 구한다.
        # 핀은 위치·크기 확인용으로만 등록한다 (핀이 용기 뒷면과 같은 면에 있다는 보장이 없어서, 8.4장)
        f = s.focal_px
        unit = MeasureSettings(scale_model="wall", focal_px=f, wall_z_mm=1.0, center_col_px=s.center_col_px)
        zw = container_d_mm / float(_wall_diameter(xl, xr, unit, img.shape[1]))
    else:
        pin_lr = (pc.center_px - pc.width_px / 2, pc.center_px + pc.width_px / 2)
        f, zw = _solve_wall(pin_lr, (xl, xr), s.pin_diameter_mm, container_d_mm, img.shape[1], s.center_col_px)
    return WallCalib(f, zw, pc.center_px, pc.width_px, xr - xl, (y0, y1))


def check_pin(img: np.ndarray, s: MeasureSettings, thr: float | None = None) -> PinCheck:
    x0, x1, y0, y1 = s.pin_roi_px
    roi = img[y0:y1, x0:x1].astype(np.float32)
    # 핀 주변 밝기만으로 중간값을 잡는다 (조명 가장자리 밝기 차이의 영향을 줄임)
    lo, hi = np.percentile(roi, 5), np.percentile(roi, 95)
    thr = (lo + hi) / 2 if hi - lo > 40 else (thr if thr is not None else threshold(img))
    lefts, rights = [], []
    for r in range(0, roi.shape[0], 2):
        e = _row_edges(roi[r], thr)
        if e is None or e[0] <= 0 or e[1] >= roi.shape[1]:
            continue
        lefts.append(e[0])
        rights.append(e[1])
    if len(lefts) < 20:
        return PinCheck("block", None, None, message="기준 핀이 보이지 않습니다")
    l, r = np.median(lefts), np.median(rights)
    width = r - l
    center = x0 + (l + r) / 2
    dev = (width / s.pin_ref_width_px - 1) * 100
    shift = center - s.pin_ref_center_px
    if abs(dev) > s.pin_block_pct or abs(shift) > s.pin_block_px:
        st = "block"
    elif abs(dev) > s.pin_warn_pct or abs(shift) > s.pin_warn_px:
        st = "warn"
    else:
        st = "ok"
    msg = f"편차 {dev:+.2f} %, 위치 {shift:+.1f} px"
    return PinCheck(st, float(dev), float(shift), float(center), float(width), msg)


def measure(img: np.ndarray, s: MeasureSettings) -> MeasureResult:
    if img.ndim != 2:
        img = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    thr = threshold(img)
    pin = check_pin(img, s, thr) if s.pin_check != "off" else None

    c0, c1 = s.container_cols_px
    bottom_row = int(s.row_of(s.ignore_bottom_mm))
    region = img[:bottom_row, c0:c1].astype(np.float32)
    dark_rows = np.flatnonzero((region < thr).any(axis=1))
    if dark_rows.size == 0 or s.h_of(dark_rows[0]) < s.min_height_mm:
        return MeasureResult(False, "no_container", ERRORS["no_container"], pin=pin)
    top = int(dark_rows[0])
    top_cut = top == 0          # 윗부분이 영상 밖: 지름은 재고 높이·입구는 비운다

    rows, lefts, rights = [], [], []
    for r in range(top, bottom_row):
        e = _row_edges(region[r], thr)
        if e is None:
            continue
        if e[0] <= 0.5 or e[1] >= region.shape[1] - 0.5:
            return MeasureResult(False, "out_of_range", ERRORS["out_of_range"], pin=pin)
        rows.append(r)
        lefts.append(e[0] + c0)
        rights.append(e[1] + c0)
    rows = np.asarray(rows, dtype=np.float64)
    lefts = np.asarray(lefts)
    rights = np.asarray(rights)
    expected = bottom_row - top
    if rows.size < 0.9 * expected:
        return MeasureResult(False, "broken_contour", ERRORS["broken_contour"], pin=pin)

    if s.scale_model == "wall":
        if s.focal_px <= 0 or s.wall_z_mm <= 0:
            raise ValueError("wall 모델 보정값(focal_px, wall_z_mm)이 없습니다")
        diam = _wall_diameter(lefts, rights, s, img.shape[1])
        # 세로 배율: 용기 중심 깊이의 화소 크기 (카메라 숙임은 무시)
        from dataclasses import replace
        s = replace(s, mm_per_px=float((s.wall_z_mm - np.median(diam) / 2) / s.focal_px))
    else:
        diam = (rights - lefts) * s.mm_per_px

    # 맨 윗줄: 윗면이 걸친 화소의 밝기로 서브픽셀 위치를 구한다
    col_mid = int(round((lefts[0] + rights[0]) / 2)) - c0
    at = float(region[top, col_mid])
    bg = float(np.median(region[max(0, top - 20):max(1, top - 5), :]))
    fg = float(np.median(region[top + 5:top + 15, col_mid])) if top + 15 < region.shape[0] else at
    frac = np.clip((bg - at) / max(bg - fg, 1e-6), 0, 1)   # 맨 윗줄 화소를 덮은 비율
    top_edge = top + 1 - frac
    height = s.h_of(top_edge)

    hts = s.h_of(rows + 0.5)

    # 1 mm 간격 곡선 (구간 중앙값)
    bins = np.arange(np.floor(hts.min()), np.ceil(hts.max()) + 1, 1.0)
    prof_h, prof_d = [], []
    for b0 in bins[:-1]:
        m = (hts >= b0) & (hts < b0 + 1)
        if m.any():
            prof_h.append(b0 + 0.5)
            prof_d.append(float(np.median(diam[m])))
    prof_h = np.asarray(prof_h)
    prof_d = np.asarray(prof_d)

    # 가이드 높이 지름
    g_lo, g_hi = s.guide_height_mm - s.guide_band_mm, s.guide_height_mm + s.guide_band_mm
    gm = (hts >= g_lo) & (hts <= g_hi)
    low = height < g_hi or not gm.any()
    guide_d = float(diam[gm].mean()) if gm.any() and not low else None

    # 최대 외경: 1 mm 곡선의 최댓값 (윤곽 잡음 영향을 줄이기 위해)
    k = int(np.argmax(prof_d))
    max_od, max_h = float(prof_d[k]), float(prof_h[k])

    # 입구 지름: 윗면에서 0.5 mm 아래 ~ neck_band 아래 구간의 중앙값
    nm = (hts <= height - 0.5) & (hts >= height - s.neck_band_mm)
    neck_d = float(np.median(diam[nm])) if nm.any() and not top_cut else None

    step = max(1, rows.size // 400)
    return MeasureResult(
        ok=True, guide_d=guide_d, guide_h=s.guide_height_mm, max_od=max_od, max_od_h=max_h,
        height=None if top_cut else float(height), neck_d=neck_d, profile_h=prof_h, profile_d=prof_d, pin=pin,
        low_for_guide=low, top_cut=top_cut,
        message="용기 윗부분이 화면 밖이라 높이·입구 지름은 잴 수 없습니다" if top_cut else "",
        edge_rows=rows[::step], edge_left=lefts[::step], edge_right=rights[::step],
        top_row=None if top_cut else float(top_edge), guide_row=s.row_of(s.guide_height_mm), max_row=s.row_of(max_h),
        neck_row=None if top_cut else s.row_of(height - s.neck_band_mm / 2),
    )


def sharpness(img: np.ndarray) -> float:
    """초점 지표 (라플라시안 분산). 클수록 선명하다. 설치 보조용."""
    small = img[::2, ::2]
    return float(cv2.Laplacian(small, cv2.CV_64F).var())
