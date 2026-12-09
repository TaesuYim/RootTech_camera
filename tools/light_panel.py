"""조명 컨트롤러(선시스템 DPS-0212) 수동 조절 창.

장비 설치·확인용 임시 도구다. 본 프로그램의 조명 모듈은 프로젝트 구조를 정한 뒤 따로 만든다.
통신 형식은 docs/조명컨트롤러_통신정리.md 7.1장의 실물 시험 결과를 따른다.

실행:
    .venv/bin/python tools/light_panel.py                  # /dev/serial/by-id/ 에 포트가 하나면 자동 선택
    .venv/bin/python tools/light_panel.py --port /dev/serial/by-id/usb-FTDI_...

안전:
- 밝기는 최대 255의 80 %인 204까지만 보낸다.
- :B(통신 속도 변경)는 보내지 않는다.
- :S(EEPROM 저장)는 저장 버튼을 누르고 확인 창에서 승인했을 때만 보낸다.
- 창을 닫아도 조명 상태는 바꾸지 않는다.
"""

import argparse
import glob
import sys
import time

import serial
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QApplication,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QSlider,
    QVBoxLayout,
    QWidget,
)

BAUD = 19200
CHANNEL = "1"           # 이 컨트롤러는 채널 1만 설정된다 (채널 1이 출력 2개를 함께 구동)
LEVEL_LIMIT = 204       # 최대 255의 80 %
CMD_GAP_S = 0.03        # 명령 사이 간격 (매뉴얼 권장 20 ms 이상)
REPLY_TIMEOUT_S = 0.3   # 실물 응답은 5~10 ms
ACK, NAK = b"\x06", b"\x15"


class DpsError(Exception):
    pass


class Dps:
    """DPS 컨트롤러 RS-232 명령.

    응답: 성공 0x06, 거부 0x15 (각 1바이트, CR LF 없음). 데이터(:R, :V)는 CR LF로 끝나는 줄.
    켜짐·꺼짐 상태는 컨트롤러에서 읽을 수 없다.
    """

    def __init__(self, port: str):
        self.ser = serial.Serial(port, BAUD, bytesize=8, parity="N", stopbits=1, timeout=0.02)
        self._last = 0.0
        time.sleep(0.1)
        self.ser.reset_input_buffer()

    def close(self):
        self.ser.close()

    def _send(self, text: str) -> bytes:
        wait = self._last + CMD_GAP_S - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        self.ser.reset_input_buffer()
        self.ser.write(text.encode("ascii") + b"\r\n")
        self.ser.flush()
        buf = bytearray()
        deadline = time.monotonic() + REPLY_TIMEOUT_S
        while time.monotonic() < deadline:
            buf += self.ser.read(64)
            if buf[:1] in (ACK, NAK) or buf.endswith(b"\r\n"):
                break
        self._last = time.monotonic()
        return bytes(buf)

    def _expect_ack(self, text: str):
        r = self._send(text)
        if r[:1] == ACK:
            return
        if r[:1] == NAK:
            raise DpsError(f"{text} 거부됨 (NAK)")
        if not r:
            raise DpsError(f"{text} 응답 없음")
        raise DpsError(f"{text} 예상 밖 응답 {r!r}")

    def version(self) -> str:
        r = self._send(":V")
        if not (r.startswith(b":") and r.endswith(b"\r\n")):
            raise DpsError(f":V 응답 이상 {r!r}")
        v = r[1:-2].decode("ascii", "replace")
        return f"{v[0]}.{v[1:]}" if len(v) == 2 else v

    def read_level(self) -> int:
        r = self._send(f":R{CHANNEL}1")
        head = f":R{CHANNEL}".encode()
        if not (r.startswith(head) and r.endswith(b"\r\n")):
            raise DpsError(f"밝기 읽기 응답 이상 {r!r}")
        return int(r[len(head):-2].split(b",")[0])

    def set_level(self, level: int):
        if not 0 <= level <= LEVEL_LIMIT:
            raise ValueError(f"밝기 {level}은 0~{LEVEL_LIMIT} 밖")
        self._expect_ack(f":L{CHANNEL}{level:03d}")   # 반드시 3자리

    def on(self):
        self._expect_ack(f":O{CHANNEL}")

    def off(self):
        self._expect_ack(f":F{CHANNEL}")

    def save(self):
        self._expect_ack(":S")


