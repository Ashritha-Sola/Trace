"""Persistence for Trace: users and sessions, the dataset library, and assistant settings.

PostgreSQL is the deployment database (DATABASE_URL=postgresql+psycopg://...). When DATABASE_URL is
not set, the same schema is created in a SQLite file inside the state directory, so the app and its
test-suite still run fully offline.

What lives here and what does not:
- users, sessions            -> authentication
- datasets, dataset_files    -> every uploaded dataset, byte-for-byte, so it can be re-loaded and
                                re-computed after a restart (values are always recomputed from source)
- dataset_records            -> the canonical evidence records extracted from each dataset (queryable)
- app_settings               -> runtime overrides, e.g. the AI assistant configuration
The replay engine itself (knowledge graph, temporal scoring) stays in memory: it is rebuilt from
these records on load and is not a database workload.
"""

from __future__ import annotations

import logging
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Iterator

from contextlib import contextmanager

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    LargeBinary,
    String,
    Text,
    create_engine,
    delete,
    select,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.engine import Engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker


logger = logging.getLogger(__name__)
JsonType = JSON().with_variant(JSONB(), "postgresql")


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def new_id() -> str:
    return uuid.uuid4().hex


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    username: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(16), default="analyst")  # admin | analyst
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AuthSession(Base):
    __tablename__ = "sessions"
    # Only the SHA-256 of the bearer token is stored; a database leak does not leak live sessions.
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class StoredDataset(Base):
    __tablename__ = "datasets"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(255))
    uploaded_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    file_count: Mapped[int] = mapped_column(Integer, default=0)
    adapter: Mapped[str] = mapped_column(String(32), default="generic")  # challenge_folder | generic
    records_extracted: Mapped[int] = mapped_column(Integer, default=0)
    entities_extracted: Mapped[int] = mapped_column(Integer, default=0)
    max_day: Mapped[int] = mapped_column(Integer, default=0)
    summary: Mapped[dict[str, Any]] = mapped_column(JsonType, default=dict)


class StoredDatasetFile(Base):
    __tablename__ = "dataset_files"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    dataset_id: Mapped[str] = mapped_column(ForeignKey("datasets.id", ondelete="CASCADE"), index=True)
    filename: Mapped[str] = mapped_column(String(255))
    size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    content: Mapped[bytes] = mapped_column(LargeBinary)


class StoredRecord(Base):
    __tablename__ = "dataset_records"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    dataset_id: Mapped[str] = mapped_column(ForeignKey("datasets.id", ondelete="CASCADE"), index=True)
    record_id: Mapped[str] = mapped_column(String(255), index=True)
    day: Mapped[int] = mapped_column(Integer, index=True)
    type: Mapped[str] = mapped_column(String(32), index=True)
    severity: Mapped[float] = mapped_column(default=0.0)
    app: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    text: Mapped[str] = mapped_column(Text, default="")
    payload: Mapped[dict[str, Any]] = mapped_column(JsonType, default=dict)


