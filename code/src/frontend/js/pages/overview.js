// Overview: enterprise posture on the viewed day. Everything is derived from /api/day/{viewed}.
import { endpoints } from "../api.js";
import { barChart } from "../ui/charts.js";
import { html, mount, raw } from "../ui/dom.js";
import { icon } from "../ui/icons.js";
import { byPriority, int, score, signed, statusMeta } from "../ui/format.js";
import { emptyState, kpi, panel, reviewBadge, statusBadge } from "../ui/components.js";
import { asOf, entityIndex, entityName, exposure, notStarted, pageHeader, pluralize } from "./common.js";

const STACKS = [
  { key: "emerging_count", label: "Emerging", color: "var(--risk-emerging)" },
  { key: "ambiguous_count", label: "Ambiguous / novel", color: "var(--risk-ambiguous)" },
  { key: "suppressed_count", label: "Not raised", color: "var(--risk-suppressed)" },
];

function hypRow(i, ctx) {
  const m = statusMeta(i.status);
  return html`<a class="hyp-row" href="${ctx.href("investigate", i.id)}">
    <span class="hyp-row__rail hyp-row__rail--${m.tone}"></span>
    <span class="hyp-row__main">
      <span class="hyp-row__title">${i.risk}</span>
      <span class="hyp-row__meta">${statusBadge(i.status)}<span class="t-mono">${i.hypothesis_id || i.cluster_id}</span><span>${pluralize(i.evidence_count, "signal")}</span><span>${pluralize((i.entities || []).length, "entity", "entities")}</span></span>
    </span>
    <span class="hyp-row__score"><span class="t-num">${score(i.confidence)}</span><span class="minibar"><i class="minibar--${m.tone}" style="width:${(i.confidence * 100).toFixed(0)}%"></i></span></span>
    <span class="hyp-row__review">${reviewBadge(i.review_status, { retrospective: i.review_retrospective, basis: i.review_basis })}</span>
  </a>`;
}

function legend() {
  return html`<div class="legend">${STACKS.map((s) => html`<span class="legend__item"><span class="dot" style="background:${s.color}"></span>${s.label}</span>`)}</div>`;
}

