"""설정 화면 (관리자, docs/UI_설계.md 7장). 바꾼 값은 [저장]을 눌러야 config/app.local.yaml에 저장된다."""

from __future__ import annotations

import glob

from PySide6.QtWidgets import QApplication, QGridLayout, QHBoxLayout, QStackedWidget, QVBoxLayout, QWidget

import roottech
from roottech.plc_map import load_plc_map
from roottech.ui import widgets as W
from roottech.ui.context import AppContext
from roottech.ui.style import GAP


class Section(QWidget):
    """설정 한 묶음: 제목 + 값 칸·버튼 줄 최대 4개 (126 px 줄이 본문 높이 584에 4개까지 들어간다).

    save_key가 있으면 왼쪽 [저장] 버튼이 이 묶음의 값을 app.local.yaml의 그 섹션에 저장한다.
    """

    def __init__(self, title: str, save_key: str | None = None, before=None):
        super().__init__()
        self.save_key, self.before = save_key, before
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(0, 0, 0, 0)
        self.lay.setSpacing(6)
        head = QHBoxLayout()
        t = W.label(title, "Title")
        t.setFixedHeight(30)
        head.addWidget(t)
        self.note = W.label("", "Muted")
        head.addWidget(self.note, 1)
        self.saved = W.label("", "Muted")
        head.addWidget(self.saved)
        self.lay.addLayout(head)
        self.rows: dict[str, W.ValueRow] = {}

    def add(self, key: str, row: W.ValueRow) -> W.ValueRow:
        self.rows[key] = row
        row.changed.connect(lambda _: self.saved.setText("저장 안 됨"))
        self.lay.addWidget(row)
        return row

    def values(self) -> dict:
        return {k: r.value() for k, r in self.rows.items() if not r.readonly}


