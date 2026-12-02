"""A server may move this client only where its token stays safe, because the token follows.

A WRONG_DATACENTER refusal, a re-discovery answer, the fall back to the shared origin and a
refresh's answer all name the endpoint to move to, and every one of them moves the client
through one function that asks ``crowdypy.estate.why_not_follow``. One compromised instance
must not be able to walk clients, and their bearer tokens, onto an origin outside the
platform's estate, onto another IP address, or from ``https`` onto ``http``.
"""

from __future__ import annotations

import json
import logging
from typing import Any

import httpx
import pytest

from crowdypy.client import AsyncCrowdyClient
from crowdypy.datacenter_redirect import DatacenterMove
from crowdypy.errors import CrowdyGraphQLError
from crowdypy.rediscover import Endpoint, create_bootstrap_rediscover
from crowdypy.sync import CrowdyClient

ORIGIN = "https://ck.example.test"


def wrong_datacenter(http_url: str, ws_url: str | None = None) -> dict[str, Any]:
    extensions = {"code": "WRONG_DATACENTER", "gameApiUrl": http_url, "appDatacenter": "va"}
    if ws_url:
        extensions["gameApiWsUrl"] = ws_url
    return {"errors": [{"message": "wrong datacenter", "extensions": extensions}]}


def client_answering(first: dict[str, Any]) -> tuple[AsyncCrowdyClient, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        body = first if len(seen) == 1 else {"data": {"me": {"userId": "1"}}}
        return httpx.Response(200, json=body)

    client = AsyncCrowdyClient(
        http_url=ORIGIN, http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler))
    )
    client.set_token("session-token")
    return client, seen


async def test_a_move_inside_the_estate_is_followed_with_one_retry() -> None:
    client, seen = client_answering(
        wrong_datacenter("https://ck-va.example.test", "wss://ck-va.example.test")
    )
    assert await client.users.me() == {"userId": "1"}
    assert [r.url.host for r in seen] == ["ck.example.test", "ck-va.example.test"]
    assert client.graphql_endpoint == "https://ck-va.example.test/graphql"
    assert client.ws_endpoint == "wss://ck-va.example.test/graphql"


@pytest.mark.parametrize(
    ("http_url", "ws_url"),
    [
        ("https://ck.attacker.example", None),
        ("https://example.test.attacker.example", None),
        ("https://attacker.example@ck.example.test.attacker.example", None),
        ("https://ck-va.example.test", "wss://ck.attacker.example"),
    ],
)
async def test_a_move_outside_the_estate_is_refused(http_url: str, ws_url: str | None) -> None:
    client, seen = client_answering(wrong_datacenter(http_url, ws_url))
    with pytest.raises(CrowdyGraphQLError) as caught:
        await client.users.me()
    assert caught.value.code == "WRONG_DATACENTER"
    assert len(seen) == 1, "no retry, so the token was not sent anywhere else"
    assert client.graphql_endpoint == f"{ORIGIN}/graphql"


async def test_rediscovery_moves_only_within_the_estate() -> None:
    answers = iter(
        [
            Endpoint("https://ck.attacker.example", None),
            Endpoint("https://ck-ap.example.test", "wss://ck.attacker.example"),
            Endpoint("https://ck-ap.example.test", "wss://ck-ap.example.test"),
        ]
    )

    async def rediscover(app_id: str | None) -> Endpoint | None:
        return next(answers)

    client = AsyncCrowdyClient(http_url=ORIGIN, rediscover=rediscover)
    assert await client.rediscover_endpoint("42") is False
    assert await client.rediscover_endpoint("42") is False
    assert client.graphql_endpoint == f"{ORIGIN}/graphql"
    assert await client.rediscover_endpoint("42") is True
    assert client.graphql_endpoint == "https://ck-ap.example.test/graphql"
    assert client.ws_endpoint == "wss://ck-ap.example.test/graphql"
    await client.aclose()


# ---- the scheme rule and the IP rule, on every path that follows a server-named address ----

