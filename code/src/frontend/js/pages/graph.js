// Knowledge Graph workspace: semantic-zoom canvas, filters, hypothesis focus, entity/edge/record inspector, graph Q&A.
import { actions, endpoints } from "../api.js";
import { createGraphView, LEVELS } from "../graph/view.js";
import { NODE_SHAPES } from "../graph/style.js";
import { $, $$, html, mount, raw } from "../ui/dom.js";
import { icon } from "../ui/icons.js";
import { byPriority, int, NODE_TYPES, PROVENANCE, score, statusMeta } from "../ui/format.js";
import { chip, emptyState, errorState, severityBars, skeletonRows, statusBadge } from "../ui/components.js";
import { entityIndex, notStarted } from "./common.js";
import { assistantAnswer, openRecord } from "./shared.js";

const SHAPE_SVG = {
  "round-rectangle": '<rect x="2" y="4" width="12" height="8" rx="2"/>',
  "round-hexagon": '<path d="M8 2.5 13 5.2v5.6L8 13.5 3 10.8V5.2z"/>',
  "round-diamond": '<path d="M8 2 14 8 8 14 2 8z"/>',
  ellipse: '<circle cx="8" cy="8" r="5.5"/>',
  "round-tag": '<path d="M2.5 4.5h8l3 3.5-3 3.5h-8z"/>',
  "round-triangle": '<path d="M8 2.5 14 13H2z"/>',
  rectangle: '<rect x="2.5" y="3.5" width="11" height="9"/>',
};
const LINE = { reference: "", observed: "", derived: "5 3", inferred: "1.5 3" };
let st = null; // view state that survives same-day route updates

function legend(types) {
  return html`<div class="graph-legend panel" id="graph-legend" ${window.innerWidth < 1600 ? raw("hidden") : ""}>
    <div class="graph-legend__group"><span class="t-overline">Entity type</span>${types.map((t) => html`<button class="legend-toggle" data-type="${t}" aria-pressed="${String(st.types.has(t))}"><svg viewBox="0 0 16 16" class="legend-shape">${raw(SHAPE_SVG[NODE_SHAPES[t]] || SHAPE_SVG.ellipse)}</svg>${NODE_TYPES[t]?.label || t}</button>`)}</div>
    <div class="graph-legend__group"><span class="t-overline">Relationship provenance</span>${Object.entries(PROVENANCE).map(([k, p]) => html`<button class="legend-toggle" data-prov="${k}" aria-pressed="${String(st.prov.has(k))}" title="${p.hint}"><svg viewBox="0 0 28 8" class="legend-line"><line x1="1" y1="4" x2="27" y2="4" style="stroke:var(--edge-${k})" stroke-width="2" stroke-dasharray="${LINE[k]}"/></svg>${p.label}</button>`)}</div>
    <div class="graph-legend__group"><span class="t-overline">Alert halo</span>${["emerging", "ambiguous", "unknown_pattern"].map((s) => html`<span class="legend__item"><span class="halo halo--${statusMeta(s).tone}"></span>${statusMeta(s).label}</span>`)}<span class="legend__item"><span class="halo halo--new"></span>New on this day</span></div>
  </div>`;
}

function levelControl(level) {
  return html`<div class="segmented segmented--levels" role="group" aria-label="Semantic zoom level">${LEVELS.map((l) => html`<button data-level="${l.id}" aria-pressed="${String(l.id === level)}" title="${l.hint}"><span class="lvl-dot"></span>${l.label}</button>`)}</div>`;
}

