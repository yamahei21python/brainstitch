"""reemit.py - Shared pure module for chunk format build, parse, and reassembly.

Conforms to SPEC.md v1.0 §3.4.
"""

from __future__ import annotations

import base64
import hashlib
import re
from typing import Dict, List, Optional, Tuple

CHUNK_SIZE = 6000
WRAP_WIDTH = 76
MAX_REEMIT_BYTES = 2 * 1024 * 1024  # 2 MiB


class ReemitConflictError(ValueError):
    """Raised when conflicting payloads are encountered for the same chunk index."""
    pass


class ReemitIntegrityError(ValueError):
    """Raised when reassembled data does not match the expected SHA256."""
    pass


class ReemitParseResult:
    """Result of parsing REEMIT blocks or refusal lines."""

    def __init__(
        self,
        status: str,  # 'ok', 'incomplete', 'refused', 'corrupt'
        path: Optional[str] = None,
        data: Optional[bytes] = None,
        sha256: Optional[str] = None,
        expected_chunks: int = 0,
        received_chunks: Optional[Dict[int, str]] = None,
        refusal_reason: Optional[str] = None,
        error: Optional[str] = None,
    ):
        self.status = status
        self.path = path
        self.data = data
        self.sha256 = sha256
        self.expected_chunks = expected_chunks
        self.received_chunks = received_chunks or {}
        self.refusal_reason = refusal_reason
        self.error = error

    @property
    def is_ok(self) -> bool:
        return self.status == "ok"

    @property
    def is_complete(self) -> bool:
        return self.status == "ok"

    @property
    def is_incomplete(self) -> bool:
        return self.status == "incomplete"

    @property
    def is_refused(self) -> bool:
        return self.status == "refused"

    @property
    def is_corrupt(self) -> bool:
        return self.status == "corrupt"

    def __repr__(self) -> str:
        return (
            f"ReemitParseResult(status={self.status!r}, path={self.path!r}, "
            f"bytes={len(self.data) if self.data is not None else None}, "
            f"expected_chunks={self.expected_chunks}, "
            f"received_count={len(self.received_chunks)}, "
            f"refusal_reason={self.refusal_reason!r})"
        )


def wrap_lines(text: str, width: int = WRAP_WIDTH) -> str:
    """Wraps text into lines of at most width characters."""
    if not text:
        return ""
    return "\n".join(text[i : i + width] for i in range(0, len(text), width))


def build_reemit_refusal(path: str, reason: str = "too-large") -> str:
    """Builds a REEMIT refusal line according to §3.1.3."""
    return f"REEMIT-REFUSED {path} {reason}\n"


def build_reemit_chunks(path: str, data: bytes, check_max_size: bool = True) -> str:
    """Builds REEMIT chunk blocks according to §3.4.

    If check_max_size is True and data exceeds 2 MiB, returns a REEMIT-REFUSED line.
    """
    if check_max_size and len(data) > MAX_REEMIT_BYTES:
        return build_reemit_refusal(path, "too-large")

    file_sha256 = hashlib.sha256(data).hexdigest().lower()
    full_b64 = base64.b64encode(data).decode("ascii")

    if len(full_b64) == 0:
        chunk_pieces = []
    else:
        chunk_pieces = [
            full_b64[i : i + CHUNK_SIZE] for i in range(0, len(full_b64), CHUNK_SIZE)
        ]

    num_chunks = len(chunk_pieces)
    lines: List[str] = [f"REEMIT-BEGIN path={path} chunks={num_chunks} sha256={file_sha256}"]

    for idx, piece in enumerate(chunk_pieces):
        lines.append(f"REEMIT-CHUNK path={path} index={idx}")
        lines.append(wrap_lines(piece, WRAP_WIDTH))

    lines.append(f"REEMIT-END path={path}")
    return "\n".join(lines) + "\n"


# Alias for convenience
build_reemit = build_reemit_chunks


_REFUSED_RE = re.compile(r"^REEMIT-REFUSED\s+(\S+)\s+(\S+)\s*$")
_BEGIN_RE = re.compile(
    r"^REEMIT-BEGIN\s+path=(.+?)\s+chunks=(\d+)\s+sha256=([0-9a-fA-F]{64})\s*$"
)
_CHUNK_RE = re.compile(r"^REEMIT-CHUNK\s+path=(.+?)\s+index=(\d+)\s*$")
_END_RE = re.compile(r"^REEMIT-END\s+path=(.+?)\s*$")


