import pytest

from roottech.plc_map import Conversion, Item, PlcMap, PlcMapError


def make(word_order="low_first", signed=True, d_offset=0):
    items = [
        Item("od", "외경", "D2100", 2100, "dword", 10, "mm", "to_plc", False, True),
        Item("no", "번호", "D2120", 2120, "word", 1, "", "from_plc", True, False),
    ]
    return PlcMap(Conversion(d_offset=d_offset, word_order=word_order, signed=signed), items)


def test_real_map_loads(plc_map):
    od = plc_map["container_od"]
    assert plc_map.register(od) == 2100
    assert od.nregs == 2 and od.assumed_scale and not od.assumed
    assert plc_map["nozzle_start_pos"].assumed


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
