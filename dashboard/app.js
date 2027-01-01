(function () {
  "use strict";
  const state = { from: "", to: "", resolvedRange: null, sourceType: "live", days: 30, tab: "overview", realtimeTimer: null,
    request: 0, series: "traffic", trendDate: "", region: "visitor", channel: "all", overview: null, growth: null };
  const weekly = { report: null, dimension: "channels", metric: "sessions", request: 0 };
  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));
  const fmt = (n) => (n == null ? "-" : Number(n).toLocaleString("zh-CN"));
  const pct = (n) => (n == null ? "-" : Number(n).toFixed(1) + "%");
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const TAG_LABELS = {
    last_click_underestimate: "被 Last-Click 低估",
    last_click_overestimate: "被 Last-Click 高估",
    assist: "助攻渠道",
    stable: "归因稳定"
  };
  const COLORS = { pv: "#276893", sessions: "#17805f", engaged: "#17805f", signups: "#8157a7" };
  const REGIONS = { domestic: "中国大陆", overseas: "大陆以外", unknown: "未知" };
  const MARKETS = { domestic: "国内平台", overseas: "海外平台", unknown: "归属未知" };
  const REGION_COLORS = { domestic: "#2b8465", overseas: "#4b82a7", unknown: "#899a92" };
  const KINDS = { all: "全部", seo: "SEO · 搜索", geo: "GEO · AI 助手", email: "邮件", social: "社交", referral: "网站引荐", paid: "广告", direct: "直接访问", other: "其他" };
  const KIND_COLORS = { seo: "#397ca8", geo: "#229270", email: "#bd7827", social: "#8665ae", referral: "#26868a", paid: "#b44c68", direct: "#75867f", other: "#899a92" };
  const CHANNEL_LEGEND = { ...KINDS, all: "全部渠道", seo: "SEO", geo: "GEO", direct: "直访" };
  const compactCount = new Intl.NumberFormat("zh-CN", { notation: "compact", maximumFractionDigits: 1 });
  const SOURCE_NAMES = { direct: "直接访问", chatgpt: "ChatGPT", claude: "Claude", perplexity: "Perplexity", gemini: "Gemini", copilot: "Copilot", grok: "Grok", deepseek: "DeepSeek", doubao: "豆包", kimi: "Kimi", yuanbao: "腾讯元宝", qwen: "通义千问", bing: "Bing", google: "Google", baidu: "百度", github: "GitHub", x: "X", gmail: "Gmail", "qq-mail": "QQ 邮箱", "netease-mail": "网易邮箱", "yahoo-mail": "Yahoo 邮箱", outlook: "Outlook", email: "邮件", wechat: "微信", xiaohongshu: "小红书", bilibili: "哔哩哔哩", zhihu: "知乎", juejin: "掘金", unknown: "未知来源" };
  const BOT_TYPES = { answer: "AI 助手取页", ai_index: "AI 搜索索引", ai_crawler: "AI 爬虫", search: "搜索爬虫" };
  const DATA_SOURCES = { all: "全部数据", live: "实际数据", simulated: "模拟数据", unclassified: "来源未标注" };
  const countryNames = new Intl.DisplayNames(["zh-CN"], { type: "region" });
  const sourceName = (source) => Object.hasOwn(SOURCE_NAMES, source) ? SOURCE_NAMES[source] : source;
  const metric = (value) => value == null ? "—" : fmt(value);
  const empty = (message = "当前范围暂无数据。") => `<p class="empty">${esc(message)}</p>`;

  function qs(obj) {
    const u = new URLSearchParams();
    Object.entries(obj).forEach(([k, v]) => {
      if (v === "" || v == null || v === false) return;
      u.set(k, v === true ? "1" : v);
    });
    return u.toString();
  }
  const sourceParams = () => ({ source_type: state.sourceType });
  function reportParams() {
    const range = state.resolvedRange || { from: state.from, to: state.to };
    return { ...range, days: state.days, ...sourceParams() };
  }
  async function api(path, opts) {
    const res = await fetch(path, opts);
    if (!res.ok) throw new Error(await res.text());
    return res.json();
  }
  function table(headers, rows) {
    if (!rows.length) return empty();
    return "<table><thead><tr>" + headers.map((h) => `<th>${esc(h)}</th>`).join("") + "</tr></thead><tbody>" +
      rows.map((r) => "<tr>" + r.map((c) => `<td>${esc(c)}</td>`).join("") + "</tr>").join("") +
      "</tbody></table>";
  }
  function lineChart(el, labels, series) {
    if (!series.some((s) => s.values.some(Boolean))) { el.innerHTML = empty(); return; }
    const W = el.clientWidth || 640;
    const H = Math.max(184, Math.round(W * 242 / 640));
    const peak = series.reduce((highest, s) => s.values.reduce((max, value) => Math.max(max, value), highest), 0);
    const interval = Math.ceil(peak / 4);
    const max = interval * 4;
    const P = { l: Math.max(42, fmt(max).length * 8 + 10), r: 24, t: 16, b: 28 };
    const last = labels.length - 1;
    const plotWidth = W - P.l - P.r;
    const x = (i) => last ? P.l + (i / last) * plotWidth : P.l + plotWidth / 2;
    const y = (v) => P.t + (1 - v / max) * (H - P.t - P.b);
    const shade = `${el.id}-shade`;
    let svg = `<svg viewBox="0 0 ${W} ${H}" class="chart" aria-hidden="true"><defs>` +
      `<linearGradient id="${shade}" x1="0" x2="0" y1="0" y2="1">` +
      `<stop offset="0%" stop-color="${series[0].color}" stop-opacity=".23"/>` +
      `<stop offset="100%" stop-color="${series[0].color}" stop-opacity=".02"/></linearGradient></defs>`;
    for (let g = 0; g <= 4; g++) {
      const v = interval * g;
      svg += `<line x1="${P.l}" y1="${y(v)}" x2="${W - P.r}" y2="${y(v)}" class="grid"/>` +
        `<text x="${P.l - 8}" y="${y(v) + 4}" class="axis" text-anchor="end">${fmt(v)}</text>`;
    }
    const ticks = Math.min(W < 440 ? 3 : 6, last);
    for (let tick = 0; tick <= ticks; tick++) {
      const index = ticks ? Math.round(tick * last / ticks) : 0;
      svg += `<text x="${x(index)}" y="${H - 8}" class="axis" text-anchor="middle">${esc(labels[index].slice(5))}</text>`;
    }
    series.forEach((s, index) => {
      const pts = s.values.map((v, i) => `${x(i)},${y(v)}`).join(" ");
      if (!index && last) {
        svg += `<polygon points="${x(0)},${y(0)} ${pts} ${x(last)},${y(0)}" fill="url(#${shade})"/>`;
      }
      svg += `<polyline class="trend-line" points="${pts}" stroke="${s.color}" ${index ? 'stroke-dasharray="6 4"' : ""}/>`;
    });
    svg += `<line class="chart-guide" y1="${P.t}" y2="${y(0)}"/>` + series.map((s) =>
      `<circle class="chart-point" r="5" fill="${s.color}"/>`).join("") + "</svg>";
    const aria = last ? `tabindex="0" role="slider" aria-label="${esc(series.map((s) => s.name).join("与"))} · 日期" aria-valuemin="1" aria-valuemax="${labels.length}"` : "";
    const restoreFocus = document.activeElement === $(".chart-plot", el);
    el.innerHTML = `<div class="chart-readout"><time></time>` + series.map((s, i) =>
      `<span class="chart-value"><i class="chart-key${i ? " dashed" : ""}" style="--series-color:${s.color}" aria-hidden="true"></i>${esc(s.name)} <b></b></span>`).join("") +
      `</div><div class="chart-plot" ${aria}>${svg}</div>`;
    const plot = $(".chart-plot", el);
    const guide = $(".chart-guide", el);
    const date = $("time", el);
    const markers = $$(".chart-point", el);
    const values = $$(".chart-value b", el);
    let selected = -1;
    function select(index) {
      index = Math.max(0, Math.min(last, index));
      if (index === selected) return;
      selected = index;
      const label = labels[index];
      const position = x(index);
      state.trendDate = label;
      date.dateTime = label;
      date.textContent = label;
      guide.setAttribute("x1", position);
      guide.setAttribute("x2", position);
      series.forEach((s, i) => {
        values[i].textContent = fmt(s.values[index]);
        markers[i].setAttribute("cx", position);
        markers[i].setAttribute("cy", y(s.values[index]));
      });
      if (last) {
        plot.setAttribute("aria-valuenow", index + 1);
        plot.setAttribute("aria-valuetext", [label, ...series.map((s) => `${s.name} ${fmt(s.values[index])}`)].join("，"));
      }
    }
    const remembered = labels.indexOf(state.trendDate);
    select(remembered === -1 ? last : remembered);
    if (!last) return;
    if (restoreFocus) plot.focus({ preventScroll: true });
    function selectPointer(event) {
      const bounds = plot.getBoundingClientRect();
      const pointerX = (event.clientX - bounds.left) * W / bounds.width;
      select(Math.round((pointerX - P.l) * last / plotWidth));
    }
    plot.addEventListener("pointermove", selectPointer);
    plot.addEventListener("pointerdown", selectPointer);
    plot.addEventListener("keydown", (event) => {
      const next = { ArrowLeft: selected - 1, ArrowDown: selected - 1, ArrowRight: selected + 1,
        ArrowUp: selected + 1, Home: 0, End: last };
      if (!Object.hasOwn(next, event.key)) return;
      event.preventDefault();
      select(next[event.key]);
    });
  }
  function barList(el, items, valueKey) {
    if (!items.length) { el.innerHTML = empty(); return; }
    const max = Math.max(1, ...items.map((it) => it[valueKey] || 0));
    el.innerHTML = items.map((it) =>
      `<div class="bar-row"><span class="bar-label" title="${esc(it.label)}">${esc(it.label)}</span>` +
      `<span class="bar-track"><span class="bar-fill" style="width:${(it[valueKey] / max) * 100}%;background:${it.color || "var(--blue)"}"></span></span>` +
      `<span class="bar-val">${esc(it.display != null ? it.display : it[valueKey])}</span></div>`).join("");
  }

  function kpiCards(cards, deltas = {}, previous = {}) {
    return cards.map(([key, label, value, detail], index) => {
      const delta = deltas[key];
      let change = "";
      if (delta != null) {
        change = `<div class="kpi-delta ${delta > 0 ? "up" : delta < 0 ? "down" : ""}">${delta > 0 ? "+" : ""}${pct(delta)} 较上期</div>`;
      } else if (previous[key] === 0) {
        change = '<div class="kpi-delta">上期无基数</div>';
      }
      return `<div class="kpi${index === 0 ? " feature" : ""}"><div class="kpi-name">${esc(label)}</div><div class="kpi-val">${esc(value)}</div>${change}${detail ? `<div class="kpi-delta">${esc(detail)}</div>` : ""}</div>`;
    }).join("");
  }

  function setPeriod(target, d) {
    $(target).textContent = `${d.range.from} 至 ${d.range.to} · ${d.timezone}`;
    syncDates(d.range);
  }

  function syncDates(range) {
    if (!state.from && !state.to) state.resolvedRange = range;
    $("#from").value = range.from;
    $("#to").value = range.to;
  }

  function renderOverviewChart() {
    if (!state.overview) return;
    const series = state.series === "traffic"
      ? [["sessions", "访问会话"], ["pv", "页面浏览"]]
      : [["engaged", "互动会话"], ["signups", "新注册访客"]];
    const trend = state.overview.trend;
    lineChart($("#ov-chart"), trend.map((t) => t.date), series.map(([key, name]) =>
      ({ name, color: COLORS[key], values: trend.map((t) => t[key]) })));
  }

  function renderFunnel(target, steps, detailed = false) {
    $(target).innerHTML = steps.map((step, i) => {
      const loss = i ? steps[i - 1].count - step.count : 0;
      const detail = detailed && i ? ` · 相对首步 ${pct(step.rate_from_first)}` : "";
      return `<div class="funnel-step"><div class="funnel-head"><b>${esc(step.label)}</b>` +
        `<span><strong>${fmt(step.count)}</strong> 会话</span></div>` +
        `<div class="funnel-bar" aria-hidden="true"><span style="width:${step.rate_from_first}%"></span></div>` +
        (i ? `<div class="funnel-change"><span>较上一步通过 ${pct(step.rate_from_prev)}${detail}</span>${loss > 0 ? `<span>流失 ${fmt(loss)}</span>` : ""}</div>` : "") +
        `</div>`;
    }).join("") || empty("当前没有可展示的漏斗步骤。");
  }

  async function loadOverview(request) {
    const d = await api("/api/growth/overview?" + qs({ compare: "prev", ...reportParams() }));
    if (request !== state.request) return;
    state.overview = d;
    setPeriod("#ov-range", d);
    const k = d.kpis;
    $("#ov-kpis").innerHTML = kpiCards([
      ["sessions", "访问会话", fmt(k.sessions)], ["pv", "页面浏览", fmt(k.pv)], ["users", "独立访客", fmt(k.users)],
      ["engaged", "互动会话", fmt(k.engaged)], ["signups", "新注册访客", fmt(k.signups)], ["engagement_rate", "会话互动率", pct(k.engagement_rate)]
    ], d.deltas, d.previous?.kpis);
    renderOverviewChart();
    renderFunnel("#ov-funnel", d.funnel);
    const first = d.funnel[0], last = d.funnel.at(-1);
    const funnelSummary = $("#ov-funnel-summary");
    funnelSummary.hidden = d.funnel.length < 2 || first.count === 0;
    if (!funnelSummary.hidden) {
      funnelSummary.innerHTML = `<div><span>漏斗完成率</span><b>${pct(last.rate_from_first)}</b></div>` +
        `<div><span>进入后未完成</span><b>${fmt(first.count - last.count)} <small>会话</small></b></div>`;
    }
    $("#ov-pages").innerHTML = table(["页面路径", "浏览量"], d.pages.map((row) => [row.path, fmt(row.pv)]));
    const devices = { desktop: "桌面端", mobile: "手机", tablet: "平板", unknown: "未知" };
    barList($("#ov-devices"), d.devices.map((row) => ({ label: Object.hasOwn(devices, row.device) ? devices[row.device] : row.device,
      sessions: row.sessions, display: `${fmt(row.sessions)} · ${pct(row.share)}`, color: COLORS.sessions })), "sessions");
  }

  async function loadRealtime(request) {
    const d = await api("/api/realtime?" + qs({ window: 30, ...sourceParams() }));
    if (request !== state.request) return;
    $("#rt-active").textContent = fmt(d.active_users);
    $("#rt-events").innerHTML = table(["时间", "事件", "访客", "页面", "来源/媒介", "设备", "地区"],
      d.events.map((e) => [
        new Date(e.event_ts).toLocaleTimeString("zh-CN", { hour12: false }),
        e.event_name, e.client_id, e.page_path, `${e.source || ""} / ${e.medium || ""}`,
        e.device || "", e.region || ""
      ]));
    $("#rt-pages").innerHTML = table(["页面", "PV"], d.top_pages.map((p) => [p.page_path, fmt(p.pv)]));
  }

  function renderRegions() {
    if (!state.growth) return;
    const byVisitor = state.region === "visitor";
    const rows = byVisitor ? state.growth.visitor_regions : state.growth.source_regions;
    const headers = [byVisitor ? "所在地" : "平台归属", "会话", "占比"];
    if (byVisitor) headers.push("注册");
    const meter = `<div class="region-meter" aria-hidden="true">${rows.map((r) =>
      `<span style="width:${r.share}%;background:${REGION_COLORS[r.region]}"></span>`).join("")}</div>`;
    $("#acq-regions").innerHTML = meter + table(headers, rows.map((r) =>
      [(byVisitor ? REGIONS : MARKETS)[r.region], fmt(r.sessions), pct(r.share), ...(byVisitor ? [fmt(r.signups)] : [])]));
  }

  function renderChannelBars() {
    if (!state.growth) return;
    const { channel_groups: groups, kpis } = state.growth;
    const active = state.channel;
    const amount = active === "all" ? kpis.sessions : groups.find((g) => g.kind === active)?.sessions || 0;
    const missing = Object.keys(KIND_COLORS).filter((kind) => !groups.some((g) => g.kind === kind));
    const legend = [{ kind: "all", sessions: kpis.sessions }, ...groups, ...missing.map((kind) => ({ kind, sessions: 0 }))];
    $("#channel-modes").innerHTML = legend.map(({ kind, sessions }) => {
      const percent = kind !== "all" && kpis.sessions ? pct(sessions / kpis.sessions * 100) : "";
      const summary = `${KINDS[kind]}，${fmt(sessions)} 个会话${percent ? `，占 ${percent}` : ""}`;
      return `<button type="button" data-channel="${kind}" title="${esc(summary)}" aria-label="${esc(summary)}" aria-pressed="${kind === active}">` +
        `<i style="--channel-color:${KIND_COLORS[kind] || "var(--accent-dark)"}" aria-hidden="true"></i><span>${CHANNEL_LEGEND[kind]}</span>` +
        `<small>${percent}</small></button>`;
    }).join("");
    let angle = 0;
    const stops = groups.map(({ kind, sessions }) => {
      const start = angle;
      angle += sessions / kpis.sessions * 360;
      const color = active === "all" || kind === active ? KIND_COLORS[kind] : "#dae5df";
      return `${color} ${start}deg ${angle}deg`;
    });
    const donut = $("#channel-donut");
    donut.style.background = stops.length ? `conic-gradient(${stops.join(",")})` : "";
    donut.innerHTML = `<div><b>${amount >= 100000 ? compactCount.format(amount) : fmt(amount)}</b><span>会话</span></div>`;
    $("#acq-channel-title").textContent = active === "all" ? "平台排行" : `${KINDS[active]} · 平台排行`;
    const rows = state.growth.sources.filter((row) => active === "all" || row.kind === active);
    barList($("#acq-channel-bars"), rows.slice(0, 12).map((r) => ({
      label: sourceName(r.source), sessions: r.sessions, display: fmt(r.sessions), color: KIND_COLORS[r.kind]
    })), "sessions");
  }

  function renderWeeklyChanges() {
    if (!weekly.report) return;
    const channels = weekly.dimension === "channels";
    const visits = weekly.metric === "sessions";
    const rows = weekly.report[weekly.dimension]
      .filter((row) => row[weekly.metric].previous || row[weekly.metric].current)
      .sort((a, b) => Math.abs(b[weekly.metric].delta) - Math.abs(a[weekly.metric].delta));
    const metricName = visits ? "访问会话" : "新注册";
    $("#weekly-definition").textContent = visits ? "会话计入开始当天，按变化量大小排行。"
      : "注册计入首次注册当天，归到访客第一次来时的渠道和落地页。";
    $("#weekly-table").innerHTML = rows.length ? table([
      channels ? "渠道" : "落地页", `上期${metricName}`, `本期${metricName}`, "变化量"
    ], rows.map((row) => {
      const label = channels ? KINDS[row.channel] : row.path === "(not set)" ? "未知落地页" : row.path;
      const { previous, current, delta } = row[weekly.metric];
      const change = delta > 0 ? (previous ? "+" : "新增 ") + fmt(delta) : delta < 0 ? "−" + fmt(-delta) : "0";
      return [label, fmt(previous), fmt(current), change];
    })) : empty(`两个 7 天内暂无${metricName}数据。`);
  }

  async function loadWeeklyChanges(request) {
    const run = ++weekly.request;
    const current = () => run === weekly.request && request === state.request;
    const message = $("#weekly-message");
    weekly.report = null;
    $("#weekly-result").hidden = true;
    message.textContent = "正在读取对比数据…";
    message.hidden = false;
    try {
      const report = await api("/api/growth/weekly?" + qs(sourceParams()));
      if (!current()) return;
      weekly.report = report;
      const { previous, current: period } = report.ranges;
      $("#weekly-current").textContent = `${period.from} 至 ${period.to}`;
      $("#weekly-previous").textContent = `${previous.from} 至 ${previous.to}`;
      $("#weekly-scope").textContent = `${DATA_SOURCES[report.source_type]} · ${report.timezone}`;
      renderWeeklyChanges();
      message.hidden = true;
      $("#weekly-result").hidden = false;
    } catch (error) {
      if (current()) message.textContent = "对比数据加载失败，请收起后重新展开。";
      console.error(error);
    }
  }

  async function loadAcquisition(request) {
    const g = await api("/api/growth?" + qs(reportParams()));
    if (request !== state.request) return;
    state.growth = g;
    setPeriod("#acq-range", g);
    const k = g.kpis;
    $("#acq-kpis").innerHTML = kpiCards([
      ["sessions", "访问会话", fmt(k.sessions)], ["users", "独立访客", fmt(k.users)], ["signups", "新注册访客", fmt(k.signups)],
      ["seo_sessions", "SEO 来访", fmt(k.seo_sessions)], ["geo_sessions", "GEO 来访", fmt(k.geo_sessions)]
    ]);
    renderRegions();
    renderChannelBars();
    $("#acq-countries").innerHTML = table(["国家 / 地区", "会话", "占比", "注册"],
      g.countries.map((r) => [r.country ? `${countryNames.of(r.country)} ${r.country}` : "未知", fmt(r.sessions), pct(r.share), fmt(r.signups)]));
    $("#acq-first").innerHTML = table(["首次来源", "渠道", "注册", "占比"],
      g.first_touch.map((r) => [sourceName(r.source), KINDS[r.kind], fmt(r.signups), pct(r.share)]));
    $("#acq-geo").innerHTML = table(["AI 助手", "平台归属", "来访会话", "流量占比"],
      g.geo_sources.map((r) => [sourceName(r.source), MARKETS[r.market], fmt(r.sessions), pct(r.share)]));
    const logSources = Object.keys(g.crawlers.sources).map((source) => DATA_SOURCES[source]);
    const logLabel = logSources.length ? `访问日志 · ${logSources.join("、")}` : "所选范围的访问日志";
    $("#acq-ai-sources").textContent = logLabel;
    $("#acq-crawler-sources").textContent = logLabel;
    const logEmpty = empty("等候站点访问日志。可用 import-crawlers 导入反向代理或 Cloudflare 日志。");
    $("#acq-ai").innerHTML = g.crawlers.imported_at
      ? table(["页面", "AI 助手", "取页次数"], g.crawlers.answer_pages.map((r) => [r.path, r.agents, fmt(r.requests)])) : logEmpty;
    $("#acq-crawlers").innerHTML = g.crawlers.imported_at
      ? table(["爬虫标识", "用途", "请求数"], g.crawlers.agents.map((r) => [r.agent, BOT_TYPES[r.kind], fmt(r.requests)])) : logEmpty;
    $("#acq-channels").innerHTML = table(["来源", "媒介", "会话", "占比"],
      g.raw_sources.map((r) => [r.source, r.medium, fmt(r.sessions), pct(r.share)]));
    $("#acq-landing").innerHTML = table(["落地页", "会话", "占比"],
      g.landing_pages.map((p) => [p.path, fmt(p.sessions), pct(p.share)]));
    if ($("#weekly-comparison").open) void loadWeeklyChanges(request);
  }

  async function loadSeo(request) {
    const d = await api("/api/seo?" + qs(sourceParams()));
    if (request !== state.request) return;
    const s = d.snapshot || {};
    const { google = {}, bing = {}, keywords = {}, health = {}, submission = {} } = s;
    const dateLabel = (key) => d.section_dates[key]
      ? `截至 ${d.section_dates[key]} · ${DATA_SOURCES[d.section_sources[key]]}` : "待导入";
    $("#seo-date").textContent = s.as_of ? `最新站点快照 ${s.as_of}` : "导入站点快照后查看收录、热词和体检数据。";
    $("#seo-kpis").innerHTML = kpiCards([
      ["google", "Google 已收录 / 已检查", `${metric(google.indexed)} / ${metric(google.checked)}`, dateLabel("google")],
      ["bing", "Bing 已索引页面", metric(bing.indexed), dateLabel("bing")],
      ["keywords", "跟踪热词 / 缺口", `${metric(keywords.tracked)} / ${metric(keywords.gaps)}`, dateLabel("keywords")],
      ["health", "体检错误 / 警告", `${metric(health.errors)} / ${metric(health.warnings)}`, dateLabel("health")]
    ]);
    $("#seo-google").innerHTML = google.checked > 0 && google.indexed != null
      ? `<div class="muted">已收录 ${fmt(google.indexed)} 个 · 已检查 ${fmt(google.checked)} 个 · ${pct(google.indexed / google.checked * 100)}</div>` +
        `<progress aria-label="Google 收录进度" value="${google.indexed}" max="${google.checked}"></progress>`
      : empty(google.checked === 0 ? "当前检查了 0 个页面。" : "等待 Google 收录快照。");
    $("#seo-keywords").innerHTML = s.keywords
      ? `<p class="muted">已关联 ${metric(keywords.matched_pages)} 个落地页 · ${dateLabel("keywords")}</p>` +
        table(["待补搜索词", "展示", "点击"], (keywords.items || []).map((r) => [r.query, metric(r.impressions), metric(r.clicks)]))
      : empty("等待搜索词缺口快照。");
    const submissionRows = [["IndexNow 提交", submission.indexnow_urls, "submission"],
      ["Bing 提交", submission.bing_urls ?? bing.submitted, submission.bing_urls != null ? "submission" : "bing"],
      ["Google 搜索点击", google.clicks, "google"], ["Bing 搜索点击", bing.clicks, "bing"]].filter((row) => row[1] != null);
    $("#seo-submission").innerHTML = submissionRows.length
      ? table(["指标", "数量", "来源"], submissionRows.map(([label, count, key]) => [label, fmt(count), DATA_SOURCES[d.section_sources[key]]]))
      : empty("等待站点提交或搜索表现快照。");
    $("#seo-health").innerHTML = s.health
      ? `<p class="muted">已检查 ${metric(health.checked)} 页 · ${dateLabel("health")}</p>` +
        table(["页面", "问题"], (health.items || []).map((r) => [r.path, r.issue])) : empty("等待网站 SEO 体检快照。");
    const catalogs = Object.entries(d.catalogs).map(([name, date]) =>
      name === "导入" ? `${name}（${DATA_SOURCES[d.section_sources.models]}） ${date}` : `${name} ${date}`);
    if (d.has_coverage) catalogs.push(`本站覆盖 · ${DATA_SOURCES[d.section_sources.coverage]}`);
    $("#seo-catalogs").textContent = catalogs.length ? `近 60 天 · ${catalogs.join(" · ")}` : "运行 refresh-models 同步公开目录。";
    $("#seo-models").innerHTML = d.models.length ? `<div class="scroll-list">${table(
      ["模型", "发布 / 上架日期", "目录", "本站覆盖", "Bing 近 30 天", "前 30 天"], d.models.map((m) => [
        m.name, m.released, m.sources.join("、"), m.coverage?.path || (d.has_coverage ? "暂无案例" : "待导入覆盖清单"),
        metric(m.coverage?.bing_recent), metric(m.coverage?.bing_previous)
      ]))}</div>` : empty("当前没有近 60 天的模型记录。");
    if (d.has_coverage) {
      $$("#seo-models tbody tr").forEach((row, index) => {
        if (!d.models[index].coverage) row.cells[3].classList.add("coverage-gap");
      });
    }
  }

  async function loadBehavior(request) {
    const d = await api("/api/behavior?" + qs(reportParams()));
    if (request !== state.request) return;
    setPeriod("#beh-range", d);
    $("#beh-funnel-title").textContent = d.funnel_title ? "漏斗：" + d.funnel_title : "漏斗";
    $("#beh-pages").innerHTML = table(["页面", "PV", "UV"], d.pages.map((p) => [p.page_path, fmt(p.pv), fmt(p.uv)]));
    $("#beh-events").innerHTML = table(["事件", "次数", "用户数"], d.events.map((e) => [e.event_name, fmt(e.count), fmt(e.users)]));
    renderFunnel("#beh-funnel", d.funnel, true);
  }

  async function loadRetention(request) {
    const d = await api("/api/retention?" + qs({ weeks: 8, ...sourceParams() }));
    if (request !== state.request) return;
    if (!d.cohorts.length) { $("#ret-table").innerHTML = "<p class='muted'>暂无数据</p>"; return; }
    const cols = Math.max(...d.cohorts.map((c) => c.values.length));
    const head = ["周 cohort", "规模"].concat(Array.from({ length: cols }, (_, i) => `第 ${i} 周`));
    $("#ret-table").innerHTML = `<table class="cohort"><thead><tr>${head.map((h) => `<th>${h}</th>`).join("")}</tr></thead><tbody>` +
      d.cohorts.map((c) => `<tr><td>${c.cohort}</td><td>${fmt(c.size)}</td>` +
        Array.from({ length: cols }, (_, i) => {
          const v = c.values[i];
          if (v == null) return "<td></td>";
          return `<td style="background:rgba(37,99,235,${(v / 100) * 0.85})">${v.toFixed(1)}%</td>`;
        }).join("") + "</tr>").join("") + "</tbody></table>";
  }

  let attributionRun = 0;
  async function loadAttribution(request = state.request) {
    const run = ++attributionRun;
    const isCurrent = () => request === state.request && run === attributionRun;
    await ensureAttrOptions(isCurrent);
    if (!isCurrent()) return;
    const params = Object.assign({
      event: $("#attr-event").value,
      half_life: $("#attr-half").value,
      include_direct: $("#attr-direct").checked ? 1 : 0
    }, reportParams());
    const d = await api("/api/attribution?" + qs(params));
    if (!isCurrent()) return;
    syncDates(d.range);
    $("#attr-summary").innerHTML = `<p>转化事件 <b>${esc(d.conversion_event)}</b> · 时间范围 ${esc(d.range.from)} ~ ${esc(d.range.to)} · ` +
      `转化次数 <b>${fmt(d.conversions)}</b> · 半衰期 ${d.params.half_life_days} 天 · ${d.params.include_direct ? "包含" : "不包含"} Direct</p>`;
    const models = [["last_click", "Last-Click"], ["first_click", "First-Click"], ["linear", "Linear"], ["time_decay", "Time-Decay"]];
    $("#attr-table").innerHTML = table(["渠道"].concat(models.map((m) => m[1] + " 占比"), ["最大差异 (pp)", "解释"]),
      d.channels.map((c) => [c.channel].concat(models.map((m) => pct(c.share[m[0]])), [c.spread_pp.toFixed(1), TAG_LABELS[c.explain.tag] || c.explain.tag])));
    $("#attr-explanations").innerHTML = d.explanations.length
      ? d.explanations.map((x) =>
          `<div class="card"><div class="card-tag">${esc(TAG_LABELS[x.tag] || x.tag)} · 差异 ${x.spread_pp.toFixed(1)}pp</div>` +
          `<p>${esc(x.text)}</p></div>`).join("")
      : "<p class='muted'>当前没有需要解释的差异渠道。</p>";
    barList($("#attr-bars"), d.channels.slice(0, 10).map((c) => ({ label: c.channel, spread_pp: c.spread_pp, display: c.spread_pp.toFixed(1) + "pp" })), "spread_pp");
    $("#attr-position").innerHTML = table(["渠道", "首触占比", "中段占比", "末触占比", "触点计数"],
      d.channels.map((c) => [c.channel, pct(c.position.first * 100), pct(c.position.middle * 100), pct(c.position.last * 100), fmt(c.position.total)]));
  }

  async function loadQuality(request) {
    const d = await api("/api/quality?" + qs(reportParams()));
    if (request !== state.request) return;
    setPeriod("#q-range", d);
    const ing = d.ingestion, ev = d.events, cs = d.clock_skew, se = d.sessions;
    const cards = [
      ["缺失 sid 率", pct(ev.missing_sid_rate)],
      ["缺失字段率", pct(ev.missing_param_rate)],
      ["机器人疑似率", pct(ev.bot_suspect_rate)],
      ["到达延迟 p50", fmt(cs.p50_ms) + " ms"],
      ["到达延迟 p95", fmt(cs.p95_ms) + " ms"],
      ["延迟 > 5 分钟", pct(cs.gt_5min_rate)],
      ["会话分歧率", pct(se.sid_mismatch_rate)],
      ["重复事件", fmt(ing.duplicates)]
    ];
    $("#q-cards").innerHTML = cards.map(([n, v]) => `<div class="kpi"><div class="kpi-name">${n}</div><div class="kpi-val">${v}</div></div>`).join("");
    $("#q-ingest").innerHTML = table(["指标", "值"], [
      ["接收请求", fmt(ing.received)], ["入库事件", fmt(ing.inserted)],
      ["重复忽略", fmt(ing.duplicates)], ["拒绝", fmt(ing.rejected)],
      ["守恒（接收 = 入库 + 重复 + 拒绝）", ing.conservation_ok ? "通过" : "不一致"]
    ]);
    $("#q-detail").innerHTML = table(["指标", "值"], [
      ["时间范围 live 事件", fmt(ev.live_in_range)],
      ["缺失 sid", pct(ev.missing_sid_rate)],
      ["缺失参数（来源/路径/设备/地区）", pct(ev.missing_param_rate)],
      ["机器人疑似（UA）", pct(ev.bot_suspect_rate)],
      ["到达延迟样本数", fmt(cs.samples)],
      ["到达延迟 p50 / p95 (ms)", `${fmt(cs.p50_ms)} / ${fmt(cs.p95_ms)}`],
      ["延迟 > 5 分钟占比", pct(cs.gt_5min_rate)],
      ["权威会话数", fmt(se.total)],
      ["会话分歧数 / 率", `${fmt(se.sid_mismatch)} / ${pct(se.sid_mismatch_rate)}`]
    ]);
  }

  let cfgSteps = [];
  let cfgTemplates = [];
  function renderConfig(cfg) {
    $("#cfg-conversions").value = (cfg.conversion_events || []).join(", ");
    $("#cfg-title").value = cfg.funnel_title || "";
    cfgSteps = (cfg.funnel_steps || []).map((s) => ({
      label: s.label || "",
      event: s.event || "",
      page_path: s.page_path || "",
      params: s.params ? JSON.stringify(s.params) : ""
    }));
    renderCfgSteps();
  }
  function renderCfgSteps() {
    $("#cfg-steps").innerHTML = cfgSteps.map((s, i) =>
      `<div class="cfg-step" data-index="${i}">` +
      `<span class="cfg-step-no">${i + 1}</span>` +
      `<label>标签<input data-field="label" type="text" value="${esc(s.label)}"></label>` +
      `<label>事件名<input data-field="event" type="text" value="${esc(s.event)}"></label>` +
      `<label>页面路径<input data-field="page_path" type="text" value="${esc(s.page_path)}" placeholder="/pricing"></label>` +
      `<label>参数(JSON)<input data-field="params" type="text" value="${esc(s.params)}" placeholder='{"link_id":"signup_cta"}'></label>` +
      `<button type="button" class="danger cfg-del" data-index="${i}">删除</button></div>`).join("");
  }
  function syncCfgStepsFromDom() {
    $$("#cfg-steps .cfg-step").forEach((row) => {
      const i = Number(row.dataset.index);
      if (!cfgSteps[i]) return;
      $$("input[data-field]", row).forEach((inp) => { cfgSteps[i][inp.dataset.field] = inp.value; });
    });
  }
  function readConfigForm() {
    syncCfgStepsFromDom();
    const events = $("#cfg-conversions").value.split(/[,，\s]+/).map((s) => s.trim()).filter(Boolean);
    const steps = cfgSteps.map((s, i) => {
      const item = { label: (s.label || "").trim(), event: (s.event || "").trim() };
      if ((s.page_path || "").trim()) item.page_path = s.page_path.trim();
      const raw = (s.params || "").trim();
      if (raw) {
        let params;
        try { params = JSON.parse(raw); } catch (e) { throw new Error(`第 ${i + 1} 步参数不是合法 JSON`); }
        if (!params || typeof params !== "object" || Array.isArray(params)) throw new Error(`第 ${i + 1} 步参数必须是 JSON 对象`);
        item.params = params;
      }
      return item;
    });
    return { funnel_title: $("#cfg-title").value.trim(), funnel_steps: steps, conversion_events: events };
  }
  async function ensureAttrOptions(isCurrent = () => true) {
    const defs = await api("/api/definitions");
    if (!isCurrent()) return;
    const sel = $("#attr-event");
    const events = defs.conversion_events || [];
    const cur = sel.value;
    const current = Array.from(sel.options).map((o) => o.value);
    if (current.join("|") !== events.join("|")) {
      sel.innerHTML = events.map((e) => `<option value="${esc(e)}">${esc(e)}</option>`).join("");
      if (events.includes(cur)) sel.value = cur;
    }
  }
  async function saveConfig(payload, okMsg) {
    const res = await fetch("/api/config", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload)
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.error || "保存失败");
    $("#cfg-msg").textContent = `${okMsg}（重建 ${data.rebuilt.sessions} 个会话、${data.rebuilt.days} 天日汇总）`;
    await loadData();
    await ensureAttrOptions();
    return data;
  }

  function renderConfigTemplates() {
    $("#cfg-templates").innerHTML = `<span class="muted">示例模板（点一下填入表单，再点「保存并重建」）：</span>` +
      cfgTemplates.map((tpl) => `<button type="button" class="tpl-btn" data-tpl="${esc(tpl.key)}" title="${esc(tpl.description || "")}">${esc(tpl.name)}</button>`).join("");
  }
  function fillTemplate(key) {
    const tpl = cfgTemplates.find((t) => t.key === key);
    if (!tpl) return;
    renderConfig({ funnel_title: tpl.funnel_title, funnel_steps: tpl.funnel_steps, conversion_events: tpl.conversion_events });
    $("#cfg-msg").textContent = `已填入示例「${tpl.name}」：${tpl.description || ""}。可以按需要改一改，然后点「保存并重建」。`;
  }

  function renderCollectionStatus(status) {
    const { site, timezone, collection } = status;
    $("#collection-site").textContent = site === "WL-DEMO" ? "WL-DEMO（演示站）" : site || "未绑定";
    const recent = $("#collection-last-received");
    const receivedAt = collection.last_received_at;
    if (receivedAt) {
      const time = document.createElement("time");
      time.dateTime = receivedAt;
      try {
        time.textContent = new Date(receivedAt).toLocaleString("zh-CN", {
          timeZone: timezone, year: "numeric", month: "2-digit", day: "2-digit",
          hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23"
        }) + ` ${timezone}`;
      } catch (e) {
        time.textContent = receivedAt;
      }
      recent.replaceChildren(time);
    } else {
      recent.textContent = "暂无实际采集";
    }
    for (const [selector, received] of [["#collection-page-view", collection.has_page_view],
                                       ["#collection-signup", collection.has_signup]]) {
      const indicator = $(selector);
      indicator.textContent = received ? "已收到" : "尚未收到";
      indicator.classList.toggle("received", received);
    }
  }

  let dataStatusRequest = 0;
  async function loadDataStatus() {
    const request = ++dataStatusRequest;
    const refresh = $("#collection-refresh");
    const error = $("#collection-status-error");
    refresh.disabled = true;
    error.hidden = true;
    try {
      const status = await api("/api/status");
      if (request !== dataStatusRequest) return;
      renderCollectionStatus(status);
      $("#data-status").textContent =
        `事件总数 ${fmt(status.total)}（实时 ${fmt(status.live)}，合成 ${fmt(status.simulated)}）· 日期范围 ${status.min_date || "-"} ~ ${status.max_date || "-"}`;
    } catch (e) {
      if (request === dataStatusRequest) error.hidden = false;
      console.error(e);
    } finally {
      if (request === dataStatusRequest) refresh.disabled = false;
    }
  }

  async function loadData() {
    const [defs, ev, cfg, tpl] = await Promise.all([
      api("/api/definitions"), api("/api/events?limit=50"), api("/api/config"), api("/api/config/templates"), loadDataStatus()
    ]);
    cfgTemplates = tpl.templates || [];
    renderConfigTemplates();
    renderConfig(cfg);
    $("#definitions").innerHTML = table(["指标", "口径", "来源"], defs.metrics.map((m) => [m.name, m.definition, m.source]));
    $("#raw-events").innerHTML = table(["时间", "类型", "事件", "访客", "会话", "页面", "来源/媒介", "设备", "地区", "互动(ms)"],
      ev.events.map((e) => [
        new Date(e.event_ts).toISOString().replace("T", " ").slice(0, 19), e.source_type, e.event_name,
        e.client_id, e.session_id || "", e.page_path || "", `${e.source || ""} / ${e.medium || ""}`,
        e.device || "", e.region || "", fmt(e.engagement_time_msec)
      ]));
  }

  const loaders = {
    overview: loadOverview, realtime: loadRealtime, acquisition: loadAcquisition,
    behavior: loadBehavior, retention: loadRetention, attribution: loadAttribution,
    quality: loadQuality, data: loadData, seo: loadSeo
  };
  const timedTabs = new Set(["overview", "acquisition", "behavior", "attribution", "quality"]);
  const scopedTabs = new Set(["overview", "acquisition", "behavior", "attribution", "realtime", "retention", "seo"]);
  function pressed(group, field, selected) {
    $$(`${group} button`).forEach((button) => button.setAttribute("aria-pressed", button.dataset[field] === String(selected)));
  }

  async function showTab(name) {
    const request = ++state.request;
    if (state.tab !== name) window.scrollTo(0, 0);
    state.tab = name;
    const scoped = scopedTabs.has(name);
    const timed = timedTabs.has(name);
    const waitsForData = scoped || timed;
    const current = $("#tab-" + name);
    $$("#tabs button").forEach((b) => {
      const active = b.dataset.tab === name;
      b.classList.toggle("active", active);
      if (active) b.setAttribute("aria-current", "page");
      else b.removeAttribute("aria-current");
    });
    $$(".tab").forEach((section) => {
      section.classList.toggle("active", section === current);
      section.hidden = section === current && waitsForData;
    });
    $(".workspace-bar").hidden = !waitsForData;
    $("#data-scope-control").hidden = !scoped;
    $("#range-controls").hidden = !timed;
    $("#dashboard-error").hidden = true;
    $("#dashboard-loading").hidden = !waitsForData;
    if (state.realtimeTimer) { clearInterval(state.realtimeTimer); state.realtimeTimer = null; }
    try {
      await loaders[name](request);
      if (request === state.request) current.hidden = false;
    } catch (e) {
      if (request === state.request) {
        $("#dashboard-error").textContent = "数据加载失败，请重试。";
        $("#dashboard-error").hidden = false;
      }
      console.error(e);
    } finally {
      if (request === state.request) $("#dashboard-loading").hidden = true;
    }
    if (name === "realtime" && request === state.request) {
      state.realtimeTimer = setInterval(() => loaders.realtime(request).catch(() => {}), 5000);
    }
  }
  document.addEventListener("DOMContentLoaded", () => {
    const overviewChart = $("#ov-chart");
    const chartObserver = new ResizeObserver(() => {
      const width = overviewChart.clientWidth;
      const chart = $("svg.chart", overviewChart);
      if (width && chart && width !== chart.viewBox.baseVal.width) renderOverviewChart();
    });
    chartObserver.observe(overviewChart);
    $$("#tabs button").forEach((b) => b.addEventListener("click", () => showTab(b.dataset.tab)));
    $("#data-scope").addEventListener("change", (event) => {
      state.sourceType = event.target.value;
      state.resolvedRange = null;
      showTab(state.tab);
    });
    $$('button[data-open]').forEach((b) => b.addEventListener("click", () => {
      showTab(b.dataset.open);
      $(`#tabs [data-tab="${b.dataset.open}"]`).focus();
    }));
    $$("#overview-series button").forEach((button) => button.addEventListener("click", () => {
      state.series = button.dataset.series;
      pressed("#overview-series", "series", state.series);
      renderOverviewChart();
    }));
    $$("#region-modes button").forEach((button) => button.addEventListener("click", () => {
      state.region = button.dataset.region;
      pressed("#region-modes", "region", state.region);
      renderRegions();
    }));
    $("#weekly-comparison").addEventListener("toggle", (event) => {
      if (event.currentTarget.open && state.tab === "acquisition") void loadWeeklyChanges(state.request);
    });
    $$("#weekly-dimensions button").forEach((button) => button.addEventListener("click", () => {
      weekly.dimension = button.dataset.weeklyDimension;
      pressed("#weekly-dimensions", "weeklyDimension", weekly.dimension);
      renderWeeklyChanges();
    }));
    $$("#weekly-metrics button").forEach((button) => button.addEventListener("click", () => {
      weekly.metric = button.dataset.weeklyMetric;
      pressed("#weekly-metrics", "weeklyMetric", weekly.metric);
      renderWeeklyChanges();
    }));
    $("#channel-modes").addEventListener("click", (event) => {
      const button = event.target.closest("button[data-channel]");
      if (!button) return;
      state.channel = button.dataset.channel;
      renderChannelBars();
      $(`#channel-modes [data-channel="${state.channel}"]`).focus();
    });
    $$("#date-presets button").forEach((button) => button.addEventListener("click", () => {
      state.days = Number(button.dataset.days);
      state.from = state.to = "";
      state.resolvedRange = null;
      pressed("#date-presets", "days", state.days);
      $(".range-custom").open = false;
      showTab(state.tab);
    }));
    $("#cfg-templates").addEventListener("click", (ev) => {
      const btn = ev.target.closest(".tpl-btn");
      if (!btn) return;
      fillTemplate(btn.dataset.tpl);
    });
    $("#cfg-add-step").addEventListener("click", () => {
      syncCfgStepsFromDom();
      cfgSteps.push({ label: "", event: "", page_path: "", params: "" });
      renderCfgSteps();
    });
    $("#cfg-steps").addEventListener("click", (ev) => {
      const btn = ev.target.closest(".cfg-del");
      if (!btn) return;
      syncCfgStepsFromDom();
      cfgSteps.splice(Number(btn.dataset.index), 1);
      renderCfgSteps();
    });
    $("#cfg-save").addEventListener("click", async () => {
      try {
        await saveConfig(readConfigForm(), "已保存并重建");
      } catch (e) {
        $("#cfg-msg").textContent = "保存失败：" + (e && e.message ? e.message : e);
      }
    });
    $("#cfg-reset").addEventListener("click", async () => {
      if (!confirm("恢复默认漏斗与转化事件？")) return;
      try {
        await saveConfig({ reset: true }, "已恢复默认");
      } catch (e) {
        $("#cfg-msg").textContent = "恢复失败：" + (e && e.message ? e.message : e);
      }
    });
    $("#apply-range").addEventListener("click", () => {
      const from = $("#from").value;
      const to = $("#to").value;
      if (!from || !to || to < from) {
        $("#dashboard-error").textContent = "请选择完整的日期，开始日期应早于或等于结束日期。";
        $("#dashboard-error").hidden = false;
        return;
      }
      state.from = from;
      state.to = to;
      state.resolvedRange = null;
      pressed("#date-presets", "days", "");
      $(".range-custom").open = false;
      showTab(state.tab);
    });
    $("#attr-run").addEventListener("click", () => loadAttribution().catch(console.error));
    $("#collection-refresh").addEventListener("click", loadDataStatus);
    $("#btn-simulate").addEventListener("click", async () => {
      $("#data-status").textContent = "正在生成合成数据…";
      await api("/api/simulate", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ weeks: 12, seed: 42 })
      });
      state.sourceType = "simulated";
      state.resolvedRange = null;
      $("#data-scope").value = state.sourceType;
      await loadData();
    });
    $("#btn-reset").addEventListener("click", async () => {
      if (!confirm("确认清空全部事件？")) return;
      await api("/api/reset", { method: "POST" });
      state.resolvedRange = null;
      await loadData();
    });
    api("/api/status").then((status) => {
      if (!status.live && status.simulated) state.sourceType = "simulated";
    }).catch(console.error).finally(() => {
      $("#data-scope").value = state.sourceType;
      $("#data-scope").disabled = false;
      showTab(state.tab);
    });
  });
})();
