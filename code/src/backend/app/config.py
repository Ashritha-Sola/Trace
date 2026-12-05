"""Configuration loader for Risk Radar."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field


BASE_DIR = Path(__file__).resolve().parents[2]
CONFIG_DIR = BASE_DIR / "config"
DATA_DIR = Path(os.getenv("RISK_RADAR_DATA_DIR", BASE_DIR / "data"))
STATE_DIR = Path(os.getenv("RISK_RADAR_STATE_DIR", BASE_DIR / ".state"))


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
    # Challenge-folder adapter: days used to learn the per-(service, hour, weekday) baseline
    adapter: dict[str, float] = Field(default_factory=lambda: {"baseline_days": 33})
    novelty: dict[str, float] = Field(
        default_factory=lambda: {
            "min_community_size": 3,
            "min_confidence": 0.25,
        }
    )


class AppSettings(BaseModel):
    base_dir: Path = BASE_DIR
    config_dir: Path = CONFIG_DIR
    data_dir: Path = DATA_DIR
    state_dir: Path = STATE_DIR
    audit_log_path: Path = Field(
        default_factory=lambda: Path(
            os.getenv("RISK_RADAR_AUDIT_LOG", STATE_DIR / "audit_log.jsonl")
        )
    )
    seeded_records_path: Path = Field(
        default_factory=lambda: Path(
            os.getenv("RISK_RADAR_SEEDED_RECORDS", STATE_DIR / "seeded_records.jsonl")
        )
    )
    ground_truth_path: Path = Field(
        default_factory=lambda: Path(
            os.getenv("RISK_RADAR_GROUND_TRUTH", STATE_DIR / "ground_truth.json")
        )
    )
    entities_path: Path = Field(
        default_factory=lambda: Path(
            os.getenv("RISK_RADAR_ENTITIES", STATE_DIR / "entities.json")
        )
    )
    dataset_meta_path: Path = Field(
        default_factory=lambda: Path(
            os.getenv("RISK_RADAR_DATASET_META", STATE_DIR / "dataset_meta.json")
        )
    )
    llm_api_key: str | None = Field(default_factory=lambda: os.getenv("OPENAI_API_KEY") or os.getenv("LLM_API_KEY"))
    llm_base_url: str = Field(default_factory=lambda: os.getenv("LLM_BASE_URL", "https://api.openai.com/v1"))
    llm_model: str = Field(default_factory=lambda: os.getenv("LLM_MODEL", "gpt-4o-mini"))
    embedding_model_name: str = Field(default_factory=lambda: os.getenv("EMBEDDING_MODEL", "all-MiniLM-L6-v2"))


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


def get_settings() -> AppSettings:
    settings = AppSettings()
    settings.state_dir.mkdir(parents=True, exist_ok=True)
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    return settings
