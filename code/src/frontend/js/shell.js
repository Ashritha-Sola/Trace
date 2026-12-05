// App shell renderers (navigation rail + global context bar). Pure: data in, escaped HTML out.
import { html, raw } from "./ui/dom.js";
import { icon } from "./ui/icons.js";
import { dayLabel, int } from "./ui/format.js";
import { GROUPS, WORKSPACES } from "./ia.js";

const MARK = `<svg class="nav__mark" viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M12 3.5a8.5 8.5 0 1 0 8.5 8.5" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/><path d="M12 7.5a4.5 4.5 0 1 0 4.5 4.5" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" opacity=".55"/><circle cx="12" cy="12" r="1.9" fill="var(--accent)"/><path d="m12 12 6-6" stroke="var(--accent)" stroke-width="1.8" stroke-linecap="round"/></svg>`;

/** counts: { inbox: number } — badge shows real emerging count for the viewed day only. */
export function renderNav({ active = "", counts = {}, footer = "" } = {}) {
  return html`
    <div class="nav__brand">${raw(MARK)}<div class="nav__name">Trace<small>Emerging risk intelligence</small></div></div>
    ${GROUPS.map((g) => html`
      <div class="nav__section">
        <div class="nav__heading">${g}</div>
        ${WORKSPACES.filter((w) => w.group === g).map((w) => html`
          <a class="nav__item" href="${w.route.includes("{") ? "#" : w.route}" ${w.id === active ? raw('aria-current="page"') : ""} title="${w.label}">
            ${raw(icon(w.icon))}<span class="nav__label">${w.label}</span>
            ${counts[w.id] ? html`<span class="nav__badge" aria-label="${counts[w.id]} emerging">${counts[w.id]}</span>` : ""}
          </a>`)}
      </div>`)}
    <div class="nav__footer">${footer}</div>`;
}

/**
 * Global context: dataset · processing horizon (backend clock) · viewed day (≤ horizon, read-only browsing).
 * Viewing an earlier day never re-runs the replay; it reads stored snapshots.
 */
export function renderContextBar({ dataset = "No dataset", horizon = 0, maxDay = 0, viewed = 0, tsLabel = "", totalRecords = 0, extra = "" } = {}) {
  const processedPct = maxDay ? (horizon / maxDay) * 100 : 0;
  const viewedPct = maxDay ? (viewed / maxDay) * 100 : 0;
  return html`
    <div class="contextbar__group contextbar__group--shrink" title="Active dataset: ${dataset}">
      <span class="contextbar__label">Dataset</span>
      <span class="contextbar__value truncate" style="max-width:240px">${dataset}</span>
      <span class="t-meta t-num">${int(totalRecords)} records</span>
      <a class="btn btn--secondary btn--sm" href="#/data?tab=datasets" title="Upload a CSV / ZIP dataset or switch datasets">${raw(icon("dataset"))}Upload CSV</a>
    </div>
    <span class="contextbar__sep" aria-hidden="true"></span>
    <div class="contextbar__group" title="Days processed by the replay engine">
      <span class="contextbar__label">Processed</span>
      <span class="contextbar__value">Day ${horizon} <span class="t-3">/ ${maxDay}</span></span>
      <span class="horizon" aria-hidden="true"><span class="horizon__processed" style="width:${processedPct.toFixed(1)}%"></span><span class="horizon__viewed" style="left:${viewedPct.toFixed(1)}%"></span></span>
    </div>
    <span class="contextbar__sep" aria-hidden="true"></span>
    <div class="contextbar__group">
      <span class="contextbar__label" id="viewing-label">Viewing</span>
      <div class="daystepper" role="group" aria-labelledby="viewing-label">
        <button type="button" data-action="day-prev" aria-label="Previous day" ${viewed <= 1 ? raw("disabled") : ""}>${raw(icon("prev"))}</button>
        <output aria-live="polite">${dayLabel(viewed, tsLabel)}</output>
        <button type="button" data-action="day-next" aria-label="Next day" ${viewed >= horizon ? raw("disabled") : ""}>${raw(icon("next"))}</button>
      </div>
      ${viewed < horizon ? html`<span class="chip" title="Historical view: only information available on this day is shown">As of Day ${viewed}</span>` : ""}
    </div>
    <span class="contextbar__spacer"></span>
    ${extra}`;
}
