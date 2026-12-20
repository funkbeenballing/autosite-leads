/* AutoSite Lead Finder: single-page app. No libraries.
 *
 * Safety rule for this file: text from the server or the user only ever goes
 * into the page through textContent / attribute setters (the h() helper).
 * innerHTML is used only for the constant SVG icons in ICONS.
 */
"use strict";

// ---------------------------------------------------------------- helpers

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

const ICONS = {
  check: '<path d="M20 6 9 17l-5-5"/>',
  x: '<path d="M18 6 6 18M6 6l12 12"/>',
  alert: '<circle cx="12" cy="12" r="9"/><path d="M12 8v4M12 16h.01"/>',
  warn: '<path d="M12 3 2 20h20L12 3z"/><path d="M12 10v4M12 17h.01"/>',
  info: '<circle cx="12" cy="12" r="9"/><path d="M12 16v-4M12 8h.01"/>',
  clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  search: '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>',
  arrowUp: '<path d="M12 19V5M5 12l7-7 7 7"/>',
  arrowRight: '<path d="M5 12h14M13 5l7 7-7 7"/>',
  map: '<path d="M9 4 3 6v14l6-2 6 2 6-2V4l-6 2-6-2z"/><path d="M9 4v14M15 6v14"/>',
  pin: '<path d="M12 21s-6.5-5.6-6.5-11a6.5 6.5 0 0 1 13 0c0 5.4-6.5 11-6.5 11z"/><circle cx="12" cy="10" r="2.2"/>',
  globe: '<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3a14 14 0 0 1 0 18M12 3a14 14 0 0 0 0 18"/>',
  phone: '<path d="M5 4h4l2 5-2.5 1.5a11 11 0 0 0 5 5L15 13l5 2v4a2 2 0 0 1-2 2A16 16 0 0 1 3 6a2 2 0 0 1 2-2z"/>',
  ext: '<path d="M14 4h6v6M20 4l-9 9M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5"/>',
  sun: '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/>',
  moon: '<path d="M20 14.5A8 8 0 0 1 9.5 4 8 8 0 1 0 20 14.5z"/>',
  inbox: '<path d="M3 13h5l2 3h4l2-3h5"/><path d="M5 5h14l2 8v6a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1v-6l2-8z"/>',
  filter: '<path d="M4 5h16l-6 8v6l-4-2v-4L4 5z"/>',
  history: '<path d="M3 12a9 9 0 1 0 3-6.7L3 8"/><path d="M3 3v5h5M12 7v5l3 2"/>',
  download: '<path d="M12 4v11M7 10l5 5 5-5M5 20h14"/>',
  refresh: '<path d="M20 11a8 8 0 0 0-14.9-4M4 4v4h4M4 13a8 8 0 0 0 14.9 4M20 20v-4h-4"/>',
};

function icon(name, cls = "i") {
  const s = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  s.setAttribute("viewBox", "0 0 24 24");
  s.setAttribute("class", cls);
  s.setAttribute("aria-hidden", "true");
  s.innerHTML = ICONS[name] || "";   // constant markup only
  return s;
}

/** Build an element. Strings become text nodes; never parsed as HTML. */
function h(tag, props, ...kids) {
  const el = document.createElement(tag);
  if (props) {
    for (const [k, v] of Object.entries(props)) {
      if (v === null || v === undefined || v === false) continue;
      if (k === "class") el.className = v;
      else if (k === "text") el.textContent = v;
      else if (k === "dataset") Object.assign(el.dataset, v);
      else if (k.startsWith("on") && typeof v === "function") el.addEventListener(k.slice(2), v);
      else if (v === true) el.setAttribute(k, "");
      else el.setAttribute(k, String(v));
    }
  }
  for (const kid of kids.flat()) {
    if (kid === null || kid === undefined || kid === false) continue;
    el.append(kid instanceof Node ? kid : document.createTextNode(String(kid)));
  }
  return el;
}

function debounce(fn, ms) {
  let t;
  return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); };
}

const fmtInt = (n) => (n === null || n === undefined ? "–" : Number(n).toLocaleString());
const plural = (n, one, many) => `${fmtInt(n)} ${n === 1 ? one : (many || one + "s")}`;

function timeAgo(iso) {
  if (!iso) return "";
  const t = Date.parse(iso);
  if (Number.isNaN(t)) return iso;
  const s = Math.max(0, (Date.now() - t) / 1000);
  if (s < 45) return "just now";
  if (s < 3600) return `${Math.round(s / 60)} min ago`;
  if (s < 86400) return `${Math.round(s / 3600)} h ago`;
  if (s < 86400 * 7) return `${Math.round(s / 86400)} d ago`;
  return new Date(t).toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" });
}

function duration(a, b) {
  const s = Math.round((Date.parse(b) - Date.parse(a)) / 1000);
  if (!Number.isFinite(s) || s < 0) return "";
  return s < 60 ? `${s}s` : `${Math.floor(s / 60)}m ${s % 60}s`;
}

// ---------------------------------------------------------------- API

class ApiError extends Error {
  constructor(msg, status, data) { super(msg); this.status = status; this.data = data || null; }
}

/** The "AutoSite has stopped" banner: shown when the server stops answering. */
function setStopped(on) {
  const b = $("#stopped-banner");
  if (b) b.hidden = !on;
}

async function api(method, path, body) {
  const opts = { method, headers: { Accept: "application/json" } };
  if (body !== undefined) {
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(body);
  }
  let res;
  try {
    res = await fetch(path, opts);
  } catch (e) {
    setStopped(true);
    throw new ApiError("Can't reach the AutoSite app. Is it still running?", 0);
  }
  let data = null;
  try { data = await res.json(); } catch (e) { /* not JSON */ }
  if (!res.ok) {
    throw new ApiError((data && (data.error || data.message)) || `Request failed (${res.status})`, res.status, data);
  }
  return data;
}

// ---------------------------------------------------------------- toasts

function toast(msg, kind = "ok", ms = 3800) {
  const t = h("div", { class: `toast ${kind}`, role: kind === "err" ? "alert" : "status" },
    icon(kind === "err" ? "alert" : kind === "info" ? "info" : "check"), h("div", null, msg));
  $("#toasts").append(t);
  const close = () => { t.classList.add("out"); setTimeout(() => t.remove(), 200); };
  setTimeout(close, ms);
  t.addEventListener("click", close);
}

// ---------------------------------------------------------------- labels

const STATUSES = ["qualified", "new", "has_website", "disqualified", "site_built",
                  "contacted", "won", "lost", "opted_out"];
const STATUS_LABEL = {
  new: "New", qualified: "Qualified", has_website: "Has website",
  disqualified: "Disqualified", site_built: "Site built", contacted: "Contacted",
  won: "Won", lost: "Lost", opted_out: "Opted out", cancelled: "Cancelled",
};
const SOURCE_LABEL = { osm: "OpenStreetMap", google: "Google", auto: "Auto" };
const WEBSITE_LABEL = { none: "no website", has: "with a website", any: "any website" };

const app = {
  niches: [],          // [{key, label}]
  nicheLabel: {},      // key -> label
  stats: null,
};

function nicheName(key) {
  if (!key) return "";
  return app.nicheLabel[key] || key.charAt(0).toUpperCase() + key.slice(1);
}

/** "restaurants", "auto repair shops": lowercase phrase for sentences. */
function nicheNoun(key) {
  if (!key) return "businesses";
  const label = app.nicheLabel[key];
  if (!label) return key.toLowerCase();
  const l = label.toLowerCase();
  if (/(s|services|repair|care|removal|washing|grooming|cleaning|landscaping)$/.test(l)) return l;
  if (/y$/.test(l) && !/(ay|ey|oy)$/.test(l)) return l.slice(0, -1) + "ies";
  if (/(sh|ch|x)$/.test(l)) return l + "es";
  return l + "s";
}

