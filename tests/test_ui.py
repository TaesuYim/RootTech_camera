"""UI 흐름: 모의 카메라·모의 조명·PLC 시뮬레이터로 화면을 띄워 측정 → 전송까지 돌린다."""

import shutil

import pytest

from roottech.config import REPO_ROOT, AppConfig, write_yaml
from roottech.storage import Product
from roottech.ui import widgets as W


@pytest.fixture
def app_env(tmp_path, plc_sim, qtbot, monkeypatch):
    host, port, sim = plc_sim
    cfg_dir = tmp_path / "config"
    cfg_dir.mkdir()
    shutil.copy(REPO_ROOT / "config" / "app.yaml", cfg_dir / "app.yaml")
    write_yaml(cfg_dir / "app.local.yaml", {
        "data_dir": str(tmp_path / "data"),
        "plc": {"host": host, "port": port, "map": str(REPO_ROOT / "config" / "plc_map.yaml"), "poll_s": 0.1},
    })
    # 대화 상자는 뜨지 않게: 확인은 항상 "예"
    monkeypatch.setattr(W, "confirm", lambda *a, **k: True)
    monkeypatch.setattr(W, "message", lambda *a, **k: None)
    from roottech.ui.context import AppContext
    from roottech.ui.main_window import MainWindow
    ctx = AppContext(AppConfig(cfg_dir))
    ctx.products.put(Product(12, "토너 150ml", ref_max_od=52.5))
    ctx.products.select(12)
    win = MainWindow(ctx)
    qtbot.addWidget(win)
    win.show()
    yield win, ctx, sim
    ctx.shutdown()


def wait_plc(qtbot, ctx, state=("sim",)):
    qtbot.waitUntil(lambda: ctx.states["plc"].state in state, timeout=5000)


def test_measure_and_send(qtbot, app_env):
    win, ctx, sim = app_env
    run = win.screens["run"]
    wait_plc(qtbot, ctx)
    run.start_measure()
    qtbot.waitUntil(lambda: run.state == "측정 완료", timeout=5000)
    assert run.result.guide_d == pytest.approx(52.3, abs=0.05)
    assert run.b_send.isEnabled()
    run.send()
    qtbot.waitUntil(lambda: run.state == "전송 완료", timeout=5000)
    assert sim.get("container_od") == pytest.approx(52.3)
    qtbot.waitUntil(lambda: "가이드 도달" in run.status_label.text(), timeout=8000)
    rows = ctx.history.query()
    assert rows[0].sent == "성공" and rows[0].sent_value == pytest.approx(52.3)
    assert rows[0].image and (ctx.history.img_dir / rows[0].image).exists()
    assert sim.requests(fc=6) == []


def test_send_blocked_in_real_mode(qtbot, app_env):
    """실제 PLC 모드: D2100 배율이 가정이라 전송 버튼이 막히고 이유가 보인다."""
    win, ctx, sim = app_env
    ctx.config.save_local("plc", {"mode": "real"})
    ctx.apply_config()
    wait_plc(qtbot, ctx, ("ok",))
    run = win.screens["run"]
    run.start_measure()
    qtbot.waitUntil(lambda: run.state == "측정 완료", timeout=5000)
    assert not run.b_send.isEnabled()
    assert "배율" in run.reason.text()
    assert sim.requests(fc=16) == []


def test_no_container_fails(qtbot, app_env):
    win, ctx, sim = app_env
    qtbot.waitUntil(lambda: ctx.dev.camera is not None, timeout=5000)
    ctx.dev.camera.present = False
    run = win.screens["run"]
    run.start_measure()
    qtbot.waitUntil(lambda: run.state == "측정 실패", timeout=5000)
    assert "용기가 없습니다" in run.status_label.text()
    assert not run.b_send.isEnabled()


