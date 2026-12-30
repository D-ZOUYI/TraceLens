#!/usr/bin/env python3
"""Benchmark TraceLens aggregation queries on synthetic 52-week data (112k+ events)."""
import argparse
import os
import sys
import tempfile
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from analytics import attribution, metrics, quality, session_store
from collector import store
from collector.server import ApiHandler
from simulator.generate import generate_events


def bench(label, fn, reps=3):
    times = []
    for _ in range(reps):
        t0 = time.perf_counter()
        fn()
        times.append((time.perf_counter() - t0) * 1000)
    times.sort()
    print(f"| {label} | {times[len(times) // 2]:.1f} | {times[-1]:.1f} |")
    return times[len(times) // 2]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--weeks", type=int, default=52)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--end-date", default="2026-12-29")
    args = parser.parse_args()

    events = generate_events(weeks=args.weeks, seed=args.seed, end_date=args.end_date)
    tmp = tempfile.TemporaryDirectory()
    db_path = os.path.join(tmp.name, "bench.db")
    conn = store.connect(db_path)
    store.init_db(conn)
    t0 = time.perf_counter()
    store.insert_events(conn, events)
    insert_ms = (time.perf_counter() - t0) * 1000
    t0 = time.perf_counter()
    nsess = session_store.rebuild_sessions(conn)
    rebuild_ms = (time.perf_counter() - t0) * 1000
    t0 = time.perf_counter()
    ndays = session_store.refresh_rollups(conn, "UTC")
    rollup_ms = (time.perf_counter() - t0) * 1000
    first = min(e["event_ts"] for e in events)
    last = max(e["event_ts"] for e in events)
    from analytics.metrics import ms_to_date
    frm, to = ms_to_date(first), ms_to_date(last)
    bounds = metrics.resolve_range(conn, frm, to)

    def attr():
        ev = ApiHandler._attribution_events(conn)
        return attribution.compute_attribution(ev, "signup", from_ms=bounds[2], to_ms=bounds[3])

    print(f"events={len(events)} sessions={nsess} days={ndays} range={frm}..{to}")
    print(f"writes: insert={insert_ms:.0f}ms rebuild_sessions={rebuild_ms:.0f}ms refresh_rollups={rollup_ms:.0f}ms")
    print("| query | median ms | max ms |")
    print("| --- | --- | --- |")
    bench("overview (14d)", lambda: metrics.overview(conn))
    bench("overview (full range)", lambda: metrics.overview(conn, frm, to))
    bench("acquisition (full range)", lambda: metrics.acquisition(conn, frm, to))
    bench("behavior (14d)", lambda: metrics.behavior(conn))
    bench("behavior (full range)", lambda: metrics.behavior(conn, frm, to))
    bench("retention", lambda: metrics.retention(conn))
    bench("realtime", lambda: metrics.realtime(conn))
    bench("status", lambda: metrics.status(conn))
    bench("quality", lambda: quality.quality_report(conn, frm, to))
    bench("attribution (full range)", attr)
    conn.close()
    tmp.cleanup()


if __name__ == "__main__":
    main()
