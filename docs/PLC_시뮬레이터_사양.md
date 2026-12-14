# PLC 시뮬레이터 사양

작성 2026-12-09, 2026-12-10 충진기 구조 반영 · **2026-12-10 구현** (`src/roottech/plc_sim/`). 구현하면서 바뀌는 점은 이 문서에 고쳐 적는다.

## 1. 목적

충진기 PLC(LS XGB) 대신 Modbus TCP 서버로 동작해, 비전 프로그램의 PLC 통신을 실제 충진기 없이 개발하고 시험한다.

- 비전 프로그램 입장에서는 실제 PLC와 똑같이 보여야 한다. 바뀌는 것은 IP와 포트뿐이다
- 주소 변환·워드 순서·배율은 아직 업체에서 받지 못했으므로 모두 설정 파일로 둔다. 답이 오면 그 파일만 고친다

## 2. 확정된 범위 (2026-12-09)

| 항목 | 결정 |
|---|---|
| 흉내 낼 범위 | 값 저장 + D2100을 받으면 가이드가 그 위치로 움직이며 D2110이 바뀌는 동작 |
| 화면 | 레지스터를 보고 고칠 수 있는 작은 창 + 창 없이 도는 모드(자동 테스트용) |
| 주소 맵 | 설정 파일. 비전 프로그램과 **같은 파일**을 쓴다 |
| 실제 PLC 흉내 | FC06 거부, 연결 끊김·응답 지연·무응답·오류 응답을 일부러 낼 수 있게 |
| 포트 | 기본 5020 (리눅스에서 502는 관리자 권한 필요) |
| 아직 없는 주소 | 맵 파일에 "가정"으로 표시해 넣는다 |

## 3. 주소 맵 파일

비전 프로그램과 시뮬레이터가 함께 읽는 파일이다. 위치: `config/plc_map.yaml` (아래 내용으로 만들었다).

```yaml
# 충진기 PLC 주소 맵
# assumed: true 는 업체 확인 전 가정값이다.
#   - 시뮬레이터에서는 쓴다.
#   - 비전 프로그램은 실제 PLC에 연결됐을 때 assumed 항목에 쓰지 않는다.

conversion:
  table: holding          # 보유 레지스터 (FC03 읽기, FC16 쓰기)
  d_offset: 0             # 레지스터 번호 = D번호 - d_offset  (가정. XG5000 Modbus 설정의 워드 영역 시작 주소)
  word_order: low_first   # DOUBLE WORD의 하위 워드가 앞 주소 (가정. LS PLC의 일반적인 방식)
  signed: true            # 32비트 부호 있는 정수 (가정)
  unit_id: 1              # 국번 (가정)

items:
  # 피스톤 (충진 서보): 흡입량과 3단계 토출. 업체 맵에 있음. 위치는 읽기만
  # 1·2·3차 상승 속도는 비전이 계산해 보낼 자리 (2026-12-14, 임시 계산식). 쓰기 허용·단위 확인 전이라 assumed_scale
  - {key: fill_down_pos,   label: 충진 하강 위치(흡입량), addr: D2000, type: dword, scale: 1,  unit: raw}
  - {key: fill_down_speed, label: 충진 하강 속도,       addr: D2002, type: dword, scale: 1,  unit: raw}
  - {key: rise1_pos,       label: 1차 상승 위치,        addr: D2004, type: dword, scale: 1,  unit: raw}
  - {key: rise1_speed,     label: 1차 상승 속도,        addr: D2006, type: dword, scale: 1,  unit: raw, dir: to_plc, assumed_scale: true}
  - {key: rise2_pos,       label: 2차 상승 위치,        addr: D2008, type: dword, scale: 1,  unit: raw}
  - {key: rise2_speed,     label: 2차 상승 속도,        addr: D2010, type: dword, scale: 1,  unit: raw, dir: to_plc, assumed_scale: true}
  - {key: rise3_speed,     label: 3차 상승 속도,        addr: D2012, type: dword, scale: 1,  unit: raw, dir: to_plc, assumed_scale: true}
  # 용기 가이드: 업체 맵에 있음 (배율만 가정)
  - {key: container_od,    label: 용기 직경(가이드 높이), addr: D2100, type: dword, scale: 10, unit: mm, dir: to_plc,   assumed_scale: true}
  - {key: guide_pos,       label: 용기 가이드 현재 위치, addr: D2110, type: dword, scale: 10, unit: mm, dir: from_plc, assumed_scale: true}
  # 아래는 업체에 요청한 항목의 자리만 잡아 둔 것 (주소 자체가 가정)
  - {key: model_no,        label: 현재 제품 No.(1~100),   addr: D2120, type: word,  scale: 1,  unit: "",  dir: from_plc, assumed: true}
  - {key: guide_auto,      label: 용기 사이즈 자동선택(1=자동), addr: D2130, type: word, scale: 1, unit: "", dir: from_plc, assumed: true}
  - {key: nozzle_wait_pos,    label: 노즐 대기위치,       addr: D2200, type: dword, scale: 10, unit: mm, dir: to_plc, assumed: true}
  - {key: nozzle_wait_speed,  label: 노즐 대기위치 속도,  addr: D2202, type: dword, scale: 1,  unit: raw, dir: to_plc, assumed: true}
  - {key: nozzle_start_pos,   label: 노즐 충진 시작위치,  addr: D2204, type: dword, scale: 10, unit: mm, dir: to_plc, assumed: true}
  - {key: nozzle_start_speed, label: 노즐 충진 시작위치 속도, addr: D2206, type: dword, scale: 1, unit: raw, dir: to_plc, assumed: true}
  - {key: nozzle_end_pos,     label: 노즐 충진 완료위치,  addr: D2208, type: dword, scale: 10, unit: mm, dir: to_plc, assumed: true}
  - {key: nozzle_end_speed,   label: 노즐 충진 완료위치 속도, addr: D2210, type: dword, scale: 1, unit: raw, dir: to_plc, assumed: true}
  - {key: nozzle_cur_pos,     label: 노즐 서보 현재위치,  addr: D2220, type: dword, scale: 10, unit: mm, dir: from_plc, assumed: true}
```

