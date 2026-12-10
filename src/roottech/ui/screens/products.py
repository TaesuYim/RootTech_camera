"""품목 화면 (docs/UI_설계.md 5장). 번호는 충진기 제품 No.(1~100)와 같게 쓴다."""

from __future__ import annotations

import copy

from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QVBoxLayout, QWidget

from roottech.storage import Product
from roottech.ui import widgets as W
from roottech.ui.context import AppContext
from roottech.ui.style import GAP, TOUCH

PER_PAGE = 4


class ProductsScreen(QWidget):
    def __init__(self, ctx: AppContext):
        super().__init__()
        self.ctx = ctx
        self.page = 0
        self.selected: int | None = ctx.products.current_no

        lay = QHBoxLayout(self)
        lay.setContentsMargins(24, 16, 24, 16)
        lay.setSpacing(GAP)

        left = QVBoxLayout()
        left.setSpacing(8)
        widths = [80, 0, 110, 100, 150]
        left.addWidget(W.header_row(["번호", "제품명", "품번", "제형", "최근 측정"], widths))
        self.rows = []
        for _ in range(PER_PAGE):
            b = W.RowButton(widths)
            b.clicked.connect(lambda _=False, b=b: self._pick(b))
            left.addWidget(b)
            self.rows.append(b)
        self.page_label = W.label("", "Muted")
        left.addWidget(self.page_label)
        left.addStretch(1)
        lay.addLayout(left, 1)

        nav = QVBoxLayout()
        nav.setSpacing(GAP)
        self.b_up = W.button("▲", w=TOUCH)
        self.b_down = W.button("▼", w=TOUCH)
        self.b_up.clicked.connect(lambda: self._go(-1))
        self.b_down.clicked.connect(lambda: self._go(1))
        nav.addWidget(self.b_up)
        nav.addStretch(1)
        nav.addWidget(self.b_down)
        lay.addLayout(nav)

        side = QGridLayout()
        side.setHorizontalSpacing(GAP)
        side.setVerticalSpacing(20)
        self.b_use = W.button("이 품목으로 운전", primary=True, w=330)
        self.b_new = W.button("새 품목", w=150)
        self.b_edit = W.button("수정", w=150)
        self.b_copy = W.button("복사", w=150)
        self.b_del = W.button("삭제", w=150)
        side.addWidget(self.b_use, 0, 0, 1, 2)
        side.addWidget(self.b_new, 1, 0)
        side.addWidget(self.b_edit, 1, 1)
        side.addWidget(self.b_copy, 2, 0)
        side.addWidget(self.b_del, 2, 1)
        self.admin_note = W.label("새 품목·수정·복사·삭제는\n관리자 잠금을 풀어야 합니다", "Muted")
        side.addWidget(self.admin_note, 3, 0, 1, 2)
        side.setRowStretch(4, 1)
        lay.addLayout(side)

        self.b_use.clicked.connect(self.use)
        self.b_new.clicked.connect(self.new)
        self.b_edit.clicked.connect(self.edit)
        self.b_copy.clicked.connect(self.copy)
        self.b_del.clicked.connect(self.delete)
        ctx.lock_changed.connect(lambda _: self.refresh())
        ctx.product_changed.connect(self.refresh)
        self.refresh()

    # ------------------------------------------------------------------
    def _list(self) -> list[Product]:
        return self.ctx.products.sorted()

    def _pages(self):
        return max(1, (len(self._list()) + PER_PAGE - 1) // PER_PAGE)

    def _go(self, d):
        self.page = min(max(self.page + d, 0), self._pages() - 1)
        self.refresh()

    def _pick(self, b):
        self.selected = b.property("no")
        self.refresh()

    def refresh(self):
        items = self._list()
        self.page = min(self.page, self._pages() - 1)
        start = self.page * PER_PAGE
        cur = self.ctx.products.current_no
        for i, b in enumerate(self.rows):
            k = start + i
            if k < len(items):
                p = items[k]
                mark = "▶ " if p.no == cur else ""
                last = p.last_measured[5:] if p.last_measured else "-"
                b.set_cells([f"{mark}{p.no}", p.name, p.part_no or "-", p.formulation or "-", last])
                b.setProperty("no", p.no)
                b.setChecked(p.no == self.selected)
                b.setVisible(True)
            else:
                b.setVisible(False)
        self.page_label.setText(f"{self.page + 1} / {self._pages()} 쪽   품목 {len(items)}개   ▶ 운전 중인 품목"
                                if items else "품목이 없습니다. 관리자 잠금을 풀고 [새 품목]을 누르세요")
        self.b_up.setEnabled(self.page > 0)
        self.b_down.setEnabled(self.page < self._pages() - 1)
        has = self.selected in self.ctx.products.products
        admin = self.ctx.unlocked
        self.b_use.setEnabled(has)
        self.b_new.setEnabled(admin)
        self.b_edit.setEnabled(admin and has)
        self.b_copy.setEnabled(admin and has)
        self.b_del.setEnabled(admin and has)
        self.admin_note.setVisible(not admin)

    # ------------------------------------------------------------------
    def use(self):
        if self.selected is None:
            return
        self.ctx.products.select(self.selected)
        self.ctx.product_changed.emit()
        p = self.ctx.products.current
        self.ctx.notice.emit(f"품목 {p.no} {p.name}(으)로 운전합니다")
        self.refresh()

    def new(self):
        no = self.ctx.products.free_no()
        if no is None:
            W.message(self, "새 품목", "품목 번호 1~100이 모두 쓰이고 있습니다")
            return
        self._edit_dialog(Product(no, ""), None)

    def edit(self):
        p = self.ctx.products.products.get(self.selected)
        if p:
            self._edit_dialog(copy.deepcopy(p), p.no)

    def copy(self):
        p = self.ctx.products.products.get(self.selected)
        no = self.ctx.products.free_no()
        if p and no:
            c = copy.deepcopy(p)
            c.no, c.last_measured = no, ""
            self._edit_dialog(c, None)

    def delete(self):
        p = self.ctx.products.products.get(self.selected)
        if p and W.confirm(self, "품목 삭제", f"{p.no}번 {p.name} 품목을 지웁니다.\n측정 이력은 남습니다.",
                           ok_text="삭제", danger=True):
            self.ctx.products.delete(p.no)
            self.selected = None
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
            self.ctx.product_changed.emit()
            break
        self.refresh()


class ProductEditDialog(W.TouchDialog):
    """품목 수정. 칸을 누르면 키패드·키보드가 뜬다. 항목이 많아 두 쪽으로 나눈다."""

    def __init__(self, parent, ctx: AppContext, p: Product):
        super().__init__(parent, 1260, 790)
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
        # 118 px 줄이 3개까지 들어가므로 4쪽으로 나눈다
        pages = [["no", "name", "part_no"], ["formulation", "memo"], ["ref_max_od", "ref_height", "ref_neck"],
                 ["light_level", "exposure_us"]]
        self.page_names = ["기본", "제형·메모", "기준 치수", "촬영"]
        head = QHBoxLayout()
        self.title = W.label("", "Title")
        head.addWidget(self.title, 1)
        self.page_btns = []
        for i, name in enumerate(self.page_names):
            b = W.button(name, w=170, checkable=True)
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
        cancel = W.button("취소", w=280)
        cancel.clicked.connect(self.reject)
        ok = W.button("저장", primary=True, w=280)
        ok.clicked.connect(self.accept)
        self.b_fill = W.button("마지막 측정값으로 채우기", w=400)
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

