"""비전 측정 프로그램 실행.

    python -m roottech.ui                 # 1280×800 창 (개발)
    python -m roottech.ui --fullscreen    # 터치 모니터 전체화면
    python -m roottech.ui --config-dir /path/to/config
"""

from __future__ import annotations

import argparse
import logging
import logging.handlers
import sys
from pathlib import Path

from PySide6.QtGui import QFont
from PySide6.QtWidgets import QApplication

from roottech.config import AppConfig
from roottech.ui.context import AppContext
from roottech.ui.main_window import IdleFilter, MainWindow
from roottech.ui.style import BODY_FONT, FONT_FAMILY, STYLESHEET


def setup_logging(data_dir: Path) -> None:
    logs = data_dir / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    fh = logging.handlers.TimedRotatingFileHandler(logs / "roottech.log", when="midnight", backupCount=60,
                                                   encoding="utf-8")
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    fh.setFormatter(fmt)
    sh = logging.StreamHandler()
    sh.setFormatter(fmt)
    logging.basicConfig(level=logging.INFO, handlers=[fh, sh])


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m roottech.ui", description="화장품 용기 비전 측정")
    ap.add_argument("--fullscreen", action="store_true", help="전체화면 (터치 모니터)")
    ap.add_argument("--config-dir", help="설정 폴더 (기본: 레포의 config/)")
    args = ap.parse_args(argv)

    config = AppConfig(Path(args.config_dir) if args.config_dir else None)
    setup_logging(config.data_dir)
    logging.getLogger(__name__).info("시작: 카메라 %s, 조명 %s, PLC %s %s:%s", config["camera"]["kind"],
                                     config["light"]["kind"], config["plc"]["mode"], config["plc"]["host"],
                                     config["plc"]["port"])

    app = QApplication(sys.argv[:1])
    app.setApplicationName("RootTech 용기 측정")
    font = QFont(FONT_FAMILY)
    font.setPixelSize(BODY_FONT)
    app.setFont(font)
    app.setStyleSheet(STYLESHEET)

    ctx = AppContext(config)
    idle = IdleFilter(ctx)
    app.installEventFilter(idle)
    win = MainWindow(ctx)
    if args.fullscreen or config["ui"].get("fullscreen"):
        win.showFullScreen()
    else:
        win.setFixedSize(int(config["ui"]["width"]), int(config["ui"]["height"]))
        win.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
