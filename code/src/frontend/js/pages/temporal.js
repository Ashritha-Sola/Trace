// Temporal intelligence: how signals and hypotheses evolved up to the viewed day.
// Lifespans are built from the stored per-day assessments (GET /api/insights?day=d), fetched with bounded concurrency
// and reduced to the few fields needed, cached per engine generation.
import { endpoints } from "../api.js";
import { loadHistory, pool, store } from "../store.js";
import { barChart, lineChart, statusColor, swimlane } from "../ui/charts.js";
import { $, html, mount } from "../ui/dom.js";
import { score, statusMeta, byPriority } from "../ui/format.js";
import { emptyState, errorState, panel } from "../ui/components.js";
import { notStarted, pageHeader } from "./common.js";

const reduced = new Map(); // `${generation}:${day}` → [{ id, hyp, risk, status, confidence }]
let filter = "raised";

async function dayInsights(day) {
  const k = `${store.generation}:${day}`;
  if (!reduced.has(k)) {
    const res = await endpoints.insights(day);
    reduced.set(k, (res.insights || []).map((i) => ({ id: i.id, hyp: i.hypothesis_id || i.cluster_id, risk: i.risk, status: i.status, confidence: i.confidence, evidence: i.evidence_count })));
  }
  return reduced.get(k);
}

function buildLanes(days) {
  const lanes = new Map();
  days.forEach((list, i) => list.forEach((x) => {
    if (!lanes.has(x.hyp)) lanes.set(x.hyp, { id: x.hyp, label: x.risk, cells: [] });
    lanes.get(x.hyp).sub = `D${lanes.get(x.hyp).cells[0]?.x ?? i + 1}–${i + 1}`;
    lanes.get(x.hyp).cells.push({ x: i + 1, status: x.status, confidence: x.confidence, insight: x.id, evidence: x.evidence });
  }));
  const rank = (l) => Math.min(...l.cells.map((c) => statusMeta(c.status).rank));
  const firstEmerging = (l) => l.cells.find((c) => c.status === "emerging")?.x ?? 1e9;
  return [...lanes.values()].sort((a, b) => rank(a) - rank(b) || firstEmerging(a) - firstEmerging(b) || a.cells[0].x - b.cells[0].x);
}

const STACKS = [
  { key: "emerging_count", label: "Emerging", color: "var(--risk-emerging)" },
  { key: "ambiguous_count", label: "Ambiguous / novel", color: "var(--risk-ambiguous)" },
  { key: "suppressed_count", label: "Not raised", color: "var(--risk-suppressed)" },
];

