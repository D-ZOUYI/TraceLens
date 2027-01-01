"""Attribution models and the attribution diff explainer.

口径：
- 触点 = 每个会话的起始时刻与渠道（渠道名取 `source`，Direct 归并为 `Direct`）。
- 归因窗口为转化前 30 天内（含恰好 30 天），转化路径包含转化所在会话。
- `include_direct=False` 时去掉 Direct 触点；若某路径全是 Direct，则回退把
  最后一个触点（Direct）计入，保证转化总数守恒。
- 四个模型：Last-Click、First-Click、Linear、Time-Decay
  （权重 ``2**(-age/half_life)``，半衰期默认 7 天；`half_life_days` 必须是正的
  有限数，否则抛 `ValueError`）。模型与位置统计都作用在路径的 `eligible`
  （可计分触点）上：`include_direct=True` 时 `eligible` 就是全部触点；
  `include_direct=False` 时是去掉 Direct 后的触点（全 Direct 路径回退为最后一个
  触点）。
- 触点位置分布（`position`）：按 `eligible` 触达次数统计渠道作为首触/中段/末触
  的出现次数；单触点路径同时计为首触与末触，所以比例分母 = 首+中+末计数
  （单触点路径该渠道首触、末触各占 50%）。`occurrences` 是真实触达次数（每个
  触点计 1），`total` 等于 `occurrences`。
- 解释规则按顺序命中，阈值用未舍入的原始份额判断：
  last_click_underestimate → last_click_overestimate → assist → stable。
  `stable` 在原始 spread < 5pp 时写“归因较稳定”，否则说明未命中位置规则。
  `explanations` 只收录非 stable 的解释，按 spread 降序、最多 6 条。
- 输出精度：`credit` 保留 6 位小数（`test_linear` 的 1/3 断言要求 4 位以上），
  `share` 与 `spread_pp` 保留 1 位小数；文案中的数字由原始值格式化到 1 位小数，
  与输出一致。

All functions are pure: inputs are never mutated.
"""
import math
from collections import defaultdict

DAY_MS = 86400000
WINDOW_MS = 30 * DAY_MS
MODELS = ("last_click", "first_click", "linear", "time_decay")
DIRECT = "Direct"
STABLE_SPREAD_PP = 5.0
EXPLAIN_MIN_SPREAD_PP = 3.0
MAX_EXPLANATIONS = 6


def channel_of(source):
    """Normalize a raw `source` value to a channel name; blanks are Direct."""
    s = (source or "").strip()
    if not s or s.lower() in ("(direct)", "direct", "(none)"):
        return DIRECT
    return s


def _validate_half_life(half_life_days):
    """Return `half_life_days` as a positive, finite float or raise ValueError."""
    try:
        hl = float(half_life_days)
    except (TypeError, ValueError):
        raise ValueError(f"half_life_days must be a positive finite number, got {half_life_days!r}")
    if not math.isfinite(hl) or hl <= 0:
        raise ValueError(f"half_life_days must be a positive finite number, got {half_life_days!r}")
    return hl