function fmtPhone(p) {
  if (!p) return p;
  const d = String(p).replace(/\D/g, "");
  const ten = d.length === 11 && d[0] === "1" ? d.slice(1) : d;
  return ten.length === 10 ? `(${ten.slice(0, 3)}) ${ten.slice(3, 6)}-${ten.slice(6)}` : p;
}

function statusBadge(status) {
  return h("span", { class: `badge s-${status}` }, STATUS_LABEL[status] || status || "Unknown");
}

// ---------------------------------------------------------------- theme

function currentTheme() { return document.documentElement.getAttribute("data-theme") || "light"; }

function applyTheme(t, save) {
  document.documentElement.setAttribute("data-theme", t);
  if (save) { try { localStorage.setItem("autosite.theme", t); } catch (e) { /* ignore */ } }
  const next = t === "dark" ? "light" : "dark";
  $("#theme-icon").innerHTML = ICONS[next === "dark" ? "moon" : "sun"];
  $("#theme-label").textContent = next === "dark" ? "Dark mode" : "Light mode";
}

function initTheme() {
  applyTheme(currentTheme(), false);
  $("#theme-btn").addEventListener("click", () => applyTheme(currentTheme() === "dark" ? "light" : "dark", true));
  if (window.matchMedia) {
    matchMedia("(prefers-color-scheme: dark)").addEventListener("change", (e) => {
      let saved = null;
      try { saved = localStorage.getItem("autosite.theme"); } catch (err) { /* ignore */ }
      if (!saved) applyTheme(e.matches ? "dark" : "light", false);
    });
  }
}

// ---------------------------------------------------------------- router

function parseHash() {
  const raw = location.hash.replace(/^#\/?/, "");
  const [path, qs] = raw.split("?");
  return { route: path || "search", params: new URLSearchParams(qs || "") };
}

function go(route, params) {
  const qs = params && params.toString();
  location.hash = `#/${route}${qs ? "?" + qs : ""}`;
}

const pages = {};
let currentRoute = null;

function onRoute() {
  const { route, params } = parseHash();
  const name = pages[route] ? route : "search";
  for (const sec of $$(".page")) sec.hidden = sec.dataset.page !== name;
  for (const a of $$(".nav a")) {
    if (a.dataset.route === name) a.setAttribute("aria-current", "page");
    else a.removeAttribute("aria-current");
  }
  const titles = { search: "Search", results: "Leads", history: "History", about: "About" };
  document.title = `${titles[name]} · AutoSite Leads`;
  const changed = currentRoute !== name;
  currentRoute = name;
  if (changed) $("#main").scrollTop = 0;
  pages[name].show(params, changed);
}

// ---------------------------------------------------------------- shared data

async function refreshStats() {
  try {
    const s = await api("GET", "/api/stats");
    app.stats = s;
    if (Array.isArray(s.niches)) setNiches(s.niches);
    $("#nav-count").textContent = s.total ? fmtInt(s.total) : "";
    return s;
  } catch (e) {
    return null;
  }
}

function setNiches(list) {
  if (!list || !list.length) return;
  app.niches = list;
  app.nicheLabel = Object.fromEntries(list.map((n) => [n.key, n.label || n.key]));
}

// ================================================================= SEARCH

const EXAMPLES = [
  "Chicago restaurants without websites",
  "plumbers in Austin TX with a phone number",
  "hair salons in Denver",
  "auto repair Milwaukee",
  "all bakeries in Madison WI",
];

const search = {
  parsed: null,     // last ParsedQuery from server, with user edits applied
  seq: 0,
  runId: null,
  pollTimer: null,
  tickTimer: null,
  startedAt: 0,
  logCount: 0,
};

function initSearch() {
  const ex = $("#examples");
  for (const text of EXAMPLES) {
    ex.append(h("button", {
      type: "button", class: "chip",
      onclick: () => { const q = $("#q"); q.value = text; q.focus(); parseNow(); },
    }, text));
  }
  const q = $("#q");
  const debounced = debounce(parseNow, 250);
  q.addEventListener("input", () => {
    if (!search.runId && $("#page-search").classList.contains("compact")) {
      setCompact(false);
      $("#summary").hidden = true;
    }
    if (!q.value.trim()) { search.parsed = null; search.seq++; $("#understood").hidden = true; return; }
    $("#parsing").hidden = false;
    debounced();
  });
  $("#search-form").addEventListener("submit", (e) => { e.preventDefault(); startSearch(); });
  // Enter always lands here, even while a search runs or the button is off,
  // so it explains itself instead of doing nothing.
  q.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.isComposing) { e.preventDefault(); startSearch(); }
  });
  $("#run-btn").addEventListener("click", startSearch);
  $("#cancel-btn").addEventListener("click", cancelRun);

  $("#f-niche").addEventListener("change", (e) => edit({ niche: e.target.value, niche_known: true }));
  $("#f-city").addEventListener("input", (e) => edit({ city: e.target.value }, false));
  $("#f-city").addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); startSearch(); } });
  $("#f-phone").addEventListener("change", (e) => edit({ require_phone: e.target.checked }));
  segInit($("#f-website"), (v) => edit({ website: v }));
  segInit($("#f-source"), (v) => edit({ source: v }));
}

/** Can OpenStreetMap search this business type? Only the built-in types. */
function nicheHasOsm(key) {
  const n = app.niches.find((x) => x.key === key);
  return !!(n && n.osm);
}

/** Why the current search can't run, or "" when it can. */
function blockReason(p) {
  if (!p) return "";
  const hasKey = !!(app.stats && app.stats.google_key);
  const source = p.source || "auto";
  if (source === "google" && !hasKey) {
    return "Google needs an API key, and none is set. Choose OpenStreetMap (free) or Auto instead.";
  }
  const usesOsm = source === "osm" || (source === "auto" && !hasKey);
  if (usesOsm && p.niche && !nicheHasOsm(p.niche)) {
    return `The free map data can't look for "${p.niche}" yet. Pick one of these business types instead.`;
  }
  return "";
}

function updateButtons() {
  const p = search.parsed;
  const why = blockReason(p);
  const ready = !!p && !!p.niche && !!(p.city || "").trim() && !search.runId && !why;
  $("#run-btn").disabled = !ready;
  const find = $("#find-btn");
  find.disabled = !!why;
  find.title = why || "";
  find.classList.toggle("busy", !!search.runId);
}

function segInit(root, onPick) {
  root.addEventListener("click", (e) => {
    const b = e.target.closest("button[data-v]");
    if (!b) return;
    segSet(root, b.dataset.v);
    onPick(b.dataset.v);
  });
  root.addEventListener("keydown", (e) => {
    if (e.key !== "ArrowRight" && e.key !== "ArrowLeft") return;
    const btns = $$("button[data-v]", root);
    const i = btns.findIndex((b) => b.getAttribute("aria-checked") === "true");
    const j = (i + (e.key === "ArrowRight" ? 1 : btns.length - 1)) % btns.length;
    btns[j].focus(); btns[j].click(); e.preventDefault();
  });
}

function segSet(root, value) {
  for (const b of $$("button[data-v]", root)) {
    const on = b.dataset.v === (value ?? "");
    b.setAttribute("aria-checked", on ? "true" : "false");
    b.tabIndex = on ? 0 : -1;
  }
}

async function parseNow() {
  const text = $("#q").value.trim();
  if (!text) return;
  const my = ++search.seq;
  try {
    const p = await api("POST", "/api/parse", { q: text });
    if (my !== search.seq) return;       // a newer keystroke won
    if (Array.isArray(p.niches)) setNiches(p.niches);
    search.parsed = p;
    renderUnderstood();
    updateButtons();
  } catch (e) {
    if (my === search.seq) toast(e.message, "err");
  } finally {
    if (my === search.seq) $("#parsing").hidden = true;
  }
}

