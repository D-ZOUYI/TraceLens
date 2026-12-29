import unittest
from collections.abc import Mapping

from analytics.attribution import (
    channel_of,
    compute_attribution,
    explain_channel,
    model_weights,
    DIRECT,
)

DAY = 86400000


class FrozenEvent(Mapping):
    """Read-only mapping event, standing in for sqlite3.Row-like inputs."""

    def __init__(self, data):
        self._data = dict(data)

    def __getitem__(self, key):
        return self._data[key]

    def __iter__(self):
        return iter(self._data)

    def __len__(self):
        return len(self._data)


def make_events(client, touches, conv_ts, conv_event="signup", conv_source=None):
    """touches: list of (ts, source); one session per touch, last session holds conversion."""
    events = []
    for i, (ts, src) in enumerate(touches):
        events.append({
            "client_id": client, "event_ts": ts, "event_name": "page_view",
            "session_id": f"{client}-s{i}", "source": src, "medium": "(none)",
            "campaign": "", "page_path": "/", "params": "{}",
        })
    last_src = conv_source or touches[-1][1]
    events.append({
        "client_id": client, "event_ts": conv_ts, "event_name": conv_event,
        "session_id": f"{client}-s{len(touches) - 1}", "source": last_src,
        "medium": "(none)", "campaign": "", "page_path": "/signup-success", "params": "{}",
    })
    return events


def sample_events():
    events = []
    # A: xiaohongshu -> google -> direct, converts on direct at day 10
    events += make_events("A", [(0, "xiaohongshu"), (3 * DAY, "google"), (10 * DAY, "(direct)")], 10 * DAY)
    # B: google -> direct, converts at day 21
    events += make_events("B", [(20 * DAY, "google"), (21 * DAY, "(direct)")], 21 * DAY)
    # C: direct only, converts at day 30
    events += make_events("C", [(30 * DAY, "(direct)")], 30 * DAY)
    return events