class AppSetting(Base):
    __tablename__ = "app_settings"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[dict[str, Any]] = mapped_column(JsonType, default=dict)
    updated_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class Database:
    """Thin wrapper owning the engine + session factory."""

    def __init__(self, url: str, connect_retries: int = 10, retry_delay_s: float = 1.5) -> None:
        self.url = url
        kwargs: dict[str, Any] = {"pool_pre_ping": True, "future": True}
        if url.startswith("sqlite"):
            kwargs["connect_args"] = {"check_same_thread": False}
        self.engine: Engine = create_engine(url, **kwargs)
        self._sessions = sessionmaker(bind=self.engine, expire_on_commit=False, future=True)
        self._create_schema(connect_retries, retry_delay_s)

    @property
    def backend(self) -> str:
        return self.engine.dialect.name  # "postgresql" | "sqlite"

    def _create_schema(self, retries: int, delay: float) -> None:
        # Postgres may still be starting when the API container boots: retry briefly.
        for attempt in range(1, max(1, retries) + 1):
            try:
                Base.metadata.create_all(self.engine)
                return
            except OperationalError:
                if attempt >= retries or self.backend == "sqlite":
                    raise
                logger.warning("Database not reachable (attempt %s/%s); retrying in %.1fs", attempt, retries, delay)
                time.sleep(delay)

    @contextmanager
    def session(self) -> Iterator[Session]:
        s = self._sessions()
        try:
            yield s
            s.commit()
        except Exception:
            s.rollback()
            raise
        finally:
            s.close()

    # ---- settings -------------------------------------------------------------------------
    def get_setting(self, key: str) -> dict[str, Any] | None:
        with self.session() as s:
            row = s.get(AppSetting, key)
            return dict(row.value) if row else None

    def put_setting(self, key: str, value: dict[str, Any], updated_by: str | None = None) -> None:
        with self.session() as s:
            row = s.get(AppSetting, key)
            if row is None:
                s.add(AppSetting(key=key, value=value, updated_by=updated_by))
            else:
                row.value = value
                row.updated_by = updated_by
                row.updated_at = utcnow()

    def delete_setting(self, key: str) -> None:
        with self.session() as s:
            s.execute(delete(AppSetting).where(AppSetting.key == key))

    # ---- dataset library ------------------------------------------------------------------
    def store_dataset(
        self,
        name: str,
        files: list[tuple[str, bytes]],
        sha256: str,
        uploaded_by: str | None,
        adapter: str,
        records: list[dict[str, Any]],
        entities_count: int,
        max_day: int,
        summary: dict[str, Any],
    ) -> str:
        with self.session() as s:
            ds = StoredDataset(
                name=name,
                uploaded_by=uploaded_by,
                sha256=sha256,
                size_bytes=sum(len(b) for _, b in files),
                file_count=len(files),
                adapter=adapter,
                records_extracted=len(records),
                entities_extracted=entities_count,
                max_day=max_day,
                summary=summary,
            )
            s.add(ds)
            s.flush()
            for fname, blob in files:
                s.add(StoredDatasetFile(dataset_id=ds.id, filename=fname, size_bytes=len(blob), content=blob))
            s.add_all(
                StoredRecord(
                    dataset_id=ds.id,
                    record_id=str(r["id"]),
                    day=int(r["day"]),
                    type=str(r["type"]),
                    severity=float(r.get("severity") or 0.0),
                    app=r.get("app"),
                    text=str(r.get("text") or ""),
                    payload=r,
                )
                for r in records
            )
            return ds.id

    def list_datasets(self) -> list[StoredDataset]:
        with self.session() as s:
            return list(s.scalars(select(StoredDataset).order_by(StoredDataset.created_at.desc())))

    def get_dataset(self, dataset_id: str) -> StoredDataset | None:
        with self.session() as s:
            return s.get(StoredDataset, dataset_id)

    def dataset_files(self, dataset_id: str) -> list[tuple[str, bytes]]:
        with self.session() as s:
            rows = s.scalars(
                select(StoredDatasetFile).where(StoredDatasetFile.dataset_id == dataset_id).order_by(StoredDatasetFile.id)
            )
            return [(r.filename, r.content) for r in rows]

    def find_dataset_by_hash(self, sha256: str) -> StoredDataset | None:
        with self.session() as s:
            return s.scalars(select(StoredDataset).where(StoredDataset.sha256 == sha256)).first()

    def delete_dataset(self, dataset_id: str) -> bool:
        with self.session() as s:
            ds = s.get(StoredDataset, dataset_id)
            if ds is None:
                return False
            # Explicit child deletes: SQLite does not enforce ON DELETE CASCADE by default.
            s.execute(delete(StoredRecord).where(StoredRecord.dataset_id == dataset_id))
            s.execute(delete(StoredDatasetFile).where(StoredDatasetFile.dataset_id == dataset_id))
            s.delete(ds)
            return True
