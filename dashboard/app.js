(function () {
  "use strict";
  const state = { from: "", to: "", tab: "overview", realtimeTimer: null };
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
  const COLORS = { pv: "#2563eb", sessions: "#0d9488", conversions: "#d97706" };

  function qs(obj) {
    const u = new URLSearchParams();
    Object.entries(obj).forEach(([k, v]) => {
      if (v === "" || v == null || v === false) return;
      u.set(k, v === true ? "1" : v);
    });
    return u.toString();
  }
  const rangeParams = () => ({ from: state.from, to: state.to });
  async function api(path, opts) {
    const res = await fetch(path, opts);
    if (!res.ok) throw new Error(await res.text());
    return res.json();
  }
  function table(headers, rows) {
    if (!rows.length) return "<p class='muted'>暂无数据</p>";
    return "<table><thead><tr>" + headers.map((h) => `<th>${esc(h)}</th>`).join("") + "</tr></thead><tbody>" +
      rows.map((r) => "<tr>" + r.map((c) => `<td>${esc(c)}</td>`).join("") + "</tr>").join("") +
      "</tbody></table>";
  }
  function lineChart(el, labels, series) {
    const W = 760, H = 240, P = { l: 48, r: 16, t: 16, b: 28 };
    const max = Math.max(1, ...series.flatMap((s) => s.values));
    const n = Math.max(1, labels.length - 1);
    const x = (i) => P.l + (i / n) * (W - P.l - P.r);
    const y = (v) => P.t + (1 - v / max) * (H - P.t - P.b);
    let svg = `<svg viewBox="0 0 ${W} ${H}" class="chart" role="img">`;
    for (let g = 0; g <= 4; g++) {
      const v = (max / 4) * g;
      svg += `<line x1="${P.l}" y1="${y(v)}" x2="${W - P.r}" y2="${y(v)}" class="grid"/>` +
        `<text x="${P.l - 6}" y="${y(v) + 4}" class="axis" text-anchor="end">${Math.round(v)}</text>`;
    }
    const step = Math.max(1, Math.ceil(labels.length / 7));
    labels.forEach((lb, i) => {
      if (i % step === 0 || i === labels.length - 1) {
        svg += `<text x="${x(i)}" y="${H - 8}" class="axis" text-anchor="middle">${esc(lb.slice(5))}</text>`;
      }
    });
    series.forEach((s) => {
      const pts = s.values.map((v, i) => `${x(i)},${y(v)}`).join(" ");
      svg += `<polyline points="${pts}" fill="none" stroke="${s.color}" stroke-width="2"/>`;
    });
    svg += "</svg><div class='legend'>" +
      series.map((s) => `<span><i style="background:${s.color}"></i>${esc(s.name)}</span>`).join("") + "</div>";
    el.innerHTML = svg;
  }
  function barList(el, items, valueKey) {
    if (!items.length) { el.innerHTML = "<p class='muted'>暂无数据</p>"; return; }
    const max = Math.max(1, ...items.map((it) => it[valueKey] || 0));
    el.innerHTML = items.map((it) =>
      `<div class="bar-row"><span class="bar-label">${esc(it.label)}</span>` +
      `<span class="bar-track"><span class="bar-fill" style="width:${(it[valueKey] / max) * 100}%"></span></span>` +
      `<span class="bar-val">${esc(it.display != null ? it.display : it[valueKey])}</span></div>`).join("");
  }

  async function loadOverview() {
    const d = await api("/api/overview?" + qs(Object.assign({ compare: "prev" }, rangeParams())));
    $("#ov-range").textContent = `${d.range.from} ~ ${d.range.to}${d.timezone ? " · " + d.timezone : ""}`;
    const k = d.kpis;
    const cards = [
      ["pv", "PV", fmt(k.pv)], ["uv", "UV", fmt(k.uv)], ["sessions", "会话", fmt(k.sessions)],
      ["conversions", "转化事件", fmt(k.conversions)], ["conversion_rate", "转化率", pct(k.conversion_rate)],
      ["engaged_sessions", "互动会话", fmt(k.engaged_sessions)], ["engagement_rate", "互动率", pct(k.engagement_rate)]
    ];
    $("#ov-kpis").innerHTML = cards.map(([key, n, v]) => {
      const dv = d.deltas ? d.deltas[key] : null;
      const delta = dv == null ? "" : `<div class="kpi-delta ${dv >= 0 ? "up" : "down"}">${dv >= 0 ? "▲" : "▼"} ${Math.abs(dv).toFixed(1)}% 较上期</div>`;
      return `<div class="kpi"><div class="kpi-name">${n}</div><div class="kpi-val">${v}</div>${delta}</div>`;
    }).join("");
    lineChart($("#ov-chart"), d.trend.map((t) => t.date), [
      { name: "PV", color: COLORS.pv, values: d.trend.map((t) => t.pv) },
      { name: "会话", color: COLORS.sessions, values: d.trend.map((t) => t.sessions) },
      { name: "转化", color: COLORS.conversions, values: d.trend.map((t) => t.conversions) }
    ]);
    $("#ov-channels").innerHTML = table(["来源", "媒介", "会话", "占比", "用户", "转化"],
      d.channels.map((c) => [c.source, c.medium, fmt(c.sessions), pct(c.share), fmt(c.users), fmt(c.conversions)]));
    barList($("#ov-devices"), d.devices.map((x) => ({ label: x.device, sessions: x.sessions, display: `${fmt(x.sessions)} (${pct(x.share)})` })), "sessions");
    barList($("#ov-regions"), d.regions.map((x) => ({ label: x.region, sessions: x.sessions, display: `${fmt(x.sessions)} (${pct(x.share)})` })), "sessions");
  }

  async function loadRealtime() {
    const d = await api("/api/realtime?window=30");
    $("#rt-active").textContent = fmt(d.active_users);
    $("#rt-events").innerHTML = table(["时间", "事件", "访客", "页面", "来源/媒介", "设备", "地区"],
      d.events.map((e) => [
        new Date(e.event_ts).toLocaleTimeString("zh-CN", { hour12: false }),
        e.event_name, e.client_id, e.page_path, `${e.source || ""} / ${e.medium || ""}`,
        e.device || "", e.region || ""
      ]));
    $("#rt-pages").innerHTML = table(["页面", "PV"], d.top_pages.map((p) => [p.page_path, fmt(p.pv)]));
  }

  async function loadAcquisition() {
    const d = await api("/api/acquisition?" + qs(rangeParams()));
    $("#acq-channels").innerHTML = table(["来源", "媒介", "会话", "占比", "用户", "转化会话", "转化率"],
      d.channels.map((c) => [c.source, c.medium, fmt(c.sessions), pct(c.share), fmt(c.users), fmt(c.conversions), pct(c.conversion_rate)]));
    $("#acq-landing").innerHTML = table(["落地页", "会话", "转化会话", "转化率"],
      d.landing_pages.map((p) => [p.landing_page, fmt(p.sessions), fmt(p.conversions), pct(p.conversion_rate)]));
  }

  async function loadBehavior() {
    const d = await api("/api/behavior?" + qs(rangeParams()));
    $("#beh-funnel-title").textContent = d.funnel_title ? "漏斗：" + d.funnel_title : "漏斗";
    $("#beh-pages").innerHTML = table(["页面", "PV", "UV"], d.pages.map((p) => [p.page_path, fmt(p.pv), fmt(p.uv)]));
    $("#beh-events").innerHTML = table(["事件", "次数", "用户数"], d.events.map((e) => [e.event_name, fmt(e.count), fmt(e.users)]));
    const max = Math.max(1, ...d.funnel.map((s) => s.count));
    $("#beh-funnel").innerHTML = d.funnel.map((s) =>
      `<div class="funnel-step"><div class="funnel-head"><b>${esc(s.label)}</b>` +
      `<span>${fmt(s.count)} 会话 · 相对上一步 ${pct(s.rate_from_prev)} · 相对首步 ${pct(s.rate_from_first)}</span></div>` +
      `<div class="funnel-bar"><span style="width:${(s.count / max) * 100}%"></span></div></div>`).join("");
  }

  async function loadRetention() {
    const d = await api("/api/retention?weeks=8");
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

  async function loadAttribution() {
    await ensureAttrOptions();
    const params = Object.assign({
      event: $("#attr-event").value,
      half_life: $("#attr-half").value,
      include_direct: $("#attr-direct").checked
    }, rangeParams());
    const d = await api("/api/attribution?" + qs(params));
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

  async function loadQuality() {
    const d = await api("/api/quality?" + qs(rangeParams()));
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
  async function ensureAttrOptions() {
    const defs = await api("/api/definitions");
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

  async function loadData() {
    const [st, defs, ev, cfg, tpl] = await Promise.all([
      api("/api/status"), api("/api/definitions"), api("/api/events?limit=50"), api("/api/config"),
      api("/api/config/templates")
    ]);
    cfgTemplates = tpl.templates || [];
    renderConfigTemplates();
    renderConfig(cfg);
    $("#data-status").textContent =
      `事件总数 ${fmt(st.total)}（实时 ${fmt(st.live)}，合成 ${fmt(st.simulated)}）· 日期范围 ${st.min_date || "-"} ~ ${st.max_date || "-"}`;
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
    quality: loadQuality, data: loadData
  };
  async function showTab(name) {
    state.tab = name;
    $$("#tabs button").forEach((b) => b.classList.toggle("active", b.dataset.tab === name));
    $$(".tab").forEach((s) => s.classList.toggle("active", s.id === "tab-" + name));
    if (state.realtimeTimer) { clearInterval(state.realtimeTimer); state.realtimeTimer = null; }
    try { await loaders[name](); } catch (e) { console.error(e); }
    if (name === "realtime") state.realtimeTimer = setInterval(() => loaders.realtime().catch(() => {}), 5000);
  }
  document.addEventListener("DOMContentLoaded", () => {
    $$("#tabs button").forEach((b) => b.addEventListener("click", () => showTab(b.dataset.tab)));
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
      state.from = $("#from").value;
      state.to = $("#to").value;
      showTab(state.tab);
    });
    $("#attr-run").addEventListener("click", () => loadAttribution().catch(console.error));
    $("#btn-simulate").addEventListener("click", async () => {
      $("#data-status").textContent = "正在生成合成数据…";
      await api("/api/simulate", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ weeks: 12, seed: 42 })
      });
      await loadData();
    });
    $("#btn-reset").addEventListener("click", async () => {
      if (!confirm("确认清空全部事件？")) return;
      await api("/api/reset", { method: "POST" });
      await loadData();
    });
    showTab("overview");
  });
})();
