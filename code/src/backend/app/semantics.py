"""90K-scale Semantic Matching Engine with all-MiniLM-L6-v2 + fixed-dim HashingVectorizer fallback."""

from __future__ import annotations

import os
import logging
import re
from typing import Sequence

import numpy as np
from sklearn.feature_extraction.text import HashingVectorizer, TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from .schemas import Record


logger = logging.getLogger(__name__)

DEFAULT_FAILURE_MODES: dict[str, str] = {
    "Card Authorization & Gateway Degradation": (
        "card gateway authorization issuer decline timeout iso8583 processor adapter 3ds pan tokenize acquirer"
    ),
    "Payment Settlement & Reconciliation Failure": (
        "payment settlement reconciliation mismatch failed transaction clearing ledger break ach wire batch"
    ),
    "Processor Adapter & Routing Resilience Risk": (
        "processor adapter routing failover external gateway sla breach partner webhook circuit breaker"
    ),
    "Access & Identity Control Breakdown": (
        "unauthorized access privilege escalation authentication login token bypass permission failure"
    ),
    "Data Integrity & Pipeline Drift": (
        "data corruption schema drift missing batch feed pipeline delay stale record checksum"
    ),
    "Availability & Latency Degradation": (
        "timeout latency outage thread pool exhaustion memory leak queue backlog service unavailable"
    ),
    "Change & Release Governance Gap": (
        "deployment rollback config change unapproved release patch regression build defect"
    ),
}



def load_failure_modes() -> dict[str, str]:
    """Taxonomy from `config/failure_modes.yaml` (ISS-20); the built-in payments taxonomy is only a fallback."""
    try:
        from .config import CONFIG_DIR, load_yaml

        raw = (load_yaml(CONFIG_DIR / "failure_modes.yaml") or {}).get("failure_modes") or {}
        modes = {str(k): str(v) for k, v in raw.items() if str(v).strip()}
        return modes or dict(DEFAULT_FAILURE_MODES)
    except Exception:  # missing/invalid file must never break detection
        return dict(DEFAULT_FAILURE_MODES)

