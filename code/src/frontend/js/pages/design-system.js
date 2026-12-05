// Living design-system reference. Every data sample is read from the running backend; nothing is mocked.
import { ApiError, endpoints } from "../api.js";
import { $, html, mount, raw } from "../ui/dom.js";
import { icon } from "../ui/icons.js";
import { bytes, byPriority, dayLabel, int, NODE_TYPES, PROVENANCE, score, signed, statusMeta, STATUS } from "../ui/format.js";
import { contrast, wcagGrade } from "../ui/color.js";
import {
  chip, contributions, emptyState, errorState, evidenceItem, kpi, meter, panel, reviewBadge, skeletonRows, statusBadge,
} from "../ui/components.js";
import { renderContextBar, renderNav } from "../shell.js";
import { WORKFLOW, WORKSPACES, workspaceFor } from "../ia.js";
import { buildStylesheet, EDGE_STYLES, NODE_SHAPES, readTokens } from "../graph/style.js";
import { layeredPositions, presentColumns, toElements } from "../graph/layout.js";

const THEMES = [
  {
    id: "ledger", name: "Ledger", selected: true,
    summary: "Warm paper canvas, ink-navy chrome, a single teal interaction colour.",
    why: "Lowest glare for long reading sessions; teal sits outside the red–amber–violet risk scale, so interaction never reads as risk. Navy chrome frames dense content without competing with it.",
  },
  {
    id: "slate", name: "Slate",
    summary: "Cool grey canvas, graphite chrome, cobalt interaction colour.",
    why: "Familiar and crisp, but cobalt links and selection sit close to the violet ‘novel pattern’ hue, and the cool canvas reads generic over long sessions.",
  },
  {
    id: "nocturne", name: "Nocturne",
    summary: "Dark operations-room mode with luminous semantics.",
    why: "Strong for wall displays and graph exploration; weaker for reading evidence text and printing. Kept as an optional mode, not the default.",
  },
];

const params = new URLSearchParams(location.search);
const ctx = { theme: params.get("theme") || "ledger", viewed: params.has("day") ? Number(params.get("day")) : null };
let cy = null;