async function inspectEntity(root, ctx, id) {
  const host = $("#graph-inspector", root);
  host.hidden = false;
  mount(host, html`<div class="inspector__head"><span class="t-overline">Entity</span><button class="btn btn--ghost btn--icon btn--sm ml-auto" data-close aria-label="Close inspector">${raw(icon("close"))}</button></div><div class="inspector__body">${skeletonRows(8)}</div>`);
  let d;
  try {
    d = await endpoints.entity(id, ctx.viewed);
  } catch (err) {
    mount($(".inspector__body", host), errorState({ title: "Entity unavailable", body: err.message }));
    return;
  }
  if (st.selected !== id) return;
  const idx = entityIndex(ctx.payload);
  const node = idx.get(id) || {};
  const involved = (ctx.payload.insights || []).filter((i) => (i.entities || []).includes(id) || (i.blast_radius || []).includes(id)).sort(byPriority);
  const types = Object.entries(d.errors_by_type || {}).sort((a, b) => b[1] - a[1]);
  const maxT = Math.max(1, ...types.map(([, v]) => v));
  const byName = new Map([...idx.values()].map((n) => [n.label || n.name, n.id]));
  mount($(".inspector__body", host), html`
    <div class="stack gap-3">
      <span class="t-meta">${NODE_TYPES[d.type]?.label || d.type}${d.criticality ? ` · ${d.criticality} criticality` : ""}</span>
      <h2 class="t-h3">${d.name || id}</h2>
      <div class="row gap-3 wrap"><span class="chip chip--mono">${id}</span>${node.alert_status && node.alert_status !== "none" ? statusBadge(node.alert_status) : ""}${node.first_seen_day ? chip(`First seen Day ${node.first_seen_day}`) : ""}</div>
    </div>
    <div class="mini-kpis"><div><span class="t-figure t-num">${int(d.error_count)}</span><span class="t-meta">signals to date</span></div><div><span class="t-figure t-num">${score(d.max_severity)}</span><span class="t-meta">max severity</span></div><div><span class="t-figure t-num">${int(d.potential_reach_count)}</span><span class="t-meta">reachable entities</span></div></div>
    ${types.length ? html`<section><h3 class="t-overline mb-3">Signals by type</h3><div class="hbars">${types.map(([k, v]) => html`<span>${k.replace(/_/g, " ")}</span><span class="hbars__bar"><i style="width:${((v / maxT) * 100).toFixed(1)}%"></i></span><span class="t-num">${v}</span>`)}</div></section>` : ""}
    ${involved.length ? html`<section><h3 class="t-overline mb-3">Hypotheses involving this entity</h3><ul class="link-list">${involved.map((i) => html`<li><a href="${ctx.href("investigate", i.id)}">${statusBadge(i.status)}<span class="truncate">${i.risk}</span><span class="t-num t-3 ml-auto">${score(i.confidence)}</span></a></li>`)}</ul></section>` : ""}
    <section><div class="row mb-3"><h3 class="t-overline">Blast radius</h3><button class="btn btn--ghost btn--sm ml-auto" data-reach>${raw(icon("layers"))}Highlight reach</button></div>
      ${(d.inspect_paths || []).length ? html`<ul class="paths">${d.inspect_paths.slice(0, 6).map((p, i) => html`<li><button class="path-btn" data-path="${i}">${p.map((n, j) => html`${j ? raw('<span class="path-sep">→</span>') : ""}<span>${n}</span>`)}</button></li>`)}</ul>${d.inspect_paths.length > 6 ? html`<p class="t-meta mt-2">${d.inspect_paths.length - 6} more paths</p>` : ""}` : html`<p class="t-meta">No downstream paths.</p>`}
    </section>
    <section><h3 class="t-overline mb-3">Direct relationships · ${(d.connected_entities || []).length}</h3><ul class="rel-list">${(d.connected_entities || []).map((c) => {
      const other = c.source === id ? { id: c.target, name: c.target_name, dir: "→" } : { id: c.source, name: c.source_name, dir: "←" };
      return html`<li><button class="rel-btn" data-goto="${other.id}"><span class="t-3">${other.dir} ${c.relation}</span><span class="truncate">${other.name || other.id}</span><span class="prov prov--${c.provenance}">${PROVENANCE[c.provenance]?.label || c.provenance}</span></button></li>`;
    })}</ul></section>
    <section><h3 class="t-overline mb-3">Recent signals</h3><ul class="evlist">${(d.recent_observations || []).slice(0, 8).map((r) => html`<li class="evlist__item"><span class="t-num t-3">Day ${r.day}</span><button class="linklike grow" data-record="${r.id}"><span class="t-mono t-3">${r.id}</span><span class="evlist__text">${r.text}</span></button>${severityBars(r.severity)}</li>`)}</ul></section>
    <div class="row gap-3 wrap"><a class="btn btn--secondary btn--sm" href="${ctx.href("data", null, { entity: id })}">${raw(icon("data"))}All records</a><button class="btn btn--secondary btn--sm" data-explain="${id}">${raw(icon("ask"))}Explain this entity</button></div>
    <div id="entity-explain"></div>`);
  st.entityDetail = { d, byName };
}

