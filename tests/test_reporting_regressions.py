import io
import json
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from analytics import session_store
from collector import crawler_logs, store
from collector.server import create_servers


class ReportingServerTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db_path = Path(folder.name) / "report.db"
        api, demo = create_servers(self.db_path, port=0, demo_port=0)
        self.api = api
        self.addCleanup(demo.server_close)
        self.addCleanup(api.server_close)
        threading.Thread(target=api.serve_forever, daemon=True).start()
        self.addCleanup(api.shutdown)
        self.base = f"http://127.0.0.1:{api.server_port}"

    def _request(self, path, payload=None, user_agent="Mozilla/5.0", *, edge_country=None):
        body = json.dumps(payload).encode() if payload is not None else None
        headers = {"Content-Type": "application/json", "User-Agent": user_agent}
        if edge_country is not None:
            headers["CF-IPCountry"] = edge_country
        with urlopen(Request(self.base + path, body, headers), timeout=10) as response:
            return response.status, json.load(response) if response.status != 204 else None

    def _collect(self, client, name, date, source, user_agent="Mozilla/5.0"):
        timestamp = int(datetime.fromisoformat(date + "+00:00").timestamp() * 1000)
        status, _ = self._request("/g/collect", {
            "cid": client, "en": name, "_ts": timestamp, "ep.source": source, "ep.medium": "organic",
        }, user_agent)
        self.assertEqual(status, 204)

    def test_collection_status_only_counts_live_events_and_uses_receipt_time(self):
        empty = {"last_received_at": None, "has_page_view": False, "has_signup": False}
        initial = self._request("/api/status")[1]
        self.assertIsNone(initial["site"])
        self.assertEqual(initial.get("collection"), empty)

        with closing(store.connect(self.db_path)) as conn:
            store.insert_events(conn, [
                {"client_id": "demo", "event_name": name, "event_ts": 1767225600000,
                 "received_at": "2026-12-20T12:00:00Z", "source_type": "simulated"}
                for name in ("page_view", "signup")
            ])
        self.assertEqual(self._request("/api/status")[1]["collection"], empty)

        payload = {"cid": "visitor", "tid": "my-site", "en": "page_view", "_ts": 1767225600000}
        with patch.object(store, "now_iso", return_value="2026-01-02T09:00:00Z"):
            self.assertEqual(self._request("/g/collect", payload)[0], 204)
        observed = self._request("/api/status")[1]
        self.assertEqual(observed["site"], "my-site")
        self.assertEqual(observed["collection"], {
            "last_received_at": "2026-01-02T09:00:00Z", "has_page_view": True, "has_signup": False,
        })

        with patch.object(store, "now_iso", return_value="2026-01-02T09:05:00Z"):
            self.assertEqual(self._request("/g/collect", {**payload, "en": "signup", "_ts": 1767222000000})[0], 204)
        self.assertEqual(self._request("/api/status")[1]["collection"], {
            "last_received_at": "2026-01-02T09:05:00Z", "has_page_view": True, "has_signup": True,
        })

    def test_custom_conversion_is_available_in_funnel_and_attribution(self):
        self._request("/api/config", {"conversion_events": ["lead"], "funnel_steps": [
            {"event": "page_view"}, {"event": "lead"},
        ]})
        self._collect("visitor", "page_view", "2026-12-01T09:00:00", "google")
        self._collect("visitor", "lead", "2026-12-01T09:01:00", "google")
        self.assertEqual(self._request("/api/behavior")[1]["funnel"][-1]["count"], 1)
        result = self._request("/api/attribution?event=lead")[1]
        self.assertEqual(result["conversion_event"], "lead")
        self.assertEqual(result["conversions"], 1)

    def test_same_millisecond_conversion_has_one_session_and_no_later_touch(self):
        timestamp = "2026-12-01T09:00:00"
        self._collect("visitor", "page_view", timestamp, "google")
        self._collect("visitor", "signup", timestamp, "bing")
        self._collect("visitor", "page_view", timestamp, "newsletter")
        result = self._request("/api/attribution?event=signup")[1]
        self.assertEqual(result["conversions"], 1)
        channels = {row["channel"]: row for row in result["channels"]}
        self.assertEqual(set(channels), {"google", "bing"})
        self.assertEqual(channels["google"]["share"]["first_click"], 100)
        self.assertEqual(channels["bing"]["share"]["last_click"], 100)

    def test_short_time_decay_half_life_conserves_credit_without_direct(self):
        self._collect("visitor", "page_view", "2025-12-01T09:00:00", "google")
        self._collect("visitor", "signup", "2025-12-21T09:00:00", "(direct)")
        result = self._request("/api/attribution?event=signup&include_direct=0&half_life=0.01")[1]
        self.assertEqual(result["conversions"], 1)
        self.assertEqual([row["channel"] for row in result["channels"]], ["google"])
        self.assertEqual(result["channels"][0]["credit"], {
            "first_click": 1.0, "last_click": 1.0, "linear": 1.0, "time_decay": 1.0,
        })

    def test_bot_conversions_and_touches_are_excluded_from_attribution(self):
        self._collect("visitor", "page_view", "2026-12-01T09:00:00", "bot-touch", "Googlebot/2.1")
        self._collect("visitor", "signup", "2026-12-01T09:10:00", "google")
        self._collect("crawler", "signup", "2026-12-01T09:15:00", "spam", "Googlebot/2.1")
        result = self._request("/api/attribution?event=signup")[1]
        overview = self._request("/api/growth/overview")[1]
        self.assertEqual(result["conversions"], overview["kpis"]["signups"])
        self.assertEqual([row["channel"] for row in result["channels"]], ["google"])

    def test_browser_event_sources_are_isolated_across_reports(self):
        timestamp = "2026-12-01T09:00:00"
        self._collect("same-client", "signup", timestamp, "google")
        with closing(store.connect(self.db_path)) as conn:
            store.insert_events(conn, [{
                "client_id": "same-client", "event_name": "signup", "source_type": "simulated",
                "event_ts": int(datetime.fromisoformat(timestamp + "+00:00").timestamp() * 1000),
                "source": "chatgpt", "medium": "organic",
            }])
            session_store.rebuild_sessions(conn)
            session_store.refresh_rollups(conn)

        for source_type, expected in (("live", {"google"}), ("simulated", {"chatgpt"}),
                                      ("all", {"google", "chatgpt"})):
            with self.subTest(source_type=source_type):
                query = f"?source_type={source_type}"
                growth = self._request("/api/growth" + query)[1]
                self.assertEqual({row["source"] for row in growth["sources"]}, expected)
                self.assertEqual(growth["kpis"]["signups"], len(expected))
                self.assertEqual(growth["source_type"], source_type)
                summary = self._request("/api/growth/overview" + query)[1]
                self.assertEqual(summary["kpis"]["sessions"], len(expected))
                attr = self._request("/api/attribution" + query + "&event=signup")[1]
                self.assertEqual(attr["conversions"], len(expected))
                self.assertEqual({row["channel"] for row in attr["channels"]}, expected)

    def test_late_visit_moves_daily_session_back_across_midnight(self):
        earlier = "?from=2026-12-01&to=2026-12-01"
        later = "?from=2026-12-02&to=2026-12-02"
        self._collect("visitor", "page_view", "2026-12-02T00:10:00", "google")
        self.assertEqual(self._request("/api/overview" + later)[1]["kpis"]["sessions"], 1)

        self._collect("visitor", "page_view", "2026-12-01T23:55:00", "google")
        for endpoint in ("/api/overview", "/api/growth/overview"):
            with self.subTest(endpoint=endpoint):
                self.assertEqual(self._request(endpoint + earlier)[1]["kpis"]["sessions"], 1)
                after_midnight = self._request(endpoint + later)[1]["kpis"]
                self.assertEqual(after_midnight["sessions"], 0)
                self.assertEqual(after_midnight["pv"], 1)

    def test_failed_session_update_is_rebuilt_from_accepted_events(self):
        self._collect("visitor", "page_view", "2026-12-02T00:10:00", "google")
        with patch.object(session_store, "rebuild_sessions", side_effect=RuntimeError("retryable rebuild failure")):
            self._collect("visitor", "page_view", "2026-12-01T23:55:00", "google")

        self.assertEqual(self._request("/api/status")[1]["live"], 2)
        later = self._request("/api/overview?from=2026-12-02&to=2026-12-02")[1]["kpis"]
        self.assertEqual((later["sessions"], later["pv"]), (0, 1))

    def test_quality_recovers_failed_session_update_on_first_read(self):
        with patch.object(session_store, "rebuild_sessions", side_effect=RuntimeError("retryable rebuild failure")):
            self._collect("visitor", "page_view", "2025-12-02T09:00:00", "google")

        data = self._request("/api/quality?from=2025-12-02&to=2025-12-02")[1]
        self.assertEqual((data["events"]["live_in_range"], data["sessions"]["total"]), (1, 1))

    def test_cross_midnight_visitors_count_the_same_on_both_pages(self):
        self._collect("visitor", "page_view", "2025-12-01T23:55:00", "google")
        self._collect("visitor", "page_view", "2025-12-02T00:10:00", "google")
        self._collect("visitor", "page_view", "2025-12-02T00:11:00", "google")
        self._collect("crawler", "page_view", "2025-12-02T00:12:00", "google", "Googlebot/2.1")
        period = "?from=2025-12-02&to=2025-12-02&source_type=live"
        for endpoint in ("/api/growth/overview", "/api/growth"):
            with self.subTest(endpoint=endpoint):
                result = self._request(endpoint + period)[1]["kpis"]
                self.assertEqual((result["users"], result["sessions"]), (1, 0))

    def test_first_activity_after_empty_period_has_no_percentage_change(self):
        self._collect("visitor", "page_view", "2025-12-02T09:00:00", "google")
        period = "?from=2025-12-02&to=2025-12-02&compare=prev"
        for endpoint in ("/api/growth/overview", "/api/overview"):
            with self.subTest(endpoint=endpoint):
                result = self._request(endpoint + period)[1]
                self.assertEqual((result["previous"]["kpis"]["pv"], result["kpis"]["pv"]), (0, 1))
                self.assertIsNone(result["deltas"]["pv"])

    def test_date_preset_resolves_same_source_and_period_across_dashboard_api(self):
        self._collect("visitor", "signup", "2025-12-01T09:00:00", "google")
        with closing(store.connect(self.db_path)) as conn:
            for day, source in ((10, "live"), (20, "simulated")):
                crawler_logs.import_lines(conn, io.StringIO(json.dumps({
                    "id": source, "timestamp": f"2025-12-{day}T12:00:00Z", "user_agent": "Googlebot/2.1", "path": "/",
                })), source_type=source)

        recent = {"from": "2025-12-04", "to": "2025-12-10"}
        custom = {"from": "2025-12-01", "to": "2025-12-01"}
        endpoints = ("/api/growth/overview", "/api/growth", "/api/behavior", "/api/attribution", "/api/quality")
        for endpoint in endpoints:
            with self.subTest(endpoint=endpoint):
                result = self._request(endpoint + "?days=7&source_type=live")[1]
                self.assertEqual(result["range"], recent)
                result = self._request(endpoint + "?from=2025-12-01&to=2025-12-01&days=7&source_type=live")[1]
                self.assertEqual(result["range"], custom)
        self.assertEqual(self._request("/api/growth/overview?days=7&source_type=live")[1]["kpis"]["signups"], 0)
        self.assertEqual(self._request("/api/attribution?days=7&source_type=live")[1]["conversions"], 0)
        self.assertEqual(self._request("/api/quality?days=7&source_type=live")[1]["events"]["live_in_range"], 0)

    def test_future_client_clock_is_corrected_and_remains_visible_in_quality(self):
        now = datetime.now(timezone.utc)
        future_ms = int((now + timedelta(days=365)).timestamp() * 1000)
        status, _ = self._request("/g/collect", {"cid": "future-clock", "_ts": future_ms})
        self.assertEqual(status, 204)
        event = self._request("/api/events")[1]["events"][0]
        self.assertLess(abs(event["event_ts"] - int(now.timestamp() * 1000)), 10_000)
        self.assertEqual(event["client_event_ts"], future_ms)
        quality = self._request("/api/quality")[1]["clock_skew"]
        self.assertLess(quality["p50_ms"], -300_000)
        self.assertEqual(quality["gt_5min_rate"], 100)

    def test_small_client_clock_difference_keeps_event_time(self):
        client_ms = int((datetime.now(timezone.utc) + timedelta(seconds=30)).timestamp() * 1000)
        self.assertEqual(self._request("/g/collect", {"cid": "visitor", "_ts": client_ms})[0], 204)
        event = self._request("/api/events")[1]["events"][0]
        self.assertEqual(event["event_ts"], client_ms)
        self.assertIsNone(event["client_event_ts"])

    def test_future_legacy_events_and_imported_crawlers_do_not_anchor_default_dates(self):
        now = datetime.now(timezone.utc)
        valid = (now - timedelta(days=3)).replace(hour=12, minute=0, second=0, microsecond=0)
        self._collect("visitor", "page_view", valid.isoformat(timespec="seconds").removesuffix("+00:00"), "google")
        future_ms = int((now + timedelta(days=365)).timestamp() * 1000)
        with closing(store.connect(self.db_path)) as conn:
            store.insert_events(conn, [{"client_id": "legacy", "event_name": "page_view", "event_ts": future_ms}])
            crawler_logs.import_lines(conn, io.StringIO(json.dumps({
                "id": "future-crawler", "timestamp": future_ms, "user_agent": "Googlebot/2.1", "path": "/",
            })))
            session_store.rebuild_sessions(conn)
            session_store.refresh_rollups(conn)

        for endpoint, metric in (("/api/growth/overview", "pv"), ("/api/growth", "sessions"), ("/api/overview", "pv")):
            with self.subTest(endpoint=endpoint):
                result = self._request(endpoint)[1]
                self.assertEqual(result["range"]["to"], valid.date().isoformat())
                self.assertEqual(result["kpis"][metric], 1)
        cohorts = self._request("/api/retention")[1]["cohorts"]
        self.assertEqual(len(cohorts), 1)
        self.assertEqual(cohorts[0]["values"], [100])

    def test_one_database_only_collects_for_its_bound_site(self):
        self.assertEqual(self._request("/g/collect", {"cid": "first", "tid": "site-a"})[0], 204)
        for tid in ({"tid": "site-b"}, {}):
            with self.subTest(tid=tid):
                with self.assertRaises(HTTPError) as caught:
                    self._request("/g/collect", {"cid": "wrong-site", **tid})
                self.assertEqual(caught.exception.code, 409)
                caught.exception.close()
        self.assertEqual(self._request("/g/collect", {"cid": "second", "tid": "site-a"})[0], 204)
        status = self._request("/api/status")[1]
        self.assertEqual((status["site"], status["live"]), ("site-a", 2))
        ingestion = self._request("/api/quality")[1]["ingestion"]
        self.assertEqual((ingestion["received"], ingestion["rejected"], ingestion["conservation_ok"]), (4, 2, True))

    def test_configured_site_binding_survives_server_restart_and_detects_conflict(self):
        api, demo = create_servers(self.db_path, port=0, demo_port=0, site="configured")
        api.server_close()
        demo.server_close()
        with self.assertRaises(ValueError):
            create_servers(self.db_path, port=0, demo_port=0, site="other")
        with self.assertRaises(HTTPError) as caught:
            self._request("/g/collect", {"cid": "wrong-first", "tid": "other"})
        self.assertEqual(caught.exception.code, 409)
        caught.exception.close()
        self.assertEqual(self._request("/api/status")[1]["live"], 0)

    def test_old_database_requires_explicit_binding_and_keeps_demo_inactive(self):
        legacy_db = self.db_path.with_name("legacy.db")
        with closing(sqlite3.connect(legacy_db)) as conn, conn:
            conn.execute("""CREATE TABLE events (
                id INTEGER PRIMARY KEY AUTOINCREMENT, received_at TEXT NOT NULL,
                source_type TEXT NOT NULL DEFAULT 'live', event_name TEXT NOT NULL,
                client_id TEXT NOT NULL, session_id TEXT, event_ts INTEGER NOT NULL,
                page_path TEXT, page_title TEXT, referrer TEXT, source TEXT, medium TEXT,
                campaign TEXT, landing_page TEXT, device TEXT, browser TEXT, os TEXT, region TEXT,
                engagement_time_msec INTEGER NOT NULL DEFAULT 0, params TEXT, event_id TEXT, user_agent TEXT
            )""")
            conn.execute("INSERT INTO events (received_at, event_name, client_id, event_ts) VALUES (?, ?, ?, ?)",
                         ("2026-01-01T00:00:00Z", "page_view", "legacy-visitor", 1767225600000))

        with self.assertRaisesRegex(ValueError, "--site"):
            api, demo = create_servers(legacy_db, port=0, demo_port=0)
            api.server_close()
            demo.server_close()

        api, demo = create_servers(legacy_db, port=0, demo_port=0, site="production")
        for server in (api, demo):
            self.addCleanup(server.server_close)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            self.addCleanup(server.shutdown)
        self.base = f"http://127.0.0.1:{api.server_port}"
        demo_base = f"http://127.0.0.1:{demo.server_port}"
        with urlopen(demo_base + "/config.js", timeout=10) as response:
            self.assertNotIn(b"/g/collect", response.read())
        with urlopen(demo_base + "/lens.js", timeout=10) as response:
            self.assertNotIn(b"sendBeacon", response.read())
        self.assertEqual(self._request("/g/collect", {"cid": "production-visitor", "tid": "production"})[0], 204)
        status = self._request("/api/status")[1]
        self.assertEqual((status["site"], status["live"]), ("production", 2))

    def test_demo_cannot_implicitly_bind_an_unconfigured_database(self):
        with self.assertRaises(HTTPError) as caught:
            self._request("/g/collect", {"cid": "demo-visitor", "tid": "WL-DEMO"})
        with caught.exception as response:
            self.assertEqual(response.code, 409)
        status = self._request("/api/status")[1]
        self.assertEqual((status["site"], status["live"]), (None, 0))

    def test_concurrent_site_claims_cannot_share_one_database(self):
        sites = ("site-a", "site-b")
        ready = threading.Barrier(len(sites))

        def send(site):
            ready.wait(timeout=5)
            try:
                return self._request("/g/collect", {"cid": site, "tid": site})[0]
            except HTTPError as exc:
                with exc:
                    return exc.code

        with ThreadPoolExecutor(max_workers=len(sites)) as pool:
            codes = list(pool.map(send, sites))
        self.assertCountEqual(codes, [204, 409])
        status = self._request("/api/status")[1]
        self.assertEqual((status["site"], status["live"]), (sites[codes.index(204)], 1))

    def test_country_is_unknown_without_trust_and_uses_trusted_edge_country(self):
        status, _ = self._request("/g/collect", {"cid": "untrusted"}, edge_country="US")
        self.assertEqual(status, 204)
        self.api.RequestHandlerClass.trust_edge_country = True
        status, _ = self._request("/g/collect", {"cid": "traveler", "ep.region": "CN"}, edge_country="US")
        self.assertEqual(status, 204)
        result = self._request("/api/growth?source_type=live")[1]
        self.assertEqual({row["country"]: row["sessions"] for row in result["countries"]}, {"": 1, "US": 1})


