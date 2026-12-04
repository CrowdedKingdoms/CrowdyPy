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
from crowdypy import _scrub as scrub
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
        "percent-encoded twice": quote(upper, safe=""),
        "percent-encoded three times, lower case": quote(quote(upper, safe=""), safe="").lower(),
        "its slash encoded twice and the rest as it is": token.replace("/", "%252f"),
    }


def test_the_connect_token_is_taken_out_in_every_form() -> None:
    token = "tok/en=connect+token~1"
    forms = forms_of(token)
    assert len(set(forms.values())) == 11
    for how, written in forms.items():
        text = f"GET /v1/connect?x={written}&y=1 failed"
        scrubbed = scrub.scrub_secret(text, token)
        assert scrubbed == "GET /v1/connect?x=<token>&y=1 failed", how
        # Twice in one text, and beside itself.
        assert scrub.scrub_secret(f"{written} {written}{written}", token) == (
            "<token> <token><token>"
        ), how
    # What only looks like it stays as it is.
    for near in (
        token[:-1],
        token[1:],
        token.upper(),
        token.replace("/", "%2G"),
        token.replace("/", "%2"),
        quote(token, safe="").replace("%2F", "%2F5"),
        "tok/en=connect+token~2",
        "",
    ):
        assert scrub.scrub_secret(f"x {near} y", token) == f"x {near} y", near
    # Nothing to look for, or too little to tell from ordinary text: the text is kept.
    assert scrub.scrub_secret("a t b", "t") == "a t b"
    assert scrub.scrub_secret("text", None) == "text"
    assert scrub.scrub_secret("", token) == ""
    # A token with characters outside ASCII is found by its bytes.
    accented = "tökén-ségrét"
    for written in (accented, quote(accented, safe=""), quote(accented, safe="").lower()):
        assert scrub.scrub_secret(f"x {written} y", accented) == "x <token> y", written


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
    kept = exec_gateway._cause(endpoint, clean)
    assert kept is clean
    # A cause that is kept has no traceback: the socket library's frames hold the URL.
    assert kept.__traceback__ is None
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


# ---------------------------------------------------------------- a token a header cannot carry

#: Tokens as an integrator reads them from a file or an environment variable without
#: stripping them. The stripped token is the valid one; none of these can travel in a header.
MALFORMED = {
    "a trailing line break": f"{PLAYER}\n",
    "a leading space": f" {PLAYER}",
    "a control character": f"{PLAYER[:20]}\x07{PLAYER[20:]}",
    "a byte-order mark": f"\ufeff{PLAYER}",
    "a carriage return and a line break": f"{PLAYER}\r\n",
    "a tab inside": f"{PLAYER[:10]}\t{PLAYER[10:]}",
}


def every_text_of(error: BaseException | None) -> str:
    """Everything a log or a crash report shows of an error: its text, its repr, and the
    same of whatever it is chained from, as far as the chain goes."""
    shown: list[str] = []
    seen: set[int] = set()
    while error is not None and id(error) not in seen:
        seen.add(id(error))
        shown += [str(error), repr(error), repr(getattr(error, "args", ()))]
        cause = getattr(error, "cause", None)
        if isinstance(cause, BaseException):
            shown += [str(cause), repr(cause)]
        nexts = [error.__cause__, error.__context__]
        error = next((e for e in nexts if e is not None), None)
    return " ".join(shown)


def logged(caplog: pytest.LogCaptureFixture) -> str:
    """Every captured record, as its message, its arguments and its formatted line."""
    lines = []
    for record in caplog.records:
        lines += [record.getMessage(), repr(record.args), repr(record.msg)]
        if record.exc_info and record.exc_info[1] is not None:
            lines.append(every_text_of(record.exc_info[1]))
    return " ".join(lines) + caplog.text


