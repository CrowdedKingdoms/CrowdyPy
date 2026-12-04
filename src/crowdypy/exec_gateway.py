"""The ck-exec gateway connection: call methods on, and subscribe to topics of, the server
halves of mods (CrowdyJS's ``ExecConnection``).

One WebSocket to the gateway of the host ``client.exec.endpoint()`` names, binary frames
(:func:`encode_exec_frame` / :func:`decode_exec_frame`, checked against the platform's
shared frame fixture), msgpack payloads. A dropped connection is redialed with backoff and
its subscriptions renewed; a ``Moved`` reply redials to the new host and retries the call.

A connection is a player's, a developer's, or an organization's game server's
(``client.exec.connect_as_server``, ck-exec 0.25.0). Only a server's may call for one of the
organization's players (``call_as``); its connect token comes from the organization's org
token, which stays on a server the organization runs and never goes to a player's device.

:class:`AsyncExecConnection` runs in an asyncio loop; :class:`ExecConnection` is the blocking
twin, with a reader thread (push handlers run on it).
"""

from __future__ import annotations

import asyncio
import contextlib
import random
import threading
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, NamedTuple
from urllib.parse import quote

import msgspec

from crowdypy._no_redirect import (
    no_redirect_connect,
    socket_was_redirected,
    upgrade_was_redirected,
)
from crowdypy._scrub import SOCKET_LOGGER, holds_secret, scrub_secret, shown
from crowdypy.domains.exec import (
    EXEC_PASS_INVALID,
    CrowdyExecError,
    ExecEndpoint,
    ExecStatus,
    _gateway_name,
    exec_status,
)
from crowdypy.errors import ApiFailure, api_failure_of
from crowdypy.utils import PASS_MAX_BYTES

if TYPE_CHECKING:
    from websockets.asyncio.client import ClientConnection as AsyncSocket
    from websockets.sync.client import ClientConnection as SyncSocket

__all__ = [
    "EXEC_CLOSE_ACCESS_ENDED",
    "EXEC_PASS_MAX_BYTES",
    "AsyncExecConnection",
    "ExecCall",
    "ExecCallAs",
    "ExecConnection",
    "ExecPing",
    "ExecPong",
    "ExecPush",
    "ExecReply",
    "ExecSubscribe",
    "ExecVouch",
    "ExecVouchReply",
    "decode_exec_frame",
    "encode_exec_frame",
    "exec_player_id",
]

#: The close code a host ends a session with when the player's access ended: a suspension, a
#: revoke, a sign-out or an account block (ck-exec 0.16). Final: the connection does not
#: reconnect, and :meth:`AsyncExecConnection.on_access_ended` listeners hear the reason.
EXEC_CLOSE_ACCESS_ENDED = 4403

_CALL_TIMEOUT = 10.0
_OPEN_TIMEOUT = 10.0
_MAX_BACKOFF = 5.0


# ------------------------------------------------------------------ frames


@dataclass(frozen=True, slots=True)
class ExecCall:
    rid: int
    node_type: str
    key: str
    method: str
    payload: bytes = b""


@dataclass(frozen=True, slots=True)
class ExecCallAs:
    """A call an organization's game server makes for one of its players (client frame
    ``0x05``, ck-exec 0.25.0): ``rid:u32 player:u64 type:str8 key:str16 method:str8
    payload:rest``. A gateway takes it only on a server connection. ``player`` is the player's
    user id, a whole number from 0 to 2^64 - 1 (an ``int`` or a decimal string)."""

    rid: int
    player: int | str
    node_type: str
    key: str
    method: str
    payload: bytes = b""


#: The most bytes of UTF-8 a pass is in a vouch frame. A longer one does not decode at the
#: gateway, which ends the session, so the SDK refuses it before it sends.
EXEC_PASS_MAX_BYTES = PASS_MAX_BYTES


@dataclass(frozen=True, slots=True, repr=False)
class ExecVouch:
    """A player's pass, shown by an organization's game server (client frame ``0x06``,
    ck-exec 0.27.0): ``rid:u32 player:u64 pass:str16``, nothing after the pass. A gateway
    takes it only on a server connection, and a host before ck-exec 0.27.0 ends a session
    that sends it. ``player`` is the player's user id, as in :class:`ExecCallAs`, and
    ``pass_`` is the pass the Application API issued for that player's app token, at most
    :data:`EXEC_PASS_MAX_BYTES` bytes. The repr never shows the pass."""

    rid: int
    player: int | str
    pass_: str

    def __repr__(self) -> str:
        return f"ExecVouch(rid={self.rid!r}, player={self.player!r}, pass_=<redacted>)"

    def __rich_repr__(self) -> list[tuple[str, Any]]:
        # A pretty printer that reads a value's fields is given the same: no pass.
        return [("rid", self.rid), ("player", self.player), ("pass_", "<redacted>")]


@dataclass(frozen=True, slots=True)
class ExecVouchReply:
    """What a gateway answered a :class:`ExecVouch` (``connection.vouch``)."""

    #: ``Ok`` when the pass was taken; ``Denied`` when it was not, and whatever else the
    #: gateway answered (``Busy`` over the connection's call limit).
    status: ExecStatus
    #: The gateway's text for a refusal; empty for ``Ok``. It never holds the pass.
    message: str = ""

    @property
    def ok(self) -> bool:
        """The pass was taken: calls for the player pass on this connection until the pass
        expires."""
        return self.status == "Ok"

    def pass_invalid(self) -> bool:
        """The pass was not taken (``Denied``, text starting ``PASS_INVALID: ``): it expired,
        or it is for another player, another app or another organization, or it is no pass.
        Showing it again is refused again: get the player's current one."""
        return self.status == "Denied" and self.message.startswith(f"{EXEC_PASS_INVALID}: ")

    @property
    def error(self) -> CrowdyExecError | None:
        """The refusal as the error a call would raise, with its readers (``rate_limited``,
        ``retry_after_ms``, ``pass_invalid()``); ``None`` for ``Ok``."""
        return None if self.ok else CrowdyExecError(self.status, self.message)


@dataclass(frozen=True, slots=True)
class ExecSubscribe:
    rid: int
    node_type: str
    key: str
    topic: str
    #: Send an unsubscribe frame instead.
    unsubscribe: bool = False


@dataclass(frozen=True, slots=True)
class ExecPing:
    nonce: int


@dataclass(frozen=True, slots=True)
class ExecReply:
    rid: int
    status: int
    payload: bytes


@dataclass(frozen=True, slots=True)
class ExecPush:
    """A topic push. ``value`` is the msgpack-decoded payload (``None`` until delivered, or
    when it did not decode)."""

    node_type: str
    key: str
    topic: str
    payload: bytes
    value: Any = None


