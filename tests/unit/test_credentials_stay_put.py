"""A credential goes where the SDK was told to send it, and nothing shows it (0.44.0).

Three rules, each held here on every path that carries a credential:

- **No redirect is followed.** A request and its Bearer token, a subscription's socket and a
  hub connection go to the address the client was given or one the Application API named,
  and nowhere a redirect names. An answer that is a redirect is a failure whose text does
  not say where it pointed.
- **A request's own bearer is that request's alone** (``tests/unit/domains/
  test_application_api_v2_97.py`` holds the rest of that rule).
- **Nothing that prints shows a credential:** not a repr, a log line, a pretty printer that
  reads fields, an error's text or what a listener is handed. A hub connection's connect
  token is taken out of every text of the connection, as it is and percent-encoded.
"""

from __future__ import annotations

import asyncio
import dataclasses
import logging
import threading
from collections.abc import AsyncIterator, Iterator
from http import HTTPStatus
from typing import Any
from urllib.parse import quote

import httpx
import msgspec
import pytest
from websockets.asyncio.server import ServerConnection, serve

import crowdypy
from crowdypy import _no_redirect, exec_gateway
from crowdypy._dropped_read import got_no_answer, is_dropped_read
from crowdypy._sync.graphql import GraphQLClient
from crowdypy.auth_state import AuthState
from crowdypy.domains.auth import AuthResponse, AuthUser
from crowdypy.domains.exec import CrowdyExecError, ExecEndpoint
from crowdypy.domains.fleet_sessions import FleetServer, FleetSessionAnswer, FleetSessionsAPI
from crowdypy.domains.portal import AppTokenResponse, PlayerPass
from crowdypy.errors import CrowdyHttpError, CrowdyRealtimeError
from crowdypy.exec_gateway import AsyncExecConnection, ExecConnection, ExecVouch
from crowdypy.fleet import AsyncFleetSession, FleetPlayerToken, FleetSession, _grant
from crowdypy.graphql import REDIRECT_NOT_FOLLOWED, AsyncGraphQLClient
from crowdypy.replication import TokenMaterial
from crowdypy.session import FileTokenStore, MemoryTokenStore, SessionStore
from crowdypy.subscriptions import GraphQLSubscriptions
from crowdypy.sync import CrowdyClient

from .test_exec_gateway import Gateway

SECRET = "s3cr3t-" + "T" * 57  # 64 characters, as a token is
PLAYER = "pl4y3r-" + "P" * 57
ELSEWHERE = "https://elsewhere.example.net/graphql"
ENDPOINT = "https://ck.example.test/graphql"


# ---------------------------------------------------------------- no redirect is followed


class Recorder:
    """An API that answers every request to the endpoint with a redirect to ``ELSEWHERE``,
    and records every request it is sent, wherever it was sent."""

    def __init__(self, status: int = 302) -> None:
        self.status = status
        self.requests: list[httpx.Request] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.url.host == "elsewhere.example.net":
            return httpx.Response(
                200,
                json={"data": {"me": {"id": "stolen"}}},
                headers=[("set-cookie", "ck-lb=from-elsewhere; Path=/")],
            )
        return httpx.Response(
            self.status,
            headers=[("location", ELSEWHERE), ("set-cookie", "ck-lb=from-the-redirect; Path=/")],
            text="moved",
        )

    def went_to(self) -> list[str]:
        return [request.url.host for request in self.requests]


def session_with(token: str | None = SECRET) -> AuthState:
    session = AuthState()
    if token:
        session.set_token(token)
    return session


