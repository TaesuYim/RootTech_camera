import pytest

from roottech.config import AppConfig
from roottech.devices.camera import SimCamera
from roottech.measure.silhouette import MeasureSettings, measure


@pytest.fixture(scope="module")
def settings():
    # 기본 설정만 쓴다 (이 PC의 app.local.yaml 시험 값에 영향받지 않게)
    from roottech.config import read_yaml
    cfg = dict(read_yaml(AppConfig().base_path)["measure"])
    cfg["pin_check"] = "block"          # 핀 확인 동작도 함께 시험
    return MeasureSettings.from_config(cfg)


@pytest.fixture
def cam():
    c = SimCamera()
    c.open()
    return c


@pytest.mark.parametrize("index", range(5))
def test_dimensions(cam, settings, index):
    cam.select(index)
    c = cam.sample
    r = measure(cam.grab(), settings)
    assert r.ok
    assert r.max_od == pytest.approx(c.body_d, abs=0.05)
    assert r.height == pytest.approx(c.height, abs=0.1)
    assert r.neck_d == pytest.approx(c.neck_d, abs=0.1)
    assert r.pin.status == "ok"
    if c.height > settings.guide_height_mm + settings.guide_band_mm:
        assert r.guide_d == pytest.approx(float(c.radius(__import__("numpy").array([30.0]))[0] * 2), abs=0.05)


def test_no_container(cam, settings):
    cam.present = False
    assert measure(cam.grab(), settings).error == "no_container"


def test_out_of_range(cam, settings):
    cam.offset_mm = -80
    assert measure(cam.grab(), settings).error == "out_of_range"


def test_pin_moved(cam, settings):
    cam.pin_shift_px = 3
    assert measure(cam.grab(), settings).pin.status == "warn"
    cam.pin_shift_px = 8
    assert measure(cam.grab(), settings).pin.status == "block"


def test_low_container(cam, settings):
    from roottech.devices.camera import SimContainer
    cam.samples = [SimContainer("낮은 통", 60, 25, 50, 3, 3)]
    cam.select(0)
    r = measure(cam.grab(), settings)
    assert r.ok and r.low_for_guide and r.guide_d is None


def _cyl_edges(x_mm, r, f, zw, u0):
    """뒷면이 거리 zw 면에 닿은 반지름 r 원통의 실루엣 윤곽 열."""
    import numpy as np
    zc = zw - r
    tc, a = np.arctan(x_mm / zc), np.arcsin(r / np.hypot(x_mm, zc))
    return u0 + f * np.tan(tc - a), u0 + f * np.tan(tc + a)


def test_wall_model_roundtrip():
    """핀과 기준 용기로 초점거리·뒷면 거리를 되찾고, 다른 지름 용기를 바르게 잰다."""
    from roottech.measure.silhouette import _solve_wall, _wall_diameter
    f, zw, width = 1900.0, 180.0, 2448
    u0 = width / 2
    pin = _cyl_edges(60.0, 1.5, f, zw, u0)
    ref = _cyl_edges(-10.0, 37.5, f, zw, u0)
    f2, zw2 = _solve_wall(pin, ref, 3.0, 75.0, width)
    assert f2 == pytest.approx(f, rel=1e-4)
    assert zw2 == pytest.approx(zw, rel=1e-4)
    s = MeasureSettings(scale_model="wall", focal_px=f2, wall_z_mm=zw2)
    for d, x in ((40.0, 0.0), (60.0, -25.0), (90.0, 5.0)):
        assert float(_wall_diameter(*_cyl_edges(x, d / 2, f, zw, u0), s, width)) == pytest.approx(d, abs=0.01)


def test_top_cut_measures_diameter(cam, settings):
    """윗부분이 영상 밖이어도 지름은 재고 높이는 비운다."""
    import numpy as np
    img = cam.grab()
    c0, c1 = settings.container_cols_px
    mid = int(np.mean(np.flatnonzero(img[1500, c0:c1] < 100))) + c0
    img[:1500, mid - 30:mid + 30] = 0   # 위 끝까지 닿는 긴 목
    r = measure(img, settings)
    assert r.ok and r.top_cut and r.height is None and r.neck_d is None and r.max_od is not None


def test_pin_check_off(cam, settings):
    """핀 확인을 끄면 핀이 없어도 측정하고 pin은 None."""
    from dataclasses import replace
    cam.pin_shift_px = 50
    r = measure(cam.grab(), replace(settings, pin_check="off"))
    assert r.ok and r.pin is None


