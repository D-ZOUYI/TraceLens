"""Deterministic synthetic clickstream generator for TraceLens."""
import random
from datetime import datetime, timedelta, timezone

DAY_MS = 86400000
# 单个会话最长约 11 分钟（转化会话）；预留 15 分钟余量，保证会话内事件不跨 UTC 日。
SESSION_TAIL_MARGIN_MS = 15 * 60 * 1000

CHANNELS = [
    ("(direct)", "(none)", 0.23),
    ("google", "organic", 0.15),
    ("xiaohongshu", "social", 0.13),
    ("wechat", "social", 0.08),
    ("zhihu", "social", 0.05),
    ("email", "email", 0.06),
    ("bing", "organic", 0.07),
    ("baidu", "organic", 0.04),
    ("github.com", "referral", 0.05),
    ("chatgpt.com", "referral", 0.04),
    ("claude.ai", "referral", 0.02),
    ("perplexity.ai", "referral", 0.02),
    ("doubao.com", "referral", 0.02),
    ("wx.mail.qq.com", "referral", 0.02),
    ("reddit.com", "referral", 0.02),
]
FIRST_TOUCH_CHANNELS = [
    ("xiaohongshu", "social", 0.65),
    ("google", "organic", 0.15),
    ("zhihu", "social", 0.08),
    ("wechat", "social", 0.05),
    ("bing", "organic", 0.04),
    ("email", "email", 0.03),
]
DEVICES = [
    ("desktop", "Chrome", "Windows", 0.55),
    ("mobile", "Safari", "iOS", 0.30),
    ("mobile", "Chrome", "Android", 0.15),
]
REGIONS = [
    ("CN-上海", 0.16), ("CN-北京", 0.13), ("CN-广东", 0.13),
    ("CN-浙江", 0.07), ("CN-四川", 0.06), ("CN-其他", 0.07),
    ("US", 0.13), ("GB", 0.05), ("DE", 0.03), ("HK", 0.05), ("JP", 0.04), ("SG", 0.05), ("", 0.03),
]
CAMPAIGNS = {
    "xiaohongshu": "xiaohongshu_note",
    "wechat": "wechat_article",
    "email": "weekly_digest",
    "zhihu": "zhihu_answer",
    "google": "google_ads",
    "bing": "bing_ads",
}
CONVERSION_PROB = {
    "(direct)": 0.055, "google": 0.05, "xiaohongshu": 0.065,
    "wechat": 0.045, "zhihu": 0.04, "email": 0.095, "bing": 0.045,
}
PAGE_TITLES = {
    "/": "TraceLens 官网", "/features": "功能", "/pricing": "定价", "/blog": "博客",
    "/signup-success": "注册成功", "/checkout-success": "结算成功",
}
NEXT_PAGES = {
    "/": ["/features", "/pricing", "/blog"],
    "/features": ["/pricing", "/blog"],
    "/blog": ["/pricing", "/features"],
    "/pricing": ["/features", "/blog"],
}
PRICES = {"starter": 29, "pro": 79, "team": 199}


def _pick(rng, weighted):
    r = rng.random()
    acc = 0.0
    for item in weighted:
        acc += item[-1]
        if r <= acc:
            return item
    return weighted[-1]


def _make_event(event_name, client_id, session_id, source, medium, campaign, landing_page,
                device, browser, os_, region, page_path, event_ts, params=None, engagement=0):
    return {
        "source_type": "simulated",
        "event_name": event_name,
        "client_id": client_id,
        "session_id": session_id,
        "event_ts": int(event_ts),
        "page_path": page_path,
        "page_title": PAGE_TITLES.get(page_path, page_path),
        "referrer": "",
        "source": source,
        "medium": medium,
        "campaign": campaign,
        "landing_page": landing_page,
        "device": device,
        "browser": browser,
        "os": os_,
        "region": region,
        "engagement_time_msec": int(engagement),
        "params": params or {},
    }


