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

from alerts import AlertEngine, condition  # noqa: E402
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
        rows = [("co2-01", s, s, 1000 + s, json.dumps({"co2": s})) for s in range(1, 26)]
        self.store.insert_readings(rows + [("co2-01", 3, 3, 9999, json.dumps({"co2": -1}))])   # seq 3 중복
        seen, cursor = [], None
        while True:
            items, cursor = self.store.query_readings("co2-01", None, None, 10, cursor and int(cursor))
            seen += [i["seq"] for i in items]
            if not cursor:
                break
        self.assertEqual(seen, list(range(1, 26)))                  # 빠짐 · 중복 없이 오름차순
        self.assertEqual(self.store.query_readings("co2-01", None, None, 5, 2)[0][0]["data"], {"co2": 3})  # 처음 값 유지

    def test_time_filter_uses_received_at(self):
        self.store.insert_readings([("env-01", 1, 5, 1000, "{}"), ("env-01", 2, 6, 2000, "{}")])
        items, _ = self.store.query_readings("env-01", 1500, None, 100, None)
        self.assertEqual([i["seq"] for i in items], [2])


if __name__ == "__main__":
    unittest.main()
