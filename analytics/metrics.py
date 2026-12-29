"""Dashboard aggregation queries over the events table."""
import json
import time
from datetime import datetime, timedelta, timezone

from .definitions import CONVERSION_EVENTS, FUNNEL_STEPS

DAY_MS = 86400000
CONV_SQL = "(" + ",".join(f"'{e}'" for e in CONVERSION_EVENTS) + ")"
SESSION_KEY_SQL = "client_id || '|' || COALESCE(NULLIF(session_id, ''), CAST(event_ts / 1000 AS TEXT))"


def _parse_date(s):
    return datetime.strptime(s, "%Y-%m-%d").replace(tzinfo=timezone.utc)


def date_to_ms(s):
    return int(_parse_date(s).timestamp() * 1000)


def ms_to_date(ms):
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).strftime("%Y-%m-%d")


def date_series(from_date, to_date):
    start = _parse_date(from_date)
    end = _parse_date(to_date)
    out = []
    d = start
    while d <= end:
        out.append(d.strftime("%Y-%m-%d"))
        d += timedelta(days=1)
    return out


def resolve_range(conn, from_date=None, to_date=None, default_days=14):
    row = conn.execute("SELECT MAX(event_ts) AS max_ts FROM events").fetchone()
    if row["max_ts"] is None:
        max_date = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    else:
        max_date = ms_to_date(row["max_ts"])
    to_date = to_date or max_date
    if not from_date:
        from_date = (datetime.strptime(to_date, "%Y-%m-%d") - timedelta(days=default_days - 1)).strftime("%Y-%m-%d")
    return from_date, to_date, date_to_ms(from_date), date_to_ms(to_date) + DAY_MS - 1


def _scalar(conn, sql, params=()):
    return conn.execute(sql, params).fetchone()[0]


