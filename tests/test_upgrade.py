import json
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from datetime import datetime, timezone

from collector.server import create_servers

JUNE1 = int(datetime(2026, 6, 1, 12, 0, tzinfo=timezone.utc).timestamp() * 1000)
JULY1 = int(datetime(2026, 7, 1, 12, 0, tzinfo=timezone.utc).timestamp() * 1000)


def _request(url, data=None, headers=None, method=None):
    req = urllib.request.Request(url, data=data, headers=headers or {}, method=method)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return resp.status, resp.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8")


class _ServerCase(unittest.TestCase):
    tz = "UTC"

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.db = os.path.join(cls.tmp.name, "upgrade.db")
        cls.api, cls.demo = create_servers(cls.db, port=0, demo_port=0, tz=cls.tz)
        cls.api_port = cls.api.server_address[1]
        cls.demo_port = cls.demo.server_address[1]
        threading.Thread(target=cls.api.serve_forever, daemon=True).start()
        threading.Thread(target=cls.demo.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.api_port}"

    @classmethod
    def tearDownClass(cls):
        cls.api.shutdown()
        cls.demo.shutdown()
        cls.api.server_close()
        cls.demo.server_close()
        cls.tmp.cleanup()

    def get_json(self, path):
        status, body = _request(self.base + path)
        self.assertEqual(status, 200, body)
        return json.loads(body)

    def collect(self, params, headers=None):
        body = "&".join(f"{k}={urllib.request.quote(str(v))}" for k, v in params.items())
        h = {"Content-Type": "text/plain;charset=UTF-8"}
        h.update(headers or {})
        return _request(self.base + "/g/collect", data=body.encode("utf-8"), headers=h)


