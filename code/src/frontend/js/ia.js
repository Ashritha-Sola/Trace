// Information architecture: the analyst workflow mapped to workspaces and the verified backend endpoints.
// Single source of truth for navigation, routing (Stage 3) and the design-system reference.

export const WORKFLOW = ["Monitor", "Discover", "Prioritize", "Investigate", "Challenge", "Decide", "Track"];

export const WORKSPACES = [
  {
    id: "overview", label: "Overview", icon: "overview", group: "Monitor", route: "#/overview",
    stages: ["Monitor"],
    purpose: "Enterprise posture on the viewed day: what is emerging, which objectives are exposed, what changed.",
    endpoints: ["GET /api/state", "GET /api/day/{d}"],
  },
  {
    id: "inbox", label: "Risk Inbox", icon: "inbox", group: "Monitor", route: "#/inbox",
    stages: ["Discover", "Prioritize"],
    purpose: "Prioritised hypotheses for the viewed day with status, confidence and review state.",
    endpoints: ["GET /api/insights?day&status&review_as_of"],
  },
  {
    id: "investigate", label: "Investigation", icon: "investigate", group: "Analyse", route: "#/investigate/{hypothesis_id}",
    stages: ["Investigate", "Challenge", "Decide"],
    purpose: "One hypothesis: evidence, counter-evidence, contributions, open questions, history and the review decision.",
    endpoints: ["GET /api/hypotheses/{id}/history", "GET /api/insights/{id}", "GET /api/records", "POST /api/insights/{id}/review", "POST /api/bot/explain"],
  },
  {
    id: "graph", label: "Knowledge Graph", icon: "graph", group: "Analyse", route: "#/graph",
    stages: ["Investigate", "Challenge"],
    purpose: "Entities and relationships as of the viewed day, with provenance and blast radius.",
    endpoints: ["GET /api/day/{d} → abstract_map", "GET /api/entities/{id}?day"],
  },
  {
    id: "temporal", label: "Temporal", icon: "temporal", group: "Analyse", route: "#/temporal",
    stages: ["Track"],
    purpose: "How signals and hypotheses evolved across the replay, day by day.",
    endpoints: ["GET /api/state → timeline", "GET /api/hypotheses/{id}/history"],
  },
  {
    id: "assistant", label: "Assistant", icon: "chat", group: "Analyse", route: "#/assistant",
    stages: ["Investigate", "Challenge"],
    purpose: "Ask questions about the viewed day in plain language; every answer cites evidence and passes the Citation Guard.",
    endpoints: ["POST /api/assistant/chat"],
  },
  {
    id: "data", label: "Data Explorer", icon: "data", group: "Evidence", route: "#/data",
    stages: ["Investigate"],
    purpose: "Records available up to the viewed day, and the datasets that can be loaded.",
    endpoints: ["GET /api/records", "GET /api/datasets", "POST /api/datasets/select"],
  },
  {
    id: "assurance", label: "Decisions & Audit", icon: "audit", group: "Evidence", route: "#/assurance",
    stages: ["Decide", "Track"],
    purpose: "Reviewer decisions (two-clock, retrospective labelled) and the hash-chained audit trail.",
    endpoints: ["GET /api/reviews?day", "GET /api/audit", "GET /api/audit/verify"],
  },
  {
    id: "evaluation", label: "Evaluation Lab", icon: "eval", group: "Assurance", route: "#/evaluation",
    stages: [],
    purpose: "Ground-truth scoring of the detector. Kept apart from runtime analysis; labels never feed the analyst views.",
    endpoints: ["GET /api/eval"],
  },
  {
    id: "settings", label: "Settings", icon: "settings", group: "Admin", route: "#/settings",
    stages: [],
    purpose: "Your account, user management and the AI assistant configuration (model, endpoint, prompts, guard mode).",
    endpoints: ["GET /api/auth/status", "POST /api/auth/password", "POST /api/auth/register", "GET|PUT|DELETE /api/assistant/config", "POST /api/assistant/test"],
  },
];

export const GROUPS = [...new Set(WORKSPACES.map((w) => w.group))];

export function workspaceFor(stage) {
  return WORKSPACES.filter((w) => w.stages.includes(stage));
}
