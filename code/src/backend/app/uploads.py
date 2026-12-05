"""Turn uploaded files into a dataset the engine can replay.

Accepts any of:
- several CSV/JSON files at once (e.g. all files of a challenge folder: services.csv,
  relationships.csv, service_telemetry.csv, incidents.csv, ...);
- a single zip containing such a folder (nested one level is fine);
- a single flat file of records (CSV / JSON / JSONL / TXT) using any column names covered by
  config/column_mapping.yaml.

Files are written into a private temp directory under sanitized names and then loaded by the same
code paths used for on-disk datasets, so every value (baselines, signals, scores) is computed from
the uploaded data itself.
"""

from __future__ import annotations

import hashlib
import io
import tempfile
import zipfile
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

from .challenge_adapter import CHALLENGE_CORE_FILES, is_challenge_folder
from .ingestion import load_dataset_from_path
from .schemas import EntityMetadata, GroundTruthEntry, Record


DATA_SUFFIXES = {".csv", ".json", ".jsonl", ".ndjson", ".txt"}
UPLOAD_SUFFIXES = DATA_SUFFIXES | {".zip"}
MAX_ZIP_MEMBERS = 500


class UploadError(ValueError):
    def __init__(self, message: str, status_code: int = 422) -> None:
        super().__init__(message)
        self.status_code = status_code


@dataclass
class LoadedUpload:
    records: list[Record]
    ground_truth: list[GroundTruthEntry]
    entities: list[EntityMetadata]
    adapter: str
    files: list[str]
    sha256: str
    missing_core_files: list[str] = field(default_factory=list)

    def summary(self) -> dict[str, Any]:
        by_type: dict[str, int] = {}
        for r in self.records:
            by_type[r.type] = by_type.get(r.type, 0) + 1
        apps = {r.app for r in self.records if r.app}
        return {
            "adapter": self.adapter,
            "files": self.files,
            "records_by_type": dict(sorted(by_type.items(), key=lambda kv: -kv[1])),
            "applications": len(apps),
            "max_day": max((r.day for r in self.records), default=0),
            "missing_core_files": self.missing_core_files,
            "evaluation_labels": len(self.ground_truth),
        }


def _safe_name(name: str) -> str | None:
    """Basename only; reject hidden, evaluation-only (_*) and unsupported files."""
    base = PurePosixPath(str(name).replace("\\", "/")).name.strip()
    if not base or base.startswith((".", "_")):
        return None
    if Path(base).suffix.lower() not in UPLOAD_SUFFIXES:
        return None
    return base


def fingerprint(files: list[tuple[str, bytes]]) -> str:
    h = hashlib.sha256()
    for name, blob in sorted(files, key=lambda f: f[0]):
        h.update(name.encode("utf-8") + b"\0" + hashlib.sha256(blob).digest())
    return h.hexdigest()


def _extract_zip(blob: bytes, dest: Path, max_bytes: int) -> list[str]:
    """Flatten a zip into dest (zip-slip safe, size-bounded, skips _eval_only and hidden entries)."""
    written: list[str] = []
    total = 0
    try:
        zf = zipfile.ZipFile(io.BytesIO(blob))
    except zipfile.BadZipFile as exc:
        raise UploadError("The zip archive is not valid.") from exc
    with zf:
        members = [m for m in zf.infolist() if not m.is_dir()]
        if len(members) > MAX_ZIP_MEMBERS:
            raise UploadError(f"The zip has more than {MAX_ZIP_MEMBERS} files.")
        for m in members:
            parts = PurePosixPath(m.filename.replace("\\", "/")).parts
            if any(p.startswith((".", "_")) or p == ".." for p in parts) or "__MACOSX" in parts:
                continue
            name = _safe_name(parts[-1]) if parts else None
            if not name or Path(name).suffix.lower() == ".zip":
                continue
            total += m.file_size
            if total > max_bytes:
                raise UploadError("The zip expands beyond the upload size limit.")
            if (dest / name).exists():
                raise UploadError(f"The zip contains '{name}' more than once; upload one dataset per zip.")
            (dest / name).write_bytes(zf.read(m))
            written.append(name)
    return written


def load_upload(files: list[tuple[str, bytes]], max_bytes: int) -> LoadedUpload:
    """Validate, materialize and parse uploaded files. Raises UploadError with a user-facing message."""
    if not files:
        raise UploadError("No files were uploaded.")
    if sum(len(b) for _, b in files) > max_bytes:
        raise UploadError(f"Upload exceeds the {max_bytes // (1024 * 1024)} MB limit.")

    accepted: list[tuple[str, bytes]] = []
    for name, blob in files:
        safe = _safe_name(name)
        if safe is None:
            continue
        if not blob:
            raise UploadError(f"'{safe}' is empty.")
        accepted.append((safe, blob))
    if not accepted:
        raise UploadError("No supported files. Upload CSV, JSON, JSONL, TXT or a ZIP of those.", status_code=415)
    names = [n for n, _ in accepted]
    if len(set(names)) != len(names):
        raise UploadError("Two uploaded files have the same name.")

    with tempfile.TemporaryDirectory(prefix="trace-upload-") as tmp:
        root = Path(tmp)
        written: list[str] = []
        for name, blob in accepted:
            if name.lower().endswith(".zip"):
                written += _extract_zip(blob, root, max_bytes)
            else:
                (root / name).write_bytes(blob)
                written.append(name)
        if not written:
            raise UploadError("The upload contained no usable data files.")

        present = {p.name for p in root.iterdir()}
        adapter = "challenge_folder" if is_challenge_folder(root) else "generic"
        missing = sorted(CHALLENGE_CORE_FILES - present) if (CHALLENGE_CORE_FILES & present and adapter == "generic") else []
        if missing:
            raise UploadError(
                "These look like challenge feed files, but the set is incomplete. Also upload: " + ", ".join(missing) + "."
            )
        try:
            # A single flat file is loaded as a file (keeps its name as the type hint); a set of files as a folder.
            target = root / written[0] if adapter == "generic" and len(written) == 1 else root
            records, gt, entities = load_dataset_from_path(target)
        except UploadError:
            raise
        except Exception as exc:
            raise UploadError(f"Could not parse the upload: {type(exc).__name__}: {exc}") from exc

    if not records:
        raise UploadError("No usable records were found. Check the column names against config/column_mapping.yaml.")
    return LoadedUpload(
        records=records,
        ground_truth=gt,
        entities=entities,
        adapter=adapter,
        files=sorted(written),
        sha256=fingerprint(accepted),
    )
