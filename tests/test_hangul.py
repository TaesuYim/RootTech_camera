import pytest

from roottech.ui.hangul import HangulComposer


def typed(keys: str) -> str:
    h = HangulComposer()
    for k in keys:
        h.input(k)
    return h.text()


@pytest.mark.parametrize("keys, expect", [
    ("ㅌㅗㄴㅓ", "토너"),
    ("ㄹㅗㅅㅕㄴ", "로션"),
    ("ㅋㅡㄹㅣㅁ", "크림"),
    ("ㄷㅏㄹㄱ", "닭"),
    ("ㄷㅏㄹㄱㅏ", "달가"),
    ("ㄱㅏㅂㅅㅇㅣ", "값이"),
    ("ㅇㅘ", "와"),
    ("ㅇㅗㅐ", "왜"),
    ("ㅇㅢㅅㅏ", "의사"),
    ("ㄱㄱ", "ㄱㄱ"),
    ("ㅏㅏ", "ㅏㅏ"),
    ("ㄸㅏㄸ", "따ㄸ"),
    ("ㅎㅏㄴ1ㅇ", "한1ㅇ"),
])
def test_compose(keys, expect):
    assert typed(keys) == expect


def test_backspace_steps():
    h = HangulComposer()
    for k in "ㄷㅏㄹㄱ":
        h.input(k)
    h.backspace()
    assert h.text() == "달"
    h.backspace()
    assert h.text() == "다"
    h.backspace()
    assert h.text() == "ㄷ"
    h.backspace()
    assert h.text() == ""


def test_backspace_committed():
    h = HangulComposer("토너")
    h.backspace()
    assert h.text() == "토"
