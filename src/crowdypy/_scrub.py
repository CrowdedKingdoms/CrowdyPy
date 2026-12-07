"""Taking a credential out of text that may be shown, and saying what is wrong with a token
without showing it. Not exported.

Three things live here, each used wherever a credential could reach a message, a log line
or an exception:

- :func:`token_problem` says why a Bearer token cannot travel in a header, in words that
  never hold the token.
- :func:`shown` is the one rule for a text a hub connection got from its gateway or its
  socket library: every copy of the connect token is taken out, as it is and
  percent-encoded to any depth, and so is whatever follows ``?token=`` however that was
  written.
- :data:`SOCKET_LOGGER` is the logger the SDK hands the ``websockets`` library, with a
  filter that keeps a request line's query, a header's value and a frame's contents out of
  every record.

Both clients share this module (``scripts/unasync.py`` leaves it out): put nothing that waits
in it.
"""

from __future__ import annotations

import logging
import re

__all__ = [
    "SOCKET_LOGGER",
    "holds_secret",
    "scrub_secret",
    "scrub_token_query",
    "shown",
    "token_problem",
]

#: A credential shorter than this is not searched for: it would match ordinary text.
SCRUB_MIN_CHARS = 8

_HEX = "0123456789abcdefABCDEF"


def token_problem(token: object) -> str | None:
    """Why ``token`` cannot be the Bearer token of a request, described and never shown, or
    ``None`` when it can. A token is a string of visible ASCII characters with no white
    space: an HTTP header carries nothing else, and an HTTP library that refuses a header
    names the whole value in its error.

    A token read from a file or an environment variable often ends in a line break, or
    starts with a byte-order mark. The token without them is the valid one: strip it where
    it is read."""
    if token is None:
        return "None"
    if not isinstance(token, str):
        return f"a value of type {type(token).__name__}"
    if not token:
        return "an empty string"
    found = []
    if any(char in " \t\n\r\x0b\x0c" for char in token):
        found.append("white space")
    if any(
        (ord(char) < 0x20 and char not in "\t\n\r\x0b\x0c") or ord(char) == 0x7F for char in token
    ):
        found.append("a control character")
    if any(ord(char) > 0x7F for char in token):
        found.append("a character outside ASCII")
    if not found:
        return None
    where = []
    if not 0x21 <= ord(token[0]) <= 0x7E:
        where.append("at its start")
    if not 0x21 <= ord(token[-1]) <= 0x7E:
        where.append("at its end")
    place = f" ({' and '.join(where)})" if where else ""
    return f"a string of {len(token)} characters that holds {' and '.join(found)}{place}"


# ---------------------------------------------------------------- one secret, any encoding


def _encoded_ends(text: str, at: int, byte: int) -> list[int]:
    """Where ``byte``, percent-encoded at ``at``, ends: ``%XX``, or the same with its percent
    sign encoded again any number of times (``%25XX``, ``%2525XX``). Hex digits of either
    case. Every reading is returned, because ``%25`` is itself the encoding of a percent
    sign."""
    ends: list[int] = []
    if at >= len(text) or text[at] != "%":
        return ends
    at += 1
    want = f"{byte:02x}"
    while at + 2 <= len(text):
        pair = text[at : at + 2]
        if pair[0] not in _HEX or pair[1] not in _HEX:
            break
        if pair.lower() == want:
            ends.append(at + 2)
        if pair != "25":
            break
        at += 2
    return ends


def _match_end(text: str, start: int, units: list[tuple[str, bytes]]) -> int:
    """Where a copy of the secret that starts at ``start`` ends, or -1. Each character is
    read as itself or as its UTF-8 bytes percent-encoded, in any mix."""
    # Depth-first over the (few) places where a character can be read two ways.
    stack = [(0, start)]
    while stack:
        index, at = stack.pop()
        if index == len(units):
            return at
        char, encoded = units[index]
        # The bytes of this character, each percent-encoded, read from `at`.
        ends = [at]
        for byte in encoded:
            ends = [end for begin in ends for end in _encoded_ends(text, begin, byte)]
            if not ends:
                break
        stack.extend((index + 1, end) for end in ends)
        if text.startswith(char, at):
            stack.append((index + 1, at + len(char)))
    return -1


def _copies(text: str, secret: str) -> list[tuple[int, int]]:
    units = [(char, char.encode("utf-8")) for char in secret]
    first = units[0][0]
    found: list[tuple[int, int]] = []
    at = 0
    while at < len(text):
        if text[at] != first and text[at] != "%":
            at += 1
            continue
        end = _match_end(text, at, units)
        if end == -1:
            at += 1
            continue
        found.append((at, end))
        at = end
    return found


