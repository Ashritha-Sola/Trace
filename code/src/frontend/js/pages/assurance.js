// Decisions & Audit: reviewer decisions known by the viewed day (two-clock model) and the hash-chained audit trail.
import { endpoints } from "../api.js";
import { $, html, mount, raw } from "../ui/dom.js";
import { icon } from "../ui/icons.js";
import { reviewLabel, score } from "../ui/format.js";
import { emptyState, errorState, panel, skeletonRows, statusBadge } from "../ui/components.js";
import { toast } from "../ui/overlay.js";
import { pageHeader } from "./common.js";

const AUDIT_LIMITS = [100, 200, 500, 1000];
const aud = { limit: 200, type: "" };

function reviewsTable(ctx, reviews) {
  if (!reviews.length) return emptyState({ title: "No reviewer decisions yet", body: `Decisions recorded by Day ${ctx.viewed} appear here. Record one from an investigation.`, iconName: "audit" });
  return html`<div class="table-wrap"><table class="table">
    <thead><tr><th>Recorded</th><th>Assessment</th><th>Hypothesis</th><th>Decision</th><th>Engine view at review</th><th>Reviewer</th><th>Rationale</th><th>Evidence fingerprint</th></tr></thead>
    <tbody>${reviews.map((r) => html`<tr>
      <td class="t-num nowrap">Day ${r.clock_day}<div class="t-meta">${(r.timestamp || "").slice(0, 19).replace("T", " ")}</div></td>
      <td class="nowrap"><a href="${ctx.href("investigate", r.insight_id, { day: r.assessment_day })}">Day ${r.assessment_day}</a>${r.retrospective ? html`<div><span class="review__tag review__tag--plain">Retrospective</span></div>` : ""}</td>
      <td><div class="truncate cell-w">${r.risk}</div><div class="t-meta t-mono">${r.hypothesis_id}</div></td>
      <td class="nowrap"><b>${reviewLabel(r.decision)}</b></td>
      <td class="nowrap">${statusBadge(r.status_at_review)} <span class="t-num t-3">${score(r.confidence_at_review)} · ${(r.evidence_at_review || []).length} rec.</span></td>
      <td>${r.reviewer}</td>
      <td class="cell-text">${r.rationale || html`<span class="t-3">—</span>`}</td>
      <td class="t-mono t-3">${r.evidence_fingerprint}</td>
    </tr>`)}</tbody></table></div>`;
}

function verification(v) {
  return html`<div class="verify-card ${v.valid ? "" : "verify-card--bad"}">${raw(icon(v.valid ? "audit" : "alert"))}
    <div class="stack"><span class="t-title">${v.valid ? "Hash chain intact" : `Chain broken at entry ${v.broken_at_seq}`}</span><span class="t-meta">${v.message}</span></div>
    <button class="btn btn--secondary btn--sm ml-auto" data-verify>${raw(icon("check"))}Re-verify</button></div>`;
}

function auditTable(entries) {
  if (!entries.length) return emptyState({ title: "No audit entries for this filter" });
  return html`<div class="table-wrap table-wrap--tall"><table class="table table--dense">
    <thead><tr><th class="num">Seq</th><th>Time (UTC)</th><th>Event</th><th class="num">Day</th><th>Actor</th><th>Summary</th><th>Hash</th></tr></thead>
    <tbody>${entries.map((e) => html`<tr class="audit-row" data-seq="${e.seq}" tabindex="0" aria-expanded="false">
      <td class="num">${e.seq}</td><td class="t-num nowrap">${(e.timestamp || "").slice(0, 19).replace("T", " ")}</td>
      <td><span class="evt evt--${(e.event_type || "").toLowerCase()}">${(e.event_type || "").replace(/_/g, " ").toLowerCase()}</span></td>
      <td class="num">${e.day ?? "–"}</td><td>${e.actor}</td>
      <td class="cell-text t-2">${summarize(e.payload)}</td>
      <td class="t-mono t-3" title="${e.hash}">${(e.hash || "").slice(0, 12)}…</td>
    </tr>
    <tr class="audit-detail" hidden><td colspan="7"><div class="audit-detail__grid"><div><div class="t-overline mb-2">Payload</div><pre class="code">${JSON.stringify(e.payload, null, 2)}</pre></div>
      <dl class="kv kv--compact"><dt>Hash</dt><dd class="t-mono break">${e.hash}</dd><dt>Previous</dt><dd class="t-mono break">${e.prev_hash}</dd></dl></div></td></tr>`)}</tbody></table></div>`;
}

