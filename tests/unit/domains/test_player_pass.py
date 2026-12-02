"""The player pass on the Application API (CrowdyJS 18.43.0, Application API v2.96.0): the pass
beside every app token, the ``playerPass`` query for a token in hand, and the app's choice of
whether a call for a player needs one. The hub connection's side (``vouch``) is in
``test_exec_gateway.py``.

A pass is a credential: no repr and no message shows it.
"""

from __future__ import annotations

from typing import Any

import httpx
import pytest

import crowdypy
from conftest import MockApi
from crowdypy.auth_state import AuthState
from crowdypy.domains.exec import ExecAPI, ExecCallAsPolicy
from crowdypy.domains.portal import (
    INLINE_OPERATIONS,
    PLAYER_PASS,
    AppTokenResponse,
    PlayerPass,
    PortalAPI,
)
from crowdypy.errors import (
    APP_TOKEN_REQUIRED_CODE,
    CrowdyGraphQLError,
    app_token_required_of,
    org_token_required_of,
)
from crowdypy.graphql import AsyncGraphQLClient
from crowdypy.sync import CrowdyClient

PASS = "aGVhZGVy.Y2xhaW1z.c2lnbmF0dXJl-the-pass"
APP_TOKEN = "a" * 64
MINTED: dict[str, Any] = {
    "token": "t" * 64,
    "gameTokenId": "9",
    "userId": "42",
    "appId": "7",
    "expiresAt": "2026-12-02T08:30:00.000Z",
    "playerPass": PASS,
}


def refusal(**extensions: Any) -> dict[str, Any]:
    return {"errors": [{"message": "refused", "extensions": extensions}]}


# ---- the pass beside every app token ----


async def test_every_app_token_answer_selects_the_players_pass(
    api: MockApi, graphql: AsyncGraphQLClient, session: AuthState
) -> None:
    api.reply_with_root(MINTED)
    portal = PortalAPI(graphql, session)
    answers = [
        await portal.mint_app_token(7),
        await portal.exchange_code("code", "verifier"),
        await portal.refresh(),
        await portal.refresh({"ip4": "203.0.113.5", "clientPort": 4000}),
        await portal.exchange_managed_player_assertion(7, "assertion"),
        await portal.sign_in_with_minecraft(
            app_id=7,
            username="steve",
            server_id="s" * 40,
            birth_date="2000-01",
            country="US",
            accepted_documents=[],
        ),
    ]
    assert [answer.player_pass for answer in answers] == [PASS] * 6
    # As CrowdyJS 18.43.0's documents select it: between launchUrl and the runtime gate.
    for sent in api.sent:
        assert " launchUrl playerPass runtimeGate { status reason }" in sent.query


async def test_a_pass_is_none_where_hubs_are_not_set_up_and_for_an_answer_without_it(
    api: MockApi, graphql: AsyncGraphQLClient, session: AuthState
) -> None:
    api.reply_with_root({**MINTED, "playerPass": None})
    assert (await PortalAPI(graphql, session).mint_app_token(7)).player_pass is None
    # An answer an organization's server handed over, made before the pass existed.
    adopted = PortalAPI(graphql, session).adopt_app_token(
        {key: value for key, value in MINTED.items() if key != "playerPass"}
    )
    assert adopted.player_pass is None
    assert PortalAPI(graphql, session).adopt_app_token(MINTED).player_pass == PASS


def test_no_repr_shows_a_pass() -> None:
    answer = AppTokenResponse(
        token="t" * 64, game_token_id="9", app_id="7", expires_at="2026-12-02", player_pass=PASS
    )
    held = PlayerPass(pass_=PASS, expires_at="2026-12-02T08:30:00.000Z")
    for value in (answer, held):
        for text in (repr(value), str(value), f"{value}", f"{[value]}"):
            assert PASS not in text
    assert repr(held) == "PlayerPass(expires_at='2026-12-02T08:30:00.000Z', pass_=<redacted>)"
    assert "token=<redacted>" in repr(answer)
    assert held.pass_ == PASS  # the value is there for whoever asks for it


# ---- portal.player_pass() ----


