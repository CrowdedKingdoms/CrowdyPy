"""Where a client goes when its endpoint stops answering, and when a refresh names another
address (0.42.0; CrowdyCPP 0.96.0 has the same re-discovery rules).

The client remembers the addresses it could not reach, and follows no answer that names one
of them: a re-discovery answer that does sends it to the shared origin itself, and a
refresh's answer that does is left alone. A refresh's answer that names another address
moves the client's requests there (Application API v2.95.1 answers a refresh with the
instance that answered it, so the address differs only when that instance is leaving or the
call went through the shared origin).
"""

from __future__ import annotations

import json
import re
import ssl
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest

import crowdypy
from crowdypy import AsyncCrowdyClient
from crowdypy._dropped_read import got_no_answer
from crowdypy._sync.domains import portal as blocking_portal
from crowdypy.domains import portal as portal_module
from crowdypy.domains.portal import APP_TOKEN_REFRESH_TIMEOUT_S, AppTokenResponse
from crowdypy.errors import CrowdyGraphQLError, CrowdyNetworkError, CrowdyTimeoutError
from crowdypy.graphql import DEFAULT_CONNECT_TIMEOUT_S, DEFAULT_TIMEOUT_S
from crowdypy.reach import (
    RediscoverResult,
    UnreachableAddresses,
    UnreachableEndpoint,
    address_key,
)
from crowdypy.rediscover import REDISCOVER_PROBE_TIMEOUT_S, Endpoint
from crowdypy.sync import CrowdyClient

SHARED = "https://ck.example.test"
ONE = "https://ck-1.example.test"
TWO = "https://ck-2.example.test"
THREE = "https://ck-3.example.test"
OLD = "o" * 64
NEW = "n" * 64


def gql(origin: str) -> str:
    return f"{origin}/graphql"


def refreshed(url: str | None = None, ws_url: str | None = None) -> dict[str, Any]:
    return {
        "token": NEW,
        "gameTokenId": "43",
        "userId": "7",
        "appId": "7",
        "expiresAt": "2026-12-01T12:30:00.000Z",
        "applicationApiUrl": url,
        "applicationApiWsUrl": ws_url,
        "discoveryUrl": SHARED,
    }


class Api:
    """Every host of an estate behind one mock transport. ``down`` hosts refuse the
    connection, ``bootstrap`` is what the shared origin says of where the app is served, and
    ``refresh`` is the address a refresh's answer names."""

    def __init__(self) -> None:
        self.down: set[str] = set()
        self.bootstrap: str | None = TWO
        self.refresh: Callable[[httpx.Request], dict[str, Any]] = lambda request: refreshed()
        #: While set, a refresh is refused with these extensions.
        self.refusal: dict[str, Any] | None = None
        self.sent: list[tuple[str, str, str]] = []  # operation, host, bearer
        self.timeouts: list[tuple[str, float | None]] = []

    def handle(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        name = body.get("operationName") or (
            "Rediscover" if "CrowdyPyRediscover" in body["query"] else ""
        )
        self.sent.append((name, request.url.host, request.headers.get("authorization", "")))
        self.timeouts.append((name, (request.extensions.get("timeout") or {}).get("read")))
        if request.url.host in self.down:
            raise httpx.ConnectError("connection refused", request=request)
        if name == "Rediscover":
            found = {
                "applicationApiUrl": self.bootstrap,
                "applicationApiWsUrl": self.bootstrap.replace("https://", "wss://")
                if self.bootstrap
                else None,
                "discoveryUrl": SHARED,
            }
            return httpx.Response(200, json={"data": {"gameClientBootstrap": found}})
        if name.startswith("RefreshAppToken") and self.refusal is not None:
            error = {"message": "refused", "extensions": self.refusal}
            return httpx.Response(200, json={"errors": [error]})
        if name.startswith("RefreshAppToken"):
            return httpx.Response(200, json={"data": {"refreshAppToken": self.refresh(request)}})
        return httpx.Response(200, json={"data": {"me": {"userId": "7"}}})

    def hosts(self, name: str) -> list[str]:
        return [host for sent, host, _ in self.sent if sent.startswith(name)]


def game_client(api: Api, origin: str = ONE, **options: Any) -> AsyncCrowdyClient:
    """A client that only makes requests: an instance's own address, the shared origin for
    re-discovery, and the app it plays."""
    options.setdefault("discovery_url", SHARED)
    options.setdefault("app_id", 7)
    client = AsyncCrowdyClient(
        http_url=origin,
        ws_url=origin.replace("https://", "wss://"),
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(api.handle)),
        **options,
    )
    client.set_token(OLD)
    return client


