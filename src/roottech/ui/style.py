"""화면 크기·글자·색 (docs/UI_설계.md 2·3장).

8" 1024×768(4:3) 터치 모니터에서 1 mm ≈ 6.3 픽셀. 장갑을 끼므로 누르는 대상은 20 mm(126 px) 이상,
간격은 5 mm(32 px)를 기본으로 하되 세로로 4줄을 쌓는 곳만 20 px(3 mm)로 줄인다.
"""

SCREEN_W, SCREEN_H = 1024, 768
TOUCH = 126          # 누르는 대상 최소 크기 (20 mm)
GAP = 32             # 누르는 대상 사이 간격 (5 mm)
GAP_TIGHT = 20       # 세로로 4줄을 쌓을 때의 간격 (3 mm)
STATUS_H = 52
TABBAR_H = 132       # 탭 버튼 126 + 여백. 위쪽 (HMI와 같은 자리)
BODY_H = SCREEN_H - TABBAR_H - STATUS_H   # 본문 584
BODY_FONT = 21       # 본문 글자 (px)
VALUE_FONT = 48      # 측정값 글자 (px)
FONT_FAMILY = "Noto Sans CJK KR"

OK = "#1a7f37"
WARN = "#b26a00"
BAD = "#c62828"
SIM = "#b8860b"
MUTED = "#4a4a4a"
ACCENT = "#1515e6"     # 입력 칸 파랑 (충진기 HMI와 같은 계열)

# 충진기 HMI(reference/08_filler_machine/AI형 서보충진기_HMI 화면)와 같은 산업용 모양:
# 회색 점무늬 바탕, 위쪽 검은 입체 탭(선택은 주황), 회색 입체 버튼, 노란 기능 버튼,
# 파란 칸 = 눌러서 바꾸는 값, 검은 칸 = 읽기 전용 현재값, 연두·하늘 칸 = 이름표.
BG = "#c4c6c8"
BG_DOT = "#a9acaf"
PANEL = "#d2d4d6"
LINE = "#5a5d60"
IN_BG = "#1515e6"
OUT_BG = "#050505"

_BTN = "qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #fbfbfb, stop:0.5 #dcdcdc, stop:1 #b4b6b8)"
_BTN_DOWN = "qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #a8aaac, stop:1 #d0d2d4)"
_TAB = "qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #6a6a6a, stop:0.12 #4a4a4a, stop:0.55 #262626, stop:1 #141414)"
_TAB_ON = "qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #fff2b0, stop:0.15 #ffc72e, stop:0.6 #ff9a00, stop:1 #f07800)"
_FN = "qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #fff0a0, stop:0.5 #f2c21a, stop:1 #c99600)"
_FN_DOWN = "qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #c99600, stop:1 #f2c21a)"
_RAISED = "border: 3px solid; border-color: #ffffff #55585b #55585b #ffffff;"
_SUNKEN = "border: 3px solid; border-color: #55585b #ffffff #ffffff #55585b;"

