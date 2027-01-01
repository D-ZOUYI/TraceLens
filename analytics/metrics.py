"""Dashboard aggregation queries over derived sessions, rollups and raw events."""
import bisect
import json
import time
from collections import defaultdict
from datetime import date as _date, datetime, timedelta

from . import config, session_store


def _parse_date(s):
    return datetime.strptime(s, "%Y-%m-%d")


def date_to_ms(s, tz_name="UTC"):
    zone = session_store.get_zone(tz_name)
    return int(datetime.strptime(s, "%Y-%m-%d").replace(tzinfo=zone).timestamp() * 1000)


def next_date_ms(s, tz_name="UTC"):
    zone = session_store.get_zone(tz_name)
    dt = datetime.strptime(s, "%Y-%m-%d").replace(tzinfo=zone) + timedelta(days=1)
    return int(dt.timestamp() * 1000)


def ms_to_date(ms, tz_name="UTC"):
    return session_store.local_date(ms, tz_name)


def date_series(from_date, to_date):
    start = _parse_date(from_date)
    end = _parse_date(to_date)
    out = []
    d = start
    while d <= end:
        out.append(d.strftime("%Y-%m-%d"))
        d += timedelta(days=1)
    return out


def resolve_range(conn, from_date=None, to_date=None, default_days=14, tz_name="UTC"):
    row = conn.execute("SELECT MAX(event_ts) AS max_ts FROM events").fetchone()
    if row["max_ts"] is None:
        max_date = datetime.now(session_store.get_zone(tz_name)).strftime("%Y-%m-%d")
    else:
        max_date = ms_to_date(row["max_ts"], tz_name)
    to_date = to_date or max_date
    if not from_date:
        from_date = (
            datetime.strptime(to_date, "%Y-%m-%d") - timedelta(days=default_days - 1)
        ).strftime("%Y-%m-%d")
    return from_date, to_date, date_to_ms(from_date, tz_name), next_date_ms(to_date, tz_name) - 1


def previous_range(from_date, to_date):
    """Return the previous period of equal length (inclusive dates)."""
    start = datetime.strptime(from_date, "%Y-%m-%d")
    end = datetime.strptime(to_date, "%Y-%m-%d")
    days = (end - start).days + 1
    prev_to = start - timedelta(days=1)
    prev_from = prev_to - timedelta(days=days - 1)
    return prev_from.strftime("%Y-%m-%d"), prev_to.strftime("%Y-%m-%d")


def _scalar(conn, sql, params=()):
    return conn.execute(sql, params).fetchone()[0]


