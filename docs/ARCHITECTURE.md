# Smart Campus IoT — System Architecture

## 1. 설계 목표

- CONTRACT.md의 공식 요구사항 충족
- 센서 데이터의 정확성과 신뢰성 확보
- 다양한 오류 상황에 대한 대응 및 복구
- 실시간 모니터링 및 제어
- 경보 시스템과 대시보드의 시각적 차별화
- 유지보수 및 테스트가 용이한 구조
- Fresh Clone 환경에서 재현 가능한 실행

## 2. 기술 스택

| 영역 | 기술 | 선정 이유 |
|---|---|---|
| Backend | Python, FastAPI | REST API 구현 및 검증 편의성 |
| MQTT Client | Paho MQTT | 센서 데이터 수신 및 장치 제어 |
| MQTT Broker | Eclipse Mosquitto 2 | 교수님 제공 환경 유지 |
| Database | SQLite | 간단한 배포 및 데이터 영속성 |
| Data Validation | Pydantic 및 검증 로직 | 비정상 데이터 처리 |
| Authentication | JWT | 인증 및 역할 기반 접근 제어 |
| Real-time Streaming | SSE | 실시간 센서 및 경보 전송 |
| Frontend | HTML, CSS, JavaScript | 간단한 실행 및 유지보수 |
| Visualization | Chart.js | 센서 데이터 시각화 |
| Deployment | Docker Compose | 실행 환경 일관성 |
| Version Control | Git, GitHub | 변경 이력 및 복구 |
| Testing | pytest, 공개 자동 채점기 | 기능 및 안정성 검증 |

기술 스택은 초기 제안이며, 공식 요구사항과 실제 구현 난이도에 따라 변경할 수 있다.

## 3. 전체 시스템 구조

```text
Sensor Simulator
       |
       | MQTT
       v
Mosquitto Broker
       |
       v
MQTT Client
       |
       v
Data Validation
       |
       v
Duplicate Detection
       |
       +-------------------+
       |                   |
       v                   v
SQLite Database       Status Manager
       |                   |
       |              Alert Engine
       |                   |
       +---------+---------+
                 |
                 v
           FastAPI Server
                 |
          +------+------+
          |             |
       REST API        SSE
          |             |
          +------+------+
                 |
                 v
        Web Dashboard
```

환기장치 제어는 Dashboard에서 FastAPI를 거쳐 MQTT Broker 및 Sensor Simulator로 전달하며, ACK 또는 상태 메시지를 통해 결과를 확인한다.

## 4. 프로젝트 디렉터리 설계안

```text
NW_smart-campus-iot/
├── app/
│   ├── Dockerfile
│   ├── requirements.txt
│   ├── main.py
│   ├── config.py
│   ├── database.py
│   ├── mqtt_client.py
│   ├── schemas.py
│   ├── auth.py
│   ├── services/
│   │   ├── readings.py
│   │   ├── validation.py
│   │   ├── device_status.py
│   │   ├── alerts.py
│   │   ├── commands.py
│   │   └── events.py
│   ├── routers/
│   │   ├── health.py
│   │   ├── auth.py
│   │   ├── devices.py
│   │   ├── readings.py
│   │   ├── alerts.py
│   │   ├── commands.py
│   │   └── events.py
│   ├── static/
│   │   ├── index.html
│   │   ├── css/
│   │   └── js/
│   └── tests/
├── docs/
├── mosquitto/
├── sensor-sim/
├── CONTRACT.md
├── AGENTS.md
├── CLAUDE.md
├── compose.yaml
├── grading.json
├── sim.yaml
└── README.md
```

위 구조는 설계안이다. 초기 구현에서는 불필요하게 파일을 세분화하지 않고 기능 규모에 따라 구조를 확장한다.

현재 실제로 생성된 파일 (2026-11-26, Phase 1-1):

