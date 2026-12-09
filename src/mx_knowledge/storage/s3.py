"""S3-compatible blob store adapter (boto3). SeaweedFS is the default provider.

Sync boto3 calls are run on a worker thread so the async application never blocks
the event loop. Every boto3/botocore exception is translated to the narrow
blob-store taxonomy so callers never see SDK types (D2).
"""

from __future__ import annotations

import asyncio
from typing import Any

import boto3
from botocore.config import Config as BotoConfig
from botocore.exceptions import BotoCoreError, ClientError
from botocore.exceptions import ConnectionError as BotoConnectionError

from mx_knowledge.config import ObjectStoreSettings
from mx_knowledge.storage.blobstore import (
    BlobRef,
    BlobStat,
    NotFoundError,
    UnauthorizedError,
    UnavailableError,
)

_NOT_FOUND = {"NoSuchKey", "NotFound", "404"}
_UNAUTHORIZED = {
    "AccessDenied",
    "403",
    "InvalidAccessKeyId",
    "SignatureDoesNotMatch",
}


class S3BlobStore:
    def __init__(
        self,
        *,
        endpoint: str,
        region: str,
        bucket: str,
        access_key: str,
        secret_key: str,
        client: Any | None = None,
    ) -> None:
        self.bucket = bucket
        self._client = client or boto3.client(
            "s3",
            endpoint_url=endpoint,
            region_name=region,
            aws_access_key_id=access_key,
            aws_secret_access_key=secret_key,
            config=BotoConfig(signature_version="s3v4", s3={"addressing_style": "path"}),
        )

    @classmethod
    def from_settings(cls, settings: ObjectStoreSettings) -> S3BlobStore:
        settings.validate_secrets()
        return cls(
            endpoint=settings.endpoint,
            region=settings.region,
            bucket=settings.bucket,
            access_key=settings.access_key,
            secret_key=settings.secret_key or "",
        )

    def _translate(self, exc: Exception) -> Exception:
        if isinstance(exc, ClientError):
            code = str(exc.response.get("Error", {}).get("Code", ""))
            status = exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode")
            if code in _NOT_FOUND or status == 404:
                return NotFoundError(str(exc))
            if code in _UNAUTHORIZED or status == 403:
                return UnauthorizedError(str(exc))
            return UnavailableError(str(exc))
        if isinstance(exc, BotoConnectionError):
            return UnavailableError(str(exc))
        if isinstance(exc, BotoCoreError):
            return UnavailableError(str(exc))
        return UnavailableError(str(exc))

    # -- sync bodies (run via to_thread) -------------------------------------

    def _put(self, key: str, data: bytes) -> None:
        self._client.put_object(Bucket=self.bucket, Key=key, Body=data)

    def _get(self, key: str) -> bytes:
        obj = self._client.get_object(Bucket=self.bucket, Key=key)
        body: bytes = obj["Body"].read()
        return body

    def _stat(self, key: str) -> int:
        head = self._client.head_object(Bucket=self.bucket, Key=key)
        return int(head["ContentLength"])

    def _delete(self, key: str) -> None:
        self._client.delete_object(Bucket=self.bucket, Key=key)

    def _list(self) -> list[str]:
        keys: list[str] = []
        paginator = self._client.get_paginator("list_objects_v2")
        for page in paginator.paginate(Bucket=self.bucket):
            keys.extend(item["Key"] for item in page.get("Contents", []))
        return keys

    # -- async surface ------------------------------------------------------

    async def put(self, data: bytes) -> BlobRef:
        ref = BlobRef.from_bytes(data)
        try:
            await asyncio.to_thread(self._put, ref.key, data)
        except (ClientError, BotoCoreError) as exc:
            raise self._translate(exc) from exc
        return ref

    async def get(self, ref: BlobRef) -> bytes:
        try:
            return await asyncio.to_thread(self._get, ref.key)
        except (ClientError, BotoCoreError) as exc:
            raise self._translate(exc) from exc

    async def stat(self, ref: BlobRef) -> BlobStat:
        try:
            size = await asyncio.to_thread(self._stat, ref.key)
        except (ClientError, BotoCoreError) as exc:
            raise self._translate(exc) from exc
        return BlobStat(key=ref.key, size_bytes=size)

    async def delete(self, ref: BlobRef) -> None:
        # Untested this slice (D2); present for interface completeness.
        try:
            await asyncio.to_thread(self._delete, ref.key)
        except (ClientError, BotoCoreError) as exc:
            raise self._translate(exc) from exc

    async def list_objects(self) -> list[str]:
        # Untested this slice (D2); present for interface completeness.
        try:
            return await asyncio.to_thread(self._list)
        except (ClientError, BotoCoreError) as exc:
            raise self._translate(exc) from exc

    def ensure_bucket(self) -> None:
        """Create the bucket if it does not exist (SeaweedFS has no auto-bucket)."""
        try:
            self._client.head_bucket(Bucket=self.bucket)
        except ClientError as exc:
            code = str(exc.response.get("Error", {}).get("Code", ""))
            status = exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode")
            if code in _NOT_FOUND or status == 404:
                self._client.create_bucket(Bucket=self.bucket)
            else:
                raise
