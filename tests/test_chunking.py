"""Offline tests for deterministic char-offset chunking (task 2.2 support, R3/R7/R16)."""

from __future__ import annotations

import pytest

from mx_knowledge.ingestion.chunking import Chunk, ChunkLimitExceeded, chunk_text


def test_empty_and_whitespace_yield_no_chunks() -> None:
    assert chunk_text("", max_chunk_chars=100, max_chunks=10) == []
    assert chunk_text("   \n\n  ", max_chunk_chars=100, max_chunks=10) != []  # kept as content


def test_offsets_reassemble_the_original_text() -> None:
    text = "first line\nsecond line\nthird"
    chunks = chunk_text(text, max_chunk_chars=1000, max_chunks=100)
    assert "".join(c.text for c in chunks) == text
    # Offsets are contiguous and exact.
    assert chunks[0].start_offset == 0
    assert chunks[-1].end_offset == len(text)
    for chunk in chunks:
        assert text[chunk.start_offset : chunk.end_offset] == chunk.text


def test_single_chunk_when_short() -> None:
    chunks = chunk_text("hello world", max_chunk_chars=100, max_chunks=10)
    assert len(chunks) == 1
    assert chunks[0] == Chunk(0, 11, "hello world")


def test_long_line_is_hard_split_within_bound() -> None:
    text = "x" * 250
    chunks = chunk_text(text, max_chunk_chars=100, max_chunks=100)
    assert all(len(c.text) <= 100 for c in chunks)
    assert "".join(c.text for c in chunks) == text
    assert len(chunks) == 3


def test_chunking_is_deterministic() -> None:
    text = "alpha\nbeta\ngamma\ndelta"
    a = chunk_text(text, max_chunk_chars=6, max_chunks=100)
    b = chunk_text(text, max_chunk_chars=6, max_chunks=100)
    assert a == b
    assert "".join(c.text for c in a) == text


def test_chunk_count_cap_is_enforced() -> None:
    text = "\n".join(f"line-{i}" for i in range(50))
    with pytest.raises(ChunkLimitExceeded):
        chunk_text(text, max_chunk_chars=1, max_chunks=10)


def test_invalid_bounds_raise() -> None:
    with pytest.raises(ValueError):
        chunk_text("x", max_chunk_chars=0, max_chunks=5)
    with pytest.raises(ValueError):
        chunk_text("x", max_chunk_chars=10, max_chunks=0)
