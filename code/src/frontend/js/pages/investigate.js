// Investigation workspace: one hypothesis as assessed on the viewed day.
// Assessment · Evidence · Trajectory · Graph · Ask, with the review decision and exposure in the inspector.
import { actions, endpoints } from "../api.js";
import { loadHistory } from "../store.js";
import { createGraphView } from "../graph/view.js";
import { barChart, lineChart, statusColor } from "../ui/charts.js";
import { $, $$, html, mount, raw } from "../ui/dom.js";
import { icon } from "../ui/icons.js";
import { byPriority, featureLabel, REVIEW, reviewLabel, score, signed, statusMeta } from "../ui/format.js";
import { chip, emptyState, errorState, meter, panel, reviewBadge, severityBars, skeletonRows, statusBadge } from "../ui/components.js";
import { confirmDialog, toast } from "../ui/overlay.js";
import { entityIndex, entityName, notStarted, pluralize } from "./common.js";
import { assistantAnswer, openRecord } from "./shared.js";

const TABS = [["assessment", "Assessment"], ["evidence", "Evidence"], ["trajectory", "Trajectory"], ["graph", "Graph"], ["ask", "Ask"]];
const DECISIONS = [
  ["escalated", "Escalate", "Raise to risk owner now"],
  ["accepted", "Accept", "Valid emerging risk, owned"],
  ["monitoring", "Monitor", "Plausible; watch for more signal"],
  ["resolved", "Resolved", "Addressed; no further action"],
  ["not_faulty", "Not faulty", "Signals explained, no fault"],
  ["dismissed", "Dismiss", "Noise or false positive"],
];
const PROMPTS = ["Why is this risk emerging?", "What evidence contradicts this hypothesis?", "What should I check next?"];
let st = null;

function tabButton([id, label], count) {
  return html`<button role="tab" data-tab="${id}" aria-selected="${String(st.tab === id)}" id="tab-${id}" aria-controls="tabpanel">${label}${count !== undefined ? html`<span class="count">${count}</span>` : ""}</button>`;
}

function weightsTable(point, weights) {
  const rows = Object.keys(point.contributions || {});
  return html`<table class="table table--dense"><thead><tr><th>Feature</th><th class="num">Weight</th><th class="num">Signal</th><th class="num">Contribution</th></tr></thead><tbody>
    ${rows.map((k) => html`<tr><td>${featureLabel(k)}</td><td class="num">${score(weights?.[k])}</td><td class="num">${score(point.confidence_breakdown?.[k])}</td><td class="num">${score(point.contributions[k])}</td></tr>`)}
    ${Object.entries(point.penalties || {}).filter(([, v]) => Number(v) > 0).map(([k, v]) => html`<tr><td>${featureLabel(k)} <span class="t-3">penalty</span></td><td class="num">–</td><td class="num">–</td><td class="num neg">−${score(v)}</td></tr>`)}
  </tbody></table>`;
}

