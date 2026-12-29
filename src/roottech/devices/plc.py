"""충진기 PLC Modbus TCP 클라이언트 (비전 프로그램 쪽).

- DOUBLE WORD는 FC16 한 번으로 쓴다. FC06은 쓰지 않는다 (LS XBL-EMTA 서버 기능 코드 표에 없음).
- mode가 "real"이면 맵에서 assumed(주소 가정) 항목은 읽지도 쓰지도 않고, hold(쓰기 보류) 항목은 읽기만 한다.
  예외: 설정 plc.allow_write에 적은 hold 항목은 쓴다 (2026-12-28).
- 이 클래스는 동기식이다. UI에서는 별도 스레드(ui/workers.py)에서 부른다.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Iterable

from pymodbus.client import ModbusTcpClient
from pymodbus.exceptions import ModbusException

from roottech.plc_map import Item, PlcMap, PlcMapError

log = logging.getLogger(__name__)

_EXC_TEXT = {
    1: "지원하지 않는 기능",
    2: "주소 오류 (맵의 주소·d_offset 확인)",
    3: "값 오류",
    4: "PLC 장치 오류 (쓰기 거부)",
    6: "PLC 사용 중",
}


class PlcError(Exception):
    """통신 실패, 예외 응답 등. 메시지는 화면에 그대로 쓴다."""


class PlcNotConnected(PlcError):
    pass


class PlcWriteRefused(PlcError):
    """안전 규칙으로 쓰기를 거부함 (통신은 하지 않음)."""


class PlcClient:
    def __init__(self, plc_map: PlcMap, host: str, port: int, mode: str = "sim", timeout_s: float = 1.0,
                 allow_write: Iterable[str] = ()):
        if mode not in ("sim", "real"):
            raise ValueError("mode는 sim / real")
        self.map = plc_map
        self.host = host
        self.port = port
        self.mode = mode
        self.timeout_s = timeout_s
        self.allow_write = frozenset(allow_write)
        self._client: ModbusTcpClient | None = None
        self._lock = threading.Lock()

    # ------------------------------------------------------------------ 연결
    @property
    def connected(self) -> bool:
        return bool(self._client and self._client.connected)

    def connect(self) -> bool:
        with self._lock:
            self._close_locked()
            # retries=0: 재시도는 위쪽(작업 스레드)에서 정한다. 무응답을 빨리 알리기 위해
            self._client = ModbusTcpClient(
                self.host, port=self.port, timeout=self.timeout_s, retries=0,
                reconnect_delay=0, reconnect_delay_max=0,
            )
            ok = bool(self._client.connect())
            if not ok:
                self._close_locked()
            return ok

    def close(self) -> None:
        with self._lock:
            self._close_locked()

    def _close_locked(self) -> None:
        if self._client:
            try:
                self._client.close()
            except Exception:
                pass
        self._client = None

    # ------------------------------------------------------------------ 규칙
    def can_read(self, item: Item) -> bool:
        return not (self.mode == "real" and item.assumed)

    def write_block_reason(self, item: Item) -> str | None:
        """쓰면 안 되는 이유. 써도 되면 None."""
        if item.dir != "to_plc":
            return f"{item.addr}({item.label})는 비전이 쓰는 항목이 아닙니다"
        if self.mode == "real" and item.assumed:
            return f"{item.addr}는 주소가 업체 확인 전 가정값이라 실제 PLC에 쓰지 않습니다"
        if self.mode == "real" and item.hold and item.key not in self.allow_write:
            return (f"업체 확인 전이라 실제 PLC의 {item.addr}에 안 씁니다. "
                    f"설정 plc.allow_write에 {item.key}를 적거나 plc_map.yaml의 hold를 지우면 쓸 수 있습니다")
        return None

    # ------------------------------------------------------------------ 읽기·쓰기
    def read_words(self, item: Item) -> list[int]:
        return self._read_registers(self.map.register(item), item.nregs, item.addr)

    def read_d(self, d: int, count: int) -> list[int]:
        """맵에 없는 D영역을 그대로 읽는다 (읽기만, 한 번에 125개까지). 주소를 찾는 도구용 (tools/plc_test.py)."""
        return self._read_registers(d - self.map.conversion.d_offset, count, f"D{d}~D{d + count - 1}")

    def _read_registers(self, reg: int, count: int, name: str) -> list[int]:
        cli = self._require()
        uid = self.map.conversion.unit_id
        try:
            with self._lock:
                rr = cli.read_holding_registers(reg, count=count, device_id=uid)
        except ModbusException as e:
            self._on_comm_error()
            raise PlcError(f"{name} 읽기 실패: {_short(e)}") from e
        if rr.isError():
            raise PlcError(f"{name} 읽기 실패: {_exc_text(rr)}")
        return list(rr.registers)

    def read(self, key: str) -> float | None:
        """변환값. 실제 PLC에서 가정 주소 항목이면 None (읽지 않음)."""
        item = self.map[key]
        if not self.can_read(item):
            return None
        return self.map.decode(item, self.read_words(item))

    def write(self, key: str, value: float) -> float:
        """값을 쓰고 다시 읽어 돌려준다. 다르면 PlcError."""
        item = self.map[key]
        reason = self.write_block_reason(item)
        if reason:
            raise PlcWriteRefused(reason)
        try:
            words = self.map.encode(item, value)
        except PlcMapError as e:
            raise PlcError(str(e)) from e
        cli = self._require()
        uid = self.map.conversion.unit_id
        try:
            with self._lock:
                # 1워드 항목도 FC16으로 쓴다 (FC06 미지원)
                wr = cli.write_registers(self.map.register(item), words, device_id=uid)
        except ModbusException as e:
            self._on_comm_error()
            raise PlcError(f"{item.addr} 쓰기 실패: {_short(e)}") from e
        if wr.isError():
            raise PlcError(f"{item.addr} 쓰기 실패: {_exc_text(wr)}")
        back = self.read_words(item)
        if back != words:
            raise PlcError(f"{item.addr} 확인 실패: 쓴 값 {words}, 읽은 값 {back}")
        return self.map.decode(item, back)

    def _require(self) -> ModbusTcpClient:
        if not self.connected:
            raise PlcNotConnected("PLC에 연결되어 있지 않습니다")
        return self._client  # type: ignore[return-value]

    def _on_comm_error(self) -> None:
        # 시간 초과 뒤에 늦게 온 응답이 다음 요청과 섞이지 않게 연결을 새로 맺는다
        self.close()


def _exc_text(resp) -> str:
    code = getattr(resp, "exception_code", None)
    if code is None:
        return str(resp)
    return f"예외 {code:02d} {_EXC_TEXT.get(code, '')}".strip()


def _short(e: Exception) -> str:
    s = str(e)
    if "timeout" in s.lower() or "No response" in s:
        return "응답 없음 (시간 초과)"
    if "Connection" in s or "connect" in s.lower():
        return "연결 끊김"
    return s[:120]
