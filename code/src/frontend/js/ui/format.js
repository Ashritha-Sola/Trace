// Pure formatting + vocabulary helpers (no DOM). Labels mirror backend enums exactly.

export const STATUS = {
  emerging: { label: "Emerging", tone: "emerging", glyph: "triangle", rank: 0 },
  ambiguous: { label: "Ambiguous", tone: "ambiguous", glyph: "diamond", rank: 1 },
  unknown_pattern: { label: "Novel pattern", tone: "novel", glyph: "hexagon", rank: 2 },
  none: { label: "Not raised", tone: "suppressed", glyph: "circle-open", rank: 3 },
  normal: { label: "Normal", tone: "normal", glyph: "circle", rank: 4 },
};

export const REVIEW = {
  pending: "Awaiting review",
  monitoring: "Monitoring",
  resolved: "Resolved",
  not_faulty: "Not faulty",
  accepted: "Accepted",
  dismissed: "Dismissed",
  escalated: "Escalated",
};

export const NODE_TYPES = {
  application: { label: "Application / service", short: "App" },
  process: { label: "Business process", short: "Process" },
  control: { label: "Control", short: "Control" },
  objective: { label: "Business objective", short: "Objective" },
  risk_theme: { label: "Risk theme", short: "Theme" },
  failure_mode: { label: "Failure mode", short: "Failure" },
  business_unit: { label: "Business unit", short: "BU" },
};

export const PROVENANCE = {
  reference: { label: "Reference", hint: "Declared in the entity catalogue" },
  observed: { label: "Observed", hint: "Stated directly by a record" },
  derived: { label: "Derived", hint: "Co-occurrence across records, with lineage" },
  inferred: { label: "Inferred", hint: "Semantic / structural similarity" },
};

export const statusMeta = (s) => STATUS[s] || { label: s ? String(s) : "Unknown", tone: "suppressed", glyph: "circle-open", rank: 9 };
export const reviewLabel = (r) => REVIEW[r] || (r ? String(r) : REVIEW.pending);

/** Confidence scores are 0–1 in the backend; shown with two decimals, never as invented percentages. */
export function score(v) {
  const n = Number(v);
  return Number.isFinite(n) ? n.toFixed(2) : "–";
}

export function signed(v, digits = 2) {
  const n = Number(v);
  if (!Number.isFinite(n)) return "–";
  const s = n.toFixed(digits);
  return n > 0 ? `+${s}` : n < 0 ? `−${s.slice(1)}` : s;
}

export function int(v) {
  const n = Number(v);
  return Number.isFinite(n) ? Math.round(n).toLocaleString("en-US") : "–";
}

export function bytes(n) {
  const v = Number(n);
  if (!Number.isFinite(v) || v < 0) return "–";
  if (v < 1024) return `${v} B`;
  const units = ["KB", "MB", "GB"];
  let x = v / 1024;
  let i = 0;
  while (x >= 1024 && i < units.length - 1) { x /= 1024; i += 1; }
  return `${x < 10 ? x.toFixed(1) : Math.round(x)} ${units[i]}`;
}

/** "Day 47 · 2025-02-16" when the backend provides a real date label, otherwise "Day 47". */
export function dayLabel(day, tsLabel) {
  if (day === null || day === undefined) return "–";
  if (Number(day) === 0) return "Pre-replay";
  const d = `Day ${day}`;
  return tsLabel && /^\d{4}-\d{2}-\d{2}/.test(tsLabel) ? `${d} · ${tsLabel.slice(0, 10)}` : d;
}

export function featureLabel(key) {
  return {
    volume: "Volume",
    source_diversity: "Source diversity",
    severity_trend: "Severity trend",
    persistence: "Persistence",
    graph_connectedness: "Graph connectedness",
    acceleration: "Acceleration",
    contradiction_penalty: "Contradiction",
    incompleteness_penalty: "Incomplete data",
    delay_penalty: "Reporting delay",
  }[key] || key.replace(/_/g, " ");
}

/** Sort insights the way the backend prioritises them: status rank, then confidence desc. */
export function byPriority(a, b) {
  return statusMeta(a.status).rank - statusMeta(b.status).rank || b.confidence - a.confidence;
}
