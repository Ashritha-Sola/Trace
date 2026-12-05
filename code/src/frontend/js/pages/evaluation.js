// Evaluation Lab: scores the detector against ground-truth labels. Deliberately isolated from the analyst views:
// it runs a separate full replay on the server and never feeds labels back into assessments.
import { actions, endpoints } from "../api.js";
import { $, html, mount, raw } from "../ui/dom.js";
import { icon } from "../ui/icons.js";
import { score } from "../ui/format.js";
import { emptyState, errorState, kpi, panel, statusBadge } from "../ui/components.js";
import { confirmDialog, toast } from "../ui/overlay.js";
import { pageHeader } from "./common.js";

let last = null;
let lastCompare = null; // baselines/ablations across all labelled datasets (server-cached)

const KIND_LABEL = { baseline: "Baseline", model: "Full model", ablation: "Ablation" };

/** Methods × datasets: pass-rate bar, false-alert bar and a per-dataset detection cell, from GET /api/eval/compare. */
function comparison(res) {
  if (!res.methods?.length) return emptyState({ title: "No labelled datasets found", body: res.message || "", iconName: "eval" });
  const maxFalse = Math.max(1, ...res.methods.map((m) => m.false_alert_days));
  const cell = (r) => html`<td class="num"><span class="pass ${r.pass ? "pass--ok" : "pass--fail"}" title="${r.acceptable_window ? `Window Days ${r.acceptable_window[0]}–${r.acceptable_window[1]}` : "No risk present"} · ${r.false_alert_days} false alert-days">${raw(icon(r.pass ? "check" : "close"))}${r.detected_day ? `Day ${r.detected_day}` : r.acceptable_window ? "Missed" : "Quiet"}</span></td>`;
  return html`<div class="table-wrap"><table class="table cmp-table">
    <thead><tr><th>Method</th><th>Versions passed</th><th>False alert-days</th>${res.versions.map((v) => html`<th class="num t-mono" title="${v}"><span class="cmp-head">${v.split("/").pop()}</span></th>`)}</tr></thead>
    <tbody>${res.methods.map((m) => html`<tr class="${m.kind === "model" ? "row--emph" : ""}">
      <td><div class="t-title">${m.label}</div><div class="t-meta">${KIND_LABEL[m.kind] || m.kind}</div></td>
      <td><div class="cmp-bar"><i class="cmp-bar__fill cmp-bar__fill--ok" style="width:${((m.passed / Math.max(1, m.total)) * 100).toFixed(1)}%"></i></div><div class="t-meta t-num">${m.passed} of ${m.total}</div></td>
      <td><div class="cmp-bar"><i class="cmp-bar__fill cmp-bar__fill--bad" style="width:${((m.false_alert_days / maxFalse) * 100).toFixed(1)}%"></i></div><div class="t-meta t-num">${m.false_alert_days}</div></td>
      ${m.results.map(cell)}
    </tr>`)}</tbody></table></div>
    <p class="t-meta mt-4">${res.protocol}</p>`;
} // { key, result } — evaluation is expensive, keep the last run per dataset/size

function windowBar(r, maxDay) {
  const [a, b] = r.acceptable_window || [];
  const pct = (d) => `${((Math.max(0, d - 1) / Math.max(1, maxDay - 1)) * 100).toFixed(2)}%`;
  return html`<div class="winbar" role="img" aria-label="Acceptable window Days ${a}–${b}${r.detected_day ? `, detected Day ${r.detected_day}` : ", not detected"}">
    <span class="winbar__window" style="left:${pct(a)};width:calc(${pct(b)} - ${pct(a)} + 2px)"></span>
    ${r.detected_day ? html`<span class="winbar__hit ${r.pass ? "" : "winbar__hit--bad"}" style="left:${pct(r.detected_day)}"></span>` : ""}
  </div>`;
}

function results(res, maxDay) {
  if (!res.total_scenarios) return emptyState({ title: "No ground-truth labels for this dataset", body: res.message || "Load a dataset with evaluation labels from the Data Explorer to score the detector.", iconName: "eval" });
  const rate = res.pass_rate <= 1 ? res.pass_rate * 100 : res.pass_rate;
  return html`<section class="panel kpi-row mb-6">
      ${kpi({ label: "Pass rate", value: rate.toFixed(0), unit: "%", note: `${res.passed} of ${res.total_scenarios} scenarios` })}
      ${kpi({ label: "Passed", value: res.passed })}
      ${kpi({ label: "Failed", value: res.failed, tone: res.failed ? "emerging" : "" })}
      ${kpi({ label: "False emerging alerts", value: res.false_alerts, tone: res.false_alerts ? "emerging" : "" })}
    </section>
    ${panel({
      title: "Scenarios",
      subtitle: "Shaded band = acceptable detection window; marker = first matching detection",
      flush: true,
      body: html`<div class="table-wrap"><table class="table">
        <thead><tr><th>Result</th><th>Scenario</th><th>Expected</th><th>Detected</th><th class="col-window">Detection window · Days 1–${maxDay}</th><th class="num">Confidence</th><th class="num">Evidence coverage</th><th>Reason</th></tr></thead>
        <tbody>${res.results.map((r) => html`<tr>
          <td><span class="pass ${r.pass ? "pass--ok" : "pass--fail"}">${raw(icon(r.pass ? "check" : "close"))}${r.pass ? "Pass" : "Fail"}</span></td>
          <td class="cell-scn"><div class="t-title">${r.expected_risk || r.scenario_id}</div><div class="t-meta t-mono">${r.scenario_id}</div></td>
          <td>${statusBadge(r.expected_status)}</td>
          <td class="nowrap">${r.detected_day ? html`Day ${r.detected_day}${r.detected_risk && r.detected_risk !== r.expected_risk ? html`<div class="t-meta truncate cell-w">${r.detected_risk}</div>` : ""}` : html`<span class="t-3">—</span>`}</td>
          <td>${windowBar(r, maxDay)}<div class="t-meta t-num">Days ${r.acceptable_window?.[0]}–${r.acceptable_window?.[1]}</div></td>
          <td class="num">${score(r.confidence)}</td>
          <td class="num">${r.evidence_coverage === undefined ? "–" : `${(r.evidence_coverage * 100).toFixed(0)}%`}</td>
          <td class="cell-text t-2">${r.reason}</td>
        </tr>`)}</tbody></table></div>`,
    })}`;
}

