"""PLC 시뮬레이터 실행.

    python -m roottech.plc_sim                         # 창 모드, 0.0.0.0:5020
    python -m roottech.plc_sim --headless              # 창 없이 (Ctrl+C로 종료)
    python -m roottech.plc_sim --port 502              # 다른 PC(윈도우)에서 실제 PLC처럼 띄울 때
    python -m roottech.plc_sim --map config/plc_map.yaml --initial config/plc_sim_initial.yaml
"""

from __future__ import annotations

import argparse
import logging
import signal
import sys
import time

from roottech.config import REPO_ROOT
from roottech.plc_map import load_plc_map
from roottech.plc_sim.server import PlcSimulator, load_initial


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m roottech.plc_sim", description="충진기 PLC(LS XGB) Modbus TCP 시뮬레이터")
    ap.add_argument("--host", default="0.0.0.0", help="받을 주소 (기본 0.0.0.0: 모든 네트워크)")
    ap.add_argument("--port", type=int, default=5020, help="포트 (기본 5020. 리눅스에서 502는 관리자 권한 필요)")
    ap.add_argument("--map", default=str(REPO_ROOT / "config" / "plc_map.yaml"), help="주소 맵 파일")
    ap.add_argument("--initial", default=str(REPO_ROOT / "config" / "plc_sim_initial.yaml"), help="시작값 파일")
    ap.add_argument("--headless", action="store_true", help="창 없이 실행")
    ap.add_argument("--no-strict", action="store_true", help="맵에 없는 주소도 읽고 쓰게 함")
    ap.add_argument("--guide-speed", type=float, default=20.0, help="가이드 이동 속도 mm/s (기본 20)")
    args = ap.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    plc_map = load_plc_map(args.map)
    sim = PlcSimulator(plc_map, load_initial(args.initial), host=args.host, port=args.port,
                       strict=not args.no_strict, guide_speed_mm_s=args.guide_speed)
    try:
        sim.start()
    except OSError as e:
        print(f"포트 {args.port}를 열 수 없습니다: {e}", file=sys.stderr)
        return 1

    if args.headless:
        print(f"PLC 시뮬레이터 실행 중 {args.host}:{sim.port} (Ctrl+C로 종료)")
        stop = []
        signal.signal(signal.SIGINT, lambda *_: stop.append(1))
        signal.signal(signal.SIGTERM, lambda *_: stop.append(1))
        while not stop:
            time.sleep(0.2)
        sim.stop()
        return 0

    from PySide6.QtWidgets import QApplication

    from roottech.plc_sim.window import SimWindow

    app = QApplication(sys.argv[:1])
    win = SimWindow(sim)
    win.show()
    rc = app.exec()
    sim.stop()
    return rc


if __name__ == "__main__":
    sys.exit(main())
