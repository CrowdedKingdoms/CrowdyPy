"""Small helpers shared across the SDK."""

from __future__ import annotations

import base64
import secrets
from collections.abc import Collection, Mapping
from typing import Any

from .errors import CrowdyProtocolError

__all__ = [
    "PASS_MAX_BYTES",
    "SequenceAllocator",
    "bigint",
    "decode_base64",
    "encode_base64",
    "generate_crowdy_uuid",
    "pass_or_absent",
    "redacted_rich_repr",
    "validate_chunk_coordinates",
    "validate_crowdy_uuid",
]

#: The longest player pass a hub server reads, in bytes of UTF-8 (``vouch`` refuses a
#: longer one before it sends).
PASS_MAX_BYTES = 2048

_INT64_MIN = -(2**63)
_INT64_MAX = 2**63 - 1


class SequenceAllocator:
    """uint8 sequence numbers for correlating sends with server echoes and errors.

    Correlation only, never idempotency: the counter wraps at 256.
    """

    def __init__(self, seed: int = 1) -> None:
        self._next = seed & 0xFF

    def next(self) -> int:
        value = self._next
        self._next = (self._next + 1) & 0xFF
        return value


def generate_crowdy_uuid() -> str:
    """A random actor uuid: 32 lowercase hex characters (not an RFC 4122 UUID)."""
    return secrets.token_hex(16)


def validate_crowdy_uuid(uuid: str) -> None:
    if len(uuid.encode("utf-8")) != 32:
        raise CrowdyProtocolError("Crowdy UUID must be exactly 32 bytes when UTF-8 encoded")


def encode_base64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def decode_base64(value: str) -> bytes:
    return base64.b64decode(value)


def bigint(value: int | str) -> str:
    """A GraphQL ``BigInt`` argument: decimal strings on the wire, as everywhere on the platform."""
    if isinstance(value, bool):
        raise TypeError("a BigInt cannot be a bool")
    if isinstance(value, int):
        return str(value)
    text = str(value).strip()
    if not text or not (text.lstrip("-").isdigit()):
        raise CrowdyProtocolError(f"not a decimal BigInt: {value!r}")
    return text


def validate_chunk_coordinates(chunk: Mapping[str, Any]) -> None:
    for axis in ("x", "y", "z"):
        value = int(chunk[axis])
        if value < _INT64_MIN or value > _INT64_MAX:
            raise CrowdyProtocolError(f"Chunk coordinate {axis} is outside signed int64 range")


def pass_or_absent(value: object) -> str | None:
    """A player pass as an answer carried it, or ``None``. A pass is a string of 1 to
    :data:`PASS_MAX_BYTES` bytes of UTF-8: null, a missing field, a value of another type, an
    empty string and a longer one are all "no pass", so ``is not None`` never says there is
    a pass that cannot be shown to a hub server. CrowdyCPP's ``passOrAbsent``."""
    if not isinstance(value, str) or not value:
        return None
    # Each character is 1 to 4 bytes: count only when the length alone does not settle it.
    if len(value) > PASS_MAX_BYTES:
        return None
    if len(value) * 4 > PASS_MAX_BYTES and len(value.encode("utf-8")) > PASS_MAX_BYTES:
        return None
    return value


def redacted_rich_repr(struct: Any, secret: Collection[str]) -> list[tuple[str, Any]]:
    """What a struct that holds a credential answers ``rich`` (pretty printing, a log
    handler, a traceback that shows locals): every field, with the ``secret`` ones redacted.
    ``msgspec.Struct`` answers ``__rich_repr__`` with every field as it is, whatever
    ``__repr__`` says, so a struct that redacts its repr defines ``__rich_repr__`` with
    this as well."""
    return [
        (name, "<redacted>" if name in secret and getattr(struct, name) is not None else value)
        for name in struct.__struct_fields__
        for value in (getattr(struct, name),)
    ]
