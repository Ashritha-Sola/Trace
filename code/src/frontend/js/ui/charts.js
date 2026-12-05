// Hand-built responsive SVG charts. Colours are CSS variables (theme-aware), marks are thin, one y-axis per
// chart, recessive grid, crosshair + tooltip on hover. Every chart is drawn from backend values only.
import { esc } from "./dom.js";
import { hideTip, showTip } from "./overlay.js";

const M = { top: 12, right: 16, bottom: 26, left: 40 };

export function niceStep(span, target = 6) {
  const raw = span / Math.max(1, target);
  const p = 10 ** Math.floor(Math.log10(raw || 1));
  const n = raw / p;
  return (n <= 1 ? 1 : n <= 2 ? 2 : n <= 5 ? 5 : 10) * p;
}

export function ticks(min, max, target = 6, integer = false) {
  let step = niceStep(max - min, target);
  if (integer) step = Math.max(1, Math.round(step));
  const out = [];
  for (let v = Math.ceil(min / step) * step; v <= max + 1e-9; v += step) out.push(+v.toFixed(6));
  return out;
}

/** Wire a chart to its container: redraw on resize, pointer → crosshair + tooltip. */
function mountChart(el, draw) {
  let state = null;
  const render = () => {
    const w = Math.max(240, el.clientWidth);
    state = draw(w);
    el.innerHTML = state.svg;
    const svg = el.querySelector("svg");
    const cross = svg.querySelector(".chart__cross");
    svg.addEventListener("pointermove", (e) => {
      const r = svg.getBoundingClientRect();
      const hit = state.hit?.(e.clientX - r.left, e.clientY - r.top);
      if (!hit) { hideTip(); if (cross) cross.style.opacity = 0; return; }
      if (cross && hit.cx !== undefined) { cross.setAttribute("x1", hit.cx); cross.setAttribute("x2", hit.cx); cross.style.opacity = 1; }
      showTip(hit.tip, e.clientX, e.clientY);
      svg.style.cursor = hit.click ? "pointer" : "default";
    });
    svg.addEventListener("pointerleave", () => { hideTip(); if (cross) cross.style.opacity = 0; });
    svg.addEventListener("click", (e) => {
      const r = svg.getBoundingClientRect();
      state.hit?.(e.clientX - r.left, e.clientY - r.top)?.click?.();
    });
  };
  render();
  let last = el.clientWidth;
  const ro = new ResizeObserver(() => { if (Math.abs(el.clientWidth - last) > 2) { last = el.clientWidth; render(); } });
  ro.observe(el);
  return { destroy: () => { ro.disconnect(); hideTip(); } };
}

function xAxis(x, xs, h, fmt = (v) => v) {
  return xs.map((v) => `<g class="chart__tick" transform="translate(${x(v)},${h})"><line y2="4"/><text y="16" text-anchor="middle">${esc(fmt(v))}</text></g>`).join("");
}

function yGrid(y, ys, x0, x1, fmt) {
  return ys.map((v) => `<line class="chart__grid" x1="${x0}" x2="${x1}" y1="${y(v)}" y2="${y(v)}"/><text class="chart__ylabel" x="${x0 - 8}" y="${y(v) + 4}" text-anchor="end">${esc(fmt(v))}</text>`).join("");
}

function markerLine(x, m, top, bottom) {
  if (!m) return "";
  return `<line class="chart__marker" x1="${x(m.x)}" x2="${x(m.x)}" y1="${top}" y2="${bottom}"/><text class="chart__marker-label" x="${x(m.x) + 4}" y="${top + 10}">${esc(m.label || "")}</text>`;
}

/**
 * Line chart. series: [{ id, label, color, points: [{ x, y }] }]; thresholds: [{ y, label }];
 * dots(p, series) → CSS colour for a status-coloured point (optional).
 */
