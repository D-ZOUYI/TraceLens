# Changelog

本项目遵循 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/) 与语义化版本。

## [0.4.0] - 2027-01-01

### 新增

- 改版总览和核心漏斗，新增流量与增长、SEO 收录与新模型雷达。
- 增长看板识别 SEO、GEO、邮件、社交和国内外网站引荐，并展示访客国家、平台归属和首次来源注册归因。
- 支持导入爬虫访问日志和 SEO 快照，按需同步公开模型目录。爬虫日志可通过 `--reclassify` 更正已导入的来源。

### 变更

- 实际采集与模拟数据独立划分会话。日志和 SEO 快照显示导入来源，总览、流量、行为、归因和数据质量沿用所选日期。
- 采集数据库支持站点绑定。已有实际采集事件的未绑定旧库需要显式指定站点。演示采集使用独立演示库，显式启用 `WL-DEMO`。
- 埋点在发送前保存事件 ID。网络恢复或重新打开页面后，仍可用原 ID 重试。手机趋势图按实际宽度排布日期刻度。

### 修复

- 归因使用所选转化事件，排除疑似机器人触点，按入库顺序处理同毫秒事件。修正 Direct 筛选、短半衰期权重和旧响应覆盖新结果的问题。
- 修正跨午夜独立访客、上期为零时的变化率、Google Docs 与 Drive 渠道误归类。缺少可靠地区数据时显示未知。
- 跨日补报会刷新新旧业务日的汇总。数据质量读取报表前会恢复未完成的派生数据。超前的客户端事件时间按服务端接收时间统计，历史未来事件和日志也不会把默认日期推到未来。
- 没有时区数据库的 Windows 环境可用默认 UTC 启动。模型雷达先确定发布日期，再筛选最近 60 天。

### 升级

- 备份 SQLite 数据库。已有真实流量的旧库首次启动时，用 `--db` 指向原库、用 `--site` 指定与采集脚本一致的站点 ID。演示站另用 `python scripts/run.py serve --db data/demo.db --site WL-DEMO`。
- 升级前导入的日志和快照显示为「来源未标注」，可在「全部数据」查看。重新导入原文件可补上实际或模拟来源。
- 重新运行 `python scripts/run.py refresh-models --db <数据库>`，让已有公开目录缓存补齐历史发布日期。

## [0.3.1] - 2026-12-30

### Added

- 数据与口径页的「漏斗与转化配置」新增示例模板按钮（新客首访 → 注册转化 / 内容种草 → 付费转化 / 默认：注册漏斗），点一下把整套配置填入表单；新增 `GET /api/config/templates`。

## [0.3.0] - 2026-12-30

### Added

- 运行时配置：漏斗步骤/标题与转化事件存入 SQLite `meta`，新增 `GET/POST /api/config`（含校验与 `reset`），保存后自动重建 `sessions` 与 `daily_rollups`。
- 看板「数据与口径」页新增「漏斗与转化配置」面板（增删步骤、编辑标签/事件/页面路径/参数、转化事件、恢复默认）。
- 行为页漏斗标题、归因页转化事件下拉框、概览/获客转化口径与口径说明全部由当前配置动态生成。
- `ensure_rollups` 在转化事件配置变化时自动检测并重建派生表。

## [0.2.0] - 2026-12-30

### Added

- 事件幂等：`eid` 事件 ID 唯一约束，重复上报幂等忽略并计入质量统计。
- 服务端权威会话化：派生表 `sessions` 从原始事件重建（按 client 增量、迟到/乱序安全），分析口径统一读取。
- 物化日汇总 `daily_rollups` 与缓存计数；`scripts/benchmark.py` 与 `docs/performance.md`。
- 站点时区（`--tz` / `TRACELENS_TZ`，默认 UTC）：业务日、周 cohort、归因窗口按本地时区计算。
- 对比期：`/api/overview|acquisition|behavior?compare=prev`，概览页展示较上期变化率。
- 数据质量：`/api/quality` 与看板「数据质量」页（采集守恒、缺失率、到达延迟、机器人标记、会话分歧）。
- 采集可靠性：`lens.js` 生成 `eid`，`sendBeacon` 被拒或离线时写入本地队列（上限 50）并在上线后重试。
- 演示站点统一无后缀路径（`/pricing`、`/signup-success` 等）。
- 真实浏览器端到端脚本 `scripts/e2e_browser.mjs`（headless Chrome/Edge CDP）。

### Changed

- 指标与会话查询改为读取派生表；SQLite 启用 `temp_store=MEMORY`、缓存与 mmap 提速。
- 新增 `run.py rebuild` 命令；`simulate` / `reset` 同步维护派生表与计数器。

## [0.1.0] - 2026-12-29

### Added

- 采集脚本 `snippet/lens.js` 与 `/g/collect` 采集服务（GET/POST、CORS、SQLite 存储）。
- 零依赖分析引擎：概览、实时、获客、行为/漏斗、周留存。
- 归因对比解释器：Last-Click / First-Click / Linear / Time-Decay 并排对比与规则解释。
- 原生 JS 看板与演示站点。
- 固定种子合成 12 周多触点访问日志生成器。
- 单元测试、端到端测试与 GitHub Actions CI。