def _center_image(rod, cont, f=3600.0, zc=404.0, bias=0.0, width=2448, height=2048, top=400):
    """봉(왼쪽)과 용기 중심이 같은 깊이 zc인 원근 실루엣 영상. rod/cont = (중심 X mm, 지름 mm).

    bias: 윤곽이 양쪽으로 바깥에 치우친 양 (화소, 반사·흐림 흉내).
    """
    import numpy as np
    u0 = width / 2
    img = np.full((height, width), 220.0, dtype=np.float32)
    cols = np.arange(width, dtype=np.float32)
    for (x, d), r0 in ((rod, 0), (cont, top)):
        xl, xr = _cyl_edges(x, d / 2, f, zc + d / 2, u0)   # _cyl_edges는 뒷면 깊이를 받는다
        xl, xr = xl - bias, xr + bias
        cover = np.clip(np.minimum(cols + 1, xr) - np.maximum(cols, xl), 0, 1)
        img[r0:] = np.minimum(img[r0:], 220.0 - 200.0 * cover)
    return img.astype(np.uint8)


@pytest.fixture
def center_settings():
    return MeasureSettings(scale_model="center", center_depth="rod", pin_diameter_mm=10.0,
                           pin_roi_px=(150, 450, 600, 1400), container_cols_px=(700, 2448),
                           mm_per_px=0.11, base_row_px=2057, ignore_bottom_mm=10.0)


@pytest.mark.parametrize("bias", [0.0, 0.4])
@pytest.mark.parametrize("focal", [3600.0, 0.0])     # 0 = 공칭 3478 px (실제 3600과 3 % 다름)
def test_center_model_calibrate_and_measure(center_settings, bias, focal):
    """봉 Ø10 + 기준 용기 하나로 중심 깊이와 윤곽 치우침을 구하고, 다른 지름·다른 깊이에서도 바르게 잰다.

    초점거리가 3 % 틀려도 깊이만 같은 비율로 바뀌고 지름은 맞아야 한다.
    """
    from dataclasses import replace
    from roottech.measure.silhouette import NOMINAL_FOCAL_PX, calibrate_center
    s0 = replace(center_settings, focal_px=focal)
    k = (focal or NOMINAL_FOCAL_PX) / 3600.0
    rod = (-110.0, 10.0)
    c = calibrate_center(_center_image(rod, (20.0, 75.0), bias=bias), s0, 75.0)
    assert c.center_z_mm == pytest.approx(404.0 * k, abs=1.0)
    assert c.edge_bias_px == pytest.approx(bias, abs=0.2)   # F 오차 일부를 흡수하는 맞춤 값
    s = replace(s0, **c.values())
    for d, x, zc in ((100.0, 30.0, 404.0), (40.0, 0.0, 404.0), (60.0, 10.0, 395.0)):
        r = measure(_center_image(rod, (x, d), zc=zc, bias=bias), s)
        assert r.ok, r.message
        assert r.max_od == pytest.approx(d, abs=0.1)
        assert r.depth_mm == pytest.approx(zc * k, abs=1.0)      # 측정마다 봉으로 깊이를 따라간다
    # 같은 보정값으로 깊이를 고정하면(fixed) 봉 없이도 같은 깊이의 용기는 맞게 잰다
    img = _center_image(rod, (20.0, 80.0), bias=bias)
    img[:, 150:450] = 220
    r = measure(img, replace(s, center_depth="fixed"))
    assert r.ok and r.max_od == pytest.approx(80.0, abs=0.1)


def test_center_model_rod_missing(center_settings):
    """봉으로 깊이를 구하는데 봉이 없으면 측정 실패 (rod)."""
    img = _center_image((-110.0, 10.0), (20.0, 75.0))
    img[:, 150:450] = 220
    r = measure(img, center_settings)
    assert not r.ok and r.error == "rod"


def _uneven_image(xl=1000.0, xr=1400.0, top=600, bottom=1800, sigma=8.0):
    """조명이 아래·오른쪽으로 갈수록 어둡고 윤곽이 흐린 영상 (2026-12-15 실물 흉내). 용기는 폭 xr−xl의 직사각형."""
    import cv2
    import numpy as np
    h, w = 2048, 2448
    ys, xs = np.mgrid[0:h, 0:w].astype(np.float32)
    bg = 225.0 - 100.0 * ys / h - 40.0 * np.clip((xs - 1500) / 600, 0, 1)
    cols = np.arange(w, dtype=np.float32)
    cover = np.clip(np.minimum(cols + 1, xr) - np.maximum(cols, xl), 0, 1)
    mask = np.zeros((h, w), np.float32)
    mask[top:bottom] = cover
    mask = cv2.GaussianBlur(mask, (0, 0), sigma)
    return np.clip(bg * (1 - mask) + 15.0 * mask, 0, 255).astype(np.uint8)


