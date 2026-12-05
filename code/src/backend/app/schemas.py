"""Canonical Pydantic schemas for Risk Radar (UC04 Temporal Emergence)."""

from __future__ import annotations

from typing import Any, Literal
from pydantic import BaseModel, Field


ArtifactType = Literal[
    "issue",
    "ore",
    "incident",
    "control_failure",
    "defect",
    "kri",
]

InsightStatus = Literal["emerging", "ambiguous", "unknown_pattern", "none"]
ReviewDecision = Literal[
    "pending",
    "monitoring",
    "resolved",
    "not_faulty",
    "accepted",
    "dismissed",
    "escalated",
]


class EntityMetadata(BaseModel):
    """Optional catalogue metadata for services, applications, processes, controls, and objectives."""

    id: str
    type: str = "application"
    name: str | None = None
    criticality: str = "medium"
    serves: list[str] = Field(default_factory=list)
    depends_on: list[str] = Field(default_factory=list)
    supports: list[str] = Field(default_factory=list)
    # Any other declared reference relationship: [{"target": id, "relation": "monitors"}, ...]
    relations: list[dict[str, str]] = Field(default_factory=list)
    extra: dict[str, Any] = Field(default_factory=dict)


class Record(BaseModel):
    """Canonical normalized risk/operational signal record."""

    id: str
    type: ArtifactType
    ts: str
    day: int = 1
    text: str
    severity: float = 2.0
    app: str | None = None
    control: str | None = None
    process: str | None = None
    bu: str | None = None
    objective: str | None = None
    failure_mode: str | None = None
    risk_theme: str | None = None
    # scenario labels are evaluation-only: never kept on runtime records (ISS-09)
    status: str | None = None
    contradicts: str | None = None
    completeness: float = 1.0
    delayed: bool = False
    extra: dict[str, Any] = Field(default_factory=dict)


class ConfidenceBreakdown(BaseModel):
    volume: float = 0.0
    source_diversity: float = 0.0
    severity_trend: float = 0.0
    persistence: float = 0.0
    graph_connectedness: float = 0.0
    acceleration: float = 0.0
    contradiction_penalty: float = 0.0
    incompleteness_penalty: float = 0.0
    delay_penalty: float = 0.0


class TimelineEvent(BaseModel):
    day: int
    ts: str
    record_id: str
    type: str
    severity: float
    summary: str
    entities: list[str] = Field(default_factory=list)


class GraphPathStep(BaseModel):
    source: str
    target: str
    relation: str


class Insight(BaseModel):
    """Explainable, human-reviewable emerging-risk insight."""

    id: str
    status: InsightStatus
    risk: str
    day: int
    cluster_id: str
    confidence: float
    confidence_breakdown: ConfidenceBreakdown
    entities: list[str] = Field(default_factory=list)
    evidence: list[str] = Field(default_factory=list)
    evidence_count: int = 0
    graph_path: list[list[str]] = Field(default_factory=list)
    graph_path_detailed: list[GraphPathStep] = Field(default_factory=list)
    timeline: list[TimelineEvent] = Field(default_factory=list)
    open_questions: list[str] = Field(default_factory=list)
    counter_evidence: list[str] = Field(default_factory=list)
    detection_window: str | None = None
    why_it_matters: str | None = None
    suggested_next_step: str | None = None
    why_not: str | None = None
    trajectory_projection: str | None = None
    blast_radius: list[str] = Field(default_factory=list)
    objectives_exposed: list[str] = Field(default_factory=list)
    narrative: str = ""
    citation_verified: bool = True
    novelty: bool = False
    review_status: ReviewDecision = "pending"
    review_notes: list[dict[str, Any]] = Field(default_factory=list)
    # Investigation identity: stable across consecutive days while evidence continues (assigned by the replay engine)
    hypothesis_id: str = ""
    review_basis: Literal["direct", "carried_forward"] | None = None
    reviewed_insight_id: str | None = None
    review_retrospective: bool = False  # effective review was made on a later replay day than the assessment


class GraphDiff(BaseModel):
    day: int
    added_nodes: list[dict[str, Any]] = Field(default_factory=list)
    added_edges: list[dict[str, Any]] = Field(default_factory=list)
    cluster_growth: dict[str, int] = Field(default_factory=dict)
    total_nodes: int = 0
    total_edges: int = 0


class GroundTruthEntry(BaseModel):
    scenario_id: str
    expected_risk: str
    expected_status: InsightStatus = "emerging"
    required_evidence: list[str] = Field(default_factory=list)
    earliest_day: int = 1
    latest_day: int = 30
    affected_entities: list[str] = Field(default_factory=list)


class AuditEntry(BaseModel):
    seq: int
    timestamp: str
    event_type: str
    day: int | None = None
    actor: str = "system"
    payload: dict[str, Any] = Field(default_factory=dict)
    prev_hash: str
    hash: str


class AuditVerificationResult(BaseModel):
    valid: bool
    entries_checked: int
    broken_at_seq: int | None = None
    message: str


class ReviewActionRequest(BaseModel):
    decision: Literal[
        "monitoring",
        "resolved",
        "not_faulty",
        "accepted",
        "dismissed",
        "escalated",
    ]
    reviewer: str = Field(default="risk_analyst", max_length=80)
    rationale: str = Field(default="", max_length=2000)


class QARequest(BaseModel):
    question: str = Field(max_length=1000)
    day: int | None = None


class BotExplainRequest(BaseModel):
    entity_id: str | None = None
    insight_id: str | None = None
    question: str | None = None
    day: int | None = None


class SeedPayload(BaseModel):
    dataset_name: str = "Default Dataset"
    records: list[dict[str, Any]]
    entities: list[dict[str, Any]] = Field(default_factory=list)
    ground_truth: list[dict[str, Any]] = Field(default_factory=list)
    clear_existing: bool = True
