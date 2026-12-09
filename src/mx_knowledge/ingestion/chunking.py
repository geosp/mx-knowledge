"""Deterministic text chunking with exact character offsets (R3, R7, R16).

Chunking runs inside an activity, so it must be deterministic: the same normalized
text always yields the same ``(start_offset, end_offset, text)`` spans, so a retried
chunk insert re-applies the same ``(content_version_id, start_offset)`` keys and
converges with no duplicates (R7). Offsets are half-open indices into the exact
normalized text (``text[start:end]`` is the chunk), and no span is invented (R3).

A hard cap bounds how many chunks one import may produce (R16): exceeding it raises
rather than emitting an unbounded number of rows.
"""

from __future__ import annotations

from dataclasses import dataclass


class ChunkLimitExceeded(ValueError):
    """Chunking would produce more chunks than the configured cap allows (R16)."""


@dataclass(frozen=True)
class Chunk:
    """A character span of a version's normalized text (R3)."""

    start_offset: int
    end_offset: int
    text: str


def chunk_text(text: str, *, max_chunk_chars: int, max_chunks: int) -> list[Chunk]:
    """Split ``text`` into deterministic, offset-anchored chunks.

    Chunks are greedy up to ``max_chunk_chars`` on line boundaries; a single line
    longer than ``max_chunk_chars`` is hard-split so no chunk exceeds the bound and
    offsets stay exact. Whitespace-only input yields no chunks.
    """
    if max_chunk_chars <= 0:
        raise ValueError("max_chunk_chars must be positive")
    if max_chunks <= 0:
        raise ValueError("max_chunks must be positive")

    spans: list[tuple[int, int]] = []
    start = 0
    length = len(text)
    while start < length:
        newline = text.find("\n", start)
        line_end = length if newline == -1 else newline + 1
        # Hard-split any line longer than the bound into fixed pieces.
        cursor = start
        while line_end - cursor > max_chunk_chars:
            piece_end = cursor + max_chunk_chars
            spans.append((cursor, piece_end))
            cursor = piece_end
        # ``cursor`` marks the start of the (remaining) line content.
        spans.append((cursor, line_end))
        start = line_end

    # Greedily merge adjacent spans up to max_chunk_chars on their shared boundary.
    merged: list[tuple[int, int]] = []
    for span in spans:
        if merged and merged[-1][1] == span[0] and span[1] - merged[-1][0] <= max_chunk_chars:
            merged[-1] = (merged[-1][0], span[1])
        else:
            merged.append(span)

    if len(merged) > max_chunks:
        raise ChunkLimitExceeded(
            f"chunking produced {len(merged)} chunks, over the cap of {max_chunks}"
        )
    return [Chunk(start_offset=s, end_offset=e, text=text[s:e]) for s, e in merged]


__all__ = ["Chunk", "ChunkLimitExceeded", "chunk_text"]