@dataclass(frozen=True, slots=True)
class ExecPong:
    nonce: int


def _str(value: str, limit: int, what: str) -> bytes:
    data = value.encode("utf-8")
    if len(data) > limit:
        raise ValueError(f"{what} is longer than {limit} bytes")
    return data


_U64_MAX = 2**64 - 1


def exec_player_id(player: int | str) -> int:
    """A player's user id as the 64-bit number a call-as frame carries: an ``int`` or a decimal
    string, from 0 to 2^64 - 1. :class:`ValueError` for anything else."""
    value = -1
    if isinstance(player, int) and not isinstance(player, bool):
        value = player
    elif isinstance(player, str) and player.isascii() and player.isdigit():
        value = int(player)
    if not 0 <= value <= _U64_MAX:
        raise ValueError(f"player must be a whole number from 0 to 2^64 - 1: {player!r}")
    return value


def exec_pass_bytes(pass_: str) -> bytes:
    """A pass as a vouch frame carries it: UTF-8, from 1 to :data:`EXEC_PASS_MAX_BYTES`
    bytes. :class:`ValueError` for anything else; the message never shows the value."""
    if not isinstance(pass_, str) or not pass_:
        raise ValueError("a pass is a string that is not empty")
    data = pass_.encode("utf-8")
    if len(data) > EXEC_PASS_MAX_BYTES:
        raise ValueError(f"a pass is at most {EXEC_PASS_MAX_BYTES} bytes ({len(data)} given)")
    return data


def encode_exec_frame(
    frame: ExecCall | ExecCallAs | ExecVouch | ExecSubscribe | ExecPing,
) -> bytes:
    if isinstance(frame, ExecPing):
        return b"\x04" + frame.nonce.to_bytes(4, "little")
    if isinstance(frame, ExecVouch):
        shown = exec_pass_bytes(frame.pass_)
        return (
            b"\x06"
            + frame.rid.to_bytes(4, "little")
            + exec_player_id(frame.player).to_bytes(8, "little")
            + len(shown).to_bytes(2, "little")
            + shown
        )
    node = _str(frame.node_type, 0xFF, "node type")
    key = _str(frame.key, 0xFFFF, "key")
    head = bytes([len(node)]) + node + len(key).to_bytes(2, "little") + key
    if isinstance(frame, ExecCall):
        method = _str(frame.method, 0xFF, "method")
        return (
            b"\x01"
            + frame.rid.to_bytes(4, "little")
            + head
            + bytes([len(method)])
            + method
            + bytes(frame.payload)
        )
    if isinstance(frame, ExecCallAs):
        method = _str(frame.method, 0xFF, "method")
        return (
            b"\x05"
            + frame.rid.to_bytes(4, "little")
            + exec_player_id(frame.player).to_bytes(8, "little")
            + head
            + bytes([len(method)])
            + method
            + bytes(frame.payload)
        )
    topic = _str(frame.topic, 0xFF, "topic")
    tag = b"\x03" if frame.unsubscribe else b"\x02"
    return tag + frame.rid.to_bytes(4, "little") + head + bytes([len(topic)]) + topic


def decode_exec_frame(data: bytes) -> ExecReply | ExecPush | ExecPong:
    """A frame from the gateway; :class:`CrowdyExecError` (``BadRequest``) when malformed."""
    view = memoryview(data)
    at = 0

    def take(n: int) -> memoryview:
        nonlocal at
        if at + n > len(view):
            raise CrowdyExecError("BadRequest", "truncated frame from the gateway")
        chunk = view[at : at + n]
        at += n
        return chunk

    def text(n: int) -> str:
        try:
            return bytes(take(n)).decode("utf-8")
        except UnicodeDecodeError:
            raise CrowdyExecError("BadRequest", "a frame from the gateway is not UTF-8") from None

    tag = take(1)[0]
    if tag == 0x81:
        rid = int.from_bytes(take(4), "little")
        status = take(1)[0]
        return ExecReply(rid, status, bytes(view[at:]))
    if tag == 0x82:
        node = text(take(1)[0])
        key = text(int.from_bytes(take(2), "little"))
        topic = text(take(1)[0])
        return ExecPush(node, key, topic, bytes(view[at:]))
    if tag == 0x84:
        return ExecPong(int.from_bytes(take(4), "little"))
    raise CrowdyExecError("BadRequest", f"unknown frame type 0x{tag:x} from the gateway")


def _jittered(seconds: float) -> float:
    """Half of a reconnect wait, plus up to as much again at random: the players of a host that
    went away do not all dial its replacement at once."""
    return seconds / 2 + random.random() * seconds / 2


def _decode_value(payload: bytes) -> Any:
    try:
        return msgspec.msgpack.decode(payload)
    except msgspec.DecodeError:
        return None


def _url(endpoint: ExecEndpoint) -> str:
    return f"{endpoint.gateway_url.rstrip('/')}/v1/connect?token={quote(endpoint.token, safe='')}"


def _closed_status(error: BaseException) -> ExecStatus:
    received = getattr(error, "rcvd", None)
    denied = received is not None and received.code in (4401, EXEC_CLOSE_ACCESS_ENDED)
    return "Denied" if denied else "Unavailable"


def _access_ended(endpoint: ExecEndpoint | None, error: BaseException) -> str | None:
    """The host's reason when it closed because the player's access ended, else ``None``.
    It is what ``on_access_ended`` listeners receive, and it is the gateway's text: the
    connect token is taken out of it, as out of every other text of the connection."""
    received = getattr(error, "rcvd", None)
    if received is None or received.code != EXEC_CLOSE_ACCESS_ENDED:
        return None
    return _shown(endpoint, str(getattr(received, "reason", "") or ""))


def _refused(endpoint: ExecEndpoint, error: BaseException) -> CrowdyExecError | None:
    """A refused upgrade as the gateway put it: ``401`` (a token it will not take) is
    ``Denied``, anything else ``Unavailable``, with the body as the reason. The body is the
    gateway's text and can quote the URL it was asked for, so the connect token is taken
    out of it. A redirect is refused with no reason: where it pointed is not shown."""
    response = getattr(error, "response", None)
    status = getattr(response, "status_code", None)
    if not isinstance(status, int):
        return None
    if upgrade_was_redirected(error):
        return _redirected(endpoint)
    body = getattr(response, "body", None) or b""
    reason = _shown(endpoint, " ".join(body.decode("utf-8", errors="replace").split()))[:500]
    return CrowdyExecError(
        "Denied" if status == 401 else "Unavailable",
        f"the gateway refused the connection (HTTP {status}{f': {reason}' if reason else ''})",
    )


