"""CONTRACT.md 3절 — 기기 상태 판정 (online · stale · offline).

| 상태    | 조건                                                               |
| offline | 마지막 …/status 메시지가 offline (LWT 포함)                          |
| stale   | online 인데 마지막 데이터 수신 후 30초 넘게 데이터 없음 (vent 90초, door 제외) |
| online  | 그 밖                                                              |

시각은 모두 서버가 받은 시각(ms) 기준이다 — skew 고장으로 기기 ts 가 1시간 어긋나도 판정이 흔들리지 않는다.
"""
from dataclasses import dataclass, field

STALE_AFTER_MS = {"vent": 90_000, "door": None}   # None = stale 판정 안 함
STALE_DEFAULT_MS = 30_000


@dataclass
class Device:
    device_id: str
    type: str
    room: str
    status_msg: str | None = None      # 마지막 …/status 내용 (online / offline)
    last_seen: int | None = None       # 마지막 '데이터' 수신 시각 (계약의 last_seen)
    online_since: int | None = None    # 마지막 online status 수신 시각 (재접속 직후 stale 오표시 방지)
    last_data: dict | None = None
    last_seq: int | None = None
    stored: int = 0                    # 저장한 메시지 수 (대시보드용)
    extra: dict = field(default_factory=dict)

    def status(self, now_ms: int) -> str:
        if self.status_msg == "offline":
            return "offline"
        limit = STALE_AFTER_MS.get(self.type, STALE_DEFAULT_MS)
        if limit is None:
            return "online"
        # 재접속 직후에는 옛 last_seen 때문에 stale 로 보이지 않도록 online 수신 시각을 기준에 넣는다
        base = max(t for t in (self.last_seen, self.online_since) if t is not None) \
            if (self.last_seen is not None or self.online_since is not None) else None
        if base is not None and now_ms - base > limit:
            return "stale"
        return "online"

    def to_api(self, now_ms: int) -> dict:
        return {"device_id": self.device_id, "type": self.type, "room": self.room,
                "status": self.status(now_ms), "last_seen": self.last_seen}


class Registry:
    """시뮬레이터가 보낸 모든 기기 (데이터 · 상태 토픽 어느 쪽이든 처음 본 순간 등록)."""

    def __init__(self):
        self.devices: dict[str, Device] = {}

    def touch(self, device_id: str, kind: str, room: str) -> Device:
        d = self.devices.get(device_id)
        if d is None:
            d = self.devices[device_id] = Device(device_id, kind, room)
        return d

    def get(self, device_id: str) -> Device | None:
        return self.devices.get(device_id)

    def snapshot(self, now_ms: int) -> list[dict]:
        return [d.to_api(now_ms) for d in sorted(self.devices.values(), key=lambda x: (x.room, x.device_id))]
