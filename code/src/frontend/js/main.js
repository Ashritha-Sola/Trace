// Trace application: shell, hash router, global day context and replay controls.
// Route: #/<workspace>[/<id>]?day=<viewed>&… — the viewed day is part of every URL so views are shareable.
import { actions, endpoints, setUnauthorizedHandler } from "./api.js";
import { needsSignIn, refreshStatus, session, showSignIn, signOut } from "./session.js";
import { absorb, invalidate, loadDay, store } from "./store.js";
import { renderContextBar, renderNav } from "./shell.js";
import { $, html, mount, raw } from "./ui/dom.js";
import { icon } from "./ui/icons.js";
import { errorState, skeletonRows } from "./ui/components.js";
import { closeDrawer, confirmDialog, hideTip, toast } from "./ui/overlay.js";
import { WORKSPACES } from "./ia.js";

import overview from "./pages/overview.js";
import inbox from "./pages/inbox.js";
import investigate from "./pages/investigate.js";
import graph from "./pages/graph.js";
import temporal from "./pages/temporal.js";
import data from "./pages/data.js";
import assurance from "./pages/assurance.js";
import evaluation from "./pages/evaluation.js";
import assistant from "./pages/assistant.js";
import settings from "./pages/settings.js";

const PAGES = { overview, inbox, investigate, graph, temporal, data, assurance, evaluation, assistant, settings };
const THEMES = [["ledger", "Light"], ["nocturne", "Dark"]];

const appEl = $("#app");
const navEl = $("#nav");
const barEl = $("#contextbar");
const mainEl = $("#main");
let cleanup = null;
let renderToken = 0;
let current = { page: "", id: null };
let busy = "";

