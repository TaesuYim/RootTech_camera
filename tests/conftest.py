import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from roottech.config import REPO_ROOT  # noqa: E402
from roottech.plc_map import load_plc_map  # noqa: E402
from roottech.plc_sim.server import PlcSimulator, load_initial  # noqa: E402

MAP_PATH = REPO_ROOT / "config" / "plc_map.yaml"


@pytest.fixture
def plc_map():
    return load_plc_map(MAP_PATH)


@pytest.fixture
def plc_sim(plc_map):
    """빈 포트에 시뮬레이터를 창 없이 띄운다. (host, port, sim)을 넘겨준다."""
    sim = PlcSimulator(plc_map, load_initial(REPO_ROOT / "config" / "plc_sim_initial.yaml"),
                       host="127.0.0.1", port=0, guide_speed_mm_s=200.0)
    sim.start()
    yield "127.0.0.1", sim.port, sim
    sim.stop()
