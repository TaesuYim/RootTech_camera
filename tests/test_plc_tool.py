"""PLC 전송 시험 도구 (tools/plc_test.py). 시뮬레이터만 쓴다."""
import importlib.util
import threading

import pytest

from roottech.config import REPO_ROOT
from roottech.devices.plc import PlcClient, PlcError

spec = importlib.util.spec_from_file_location("plc_test_tool", REPO_ROOT / "tools" / "plc_test.py")
pt = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pt)

RANGES = ((120, 122), (460, 462), (2000, 2014), (2050, 2052))     # 시뮬레이터에 있는 주소


@pytest.fixture
def real_client(plc_sim, plc_map):
    host, port, sim = plc_sim
    c = PlcClient(plc_map, host, port, mode="real", timeout_s=0.5, allow_write=["container_od"])
    assert c.connect()
    yield c, sim
    c.close()


def test_send_needs_go(real_client):
    c, sim = real_client
    out = []
    assert pt.send(c, 57.0, 0.1, go=False, ranges=RANGES, out=out.append) is None
    assert sim.requests(fc=16) == [] and "숫자 570" in out[0]


def test_send_writes_only_container_od_and_watches(real_client):
    c, sim = real_client
    out = []
    seen = pt.send(c, 57.0, 1.0, go=True, ranges=RANGES, out=out.append)
    assert len(sim.requests(fc=16)) == 1 and sim.get("container_od") == pytest.approx(57.0)
    assert seen[2050][-1] == 570 and 120 in seen          # 시뮬레이터는 가이드가 따라 움직인다
    assert "57.0 mm: 보낸 값이 적용됨" in out[-1]


def test_send_reports_not_applied(real_client):
    c, sim = real_client
    sim.set("guide_auto", 0)          # 수동선택: 가이드 목표가 바뀌지 않는다
    out = []
    pt.send(c, 57.0, 0.5, go=True, ranges=RANGES, out=out.append)
    assert "보낸 값과 다름" in out[-1]


def test_send_refuses(real_client, plc_map):
    c, sim = real_client
    with pytest.raises(PlcError):
        pt.send(c, 150.0, 0.1, go=True, ranges=RANGES, out=lambda t: None)
    c.allow_write = frozenset()
    with pytest.raises(PlcError):
        pt.send(c, 57.0, 0.1, go=True, ranges=RANGES, out=lambda t: None)
    assert sim.requests(fc=16) == []


def test_watch_finds_changed_address(real_client):
    c, sim = real_client
    base = pt.snapshot(c, RANGES)
    threading.Timer(0.3, lambda: sim.set("rise1_speed", 21.0)).start()
    seen = pt.watch(c, 1.0, base, RANGES, period_s=0.05, out=lambda t: None)
    assert seen == {2006: [200, 210]} and sim.requests(fc=16) == []
