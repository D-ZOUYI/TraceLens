# 架构

相关文档：[protocol.md](protocol.md) · [metric-definitions.md](metric-definitions.md) · [design/design.md](design/design.md) · [README.md](README.md)（文档索引）

## 数据流

```
目标网站 ── lens.js ──→ POST /g/collect ──→ 该站点的 SQLite 数据库
                                                  │
                            看板和 JSON API ←── 分析引擎
```

- **采集脚本** `snippet/lens.js` 生成浏览器访客 ID，维护浏览器会话，把事件与 `eid` 一起写入待发送队列。页面可见时通过 `fetch` POST 发送，收到成功响应后移出队列。页面隐藏或卸载时通过 Beacon 补发尚未发送的事件。重试沿用原 `eid`。
- **采集服务** `collector/server.py` 使用 Python 标准库 `ThreadingHTTPServer`。`/g/collect` 支持 GET、POST 和跨域采集。`/api/*` 提供报表、运行时配置与模拟或重置操作。已绑定的数据库拒绝缺少 `tid` 或站点不匹配的上报。
- **存储** `collector/store.py` 将原始事件写入 `events`，分析层可从原始事件重建 `sessions` 和 `daily_rollups`。`meta` 保存站点绑定、配置和导入状态，`collect_counters` 保存采集计数。浏览器事件、爬虫日志和 SEO 快照均标记数据来源。
- **分析引擎** `analytics/`：
  - `sessions.py`：会话化规则（纯函数；同一秒内多次开新会话用 `#2`、`#3` 消歧）。
  - `session_store.py` 按访客重建会话及日汇总，并用来源和原始事件顺序确定会话归属。
  - `quality.py`：数据质量报告（采集守恒、缺失率、到达延迟、机器人标记、会话分歧）。
  - `metrics.py`：概览、实时、获客、漏斗、周留存、原始事件、状态。
  - `growth.py` 提供数据总览、国内外流量、渠道分类和首次来源注册。`seo.py` 将公开模型目录与站点快照关联。
  - `attribution.py`：四种归因模型、基于 eligible 触点的位置分布与规则解释器。
  - `definitions.py`：转化事件、默认漏斗、指标口径文案（默认值）。
  - `config.py`：运行时配置（漏斗步骤/标题、转化事件），覆盖值存于 `meta` 表；提供校验、配置签名与动态口径说明。保存配置后服务端自动重建 `sessions` 与 `daily_rollups`；`ensure_rollups` 也会在配置签名变化时自动重建。
- **看板** `dashboard/`：原生 HTML/CSS/JS，SVG 折线图，无构建、无 CDN。
- **演示站点** `demo_site/` 包含带 UTM 的入口、`data-track` 埋点和转化页。用 `--db data/demo.db --site WL-DEMO` 启动单独的演示实例以体验采集。
- **合成数据** `simulator/generate.py`：固定随机种子，12 周多渠道多触点日志。
- **命令行** `scripts/run.py` 支持启动、模拟、重置、重建、导入爬虫与 SEO 数据、同步模型目录，以及运行单测。

## 端口

| 端口 | 服务 |
| --- | --- |
| 8787 | 看板、`/g/collect`、`/api/*`、`/lens.js` |
| 8788 | 演示站点。以 `--site WL-DEMO` 启动后，`/config.js` 和 `/lens.js` 提供启用采集的配置与脚本 |

## 请求处理流程

1. 站点配置采集地址和站点 ID。浏览器读取或生成 `_wl` 访客 ID，把事件以表单串发到 `POST /g/collect`。
2. 服务端验证站点，按 `eid` 去重，并将事件写入 SQLite。成功入库或已收到相同事件时返回 `204`。
3. 新事件入库后重建该访客的会话，并刷新事件发生日及重建前后的会话开始日。派生更新失败时保留原始事件，下次读取派生报表时重建。
4. 看板通过 `/api/growth/overview`、`/api/growth`、`/api/seo`、`/api/attribution` 等接口读取报表。支持日期筛选的页签共用同一时间范围。
5. 数据质量页显示采集守恒、上报偏差、缺失字段、疑似机器人和会话分歧。流量渠道、AI 取页日志和站点 SEO 快照各自按来源汇总。

## 开发与验证脚本

- `python scripts/run.py test` 覆盖旧库升级、Windows 无时区数据启动、数据来源隔离和报表口径。
- `node scripts/e2e_browser.mjs` 使用无头 Chrome 或 Edge 验证演示漏斗、断连重试、归因乱序、日期筛选和手机图表。
- [历史性能基线](performance.md) 记录了旧版测试结果与当前基准脚本的限制。
