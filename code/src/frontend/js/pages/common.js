// Helpers shared by workspaces.
import { html, raw } from "../ui/dom.js";
import { icon } from "../ui/icons.js";
import { dayLabel } from "../ui/format.js";

export function pageHeader({ overline = "", title, subtitle = "", actions = "" }) {
  return html`<header class="page-header">
    <div class="page-header__titles">
      ${overline ? html`<span class="t-overline">${overline}</span>` : ""}
      <h1 class="t-h1">${title}</h1>
      ${subtitle ? html`<p class="t-dense t-2 page-header__sub">${subtitle}</p>` : ""}
    </div>
    ${actions ? html`<div class="page-header__actions">${actions}</div>` : ""}
  </header>`;
}

export const asOf = (ctx) => dayLabel(ctx.viewed, ctx.payload?.ts_label);

/** Shown when the replay engine hasn't processed any day yet. */
export function notStarted(ctx) {
  return html`<div class="page"><div class="state state--hero">
    ${raw(icon("play"))}
    <div class="state__title">No days processed yet</div>
    <div class="state__body">${ctx.maxDay ? html`The active dataset spans ${ctx.maxDay} days. Use <b>Step</b> or <b>Run to Day ${ctx.maxDay}</b> in the bar above to start the replay — every view reflects only what was known on the day you are viewing.` : html`No dataset is loaded yet. Upload a CSV / ZIP dataset or pick a built-in dataset in <a href="${ctx.href("data", null, { tab: "datasets" })}">Data Explorer → Datasets</a>.`}</div>
    <div class="row gap-3 mt-4 wrap" style="justify-content:center">
      ${ctx.maxDay ? html`<button type="button" class="btn btn--primary" data-action="replay-all">${raw(icon("play"))}Run to Day ${ctx.maxDay}</button>` : ""}
      <a class="btn ${ctx.maxDay ? "btn--secondary" : "btn--primary"}" href="${ctx.href("data", null, { tab: "datasets" })}">${raw(icon("dataset"))}Upload CSV / Select Dataset</a>
    </div>
  </div></div>`;
}

/** id → label for entities known on the viewed day (abstract map). */
export function entityIndex(payload) {
  const m = new Map();
  (payload?.abstract_map?.nodes || []).forEach((n) => m.set(n.id, n));
  return m;
}

export function entityName(idx, id) {
  const n = idx.get(id);
  return n ? n.label || n.name || id : id;
}

export function debounce(fn, ms = 200) {
  let t;
  return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); };
}

/** Group objective id → insights that expose it. */
export function exposure(insights) {
  const m = new Map();
  insights.forEach((i) => (i.objectives_exposed || []).forEach((o) => {
    if (!m.has(o)) m.set(o, []);
    m.get(o).push(i);
  }));
  return m;
}

/**
 * Assessment to open in the Investigation workspace. A path id may be an assessment id (INS-…) or a
 * hypothesis lineage id (HYP-…, as shown on the page and shared between analysts); ?hyp= is also accepted.
 * Returns null when a requested id is not assessed on the viewed day.
 */
export function resolveInsight(insights, id, hyp) {
  if (id) return insights.find((i) => i.id === id) || insights.find((i) => i.hypothesis_id === id) || null;
  return (hyp && insights.find((i) => i.hypothesis_id === hyp)) || insights.find((i) => i.status !== "none") || insights[0] || null;
}

export function pluralize(n, one, many = `${one}s`) {
  return `${n} ${n === 1 ? one : many}`;
}
