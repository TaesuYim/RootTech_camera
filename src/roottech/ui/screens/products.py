"""품목 화면 (docs/UI_설계.md 5장). 번호는 충진기 제품 No.(1~100)와 같게 쓴다."""

from __future__ import annotations

import copy

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from roottech.storage import Product
from roottech.ui import widgets as W
from roottech.ui.context import AppContext
from roottech.ui.style import GAP, GAP_TIGHT, TOUCH

COLS, ROWS = 3, 4
PER_PAGE = COLS * ROWS          # 12칸 (126 px 장갑 규칙 때문에 HMI의 30칸보다 적다)
PAGES = (100 + PER_PAGE - 1) // PER_PAGE


class ProductCell(QPushButton):
    """[번호 | 제품명] 한 칸. 충진기 HMI 품목 설정처럼 회색 번호 칸과 파란 이름 칸."""

    def __init__(self):
        super().__init__()
        self.setCheckable(True)
        self.setFocusPolicy(Qt.NoFocus)
        self.setFixedHeight(TOUCH)
        self.setStyleSheet("QPushButton { padding: 0; } QPushButton:checked { background: #ffd54f; }")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        lay.setSpacing(6)
        self.no = QLabel()
        self.no.setFixedWidth(54)
        self.no.setAlignment(Qt.AlignCenter)
        self.name = QLabel()
        self.name.setAlignment(Qt.AlignCenter)
        self.name.setWordWrap(True)
        for lb in (self.no, self.name):
            lb.setAttribute(Qt.WA_TransparentForMouseEvents)
        lay.addWidget(self.no)
        lay.addWidget(self.name, 1)

    def set_item(self, no: int, name: str | None, current: bool):
        self.setProperty("no", no)
        self.no.setText(str(no))
        self.no.setStyleSheet("background: #8f9295; color: white; font-size: 26px; font-weight: bold;"
                              "border: 2px solid #4a4d50;")
        if name is None:
            self.name.setText("(비어 있음)")
            self.name.setStyleSheet("background: #9a9ab8; color: #e6e6f0; font-size: 19px; border: 2px solid #4a4d50;")
        else:
            self.name.setText(("▶ " if current else "") + name)
            self.name.setStyleSheet(f"background: {'#00897b' if current else '#1515e6'}; color: white; "
                                    "font-size: 21px; font-weight: bold; border: 2px solid #000060;")


