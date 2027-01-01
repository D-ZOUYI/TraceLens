import io
import json
import tempfile
import unittest
from contextlib import closing, redirect_stdout
from datetime import date, datetime, timezone
from pathlib import Path
from unittest.mock import patch

from analytics import channels, growth, seo
from collector import crawler_logs, store
from scripts import run


class GrowthTest(unittest.TestCase):
    def setUp(self):
        self.conn = store.connect(":memory:")
        self.addCleanup(self.conn.close)
        store.init_db(self.conn)

    def test_platform_aliases_and_independent_geography(self):
        for source, medium, expected in [
            ("www.bing.com", "referral", ("bing", "seo", "overseas")),
            ("www.google.co.uk", "referral", ("google", "seo", "overseas")),
            ("https://docs.google.com/document/d/123", "referral", ("docs.google.com", "referral", "overseas")),
            ("drive.google.com", "referral", ("drive.google.com", "referral", "overseas")),
            ("mail.google.com", "referral", ("gmail", "email", "overseas")),
            ("gemini.google.com", "referral", ("gemini", "geo", "overseas")),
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

    def test_model_radar_prefers_release_date_before_filtering_relists(self):
        today = date(2027, 1, 1)
        listing = int(datetime(2026, 12, 30, tzinfo=timezone.utc).timestamp())
        payloads = {
            seo.CATALOG_URLS["models.dev"]: {
                "vendor/old": {"name": "Old", "release_date": "2026-01-10"},
                "vendor/recent": {"name": "Recent", "release_date": "2026-12-15"},
            },
            seo.CATALOG_URLS["OpenRouter"]: {"data": [
                {"id": model, "name": model, "created": listing}
                for model in ("vendor/old", "vendor/recent", "vendor/router-only")
            ]},
        }

        def load_catalog(request, timeout):
            if request.full_url not in payloads:
                raise OSError("catalog temporarily unavailable")
            return io.StringIO(json.dumps(payloads[request.full_url]))

        with patch.object(seo, "urlopen", side_effect=load_catalog):
            seo.refresh_models(self.conn, today=today)
        expected = {"vendor/router-only": "2026-12-30", "vendor/recent": "2026-12-15"}
        report = seo.report(self.conn, today=today)
        self.assertEqual({model["id"]: model["released"] for model in report["models"]}, expected)

        del payloads[seo.CATALOG_URLS["models.dev"]]
        with patch.object(seo, "urlopen", side_effect=load_catalog):
            refreshed = seo.refresh_models(self.conn, today=today)
        self.assertIn("error", refreshed["models.dev"])
        report = seo.report(self.conn, today=today)
        self.assertEqual({model["id"]: model["released"] for model in report["models"]}, expected)

    def test_imported_seo_snapshots_keep_provenance_on_the_same_day(self):
        seo.import_snapshot(self.conn, {"as_of": "2026-01-02", "google": {"indexed": 4, "checked": 10}},
                            source_type="live")
        seo.import_snapshot(self.conn, {"as_of": "2026-01-02", "google": {"indexed": 9, "checked": 10}},
                            source_type="simulated")
        for source_type, count in (("live", 4), ("simulated", 9), ("all", 4)):
            with self.subTest(source_type=source_type):
                report = seo.report(self.conn, source_type=source_type)
                self.assertEqual(report["snapshot"]["google"]["indexed"], count)
                self.assertEqual(report["section_sources"]["google"], "live" if source_type == "all" else source_type)

    def test_imported_crawler_logs_are_filtered_by_provenance(self):
        for index, source_type in enumerate(("live", "simulated")):
            record = dict(id=f"id-{index}", timestamp="2026-01-02T08:00:00Z", path=f"/{source_type}",
                          user_agent="ChatGPT-User/1.0")
            crawler_logs.import_lines(self.conn, io.StringIO(json.dumps(record)), source_type=source_type)
        report = crawler_logs.report(self.conn, 1767312000000, 1767398400000, source_type="simulated")
        self.assertEqual([row["path"] for row in report["answer_pages"]], ["/simulated"])
        self.assertEqual(report["sources"], {"simulated": 1})

    def test_crawler_source_conflict_requires_explicit_cli_reclassification(self):
        with tempfile.TemporaryDirectory() as folder:
            db = Path(folder) / "logs.db"
            log = Path(folder) / "access.ndjson"
            log.write_text(json.dumps(dict(id="edge", timestamp="2026-01-02T08:00:00Z", path="/guide",
                                           user_agent="ChatGPT-User/1.0")), encoding="utf-8")

            def import_log(source, *flags):
                output = io.StringIO()
                with redirect_stdout(output):
                    run.main(["import-crawlers", str(log), "--db", str(db), "--source-type", source, *flags])
                return json.loads(output.getvalue())

            self.assertEqual(import_log("simulated")["inserted"], 1)
            conflict = import_log("live")
            self.assertEqual(conflict.get("conflicts"), {"simulated": 1})
            self.assertEqual(conflict["duplicates"], 0)
            with closing(store.connect(db)) as conn:
                live = crawler_logs.report(conn, 1767312000000, 1767398400000, source_type="live")
                self.assertIsNone(live["imported_at"])
                self.assertEqual(live["sources"], {})

            self.assertEqual(import_log("live", "--reclassify")["reclassified"], 1)
            self.assertEqual(import_log("live")["duplicates"], 1)
            self.assertEqual(import_log("simulated")["conflicts"], {"live": 1})
            with closing(store.connect(db)) as conn:
                live = crawler_logs.report(conn, 1767312000000, 1767398400000, source_type="live")
                combined = crawler_logs.report(conn, 1767312000000, 1767398400000)
                self.assertIsNotNone(live["imported_at"])
                self.assertEqual(combined["sources"], {"live": 1})
                self.assertEqual(live["answer_pages"][0]["requests"], 1)

    def test_legacy_imports_remain_available_as_unclassified(self):
        self.conn.executescript("""
            DROP TABLE seo_snapshots;
            DROP TABLE crawler_requests;
            CREATE TABLE seo_snapshots (as_of TEXT PRIMARY KEY, payload TEXT NOT NULL);
            CREATE TABLE crawler_requests (request_id TEXT NOT NULL, request_ts INTEGER NOT NULL,
                agent TEXT NOT NULL, kind TEXT NOT NULL, path TEXT NOT NULL,
                PRIMARY KEY (request_id, request_ts, agent, path));
            INSERT INTO seo_snapshots VALUES ('2026-01-02', '{"google":{"checked":5,"indexed":4}}');
            INSERT INTO crawler_requests VALUES ('old-log', 1767312000000, 'ChatGPT-User', 'answer', '/legacy');
        """)
        store.init_db(self.conn)
        self.assertIsNone(seo.report(self.conn, source_type="live")["snapshot"])
        self.assertEqual(seo.report(self.conn)["section_sources"]["google"], "unclassified")
        logs = crawler_logs.report(self.conn, 1767312000000, 1767398400000)
        self.assertEqual(logs["sources"], {"unclassified": 1})
        self.assertEqual(logs["answer_pages"][0]["path"], "/legacy")
        crawler_logs.import_lines(self.conn, io.StringIO(json.dumps({
            "id": "old-log", "timestamp": 1767312000000, "user_agent": "ChatGPT-User", "path": "/legacy",
        })), source_type="simulated")
        self.assertEqual(crawler_logs.report(self.conn, 1767312000000, 1767398400000)["sources"], {"simulated": 1})
