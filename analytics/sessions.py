"""Sessionization rules shared by analytics, snippet and tests.

A session is a run of events from one client_id. A new session begins when
the gap since the previous event is greater than 30 minutes, or when the
session source tuple (source, medium, campaign) changes.

All functions accept plain dicts or any mapping that `dict()` can consume,
such as `sqlite3.Row`. Inputs are never mutated.
"""

SESSION_TIMEOUT_MS = 30 * 60 * 1000


def _as_dict(event):
    """Return `event` as a plain dict so missing keys can use `.get`."""
    if isinstance(event, dict):
        return event
    return dict(event)


def source_tuple(event):
    """Return the normalized `(source, medium, campaign)` tuple of an event.

    `event` may be a dict or a mapping (e.g. `sqlite3.Row`). Missing or falsy
    values fall back to `"(direct)"`, `"(none)"` and `""` respectively.
    """
    event = _as_dict(event)
    return (
        event.get("source") or "(direct)",
        event.get("medium") or "(none)",
        event.get("campaign") or "",
    )


def should_start_new_session(prev, cur, timeout_ms=SESSION_TIMEOUT_MS):
    """Decide whether `cur` starts a new session after `prev`.

    `prev` is None for the first event of a client. Both events may be dicts
    or mappings. A gap strictly greater than `timeout_ms` (a gap equal to it
    stays in the same session) or a changed source tuple starts a new session.
    """
    if prev is None:
        return True
    prev = _as_dict(prev)
    cur = _as_dict(cur)
    if cur["event_ts"] - prev["event_ts"] > timeout_ms:
        return True
    return source_tuple(prev) != source_tuple(cur)


def derive_sessions(events, timeout_ms=SESSION_TIMEOUT_MS):
    """Return copies of events with `derived_session_id` attached.

    Contract:
    - `events` may contain dicts or mappings (e.g. `sqlite3.Row`). Inputs are
      never mutated; every returned item is a new plain dict.
    - Within a client, events are ordered by `(event_ts, input position)`, so
      events sharing a timestamp keep their input order.
    - Output is sorted by `(event_ts, client_id)`; ties keep input order.
    - `derived_session_id` is `"{cid}:{sec}"` for the first session a client
      starts in second `sec = event_ts // 1000`, and `"{cid}:{sec}#{n}"` for
      the n-th (n >= 2) session started in that same second, e.g. a source
      change within one second. The counter is per `(client_id, sec)` and
      keeps incrementing across sessions.
    - `derived_session_id` is a pure, derived value and is unrelated to the
      stored `session_id` column.
    """
    by_client = {}
    for index, raw in enumerate(events):
        e = dict(raw)
        by_client.setdefault(e["client_id"], []).append((e["event_ts"], index, e))
    collected = []
    for cid, entries in by_client.items():
        entries.sort(key=lambda entry: (entry[0], entry[1]))
        prev = None
        current_id = None
        starts_in_second = {}
        for _, index, e in entries:
            if should_start_new_session(prev, e, timeout_ms):
                sec = e["event_ts"] // 1000
                count = starts_in_second.get(sec, 0) + 1
                starts_in_second[sec] = count
                current_id = f"{cid}:{sec}" if count == 1 else f"{cid}:{sec}#{count}"
            e["derived_session_id"] = current_id
            collected.append((e["event_ts"], cid, index, e))
            prev = e
    collected.sort(key=lambda entry: (entry[0], entry[1], entry[2]))
    return [entry[3] for entry in collected]
