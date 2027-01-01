# TraceLens 采集协议 v1

本文件定义 TraceLens 的采集协议与实现口径：采集脚本 `snippet/lens.js` 如何上报，采集服务 `collector/collect.py`、`collector/store.py` 如何解析与存储，`analytics/sessions.py` 如何判定会话。

## 1. 角色与端点

- 采集脚本：`snippet/lens.js`，通过页面全局变量配置：
  ```js
  window.TRACELENS_CONFIG = { endpoint: "http://127.0.0.1:8787/g/collect", site: "WL-DEMO", region: "CN" };
  ```
- 采集端点：`GET/POST /g/collect`（默认 `http://127.0.0.1:8787/g/collect`），响应 `204`，带 `Access-Control-Allow-Origin: *`。
- POST 请求体支持 `text/plain` 表单串（`sendBeacon` 场景）或 JSON 对象；GET 使用查询串。两者可同时出现，同名字段以请求体为准。
- 单个请求体上限 1 MiB（超出返回 `413`）；缺少 `cid` 或解析异常返回 `400`。

## 2. 请求参数

通用参数（短参数名用于压缩上报体积）：

| 参数 | 含义 | 说明 |
| --- | --- | --- |
| `v` | 协议版本 | 固定 `2` |
| `tid` | 站点标识 | 如 `WL-DEMO` |
| `cid` | 访客匿名 ID | `WL1.<random>.<unix秒>`，见第 3 节 |
| `sid` | 会话 ID | 会话开始 Unix 秒字符串 |
| `eid` | 事件唯一 ID | 客户端生成（UUID），服务端按此幂等去重；重复上报不会重复入库 |
| `en` | 事件名 | 缺省为 `page_view` |
| `dl` | 页面 URL | 用于解析 `page_path` |
| `dt` | 页面标题 | |
| `dr` | 来源页 URL | |
| `_ts` | 客户端事件时间（毫秒） | 只接受 `0 < _ts <= 4102444800000`（2100-01-01 UTC），否则以服务端当前时间代替 |
| `_et` | 本次上报的互动时长增量（毫秒） | 优先于 `ep.engagement_time_msec`；钳制到 `[0, 86400000]` |

自定义参数以 `ep.<name>` 传递。其中以下键会被提升为独立列，**不**进入 `params`：

`source`、`medium`、`campaign`、`landing_page`、`page_path`、`referrer`、`page_title`、`engagement_time_msec`、`device`、`browser`、`os`、`region`。

其余 `ep.*` 键原样进入 `params`（JSON 对象）。字段缺省规则：

- `page_path`：`ep.page_path` → `dl` 的路径（做 `unquote`）→ `/`。
- `page_title`：`dt` → `ep.page_title` → `""`；`referrer`：`dr` → `ep.referrer` → `""`。
- `source` / `medium` / `campaign`：`ep.*` → `cs`/`cm`/`cn` → `(direct)` / `(none)` / `""`。
- `landing_page`：`ep.landing_page` → `page_path`。
- `event_ts`：`_ts`；`source_type`：固定 `live`（上报端不能伪造 `simulated`）。
- 数值字段拒绝 `NaN`/`Inf`/超出 int64 的值并回退默认；JSON `null` 归一为 `""`，布尔值归一为 `"true"`/`"false"`；字符串统一做 UTF-8 清洗（孤立代理项替换），保证可入库。

## 3. 身份与会话

**client id**：cookie `_wl`，格式 `WL1.<random>.<unix秒>`（`random = floor(Math.random()*1e9+1)`），`max-age=63072000`（2 年），`path=/; SameSite=Lax`。

**会话**：保存在 `sessionStorage["_wl_sess"]`：

```json
{"sid": "1767000000", "lastTs": 1767000000123, "source": "google", "medium": "organic", "campaign": "", "landing_page": "/pricing"}
```