def scrub_secret(text: str, secret: str | None, mark: str = "<token>") -> str:
    """``text`` with every copy of ``secret`` replaced by ``mark``: as it is, and
    percent-encoded with hex digits of either case, once or more than once (``%252F``), in
    any mix (a library or a gateway that quotes a URL may encode all of it, some of it, or
    none). Matched by hand: a compiled pattern would hold the secret, and the ``re`` module
    keeps compiled patterns."""
    if not secret or len(secret) < SCRUB_MIN_CHARS or not text:
        return text
    copies = _copies(text, secret)
    if not copies:
        return text
    out = []
    last = 0
    for start, end in copies:
        out.append(text[last:start])
        out.append(mark)
        last = end
    out.append(text[last:])
    return "".join(out)


# What introduces the connect token in a URL, however the URL was quoted: `?token=`,
# `&token=`, an entity-escaped `&amp;token=`, and the percent-encoded `%3Ftoken%3D` and
# `%26token%3D`, encoded once or more than once. What follows it, up to the next thing that
# can end a query value, is the token or what is left of it.
_TOKEN_IN_QUERY = re.compile(
    r"((?:[?&;]|&amp;|%(?:25)*(?:3f|26))token(?:=|%(?:25)*3d))(?:<token>)?[^\s'\"&#<>;]*",
    re.IGNORECASE,
)


def scrub_token_query(text: str, mark: str = "<token>") -> str:
    """``text`` with whatever follows ``?token=`` taken out, however the URL was quoted. It
    needs no knowledge of the token, so it also catches one that was cut short, encoded
    twice or escaped."""
    return _TOKEN_IN_QUERY.sub(lambda match: f"{match.group(1)}{mark}", text)


def shown(text: str, secret: str | None = None, mark: str = "<token>") -> str:
    """``text`` as a message, a log line or a listener may be given it: every copy of
    ``secret`` taken out (:func:`scrub_secret`), and whatever follows ``?token=``
    (:func:`scrub_token_query`). Every text of a hub connection goes through this one
    function."""
    return scrub_token_query(scrub_secret(text, secret, mark), mark)


def holds_secret(text: str, secret: str | None = None) -> bool:
    """Whether :func:`shown` would change ``text``: it holds the secret or a ``?token=``."""
    return shown(text, secret) != text


# ---------------------------------------------------------------- the socket library's log

# A frame as the `websockets` library logs it: a direction, the frame's kind, its contents
# (elided in the middle, so the start and the end of a long one are both there) and its
# length. The contents can be a subscription's first message, which holds the Bearer token,
# a vouch frame, which holds a player's pass, or a close reason a gateway wrote.
_FRAME = re.compile(r"^([<>]) (TEXT|BINARY|CONT|CLOSE|PING|PONG)\b.*?(\[[^\]]*\])?$", re.DOTALL)
# A header line: `> Name: value`. The values of these are never shown.
_HEADER = re.compile(
    r"^([<>]) (authorization|proxy-authorization|cookie|set-cookie|sec-websocket-protocol)"
    r"\s*:.*$",
    re.IGNORECASE | re.DOTALL,
)
_BEARER = re.compile(r"(Bearer\s+)[^\s'\"\\,}]+", re.IGNORECASE)


def _log_text(text: str) -> str:
    frame = _FRAME.match(text)
    if frame is not None:
        direction, kind, size = frame.group(1), frame.group(2), frame.group(3)
        return f"{direction} {kind} <contents not shown>{f' {size}' if size else ''}"
    header = _HEADER.match(text)
    if header is not None:
        return f"{header.group(1)} {header.group(2)}: <not shown>"
    return _BEARER.sub(lambda match: f"{match.group(1)}<token>", scrub_token_query(text))


class _SocketLogFilter(logging.Filter):
    """Rewrites every record of :data:`SOCKET_LOGGER` before a handler sees it. The rules
    need no knowledge of any token, so nothing here holds one."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            text = record.getMessage()
        except Exception:
            text = str(record.msg)
        text = _log_text(text)
        if record.exc_info:
            # A traceback's last line is the library's error, whose text can quote a URL or
            # a close reason. Its type and its scrubbed text are kept, and the traceback
            # with its frames is not.
            error = record.exc_info[1]
            if error is not None:
                said = _log_text(" ".join(str(error).split()))
                text = f"{text} ({type(error).__name__}: {said})"
            record.exc_info = None
            record.exc_text = None
        record.stack_info = None
        record.msg = text
        record.args = ()
        return True


#: The logger the SDK gives the ``websockets`` library for a subscription's socket and a hub
#: connection (0.44.0). The library logs the request line of the opening handshake, which
#: for a hub connection ends in the connect token, and the frames it sends, at DEBUG. Its
#: records reach your handlers under this name with the query, the credential headers and
#: every frame's contents taken out.
SOCKET_LOGGER = logging.getLogger("crowdypy.websockets")
if not any(isinstance(existing, _SocketLogFilter) for existing in SOCKET_LOGGER.filters):
    SOCKET_LOGGER.addFilter(_SocketLogFilter())