export function parseHash(hash = location.hash) {
  const h = hash.replace(/^#/, "") || "/overview";
  const [path, q = ""] = h.split("?");
  const parts = path.split("/").filter(Boolean);
  return { page: parts[0] || "overview", id: parts[1] ? decodeURIComponent(parts.slice(1).join("/")) : null, params: new URLSearchParams(q) };
}

/** Build a route that keeps the viewed day unless overridden. */
export function href(page, id = null, params = {}) {
  const q = new URLSearchParams();
  const day = params.day ?? store.viewed;
  if (day !== store.horizon) q.set("day", day);
  Object.entries(params).forEach(([k, v]) => { if (k !== "day" && v !== undefined && v !== null && v !== "") q.set(k, v); });
  const qs = q.toString();
  return `#/${page}${id ? `/${encodeURIComponent(id)}` : ""}${qs ? `?${qs}` : ""}`;
}

export function go(page, id = null, params = {}) {
  location.hash = href(page, id, params);
}

function setDay(day) {
  const r = parseHash();
  const params = Object.fromEntries(r.params);
  params.day = Math.max(1, Math.min(store.horizon, day));
  // Day-specific ids (INS-D47-…) don't exist on other days: fall back to the workspace's default selection.
  const keepId = r.page !== "investigate" && r.page !== "inbox" ? r.id : null;
  // …but keep following the same hypothesis lineage when it exists on the target day.
  const hyp = !keepId && r.id ? store.payload?.insights?.find((i) => i.id === r.id)?.hypothesis_id : null;
  if (hyp) params.hyp = hyp;
  else delete params.hyp;
  go(r.page, keepId, params);
}

function userBadge() {
  const st = session.status;
  if (!st?.auth_enabled || !st.user) return "";
  return html`<div class="nav__user" title="Signed in as ${st.user.username} (${st.user.role})">${raw(icon("user"))}<span class="nav__label truncate">${st.user.username}<small>${st.user.role}</small></span>
    <button class="btn btn--ghost btn--sm btn--icon" data-action="sign-out" aria-label="Sign out" title="Sign out">${raw(icon("logout"))}</button></div>`;
}

function themeButtons() {
  const cur = document.documentElement.dataset.theme;
  return html`${userBadge()}<div class="nav__tools">
    <div class="nav__theme" role="group" aria-label="Theme">${THEMES.map(([id, label]) => html`<button data-theme-set="${id}" aria-pressed="${String(cur === id)}">${label}</button>`)}</div>
    <button class="nav__toggle" data-action="nav-toggle" aria-label="Collapse navigation" title="Collapse navigation">${raw(icon("panel"))}</button>
  </div>`;
}

function renderChrome() {
  const p = store.payload;
  const emerging = (p?.insights || []).filter((i) => i.status === "emerging").length;
  mount(navEl, renderNav({ active: current.page, counts: { inbox: emerging }, footer: themeButtons() }));
  navEl.querySelectorAll(".nav__item").forEach((a) => {
    const ws = WORKSPACES.find((w) => a.getAttribute("title") === w.label);
    if (ws) a.setAttribute("href", href(ws.id));
  });
  const atEnd = store.horizon >= store.maxDay;
  mount(barEl, renderContextBar({
    dataset: store.dataset || "No dataset",
    horizon: store.horizon,
    maxDay: store.maxDay,
    viewed: store.viewed,
    tsLabel: p?.ts_label,
    totalRecords: store.totalRecords,
    extra: html`
      ${store.viewed < store.horizon ? html`<button class="btn btn--ghost btn--sm" data-action="day-latest" title="Jump to the latest processed day (Day ${store.horizon})">Latest</button>` : ""}
      <div class="replay" role="group" aria-label="Replay engine">
        <span class="contextbar__label">Replay</span>
        <button class="btn btn--secondary btn--sm" data-action="replay-step" ${atEnd || busy ? raw("disabled") : ""} title="Process the next day of records">${raw(icon("next"))}Step</button>
        <button class="btn btn--secondary btn--sm" data-action="replay-all" ${atEnd || busy ? raw("disabled") : ""} title="Process all remaining days">${raw(icon("play"))}${store.maxDay ? `Run to Day ${store.maxDay}` : "Run all"}</button>
        <button class="btn btn--ghost btn--sm btn--icon" data-action="replay-reset" ${store.horizon === 0 || busy ? raw("disabled") : ""} title="Reset the replay clock" aria-label="Reset the replay clock">${raw(icon("clock"))}</button>
      </div>
      ${busy ? html`<span class="busy" role="status"><span class="spinner"></span>${busy}</span>` : ""}`,
  }));
}

async function route() {
  const token = ++renderToken;
  const r = parseHash();
  if (!PAGES[r.page]) return go("overview");
  const prevPage = current.page;
  current = { page: r.page, id: r.id };
  const requested = r.params.has("day") ? Number(r.params.get("day")) : store.horizon;
  store.viewed = Math.max(store.horizon ? 1 : 0, Math.min(store.horizon, Number.isFinite(requested) ? requested : store.horizon));
  hideTip();
  closeDrawer();
  const pageEl = ensurePage(prevPage !== r.page);
  try {
    store.payload = await loadDay(store.viewed);
  } catch (err) {
    renderChrome();
    mount(pageEl, html`<div class="page">${errorState({ title: "Could not load the selected day", body: err.message, retry: true })}</div>`);
    return;
  }
  if (token !== renderToken) return;
  renderChrome();
  document.title = `${WORKSPACES.find((w) => w.id === r.page)?.label || "Trace"} · Day ${store.viewed} · Trace`;
  const ctx = { payload: store.payload, viewed: store.viewed, horizon: store.horizon, maxDay: store.maxDay, id: r.id, params: r.params, href, go, reload, isCurrent: () => token === renderToken };
  try {
    // update() handles in-workspace navigation (selection, focus); returning false asks for a full re-render.
    const handled = prevPage === r.page && PAGES[r.page].update ? await PAGES[r.page].update(pageEl, ctx) : false;
    if (handled === false && token === renderToken) {
      const el = prevPage === r.page ? ensurePage(true) : pageEl;
      cleanup = (await PAGES[r.page].render(el, ctx)) || null;
    }
  } catch (err) {
    console.error(err);
    if (token === renderToken) mount(pageEl, html`<div class="page">${errorState({ title: "Something went wrong in this workspace", body: err.message, retry: true })}</div>`);
  }
}

function ensurePage(fresh) {
  let el = $("#page");
  if (!el || fresh) {
    cleanup?.();
    cleanup = null;
    mainEl.innerHTML = '<div id="page" class="workspace"></div>';
    el = $("#page");
    mount(el, html`<div class="page">${skeletonRows(6)}</div>`);
    mainEl.scrollTop = 0;
  }
  return el;
}

/** Re-sync with the engine after any state-changing action, then re-render the current route. */
export async function reload({ followHorizon = false } = {}) {
  invalidate();
  const st = await endpoints.state();
  absorb(st);
  const r = parseHash();
  if (followHorizon && r.params.has("day")) {
    r.params.delete("day");
    location.hash = `#/${r.page}${r.id ? `/${encodeURIComponent(r.id)}` : ""}${r.params.toString() ? `?${r.params}` : ""}`;
    return;
  }
  current.page = ""; // force full render
  await route();
}

async function replay(kind) {
  if (busy) return;
  if (kind === "reset") {
    const ok = await confirmDialog({
      title: "Reset the replay clock?",
      body: html`<p>The engine returns to Day 0 and discards computed assessments. Recorded reviewer decisions and the audit trail are kept. You can replay again at any time.</p>`,
      confirm: "Reset clock",
      danger: true,
    });
    if (!ok) return;
  }
  busy = kind === "all" ? "Processing remaining days…" : kind === "step" ? "Processing next day…" : "Resetting…";
  renderChrome();
  try {
    const res = await (kind === "step" ? actions.step() : kind === "all" ? actions.runAll() : actions.reset());
    absorb(res);
    toast(kind === "reset" ? "Replay clock reset to Day 0." : `Processed through Day ${res.current_day}.`, { tone: "success" });
  } catch (err) {
    toast(`Replay failed: ${err.message}`, { tone: "error" });
  } finally {
    busy = "";
  }
  await reload({ followHorizon: true });
}

document.addEventListener("click", (e) => {
  const t = e.target.closest("[data-action],[data-theme-set]");
  if (!t) return;
  if (t.dataset.themeSet) {
    document.documentElement.dataset.theme = t.dataset.themeSet;
    localStorage.setItem("trace-theme", t.dataset.themeSet);
    window.dispatchEvent(new CustomEvent("trace:theme"));
    renderChrome();
    return;
  }
  const a = t.dataset.action;
  if (a === "day-prev") setDay(store.viewed - 1);
  else if (a === "day-next") setDay(store.viewed + 1);
  else if (a === "day-latest") setDay(store.horizon);
  else if (a === "replay-step") replay("step");
  else if (a === "replay-all") replay("all");
  else if (a === "replay-reset") replay("reset");
  else if (a === "retry") reload();
  else if (a === "sign-out") signOut();
  else if (a === "nav-toggle") {
    const collapsed = appEl.dataset.nav === "collapsed" || (!appEl.dataset.nav && window.innerWidth < 1440);
    appEl.dataset.nav = collapsed ? "expanded" : "collapsed";
  }
});

document.addEventListener("keydown", (e) => {
  if (e.target.closest("input, textarea, select, [contenteditable]") || e.metaKey || e.ctrlKey || e.altKey) return;
  if (e.key === "[") setDay(store.viewed - 1);
  else if (e.key === "]") setDay(store.viewed + 1);
  else if (e.key === "/") {
    const s = document.querySelector("[data-search]");
    if (s) { e.preventDefault(); s.focus(); }
  }
});

window.addEventListener("hashchange", route);

let signingIn = false;
setUnauthorizedHandler(async () => {
  // Session expired mid-use: ask to sign in again, then resume where the analyst was.
  if (signingIn) return;
  signingIn = true;
  try { await refreshStatus(); } catch { /* server unreachable: the error state will show */ }
  await showSignIn("Your session has ended. Please sign in again.");
  signingIn = false;
  await reload();
});

async function boot() {
  document.documentElement.dataset.theme = localStorage.getItem("trace-theme") || "ledger";
  try {
    await refreshStatus();
    if (needsSignIn()) {
      signingIn = true;
      await showSignIn();
      signingIn = false;
    }
    absorb(await endpoints.state());
  } catch (err) {
    mount($("#main"), html`<div class="page">${errorState({ title: "Trace service unavailable", body: err.message, retry: true })}</div>`);
    return;
  }
  if (!store.horizon && store.maxDay) {
    mount(navEl, renderNav({ footer: themeButtons() }));
    renderChrome();
  }
  await route();
}

boot();
