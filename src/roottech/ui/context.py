"""화면들이 함께 쓰는 상태: 설정, 저장소, 작업 스레드, 관리자 잠금, 장치 상태."""

from __future__ import annotations

import logging

from PySide6.QtCore import QObject, QTimer, Signal

from roottech.config import AppConfig
from roottech.measure.silhouette import MeasureSettings
from roottech.storage import AdminAuth, CalibrationStore, HistoryStore, ListStore, ProductStore
from roottech.ui.workers import DeviceWorker, DevState, PlcWorker, start_in_thread

log = logging.getLogger(__name__)


class AppContext(QObject):
    lock_changed = Signal(bool)          # True = 관리자 잠금 풀림
    product_changed = Signal()
    device_changed = Signal()            # 장치 상태가 바뀜
    plc_values = Signal(dict)
    notice = Signal(str)

    def __init__(self, config: AppConfig, start_workers: bool = True):
        super().__init__()
        self.config = config
        data = config.data_dir
        self.products = ProductStore(data)
        self.history = HistoryStore(data, int(config["measure"].get("image_keep", 200)))
        self.calib = CalibrationStore(data)
        self.formulations = ListStore(data / "formulations.yaml")
        self.admin = AdminAuth(data)
        self.unlocked = False
        self.lock_timer = QTimer(self, singleShot=True)
        self.lock_timer.timeout.connect(self.lock)

        self.states: dict[str, DevState] = {
            "camera": DevState("bad", "확인 중", "카메라 확인 중"),
            "light": DevState("bad", "확인 중", "조명 확인 중"),
            "plc": DevState("bad", "확인 중", "PLC 확인 중"),
        }
        self.plc_vals: dict = {}

        self.dev = DeviceWorker(dict(config["camera"]), dict(config["light"]), self.measure_settings())
        self.plc = PlcWorker(dict(config["plc"]), config.resolve_path(config["plc"]["map"]))
        self.dev.camera_state.connect(lambda s: self._set_state("camera", s))
        self.dev.light_state.connect(lambda s: self._set_state("light", s))
        self.dev.notice.connect(self.notice)
        self.plc.state.connect(lambda s: self._set_state("plc", s))
        self.plc.values.connect(self._on_plc_values)
        self.threads = []
        if start_workers:
            self.threads = [start_in_thread(self.dev, "device"), start_in_thread(self.plc, "plc")]

    # ---- 설정
    def measure_settings(self) -> MeasureSettings:
        return MeasureSettings.from_config(self.config["measure"], self.calib.values)

    def apply_config(self) -> None:
        """설정 화면에서 저장한 뒤 부른다. 작업 스레드에 새 설정을 넘긴다."""
        self.config.reload()
        self.history.image_keep = int(self.config["measure"].get("image_keep", 200))
        self.dev.req_reconfigure.emit(dict(self.config["camera"]), dict(self.config["light"]), self.measure_settings())
        self.plc.map_path = self.config.resolve_path(self.config["plc"]["map"])
        self.plc.req_reconfigure.emit(dict(self.config["plc"]))

    def light_level(self) -> int:
        p = self.products.current
        lvl = p.light_level if p and p.light_level is not None else int(self.config["light"]["level"])
        return min(int(lvl), int(self.config["light"]["level_limit"]))

    def exposure_us(self) -> int:
        p = self.products.current
        return int(p.exposure_us if p and p.exposure_us else self.config["camera"]["exposure_us"])

    # ---- 상태
    def _set_state(self, key: str, s: DevState):
        self.states[key] = s
        self.device_changed.emit()

    def _on_plc_values(self, vals: dict):
        self.plc_vals = vals
        self.plc_values.emit(vals)

    # ---- 관리자 잠금
    def unlock(self) -> None:
        self.unlocked = True
        self.lock_timer.start(int(self.config["ui"].get("lock_timeout_s", 300)) * 1000)
        self.lock_changed.emit(True)

    def lock(self) -> None:
        if self.unlocked:
            self.unlocked = False
            self.lock_timer.stop()
            self.lock_changed.emit(False)

    def touch(self) -> None:
        """조작이 있을 때마다 잠금 시간을 다시 센다."""
        if self.unlocked:
            self.lock_timer.start()

    def shutdown(self) -> None:
        """작업 스레드에서 장치를 닫게 하고(최대 3초 기다림) 스레드를 끝낸다. 두 번 불러도 된다."""
        if getattr(self, "_shut", False):
            return
        self._shut = True
        self.lock_timer.stop()
        workers = (self.dev, self.plc)
        if not self.threads:
            for w in workers:
                w.shutdown()
            return
        for w in workers:
            w.req_shutdown.emit()
        for w in workers:
            w.stopped.wait(3)
        for th in self.threads:
            th.quit()
            th.wait(3000)
