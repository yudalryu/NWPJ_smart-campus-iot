"""SQLite 저장소.

- 쓰기는 처리 스레드(engine) 하나만 한다 → 잠금 경합이 없다.
- 읽기(API)는 요청마다 새 연결을 연다. WAL 모드라 쓰기 중에도 읽을 수 있다.
- (device_id, seq) 가 기본 키 → 중복은 DB 에서도 한 번 더 막힌다 (INSERT OR IGNORE).
"""
import json
import logging
import os
import sqlite3

log = logging.getLogger("store")

SCHEMA = """
CREATE TABLE IF NOT EXISTS readings (
    device_id   TEXT    NOT NULL,
    seq         INTEGER NOT NULL,
    ts          INTEGER NOT NULL,      -- 기기가 보낸 시각 (어긋날 수 있음)
    received_at INTEGER NOT NULL,      -- 서버가 받은 시각 (판정 기준)
    data        TEXT    NOT NULL,      -- 시뮬레이터가 보낸 data 그대로 (JSON)
    PRIMARY KEY (device_id, seq)
) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS alerts (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    type        TEXT    NOT NULL,
    device_id   TEXT    NOT NULL,
    room        TEXT,
    started_at  INTEGER NOT NULL,
    created_at  INTEGER NOT NULL,
    message     TEXT
);
CREATE INDEX IF NOT EXISTS alerts_created ON alerts(created_at);
"""


class Store:
    def __init__(self, path: str):
        self.path = path
        d = os.path.dirname(path)
        if d:
            os.makedirs(d, exist_ok=True)
        self.w = self._connect()          # 쓰기 전용 연결 (engine 스레드)
        self.w.executescript(SCHEMA)
        self.w.commit()

    def _connect(self) -> sqlite3.Connection:
        con = sqlite3.connect(self.path, timeout=10, check_same_thread=False)
        con.execute("PRAGMA journal_mode=WAL")
        con.execute("PRAGMA synchronous=NORMAL")
        return con

    # ── 쓰기 (engine 스레드) ────────────────────────────────────────────
    def insert_readings(self, rows):
        """rows: [(device_id, seq, ts, received_at, data_json)] — 한 번에 묶어 커밋 (burst 대비)."""
        self.w.executemany("INSERT OR IGNORE INTO readings VALUES (?,?,?,?,?)", rows)
        self.w.commit()

    def insert_alert(self, a: dict) -> dict:
        cur = self.w.execute(
            "INSERT INTO alerts(type, device_id, room, started_at, created_at, message) VALUES (?,?,?,?,?,?)",
            (a["type"], a["device_id"], a["room"], a["started_at"], a["created_at"], a["message"]))
        self.w.commit()
        return {"alert_id": f"a-{cur.lastrowid}", **a}

    def load_seen(self) -> dict:
        """앱 재시작 때 이미 저장한 seq 를 읽어 중복 판정을 이어 간다."""
        seen = {}
        for did, seq in self.w.execute("SELECT device_id, seq FROM readings"):
            seen.setdefault(did, set()).add(seq)
        return seen

    # ── 읽기 (API 스레드) ───────────────────────────────────────────────
    def query_readings(self, device_id, frm, to, limit, after_seq):
        sql = "SELECT seq, ts, received_at, data FROM readings WHERE device_id = ?"
        args = [device_id]
        if frm is not None:
            sql += " AND received_at >= ?"
            args.append(frm)
        if to is not None:
            sql += " AND received_at <= ?"
            args.append(to)
        if after_seq is not None:
            sql += " AND seq > ?"
            args.append(after_seq)
        sql += " ORDER BY seq LIMIT ?"
        args.append(limit + 1)                # 하나 더 읽어 다음 페이지가 있는지 본다
        con = self._connect()
        try:
            rows = con.execute(sql, args).fetchall()
        finally:
            con.close()
        more = len(rows) > limit
        rows = rows[:limit]
        items = [{"device_id": device_id, "seq": s, "ts": t, "received_at": r, "data": json.loads(d)}
                 for s, t, r, d in rows]
        nxt = str(rows[-1][0]) if more and rows else None
        return items, nxt

    def device_exists(self, device_id) -> bool:
        con = self._connect()
        try:
            return con.execute("SELECT 1 FROM readings WHERE device_id = ? LIMIT 1", (device_id,)).fetchone() is not None
        finally:
            con.close()

    def query_alerts(self, frm, to, limit=None):
        sql = "SELECT id, type, device_id, room, started_at, created_at, message FROM alerts WHERE 1=1"
        args = []
        if frm is not None:
            sql += " AND created_at >= ?"
            args.append(frm)
        if to is not None:
            sql += " AND created_at <= ?"
            args.append(to)
        sql += " ORDER BY id"
        if limit:
            sql = f"SELECT * FROM ({sql.replace('ORDER BY id', 'ORDER BY id DESC')} LIMIT {int(limit)}) ORDER BY id"
        con = self._connect()
        try:
            rows = con.execute(sql, args).fetchall()
        finally:
            con.close()
        return [{"alert_id": f"a-{i}", "type": t, "device_id": d, "room": r,
                 "started_at": s, "created_at": c, "message": m} for i, t, d, r, s, c, m in rows]