def test_local_edge_threshold_uneven_light():
    """조명이 고르지 않고 윤곽이 흐려도 윤곽마다 문턱값을 잡으면 지름이 높이마다 같다.

    영상 전체 문턱값 하나(edge_gap_px 0)로는 어두운 아래쪽이 굵게 나온다 (8.8장).
    """
    from dataclasses import replace
    s = MeasureSettings(mm_per_px=0.1, base_row_px=1800, container_cols_px=(700, 1800), ignore_bottom_mm=10.0)
    img = _uneven_image()
    r = measure(img, s)
    assert r.ok, r.message
    body = r.profile_d[(r.profile_h > 12) & (r.profile_h < r.height - 5)]
    assert body.max() - body.min() < 0.05
    assert r.guide_d == pytest.approx(40.0, abs=0.05)
    old = measure(img, replace(s, edge_gap_px=0))
    body_old = old.profile_d[(old.profile_h > 12) & (old.profile_h < old.height - 5)]
    assert body_old.max() - body_old.min() > 0.3


def _wall_image(rod, conts, f=3600.0, zw=517.0, width=2448, height=2048, top=500, bottom=1600):
    """용기 뒷면이 깊이 zw 면(조명)에 붙은 원근 실루엣 영상. rod = (X mm, 지름, 중심 깊이), conts = [(X mm, 지름)]."""
    import numpy as np
    u0 = width / 2
    img = np.full((height, width), 220.0, dtype=np.float32)
    cols = np.arange(width, dtype=np.float32)
    x, d, zc = rod
    spans = [(_cyl_edges(x, d / 2, f, zc + d / 2, u0), 0)]
    spans += [(_cyl_edges(x, d / 2, f, zw, u0), top) for x, d in conts]
    for (xl, xr), r0 in spans:
        cover = np.clip(np.minimum(cols + 1, xr) - np.maximum(cols, xl), 0, 1)
        img[r0:bottom] = np.minimum(img[r0:bottom], 220.0 - 200.0 * cover)
    return img.astype(np.uint8)


def test_wall_model_calibrate_one_container():
    """조명면에 붙인 기준 용기 하나로 면 거리를 구하면(초점거리는 공칭, 실제와 3.5 % 다름) 다른 지름도 맞는다.

    봉은 조명면에서 떨어져 있어 지름 계산에 쓰지 않는다 (2026-12-15 배치).
    """
    from dataclasses import replace
    from roottech.measure.silhouette import calibrate_wall
    rod = (-60.0, 10.0, 472.0)
    s0 = MeasureSettings(scale_model="wall", focal_px=0.0, pin_diameter_mm=10.0, pin_roi_px=(500, 950, 900, 1300),
                         container_cols_px=(1000, 2300), mm_per_px=0.14, base_row_px=1600, ignore_bottom_mm=15.0)
    c = calibrate_wall(_wall_image(rod, [(20.0, 56.0)]), s0, 56.0)
    s = replace(s0, **c.values())
    for d, x in ((30.0, 10.0), (75.0, 30.0), (100.0, 40.0)):
        r = measure(_wall_image(rod, [(x, d)]), s)
        assert r.ok, r.message
        # 초점거리 3.5 % 오차는 기준(56)에서 먼 지름에 남는다: Ø100 약 −0.2 mm (두 용기로 F를 맞추면 없어짐)
        assert r.max_od == pytest.approx(d, abs=0.25)
        assert r.height == pytest.approx(1100 * (517.0 - d / 2) / 3600.0, abs=0.6)   # 세로 배율도 공칭 F라 약간 다름


