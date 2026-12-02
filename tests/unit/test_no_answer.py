"""A request that got no answer (0.42.0): the one mutation that is sent again, and the request
path's own count of an endpoint that stopped answering.

From Application API v2.95.0 the token a refresh replaced stays valid for one minute and a
refresh sent again with it answers the same new token, so ``portal.refresh`` sends a refresh
again when no answer came. A refusal is an answer and is never sent again. A client that only
makes requests has no socket to tell it that its API instance went away, so the transport
counts the requests in a row that no answer came to and the client asks the discovery origin.
"""

from __future__ import annotations

import contextlib
import json
from collections.abc import Callable
from typing import Any

import httpx
import pytest

from crowdypy import AsyncCrowdyClient, _dropped_read
from crowdypy._dropped_read import got_no_answer, is_dropped_read
from crowdypy._generated import operations as ops
from crowdypy._sync.domains import portal as blocking_portal
from crowdypy.auth_state import AuthState
from crowdypy.domains import portal as portal_module
from crowdypy.domains.portal import APP_TOKEN_REFRESH_RESEND_WAITS_MS, PortalAPI
from crowdypy.errors import (
    CrowdyError,
    CrowdyGraphQLError,
    CrowdyHttpError,
    CrowdyNetworkError,
    CrowdyProtocolError,
    CrowdyTimeoutError,
)
from crowdypy.graphql import AsyncGraphQLClient
from crowdypy.reach import UnreachableEndpoint
from crowdypy.rediscover import Endpoint
from crowdypy.sync import CrowdyClient

OLD = "o" * 64
NEW = "n" * 64
REFRESHED: dict[str, Any] = {
    "token": NEW,
    "gameTokenId": "43",
    "userId": "7",
    "appId": "42",
    "expiresAt": "2026-12-01T12:30:00.000Z",
}
BUSY = {"code": "PLATFORM_BUSY", "retryAfterMs": 1500, "retryable": True, "blame": "PLATFORM"}

Step = Callable[[httpx.Request], httpx.Response]


def refused(request: httpx.Request) -> httpx.Response:
    raise httpx.ConnectError("connection refused", request=request)


def timed_out(request: httpx.Request) -> httpx.Response:
    raise httpx.ReadTimeout("no answer in time", request=request)


def gateway(status: int, body: str = "<html>bad gateway</html>") -> Step:
    return lambda request: httpx.Response(status, text=body)


def answered(root: str, value: Any) -> Step:
    return lambda request: httpx.Response(200, json={"data": {root: value}})


def refusal(**extensions: Any) -> Step:
    error = {"message": "refused", "extensions": extensions}
    return lambda request: httpx.Response(200, json={"errors": [error]})


class Script:
    """Answers each request with the next step; the last step repeats. Records what was sent."""

    def __init__(self, *steps: Step) -> None:
        self.steps = list(steps)
        self.sent: list[tuple[str, str, str]] = []  # operation, bearer, host

    def handle(self, request: httpx.Request) -> httpx.Response:
        name = json.loads(request.content).get("operationName") or ""
        self.sent.append((name, request.headers.get("authorization", ""), request.url.host))
        step = self.steps.pop(0) if len(self.steps) > 1 else self.steps[0]
        return step(request)

    def bearers(self) -> list[str]:
        return [bearer for _, bearer, _ in self.sent]


def transport(script: Script, session: AuthState) -> AsyncGraphQLClient:
    return AsyncGraphQLClient(
        session,
        endpoint="https://ck-1.example.test/graphql",
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(script.handle)),
    )


@pytest.fixture(autouse=True)
def short_waits(monkeypatch: pytest.MonkeyPatch) -> None:
    assert APP_TOKEN_REFRESH_RESEND_WAITS_MS == (500, 2_000)
    assert blocking_portal.APP_TOKEN_REFRESH_RESEND_WAITS_MS == (500, 2_000)
    monkeypatch.setattr(portal_module, "APP_TOKEN_REFRESH_RESEND_WAITS_MS", (1, 1))
    monkeypatch.setattr(blocking_portal, "APP_TOKEN_REFRESH_RESEND_WAITS_MS", (1, 1))


# ---- the rule ----


