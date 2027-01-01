# TraceLens 采集协议 v2

本文件定义 TraceLens 的采集协议与实现口径：采集脚本 `snippet/lens.js` 如何上报，采集服务 `collector/collect.py`、`collector/store.py` 如何解析与存储，`analytics/sessions.py` 如何判定会话。

## 1. 角色与端点

- 采集脚本：`snippet/lens.js`，通过页面全局变量配置：
  ```js
  window.TRACELENS_CONFIG = { endpoint: "http://127.0.0.1:8787/g/collect", site: "WL-DEMO" };
  ```
- 采集端点：`GET/POST /g/collect`（默认 `http://127.0.0.1:8787/g/collect`），响应 `204`，带 `Access-Control-Allow-Origin: *`。
- POST 请求体支持 `text/plain` 表单串（`sendBeacon` 场景）或 JSON 对象；GET 使用查询串。两者可同时出现，同名字段以请求体为准。
- 单个请求体上限 1 MiB（超出返回 `413`）；缺少 `cid` 或解析异常返回 `400`。

## 2. 请求参数

通用参数（短参数名用于压缩上报体积）：

| 参数 | 含义 | 说明 |
| --- | --- | --- |
| `v` | 协议版本 | 固定 `2` |
| `tid` | 站点标识 | 如 `WL-DEMO`。数据库绑定后必填，须与所绑定的站点完全一致 |
| `cid` | 访客匿名 ID | `WL1.<random>.<unix秒>`，见第 3 节 |
| `sid` | 会话 ID | 会话开始 Unix 秒字符串 |
| `eid` | 事件唯一 ID | 客户端生成（UUID），服务端按此幂等去重；重复上报不会重复入库 |
| `en` | 事件名 | 缺省为 `page_view` |
| `dl` | 页面 URL | 用于解析 `page_path` |
| `dt` | 页面标题 | |
| `dr` | 来源页 URL | |
| `_ts` | 客户端事件时间（毫秒） | 缺失或超出 `0 < _ts <= 4102444800000`（2100-01-01 UTC）时使用服务端时间。有效时间比服务端接收时间快超过 5 分钟时也使用接收时间，原值保存在 `client_event_ts` 供质量诊断 |
| `_et` | 本次上报的互动时长增量（毫秒） | 优先于 `ep.engagement_time_msec`；钳制到 `[0, 86400000]` |

自定义参数以 `ep.<name>` 传递。其中以下键会被提升为独立列，**不**进入 `params`：

`source`、`medium`、`campaign`、`landing_page`、`page_path`、`referrer`、`page_title`、`engagement_time_msec`、`device`、`browser`、`os`、`region`。

其余 `ep.*` 键原样进入 `params`（JSON 对象）。字段缺省规则：

- `page_path`：`ep.page_path` → `dl` 的路径（做 `unquote`）→ `/`。
- `page_title`：`dt` → `ep.page_title` → `""`；`referrer`：`dr` → `ep.referrer` → `""`。
- `source` / `medium` / `campaign`：`ep.*` → `cs`/`cm`/`cn` → `(direct)` / `(none)` / `""`。
- `landing_page`：`ep.landing_page` → `page_path`。
- `event_ts` 采用上表规则。采集事件的 `source_type` 固定为 `live`。
- 生产部署可用 `serve --db <数据库> --site <站点ID>` 预绑定，站点 ID 需与脚本配置中的 `site` 一致。已有实际采集事件的未绑定旧库须在首次启动时明确指定 `--site`。其他未绑定数据库可在接收第一个站点的事件时绑定。演示采集须以 `--site WL-DEMO` 启动独立演示库。绑定后，缺少 `tid` 或上报其他站点会收到 `409`。`/api/status` 的 `site` 字段返回当前绑定值。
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
- 服务端把空 `sid` 存为 `NULL`。浏览器上报的 `sid` 用于诊断会话分歧，统计使用服务端从原始事件推导的会话。
- `analytics/sessions.py::derive_sessions` 按访客和数据来源分别推导会话，同毫秒的事件按入库顺序处理。会话 ID 形如 `cid:<sec>`，同秒新开的会话追加 `#2`、`#3` 等后缀。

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

1. 发送前保存表单串及其 `eid`。每个站点和采集端点的待发队列最多保留 50 条，每条最多保留 24 小时。
2. 页面可见时，通过 `fetch` 的 `POST` 和 `keepalive` 发送。收到 HTTP 成功响应后移除该事件。网络故障、服务端错误或限流时，保留事件并延后重试。采集端明确拒绝的请求移出队列。
3. 页面隐藏或卸载时，可用 `sendBeacon` 补发尚未发送的事件。浏览器接收 Beacon 后，事件仍会留在队列，直到后续请求收到成功响应。下次页面加载、重新可见或恢复联网时可用原 `eid` 重试，服务端据此去重。

## 6. 存储模型

SQLite 表 `events`（`collector/store.py`）：

`id`、`received_at`（服务端 UTC ISO 时间）、`source_type`（`live` / `simulated`）、`event_name`、`client_id`、`session_id`、`event_ts`、`client_event_ts`（纠正超前时间时保留的原时间）、`page_path`、`page_title`、`referrer`、`source`、`medium`、`campaign`、`landing_page`、`device`、`browser`、`os`、`region`、`engagement_time_msec`、`params`（JSON 文本）、`event_id`、`user_agent`。

索引：`event_ts`、`client_id`、`event_name`、`source_type`、`(event_name, event_ts, page_path, client_id)`、`(event_ts, event_name, client_id)`、`(source_type, event_ts)`；`event_id` 上有部分唯一索引（非空时唯一）。原始事件是唯一事实来源；`sessions` 与 `daily_rollups` 是可由原始事件完整重建的派生表。`user_agent` 列由采集服务从 HTTP 请求头写入（不取自上报体），用于机器人标记。指标口径见 [metric-definitions.md](metric-definitions.md)。

## 7. 版本

当前协议版本 `v=2`。修改参数、事件或会话口径时，同步更新本文件、[metric-definitions.md](metric-definitions.md)、`CHANGELOG.md` 与相关测试。
