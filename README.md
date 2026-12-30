<p align="center">
  <a href="README.zh-CN.md">简体中文</a> | <b>English</b>
</p>

<h1 align="center">TraceLens</h1>

<p align="center">
  <i>Lightweight, self-hosted web analytics with an explainable attribution comparison engine — zero dependencies, runs offline.</i>
</p>

<p align="center">
  <a href="#quick-start">Quick Start</a> ·
  <a href="#features">Features</a> ·
  <a href="#architecture">Architecture</a> ·
  <a href="docs/README.md">Docs</a> ·
  <a href="CHANGELOG.md">Changelog</a> ·
  <a href="CONTRIBUTING.md">Contributing</a>
</p>

<p align="center">
  <a href="https://github.com/D-ZOUYI/TraceLens/actions/workflows/ci.yml"><img alt="CI" src="https://img.shields.io/github/actions/workflow/status/D-ZOUYI/TraceLens/ci.yml" /></a>
  <a href="LICENSE"><img alt="License: MIT" src="https://img.shields.io/github/license/D-ZOUYI/TraceLens" /></a>
  <img alt="Python 3.12+" src="https://img.shields.io/badge/python-3.12%2B-blue.svg" />
  <img alt="Zero dependencies" src="https://img.shields.io/badge/dependencies-zero-brightgreen.svg" />
  <img alt="Self-hosted" src="https://img.shields.io/badge/deployment-self--hosted-informational.svg" />
</p>

<p align="center">
  <img src="docs/screenshots/dashboard-overview.png" alt="TraceLens dashboard overview" width="900" />
</p>

TraceLens is a lightweight, self-hosted web analytics tool that ships the whole pipeline in one repository: a tracking script, a collector service, SQLite storage, an analytics engine, and a dashboard. It has zero third-party dependencies and runs completely offline. Its centerpiece is the **Attribution Comparison Explainer** — it computes four attribution models side by side for the same set of conversions and automatically explains why a channel is over- or under-valued.

## Why TraceLens?

- **Explainable attribution, not just numbers** — compare first-touch, last-touch, linear, and position-based models on the same conversions, with plain-language cards explaining the gaps between channels.
- **Trustworthy data by design** — idempotent event IDs, server-authoritative sessionization that tolerates late and out-of-order events, materialized daily rollups, site timezones, period-over-period comparison, and a dedicated data quality page.
- **Zero dependencies, fully offline** — Python 3.12 standard library only. No pip install, no external services, no cloud account. All data stays in a local SQLite file.
- **Configurable without code** — funnel steps and conversion events are edited from the dashboard and stored in SQLite; derived data rebuilds automatically.

## Features

**Collection**

- Self-hosted tracking script `snippet/lens.js`: client ID (`_wl` cookie), sessions (30-minute timeout / source change), automatic `session_start` / `page_view` / `user_engagement` / `scroll` / `click` events, `sendBeacon` reporting.
- Collector service `POST/GET /g/collect` with SQLite storage, CORS, and parameter validation.

**Dashboard**

- Overview (with period-over-period change), Realtime, Acquisition, Behavior (funnel), Weekly retention, **Attribution Comparison**, Data Quality, and Data & Definitions.
- Funnel and conversion events configurable on the Data & Definitions page (stored in SQLite; saving rebuilds derived data automatically). Funnel steps, the attribution conversion dropdown, conversion rate, and metric notes update together.

**Reliability & data quality**

- Event `eid` idempotent deduplication, server-authoritative sessionization (safe for late / out-of-order events), materialized daily rollups, site timezone (`--tz`, default UTC), comparison periods.
- `/api/quality` and the Data Quality page: collection conservation, missing-field rates, arrival delay, bot flags, session divergence.

**Demo & simulation**

- Demo site with UTM channel entry points and conversion pages for real end-to-end collection.
- Seeded 12-week multi-touch log generator (`simulate`) for reproducible demos.

## Quick start

Requirements: **Python 3.12+** (standard library only).

```bash
# 1) (Optional) Seed 12 weeks of synthetic history
python scripts/run.py simulate

# 2) Start the dashboard (:8787) and demo site (:8788)
python scripts/run.py serve
```

Open:

- Dashboard: <http://127.0.0.1:8787/>
- Demo site: <http://127.0.0.1:8788/>

On the demo site, pick a channel on the home page to enter the pricing page → click "立即注册" → on the success page click "去结算". Back in the dashboard, the Realtime page shows the events you just generated, the Behavior page shows the funnel counts grow, and the Attribution Comparison page shows the differences between the four models with explanation cards.

## Install with an AI agent

Copy one of these prompts to an AI coding agent. Prompt 1 runs TraceLens on the machine that hosts it; prompt 2 integrates tracking into your website's repository. Replace the `<...>` placeholders with your own values.

**Prompt 1 — download and start TraceLens**