def counting_client(
    responder: Any, token: str | None = SECRET
) -> tuple[AsyncGraphQLClient, list[httpx.Request], list[Any], AuthState]:
    """A transport with an unreachable handler that asks after three requests in a row got
    no answer. Returns it with the requests that left, what the handler was told, and the
    session."""
    left: list[httpx.Request] = []
    told: list[Any] = []

    def handler(request: httpx.Request) -> httpx.Response:
        left.append(request)
        return responder(request)

    session = session_with(token)
    graphql = AsyncGraphQLClient(
        session,
        endpoint=ENDPOINT,
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )

    async def unreachable(gone: Any) -> None:
        told.append(gone)

    graphql.set_unreachable_handler(unreachable, 3)
    return graphql, left, told, session


def answers(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json={"data": {"__typename": "Query"}})


def refuses_to_connect(request: httpx.Request) -> httpx.Response:
    raise httpx.ConnectError("All connection attempts failed", request=request)


@pytest.mark.parametrize("how", list(MALFORMED))
async def test_a_bearer_a_header_cannot_carry_is_refused_and_never_shown(
    how: str, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    token = MALFORMED[how]
    graphql, left, told, _ = counting_client(answers)
    fleet_sessions = FleetSessionsAPI(graphql)
    errors: list[BaseException] = []
    # Three in a row, through each way a request takes a bearer of its own.
    for call in (
        lambda: graphql.query("{ __typename }", bearer=token),
        lambda: graphql.request(crowdypy._generated.operations.FLEET_PLAYER_READ, {}, bearer=token),
        lambda: fleet_sessions.read_player(7, token),
    ):
        with pytest.raises(
            ValueError, match="visible ASCII characters with no white space"
        ) as raised:
            await call()
        errors.append(raised.value)
    # Nothing was sent, and three in a row are not three requests the endpoint did not
    # answer: no re-discovery, and the count is where it was.
    assert left == []
    assert told == []
    assert graphql._unreachable_count == 0
    # The token is nowhere: not in the error's text or repr, not in what it is chained
    # from, and not in any log record.
    shown = " ".join(every_text_of(error) for error in errors) + logged(caplog)
    assert PLAYER not in shown, how
    assert token not in shown, how
    for error in errors:
        assert error.__cause__ is None
        assert error.__context__ is None
        assert f"a string of {len(token)} characters" in str(error)
    # The client goes on with its own token.
    await graphql.query("{ __typename }")
    assert left[0].headers["authorization"] == f"Bearer {SECRET}"


@pytest.mark.parametrize("how", list(MALFORMED))
async def test_the_clients_own_token_is_held_to_the_same_rule(
    how: str, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    token = MALFORMED[how].replace(PLAYER, SECRET).replace(PLAYER[:20], SECRET[:20])
    token = token.replace(PLAYER[20:], SECRET[20:]).replace(PLAYER[:10], SECRET[:10])
    token = token.replace(PLAYER[10:], SECRET[10:])
    assert SECRET[:10] in token
    graphql, left, told, session = counting_client(answers, token)
    errors = []
    for _ in range(4):
        with pytest.raises(crowdypy.errors.CrowdyProtocolError) as raised:
            await graphql.query("{ __typename }")
        errors.append(raised.value)
    assert left == []
    assert told == [], "four in a row do not start a re-discovery"
    assert graphql._unreachable_count == 0
    shown = " ".join(every_text_of(error) for error in errors) + logged(caplog)
    assert SECRET not in shown, how
    assert SECRET[:10] not in shown, how
    assert token not in shown, how
    for error in errors:
        assert (error.__cause__, error.__context__, error.cause) == (None, None, None)
        assert "the request was not sent" in str(error)
        assert not got_no_answer(error)
        assert not is_dropped_read(error)
    # With the token as it should be, the same client's requests go out.
    session.set_token(SECRET)
    await graphql.query("{ __typename }")
    assert left[0].headers["authorization"] == f"Bearer {SECRET}"


async def test_a_request_that_never_left_neither_counts_nor_clears_the_count(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    bad = f"{SECRET}\n"
    graphql, left, told, session = counting_client(refuses_to_connect)
    # Two requests the endpoint did not answer.
    for _ in range(2):
        with pytest.raises(crowdypy.errors.CrowdyNetworkError):
            await graphql.query("{ __typename }")
    assert graphql._unreachable_count == 2
    # Malformed tokens in between, the client's own and a request's: the count stays at two.
    session.set_token(bad)
    for _ in range(3):
        with pytest.raises(crowdypy.errors.CrowdyProtocolError):
            await graphql.query("{ __typename }")
    session.set_token(SECRET)
    for _ in range(3):
        with pytest.raises(ValueError):
            await graphql.query("{ __typename }", bearer=bad)
    assert graphql._unreachable_count == 2
    assert told == []
    # The third request that got no answer is the one that asks.
    with pytest.raises(crowdypy.errors.CrowdyNetworkError):
        await graphql.query("{ __typename }")
    assert len(told) == 1
    assert told[0].failures == 3
    assert len(left) == 3
    assert SECRET not in logged(caplog) + repr(told)


@pytest.mark.parametrize(
    "refusal",
    [
        lambda request: httpx.LocalProtocolError(f"Illegal header value b'Bearer {SECRET}\\n'"),
        lambda request: UnicodeEncodeError(
            "ascii", f"Bearer \ufeff{SECRET}", 7, 8, "ordinal not in range(128)"
        ),
    ],
    ids=["LocalProtocolError", "UnicodeEncodeError"],
)
async def test_what_the_http_client_refuses_before_sending_is_never_shown(
    refusal: Any, caplog: pytest.LogCaptureFixture
) -> None:
    # A header the HTTP client will not carry that the SDK did not check: one of the
    # caller's client's own. The library's error names the header's whole value.
    caplog.set_level(logging.DEBUG)

    def refuses(request: httpx.Request) -> httpx.Response:
        raise refusal(request)

    graphql, _, told, _ = counting_client(refuses)
    errors = []
    for _ in range(4):
        with pytest.raises(crowdypy.errors.CrowdyProtocolError) as raised:
            await graphql.query("{ __typename }")
        errors.append(raised.value)
    assert told == []
    assert graphql._unreachable_count == 0
    for error in errors:
        assert str(error).startswith("the request was not sent: the HTTP client refused it")
        assert (error.__cause__, error.__context__, error.cause) == (None, None, None)
        assert not got_no_answer(error)
    assert SECRET not in " ".join(every_text_of(error) for error in errors) + logged(caplog)


def test_the_blocking_client_holds_a_token_to_the_same_rule(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    left: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        left.append(request)
        return httpx.Response(200, json={"data": {}})

    session = session_with(f"{SECRET}\n")
    graphql = GraphQLClient(
        session, endpoint=ENDPOINT, http_client=httpx.Client(transport=httpx.MockTransport(handler))
    )
    with pytest.raises(crowdypy.errors.CrowdyProtocolError) as own:
        graphql.query("{ __typename }")
    session.set_token(SECRET)
    with pytest.raises(ValueError) as given:
        graphql.query("{ __typename }", bearer=f" {PLAYER}")
    assert left == []
    shown = every_text_of(own.value) + every_text_of(given.value) + logged(caplog)
    assert SECRET not in shown
    assert PLAYER not in shown
    assert (own.value.__context__, given.value.__context__) == (None, None)


async def test_the_rediscovery_question_never_logs_a_token(
    caplog: pytest.LogCaptureFixture,
) -> None:
    from crowdypy.rediscover import create_bootstrap_rediscover

    caplog.set_level(logging.DEBUG)
    asked: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        asked.append(request)
        raise httpx.LocalProtocolError(f"Illegal header value b'Bearer {SECRET}\\n'")

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    # A token that cannot travel in a header: the question is not asked.
    malformed = create_bootstrap_rediscover(
        "https://ck.example.test", lambda: f"{SECRET}\n", app_id="7", http_client=http
    )
    assert await malformed("7") is None
    assert asked == []
    # A request the HTTP client refuses for another header: its text is not logged.
    refused = create_bootstrap_rediscover(
        "https://ck.example.test", lambda: SECRET, app_id="7", http_client=http
    )
    assert await refused("7") is None
    assert len(asked) == 1
    assert SECRET not in logged(caplog)
    assert "cannot travel in a header" in caplog.text
    assert "refused the request before sending" in caplog.text


def test_what_is_wrong_with_a_token_is_said_without_the_token() -> None:
    problem = scrub.token_problem
    assert problem(SECRET) is None
    assert problem("!~") is None  # the ends of visible ASCII
    assert problem(None) == "None"
    assert problem("") == "an empty string"
    assert problem(5) == "a value of type int"
    assert problem(SECRET.encode()) == "a value of type bytes"
    assert problem(f"{SECRET}\n") == "a string of 65 characters that holds white space (at its end)"
    assert (
        problem(f" {SECRET}") == "a string of 65 characters that holds white space (at its start)"
    )
    assert problem(f"a b{SECRET}") == "a string of 67 characters that holds white space"
    assert problem(f"{SECRET}\x00") == (
        "a string of 65 characters that holds a control character (at its end)"
    )
    assert problem(f"\ufeff{SECRET}\x7f \n") == (
        "a string of 68 characters that holds white space and a control character and a "
        "character outside ASCII (at its start and at its end)"
    )
    for token in (f"{SECRET}\n", f"\ufeff{SECRET}", f"{SECRET[:5]}\t{SECRET[5:]}"):
        said = problem(token)
        assert said is not None
        assert SECRET[:5] not in said


# ---------------------------------------------------------------- one rule for a hub's texts


def test_whatever_follows_token_in_a_query_is_taken_out_however_it_was_quoted() -> None:
    # The rule that needs no knowledge of the token: it catches one that was cut short,
    # encoded twice or escaped, which the whole-token rule cannot.
    for quoted, kept in (
        ("GET /v1/connect?token=abc123 HTTP/1.1", "GET /v1/connect?token=<token> HTTP/1.1"),
        ("/v1/connect?a=1&token=abc123&b=2", "/v1/connect?a=1&token=<token>&b=2"),
        ("/v1/connect?TOKEN=abc123", "/v1/connect?TOKEN=<token>"),
        ("/v1/connect%3Ftoken%3Dabc123 refused", "/v1/connect%3Ftoken%3D<token> refused"),
        ("/v1/connect%3ftoken%3dabc%2F123", "/v1/connect%3ftoken%3d<token>"),
        ("/v1/connect%253Ftoken%253Dabc%252F123 x", "/v1/connect%253Ftoken%253D<token> x"),
        ("a=1%26token%3Dabc123", "a=1%26token%3D<token>"),
        ("href='/v1/connect?a=1&amp;token=abc123'", "href='/v1/connect?a=1&amp;token=<token>'"),
        ("/v1/connect?a=1;token=abc123", "/v1/connect?a=1;token=<token>"),
        ("no query here: token abc123", "no query here: token abc123"),
        ("?tokens=5 and ?mytoken=5", "?tokens=5 and ?mytoken=5"),
    ):
        assert scrub.scrub_token_query(quoted) == kept, quoted
        assert scrub.shown(quoted, None) == kept
    # Both rules together, and neither marks a text twice.
    token = "tok/en=connect+token~1"
    both = f"/v1/connect?token={token} and again {quote(token, safe='')}"
    assert scrub.shown(both, token) == "/v1/connect?token=<token> and again <token>"
    assert scrub.holds_secret(both, token)
    assert not scrub.holds_secret("nothing here", token)


async def test_a_refused_upgrade_that_quotes_the_url_cut_short_or_encoded_twice() -> None:
    token = "tok/en=connect+token~1"
    twice = quote(quote(token, safe=""), safe="")
    bodies = {
        "cut short": f"bad request /v1/connect?token={quote(token, safe='')[:9]}",
        "encoded twice": f"bad request /v1/connect%3Ftoken%3D{twice}",
        "entity-escaped": f"<a href='/v1/connect?v=1&amp;token={quote(token, safe='')}'>",
        "the token alone, encoded twice": f"no session for {twice}",
    }
    for how, body in bodies.items():

        def refuse(connection: ServerConnection, request: Any, body: str = body) -> Any:
            return connection.respond(HTTPStatus.BAD_REQUEST, body)

        async def never(connection: ServerConnection) -> None:  # pragma: no cover
            await connection.wait_closed()

        async with serve(never, "127.0.0.1", 0, process_request=refuse) as server:
            port = server.sockets[0].getsockname()[1]
            with pytest.raises(CrowdyExecError) as raised:
                await AsyncExecConnection.open(f"ws://127.0.0.1:{port}", token)
        text = every_text_of(raised.value)
        assert "<token>" in text, how
        for piece in (token, quote(token, safe=""), twice, quote(token, safe="")[:9], "tok%"):
            assert piece not in text, (how, piece)
        assert raised.value.__context__ is None, how


def test_the_scrub_leaves_no_secret_in_the_re_cache() -> None:
    import re

    token = "cache-probe/" + "Q" * 40
    assert (
        scrub.scrub_secret(f"x {token} y {quote(token, safe='')}", token) == "x <token> y <token>"
    )
    assert scrub.shown(f"?token={token}", token) == "?token=<token>"
    cached = " ".join(repr(key) for name in ("_cache", "_cache2") for key in getattr(re, name, {}))
    assert "cache-probe" not in cached
    assert "Q" * 40 not in cached


# ---------------------------------------------------------------- nothing rides as context


async def test_a_failed_send_carries_no_library_error_that_holds_the_token() -> None:
    token = "tok/en=connect+token~1"
    gateway = Gateway("host-a")
    async with serve(gateway.handle, "127.0.0.1", 0) as server:
        gateway.port = next(iter(server.sockets)).getsockname()[1]
        connection = await AsyncExecConnection.open(f"ws://127.0.0.1:{gateway.port}", token)

        class Closed:
            """The connection's socket, closed by a gateway that quoted the token."""

            async def send(self, data: bytes) -> None:
                raise OSError(
                    f"closed: 4403 access ended for /v1/connect?token={quote(token, safe='')}"
                )

            async def close(self) -> None:
                return None

        real = connection._ws
        connection._ws = Closed()  # type: ignore[assignment]
        with pytest.raises(CrowdyExecError) as raised:
            await connection.call("combat", "m1", "hit")
        assert raised.value.message == "Unavailable: sending to the execution host failed"
        assert (raised.value.__cause__, raised.value.__context__, raised.value.cause) == (
            None,
            None,
            None,
        )
        assert token not in every_text_of(raised.value)
        assert quote(token, safe="") not in every_text_of(raised.value)

        # An error whose text is clean is still the cause, and still not the context.
        class Broken(Closed):
            async def send(self, data: bytes) -> None:
                raise OSError("broken pipe")

        connection._ws = Broken()  # type: ignore[assignment]
        with pytest.raises(CrowdyExecError) as clean:
            await connection.call("combat", "m1", "hit")
        assert isinstance(clean.value.__cause__, OSError)
        assert clean.value.__context__ is None
        assert clean.value.__cause__.__traceback__ is None
        connection._ws = real
        await connection.close()


def test_the_blocking_connections_failed_send_carries_no_context() -> None:
    token = "tok/en=connect+token~1"
    connection = ExecConnection(
        lambda: ExecEndpoint(gateway_url="ws://127.0.0.1:1", token=token, host="h"), reconnect=False
    )

    class Closed:
        def send(self, data: bytes) -> None:
            raise OSError(f"closed: /v1/connect%3Ftoken%3D{quote(quote(token, safe=''), safe='')}")

    connection._ws = Closed()  # type: ignore[assignment]
    connection._endpoint = ExecEndpoint(gateway_url="ws://127.0.0.1:1", token=token, host="h")
    with pytest.raises(CrowdyExecError) as raised:
        connection.call("combat", "m1", "hit")
    assert (raised.value.__cause__, raised.value.__context__) == (None, None)
    assert "tok" not in every_text_of(raised.value).replace("token", "")
    connection._ws = None


async def test_a_refused_subscription_redirect_carries_no_context(
    two_servers: tuple[int, int, list[str], list[str]],
) -> None:
    first, second, _, _ = two_servers
    subscriptions = GraphQLSubscriptions(f"ws://127.0.0.1:{first}/graphql", lambda: SECRET)
    with pytest.raises(CrowdyRealtimeError) as raised:
        await subscriptions.connect()
    # The library's error holds the answer's headers, which say where the redirect pointed.
    assert (raised.value.__cause__, raised.value.__context__) == (None, None)
    assert str(second) not in every_text_of(raised.value)
    await subscriptions.close()


async def test_a_late_close_of_a_socket_is_scrubbed_with_the_token_it_was_opened_with() -> None:
    # After a redial the connection holds another endpoint. A close of the socket that was
    # opened with the first one quotes the first connect token.
    first, second = "first/connect+token~1", "second/connect+token~2"
    gateway = Gateway("host-a")
    async with serve(gateway.handle, "127.0.0.1", 0) as server:
        gateway.port = next(iter(server.sockets)).getsockname()[1]
        connection = await AsyncExecConnection.open(f"ws://127.0.0.1:{gateway.port}", first)
        reasons: list[str] = []
        ended = asyncio.Event()
        connection.on_access_ended(lambda reason: (reasons.append(reason), ended.set()))
        connection._endpoint = ExecEndpoint(
            gateway_url=f"ws://127.0.0.1:{gateway.port}", token=second, host="host-b"
        )
        gateway.end_access = f"ended {first}"
        with pytest.raises(CrowdyExecError) as caught:
            await connection.call("combat", "m1", "hit")
        await asyncio.wait_for(ended.wait(), 3)
        assert reasons == ["ended <token>"]
        assert first not in every_text_of(caught.value)
        await connection.close()


# ---------------------------------------------------------------- the socket library's log


def socket_records(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    return [record for record in caplog.records if record.name == "crowdypy.websockets"]


async def test_with_debug_on_no_log_record_holds_a_hub_connect_token_or_a_pass(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    token = "tok/en=connect+token~1"
    pass_ = "eyJ.a-players-pass." + "p" * 60
    gateway = Gateway("host-a")
    async with serve(
        gateway.handle, "127.0.0.1", 0, logger=logging.getLogger("test.server")
    ) as server:
        gateway.port = next(iter(server.sockets)).getsockname()[1]
        connection = await AsyncExecConnection.open_as_server(
            f"ws://127.0.0.1:{gateway.port}", token
        )
        await connection.call("combat", "m1", "hit", {"weapon": 1})
        reply = await connection.vouch(42, pass_)
        assert reply.pass_invalid()
        await connection.close()
    records = socket_records(caplog)
    # The library logged through the SDK's logger: the request line is there, without its
    # query, and so are the frames, without their contents.
    said = [record.getMessage() for record in records]
    assert "> GET /v1/connect?token=<token> HTTP/1.1" in said
    assert any(line.startswith("> BINARY <contents not shown>") for line in said)
    assert not [
        r for r in caplog.records if r.name.startswith("websockets") and "GET" in r.getMessage()
    ]
    client_side = " ".join(
        f"{r.getMessage()} {r.msg!r} {r.args!r}" for r in caplog.records if r.name != "test.server"
    )
    for secret in (
        token,
        quote(token, safe=""),
        "tok%2F",
        pass_,
        pass_.encode().hex()[:24],
        "70" * 8,
    ):
        assert secret not in client_side, secret


def test_with_debug_on_the_blocking_hub_connection_logs_no_connect_token(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    token = "tok/en=connect+token~1"
    gateway = Gateway("host-sync")
    ready = threading.Event()
    loop = asyncio.new_event_loop()
    state: dict[str, Any] = {}

    async def run() -> None:
        state["stop"] = loop.create_future()
        async with serve(
            gateway.handle, "127.0.0.1", 0, logger=logging.getLogger("test.server")
        ) as server:
            gateway.port = next(iter(server.sockets)).getsockname()[1]
            ready.set()
            await state["stop"]

    thread = threading.Thread(target=loop.run_until_complete, args=(run(),), daemon=True)
    thread.start()
    assert ready.wait(5)
    try:
        connection = ExecConnection.open(f"ws://127.0.0.1:{gateway.port}", token)
        assert connection.call("combat", "m1", "hit", {"weapon": 1})["host"] == "host-sync"
        connection.close()
    finally:
        loop.call_soon_threadsafe(state["stop"].set_result, None)
        thread.join(5)
    said = [record.getMessage() for record in socket_records(caplog)]
    assert "> GET /v1/connect?token=<token> HTTP/1.1" in said
    client_side = " ".join(
        f"{r.getMessage()} {r.msg!r} {r.args!r}" for r in caplog.records if r.name != "test.server"
    )
    assert token not in client_side
    assert quote(token, safe="") not in client_side


async def test_with_debug_on_no_log_record_holds_a_subscriptions_bearer(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    got: list[str] = []

    async def accept(connection: ServerConnection) -> None:
        async for message in connection:
            got.append(str(message))
            await connection.send('{"type":"connection_ack"}')

    async with serve(
        accept, "127.0.0.1", 0, subprotocols=["graphql-transport-ws"],  # type: ignore[list-item]
        logger=logging.getLogger("test.server"),
    ) as server:  # fmt: skip
        port = next(iter(server.sockets)).getsockname()[1]
        subscriptions = GraphQLSubscriptions(f"ws://127.0.0.1:{port}/graphql", lambda: SECRET)
        await subscriptions.connect()
        await subscriptions.close()
    # The first message did carry the bearer, and the library logged the frame.
    assert SECRET in got[0]
    said = [record.getMessage() for record in socket_records(caplog)]
    assert any(line.startswith("> TEXT <contents not shown>") for line in said)
    client_side = " ".join(
        f"{r.getMessage()} {r.msg!r} {r.args!r}" for r in caplog.records if r.name != "test.server"
    )
    # Neither the bearer nor its end, which an elided frame would show.
    assert SECRET not in client_side
    assert SECRET[-12:] not in client_side
    assert "connection_init" not in client_side


def test_the_socket_logs_filter_rewrites_every_kind_of_line() -> None:
    logger = scrub.SOCKET_LOGGER
    assert logger.name == "crowdypy.websockets"
    seen: list[logging.LogRecord] = []

    class Keep(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            seen.append(record)

    handler = Keep(level=logging.DEBUG)
    logger.addHandler(handler)
    before = logger.level
    logger.setLevel(logging.DEBUG)
    try:
        logger.debug("> GET %s HTTP/1.1", f"/v1/connect?token={SECRET}")
        logger.debug("> %s: %s", "Authorization", f"Bearer {SECRET}")
        logger.debug("> %s: %s", "Cookie", f"ck-lb={SECRET}")
        logger.debug("> %s: %s", "Host", "gw.example.test")
        logger.debug(
            "> %s",
            f'TEXT \'{{"type":"connection_init","payload":{{"Authorization":"Bearer {SECRET}"}}}}\' [150 bytes]',
        )
        logger.debug("< %s", f"CLOSE 4403 (private use) access ended {SECRET} [70 bytes]")
        logger.debug("< %s", "BINARY 81 00 01 02 [4 bytes]")
        logger.debug("the server said Bearer %s, twice", SECRET)
        try:
            raise OSError(f"cannot reach /v1/connect?token={SECRET}")
        except OSError:
            logger.error("opening handshake failed", exc_info=True)
    finally:
        logger.removeHandler(handler)
        logger.setLevel(before)
    assert [record.getMessage() for record in seen] == [
        "> GET /v1/connect?token=<token> HTTP/1.1",
        "> Authorization: <not shown>",
        "> Cookie: <not shown>",
        "> Host: gw.example.test",
        "> TEXT <contents not shown> [150 bytes]",
        "< CLOSE <contents not shown> [70 bytes]",
        "< BINARY <contents not shown> [4 bytes]",
        "the server said Bearer <token>, twice",
        "opening handshake failed (OSError: cannot reach /v1/connect?token=<token>)",
    ]
    for record in seen:
        assert (
            SECRET not in f"{record.msg!r} {record.args!r} {record.exc_info!r} {record.exc_text!r}"
        )
        assert record.exc_info is None
