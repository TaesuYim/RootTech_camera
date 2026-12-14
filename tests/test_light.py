"""조명: 실물 응답을 흉내 낸 가짜 포트로 DpsLight 프로토콜 코드를 검증한다."""

import pytest

from roottech.devices.light import DpsLight, FakeDpsPort, LightError, create_light


def make(fake=None, limit=204):
    fake = fake or FakeDpsPort()
    return DpsLight(lambda: fake, level_limit=limit, cmd_gap_s=0.02, reply_timeout_s=0.05), fake


def test_startup_sequence():
    light, fake = make()
    light.open(150)
    assert fake.sent == [":V", ":R11", ":L1150", ":O1"]
    assert light.version == "1.7" and light.level == 150 and light.is_on and fake.on


def test_startup_off():
    """프로그램 시작: 꺼진 채로 연다 (:O 대신 :F)."""
    light = create_light({"kind": "mock"})        # 다시 열 수 있는 가짜 포트
    fake = light.fake
    fake.on = True                       # 지난번에 켜 둔 채로 끝났어도
    light.open(150, turn_on=False)
    assert fake.sent == [":V", ":R11", ":L1150", ":F1"]
    assert light.is_on is False and not fake.on
    light.open(150, turn_on=None)        # None: 켜기·끄기를 보내지 않음 → 상태 모름
    assert fake.sent[-1] == ":L1150" and light.is_on is None


def test_three_digits():
    light, fake = make()
    light.open(50)
    assert fake.sent[2] == ":L1050"


def test_limit_not_sent():
    light, fake = make()
    light.open(100)
    with pytest.raises(LightError):
        light.set_level(205)
    assert ":L1205" not in fake.sent


def test_no_baud_and_no_save_unless_asked():
    light, fake = make()
    light.open(100)
    light.off()
    light.on()
    assert not any(s.startswith(":B") or s == ":S" for s in fake.sent)
    light.save_eeprom()
    assert fake.sent[-1] == ":S" and fake.eeprom == 100


def test_dial_changed_is_restored():
    light, fake = make()
    light.open(120)
    fake.level = 80   # 앞면 다이얼을 돌림
    assert light.ensure_level(120) is True
    assert fake.level == 120
    assert light.ensure_level(120) is False


def test_power_cycle_detected():
    light, fake = make()
    light.open(120)
    fake.power_cycle()
    assert light.read_level() == 0


def test_no_response():
    light, fake = make(FakeDpsPort(fail=True))
    with pytest.raises(LightError, match="응답"):
        light.open(100)
    assert not light.connected


def test_mock_factory_reopens():
    light = create_light({"kind": "mock"})
    light.open(100)
    light.close()
    light.open(110)
    assert light.level == 110


@pytest.mark.hardware
def test_real_dps_version():
    """실제 DPS-0212: 버전만 읽는다 (밝기는 바꾸지 않음)."""
    from roottech.config import AppConfig
    from roottech.devices.light import serial_port_factory
    cfg = AppConfig()["light"]
    light = DpsLight(serial_port_factory(cfg["port"]))
    light._ser = light._factory()
    try:
        assert light.read_version()
    finally:
        light.close()
