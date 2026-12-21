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
  star: '<path d="m12 3.5 2.7 5.6 6.1.8-4.5 4.3 1.1 6.1-5.4-3-5.4 3 1.1-6.1-4.5-4.3 6.1-.8z"/>',
  copy: '<rect x="9" y="9" width="11" height="11" rx="2"/><path d="M5 15V6a2 2 0 0 1 2-2h8"/>',
  chevL: '<path d="m15 6-6 6 6 6"/>',
  chevR: '<path d="m9 6 6 6-6 6"/>',
  note: '<path d="M21 12a8 8 0 0 1-11.6 7.1L4 20.5l1.4-4.7A8 8 0 1 1 21 12z"/>',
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

/** "2 days ago" style time for notes; older than a month falls back to the date. */
function relTime(iso) {
  const t = Date.parse(iso);
  if (Number.isNaN(t)) return "";
  const s = Math.max(0, (Date.now() - t) / 1000);
  const ago = (n, w) => `${n} ${w}${n === 1 ? "" : "s"} ago`;
  if (s < 45) return "just now";
  if (s < 3600) return ago(Math.max(1, Math.round(s / 60)), "minute");
  if (s < 86400) return ago(Math.round(s / 3600), "hour");
  if (s < 86400 * 30) return ago(Math.round(s / 86400), "day");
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

/** The most recent toast with an Undo button; Ctrl+Z runs it too. */
let lastUndo = null;

/** `action` = { label, fn } adds a button (used for Undo). */
function toast(msg, kind = "ok", ms = 3800, action = null) {
  const t = h("div", { class: `toast ${kind}`, role: kind === "err" ? "alert" : "status" },
    icon(kind === "err" ? "alert" : kind === "info" ? "info" : "check"), h("div", { class: "msg" }, msg));
  $("#toasts").append(t);
  const close = () => { t.classList.add("out"); setTimeout(() => t.remove(), 200); };
  setTimeout(() => { close(); if (lastUndo && lastUndo.el === t) lastUndo = null; }, ms);
  t.addEventListener("click", close);
  if (action) {
    const run = () => { if (lastUndo && lastUndo.el === t) lastUndo = null; close(); action.fn(); };
    t.append(h("button", { type: "button", class: "toast-act",
                           onclick: (e) => { e.stopPropagation(); run(); } }, action.label));
    lastUndo = { el: t, run, at: Date.now() };
  }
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

/** "Restaurant, Cafe +1": a short label for a list of niche keys. */
function nicheListLabel(keys) {
  const ks = (keys || []).filter(Boolean);
  if (!ks.length) return "";
  const names = ks.slice(0, 2).map(nicheName);
  return names.join(", ") + (ks.length > 2 ? ` +${ks.length - 2}` : "");
}

/** Phrase for sentences: "plumbers", "plumbers and electricians", "3 business types". */
function nichesNoun(keys) {
  const ks = (keys || []).filter(Boolean);
  if (ks.length <= 1) return nicheNoun(ks[0]);
  if (ks.length === 2) return `${nicheNoun(ks[0])} and ${nicheNoun(ks[1])}`;
  return `${ks.length} business types`;
}

/** Niche keys of a run row (the server stores them comma-joined). */
function runNiches(run) {
  const s = (run && run.summary) || {};
  if (Array.isArray(s.niches) && s.niches.length) return s.niches;
  return String((run && run.niche) || "").split(",").map((x) => x.trim()).filter(Boolean);
}

/** One line naming what a run searched: "Restaurant, Cafe +1 in Milwaukee metro". */
function runLabel(run) {
  const s = (run && run.summary) || {};
  const area = s.region_name || s.area || (run && run.city) || "";
  return `${nicheListLabel(runNiches(run))}${area ? ` in ${area}` : ""}`;
}

/** Title for a run in lists: what they typed, unless it was a multi-type search. */
function runTitle(run) {
  return runNiches(run).length > 1 || !run.query ? runLabel(run) : run.query;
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
  const titles = { search: "Search", results: "Leads", favorites: "Favorites", pipeline: "Pipeline", history: "History", about: "About" };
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
    $("#nav-fav-count").textContent = s.favorites ? fmtInt(s.favorites) : "";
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

const MAX_NICHES = 12;       // the server's limits; shown here so nobody has to guess
const MAX_COUNTIES = 30;

const search = {
  parsed: null,     // last ParsedQuery from server, with user edits applied
                    // (niches: [keys], counties: [fips], area_mode: "city"|"counties")
  seq: 0,
  runId: null,
  pollTimer: null,
  tickTimer: null,
  startedAt: 0,
  logCount: 0,
  starting: false,
  track: null,      // what the loading screen is showing
  plan: null,       // last answer from /api/plan
  planError: "",
  planSeq: 0,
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

  $("#niche-filter").addEventListener("input", () => { if (search.parsed) renderNicheChips(); });
  $("#niche-filter").addEventListener("keydown", (e) => {
    if (e.key === "Escape" && e.target.value) { e.target.value = ""; e.stopPropagation(); renderNicheChips(); }
  });
  $("#niche-clear").addEventListener("click", clearNiches);
  $("#f-city").addEventListener("input", (e) => edit({ city: e.target.value }, false));
  $("#f-city").addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); startSearch(); } });
  $("#f-phone").addEventListener("change", (e) => edit({ require_phone: e.target.checked }));
  segInit($("#f-website"), (v) => edit({ website: v }));
  segInit($("#f-source"), (v) => edit({ source: v }));
  segInit($("#f-area-mode"), (v) => { edit({ area_mode: v }); if (v === "counties") ensureCounties(); });
}

/** Can OpenStreetMap search this business type? Only the built-in types. */
function nicheHasOsm(key) {
  const n = app.niches.find((x) => x.key === key);
  return !!(n && n.osm);
}

function hasGoogleKey() { return !!(app.stats && app.stats.google_key); }

/** Will this search go to OpenStreetMap? (Google needs a key.) */
function usesOsmSource(p) {
  const source = (p && p.source) || "auto";
  return source === "osm" || (source === "auto" && !hasGoogleKey());
}

/** Why the current search can't run, or "" when it can. */
function blockReason(p) {
  if (!p) return "";
  const source = p.source || "auto";
  if (source === "google" && !hasGoogleKey()) {
    return "Google needs an API key, and none is set. Choose OpenStreetMap (free) or Auto instead.";
  }
  if (usesOsmSource(p)) {
    const bad = (p.niches || []).filter((k) => !nicheHasOsm(k));
    if (bad.length === 1) {
      return `The free map data can't look for "${bad[0]}" yet. Turn it off, or pick one of the other business types.`;
    }
    if (bad.length > 1) {
      return `The free map data can't look for ${bad.map((k) => `"${k}"`).join(", ")} yet. Turn them off to continue.`;
    }
  }
  return "";
}

/** The place part of the search is filled in. */
function hasArea(p) {
  if (!p) return false;
  return p.area_mode === "counties" ? (p.counties || []).length > 0 : !!(p.city || "").trim();
}