SECURE = "https://ck-1.example.test"
PLAIN = "http://ck-2.example.test"
TOKEN = "t" * 64


def refreshed(url: str | None, ws_url: str | None = None) -> dict[str, Any]:
    return {
        "token": "n" * 64,
        "gameTokenId": "43",
        "appId": "7",
        "expiresAt": "2099-01-01T00:00:00Z",
        "applicationApiUrl": url,
        "applicationApiWsUrl": ws_url,
    }


def estate_client(
    origin: str, sent: list[httpx.Request], answers: dict[str, Any], **options: Any
) -> AsyncCrowdyClient:
    """A game client at ``origin`` whose API answers each operation from ``answers``."""

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        body = json.loads(request.content)
        name = body.get("operationName") or "Rediscover"
        answer = answers.get(name, {"data": {"me": {"userId": "1"}}})
        if isinstance(answer, list):
            answer = answer.pop(0) if len(answer) > 1 else answer[0]
        return httpx.Response(200, json=answer)

    client = AsyncCrowdyClient(
        http_url=origin,
        ws_url=origin.replace("http", "ws", 1),
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
        app_id=7,
        **options,
    )
    client.set_token(TOKEN)
    return client


def hosts(sent: list[httpx.Request]) -> list[str]:
    return [f"{request.url.scheme}://{request.url.netloc.decode()}" for request in sent]


@pytest.mark.parametrize(
    ("origin", "named", "followed"),
    [
        (SECURE, PLAIN, False),  # https to http: the token would travel in the clear
        (SECURE, "ws://ck-2.example.test", False),
        (SECURE, "https://ck-2.example.test", True),
        ("http://ck-1.example.test", PLAIN, True),  # http to http: local development
        ("http://localhost:3000", "http://localhost:3001", True),
        ("http://ck-1.example.test", "https://ck-2.example.test", True),
        ("https://1.2.3.4", "https://5.6.3.4", False),  # two addresses are two machines
        ("http://127.0.0.1:3000", "http://127.0.0.1:3001", True),  # the same address
        ("http://203.0.113.1:3000", "http://192.168.113.1:3000", False),
    ],
)
async def test_every_path_asks_the_one_rule(origin: str, named: str, followed: bool) -> None:
    where = f"{origin}/graphql"
    target = f"{named.replace('ws://', 'http://')}/graphql" if followed else where

    # A refresh's answer.
    sent: list[httpx.Request] = []
    client = estate_client(
        origin, sent, {"RefreshAppToken": {"data": {"refreshAppToken": refreshed(named)}}}
    )
    await client.portal.refresh()
    assert client.graphql_endpoint == target
    await client.users.me()
    assert hosts(sent)[-1] == target.removesuffix("/graphql"), "where the new token went"
    await client.aclose()

    # A WRONG_DATACENTER refusal.
    sent = []
    client = estate_client(origin, sent, {"Me": [wrong_datacenter(named), {"data": {"me": {}}}]})
    if followed:
        await client.users.me()
        assert len(sent) == 2
    else:
        with pytest.raises(CrowdyGraphQLError):
            await client.users.me()
        assert len(sent) == 1, "no retry, so the token was sent nowhere else"
    assert client.graphql_endpoint == target
    assert client.move_to_datacenter(DatacenterMove(game_api_url=named)) is False
    await client.aclose()

    # A re-discovery's answer.
    async def rediscover(app_id: str | None) -> Endpoint | None:
        return Endpoint(named, None)

    sent = []
    client = estate_client(origin, sent, {}, rediscover=rediscover)
    assert await client.rediscover_endpoint("7") is followed
    assert client.graphql_endpoint == target
    result = await client.rediscover_away_from("7", ["ck-9.example.test"])
    assert result.endpoint == target
    assert result.moved is False
    assert result.nowhere_else is True
    await client.aclose()

    # The fall back to the shared origin: the answer names the address in use, and the
    # shared origin is the address this case names.
    sent = []
    bootstrap = {"data": {"gameClientBootstrap": {"applicationApiUrl": origin}}}
    client = estate_client(origin, sent, {"Rediscover": bootstrap}, discovery_url=named)
    result = await client.rediscover_away_from("7")
    assert result.moved is followed
    assert result.on_shared_origin is followed
    assert result.nowhere_else is not followed
    assert client.graphql_endpoint == target
    await client.aclose()