@pytest.fixture(autouse=True)
def short_waits(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(portal_module, "APP_TOKEN_REFRESH_RESEND_WAITS_MS", (1, 1))
    monkeypatch.setattr(blocking_portal, "APP_TOKEN_REFRESH_RESEND_WAITS_MS", (1, 1))


# ---- the address a URL names ----


@pytest.mark.parametrize(
    ("url", "key"),
    [
        ("https://ck-va-2.example.com/graphql", "ck-va-2.example.com"),
        ("wss://CK-VA-2.Example.com/graphql?x=1", "ck-va-2.example.com"),
        ("https://ck-va-2.example.com:443", "ck-va-2.example.com"),
        ("http://localhost:80/graphql", "localhost"),
        ("http://localhost:3000/graphql", "localhost:3000"),
        ("https://ck-va-2.example.com:8443/graphql", "ck-va-2.example.com:8443"),
        ("ck-va-2.example.com", "ck-va-2.example.com"),
        ("ck-va-2.example.com:8443/graphql", "ck-va-2.example.com:8443"),
        ("https://user:secret@ck-va-2.example.com/graphql", "ck-va-2.example.com"),
        ("https://[2001:DB8::10]:8443/graphql", "[2001:db8::10]:8443"),
        ("https://[2001:db8::10]/graphql", "[2001:db8::10]"),
        ("https://[2001:db8::10", ""),
        ("https:///graphql", ""),
        ("", ""),
        (None, ""),
    ],
)
def test_address_key_names_the_host_and_a_port_that_is_not_the_schemes_own(
    url: str | None, key: str
) -> None:
    assert address_key(url) == key


# ---- the addresses a client could not reach ----


def test_an_address_is_remembered_for_five_minutes_from_its_last_report() -> None:
    gone = UnreachableAddresses()
    assert (gone.MAX_ADDRESSES, gone.FORGET_AFTER_MS) == (8, 300_000)
    gone.remember(gql(ONE), 1_000)
    # An instance's https and wss URLs are one address; another instance is another.
    assert gone.contains("wss://ck-1.example.test/graphql", 2_000)
    assert not gone.contains(gql(TWO), 2_000)
    assert gone.contains(ONE, 300_999)
    assert not gone.contains(ONE, 301_000)
    # Reported again, its time starts again.
    gone.remember(ONE, 200_000)
    assert gone.contains(ONE, 499_999)
    assert gone.size(499_999) == 1
    assert gone.size(500_000) == 0
    # It answered.
    gone.remember(ONE, 600_000)
    gone.forget("https://ck-1.example.test")
    assert not gone.contains(ONE, 600_001)
    # A value that names no host is nothing to remember.
    gone.remember("", 600_000)
    gone.remember(None, 600_000)
    assert gone.size(600_000) == 0
    assert not gone.contains("", 600_000)


def test_eight_addresses_are_remembered_and_the_one_reported_longest_ago_makes_room() -> None:
    gone = UnreachableAddresses()
    for index in range(8):
        gone.remember(f"https://ck-{index}.example.test", 1_000 + index)
    gone.remember("https://ck-0.example.test", 2_000)  # reported again: no longer the oldest
    gone.remember("https://ck-8.example.test", 3_000)
    assert gone.size(3_000) == 8
    assert not gone.contains("https://ck-1.example.test", 3_000)
    assert gone.contains("https://ck-0.example.test", 3_000)
    assert gone.contains("https://ck-8.example.test", 3_000)


# ---- rediscover_away_from ----


async def test_an_answer_that_names_another_address_is_followed() -> None:
    api = Api()
    client = game_client(api)
    result = await client.rediscover_away_from("7")
    assert result == RediscoverResult(
        moved=True, endpoint=gql(TWO), on_shared_origin=False, nowhere_else=False
    )
    assert client.graphql_endpoint == gql(TWO)
    assert client.ws_endpoint == "wss://ck-2.example.test/graphql"
    assert api.hosts("Rediscover") == ["ck.example.test"]
    await client.aclose()


async def test_an_answer_that_names_the_address_in_use_sends_the_client_to_the_shared_origin() -> (
    None
):
    api = Api()
    api.bootstrap = ONE  # the shared origin still believes the instance is serving
    client = game_client(api)
    result = await client.rediscover_away_from("7")
    assert result == RediscoverResult(
        moved=True, endpoint=gql(SHARED), on_shared_origin=True, nowhere_else=False
    )
    assert client.graphql_endpoint == gql(SHARED)
    assert client.ws_endpoint == "wss://ck.example.test/graphql"
    # The next request goes through the shared origin, with the token the client holds.
    assert await client.users.me() == {"userId": "7"}
    assert api.sent[-1] == ("Me", "ck.example.test", f"Bearer {OLD}")
    await client.aclose()


async def test_an_answer_that_names_an_address_the_caller_could_not_reach_is_not_followed() -> None:
    api = Api()
    api.bootstrap = TWO
    client = game_client(api)
    # A URL or a host, as the caller has it.
    result = await client.rediscover_away_from("7", ["ck-2.example.test", gql(THREE)])
    assert (result.moved, result.endpoint, result.on_shared_origin) == (True, gql(SHARED), True)

    # The address stays remembered: a later answer naming it is not followed either, from
    # either call. The client is on the shared origin already, so there is nowhere else.
    again = await client.rediscover_away_from("7")
    assert again == RediscoverResult(
        moved=False, endpoint=gql(SHARED), on_shared_origin=True, nowhere_else=True
    )
    assert await client.rediscover_endpoint("7") is False
    assert client.graphql_endpoint == gql(SHARED)

    # An instance the client has no report of is followed from there.
    api.bootstrap = THREE.replace("ck-3", "ck-4")
    moved = await client.rediscover_away_from("7")
    assert (moved.moved, moved.endpoint, moved.on_shared_origin) == (
        True,
        "https://ck-4.example.test/graphql",
        False,
    )
    await client.aclose()


async def test_rediscover_endpoint_keeps_its_contract_and_shares_what_is_remembered() -> None:
    api = Api()
    api.bootstrap = ONE
    client = game_client(api)
    # An answer that names the endpoint held is no move, and the address in use does not
    # count as one the caller could not reach.
    assert await client.rediscover_endpoint("7") is False
    assert client.graphql_endpoint == gql(ONE)
    # Once it is remembered as unreachable, the same answer sends the client to the shared
    # origin.
    client._unreachable.remember(gql(ONE))
    assert await client.rediscover_endpoint("7") is True
    assert client.graphql_endpoint == gql(SHARED)
    await client.aclose()


async def test_nowhere_else_is_said_plainly() -> None:
    api = Api()

    # No re-discovery configured.
    bare = AsyncCrowdyClient(
        http_url=ONE, http_client=httpx.AsyncClient(transport=httpx.MockTransport(api.handle))
    )
    assert await bare.rediscover_away_from("7", [ONE]) == RediscoverResult(
        moved=False, endpoint=gql(ONE), on_shared_origin=False, nowhere_else=True
    )
    await bare.aclose()

    # The shared origin does not answer.
    api.down = {"ck.example.test"}
    client = game_client(api)
    assert await client.rediscover_away_from("7") == RediscoverResult(
        moved=False, endpoint=gql(ONE), on_shared_origin=False, nowhere_else=True
    )
    # It answers and names no address.
    api.down = set()
    api.bootstrap = None
    assert (await client.rediscover_away_from("7")).nowhere_else
    # The client knows no app to ask about.
    assert (await client.rediscover_away_from(None)).nowhere_else
    assert api.hosts("Rediscover") == ["ck.example.test", "ck.example.test"]
    await client.aclose()


async def test_a_callback_of_the_callers_proves_nothing_about_the_shared_origin() -> None:
    api = Api()
    asked: list[str | None] = []

    async def rediscover(app_id: str | None) -> Endpoint | None:
        asked.append(app_id)
        return Endpoint(TWO, None)

    client = game_client(api, rediscover=rediscover)
    # The caller could reach neither the instance the answer names nor the shared origin.
    result = await client.rediscover_away_from("7", [TWO, SHARED])
    assert result == RediscoverResult(
        moved=False, endpoint=gql(ONE), on_shared_origin=False, nowhere_else=True
    )
    assert asked == ["7"]
    await client.aclose()

    # A callback that raises moves nothing.
    async def broken(app_id: str | None) -> Endpoint | None:
        raise RuntimeError("the identity client is gone")

    client = game_client(api, rediscover=broken)
    assert (await client.rediscover_away_from("7")).nowhere_else
    await client.aclose()


async def test_the_shared_origin_is_no_way_out_when_it_is_outside_the_estate() -> None:
    api = Api()
    api.bootstrap = ONE
    client = game_client(api, discovery_url="https://ck.elsewhere.example")
    api_hosts_before = len(api.sent)
    result = await client.rediscover_away_from("7")
    assert result == RediscoverResult(
        moved=False, endpoint=gql(ONE), on_shared_origin=False, nowhere_else=True
    )
    assert len(api.sent) == api_hosts_before + 1  # the question, and no move
    await client.aclose()


async def test_an_answer_with_only_a_websocket_address_moves_nothing() -> None:
    async def rediscover(app_id: str | None) -> Endpoint | None:
        return Endpoint(None, "wss://ck-2.example.test")

    client = game_client(Api(), rediscover=rediscover)
    result = await client.rediscover_away_from("7")
    assert (result.moved, result.nowhere_else) == (False, True)
    assert client.ws_endpoint == "wss://ck-1.example.test/graphql"
    await client.aclose()


# ---- the request path ----


async def test_requests_that_get_no_answer_move_a_request_only_client_off_a_dead_instance() -> None:
    api = Api()
    api.down = {"ck-1.example.test"}
    api.bootstrap = ONE  # the shared origin has not noticed yet
    client = game_client(api)
    for _ in range(3):
        with pytest.raises(CrowdyNetworkError):
            await client.users.me()
    # The third failure asked the shared origin for the client's app, was told the address
    # that had just failed, and moved to the shared origin itself.
    assert api.hosts("Rediscover") == ["ck.example.test"]
    assert client.graphql_endpoint == gql(SHARED)
    assert await client.users.me() == {"userId": "7"}
    assert api.sent[-1][1] == "ck.example.test"
    # The question waits 10 seconds at most, where a request waits 60.
    assert dict(api.timeouts)["Rediscover"] == REDISCOVER_PROBE_TIMEOUT_S == 10.0
    assert dict(api.timeouts)["Me"] == DEFAULT_TIMEOUT_S == 60.0
    await client.aclose()


async def test_the_app_is_the_app_tokens_or_the_one_the_client_was_built_with() -> None:
    api = Api()
    client = game_client(api, app_id=None)
    assert client.active_app_id() is None
    client.set_app_token(
        AppTokenResponse(token=OLD, game_token_id="42", app_id="9", expires_at="2099-01-01")
    )
    assert client.active_app_id() == "9"
    await client.aclose()
    assert game_client(api, app_id=7).active_app_id() == "7"


async def test_a_client_that_knows_no_app_says_so_once(
    caplog: pytest.LogCaptureFixture,
) -> None:
    api = Api()
    api.down = {"ck-1.example.test"}
    client = game_client(api, app_id=None)
    with caplog.at_level("WARNING", logger="crowdypy"):
        for _ in range(9):
            with pytest.raises(CrowdyNetworkError):
                await client.users.me()
    said = [record for record in caplog.records if "knows no app id" in record.getMessage()]
    assert len(said) == 1
    assert api.hosts("Rediscover") == []
    assert client.graphql_endpoint == gql(ONE)
    await client.aclose()


async def test_a_count_of_zero_switches_the_request_paths_re_discovery_off() -> None:
    api = Api()
    api.down = {"ck-1.example.test"}
    client = game_client(api, rediscover_after_failures=0)
    for _ in range(6):
        with pytest.raises(CrowdyNetworkError):
            await client.users.me()
    assert api.hosts("Rediscover") == []
    await client.aclose()


# ---- a refresh's answer names the address to use ----


async def test_a_refresh_that_names_another_address_moves_the_clients_requests() -> None:
    api = Api()
    api.refresh = lambda request: refreshed(TWO, "wss://ck-2.example.test")
    client = game_client(api)
    token = await client.portal.refresh()
    assert token.application_api_url == TWO
    assert api.hosts("RefreshAppToken") == ["ck-1.example.test"]
    assert client.graphql_endpoint == gql(TWO)
    assert client.ws_endpoint == "wss://ck-2.example.test/graphql"
    # The next request goes there, with the new token.
    await client.users.me()
    assert api.sent[-1] == ("Me", "ck-2.example.test", f"Bearer {NEW}")
    await client.aclose()


@pytest.mark.parametrize(
    "named",
    [
        ONE,
        "https://ck-1.example.test/",
        "https://CK-1.example.test:443/graphql",
        "",
        None,
    ],
    ids=["the same", "a trailing slash", "its port and path", "empty", "none"],
)
async def test_a_refresh_that_names_the_address_in_use_or_none_moves_nothing(
    named: str | None,
) -> None:
    api = Api()
    api.refresh = lambda request: refreshed(named)
    client = game_client(api)
    await client.portal.refresh()
    assert client.graphql_endpoint == gql(ONE)
    assert client.ws_endpoint == "wss://ck-1.example.test/graphql"
    await client.users.me()
    assert api.sent[-1] == ("Me", "ck-1.example.test", f"Bearer {NEW}")
    await client.aclose()


async def test_a_refresh_through_the_shared_origin_moves_to_the_instance_that_answered() -> None:
    api = Api()
    api.refresh = lambda request: refreshed(TWO)
    client = game_client(api, origin=SHARED)
    await client.refresh_gameplay_token()
    assert client.graphql_endpoint == gql(TWO)
    # No WebSocket address in the answer: the client's follows its requests.
    assert client.ws_endpoint == "wss://ck-2.example.test/graphql"
    assert client.app_token is not None
    assert client.app_token.token == NEW
    await client.aclose()


async def test_a_refresh_does_not_send_the_client_to_an_address_it_could_not_reach() -> None:
    api = Api()
    api.refresh = lambda request: refreshed(TWO)
    client = game_client(api)
    await client.rediscover_away_from(None, [TWO])  # no app to ask about: it only remembers
    await client.portal.refresh()
    assert client.graphql_endpoint == gql(ONE)
    await client.aclose()


async def test_a_refresh_does_not_send_the_client_outside_its_estate() -> None:
    api = Api()
    api.refresh = lambda request: refreshed("https://ck.attacker.example")
    client = game_client(api)
    await client.portal.refresh()
    assert client.graphql_endpoint == gql(ONE)
    await client.users.me()
    assert api.sent[-1][1] == "ck-1.example.test", "the new token went nowhere else"
    await client.aclose()


async def test_follow_refresh_address_takes_the_answer_of_a_refresh_your_own_code_made() -> None:
    client = game_client(Api())
    assert client.follow_refresh_address({"applicationApiUrl": ONE}) is False
    assert client.follow_refresh_address({"token": NEW}) is False
    assert client.follow_refresh_address({"applicationApiUrl": 7}) is False
    assert client.follow_refresh_address({"applicationApiUrl": TWO}) is True
    assert client.graphql_endpoint == gql(TWO)
    assert client.ws_endpoint == "wss://ck-2.example.test/graphql"
    await client.aclose()


async def test_a_refresh_sent_again_goes_to_the_address_the_first_send_went_to() -> None:
    api = Api()
    seen = 0

    def answer(request: httpx.Request) -> dict[str, Any]:
        nonlocal seen
        seen += 1
        if seen < 3:
            raise httpx.ReadError("connection dropped", request=request)
        return refreshed(TWO)

    api.refresh = answer
    api.bootstrap = THREE
    # The request path re-discovers after two unanswered requests here, so the client has
    # moved to another instance by the time the refresh is sent the third time.
    client = game_client(api, rediscover_after_failures=2)
    token = await client.portal.refresh()
    assert token.token == NEW
    assert api.hosts("RefreshAppToken") == ["ck-1.example.test"] * 3
    assert api.hosts("Rediscover") == ["ck.example.test"]
    # The address the answer names is followed once the answer has arrived.
    assert client.graphql_endpoint == gql(TWO)
    await client.aclose()


async def test_a_refresh_that_is_refused_moves_nothing() -> None:
    api = Api()
    api.refusal = {"code": "UNAUTHENTICATED"}
    client = game_client(api)
    with pytest.raises(CrowdyGraphQLError):
        await client.portal.refresh()
    assert client.graphql_endpoint == gql(ONE)
    assert client.get_token() == OLD
    await client.aclose()


# ---- how long a refresh waits ----


async def test_a_refresh_waits_ten_seconds_unless_the_client_was_given_a_timeout() -> None:
    # Three sends and the 0.5 and 2 seconds between them end inside the minute the old token
    # has left, and the first two inside the 30 seconds a realtime connection waits for its
    # session provider.
    assert APP_TOKEN_REFRESH_TIMEOUT_S == 10.0
    assert 3 * APP_TOKEN_REFRESH_TIMEOUT_S + 0.5 + 2.0 < 60
    assert 2 * APP_TOKEN_REFRESH_TIMEOUT_S + 0.5 < 30

    api = Api()
    client = game_client(api)
    assert client.graphql.timeout_is_default
    await client.portal.refresh()
    await client.users.me()
    assert api.timeouts == [("RefreshAppToken", 10.0), ("Me", 60.0)]
    await client.aclose()

    # A timeout the caller set is kept for every request, the refresh included.
    for given in (30.0, 5.0, 60.0):
        api = Api()
        client = game_client(api, timeout=given)
        assert not client.graphql.timeout_is_default
        await client.portal.refresh({"ip4": "203.0.113.5", "clientPort": 4000})
        await client.users.me()
        assert api.timeouts == [("RefreshAppTokenOnServer", given), ("Me", given)]
        await client.aclose()


async def test_a_client_built_not_to_follow_stays_on_the_endpoint_it_was_built_with() -> None:
    api = Api()
    api.refresh = lambda request: refreshed(TWO)
    client = game_client(api, follow_refresh_address=False)
    token = await client.portal.refresh()
    assert token.token == NEW  # the refresh installs its token, and moves nothing
    assert client.get_token() == NEW
    assert client.graphql_endpoint == gql(ONE)
    await client.refresh_gameplay_token()
    assert client.graphql_endpoint == gql(ONE)
    # A call of your own still follows: the switch is for what the client does by itself.
    assert client.follow_refresh_address(token) is True
    assert client.graphql_endpoint == gql(TWO)
    await client.aclose()


async def test_the_deprecated_address_names_are_followed_when_the_new_ones_are_missing() -> None:
    client = game_client(Api())
    assert client.follow_refresh_address({"gameApiUrl": TWO, "gameApiWsUrl": None}) is True
    assert client.graphql_endpoint == gql(TWO)
    await client.aclose()


# ---- how long a request waits for a connection ----


async def test_connecting_waits_five_seconds_apart_from_the_requests_timeout() -> None:
    assert DEFAULT_CONNECT_TIMEOUT_S == 5.0
    seen: dict[str, dict[str, float | None]] = {}

    def handle(request: httpx.Request) -> httpx.Response:
        name = json.loads(request.content).get("operationName") or "Rediscover"
        seen[name] = dict(request.extensions["timeout"])
        if name == "Rediscover":
            found = {"applicationApiUrl": TWO}
            return httpx.Response(200, json={"data": {"gameClientBootstrap": found}})
        if name == "RefreshAppToken":
            return httpx.Response(200, json={"data": {"refreshAppToken": refreshed()}})
        return httpx.Response(200, json={"data": {"me": {"userId": "7"}}})

    def build(**options: Any) -> AsyncCrowdyClient:
        seen.clear()
        client = AsyncCrowdyClient(
            http_url=ONE,
            http_client=httpx.AsyncClient(transport=httpx.MockTransport(handle)),
            discovery_url=SHARED,
            app_id=7,
            **options,
        )
        client.set_token(OLD)
        return client

    async def run(client: AsyncCrowdyClient) -> None:
        await client.users.me()
        await client.portal.refresh()
        await client.rediscover_endpoint("7")
        await client.aclose()

    # Left alone: 5 seconds to connect, and each request's own wait for the rest.
    client = build()
    assert client.graphql.connect_timeout == 5.0
    await run(client)
    assert (seen["Me"]["connect"], seen["Me"]["read"]) == (5.0, 60.0)
    assert (seen["RefreshAppToken"]["connect"], seen["RefreshAppToken"]["read"]) == (5.0, 10.0)
    assert (seen["Rediscover"]["connect"], seen["Rediscover"]["read"]) == (5.0, 10.0)

    # Never longer than the request's timeout: the shorter of the two is used.
    await run(build(timeout=3.0))
    assert {name: waits["connect"] for name, waits in seen.items()} == {
        "Me": 3.0,
        "RefreshAppToken": 3.0,
        "Rediscover": 3.0,
    }
    await run(build(connect_timeout=1.5))
    assert {waits["connect"] for waits in seen.values()} == {1.5}
    assert seen["Me"]["read"] == 60.0

    # 0 sets none of its own: connecting waits as long as the request may.
    await run(build(connect_timeout=0))
    assert (seen["Me"]["connect"], seen["RefreshAppToken"]["connect"]) == (60.0, 10.0)
    assert seen["Rediscover"]["connect"] == 10.0


async def test_an_address_where_nothing_answers_counts_as_no_answer_in_seconds() -> None:
    api = Api()
    api.bootstrap = TWO

    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.host == "ck-1.example.test":
            raise httpx.ConnectTimeout("nothing accepted the connection", request=request)
        return api.handle(request)

    client = AsyncCrowdyClient(
        http_url=ONE,
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handle)),
        discovery_url=SHARED,
        app_id=7,
    )
    for _ in range(3):
        with pytest.raises(CrowdyTimeoutError) as timed_out:
            await client.users.me()
        # It says how long connecting waited, where a slow request says 60 seconds.
        assert timed_out.value.timeout_ms == 5_000
        assert got_no_answer(timed_out.value)
    # Three of them are the request path's count, and the client has moved.
    assert client.graphql_endpoint == gql(TWO)
    await client.aclose()


