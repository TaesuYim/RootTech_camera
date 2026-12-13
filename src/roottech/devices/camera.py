"""카메라: Hikrobot MVS SDK(실제)와 가짜 용기 영상(모의).

grab()은 세로로 돌린(설치 방향대로 보이는) 8비트 흑백 영상(np.ndarray, 높이 × 폭)을 돌려준다.
"""

from __future__ import annotations

import ctypes
import os
import sys
import threading
from dataclasses import dataclass

import numpy as np


class CameraError(Exception):
    pass


# ====================================================================== 모의 카메라
@dataclass
class SimContainer:
    """가짜 용기 모양. 몸통 → 어깨(곡선으로 좁아짐) → 목."""
    name: str
    body_d: float          # 몸통 지름 mm
    height: float          # 전체 높이 mm
    neck_d: float          # 목(입구) 지름 mm
    neck_h: float          # 목 길이 mm
    shoulder_h: float      # 어깨 길이 mm
    base_round: float = 2.0  # 바닥 모서리 둥글기 mm

    def radius(self, h: np.ndarray) -> np.ndarray:
        rb, rn = self.body_d / 2, self.neck_d / 2
        top_body = self.height - self.neck_h - self.shoulder_h
        r = np.full_like(h, rb, dtype=np.float64)
        # 바닥 모서리
        m = h < self.base_round
        r[m] = rb - self.base_round + np.sqrt(np.clip(self.base_round ** 2 - (self.base_round - h[m]) ** 2, 0, None))
        # 어깨: 코사인 곡선
        m = (h >= top_body) & (h < top_body + self.shoulder_h)
        t = (h[m] - top_body) / max(self.shoulder_h, 1e-6)
        r[m] = rn + (rb - rn) * (1 + np.cos(np.pi * t)) / 2
        r[h >= top_body + self.shoulder_h] = rn
        r[(h < 0) | (h > self.height)] = 0
        return r


SIM_SAMPLES = [
    SimContainer("토너 150ml", 52.3, 148.6, 18.2, 14.0, 20.0),
    SimContainer("로션 200ml", 58.0, 165.0, 22.0, 15.0, 25.0),
    SimContainer("크림 단지 50ml", 68.0, 55.0, 60.0, 8.0, 4.0),
    SimContainer("앰플 30ml", 32.0, 110.0, 14.0, 12.0, 14.0),
    SimContainer("대용량 500ml", 92.0, 195.0, 28.0, 18.0, 35.0),
]


class SimCamera:
    """보정 문서 2장 배치를 흉내 낸 실루엣 영상. 화소 크기·높이 0 위치는 measure 설정을 따른다.

    용기 왼쪽 끝 X = −75 mm, 기준 핀 축 X = +65 mm, 광축 X = 0 (영상 가운데 열).
    받침판 위 8 mm(벽)까지는 영상 전체 폭이 어둡다.
    """

    WIDTH, HEIGHT = 2048, 2448   # 카메라를 90° 돌려 세로가 긴 변

    def __init__(self, mm_per_px: float = 0.12, base_row_px: float = 2057, pin_diameter_mm: float = 16.0,
                 noise: float = 2.0):
        self.mm_per_px = mm_per_px
        self.base_row = base_row_px
        self.pin_d = pin_diameter_mm
        self.noise = noise
        self.samples = list(SIM_SAMPLES)
        self.index = 0
        self.present = True            # False면 용기 없음
        self.offset_mm = 0.0           # 용기를 옆으로 민 양 (범위 밖 시험)
        self.pin_shift_px = 0.0        # 카메라가 움직인 것처럼 핀을 옮김
        self.exposure_us = 10000
        self.gain_db = 0.0
        self.fail = False              # True면 grab()이 실패 (카메라 끊김 흉내)
        self._opened = False
        self._cache: tuple | None = None
        self._rng = np.random.default_rng(0)

    @property
    def connected(self) -> bool:
        return self._opened and not self.fail

    @property
    def sample(self) -> SimContainer:
        return self.samples[self.index]

    def select(self, index: int) -> None:
        self.index = index % len(self.samples)

    def open(self) -> None:
        if self.fail:
            raise CameraError("카메라가 응답하지 않습니다 (모의)")
        self._opened = True

    def close(self) -> None:
        self._opened = False

    def set_exposure(self, us: float) -> None:
        self.exposure_us = us

    def set_gain(self, db: float) -> None:
        self.gain_db = db

    def grab(self, fresh: bool = False) -> np.ndarray:
        if not self._opened or self.fail:
            raise CameraError("카메라가 응답하지 않습니다 (모의)")
        key = (self.index, self.present, self.offset_mm, self.pin_shift_px, self.mm_per_px, self.base_row)
        if not self._cache or self._cache[0] != key:
            self._cache = (key, self._render())
        img = self._cache[1]
        if self.noise:
            n = self._rng.normal(0, self.noise, img.shape).astype(np.float32)
            return np.clip(img + n, 0, 255).astype(np.uint8)
        return img.astype(np.uint8)

    def _render(self) -> np.ndarray:
        w, h, s = self.WIDTH, self.HEIGHT, self.mm_per_px
        bright, dark = 225.0, 18.0
        cx = w / 2
        rows = np.arange(h, dtype=np.float64)
        height_mm = (self.base_row - (rows + 0.5)) * s          # 각 행 중심의 높이
        cover = np.zeros((h, w), dtype=np.float32)

        def add_span(r_idx, xl, xr):
            """행마다 [xl, xr] 구간이 화소를 덮는 비율(안티에일리어싱)을 더한다."""
            cols = np.arange(w, dtype=np.float32)[None, :]
            xl = xl[:, None].astype(np.float32)
            xr = xr[:, None].astype(np.float32)
            c = np.clip(np.minimum(cols + 1, xr) - np.maximum(cols, xl), 0, 1)
            cover[r_idx] = np.maximum(cover[r_idx], c)

        if self.present:
            c = self.sample
            rr = c.radius(height_mm)
            idx = np.nonzero(rr > 0)[0]
            left_mm = -75.0 + self.offset_mm
            center = cx + (left_mm + c.body_d / 2) / s
            add_span(idx, center - rr[idx] / s, center + rr[idx] / s)
        # 기준 핀: 높이 8~140 mm
        idx = np.nonzero((height_mm > 8) & (height_mm < 140))[0]
        pc = cx + 65.0 / s + self.pin_shift_px
        pr = self.pin_d / 2 / s
        add_span(idx, np.full(len(idx), pc - pr), np.full(len(idx), pc + pr))
        # 받침판과 벽 (높이 8 mm 아래)
        cover[height_mm < 8.0] = 1.0
        img = bright - (bright - dark) * cover
        # 조명 가장자리 어둡게 (약간의 비네팅)
        yy = (rows[:, None] - h / 2) / h
        xx = (np.arange(w)[None, :] - w / 2) / w
        img *= (1 - 0.08 * (xx ** 2 + yy ** 2)).astype(np.float32)
        return img