function edit(patch, rerender = true) {
  if (!search.parsed) return;
  Object.assign(search.parsed, patch);
  if ("niche" in patch) {
    search.parsed.suggestions = [];
    search.parsed.keyword = null;
  }
  // Edits can fix the problems the parser warned about.
  search.parsed.warnings = (search.parsed.warnings || []).filter((w) => {
    if ("city" in patch && /city/i.test(w)) return false;
    if ("niche" in patch && /(business|type|niche)/i.test(w)) return false;
    return true;
  });
  if (rerender) renderUnderstood(); else renderWarnings();
}

function renderUnderstood() {
  const p = search.parsed;
  if (!p) return;
  // While a search runs its progress owns the stage; a new parsed card waits.
  $("#understood").hidden = !!search.runId;

  const sel = $("#f-niche");
  sel.replaceChildren();
  sel.append(h("option", { value: "" }, "Choose a business type…"));
  const known = app.niches.slice().sort((a, b) => (a.label || a.key).localeCompare(b.label || b.key));
  if (p.niche && !app.nicheLabel[p.niche]) {
    sel.append(h("option", { value: p.niche }, `"${p.niche}" (custom, Google only)`));
  }
  for (const n of known) sel.append(h("option", { value: n.key }, n.label || n.key));
  sel.value = p.niche || "";

  const city = $("#f-city");
  if (document.activeElement !== city) city.value = p.city || "";
  segSet($("#f-website"), p.website || "none");
  segSet($("#f-source"), p.source || "auto");
  const noKey = !(app.stats && app.stats.google_key);
  const g = $("#f-source button[data-v=google]");
  g.disabled = noKey;
  g.title = noKey ? "Needs a Google Places API key (add it to the .env file)" : "";
  $("#google-why").textContent = noKey ? " · needs an API key" : "";
  $("#f-phone").checked = !!p.require_phone;
  renderWarnings();
}

function renderWarnings() {
  const p = search.parsed;
  const ul = $("#warnings");
  ul.replaceChildren();
  $("#fld-niche").classList.toggle("missing", !p.niche);
  $("#fld-city").classList.toggle("missing", !(p.city || "").trim());
  const why = blockReason(p);
  if (why) {
    const li = h("li", null, h("div", { class: "note block" }, icon("alert"), h("div", null, why)));
    const sug = (p.suggestions || []).slice(0, 3);
    if (sug.length && !/API key/.test(why)) {
      li.append(h("div", { class: "suggest" },
        h("span", { class: "ex-label" }, "Did you mean"),
        ...sug.map((x) => h("button", {
          type: "button", class: "chip",
          onclick: () => { edit({ niche: x.key, niche_known: true }); },
        }, x.label))));
    }
    ul.append(li);
  }
  for (const w of p.warnings || []) {
    if (why && /business type I know|OpenStreetMap only covers/i.test(w)) continue;   // said above
    ul.append(h("li", null, h("div", { class: "note" }, icon("warn"), h("div", null, w))));
  }
  const hasKey = app.stats && app.stats.google_key;
  let cost;
  if (why) cost = "Fix the problem above to run this search.";
  else if (p.source === "google") cost = "Uses Google Places credits (capped by your budget).";
  else if (p.source === "osm") cost = "OpenStreetMap is free. No-website results need a quick manual check.";
  else cost = hasKey ? "Auto picks Google when your key is set, else OpenStreetMap." : "Free: uses OpenStreetMap (no Google key set).";
  $("#cost-note").textContent = cost;
  updateButtons();
}

function searchBody() {
  const p = search.parsed;
  const body = { q: $("#q").value.trim() };
  if (p) {
    Object.assign(body, {
      niche: p.niche || "", city: (p.city || "").trim(), website: p.website || "none",
      require_phone: !!p.require_phone, source: p.source || "auto",
    });
  }
  return body;
}

function setCompact(on) {
  $("#page-search").classList.toggle("compact", on);
  if (on) $("#understood").hidden = true;
}

async function startSearch() {
  if (search.runId) { toast("A search is already running. It'll finish in a moment.", "info"); return; }
  const text = $("#q").value.trim();
  if (!text && !search.parsed) { $("#q").focus(); toast("Type what you're looking for first.", "info"); return; }
  if (!search.parsed || search.seq && $("#parsing").hidden === false) await parseNow();
  const p = search.parsed;
  if (!p) return;
  if (!p.niche) { toast("Pick a business type first.", "err"); $("#f-niche").focus(); return; }
  if (!(p.city || "").trim()) { toast("Add a city first.", "err"); $("#f-city").focus(); return; }

  const why = blockReason(p);
  if (why) { toast(why, "err", 6000); return; }

  // Remember what the parser said it couldn't filter on, for the summary.
  search.note = p.keyword ? { keyword: p.keyword,
    text: (p.warnings || []).find((w) => w.toLowerCase().includes(String(p.keyword).toLowerCase())) || "" } : null;
  $("#find-btn").disabled = true;
  $("#run-btn").disabled = true;
  try {
    const r = await api("POST", "/api/search", searchBody());
    beginTracking(r.run_id, `Searching ${p.city} for ${nicheNoun(p.niche)}…`);
  } catch (e) {
    if (e.data && Array.isArray(e.data.suggestions)) p.suggestions = e.data.suggestions;
    renderWarnings();
    toast(e.message, "err", 6000);
  }
}

function beginTracking(runId, title) {
  search.runId = runId;
  search.startedAt = Date.now();
  search.logCount = 0;
  $("#summary").hidden = true;
  setCompact(true);
  $("#cancel-btn").disabled = false;
  $("#cancel-btn").textContent = "Cancel";
  $("#progress").hidden = false;
  $("#progress-title").textContent = title || "Searching…";
  $("#log").replaceChildren();
  $("#elapsed").textContent = "0s";
  $("#nav-live").hidden = false;
  updateButtons();
  clearInterval(search.tickTimer);
  search.tickTimer = setInterval(() => {
    const s = Math.round((Date.now() - search.startedAt) / 1000);
    $("#elapsed").textContent = s < 60 ? `${s}s` : `${Math.floor(s / 60)}m ${s % 60}s`;
  }, 500);
  poll();
}

async function poll() {
  clearTimeout(search.pollTimer);
  const id = search.runId;
  if (!id) return;
  let run;
  try {
    run = await api("GET", `/api/runs/${id}`);
  } catch (e) {
    search.pollTimer = setTimeout(poll, 1500);
    return;
  }
  if (id !== search.runId) return;
  const lines = run.log || [];
  const log = $("#log");
  for (let i = search.logCount; i < lines.length; i++) log.append(h("li", null, lines[i]));
  if (lines.length !== search.logCount) log.scrollTop = log.scrollHeight;
  search.logCount = lines.length;

  if (run.status === "running") {
    search.pollTimer = setTimeout(poll, 600);
    return;
  }
  finishTracking(run);
}

async function cancelRun() {
  const id = search.runId;
  if (!id) return;
  const btn = $("#cancel-btn");
  btn.disabled = true;
  btn.textContent = "Cancelling…";
  try {
    await api("POST", `/api/runs/${id}/cancel`, {});
    poll();      // the run is now 'cancelled': pick that up straight away
  } catch (e) {
    btn.disabled = false;
    btn.textContent = "Cancel";
    toast(e.message, "err");
  }
}

