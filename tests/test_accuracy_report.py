"""성능 시험 비교 도구 (tools/accuracy_report.py)."""
import importlib.util
import json
import sys
from datetime import datetime, timedelta

import pytest

from roottech.config import REPO_ROOT
from roottech.storage import HistoryRow, HistoryStore

spec = importlib.util.spec_from_file_location("accuracy_report", REPO_ROOT / "tools" / "accuracy_report.py")
ar = importlib.util.module_from_spec(spec)
sys.modules["accuracy_report"] = ar      # dataclass가 모듈을 찾는다
spec.loader.exec_module(ar)

T0 = datetime(2026, 12, 17, 14, 0, 0)


def write_refs(path, rows):
    head = "품목번호,용기명,형상,재질·색,가이드지름_1,가이드지름_2,가이드지름_3,직각지름_1,최대외경_1,전체높이_1,비고\n"
    path.write_text(head + "".join(r + "\n" for r in rows), encoding="utf-8-sig")


def add_meas(store, i, no, center, guide_d, max_od=None, height=None, name="시험"):
    rid = f"r{no}_{i:02d}"
    store.add(HistoryRow(id=rid, time=T0 + timedelta(seconds=10 * i + 1000 * no), product_no=no, product_name=name,
                         guide_h=30.0, guide_d=guide_d, max_od=max_od, height=height, neck_d=None, pin="",
                         pin_dev=None, image=f"{rid}.png"))
    rows = list(range(1290, 1311))
    ov = {"rows": rows, "left": [center - 100.0] * len(rows), "right": [center + 100.0] * len(rows),
          "guide_row": 1300.0}
    (store.img_dir / f"{rid}.json").write_text(json.dumps(ov), encoding="utf-8")


@pytest.fixture
def env(tmp_path):
    cfg_dir = tmp_path / "config"
    cfg_dir.mkdir()
    data = tmp_path / "data"
    (cfg_dir / "app.yaml").write_text(
        f"data_dir: {data}\ncamera: {{exposure_us: 180}}\nlight: {{level: 150}}\n"
        "measure: {guide_height_mm: 30.0}\n", encoding="utf-8")
    store = HistoryStore(data)
    return cfg_dir, store, tmp_path


def test_read_refs_averages_and_skips_blank(tmp_path):
    p = tmp_path / "v.csv"
    write_refs(p, ["91,병,병형,유리,40.60,40.62,,40.70,41.00,73.5,", ",,,,,,,,,,", "92,단지,,,,,,,,,"])
    refs = ar.read_refs(p)
    assert [r.no for r in refs] == [91, 92]
    assert refs[0].ref("가이드지름") == pytest.approx(40.61)
    assert refs[0].ref("직각지름") == pytest.approx(40.70)
    assert refs[1].ref("가이드지름") is None


def test_placements_split_on_center_shift():
    ms = [ar.Meas(row=None, center_px=c) for c in (1443.0, 1443.1, 1442.9, 1450.0, 1450.2, 1443.5)]
    ar.assign_placements(ms, gap_px=1.0)
    assert [m.placement for m in ms] == [1, 1, 1, 2, 2, 3]


def test_item_stats_repeat_and_placement():
    class R:
        def __init__(self, v):
            self.guide_d = v

    ms = []
    for p, vals in ((1, (40.60, 40.62, 40.64)), (2, (40.70, 40.70, 40.70))):
        for v in vals:
            m = ar.Meas(row=R(v))
            m.placement = p
            ms.append(m)
    st = ar.item_stats(ms, "guide_d", ref=40.60)
    assert st.n == 6 and st.n_place == 2
    assert st.mean == pytest.approx(40.66)
    assert st.err == pytest.approx(0.06)
    assert st.max_abs == pytest.approx(0.10)
    assert st.repeat_sd == pytest.approx((2 * 0.02 ** 2 / 4) ** 0.5)   # 배치 1 σ 0.02, 배치 2 σ 0
    assert st.place_range == pytest.approx(0.08)


def test_main_writes_report(env):
    cfg_dir, store, tmp = env
    for i, (c, d) in enumerate([(1443.0, 40.64), (1443.0, 40.66), (1450.0, 40.70)]):
        add_meas(store, i, 91, c, d, max_od=40.9, height=73.0)
    for i in range(3):
        add_meas(store, i, 92, 1400.0, 87.0)              # 실측 86.4 → +0.6 초과
    add_meas(store, 0, 99, 1400.0, 10.0)                   # 버니어 기록에 없는 품목은 안 씀
    refs = tmp / "버니어.csv"
    write_refs(refs, ["91,병 40.6,병형,젖빛 유리,40.60,40.60,40.60,40.70,41.00,73.5,",
                      "92,단지,원통,흰 플라스틱,86.40,,,,,,라벨 위"])
    out = tmp / "out"
    assert ar.main([str(refs), "--since", "2026-12-17", "--out", str(out), "--config-dir", str(cfg_dir)]) == 0
    md = next(out.glob("결과_*.md")).read_text(encoding="utf-8")
    assert "| 91 | 병 40.6 | 40.60 | 40.67 | +0.07 | 0.10 | 0.01 | 0.05 (2) | +0.10 | 목표 달성 |" in md
    assert "| 92 | 단지 | 86.40 | 87.00 | +0.60 | 0.60 |" in md and "초과" in md
    assert "| 가이드 높이 지름 | 2 |" in md
    assert "전체 높이 (참고)" in md
    rec = next(out.glob("측정기록_*.csv")).read_text(encoding="utf-8-sig")
    assert rec.count("\n") == 1 + 6                         # 머리 + 91 3건 + 92 3건
    assert "r99" not in rec