# ====================================================================== Hikrobot MVS
class MvsCamera:
    """Hikrobot MVS SDK(MvCameraControl) Python 바인딩.

    docs/개발환경_설정.md 4장: 바인딩은 MVS 설치 폴더의 MvImport에 있고,
    MVCAM_COMMON_RUNENV(/opt/MVS/lib)가 있어야 libMvCameraControl.so를 찾는다.
    연속 촬영을 켜 두고 grab()마다 최신 프레임 하나를 가져온다.
    """

    def __init__(self, serial: str = "", lib_dir: str = "/opt/MVS/lib",
                 import_dir: str = "/opt/MVS/Samples/64/Python/MvImport", rotate: int = 90, timeout_ms: int = 1000,
                 fresh_skip: int = 3):
        self.serial = serial
        self.lib_dir = lib_dir
        self.import_dir = import_dir
        self.rotate = rotate
        self.timeout_ms = timeout_ms
        self.fresh_skip = fresh_skip
        self._cam = None
        self._mod = None
        self._lock = threading.Lock()
        self.info = ""

    @property
    def connected(self) -> bool:
        return self._cam is not None

    def _load(self):
        if self._mod:
            return self._mod
        os.environ.setdefault("MVCAM_COMMON_RUNENV", self.lib_dir)
        if not os.path.isdir(self.import_dir):
            raise CameraError(f"MVS SDK가 설치되어 있지 않습니다 ({self.import_dir} 없음)")
        if self.import_dir not in sys.path:
            sys.path.insert(0, self.import_dir)
        try:
            import MvCameraControl_class as mvs  # type: ignore
        except Exception as e:
            raise CameraError(f"MVS SDK를 불러오지 못했습니다: {e}") from e
        self._mod = mvs
        return mvs

    def open(self) -> None:
        mvs = self._load()
        self.close()
        dev_list = mvs.MV_CC_DEVICE_INFO_LIST()
        ret = mvs.MvCamera.MV_CC_EnumDevices(mvs.MV_USB_DEVICE | mvs.MV_GIGE_DEVICE, dev_list)
        if ret != 0 or dev_list.nDeviceNum == 0:
            raise CameraError("카메라를 찾지 못했습니다")
        chosen = None
        for i in range(dev_list.nDeviceNum):
            info = ctypes.cast(dev_list.pDeviceInfo[i], ctypes.POINTER(mvs.MV_CC_DEVICE_INFO)).contents
            sn = _mvs_serial(info)
            if not self.serial or sn == self.serial:
                chosen, self.info = info, sn
                break
        if chosen is None:
            raise CameraError(f"시리얼 {self.serial} 카메라가 없습니다")
        cam = mvs.MvCamera()
        _check(cam.MV_CC_CreateHandle(chosen), "핸들 생성")
        try:
            _check(cam.MV_CC_OpenDevice(mvs.MV_ACCESS_Exclusive, 0), "카메라 열기 (다른 프로그램이 쓰는 중인지 확인)")
            cam.MV_CC_SetEnumValueByString("PixelFormat", "Mono8")
            cam.MV_CC_SetEnumValueByString("TriggerMode", "Off")
            cam.MV_CC_SetEnumValueByString("ExposureAuto", "Off")
            cam.MV_CC_SetEnumValueByString("GainAuto", "Off")
            # 연속 촬영이라 SDK 버퍼에 프레임이 쌓인다. 가장 새 프레임만 받는다 (2026-12-13: 쌓인 옛 프레임을
            # 받아 노출을 바꾼 뒤에도 한두 장 늦게 반영되는 것을 확인)
            cam.MV_CC_SetGrabStrategy(mvs.MV_GrabStrategy_LatestImagesOnly)
            _check(cam.MV_CC_StartGrabbing(), "촬영 시작")
        except CameraError:
            cam.MV_CC_CloseDevice()
            cam.MV_CC_DestroyHandle()
            raise
        self._cam = cam

    def close(self) -> None:
        with self._lock:
            if self._cam is not None:
                try:
                    self._cam.MV_CC_StopGrabbing()
                    self._cam.MV_CC_CloseDevice()
                    self._cam.MV_CC_DestroyHandle()
                except Exception:
                    pass
            self._cam = None

    def set_exposure(self, us: float) -> None:
        if self._cam is not None:
            _check(self._cam.MV_CC_SetFloatValue("ExposureTime", float(us)), "노출 시간 설정")

    def set_gain(self, db: float) -> None:
        if self._cam is not None:
            _check(self._cam.MV_CC_SetFloatValue("Gain", float(db)), "게인 설정")

    def grab(self, fresh: bool = False) -> np.ndarray:
        """영상 한 장. fresh면 버퍼를 비우고 fresh_skip장을 버린 뒤 다음 프레임을 준다.

        측정처럼 조명·노출을 바꾼 직후나 용기를 놓은 직후의 영상이 필요할 때 쓴다.
        2026-12-13 실측: 버퍼를 비운 뒤에도 2프레임(약 16 ms씩)은 이전 노출로 나오고 3번째부터 반영된다.
        """
        with self._lock:
            if self._cam is None:
                raise CameraError("카메라가 연결되어 있지 않습니다")
            if fresh:
                self._cam.MV_CC_ClearImageBuffer()
                for _ in range(self.fresh_skip):
                    self._get_frame()
            img = self._get_frame()
        k = {0: 0, 90: -1, 180: 2, 270: 1}.get(self.rotate % 360, 0)   # 시계 방향 회전
        return np.ascontiguousarray(np.rot90(img, k)) if k else img

    def _get_frame(self) -> np.ndarray:
        mvs = self._mod
        frame = mvs.MV_FRAME_OUT()
        ctypes.memset(ctypes.byref(frame), 0, ctypes.sizeof(frame))
        ret = self._cam.MV_CC_GetImageBuffer(frame, self.timeout_ms)
        if ret != 0:
            raise CameraError(f"영상을 받지 못했습니다 (0x{ret & 0xFFFFFFFF:08X})")
        try:
            fi = frame.stFrameInfo
            w, h = fi.nWidth, fi.nHeight
            n = w * h
            buf = (ctypes.c_ubyte * n).from_address(ctypes.addressof(frame.pBufAddr.contents))
            img = np.frombuffer(buf, dtype=np.uint8, count=n).reshape(h, w).copy()
        finally:
            self._cam.MV_CC_FreeImageBuffer(frame)
        return img


