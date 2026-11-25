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

위 구조는 설계안이며 아직 실제로 생성하지 않았다. 초기 구현에서는 불필요하게 파일을 세분화하지 않고 기능 규모에 따라 구조를 확장한다.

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
|