async def test_player_pass_answers_the_pass_and_its_expiry_for_the_token_the_client_holds(
    api: MockApi, graphql: AsyncGraphQLClient, session: AuthState
) -> None:
    session.set_token(APP_TOKEN)
    api.reply_with_root({"pass": PASS, "expiresAt": "2026-12-02T08:30:00.000Z"})
    held = await PortalAPI(graphql, session).player_pass()
    assert held == PlayerPass(pass_=PASS, expires_at="2026-12-02T08:30:00.000Z")
    assert api.last.operation_name == "PlayerPass"
    assert api.last.query == "query PlayerPass { playerPass { pass expiresAt } }"
    assert api.last.variables == {}
    assert api.last.headers["authorization"] == f"Bearer {APP_TOKEN}"
    # Read-only: it stores nothing on the client.
    assert session.get_token() == APP_TOKEN
    assert PLAYER_PASS in INLINE_OPERATIONS


@pytest.mark.parametrize("token", ["session-token-of-a-person", "cko_" + "o" * 60, None])
async def test_player_pass_sends_whatever_token_the_client_holds(
    api: MockApi, graphql: AsyncGraphQLClient, session: AuthState, token: str | None
) -> None:
    # The SDK does not guess the kind of a token: the Application API refuses another kind.
    session.set_token(token)
    code = (
        "ORG_TOKEN_NOT_ALLOWED" if token and token.startswith("cko_") else APP_TOKEN_REQUIRED_CODE
    )
    api.responder = lambda sent: refusal(code=code)
    with pytest.raises(CrowdyGraphQLError) as refused:
        await PortalAPI(graphql, session).player_pass()
    assert len(api.sent) == 1
    if token is None:
        assert "authorization" not in api.last.headers
    else:
        assert api.last.headers["authorization"] == f"Bearer {token}"
    assert refused.value.code == code


async def test_app_token_required_is_read_as_the_other_codes_are(
    api: MockApi, graphql: AsyncGraphQLClient, session: AuthState
) -> None:
    session.set_token("session-token-of-a-person")
    api.responder = lambda sent: refusal(code="APP_TOKEN_REQUIRED")
    with pytest.raises(CrowdyGraphQLError) as refused:
        await PortalAPI(graphql, session).player_pass()
    assert APP_TOKEN_REQUIRED_CODE == "APP_TOKEN_REQUIRED"
    assert refused.value.code == APP_TOKEN_REQUIRED_CODE
    assert app_token_required_of(refused.value)
    assert not org_token_required_of(refused.value)
    # A raw error entry is read as a raised error is, and anything else is no refusal.
    assert app_token_required_of({"extensions": {"code": "APP_TOKEN_REQUIRED"}})
    assert not app_token_required_of({"extensions": {"code": "ORG_TOKEN_NOT_ALLOWED"}})
    assert not app_token_required_of(RuntimeError("boom"))
    assert not app_token_required_of(None)
    assert crowdypy.app_token_required_of is app_token_required_of
    assert crowdypy.APP_TOKEN_REQUIRED_CODE == "APP_TOKEN_REQUIRED"


async def test_a_pass_the_api_answered_is_in_no_error_message(
    api: MockApi, graphql: AsyncGraphQLClient, session: AuthState
) -> None:
    # An answer that is not the shape of a pass: the error names the type and no value.
    api.reply_with_root({"pass": PASS})
    with pytest.raises(Exception) as broken:
        await PortalAPI(graphql, session).player_pass()
    assert PASS not in str(broken.value)
    assert PASS not in repr(broken.value)


# ---- the app's choice ----


async def test_call_as_policy_reads_the_apps_choice(
    api: MockApi, graphql: AsyncGraphQLClient
) -> None:
    api.reply_with_root({"appId": "7", "requiresPass": True})
    policy = await ExecAPI(graphql).call_as_policy(7)
    assert policy == ExecCallAsPolicy(app_id="7", requires_pass=True)
    assert api.last.operation_name == "ExecCallAsPolicy"
    assert "execCallAsPolicy(appId: $appId)" in api.last.query
    assert api.last.variables == {"appId": "7"}
    # False for an app that has not chosen, and for one with no hubs deployed.
    api.reply_with_root({"appId": "9007199254740993", "requiresPass": False})
    assert not (await ExecAPI(graphql).call_as_policy("9007199254740993")).requires_pass
    assert api.last.variables == {"appId": "9007199254740993"}


