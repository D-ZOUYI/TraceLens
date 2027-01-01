(function () {
  "use strict";
  var cfg = window.TRACELENS_CONFIG || {};
  var endpoint = cfg.endpoint || "http://127.0.0.1:8787/g/collect";
  var site = cfg.site || "WL-DEMO";
  var region = cfg.region || "";
  var SESSION_TIMEOUT_MS = 30 * 60 * 1000;
  var QUEUE_KEY = "_wl_queue";
  var QUEUE_MAX = 50;

  function newEventId() {
    try {
      if (window.crypto && typeof window.crypto.randomUUID === "function") return window.crypto.randomUUID();
    } catch (e) {}
    return Date.now().toString(36) + "-" + Math.random().toString(36).slice(2, 12) + "-" + Math.random().toString(36).slice(2, 8);
  }
  function cookieGet(name) {
    var m = document.cookie.match(new RegExp("(?:^|; )" + name + "=([^;]*)"));
    return m ? decodeURIComponent(m[1]) : null;
  }
  function cookieSet(name, value, maxAge) {
    document.cookie = name + "=" + encodeURIComponent(value) + "; path=/; max-age=" + maxAge + "; SameSite=Lax";
  }
  function getClientId() {
    var cid = cookieGet("_wl");
    if (!cid) {
      cid = "WL1." + Math.floor(Math.random() * 1e9 + 1) + "." + Math.floor(Date.now() / 1000);
      cookieSet("_wl", cid, 63072000);
    }
    return cid;
  }
  function detectDevice() {
    var ua = navigator.userAgent || "";
    if (/iPad|Tablet/i.test(ua)) return "tablet";
    if (/Mobi|Android/i.test(ua)) return "mobile";
    return "desktop";
  }
  function detectBrowser() {
    var ua = navigator.userAgent || "";
    if (/Edg\//.test(ua)) return "Edge";
    if (/Chrome\//.test(ua)) return "Chrome";
    if (/Firefox\//.test(ua)) return "Firefox";
    if (/Safari\//.test(ua)) return "Safari";
    return "Other";
  }
  function detectOS() {
    var ua = navigator.userAgent || "";
    if (/Windows/.test(ua)) return "Windows";
    if (/Android/.test(ua)) return "Android";
    if (/iPhone|iPad|iPod/.test(ua)) return "iOS";
    if (/Mac OS X/.test(ua)) return "macOS";
    if (/Linux/.test(ua)) return "Linux";
    return "Other";
  }
  function queryParam(name) {
    return new URLSearchParams(location.search).get(name);
  }
  function resolveSource() {
    var s = queryParam("utm_source");
    var m = queryParam("utm_medium");
    var c = queryParam("utm_campaign");
    var ref = document.referrer;
    var host = "";
    if (ref) {
      try {
        var referringHost = new URL(ref).hostname;
        if (referringHost !== location.hostname) host = referringHost;
      } catch (e) {}
    }
    if (s || m || c) return { source: s || host || (m ? m.toLowerCase() : "(direct)"),
      medium: m || (host && !s ? "referral" : "(none)"), campaign: c || "" };
    if (host) return { source: host, medium: "referral", campaign: "" };
    return { source: "(direct)", medium: "(none)", campaign: "" };
  }
  function newSession(src) {
    var now = Date.now();
    return {
      sid: String(Math.floor(now / 1000)),
      lastTs: now,
      source: src.source,
      medium: src.medium,
      campaign: src.campaign,
      landing_page: location.pathname
    };
  }
  function loadSession() {
    var src = resolveSource();
    var raw = null;
    try { raw = sessionStorage.getItem("_wl_sess"); } catch (e) {}
    var sess = raw ? JSON.parse(raw) : null;
    if (!sess) {
      sess = newSession(src);
      try { sessionStorage.setItem("_wl_new", "1"); } catch (e) {}
      return sess;
    }
    var changed = sess.source !== src.source || sess.medium !== src.medium || sess.campaign !== src.campaign;
    if (Date.now() - sess.lastTs > SESSION_TIMEOUT_MS || (changed && src.source !== "(direct)")) {
      sess = newSession(src);
      try { sessionStorage.setItem("_wl_new", "1"); } catch (e) {}
    }
    return sess;
  }
  var session = loadSession();
  var isNewSession = false;
  try {
    isNewSession = sessionStorage.getItem("_wl_new") === "1";
    sessionStorage.removeItem("_wl_new");
  } catch (e) {}
  var device = detectDevice();
  var browser = detectBrowser();
  var osName = detectOS();

  function saveSession() {
    session.lastTs = Date.now();
    try { sessionStorage.setItem("_wl_sess", JSON.stringify(session)); } catch (e) {}
  }
  function encode(obj) {
    return Object.keys(obj)
      .filter(function (k) { return obj[k] !== undefined && obj[k] !== null && obj[k] !== ""; })
      .map(function (k) { return encodeURIComponent(k) + "=" + encodeURIComponent(String(obj[k])); })
      .join("&");
  }

  function loadQueue() {
    try {
      var q = JSON.parse(localStorage.getItem(QUEUE_KEY) || "[]");
      return Array.isArray(q) ? q : [];
    } catch (e) { return []; }
  }
  function saveQueue(q) {
    try { localStorage.setItem(QUEUE_KEY, JSON.stringify(q.slice(-QUEUE_MAX))); } catch (e) {}
  }
  function enqueue(body) {
    var q = loadQueue();
    q.push({ body: body, ts: Date.now() });
    saveQueue(q);
  }
  function beacon(body) {
    if (!navigator.sendBeacon) return false;
    try {
      return navigator.sendBeacon(endpoint, new Blob([body], { type: "text/plain;charset=UTF-8" }));
    } catch (e) { return false; }
  }
  function flushQueue() {
    if (!navigator.sendBeacon) return;
    var q = loadQueue();
    if (!q.length) return;
    var remaining = [];
    for (var i = 0; i < q.length; i++) {
      if (!beacon(q[i].body)) remaining.push(q[i]);
    }
    saveQueue(remaining);
  }

  function send(eventName, params, engagementMs) {
    saveSession();
    var data = {
      v: "2",
      tid: site,
      cid: getClientId(),
      sid: session.sid,
      eid: newEventId(),
      en: eventName,
      dl: location.href,
      dt: document.title,
      dr: document.referrer || "",
      _ts: String(Date.now()),
      _et: String(engagementMs || 0),
      "ep.source": session.source,
      "ep.medium": session.medium,
      "ep.campaign": session.campaign,
      "ep.landing_page": session.landing_page,
      "ep.device": device,
      "ep.browser": browser,
      "ep.os": osName,
      "ep.region": region
    };
    Object.keys(params || {}).forEach(function (k) { data["ep." + k] = params[k]; });
    var body = encode(data);
    if (navigator.onLine === false) {
      enqueue(body);
      return;
    }
    if (navigator.sendBeacon) {
      if (beacon(body)) return;
      // Beacon rejected (false/exception): keep the same event body (same eid)
      // in the local queue; retry on next load or when back online.
      enqueue(body);
      return;
    }
    try {
      fetch(endpoint + "?" + body, { method: "GET", mode: "no-cors", keepalive: true }).catch(function () {});
    } catch (e) {}
  }

  flushQueue();
  window.addEventListener("online", flushQueue);

  if (isNewSession) send("session_start", {}, 0);
  send("page_view", {}, 0);

  var engagedMs = 0;
  var lastTick = Date.now();
  var scrollSent = false;
  function accumulate() {
    if (document.visibilityState === "visible") engagedMs += Date.now() - lastTick;
    lastTick = Date.now();
  }
  setInterval(accumulate, 5000);
  function flushEngagement() {
    accumulate();
    if (engagedMs >= 1000) {
      send("user_engagement", {}, engagedMs);
      engagedMs = 0;
    }
  }
  document.addEventListener("visibilitychange", function () {
    if (document.visibilityState === "hidden") flushEngagement();
    else lastTick = Date.now();
  });
  window.addEventListener("pagehide", flushEngagement);
  window.addEventListener("scroll", function () {
    if (scrollSent) return;
    var doc = document.documentElement;
    var max = doc.scrollHeight - window.innerHeight;
    if (max > 0 && window.scrollY / max >= 0.9) {
      scrollSent = true;
      send("scroll", { percent_scrolled: 90 }, 0);
    }
  }, { passive: true });
  document.addEventListener("click", function (ev) {
    var el = ev.target && ev.target.closest ? ev.target.closest("a[data-track]") : null;
    if (!el) return;
    send("click", {
      link_id: el.getAttribute("data-track"),
      link_text: (el.textContent || "").trim().slice(0, 50),
      link_url: el.href
    }, 0);
  });

  window.lens = {
    track: function (name, params) { send(name, params || {}, 0); },
    send: send
  };
})();
