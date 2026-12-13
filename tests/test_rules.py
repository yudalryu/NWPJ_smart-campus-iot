"""계약(CONTRACT.md) 규칙을 코드가 그대로 지키는지 확인하는 테스트.

Docker · 브로커 없이 1초 안에 돈다:
    python -m unittest discover -s tests -v

다루는 것
  - 4절 입력 검증: 깨진 JSON · 필수 필드 누락 · 숫자 자리에 문자열 · 범위 밖 값
  - 5절 경보 구간: 구간당 1건, 끝난 뒤 60초 안 재발은 같은 구간, 문 120초
  - 3절 상태 판정: online · stale(30초, vent 90초, door 제외) · offline, 재접속 직후 오표시 없음
  - 저장소: (device_id, seq) 중복 무시, seq 오름차순 · 커서 페이지
"""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))
os.environ.setdefault("MQTT_TOPIC_PREFIX", "inu/stest")

from alerts import AlertEngine, condition  # noqa: E402
from engine import Engine  # noqa: E402
from state import Device  # noqa: E402
from store import Store  # noqa: E402
from validate import check_data, parse  # noqa: E402


def msg(data, seq=1, **extra):
    m = {"device_id": "d-01", "seq": seq, "ts": 1_700_000_000_000, "data": data}
    m.update(extra)
    return json.dumps(m)


class ValidateTest(unittest.TestCase):
    """계약 4절 — 하나라도 걸리면 버린다."""

    def ok(self, kind, data):
        m, reason = parse(msg(data))
        self.assertIsNone(reason)
        return check_data(kind, m["data"])

    def test_broken_json(self):
        self.assertEqual(parse(msg({"co2": 900})[:-7])[1], "bad_json")
        self.assertEqual(parse(b"\xff\xfe")[1], "bad_json")
        self.assertEqual(parse("[1, 2]")[1], "bad_json")

    def test_missing_field(self):
        m = json.loads(msg({"co2": 900}))
        for key in ("device_id", "seq", "ts", "data"):
            broken = dict(m)
            broken.pop(key)
            self.assertEqual(parse(json.dumps(broken))[1], "missing_field", key)

    def test_string_where_number(self):
        self.assertEqual(self.ok("co2", {"co2": "N/A"}), "bad_type")
        self.assertEqual(self.ok("env", {"temperature": True, "humidity": 40}), "bad_type")   # bool 은 숫자가 아님
        self.assertEqual(parse(msg({"co2": 900}, seq="7"))[1], "bad_type")

    def test_ranges(self):
        self.assertIsNone(self.ok("env", {"temperature": 85, "humidity": 0}))            # 경계값은 통과
        self.assertEqual(self.ok("env", {"temperature": 85.1, "humidity": 50}), "out_of_range")
        self.assertEqual(self.ok("co2", {"co2": 10001}), "out_of_range")
        self.assertEqual(self.ok("occupancy", {"count": -1, "capacity": 30}), "out_of_range")
        self.assertEqual(self.ok("power", {"power": 99999, "energy": 10}), "out_of_range")
        self.assertEqual(self.ok("power", {"power": 10, "energy": -0.1}), "out_of_range")

    def test_door_vent_imu(self):
        self.assertIsNone(self.ok("door", {"state": "open"}))
        self.assertEqual(self.ok("door", {"state": "ajar"}), "out_of_range")
        self.assertEqual(self.ok("vent", {"state": "maybe", "power": 99999}), "out_of_range")
        self.assertIsNone(self.ok("imu", {"hz": 50, "samples": [[0, 0, 1, 0, 0, 0]]}))
        self.assertEqual(self.ok("imu", {"hz": 50, "samples": []}), "out_of_range")           # 샘플 0개
        self.assertEqual(self.ok("imu", {"samples": [[17, 0, 0, 0, 0, 0]]}), "out_of_range")  # 가속도 |16| 초과
        self.assertEqual(self.ok("imu", {"samples": [[0, 0, 1, 0, 0, 2001]]}), "out_of_range")  # 자이로 |2000| 초과


