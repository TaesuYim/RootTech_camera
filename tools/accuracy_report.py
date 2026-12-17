"""성능 시험: 버니어 실측값과 비전 프로그램 측정값을 비교한다 (docs/성능시험_계획.md).

    .venv/bin/python tools/accuracy_report.py docs/성능시험/버니어_실측.csv --since 2026-12-17
    .venv/bin/python tools/accuracy_report.py docs/성능시험/버니어_실측.csv --since "2026-12-17 18:30" --order

버니어 기록 CSV의 품목번호로 측정 이력(~/roottech_data/history)을 찾아 용기마다
정확도(평균 오차, 개별 최대 오차), 반복성(같은 배치 안 표준편차), 재배치 편차(배치 평균의 범위)를 구한다.
배치는 측정 영상의 용기 중심(가이드 높이 행)이 --gap-px 넘게 옮겨 가면 새 배치로 본다.
--order: 품목을 고르지 않고 잰 경우. 그 시각 이후 측정을 시각 순서대로 버니어 CSV의 줄에 하나씩 짝짓는다.

결과 표는 화면에 보이고, 버니어 CSV가 있는 폴더(--out)에 결과 표(.md), 측정 기록(.csv),
측정 영상(윤곽·가이드 높이를 그린 작은 JPG, 영상_<일시>/)으로 쓴다.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import re
import statistics
import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from roottech.config import AppConfig, read_yaml
from roottech.storage import HistoryRow, HistoryStore

# 버니어 CSV 열 이름 → 이력 값, 표 제목, 판정 기준 종류 (지름: --target/--allow, 높이: --height-target)
ITEMS = [
    ("가이드지름", "guide_d", "가이드 높이 지름", "d"),
    ("최대외경", "max_od", "최대 외경", "d"),
    ("전체높이", "height", "전체 높이", "h"),
]
SIDE = "직각지름"          # 가이드 높이에서 90° 돌려 잰 지름 (진원도 확인, 오차 계산에는 안 씀)
COL_RE = re.compile(r"^(가이드지름|최대외경|전체높이|직각지름)_(\d+)$")


@dataclass
class RefRow:
    no: int
    name: str
    shape: str = ""
    group: str = ""          # 구분 열: "보정"이면 보정에 쓴 시편 (표에 표시, 요약은 따로)
    material: str = ""
    note: str = ""
    readings: dict[str, list[float]] = field(default_factory=dict)   # 열 이름 → 버니어 값들
    ids: list[str] = field(default_factory=list)   # 측정id 열: 짝지을 측정 id (빈칸이면 품목번호·순서로 찾음)

    def ref(self, col: str) -> float | None:
        v = self.readings.get(col) or []
        return statistics.fmean(v) if v else None


@dataclass
class Meas:
    row: HistoryRow
    center_px: float | None = None
    recomputed: bool = False
    placement: int = 0


@dataclass
class ItemStats:
    n: int
    ref: float
    mean: float
    err: float               # 평균 − 실측
    max_abs: float           # 개별 측정 |측정 − 실측|의 최대
    repeat_sd: float | None  # 같은 배치 안 표준편차 (합동)
    n_place: int
    place_range: float       # 배치 평균의 최대 − 최소


# ---------------------------------------------------------------- 읽기
def parse_float(s: str | None) -> float | None:
    s = (s or "").strip().replace(",", ".")
    if not s:
        return None
    return float(s)


def read_refs(path: Path) -> list[RefRow]:
    out = []
    with open(path, encoding="utf-8-sig", newline="") as f:
        for d in csv.DictReader(f):
            no = (d.get("품목번호") or "").strip()
            if not no:
                continue
            r = RefRow(no=int(no), name=(d.get("용기명") or "").strip(), shape=(d.get("형상") or "").strip(),
                       material=(d.get("재질·색") or "").strip(), note=(d.get("비고") or "").strip(),
                       group=(d.get("구분") or "").strip(), ids=(d.get("측정id") or "").split())
            for k, v in d.items():
                m = COL_RE.match((k or "").strip())
                if not m:
                    continue
                x = parse_float(v)
                if x is not None:
                    r.readings.setdefault(m.group(1), []).append(x)
            out.append(r)
    return out


def guide_center_px(ov: dict, half: int = 5) -> float | None:
    """측정 영상 overlay에서 가이드 높이 행 근처(±half 행) 윤곽 가운데의 중앙값."""
    rows, left, right, gr = ov.get("rows"), ov.get("left"), ov.get("right"), ov.get("guide_row")
    if not rows or not left or not right or gr is None:
        return None
    mids = [(l + r) / 2 for y, l, r in zip(rows, left, right) if abs(y - gr) <= half]
    return statistics.median(mids) if mids else None


def load_meas(store: HistoryStore, no: int, since: datetime, until: datetime | None,
              exclude: frozenset[str] = frozenset()) -> list[Meas]:
    rows = [r for r in store.query(since=since, product_no=no)
            if r.guide_d is not None and (until is None or r.time <= until) and r.id not in exclude]
    rows.sort(key=lambda r: r.time)
    out = []
    for r in rows:
        c = None
        j = store.img_dir / f"{r.id}.json"
        if j.exists():
            c = guide_center_px(json.loads(j.read_text(encoding="utf-8")))
        out.append(Meas(r, c))
    return out


def load_by_ids(store: HistoryStore, ids: list[str]) -> list[Meas]:
    """버니어 CSV의 측정id 열로 짝짓는다. 없는 id는 오류."""
    rows = {r.id: r for r in store.query()}
    out = []
    for i in ids:
        if i not in rows:
            raise SystemExit(f"측정 기록에 없는 id: {i}")
        r = rows[i]
        j = store.img_dir / f"{r.id}.json"
        out.append(Meas(r, guide_center_px(json.loads(j.read_text(encoding="utf-8"))) if j.exists() else None))
    return out


def recompute(store: HistoryStore, cfg: AppConfig, m: Meas) -> bool:
    """저장된 영상을 지금 설정·보정값으로 다시 측정해 m.row의 값을 바꾼다."""
    import cv2
    from dataclasses import replace
    from roottech.measure.silhouette import MeasureSettings, measure

    png = store.img_dir / f"{m.row.id}.png"
    if not png.exists():
        return False
    cal = (read_yaml(cfg.data_dir / "calibration.yaml") or {}).get("values") or {}
    res = measure(cv2.imread(str(png), cv2.IMREAD_GRAYSCALE), MeasureSettings.from_config(cfg["measure"], cal))
    if not res.ok:
        return False
    m.row = replace(m.row, guide_d=res.guide_d, max_od=res.max_od, height=res.height, neck_d=res.neck_d)
    m.recomputed = True
    return True


def load_in_order(store: HistoryStore, n: int, since: datetime, until: datetime | None,
                  exclude: frozenset[str] = frozenset()) -> list[Meas] | None:
    """--order: 품목과 상관없이 시각 순서의 측정 n개. 개수가 다르면 목록을 보이고 None."""
    rows = [r for r in store.query(since=since)
            if r.guide_d is not None and (until is None or r.time <= until) and r.id not in exclude]
    rows.sort(key=lambda r: r.time)
    if len(rows) != n:
        print(f"측정 {len(rows)}건, 버니어 {n}줄로 개수가 다릅니다. 시각(--since/--until)이나 --exclude로 맞추세요:",
              file=sys.stderr)
        for r in rows:
            print(f"  {r.id}  {r.time:%H:%M:%S}  가이드 {r.guide_d:.2f}", file=sys.stderr)
        return None
    out = []
    for r in rows:
        j = store.img_dir / f"{r.id}.json"
        out.append(Meas(r, guide_center_px(json.loads(j.read_text(encoding="utf-8"))) if j.exists() else None))
    return out


def export_image(store: HistoryStore, m: Meas, ref: RefRow, dest: Path, width: int = 900) -> bool:
    """측정 영상에 윤곽과 가이드 높이를 그려 용기 둘레만 잘라 JPG로 쓴다 (보고서 그림용)."""
    import cv2
    import numpy as np

    png, js = store.img_dir / f"{m.row.id}.png", store.img_dir / f"{m.row.id}.json"
    if not png.exists() or not js.exists():
        return False
    img = cv2.imread(str(png), cv2.IMREAD_GRAYSCALE)
    ov = json.loads(js.read_text(encoding="utf-8"))
    rows, left, right = ov.get("rows") or [], ov.get("left") or [], ov.get("right") or []
    if img is None or not rows:
        return False
    h, w = img.shape
    x0 = max(0, int(min(left)) - 150)
    x1 = min(w, int(max(right)) + 150)
    y0 = max(0, int(ov.get("top_row") or min(rows)) - 120)
    y1 = min(h, int(ov.get("base_row") or max(rows)) + 60)
    vis = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
    for xs in (left, right):
        pts = np.array([[x, y] for x, y in zip(xs, rows)], np.float32).round().astype(np.int32)
        cv2.polylines(vis, [pts], False, (0, 200, 0), 3)
    gr = ov.get("guide_row")
    if gr is not None:
        i = min(range(len(rows)), key=lambda k: abs(rows[k] - gr))
        cv2.line(vis, (int(left[i]) - 60, int(gr)), (int(right[i]) + 60, int(gr)), (0, 0, 255), 3)
    crop = vis[y0:y1, x0:x1]
    scale = width / crop.shape[1]
    crop = cv2.resize(crop, (width, int(crop.shape[0] * scale)), interpolation=cv2.INTER_AREA)
    ref_d = ref.ref("가이드지름")
    lines = [f"No.{ref.no}  {m.row.time:%Y-%m-%d %H:%M}",
             f"D@30mm {m.row.guide_d:.2f} mm" + (f"  (vernier {ref_d:.2f}, err {m.row.guide_d - ref_d:+.2f})" if ref_d else "")]
    if m.row.max_od is not None:
        lines.append(f"max OD {m.row.max_od:.2f} mm")
    for k, t in enumerate(lines):
        y = 28 + 30 * k
        cv2.putText(crop, t, (10, y), cv2.FONT_HERSHEY_SIMPLEX, 0.75, (255, 255, 255), 4, cv2.LINE_AA)
        cv2.putText(crop, t, (10, y), cv2.FONT_HERSHEY_SIMPLEX, 0.75, (0, 0, 160), 2, cv2.LINE_AA)
    dest.parent.mkdir(parents=True, exist_ok=True)
    return bool(cv2.imwrite(str(dest), crop, [cv2.IMWRITE_JPEG_QUALITY, 88]))


def assign_placements(ms: list[Meas], gap_px: float) -> None:
    """용기 중심이 지금 배치의 평균에서 gap_px 넘게 옮겨 가면 새 배치. 영상이 없으면 앞 배치를 이어 간다."""
    place, centers = 0, []
    for m in ms:
        if m.center_px is not None and centers and abs(m.center_px - statistics.fmean(centers)) > gap_px:
            place, centers = place + 1, []
        if m.center_px is not None:
            centers.append(m.center_px)
        m.placement = place + 1


# ---------------------------------------------------------------- 계산
def item_stats(ms: list[Meas], attr: str, ref: float) -> ItemStats | None:
    vals = [(m.placement, getattr(m.row, attr)) for m in ms if getattr(m.row, attr) is not None]
    if not vals:
        return None
    xs = [v for _, v in vals]
    groups: dict[int, list[float]] = {}
    for p, v in vals:
        groups.setdefault(p, []).append(v)
    dof = sum(len(g) - 1 for g in groups.values())
    ss = sum((len(g) - 1) * statistics.variance(g) for g in groups.values() if len(g) > 1)
    means = [statistics.fmean(g) for g in groups.values()]
    mean = statistics.fmean(xs)
    return ItemStats(
        n=len(xs), ref=ref, mean=mean, err=mean - ref, max_abs=max(abs(x - ref) for x in xs),
        repeat_sd=math.sqrt(ss / dof) if dof > 0 else None,
        n_place=len(groups), place_range=max(means) - min(means),
    )


def verdict(max_abs: float, target: float, allow: float) -> str:
    if max_abs <= target:
        return "목표 달성"
    return "허용" if max_abs <= allow else "초과"


# ---------------------------------------------------------------- 출력
def f2(v: float | None, sign: bool = False) -> str:
    if v is None:
        return "-"
    return f"{v:+.2f}" if sign else f"{v:.2f}"


def conditions(cfg: AppConfig, since: datetime, until: datetime | None, ms_all: list[Meas]) -> list[str]:
    cal = read_yaml(cfg.data_dir / "calibration.yaml") or {}
    v = cal.get("values") or {}
    log = cal.get("log") or []
    last = log[-1] if log else {}
    times = [m.row.time for m in ms_all]
    period = (f"{min(times):%Y-%m-%d %H:%M} ~ {max(times):%H:%M}" if times
              else f"{since:%Y-%m-%d %H:%M} ~ {until:%Y-%m-%d %H:%M}" if until else f"{since:%Y-%m-%d %H:%M} ~")
    m = cfg["measure"]
    return [
        f"- 측정 시각: {period}",
        f"- 보정: `{v.get('scale_model', '?')}` 모델, 초점거리 {v.get('focal_px', '?')} px, "
        f"조명면 거리 {v.get('wall_z_mm', '?')} mm, 윤곽 치우침 {v.get('edge_bias_px', 0)} px, 카메라 높이 {v.get('camera_height_mm', '?')} mm "
        f"(마지막 보정 {last.get('time', '?')} {last.get('kind', '')})",
        f"- 촬영: 노출 {cfg['camera'].get('exposure_us', '?')} µs, 조명 밝기 {cfg['light'].get('level', '?')}, "
        f"가이드 높이 {m.get('guide_height_mm', '?')} mm, 기준 봉 확인 {m.get('pin_check', 'off')}",
    ]


def label_of(r: RefRow) -> str:
    return f"{r.name} (보정)" if r.group == "보정" else r.name


def summary_row(label: str, sts: list[ItemStats], target: float, allow: float) -> str:
    sds = [s.repeat_sd for s in sts if s.repeat_sd is not None]
    return (f"| {label} | {len(sts)} | {statistics.fmean(abs(s.err) for s in sts):.2f} | "
            f"{math.sqrt(statistics.fmean(s.err ** 2 for s in sts)):.2f} | {max(s.max_abs for s in sts):.2f} | "
            f"{f2(max(sds) if sds else None)} | {max(s.place_range for s in sts):.2f} | "
            f"{sum(s.max_abs <= target for s in sts)}/{len(sts)} (±{target:g}) | "
            f"{sum(s.max_abs <= allow for s in sts)}/{len(sts)} (±{allow:g}) |")


def build_report(refs: list[RefRow], meas: dict[int, list[Meas]], cfg: AppConfig, since: datetime,
                 until: datetime | None, limits: dict[str, tuple[float, float]]) -> tuple[str, list[dict]]:
    """limits: 판정 기준 종류("d" 지름, "h" 높이) → (목표, 허용) mm."""
    lines = ["# 측정 정확도 시험 결과", "", f"작성: {datetime.now():%Y-%m-%d %H:%M} (`tools/accuracy_report.py`)", "",
             "## 시험 조건", ""]
    lines += conditions(cfg, since, until, [m for ms in meas.values() for m in ms])
    lines += ["", "## 용기", "", "| 품목 | 용기 | 형상 | 재질·색 | 측정 수 | 배치 수 | 비고 |", "|---|---|---|---|---|---|---|"]
    for r in refs:
        ms = meas.get(r.no, [])
        n_place = len({m.placement for m in ms})
        lines.append(f"| {r.no} | {label_of(r)} | {r.shape} | {r.material} | {len(ms)} | {n_place} | {r.note} |")

    summary: dict[str, list[ItemStats]] = {}
    for col, attr, label, kind in ITEMS:
        target, allow = limits[kind]
        is_guide = col == "가이드지름"
        rows_md = []
        for r in refs:
            ref = r.ref(col)
            if ref is None:
                continue
            st = item_stats(meas.get(r.no, []), attr, ref)
            if st is None:
                rows_md.append(f"| {r.no} | {label_of(r)} | {ref:.2f} | - | - | - | - | - |{' - |' if is_guide else ''} 측정 없음 |")
                continue
            summary.setdefault(col, []).append((r, st))
            extra = ""
            if is_guide:
                side = r.ref(SIDE)
                extra = f" {f2(side - ref, True) if side is not None else '-'} |"
            rows_md.append(
                f"| {r.no} | {label_of(r)} | {st.ref:.2f} | {st.mean:.2f} | {st.err:+.2f} | {st.max_abs:.2f} | "
                f"{f2(st.repeat_sd)} | {st.place_range:.2f} ({st.n_place}) |{extra} {verdict(st.max_abs, target, allow)} |")
        if not rows_md:
            continue
        head = "| 품목 | 용기 | 버니어 | 측정 평균 | 오차 | 최대 \\|오차\\| | 반복 σ | 재배치 범위 (배치 수) |"
        sep = "|---|---|---|---|---|---|---|---|"
        if is_guide:
            head += " 진원도 (직각 − 버니어) |"
            sep += "---|"
        head += " 판정 |"
        sep += "---|"
        note = " (참고)" if kind == "h" else ""
        lines += ["", f"## {label}{note}", "", head, sep] + rows_md

    lines += ["", "## 요약", "", "| 항목 | 용기 수 | 평균 \\|오차\\| | RMS 오차 | 최대 \\|오차\\| | 반복 σ 최대 | 재배치 범위 최대 "
              "| 목표 안 | 허용 안 |", "|---|---|---|---|---|---|---|---|---|"]
    for col, attr, label, kind in ITEMS:
        pairs = summary.get(col)
        if not pairs:
            continue
        target, allow = limits[kind]
        groups = [("", [st for _, st in pairs])]
        if any(r.group == "보정" for r, _ in pairs):
            groups = [(" (보정 시편 포함)", [st for _, st in pairs]),
                      (" (보정 시편 뺌)", [st for r, st in pairs if r.group != "보정"])]
        for suffix, sts in groups:
            if sts:
                lines.append(summary_row(label + suffix, sts, target, allow))
    (dt, da), (ht, ha) = limits["d"], limits["h"]
    lines.append("")
    if any(r.group == "보정" for r in refs):
        lines += ["- (보정): 이 시편들의 버니어 값으로 보정값(조명면 거리·윤곽 치우침)을 구했다. 오차가 작게 나오는 것이 당연하므로 검증 결과와 따로 본다"]
    lines += [f"- 단위 mm. 오차 = 프로그램 측정 평균 − 버니어 평균. 판정은 개별 측정의 최대 |오차|로 한다 "
              f"(지름 목표 ±{dt:g}·허용 ±{da:g}, 높이 목표 ±{ht:g}·허용 ±{ha:g})",
              "- 반복 σ: 용기를 그대로 두고 연속 측정한 값의 표준편차 (배치마다 구해 합침). "
              "재배치 범위: 용기를 떼었다 다시 붙인 배치마다 평균을 구한 값의 최대 − 최소",
              "- 진원도: 가이드 높이에서 90° 돌려 잰 버니어 값 − 카메라 방향 버니어 값 (용기가 타원인지 확인)"]

    records = []
    for r in refs:
        for m in meas.get(r.no, []):
            d = {"품목번호": r.no, "용기명": r.name, "id": m.row.id, "일시": f"{m.row.time:%Y-%m-%d %H:%M:%S}",
                 "배치": m.placement, "중심(px)": f2(m.center_px)}
            for col, attr, _, _ in ITEMS:
                v, ref = getattr(m.row, attr), r.ref(col)
                d[col] = f2(v)
                d[f"{col}오차"] = f2(v - ref, True) if v is not None and ref is not None else ""
            d["다시 계산"] = "예" if m.recomputed else ""
            d["이미지"] = m.row.image
            records.append(d)
    return "\n".join(lines) + "\n", records


def parse_time(s: str) -> datetime:
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            pass
    raise argparse.ArgumentTypeError(f"시각 형식: 2026-12-17 또는 '2026-12-17 14:00' ({s})")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="버니어 실측과 비전 측정 비교 (성능 시험)")
    ap.add_argument("refs", type=Path, help="버니어 실측 CSV (docs/성능시험/버니어_실측.csv)")
    ap.add_argument("--since", type=parse_time, default=None, help="이 시각 이후 측정만 (기본: 오늘 0시)")
    ap.add_argument("--until", type=parse_time, default=None, help="이 시각까지 측정만")
    ap.add_argument("--gap-px", type=float, default=1.0, help="용기 중심이 이만큼 옮겨 가면 새 배치 (px, 기본 1.0 ≈ 0.14 mm)")
    ap.add_argument("--target", type=float, default=0.3, help="목표 오차 (mm, 기본 0.3)")
    ap.add_argument("--allow", type=float, default=0.5, help="허용 오차 (mm, 기본 0.5)")
    ap.add_argument("--height-target", type=float, default=0.5, help="높이 목표·허용 오차 (mm, 기본 0.5)")
    ap.add_argument("--exclude", nargs="+", default=[], metavar="ID",
                    help="빼고 계산할 측정 id (측정기록 CSV의 id 열. 잘못 놓고 잰 것 등)")
    ap.add_argument("--order", action="store_true",
                    help="품목번호 대신 측정 시각 순서로 버니어 줄과 짝짓는다 (품목을 고르지 않고 잰 경우)")
    ap.add_argument("--recompute", action="store_true",
                    help="이력의 값 대신 저장된 영상을 지금 보정값으로 다시 측정한 값을 쓴다")
    ap.add_argument("--no-images", action="store_true", help="측정 영상 JPG를 쓰지 않는다")
    ap.add_argument("--out", type=Path, default=None, help="결과 폴더 (기본: 버니어 CSV가 있는 폴더)")
    ap.add_argument("--config-dir", type=Path, default=None, help="설정 폴더 (기본: 레포 config/)")
    a = ap.parse_args(argv)

    since = a.since or datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    cfg = AppConfig(a.config_dir)
    store = HistoryStore(cfg.data_dir)
    refs = read_refs(a.refs)
    if not refs:
        print(f"{a.refs}: 품목번호가 적힌 줄이 없습니다", file=sys.stderr)
        return 1
    meas = {}
    if all(r.ids for r in refs):
        for r in refs:
            meas[r.no] = load_by_ids(store, r.ids)
            assign_placements(meas[r.no], a.gap_px)
    elif a.order:
        ordered = load_in_order(store, len(refs), since, a.until, frozenset(a.exclude))
        if ordered is None:
            return 2
        for r, m in zip(refs, ordered):
            m.placement = 1
            meas[r.no] = [m]
    else:
        for r in refs:
            ms = load_meas(store, r.no, since, a.until, frozenset(a.exclude))
            assign_placements(ms, a.gap_px)
            meas[r.no] = ms
            if not ms:
                print(f"경고: 품목 {r.no} {r.name}의 측정 기록이 {since:%Y-%m-%d %H:%M} 이후에 없습니다", file=sys.stderr)

    if a.recompute:
        for ms in meas.values():
            for m in ms:
                if not recompute(store, cfg, m):
                    print(f"경고: {m.row.id} 영상을 다시 측정하지 못해 이력 값을 씁니다", file=sys.stderr)
    limits = {"d": (a.target, a.allow), "h": (a.height_target, a.height_target)}
    md, records = build_report(refs, meas, cfg, since, a.until, limits)
    if a.recompute:
        md = md.replace("## 시험 조건\n\n", "## 시험 조건\n\n- **측정값: 저장된 측정 영상을 아래 보정값으로 다시 계산한 값** "
                        "(측정 당시 프로그램은 이전 보정값으로 계산했다. 영상과 윤곽 검출은 같다)\n", 1)
    if a.exclude:
        md += f"- 뺀 측정: {', '.join(a.exclude)}\n"
    print(md)
    out = a.out or a.refs.parent
    out.mkdir(parents=True, exist_ok=True)
    stamp = f"{datetime.now():%Y%m%d_%H%M}"
    (out / f"결과_{stamp}.md").write_text(md, encoding="utf-8")
    if records:
        with open(out / f"측정기록_{stamp}.csv", "w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(records[0]))
            w.writeheader()
            w.writerows(records)
    if not a.no_images:
        n_img = sum(export_image(store, m, r, out / f"영상_{stamp}" / f"{r.no}_{m.row.id}.jpg")
                    for r in refs for m in meas.get(r.no, []))
        print(f"영상 {n_img}장: {out}/영상_{stamp}/", file=sys.stderr)
    print(f"저장: {out}/결과_{stamp}.md, 측정기록_{stamp}.csv", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
