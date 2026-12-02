"""What a client could not reach, and what a re-discovery did (0.42.0).

Under direct connect a game client's endpoint names one API instance. When that instance
stops answering, the client asks the shared origin (``discovery_url``) where its app is
served. The shared origin names what it believes is serving; the client is the one that
knows what it could not reach from where it runs. So it remembers those addresses for a few
minutes, and an answer that names one of them is not followed.

One module for the async client and the blocking one: nothing here waits. CrowdyCPP's
``crowdy/graphql/rediscover.hpp`` (``addressKey``, ``UnreachableAddresses``) and its
``RediscoverResult`` are the same rules; change them together.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass

__all__ = [
    "UNREACHABLE_ADDRESSES_MAX",
    "UNREACHABLE_ADDRESS_FORGET_MS",
    "RediscoverResult",
    "UnreachableAddresses",
    "UnreachableEndpoint",
    "address_key",
]


#: How many addresses a client remembers it could not reach.
UNREACHABLE_ADDRESSES_MAX = 8
#: How long an address is remembered after it was last reported, in milliseconds.
UNREACHABLE_ADDRESS_FORGET_MS = 5 * 60 * 1000


def address_key(url: str | None) -> str:
    """The address a URL names, for telling two URLs of one server from two servers: the host
    in lower case, with the port when it is not the scheme's own (80 for ``http`` and ``ws``,
    443 for ``https`` and ``wss``). The scheme, userinfo, path and query are dropped, so an
    instance's ``https://`` and ``wss://`` URLs give one key. A value without a scheme is read
    as ``host[:port][/path]``. Empty when there is no host."""
    if not isinstance(url, str):
        return ""
    rest = url.strip()
    scheme = ""
    if "://" in rest:
        scheme, _, rest = rest.partition("://")
    for stop in "/?#":
        rest = rest.partition(stop)[0]
    # Userinfo is not part of the address, and must not pass for the host.
    rest = rest.rpartition("@")[2]
    port = ""
    if rest.startswith("["):
        # An IPv6 literal keeps its brackets; a port follows the closing one.
        close = rest.find("]")
        if close < 0:
            return ""
        if rest[close + 1 : close + 2] == ":":
            port = rest[close + 2 :]
        host = rest[: close + 1]
    else:
        host, _, port = rest.partition(":")
    if not host:
        return ""
    scheme = scheme.lower()
    own_port = {"https": "443", "wss": "443", "http": "80", "ws": "80"}.get(scheme)
    key = host.lower()
    if port and port != own_port:
        key += f":{port}"
    return key


def _now_ms() -> float:
    return time.monotonic() * 1000


class UnreachableAddresses:
    """The addresses a client could not reach lately, so that a re-discovery answer (or a
    refresh's answer) naming one of them is not followed.

    Bounded and short-lived on purpose: at most :attr:`MAX_ADDRESSES`, each forgotten
    :attr:`FORGET_AFTER_MS` after it was last reported, because an address that did not answer
    a few minutes ago may be a restarted instance now. Thread-safe. ``now_ms`` is a time in
    milliseconds on any monotonic clock; left out, it is this process's."""

    #: How many addresses are remembered at once (:data:`UNREACHABLE_ADDRESSES_MAX`).
    MAX_ADDRESSES = UNREACHABLE_ADDRESSES_MAX
    #: How long an address is remembered after it was last reported, in milliseconds
    #: (:data:`UNREACHABLE_ADDRESS_FORGET_MS`).
    FORGET_AFTER_MS = UNREACHABLE_ADDRESS_FORGET_MS

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._entries: dict[str, float] = {}

    def remember(self, url: str | None, now_ms: float | None = None) -> None:
        """Remember the address ``url`` names. Reported again, its time starts again. When
        the list is full, the one reported longest ago makes room."""
        key = address_key(url)
        if not key:
            return
        now = _now_ms() if now_ms is None else now_ms
        with self._lock:
            self._entries = {
                known: at for known, at in self._entries.items() if now - at < self.FORGET_AFTER_MS
            }
            if key not in self._entries and len(self._entries) >= self.MAX_ADDRESSES:
                del self._entries[min(self._entries, key=self._entries.__getitem__)]
            self._entries[key] = now

    def contains(self, url: str | None, now_ms: float | None = None) -> bool:
        """Whether the address ``url`` names was reported within :attr:`FORGET_AFTER_MS`."""
        key = address_key(url)
        if not key:
            return False
        now = _now_ms() if now_ms is None else now_ms
        with self._lock:
            at = self._entries.get(key)
        return at is not None and now - at < self.FORGET_AFTER_MS

    def forget(self, url: str | None) -> None:
        """Forget the address ``url`` names: it answered."""
        with self._lock:
            self._entries.pop(address_key(url), None)

    def size(self, now_ms: float | None = None) -> int:
        """How many addresses are remembered now."""
        now = _now_ms() if now_ms is None else now_ms
        with self._lock:
            return sum(1 for at in self._entries.values() if now - at < self.FORGET_AFTER_MS)


@dataclass(frozen=True, slots=True)
class UnreachableEndpoint:
    """What the request path tells its unreachable handler
    (``AsyncGraphQLClient.set_unreachable_handler``): the endpoint a run of requests got no
    answer from."""

    #: The GraphQL endpoint those requests were sent to, which was still the client's when
    #: the last of them failed.
    endpoint: str
    #: How many requests in a row got no answer from it.
    failures: int
    #: The transport's account of the last one, one line. Show it; do not act on it.
    last_error: str = ""


@dataclass(frozen=True, slots=True)
class RediscoverResult:
    """What a re-discovery did (``client.rediscover_away_from``). CrowdyCPP's
    ``RediscoverResult``."""

    #: The client moved: its requests and its WebSocket endpoint go to ``endpoint``.
    moved: bool = False
    #: The GraphQL endpoint in use when the call returned, moved or not.
    endpoint: str = ""
    #: ``endpoint`` is on the shared origin (``discovery_url``) rather than on an instance's
    #: own address. True after a fall back to it, and for a client that was there all along.
    on_shared_origin: bool = False
    #: The call asked and there was nowhere else to go: re-discovery is not configured, the
    #: shared origin gave no answer (or the client knows no app to ask about), the answer
    #: named the endpoint already held, or it named only addresses the client could not
    #: reach and the shared origin was no way out (not configured, outside the estate,
    #: unreachable itself, or where the client already is).
    nowhere_else: bool = False
