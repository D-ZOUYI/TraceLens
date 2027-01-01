<p align="center">
  <img src="dashboard/tracelens-mark.png" alt="" width="72" height="72">
</p>

<h1 align="center">TraceLens</h1>

<p align="center">Self-hosted web analytics that show where visitors come from and how they reach signup.</p>

<p align="center">
  <a href="README.zh-CN.md">简体中文</a> ·
  <a href="#quick-start">Quick start</a> ·
  <a href="#connect-your-website">Connect a site</a> ·
  <a href="docs/README.md">Documentation</a>
</p>

<p align="center">
  <a href="https://github.com/D-ZOUYI/TraceLens/actions/workflows/ci.yml"><img alt="CI" src="https://img.shields.io/github/actions/workflow/status/D-ZOUYI/TraceLens/ci.yml"></a>
  <img alt="Python 3.12+" src="https://img.shields.io/badge/python-3.12%2B-blue.svg">
  <a href="LICENSE"><img alt="MIT license" src="https://img.shields.io/github/license/D-ZOUYI/TraceLens"></a>
</p>

<p align="center">
  <img src="docs/screenshots/growth-overview.jpg" alt="TraceLens overview with KPI cards, a daily trend chart, and a signup funnel" width="1160"><br>
  <sub>TraceLens overview with simulated website traffic</sub>
</p>

TraceLens includes a browser tracker, an HTTP collector, a SQLite database, and a dashboard. The core runs locally with the Python standard library and plain HTML, CSS, and JavaScript. The dashboard and bundled demo use Simplified Chinese.

## What you can see

| View | What it answers |
| --- | --- |
| **Overview and funnel** | How visits, engagement, and signups changed. Inspect any day in the trend chart and see where sessions drop out of the signup funnel. |
| **Traffic and growth** | Which search engines, AI assistants, emails, social channels, and referring websites send traffic. Filter the channel chart, compare visitor location with platform market, and trace signups to their first recorded source. |
| **SEO and AI visibility** | Review Google and Bing indexing snapshots alongside keyword gaps, submission records, and site audits. Import access logs to see which pages AI assistants fetched and refresh the model radar from public catalogs. |
| **Attribution comparison** | How first touch, last touch, linear, and time decay assign credit across the same conversions, with an explanation of significant differences. |
| **Operations** | Inspect live events, weekly retention, and data quality. Edit funnel steps and conversion events in the dashboard. Saved changes rebuild the derived data. |

<p align="center">
  <img src="docs/screenshots/dashboard-growth.jpg" alt="Traffic channel distribution, a platform ranking, and first-source signup attribution" width="1160"><br>
  <sub>Channel breakdown and first-source signup attribution with simulated data</sub>
</p>

## Quick start

Use **Python 3.12+**. The demo uses its own SQLite file and seeds 12 weeks of synthetic events.

The default `UTC` time zone uses the standard library. If your system has no time zone data and you want a named zone such as `Asia/Shanghai`, run `python -m pip install tzdata`.

```bash
git clone https://github.com/D-ZOUYI/TraceLens.git
cd TraceLens
python scripts/run.py simulate --db data/demo.db
python scripts/run.py serve --db data/demo.db --site WL-DEMO
```

- Open the [dashboard](http://127.0.0.1:8787/) and select **模拟数据** (simulated data) to explore the sample trends and channels.
- Open the [demo site](http://127.0.0.1:8788/), follow a tagged source link, and complete a signup. The **实时** tab shows the events from that browser visit.

## Connect your website

Run `python scripts/run.py serve` to use the default `data/analytics.db`, or provide a separate file with `--db`. Put the collector behind your site's reverse proxy and give visitors an HTTPS URL for `/lens.js` and `/g/collect`. The service listens on `127.0.0.1` by default.

Use a separate database per site. To bind a production database on startup, run `python scripts/run.py serve --db data/my-site.db --site MY-SITE` and use the same `site` in the tracker. Keep the demo site on its own database.

Back up your SQLite database before upgrading. If it already contains live events and has no site binding, supply its original site ID with `--site` on first startup. Enable demo tracking on a separate database with `--site WL-DEMO`. See the [v0.4.0 changelog](CHANGELOG.md) for log provenance and model cache upgrade steps.

Add the tracker to your site's shared template. Set `site` and replace the example host with your collector URL.

```html
<script>
  window.TRACELENS_CONFIG = {
    endpoint: "https://analytics.example.com/g/collect",
    site: "MY-SITE"
  };
</script>
<script src="https://analytics.example.com/lens.js" defer></script>
```

After a signup succeeds, call `window.lens.track("signup")` once. For email links, use `utm_medium=email` and give each campaign a `utm_source`. The dashboard uses UTM tags and browser referrers to classify traffic. Country data can come from a trusted proxy header or your own site configuration.

| Data source | How to load it |
| --- | --- |
| Website visits, events, and signup attribution | `lens.js` and `/g/collect` |
| Crawler requests and AI assistant page fetches | `python scripts/run.py import-crawlers access.ndjson` |
| Google/Bing indexing, keyword gaps, site audits, and model coverage | `python scripts/run.py import-seo seo-snapshot.json` |
| Recent public AI models | `python scripts/run.py refresh-models`, which fetches catalogs from models.dev and OpenRouter |

Browser events measure visits from AI sources. Access logs record which pages assistants fetched. SEO figures come from the snapshots you import. See the [growth data guide](docs/growth-data.md) for formats, trusted country headers, and import examples.

## How it works

```text
Website → lens.js → /g/collect → SQLite events
                                   ↓
                           Sessions and daily rollups → Dashboard and JSON API
```

The collector deduplicates event IDs, and sessions are derived on the server so late and out-of-order events can be included. Reports support site time zones and comparison periods. The **数据质量** tab surfaces missing fields, delayed events, suspected bots, and differences between browser and server sessions. [Architecture](docs/architecture.md) · [Metric definitions](docs/metric-definitions.md)

## Development

```bash
python scripts/run.py test
node scripts/e2e_browser.mjs
```

The browser test requires Node.js 22+ and a local Chrome or Edge installation. Run `python scripts/run.py --help` for the full CLI, including simulation, rebuild, and import commands.

[Documentation](docs/README.md) · [Collection protocol](docs/protocol.md) · [Agent setup](docs/agent-install-prompt.md) · [Contributing](CONTRIBUTING.md) · [Changelog](CHANGELOG.md) · [MIT license](LICENSE)