def test_plc_disconnect_blocks_send(qtbot, app_env):
    win, ctx, sim = app_env
    wait_plc(qtbot, ctx)
    run = win.screens["run"]
    run.start_measure()
    qtbot.waitUntil(lambda: run.state == "측정 완료", timeout=5000)
    sim.stop_server()
    qtbot.waitUntil(lambda: ctx.states["plc"].state == "bad", timeout=5000)
    qtbot.waitUntil(lambda: not run.b_send.isEnabled() and "연결" in run.reason.text(), timeout=3000)
    sim.start_server()
    wait_plc(qtbot, ctx)
    qtbot.waitUntil(run.b_send.isEnabled, timeout=5000)   # 다시 연결된 뒤 버튼 갱신은 비동기


def test_admin_lock(qtbot, app_env, monkeypatch):
    win, ctx, _ = app_env
    answers = iter(["1234", "1234"])
    monkeypatch.setattr(W, "ask_password", lambda *a, **k: next(answers))
    win.go("settings")                     # 처음: 비밀번호를 정하고 풀림
    assert ctx.unlocked and win.current == "settings"
    ctx.lock()
    assert win.current == "run"            # 잠기면 운전 화면으로
    monkeypatch.setattr(W, "ask_password", lambda *a, **k: "0000")
    win.go("settings")
    assert not ctx.unlocked and win.current == "run"


def test_settings_save(qtbot, app_env, monkeypatch):
    win, ctx, _ = app_env
    ctx.unlock()
    win.go("settings")
    st = win.screens["settings"]
    st.show_section("measure")
    st.pages["measure"].rows["guide_height_mm"].set_value(35.0)
    st.save()
    assert ctx.config["measure"]["guide_height_mm"] == 35.0
    assert "35.0" in ctx.config.local_path.read_text()


def test_light_level_limit_in_product(qtbot, app_env):
    _, ctx, _ = app_env
    p = ctx.products.current
    p.light_level = 250            # 파일을 직접 고쳐 상한을 넘긴 경우에도
    assert ctx.light_level() == 204


def test_keyboard_dialog(qtbot):
    d = W.KeyboardDialog(None, "제품명", "", 10)
    qtbot.addWidget(d)
    for ch in "ㅌㅗㄴㅓ":
        d._press(ch)
    d._ok()
    assert d.value == "토너"


def test_numpad_range(qtbot):
    d = W.NumpadDialog(None, "가이드 높이", "30.0", 1, 5, 150)
    qtbot.addWidget(d)
    for k in "200":
        d._key(k)
    d._ok()
    assert d.value is None and "사이" in d.err.text()
    d._key("clear")
    for k in "35.5":
        d._key(k)
    d._ok()
    assert d.value == 35.5


def test_product_copy_and_pick(qtbot, app_env, monkeypatch):
    """기종 복사: 12번 → 30번. 운전 화면 제품 No. 칸으로 품목 바꾸기."""
    win, ctx, _ = app_env
    from roottech.ui.screens.products import CopyDialog
    ctx.unlock()
    d = CopyDialog(win, ctx, 12)
    qtbot.addWidget(d)
    d.dst = 30
    d._copy()
    p = ctx.products.products[30]
    assert p.name == "토너 150ml" and p.ref_max_od == 52.5 and p.last_measured == ""
    monkeypatch.setattr(W, "ask_number", lambda *a, **k: 30)
    run = win.screens["run"]
    run.pick_product()
    assert ctx.products.current_no == 30 and "30" in run.b_no.text()


def test_alarm_on_failed_measure(qtbot, app_env):
    win, ctx, _ = app_env
    qtbot.waitUntil(lambda: ctx.dev.camera is not None, timeout=5000)
    ctx.dev.camera.present = False
    run = win.screens["run"]
    run.start_measure()
    qtbot.waitUntil(lambda: run.state == "측정 실패", timeout=5000)
    assert any(a.kind == "측정" and "용기가 없습니다" in a.text for a in ctx.alarms.rows)
    win.go("alarms")
    assert "측정" in win.screens["alarms"].cells[0][1].text()