class AlertTest(unittest.TestCase):
    """계약 5절 — 경보 1건 = 구간 1개."""

    def setUp(self):
        self.fired = []
        self.eng = AlertEngine(lambda t, did, room, start, m: self.fired.append((t, did, start)))

    def feed(self, kind, values, start=0.0, step=5.0, did="d-01"):
        t = start
        for v in values:
            self.eng.on_reading(did, kind, "room", v, t)
            t += step
        return t

    def test_thresholds(self):
        self.assertTrue(condition("env", {"temperature": 30.0}))
        self.assertFalse(condition("env", {"temperature": 29.99}))
        self.assertTrue(condition("co2", {"co2": 2500}))
        self.assertTrue(condition("power", {"power": 600}))
        self.assertFalse(condition("occupancy", {"count": 30, "capacity": 30}))       # 같으면 초과 아님
        self.assertTrue(condition("occupancy", {"count": 31, "capacity": 30}))
        self.assertTrue(condition("imu", {"samples": [[0, 0, 1, 0, 0, 0], [1.5, 1.5, 1.5, 0, 0, 0]]}))  # √6.75 ≈ 2.6g

    def test_one_alert_per_episode(self):
        hot, cool = {"temperature": 33}, {"temperature": 25}
        self.feed("env", [hot] * 20)                      # 조건 만족이 계속돼도
        self.assertEqual(len(self.fired), 1)              # 경보는 1건

    def test_recurrence_within_60s_is_same_episode(self):
        hot, cool = {"temperature": 33}, {"temperature": 25}
        self.eng.on_reading("d-01", "env", "r", hot, 0)
        self.eng.on_reading("d-01", "env", "r", cool, 10)    # 10초에 끝남
        self.eng.on_reading("d-01", "env", "r", hot, 70)     # 끝난 지 60초 → 같은 구간
        self.assertEqual(len(self.fired), 1)
        self.eng.on_reading("d-01", "env", "r", cool, 80)    # 80초에 끝남
        self.eng.on_reading("d-01", "env", "r", hot, 140.5)  # 끝난 지 60.5초 → 새 구간
        self.assertEqual(len(self.fired), 2)

    def test_devices_are_independent(self):
        self.feed("co2", [{"co2": 3000}], did="co2-01")
        self.feed("co2", [{"co2": 3000}], did="co2-02")
        self.assertEqual([f[1] for f in self.fired], ["co2-01", "co2-02"])

    def test_door_open_long_by_time(self):
        self.eng.on_reading("door-01", "door", "r", {"state": "open"}, 0)
        self.eng.on_reading("door-01", "door", "r", {"state": "open"}, 50)   # 다시 open 보고 — 처음 시각 유지
        self.eng.tick(119.5)
        self.assertEqual(self.fired, [])
        self.eng.tick(120.0)                                                 # 메시지 없이 시간만으로
        self.assertEqual(self.fired, [("door_open_long", "door-01", 120.0)])
        self.eng.tick(200)
        self.assertEqual(len(self.fired), 1)

    def test_door_closed_before_120s(self):
        self.eng.on_reading("door-01", "door", "r", {"state": "open"}, 0)
        self.eng.on_reading("door-01", "door", "r", {"state": "closed"}, 119)
        self.eng.tick(500)
        self.assertEqual(self.fired, [])


class StatusTest(unittest.TestCase):
    """계약 3절 — 시각은 서버 수신 시각(ms)."""

    def test_rules(self):
        d = Device("co2-01", "co2", "r")
        d.last_seen = 0
        self.assertEqual(d.status(30_000), "online")
        self.assertEqual(d.status(30_001), "stale")
        d.status_msg = "offline"
        self.assertEqual(d.status(1_000), "offline")

    def test_vent_90s_door_never(self):
        v = Device("vent-01", "vent", "r", last_seen=0)
        self.assertEqual(v.status(89_000), "online")
        self.assertEqual(v.status(91_000), "stale")
        door = Device("door-01", "door", "r", last_seen=0)
        self.assertEqual(door.status(10 * 60_000), "online")

    def test_no_false_stale_right_after_reconnect(self):
        d = Device("env-01", "env", "r", last_seen=0, status_msg="online")
        d.online_since = 100_000                       # 끊겼다가 100초에 다시 online
        self.assertEqual(d.status(105_000), "online")  # 옛 last_seen 때문에 stale 로 보이면 안 됨


class StoreTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.store = Store(os.path.join(self.dir.name, "t.db"))

    def tearDown(self):
        self.store.w.close()
        self.dir.cleanup()

    def test_duplicate_seq_ignored_and_paging(self):
        rows = [("co2-01", 0, s, s, 1000 + s, "co2", "r", json.dumps({"co2": s})) for s in range(1, 26)]
        self.store.insert_readings(rows + [("co2-01", 0, 3, 3, 9999, "co2", "r", json.dumps({"co2": -1}))])   # seq 3 중복
        seen, cursor = [], None
        while True:
            items, cursor = self.store.query_readings("co2-01", None, None, 10, cursor and Store.parse_cursor(cursor))
            seen += [i["seq"] for i in items]
            if not cursor:
                break
        self.assertEqual(seen, list(range(1, 26)))                  # 빠짐 · 중복 없이 오름차순
        self.assertEqual(self.store.query_readings("co2-01", None, None, 5, (0, 2))[0][0]["data"], {"co2": 3})  # 처음 값 유지

    def test_time_filter_uses_received_at(self):
        self.store.insert_readings([("env-01", 0, 1, 5, 1000, "env", "r", "{}"), ("env-01", 0, 2, 6, 2000, "env", "r", "{}")])
        items, _ = self.store.query_readings("env-01", 1500, None, 100, None)
        self.assertEqual([i["seq"] for i in items], [2])



class _Sink:
    """SSE 대신 쓰는 빈 출력 (테스트에서는 브라우저가 없다)."""
    clients = ()

    def publish(self, event, data):
        pass


class RestartTest(unittest.TestCase):
    """시연 중 '변형 문제'로 나올 수 있는 재시작 상황.
    - 시뮬레이터 재시작: seq 가 1부터 다시 시작 → 중복으로 버리면 안 된다
    - 앱 재시작: 메모리의 경보 구간 · 문 열림 시각을 DB 에서 되살려야 한다"""

    P = "inu/stest"

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.dir.name, "t.db")
        self.store = Store(self.path)
        self.eng = Engine(self.store, _Sink())

    def tearDown(self):
        self.store.w.close()
        self.dir.cleanup()

    def send(self, eng, t, kind, did, seq, data, room="lab"):
        eng._handle(t, f"{self.P}/{room}/{kind}/{did}", msg(data, seq=seq, device_id=did, ts=int(t * 1000)).encode())

    def count(self, did):
        return self.store.w.execute("SELECT COUNT(*) FROM readings WHERE device_id = ?", (did,)).fetchone()[0]

    def test_simulator_restart_seq_from_one(self):
        for s in range(1, 101):
            self.send(self.eng, 1000 + s, "co2", "co2-01", s, {"co2": 800})
        for s in range(1, 11):                                   # 재시작 → seq 1 부터
            self.send(self.eng, 2000 + s, "co2", "co2-01", s, {"co2": 900})
        self.send(self.eng, 2011, "co2", "co2-01", 10, {"co2": 900})   # 재시작 뒤의 진짜 중복은 여전히 버림
        self.eng._flush()
        self.assertEqual(self.count("co2-01"), 110)
        self.assertEqual(self.eng.stats["seq_resets"], 1)
        self.assertEqual(self.eng.stats["duplicate"], 1)
        # 커서로 끝까지 읽으면 재시작 전 100건 → 재시작 뒤 10건 순서로 빠짐없이 나온다
        got, cur = [], None
        while True:
            items, cur = self.store.query_readings("co2-01", None, None, 30, cur and Store.parse_cursor(cur))
            got += [i["data"]["co2"] for i in items]
            if not cur:
                break
        self.assertEqual(got, [800] * 100 + [900] * 10)

    def test_dup_fault_is_not_restart(self):
        for s in range(1, 51):
            self.send(self.eng, 1000 + s, "env", "env-01", s, {"temperature": 22, "humidity": 40})
            self.send(self.eng, 1000 + s, "env", "env-01", s, {"temperature": 22, "humidity": 40})
        self.eng._flush()
        self.assertEqual(self.count("env-01"), 50)
        self.assertEqual(self.eng.stats.get("seq_resets", 0), 0)

    def test_app_restart_keeps_active_episode(self):
        self.send(self.eng, 1000, "env", "env-01", 1, {"temperature": 33, "humidity": 40})
        self.eng._flush()
        self.assertEqual(self.eng.stats["alerts"], 1)
        app2 = Engine(self.store, _Sink())                       # 앱 재시작
        self.send(app2, 1005, "env", "env-01", 2, {"temperature": 34, "humidity": 40})
        self.assertEqual(app2.stats.get("alerts", 0), 0)          # 같은 구간 → 새 경보 없음
        self.send(app2, 1010, "env", "env-01", 1, {"temperature": 34, "humidity": 40})  # 이미 저장된 seq → 중복
        self.assertEqual(app2.stats["duplicate"], 1)

    def test_app_restart_old_episode_does_not_swallow_new_alert(self):
        self.send(self.eng, 1000, "power", "power-01", 1, {"power": 900, "energy": 1})
        for i in range(2, 102):                                  # 1002초에 끝나고 200초 동안 정상
            self.send(self.eng, 1000 + i * 2, "power", "power-01", i, {"power": 300, "energy": 1})
        self.eng._flush()
        self.assertEqual(self.eng.stats["alerts"], 1)
        app2 = Engine(self.store, _Sink())                       # 앱 재시작 (마지막 값 1202초)
        self.send(app2, 1230, "power", "power-01", 102, {"power": 900, "energy": 1})
        self.assertEqual(app2.stats.get("alerts", 0), 1)          # 끝난 지 228초 → 새 구간 = 새 경보

    def test_app_restart_keeps_merge_window(self):
        self.send(self.eng, 1000, "power", "power-01", 1, {"power": 900, "energy": 1})
        self.send(self.eng, 1010, "power", "power-01", 2, {"power": 300, "energy": 1})   # 1010초에 끝남
        self.eng._flush()
        app2 = Engine(self.store, _Sink())
        self.send(app2, 1040, "power", "power-01", 3, {"power": 900, "energy": 1})
        self.assertEqual(app2.stats.get("alerts", 0), 0)          # 끝난 지 30초 → 같은 구간 (병합)

    def test_app_restart_resumes_open_door(self):
        self.send(self.eng, 1000, "door", "door-01", 1, {"state": "open"})
        self.eng._flush()
        app2 = Engine(self.store, _Sink())                       # 문이 열린 채로 앱 재시작
        app2._tick(1119)
        self.assertEqual(app2.stats.get("alerts", 0), 0)
        app2._tick(1120)                                          # 메시지가 다시 안 와도 120초에 경보
        self.assertEqual(app2.stats["alerts"], 1)
        app3 = Engine(self.store, _Sink())                       # 경보 뒤 또 재시작해도 중복 경보 없음
        app3._tick(1300)
        self.assertEqual(app3.stats.get("alerts", 0), 0)

