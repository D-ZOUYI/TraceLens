#!/usr/bin/env node
// Real-browser end-to-end check: drives Chrome/Edge headless over CDP through the
// demo site funnel, then verifies collector API numbers and dashboard rendering.
// Usage: node scripts/e2e_browser.mjs [--api-port 8797] [--demo-port 8798]
import { spawn, spawnSync } from "node:child_process";
import { existsSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(__dirname, "..");

function arg(name, fallback) {
  const i = process.argv.indexOf("--" + name);
  return i >= 0 && process.argv[i + 1] ? process.argv[i + 1] : fallback;
}
const API_PORT = Number(arg("api-port", "8797"));
const DEMO_PORT = Number(arg("demo-port", "8798"));
const API = `http://127.0.0.1:${API_PORT}`;
const DEMO = `http://127.0.0.1:${DEMO_PORT}`;
// Use a desktop visitor UA for document requests and unload beacons alike.
const VISITOR_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/130.0.0.0 Safari/537.36";

function findBrowser() {
  const candidates = [
    process.env.CHROME_PATH,
    "C:/Program Files/Google/Chrome/Application/chrome.exe",
    "C:/Program Files (x86)/Google/Chrome/Application/chrome.exe",
    "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
    "C:/Program Files/Microsoft/Edge/Application/msedge.exe",
    "/usr/bin/google-chrome",
    "/usr/bin/chromium",
    "/usr/bin/chromium-browser",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
  ].filter(Boolean);
  for (const c of candidates) if (existsSync(c)) return c;
  throw new Error("No Chrome/Edge found; set CHROME_PATH");
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function waitForHttp(url, timeoutMs = 20000) {
  const start = Date.now();
  while (Date.now() - start < timeoutMs) {
    try {
      const res = await fetch(url);
      if (res.ok) return;
    } catch (e) {}
    await sleep(150);
  }
  throw new Error("Server not ready: " + url);
}

class CDP {
  constructor(wsUrl) {
    this.ws = new WebSocket(wsUrl);
    this.id = 0;
    this.pending = new Map();
    this.ready = new Promise((resolve, reject) => {
      this.ws.addEventListener("open", resolve);
      this.ws.addEventListener("error", (e) => reject(new Error("WebSocket error")));
    });
    this.ws.addEventListener("message", (ev) => {
      let msg;
      try { msg = JSON.parse(ev.data); } catch (e) { return; }
      if (msg.id && this.pending.has(msg.id)) {
        const { resolve, reject } = this.pending.get(msg.id);
        this.pending.delete(msg.id);
        if (msg.error) reject(new Error(msg.error.message || JSON.stringify(msg.error)));
        else resolve(msg.result);
      }
    });
  }
  send(method, params = {}, sessionId) {
    const id = ++this.id;
    const payload = { id, method, params };
    if (sessionId) payload.sessionId = sessionId;
    return new Promise((resolve, reject) => {
      this.pending.set(id, { resolve, reject });
      this.ws.send(JSON.stringify(payload));
    });
  }
  close() { try { this.ws.close(); } catch (e) {} }
}

async function launchBrowser() {
  const exe = findBrowser();
  const profile = mkdtempSync(path.join(tmpdir(), "tracelens-e2e-"));
  const proc = spawn(exe, [
    "--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check",
    "--disable-extensions", "--disable-background-networking", "--disable-sync",
    `--user-agent=${VISITOR_AGENT}`,
    "--remote-debugging-port=0", `--user-data-dir=${profile}`, "about:blank",
  ], { stdio: ["ignore", "ignore", "pipe"] });
  const wsUrl = await new Promise((resolve, reject) => {
    let buf = "";
    const timer = setTimeout(() => reject(new Error("Browser did not report DevTools endpoint")), 20000);
    proc.stderr.on("data", (chunk) => {
      buf += chunk.toString();
      const m = buf.match(/DevTools listening on (ws:\/\/[^\s]+)/);
      if (m) { clearTimeout(timer); resolve(m[1]); }
    });
    proc.on("exit", (code) => { clearTimeout(timer); reject(new Error("Browser exited early: " + code)); });
  });
  return { proc, wsUrl, profile };
}

async function main() {
  const tmpDbDir = mkdtempSync(path.join(tmpdir(), "tracelens-e2e-db-"));
  const dbPath = path.join(tmpDbDir, "e2e.db");
  const server = spawn("python", ["scripts/run.py", "serve", "--db", dbPath, "--site", "WL-DEMO", "--tz", "UTC",
    "--port", String(API_PORT), "--demo-port", String(DEMO_PORT)],
    { cwd: ROOT, stdio: "ignore" });
  let browser = null;
  const results = [];
  const check = (name, ok, detail = "") => {
    results.push({ name, ok });
    console.log(`${ok ? "PASS" : "FAIL"}  ${name}${detail ? "  — " + detail : ""}`);
  };
  try {
    await waitForHttp(API + "/api/status");
    browser = await launchBrowser();
    const cdp = new CDP(browser.wsUrl);
    await cdp.ready;
    const { targetId } = await cdp.send("Target.createTarget", { url: "about:blank" });
    const { sessionId } = await cdp.send("Target.attachToTarget", { targetId, flatten: true });
    await cdp.send("Page.enable", {}, sessionId);
    await cdp.send("Runtime.enable", {}, sessionId);

    const evaluate = async (expression) => {
      const res = await cdp.send("Runtime.evaluate",
        { expression, returnByValue: true, awaitPromise: true }, sessionId);
      if (res.exceptionDetails) throw new Error("JS error: " + JSON.stringify(res.exceptionDetails));
      return res.result ? res.result.value : undefined;
    };
    const waitUntil = async (expr, timeoutMs = 10000) => {
      const start = Date.now();
      while (Date.now() - start < timeoutMs) {
        try { if (await evaluate(expr)) return true; } catch (e) {}
        await sleep(100);
      }
      return false;
    };
    const go = async (url, pathname) => {
      await cdp.send("Page.navigate", { url }, sessionId);
      const ok = await waitUntil(`document.readyState === "complete" && location.pathname === ${JSON.stringify(pathname)}`);
      if (!ok) throw new Error("Navigation failed: " + url);
    };

    // --- Connection status only changes when the browser sends live events. ---
    await go(API + "/", "/");
    await evaluate(`document.querySelector('[data-tab="data"]').click()`);
    const connectionIs = (last, pageView, signup) => waitUntil(`
      document.querySelector('#collection-site')?.textContent.includes('WL-DEMO') &&
      document.querySelector('#collection-last-received')?.textContent.includes(${JSON.stringify(last)}) &&
      document.querySelector('#collection-page-view')?.textContent === ${JSON.stringify(pageView)} &&
      document.querySelector('#collection-signup')?.textContent === ${JSON.stringify(signup)}`, 1500);
    check("connection status shows the bound site without any live events", await connectionIs("暂无实际采集", "尚未收到", "尚未收到"));
    await fetch(API + "/api/simulate", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ weeks: 1, seed: 42 }) });
    await evaluate(`document.querySelector('#collection-refresh')?.click()`);
    check("simulated traffic cannot mark the site as collecting", await waitUntil(`
      /合成 [1-9]/.test(document.querySelector('#data-status').textContent)`, 1500) &&
      await connectionIs("暂无实际采集", "尚未收到", "尚未收到"));

    const sendLive = (eventName) => evaluate(`fetch('/g/collect', {
      method:'POST', headers:{'Content-Type':'application/json'},
      body: JSON.stringify({ tid:'WL-DEMO', cid:'connection-check', en:${JSON.stringify(eventName)}, _ts:1767225600000 })
    }).then(response => response.status)`);
    for (const [eventName, signup] of [["page_view", "尚未收到"], ["signup", "已收到"]]) {
      const accepted = await sendLive(eventName);
      const status = await (await fetch(API + "/api/status")).json();
      await evaluate(`document.querySelector('#collection-refresh')?.click()`);
      check(`connection status shows a received ${eventName} and the server reception time`, accepted === 204 &&
        await connectionIs("UTC", "已收到", signup) && await waitUntil(`
          document.querySelector('#collection-last-received time')?.dateTime === ${JSON.stringify(status.collection?.last_received_at)}`, 1500));
    }
    await fetch(API + "/api/reset", { method: "POST" });

    // --- Walk the demo funnel with real clicks ---
    await go(DEMO + "/", "/");
    await evaluate(`document.querySelector('[data-track="entry_xhs"]').click()`);
    check("click entry_xhs navigates to pricing", await waitUntil(`location.pathname === "/pricing" && document.readyState === "complete"`));
    await evaluate(`document.querySelector('[data-track="signup_cta"]').click()`);
    check("click signup_cta navigates to signup-success", await waitUntil(`location.pathname === "/signup-success" && document.readyState === "complete"`));
    await evaluate(`document.querySelector('[data-track="checkout_cta"]').click()`);
    check("click checkout_cta navigates to checkout-success", await waitUntil(`location.pathname === "/checkout-success" && document.readyState === "complete"`));
    await sleep(1500); // let sendBeacon requests settle

    const api = async (p) => (await fetch(API + p)).json();
    const status = await api("/api/status");
    check("collector received live events", status.live >= 8, `live=${status.live}`);
    check("the demo tracker binds the database to its site", status.site === "WL-DEMO", `site=${status.site}`);
    const events = await api("/api/events?limit=100");
    const names = [...new Set(events.events.map((e) => e.event_name))];
    for (const need of ["session_start", "page_view", "click", "signup", "purchase"]) {
      check(`event captured: ${need}`, names.includes(need));
    }
    check("events carry event_id", events.events.some((e) => !!e.event_id));
    const ov = await api("/api/overview");
    check("overview pv >= 4", ov.kpis.pv >= 4, `pv=${ov.kpis.pv}`);
    check("overview conversions >= 2", ov.kpis.conversions >= 2, `conversions=${ov.kpis.conversions}`);
    const beh = await api("/api/behavior");
    const funnel = beh.funnel.map((s) => s.count);
    check("funnel 3 steps matched", funnel[0] >= 1 && funnel[1] >= 1 && funnel[2] >= 1, `counts=${funnel.join("/")}`);
    const attr = await api("/api/attribution?event=signup");
    check("attribution conversions >= 1", attr.conversions >= 1, `conversions=${attr.conversions}`);
    const q = await api("/api/quality");
    check("quality conservation ok", q.ingestion.conservation_ok === true, JSON.stringify(q.ingestion));

    // --- Dashboard renders in a real browser ---
    await go(API + "/", "/");
    const dashText = await evaluate(`document.body.innerText`);
    check("dashboard renders title", dashText.includes("TraceLens") && dashText.includes("概览"));
    check("growth overview renders actual metrics", await waitUntil(
      `Number(document.querySelector('#ov-kpis .kpi-val')?.textContent) > 0 && document.querySelectorAll('#ov-funnel .funnel-step').length === 3`));
    check("overview explains a zero comparison baseline", await evaluate(
      `document.querySelector('#ov-kpis .kpi').textContent.includes('上期无基数') &&
      !document.querySelector('#ov-kpis').textContent.includes('+100%')`));
    check("dashboard loads the custom mark", await waitUntil(`document.querySelector('.brand-mark').naturalWidth > 0`));
    const chartSelection = await evaluate(`(() => {
      const plot = document.querySelector('#ov-chart [role="slider"]');
      plot.focus();
      plot.dispatchEvent(new KeyboardEvent('keydown', {key: 'Home'}));
      return { index: plot.getAttribute('aria-valuenow'), readout: document.querySelector('#ov-chart time').dateTime };
    })()`);
    check("trend date can be read with the keyboard", chartSelection.index === "1" &&
      chartSelection.readout === (await api("/api/growth/overview")).range.from);
    await cdp.send("Emulation.setDeviceMetricsOverride", { width: 390, height: 844, deviceScaleFactor: 1, mobile: true }, sessionId);
    const mobileChart = `(() => {
      const chart = document.querySelector('#ov-chart');
      const dates = [...chart.querySelectorAll('text[text-anchor="middle"]')];
      return { width: innerWidth, dates: dates.length, labelHeight: dates[0]?.getBoundingClientRect().height,
        overflow: document.documentElement.scrollWidth > innerWidth, date: chart.querySelector('time')?.dateTime };
    })()`;
    const mobileReady = await waitUntil(`(() => {
      const layout = ${mobileChart};
      return layout.width === 390 && layout.dates >= 2 && layout.dates <= 4 && layout.labelHeight >= 11 && !layout.overflow;
    })()`, 2500);
    const mobileLayout = await evaluate(mobileChart);
    check("mobile trend labels remain readable and preserve the selected date", mobileReady &&
      mobileLayout.date === chartSelection.readout, JSON.stringify(mobileLayout));
    await cdp.send("Emulation.clearDeviceMetricsOverride", {}, sessionId);
    await evaluate(`document.querySelector('[data-tab="acquisition"]').click()`);
    const growthReport = await api("/api/growth");
    const growthReady = await waitUntil(
      `document.querySelector('#acq-channel-bars').innerText.includes('小红书') && document.querySelector('#acq-first').innerText.includes('直接访问')`);
    check("source and registration data reach growth UI", growthReady && growthReport.kpis?.signups === 1);
    await evaluate(`document.querySelector('#channel-modes [data-channel="social"]').click()`);
    check("channel chart filters the ranking", await waitUntil(`document.querySelector('#acq-channel-title').textContent.includes('社交') &&
      document.querySelector('#acq-channel-bars .bar-row').innerText.includes('小红书') &&
      !document.querySelector('#acq-channel-bars').innerText.includes('直接访问')`));
    await evaluate(`document.querySelector('[data-region="source"]').click()`);
    check("platform market is independent from visitor country", await waitUntil(
      `document.querySelector('#acq-regions th').textContent === '平台归属'`));
    await evaluate(`document.querySelector('[data-days="7"]').click()`);
    check("7-day preset updates the data range", await waitUntil(`(() => {
      const [from, to] = document.querySelector('#acq-range').textContent.split(' 至 ');
      return to && Date.parse(to.slice(0, 10)) - Date.parse(from) === 6 * 86400000;
    })()`));
    await evaluate(`document.querySelector('[data-tab="seo"]').click()`);
    check("SEO distinguishes missing data from zero", await waitUntil(
      `document.querySelector('#seo-google').innerText.includes('等待 Google 收录快照')`));
    await evaluate(`document.querySelector('[data-tab="quality"]').click()`);
    await sleep(600);
    const qText = await evaluate(`document.querySelector('#tab-quality').innerText`);
    check("dashboard quality tab renders", qText.includes("数据质量") && qText.includes("采集守恒"));
    await evaluate(`document.querySelector('[data-tab="attribution"]').click()`);
    await sleep(600);
    const aText = await evaluate(`document.querySelector('#tab-attribution').innerText`);
    check("dashboard attribution tab renders", aText.includes("归因对比解释器") && aText.includes("模型并排对比"));
    await evaluate(`document.querySelector('#attr-direct').click(); document.querySelector('#attr-run').click()`);
    check("clearing Include Direct updates summary and channel credit", await waitUntil(`
      document.querySelector('#attr-summary').innerText.includes('不包含 Direct') &&
      ![...document.querySelectorAll('#attr-table tbody td:first-child')].some(cell => cell.textContent === 'Direct')`, 3500));
    await evaluate(`document.querySelector('#attr-direct').click(); document.querySelector('#attr-run').click()`);
    check("re-enabling Include Direct restores the channel", await waitUntil(`
      !document.querySelector('#attr-summary').innerText.includes('不包含 Direct') &&
      [...document.querySelectorAll('#attr-table tbody td:first-child')].some(cell => cell.textContent === 'Direct')`));

    let olderAttributionRequest;
    const holdOlderAttribution = ({ data }) => {
      const message = JSON.parse(data);
      if (message.method !== "Fetch.requestPaused" || message.sessionId !== sessionId) return;
      const { request, requestId } = message.params;
      if (new URL(request.url).searchParams.get("include_direct") === "0") olderAttributionRequest = requestId;
      else void cdp.send("Fetch.continueRequest", { requestId }, sessionId);
    };
    const attributionArrived = (includeDirect) => waitUntil(`performance.getEntriesByType('resource').some(e =>
      e.name.includes('/api/attribution?') && new URL(e.name).searchParams.get('include_direct') === '${includeDirect}')`);
    cdp.ws.addEventListener("message", holdOlderAttribution);
    await cdp.send("Fetch.enable", { patterns: [{ urlPattern: `${API}/api/attribution?*` }] }, sessionId);
    try {
      await evaluate(`performance.clearResourceTimings(); document.querySelector('#attr-direct').click(); document.querySelector('#attr-run').click()`);
      for (let i = 0; i < 40 && !olderAttributionRequest; i++) await sleep(50);
      if (!olderAttributionRequest) throw new Error("Older attribution request did not pause");
      await evaluate(`document.querySelector('#attr-direct').click(); document.querySelector('#attr-run').click()`);
      if (!await attributionArrived("1")) throw new Error("Latest attribution request did not complete");
      await cdp.send("Fetch.continueRequest", { requestId: olderAttributionRequest }, sessionId);
      if (!await attributionArrived("0")) throw new Error("Older attribution request did not complete");
      check("last attribution response cannot overwrite a newer Direct selection", await evaluate(`
        new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(() => resolve(
          document.querySelector('#attr-direct').checked && !document.querySelector('#attr-summary').textContent.includes('不包含 Direct') &&
          [...document.querySelectorAll('#attr-table tbody td:first-child')].some(cell => cell.textContent === 'Direct')
        ))))`));
    } finally {
      await cdp.send("Fetch.disable", {}, sessionId);
      cdp.ws.removeEventListener("message", holdOlderAttribution);
    }

    // --- Example templates: fill + save + behavior title follows ---
    await evaluate(`document.querySelector('[data-tab="data"]').click()`);
    await sleep(900);
    const tplCount = await evaluate(`document.querySelectorAll('#cfg-templates .tpl-btn').length`);
    check("config templates rendered", tplCount >= 3, `templates=${tplCount}`);
    await evaluate(`document.querySelector('#cfg-templates .tpl-btn[data-tpl="registration"]').click()`);
    await sleep(200);
    await evaluate(`document.querySelector('#cfg-save').click()`);
    const savedOk = await waitUntil(`document.querySelector('#cfg-msg').innerText.includes("已保存并重建")`, 8000);
    check("template apply + save succeeds", savedOk, await evaluate(`document.querySelector('#cfg-msg').innerText`));
    await evaluate(`document.querySelector('[data-tab="behavior"]').click()`);
    await sleep(900);
    const behTitle = await evaluate(`document.querySelector('#beh-funnel-title').innerText`);
    check("behavior funnel title follows template", behTitle.includes("新客首访 → 注册转化"), behTitle);

    await fetch(API + "/api/simulate", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ weeks: 1, seed: 42 }) });
    const scopedSites = await Promise.all(["live", "simulated", "all"].map(source => api("/api/growth?source_type=" + source)));
    await go(API + "/", "/");
    await waitUntil(`document.querySelector('#ov-kpis .kpi-val')?.offsetWidth > 0`);
    await evaluate(`document.querySelector('[data-tab="acquisition"]').click()`);
    const scopeReady = await waitUntil(`document.querySelector('#data-scope')?.value === 'live' &&
      !document.querySelector('#data-scope').disabled`, 3000);
    check("mixed database defaults to collected traffic in the dashboard", scopeReady && await waitUntil(`
      Number(document.querySelector('#acq-kpis .kpi-val')?.textContent.replaceAll(',', '')) === ${scopedSites[0].kpis.sessions}`));
    if (scopeReady) {
      const selectSource = (scope) => evaluate(`(() => {
        const picker = document.querySelector('#data-scope');
        picker.value = ${JSON.stringify(scope)};
        picker.dispatchEvent(new Event('change', { bubbles: true }));
      })()`);
      for (const [scope, index] of [["simulated", 1], ["all", 2]]) {
        await selectSource(scope);
        check(`${scope} traffic updates the visible count`, await waitUntil(`
          Number(document.querySelector('#acq-kpis .kpi-val')?.textContent.replaceAll(',', '')) === ${scopedSites[index].kpis.sessions}`));
      }
      const snapshotFile = path.join(tmpDbDir, "seo.json");
      for (const [scope, indexed] of [["live", 4], ["simulated", 9]]) {
        writeFileSync(snapshotFile, JSON.stringify({ as_of: "2026-12-01", google: { indexed, checked: 10 } }));
        const imported = spawnSync("python", ["scripts/run.py", "import-seo", snapshotFile, "--db", dbPath, "--source-type", scope],
          { cwd: ROOT, encoding: "utf-8", timeout: 10000 });
        if (imported.status !== 0) throw new Error(imported.stderr || "SEO fixture import failed");
      }
      await evaluate(`document.querySelector('[data-tab="seo"]').click()`);
      for (const [scope, label, indexed] of [["simulated", "模拟数据", 9], ["live", "实际数据", 4]]) {
        await selectSource(scope);
        check(`SEO shows ${scope} snapshot and labels its provenance`, await waitUntil(`
          document.querySelector('#seo-google progress')?.value === ${indexed} &&
          document.querySelector('#seo-kpis .kpi').innerText.includes(${JSON.stringify(label)})`));
      }
    }

    // --- All reports use the selected window, even if their latest source records differ. ---
    await fetch(API + "/api/reset", { method: "POST" });
    const taggedSignup = await fetch(API + "/g/collect", {
      method: "POST", headers: { "Content-Type": "application/json", "User-Agent": "Mozilla/5.0" },
      body: JSON.stringify({ tid: "WL-DEMO", cid: "range-visitor", en: "signup", _ts: Date.parse("2025-12-01T09:00:00Z") }),
    });
    if (!taggedSignup.ok) throw new Error("Date-range signup fixture failed");
    const importCrawler = (day, source) => {
      const file = path.join(tmpDbDir, "range-crawler.ndjson");
      writeFileSync(file, JSON.stringify({ id: day, timestamp: `${day}T12:00:00Z`, path: "/guide", user_agent: "Googlebot/2.1" }));
      const result = spawnSync("python", ["scripts/run.py", "import-crawlers", file, "--db", dbPath, "--source-type", source],
        { cwd: ROOT, encoding: "utf-8", timeout: 10000 });
      if (result.status !== 0) throw new Error(result.stderr || "Date-range crawler fixture failed");
    };
    importCrawler("2025-12-10", "live");
    importCrawler("2025-12-12", "simulated");
    await go(API + "/", "/");
    const openReport = (tab) => evaluate(`document.querySelector('[data-tab="${tab}"]').click()`);
    const rangeVisible = (id) => waitUntil(`(() => {
      const heading = document.querySelector('${id}');
      return heading?.offsetWidth > 0 && heading.textContent.includes('2025-12-06') && heading.textContent.includes('2025-12-12');
    })()`, 2000);
    await waitUntil(`!document.querySelector('#data-scope').disabled`);
    await openReport("realtime");
    await evaluate(`(() => {
      const picker = document.querySelector('#data-scope');
      picker.value = 'all';
      picker.dispatchEvent(new Event('change', { bubbles: true }));
    })()`);
    await openReport("quality");
    await evaluate(`document.querySelector('[data-days="7"]').click()`);
    check("quality applies seven days after a source change in realtime", await rangeVisible("#q-range") &&
      await evaluate(`document.querySelector('#q-cards .kpi-val').textContent === '0.0%'`));

    importCrawler("2025-12-20", "live");
    for (const [tab, heading] of [["overview", "#ov-range"], ["acquisition", "#acq-range"],
                                 ["behavior", "#beh-range"], ["attribution", "#attr-summary"]]) {
      await openReport(tab);
      check(`${tab} keeps the same seven-day window after new crawler data`, await rangeVisible(heading));
    }

    // A browser can remain online while the collector drops a request.
    let failedSignupId;
    const interruptCollector = ({ data }) => {
      const message = JSON.parse(data);
      if (message.method !== "Fetch.requestPaused" || message.sessionId !== sessionId) return;
      const { requestId, request } = message.params;
      const fields = new URLSearchParams(request.postData || new URL(request.url).search);
      if (fields.get("en") === "signup" && fields.get("ep.plan") === "retry-regression") {
        failedSignupId ||= fields.get("eid");
      }
      void cdp.send("Fetch.failRequest", { requestId, errorReason: "ConnectionReset" }, sessionId);
    };
    cdp.ws.addEventListener("message", interruptCollector);
    await cdp.send("Fetch.enable", { patterns: [{ urlPattern: `${API}/g/collect*` }] }, sessionId);
    let pendingSignup;
    const savedLocally = () => `Object.keys(localStorage).some(key => key.endsWith(':' + ${JSON.stringify(failedSignupId)}))`;
    try {
      await go(DEMO + "/signup-success?plan=retry-regression", "/signup-success");
      for (let i = 0; i < 40 && !failedSignupId; i++) await sleep(50);
      if (!failedSignupId || !await evaluate("navigator.onLine")) throw new Error("Collector interruption fixture failed");
      pendingSignup = await evaluate(savedLocally());
    } finally {
      await cdp.send("Fetch.disable", {}, sessionId);
      cdp.ws.removeEventListener("message", interruptCollector);
    }
    await go(DEMO + "/features", "/features");
    check("signup survives a connection reset and retries with its original event ID", pendingSignup && await waitUntil(`
      fetch(${JSON.stringify(API + "/api/events?limit=100")}).then(r => r.json()).then(d =>
        d.events.filter(e => e.event_id === ${JSON.stringify(failedSignupId)} && e.event_name === 'signup').length === 1 &&
        !(${savedLocally()}))`, 4500));

    // --- Two complete weeks, ranked by the magnitude of the selected change. ---
    await go(API + "/", "/");
    await fetch(API + "/api/reset", { method: "POST" });
    const weeklyNow = Date.now();
    const day = (daysAgo) => new Date(weeklyNow - daysAgo * 86400000).toISOString().slice(0, 10);
    for (const [daysAgo, cid, source, medium, page, event = "page_view"] of [
      [10, "s1", "google", "organic", "/search"], [10, "s2", "google", "organic", "/search"],
      [10, "s3", "bing", "organic", "/search"], [10, "s4", "bing", "organic", "/search"],
      [10, "returning", "newsletter", "email", "/campaign"],
      [4, "returning", "google", "organic", "/search"], [4, "returning", "google", "organic", "/signup-success", "signup"],
      [4, "m1", "newsletter", "email", "/campaign"], [4, "m2", "newsletter", "email", "/campaign"],
      [4, "m3", "newsletter", "email", "/campaign"],
      [0, "today", "github.com", "referral", "/today"],
    ]) {
      const received = await fetch(API + "/g/collect", { method: "POST",
        headers: { "Content-Type": "application/json", "User-Agent": VISITOR_AGENT },
        body: JSON.stringify({ tid: "WL-DEMO", cid, en: event,
          _ts: Date.parse(`${day(daysAgo)}T00:00:00Z`), "ep.source": source, "ep.medium": medium, "ep.page_path": page }) });
      if (received.status !== 204) throw new Error("Weekly comparison fixture failed");
    }
    await fetch(API + "/api/simulate", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ weeks: 1, seed: 42 }) });
    await go(API + "/", "/");
    await openReport("acquisition");
    await waitUntil(`document.querySelector('#acq-kpis .kpi-val')?.offsetWidth > 0`);
    const clickWeekly = (selector) => evaluate(`document.querySelector(${JSON.stringify(selector)})?.click()`);
    await clickWeekly("#weekly-comparison summary");
    const weeklyRows = `Array.from(document.querySelectorAll('#weekly-table tbody tr'),
      tr => Array.from(tr.cells, cell => cell.textContent))`;
    const hasWeeklyRows = (rows) => waitUntil(`JSON.stringify(${weeklyRows}) === ${JSON.stringify(JSON.stringify(rows))}`, 1700);
    check("weekly comparison shows both complete date ranges", await waitUntil(`
      document.querySelector('#weekly-current')?.textContent.includes('${day(7)} 至 ${day(1)}') &&
      document.querySelector('#weekly-previous')?.textContent.includes('${day(14)} 至 ${day(8)}')`, 1700));
    check("channel traffic sorts the larger decline ahead of the increase", await hasWeeklyRows([
      ["SEO · 搜索", "4", "1", "−3"], ["邮件", "1", "3", "+2"],
    ]));
    await clickWeekly('[data-weekly-dimension="landing_pages"]');
    check("landing page traffic uses the same signed ranking", await hasWeeklyRows([
      ["/search", "4", "1", "−3"], ["/campaign", "1", "3", "+2"],
    ]));
    await clickWeekly('[data-weekly-metric="signups"]');
    check("the signup is ranked under its first landing page", await hasWeeklyRows([["/campaign", "0", "1", "新增 1"]]));
    await clickWeekly('[data-weekly-dimension="channels"]');
    check("the signup is ranked under its first channel", await hasWeeklyRows([["邮件", "0", "1", "新增 1"]]));
    await clickWeekly('[data-weekly-metric="sessions"]');
    await evaluate(`(() => {
      const picker = document.querySelector('#data-scope');
      picker.value = 'simulated';
      picker.dispatchEvent(new Event('change', { bubbles: true }));
    })()`);
    check("weekly comparison follows the simulated data filter", await waitUntil(`
      document.querySelector('#weekly-scope')?.textContent.includes('模拟数据') &&
      (${weeklyRows}).some(row => row[1] === '0' && Number(row[2].replaceAll(',', '')) > 3)`, 3000));
    try { await Promise.race([cdp.send("Browser.close"), sleep(500)]); } catch (e) {}
    cdp.close();
  } finally {
    if (browser) {
      try { browser.proc.kill(); } catch (e) {}
      try { rmSync(browser.profile, { recursive: true, force: true }); } catch (e) {}
    }
    try { server.kill(); } catch (e) {}
    await sleep(300);
    try { rmSync(tmpDbDir, { recursive: true, force: true }); } catch (e) {}
  }
  const failed = results.filter((r) => !r.ok);
  console.log(`\n${results.length - failed.length}/${results.length} checks passed`);
  process.exit(failed.length ? 1 : 0);
}

main().catch((err) => {
  console.error("E2E ERROR:", err.message || err);
  process.exit(2);
});