def test_no_answer_is_a_network_failure_a_timeout_or_a_gateways_status() -> None:
    assert got_no_answer(CrowdyNetworkError("connection reset"))
    assert got_no_answer(CrowdyTimeoutError(60_000))
    for status in (502, 503, 504):
        assert got_no_answer(CrowdyHttpError(status, "<html>bad gateway</html>"))
    # A refusal is an answer, whatever its status and whatever it asks.
    busy = json.dumps({"errors": [{"message": "busy", "extensions": BUSY}]})
    assert not got_no_answer(CrowdyHttpError(503, busy))
    assert not got_no_answer(CrowdyGraphQLError([{"message": "busy", "extensions": BUSY}]))
    assert not got_no_answer(CrowdyGraphQLError([{"extensions": {"code": "UNAUTHENTICATED"}}]))
    for status in (400, 401, 403, 404, 429, 500):
        assert not got_no_answer(CrowdyHttpError(status, "no"))
    assert not got_no_answer(CrowdyProtocolError("the response has no field"))
    assert not got_no_answer(RuntimeError("boom"))
    # Narrower than the rule for reading again, which also reads again after a busy answer.
    assert is_dropped_read(CrowdyGraphQLError([{"message": "busy", "extensions": BUSY}]))
    assert is_dropped_read(CrowdyHttpError(429, "slow down"))
    assert "got_no_answer" in _dropped_read.__all__


# ---- portal.refresh sends a refresh again with the same token ----


@pytest.mark.parametrize("lost", [refused, timed_out, gateway(502), gateway(503), gateway(504)])
async def test_a_refresh_that_got_no_answer_is_sent_again_with_the_same_token(lost: Step) -> None:
    session = AuthState()
    session.set_token(OLD)
    script = Script(lost, answered("refreshAppToken", REFRESHED))
    token = await PortalAPI(transport(script, session), session).refresh()
    assert token.token == NEW
    assert session.get_token() == NEW
    # The resend carried the token the first try carried: the API answers the same new token
    # to it for a minute.
    assert script.bearers() == [f"Bearer {OLD}", f"Bearer {OLD}"]
    assert [name for name, _, _ in script.sent] == ["RefreshAppToken", "RefreshAppToken"]


async def test_a_refresh_on_a_server_is_sent_again_with_the_same_server() -> None:
    session = AuthState()
    session.set_token(OLD)
    seen: list[Any] = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content)["variables"])
        if len(seen) < 3:
            raise httpx.ReadError("connection dropped", request=request)
        return httpx.Response(200, json={"data": {"refreshAppToken": REFRESHED}})

    graphql = AsyncGraphQLClient(
        session, http_client=httpx.AsyncClient(transport=httpx.MockTransport(answer))
    )
    token = await PortalAPI(graphql, session).refresh({"ip4": "203.0.113.5", "clientPort": 4000})
    assert token.game_token_id == "43"
    assert seen == [{"currentServer": {"ip4": "203.0.113.5", "clientPort": 4000}}] * 3


async def test_a_refresh_is_sent_three_times_at_most_and_then_raises_the_last_failure() -> None:
    session = AuthState()
    session.set_token(OLD)
    script = Script(refused, timed_out, gateway(504))
    with pytest.raises(CrowdyHttpError) as failed:
        await PortalAPI(transport(script, session), session).refresh()
    assert failed.value.status == 504
    assert len(script.sent) == 3
    assert session.get_token() == OLD, "nothing was answered, so the token held is unchanged"


@pytest.mark.parametrize(
    "extensions",
    [
        {"code": "UNAUTHENTICATED"},
        {"code": "LEGAL_ACCEPTANCE_REQUIRED"},
        BUSY,  # busy is an answer too: the caller waits what it names
    ],
)
async def test_a_refused_refresh_is_never_sent_again(extensions: dict[str, Any]) -> None:
    session = AuthState()
    session.set_token(OLD)
    script = Script(refusal(**extensions))
    with pytest.raises(CrowdyGraphQLError) as raised:
        await PortalAPI(transport(script, session), session).refresh()
    assert raised.value.code == extensions["code"]
    assert len(script.sent) == 1
    assert session.get_token() == OLD


async def test_a_refusal_after_a_lost_answer_is_what_is_raised() -> None:
    # An Application API older than v2.95.0 ended the old token when the new one was made.
    session = AuthState()
    session.set_token(OLD)
    script = Script(timed_out, refusal(code="UNAUTHENTICATED"))
    with pytest.raises(CrowdyGraphQLError) as raised:
        await PortalAPI(transport(script, session), session).refresh()
    assert raised.value.code == "UNAUTHENTICATED"
    assert len(script.sent) == 2


async def test_a_refresh_is_not_sent_again_once_the_token_held_has_changed() -> None:
    session = AuthState()
    session.set_token(OLD)

    def signed_out(request: httpx.Request) -> httpx.Response:
        session.set_token(None)  # a sign-out while the refresh was out
        raise httpx.ConnectError("connection refused", request=request)

    script = Script(signed_out, answered("refreshAppToken", REFRESHED))
    with pytest.raises(CrowdyNetworkError):
        await PortalAPI(transport(script, session), session).refresh()
    assert len(script.sent) == 1
    assert session.get_token() is None


