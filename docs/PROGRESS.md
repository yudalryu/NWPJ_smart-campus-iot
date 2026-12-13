# Smart Campus IoT — Development Progress

최종 갱신: 2026-11-26

## 1. 현재 개발 상태

- 현재 단계: Phase 1 — 시험 기간 소규모 개발 (Phase 1-1 완료, 커밋 전)
- 개발 환경: 구축 완료
- 애플리케이션 구현: FastAPI 기본 구조 및 Health API 완료 (MQTT 수신 이후 기능 미착수)
- 브로커 보안: 제출용 ACL(mosquitto/acl) 생성 및 동작 확인
- 대시보드 구현: 미착수
- 자동 채점: 미실행
- 1차 제출: 미진행

## 2. 개발 환경

| 항목 | 설정 |
|---|---|
| OS | Windows |
| Editor | Visual Studio Code |
| Terminal | PowerShell |
| Container | Docker Desktop |
| Docker Backend | WSL 2 |
| Version Control | Git |
| Repository | NW_smart-campus-iot |
| Repository Visibility | Private |
| Main Branch | main |
| Project Path | C:\dev\NW_smart-campus-iot |
| Original Kit Path | C:\dev\network-final-kit |
| Contract Version | v1.3 |

## 3. 완료한 작업

### 개발 환경 구축

- [x] 교수님 제공 GitHub 프로젝트 키트 Clone
- [x] Docker Desktop 설치
- [x] WSL 2 환경 설정
- [x] Docker 엔진 실행 문제 해결
- [x] Docker 동작 확인
- [x] 교수님 제공 센서 시뮬레이터 실행
- [x] MQTT 데이터 구독 확인
- [x] 환기장치 ON 명령 테스트
- [x] ACK 응답 확인
- [x] 테스트용 Docker 서비스 종료

### 개인 프로젝트 구성

- [x] 개인 비공개 GitHub 저장소 생성
- [x] 개인 저장소 Clone
- [x] 필수 프로젝트 파일 복사
- [x] compose.yaml 구성
- [x] sim.yaml 구성
- [x] grading.json 구성
- [x] 학번 설정 및 확인
- [x] 초기 Git 등록 대상 검토
- [x] 초기 Git Commit
- [x] 초기 Git Push

### AI 인수인계 준비

- [x] CONTRACT.md 복사
- [x] docs 폴더 생성
- [x] AGENTS.md 작성
- [x] CLAUDE.md 작성
- [x] DEVELOPMENT_PLAN.md 작성
- [x] ARCHITECTURE.md 작성
- [x] PROGRESS.md 작성
- [x] AI_CODING_LOG.md 작성
- [x] 전체 문서 최종 검토 (2026-11-26 AI 인수인계 시 확인)
- [x] 문서 Git Commit 및 Push (0953fc1, origin/main 반영 확인)

### Phase 1-1 — FastAPI 기본 구조 및 Docker 연동 (2026-11-26)

- [x] CONTRACT.md 및 현재 프로젝트 파일 확인
- [x] 기존 compose.yaml 구성 확인 (app 서비스 정의가 이미 있어 수정하지 않음)
- [x] sensor-sim/sim.yaml 필요 여부 확인 → 불필요하여 삭제
- [x] mosquitto/acl 생성 (acl.example + 실제 prefix inu/sc6a9)
- [x] app/requirements.txt, app/Dockerfile, app/.dockerignore 작성
- [x] app/main.py, app/routers/health.py — GET /api/v1/health
- [x] Docker Compose 설정 검증, 이미지 빌드, 기동
- [x] Health API 응답 확인
- [x] 브로커 보안 및 시뮬레이터 MQTT 통신 유지 확인
- [x] ARCHITECTURE.md 8절 완성, 문서 체크 상태 정리
- [ ] Git Commit (사용자 확인 후 진행)

## 4. 확인된 테스트 결과

| 테스트 | 결과 |
|---|---|
| Docker 엔진 동작 | 성공 |
| 센서 시뮬레이터 실행 | 성공 |
| MQTT 데이터 수신 | 성공 |
| 환기장치 ON 명령 | 성공 |
| ACK 응답 | result: ok, state: on |
| 초기 Git Push | 사용자 완료 확인 |