# ---- TLS ----


def test_nothing_in_the_sdk_turns_certificate_verification_off() -> None:
    # The clients the SDK builds for itself verify the server's certificate and its name.
    for http in (
        AsyncCrowdyClient(http_url=ONE).graphql._http,
        CrowdyClient(http_url=ONE).graphql._http,
    ):
        pool = getattr(getattr(http, "_transport", None), "_pool", None)
        context = getattr(pool, "_ssl_context", None)
        if context is not None:  # where this httpx keeps it
            assert context.verify_mode == ssl.CERT_REQUIRED
            assert context.check_hostname is True
    # And no source line asks for less, for HTTP or for a WebSocket.
    source = Path(crowdypy.__file__).parent
    asked = [
        f"{path.relative_to(source)}:{number}"
        for path in source.rglob("*.py")
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if re.search(r"verify\s*=|CERT_NONE|check_hostname|_create_unverified_context", line)
    ]
    assert asked == []


# ---- the blocking client ----


def test_the_blocking_client_follows_a_refresh_and_falls_back_to_the_shared_origin() -> None:
    api = Api()
    api.refresh = lambda request: refreshed(TWO)
    client = CrowdyClient(
        http_url=ONE,
        http_client=httpx.Client(transport=httpx.MockTransport(api.handle)),
        discovery_url=SHARED,
        app_id="7",
    )
    client.set_token(OLD)
    assert client.portal.refresh().token == NEW
    assert client.graphql_endpoint == gql(TWO)
    assert api.timeouts[0] == ("RefreshAppToken", 10.0)

    api.down = {"ck-2.example.test"}
    api.bootstrap = TWO
    for _ in range(3):
        with pytest.raises(CrowdyNetworkError):
            client.users.me()
    assert client.graphql_endpoint == gql(SHARED)
    result = client.rediscover_away_from("7")
    # One class in both clients.
    assert result == RediscoverResult(
        moved=False, endpoint=gql(SHARED), on_shared_origin=True, nowhere_else=True
    )
    client.close()


def test_the_new_names_are_package_names() -> None:
    for name in ("RediscoverResult", "UnreachableAddresses", "UnreachableEndpoint"):
        assert name in crowdypy.__all__, name
    assert crowdypy.RediscoverResult is RediscoverResult
    assert crowdypy.UnreachableEndpoint is UnreachableEndpoint
