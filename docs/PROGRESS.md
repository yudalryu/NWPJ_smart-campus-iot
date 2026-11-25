# Smart Campus IoT — Development Progress

최종 갱신: 2026-11-26

## 1. 현재 개발 상태

- 현재 단계: Phase 0 — 개발 환경 구축 및 AI 인수인계 준비
- 개발 환경: 구축 완료
- 애플리케이션 구현: 미착수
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
- [ ] AI_CODING_LOG.md 작성
- [ ] 전체 문서 최종 검토
- [ ] 문서 Git Commit 및 Push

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

개인 애플리케이션의 기능 구현 및 자동 채점 결과는 아직 존재하지 않는다.

## 5. 미확인 및 주의 사항

- 개인 저장소의 전체 서비스 실행은 아직 검증하지 않았다.
- sensor-sim 내부에 복사된 sim.yaml의 필요 여부를 확인한다.
- 교수님 제공 sensor-sim 소스코드는 수정하지 않는다.
- 실제 비밀 키와 .env 파일은 Git에 등록하지 않는다.
- 기술 스택 및 애플리케이션 디렉터리 구조는 초기 설계안이다.
- 자동 채점기 사용 방법 및 제출 형식은 공식 자료를 확인한다.
- 구술평가는 이의제기 시 진행되는 절차이다.

## 6. 다음 작업

### Phase 1 — 첫 번째 개발 작업

목표: FastAPI 기본 구조 및 Docker 연동

예상 소요 시간: 30~60분

- [ ] CONTRACT.md 및 현재 프로젝트 파일 확인
- [ ] 기존 compose.yaml 구성 확인
- [ ] sensor-sim 내부 설정 파일의 필요 여부 확인
- [ ] FastAPI 최소 실행 환경 구성
- [ ] Python 의존성 파일 작성
- [ ] FastAPI Dockerfile 작성
- [ ] FastAPI 서비스와 Docker Compose 연동
- [ ] 공식 Health API 구현
- [ ] Docker Compose 실행
- [ ] Health API 응답 확인
- [ ] 기존 MQTT 및 시뮬레이터 동작 유지 확인
- [ ] 테스트 결과 기록
- [ ] Git Commit

이번 작업에서는 MQTT 데이터 저장, 경보, 인증, 대시보드 등 다른 기능을 한꺼번에 구현하지 않는다.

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
| 2026-11-26 | AI 인수인계 문서 작성 | 진행 중 |
| 다음 개발 세션 | FastAPI 기본 구조 및 Docker 연동 | 예정 |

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