function summarize(p = {}) {
  const parts = Object.entries(p).filter(([, v]) => v !== null && typeof v !== "object").slice(0, 4).map(([k, v]) => `${k.replace(/_/g, " ")}: ${v}`);
  const objs = Object.entries(p).filter(([, v]) => v && typeof v === "object").map(([k, v]) => `${k.replace(/_/g, " ")}: ${Array.isArray(v) ? v.length : Object.keys(v).length}`);
  return [...parts, ...objs].join(" · ");
}

export default {
  async render(root, ctx) {
    mount(root, html`<div class="page">
      ${pageHeader({ overline: `As of Day ${ctx.viewed}`, title: "Decisions & Audit", subtitle: "Every human decision with the evidence it was made on, and the tamper-evident record of everything the engine and reviewers did." })}
      <div class="stack gap-6">
        ${panel({ title: "Reviewer decisions", subtitle: `Decisions recorded on or before Day ${ctx.viewed}; later decisions are hidden from historical views`, flush: true, body: html`<div id="rev-host">${skeletonRows(4)}</div>` })}
        ${panel({
          title: "Audit trail",
          subtitle: "Hash-chained log of seeds, replay steps, graph updates and reviewer actions — shown in full, newest first (not limited to the viewed day)",
          actions: html`<select class="select select--sm" id="aud-type" aria-label="Event type"><option value="">All events</option></select>
            <select class="select select--sm" id="aud-limit" aria-label="Entries">${AUDIT_LIMITS.map((n) => html`<option value="${n}" ${n === aud.limit ? raw("selected") : ""}>Latest ${n}</option>`)}</select>`,
          flush: true,
          body: html`<div id="aud-verify" class="panel__body"></div><div id="aud-host">${skeletonRows(8)}</div>`,
        })}
      </div>
    </div>`);

    endpoints.reviews(ctx.viewed).then((r) => mount($("#rev-host", root), reviewsTable(ctx, r.reviews))).catch((err) => mount($("#rev-host", root), errorState({ title: "Could not load decisions", body: err.message })));

    let types = null;
    const loadAudit = async () => {
      try {
        const res = await endpoints.audit(aud.limit, aud.type || undefined);
        if (!types) {
          types = [...new Set(res.entries.map((e) => e.event_type))].sort();
          $("#aud-type", root).insertAdjacentHTML("beforeend", String(html`${types.map((t) => html`<option value="${t}">${t.replace(/_/g, " ").toLowerCase()}</option>`)}`));
          $("#aud-type", root).value = aud.type;
        }
        mount($("#aud-verify", root), verification(res.verification));
        mount($("#aud-host", root), auditTable([...res.entries].sort((a, b) => b.seq - a.seq)));
      } catch (err) {
        mount($("#aud-host", root), errorState({ title: "Could not load the audit trail", body: err.message, retry: true }));
      }
    };
    loadAudit();

    root.addEventListener("change", (e) => {
      if (e.target.id === "aud-type") { aud.type = e.target.value; loadAudit(); }
      if (e.target.id === "aud-limit") { aud.limit = Number(e.target.value); loadAudit(); }
    });
    const toggle = (row) => {
      const det = row.nextElementSibling;
      det.hidden = !det.hidden;
      row.setAttribute("aria-expanded", String(!det.hidden));
    };
    root.addEventListener("click", async (e) => {
      const row = e.target.closest("tr.audit-row");
      if (row) return toggle(row);
      const v = e.target.closest("[data-verify]");
      if (v) {
        v.disabled = true;
        try { const res = await endpoints.verifyAudit(); mount($("#aud-verify", root), verification(res)); toast(res.message, { tone: res.valid ? "success" : "error" }); }
        catch (err) { toast(err.message, { tone: "error" }); v.disabled = false; }
      }
    });
    root.addEventListener("keydown", (e) => { const row = e.target.closest("tr.audit-row"); if (row && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); toggle(row); } });
    return null;
  },
};

