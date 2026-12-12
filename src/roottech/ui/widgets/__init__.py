"""장갑으로 쓰는 공통 위젯과 대화 상자 (docs/UI_설계.md 2장).

- 누르는 대상 118 px 이상, 사이 간격 30 px
- 숫자는 화면 숫자 키패드, 글자는 화면 키보드(두벌식), 값 조절은 − / +
- 위험한 동작의 [확인]과 [취소]는 서로 멀리 둔다

화면 코드는 `from roottech.ui import widgets as W` 후 W.confirm(...)처럼 부른다.
테스트에서 이 함수들을 바꿔 끼워 대화 상자 없이 흐름을 시험한다.
"""

from __future__ import annotations

from PySide6.QtCore import QPointF, Qt, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from roottech.ui.hangul import HangulComposer
from roottech.ui.style import BG, BG_DOT, GAP, TOUCH


def button(text: str, *, primary=False, danger=False, w: int | None = None, h: int | None = None,
           checkable=False, row=False) -> QPushButton:
    """장갑용 버튼. 높이는 기본 126 px(20 mm). w를 주면 폭도 고정, 안 주면 가로로 늘어난다."""
    b = QPushButton(text)
    b.setFocusPolicy(Qt.NoFocus)
    if primary:
        b.setProperty("primary", True)
    if danger:
        b.setProperty("danger", True)
    if row:
        b.setProperty("row", True)
    if checkable:
        b.setCheckable(True)
    b.setFixedHeight(h or TOUCH)
    if w:
        b.setFixedWidth(w)
    else:
        b.setMinimumWidth(TOUCH)
        b.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
    return b


def label(text: str = "", obj: str | None = None, wrap=False, align=None) -> QLabel:
    lb = QLabel(text)
    if obj:
        lb.setObjectName(obj)
    lb.setWordWrap(wrap)
    if align is not None:
        lb.setAlignment(align)
    return lb


# ====================================================================== 산업용 칸 (충진기 HMI 모양)
def in_box(text: str = "", *, w: int | None = None, h: int | None = None, font: int | None = None) -> QPushButton:
    """파란 칸: 눌러서 값을 바꾸는 곳. 누르는 대상이라 높이 126 px 이상."""
    b = button(text, w=w, h=h)
    b.setProperty("inbox", True)
    if font:
        b.setStyleSheet(f"font-size: {font}px;")
    return b


def out_box(text: str = "-", *, big=False, w: int | None = None, h: int | None = None, align=None) -> QLabel:
    """검은 칸: 읽기 전용 현재값 (측정값, PLC에서 읽은 값)."""
    lb = label(text, "OutBoxBig" if big else "OutBox", align=align or (Qt.AlignRight | Qt.AlignVCenter))
    if w:
        lb.setFixedWidth(w)
    if h:
        lb.setFixedHeight(h)
    return lb


def cell(text: str = "", *, head=False, w: int | None = None, h: int | None = None, align=None) -> QLabel:
    """표 칸 (회색, 가는 테두리). head=True는 머리 칸."""
    lb = label(text, "HeadCell" if head else "Cell", align=align or Qt.AlignCenter)
    if w:
        lb.setFixedWidth(w)
    if h:
        lb.setFixedHeight(h)
    return lb


def name_tag(text: str, *, blue=False, w: int | None = None, h: int | None = None) -> QLabel:
    """연두(또는 하늘) 이름표 칸."""
    lb = label(text, "NameTagBlue" if blue else "NameTag", align=Qt.AlignCenter, wrap=True)
    if w:
        lb.setFixedWidth(w)
    if h:
        lb.setFixedHeight(h)
    return lb