export default {
  async render(root, ctx) {
    const p = ctx.payload;
    if (!ctx.horizon) return mount(root, notStarted(ctx)) && null;
    const insights = [...(p.insights || [])].sort(byPriority);
    const raised = insights.filter((i) => i.status !== "none");
    const count = (s) => insights.filter((i) => i.status === s).length;
    const pending = raised.filter((i) => !i.review_status || i.review_status === "pending").length;
    const idx = entityIndex(p);
    const exp = exposure(raised);
    const tl = (p.timeline || []).filter((t) => t.day <= ctx.viewed);
    const today = tl.find((t) => t.day === ctx.viewed);
    const prev = tl.find((t) => t.day === ctx.viewed - 1);
    const diff = p.diff || {};
    const recAdded = (diff.added_nodes || []).filter((n) => n.node_type === "record").length || p.records_received_today;
    const provCounts = {};
    (diff.added_edges || []).forEach((e) => { provCounts[e.provenance || "other"] = (provCounts[e.provenance || "other"] || 0) + 1; });
    const growth = Object.entries(diff.cluster_growth || {}).sort((a, b) => b[1] - a[1]);
    const byCluster = new Map(insights.map((i) => [i.cluster_id, i]));
    const delta = (k) => (today && prev ? today[k] - prev[k] : null);
    const deltaNote = (k) => { const d = delta(k); return d === null ? "" : d === 0 ? "No change vs previous day" : `${d > 0 ? "+" : "−"}${Math.abs(d)} vs Day ${ctx.viewed - 1}`; };

    const summary = raised.length
      ? `${pluralize(raised.length, "hypothesis", "hypotheses")} raised for review: ${count("emerging")} emerging, ${count("ambiguous") + count("unknown_pattern")} needing judgement. ${pluralize(exp.size, "business objective")} exposed.`
      : "No hypotheses were raised on this day. Signals below threshold are still tracked.";

    mount(root, html`<div class="page">
      ${pageHeader({
        overline: `Risk posture · ${asOf(ctx)}`,
        title: "Overview",
        subtitle: summary,
        actions: html`<a class="btn btn--secondary" href="${ctx.href("data", null, { tab: "datasets" })}">${raw(icon("dataset"))}Upload CSV / Datasets</a><a class="btn btn--primary" href="${ctx.href("inbox")}">${raw(icon("inbox"))}Open Risk Inbox</a>`,
      })}
      <section class="panel kpi-row kpi-row--6" aria-label="Key indicators">
        ${kpi({ label: "Emerging", value: count("emerging"), tone: count("emerging") ? "emerging" : "", note: deltaNote("emerging_count") || "Above emerging threshold" })}
        ${kpi({ label: "Needs judgement", value: count("ambiguous") + count("unknown_pattern"), note: `${count("ambiguous")} ambiguous · ${count("unknown_pattern")} novel` })}
        ${kpi({ label: "Objectives exposed", value: exp.size, note: (p.objectives_exposed || []).length ? "Via raised hypotheses" : "None exposed" })}
        ${kpi({ label: "Awaiting review", value: pending, note: `of ${raised.length} raised` })}
        ${kpi({ label: "Signals today", value: int(p.records_received_today), note: `${int(p.total_records)} in dataset` })}
        ${kpi({ label: "Graph", value: int(diff.total_nodes ?? today?.total_nodes), unit: "nodes", note: `${int(diff.total_edges ?? today?.total_edges)} relationships` })}
      </section>

      <div class="ws-grid mt-6">
        <div class="span-8">${panel({
          title: "Priority hypotheses",
          subtitle: "Ranked by status, then confidence — the engine's own ordering",
          actions: html`<a class="btn btn--ghost btn--sm" href="${ctx.href("inbox")}">View all ${raw(icon("chevron"))}</a>`,
          flush: true,
          body: raised.length ? html`<div class="hyp-list">${raised.slice(0, 6).map((i) => hypRow(i, ctx))}</div>` : emptyState({ title: "No hypotheses raised on this day", body: "Clusters below the ambiguous threshold are still tracked in the Risk Inbox under “Not raised”.", iconName: "check" }),
          footer: raised.length > 6 || insights.length > raised.length ? `${raised.length > 6 ? `${raised.length - 6} more raised · ` : ""}${insights.length - raised.length} below threshold — see the Risk Inbox` : "",
        })}</div>
        <div class="span-4">${panel({
          title: "Objectives at risk",
          subtitle: "Business objectives reachable from raised hypotheses",
          flush: true,
          body: exp.size ? html`<ul class="obj-list">${[...exp.entries()].sort((a, b) => statusMeta(a[1][0].status).rank - statusMeta(b[1][0].status).rank || b[1].length - a[1].length).map(([o, list]) => {
            const worst = [...list].sort((a, b) => statusMeta(a.status).rank - statusMeta(b.status).rank)[0];
            return html`<li class="obj-list__item">
              <span class="obj-list__glyph obj-list__glyph--${statusMeta(worst.status).tone}">${raw(icon("eval"))}</span>
              <span class="grow"><span class="t-title truncate">${entityName(idx, o)}</span><span class="t-meta">${pluralize(list.length, "hypothesis", "hypotheses")}: ${[...new Set(list.map((i) => i.risk))].join(" · ")}</span></span>
              ${statusBadge(worst.status)}
            </li>`;
          })}</ul>` : emptyState({ title: "No objectives exposed", iconName: "check" }),
        })}</div>

        <div class="span-8">${panel({
          title: "Hypothesis activity by day",
          subtitle: `Days 1–${ctx.viewed} · click a day to view it`,
          actions: legend(),
          body: html`<div id="ov-activity" class="chart-host"></div>`,
        })}</div>
        <div class="span-4">${panel({
          title: `What changed on Day ${ctx.viewed}`,
          subtitle: "Graph and cluster updates from this day's records",
          body: html`<dl class="kv kv--spaced">
              <dt>Signals ingested</dt><dd class="t-num">${int(recAdded)}</dd>
              <dt>New relationships</dt><dd>${Object.keys(provCounts).length ? Object.entries(provCounts).map(([k, v]) => html`<span class="kv-pill">${v} ${k}</span>`) : "None"}</dd>
              <dt>Peak confidence</dt><dd class="t-num">${score(today?.peak_confidence)}${delta("peak_confidence") !== null ? html` <span class="t-3">(${signed(delta("peak_confidence"))})</span>` : ""}</dd>
            </dl>
            <div class="t-overline mt-6 mb-3">Clusters that grew</div>
            ${growth.length ? html`<ul class="growth">${growth.slice(0, 6).map(([c, n]) => {
              const ins = byCluster.get(c);
              return html`<li>${ins ? html`<a href="${ctx.href("investigate", ins.id)}" class="truncate">${ins.risk}</a>` : html`<span class="t-mono truncate">${c}</span>`}<span class="t-num t-2">+${n}</span></li>`;
            })}</ul>` : html`<p class="t-meta">No cluster received new evidence.</p>`}
            <div id="ov-assurance" class="assure mt-6"></div>`,
        })}</div>
      </div>
    </div>`);

    const chart = barChart(root.querySelector("#ov-activity"), {
      data: tl.map((t) => ({ x: t.day, values: t })),
      stacks: STACKS,
      x: [1, Math.max(ctx.viewed, 1)],
      height: 200,
      marker: { x: ctx.viewed, label: "" },
      tip: (d) => {
        const t = tl.find((r) => r.day === d);
        return t && html`<b>Day ${d}</b><br>${t.emerging_count} emerging · ${t.ambiguous_count} ambiguous/novel · ${t.suppressed_count} not raised<br><span class="t-tip">${t.records_ingested} signals ingested · peak ${score(t.peak_confidence)}</span>`;
      },
      onClick: (d) => ctx.go("overview", null, { day: d }),
    });

    endpoints.verifyAudit().then((v) => {
      const el = root.querySelector("#ov-assurance");
      if (!el || !ctx.isCurrent()) return;
      mount(el, html`<a class="assure__link" href="${ctx.href("assurance")}">${raw(icon(v.valid ? "audit" : "alert"))}
        <span class="grow"><span class="t-title">${v.valid ? "Audit chain intact" : "Audit chain broken"}</span><span class="t-meta">${v.message}</span></span>${raw(icon("chevron"))}</a>`);
      el.classList.toggle("assure--bad", !v.valid);
    }).catch(() => {});

    return () => chart.destroy();
  },
};