# 크기(min-width/min-height)는 스타일시트에 두지 않는다. 코드에서 정한 고정 크기를 덮어쓰기 때문이다.
# 버튼 크기는 widgets.button()이 정한다.
STYLESHEET = f"""
QWidget {{ font-family: "{FONT_FAMILY}"; font-size: {BODY_FONT}px; color: #101010; }}
QMainWindow {{ background: {BG}; }}
QPushButton {{
    background: {_BTN}; {_RAISED} border-radius: 3px;
    padding: 4px 10px; font-weight: bold; color: #151515;
}}
QPushButton:pressed {{ background: {_BTN_DOWN}; {_SUNKEN} }}
QPushButton:checked {{ background: {_FN}; border-color: #8a6a00 #fff6c8 #fff6c8 #8a6a00; color: #1a1200; }}
QPushButton:disabled {{ color: #8c8e90; background: #c8cacc; border-color: #e4e4e4 #9a9c9e #9a9c9e #e4e4e4; }}
QPushButton[primary="true"] {{ background: {_FN}; border-color: #fff6c8 #8a6a00 #8a6a00 #fff6c8; color: #1a1200; }}
QPushButton[primary="true"]:pressed {{ background: {_FN_DOWN}; border-color: #8a6a00 #fff6c8 #fff6c8 #8a6a00; }}
QPushButton[primary="true"]:disabled {{ background: #d8cf9e; color: #8a8160; border-color: #eee6c0 #a89c6c #a89c6c #eee6c0; }}
QPushButton[danger="true"] {{ background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #ff8a80, stop:1 #b71c1c);
    border-color: #ffcdd2 #6d0c0c #6d0c0c #ffcdd2; color: white; }}
QPushButton[danger="true"]:disabled {{ background: #c8cacc; color: #8c8e90; border-color: #e4e4e4 #9a9c9e #9a9c9e #e4e4e4; }}
QPushButton[tab="true"] {{ background: {_TAB}; color: #f4f4f4; font-size: 22px; letter-spacing: 1px;
    border: 3px solid; border-color: #8c8f92 #0a0a0a #0a0a0a #8c8f92; border-radius: 6px; }}
QPushButton[tab="true"]:checked {{ background: {_TAB_ON}; color: #1a1000;
    border-color: #fff4c0 #9a5a00 #9a5a00 #fff4c0; }}
QPushButton[tab="true"]:pressed {{ background: #3a3a3a; }}
QPushButton[row="true"] {{ text-align: left; padding-left: 20px; }}
QPushButton[row="true"]:checked {{ background: #ffd54f; border-color: #8a6a00 #fff6c8 #fff6c8 #8a6a00; }}
QPushButton[inbox="true"] {{ background: {IN_BG}; color: white; font-size: 30px;
    border: 3px solid; border-color: #6060ff #000060 #000060 #6060ff; border-radius: 0; }}
QPushButton[inbox="true"]:pressed {{ background: #0a0aa0; }}
QPushButton[inbox="true"]:disabled {{ background: #5c5cb0; color: #d8d8f0; }}
#TabBar {{ background: #9a9da0; border-bottom: 2px solid {LINE}; }}
#StatusBar {{ background: #1e1f20; border-top: 2px solid #000; }}
#StatusBar QLabel, #StatusBar QPushButton {{ color: #ffffff; font-size: 19px; }}
#StatusBar QPushButton {{ background: #2c2e30; border: 2px solid; border-color: #55585b #000 #000 #55585b;
    border-radius: 3px; padding: 0 12px; }}
#StatusBar QPushButton:pressed {{ background: #44474a; }}
QDialog {{ background: {PANEL}; }}
#DialogFrame {{ background: {PANEL}; border: 4px solid #2a2c2e; border-radius: 4px; }}
#Title {{ font-size: 25px; font-weight: bold; }}
#Muted {{ color: {MUTED}; }}
#Value {{ font-size: {VALUE_FONT}px; font-weight: bold; }}
#ValueSmall {{ font-size: 34px; font-weight: bold; }}
#Panel {{ background: {PANEL}; border: 2px solid {LINE}; }}
#Cell {{ background: #b9bcbf; border: 1px solid {LINE}; font-size: 20px; padding: 0 8px; }}
#HeadCell {{ background: #d9dbdd; border: 1px solid {LINE}; font-size: 19px; padding: 0 8px; }}
#OutBox {{ background: {OUT_BG}; color: #ffffff; border: 2px solid #6a6d70; font-size: 34px; font-weight: bold;
    padding: 0 12px; }}
#OutBoxBig {{ background: {OUT_BG}; color: #ffffff; border: 2px solid #6a6d70; font-size: 54px; font-weight: bold;
    padding: 0 12px; }}
#InBoxLabel {{ background: {IN_BG}; color: #ffffff; border: 2px solid #000060; font-size: 28px; font-weight: bold;
    padding: 0 10px; }}
#NameTag {{ background: #c9e9c9; border: 2px solid {LINE}; font-size: 19px; }}
#NameTagBlue {{ background: #a9d3f2; border: 2px solid {LINE}; font-size: 19px; }}
#StatusLine {{ background: #e9eaeb; border: 2px solid; border-color: #55585b #ffffff #ffffff #55585b;
    font-size: 20px; font-weight: bold; padding: 4px 10px; }}
QLineEdit {{ font-size: 34px; border: 3px solid; border-color: #55585b #ffffff #ffffff #55585b;
    padding: 0 10px; background: white; }}
"""
