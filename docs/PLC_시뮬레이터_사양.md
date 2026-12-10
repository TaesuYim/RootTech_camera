# PLC 시뮬레이터 사양

작성 2026-12-09, 2026-12-10 충진기 구조 반영 · 구현 전 사양. 구현하면서 바뀌는 점은 이 문서에 고쳐 적는다.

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

비전 프로그램과 시뮬레이터가 함께 읽는 파일이다. 위치 제안: `config/plc_map.yaml`.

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
  # 피스톤 (충진 서보): 흡입량과 3단계 토출. 업체 맵에 있음
  - {key: fill_down_pos,   label: 충진 하강 위치(흡입량), addr: D2000, type: dword, scale: 1,  unit: raw}
  - {key: fill_down_speed, label: 충진 하강 속도,       addr: D2002, type: dword, scale: 1,  unit: raw}
  - {key: rise1_pos,       label: 1차 상승 위치,        addr: D2004, type: dword, scale: 1,  unit: raw}
  - {key: rise1_speed,     label: 1차 상승 속도,        addr: D2006, type: dword, scale: 1,  unit: raw}
  - {key: rise2_pos,       label: 2차 상승 위치,        addr: D2008, type: dword, scale: 1,  unit: raw}
  - {key: rise2_speed,     label: 2차 상승 속도,        addr: D2010, type: dword, scale: 1,  unit: raw}
  - {key: rise3_speed,     label: 3차 상승 속도,        addr: D2012, type: dword, scale: 1,  unit: raw}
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
python -m <패키지>.plc_sim                    # 창 모드, 0.0.0.0:5020
python -m <패키지>.plc_sim --headless         # 창 없이
python -m <패키지>.plc_sim --port 5021 --map config/plc_map.yaml
```

패키지 이름과 위치는 프로젝트 구조를 정할 때 함께 정한다.

**pytest 픽스처**: 빈 포트에 시뮬레이터를 창 없이 띄우고 `(host, port, sim)`을 넘겨준다. `sim`으로 레지스터 값 확인과 오류 주입을 한다. 비전 프로그램 PLC 모듈에 다음 테스트를 둔다.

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

- pymodbus 3.x의 비동기 TCP 서버를 쓴다. 3.x 안에서도 함수·인자 이름이 바뀌어 왔으므로(예: 국번 인자 이름) 설치된 버전의 문서를 확인한다. `requirements.txt`는 `pymodbus>=3.9,<4`
- 서버는 별도 스레드의 asyncio 루프에서 돌리고, 창은 0.1초마다 레지스터를 읽어 표시한다. 창 없는 모드에서는 Qt를 불러오지 않는다
- 쓰기 감지(가이드 이동, 한 워드 쓰기 경고)와 FC06 거부는 데이터 저장소를 상속해 쓰기 함수에서 처리하는 방식을 먼저 검토한다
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
