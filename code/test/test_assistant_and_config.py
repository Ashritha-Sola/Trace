"""AI assistant configuration + grounded chat, and config-driven (non-hardcoded) signal extraction."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app import main
from backend.app.assistant import AssistantService, ConfigError, validate_overrides
from backend.app.challenge_adapter import baseline_end_day, load_challenge_folder
from backend.app.config import AppSettings, load_signal_config, load_threshold_config
from backend.app.db import Database
from backend.app.narrator import GroundedNarrator
from backend.app.replay import ReplayEngine

MAIN = Path(__file__).resolve().parents[1] / "src" / "data" / "datasets" / "main"


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    settings = AppSettings(
        state_dir=tmp_path,
        audit_log_path=tmp_path / "audit.jsonl",
        seeded_records_path=tmp_path / "records.jsonl",
        ground_truth_path=tmp_path / "gt.json",
        entities_path=tmp_path / "entities.json",
        dataset_meta_path=tmp_path / "meta.json",
        auth_enabled=False,
        llm_api_key=None,
    )
    db = Database(f"sqlite:///{(tmp_path / 'asst.db').as_posix()}")
    asst = AssistantService(settings, db=db)
    monkeypatch.setattr(main, "settings", settings)
    monkeypatch.setattr(main, "db", db)
    monkeypatch.setattr(main, "assistant", asst)
    monkeypatch.setattr(main, "engine", ReplayEngine(settings=settings, auto_load_store=False, assistant=asst))
    return TestClient(main.app)


def _seed(client: TestClient) -> None:
    recs = [
        {"id": f"EV-{i}", "type": t, "day": i, "text": "card gateway authorization timeout creep", "severity": 3 + i * 0.3, "app": "APP-GW", "control": "CTL-GW"}
        for i, t in enumerate(["incident", "kri", "control_failure", "issue", "kri"], start=1)
    ]
    assert client.post("/api/seed", json={"records": recs}).status_code == 200
    client.post("/api/replay/run-all")


def test_assistant_config_validate_persist_reset(client: TestClient) -> None:
    view = client.get("/api/assistant/config").json()
    assert view["api_key_configured"] is False and view["mode"] == "deterministic"
    assert view["config"]["model"] and "api_key" not in view["config"]

    assert client.put("/api/assistant/config", json={"temperature": 9}).status_code == 422
    assert client.put("/api/assistant/config", json={"base_url": "file:///etc/passwd"}).status_code == 422
    assert client.put("/api/assistant/config", json={"api_key": "sk-123"}).status_code == 422  # keys never via API

    r = client.put("/api/assistant/config", json={"model": "llama3.1", "base_url": "http://localhost:11434/v1/", "api_key_required": False, "temperature": 0.3})
    assert r.status_code == 200
    view = r.json()
    assert view["config"]["base_url"] == "http://localhost:11434/v1"
    assert set(view["overridden"]) == {"model", "base_url", "api_key_required", "temperature"}
    assert view["llm_available"] is True  # keyless local endpoint is allowed when api_key_required is false

    view = client.delete("/api/assistant/config").json()
    assert view["overridden"] == [] and view["llm_available"] is False


def test_chat_deterministic_without_model(client: TestClient) -> None:
    _seed(client)
    r = client.post("/api/assistant/chat", json={"messages": [{"role": "user", "content": "What is emerging on APP-GW?"}]})
    assert r.status_code == 200
    body = r.json()
    assert body["mode"] == "deterministic" and body["answer"] and body["citations"]
    events = [e["event_type"] for e in client.get("/api/audit").json()["entries"]]
    assert "ASSISTANT_CHAT" in events


def test_chat_with_model_drops_hallucinated_ids(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    _seed(client)
    monkeypatch.setattr(main.assistant, "llm_available", lambda cfg=None: True)
    monkeypatch.setattr(
        main.assistant,
        "complete",
        lambda *a, **k: "Timeout creep is accumulating on [APP-GW] across EV-1 and EV-3. It also hit INC-9999 last week. Verify the control.",
    )
    body = client.post(
        "/api/assistant/chat",
        json={"messages": [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "hello"}, {"role": "user", "content": "Summarise"}]},
    ).json()
    assert body["mode"] == "llm"
    assert "INC-9999" not in body["answer"] and "EV-1" in body["answer"]
    assert body["rejected_ids"] == ["INC-9999"] and body["citation_verified"] is False


def test_citation_guard_modes() -> None:
    allowed = {"APP-1", "INC-2"}
    strict = GroundedNarrator.verify_citations("APP-1 degraded. Please check.", allowed, fallback="FB", mode="strict")
    assert strict.narrative == "FB"
    lenient = GroundedNarrator.verify_citations("APP-1 degraded. Please check.", allowed, fallback="FB", mode="lenient")
    assert lenient.narrative == "APP-1 degraded. Please check." and lenient.verified
    none_cited = GroundedNarrator.verify_citations("All good. Nothing to see.", allowed, fallback="FB", mode="lenient")
    assert none_cited.narrative == "FB"


def test_validate_overrides_rejects_unknown_fields() -> None:
    with pytest.raises(ConfigError):
        validate_overrides({"nope": 1})
    with pytest.raises(ConfigError):
        validate_overrides({"enabled": "yes"})
    assert validate_overrides({"max_tokens": "256"}) == {"max_tokens": 256}


# ---- config-driven extraction (no hardcoded tuning in code) ------------------------------------
def test_baseline_window_derives_from_timeline_length() -> None:
    cfg = load_signal_config()
    assert baseline_end_day(90, cfg) == cfg["baseline"]["days"]
    assert baseline_end_day(30, cfg) == int(30 * cfg["baseline"]["max_fraction"])  # shorter uploads shrink it
    assert baseline_end_day(2, cfg) == cfg["baseline"]["min_days"]


def test_signal_extraction_follows_config() -> None:
    cfg = load_signal_config()
    base, _, meta = load_challenge_folder(MAIN, cfg)
    assert meta["baseline_days"] == cfg["baseline"]["days"] and meta["timeline_days"] == 90
    strict = {**cfg, "telemetry": {**cfg["telemetry"], "min_anomalous_hours": 25}}
    fewer, _, _ = load_challenge_folder(MAIN, strict)
    assert any(r.id.startswith("TELKRI-") for r in base)
    assert not any(r.id.startswith("TELKRI-") for r in fewer)  # impossible threshold => no telemetry KRIs


def test_threshold_yaml_carries_scoring_and_graph_constants() -> None:
    cfg = load_threshold_config()
    for key in ("volume_saturation", "emerging_min_avg_severity", "incomplete_ratio_gate", "unknown_min_avg_severity"):
        assert key in cfg.scoring
    for key in ("louvain_resolution", "max_candidates_per_record", "novelty_sample_size"):
        assert key in cfg.graph
