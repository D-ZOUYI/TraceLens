"""Import human-triggered AI fetches and index crawlers from access logs."""
import json
import re
from datetime import datetime, timezone
from urllib.parse import urlsplit

from .store import IMPORT_SOURCES, get_meta, set_meta

AGENT_TYPES = {
    "ChatGPT-User": "answer", "Claude-User": "answer", "Perplexity-User": "answer",
    "DuckAssistBot": "answer", "MistralAI-User": "answer",
    "OAI-SearchBot": "ai_index", "PerplexityBot": "ai_index", "Claude-SearchBot": "ai_index",
    "GPTBot": "ai_crawler", "ClaudeBot": "ai_crawler", "Meta-ExternalAgent": "ai_crawler",
    "Amazonbot": "ai_crawler", "Bytespider": "ai_crawler",
    "Googlebot": "search", "bingbot": "search", "Baiduspider": "search", "YandexBot": "search",
    "DuckDuckBot": "search", "Sogou web spider": "search", "360Spider": "search",
}
AGENT_NAMES = {name.lower(): name for name in AGENT_TYPES}
AGENT_PATTERN = re.compile(r"(?<![\w-])(?:" + "|".join(map(re.escape, AGENT_TYPES)) + r")(?![\w-])", re.I)


def identify_agent(user_agent):
    match = AGENT_PATTERN.search(user_agent or "")
    return AGENT_NAMES[match[0].lower()] if match else None


def _timestamp_ms(value):
    if isinstance(value, str) and not value.isdecimal():
        dt = datetime.fromisoformat(value)
        if dt.tzinfo is None:
            raise ValueError("timestamp must include a timezone")
        return int(dt.timestamp() * 1000)
    if isinstance(value, bool) or not (isinstance(value, int) or isinstance(value, str)):
        raise ValueError("missing or invalid timestamp")
    value = int(value)
    if value >= 10**17:
        return value // 10**6
    if value >= 10**14:
        return value // 10**3
    return value if value >= 10**11 else value * 1000


def _record(record):
    if not isinstance(record, dict):
        raise ValueError("expected a JSON object")
    user_agent = record.get("ClientRequestUserAgent", record.get("user_agent"))
    if not isinstance(user_agent, str):
        raise ValueError("missing user agent")
    agent = identify_agent(user_agent)
    if agent is None or record.get("ClientRequestMethod", record.get("method", "GET")) != "GET":
        return None
    status = int(record.get("EdgeResponseStatus", record.get("status", 200)))
    if not (200 <= status < 300 or status == 304):
        return None
    identifier = record.get("RayID") or record.get("id")
    raw_path = record.get("ClientRequestPath") or record.get("ClientRequestURI") or record.get("path")
    ts = _timestamp_ms(record.get("EdgeStartTimestamp", record.get("timestamp")))
    if not isinstance(identifier, str) or not identifier.strip() or len(identifier) > 200:
        raise ValueError("missing or invalid request id")
    if not isinstance(raw_path, str) or not 0 < ts < 4102444800000:
        raise ValueError("missing path or invalid timestamp")
    path = urlsplit(raw_path).path or "/"
    if not path.startswith("/") or len(path) > 2048:
        raise ValueError("invalid request path")
    identifier.encode("utf-8")
    path.encode("utf-8")
    return identifier.strip(), ts, agent, AGENT_TYPES[agent], path


def import_lines(conn, lines, *, source_type="live", reclassify=False):
    """Atomically import a stream of NDJSON. Request IDs make retries idempotent."""
    if source_type not in IMPORT_SOURCES:
        raise ValueError("invalid crawler log source_type")
    counts = {"inserted": 0, "duplicates": 0, "ignored": 0, "reclassified": 0, "conflicts": {}}
    with conn:
        for line_no, line in enumerate(lines, 1):
            if not line.strip():
                continue
            try:
                record = _record(json.loads(line))
            except (ValueError, OverflowError, TypeError) as exc:
                raise ValueError(f"日志第 {line_no} 行格式有误") from exc
            if record is None:
                counts["ignored"] += 1
                continue
            added = conn.execute("""
                INSERT OR IGNORE INTO crawler_requests (request_id, request_ts, agent, kind, path, source_type)
                VALUES (?, ?, ?, ?, ?, ?)
            """, (*record, source_type))
            if added.rowcount:
                counts["inserted"] += 1
                continue
            request_id, stamp, agent, _, path = record
            identity = (request_id, stamp, agent, path)
            previous_source = conn.execute("""
                SELECT source_type FROM crawler_requests
                WHERE request_id = ? AND request_ts = ? AND agent = ? AND path = ?
            """, identity).fetchone()[0]
            if previous_source == source_type:
                counts["duplicates"] += 1
            elif previous_source == "unclassified" or reclassify:
                conn.execute("""
                    UPDATE crawler_requests SET source_type = ?
                    WHERE request_id = ? AND request_ts = ? AND agent = ? AND path = ?
                """, (source_type, *identity))
                counts["reclassified"] += 1
            else:
                conflicts = counts["conflicts"]
                conflicts[previous_source] = conflicts.get(previous_source, 0) + 1
        accepted = counts["inserted"] + counts["duplicates"] + counts["reclassified"]
        if accepted or (counts["ignored"] and not counts["conflicts"]):
            imported_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
            set_meta(conn, "crawler_imported_at", imported_at)
            set_meta(conn, f"crawler_imported_at:{source_type}", imported_at)
    return counts


def report(conn, start_ms, end_ms, *, source_type="all"):
    params = (start_ms, end_ms, source_type)
    agents = [dict(r) for r in conn.execute("""
        SELECT agent, kind, COUNT(*) AS requests FROM crawler_requests
        WHERE request_ts >= ? AND request_ts < ? AND ? IN ('all', source_type)
        GROUP BY agent, kind ORDER BY requests DESC, agent
    """, params)]
    pages = [dict(r) for r in conn.execute("""
        SELECT path, GROUP_CONCAT(DISTINCT agent) AS agents, COUNT(*) AS requests
        FROM crawler_requests WHERE kind = 'answer' AND request_ts >= ? AND request_ts < ? AND ? IN ('all', source_type)
        GROUP BY path ORDER BY requests DESC, path LIMIT 20
    """, params)]
    for page in pages:
        page["agents"] = "、".join(sorted(page["agents"].split(",")))
    sources = dict(conn.execute("""
        SELECT source_type, COUNT(*) FROM crawler_requests
        WHERE request_ts >= ? AND request_ts < ? AND ? IN ('all', source_type) GROUP BY source_type
    """, params).fetchall())
    import_key = "crawler_imported_at" if source_type == "all" else f"crawler_imported_at:{source_type}"
    return {"imported_at": get_meta(conn, import_key), "agents": agents, "answer_pages": pages, "sources": sources}