async def test_no_other_mutation_is_sent_again() -> None:
    session = AuthState()
    session.set_token("s" * 40)
    script = Script(refused, answered("mintAppToken", REFRESHED))
    with pytest.raises(CrowdyNetworkError):
        await PortalAPI(transport(script, session), session).mint_app_token(42)
    assert len(script.sent) == 1


def test_the_blocking_refresh_sends_again_too() -> None:
    script = Script(refused, gateway(502), answered("refreshAppToken", REFRESHED))
    client = CrowdyClient(
        http_url="https://ck-1.example.test",
        http_client=httpx.Client(transport=httpx.MockTransport(script.handle)),
    )
    client.set_token(OLD)
    assert client.portal.refresh().token == NEW
    assert script.bearers() == [f"Bearer {OLD}"] * 3
    assert client.get_token() == NEW
    client.close()


# ---- the request path counts an endpoint that stopped answering ----


async def test_the_transport_calls_its_handler_after_requests_in_a_row_got_no_answer() -> None:
    script = Script(refused)
    graphql = transport(script, AuthState())
    called: list[int] = []
    reports: list[UnreachableEndpoint] = []

    async def handler(gone: UnreachableEndpoint) -> None:
        called.append(len(script.sent))
        reports.append(gone)

    graphql.set_unreachable_handler(handler, 3)
    for _ in range(7):
        with pytest.raises(CrowdyNetworkError):  # each request still raises its own error
            await graphql.request(ops.ME)
    assert called == [3, 6]
    assert len(script.sent) == 7, "no request is sent again"
    # The handler is told which endpoint, how many, and the last failure on one line.
    assert reports[0].endpoint == "https://ck-1.example.test/graphql"
    assert reports[0].failures == 3
    assert "connection refused" in reports[0].last_error
    assert "\n" not in reports[0].last_error


async def test_any_answer_starts_the_count_again() -> None:
    script = Script(
        refused,
        timed_out,
        refusal(code="FORBIDDEN"),  # a refusal: the endpoint is there
        gateway(502),
        refused,
        answered("me", {"userId": "1"}),
        refused,
        refused,
        gateway(400, "no"),  # an HTTP answer that is not a gateway's
        refused,
        refused,
    )
    graphql = transport(script, AuthState())
    called: list[int] = []

    async def handler(gone: UnreachableEndpoint) -> None:
        called.append(len(script.sent))

    graphql.set_unreachable_handler(handler, 3)
    for _ in range(11):
        with contextlib.suppress(CrowdyError):
            await graphql.request(ops.ME)
    assert called == []


async def test_a_failing_handler_leaves_the_requests_own_error() -> None:
    graphql = transport(Script(timed_out), AuthState())
    calls = 0

    async def handler(gone: UnreachableEndpoint) -> None:
        nonlocal calls
        calls += 1
        raise RuntimeError("discovery is down too")

    graphql.set_unreachable_handler(handler, 1)
    with pytest.raises(CrowdyTimeoutError):
        await graphql.request(ops.ME)
    assert calls == 1


async def test_a_handler_that_asks_through_the_same_transport_is_not_started_again() -> None:
    script = Script(refused)
    graphql = transport(script, AuthState())
    depth = 0

    async def handler(gone: UnreachableEndpoint) -> None:
        nonlocal depth
        depth += 1
        with pytest.raises(CrowdyNetworkError):
            await graphql.request(ops.ME)

    graphql.set_unreachable_handler(handler, 1)
    with pytest.raises(CrowdyNetworkError):
        await graphql.request(ops.ME)
    assert depth == 1
    assert len(script.sent) == 2
    # While the handler ran, the failure inside it counted for nothing: the next one is
    # the first of a new count, and calls the handler again.
    with pytest.raises(CrowdyNetworkError):
        await graphql.request(ops.ME)
    assert depth == 2