function inspectEdge(root, ctx, e) {
  const host = $("#graph-inspector", root);
  host.hidden = false;
  mount(host, html`<div class="inspector__head"><span class="t-overline">Relationship</span><button class="btn btn--ghost btn--icon btn--sm ml-auto" data-close aria-label="Close inspector">${raw(icon("close"))}</button></div>
    <div class="inspector__body"><h2 class="t-h3">${e.sourceLabel} <span class="t-3">→</span> ${e.targetLabel}</h2>
    <dl class="kv kv--spaced"><dt>Relation</dt><dd>${e.relation}</dd><dt>Provenance</dt><dd><span class="prov prov--${e.provenance}">${PROVENANCE[e.provenance]?.label || e.provenance}</span> <span class="t-meta">${PROVENANCE[e.provenance]?.hint || ""}</span></dd>
    <dt>First seen</dt><dd>Day ${e.first_seen_day}</dd>${e.derived_from_record ? html`<dt>Derived from</dt><dd><button class="linklike t-mono" data-record="${e.derived_from_record}">${e.derived_from_record}</button></dd>` : ""}</dl>
    <div class="row gap-3"><button class="btn btn--secondary btn--sm" data-goto="${e.source}">Open ${e.sourceLabel}</button><button class="btn btn--secondary btn--sm" data-goto="${e.target}">Open ${e.targetLabel}</button></div></div>`);
}

function openAsk(root, ctx) {
  const host = $("#graph-inspector", root);
  host.hidden = false;
  st.selected = null;
  mount(host, html`<div class="inspector__head"><span class="t-overline">Ask the graph</span><button class="btn btn--ghost btn--icon btn--sm ml-auto" data-close aria-label="Close">${raw(icon("close"))}</button></div>
    <div class="inspector__body"><form class="stack gap-3" id="qa-form"><textarea class="input textarea" name="q" rows="3" required placeholder="e.g. Which objectives are exposed by the card gateway?"></textarea>
    <div class="row"><span class="t-meta">Answers cite records known by Day ${ctx.viewed}</span><button class="btn btn--primary btn--sm ml-auto">${raw(icon("ask"))}Ask</button></div></form><div id="qa-out" class="mt-5"></div></div>`);
  $("#qa-form textarea", host).focus();
}

function applyFilters() {
  st.view.filter({ types: st.types, provenance: st.prov, alertingOnly: st.alertingOnly, newOnly: st.newOnly });
  updateStats();
}

function updateStats() {
  if (!st?.view) return;
  const s = st.view.stats();
  const el = document.getElementById("graph-stats");
  if (el) el.textContent = `${s.nodes} entities · ${s.edges} relationships${s.records ? ` · ${s.records} signals in view` : ""} · zoom ${s.zoom.toFixed(2)}`;
}

function applyFocusParam(ctx) {
  const focusId = ctx.params.get("focus");
  const ins = (ctx.payload.insights || []).find((i) => i.id === focusId);
  const sel = document.getElementById("graph-focus");
  if (sel) sel.value = ins ? ins.id : "";
  if (ins) st.view.focus(ins.entities || [], [...(ins.blast_radius || []), ...(ins.objectives_exposed || [])]);
  else st.view.focus(null);
}