- `scale: 10`은 "레지스터 값 = mm × 10" (0.1 mm 단위)이다. 충진기 화면이 `123.4`처럼 소수 1자리로 보여 주는 데서 짐작한 가정이다
- 비전 프로그램은 실제 PLC(`plc.mode: real`)에 연결됐을 때 `assumed` 항목과 `assumed_scale` 항목 모두에 쓰지 않는다 (2026-12-10 결정). 배율이 틀린 채로 D2100에 쓰면 가이드가 엉뚱한 위치로 움직이기 때문이다. 그래서 지금은 실제 PLC에 아무것도 쓰지 않는다. 업체 답(A2·A3)을 받아 맵을 고치고 `assumed_scale`을 지우면 D2100을 쓴다. 실제 PLC에서 `assumed` 항목은 읽지도 않는다
- `dir`이 없는 항목(D2000~D2012, 피스톤)은 읽기만 한다. 비전 쪽 쓰기 대상이 확정되면 바꾼다
- 노즐·제품 No.·자동선택 항목의 주소(D2120~D2220)는 자리만 잡아 둔 임의 값이다. 업체 답(`docs/충진기_업체_확인목록.md`)을 받으면 바꾼다
- 측정 요청·완료 같은 신호 주소는 업체 답을 받은 뒤 추가한다

## 4. 동작

**레지스터**
- 시작할 때 맵의 모든 항목을 만든다. 초기값은 맵 파일 옆 `config/plc_sim_initial.yaml`에서 읽고, 없으면 0. 가이드 현재 위치 기본값은 50.0 mm
- 레지스터 영역은 맵에 있는 주소만 연다. 맵에 없는 주소를 읽거나 쓰면 예외 응답 02(Illegal Data Address)를 돌려준다. 주소를 잘못 계산한 버그를 잡기 위해서다. `strict: false`로 끌 수 있다