class UpgradeServerTest(_ServerCase):
    def test_duplicate_event_and_conservation(self):
        base = JUNE1
        body = {
            "v": "2", "eid": "dup-1", "cid": "c-dup", "sid": "1", "en": "page_view",
            "_ts": base, "dl": "http://127.0.0.1/pricing",
            "ep.source": "google", "ep.medium": "organic", "ep.device": "desktop", "ep.region": "CN",
        }
        status, _ = self.collect(body)
        self.assertEqual(status, 204)
        status, _ = self.collect(body)  # same eid -> idempotent duplicate
        self.assertEqual(status, 204)
        q = self.get_json("/api/quality?from=2026-06-01&to=2026-06-01")
        ing = q["ingestion"]
        self.assertTrue(ing["conservation_ok"])
        self.assertGreaterEqual(ing["duplicates"], 1)
        self.assertGreaterEqual(ing["inserted"], 1)
        self.assertEqual(ing["received"], ing["inserted"] + ing["duplicates"] + ing["rejected"])

    def test_missing_cid_counts_rejected(self):
        status, _ = self.collect({"en": "page_view", "_ts": JUNE1})
        self.assertEqual(status, 400)
        q = self.get_json("/api/quality?from=2026-06-01&to=2026-06-01")
        self.assertGreaterEqual(q["ingestion"]["rejected"], 1)
        self.assertTrue(q["ingestion"]["conservation_ok"])

    def test_quality_missing_sid_bot_and_clock_skew(self):
        status, _ = self.collect({
            "v": "2", "eid": "q-1", "cid": "q-c1", "en": "page_view", "_ts": JUNE1,
            "dl": "http://127.0.0.1/pricing",
            "ep.source": "google", "ep.medium": "organic", "ep.device": "desktop", "ep.region": "CN",
        })
        self.assertEqual(status, 204)
        # missing sid + old client timestamp (1h skew)
        status, _ = self.collect({
            "v": "2", "eid": "q-2", "cid": "q-c2", "en": "page_view",
            "_ts": JUNE1 - 3600 * 1000, "dl": "http://127.0.0.1/pricing",
            "ep.source": "google", "ep.medium": "organic", "ep.device": "desktop", "ep.region": "CN",
        })
        self.assertEqual(status, 204)
        # bot user agent
        status, _ = self.collect({
            "v": "2", "eid": "q-3", "cid": "q-c3", "sid": "1", "en": "page_view", "_ts": JUNE1,
            "dl": "http://127.0.0.1/pricing",
            "ep.source": "google", "ep.medium": "organic", "ep.device": "desktop", "ep.region": "CN",
        }, headers={"User-Agent": "ExampleBot/1.0"})
        self.assertEqual(status, 204)
        q = self.get_json("/api/quality?from=2026-05-31&to=2026-06-01")
        self.assertGreater(q["events"]["missing_sid_rate"], 0)
        self.assertGreater(q["events"]["bot_suspect_rate"], 0)
        self.assertGreaterEqual(q["clock_skew"]["p50_ms"], 3500 * 1000)
        self.assertGreater(q["clock_skew"]["gt_5min_rate"], 0)

    def test_late_out_of_order_events_and_sessions(self):
        cid = "late-client"
        # Event B (later) arrives first, without session hint
        status, _ = self.collect({
            "v": "2", "eid": "l-1", "cid": cid, "en": "page_view", "_ts": JULY1 + 5000,
            "dl": "http://127.0.0.1/pricing", "ep.source": "google", "ep.medium": "organic",
        })
        self.assertEqual(status, 204)
        # Event A (earlier) arrives late and belongs to the same 30-min window
        status, _ = self.collect({
            "v": "2", "eid": "l-2", "cid": cid, "en": "session_start", "_ts": JULY1 - 3000,
            "dl": "http://127.0.0.1/", "ep.source": "google", "ep.medium": "organic",
        })
        self.assertEqual(status, 204)
        ov = self.get_json("/api/overview?from=2026-07-01&to=2026-07-01")
        self.assertEqual(ov["kpis"]["sessions"], 1)
        self.assertEqual(ov["kpis"]["pv"], 1)
        # Event C arrives 31 minutes after B -> new authoritative session
        status, _ = self.collect({
            "v": "2", "eid": "l-3", "cid": cid, "en": "page_view", "_ts": JULY1 + 5000 + 1800000 + 1000,
            "dl": "http://127.0.0.1/", "ep.source": "google", "ep.medium": "organic",
        })
        self.assertEqual(status, 204)
        ov = self.get_json("/api/overview?from=2026-07-01&to=2026-07-01")
        self.assertEqual(ov["kpis"]["sessions"], 2)
        self.assertEqual(ov["kpis"]["pv"], 2)

    def test_compare_prev_deltas(self):
        day2 = JUNE1 + 86400000
        for i in range(2):
            self.collect({
                "v": "2", "eid": f"cmp-a-{i}", "cid": f"cmp-a-{i}", "sid": "1", "en": "page_view",
                "_ts": JUNE1 + i * 1000, "dl": "http://127.0.0.1/", "ep.source": "google",
                "ep.medium": "organic", "ep.device": "desktop", "ep.region": "CN",
            })
        for i in range(4):
            self.collect({
                "v": "2", "eid": f"cmp-b-{i}", "cid": f"cmp-b-{i}", "sid": "1", "en": "page_view",
                "_ts": day2 + i * 1000, "dl": "http://127.0.0.1/", "ep.source": "google",
                "ep.medium": "organic", "ep.device": "desktop", "ep.region": "CN",
            })
        ov = self.get_json("/api/overview?from=2026-06-02&to=2026-06-02&compare=prev")
        self.assertEqual(ov["range"], {"from": "2026-06-02", "to": "2026-06-02"})
        self.assertEqual(ov["previous"]["range"], {"from": "2026-06-01", "to": "2026-06-01"})
        self.assertEqual(ov["previous"]["kpis"]["pv"], 2)
        self.assertEqual(ov["kpis"]["pv"], 4)
        self.assertEqual(ov["deltas"]["pv"], 100.0)


class TimezoneServerTest(_ServerCase):
    tz = "Asia/Shanghai"

    def test_timezone_boundary(self):
        ts = int(datetime(2026, 6, 1, 17, 0, tzinfo=timezone.utc).timestamp() * 1000)
        status, _ = self.collect({
            "v": "2", "eid": "tz-1", "cid": "tz-client", "sid": "1", "en": "page_view",
            "_ts": ts, "dl": "http://127.0.0.1/", "ep.source": "google",
            "ep.medium": "organic", "ep.device": "desktop", "ep.region": "CN",
        })
        self.assertEqual(status, 204)
        sh = self.get_json("/api/overview?from=2026-06-02&to=2026-06-02")
        self.assertEqual(sh["kpis"]["pv"], 1)
        self.assertEqual(sh["timezone"], "Asia/Shanghai")
        utc_day = self.get_json("/api/overview?from=2026-07-01&to=2026-07-01")
        self.assertEqual(utc_day["kpis"]["pv"], 0)


if __name__ == "__main__":
    unittest.main()
