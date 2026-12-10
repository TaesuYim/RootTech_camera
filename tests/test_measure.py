import pytest

from roottech.config import AppConfig
from roottech.devices.camera import SimCamera
from roottech.measure.silhouette import MeasureSettings, measure


@pytest.fixture(scope="module")
def settings():
    return MeasureSettings.from_config(AppConfig()["measure"])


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