def _bottle_image(x, body_d, neck_d, height, neck_h, f=3600.0, zw=517.0, hc=70.0, width=2448, height_px=2048,
                  rod=(-60.0, 10.0, 487.0)):
    """조명(깊이 zw)에 붙인 병: 몸통 + 입구(같은 축). 광축은 수평, 카메라는 받침판 위 hc mm.

    가는 병일수록 축이 멀어져 바닥이 영상에서 위로 온다 (바닥 행 = 가운데 + f·hc / 축 깊이).
    윗면은 테두리의 앞쪽 끝(카메라보다 높을 때) 또는 뒤쪽 끝(낮을 때)이 가장 위로 보인다.
    """
    import numpy as np
    u0, v0 = width / 2, height_px / 2
    zc = zw - body_d / 2
    row = lambda z: v0 + f * (hc - z) / zc      # noqa: E731  높이 z(mm)의 영상 행
    rim = zc + (neck_d / 2 if height < hc else -neck_d / 2)
    top = v0 + f * (hc - height) / rim
    img = np.full((height_px, width), 220.0, dtype=np.float32)
    cols = np.arange(width, dtype=np.float32)

    def span(xl, xr, r0, r1):
        cover = np.clip(np.minimum(cols + 1, xr) - np.maximum(cols, xl), 0, 1)
        img[int(round(r0)):int(round(r1))] = np.minimum(img[int(round(r0)):int(round(r1))], 220.0 - 200.0 * cover)
    rx, rd, rz = rod
    span(*_cyl_edges(rx, rd / 2, f, rz + rd / 2, u0), 0, height_px)
    span(*_cyl_edges(x, body_d / 2, f, zc + body_d / 2, u0), row(height - neck_h), height_px)
    span(*_cyl_edges(x, neck_d / 2, f, zc + neck_d / 2, u0), top, row(height - neck_h))
    return img.astype(np.uint8)


@pytest.fixture
def bottle_settings():
    return MeasureSettings(scale_model="wall", focal_px=3600.0, wall_z_mm=517.0, pin_diameter_mm=10.0,
                           pin_roi_px=(500, 950, 900, 1300), container_cols_px=(1000, 2300),
                           mm_per_px=0.14, base_row_px=1520, ignore_bottom_mm=15.0, neck_band_mm=3.0)


def test_wall_neck_uses_body_depth(bottle_settings):
    """입구는 조명에 닿지 않는다: 몸통(가장 굵은 곳)으로 구한 축 깊이로 재야 입구 지름이 맞다."""
    r = measure(_bottle_image(20.0, 56.0, 18.0, 120.0, 15.0), bottle_settings)
    assert r.ok, r.message
    assert r.max_od == pytest.approx(56.0, abs=0.05)
    assert r.neck_d == pytest.approx(18.0, abs=0.1)        # 행마다 뒷면이 닿는다고 보면 약 18.7
    assert r.depth_mm == pytest.approx(517.0 - 28.0, abs=0.2)


def test_wall_base_row_follows_depth(bottle_settings):
    """카메라 높이를 알면 지름이 다른(깊이가 다른) 용기도 높이가 맞다. 높이를 아는 용기 하나로 카메라 높이를 구한다."""
    from dataclasses import replace
    from roottech.measure.silhouette import calibrate_height
    hc = calibrate_height(_bottle_image(20.0, 56.0, 18.0, 120.0, 15.0), bottle_settings, 120.0)
    assert hc == pytest.approx(70.0, abs=0.1)
    s = replace(bottle_settings, camera_height_mm=hc)
    for d, h in ((30.0, 80.0), (100.0, 150.0), (40.0, 73.5)):
        r = measure(_bottle_image(40.0, d, 14.0, h, 10.0), s)
        assert r.ok, r.message
        assert r.height == pytest.approx(h, abs=0.15)
        assert r.max_od == pytest.approx(d, abs=0.1)
    # 바닥 행을 고정하면 Ø100(가까움)과 Ø30(멂)의 높이가 수 mm 틀린다
    fixed = [measure(_bottle_image(40.0, d, 14.0, 100.0, 10.0), bottle_settings).height for d in (30.0, 100.0)]
    assert abs(fixed[0] - fixed[1]) > 3.0


def test_dust_above_container_ignored(bottle_settings):
    """조명 위 먼지 점(2×4 px)을 용기 윗면으로 잡지 않는다 (2026-12-15 실물)."""
    img = _bottle_image(20.0, 56.0, 18.0, 120.0, 15.0)
    img[317:321, 1500:1502] = 70
    r = measure(img, bottle_settings)
    assert r.ok, r.message
    assert r.top_row > 400


