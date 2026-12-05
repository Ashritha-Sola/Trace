"""Tests for tamper-evident SHA-256 hash-chained audit logger."""

from __future__ import annotations

import json
from pathlib import Path

from backend.app.audit import AuditLogger


def test_audit_hash_chain_and_tamper_detection(tmp_path: Path) -> None:
    log_path = tmp_path / "audit.jsonl"
    logger = AuditLogger(log_path)

    e1 = logger.log("INGEST_RECORD", {"id": "INC-1"}, day=1)
    e2 = logger.log("GRAPH_UPDATE", {"added_nodes": 3}, day=1)
    e3 = logger.log("REVIEWER_ACTION", {"decision": "accepted"}, day=2, actor="analyst_1")

    assert e1.seq == 1
    assert e2.prev_hash == e1.hash
    assert e3.prev_hash == e2.hash

    ok = logger.verify_chain()
    assert ok.valid is True
    assert ok.entries_checked == 3

    # Tamper with entry 2 payload
    lines = log_path.read_text(encoding="utf-8").splitlines()
    tampered = json.loads(lines[1])
    tampered["payload"]["added_nodes"] = 999
    lines[1] = json.dumps(tampered)
    log_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    bad = logger.verify_chain()
    assert bad.valid is False
    assert bad.broken_at_seq == 2
