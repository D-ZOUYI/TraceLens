import json
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request

from collector import store
from collector.server import create_servers


class ServerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.db = os.path.join(cls.tmp.name, "test.db")
        cls.api, cls.demo = create_servers(cls.db, port=0, demo_port=0)
        cls.api_port = cls.api.server_address[1]
        cls.demo_port = cls.demo.server_address[1]
        threading.Thread(target=cls.api.serve_forever, daemon=True).start()
        threading.Thread(target=cls.demo.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.api_port}"
        cls.demo_base = f"http://127.0.0.1:{cls.demo_port}"

    @classmethod
    def tearDownClass(cls):
        cls.api.shutdown()
        cls.demo.shutdown()
        cls.api.server_close()
        cls.demo.server_close()
        cls.tmp.cleanup()

    def _request(self, url, data=None, headers=None, method=None):
        req = urllib.request.Request(url, data=data, headers=headers or {}, method=method)
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, resp.read().decode("utf-8"), dict(resp.headers)

    def _json(self, url, data=None, headers=None, method=None):
        status, body, _ = self._request(url, data, headers, method)
        return status, json.loads(body)

    def _error(self, url, data=None, headers=None, method=None):
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self._request(url, data, headers, method)
        exc = ctx.exception
        body = exc.read().decode("utf-8")
        exc.close()
        return exc.code, json.loads(body)

    def test_01_collect_beacon_and_query(self):
        body = (f"v=2&cid=WL1.1.100&sid=100&en=page_view&_ts=1767000000000"
                f"&dl=http%3A%2F%2F127.0.0.1%3A{self.demo_port}%2Fpricing"
                "&ep.source=google&ep.medium=organic&ep.device=desktop&ep.region=CN")
        status, _, headers = self._request(
            self.base + "/g/collect", data=body.encode("utf-8"),
            headers={"Content-Type": "text/plain;charset=UTF-8"})
        self.assertEqual(status, 204)
        self.assertEqual(headers.get("Access-Control-Allow-Origin"), "*")
        status, st = self._json(self.base + "/api/status")
        self.assertEqual(st["total"], 1)
        self.assertEqual(st["live"], 1)
        status, ov = self._json(self.base + "/api/overview")
        self.assertEqual(ov["kpis"]["pv"], 1)
        status, ov = self._json(self.base + "/api/overview?from=2025-12-24&to=2026-01-06")
        self.assertEqual(ov["kpis"]["pv"], 1)
        status, _, _ = self._request(
            self.base + "/g/collect?cid=WL1.2.101&sid=101&en=page_view&_ts=1767000001000"
            "&dl=http://127.0.0.1/pricing&ep.source=(direct)&ep.medium=(none)")
        self.assertEqual(status, 204)
        status, st = self._json(self.base + "/api/status")
        self.assertEqual(st["total"], 2)

    def test_02_simulate_attribution_and_reset(self):
        status, res = self._json(
            self.base + "/api/simulate",
            data=json.dumps({"weeks": 2, "seed": 1}).encode("utf-8"),
            headers={"Content-Type": "application/json"}, method="POST")
        self.assertEqual(status, 200)
        self.assertGreater(res["inserted"], 100)
        status, attr = self._json(self.base + "/api/attribution?event=signup&half_life=7&include_direct=1")
        self.assertGreater(attr["conversions"], 0)
        self.assertIn("explanations", attr)
        self.assertIn("range", attr)
        status, beh = self._json(self.base + "/api/behavior")
        self.assertEqual(len(beh["funnel"]), 3)
        status, ret = self._json(self.base + "/api/retention?weeks=8")
        self.assertGreater(len(ret["cohorts"]), 0)
        status, acq = self._json(self.base + "/api/acquisition")
        self.assertGreater(len(acq["channels"]), 0)
        status, defs = self._json(self.base + "/api/definitions")
        self.assertGreater(len(defs["metrics"]), 0)
        status, evs = self._json(self.base + "/api/events?limit=5")
        self.assertEqual(len(evs["events"]), 5)
        status, _ = self._json(
            self.base + "/api/reset", data=b"{}",
            headers={"Content-Type": "application/json"}, method="POST")
        status, st = self._json(self.base + "/api/status")
        self.assertEqual(st["total"], 0)

    def test_03_unknown_route_404(self):
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self._request(self.base + "/api/nope")
        self.assertEqual(ctx.exception.code, 404)

    def test_04_bad_dates_and_half_life_return_400(self):
        bad_urls = [
            "/api/overview?from=bad",
            "/api/overview?to=2026-13-40",
            "/api/acquisition?from=bad",
            "/api/acquisition?to=bad",
            "/api/behavior?from=bad",
            "/api/behavior?to=bad",
            "/api/attribution?from=bad",
            "/api/attribution?to=bad",
        ]
        for url in bad_urls:
            with self.subTest(url=url):
                code, body = self._error(self.base + url)
                self.assertEqual(code, 400)
                self.assertIn("error", body)
        for hl in ("nan", "inf", "-inf", "0", "-1", "abc"):
            with self.subTest(half_life=hl):
                code, body = self._error(self.base + f"/api/attribution?half_life={hl}")
                self.assertEqual(code, 400)
                self.assertIn("error", body)
        # Valid params still work on an empty database; an empty half_life
        # falls back to the default (like other numeric params).
        for query in ("half_life=7", "half_life="):
            with self.subTest(query=query):
                status, attr = self._json(self.base + "/api/attribution?" + query)
                self.assertEqual(status, 200)
                self.assertEqual(attr["conversions"], 0)

    def test_05_numeric_params_clamped(self):
        for cid in ("WL5.1", "WL5.2"):
            status, _, _ = self._request(
                self.base + f"/g/collect?cid={cid}&sid=1&en=page_view&_ts=1767000000000")
            self.assertEqual(status, 204)
        status, evs = self._json(self.base + "/api/events?limit=-1")
        self.assertEqual(status, 200)
        self.assertEqual(len(evs["events"]), 1)
        status, evs = self._json(self.base + "/api/events?limit=0")
        self.assertEqual(status, 200)
        self.assertEqual(len(evs["events"]), 1)
        status, evs = self._json(self.base + "/api/events?limit=999999")
        self.assertEqual(status, 200)
        self.assertLessEqual(len(evs["events"]), 1000)
        code, _ = self._error(self.base + "/api/events?limit=abc")
        self.assertEqual(code, 400)
        for raw, expected in (("0", 1), ("-5", 1), ("99999", 1440)):
            with self.subTest(window=raw):
                status, rt = self._json(self.base + f"/api/realtime?window={raw}")
                self.assertEqual(status, 200)
                self.assertEqual(rt["window_min"], expected)
        code, _ = self._error(self.base + "/api/realtime?window=abc")
        self.assertEqual(code, 400)
        for raw, expected in (("0", 1), ("-3", 1), ("999", 52)):
            with self.subTest(weeks=raw):
                status, ret = self._json(self.base + f"/api/retention?weeks={raw}")
                self.assertEqual(status, 200)
                self.assertEqual(ret["weeks"], expected)
        code, _ = self._error(self.base + "/api/retention?weeks=abc")
        self.assertEqual(code, 400)

    def test_06_simulate_payload_validation(self):
        def status_snapshot():
            _, st = self._json(self.base + "/api/status")
            return st

        # Seed simulated data so we can verify invalid requests never clear it.
        status, res = self._json(
            self.base + "/api/simulate",
            data=json.dumps({"weeks": 1, "seed": 5}).encode("utf-8"),
            headers={"Content-Type": "application/json"}, method="POST")
        self.assertEqual(status, 200)
        self.assertEqual(res["weeks"], 1)
        self.assertGreater(res["inserted"], 0)
        baseline = status_snapshot()
        self.assertEqual(baseline["simulated"], res["inserted"])

        bad_bodies = [
            b"{not json",
            b"[]",
            b"null",
            b"123",
            json.dumps({"weeks": 1, "seed": "abc"}).encode("utf-8"),
            json.dumps({"weeks": 1, "seed": 1.5}).encode("utf-8"),
            json.dumps({"weeks": 1, "seed": True}).encode("utf-8"),
            json.dumps({"weeks": "1", "seed": 1}).encode("utf-8"),
            json.dumps({"weeks": 1.5, "seed": 1}).encode("utf-8"),
            json.dumps({"weeks": None, "seed": 1}).encode("utf-8"),
            json.dumps({"weeks": 0, "seed": 1}).encode("utf-8"),
            json.dumps({"weeks": -5, "seed": 1}).encode("utf-8"),
            json.dumps({"weeks": 53, "seed": 1}).encode("utf-8"),
            json.dumps({"weeks": 100, "seed": 1}).encode("utf-8"),
        ]
        for raw in bad_bodies:
            with self.subTest(body=raw):
                code, body = self._error(
                    self.base + "/api/simulate", data=raw,
                    headers={"Content-Type": "application/json"}, method="POST")
                self.assertEqual(code, 400)
                self.assertIn("error", body)
                # Invalid requests must not clear or rebuild simulated data.
                self.assertEqual(status_snapshot(), baseline)

        # Valid weeks in 1..52 rebuild simulated data with 200.
        status, res = self._json(
            self.base + "/api/simulate",
            data=json.dumps({"weeks": 2, "seed": 1}).encode("utf-8"),
            headers={"Content-Type": "application/json"}, method="POST")
        self.assertEqual(status, 200)
        self.assertEqual(res["weeks"], 2)
        self.assertGreater(res["inserted"], 0)
        self.assertEqual(status_snapshot()["simulated"], res["inserted"])

        # /api/reset rejects invalid or non-object JSON bodies and keeps data.
        for raw in (b"{not json", b"[]", b"null", b"123"):
            with self.subTest(reset_body=raw):
                code, body = self._error(
                    self.base + "/api/reset", data=raw,
                    headers={"Content-Type": "application/json"}, method="POST")
                self.assertEqual(code, 400)
                self.assertIn("error", body)
        self.assertGreater(status_snapshot()["total"], 0)
        # Empty body and object bodies are accepted.
        status, ok = self._json(self.base + "/api/reset", data=b"", method="POST")
        self.assertEqual(status, 200)
        self.assertEqual(ok, {"ok": True})
        self.assertEqual(status_snapshot()["total"], 0)

    def test_07_empty_sid_stored_as_null_and_missing_cid_rejected(self):
        status, _, _ = self._request(
            self.base + "/g/collect?cid=WL7.1&sid=&en=page_view&_ts=1767000000000")
        self.assertEqual(status, 204)
        status, _, _ = self._request(
            self.base + "/g/collect?cid=WL7.2&en=page_view&_ts=1767000000000")
        self.assertEqual(status, 204)
        status, _, _ = self._request(
            self.base + "/g/collect",
            data=b"cid=WL7.3&sid=&en=page_view&_ts=1767000000000",
            headers={"Content-Type": "text/plain;charset=UTF-8"})
        self.assertEqual(status, 204)
        conn = store.connect(self.db)
        try:
            rows = conn.execute(
                "SELECT client_id, session_id FROM events WHERE client_id LIKE 'WL7.%' "
                "ORDER BY client_id").fetchall()
        finally:
            conn.close()
        self.assertEqual([r["client_id"] for r in rows], ["WL7.1", "WL7.2", "WL7.3"])
        for r in rows:
            self.assertIsNone(r["session_id"])
        # Missing cid is rejected with JSON 400, not a dropped connection.
        code, body = self._error(self.base + "/g/collect?en=page_view")
        self.assertEqual(code, 400)
        self.assertIn("cid", body["error"])

    def test_08_large_payload_413_and_service_survives(self):
        big = b"cid=WL8&payload=" + b"x" * (1024 * 1024)
        code, body = self._error(
            self.base + "/g/collect", data=big,
            headers={"Content-Type": "text/plain;charset=UTF-8"})
        self.assertEqual(code, 413)
        self.assertIn("error", body)
        code, body = self._error(
            self.base + "/api/simulate", data=b" " * (1024 * 1024 + 1),
            headers={"Content-Type": "application/json"}, method="POST")
        self.assertEqual(code, 413)
        status, st = self._json(self.base + "/api/status")
        self.assertEqual(status, 200)
        self.assertIn("total", st)
        # CORS preflight still works.
        status, _, headers = self._request(
            self.base + "/g/collect", method="OPTIONS")
        self.assertEqual(status, 204)
        self.assertEqual(headers.get("Access-Control-Allow-Origin"), "*")

    def test_09_demo_config_points_at_api_port(self):
        status, body, headers = self._request(self.demo_base + "/config.js")
        self.assertEqual(status, 200)
        self.assertIn("javascript", headers.get("Content-Type", ""))
        self.assertIn("window.TRACELENS_CONFIG", body)
        self.assertIn(f"http://127.0.0.1:{self.api_port}/g/collect", body)


if __name__ == "__main__":
    unittest.main()
