// Stateless component renderers → escaped HTML (Raw). Inputs are real API objects; nothing is invented.
import { html, raw } from "./dom.js";
import { glyph, icon } from "./icons.js";
import { featureLabel, int, reviewLabel, score, statusMeta } from "./format.js";

export function statusBadge(status) {
  const m = statusMeta(status);
  return html`<span class="status status--${m.tone}" data-status="${status}">${raw(glyph(m.glyph))}${m.label}</span>`;
}

/** Human review state. `retrospective` = decided on a later replay day than the assessment (two-clock model). */
export function reviewBadge(review = "pending", { retrospective = false, basis = null } = {}) {
  const pending = !review || review === "pending";
  const cls = `review${pending ? " review--pending" : ""}${retrospective ? " review--retro" : ""}`;
  const tag = retrospective ? "Retrospective" : basis === "carried_forward" ? "Carried forward" : "";
  return html`<span class="${cls}">${pending ? "" : raw(icon("check"))}${reviewLabel(review)}${tag ? html`<span class="review__tag">${tag}</span>` : ""}</span>`;
}

export function chip(text, { mono = false, type = "", title = "" } = {}) {
  return html`<span class="chip${mono ? " chip--mono" : ""}" title="${title || text}">${type ? html`<span class="chip__type">${type}</span>` : ""}<span class="truncate">${text}</span></span>`;
}

export function kpi({ label, value, unit = "", note = "", tone = "", iconName = "" }) {
  return html`<div class="kpi${tone ? ` kpi--accent-${tone}` : ""}">
    <div class="kpi__label t-overline">${iconName ? raw(icon(iconName)) : ""}${label}</div>
    <div class="kpi__value">${value}${unit ? html`<small>${unit}</small>` : ""}</div>
    ${note ? html`<div class="kpi__delta">${note}</div>` : ""}
  </div>`;
}

/**
 * Confidence meter. Threshold ticks come from the API (history.thresholds), never hardcoded.
 * Fill tone follows the backend status, not the number, so the meter can't contradict the classification.
 */
export function meter(confidence, { status = "", thresholds = {} } = {}) {
  const c = Math.max(0, Math.min(1, Number(confidence) || 0));
  const tone = statusMeta(status).tone;
  const ticks = [
    ["ambiguous", thresholds.ambiguous],
    ["emerging", thresholds.emerging],
  ].filter(([, v]) => Number.isFinite(Number(v)) && v !== null);
  return html`<div class="meter" role="meter" aria-valuemin="0" aria-valuemax="1" aria-valuenow="${score(c)}" aria-label="Confidence ${score(c)}">
    <div class="meter__track">
      <div class="meter__fill meter__fill--${tone}" style="width:${(c * 100).toFixed(1)}%"></div>
      ${ticks.map(([k, v], i) => html`<div class="meter__tick meter__tick--${i === ticks.length - 1 ? "hi" : "lo"}" style="left:${(Number(v) * 100).toFixed(1)}%" title="${k} threshold ${score(v)}"><span>${k === "emerging" ? "Emerging" : "Ambiguous"} ≥ ${score(v)}</span></div>`)}
    </div>
  </div>`;
}

/** Feature contributions (weight × feature value) minus penalties, as returned by the history endpoint. */
export function contributions(contribs = {}, penalties = {}, confidence = null) {
  const entries = Object.entries(contribs);
  const pens = Object.entries(penalties).filter(([, v]) => Number(v) > 0);
  const max = Math.max(0.0001, ...entries.map(([, v]) => Number(v) || 0), ...pens.map(([, v]) => Number(v) || 0));
  const row = (k, v, penalty) => html`
    <span class="contrib__label">${featureLabel(k)}</span>
    <span class="contrib__bar${penalty ? " contrib__bar--penalty" : ""}"><i style="width:${((Number(v) / max) * 100).toFixed(1)}%"></i></span>
    <span class="contrib__val">${penalty ? "−" : ""}${score(v)}</span>`;
  return html`<div class="contrib">
    ${entries.map(([k, v]) => row(k, v, false))}
    ${pens.map(([k, v]) => row(k, v, true))}
    ${confidence === null ? "" : html`<div class="contrib__total"><span>Confidence</span><span class="t-num">${score(confidence)}</span></div>`}
  </div>`;
}

export function severityBars(sev, max = 5) {
  const on = Math.round(Number(sev) || 0);
  return html`<span class="sev" role="img" aria-label="Severity ${score(sev)} of ${max}">${Array.from({ length: max }, (_, i) => html`<i class="${i < on ? "on" : ""}"></i>`)}</span>`;
}

export function evidenceItem(rec) {
  return html`<li class="evidence">
    <span class="evidence__day">Day ${rec.day}</span>
    <span class="evidence__text"><span class="t-mono t-3">${rec.id}</span> · ${rec.text}</span>
    <span class="evidence__meta">${chip(rec.type)}${severityBars(rec.severity)}</span>
  </li>`;
}

export function emptyState({ title, body = "", iconName = "info" }) {
  return html`<div class="state" role="status">${raw(icon(iconName))}<div class="state__title">${title}</div>${body ? html`<div class="state__body">${body}</div>` : ""}</div>`;
}

export function errorState({ title = "Could not load data", body = "", retry = false }) {
  return html`<div class="state state--error" role="alert">${raw(icon("alert"))}<div class="state__title">${title}</div>${body ? html`<div class="state__body">${body}</div>` : ""}${retry ? html`<button class="btn btn--secondary btn--sm" data-action="retry">Retry</button>` : ""}</div>`;
}

export function skeletonRows(n = 4) {
  return html`<div class="stack gap-4" aria-busy="true" aria-label="Loading">${Array.from({ length: n }, (_, i) => html`<div class="skeleton" style="height:14px;width:${92 - ((i * 17) % 40)}%"></div>`)}</div>`;
}

export function panel({ title, subtitle = "", actions = "", body, flush = false, footer = "" }) {
  return html`<section class="panel">
    <header class="panel__header"><div class="stack"><h3 class="panel__title">${title}</h3>${subtitle ? html`<p class="panel__subtitle">${subtitle}</p>` : ""}</div>${actions ? html`<div class="panel__actions">${actions}</div>` : ""}</header>
    <div class="panel__body${flush ? " panel__body--flush" : ""}">${body}</div>
    ${footer ? html`<footer class="panel__footer">${footer}</footer>` : ""}
  </section>`;
}

export { int };