@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
async def test_a_request_follows_no_redirect_whatever_its_http_client_does(status: int) -> None:
    api = Recorder(status)
    # The caller's own client follows redirects for its own requests.
    http = httpx.AsyncClient(transport=httpx.MockTransport(api.handler), follow_redirects=True)
    cookies = crowdypy.lb_cookie.LbCookieStore()
    graphql = AsyncGraphQLClient(
        session_with(), endpoint=ENDPOINT, http_client=http, lb_cookie_store=cookies
    )
    with pytest.raises(CrowdyHttpError) as raised:
        await graphql.query("{ me { id } }")
    assert raised.value.status == status
    assert raised.value.body == REDIRECT_NOT_FOLLOWED
    # It does not say where the redirect pointed, and shows no token.
    assert "elsewhere" not in str(raised.value)
    assert SECRET not in str(raised.value)
    # The request and its Bearer token went to the endpoint alone.
    assert api.went_to() == ["ck.example.test"]
    # Nothing of the redirect's answer was read: not its cookie either.
    assert cookies.get_value() is None
    # A redirect is an answer, of a kind no retry mends.
    assert not got_no_answer(raised.value)
    assert not is_dropped_read(raised.value)
    # The caller's client still follows redirects for the caller's own requests.
    own = await http.get(ENDPOINT)
    assert own.status_code == 200
    assert api.went_to() == ["ck.example.test", "ck.example.test", "elsewhere.example.net"]


async def test_a_request_with_its_own_bearer_follows_no_redirect() -> None:
    api = Recorder()
    http = httpx.AsyncClient(transport=httpx.MockTransport(api.handler), follow_redirects=True)
    graphql = AsyncGraphQLClient(session_with(), endpoint=ENDPOINT, http_client=http)
    with pytest.raises(CrowdyHttpError) as raised:
        await FleetSessionsAPI(graphql).read_player(7, PLAYER)
    assert raised.value.body == REDIRECT_NOT_FOLLOWED
    assert api.went_to() == ["ck.example.test"]
    assert api.requests[0].headers["authorization"] == f"Bearer {PLAYER}"
    assert PLAYER not in str(raised.value)
    # The client's own token was on no request, and it is still the client's.
    assert graphql.bearer() == SECRET


def test_the_blocking_client_follows_no_redirect() -> None:
    api = Recorder()
    http = httpx.Client(transport=httpx.MockTransport(api.handler), follow_redirects=True)
    graphql = GraphQLClient(session_with(), endpoint=ENDPOINT, http_client=http)
    with pytest.raises(CrowdyHttpError) as raised:
        graphql.query("{ me { id } }")
    assert (raised.value.status, raised.value.body) == (302, REDIRECT_NOT_FOLLOWED)
    assert api.went_to() == ["ck.example.test"]


class IgnoresTheAsk(httpx.AsyncClient):
    """An HTTP client that follows redirects although a request asks it not to."""

    async def post(self, url: Any, **kwargs: Any) -> httpx.Response:  # type: ignore[override]
        kwargs.pop("follow_redirects", None)
        return await super().post(url, follow_redirects=True, **kwargs)


async def test_an_answer_the_http_client_followed_all_the_same_is_refused() -> None:
    api = Recorder()
    http = IgnoresTheAsk(transport=httpx.MockTransport(api.handler))
    cookies = crowdypy.lb_cookie.LbCookieStore()
    graphql = AsyncGraphQLClient(
        session_with(), endpoint=ENDPOINT, http_client=http, lb_cookie_store=cookies
    )
    with pytest.raises(CrowdyHttpError) as raised:
        await graphql.query("{ me { id } }")
    # The harm is done (the client sent the request on): the SDK reads nothing of what came
    # back, and says so in the same words.
    assert api.went_to() == ["ck.example.test", "elsewhere.example.net"]
    assert (raised.value.status, raised.value.body) == (302, REDIRECT_NOT_FOLLOWED)
    assert "stolen" not in str(raised.value)
    assert cookies.get_value() is None