export function lineChart(el, { series, x: [x0, x1], y: [y0, y1], height = 220, thresholds = [], marker, yFmt = (v) => v, tip, dots, bands = [], onClick }) {
  return mountChart(el, (w) => {
    const iw = w - M.left - M.right;
    const ih = height - M.top - M.bottom;
    const span = Math.max(1, x1 - x0);
    const x = (v) => M.left + ((v - x0) / span) * iw;
    const y = (v) => M.top + ih - ((v - y0) / (y1 - y0 || 1)) * ih;
    const xs = ticks(x0, x1, Math.max(3, Math.floor(iw / 70)), true);
    const ys = ticks(y0, y1, 4);
    const paths = series.map((s) => {
      const segs = [];
      let cur = [];
      s.points.forEach((p, i) => {
        if (i && p.x - s.points[i - 1].x > 1) { segs.push(cur); cur = []; } // gap = hypothesis absent → break the line
        cur.push(p);
      });
      segs.push(cur);
      const d = segs.filter((g) => g.length).map((g) => g.map((p, i) => `${i ? "L" : "M"}${x(p.x).toFixed(1)},${y(p.y).toFixed(1)}`).join("")).join("");
      const pts = dots ? s.points.map((p) => `<circle cx="${x(p.x).toFixed(1)}" cy="${y(p.y).toFixed(1)}" r="3.2" style="fill:${dots(p, s)}" class="chart__dot"/>`).join("") : "";
      return `<path d="${d}" class="chart__line" style="stroke:${s.color}"${s.dash ? ` stroke-dasharray="${s.dash}"` : ""}/>${pts}`;
    }).join("");
    const bandEls = bands.map((b) => `<rect x="${M.left}" width="${iw}" y="${y(b.to)}" height="${Math.max(0, y(b.from) - y(b.to))}" style="fill:${b.color}" opacity="${b.opacity ?? 0.5}"/>`).join("");
    const th = thresholds.map((t) => `<line class="chart__threshold" x1="${M.left}" x2="${M.left + iw}" y1="${y(t.y)}" y2="${y(t.y)}"/><text class="chart__threshold-label" x="${M.left + iw - 4}" y="${y(t.y) - 4}" text-anchor="end">${esc(t.label)}</text>`).join("");
    const svg = `<svg class="chart" width="${w}" height="${height}" viewBox="0 0 ${w} ${height}" role="img" aria-label="${esc(series.map((s) => s.label).join(", "))}">
      ${bandEls}${yGrid(y, ys, M.left, M.left + iw, yFmt)}${th}
      <line class="chart__axis" x1="${M.left}" x2="${M.left + iw}" y1="${M.top + ih}" y2="${M.top + ih}"/>
      ${xAxis(x, xs, M.top + ih)}${markerLine(x, marker, M.top, M.top + ih)}
      ${paths}<line class="chart__cross" y1="${M.top}" y2="${M.top + ih}" style="opacity:0"/></svg>`;
    const hit = (px, py) => {
      if (px < M.left - 6 || px > M.left + iw + 6 || py < 0 || py > height) return null;
      const xv = Math.round(x0 + ((px - M.left) / iw) * span);
      const t = tip?.(xv);
      return t ? { cx: x(xv), tip: t, click: onClick ? () => onClick(xv) : null } : null;
    };
    return { svg, hit };
  });
}

/** Stacked columns (2px surface gap between segments). data: [{ x, values: { key: n } }]; stacks: [{ key, label, color }]. */
export function barChart(el, { data, stacks, x: [x0, x1], height = 180, marker, tip, onClick, yFmt = (v) => v }) {
  return mountChart(el, (w) => {
    const iw = w - M.left - M.right;
    const ih = height - M.top - M.bottom;
    const n = Math.max(1, x1 - x0 + 1);
    const slot = iw / n;
    const bw = Math.max(1.5, Math.min(18, slot - Math.max(1, slot * 0.28)));
    const cx = (v) => M.left + (v - x0 + 0.5) * slot;
    const max = Math.max(1, ...data.map((d) => stacks.reduce((s, k) => s + (Number(d.values[k.key]) || 0), 0)));
    const ys = ticks(0, max, 4, true);
    const top = Math.max(max, ys[ys.length - 1] || 1);
    const y = (v) => M.top + ih - (v / top) * ih;
    const bars = data.map((d) => {
      let acc = 0;
      return stacks.map((k) => {
        const v = Number(d.values[k.key]) || 0;
        if (!v) return "";
        const yTop = y(acc + v);
        const hgt = Math.max(1, y(acc) - yTop - (acc ? 2 : 0));
        acc += v;
        return `<rect x="${(cx(d.x) - bw / 2).toFixed(1)}" y="${yTop.toFixed(1)}" width="${bw.toFixed(1)}" height="${hgt.toFixed(1)}" rx="${Math.min(2, bw / 3)}" style="fill:${k.color}"/>`;
      }).join("");
    }).join("");
    const xs = ticks(x0, x1, Math.max(3, Math.floor(iw / 70)), true);
    const svg = `<svg class="chart" width="${w}" height="${height}" viewBox="0 0 ${w} ${height}" role="img" aria-label="${esc(stacks.map((s) => s.label).join(", "))} per day">
      ${yGrid(y, ys, M.left, M.left + iw, yFmt)}
      <line class="chart__axis" x1="${M.left}" x2="${M.left + iw}" y1="${M.top + ih}" y2="${M.top + ih}"/>
      ${xAxis(cx, xs, M.top + ih)}${markerLine(cx, marker, M.top, M.top + ih)}
      <line class="chart__cross chart__cross--band" y1="${M.top}" y2="${M.top + ih}" style="opacity:0;stroke-width:${Math.max(2, slot)}px"/>
      ${bars}</svg>`;
    const hit = (px) => {
      if (px < M.left || px > M.left + iw) return null;
      const xv = x0 + Math.floor((px - M.left) / slot);
      const t = tip?.(xv);
      return t ? { cx: cx(xv), tip: t, click: onClick ? () => onClick(xv) : null } : null;
    };
    return { svg, hit };
  });
}

