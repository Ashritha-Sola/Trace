// Cross-workspace drill-downs: record drawer and assistant (bot/QA) response rendering.
import { endpoints } from "../api.js";
import { html, raw } from "../ui/dom.js";
import { icon } from "../ui/icons.js";
import { chip, errorState, severityBars, skeletonRows } from "../ui/components.js";
import { reviewLabel, score } from "../ui/format.js";
import { openDrawer } from "../ui/overlay.js";

const FIELDS = [
  ["app", "Application"], ["process", "Process"], ["control", "Control"], ["objective", "Objective"],
  ["bu", "Business unit"], ["failure_mode", "Failure mode"], ["risk_theme", "Risk theme"],
];

/** Full record drill-down. Uses /api/records (respects the replay clock) and matches the exact id. */
export async function openRecord(id, ctx) {
  const drawer = openDrawer({ title: id, subtitle: "Source record", body: skeletonRows(8) });
  try {
    const res = await endpoints.records({ search: id, day: ctx.viewed, limit: 20 });
    const r = (res.records || []).find((x) => x.id === id);
    const body = drawer.querySelector(".drawer__body");
    if (!r) {
      body.innerHTML = String(errorState({ title: "Record not available", body: `It is not visible as of Day ${ctx.viewed}.` }));
      return;
    }
    const links = FIELDS.filter(([k]) => r[k]);
    body.innerHTML = String(html`
      <div class="row gap-4 wrap mb-5">${chip(r.type)}${severityBars(r.severity)}<span class="t-meta t-num">severity ${score(r.severity)}</span>${r.delayed ? chip("Delayed observation") : ""}${r.contradicts ? chip(`Contradicts ${r.contradicts}`) : ""}</div>
      <p class="record-text">${r.text}</p>
      <dl class="kv kv--spaced mt-6">
        <dt>Observed</dt><dd>Day ${r.day} · ${r.ts}</dd>
        <dt>Completeness</dt><dd class="t-num">${score(r.completeness)}</dd>
        ${r.status ? html`<dt>Status</dt><dd>${r.status}</dd>` : ""}
        ${links.map(([k, label]) => html`<dt>${label}</dt><dd><a href="${ctx.href("graph", r[k])}">${r[k]}</a></dd>`)}
      </dl>
      ${Object.keys(r.extra || {}).length ? html`<details class="disclosure mt-6"><summary>Additional source fields</summary><pre class="code">${JSON.stringify(r.extra, null, 2)}</pre></details>` : ""}
      <div class="row gap-4 mt-8"><a class="btn btn--secondary btn--sm" href="${ctx.href("data", null, { q: r.id })}">${raw(icon("data"))}Open in Data Explorer</a></div>`);
  } catch (err) {
    drawer.querySelector(".drawer__body").innerHTML = String(errorState({ title: "Could not load record", body: err.message }));
  }
}

/** Renders /api/bot/explain or /api/qa output. Citations are clickable record ids, never paraphrased. */
export function assistantAnswer(res) {
  const text = res.summary || res.answer || "";
  return html`<article class="answer">
    ${res.title ? html`<h4 class="t-title">${res.title}</h4>` : ""}
    <p class="answer__text">${text}</p>
    ${(res.guidance_steps || []).length ? html`<div class="t-overline mt-5 mb-2">Guidance</div><ol class="steps">${res.guidance_steps.map((s) => html`<li>${s}</li>`)}</ol>` : ""}
    ${(res.error_breakdown || []).length ? html`<div class="t-overline mt-5 mb-2">Signals considered</div><ul class="evlist">${res.error_breakdown.slice(0, 8).map((e) => html`<li class="evlist__item"><span class="t-num t-3">Day ${e.day}</span><button class="linklike t-mono" data-record="${e.record_id}">${e.record_id}</button>${chip(e.type)}${severityBars(e.severity)}</li>`)}</ul>` : ""}
    ${res.recommended_triage ? html`<p class="t-meta mt-5">Suggested triage: <b>${reviewLabel(res.recommended_triage)}</b> — a suggestion only; the decision is yours.</p>` : ""}
    <footer class="answer__foot">
      <span class="${res.citation_verified === false ? "verify verify--bad" : "verify"}">${raw(icon(res.citation_verified === false ? "alert" : "check"))}${res.citation_verified === false ? "Citations could not be verified" : `${(res.citations || []).length} citations verified against the evidence store`}</span>
      ${(res.citations || []).length ? html`<div class="row wrap gap-2 mt-3">${res.citations.slice(0, 24).map((c) => html`<button class="chip chip--mono chip--interactive" data-record="${c}">${c}</button>`)}</div>` : ""}
    </footer>
  </article>`;
}
