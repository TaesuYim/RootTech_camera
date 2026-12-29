"""충진기 PLC(LS XGB) 흉내를 내는 Modbus TCP 서버.

docs/PLC_시뮬레이터_사양.md 를 따른다. Qt를 불러오지 않는다 (창 없는 모드·pytest용).

pymodbus 3.16의 서버 데이터 저장소(ModbusDeviceContext)는 폐기 예정이라 API가 계속 바뀐다.
FC06 거부(예외 01), 무응답, 응답 지연, 연결 끊기를 정확히 흉내 내기 위해
Modbus TCP(MBAP + FC03/04/16)를 asyncio로 직접 구현했다. 비전 쪽 클라이언트는 pymodbus를 쓰므로
테스트에서 서로 다른 두 구현이 맞물려 검증된다.

스레드: start()가 별도 스레드에 asyncio 루프를 띄운다. 공개 메서드는 다른 스레드(창, pytest)에서 불러도 된다.
"""

from __future__ import annotations

import asyncio
import logging
import struct
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path

from roottech.config import read_yaml
from roottech.plc_map import Item, PlcMap

log = logging.getLogger(__name__)

# Modbus 예외 코드
ILLEGAL_FUNCTION = 0x01
ILLEGAL_ADDRESS = 0x02
ILLEGAL_VALUE = 0x03
DEVICE_FAILURE = 0x04

FC_READ_HOLDING = 0x03
FC_READ_INPUT = 0x04
FC_WRITE_SINGLE = 0x06
FC_WRITE_MULTIPLE = 0x10


@dataclass
class LogEntry:
    time: float
    fc: int
    addr: int | None
    count: int | None
    values: list[int] | None
    result: str          # "정상", "예외 02 ...", "경고 ...", "무응답", 등
    client: str = ""

    def format(self) -> str:
        t = time.strftime("%H:%M:%S", time.localtime(self.time)) + f".{int(self.time * 1000) % 1000:03d}"
        parts = [t, f"FC{self.fc:02d}"]
        if self.addr is not None:
            parts.append(f"주소 {self.addr}")
        if self.count is not None:
            parts.append(f"개수 {self.count}")
        if self.values:
            shown = self.values[:8]
            parts.append("값 " + ",".join(str(v) for v in shown) + ("…" if len(self.values) > 8 else ""))
        parts.append(self.result)
        return "  ".join(parts)


@dataclass
class Faults:
    """오류 주입 상태 (사양서 5장)."""
    delay_ms: int = 0
    no_response_until: float = 0.0          # time.monotonic() 기준
    reject_write_regs: set[int] = field(default_factory=set)
    guide_stuck: bool = False