async def test_a_move_starts_the_count_again_and_a_request_sent_before_it_counts_for_nothing() -> (
    None
):
    script = Script(refused)
    graphql = transport(script, AuthState())
    called: list[UnreachableEndpoint] = []

    async def handler(gone: UnreachableEndpoint) -> None:
        called.append(gone)

    graphql.set_unreachable_handler(handler, 3)
    for _ in range(2):
        with pytest.raises(CrowdyNetworkError):
            await graphql.request(ops.ME)
    graphql.set_endpoint("https://ck-2.example.test/graphql")
    # A request that names the endpoint the client left reports on that endpoint.
    for _ in range(3):
        with pytest.raises(CrowdyNetworkError):
            await graphql.request(ops.ME, endpoint="https://ck-1.example.test/graphql")
    assert called == []
    for _ in range(2):
        with pytest.raises(CrowdyNetworkError):
            await graphql.request(ops.ME)
    assert called == []
    with pytest.raises(CrowdyNetworkError):
        await graphql.request(ops.ME)
    assert [gone.endpoint for gone in called] == ["https://ck-2.example.test/graphql"]


async def test_no_handler_or_a_count_of_zero_counts_nothing() -> None:
    graphql = transport(Script(refused), AuthState())
    called: list[UnreachableEndpoint] = []

    async def handler(gone: UnreachableEndpoint) -> None:
        called.append(gone)

    graphql.set_unreachable_handler(handler, 0)
    for _ in range(5):
        with pytest.raises(CrowdyNetworkError):
            await graphql.request(ops.ME)
    assert called == []


def app_token() -> Any:
    return portal_module.AppTokenResponse(
        token=OLD, game_token_id="42", app_id="7", expires_at="2099-01-01T00:00:00Z"
    )


async def test_a_client_that_only_makes_requests_rediscovers_and_moves() -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.host == "ck-1.example.test":
            raise httpx.ConnectError("connection refused", request=request)
        return httpx.Response(200, json={"data": {"me": {"userId": "1"}}})

    script = Script(answer)
    asked: list[str | None] = []

    async def rediscover(app_id: str | None) -> Endpoint | None:
        asked.append(app_id)
        return Endpoint("https://ck-2.example.test", "wss://ck-2.example.test")

    client = AsyncCrowdyClient(
        http_url="https://ck-1.example.test",
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(script.handle)),
        rediscover=rediscover,
    )
    client.set_app_token(app_token())
    for _ in range(2):
        with pytest.raises(CrowdyNetworkError):
            await client.users.me()
    assert asked == [], "two requests in a row are not three"
    with pytest.raises(CrowdyNetworkError):
        await client.users.me()
    assert asked == ["7"], "the app of the app token the client holds"
    assert client.graphql_endpoint == "https://ck-2.example.test/graphql"
    assert client.ws_endpoint == "wss://ck-2.example.test/graphql"
    # The next request goes to the instance discovery named, with the same token.
    assert await client.users.me() == {"userId": "1"}
    assert script.sent[-1][1:] == (f"Bearer {OLD}", "ck-2.example.test")
    await client.aclose()


async def test_an_answer_that_names_the_endpoint_held_moves_nothing_and_is_asked_again() -> None:
    script = Script(timed_out)
    asked = 0

    async def rediscover(app_id: str | None) -> Endpoint | None:
        nonlocal asked
        asked += 1
        return Endpoint("https://ck-1.example.test", "wss://ck-1.example.test")

    client = AsyncCrowdyClient(
        http_url="https://ck-1.example.test",
        ws_url="wss://ck-1.example.test",
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(script.handle)),
        rediscover=rediscover,
        rediscover_after_failures=2,
    )
    for _ in range(6):
        with pytest.raises(CrowdyTimeoutError):
            await client.users.me()
    assert asked == 3
    assert client.graphql_endpoint == "https://ck-1.example.test/graphql"
    await client.aclose()


async def test_a_client_without_discovery_counts_nothing() -> None:
    script = Script(refused)
    client = AsyncCrowdyClient(
        http_url="https://ck-1.example.test",
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(script.handle)),
    )
    for _ in range(5):
        with pytest.raises(CrowdyNetworkError):
            await client.users.me()
    assert client.graphql_endpoint == "https://ck-1.example.test/graphql"
    await client.aclose()


def test_the_blocking_client_rediscovers_the_same_way() -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.host == "ck-1.example.test":
            raise httpx.ConnectError("connection refused", request=request)
        return httpx.Response(200, json={"data": {"me": {"userId": "1"}}})

    asked: list[str | None] = []

    def rediscover(app_id: str | None) -> Endpoint | None:
        asked.append(app_id)
        return Endpoint("https://ck-2.example.test", None)

    client = CrowdyClient(
        http_url="https://ck-1.example.test",
        http_client=httpx.Client(transport=httpx.MockTransport(answer)),
        rediscover=rediscover,  # type: ignore[arg-type]
    )
    for _ in range(3):
        with pytest.raises(CrowdyNetworkError):
            client.users.me()
    assert asked == [None], "no app token was given to set_app_token"
    assert client.users.me() == {"userId": "1"}
    client.close()
