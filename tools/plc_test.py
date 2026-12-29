"""충진기 PLC 전송 시험: 값이 바뀌는 주소를 찾고, 용기 직경(D2050)에 값 하나를 보내 본다.

    .venv/bin/python tools/plc_test.py watch                 # 읽기만. 60초 동안 바뀌는 주소를 보여 준다
    .venv/bin/python tools/plc_test.py send --mm 57.0        # 계획만 보여 준다 (쓰지 않음)
    .venv/bin/python tools/plc_test.py send --mm 57.0 --go   # D2050에 쓰고 20초 동안 바뀌는 주소를 본다

- watch: 충진기 화면에서 칸 하나를 바꾸면 그 칸의 주소가 나온다.
- send: 쓰는 주소는 맵의 container_od(D2050) 하나뿐이다. 설정 plc.allow_write에 container_od가 있어야 쓴다.
  가이드 목표(D460)가 바뀌는지, 가이드(D120)가 움직이는지 본다.
- PLC 접속이 3개까지라 비전 프로그램과 이 도구만 켜 둔다.
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from roottech.config import AppConfig                          # noqa: E402
from roottech.devices.plc import PlcClient, PlcError           # noqa: E402
from roottech.plc_map import load_plc_map                      # noqa: E402

RANGES = ((0, 3200),)          # 값이 있는 D영역 (2026-12-28에 D0~D32759를 읽어 확인. 끝은 포함하지 않음)
BLOCK = 120
SEND_LIMIT_MM = (10.0, 100.0)  # 측정 대상 최대 외경 100 mm. 가이드 원점 폭은 103.5
NAMES = {                      # 충진기 화면과 맞춰 본 주소 (docs/충진기_업체_확인목록.md 6장)
    100: "충진 서보 현재위치", 110: "노즐 서보 현재위치", 120: "가이드 현재위치",
    204: "충진 서보 원시값", 214: "노즐 서보 원시값", 224: "가이드 서보 원시값",
    2000: "충진 하강위치", 2002: "충진 하강속도", 2004: "1차상승 위치", 2006: "1차상승 속도",
    2008: "2차상승 위치", 2010: "2차상승 속도", 2012: "3차상승 속도",
    2020: "노즐 대기위치", 2022: "노즐 대기 속도", 2024: "노즐 완료위치", 2026: "노즐 완료 속도",
    2028: "노즐 시작위치", 2030: "노즐 시작 속도", 2046: "벨트 속도(x100)",
    460: "가이드 목표 원시값", 2050: "용기 측정 사이즈", 2052: "용기 사이즈 수동 입력", 2060: "가이드 원점 폭", 2100: "업체 맵의 용기 외경", 2110: "업체 맵의 가이드 현재위치",
}


def snapshot(plc: PlcClient, ranges=RANGES) -> dict[int, int]:
    out: dict[int, int] = {}
    for lo, hi in ranges:
        for d in range(lo, hi, BLOCK):
            n = min(BLOCK, hi - d)
            out.update(zip(range(d, d + n), plc.read_d(d, n)))
    return out


def diff(a: dict[int, int], b: dict[int, int]) -> list[tuple[int, int, int]]:
    return [(d, a[d], b[d]) for d in sorted(a) if d in b and a[d] != b[d]]


def line(d: int, old: int, new: int) -> str:
    name = f"  {NAMES[d]}" if d in NAMES else ""
    return f"D{d}: {old} → {new}  (x10이면 {old / 10:.1f} → {new / 10:.1f}){name}"


def watch(plc: PlcClient, seconds: float, base: dict[int, int], ranges=RANGES, period_s: float = 0.3,
          out=print) -> dict[int, list[int]]:
    """seconds 동안 읽으면서 바뀐 주소를 찍는다. {D번호: [처음 값, 바뀐 값, …]}"""
    seen: dict[int, list[int]] = {}
    prev, end = base, time.monotonic() + seconds
    while time.monotonic() < end:
        now = snapshot(plc, ranges)
        for d, old, new in diff(prev, now):
            seen.setdefault(d, [old]).append(new)
            if len(seen[d]) <= 6:          # 서보 원시값처럼 계속 바뀌는 주소는 처음 몇 번만
                out(f"{time.strftime('%H:%M:%S')}  {line(d, old, new)}")
        prev = now
        time.sleep(period_s)
    return seen


def summary(seen: dict[int, list[int]], out=print) -> None:
    out(f"\n바뀐 주소 {len(seen)}개")
    for d, v in sorted(seen.items()):
        out(f"  {line(d, v[0], v[-1])}  [{len(v) - 1}번 바뀜]")


def send(plc: PlcClient, mm: float, seconds: float, go: bool, ranges=RANGES, out=print) -> dict[int, list[int]] | None:
    """용기 직경에 mm를 쓰고 바뀌는 주소를 본다. go가 False면 계획만 보여 주고 None."""
    lo, hi = SEND_LIMIT_MM
    if not lo <= mm <= hi:
        raise PlcError(f"보낼 값은 {lo:g}~{hi:g} mm여야 합니다")
    item = plc.map["container_od"]
    raw = plc.map.to_raw(item, mm)
    reason = plc.write_block_reason(item)
    base = snapshot(plc, ranges)
    out(f"보낼 값: {mm:.1f} mm → {item.addr}에 숫자 {raw} (지금 {base.get(item.d)})")
    same = [f"D{d}" for d, v in base.items() if v == raw and d != item.d]
    if same:
        out(f"주의: 이미 {raw}인 주소가 있어 구별이 어렵습니다 ({', '.join(same[:8])}). 다른 값을 쓰는 편이 낫습니다")
    if reason:
        raise PlcError(reason)
    if not go:
        out("계획만 보였습니다. 쓰지 않았습니다. 실제로 보내려면 --go를 붙이세요")
        return None
    plc.write(item.key, mm)
    out(f"{time.strftime('%H:%M:%S')}  썼고 다시 읽어 확인했습니다. {seconds:g}초 동안 봅니다")
    seen = watch(plc, seconds, base, ranges, out=out)
    summary(seen, out)
    tgt = plc.map["guide_target"]
    words = [seen.get(tgt.d + i, [base.get(tgt.d + i, 0)])[-1] for i in range(tgt.nregs)]
    t = plc.map.decode(tgt, words)
    ok = abs(t - mm) < 0.05
    out(f"가이드 목표({tgt.addr}) {t:.1f} mm: " + ("보낸 값이 적용됨" if ok else "보낸 값과 다름. 충진기가 자동선택인지 확인하세요"))
    return seen


def main() -> int:
    ap = argparse.ArgumentParser(description="충진기 PLC 전송 시험")
    sub = ap.add_subparsers(dest="cmd", required=True)
    w = sub.add_parser("watch", help="읽기만: 바뀌는 주소 보기")
    w.add_argument("--seconds", type=float, default=60)
    s = sub.add_parser("send", help="용기 직경(D2050)에 값 하나 보내기")
    s.add_argument("--mm", type=float, required=True)
    s.add_argument("--seconds", type=float, default=20)
    s.add_argument("--go", action="store_true", help="실제로 쓴다 (없으면 계획만)")
    a = ap.parse_args()

    cfg = AppConfig()
    c = cfg["plc"]
    plc = PlcClient(load_plc_map(cfg.resolve_path(c["map"])), str(c["host"]), int(c["port"]), mode=str(c["mode"]),
                    timeout_s=float(c.get("timeout_s", 1.0)), allow_write=c.get("allow_write") or ())
    try:
        if not plc.connect():
            raise PlcError(f"PLC({c['host']}:{c['port']})에 연결하지 못했습니다")
        if a.cmd == "watch":
            base = snapshot(plc)
            print(f"{len(base)}개 주소를 {a.seconds:g}초 동안 봅니다 (읽기만). 지금 충진기 화면에서 값을 바꾸세요", flush=True)
            summary(watch(plc, a.seconds, base, out=lambda t: print(t, flush=True)))
        else:
            send(plc, a.mm, a.seconds, a.go, out=lambda t: print(t, flush=True))
    except PlcError as e:
        print(f"중단: {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\n멈췄습니다")
    finally:
        plc.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