def _clear_image(xl=1000.0, xr=1400.0, top=600, bottom=1800, band=0, band_level=120.0, inner=None):
    """조명이 고르지 않은 배경에 투명 용기(inner=None: 배경의 55~85 %로 들쭉날쭉, 가운데 검은 라벨) 또는
    가장자리 안쪽에 회색 띠(band 화소, 반사 표면)가 있는 검은 용기. 윤곽은 살짝 흐림 (2026-12-17 실물 흉내)."""
    import cv2
    import numpy as np
    h, w = 2048, 2448
    ys, xs = np.mgrid[0:h, 0:w].astype(np.float32)
    bg = 225.0 - 60.0 * ys / h - 30.0 * np.clip((xs - 1500) / 600, 0, 1)
    rng = np.random.default_rng(1)
    if inner is None:
        tex = cv2.GaussianBlur(rng.uniform(0.45, 0.85, (h, w)).astype(np.float32), (0, 0), 6)
        tex = 0.55 + (tex - tex.min()) / (tex.max() - tex.min()) * 0.30
        fg = bg * tex
        fg[1300:1700, int(xl) + 80:int(xr) - 80] = 20.0              # 라벨 (가이드 높이에 걸침)
    else:
        fg = np.full((h, w), inner, np.float32)
        if band:
            fg[:, int(xl):int(xl) + band] = band_level
            fg[:, int(xr) - band:int(xr)] = band_level
    cols = np.arange(w, dtype=np.float32)
    cover = np.clip(np.minimum(cols + 1, xr) - np.maximum(cols, xl), 0, 1)
    mask = np.zeros((h, w), np.float32)
    mask[top:bottom] = cover
    sharp = bg * (1 - mask) + fg * mask
    return np.clip(cv2.GaussianBlur(sharp, (0, 0), 0.8), 0, 255).astype(np.uint8)      # 렌즈 흐림은 합친 뒤


@pytest.mark.parametrize("kind", ["clear", "reflect", "opaque"])
def test_outer_edge_mode(kind):
    """edge_mode "outer": 투명 용기와 반사 표면(가장자리 안쪽 회색 띠)도 바깥 계단으로 지름이 맞는다.

    "mid"(배경과 용기 밝기의 가운데)는 투명 용기에서 라벨·무늬로, 반사 표면에서 띠 안쪽으로 윤곽이 잡힌다 (8.9장).
    """
    from dataclasses import replace
    img = {"clear": lambda: _clear_image(),
           "reflect": lambda: _clear_image(band=25, inner=15.0),
           "opaque": lambda: _clear_image(inner=15.0)}[kind]()
    s = MeasureSettings(mm_per_px=0.1, base_row_px=1800, container_cols_px=(700, 1800), ignore_bottom_mm=10.0,
                        edge_mode="outer")
    r = measure(img, s)
    assert r.ok, r.message
    body = r.profile_d[(r.profile_h > 12) & (r.profile_h < r.height - 5)]
    assert body.min() == pytest.approx(40.0, abs=0.05) and body.max() == pytest.approx(40.0, abs=0.05)
    assert r.guide_d == pytest.approx(40.0, abs=0.05)
    assert r.height == pytest.approx(120.0, abs=0.2)
    old = measure(img, replace(s, edge_mode="mid"))
    if kind == "opaque":
        assert old.guide_d == pytest.approx(40.0, abs=0.05)             # 불투명은 두 방식이 같다
    else:
        assert not old.ok or abs(old.guide_d - 40.0) > 1.0              # mid는 틀린다


def _step_image(steps, x=20.0, tilt_deg=0.0, bias=0.0, f=3566.0, zw=520.0, hc=24.0, width=2448, height_px=2048):
    """아래로 tilt_deg 숙인 카메라가 본 계단 원통. steps = [(지름, 아래 높이, 위 높이)], 가장 굵은 단 뒷면이 조명에 닿음.
    bias: 윤곽이 바깥으로 치우친 양 (음수면 실루엣이 작게 보임)."""
    import cv2
    import numpy as np
    u0, v0, th = width / 2, height_px / 2, np.radians(tilt_deg)
    zc = zw - max(d for d, _, _ in steps) / 2
    rows = np.arange(height_px) + 0.5
    drop = np.tan(np.arctan((rows - v0) / f) + th)
    k = np.cos(th) + drop * np.sin(th)
    cols = np.arange(width, dtype=np.float64)
    img = np.full((height_px, width), 220.0)
    for d, z0, z1 in steps:
        rim = zc - d / 2 if z1 > hc else zc + d / 2          # 윗면 테두리에서 가장 위로 보이는 점
        m = (drop >= (hc - z1) / rim) & (drop <= (hc - z0) / zc)
        xl, xr = _cyl_edges(x, d / 2, 1.0, zc + d / 2, 0.0)
        a, b = u0 + f * xl / k[m] - bias, u0 + f * xr / k[m] + bias
        cover = np.clip(np.minimum(cols + 1, b[:, None]) - np.maximum(cols, a[:, None]), 0, 1)
        img[m] = np.minimum(img[m], 220.0 - 200.0 * cover)
    return cv2.GaussianBlur(img, (0, 0), 1.2).astype(np.uint8)      # 실물 윤곽의 계단은 2~3 px


