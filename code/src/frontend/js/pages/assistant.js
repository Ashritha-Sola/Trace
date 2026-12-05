// Assistant: multi-turn chat about the viewed day. Answers are grounded in the evidence store and pass the
// Citation Guard on the server; without a configured model the deterministic analyst guidance is returned.
import { actions, endpoints } from "../api.js";
import { $, html, mount, raw } from "../ui/dom.js";
import { icon } from "../ui/icons.js";
import { emptyState } from "../ui/components.js";
import { toast } from "../ui/overlay.js";
import { asOf, notStarted, pageHeader } from "./common.js";
import { openRecord } from "./shared.js";

const PROMPTS = [
  "What is emerging today and why?",
  "Which business objectives are exposed?",
  "What evidence argues against the top hypothesis?",
  "What should I verify next?",
];

// One conversation per dataset + viewed day, kept for the browser session only.
const threads = new Map();
const keyFor = (ctx) => `${ctx.payload.dataset_name}@${ctx.viewed}`;

function modeChip(res) {
  if (res.mode === "llm") return html`<span class="chip chip--active" title="Model ${res.model || ""}">AI model</span>`;
  if (res.mode === "deterministic_fallback") return html`<span class="chip" title="The model reply failed the Citation Guard, so the deterministic answer is shown">Guard fallback</span>`;
  return html`<span class="chip" title="No model configured: deterministic analysis of the evidence">Deterministic</span>`;
}

function bubble(m) {
  if (m.role === "user") return html`<div class="chat__msg chat__msg--user"><p>${m.content}</p></div>`;
  const r = m.meta || {};
  return html`<div class="chat__msg chat__msg--bot">
    <div class="row gap-3 mb-2">${modeChip(r)}${r.citation_verified === false ? html`<span class="flag" title="Unverified ids were removed: ${(r.rejected_ids || []).join(", ")}">Redacted ${(r.rejected_ids || []).length}</span>` : ""}</div>
    <p class="answer__text">${m.content}</p>
    ${(r.guidance_steps || []).length ? html`<ol class="steps mt-3">${r.guidance_steps.slice(0, 4).map((s) => html`<li>${s}</li>`)}</ol>` : ""}
    ${(r.citations || []).length ? html`<div class="row wrap gap-2 mt-3">${r.citations.slice(0, 16).map((c) => html`<button class="chip chip--mono chip--interactive" data-record="${c}">${c}</button>`)}</div>` : ""}
  </div>`;
}

function thread(msgs) {
  if (!msgs.length) return emptyState({ title: "Ask about this day", body: "Answers use only evidence known on the viewed day and cite the records they rely on. The assistant suggests; decisions stay with you.", iconName: "chat" });
  return html`${msgs.map(bubble)}`;
}

export default {
  async render(root, ctx) {
    if (!ctx.horizon) { mount(root, notStarted(ctx)); return null; }
    const key = keyFor(ctx);
    if (!threads.has(key)) threads.set(key, []);
    const msgs = threads.get(key);
    let cfg = null;
    try { cfg = await endpoints.assistantConfig(); } catch { /* shown as unknown */ }

    mount(root, html`<div class="page">
      ${pageHeader({
        overline: `As of ${asOf(ctx)}`,
        title: "Assistant",
        subtitle: "Plain-language questions about the evidence. Every answer is checked against the evidence store before it is shown.",
        actions: html`<span class="chip" title="Configure in Settings → Assistant">${cfg ? (cfg.mode === "llm" ? `Model · ${cfg.config.model}` : "Deterministic mode") : "Mode unknown"}</span>
          <button class="btn btn--ghost btn--sm" id="chat-clear" ${msgs.length ? "" : raw("disabled")}>Clear conversation</button>`,
      })}
      <section class="panel chat">
        <div class="chat__log" id="chat-log" aria-live="polite">${thread(msgs)}</div>
        <form class="chat__form" id="chat-form">
          <div class="row gap-2 wrap mb-3">${PROMPTS.map((p) => html`<button type="button" class="chip chip--interactive" data-prompt="${p}">${p}</button>`)}</div>
          <div class="row gap-3">
            <textarea class="input textarea grow" name="q" rows="2" maxlength="4000" placeholder="Ask about hypotheses, entities or records…  (Enter to send, Shift+Enter for a new line)" aria-label="Question"></textarea>
            <button class="btn btn--primary" id="chat-send">${raw(icon("ask"))}Send</button>
          </div>
        </form>
      </section>
    </div>`);

    const log = $("#chat-log", root);
    const form = $("#chat-form", root);
    const scroll = () => { log.scrollTop = log.scrollHeight; };
    scroll();

    const send = async (q) => {
      q = q.trim();
      if (!q) return;
      msgs.push({ role: "user", content: q });
      mount(log, html`${thread(msgs)}<div class="chat__msg chat__msg--bot"><span class="spinner"></span> Checking the evidence…</div>`);
      scroll();
      form.q.value = "";
      $("#chat-send", root).disabled = true;
      try {
        const history = msgs.map(({ role, content }) => ({ role, content }));
        const res = await actions.chat({ messages: history, day: ctx.viewed });
        msgs.push({ role: "assistant", content: res.answer, meta: res });
      } catch (err) {
        msgs.pop();
        toast(`Assistant unavailable: ${err.message}`, { tone: "error" });
      }
      if (!ctx.isCurrent()) return;
      mount(log, thread(msgs));
      $("#chat-send", root).disabled = false;
      $("#chat-clear", root).disabled = !msgs.length;
      scroll();
      form.q.focus();
    };

    form.addEventListener("submit", (e) => { e.preventDefault(); send(form.q.value); });
    form.q.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(form.q.value); } });
    root.addEventListener("click", (e) => {
      const pr = e.target.closest("[data-prompt]");
      if (pr) return send(pr.dataset.prompt);
      const rec = e.target.closest("[data-record]");
      if (rec) return openRecord(rec.dataset.record, ctx);
      if (e.target.closest("#chat-clear")) { msgs.length = 0; mount(log, thread(msgs)); e.target.closest("#chat-clear").disabled = true; }
    });
    return null;
  },
};
