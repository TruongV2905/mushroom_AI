"""MinIO object storage client for FastAPI analysis and detection images."""

from __future__ import annotations

import logging
from io import BytesIO
from threading import Lock

from minio import Minio
from minio.error import S3Error

logger = logging.getLogger(__name__)


class MinioStorageError(RuntimeError):
    """Raised when uploading an image or checking a bucket in MinIO fails."""


class MinioStorage:
    """S3-compatible MinIO wrapper used by backend services."""

    def __init__(
        self,
        endpoint: str,
        access_key: str,
        secret_key: str,
        bucket: str,
        secure: bool = False,
        public_url: str = "",
    ) -> None:
        self.endpoint = endpoint
        self.bucket = bucket
        self.secure = secure
        scheme = "https" if secure else "http"
        self.public_url = public_url.strip().rstrip("/") or f"{scheme}://{endpoint}"
        self._client = Minio(
            endpoint=endpoint,
            access_key=access_key,
            secret_key=secret_key,
            secure=secure,
        )
        self._bucket_lock = Lock()
        self._verified_buckets: set[str] = set()

    def ensure_bucket(self, bucket: str | None = None) -> str:
        target = bucket or self.bucket
        with self._bucket_lock:
            if target in self._verified_buckets:
                return target
            try:
                if not self._client.bucket_exists(target):
                    self._client.make_bucket(target)
                    logger.info("Created MinIO bucket '%s'", target)
                self._verified_buckets.add(target)
            except (S3Error, OSError, Exception) as exc:
                raise MinioStorageError(
                    f"MinIO bucket check/create failed for '{target}' at {self.endpoint}: {exc}"
                ) from exc
        return target

    def upload_bytes(
        self,
        object_key: str,
        data: bytes,
        content_type: str = "image/jpeg",
        bucket: str | None = None,
    ) -> str:
        target_bucket = self.ensure_bucket(bucket)
        try:
            self._client.put_object(
                bucket_name=target_bucket,
                object_name=object_key,
                data=BytesIO(data),
                length=len(data),
                content_type=content_type,
            )
        except (S3Error, OSError, Exception) as exc:
            raise MinioStorageError(
                f"Failed to upload '{object_key}' to MinIO bucket '{target_bucket}': {exc}"
            ) from exc
        return f"{self.public_url}/{target_bucket}/{object_key}"

    def is_ready(self) -> bool:
        try:
            self.ensure_bucket(self.bucket)
            return True
        except MinioStorageError as exc:
            logger.warning("MinIO readiness check failed: %s", exc)
            return False
