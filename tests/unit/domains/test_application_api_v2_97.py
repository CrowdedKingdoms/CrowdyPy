"""Application API v2.97.0 and ck-exec 0.28.0 (0.44.0, CrowdyJS 18.44.0): when a game
server's players changed, one request for a player's reads with the player's token, the mark
a reader of stored edits passes on, calls by operation, what the platform holds back, and
which calls an Application API before v2.97.0 refuses from this release on.
"""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import msgspec
import pytest
from graphql import (
    DocumentNode,
    FieldDefinitionNode,
    FieldNode,
    ObjectTypeDefinitionNode,
    OperationDefinitionNode,
    Visitor,
    build_ast_schema,
    build_schema,
    parse,
    print_ast,
    validate,
    visit,
)
from graphql.language import REMOVE

from conftest import MockApi, Sent
from crowdypy import _schema_floor, _server_only
from crowdypy._generated import operations as ops
from crowdypy._operation import Operation
from crowdypy._sync.domains.fleet_sessions import FleetSessionsAPI as SyncFleetSessionsAPI
from crowdypy._sync.domains.voxels import VoxelsAPI as SyncVoxelsAPI
from crowdypy._sync.graphql import GraphQLClient
from crowdypy.auth_state import AuthState
from crowdypy.domains.chunks import ChunksAPI
from crowdypy.domains.exec import (
    EXEC_START_FAILED,
    CrowdyExecError,
    ExecAPI,
    ExecAppStatus,
    ExecHeldBack,
    ExecHeldBackInstance,
    ExecInstance,
)
from crowdypy.domains.fleet_sessions import (
    PLAYER_CHANGES_MAX_USER_IDS,
    FleetPlayerRead,
    FleetSessionsAPI,
    PlayerChange,
    PlayerChanges,
)
from crowdypy.domains.usage import UsageAPI
from crowdypy.domains.voxels import VoxelsAPI
from crowdypy.errors import (
    CrowdyError,
    CrowdyGraphQLError,
    CrowdyHttpError,
    CrowdyPlatformBusy,
    platform_busy_of,
    retry_wait_ms,
)
from crowdypy.fleet import FleetPlayerChangedWhat
from crowdypy.graphql import AsyncGraphQLClient
from crowdypy.wire import FleetPlayerChange

ROOT = Path(__file__).resolve().parents[3]
SCHEMA = build_schema((ROOT / "schema.gql").read_text(encoding="utf-8"))

ORG_TOKEN = "cko_" + "o" * 60
APP_TOKEN = "a" * 64
PLAYER_TOKEN = "p" * 64
ENDPOINT = "https://ck.example.test/graphql"
AS_OF = "2026-12-03T22:00:00.000Z"

Respond = Callable[[Sent], Any]


def stubbed(
    respond: Respond, token: str | None = APP_TOKEN
) -> tuple[AsyncGraphQLClient, list[Sent], AuthState]:
    """A transport whose answers ``respond`` makes: a mapping (HTTP 200) or a whole
    ``httpx.Response``. Returns it with the requests it received and its session."""
    requests: list[Sent] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = msgspec.json.decode(request.content)
        sent = Sent(
            body.get("operationName"), body["query"], body.get("variables") or {}, request.headers
        )
        requests.append(sent)
        answer = respond(sent)
        if isinstance(answer, httpx.Response):
            return answer
        return httpx.Response(200, content=msgspec.json.encode(answer))

    session = AuthState()
    if token:
        session.set_token(token)
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return AsyncGraphQLClient(session, endpoint=ENDPOINT, http_client=http), requests, session


def selected(document: str | DocumentNode, root: str | None = None) -> list[str]:
    """The names selected directly under the first root field of a document's operation (or
    under ``root``)."""
    node = parse(document) if isinstance(document, str) else document
    operation = next(d for d in node.definitions if isinstance(d, OperationDefinitionNode))
    fields = [s for s in operation.selection_set.selections if isinstance(s, FieldNode)]
    field = fields[0] if root is None else next(f for f in fields if f.name.value == root)
    assert field.selection_set is not None
    return [s.name.value for s in field.selection_set.selections if isinstance(s, FieldNode)]


def fields_of(type_name: str) -> list[str]:
    return sorted(SCHEMA.type_map[type_name].fields)  # type: ignore[union-attr]


def refused(code: str, **extensions: Any) -> dict[str, Any]:
    return {"errors": [{"message": "refused", "extensions": {"code": code, **extensions}}]}


# ---- playerChanges ---------------------------------------------------------------------------

CHANGES = {
    "asOf": AS_OF,
    "players": [
        {
            "userId": "77",
            "groupsChangedAt": None,
            "contactsChangedAt": "2026-12-03T21:59:10.120Z",
            "commChangedAt": "2026-12-03T20:00:00.000Z",
            "appStateChangedAt": None,
        },
        {
            "userId": "78",
            "groupsChangedAt": "2026-12-03T21:58:00.000Z",
            "contactsChangedAt": None,
            "commChangedAt": None,
            "appStateChangedAt": "2026-12-03T21:59:59.999Z",
        },
    ],
}


async def test_player_changes_asks_for_the_players_a_server_carries_and_returns_the_times() -> None:
    graphql, requests, _ = stubbed(lambda sent: {"data": {"playerChanges": CHANGES}}, ORG_TOKEN)
    fleet_sessions = FleetSessionsAPI(graphql)

    # A server starts without `since`: the variable is not sent at all.
    first = await fleet_sessions.player_changes(7, [77, "78", 77])
    assert requests[0].operation_name == "PlayerChanges"
    assert requests[0].query == ops.PLAYER_CHANGES.document
    assert requests[0].variables == {"appId": "7", "userIds": ["77", "78", "77"]}
    assert requests[0].headers["authorization"] == f"Bearer {ORG_TOKEN}"
    assert first == PlayerChanges(
        as_of=AS_OF,
        players=[
            PlayerChange(
                user_id="77",
                contacts_changed_at="2026-12-03T21:59:10.120Z",
                comm_changed_at="2026-12-03T20:00:00.000Z",
            ),
            PlayerChange(
                user_id="78",
                groups_changed_at="2026-12-03T21:58:00.000Z",
                app_state_changed_at="2026-12-03T21:59:59.999Z",
            ),
        ],
    )
    # From then on: the last answer's as_of, as it is.
    await fleet_sessions.player_changes("7", (str(i) for i in (77, 78)), since=first.as_of)
    assert requests[1].variables == {"appId": "7", "userIds": ["77", "78"], "since": AS_OF}
    assert len(requests) == 2

    # The document is valid against v2.97.0's schema and selects every time of a player.
    assert validate(SCHEMA, parse(ops.PLAYER_CHANGES.document)) == []
    assert sorted(selected(ops.PLAYER_CHANGES.document)) == fields_of("PlayerChanges")
    players = parse(ops.PLAYER_CHANGES.document).definitions[0]
    assert isinstance(players, OperationDefinitionNode)
    inner = players.selection_set.selections[0]
    assert isinstance(inner, FieldNode)
    assert inner.selection_set is not None
    of_players = next(
        s
        for s in inner.selection_set.selections
        if isinstance(s, FieldNode) and s.name.value == "players"
    )
    assert of_players.selection_set is not None
    assert sorted(
        s.name.value for s in of_players.selection_set.selections if isinstance(s, FieldNode)
    ) == fields_of("PlayerChange")
    # A player with no time to answer is missing, and an empty answer is an empty list.
    empty, _, _ = stubbed(
        lambda sent: {"data": {"playerChanges": {"asOf": AS_OF, "players": []}}}, ORG_TOKEN
    )
    assert (await FleetSessionsAPI(empty).player_changes(7, [77], AS_OF)).players == []