class SemanticEngine:
    """Computes cached fixed-dimension semantic embeddings for 90K+ record throughput."""

    def __init__(self, model_name: str = "all-MiniLM-L6-v2") -> None:
        self.model_name = model_name
        self._st_model = None
        self._backend = "hashing-ngram"
        self._text_vec_cache: dict[str, np.ndarray] = {}
        self._failure_mode_vecs: np.ndarray | None = None
        self.failure_modes = load_failure_modes()
        self._word_hv = HashingVectorizer(
            n_features=1024,
            lowercase=True,
            stop_words="english",
            ngram_range=(1, 2),
            norm="l2",
            alternate_sign=False,
            dtype=np.float32,
        )
        self._char_hv = HashingVectorizer(
            n_features=512,
            lowercase=True,
            analyzer="char_wb",
            ngram_range=(3, 5),
            norm="l2",
            alternate_sign=False,
            dtype=np.float32,
        )
        self._try_load_sentence_transformer()

    def _try_load_sentence_transformer(self) -> None:
        try:
            from sentence_transformers import SentenceTransformer  # type: ignore

            try:
                self._st_model = SentenceTransformer(self.model_name, local_files_only=True)
            except Exception:
                # Offline by default (ISS-26): download only when explicitly allowed, never stall startup.
                if os.getenv("RISK_RADAR_ALLOW_MODEL_DOWNLOAD", "").lower() not in {"1", "true", "yes"}:
                    raise
                self._st_model = SentenceTransformer(self.model_name)
            self._backend = f"sentence-transformers:{self.model_name}"
            logger.info("Loaded SentenceTransformer model: %s", self.model_name)
        except Exception:
            self._st_model = None
            self._backend = "hashing-ngram"

    @property
    def backend_name(self) -> str:
        return self._backend

    def clear_cache(self) -> None:
        self._text_vec_cache.clear()
        self._failure_mode_vecs = None

    def _encode_uncached(self, texts: list[str]) -> np.ndarray:
        if self._st_model is not None and len(texts) <= 4000:
            vecs = self._st_model.encode(
                texts,
                batch_size=256,
                normalize_embeddings=True,
                show_progress_bar=False,
            )
            return np.asarray(vecs, dtype=np.float32)

        w_mat = self._word_hv.transform(texts).toarray()
        c_mat = self._char_hv.transform(texts).toarray()
        combined = np.hstack([w_mat * 0.78, c_mat * 0.22]).astype(np.float32)
        norms = np.linalg.norm(combined, axis=1, keepdims=True)
        norms[norms == 0.0] = 1.0
        return combined / norms

    def warm_cache(self, records: Sequence[Record], max_dense_unique: int = 8000) -> None:
        """Batch-encode unique uncached texts once so daily replay never recomputes."""
        if not records:
            return
        unique_texts = list({self._record_semantic_text(r) for r in records})
        missing = [t for t in unique_texts if t not in self._text_vec_cache]
        if not missing:
            return
        if self._st_model is not None and len(missing) > max_dense_unique:
            # Hybrid fallback on huge unique batches to guarantee sub-second latency
            w_mat = self._word_hv.transform(missing).toarray()
            c_mat = self._char_hv.transform(missing).toarray()
            combined = np.hstack([w_mat * 0.78, c_mat * 0.22]).astype(np.float32)
            norms = np.linalg.norm(combined, axis=1, keepdims=True)
            norms[norms == 0.0] = 1.0
            vecs = combined / norms
        else:
            vecs = self._encode_uncached(missing)
        for txt, vec in zip(missing, vecs):
            self._text_vec_cache[txt] = vec

    def embed_texts(self, texts: Sequence[str]) -> np.ndarray:
        if not texts:
            return np.zeros((0, 1), dtype=np.float32)
        missing = [t for t in dict.fromkeys(texts) if t not in self._text_vec_cache]
        if missing:
            vecs = self._encode_uncached(missing)
            for txt, vec in zip(missing, vecs):
                self._text_vec_cache[txt] = vec
        return np.vstack([self._text_vec_cache[t] for t in texts])

    def pair_similarities(self, anchor: Record, candidates: Sequence[Record]) -> np.ndarray:
        """Compute O(K) dot product similarity between anchor and K candidates using cached vectors."""
        if not candidates:
            return np.zeros(0, dtype=np.float32)
        a_txt = self._record_semantic_text(anchor)
        a_vec = self._text_vec_cache.get(a_txt)
        if a_vec is None:
            a_vec = self.embed_texts([a_txt])[0]

        c_vecs = []
        missing_idx = []
        missing_txts = []
        for i, c in enumerate(candidates):
            t = self._record_semantic_text(c)
            v = self._text_vec_cache.get(t)
            if v is not None:
                c_vecs.append(v)
            else:
                c_vecs.append(None)
                missing_idx.append(i)
                missing_txts.append(t)
        if missing_txts:
            enc = self.embed_texts(missing_txts)
            for idx, v in zip(missing_idx, enc):
                c_vecs[idx] = v
        c_mat = np.vstack(c_vecs)
        return np.clip(c_mat @ a_vec, 0.0, 1.0)

    def similarity_matrix(self, records: Sequence[Record]) -> np.ndarray:
        if not records:
            return np.zeros((0, 0), dtype=np.float32)
        embeddings = self.embed_texts([self._record_semantic_text(r) for r in records])
        sim = cosine_similarity(embeddings)
        np.fill_diagonal(sim, 1.0)
        return np.clip(sim, 0.0, 1.0)

    def sparse_similarity_pairs(
        self,
        records: Sequence[Record],
        threshold: float,
        max_records: int = 1500,
    ) -> list[tuple[int, int, float]]:
        n = len(records)
        if n < 2:
            return []
        subset = records[-max_records:] if n > max_records else records
        texts = [self._record_semantic_text(r) for r in subset]
        vec = TfidfVectorizer(
            lowercase=True,
            stop_words="english",
            ngram_range=(1, 2),
            sublinear_tf=True,
            max_features=4000,
            dtype=np.float32,
        )
        mat = vec.fit_transform(texts)
        sim_sparse = (mat @ mat.T).tocoo()
        pairs: list[tuple[int, int, float]] = []
        offset = n - len(subset)
        for i, j, val in zip(sim_sparse.row, sim_sparse.col, sim_sparse.data):
            if i < j and val >= threshold:
                pairs.append((int(i + offset), int(j + offset), float(val)))
        return pairs

    def infer_failure_mode(self, records: Sequence[Record]) -> tuple[str, float]:
        explicit_modes = [r.failure_mode for r in records[:200] if r.failure_mode]
        if explicit_modes:
            counts: dict[str, int] = {}
            for m in explicit_modes:
                counts[m] = counts.get(m, 0) + 1
            return max(counts.items(), key=lambda kv: kv[1])[0], 1.0

        explicit_themes = [r.risk_theme for r in records[:200] if r.risk_theme]
        if explicit_themes:
            counts = {}
            for t in explicit_themes:
                counts[t] = counts.get(t, 0) + 1
            return max(counts.items(), key=lambda kv: kv[1])[0], 0.95

        sample = sorted(records[:500], key=lambda r: (-r.severity, r.day))[:25]
        combined_text = " ".join(dict.fromkeys(self._record_semantic_text(r) for r in sample))
        labels = list(self.failure_modes.keys())

        if self._failure_mode_vecs is None:
            self._failure_mode_vecs = self.embed_texts([self.failure_modes[lbl] for lbl in labels])
        query_vec = self.embed_texts([combined_text])
        sims = cosine_similarity(query_vec, self._failure_mode_vecs)[0]

        best_idx = int(np.argmax(sims))
        best_score = float(sims[best_idx])
        if best_score >= 0.12:
            return labels[best_idx], round(best_score, 3)

        apps = sorted({r.app for r in sample if r.app})
        procs = sorted({r.process for r in sample if r.process})
        ctrls = sorted({r.control for r in sample if r.control})
        anchor = apps[0] if apps else (procs[0] if procs else (ctrls[0] if ctrls else "Cross-Entity"))
        return f"Emerging Risk on {anchor}", round(best_score, 3)

    @staticmethod
    def shared_keywords(text_a: str, text_b: str) -> list[str]:
        stop = {
            "the", "and", "for", "with", "that", "this", "from", "into", "over",
            "have", "been", "were", "was", "are", "not", "but", "after", "before",
        }
        toks_a = {t for t in re.findall(r"[a-z0-9]{3,}", text_a.lower()) if t not in stop}
        toks_b = {t for t in re.findall(r"[a-z0-9]{3,}", text_b.lower()) if t not in stop}
        return sorted(toks_a & toks_b)[:8]

    @staticmethod
    def _record_semantic_text(record: Record) -> str:
        parts = [record.text]
        if record.failure_mode:
            parts.append(record.failure_mode)
        if record.risk_theme:
            parts.append(record.risk_theme)
        if record.process:
            parts.append(record.process)
        return " | ".join(parts)
