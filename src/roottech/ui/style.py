"""화면 크기·글자·색 (docs/UI_설계.md 2·3장).

10.1" 1280×800에서 1 mm ≈ 5.9 픽셀. 장갑을 끼므로 누르는 대상은 20 mm(118 px) 이상, 간격 5 mm(30 px).
"""

TOUCH = 118          # 누르는 대상 최소 크기 (20 mm)
GAP = 30             # 누르는 대상 사이 간격 (5 mm)
STATUS_H = 64
TABBAR_H = 120
BODY_FONT = 22       # 본문 글자 (px)
VALUE_FONT = 56      # 측정값 글자 (px)
FONT_FAMILY = "Noto Sans CJK KR"

OK = "#1a7f37"
WARN = "#b26a00"
BAD = "#c62828"
SIM = "#b8860b"
MUTED = "#666666"
ACCENT = "#1565c0"

# 크기(min-width/min-height)는 스타일시트에 두지 않는다. 코드에서 정한 고정 크기를 덮어쓰기 때문이다.
# 버튼 크기는 widgets.button()이 정한다.
STYLESHEET = f"""
QWidget {{ font-family: "{FONT_FAMILY}"; font-size: {BODY_FONT}px; color: #1b1b1b; }}
QMainWindow, #Body {{ background: #f4f5f7; }}
QPushButton {{
    background: #ffffff; border: 2px solid #9aa3ad; border-radius: 10px;
    padding: 4px 10px;
}}
QPushButton:pressed {{ background: #d6e4f5; }}
QPushButton:disabled {{ color: #a0a0a0; border-color: #d0d0d0; background: #f0f0f0; }}
QPushButton[primary="true"] {{ background: {ACCENT}; color: white; border-color: {ACCENT}; font-weight: bold; }}
QPushButton[primary="true"]:disabled {{ background: #9bb3cf; border-color: #9bb3cf; color: #eef2f7; }}
QPushButton[danger="true"] {{ background: {BAD}; color: white; border-color: {BAD}; font-weight: bold; }}
QPushButton[tab="true"] {{ border-radius: 0; border: none; border-right: 2px solid #c5cbd3;
    background: #e3e7ec; font-size: 26px; }}
QPushButton[tab="true"]:checked {{ background: #ffffff; color: {ACCENT}; font-weight: bold;
    border-top: 6px solid {ACCENT}; }}
QPushButton[row="true"] {{ text-align: left; padding-left: 20px; border-radius: 6px; }}
QPushButton[row="true"]:checked {{ background: #d6e4f5; border-color: {ACCENT}; }}
#StatusBar {{ background: #263238; }}
#StatusBar QLabel, #StatusBar QPushButton {{ color: #ffffff; font-size: 22px; }}
#StatusBar QPushButton {{ background: transparent; border: none; padding: 0 12px; }}
#StatusBar QPushButton:pressed {{ background: #37474f; }}
QDialog {{ background: #ffffff; }}
#DialogFrame {{ background: #ffffff; border: 3px solid #455a64; border-radius: 12px; }}
#Title {{ font-size: 28px; font-weight: bold; }}
#Muted {{ color: {MUTED}; }}
#Value {{ font-size: {VALUE_FONT}px; font-weight: bold; }}
#ValueSmall {{ font-size: 40px; font-weight: bold; }}
#Panel {{ background: #ffffff; border: 1px solid #d5d9de; border-radius: 10px; }}
QLineEdit {{ font-size: 34px; border: 2px solid #9aa3ad; border-radius: 8px; padding: 0 10px; background: white; }}
"""