export default {
  async render(root, ctx) {
    const key = `${ctx.payload.dataset_name}|${ctx.payload.total_records}|${ctx.maxDay}`;
    mount(root, html`<div class="page">
      ${pageHeader({
        overline: "Assurance · ground truth",
        title: "Evaluation Lab",
        subtitle: "Measures detection timing and false alerts against labelled scenarios. Labels are used only here and never influence the analyst workspaces.",
        actions: html`<button class="btn btn--secondary" data-noise ${ctx.horizon ? "" : raw("disabled")} title="Adds uncorrelated noise records to the live dataset to check the engine does not raise them">${raw(icon("alert"))}Inject noise</button>
          <button class="btn btn--primary" data-run>${raw(icon("play"))}${last?.key === key ? "Re-run evaluation" : "Run evaluation"}</button>`,
      })}
      <div class="banner mb-6">${raw(icon("info"))}<span>The evaluation replays <b>${ctx.payload.dataset_name || "the active dataset"}</b> from scratch in an isolated engine (all ${ctx.maxDay} days), so its results are independent of the day you are viewing and of reviewer decisions.</span></div>
      ${panel({
        title: "Baselines and ablations",
        subtitle: "The same records, observed-day release and scoring protocol for every method, on every labelled dataset (official versions, held-out and generated)",
        actions: html`<button class="btn btn--secondary btn--sm" data-compare>${raw(icon("play"))}${lastCompare ? "Refresh comparison" : "Run comparison"}</button>`,
        flush: true,
        body: html`<div id="cmp-host">${lastCompare ? comparison(lastCompare) : emptyState({ title: "Comparison not run yet", body: "Replays every labelled dataset once per method in isolated engines. The first run takes a minute or two; results are then cached on the server.", iconName: "eval" })}</div>`,
      })}
      <div class="mb-6"></div>
      <div id="ev-host">${last?.key === key ? results(last.result, ctx.maxDay) : emptyState({ title: "Evaluation not run yet", body: "Run it to score the detector on the active dataset. It can take a few seconds on large datasets.", iconName: "eval" })}</div>
    </div>`);

    root.addEventListener("click", async (e) => {
      const cmp = e.target.closest("[data-compare]");
      if (cmp) {
        cmp.disabled = true;
        cmp.innerHTML = '<span class="spinner"></span>Comparing…';
        const host = $("#cmp-host", root);
        host.setAttribute("aria-busy", "true");
        try {
          const t0 = performance.now();
          lastCompare = await endpoints.compare();
          mount(host, comparison(lastCompare));
          toast(`Comparison finished in ${((performance.now() - t0) / 1000).toFixed(1)} s.`, { tone: "success" });
        } catch (err) {
          mount(host, errorState({ title: "Comparison failed", body: err.message }));
        }
        host.removeAttribute("aria-busy");
        cmp.disabled = false;
        cmp.innerHTML = `${icon("play")}Refresh comparison`;
        return;
      }
      const run = e.target.closest("[data-run]");
      if (run) {
        run.disabled = true;
        run.innerHTML = '<span class="spinner"></span>Evaluating…';
        const host = $("#ev-host", root);
        host.setAttribute("aria-busy", "true");
        try {
          const t0 = performance.now();
          const res = await endpoints.evaluation();
          last = { key, result: res };
          mount(host, results(res, ctx.maxDay));
          toast(`Evaluation finished in ${((performance.now() - t0) / 1000).toFixed(1)} s.`, { tone: "success" });
        } catch (err) {
          mount(host, errorState({ title: "Evaluation failed", body: err.message }));
        }
        host.removeAttribute("aria-busy");
        run.disabled = false;
        run.innerHTML = `${icon("play")}Re-run evaluation`;
        return;
      }
      if (e.target.closest("[data-noise]")) {
        const ok = await confirmDialog({ title: "Inject uncorrelated noise?", body: html`<p>Adds synthetic, uncorrelated records to the <b>live</b> dataset on Day ${ctx.horizon} to verify they are not raised as emerging risks. The injection is written to the audit trail and remains until the dataset is reloaded.</p>`, confirm: "Inject noise", danger: true });
        if (!ok) return;
        try {
          const r = await actions.injectNoise(ctx.horizon);
          toast(r.message, { tone: "success" });
          await ctx.reload();
        } catch (err) { toast(`Noise injection failed: ${err.message}`, { tone: "error" }); }
      }
    });
    return null;
  },
};