async function finishTracking(run) {
  clearInterval(search.tickTimer);
  search.runId = null;
  $("#nav-live").hidden = true;
  $("#progress").hidden = true;
  await refreshStats();
  if (run.status === "cancelled") {
    $("#summary").hidden = true;
    setCompact(false);
    if (search.parsed) renderUnderstood();
    updateButtons();
    toast("Search cancelled.", "info");
    loadRecent();
    return;
  }
  const typedNew = $("#q").value.trim() && $("#q").value.trim() !== (run.query || "").trim();
  if (search.parsed && typedNew) renderUnderstood();    // they wrote a new query meanwhile
  updateButtons();
  renderSummary(run);
  loadRecent();
  if (run.status === "done") {
    if (currentRoute !== "search") toast(`Search finished: ${run.query || "done"}`, "ok");
  } else if (currentRoute !== "search") {
    toast(run.message || "The search failed.", "err", 6000);
  }
}

function runFilters(run) {
  const f = new URLSearchParams();
  f.set("run_id", run.id);
  const website = run.website || "none";
  if (website !== "any") f.set("website", website);
  // "No website" leads worth contacting: leave out chains and closed shops.
  if (website === "none") f.set("status", "qualified");
  if (run.require_phone) f.set("has_phone", "1");
  return f;
}

async function renderSummary(run) {
  const box = $("#summary");
  box.replaceChildren();
  box.hidden = false;
  box.classList.remove("neutral");
  box.classList.toggle("error", run.status !== "done");

  if (run.status !== "done") {
    const retry = !(run.summary && run.summary.retryable === false);
    box.append(
      h("div", { class: "summary-head" },
        h("div", { class: "summary-icon" }, icon("alert")),
        h("div", null,
          h("h2", null, "The search didn't finish"),
          h("div", { class: "sub" }, run.message || "Something went wrong."))),
      h("div", { class: "actions" },
        retry ? h("button", { class: "btn btn-primary", type: "button", onclick: startSearch }, icon("refresh"), "Try again") : null,
        h("button", { class: retry ? "btn btn-ghost" : "btn btn-primary", type: "button", onclick: changeSearch }, "Change the search")));
    if (search.logCount) {
      box.append(h("details", { style: "margin-top:14px" },
        h("summary", { style: "cursor:pointer;color:var(--muted);font-size:13px" }, "Show the log"),
        h("ol", { class: "log", style: "margin-top:8px" }, ...(run.log || []).map((l) => h("li", null, l)))));
    }
    return;
  }

  const s = run.summary || {};
  const filters = runFilters(run);
  let n = null;
  try {
    const r = await api("GET", `/api/leads?${filters}&per_page=1`);
    n = r.total;
  } catch (e) { /* fall back to summary counts */ }
  if (n === null) n = s.matching ?? s.qualified ?? run.qualified ?? 0;

  // Leads exist but the phone filter removed them all.
  const qualified = s.qualified ?? run.qualified ?? 0;
  let noPhoneFilters = null, withoutPhone = 0;
  if (n === 0 && run.require_phone && qualified > 0) {
    noPhoneFilters = new URLSearchParams(filters);
    noPhoneFilters.delete("has_phone");
    try {
      withoutPhone = (await api("GET", `/api/leads?${noPhoneFilters}&per_page=1`)).total || 0;
    } catch (e) { withoutPhone = qualified; }
  }
  const found = s.found ?? run.found ?? 0;
  const nothing = found === 0;

  const area = s.area || run.city || "";
  const source = s.source || run.source;
  const what = nicheNoun(run.niche);
  const tiles = [
    ["Found", s.found ?? run.found, false],
    ["New to you", s.new ?? run.new, false],
    ["No website", s.qualified ?? run.qualified, true],
    ["Have a website", s.has_website, false],
  ];
  let title;
  if (nothing) title = "Nothing found";
  else if (withoutPhone) title = "No leads with a phone number";
  else if (n === 0) title = "No matching leads this time";
  else title = `${plural(n, "lead")} ready`;
  box.classList.toggle("neutral", nothing || n === 0);
  box.append(
    h("div", { class: "summary-head" },
      h("div", { class: "summary-icon" }, icon(nothing || n === 0 ? "info" : "check")),
      h("div", null,
        h("h2", null, title),
        h("div", { class: "sub" },
          `${what ? what[0].toUpperCase() + what.slice(1) : "Businesses"} in ${area}` +
          ` · ${SOURCE_LABEL[source] || source || ""}` +
          (run.started_at && run.finished_at ? ` · ${duration(run.started_at, run.finished_at)}` : "")))),
    h("div", { class: "stats" }, ...tiles.map(([k, v, hl]) =>
      h("div", { class: `stat${hl ? " hl" : ""}` }, h("div", { class: "v" }, fmtInt(v ?? 0)), h("div", { class: "k" }, k)))),
  );
  if (nothing) {
    box.append(h("div", { class: "note info" }, icon("info"),
      h("div", null, `No ${what} turned up in ${area || "that area"}. Try another business type or a bigger city.`)));
  } else if (withoutPhone) {
    box.append(h("div", { class: "note info" }, icon("phone"),
      h("div", null, `${plural(withoutPhone, "business", "businesses")} ${withoutPhone === 1 ? "has" : "have"} no website, but none list a phone number.`)));
  }
  if (s.disqualified) {
    box.append(h("div", { class: "note info" }, icon("filter"),
      h("div", null, `${plural(s.disqualified, "chain or closed business", "chains or closed businesses")} filtered out.`)));
  }
  if (search.note && search.note.keyword) {
    const kw = search.note.keyword;
    box.append(h("div", { class: "note info", style: "margin-top:8px" }, icon("info"),
      h("div", null, search.note.text || `I can't filter by "${kw}" yet, so this searched all ${what}.`)));
  }
  if (s.note && source !== "osm") box.append(h("div", { class: "note info", style: "margin-top:8px" }, icon("info"), h("div", null, s.note)));
  if (!nothing && source === "osm" && (run.website || "none") !== "has") {
    box.append(h("div", { class: "note", style: "margin-top:8px" }, icon("warn"),
      h("div", null, h("b", null, "These are unverified. "),
        "OpenStreetMap often misses websites, so check each lead's Google Maps link before you reach out.")));
  }
  const actions = h("div", { class: "actions" });
  if (withoutPhone) {
    actions.append(
      h("button", { class: "btn btn-primary", type: "button", onclick: () => go("results", noPhoneFilters) },
        `View ${withoutPhone} without the phone filter`, icon("arrowRight")));
  } else if (n > 0) {
    actions.append(
      h("button", { class: "btn btn-primary", type: "button",
                    onclick: () => go("results", filters) },
        `View ${plural(n, "lead")}`, icon("arrowRight")),
      h("button", { class: "btn", type: "button",
                    onclick: () => download("xlsx", filters, run) }, icon("download"), "Export .xlsx"));
  }
  actions.append(h("span", { class: "spacer" }),
    h("button", { class: n > 0 || withoutPhone ? "btn btn-ghost" : "btn btn-primary", type: "button", onclick: newSearch }, "New search"));
  box.append(actions);
  if (currentRoute === "search") actions.querySelector(".btn-primary").focus({ preventScroll: true });
}

function changeSearch() {
  setCompact(false);
  $("#summary").hidden = true;
  if (search.parsed) renderUnderstood();
  $("#q").focus();
}

function newSearch() {
  $("#summary").hidden = true;
  setCompact(false);
  const q = $("#q");
  q.value = "";
  search.parsed = null;
  $("#understood").hidden = true;
  q.focus();
}

async function loadRecent() {
  let runs;
  try { runs = (await api("GET", "/api/runs?limit=5")).runs || []; } catch (e) { return; }
  const list = $("#recent-list");
  list.replaceChildren();
  const done = runs.filter((r) => r.status !== "running").slice(0, 5);
  $("#recent").hidden = done.length === 0;
  for (const r of done) {
    list.append(h("button", {
      type: "button", class: "recent-item",
      onclick: () => (r.status === "done" ? go("results", runFilters(r)) : (($("#q").value = r.query || ""), parseNow())),
    },
      icon(r.status === "error" ? "alert" : "history"),
      h("span", { class: "q" }, r.query || `${nicheName(r.niche)} in ${r.city}`),
      h("span", { class: "meta" }, r.status === "error" ? "failed" : `${fmtInt(r.qualified ?? 0)} leads · ${timeAgo(r.started_at)}`)));
  }
}