```text
在本机安装并启动 TraceLens（仅需 Python 3.12+，零依赖、不用 pip install）：有代码在 <本地路径> 就进入，否则 git clone https://github.com/D-ZOUYI/TraceLens.git TraceLens && cd TraceLens。
后台运行 python scripts/run.py serve --port 8787 --demo-port 8788 --tz Asia/Shanghai（可选先 simulate；不要 reset 或改源码）。
验收 curl http://127.0.0.1:8787/api/status 有 JSON、/ 与 /lens.js 可访问；报告目录、数据库路径、采集端点与脚本地址；只监听 127.0.0.1，不暴露公网。
```

**Prompt 2 — integrate into your website**

```text
把 TraceLens 分析接入当前网站：在公共模板先设 window.TRACELENS_CONFIG={endpoint:"<http://127.0.0.1:8787/g/collect>", site:"<MY-SITE，勿用 WL-DEMO>", region:"CN"}，再引入 <script src="<http://127.0.0.1:8787/lens.js>"></script>。
转化成功处只调一次 window.lens.track("signup",{plan:"pro"})，CTA 链接加 data-track 自动记 click（默认只统计 signup/purchase）。
打开网站无报错后查 /api/status 的 live 增长或看板「实时」页；只改网站代码、不传个人信息、不伪造请求；127.0.0.1 访客访问不到时提醒我换可访问地址。
```

See [docs/agent-install-prompt.md](docs/agent-install-prompt.md) for placeholder details.

## Screenshots

| Attribution Comparison Explainer | Data Quality |
| --- | --- |
| ![Attribution comparison](docs/screenshots/dashboard-attribution.png) | ![Data quality](docs/screenshots/dashboard-quality.png) |
| **Behavior (funnel)** | **Weekly retention** |
| ![Behavior funnel](docs/screenshots/dashboard-behavior.png) | ![Weekly retention](docs/screenshots/dashboard-retention.png) |

## Architecture

```
Demo site (:8788) --lens.js--> Collector (:8787 /g/collect) --> SQLite
                                                                  |
                                        Dashboard (:8787) <-- Analytics engine
```

Raw events are stored in SQLite; the analytics engine derives the session table and daily rollups, which power the dashboard and JSON APIs. See [docs/architecture.md](docs/architecture.md) for data flow and module responsibilities.

## Repository layout

```
collector/   collection parsing, SQLite storage, HTTP service
analytics/   sessionization, metric aggregation, attribution models & explainer, metric definitions
simulator/   synthetic log generator
snippet/     lens.js tracking script
dashboard/   dashboard frontend (vanilla HTML/CSS/JS)
demo_site/   demo site
scripts/     run.py CLI entry point
tests/       unit and end-to-end tests
docs/        docs index, architecture, collection protocol, metric definitions, design/ documents
```

## CLI

| Command | Description |
| --- | --- |
| `python scripts/run.py serve [--port 8787] [--demo-port 8788] [--tz UTC] [--open]` | Start the services |
| `python scripts/run.py simulate [--weeks 12] [--seed 42] [--tz UTC]` | Overwrite synthetic history and rebuild derived tables |
| `python scripts/run.py reset` | Clear all events, derived data, and collection counters |
| `python scripts/run.py rebuild [--tz UTC]` | Rebuild the session table and daily rollups from raw events |
| `python scripts/run.py test` | Run the full test suite (same as `python -m unittest discover -s tests -v`) |

You can also generate synthetic data or clear events with buttons on the Data & Definitions page.

## Documentation

| Document | Contents |
| --- | --- |
| [docs/README.md](docs/README.md) | Documentation index |
| [docs/architecture.md](docs/architecture.md) | Data flow, module responsibilities, ports |
| [docs/protocol.md](docs/protocol.md) | TraceLens collection protocol v1 (parameters, events, identity & sessions, transport, storage) |
| [docs/metric-definitions.md](docs/metric-definitions.md) | Metric definitions, funnels, weekly retention, attribution models and explainer rules |
| [docs/agent-install-prompt.md](docs/agent-install-prompt.md) | Copy-paste prompts for installing and integrating TraceLens with an AI agent |
| [docs/design/design.md](docs/design/design.md) | Product design document |
| [docs/performance.md](docs/performance.md) | Performance benchmark (112k events) |

## Testing & development

```bash
python scripts/run.py test
```

CI configuration: [.github/workflows/ci.yml](.github/workflows/ci.yml).

Optional verification scripts:

- Performance benchmark (52 weeks synthetic, 112k events): `python scripts/benchmark.py`, results in [docs/performance.md](docs/performance.md).
- Real-browser end-to-end: requires Node.js ≥ 22 and a local Chrome/Edge; run `node scripts/e2e_browser.mjs` (starts the services, drives the demo-site funnel in a headless browser, and verifies APIs and dashboard).

## Data & privacy

- All analytics data is produced by the bundled demo site and simulator; nothing is uploaded to external services.
- No third-party site data is collected and no personal data is included.
- The dashboard and collector listen only on `127.0.0.1` by default.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Changes are tracked in [CHANGELOG.md](CHANGELOG.md).

## License

[MIT](LICENSE)
