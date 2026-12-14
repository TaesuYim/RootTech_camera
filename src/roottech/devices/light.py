"""조명 컨트롤러 (선시스템 DPS-0212, RS-232).

통신 형식은 docs/조명컨트롤러_통신정리.md 7.1장의 실물 시험 결과를 따른다.
- 응답: 성공 0x06, 거부 0x15 (1바이트, CR LF 없음). :R, :V는 CR LF로 끝나는 줄
- 밝기는 반드시 3자리 (:L1050). 최대 255. 채널은 1만 설정된다
- 켜짐·꺼짐 상태는 읽을 수 없어 마지막으로 보낸 명령을 기억한다
- :B는 보내지 않는다. :S는 save_eeprom()을 부를 때만 (설정 화면 확인 창)
- 밝기 상한(기본 204)을 넘는 값은 보내지 않는다

모의 장치(FakeDpsPort)는 실물과 같은 바이트로 응답하는 가짜 시리얼 포트다.
DpsLight를 그대로 쓰고 포트만 바꾸므로 프로토콜 코드가 장비 없이도 검증된다.
"""

from __future__ import annotations

import threading
import time

ACK, NAK = b"\x06", b"\x15"


class LightError(Exception):
    pass


class DpsLight:
    def __init__(self, port_factory, channel: str = "1", level_limit: int = 204,
                 cmd_gap_s: float = 0.03, reply_timeout_s: float = 0.3):
        """port_factory: 호출하면 열린 시리얼 포트(read/write/flush/reset_input_buffer/close)를 돌려준다."""
        if level_limit > 255:
            raise ValueError("level_limit은 255 이하")
        self._factory = port_factory
        self.channel = channel
        self.level_limit = level_limit
        self.cmd_gap_s = max(cmd_gap_s, 0.02)   # 매뉴얼 권장 20 ms 이상
        self.reply_timeout_s = reply_timeout_s
        self._ser = None
        self._last = 0.0
        self._lock = threading.Lock()
        self.is_on: bool | None = None          # 마지막으로 보낸 :O/:F (모르면 None)
        self.level: int | None = None           # 마지막으로 보내거나 읽은 밝기
        self.version: str | None = None

    # ------------------------------------------------------------------ 연결
    @property
    def connected(self) -> bool:
        return self._ser is not None

    def open(self, level: int, turn_on: bool | None = True) -> None:
        """시작 순서 (통신정리 6장): 포트 열기 → :V → :R → :L → :O(turn_on=True) 또는 :F(False).
        None이면 켜기·끄기를 보내지 않는다 (상태를 모르게 됨).
        전원을 켜면 EEPROM 값(지금 0)으로 시작하므로 밝기는 반드시 보낸다."""
        self.close()
        self.is_on = None
        try:
            self._ser = self._factory()
        except Exception as e:
            self._ser = None
            raise LightError(f"조명 포트를 열 수 없습니다: {e}") from e
        time.sleep(0.05)
        try:
            self._ser.reset_input_buffer()
            self.version = self.read_version()
            self.read_level()
            self.set_level(level)
            if turn_on is True:
                self.on()
            elif turn_on is False:
                self.off()
        except LightError:
            self.close()
            raise

    def close(self) -> None:
        if self._ser is not None:
            try:
                self._ser.close()
            except Exception:
                pass
        self._ser = None

    # ------------------------------------------------------------------ 명령
    def read_version(self) -> str:
        r = self._send(":V")
        if not (r.startswith(b":") and r.endswith(b"\r\n")):
            raise LightError(f"버전 응답 이상 {r!r}")
        v = r[1:-2].decode("ascii", "replace")
        return f"{v[0]}.{v[1:]}" if len(v) == 2 else v

    def read_level(self) -> int:
        r = self._send(f":R{self.channel}1")
        head = f":R{self.channel}".encode()
        if not (r.startswith(head) and r.endswith(b"\r\n")):
            raise LightError(f"밝기 읽기 응답 이상 {r!r}")
        try:
            self.level = int(r[len(head):-2].split(b",")[0])
        except ValueError:
            raise LightError(f"밝기 읽기 응답 이상 {r!r}") from None
        return self.level

    def set_level(self, level: int) -> None:
        level = int(level)
        if not 0 <= level <= self.level_limit:
            raise LightError(f"밝기 {level}은 0~{self.level_limit} 밖이라 보내지 않습니다")
        self._expect_ack(f":L{self.channel}{level:03d}")   # 반드시 3자리
        self.level = level

    def on(self) -> None:
        self._expect_ack(f":O{self.channel}")
        self.is_on = True

    def off(self) -> None:
        self._expect_ack(f":F{self.channel}")
        self.is_on = False

    def save_eeprom(self) -> None:
        """:S — 사용자가 확인했을 때만 부른다 (EEPROM 쓰기 횟수 한계)."""
        self._expect_ack(":S")

    def ensure_level(self, level: int) -> bool:
        """앞면 다이얼 대책: 읽은 밝기가 다르면 다시 보내고 True를 돌려준다."""
        if self.read_level() != level:
            self.set_level(level)
            return True
        return False

    # ------------------------------------------------------------------ 내부
    def _send(self, text: str, retry: int = 1) -> bytes:
        if self._ser is None:
            raise LightError("조명이 연결되어 있지 않습니다")
        with self._lock:
            for attempt in range(retry + 1):
                wait = self._last + self.cmd_gap_s - time.monotonic()
                if wait > 0:
                    time.sleep(wait)
                try:
                    self._ser.reset_input_buffer()
                    self._ser.write(text.encode("ascii") + b"\r\n")
                    self._ser.flush()
                    buf = bytearray()
                    deadline = time.monotonic() + self.reply_timeout_s
                    while time.monotonic() < deadline:
                        buf += self._ser.read(64)
                        if buf[:1] in (ACK, NAK) or buf.endswith(b"\r\n"):
                            break
                except Exception as e:
                    self._last = time.monotonic()
                    self.close()
                    raise LightError(f"조명 통신 오류: {e}") from e
                self._last = time.monotonic()
                if buf and buf[:1] != NAK:
                    return bytes(buf)
                if attempt == retry:
                    return bytes(buf)
        return b""

    def _expect_ack(self, text: str) -> None:
        r = self._send(text)
        if r[:1] == ACK:
            return
        if r[:1] == NAK:
            raise LightError(f"조명이 {text} 명령을 거부했습니다 (NAK)")
        if not r:
            raise LightError(f"조명 응답 없음 ({text})")
        if r.startswith(b":R"):
            raise LightError(f"{text}: 값 형식 오류 (3자리가 아님)")
        raise LightError(f"{text}: 예상 밖 응답 {r!r}")