def _redirected(endpoint: ExecEndpoint) -> CrowdyExecError:
    return CrowdyExecError(
        "Unavailable",
        f"the gateway {_gateway_name(endpoint.gateway_url)} answered with a redirect, which "
        "the SDK does not follow: a hub connection goes only to the gateway the Application "
        "API named",
    )


def _shown(endpoint: ExecEndpoint | None, text: str) -> str:
    """A text a hub connection got from its gateway or its socket library, as a message, a
    listener or a log line may be given it. THE ONE RULE FOR ALL OF THEM (a refused
    upgrade's body, a failed connect, a close reason, and the reason ``on_access_ended``
    listeners receive): every copy of the connect token is taken out, as it is and
    percent-encoded to any depth, and so is whatever follows ``?token=``, however the URL
    was quoted (cut short, encoded twice, entity-escaped)."""
    return shown(text, endpoint.token if endpoint is not None else None)


def _cause(endpoint: ExecEndpoint | None, error: BaseException) -> BaseException | None:
    """``error`` as the cause to chain a raised error from, or ``None`` when its own text
    holds the connect token: a chained error is printed with a traceback, and a traceback
    is logged. A cause that is kept loses its traceback: the socket library's frames hold
    the URL that was dialled, which ends in the connect token."""
    if holds_secret(f"{error} {error!r}", endpoint.token if endpoint is not None else None):
        return None
    return error.with_traceback(None)


def _no_socket(endpoint: ExecEndpoint) -> CrowdyExecError:
    # The URL a socket library refuses ends in the connect token, and its error names the
    # whole URL: say which gateway, and leave that error out.
    return CrowdyExecError(
        "Unavailable", f"no socket could be opened to {_gateway_name(endpoint.gateway_url)}"
    )


def _socket_text(endpoint: ExecEndpoint | None, error: BaseException) -> str:
    """What the socket said, as a message may show it: the connect token and anything from
    ``?token=`` on taken out, on one line, cut at 200 characters."""
    return " ".join(_shown(endpoint, str(error)).split())[:200]


class _Failed(NamedTuple):
    """A connect that failed: the error to raise, and the socket library's own error when
    its text may be shown beside it."""

    error: CrowdyExecError
    cause: BaseException | None


def _closed_on_connect(endpoint: ExecEndpoint, error: BaseException) -> _Failed:
    return _Failed(
        CrowdyExecError(_closed_status(error), _closed_why(endpoint, error)),
        _cause(endpoint, error),
    )


def _not_connected(endpoint: ExecEndpoint, error: BaseException) -> _Failed:
    """A refused upgrade or a socket that did not open. A redirect's own error is never the
    cause: it holds the answer's headers, which say where the redirect pointed."""
    refused = _refused(endpoint, error)
    if refused is not None and upgrade_was_redirected(error):
        return _Failed(refused, None)
    return _Failed(refused or _connect_failed(endpoint, error), _cause(endpoint, error))


def _send_failed(endpoint: ExecEndpoint | None, error: BaseException) -> _Failed:
    """A frame that could not be sent. A closed socket's error quotes the gateway's close
    reason, so it is kept as the cause only when its text shows no connect token."""
    cause = _cause(endpoint, error)
    return _Failed(
        CrowdyExecError(_closed_status(error), "sending to the execution host failed", cause),
        cause,
    )


def _connect_failed(endpoint: ExecEndpoint, error: BaseException) -> CrowdyExecError:
    """A failed connect, named by its gateway's scheme, host and port, with what the socket
    said (:func:`_socket_text`)."""
    return CrowdyExecError(
        "Unavailable",
        f"connecting to {_gateway_name(endpoint.gateway_url)} failed: "
        f"{_socket_text(endpoint, error)}",
    )


def _closed_why(endpoint: ExecEndpoint | None, error: BaseException) -> str:
    """Why a connection the gateway closed ended. The close reason is the gateway's text, so
    it is shown the way a failed connect's is: no connect token, one line, 200 characters."""
    return f"the gateway closed the connection ({_socket_text(endpoint, error)})"


def _status_error(status: int, payload: bytes) -> CrowdyExecError:
    return CrowdyExecError(exec_status(status), payload.decode("utf-8", errors="replace"))


def _not_a_server(what: str = "call_as") -> CrowdyExecError:
    return CrowdyExecError(
        "Denied",
        f"{what} is for an organization's game server: connect with exec.connect_as_server",
    )


def _vouch_reply(status: int, payload: bytes, pass_: str) -> ExecVouchReply:
    name = exec_status(status)
    if name == "Ok":
        return ExecVouchReply(name, "")
    # The gateway's text never holds the pass; were it to, the reply would not show it.
    text = payload.decode("utf-8", errors="replace")
    return ExecVouchReply(name, scrub_secret(text, pass_, "<pass>"))


def _numbered(
    frame: ExecCall | ExecCallAs | ExecVouch | ExecSubscribe | ExecPing, rid: int
) -> ExecCall | ExecCallAs | ExecVouch | ExecSubscribe | ExecPing:
    """``frame`` with the request id the connection allocated."""
    if isinstance(frame, ExecPing):
        return ExecPing(rid)
    if isinstance(frame, ExecVouch):
        return ExecVouch(rid, frame.player, frame.pass_)
    if isinstance(frame, ExecCall):
        return ExecCall(rid, frame.node_type, frame.key, frame.method, frame.payload)
    if isinstance(frame, ExecCallAs):
        return ExecCallAs(
            rid, frame.player, frame.node_type, frame.key, frame.method, frame.payload
        )
    return ExecSubscribe(rid, frame.node_type, frame.key, frame.topic, frame.unsubscribe)


@dataclass
class _Shared:
    """What both connections track: subscriptions, listeners and request ids."""

    subs: dict[tuple[str, str, str], list[Callable[[ExecPush], Any]]] = field(default_factory=dict)
    listeners: list[Callable[[str], Any]] = field(default_factory=list)
    ended: list[Callable[[str], Any]] = field(default_factory=list)
    next_rid: int = 1

    def access_ended(self, reason: str) -> None:
        for listener in list(self.ended):
            with contextlib.suppress(Exception):  # a listener's exception is its own
                listener(reason)

    def rid(self) -> int:
        rid = self.next_rid
        self.next_rid = 1 if self.next_rid >= 0xFFFFFFFF else self.next_rid + 1
        return rid

    def deliver(self, push: ExecPush) -> None:
        handlers = self.subs.get((push.node_type, push.key, push.topic))
        if not handlers:
            return
        delivered = ExecPush(
            push.node_type, push.key, push.topic, push.payload, _decode_value(push.payload)
        )
        for handler in list(handlers):
            with contextlib.suppress(Exception):  # a handler's exception is its own
                handler(delivered)


