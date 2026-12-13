"""CONTRACT.md 5절 — 경보 규칙. "경보 1건 = 구간(episode) 1개".

구간:
  - 조건을 만족하는 메시지가 오면 시작, 만족하지 않는 메시지가 오면 끝.
  - 끝난 뒤 60초 안에 다시 만족하면 **같은 구간** → 새 경보를 내지 않는다.
  - door_open_long: open 이 된 뒤 closed 없이 120초가 지난 시점이 구간 시작 (메시지가 없어도 시간으로 판정).

흔한 실수(교수님 시행착오): 조건을 만족하는 메시지마다 경보를 새로 만들면 중복 경보로 감점된다.
시각은 서버 수신 시각(초) 기준. 검증을 통과하고 중복이 제거된 메시지만 들어온다.
"""
import math

MERGE_GAP_S = 60.0
DOOR_OPEN_LONG_S = 120.0

ALERT_OF_KIND = {"env": "overheat", "co2": "co2_high", "power": "overload",
                 "occupancy": "over_capacity", "imu": "fall"}


def _magnitudes(samples):
    return [math.sqrt(r[0] ** 2 + r[1] ** 2 + r[2] ** 2) for r in samples]


def condition(kind: str, data: dict) -> bool:
    try:
        if kind == "env":
            return data["temperature"] >= 30.0
        if kind == "co2":
            return data["co2"] >= 2500
        if kind == "power":
            return data["power"] >= 600
        if kind == "occupancy":
            return data["count"] > data["capacity"]
        if kind == "imu":
            return any(m >= 2.5 for m in _magnitudes(data["samples"]))
    except (KeyError, TypeError, IndexError):
        return False
    return False


def describe(kind: str, data: dict) -> str:
    try:
        if kind == "env":
            return f"온도 {data['temperature']:.1f}°C (기준 30°C 이상)"
        if kind == "co2":
            return f"CO2 {data['co2']:.0f}ppm (기준 2500ppm 이상)"
        if kind == "power":
            return f"전력 {data['power']:.0f}W (기준 600W 이상)"
        if kind == "occupancy":
            return f"재실 {data['count']}명 / 정원 {data['capacity']}명"
        if kind == "imu":
            return f"낙상 감지 — 가속도 {max(_magnitudes(data['samples'])):.2f}g (기준 2.5g 이상)"
    except (KeyError, TypeError, ValueError):
        pass
    return ""


class AlertEngine:
    """emit(type, device_id, room, started_at_s, message) 로 새 경보를 내보낸다."""

    def __init__(self, emit):
        self.emit = emit
        self.active: dict[tuple, bool] = {}     # (device_id, type) → 지금 조건 만족 중인가
        self.last_end: dict[tuple, float] = {}  # (device_id, type) → 마지막 구간이 끝난 시각
        self.door_open: dict[str, dict] = {}    # device_id → {"since", "fired", "room"}

    def _start(self, key, started_at, room, message):
        """새 구간 시작. 직전 구간이 끝난 지 60초 이내면 같은 구간으로 이어 보고 경보를 내지 않는다."""
        last = self.last_end.get(key)
        if last is not None and started_at - last <= MERGE_GAP_S:
            return False
        self.emit(key[1], key[0], room, started_at, message)
        return True

    def on_reading(self, device_id: str, kind: str, room: str, data: dict, t: float):
        if kind == "door":
            self._on_door(device_id, room, data, t)
            return
        atype = ALERT_OF_KIND.get(kind)
        if atype is None:
            return
        key = (device_id, atype)
        if condition(kind, data):
            if not self.active.get(key):
                self.active[key] = True
                self._start(key, t, room, describe(kind, data))
        elif self.active.get(key):
            self.active[key] = False
            self.last_end[key] = t

    def _on_door(self, device_id, room, data, t):
        key = (device_id, "door_open_long")
        if data.get("state") == "open":
            # 이미 열려 있으면 처음 열린 시각을 유지한다 (dup · 반복 보고 대비)
            self.door_open.setdefault(device_id, {"since": t, "fired": False, "room": room})
            return
        d = self.door_open.pop(device_id, None)
        if d is not None and t - d["since"] >= DOOR_OPEN_LONG_S:
            if not d["fired"]:          # 점검 주기 사이에 닫힌 경우 — 구간은 있었으므로 지금이라도 낸다
                self._start(key, d["since"] + DOOR_OPEN_LONG_S, room, "문 120초 이상 열림")
            self.last_end[key] = t

    def tick(self, now: float):
        """메시지가 없어도 시간 흐름으로 판정해야 하는 door_open_long (0.5초마다 호출)."""
        for device_id, d in self.door_open.items():
            if not d["fired"] and now - d["since"] >= DOOR_OPEN_LONG_S:
                d["fired"] = True
                self._start((device_id, "door_open_long"), d["since"] + DOOR_OPEN_LONG_S, d["room"],
                            "문 120초 이상 열림")