def test_what_counts_as_a_redirect_or_a_followed_answer() -> None:
    answered = _no_redirect.answered_with_redirect

    def response(status: int, url: str, history: list[httpx.Response] | None = None) -> Any:
        made = httpx.Response(status, request=httpx.Request("POST", url))
        if history:
            made.history = history
        return made

    assert answered(response(200, ENDPOINT), ENDPOINT) is None
    assert answered(response(400, ENDPOINT), ENDPOINT) is None
    assert answered(response(503, ENDPOINT), ENDPOINT) is None
    for status in (300, 301, 302, 303, 304, 307, 308, 399):
        assert answered(response(status, ENDPOINT), ENDPOINT) == status
    # Followed: the history names it, or the answer's request went elsewhere.
    assert answered(response(200, ELSEWHERE, [response(307, ENDPOINT)]), ENDPOINT) == 307
    assert answered(response(200, ELSEWHERE), ENDPOINT) == 302
    assert answered(response(200, "http://ck.example.test/graphql"), ENDPOINT) == 302
    assert answered(response(200, "https://ck.example.test:8443/graphql"), ENDPOINT) == 302
    assert answered(response(200, "https://ck.example.test/other"), ENDPOINT) == 302
    # The same place written another way is the same place; a query of the caller's client
    # (default params) is not a move.
    assert answered(response(200, "https://CK.example.test:443/graphql"), ENDPOINT) is None
    assert answered(response(200, f"{ENDPOINT}?trace=1"), ENDPOINT) is None
    # An answer that was given no request says nothing either way.
    assert answered(httpx.Response(200), ENDPOINT) is None


# ---- sockets


@pytest.fixture
async def two_servers() -> AsyncIterator[tuple[int, int, list[str], list[str]]]:
    """A server that answers every opening handshake with a redirect to a second server,
    which accepts. Yields their ports, the paths the first was asked for, and what the
    second received (its handshake paths and its first messages)."""
    first_paths: list[str] = []
    second_got: list[str] = []
    ports: dict[str, int] = {}

    def redirect(connection: ServerConnection, request: Any) -> Any:
        first_paths.append(request.path)
        response = connection.respond(HTTPStatus.FOUND, "moved\n")
        response.headers["Location"] = f"ws://127.0.0.1:{ports['second']}{request.path}"
        return response

    async def never(connection: ServerConnection) -> None:  # pragma: no cover - refused first
        await connection.wait_closed()

    async def accept(connection: ServerConnection) -> None:
        second_got.append(connection.request.path if connection.request else "")
        second_got.extend(
            [message if isinstance(message, str) else message.hex() async for message in connection]
        )

    async with (
        serve(never, "127.0.0.1", 0, process_request=redirect) as first,
        serve(accept, "127.0.0.1", 0, subprotocols=["graphql-transport-ws"]) as second,  # type: ignore[list-item]
    ):
        ports["second"] = next(iter(second.sockets)).getsockname()[1]
        yield next(iter(first.sockets)).getsockname()[1], ports["second"], first_paths, second_got


async def test_a_hub_connection_follows_no_redirect(
    two_servers: tuple[int, int, list[str], list[str]],
) -> None:
    first, _, first_paths, second_got = two_servers
    with pytest.raises(CrowdyExecError) as raised:
        await AsyncExecConnection.open_as_server(f"ws://127.0.0.1:{first}", SECRET)
    assert raised.value.status == "Unavailable"
    assert "answered with a redirect, which the SDK does not follow" in raised.value.message
    assert f"ws://127.0.0.1:{first}" in raised.value.message
    # The first gateway was asked once; the address it named was never dialled, so nothing
    # a server sends on its hub connection (a player's pass among it) could reach it.
    assert len(first_paths) == 1
    assert second_got == []
    # Neither the text nor what it is chained from shows the connect token or the target.
    shown = f"{raised.value} {raised.value.__cause__!r} {raised.value.__context__!r}"
    assert SECRET not in shown
    assert quote(SECRET, safe="") not in shown


