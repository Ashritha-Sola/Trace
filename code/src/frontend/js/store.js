// Application state + request caches. Day payloads for days ≤ the processing horizon are read-only snapshots,
// so they are cached until something changes the engine (replay, dataset, review, noise).
import { endpoints } from "./api.js";

export const store = {
  horizon: 0,      // backend replay clock (days processed)
  maxDay: 0,
  dataset: "",
  totalRecords: 0,
  viewed: 0,       // day being viewed (≤ horizon)
  payload: null,   // /api/day/{viewed}
  generation: 0,   // bumps whenever engine state changes → caches invalid
};

const dayCache = new Map();
const histCache = new Map();
const insightsCache = new Map();

export function invalidate() {
  dayCache.clear();
  histCache.clear();
  insightsCache.clear();
  store.generation += 1;
}

function memo(cache, key, fn) {
  if (!cache.has(key)) cache.set(key, fn().catch((e) => { cache.delete(key); throw e; }));
  return cache.get(key);
}

/** Never requests a day beyond the horizon: GET /api/day/{d>clock} would advance the backend clock. */
export function loadDay(day) {
  const d = Math.max(0, Math.min(day, store.horizon));
  return memo(dayCache, d, () => endpoints.day(d));
}

export function loadHistory(id, day) {
  return memo(histCache, `${id}@${day}`, () => endpoints.hypothesisHistory(id, day));
}

export function loadInsights(day) {
  return memo(insightsCache, day, () => endpoints.insights(day));
}

/** Sync clock + dataset from any payload that carries them (state, day, replay actions). */
export function absorb(p) {
  if (!p) return;
  if (Number.isFinite(p.current_day)) store.horizon = p.current_day;
  if (Number.isFinite(p.max_day)) store.maxDay = p.max_day;
  if (p.dataset_name !== undefined) store.dataset = p.dataset_label || p.dataset_name;
  if (Number.isFinite(p.total_records)) store.totalRecords = p.total_records;
}

/** Bounded-concurrency map, used to fetch per-day snapshots without flooding the server. */
export async function pool(items, limit, fn, onProgress) {
  const out = new Array(items.length);
  let next = 0;
  let done = 0;
  const worker = async () => {
    while (next < items.length) {
      const i = next++;
      out[i] = await fn(items[i], i);
      done += 1;
      onProgress?.(done, items.length);
    }
  };
  await Promise.all(Array.from({ length: Math.min(limit, items.length) }, worker));
  return out;
}