위 테스트는 교수님 제공 환경 및 초기 프로젝트 구성에 대한 검증이다.

### Phase 1-1 검증 결과 (2026-11-26, 개인 저장소 작업 폴더에서 실제 실행)

| 테스트 | 명령 | 결과 |
|---|---|---|
| Compose 설정 검증 | `docker compose config --quiet` | 성공 (오류 없음) |
| 이미지 빌드 | `docker compose build` | app · sim 이미지 빌드 성공 |
| 스택 기동 | `docker compose up -d` → `docker compose ps` | mosquitto · sim · app 모두 running, 호스트 공개 포트는 app 8000 하나 |
| Health API | `curl.exe -i http://localhost:8000/api/v1/health` | `200 {"status":"ok"}` |
| 브로커 기동 | `docker compose logs mosquitto` | passwd 생성(sim, bridge, grader) 후 정상 실행 |
| prefix 확인 | `docker compose logs sim` | `prefix=inu/sc6a9` — 계산값과 일치, 방 gym · lounge · lab5, 기기 12대 |
| 익명 접속 거부 | `mosquitto_sub -t '#'` | `Connection Refused: not authorised` |
| grader 읽기 | `mosquitto_sub -u grader ... -t 'inu/sc6a9/#' -C 3` | 3건 수신 (status 메시지) |
| bridge 센서 토픽 쓰기 차단 | bridge로 `inu/sc6a9/gym/co2/co2-01`에 `x` 발행, grader로 같은 토픽 구독 | `x` 미수신 (정상 측정값만 수신) → 차단 확인. 단 `Denied PUBLISH` 로그는 출력되지 않음 (아래 주의 사항) |
| 환기장치 cmd/ack | `simctl cmd vent-01 on` + grader로 cmd/ack 구독 | cmd와 ack(`result: ok, state: on`) 모두 수신 |
| 시뮬레이터 발행 | `simctl stats` | 12대 모두 발행 중 |

자동 채점과 Fresh Clone 검증은 아직 실행하지 않았다.

### Phase 1-1 후속 결정 반영 (2026-11-26, LOG-002)

| 테스트 | 결과 |
|---|---|
| `log_type information` 추가 후 bridge 센서 토픽 발행 | `Denied` 로그 없음 → debug 필요 확인 |
| `log_type debug` 추가 후 같은 시험 | `Denied PUBLISH from ... 'inu/sc6a9/gym/co2/co2-01'` 출력 |
| debug 로그 발생량 (앱·채점기 구독 없음) | 30초에 251줄 → compose logging 10m × 3 제한 적용, `docker inspect`로 적용 확인 |
| app 기동 로그의 prefix | `topic_prefix=inu/sc6a9` — sim 로그 `prefix=inu/sc6a9`와 일치 |
| 환경 변수로 prefix 변경 | `MQTT_TOPIC_PREFIX=inu/stest docker compose config` → app에 `inu/stest` 전달 |
| prefix 형식 검증 | `/inu/sc6a9/` → `inu/sc6a9` 정리, `inu` · `inu/+` · 빈 값 → 오류 로그 (앱은 계속 동작) |
| 재기동 후 health · 익명 거부 | `200 {"status":"ok"}`, `not authorised` |

## 5. 미확인 및 주의 사항