function assessmentTab(ins, h, pt) {
  const prev = h?.points?.[h.points.findIndex((p) => p.insight_id === ins.id) - 1];
  const delta = prev && prev.day === ins.day - 1 ? ins.confidence - prev.confidence : null;
  return html`<div class="stack gap-6">
    <section class="panel score-panel">
      <div class="score-panel__main">
        <span class="t-overline">Confidence</span>
        <div class="row gap-4"><span class="t-figure t-num">${score(ins.confidence)}</span>${delta !== null ? html`<span class="delta ${delta >= 0 ? "delta--up" : "delta--down"}">${signed(delta)} vs Day ${prev.day}</span>` : ""}</div>
        ${h ? meter(ins.confidence, { status: ins.status, thresholds: h.thresholds }) : skeletonRows(1)}
        <p class="t-meta">${ins.detection_window}</p>
      </div>
      <div class="score-panel__why">
        <div class="row mb-3"><span class="t-overline">Why this score</span><span class="t-meta ml-auto">${pt?.score_model === "weighted" ? "Weighted feature model" : pt?.score_model || ""}</span></div>
        ${pt ? weightsTable(pt, h.weights) : skeletonRows(5)}
      </div>
    </section>
    <div class="ws-cols-2">
      ${panel({ title: "Why it matters", body: html`<p class="t-body">${ins.why_it_matters}</p>${ins.suggested_next_step ? html`<div class="callout mt-5"><span class="t-overline">Suggested next step</span><p class="t-dense mt-2">${ins.suggested_next_step}</p></div>` : ""}` })}
      ${panel({ title: "Engine narrative", subtitle: ins.citation_verified ? "Every cited record verified against the evidence store" : "Some citations could not be verified", body: html`<p class="t-dense t-2 clamp" id="narrative">${ins.narrative}</p>${(ins.narrative || "").length > 360 ? html`<button class="btn btn--ghost btn--sm mt-3" data-expand="narrative">Show full narrative</button>` : ""}` })}
    </div>
    ${panel({
      title: "Challenge the hypothesis",
      subtitle: "What argues against it, and what is still unknown",
      body: html`<div class="ws-cols-2">
        <div><h4 class="t-overline mb-3">Counter-evidence</h4>${(ins.counter_evidence || []).length ? html`<ul class="bullets">${ins.counter_evidence.map((c) => html`<li>${c}</li>`)}</ul>` : html`<p class="t-meta">No counter-evidence recorded.</p>`}</div>
        <div><h4 class="t-overline mb-3">Open questions</h4>${(ins.open_questions || []).length ? html`<ul class="bullets">${ins.open_questions.map((c) => html`<li>${c}</li>`)}</ul>` : html`<p class="t-meta">No open questions.</p>`}</div>
      </div>
      ${ins.why_not ? html`<div class="callout callout--muted mt-5"><span class="t-overline">Why not emerging</span><p class="t-dense mt-2">${ins.why_not}</p></div>` : ""}
      ${ins.trajectory_projection ? html`<div class="callout callout--muted mt-5"><span class="t-overline">Trajectory projection</span><p class="t-dense mt-2">${ins.trajectory_projection}</p></div>` : ""}`,
    })}
  </div>`;
}

function evidenceTab(ins, pt) {
  const added = new Set(pt?.evidence_added || []);
  const types = [...new Set((ins.timeline || []).map((t) => t.type))];
  const tl = [...(ins.timeline || [])].filter((t) => !st.evType || t.type === st.evType).sort((a, b) => b.day - a.day || b.severity - a.severity);
  const byDay = new Map();
  tl.forEach((t) => { if (!byDay.has(t.day)) byDay.set(t.day, []); byDay.get(t.day).push(t); });
  return html`<div class="stack gap-6">
    <div class="row gap-4 wrap">
      <div class="segmented" role="group" aria-label="Signal type"><button data-evtype="" aria-pressed="${String(!st.evType)}">All types</button>${types.map((t) => html`<button data-evtype="${t}" aria-pressed="${String(st.evType === t)}">${t.replace(/_/g, " ")}</button>`)}</div>
      <span class="t-meta ml-auto">${pluralize((ins.timeline || []).length, "timeline signal")} of ${pluralize(ins.evidence_count, "evidence record")} · ${added.size} new on Day ${ins.day}</span>
    </div>
    ${panel({ title: "Evidence timeline", subtitle: "Signals the engine cited, newest first. Select one to open the source record.", flush: true, body: tl.length ? html`<ol class="ev-timeline">${[...byDay.entries()].map(([d, items]) => html`<li class="ev-day"><div class="ev-day__label"><span class="t-title t-num">Day ${d}</span><span class="t-meta">${items[0].ts?.slice(0, 10) || ""}</span></div><ul>${items.map((t) => html`<li><button class="ev-row" data-record="${t.record_id}">
        <span class="ev-row__type">${chip(t.type)}</span><span class="ev-row__text"><span class="t-mono t-3">${t.record_id}${added.has(t.record_id) ? html` <span class="tag-new">new</span>` : ""}</span><span>${t.summary}</span></span>
        <span class="ev-row__sev">${severityBars(t.severity)}</span></button></li>`)}</ul></li>`)}</ol>` : emptyState({ title: "No signals of this type" }) })}
    ${panel({ title: `All cited evidence · ${ins.evidence_count}`, subtitle: "Complete evidence set for this assessment", body: html`<div class="row wrap gap-2">${(ins.evidence || []).map((id) => html`<button class="chip chip--mono chip--interactive${added.has(id) ? " chip--new" : ""}" data-record="${id}">${id}</button>`)}</div>` })}
  </div>`;
}

