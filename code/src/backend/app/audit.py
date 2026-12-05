"""Tamper-evident SHA-256 hash-chained JSON-lines audit logger."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock
from typing import Any

from .schemas import AuditEntry, AuditVerificationResult


GENESIS_HASH = "0" * 64


class AuditLogger:
    """Append-only hash-chained JSONL audit log."""

    def __init__(self, log_path: Path) -> None:
        self.log_path = Path(log_path)
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = Lock()
        # (path, seq, hash) of the last appended entry; avoids re-reading the whole log on every append
        self._tail: tuple[Path, int, str] | None = None

    def _compute_hash(self, body: dict[str, Any]) -> str:
        canonical = json.dumps(body, sort_keys=True, separators=(",", ":"), default=str)
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def _last_state(self) -> tuple[int, str]:
        if self._tail is not None and self._tail[0] == self.log_path and self.log_path.exists():
            return self._tail[1], self._tail[2]
        if not self.log_path.exists():
            return 0, GENESIS_HASH
        seq = 0
        last_hash = GENESIS_HASH
        with self.log_path.open("r", encoding="utf-8") as fh:
            for line in fh:
                stripped = line.strip()
                if not stripped:
                    continue
                obj = json.loads(stripped)
                seq = int(obj["seq"])
                last_hash = str(obj["hash"])
        return seq, last_hash

    def reset(self) -> None:
        with self._lock:
            if self.log_path.exists():
                self.log_path.unlink()
            self._tail = None

    def log(
        self,
        event_type: str,
        payload: dict[str, Any],
        day: int | None = None,
        actor: str = "system",
    ) -> AuditEntry:
        with self._lock:
            last_seq, prev_hash = self._last_state()
            seq = last_seq + 1
            timestamp = datetime.now(timezone.utc).isoformat()
            body = {
                "seq": seq,
                "timestamp": timestamp,
                "event_type": event_type,
                "day": day,
                "actor": actor,
                "payload": payload,
                "prev_hash": prev_hash,
            }
            entry_hash = self._compute_hash(body)
            entry_dict = {**body, "hash": entry_hash}
            with self.log_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(entry_dict, default=str) + "\n")
            self._tail = (self.log_path, seq, entry_hash)
            return AuditEntry(**entry_dict)

    def read_entries(self, limit: int | None = None, event_type: str | None = None) -> list[AuditEntry]:
        if not self.log_path.exists():
            return []
        entries: list[AuditEntry] = []
        with self.log_path.open("r", encoding="utf-8") as fh:
            for line in fh:
                stripped = line.strip()
                if not stripped:
                    continue
                obj = json.loads(stripped)
                if event_type and obj.get("event_type") != event_type:
                    continue
                entries.append(AuditEntry(**obj))
        if limit is not None and limit > 0:
            return entries[-limit:]
        return entries

    def verify_chain(self) -> AuditVerificationResult:
        if not self.log_path.exists():
            return AuditVerificationResult(
                valid=True,
                entries_checked=0,
                message="Audit log is empty (valid genesis state).",
            )
        expected_prev = GENESIS_HASH
        count = 0
        with self.log_path.open("r", encoding="utf-8") as fh:
            for line in fh:
                stripped = line.strip()
                if not stripped:
                    continue
                obj = json.loads(stripped)
                count += 1
                seq = int(obj.get("seq", count))
                if obj.get("prev_hash") != expected_prev:
                    return AuditVerificationResult(
                        valid=False,
                        entries_checked=count,
                        broken_at_seq=seq,
                        message=f"Broken prev_hash chain at seq {seq}.",
                    )
                body = {
                    "seq": obj["seq"],
                    "timestamp": obj["timestamp"],
                    "event_type": obj["event_type"],
                    "day": obj.get("day"),
                    "actor": obj.get("actor", "system"),
                    "payload": obj.get("payload", {}),
                    "prev_hash": obj["prev_hash"],
                }
                expected_hash = self._compute_hash(body)
                if obj.get("hash") != expected_hash:
                    return AuditVerificationResult(
                        valid=False,
                        entries_checked=count,
                        broken_at_seq=seq,
                        message=f"Hash mismatch (tampering detected) at seq {seq}.",
                    )
                expected_prev = expected_hash
        return AuditVerificationResult(
            valid=True,
            entries_checked=count,
            message=f"Verified {count} audit entries; hash chain intact.",
        )