async def test_player_changes_refuses_what_it_can_before_any_request() -> None:
    graphql, requests, _ = stubbed(lambda sent: {"data": {"playerChanges": CHANGES}}, ORG_TOKEN)
    fleet_sessions = FleetSessionsAPI(graphql)
    assert PLAYER_CHANGES_MAX_USER_IDS == 1_000

    # More than 1,000 ids: the message names the count and no id.
    many = [str(900_000_000 + i) for i in range(PLAYER_CHANGES_MAX_USER_IDS + 1)]
    with pytest.raises(ValueError, match="at most 1000 players a call") as too_many:
        await fleet_sessions.player_changes(7, many)
    assert "1001" in str(too_many.value)
    assert not any(user_id in str(too_many.value) for user_id in many)
    # An id that is not a whole number: described, never shown (a token given by mistake).
    for wrong, how in (
        (PLAYER_TOKEN, "a string of 64 characters"),
        (7.5, "a value of type float"),
        (True, "a value of type bool"),
        (None, "a value of type NoneType"),
    ):
        with pytest.raises(ValueError) as not_an_id:
            await fleet_sessions.player_changes(7, [77, wrong])  # type: ignore[list-item]
        assert how in str(not_an_id.value)
        assert PLAYER_TOKEN not in str(not_an_id.value)
    assert requests == []
    # Exactly 1,000 are sent.
    await fleet_sessions.player_changes(7, many[:-1])
    assert len(requests[0].variables["userIds"]) == PLAYER_CHANGES_MAX_USER_IDS