def _session_events(rng, client_id, start_ms, source, medium, campaign, device, browser, os_, region, convert):
    session_id = str(start_ms // 1000)
    landing = _pick(rng, [("/", 0.4), ("/features", 0.2), ("/pricing", 0.25), ("/blog", 0.15)])[0]
    ts = start_ms
    out = []

    def emit(name, page, at, params=None, engagement=0):
        out.append(_make_event(name, client_id, session_id, source, medium, campaign, landing,
                               device, browser, os_, region, page, at, params, engagement))

    emit("session_start", landing, ts)
    ts += 1000
    emit("page_view", landing, ts, engagement=rng.randint(1500, 9000))
    path = [landing]
    for _ in range(rng.choice([0, 1, 1, 2, 2, 3])):
        ts += rng.randint(8000, 120000)
        if convert and "/pricing" not in path:
            nxt = "/pricing"
        else:
            nxt = rng.choice(NEXT_PAGES.get(path[-1], ["/"]))
        path.append(nxt)
        emit("page_view", nxt, ts, engagement=rng.randint(2000, 12000))
    if convert:
        if "/pricing" not in path:
            ts += rng.randint(10000, 60000)
            path.append("/pricing")
            emit("page_view", "/pricing", ts, engagement=rng.randint(2000, 10000))
        ts += rng.randint(3000, 20000)
        emit("click", "/pricing", ts, params={"link_id": "signup_cta", "link_text": "立即注册"})
        ts += rng.randint(2000, 15000)
        plan = rng.choice(["starter", "pro", "team"])
        emit("signup", "/signup-success", ts, params={"plan": plan})
        ts += 500
        emit("page_view", "/signup-success", ts, engagement=rng.randint(1000, 5000))
        if rng.random() < 0.45:
            ts += rng.randint(20000, 180000)
            emit("purchase", "/checkout-success", ts, params={"plan": plan, "value": PRICES[plan]})
            ts += 500
            emit("page_view", "/checkout-success", ts, engagement=rng.randint(1000, 4000))
    elif rng.random() < 0.35:
        ts += rng.randint(5000, 30000)
        emit("user_engagement", path[-1], ts, engagement=rng.randint(3000, 20000))
    return out


def generate_events(weeks=12, seed=42, end_date=None):
    """Generate deterministic synthetic clickstream events.

    时间范围：覆盖 end_date 往前 `weeks * 7` 个完整 UTC 日（含 end_date 当天），
    即 `[end_date 00:00 UTC - (weeks*7 - 1) 天, end_date 次日 00:00 UTC)`；
    每条事件都落在该窗口内，且同一 `(client_id, session_id)` 的事件不跨 UTC 日。

    `end_date` 接受 `"YYYY-MM-DD"` 字符串、`datetime.date` 或 None（默认 UTC 今天）。

    可复现：同一 `(weeks, seed, end_date)` 返回完全相同的事件列表，按
    `(event_ts, client_id, event_name)` 排序。`weeks <= 0` 返回 `[]`（由调用方
    如 server 负责参数校验）。

    事件字段与 `collector/store.py` 的 19 列契约一致（不含由 store 写入时补齐的
    `received_at`），`source_type` 固定为 `"simulated"`；`session_id` 为会话起始
    时刻的秒级时间戳字符串（`str(start_ms // 1000)`）。
    """
    if weeks <= 0:
        return []
    rng = random.Random(seed)
    if end_date is None:
        end_date = datetime.now(timezone.utc).date()
    elif isinstance(end_date, str):
        end_date = datetime.strptime(end_date, "%Y-%m-%d").date()
    total_days = weeks * 7
    start_date = end_date - timedelta(days=total_days - 1)
    start_day_ms = int(datetime(start_date.year, start_date.month, start_date.day,
                                tzinfo=timezone.utc).timestamp() * 1000)
    events = []
    clients = []
    for i in range(total_days):
        day = start_date + timedelta(days=i)
        growth = 0.65 + 0.7 * (i / max(1, total_days - 1))
        weekend = 1.15 if day.weekday() >= 5 else 1.0
        n_sessions = max(10, int(70 * growth * weekend * rng.uniform(0.9, 1.1)))
        for _ in range(n_sessions):
            source, medium, _ = _pick(rng, CHANNELS)
            campaign = CAMPAIGNS.get(source, "")
            device, browser, os_, _ = _pick(rng, DEVICES)
            region, _ = _pick(rng, REGIONS)
            offset_ms = (rng.randint(0, (DAY_MS - SESSION_TAIL_MARGIN_MS) // 1000 - 1) * 1000) + rng.randint(0, 999)
            start_ms = start_day_ms + i * DAY_MS + offset_ms
            if clients and rng.random() < 0.22:
                client_id = rng.choice(clients)
            else:
                client_id = f"{rng.randint(100000000, 999999999)}.{start_ms // 1000}"
                if len(clients) < 6000:
                    clients.append(client_id)
            convert = rng.random() < CONVERSION_PROB.get(source, 0.055)
            events.extend(_session_events(rng, client_id, start_ms, source, medium, campaign,
                                          device, browser, os_, region, convert))
            if convert and rng.random() < 0.55:
                n_touch = rng.choice([1, 1, 2, 3])
                # k=0 是首触，取最早的年龄，保证首触渠道来自 FIRST_TOUCH_CHANNELS。
                ages = sorted((rng.uniform(1, 14) for _ in range(n_touch)), reverse=True)
                for k, age in enumerate(ages):
                    prev_start = start_ms - int(age * DAY_MS)
                    if prev_start < start_day_ms:
                        continue
                    # 前置触点落在当天最后 15 分钟内时跳过，避免会话事件跨出 UTC 日。
                    if prev_start % DAY_MS > DAY_MS - SESSION_TAIL_MARGIN_MS:
                        continue
                    if k == 0:
                        fc = _pick(rng, FIRST_TOUCH_CHANNELS)
                    else:
                        # 渠道池已剔除 direct 与转化渠道，权重需重新归一化，
                        # 否则剩余概率会全部落到最后一个渠道。
                        pool = [c for c in CHANNELS if c[0] not in (source, "(direct)")]
                        total = sum(c[2] for c in pool)
                        fc = _pick(rng, [(c[0], c[1], c[2] / total) for c in pool])
                    events.extend(_session_events(
                        rng, client_id, prev_start, fc[0], fc[1], CAMPAIGNS.get(fc[0], ""),
                        device, browser, os_, region, False))
    events.sort(key=lambda e: (e["event_ts"], e["client_id"], e["event_name"]))
    return events
