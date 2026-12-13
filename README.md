# 스마트 캠퍼스 IoT 관제 서비스

> 네트워크 구조 및 설계 · 기말 프로젝트 · 학번 **202201665**
>
> 센서 시뮬레이터의 MQTT 데이터를 **수집 → 검증 → 저장 → 상태 판정 → 경보 → 실시간 화면 → 환기 제어**까지
> 처리하는 서비스

| 항목 | 결과 |
|---|---|
| 공개 채점 (키트 v1.3.1) | **70.0 / 70** — [`grade-report/report.md`](grade-report/report.md) |
| 비공개 조건 모의 채점 (`--profile hidden`, 방 배치 · 이상치 시점 · 고장 강도 무작위) | **70.0 / 70** — [`docs/evidence/`](docs/evidence/) |
| 규칙 테스트 (Docker 없이 실행) | **32개 통과** — [`tests/test_rules.py`](tests/test_rules.py) |
| 토픽 prefix | `inu/sc6a9` |

---

## 1. 실행 방법

```bash
git clone https://github.com/yudalryu/NWPJ_smart-campus-iot.git
cd NWPJ_smart-campus-iot
docker compose up -d --build        # .env 없이 이것 한 번으로 뜬다
```

| 열기 | 주소 |
|---|---|
| 대시보드 | http://localhost:8000 |
| API 문서 (자동 생성) | http://localhost:8000/docs |

| 계정 | 아이디 / 비밀번호 | 권한 |
|---|---|---|
| 관리자 | `manager` / `manager-pass` | 조회 + 환기장치 제어 |
| 조회용 | `viewer` / `viewer-pass` | 조회만 (제어 → 403) |

- 비밀값은 `compose.yaml` 에서 `${VAR:-기본값}` 으로 받는다. 바꾸려면 `cp .env.example .env` 후 수정.
- **JWT 서명 키는 기본값이 없다.** `JWT_SECRET` 이 비어 있으면 앱이 기동할 때 무작위로 만든다 (재시작하면 다시 로그인).
- 호스트에 여는 포트는 **app 의 8000 하나**. 브로커 · 시뮬레이터는 내부 네트워크에만 있다.

```bash
docker compose ps                    # 3개 컨테이너 실행 확인
docker compose logs sim | head -30   # prefix · 방 · 기기 목록
docker compose down                  # 끝내기 (데이터까지 지우려면 -v)
```

---

## 2. 구조

```mermaid
flowchart LR
  subgraph docker[docker compose · 내부 네트워크]
    SIM[sim<br/>센서 12대] -- "MQTT QoS0/1<br/>LWT · status retain" --> MQ[(mosquitto<br/>계정 + ACL)]
    MQ -- "bridge 계정<br/>prefix/# 구독" --> APP
    APP -- "vent cmd (QoS1)" --> MQ
    subgraph APP[app · FastAPI 하나]
      direction TB
      IN[수신 큐] --> V[검증] --> D[중복 제거] --> ST[상태 판정] --> AL[경보 구간]
      D --> DB[(SQLite · WAL)]
    end
  end
  APP -- "REST + SSE<br/>:8000 (유일한 공개 포트)" --> WEB[브라우저 대시보드]
```

| 구간 | 프로토콜 | 신뢰성 장치 |
|---|---|---|
| sim → broker | MQTT 3.1.1, 센서 QoS0 · 문/환기 QoS1 | LWT 로 끊김 즉시 `offline`, status 는 retain |
| broker → app | MQTT, `bridge` 계정 | `on_connect` 에서 구독 → 재접속하면 자동 재구독, 고유 client_id (clash 방지) |
| app 내부 | 수신 스레드 → 큐 → 처리 스레드 1개 | 받은 시각을 큐에 넣기 **전에** 찍음, 0.2초마다 묶음 커밋 (burst 10배 대비) |
| app → browser | HTTP REST · SSE | JWT(HS256), SSE 는 `?token=`, 15초 ping, 끊기면 3초 뒤 재연결 |
| browser → sim | REST → MQTT cmd → ack | 같은 `cmd_id` 로 **한 번만** 발행, ack 없으면 데이터 토픽 `last_cmd` 로 확인, `Idempotency-Key` 10분 |

