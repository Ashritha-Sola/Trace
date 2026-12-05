"""Dynamic dataset catalogue: discovers loadable datasets under the data directory (no hardcoded names).

Discovery only inspects file names, sizes and timestamps (no parsing), so listing stays cheap even for
large challenge folders. Evaluation-only material (names starting with "_" such as `_eval_only/`) is never
listed or loaded; its presence is reported as a boolean only, never its contents.
"""

from __future__ import annotations

import os
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .challenge_adapter import CHALLENGE_CORE_FILES

SUPPORTED_SUFFIXES = {".csv", ".json", ".jsonl", ".ndjson", ".txt", ".zip"}
_GT_MARKERS = ("ground_truth", "groundtruth")
_SNIFF_LIMIT = 32 * 1024 * 1024  # only sniff embedded-label markers in files up to 32 MB


def _hidden(p: Path | str) -> bool:
    return Path(p).name.startswith((".", "_"))


def _scan(folder: Path) -> dict[Path, os.stat_result]:
    """Non-hidden files under folder (recursive) with their stat, using scandir's cached entries."""
    out: dict[Path, os.stat_result] = {}
    stack = [folder]
    while stack:
        with os.scandir(stack.pop()) as it:
            for e in it:
                if _hidden(e.name):
                    continue
                if e.is_dir(follow_symlinks=False):
                    stack.append(Path(e.path))
                elif e.is_file(follow_symlinks=False):
                    out[Path(e.path)] = e.stat(follow_symlinks=False)
    return out


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()


def _describe(p: Path, data_dir: Path) -> dict[str, Any] | None:
    rel = p.relative_to(data_dir).as_posix()
    issues: list[str] = []
    labels: bool | None = None
    if p.is_dir():
        stats = _scan(p)  # one stat per file (cheap on slow/bind-mounted volumes)
        files = sorted(stats)
        supported = [f for f in files if f.suffix.lower() in SUPPORTED_SUFFIXES]
        names = {f.name for f in files}
        if CHALLENGE_CORE_FILES <= {f.name for f in files if f.parent == p}:
            kind = "challenge_folder"
            labels = (p.parent / "_eval_only" / f"{p.name}_eval.json").exists()
        else:
            kind = "folder"
            present = CHALLENGE_CORE_FILES & names
            if present:
                issues.append(f"Incomplete challenge folder: missing {', '.join(sorted(CHALLENGE_CORE_FILES - present))}.")
            elif not supported:
                issues.append("No supported data files.")
            labels = any(m in f.name.lower() for f in supported for m in _GT_MARKERS)
        size = sum(s.st_size for s in stats.values())
        mtime = max((s.st_mtime for s in stats.values()), default=p.stat().st_mtime)
        file_names = [f.relative_to(p).as_posix() for f in supported]
    else:
        suffix = p.suffix.lower()
        if suffix not in SUPPORTED_SUFFIXES:
            return None
        kind = "zip" if suffix == ".zip" else "file"
        st = p.stat()
        size, mtime, file_names = st.st_size, st.st_mtime, [p.name]
        if size == 0:
            issues.append("Empty file.")
        elif kind == "zip" and not zipfile.is_zipfile(p):
            issues.append("Not a valid zip archive.")
        elif kind == "file" and size <= _SNIFF_LIMIT:
            head = p.read_bytes().lower()
            labels = any(m.encode() in head for m in _GT_MARKERS)
    return {
        "id": rel,
        "name": p.stem if p.is_file() else p.name,
        "kind": kind,
        "path": rel,
        "files": file_names,
        "file_count": len(file_names),
        "size_bytes": size,
        "modified": _iso(mtime),
        "fingerprint": f"{size}-{int(mtime)}",
        # Presence only: evaluation labels are never read here and never fed into runtime analysis
        "evaluation_labels_available": labels,
        "compatible": not issues,
        "issues": issues,
    }


def discover_datasets(data_dir: Path, exclude: list[Path] | None = None) -> list[dict[str, Any]]:
    """Datasets directly under data_dir and under any of its non-hidden container folders (e.g. datasets/)."""
    data_dir = Path(data_dir)
    if not data_dir.is_dir():
        return []
    excluded = {Path(e).resolve() for e in exclude or []}
    found: list[dict[str, Any]] = []

    def visit(p: Path, depth: int) -> None:
        if _hidden(p) or p.resolve() in excluded:
            return
        if p.is_dir() and depth == 0:
            children = [c for c in p.iterdir() if not _hidden(c)]
            if CHALLENGE_CORE_FILES <= {c.name for c in children}:
                children = []  # a challenge folder itself, not a container
            # A folder holding only sub-folders is a container (e.g. data/datasets): list its children instead
            if children and all(c.is_dir() for c in children):
                for c in sorted(children):
                    visit(c, depth + 1)
                return
        info = _describe(p, data_dir)
        if info:
            found.append(info)

    for child in sorted(data_dir.iterdir()):
        visit(child, 0)
    return found


def resolve_dataset(data_dir: Path, dataset_id: str, exclude: list[Path] | None = None) -> tuple[dict[str, Any], Path] | None:
    """Only ids produced by discovery are loadable, so arbitrary or traversal paths are rejected."""
    for entry in discover_datasets(data_dir, exclude):
        if entry["id"] == dataset_id:
            return entry, Path(data_dir) / entry["path"]
    return None