function updateButtons() {
  const p = search.parsed;
  const why = blockReason(p);
  const ready = !!p && (p.niches || []).length > 0 && hasArea(p) && !search.runId && !why && !search.planError;
  $("#run-btn").disabled = !ready;
  $("#run-btn").title = search.planError || "";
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

/** Make a server ParsedQuery safe for the UI: list fields always exist. */
function normParsed(p, prev) {
  // Older servers put the list of all known types in `niches`; objects there are not keys.
  const keys = Array.isArray(p.niches) ? p.niches.filter((k) => typeof k === "string" && k) : [];
  p.niches = keys.length ? keys : (p.niche ? [p.niche] : []);
  p.niche = p.niches[0] || "";
  p.counties = Array.isArray(p.counties) ? p.counties.map(String) : [];
  p.area_mode = p.counties.length ? "counties" : "city";
  if (p.region_id) {
    cui.loaded = { id: p.region_id, name: p.region_name || "region", fips: p.counties.slice() };
  } else if (p.counties.length) {
    cui.loaded = null;
  } else if (prev && prev.area_mode === "counties" && prev.counties.length && !(p.city || "").trim()) {
    // They had picked counties, then typed a new query with no place in it:
    // keep their map selection instead of making them pick it again.
    p.counties = prev.counties.slice();
    p.area_mode = "counties";
  }
  return p;
}

async function parseNow() {
  const text = $("#q").value.trim();
  if (!text) return;
  const my = ++search.seq;
  try {
    const p = await api("POST", "/api/parse", { q: text });
    if (my !== search.seq) return;       // a newer keystroke won
    if (Array.isArray(p.niches) && p.niches.length && typeof p.niches[0] === "object") setNiches(p.niches);
    else if (Array.isArray(p.known_niches)) setNiches(p.known_niches);
    search.parsed = normParsed(p, search.parsed);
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
  if ("niches" in patch) {
    search.parsed.niche = search.parsed.niches[0] || "";
    search.parsed.suggestions = [];
    search.parsed.keyword = null;
  }
  // Edits can fix the problems the parser warned about.
  search.parsed.warnings = (search.parsed.warnings || []).filter((w) => {
    if (("city" in patch || "counties" in patch || "area_mode" in patch) && /(city|area|place)/i.test(w)) return false;
    if ("niches" in patch && /(business|type|niche)/i.test(w)) return false;
    return true;
  });
  if (rerender) renderUnderstood(); else renderWarnings();
}

// ---- business type chips

function toggleNiche(key) {
  const p = search.parsed;
  if (!p) return;
  const on = p.niches.includes(key);
  if (!on && p.niches.length >= MAX_NICHES) { toast(`Pick at most ${MAX_NICHES} business types. Turn one off first.`, "err"); return; }
  edit({ niches: on ? p.niches.filter((k) => k !== key) : [...p.niches, key] }, false);
  renderNicheChips();
}

function clearNiches() {
  const p = search.parsed;
  if (!p || !p.niches.length) return;
  const prev = p.niches.slice();
  edit({ niches: [] }, false);
  renderNicheChips();
  toast(`Cleared ${plural(prev.length, "business type")}`, "ok", 8000, {
    label: "Undo", fn: () => { edit({ niches: prev }, false); renderNicheChips(); },
  });
}

function renderNicheChips() {
  const p = search.parsed;
  if (!p) return;
  const box = $("#f-niche");
  const active = document.activeElement;
  const focusKey = box.contains(active) ? active.dataset.key : null;
  box.replaceChildren();
  const selected = new Set(p.niches);
  const filter = $("#niche-filter").value.trim().toLowerCase();
  const osm = usesOsmSource(p);
  const full = p.niches.length >= MAX_NICHES;
  const items = app.niches.slice().sort((a, b) => (a.label || a.key).localeCompare(b.label || b.key));
  const custom = p.niches.filter((k) => !app.nicheLabel[k]).map((k) => ({ key: k, label: `${k} (custom, Google only)` }));
  let shown = 0;
  for (const n of [...custom, ...items]) {
    const on = selected.has(n.key);
    const label = n.label || n.key;
    if (filter && !on && !label.toLowerCase().includes(filter) && !n.key.toLowerCase().includes(filter)) continue;
    const noOsm = osm && !nicheHasOsm(n.key);
    let disabled = false, title = on ? "Click to remove" : "Click to add";
    if (!on && noOsm) {
      disabled = true;
      title = `The free map data can't look for "${label}" yet. ` +
        (hasGoogleKey() ? "Switch the data source to Google to use it." : "It needs Google, and no API key is set.");
    } else if (!on && full) {
      disabled = true;
      title = `You can pick at most ${MAX_NICHES} business types. Turn one off first.`;
    } else if (on && noOsm) {
      title = "The free map data can't search this one. Click to remove it.";
    }
    box.append(h("button", {
      type: "button", class: `fchip${on && noOsm ? " bad" : ""}`, dataset: { key: n.key },
      "aria-pressed": on ? "true" : "false", disabled: disabled || null, title,
      onclick: () => toggleNiche(n.key),
    }, on ? icon("check") : null, label));
    shown++;
  }
  if (!shown) box.append(h("span", { class: "dim" }, `No business type matches “${$("#niche-filter").value.trim()}”.`));
  $("#niche-count").textContent = p.niches.length ? `${p.niches.length} selected` : "None selected yet";
  $("#niche-clear").disabled = !p.niches.length;
  if (focusKey) {
    const again = $$("button", box).find((b) => b.dataset.key === focusKey);
    if (again && !again.disabled) again.focus();
  }
}

function applyAreaMode() {
  const p = search.parsed;
  const mode = p.area_mode === "counties" ? "counties" : "city";
  segSet($("#f-area-mode"), mode);
  $("#area-city").hidden = mode !== "city";
  $("#area-counties").hidden = mode !== "counties";
  if (mode === "counties") ensureCounties();
}

function renderUnderstood() {
  const p = search.parsed;
  if (!p) return;
  // While a search runs its progress owns the stage; a new parsed card waits.
  $("#understood").hidden = !!search.runId;

  renderNicheChips();
  const city = $("#f-city");
  if (document.activeElement !== city) city.value = p.city || "";
  applyAreaMode();
  segSet($("#f-website"), p.website || "none");
  segSet($("#f-source"), p.source || "auto");
  const noKey = !hasGoogleKey();
  const g = $("#f-source button[data-v=google]");
  g.disabled = noKey;
  g.title = noKey ? "Needs a Google Places API key (add it to the .env file)" : "";
  $("#google-why").textContent = noKey ? " · needs an API key" : "";
  $("#f-phone").checked = !!p.require_phone;
  renderWarnings();
}

function renderWarnings() {
  const p = search.parsed;
  if (!p) return;
  const ul = $("#warnings");
  ul.replaceChildren();
  $("#fld-niche").classList.toggle("missing", !p.niches.length);
  $("#fld-area").classList.toggle("missing", !hasArea(p));
  const why = blockReason(p);
  if (why) {
    const li = h("li", null, h("div", { class: "note block" }, icon("alert"), h("div", null, why)));
    const sug = (p.suggestions || []).slice(0, 3);
    if (sug.length && !/API key/.test(why)) {
      li.append(h("div", { class: "suggest" },
        h("span", { class: "ex-label" }, "Did you mean"),
        ...sug.map((x) => h("button", {
          type: "button", class: "chip",
          onclick: () => {
            const keep = p.niches.filter((k) => nicheHasOsm(k));
            edit({ niches: keep.includes(x.key) ? keep : [...keep, x.key] });
          },
        }, x.label))));
    }
    ul.append(li);
  }
  for (const w of p.warnings || []) {
    if (why && /business type I know|OpenStreetMap only covers/i.test(w)) continue;   // said above
    ul.append(h("li", null, h("div", { class: "note" }, icon("warn"), h("div", null, w))));
  }
  let cost;
  if (why) cost = "Fix the problem above to run this search.";
  else if (p.source === "google") cost = "Uses Google Places credits (capped by your budget).";
  else if (p.source === "osm") cost = "OpenStreetMap is free. No-website results need a quick manual check.";
  else cost = hasGoogleKey() ? "Auto picks Google when your key is set, else OpenStreetMap." : "Free: uses OpenStreetMap (no Google key set).";
  $("#cost-note").textContent = cost;
  if (why || !p.niches.length || !hasArea(p) || search.runId) {
    search.planSeq++; search.plan = null; search.planError = "";
    renderPlan();
  } else {
    search.planError = "";        // re-checked below; the server has the last word either way
    schedulePlan();
  }
  updateButtons();
}

// ---- plan preview ("3 types x 4 counties -> 4 map searches, about 30s-2 min")

function fmtEst(sec) {
  const s = Math.max(1, Math.round(sec));
  return s < 90 ? `${s}s` : `${Math.round(s / 60)} min`;
}

const schedulePlan = debounce(runPlan, 300);

async function runPlan() {
  const p = search.parsed;
  if (!p || search.runId || !p.niches.length || !hasArea(p) || blockReason(p)) return;
  const my = ++search.planSeq;
  try {
    const plan = await api("POST", "/api/plan", searchBody());
    if (my !== search.planSeq) return;
    search.plan = plan; search.planError = "";
  } catch (e) {
    if (my !== search.planSeq) return;
    search.plan = null;
    search.planError = e.status === 0 ? "" : e.message;
  }
  renderPlan();
  updateButtons();
}

function renderPlan() {
  const el = $("#plan-note");
  const p = search.parsed;
  const pl = search.plan;
  el.className = "plan";
  if (search.planError) {
    el.hidden = false;
    el.classList.add("warn");
    el.replaceChildren(icon("warn"), h("span", null, search.planError));
    return;
  }
  if (!pl || !p) { el.hidden = true; el.replaceChildren(); return; }
  const nTypes = (pl.niches || p.niches || []).length;
  const areas = pl.areas || [];
  const q = pl.queries ?? 1;
  const where = p.area_mode === "counties"
    ? `${plural(nTypes, "type")} × ${plural(areas.length || p.counties.length, "county", "counties")}`
    : `${plural(nTypes, "type")} in ${areas[0] || p.city}`;
  const unit = pl.source === "google" ? "Google search" : "map search";
  const lo = pl.est_seconds_low, hi = pl.est_seconds_high;
  let est = "";
  if (lo || hi) est = lo && hi && fmtEst(lo) !== fmtEst(hi) ? `, about ${fmtEst(lo)}–${fmtEst(hi)}` : `, about ${fmtEst(hi || lo)}`;
  const text = `${where} → ${pl.source === "google" ? "up to " : ""}${plural(q, unit, unit === "map search" ? "map searches" : "Google searches")}${est}`;
  el.hidden = false;
  el.replaceChildren(icon("clock"), h("span", null, text));
}

function searchBody() {
  const p = search.parsed;
  const body = { q: $("#q").value.trim() };
  if (p) {
    Object.assign(body, {
      niches: p.niches.slice(), website: p.website || "none",
      require_phone: !!p.require_phone, source: p.source || "auto",
    });
    if (p.area_mode === "counties") {
      body.counties = p.counties.slice();
      if (regionUnchanged()) body.region_id = cui.loaded.id;
    } else {
      body.city = (p.city || "").trim();
    }
  }
  return body;
}

function setCompact(on) {
  $("#page-search").classList.toggle("compact", on);
  if (on) $("#understood").hidden = true;
}

/** "Searching 4 counties for 3 business types" */
function trackTitle(p) {
  const area = p.area_mode === "counties"
    ? `${plural(p.counties.length, "county", "counties")}${regionUnchanged() ? ` (${cui.loaded.name})` : ""}`
    : (p.city || "").trim();
  return `Searching ${area} for ${p.niches.length > 1 ? plural(p.niches.length, "business type") : nicheNoun(p.niches[0])}…`;
}

async function startSearch() {
  if (search.runId || search.starting) { toast("A search is already running. It'll finish in a moment.", "info"); return; }
  const text = $("#q").value.trim();
  if (!text && !search.parsed) { $("#q").focus(); toast("Type what you're looking for first.", "info"); return; }
  search.starting = true;
  try {
    if (!search.parsed || search.seq && $("#parsing").hidden === false) await parseNow();
    const p = search.parsed;
    if (!p) return;
    if (!p.niches.length) { toast("Pick at least one business type first.", "err"); $("#niche-filter").focus(); return; }
    if (!hasArea(p)) {
      if (p.area_mode === "counties") toast("Click at least one county on the map first.", "err");
      else { toast("Add a city first.", "err"); $("#f-city").focus(); }
      return;
    }
    if (search.planError) { toast(search.planError, "err", 6000); return; }

    const why = blockReason(p);
    if (why) { toast(why, "err", 6000); return; }

    // Remember what the parser said it couldn't filter on, for the summary.
    search.note = p.keyword ? { keyword: p.keyword,
      text: (p.warnings || []).find((w) => w.toLowerCase().includes(String(p.keyword).toLowerCase())) || "" } : null;
    $("#find-btn").disabled = true;
    $("#run-btn").disabled = true;
    try {
      const body = searchBody();
      const r = await api("POST", "/api/search", body);
      beginTracking(r.run_id, {
        title: trackTitle(p), counties: body.counties || [], niches: p.niches.slice(),
        queries: (search.plan && search.plan.queries) || 1,
      });
    } catch (e) {
      if (e.data && Array.isArray(e.data.suggestions)) p.suggestions = e.data.suggestions;
      renderWarnings();
      toast(e.message, "err", 6000);
    }
  } finally {
    search.starting = false;
  }
}

// ---- loading screen

function beginTracking(runId, info = {}) {
  search.runId = runId;
  search.startedAt = Date.now();
  search.logCount = 0;
  search.track = { counties: info.counties || [], niches: info.niches || [], pm: null, lastProgress: null, queries: info.queries || 1 };
  $("#summary").hidden = true;
  syncHomeStrip();
  setCompact(true);
  $("#cancel-btn").disabled = false;
  $("#cancel-btn").textContent = "Cancel";
  $("#progress").hidden = false;
  $("#progress-title").textContent = info.title || "Searching…";
  $("#log").replaceChildren();
  $("#p-details").open = false;
  $("#elapsed").textContent = "0s";
  $("#p-hint").textContent = search.track.queries > 1
    ? "Big searches run one map query at a time, politely. You can use other pages meanwhile; you'll be told when it's done."
    : "This can take up to a minute for big cities.";
  updateProgress({ progress: null });
  $("#p-map").hidden = !search.track.counties.length;
  $("#p-map-box").replaceChildren();
  if (search.track.counties.length) buildProgressMap();
  $("#nav-live").hidden = false;
  updateButtons();
  clearInterval(search.tickTimer);
  search.tickTimer = setInterval(() => {
    const s = Math.round((Date.now() - search.startedAt) / 1000);
    $("#elapsed").textContent = s < 60 ? `${s}s` : `${Math.floor(s / 60)}m ${s % 60}s`;
    renderEta();
  }, 500);
  poll();
}

function renderEta() {
  const pr = search.track && search.track.lastProgress;
  const el = $("#p-eta");
  // Only after one query has finished: before that there's nothing to average.
  if (!pr || !pr.total || !(pr.done >= 1) || pr.done >= pr.total) { el.textContent = ""; return; }
  const per = (Date.now() - search.startedAt) / pr.done;
  const left = Math.max(1, Math.round((per * (pr.total - pr.done)) / 1000));
  el.textContent = `about ${left < 60 ? `${left}s` : `${Math.round(left / 60)} min`} left`;
}

function updateProgress(run) {
  const pr = run.progress && run.progress.total > 0 ? run.progress : null;
  const fill = $("#pbar-fill"), bar = $("#pbar");
  if (search.track) search.track.lastProgress = pr;
  if (pr) {
    const done = Math.max(0, Math.min(pr.done || 0, pr.total));
    const pct = Math.round((done / pr.total) * 100);
    fill.classList.remove("indet");
    fill.style.width = `${pct}%`;
    bar.setAttribute("aria-valuenow", String(pct));
    $("#p-step").textContent = done >= pr.total ? "Finishing up" : `Search ${done + 1} of ${pr.total}`;
    $("#p-pct").textContent = `${pct}%`;
    $("#p-now").textContent = pr.current && done < pr.total ? `Now: ${pr.current}` : "";
    $("#p-found").textContent = pr.found !== undefined && pr.found !== null
      ? `${plural(pr.found, "business", "businesses")} found so far` : "";
  } else {
    // City searches and older servers send no progress: show a moving bar.
    fill.classList.add("indet");
    fill.style.width = "";
    bar.removeAttribute("aria-valuenow");
    $("#p-step").textContent = "Searching…";
    $("#p-pct").textContent = "";
    $("#p-now").textContent = "";
    $("#p-found").textContent = "";
  }
  renderEta();
  updateProgressMap(run, pr);
}

/** Lowercase key for matching a progress label to a county: drops the
 * " (part 2 of 3)" tail and "County"/"Parish"/"Borough" but keeps the state. */
function labelKey(text) {
  return String(text || "").toLowerCase()
    .replace(/\s*\(part \d+ of \d+\)\s*$/, "")
    .replace(/\s+(county|parish|borough)(?=,|$)/, "")
    .replace(/\s+/g, " ").trim();
}

function buildProgressMap() {
  const tr = search.track;
  const fips = tr.counties.slice();
  loadGeo().then(() => {
    if (search.track !== tr) return;
    const { svg, paths } = mapSvg(fips, { titles: true });
    $("#p-map-box").replaceChildren(svg);
    tr.pm = paths;
    updateProgressMap(tr.lastRun || { progress: tr.lastProgress }, tr.lastProgress);
  }).catch(() => { $("#p-map").hidden = true; });
}

function updateProgressMap(run, pr) {
  const tr = search.track;
  if (!tr) return;
  tr.lastRun = run;
  if (!tr.pm) return;
  const fips = tr.counties;
  const cur = pr && pr.current ? labelKey(pr.current) : "";
  let curIdx = cur ? fips.findIndex((f) => labelKey(countyName(f)) === cur) : -1;
  const finished = !!pr && pr.done >= pr.total;
  const failedKeys = new Set(((run.summary && run.summary.failed_areas) || []).map(labelKey));
  for (const line of run.log || []) {
    if (/(couldn.t|could not|skipp|failed|gave up)/i.test(line)) {
      const l = line.toLowerCase();
      for (const f of fips) if (l.includes(countyName(f).toLowerCase())) failedKeys.add(labelKey(countyName(f)));
    }
  }
  fips.forEach((f, i) => {
    const el = tr.pm.get(f);
    if (!el) return;
    let cls = "pm-wait";
    if (failedKeys.has(labelKey(countyName(f)))) cls = "pm-fail";
    else if (finished || (curIdx >= 0 && i < curIdx)) cls = "pm-done";
    else if (i === curIdx) cls = "pm-now";
    el.setAttribute("class", cls);
  });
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
  if (run.status === "running") updateProgress(run);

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
  search.track = null;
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
  const what = nichesNoun(runNiches(run));
  const skipped = Array.isArray(s.failed_areas) ? s.failed_areas : [];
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
          (Array.isArray(s.areas) && s.areas.length > 1 && s.queries ? ` · ${plural(s.queries, "map search", "map searches")}` : "") +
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
  if (skipped.length) {
    box.append(h("div", { class: "note", style: "margin-top:8px" }, icon("warn"),
      h("div", null, h("b", null, `${plural(skipped.length, "area was", "areas were")} skipped. `),
        s.note || `${skipped.join(", ")} didn't answer. Run the search again later to fill them in.`)));
  } else if (s.note && source !== "osm") {
    box.append(h("div", { class: "note info", style: "margin-top:8px" }, icon("info"), h("div", null, s.note)));
  }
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
  syncHomeStrip();
  if (search.parsed) renderUnderstood();
  $("#q").focus();
}

function newSearch() {
  $("#summary").hidden = true;
  syncHomeStrip();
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
      title: runLabel(r),
      onclick: () => (r.status === "done" ? go("results", runFilters(r)) : (($("#q").value = r.query || runLabel(r)), parseNow())),
    },
      icon(r.status === "error" ? "alert" : "history"),
      h("span", { class: "q" }, runTitle(r)),
      h("span", { class: "meta" }, r.status === "error" ? "failed" : `${fmtInt(r.qualified ?? 0)} leads · ${timeAgo(r.started_at)}`)));
  }
  loadHomeStrip();
}

// ---------------------------------------------------------------- home strip
// "Pick up where you left off" under Recent searches. Stats come from /api/stats
// (no new server fields); starred leads use the Favorites page's query, newest
// star first. Shown only when idle (no search running, no summary) and when the
// database has leads. Built with h(), so lead text is never parsed as HTML.

const home = { seq: 0, total: 0 };

function homeIdle() {
  return !search.runId && $("#summary").hidden;
}