- Fresh Clone 실행은 아직 검증하지 않았다. mosquitto/acl은 커밋해야 clone 사본에 포함된다.
- prefix는 `mosquitto/acl`과 compose의 `MQTT_TOPIC_PREFIX` 기본값 두 곳에 있다. 학번이 바뀌면 두 곳을 함께 바꾸고 sim 시작 로그의 `prefix=`와 대조한다.
- mosquitto debug 로그는 burst 고장 시 크게 늘어난다. 로그 크기는 제한했지만, 브로커 처리 지연에 영향이 있는지는 자동 채점(SSE 지연, 저장률)에서 확인한다.
- [제출 전] 공식 안내서의 제출물은 저장소 루트의 `AI_LOG.md`(AI 활용 5건 이상, AI 결과가 틀려 고친 사례 2건 이상)이다. 개발 중에는 docs/AI_CODING_LOG.md에 누적하고 제출 전에 정리한다.
- [제출 전] README.md에 실행 방법을 작성한다.
- 교수님 제공 sensor-sim 소스코드는 수정하지 않는다.
- 실제 비밀 키와 .env 파일은 Git에 등록하지 않는다.
- 기술 스택 및 애플리케이션 디렉터리 구조는 초기 설계안이다.
- 자동 채점기 사용 방법 및 제출 형식은 공식 자료를 확인한다.
- 구술평가는 이의제기 시 진행되는 절차이다.

## 6. 다음 작업

### 선행: Phase 1-1 Git Commit

- [ ] 변경 사항 검토 후 커밋 (app/, mosquitto/acl, mosquitto/mosquitto.conf, compose.yaml, .env.example, sensor-sim/sim.yaml 삭제, docs/)

### Phase 1-2 — MQTT 데이터 수신

목표: FastAPI 앱이 bridge 계정으로 브로커에 접속해 측정값·status 메시지를 수신

예상 소요 시간: 40분

- [ ] paho-mqtt 2.x 의존성 추가 (CallbackAPIVersion 명시)
- [x] topic prefix 전달 방식 결정 → compose `MQTT_TOPIC_PREFIX` (app/config.py에서 읽음)
- [ ] `<prefix>/+/+/+` (측정값), `<prefix>/+/+/+/status` 구독, `config.MQTT_TOPIC_PREFIX` 사용
- [ ] startup에서 loop_start(), 구독은 on_connect 안에서 수행 (재접속 시 재구독)
- [ ] 콜백 → asyncio는 loop.call_soon_threadsafe로 전달
- [ ] 토픽에서 room · type · device_id 파싱 (방 이름 하드코딩 금지)
- [ ] 수신 로그로 측정값 · status 수신 확인, 브로커 로그에 Denied 없음 확인
- [ ] 테스트 결과 기록 및 커밋

이번 작업에서는 DB 저장, 검증, 경보, 인증, 대시보드를 한꺼번에 구현하지 않는다.

## 7. 개발 일정 및 제약

- 12월 1일: 캡스톤 발표회
- 12월 3일: 영상처리 기말고사
- 12월 7일까지: 시험 대비 우선
- 시험 기간 일일 개발 시간: 30~60분 이내
- 12월 8일: 1차 서비스 완성 및 제출 목표
- 12월 9~12일: 오류 수정, 안정성 검증 및 디자인 개선
- 12월 13일: 최종본 제출 목표
- 12월 14일 자정: 제출 마감

## 8. 진행 기록

| 날짜 | 작업 | 상태 |
|---|---|---|
| 2026-11-25 | Docker 및 WSL 2 환경 구축 | 완료 |
| 2026-11-25 | 센서 및 MQTT 통신 검증 | 완료 |
| 2026-11-25 | 개인 저장소 구성 | 완료 |
| 2026-11-25~26 | 초기 Git Commit 및 Push | 완료 |
| 2026-11-26 | AI 인수인계 문서 작성 | 완료 |
| 2026-11-26 | Phase 1-1 FastAPI 기본 구조 · Health API · ACL | 완료 (커밋 전) |
| 2026-11-26 | Denied 로그(debug) · prefix 환경 변수 전달 | 완료 (커밋 전) |
| 다음 개발 세션 | Phase 1-2 MQTT 데이터 수신 | 예정 |

## 9. 자동 채점 현황

| 평가 항목 | 배점 | 현재 점수 |
|---|---:|---|
| 기동 및 API 계약 | 15 | 미측정 |
| 데이터 품질 | 15 | 미측정 |
| 기기 상태 판정 | 10 | 미측정 |
| 경보 | 15 | 미측정 |
| 환기장치 제어 | 10 | 미측정 |
| 보안 | 5 | 미측정 |
| 합계 | 70 | 미측정 |

실제로 자동 채점을 실행한 이후 결과를 갱신한다.