# RootTech_camera

화장품 용기 비전 측정 프로그램. 카메라와 면조명(백라이트) 사이에 놓은 용기의 외경·높이·형상을 측정해 충진기 PLC로 보낸다.

- 실행 환경: Ubuntu 24.04, ASUS NUC14MNK35, 8" 1024×768 터치 모니터
- 개발 언어: Python 3.12 + PySide6
- 장비: Hikrobot MV-CS050-10UM 카메라, 선시스템 DFL-300X200 면조명 + DPS-0212 컨트롤러(RS-232), LS XGB PLC(Modbus TCP)

## 상태

첫 구현 단계다 (2026-12-10). PLC 시뮬레이터와 UI 화면 5개가 모의 장치로 동작한다. 측정은 임시 고정 배율이고, 실제 카메라는 아직 연결 시험 전이다.

## 시작하기

```bash
git clone https://github.com/TaesuYim/RootTech_camera.git
cd RootTech_camera
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
pip install -e .
```

```bash
python -m roottech.plc_sim     # PLC 시뮬레이터 (창, 포트 5020)
python -m roottech.ui          # 비전 프로그램 (--fullscreen: 전체화면)
python -m pytest               # 테스트
```

카메라 SDK, 시리얼 권한, USB 설정은 [`docs/개발환경_설정.md`](docs/개발환경_설정.md)를 따른다.

## 문서

| 문서 | 내용 |
|---|---|
| [`docs/프로젝트_분석.md`](docs/프로젝트_분석.md) | 구성, 광학 계산, PLC 맵, 최종 목표, 미결 사항 |
| [`docs/조명컨트롤러_통신정리.md`](docs/조명컨트롤러_통신정리.md) | 조명 컨트롤러 RS-232 명령과 시험 순서 |
| [`docs/개발환경_설정.md`](docs/개발환경_설정.md) | Ubuntu 24.04 설정 |
| [`docs/UI_설계.md`](docs/UI_설계.md) | 화면 설계 |
| [`docs/PLC_시뮬레이터_사양.md`](docs/PLC_시뮬레이터_사양.md) | 모의 PLC 사양 |
| [`docs/보정_지그_설계.md`](docs/보정_지그_설계.md) | 광학 배치, 보정 방법, 지그 |
| [`docs/충진기_업체_확인목록.md`](docs/충진기_업체_확인목록.md) | 충진기 구조와 업체에 확인할 질문 |
| [`docs/재료목록.md`](docs/재료목록.md) | 하드웨어 목록 |
| [`reference/README.md`](reference/README.md) | 제조사 자료 목록 |
| [`CLAUDE.md`](CLAUDE.md) | Claude Code 작업 안내 |