/** Show or hide the strip from current state. Makes no requests. */
function syncHomeStrip() {
  $("#home-strip").hidden = !(home.total > 0 && currentRoute === "search" && homeIdle());
}

async function loadHomeStrip() {
  const my = ++home.seq;
  const s = await refreshStats();
  if (my !== home.seq) return;
  if (!s) { home.total = 0; syncHomeStrip(); return; }
  home.total = s.total || 0;
  let favs = [];
  if (home.total > 0 && s.favorites) {
    try {
      const f = new URLSearchParams({ favorite: "1", sort: "favorited_at", dir: "desc", per_page: "5" });
      favs = (await api("GET", `/api/leads?${f}`)).rows || [];
    } catch (e) {
      favs = null;
    }
    if (my !== home.seq) return;
  }
  $("#home-strip").replaceChildren(...(home.total > 0 ? buildHomeStrip(s, favs) : []));
  syncHomeStrip();
}

function homeStat(label, value) {
  return h("div", { class: "home-stat" },
    h("div", { class: "v" }, fmtInt(value)),
    h("div", { class: "k" }, label));
}

function homeFavRow(l, ids) {
  const snippet = firstLine(l.notes);
  return h("button", { type: "button", class: "home-fav", onclick: () => openLead(l, { list: ids }) },
    h("span", { class: "home-fav-name" }, l.name || "Unnamed"),
    h("span", { class: `home-fav-note${snippet ? "" : " none"}` }, snippet || "No notes yet"));
}

function buildHomeStrip(s, favs) {
  const qualified = (s.statuses || {}).qualified || 0;
  let body;
  if (favs === null) {
    body = h("p", { class: "home-empty" }, "Starred leads didn't load. Try again in a moment.");
  } else if (!favs.length) {
    body = h("p", { class: "home-empty" }, "No starred leads yet. Tap the star on a lead in Results to keep it here.");
  } else {
    body = h("ul", { class: "home-favs" }, ...favs.map((l) => h("li", null, homeFavRow(l, favs.map((x) => x.id)))));
  }
  return [
    h("h3", null, "Pick up where you left off"),
    h("div", { class: "home-stats" },
      homeStat("Leads saved", s.total || 0),
      homeStat("Qualified", qualified),
      homeStat("Favorites", s.favorites || 0),
      homeStat("Searches run", s.runs || 0)),
    h("div", { class: "home-sub" }, "Starred leads"),
    body,
  ];
}

pages.search = {
  show(params, changed) {
    const q = params.get("q");
    if (q) { $("#q").value = q; parseNow(); history.replaceState(null, "", "#/search"); }
    loadRecent();
    if (changed && !search.runId && $("#summary").hidden) $("#q").focus();
  },
};

// ================================================================= COUNTY MAP
// The map is drawn as SVG from /static/counties-10m.json (US Census boundaries
// via us-atlas, TopoJSON). No tiles, no libraries, nothing leaves this computer.

const STATE_ABBR = {
  "01": "AL", "02": "AK", "04": "AZ", "05": "AR", "06": "CA", "08": "CO", "09": "CT", "10": "DE",
  "11": "DC", "12": "FL", "13": "GA", "15": "HI", "16": "ID", "17": "IL", "18": "IN", "19": "IA",
  "20": "KS", "21": "KY", "22": "LA", "23": "ME", "24": "MD", "25": "MA", "26": "MI", "27": "MN",
  "28": "MS", "29": "MO", "30": "MT", "31": "NE", "32": "NV", "33": "NH", "34": "NJ", "35": "NM",
  "36": "NY", "37": "NC", "38": "ND", "39": "OH", "40": "OK", "41": "OR", "42": "PA", "44": "RI",
  "45": "SC", "46": "SD", "47": "TN", "48": "TX", "49": "UT", "50": "VT", "51": "VA", "53": "WA",
  "54": "WV", "55": "WI", "56": "WY", "60": "AS", "66": "GU", "69": "MP", "72": "PR", "78": "VI",
};
const ABBR_STATE = Object.fromEntries(Object.entries(STATE_ABBR).map(([f, a]) => [a, f]));

const geo = {
  promise: null,
  ready: false,
  arcs: null,
  counties: new Map(),     // fips -> {fips, name, st, display, geom}
  byState: new Map(),      // "55" -> [county...] sorted by name
  states: [],              // [{fips, abbr, name}] sorted by name
  names: new Map(),        // fips -> display, remembered from saved regions
  shapes: new Map(),       // fips -> {polys, bbox}
};

/** "Milwaukee County, WI": same rules the server uses for its labels. */
function countyDisplay(name, fips) {
  const st = fips.slice(0, 2), ab = STATE_ABBR[st] || "";
  if (st === "11") return "District of Columbia";
  let n = name;
  if (st === "22") { if (!/Parish$/.test(n)) n += " Parish"; }
  else if (st !== "02") {
    const part = +fips.slice(2);
    if ((st === "51" && part >= 510) || ["24510", "29510", "32510"].includes(fips)) {
      if (!/ city$/i.test(n)) n += " city";
    } else if (!/(County|Parish|Borough)$/.test(n)) n += " County";
  }
  return ab ? `${n}, ${ab}` : n;
}

/** A county's readable name, even before the map file has loaded. */
function countyName(fips) {
  const c = geo.counties.get(fips);
  return (c && c.display) || geo.names.get(fips) || `County ${fips}`;
}

function loadGeo() {
  if (geo.promise) return geo.promise;
  geo.promise = (async () => {
    const res = await fetch("/static/counties-10m.json");
    if (!res.ok) throw new Error(`The county map didn't load (${res.status}).`);
    const topo = await res.json();
    const [sx, sy] = topo.transform.scale, [tx, ty] = topo.transform.translate;
    geo.arcs = topo.arcs.map((arc) => {
      let x = 0, y = 0;
      return arc.map(([dx, dy]) => { x += dx; y += dy; return [x * sx + tx, y * sy + ty]; });
    });
    for (const g of topo.objects.counties.geometries) {
      const fips = String(g.id).padStart(5, "0");
      const st = fips.slice(0, 2);
      const name = (g.properties && g.properties.name) || fips;
      geo.counties.set(fips, { fips, name, st, display: countyDisplay(name, fips), geom: g });
      if (!geo.byState.has(st)) geo.byState.set(st, []);
      geo.byState.get(st).push(geo.counties.get(fips));
    }
    for (const list of geo.byState.values()) list.sort((a, b) => a.name.localeCompare(b.name));
    geo.states = topo.objects.states.geometries
      .map((g) => ({ fips: String(g.id).padStart(2, "0"), name: g.properties.name, abbr: STATE_ABBR[String(g.id).padStart(2, "0")] || "" }))
      .filter((s) => geo.byState.has(s.fips))
      .sort((a, b) => a.name.localeCompare(b.name));
    geo.ready = true;
  })().catch((e) => { geo.promise = null; throw e; });
  return geo.promise;
}

function arcPoints(i) { return i >= 0 ? geo.arcs[i] : geo.arcs[~i].slice().reverse(); }

function ringFrom(idxs) {
  const pts = [];
  idxs.forEach((i, k) => {
    const a = arcPoints(i);
    for (let j = k ? 1 : 0; j < a.length; j++) pts.push(a[j]);   // arcs share end points
  });
  return pts;
}

/** Polygons of a county as [lon, lat] rings. Alaska's far-west islands are
 * moved by -360 degrees so the state doesn't stretch across the whole world. */
function countyShape(fips) {
  let s = geo.shapes.get(fips);
  if (s) return s;
  const g = geo.counties.get(fips).geom;
  const raw = g.type === "Polygon" ? [g.arcs] : g.type === "MultiPolygon" ? g.arcs : [];
  const ak = fips.startsWith("02");
  let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
  const polys = raw.map((poly) => poly.map((ring) => {
    const pts = ringFrom(ring);
    for (const p of pts) {
      if (ak && p[0] > 0) p[0] -= 360;
      if (p[0] < x0) x0 = p[0]; if (p[0] > x1) x1 = p[0];
      if (p[1] < y0) y0 = p[1]; if (p[1] > y1) y1 = p[1];
    }
    return pts;
  }));
  s = { polys, bbox: [x0, y0, x1, y1] };
  geo.shapes.set(fips, s);
  return s;
}

const SVG_NS = "http://www.w3.org/2000/svg";

/** Draw counties as an SVG. x = lon * cos(mid latitude), y = -lat, so the
 * shape isn't squashed. Returns { svg, paths: Map(fips -> <path>), centers }. */
function mapSvg(fipsList, { interactive = false, titles = false } = {}) {
  const shapes = fipsList.filter((f) => geo.counties.has(f)).map((f) => [f, countyShape(f)]);
  let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
  for (const [, s] of shapes) {
    x0 = Math.min(x0, s.bbox[0]); y0 = Math.min(y0, s.bbox[1]);
    x1 = Math.max(x1, s.bbox[2]); y1 = Math.max(y1, s.bbox[3]);
  }
  if (!shapes.length) { x0 = y0 = 0; x1 = y1 = 1; }
  const k = Math.cos((((y0 + y1) / 2) * Math.PI) / 180);
  const w = Math.max((x1 - x0) * k, 0.01), hgt = Math.max(y1 - y0, 0.01), pad = Math.max(w, hgt) * 0.02;
  const svg = document.createElementNS(SVG_NS, "svg");
  svg.setAttribute("viewBox", `${(x0 * k - pad).toFixed(3)} ${(-y1 - pad).toFixed(3)} ${(w + 2 * pad).toFixed(3)} ${(hgt + 2 * pad).toFixed(3)}`);
  svg.setAttribute("preserveAspectRatio", "xMidYMid meet");
  if (!interactive) svg.setAttribute("role", "img");
  const paths = new Map(), centers = new Map();
  for (const [fips, s] of shapes) {
    let d = "";
    for (const poly of s.polys) {
      for (const ring of poly) {
        ring.forEach(([lo, la], i) => { d += `${i ? "L" : "M"}${(lo * k).toFixed(3)},${(-la).toFixed(3)}`; });
        d += "Z";
      }
    }
    const p = document.createElementNS(SVG_NS, "path");
    p.setAttribute("d", d);
    p.setAttribute("fill-rule", "evenodd");
    p.dataset.fips = fips;
    if (titles) {
      const t = document.createElementNS(SVG_NS, "title");
      t.textContent = countyName(fips);
      p.append(t);
    }
    svg.append(p);
    paths.set(fips, p);
    centers.set(fips, { x: ((s.bbox[0] + s.bbox[2]) / 2) * k, y: -((s.bbox[1] + s.bbox[3]) / 2) });
  }
  if (!interactive) svg.setAttribute("aria-label", "Map of the counties being searched");
  return { svg, paths, centers };
}

// ---- the picker UI

const cui = {
  built: false,
  state: "",             // state fips shown on the map
  paths: new Map(), centers: new Map(),
  loaded: null,          // saved region the selection came from: {id, name, fips}
  regions: [], regionsLoaded: false, regionsError: "",
  rove: null,
};

function sel() { return (search.parsed && search.parsed.counties) || []; }
function sameSet(a, b) { return a.length === b.length && a.every((x) => b.includes(x)); }
/** The selection is exactly the loaded saved region (so region_id can be sent). */
function regionUnchanged() { return !!cui.loaded && sameSet(sel(), cui.loaded.fips); }

function ensureCounties() {
  if (!cui.built) buildCountyPanel();
  if (!cui.regionsLoaded) loadRegions();
  if (geo.ready) {
    if (!cui.svg) showState(defaultState());
    refreshCounties();
    return;
  }
  if (cui.loading) return;
  cui.loading = true;
  showMapMessage("loading");
  loadGeo().then(() => {
    cui.loading = false;
    fillStateSelect();
    showState(defaultState());
    refreshCounties();
  }).catch((e) => { cui.loading = false; showMapMessage("error", e.message); });
}

function defaultState() {
  const first = sel()[0];
  if (first) return first.slice(0, 2);
  const m = /(?:,|\s)\s*([A-Za-z]{2})\.?\s*$/.exec((search.parsed && search.parsed.city) || "");
  const f = m && ABBR_STATE[m[1].toUpperCase()];
  return f && geo.byState.has(f) ? f : "55";
}

function showMapMessage(kind, msg) {
  const box = cui.mapBox;
  cui.svg = null;
  if (kind === "loading") {
    box.replaceChildren(h("div", { class: "cmap-msg" }, h("div", { class: "spinner", "aria-hidden": "true" }), "Loading the county map…"), cui.tip);
  } else {
    box.replaceChildren(h("div", { class: "cmap-msg err" }, icon("alert"), h("span", null, msg || "The county map didn't load."),
      h("button", { type: "button", class: "btn btn-sm", onclick: ensureCounties }, icon("refresh"), "Try again")), cui.tip);
  }
}