def overview(conn, from_date=None, to_date=None):
    from_date, to_date, start, end = resolve_range(conn, from_date, to_date)
    p = (start, end)
    pv = _scalar(conn, "SELECT COUNT(*) FROM events WHERE event_name = 'page_view' AND event_ts BETWEEN ? AND ?", p)
    uv = _scalar(conn, "SELECT COUNT(DISTINCT client_id) FROM events WHERE event_ts BETWEEN ? AND ?", p)
    sessions = _scalar(conn, f"SELECT COUNT(DISTINCT {SESSION_KEY_SQL}) FROM events WHERE event_ts BETWEEN ? AND ?", p)
    conv_events = _scalar(conn, f"SELECT COUNT(*) FROM events WHERE event_name IN {CONV_SQL} AND event_ts BETWEEN ? AND ?", p)
    conv_sessions = _scalar(conn, f"SELECT COUNT(DISTINCT {SESSION_KEY_SQL}) FROM events WHERE event_name IN {CONV_SQL} AND event_ts BETWEEN ? AND ?", p)
    engaged = _scalar(conn, f"""
        SELECT COUNT(*) FROM (
            SELECT {SESSION_KEY_SQL} AS sk,
                   SUM(engagement_time_msec) AS eng,
                   SUM(CASE WHEN event_name = 'page_view' THEN 1 ELSE 0 END) AS pvs,
                   SUM(CASE WHEN event_name IN {CONV_SQL} THEN 1 ELSE 0 END) AS conv
            FROM events WHERE event_ts BETWEEN ? AND ?
            GROUP BY sk
        ) WHERE eng >= 10000 OR pvs >= 2 OR conv > 0
    """, p)
    trend_rows = conn.execute(f"""
        SELECT strftime('%Y-%m-%d', event_ts / 1000, 'unixepoch') AS d,
               SUM(CASE WHEN event_name = 'page_view' THEN 1 ELSE 0 END) AS pv,
               COUNT(DISTINCT client_id) AS uv,
               COUNT(DISTINCT {SESSION_KEY_SQL}) AS sessions,
               COUNT(DISTINCT CASE WHEN event_name IN {CONV_SQL} THEN {SESSION_KEY_SQL} END) AS conversions
        FROM events WHERE event_ts BETWEEN ? AND ?
        GROUP BY d ORDER BY d
    """, p).fetchall()
    by_day = {r["d"]: r for r in trend_rows}
    trend = []
    for d in date_series(from_date, to_date):
        r = by_day.get(d)
        trend.append({
            "date": d,
            "pv": r["pv"] if r else 0,
            "uv": r["uv"] if r else 0,
            "sessions": r["sessions"] if r else 0,
            "conversions": r["conversions"] if r else 0,
        })
    total_sessions = sessions or 1
    channels = [
        {"source": r["source"], "medium": r["medium"], "sessions": r["sessions"],
         "users": r["users"], "conversions": r["conversions"],
         "share": round(r["sessions"] / total_sessions * 100, 1)}
        for r in conn.execute(f"""
            SELECT COALESCE(source, '(direct)') AS source, COALESCE(medium, '(none)') AS medium,
                   COUNT(DISTINCT {SESSION_KEY_SQL}) AS sessions,
                   COUNT(DISTINCT client_id) AS users,
                   COUNT(DISTINCT CASE WHEN event_name IN {CONV_SQL} THEN {SESSION_KEY_SQL} END) AS conversions
            FROM events WHERE event_ts BETWEEN ? AND ?
            GROUP BY 1, 2 ORDER BY sessions DESC LIMIT 10
        """, p).fetchall()
    ]
    devices = [
        {"device": r["device"], "sessions": r["sessions"],
         "share": round(r["sessions"] / total_sessions * 100, 1)}
        for r in conn.execute(f"""
            SELECT COALESCE(device, 'unknown') AS device, COUNT(DISTINCT {SESSION_KEY_SQL}) AS sessions
            FROM events WHERE event_ts BETWEEN ? AND ? GROUP BY 1 ORDER BY sessions DESC
        """, p).fetchall()
    ]
    regions = [
        {"region": r["region"], "sessions": r["sessions"],
         "share": round(r["sessions"] / total_sessions * 100, 1)}
        for r in conn.execute(f"""
            SELECT COALESCE(region, 'unknown') AS region, COUNT(DISTINCT {SESSION_KEY_SQL}) AS sessions
            FROM events WHERE event_ts BETWEEN ? AND ? GROUP BY 1 ORDER BY sessions DESC LIMIT 10
        """, p).fetchall()
    ]
    return {
        "range": {"from": from_date, "to": to_date},
        "kpis": {
            "pv": pv, "uv": uv, "sessions": sessions, "conversions": conv_events,
            "conversion_sessions": conv_sessions,
            "conversion_rate": round(conv_sessions / sessions * 100, 2) if sessions else 0.0,
            "engaged_sessions": engaged,
            "engagement_rate": round(engaged / sessions * 100, 1) if sessions else 0.0,
        },
        "trend": trend,
        "channels": channels,
        "devices": devices,
        "regions": regions,
    }


def realtime(conn, window_min=30, now_ms=None):
    now_ms = int(now_ms if now_ms is not None else time.time() * 1000)
    start = now_ms - window_min * 60000
    p = (start, now_ms + 60000)
    active = _scalar(conn, "SELECT COUNT(DISTINCT client_id) FROM events WHERE event_ts BETWEEN ? AND ?", p)
    events = [dict(r) for r in conn.execute(
        "SELECT event_ts, event_name, client_id, session_id, page_path, source, medium, device, region "
        "FROM events WHERE event_ts BETWEEN ? AND ? ORDER BY event_ts DESC LIMIT 30", p).fetchall()]
    top_pages = [
        {"page_path": r["page_path"], "pv": r["pv"]}
        for r in conn.execute(
            "SELECT COALESCE(page_path, '/') AS page_path, COUNT(*) AS pv FROM events "
            "WHERE event_name = 'page_view' AND event_ts BETWEEN ? AND ? GROUP BY 1 ORDER BY pv DESC LIMIT 8", p).fetchall()
    ]
    return {
        "window_min": window_min, "now_ms": now_ms, "active_users": active,
        "events": events, "top_pages": top_pages,
    }


