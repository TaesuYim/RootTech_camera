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
    # 기본 설정은 실제 장치라 테스트는 모의 카메라·모의 조명·PLC 시뮬레이터를 지정한다
    write_yaml(cfg_dir / "app.local.yaml", {
        "data_dir": str(tmp_path / "data"),
        "camera": {"kind": "sim"},
        "light": {"kind": "mock"},
        "plc": {"mode": "sim", "host": host, "port": port, "map": str(REPO_ROOT / "config" / "plc_map.yaml"), "poll_s": 0.1},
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
    s1, s2, s3 = run.fill.speeds                # 충진 속도 3단계 (임시 계산)
    assert s1 == 20 and s3 < s2 < 10
    assert run.fill_val.text() == run.fill.text("·")
    run.send()
    qtbot.waitUntil(lambda: run.state == "전송 완료", timeout=5000)
    assert sim.get("container_od") == pytest.approx(52.3)
    assert [sim.get(k) for k in ("rise1_speed", "rise2_speed", "rise3_speed")] == [s1, s2, s3]
    qtbot.waitUntil(lambda: "가이드 도달" in run.status_label.text(), timeout=8000)
    rows = ctx.history.query()
    assert rows[0].sent == "성공" and rows[0].sent_value == pytest.approx(52.3)
    assert rows[0].sent_items == "D2050 D2006 D2010 D2012" and rows[0].fill_speeds == f"{s1}/{s2}/{s3}"
    assert rows[0].image and (ctx.history.img_dir / rows[0].image).exists()
    assert sim.requests(fc=6) == []
    qtbot.waitUntil(lambda: run.fill_cur.text() == f"PLC {s1}·{s2}·{s3}", timeout=3000)   # 다시 읽은 PLC 값


def test_prepare_returns_to_preview(qtbot, app_env, monkeypatch):
    """측정이 끝나면 결과(정지 영상·값)를 둔 채 버튼이 [측정 준비]가 된다. 누르면 값을 비우고
    미리보기로 돌아가며, 그때 다시 [측정]을 누를 수 있다. 전송 뒤에도 같다."""
    win, ctx, _ = app_env
    run = win.screens["run"]
    wait_plc(qtbot, ctx)
    frames = []
    monkeypatch.setattr(run.view, "set_frame", lambda *a: frames.append(a))
    assert run.state == "측정 준비" and run.b_measure.text() == "측정"
    run.b_measure.click()
    qtbot.waitUntil(lambda: run.state == "측정 완료", timeout=5000)
    assert run.b_measure.text() == "측정 준비" and run.b_measure.isEnabled()
    assert run.vals["guide_d"][0].text() == "52.3"
    qtbot.waitUntil(lambda: not ctx.dev.live, timeout=3000)     # 결과를 보는 동안 미리보기는 멈춤
    n = len(frames)
    qtbot.wait(300)
    assert len(frames) == n                                      # 정지 영상 위에 새 영상을 그리지 않음

    run.b_measure.click()                                        # [측정 준비]
    assert run.state == "측정 준비" and run.b_measure.text() == "측정"
    assert run.result is None and run.vals["guide_d"][0].text() == "-"
    assert not run.b_send.isEnabled() and not run.b_curve.isEnabled()
    qtbot.waitUntil(lambda: len(frames) > n + 2, timeout=3000)   # 실시간 미리보기

    run.b_measure.click()                                        # [측정]
    qtbot.waitUntil(lambda: run.state == "측정 완료", timeout=5000)
    run.send()
    qtbot.waitUntil(lambda: run.state == "전송 완료", timeout=5000)
    assert run.b_measure.text() == "측정 준비"
    run.b_measure.click()
    assert run.state == "측정 준비" and run.reason.text() == "" and not run.guide_timer.isActive()
    assert "[측정]을 누르세요" in run.status_label.text()


def test_send_guide_only_when_fill_blocked(qtbot, app_env, monkeypatch):
    """충진 속도만 막히면(D2050만 허용한 경우) 가이드 지름만 보내고 그 사실을 알린다."""
    win, ctx, sim = app_env
    run = win.screens["run"]
    wait_plc(qtbot, ctx)
    orig = ctx.plc.write_block_reason
    monkeypatch.setattr(ctx.plc, "write_block_reason",
                        lambda key: "업체 확인 전이라 D2006에 안 씁니다. 업체 답을 받으면" if key.startswith("rise") else orig(key))
    texts = []
    monkeypatch.setattr(W, "confirm", lambda _p, _t, text, **k: texts.append(text) or True)
    run.start_measure()
    qtbot.waitUntil(lambda: run.state == "측정 완료", timeout=5000)
    assert run.b_send.isEnabled() and "충진 속도는 보내지 않음" in run.reason.text()
    run.send()
    qtbot.waitUntil(lambda: run.state == "전송 완료", timeout=5000)
    assert "D2050" in texts[0] and "충진 속도는 보내지 않음" in texts[0]
    assert sim.get("rise1_speed") == 20 and sim.get("rise3_speed") == 5   # 시작값 그대로
    assert ctx.history.query()[0].sent_items == "D2050"


def test_real_mode_allow_write(qtbot, app_env, monkeypatch):
    """실제 PLC 모드: 기본은 전송 버튼이 꺼지고, allow_write에 적으면 용기 직경(D2050)만 보낸다."""
    win, ctx, sim = app_env
    run = win.screens["run"]
    ctx.config.save_local("plc", {"mode": "real"})
    ctx.apply_config()
    wait_plc(qtbot, ctx, ("ok",))
    run.start_measure()
    qtbot.waitUntil(lambda: run.state == "측정 완료", timeout=5000)
    assert not run.b_send.isEnabled() and "D2050" in run.reason.text()
    ctx.config.save_local("plc", {"allow_write": ["container_od"]})
    ctx.apply_config()
    qtbot.waitUntil(run.b_send.isEnabled, timeout=5000)
    texts = []
    monkeypatch.setattr(W, "confirm", lambda _p, _t, text, **k: texts.append(text) or True)
    run.send()
    qtbot.waitUntil(lambda: run.state == "전송 완료", timeout=5000)
    assert "→ D2050" in texts[0] and "자동선택" in texts[0] and "충진 속도는 보내지 않음" in texts[0]
    assert sim.get("container_od") == pytest.approx(52.3)
    assert sim.get("rise1_speed") == 20 and len(sim.requests(fc=16)) == 1


def test_guide_target_applied_but_not_moved(qtbot, app_env):
    """실제 충진기처럼 가이드 목표(D460)만 바뀌고 가이드가 움직이지 않으면 경고 대신 그 사실을 알린다."""
    win, ctx, sim = app_env
    run = win.screens["run"]
    wait_plc(qtbot, ctx)
    ctx.config["plc"]["guide_wait_s"] = 1.0
    sim.set_guide_stuck(True)
    run.start_measure()
    qtbot.waitUntil(lambda: run.state == "측정 완료", timeout=5000)
    run.send()
    qtbot.waitUntil(lambda: "가이드 목표 52.3 적용" in run.status_label.text(), timeout=5000)
    qtbot.waitUntil(lambda: "아직 움직이지 않았습니다 (지금 50.0 mm)" in run.reason.text(), timeout=5000)
    assert run.state == "전송 완료"


def test_send_stops_on_failure(qtbot, app_env):
    """중간 항목(2차 속도)에서 PLC가 쓰기를 거부하면 멈추고 앞의 항목 수를 알린다."""
    win, ctx, sim = app_env
    run = win.screens["run"]
    wait_plc(qtbot, ctx)
    sim.set_reject_write("rise2_speed")
    run.start_measure()
    qtbot.waitUntil(lambda: run.state == "측정 완료", timeout=5000)
    run.send()
    qtbot.waitUntil(lambda: run.state == "전송 실패", timeout=5000)
    assert "2차 충진 속도" in run.status_label.text() and "앞의 2개" in run.status_label.text()
    assert run.b_send.text() == "다시 전송"
    assert sim.get("rise3_speed") == 5                              # 실패 뒤로는 쓰지 않음
    r = ctx.history.query()[0]
    assert r.sent.startswith("실패") and r.sent_items == "D2050 D2006"


def test_light_starts_off_and_toggles(qtbot, app_env):
    """시작하면 조명은 꺼짐. 운전 화면 버튼으로 켜고 끈다. 측정하면 저절로 켜진다."""
    win, ctx, _ = app_env
    run = win.screens["run"]
    qtbot.waitUntil(lambda: ctx.states["light"].on is False, timeout=5000)
    fake = ctx.dev.light.fake
    assert not fake.on and fake.sent[-1] == ":F1"
    assert run.b_light.text() == "조명 켜기" and not run.b_light.isChecked()
    assert "꺼짐" in win.status.dev_btns["light"][0].text()
    run.toggle_light()
    qtbot.waitUntil(lambda: ctx.states["light"].on is True, timeout=3000)
    assert fake.on and fake.level == ctx.light_level()
    assert run.b_light.text() == "조명 끄기" and run.b_light.isChecked()
    assert "켜짐" in win.status.dev_btns["light"][0].text()
    run.start_measure()                  # 켜 둔 조명은 측정 뒤에도 켜 둔다
    qtbot.waitUntil(lambda: run.state == "측정 완료", timeout=5000)
    assert fake.on and ctx.states["light"].on is True
    run.toggle_light()
    qtbot.waitUntil(lambda: ctx.states["light"].on is False, timeout=3000)
    assert not fake.on
    n = len(fake.sent)
    run.start_measure()                  # 꺼져 있으면 찍는 동안만 켜고 다시 끈다
    qtbot.waitUntil(lambda: run.state == "측정 완료", timeout=5000)
    assert ":O1" in fake.sent[n:] and fake.sent[-1] == ":F1"
    assert not fake.on and ctx.states["light"].on is False
    assert run.b_light.text() == "조명 켜기"


def test_settings_hide_dummies(qtbot, app_env):
    """모의 장치를 고르는 칸은 모의 장치를 쓰고 있을 때만 보인다."""
    win, ctx, _ = app_env
    ctx.unlock()
    win.go("settings")
    st = win.screens["settings"]
    assert "kind" in st.pages["camera"].rows and "kind" in st.pages["light"].rows and "mode" in st.pages["plc"].rows
    saved = {k: ctx.config[k].get(key) for k, key in (("camera", "kind"), ("light", "kind"), ("plc", "mode"))}
    ctx.config["camera"]["kind"], ctx.config["light"]["kind"], ctx.config["plc"]["mode"] = "mvs", "dps", "real"
    try:
        st.build()
        assert "kind" not in st.pages["camera"].rows and "kind" not in st.pages["light"].rows
        assert "mode" not in st.pages["plc"].rows and "host" in st.pages["plc"].rows
    finally:
        ctx.config["camera"]["kind"], ctx.config["light"]["kind"], ctx.config["plc"]["mode"] = (
            saved["camera"], saved["light"], saved["plc"])


def test_send_blocked_in_real_mode(qtbot, app_env):
    """실제 PLC 모드: 용기 직경이 쓰기 보류(hold)라 전송 버튼이 막히고 이유가 보인다."""
    win, ctx, sim = app_env
    ctx.config.save_local("plc", {"mode": "real"})
    ctx.apply_config()
    wait_plc(qtbot, ctx, ("ok",))
    run = win.screens["run"]
    run.start_measure()
    qtbot.waitUntil(lambda: run.state == "측정 완료", timeout=5000)
    assert not run.b_send.isEnabled()
    assert "업체 확인 전" in run.reason.text()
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


def test_device_state_handled_in_ui_thread(qtbot, app_env, monkeypatch):
    """장치 상태는 UI 스레드에서 바꾼다 (람다로 연결하면 작업 스레드에서 실행되던 문제)."""
    import threading
    _, ctx, _ = app_env
    seen = []
    orig = ctx._set_state
    monkeypatch.setattr(ctx, "_set_state", lambda key, s: (seen.append((key, threading.current_thread())), orig(key, s)))
    ctx.dev.req_light.emit("off", None)
    ctx.plc.req_test.emit()
    qtbot.waitUntil(lambda: {"light", "plc"} <= {k for k, _ in seen}, timeout=3000)
    assert all(t is threading.main_thread() for _, t in seen)