- 首次访问、距上次事件的间隔超过 30 分钟、或来源三元组 `(source, medium, campaign)` 变化（且新来源不是 `(direct)`）时开启新会话。
- `sid = String(Math.floor(now / 1000))`；新会话的第一个事件是 `session_start`，随后照常发送 `page_view`。
- 来源判定：先读取 URL 的 `utm_source` / `utm_medium` / `utm_campaign`。有 UTM 且缺少 `utm_source` 时，使用外部来源主机名、UTM 媒介、直接访问依次回退。无 UTM 的外部来源以 `source=host, medium=referral` 上报，其余写入 `(direct)` / `(none)`。增长看板按会话的来源和媒介分类，原始值仍可查看。
- 服务端入库前把空字符串 `sid` 归一为 `NULL`。分析层会话键为 `client_id | session_id`，`session_id` 为空时回退到秒级时间戳（`analytics/metrics.py` 的 `SESSION_KEY_SQL` 使用 `NULLIF(session_id, '')`）。
- 纯函数 `analytics/sessions.py::derive_sessions` 按同一规则从事件流推导会话，ID 格式 `cid:<sec>`，同一秒内多次开新会话追加 `#2`、`#3`… 消歧；同时间戳按输入顺序稳定排序。

## 4. 事件

| 事件 | 触发时机 | 关键参数 |
| --- | --- | --- |
| `session_start` | 新会话的第一个事件 | 会话来源、落地页 |
| `page_view` | 页面加载时（每次导航） | 页面路径、标题、来源、设备、地区 |
| `user_engagement` | `visibilitychange` 变为 hidden 或 `pagehide` 时，累计可见时长 ≥ 1000 ms | `_et` = 本次累计毫秒数（只统计 `document.visibilityState === "visible"` 的时间，每 5 秒累加一次） |
| `scroll` | 首次滚动深度达到 90% | `percent_scrolled=90` |
| `click` | 点击带 `data-track` 属性的 `<a>` | `link_id`（取 `data-track`）、`link_text`（前 50 字）、`link_url` |
| `signup` | 转化页调用 `window.lens.track("signup", {plan})` | `plan` |
| `purchase` | 转化页调用 `window.lens.track("purchase", {plan, value})` | `plan`、`value` |

页面可直接调用：

```js
window.lens.track("signup", { plan: "pro" });
window.lens.send("custom_event", { key: "value" }, 0);   // name, params, engagementMs
```

设备、浏览器、操作系统由 User-Agent 推断：`device ∈ {desktop, mobile, tablet}`；`browser ∈ {Chrome, Edge, Firefox, Safari, Other}`；`os ∈ {Windows, Android, iOS, macOS, Linux, Other}`。`region` 取配置值（演示站点为 `CN`），没有配置时留空。反向代理提供可信的 `CF-IPCountry` 时，可以用 `--trust-edge-country` 开启覆盖。详见 [增长看板接入](growth-data.md)。

## 5. 传输与降级

1. 若 `navigator.sendBeacon` 存在，调用 `sendBeacon(endpoint, new Blob([body], {type: "text/plain;charset=UTF-8"}))`，`body` 为 `encodeURIComponent` 之后的 `key=value&...` 表单串。
2. `sendBeacon` 不存在或抛异常时，降级为 `fetch(endpoint + "?" + body, {method: "GET", mode: "no-cors", keepalive: true})`。

设计取舍：优先 `sendBeacon` 是为了在页面卸载/隐藏时不丢事件。`sendBeacon` 返回 `false`/抛异常，或浏览器离线（`navigator.onLine === false`）时，把同一事件体（同一个 `eid`）写入 `localStorage["_wl_queue"]`（最多保留 50 条），在下次页面加载或 `online` 事件时重试；由于服务端按 `eid` 幂等去重，重试不会造成重复计数。

## 6. 存储模型

SQLite 表 `events`（`collector/store.py`）：

`id`、`received_at`（服务端 UTC ISO 时间）、`source_type`（`live` / `simulated`）、`event_name`、`client_id`、`session_id`、`event_ts`、`page_path`、`page_title`、`referrer`、`source`、`medium`、`campaign`、`landing_page`、`device`、`browser`、`os`、`region`、`engagement_time_msec`、`params`（JSON 文本）。

索引：`event_ts`、`client_id`、`event_name`、`source_type`、`(event_name, event_ts, page_path, client_id)`、`(event_ts, event_name, client_id)`、`(source_type, event_ts)`；`event_id` 上有部分唯一索引（非空时唯一）。原始事件是唯一事实来源；`sessions` 与 `daily_rollups` 是可由原始事件完整重建的派生表。`user_agent` 列由采集服务从 HTTP 请求头写入（不取自上报体），用于机器人标记。指标口径见 [metric-definitions.md](metric-definitions.md)。

## 7. 版本

当前协议版本 `v=2`。修改参数、事件或会话口径时，同步更新本文件、[metric-definitions.md](metric-definitions.md)、`CHANGELOG.md` 与相关测试。
