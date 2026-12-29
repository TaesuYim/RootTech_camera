"""장치 작업 스레드. UI 스레드를 막지 않도록 카메라·조명·측정과 PLC를 각각 별도 QThread에서 돌린다.

UI → 작업 스레드: 시그널(요청)로 부른다 (Qt가 대기열로 넘겨 작업 스레드에서 실행).
작업 스레드 → UI: 결과 시그널.
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass

import cv2
import numpy as np
from PySide6.QtCore import QObject, QThread, QTimer, Signal, Slot

from roottech.devices.camera import CameraError, create_camera
from roottech.devices.light import LightError, create_light
from roottech.devices.plc import PlcClient, PlcError, PlcNotConnected, PlcWriteRefused
from roottech.measure.silhouette import ERRORS, MeasureResult, MeasureSettings, measure, sharpness
from roottech.plc_map import load_plc_map

log = logging.getLogger(__name__)


@dataclass
class DevState:
    state: str          # "ok" | "bad" | "warn" | "sim" | "off"(조명 꺼짐, 오류 아님)
    text: str           # 상태 바에 쓰는 짧은 말
    detail: str = ""    # 눌렀을 때 보여 주는 이유
    on: bool | None = None   # 조명만: 마지막으로 보낸 켜기(True)·끄기(False). 모르면 None


# ====================================================================== 카메라·조명·측정
class DeviceWorker(QObject):
    frame = Signal(object, float)            # 미리보기 영상(np.uint8, 축소), 선명도(-1이면 계산 안 함)
    camera_state = Signal(object)            # DevState
    light_state = Signal(object)
    measured = Signal(object, object)        # MeasureResult, 원본 영상(np.ndarray 또는 None)
    notice = Signal(str)                     # 상태 문장에 보낼 알림

    # UI에서 부르는 요청
    req_measure = Signal(int, int)           # 밝기, 노출(us)
    req_light = Signal(str, object)          # "on"(값: 밝기, None이면 그대로) | "off" | "level" | "save", 값
    req_reconfigure = Signal(object, object, object)   # camera cfg, light cfg, measure settings
    req_live = Signal(bool, bool)            # 미리보기 켜기, 선명도 계산
    req_shutdown = Signal()

    PREVIEW_SIZE = (430, 584)                # 폭, 높이 (운전 화면 영상 칸, 1024×768 기준)

    def __init__(self, cam_cfg: dict, light_cfg: dict, settings: MeasureSettings):
        super().__init__()
        self.cam_cfg, self.light_cfg, self.settings = cam_cfg, light_cfg, settings
        self.camera = None
        self.light = None
        self.light_want_on = False               # 프로그램을 켜면 조명은 꺼진 채로 시작한다 (2026-12-14 사용자)
        self.live = True
        self.want_sharp = False
        self.last_full: np.ndarray | None = None
        self.full_size: tuple[int, int] | None = None   # 원본 영상 (폭, 높이). 미리보기 상자 그리기용
        self._busy = False
        self.req_measure.connect(self.do_measure)
        self.req_light.connect(self.do_light)
        self.req_reconfigure.connect(self.reconfigure)
        self.req_live.connect(self.set_live)
        self.req_shutdown.connect(self.shutdown)
        self.stopped = threading.Event()

    @Slot()
    def start(self):
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        fps = max(1, int(self.cam_cfg.get("preview_fps", 4)))
        self.timer.start(int(1000 / fps))
        self.retry = QTimer(self, interval=3000)
        self.retry.timeout.connect(self._retry)
        self.retry.start()
        self._open_camera()
        self._open_light()

    @Slot()
    def shutdown(self):
        for t in ("timer", "retry"):
            if hasattr(self, t):
                getattr(self, t).stop()
        if self.camera:
            self.camera.close()
        if self.light:
            self.light.close()   # 조명 상태는 바꾸지 않고 포트만 닫는다
        self.stopped.set()

    # ---- 장치 열기
    def _open_camera(self):
        try:
            if self.camera is None:
                self.camera = create_camera(self.cam_cfg, {
                    "mm_per_px": self.settings.mm_per_px, "base_row_px": self.settings.base_row_px,
                    "pin_diameter_mm": self.settings.pin_diameter_mm})
            self.camera.open()
            self.camera.set_exposure(float(self.cam_cfg.get("exposure_us", 10000)))
            self.camera.set_gain(float(self.cam_cfg.get("gain_db", 0)))
            kind = self.cam_cfg.get("kind", "sim")
            self.camera_state.emit(DevState("sim" if kind == "sim" else "ok", "모의" if kind == "sim" else "정상",
                                            "모의 카메라 (가짜 용기 영상)" if kind == "sim" else "카메라 연결됨"))
        except (CameraError, ValueError) as e:
            self.camera_state.emit(DevState("bad", "끊김", str(e)))

    def _open_light(self):
        """열 때 켜기·끄기도 보낸다: 처음에는 끄고, 다시 연결할 때는 마지막으로 고른 상태로."""
        try:
            if self.light is None:
                self.light = create_light(self.light_cfg)
            self.light.open(int(self.light_cfg.get("level", 150)), turn_on=self.light_want_on)
            self._emit_light()
        except (LightError, ValueError) as e:
            self.light_state.emit(DevState("bad", "오류", str(e)))

    def _emit_light(self):
        on = self.light.is_on
        word = "켜짐" if on else "꺼짐"
        detail = f"조명 {word}. 밝기 {self.light.level}, 컨트롤러 버전 {self.light.version}"
        if not on:
            detail += "\n운전 화면 [조명 켜기]로 켭니다. 측정할 때는 찍는 동안만 켜졌다가 다시 꺼집니다"
        if self.light_cfg.get("kind", "mock") == "mock":
            self.light_state.emit(DevState("sim", f"모의 {word}", "모의 조명 (가짜 컨트롤러). " + detail, on=on))
        else:
            self.light_state.emit(DevState("ok" if on else "off", word, detail, on=on))

    def _retry(self):
        if self.camera is None or not self.camera.connected:
            self._open_camera()
        if self.light is None or not self.light.connected:
            self._open_light()

    # ---- 미리보기
    @Slot(bool, bool)
    def set_live(self, on: bool, sharp: bool):
        self.live, self.want_sharp = on, sharp

    def _tick(self):
        if not self.live or self._busy or self.camera is None or not self.camera.connected:
            return
        try:
            img = self.camera.grab()
        except CameraError as e:
            self.camera.close()
            self.camera_state.emit(DevState("bad", "끊김", str(e)))
            return
        self.last_full = img
        self.full_size = (img.shape[1], img.shape[0])
        sh = sharpness(img) if self.want_sharp else -1.0
        self.frame.emit(self._preview(img), sh)

    def _preview(self, img: np.ndarray) -> np.ndarray:
        w, h = self.PREVIEW_SIZE
        scale = min(w / img.shape[1], h / img.shape[0])
        return cv2.resize(img, (max(1, int(img.shape[1] * scale)), max(1, int(img.shape[0] * scale))),
                          interpolation=cv2.INTER_AREA)

    # ---- 측정
    @Slot(int, int)
    def do_measure(self, level: int, exposure_us: int):
        self._busy = True
        try:
            self._measure(level, exposure_us)
        finally:
            self._busy = False

    def _measure(self, level: int, exposure_us: int):
        if self.camera is None or not self.camera.connected:
            self._open_camera()
            if self.camera is None or not self.camera.connected:
                self.measured.emit(MeasureResult(False, "camera", ERRORS["camera"]), None)
                return
        # 조명: 끊겼으면 다시 열고, 밝기가 설정과 다르면(앞면 다이얼) 다시 보낸다
        try:
            if self.light is None or not self.light.connected:
                self._open_light()
                if self.light is None or not self.light.connected:
                    raise LightError("조명 연결 안 됨")
            changed = self.light.ensure_level(level)
            was_on = self.light.is_on
            if not was_on:
                self.light.on()                 # 꺼져 있었으면 찍는 동안만 켜고 찍은 뒤 다시 끈다 (2026-12-14 사용자)
            if changed:
                self.notice.emit(f"조명 밝기가 설정과 달라 {level}(으)로 다시 보냈습니다")
                self.light_state.emit(DevState("warn", "밝기 다름",
                                               f"측정 전에 밝기가 설정과 달라 {level}(으)로 다시 보냈습니다 (앞면 다이얼 확인)",
                                               on=True))
            elif not was_on:
                self._emit_light()
            if changed or not was_on:
                time.sleep(float(self.light_cfg.get("settle_s", 0.1)))
        except LightError as e:
            self.light_state.emit(DevState("bad", "오류", str(e)))
            self.measured.emit(MeasureResult(False, "light", ERRORS["light"]), None)
            return
        try:
            self.camera.set_exposure(float(exposure_us))
            img = self.camera.grab(fresh=True)      # 버퍼에 쌓인 옛 프레임(용기 놓기 전, 옛 노출)을 쓰지 않게
        except CameraError as e:
            self.camera.close()
            self.camera_state.emit(DevState("bad", "끊김", str(e)))
            self.measured.emit(MeasureResult(False, "camera", ERRORS["camera"]), None)
            return
        finally:
            if not was_on:
                self._light_back_off()
        self.last_full = img
        try:
            res = measure(img, self.settings)
        except Exception as e:  # 알고리즘 예외가 앱을 멈추지 않게
            log.exception("측정 중 예외")
            res = MeasureResult(False, "broken_contour", f"측정 중 오류: {e}")
        self.measured.emit(res, img)

    def _light_back_off(self):
        """측정하느라 켠 조명을 찍은 뒤 다시 끈다. [조명 켜기]로 켜 둔 조명은 끄지 않는다."""
        try:
            self.light.off()
            self._emit_light()
        except LightError as e:
            self.light_state.emit(DevState("bad", "오류", str(e)))

    # ---- 조명 명령 (운전 화면 [조명 켜기·끄기], 설정 화면)
    @Slot(str, object)
    def do_light(self, cmd: str, value):
        try:
            if cmd in ("on", "off"):
                self.light_want_on = cmd == "on"    # 열면서 이 상태를 보낸다
            if self.light is None or not self.light.connected:
                self._open_light()
            if self.light is None or not self.light.connected:
                raise LightError("조명이 연결되어 있지 않습니다")
            if cmd == "on":
                if value is not None and int(value) != self.light.level:
                    self.light.set_level(int(value))
                self.light.on()
            elif cmd == "off":
                self.light.off()
            elif cmd == "level":
                self.light.set_level(int(value))
            elif cmd == "save":
                self.light.save_eeprom()
            self._emit_light()
            self.notice.emit({"on": "조명을 켰습니다", "off": "조명을 껐습니다", "level": f"밝기 {value}",
                              "save": "현재 밝기를 컨트롤러에 저장했습니다"}[cmd])
        except LightError as e:
            self.light_state.emit(DevState("bad", "오류", str(e)))
            self.notice.emit(f"조명 오류: {e}")

    @Slot(object, object, object)
    def reconfigure(self, cam_cfg, light_cfg, settings):
        cam_changed = any(cam_cfg.get(k) != self.cam_cfg.get(k) for k in ("kind", "serial", "rotate"))
        light_changed = any(light_cfg.get(k) != self.light_cfg.get(k) for k in ("kind", "port", "channel", "level_limit"))
        self.cam_cfg, self.light_cfg, self.settings = cam_cfg, light_cfg, settings
        if cam_changed and self.camera:
            self.camera.close()
            self.camera = None
            self._open_camera()
        elif self.camera and self.camera.connected:
            try:
                self.camera.set_exposure(float(cam_cfg.get("exposure_us", 10000)))
                self.camera.set_gain(float(cam_cfg.get("gain_db", 0)))
            except CameraError as e:
                self.notice.emit(str(e))
        if light_changed and self.light:
            self.light.close()
            self.light = None
            self._open_light()


# ====================================================================== PLC
class PlcWorker(QObject):
    state = Signal(object)                    # DevState
    values = Signal(dict)                     # key → 변환값 (읽지 않은 항목은 None)
    written = Signal(bool, str, object)       # 성공, 문장, 다시 읽은 값

    req_write = Signal(str, float)
    req_reconfigure = Signal(object)
    req_test = Signal()
    req_shutdown = Signal()

    POLL_KEYS = ("guide_pos", "guide_target", "guide_auto", "model_no", "rise1_speed", "rise2_speed", "rise3_speed")

    def __init__(self, plc_cfg: dict, map_path):
        super().__init__()
        self.cfg = plc_cfg
        self.map_path = map_path
        self.client: PlcClient | None = None
        self._last_try = 0.0
        self.req_write.connect(self.do_write)
        self.req_reconfigure.connect(self.reconfigure)
        self.req_test.connect(self.test)
        self.req_shutdown.connect(self.shutdown)
        self.stopped = threading.Event()

    @Slot()
    def start(self):
        self._make_client()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._poll)
        self.timer.start(int(float(self.cfg.get("poll_s", 0.5)) * 1000))
        self._poll()

    @Slot()
    def shutdown(self):
        if hasattr(self, "timer"):
            self.timer.stop()
        if self.client:
            self.client.close()
        self.stopped.set()

    def _make_client(self):
        if self.client:
            self.client.close()
        try:
            plc_map = load_plc_map(self.map_path)
            self.client = PlcClient(plc_map, str(self.cfg.get("host")), int(self.cfg.get("port", 502)),
                                    mode=str(self.cfg.get("mode", "sim")), timeout_s=float(self.cfg.get("timeout_s", 1.0)),
                                    allow_write=self.cfg.get("allow_write") or ())
        except Exception as e:
            self.client = None
            self.state.emit(DevState("bad", "설정 오류", f"주소 맵·PLC 설정 오류: {e}"))

    @property
    def is_sim(self) -> bool:
        return self.cfg.get("mode", "sim") == "sim"

    def _connected_state(self) -> DevState:
        where = f"{self.cfg.get('host')}:{self.cfg.get('port')}"
        if self.is_sim:
            return DevState("sim", "시뮬레이터", f"PLC 시뮬레이터에 연결됨 ({where}). 실제 충진기가 아닙니다")
        return DevState("ok", "연결", f"충진기 PLC에 연결됨 ({where})")

    def _poll(self):
        if self.client is None:
            return
        if not self.client.connected:
            if time.monotonic() - self._last_try < float(self.cfg.get("reconnect_s", 2.0)):
                return
            self._last_try = time.monotonic()
            if not self.client.connect():
                where = f"{self.cfg.get('host')}:{self.cfg.get('port')}"
                self.state.emit(DevState("bad", "끊김", f"PLC({where})에 연결하지 못했습니다. 다시 시도 중"))
                self.values.emit({})
                return
            self.state.emit(self._connected_state())
        vals = {}
        try:
            for k in self.POLL_KEYS:
                if k in self.client.map.items:
                    vals[k] = self.client.read(k)
        except PlcError as e:
            self.client.close()
            self.state.emit(DevState("bad", "끊김", str(e)))
            self.values.emit({})
            return
        self.values.emit(vals)

    @Slot(str, float)
    def do_write(self, key: str, value: float):
        if self.client is None:
            self.written.emit(False, "PLC 설정 오류", None)
            return
        try:
            if not self.client.connected and not self.client.connect():
                raise PlcNotConnected("PLC에 연결되어 있지 않습니다")
            back = self.client.write(key, value)
            item = self.client.map[key]
            self.written.emit(True, f"{item.addr}에 {self.client.map.format_value(item, back)} {item.unit}를 썼고 다시 읽어 확인했습니다", back)
        except PlcWriteRefused as e:
            self.written.emit(False, str(e), None)
        except PlcError as e:
            self.written.emit(False, str(e), None)
            if not self.client.connected:
                self.state.emit(DevState("bad", "끊김", str(e)))

    def write_block_reason(self, key: str) -> str | None:
        """UI 스레드에서 불러도 된다 (통신 없음)."""
        if self.client is None:
            return "PLC 설정 오류"
        if key not in self.client.map.items:
            return f"주소 맵에 {key} 항목이 없습니다"
        return self.client.write_block_reason(self.client.map[key])

    def addr(self, key: str) -> str:
        """맵의 D주소 (화면 표시용)."""
        if self.client is None or key not in self.client.map.items:
            return "?"
        return self.client.map.items[key].addr

    @Slot(object)
    def reconfigure(self, cfg):
        self.cfg = cfg
        self._make_client()
        self._last_try = 0
        if hasattr(self, "timer"):
            self.timer.setInterval(int(float(cfg.get("poll_s", 0.5)) * 1000))
        self._poll()

    @Slot()
    def test(self):
        self._last_try = 0
        if self.client and self.client.connected:
            self.client.close()
        self._poll()


def start_in_thread(worker: QObject, name: str) -> QThread:
    th = QThread()
    th.setObjectName(name)
    worker.moveToThread(th)
    th.started.connect(worker.start)
    th.start()
    return th