function trajectoryTab(ins, h) {
  if (!h) return skeletonRows(8);
  const pts = h.points;
  return html`<div class="stack gap-6">
    <section class="panel kpi-row kpi-row--5">
      ${[["First assessed", `Day ${h.first_seen_day}`], ["Days tracked", h.days_present], ["First emerging", h.first_emerging_day ? `Day ${h.first_emerging_day}` : "Not yet"], ["Peak", `${score(h.peak?.confidence)}`, h.peak ? `Day ${h.peak.day} · ${statusMeta(h.peak.status).label}` : ""], ["Episodes", (h.episodes || []).length, (h.episodes || []).map((e) => `${e.start_day}–${e.end_day}`).join(", ")]]
        .map(([l, v, n]) => html`<div class="kpi"><div class="kpi__label t-overline">${l}</div><div class="kpi__value kpi__value--sm">${v}</div>${n ? html`<div class="kpi__delta">${n}</div>` : ""}</div>`)}
    </section>
    ${panel({ title: "Confidence over time", subtitle: "Dots show the engine status that day; dashed lines are the configured thresholds. Click a day to open that assessment.", body: html`<div id="traj-chart" class="chart-host"></div>` })}
    <div class="ws-cols-2">
      ${panel({ title: "Evidence volume", subtitle: "Records in the assessment each day", body: html`<div id="traj-ev" class="chart-host"></div>` })}
      ${panel({ title: "Status changes", flush: true, body: (h.status_changes || []).length ? html`<ul class="changes">${h.status_changes.map((c) => html`<li><span class="t-num t-3">Day ${c.day}</span>${c.from ? statusBadge(c.from) : html`<span class="t-3">new</span>`}<span class="t-3">→</span>${statusBadge(c.to)}</li>`)}</ul>` : emptyState({ title: "No status changes" }) })}
    </div>
    ${panel({ title: "Day-by-day assessments", subtitle: h.identity_note, flush: true, body: html`<div class="table-wrap table-wrap--tall"><table class="table table--dense"><thead><tr><th>Day</th><th>Status</th><th class="num">Confidence</th><th class="num">Evidence</th><th class="num">Added</th><th class="num">Dropped</th><th>Review</th></tr></thead><tbody>
      ${[...pts].reverse().map((p) => html`<tr ${p.insight_id === ins.id ? raw('aria-selected="true"') : ""}><td class="t-num"><a href="${st.ctx.href("investigate", p.insight_id, { day: p.day })}">Day ${p.day}</a></td><td>${statusBadge(p.status)}</td><td class="num">${score(p.confidence)}</td><td class="num">${p.evidence_count}</td><td class="num">${(p.evidence_added || []).length ? `+${p.evidence_added.length}` : "–"}</td><td class="num">${(p.evidence_dropped || []).length ? `−${p.evidence_dropped.length}` : "–"}</td><td>${reviewBadge(p.review_status, { retrospective: p.review_retrospective, basis: p.review_basis })}</td></tr>`)}
    </tbody></table></div>` })}
  </div>`;
}