function setTheme(id) {
  ctx.theme = id;
  document.documentElement.dataset.theme = id;
  document.querySelectorAll("[data-theme-btn]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.themeBtn === id)));
  document.querySelectorAll(".ds-dir").forEach((d) => d.setAttribute("aria-current", String(d.dataset.dir === id)));
  renderSwatches();
  if (cy) cy.style(buildStylesheet(readTokens()));
}

async function loadData(viewed) {
  const out = { error: null };
  try {
    out.state = await endpoints.state();
  } catch (err) {
    out.error = err;
    return out;
  }
  const horizon = out.state.current_day;
  out.viewed = Math.max(0, Math.min(viewed ?? horizon, horizon));
  // GET /api/day/{d} is a pure read for d ≤ horizon (stored snapshot, no replay).
  out.day = out.viewed === horizon ? out.state : await endpoints.day(out.viewed);
  const insights = [...(out.day.insights || [])].sort(byPriority);
  out.insights = insights;
  out.top = insights.find((i) => i.status !== "none") || insights[0] || null;
  out.history = out.top?.hypothesis_id ? await endpoints.hypothesisHistory(out.top.hypothesis_id, out.viewed).catch(() => null) : null;
  out.datasets = await endpoints.datasets().catch(() => null);
  return out;
}

/* ── Sections ─────────────────────────────────────────────────────────── */

function sectionHead(num, title, intro) {
  return html`<div class="ds-section__head"><div class="ds-section__num">${num}</div><div class="ds-section__intro"><h2 class="t-h2">${title}</h2><p>${intro}</p></div></div>`;
}

function directionsSection(d) {
  const top = d.top;
  return html`<section class="ds-section" id="directions">
    ${sectionHead("01", "Colour direction", "Three directions were explored against the same real hypothesis. All share one semantic token contract, so the choice is reversible. Ledger is selected.")}
    <div class="ds-directions">
      ${THEMES.map((t) => html`
        <article class="ds-dir" data-theme="${t.id}" data-dir="${t.id}" aria-current="${String(t.id === ctx.theme)}">
          <div class="ds-dir__frame">
            <div class="ds-dir__rail">${raw(icon("overview"))}<span class="on">${raw(icon("inbox"))}</span>${raw(icon("graph"))}${raw(icon("temporal"))}</div>
            <div class="ds-dir__body">
              <div class="row gap-4"><span class="t-overline">Risk Inbox</span><span class="t-meta">${dayLabel(d.viewed, d.day?.ts_label)}</span></div>
              ${top ? html`<div class="ds-dir__card">
                  <div class="row gap-4">${statusBadge(top.status)}<span class="t-meta t-num">${score(top.confidence)}</span></div>
                  <div class="t-title">${top.risk}</div>
                  ${meter(top.confidence, { status: top.status, thresholds: d.history?.thresholds || {} })}
                </div>` : emptyState({ title: "No hypotheses on this day" })}
              <div class="row gap-3"><button class="btn btn--primary btn--sm">Investigate</button><button class="btn btn--secondary btn--sm">Review</button></div>
            </div>
          </div>
          <div class="ds-dir__meta">
            <div class="ds-dir__verdict"><span class="t-title">${t.name}</span>${t.selected ? html`<span class="chip" style="background:var(--accent-soft);color:var(--accent-text)">Selected</span>` : ""}</div>
            <div class="ds-dir__swatches">${["--canvas", "--surface", "--chrome", "--accent", "--risk-emerging", "--risk-ambiguous", "--risk-novel", "--risk-normal"].map((v) => html`<span style="background:var(${v})" title="${v}"></span>`)}</div>
            <p><strong>${t.summary}</strong> ${t.why}</p>
          </div>
        </article>`)}
    </div>
  </section>`;
}

const NEUTRALS = [
  ["--canvas", "Canvas"], ["--surface", "Surface"], ["--surface-sunken", "Sunken"], ["--border", "Border"],
  ["--text", "Text"], ["--text-2", "Text secondary"], ["--text-3", "Text tertiary"], ["--chrome", "Chrome"], ["--accent", "Accent"],
];
const SEMANTIC = [
  ["emerging", "Emerging"], ["ambiguous", "Ambiguous"], ["novel", "Novel pattern"], ["suppressed", "Not raised"], ["normal", "Normal"],
];

function renderSwatches() {
  const host = $("#swatches");
  if (!host) return;
  const t = readTokens();
  const aa = (fg, bg) => {
    const r = contrast(t(fg), t(bg));
    const g = wcagGrade(r);
    return html`<span class="ds-aa">${r ? r.toFixed(2) : "–"}:1 <b class="${g === "Fail" ? "fail" : ""}">${g}</b></span>`;
  };
  mount(host, html`
    <h3 class="t-overline" style="margin-bottom:var(--sp-5)">Neutrals &amp; interaction</h3>
    <div class="ds-swatches">${NEUTRALS.map(([v, name]) => html`
      <div class="ds-swatch"><div class="ds-swatch__chip" style="background:var(${v});color:${v.startsWith("--text") || v === "--border" ? "var(--surface)" : "var(--text)"}"></div>
      <div class="ds-swatch__meta"><span class="t-strong">${name}</span><code>${v} ${t(v)}</code>
      ${v.startsWith("--text") || v === "--accent" ? html`<span>on canvas ${aa(v, "--canvas")}</span>` : ""}</div></div>`)}</div>
    <h3 class="t-overline" style="margin:var(--sp-8) 0 var(--sp-5)">Semantic risk scale — reserved for machine status, never decoration</h3>
    <div class="ds-swatches">${SEMANTIC.map(([k, name]) => html`
      <div class="ds-swatch"><div class="ds-swatch__chip" style="background:var(--risk-${k}-bg);color:var(--risk-${k}-text)">${name}</div>
      <div class="ds-swatch__meta"><code>--risk-${k} ${t(`--risk-${k}`)}</code>
      <span>label on tint ${aa(`--risk-${k}-text`, `--risk-${k}-bg`)}</span>
      <span>mark on surface ${aa(`--risk-${k}`, "--surface")}</span></div></div>`)}</div>`);
}

function colourSection() {
  return html`<section class="ds-section" id="colour">
    ${sectionHead("02", "Colour tokens", "Contrast is computed live from the active theme's tokens (WCAG 2.x). Body text needs 4.5:1; graphical marks need 3:1. Status is always paired with a shape glyph so it never depends on colour alone.")}
    <div id="swatches"></div>
  </section>`;
}

function typeSection(d) {
  const top = d.top;
  const rows = [
    ["Page title", "t-h1", "28 / 34 · 600", "Risk Inbox"],
    ["Section", "t-h2", "22 / 28 · 600", top?.risk || "Section title"],
    ["Panel", "t-h3", "18 / 24 · 600", "Evidence and counter-evidence"],
    ["Figure", "t-figure", "32 / 36 · 500", top ? score(top.confidence) : "0.00"],
    ["Lead", "t-lead", "16 / 24 · 400", top?.why_it_matters || "Why it matters"],
    ["Body", "t-body", "14 / 20 · 400", top?.suggested_next_step || "Suggested next step"],
    ["Dense (tables)", "t-dense", "13 / 18 · 400", top?.detection_window || "Detection window"],
    ["Meta", "t-meta", "12 / 16 · 400", `${dayLabel(d.viewed, d.day?.ts_label)} · ${d.state?.dataset_name || ""}`],
    ["Overline", "t-overline", "11 / 16 · 600 · caps", "Confidence breakdown"],
    ["Mono (ids)", "t-mono", "IBM Plex Mono", top?.id || "INS-D47-CLU-SVC-CARD-GW"],
  ];
  return html`<section class="ds-section" id="type">
    ${sectionHead("03", "Typography", "IBM Plex Sans and Plex Mono, self-hosted (works offline). Numbers use tabular figures so columns of scores align. Samples are live text from the selected hypothesis.")}
    <div class="panel"><div class="panel__body">${rows.map(([role, cls, spec, sample]) => html`
      <div class="ds-type"><span class="t-meta t-strong" style="color:var(--text-2)">${role}</span><span class="t-meta t-mono">${spec}</span><span class="${cls} truncate">${sample}</span></div>`)}</div></div>
    <div class="row gap-8 wrap" style="margin-top:var(--sp-8)">
      <div class="stack gap-4"><span class="t-overline">Spacing · 4px grid</span>
        <div class="ds-space">${[2, 4, 6, 8, 12, 16, 20, 24, 32, 40, 48].map((s) => html`<div><i style="width:${s}px;height:${s}px"></i>${s}</div>`)}</div></div>
      <div class="stack gap-4"><span class="t-overline">Radius</span>
        <div class="ds-space">${[3, 4, 6, 8].map((r) => html`<div><i style="width:40px;height:28px;border-radius:${r}px"></i>${r}</div>`)}</div></div>
      <div class="stack gap-4"><span class="t-overline">Elevation</span>
        <div class="ds-space">${[1, 2, 3].map((e) => html`<div><i style="width:56px;height:36px;background:var(--surface);border-color:var(--border);box-shadow:var(--shadow-${e});border-radius:6px"></i>${e}</div>`)}</div></div>
    </div>
  </section>`;
}

function controlsSection(d) {
  const counts = {};
  (d.insights || []).forEach((i) => { counts[i.status] = (counts[i.status] || 0) + 1; });
  const top = d.top;
  return html`<section class="ds-section" id="controls">
    ${sectionHead("04", "Controls & status", "One primary action per view. Machine status (filled, coloured, with glyph) is visually distinct from human review state (outlined, neutral), so a reviewer’s decision is never mistaken for the detector’s output.")}
    <div class="ws-grid">
      <div class="span-6">${panel({ title: "Actions", body: html`<div class="stack gap-6">
        <div class="row gap-4 wrap">
          <button class="btn btn--primary">${raw(icon("investigate"))}Open investigation</button>
          <button class="btn btn--secondary">${raw(icon("check"))}Record decision</button>
          <button class="btn btn--ghost">${raw(icon("ask"))}Ask about this</button>
          <button class="btn btn--danger">Escalate</button>
          <button class="btn btn--secondary btn--icon" aria-label="Filter">${raw(icon("filter"))}</button>
        </div>
        <div class="row gap-4 wrap">
          <button class="btn btn--primary btn--sm">Small primary</button><button class="btn btn--secondary btn--sm">Small</button>
          <button class="btn btn--secondary btn--sm" disabled>Disabled</button>
        </div>
        <div class="row gap-5 wrap">
          <div class="input-group" style="width:260px">${raw(icon("search"))}<input class="input" placeholder="Search records, entities…" aria-label="Search" /></div>
          <div class="segmented" role="group" aria-label="Status filter"><button aria-pressed="true">All</button><button aria-pressed="false">Emerging</button><button aria-pressed="false">Ambiguous</button></div>
        </div>
        <div class="tabs" role="tablist">
          ${["emerging", "ambiguous", "unknown_pattern", "none"].map((s, i) => html`<button role="tab" aria-selected="${String(i === 0)}">${STATUS[s].label}<span class="count">${counts[s] || 0}</span></button>`)}
        </div>
        <p class="t-meta">Tab counts are the real status counts for ${dayLabel(d.viewed)}.</p>
      </div>` })}</div>
      <div class="span-6">${panel({ title: "Status vocabulary", subtitle: "Exactly the backend enums", body: html`<div class="stack gap-6">
        <div class="row gap-4 wrap">${Object.keys(STATUS).map((s) => statusBadge(s))}</div>
        <div class="row gap-4 wrap">
          ${reviewBadge("pending")}${reviewBadge("monitoring")}${reviewBadge("escalated", { basis: "carried_forward" })}${reviewBadge("not_faulty", { retrospective: true })}
        </div>
        <p class="t-meta">Review states follow the two-clock model: <em>Carried forward</em> from an earlier assessment of the same hypothesis, <em>Retrospective</em> when decided on a later replay day than the assessment.</p>
        <div class="row gap-3 wrap">${(top?.entities || []).slice(0, 6).map((e) => chip(e, { mono: true }))}</div>
        <p class="t-meta">Entity chips: live entities of ${top ? top.id : "the top hypothesis"}.</p>
      </div>` })}</div>
    </div>
  </section>`;
}

function dataSection(d) {
  const top = d.top;
  const point = d.history?.points?.at(-1);
  const exposed = d.day?.objectives_exposed || [];
  const emerging = (d.insights || []).filter((i) => i.status === "emerging").length;
  const ev = (top?.timeline || []).slice(-6).reverse().map((t) => ({ id: t.record_id, day: t.day, text: t.summary, type: t.type, severity: t.severity }));
  return html`<section class="ds-section" id="data">
    ${sectionHead("05", "Data display", "KPIs, the score explanation and evidence, rendered from the selected hypothesis. Confidence thresholds come from the API (thresholds.yaml), and contributions are weight × feature value exactly as the engine computes them.")}
    <div class="panel" style="margin-bottom:var(--sp-6)"><div class="kpi-row">
      ${kpi({ label: "Records ingested", value: int(d.state?.total_records), note: `${int(d.day?.records_received_today)} received on ${dayLabel(d.viewed)}`, iconName: "data" })}
      ${kpi({ label: "Emerging", value: emerging, note: `${(d.insights || []).length} hypotheses assessed`, tone: emerging ? "emerging" : "" })}
      ${kpi({ label: "Objectives exposed", value: exposed.length, note: exposed.slice(0, 3).join(" · ") || "None" })}
      ${kpi({ label: "Processed", value: d.state?.current_day ?? 0, unit: `/ ${d.state?.max_day ?? 0} days`, note: d.state?.dataset_name || "" })}
    </div></div>
    ${top ? html`<div class="ws-grid">
      <div class="span-7">${panel({
        title: top.risk,
        subtitle: html`${top.hypothesis_id || top.id} · ${dayLabel(top.day, d.day?.ts_label)}`,
        actions: html`${statusBadge(top.status)}${reviewBadge(top.review_status, { retrospective: top.review_retrospective, basis: top.review_basis })}`,
        body: html`<div class="stack gap-8">
          <div class="stack gap-3"><div class="row"><span class="t-overline grow">Confidence</span><span class="t-figure t-num">${score(top.confidence)}</span>
            ${d.history?.confidence_change !== null && d.history?.confidence_change !== undefined ? html`<span class="t-meta t-num" style="margin-left:var(--sp-4)">${signed(d.history.confidence_change)} vs previous</span>` : ""}</div>
            ${meter(top.confidence, { status: top.status, thresholds: d.history?.thresholds || {} })}</div>
          ${point ? html`<div class="stack gap-4"><span class="t-overline">Why this score</span>${contributions(point.contributions, point.penalties, point.confidence)}</div>` : ""}
          ${top.why_it_matters ? html`<div class="banner banner--info">${raw(icon("info"))}<div>${top.why_it_matters}</div></div>` : ""}
        </div>`,
      })}</div>
      <div class="span-5">${panel({
        title: "Latest evidence", subtitle: `${top.evidence_count} records support this hypothesis`, flush: true,
        body: ev.length ? html`<ul style="padding:0 var(--sp-6)">${ev.map(evidenceItem)}</ul>` : emptyState({ title: "No timeline events" }),
        footer: d.history ? `First seen ${dayLabel(d.history.first_seen_day)} · present on ${d.history.days_present} days · ${d.history.episodes.length} episode(s)` : "",
      })}</div>
    </div>` : emptyState({ title: "No hypothesis on this day", body: "Advance the replay or choose another day." })}
  </section>`;
}

function tableSection(d) {
  const rows = d.insights || [];
  return html`<section class="ds-section" id="table">
    ${sectionHead("06", "Tables & states", "Dense, scannable rows: numbers right-aligned in tabular figures, identifiers in mono, sticky headers. Every data region has designed loading, empty and error states.")}
    ${panel({ title: `Hypotheses assessed on ${dayLabel(d.viewed, d.day?.ts_label)}`, subtitle: "Live: GET /api/day/{d}", flush: true, body: rows.length ? html`
      <div class="table-wrap" style="max-height:360px"><table class="table"><thead><tr><th>Status</th><th>Hypothesis</th><th class="num">Confidence</th><th class="num">Evidence</th><th>Review</th><th>Id</th></tr></thead>
      <tbody>${rows.map((i, n) => html`<tr ${n === 0 ? raw('aria-selected="true"') : ""}><td>${statusBadge(i.status)}</td><td class="truncate" style="max-width:420px">${i.risk}</td><td class="num">${score(i.confidence)}</td><td class="num">${int(i.evidence_count)}</td><td>${reviewBadge(i.review_status, { retrospective: i.review_retrospective, basis: i.review_basis })}</td><td class="t-mono t-3">${i.id}</td></tr>`)}</tbody></table></div>`
      : emptyState({ title: "No hypotheses on this day" }) })}
    <div class="ws-grid" style="margin-top:var(--sp-6)">
      <div class="span-4">${panel({ title: "Loading", body: skeletonRows(5) })}</div>
      <div class="span-4">${panel({ title: "Empty", body: emptyState({ title: "No records match", body: "Nothing was received for this entity up to the viewed day.", iconName: "search" }) })}</div>
      <div class="span-4">${panel({ title: "Error", body: errorState({ title: "Dataset could not be loaded", body: "corrupt.json: JSONDecodeError. The active dataset was left unchanged.", retry: true }) })}</div>
    </div>
    ${d.datasets ? html`<div style="margin-top:var(--sp-6)">${panel({ title: "Datasets", subtitle: "Live: GET /api/datasets (discovered, not hardcoded)", flush: true, body: html`
      <table class="table table--dense"><thead><tr><th>Dataset</th><th>Kind</th><th class="num">Files</th><th class="num">Size</th><th>Labels</th><th>Status</th></tr></thead>
      <tbody>${d.datasets.datasets.map((x) => html`<tr ${x.active ? raw('aria-selected="true"') : ""}><td class="t-mono">${x.id}</td><td>${x.kind.replace("_", " ")}</td><td class="num">${x.file_count}</td><td class="num">${bytes(x.size_bytes)}</td><td class="t-3">${x.evaluation_labels_available ? "Held out" : "–"}</td><td>${x.active ? html`<span class="chip" style="background:var(--accent-soft);color:var(--accent-text)">Active</span>` : x.compatible ? "Available" : x.issues.join(" ")}</td></tr>`)}</tbody></table>` })}</div>` : ""}
  </section>`;
}

const SHAPE_SVG = {
  "round-rectangle": '<rect x="1.5" y="1.5" width="13" height="13" rx="3"/>',
  ellipse: '<circle cx="8" cy="8" r="6.5"/>',
  "round-diamond": '<path d="M8 1.2 14.8 8 8 14.8 1.2 8z" stroke-linejoin="round"/>',
  "round-hexagon": '<path d="M4.5 2h7L15 8l-3.5 6h-7L1 8z" stroke-linejoin="round"/>',
  "round-tag": '<path d="M1.5 3h9L14.5 8l-4 5h-9z" stroke-linejoin="round"/>',
  "round-triangle": '<path d="M8 1.8 14.6 14H1.4z" stroke-linejoin="round"/>',
  rectangle: '<rect x="1.5" y="1.5" width="13" height="13"/>',
};
const shapeIcon = (s) => raw(`<svg width="16" height="16" viewBox="0 0 16 16" fill="var(--graph-node)" stroke="var(--graph-node-border)" stroke-width="1.5" aria-hidden="true">${SHAPE_SVG[s] || SHAPE_SVG.ellipse}</svg>`);

function graphSection(d) {
  const shapes = Object.entries(NODE_SHAPES).filter(([k]) => NODE_TYPES[k]);
  const nodes = d.day?.abstract_map?.nodes || [];
  const edges = d.day?.abstract_map?.edges || [];
  const prov = {};
  edges.forEach((e) => { prov[e.provenance] = (prov[e.provenance] || 0) + 1; });
  return html`<section class="ds-section" id="graph">
    ${sectionHead("07", "Knowledge graph styling", "Foundation for the Cytoscape.js workspace: shape encodes entity type, a coloured halo encodes alert status, line style encodes provenance. The layered layout is deterministic, so entities keep their place as days advance. Click a node to focus its neighbourhood.")}
    <div class="ds-graph" role="img" aria-label="Knowledge graph as of ${dayLabel(d.viewed)}: ${nodes.length} entities, ${edges.length} relationships">
      <div class="ds-graph__layers t-overline" style="grid-template-columns:repeat(${presentColumns(nodes).length || 1},1fr)">${presentColumns(nodes).map((c) => html`<span>${c.label}</span>`)}</div>
      <div class="ds-graph__cy" id="cy"></div>
    </div>
    <div class="row gap-4 t-meta" style="margin-top:var(--sp-4)"><span id="cy-selection">${nodes.length} entities · ${edges.length} relationships as of ${dayLabel(d.viewed)} · ${Object.entries(prov).map(([k, v]) => `${v} ${k}`).join(" · ")}</span></div>
    <div class="ds-graph__legend">
      <div class="stack gap-4"><span class="t-overline">Entity type</span><div class="legend">${shapes.map(([k, s]) => html`<span class="legend__item">${shapeIcon(s)}${NODE_TYPES[k].label}</span>`)}</div></div>
      <div class="stack gap-4"><span class="t-overline">Alert status (halo)</span><div class="legend">${["emerging", "ambiguous", "unknown_pattern"].map((s) => html`<span class="legend__item"><span class="dot" style="background:var(--risk-${statusMeta(s).tone});box-shadow:0 0 0 3px var(--risk-${statusMeta(s).tone}-bg)"></span>${statusMeta(s).label}</span>`)}</div></div>
      <div class="stack gap-4"><span class="t-overline">Relationship provenance</span><div class="legend">${Object.entries(EDGE_STYLES).map(([k, s]) => html`<span class="legend__item" title="${PROVENANCE[k].hint}"><span class="ds-legend-line" style="border-top-style:${s.style};border-color:var(${s.token})"></span>${PROVENANCE[k].label}</span>`)}</div></div>
    </div>
  </section>`;
}

function iaSection() {
  return html`<section class="ds-section" id="ia">
    ${sectionHead("08", "Information architecture & layout", "The analyst workflow maps onto eight workspaces, each bound to endpoints that exist and are tested. The global context bar separates the processing horizon (how far the engine has run) from the viewed day (what the analyst is looking at). Historical views never re-run the replay.")}
    <div class="ds-flow">${WORKFLOW.map((s, i) => html`<div><div class="ds-flow__step"><b>${i + 1}</b><span class="t-title">${s}</span></div>
      <div class="stack gap-2">${workspaceFor(s).map((w) => html`<span class="t-meta">${w.label}</span>`)}</div></div>`)}</div>
    <div class="ds-ws" style="margin-top:var(--sp-6)">${WORKSPACES.map((w) => html`<article class="panel">
      <header>${raw(icon(w.icon))}<span class="t-title">${w.label}</span><span class="t-meta" style="margin-left:auto">${w.group}</span></header>
      <p class="t-dense t-2">${w.purpose}</p><ul>${w.endpoints.map((e) => html`<li>${e}</li>`)}</ul></article>`)}</div>
    <div class="ds-wire" style="margin-top:var(--sp-6)">
      <div class="stack gap-4"><span class="t-overline">Template · master / detail / inspector (Inbox, Investigation)</span>
        <div class="ds-wire__frame" style="grid-template-columns:3fr 5fr 3fr"><div><b>List</b>Prioritised hypotheses, filters</div><div><b>Detail</b>Evidence, contributions, history</div><div><b>Inspector</b>Entity / record context, decision</div></div></div>
      <div class="stack gap-4"><span class="t-overline">Template · canvas + floating inspector (Knowledge Graph)</span>
        <div class="ds-wire__frame" style="grid-template-columns:8fr 3fr"><div><b>Canvas</b>Semantic zoom L0–L5, toolbar overlay, timeline sync</div><div><b>Inspector</b>Entity detail, paths, provenance</div></div></div>
    </div>
    <p class="t-meta" style="margin-top:var(--sp-5)">Breakpoints: below 1440 the navigation collapses to a 60px rail and list/inspector narrow to 320/300; above 1880 they widen to 420/380. Content max width 1680.</p>
  </section>`;
}

/* ── Page ─────────────────────────────────────────────────────────────── */

function renderPage(d) {
  mount($("#nav"), renderNav({ active: "", counts: { inbox: (d.insights || []).filter((i) => i.status === "emerging").length }, footer: html`<a class="nav__item" href="#" aria-current="page">${raw(icon("layers"))}<span class="nav__label">Design system</span></a>` }));
  mount($("#contextbar"), renderContextBar({
    dataset: d.state?.dataset_name, horizon: d.state?.current_day, maxDay: d.state?.max_day, viewed: d.viewed,
    tsLabel: d.day?.ts_label, totalRecords: d.state?.total_records,
    extra: html`<div class="segmented" role="group" aria-label="Colour direction">${THEMES.map((t) => html`<button data-theme-btn="${t.id}" aria-pressed="${String(t.id === ctx.theme)}">${t.name}</button>`)}</div>`,
  }));
  mount($("#page"), html`
    <header class="page-header">
      <div class="page-header__titles">
        <div class="breadcrumb"><span>Foundations</span>${raw(icon("chevron"))}<span>Stage 2</span></div>
        <h1 class="t-h1">Design system</h1>
        <p class="t-lead">Visual language, components and layout foundations for Risk Radar, rendered with live data from ${d.state?.dataset_name || "the active dataset"}.</p>
      </div>
    </header>
    <nav class="ds-anchor-nav" aria-label="Sections" style="margin:-8px 0 var(--sp-10)">
      ${[["directions", "Direction"], ["colour", "Colour"], ["type", "Typography"], ["controls", "Controls"], ["data", "Data display"], ["table", "Tables & states"], ["graph", "Graph"], ["ia", "IA & layout"]].map(([id, l]) => html`<a href="#${id}">${l}</a>`)}
    </nav>
    ${directionsSection(d)}${colourSection()}${typeSection(d)}${controlsSection(d)}${dataSection(d)}${tableSection(d)}${graphSection(d)}${iaSection()}`);
  renderSwatches();
  initGraph(d);
}

function initGraph(d) {
  const el = $("#cy");
  if (!el || !window.cytoscape) return;
  const nodes = d.day?.abstract_map?.nodes || [];
  const w = el.clientWidth || 1000;
  const cols = Math.max(1, presentColumns(nodes).length);
  // padX = half a column → node columns sit exactly under the column headers; 1:1 pixel mapping (no fit)
  const pos = layeredPositions(nodes, { width: w, height: el.clientHeight || 640, padX: w / (2 * cols), padY: 64 });
  if (cy) cy.destroy();
  cy = window.cytoscape({
    container: el,
    elements: toElements(d.day?.abstract_map),
    style: buildStylesheet(readTokens()),
    layout: { name: "preset", positions: (n) => pos[n.id()], fit: false },
    zoom: 1, pan: { x: 0, y: 0 },
    minZoom: 0.3, maxZoom: 3, wheelSensitivity: 0.25, boxSelectionEnabled: false, autoungrabify: true,
  });
  const info = $("#cy-selection");
  const base = info.textContent;
  cy.on("tap", "node", (e) => {
    const n = e.target;
    const hood = n.closedNeighborhood();
    cy.elements().addClass("faded");
    hood.removeClass("faded");
    hood.edges().addClass("highlight");
    const dt = n.data();
    info.textContent = `${dt.label} · ${NODE_TYPES[dt.node_type]?.label || dt.node_type} · first seen Day ${dt.first_seen_day} · ${dt.error_count} linked signals · ${n.connectedEdges().length} relationships`;
  });
  cy.on("tap", (e) => {
    if (e.target === cy) { cy.elements().removeClass("faded highlight"); info.textContent = base; }
  });
}

async function start(viewed) {
  mount($("#page"), skeletonRows(8));
  const d = await loadData(viewed);
  if (d.error) {
    mount($("#page"), errorState({ title: "Risk Radar service unavailable", body: d.error instanceof ApiError ? d.error.message : String(d.error), retry: true }));
    return;
  }
  ctx.viewed = d.viewed;
  renderPage(d);
}

document.addEventListener("click", (e) => {
  const t = e.target.closest("[data-theme-btn],[data-action]");
  if (!t) return;
  if (t.dataset.themeBtn) return setTheme(t.dataset.themeBtn);
  if (t.dataset.action === "retry") return start(ctx.viewed);
  if (t.dataset.action === "day-prev" || t.dataset.action === "day-next") {
    const next = ctx.viewed + (t.dataset.action === "day-next" ? 1 : -1);
    const url = new URL(location.href);
    url.searchParams.set("day", next);
    history.replaceState(null, "", url);
    start(next);
  }
});

document.documentElement.dataset.theme = ctx.theme;
window.addEventListener("DOMContentLoaded", () => start(ctx.viewed));
