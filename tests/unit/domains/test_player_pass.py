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
from crowdypy.domains.auth import AuthResponse, AuthUser
from crowdypy.domains.exec import ExecAPI, ExecCallAsPolicy, ExecEndpoint
from crowdypy.domains.fleet_sessions import FleetServer, FleetSessionAnswer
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
from crowdypy.exec_gateway import EXEC_PASS_MAX_BYTES, ExecVouch, encode_exec_frame
from crowdypy.fleet import FleetPlayerToken
from crowdypy.graphql import AsyncGraphQLClient
from crowdypy.replication import TokenMaterial
from crowdypy.sync import CrowdyClient
from crowdypy.utils import PASS_MAX_BYTES, pass_or_absent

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


# ---- a pass is a string of 1 to 2,048 bytes, or there is none (CrowdyCPP 0.97.1) ----

NOT_A_PASS = [
    None,
    "",
    "p" * 2049,
    "é" * 1025,  # 2,050 bytes of UTF-8 in 1,025 characters
    7,
    True,
    ["a.b.c"],
    {"pass": "a.b.c"},
    b"a.b.c",
]
#: The ones an answer can carry: JSON has no bytes.
IN_JSON = [value for value in NOT_A_PASS if not isinstance(value, bytes)]


@pytest.mark.parametrize("value", NOT_A_PASS, ids=lambda v: type(v).__name__ + str(len(str(v))))
def test_what_is_not_a_pass_is_read_as_none(value: Any) -> None:
    assert pass_or_absent(value) is None


@pytest.mark.parametrize("value", ["p", PASS, "p" * 2048, "é" * 1024, "\U0001f600" * 512])
def test_a_string_of_1_to_2048_bytes_is_a_pass(value: str) -> None:
    assert PASS_MAX_BYTES == 2048
    assert len(value.encode()) <= PASS_MAX_BYTES
    assert pass_or_absent(value) == value


@pytest.mark.parametrize("value", IN_JSON, ids=lambda v: type(v).__name__ + str(len(str(v))))
async def test_a_token_answer_whose_pass_is_no_pass_still_signs_in_and_has_none(
    api: MockApi, graphql: AsyncGraphQLClient, session: AuthState, value: Any
) -> None:
    api.reply_with_root({**MINTED, "playerPass": value})
    portal = PortalAPI(graphql, session)
    for answer in (
        await portal.mint_app_token(7),
        await portal.exchange_code("code", "verifier"),
        await portal.refresh(),
        await portal.exchange_managed_player_assertion(7, "assertion"),
        portal.adopt_app_token({**MINTED, "playerPass": value}),
    ):
        # The sign-in it came with is not failed by it, and there is no pass to show.
        assert answer.token == MINTED["token"]
        assert answer.player_pass is None


def test_an_answer_built_by_hand_keeps_the_same_rule() -> None:
    def answer(player_pass: Any) -> AppTokenResponse:
        return AppTokenResponse(
            token="t" * 64, game_token_id="9", app_id="7", expires_at="x", player_pass=player_pass
        )

    assert answer(PASS).player_pass == PASS
    assert answer("p" * 2048).player_pass == "p" * 2048
    for value in ("", "p" * 2049, "é" * 1025):
        assert answer(value).player_pass is None
        assert PlayerPass(pass_=value, expires_at="x").pass_ is None
    assert PlayerPass(pass_=None, expires_at="x").pass_ is None
    # With no pass there is nothing to redact, and the repr says so.
    assert repr(PlayerPass(pass_="", expires_at="x")) == "PlayerPass(expires_at='x', pass_=None)"


@pytest.mark.parametrize("value", IN_JSON, ids=lambda v: type(v).__name__ + str(len(str(v))))
async def test_player_pass_answers_none_for_a_pass_no_hub_server_reads(
    api: MockApi, graphql: AsyncGraphQLClient, session: AuthState, value: Any
) -> None:
    api.reply_with_root({"pass": value, "expiresAt": "2026-12-02T08:30:00.000Z"})
    held = await PortalAPI(graphql, session).player_pass()
    assert held.pass_ is None
    assert held.expires_at == "2026-12-02T08:30:00.000Z"
    # And a vouch with it sends nothing: the connection refuses what is no pass.
    with pytest.raises(ValueError, match="not empty"):
        encode_exec_frame(ExecVouch(1, 42, held.pass_))  # type: ignore[arg-type]


def test_what_a_token_answer_calls_a_pass_is_what_vouch_takes() -> None:
    # One bound for both: a pass an answer keeps is a pass a vouch frame carries.
    assert EXEC_PASS_MAX_BYTES == PASS_MAX_BYTES
    for value in ("p", "p" * 2048, "é" * 1024):
        kept = pass_or_absent(value)
        assert kept is not None
        assert encode_exec_frame(ExecVouch(1, 42, kept))[0] == 0x06


# ---- rich asks a struct for its fields, whatever its repr says ----


def test_a_pretty_printer_is_shown_no_token_and_no_pass() -> None:
    # msgspec answers rich's protocol (pretty printing, a log handler, a traceback with
    # locals) with every field as it is, so each struct that holds a credential answers it
    # for itself.
    secret = "S3CR3T-" + "x" * 57
    server = FleetServer(ip4="203.0.113.9", client_port=9000)
    holders = [
        AppTokenResponse(
            token=secret, game_token_id="9", app_id="7", expires_at="x", player_pass=secret
        ),
        PlayerPass(pass_=secret, expires_at="x"),
        AuthResponse(token=secret, game_token_id="9", user=AuthUser(user_id="42")),
        FleetSessionAnswer(token=secret, game_token_id="9", app_id="7", server=server),
        ExecEndpoint(gateway_url="wss://exec-1.example.test", token=secret, host="exec-1"),
    ]
    for holder in holders:
        shown = dict(holder.__rich_repr__())
        assert set(shown) == set(holder.__struct_fields__), "every field is still named"
        assert secret not in f"{shown!r}", type(holder).__name__
        assert secret not in repr(holder)
        assert "<redacted>" in shown.values()
    # A dataclass and a named tuple are shown by their own repr, which redacts.
    for value in (
        ExecVouch(1, 42, secret),
        FleetPlayerToken(secret, 9),
        TokenMaterial(secret, 9),
    ):
        assert secret not in repr(value), type(value).__name__
        assert "<redacted>" in repr(value)
        assert type(value).__repr__.__module__.startswith("crowdypy"), "a repr of its own"
    # What is no credential is shown as it is, and a pass that is absent is shown absent.
    assert dict(holders[0].__rich_repr__())["app_id"] == "7"
    assert dict(PlayerPass(pass_=None, expires_at="x").__rich_repr__()) == {
        "pass_": None,
        "expires_at": "x",
    }