pages.search = {
  show(params, changed) {
    const q = params.get("q");
    if (q) { $("#q").value = q; parseNow(); history.replaceState(null, "", "#/search"); }
    loadRecent();
    if (changed && !search.runId && $("#summary").hidden) $("#q").focus();
  },
};

// ================================================================= RESULTS

const COLUMNS = [
  { key: "name", label: "Business", sort: "name" },
  { key: "phone", label: "Phone", sort: "phone" },
  { key: "address", label: "Address" },
  { key: "city", label: "City", sort: "city" },
  { key: "niche", label: "Type", sort: "niche" },
  { key: "status", label: "Status", sort: "status" },
  { key: "source", label: "Source" },
  { key: "created_at", label: "Added", sort: "created_at" },
];

const FILTER_KEYS = ["q", "status", "niche", "city", "source", "website", "has_phone", "run_id"];

const results = {
  f: new URLSearchParams(),
  rows: [],
  total: 0,
  seq: 0,
  facets: null,
  runCache: {},
  activeId: null,
};

function rget(k, d = "") { return results.f.get(k) ?? d; }

function setFilter(changes, { resetPage = true } = {}) {
  for (const [k, v] of Object.entries(changes)) {
    if (v === "" || v === null || v === undefined || v === false) results.f.delete(k);
    else results.f.set(k, v === true ? "1" : String(v));
  }
  if (resetPage) results.f.delete("page");
  const qs = results.f.toString();
  history.replaceState(null, "", `#/results${qs ? "?" + qs : ""}`);
  // Filter counts follow the other filters, so they reload when one changes.
  if (Object.keys(changes).some((k) => FILTER_KEYS.includes(k))) loadFacets();
  loadLeads();
}

/** Hide City / Type when they'd show the same value on every row. */
function visibleColumns() {
  const fc = results.facets || {};
  const one = (k) => !!rget(k) || Object.keys(fc[k === "city" ? "cities" : "niches"] || {}).length === 1;
  return COLUMNS.filter((c) => !(c.key === "city" && one("city")) && !(c.key === "niche" && one("niche")));
}

let headKey = "";
function renderHead() {
  const cols = visibleColumns();
  const key = cols.map((c) => c.key).join();
  if (key === headKey) return cols;
  headKey = key;
  const head = $("#grid-head");
  head.replaceChildren();
  for (const c of cols) {
    const th = h("th", { scope: "col", class: `col-${c.key}`, dataset: { key: c.key } });
    if (c.sort) {
      th.append(h("button", { type: "button", onclick: () => toggleSort(c.sort) }, c.label, icon("arrowUp", "i arrow")));
    } else {
      th.append(h("span", { class: "plain" }, c.label));
    }
    head.append(th);
  }
  return cols;
}

function initResults() {
  const debouncedQ = debounce((v) => setFilter({ q: v.trim() }), 250);
  $("#r-q").addEventListener("input", (e) => debouncedQ(e.target.value));
  $("#r-niche").addEventListener("change", (e) => setFilter({ niche: e.target.value }));
  $("#r-city").addEventListener("change", (e) => setFilter({ city: e.target.value }));
  $("#r-source").addEventListener("change", (e) => setFilter({ source: e.target.value }));
  $("#r-phone").addEventListener("change", (e) => setFilter({ has_phone: e.target.checked }));
  $("#pg-size").addEventListener("change", (e) => setFilter({ per_page: e.target.value }));
  $("#pg-prev").addEventListener("click", () => setFilter({ page: Math.max(1, +rget("page", 1) - 1) }, { resetPage: false }));
  $("#pg-next").addEventListener("click", () => setFilter({ page: +rget("page", 1) + 1 }, { resetPage: false }));

  // export menu
  const btn = $("#export-btn"), menu = $("#export-menu");
  btn.addEventListener("click", (e) => { e.stopPropagation(); menu.hidden ? openMenu() : closeMenu(); });
  menu.addEventListener("click", (e) => {
    const b = e.target.closest("button[data-fmt]");
    if (!b) return;
    closeMenu();
    download(b.dataset.fmt, exportFilters());
  });
  menu.addEventListener("keydown", (e) => {
    const items = $$("button[data-fmt]", menu);
    const i = items.indexOf(document.activeElement);
    if (e.key === "ArrowDown") { items[(i + 1) % items.length].focus(); e.preventDefault(); }
    if (e.key === "ArrowUp") { items[(i - 1 + items.length) % items.length].focus(); e.preventDefault(); }
    if (e.key === "Tab") closeMenu();
  });
  document.addEventListener("click", (e) => { if (!menu.hidden && !menu.contains(e.target)) closeMenu(); });

  // table keyboard: Enter on a focused row opens it; arrows move.
  $("#grid-body").addEventListener("keydown", (e) => {
    const tr = e.target.closest("tr[data-id]");
    if (!tr) return;
    if (e.key === "Enter" || e.key === " ") { e.preventDefault(); openLead(+tr.dataset.id); }
    if (e.key === "ArrowDown" && tr.nextElementSibling) { tr.nextElementSibling.focus(); e.preventDefault(); }
    if (e.key === "ArrowUp" && tr.previousElementSibling) { tr.previousElementSibling.focus(); e.preventDefault(); }
  });
}

function openMenu() {
  const menu = $("#export-menu");
  menu.hidden = false;
  $("#export-btn").setAttribute("aria-expanded", "true");
  $("#export-head").textContent = results.total
    ? `Exports all ${plural(results.total, "lead")} that match your filters`
    : "No leads match your filters";
  for (const b of $$("button[data-fmt]", menu)) b.disabled = !results.total;
  const first = menu.querySelector("button[data-fmt]:not(:disabled)");
  if (first) first.focus();
}

function closeMenu() {
  const menu = $("#export-menu");
  if (menu.hidden) return false;
  menu.hidden = true;
  $("#export-btn").setAttribute("aria-expanded", "false");
  return true;
}

function exportFilters() {
  const f = new URLSearchParams();
  for (const k of FILTER_KEYS) if (results.f.get(k)) f.set(k, results.f.get(k));
  if (results.f.get("sort")) f.set("sort", results.f.get("sort"));
  if (results.f.get("dir")) f.set("dir", results.f.get("dir"));
  return f;
}

async function download(fmt, filters) {
  let res;
  try {
    res = await fetch(`/api/export.${fmt}?${filters}`);
  } catch (e) {
    setStopped(true);
    toast("Can't reach the AutoSite app. Is it still running?", "err", 6000);
    return;
  }
  if (!res.ok) {
    let msg = `The export failed (${res.status}).`;
    try { msg = (await res.json()).error || msg; } catch (e) { /* not JSON */ }
    toast(msg, "err", 6000);
    return;
  }
  const m = /filename\*?=(?:UTF-8'')?"?([^";]+)"?/i.exec(res.headers.get("Content-Disposition") || "");
  const name = m ? decodeURIComponent(m[1]) : `leads.${fmt}`;
  const url = URL.createObjectURL(await res.blob());
  const a = h("a", { href: url, download: name });
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10000);
  toast(`Saved ${name} to your Downloads folder`, "ok");
}

function toggleSort(key) {
  const cur = rget("sort", "name"), dir = rget("dir", "asc");
  const next = cur === key ? (dir === "asc" ? "desc" : "asc") : (key === "created_at" ? "desc" : "asc");
  setFilter({ sort: key, dir: next }, { resetPage: true });
}