def test_exclude_drops_measurement(env):
    cfg_dir, store, tmp = env
    for i, d in enumerate([40.62, 41.50, 40.64]):          # 가운데는 잘못 놓고 잰 것
        add_meas(store, i, 91, 1443.0, d)
    refs = tmp / "버니어.csv"
    write_refs(refs, ["91,병,,,40.60,,,,,,"])
    out = tmp / "out"
    assert ar.main([str(refs), "--since", "2026-12-17", "--out", str(out), "--config-dir", str(cfg_dir),
                    "--exclude", "r91_01"]) == 0
    md = next(out.glob("결과_*.md")).read_text(encoding="utf-8")
    assert "| 91 | 병 | 40.60 | 40.63 | +0.03 | 0.04 |" in md
    assert "뺀 측정: r91_01" in md


def test_order_mode_pairs_by_time(env):
    cfg_dir, store, tmp = env
    for i, d in enumerate([29.80, 40.65, 86.70]):            # 품목 없이 잰 3건 (시각 순서 = 버니어 줄 순서)
        add_meas(store, i, 0, 1443.0, d)
    store.add(HistoryRow(id="old", time=T0 - timedelta(days=1), product_no=None, product_name="", guide_h=30.0,
                         guide_d=55.9, max_od=None, height=None, neck_d=None, pin="", pin_dev=None))
    refs = tmp / "버니어.csv"
    write_refs(refs, ["1,바이알,,,29.90,,,,,,", "2,병,,,40.60,,,,,,", "3,단지,,,86.40,,,,,,"])
    out = tmp / "out"
    args = [str(refs), "--since", "2026-12-17", "--out", str(out), "--config-dir", str(cfg_dir), "--order"]
    assert ar.main(args) == 0
    md = next(out.glob("결과_*.md")).read_text(encoding="utf-8")
    assert "| 1 | 바이알 | 29.90 | 29.80 | -0.10 | 0.10 | - | 0.00 (1) | - | 목표 달성 |" in md
    assert "| 3 | 단지 | 86.40 | 86.70 | +0.30 |" in md
    write_refs(refs, ["1,바이알,,,29.90,,,,,,", "2,병,,,40.60,,,,,,"])    # 개수가 다르면 멈춘다
    assert ar.main(args) == 2


def test_export_image(env):
    import cv2
    import numpy as np

    cfg_dir, store, tmp = env
    add_meas(store, 0, 91, 1443.0, 40.65, max_od=40.9)
    img = np.full((1600, 2448), 200, np.uint8)
    img[1000:1517, 1343:1543] = 30
    cv2.imwrite(str(store.img_dir / "r91_00.png"), img)
    ov = json.loads((store.img_dir / "r91_00.json").read_text(encoding="utf-8"))
    ov.update(top_row=1000.0, base_row=1517)
    (store.img_dir / "r91_00.json").write_text(json.dumps(ov), encoding="utf-8")
    m = ar.load_meas(store, 91, T0 - timedelta(hours=1), None)[0]
    ref = ar.RefRow(no=91, name="병", readings={"가이드지름": [40.60]})
    dest = tmp / "img" / "91.jpg"
    assert ar.export_image(store, m, ref, dest)
    out = cv2.imread(str(dest))
    assert out.shape[1] == 900 and out.shape[0] > 100


def test_calibration_specimens_marked(env):
    cfg_dir, store, tmp = env
    add_meas(store, 0, 1, 1443.0, 29.97)
    add_meas(store, 0, 2, 1443.0, 40.80)
    refs = tmp / "버니어.csv"
    refs.write_text("품목번호,용기명,구분,가이드지름_1\n1,바이알,보정,29.97\n2,병,검증,40.60\n", encoding="utf-8-sig")
    out = tmp / "out"
    assert ar.main([str(refs), "--since", "2026-12-17", "--out", str(out), "--config-dir", str(cfg_dir)]) == 0
    md = next(out.glob("결과_*.md")).read_text(encoding="utf-8")
    assert "| 1 | 바이알 (보정) | 29.97 | 29.97 | +0.00 |" in md
    assert "| 가이드 높이 지름 (보정 시편 포함) | 2 |" in md
    assert "| 가이드 높이 지름 (보정 시편 뺌) | 1 | 0.20 |" in md


def test_ids_column_pairs_explicitly(env):
    cfg_dir, store, tmp = env
    for i, d in enumerate([29.80, 55.00, 40.65]):
        add_meas(store, i, 0, 1443.0, d)
    refs = tmp / "버니어.csv"
    refs.write_text("품목번호,용기명,가이드지름_1,측정id\n1,바이알,29.90,r0_00\n2,병,40.60,r0_02\n", encoding="utf-8-sig")
    out = tmp / "out"
    assert ar.main([str(refs), "--since", "2026-12-17", "--out", str(out), "--config-dir", str(cfg_dir)]) == 0
    md = next(out.glob("결과_*.md")).read_text(encoding="utf-8")
    assert "| 1 | 바이알 | 29.90 | 29.80 |" in md and "| 2 | 병 | 40.60 | 40.65 |" in md
