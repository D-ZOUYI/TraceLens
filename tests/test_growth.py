import io
import json
import unittest
from datetime import date

from analytics import channels, growth, seo
from collector import crawler_logs, store


class GrowthTest(unittest.TestCase):
    def setUp(self):
        self.conn = store.connect(":memory:")
        self.addCleanup(self.conn.close)
        store.init_db(self.conn)

    def test_platform_aliases_and_independent_geography(self):
        for source, medium, expected in [
            ("www.bing.com", "referral", ("bing", "seo", "overseas")),
            ("www.google.co.uk", "referral", ("google", "seo", "overseas")),
            ("wx.mail.qq.com", "referral", ("qq-mail", "email", "domestic")),
            ("github.com", "referral", ("github", "referral", "overseas")),
            ("chat.openai.com", "referral", ("chatgpt", "geo", "overseas")),
            ("doubao.com", "referral", ("doubao", "geo", "domestic")),
            ("chatgpt.com.example.com", "referral", ("chatgpt.com.example.com", "referral", "unknown")),
            ("bing", "cpc", ("bing", "paid", "overseas")),
            ("weekly-digest", "e-mail", ("weekly-digest", "email", "unknown")),
        ]:
            with self.subTest(source=source):
                self.assertEqual(channels.classify(source, medium), expected)
        self.assertEqual(channels.visitor_region("CN-上海"), ("CN", "domestic"))
        self.assertEqual(channels.visitor_region("HK"), ("HK", "overseas"))
        self.assertEqual(channels.visitor_region("XX"), ("", "unknown"))

    def test_signup_uses_first_session_even_outside_range_and_excludes_bots(self):
        first = 1767225600000  # 2026-01-01 UTC
        events = [
            ("visitor", first, "page_view", "chatgpt.com", "US", ""),
            ("visitor", first + 86400000, "page_view", "baidu.com", "CN", ""),
            ("visitor", first + 86401000, "signup", "baidu.com", "CN", ""),
            ("visitor", first + 86402000, "signup", "baidu.com", "CN", ""),
            ("another", first + 86402000, "page_view", "wx.mail.qq.com", "", ""),
            ("bot", first + 86402000, "signup", "baidu.com", "CN", "ChatGPT-User/1.0"),
        ]
        store.insert_events(self.conn, [
            dict(client_id=cid, event_ts=ts, event_name=name, source=source, medium="referral",
                 region=region, user_agent=ua, page_path="/")
            for cid, ts, name, source, region, ua in events
        ])
        report = growth.report(self.conn, "2026-01-02", "2026-01-02")
        self.assertEqual(report["kpis"]["sessions"], 2)
        self.assertEqual(report["kpis"]["signups"], 1)
        self.assertEqual(report["first_touch"][0]["source"], "chatgpt")
        self.assertEqual(report["visitor_regions"][0]["signups"], 1)
        self.assertEqual(report["source_regions"][0]["sessions"], 2)
        self.assertEqual(report["geo_sources"], [])
        self.assertEqual(growth.report(self.conn, "2026-01-01", "2026-01-01")["geo_sources"][0]["source"], "chatgpt")
        overview = growth.overview(self.conn, "2026-01-02", "2026-01-02")
        self.assertEqual(overview["kpis"]["pv"], 2)
        self.assertEqual(overview["kpis"]["signups"], 1)

    def test_import_logs_dedupes_and_separates_ai_fetches_from_crawlers(self):
        entries = [
            dict(RayID="a", EdgeStartTimestamp="2026-01-02T08:09:12Z", ClientRequestURI="/guide?token=discard", ClientRequestUserAgent="ChatGPT-User/1.0", EdgeResponseStatus=200),
            dict(id="b", timestamp="2026-01-02T08:10:00Z", path="/guide", user_agent="GPTBot/1.0"),
            dict(id="c", timestamp="2026-01-02T08:10:00Z", path="/guide", user_agent="Chrome/1.0"),
        ]
        data = "\n".join(map(json.dumps, entries))
        self.assertEqual(crawler_logs.import_lines(self.conn, io.StringIO(data))["inserted"], 2)
        self.assertEqual(crawler_logs.import_lines(self.conn, io.StringIO(data))["duplicates"], 2)
        report = crawler_logs.report(self.conn, 1767312000000, 1767398400000)
        self.assertEqual(report["answer_pages"], [{"path": "/guide", "agents": "ChatGPT-User", "requests": 1}])
        self.assertEqual(sum(row["requests"] for row in report["agents"]), 2)

    def test_seo_import_is_validated_and_missing_is_not_zero(self):
        self.assertIsNone(seo.report(self.conn)["snapshot"])
        seo.import_snapshot(self.conn, {"as_of": "2026-01-02", "google": {"indexed": 1, "checked": 4}})
        self.assertEqual(seo.report(self.conn)["snapshot"]["google"]["indexed"], 1)
        with self.assertRaises(ValueError):
            seo.import_snapshot(self.conn, {"as_of": "2026-01-03", "google": {"indexed": 5, "checked": 4}})
        self.assertEqual(seo.report(self.conn)["snapshot"]["as_of"], "2026-01-02")

    def test_model_radar_tracks_recent_models_and_coverage(self):
        seo.import_snapshot(self.conn, {"as_of": "2026-01-02", "models": [
            {"id": "vendor/recent", "name": "Recent", "released": "2025-12-21"},
            {"id": "vendor/uncovered", "name": "Uncovered", "released": "2025-12-20"},
            {"id": "vendor/old", "name": "Old", "released": "2024-08-01"},
        ]})
        seo.import_snapshot(self.conn, {"as_of": "2026-01-03", "coverage": [
            {"id": "vendor/recent", "path": "/guides/recent", "bing_recent": 8},
        ]})
        report = seo.report(self.conn, today=date(2026, 1, 3))
        self.assertTrue(report["has_coverage"])
        self.assertEqual([row["id"] for row in report["models"]], ["vendor/recent", "vendor/uncovered"])
        self.assertEqual(report["models"][0]["coverage"]["bing_recent"], 8)
        self.assertIsNone(report["models"][1]["coverage"])
