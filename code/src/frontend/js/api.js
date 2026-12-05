// Thin API client: JSON in/out, timeouts, typed errors carrying the backend's `detail`.

export class ApiError extends Error {
  constructor(status, detail, path) {
    super(typeof detail === "string" ? detail : detail?.message || `HTTP ${status}`);
    this.status = status;
    this.detail = detail;
    this.path = path;
  }
}

export async function api(path, { method = "GET", body, timeoutMs = 60000, params } = {}) {
  const url = new URL(path, window.location.origin);
  Object.entries(params || {}).forEach(([k, v]) => v !== undefined && v !== null && url.searchParams.set(k, v));
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), timeoutMs);
  try {
    const res = await fetch(url, {
      method,
      headers: body ? { "Content-Type": "application/json" } : undefined,
      body: body ? JSON.stringify(body) : undefined,
      signal: ctrl.signal,
    });
    const data = await res.json().catch(() => null);
    if (!res.ok) throw new ApiError(res.status, data?.detail ?? res.statusText, path);
    return data;
  } catch (err) {
    if (err.name === "AbortError") throw new ApiError(0, "The server took too long to respond.", path);
    if (err instanceof ApiError) throw err;
    throw new ApiError(0, "Cannot reach the Risk Radar service.", path);
  } finally {
    clearTimeout(timer);
  }
}

/** Read-only endpoints used by the workspaces (no clock side effects for day ≤ current). */
export const endpoints = {
  state: () => api("/api/state"),
  day: (d, reviewAsOf) => api(`/api/day/${d}`, { params: { review_as_of: reviewAsOf } }),
  hypothesisHistory: (id, day) => api(`/api/hypotheses/${encodeURIComponent(id)}/history`, { params: { day } }),
  records: (params) => api("/api/records", { params }),
  entity: (id, day) => api(`/api/entities/${encodeURIComponent(id)}`, { params: { day } }),
  datasets: () => api("/api/datasets"),
  reviews: (day) => api("/api/reviews", { params: { day } }),
  health: () => api("/api/health"),
  insights: (day, reviewAsOf) => api("/api/insights", { params: { day, review_as_of: reviewAsOf } }),
  insight: (id, reviewAsOf) => api(`/api/insights/${encodeURIComponent(id)}`, { params: { review_as_of: reviewAsOf } }),
  audit: (limit, eventType) => api("/api/audit", { params: { limit, event_type: eventType } }),
  verifyAudit: () => api("/api/audit/verify"),
  evaluation: () => api("/api/eval", { timeoutMs: 300000 }),
};

/** State-changing actions. Each one is explicit, user-initiated and confirmed in the UI where destructive. */
export const actions = {
  review: (id, body) => api(`/api/insights/${encodeURIComponent(id)}/review`, { method: "POST", body }),
  explain: (body) => api("/api/bot/explain", { method: "POST", body }),
  ask: (question, day) => api("/api/qa", { method: "POST", body: { question, day } }),
  step: () => api("/api/replay/step", { method: "POST" }),
  runAll: () => api("/api/replay/run-all", { method: "POST", timeoutMs: 300000 }),
  reset: () => api("/api/replay/reset", { method: "POST" }),
  selectDataset: (datasetId, runAll) => api("/api/datasets/select", { method: "POST", body: { dataset_id: datasetId, run_all: runAll }, timeoutMs: 300000 }),
  injectNoise: (day) => api("/api/noise/inject", { method: "POST", params: { day } }),
  async upload(file, runAll = true) {
    const url = new URL("/api/seed/upload", window.location.origin);
    url.searchParams.set("clear_existing", "true");
    url.searchParams.set("run_all", String(runAll));
    const fd = new FormData();
    fd.append("file", file);
    let res;
    try { res = await fetch(url, { method: "POST", body: fd }); } catch { throw new ApiError(0, "Cannot reach the Risk Radar service.", url.pathname); }
    const data = await res.json().catch(() => null);
    if (!res.ok) throw new ApiError(res.status, data?.detail ?? res.statusText, url.pathname);
    return data;
  },
};