def serial_port_factory(port: str, baud: int = 19200):
    def make():
        import serial  # pyserial
        return serial.Serial(port, baud, bytesize=8, parity="N", stopbits=1, timeout=0.02)
    return make


class FakeDpsPort:
    """실물 DPS-0212처럼 응답하는 가짜 시리얼 포트 (7.1장 시험 결과 흉내).

    - :V → ":17\\r\\n"
    - :L1xxx (3자리, 0~255) → 0x06. 256 이상 → 0x15. 채널 2 이상 → 0x15. 3자리가 아니면 ":R1<현재값>\\r\\n"
    - :L1aaa,bbb → 0x06, 채널 1만 바뀜
    - :R1n → ":R1<값>,<000>...\\r\\n" (채널 2는 늘 000)
    - :O1/:F1 → 0x06. :S → 0x06 (EEPROM 값 저장)
    - power_cycle(): 밝기가 EEPROM 값으로 돌아간다
    """

    def __init__(self, fail: bool = False):
        self.level = 0
        self.eeprom = 0
        self.on = False
        self.fail = fail             # True면 아무 응답도 하지 않는다 (통신 끊김 흉내)
        self.sent: list[str] = []
        self._out = bytearray()
        self.closed = False

    # pyserial 흉내
    def reset_input_buffer(self):
        self._out.clear()

    def flush(self):
        pass

    def close(self):
        self.closed = True

    def write(self, data: bytes):
        if self.closed:
            raise OSError("포트가 닫힘")
        text = data.decode("ascii").rstrip("\r\n")
        self.sent.append(text)
        if not self.fail:
            self._out += self._reply(text)
        return len(data)

    def read(self, n: int) -> bytes:
        if not self._out:
            time.sleep(0.002)
        out = bytes(self._out[:n])
        del self._out[:n]
        return out

    def power_cycle(self):
        self.level = self.eeprom
        self.on = False

    def _reply(self, t: str) -> bytes:
        if not t.startswith(":") or len(t) < 2:
            return NAK
        cmd, arg = t[1].upper(), t[2:]
        if cmd == "V" and not arg:
            return b":17\r\n"
        if cmd == "R" and len(arg) == 2 and arg[0] == "1" and arg[1].isdigit():
            n = int(arg[1])
            vals = [f"{self.level:03d}"] + ["000"] * (n - 1)
            return f":R1{','.join(vals)}\r\n".encode()
        if cmd == "L" and arg[:1] == "1":
            first = arg[1:].split(",")[0]
            if len(first) != 3 or not first.isdigit():
                return f":R1{self.level:03d}\r\n".encode()
            v = int(first)
            if v > 255:
                return NAK
            self.level = v
            return ACK
        if cmd in ("O", "F") and arg == "1":
            self.on = cmd == "O"
            return ACK
        if cmd == "S" and not arg:
            self.eeprom = self.level
            return ACK
        return NAK


def create_light(cfg: dict):
    """설정(light 섹션)으로 조명 객체를 만든다. 아직 열지 않는다."""
    kind = cfg.get("kind", "mock")
    common = dict(channel=str(cfg.get("channel", "1")), level_limit=int(cfg.get("level_limit", 204)),
                  cmd_gap_s=float(cfg.get("cmd_gap_s", 0.03)), reply_timeout_s=float(cfg.get("reply_timeout_s", 0.3)))
    if kind == "dps":
        return DpsLight(serial_port_factory(cfg["port"], int(cfg.get("baud", 19200))), **common)
    if kind == "mock":
        fake = FakeDpsPort()
        light = DpsLight(lambda: _reopen(fake), **common)
        light.fake = fake  # type: ignore[attr-defined]
        return light
    raise ValueError(f"light.kind는 mock / dps: {kind}")


def _reopen(fake: FakeDpsPort) -> FakeDpsPort:
    fake.closed = False
    return fake