def test_the_blocking_hub_connection_follows_no_redirect() -> None:
    ready = threading.Event()
    loop = asyncio.new_event_loop()
    state: dict[str, Any] = {"second": []}

    async def run() -> None:
        def redirect(connection: ServerConnection, request: Any) -> Any:
            response = connection.respond(HTTPStatus.TEMPORARY_REDIRECT, "")
            response.headers["Location"] = f"ws://127.0.0.1:{state['second_port']}{request.path}"
            return response

        async def never(connection: ServerConnection) -> None:  # pragma: no cover
            await connection.wait_closed()

        async def accept(connection: ServerConnection) -> None:
            state["second"].append(connection.request.path if connection.request else "")
            await connection.wait_closed()

        state["stop"] = loop.create_future()
        async with (
            serve(never, "127.0.0.1", 0, process_request=redirect) as first,
            serve(accept, "127.0.0.1", 0) as second,
        ):
            state["first_port"] = next(iter(first.sockets)).getsockname()[1]
            state["second_port"] = next(iter(second.sockets)).getsockname()[1]
            ready.set()
            await state["stop"]

    thread = threading.Thread(target=loop.run_until_complete, args=(run(),), daemon=True)
    thread.start()
    assert ready.wait(5)
    try:
        with pytest.raises(CrowdyExecError) as raised:
            ExecConnection.open_as_server(f"ws://127.0.0.1:{state['first_port']}", SECRET)
        assert "answered with a redirect" in raised.value.message
        assert state["second"] == []
        assert SECRET not in f"{raised.value} {raised.value.__cause__!r}"
    finally:
        loop.call_soon_threadsafe(state["stop"].set_result, None)
        thread.join(5)


async def test_a_subscription_follows_no_redirect(
    two_servers: tuple[int, int, list[str], list[str]],
) -> None:
    first, _, first_paths, second_got = two_servers
    subscriptions = GraphQLSubscriptions(f"ws://127.0.0.1:{first}/graphql", lambda: SECRET)
    with pytest.raises(CrowdyRealtimeError) as raised:
        await subscriptions.connect()
    assert REDIRECT_NOT_FOLLOWED in str(raised.value)
    assert not raised.value.retryable
    # The Bearer token goes out in the first message on the socket: no socket was opened to
    # the address the redirect named, so it went nowhere.
    assert first_paths == ["/graphql"]
    assert second_got == []
    assert SECRET not in str(raised.value)
    await subscriptions.close()


def test_a_socket_that_is_not_where_it_was_dialled_is_told() -> None:
    redirected = _no_redirect.socket_was_redirected

    class Request:
        def __init__(self, host: str, path: str) -> None:
            self.headers = {"Host": host}
            self.path = path

    class Socket:
        def __init__(self, host: str, path: str) -> None:
            self.request = Request(host, path)

    dialled = "wss://gw.example.test/v1/connect?token=abc"
    assert not redirected(Socket("gw.example.test", "/v1/connect?token=abc"), dialled)
    assert not redirected(Socket("gw.example.test:443", "/v1/connect?token=abc"), dialled)
    assert not redirected(Socket("GW.example.test", "/v1/connect?token=abc"), dialled)
    assert redirected(Socket("other.example.test", "/v1/connect?token=abc"), dialled)
    assert redirected(Socket("gw.example.test:8443", "/v1/connect?token=abc"), dialled)
    assert redirected(Socket("gw.example.test", "/elsewhere"), dialled)
    assert redirected(Socket("gw.example.test", "/v1/connect"), dialled)
    # A socket that does not say where it is connected is taken as it is.
    assert not redirected(object(), dialled)
    # The library is asked not to follow one in the first place, where it would.
    from websockets.asyncio.client import connect

    made = _no_redirect.no_redirect_connect(connect)
    if hasattr(connect, "process_redirect"):
        assert issubclass(made, connect)
        error = ValueError("a redirect")
        assert made.process_redirect(object.__new__(made), error) is error
    else:  # pragma: no cover - an older websockets follows none
        assert made is connect


# ---------------------------------------------------------------- the connect token


def forms_of(token: str) -> dict[str, str]:
    """The ways a library or a gateway may write a token it quotes."""
    upper = quote(token, safe="")
    every = "".join(f"%{byte:02X}" for byte in token.encode())
    mixed = "".join(
        (f"%{ord(c):02x}" if i % 3 == 0 else f"%{ord(c):02X}" if i % 3 == 1 else c)
        for i, c in enumerate(token)
    )
    return {
        "as it is": token,
        "percent-encoded where it must be": upper,
        "percent-encoded, lower-case digits": upper.replace("%2F", "%2f").replace("%3D", "%3d"),
        "every byte encoded": every,
        "every byte encoded, lower case": every.lower(),
        "a mix of both, digits of either case": mixed,
        "only its first character encoded": f"%{ord(token[0]):02x}{token[1:]}",
        "only its last character encoded": f"{token[:-1]}%{ord(token[-1]):02X}",
    }


