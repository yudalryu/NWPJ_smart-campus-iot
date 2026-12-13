"""CONTRACT.md 2절 엔드포인트 (+ 대시보드용 추가 API: /meta · /overview · /stats).

계약에 있는 경로 · 필드 이름 · 상태 코드는 그대로 지킨다. 추가 API 는 계약 밖이라 자유.
"""
import threading
import time
from typing import Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

import auth
import config
from runtime import broadcaster, engine, store

router = APIRouter()


# ── 인증 ────────────────────────────────────────────────────────────────
class LoginBody(BaseModel):
    username: str
    password: str


@router.post("/auth/login")
def login(body: LoginBody):
    res = auth.login(body.username, body.password)
    if res is None:
        raise HTTPException(status_code=401, detail="invalid username or password")
    return res


# ── 조회 ────────────────────────────────────────────────────────────────
@router.get("/devices")
def devices(user: dict = Depends(auth.current_user)):
    return engine.devices()


@router.get("/readings")
def readings(device_id: str = Query(..., min_length=1),
             frm: int | None = Query(None, alias="from"),
             to: int | None = Query(None),
             limit: int = Query(1000, ge=1, le=10000),
             cursor: str | None = Query(None),
             user: dict = Depends(auth.current_user)):
    after = None
    if cursor:
        try:
            after = store.parse_cursor(cursor)
        except ValueError:
            raise HTTPException(status_code=422, detail="invalid cursor")
    if engine.get_device(device_id) is None and not store.device_exists(device_id):
        raise HTTPException(status_code=404, detail="unknown device")
    items, nxt = store.query_readings(device_id, frm, to, limit, after)
    return {"items": items, "next": nxt}


@router.get("/alerts")
def alerts(frm: int | None = Query(None, alias="from"),
           to: int | None = Query(None),
           user: dict = Depends(auth.current_user)):
    return {"items": store.query_alerts(frm, to)}


# ── 제어 ────────────────────────────────────────────────────────────────
class CommandBody(BaseModel):
    action: Literal["on", "off"]      # 그 밖의 값 → 422


_idem: dict[tuple, tuple[float, dict]] = {}     # (device_id, key) → (만료 시각, 응답)
_idem_locks: dict[tuple, threading.Lock] = {}
_idem_guard = threading.Lock()


@router.post("/devices/{device_id}/commands")
def command(device_id: str, body: CommandBody,
            idempotency_key: str | None = Header(None, alias="Idempotency-Key"),
            user: dict = Depends(auth.require_manager)):
    dev = engine.get_device(device_id)
    if dev is None:
        raise HTTPException(status_code=404, detail="unknown device")
    if dev[0] != "vent":
        raise HTTPException(status_code=422, detail="only vent devices accept commands")
    if not idempotency_key:
        return engine.send_command(device_id, body.action)

    key = (device_id, idempotency_key)
    with _idem_guard:
        now = time.time()
        for k in [k for k, (exp, _) in _idem.items() if exp < now]:
            _idem.pop(k, None)
            _idem_locks.pop(k, None)
        lock = _idem_locks.setdefault(key, threading.Lock())
    # 같은 키로 동시에 두 번 와도 MQTT 명령은 한 번만 나가도록 키 단위로 줄 세운다
    with lock:
        hit = _idem.get(key)
        if hit and hit[0] >= time.time():
            return hit[1]
        resp = engine.send_command(device_id, body.action)
        _idem[key] = (time.time() + config.IDEMPOTENCY_TTL_S, resp)
        return resp


# ── 실시간 (SSE) ────────────────────────────────────────────────────────
@router.get("/events")
async def events(request: Request, token: str | None = Query(None)):
    if not token:
        raise HTTPException(status_code=401, detail="token query required")
    auth.decode(token)
    return StreamingResponse(broadcaster.stream(request), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# ── 대시보드용 추가 API (계약 밖) ─────────────────────────────────────────
@router.get("/meta")
def meta(user: dict = Depends(auth.current_user)):
    return {"topic_prefix": config.MQTT_TOPIC_PREFIX, "student_id": config.STUDENT_ID,
            "user": user["sub"], "role": user["role"],
            "rules": {"stale_s": 30, "stale_vent_s": 90, "door_open_long_s": 120,
                      "ack_timeout_s": config.ACK_TIMEOUT_S}}


@router.get("/overview")
def overview(user: dict = Depends(auth.current_user)):
    return {"server_time": int(time.time() * 1000), "devices": engine.overview(),
            "alerts": store.query_alerts(None, None, limit=30), "alert_total": store.count_alerts()}


@router.get("/stats")
def stats(user: dict = Depends(auth.current_user)):
    return engine.stats_snapshot()
