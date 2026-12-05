"""Integration tests for FastAPI endpoints, replay controls, human review, Q&A, and dashboard."""

from __future__ import annotations

from fastapi.testclient import TestClient

from backend.app.main import app, engine


def test_api_full_lifecycle(tmp_path) -> None:
    # Isolate engine paths in tmp_path so workspace state stays clean
    engine.settings.state_dir = tmp_path
    engine.settings.audit_log_path = tmp_path / "audit.jsonl"
    engine.settings.seeded_records_path = tmp_path / "records.jsonl"
    engine.settings.ground_truth_path = tmp_path / "gt.json"
    engine.audit.log_path = engine.settings.audit_log_path

    client = TestClient(app)

    # 1. Dashboard serves cleanly
    home = client.get("/")
    assert home.status_code == 200
    assert "Risk Radar" in home.text

    # 2. Seed via JSON API
    seed_resp = client.post(
        "/api/seed",
        json={
            "records": [
                {"id": "DEF-1", "type": "defect", "day": 1, "text": "Clearing settlement batch defect", "severity": 2, "app": "APP-CLR", "control": "CTL-5", "process": "PRC-SET", "scenario_id": "S1"},
                {"id": "CTL-2", "type": "control_failure", "day": 2, "text": "Clearing settlement reconciliation control failure", "severity": 3, "app": "APP-CLR", "control": "CTL-5", "process": "PRC-SET", "scenario_id": "S1"},
                {"id": "INC-3", "type": "incident", "day": 3, "text": "Clearing settlement incident break", "severity": 4, "app": "APP-CLR", "control": "CTL-5", "process": "PRC-SET", "scenario_id": "S1"},
                {"id": "KRI-4", "type": "kri", "day": 4, "text": "Clearing settlement failed KRI spike", "severity": 5, "app": "APP-CLR", "control": "CTL-5", "process": "PRC-SET", "scenario_id": "S1"},
            ],
            "ground_truth": [
                {
                    "scenario_id": "S1",
                    "expected_risk": "Clearing settlement failure",
                    "expected_status": "emerging",
                    "required_evidence": ["DEF-1", "CTL-2", "INC-3", "KRI-4"],
                    "earliest_day": 2,
                    "latest_day": 4,
                }
            ],
            "clear_existing": True,
        },
    )
    assert seed_resp.status_code == 200
    assert seed_resp.json()["max_day"] == 4

    # 3. Step day by day and seek
    step1 = client.post("/api/replay/step")
    assert step1.status_code == 200
    assert step1.json()["day"] == 1

    run_all = client.post("/api/replay/run-all")
    assert run_all.status_code == 200
    data = run_all.json()
    assert data["day"] == 4
    emerging = [i for i in data["insights"] if i["status"] == "emerging"]
    assert len(emerging) == 1
    ins_id = emerging[0]["id"]

    # 4. Human reviewer action
    rev = client.post(
        f"/api/insights/{ins_id}/review",
        json={"decision": "escalated", "reviewer": "lead_risk_officer", "rationale": "Confirmed clearing risk."},
    )
    assert rev.status_code == 200
    assert rev.json()["insight"]["review_status"] == "escalated"

    # 5. Graph Q&A and Evaluation and Audit Verification
    qa = client.post("/api/qa", json={"question": "Tell me about APP-CLR", "day": 4})
    assert qa.status_code == 200
    assert "APP-CLR" in qa.json()["answer"]

    ev = client.get("/api/eval")
    assert ev.status_code == 200
    assert ev.json()["passed"] == 1

    audit = client.get("/api/audit/verify")
    assert audit.status_code == 200
    assert audit.json()["valid"] is True

    # 6. Entity catalogue, segregated errors, AI Bot, and human triage (monitoring/resolved/not_faulty)
    seed_card = client.post(
        "/api/seed",
        json={
            "dataset_name": "Card Payments",
            "entities": [
                {"id": "ap-749b0690", "type": "application", "name": "Card gateway", "criticality": "critical", "serves": ["Card authorization"], "depends_on": ["Processor adapter"]},
                {"id": "Processor adapter", "type": "application", "name": "Processor adapter", "criticality": "high", "serves": ["Card authorization"]},
                {"id": "Card authorization", "type": "process", "name": "Card authorization", "criticality": "critical", "supports": ["Authorize legitimate card payments"]},
                {"id": "Authorize legitimate card payments", "type": "objective", "name": "Authorize legitimate card payments", "criticality": "critical"},
            ],
            "records": [
                {"id": "DEF-10", "type": "defect", "day": 1, "text": "Card gateway timeout on ISO8583 framing", "severity": 2, "app": "ap-749b0690", "process": "Card authorization", "objective": "Authorize legitimate card payments"},
                {"id": "CTL-11", "type": "control_failure", "day": 2, "text": "Card gateway authorization retry control failed", "severity": 3, "app": "ap-749b0690", "control": "CTL-AUTH", "process": "Card authorization", "objective": "Authorize legitimate card payments"},
                {"id": "INC-12", "type": "incident", "day": 3, "text": "Card gateway issuer decline spike affecting card authorization", "severity": 4, "app": "ap-749b0690", "control": "CTL-AUTH", "process": "Card authorization", "objective": "Authorize legitimate card payments"},
                {"id": "KRI-13", "type": "kri", "day": 4, "text": "Card authorization failure rate KRI exceeded threshold", "severity": 5, "app": "ap-749b0690", "control": "CTL-AUTH", "process": "Card authorization", "objective": "Authorize legitimate card payments"},
            ],
            "clear_existing": True,
        },
    )
    assert seed_card.status_code == 200
    run_card = client.post("/api/replay/run-all")
    assert run_card.status_code == 200
    card_data = run_card.json()
    assert card_data["dataset_name"] == "Card Payments"
    assert "Authorize legitimate card payments" in card_data["objectives_exposed"]

    ent_detail = client.get("/api/entities/ap-749b0690")
    assert ent_detail.status_code == 200
    ed = ent_detail.json()
    assert ed["name"] == "Card gateway"
    assert ed["criticality"] == "critical"
    assert ed["error_count"] == 4
    assert ed["potential_reach_count"] >= 2

    bot_resp = client.post("/api/bot/explain", json={"entity_id": "ap-749b0690"})
    assert bot_resp.status_code == 200
    assert "Card gateway" in bot_resp.json()["title"]
    assert bot_resp.json()["citation_verified"] is True

    em_id = [i["id"] for i in card_data["insights"] if i["status"] == "emerging"][0]
    triage = client.post(
        f"/api/insights/{em_id}/review",
        json={"decision": "monitoring", "reviewer": "ra", "rationale": "Monitoring gateway retries."},
    )
    assert triage.status_code == 200
    assert triage.json()["insight"]["review_status"] == "monitoring"
    assert len(client.get("/api/reviews").json()["reviews"]) >= 1

    recs_page = client.get("/api/records?entity_id=ap-749b0690&limit=10")
    assert recs_page.status_code == 200
    assert recs_page.json()["total"] == 4

    # 7. Live noise injector endpoint & CSV upload endpoint
    noise_resp = client.post("/api/noise/inject")
    assert noise_resp.status_code == 200
    assert len(noise_resp.json()["injected"]) == 2

    upload_resp = client.post(
        "/api/seed/upload",
        files={"file": ("defects.csv", b"id,day,text,severity,app\nDEF-99,1,Minor UI glitch,1,APP-UI\n", "text/csv")},
    )
    assert upload_resp.status_code == 200
    assert upload_resp.json()["records_loaded"] == 1