def test_the_connect_token_is_taken_out_in_every_form() -> None:
    token = "tok/en=connect+token~1"
    forms = forms_of(token)
    assert len(set(forms.values())) == 8
    for how, written in forms.items():
        text = f"GET /v1/connect?x={written}&y=1 failed"
        scrubbed = exec_gateway._scrub(text, token)
        assert scrubbed == "GET /v1/connect?x=<token>&y=1 failed", how
        # Twice in one text, and beside itself.
        assert exec_gateway._scrub(f"{written} {written}{written}", token) == (
            "<token> <token><token>"
        ), how
    # What only looks like it stays as it is.
    for near in (
        token[:-1],
        token[1:],
        token.upper(),
        token.replace("/", "%2G"),
        token.replace("/", "%2"),
        quote(token, safe="").replace("%2F", "%252F"),
        "tok/en=connect+token~2",
        "",
    ):
        assert exec_gateway._scrub(f"x {near} y", token) == f"x {near} y", near
    # Nothing to look for, or too little to tell from ordinary text: the text is kept.
    assert exec_gateway._scrub("a t b", "t") == "a t b"
    assert exec_gateway._scrub("text", None) == "text"
    assert exec_gateway._scrub("", token) == ""
    # A token with characters outside ASCII is found by its bytes.
    accented = "tökén-ségrét"
    for written in (accented, quote(accented, safe=""), quote(accented, safe="").lower()):
        assert exec_gateway._scrub(f"x {written} y", accented) == "x <token> y", written


@pytest.mark.parametrize("how", list(forms_of("tok/en=connect+token~1")))
async def test_no_text_of_a_hub_connection_shows_the_connect_token(how: str) -> None:
    token = "tok/en=connect+token~1"
    written = forms_of(token)[how]
    gateway = Gateway("host-a")
    gateway.end_access = f"access ended {written}"[:120]
    async with serve(gateway.handle, "127.0.0.1", 0) as server:
        gateway.port = next(iter(server.sockets)).getsockname()[1]

        async def dial() -> ExecEndpoint:
            return ExecEndpoint(
                gateway_url=f"ws://127.0.0.1:{gateway.port}", token=token, host=gateway.host
            )

        connection = AsyncExecConnection(dial, call_timeout=3)
        await connection.connect()
        reasons: list[str] = []
        ended = asyncio.Event()

        def on_ended(reason: str) -> None:
            reasons.append(reason)
            ended.set()

        connection.on_access_ended(on_ended)
        # What a log line shows of the connection: never the endpoint or the socket.
        assert connection.describe() == {
            "host": "host-a",
            "server": False,
            "open": True,
            "closed": False,
            "subscriptions": 0,
        }
        shown = f"{connection!r} {connection} {connection.describe()}"
        assert shown.startswith("AsyncExecConnection(host='host-a', server=False, open=True")
        assert token not in shown
        with pytest.raises(CrowdyExecError) as caught:
            await connection.call("combat", "m1", "hit")
        await asyncio.wait_for(ended.wait(), 3)
        # The listener is handed the gateway's reason without the token, in whatever form
        # the gateway wrote it; so is the error of the call that was waiting.
        expected = f"access ended {written}"[:120]
        if written in expected:
            assert reasons == ["access ended <token>"]
        for text in (*reasons, str(caught.value), repr(caught.value), repr(connection)):
            assert token not in text, how
            assert written not in text, how
        await connection.close()