let facetSeq = 0;
async function loadFacets() {
  const my = ++facetSeq;
  const f = new URLSearchParams();
  for (const k of FILTER_KEYS) if (results.f.get(k)) f.set(k, results.f.get(k));
  let fc = null;
  try { fc = await api("GET", `/api/facets?${f}`); } catch (e) { /* keep the old counts */ }
  if (my !== facetSeq) return;       // a newer filter change won
  if (fc) results.facets = fc;
  renderFacetControls();
  if (results.rows.length && headKey !== visibleColumns().map((c) => c.key).join()) {
    renderHead();
    const per = +rget("per_page", 50), page = +rget("page", 1);
    renderGrid(page, per, Math.max(1, Math.ceil(results.total / per)));
    renderSortHeaders();
  }
}

function fillSelect(sel, allLabel, entries, value, labelFn) {
  sel.replaceChildren(h("option", { value: "" }, allLabel));
  const keys = Object.keys(entries || {});
  if (value && !keys.includes(value)) keys.unshift(value);
  for (const k of keys) {
    const n = entries && entries[k];
    sel.append(h("option", { value: k }, `${labelFn ? labelFn(k) : k}${n !== undefined ? `  (${fmtInt(n)})` : ""}`));
  }
  sel.value = value || "";
}

function renderFacetControls() {
  const fc = results.facets || {};
  fillSelect($("#r-niche"), "All business types", fc.niches, rget("niche"), nicheName);
  fillSelect($("#r-city"), "All cities", fc.cities, rget("city"));
  const src = $("#r-source");
  src.value = rget("source");
  $("#r-q").value = document.activeElement === $("#r-q") ? $("#r-q").value : rget("q");
  $("#r-phone").checked = rget("has_phone") === "1";
  $("#pg-size").value = rget("per_page", "50");
  renderStatusChips();
}

let chipSeq = 0;
async function renderStatusChips() {
  const my = ++chipSeq;
  // Build the whole row first and swap it in at the end: awaiting in the
  // middle of editing the live row is what used to draw it twice.
  const nodes = [h("span", { class: "lbl" }, "Status")];
  const counts = (results.facets && results.facets.statuses) || {};
  const selected = new Set(rget("status").split(",").filter(Boolean));
  const shown = STATUSES.filter((s) => counts[s] || selected.has(s));
  for (const s of shown) {
    nodes.push(h("button", {
      type: "button", class: "fchip", "aria-pressed": selected.has(s) ? "true" : "false",
      onclick: () => {
        selected.has(s) ? selected.delete(s) : selected.add(s);
        setFilter({ status: STATUSES.filter((x) => selected.has(x)).join(",") });
      },
    }, STATUS_LABEL[s], h("span", { class: "n" }, fmtInt(counts[s] || 0))));
  }
  const website = rget("website");
  if (website) {
    nodes.push(h("button", {
      type: "button", class: "fchip from-run", title: "Click to stop filtering by website",
      "aria-label": `Website filter: ${WEBSITE_LABEL[website] || website}. Remove this filter`,
      onclick: () => setFilter({ website: "" }),
    }, icon("globe"), h("span", { class: "lbl-txt" }, `Website: ${WEBSITE_LABEL[website] || website}`), icon("x")));
  }
  const runId = rget("run_id");
  if (runId) {
    let label = `Search #${runId}`;
    const run = results.runCache[runId] || await api("GET", `/api/runs/${runId}`).catch(() => null);
    if (run) { results.runCache[runId] = run; label = run.query || `${nicheName(run.niche)} in ${run.city}`; }
    if (my !== chipSeq) return;      // a newer render took over while we waited
    nodes.push(h("button", {
      type: "button", class: "fchip from-run", title: "Showing leads from one search. Click to show all.",
      "aria-label": `From search: ${label}. Remove this filter`,
      onclick: () => setFilter({ run_id: "" }),
    }, icon("history"), h("span", { class: "lbl-txt" }, `From: ${label}`), icon("x")));
  }
  if (FILTER_KEYS.some((k) => rget(k))) {
    nodes.push(h("button", { type: "button", class: "btn btn-ghost btn-sm clear", onclick: clearFilters }, "Clear filters"));
  }
  if (my !== chipSeq) return;
  $("#status-chips").replaceChildren(...nodes);
}

function clearFilters() {
  for (const k of FILTER_KEYS) results.f.delete(k);
  setFilter({ run_id: "" });     // changes the URL and reloads counts and rows
  renderFacetControls();
}

function skeletonRows(n) {
  const body = $("#grid-body");
  body.replaceChildren();
  for (let i = 0; i < n; i++) {
    body.append(h("tr", { class: "loading-row", "aria-hidden": "true" },
      ...visibleColumns().map((c, j) => h("td", { style: "padding:14px" },
        h("div", { class: "skel", style: `width:${[70, 55, 80, 50, 45, 40, 40, 35][j]}%` })))));
  }
}

async function loadLeads() {
  const my = ++results.seq;
  const f = new URLSearchParams(results.f);
  if (!f.get("per_page")) f.set("per_page", "50");
  const slow = setTimeout(() => { if (my === results.seq && !results.rows.length) skeletonRows(8); }, 120);
  let data;
  try {
    data = await api("GET", `/api/leads?${f}`);
  } catch (e) {
    clearTimeout(slow);
    if (my !== results.seq) return;
    renderGridError(e.message);
    return;
  }
  clearTimeout(slow);
  if (my !== results.seq) return;
  results.rows = data.rows || [];
  results.total = data.total || 0;
  const page = data.page || 1, per = data.per_page || 50;
  const pages = Math.max(1, Math.ceil(results.total / per));
  if (page > pages && results.total) { setFilter({ page: pages }, { resetPage: false }); return; }
  renderHead();
  renderGrid(page, per, pages);
  renderSortHeaders();
  const osmRows = results.rows.some((r) => r.source === "osm");
  $("#osm-note").hidden = !osmRows || rget("website") === "has";
}

function renderSortHeaders() {
  const sort = rget("sort", "name"), dir = rget("dir", "asc");
  for (const th of $$("#grid-head th")) {
    const c = COLUMNS.find((x) => x.key === th.dataset.key);
    if (c && c.sort === sort) th.setAttribute("aria-sort", dir === "desc" ? "descending" : "ascending");
    else th.removeAttribute("aria-sort");
  }
}

function cell(row, key) {
  const v = row[key];
  switch (key) {
    case "name":
      return h("td", { class: "col-name" },
        h("div", { class: "name", title: row.name || "" }, row.name || "Unnamed"),
        row.category && row.category !== nicheName(row.niche) ? h("div", { class: "cat", title: row.category }, row.category) : null);
    case "phone":
      return h("td", { class: "phone col-phone" }, fmtPhone(v) || h("span", { class: "dim" }, "—"));
    case "address":
      return h("td", { class: "col-address", title: v || "" }, v || h("span", { class: "dim" }, "—"));
    case "niche":
      return h("td", { class: "col-niche", title: nicheName(v) }, nicheName(v) || h("span", { class: "dim" }, "—"));
    case "status":
      return h("td", { class: "col-status" }, statusBadge(v));
    case "source":
      return h("td", { class: "col-source" }, h("span", { class: "tag" }, v === "osm" ? "OSM" : v || "—"));
    case "created_at":
      return h("td", { class: "num dim col-created_at", title: v || "" }, timeAgo(v));
    default:
      return h("td", { class: `col-${key}`, title: v ?? "" }, v ?? "");
  }
}