function buildCountyPanel() {
  cui.built = true;
  const root = $("#area-counties");
  cui.stateSel = h("select", { class: "select", id: "c-state", "aria-label": "State shown on the map" });
  cui.find = h("input", { class: "input", id: "c-find", type: "text", list: "c-list", autocomplete: "off",
                          spellcheck: "false", placeholder: "Find a county…", "aria-label": "Find a county by name" });
  cui.datalist = h("datalist", { id: "c-list" });
  cui.tip = h("div", { class: "cmap-tip", role: "presentation", hidden: true });
  cui.mapBox = h("div", { class: "cmap" }, cui.tip);
  cui.count = h("span", { class: "selcount", "aria-live": "polite" });
  cui.clearBtn = h("button", { type: "button", class: "btn btn-ghost btn-sm", onclick: clearCounties }, "Clear all");
  cui.chips = h("div", { class: "chips", role: "group", "aria-label": "Selected counties" });
  cui.regionNote = h("span", { class: "dim region-note" });
  cui.regionList = h("div", { class: "chips", role: "group", "aria-label": "Saved regions" });
  cui.saveBtn = h("button", { type: "button", class: "btn btn-sm", onclick: openSaveForm }, icon("map"), "Save as region…");
  cui.updateBtn = h("button", { type: "button", class: "btn btn-sm", onclick: updateRegion }, icon("refresh"), "Update region");
  cui.nameInput = h("input", { class: "input input-sm", type: "text", maxlength: "60", placeholder: "Name this region, e.g. Milwaukee metro",
                               "aria-label": "Region name", autocomplete: "off", spellcheck: "false" });
  cui.saveForm = h("div", { class: "save-form", hidden: true },
    cui.nameInput,
    h("button", { type: "button", class: "btn btn-primary btn-sm", onclick: doSaveRegion }, "Save"),
    h("button", { type: "button", class: "btn btn-ghost btn-sm", onclick: closeSaveForm }, "Cancel"));

  root.replaceChildren(
    h("div", { class: "ctools" }, cui.stateSel, cui.find, cui.datalist,
      h("span", { class: "dim hint-line" }, "Click counties to add or remove them. Shift-click only adds.")),
    cui.mapBox,
    h("div", { class: "csel" },
      h("div", { class: "field-head" }, cui.count, cui.regionNote, h("span", { class: "spacer" }), cui.clearBtn),
      cui.chips),
    h("div", { class: "cregions" },
      h("div", { class: "field-head" }, h("span", { class: "label" }, "Saved regions"), h("span", { class: "spacer" }), cui.updateBtn, cui.saveBtn),
      cui.saveForm,
      cui.regionList));

  cui.stateSel.addEventListener("change", () => showState(cui.stateSel.value));
  const addTyped = () => {
    const v = cui.find.value.trim().toLowerCase();
    if (!v) return;
    const list = geo.byState.get(cui.state) || [];
    let hit = list.filter((c) => c.display.toLowerCase() === v);
    if (!hit.length) hit = list.filter((c) => c.name.toLowerCase() === v || c.display.toLowerCase().startsWith(v));
    if (hit.length === 1) {
      cui.find.value = "";
      if (!sel().includes(hit[0].fips)) toggleCounty(hit[0].fips, true);
      else toast(`${hit[0].display} is already selected.`, "info");
      flashCounty(hit[0].fips);
    } else if (!hit.length) {
      toast(`No county called “${cui.find.value.trim()}” in ${stateName(cui.state)}. Pick another state, or check the spelling.`, "err");
    } else {
      toast(`${hit.length} counties start with “${cui.find.value.trim()}”. Keep typing to narrow it down.`, "info");
    }
  };
  cui.find.addEventListener("change", addTyped);
  cui.find.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); e.stopPropagation(); addTyped(); } });
  cui.nameInput.addEventListener("keydown", (e) => {
    if (e.key === "Enter") { e.preventDefault(); doSaveRegion(); }
    if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); closeSaveForm(); cui.saveBtn.focus(); }
  });

  // map interaction: one set of listeners for every county
  const box = cui.mapBox;
  const target = (e) => e.target.closest && e.target.closest("path[data-fips]");
  box.addEventListener("click", (e) => { const p = target(e); if (p) toggleCounty(p.dataset.fips, e.shiftKey); });
  box.addEventListener("pointermove", (e) => { const p = target(e); if (p) showTip(p, e.clientX, e.clientY); else hideTip(); });
  box.addEventListener("pointerleave", hideTip);
  box.addEventListener("focusin", (e) => { const p = target(e); if (p) showTip(p); });
  box.addEventListener("focusout", hideTip);
  box.addEventListener("keydown", (e) => {
    const p = target(e);
    if (!p) return;
    if (e.key === "Enter" || e.key === " ") { e.preventDefault(); e.stopPropagation(); toggleCounty(p.dataset.fips, e.shiftKey); }
    else if (e.key.startsWith("Arrow")) { e.preventDefault(); moveFocus(p, e.key); }
    else if (e.key === "Escape") hideTip();
  });
}

function stateName(fips) { const s = geo.states.find((x) => x.fips === fips); return s ? s.name : "this state"; }

function fillStateSelect() {
  const cur = cui.state || cui.stateSel.value;
  const n = {};
  for (const f of sel()) { const st = f.slice(0, 2); n[st] = (n[st] || 0) + 1; }
  cui.stateSel.replaceChildren(...geo.states.map((s) =>
    h("option", { value: s.fips }, `${s.name}${n[s.fips] ? ` (${n[s.fips]} selected)` : ""}`)));
  cui.stateSel.value = cur;
}

function showState(st) {
  if (!geo.byState.has(st)) st = "55";
  cui.state = st;
  const list = geo.byState.get(st) || [];
  const { svg, paths, centers } = mapSvg(list.map((c) => c.fips), { interactive: true });
  svg.setAttribute("role", "group");
  svg.setAttribute("aria-label", `${stateName(st)} counties`);
  cui.paths = paths; cui.centers = centers; cui.svg = svg;
  const mine = sel().find((f) => f.startsWith(st));
  for (const [fips, p] of paths) {
    p.setAttribute("role", "button");
    p.setAttribute("aria-label", countyName(fips));
    p.setAttribute("aria-pressed", "false");
    p.setAttribute("tabindex", "-1");
  }
  // Arrow keys move between counties, so only one is a Tab stop (not 254).
  const start = paths.get(mine) || paths.values().next().value;
  if (start) { start.setAttribute("tabindex", "0"); cui.rove = start; }
  cui.mapBox.replaceChildren(svg, cui.tip);
  cui.datalist.replaceChildren(...list.map((c) => h("option", { value: c.display })));
  fillStateSelect();
  refreshMapSel();
}

function refreshMapSel() {
  const on = new Set(sel());
  for (const [fips, p] of cui.paths) {
    const s = on.has(fips);
    p.setAttribute("aria-pressed", s ? "true" : "false");
    p.classList.toggle("sel", s);
  }
}

function flashCounty(fips) {
  const st = fips.slice(0, 2);
  if (st !== cui.state) showState(st);
  const p = cui.paths.get(fips);
  if (!p) return;
  p.classList.add("flash");
  setTimeout(() => p.classList.remove("flash"), 900);
}

function showTip(p, x, y) {
  const fips = p.dataset.fips;
  const on = sel().includes(fips);
  cui.tip.textContent = `${countyName(fips)}${on ? " · selected" : ""}`;
  cui.tip.hidden = false;
  const box = cui.mapBox.getBoundingClientRect();
  if (x === undefined) {
    const b = p.getBoundingClientRect();
    x = b.left + b.width / 2; y = b.top + b.height / 2;
  }
  const w = cui.tip.offsetWidth;
  const left = Math.min(Math.max(x - box.left, w / 2 + 4), box.width - w / 2 - 4);
  cui.tip.style.left = `${left}px`;
  cui.tip.style.top = `${Math.max(y - box.top - 12, 20)}px`;
}
function hideTip() { if (cui.tip) cui.tip.hidden = true; }

function moveFocus(from, key) {
  const a = cui.centers.get(from.dataset.fips);
  let best = null, bd = Infinity;
  for (const [f, c] of cui.centers) {
    if (f === from.dataset.fips) continue;
    const dx = c.x - a.x, dy = c.y - a.y;
    const along = key === "ArrowRight" ? dx : key === "ArrowLeft" ? -dx : key === "ArrowDown" ? dy : -dy;
    if (along <= 0) continue;
    const across = key === "ArrowLeft" || key === "ArrowRight" ? Math.abs(dy) : Math.abs(dx);
    const d = along + 2 * across;
    if (d < bd) { bd = d; best = f; }
  }
  if (!best) return;
  const next = cui.paths.get(best);
  if (cui.rove) cui.rove.setAttribute("tabindex", "-1");
  next.setAttribute("tabindex", "0");
  cui.rove = next;
  next.focus();
}

// ---- selection

/** The only way the selection changes, so the map, chips, count and the
 * search itself always agree. */
function setSel(list) {
  edit({ counties: list }, false);     // updates warnings, plan and Run button
  refreshCounties();
}

function refreshCounties() {
  if (!cui.built) return;
  const list = sel();
  refreshMapSel();
  if (geo.ready) fillStateSelect();
  cui.chips.replaceChildren();
  if (!list.length) {
    cui.chips.append(h("span", { class: "dim" }, "Nothing selected yet. Click counties on the map, or pick a saved region."));
  }
  for (const f of list) {
    cui.chips.append(h("button", {
      type: "button", class: "fchip", "aria-pressed": "true", title: "Click to remove (you can undo)",
      "aria-label": `Remove ${countyName(f)}`, onclick: () => removeCounty(f),
    }, countyName(f), icon("x")));
  }
  cui.count.textContent = list.length ? `${list.length} of ${MAX_COUNTIES} counties selected` : "No counties selected";
  cui.clearBtn.disabled = !list.length;
  const l = cui.loaded;
  cui.regionNote.textContent = l ? (regionUnchanged() ? `· region “${l.name}”` : `· started from “${l.name}” (changed)`) : "";
  cui.saveBtn.disabled = !list.length;
  cui.saveBtn.title = list.length ? "" : "Select at least one county first";
  cui.updateBtn.hidden = !(l && !regionUnchanged() && list.length);
  cui.updateBtn.textContent = l ? `Update “${l.name}”` : "Update region";
  renderRegions();
}

function toggleCounty(fips, addOnly) {
  const cur = sel();
  if (cur.includes(fips)) {
    if (!addOnly) setSel(cur.filter((x) => x !== fips));
    return;
  }
  if (cur.length >= MAX_COUNTIES) {
    toast(`You can pick at most ${MAX_COUNTIES} counties in one search. Remove one first, or run the rest as a second search.`, "err", 5000);
    return;
  }
  setSel([...cur, fips]);
}

function removeCounty(fips) {
  const prev = sel().slice();
  setSel(prev.filter((x) => x !== fips));
  toast(`Removed ${countyName(fips)}`, "ok", 8000, { label: "Undo", fn: () => setSel(prev) });
}

function clearCounties() {
  const prev = sel().slice();
  if (!prev.length) return;
  setSel([]);
  toast(`Cleared ${plural(prev.length, "county", "counties")}`, "ok", 8000, { label: "Undo", fn: () => setSel(prev) });
}

// ---- saved regions

async function loadRegions() {
  try {
    const r = await api("GET", "/api/regions");
    cui.regions = r.regions || [];
    cui.regionsError = "";
    for (const reg of cui.regions) for (const c of reg.counties || []) if (c.display) geo.names.set(c.fips, c.display);
  } catch (e) {
    cui.regionsError = e.message;
  }
  cui.regionsLoaded = true;
  if (cui.built) refreshCounties();
}

function renderRegions() {
  const box = cui.regionList;
  box.replaceChildren();
  if (cui.regionsError) {
    box.append(h("span", { class: "dim" }, `Couldn't load your regions: ${cui.regionsError} `),
      h("button", { type: "button", class: "btn btn-ghost btn-sm", onclick: loadRegions }, "Try again"));
    return;
  }
  if (!cui.regions.length) {
    box.append(h("span", { class: "dim" }, "None yet. Select some counties and save them as a region to reuse them."));
    return;
  }
  for (const r of cui.regions) {
    const on = !!cui.loaded && cui.loaded.id === r.id;
    box.append(h("span", { class: "rgroup" },
      h("button", {
        type: "button", class: "fchip", "aria-pressed": on ? "true" : "false",
        title: `Load “${r.name}”: ${(r.counties || []).map((c) => c.display).join("; ")}`,
        onclick: () => loadRegion(r),
      }, icon("map"), r.name, h("span", { class: "n" }, String((r.counties || []).length))),
      h("button", {
        type: "button", class: "fchip-x", title: `Delete “${r.name}” (you can undo)`,
        "aria-label": `Delete region ${r.name}`, onclick: () => deleteRegion(r),
      }, icon("x"))));
  }
}

function loadRegion(r) {
  const prevSel = sel().slice(), prevLoaded = cui.loaded;
  const fips = (r.counties || []).map((c) => c.fips);
  for (const c of r.counties || []) if (c.display) geo.names.set(c.fips, c.display);
  cui.loaded = { id: r.id, name: r.name, fips: fips.slice() };
  setSel(fips);
  if (geo.ready && fips.length) showState(fips[0].slice(0, 2));
  if (prevSel.length && !sameSet(prevSel, fips)) {
    toast(`Loaded “${r.name}” (${plural(fips.length, "county", "counties")})`, "ok", 8000, {
      label: "Undo", fn: () => { cui.loaded = prevLoaded; setSel(prevSel); },
    });
  }
}

function openSaveForm() {
  if (!sel().length) return;
  cui.saveForm.hidden = false;
  cui.nameInput.value = "";
  cui.nameInput.focus();
}
function closeSaveForm() { if (cui.built) cui.saveForm.hidden = true; }

async function doSaveRegion() {
  const name = cui.nameInput.value.trim();
  if (!name) { toast("Give the region a name first.", "err"); cui.nameInput.focus(); return; }
  const fips = sel().slice();
  try {
    const r = (await api("POST", "/api/regions", { name, counties: fips })).region;
    cui.loaded = { id: r.id, name: r.name, fips };
    closeSaveForm();
    toast(`Saved region “${r.name}”`, "ok");
    await loadRegions();
  } catch (e) {
    toast(e.message, "err", 6000);
    cui.nameInput.focus();
  }
}

async function updateRegion() {
  const l = cui.loaded;
  if (!l) return;
  const fips = sel().slice();
  const before = l.fips.slice();
  try {
    await api("PUT", `/api/regions/${l.id}`, { counties: fips });
    l.fips = fips;
    toast(`Updated “${l.name}”`, "ok", 8000, {
      label: "Undo", fn: async () => {
        try { await api("PUT", `/api/regions/${l.id}`, { counties: before }); l.fips = before; await loadRegions(); }
        catch (e) { toast(e.message, "err"); }
      },
    });
    await loadRegions();
  } catch (e) {
    toast(e.message, "err", 6000);
  }
}