class PlcSimulator:
    def __init__(
        self,
        plc_map: PlcMap,
        initial: dict | None = None,
        host: str = "0.0.0.0",
        port: int = 5020,
        strict: bool = True,
        guide_speed_mm_s: float = 20.0,
        guide_range_mm: tuple[float, float] = (10.0, 110.0),
        tick_s: float = 0.05,
    ):
        self.map = plc_map
        self.host = host
        self.port = port               # 0이면 빈 포트. start() 뒤 실제 포트로 바뀐다
        self.strict = strict
        self.guide_speed = guide_speed_mm_s
        self.guide_range = guide_range_mm
        self.tick_s = tick_s

        self.faults = Faults()
        self.log: deque[LogEntry] = deque(maxlen=200)
        self.warnings: deque[str] = deque(maxlen=200)   # 범위 밖, 한 워드 쓰기 등
        self.last_request: float | None = None
        self.log_total = 0        # 지금까지 기록한 줄 수 (창이 새 줄만 보여 주는 데 씀)
        self.warn_total = 0

        self._lock = threading.RLock()
        self._regs: dict[int, int] = {r: 0 for r in plc_map.all_registers()}
        self._guide_target: float | None = None
        self._guide_mm = 0.0

        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._server: asyncio.base_events.Server | None = None
        self._writers: set[asyncio.StreamWriter] = set()
        self._tick_task: asyncio.Task | None = None
        self._running = False

        for key, value in (initial or {}).items():
            if key in plc_map.items:
                self.set(key, float(value))
        if "guide_pos" in plc_map.items:
            self._guide_mm = self.get("guide_pos")

    # ------------------------------------------------------------------ 값
    def get(self, key: str) -> float:
        it = self.map[key]
        with self._lock:
            return self.map.decode(it, [self._regs[r] for r in self.map.registers_of(it)])

    def set(self, key: str, value: float) -> None:
        """창·테스트에서 값을 직접 바꾼다 (Modbus 요청이 아님)."""
        it = self.map[key]
        words = self.map.encode(it, value)
        with self._lock:
            for r, w in zip(self.map.registers_of(it), words):
                self._regs[r] = w
            if key == "guide_pos":
                self._guide_mm = value
                self._guide_target = None

    def get_words(self, key: str) -> list[int]:
        it = self.map[key]
        with self._lock:
            return [self._regs[r] for r in self.map.registers_of(it)]

    def set_words(self, key: str, words: list[int]) -> None:
        it = self.map[key]
        with self._lock:
            for r, w in zip(self.map.registers_of(it), words):
                self._regs[r] = w & 0xFFFF
            if key == "guide_pos":
                self._guide_mm = self.map.decode(it, words)
                self._guide_target = None

    def get_register(self, reg: int) -> int:
        with self._lock:
            return self._regs[reg]

    @property
    def guide_target(self) -> float | None:
        with self._lock:
            return self._guide_target

    @property
    def client_count(self) -> int:
        return len(self._writers)

    @property
    def running(self) -> bool:
        return self._running

    def requests(self, fc: int | None = None) -> list[LogEntry]:
        with self._lock:
            return [e for e in self.log if fc is None or e.fc == fc]

    def clear_log(self) -> None:
        with self._lock:
            self.log.clear()
            self.warnings.clear()
            self.log_total = 0
            self.warn_total = 0

    # ------------------------------------------------------------------ 오류 주입
    def set_delay(self, ms: int) -> None:
        self.faults.delay_ms = max(0, int(ms))

    def set_no_response(self, seconds: float) -> None:
        self.faults.no_response_until = time.monotonic() + max(0.0, seconds)

    def set_reject_write(self, key: str | None, on: bool = True) -> None:
        """key 항목 쓰기를 예외 04로 거부. key=None이면 모두 해제."""
        if key is None:
            self.faults.reject_write_regs.clear()
            return
        regs = set(self.map.registers_of(self.map[key]))
        if on:
            self.faults.reject_write_regs |= regs
        else:
            self.faults.reject_write_regs -= regs

    def set_guide_stuck(self, on: bool) -> None:
        self.faults.guide_stuck = bool(on)

    def disconnect_clients(self) -> None:
        if self._loop:
            self._loop.call_soon_threadsafe(self._close_writers)
        self._add_warning("오류 주입: 연결된 클라이언트를 모두 끊음")

    def stop_server(self) -> None:
        """포트를 닫는다 (PLC 꺼짐 흉내). 스레드와 값은 유지한다."""
        if self._loop:
            asyncio.run_coroutine_threadsafe(self._close_server(), self._loop).result(5)
        self._add_warning("서버 정지")

    def start_server(self) -> None:
        if self._loop:
            asyncio.run_coroutine_threadsafe(self._open_server(), self._loop).result(5)
        self._add_warning("서버 시작")

    # ------------------------------------------------------------------ 시작·종료
    def start(self) -> None:
        if self._thread:
            return
        ready = threading.Event()
        err: list[BaseException] = []

        def run():
            loop = asyncio.new_event_loop()
            self._loop = loop
            asyncio.set_event_loop(loop)
            try:
                loop.run_until_complete(self._open_server())
                self._tick_task = loop.create_task(self._tick())
            except BaseException as e:  # 포트 사용 중 등
                err.append(e)
                ready.set()
                return
            ready.set()
            loop.run_forever()
            # 정리
            loop.run_until_complete(self._close_server())
            loop.close()

        self._thread = threading.Thread(target=run, name="plc-sim", daemon=True)
        self._thread.start()
        ready.wait(5)
        if err:
            self._thread = None
            raise err[0]

    def stop(self) -> None:
        if not self._loop or not self._thread:
            return
        loop = self._loop
        if self._tick_task:
            loop.call_soon_threadsafe(self._tick_task.cancel)
        loop.call_soon_threadsafe(loop.stop)
        self._thread.join(5)
        self._thread = None
        self._loop = None

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, *exc):
        self.stop()

    # ------------------------------------------------------------------ 내부: 서버
    async def _open_server(self) -> None:
        if self._server:
            return
        self._server = await asyncio.start_server(self._handle_client, self.host, self.port)
        self.port = self._server.sockets[0].getsockname()[1]
        self._running = True
        log.info("PLC 시뮬레이터 %s:%d", self.host, self.port)

    async def _close_server(self) -> None:
        if self._server:
            self._server.close()
            self._close_writers()
            try:
                await asyncio.wait_for(self._server.wait_closed(), 2)
            except asyncio.TimeoutError:
                pass
            self._server = None
        self._running = False

    def _close_writers(self) -> None:
        for w in list(self._writers):
            try:
                w.close()
            except Exception:
                pass
        self._writers.clear()

    async def _handle_client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        peer = writer.get_extra_info("peername")
        name = f"{peer[0]}:{peer[1]}" if peer else "?"
        self._writers.add(writer)
        self._add_warning(f"연결: {name}")
        try:
            while True:
                header = await reader.readexactly(7)
                tid, pid, length, uid = struct.unpack(">HHHB", header)
                if length < 2 or length > 260:
                    break  # 깨진 프레임: 실제 장비처럼 연결을 끊는다
                pdu = await reader.readexactly(length - 1)
                self.last_request = time.time()
                if time.monotonic() < self.faults.no_response_until:
                    self._log(pdu, None, "무응답 (오류 주입)", name)
                    continue
                resp = self._process(pdu, uid, name)
                if self.faults.delay_ms:
                    await asyncio.sleep(self.faults.delay_ms / 1000)
                if writer.is_closing():
                    break
                writer.write(struct.pack(">HHHB", tid, pid, len(resp) + 1, uid) + resp)
                await writer.drain()
        except (asyncio.IncompleteReadError, ConnectionError, OSError):
            pass
        finally:
            self._writers.discard(writer)
            try:
                writer.close()
            except Exception:
                pass
            self._add_warning(f"연결 끊김: {name}")

    # ------------------------------------------------------------------ 내부: 요청 처리
    def _process(self, pdu: bytes, uid: int, client: str) -> bytes:
        fc = pdu[0]
        if uid != self.map.conversion.unit_id:
            self._add_warning(f"국번 {uid} 요청 (설정 {self.map.conversion.unit_id})")
        if fc in (FC_READ_HOLDING, FC_READ_INPUT):
            return self._read(pdu, client)
        if fc == FC_WRITE_MULTIPLE:
            return self._write_multiple(pdu, client)
        # FC06 포함 그 밖의 기능 코드: LS XBL-EMTA 서버 기능 코드 표에 FC06이 없다
        why = "FC06 거부 (실제 PLC 미지원)" if fc == FC_WRITE_SINGLE else "지원하지 않는 기능 코드"
        addr = struct.unpack(">H", pdu[1:3])[0] if len(pdu) >= 3 else None
        self._log(pdu, None, f"예외 01 {why}", client, fc=fc, addr=addr)
        return self._exception(fc, ILLEGAL_FUNCTION)

    def _check_addresses(self, start: int, count: int) -> bool:
        if not self.strict:
            return True
        return all(r in self._regs for r in range(start, start + count))

    def _read(self, pdu: bytes, client: str) -> bytes:
        fc = pdu[0]
        if len(pdu) != 5:
            self._log(pdu, None, "예외 03 길이 오류", client, fc=fc)
            return self._exception(fc, ILLEGAL_VALUE)
        start, count = struct.unpack(">HH", pdu[1:5])
        if not 1 <= count <= 125:
            self._log(pdu, None, "예외 03 개수 오류", client, fc=fc, addr=start, count=count)
            return self._exception(fc, ILLEGAL_VALUE)
        with self._lock:
            if not self._check_addresses(start, count):
                self._log(pdu, None, "예외 02 맵에 없는 주소", client, fc=fc, addr=start, count=count)
                return self._exception(fc, ILLEGAL_ADDRESS)
            values = [self._regs.get(r, 0) for r in range(start, start + count)]
        self._log(pdu, values, "정상", client, fc=fc, addr=start, count=count)
        return struct.pack(">BB", fc, 2 * count) + struct.pack(f">{count}H", *values)

    def _write_multiple(self, pdu: bytes, client: str) -> bytes:
        fc = pdu[0]
        if len(pdu) < 6:
            self._log(pdu, None, "예외 03 길이 오류", client, fc=fc)
            return self._exception(fc, ILLEGAL_VALUE)
        start, count, nbytes = struct.unpack(">HHB", pdu[1:6])
        if not 1 <= count <= 123 or nbytes != 2 * count or len(pdu) != 6 + nbytes:
            self._log(pdu, None, "예외 03 개수·길이 오류", client, fc=fc, addr=start, count=count)
            return self._exception(fc, ILLEGAL_VALUE)
        values = list(struct.unpack(f">{count}H", pdu[6:6 + nbytes]))
        regs = range(start, start + count)
        with self._lock:
            if not self._check_addresses(start, count):
                self._log(pdu, values, "예외 02 맵에 없는 주소", client, fc=fc, addr=start, count=count)
                return self._exception(fc, ILLEGAL_ADDRESS)
            if self.faults.reject_write_regs & set(regs):
                self._log(pdu, values, "예외 04 쓰기 거부 (오류 주입)", client, fc=fc, addr=start, count=count)
                return self._exception(fc, DEVICE_FAILURE)
            for r, v in zip(regs, values):
                self._regs[r] = v
            result = "정상"
            touched = {self.map.item_at(r) for r in regs} - {None}
            for it in touched:
                inside = [r in regs for r in self.map.registers_of(it)]
                if not all(inside):
                    msg = f"경고: {it.addr}({it.label})의 한 워드만 씀"
                    result = msg
                    self._add_warning(msg)
                elif it.key == "container_od":
                    self._on_container_od()
                elif it.key == "guide_pos":
                    self._guide_mm = self.map.decode(it, [self._regs[r] for r in self.map.registers_of(it)])
                    self._guide_target = None
        self._log(pdu, values, result, client, fc=fc, addr=start, count=count)
        return struct.pack(">BHH", fc, start, count)

    def _on_container_od(self) -> None:
        """용기 직경(D2050) 두 워드가 한 번에 써졌을 때: 자동선택이면 가이드 목표(D460)가 바뀌고 가이드가 움직인다.

        실제 충진기는 목표만 바로 바뀌고, 가이드는 바로 움직이지 않았다 (2026-12-28, 12초 관찰).
        그 상황은 set_guide_stuck으로 흉내 낸다."""
        od = self.map["container_od"]
        target = self.map.decode(od, [self._regs[r] for r in self.map.registers_of(od)])
        auto = True
        if "guide_auto" in self.map.items:
            auto = self.map.decode(self.map["guide_auto"], [self._regs[r] for r in self.map.registers_of(self.map["guide_auto"])]) == 1
        if not auto:
            self._add_warning(f"{od.addr}={target:g} 받음. 자동선택이 아니라 가이드는 움직이지 않음")
            return
        lo, hi = self.guide_range
        if not lo <= target <= hi:
            self._add_warning(f"{od.addr}={target:g} 범위 밖({lo:g}~{hi:g}). 가이드는 움직이지 않음")
            return
        if "guide_target" in self.map.items:
            it = self.map["guide_target"]
            for r, w in zip(self.map.registers_of(it), self.map.encode(it, target)):
                self._regs[r] = w
        self._guide_target = target

    async def _tick(self) -> None:
        last = time.monotonic()
        while True:
            await asyncio.sleep(self.tick_s)
            now = time.monotonic()
            dt, last = now - last, now
            with self._lock:
                tgt = self._guide_target
                if tgt is None or self.faults.guide_stuck or "guide_pos" not in self.map.items:
                    continue
                step = self.guide_speed * dt
                d = tgt - self._guide_mm
                if abs(d) <= step:
                    self._guide_mm = tgt
                    self._guide_target = None
                else:
                    self._guide_mm += step if d > 0 else -step
                it = self.map["guide_pos"]
                for r, w in zip(self.map.registers_of(it), self.map.encode(it, self._guide_mm)):
                    self._regs[r] = w

    # ------------------------------------------------------------------ 내부: 기타
    @staticmethod
    def _exception(fc: int, code: int) -> bytes:
        return bytes([fc | 0x80, code])

    def _log(self, pdu, values, result, client, fc=None, addr=None, count=None) -> None:
        e = LogEntry(time.time(), fc if fc is not None else pdu[0], addr, count, values, result, client)
        with self._lock:
            self.log.append(e)
            self.log_total += 1
        if result != "정상":
            log.info("%s", e.format())

    def _add_warning(self, msg: str) -> None:
        with self._lock:
            self.warnings.append(time.strftime("%H:%M:%S ") + msg)
            self.warn_total += 1
        log.info("%s", msg)


def load_initial(path: str | Path | None) -> dict:
    if not path:
        return {}
    data = read_yaml(Path(path))
    return dict(data or {})
