import unittest
from datetime import datetime, timezone

from collector import store
from analytics import metrics

BASE = int(datetime(2026, 1, 5, tzinfo=timezone.utc).timestamp() * 1000)  # Monday
DAY = 86400000


def ev(client, ts, name="page_view", sid="s1", source="google", medium="organic",
       campaign="", page="/", landing="/", device="desktop", region="CN-上海",
       engagement=0, params=None, source_type="live"):
    return {
        "source_type": source_type, "event_name": name, "client_id": client,
        "session_id": sid, "event_ts": ts, "page_path": page, "page_title": page,
        "referrer": "", "source": source, "medium": medium, "campaign": campaign,
        "landing_page": landing, "device": device, "browser": "Chrome", "os": "Windows",
        "region": region, "engagement_time_msec": engagement, "params": params or {},
    }


class MetricsTest(unittest.TestCase):
    def setUp(self):
        self.conn = store.connect(":memory:")
        store.init_db(self.conn)
        events = [
            # Day 0: client c1, session s1 on google
            ev("c1", BASE + 1000, page="/", sid="s1"),
            ev("c1", BASE + 2000, name="click", sid="s1", page="/pricing", params={"link_id": "signup_cta"}),
            ev("c1", BASE + 3000, name="signup", sid="s1", page="/signup-success"),
            # Day 0: client c2, session s1 on xiaohongshu (no conversion)
            ev("c2", BASE + 5000, page="/pricing", sid="s1", source="xiaohongshu", medium="social", landing="/pricing", device="mobile"),
            # Day 7: client c1 returns, new session s2
            ev("c1", BASE + 7 * DAY, page="/", sid="s2", source="(direct)", medium="(none)"),
            # Day 7: client c3, session s1 on email, converts purchase
            ev("c3", BASE + 7 * DAY + 1000, name="purchase", sid="s1", source="email", medium="email", page="/checkout-success", landing="/checkout-success", engagement=12000),
        ]
        store.insert_events(self.conn, events)

    def tearDown(self):
        self.conn.close()

    def test_overview_kpis(self):
        out = metrics.overview(self.conn, "2026-01-05", "2026-01-12")
        k = out["kpis"]
        self.assertEqual(k["pv"], 3)
        self.assertEqual(k["uv"], 3)
        self.assertEqual(k["sessions"], 4)
        self.assertEqual(k["conversions"], 2)
        self.assertEqual(k["conversion_sessions"], 2)
        self.assertAlmostEqual(k["conversion_rate"], 50.0, places=2)
        self.assertEqual(k["engaged_sessions"], 2)  # c1 s1 converts (signup); c3 has engagement+conv
        self.assertEqual(len(out["trend"]), 8)
        self.assertEqual(out["trend"][0]["date"], "2026-01-05")
        self.assertEqual(out["trend"][0]["pv"], 2)
        self.assertEqual(out["trend"][1]["pv"], 0)
        self.assertEqual(out["trend"][7]["pv"], 1)

    def test_empty_session_id_falls_back_to_timestamp(self):
        events = [
            ev("e1", BASE + 1000, sid="", page="/"),
            ev("e1", BASE + 7 * DAY, sid="", page="/"),
        ]
        store.clear_events(self.conn)
        store.insert_events(self.conn, events)
        out = metrics.overview(self.conn, "2026-01-05", "2026-01-12")
        self.assertEqual(out["kpis"]["sessions"], 2)
        self.assertEqual(out["kpis"]["uv"], 1)

    def test_overview_channels_devices_regions(self):
        out = metrics.overview(self.conn, "2026-01-05", "2026-01-12")
        ch = {(c["source"], c["medium"]): c for c in out["channels"]}
        self.assertEqual(ch[("google", "organic")]["sessions"], 1)
        self.assertEqual(ch[("xiaohongshu", "social")]["sessions"], 1)
        self.assertEqual(ch[("(direct)", "(none)")]["sessions"], 1)
        self.assertEqual(ch[("email", "email")]["sessions"], 1)
        dev = {d["device"]: d for d in out["devices"]}
        self.assertEqual(dev["desktop"]["sessions"], 3)
        self.assertEqual(dev["mobile"]["sessions"], 1)

    def test_acquisition(self):
        out = metrics.acquisition(self.conn, "2026-01-05", "2026-01-12")
        landing = {p["landing_page"]: p for p in out["landing_pages"]}
        self.assertEqual(landing["/"]["sessions"], 2)  # c1 s1 and c1 s2
        self.assertEqual(landing["/pricing"]["sessions"], 1)
        self.assertEqual(landing["/pricing"]["conversion_rate"], 0.0)
        self.assertEqual(landing["/"]["conversions"], 1)

    def test_behavior_funnel(self):
        out = metrics.behavior(self.conn, "2026-01-05", "2026-01-11")
        self.assertEqual(len(out["funnel"]), 3)
        self.assertEqual(out["funnel"][0]["count"], 1)  # c2 has /pricing page_view but no click -> only step 0? c1 has no /pricing page_view
        # c1 has click on /pricing and signup, but no page_view /pricing -> funnel starts at step 0 only for c2
        self.assertEqual(out["funnel"][0]["count"], 1)
        self.assertEqual(out["funnel"][1]["count"], 0)

    def test_funnel_complete_path(self):
        events = [
            ev("k1", BASE + 1, page="/pricing", sid="a"),
            ev("k1", BASE + 2, name="click", sid="a", page="/pricing", params={"link_id": "signup_cta"}),
            ev("k1", BASE + 3, name="signup", sid="a", page="/signup-success"),
            ev("k2", BASE + 1, page="/pricing", sid="a"),
        ]
        store.clear_events(self.conn)
        store.insert_events(self.conn, events)
        steps = metrics.funnel(self.conn, None, "2026-01-05", "2026-01-11")["steps"]
        self.assertEqual([s["count"] for s in steps], [2, 1, 1])
        self.assertEqual(steps[1]["rate_from_prev"], 50.0)
        self.assertEqual(steps[2]["rate_from_first"], 50.0)

    def test_funnel_non_dict_params_does_not_crash(self):
        events = [
            ev("m1", BASE + 1, page="/pricing", sid="a"),
            ev("m1", BASE + 2, name="click", sid="a", page="/pricing", params={"link_id": "signup_cta"}),
            ev("m2", BASE + 1, page="/pricing", sid="a"),
            ev("m2", BASE + 2, name="click", sid="a", page="/pricing", params=[1, 2]),
            ev("m3", BASE + 1, page="/pricing", sid="a"),
            ev("m3", BASE + 2, name="click", sid="a", page="/pricing", params="foo"),
        ]
        store.clear_events(self.conn)
        store.insert_events(self.conn, events)
        self.conn.execute("UPDATE events SET params = 'null' WHERE client_id = 'm2' AND event_name = 'click'")
        self.conn.execute("UPDATE events SET params = '5' WHERE client_id = 'm3' AND event_name = 'click'")
        self.conn.commit()
        steps = metrics.funnel(self.conn, None, "2026-01-05", "2026-01-11")["steps"]
        self.assertEqual([s["count"] for s in steps], [3, 1, 0])
        out = metrics.behavior(self.conn, "2026-01-05", "2026-01-11")
        self.assertEqual(out["funnel"][1]["count"], 1)

    def test_realtime(self):
        now = BASE + 60000
        out = metrics.realtime(self.conn, window_min=30, now_ms=now)
        self.assertEqual(out["active_users"], 2)
        self.assertGreater(len(out["events"]), 0)

    def test_retention(self):
        out = metrics.retention(self.conn, weeks=8)
        cohorts = {c["cohort"]: c for c in out["cohorts"]}
        # 2026-01-05 cohort: c1 and c2; c1 returns in week 1 -> 50%
        self.assertEqual(cohorts["2026-01-05"]["size"], 2)
        self.assertEqual(cohorts["2026-01-05"]["values"][0], 100.0)
        self.assertEqual(cohorts["2026-01-05"]["values"][1], 50.0)
        # 2026-01-12 cohort: c3
        self.assertEqual(cohorts["2026-01-12"]["size"], 1)

    def test_raw_events_and_status(self):
        rows = metrics.raw_events(self.conn, limit=2)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["event_name"], "purchase")
        st = metrics.status(self.conn)
        self.assertEqual(st["total"], 6)  # fixture inserts 3 (c1 s1) + 1 (c2) + 1 (c1 s2) + 1 (c3)
        self.assertEqual(st["live"], 6)
        self.assertEqual(st["simulated"], 0)
        self.assertEqual(st["min_date"], "2026-01-05")
        self.assertEqual(st["max_date"], "2026-01-12")

    def test_resolve_range_defaults_to_latest_event(self):
        out = metrics.overview(self.conn)
        self.assertEqual(out["range"]["to"], "2026-01-12")
        self.assertEqual(out["range"]["from"], "2025-12-30")

    def test_empty_db_and_inverted_range_smoke(self):
        store.clear_events(self.conn)
        out = metrics.overview(self.conn, "2026-01-05", "2026-01-12")
        self.assertEqual(out["kpis"]["sessions"], 0)
        self.assertEqual(out["kpis"]["conversion_rate"], 0.0)
        self.assertEqual(len(out["trend"]), 8)
        self.assertEqual(out["channels"], [])
        self.assertEqual(metrics.behavior(self.conn, "2026-01-05", "2026-01-12")["funnel"][0]["count"], 0)
        self.assertEqual(metrics.retention(self.conn)["cohorts"], [])
        self.assertEqual(metrics.status(self.conn)["total"], 0)
        self.assertEqual(metrics.raw_events(self.conn), [])
        inverted = metrics.overview(self.conn, "2026-01-12", "2026-01-05")
        self.assertEqual(inverted["trend"], [])
        self.assertEqual(inverted["kpis"]["pv"], 0)
        self.assertEqual(metrics.acquisition(self.conn, "2026-01-12", "2026-01-05")["channels"], [])
        self.assertEqual(metrics.behavior(self.conn, "2026-01-12", "2026-01-05")["pages"], [])