- app/Dockerfile, app/requirements.txt, app/.dockerignore
- app/main.py — FastAPI 앱, `/api/v1` prefix로 라우터 등록
- app/routers/health.py — `GET /api/v1/health`
- app/config.py — 환경 변수(MQTT 접속 정보, `MQTT_TOPIC_PREFIX`) 읽기 및 prefix 형식 검증
- mosquitto/acl — acl.example에 실제 topic prefix(`inu/sc6a9`)를 반영한 제출용 ACL

### 브로커 계정과 ACL

| 계정 | 사용 주체 | 권한 (prefix = inu/sc6a9) |
|---|---|---|
| sim | 센서 시뮬레이터 | 측정값·status·ack 쓰기, vent cmd 읽기/쓰기 |
| bridge | FastAPI 앱 | `<prefix>/#` 읽기, vent cmd 쓰기만 |
| grader | 자동 채점기 | `<prefix>/#` 읽기만 |

- prefix는 `"inu/s" + sha256(학번)[:4]`로 시뮬레이터가 계산한다 (sensor-sim/simulator/config.py). 채점 때도 바뀌지 않는다.
- ACL 파일에만 prefix를 적고, 애플리케이션 코드에는 prefix·방 이름·기기 ID를 하드코딩하지 않는다.
- 브라우저는 브로커 계정을 갖지 않으며 모든 요청은 FastAPI를 거친다.
- ACL 거부 로그(`Denied PUBLISH`)는 mosquitto `log_type debug`에서만 출력되므로 debug를 켜고, compose `logging`(json-file, 10m × 3)으로 로그 크기를 제한한다.

### Topic prefix 전달 구조

```text
grading.json student_id ──(채점기가 STUDENT_ID 주입)──> sim: topic_prefix auto → inu/s<sha256 4자리>
compose app.environment.MQTT_TOPIC_PREFIX (기본값 inu/sc6a9) ──> app/config.py ──> 구독 토픽
mosquitto/acl (inu/sc6a9) ──> bridge · grader 권한 범위
```

- 공식 키트 확인 결과: 채점기는 `.grader-override.yaml`로 sim 서비스만 평가자 이미지로 바꾸고 `STUDENT_ID`(grading.json 값)와 `GRADE_SALT`만 주입한다. app · mosquitto 설정은 그대로 사용되고, prefix는 바뀌지 않는다 (CONTRACT.md 서두, 안내서 3.2).
- 앱은 prefix를 학번으로 계산하지 않고 환경 변수로만 받는다. prefix가 달라져야 하면 코드 수정 없이 `.env` 또는 compose 값과 ACL만 바꾼다.
- 앱은 `<prefix>` 뒤의 `<room>/<type>/<device_id>[/status|ack]`를 수신 토픽에서 읽으므로 방 이름 · 기기 구성이 바뀌어도 코드 변경이 필요 없다.
- prefix 형식이 `<앞칸>/<뒷칸>`이 아니면 기동은 유지하되 오류 로그를 남기고, 기동 로그에 사용 중인 prefix를 출력해 sim 로그와 대조할 수 있게 한다.

## 5. 주요 모듈

### 5.1 MQTT Client

- 센서 데이터 구독
- 기기 상태 메시지 수신
- 제어 명령 발행
- ACK 메시지 수신
- 연결 끊김 및 재접속 처리
- 비정상 메시지로 인한 서비스 중단 방지

### 5.2 Data Validation

- JSON 형식 검증
- 필수 필드 검증
- 데이터 타입 검증
- 센서별 측정 범위 검증
- 비정상 데이터 폐기
- 중복 데이터 처리

유효하지 않은 데이터는 저장, 경보 발생 및 reading 이벤트 전송 대상에서 제외한다.

### 5.3 Database

주요 데이터 관리 대상:

- Devices
- Readings
- Alerts
- Commands
- Idempotency Records

설계 원칙:

- device_id와 seq 조합을 이용한 중복 저장 방지
- 서버 수신 시각 기록
- 원본 센서 데이터 보존
- 조회 성능을 고려한 인덱스 구성
- Docker Volume을 통한 데이터 영속성
- SQLite WAL 적용 검토
- 동시 접근 및 트랜잭션 안정성 확보

### 5.4 Device Status Manager

- Online
- Stale
- Offline

기기 유형별 상태 판정 기준을 적용한다.

명시적 상태 메시지, 마지막 데이터 수신 시각, 정상 복귀 여부를 종합하여 판정한다.

구체적인 시간 기준 및 예외 조건은 CONTRACT.md를 따른다.

### 5.5 Alert Engine

| 경보 유형 | 의미 |
|---|---|
| overheat | 고온 위험 |
| co2_high | 이산화탄소 농도 초과 |
| overload | 전력 과부하 |
| over_capacity | 수용 인원 초과 |
| door_open_long | 출입문 장시간 개방 |
| fall | 낙상 의심 |

설계 원칙:

- 공식 임계값 준수
- 서버 수신 시각 기준 처리
- 경보 발생 구간 관리
- 동일 구간의 중복 경보 방지
- 경보 재발 및 병합 처리
- 장시간 개방 조건의 주기적 확인
- 정상 범위 복귀 처리
- 경보 이력 저장 및 실시간 전달

UI에서 사용하는 추가 위험도 표시와 공식 경보 발생 규칙은 구분한다.

### 5.6 Command Manager

- 환기장치 ON/OFF 제어
- Manager 권한 확인
- 제어 요청 및 응답 연결
- ACK 수신 확인
- 상태 메시지를 통한 제어 결과 확인
- 응답 제한 시간 준수
- Idempotency-Key 처리
- 중복 명령 발행 방지

### 5.7 Authentication

- JWT 기반 인증
- Viewer 및 Manager 역할 구분
- 권한 없는 제어 요청 차단
- 잘못된 토큰 처리
- 비밀 키 및 인증 정보 보호
- 공식 API별 인증 예외 조건 준수

### 5.8 SSE

- 실시간 센서 데이터 전송
- 경보 이벤트 전송
- 기기 상태 변경 이벤트 전송
- 클라이언트 연결 종료 처리
- 재연결 지원
- 느린 클라이언트로 인한 전체 서비스 지연 방지

## 6. REST API 구성

기본 경로: /api/v1

| Method | Endpoint | 기능 |
|---|---|---|
| GET | /health | 서비스 상태 확인 |
| POST | /auth/login | 로그인 |
| GET | /devices | 기기 목록 및 상태 |
| GET | /readings | 센서 데이터 조회 |
| GET | /alerts | 경보 이력 조회 |
| POST | /devices/{device_id}/commands | 환기장치 제어 |
| GET | /events | SSE 실시간 이벤트 |

정확한 경로, 필드, 인증 방식, 응답 코드 및 데이터 형식은 CONTRACT.md를 기준으로 구현한다.

## 7. 대시보드 설계 방향

### 디자인 콘셉트

Smart Campus Control Center

실제 대학 시설관리 담당자가 사용하는 통합 관제 시스템을 목표로 한다.

### 주요 화면

1. Overview
   - 전체 기기 현황
   - 정상, 지연, 오프라인 상태
   - 현재 위험 상황
   - 최근 경보
   - 공간별 상태 요약

2. Space Monitoring
   - 공간별 센서 데이터
   - 온도, 습도, CO₂, 인원, 전력
   - 실시간 변화 그래프

3. Alert Center
   - 경보 종류 및 발생 위치
   - 발생 시각
   - 경보 이력
   - 위험도 표시
   - 경보 필터링
   - 정상 범위 복귀 정보

4. Device Management
   - 기기별 상태
   - 마지막 데이터 수신 시각
   - 환기장치 제어
   - 명령 처리 결과

5. System Health
   - 실시간 연결 상태
   - 마지막 갱신 시각
   - 비정상 데이터 처리 현황
   - 중복 데이터 처리 현황