class SettingsScreen(QWidget):
    SECTIONS = [("camera", "카메라"), ("light", "조명"), ("plc", "PLC"), ("measure", "측정"),
                ("forms", "제형"), ("system", "시스템")]

    def __init__(self, ctx: AppContext):
        super().__init__()
        self.ctx = ctx
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(24)
        nav = QVBoxLayout()
        grid = QGridLayout()
        grid.setHorizontalSpacing(16)
        grid.setVerticalSpacing(16)
        self.nav_btns = {}
        for i, (key, name) in enumerate(self.SECTIONS):
            b = W.button(name, w=130, checkable=True)
            b.clicked.connect(lambda _=False, k=key: self.show_section(k))
            grid.addWidget(b, i // 2, i % 2)
            self.nav_btns[key] = b
        nav.addLayout(grid)
        nav.addStretch(1)
        self.b_save = W.button("저장", primary=True, w=2 * 130 + 16)
        self.b_save.clicked.connect(self.save)
        nav.addWidget(self.b_save)
        lay.addLayout(nav)
        self.stack = QStackedWidget()
        lay.addWidget(self.stack, 1)
        self.pages: dict[str, QWidget] = {}
        self.current = "camera"
        ctx.notice.connect(self._on_notice)
        ctx.device_changed.connect(self._plc_status)
        self.build()
        self.show_section("camera")

    # ------------------------------------------------------------------ 만들기
    def build(self):
        while self.stack.count():
            w = self.stack.widget(0)
            self.stack.removeWidget(w)
            w.deleteLater()
        cfg = self.ctx.config
        self.pages = {
            "camera": self._camera(cfg["camera"]),
            "light": self._light(cfg["light"]),
            "plc": self._plc(cfg["plc"]),
            "measure": self._measure(cfg["measure"]),
            "forms": self._forms(),
            "system": self._system(),
        }
        for w in self.pages.values():
            self.stack.addWidget(w)

    def show_section(self, key: str):
        for k, b in self.nav_btns.items():
            b.setChecked(k == key)
        self.current = key
        sec = self.pages[key]
        self.stack.setCurrentWidget(sec)
        self.b_save.setEnabled(sec.save_key is not None)
        self.b_save.setText("저장" if sec.save_key else "저장 (바로 반영됨)")

    def save(self):
        sec = self.stack.currentWidget()
        if not sec.save_key:
            return
        vals = sec.values()
        if sec.before and not sec.before(vals):
            return
        self.ctx.config.save_local(sec.save_key, vals)
        self.ctx.apply_config()
        sec.saved.setText("저장됨")

    def set_active(self, on: bool):
        if on:
            self.ctx.dev.req_live.emit(False, False)
            self.build()           # 저장된 설정을 다시 보여 준다
            self.show_section(self.current)

    def _on_notice(self, text: str):
        sec = self.pages.get("light")
        if sec is not None and ("조명" in text or "밝기" in text):
            sec.note.setText("  " + text)

    # 모의 장치(모의 카메라·모의 조명·PLC 시뮬레이터)는 고르는 칸을 숨긴다 (2026-12-14 사용자: 이제 쓸 일이 거의 없음).
    # 테스트·개발에서는 config/app.local.yaml에 적어 쓴다. 모의 장치를 쓰고 있을 때만 칸을 보여 실제 장치로 되돌릴 수 있게 한다.
    def _camera(self, c):
        sec = Section("카메라", "camera")
        if c["kind"] != "mvs":
            sec.add("kind", W.ValueRow("카메라 종류", "choice", c["kind"],
                                       options=[("Hikrobot (MVS SDK)", "mvs"), ("모의 (개발용)", "sim")],
                                       note="모의 카메라를 쓰는 중입니다"))
        sec.add("exposure_us", W.ValueRow("노출 시간", "number", c["exposure_us"], unit="µs", decimals=0,
                                          lo=20, hi=1000000, step=500))
        sec.add("gain_db", W.ValueRow("게인", "number", c["gain_db"], unit="dB", decimals=1, lo=0, hi=24, step=1))
        sec.add("rotate", W.ValueRow("영상 회전 (시계 방향)", "choice", c["rotate"],
                                     options=[("0°", 0), ("90°", 90), ("180°", 180), ("270°", 270)]))
        sec.lay.addStretch(1)
        return sec

    def _light(self, c):
        sec = Section("조명", "light")
        limit = int(c["level_limit"])
        if c["kind"] != "dps":
            sec.add("kind", W.ValueRow("조명 컨트롤러", "choice", c["kind"],
                                       options=[("DPS-0212 (RS-232)", "dps"), ("모의 (개발용)", "mock")],
                                       note="모의 조명을 쓰는 중입니다"))
        ports = sorted(glob.glob("/dev/serial/by-id/*"))
        opts = [(_port_label(p), p) for p in ports]
        if c["port"] not in ports:
            opts.append((_port_label(c["port"]) + " (없음)", c["port"]))
        sec.add("port", W.ValueRow("포트", "choice", c["port"], options=opts))
        sec.add("level", W.ValueRow("기본 밝기", "number", int(c["level"]), decimals=0, lo=0, hi=limit, step=5,
                                    note=f"0~{limit} (최대 255의 80 %)"))
        row = QHBoxLayout()
        row.setSpacing(GAP)
        on = W.button("켜기")
        off = W.button("끄기")
        send = W.button("밝기 보내기")
        save = W.button("컨트롤러에 저장")
        on.clicked.connect(lambda: self.ctx.dev.req_light.emit("on", None))
        off.clicked.connect(lambda: self.ctx.dev.req_light.emit("off", None))
        send.clicked.connect(lambda: self.ctx.dev.req_light.emit("level", sec.rows["level"].value()))

        def eeprom():
            if W.confirm(self, "컨트롤러에 저장 (:S)",
                         "지금 밝기를 컨트롤러 EEPROM에 저장합니다. 전원을 껐다 켜도 이 밝기로 켜집니다.\n"
                         "EEPROM은 쓰기 횟수에 한계가 있으니 필요할 때만 누르세요.", ok_text="저장"):
                self.ctx.dev.req_light.emit("save", None)
        save.clicked.connect(eeprom)
        for b in (on, off, send, save):
            row.addWidget(b)
        sec.lay.addLayout(row)
        sec.lay.addStretch(1)
        return sec

    def _plc(self, c):
        def before(vals):
            if vals.get("mode") == "real" and self.ctx.config["plc"]["mode"] != "real":
                return W.confirm(self, "실제 충진기 PLC",
                                 "실제 충진기 PLC에 연결합니다.\n\n주소 맵에서 배율·주소가 가정인 항목(지금 D2100 포함)은 "
                                 "업체 확인 전까지 쓰지 않습니다.", ok_text="연결")
            return True

        sec = Section("PLC", "plc", before)
        if c["mode"] != "real":
            sec.add("mode", W.ValueRow("연결 대상", "choice", c["mode"],
                                       options=[("실제 충진기 PLC", "real"), ("시뮬레이터 (개발용)", "sim")],
                                       note="시뮬레이터에 연결하는 중입니다"))
        sec.add("host", W.ValueRow("IP 주소", "ip", c["host"]))
        sec.add("port", W.ValueRow("포트", "number", int(c["port"]), decimals=0, lo=1, hi=65535,
                                   note="충진기 PLC는 502"))
        try:
            m = load_plc_map(self.ctx.config.resolve_path(c["map"]))
            info = f"국번 {m.conversion.unit_id}, d_offset {m.conversion.d_offset}, {m.conversion.word_order}"
        except Exception as e:
            info = f"맵 오류: {e}"
        sec.note.setText(f"  맵 {c['map']} ({info})")
        row = QHBoxLayout()
        row.setSpacing(GAP)
        test = W.button("연결 시험", w=220)
        test.clicked.connect(self._plc_test)
        row.addWidget(test)
        self.plc_msg = W.label(self.ctx.states["plc"].detail, wrap=True)
        row.addWidget(self.plc_msg, 1)
        sec.lay.addLayout(row)
        sec.lay.addStretch(1)
        return sec

    def _plc_test(self):
        self.plc_msg.setText("시험 중…")
        self.ctx.plc.req_test.emit()

    def _plc_status(self):
        if "plc" in self.pages:
            self.plc_msg.setText(self.ctx.states["plc"].detail)

    def _measure(self, c):
        sec = Section("측정", "measure")
        sec.add("guide_height_mm", W.ValueRow("가이드 높이", "number", c["guide_height_mm"], unit="mm", lo=5, hi=150,
                                              step=1, note="가이드가 용기를 잡는 높이 (업체 답 전 임시 30)"))
        sec.add("pin_check", W.ValueRow("측정마다 기준 핀 확인", "choice", c.get("pin_check", "off"),
                                        options=[("안 함", "off"), ("결과만 표시", "warn"), ("실패면 전송 막음", "block")],
                                        note="핀은 셋업 때 기준용. 경고·차단 기준(%)은 app.yaml"))
        sec.add("center_depth", W.ValueRow("용기 거리 구하는 방법", "choice", c.get("center_depth", "rod"),
                                           options=[("측정마다 기준 봉", "rod"), ("보정 때 값", "fixed")],
                                           note="봉이 항상 화면에 보이면 '측정마다 기준 봉' (카메라가 밀려도 따라감)"))
        sec.add("image_keep", W.ValueRow("이미지 보관 건수", "number", int(c["image_keep"]), decimals=0, lo=10, hi=5000, step=50))
        sec.lay.addStretch(1)
        return sec

    def _forms(self):
        sec = Section("제형")
        items = self.ctx.formulations.items
        self.form_list = W.label("", wrap=True)
        sec.lay.addWidget(self.form_list)
        row = QHBoxLayout()
        row.setSpacing(GAP)
        add = W.button("추가", w=200)
        rm = W.button("지우기", w=200)
        row.addWidget(add)
        row.addWidget(rm)
        row.addStretch(1)
        sec.lay.addLayout(row)

        def show():
            self.form_list.setText("  ·  ".join(items) if items else "제형이 없습니다. [추가]로 넣으세요")

        def do_add():
            t = W.ask_text(self, "제형 이름", "", 12)
            if t and t not in items:
                items.append(t)
                self.ctx.formulations.save()
                show()

        def do_rm():
            if not items:
                return
            v = W.ask_choice(self, "지울 제형", [(t, t) for t in items])
            if v and W.confirm(self, "제형 지우기", f"'{v}'을(를) 지웁니다. 이 제형을 쓰는 품목의 값은 그대로 남습니다.",
                               ok_text="지우기", danger=True):
                items.remove(v)
                self.ctx.formulations.save()
                show()
        add.clicked.connect(do_add)
        rm.clicked.connect(do_rm)
        show()
        sec.lay.addStretch(1)
        return sec

    def _system(self):
        sec = Section("시스템")
        sec.lay.addWidget(W.label(f"프로그램 버전 {roottech.__version__}"))
        sec.lay.addWidget(W.label(f"데이터 폴더 {self.ctx.config.data_dir}", "Muted"))
        sec.lay.addWidget(W.label(f"설정 파일 {self.ctx.config.local_path}", "Muted"))
        cam = self.ctx.dev.camera
        if self.ctx.config["camera"]["kind"] == "sim" and cam is not None and hasattr(cam, "samples"):
            opts = [(s.name, i) for i, s in enumerate(cam.samples)] + [("용기 없음", -1)]
            sample = W.ValueRow("모의 용기 (개발용)", "choice", cam.index if cam.present else -1, options=opts,
                                note="모의 카메라에 보이는 용기를 바꿉니다 (저장 안 함)")

            def pick(v):
                cam.present = v != -1
                if v != -1:
                    cam.select(v)
            sample.changed.connect(pick)
            sec.lay.addWidget(sample)

        row = QHBoxLayout()
        row.setSpacing(GAP)
        pw = W.button("관리자 비밀번호\n변경", w=260)
        quit_b = W.button("프로그램 종료", danger=True, w=260)
        row.addWidget(pw)
        row.addStretch(1)
        row.addWidget(quit_b)
        sec.lay.addStretch(1)
        sec.lay.addLayout(row)

        def change_pw():
            old = W.ask_password(self, "지금 비밀번호")
            if old is None:
                return
            if not self.ctx.admin.check(old):
                W.message(self, "비밀번호", "지금 비밀번호가 맞지 않습니다")
                return
            p1 = W.ask_password(self, "새 비밀번호 (숫자 4자리)")
            p2 = W.ask_password(self, "새 비밀번호 한 번 더") if p1 else None
            if not p1 or p1 != p2 or len(p1) != 4:
                W.message(self, "비밀번호", "두 번 입력한 값이 다르거나 4자리가 아닙니다")
                return
            self.ctx.admin.set_password(p1)
            W.message(self, "비밀번호", "바꿨습니다")

        def quit_app():
            if W.confirm(self, "프로그램 종료", "측정 프로그램을 끝냅니다.", ok_text="종료", danger=True):
                self.window().close()
                QApplication.quit()
        pw.clicked.connect(change_pw)
        quit_b.clicked.connect(quit_app)
        return sec


def _port_label(path: str) -> str:
    """/dev/serial/by-id/usb-FTDI_USB_Serial_Converter_FTCHMP8Q-if00-port0 → FTDI_USB…FTCHMP8Q"""
    name = path.split("/")[-1].removeprefix("usb-").removesuffix("-if00-port0")
    return name if len(name) <= 22 else name[:8] + "…" + name[-12:]
