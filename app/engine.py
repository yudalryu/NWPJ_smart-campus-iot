"""처리 파이프라인 — MQTT 메시지 하나가 지나가는 길.

    paho 스레드 ──(받은 시각 + 토픽 + payload)──▶ 큐 ──▶ 처리 스레드 1개
        토픽 해석 → 검증(4절) → 중복 제거(device_id, seq) → 기기 상태 갱신(3절)
        → 묶음 저장(SQLite) → 경보 판정(5절) → SSE

상태(기기 목록 · 경보 구간 · 중복 집합)는 처리 스레드 하나만 바꾼다. API 스레드는 lock 을 잡고 읽기만 한다.
환기장치 명령의 ack · 상태 확인도 이 스레드가 받아 대기 중인 요청에 알려 준다.
"""
import json
import logging
import queue
import threading
import time
import uuid
from collections import Counter, deque

import config
from alerts import AlertEngine
from state import Registry
from validate import check_data, parse

log = logging.getLogger("engine")

FLUSH_S = 0.2       # 저장 묶음 주기 — burst(10배) 때도 커밋 횟수를 일정하게
TICK_S = 0.5        # stale 판정 · 문 열림 시간 점검 주기
IMU_SSE_EVERY_S = 1.0   # imu 는 초당 5건이라 화면용 SSE 는 기기당 1초에 1건만
# 기기가 재시작하면 seq 가 1부터 다시 시작한다 (시뮬레이터 device.py: self.seq = 0).
# 이걸 중복으로 버리면 재시작 뒤 데이터가 전부 사라지므로, seq 가 크게 거꾸로 가면 "새 epoch" 로 본다.
SEQ_RESET_GAP = 30
# 의심 증상 (계약 경보가 아니다 — 오경보 감점을 피하려고 /alerts 에는 넣지 않고 화면에만 표시)
STUCK_KINDS = {"env", "co2", "imu", "power"}   # 잡음이 있어 값이 그대로 반복되면 이상한 센서들
STUCK_MIN_MSGS, STUCK_MIN_S = 10, 30.0          # 같은 data 가 10번 이상 · 30초 이상 이어지면 '값 고착'
SKEW_MS = 30_000                                 # 기기 ts 와 서버 수신 시각이 30초 넘게 다르면 '시계 어긋남'
FLAP_COUNT, FLAP_WINDOW_S = 3, 120.0             # 2분 안에 offline 이 3번 이상이면 '연결 불안정' (clash 등)


def now_ms() -> int:
    return int(time.time() * 1000)


class CmdWaiter:
    def __init__(self, device_id, action):
        self.device_id = device_id
        self.action = action
        self.ack = None          # 받은 ack payload
        self.confirmed = None    # 명령 뒤 데이터 토픽에서 확인한 state


