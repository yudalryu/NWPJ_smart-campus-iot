"""환경 변수에서 앱 설정을 읽는다.

topic prefix 는 코드에 적지 않고 compose 의 MQTT_TOPIC_PREFIX 로 받는다.
방 이름 · 기기 ID 는 설정으로 받지 않고, 수신한 토픽에서 읽어 낸다 (채점 때 방 이름이 바뀌므로).
"""
import logging
import os

log = logging.getLogger("config")


def _topic_prefix(raw: str) -> str:
    """앞뒤 '/' 를 정리하고 '<앞칸>/<뒷칸>' 형식인지 확인한다.

    잘못된 값이어도 앱 기동은 막지 않는다 (health 등 다른 API 는 동작해야 하므로).
    대신 오류 로그를 남겨 원인을 바로 찾을 수 있게 한다.
    """
    prefix = raw.strip().strip("/")
    parts = prefix.split("/") if prefix else []
    if len(parts) != 2 or any(not p or p in ("+", "#") for p in parts):
        log.error("MQTT_TOPIC_PREFIX 형식 오류: %r (기대: '<앞칸>/<뒷칸>', 와일드카드 불가)", raw)
    return prefix


# ── MQTT ────────────────────────────────────────────────────────────────
MQTT_HOST = os.environ.get("MQTT_HOST", "mosquitto")   # 컨테이너 안에서 localhost 는 자기 자신
MQTT_PORT = int(os.environ.get("MQTT_PORT", "1883"))
MQTT_USER = os.environ.get("MQTT_USER", "")
MQTT_PW = os.environ.get("MQTT_PW", "")
MQTT_TOPIC_PREFIX = _topic_prefix(os.environ.get("MQTT_TOPIC_PREFIX", ""))
STUDENT_ID = os.environ.get("STUDENT_ID", "")

# ── 저장 ────────────────────────────────────────────────────────────────
DB_PATH = os.environ.get("DB_PATH", "/data/app.db")     # compose 의 appdata 볼륨

# ── 로그인 계정 (채점용 테스트 계정 — grading.json 의 accounts 와 같아야 한다) ──
VIEWER_USER = os.environ.get("VIEWER_USER", "viewer")
VIEWER_PW = os.environ.get("VIEWER_PW", "viewer-pass")
MANAGER_USER = os.environ.get("MANAGER_USER", "manager")
MANAGER_PW = os.environ.get("MANAGER_PW", "manager-pass")
# JWT 서명 키는 기본값을 두지 않는다. 비어 있으면 auth.py 가 기동할 때 무작위로 만든다.
JWT_SECRET = os.environ.get("JWT_SECRET", "")
JWT_TTL_S = int(os.environ.get("JWT_TTL_S", str(12 * 3600)))

# ── 환기장치 명령 (계약: 15초 안에 응답) ──────────────────────────────────
ACK_GRACE_S = 2.0     # 데이터 토픽으로 상태가 확인돼도 ack 를 이만큼은 기다려 본다
ACK_TIMEOUT_S = 12.0  # 이 시간까지 ack · 상태 확인이 없으면 failed (15초 계약 안쪽)
IDEMPOTENCY_TTL_S = 600  # 같은 Idempotency-Key 를 기억하는 시간 (10분)