class StartupTimezoneTest(unittest.TestCase):
    def _without_timezone_data(self, command):
        root = Path(__file__).resolve().parents[1]
        bootstrap = "import sys\nfrom zoneinfo import reset_tzpath\nreset_tzpath(())\nsys.path.insert(0, '.')\n"
        return subprocess.run([sys.executable, "-I", "-S", "-X", "utf8", "-c", bootstrap + command],
                              cwd=root, capture_output=True, encoding="utf-8", timeout=10)

    def test_default_utc_serves_reports_without_a_timezone_database(self):
        result = self._without_timezone_data("""
import json
from threading import Thread
from urllib.request import urlopen
from collector.server import create_servers

api, demo = create_servers(':memory:', port=0, demo_port=0)
Thread(target=api.handle_request, daemon=True).start()
try:
    with urlopen(f'http://127.0.0.1:{api.server_port}/api/growth/overview?from=2025-12-01&to=2025-12-01', timeout=5) as response:
        print(json.dumps(json.load(response)))
finally:
    api.server_close()
    demo.server_close()
""")
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["timezone"], "UTC")
        self.assertEqual(report["range"], {"from": "2025-12-01", "to": "2025-12-01"})

    def test_named_timezone_without_data_has_an_actionable_cli_error(self):
        result = self._without_timezone_data("""
import runpy
sys.argv = ['scripts/run.py', 'serve', '--db', ':memory:', '--port', '0', '--demo-port', '0', '--tz', 'Asia/Shanghai']
runpy.run_path(sys.argv[0], run_name='__main__')
""")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Asia/Shanghai", result.stderr)
        self.assertIn("python -m pip install tzdata", result.stderr)
        self.assertNotIn("Traceback", result.stderr)


class IntegrationGuideTest(unittest.TestCase):
    def test_agent_prompt_leaves_country_unset_until_it_has_a_reliable_source(self):
        guide = Path(__file__).resolve().parents[1] / "docs" / "agent-install-prompt.md"
        prompt = guide.read_text(encoding="utf-8").split("## 提示词 2", 1)[1].split("## 占位符", 1)[0]
        self.assertNotRegex(prompt, r"\bregion\s*:\s*['\"]CN['\"]")
        self.assertIn("--trust-edge-country", prompt)
        self.assertIn("未知", prompt)