def parse_reemit(text: str, target_path: Optional[str] = None) -> ReemitParseResult:
    """Parses REEMIT blocks or refusal from text (even if surrounded by prose).

    Args:
        text: The raw text string containing REEMIT blocks or refusal.
        target_path: Optional path to filter for. If None, uses the path from
          the first matching REEMIT block or refusal.

    Returns:
        ReemitParseResult with status 'ok', 'incomplete', 'refused', or 'corrupt'.

    Raises:
        ReemitConflictError: If conflicting payloads exist for the same chunk index.
    """
    lines = text.splitlines()

    # 1. Check for refusal line first
    for line in lines:
        stripped = line.strip()
        m_refused = _REFUSED_RE.match(stripped)
        if m_refused:
            refused_path, reason = m_refused.group(1), m_refused.group(2)
            if target_path is None or refused_path == target_path:
                return ReemitParseResult(
                    status="refused",
                    path=refused_path,
                    refusal_reason=reason,
                )

    # 2. Parse chunk blocks
    in_block = False
    current_path: Optional[str] = None
    expected_chunks: int = 0
    expected_sha256: Optional[str] = None

    current_chunk_idx: Optional[int] = None
    current_chunk_lines: List[str] = []
    received_chunks: Dict[int, str] = {}
    end_seen = False

    def finalize_current_chunk():
        nonlocal current_chunk_idx, current_chunk_lines, received_chunks
        if current_chunk_idx is not None:
            payload = "".join(current_chunk_lines)
            if current_chunk_idx in received_chunks:
                if received_chunks[current_chunk_idx] != payload:
                    raise ReemitConflictError(
                        f"Conflicting payload for chunk index {current_chunk_idx}"
                    )
            else:
                received_chunks[current_chunk_idx] = payload
            current_chunk_idx = None
            current_chunk_lines = []

    for line in lines:
        stripped = line.strip()

        if not in_block:
            m_begin = _BEGIN_RE.match(stripped)
            if m_begin:
                blk_path = m_begin.group(1)
                if target_path is not None and blk_path != target_path:
                    continue
                in_block = True
                current_path = blk_path
                expected_chunks = int(m_begin.group(2))
                expected_sha256 = m_begin.group(3).lower()
                current_chunk_idx = None
                current_chunk_lines = []
                received_chunks = {}
                end_seen = False
            continue

        # In block
        m_end = _END_RE.match(stripped)
        if m_end and m_end.group(1) == current_path:
            finalize_current_chunk()
            end_seen = True
            break

        m_chunk = _CHUNK_RE.match(stripped)
        if m_chunk and m_chunk.group(1) == current_path:
            finalize_current_chunk()
            current_chunk_idx = int(m_chunk.group(2))
            current_chunk_lines = []
            continue

        if current_chunk_idx is not None:
            # We are inside a chunk payload
            if stripped:
                current_chunk_lines.append(stripped)

    if not in_block:
        return ReemitParseResult(
            status="incomplete",
            path=target_path,
            error="No REEMIT-BEGIN block found",
        )

    finalize_current_chunk()

    if not end_seen:
        return ReemitParseResult(
            status="incomplete",
            path=current_path,
            expected_chunks=expected_chunks,
            received_chunks=received_chunks,
            error="REEMIT-END not reached",
        )

    # Check for missing chunks: must have all indices 0 .. expected_chunks - 1
    missing_indices = [i for i in range(expected_chunks) if i not in received_chunks]
    if missing_indices:
        return ReemitParseResult(
            status="incomplete",
            path=current_path,
            expected_chunks=expected_chunks,
            received_chunks=received_chunks,
            error=f"Missing chunk indices: {missing_indices}",
        )

    # Reassemble in index order
    full_b64 = "".join(received_chunks[i] for i in range(expected_chunks))
    try:
        data = base64.b64decode(full_b64)
    except Exception as e:
        return ReemitParseResult(
            status="corrupt",
            path=current_path,
            expected_chunks=expected_chunks,
            received_chunks=received_chunks,
            error=f"Base64 decode failed: {e}",
        )

    actual_sha256 = hashlib.sha256(data).hexdigest().lower()
    if expected_sha256 and actual_sha256 != expected_sha256:
        return ReemitParseResult(
            status="corrupt",
            path=current_path,
            data=data,
            sha256=actual_sha256,
            expected_chunks=expected_chunks,
            received_chunks=received_chunks,
            error=f"SHA256 mismatch: expected {expected_sha256}, got {actual_sha256}",
        )

    return ReemitParseResult(
        status="ok",
        path=current_path,
        data=data,
        sha256=actual_sha256,
        expected_chunks=expected_chunks,
        received_chunks=received_chunks,
    )
