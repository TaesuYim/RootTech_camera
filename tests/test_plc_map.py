import csv

import pytest

from roottech.config import REPO_ROOT
from roottech.plc_map import Conversion, Item, PlcMap, PlcMapError


def make(word_order="low_first", signed=True, d_offset=0):
    items = [
        Item("od", "외경", "D2100", 2100, "dword", 10, "mm", "to_plc", False, True),
        Item("no", "번호", "D2120", 2120, "word", 1, "", "from_plc", True, False),
    ]
    return PlcMap(Conversion(d_offset=d_offset, word_order=word_order, signed=signed), items)


def test_real_map_loads(plc_map):
    od = plc_map["container_od"]
    assert plc_map.register(od) == 2050
    assert od.nregs == 2 and od.hold and not od.assumed
    assert plc_map["nozzle_start_pos"].hold and plc_map["guide_auto"].assumed


def test_real_values_match_screen(plc_map):
    """2026-12-28 충진기 화면 값과 PLC에서 읽은 워드."""
    for key, words, shown in (("guide_pos", [802, 0], 80.2), ("nozzle_cur_pos", [100, 0], 10.0),
                              ("nozzle_start_pos", [1500, 0], 150.0), ("rise1_speed", [200, 0], 20.0),
                              ("container_od", [580, 0], 58.0), ("guide_target", [55712, 8], 58.0)):
        assert plc_map.decode(plc_map[key], words) == pytest.approx(shown), key


def test_dword_low_first():
    m = make()
    assert m.encode(m["od"], 52.3) == [523, 0]
    assert m.decode(m["od"], [523, 0]) == pytest.approx(52.3)


def test_dword_high_first_and_large():
    m = make("high_first")
    words = m.encode(m["od"], 7000.0)  # 70000 > 16비트
    assert words == [1, 70000 - 65536]
    assert m.decode(m["od"], words) == pytest.approx(7000.0)


def test_negative_signed_and_unsigned_reject():
    m = make()
    w = m.encode(m["od"], -1.5)
    assert m.decode(m["od"], w) == pytest.approx(-1.5)
    with pytest.raises(PlcMapError):
        make(signed=False).encode(m["od"], -1.0)


def test_d_offset():
    m = make(d_offset=2000)
    assert m.register(m["od"]) == 100


def test_overlap_detected():
    items = [Item("a", "a", "D10", 10, "dword", 1, "", None, False, False),
             Item("b", "b", "D11", 11, "word", 1, "", None, False, False)]
    with pytest.raises(PlcMapError):
        PlcMap(Conversion(), items)


def test_decimals():
    m = make()
    assert m["od"].decimals == 1 and m["no"].decimals == 0


def test_match_csv_agrees_with_map(plc_map):
    """docs/PLC_주소_매칭.csv의 주소·배율·자료형이 비전이 쓰는 맵과 같다."""
    with open(REPO_ROOT / "docs" / "PLC_주소_매칭.csv", encoding="utf-8-sig", newline="") as f:
        rows = {r["비전 항목(key)"]: r for r in csv.DictReader(f) if r["비전 항목(key)"]}
    assert set(rows) == {k for k, it in plc_map.items.items() if not it.assumed}
    for key, r in rows.items():
        it = plc_map[key]
        assert (r["찾은 주소"], float(r["배율"]), r["DATA 형식"]) == (it.addr, it.scale, "DOUBLE WORD"), key
