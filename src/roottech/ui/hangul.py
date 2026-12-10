"""두벌식 한글 조합 (화면 키보드용). Qt와 무관한 순수 로직이라 pytest로 검증한다."""

from __future__ import annotations

CHO = "ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ"
JUNG = "ㅏㅐㅑㅒㅓㅔㅕㅖㅗㅘㅙㅚㅛㅜㅝㅞㅟㅠㅡㅢㅣ"
JONG = ["", "ㄱ", "ㄲ", "ㄳ", "ㄴ", "ㄵ", "ㄶ", "ㄷ", "ㄹ", "ㄺ", "ㄻ", "ㄼ", "ㄽ", "ㄾ", "ㄿ", "ㅀ",
        "ㅁ", "ㅂ", "ㅄ", "ㅅ", "ㅆ", "ㅇ", "ㅈ", "ㅊ", "ㅋ", "ㅌ", "ㅍ", "ㅎ"]

V_COMB = {("ㅗ", "ㅏ"): "ㅘ", ("ㅗ", "ㅐ"): "ㅙ", ("ㅗ", "ㅣ"): "ㅚ", ("ㅜ", "ㅓ"): "ㅝ",
          ("ㅜ", "ㅔ"): "ㅞ", ("ㅜ", "ㅣ"): "ㅟ", ("ㅡ", "ㅣ"): "ㅢ"}
J_COMB = {("ㄱ", "ㅅ"): "ㄳ", ("ㄴ", "ㅈ"): "ㄵ", ("ㄴ", "ㅎ"): "ㄶ", ("ㄹ", "ㄱ"): "ㄺ", ("ㄹ", "ㅁ"): "ㄻ",
          ("ㄹ", "ㅂ"): "ㄼ", ("ㄹ", "ㅅ"): "ㄽ", ("ㄹ", "ㅌ"): "ㄾ", ("ㄹ", "ㅍ"): "ㄿ", ("ㄹ", "ㅎ"): "ㅀ",
          ("ㅂ", "ㅅ"): "ㅄ"}
V_SPLIT = {v: k for k, v in V_COMB.items()}
J_SPLIT = {v: k for k, v in J_COMB.items()}


def is_consonant(ch: str) -> bool:
    return ch in CHO


def is_vowel(ch: str) -> bool:
    return ch in JUNG


class HangulComposer:
    def __init__(self, text: str = ""):
        self.committed = text
        self.cho: str | None = None
        self.jung: str | None = None
        self.jong: str | None = None

    # ------------------------------------------------------------------
    def text(self) -> str:
        return self.committed + self.composing()

    def composing(self) -> str:
        if self.cho and self.jung:
            code = 0xAC00 + (CHO.index(self.cho) * 21 + JUNG.index(self.jung)) * 28 + JONG.index(self.jong or "")
            return chr(code)
        return self.cho or self.jung or ""

    def commit(self) -> None:
        self.committed += self.composing()
        self.cho = self.jung = self.jong = None

    # ------------------------------------------------------------------
    def input(self, ch: str) -> None:
        if is_consonant(ch):
            self._consonant(ch)
        elif is_vowel(ch):
            self._vowel(ch)
        else:
            self.commit()
            self.committed += ch

    def _consonant(self, c: str) -> None:
        if self.cho and self.jung:
            if self.jong is None:
                if c in JONG:
                    self.jong = c
                    return
            elif (self.jong, c) in J_COMB:
                self.jong = J_COMB[(self.jong, c)]
                return
        self.commit()
        self.cho = c

    def _vowel(self, v: str) -> None:
        if self.cho and self.jung and self.jong:
            # 받침을 다음 글자 초성으로 옮긴다: 갑+ㅏ → 가바, 갌+ㅏ → 갈사
            if self.jong in J_SPLIT:
                keep, move = J_SPLIT[self.jong]
            else:
                keep, move = None, self.jong
            self.jong = keep
            self.commit()
            if move in CHO:
                self.cho, self.jung = move, v
            else:  # 초성이 될 수 없는 받침은 없지만 안전하게
                self.committed += move
                self.jung = v
            return
        if self.jung and not self.jong and (self.jung, v) in V_COMB:
            self.jung = V_COMB[(self.jung, v)]
            return
        if self.cho and not self.jung:
            self.jung = v
            return
        self.commit()
        self.jung = v

    def backspace(self) -> None:
        if self.jong:
            self.jong = J_SPLIT[self.jong][0] if self.jong in J_SPLIT else None
        elif self.jung:
            self.jung = V_SPLIT[self.jung][0] if self.jung in V_SPLIT else None
        elif self.cho:
            self.cho = None
        else:
            self.committed = self.committed[:-1]
