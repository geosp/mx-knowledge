"""Offline unit tests for the configuration layer (phase 01 task 1.1, R16)."""

from __future__ import annotations

import pytest
from pydantic import ValidationError
from pydantic_settings.exceptions import SettingsError

from mx_knowledge.config import (
    DatabaseSettings,
    IngestionSettings,
    ObjectStoreSettings,
    SecretsError,
)


def test_database_url_builds_from_parts() -> None:
    db = DatabaseSettings(
        host="db", port=5433, user="u", password="p", database="d", _env_file=None
    )
    assert db.url() == "postgresql+asyncpg://u:p@db:5433/d"


def test_database_url_refuses_empty_password() -> None:
    db = DatabaseSettings(password=None, _env_file=None)
    with pytest.raises(SecretsError, match="DB_PASSWORD"):
        db.url()


def test_object_store_requires_credentials() -> None:
    store = ObjectStoreSettings(access_key="", secret_key=None, _env_file=None)
    with pytest.raises(SecretsError, match="OBJECT_STORE"):
        store.validate_secrets()
    ObjectStoreSettings(access_key="a", secret_key="b", _env_file=None).validate_secrets()


def test_ingestion_bounds_positive() -> None:
    s = IngestionSettings(_env_file=None)
    assert s.max_request_body_bytes > 0
    assert s.max_chunk_count > 0
    assert "text/plain" in s.accepted_content_types
    with pytest.raises(ValidationError):
        IngestionSettings(max_chunk_count=0, _env_file=None)


def test_accepted_content_types_are_text_only(monkeypatch: pytest.MonkeyPatch) -> None:
    # P03-N6: widening the accepted list to a reserved type would route it to the
    # TEXT provider and store raw bytes - the config itself must refuse that.
    monkeypatch.setenv("INGESTION_ACCEPTED_CONTENT_TYPES", "text/plain,application/pdf")
    with pytest.raises((ValidationError, SettingsError)):
        IngestionSettings()
    monkeypatch.setenv("INGESTION_ACCEPTED_CONTENT_TYPES", "text/plain,text/markdown")
    assert IngestionSettings().accepted_content_types == ["text/plain", "text/markdown"]


def test_accepted_content_types_accepts_both_documented_env_forms(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The .env.example documents a JSON array (the IN7 fix corrected the comment to
    # that form); the CSV form is what other list-free env settings use. Both must
    # parse, and a reserved type must be refused in either form.
    monkeypatch.setenv("INGESTION_ACCEPTED_CONTENT_TYPES", '["text/plain", "text/markdown"]')
    assert IngestionSettings().accepted_content_types == ["text/plain", "text/markdown"]
    monkeypatch.setenv("INGESTION_ACCEPTED_CONTENT_TYPES", "text/plain , text/markdown")
    assert IngestionSettings().accepted_content_types == ["text/plain", "text/markdown"]
    for reserved in ('["text/plain", "application/pdf"]', "text/plain,application/pdf"):
        monkeypatch.setenv("INGESTION_ACCEPTED_CONTENT_TYPES", reserved)
        with pytest.raises(ValidationError):
            IngestionSettings()


def test_accepted_content_types_rejects_an_empty_list(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # An empty accepted list is valid-but-useless: it silently refuses every
    # submission. The sibling int bounds refuse non-positive values; the list must
    # likewise refuse empty (both the CSV and JSON forms), so a mis-set config fails
    # at startup instead of disabling ingestion.
    for empty in ("", "[]"):
        monkeypatch.setenv("INGESTION_ACCEPTED_CONTENT_TYPES", empty)
        with pytest.raises(ValidationError):
            IngestionSettings()