export default {
  async render(root, ctx) {
    if (!ctx.horizon) return mount(root, notStarted(ctx)) && null;
    const map = ctx.payload.abstract_map || { nodes: [], edges: [] };
    if (!map.nodes.length) return mount(root, html`<div class="page">${emptyState({ title: "The graph is empty on this day" })}</div>`) && null;
    const types = [...new Set(map.nodes.map((n) => n.node_type))].sort((a, b) => Object.keys(NODE_TYPES).indexOf(a) - Object.keys(NODE_TYPES).indexOf(b));
    st = { day: ctx.viewed, payload: ctx.payload, ctx, types: new Set(types), prov: new Set(Object.keys(PROVENANCE)), alertingOnly: false, newOnly: false, selected: null, level: 1 };
    const raised = [...(ctx.payload.insights || [])].filter((i) => i.status !== "none").sort(byPriority);
    const newCount = map.nodes.filter((n) => n.first_seen_day === ctx.viewed).length + map.edges.filter((e) => e.first_seen_day === ctx.viewed).length;

    mount(root, html`<div class="ws-canvas ws-graph">
      <div class="ws-canvas__toolbar graph-toolbar">
        <div class="input-group graph-search">${raw(icon("search"))}<input class="input" id="graph-q" list="graph-entities" placeholder="Find entity" data-search aria-label="Find entity"><datalist id="graph-entities">${map.nodes.map((n) => html`<option value="${n.label || n.id}">${n.id}</option>`)}</datalist></div>
        <label class="graph-focus"><span class="sr-only">Focus on hypothesis</span><select class="select" id="graph-focus"><option value="">All entities · no focus</option>${raised.map((i) => html`<option value="${i.id}">${statusMeta(i.status).label} · ${i.risk}</option>`)}</select></label>
        <div id="graph-levels">${levelControl(1)}</div>
        <div class="graph-toolbar__end">
          <button class="btn btn--secondary btn--sm" data-toggle="alerting" aria-pressed="false" title="Show only entities with an active alert">${raw(icon("alert"))}Alerting</button>
          <button class="btn btn--secondary btn--sm" data-toggle="new" aria-pressed="false" ${newCount ? "" : raw("disabled")} title="Entities first seen on this day">New today${newCount ? html` · ${newCount}` : ""}</button>
          <button class="btn btn--secondary btn--sm" data-ask>${raw(icon("ask"))}Ask</button>
        </div>
      </div>
      <div class="graph-canvas" id="graph-canvas" aria-label="Knowledge graph as of Day ${ctx.viewed}" role="application"></div>
      ${legend(types)}
      <button class="btn btn--secondary btn--sm graph-legend-toggle" data-legend aria-expanded="${String(window.innerWidth >= 1600)}">${raw(icon("layers"))}Legend</button>
      <div class="graph-zoom panel">
        <button class="btn btn--ghost btn--icon btn--sm" data-zoom="in" aria-label="Zoom in">+</button>
        <button class="btn btn--ghost btn--icon btn--sm" data-zoom="out" aria-label="Zoom out">−</button>
        <button class="btn btn--ghost btn--icon btn--sm" data-zoom="fit" aria-label="Fit to screen" title="Fit">${raw(icon("overview"))}</button>
        <button class="btn btn--ghost btn--icon btn--sm" data-export aria-label="Export PNG" title="Export PNG">${raw(icon("link"))}</button>
      </div>
      <div class="graph-stats t-meta" id="graph-stats"></div>
      <aside class="ws-canvas__inspector panel inspector" id="graph-inspector" hidden aria-label="Inspector"></aside>
    </div>`);

    st.view = createGraphView($("#graph-canvas", root), {
      map,
      insights: ctx.payload.insights || [],
      viewed: ctx.viewed,
      onLevel: (lvl) => { st.level = lvl; mount($("#graph-levels", root), levelControl(lvl)); updateStats(); },
      onSelect: (sel) => {
        if (!sel) { st.selected = null; $("#graph-inspector", root).hidden = true; return; }
        if (sel.kind === "node") { st.selected = sel.data.id; inspectEntity(root, st.ctx, sel.data.id); }
        else if (sel.kind === "edge") { st.selected = null; inspectEdge(root, st.ctx, sel.data); }
        else if (sel.kind === "record") openRecord(sel.data.record_id, st.ctx);
      },
    });
    st.view.cy.on("viewport", () => requestAnimationFrame(updateStats));
    applyFocusParam(ctx);
    if (ctx.id) st.view.select(ctx.id);
    updateStats();

    const onClick = async (e) => {
      const t = e.target;
      const lv = t.closest("[data-level]");
      if (lv) return st.view.toLevel(Number(lv.dataset.level));
      const z = t.closest("[data-zoom]");
      if (z) return z.dataset.zoom === "fit" ? st.view.fit() : st.view.zoomBy(z.dataset.zoom === "in" ? 1.4 : 1 / 1.4);
      if (t.closest("[data-export]")) {
        const a = document.createElement("a");
        a.href = st.view.png();
        a.download = `risk-radar-graph-day-${st.day}.png`;
        a.click();
        return;
      }
      const ty = t.closest("[data-type]");
      if (ty) { st.types.has(ty.dataset.type) ? st.types.delete(ty.dataset.type) : st.types.add(ty.dataset.type); ty.setAttribute("aria-pressed", String(st.types.has(ty.dataset.type))); return applyFilters(); }
      const pv = t.closest("[data-prov]");
      if (pv) { st.prov.has(pv.dataset.prov) ? st.prov.delete(pv.dataset.prov) : st.prov.add(pv.dataset.prov); pv.setAttribute("aria-pressed", String(st.prov.has(pv.dataset.prov))); return applyFilters(); }
      const tg = t.closest("[data-toggle]");
      if (tg) {
        const k = tg.dataset.toggle === "alerting" ? "alertingOnly" : "newOnly";
        st[k] = !st[k];
        tg.setAttribute("aria-pressed", String(st[k]));
        return applyFilters();
      }
      if (t.closest("[data-ask]")) return openAsk(root, st.ctx);
      const lg = t.closest("[data-legend]");
      if (lg) { const el = $("#graph-legend", root); el.hidden = !el.hidden; lg.setAttribute("aria-expanded", String(!el.hidden)); return; }
      if (t.closest("[data-close]")) { $("#graph-inspector", root).hidden = true; st.selected = null; st.view.cy.$(":selected").unselect(); return; }
      const g = t.closest("[data-goto]");
      if (g) return st.view.select(g.dataset.goto);
      const rec = t.closest("[data-record]");
      if (rec) return openRecord(rec.dataset.record, st.ctx);
      if (t.closest("[data-reach]") && st.entityDetail) {
        const d = st.entityDetail.d;
        st.view.focus([d.id], d.potential_reach || []);
        return;
      }
      const p = t.closest("[data-path]");
      if (p && st.entityDetail) {
        const names = st.entityDetail.d.inspect_paths[Number(p.dataset.path)] || [];
        st.view.highlightPaths([names.map((n) => st.entityDetail.byName.get(n) || n)]);
        return;
      }
      const ex = t.closest("[data-explain]");
      if (ex) {
        const out = $("#entity-explain", root);
        ex.disabled = true;
        mount(out, skeletonRows(4));
        try { mount(out, assistantAnswer(await actions.explain({ entity_id: ex.dataset.explain, day: st.day }))); }
        catch (err) { mount(out, errorState({ title: "Explanation unavailable", body: err.message })); }
        ex.disabled = false;
      }
    };
    const onChange = (e) => {
      if (e.target.id === "graph-focus") st.ctx.go("graph", null, { focus: e.target.value || undefined });
      if (e.target.id === "graph-q") {
        const v = e.target.value.trim().toLowerCase();
        const n = map.nodes.find((x) => (x.label || "").toLowerCase() === v || x.id.toLowerCase() === v) || map.nodes.find((x) => (x.label || x.id).toLowerCase().includes(v));
        if (n) st.view.select(n.id);
      }
    };
    const onSubmit = async (e) => {
      if (e.target.id !== "qa-form") return;
      e.preventDefault();
      const q = new FormData(e.target).get("q").trim();
      if (!q) return;
      const out = $("#qa-out", root);
      const btn = e.target.querySelector("button");
      btn.disabled = true;
      mount(out, skeletonRows(5));
      try { mount(out, html`<p class="t-meta mb-3">“${q}”</p>${assistantAnswer(await actions.ask(q, st.day))}`); }
      catch (err) { mount(out, errorState({ title: "No answer", body: err.message })); }
      btn.disabled = false;
    };
    root.addEventListener("click", onClick);
    root.addEventListener("change", onChange);
    root.addEventListener("submit", onSubmit);
    return () => { st?.view?.destroy(); st = null; };
  },

  async update(root, ctx) {
    if (!st || st.day !== ctx.viewed || st.payload !== ctx.payload) return false;
    st.ctx = ctx;
    applyFocusParam(ctx);
    if (ctx.id) st.view.select(ctx.id);
    return true;
  },
};