async function deleteRegion(r) {
  try {
    await api("DELETE", `/api/regions/${r.id}`);
  } catch (e) { toast(e.message, "err", 6000); return; }
  const wasLoaded = !!cui.loaded && cui.loaded.id === r.id;
  if (wasLoaded) cui.loaded = null;
  await loadRegions();
  toast(`Deleted region “${r.name}”`, "ok", 9000, {
    label: "Undo", fn: async () => {
      try {
        const fips = (r.counties || []).map((c) => c.fips);
        const made = (await api("POST", "/api/regions", { name: r.name, counties: fips })).region;
        if (wasLoaded && sameSet(sel(), fips)) cui.loaded = { id: made.id, name: made.name, fips };
        await loadRegions();
        toast(`Brought back “${r.name}”`, "ok");
      } catch (e) { toast(e.message, "err", 6000); }
    },
  });
}

// ================================================================= RESULTS

const COLUMNS = [
  { key: "favorite", label: "Favorite" },
  { key: "name", label: "Business", sort: "name" },
  { key: "phone", label: "Phone", sort: "phone" },
  { key: "address", label: "Address" },
  { key: "city", label: "City", sort: "city" },
  { key: "niche", label: "Type", sort: "niche" },
  { key: "status", label: "Status", sort: "status" },
  { key: "source", label: "Source" },
  { key: "created_at", label: "Added", sort: "created_at" },
];

const FILTER_KEYS = ["q", "status", "niche", "city", "source", "website", "has_phone", "run_id", "favorite"];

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
  // One chosen type (or one city) is the same on every row, so the column goes.
  // Several chosen types still differ row to row, so the Type column stays.
  const one = (k) => (k === "niche" ? rget(k) && !rget(k).includes(",") : !!rget(k))
    || Object.keys(fc[k === "city" ? "cities" : "niches"] || {}).length === 1;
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
    if (c.key === "favorite") {
      th.append(h("span", { class: "plain star-head", title: "Favorite" }, icon("star"), h("span", { class: "sr-only" }, "Favorite")));
    } else if (c.sort) {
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
  $("#r-city").addEventListener("change", (e) => setFilter({ city: e.target.value }));
  $("#r-source").addEventListener("change", (e) => setFilter({ source: e.target.value }));
  $("#r-phone").addEventListener("change", (e) => setFilter({ has_phone: e.target.checked }));
  $("#r-fav").addEventListener("change", (e) => setFilter({ favorite: e.target.checked }));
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
    if ((e.key === "f" || e.key === "F") && !e.ctrlKey && !e.metaKey && !e.altKey) {
      e.preventDefault();
      toggleStar(+tr.dataset.id);
      return;
    }
    if (e.target.closest("button")) return;     // Enter / Space on the star presses the star
    if (e.key === "Enter" || e.key === " ") { e.preventDefault(); openLead(+tr.dataset.id, { list: results.rows.map((x) => x.id) }); }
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
  renderTypeChips();
  fillSelect($("#r-city"), "All cities", fc.cities, rget("city"));
  const src = $("#r-source");
  src.value = rget("source");
  $("#r-q").value = document.activeElement === $("#r-q") ? $("#r-q").value : rget("q");
  $("#r-phone").checked = rget("has_phone") === "1";
  $("#r-fav").checked = rget("favorite") === "1";
  $("#pg-size").value = rget("per_page", "50");
  renderStatusChips();
}

/** Business types as toggle chips (several at once). Empty = all types. */
function renderTypeChips() {
  const counts = (results.facets && results.facets.niches) || {};
  const selected = rget("niche").split(",").filter(Boolean);
  const keys = Object.keys(counts);
  for (const k of selected.slice().reverse()) if (!keys.includes(k)) keys.unshift(k);
  const box = $("#type-chips");
  box.hidden = keys.length < 2 && !selected.length;
  const nodes = [h("span", { class: "lbl" }, "Type"),
    h("button", {
      type: "button", class: "fchip", "aria-pressed": selected.length ? "false" : "true",
      title: "Show every business type", onclick: () => setFilter({ niche: "" }),
    }, "All types")];
  for (const k of keys) {
    const on = selected.includes(k);
    nodes.push(h("button", {
      type: "button", class: "fchip", "aria-pressed": on ? "true" : "false",
      title: on ? "Click to stop filtering by this type" : "Click to add this type",
      onclick: () => {
        const next = new Set(selected);
        on ? next.delete(k) : next.add(k);
        setFilter({ niche: keys.filter((x) => next.has(x)).join(",") });
      },
    }, nicheName(k), h("span", { class: "n" }, fmtInt(counts[k] || 0))));
  }
  box.replaceChildren(...nodes);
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
    if (run) { results.runCache[runId] = run; label = runTitle(run); }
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
        h("div", { class: "skel", style: `width:${[30, 70, 55, 80, 50, 45, 40, 40, 35][j]}%` })))));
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
    case "favorite":
      return h("td", { class: "col-favorite" }, starButton(row));
    case "name":
      return h("td", { class: "col-name" },
        h("div", { class: "name-row" },
          h("div", { class: "name", title: row.name || "" }, row.name || "Unnamed"),
          noteIndicator(row)),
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
                         onclick: () => openLead(r, { list: results.rows.map((x) => x.id) }) },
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

// ---------------------------------------------------------------- favorites (star)

const favs = { q: "", sort: "starred", rows: [], total: 0, seq: 0, error: null };

/** Every lead object we may be holding: the grid page, the favorites page, the open drawer. */
function findLead(id) {
  return results.rows.find((r) => r.id === id) || favs.rows.find((r) => r.id === id)
    || (drawer.lead && drawer.lead.id === id ? drawer.lead : null);
}

/** Copy fresh server data into every copy of that lead we hold. */
function mergeLead(fresh) {
  for (const list of [results.rows, favs.rows]) {
    const r = list.find((x) => x.id === fresh.id);
    if (r && r !== fresh) Object.assign(r, fresh);
  }
  if (drawer.lead && drawer.lead.id === fresh.id && drawer.lead !== fresh) Object.assign(drawer.lead, fresh);
}

function paintStar(btn, on) {
  btn.setAttribute("aria-pressed", on ? "true" : "false");
  btn.setAttribute("aria-label", on ? "Remove from favorites" : "Add to favorites");
  btn.title = on ? "Remove from favorites (F)" : "Add to favorites (F)";
}

function paintStars(id, on) {
  for (const b of $$(`.star-btn[data-lead="${id}"]`)) paintStar(b, on);
}

/** The star toggle. Same look and behaviour in the grid, favorites list and drawer. */
function starButton(lead) {
  const b = h("button", { type: "button", class: "star-btn", dataset: { lead: lead.id } }, icon("star"));
  paintStar(b, !!lead.favorite);
  b.addEventListener("click", (e) => { e.stopPropagation(); toggleStar(lead.id); });
  return b;
}

function toggleStar(id) {
  const l = findLead(id);
  return setStar(id, !(l && l.favorite));
}

const starChain = new Map();     // one request at a time per lead, so quick toggles stay in order

/** Optimistic: the UI changes at once; a failure puts it back and says why. */
function setStar(id, on, { undoing = false } = {}) {
  mergeLead({ id, favorite: on, favorited_at: on ? new Date().toISOString() : null });
  paintStars(id, on);
  if (!on && currentRoute === "favorites") {
    favs.rows = favs.rows.filter((r) => r.id !== id);
    favs.total = favs.rows.length;
    renderFavorites();
  }
  const run = (starChain.get(id) || Promise.resolve()).then(async () => {
    try {
      mergeLead((await api("PUT", `/api/leads/${id}/favorite`, { favorite: on })).lead);
    } catch (e) {
      mergeLead({ id, favorite: !on });
      paintStars(id, !on);
      if (currentRoute === "favorites") loadFavorites(true);
      toast(e.message, "err", 6000);
      return;
    }
    refreshStats();
    if (currentRoute === "favorites" && on) loadFavorites(true);     // the row comes back
    toast(on ? "Added to favorites" : "Removed from favorites", "ok", undoing ? 3800 : 8000,
      undoing ? null : { label: "Undo", fn: () => setStar(id, !on, { undoing: true }) });
  });
  starChain.set(id, run);
  return run;
}

function noteIndicator(l) {
  if (!(l.note_count > 0)) return null;
  const label = plural(l.note_count, "note");
  return h("span", { class: "note-ind", title: label, "aria-label": label },
    icon("note"), h("span", null, fmtInt(l.note_count)));
}

// ---------------------------------------------------------------- pipeline

const PL_CAP = 100;
/** Board order. Keyboard steps follow it, but never step into Opted out by accident. */
const PL_ORDER = ["qualified", "site_built", "contacted", "won", "lost", "opted_out"];
const PL_HINT = {
  qualified: "Starred leads that are ready to work land here.",
  site_built: "Leads whose demo site is built.",
  contacted: "Leads you've reached out to.",
  won: "Closed deals show up here.",
  lost: "Leads that said no.",
  opted_out: "Asked not to be contacted.",
};
const pipe = { all: false, cols: {}, seq: 0, error: null, loaded: false, chain: new Map(), menu: null };
try { pipe.all = localStorage.getItem("pipeline.all") === "1"; } catch (e) { /* private mode */ }

async function loadPipeline() {
  const my = ++pipe.seq;
  const get = async (status) => {
    const q = new URLSearchParams({ status, per_page: String(PL_CAP), sort: "updated_at", dir: "desc" });
    if (!pipe.all) q.set("favorite", "1");
    const out = await api("GET", `/api/leads?${q}`);
    return [status, { rows: out.rows || [], total: out.total || 0 }];
  };
  try {
    const got = await Promise.all(PL_ORDER.map(get));
    if (my !== pipe.seq) return;
    pipe.cols = Object.fromEntries(got);
    pipe.error = null;
  } catch (e) {
    if (my !== pipe.seq) return;
    pipe.error = e.message;
  }
  pipe.loaded = true;
  renderPipeline();
}

function plAnnounce(msg) { const l = $("#pl-live"); if (l) l.textContent = msg; }

function plFind(id) {
  for (const status of PL_ORDER) {
    const col = pipe.cols[status];
    const i = col ? col.rows.findIndex((r) => r.id === id) : -1;
    if (i >= 0) return { lead: col.rows[i], status, index: i };
  }
  return null;
}

/** Lead ids in the order the board shows them, for next/prev in the drawer. */
function plIds() {
  return PL_ORDER.flatMap((s) => (pipe.cols[s] ? pipe.cols[s].rows.map((r) => r.id) : []));
}

function plPlace(lead, from, to, index = 0) {
  const a = pipe.cols[from], b = pipe.cols[to];
  const i = a.rows.indexOf(lead);
  if (i >= 0) { a.rows.splice(i, 1); a.total = Math.max(0, a.total - 1); }
  b.rows.splice(index, 0, lead);
  b.total += 1;
}

/** Move a lead to another stage: instant on screen, saved in the background, undoable. */
function plMove(id, to, { undoing = false } = {}) {
  const run = (pipe.chain.get(id) || Promise.resolve()).then(() => plMoveNow(id, to, undoing));
  pipe.chain.set(id, run.catch(() => {}));
  return run;
}

async function plMoveNow(id, to, undoing) {
  const at = plFind(id);
  if (!at || at.status === to) return;
  const { lead, status: from, index } = at;
  const prev = { status: lead.status, updated_at: lead.updated_at };
  lead.status = to;
  lead.updated_at = new Date().toISOString();
  plPlace(lead, from, to);
  renderPipeline({ focus: id, celebrate: to === "won" ? id : null });
  plAnnounce(`${lead.name} moved to ${STATUS_LABEL[to]}`);
  let out;
  try {
    out = await api("PATCH", `/api/leads/${id}`, { status: to });
  } catch (e) {
    Object.assign(lead, prev);
    plPlace(lead, to, from, index);
    renderPipeline({ focus: id });
    toast(`Couldn't move ${lead.name}: ${e.message}`, "err", 6000);
    return;
  }
  Object.assign(lead, { status: out.lead.status, updated_at: out.lead.updated_at, status_reason: out.lead.status_reason });
  afterLeadChange(out.lead);
  if (currentRoute === "pipeline") renderPipeline({ keepFocus: true });
  toast(undoing ? `Moved back to ${STATUS_LABEL[to]}` : `${lead.name} → ${STATUS_LABEL[to]}`, "ok",
    undoing ? 3800 : 9000,
    undoing ? null : { label: "Undo", fn: () => plMove(id, from, { undoing: true }) });
}

/** [ and ] step one stage; Opted out is only reached on purpose (menu or drag). */
function plStep(id, dir) {
  const at = plFind(id);
  if (!at) return;
  const i = PL_ORDER.indexOf(at.status);
  let j = i + dir;
  if (at.status === "opted_out") j = dir < 0 ? PL_ORDER.indexOf("lost") : i;
  if (j === PL_ORDER.indexOf("opted_out") && dir > 0) j = i;
  if (j < 0 || j >= PL_ORDER.length || j === i) {
    plAnnounce(`${at.lead.name} is already at the ${dir < 0 ? "first" : "last"} stage`);
    toast(dir < 0 ? "Already at the first stage" : "Last stage. Use Move to… for Opted out", "info", 2600);
    return;
  }
  plMove(id, PL_ORDER[j]);
}

function plCloseMenu(refocus = false) {
  if (!pipe.menu) return;
  const { el, btn } = pipe.menu;
  el.remove();
  btn.setAttribute("aria-expanded", "false");
  pipe.menu = null;
  if (refocus) btn.focus();
}