def _build_sessions(events):
    """Group events into sessions keyed by `(client_id, session_id)`.

    Each session records its first event and that event's channel. A database
    event order breaks timestamp ties when supplied by the collector.
    """
    sessions = {}
    for e in events:
        cid = e["client_id"]
        source_type = e.get("source_type", "live")
        sid = e.get("session_id") or str(e["event_ts"] // 1000)
        key = ((cid, source_type), sid)
        s = sessions.get(key)
        start = (e["event_ts"], e.get("event_order", 0))
        if s is None:
            sessions[key] = {
                "visitor": (cid, source_type),
                "start": start,
                "channel": channel_of(e.get("source")),
            }
        elif start < s["start"]:
            s["start"] = start
            s["channel"] = channel_of(e.get("source"))
    per_client = defaultdict(list)
    for s in sessions.values():
        per_client[s["visitor"]].append(s)
    for cid in per_client:
        per_client[cid].sort(key=lambda x: (*x["start"], x["channel"]))
    return sessions, per_client


def build_conversion_paths(events, conversion_event="signup", include_direct=True):
    """Return conversion paths: touches within 30 days before each conversion.

    `events` may hold dicts or mappings (e.g. `sqlite3.Row`); inputs are never
    mutated. Each path holds its full `touches` list and the `eligible` list the
    attribution models and position stats operate on (Direct removed when
    `include_direct` is False, falling back to the last touch so every path
    still carries exactly one conversion's worth of credit).
    """
    events = [dict(e) for e in events]
    _, per_client = _build_sessions(events)
    conversions = sorted(
        [e for e in events if e["event_name"] == conversion_event],
        key=lambda e: (e["event_ts"], e.get("event_order", 0), e["client_id"]),
    )
    paths = []
    for c in conversions:
        cid = c["client_id"]
        conv_ts = c["event_ts"]
        conversion_order = (conv_ts, c.get("event_order", 0))
        touches = [
            {"ts": s["start"][0], "channel": s["channel"]}
            for s in per_client.get((cid, c.get("source_type", "live")), [])
            if s["start"] <= conversion_order and conv_ts - s["start"][0] <= WINDOW_MS
        ]
        if not touches:
            touches = [{"ts": conv_ts, "channel": DIRECT}]
        eligible = [t for t in touches if include_direct or t["channel"] != DIRECT]
        if not eligible:
            eligible = [touches[-1]]
        paths.append({
            "client_id": cid,
            "conversion_ts": conv_ts,
            "touches": touches,
            "eligible": eligible,
        })
    return paths


def _normalize(weights):
    total = sum(weights.values())
    if total <= 0:
        return {}
    return {k: v / total for k, v in weights.items()}


def model_weights(path, model, half_life_days=7):
    """Return `{channel: credit}` for one path under `model`; credit sums to 1.

    `half_life_days` must be a positive finite number for every model
    (ValueError otherwise); an unknown `model` name raises ValueError.
    """
    hl_days = _validate_half_life(half_life_days)
    elig = path["eligible"]
    if model == "last_click":
        return {elig[-1]["channel"]: 1.0}
    if model == "first_click":
        return {elig[0]["channel"]: 1.0}
    if model == "linear":
        n = len(elig)
        weights = {}
        for t in elig:
            weights[t["channel"]] = weights.get(t["channel"], 0.0) + 1.0 / n
        return weights
    if model == "time_decay":
        # Offset by the newest eligible touch so at least one weight is 1 before normalization.
        half_life_ms = max(hl_days, 0.01) * DAY_MS
        ages = [max(0, path["conversion_ts"] - touch["ts"]) for touch in elig]
        youngest = min(ages, default=0)
        weights = {}
        for touch, age in zip(elig, ages):
            channel = touch["channel"]
            weights[channel] = weights.get(channel, 0.0) + 0.5 ** ((age - youngest) / half_life_ms)
        return _normalize(weights)
    raise ValueError(f"unknown model: {model}")


def _position_stats(paths):
    """Per-channel touch-position shares over each path's `eligible` touches.

    A single-touch path counts once as first and once as last, so the share
    denominators are `first + middle + last`. `occurrences` (== `total`) is the
    true number of eligible touch occurrences of the channel (each counts 1).
    """
    counts = defaultdict(lambda: {"first": 0, "middle": 0, "last": 0, "occurrences": 0})
    for p in paths:
        touches = p["eligible"]
        n = len(touches)
        for i, t in enumerate(touches):
            ch = t["channel"]
            counts[ch]["occurrences"] += 1
            if n == 1:
                counts[ch]["first"] += 1
                counts[ch]["last"] += 1
            elif i == 0:
                counts[ch]["first"] += 1
            elif i == n - 1:
                counts[ch]["last"] += 1
            else:
                counts[ch]["middle"] += 1
    out = {}
    for ch, c in counts.items():
        denom = c["first"] + c["middle"] + c["last"] or 1
        out[ch] = {
            "first": c["first"] / denom,
            "middle": c["middle"] / denom,
            "last": c["last"] / denom,
            "occurrences": c["occurrences"],
            "total": c["occurrences"],
        }
    return out


def explain_channel(channel, share, position, spread_pp):
    """Apply the deterministic explanation rules; returns `{tag, text}`.

    `share` (percent) and `spread_pp` should be raw, unrounded values so the
    thresholds are judged on exact numbers; the text formats them to 1 decimal
    so the copy matches the 1-decimal `share` / `spread_pp` fields in output.
    """
    p = position or {"first": 0.0, "middle": 0.0, "last": 0.0}
    gap_first_over_last = share["first_click"] - share["last_click"]
    gap_last_over_first = share["last_click"] - share["first_click"]
    assist_gap = max(share["linear"], share["time_decay"]) - share["last_click"]
    first_pct = p["first"] * 100
    middle_pct = p["middle"] * 100
    last_pct = p["last"] * 100
    if p["first"] >= 0.5 and gap_first_over_last >= 5:
        return {
            "tag": "last_click_underestimate",
            "text": (
                f"{channel}：First-Click {share['first_click']:.1f}% vs Last-Click {share['last_click']:.1f}%，"
                f"差 {gap_first_over_last:.1f}pp；它在全部触达次数里有 {first_pct:.0f}% 是首次触点，"
                f"末次触点占 {last_pct:.0f}%，所以被 Last-Click 低估。"
            ),
        }
    if p["last"] >= 0.5 and gap_last_over_first >= 5:
        return {
            "tag": "last_click_overestimate",
            "text": (
                f"{channel}：Last-Click {share['last_click']:.1f}% vs First-Click {share['first_click']:.1f}%，"
                f"差 {gap_last_over_first:.1f}pp；它在全部触达次数里有 {last_pct:.0f}% 是末次触点，"
                f"首次触点占 {first_pct:.0f}%，所以被 Last-Click 高估。"
            ),
        }
    if p["middle"] >= 0.4 and assist_gap >= 5:
        if share["linear"] >= share["time_decay"]:
            best_name, best_val = "Linear", share["linear"]
        else:
            best_name, best_val = "Time-Decay", share["time_decay"]
        return {
            "tag": "assist",
            "text": (
                f"{channel}：{best_name} {best_val:.1f}% 高于 Last-Click {share['last_click']:.1f}%，"
                f"差 {best_val - share['last_click']:.1f}pp；它在全部触达次数里有 {middle_pct:.0f}% 处于中段，"
                f"是典型助攻渠道。"
            ),
        }
    vals = list(share.values())
    lo, hi = min(vals), max(vals)
    if spread_pp < STABLE_SPREAD_PP:
        text = (
            f"{channel}：四种模型占比在 {lo:.1f}%–{hi:.1f}% 之间，"
            f"最大差异 {spread_pp:.1f}pp，归因较稳定。"
        )
    else:
        text = (
            f"{channel}：四种模型占比在 {lo:.1f}%–{hi:.1f}% 之间，最大差异 {spread_pp:.1f}pp；"
            f"未命中低估/高估/助攻位置规则，建议结合路径明细判断。"
        )
    return {"tag": "stable", "text": text}


def compute_attribution(events, conversion_event="signup", from_ms=None, to_ms=None,
                        half_life_days=7, include_direct=True):
    """Compare four attribution models over conversions in `[from_ms, to_ms]`.

    Returns a dict with `conversion_event`, `params`, `conversions`,
    `channels` (each with `credit`, `share`, `spread_pp`, `position`,
    `explain`; sorted by `(-spread_pp, -max(credit), channel)`) and
    `explanations` (non-stable explanations by spread desc, at most 6).
    """
    hl_days = _validate_half_life(half_life_days)
    events = [dict(e) for e in events]
    all_paths = build_conversion_paths(events, conversion_event, include_direct=include_direct)
    paths = [
        p for p in all_paths
        if (from_ms is None or p["conversion_ts"] >= from_ms)
        and (to_ms is None or p["conversion_ts"] <= to_ms)
    ]
    n = len(paths)
    credit = {m: defaultdict(float) for m in MODELS}
    for p in paths:
        for m in MODELS:
            for ch, val in model_weights(p, m, hl_days).items():
                credit[m][ch] += val
    channels = sorted(
        {ch for m in MODELS for ch in credit[m]},
        key=lambda c: (-round(max(credit[m][c] for m in MODELS), 6), c),
    )
    positions = _position_stats(paths)
    records = []
    for ch in channels:
        shares = {m: (credit[m][ch] / n * 100 if n else 0.0) for m in MODELS}
        vals = list(shares.values())
        spread = (max(vals) - min(vals)) if vals else 0.0
        pos = positions.get(ch, {"first": 0.0, "middle": 0.0, "last": 0.0, "occurrences": 0, "total": 0})
        row = {
            "channel": ch,
            "credit": {m: round(credit[m][ch], 6) for m in MODELS},
            "share": {m: round(shares[m], 1) for m in MODELS},
            "spread_pp": round(spread, 1),
            "position": pos,
            "explain": explain_channel(ch, shares, pos, spread),
        }
        records.append((row, spread))
    records.sort(key=lambda rs: (-rs[0]["spread_pp"], -max(rs[0]["credit"].values()), rs[0]["channel"]))
    rows = [row for row, _ in records]
    explanations = [
        {"channel": row["channel"], "tag": row["explain"]["tag"], "text": row["explain"]["text"],
         "spread_pp": row["spread_pp"]}
        for row, spread in records
        if row["explain"]["tag"] != "stable" and spread >= EXPLAIN_MIN_SPREAD_PP
    ][:MAX_EXPLANATIONS]
    return {
        "conversion_event": conversion_event,
        "params": {"half_life_days": half_life_days, "include_direct": bool(include_direct)},
        "conversions": n,
        "channels": rows,
        "explanations": explanations,
    }
