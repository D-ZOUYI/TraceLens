#!/usr/bin/env node
// Real-browser end-to-end check: drives Chrome/Edge headless over CDP through the
// demo site funnel, then verifies collector API numbers and dashboard rendering.
// Usage: node scripts/e2e_browser.mjs [--api-port 8797] [--demo-port 8798]
import { spawn } from "node:child_process";
import { existsSync, mkdtempSync, rmSync } from "node:fs";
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
  const server = spawn("python", ["scripts/run.py", "serve", "--db", dbPath,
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
    check("dashboard loads the custom mark", await waitUntil(`document.querySelector('.brand-mark').naturalWidth > 0`));
    const chartSelection = await evaluate(`(() => {
      const plot = document.querySelector('#ov-chart [role="slider"]');
      plot.focus();
      plot.dispatchEvent(new KeyboardEvent('keydown', {key: 'Home'}));
      return { index: plot.getAttribute('aria-valuenow'), readout: document.querySelector('#ov-chart time').dateTime };
    })()`);
    check("trend date can be read with the keyboard", chartSelection.index === "1" &&
      chartSelection.readout === (await api("/api/growth/overview")).range.from);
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