async def test_a_client_on_wss_keeps_its_websocket_endpoint_on_wss() -> None:
    sent: list[httpx.Request] = []
    answer = refreshed("https://ck-2.example.test", "ws://ck-2.example.test")
    client = estate_client(SECURE, sent, {"RefreshAppToken": {"data": {"refreshAppToken": answer}}})
    await client.portal.refresh()
    # The requests' address is fine and the WebSocket one is not: nothing moves, so that the
    # two stay on one instance.
    assert client.graphql_endpoint == f"{SECURE}/graphql"
    assert client.ws_endpoint == "wss://ck-1.example.test/graphql"
    await client.aclose()


async def test_a_refused_address_is_logged_once(caplog: pytest.LogCaptureFixture) -> None:
    sent: list[httpx.Request] = []
    named = "http://user:secret@ck-2.example.test"
    client = estate_client(
        SECURE, sent, {"RefreshAppToken": {"data": {"refreshAppToken": refreshed(PLAIN)}}}
    )
    with caplog.at_level(logging.WARNING, logger="crowdypy"):
        for _ in range(4):
            await client.portal.refresh()
        assert client.follow_refresh_address({"applicationApiUrl": named}) is False
        assert client.follow_refresh_address({"applicationApiUrl": named}) is False
    said = [r.getMessage() for r in caplog.records if "refused to follow" in r.getMessage()]
    assert len(said) == 2, "once for each address"
    assert "not https or wss" in said[0]
    assert "http://ck-2.example.test/graphql" in said[0]
    assert "secret" not in said[1], "what precedes the @ is left out of the log"
    assert client.graphql_endpoint == f"{SECURE}/graphql"
    await client.aclose()


def test_the_blocking_client_asks_the_same_rule() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"data": {"refreshAppToken": refreshed(PLAIN)}})

    client = CrowdyClient(
        http_url=SECURE, http_client=httpx.Client(transport=httpx.MockTransport(handler))
    )
    client.set_token(TOKEN)
    client.portal.refresh()
    assert client.graphql_endpoint == f"{SECURE}/graphql"
    assert client.follow_refresh_address({"applicationApiUrl": "https://ck-2.example.test"})
    assert client.graphql_endpoint == "https://ck-2.example.test/graphql"
    client.close()


# ---- the re-discovery question carries the bearer, and follows no redirect ----


async def test_the_re_discovery_question_follows_no_redirect() -> None:
    sent: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        if request.url.host == "ck.example.test":
            return httpx.Response(307, headers={"location": "https://ck.attacker.example/graphql"})
        found = {"applicationApiUrl": "https://ck-2.example.test"}
        return httpx.Response(200, json={"data": {"gameClientBootstrap": found}})

    # A caller's HTTP client that follows redirects for its own requests.
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler), follow_redirects=True)
    rediscover = create_bootstrap_rediscover(
        "https://ck.example.test", lambda: TOKEN, app_id="7", http_client=http
    )
    assert await rediscover(None) is None
    assert [request.url.host for request in sent] == ["ck.example.test"]
    assert sent[0].headers["authorization"] == f"Bearer {TOKEN}"

    # The client that asks through the HTTP client it was given does the same.
    client = AsyncCrowdyClient(
        http_url=SECURE, http_client=http, discovery_url="https://ck.example.test", app_id=7
    )
    client.set_token(TOKEN)
    result = await client.rediscover_away_from("7")
    assert (result.moved, result.nowhere_else) == (False, True)
    assert [request.url.host for request in sent] == ["ck.example.test"] * 2
    await client.aclose()