async def test_player_changes_takes_an_org_token_on_a_server_or_an_admins_session_in_a_page(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(_server_only, "_runtime_platform", lambda: "emscripten")
    graphql, requests, session = stubbed(
        lambda sent: {"data": {"playerChanges": CHANGES}}, ORG_TOKEN
    )
    fleet_sessions = FleetSessionsAPI(graphql)
    with pytest.raises(CrowdyError) as in_a_page:
        await fleet_sessions.player_changes(7, [77])
    assert ORG_TOKEN not in str(in_a_page.value)
    assert requests == []
    # An admin's session is what a page holds: the call is made and the API decides.
    session.set_token("an-admins-session-token")
    assert (await fleet_sessions.player_changes(7, [77])).as_of == AS_OF
    assert requests[0].headers["authorization"] == "Bearer an-admins-session-token"


@pytest.mark.parametrize("code", ["FORBIDDEN", "SCOPE_MISSING", "PLATFORM_BUSY"])
async def test_player_changes_passes_a_refusal_through_and_is_not_sent_again(code: str) -> None:
    graphql, requests, _ = stubbed(lambda sent: refused(code, retryAfterMs=900), ORG_TOKEN)
    with pytest.raises(CrowdyGraphQLError) as raised:
        await FleetSessionsAPI(graphql).player_changes(7, [77], AS_OF)
    assert raised.value.code == code
    assert len(requests) == 1


async def test_player_changes_is_refused_with_http_400_by_an_older_api() -> None:
    graphql, requests, _ = stubbed(
        lambda sent: unknown_field_400("playerChanges", "Query"), ORG_TOKEN
    )
    with pytest.raises(CrowdyHttpError) as raised:
        await FleetSessionsAPI(graphql).player_changes(7, [77])
    assert raised.value.status == 400
    assert len(requests) == 1


# ---- one request for a player's reads --------------------------------------------------------

READ = {
    "myTeams": [{"group": {"groupId": "1", "name": "red"}, "roles": [], "permissions": []}],
    "myChannels": None,
    "myContacts": [{"userId": "5"}],
    "myBlocks": [{"userId": "6", "createdAt": AS_OF}],
    "myCommSettings": {"voiceEnabled": True},
    "userAppState": {"userId": "77", "appId": "7", "state": "e30="},
}


def read_answer(sent: Sent) -> dict[str, Any]:
    """What the API answers ``FleetPlayerRead``: only what the ``@include`` switches ask."""
    if sent.operation_name == "PlayerChanges":
        return {"data": {"playerChanges": CHANGES}}
    asked = sent.variables
    data: dict[str, Any] = {}
    if asked["groups"]:
        data |= {"myTeams": READ["myTeams"], "myChannels": READ["myChannels"]}
    if asked["contacts"]:
        data |= {"myContacts": READ["myContacts"], "myBlocks": READ["myBlocks"]}
    if asked["comm"]:
        data["myCommSettings"] = READ["myCommSettings"]
    if asked["appState"]:
        data["userAppState"] = READ["userAppState"]
    return {"data": data}


async def test_read_player_sends_the_reads_as_one_request_with_the_players_token() -> None:
    graphql, requests, session = stubbed(read_answer, ORG_TOKEN)
    fleet_sessions = FleetSessionsAPI(graphql)
    read = await fleet_sessions.read_player(7, PLAYER_TOKEN)
    # ONE request, the player's token on it, and the default selection: no comm.
    assert len(requests) == 1
    assert requests[0].operation_name == "FleetPlayerRead"
    assert requests[0].query == ops.FLEET_PLAYER_READ.document
    assert requests[0].headers["authorization"] == f"Bearer {PLAYER_TOKEN}"
    assert requests[0].variables == {
        "appId": "7",
        "groups": True,
        "contacts": True,
        "comm": False,
        "appState": True,
    }
    assert read == FleetPlayerRead(
        teams=READ["myTeams"],
        channels=[],  # a null list is an empty one
        contacts=READ["myContacts"],
        blocks=READ["myBlocks"],
        comm_settings=None,
        app_state=READ["userAppState"],
    )
    # The client keeps its own bearer, and its next request carries it.
    assert graphql.bearer() == ORG_TOKEN
    assert session.get_token() == ORG_TOKEN
    await fleet_sessions.player_changes(7, [77])
    assert requests[1].headers["authorization"] == f"Bearer {ORG_TOKEN}"
    # The document is valid against the schema, and every read is behind its own switch.
    document = parse(ops.FLEET_PLAYER_READ.document)
    assert validate(SCHEMA, document) == []
    operation = document.definitions[0]
    assert isinstance(operation, OperationDefinitionNode)
    switches = {
        field.name.value: field.directives[0].arguments[0].value.name.value  # type: ignore[attr-defined]
        for field in operation.selection_set.selections
        if isinstance(field, FieldNode)
    }
    assert switches == {
        "myTeams": "groups",
        "myChannels": "groups",
        "myContacts": "contacts",
        "myBlocks": "contacts",
        "myCommSettings": "comm",
        "userAppState": "appState",
    }


async def test_read_player_reads_only_what_it_is_told_to() -> None:
    graphql, requests, _ = stubbed(read_answer, ORG_TOKEN)
    fleet_sessions = FleetSessionsAPI(graphql)

    def asked(index: int) -> tuple[bool, bool, bool, bool]:
        v = requests[index].variables
        return v["groups"], v["contacts"], v["comm"], v["appState"]

    # A notice's `what`, as it is: contacts and comm come together.
    notice = FleetPlayerChangedWhat.of(6)
    read = await fleet_sessions.read_player("7", PLAYER_TOKEN, notice)
    assert asked(0) == (False, True, True, False)
    assert read == FleetPlayerRead(
        contacts=READ["myContacts"], blocks=READ["myBlocks"], comm_settings=READ["myCommSettings"]
    )
    assert (read.teams, read.channels, read.app_state) == (None, None, None)
    # The wire's flags, a number, and a mapping in either spelling.
    await fleet_sessions.read_player(7, PLAYER_TOKEN, FleetPlayerChange.APP_STATE)
    await fleet_sessions.read_player(7, PLAYER_TOKEN, 0x91)  # unknown bits are not read
    await fleet_sessions.read_player(7, PLAYER_TOKEN, {"comm": True, "appState": True})
    await fleet_sessions.read_player(7, PLAYER_TOKEN, {"groups": True, "app_state": True})
    assert [asked(i) for i in range(1, 5)] == [
        (False, False, False, True),
        (True, False, False, False),
        (False, False, True, True),
        (True, False, False, True),
    ]
    # Only `True` is read: a value that merely reads as true selects nothing.
    with pytest.raises(ValueError, match="asked to read nothing"):
        await fleet_sessions.read_player(7, PLAYER_TOKEN, {"groups": 1, "contacts": "yes"})
    for nothing in ({}, 0, 0x90, FleetPlayerChangedWhat.of(0x10), {"comm": False}):
        with pytest.raises(ValueError, match="asked to read nothing"):
            await fleet_sessions.read_player(7, PLAYER_TOKEN, nothing)
    with pytest.raises(TypeError):
        await fleet_sessions.read_player(7, PLAYER_TOKEN, True)
    assert len(requests) == 5
    # App state that was asked for and is not there is None, as what was not asked for.
    none, _, _ = stubbed(lambda sent: {"data": {"userAppState": None}}, ORG_TOKEN)
    read = await FleetSessionsAPI(none).read_player(7, PLAYER_TOKEN, {"app_state": True})
    assert read == FleetPlayerRead()


async def test_read_player_refuses_a_token_that_is_not_one_and_never_shows_the_value() -> None:
    graphql, requests, _ = stubbed(read_answer, ORG_TOKEN)
    fleet_sessions = FleetSessionsAPI(graphql)
    for wrong, how in (
        ("", "an empty string"),
        (None, "None"),
        (12345678901234567890, "a value of type int"),
        ({"token": PLAYER_TOKEN}, "a value of type dict"),
        (PLAYER_TOKEN.encode(), "a value of type bytes"),
    ):
        with pytest.raises(ValueError) as raised:
            await fleet_sessions.read_player(7, wrong)  # type: ignore[arg-type]
        assert str(raised.value).endswith(f"was given {how}")
        assert PLAYER_TOKEN not in str(raised.value)
        assert "12345678901234567890" not in str(raised.value)
    assert requests == []


async def test_read_player_passes_the_single_reads_refusals_through() -> None:
    graphql, requests, _ = stubbed(lambda sent: refused("UNAUTHENTICATED"), ORG_TOKEN)
    with pytest.raises(CrowdyGraphQLError) as raised:
        await FleetSessionsAPI(graphql).read_player(7, PLAYER_TOKEN)
    assert raised.value.code == "UNAUTHENTICATED"
    assert PLAYER_TOKEN not in str(raised.value)
    assert len(requests) == 1


async def test_a_requests_own_bearer_replaces_the_clients_for_that_request_alone() -> None:
    graphql, requests, session = stubbed(lambda sent: {"data": {"__typename": "Query"}})
    await graphql.query("{ __typename }")
    await graphql.query("{ __typename }", bearer=PLAYER_TOKEN)
    await graphql.query("{ __typename }")
    await graphql.request(ops.FLEET_PLAYER_READ, {"appId": "7"}, bearer="q" * 64)
    await graphql.query("{ __typename }")
    assert [sent.headers["authorization"] for sent in requests] == [
        f"Bearer {APP_TOKEN}",
        f"Bearer {PLAYER_TOKEN}",
        f"Bearer {APP_TOKEN}",
        f"Bearer {'q' * 64}",
        f"Bearer {APP_TOKEN}",
    ]
    # Nothing of the client kept it: not the transport, not the session.
    assert graphql.bearer() == APP_TOKEN
    assert session.get_token() == APP_TOKEN
    held = repr(vars(graphql)) + repr(vars(session))
    assert PLAYER_TOKEN not in held
    assert "q" * 64 not in held
    # A client with no token of its own sends the request's, and then none again.
    anonymous, sent_by_anonymous, _ = stubbed(lambda sent: {"data": {}}, token=None)
    await anonymous.query("{ __typename }", bearer=PLAYER_TOKEN)
    await anonymous.query("{ __typename }")
    assert sent_by_anonymous[0].headers["authorization"] == f"Bearer {PLAYER_TOKEN}"
    assert "authorization" not in sent_by_anonymous[1].headers
    # What is not a token is refused before any request, and not shown.
    for wrong in ("", 5, b"token"):
        with pytest.raises(ValueError) as raised:
            await graphql.query("{ __typename }", bearer=wrong)  # type: ignore[arg-type]
        assert "token" in str(raised.value)
    assert len(requests) == 5


async def test_a_requests_own_bearer_goes_with_its_one_move_and_no_further() -> None:
    # The one retry after WRONG_DATACENTER is the same request: it carries the same bearer.
    moved: list[str] = []

    def respond(sent: Sent) -> Any:
        if not moved:
            moved.append("asked")
            return {
                "errors": [
                    {
                        "message": "wrong datacenter",
                        "extensions": {
                            "code": "WRONG_DATACENTER",
                            "appDatacenter": "va",
                            "applicationApiUrl": "https://ck-va.example.test",
                        },
                    }
                ]
            }
        return {"data": {"__typename": "Query"}}

    graphql, requests, _ = stubbed(respond)

    def move(order: Any) -> bool:
        graphql.set_endpoint("https://ck-va.example.test/graphql")
        return True

    graphql.set_wrong_datacenter_handler(move)
    await graphql.query("{ __typename }", bearer=PLAYER_TOKEN)
    await graphql.query("{ __typename }")
    assert [sent.headers["authorization"] for sent in requests] == [
        f"Bearer {PLAYER_TOKEN}",
        f"Bearer {PLAYER_TOKEN}",
        f"Bearer {APP_TOKEN}",
    ]


def test_the_blocking_client_reads_a_player_the_same_way() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        body = json.loads(request.content)
        return httpx.Response(
            200, json={"data": {"myContacts": [], "myBlocks": []}} if body else {}
        )

    session = AuthState()
    session.set_token(ORG_TOKEN)
    graphql = GraphQLClient(
        session, endpoint=ENDPOINT, http_client=httpx.Client(transport=httpx.MockTransport(handler))
    )
    read = SyncFleetSessionsAPI(graphql).read_player(7, PLAYER_TOKEN, {"contacts": True})
    assert (read.contacts, read.blocks, read.teams) == ([], [], None)
    assert requests[0].headers["authorization"] == f"Bearer {PLAYER_TOKEN}"
    assert graphql.bearer() == ORG_TOKEN
    graphql.query("{ __typename }")
    assert requests[1].headers["authorization"] == f"Bearer {ORG_TOKEN}"


# ---- completeThrough -------------------------------------------------------------------------

PAGE: dict[str, Any] = {
    "centerCoordinate": {"x": "0", "y": "0", "z": "0"},
    "limit": 1000,
    "skip": 0,
    "chunks": [],
}
COMPLETE = "2026-12-02T20:15:00.000Z"
LOW = {"x": "-8", "y": "0", "z": "-8"}
HIGH = {"x": "7", "y": "3", "z": "7"}
BOX = {"appId": "7", "lowChunk": LOW, "highChunk": HIGH}
RESPONSE_TYPE = "VoxelUpdatesByDistanceResponse"
SENTENCE = f'Cannot query field "completeThrough" on type "{RESPONSE_TYPE}".'


def unknown_field_400(field: str, type_name: str, suggestion: str = "") -> httpx.Response:
    """What an Application API before v2.97.0 answers a document that selects a field it
    does not have: HTTP 400 and this body, as the API's GraphQL server writes it over the
    schema of v2.96.0 (the stack trace it adds outside production is left out)."""
    body = {
        "errors": [
            {
                "message": f'Cannot query field "{field}" on type "{type_name}".{suggestion}',
                "locations": [{"line": 1, "column": 133}],
                "extensions": {"code": "GRAPHQL_VALIDATION_FAILED"},
            }
        ]
    }
    return httpx.Response(
        400, content=json.dumps(body).encode() + b"\n", headers={"content-type": "application/json"}
    )


def older_api(sent: Sent) -> Any:
    """An Application API at v2.96.0: it refuses the new field and answers the old document."""
    if "completeThrough" in sent.query:
        return unknown_field_400("completeThrough", RESPONSE_TYPE)
    return {"data": {"listVoxelUpdatesByDistance": PAGE}}


def current_api(sent: Sent) -> Any:
    return {"data": {"listVoxelUpdatesByDistance": {**PAGE, "completeThrough": COMPLETE}}}


async def test_list_by_distance_answers_complete_through_to_pass_as_the_next_since() -> None:
    graphql, requests, _ = stubbed(current_api)
    voxels = VoxelsAPI(graphql)
    first = await voxels.list_by_distance(BOX)
    assert first == {**PAGE, "completeThrough": COMPLETE}
    # The reader's next read: the last completeThrough, with no margin of its own.
    await voxels.list_by_distance({**BOX, "since": first["completeThrough"]})
    assert requests[1].variables["input"] == {**BOX, "since": COMPLETE}
    assert len(requests) == 2, "one request a read"
    assert all(
        sent.operation_name == "ListVoxelUpdatesByDistance" and "completeThrough" in sent.query
        for sent in requests
    )
    assert voxels.complete_through_served is True
    assert validate(SCHEMA, parse(ops.LIST_VOXEL_UPDATES_BY_DISTANCE.document)) == []
    assert "completeThrough" in selected(ops.LIST_VOXEL_UPDATES_BY_DISTANCE.document)


async def test_against_an_older_api_the_read_still_works_asked_again_once_and_remembered() -> None:
    graphql, requests, _ = stubbed(older_api)
    voxels = VoxelsAPI(graphql)

    # The first read: refused for the field, asked again without it. The caller sees a page.
    first = await voxels.list_by_distance({**BOX, "since": "2026-12-02T20:00:00.000Z"})
    assert first == {**PAGE, "completeThrough": None}, "completeThrough is None, never absent"
    assert "completeThrough" in first
    assert len(requests) == 2
    assert "completeThrough" in requests[0].query
    assert "completeThrough" not in requests[1].query
    # The second request is the same operation, name and input, less the one field.
    assert requests[1].operation_name == "ListVoxelUpdatesByDistance"
    assert requests[1].variables == requests[0].variables
    assert requests[1].query == re.sub(r"\n\s*completeThrough", "", requests[0].query, count=1)
    assert requests[1].headers["authorization"] == f"Bearer {APP_TOKEN}"
    assert voxels.complete_through_served is False

    # From then on, for this client's lifetime: one request a read, without the field.
    for index in range(5):
        page = await voxels.list_by_distance({**BOX, "skip": index * 1000})
        assert page["completeThrough"] is None
    assert len(requests) == 7
    assert all("completeThrough" not in sent.query for sent in requests[2:])

    # The document sent to an older API is valid against the schema too, and differs by
    # that field alone.
    older = parse(requests[1].query)
    assert validate(SCHEMA, older) == []
    assert selected(older) == [
        name
        for name in selected(ops.LIST_VOXEL_UPDATES_BY_DISTANCE.document)
        if name != "completeThrough"
    ]
    # Another client starts by asking with the field: nothing is shared between clients.
    other, other_requests, _ = stubbed(older_api)
    await VoxelsAPI(other).list_by_distance(BOX)
    assert "completeThrough" in other_requests[0].query
    assert VoxelsAPI._complete_through_served is True


async def test_reads_that_start_together_against_an_older_api_each_fall_back() -> None:
    graphql, requests, _ = stubbed(older_api)
    voxels = VoxelsAPI(graphql)
    pages = await asyncio.gather(
        *(voxels.list_by_distance({**BOX, "skip": index * 1000}) for index in range(4))
    )
    assert all(page["completeThrough"] is None and page["chunks"] == [] for page in pages)
    # Each of the four was refused once at most, and answered once.
    assert 5 <= len(requests) <= 8, f"{len(requests)} requests"
    assert sum("completeThrough" not in sent.query for sent in requests) == 4
    # Afterwards: one request a read.
    before = len(requests)
    await voxels.list_by_distance(BOX)
    assert len(requests) == before + 1


async def test_an_api_that_is_rolled_back_behind_a_running_client_is_followed_too() -> None:
    old = False
    graphql, requests, _ = stubbed(lambda sent: older_api(sent) if old else current_api(sent))
    voxels = VoxelsAPI(graphql)
    assert (await voxels.list_by_distance(BOX))["completeThrough"] == COMPLETE
    old = True
    assert (await voxels.list_by_distance(BOX))["completeThrough"] is None
    assert len(requests) == 3


def entry(message: str, code: str | None = "GRAPHQL_VALIDATION_FAILED") -> dict[str, Any]:
    return {"message": message, **({"extensions": {"code": code}} if code else {})}


def body_400(errors: list[dict[str, Any]], status: int = 400) -> httpx.Response:
    return httpx.Response(status, json={"errors": errors})


NOT_AN_OLDER_API: list[tuple[str, Respond]] = [
    ("another field", lambda sent: unknown_field_400("skip", RESPONSE_TYPE)),
    ("the field on another type", lambda sent: unknown_field_400("completeThrough", "Chunk")),
    (
        "that field and something else",
        lambda sent: body_400(
            [
                entry(SENTENCE),
                entry('Unknown argument "since" on field "Query.listVoxelUpdatesByDistance".'),
            ]
        ),
    ),
    (
        "the sentence under another code",
        lambda sent: body_400([entry(SENTENCE, "BAD_USER_INPUT")]),
    ),
    ("the sentence with no code", lambda sent: body_400([entry(SENTENCE, None)])),
    ("the sentence inside a longer one", lambda sent: body_400([entry(f"Refused: {SENTENCE}")])),
    ("the sentence run into another word", lambda sent: body_400([entry(f"{SENTENCE}x")])),
    ("an entry that is no object", lambda sent: body_400([entry(SENTENCE), "x"])),  # type: ignore[list-item]
    ("a 400 that is not JSON", lambda sent: httpx.Response(400, text="Bad Request")),
    ("a 400 with no errors", lambda sent: httpx.Response(400, json={"errors": []})),
    ("a 400 whose errors are no list", lambda sent: httpx.Response(400, json={"errors": "x"})),
    ("the same body under a 500", lambda sent: body_400([entry(SENTENCE)], 500)),
    ("a permission refusal", lambda sent: {"errors": [entry("Forbidden", "FORBIDDEN")]}),
    ("a busy platform", lambda sent: {"errors": [entry("busy", "PLATFORM_BUSY")]}),
]


@pytest.mark.parametrize(
    ("what", "respond"), NOT_AN_OLDER_API, ids=[w for w, _ in NOT_AN_OLDER_API]
)
async def test_only_the_refusal_of_exactly_that_field_is_taken_for_an_older_api(
    what: str, respond: Respond
) -> None:
    graphql, requests, _ = stubbed(respond)
    voxels = VoxelsAPI(graphql)
    with pytest.raises((CrowdyHttpError, CrowdyGraphQLError)):
        await voxels.list_by_distance(BOX)
    assert len(requests) == 1, f"{what}: not sent again"
    # And nothing was remembered: the next read asks with the field again.
    assert voxels.complete_through_served is True
    with pytest.raises((CrowdyHttpError, CrowdyGraphQLError)):
        await voxels.list_by_distance(BOX)
    assert "completeThrough" in requests[1].query


def test_what_is_taken_for_an_older_api() -> None:
    # The exact sentence, with or without the suggestion GraphQL may add, in a 400's body or
    # as GraphQL errors of a 200.
    refused_only = _schema_floor.refused_only_for_unknown_field
    name = "completeThrough"
    assert refused_only(
        CrowdyHttpError(400, json.dumps({"errors": [entry(SENTENCE)]})), RESPONSE_TYPE, name
    )
    suggested = entry(f'{SENTENCE} Did you mean "completed"?')
    assert refused_only(
        CrowdyHttpError(400, json.dumps({"errors": [suggested]})), RESPONSE_TYPE, name
    )
    assert refused_only(CrowdyGraphQLError([entry(SENTENCE)]), RESPONSE_TYPE, name)
    assert refused_only(CrowdyGraphQLError([entry(SENTENCE), entry(SENTENCE)]), RESPONSE_TYPE, name)
    assert not refused_only(Exception(SENTENCE), RESPONSE_TYPE, name)
    assert not refused_only(None, RESPONSE_TYPE, name)
    assert not refused_only(
        CrowdyHttpError(404, json.dumps({"errors": [entry(SENTENCE)]})), RESPONSE_TYPE, name
    )
    assert not refused_only(CrowdyGraphQLError([entry(SENTENCE)]), "Chunk", name)
    assert not refused_only(CrowdyGraphQLError([entry(SENTENCE)]), RESPONSE_TYPE, "complete")


def test_the_blocking_client_falls_back_the_same_way() -> None:
    queries: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        query = json.loads(request.content)["query"]
        queries.append(query)
        if "completeThrough" in query:
            return unknown_field_400("completeThrough", RESPONSE_TYPE)
        return httpx.Response(200, json={"data": {"listVoxelUpdatesByDistance": PAGE}})

    session = AuthState()
    session.set_token(APP_TOKEN)
    graphql = GraphQLClient(
        session, endpoint=ENDPOINT, http_client=httpx.Client(transport=httpx.MockTransport(handler))
    )
    voxels = SyncVoxelsAPI(graphql)
    assert voxels.list_by_distance(BOX) == {**PAGE, "completeThrough": None}
    assert voxels.list_by_distance(BOX)["completeThrough"] is None
    assert ["completeThrough" in query for query in queries] == [True, False, False]
    assert voxels.complete_through_served is False


async def test_the_world_stores_catch_up_read_goes_through_the_same_call() -> None:
    # `ChunkStore.catch_up` calls `voxels.list_by_distance` of the client it was given, so
    # it works against an older API as any other read does.
    import inspect

    from crowdypy import stores

    source = inspect.getsource(stores)
    assert "voxels.list_by_distance" in source
    assert "LIST_VOXEL_UPDATES_BY_DISTANCE" not in source
    graphql, requests, _ = stubbed(older_api)
    page = await VoxelsAPI(graphql).list_by_distance(
        {**BOX, "since": COMPLETE, "limit": 1000, "skip": 0}
    )
    assert (page["chunks"], page["limit"]) == ([], 1000)
    assert len(requests) == 2


async def test_count_answers_newest_created_at_beside_edits_and_chunks() -> None:
    answer = {"edits": "1475173", "chunks": 9121, "newestCreatedAt": "2026-12-02T19:59:58.512Z"}
    graphql, requests, _ = stubbed(lambda sent: {"data": {"voxelUpdateCount": answer}})
    assert await VoxelsAPI(graphql).count({"appId": "7"}) == answer
    assert "newestCreatedAt" in requests[0].query
    # No edit matches: None.
    none, _, _ = stubbed(
        lambda sent: {
            "data": {"voxelUpdateCount": {"edits": "0", "chunks": 0, "newestCreatedAt": None}}
        }
    )
    counted = await VoxelsAPI(none).count({**BOX})
    assert counted["newestCreatedAt"] is None
    # The count is a developer's tool: against an older API it is refused, and not asked again.
    older, older_requests, _ = stubbed(
        lambda sent: unknown_field_400("newestCreatedAt", "VoxelUpdateCount")
    )
    with pytest.raises(CrowdyHttpError) as raised:
        await VoxelsAPI(older).count({"appId": "7"})
    assert raised.value.status == 400
    assert 'Cannot query field \\"newestCreatedAt\\"' in raised.value.body
    assert len(older_requests) == 1


async def test_a_voxel_write_refused_platform_busy_is_read_and_not_sent_again() -> None:
    # As Application API v2.97.0 answers a write it could not record in time: nothing was
    # written, and the existing reader says how long to wait.
    def busy(what: str) -> dict[str, Any]:
        return {
            "errors": [
                {
                    "message": f"{what} could not be recorded in time, so nothing was written. "
                    "Send it again.",
                    "path": ["updateVoxel"],
                    "extensions": {
                        "code": "PLATFORM_BUSY",
                        "httpStatus": 503,
                        "retryAfterMs": 1200,
                    },
                }
            ],
            "data": None,
        }

    voxel = {
        "appId": "7",
        "coordinates": {"x": "1", "y": "2", "z": "3"},
        "location": {"x": 1, "y": 2, "z": 3},
        "voxelType": 4,
    }
    rollback = {
        "appId": "7",
        "userId": "77",
        "from": "2026-12-01T00:00:00.000Z",
        "to": "2026-12-02T00:00:00.000Z",
        "dryRun": False,
    }
    calls: list[tuple[str, Callable[[AsyncGraphQLClient], Any], str]] = [
        ("voxels.update", lambda g: VoxelsAPI(g).update(voxel), "The voxel edit"),
        (
            "chunks.update",
            lambda g: ChunksAPI(g).update(
                {"appId": "7", "coordinates": {"x": "1", "y": "2", "z": "3"}}
            ),
            "The chunk write",
        ),
        ("voxels.rollback", lambda g: VoxelsAPI(g).rollback(rollback), "The rollback"),
    ]
    for name, call, what in calls:
        graphql, requests, _ = stubbed(lambda sent, what=what: busy(what))
        with pytest.raises(CrowdyGraphQLError) as raised:
            await call(graphql)
        assert raised.value.code == "PLATFORM_BUSY", name
        assert platform_busy_of(raised.value) == CrowdyPlatformBusy(retry_after_ms=1200.0), name
        assert retry_wait_ms(platform_busy_of(raised.value).retry_after_ms) == 1200, name  # type: ignore[union-attr]
        assert len(requests) == 1, f"{name}: a write is sent once; the caller sends it again"


# ---- calls by operation ----------------------------------------------------------------------


async def test_org_token_operations_and_app_graphql_operations_documents(
    api: MockApi, graphql: AsyncGraphQLClient
) -> None:
    api.reply_with_root({"from": AS_OF, "to": AS_OF, "rows": [], "truncated": False})
    usage = UsageAPI(graphql)
    # `to`, the narrowing and `perMinute` are sent only when given.
    await usage.org_token_operations(12, "15m")
    assert api.last.variables == {"orgId": "12", "from": "15m"}
    await usage.org_token_operations(12, AS_OF, per_minute=False, app_id=7)
    assert api.last.variables == {"orgId": "12", "from": AS_OF, "appId": "7", "perMinute": False}
    assert validate(SCHEMA, parse(ops.ORG_TOKEN_OPERATIONS.document)) == []
    assert sorted(selected(ops.ORG_TOKEN_OPERATIONS.document)) == fields_of("OrgTokenOperations")
    assert validate(SCHEMA, parse(ops.APP_GRAPHQL_OPERATIONS.document)) == []
    assert "calls" in selected(ops.APP_GRAPHQL_OPERATIONS.document)
    api.reply_with_root([])
    await usage.app_graphql_operations(12, 42, "7d")
    assert "to" not in api.last.variables


# ---- what the platform holds back ------------------------------------------------------------

HELD_BACK = {
    "count": 2,
    "erasuresWaiting": 149,
    "instances": [
        {
            "instanceId": "9",
            "nodeType": "names",
            "key": "",
            "reason": "START_FAILED: load ran out of fuel",
            "since": "2026-12-01T08:00:00.000Z",
            "startFailures": 14,
            "nextStartAt": "2026-12-03T22:40:00.000Z",
        }
    ],
}
STATUS = {
    "activeVersion": 3,
    "disabled": False,
    "disabledTypes": [],
    "budgetPaused": False,
    "heldBack": HELD_BACK,
}


async def test_instances_lists_what_is_held_back_one_node_type_or_one_instance(
    api: MockApi, graphql: AsyncGraphQLClient
) -> None:
    held = {
        "instanceId": "9",
        "nodeType": "names",
        "key": "",
        "kind": "hub",
        "phase": "stopped",
        "host": None,
        "epoch": 4,
        "sinceMs": 120000,
        "heldBack": "START_FAILED: load ran out of fuel",
        "heldBackSince": "2026-12-01T08:00:00.000Z",
        "startFailures": 14,
        "nextStartAt": "2026-12-03T22:40:00.000Z",
        "erasuresWaiting": 149,
        "lastStartFuel": 5131072.0,
        "lastStartFuelLimit": 5131072.0,
        "lastSnapshotFuel": 4100000.0,
        "lastSnapshotBytes": 512,
        "fuelPerCall": 5000000.0,
        "orphaned": False,
    }
    api.reply_with_root([held])
    exec_api = ExecAPI(graphql)
    [instance] = await exec_api.instances(77, held_back=True)
    assert api.last.variables == {"appId": "77", "heldBack": True}
    assert msgspec.to_builtins(instance) == held
    assert isinstance(instance, ExecInstance)
    assert (instance.held_back or "").startswith(f"{EXEC_START_FAILED}: ")
    assert (instance.start_failures, instance.erasures_waiting) == (14, 149)
    assert instance.last_start_fuel == instance.last_start_fuel_limit
    # Each filter is sent only when given; the root hub's key is the empty string.
    await exec_api.instances("77")
    assert api.last.variables == {"appId": "77"}
    await exec_api.instances(77, held_back=False, node_type="mod:x", key="")
    assert api.last.variables == {"appId": "77", "heldBack": False, "nodeType": "mod:x", "key": ""}
    assert api.last.query == ops.EXEC_INSTANCES.document
    # The document selects every field of an instance, and is valid.
    assert validate(SCHEMA, parse(ops.EXEC_INSTANCES.document)) == []
    assert sorted(selected(ops.EXEC_INSTANCES.document)) == fields_of("ExecInstance")
    # From a manager older than ck-exec 0.28 each new field is None.
    older = {
        k: v
        for k, v in held.items()
        if k in ("instanceId", "nodeType", "key", "kind", "phase", "epoch", "sinceMs")
    }
    old = msgspec.convert(older, ExecInstance)
    assert (old.held_back_since, old.start_failures, old.last_start_fuel, old.fuel_per_call) == (
        None,
        None,
        None,
        None,
    )


async def test_status_says_how_many_instances_are_held_back_with_the_first_few(
    api: MockApi, graphql: AsyncGraphQLClient
) -> None:
    api.reply_with_root(STATUS)
    exec_api = ExecAPI(graphql)
    status = await exec_api.status(77)
    assert api.last.operation_name == "ExecAppStatus"
    assert status.held_back == ExecHeldBack(
        count=2,
        erasures_waiting=149,
        instances=[
            ExecHeldBackInstance(
                instance_id="9",
                node_type="names",
                key="",
                reason="START_FAILED: load ran out of fuel",
                since="2026-12-01T08:00:00.000Z",
                start_failures=14,
                next_start_at="2026-12-03T22:40:00.000Z",
            )
        ],
    )
    assert validate(SCHEMA, parse(ops.EXEC_APP_STATUS.document)) == []
    assert "heldBack" in selected(ops.EXEC_APP_STATUS.document)
    # The changes that answer a status do not ask for it, so they keep their floor.
    for name in ("EXEC_ACTIVATE_VERSION", "EXEC_SET_ENABLED"):
        assert "heldBack" not in getattr(ops, name).document, name
    api.reply_with_root({k: v for k, v in STATUS.items() if k != "heldBack"})
    assert (await exec_api.activate_version(77, 3)).held_back is None
    # None from a manager older than ck-exec 0.28, and a count of 0 means none is held back.
    assert msgspec.convert({**STATUS, "heldBack": None}, ExecAppStatus).held_back is None
    none = msgspec.convert(
        {**STATUS, "heldBack": {"count": 0, "erasuresWaiting": 0, "instances": []}}, ExecAppStatus
    )
    assert none.held_back == ExecHeldBack(count=0, erasures_waiting=0, instances=[])


def test_start_failed_is_true_only_for_unavailable_that_starts_with_the_code() -> None:
    assert EXEC_START_FAILED == "START_FAILED"
    failed = CrowdyExecError("Unavailable", "START_FAILED: spawn returned an error: no map")
    assert failed.start_failed is True
    # `retryable` stays as for every `Unavailable`: a later call can succeed.
    assert failed.retryable is True
    assert not failed.pass_required()
    for status, message in (
        ("Unavailable", "the hub is being placed"),
        ("Unavailable", "START_FAILED"),  # the code alone, with no colon and space
        ("Unavailable", "START_FAILED:no space"),
        ("Unavailable", "start_failed: lower case"),
        ("Unavailable", " START_FAILED: after a blank"),
        ("Unavailable", "the hub: START_FAILED: inside"),
        ("Denied", "START_FAILED: under another status"),
        ("AppError", "START_FAILED: the app's own message"),
        ("Busy", "START_FAILED: busy"),
        ("Internal", "START_FAILED: internal"),
    ):
        assert CrowdyExecError(status, message).start_failed is False, (status, message)  # type: ignore[arg-type]


# ---- the floor -------------------------------------------------------------------------------

ADDED_FIELDS = {
    "Query": ["playerChanges", "orgTokenOperations"],
    "VoxelUpdatesByDistanceResponse": ["completeThrough"],
    "VoxelUpdateCount": ["newestCreatedAt"],
    "GraphqlOperationUsageRow": ["calls"],
    "ExecAppStatus": ["heldBack"],
    "ExecInstance": [
        "heldBackSince",
        "startFailures",
        "nextStartAt",
        "erasuresWaiting",
        "lastStartFuel",
        "lastStartFuelLimit",
        "lastSnapshotFuel",
        "lastSnapshotBytes",
        "fuelPerCall",
    ],
}
ADDED_ARGUMENTS = {
    "execInstances": ["heldBack", "nodeType", "key"],
    "appGraphqlOperations": ["to"],
}
ADDED_TYPES = [
    "PlayerChange",
    "PlayerChanges",
    "OrgTokenOperationRow",
    "OrgTokenOperations",
    "ExecHeldBack",
    "ExecHeldBackInstance",
]


def schema_before_v2_97() -> Any:
    """The schema of Application API v2.96.0, made from this release's by taking out what
    v2.97.0 added: every object field, argument and type. It is CrowdyJS's list, which was
    checked against the schema of v2.96.0 itself."""
    document = parse((ROOT / "schema.gql").read_text(encoding="utf-8"))
    definitions = []
    for definition in document.definitions:
        if not isinstance(definition, ObjectTypeDefinitionNode):
            definitions.append(definition)
            continue
        name = definition.name.value
        if name in ADDED_TYPES:
            continue
        gone = ADDED_FIELDS.get(name, [])
        fields: list[FieldDefinitionNode] = []
        for field in definition.fields:
            if field.name.value in gone:
                continue
            dropped = ADDED_ARGUMENTS.get(field.name.value) if name == "Query" else None
            if dropped:
                field = FieldDefinitionNode(
                    description=field.description,
                    name=field.name,
                    arguments=tuple(a for a in field.arguments if a.name.value not in dropped),
                    type=field.type,
                    directives=field.directives,
                )
            fields.append(field)
        definitions.append(
            ObjectTypeDefinitionNode(
                description=definition.description,
                name=definition.name,
                interfaces=definition.interfaces,
                directives=definition.directives,
                fields=tuple(fields),
            )
        )
    return build_ast_schema(DocumentNode(definitions=tuple(definitions)))


def every_document() -> dict[str, str]:
    """Every document the SDK sends: the generated operations."""
    return {
        value.name: value.document for value in vars(ops).values() if isinstance(value, Operation)
    }


def test_what_needs_application_api_v2_97_is_exactly_what_an_api_at_v2_96_refuses() -> None:
    older = schema_before_v2_97()
    documents = every_document()
    assert len(documents) > 300, f"{len(documents)} documents"
    # What was taken out is really in this release's schema, so the list cannot go stale.
    for type_name, names in ADDED_FIELDS.items():
        assert set(names) <= set(fields_of(type_name)), type_name
    assert all(name in SCHEMA.type_map for name in ADDED_TYPES)
    # Every document of the SDK is valid against this release's schema.
    parsed = {name: parse(document) for name, document in documents.items()}
    for name, document in parsed.items():
        assert validate(SCHEMA, document) == [], name

    refused_by_v2_96 = sorted(name for name, doc in parsed.items() if validate(older, doc))
    assert refused_by_v2_96 == [
        "AppGraphqlOperations",  # usage.app_graphql_operations: selects `calls`, sends `to`
        "ExecAppStatus",  # exec.status: selects `heldBack`
        "ExecInstances",  # exec.instances: the filter and the new fields
        "ListVoxelUpdatesByDistance",  # voxels.list_by_distance: has a form for an older API
        "OrgTokenOperations",  # usage.org_token_operations: new
        "PlayerChanges",  # fleet_sessions.player_changes: new
        "VoxelUpdateCount",  # voxels.count: selects `newestCreatedAt`
    ]

    # The one a game makes at run time: what it sends an older API is valid there, and is
    # refused for exactly the one field when sent whole.
    # (The validator used here writes names in single quotes where the API's writes them in
    # double quotes; the sentence is otherwise the same.)
    whole = [
        e.message.replace("'", '"') for e in validate(older, parsed["ListVoxelUpdatesByDistance"])
    ]
    assert whole == [SENTENCE]
    without = _schema_floor.without_field(
        ops.LIST_VOXEL_UPDATES_BY_DISTANCE, "listVoxelUpdatesByDistance", "completeThrough"
    )
    assert validate(older, parse(without.document)) == []
    assert validate(SCHEMA, parse(without.document)) == []
    assert (without.name, without.kind, without.root_fields) == (
        "ListVoxelUpdatesByDistance",
        "query",
        ("listVoxelUpdatesByDistance",),
    )
    # And making it leaves the generated document as it was.
    assert "completeThrough" in ops.LIST_VOXEL_UPDATES_BY_DISTANCE.document

    # What stays where it was: the per-player read, the summary, the changes that answer a
    # status, the voxel writes, and every token call.
    for name in (
        "FleetPlayerRead",
        "AppUsageSummary",
        "ExecActivateVersion",
        "ExecSetEnabled",
        "UpdateVoxel",
        "UpdateChunk",
        "OpenFleetSession",
        "FleetSessions",
        "RefreshFleetSession",
        "CloseFleetSession",
    ):
        assert validate(older, parsed[name]) == [], name


class DropField(Visitor):
    """CrowdyJS's ``withoutField``: the field ``field`` wherever it is selected directly
    under the root field ``under``."""

    def __init__(self, under: str, field: str) -> None:
        super().__init__()
        self.under, self.field = under, field
        self.depth = 0
        self.inside = False

    def enter_field(self, node: FieldNode, *_: Any) -> Any:
        if self.depth == 1 and self.inside and node.name.value == self.field:
            return REMOVE
        if self.depth == 0:
            self.inside = node.name.value == self.under
        self.depth += 1
        return None

    def leave_field(self, node: FieldNode, *_: Any) -> None:
        self.depth -= 1


def test_without_field_takes_out_exactly_the_one_field() -> None:
    without_field = _schema_floor.without_field
    document = ops.LIST_VOXEL_UPDATES_BY_DISTANCE.document
    made = without_field(
        ops.LIST_VOXEL_UPDATES_BY_DISTANCE, "listVoxelUpdatesByDistance", "completeThrough"
    )
    # The same as taking the field out of the parsed document, the way CrowdyJS does.
    tree = visit(parse(document), DropField("listVoxelUpdatesByDistance", "completeThrough"))
    assert print_ast(parse(made.document)) == print_ast(tree)
    assert print_ast(tree) != print_ast(parse(document))

    def operation_of(text: str) -> Operation:
        return Operation(name="Q", kind="query", document=text, root_fields=("a",))

    # Only directly under the root field named: a field of the same name deeper, under
    # another root field, in an argument, a string or a comment is left alone.
    tricky = (
        'query Q($x: String = "x { x }") {\n'
        "  # x is a comment\n"
        '  other(x: "x") { x }\n'
        "  a(x: $x, y: { x: 1 }) {\n"
        "    b { x }\n"
        "    x\n"
        '    c(note: """x { x } x""")\n'
        "  }\n"
        "}"
    )
    out = without_field(operation_of(tricky), "a", "x").document
    assert out == tricky.replace("    b { x }\n    x\n", "    b { x }\n")
    assert print_ast(parse(out)) == print_ast(visit(parse(tricky), DropField("a", "x")))
    # A document that does not select it exactly once there, or selects it with more than
    # its name, is refused where the document is made.
    for bad in (
        "query Q { a { y } }",
        "query Q { a { x x } }",
        "query Q { b { x } }",
        "query Q { a { x { y } } }",
        "query Q { a { x(first: 1) } }",
        "query Q { a { x @include(if: true) } }",
        "query Q { a { z: x } }",
        "query Q { a { x: z } }",
    ):
        with pytest.raises(ValueError):
            without_field(operation_of(bad), "a", "x")


async def test_player_changes_takes_ascii_digits_with_at_most_one_sign() -> None:
    graphql, requests, _ = stubbed(lambda sent: {"data": {"playerChanges": CHANGES}}, ORG_TOKEN)
    fleet_sessions = FleetSessionsAPI(graphql)
    await fleet_sessions.player_changes(7, ["77", " 78\n", 79, "-5"])
    assert requests[0].variables["userIds"] == ["77", "78", "79", "-5"]
    # What the server would refuse is refused here, described and never shown: two signs,
    # digits outside ASCII, a sign alone, a number with a point or an exponent.
    for wrong in ("--5", "-", "+5", "٧٧", "７７", "5.0", "5e3", "0x10", "5 5", ""):
        with pytest.raises(ValueError) as raised:
            await fleet_sessions.player_changes(7, [wrong])
        assert f"a string of {len(wrong)} characters" in str(raised.value)
        if wrong:
            assert wrong not in str(raised.value)
    assert len(requests) == 1