### 디자인 원칙

- 정보의 중요도에 따른 시각적 계층
- 일관된 색상 및 타이포그래피
- 정상 상태와 위험 상태의 명확한 구분
- 색상뿐 아니라 아이콘과 텍스트를 함께 사용
- 과도한 애니메이션 및 시각적 장식 지양
- 경보 발생 시 빠른 상황 파악 지원
- 실제 데이터 기반 시각화
- 데이터 미수신 및 연결 오류 상태 표시
- 사용자 권한에 따른 기능 구분

최종 색상, 레이아웃 및 디자인 시스템은 추후 별도로 결정한다.

## 8. 오류 대응 설계

| 오류 상황 | 대응 방향 |
|---|---|
| 데이터 누락 | 누락을 임의 데이터로 보완하지 않음 |
| 중복 데이터 (dup) | `(device_id, seq)` 유일 제약으로 한 번만 저장, 중복은 경보·SSE에도 반영하지 않음 |
| 순간 대량 수신 (burst) | MQTT 콜백은 큐에 넣기만 하고 저장은 별도 처리로 분리, imu는 SSE 전송을 줄여 화면 부하 방지 |
| 잘못된 JSON / 필수 필드 누락 / 타입 오류 / 범위 초과 (malformed) | CONTRACT.md 4절 기준으로 저장 전에 폐기하고 개수만 집계, 저장·경보·SSE에 사용하지 않음 |
| 센서 시각 불일치 (skew) | 모든 시간 판정은 서버 수신 시각(received_at) 기준, 기기 `ts`는 저장·표시용으로만 사용 |
| 기기 연결 끊김 (drop) | retain + LWT로 오는 `…/status`의 `offline`을 즉시 반영, 다시 `online`이 오거나 데이터가 오면 복귀 |
| 데이터만 중단 (silent) | 마지막 수신 시각 기준으로 30초(vent 90초) 초과 시 stale, door는 stale 판정 제외 |
| MQTT 브로커 연결 끊김 | paho 자동 재접속, 구독은 `on_connect` 안에서 수행해 재접속 시 다시 구독 |
| 경보 조건 반복 | 기기·유형별 구간(episode) 상태를 유지, 종료 후 60초 안에 재발하면 같은 구간으로 보고 경보를 새로 만들지 않음 |
| 환기장치 ACK 누락 (no-ack) | 대기 시간 안에 ack가 없으면 vent 측정값의 `state`로 확인(`state_confirmed`), 확인 불가 시 `failed`, 응답은 15초 이내 |
| 환기장치 ACK 지연 (slow-ack) | 재전송이 필요하면 같은 `cmd_id`로 보내 기기 측 중복 처리(duplicate)를 이용 |
| 동일 제어 요청 반복 | `Idempotency-Key`별 응답을 10분간 보관, 재요청 시 같은 응답을 돌려주고 MQTT를 다시 발행하지 않음 |
| 잘못된·누락된 인증 토큰 | 401 반환, 권한 부족은 403 |
| SSE 연결 중단 | 클라이언트별 큐를 두고 연결 종료 시 정리, 느린 클라이언트가 전체 전송을 막지 않도록 처리, 브라우저는 EventSource 자동 재연결 |
| Docker 서비스 재시작 | `restart: unless-stopped`, DB는 `appdata` 볼륨에 저장, 브로커 계정 파일은 시작 시 entrypoint.sh가 재생성 |
| Fresh Clone 실행 | `.env` 없이 compose 기본값으로 기동, 필요한 설정 파일(mosquitto/acl 등)은 저장소에 포함 |

구체적인 수치와 판정 기준은 CONTRACT.md를 따르며, 각 항목은 해당 기능을 구현하는 단계에서 실제 검증 후 결과를 AI_CODING_LOG.md에 기록한다. 현재(Phase 1-1) 구현된 항목은 없다.