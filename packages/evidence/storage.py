"""Private artifact storage adapters with size limits, redaction, and SHA-256 verification."""

from __future__ import annotations

import json
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import Engine, delete, select
from sqlalchemy.dialects.postgresql import insert

from db.models.entities import ArtifactBody
from packages.contracts.digest import sha256_bytes
from packages.evidence.redaction import redact_payload

_KEY_RE = re.compile(r"^[A-Za-z0-9._/\-]+$")


class ArtifactStoreError(RuntimeError):
    """Raised on unsafe artifact keys, oversized uploads, or integrity failures."""


@dataclass(frozen=True)
class StoredArtifact:
    key: str
    backend: str
    sha256: str
    size_bytes: int
    media_type: str
    redacted: bool
    retention_until: datetime


def _validate_key(key: str) -> str:
    normalized = key.lstrip("/").replace("\\", "/")
    if not normalized or ".." in normalized.split("/") or not _KEY_RE.match(normalized):
        raise ArtifactStoreError(f"Unsafe artifact key: {key!r}")
    return normalized


class ArtifactStore(ABC):
    @abstractmethod
    def put_bytes(
        self,
        key: str,
        data: bytes,
        *,
        media_type: str = "application/octet-stream",
        redacted: bool = True,
        retention_days: int = 30,
    ) -> StoredArtifact: ...

    def put_json(
        self,
        key: str,
        payload: Any,
        *,
        redact: bool = True,
        retention_days: int = 30,
    ) -> StoredArtifact:
        cleaned = redact_payload(payload) if redact else payload
        raw = (json.dumps(cleaned, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8")
        return self.put_bytes(
            key,
            raw,
            media_type="application/json",
            redacted=redact,
            retention_days=retention_days,
        )

    @abstractmethod
    def get_bytes(self, key: str, *, expected_sha256: str | None = None) -> bytes: ...

    @abstractmethod
    def delete(self, key: str) -> bool: ...


class LocalArtifactStore(ArtifactStore):
    """Filesystem-backed private artifact store for local development and tests."""

    def __init__(self, root_dir: Path, *, max_bytes: int = 25 * 1024 * 1024) -> None:
        self._root = root_dir.resolve()
        self._root.mkdir(parents=True, exist_ok=True)
        self._max_bytes = max_bytes

    def _resolve(self, key: str) -> Path:
        safe_key = _validate_key(key)
        target = (self._root / safe_key).resolve()
        if not target.is_relative_to(self._root):
            raise ArtifactStoreError(f"Artifact path escaped storage root: {key!r}")
        return target

    def put_bytes(
        self,
        key: str,
        data: bytes,
        *,
        media_type: str = "application/octet-stream",
        redacted: bool = True,
        retention_days: int = 30,
    ) -> StoredArtifact:
        if len(data) > self._max_bytes:
            raise ArtifactStoreError(
                f"Artifact size {len(data)} exceeds max allowed {self._max_bytes} bytes."
            )
        target = self._resolve(key)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        return StoredArtifact(
            key=_validate_key(key),
            backend="local",
            sha256=sha256_bytes(data),
            size_bytes=len(data),
            media_type=media_type,
            redacted=redacted,
            retention_until=datetime.now(UTC) + timedelta(days=retention_days),
        )

    def get_bytes(self, key: str, *, expected_sha256: str | None = None) -> bytes:
        target = self._resolve(key)
        if not target.is_file():
            raise FileNotFoundError(f"Artifact not found: {key}")
        raw = target.read_bytes()
        if expected_sha256 and sha256_bytes(raw) != expected_sha256:
            raise ArtifactStoreError(f"Integrity check failed for artifact {key}.")
        return raw

    def delete(self, key: str) -> bool:
        target = self._resolve(key)
        if target.is_file():
            target.unlink()
            return True
        return False


class PostgresArtifactStore(ArtifactStore):
    """Keep evidence across restarts using the coordinator database."""

    def __init__(self, engine: Engine, max_bytes: int) -> None:
        self.engine = engine
        self.max_bytes = max_bytes

    def put_bytes(self, key: str, data: bytes, *, media_type: str = "application/octet-stream",
                  redacted: bool = True, retention_days: int = 30) -> StoredArtifact:
        key = _validate_key(key)
        if len(data) > self.max_bytes:
            raise ArtifactStoreError(f"Artifact exceeds {self.max_bytes} bytes.")
        stmt = insert(ArtifactBody).values(key=key, body=data)
        with self.engine.begin() as conn:
            conn.execute(stmt.on_conflict_do_update(index_elements=[ArtifactBody.key],
                                                    set_={"body": stmt.excluded.body}))
        return StoredArtifact(key, "postgres", sha256_bytes(data), len(data), media_type,
                              redacted, datetime.now(UTC) + timedelta(days=retention_days))

    def get_bytes(self, key: str, *, expected_sha256: str | None = None) -> bytes:
        key = _validate_key(key)
        with self.engine.connect() as conn:
            body = conn.scalar(select(ArtifactBody.body).where(ArtifactBody.key == key))
        if body is None:
            raise FileNotFoundError(key)
        raw = bytes(body)
        if expected_sha256 and sha256_bytes(raw) != expected_sha256:
            raise ArtifactStoreError(f"Integrity check failed for {key}.")
        return raw

    def delete(self, key: str) -> bool:
        with self.engine.begin() as conn:
            return conn.execute(delete(ArtifactBody).where(ArtifactBody.key == _validate_key(key))).rowcount > 0


class S3ArtifactStore(ArtifactStore):
    """Private S3-compatible artifact store (DigitalOcean Spaces, AWS S3, MinIO, R2)."""

    def __init__(
        self,
        *,
        bucket: str,
        endpoint_url: str | None = None,
        region: str = "auto",
        access_key_id: str | None = None,
        secret_access_key: str | None = None,
        max_bytes: int = 25 * 1024 * 1024,
    ) -> None:
        import boto3  # noqa: PLC0415

        self._bucket = bucket
        self._max_bytes = max_bytes
        self._client = boto3.client(
            "s3",
            endpoint_url=endpoint_url or None,
            region_name=region,
            aws_access_key_id=access_key_id or None,
            aws_secret_access_key=secret_access_key or None,
        )

    def put_bytes(
        self,
        key: str,
        data: bytes,
        *,
        media_type: str = "application/octet-stream",
        redacted: bool = True,
        retention_days: int = 30,
    ) -> StoredArtifact:
        if len(data) > self._max_bytes:
            raise ArtifactStoreError(
                f"Artifact size {len(data)} exceeds max allowed {self._max_bytes} bytes."
            )
        safe_key = _validate_key(key)
        digest = sha256_bytes(data)
        self._client.put_object(
            Bucket=self._bucket,
            Key=safe_key,
            Body=data,
            ContentType=media_type,
            ACL="private",
            Metadata={"sha256": digest, "redacted": str(redacted).lower()},
        )
        return StoredArtifact(
            key=safe_key,
            backend="s3",
            sha256=digest,
            size_bytes=len(data),
            media_type=media_type,
            redacted=redacted,
            retention_until=datetime.now(UTC) + timedelta(days=retention_days),
        )

    def get_bytes(self, key: str, *, expected_sha256: str | None = None) -> bytes:
        safe_key = _validate_key(key)
        obj = self._client.get_object(Bucket=self._bucket, Key=safe_key)
        raw = obj["Body"].read()
        if expected_sha256 and sha256_bytes(raw) != expected_sha256:
            raise ArtifactStoreError(f"Integrity check failed for S3 artifact {safe_key}.")
        return raw

    def delete(self, key: str) -> bool:
        safe_key = _validate_key(key)
        self._client.delete_object(Bucket=self._bucket, Key=safe_key)
        return True


def build_artifact_store(
    *,
    backend: str,
    engine: Engine | None = None,
    local_dir: Path,
    max_bytes: int = 25 * 1024 * 1024,
    bucket: str = "",
    endpoint_url: str = "",
    region: str = "auto",
    access_key_id: str = "",
    secret_access_key: str = "",
) -> ArtifactStore:
    if backend == "postgres":
        if engine is None or engine.dialect.name != "postgresql":
            raise ArtifactStoreError("PostgreSQL artifact storage requires a PostgreSQL engine.")
        return PostgresArtifactStore(engine, max_bytes)
    if backend == "local":
        return LocalArtifactStore(local_dir, max_bytes=max_bytes)
    if backend == "s3":
        if not bucket:
            raise ArtifactStoreError("OBJECT_STORAGE_BUCKET is required when ARTIFACT_STORAGE_BACKEND=s3.")
        return S3ArtifactStore(
            bucket=bucket,
            endpoint_url=endpoint_url or None,
            region=region,
            access_key_id=access_key_id or None,
            secret_access_key=secret_access_key or None,
            max_bytes=max_bytes,
        )
    raise ArtifactStoreError(f"Unsupported ARTIFACT_STORAGE_BACKEND: {backend!r}")
