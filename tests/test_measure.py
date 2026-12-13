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