class AttributionTest(unittest.TestCase):
    def setUp(self):
        self.result = compute_attribution(sample_events(), conversion_event="signup", half_life_days=7)
        self.by_channel = {c["channel"]: c for c in self.result["channels"]}

    def test_channel_normalization(self):
        self.assertEqual(channel_of("(direct)"), DIRECT)
        self.assertEqual(channel_of(""), DIRECT)
        self.assertEqual(channel_of("xiaohongshu"), "xiaohongshu")

    def test_conversion_count(self):
        self.assertEqual(self.result["conversions"], 3)

    def test_last_click(self):
        lc = self.by_channel[DIRECT]["credit"]["last_click"]
        self.assertAlmostEqual(lc, 3.0, places=6)
        self.assertAlmostEqual(self.by_channel["xiaohongshu"]["credit"]["last_click"], 0.0, places=6)

    def test_first_click(self):
        self.assertAlmostEqual(self.by_channel["xiaohongshu"]["credit"]["first_click"], 1.0, places=6)
        self.assertAlmostEqual(self.by_channel["google"]["credit"]["first_click"], 1.0, places=6)
        self.assertAlmostEqual(self.by_channel[DIRECT]["credit"]["first_click"], 1.0, places=6)

    def test_linear(self):
        self.assertAlmostEqual(self.by_channel["xiaohongshu"]["credit"]["linear"], 1 / 3, places=4)
        self.assertAlmostEqual(self.by_channel["google"]["credit"]["linear"], 1 / 3 + 0.5, places=4)
        self.assertAlmostEqual(self.by_channel[DIRECT]["credit"]["linear"], 1 / 3 + 0.5 + 1, places=4)

    def test_time_decay(self):
        # A: ages 10d, 7d, 0d -> weights 2^(-10/7), 0.5, 1
        w = 2 ** (-10 / 7)
        total = w + 0.5 + 1
        # B: ages 1d, 0d -> weights 2^(-1/7), 1
        wb = 2 ** (-1 / 7)
        tb = wb + 1
        expected_xhs = (w / total) / 3 * 100
        expected_google = (0.5 / total + wb / tb) / 3 * 100
        expected_direct = (1 / total + 1 / tb + 1) / 3 * 100
        self.assertAlmostEqual(self.by_channel["xiaohongshu"]["share"]["time_decay"], expected_xhs, delta=0.11)
        self.assertAlmostEqual(self.by_channel["google"]["share"]["time_decay"], expected_google, delta=0.11)
        self.assertAlmostEqual(self.by_channel[DIRECT]["share"]["time_decay"], expected_direct, delta=0.11)

    def test_explain_underestimate(self):
        self.assertEqual(self.by_channel["xiaohongshu"]["explain"]["tag"], "last_click_underestimate")
        self.assertIn("First-Click", self.by_channel["xiaohongshu"]["explain"]["text"])

    def test_explain_overestimate(self):
        self.assertEqual(self.by_channel[DIRECT]["explain"]["tag"], "last_click_overestimate")
        self.assertIn("Last-Click", self.by_channel[DIRECT]["explain"]["text"])

    def test_explanations_sorted_and_non_empty(self):
        tags = [e["tag"] for e in self.result["explanations"]]
        self.assertTrue(any(t != "stable" for t in tags))
        spreads = [c["spread_pp"] for c in self.result["channels"]]
        self.assertEqual(spreads, sorted(spreads, reverse=True))

    def test_exclude_direct(self):
        res = compute_attribution(sample_events(), conversion_event="signup", include_direct=False)
        by = {c["channel"]: c for c in res["channels"]}
        # A last -> google, B last -> google, C falls back to Direct
        self.assertAlmostEqual(by["google"]["credit"]["last_click"], 2.0, places=6)
        self.assertAlmostEqual(by[DIRECT]["credit"]["last_click"], 1.0, places=6)
        self.assertAlmostEqual(by["xiaohongshu"]["credit"]["first_click"], 1.0, places=6)

    def test_no_conversions(self):
        events = make_events("A", [(0, "google")], 10 * DAY, conv_event="purchase")
        res = compute_attribution(events, conversion_event="signup")
        self.assertEqual(res["conversions"], 0)
        self.assertEqual(res["channels"], [])
        self.assertEqual(res["explanations"], [])

    def test_conversion_window_filter(self):
        res = compute_attribution(sample_events(), conversion_event="signup",
                                  from_ms=15 * DAY, to_ms=25 * DAY)
        self.assertEqual(res["conversions"], 1)

    def test_window_30_days_limits_touches(self):
        events = make_events("Z", [(0, "xiaohongshu"), (40 * DAY, "(direct)")], 40 * DAY)
        from analytics.attribution import build_conversion_paths
        paths = build_conversion_paths(events, conversion_event="signup")
        self.assertEqual(len(paths), 1)
        self.assertEqual([t["channel"] for t in paths[0]["touches"]], [DIRECT])

    def test_explain_stable_manual(self):
        share = {"last_click": 20.0, "first_click": 21.0, "linear": 20.5, "time_decay": 20.8}
        pos = {"first": 0.3, "middle": 0.3, "last": 0.4}
        out = explain_channel("email", share, pos, 1.0)
        self.assertEqual(out["tag"], "stable")
        self.assertIn("归因较稳定", out["text"])

    def test_model_weights_unknown_raises(self):
        path = {"conversion_ts": 1000, "eligible": [{"ts": 0, "channel": "google"}]}
        with self.assertRaises(ValueError):
            model_weights(path, "nope")

    # --- positions use eligible touches -------------------------------------

    def test_exclude_direct_positions_use_eligible(self):
        # [Direct, xiaohongshu, google] with include_direct=False:
        # xiaohongshu is the FIRST eligible touch, not a middle touch.
        events = make_events("A", [(0, "(direct)"), (DAY, "xiaohongshu"), (2 * DAY, "google")], 2 * DAY)
        res = compute_attribution(events, conversion_event="signup", include_direct=False)
        by = {c["channel"]: c for c in res["channels"]}
        self.assertNotIn(DIRECT, by)
        xhs = by["xiaohongshu"]
        self.assertEqual(xhs["position"]["first"], 1.0)
        self.assertEqual(xhs["position"]["middle"], 0.0)
        self.assertEqual(xhs["explain"]["tag"], "last_click_underestimate")
        self.assertIn("触达次数", xhs["explain"]["text"])
        google = by["google"]
        self.assertEqual(google["position"]["last"], 1.0)
        self.assertEqual(google["position"]["first"], 0.0)
        self.assertEqual(google["explain"]["tag"], "last_click_overestimate")
        # Contrast: with Direct included, xiaohongshu really is a middle touch → assist.
        res_all = compute_attribution(events, conversion_event="signup")
        by_all = {c["channel"]: c for c in res_all["channels"]}
        self.assertAlmostEqual(by_all["xiaohongshu"]["position"]["middle"], 1.0)
        self.assertEqual(by_all["xiaohongshu"]["explain"]["tag"], "assist")

    def test_samples_positions_totals(self):
        # Sample: A(xhs->google->direct) B(google->direct) C(direct single)
        d = self.by_channel[DIRECT]["position"]
        self.assertEqual(d["occurrences"], 3)
        self.assertEqual(d["total"], 3)
        self.assertAlmostEqual(d["first"], 0.25)  # 1 first / (1 first + 3 last)
        self.assertAlmostEqual(d["last"], 0.75)
        g = self.by_channel["google"]["position"]
        self.assertEqual(g["occurrences"], 2)
        self.assertEqual(g["total"], 2)
        self.assertAlmostEqual(g["first"], 0.5)
        self.assertAlmostEqual(g["middle"], 0.5)
        x = self.by_channel["xiaohongshu"]["position"]
        self.assertEqual(x["occurrences"], 1)
        self.assertEqual(x["total"], 1)
        self.assertEqual(x["first"], 1.0)

    # --- explanations: stable filtering & copy -------------------------------

    def test_stable_with_large_spread_is_not_called_stable(self):
        # [google, email, google]: google has spread 33pp+ but hits no rule.
        events = make_events("P", [(0, "google"), (DAY, "email"), (2 * DAY, "google")], 2 * DAY)
        res = compute_attribution(events, conversion_event="signup")
        by = {c["channel"]: c for c in res["channels"]}
        google = by["google"]
        self.assertEqual(google["explain"]["tag"], "stable")
        self.assertGreaterEqual(google["spread_pp"], 5.0)
        self.assertNotIn("归因较稳定", google["explain"]["text"])
        self.assertIn("未命中低估/高估/助攻位置规则", google["explain"]["text"])
        email = by["email"]
        self.assertEqual(email["explain"]["tag"], "assist")
        # explanations holds only the non-stable explanation (no self-contradicting stable card).
        self.assertEqual([e["channel"] for e in res["explanations"]], ["email"])
        self.assertTrue(all(e["tag"] != "stable" for e in res["explanations"]))
        self.assertEqual(google["position"]["occurrences"], 2)
        self.assertEqual(google["position"]["total"], 2)
        self.assertEqual(email["position"]["middle"], 1.0)
        self.assertEqual(email["position"]["occurrences"], 1)

    def test_assist_text_names_only_highest_model(self):
        # [google, email, email, google]: email is always middle; here Time-Decay beats Linear.
        events = make_events("Q", [(0, "google"), (9 * DAY, "email"), (int(9.9 * DAY), "email"), (10 * DAY, "google")], 10 * DAY)
        res = compute_attribution(events, conversion_event="signup")
        by = {c["channel"]: c for c in res["channels"]}
        email = by["email"]
        self.assertEqual(email["explain"]["tag"], "assist")
        self.assertGreater(email["share"]["time_decay"], email["share"]["linear"])
        text = email["explain"]["text"]
        self.assertIn("Time-Decay", text)
        self.assertNotIn("Linear", text)
        self.assertIn("触达次数", text)
        self.assertEqual(email["position"]["occurrences"], 2)

    def test_linear_assist_text_names_only_linear(self):
        events = make_events("P", [(0, "google"), (DAY, "email"), (2 * DAY, "google")], 2 * DAY)
        res = compute_attribution(events, conversion_event="signup")
        by = {c["channel"]: c for c in res["channels"]}
        text = by["email"]["explain"]["text"]
        self.assertIn("Linear", text)
        self.assertNotIn("Time-Decay", text)
        self.assertNotIn(" / ", text)

    def test_copy_uses_touch_count_and_single_touch_total(self):
        self.assertIn("触达次数", self.by_channel["xiaohongshu"]["explain"]["text"])
        self.assertIn("触达次数", self.by_channel[DIRECT]["explain"]["text"])
        res = compute_attribution(make_events("S", [(0, "google")], DAY), conversion_event="signup")
        c = res["channels"][0]
        self.assertEqual(c["position"]["total"], 1)
        self.assertEqual(c["position"]["occurrences"], 1)
        self.assertAlmostEqual(c["position"]["first"], 0.5)
        self.assertAlmostEqual(c["position"]["last"], 0.5)
        self.assertEqual(c["explain"]["tag"], "stable")
        self.assertIn("归因较稳定", c["explain"]["text"])

    def test_explanations_capped_at_six_and_never_stable(self):
        events = []
        for i in range(8):
            events += make_events(f"K{i}", [(0, "hub"), (DAY, f"c{i}")], DAY)
        res = compute_attribution(events, conversion_event="signup")
        exps = res["explanations"]
        self.assertEqual(len(exps), 6)
        self.assertTrue(all(e["tag"] != "stable" for e in exps))
        self.assertEqual(exps[0]["channel"], "hub")
        self.assertEqual(exps[0]["tag"], "last_click_underestimate")
        spreads = [e["spread_pp"] for e in exps]
        self.assertEqual(spreads, sorted(spreads, reverse=True))
        # Every channel still has an explain entry in `channels`.
        self.assertTrue(all("explain" in c and c["explain"]["text"] for c in res["channels"]))

    # --- window, params, determinism, purity --------------------------------

    def test_window_boundary_exact_30_days(self):
        conv_ts = 40 * DAY
        events = make_events("IN", [(conv_ts - 30 * DAY, "google"), (conv_ts, "(direct)")], conv_ts)
        events += make_events("OUT", [(conv_ts - 30 * DAY - 1, "google"), (conv_ts, "(direct)")], conv_ts)
        from analytics.attribution import build_conversion_paths
        paths = {p["client_id"]: p for p in build_conversion_paths(events, conversion_event="signup")}
        self.assertEqual([t["channel"] for t in paths["IN"]["touches"]], ["google", DIRECT])
        self.assertEqual([t["channel"] for t in paths["OUT"]["touches"]], [DIRECT])

    def test_invalid_half_life_raises(self):
        path = {"conversion_ts": 1000, "eligible": [{"ts": 0, "channel": "google"}]}
        for bad in (float("nan"), float("inf"), float("-inf"), 0, -1, -0.5):
            with self.assertRaises(ValueError, msg=repr(bad)):
                model_weights(path, "time_decay", bad)
            with self.assertRaises(ValueError, msg=repr(bad)):
                model_weights(path, "last_click", bad)
            with self.assertRaises(ValueError, msg=repr(bad)):
                compute_attribution(sample_events(), conversion_event="signup", half_life_days=bad)
        # Even with zero conversions the parameter is validated.
        no_conv = make_events("A", [(0, "google")], DAY, conv_event="purchase")
        with self.assertRaises(ValueError):
            compute_attribution(no_conv, conversion_event="signup", half_life_days=float("nan"))
        # Tiny but valid half-life is clamped, not rejected.
        self.assertEqual(model_weights(path, "time_decay", 1e-9), {"google": 1.0})

    def test_rule_thresholds_use_raw_values(self):
        # Raw gap 4.98pp; 1-dp display is 20.1 - 15.1 = 5.0 but raw < 5 → not underestimate.
        share = {"last_click": 15.08, "first_click": 20.06, "linear": 17.0, "time_decay": 17.0}
        out = explain_channel("x", share, {"first": 0.6, "middle": 0.0, "last": 0.4}, 4.98)
        self.assertEqual(out["tag"], "stable")
        self.assertIn("归因较稳定", out["text"])
        # Exactly 5pp and exactly 50% first touch → underestimate.
        share = {"last_click": 15.0, "first_click": 20.0, "linear": 17.0, "time_decay": 17.0}
        out = explain_channel("x", share, {"first": 0.5, "middle": 0.0, "last": 0.5}, 5.0)
        self.assertEqual(out["tag"], "last_click_underestimate")
        # Just below 50% first touch → rule 1 misses; large spread → non-reassuring stable copy.
        out = explain_channel("x", share, {"first": 0.4999, "middle": 0.0, "last": 0.5001}, 5.0)
        self.assertEqual(out["tag"], "stable")
        self.assertNotIn("归因较稳定", out["text"])
        # Middle boundary 0.4 and assist gap exactly 5pp.
        assist_share = {"last_click": 10.0, "first_click": 10.0, "linear": 15.0, "time_decay": 12.0}
        out = explain_channel("x", assist_share, {"first": 0.3, "middle": 0.4, "last": 0.3}, 5.0)
        self.assertEqual(out["tag"], "assist")
        out = explain_channel("x", assist_share, {"first": 0.3, "middle": 0.3999, "last": 0.3001}, 5.0)
        self.assertEqual(out["tag"], "stable")
        # Assist gap just below 5pp → no assist.
        assist_share_low = {"last_click": 10.0, "first_click": 10.0, "linear": 14.99, "time_decay": 12.0}
        out = explain_channel("x", assist_share_low, {"first": 0.3, "middle": 0.4, "last": 0.3}, 4.99)
        self.assertEqual(out["tag"], "stable")

    def test_tie_break_is_deterministic(self):
        events = make_events("A", [(0, "google")], DAY) + make_events("B", [(0, "email")], DAY)
        r1 = compute_attribution(events, conversion_event="signup")
        r2 = compute_attribution(list(reversed(events)), conversion_event="signup")
        self.assertEqual([c["channel"] for c in r1["channels"]], ["email", "google"])
        self.assertEqual(r1, r2)

    def test_input_events_not_mutated(self):
        events = sample_events()
        snapshot = [dict(e) for e in events]
        compute_attribution(events, conversion_event="signup")
        compute_attribution(events, conversion_event="signup", include_direct=False)
        from analytics.attribution import build_conversion_paths
        build_conversion_paths(events, conversion_event="signup")
        self.assertEqual(events, snapshot)

    def test_accepts_mapping_events(self):
        plain = sample_events()
        mapped = [FrozenEvent(e) for e in plain]
        from analytics.attribution import build_conversion_paths
        self.assertEqual(
            compute_attribution(mapped, conversion_event="signup"),
            compute_attribution(plain, conversion_event="signup"),
        )
        self.assertEqual(
            build_conversion_paths(mapped, conversion_event="signup"),
            build_conversion_paths(plain, conversion_event="signup"),
        )