# ------------------------------------------------------------------ asyncio


class AsyncExecConnection:
    """A gateway connection in an asyncio loop. Get one from ``client.exec.connect(app_id)``
    (a player), ``connect_as_developer`` or ``connect_as_server`` (an organization's game
    server), or :meth:`open` / :meth:`open_as_server` for a known gateway and token."""

    def __init__(
        self,
        dial: Callable[[], Awaitable[ExecEndpoint]],
        *,
        call_timeout: float = _CALL_TIMEOUT,
        reconnect: bool = True,
        open_timeout: float = _OPEN_TIMEOUT,
        server: bool = False,
    ) -> None:
        self._dial = dial
        self._call_timeout = call_timeout
        self._reconnect_enabled = reconnect
        self._open_timeout = open_timeout
        self._server = server
        self._ws: AsyncSocket | None = None
        self._endpoint: ExecEndpoint | None = None
        self._ready: asyncio.Task[None] | None = None
        self._pending: dict[int, tuple[Any, asyncio.Future[tuple[int, bytes, Any]]]] = {}
        self._shared = _Shared()
        self._closed = False
        self._backoff = 0.25
        self._tasks: set[asyncio.Task[Any]] = set()
        self._connect_failure = ApiFailure()

    @classmethod
    async def open(cls, gateway_url: str, token: str, **options: Any) -> AsyncExecConnection:
        """Connect to a gateway with a token you already hold (no reconnect)."""

        async def dial() -> ExecEndpoint:
            return ExecEndpoint(gateway_url=gateway_url, token=token, host="")

        connection = cls(dial, **{**options, "reconnect": False})
        await connection.connect()
        return connection

    @classmethod
    async def open_as_server(
        cls, gateway_url: str, token: str, **options: Any
    ) -> AsyncExecConnection:
        """Open a server connection (ck-exec 0.25.0) to a known gateway with a server connect
        token you already hold, the one ``execConnectAsServer`` answered
        (``client.exec.server_endpoint``). Like :meth:`open` it does not reconnect (a connect
        token lasts about a minute and opens one socket) and it dials the URL it is given. A
        game server uses ``client.exec.connect_as_server``, which reconnects.

        For a server the organization runs. The connect token comes from the organization's
        org token, which never goes to a player's device."""

        async def dial() -> ExecEndpoint:
            return ExecEndpoint(gateway_url=gateway_url, token=token, host="")

        connection = cls(dial, **{**options, "reconnect": False, "server": True})
        await connection.connect()
        return connection

    @property
    def is_server(self) -> bool:
        """True for an organization's game server's connection (``exec.connect_as_server``,
        :meth:`open_as_server`): the only kind that may call :meth:`call_as`."""
        return self._server

    @property
    def host(self) -> str:
        """The host the connection is on ("" before connecting, or for :meth:`open`)."""
        return self._endpoint.host if self._endpoint is not None else ""

    def describe(self) -> dict[str, Any]:
        """What a log line may show of a connection (0.44.0): its host, whether it is a
        server's, whether it is open, and how many topics it subscribes to. Never the
        endpoint (it holds the connect token) or the socket (its URL ends in that token).
        ``repr(connection)`` shows the same."""
        return {
            "host": self.host,
            "server": self._server,
            "open": self._ws is not None and not self._closed,
            "closed": self._closed,
            "subscriptions": len(self._shared.subs),
        }

    def __repr__(self) -> str:
        shown = ", ".join(f"{name}={value!r}" for name, value in self.describe().items())
        return f"{type(self).__name__}({shown})"

    def last_connect_failure(self) -> ApiFailure:
        """Why the last connect call found no host (0.41.0): the Application API's refusal
        code, its ``retry_after_ms`` and its message. ``failed()`` is false when the last
        dial found a host, or none was made. ``platform_busy()`` means "wait
        ``retry_after_ms`` and call again"; any other code is a refusal. The first
        ``connect`` raises the API's error itself (:func:`crowdypy.errors.api_failure_of`
        reads the same from it); this is for the reconnects that follow, which have no
        caller to raise to."""
        return self._connect_failure

    def on_reconnect(self, listener: Callable[[str], Any]) -> Callable[[], None]:
        """Called with the new host after every reconnect or move."""
        self._shared.listeners.append(listener)
        return lambda: (
            self._shared.listeners.remove(listener) if listener in self._shared.listeners else None
        )

    def on_access_ended(self, listener: Callable[[str], Any]) -> Callable[[], None]:
        """Called once, with the host's reason, when the host closes the connection because the
        player's access ended (close code :data:`EXEC_CLOSE_ACCESS_ENDED`: suspended, revoked,
        signed out or blocked). The connection is closed for good then and does not reconnect;
        tell the player, and connect again only once they hold access again. On a server
        connection it fires when the org token is revoked or fleet sessions are switched off."""
        self._shared.ended.append(listener)
        return lambda: (
            self._shared.ended.remove(listener) if listener in self._shared.ended else None
        )

    async def connect(self) -> None:
        if self._ready is None:
            self._ready = asyncio.ensure_future(self._dial_once())
        try:
            await asyncio.shield(self._ready)
        except BaseException:
            self._ready = None
            raise

    async def _dial_once(self) -> None:
        try:
            endpoint = await self._dial()
        except Exception as exc:
            self._connect_failure = api_failure_of(exc)
            raise
        self._connect_failure = ApiFailure()
        ws, failed = await self._open_socket(endpoint)
        if failed is not None:
            # Raised here, outside every handler and outside the frame that held the URL:
            # the socket library's own error is then the new error's cause only when its
            # text is clean, and never its context.
            raise failed.error from failed.cause
        self._ws = ws
        self._endpoint = endpoint
        self._backoff = 0.25
        self._spawn(self._read(ws, endpoint))

    async def _open_socket(self, endpoint: ExecEndpoint) -> tuple[Any, _Failed | None]:
        """Open the socket to ``endpoint``'s gateway: the socket, or why there is none.
        Nothing is raised from here. The URL ends in the connect token, so it is a local of
        this frame alone and is gone from it before the caller raises anything."""
        from websockets.asyncio.client import connect
        from websockets.exceptions import ConnectionClosed, InvalidHandshake, InvalidURI

        url = _url(endpoint)
        try:
            # No redirect is followed: what is sent on the socket once it opens (a player's
            # pass among it) goes only to the gateway that was dialled. The library logs the
            # request line, which ends in the connect token, at DEBUG: it is given the SDK's
            # logger, whose filter takes the query out.
            ws = await no_redirect_connect(connect)(
                url, open_timeout=self._open_timeout, max_size=None, logger=SOCKET_LOGGER
            )
            if socket_was_redirected(ws, url):
                with contextlib.suppress(Exception):
                    await ws.close()
                return None, _Failed(_redirected(endpoint), None)
            return ws, None
        except ConnectionClosed as exc:
            return None, _closed_on_connect(endpoint, exc)
        except InvalidURI:
            return None, _Failed(_no_socket(endpoint), None)
        except (InvalidHandshake, OSError, TimeoutError) as exc:
            return None, _not_connected(endpoint, exc)
        finally:
            del url

    def _spawn(self, coroutine: Awaitable[Any]) -> None:
        task = asyncio.ensure_future(coroutine)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _read(self, ws: AsyncSocket, endpoint: ExecEndpoint) -> None:
        # `endpoint` is the one this socket was opened with: after a redial the connection
        # holds another, and a late close of the old socket quotes the old connect token.
        from websockets.exceptions import ConnectionClosed

        status: ExecStatus = "Unavailable"
        why = "the connection to the execution host closed"
        ended: str | None = None
        try:
            async for message in ws:
                if isinstance(message, bytes):
                    self._on_message(ws, message)
        except ConnectionClosed as exc:
            status, why = _closed_status(exc), _closed_why(endpoint, exc)
            ended = _access_ended(endpoint, exc)
        finally:
            self._on_closed(ws, status, why, ended)

    def _on_message(self, ws: Any, data: bytes) -> None:
        try:
            frame = decode_exec_frame(data)
        except CrowdyExecError:
            return
        if isinstance(frame, ExecPush):
            self._shared.deliver(frame)
            return
        rid = frame.rid if isinstance(frame, ExecReply) else frame.nonce
        waiting = self._pending.pop(rid, None)
        if waiting is None or waiting[1].done():
            return
        status, payload = (
            (frame.status, frame.payload) if isinstance(frame, ExecReply) else (0, b"")
        )
        waiting[1].set_result((status, payload, waiting[0]))

    def _reject(self, ws: Any, why: str, status: ExecStatus = "Unavailable") -> None:
        for rid, (owner, future) in list(self._pending.items()):
            if owner is ws:
                del self._pending[rid]
                if not future.done():
                    future.set_exception(CrowdyExecError(status, why))

    def _on_closed(self, ws: Any, status: ExecStatus, why: str, ended: str | None = None) -> None:
        self._reject(ws, why, status)
        if self._ws is not ws:
            return
        self._ws = None
        self._ready = None
        if ended is not None:
            # Final: reconnecting would only be refused again.
            self._closed = True
            self._shared.access_ended(ended)
            return
        if not self._closed and self._reconnect_enabled:
            self._spawn(self._reconnect())

    async def _reconnect(self) -> None:
        while not self._closed:
            try:
                await self.connect()
                await self._renew()
                for listener in list(self._shared.listeners):
                    listener(self.host)
                return
            except Exception:
                await asyncio.sleep(_jittered(self._backoff))
                self._backoff = min(self._backoff * 2, _MAX_BACKOFF)

    async def _redial(self, origin: Any) -> None:
        if self._ws is origin:
            self._ws = None
            self._ready = None
            self._reject(origin, "the connection moved to another host")
            if origin is not None:
                with contextlib.suppress(Exception):
                    await origin.close()
            await self.connect()
            await self._renew()
            for listener in list(self._shared.listeners):
                listener(self.host)
            return
        await self.connect()

    async def _renew(self) -> None:
        for node_type, key, topic in list(self._shared.subs):
            await self._request(ExecSubscribe(0, node_type, key, topic))

    async def _request(
        self,
        frame: ExecCall | ExecCallAs | ExecVouch | ExecSubscribe | ExecPing,
        timeout: float | None = None,
    ) -> tuple[int, bytes, Any]:
        if self._closed:
            raise CrowdyExecError("Unavailable", "the connection is closed")
        await self.connect()
        ws, endpoint = self._ws, self._endpoint
        if ws is None:
            raise CrowdyExecError("Unavailable", "not connected")
        rid = self._shared.rid()
        frame = _numbered(frame, rid)
        future: asyncio.Future[tuple[int, bytes, Any]] = asyncio.get_running_loop().create_future()
        self._pending[rid] = (ws, future)
        failed: _Failed | None = None
        try:
            await ws.send(encode_exec_frame(frame))
        except Exception as exc:
            self._pending.pop(rid, None)
            failed = _send_failed(endpoint, exc)
        if failed is not None:
            # Raised here, outside the handler: a closed socket's error quotes the gateway's
            # close reason, so it is the cause only when its text shows no connect token,
            # and it is never the context.
            raise failed.error from failed.cause
        wait = timeout if timeout is not None else self._call_timeout
        try:
            return await asyncio.wait_for(future, wait)
        except TimeoutError:
            raise CrowdyExecError(
                "DeadlineExceeded", f"no reply in {int(wait * 1000)} ms"
            ) from None
        finally:
            # A timeout and a cancelled caller both stop waiting: neither leaves its number
            # behind for a later reply to find. A reply that arrived took the entry already.
            self._pending.pop(rid, None)

    async def call_raw(
        self,
        node_type: str,
        key: str,
        method: str,
        payload: bytes = b"",
        *,
        timeout: float | None = None,
    ) -> bytes:
        """Call ``method`` with raw payload bytes; returns the reply's bytes."""
        return await self._call_frame(ExecCall(0, node_type, key, method, payload), timeout)

    async def _reply_to(
        self, frame: ExecCall | ExecCallAs | ExecVouch, timeout: float | None
    ) -> tuple[int, bytes]:
        """Send a call, call-as or vouch frame and return the reply's status and payload,
        with one retry after a lost connection or a ``Moved`` reply. Only a frame that got
        no reply (the connection closed, could not be opened or could not be sent on) is
        sent again. A REPLY with status ``Unavailable`` is returned as it is and never sent
        again here, a hub's failed start (``START_FAILED: ``) among them."""
        try:
            status, data, ws = await self._request(frame, timeout)
        except CrowdyExecError as exc:
            # `start_failed` is a reply's, and no error raised here carries it today. The
            # check keeps the rule in one place: whatever says a hub's start failed is not
            # answered by sending again.
            if not self._reconnect_enabled or exc.status != "Unavailable" or exc.start_failed:
                raise
            status, data, ws = await self._request(frame, timeout)
        if self._reconnect_enabled and exec_status(status) == "Moved":
            await self._redial(ws)
            status, data, ws = await self._request(frame, timeout)
        return status, data

    async def _call_frame(self, frame: ExecCall | ExecCallAs, timeout: float | None) -> bytes:
        """Send a call or call-as frame; a reply that is not ``Ok`` raises."""
        status, data = await self._reply_to(frame, timeout)
        if exec_status(status) != "Ok":
            raise _status_error(status, data)
        return data

    async def call(
        self,
        node_type: str,
        key: str,
        method: str,
        args: Any = None,
        *,
        timeout: float | None = None,
    ) -> Any:
        """Call ``method`` with msgpack-encoded ``args``; returns the decoded reply."""
        reply = await self.call_raw(
            node_type, key, method, msgspec.msgpack.encode(args), timeout=timeout
        )
        return msgspec.msgpack.decode(reply)

    async def call_as_raw(
        self,
        player: int | str,
        node_type: str,
        key: str,
        method: str,
        payload: bytes = b"",
        *,
        timeout: float | None = None,
    ) -> bytes:
        """Call ``method`` for one of the organization's players, with raw payload bytes, on a
        server connection (client frame ``0x05``). The hub sees ``Caller::Org { player }``.
        Crowded Kingdoms checks that the connection is the app's organization's; the player a
        call names is the organization's word, and a hub should treat it as that.

        ``player`` is the player's user id (a carry result's ``user_id``), an ``int`` or a
        decimal string; 0 makes the call the server's own, as :meth:`call_raw` does. Replies,
        timeouts and the one retry after a lost connection or a ``Moved`` reply are those of
        :meth:`call_raw`. On a connection that is not a server's it raises
        :class:`CrowdyExecError` ``Denied`` and sends nothing: a gateway closes such a
        connection when it is sent this frame."""
        if not self._server:
            raise _not_a_server()
        frame = ExecCallAs(0, exec_player_id(player), node_type, key, method, payload)
        return await self._call_frame(frame, timeout)

    async def call_as(
        self,
        player: int | str,
        node_type: str,
        key: str,
        method: str,
        args: Any = None,
        *,
        timeout: float | None = None,
    ) -> Any:
        """:meth:`call_as_raw` with msgpack-encoded ``args`` and the reply decoded, as
        :meth:`call` does."""
        reply = await self.call_as_raw(
            player, node_type, key, method, msgspec.msgpack.encode(args), timeout=timeout
        )
        return msgspec.msgpack.decode(reply)

    async def vouch(
        self, player: int | str, pass_: str, *, timeout: float | None = None
    ) -> ExecVouchReply:
        """Show a player's pass on a server connection (client frame ``0x06``; 0.43.0,
        ck-exec 0.27.0), so that calls made for that player with :meth:`call_as` pass in an
        app that takes them only with the player's pass.

        A pass is a short signed statement from the Application API: this player is signed
        in to this app. Every answer that carries an app token carries the player's pass
        beside it (``playerPass``, Application API v2.96.0), and it expires when that token
        does. ``player`` is the player's user id, as :meth:`call_as` takes it, and ``pass_``
        is that player's pass.

        **The SDK never vouches by itself. Call this only where the hub servers run ck-exec
        0.27.0 or later:** an earlier host ends a session that sends a frame it does not
        know, and the connection then dials again.

        **A pass belongs to the connection it was shown on.** Vouch again after a reconnect
        (``on_reconnect``), and after each refresh of the player's token, which answers a
        new pass: a later vouch for the same player replaces the earlier one. A vouch costs
        4 calls of the connection's call limit.

        Returns the gateway's reply: ``ok`` when the pass was taken, otherwise the refusal,
        which ``pass_invalid()`` reads (``Denied``, text starting ``PASS_INVALID: ``: the
        pass expired, or it is for another player, another app or another organization). It
        raises :class:`CrowdyExecError` only when no reply came (not connected, a lost
        connection, a timeout), ``Denied`` with nothing sent on a connection that is not a
        server's, and :class:`ValueError` before anything is sent for a player that is not a
        whole number of 64 bits or a pass that is empty or longer than
        :data:`EXEC_PASS_MAX_BYTES` bytes. No message and no repr shows the pass."""
        if not self._server:
            raise _not_a_server("vouch")
        # Both are checked before a frame holds the pass: a refusal here leaves no object
        # with it for a crash reporter that prints locals.
        exec_pass_bytes(pass_)
        frame = ExecVouch(0, exec_player_id(player), pass_)
        return _vouch_reply(*await self._reply_to(frame, timeout), pass_)

    async def subscribe(
        self, node_type: str, key: str, topic: str, on_push: Callable[[ExecPush], Any]
    ) -> Callable[[], Awaitable[None]]:
        """Receive ``topic``'s pushes; returns the (async) unsubscribe function."""
        subscription = (node_type, key, topic)
        handlers = self._shared.subs.setdefault(subscription, [])
        first = not handlers
        handlers.append(on_push)
        if first:
            try:
                status, data, _ = await self._request(ExecSubscribe(0, node_type, key, topic))
                if exec_status(status) != "Ok":
                    raise _status_error(status, data)
            except BaseException:
                handlers.remove(on_push)
                if not handlers:
                    del self._shared.subs[subscription]
                raise

        async def unsubscribe() -> None:
            current = self._shared.subs.get(subscription)
            if not current or on_push not in current:
                return
            current.remove(on_push)
            if current:
                return
            del self._shared.subs[subscription]
            if self._ws is not None:
                with contextlib.suppress(CrowdyExecError):
                    await self._request(ExecSubscribe(0, node_type, key, topic, unsubscribe=True))

        return unsubscribe

    async def ping(self) -> float:
        """The round trip to the host, in milliseconds."""
        start = time.monotonic()
        await self._request(ExecPing(0))
        return (time.monotonic() - start) * 1000

    async def close(self) -> None:
        self._closed = True
        ws, self._ws = self._ws, None
        self._ready = None
        if ws is not None:
            await ws.close()
        for task in list(self._tasks):
            task.cancel()