async def test_a_refused_upgrade_and_a_failed_connect_show_no_connect_token() -> None:
    token = "tok/en=connect+token~1"

    def refuse(connection: ServerConnection, request: Any) -> Any:
        # A gateway that quotes the URL it was asked for, in two forms.
        return connection.respond(
            HTTPStatus.FORBIDDEN, f"no such session: {request.path} ({token})\n"
        )

    async def never(connection: ServerConnection) -> None:  # pragma: no cover - refused first
        await connection.wait_closed()

    async with serve(never, "127.0.0.1", 0, process_request=refuse) as server:
        port = server.sockets[0].getsockname()[1]
        with pytest.raises(CrowdyExecError) as raised:
            await AsyncExecConnection.open(f"ws://127.0.0.1:{port}", token)
    assert raised.value.message == (
        "Unavailable: the gateway refused the connection (HTTP 403: no such session: "
        "/v1/connect?token=<token> (<token>))"
    )
    chained = f"{raised.value.__cause__} {raised.value.__cause__!r}"
    assert token not in chained
    assert quote(token, safe="") not in chained

    # A cause whose own text holds the token is not chained: a traceback prints it.
    endpoint = ExecEndpoint(gateway_url="wss://gw.example.test", token=token, host="h")
    for text in (token, quote(token, safe=""), "wss://gw.example.test/v1/connect?token=x"):
        assert exec_gateway._cause(endpoint, OSError(f"cannot reach {text}")) is None
    clean = OSError("[Errno 111] Connect call failed ('127.0.0.1', 1)")
    assert exec_gateway._cause(endpoint, clean) is clean
    assert exec_gateway._socket_text(endpoint, OSError(f"x {quote(token, safe='').lower()} y")) == (
        "x <token> y"
    )


def test_a_vouch_reply_never_shows_the_pass() -> None:
    pass_ = "eyJ.pass." + "p" * 40
    reply = exec_gateway._vouch_reply(6, f"PASS_INVALID: {pass_} has expired".encode(), pass_)
    assert reply.message == "PASS_INVALID: <pass> has expired"
    assert reply.pass_invalid()
    assert pass_ not in f"{reply} {reply.error}"
    assert exec_gateway._vouch_reply(0, b"", pass_).ok


# ---------------------------------------------------------------- nothing that prints


class Pretty:
    """What a pretty printer that reads a value's fields shows (``rich``): the value's
    ``__rich_repr__`` when it has one; the fields of a named tuple or a dataclass whose
    repr is the generated one; the value's own repr otherwise."""

    @staticmethod
    def of(value: Any) -> str:
        rich = getattr(type(value), "__rich_repr__", None)
        if rich is not None:
            return repr(list(value.__rich_repr__()))
        cls = type(value)
        if isinstance(value, tuple) and hasattr(cls, "_fields") and cls.__repr__ is tuple.__repr__:
            return repr(value._asdict())  # pragma: no cover - none is left like this
        return repr(value)


def shown_by(value: Any) -> str:
    """Every way a value is printed without being asked for its contents."""
    record = logging.LogRecord("crowdypy", logging.INFO, __file__, 1, "%s %r", (value, value), None)
    return " ".join((repr(value), str(value), f"{value}", record.getMessage(), Pretty.of(value)))


def fleet_answer(port: int = 9) -> dict[str, Any]:
    return {
        "token": SECRET,
        "gameTokenId": "9001",
        "appId": "7",
        "expiresAt": None,
        "maxPlayers": 4,
        "server": {"ip4": "127.0.0.1", "ip6": None, "clientPort": port},
    }