class DottedBackground(QWidget):
    """HMI 화면처럼 회색 바탕에 점 격자를 그린다. 화면들은 이 위에 놓인다."""

    STEP = 14

    def paintEvent(self, _):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(BG))
        p.setPen(QColor(BG_DOT))
        for y in range(self.STEP // 2, self.height(), self.STEP):
            for x in range(self.STEP // 2, self.width(), self.STEP):
                p.drawPoint(QPointF(x, y))


class TouchDialog(QDialog):
    """테두리 없는 모달 창. 부모 창 가운데에 뜬다."""

    def __init__(self, parent: QWidget | None, width: int = 900, height: int = 560):
        super().__init__(parent)
        self.setWindowFlags(Qt.Dialog | Qt.FramelessWindowHint)
        self.setModal(True)
        self.setFixedSize(width, height)
        self.frame = QFrame(self)
        self.frame.setObjectName("DialogFrame")
        self.frame.setGeometry(0, 0, width, height)
        self.body = QVBoxLayout(self.frame)
        self.body.setContentsMargins(30, 24, 30, 24)
        self.body.setSpacing(20)

    def showEvent(self, e):
        p = self.parentWidget()
        if p is not None:
            top = p.window()
            c = top.geometry().center()
            self.move(c.x() - self.width() // 2, c.y() - self.height() // 2)
        super().showEvent(e)


# ====================================================================== 확인·알림
class ConfirmDialog(TouchDialog):
    def __init__(self, parent, title: str, text: str, ok_text="확인", cancel_text="취소", danger=False):
        super().__init__(parent, 960, 480)
        self.body.addWidget(label(title, "Title"))
        t = label(text, wrap=True)
        t.setStyleSheet("font-size: 24px;")
        self.body.addWidget(t, 1)
        row = QHBoxLayout()
        self.ok = button(ok_text, primary=not danger, danger=danger, w=300, h=130)
        self.cancel = button(cancel_text, w=300, h=130)
        # 확인과 취소를 양 끝에 둔다
        row.addWidget(self.cancel)
        row.addStretch(1)
        row.addWidget(self.ok)
        self.body.addLayout(row)
        self.ok.clicked.connect(self.accept)
        self.cancel.clicked.connect(self.reject)


class MessageDialog(TouchDialog):
    def __init__(self, parent, title: str, text: str):
        super().__init__(parent, 880, 440)
        self.body.addWidget(label(title, "Title"))
        t = label(text, wrap=True)
        t.setStyleSheet("font-size: 24px;")
        self.body.addWidget(t, 1)
        row = QHBoxLayout()
        row.addStretch(1)
        b = button("닫기", w=240)
        b.clicked.connect(self.accept)
        row.addWidget(b)
        self.body.addLayout(row)


class ChoiceDialog(TouchDialog):
    """보기 중에서 하나를 고른다. 보기가 많으면 ▲ ▼로 넘긴다."""

    PER_PAGE = 4

    def __init__(self, parent, title: str, options: list[tuple[str, object]], current=None):
        super().__init__(parent, 900, 690)
        self.options = options
        self.value = None
        self.page = 0
        if current is not None:
            for i, (_, v) in enumerate(options):
                if v == current:
                    self.page = i // self.PER_PAGE
        self.body.setContentsMargins(24, 16, 24, 16)
        self.body.setSpacing(12)
        self.body.addWidget(label(title, "Title"))
        mid = QHBoxLayout()
        col = QVBoxLayout()
        col.setSpacing(14)
        self.slots = []
        for _ in range(self.PER_PAGE):
            b = button("", row=True)
            b.clicked.connect(lambda _=False, b=b: self._pick(b))
            col.addWidget(b)
            self.slots.append(b)
        col.addStretch(1)
        mid.addLayout(col, 1)
        # 오른쪽 세로줄: ▲ · ▼ · 취소 (보기 4줄과 같은 높이에 들어간다)
        nav = QVBoxLayout()
        nav.setSpacing(14)
        self.up = button("▲", w=180)
        self.down = button("▼", w=180)
        self.up.clicked.connect(lambda: self._go(-1))
        self.down.clicked.connect(lambda: self._go(1))
        cancel = button("취소", w=180)
        cancel.clicked.connect(self.reject)
        nav.addWidget(self.up)
        nav.addWidget(self.down)
        nav.addStretch(1)
        nav.addWidget(cancel)
        mid.addSpacing(GAP)
        mid.addLayout(nav)
        self.body.addLayout(mid, 1)
        self.current = current
        self._fill()

    def _pages(self):
        return max(1, (len(self.options) + self.PER_PAGE - 1) // self.PER_PAGE)

    def _go(self, d):
        self.page = min(max(self.page + d, 0), self._pages() - 1)
        self._fill()

    def _fill(self):
        start = self.page * self.PER_PAGE
        for i, b in enumerate(self.slots):
            k = start + i
            if k < len(self.options):
                text, v = self.options[k]
                b.setText(("● " if v == self.current else "   ") + text)
                b.setProperty("value_index", k)
                b.setVisible(True)
            else:
                b.setVisible(False)
        self.up.setEnabled(self.page > 0)
        self.down.setEnabled(self.page < self._pages() - 1)

    def _pick(self, b):
        self.value = self.options[b.property("value_index")][1]
        self.accept()


# ====================================================================== 숫자 키패드
class NumpadDialog(TouchDialog):
    def __init__(self, parent, title: str, value: str = "", decimals: int = 1, lo: float | None = None,
                 hi: float | None = None, allow_negative=False, dots=False, password=False, max_len=12):
        super().__init__(parent, 960, 740)
        self.decimals, self.lo, self.hi = decimals, lo, hi
        self.dots = dots          # IP 주소처럼 점을 여러 번 쓸 수 있게
        self.password = password
        self.max_len = max_len
        self.text = "" if password else str(value)
        self.fresh = not password   # 처음 누르는 숫자는 기존 값을 지우고 새로 쓴다
        self.value = None

        head = QHBoxLayout()
        head.addWidget(label(title, "Title"), 1)
        rng = []
        if lo is not None and hi is not None:
            rng.append(f"범위 {lo:g} ~ {hi:g}")
        head.addWidget(label("  ".join(rng), "Muted"))
        self.body.setContentsMargins(24, 14, 24, 14)
        self.body.setSpacing(10)
        self.body.addLayout(head)
        self.display = QLineEdit()
        self.display.setReadOnly(True)
        self.display.setAlignment(Qt.AlignRight)
        self.display.setStyleSheet("font-size: 40px;")
        self.display.setFixedHeight(70)
        self.body.addWidget(self.display)
        self.err = label("")
        self.err.setStyleSheet("color: #c62828; font-size: 19px;")
        self.err.setFixedHeight(24)
        self.body.addWidget(self.err)

        grid = QGridLayout()
        grid.setHorizontalSpacing(GAP)
        grid.setVerticalSpacing(12)
        keys = ["7", "8", "9", "4", "5", "6", "1", "2", "3"]
        for i, k in enumerate(keys):
            b = button(k, w=170)
            b.setStyleSheet("font-size: 34px;")
            b.clicked.connect(lambda _=False, k=k: self._key(k))
            grid.addWidget(b, i // 3, i % 3)
        extra = "." if (decimals > 0 or dots) else ""
        neg = "−" if allow_negative else ""
        b0 = button("0", w=170)
        b0.setStyleSheet("font-size: 34px;")
        b0.clicked.connect(lambda: self._key("0"))
        grid.addWidget(b0, 3, 1)
        if extra:
            bd = button(".", w=170)
            bd.setStyleSheet("font-size: 34px;")
            bd.clicked.connect(lambda: self._key("."))
            grid.addWidget(bd, 3, 0)
        if neg:
            bn = button("−", w=170)
            bn.setStyleSheet("font-size: 34px;")
            bn.clicked.connect(lambda: self._key("-"))
            grid.addWidget(bn, 3, 2)
        side = QVBoxLayout()
        side.setSpacing(12)
        bs = button("⌫ 지우기", w=240)
        bs.clicked.connect(lambda: self._key("back"))
        bc = button("모두 지우기", w=240)
        bc.clicked.connect(lambda: self._key("clear"))
        cancel = button("취소", w=240)
        cancel.clicked.connect(self.reject)
        ok = button("입력", primary=True, w=240)
        ok.clicked.connect(self._ok)
        side.addWidget(bs)
        side.addWidget(bc)
        side.addStretch(1)
        side.addWidget(cancel)
        side.addWidget(ok)
        row = QHBoxLayout()
        row.addLayout(grid)
        row.addSpacing(GAP)
        row.addLayout(side)
        self.body.addLayout(row, 1)
        self._show()

    def _show(self):
        self.display.setText("●" * len(self.text) if self.password else self.text)

    def _key(self, k):
        self.err.setText("")
        if self.fresh and k not in ("back",):
            self.text = ""
        self.fresh = False
        if k == "back":
            self.text = self.text[:-1]
        elif k == "clear":
            self.text = ""
        elif k == "-":
            self.text = self.text[1:] if self.text.startswith("-") else "-" + self.text
        elif k == ".":
            if self.dots or "." not in self.text:
                self.text += "." if self.text else "0."
        elif len(self.text) < self.max_len:
            if "." in self.text and not self.dots and len(self.text.split(".")[1]) >= self.decimals:
                return
            self.text += k
        self._show()

    def _ok(self):
        if self.dots or self.password:
            self.value = self.text
            self.accept()
            return
        try:
            v = float(self.text)
        except ValueError:
            self.err.setText("숫자를 입력하세요")
            return
        if (self.lo is not None and v < self.lo) or (self.hi is not None and v > self.hi):
            self.err.setText(f"{self.lo:g} ~ {self.hi:g} 사이로 입력하세요")
            return
        self.value = v if self.decimals > 0 else int(round(v))
        self.accept()


# ====================================================================== 글자 키보드 (두벌식)
HANGUL_ROWS = ["ㅂㅈㄷㄱㅅㅛㅕㅑㅐㅔ", "ㅁㄴㅇㄹㅎㅗㅓㅏㅣ", "ㅋㅌㅊㅍㅠㅜㅡ"]
HANGUL_SHIFT = {"ㅂ": "ㅃ", "ㅈ": "ㅉ", "ㄷ": "ㄸ", "ㄱ": "ㄲ", "ㅅ": "ㅆ", "ㅐ": "ㅒ", "ㅔ": "ㅖ"}
LATIN_ROWS = ["qwertyuiop", "asdfghjkl", "zxcvbnm"]
SYMBOL_ROWS = ["1234567890", "-_.()/+&#", "%,:@ml"]


class KeyboardDialog(TouchDialog):
    """한글·영문·숫자 화면 키보드.

    키는 88 × 100 px(약 14 × 16 mm), 간격 10 px다. 1024 폭에 한 줄 10개를 놓아야 해서 장갑 규칙(126 px, 간격 32 px)보다 작다.
    관리자만 품목 이름을 넣을 때 쓰므로 예외로 둔다. 불편하면 USB 키보드를 꽂아 바로 입력할 수 있다.
    """

    KW, KH, KG = 88, 100, 10

    def __init__(self, parent, title: str, value: str = "", max_len: int = 20):
        super().__init__(parent, 1020, 760)
        self.max_len = max_len
        self.comp = HangulComposer(value)
        self.mode = "ko"
        self.shift = False
        self.value = None

        head = QHBoxLayout()
        head.addWidget(label(title, "Title"))
        self.count = label("", "Muted")
        head.addStretch(1)
        head.addWidget(self.count)
        self.body.setContentsMargins(14, 14, 14, 14)
        self.body.setSpacing(10)
        self.body.addLayout(head)
        self.display = QLineEdit()
        self.display.setStyleSheet("font-size: 34px;")
        self.display.setFixedHeight(66)
        self.display.textEdited.connect(self._typed)   # USB 키보드로 바로 칠 때
        self.body.addWidget(self.display)

        self.rows: list[list[QPushButton]] = []
        self.grid = QVBoxLayout()
        self.grid.setSpacing(self.KG)
        for _ in range(3):
            row = QHBoxLayout()
            row.setSpacing(self.KG)
            row.addStretch(1)
            keys = []
            for _ in range(10):
                b = button("", w=self.KW, h=self.KH)
                b.setStyleSheet("font-size: 30px; padding: 0;")
                b.clicked.connect(lambda _=False, b=b: self._press(b.text()))
                row.addWidget(b)
                keys.append(b)
            row.addStretch(1)
            self.grid.addLayout(row)
            self.rows.append(keys)
        self.body.addLayout(self.grid)

        bottom = QHBoxLayout()
        bottom.setSpacing(self.KG)
        small = "font-size: 24px;"
        self.b_shift = button("⇧ 쌍자음", w=170, h=self.KH)
        self.b_shift.setStyleSheet(small)
        self.b_shift.clicked.connect(self._toggle_shift)
        self.b_mode = button("", w=170, h=self.KH)
        self.b_mode.setStyleSheet(small)
        self.b_mode.clicked.connect(self._next_mode)
        b_space = button("띄어쓰기", w=300, h=self.KH)
        b_space.setStyleSheet(small)
        b_space.clicked.connect(lambda: self._press(" "))
        b_back = button("⌫", w=150, h=self.KH)
        b_back.setStyleSheet("font-size: 34px;")
        b_back.clicked.connect(self._back)
        bottom.addWidget(self.b_shift)
        bottom.addWidget(self.b_mode)
        bottom.addWidget(b_space)
        bottom.addWidget(b_back)
        bottom.addStretch(1)
        self.body.addLayout(bottom)

        last = QHBoxLayout()
        cancel = button("취소", w=240)
        cancel.clicked.connect(self.reject)
        ok = button("입력", primary=True, w=240)
        ok.clicked.connect(self._ok)
        last.addWidget(cancel)
        last.addStretch(1)
        last.addWidget(ok)
        self.body.addLayout(last)
        self._layout_keys()
        self._show()

    def _layout_keys(self):
        rows = {"ko": HANGUL_ROWS, "en": LATIN_ROWS, "sym": SYMBOL_ROWS}[self.mode]
        for keys, chars in zip(self.rows, rows):
            for i, b in enumerate(keys):
                if i < len(chars):
                    ch = chars[i]
                    if self.shift:
                        ch = HANGUL_SHIFT.get(ch, ch.upper() if self.mode == "en" else ch)
                    b.setText(ch)
                    b.setVisible(True)
                else:
                    b.setVisible(False)
        self.b_mode.setText({"ko": "한 → 영", "en": "영 → 123", "sym": "123 → 한"}[self.mode])
        self.b_shift.setText("⇧ 대문자" if self.mode == "en" else "⇧ 쌍자음")
        self.b_shift.setEnabled(self.mode != "sym")
        self.b_shift.setChecked(self.shift)

    def _show(self):
        t = self.comp.text()
        self.display.setText(t)
        self.count.setText(f"{len(t)} / {self.max_len}자")

    def _typed(self, text):
        self.comp = HangulComposer(text[: self.max_len])

    def _press(self, ch):
        if len(self.comp.text()) >= self.max_len and not self.comp.composing():
            return
        self.comp.input(ch)
        if self.shift:
            self.shift = False
            self._layout_keys()
        self._show()

    def _back(self):
        self.comp.backspace()
        self._show()

    def _toggle_shift(self):
        self.shift = not self.shift
        self._layout_keys()

    def _next_mode(self):
        self.comp.commit()
        self.mode = {"ko": "en", "en": "sym", "sym": "ko"}[self.mode]
        self.shift = False
        self._layout_keys()

    def _ok(self):
        self.comp.commit()
        self.value = self.comp.text().strip()[: self.max_len]
        self.accept()


# ====================================================================== 값 칸 (설정·품목 편집용)
class ValueRow(QWidget):
    """[이름]  [값 버튼]  (− +). 값 버튼을 누르면 키패드·키보드·선택 창이 뜬다."""

    changed = Signal(object)

    def __init__(self, title: str, kind: str = "number", value=None, *, unit: str = "", decimals: int = 1,
                 lo=None, hi=None, step=None, options: list[tuple[str, object]] | None = None,
                 max_len: int = 20, readonly=False, dots=False, note: str = ""):
        super().__init__()
        self.title, self.kind, self.unit, self.decimals = title, kind, unit, decimals
        self.lo, self.hi, self.step, self.options = lo, hi, step, options or []
        self.max_len, self.readonly, self.dots = max_len, readonly, dots
        self._value = value
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(GAP)
        left = QVBoxLayout()
        left.setSpacing(0)
        left.addStretch(1)
        left.addWidget(label(title, wrap=True))
        if note:
            n = label(note, "Muted", wrap=True)
            n.setStyleSheet("font-size: 16px;")
            left.addWidget(n)
        left.addStretch(1)
        lay.addLayout(left, 1)
        # −/+ 버튼이 있는 줄은 값 칸을 좁힌다 (1024 폭에 들어가게)
        self.btn = in_box("", w=220 if step else 320, font=26)
        self.btn.clicked.connect(self.edit)
        self.btn.setEnabled(not readonly)
        lay.addWidget(self.btn)
        self.minus = self.plus = None
        if step:
            self.minus = button("−", w=TOUCH)
            self.plus = button("+", w=TOUCH)
            self.minus.setStyleSheet("font-size: 36px;")
            self.plus.setStyleSheet("font-size: 36px;")
            self.minus.clicked.connect(lambda: self._bump(-1))
            self.plus.clicked.connect(lambda: self._bump(1))
            self.minus.setEnabled(not readonly)
            self.plus.setEnabled(not readonly)
            lay.addWidget(self.minus)
            lay.addWidget(self.plus)
        self._show()
        self.setFixedHeight(TOUCH)

    def value(self):
        return self._value

    def set_value(self, v):
        self._value = v
        self._show()

    def _show(self):
        v = self._value
        if self.kind == "choice":
            text = next((t for t, val in self.options if val == v), str(v) if v is not None else "-")
        elif self.kind == "number":
            text = "-" if v is None else (f"{v:.{self.decimals}f}" if self.decimals else f"{int(v)}")
            if self.unit and v is not None:
                text += f" {self.unit}"
        else:
            text = v or "-"
        self.btn.setText(text)

    def _bump(self, d):
        v = (self._value or 0) + d * self.step
        if self.lo is not None:
            v = max(self.lo, v)
        if self.hi is not None:
            v = min(self.hi, v)
        v = round(v, self.decimals) if self.decimals else int(round(v))
        self.set_value(v)
        self.changed.emit(v)

    def edit(self):
        from roottech.ui import widgets as W
        if self.kind == "number":
            v = W.ask_number(self, self.title, self._value, decimals=self.decimals, lo=self.lo, hi=self.hi)
        elif self.kind == "choice":
            v = W.ask_choice(self, self.title, self.options, self._value)
        elif self.kind == "ip":
            v = W.ask_number(self, self.title, self._value, dots=True)
        else:
            v = W.ask_text(self, self.title, self._value or "", self.max_len)
        if v is not None:
            self.set_value(v)
            self.changed.emit(v)


# ====================================================================== 함수 (테스트에서 바꿔 끼움)
def confirm(parent, title: str, text: str, ok_text="확인", danger=False) -> bool:
    return ConfirmDialog(parent, title, text, ok_text, danger=danger).exec() == QDialog.Accepted


def message(parent, title: str, text: str) -> None:
    MessageDialog(parent, title, text).exec()


def ask_number(parent, title, value=None, decimals=1, lo=None, hi=None, dots=False, password=False):
    if value is None:
        shown = ""
    elif dots or isinstance(value, str):
        shown = str(value)
    else:
        shown = f"{value:.{decimals}f}" if decimals else str(int(value))
    d = NumpadDialog(parent, title, shown, decimals, lo, hi, dots=dots, password=password)
    return d.value if d.exec() == QDialog.Accepted else None


def ask_text(parent, title, value="", max_len=20):
    d = KeyboardDialog(parent, title, value, max_len)
    return d.value if d.exec() == QDialog.Accepted else None


def ask_choice(parent, title, options, current=None):
    d = ChoiceDialog(parent, title, options, current)
    return d.value if d.exec() == QDialog.Accepted else None


def ask_password(parent, title="관리자 비밀번호") -> str | None:
    d = NumpadDialog(parent, title, decimals=0, password=True, max_len=4)
    return d.value if d.exec() == QDialog.Accepted else None


# ====================================================================== 표 한 줄 버튼 (품목·이력 목록)
class RowButton(QPushButton):
    """누를 수 있는 목록 한 줄. 열마다 폭을 정한 글자 칸이 있다."""

    def __init__(self, widths: list[int], height: int = TOUCH, font: int = 24):
        super().__init__()
        self.setProperty("row", True)
        self.setCheckable(True)
        self.setFocusPolicy(Qt.NoFocus)
        self.setFixedHeight(height)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(16, 0, 10, 0)
        lay.setSpacing(10)
        self.cells: list[QLabel] = []
        for i, w in enumerate(widths):
            lb = QLabel()
            lb.setAttribute(Qt.WA_TransparentForMouseEvents)
            lb.setStyleSheet(f"background: transparent; font-size: {font}px;")
            if w > 0:
                lb.setFixedWidth(w)
            lay.addWidget(lb, 0 if w > 0 else 1)
            self.cells.append(lb)

    def set_cells(self, texts: list[str]) -> None:
        for lb, t in zip(self.cells, texts):
            lb.setText(t)


def header_row(titles: list[str], widths: list[int]) -> QWidget:
    w = QWidget()
    lay = QHBoxLayout(w)
    lay.setContentsMargins(18, 0, 12, 0)
    lay.setSpacing(10)
    for t, width in zip(titles, widths):
        lb = label(t, "Muted")
        if width > 0:
            lb.setFixedWidth(width)
        lay.addWidget(lb, 0 if width > 0 else 1)
    return w