async def test_set_call_as_policy_sends_the_choice_and_answers_what_stands(
    api: MockApi, graphql: AsyncGraphQLClient
) -> None:
    exec_api = ExecAPI(graphql)
    api.reply_with_root({"appId": "7", "requiresPass": True})
    assert await exec_api.set_call_as_policy(7, True) == ExecCallAsPolicy(
        app_id="7", requires_pass=True
    )
    assert api.last.operation_name == "SetExecCallAsPolicy"
    assert "setExecCallAsPolicy(input: $input)" in api.last.query
    assert api.last.variables == {"input": {"appId": "7", "requiresPass": True}}
    api.reply_with_root({"appId": "7", "requiresPass": False})
    assert not (await exec_api.set_call_as_policy("7", False)).requires_pass
    assert api.last.variables == {"input": {"appId": "7", "requiresPass": False}}


@pytest.mark.parametrize("value", [1, 0, "true", "false", None, [True]])
async def test_set_call_as_policy_takes_a_bool_and_nothing_that_only_reads_as_one(
    api: MockApi, graphql: AsyncGraphQLClient, value: Any
) -> None:
    with pytest.raises(TypeError, match="True or False"):
        await ExecAPI(graphql).set_call_as_policy(7, value)
    assert api.sent == []


@pytest.mark.parametrize("code", ["NOT_FOUND", "FEATURE_DISABLED", "FORBIDDEN"])
async def test_a_refused_choice_keeps_the_apis_code(
    api: MockApi, graphql: AsyncGraphQLClient, code: str
) -> None:
    api.responder = lambda sent: refusal(code=code)
    with pytest.raises(CrowdyGraphQLError) as refused:
        await ExecAPI(graphql).set_call_as_policy(7, True)
    assert refused.value.code == code
    with pytest.raises(CrowdyGraphQLError):
        await ExecAPI(graphql).call_as_policy(7)


# ---- the blocking client, and the package's names ----


def test_the_blocking_client_makes_the_same_calls(api: MockApi) -> None:
    client = CrowdyClient(
        http_url="https://ck.example.test",
        http_client=httpx.Client(transport=httpx.MockTransport(api.handler)),
    )
    client.set_token(APP_TOKEN)
    api.reply_with_root({"pass": PASS, "expiresAt": "2026-12-02T08:30:00.000Z"})
    held = client.portal.player_pass()
    # One class in both clients.
    assert isinstance(held, PlayerPass)
    assert held.pass_ == PASS
    assert api.last.headers["authorization"] == f"Bearer {APP_TOKEN}"
    assert PASS not in repr(held)

    api.reply_with_root(MINTED)
    assert client.portal.mint_app_token(7).player_pass == PASS
    assert " playerPass " in api.last.query

    api.reply_with_root({"appId": "7", "requiresPass": True})
    assert client.exec.set_call_as_policy(7, True).requires_pass is True
    assert client.exec.call_as_policy(7) == client.exec.set_call_as_policy(7, True)
    client.close()


def test_the_new_names_are_package_names() -> None:
    for name in (
        "PlayerPass",
        "ExecCallAsPolicy",
        "ExecVouchReply",
        "EXEC_PASS_REQUIRED",
        "EXEC_PASS_INVALID",
        "EXEC_PASS_MAX_BYTES",
        "APP_TOKEN_REQUIRED_CODE",
        "app_token_required_of",
    ):
        assert name in crowdypy.__all__, name
    assert crowdypy.PlayerPass is PlayerPass
    assert (crowdypy.EXEC_PASS_REQUIRED, crowdypy.EXEC_PASS_INVALID) == (
        "PASS_REQUIRED",
        "PASS_INVALID",
    )
    assert crowdypy.EXEC_PASS_MAX_BYTES == 2048