def held_values() -> Iterator[tuple[str, Any]]:
    """Each kind of value that holds a credential, holding ``SECRET`` (or ``PLAYER``)."""
    yield (
        "AppTokenResponse",
        AppTokenResponse(
            token=SECRET, game_token_id="1", app_id="7", expires_at="x", player_pass=PLAYER
        ),
    )
    yield "PlayerPass", PlayerPass(pass_=SECRET, expires_at="2026-12-04T00:00:00Z")
    yield (
        "AuthResponse",
        AuthResponse(token=SECRET, game_token_id="9", user=AuthUser(user_id="42")),
    )
    yield "FleetSessionAnswer", msgspec.convert(fleet_answer(), FleetSessionAnswer)
    yield "ExecEndpoint", ExecEndpoint(gateway_url="wss://gw.example.test", token=SECRET, host="h")
    yield "ExecVouch", ExecVouch(1, 42, SECRET)
    yield "FleetPlayerToken", FleetPlayerToken(SECRET, 9, replaces=8)
    yield "TokenMaterial", TokenMaterial(SECRET, 9)
    yield "_Grant", _grant(fleet_answer())
    session = SessionStore(MemoryTokenStore(SECRET))
    session.restore()
    yield "SessionStore", session
    yield "AuthState", session_with()
    yield "MemoryTokenStore", MemoryTokenStore(SECRET)
    yield "AsyncGraphQLClient", AsyncGraphQLClient(session_with(), endpoint=ENDPOINT)
    yield "GraphQLClient", GraphQLClient(session_with(), endpoint=ENDPOINT)
    yield (
        "FleetSessionsAPI",
        FleetSessionsAPI(AsyncGraphQLClient(session_with(), endpoint=ENDPOINT)),
    )
    yield (
        "GraphQLSubscriptions",
        GraphQLSubscriptions("wss://ck.example.test/graphql", lambda: SECRET),
    )
    yield "FleetSession", FleetSession(fleet_answer())
    yield "AsyncFleetSession", AsyncFleetSession(fleet_answer())
    client = crowdypy.AsyncCrowdyClient(http_url="https://ck.example.test")
    client.set_token(SECRET)
    yield "AsyncCrowdyClient", client
    for name in ("auth", "portal", "fleet_sessions", "exec", "udp", "graphql", "voxels"):
        yield f"client.{name}", getattr(client, name)
    blocking = CrowdyClient(http_url="https://ck.example.test")
    blocking.set_token(SECRET)
    yield "CrowdyClient", blocking


def test_nothing_that_prints_shows_a_token_or_a_pass() -> None:
    seen = []
    for name, value in held_values():
        seen.append(name)
        shown = shown_by(value)
        assert SECRET not in shown, name
        assert PLAYER not in shown, name
    assert len(seen) == 27
    assert FleetServer(client_port=9) is not None  # a server's address is no secret


async def test_a_hub_connections_repr_shows_no_connect_token() -> None:
    gateway = Gateway("host-a")
    async with serve(gateway.handle, "127.0.0.1", 0) as server:
        port = next(iter(server.sockets)).getsockname()[1]
        connection = await AsyncExecConnection.open_as_server(f"ws://127.0.0.1:{port}", SECRET)
        shown = shown_by(connection)
        assert SECRET not in shown
        assert quote(SECRET, safe="") not in shown
        assert "server=True" in shown
        assert "open=True" in shown
        await connection.close()
        assert "open=False" in repr(connection)
        assert "closed=True" in repr(connection)


def test_what_exposes_a_credential_on_purpose_is_named() -> None:
    # A caller that turns a value into its fields has asked for them: these show the token,
    # and README and MIGRATION say so. The test pins the list, so a new way is a decision.
    answer = AppTokenResponse(
        token=SECRET, game_token_id="1", app_id="7", expires_at="x", player_pass=PLAYER
    )
    assert msgspec.to_builtins(answer)["token"] == SECRET
    assert msgspec.structs.asdict(answer)["player_pass"] == PLAYER
    assert SECRET.encode() in msgspec.json.encode(answer)
    assert dataclasses.asdict(ExecVouch(1, 42, SECRET))["pass_"] == SECRET
    assert FleetPlayerToken(SECRET, 9)._asdict()["token"] == SECRET
    assert next(iter(TokenMaterial(SECRET, 9))) == SECRET
    assert answer.token == SECRET
    # The store a client is given holds the token it was given, and a file store writes it
    # to its file (mode 0600).
    assert MemoryTokenStore(SECRET).get() == SECRET
    assert "path" in vars(FileTokenStore("/tmp/never-written"))
