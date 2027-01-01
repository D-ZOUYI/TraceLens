"""Data-quality report: ingestion conservation, missing fields, skew, bots, session mismatch."""
from datetime import datetime, timezone

from . import metrics, session_store
from collector.collect import MAX_CLOCK_SKEW_MS


def _parse_iso(ts):
    if not ts:
        return None
    try:
        return int(datetime.strptime(ts, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp() * 1000)
    except ValueError:
        return None


def _percentile(values, p):
    if not values:
        return 0
    ordered = sorted(values)
    k = min(len(ordered) - 1, max(0, int(round((len(ordered) - 1) * p))))
    return ordered[k]


def quality_report(conn, from_date=None, to_date=None, tz_name="UTC", *, days=14, source_type="all"):
    from collector import store
    session_store.ensure_rollups(conn, tz_name)
    from_date, to_date, start, end = metrics.resolve_range(conn, from_date, to_date, default_days=days,
                                                          tz_name=tz_name, source_type=source_type, include_crawlers=True)
    live = conn.execute(
        "SELECT COALESCE(client_event_ts, event_ts) AS client_ts, received_at, "
        "session_id, source, page_path, device, region, user_agent "
        "FROM events WHERE source_type = 'live' AND event_ts BETWEEN ? AND ?", (start, end)
    ).fetchall()
    total = len(live)
    missing_sid = sum(1 for r in live if not r["session_id"])
    missing_param = sum(
        1 for r in live
        if not (r["source"] or "") or not (r["page_path"] or "") or not (r["device"] or "") or not (r["region"] or "")
    )
    bots = sum(1 for r in live if session_store.is_bot_ua(r["user_agent"]))
    skews = []
    for r in live:
        received = _parse_iso(r["received_at"])
        if received is not None:
            skews.append(received - r["client_ts"])
    skewed = [s for s in skews if abs(s) > MAX_CLOCK_SKEW_MS]
    sess_total = conn.execute(
        "SELECT COUNT(*) FROM sessions WHERE start_ts BETWEEN ? AND ?", (start, end)).fetchone()[0]
    sess_mismatch = conn.execute(
        "SELECT COUNT(*) FROM sessions WHERE start_ts BETWEEN ? AND ? AND sid_mismatch = 1", (start, end)).fetchone()[0]
    counters = store.get_counters(conn)
    received = counters.get("received", 0)
    inserted = counters.get("inserted", 0)
    duplicates = counters.get("duplicate", 0)
    rejected = counters.get("rejected", 0)
    return {
        "range": {"from": from_date, "to": to_date},
        "timezone": tz_name,
        "ingestion": {
            "received": received, "inserted": inserted, "duplicates": duplicates, "rejected": rejected,
            "conservation_ok": received == inserted + duplicates + rejected,
        },
        "events": {
            "live_in_range": total,
            "missing_sid_rate": round(missing_sid / total * 100, 2) if total else 0.0,
            "missing_param_rate": round(missing_param / total * 100, 2) if total else 0.0,
            "bot_suspect_rate": round(bots / total * 100, 2) if total else 0.0,
        },
        "clock_skew": {
            "p50_ms": _percentile(skews, 0.5),
            "p95_ms": _percentile(skews, 0.95),
            "gt_5min_rate": round(len(skewed) / len(skews) * 100, 2) if skews else 0.0,
            "samples": len(skews),
        },
        "sessions": {
            "total": sess_total,
            "sid_mismatch": sess_mismatch,
            "sid_mismatch_rate": round(sess_mismatch / sess_total * 100, 2) if sess_total else 0.0,
        },
    }