export default {
  async render(root, ctx) {
    if (!ctx.horizon) return mount(root, notStarted(ctx)) && null;
    const tl = (ctx.payload.timeline || []).filter((t) => t.day <= ctx.viewed);
    const byDay = new Map(tl.map((t) => [t.day, t]));
    const charts = [];
    const x = [1, Math.max(1, ctx.viewed)];
    mount(root, html`<div class="page">
      ${pageHeader({ overline: `Days 1–${ctx.viewed}`, title: "Temporal intelligence", subtitle: "When each hypothesis appeared, escalated or faded, and how the signal base and graph grew. Only what was known by the viewed day is shown." })}
      ${panel({
        title: "Hypothesis lifespans",
        subtitle: "One row per hypothesis lineage; each cell is a day it was assessed, coloured by status, opacity by confidence. Select a cell to open that day's assessment.",
        actions: html`<div class="segmented" role="group" aria-label="Lanes"><button data-lanes="raised" aria-pressed="${String(filter === "raised")}">Ever raised</button><button data-lanes="all" aria-pressed="${String(filter === "all")}">All assessed</button></div>`,
        body: html`<div id="lanes" class="chart-host"><div class="progress" role="progressbar" aria-label="Loading daily assessments"><i id="lanes-progress" style="width:0%"></i></div><p class="t-meta mt-3" id="lanes-msg">Loading ${ctx.viewed} daily assessments…</p></div>
          <div class="legend mt-5">${["emerging", "ambiguous", "unknown_pattern", "none"].map((s) => html`<span class="legend__item"><span class="dot" style="background:${statusColor(s)}"></span>${statusMeta(s).label}</span>`)}<span class="legend__item t-3">Gap = not assessed that day</span></div>`,
      })}
      <div class="ws-grid mt-6">
        <div class="span-6">${panel({ title: "Hypotheses by status", subtitle: "Assessments per day", actions: html`<div class="legend">${STACKS.map((s) => html`<span class="legend__item"><span class="dot" style="background:${s.color}"></span>${s.label}</span>`)}</div>`, body: html`<div id="t-status" class="chart-host"></div>` })}</div>
        <div class="span-6">${panel({ title: "Peak confidence", subtitle: "Highest hypothesis confidence each day, against the emerging threshold", body: html`<div id="t-peak" class="chart-host"></div>` })}</div>
        <div class="span-6">${panel({ title: "Signals ingested", subtitle: "Records received per day", body: html`<div id="t-records" class="chart-host"></div>` })}</div>
        <div class="span-6">${panel({ title: "Graph growth", subtitle: "Relationships in the knowledge graph (cumulative)", body: html`<div id="t-graph" class="chart-host"></div>` })}</div>
      </div>
    </div>`);

    const dayTip = (d, body) => { const t = byDay.get(d); return t && html`<b>Day ${d}</b><br>${body(t)}`; };
    charts.push(barChart($("#t-status", root), { data: tl.map((t) => ({ x: t.day, values: t })), stacks: STACKS, x, height: 190, marker: { x: ctx.viewed }, tip: (d) => dayTip(d, (t) => `${t.emerging_count} emerging · ${t.ambiguous_count} ambiguous/novel · ${t.suppressed_count} not raised`), onClick: (d) => ctx.go("temporal", null, { day: d }) }));
    charts.push(barChart($("#t-records", root), { data: tl.map((t) => ({ x: t.day, values: t })), stacks: [{ key: "records_ingested", label: "Signals", color: "var(--accent)" }], x, height: 170, marker: { x: ctx.viewed }, tip: (d) => dayTip(d, (t) => `${t.records_ingested} signals · +${t.added_nodes} nodes · +${t.added_edges} edges`) }));
    charts.push(lineChart($("#t-graph", root), { series: [{ id: "e", label: "Relationships", color: "var(--accent)", points: tl.map((t) => ({ x: t.day, y: t.total_edges })) }], x, y: [0, Math.max(10, ...tl.map((t) => t.total_edges)) * 1.05], height: 170, marker: { x: ctx.viewed }, yFmt: (v) => Math.round(v).toLocaleString(), tip: (d) => dayTip(d, (t) => `${t.total_edges.toLocaleString()} relationships · ${t.total_nodes.toLocaleString()} nodes`) }));

    const peakChart = (thresholds) => lineChart($("#t-peak", root), {
      series: [{ id: "p", label: "Peak confidence", color: "var(--text-2)", points: tl.map((t) => ({ x: t.day, y: t.peak_confidence })) }],
      x, y: [0, 1], height: 190, marker: { x: ctx.viewed }, yFmt: (v) => v.toFixed(2),
      thresholds: thresholds ? [{ y: thresholds.emerging, label: `Emerging ≥ ${score(thresholds.emerging)}` }, { y: thresholds.ambiguous, label: `Ambiguous ≥ ${score(thresholds.ambiguous)}` }] : [],
      tip: (d) => dayTip(d, (t) => `Peak confidence ${score(t.peak_confidence)}`),
    });

    let lanesChart = null;
    const drawLanes = (all) => {
      lanesChart?.destroy();
      const lanes = filter === "raised" ? all.filter((l) => l.cells.some((c) => c.status !== "none")) : all;
      const host = $("#lanes", root);
      if (!lanes.length) { mount(host, emptyState({ title: "No hypotheses in this range" })); return; }
      lanesChart = swimlane(host, {
        lanes, x, statusColor, marker: { x: ctx.viewed },
        tip: (l, d) => {
          const c = l.cells.find((k) => k.x === d);
          return html`<b>${l.label}</b><br><span class="t-tip">${l.id}</span><br>${c ? html`Day ${d} · ${statusMeta(c.status).label} · ${score(c.confidence)} · ${c.evidence} records` : html`${l.cells.length} days assessed · Days ${l.cells[0].x}–${l.cells[l.cells.length - 1].x}`}`;
        },
        onClick: (l, d) => {
          const c = l.cells.find((k) => k.x === d) || l.cells[l.cells.length - 1];
          ctx.go("investigate", c.insight, { day: c.x });
        },
      });
    };

    let allLanes = [];
    const onClick = (e) => {
      const b = e.target.closest("[data-lanes]");
      if (!b) return;
      filter = b.dataset.lanes;
      root.querySelectorAll("[data-lanes]").forEach((x2) => x2.setAttribute("aria-pressed", String(x2.dataset.lanes === filter)));
      if (allLanes.length) drawLanes(allLanes);
    };
    root.addEventListener("click", onClick);

    const days = Array.from({ length: ctx.viewed }, (_, i) => i + 1);
    pool(days, 6, dayInsights, (done, total) => {
      const bar = document.getElementById("lanes-progress");
      if (bar) bar.style.width = `${((done / total) * 100).toFixed(0)}%`;
    }).then(async (perDay) => {
      if (!ctx.isCurrent()) return;
      allLanes = buildLanes(perDay);
      drawLanes(allLanes);
      const top = [...(ctx.payload.insights || [])].sort(byPriority)[0] || perDay.flat()[0];
      let th = null;
      if (top) { try { th = (await loadHistory(top.hypothesis_id || top.hyp, ctx.viewed)).thresholds; } catch { th = null; } }
      if (ctx.isCurrent()) charts.push(peakChart(th));
    }).catch((err) => mount($("#lanes", root), errorState({ title: "Could not load daily assessments", body: err.message, retry: true })));

    return () => { charts.forEach((c) => c.destroy()); lanesChart?.destroy(); };
  },
};