def _check(ret: int, what: str) -> None:
    if ret != 0:
        raise CameraError(f"{what} 실패 (0x{ret & 0xFFFFFFFF:08X})")


def _mvs_serial(info) -> str:
    try:
        raw = bytes(info.SpecialInfo.stUsb3VInfo.chSerialNumber)
        return raw.split(b"\0")[0].decode("ascii", "replace")
    except Exception:
        return ""


def create_camera(cfg: dict, measure_cfg: dict):
    kind = cfg.get("kind", "sim")
    if kind == "sim":
        return SimCamera(mm_per_px=float(measure_cfg.get("mm_per_px", 0.12)),
                         base_row_px=float(measure_cfg.get("base_row_px", 2057)),
                         pin_diameter_mm=float(measure_cfg.get("pin_diameter_mm", 16.0)))
    if kind == "mvs":
        return MvsCamera(serial=str(cfg.get("serial", "") or ""), lib_dir=cfg.get("mvs_lib_dir", "/opt/MVS/lib"),
                         import_dir=cfg.get("mvs_import_dir", "/opt/MVS/Samples/64/Python/MvImport"),
                         rotate=int(cfg.get("rotate", 90)), timeout_ms=int(cfg.get("grab_timeout_ms", 1000)),
                         fresh_skip=int(cfg.get("fresh_skip", 3)))
    raise ValueError(f"camera.kind는 sim / mvs: {kind}")