class ProductsScreen(QWidget):
    def __init__(self, ctx: AppContext):
        super().__init__()
        self.ctx = ctx
        cur = ctx.products.current_no
        self.page = (cur - 1) // PER_PAGE if cur else 0
        self.selected: int | None = cur

        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(GAP)

        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(GAP_TIGHT)
        self.cells: list[ProductCell] = []
        for i in range(PER_PAGE):
            c = ProductCell()
            c.clicked.connect(lambda _=False, c=c: self._pick(c))
            grid.addWidget(c, i % ROWS, i // ROWS)      # 세로로 번호가 이어진다 (HMI와 같음)
            self.cells.append(c)
        left = QVBoxLayout()
        left.addLayout(grid)
        left.addStretch(1)
        lay.addLayout(left, 1)

        side = QGridLayout()
        side.setHorizontalSpacing(GAP)
        side.setVerticalSpacing(GAP_TIGHT)
        self.b_up = W.button("▲", w=TOUCH)
        self.b_down = W.button("▼", w=TOUCH)
        for b in (self.b_up, self.b_down):
            b.setStyleSheet("font-size: 34px;")
        self.b_up.clicked.connect(lambda: self._go(-1))
        self.b_down.clicked.connect(lambda: self._go(1))
        self.b_use = W.button("운전 선택", primary=True, w=2 * TOUCH + GAP)
        self.b_edit = W.button("편집", w=TOUCH)
        self.b_del = W.button("삭제", w=TOUCH, danger=True)
        self.b_copy = W.button("기종\n복사", w=TOUCH)
        side.addWidget(self.b_up, 0, 0)
        side.addWidget(self.b_down, 0, 1)
        side.addWidget(self.b_use, 1, 0, 1, 2)
        side.addWidget(self.b_edit, 2, 0)
        side.addWidget(self.b_del, 2, 1)
        side.addWidget(self.b_copy, 3, 0)
        self.page_label = W.label("", "Muted", align=Qt.AlignCenter, wrap=True)
        self.page_label.setFixedSize(TOUCH, TOUCH)
        side.addWidget(self.page_label, 3, 1)
        side.setRowStretch(4, 1)
        lay.addLayout(side)

        self.b_use.clicked.connect(self.use)
        self.b_edit.clicked.connect(self.edit)
        self.b_copy.clicked.connect(self.copy)
        self.b_del.clicked.connect(self.delete)
        ctx.lock_changed.connect(lambda _: self.refresh())
        ctx.product_changed.connect(self.refresh)
        self.refresh()

    # ------------------------------------------------------------------
    def _go(self, d):
        self.page = min(max(self.page + d, 0), PAGES - 1)
        self.refresh()

    def _pick(self, c):
        self.selected = c.property("no")
        self.refresh()

    def refresh(self):
        prods = self.ctx.products.products
        cur = self.ctx.products.current_no
        start = self.page * PER_PAGE + 1
        for i, c in enumerate(self.cells):
            no = start + i
            c.setVisible(no <= 100)
            if no <= 100:
                p = prods.get(no)
                c.set_item(no, p.name if p else None, no == cur)
                c.setChecked(no == self.selected)
        end = min(start + PER_PAGE - 1, 100)
        self.page_label.setText(f"{start}~{end}번\n품목 {len(prods)}개")
        self.b_up.setEnabled(self.page > 0)
        self.b_down.setEnabled(self.page < PAGES - 1)
        has = self.selected in prods
        admin = self.ctx.unlocked
        self.b_use.setEnabled(has)
        self.b_edit.setEnabled(admin and self.selected is not None)
        self.b_edit.setText("편집" if has or self.selected is None else "새로")
        self.b_copy.setEnabled(admin and bool(prods))
        self.b_del.setEnabled(admin and has)

    # ------------------------------------------------------------------
    def use(self):
        if self.selected not in self.ctx.products.products:
            return
        self.ctx.products.select(self.selected)
        self.ctx.product_changed.emit()
        p = self.ctx.products.current
        self.ctx.notice.emit(f"품목 {p.no} {p.name}(으)로 운전합니다")
        self.refresh()

    def edit(self):
        if self.selected is None:
            return
        p = self.ctx.products.products.get(self.selected)
        if p:
            self._edit_dialog(copy.deepcopy(p), p.no)
        else:
            self._edit_dialog(Product(self.selected, ""), None)

    def copy(self):
        src = self.selected if self.selected in self.ctx.products.products else None
        dlg = CopyDialog(self, self.ctx, src)
        if dlg.exec() and dlg.done_no:
            self.selected = dlg.done_no
            self.page = (dlg.done_no - 1) // PER_PAGE
            self.ctx.product_changed.emit()
        self.refresh()

    def delete(self):
        p = self.ctx.products.products.get(self.selected)
        if p and W.confirm(self, "품목 삭제", f"{p.no}번 {p.name} 품목을 지웁니다.\n측정 이력은 남습니다.",
                           ok_text="삭제", danger=True):
            self.ctx.products.delete(p.no)
            self.ctx.product_changed.emit()
            self.refresh()

    def _edit_dialog(self, p: Product, old_no: int | None):
        dlg = ProductEditDialog(self, self.ctx, p)
        while dlg.exec():
            np = dlg.result_product()
            if not np.name:
                W.message(self, "품목", "제품명을 입력하세요")
                continue
            try:
                self.ctx.products.put(np, old_no)
            except ValueError as e:
                W.message(self, "품목", str(e))
                continue
            self.selected = np.no
            self.page = (np.no - 1) // PER_PAGE
            self.ctx.product_changed.emit()
            break
        self.refresh()


class CopyDialog(W.TouchDialog):
    """기종 복사 (충진기 HMI [기종 복사]와 같은 배치): 복사할 기종 ▶ 저장할 기종.

    제품명·품번·제형·기준 치수·밝기·노출·메모를 복사한다. 번호와 마지막 측정 시각은 복사하지 않는다.
    """

    def __init__(self, parent, ctx: AppContext, src: int | None):
        super().__init__(parent, 980, 640)
        self.ctx = ctx
        self.src = src
        self.dst = ctx.products.free_no()
        self.done_no: int | None = None
        self.body.addWidget(W.label("기종 복사", "Title"))
        panel = QWidget()
        panel.setAttribute(Qt.WA_StyledBackground, True)
        panel.setObjectName("CopyPanel")
        panel.setStyleSheet("#CopyPanel { background: #5b95a5; border: 2px solid #1d3a42; }")
        row = QHBoxLayout(panel)
        row.setContentsMargins(24, 18, 24, 18)
        row.setSpacing(GAP)
        self.b_src = W.in_box("", w=280, h=150, font=26)
        self.b_dst = W.in_box("", w=280, h=150, font=26)
        self.b_go = W.button("복사  ▶", primary=True, w=220, h=150)
        self.b_go.setStyleSheet("font-size: 30px;")
        row.addWidget(self.b_src)
        row.addStretch(1)
        row.addWidget(self.b_go)
        row.addStretch(1)
        row.addWidget(self.b_dst)
        self.body.addWidget(panel)
        self.info = W.label("", wrap=True)
        self.info.setStyleSheet("font-size: 20px;")
        self.body.addWidget(self.info, 1)
        bottom = QHBoxLayout()
        bottom.addStretch(1)
        close = W.button("닫기", w=240)
        close.clicked.connect(self.reject)
        bottom.addWidget(close)
        self.body.addLayout(bottom)
        self.b_src.clicked.connect(lambda: self._ask("src"))
        self.b_dst.clicked.connect(lambda: self._ask("dst"))
        self.b_go.clicked.connect(self._copy)
        self._show()

    def _name(self, no):
        p = self.ctx.products.products.get(no) if no else None
        return p.name if p else "(비어 있음)"

    def _show(self):
        self.b_src.setText(f"복사할 기종\n{self.src or '-'}\n{self._name(self.src)}")
        self.b_dst.setText(f"저장할 기종\n{self.dst or '-'}\n{self._name(self.dst)}")
        self.info.setText("1. 복사할 기종 번호를 누릅니다.\n2. 저장할 기종 번호를 누릅니다.\n"
                          "3. [복사 ▶]를 누르면 제품명·기준 치수·밝기·노출·메모가 복사됩니다.\n"
                          "   저장할 번호에 품목이 있으면 덮어쓰기 전에 한 번 더 묻습니다.")

    def _ask(self, which):
        cur = self.src if which == "src" else self.dst
        title = "복사할 기종 번호" if which == "src" else "저장할 기종 번호"
        v = W.ask_number(self, title, cur, decimals=0, lo=1, hi=100)
        if v is not None:
            setattr(self, which, int(v))
            self._show()

    def _copy(self):
        prods = self.ctx.products.products
        if self.src not in prods:
            W.message(self, "기종 복사", "복사할 기종 번호에 품목이 없습니다.")
            return
        if not self.dst or self.dst == self.src:
            W.message(self, "기종 복사", "저장할 기종 번호를 복사할 번호와 다르게 고르세요.")
            return
        if self.dst in prods and not W.confirm(
                self, "기종 복사", f"{self.dst}번 {prods[self.dst].name} 품목을 {self.src}번 내용으로 덮어씁니다.",
                ok_text="덮어쓰기", danger=True):
            return
        c = copy.deepcopy(prods[self.src])
        c.no, c.last_measured = self.dst, ""
        self.ctx.products.put(c, self.dst if self.dst in prods else None)
        self.done_no = self.dst
        self.ctx.notice.emit(f"기종 {self.src}번을 {self.dst}번으로 복사했습니다")
        self.accept()


class ProductEditDialog(W.TouchDialog):
    """품목 수정. 칸을 누르면 키패드·키보드가 뜬다. 항목이 많아 두 쪽으로 나눈다."""

    def __init__(self, parent, ctx: AppContext, p: Product):
        super().__init__(parent, 1010, 760)
        self.ctx, self.p = ctx, p
        limit = int(ctx.config["light"]["level_limit"])
        forms = [(f, f) for f in ctx.formulations.items] or [("(설정 화면에서 제형을 추가하세요)", "")]
        self.fields = {
            "no": W.ValueRow("번호 (충진기 제품 No.)", "number", p.no, decimals=0, lo=1, hi=100),
            "name": W.ValueRow("제품명", "text", p.name, max_len=10, note="충진기와 맞추려면 10자 이내"),
            "part_no": W.ValueRow("품번", "text", p.part_no, max_len=20),
            "formulation": W.ValueRow("제형", "choice", p.formulation, options=forms),
            "ref_max_od": W.ValueRow("기준 최대 외경", "number", p.ref_max_od, unit="mm", lo=0, hi=150),
            "ref_height": W.ValueRow("기준 전체 높이", "number", p.ref_height, unit="mm", lo=0, hi=250),
            "ref_neck": W.ValueRow("기준 입구 지름", "number", p.ref_neck, unit="mm", lo=0, hi=150),
            "light_level": W.ValueRow("조명 밝기", "number", p.light_level, decimals=0, lo=0, hi=limit, step=5,
                                      note=f"비우면 기본값. 최대 {limit}"),
            "exposure_us": W.ValueRow("카메라 노출 시간", "number", p.exposure_us, unit="µs", decimals=0, lo=20, hi=1000000,
                                      note="비우면 기본값"),
            "memo": W.ValueRow("메모", "text", p.memo, max_len=40),
        }
        # 126 px 줄이 3개까지 들어가므로 4쪽으로 나눈다
        pages = [["no", "name", "part_no"], ["formulation", "memo"], ["ref_max_od", "ref_height", "ref_neck"],
                 ["light_level", "exposure_us"]]
        self.page_names = ["기본", "제형·메모", "기준 치수", "촬영"]
        head = QHBoxLayout()
        self.title = W.label("", "Title")
        head.addWidget(self.title, 1)
        self.page_btns = []
        for i, name in enumerate(self.page_names):
            b = W.button(name, w=140, checkable=True)
            b.clicked.connect(lambda _=False, i=i: self._show(i))
            head.addWidget(b)
            self.page_btns.append(b)
        self.body.addLayout(head)
        self.page_widgets = []
        for keys in pages:
            w = QWidget()
            v = QVBoxLayout(w)
            v.setContentsMargins(0, 0, 0, 0)
            v.setSpacing(16)
            for k in keys:
                v.addWidget(self.fields[k])
            v.addStretch(1)
            self.body.addWidget(w, 1)
            self.page_widgets.append(w)
        row = QHBoxLayout()
        cancel = W.button("취소", w=220)
        cancel.clicked.connect(self.reject)
        ok = W.button("저장", primary=True, w=220)
        ok.clicked.connect(self.accept)
        self.b_fill = W.button("마지막 측정값으로\n채우기", w=300)
        self.b_fill.clicked.connect(self._fill_last)
        row.addWidget(cancel)
        row.addStretch(1)
        row.addWidget(self.b_fill)
        row.addStretch(1)
        row.addWidget(ok)
        self.body.addLayout(row)
        self._show(0)

    def _show(self, i):
        for k, w in enumerate(self.page_widgets):
            w.setVisible(k == i)
        for k, b in enumerate(self.page_btns):
            b.setChecked(k == i)
        self.title.setText(f"품목 편집 — {self.page_names[i]}")
        self.b_fill.setVisible(self.page_names[i] == "기준 치수")

    def _fill_last(self):
        rows = self.ctx.history.query(product_no=self.p.no)
        r = next((r for r in rows if r.max_od is not None), None)
        if r is None:
            W.message(self, "기준 치수", "이 품목의 측정 이력이 없습니다")
            return
        self.fields["ref_max_od"].set_value(round(r.max_od, 1))
        self.fields["ref_height"].set_value(round(r.height, 1) if r.height else None)
        self.fields["ref_neck"].set_value(round(r.neck_d, 1) if r.neck_d else None)

    def result_product(self) -> Product:
        p = copy.deepcopy(self.p)
        for k, f in self.fields.items():
            setattr(p, k, f.value())
        p.no = int(p.no)
        p.name = (p.name or "").strip()
        return p

