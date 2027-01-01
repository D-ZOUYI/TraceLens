(function () {
  "use strict";
  var cfg = window.TRACELENS_CONFIG || {};
  var endpoint = cfg.endpoint || "http://127.0.0.1:8787/g/collect";
  var site = cfg.site || "WL-DEMO";
  var region = cfg.region || "";
  var SESSION_TIMEOUT_MS = 30 * 60 * 1000;
  var QUEUE_KEY = "_wl_queue";
  var QUEUE_PREFIX = QUEUE_KEY + ":" + encodeURIComponent(site) + ":" + encodeURIComponent(endpoint) + ":";
  var QUEUE_MAX = 50;
  var QUEUE_TTL_MS = 24 * 60 * 60 * 1000;
  var fallbackQueue = new Map();
  var inFlight = new Set();
  var beaconed = new Set();
  var retryTimer;
  var retryDelay = 1000;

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

  function savePending(id, event) {
    try {
      localStorage.setItem(QUEUE_PREFIX + id, JSON.stringify(event));
      return true;
    } catch (e) {
      fallbackQueue.set(id, event);
      return false;
    }
  }

  function removePending(id) {
    fallbackQueue.delete(id);
    beaconed.delete(id);
    try { localStorage.removeItem(QUEUE_PREFIX + id); } catch (e) {}
  }

  function restoreLegacyQueue() {
    try {
      var queue = JSON.parse(localStorage.getItem(QUEUE_KEY) || "[]");
      if (!Array.isArray(queue) || !queue.length) return;
      var remaining = queue.filter(function (event) {
        if (!event || typeof event.body !== "string") return false;
        var fields = new URLSearchParams(event.body);
        if (fields.get("tid") !== site) return true;
        var id = fields.get("eid") || newEventId();
        fields.set("eid", id);
        return !savePending(id, { body: fields.toString(), ts: event.ts || Date.now() });
      });
      if (remaining.length) localStorage.setItem(QUEUE_KEY, JSON.stringify(remaining));
      else localStorage.removeItem(QUEUE_KEY);
    } catch (e) {}
  }

  function pendingEvents() {
    var events = new Map(fallbackQueue);
    try {
      Object.keys(localStorage).forEach(function (key) {
        if (!key.startsWith(QUEUE_PREFIX)) return;
        var id = key.slice(QUEUE_PREFIX.length);
        var event;
        try { event = JSON.parse(localStorage.getItem(key)); } catch (e) {}
        if (event && typeof event.body === "string" && Number.isFinite(event.ts)) events.set(id, event);
        else removePending(id);
      });
    } catch (e) {}
    var cutoff = Date.now() - QUEUE_TTL_MS;
    var ordered = Array.from(events).sort(function (a, b) { return a[1].ts - b[1].ts; });
    return ordered.filter(function (entry, index) {
      if (index >= ordered.length - QUEUE_MAX && entry[1].ts >= cutoff) return true;
      removePending(entry[0]);
      return false;
    });
  }

  function scheduleRetry() {
    if (retryTimer || navigator.onLine === false || document.visibilityState === "hidden") return;
    retryTimer = setTimeout(flushQueue, retryDelay);
    retryDelay = Math.min(retryDelay * 2, 60000);
  }

  function deliver(id, event) {
    if (inFlight.has(id) || navigator.onLine === false) return;
    if (typeof fetch !== "function") {
      sendBeaconOnce(id, event);
      return;
    }
    inFlight.add(id);
    fetch(endpoint, { method: "POST", body: event.body, keepalive: true }).then(function (response) {
      var rejected = response.status >= 400 && response.status < 500 && ![408, 425, 429].includes(response.status);
      if (response.ok || rejected) {
        removePending(id);
        if (response.ok) retryDelay = 1000;
      } else {
        scheduleRetry();
      }
    }).catch(scheduleRetry).finally(function () { inFlight.delete(id); });
  }

  function sendBeaconOnce(id, event) {
    if (inFlight.has(id) || beaconed.has(id) || navigator.onLine === false || !navigator.sendBeacon) return;
    try {
      if (navigator.sendBeacon(endpoint, new Blob([event.body], { type: "text/plain;charset=UTF-8" }))) beaconed.add(id);
    } catch (e) {}
  }

  function flushQueue() {
    if (retryTimer) clearTimeout(retryTimer);
    retryTimer = undefined;
    if (document.visibilityState === "hidden") return;
    beaconed.clear();
    pendingEvents().forEach(function (entry) { deliver(entry[0], entry[1]); });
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
    var event = { body: encode(data), ts: Date.now() };
    savePending(data.eid, event);
    pendingEvents();
    if (document.visibilityState === "hidden") sendBeaconOnce(data.eid, event);
    else deliver(data.eid, event);
  }

  restoreLegacyQueue();
  flushQueue();
  window.addEventListener("online", flushQueue);
  window.addEventListener("pageshow", flushQueue);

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
  function flushOnExit() {
    flushEngagement();
    pendingEvents().forEach(function (entry) { sendBeaconOnce(entry[0], entry[1]); });
  }
  document.addEventListener("visibilitychange", function () {
    if (document.visibilityState === "hidden") flushOnExit();
    else {
      lastTick = Date.now();
      flushQueue();
    }
  });
  window.addEventListener("pagehide", flushOnExit);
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
