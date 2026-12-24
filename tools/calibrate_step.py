"""계단 시편(환봉) 하나로 기준점을 다시 잡는다 (docs/보정_지그_설계.md 8.10장).

시편을 받침판에 세우고 가장 굵은 단의 뒷면을 조명에 붙인 뒤 실행한다. 비전 프로그램은 끄고 돌린다.
(카메라를 함께 쓸 수 없다. 조명은 찍는 동안만 켜고 다시 끈다.)

    .venv/bin/python tools/calibrate_step.py --top 30.01 --wide 39.73 --height 33.10          # 계산만
    .venv/bin/python tools/calibrate_step.py --top 30.01 --wide 39.73 --height 33.10 --save   # 저장
    .venv/bin/python tools/calibrate_step.py ... --images a.png b.png                         # 저장된 영상으로

구하는 값: 조명면 거리, 윤곽 치우침, 받침판 위 카메라 높이. 기준 봉이 보이면 위치·크기도 다시 등록한다.
받침판(블록)을 바꾸면 카메라 높이가 달라지므로 다시 실행한다. 높이가 크게 바뀌면 먼저 app.local.yaml의
measure.base_row_px(받침판 윗면이 보이는 행)와 pin_roi_px를 고친다.
--save는 이전 calibration.yaml을 같은 폴더에 .bak_<일시>로 남기고 저장한다.
"""
from __future__ import annotations

import argparse
import shutil
import sys
import time
from dataclasses import replace
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from roottech.config import AppConfig                                                    # noqa: E402
from roottech.measure.silhouette import MeasureSettings, calibrate_step, check_pin, measure   # noqa: E402
from roottech.storage import CalibrationStore                                            # noqa: E402


def capture(cfg: AppConfig, n: int) -> list[np.ndarray]:
    from roottech.devices.camera import create_camera
    from roottech.devices.light import create_light
    cam, light = create_camera(cfg["camera"], cfg["measure"]), create_light(cfg["light"])
    light.open(int(cfg["light"]["level"]), True)
    try:
        cam.open()
        cam.set_exposure(float(cfg["camera"]["exposure_us"]))
        cam.set_gain(float(cfg["camera"].get("gain_db", 0)))
        time.sleep(1.0)
        return [cam.grab(fresh=True) for _ in range(n)]
    finally:
        cam.close()
        light.off()
        light.close()


def main() -> int:
    p = argparse.ArgumentParser(description="계단 시편으로 기준점(조명면 거리·치우침·카메라 높이) 보정")
    p.add_argument("--top", type=float, required=True, help="위 단 지름 mm")
    p.add_argument("--wide", type=float, required=True, help="가장 넓은 단 지름 mm")
    p.add_argument("--height", type=float, required=True, help="전체 높이 mm")
    p.add_argument("--horizon", type=float, help="지평선 행 (카메라 숙임). 안 쓰면 저장된 값")
    p.add_argument("--frames", type=int, default=10, help="찍을 장수")
    p.add_argument("--images", nargs="+", help="찍지 않고 이 영상들로 계산")
    p.add_argument("--save", action="store_true", help="calibration.yaml에 저장")
    a = p.parse_args()

    cfg = AppConfig()
    store = CalibrationStore(cfg.data_dir)
    s = MeasureSettings.from_config(cfg["measure"], store.values)
    if a.horizon is not None:
        s = replace(s, horizon_row_px=a.horizon)
    if a.images:
        frames = [cv2.imread(f, cv2.IMREAD_GRAYSCALE) for f in a.images]
        if any(f is None for f in frames):
            p.error("읽지 못한 영상이 있습니다")
    else:
        frames = capture(cfg, a.frames)

    try:
        cals = [calibrate_step(f, s, a.top, a.wide, a.height) for f in frames]
    except ValueError as e:
        print(f"보정 실패: {e}", file=sys.stderr)
        return 1
    vals = cals[0].values()
    print(f"영상 {len(frames)}장 (지평선 행 {s.horizon_row_px:g}, 초점거리 {cals[0].focal_px:g} px)")
    for key, name in (("wall_z_mm", "조명면 거리 mm"), ("edge_bias_px", "윤곽 치우침 px"),
                      ("camera_height_mm", "받침판 위 카메라 높이 mm")):
        x = np.array([getattr(c, key) for c in cals])
        vals[key] = round(float(x.mean()), 3)
        print(f"  {name}: {x.mean():.3f} (장마다 ±{x.std():.3f})  이전 {store.values.get(key)}")
    new = replace(s, **vals)

    pins = [check_pin(f, new) for f in frames]
    if all(c.center_px is not None for c in pins):
        vals["pin_ref_center_px"] = round(float(np.mean([c.center_px for c in pins])), 2)
        vals["pin_ref_width_px"] = round(float(np.mean([c.width_px for c in pins])), 3)
        print(f"  기준 봉: 중심 {vals['pin_ref_center_px']} px, 폭 {vals['pin_ref_width_px']} px")
    else:
        print("  기준 봉이 보이지 않아 봉 등록값은 그대로 둡니다")

    rs = [measure(f, new) for f in frames]
    if all(r.ok for r in rs):
        for name, ref, get in (("위 단 지름", a.top, lambda r: r.neck_d), ("넓은 단 지름", a.wide, lambda r: r.max_od),
                               ("전체 높이", a.height, lambda r: r.height)):
            x = np.array([get(r) for r in rs])
            print(f"  다시 측정 {name}: {x.mean():.3f} mm (실측 {ref:g}, {x.mean() - ref:+.3f}, 범위 {np.ptp(x):.3f})")
    if not a.save:
        print("저장하지 않았습니다 (--save로 저장)")
        return 0
    if store.path.exists():
        bak = store.path.with_name(store.path.name + f".bak_{datetime.now():%Y%m%d_%H%M%S}")
        shutil.copy2(store.path, bak)
        print(f"이전 보정: {bak}")
    store.set("계단 시편 보정", vals, note=f"환봉 Ø{a.top:g}/Ø{a.wide:g}, 높이 {a.height:g} mm, {len(frames)}장 평균")
    print(f"저장: {store.path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
