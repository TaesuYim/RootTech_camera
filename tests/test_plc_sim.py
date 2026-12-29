"""PLC 시뮬레이터와 비전 쪽 PLC 클라이언트 (docs/PLC_시뮬레이터_사양.md 7장)."""

import time
from dataclasses import replace

import pytest
from pymodbus.client import ModbusTcpClient

from roottech.devices.plc import PlcClient, PlcError, PlcWriteRefused


def wait_until(cond, timeout=3.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.02)
    return False


@pytest.fixture
def client(plc_sim, plc_map):
    host, port, _ = plc_sim
    c = PlcClient(plc_map, host, port, mode="sim", timeout_s=0.5)
    assert c.connect()
    yield c
    c.close()


def test_write_container_od(client, plc_sim):
    _, _, sim = plc_sim
    back = client.write("container_od", 52.3)
    assert back == pytest.approx(52.3)
    assert sim.get_register(2050) == 523 and sim.get_register(2051) == 0
    assert client.read("container_od") == pytest.approx(52.3)


def test_guide_moves(client, plc_sim):
    _, _, sim = plc_sim
    client.write("container_od", 52.3)
    assert wait_until(lambda: abs(client.read("guide_pos") - 52.3) < 0.05)


def test_guide_auto_off(client, plc_sim):
    _, _, sim = plc_sim
    sim.set("guide_auto", 0)
    client.write("container_od", 70.0)
    time.sleep(0.3)
    assert client.read("guide_target") == pytest.approx(50.0)
    assert client.read("guide_pos") == pytest.approx(50.0)
    assert client.read("guide_auto") == 0


def test_out_of_range_not_moved(client, plc_sim):
    _, _, sim = plc_sim
    client.write("container_od", 150.0)
    time.sleep(0.2)
    assert sim.get("guide_pos") == pytest.approx(50.0)
    assert any("범위 밖" in w for w in sim.warnings)


def test_no_fc06_and_no_half_write(client, plc_sim):
    _, _, sim = plc_sim
    client.write("container_od", 61.2)
    client.read("guide_pos")
    assert sim.requests(fc=6) == []
    assert not any("한 워드만" in w for w in sim.warnings)


def test_fc06_rejected(plc_sim):
    host, port, sim = plc_sim
    raw = ModbusTcpClient(host, port=port, timeout=0.5, retries=0)
    assert raw.connect()
    rr = raw.write_register(2050, 1)
    assert rr.isError() and rr.exception_code == 1
    raw.close()
    assert sim.get_register(2050) != 1


def test_half_dword_warns(plc_sim):
    host, port, sim = plc_sim
    raw = ModbusTcpClient(host, port=port, timeout=0.5, retries=0)
    assert raw.connect()
    assert not raw.write_registers(2050, [5]).isError()
    raw.close()
    assert any("한 워드만" in w for w in sim.warnings)


def test_unmapped_address(plc_sim):
    host, port, _ = plc_sim
    raw = ModbusTcpClient(host, port=port, timeout=0.5, retries=0)
    assert raw.connect()
    rr = raw.read_holding_registers(2100, count=2)      # 업체 맵의 옛 주소
    assert rr.isError() and rr.exception_code == 2
    raw.close()


def test_input_registers_same(plc_sim):
    host, port, _ = plc_sim
    raw = ModbusTcpClient(host, port=port, timeout=0.5, retries=0)
    assert raw.connect()
    assert raw.read_input_registers(120, count=2).registers == raw.read_holding_registers(120, count=2).registers == [500, 0]
    raw.close()


def test_reconnect_after_disconnect(client, plc_sim):
    """연결을 끊어도 다음 요청 몇 번 안에 다시 읽힌다 (오류가 나면 connect()로 다시 맺는다)."""
    _, _, sim = plc_sim
    assert wait_until(lambda: sim.client_count == 1)
    sim.disconnect_clients()
    assert wait_until(lambda: sim.client_count == 0)
    value = None
    for _ in range(5):
        try:
            value = client.read("guide_pos")
            break
        except PlcError:
            client.connect()
    assert value == pytest.approx(50.0)
    assert any("연결 끊김" in w for w in sim.warnings)