```text
app/
├── main.py          FastAPI 진입점 (API 먼저, 정적 파일은 마지막에 mount)
├── mqtt_client.py   bridge 계정 접속 · 구독 · 재접속 · 명령 발행
├── engine.py        처리 파이프라인 (검증 → 중복 → 상태 → 저장 → 경보 → SSE), 환기 명령 대기
├── validate.py      계약 4절 입력 검증 (거른 이유별로 집계)
├── state.py         계약 3절 online · stale · offline
├── alerts.py        계약 5절 경보 구간 (구간당 1건, 60초 병합, 문 120초)
├── store.py         SQLite 저장 · 조회 · 커서 페이지
├── auth.py          JWT 로그인 · 401/403
├── sse.py           SSE 브로드캐스트 (스레드 → 이벤트 루프)
├── routers/         /api/v1 엔드포인트
└── static/          대시보드 (HTML · CSS · JS, 외부 라이브러리 없음)
tests/test_rules.py  규칙 테스트 32개 (검증 · 경보 · 상태 · 저장 · 재시작 · 의심 증상)
```

---

## 3. 신뢰성 설계

> 측정값은 **최종 공개 채점(`grade-report/report.md`)** 기준. 괄호 안은 비공개 모의 채점 3회(seed 7 · 11 · 23)의 범위.

| 규칙 | 설계값 | 측정값 |
|---|---|---|
| 중복 제거 | `(device_id, epoch, seq)` 기본키, 검증 통과분만 저장 | 저장률 **100%** (3913 / 3913건), 중복 **0** |
| offline | status 토픽(LWT) 수신 즉시 | **1초**, 복귀도 1초 이내 |
| stale | 마지막 데이터 후 **30초** (vent 90초, door 제외), 0.5초마다 점검 | **30초** (25~29초) |
| 경보 | 조건 만족 메시지 도착 즉시, 문은 시간(120초)으로 판정, 끝난 뒤 60초 안 재발은 같은 건 | F1 **12/12**, 지연 **0.0~1.8초**, 중복 **0** |
| 환기 명령 | 1번만 발행, ack 대기 → 없으면 2초 뒤 `last_cmd`로 확인 → 12초 넘으면 failed | acked **0.1초**, ack 없음 · 늦은 ack **2.0초** |
| SSE 지연 p95 | 처리 즉시 전송 (imu 만 기기당 1초 1건) | **0.00초** |

**stale 이 왜 25~30초인가**

- 계약상 "마지막 데이터 후 30초"가 지나야 stale 이다.
- 채점기는 고장을 넣은 시각부터 재는데, 기기가 마지막으로 보낸 시각은 그보다 0~5초 앞이다.
- 그래서 25~30초가 정상 범위이고, 이보다 빠르게 만들면 정상 기기를 stale 로 잘못 표시하게 된다.

**경보가 아닌 '의심 증상'**

- 값 고착 · 시계 어긋남 · 연결 불안정은 계약 경보가 아니다.
- `/alerts` 에 넣지 않고(오경보 방지) 화면에만 보라색으로 표시한다.

**재시작에 강하게**

- 시뮬레이터 재시작: seq 가 1부터 다시 시작하면 새 묶음(epoch)으로 보고 이어서 저장한다. 진짜 중복은 그대로 버린다.
- 앱 재시작: 진행 중이던 경보 구간과 열린 문의 시각을 DB 에서 되살린다. 끝난 구간은 **실제로 끝난 시각**으로 복원해, 재시작 직후의 새 경보를 놓치지 않는다 (AI_LOG 9번).

---

## 4. 테스트 · 채점

