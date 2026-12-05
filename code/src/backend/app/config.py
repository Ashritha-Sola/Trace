"""Configuration loader for Trace.

Environment variables use the TRACE_ prefix. The legacy RISK_RADAR_ names are still honoured as
fallbacks so existing deployments and scripts keep working after the rename.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field


def env(name: str, default: Any = None) -> Any:
    """TRACE_<name>, then legacy RISK_RADAR_<name>, then default."""
    for prefix in ("TRACE_", "RISK_RADAR_"):
        val = os.getenv(prefix + name)
        if val not in (None, ""):
            return val
    return default


def env_bool(name: str, default: bool) -> bool:
    raw = env(name)
    if raw is None:
        return default
    return str(raw).strip().lower() in {"1", "true", "yes", "on"}


BASE_DIR = Path(__file__).resolve().parents[2]
CONFIG_DIR = Path(env("CONFIG_DIR", BASE_DIR / "config"))
DATA_DIR = Path(env("DATA_DIR", BASE_DIR / "data"))
STATE_DIR = Path(env("STATE_DIR", BASE_DIR / ".state"))


class ThresholdConfig(BaseModel):
    rolling_window_days: int = 7
    weights: dict[str, float] = Field(
        default_factory=lambda: {
            "volume": 0.22,
            "source_diversity": 0.22,
            "severity_trend": 0.18,
            "persistence": 0.18,
            "graph_connectedness": 0.12,
            "acceleration": 0.08,
        }
    )
    thresholds: dict[str, float] = Field(
        default_factory=lambda: {
            "emerging_threshold": 0.65,
            "ambiguous_threshold": 0.38,
            "semantic_similarity_min": 0.18,
            "min_source_diversity": 2,
            "min_persistence_days": 2,
            "min_cluster_records": 3,
        }
    )
    penalties: dict[str, float] = Field(
        default_factory=lambda: {
            "contradiction_weight": 0.35,
            "incompleteness_weight": 0.25,
            "delay_weight": 0.15,
        }
    )
    novelty: dict[str, float] = Field(
        default_factory=lambda: {
            "min_community_size": 3,
            "min_confidence": 0.25,
        }
    )
    # Score-shaping constants of the temporal engine (saturation points, gates, ratios).
    scoring: dict[str, float] = Field(default_factory=dict)
    # Graph construction / community-detection constants.
    graph: dict[str, float] = Field(default_factory=dict)

    def s(self, key: str, default: float) -> float:
        """Scoring constant with a documented default (defaults mirror config/thresholds.yaml)."""
        return float(self.scoring.get(key, default))

    def g(self, key: str, default: float) -> float:
        return float(self.graph.get(key, default))


class AppSettings(BaseModel):
    base_dir: Path = BASE_DIR
    config_dir: Path = CONFIG_DIR
    data_dir: Path = DATA_DIR
    state_dir: Path = STATE_DIR
    audit_log_path: Path = Field(default_factory=lambda: Path(env("AUDIT_LOG", STATE_DIR / "audit_log.jsonl")))
    seeded_records_path: Path = Field(
        default_factory=lambda: Path(env("SEEDED_RECORDS", STATE_DIR / "seeded_records.jsonl"))
    )
    ground_truth_path: Path = Field(default_factory=lambda: Path(env("GROUND_TRUTH", STATE_DIR / "ground_truth.json")))
    entities_path: Path = Field(default_factory=lambda: Path(env("ENTITIES", STATE_DIR / "entities.json")))
    dataset_meta_path: Path = Field(default_factory=lambda: Path(env("DATASET_META", STATE_DIR / "dataset_meta.json")))

    # --- AI assistant (secrets only ever come from the environment; never stored or returned by the API)
    llm_api_key: str | None = Field(default_factory=lambda: os.getenv("LLM_API_KEY") or os.getenv("OPENAI_API_KEY"))
    llm_base_url: str | None = Field(default_factory=lambda: os.getenv("LLM_BASE_URL") or None)
    llm_model: str | None = Field(default_factory=lambda: os.getenv("LLM_MODEL") or None)
    embedding_model_name: str = Field(default_factory=lambda: os.getenv("EMBEDDING_MODEL", "all-MiniLM-L6-v2"))

    # --- Database: PostgreSQL in deployment (DATABASE_URL); SQLite file in the state dir otherwise
    database_url: str = Field(
        default_factory=lambda: os.getenv("DATABASE_URL") or f"sqlite:///{(STATE_DIR / 'trace.db').as_posix()}"
    )

    # --- Authentication
    auth_enabled: bool = Field(default_factory=lambda: env_bool("AUTH_ENABLED", True))
    allow_registration: bool = Field(default_factory=lambda: env_bool("ALLOW_REGISTRATION", False))
    session_hours: float = Field(default_factory=lambda: float(env("SESSION_HOURS", 12)))
    password_iterations: int = Field(default_factory=lambda: int(env("PASSWORD_ITERATIONS", 600_000)))
    admin_username: str | None = Field(default_factory=lambda: env("ADMIN_USERNAME"))
    admin_password: str | None = Field(default_factory=lambda: env("ADMIN_PASSWORD"))
    cookie_secure: bool = Field(default_factory=lambda: env_bool("COOKIE_SECURE", False))

    # --- HTTP
    cors_origins: list[str] = Field(
        default_factory=lambda: [o.strip() for o in str(env("CORS_ORIGINS", "")).split(",") if o.strip()]
    )
    max_upload_mb: float = Field(default_factory=lambda: float(env("MAX_UPLOAD_MB", 200)))


def load_yaml(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    with path.open("r", encoding="utf-8") as fh:
        data = yaml.safe_load(fh)
    return data if isinstance(data, dict) else {}


def load_threshold_config(path: Path | None = None) -> ThresholdConfig:
    target = path or (CONFIG_DIR / "thresholds.yaml")
    raw = load_yaml(target)
    return ThresholdConfig(**raw) if raw else ThresholdConfig()


def load_column_mapping(path: Path | None = None) -> dict[str, Any]:
    target = path or (CONFIG_DIR / "column_mapping.yaml")
    return load_yaml(target)


def load_signal_config(path: Path | None = None) -> dict[str, Any]:
    """Raw-feed signal extraction cutoffs (config/signal_extraction.yaml)."""
    return load_yaml(path or (CONFIG_DIR / "signal_extraction.yaml"))


def load_failure_modes(path: Path | None = None) -> dict[str, str]:
    """Failure-mode taxonomy {name: descriptive keywords} (config/failure_modes.yaml)."""
    raw = load_yaml(path or (CONFIG_DIR / "failure_modes.yaml"))
    modes = raw.get("failure_modes", raw)
    return {str(k): str(v) for k, v in modes.items()} if isinstance(modes, dict) else {}


def load_assistant_config(path: Path | None = None) -> dict[str, Any]:
    """AI assistant defaults (config/assistant.yaml); runtime overrides are stored in the database."""
    return load_yaml(path or (CONFIG_DIR / "assistant.yaml"))


def get_settings() -> AppSettings:
    settings = AppSettings()
    settings.state_dir.mkdir(parents=True, exist_ok=True)
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    return settings
