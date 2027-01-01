<p align="center">
  <b>简体中文</b> | <a href="README.md">English</a>
</p>

<h1 align="center">TraceLens</h1>

<p align="center">
  <i>轻量、自托管的网站分析工具，自带可解释的归因对比引擎——零依赖，离线可运行。</i>
</p>

<p align="center">
  <a href="#快速开始">快速开始</a> ·
  <a href="#特性">特性</a> ·
  <a href="#架构">架构</a> ·
  <a href="docs/README.md">文档</a> ·
  <a href="CHANGELOG.md">更新日志</a> ·
  <a href="CONTRIBUTING.md">贡献指南</a>
</p>

<p align="center">
  <a href="https://github.com/D-ZOUYI/TraceLens/actions/workflows/ci.yml"><img alt="CI" src="https://img.shields.io/github/actions/workflow/status/D-ZOUYI/TraceLens/ci.yml" /></a>
  <a href="LICENSE"><img alt="License: MIT" src="https://img.shields.io/github/license/D-ZOUYI/TraceLens" /></a>
  <img alt="Python 3.12+" src="https://img.shields.io/badge/python-3.12%2B-blue.svg" />
  <img alt="Zero dependencies" src="https://img.shields.io/badge/dependencies-zero-brightgreen.svg" />
  <img alt="Self-hosted" src="https://img.shields.io/badge/deployment-self--hosted-informational.svg" />
</p>

<p align="center">
  <img src="docs/screenshots/dashboard-overview.png" alt="TraceLens 看板概览" width="900" />
</p>

TraceLens 是一个轻量、自托管的网站分析工具，在同一个仓库里提供完整链路：采集脚本、采集服务、SQLite 存储、分析引擎和看板，零第三方依赖，离线可运行。核心特色是**归因对比解释器**——对同一批转化并排计算四种归因模型，自动解释渠道被高估或低估的原因。

## 为什么选 TraceLens？

- **可解释的归因，不只是数字**——对同一批转化并排对比首次触点、末次触点、线性、时间衰减四种归因模型，用大白话解释卡片说明渠道之间的差异从何而来。
- **数据可信是设计出来的**——事件 `eid` 幂等去重、容忍迟到和乱序的服务端权威会话化、物化日汇总、站点时区、对比期，以及独立的「数据质量」页。
- **零依赖、完全离线**——只用 Python 3.12 标准库，无需 pip install，不接任何外部服务，也不需要云账号，所有数据都留在本地 SQLite 文件里。
- **不改代码就能改口径**——漏斗步骤和转化事件可在看板直接配置并存进 SQLite，保存后自动重建派生数据。

## 特性

**采集**

- 自研采集脚本 `snippet/lens.js`：client id（`_wl` cookie）、会话（30 分钟超时 / 来源变化）、`session_start` / `page_view` / `user_engagement` / `scroll` / `click` 自动事件、`sendBeacon` 上报。
- 采集服务 `POST/GET /g/collect` + SQLite 存储，支持 CORS 与参数校验。

**看板**

- 概览（含较上期变化率）、实时、获客、行为（漏斗）、周留存、**归因对比**、数据质量、数据与口径。
- 漏斗与转化事件可在看板「数据与口径」页动态配置（存 SQLite，保存后自动重建派生数据）；行为页漏斗、归因页下拉、转化率与口径说明同步更新。

**可靠性与数据质量**

- 事件 `eid` 幂等去重、服务端权威会话化（迟到 / 乱序安全）、物化日汇总、站点时区（`--tz`，默认 UTC）、对比期。
- `/api/quality` 与「数据质量」页：采集守恒、缺失率、到达延迟、机器人标记、会话分歧。

**演示与模拟**

- 演示站点：带 utm 渠道入口和转化页，用于真实采集。
- 固定种子合成 12 周多触点日志（`simulate`），保证演示可复现。

## 快速开始

要求：**Python 3.12+**（仅标准库）。

```bash
# 1) 写入 12 周合成历史数据（可选，也可以只用演示站点真实采集）
python scripts/run.py simulate

# 2) 启动看板（:8787）与演示站点（:8788）
python scripts/run.py serve
```

打开：

- 看板：<http://127.0.0.1:8787/>
- 演示站点：<http://127.0.0.1:8788/>

在演示站点首页选择一个渠道入口进入定价页 → 点击「立即注册」→ 在注册成功页点击「去结算」；回到看板的「实时」页能看到刚刚的事件，在「行为」页看到漏斗计数增长，在「归因对比」页查看四个模型的差异与解释卡片。

## 用 AI Agent 安装

把下面任意一段提示词复制给 AI 编程 agent。提示词 1 在运行服务的机器上执行；提示词 2 在目标网站仓库里执行。把 `<...>` 换成你自己的信息。

**提示词 1——下载并启动 TraceLens**