**가이드 이동**
- 자동선택(`guide_auto` = 1, 시뮬레이터 초기값 1)일 때만 움직인다. 0이면 D2100이 바뀌어도 그대로다
- D2100 두 워드가 FC16 한 번으로 써지면, 그 값을 목표로 D2110이 일정 속도(기본 20 mm/s)로 움직인다. 50 ms마다 갱신
- 목표가 범위(기본 10.0~110.0 mm) 밖이면 움직이지 않고 기록에 "범위 밖"을 남긴다
- "가이드 멈춤" 오류를 켜면 D2110이 움직이지 않는다 (비전 쪽 시간 초과 처리 시험용)

**실제 PLC 흉내**
- **FC06(단일 레지스터 쓰기)은 예외 응답으로 거부한다.** LS XBL-EMTA 매뉴얼의 서버 기능 코드 표에 FC06이 없기 때문이다. 예외 코드는 01(Illegal Function)을 쓰고, pymodbus에서 01을 내기 어려우면 02로 한다
- DOUBLE WORD 항목의 한 워드만 쓰는 요청(두 워드 중 하나만 범위에 들어오는 쓰기)은 받아들이되 기록에 경고를 남긴다
- 지원하는 기능 코드: 03(읽기), 04(읽기, 같은 영역을 보여 줌), 16(여러 레지스터 쓰기)

## 5. 오류 주입

창의 버튼과 자동 테스트용 함수 둘 다로 켜고 끈다.

| 오류 | 동작 | 시험하려는 것 |
|---|---|---|
| 연결 끊기 | 연결된 클라이언트를 모두 끊는다 | 비전 쪽 자동 재연결 |
| 서버 정지 / 재시작 | 포트를 닫았다 다시 연다 | PLC 꺼짐·재부팅 |
| 응답 지연 | 모든 응답을 지정한 ms만큼 늦춘다 | 시간 제한 설정 |
| 무응답 | 지정한 시간 동안 요청을 받기만 하고 답하지 않는다 | 시간 초과 처리 |
| 쓰기 거부 | 지정한 주소 쓰기에 예외 04(Server Device Failure) | 전송 실패 표시 |
| 가이드 멈춤 | D2110이 움직이지 않음 | 가이드 도달 시간 초과 |

## 6. 창 (PC 모니터에서 마우스로 쓰는 개발 도구)

- 위: 서버 상태(포트, 연결된 클라이언트 수, 마지막 요청 시각), [서버 정지/시작]
- 가운데: 레지스터 표. 열은 이름, D주소, 레지스터 번호, 원시값(워드), 변환값(mm 등), 가정 여부. 값은 직접 고칠 수 있다. 가정 항목은 회색 글자
- 오른쪽: 가이드 위치 막대(현재·목표), 오류 주입 버튼과 입력칸
- 아래: 요청 기록 최근 200줄 (시각, 기능 코드, 시작 주소, 개수, 값, 결과)

## 7. 실행과 테스트

```bash
python -m roottech.plc_sim                    # 창 모드, 0.0.0.0:5020
python -m roottech.plc_sim --headless         # 창 없이 (Ctrl+C로 종료)
python -m roottech.plc_sim --port 5021 --map config/plc_map.yaml --initial config/plc_sim_initial.yaml
```

그 밖의 옵션: `--host`, `--no-strict`(맵에 없는 주소도 허용), `--guide-speed`(mm/s). 시작값은 `config/plc_sim_initial.yaml`.

**어디서 돌리나 (2026-12-10 결정)**: 코드는 이 레포 하나에 두고, 평소 개발과 자동 테스트는 운영 PC 안에서 `127.0.0.1:5020`으로 돌린다. 실제 구성처럼 LAN 케이블을 거쳐 시험할 때(NUC LAN 포트, 고정 IP, 케이블 뽑기)는 **윈도우 PC**에서 같은 코드를 돌린다.

**윈도우 PC에서 실제 PLC처럼 띄우기**
1. Python 3.12를 설치하고 레포를 받는다
2. `py -3.12 -m venv .venv` → `.venv\Scripts\pip install -r requirements.txt` → `.venv\Scripts\pip install -e .`
3. `.venv\Scripts\python -m roottech.plc_sim --port 502` (윈도우는 502에 관리자 권한이 필요 없다)
4. 처음 실행할 때 뜨는 Windows 방화벽 창에서 허용하거나, 인바운드 규칙으로 TCP 502를 연다
5. 두 PC를 같은 대역 고정 IP로 맞추고, 운영 PC 설정 화면의 PLC에서 IP·포트를 그 PC로 바꾼다. 연결 대상은 "시뮬레이터"로 둔다 (실제 PLC 모드에서는 가정 항목을 쓰지 않으므로)