function mountTrajectoryCharts(root, ins, h) {
  const pts = h.points;
  const x = [Math.max(1, h.first_seen_day - 1), Math.max(ins.day, h.last_seen_day)];
  const byDay = new Map(pts.map((p) => [p.day, p]));
  st.charts.push(lineChart($("#traj-chart", root), {
    series: [{ id: "c", label: "Confidence", color: "var(--text-2)", points: pts.map((p) => ({ x: p.day, y: p.confidence, status: p.status })) }],
    x, y: [0, 1], height: 240,
    thresholds: [{ y: h.thresholds.emerging, label: `Emerging ≥ ${score(h.thresholds.emerging)}` }, { y: h.thresholds.ambiguous, label: `Ambiguous ≥ ${score(h.thresholds.ambiguous)}` }],
    bands: [{ from: h.thresholds.emerging, to: 1, color: "var(--risk-emerging-bg)", opacity: 0.6 }],
    dots: (p) => statusColor(p.status),
    marker: { x: ins.day, label: `Day ${ins.day}` },
    yFmt: (v) => v.toFixed(2),
    tip: (d) => { const p = byDay.get(d); return p && html`<b>Day ${d}</b> · ${statusMeta(p.status).label}<br>Confidence ${score(p.confidence)} · ${p.evidence_count} records`; },
    onClick: (d) => { const p = byDay.get(d); if (p) st.ctx.go("investigate", p.insight_id, { day: d }); },
  }));
  st.charts.push(barChart($("#traj-ev", root), {
    data: pts.map((p) => ({ x: p.day, values: { n: p.evidence_count } })),
    stacks: [{ key: "n", label: "Evidence records", color: "var(--accent)" }],
    x, height: 170, marker: { x: ins.day },
    tip: (d) => { const p = byDay.get(d); return p && html`<b>Day ${d}</b><br>${p.evidence_count} records · +${(p.evidence_added || []).length} / −${(p.evidence_dropped || []).length}`; },
  }));
}

function askTab(ins) {
  return html`<div class="stack gap-5">
    <form class="panel ask-form" id="ask-form"><div class="panel__body stack gap-4">
      <label class="field"><span class="field__label">Ask about this hypothesis</span><textarea class="input textarea" name="q" rows="3" placeholder="e.g. Which objectives are most exposed and why?"></textarea></label>
      <div class="row gap-3 wrap">${PROMPTS.map((p) => html`<button type="button" class="chip chip--interactive" data-prompt="${p}">${p}</button>`)}<button class="btn btn--primary ml-auto">${raw(icon("ask"))}Ask</button></div>
      <p class="t-meta">Answers are generated from records known by Day ${ins.day} and every citation is checked against the evidence store.</p>
    </div></form>
    <div id="ask-out"></div>
  </div>`;
}

function decisionPanel(ins) {
  const retro = st.ctx.horizon > ins.day;
  const reviewer = localStorage.getItem("rr-reviewer") || "";
  return html`<section class="insp-section">
    <div class="row mb-3"><h3 class="t-title">Your decision</h3><span class="ml-auto">${reviewBadge(ins.review_status, { retrospective: ins.review_retrospective, basis: ins.review_basis })}</span></div>
    ${ins.review_basis === "carried_forward" ? html`<p class="t-meta mb-3">Carried forward from an earlier assessment of this hypothesis (${ins.reviewed_insight_id}).</p>` : ""}
    <form id="review-form" class="stack gap-4">
      <fieldset class="decisions"><legend class="sr-only">Decision</legend>${DECISIONS.map(([v, l, d]) => html`<label class="decision"><input type="radio" name="decision" value="${v}" required ${ins.review_status === v ? raw("checked") : ""}><span class="decision__label">${l}</span><span class="decision__hint">${d}</span></label>`)}</fieldset>
      <label class="field"><span class="field__label">Rationale</span><textarea class="input textarea" name="rationale" rows="3" placeholder="What did you check? Why this decision?"></textarea></label>
      <label class="field"><span class="field__label">Reviewer</span><input class="input" name="reviewer" value="${reviewer}" placeholder="Your name or ID" autocomplete="name"></label>
      ${retro ? html`<div class="banner banner--warn">${raw(icon("clock"))}<span>Recorded on processing Day ${st.ctx.horizon} against the Day ${ins.day} assessment, so it is labelled <b>retrospective</b> and is not shown in views of days before ${st.ctx.horizon}.</span></div>` : ""}
      <button class="btn btn--primary">${raw(icon("check"))}Record decision</button>
      <p class="t-meta">Decisions never change scores or thresholds; they are written to the audit trail.</p>
    </form>
  </section>`;
}

