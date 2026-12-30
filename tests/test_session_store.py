import unittest
from datetime import datetime, timezone

from collector import store
from analytics import metrics, session_store
from analytics.sessions import SESSION_TIMEOUT_MS

BASE = int(datetime(2026, 1, 5, tzinfo=timezone.utc).timestamp() * 1000)
DAY = 86400000


def ev(client, ts, name="page_view", sid="s1", source="google", medium="organic",
       campaign="", page="/", landing="/", device="desktop", region="CN",
       engagement=0, params=None, event_id=None, user_agent=None, source_type="live"):
    return {
        "source_type": source_type, "event_name": name, "client_id": client,
        "session_id": sid, "event_ts": ts, "page_path": page, "page_title": page,
        "referrer": "", "source": source, "medium": medium, "campaign": campaign,
        "landing_page": landing, "device": device, "browser": "Chrome", "os": "Windows",
        "region": region, "engagement_time_msec": engagement, "params": params or {},
        "event_id": event_id, "user_agent": user_agent,
    }


class SessionStoreTest(unittest.TestCase):
    def setUp(self):
        self.conn = store.connect(":memory:")
        store.init_db(self.conn)

    def tearDown(self):
        self.conn.close()

    def sessions(self):
        return [dict(r) for r in self.conn.execute("SELECT * FROM sessions ORDER BY client_id, start_ts").fetchall()]

    def test_rebuild_sessions_rules_and_aggregates(self):
        events = [
            # c1 session 1: 2 page views, converted, spans source change at ts+1000 -> two sessions
            ev("c1", BASE + 1000, page="/", landing="/"),
            ev("c1", BASE + 2000, name="signup", page="/signup-success"),
            # c1 returns after 31 minutes -> new session
            ev("c1", BASE + 2000 + SESSION_TIMEOUT_MS + 1000, page="/pricing", sid="s2"),
            # c2: single engaged session (>=10s)
            ev("c2", BASE + 3000, page="/", engagement=12000),
            # c3: 1 page view, not engaged
            ev("c3", BASE + 4000, page="/blog"),
        ]
        store.insert_events(self.conn, events)
        self.assertEqual(session_store.rebuild_sessions(self.conn), 4)
        rows = self.sessions()
        self.assertEqual(len(rows), 4)
        c1 = [r for r in rows if r["client_id"] == "c1"]
        self.assertEqual(len(c1), 2)
        self.assertEqual(c1[0]["start_ts"], BASE + 1000)
        self.assertEqual(c1[0]["end_ts"], BASE + 2000)
        self.assertEqual(c1[0]["page_views"], 1)
        self.assertEqual(c1[0]["conversions"], 1)
        self.assertEqual(c1[0]["engaged"], 1)
        self.assertEqual(c1[1]["start_ts"], BASE + 2000 + SESSION_TIMEOUT_MS + 1000)
        self.assertEqual(c1[1]["conversions"], 0)
        self.assertEqual(c1[1]["engaged"], 0)
        c2 = [r for r in rows if r["client_id"] == "c2"][0]
        self.assertEqual(c2["engagement_ms"], 12000)
        self.assertEqual(c2["engaged"], 1)
        c3 = [r for r in rows if r["client_id"] == "c3"][0]
        self.assertEqual(c3["engaged"], 0)
        self.assertEqual(c3["landing_page"], "/")

    def test_late_and_out_of_order_events_rebuild_client(self):
        later = BASE + 5000
        earlier = BASE + 1000
        store.insert_events(self.conn, [ev("c1", later, page="/pricing", sid="s-late")])
        session_store.rebuild_sessions(self.conn)
        self.assertEqual(self.sessions()[0]["start_ts"], later)
        # Earlier event arrives late with a different raw sid: it is still the same authoritative session
        store.insert_event(self.conn, ev("c1", earlier, page="/", sid="s-early", source="google"))
        session_store.rebuild_sessions(self.conn, "c1")
        rows = self.sessions()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["start_ts"], earlier)
        self.assertEqual(rows[0]["end_ts"], later)
        self.assertEqual(rows[0]["sid_mismatch"], 1)
        # A late event far in the future (>30 min after) becomes its own session
        store.insert_event(self.conn, ev("c1", later + SESSION_TIMEOUT_MS + 1000, page="/", sid="s-late2"))
        session_store.rebuild_sessions(self.conn, "c1")
        self.assertEqual(len(self.sessions()), 2)

    def test_source_change_splits_while_same_raw_sid_flags_mismatch(self):
        store.insert_events(self.conn, [
            ev("c1", BASE + 1000, sid="one", source="google", medium="organic"),
            ev("c1", BASE + 2000, sid="one", source="xiaohongshu", medium="social"),
        ])
        session_store.rebuild_sessions(self.conn)
        rows = self.sessions()
        self.assertEqual(len(rows), 2)
        self.assertEqual({r["source"] for r in rows}, {"google", "xiaohongshu"})
        self.assertTrue(all(r["sid_mismatch"] == 1 for r in rows))

    def test_bot_flag(self):
        store.insert_events(self.conn, [
            ev("c1", BASE + 1000, user_agent="Mozilla/5.0 (compatible; ExampleBot/1.0)"),
            ev("c2", BASE + 1000, user_agent="Mozilla/5.0 (Windows NT 10.0) Chrome/120.0"),
        ])
        session_store.rebuild_sessions(self.conn)
        by = {r["client_id"]: r for r in self.sessions()}
        self.assertEqual(by["c1"]["bot_suspect"], 1)
        self.assertEqual(by["c2"]["bot_suspect"], 0)
        self.assertTrue(session_store.is_bot_ua("curl/8.0"))
        self.assertFalse(session_store.is_bot_ua("Mozilla/5.0"))

    def test_rollups_match_naive_counts(self):
        events = [
            ev("c1", BASE + 1000, page="/", sid="s1"),
            ev("c1", BASE + 2000, page="/pricing", sid="s1"),
            ev("c2", BASE + 3000, page="/", sid="s1", source="xiaohongshu", medium="social"),
            ev("c2", BASE + 4000, name="signup", sid="s1", source="xiaohongshu", medium="social"),
            ev("c1", BASE + DAY + 1000, page="/", sid="s3", source="(direct)", medium="(none)"),
            ev("c3", BASE + DAY + 2000, name="purchase", sid="s1", source="email", medium="email"),
        ]
        store.insert_events(self.conn, events)
        session_store.rebuild_sessions(self.conn)
        session_store.refresh_rollups(self.conn, "UTC")
        rows = {r["date"]: dict(r) for r in self.conn.execute("SELECT * FROM daily_rollups").fetchall()}
        d0, d1 = "2026-01-05", "2026-01-06"
        self.assertEqual(rows[d0]["pv"], 3)
        self.assertEqual(rows[d0]["uv"], 2)
        self.assertEqual(rows[d0]["sessions"], 2)
        self.assertEqual(rows[d0]["conversion_events"], 1)
        self.assertEqual(rows[d0]["conversion_sessions"], 1)
        self.assertEqual(rows[d0]["engaged_sessions"], 2)
        self.assertEqual(rows[d1]["pv"], 1)
        self.assertEqual(rows[d1]["uv"], 2)
        self.assertEqual(rows[d1]["sessions"], 2)
        self.assertEqual(rows[d1]["conversion_events"], 1)

    def test_rollup_partial_refresh_updates_single_date(self):
        store.insert_events(self.conn, [
            ev("c1", BASE + 1000, page="/", sid="s1"),
            ev("c2", BASE + DAY + 1000, page="/", sid="s1"),
        ])
        session_store.rebuild_sessions(self.conn)
        session_store.refresh_rollups(self.conn, "UTC")
        # Add a late event on day 0; refresh only day 0
        store.insert_event(self.conn, ev("c3", BASE + 2000, page="/", sid="s1"))
        session_store.rebuild_sessions(self.conn, "c3")
        session_store.refresh_rollups(self.conn, "UTC", dates={"2026-01-05"})
        rows = {r["date"]: dict(r) for r in self.conn.execute("SELECT * FROM daily_rollups").fetchall()}
        self.assertEqual(rows["2026-01-05"]["pv"], 2)
        self.assertEqual(rows["2026-01-06"]["pv"], 1)

    def test_timezone_bucketing_and_rollup_rebuild_on_tz_switch(self):
        # 2026-01-05T17:00:00Z == 2026-01-06 01:00 Asia/Shanghai
        ts = int(datetime(2026, 1, 5, 17, tzinfo=timezone.utc).timestamp() * 1000)
        store.insert_events(self.conn, [ev("c1", ts, page="/", sid="s1")])
        session_store.ensure_rollups(self.conn, "Asia/Shanghai")
        dates = [r["date"] for r in self.conn.execute("SELECT date FROM daily_rollups").fetchall()]
        self.assertEqual(dates, ["2026-01-06"])
        ov_sh = metrics.overview(self.conn, "2026-01-06", "2026-01-06", tz_name="Asia/Shanghai")
        self.assertEqual(ov_sh["kpis"]["pv"], 1)
        self.assertEqual(ov_sh["timezone"], "Asia/Shanghai")
        ov_utc = metrics.overview(self.conn, "2026-01-05", "2026-01-05", tz_name="UTC")
        self.assertEqual(ov_utc["kpis"]["pv"], 1)
        self.assertEqual(len(ov_utc["trend"]), 1)

    def test_attach_session_ids_uses_authoritative_sessions(self):
        store.insert_events(self.conn, [
            ev("c1", BASE + 1000, sid="raw-a", page="/"),
            ev("c1", BASE + 2000, sid="raw-b", page="/pricing"),
        ])
        session_store.rebuild_sessions(self.conn)
        rows = [dict(r) for r in self.conn.execute("SELECT * FROM events ORDER BY event_ts").fetchall()]
        attached = session_store.attach_session_ids(self.conn, rows)
        self.assertEqual(len({e["session_id"] for e in attached}), 1)
        self.assertTrue(attached[0]["session_id"].startswith("c1:"))

    def test_ensure_rollups_self_heals_after_direct_insert(self):
        store.insert_events(self.conn, [ev("c1", BASE + 1000, page="/", sid="s1")])
        session_store.ensure_rollups(self.conn, "UTC")
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM sessions").fetchone()[0], 1)
        row = self.conn.execute("SELECT pv FROM daily_rollups WHERE date = '2026-01-05'").fetchone()
        self.assertEqual(row["pv"], 1)
