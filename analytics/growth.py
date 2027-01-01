"""Non-payment growth metrics based on human sessions and first registration."""
from collections import Counter, defaultdict
from datetime import datetime, timedelta
import re

from . import channels, config, metrics, session_store
from collector import crawler_logs


REGION_ORDER = ("domestic", "overseas", "unknown")
BUSINESS_EVENTS = re.compile(r"purchase|payment|checkout|refund|(?:^|_)orders?(?:_|$)|支付|结账|付费|订单|退款", re.I)
COMMERCE_PATH = re.compile(r"(?:^|/)(?:checkout|order|purchase|payment|refund)s?(?:$|[/_-])", re.I)
PERIOD_HUMAN_EVENTS = f"""
    FROM events e JOIN sessions s ON s.rowid = {session_store.EVENT_SESSION_ROWID}
    WHERE e.event_ts BETWEEN ? AND ? AND s.bot_suspect = 0 AND ? IN ('all', e.source_type)
"""


def _window(conn, from_date, to_date, tz_name, days, source_type):
    session_store.ensure_rollups(conn, tz_name)
    resolved = metrics.resolve_range(conn, from_date, to_date, default_days=days, tz_name=tz_name,
                                     source_type=source_type, include_crawlers=True)
    if resolved[2] > resolved[3]:
        raise ValueError("结束日期必须晚于或等于开始日期")
    return resolved


def _registrations(conn, start, end, source_type):
    return conn.execute(f"""
        WITH signup_clients AS (
            SELECT DISTINCT client_id, source_type FROM events
            WHERE event_name = 'signup' AND event_ts BETWEEN ? AND ? AND ? IN ('all', source_type)
        ), ranked AS (
            SELECT e.client_id, e.source_type, e.event_ts, COALESCE(NULLIF(s.region, ''), e.region) AS region,
                   ROW_NUMBER() OVER (PARTITION BY e.client_id, e.source_type ORDER BY e.event_ts, e.id) AS rn
            FROM signup_clients c JOIN events e ON e.client_id = c.client_id AND e.source_type = c.source_type
            JOIN sessions s ON s.rowid = {session_store.EVENT_SESSION_ROWID}
            WHERE e.event_name = 'signup' AND e.event_ts <= ? AND s.bot_suspect = 0
        )
        SELECT r.client_id, r.event_ts, r.region, first.source, first.medium, first.landing_page
        FROM ranked r JOIN sessions first ON first.rowid = (
            SELECT f.rowid FROM sessions f WHERE f.client_id = r.client_id AND f.source_type = r.source_type AND f.bot_suspect = 0
            ORDER BY f.start_ts, f.start_event_id LIMIT 1
        ) WHERE r.rn = 1 AND r.event_ts BETWEEN ? AND ?
    """, (start, end, source_type, end, start, end)).fetchall()


def _share(count, total):
    return round(count * 100 / total, 1) if total else 0.0


def _ranked(counter):
    return sorted(counter.items(), key=lambda entry: (-entry[1], entry[0]))


def _growth_landing(path):
    path = path or "(not set)"
    return None if COMMERCE_PATH.search(path) else path


def _weekly_rows(counts, dimension):
    rows = []
    for label, totals in sorted(counts.items()):
        row = {dimension: label}
        for metric in ("sessions", "signups"):
            previous = totals[metric, "previous"]
            current = totals[metric, "current"]
            row[metric] = {"previous": previous, "current": current, "delta": current - previous}
        rows.append(row)
    return rows


def weekly_changes(conn, tz_name="UTC", *, source_type="all", now=None):
    """Compare the last two complete seven-day windows in the site's calendar."""
    zone = session_store.get_zone(tz_name)
    today = (datetime.now(zone) if now is None else now.astimezone(zone)).date()
    from_date = (today - timedelta(days=7)).isoformat()
    to_date = (today - timedelta(days=1)).isoformat()
    previous_from, previous_to = metrics.previous_range(from_date, to_date)
    start = metrics.date_to_ms(previous_from, tz_name)
    split = metrics.date_to_ms(from_date, tz_name)
    end = metrics.date_to_ms(today.isoformat(), tz_name)

    session_store.ensure_rollups(conn, tz_name)
    visits = conn.execute("""
        SELECT start_ts, source, medium, landing_page FROM sessions
        WHERE start_ts >= ? AND start_ts < ? AND bot_suspect = 0 AND ? IN ('all', source_type)
    """, (start, end, source_type))
    registrations = _registrations(conn, start, end - 1, source_type)
    channel_counts = defaultdict(Counter)
    landing_counts = defaultdict(Counter)
    for metric, rows, timestamp in (("sessions", visits, "start_ts"), ("signups", registrations, "event_ts")):
        for row in rows:
            period = "current" if row[timestamp] >= split else "previous"
            _, kind, _ = channels.classify(row["source"], row["medium"])
            channel_counts[kind][metric, period] += 1
            landing = _growth_landing(row["landing_page"])
            if landing is not None:
                landing_counts[landing][metric, period] += 1
    return {
        "ranges": {"previous": {"from": previous_from, "to": previous_to}, "current": {"from": from_date, "to": to_date}},
        "timezone": tz_name, "source_type": source_type,
        "channels": _weekly_rows(channel_counts, "channel"),
        "landing_pages": _weekly_rows(landing_counts, "path"),
    }


