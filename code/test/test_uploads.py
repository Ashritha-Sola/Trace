"""Uploads: multi-file challenge sets, zips, flat CSVs, validation, and the database dataset library."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app import main
from backend.app.challenge_adapter import load_challenge_folder
from backend.app.config import AppSettings
from backend.app.db import Database
from backend.app.replay import ReplayEngine
from backend.app.uploads import UploadError, load_upload

MAIN = Path(__file__).resolve().parents[1] / "src" / "data" / "datasets" / "main"


def _main_files() -> list[tuple[str, bytes]]:
    return [(p.name, p.read_bytes()) for p in sorted(MAIN.glob("*.csv"))]


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    settings = AppSettings(
        state_dir=tmp_path,
        data_dir=tmp_path / "data",
        audit_log_path=tmp_path / "audit.jsonl",
        seeded_records_path=tmp_path / "records.jsonl",
        ground_truth_path=tmp_path / "gt.json",
        entities_path=tmp_path / "entities.json",
        dataset_meta_path=tmp_path / "meta.json",
        auth_enabled=False,
    )
    (tmp_path / "data").mkdir()
    db = Database(f"sqlite:///{(tmp_path / 'up.db').as_posix()}")
    monkeypatch.setattr(main, "settings", settings)
    monkeypatch.setattr(main, "db", db)
    monkeypatch.setattr(main, "engine", ReplayEngine(settings=settings, auto_load_store=False))
    main._label_cache.clear()
    return TestClient(main.app)


def test_multi_csv_upload_is_computed_from_the_files_and_stored(client: TestClient) -> None:
    expected, _, meta = load_challenge_folder(MAIN)
    files = [("files", (n, b, "text/csv")) for n, b in _main_files()]
    r = client.post("/api/seed/upload", files=files, params={"run_all": "false"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["parse_summary"]["adapter"] == "challenge_folder"
    assert body["records_loaded"] == len(expected) == meta["extracted_signal_records"]
    stored_id = body["stored_dataset_id"]
    assert stored_id

    listing = client.get("/api/datasets").json()
    stored = [d for d in listing["datasets"] if d["id"] == f"db:{stored_id}"]
    assert stored and stored[0]["active"] and stored[0]["kind"] == "stored"
    state = client.get("/api/state").json()
    assert state["dataset_name"] == f"db:{stored_id}" and state["dataset_label"].startswith("upload-")

    # Re-uploading identical bytes reuses the stored dataset instead of duplicating it
    again = client.post("/api/seed/upload", files=files, params={"run_all": "false"}).json()
    assert again["stored_dataset_id"] == stored_id

    # Reloading from the database recomputes the same records from the stored source files
    sel = client.post("/api/datasets/select", json={"dataset_id": f"db:{stored_id}", "run_all": False})
    assert sel.status_code == 200 and sel.json()["records_loaded"] == len(expected)

    assert client.delete(f"/api/datasets/db:{stored_id}").status_code == 200
    assert not [d for d in client.get("/api/datasets").json()["datasets"] if d["id"] == f"db:{stored_id}"]
    assert client.delete("/api/datasets/datasets/main").status_code == 400


def test_zip_with_nested_folder_and_eval_files_skipped() -> None:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for n, b in _main_files():
            zf.writestr(f"main/{n}", b)
        zf.writestr("_eval_only/main_eval.json", b'{"risk_present": true}')
        zf.writestr("__MACOSX/main/._services.csv", b"junk")
    loaded = load_upload([("main.zip", buf.getvalue())], max_bytes=1 << 30)
    assert loaded.adapter == "challenge_folder"
    assert "main_eval.json" not in loaded.files and loaded.ground_truth == []
    assert len(loaded.records) == len(load_challenge_folder(MAIN)[0])


def test_flat_csv_with_custom_column_names(client: TestClient) -> None:
    csv = (
        "ticket_id,artifact_type,event_date,summary,priority,application,control_id\n"
        "T-1,incident,2026-03-01,Settlement batch failed,high,APP-LEDGER,CTL-9\n"
        "T-2,kri,2026-03-02,Reconciliation breaks rising,medium,APP-LEDGER,CTL-9\n"
        "T-3,control test,2026-03-04,Reconciliation control failed,critical,APP-LEDGER,CTL-9\n"
    )
    r = client.post("/api/seed/upload", files={"file": ("my_feed.csv", csv.encode(), "text/csv")})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["parse_summary"]["adapter"] == "generic"
    assert body["parse_summary"]["records_by_type"] == {"incident": 1, "kri": 1, "control_failure": 1}
    recs = client.get("/api/records", params={"day": 4}).json()["records"]
    by_id = {x["id"]: x for x in recs}
    assert by_id["T-1"]["severity"] == 4.0 and by_id["T-3"]["severity"] == 5.0  # mapped from the file's own labels
    assert by_id["T-3"]["day"] == 4  # day computed from the file's own dates


def test_upload_validation_errors(client: TestClient) -> None:
    files = dict(_main_files())
    partial = [("files", (n, files[n], "text/csv")) for n in ("services.csv", "incidents.csv")]
    r = client.post("/api/seed/upload", files=partial)
    assert r.status_code == 422 and "relationships.csv" in r.json()["detail"]

    assert client.post("/api/seed/upload", files={"file": ("notes.exe", b"MZ", "application/octet-stream")}).status_code == 415
    assert client.post("/api/seed/upload", files={"file": ("empty.csv", b"", "text/csv")}).status_code == 422

    with pytest.raises(UploadError):
        load_upload([("big.csv", b"x" * 2048)], max_bytes=1024)


def test_path_traversal_names_are_sanitized() -> None:
    csv = b"id,type,day,text,severity,app\nA-1,incident,1,gateway timeout,3,APP-1\n"
    loaded = load_upload([("../../../etc/evil.csv", csv)], max_bytes=1 << 20)
    assert loaded.files == ["evil.csv"]