# ------------------------------------------------------------------ blocking


class _Slot:
    __slots__ = ("done", "error", "result", "ws")

    def __init__(self, ws: Any) -> None:
        self.done = threading.Event()
        self.result: tuple[int, bytes] | None = None
        self.error: BaseException | None = None
        self.ws = ws


class ExecConnection:
    """The blocking gateway connection: the same methods as :class:`AsyncExecConnection`,
    with a reader thread. Push handlers and reconnect listeners run on that thread."""

    def __init__(
        self,
        dial: Callable[[], ExecEndpoint],
        *,
        call_timeout: float = _CALL_TIMEOUT,
        reconnect: bool = True,
        open_timeout: float = _OPEN_TIMEOUT,
        server: bool = False,
    ) -> None:
        self._dial = dial
        self._call_timeout = call_timeout
        self._reconnect_enabled = reconnect
        self._open_timeout = open_timeout
        self._server = server
        self._ws: SyncSocket | None = None
        self._endpoint: ExecEndpoint | None = None
        self._pending: dict[int, _Slot] = {}
        self._shared = _Shared()
        self._lock = threading.RLock()
        self._closed = False
        self._backoff = 0.25
        self._connect_failure = ApiFailure()

    @classmethod
    def open(cls, gateway_url: str, token: str, **options: Any) -> ExecConnection:
        connection = cls(
            lambda: ExecEndpoint(gateway_url=gateway_url, token=token, host=""),
            **{**options, "reconnect": False},
        )
        connection.connect()
        return connection

    @classmethod
    def open_as_server(cls, gateway_url: str, token: str, **options: Any) -> ExecConnection:
        """Open a server connection to a known gateway with a server connect token you already
        hold; see :meth:`AsyncExecConnection.open_as_server`. For a server the organization
        runs."""
        connection = cls(
            lambda: ExecEndpoint(gateway_url=gateway_url, token=token, host=""),
            **{**options, "reconnect": False, "server": True},
        )
        connection.connect()
        return connection

    @property
    def is_server(self) -> bool:
        """True for an organization's game server's connection: the only kind that may call
        :meth:`call_as`."""
        return self._server

    @property
    def host(self) -> str:
        return self._endpoint.host if self._endpoint is not None else ""

    def describe(self) -> dict[str, Any]:
        """What a log line may show of a connection (0.44.0): its host, whether it is a
        server's, whether it is open, and how many topics it subscribes to. Never the
        endpoint (it holds the connect token) or the socket (its URL ends in that token).
        ``repr(connection)`` shows the same."""
        return {
            "host": self.host,
            "server": self._server,
            "open": self._ws is not None and not self._closed,
            "closed": self._closed,
            "subscriptions": len(self._shared.subs),
        }

    def __repr__(self) -> str:
        shown = ", ".join(f"{name}={value!r}" for name, value in self.describe().items())
        return f"{type(self).__name__}({shown})"

    def last_connect_failure(self) -> ApiFailure:
        """Why the last connect call found no host; see
        :meth:`AsyncExecConnection.last_connect_failure`."""
        return self._connect_failure

    def on_reconnect(self, listener: Callable[[str], Any]) -> Callable[[], None]:
        self._shared.listeners.append(listener)
        return lambda: (
            self._shared.listeners.remove(listener) if listener in self._shared.listeners else None
        )

    def on_access_ended(self, listener: Callable[[str], Any]) -> Callable[[], None]:
        """Called once, with the host's reason, when the host closes the connection because the
        player's access ended (:data:`EXEC_CLOSE_ACCESS_ENDED`); the connection does not
        reconnect. Runs on the reader thread."""
        self._shared.ended.append(listener)
        return lambda: (
            self._shared.ended.remove(listener) if listener in self._shared.ended else None
        )

    def connect(self) -> None:
        with self._lock:
            if self._ws is not None:
                return
            try:
                endpoint = self._dial()
            except Exception as exc:
                self._connect_failure = api_failure_of(exc)
                raise
            self._connect_failure = ApiFailure()
            ws, failed = self._open_socket(endpoint)
            if failed is not None:
                # Outside every handler: see AsyncExecConnection._dial_once.
                raise failed.error from failed.cause
            self._ws = ws
            self._endpoint = endpoint
            self._backoff = 0.25
            threading.Thread(
                target=self._read, args=(ws, endpoint), name="crowdypy-exec-reader", daemon=True
            ).start()

    def _open_socket(self, endpoint: ExecEndpoint) -> tuple[Any, _Failed | None]:
        """As :meth:`AsyncExecConnection._open_socket`: the socket, or why there is none,
        with the URL a local of this frame alone."""
        from websockets.exceptions import ConnectionClosed, InvalidHandshake, InvalidURI
        from websockets.sync.client import connect

        url = _url(endpoint)
        try:
            ws = no_redirect_connect(connect)(
                url, open_timeout=self._open_timeout, max_size=None, logger=SOCKET_LOGGER
            )
            # The connection outlives any with-block; entering it says so (websockets 17.1+).
            ws.__enter__()
            if socket_was_redirected(ws, url):
                with contextlib.suppress(Exception):
                    ws.close()
                return None, _Failed(_redirected(endpoint), None)
            return ws, None
        except ConnectionClosed as exc:
            return None, _closed_on_connect(endpoint, exc)
        except InvalidURI:
            return None, _Failed(_no_socket(endpoint), None)
        except (InvalidHandshake, OSError, TimeoutError) as exc:
            return None, _not_connected(endpoint, exc)
        finally:
            del url

    def _read(self, ws: SyncSocket, endpoint: ExecEndpoint) -> None:
        # `endpoint` is the one this socket was opened with: see AsyncExecConnection._read.
        from websockets.exceptions import ConnectionClosed

        status: ExecStatus = "Unavailable"
        why = "the connection to the execution host closed"
        ended: str | None = None
        try:
            for message in ws:
                if isinstance(message, bytes):
                    self._on_message(message)
        except ConnectionClosed as exc:
            status, why = _closed_status(exc), _closed_why(endpoint, exc)
            ended = _access_ended(endpoint, exc)
        finally:
            self._on_closed(ws, status, why, ended)

    def _on_message(self, data: bytes) -> None:
        try:
            frame = decode_exec_frame(data)
        except CrowdyExecError:
            return
        if isinstance(frame, ExecPush):
            self._shared.deliver(frame)
            return
        rid = frame.rid if isinstance(frame, ExecReply) else frame.nonce
        with self._lock:
            slot = self._pending.pop(rid, None)
        if slot is None:
            return
        slot.result = (frame.status, frame.payload) if isinstance(frame, ExecReply) else (0, b"")
        slot.done.set()

    def _reject(self, ws: Any, why: str, status: ExecStatus = "Unavailable") -> None:
        with self._lock:
            mine = [(rid, slot) for rid, slot in self._pending.items() if slot.ws is ws]
            for rid, _ in mine:
                del self._pending[rid]
        for _, slot in mine:
            slot.error = CrowdyExecError(status, why)
            slot.done.set()

    def _on_closed(self, ws: Any, status: ExecStatus, why: str, ended: str | None = None) -> None:
        self._reject(ws, why, status)
        with self._lock:
            if self._ws is not ws:
                return
            self._ws = None
        if ended is not None:
            # Final: reconnecting would only be refused again.
            self._closed = True
            self._shared.access_ended(ended)
            return
        if not self._closed and self._reconnect_enabled:
            threading.Thread(
                target=self._reconnect, name="crowdypy-exec-reconnect", daemon=True
            ).start()

    def _reconnect(self) -> None:
        while not self._closed:
            try:
                self.connect()
                self._renew()
                for listener in list(self._shared.listeners):
                    listener(self.host)
                return
            except Exception:
                time.sleep(_jittered(self._backoff))
                self._backoff = min(self._backoff * 2, _MAX_BACKOFF)

    def _redial(self, origin: Any) -> None:
        with self._lock:
            moved = self._ws is origin
            if moved:
                self._ws = None
        if moved:
            self._reject(origin, "the connection moved to another host")
            with contextlib.suppress(Exception):
                origin.close()
            self.connect()
            self._renew()
            for listener in list(self._shared.listeners):
                listener(self.host)
            return
        self.connect()

    def _renew(self) -> None:
        for node_type, key, topic in list(self._shared.subs):
            self._request(ExecSubscribe(0, node_type, key, topic))

    def _request(
        self,
        frame: ExecCall | ExecCallAs | ExecVouch | ExecSubscribe | ExecPing,
        timeout: float | None = None,
    ) -> tuple[int, bytes, Any]:
        if self._closed:
            raise CrowdyExecError("Unavailable", "the connection is closed")
        self.connect()
        with self._lock:
            ws, endpoint = self._ws, self._endpoint
            if ws is None:
                raise CrowdyExecError("Unavailable", "not connected")
            rid = self._shared.rid()
            slot = _Slot(ws)
            self._pending[rid] = slot
        frame = _numbered(frame, rid)
        failed: _Failed | None = None
        try:
            ws.send(encode_exec_frame(frame))
        except Exception as exc:
            with self._lock:
                self._pending.pop(rid, None)
            failed = _send_failed(endpoint, exc)
        if failed is not None:
            # Outside the handler: see AsyncExecConnection._request.
            raise failed.error from failed.cause
        wait = timeout if timeout is not None else self._call_timeout
        if not slot.done.wait(wait):
            with self._lock:
                self._pending.pop(rid, None)
            raise CrowdyExecError("DeadlineExceeded", f"no reply in {int(wait * 1000)} ms")
        if slot.error is not None:
            raise slot.error
        assert slot.result is not None
        return slot.result[0], slot.result[1], ws

    def call_raw(
        self,
        node_type: str,
        key: str,
        method: str,
        payload: bytes = b"",
        *,
        timeout: float | None = None,
    ) -> bytes:
        return self._call_frame(ExecCall(0, node_type, key, method, payload), timeout)

    def _reply_to(
        self, frame: ExecCall | ExecCallAs | ExecVouch, timeout: float | None
    ) -> tuple[int, bytes]:
        try:
            status, data, ws = self._request(frame, timeout)
        except CrowdyExecError as exc:
            # As AsyncExecConnection._reply_to: a hub's failed start is never sent again.
            if not self._reconnect_enabled or exc.status != "Unavailable" or exc.start_failed:
                raise
            status, data, ws = self._request(frame, timeout)
        if self._reconnect_enabled and exec_status(status) == "Moved":
            self._redial(ws)
            status, data, ws = self._request(frame, timeout)
        return status, data

    def _call_frame(self, frame: ExecCall | ExecCallAs, timeout: float | None) -> bytes:
        status, data = self._reply_to(frame, timeout)
        if exec_status(status) != "Ok":
            raise _status_error(status, data)
        return data

    def call(
        self,
        node_type: str,
        key: str,
        method: str,
        args: Any = None,
        *,
        timeout: float | None = None,
    ) -> Any:
        reply = self.call_raw(node_type, key, method, msgspec.msgpack.encode(args), timeout=timeout)
        return msgspec.msgpack.decode(reply)

    def call_as_raw(
        self,
        player: int | str,
        node_type: str,
        key: str,
        method: str,
        payload: bytes = b"",
        *,
        timeout: float | None = None,
    ) -> bytes:
        """Call ``method`` for one of the organization's players, with raw payload bytes, on a
        server connection; see :meth:`AsyncExecConnection.call_as_raw`. ``Denied``, with
        nothing sent, on a connection that is not a server's."""
        if not self._server:
            raise _not_a_server()
        frame = ExecCallAs(0, exec_player_id(player), node_type, key, method, payload)
        return self._call_frame(frame, timeout)

    def call_as(
        self,
        player: int | str,
        node_type: str,
        key: str,
        method: str,
        args: Any = None,
        *,
        timeout: float | None = None,
    ) -> Any:
        """:meth:`call_as_raw` with msgpack-encoded ``args`` and the reply decoded."""
        reply = self.call_as_raw(
            player, node_type, key, method, msgspec.msgpack.encode(args), timeout=timeout
        )
        return msgspec.msgpack.decode(reply)

    def vouch(
        self, player: int | str, pass_: str, *, timeout: float | None = None
    ) -> ExecVouchReply:
        """Show a player's pass on a server connection; see
        :meth:`AsyncExecConnection.vouch`. The SDK never vouches by itself: a host before
        ck-exec 0.27.0 ends a session that sends this frame. Vouch again after a reconnect
        and after each refresh of the player's token."""
        if not self._server:
            raise _not_a_server("vouch")
        # Both are checked before a frame holds the pass: a refusal here leaves no object
        # with it for a crash reporter that prints locals.
        exec_pass_bytes(pass_)
        frame = ExecVouch(0, exec_player_id(player), pass_)
        return _vouch_reply(*self._reply_to(frame, timeout), pass_)

    def subscribe(
        self, node_type: str, key: str, topic: str, on_push: Callable[[ExecPush], Any]
    ) -> Callable[[], None]:
        subscription = (node_type, key, topic)
        handlers = self._shared.subs.setdefault(subscription, [])
        first = not handlers
        handlers.append(on_push)
        if first:
            try:
                status, data, _ = self._request(ExecSubscribe(0, node_type, key, topic))
                if exec_status(status) != "Ok":
                    raise _status_error(status, data)
            except BaseException:
                handlers.remove(on_push)
                if not handlers:
                    del self._shared.subs[subscription]
                raise

        def unsubscribe() -> None:
            current = self._shared.subs.get(subscription)
            if not current or on_push not in current:
                return
            current.remove(on_push)
            if current:
                return
            del self._shared.subs[subscription]
            if self._ws is not None:
                with contextlib.suppress(CrowdyExecError):
                    self._request(ExecSubscribe(0, node_type, key, topic, unsubscribe=True))

        return unsubscribe

    def ping(self) -> float:
        start = time.monotonic()
        self._request(ExecPing(0))
        return (time.monotonic() - start) * 1000

    def close(self) -> None:
        self._closed = True
        with self._lock:
            ws, self._ws = self._ws, None
        if ws is not None:
            ws.close()