def report(conn, from_date=None, to_date=None, tz_name="UTC", days=30, *, source_type="all"):
    """Compare visitor countries, source platform markets and first-touch signups."""
    from_date, to_date, start, end = _window(conn, from_date, to_date, tz_name, days, source_type)
    regions = Counter()
    country_sessions = Counter()
    markets = Counter()
    source_sessions = Counter()
    source_kinds = Counter()
    raw_sources = Counter()
    landing_pages = Counter()
    for row in conn.execute("""
        SELECT source, medium, region, landing_page FROM sessions
        WHERE start_ts BETWEEN ? AND ? AND bot_suspect = 0 AND ? IN ('all', source_type)
    """, (start, end, source_type)):
        country, region = channels.visitor_region(row["region"])
        source, kind, market = channels.classify(row["source"], row["medium"])
        country_sessions[country] += 1
        regions[region] += 1
        markets[market] += 1
        source_sessions[source, kind, market] += 1
        source_kinds[kind] += 1
        raw_sources[row["source"] or "(direct)", row["medium"] or "(none)"] += 1
        landing = _growth_landing(row["landing_page"])
        if landing is not None:
            landing_pages[landing] += 1
    users = conn.execute(f"""
        SELECT COUNT(*) FROM (SELECT DISTINCT e.source_type, e.client_id {PERIOD_HUMAN_EVENTS})
    """, (start, end, source_type)).fetchone()[0]

    registrations = _registrations(conn, start, end, source_type)
    country_signups = Counter()
    region_signups = Counter()
    first_touch = Counter()
    for row in registrations:
        country, region = channels.visitor_region(row["region"])
        country_signups[country] += 1
        region_signups[region] += 1
        first_touch[channels.classify(row["source"], row["medium"])] += 1

    total = regions.total()
    sources = [
        {"source": source, "kind": kind, "market": market, "sessions": count, "share": _share(count, total)}
        for (source, kind, market), count in _ranked(source_sessions)
    ]
    countries = sorted(country_sessions.keys() | country_signups.keys(),
                       key=lambda c: (-country_sessions[c], -country_signups[c], c))
    return {
        "range": {"from": from_date, "to": to_date}, "timezone": tz_name, "source_type": source_type,
        "kpis": {"sessions": total, "users": users, "signups": len(registrations),
                 "geo_sessions": source_kinds["geo"], "seo_sessions": source_kinds["seo"]},
        "visitor_regions": [{"region": r, "sessions": regions[r], "signups": region_signups[r],
                             "share": _share(regions[r], total)} for r in REGION_ORDER],
        "source_regions": [{"region": r, "sessions": markets[r], "share": _share(markets[r], total)}
                           for r in REGION_ORDER],
        "countries": [{"country": c, "sessions": country_sessions[c], "signups": country_signups[c],
                       "share": _share(country_sessions[c], total)} for c in countries[:30]],
        "channel_groups": [{"kind": k, "sessions": n, "share": _share(n, total)}
                           for k, n in _ranked(source_kinds)],
        "sources": sources,
        "raw_sources": [{"source": s, "medium": m, "sessions": n, "share": _share(n, total)}
                        for (s, m), n in _ranked(raw_sources)],
        "landing_pages": [{"path": p, "sessions": n, "share": _share(n, total)} for p, n in _ranked(landing_pages)],
        "geo_sources": [row for row in sources if row["kind"] == "geo"],
        "first_touch": [{"source": s, "kind": k, "market": m, "signups": n,
                         "share": _share(n, len(registrations))} for (s, k, m), n in _ranked(first_touch)],
        "crawlers": crawler_logs.report(conn, start, end + 1, source_type=source_type),
    }


def overview(conn, from_date=None, to_date=None, tz_name="UTC", days=30, *, source_type="all"):
    from_date, to_date, start, end = _window(conn, from_date, to_date, tz_name, days, source_type)
    trend = {date: {"date": date, "pv": 0, "sessions": 0, "engaged": 0, "signups": 0}
             for date in metrics.date_series(from_date, to_date)}
    devices = Counter()
    for row in conn.execute("""
        SELECT start_ts, engaged, device FROM sessions
        WHERE start_ts BETWEEN ? AND ? AND bot_suspect = 0 AND ? IN ('all', source_type)
    """, (start, end, source_type)):
        day = trend[metrics.ms_to_date(row["start_ts"], tz_name)]
        day["sessions"] += 1
        day["engaged"] += row["engaged"]
        devices[row["device"] or "unknown"] += 1
    users = set()
    pages = Counter()
    for row in conn.execute(f"""
        SELECT e.client_id, e.source_type, e.event_ts, e.event_name, e.page_path
        {PERIOD_HUMAN_EVENTS}
    """, (start, end, source_type)):
        users.add((row["source_type"], row["client_id"]))
        if row["event_name"] == "page_view":
            trend[metrics.ms_to_date(row["event_ts"], tz_name)]["pv"] += 1
            path = row["page_path"] or "/"
            if not COMMERCE_PATH.search(path):
                pages[path] += 1
    for row in _registrations(conn, start, end, source_type):
        trend[metrics.ms_to_date(row["event_ts"], tz_name)]["signups"] += 1
    kpis = {key: sum(d[key] for d in trend.values()) for key in ("pv", "sessions", "engaged", "signups")}
    kpis["users"] = len(users)
    kpis["engagement_rate"] = _share(kpis["engaged"], kpis["sessions"])
    return {"range": {"from": from_date, "to": to_date}, "timezone": tz_name, "source_type": source_type,
            "kpis": kpis, "trend": list(trend.values()),
            "devices": [{"device": d, "sessions": n, "share": _share(n, kpis["sessions"])} for d, n in _ranked(devices)],
            "pages": [{"path": p, "pv": n} for p, n in _ranked(pages)[:6]]}


def funnel(conn, from_date, to_date, tz_name, *, source_type="all"):
    steps = [step for step in config.get_funnel_steps(conn)
             if not any(BUSINESS_EVENTS.search(str(value)) for value in step.values())]
    if not steps:
        return []
    return metrics.funnel(conn, steps, from_date, to_date, tz_name, exclude_bots=True, source_type=source_type)["steps"]
