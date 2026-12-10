"""MinIO object storage repository for uploaded JPEG images."""

from __future__ import annotations

import hashlib
import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass
from io import BytesIO
from threading import Lock

from minio import Minio
from minio.error import S3Error

logger = logging.getLogger(__name__)


class StorageUploadError(RuntimeError):
    """Raised when uploading an image to MinIO fails."""


@dataclass(frozen=True)
class UploadResult:
    bucket: str
    object_key: str
    size_bytes: int
    etag: str


class ObjectStorage(ABC):
    """Repository interface for object storage."""

    @abstractmethod
    def ensure_bucket(self, bucket: str) -> None:
        """Create the bucket if it does not already exist."""

    @abstractmethod
    def upload_jpeg(self, bucket: str, object_key: str, data: bytes) -> UploadResult:
        """Upload JPEG bytes and return storage metadata."""

    @abstractmethod
    def is_ready(self, default_bucket: str) -> bool:
        """Verify storage backend connectivity."""


class MinioObjectStorage(ObjectStorage):
    """S3-compatible MinIO storage repository."""

    def __init__(
        self,
        endpoint: str,
        access_key: str,
        secret_key: str,
        secure: bool = False,
    ) -> None:
        self.endpoint = endpoint
        self._client = Minio(
            endpoint=endpoint,
            access_key=access_key,
            secret_key=secret_key,
            secure=secure,
        )
        self._bucket_lock = Lock()
        self._verified_buckets: set[str] = set()

    def ensure_bucket(self, bucket: str) -> None:
        with self._bucket_lock:
            if bucket in self._verified_buckets:
                return
            try:
                if not self._client.bucket_exists(bucket):
                    self._client.make_bucket(bucket)
                    logger.info("Created MinIO bucket '%s'", bucket)
                self._verified_buckets.add(bucket)
            except (S3Error, OSError, Exception) as exc:
                raise StorageUploadError(
                    f"MinIO bucket check/create failed for '{bucket}' at {self.endpoint}: {exc}"
                ) from exc

    def upload_jpeg(self, bucket: str, object_key: str, data: bytes) -> UploadResult:
        self.ensure_bucket(bucket)
        try:
            res = self._client.put_object(
                bucket_name=bucket,
                object_name=object_key,
                data=BytesIO(data),
                length=len(data),
                content_type="image/jpeg",
            )
        except (S3Error, OSError, Exception) as exc:
            raise StorageUploadError(
                f"Failed to upload '{object_key}' to MinIO bucket '{bucket}': {exc}"
            ) from exc
        return UploadResult(
            bucket=bucket,
            object_key=object_key,
            size_bytes=len(data),
            etag=(res.etag or "").strip('"'),
        )

    def is_ready(self, default_bucket: str) -> bool:
        try:
            self.ensure_bucket(default_bucket)
            return True
        except StorageUploadError as exc:
            logger.warning("MinIO readiness check failed: %s", exc)
            return False


class InMemoryObjectStorage(ObjectStorage):
    """In-memory storage repository for unit tests and dry-run mode."""

    def __init__(self) -> None:
        self._lock = Lock()
        self.objects: dict[tuple[str, str], bytes] = {}

    def ensure_bucket(self, bucket: str) -> None:
        return None

    def upload_jpeg(self, bucket: str, object_key: str, data: bytes) -> UploadResult:
        with self._lock:
            self.objects[(bucket, object_key)] = data
        etag = hashlib.md5(data, usedforsecurity=False).hexdigest()
        return UploadResult(
            bucket=bucket,
            object_key=object_key,
            size_bytes=len(data),
            etag=etag,
        )

    def is_ready(self, default_bucket: str) -> bool:
        return True