```text
在本机安装并启动 TraceLens（仅需 Python 3.12+，零依赖、不用 pip install）：有代码在 <本地路径> 就进入，否则 git clone https://github.com/D-ZOUYI/TraceLens.git TraceLens && cd TraceLens。
后台运行 python scripts/run.py serve --port 8787 --demo-port 8788 --tz Asia/Shanghai（可选先 simulate；不要 reset 或改源码）。
验收 curl http://127.0.0.1:8787/api/status 有 JSON、/ 与 /lens.js 可访问；报告目录、数据库路径、采集端点与脚本地址；只监听 127.0.0.1，不暴露公网。
```

**提示词 2——接入自己的网站**

```text
把 TraceLens 分析接入当前网站：在公共模板先设 window.TRACELENS_CONFIG={endpoint:"<http://127.0.0.1:8787/g/collect>", site:"<MY-SITE，勿用 WL-DEMO>", region:"CN"}，再引入 <script src="<http://127.0.0.1:8787/lens.js>"></script>。
转化成功处只调一次 window.lens.track("signup",{plan:"pro"})，CTA 链接加 data-track 自动记 click（默认只统计 signup/purchase）。
打开网站无报错后查 /api/status 的 live 增长或看板「实时」页；只改网站代码、不传个人信息、不伪造请求；127.0.0.1 访客访问不到时提醒我换可访问地址。
```

占位符说明见 [docs/agent-install-prompt.md](docs/agent-install-prompt.md)。

## 界面截图

| 归因对比解释器 | 数据质量 |
| --- | --- |
| ![归因对比](docs/screenshots/dashboard-attribution.png) | ![数据质量](docs/screenshots/dashboard-quality.png) |
| **行为（漏斗）** | **周留存** |
| ![行为](docs/screenshots/dashboard-behavior.png) | ![留存](docs/screenshots/dashboard-retention.png) |

## 架构

```
演示站点 (:8788) --lens.js--> 采集服务 (:8787 /g/collect) --> SQLite
                                                                  |
                                     看板 (:8787) <-- 分析引擎 <--+
```

原始事件存入 SQLite，分析引擎据此派生会话表与日汇总，供看板与 JSON API 使用。数据流与模块职责详见 [docs/architecture.md](docs/architecture.md)。

## 目录结构

```
collector/   采集解析、SQLite 存储、HTTP 服务
analytics/   会话化、指标聚合、归因模型与解释器、指标口径
simulator/   合成日志生成器
snippet/     lens.js 采集脚本
dashboard/   看板前端（原生 HTML/CSS/JS）
demo_site/   演示站点
scripts/     run.py 命令行入口
tests/       单元测试与端到端测试
docs/        文档索引、架构、采集协议、指标口径、design/ 设计文档
```

## 命令

| 命令 | 作用 |
| --- | --- |
| `python scripts/run.py serve [--port 8787] [--demo-port 8788] [--tz UTC] [--open]` | 启动服务 |
| `python scripts/run.py simulate [--weeks 12] [--seed 42] [--tz UTC]` | 覆盖写入合成历史数据并重建派生表 |
| `python scripts/run.py reset` | 清空全部事件、派生数据与采集计数 |
| `python scripts/run.py rebuild [--tz UTC]` | 从原始事件重建会话表与日汇总 |
| `python scripts/run.py test` | 运行全部测试（等价于 `python -m unittest discover -s tests -v`） |

也可在「数据与口径」页直接点击按钮生成合成数据或清空事件。

## 文档

| 文档 | 内容 |
| --- | --- |
| [docs/README.md](docs/README.md) | 文档索引 |
| [docs/architecture.md](docs/architecture.md) | 数据流、模块职责、端口 |
| [docs/protocol.md](docs/protocol.md) | TraceLens 采集协议 v1（参数、事件、身份与会话、传输、存储） |
| [docs/metric-definitions.md](docs/metric-definitions.md) | 指标口径、漏斗、周留存、归因模型与解释器规则 |
| [docs/agent-install-prompt.md](docs/agent-install-prompt.md) | 用 AI Agent 安装与接入 TraceLens 的可复制提示词 |
| [docs/design/design.md](docs/design/design.md) | 产品设计文档 |
| [docs/performance.md](docs/performance.md) | 性能基准（112k 事件） |

## 测试与开发

```bash
python scripts/run.py test
```

CI 配置见 [.github/workflows/ci.yml](.github/workflows/ci.yml)。

可选的验证脚本：

- 性能基准（合成 52 周、112k 事件）：`python scripts/benchmark.py`，结果见 [docs/performance.md](docs/performance.md)。
- 真实浏览器端到端：需要 Node.js ≥ 22 与本机 Chrome/Edge，运行 `node scripts/e2e_browser.mjs`（自动起服务、无头浏览器点完演示站点漏斗并校验接口与看板）。

## 数据说明

- 所有分析数据均由本项目的演示站点与合成器自行产生，不上传任何外部服务。
- 不采集第三方站点数据，不包含任何个人数据。
- 看板与采集服务默认只监听 `127.0.0.1`。

## 贡献

见 [CONTRIBUTING.md](CONTRIBUTING.md)。变更记录见 [CHANGELOG.md](CHANGELOG.md)。

## 许可

[MIT](LICENSE)
