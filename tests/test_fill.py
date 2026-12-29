"""충진 속도 3단계 임시 계산 (measure/fill.py)."""

import numpy as np
import pytest

from roottech.config import AppConfig, read_yaml
from roottech.devices.camera import SimCamera
from roottech.measure.fill import FillSettings, plan_fill
from roottech.measure.silhouette import MeasureResult, MeasureSettings, measure


def result(height, diam_of_h, top_cut=False):
    h = np.arange(10.5, height, 1.0)
    return MeasureResult(ok=True, height=None if top_cut else height, profile_h=h, profile_d=diam_of_h(h))


def test_cylinder_keeps_base_speeds():
    plan, why = plan_fill(result(100.0, lambda h: np.full_like(h, 50.0)), FillSettings())
    assert why == "" and plan.speeds == (20.0, 10.0, 5.0)
    assert plan.bands[0] == (0.0, 60.0) and plan.bands[2] == (85.0, 100.0)
    assert plan.band_d == [pytest.approx(50.0)] * 3
    assert plan.text() == "20.0 · 10.0 · 5.0" and plan.text("/") == "20.0/10.0/5.0"


def test_narrow_neck_slows_last_stage():
    # 0~85 mm 지름 50, 그 위 지름 20: 3차 구간 단면적이 (20/50)² = 0.16배
    plan, _ = plan_fill(result(100.0, lambda h: np.where(h < 85, 50.0, 20.0)), FillSettings())
    assert plan.speeds == (20.0, 10.0, 1.0)     # 5.0 × 0.16 = 0.8 → 최소 1.0


def test_clamped_to_max():
    # 위가 넓은 용기: 2차 구간 10.0 × (80/50)² = 25.6 → 최대 20.0
    plan, _ = plan_fill(result(100.0, lambda h: np.where(h < 60, 50.0, 80.0)), FillSettings())
    assert plan.speeds == (20.0, 20.0, 12.8)


def test_no_height_no_plan():
    plan, why = plan_fill(result(100.0, lambda h: np.full_like(h, 50.0), top_cut=True), FillSettings())
    assert plan is None and "화면 밖" in why
    plan, why = plan_fill(MeasureResult(ok=False), FillSettings())
    assert plan is None


def test_settings_from_config():
    base = read_yaml(AppConfig().base_path)["fill"]
    s = FillSettings.from_config(base)
    assert s.stage_split_pct == (60.0, 85.0) and s.base_speed == (20.0, 10.0, 5.0)
    assert FillSettings.from_config(None) == FillSettings()
    with pytest.raises(ValueError):
        FillSettings.from_config({"stage_split_pct": [85, 60]})
    with pytest.raises(ValueError):
        FillSettings.from_config({"base_speed": [20, 10]})
    with pytest.raises(ValueError):
        FillSettings.from_config({"speed_min": 30, "speed_max": 20})


def test_sim_bottle():
    """모의 카메라 토너병(몸통 52.3, 어깨부터 좁아짐, 입구 18.2): 위 구간일수록 느리다."""
    cfg = dict(read_yaml(AppConfig().base_path)["measure"])
    cam = SimCamera()
    cam.open()
    cam.select(0)
    res = measure(cam.grab(), MeasureSettings.from_config(cfg))
    plan, _ = plan_fill(res, FillSettings())
    s1, s2, s3 = plan.speeds
    assert s1 == 20.0 and s2 < 10.0 and 1.0 <= s3 < 5.0
