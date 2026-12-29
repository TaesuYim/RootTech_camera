"""PLC 주소 맵: 맵 파일 읽기, D주소 → 레지스터 번호, 값 ↔ 레지스터 변환.

비전 프로그램(devices/plc.py)과 PLC 시뮬레이터(plc_sim)가 이 모듈 하나를 같이 쓴다.
변환 규칙이 두 군데로 갈라지지 않게 하기 위해서다.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import yaml


class PlcMapError(ValueError):
    pass


@dataclass(frozen=True)
class Conversion:
    table: str = "holding"
    d_offset: int = 0
    word_order: str = "low_first"   # low_first: 하위 워드가 앞 주소
    signed: bool = True
    unit_id: int = 1


@dataclass(frozen=True)
class Item:
    key: str
    label: str
    addr: str            # "D2050"
    d: int               # 2050
    type: str            # "word" | "dword"
    scale: float         # 레지스터 값 = 변환값 × scale
    unit: str
    dir: str | None      # "to_plc" | "from_plc" | None(읽기만)
    assumed: bool        # 주소 자체가 가정
    hold: bool           # 실제 PLC 쓰기 보류 (업체 허락 전). 설정 plc.allow_write로 푼다

    @property
    def nregs(self) -> int:
        return 2 if self.type == "dword" else 1

    @property
    def restricted(self) -> bool:
        """실제 PLC에 기본으로 쓰지 않는 항목."""
        return self.assumed or self.hold

    @property
    def decimals(self) -> int:
        """표시 자릿수: scale 10 → 1자리."""
        s, n = self.scale, 0
        while s >= 10 - 1e-9 and n < 6:
            s /= 10
            n += 1
        return n


_ADDR_RE = re.compile(r"^D(\d+)$", re.IGNORECASE)


class PlcMap:
    def __init__(self, conversion: Conversion, items: list[Item]):
        self.conversion = conversion
        self.items: dict[str, Item] = {}
        for it in items:
            if it.key in self.items:
                raise PlcMapError(f"맵에 같은 key가 두 번 있습니다: {it.key}")
            self.items[it.key] = it
        if conversion.word_order not in ("low_first", "high_first"):
            raise PlcMapError(f"word_order는 low_first / high_first 중 하나: {conversion.word_order}")
        # 레지스터가 겹치는지 확인
        used: dict[int, str] = {}
        for it in self.items.values():
            for r in self.registers_of(it):
                if r < 0 or r > 0xFFFF:
                    raise PlcMapError(f"{it.addr}의 레지스터 번호가 범위 밖입니다: {r}")
                if r in used:
                    raise PlcMapError(f"{it.addr}와 {used[r]}의 레지스터가 겹칩니다 ({r})")
                used[r] = it.addr

    # ---- 주소 ----
    def register(self, item: Item) -> int:
        return item.d - self.conversion.d_offset

    def registers_of(self, item: Item) -> list[int]:
        r = self.register(item)
        return list(range(r, r + item.nregs))

    def all_registers(self) -> set[int]:
        return {r for it in self.items.values() for r in self.registers_of(it)}

    def item_at(self, reg: int) -> Item | None:
        for it in self.items.values():
            if reg in self.registers_of(it):
                return it
        return None

    def __getitem__(self, key: str) -> Item:
        try:
            return self.items[key]
        except KeyError:
            raise PlcMapError(f"맵에 없는 항목: {key}") from None

    # ---- 값 변환 ----
    def to_raw(self, item: Item, value: float) -> int:
        raw = round(value * item.scale)
        bits = 32 if item.type == "dword" else 16
        if self.conversion.signed:
            lo, hi = -(1 << (bits - 1)), (1 << (bits - 1)) - 1
        else:
            lo, hi = 0, (1 << bits) - 1
        if not lo <= raw <= hi:
            raise PlcMapError(f"{item.label}: 값 {value}이(가) {bits}비트 범위를 벗어납니다")
        return raw

    def from_raw(self, item: Item, raw: int) -> float:
        return raw / item.scale

    def raw_to_words(self, item: Item, raw: int) -> list[int]:
        if item.type == "word":
            return [raw & 0xFFFF]
        u = raw & 0xFFFFFFFF
        lo, hi = u & 0xFFFF, (u >> 16) & 0xFFFF
        return [lo, hi] if self.conversion.word_order == "low_first" else [hi, lo]

    def words_to_raw(self, item: Item, words: list[int]) -> int:
        if len(words) != item.nregs:
            raise PlcMapError(f"{item.label}: 워드 {item.nregs}개가 필요합니다 ({len(words)}개 받음)")
        if item.type == "word":
            u, bits = words[0] & 0xFFFF, 16
        else:
            a, b = words[0] & 0xFFFF, words[1] & 0xFFFF
            lo, hi = (a, b) if self.conversion.word_order == "low_first" else (b, a)
            u, bits = (hi << 16) | lo, 32
        if self.conversion.signed and u >= 1 << (bits - 1):
            u -= 1 << bits
        return u

    def encode(self, item: Item, value: float) -> list[int]:
        return self.raw_to_words(item, self.to_raw(item, value))

    def decode(self, item: Item, words: list[int]) -> float:
        return self.from_raw(item, self.words_to_raw(item, words))

    def format_value(self, item: Item, value: float | None) -> str:
        if value is None:
            return "-"
        return f"{value:.{item.decimals}f}"


def parse_addr(addr: str) -> int:
    m = _ADDR_RE.match(str(addr).strip())
    if not m:
        raise PlcMapError(f"D주소 형식이 아닙니다: {addr} (예: D2050)")
    return int(m.group(1))


def load_plc_map(path: str | Path) -> PlcMap:
    path = Path(path)
    with open(path, encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    conv_data = data.get("conversion") or {}
    conv = Conversion(
        table=str(conv_data.get("table", "holding")),
        d_offset=int(conv_data.get("d_offset", 0)),
        word_order=str(conv_data.get("word_order", "low_first")),
        signed=bool(conv_data.get("signed", True)),
        unit_id=int(conv_data.get("unit_id", 1)),
    )
    if conv.table != "holding":
        raise PlcMapError("지금은 table: holding 만 지원합니다")
    items = []
    for raw in data.get("items") or []:
        t = str(raw.get("type", "dword")).lower()
        if t not in ("word", "dword"):
            raise PlcMapError(f"{raw.get('key')}: type은 word / dword")
        d = raw.get("dir")
        if d not in (None, "to_plc", "from_plc"):
            raise PlcMapError(f"{raw.get('key')}: dir은 to_plc / from_plc")
        scale = float(raw.get("scale", 1))
        if scale <= 0:
            raise PlcMapError(f"{raw.get('key')}: scale은 0보다 커야 합니다")
        items.append(Item(
            key=str(raw["key"]),
            label=str(raw.get("label", raw["key"])),
            addr=str(raw["addr"]).upper(),
            d=parse_addr(raw["addr"]),
            type=t,
            scale=scale,
            unit=str(raw.get("unit", "") or ""),
            dir=d,
            assumed=bool(raw.get("assumed", False)),
            hold=bool(raw.get("hold", False)),
        ))
    return PlcMap(conv, items)
