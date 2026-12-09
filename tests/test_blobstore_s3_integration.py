"""SeaweedFS (S3) blob-store contract test (task 4.2). Runs under -m integration."""

from __future__ import annotations

import asyncio

import pytest
from blobstore_contract import assert_blob_store_contract

from mx_knowledge.config import get_settings
from mx_knowledge.storage.s3 import S3BlobStore

pytestmark = pytest.mark.integration


@pytest.fixture(scope="session")
def s3_store() -> S3BlobStore:
    store = S3BlobStore.from_settings(get_settings().object_store)
    store.ensure_bucket()
    return store


def test_s3_blob_store_contract(s3_store: S3BlobStore) -> None:
    asyncio.run(assert_blob_store_contract(s3_store))