class Engine:
    def __init__(self, store, broadcaster):
        self.store = store
        self.sse = broadcaster
        self.bridge = None
        self.prefix = config.MQTT_TOPIC_PREFIX
        self.pfx_n = len(self.prefix.split("/"))
        self.q: queue.Queue = queue.Queue(maxsize=500_000)
        self.lock = threading.RLock()
        self.registry = Registry()
        self.alerts = AlertEngine(self._emit_alert)
        loaded = store.load_seen()
        self.epoch = {d: ep for d, (ep, _) in loaded.items()}
        self.seen = {d: seqs for d, (_, seqs) in loaded.items()}
        self.max_seq = {d: max(seqs) for d, seqs in self.seen.items() if seqs}
        self.pending: list[tuple] = []
        self.stats = Counter()
        self.invalid = Counter()          # 거른 이유별 개수
        self.waiters: dict[str, CmdWaiter] = {}
        self.cmd_log: deque = deque(maxlen=30)
        self.recent_alerts: deque = deque(maxlen=50)
        self.last_status: dict[str, str] = {}
        self.imu_sse_at: dict[str, float] = {}
        self.started = time.time()
        self._restore_alert_state()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="engine", daemon=True)

    # ── 입력 (paho 스레드) ──────────────────────────────────────────────
    def submit(self, topic: str, payload: bytes):
        """판정 기준인 '서버가 받은 시각'은 큐에 넣기 전에 찍는다 (큐 대기 시간이 섞이지 않게)."""
        try:
            self.q.put_nowait((time.time(), topic, payload))
        except queue.Full:
            self.stats["queue_full"] += 1

    def start(self):
        self._thread.start()

    def stop(self):
        self._stop.set()
        self._thread.join(timeout=3)
        self._flush()

    # ── 처리 스레드 ─────────────────────────────────────────────────────
    def _run(self):
        last_flush = last_tick = time.time()
        while not self._stop.is_set():
            try:
                item = self.q.get(timeout=0.1)
                with self.lock:
                    self._handle(*item)
                    for _ in range(2000):            # 밀린 것을 한 번에 처리 (burst)
                        try:
                            self._handle(*self.q.get_nowait())
                        except queue.Empty:
                            break
            except queue.Empty:
                pass
            except Exception:                         # 메시지 하나 때문에 스레드가 죽으면 전부 멈춘다
                log.exception("메시지 처리 오류")
            t = time.time()
            if t - last_flush >= FLUSH_S:
                self._flush()
                last_flush = t
            if t - last_tick >= TICK_S:
                with self.lock:
                    self._tick(t)
                last_tick = t

    def _handle(self, t: float, topic: str, payload: bytes):
        parts = topic.split("/")
        rest = parts[self.pfx_n:]
        if len(rest) == 3:
            self._on_data(t, *rest, payload)
        elif len(rest) == 4 and rest[3] == "status":
            self._on_status(t, rest[0], rest[1], rest[2], payload)
        elif len(rest) == 4 and rest[3] == "ack":
            self._on_ack(payload)
        # …/cmd 는 우리가 보낸 명령이 되돌아온 것 → 무시

    def _on_data(self, t, room_t, kind, did, payload):
        self.stats["received"] += 1
        m, reason = parse(payload)
        if m is None:
            self._reject(reason)
            return
        reason = check_data(kind, m["data"])
        if reason:
            self._reject(reason)
            return
        seq = m["seq"]
        if isinstance(seq, float) and seq.is_integer():
            seq = int(seq)
        mx = self.max_seq.get(did)
        if mx is not None and (seq + SEQ_RESET_GAP < mx or (seq <= 2 and mx >= seq + 3)):
            # seq 가 크게 거꾸로 갔다 = 기기(시뮬레이터)가 재시작했다 → 새 epoch 로 이어서 저장
            self.epoch[did] = self.epoch.get(did, 0) + 1
            self.seen[did] = set()
            self.max_seq.pop(did, None)
            self.stats["seq_resets"] += 1
            log.warning("seq 재시작 감지 %s: %s → %s (epoch %d)", did, mx, seq, self.epoch[did])
        seen = self.seen.setdefault(did, set())
        if seq in seen:                               # dup 고장 · QoS 1 재전송
            self.stats["duplicate"] += 1
            return
        seen.add(seq)
        self.max_seq[did] = max(seq, self.max_seq.get(did, seq))

        ms = int(t * 1000)
        room = m.get("room") if isinstance(m.get("room"), str) and m.get("room") else room_t
        dev = self.registry.touch(did, kind, room)
        dev.room = room
        dev.last_seen = ms
        dev.last_data = m["data"]
        dev.last_seq = seq
        dev.stored += 1
        ts = int(m["ts"]) if float(m["ts"]).is_integer() else m["ts"]
        self.pending.append((did, self.epoch.get(did, 0), seq, ts, ms, kind, room,
                             json.dumps(m["data"], separators=(",", ":"))))
        self.stats["stored"] += 1

        self._check_suspects(dev, kind, m["data"], ts, ms, t)
        self.alerts.on_reading(did, kind, room, m["data"], t)
        if kind == "vent":
            self._confirm_vent(did, m["data"])

        if kind == "imu":
            if t - self.imu_sse_at.get(did, 0) < IMU_SSE_EVERY_S:
                return
            self.imu_sse_at[did] = t
        self.sse.publish("reading", {"device_id": did, "type": kind, "room": room, "seq": seq,
                                     "ts": ts, "received_at": ms, "data": m["data"],
                                     "suspect": self.suspects(dev, t)})

    def _check_suspects(self, dev, kind, data, ts, ms, t):
        x = dev.extra
        key = json.dumps(data, sort_keys=True)
        if key == x.get("last_key"):
            x["same_n"] = x.get("same_n", 0) + 1
        else:
            x["last_key"], x["same_n"], x["same_since"] = key, 0, t
        was = "stuck" in x.get("flags", ())
        stuck = kind in STUCK_KINDS and x["same_n"] >= STUCK_MIN_MSGS and t - x["same_since"] >= STUCK_MIN_S
        x["skew_ms"] = ms - ts if isinstance(ts, (int, float)) else 0
        flags = set()
        if stuck:
            flags.add("stuck")
        if abs(x["skew_ms"]) > SKEW_MS:
            flags.add("skew")
        x["flags"] = flags
        if stuck and not was:
            self.stats["suspect_stuck"] += 1
            log.warning("의심: %s 값이 %d번 · %.0f초째 똑같음 (센서 고착?)", dev.device_id, x["same_n"] + 1, t - x["same_since"])

    def suspects(self, dev, t) -> list:
        x = dev.extra
        out = sorted(x.get("flags", ()))
        offs = [o for o in x.get("offline_at", []) if t - o <= FLAP_WINDOW_S]
        if len(offs) >= FLAP_COUNT:
            out.append("flapping")
        return out

    def _reject(self, reason):
        self.stats["invalid"] += 1
        self.invalid[reason] += 1

    def _on_status(self, t, room_t, kind, did, payload):
        text = payload.decode("utf-8", "replace").strip().lower() if isinstance(payload, bytes) else str(payload)
        if text not in ("online", "offline"):
            return
        dev = self.registry.touch(did, kind, room_t)
        dev.status_msg = text
        if text == "offline":
            offs = [o for o in dev.extra.get("offline_at", []) if t - o <= FLAP_WINDOW_S] + [t]
            dev.extra["offline_at"] = offs
        if text == "online":
            dev.online_since = int(t * 1000)
        self._publish_status(dev, int(t * 1000))

    def _on_ack(self, payload):
        try:
            m = json.loads(payload)
        except (ValueError, TypeError):
            return
        if not isinstance(m, dict):
            return
        self.stats["acks"] += 1
        w = self.waiters.get(str(m.get("cmd_id")))
        if w is not None and w.ack is None:
            w.ack = m

    def _confirm_vent(self, did, data):
        for cmd_id, w in self.waiters.items():
            if w.device_id != did or w.confirmed is not None:
                continue
            if data.get("last_cmd") == cmd_id or data.get("state") == w.action:
                w.confirmed = data.get("state")

    def _flush(self):
        if not self.pending:
            return
        rows, self.pending = self.pending, []
        try:
            self.store.insert_readings(rows)
        except Exception:
            log.exception("저장 실패 — 다음 주기에 다시 시도")
            self.pending = rows + self.pending

    def _restore_alert_state(self):
        """앱이 재시작돼도 경보 판정을 이어 간다 (메모리에만 있던 상태를 DB 로 다시 만든다).
        - 진행 중이던 구간: 마지막 값이 아직 조건을 만족하고 그 구간 경보가 이미 있으면 '진행 중'으로 → 중복 경보 방지
        - 끝난 구간: 끝난 시각을 마지막 값 시각으로 → 60초 병합 규칙 유지
        - 문: 마지막 값이 open 이면 그 시각부터 120초를 이어서 잰다 (문은 바뀔 때만 보고하므로 기다리면 놓친다)"""
        from alerts import ALERT_OF_KIND, DOOR_OPEN_LONG_S, condition
        try:
            last = self.store.latest_per_device()
            fired = self.store.last_alerts()
        except Exception:
            log.exception("경보 상태 복원 실패 — 빈 상태로 시작")
            return
        for did, kind, room, received_at, data in last:
            t = received_at / 1000
            if kind == "door":
                if data.get("state") == "open":
                    prev = fired.get((did, "door_open_long"))
                    done = prev is not None and prev[0] / 1000 >= t + DOOR_OPEN_LONG_S - 1
                    self.alerts.door_open[did] = {"since": t, "fired": done, "room": room}
                continue
            atype = ALERT_OF_KIND.get(kind)
            prev = fired.get((did, atype))
            if atype is None or prev is None:
                continue
            key = (did, atype)
            if condition(kind, data):
                self.alerts.active[key] = True
            else:
                # 구간이 끝난 시각 = 조건을 만족한 마지막 값 바로 다음 값의 시각.
                # (예전에는 '마지막 값 시각'으로 적어서, 한참 전에 끝난 구간도 재시작 직후 60초 동안
                #  새 경보를 '같은 구간'으로 합쳐 버렸다.)
                end = self._episode_end(did, kind)
                if end is not None:
                    self.alerts.last_end[key] = end
        if last:
            log.info("경보 상태 복원: 기기 %d대, 열린 문 %d개", len(last), len(self.alerts.door_open))

    def _episode_end(self, did, kind):
        """최근 값들 중 조건을 만족한 마지막 값을 찾고, 그 다음 값의 수신 시각(초)을 돌려준다. 못 찾으면 None
        (최근 300개 안에 없으면 구간은 이미 오래전에 끝났으므로 병합 규칙과 상관없다)."""
        from alerts import condition
        newer = None
        for received_at, data in self.store.recent_readings(did):
            if condition(kind, data):
                return None if newer is None else newer / 1000
            newer = received_at
        return None

    def _tick(self, t):
        for did, d in self.alerts.door_open.items():     # 복원한 문은 방 이름을 모를 수 있다 → 등록된 기기에서 채움
            if not d.get("room") and self.registry.get(did):
                d["room"] = self.registry.get(did).room
        self.alerts.tick(t)
        ms = int(t * 1000)
        for dev in self.registry.devices.values():
            self._publish_status(dev, ms)

    def _publish_status(self, dev, ms):
        st = dev.status(ms)
        if self.last_status.get(dev.device_id) != st:
            self.last_status[dev.device_id] = st
            self.sse.publish("status", {"device_id": dev.device_id, "status": st,
                                        "room": dev.room, "type": dev.type, "last_seen": dev.last_seen})

    def _emit_alert(self, atype, device_id, room, started_at, message):
        """경보는 바로 DB 에 커밋한다 → /alerts 에 즉시 보인다 (30초 기준)."""
        a = self.store.insert_alert({"type": atype, "device_id": device_id, "room": room,
                                     "started_at": int(started_at * 1000), "created_at": now_ms(),
                                     "message": message})
        self.stats["alerts"] += 1
        self.recent_alerts.append(a)
        log.info("경보 %s %s %s %s", a["alert_id"], atype, device_id, message)
        self.sse.publish("alert", a)

    # ── API 스레드에서 부르는 것 ────────────────────────────────────────
    def devices(self):
        with self.lock:
            return self.registry.snapshot(now_ms())

    def get_device(self, device_id):
        with self.lock:
            d = self.registry.get(device_id)
            return None if d is None else (d.type, d.room, dict(d.last_data or {}))

    def overview(self):
        """대시보드용: 기기별 최신값까지 한 번에."""
        ms = now_ms()
        with self.lock:
            out = []
            for d in sorted(self.registry.devices.values(), key=lambda x: (x.room, x.device_id)):
                item = d.to_api(ms)
                item.update(data=d.last_data, seq=d.last_seq, stored=d.stored, suspect=self.suspects(d, ms / 1000),
                            skew_ms=d.extra.get("skew_ms", 0))
                out.append(item)
            return out

    def stats_snapshot(self):
        with self.lock:
            s = dict(self.stats)
            s["invalid_by_reason"] = dict(self.invalid)
            s["queue_depth"] = self.q.qsize()
            s["uptime_s"] = int(time.time() - self.started)
            s["mqtt_connected"] = bool(self.bridge and self.bridge.connected)
            s["mqtt_connects"] = self.bridge.connects if self.bridge else 0
            s["sse_clients"] = len(self.sse.clients)
            s["cmd_log"] = list(self.cmd_log)
            return s

    def send_command(self, device_id: str, action: str) -> dict:
        """vent 명령: 같은 cmd_id 로 한 번만 발행하고 기다린다 (재전송으로 상태를 두 번 바꾸지 않는다).

        - ack 수신                                  → acked
        - ack 없이 데이터 토픽에서 state 확인(2초 이후) → state_confirmed  (no-ack · slow-ack)
        - 12초 안에 둘 다 없음                         → failed
        """
        cmd_id = "c-" + uuid.uuid4().hex[:12]
        with self.lock:
            dev = self.registry.get(device_id)
            topic = f"{self.prefix}/{dev.room}/vent/{device_id}/cmd"
            w = self.waiters[cmd_id] = CmdWaiter(device_id, action)
        t0 = time.time()
        try:
            ok = self.bridge.publish(topic, json.dumps({"cmd_id": cmd_id, "action": action}), qos=1)
            result, state = "failed", None
            while ok and time.time() - t0 < config.ACK_TIMEOUT_S:
                if w.ack is not None:
                    if w.ack.get("result") == "ok":
                        result, state = "acked", w.ack.get("state", action)
                    else:
                        result, state = "failed", w.ack.get("state")
                    break
                if w.confirmed is not None and time.time() - t0 >= config.ACK_GRACE_S:
                    result, state = "state_confirmed", w.confirmed
                    break
                time.sleep(0.05)
            if state is None:
                with self.lock:
                    state = (dev.last_data or {}).get("state")
        finally:
            with self.lock:
                self.waiters.pop(cmd_id, None)
        resp = {"cmd_id": cmd_id, "result": result, "state": state}
        self.cmd_log.append({**resp, "device_id": device_id, "action": action, "at": now_ms(),
                             "elapsed_ms": int((time.time() - t0) * 1000)})
        log.info("명령 %s %s %s → %s (%.1f초)", device_id, action, cmd_id, result, time.time() - t0)
        return resp