function plOpenMenu(btn, lead) {
  const reopen = pipe.menu && pipe.menu.btn === btn;
  plCloseMenu();
  if (reopen) return;
  const cur = plFind(lead.id);
  const items = PL_ORDER.map((s) => h("button", {
    type: "button", role: "menuitem", class: "pl-menu-item", disabled: cur && cur.status === s,
    onclick: (e) => { e.stopPropagation(); plCloseMenu(); plMove(lead.id, s); },
  }, STATUS_LABEL[s], cur && cur.status === s ? h("span", { class: "pl-menu-cur" }, "current") : null));
  const el = h("div", { class: "pl-menu", role: "menu", "aria-label": `Move ${lead.name} to` }, ...items);
  el.addEventListener("keydown", (e) => {
    const its = $$(".pl-menu-item:not(:disabled)", el), i = its.indexOf(document.activeElement);
    if (e.key === "ArrowDown") { e.preventDefault(); its[(i + 1) % its.length].focus(); }
    else if (e.key === "ArrowUp") { e.preventDefault(); its[(i - 1 + its.length) % its.length].focus(); }
    else if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); plCloseMenu(true); }
    else if (e.key === "Tab") plCloseMenu();
  });
  btn.setAttribute("aria-expanded", "true");
  el.style.visibility = "hidden";
  document.body.append(el);                    // outside the scrolling lane, so it can't be clipped
  const r = btn.getBoundingClientRect(), mh = el.offsetHeight, mw = el.offsetWidth;
  const top = r.bottom + 4 + mh > innerHeight - 8 ? Math.max(8, r.top - 4 - mh) : r.bottom + 4;
  el.style.top = `${top}px`;
  el.style.left = `${Math.max(8, Math.min(r.right - mw, innerWidth - mw - 8))}px`;
  el.style.visibility = "";
  pipe.menu = { el, btn };
  const first = $$(".pl-menu-item:not(:disabled)", el)[0];
  if (first) first.focus();
}

window.addEventListener("resize", () => plCloseMenu());
document.addEventListener("scroll", () => plCloseMenu(), true);
document.addEventListener("click", (e) => {
  if (pipe.menu && !pipe.menu.el.contains(e.target) && !pipe.menu.btn.contains(e.target)) plCloseMenu();
});

function plStar(lead) {
  const b = h("button", { type: "button", class: "star-btn", dataset: { lead: lead.id } }, icon("star"));
  paintStar(b, !!lead.favorite);
  b.addEventListener("click", (e) => {
    e.stopPropagation();
    const on = !lead.favorite;
    lead.favorite = on;                       // our copy; setStar updates the others
    setStar(lead.id, on);
  });
  return b;
}

function plCard(lead, status) {
  const note = (lead.notes || "").trim();
  const noteInd = noteIndicator(lead);
  if (noteInd && note) noteInd.title = note.length > 140 ? note.slice(0, 140) + "…" : note;
  const moveBtn = h("button", {
    type: "button", class: "pl-move", "aria-haspopup": "menu", "aria-expanded": "false",
    "aria-label": `Move ${lead.name} to another stage`, title: "Move to… ( [ and ] step left and right )",
  }, "Move", icon("arrowRight"));
  moveBtn.addEventListener("click", (e) => { e.stopPropagation(); plOpenMenu(moveBtn, lead); });
  const card = h("div", {
    class: "pl-card", role: "listitem", tabindex: "-1", draggable: "true",
    dataset: { id: lead.id, status },
    "aria-label": `${lead.name}, ${nicheName(lead.niche) || "business"}, ${STATUS_LABEL[status]}`,
  },
    h("div", { class: "pl-top" }, h("div", { class: "pl-name", title: lead.name }, lead.name), plStar(lead)),
    h("div", { class: "pl-meta" }, nicheName(lead.niche) || "—",
      lead.city ? h("span", { class: "pl-city" }, ` · ${String(lead.city).split(",")[0]}`) : null),
    lead.phone ? h("div", { class: "pl-phone" }, fmtPhone(lead.phone)) : h("div", { class: "pl-phone none" }, "No phone"),
    h("div", { class: "pl-foot" },
      noteInd,
      h("span", { class: "pl-when", title: lead.updated_at ? new Date(lead.updated_at).toLocaleString() : "" },
        icon("clock"), timeAgo(lead.updated_at) || "—"),
      moveBtn));
  card.addEventListener("click", () => { plCloseMenu(); openLead(lead.id, { list: plIds() }); });
  card.addEventListener("dragstart", (e) => {
    plCloseMenu();
    e.dataTransfer.setData("text/plain", String(lead.id));
    e.dataTransfer.effectAllowed = "move";
    card.classList.add("dragging");
    $("#pl-board").classList.add("dragging");
  });
  card.addEventListener("dragend", () => {
    card.classList.remove("dragging");
    $("#pl-board").classList.remove("dragging");
    for (const l of $$(".pl-lane.drop-over")) l.classList.remove("drop-over");
  });
  return card;
}

function plLane(status) {
  const col = pipe.cols[status] || { rows: [], total: 0 };
  const label = STATUS_LABEL[status];
  const list = h("div", { class: "pl-list", role: "list", "aria-label": `${label} leads` });
  if (!col.rows.length) {
    list.append(h("div", { class: "pl-empty" },
      h("b", null, "Drop a lead here"), h("span", null, PL_HINT[status])));
  }
  for (const r of col.rows) list.append(plCard(r, status));
  const lane = h("section", { class: `pl-lane s-${status}`, dataset: { status }, "aria-label": label },
    h("header", { class: "pl-head" },
      h("span", { class: `pl-dot s-${status}`, "aria-hidden": "true" }),
      h("h2", null, label),
      h("span", { class: "pl-count", "aria-label": plural(col.total, "lead") }, fmtInt(col.total))),
    list);
  if (col.total > col.rows.length) {
    const q = new URLSearchParams({ status });
    if (!pipe.all) q.set("favorite", "1");
    lane.append(h("a", { class: "pl-more", href: `#/results?${q}` },
      `+${fmtInt(col.total - col.rows.length)} more — view in Results`));
  }
  lane.addEventListener("dragover", (e) => {
    e.preventDefault();
    e.dataTransfer.dropEffect = "move";
    lane.classList.add("drop-over");
  });
  lane.addEventListener("dragleave", (e) => { if (!lane.contains(e.relatedTarget)) lane.classList.remove("drop-over"); });
  lane.addEventListener("drop", (e) => {
    e.preventDefault();
    lane.classList.remove("drop-over");
    const id = +e.dataTransfer.getData("text/plain");
    if (id) plMove(id, status);
  });
  return lane;
}

function renderPipeline({ focus = null, celebrate = null, keepFocus = false } = {}) {
  const board = $("#pl-board");
  if (!board) return;
  plCloseMenu();
  const keep = keepFocus && document.activeElement && document.activeElement.closest
    ? (document.activeElement.closest(".pl-card") || {}).dataset : null;
  if (keep) focus = +keep.id;
  const scroll = Object.fromEntries($$(".pl-lane", board).map((l) => [l.dataset.status, $(".pl-list", l).scrollTop]));
  const boardX = board.scrollLeft;
  $("#pl-all").checked = pipe.all;
  const total = PL_ORDER.reduce((n, s) => n + (pipe.cols[s] ? pipe.cols[s].total : 0), 0);
  if (pipe.error) {
    board.replaceChildren(h("div", { class: "empty" }, h("div", { class: "empty-icon" }, icon("alert")),
      h("h2", null, "Couldn't load the pipeline"), h("p", null, pipe.error),
      h("button", { class: "btn", type: "button", onclick: () => loadPipeline() }, icon("refresh"), "Try again")));
    $("#pl-sub").textContent = "";
    return;
  }
  $("#pl-sub").textContent = !pipe.loaded ? "Loading…" : pipe.all
    ? `${plural(total, "lead")} across every stage`
    : `${plural(total, "starred lead")} in the pipeline. Star a lead to add it.`;
  const closed = h("div", { class: "pl-col pl-closed" },
    h("div", { class: "pl-group-title" }, "Closed"), plLane("lost"), plLane("opted_out"));
  board.replaceChildren(
    ...["qualified", "site_built", "contacted", "won"].map((s) => h("div", { class: "pl-col" }, plLane(s))), closed);
  const old = $("#pl-onboard");
  if (old) old.remove();
  if (pipe.loaded && !total && !pipe.all) {
    board.before(h("div", { class: "pl-onboard", id: "pl-onboard" }, icon("star"),
      h("div", null, h("b", null, "Nothing starred yet."),
        " Star the leads you want to work from Results, or show ",
        h("button", { type: "button", class: "link-btn", onclick: () => { $("#pl-all").click(); } }, "all qualified leads"), ".")));
  }
  board.scrollLeft = boardX;
  for (const l of $$(".pl-lane", board)) $(".pl-list", l).scrollTop = scroll[l.dataset.status] || 0;
  const cards = $$(".pl-card", board);
  const target = focus && cards.find((c) => +c.dataset.id === focus);
  if (target) {
    target.tabIndex = 0;
    if (focus) target.focus({ preventScroll: false });
  } else if (cards[0]) cards[0].tabIndex = 0;
  if (celebrate && target) plCelebrate(target);
}

function plCelebrate(card) {
  card.classList.add("celebrate");
  const wrap = h("span", { class: "pl-sparks", "aria-hidden": "true" });
  for (let i = 0; i < 10; i++) {
    const a = (i / 10) * Math.PI * 2, d = 34 + (i % 3) * 12;
    wrap.append(h("i", { style: `--dx:${Math.round(Math.cos(a) * d)}px;--dy:${Math.round(Math.sin(a) * d)}px;--c:${i % 3}` }));
  }
  card.append(wrap);
  setTimeout(() => { card.classList.remove("celebrate"); wrap.remove(); }, 1400);
}

/** Roving focus between cards: ↑↓ in a stage, ←→ to the neighbouring stage. */
function plMoveFocus(card, key) {
  const lanes = $$(".pl-lane", $("#pl-board"));
  const lane = card.closest(".pl-lane"), li = lanes.indexOf(lane);
  const here = $$(".pl-card", lane), i = here.indexOf(card);
  let next = null;
  if (key === "ArrowDown") next = here[i + 1];
  else if (key === "ArrowUp") next = here[i - 1];
  else {
    const step = key === "ArrowRight" ? 1 : -1;
    for (let j = li + step; j >= 0 && j < lanes.length && !next; j += step) {
      const cs = $$(".pl-card", lanes[j]);
      if (cs.length) next = cs[Math.min(i, cs.length - 1)];
    }
  }
  if (!next) return;
  card.tabIndex = -1;
  next.tabIndex = 0;
  next.focus();
}

function plKey(e) {
  const card = e.target.closest && e.target.closest(".pl-card");
  if (!card || e.target !== card) return;
  const id = +card.dataset.id;
  if (e.key === "[" || (e.altKey && e.key === "ArrowLeft")) { e.preventDefault(); plStep(id, -1); }
  else if (e.key === "]" || (e.altKey && e.key === "ArrowRight")) { e.preventDefault(); plStep(id, 1); }
  else if (e.key === "Enter" || e.key === " ") { e.preventDefault(); card.click(); }
  else if (e.key.startsWith("Arrow") && !e.altKey && !e.ctrlKey && !e.metaKey) { e.preventDefault(); plMoveFocus(card, e.key); }
  else if ((e.key === "f" || e.key === "F") && !e.ctrlKey && !e.metaKey) { e.preventDefault(); $(".star-btn", card).click(); }
  else if (e.key === "m" || e.key === "M") { e.preventDefault(); $(".pl-move", card).click(); }
}

pages.pipeline = {
  show(params, changed) {
    if (!pages.pipeline.wired) {
      pages.pipeline.wired = true;
      $("#pl-board").addEventListener("keydown", plKey);
      $("#pl-all").addEventListener("change", (e) => {
        pipe.all = e.target.checked;
        try { localStorage.setItem("pipeline.all", pipe.all ? "1" : "0"); } catch (err) { /* ignore */ }
        pipe.loaded = false;
        loadPipeline();
      });
    }
    refreshStats();
    if (!pipe.loaded || changed) loadPipeline();
    renderPipeline();
  },
};

// ---------------------------------------------------------------- drawer

const MAX_NOTE = 20000;
const NOTE_COUNTER_FROM = 18000;      // the character counter only shows near the limit
const drawer = { lead: null, lastFocus: null, notes: null, notesError: null, editing: null, seq: 0, list: [] };

/** Open a lead given its object, or its id (fetched when no list has it). */
async function openLead(ref, opts = {}) {
  let lead = typeof ref === "object" ? ref : findLead(ref);
  if (!lead) {
    try { const out = await api("GET", `/api/leads/${ref}`); lead = out.lead || out; }
    catch (e) { toast(e.message, "err", 6000); return; }
  }
  const id = lead.id;
  const wasOpen = $("#drawer").classList.contains("open");
  // The list the drawer was opened from (J / K walk it). Default: the Results grid order.
  drawer.list = Array.isArray(opts.list) ? opts.list.slice() : results.rows.map((r) => r.id);
  results.activeId = id;
  for (const tr of $$("#grid-body tr")) tr.classList.toggle("active", +tr.dataset.id === id);
  for (const li of $$("#fav-list .fav")) li.classList.toggle("active", +li.dataset.id === id);
  drawer.lead = lead;
  if (!wasOpen) drawer.lastFocus = document.activeElement;
  drawer.notes = null;
  drawer.notesError = null;
  drawer.editing = null;
  renderDrawer(lead);
  const d = $("#drawer");
  d.classList.add("open");
  d.setAttribute("aria-hidden", "false");
  $("#backdrop").classList.add("open");
  if (!wasOpen) setTimeout(() => $("#drawer-close").focus(), 30);
  else if (!d.contains(document.activeElement) || $("#drawer-body").contains(document.activeElement)) $("#drawer-close").focus();
  for (const el of $$("#grid-body tr.active, #fav-list .fav.active")) el.scrollIntoView({ block: "nearest" });
  loadNotes();
}

/** Step to the next (+1) or previous (-1) lead of the list the drawer was opened from. */
function stepLead(dir) {
  if (!drawer.lead) return;
  const i = drawer.list.indexOf(drawer.lead.id), j = i + dir;
  if (i < 0 || j < 0 || j >= drawer.list.length) return;
  if (drawerDirty() && !confirm("Discard the note you haven't added?")) return;
  openLead(drawer.list[j], { list: drawer.list });
}