**pytest 픽스처**: 빈 포트에 시뮬레이터를 창 없이 띄우고 `(host, port, sim)`을 넘겨준다. `sim`으로 레지스터 값 확인과 오류 주입을 한다. 비전 프로그램 PLC 모듈에 다음 테스트를 둔다. 픽스처는 `tests/conftest.py`의 `plc_sim`, 테스트는 `tests/test_plc_sim.py`(통신)와 `tests/test_ui.py`(화면 흐름)에 있고 모두 통과한다 (2026-12-10).

| 테스트 | 기대 결과 |
|---|---|
| D2100에 52.3 mm 쓰기 | 레지스터 2100·2101에 523이 들어가고, 다시 읽으면 52.3 |
| 쓰기 후 가이드 이동 | D2110이 52.3 mm에 도달 |
| 자동선택 꺼짐 | D2100을 써도 가이드가 움직이지 않고, 비전 화면이 "자동선택 아님"을 알림 |
| FC06을 쓰지 않음 | 시뮬레이터 기록에 FC06 요청이 없음 |
| DOUBLE WORD 한 번에 쓰기 | 한 워드만 쓴 경고가 없음 |
| 연결 끊기 후 | 비전 쪽이 재연결하고 상태를 "연결"로 되돌림 |
| 무응답 | 시간 초과 오류를 화면에 알리고 멈추지 않음 |
| 가정 항목 | 실제 PLC 모드에서는 assumed 항목(노즐 값 등) 쓰기를 거부 |

## 8. 구현 메모

- **서버는 pymodbus를 쓰지 않고 asyncio로 Modbus TCP(MBAP + FC03/04/16)를 직접 구현했다** (2026-12-10). 설치된 pymodbus 3.16은 서버 데이터 저장소(`ModbusDeviceContext`)를 폐기 예정으로 두고 `SimDevice` 방식으로 바꾸는 중이라, 저장소를 상속하는 방식은 버전마다 깨질 수 있다. 직접 구현하면 FC06 거부(예외 01), 무응답, 지연, 연결 끊기를 정확히 흉내 낼 수 있다. 비전 쪽 클라이언트는 pymodbus(`ModbusTcpClient`, 인자 이름 `device_id`)를 쓰므로 테스트에서 서로 다른 두 구현이 맞물려 검증된다
- 서버는 별도 스레드의 asyncio 루프에서 돌리고, 창은 0.1초마다 레지스터를 읽어 표시한다. 창 없는 모드에서는 Qt를 불러오지 않는다
- pymodbus 동기 클라이언트는 연결이 끊기면 다음 요청에서 스스로 다시 연결한다. 비전 쪽은 요청이 실패하면 연결을 닫고 `plc.reconnect_s`마다 다시 맺는다
- 맵 파일을 읽고 D주소를 레지스터 번호로 바꾸고 값을 워드 2개로 나누는 코드는 비전 프로그램과 시뮬레이터가 **같은 모듈**을 쓴다. 변환 규칙이 두 군데로 갈라지지 않게 하기 위해서다

## 9. 실제 PLC와 다를 수 있는 것

업체 답이 오면 확인하고 맵 파일을 고친다.

| 항목 | 시뮬레이터 가정 |
|---|---|
| D주소 → 레지스터 번호 | D2100 → 2100 (`d_offset: 0`) |
| 워드 순서 | 하위 워드가 앞 주소 |
| 배율·부호 | mm × 10, 부호 있음 |
| 국번 | 1 |
| 포트 | 5020 (실제 502) |
| 동시 연결 수 | 제한 없음 (실제 모듈은 제한이 있을 수 있음) |
| 응답 속도 | 즉시 (실제는 수 ms~수십 ms) |
| 입력 레지스터(FC04) | 보유 레지스터와 같은 값 |
