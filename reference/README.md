# 자료 목록

수집 2026-12-06~07. 분석은 `../docs/프로젝트_분석.md`, 조명 통신은 `../docs/조명컨트롤러_통신정리.md`에 있다.

## 장비 자료

| 폴더 | 파일 | 내용 | 출처 |
|---|---|---|---|
| `01_camera_MV-CS050-10UM` | `MV-CS050-10UM_UC_datasheet.pdf` | 카메라 데이터시트 (사양, 외형 치수) | https://www.maxxvision.com/downloads/Cameras/USB30/Hikrobot/Hikrobot_MV-CS050-10UMUC.pdf |
| | `Hikrobot_USB3.0_Area_Scan_Camera_User_Manual_V2.3.0.pdf` | USB3.0 카메라 공통 사용 설명서 110쪽 (트리거, I/O, 파라미터) | 예스비젼 제품자료실 https://www.yesvision.co.kr/bbs/board.php?bo_table=product&wr_id=52 |
| `02_lens_MVL-MF1228M-8MP` | `MVL-MF1228M-8MP_datasheet.pdf` | 렌즈 데이터시트 (거리별 시야 표 포함) | https://cdn.shopify.com/s/files/1/0630/8950/8583/files/MVL-MF1228M-8MP_2.pdf |
| `03_backlight_DFL` | `SUN-DFL-SERIES_mount_drawings_all.zip` | DFL 시리즈 취부도 전체 (PDF·DWG 48개). DFL-300X200은 들어 있지 않음 | 선시스템 자료실 http://sunsystem.co.kr/menu01/menu01-05.php |
| | `SUN-DFL-240X240-S-2CH_drawing.pdf` | 2채널 모델 도면 (참고용) | 위 zip에서 꺼냄 |
| | `SUN-DFL-300X300-4CH-S_drawing.pdf` | 가장 가까운 크기 모델 도면·핀맵 (참고용) | 선시스템 면조명 페이지 http://sunsystem.co.kr/menu02/menu02-05.php |
| | `SUN-DFL-340X300-5CH-S_drawing.pdf` | 다채널 대형 모델 도면·핀맵 (참고용) | 위 zip에서 꺼냄 |
| `04_light_controller_DPS` | `DPS_매뉴얼_V10(20180315_01).pdf` | **DPS 매뉴얼 (RS-232 통신 프로토콜 포함)**. 예스비젼이 2026-12-07 보내 줌 | 예스비젼 |
| | `DPS-Seirse-Manual-예스비젼.pdf` | DPS 매뉴얼 이전판 (프로토콜 없음) | 예스비젼 |
| | `DPS-SERIES_dimension_pinmap.pdf`, `DPS-SERIES.dwg` | DPS 외형 치수와 출력 커넥터 핀맵 | 선시스템 DPS 페이지 http://sunsystem.co.kr/menu05/menu05-01.php |
| | `DP-Series_Manual_with_RS232_protocol.pdf` | DP 시리즈 매뉴얼. 프로토콜이 DPS와 같음 (제조사 확인) | 선시스템 DP 페이지 http://sunsystem.co.kr/menu05/menu05-02.php |
| `05_pc_NUC14MNK` | `ASUS_NUC14_Essential_SpecSheet_v1.5.pdf` | NUC14 Essential 사양서 (포트, LAN 칩, 메모리·SSD 규격, 지원 OS) | https://www.igel.de/wp-content/uploads/ASUS-NUC-14-Essential-Spec-Sheet-v1.5.pdf |
| `06_plc_LS_XGB_ModbusTCP` | `LS_XGB_FEnet_XBL-EMTA_UserManual_EN.pdf` | XGB 이더넷 모듈 사용 설명서 (Modbus TCP 서버, 영문) | https://cdn.automationdirect.com/static/manuals/lselectric/xblemtausermanual.pdf |
| | `LS_XBL-EMTA_spec.pdf` | XBL-EMTA 사양 요약 | https://cdn.automationdirect.com/static/specs/xblemta.pdf |
| `08_filler_machine` | `AI형 서보충진기_MODBUS DATA MAP.xlsx`, `MODBUS_DATA_MAP.csv` | 충진기 PLC Modbus 주소 맵 (원본과 CSV 변환본) | 충진기 업체 |
| | `AI형 서보충진기_HMI 화면/` | 충진기 터치 패널 화면 캡처 6장 | 충진기 업체 |

## 레포에 넣지 않은 자료

Windows 원본 폴더의 `_local/`에만 있다 (`.gitignore`로 제외).

- 예스비젼 견적서 (담당자 연락처 포함). 내용은 `../docs/재료목록.md`에 정리
- 처음 작성한 재료 목록 엑셀 (`../docs/재료목록.md`로 대체)
- 제조사 시리얼 테스트 프로그램 `serial_tool/` (Windows 실행 파일, 백신 오진)
- 충진기 패널 LS eXP2 매뉴얼 (패널을 쓰지 않기로 해서 제외)

## 아직 없는 자료

| 자료 | 상황 | 구하는 방법 |
|---|---|---|
| DFL-300X200-2CH-S-12V 도면 | 선시스템 공개 목록에 이 크기가 없음 | 예스비젼에 요청 |
| Hikrobot MVS (리눅스용 뷰어 + SDK) | 공식 다운로드 센터가 자동 접근을 막음 | https://www.hikrobotics.com/en/machinevision/service/download?module=0 에서 Software → Linux 선택 후 직접 다운로드 |
| KMP-101BA 사양서 (해상도, 터치 연결) | 판매 페이지에 상세 사양이 이미지로만 있음 | https://www.compuzone.co.kr/product/product_detail.htm?ProductNo=1364403 또는 제조사 문의 |
| LS XGB CPU별 매뉴얼 | PLC CPU 형명을 몰라 영문 이더넷 모듈 매뉴얼만 받음 | 형명 확인 후 LS ELECTRIC 다운로드 센터 |

## 참고 링크

- 예스비젼 DFL 제품 페이지 (사양 그림): https://www.yesvision.co.kr/product/view.php?ca_code1=18&ca_code2=183&ca_code3=184&pr_id=2657
- LS PLC Modbus TCP 서버 설정 절차 (영문): https://cdn.automationdirect.com/static/helpfiles/ls_plc/Content/C_ProcedureTopics/LP201-1.htm
- LS PLC Modbus 주소 매핑 예 (영문): https://cdn.automationdirect.com/static/helpfiles/ls_plc/Content/C_ProcedureTopics/LP203-2.htm
- ASUS NUC14 Essential 리눅스 지원 FAQ: https://www.asus.com/support/faq/1055246/
- 개발 라이브러리: pymodbus https://pymodbus.readthedocs.io · pyserial https://pyserial.readthedocs.io · OpenCV https://docs.opencv.org · PySide6 https://doc.qt.io/qtforpython-6/ · Aravis https://github.com/AravisProject/aravis