def test_server_restart(client, plc_sim):
    _, _, sim = plc_sim
    sim.stop_server()
    assert not client.connect()
    sim.start_server()
    assert client.connect()


def test_no_response_timeout(client, plc_sim):
    _, _, sim = plc_sim
    sim.set_no_response(1.0)
    t = time.monotonic()
    with pytest.raises(PlcError, match="실패"):
        client.read("guide_pos")
    assert time.monotonic() - t < 2.0
    time.sleep(1.0)
    assert client.connect()
    assert client.read("guide_pos") == pytest.approx(50.0)


def test_delay(client, plc_sim):
    _, _, sim = plc_sim
    sim.set_delay(200)
    t = time.monotonic()
    client.read("guide_pos")
    assert time.monotonic() - t >= 0.19


def test_write_reject(client, plc_sim):
    _, _, sim = plc_sim
    sim.set_reject_write("container_od")
    with pytest.raises(PlcError, match="예외 04"):
        client.write("container_od", 52.3)


def test_guide_stuck(client, plc_sim):
    _, _, sim = plc_sim
    sim.set_guide_stuck(True)
    client.write("container_od", 70.0)
    time.sleep(0.3)
    assert client.read("guide_target") == pytest.approx(70.0)      # 목표만 바뀜
    assert client.read("guide_pos") == pytest.approx(50.0)


def test_real_mode_refuses_hold_and_assumed(plc_sim, plc_map):
    """실제 PLC 모드: hold 항목은 읽기만 하고, 주소가 가정인 항목은 읽지도 않는다."""
    host, port, sim = plc_sim
    c = PlcClient(plc_map, host, port, mode="real", timeout_s=0.5)
    assert c.connect()
    for key in ("container_od", "rise1_speed", "nozzle_start_pos"):
        with pytest.raises(PlcWriteRefused, match="업체 확인 전"):
            c.write(key, 10.0)
    assert c.read("model_no") is None
    assert c.read("guide_pos") == pytest.approx(50.0) and c.read("nozzle_start_pos") == pytest.approx(150.0)
    assert sim.requests(fc=16) == []
    c.close()


def test_real_mode_allow_write(plc_sim, plc_map):
    """allow_write에 적은 hold 항목만 쓴다. 주소가 가정인 항목은 적어도 막는다."""
    host, port, sim = plc_sim
    c = PlcClient(plc_map, host, port, mode="real", timeout_s=0.5, allow_write=["container_od", "guide_auto"])
    assert c.connect()
    assert c.write("container_od", 52.3) == pytest.approx(52.3)
    for key in ("rise1_speed", "rise2_speed", "rise3_speed", "nozzle_start_pos", "guide_auto"):
        with pytest.raises(PlcWriteRefused):
            c.write(key, 1.0)
    guess = replace(plc_map["container_od"], assumed=True)
    assert "가정값" in c.write_block_reason(guess)
    assert len(sim.requests(fc=16)) == 1
    c.close()


def test_read_only_items_not_writable(client):
    with pytest.raises(PlcWriteRefused):
        client.write("guide_pos", 10.0)
    with pytest.raises(PlcWriteRefused):
        client.write("fill_down_pos", 10.0)


def test_window_shows_registers(qtbot, plc_sim, client):
    from roottech.plc_sim.window import SimWindow
    _, _, sim = plc_sim
    w = SimWindow(sim)
    qtbot.addWidget(w)
    client.write("container_od", 52.3)
    w.refresh()
    row = w.keys.index("container_od")
    assert w.table.item(row, 3).text() == "523, 0"
    assert "52.3" in w.table.item(row, 4).text()
    assert "FC16" in w.log_view.toPlainText()