def acquisition(conn, from_date=None, to_date=None):
    from_date, to_date, start, end = resolve_range(conn, from_date, to_date)
    p = (start, end)
    total = _scalar(conn, f"SELECT COUNT(DISTINCT {SESSION_KEY_SQL}) FROM events WHERE event_ts BETWEEN ? AND ?", p) or 1
    channels = []
    for r in conn.execute(f"""
        SELECT COALESCE(source, '(direct)') AS source, COALESCE(medium, '(none)') AS medium,
               COUNT(DISTINCT {SESSION_KEY_SQL}) AS sessions,
               COUNT(DISTINCT client_id) AS users,
               COUNT(DISTINCT CASE WHEN event_name IN {CONV_SQL} THEN {SESSION_KEY_SQL} END) AS conversions
        FROM events WHERE event_ts BETWEEN ? AND ?
        GROUP BY 1, 2 ORDER BY sessions DESC
    """, p).fetchall():
        channels.append({
            "source": r["source"], "medium": r["medium"], "sessions": r["sessions"],
            "users": r["users"], "conversions": r["conversions"],
            "conversion_rate": round(r["conversions"] / r["sessions"] * 100, 2) if r["sessions"] else 0.0,
            "share": round(r["sessions"] / total * 100, 1),
        })
    landing = []
    for r in conn.execute(f"""
        SELECT COALESCE(landing_page, '(not set)') AS landing_page,
               COUNT(DISTINCT {SESSION_KEY_SQL}) AS sessions,
               COUNT(DISTINCT CASE WHEN event_name IN {CONV_SQL} THEN {SESSION_KEY_SQL} END) AS conversions
        FROM events WHERE event_ts BETWEEN ? AND ? GROUP BY 1 ORDER BY sessions DESC
    """, p).fetchall():
        landing.append({
            "landing_page": r["landing_page"], "sessions": r["sessions"], "conversions": r["conversions"],
            "conversion_rate": round(r["conversions"] / r["sessions"] * 100, 2) if r["sessions"] else 0.0,
        })
    return {"range": {"from": from_date, "to": to_date}, "channels": channels, "landing_pages": landing}


def _step_matches(event, step):
    if event["event_name"] != step["event"]:
        return False
    if "page_path" in step and (event.get("page_path") or "") != step["page_path"]:
        return False
    if "params" in step:
        params = event.get("params") or {}
        if isinstance(params, str):
            try:
                params = json.loads(params)
            except ValueError:
                params = {}
        if not isinstance(params, dict):
            params = {}
        for k, v in step["params"].items():
            if str(params.get(k)) != str(v):
                return False
    return True


def funnel(conn, steps=None, from_date=None, to_date=None):
    steps = steps or FUNNEL_STEPS
    from_date, to_date, start, end = resolve_range(conn, from_date, to_date)
    rows = conn.execute(
        f"SELECT {SESSION_KEY_SQL} AS sk, event_name, page_path, params, event_ts "
        "FROM events WHERE event_ts BETWEEN ? AND ? ORDER BY sk, event_ts, id",
        (start, end),
    ).fetchall()
    sessions = {}
    for r in rows:
        sessions.setdefault(r["sk"], []).append(dict(r))
    counts = [0] * len(steps)
    for evs in sessions.values():
        idx = 0
        for e in evs:
            if _step_matches(e, steps[idx]):
                counts[idx] += 1
                idx += 1
                if idx == len(steps):
                    break
    out = []
    for i, step in enumerate(steps):
        prev = counts[i - 1] if i > 0 else counts[0]
        out.append({
            "label": step.get("label", step["event"]),
            "event": step["event"],
            "count": counts[i],
            "rate_from_prev": round(counts[i] / prev * 100, 1) if prev else 0.0,
            "rate_from_first": round(counts[i] / counts[0] * 100, 1) if counts[0] else 0.0,
        })
    return {"range": {"from": from_date, "to": to_date}, "steps": out}