/**
 * Swimlanes: one row per hypothesis, one cell per day it was assessed, coloured + patterned by status.
 * lanes: [{ id, label, sub, cells: [{ x, status, confidence }] }]
 */
export function swimlane(el, { lanes, x: [x0, x1], rowH = 26, labelW = 260, marker, tip, onClick, statusColor }) {
  return mountChart(el, (w) => {
    const left = Math.min(labelW, w * 0.4);
    const iw = w - left - M.right;
    const n = Math.max(1, x1 - x0 + 1);
    const slot = iw / n;
    const top = 22;
    const height = top + lanes.length * rowH + 8;
    const cx = (v) => left + (v - x0) * slot;
    const xs = ticks(x0, x1, Math.max(3, Math.floor(iw / 70)), true);
    const rows = lanes.map((l, i) => {
      const ry = top + i * rowH;
      const cells = l.cells.map((c) => `<rect x="${(cx(c.x) + 0.5).toFixed(1)}" y="${ry + 6}" width="${Math.max(1, slot - 1).toFixed(1)}" height="${rowH - 12}" rx="1.5" style="fill:${statusColor(c.status)}" opacity="${(0.45 + 0.55 * Math.min(1, Number(c.confidence) || 0)).toFixed(2)}"/>`).join("");
      return `<g class="lane" data-i="${i}"><rect class="lane__bg" x="0" y="${ry}" width="${w}" height="${rowH}"/>
        <text class="lane__label" x="8" y="${ry + rowH / 2 + 4}">${esc(trim(l.label, Math.floor((left - 70) / 6.6)))}</text>${l.sub ? `<text class="lane__sub" x="${left - 10}" y="${ry + rowH / 2 + 4}" text-anchor="end">${esc(l.sub)}</text>` : ""}${cells}</g>`;
    }).join("");
    const axis = xs.map((v) => `<g class="chart__tick" transform="translate(${cx(v) + slot / 2},${top - 6})"><text text-anchor="middle">${v}</text></g><line class="chart__grid" x1="${cx(v) + slot / 2}" x2="${cx(v) + slot / 2}" y1="${top}" y2="${height - 8}"/>`).join("");
    const mk = marker ? `<line class="chart__marker" x1="${cx(marker.x) + slot / 2}" x2="${cx(marker.x) + slot / 2}" y1="${top - 4}" y2="${height - 4}"/>` : "";
    const svg = `<svg class="chart chart--lanes" width="${w}" height="${height}" viewBox="0 0 ${w} ${height}" role="img" aria-label="Hypothesis lifespans by day">
      ${axis}${rows}${mk}<line class="chart__cross" y1="${top}" y2="${height - 8}" style="opacity:0"/></svg>`;
    const hit = (px, py) => {
      const i = Math.floor((py - top) / rowH);
      if (i < 0 || i >= lanes.length) return null;
      const xv = px >= left ? x0 + Math.floor((px - left) / slot) : null;
      const t = tip?.(lanes[i], xv);
      return t ? { cx: xv === null ? undefined : cx(xv) + slot / 2, tip: t, click: onClick ? () => onClick(lanes[i], xv) : null } : null;
    };
    return { svg, hit };
  });
}

function trim(s, n) {
  const t = String(s || "");
  return t.length > n ? `${t.slice(0, Math.max(1, n - 1))}…` : t;
}

/** Inline sparkline (no axes) for list rows; returns an SVG string. */
export function sparkline(values, { w = 72, h = 20, color = "var(--text-2)", y: [y0, y1] = [0, 1] } = {}) {
  if (!values.length) return "";
  const x = (i) => (values.length === 1 ? w / 2 : (i / (values.length - 1)) * (w - 2) + 1);
  const y = (v) => h - 2 - ((v - y0) / (y1 - y0 || 1)) * (h - 4);
  const d = values.map((v, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(v).toFixed(1)}`).join("");
  return `<svg class="spark" width="${w}" height="${h}" viewBox="0 0 ${w} ${h}" aria-hidden="true"><path d="${d}" fill="none" style="stroke:${color}" stroke-width="1.5" stroke-linejoin="round" stroke-linecap="round"/><circle cx="${x(values.length - 1)}" cy="${y(values[values.length - 1])}" r="2" style="fill:${color}"/></svg>`;
}

export const STATUS_COLOR = {
  emerging: "var(--risk-emerging)",
  ambiguous: "var(--risk-ambiguous)",
  unknown_pattern: "var(--risk-novel)",
  none: "var(--risk-suppressed)",
};
export const statusColor = (s) => STATUS_COLOR[s] || "var(--risk-suppressed)";