def overview(conn, from_date=None, to_date=None, tz_name="UTC"):
    session_store.ensure_rollups(conn, tz_name)
    from_date, to_date, start, end = resolve_range(conn, from_date, to_date, tz_name=tz_name)
    rollups = conn.execute(
        "SELECT * FROM daily_rollups WHERE date BETWEEN ? AND ? ORDER BY date", (from_date, to_date)
    ).fetchall()
    by_day = {r["date"]: r for r in rollups}
    pv = sum(r["pv"] for r in rollups)
    sessions = sum(r["sessions"] for r in rollups)
    conv_events = sum(r["conversion_events"] for r in rollups)
    conv_sessions = sum(r["conversion_sessions"] for r in rollups)
    engaged = sum(r["engaged_sessions"] for r in rollups)
    uv = _scalar(conn, "SELECT COUNT(DISTINCT client_id) FROM events WHERE event_ts BETWEEN ? AND ?", (start, end))
    trend = []
    for d in date_series(from_date, to_date):
        r = by_day.get(d)
        trend.append({
            "date": d,
            "pv": r["pv"] if r else 0,
            "uv": r["uv"] if r else 0,
            "sessions": r["sessions"] if r else 0,
            "conversions": r["conversion_sessions"] if r else 0,
        })
    total_sessions = sessions or 1
    channels = [
        {"source": r["source"], "medium": r["medium"], "sessions": r["sessions"],
         "users": r["users"], "conversions": r["conversions"],
         "share": round(r["sessions"] / total_sessions * 100, 1)}
        for r in conn.execute("""
            SELECT COALESCE(source, '(direct)') AS source, COALESCE(medium, '(none)') AS medium,
                   COUNT(*) AS sessions, COUNT(DISTINCT client_id) AS users,
                   SUM(CASE WHEN conversions > 0 THEN 1 ELSE 0 END) AS conversions
            FROM sessions WHERE start_ts BETWEEN ? AND ?
            GROUP BY 1, 2 ORDER BY sessions DESC LIMIT 10
        """, (start, end)).fetchall()
    ]
    devices = [
        {"device": r["device"], "sessions": r["sessions"],
         "share": round(r["sessions"] / total_sessions * 100, 1)}
        for r in conn.execute("""
            SELECT COALESCE(device, 'unknown') AS device, COUNT(*) AS sessions
            FROM sessions WHERE start_ts BETWEEN ? AND ? GROUP BY 1 ORDER BY sessions DESC
        """, (start, end)).fetchall()
    ]
    regions = [
        {"region": r["region"], "sessions": r["sessions"],
         "share": round(r["sessions"] / total_sessions * 100, 1)}
        for r in conn.execute("""
            SELECT COALESCE(region, 'unknown') AS region, COUNT(*) AS sessions
            FROM sessions WHERE start_ts BETWEEN ? AND ? GROUP BY 1 ORDER BY sessions DESC LIMIT 10
        """, (start, end)).fetchall()
    ]
    return {
        "range": {"from": from_date, "to": to_date},
        "timezone": tz_name,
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


def acquisition(conn, from_date=None, to_date=None, tz_name="UTC"):
    session_store.ensure_rollups(conn, tz_name)
    from_date, to_date, start, end = resolve_range(conn, from_date, to_date, tz_name=tz_name)
    total = _scalar(conn, "SELECT COUNT(*) FROM sessions WHERE start_ts BETWEEN ? AND ?", (start, end)) or 1
    channels = []
    for r in conn.execute("""
        SELECT COALESCE(source, '(direct)') AS source, COALESCE(medium, '(none)') AS medium,
               COUNT(*) AS sessions, COUNT(DISTINCT client_id) AS users,
               SUM(CASE WHEN conversions > 0 THEN 1 ELSE 0 END) AS conversions
        FROM sessions WHERE start_ts BETWEEN ? AND ?
        GROUP BY 1, 2 ORDER BY sessions DESC
    """, (start, end)).fetchall():
        channels.append({
            "source": r["source"], "medium": r["medium"], "sessions": r["sessions"],
            "users": r["users"], "conversions": r["conversions"],
            "conversion_rate": round(r["conversions"] / r["sessions"] * 100, 2) if r["sessions"] else 0.0,
            "share": round(r["sessions"] / total * 100, 1),
        })
    landing = []
    for r in conn.execute("""
        SELECT COALESCE(landing_page, '(not set)') AS landing_page, COUNT(*) AS sessions,
               SUM(CASE WHEN conversions > 0 THEN 1 ELSE 0 END) AS conversions
        FROM sessions WHERE start_ts BETWEEN ? AND ? GROUP BY 1 ORDER BY sessions DESC
    """, (start, end)).fetchall():
        landing.append({
            "landing_page": r["landing_page"], "sessions": r["sessions"], "conversions": r["conversions"],
            "conversion_rate": round(r["conversions"] / r["sessions"] * 100, 2) if r["sessions"] else 0.0,
        })
    return {"range": {"from": from_date, "to": to_date}, "timezone": tz_name,
            "channels": channels, "landing_pages": landing}


def _step_matches(event, step):
    if event["event_name"] != step["event"]:
        return False
    if "page_path" in step and (event["page_path"] or "") != step["page_path"]:
        return False
    if "params" in step:
        params = event["params"] or {}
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


def funnel(conn, steps=None, from_date=None, to_date=None, tz_name="UTC", *, exclude_bots=False):
    steps = steps or config.get_funnel_steps(conn)
    session_store.ensure_rollups(conn, tz_name)
    from_date, to_date, start, end = resolve_range(conn, from_date, to_date, tz_name=tz_name)
    names = sorted({s["event"] for s in steps})
    placeholders = ",".join("?" for _ in names)
    by_client = defaultdict(list)
    bots = set()
    for s in conn.execute(
        "SELECT client_id, session_id, start_ts, end_ts, bot_suspect FROM sessions ORDER BY client_id, start_ts, rowid"
    ).fetchall():
        by_client[s["client_id"]].append((s["start_ts"], s["end_ts"], s["session_id"]))
        if exclude_bots and s["bot_suspect"]:
            bots.add(s["session_id"])
    starts = {cid: [item[0] for item in items] for cid, items in by_client.items()}
    states = {}
    counts = [0] * len(steps)
    rows = conn.execute(
        "SELECT client_id, session_id, event_name, page_path, params, event_ts FROM events "
        f"WHERE event_ts BETWEEN ? AND ? AND event_name IN ({placeholders}) ORDER BY event_ts, id",
        (start, end, *names),
    )
    nsteps = len(steps)
    for r in rows:
        cid = r["client_id"]
        ts = r["event_ts"]
        items = by_client.get(cid)
        sid = None
        if items:
            j = bisect.bisect_right(starts[cid], ts) - 1
            if j >= 0 and items[j][0] <= ts <= items[j][1]:
                sid = items[j][2]
            elif j + 1 < len(items) and items[j + 1][0] <= ts <= items[j + 1][1]:
                sid = items[j + 1][2]
        if sid in bots or (exclude_bots and sid is None):
            continue
        if sid is None:
            sid = r["session_id"] or f"{cid}:{ts // 1000}"
        st = states.get(sid, 0)
        if st < nsteps and _step_matches(r, steps[st]):
            counts[st] += 1
            states[sid] = st + 1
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


def behavior(conn, from_date=None, to_date=None, tz_name="UTC"):
    session_store.ensure_rollups(conn, tz_name)
    from_date, to_date, start, end = resolve_range(conn, from_date, to_date, tz_name=tz_name)
    pages = [
        {"page_path": r["page_path"], "pv": r["pv"], "uv": r["uv"]}
        for r in conn.execute(
            "SELECT COALESCE(page_path, '/') AS page_path, COUNT(*) AS pv, COUNT(DISTINCT client_id) AS uv "
            "FROM events WHERE event_name = 'page_view' AND event_ts BETWEEN ? AND ? "
            "GROUP BY 1 ORDER BY pv DESC LIMIT 20", (start, end)).fetchall()
    ]
    events = [
        {"event_name": r["event_name"], "count": r["count"], "users": r["users"]}
        for r in conn.execute(
            "SELECT event_name, COUNT(*) AS count, COUNT(DISTINCT client_id) AS users "
            "FROM events WHERE event_ts BETWEEN ? AND ? GROUP BY 1 ORDER BY count DESC", (start, end)).fetchall()
    ]
    return {
        "range": {"from": from_date, "to": to_date},
        "timezone": tz_name,
        "funnel_title": config.get_funnel_title(conn),
        "pages": pages, "events": events,
        "funnel": funnel(conn, None, from_date, to_date, tz_name)["steps"],
    }


def _monday(date_str):
    d = _parse_date(date_str)
    return (d - timedelta(days=d.weekday())).strftime("%Y-%m-%d")


def retention(conn, weeks=8, tz_name="UTC"):
    session_store.ensure_rollups(conn, tz_name)
    rows = conn.execute("SELECT client_id, start_ts FROM sessions").fetchall()
    if not rows:
        return {"weeks": weeks, "cohorts": []}
    first_day = {}
    client_days = {}
    max_day = None
    zone = session_store.get_zone(tz_name)
    for r in rows:
        d = datetime.fromtimestamp(r["start_ts"] / 1000, zone).date()
        cid = r["client_id"]
        client_days.setdefault(cid, set()).add(d)
        if cid not in first_day or d < first_day[cid]:
            first_day[cid] = d
        if max_day is None or d > max_day:
            max_day = d
    cohorts = {}
    for cid, d in first_day.items():
        monday = d - timedelta(days=d.weekday())
        offsets = {(day - monday).days // 7 for day in client_days[cid]}
        cohorts.setdefault(monday, []).append(offsets)
    out = []
    for monday in sorted(cohorts.keys()):
        members = cohorts[monday]
        size = len(members)
        max_w = min(weeks, (max_day - monday).days // 7 + 1)
        counts = [0] * max_w
        for offsets in members:
            for w in offsets:
                if 0 <= w < max_w:
                    counts[w] += 1
        values = [round(c / size * 100, 1) for c in counts] if size else []
        out.append({"cohort": monday.isoformat(), "size": size, "values": values})
    out = out[-weeks:]
    out.reverse()
    return {"weeks": weeks, "cohorts": out}


def raw_events(conn, limit=100):
    rows = conn.execute(
        "SELECT id, received_at, source_type, event_name, client_id, session_id, event_ts, "
        "page_path, source, medium, device, region, engagement_time_msec, params, event_id "
        "FROM events ORDER BY event_ts DESC, id DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]


def status(conn, tz_name="UTC"):
    session_store.ensure_rollups(conn, tz_name)
    row = conn.execute(
        "SELECT COUNT(*) AS total, "
        "SUM(CASE WHEN source_type = 'live' THEN 1 ELSE 0 END) AS live, "
        "SUM(CASE WHEN source_type = 'simulated' THEN 1 ELSE 0 END) AS simulated, "
        "MIN(event_ts) AS min_ts, MAX(event_ts) AS max_ts FROM events").fetchone()
    return {
        "total": row["total"] or 0,
        "live": row["live"] or 0,
        "simulated": row["simulated"] or 0,
        "min_date": ms_to_date(row["min_ts"], tz_name) if row["min_ts"] else None,
        "max_date": ms_to_date(row["max_ts"], tz_name) if row["max_ts"] else None,
        "timezone": tz_name,
    }