def behavior(conn, from_date=None, to_date=None):
    from_date, to_date, start, end = resolve_range(conn, from_date, to_date)
    p = (start, end)
    pages = [
        {"page_path": r["page_path"], "pv": r["pv"], "uv": r["uv"]}
        for r in conn.execute(
            "SELECT COALESCE(page_path, '/') AS page_path, COUNT(*) AS pv, COUNT(DISTINCT client_id) AS uv "
            "FROM events WHERE event_name = 'page_view' AND event_ts BETWEEN ? AND ? "
            "GROUP BY 1 ORDER BY pv DESC LIMIT 20", p).fetchall()
    ]
    events = [
        {"event_name": r["event_name"], "count": r["count"], "users": r["users"]}
        for r in conn.execute(
            "SELECT event_name, COUNT(*) AS count, COUNT(DISTINCT client_id) AS users "
            "FROM events WHERE event_ts BETWEEN ? AND ? GROUP BY 1 ORDER BY count DESC", p).fetchall()
    ]
    return {
        "range": {"from": from_date, "to": to_date},
        "pages": pages, "events": events,
        "funnel": funnel(conn, None, from_date, to_date)["steps"],
    }


def _monday(date_str):
    d = _parse_date(date_str)
    return (d - timedelta(days=d.weekday())).strftime("%Y-%m-%d")


def retention(conn, weeks=8):
    rows = conn.execute("SELECT client_id, event_ts FROM events").fetchall()
    if not rows:
        return {"weeks": weeks, "cohorts": []}
    first_day = {}
    client_days = {}
    max_date = None
    for r in rows:
        d = ms_to_date(r["event_ts"])
        cid = r["client_id"]
        client_days.setdefault(cid, set()).add(d)
        if cid not in first_day or d < first_day[cid]:
            first_day[cid] = d
        if max_date is None or d > max_date:
            max_date = d
    cohorts = {}
    for cid, d in first_day.items():
        cohorts.setdefault(_monday(d), []).append(cid)
    out = []
    for wk in sorted(cohorts.keys()):
        members = cohorts[wk]
        size = len(members)
        values = []
        wk_start = _parse_date(wk)
        for w in range(weeks):
            ws_date = wk_start + timedelta(days=7 * w)
            ws = ws_date.strftime("%Y-%m-%d")
            if ws > max_date:
                break
            we = (ws_date + timedelta(days=6)).strftime("%Y-%m-%d")
            returned = sum(1 for cid in members if any(ws <= d <= we for d in client_days[cid]))
            values.append(round(returned / size * 100, 1) if size else 0.0)
        out.append({"cohort": wk, "size": size, "values": values})
    out = out[-weeks:]
    out.reverse()
    return {"weeks": weeks, "cohorts": out}


def raw_events(conn, limit=100):
    rows = conn.execute(
        "SELECT id, received_at, source_type, event_name, client_id, session_id, event_ts, "
        "page_path, source, medium, device, region, engagement_time_msec, params "
        "FROM events ORDER BY event_ts DESC, id DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]


def status(conn):
    row = conn.execute(
        "SELECT COUNT(*) AS total, "
        "SUM(CASE WHEN source_type = 'live' THEN 1 ELSE 0 END) AS live, "
        "SUM(CASE WHEN source_type = 'simulated' THEN 1 ELSE 0 END) AS simulated, "
        "MIN(event_ts) AS min_ts, MAX(event_ts) AS max_ts FROM events").fetchone()
    return {
        "total": row["total"] or 0,
        "live": row["live"] or 0,
        "simulated": row["simulated"] or 0,
        "min_date": ms_to_date(row["min_ts"]) if row["min_ts"] else None,
        "max_date": ms_to_date(row["max_ts"]) if row["max_ts"] else None,
    }
