import json
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from datetime import datetime, timezone

from analytics import config, metrics, session_store
from collector import store
from collector.server import create_servers


def _event(name, ts, client="c1", sid="s1", source="google"):
    return {
        "event_name": name, "client_id": client, "session_id": sid, "event_ts": ts,
        "source": source, "medium": "organic", "campaign": "", "page_path": "/",
        "landing_page": "/", "device": "desktop", "region": "CN", "browser": "Chrome",
        "os": "Windows", "engagement_time_msec": 0, "params": {}, "source_type": "live",
    }


class ConfigUnitTest(unittest.TestCase):
    def setUp(self):
        self.conn = store.connect(":memory:")
        store.init_db(self.conn)

    def tearDown(self):
        self.conn.close()

    def test_defaults(self):
        cfg = config.get_config(self.conn)
        self.assertEqual(cfg["conversion_events"], ["signup", "purchase"])
        self.assertEqual([s["event"] for s in cfg["funnel_steps"]], ["page_view", "click", "signup"])
        self.assertIn("访问定价页", cfg["funnel_title"])

    def test_validate_steps_and_events(self):
        with self.assertRaises(ValueError):
            config.validate_funnel_steps([])
        with self.assertRaises(ValueError):
            config.validate_funnel_steps([{"label": "缺少事件"}])
        with self.assertRaises(ValueError):
            config.validate_funnel_steps([{"event": "e", "params": [1]}])
        with self.assertRaises(ValueError):
            config.validate_conversion_events([])
        with self.assertRaises(ValueError):
            config.validate_conversion_events(["a", ""])
        steps = config.validate_funnel_steps(
            [{"event": "page_view", "page_path": "/blog", "params": {"a": 1}}])
        self.assertEqual(steps[0]["label"], "page_view")
        self.assertEqual(steps[0]["params"], {"a": "1"})

    def test_save_persist_and_reset(self):
        saved = config.save_config(self.conn, {
            "funnel_title": "我的漏斗",
            "funnel_steps": [
                {"label": "看文章", "event": "page_view", "page_path": "/blog"},
                {"label": "下单", "event": "purchase"},
            ],
            "conversion_events": ["purchase", "purchase", "signup"],
        })
        self.assertEqual(saved["conversion_events"], ["purchase", "signup"])
        self.assertEqual(saved["funnel_title"], "我的漏斗")
        cfg2 = config.get_config(self.conn)
        self.assertEqual(cfg2["funnel_steps"][0]["page_path"], "/blog")
        reset = config.save_config(self.conn, {"reset": True})
        self.assertEqual(reset["conversion_events"], ["signup", "purchase"])
        self.assertEqual([s["event"] for s in reset["funnel_steps"]], ["page_view", "click", "signup"])

    def test_metric_definitions_are_dynamic(self):
        config.save_config(self.conn, {
            "funnel_title": "购买漏斗",
            "funnel_steps": [
                {"label": "定价页", "event": "page_view", "page_path": "/pricing"},
                {"label": "支付", "event": "purchase"},
            ],
            "conversion_events": ["purchase"],
        })
        defs = config.metric_definitions(self.conn)
        conv = [m for m in defs if m["name"].startswith("转化事件")][0]
        self.assertIn("purchase", conv["definition"])
        self.assertNotIn("signup", conv["definition"])
        funnel = [m for m in defs if m["name"] == "转化漏斗"][0]
        self.assertIn("定价页 → 支付", funnel["definition"])

    def test_ensure_rollups_rebuilds_when_conversion_config_changes(self):
        base = int(datetime(2026, 1, 5, tzinfo=timezone.utc).timestamp() * 1000)
        store.insert_events(self.conn, [
            _event("page_view", base),
            _event("signup", base + 1000),
            _event("purchase", base + 2000),
        ])
        ov = metrics.overview(self.conn, "2026-01-05", "2026-01-05")
        self.assertEqual(ov["kpis"]["conversions"], 2)
        # Change the conversion events directly in meta without an explicit rebuild:
        # ensure_rollups must notice the signature change and rebuild derived tables.
        store.set_meta(self.conn, config.KEY_CONVERSIONS, json.dumps(["purchase"]))
        self.conn.commit()
        ov2 = metrics.overview(self.conn, "2026-01-05", "2026-01-05")
        self.assertEqual(ov2["kpis"]["conversions"], 1)
        self.assertEqual(ov2["kpis"]["conversion_sessions"], 1)


class ConfigServerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.db = os.path.join(cls.tmp.name, "cfg.db")
        cls.api, cls.demo = create_servers(cls.db, port=0, demo_port=0)
        threading.Thread(target=cls.api.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.api.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.api.shutdown()
        cls.api.server_close()
        cls.tmp.cleanup()

    def _json(self, path, data=None, method=None):
        headers = {"Content-Type": "application/json"} if data is not None else {}
        req = urllib.request.Request(self.base + path, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode("utf-8"))

    def test_end_to_end_config_flow(self):
        status, _ = self._json("/api/simulate", json.dumps({"weeks": 12, "seed": 42}).encode(), "POST")
        self.assertEqual(status, 200)
        status, defs = self._json("/api/definitions")
        self.assertEqual(defs["conversion_events"], ["signup", "purchase"])
        status, beh = self._json("/api/behavior")
        self.assertEqual(len(beh["funnel"]), 3)
        self.assertEqual(beh["funnel"][0]["event"], "page_view")
        before_conv = self._json("/api/overview")[1]["kpis"]["conversions"]

        payload = {
            "funnel_title": "内容种草 → 付费转化",
            "funnel_steps": [
                {"label": "逛博客", "event": "page_view", "page_path": "/blog"},
                {"label": "看定价", "event": "page_view", "page_path": "/pricing"},
                {"label": "完成支付", "event": "purchase"},
            ],
            "conversion_events": ["purchase"],
        }
        status, saved = self._json("/api/config", json.dumps(payload).encode(), "POST")
        self.assertEqual(status, 200, saved)
        self.assertEqual(saved["conversion_events"], ["purchase"])
        self.assertIn("rebuilt", saved)
        self.assertGreater(saved["rebuilt"]["sessions"], 0)
        self.assertGreater(saved["rebuilt"]["days"], 0)

        status, cfg = self._json("/api/config")
        self.assertEqual(cfg["funnel_title"], "内容种草 → 付费转化")
        status, beh2 = self._json("/api/behavior")
        self.assertEqual(beh2["funnel_title"], "内容种草 → 付费转化")
        self.assertEqual([s["label"] for s in beh2["funnel"]], ["逛博客", "看定价", "完成支付"])
        self.assertGreater(beh2["funnel"][0]["count"], 0)

        status, defs2 = self._json("/api/definitions")
        self.assertEqual(defs2["conversion_events"], ["purchase"])
        self.assertEqual(defs2["funnel_title"], "内容种草 → 付费转化")
        conv_def = [m for m in defs2["metrics"] if m["name"].startswith("转化事件")][0]
        self.assertIn("purchase", conv_def["definition"])
        self.assertNotIn("signup", conv_def["definition"])

        after_conv = self._json("/api/overview")[1]["kpis"]["conversions"]
        self.assertLess(after_conv, before_conv)
        status, attr = self._json("/api/attribution")
        self.assertEqual(attr["conversion_event"], "purchase")

        status, err = self._json("/api/config", json.dumps({"funnel_steps": []}).encode(), "POST")
        self.assertEqual(status, 400)
        self.assertIn("error", err)
        self.assertEqual(self._json("/api/config")[1]["funnel_title"], "内容种草 → 付费转化")

        status, reset = self._json("/api/config", json.dumps({"reset": True}).encode(), "POST")
        self.assertEqual(status, 200)
        self.assertEqual(reset["conversion_events"], ["signup", "purchase"])
        self.assertEqual([s["event"] for s in reset["funnel_steps"]], ["page_view", "click", "signup"])
        after_reset = self._json("/api/overview")[1]["kpis"]["conversions"]
        self.assertEqual(after_reset, before_conv)


    def test_templates_endpoint(self):
        status, data = self._json("/api/config/templates")
        self.assertEqual(status, 200)
        tpls = data["templates"]
        self.assertEqual([t["key"] for t in tpls],
                         ["registration", "content_to_purchase", "default_registration"])
        for tpl in tpls:
            self.assertTrue(tpl["name"])
            config.validate_funnel_steps(tpl["funnel_steps"])
            config.validate_conversion_events(tpl["conversion_events"])


if __name__ == "__main__":
    unittest.main()