function paintDrawerNav() {
  const i = drawer.lead ? drawer.list.indexOf(drawer.lead.id) : -1, n = drawer.list.length;
  const pos = $("#drawer-pos");
  pos.hidden = i < 0;
  pos.textContent = i < 0 ? "" : `${fmtInt(i + 1)} of ${fmtInt(n)}`;
  const prev = $("#drawer-prev"), next = $("#drawer-next");
  prev.disabled = i <= 0;
  next.disabled = i < 0 || i >= n - 1;
  prev.title = i > 0 ? "Previous lead (K)" : "This is the first lead in the list";
  next.title = i >= 0 && i < n - 1 ? "Next lead (J)" : "This is the last lead in the list";
}

/** Unsaved work in the drawer: text in "Add a note", or a changed edit. */
function drawerDirty() {
  const add = $("#d-note-new");
  if (add && add.value.trim()) return true;
  const e = drawer.editing;
  if (e) {
    const n = (drawer.notes || []).find((x) => x.id === e.id);
    if (n && e.text !== n.body) return true;
  }
  return false;
}

function closeDrawer() {
  const d = $("#drawer");
  if (!d.classList.contains("open")) return false;
  if (drawerDirty() && !confirm("Discard the note you haven't added?")) return true;
  d.classList.remove("open");
  d.setAttribute("aria-hidden", "true");
  $("#backdrop").classList.remove("open");
  results.activeId = null;
  for (const el of $$("#grid-body tr.active, #fav-list .fav.active")) el.classList.remove("active");
  drawer.lead = null;
  drawer.seq++;
  drawer.editing = null;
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

function renderDrawerHead(l) {
  $("#drawer-title").textContent = l.name || "Unnamed business";
  $("#drawer-sub").textContent = [nicheName(l.niche) || l.category, l.city].filter(Boolean).join(" \u00b7 ");
  const meta = $("#drawer-meta");
  meta.replaceChildren(statusBadge(l.status),
    h("span", { class: "tag" }, l.source === "osm" ? "OpenStreetMap" : "Google"));
  const star = $("#drawer-star");
  star.dataset.lead = l.id;
  paintStar(star, !!l.favorite);
  paintDrawerNav();
}

// ---- quick actions

function copyText(text) {
  if (navigator.clipboard && window.isSecureContext) return navigator.clipboard.writeText(text);
  return new Promise((resolve, reject) => {
    const ta = h("textarea", { readonly: true, style: "position:fixed;left:-9999px;top:0" });
    ta.value = text;
    document.body.append(ta);
    ta.select();
    let ok = false;
    try { ok = document.execCommand("copy"); } catch (e) { ok = false; }
    ta.remove();
    ok ? resolve() : reject(new Error("copy blocked"));
  });
}

function actionBtn(iconName, label, { href, onclick, disabledWhy, newTab } = {}) {
  const kids = [icon(iconName), h("span", null, label)];
  if (disabledWhy) {
    return h("button", { type: "button", class: "qa-btn", disabled: true, title: disabledWhy }, ...kids);
  }
  if (href) return h("a", { class: "qa-btn", href, target: newTab ? "_blank" : null, rel: newTab ? "noopener noreferrer" : null }, ...kids);
  return h("button", { type: "button", class: "qa-btn", onclick }, ...kids);
}

function quickActions(l) {
  const phone = l.phone ? String(l.phone) : "";
  const noPhone = "No phone number for this lead";
  const maps = safeUrl(l.maps_url);
  const q = [l.name, l.city].filter(Boolean).join(" ");
  return h("div", { class: "qa", role: "group", "aria-label": "Quick actions" },
    actionBtn("copy", "Copy phone", {
      disabledWhy: phone ? null : noPhone,
      onclick: () => copyText(fmtPhone(phone)).then(
        () => toast("Copied " + fmtPhone(phone), "ok", 2200),
        () => toast("Couldn't copy. Select the number under Details instead.", "err", 5000)),
    }),
    actionBtn("phone", "Call", {
      disabledWhy: phone ? null : noPhone,
      href: phone ? `tel:${phone.replace(/[^\d+]/g, "")}` : null,
    }),
    actionBtn("search", "Check for a website", {
      disabledWhy: q ? null : "No business name to search for",
      href: q ? `https://www.google.com/search?q=${encodeURIComponent(q)}` : null, newTab: true,
    }),
    actionBtn("map", "Google Maps", {
      disabledWhy: maps ? null : "No Google Maps link for this lead",
      href: maps, newTab: true,
    }));
}

// ---- status stepper

const PATH = ["qualified", "site_built", "contacted", "won"];
const OTHER_STATUSES = STATUSES.filter((s) => !PATH.includes(s));

function paintStepper(l) {
  const box = $("#d-stepper");
  if (!box) return;
  const cur = PATH.indexOf(l.status);
  $$("[role=radio]", box).forEach((b, i) => {
    const on = i === cur;
    b.setAttribute("aria-checked", on ? "true" : "false");
    b.classList.toggle("on", on);
    b.classList.toggle("done", cur >= 0 && i < cur);
    b.tabIndex = on || (cur < 0 && i === 0) ? 0 : -1;
  });
  const sel = $("#d-status");
  sel.value = cur < 0 ? l.status : "";
  sel.classList.toggle("on", cur < 0);
}

function statusStepper(l) {
  const stops = PATH.map((s, i) => h("button", {
    type: "button", role: "radio", class: "step", dataset: { status: s },
    onclick: () => changeStatus(s, drawer.lead),
  }, h("span", { class: "dot" }, icon("check"), h("b", null, String(i + 1))), h("span", { class: "lbl" }, STATUS_LABEL[s])));
  const track = h("div", { class: "stepper", id: "d-stepper", role: "radiogroup", "aria-labelledby": "d-status-h" }, ...stops);
  // Arrows move focus; Enter / Space sets the status, so one stray key never changes a lead.
  track.addEventListener("keydown", (e) => {
    const i = stops.indexOf(document.activeElement);
    const k = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[e.key];
    if (i < 0 || !k) return;
    e.preventDefault();
    const n = stops[(i + k + stops.length) % stops.length];
    for (const b of stops) b.tabIndex = b === n ? 0 : -1;
    n.focus();
  });
  const sel = h("select", { class: "select other", id: "d-status", "aria-label": "Other status" },
    h("option", { value: "" }, "Other\u2026"),
    ...OTHER_STATUSES.map((s) => h("option", { value: s }, STATUS_LABEL[s])));
  sel.addEventListener("change", () => { if (sel.value) changeStatus(sel.value, drawer.lead); });
  return h("div", { class: "stepwrap" }, track, sel);
}

function renderDrawer(l) {
  renderDrawerHead(l);

  const body = $("#drawer-body");
  body.replaceChildren();
  body.scrollTop = 0;

  if (l.unverified ?? (l.source === "osm" && !l.website && ["qualified", "new"].includes(l.status))) {
    body.append(h("div", { class: "note compact" }, icon("warn"),
      h("div", null, h("b", null, "Unverified. "), "OpenStreetMap lists no website. Check before you reach out.")));
  }

  body.append(quickActions(l));

  const links = h("div", { class: "links" });
  const osmUrl = safeUrl(l.osm_url);
  if (osmUrl) links.append(linkBtn(osmUrl, "globe", "View on OpenStreetMap"));
  const site = safeUrl(l.website);
  if (site) links.append(linkBtn(site, "globe", "Website", l.website));
  if (links.children.length) body.append(h("div", { class: "dsec" }, h("h3", null, "Links"), links));

  body.append(h("div", { class: "dsec" }, h("h3", { id: "d-status-h" }, "Status"), statusStepper(l)));
  paintStepper(l);

  const ta = h("textarea", { class: "input", id: "d-note-new", rows: "3", maxlength: MAX_NOTE,
                             placeholder: "Who you spoke to, what they said, next step…" });
  const add = h("button", { type: "button", class: "btn btn-primary btn-sm", id: "d-note-add", disabled: true,
                            onclick: addNote }, "Add note");
  const counter = h("span", { class: "counter", id: "d-note-count", hidden: true, "aria-live": "polite" });
  const sync = () => {
    add.disabled = !ta.value.trim();
    const n = ta.value.length;
    counter.hidden = n < NOTE_COUNTER_FROM;
    counter.textContent = `${fmtInt(n)} / ${fmtInt(MAX_NOTE)}`;
    counter.classList.toggle("full", n >= MAX_NOTE);
  };
  ta.addEventListener("input", sync);
  ta.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); e.stopPropagation(); addNote(); }
  });
  body.append(h("div", { class: "dsec" },
    h("h3", null, "Notes"),
    h("div", { class: "composer" },
      h("label", { for: "d-note-new" }, "Add a note"), ta,
      h("div", { class: "composer-row" },
        h("span", { class: "hint" }, h("kbd", null, "Ctrl"), " ", h("kbd", null, "Enter"), " to add"),
        counter, add)),
    h("div", { class: "notes", id: "d-notes-list" })));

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
  renderNotes();
}

/** Update everything that shows this lead after a change made in the drawer. */
function afterLeadChange(fresh) {
  if (!fresh) return;
  mergeLead(fresh);
  const l = findLead(fresh.id) || fresh;
  const tr = $(`#grid-body tr[data-id="${fresh.id}"]`);
  if (tr) tr.replaceChildren(...visibleColumns().map((c) => cell(l, c.key)));
  if (drawer.lead && drawer.lead.id === fresh.id) {
    renderDrawerHead(drawer.lead);
    paintStepper(drawer.lead);
  }
  refreshStats();
  if (currentRoute === "favorites") loadFavorites(true);
  else if (currentRoute === "results") loadFacets();
  else if (currentRoute === "pipeline" && drawer.lead) loadPipeline();  // status changed from the drawer
}

let statusBusy = false;

async function changeStatus(next, l) {
  if (!l || statusBusy) return;
  const prev = l.status;
  if (next === prev) return;
  const box = $("#d-stepper");
  statusBusy = true;
  if (box) box.setAttribute("aria-busy", "true");
  let out;
  try {
    out = await api("PATCH", `/api/leads/${l.id}`, { status: next });
  } catch (e) {
    paintStepper(l);
    toast(e.message, "err", 6000);
    return;
  } finally {
    statusBusy = false;
    if (box) box.removeAttribute("aria-busy");
  }
  afterLeadChange(out.lead);
  toast(`${l.name || "Lead"}: ${STATUS_LABEL[next] || next}`, "ok", 9000, {
    label: "Undo", fn: async () => {
      try {
        afterLeadChange((await api("PATCH", `/api/leads/${l.id}`, { status: prev })).lead);
        toast(`Status set back to ${STATUS_LABEL[prev] || prev}`, "ok");
      } catch (e) { toast(e.message, "err", 6000); }
    },
  });
}

// ---- notes log

async function loadNotes() {
  const my = ++drawer.seq;
  const id = drawer.lead && drawer.lead.id;
  drawer.notes = null;
  drawer.notesError = null;
  renderNotes();
  try {
    const out = await api("GET", `/api/leads/${id}/notes`);
    if (my !== drawer.seq) return;
    drawer.notes = out.notes || [];
  } catch (e) {
    if (my !== drawer.seq) return;
    drawer.notesError = e.message;
  }
  renderNotes();
}

function renderNotes() {
  const box = $("#d-notes-list");
  if (!box) return;
  if (drawer.notesError) {
    box.replaceChildren(h("div", { class: "notes-msg" }, `Couldn't load notes: ${drawer.notesError} `,
      h("button", { type: "button", class: "btn btn-sm", onclick: loadNotes }, icon("refresh"), "Try again")));
  } else if (drawer.notes === null) {
    box.replaceChildren(h("div", { class: "notes-loading", role: "status", "aria-label": "Loading notes" },
      h("div", { class: "skel", style: "width:40%" }), h("div", { class: "skel", style: "width:90%;margin-top:8px" }),
      h("div", { class: "skel", style: "width:70%;margin-top:6px" })));
  } else if (!drawer.notes.length) {
    box.replaceChildren(h("p", { class: "notes-msg" }, "No notes yet."));
  } else {
    box.replaceChildren(...drawer.notes.map(noteItem));
  }
}

function noteItem(n) {
  const when = h("time", { datetime: n.created_at, title: new Date(n.created_at).toLocaleString() }, relTime(n.created_at));
  const edited = n.updated_at && n.updated_at !== n.created_at;
  const ed = drawer.editing && drawer.editing.id === n.id ? drawer.editing : null;
  const head = h("div", { class: "note-head" }, when, edited ? h("span", { class: "dim" }, "edited") : null);
  if (!ed) {
    head.append(h("span", { class: "note-actions" },
      h("button", { type: "button", class: "btn btn-ghost btn-sm", onclick: () => startEdit(n) }, "Edit"),
      h("button", { type: "button", class: "btn btn-ghost btn-sm danger", onclick: () => deleteNote(n) }, "Delete")));
    return h("div", { class: "note-item", dataset: { id: n.id } }, head, h("div", { class: "note-body" }, n.body));
  }
  const ta = h("textarea", { class: "input", rows: "4", maxlength: MAX_NOTE, "aria-label": "Edit note" });
  ta.value = ed.text;
  const save = h("button", { type: "button", class: "btn btn-primary btn-sm", onclick: () => saveEdit(n) }, "Save");
  const sync = () => { save.disabled = !ta.value.trim(); };
  sync();
  ta.addEventListener("input", () => { ed.text = ta.value; sync(); });
  ta.addEventListener("keydown", (e) => {
    if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); cancelEdit(); }
    if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); e.stopPropagation(); saveEdit(n); }
  });
  return h("div", { class: "note-item editing", dataset: { id: n.id } }, head,
    ta,
    h("div", { class: "note-edit-row" },
      h("span", { class: "hint" }, "Esc to cancel · ", h("kbd", null, "Ctrl"), " ", h("kbd", null, "Enter"), " to save"),
      h("button", { type: "button", class: "btn btn-sm", onclick: cancelEdit }, "Cancel"), save));
}