def find_port() -> str:
    ports = sorted(glob.glob("/dev/serial/by-id/*"))
    if len(ports) == 1:
        return ports[0]
    if not ports:
        sys.exit("/dev/serial/by-id/ 에 시리얼 포트가 없습니다. USB-RS232 케이블을 확인하세요.")
    sys.exit("시리얼 포트가 여러 개입니다. --port 로 고르세요:\n  " + "\n  ".join(ports))


class Panel(QWidget):
    def __init__(self, port: str):
        super().__init__()
        self.port = port
        self.dps: Dps | None = None
        self.pending: int | None = None
        self.send_timer = QTimer(self, singleShot=True, interval=80)
        self.send_timer.timeout.connect(self._flush_level)

        self.setWindowTitle("조명 조절 (DPS-0212)")
        self.setStyleSheet(
            "QWidget { font-size: 18px; }"
            "QPushButton { min-height: 56px; padding: 0 14px; }"
            "QSlider { min-height: 48px; }"
        )

        self.conn_label = QLabel()
        self.state_label = QLabel()
        self.state_label.setAlignment(Qt.AlignCenter)
        self.level_label = QLabel()
        self.level_label.setAlignment(Qt.AlignCenter)
        self.level_label.setStyleSheet("font-size: 40px; font-weight: bold;")
        self.msg_label = QLabel()
        self.msg_label.setWordWrap(True)

        self.on_btn = QPushButton("켜기")
        self.off_btn = QPushButton("끄기")
        self.on_btn.setStyleSheet("font-size: 24px; min-height: 80px;")
        self.off_btn.setStyleSheet("font-size: 24px; min-height: 80px;")
        self.on_btn.clicked.connect(lambda: self._switch(True))
        self.off_btn.clicked.connect(lambda: self._switch(False))

        self.slider = QSlider(Qt.Horizontal)
        self.slider.setRange(0, LEVEL_LIMIT)
        self.slider.valueChanged.connect(self._on_slider)

        step_row = QHBoxLayout()
        self.step_btns = []
        for d in (-10, -1, +1, +10):
            b = QPushButton(f"{d:+d}")
            b.clicked.connect(lambda _=False, d=d: self.slider.setValue(self.slider.value() + d))
            step_row.addWidget(b)
            self.step_btns.append(b)

        self.read_btn = QPushButton("다시 읽기")
        self.read_btn.clicked.connect(self._read_level)
        self.save_btn = QPushButton("컨트롤러에 저장")
        self.save_btn.clicked.connect(self._save)
        self.reconnect_btn = QPushButton("다시 연결")
        self.reconnect_btn.clicked.connect(self.connect_dps)

        onoff = QGridLayout()
        onoff.addWidget(self.on_btn, 0, 0)
        onoff.addWidget(self.off_btn, 0, 1)

        tools_row = QHBoxLayout()
        tools_row.addWidget(self.read_btn)
        tools_row.addWidget(self.save_btn)
        tools_row.addWidget(self.reconnect_btn)

        lay = QVBoxLayout(self)
        lay.addWidget(self.conn_label)
        lay.addLayout(onoff)
        lay.addWidget(self.state_label)
        lay.addSpacing(10)
        lay.addWidget(self.level_label)
        lay.addWidget(self.slider)
        lay.addLayout(step_row)
        lay.addSpacing(10)
        lay.addLayout(tools_row)
        lay.addWidget(self.msg_label)
        self.resize(560, 520)

        self._set_state(None)
        self.connect_dps()

    # --- 연결 ---
    def connect_dps(self):
        if self.dps:
            self.dps.close()
            self.dps = None
        try:
            self.dps = Dps(self.port)
            ver = self.dps.version()
            self.conn_label.setText(f"연결됨 · 버전 {ver} · {self.port.rsplit('/', 1)[-1]}")
            self._enable(True)
            self._read_level()
        except (serial.SerialException, OSError, DpsError) as e:
            self._disconnected(e)

    def _disconnected(self, err):
        if self.dps:
            try:
                self.dps.close()
            except Exception:
                pass
        self.dps = None
        self.conn_label.setText("연결 안 됨")
        self._msg(f"통신 오류: {err}", error=True)
        self._enable(False)

    def _enable(self, ok: bool):
        for w in (self.on_btn, self.off_btn, self.slider, self.read_btn, self.save_btn, *self.step_btns):
            w.setEnabled(ok)
        self.reconnect_btn.setEnabled(True)

    def _call(self, name: str, *args):
        """Dps 메서드 실행. (성공 여부, 결과)를 돌려주고, 실패 내용은 화면에 표시한다."""
        if not self.dps:
            return False, None
        try:
            return True, getattr(self.dps, name)(*args)
        except DpsError as e:
            self._msg(str(e), error=True)
        except (serial.SerialException, OSError) as e:
            self._disconnected(e)
        return False, None

    # --- 동작 ---
    def _switch(self, on: bool):
        ok, _ = self._call("on" if on else "off")
        if ok:
            self._set_state(on)
            self._msg("켰습니다" if on else "껐습니다")

    def _on_slider(self, v: int):
        self.level_label.setText(f"밝기 {v} / {LEVEL_LIMIT}")
        self.pending = v
        if not self.send_timer.isActive():   # 드래그 중에도 80 ms마다 최신 값만 보낸다
            self.send_timer.start()

    def _flush_level(self):
        if self.pending is None:
            return
        v, self.pending = self.pending, None
        ok, _ = self._call("set_level", v)
        if ok:
            self._msg(f"밝기 설정: {v}")
        if self.pending is not None:
            self.send_timer.start()

    def _read_level(self):
        ok, v = self._call("read_level")
        if not ok:
            return
        self.slider.blockSignals(True)
        self.slider.setValue(min(v, LEVEL_LIMIT))
        self.slider.blockSignals(False)
        self.level_label.setText(f"밝기 {v} / {LEVEL_LIMIT}")
        if v > LEVEL_LIMIT:
            self._msg(f"컨트롤러 값({v})이 상한({LEVEL_LIMIT})보다 큽니다. 앞면 다이얼로 바뀐 것 같습니다. "
                      "슬라이더를 움직이면 상한 안의 값으로 바뀝니다.", error=True)
        else:
            self._msg(f"컨트롤러 밝기 읽음: {v}")

    def _save(self):
        v = self.slider.value()
        ans = QMessageBox.question(
            self, "컨트롤러에 저장",
            f"지금 밝기({v})를 컨트롤러 EEPROM에 저장합니다.\n"
            "저장하면 컨트롤러 전원을 껐다 켜도 이 밝기로 켜집니다.\n\n저장할까요?",
        )
        if ans != QMessageBox.Yes:
            return
        ok, _ = self._call("save")
        if ok:
            self._msg(f"저장했습니다: 밝기 {v}")

    # --- 표시 ---
    def _set_state(self, on: bool | None):
        if on is None:
            self.state_label.setText("상태: 모름 (컨트롤러에서 읽을 수 없음. 켜기·끄기를 누르면 표시)")
            self.state_label.setStyleSheet("color: gray;")
        elif on:
            self.state_label.setText("상태: 켜짐")
            self.state_label.setStyleSheet("color: green; font-weight: bold;")
        else:
            self.state_label.setText("상태: 꺼짐")
            self.state_label.setStyleSheet("color: #b00; font-weight: bold;")

    def _msg(self, text: str, error: bool = False):
        self.msg_label.setText(text)
        self.msg_label.setStyleSheet("color: #b00;" if error else "color: black;")

    def closeEvent(self, e):
        self.send_timer.stop()
        if self.pending is not None and self.dps:
            self._flush_level()
        if self.dps:
            self.dps.close()
        super().closeEvent(e)


def main():
    ap = argparse.ArgumentParser(description="DPS 조명 컨트롤러 수동 조절 창")
    ap.add_argument("--port", help="시리얼 포트 (기본: /dev/serial/by-id/ 에 하나뿐인 포트)")
    args = ap.parse_args()
    port = args.port or find_port()
    app = QApplication(sys.argv)
    w = Panel(port)
    w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