function renderGrid(page, per, pages) {
  const cols = visibleColumns();
  const body = $("#grid-body");
  const empty = $("#grid-empty");
  body.replaceChildren();
  $("#grid").hidden = results.rows.length === 0;
  empty.hidden = results.rows.length !== 0;
  for (const r of results.rows) {
    const tr = h("tr", { tabindex: "0", dataset: { id: r.id }, class: r.id === results.activeId ? "active" : null,
                         onclick: () => openLead(r.id) },
      ...cols.map((c) => cell(r, c.key)));
    body.append(tr);
  }
  if (!results.rows.length) renderEmpty();
  const from = results.total ? (page - 1) * per + 1 : 0;
  const to = Math.min(results.total, page * per);
  $("#pg-range").textContent = results.total ? `${fmtInt(from)}–${fmtInt(to)} of ${fmtInt(results.total)}` : "";
  $("#pg-prev").disabled = page <= 1;
  $("#pg-next").disabled = page >= pages;
  $("#pager").hidden = !results.total;
  const any = FILTER_KEYS.some((k) => rget(k));
  $("#results-sub").textContent = any
    ? `${plural(results.total, "lead")} match your filters`
    : `${plural(results.total, "lead")} in your database`;
}

function renderEmpty() {
  const empty = $("#grid-empty");
  const any = FILTER_KEYS.some((k) => rget(k));
  const totalAll = app.stats ? app.stats.total : 0;
  empty.replaceChildren(any && totalAll
    ? h("div", { class: "empty" },
        h("div", { class: "empty-icon" }, icon("filter")),
        h("h2", null, "Nothing matches these filters"),
        h("p", null, "Try removing a filter or searching for something else."),
        h("button", { class: "btn", type: "button", onclick: clearFilters }, "Clear filters"))
    : h("div", { class: "empty" },
        h("div", { class: "empty-icon" }, icon("inbox")),
        h("h2", null, "No leads yet"),
        h("p", null, "Run a search like \u201cChicago restaurants without websites\u201d and your leads will show up here."),
        h("a", { class: "btn btn-primary", href: "#/search" }, icon("search"), "Start a search")));
}

function renderGridError(msg) {
  $("#grid").hidden = true;
  const empty = $("#grid-empty");
  empty.hidden = false;
  empty.replaceChildren(h("div", { class: "empty" },
    h("div", { class: "empty-icon" }, icon("alert")),
    h("h2", null, "Couldn't load leads"),
    h("p", null, msg),
    h("button", { class: "btn", type: "button", onclick: loadLeads }, icon("refresh"), "Try again")));
  $("#pager").hidden = true;
}

pages.results = {
  show(params) {
    results.f = new URLSearchParams(params);
    renderFacetControls();
    loadFacets();
    loadLeads();
  },
};

// ---------------------------------------------------------------- drawer

const drawer = { lead: null, lastFocus: null, dirty: false };

function openLead(id) {
  const lead = results.rows.find((r) => r.id === id);
  if (!lead) return;
  results.activeId = id;
  for (const tr of $$("#grid-body tr")) tr.classList.toggle("active", +tr.dataset.id === id);
  drawer.lead = lead;
  drawer.lastFocus = document.activeElement;
  drawer.dirty = false;
  renderDrawer(lead);
  const d = $("#drawer");
  d.classList.add("open");
  d.setAttribute("aria-hidden", "false");
  $("#backdrop").classList.add("open");
  setTimeout(() => $("#drawer-close").focus(), 30);
}

function closeDrawer() {
  const d = $("#drawer");
  if (!d.classList.contains("open")) return false;
  if (drawer.dirty && !confirm("Discard your unsaved changes to this lead?")) return true;
  d.classList.remove("open");
  d.setAttribute("aria-hidden", "true");
  $("#backdrop").classList.remove("open");
  results.activeId = null;
  for (const tr of $$("#grid-body tr.active")) tr.classList.remove("active");
  drawer.lead = null;
  if (drawer.lastFocus && document.contains(drawer.lastFocus)) drawer.lastFocus.focus();
  return true;
}

function linkBtn(href, iconName, label, sub) {
  return h("a", { class: "link-btn", href, target: "_blank", rel: "noopener noreferrer" },
    icon(iconName), h("span", null, label), sub ? h("span", { class: "sub" }, sub) : null, icon("ext"));
}

function safeUrl(u) {
  if (!u) return null;
  let s = String(u).trim();
  if (!/^[a-z][a-z0-9+.-]*:/i.test(s)) s = "https://" + s;
  try {
    const url = new URL(s);
    return url.protocol === "http:" || url.protocol === "https:" ? url.href : null;
  } catch (e) { return null; }
}

function renderDrawer(l) {
  $("#drawer-title").textContent = l.name || "Unnamed business";
  const meta = $("#drawer-meta");
  meta.replaceChildren(statusBadge(l.status),
    h("span", { class: "tag" }, l.source === "osm" ? "OpenStreetMap" : "Google"),
    l.category ? h("span", { class: "tag" }, l.category) : null);

  const body = $("#drawer-body");
  body.replaceChildren();

  if (l.unverified ?? (l.source === "osm" && !l.website && ["qualified", "new"].includes(l.status))) {
    body.append(h("div", { class: "note" }, icon("warn"),
      h("div", null, h("b", null, "Unverified. "), "OpenStreetMap has no website for this business. Check Google Maps before you reach out.")));
  }

  const links = h("div", { class: "links" });
  const maps = safeUrl(l.maps_url);
  if (maps) links.append(linkBtn(maps, "map", "Open in Google Maps", "check for a website"));
  const osmUrl = safeUrl(l.osm_url);
  if (osmUrl) links.append(linkBtn(osmUrl, "globe", "View on OpenStreetMap"));
  const site = safeUrl(l.website);
  if (site) links.append(linkBtn(site, "globe", "Website", l.website));
  if (l.phone) links.append(h("a", { class: "link-btn", href: `tel:${String(l.phone).replace(/[^\d+]/g, "")}` },
    icon("phone"), h("span", null, fmtPhone(l.phone)), h("span", { class: "sub" }, "call")));
  body.append(h("div", { class: "dsec" }, h("h3", null, "Links"), links));

  const kv = h("dl", { class: "kv" });
  const row = (k, v) => { if (v !== null && v !== undefined && v !== "") kv.append(h("dt", null, k), h("dd", null, v)); };
  row("Address", l.address);
  row("City", l.city);
  row("Phone", fmtPhone(l.phone));
  row("Business type", nicheName(l.niche));
  row("Website", l.website || "None found");
  if (l.rating) row("Rating", `${l.rating} ★ (${fmtInt(l.review_count || 0)} reviews)`);
  row("Why this status", l.status_reason);
  row("Added", l.created_at ? new Date(l.created_at).toLocaleString() : "");
  body.append(h("div", { class: "dsec" }, h("h3", null, "Details"), kv));

  const statusSel = h("select", { class: "select", id: "d-status" },
    ...STATUSES.map((s) => h("option", { value: s }, STATUS_LABEL[s])));
  statusSel.value = l.status;
  const notes = h("textarea", { class: "input", id: "d-notes", rows: "5",
                                placeholder: "Who you spoke to, what they said, next step…" });
  notes.value = l.notes || "";
  const mark = () => { drawer.dirty = statusSel.value !== l.status || notes.value !== (l.notes || ""); };
  statusSel.addEventListener("change", mark);
  notes.addEventListener("input", mark);
  body.append(h("div", { class: "dsec" },
    h("h3", null, "Your notes"),
    h("div", { class: "field" }, h("label", { for: "d-status" }, "Status"), statusSel),
    h("div", { class: "field", style: "margin-top:12px" }, h("label", { for: "d-notes" }, "Notes"), notes)));
}

async function saveDrawer() {
  const l = drawer.lead;
  if (!l) return;
  const status = $("#d-status").value, notes = $("#d-notes").value;
  const btn = $("#drawer-save");
  btn.disabled = true;
  try {
    const updated = await api("PATCH", `/api/leads/${l.id}`, { status, notes });
    const fresh = updated.lead || updated;
    Object.assign(l, fresh);
    drawer.dirty = false;
    toast("Lead saved", "ok");
    renderDrawer(l);
    const tr = $(`#grid-body tr[data-id="${CSS.escape(String(l.id))}"]`);
    if (tr) tr.replaceChildren(...visibleColumns().map((c) => cell(l, c.key)));
    loadFacets();
  } catch (e) {
    toast(e.message, "err", 6000);
  } finally {
    btn.disabled = false;
  }
}