function startEdit(n) {
  const cur = drawer.editing;
  if (cur && cur.id !== n.id) {
    const old = (drawer.notes || []).find((x) => x.id === cur.id);
    if (old && old.body !== cur.text && !confirm("Discard the changes to the other note?")) return;
  }
  drawer.editing = { id: n.id, text: n.body };
  renderNotes();
  const ta = $("#d-notes-list .note-item.editing textarea");
  if (ta) { ta.focus(); ta.setSelectionRange(ta.value.length, ta.value.length); }
}

function cancelEdit() {
  const id = drawer.editing && drawer.editing.id;
  drawer.editing = null;
  renderNotes();
  const btn = $(`#d-notes-list .note-item[data-id="${id}"] .note-actions button`);
  if (btn) btn.focus();
}

async function addNote() {
  const l = drawer.lead, ta = $("#d-note-new"), btn = $("#d-note-add");
  if (!l || !ta || !ta.value.trim()) return;
  btn.disabled = true;
  let out;
  try {
    out = await api("POST", `/api/leads/${l.id}/notes`, { body: ta.value });
  } catch (e) {
    btn.disabled = !ta.value.trim();
    toast(e.message, "err", 6000);
    return;
  }
  afterLeadChange(out.lead);
  if (drawer.lead && drawer.lead.id === l.id) {
    if (drawer.notes) drawer.notes.unshift(out.note);
    ta.value = "";
    ta.dispatchEvent(new Event("input"));
    renderNotes();
    ta.focus();
  }
  toast("Note added", "ok");
}

async function saveEdit(n) {
  const ed = drawer.editing;
  if (!ed || ed.id !== n.id || !ed.text.trim()) return;
  if (ed.text === n.body) { cancelEdit(); return; }
  let out;
  try {
    out = await api("PATCH", `/api/notes/${n.id}`, { body: ed.text });
  } catch (e) {
    toast(e.message, "err", 6000);
    return;
  }
  const i = (drawer.notes || []).findIndex((x) => x.id === n.id);
  if (i >= 0) drawer.notes[i] = out.note;
  drawer.editing = null;
  renderNotes();
  afterLeadChange(out.lead);
  toast("Note saved", "ok");
}

async function deleteNote(n) {
  let out;
  try {
    out = await api("DELETE", `/api/notes/${n.id}`);
  } catch (e) {
    toast(e.message, "err", 6000);
    return;
  }
  if (drawer.notes) drawer.notes = drawer.notes.filter((x) => x.id !== n.id);
  if (drawer.editing && drawer.editing.id === n.id) drawer.editing = null;
  renderNotes();
  afterLeadChange(out.lead);
  toast("Note deleted", "ok", 9000, { label: "Undo", fn: () => restoreNote(n) });
}

async function restoreNote(n) {
  let out;
  try {
    out = await api("POST", `/api/notes/${n.id}/restore`, {});
  } catch (e) {
    toast(e.message, "err", 6000);
    return;
  }
  if (drawer.lead && drawer.lead.id === out.note.lead_id && drawer.notes
      && !drawer.notes.some((x) => x.id === out.note.id)) {
    drawer.notes.push(out.note);
    drawer.notes.sort((a, b) => (a.created_at < b.created_at ? 1 : a.created_at > b.created_at ? -1 : b.id - a.id));
    renderNotes();
  }
  afterLeadChange(out.lead);
  toast("Note restored", "ok");
}

function initDrawer() {
  $("#drawer-star").append(icon("star"));
  $("#drawer-star").addEventListener("click", () => { if (drawer.lead) toggleStar(drawer.lead.id); });
  $("#drawer-prev").append(icon("chevL"));
  $("#drawer-next").append(icon("chevR"));
  $("#drawer-prev").addEventListener("click", () => stepLead(-1));
  $("#drawer-next").addEventListener("click", () => stepLead(1));
  $("#drawer-close").addEventListener("click", closeDrawer);
  $("#drawer-cancel").addEventListener("click", closeDrawer);
  $("#backdrop").addEventListener("click", closeDrawer);
  $("#drawer").addEventListener("keydown", (e) => {
    if ((e.key === "j" || e.key === "J" || e.key === "k" || e.key === "K") && !e.ctrlKey && !e.metaKey
        && !e.altKey && !isTyping(e.target) && drawer.lead) {
      e.preventDefault();
      stepLead(e.key.toLowerCase() === "j" ? 1 : -1);
      return;
    }
    if ((e.key === "f" || e.key === "F") && !e.ctrlKey && !e.metaKey && !e.altKey
        && !isTyping(e.target) && drawer.lead) {
      e.preventDefault();
      toggleStar(drawer.lead.id);
      return;
    }
    if (e.key === "Tab") {   // keep focus inside the dialog
      const f = $$("a[href], button:not(:disabled):not([tabindex=\"-1\"]), select, textarea, input", $("#drawer"));
      if (!f.length) return;
      if (e.shiftKey && document.activeElement === f[0]) { f[f.length - 1].focus(); e.preventDefault(); }
      else if (!e.shiftKey && document.activeElement === f[f.length - 1]) { f[0].focus(); e.preventDefault(); }
    }
  });
}

// ================================================================= FAVORITES

const FAV_SORTS = { starred: ["favorited_at", "desc"], notes: ["last_note", "desc"], name: ["name", "asc"] };

function firstLine(text) {
  return String(text || "").split("\n").map((x) => x.trim()).find(Boolean) || "";
}

function favRow(l) {
  const where = [nicheName(l.niche), l.city].filter(Boolean).join(" · ");
  const note = l.note_count > 0
    ? h("span", { class: "fav-note" }, icon("note"),
        h("span", { class: "fav-note-meta" }, `${plural(l.note_count, "note")} · ${relTime(l.last_note_at)}`),
        h("span", { class: "fav-note-text" }, firstLine(l.notes)))
    : h("span", { class: "fav-note none" }, "No notes yet");
  return h("li", {
    class: `fav${drawer.lead && drawer.lead.id === l.id ? " active" : ""}`, dataset: { id: l.id },
    onclick: (e) => { if (!e.target.closest("a, .star-btn")) openLead(l, { list: favs.rows.map((x) => x.id) }); },
  },
    starButton(l),
    h("button", { type: "button", class: "fav-open" },
      h("span", { class: "fav-name" }, l.name || "Unnamed"),
      h("span", { class: "fav-where" }, where || "\u00a0"),
      note),
    h("div", { class: "fav-side" },
      statusBadge(l.status),
      l.phone ? h("a", { class: "fav-phone", href: `tel:${String(l.phone).replace(/[^\d+]/g, "")}` }, fmtPhone(l.phone)) : null));
}

function renderFavorites() {
  const list = $("#fav-list"), empty = $("#fav-empty");
  const shown = favs.rows.length;
  list.replaceChildren(...favs.rows.map(favRow));
  list.hidden = !shown;
  empty.hidden = !!shown;
  $("#fav-card").setAttribute("aria-busy", "false");
  const all = app.stats ? app.stats.favorites : favs.total;
  const sub = $("#fav-sub");
  if (favs.q && all !== undefined && all !== shown) {
    sub.textContent = `${fmtInt(shown)} of ${plural(all, "starred lead")} match. Click one to see its notes.`;
  } else {
    sub.textContent = `${plural(favs.total, "starred lead")}. Click one to see its notes.`;
  }
  if (shown) return;
  empty.replaceChildren(favs.q
    ? h("div", { class: "empty" },
        h("div", { class: "empty-icon" }, icon("search")),
        h("h2", null, "No favorites match"),
        h("p", null, "Try a different name, phone number or word from your notes."),
        h("button", { class: "btn", type: "button", onclick: () => { $("#fav-q").value = ""; favs.q = ""; loadFavorites(); } }, "Clear search"))
    : h("div", { class: "empty" },
        h("div", { class: "empty-icon" }, icon("star")),
        h("h2", null, "No favorites yet"),
        h("p", null, "Star a lead on the Results page to keep it here."),
        h("a", { class: "btn btn-primary", href: "#/results" }, "Go to Results")));
}

async function loadFavorites(quiet = false) {
  const my = ++favs.seq;
  const list = $("#fav-list"), empty = $("#fav-empty");
  if (!quiet || !favs.rows.length) {
    $("#fav-card").setAttribute("aria-busy", "true");
    if (!favs.rows.length) {
      empty.hidden = true;
      list.hidden = false;
      list.replaceChildren(...[0, 1, 2].map(() => h("li", { class: "fav loading", "aria-hidden": "true" },
        h("div", { class: "skel", style: "width:24px;height:24px" }),
        h("div", { style: "flex:1" }, h("div", { class: "skel", style: "width:35%" }), h("div", { class: "skel", style: "width:55%;margin-top:8px" })))));
    }
  }
  const [sort, dir] = FAV_SORTS[favs.sort] || FAV_SORTS.starred;
  const f = new URLSearchParams({ favorite: "1", sort, dir, per_page: "500" });
  if (favs.q) f.set("q", favs.q);
  let data;
  try {
    data = await api("GET", `/api/leads?${f}`);
  } catch (e) {
    if (my !== favs.seq) return;
    favs.rows = [];
    list.hidden = true;
    empty.hidden = false;
    $("#fav-card").setAttribute("aria-busy", "false");
    empty.replaceChildren(h("div", { class: "empty" },
      h("div", { class: "empty-icon" }, icon("alert")),
      h("h2", null, "Couldn't load favorites"),
      h("p", null, e.message),
      h("button", { class: "btn", type: "button", onclick: () => loadFavorites() }, icon("refresh"), "Try again")));
    return;
  }
  if (my !== favs.seq) return;
  favs.rows = data.rows || [];
  favs.total = data.total || 0;
  renderFavorites();
}

function initFavorites() {
  const debounced = debounce((v) => { favs.q = v.trim(); loadFavorites(true); }, 250);
  $("#fav-q").addEventListener("input", (e) => debounced(e.target.value));
  $("#fav-sort").addEventListener("change", (e) => { favs.sort = e.target.value; loadFavorites(true); });
  $("#fav-list").addEventListener("keydown", (e) => {
    const li = e.target.closest(".fav[data-id]");
    if (li && (e.key === "f" || e.key === "F") && !e.ctrlKey && !e.metaKey && !e.altKey && !isTyping(e.target)) {
      e.preventDefault();
      toggleStar(+li.dataset.id);
    }
  });
}

pages.favorites = {
  show(params, changed) {
    $("#fav-q").value = favs.q;
    $("#fav-sort").value = favs.sort;
    refreshStats().then(() => { if (favs.rows.length || favs.total === 0) renderFavorites(); });
    loadFavorites(!changed || favs.rows.length > 0);
  },
};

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
      const title = runTitle(r);
      const num = (v, k, hl) => h("div", { class: `num${hl ? " hl" : ""}` }, h("div", { class: "v" }, fmtInt(v ?? 0)), h("div", { class: "k" }, k));
      const link = h("a", {
        class: "run", href: r.status === "done" ? `#/results?${runFilters(r)}` : `#/results?run_id=${r.id}`,
      },
        h("div", { class: "q" }, h("span", { class: "txt" }, title), statusBadge(r.status === "done" ? "done" : r.status)),
        h("div", { class: "meta" },
          h("span", null, timeAgo(r.started_at)),
          h("span", null, `${nicheListLabel(runNiches(r))} · ${r.city || ""}`),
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
  // The list rows may not carry the summary (counties, region), so ask for the full run.
  let full = r;
  if (!(r.summary && (r.summary.counties || r.summary.niches))) {
    try { full = await api("GET", `/api/runs/${r.id}`); } catch (e) { full = r; }
  }
  const sum = full.summary || {};
  const niches = runNiches(full);
  const counties = Array.isArray(sum.counties) ? sum.counties.map(String) : [];
  const text = r.query || runLabel(full);
  go("search");
  onRoute();
  $("#q").value = text;
  setCompact(false);
  $("#summary").hidden = true;
  await parseNow();
  const p = search.parsed;
  if (!p) return;
  // The old run's own settings beat whatever the text parses to.
  const known = niches.filter((k) => app.nicheLabel[k]);
  if (known.length) { p.niches = known; p.niche = known[0]; p.niche_known = true; p.suggestions = []; }
  if (counties.length) {
    p.counties = counties;
    p.area_mode = "counties";
    cui.loaded = null;
    if (sum.region_name) {
      try {
        await loadRegions();
        const reg = cui.regions.find((x) => x.name === sum.region_name);
        if (reg && sameSet(reg.counties.map((c) => c.fips), counties)) cui.loaded = { id: reg.id, name: reg.name, fips: counties.slice() };
      } catch (e) { /* the counties alone are enough */ }
    }
  } else if (p.area_mode === "counties") {
    p.area_mode = "city";
  }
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
  if ((e.ctrlKey || e.metaKey) && !e.altKey && !e.shiftKey && e.key.toLowerCase() === "z"
      && !isTyping(document.activeElement) && lastUndo && Date.now() - lastUndo.at < 12000) {
    e.preventDefault();
    lastUndo.run();
    return;
  }
  if (e.key === "Enter" && (e.ctrlKey || e.metaKey) && !e.defaultPrevented && currentRoute === "search"
      && !$("#drawer").classList.contains("open")) {
    e.preventDefault();
    startSearch();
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
      const keys = runNiches(r);
      const counties = Array.isArray(r.counties) ? r.counties : ((r.summary && r.summary.counties) || []);
      beginTracking(r.id, {
        title: `Searching ${r.city || ""} for ${keys.length > 1 ? plural(keys.length, "business type") : nicheNoun(keys[0])}…`,
        niches: keys, counties: counties.map(String),
      });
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
  initFavorites();
  window.addEventListener("hashchange", onRoute);
  heartbeat();
  await refreshStats();
  if (!location.hash) history.replaceState(null, "", "#/search");
  onRoute();
  resumeRunning();
}

boot();
