"""실루엣 영상에서 용기 치수를 잰다.

배율 방식(scale_model) 세 가지:
- fixed: 고정 배율(mm_per_px). 보정 전 임시
- center: 기준 봉과 용기의 중심이 같은 깊이(같은 센터 라인)에 있다고 보고 원근 식으로 지름을 구한다
  (docs/보정_지그_설계.md 8.6장, 2026-12-13 현장 배치). 중심 깊이는 center_depth로 고른다:
  "rod"면 측정마다 봉 폭으로 구하고(카메라가 밀려도 따라감), "fixed"면 보정 때 구한 center_z_mm.
  봉이 용기보다 훨씬 가늘어 윤곽 치우침에 민감하므로, calibrate_center()가 봉과 지름을 아는 용기 하나로
  중심 깊이와 윤곽 치우침(edge_bias_px)을 함께 구한다. 초점거리는 원근 보정 항에만 들어가 공칭값이면 된다.
- wall: 용기 뒷면이 한 면(조명면)에 붙어 있다고 본다 (4장 식). 2026-12-15 현장 배치는 용기를 항상 조명에 붙인다
  (docs/보정_지그_설계.md 8.8장). calibrate_wall()이 지름을 아는 용기 하나로 그 면까지 거리(wall_z_mm)를 구한다.
  조명에 닿는 것은 가장 굵은 곳이므로, 측정할 때 가장 굵은 곳으로 용기 축 깊이(Zc = Zw/(1+q최대))를 구하고
  모든 행(입구·어깨 포함)을 그 깊이로 계산한다. 바닥 행은 카메라 높이(camera_height_mm)가 있으면 깊이마다 계산한다.
  초점거리는 공칭값(또는 두 용기 이상으로 맞춘 값)을 쓴다. 기준 봉은 지름 계산에 쓰지 않고 카메라가 움직였는지
  확인하는 데만 쓴다. 용기가 모두 넓어서(200 px 넘음) 윤곽 치우침의 영향이 작다.
카메라 숙임은 wall 모델에서만 넣는다: horizon_row_px(카메라와 같은 높이가 보이는 행)가 있으면 행마다 광축 방향 깊이와
높이를 그만큼 고친다 (2026-12-24, 8.10장). 높이는 윗면 테두리의 앞·뒤 끝 깊이로 계산한다.

흐름: 이진화(Otsu) → 행마다 왼쪽·오른쪽 윤곽(거친 값) → 윤곽마다 옆 밝기로 다시 잡기(서브픽셀) → 높이별 지름 곡선 →
가이드 높이 지름, 최대 외경, 전체 높이, 입구 지름. 기준 핀은 따로 확인한다.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import cv2
import numpy as np

# 실패 코드 → 화면 문장 (docs/UI_설계.md 4장)
ERRORS = {
    "no_container": "용기가 없습니다. 받침판에 용기를 놓으세요",
    "out_of_range": "용기가 측정 범위를 벗어났습니다. 조명 가운데에 붙여 놓으세요",
    "broken_contour": "용기 윤곽을 찾지 못했습니다",
    "pin": "기준 핀 확인 실패. 관리자에게 보정을 요청하세요",
    "rod": "기준 봉이 보이지 않아 거리를 구할 수 없습니다. 봉 위치를 확인하세요",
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
    depth_mm: float | None = None        # center·wall 모델: 이 측정에 쓴 용기 축 깊이 (mm)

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
    scale_model: str = "fixed"           # "fixed" | "wall" | "center"
    focal_px: float = 0.0                # 유효 초점거리 (화소). center 모델에서 0이면 공칭값 NOMINAL_FOCAL_PX
    wall_z_mm: float = 0.0               # 카메라 투영 중심 → 뒷면(조명면) 거리
    center_col_px: float = -1.0          # 광축 열. 음수면 영상 가운데
    # center 모델 (calibrate_center 결과)
    center_depth: str = "rod"            # "rod": 측정마다 봉으로 깊이 | "fixed": center_z_mm
    center_z_mm: float = 0.0             # 카메라 투영 중심 → 봉·용기 중심 깊이 (보정 때 값)
    edge_bias_px: float = 0.0            # 윤곽 한쪽이 바깥으로 치우친 양 (화소). 폭에서 2배를 뺀다
    # 윤곽마다 문턱값: 윤곽에서 gap~gap+win 화소 밖(배경)과 안(용기) 밝기의 가운데 (_refine_edges). gap 0이면 끔
    edge_gap_px: int = 20
    edge_win_px: int = 20
    # 경계 방식 (2026-12-17, docs/보정_지그_설계.md 8.9장): "mid" 배경과 용기 밝기의 가운데 (위 두 값 사용) |
    # "outer" 바깥에서 안쪽으로 처음 나오는 밝기 계단의 가장 가파른 곳. outer는 투명 용기와 반사 표면도 잰다
    # (옆면이 비치는 회색 띠에 끌리지 않음). 보정값이 경계 방식마다 다르므로 보정 결과(calibration.yaml)에 함께 저장한다
    edge_mode: str = "mid"
    outer_drop: float = 0.85             # outer: 국소 배경 밝기의 이 비율 아래로 3화소 이어지는 첫 곳을 용기로 본다
    # wall 모델 높이: 받침판 윗면 → 카메라 투영 중심 높이(mm). 0이면 base_row_px 고정.
    # 용기를 조명에 붙이면 가는 용기일수록 멀어져 바닥이 영상에서 위로 온다: 바닥 행 = 광축 행 + F·높이 / 깊이
    camera_height_mm: float = 0.0
    center_row_px: float = -1.0          # 광축 행. 음수면 영상 가운데
    # 지평선 행: 카메라 투영 중심과 같은 높이가 보이는 행. 광축 행보다 위(작음)면 카메라가 아래로 숙은 것.
    # 음수면 광축 행과 같다(숙임 없음). wall 모델에서만 쓴다 (2026-12-24, 8.10장)
    horizon_row_px: float = -1.0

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


def _cross_near(row: np.ndarray, x: float, t: float, side: int, a: int, b: int) -> float | None:
    """row[a:b]에서 값이 t를 지나는 곳 중 x에 가장 가까운 위치(서브픽셀). side −1: 밝→어둡, +1: 어둡→밝."""
    seg = row[a:b]
    if seg.size < 2:
        return None
    if side < 0:
        idx = np.flatnonzero((seg[:-1] >= t) & (seg[1:] < t))
    else:
        idx = np.flatnonzero((seg[:-1] < t) & (seg[1:] >= t))
    if idx.size == 0:
        return None
    i = int(idx[np.argmin(np.abs(idx + a + 1.0 - x))])
    va, vb = float(seg[i]), float(seg[i + 1])
    return a + i + (va - t) / (va - vb) + 0.5


def _refine_edges(row: np.ndarray, xl: float, xr: float, gap: int, win: int) -> tuple[float, float]:
    """거친 윤곽(xl, xr)을 윤곽마다 바로 옆 밝기로 다시 잡는다.

    조명 밝기가 자리마다 다르면(가장자리·아래쪽이 어둡다) 영상 전체 문턱값 하나로는 윤곽이 흐린 폭만큼 치우친다
    (2026-12-15 실물: 병 아래쪽이 위보다 1.6 % 굵게 나옴). 윤곽마다 바깥 배경(gap~gap+win 화소 밖)과 안쪽
    (gap~gap+win 화소 안, 가운데를 넘지 않음) 밝기의 가운데 값을 지나는 곳을 ±gap 안에서 찾는다.
    배경 창이 row 밖으로 나가 반도 안 남거나 지나는 곳이 없으면 그 윤곽은 거친 값을 그대로 쓴다.
    """
    if gap <= 0 or win <= 0:
        return xl, xr
    n = row.size
    mid = (xl + xr) / 2
    out = []
    for x, side in ((xl, -1), (xr, 1)):
        xi = int(x)
        if side < 0:
            bg = row[max(0, xi - gap - win):max(0, xi - gap)]
            fg = row[xi + gap:min(int(mid), xi + gap + win)]
        else:
            bg = row[min(n, xi + gap):min(n, xi + gap + win)]
            fg = row[max(int(mid) + 1, xi - gap - win):max(0, xi - gap)]
        if bg.size < win // 2:
            out.append(x)
            continue
        inner = row[min(xi, int(mid)):max(xi, int(mid)) + 1]
        fg_level = float(np.median(fg)) if fg.size >= 3 else float(inner.min())
        t = (float(np.median(bg)) + fg_level) / 2
        e = _cross_near(row, x, t, side, max(0, xi - gap), min(n, xi + gap + 1))
        out.append(x if e is None else e)
    return out[0], out[1]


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


NOMINAL_FOCAL_PX = 12.0 / 3.45e-3      # 12 mm 렌즈, 화소 3.45 µm


def _focal(s: MeasureSettings) -> float:
    return s.focal_px if s.focal_px > 0 else NOMINAL_FOCAL_PX


def _optical_row(s: MeasureSettings, img_h: int) -> float:
    return s.center_row_px if s.center_row_px >= 0 else img_h / 2


def _pitch(s: MeasureSettings, img_h: int) -> float:
    """카메라가 아래로 숙은 각(rad). horizon_row_px가 없으면 0."""
    if s.horizon_row_px < 0:
        return 0.0
    return float(np.arctan((_optical_row(s, img_h) - s.horizon_row_px) / _focal(s)))


def _drop(rows, s: MeasureSettings, img_h: int):
    """행 → 수평 거리 1 mm마다 카메라보다 내려가는 양 (tan). 위쪽은 음수."""
    a = np.arctan((np.asarray(rows, float) - _optical_row(s, img_h)) / _focal(s))
    return np.tan(a + _pitch(s, img_h))


def _row_of_drop(t: float, s: MeasureSettings, img_h: int) -> float:
    """_drop의 역함수."""
    return float(_optical_row(s, img_h) + _focal(s) * np.tan(np.arctan(t) - _pitch(s, img_h)))


def _wall_q(lefts, rights, rows, s: MeasureSettings, shape: tuple[int, int]):
    """wall 모델의 q. 카메라가 숙었으면 행마다 광축 방향 깊이가 수평 거리의 (cosθ + t·sinθ)배라 열 좌표에 곱한다."""
    h, w = shape
    th = _pitch(s, h)
    k = np.cos(th) + _drop(np.asarray(rows, float) + 0.5, s, h) * np.sin(th)
    return _center_q(lefts, rights, s, w, k)


def _center_q(xl, xr, s: MeasureSettings, width: int, k=1.0):
    """윤곽 열 → q = sinα / cosθc. 원통 중심 깊이 Zc에서 반지름 r = Zc·q (4장 식).

    윤곽 치우침(edge_bias_px)만큼 양쪽 윤곽을 안쪽으로 옮긴 뒤 계산한다. k: 카메라 숙임 배율 (_wall_q).
    """
    u0 = s.center_col_px if s.center_col_px >= 0 else width / 2
    f = _focal(s)
    b = s.edge_bias_px
    tl = np.arctan((np.asarray(xl, float) + b - u0) / f * k)
    tr = np.arctan((np.asarray(xr, float) - b - u0) / f * k)
    return np.sin((tr - tl) / 2) / np.cos((tr + tl) / 2)


def rod_depth(pc: "PinCheck", s: MeasureSettings, width: int) -> float:
    """기준 봉의 겉보기 윤곽으로 봉 중심 깊이(mm)를 구한다. Zc = rp / q."""
    q = float(_center_q(pc.center_px - pc.width_px / 2, pc.center_px + pc.width_px / 2, s, width))
    if q <= 0:
        raise ValueError("기준 봉 폭이 윤곽 치우침 보정값보다 작습니다")
    return (s.pin_diameter_mm / 2) / q


def _wall_diameter(xl, xr, s: MeasureSettings, width: int):
    """윤곽 열(xl, xr) → 지름(mm). 원통 뒷면이 거리 wall_z_mm인 면에 닿아 있다고 본다.

    r = Zc·sinα / cosθc (4장 식), Zc = Zw − r  →  r = Zw·q / (1 + q),  q = sinα / cosθc
    """
    u0 = s.center_col_px if s.center_col_px >= 0 else width / 2
    f = _focal(s)
    tl = np.arctan((np.asarray(xl, float) - u0) / f)
    tr = np.arctan((np.asarray(xr, float) - u0) / f)
    q = np.sin((tr - tl) / 2) / np.cos((tr + tl) / 2)
    return 2 * s.wall_z_mm * q / (1 + q)


def _solve_wall(pin_lr, cont_lr, pin_d, cont_d, width, u0=-1.0):
    """핀과 용기 윤곽(열)과 실제 지름으로 초점거리(화소)와 뒷면 거리를 구한다. 이분법.

    핀도 용기와 같은 면에 붙어 있을 때만 맞다. 실물에서는 그렇지 않았고(8.4장) 지금 배치도 봉이 조명면에서
    떨어져 있어(8.8장) calibrate_wall은 이 함수를 쓰지 않는다.
    """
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


def _container_edges_at_pin_rows(img, s: MeasureSettings, thr: float) -> tuple[float, float]:
    """핀 ROI와 같은 행 범위에서 용기 윤곽(열)의 중앙값."""
    _, _, y0, y1 = s.pin_roi_px
    c0, c1 = s.container_cols_px
    region = img[:, c0:c1].astype(np.float32)
    ls, rs = [], []
    for r in range(y0, y1):
        e = _row_edges(region[r], thr)
        if e is None or e[0] <= 0.5 or e[1] >= region.shape[1] - 0.5:
            continue
        e = _refine_edges(region[r], e[0], e[1], s.edge_gap_px, s.edge_win_px)
        ls.append(e[0] + c0)
        rs.append(e[1] + c0)
    if len(ls) < 0.5 * (y1 - y0):
        raise ValueError("핀과 같은 높이에서 용기 윤곽을 찾지 못했습니다 (측정 영역 안에 용기가 있어야 합니다)")
    return float(np.median(ls)), float(np.median(rs))


@dataclass
class CenterCalib:
    center_z_mm: float
    edge_bias_px: float
    focal_px: float
    pin_center_px: float
    pin_width_px: float
    cont_width_px: float
    rows: tuple[int, int]

    def values(self) -> dict:
        return {"scale_model": "center", "center_z_mm": self.center_z_mm, "edge_bias_px": self.edge_bias_px,
                "focal_px": self.focal_px, "pin_ref_center_px": self.pin_center_px,
                "pin_ref_width_px": self.pin_width_px}


def _solve_center(pin_lr, cont_lr, pin_d, cont_d, s: MeasureSettings, width: int) -> tuple[float, float]:
    """봉과 용기(같은 중심 깊이)의 윤곽과 실제 지름으로 중심 깊이와 윤곽 치우침을 구한다. 이분법.

    치우침 b가 커지면 가는 봉의 폭이 상대적으로 더 줄어 깊이가 커지고 용기 지름이 커진다 (단조 증가).
    """
    from dataclasses import replace

    def predict(b):
        t = replace(s, edge_bias_px=b)
        q_pin = float(_center_q(*pin_lr, t, width))
        zc = (pin_d / 2) / q_pin
        return zc, 2 * zc * float(_center_q(*cont_lr, t, width))

    pin_w = pin_lr[1] - pin_lr[0]
    lo, hi = -5.0, min(5.0, pin_w / 2 - 1.0)
    d_lo, d_hi = predict(lo)[1], predict(hi)[1]
    if not d_lo < cont_d < d_hi:
        raise ValueError(f"용기 지름 {cont_d} mm가 이 영상으로 맞출 수 있는 범위 ({d_lo:.1f}~{d_hi:.1f} mm) 밖입니다. "
                         "봉 지름·봉 영역을 확인하세요")
    for _ in range(80):
        mid = (lo + hi) / 2
        if predict(mid)[1] < cont_d:
            lo = mid
        else:
            hi = mid
    b = (lo + hi) / 2
    return predict(b)[0], b


def calibrate_center(img: np.ndarray, s: MeasureSettings, container_d_mm: float) -> CenterCalib:
    """기준 봉(pin_diameter_mm)과 지름을 아는 용기 하나로 center 모델 값(중심 깊이, 윤곽 치우침)을 구한다.

    봉과 용기의 중심이 같은 깊이(같은 센터 라인)에 있어야 한다. 용기 지름은 봉 영역과 같은 행에서 잰다.
    """
    if img.ndim != 2:
        img = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    thr = threshold(img)
    pc = check_pin(img, s, thr)
    if pc.center_px is None:
        raise ValueError(f"기준 봉을 찾지 못했습니다: {pc.message}")
    xl, xr = _container_edges_at_pin_rows(img, s, thr)
    pin_lr = (pc.center_px - pc.width_px / 2, pc.center_px + pc.width_px / 2)
    zc, b = _solve_center(pin_lr, (xl, xr), s.pin_diameter_mm, container_d_mm, s, img.shape[1])
    _, _, y0, y1 = s.pin_roi_px
    return CenterCalib(zc, b, _focal(s), pc.center_px, pc.width_px, xr - xl, (y0, y1))


def calibrate_wall(img: np.ndarray, s: MeasureSettings, container_d_mm: float) -> WallCalib:
    """뒷면을 조명면에 붙인, 지름을 아는 용기 하나로 wall 모델의 면 거리(wall_z_mm)를 구한다.

    용기에서 가장 굵은 곳(조명에 닿는 곳, 약 1 mm 구간의 중앙값)이 container_d_mm라고 본다.
    초점거리는 설정값(0이면 공칭값)을 그대로 쓴다. 기준 봉은 위치·크기 확인용으로 함께 등록한다
    (봉이 그 면에 붙어 있다는 보장이 없어서, 8.4장·8.8장).
    """
    if img.ndim != 2:
        img = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    thr = threshold(img)
    pc = check_pin(img, s, thr)
    if pc.center_px is None:
        raise ValueError(f"기준 봉을 찾지 못했습니다: {pc.message}")
    scan = _scan_edges(img, s, thr)
    if isinstance(scan, str):
        raise ValueError(ERRORS[scan])
    _, rows, lefts, rights = scan
    q = _wall_q(lefts, rights, rows, s, img.shape)
    k, qmax = _widest(q, rows)
    zw = (container_d_mm / 2) * (1 + qmax) / qmax
    sel = (rows // WIDEST_STEP).astype(int) == k
    return WallCalib(_focal(s), zw, pc.center_px, pc.width_px, float(np.median((rights - lefts)[sel])),
                     (int(rows[sel].min()), int(rows[sel].max()) + 1))


WIDEST_STEP = 8          # 가장 굵은 곳을 찾을 때 묶는 행 수 (약 1 mm)


def _widest(q: np.ndarray, rows: np.ndarray) -> tuple[int, float]:
    """WIDEST_STEP 행씩 묶은 중앙값 중 가장 큰 묶음 (번호, q). 윤곽 잡음·먼지 한 줄에 흔들리지 않게."""
    keys = (rows // WIDEST_STEP).astype(int)
    best_k, best = -1, -np.inf
    for k in np.unique(keys):
        v = float(np.median(q[keys == k]))
        if v > best:
            best_k, best = int(k), v
    return best_k, best


def _rim_depth(t: float, depth_mm: float, rim_d_mm: float) -> float:
    """윗면 테두리에서 영상의 가장 위로 보이는 점까지 수평 거리. 카메라보다 높으면(t < 0) 앞쪽 끝, 낮으면 뒤쪽 끝."""
    return depth_mm - rim_d_mm / 2 if t < 0 else depth_mm + rim_d_mm / 2


def calibrate_height(img: np.ndarray, s: MeasureSettings, height_mm: float) -> float:
    """높이를 아는 용기(조명에 붙임)로 받침판 위 카메라 투영 중심 높이(camera_height_mm)를 구한다.

    wall 모델 보정이 먼저 있어야 한다. 받침판을 바꾸면 이 값을 다시 구한다.
    """
    r = measure(img, s)
    if not r.ok or r.top_row is None or r.depth_mm is None or r.neck_d is None:
        raise ValueError(r.message or "용기 윗면을 찾지 못했습니다")
    t = float(_drop(r.top_row, s, img.shape[0]))
    return height_mm + t * _rim_depth(t, r.depth_mm, r.neck_d)


@dataclass
class StepCalib:
    wall_z_mm: float
    edge_bias_px: float
    camera_height_mm: float
    focal_px: float
    horizon_row_px: float
    depth_mm: float                      # 시편 축 깊이
    width_px: tuple[float, float]        # 위 단, 넓은 단의 겉보기 폭

    def values(self) -> dict:
        return {"scale_model": "wall", "focal_px": self.focal_px, "wall_z_mm": self.wall_z_mm,
                "edge_bias_px": self.edge_bias_px, "camera_height_mm": self.camera_height_mm,
                "horizon_row_px": self.horizon_row_px}


STEP_MARGIN = 0.15        # 계단 시편: 단마다 위아래 이 비율의 행은 모서리라 쓰지 않는다


def _step_rows(w: np.ndarray, rows: np.ndarray, top_d: float, wide_d: float) -> tuple[np.ndarray, np.ndarray]:
    """행마다 폭으로 위 단과 넓은 단의 행을 고른다 (불리언 배열 두 개). 다른 단(예: 맨 아래 작은 단)은 뺀다."""
    w_wide = _widest(w, rows)[1]
    out = []
    for target in (w_wide * top_d / wide_d, w_wide):
        idx = np.flatnonzero(np.abs(w / target - 1) < 0.015)     # 두 단 비율 오차 여유 1.5 %
        if idx.size == 0:
            raise ValueError("계단 시편의 두 단을 찾지 못했습니다. 지름 값과 시편 위치를 확인하세요")
        run = max(np.split(idx, np.flatnonzero(np.diff(idx) > 3) + 1), key=len)
        cut = int(len(run) * STEP_MARGIN)
        run = run[cut:len(run) - cut]
        if len(run) < 20:
            raise ValueError("계단 시편의 단이 너무 짧게 보입니다")
        m = np.zeros(w.size, bool)
        m[run] = True
        out.append(m)
    return out[0], out[1]


def calibrate_step(img: np.ndarray, s: MeasureSettings, top_d_mm: float, wide_d_mm: float,
                   height_mm: float) -> StepCalib:
    """계단 시편 하나(조명에 붙임)로 wall 모델 값과 카메라 높이를 함께 구한다 (8.10장).

    위 단(top_d_mm)과 가장 넓은 단(wide_d_mm)은 같은 축이므로 깊이가 같다. 두 지름에서 나온 깊이가 같아지는 값이
    윤곽 치우침이고, 넓은 단 뒷면이 조명에 닿으므로 조명면 거리 = 축 깊이 + 넓은 단 반지름이다.
    전체 높이(height_mm)로 받침판 위 카메라 높이를 구한다. 초점거리와 지평선 행은 설정값을 그대로 쓴다.
    """
    from dataclasses import replace
    if img.ndim != 2:
        img = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    scan = _scan_edges(img, s, threshold(img))
    if isinstance(scan, str):
        raise ValueError(ERRORS[scan])
    _, rows, lefts, rights = scan
    w = rights - lefts
    m_top, m_wide = _step_rows(w, rows, top_d_mm, wide_d_mm)

    def depths(b):
        q = _wall_q(lefts, rights, rows, replace(s, edge_bias_px=b), img.shape)
        return top_d_mm / 2 / float(np.median(q[m_top])), wide_d_mm / 2 / float(np.median(q[m_wide]))

    # 치우침이 커지면 가는 단의 폭이 상대적으로 더 줄어 그쪽 깊이가 더 커진다 (차이가 단조 증가)
    diff = lambda b: depths(b)[0] - depths(b)[1]      # noqa: E731
    lo, hi = -5.0, 5.0
    if not diff(lo) < 0 < diff(hi):
        raise ValueError("두 단의 지름이 영상과 맞지 않습니다. 지름 값과 시편 위치를 확인하세요")
    for _ in range(40):
        mid = (lo + hi) / 2
        if diff(mid) < 0:
            lo = mid
        else:
            hi = mid
    b = (lo + hi) / 2
    zc = depths(b)[1]
    zw = zc + wide_d_mm / 2
    cal = replace(s, scale_model="wall", focal_px=_focal(s), wall_z_mm=zw, edge_bias_px=b)
    hc = calibrate_height(img, cal, height_mm)
    return StepCalib(zw, b, hc, _focal(s), s.horizon_row_px, zc,
                     (float(np.median(w[m_top])), float(np.median(w[m_wide]))))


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
        e = _refine_edges(roi[r], e[0], e[1], s.edge_gap_px, s.edge_win_px)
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


def _container_top(region: np.ndarray, thr: float, max_gap: int = 10) -> int | None:
    """영역 아래 끝(받침판 쪽)에서 이어지는 어두운 행 덩어리의 맨 윗행. 없으면 None.

    조명 위 먼지 같은 작은 점을 용기 윗면으로 잡지 않게 아래 끝에 닿는 덩어리만 본다 (2026-12-15 실물:
    2 px 먼지 때문에 "윤곽을 찾지 못했습니다"). 투명 입구처럼 몇 줄 비는 곳은 max_gap 행까지 이어 본다.
    """
    return _top_of_mask(region < thr, max_gap)


def _top_of_mask(mask: np.ndarray, max_gap: int = 10) -> int | None:
    dark_rows = np.flatnonzero(mask.any(axis=1))
    if dark_rows.size == 0 or dark_rows[-1] < mask.shape[0] - 1 - max_gap:
        return None
    gaps = np.flatnonzero(np.diff(dark_rows) > max_gap)
    return int(dark_rows[gaps[-1] + 1]) if gaps.size else int(dark_rows[0])


OUTER_BG_PX = 30          # outer: 영역 양 끝 이 폭은 배경으로 본다 (이것이 문턱값보다 어두우면 용기가 영역 끝에 닿음)
OUTER_WIN_PX = 25         # outer: 국소 배경 = 이 폭 창의 최댓값
OUTER_GAP_PX = 5          # outer: 창은 볼 화소보다 이만큼 바깥에서 끝난다 (계단이 2~3 px라 계단에 걸리지 않게)
OUTER_EDGE_DARK = 0.5     # outer: 영역 끝 배경이 행에서 가장 밝은 곳의 이 비율보다 어두우면 용기가 끝에 닿음
                          # (실물 2026-12-17: 조명 가장자리 어두워짐 약 0.75, 불투명 용기 약 0.1)


def _first_drop(region: np.ndarray, drop: float, run: int = 3) -> tuple[np.ndarray, np.ndarray]:
    """행마다 왼쪽(바깥)에서 안쪽으로: 바로 바깥 국소 배경(OUTER_WIN_PX 창의 최댓값)의 drop배 아래로 run화소 이어지는
    첫 열. 돌려주는 것: (첫 열 배열, 찾았는지 배열). 국소 배경을 쓰는 것은 조명이 가장자리로 갈수록 어두워서다
    (2026-12-17 실물: 영역 끝 배경 기준이면 투명 병 경계 170→135가 기준을 못 넘어 안쪽 무늬를 잡음)."""
    h, n = region.shape
    win = np.lib.stride_tricks.sliding_window_view(region, OUTER_WIN_PX, axis=1).max(axis=2)  # 창 시작 j: j..j+W-1
    off = OUTER_WIN_PX + OUTER_GAP_PX - 1          # 열 i의 창 시작 = i - off
    i0 = max(OUTER_BG_PX, off)
    cols = np.arange(i0, n)
    below = region[:, cols] < drop * win[:, cols - off]
    ok = below[:, :below.shape[1] - run + 1].copy()
    for k in range(1, run):
        ok &= below[:, k:below.shape[1] - run + 1 + k]
    found = ok.any(axis=1)
    first = np.where(found, ok.argmax(axis=1) + i0, -1)
    return first, found


def _step_at(seg: np.ndarray, i: int, back: int = 8, fwd: int = 6) -> float:
    """seg(바깥→안쪽)에서 i 근처(back 앞 ~ fwd 뒤) 밝기가 가장 가파르게 떨어지는 경계 위치 (화소 경계 좌표, 서브픽셀)."""
    a, b = max(1, i - back), min(seg.size - 1, i + fwd)
    g = seg[a - 1:b] - seg[a:b + 1]          # g[k]: 화소 a-1+k → a+k 하강량, 경계 좌표 a+k
    k = int(np.argmax(g))
    off = 0.0
    if 0 < k < g.size - 1:
        y0, y1, y2 = float(g[k - 1]), float(g[k]), float(g[k + 1])
        den = y0 - 2 * y1 + y2
        off = 0.5 * (y0 - y2) / den if den != 0 else 0.0
    return a + k + off


def _scan_edges_outer(img: np.ndarray, s: MeasureSettings, thr: float):
    """edge_mode "outer": 행마다 양쪽 바깥에서 안쪽으로 처음 나오는 밝기 계단을 윤곽으로 잡는다.

    투명 용기는 몸통이 배경보다 15~50 % 어둡고 바깥 경계에 뚜렷한 계단이 있지만, 안쪽 밝기가 들쭉날쭉해 "mid"
    방식의 가운데 밝기를 넘나든다 (2026-12-17 실물: 라벨 글자로 윤곽이 잡힘). 반사 표면은 계단 안쪽에 회색 띠가
    있어 "mid"는 윤곽이 안쪽으로 밀린다 (위 원통 Ø30.01이 29.08).
    """
    c0, c1 = s.container_cols_px
    bottom_row = int(s.row_of(s.ignore_bottom_mm))
    region = cv2.GaussianBlur(img[:bottom_row, c0:c1].astype(np.float32), (1, 5), 0)
    n = region.shape[1]
    fl, okl = _first_drop(region, s.outer_drop)
    fr, okr = _first_drop(region[:, ::-1], s.outer_drop)
    mask = np.zeros(region.shape, bool)
    mask[okl, 0] = True                      # 용기가 있는 행 (윗면 찾기용)
    top = _top_of_mask(mask & okr[:, None])
    if top is None or s.h_of(top) < s.min_height_mm:
        return "no_container"
    # 영역 끝 배경이 그 행의 가장 밝은 곳의 OUTER_EDGE_DARK배보다 어두우면 용기가 영역 끝에 닿은 것.
    # 영상 전체 문턱값은 쓰지 않는다: 조명이 가장자리로 갈수록 어두워 투명 용기 영상에서는 배경도 문턱값 아래로 간다
    bg_l = np.median(region[:, :OUTER_BG_PX], axis=1)
    bg_r = np.median(region[:, -OUTER_BG_PX:], axis=1)
    bright = np.percentile(region[top:bottom_row], 98, axis=1)
    rows, lefts, rights = [], [], []
    for r in range(top, bottom_row):
        if min(bg_l[r], bg_r[r]) < OUTER_EDGE_DARK * bright[r - top]:
            return "out_of_range"
        if not (okl[r] and okr[r]):
            continue
        xl = _step_at(region[r], int(fl[r]))
        xr = n - _step_at(region[r, ::-1], int(fr[r]))
        if xr - xl < 2:
            continue
        rows.append(r)
        lefts.append(xl + c0)
        rights.append(xr + c0)
    if len(rows) < 0.9 * (bottom_row - top):
        return "broken_contour"
    return top, np.asarray(rows, dtype=np.float64), np.asarray(lefts), np.asarray(rights)


def _scan_edges(img: np.ndarray, s: MeasureSettings, thr: float):
    """용기 윗면 행과 행마다 윤곽(열)을 돌려준다. 실패하면 ERRORS의 키(str)."""
    if s.edge_mode == "outer":
        return _scan_edges_outer(img, s, thr)
    c0, c1 = s.container_cols_px
    bottom_row = int(s.row_of(s.ignore_bottom_mm))
    region = img[:bottom_row, c0:c1].astype(np.float32)
    top = _container_top(region, thr)
    if top is None or s.h_of(top) < s.min_height_mm:
        return "no_container"
    rows, lefts, rights = [], [], []
    for r in range(top, bottom_row):
        e = _row_edges(region[r], thr)
        if e is None:
            continue
        if e[0] <= 0.5 or e[1] >= region.shape[1] - 0.5:
            return "out_of_range"
        e = _refine_edges(region[r], e[0], e[1], s.edge_gap_px, s.edge_win_px)
        rows.append(r)
        lefts.append(e[0] + c0)
        rights.append(e[1] + c0)
    if len(rows) < 0.9 * (bottom_row - top):
        return "broken_contour"
    return top, np.asarray(rows, dtype=np.float64), np.asarray(lefts), np.asarray(rights)


def measure(img: np.ndarray, s: MeasureSettings) -> MeasureResult:
    if img.ndim != 2:
        img = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    thr = threshold(img)
    pin = check_pin(img, s, thr) if s.pin_check != "off" else None

    c0 = s.container_cols_px[0]
    scan = _scan_edges(img, s, thr)
    if isinstance(scan, str):
        return MeasureResult(False, scan, ERRORS[scan], pin=pin)
    top, rows, lefts, rights = scan
    region = img[:, c0:s.container_cols_px[1]].astype(np.float32)
    top_cut = top == 0          # 윗부분이 영상 밖: 지름은 재고 높이·입구는 비운다

    depth = None
    if s.scale_model == "center":
        if s.center_depth == "rod":
            pc = pin if pin is not None and pin.center_px is not None else check_pin(img, s, thr)
            if pc.center_px is None:
                return MeasureResult(False, "rod", ERRORS["rod"], pin=pin)
            depth = rod_depth(pc, s, img.shape[1])
        else:
            if s.center_z_mm <= 0:
                raise ValueError("center 모델 보정값(center_z_mm)이 없습니다")
            depth = s.center_z_mm
        diam = 2 * depth * _center_q(lefts, rights, s, img.shape[1])
        from dataclasses import replace
        s = replace(s, mm_per_px=float(depth / _focal(s)))
    elif s.scale_model == "wall":
        if s.wall_z_mm <= 0:
            raise ValueError("wall 모델 보정값(wall_z_mm)이 없습니다")
        # 조명에 닿는 것은 가장 굵은 곳: 반지름 R = Zw·q/(1+q) → 축 깊이 Zc = Zw − R = Zw/(1+q최대).
        # 입구·어깨 같은 가는 행도 같은 축 깊이로 계산한다 (행마다 뒷면이 닿는다고 보면 입구가 약 4 % 커짐)
        q = _wall_q(lefts, rights, rows, s, img.shape)
        depth = s.wall_z_mm / (1 + _widest(q, rows)[1])
        diam = 2 * depth * q
        # 세로 배율: 용기 축 깊이의 화소 크기. 바닥 행은 카메라 높이가 있으면 깊이에 따라 달라진다
        from dataclasses import replace
        s = replace(s, mm_per_px=float(depth / _focal(s)))
        if s.camera_height_mm > 0:
            s = replace(s, base_row_px=_row_of_drop(s.camera_height_mm / depth, s, img.shape[0]))
    else:
        diam = (rights - lefts) * s.mm_per_px

    # 윗면: 가운데 열들에서 윗면 앞뒤 몇 줄이 덮인 비율을 더해 서브픽셀 위치를 구한다. 윤곽이 몇 줄에 걸쳐 흐려도
    # 치우치지 않는다 (맨 윗줄 하나만 보면 흐린 만큼 위로 잡힘, 2026-12-24 약 0.3 px)
    col_mid = int(round((lefts[0] + rights[0]) / 2)) - c0
    mid = region[:, max(0, col_mid - 10):col_mid + 11].mean(axis=1)
    bg = float(np.median(region[max(0, top - 20):max(1, top - 5), :]))
    if top + 15 < region.shape[0]:
        fg = float(np.median(mid[top + 5:top + 15]))
        r0, r1 = max(0, top - 4), top + 5
        cover = np.clip((bg - mid[r0:r1]) / max(bg - fg, 1e-6), 0, 1)
        top_edge = r1 - float(cover.sum())
    else:
        top_edge = float(top)
    # 행 ↔ 높이. 카메라 높이를 알면(wall) 용기 축 깊이에서 각도로, 아니면 바닥 행과 배율로
    angular = s.scale_model == "wall" and s.camera_height_mm > 0
    if angular:
        def h_of(row):
            return s.camera_height_mm - depth * _drop(row, s, img.shape[0])

        def row_of(h):
            return _row_of_drop((s.camera_height_mm - h) / depth, s, img.shape[0])
    else:
        h_of, row_of = s.h_of, s.row_of
    height = h_of(top_edge)          # 용기 축 깊이로 본 윗면 높이 (아래 구간들의 기준)

    hts = h_of(rows + 0.5)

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

    # 전체 높이: 영상의 윗면은 테두리의 앞쪽 끝(카메라보다 높을 때) 또는 뒤쪽 끝(낮을 때)이다 (8.8·8.10장).
    # 축 깊이로 보면 넓은 용기일수록 틀린다 (2026-12-17 실물 +0.9~+1.7 mm)
    total = height
    if angular and neck_d is not None:
        t = float(_drop(top_edge, s, img.shape[0]))
        total = s.camera_height_mm - t * _rim_depth(t, depth, neck_d)

    step = max(1, rows.size // 400)
    return MeasureResult(
        ok=True, guide_d=guide_d, guide_h=s.guide_height_mm, max_od=max_od, max_od_h=max_h,
        height=None if top_cut else float(total), neck_d=neck_d, profile_h=prof_h, profile_d=prof_d, pin=pin,
        low_for_guide=low, top_cut=top_cut,
        message="용기 윗부분이 화면 밖이라 높이·입구 지름은 잴 수 없습니다" if top_cut else "",
        edge_rows=rows[::step], edge_left=lefts[::step], edge_right=rights[::step],
        top_row=None if top_cut else float(top_edge), guide_row=row_of(s.guide_height_mm), max_row=row_of(max_h),
        neck_row=None if top_cut else row_of(height - s.neck_band_mm / 2), depth_mm=depth,
    )


def sharpness(img: np.ndarray) -> float:
    """초점 지표 (라플라시안 분산). 클수록 선명하다. 설치 보조용."""
    small = img[::2, ::2]
    return float(cv2.Laplacian(small, cv2.CV_64F).var())