function exposureSection(ins, idx) {
  const list = (ids, max = 12) => html`<div class="row wrap gap-2">${ids.slice(0, max).map((e) => html`<a class="chip chip--interactive" href="${st.ctx.href("graph", e)}" title="${e}">${entityName(idx, e)}</a>`)}${ids.length > max ? html`<span class="t-meta">+${ids.length - max}</span>` : ""}</div>`;
  return html`<section class="insp-section">
    <h3 class="t-title mb-4">Exposure</h3>
    <div class="stack gap-5">
      <div><div class="t-overline mb-2">Entities in the pattern · ${(ins.entities || []).length}</div>${list(ins.entities || [])}</div>
      <div><div class="t-overline mb-2">Objectives exposed · ${(ins.objectives_exposed || []).length}</div>${(ins.objectives_exposed || []).length ? list(ins.objectives_exposed) : html`<span class="t-meta">None</span>`}</div>
      <div><div class="t-overline mb-2">Blast radius · ${(ins.blast_radius || []).length}</div>${(ins.blast_radius || []).length ? list(ins.blast_radius, 10) : html`<span class="t-meta">None</span>`}</div>
    </div>
  </section>`;
}

async function journalSection(root, ins) {
  const host = $("#insp-journal", root);
  try {
    const { reviews } = await endpoints.reviews(st.ctx.horizon);
    const mine = reviews.filter((r) => r.hypothesis_id === ins.hypothesis_id);
    if (!host.isConnected) return;
    mount(host, html`<h3 class="t-title mb-3">Decision history</h3>${mine.length ? html`<ol class="journal">${mine.map((r) => html`<li class="journal__item">
      <div class="row gap-3"><b>${reviewLabel(r.decision)}</b>${r.retrospective ? html`<span class="review__tag">Retrospective</span>` : ""}<span class="t-meta ml-auto">${r.reviewer}</span></div>
      <div class="t-meta">Assessment Day ${r.assessment_day} · recorded on Day ${r.clock_day}${r.clock_day > st.ctx.viewed ? " · after the viewed day" : ""}</div>
      ${r.rationale ? html`<p class="t-dense mt-2">${r.rationale}</p>` : ""}
      <div class="t-meta mt-2">At review: ${statusMeta(r.status_at_review).label} · ${score(r.confidence_at_review)} · ${(r.evidence_at_review || []).length} records · <span class="t-mono">${r.evidence_fingerprint}</span></div>
    </li>`)}</ol>` : html`<p class="t-meta">No decisions recorded for this hypothesis yet.</p>`}`);
  } catch (err) {
    mount(host, errorState({ title: "Decision history unavailable", body: err.message }));
  }
}

function renderTab(root) {
  st.charts.forEach((c) => c.destroy());
  st.charts = [];
  st.graph?.destroy();
  st.graph = null;
  $$(".tabs [role=tab]", root).forEach((b) => b.setAttribute("aria-selected", String(b.dataset.tab === st.tab)));
  const panelEl = $("#tabpanel", root);
  const { ins, h, pt } = st;
  if (st.tab === "assessment") mount(panelEl, assessmentTab(ins, h, pt));
  else if (st.tab === "evidence") mount(panelEl, evidenceTab(ins, pt));
  else if (st.tab === "trajectory") { mount(panelEl, trajectoryTab(ins, h)); if (h) mountTrajectoryCharts(root, ins, h); }
  else if (st.tab === "ask") mount(panelEl, askTab(ins));
  else if (st.tab === "graph") {
    mount(panelEl, html`<div class="stack gap-4"><div class="row gap-4"><span class="t-meta">Pattern entities are outlined; blast radius and exposed objectives are tinted. Scroll to zoom: zoom in to see the evidence attached to each entity.</span><a class="btn btn--secondary btn--sm ml-auto" href="${st.ctx.href("graph", null, { focus: ins.id })}">${raw(icon("graph"))}Open in Knowledge Graph</a></div><div class="mini-graph" id="mini-graph"></div></div>`);
    st.graph = createGraphView($("#mini-graph", root), { map: st.ctx.payload.abstract_map, insights: [ins], viewed: st.ctx.viewed, minimal: true, onSelect: (s) => { if (s?.kind === "record") openRecord(s.data.record_id, st.ctx); else if (s?.kind === "node") st.ctx.go("graph", s.data.id); } });
    st.graph.focus(ins.entities || [], [...(ins.blast_radius || []), ...(ins.objectives_exposed || [])]);
  }
  const u = new URL(location.href);
  if (st.tab !== "assessment") history.replaceState(null, "", st.ctx.href("investigate", ins.id, { tab: st.tab }));
  else if (u.hash.includes("tab=")) history.replaceState(null, "", st.ctx.href("investigate", ins.id));
}

