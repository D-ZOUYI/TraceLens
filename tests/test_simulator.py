import unittest
from collections import Counter, defaultdict
from datetime import datetime, timezone

from analytics import attribution
from collector import store
from simulator.generate import FIRST_TOUCH_CHANNELS, generate_events

DAY_MS = 86400000


def _session_starts(events):
    """Return {(client_id, session_id): (first_event_ts, source)}."""
    sessions = {}
    for e in events:
        key = (e["client_id"], e["session_id"])
        if key not in sessions or e["event_ts"] < sessions[key][0]:
            sessions[key] = (e["event_ts"], e["source"])
    return sessions


class SimulatorTest(unittest.TestCase):
    def test_deterministic_with_fixed_end_date(self):
        a = generate_events(weeks=2, seed=7, end_date="2026-12-29")
        b = generate_events(weeks=2, seed=7, end_date="2026-12-29")
        self.assertEqual(a, b)
        self.assertGreater(len(a), 500)

    def test_different_seed_differs(self):
        a = generate_events(weeks=1, seed=1, end_date="2026-12-29")
        b = generate_events(weeks=1, seed=2, end_date="2026-12-29")
        self.assertNotEqual(a, b)

    def test_shape_and_channels(self):
        evs = generate_events(weeks=12, seed=42, end_date="2026-12-29")
        self.assertGreater(len(evs), 5000)
        names = {e["event_name"] for e in evs}
        self.assertTrue({"session_start", "page_view", "click", "signup", "purchase"} <= names)
        sources = {e["source"] for e in evs}
        self.assertTrue({"google", "xiaohongshu", "(direct)", "email"} <= sources)
        timestamps = [e["event_ts"] for e in evs]
        self.assertEqual(timestamps, sorted(timestamps))
        for e in evs:
            self.assertEqual(e["source_type"], "simulated")
            self.assertTrue(e["client_id"])
            self.assertTrue(e["session_id"])
            self.assertIn("page_path", e)
            self.assertIn("params", e)

    def test_multi_touch_conversions_drive_explainer(self):
        evs = generate_events(weeks=12, seed=42, end_date="2026-12-29")
        res = attribution.compute_attribution(evs, conversion_event="signup", half_life_days=7)
        self.assertGreater(res["conversions"], 50)
        tags = {c["channel"]: c["explain"]["tag"] for c in res["channels"]}
        self.assertIn("last_click_underestimate", tags.values())
        self.assertIn("last_click_overestimate", tags.values())
        self.assertGreater(len(res["explanations"]), 0)
        # 多触点路径存在：至少有渠道位置统计里中段占比 > 0
        self.assertTrue(any(c["position"]["middle"] > 0 for c in res["channels"]))

    def test_weeks_and_date_bounds(self):
        evs = generate_events(weeks=1, seed=3, end_date="2026-12-29")
        end_ms = int(datetime(2026, 12, 29, tzinfo=timezone.utc).timestamp() * 1000) + DAY_MS
        start_ms = end_ms - 7 * DAY_MS
        self.assertGreaterEqual(min(e["event_ts"] for e in evs), start_ms)
        self.assertLess(max(e["event_ts"] for e in evs), end_ms)

    def test_nonpositive_weeks_returns_empty(self):
        self.assertEqual(generate_events(weeks=0, seed=1, end_date="2026-12-29"), [])
        self.assertEqual(generate_events(weeks=-3, seed=1, end_date="2026-12-29"), [])

    def test_event_keys_match_store_contract(self):
        evs = generate_events(weeks=2, seed=7, end_date="2026-12-29")
        conn = store.connect(":memory:")
        store.init_db(conn)
        columns = {row[1] for row in conn.execute("PRAGMA table_info(events)")}
        expected = columns - {"id", "received_at", "event_id", "user_agent", "client_event_ts"}
        self.assertEqual(len(expected), 18)
        for e in evs:
            self.assertEqual(set(e), expected)
        store.insert_events(conn, evs[:200])
        self.assertEqual(store.count_events(conn, "simulated"), 200)
        conn.close()

    def test_sessions_do_not_cross_utc_day(self):
        for seed in (2, 42):
            evs = generate_events(weeks=12, seed=seed, end_date="2026-12-29")
            spans = {}
            for e in evs:
                key = (e["client_id"], e["session_id"])
                lo, hi = spans.get(key, (e["event_ts"], e["event_ts"]))
                spans[key] = (min(lo, e["event_ts"]), max(hi, e["event_ts"]))
            for key, (lo, hi) in spans.items():
                self.assertEqual(lo // DAY_MS, hi // DAY_MS, f"seed {seed} session {key} crosses UTC day")

    def test_multi_touch_pre_touch_properties(self):
        evs = generate_events(weeks=12, seed=42, end_date="2026-12-29")
        # end_date=2026-12-29、weeks=12 → 窗口起点 2026-10-07 00:00 UTC。
        start_ms = int(datetime(2026, 10, 7, tzinfo=timezone.utc).timestamp() * 1000)
        sessions = _session_starts(evs)
        by_client = defaultdict(list)
        for (cid, sid), (ts, source) in sessions.items():
            by_client[cid].append((sid, ts, source))
        first_touch_names = {c[0] for c in FIRST_TOUCH_CHANNELS}

        fresh = 0
        pre_counts = Counter()
        earliest = Counter()
        for e in evs:
            if e["event_name"] != "signup":
                continue
            cid, sid = e["client_id"], e["session_id"]
            # 新客户：client_id 后缀即创建会话的起点秒；只取转化会话本身创建的客户。
            if not cid.endswith("." + sid):
                continue
            conv_start = sessions[(cid, sid)][0]
            # 转化发生在窗口起点 14 天之后，前置触点不会被窗口起点截断。
            if conv_start - start_ms < 14 * DAY_MS:
                continue
            others = [(ts, source) for s, ts, source in by_client[cid] if s != sid]
            # 同一天的其他会话可能是同客户复用产生的、早于转化会话的正常会话，剔除以免混淆。
            if any(ts // DAY_MS == conv_start // DAY_MS for ts, _ in others):
                continue
            fresh += 1
            pre = [(ts, source) for ts, source in others if ts < conv_start]
            pre_counts[len(pre)] += 1
            self.assertLessEqual(len(pre), 3)
            for ts, _ in pre:
                diff = conv_start - ts
                self.assertGreaterEqual(diff, DAY_MS)
                self.assertLessEqual(diff, 14 * DAY_MS)
            if pre:
                earliest[min(pre)[1]] += 1

        self.assertGreater(fresh, 100)
        with_pre = sum(v for k, v in pre_counts.items() if k > 0)
        self.assertGreater(with_pre, 50)
        # 首触来自 FIRST_TOUCH_CHANNELS 分布，且以 xiaohongshu 为主。
        in_first_touch = sum(v for ch, v in earliest.items() if ch in first_touch_names)
        self.assertGreaterEqual(in_first_touch / with_pre, 0.95)
        self.assertGreater(earliest["xiaohongshu"] / with_pre, 0.5)
        self.assertEqual(earliest.most_common(1)[0][0], "xiaohongshu")


if __name__ == "__main__":
    unittest.main()