function initDrawer() {
  $("#drawer-close").addEventListener("click", closeDrawer);
  $("#drawer-cancel").addEventListener("click", closeDrawer);
  $("#backdrop").addEventListener("click", closeDrawer);
  $("#drawer-save").addEventListener("click", saveDrawer);
  $("#drawer").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); saveDrawer(); }
    if (e.key === "Tab") {   // keep focus inside the dialog
      const f = $$("a[href], button:not(:disabled), select, textarea, input", $("#drawer"));
      if (!f.length) return;
      if (e.shiftKey && document.activeElement === f[0]) { f[f.length - 1].focus(); e.preventDefault(); }
      else if (!e.shiftKey && document.activeElement === f[f.length - 1]) { f[0].focus(); e.preventDefault(); }
    }
  });
}

// ================================================================= HISTORY

pages.history = {
  async show() {
    const box = $("#runs");
    if (!box.childElementCount) box.append(h("div", { class: "empty" }, h("div", { class: "spinner" })));
    let runs;
    try {
      runs = (await api("GET", "/api/runs?limit=100")).runs || [];
    } catch (e) {
      box.replaceChildren(h("div", { class: "empty" }, h("div", { class: "empty-icon" }, icon("alert")),
        h("h2", null, "Couldn't load history"), h("p", null, e.message)));
      return;
    }
    box.replaceChildren();
    if (!runs.length) {
      box.append(h("div", { class: "empty" },
        h("div", { class: "empty-icon" }, icon("history")),
        h("h2", null, "No searches yet"),
        h("p", null, "Each search you run is listed here with what it found."),
        h("a", { class: "btn btn-primary", href: "#/search" }, icon("search"), "Run your first search")));
      return;
    }
    for (const r of runs) {
      const title = r.query || `${nicheName(r.niche)} in ${r.city}`;
      const num = (v, k, hl) => h("div", { class: `num${hl ? " hl" : ""}` }, h("div", { class: "v" }, fmtInt(v ?? 0)), h("div", { class: "k" }, k));
      const link = h("a", {
        class: "run", href: r.status === "done" ? `#/results?${runFilters(r)}` : `#/results?run_id=${r.id}`,
      },
        h("div", { class: "q" }, h("span", { class: "txt" }, title), statusBadge(r.status === "done" ? "done" : r.status)),
        h("div", { class: "meta" },
          h("span", null, timeAgo(r.started_at)),
          h("span", null, `${nicheName(r.niche)} · ${r.city || ""}`),
          h("span", null, SOURCE_LABEL[r.source] || r.source || ""),
          h("span", null, WEBSITE_LABEL[r.website] || ""),
          r.started_at && r.finished_at ? h("span", null, duration(r.started_at, r.finished_at)) : null,
          r.status === "error" && r.message ? h("span", { class: "err" }, r.message) : null),
        h("div", { class: "nums" }, num(r.found, "found"), num(r.new, "new"), num(r.qualified, "no website", true)));
      const again = h("button", {
        type: "button", class: "btn btn-sm run-again", title: `Run “${title}” again`,
        disabled: r.status === "running" ? true : null,
        onclick: () => runAgain(r),
      }, icon("refresh"), "Run again");
      box.append(h("div", { class: "run-item" }, link, again));
    }
  },
};
/** Fill the search box from an old run and start it. */
async function runAgain(r) {
  if (search.runId) { toast("A search is already running. It'll finish in a moment.", "info"); return; }
  const text = r.query || `${nicheName(r.niche)} in ${r.city || ""}`;
  go("search");
  onRoute();
  $("#q").value = text;
  setCompact(false);
  $("#summary").hidden = true;
  await parseNow();
  const p = search.parsed;
  if (!p) return;
  // The old run's own settings beat whatever the text parses to.
  if (r.niche && app.nicheLabel[r.niche]) { p.niche = r.niche; p.niche_known = true; p.suggestions = []; }
  if (r.website) p.website = r.website;
  if (r.source) p.source = r.source;
  p.require_phone = !!r.require_phone;
  renderUnderstood();
  startSearch();
}

STATUS_LABEL.done = "Done";
STATUS_LABEL.running = "Running";
STATUS_LABEL.error = "Failed";

// ================================================================= ABOUT

pages.about = {
  async show() {
    const s = (await refreshStats()) || {};
    const dl = $("#about-info");
    dl.replaceChildren();
    const row = (k, v) => dl.append(h("dt", null, k), h("dd", null, v));
    row("Leads saved", fmtInt(s.total || 0));
    row("Google Places", s.google_key ? "Key set: Google search available" : "No key: using free OpenStreetMap");
    if (s.db_path) row("Database", s.db_path);
    if (s.version) row("Version", s.version);
  },
};

// ================================================================= global keys

function focusSearch() {
  const q = $("#q");
  if (currentRoute !== "search") {
    go("search");
    onRoute();   // show the page now so focus lands before the next keystroke
  }
  q.focus();
  q.select();
}

function isTyping(el) {
  return el && (el.tagName === "INPUT" || el.tagName === "TEXTAREA" || el.tagName === "SELECT" || el.isContentEditable);
}

document.addEventListener("keydown", (e) => {
  if ((e.ctrlKey || e.metaKey) && !e.altKey && e.key.toLowerCase() === "k") {
    e.preventDefault();
    if ($("#drawer").classList.contains("open") && !closeDrawer()) return;
    focusSearch();
    return;
  }
  if (e.key === "/" && !isTyping(document.activeElement) && !e.ctrlKey && !e.metaKey) {
    e.preventDefault();
    focusSearch();
    return;
  }
  if (e.key === "Escape") {
    if (closeMenu()) { $("#export-btn").focus(); return; }
    if (closeDrawer()) return;
    if (document.activeElement === $("#q")) $("#q").blur();     // leave the box; keep what was typed
  }
});

// ================================================================= boot

async function resumeRunning() {
  try {
    const runs = (await api("GET", "/api/runs?limit=1")).runs || [];
    const r = runs[0];
    if (r && r.status === "running") {
      if (r.query) $("#q").value = r.query;
      beginTracking(r.id, `Searching ${r.city || ""} for ${nicheNoun(r.niche)}…`);
    }
  } catch (e) { /* server will say so on next call */ }
}

function heartbeat() {
  // Pings tell the server a window is open. When the app owns its window,
  // closing it sends one last /api/quit so the server stops a few seconds later
  // (it waits in case this was just a reload or another window is still open).
  let exitOnClose = false;
  const ping = async () => {
    try {
      const res = await fetch("/api/ping", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
      if (!res.ok) throw new Error(String(res.status));
      const d = await res.json();
      exitOnClose = !!d.exit_on_close;
      setStopped(false);
    } catch (e) {
      setStopped(true);
    }
  };
  ping();
  setInterval(ping, 20000);
  document.addEventListener("visibilitychange", () => { if (!document.hidden) ping(); });
  window.addEventListener("pagehide", () => {
    if (exitOnClose && navigator.sendBeacon) {
      navigator.sendBeacon("/api/quit", new Blob(["{}"], { type: "application/json" }));
    }
  });
}

async function boot() {
  initTheme();
  initSearch();
  initResults();
  initDrawer();
  window.addEventListener("hashchange", onRoute);
  heartbeat();
  await refreshStats();
  if (!location.hash) history.replaceState(null, "", "#/search");
  onRoute();
  resumeRunning();
}

boot();