export default {
  async render(root, ctx) {
    if (!ctx.horizon) return mount(root, notStarted(ctx)) && null;
    const insights = [...(ctx.payload.insights || [])].sort(byPriority);
    const hyp = ctx.params.get("hyp");
    let ins = ctx.id ? insights.find((i) => i.id === ctx.id) : (hyp && insights.find((i) => i.hypothesis_id === hyp)) || insights.find((i) => i.status !== "none") || insights[0];
    if (ctx.id && !ins) {
      // Assessment ids are day-specific: open the day it belongs to (only if already processed).
      try {
        const other = await endpoints.insight(ctx.id);
        if (other.day <= ctx.horizon && other.day !== ctx.viewed) { ctx.go("investigate", other.id, { day: other.day }); return null; }
      } catch { /* fall through */ }
      mount(root, html`<div class="page">${emptyState({ title: "Assessment not found", body: `${ctx.id} does not exist as of Day ${ctx.viewed}.`, iconName: "investigate" })}</div>`);
      return null;
    }
    if (!ins) { mount(root, html`<div class="page">${emptyState({ title: "Nothing to investigate on this day", body: "No hypotheses were assessed. Step the replay forward or view a later day.", iconName: "investigate" })}</div>`); return null; }

    st = { ctx, ins, h: null, pt: null, tab: ctx.params.get("tab") || "assessment", evType: "", charts: [], graph: null };
    const raised = insights.filter((i) => i.status !== "none");
    const pos = raised.findIndex((i) => i.id === ins.id);
    const idx = entityIndex(ctx.payload);
    const prevI = pos > 0 ? raised[pos - 1] : null;
    const nextI = pos >= 0 && pos < raised.length - 1 ? raised[pos + 1] : null;

    mount(root, html`<div class="ws-investigate">
      <header class="inv-head">
        <nav class="breadcrumb" aria-label="Breadcrumb"><a href="${ctx.href("inbox", ins.id)}">Risk Inbox</a>${raw(icon("chevron"))}<span>Day ${ins.day} assessment</span></nav>
        <div class="inv-head__row">
          <div class="stack gap-3 grow">
            <h1 class="t-h1">${ins.risk}</h1>
            <div class="row gap-4 wrap">${statusBadge(ins.status)}${reviewBadge(ins.review_status, { retrospective: ins.review_retrospective, basis: ins.review_basis })}<span class="chip chip--mono" title="Hypothesis lineage id">${ins.hypothesis_id}</span>${ins.novelty ? chip("Novel structure") : ""}<span class="t-meta">${pluralize(ins.evidence_count, "evidence record")} · ${pluralize((ins.entities || []).length, "entity", "entities")} · ${ins.citation_verified ? "citations verified" : "citations unverified"}</span></div>
          </div>
          <div class="row gap-3">
            ${pos >= 0 ? html`<span class="t-meta t-num">${pos + 1} of ${raised.length}</span>` : ""}
            <a class="btn btn--secondary btn--icon" ${prevI ? raw(`href="${ctx.href("investigate", prevI.id)}"`) : raw('aria-disabled="true"')} aria-label="Previous hypothesis" title="Previous hypothesis">${raw(icon("prev"))}</a>
            <a class="btn btn--secondary btn--icon" ${nextI ? raw(`href="${ctx.href("investigate", nextI.id)}"`) : raw('aria-disabled="true"')} aria-label="Next hypothesis" title="Next hypothesis">${raw(icon("next"))}</a>
          </div>
        </div>
        <div class="tabs" role="tablist">${TABS.map((t) => tabButton(t, t[0] === "evidence" ? ins.evidence_count : undefined))}</div>
      </header>
      <div class="inv-body">
        <div class="inv-main" id="tabpanel" role="tabpanel"></div>
        <aside class="inv-inspector" aria-label="Decision and exposure">
          ${decisionPanel(ins)}
          ${exposureSection(ins, idx)}
          <section class="insp-section" id="insp-journal">${skeletonRows(3)}</section>
        </aside>
      </div>
    </div>`);
    renderTab(root);
    journalSection(root, ins);

    loadHistory(ins.hypothesis_id || ins.cluster_id, ins.day).then((h) => {
      if (st?.ins !== ins) return;
      st.h = h;
      st.pt = h.points.find((p) => p.insight_id === ins.id) || h.points[h.points.length - 1];
      if (["assessment", "trajectory", "evidence"].includes(st.tab)) renderTab(root);
    }).catch((err) => toast(`History unavailable: ${err.message}`, { tone: "error" }));

    const onClick = async (e) => {
      const t = e.target;
      const tab = t.closest("[data-tab]");
      if (tab) { st.tab = tab.dataset.tab; return renderTab(root); }
      const ev = t.closest("[data-evtype]");
      if (ev) { st.evType = ev.dataset.evtype; return renderTab(root); }
      const rec = t.closest("[data-record]");
      if (rec) return openRecord(rec.dataset.record, st.ctx);
      const exp = t.closest("[data-expand]");
      if (exp) { const el = document.getElementById(exp.dataset.expand); el.classList.toggle("clamp"); exp.textContent = el.classList.contains("clamp") ? "Show full narrative" : "Show less"; return; }
      const pr = t.closest("[data-prompt]");
      if (pr) { const f = $("#ask-form", root); f.q.value = pr.dataset.prompt; f.requestSubmit(); }
    };
    const onSubmit = async (e) => {
      e.preventDefault();
      const f = e.target;
      if (f.id === "ask-form") {
        const q = f.q.value.trim();
        if (!q) return f.q.focus();
        const out = $("#ask-out", root);
        mount(out, panel({ title: "Answer", body: skeletonRows(5) }));
        try { mount(out, panel({ title: "Answer", subtitle: `“${q}”`, body: assistantAnswer(await actions.explain({ insight_id: st.ins.id, question: q, day: st.ins.day })) })); }
        catch (err) { mount(out, errorState({ title: "No answer", body: err.message })); }
        return;
      }
      if (f.id === "review-form") {
        const fd = new FormData(f);
        const decision = fd.get("decision");
        const reviewer = String(fd.get("reviewer") || "").trim() || "risk_analyst";
        localStorage.setItem("rr-reviewer", reviewer);
        if (["dismissed", "not_faulty", "resolved"].includes(decision) && st.ins.status === "emerging") {
          const ok = await confirmDialog({ title: `Mark an emerging risk as “${REVIEW[decision]}”?`, body: html`<p>The engine still rates this hypothesis as <b>emerging</b> (${score(st.ins.confidence)}). Your decision is recorded and audited, but the score is not changed.</p>`, confirm: "Record decision" });
          if (!ok) return;
        }
        const btn = f.querySelector("button.btn--primary");
        btn.disabled = true;
        try {
          await actions.review(st.ins.id, { decision, reviewer, rationale: String(fd.get("rationale") || "").trim() });
          toast(`Recorded “${REVIEW[decision]}” for ${st.ins.hypothesis_id}.`, { tone: "success" });
          await st.ctx.reload();
        } catch (err) {
          toast(`Could not record decision: ${err.message}`, { tone: "error" });
          btn.disabled = false;
        }
      }
    };
    root.addEventListener("click", onClick);
    root.addEventListener("submit", onSubmit);
    return () => { st?.charts.forEach((c) => c.destroy()); st?.graph?.destroy(); st = null; };
  },
};