```bash
python -m unittest discover -s tests -v     # 규칙 테스트 32개, 1초 이내 (Docker 불필요)

# 공개 채점 (약 12분) — 채점 전에 내 스택을 내려 8000 포트를 비운다
docker compose down
python <키트>/grader/grade.py . --sim-dir <키트>/sensor-sim
```

## 5. 고장 대응 시연

| 명령 | 기대 동작 |
|---|---|
| `docker compose exec sim simctl fault co2-01 spike -d 40` | CO2 칸이 점점 붉어지고 경보 팝업 · 경보 기록 (구간당 1건) |
| `docker compose exec sim simctl fault env-01 silent -d 60` | 약 30초 뒤 env-01 `STALE` |
| `docker compose exec sim simctl fault env-03 drop -d 40` | 즉시 `OFFLINE` → 복귀하면 `ONLINE` |
| `docker compose exec sim simctl fault power-01 malformed -d 30` | 저장 · 경보 없음, "데이터 검사" 탭에 버린 이유별 개수 |
| `docker compose exec sim simctl fault occupancy-01 dup -d 30` | 중복 저장 0, "중복이라 버림" 증가 |
| `docker compose exec sim simctl fault env-02 stuck -d 90` | 약 50초 뒤 보라색 🧊 값 고착 의심 (경보는 아님) |
| `docker compose exec sim simctl fault co2-02 skew -d 60` | 🕒 시계 어긋남 표시, 판정은 서버 시각이라 영향 없음 |
| `docker compose exec sim simctl fault env-03 clash -d 60` | 📶 연결 불안정 표시 |
| `docker compose restart sim` | seq 재시작 감지 → 데이터 계속 저장 (로그: `seq 재시작 감지`) |
| `docker compose restart mosquitto` | 앱이 자동 재접속 · 재구독 |

---

## 6. 개발 로드맵

| 단계 | 내용 | 커밋 | 확인 방법 |
|---|---|---|---|
| 0~3 | 키트 · 저장소 · 제출용 브로커 (계정 3개 + ACL) | `9c17659` · `4c29a41` · `fcd03df` | 익명 접속 거부, bridge 의 센서 토픽 쓰기 차단 |
| 5 | FastAPI 최소 기동 · health | `fcd03df` | `GET /api/v1/health` → 200 |
| 6 | MQTT 수신 · on_connect 구독 · 재접속 | `b93996a` | 브로커 재시작 후 재구독 |
| 7 | 입력 검증 · 중복 제거 · SQLite | `ecfc23c` | 무작위 메시지 2만 건으로 검증 규칙 대조 |
| 8 | 기기 상태 판정 | `93175cc` | offline 1초 · stale 26초 |
| 9 | 경보 구간 | `45295d1` | 무작위 구간 23,001개 대조 일치 |
| 10~12 | 처리 파이프라인 · 환기 제어 · JWT · SSE | `0f76f5f` · `929dcf6` | 공개 채점 70/70 |
| 13 | 관제 대시보드 · 규칙 테스트 | `dc64354` | 테스트 16개 통과 |
| 14 | 비공개 조건 모의 채점 | — | 70/70 |
| 14+ | 시뮬레이터 · 앱 재시작 대응 | `fix: 시뮬레이터 재시작…` | 재시작 전후 110/110 저장 |
| 14+ | 의심 증상 (고착 · 시계 · 연결 불안정) | `feat: 의심 증상…` | 테스트 28개, 경보 수 변화 없음 |
| 15 | README · AI_LOG · 설계 문서 · 캡처 | — | 제출 직전 공개 채점 |

## 7. 문서

- [`AI_LOG.md`](AI_LOG.md) — AI 활용 기록 (검증 방법 · 틀린 결과와 수정 포함)
- [`CONTRACT.md`](CONTRACT.md) — API · 토픽 계약 (키트 제공)
- [설계 문서 PDF](<docs/202201665_설계문서.pdf>) — 본문 4쪽 + 실행 화면 캡처 부록 (LMS 제출본과 같은 파일)
