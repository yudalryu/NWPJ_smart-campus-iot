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
    epoch       INTEGER NOT NULL DEFAULT 0,  -- 기기가 재시작해 seq 가 처음부터 다시 시작할 때마다 +1
    seq         INTEGER NOT NULL,
    ts          INTEGER NOT NULL,      -- 기기가 보낸 시각 (어긋날 수 있음)
    received_at INTEGER NOT NULL,      -- 서버가 받은 시각 (판정 기준)
    kind        TEXT,                  -- 토픽의 기기 종류 (재시작 때 경보 상태 복원용)
    room        TEXT,
    data        TEXT    NOT NULL,      -- 시뮬레이터가 보낸 data 그대로 (JSON)
    PRIMARY KEY (device_id, epoch, seq)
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
        self._migrate_v1()
        self.w.executescript(SCHEMA)
        self.w.commit()

    def _migrate_v1(self):
        """epoch 칸이 없던 예전 DB(개발 중 볼륨)를 새 구조로 옮긴다. 새로 만든 DB 에는 해당 없음."""
        cols = [r[1] for r in self.w.execute("PRAGMA table_info(readings)")]
        if cols and "epoch" not in cols:
            log.info("readings 테이블을 새 구조(epoch)로 옮긴다")
            self.w.execute("ALTER TABLE readings RENAME TO readings_v1")
            self.w.executescript(SCHEMA)
            self.w.execute("INSERT INTO readings(device_id, epoch, seq, ts, received_at, data) "
                           "SELECT device_id, 0, seq, ts, received_at, data FROM readings_v1")
            self.w.execute("DROP TABLE readings_v1")
            self.w.commit()

    def _connect(self) -> sqlite3.Connection:
        con = sqlite3.connect(self.path, timeout=10, check_same_thread=False)
        con.execute("PRAGMA journal_mode=WAL")
        con.execute("PRAGMA synchronous=NORMAL")
        return con

    # ── 쓰기 (engine 스레드) ────────────────────────────────────────────
    def insert_readings(self, rows):
        """rows: [(device_id, epoch, seq, ts, received_at, kind, room, data_json)] — 한 번에 묶어 커밋 (burst 대비)."""
        self.w.executemany("INSERT OR IGNORE INTO readings(device_id, epoch, seq, ts, received_at, kind, room, data) "
                           "VALUES (?,?,?,?,?,?,?,?)", rows)
        self.w.commit()

    def insert_alert(self, a: dict) -> dict:
        cur = self.w.execute(
            "INSERT INTO alerts(type, device_id, room, started_at, created_at, message) VALUES (?,?,?,?,?,?)",
            (a["type"], a["device_id"], a["room"], a["started_at"], a["created_at"], a["message"]))
        self.w.commit()
        return {"alert_id": f"a-{cur.lastrowid}", **a}

    def load_seen(self) -> dict:
        """앱 재시작 때 기기별 '지금 epoch' 와 그 epoch 에서 이미 저장한 seq 를 읽어 중복 판정을 이어 간다.
        반환: {device_id: (epoch, {seq, …})}"""
        out = {}
        for did, ep in self.w.execute("SELECT device_id, MAX(epoch) FROM readings GROUP BY device_id").fetchall():
            seqs = {s for (s,) in self.w.execute("SELECT seq FROM readings WHERE device_id = ? AND epoch = ?", (did, ep))}
            out[did] = (ep, seqs)
        return out

    def latest_per_device(self):
        """기기별 마지막 저장값 (재시작 때 경보 · 문 상태 복원용): [(device_id, kind, room, received_at, data)]"""
        rows = self.w.execute(
            "SELECT r.device_id, r.kind, r.room, r.received_at, r.data FROM readings r "
            "JOIN (SELECT device_id, MAX(received_at) m FROM readings GROUP BY device_id) x "
            "ON r.device_id = x.device_id AND r.received_at = x.m").fetchall()
        return [(d, k, rm, ra, json.loads(dt)) for d, k, rm, ra, dt in rows]

    def recent_readings(self, device_id, n=300):
        """기기의 최근 값 n개, 최신순: [(received_at, data)] — 재시작 때 경보 구간이 실제로 끝난 시각을 찾는 데 쓴다"""
        rows = self.w.execute("SELECT received_at, data FROM readings WHERE device_id = ? "
                              "ORDER BY received_at DESC LIMIT ?", (device_id, n)).fetchall()
        return [(ra, json.loads(dt)) for ra, dt in rows]

    def last_alerts(self):
        """(device_id, type) 별 마지막 경보: {(device_id, type): (started_at, created_at, room)}"""
        rows = self.w.execute("SELECT device_id, type, MAX(started_at), created_at, room FROM alerts GROUP BY device_id, type")
        return {(d, t): (s, c, r) for d, t, s, c, r in rows}

    # ── 읽기 (API 스레드) ───────────────────────────────────────────────
    def query_readings(self, device_id, frm, to, limit, after):
        """after: 커서 (epoch, seq) 또는 None. 정렬은 (epoch, seq) — 재시작 전 기록이 먼저 온다."""
        sql = "SELECT epoch, seq, ts, received_at, data FROM readings WHERE device_id = ?"
        args = [device_id]
        if frm is not None:
            sql += " AND received_at >= ?"
            args.append(frm)
        if to is not None:
            sql += " AND received_at <= ?"
            args.append(to)
        if after is not None:
            sql += " AND (epoch > ? OR (epoch = ? AND seq > ?))"
            args += [after[0], after[0], after[1]]
        sql += " ORDER BY epoch, seq LIMIT ?"
        args.append(limit + 1)                # 하나 더 읽어 다음 페이지가 있는지 본다
        con = self._connect()
        try:
            rows = con.execute(sql, args).fetchall()
        finally:
            con.close()
        more = len(rows) > limit
        rows = rows[:limit]
        items = [{"device_id": device_id, "seq": s, "ts": t, "received_at": r, "data": json.loads(d)}
                 for _, s, t, r, d in rows]
        nxt = None
        if more and rows:
            ep, sq = rows[-1][0], rows[-1][1]
            nxt = str(sq) if ep == 0 else f"{ep}.{sq}"     # 커서는 불투명 문자열 (계약 2절)
        return items, nxt

    @staticmethod
    def parse_cursor(cursor: str):
        """'57' → (0, 57), '2.13' → (2, 13). 형식이 틀리면 ValueError."""
        if "." in cursor:
            ep, sq = cursor.split(".", 1)
            return int(ep), int(sq)
        return 0, int(cursor)

    def device_exists(self, device_id) -> bool:
        con = self._connect()
        try:
            return con.execute("SELECT 1 FROM readings WHERE device_id = ? LIMIT 1", (device_id,)).fetchone() is not None
        finally:
            con.close()

    def count_alerts(self) -> int:
        con = self._connect()
        try:
            return con.execute("SELECT COUNT(*) FROM alerts").fetchone()[0]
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