class SuspectTest(RestartTest):
    """계약 경보는 아니지만 시연 중 고장(stuck · skew · clash)을 알아보기 위한 '의심 증상'."""

    def test_stuck_values(self):
        for i in range(1, 12):                                    # 같은 값 11번, 5초 간격 = 50초
            self.send(self.eng, 1000 + i * 5, "env", "env-01", i, {"temperature": 22.5, "humidity": 41})
        dev = self.eng.registry.get("env-01")
        self.assertIn("stuck", self.eng.suspects(dev, 1060))
        self.assertEqual(self.eng.stats.get("alerts", 0), 0)    # 경보는 내지 않는다 (오경보 방지)
        self.send(self.eng, 1065, "env", "env-01", 12, {"temperature": 22.6, "humidity": 41})
        self.assertNotIn("stuck", self.eng.suspects(dev, 1065))

    def test_occupancy_same_count_is_normal(self):
        for i in range(1, 20):                                    # 빈 방의 0명은 계속 같아도 정상
            self.send(self.eng, 1000 + i * 10, "occupancy", "occupancy-01", i, {"count": 0, "capacity": 30})
        self.assertEqual(self.eng.suspects(self.eng.registry.get("occupancy-01"), 1200), [])

    def test_clock_skew(self):
        m = json.loads(msg({"co2": 900}, seq=1, device_id="co2-01"))
        m["ts"] = 1_000_000 + 3_600_000                           # 기기 시계가 1시간 빠름
        self.eng._handle(1000.0, f"{self.P}/lab/co2/co2-01", json.dumps(m).encode())
        self.assertIn("skew", self.eng.suspects(self.eng.registry.get("co2-01"), 1000))

    def test_flapping_connection(self):
        for i in range(3):
            self.eng._handle(1000 + i * 20, f"{self.P}/lab/env/env-02/status", b"offline")
            self.eng._handle(1005 + i * 20, f"{self.P}/lab/env/env-02/status", b"online")
        self.assertIn("flapping", self.eng.suspects(self.eng.registry.get("env-02"), 1050))
        self.assertNotIn("flapping", self.eng.suspects(self.eng.registry.get("env-02"), 1300))


if __name__ == "__main__":
    unittest.main()
