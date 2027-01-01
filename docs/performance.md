# 历史性能基线

以下数据来自 v0.4.0 之前的版本。测试环境为 Windows 11、Python 3.12 和 SQLite 文件库，使用 52 周合成数据（112,893 条事件、27,885 个会话），取 3 次中位数。当前 `scripts/benchmark.py` 的归因步骤仍需适配接口参数，旧表格不能代表 v0.4.0 的实测性能。

## 写入与重建（一次性 / 离线）

| 操作 | 耗时 |
| --- | --- |
| 合成 52 周事件（112,893 条） | 约 0.6 s |
| 批量入库 | 约 4–5 s |
| `rebuild_sessions`（全量重建会话表） | 约 3.5 s |
| `refresh_rollups`（全量重建日汇总） | 约 2.0 s |

实时采集单条事件：写事件 + 单客户端会话重建 + 单日汇总刷新合计约 1–3 ms。

## 查询（112,893 事件）

| 接口 | 中位数 (ms) | 最大 (ms) |
| --- | --- | --- |
| `/api/overview`（默认 14 天） | 7.6 | 8.1 |
| `/api/overview`（全年） | 167.7 | 175.3 |
| `/api/acquisition`（全年） | 94.5 | 95.5 |
| `/api/behavior`（默认 14 天） | 158.1 | 158.4 |
| `/api/behavior`（全年） | 735.6 | 752.2 |
| `/api/retention` | 150.2 | 152.5 |
| `/api/realtime` | 0.1 | 0.3 |
| `/api/status` | 23.9 | 25.0 |
| `/api/quality` | 15.8 | 16.1 |
| `/api/attribution`（全年） | 47.3 | 81.7 |

结论：常用范围（默认 14 天）与绝大多数接口在 112k 事件下均在 200 ms 内。已知未达标项是**全年范围的 `/api/behavior`**（约 0.74 s），开销集中在全年漏斗事件流（74k 行）的逐行加工；14 天范围为 158 ms。后续版本可通过会话级漏斗物化或预计算步骤索引优化。

## 优化手段

- `daily_rollups` 物化日汇总（PV、UV、会话、转化、互动会话），`/api/overview` 趋势与 KPI 直接累加。
- `sessions` 派生表承载会话级聚合（渠道、设备、地区、落地页、留存），查询只扫描约 2.8 万行会话而不是 11 万行事件。
- 缓存事件数与会话数到 `meta`，避免每次请求做全表 `COUNT(*)`。
- 覆盖索引：`events(event_name, event_ts, page_path, client_id)`、`events(event_ts, event_name, client_id)`、`events(source_type, event_ts)`。
- SQLite 连接参数：`temp_store=MEMORY`、`cache_size=-64000`（约 64 MB）、`mmap_size=256MB`、WAL。
- 归因只从派生会话 + 转化事件构造最小输入（不再扫描全部 11 万事件），全年耗时从约 280 ms 降到约 50 ms。
- 留存 cohort 按「客户端首次会话周 → 活跃周偏移」一次遍历完成，不再逐周反复扫描。
