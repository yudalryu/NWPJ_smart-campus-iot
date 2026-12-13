"""CONTRACT.md 4절 — 저장 · 경보 · SSE 전에 메시지를 거른다.

걸러진 메시지는 이유별로 개수만 센다 (대시보드 신뢰성 패널에 표시).
기기 종류(kind)는 payload 의 type 이 아니라 **토픽**에서 읽은 값을 쓴다.
"""
import json
import math

RANGES = {
    "temperature": (-40, 85),
    "humidity": (0, 100),
    "co2": (0, 10000),
    "count": (0, 1000),
    "capacity": (0, 1000),
    "power": (0, 20000),
    "energy": (0, math.inf),
}
REQUIRED = ("device_id", "seq", "ts", "data")

# 거른 이유 (통계 키)
BAD_JSON = "bad_json"          # JSON 이 아니거나 잘린 JSON
MISSING = "missing_field"      # 필수 필드 없음
BAD_TYPE = "bad_type"          # 숫자 자리에 문자열 등
OUT_OF_RANGE = "out_of_range"  # 범위 · 허용값 밖


def is_num(v) -> bool:
    """bool 은 int 의 하위형이라 따로 뺀다. NaN · inf 도 숫자로 치지 않는다."""
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def parse(payload):
    """payload(bytes|str) → (메시지 dict, None) 또는 (None, 거른 이유)."""
    try:
        m = json.loads(payload)
    except (ValueError, TypeError, UnicodeDecodeError):
        return None, BAD_JSON
    if not isinstance(m, dict):
        return None, BAD_JSON
    if any(k not in m for k in REQUIRED):
        return None, MISSING
    if not isinstance(m["data"], dict) or not is_num(m["seq"]) or not is_num(m["ts"]):
        return None, BAD_TYPE
    return m, None


def check_data(kind: str, data: dict):
    """data 범위 검증 → 통과하면 None, 아니면 거른 이유."""
    if kind == "door":
        return None if data.get("state") in ("open", "closed") else OUT_OF_RANGE
    if kind == "vent":
        return None if data.get("state") in ("on", "off") else OUT_OF_RANGE
    if kind == "imu":
        samples = data.get("samples")
        if not isinstance(samples, list) or not samples:
            return OUT_OF_RANGE
        for row in samples:
            if not isinstance(row, list) or len(row) < 6:
                return OUT_OF_RANGE
            if not all(is_num(x) for x in row):
                return BAD_TYPE
            if any(abs(x) > 16 for x in row[:3]) or any(abs(x) > 2000 for x in row[3:6]):
                return OUT_OF_RANGE
        return None
    if not data:
        return MISSING
    for key, value in data.items():
        if key in RANGES:
            if not is_num(value):
                return BAD_TYPE
            lo, hi = RANGES[key]
            if not lo <= value <= hi:
                return OUT_OF_RANGE
    return None