GAUGE = [(38.0, 0.0, 4.0), (39.73, 4.0, 22.0), (30.01, 22.0, 33.10)]      # 2026-12-24 환봉과 같은 꼴 (아래 단 지름은 근삿값)


def _horizon(tilt_deg, f=3566.0):
    import math
    return 1024 - f * math.tan(math.radians(tilt_deg))


@pytest.fixture
def step_settings():
    return MeasureSettings(scale_model="wall", focal_px=3566.0, container_cols_px=(1040, 1940), mm_per_px=0.14,
                           base_row_px=1130, ignore_bottom_mm=3.0, edge_mode="outer")


@pytest.mark.parametrize("tilt,bias", [(0.0, 0.0), (1.1, -1.0)])
def test_step_gauge_calibration(step_settings, tilt, bias):
    """계단 시편 하나로 조명면 거리·윤곽 치우침·카메라 높이를 구하면 다른 용기의 지름과 높이가 맞는다."""
    from dataclasses import replace
    from roottech.measure.silhouette import calibrate_step
    s0 = replace(step_settings, horizon_row_px=_horizon(tilt))
    c = calibrate_step(_step_image(GAUGE, tilt_deg=tilt, bias=bias), s0, 30.01, 39.73, 33.10)
    assert c.wall_z_mm == pytest.approx(520.0, abs=0.7)
    assert c.edge_bias_px == pytest.approx(bias, abs=0.25)
    assert c.camera_height_mm == pytest.approx(24.0, abs=0.15)
    s = replace(s0, **c.values())
    for d, neck, h in ((30.0, 18.0, 64.0), (56.0, 18.0, 122.0), (86.0, 80.0, 97.0)):
        r = measure(_step_image([(d, 0.0, h - 12), (neck, h - 12, h)], x=40.0, tilt_deg=tilt, bias=bias), s)
        assert r.ok, r.message
        assert r.max_od == pytest.approx(d, abs=0.12)
        assert r.guide_d == pytest.approx(d, abs=0.12)
        assert r.neck_d == pytest.approx(neck, abs=0.15)
        assert r.height == pytest.approx(h, abs=0.25)


def test_tilt_ignored_gives_height_error(step_settings):
    """숙임 1.1°를 무시하면 시편과 크기가 다른 용기의 높이와 위쪽 지름이 틀린다 (보정값이 필요한 까닭)."""
    from dataclasses import replace
    from roottech.measure.silhouette import calibrate_step
    h_err, d_err = [], []
    for horizon in (-1.0, _horizon(1.1)):
        s0 = replace(step_settings, horizon_row_px=horizon)
        s = replace(s0, **calibrate_step(_step_image(GAUGE, tilt_deg=1.1), s0, 30.01, 39.73, 33.10).values())
        low = measure(_step_image([(86.0, 0.0, 48.0), (80.0, 48.0, 60.0)], x=40.0, tilt_deg=1.1), s)
        tall = measure(_step_image([(86.0, 0.0, 118.0), (80.0, 118.0, 130.0)], x=40.0, tilt_deg=1.1), s)
        h_err.append(abs(low.height - 60.0))
        d_err.append(abs(tall.neck_d - 80.0))
    assert h_err[0] > 0.5 and h_err[1] < 0.15
    assert d_err[0] > 0.25 and d_err[1] < 0.1


def test_step_gauge_wrong_size(step_settings):
    """시편이 아닌 것(단이 하나)이나 틀린 지름이면 보정하지 않고 알려 준다."""
    from roottech.measure.silhouette import calibrate_step
    with pytest.raises(ValueError):
        calibrate_step(_step_image([(39.73, 0.0, 33.1)]), step_settings, 30.01, 39.73, 33.10)
    with pytest.raises(ValueError):
        calibrate_step(_step_image(GAUGE), step_settings, 25.0, 39.73, 33.10)
