"""The world and gameplay domains: each method sends its operation with converted variables.

chunks, voxels, actors, avatars, state, teleport, host, game_apps and grids are thin
wrappers in CrowdyJS (no client-side checks, no decoding), so the contract under test is the
operation, the variables (BigInt arguments as decimal strings, omitted optionals,
idempotency keys where the document puts them) and the root field handed back untouched.
"""

from __future__ import annotations

import inspect
from collections.abc import Awaitable, Callable
from typing import Any

import httpx
import pytest

import crowdypy
from conftest import MockApi
from crowdypy._generated import inputs
from crowdypy._generated import operations as ops
from crowdypy.domains._base import Domain
from crowdypy.domains.actors import ActorsAPI
from crowdypy.domains.avatars import AvatarsAPI
from crowdypy.domains.chunks import ChunksAPI
from crowdypy.domains.game_apps import GameAppsAPI
from crowdypy.domains.grids import GridsAPI
from crowdypy.domains.host import HostAPI
from crowdypy.domains.input_log import InputLogAPI
from crowdypy.domains.state import StateAPI
from crowdypy.domains.teleport import TeleportAPI
from crowdypy.domains.voxels import (
    VOXEL_UPDATES_DELETE_MAX_CALLS,
    VoxelsAPI,
    VoxelUpdatesDeletion,
)
from crowdypy.errors import CrowdyGraphQLError, CrowdyProtocolError
from crowdypy.graphql import AsyncGraphQLClient
from crowdypy.sync import CrowdyClient
from crowdypy.utils import decode_base64, encode_base64

UUID = "0123456789abcdef0123456789abcdef"
CHUNK = {"x": "0", "y": "-1", "z": "9223372036854775807"}
VOXEL = {"x": 1, "y": 2, "z": 15}
AT_CHUNK = {"appId": "42", "coordinates": CHUNK}
BLOB = encode_base64(b"\x00\x01\xfe\xff")
GRID = {"appId": "42", "gridId": "5"}
ROW: dict[str, Any] = {"id": "1"}
ROWS = [ROW]
COUNTED = {"edits": "1204", "chunks": 37}

#: The CrowdyJS method set of each class, snake_cased.
PORTED: dict[type[Domain], set[str]] = {
    ChunksAPI: {
        "get",
        "get_lods",
        "by_distance",
        "voxel_list",
        "update",
        "update_state",
        "update_lods",
    },
    VoxelsAPI: {
        "list",
        "list_by_distance",
        "update",
        "history",
        "history_connection",
        "rollback",
        "count",
        "delete",
        "delete_until_complete",
    },
    ActorsAPI: {
        "get",
        "list",
        "list_connection",
        "batch_lookup",
        "create",
        "update",
        "delete",
        "update_state",
    },
    AvatarsAPI: {
        "list_for_user",
        "get",
        "mine",
        "app_state",
        "app_states",
        "create",
        "update",
        "delete",
        "update_state",
        "update_app_state",
    },
    StateAPI: {"get_one", "get_all", "update", "delete"},
    TeleportAPI: {"request"},
    InputLogAPI: {"sessions", "messages"},
    HostAPI: {"get", "am_i_host", "heartbeat"},
    GameAppsAPI: {
        "ownership",
        "assign_ownership",
        "transfer_ownership",
        "user_permissions",
        "nearby_permissions",
        "nearby_grids",
        "permission_limits",
        "open_permissions",
        "group_grants",
        "create_grid",
        "delete_grid",
        "grant_permissions",
        "revoke_permissions",
        "set_permission_limits",
        "set_open_permissions",
        "assign_group",
        "revoke_group",
    },
    GridsAPI: {"mint_token", "create_channel", "channels"},
}


def case(
    domain: type[Domain],
    method: str,
    args: tuple[Any, ...],
    operation: str,
    variables: dict[str, Any],
    *,
    kwargs: dict[str, Any] | None = None,
    reply: Any = ROW,
    label: str = "",
    returns: Any = None,
) -> Any:
    """``returns`` is what the method returns when that is not the reply itself."""
    name = f"{domain.__name__}.{method}" + (f"[{label}]" if label else "")
    returned = reply if returns is None else returns
    return pytest.param(
        domain, method, args, kwargs or {}, operation, variables, reply, returned, id=name
    )


def by_input(
    domain: type[Domain], method: str, operation: str, input: dict[str, Any], reply: Any = ROW
) -> Any:
    return case(domain, method, (input,), operation, {"input": input}, reply=reply)


CASES = [
    # the input log: BigInt ids as decimal strings, paging and filters passed through
    case(InputLogAPI, "sessions", (42,), "InputLogSessions", {"appId": "42"}),
    case(
        InputLogAPI,
        "sessions",
        ("42",),
        "InputLogSessions",
        {"appId": "42", "first": 20, "after": "c1", "filter": {"userId": "7", "messageType": 129}},
        kwargs={"first": 20, "after": "c1", "filter": {"userId": "7", "messageType": 129}},
        label="filtered",
    ),
    # a userId given as an int goes out as the decimal string every id is on the wire
    case(
        InputLogAPI,
        "sessions",
        (42,),
        "InputLogSessions",
        {"appId": "42", "filter": {"userId": "9007199254740993"}},
        kwargs={"filter": {"userId": 9007199254740993}},
        label="int user id, mapping",
    ),
    case(
        InputLogAPI,
        "sessions",
        (42,),
        "InputLogSessions",
        {"appId": "42", "filter": {"userId": "7"}},
        kwargs={"filter": inputs.InputLogSessionFilter(user_id=7)},  # type: ignore[arg-type]
        label="int user id, struct",
    ),
    case(
        InputLogAPI,
        "messages",
        (42, 9001),
        "InputLogMessages",
        {"appId": "42", "gameTokenId": "9001", "first": 200, "filter": {"messageTypes": [129]}},
        kwargs={"first": 200, "filter": inputs.InputLogMessageFilter(message_types=[129])},
    ),
    # chunks: every method takes its input object as given
    by_input(ChunksAPI, "get", "GetChunk", {**AT_CHUNK, "includeAllLods": True}, reply=None),
    by_input(ChunksAPI, "get_lods", "GetChunkLods", {**AT_CHUNK, "lodLevels": [0, 2]}),
    by_input(
        ChunksAPI,
        "by_distance",
        "GetChunksByDistance",
        {"appId": "42", "centerCoordinate": CHUNK, "maxDistance": 2, "limit": 10},
    ),
    by_input(ChunksAPI, "voxel_list", "GetVoxelList", AT_CHUNK),
    by_input(
        ChunksAPI,
        "update",
        "UpdateChunk",
        {
            **AT_CHUNK,
            "voxels": encode_base64(bytes(4096)),
            "voxelStates": [{"voxelCoord": VOXEL, "voxelType": 7, "state": BLOB}],
        },
    ),
    by_input(ChunksAPI, "update_state", "UpdateChunkState", {**AT_CHUNK, "chunkState": BLOB}),
    by_input(
        ChunksAPI,
        "update_lods",
        "UpdateChunkLods",
        {**AT_CHUNK, "lods": [{"level": 0, "data": BLOB}]},
    ),
    # voxels
    by_input(
        VoxelsAPI, "list", "ListVoxels", {**AT_CHUNK, "since": "2026-09-01T00:00:00Z"}, reply=ROWS
    ),
    by_input(
        VoxelsAPI,
        "list_by_distance",
        "ListVoxelUpdatesByDistance",
        {"appId": "42", "centerCoordinate": CHUNK, "maxDistance": 8},
    ),
    by_input(
        VoxelsAPI,
        "update",
        "UpdateVoxel",
        {**AT_CHUNK, "location": VOXEL, "voxelType": 255, "state": BLOB},
    ),
    case(VoxelsAPI, "history", (42,), "VoxelUpdateHistory", {"appId": "42"}, reply=ROWS),
    case(
        VoxelsAPI,
        "history",
        ("42",),
        "VoxelUpdateHistory",
        {
            "appId": "42",
            "userId": "7",
            "from": "2026-09-01T00:00:00Z",
            "to": "2026-09-02T00:00:00Z",
            "limit": 10,
            "offset": 20,
        },
        kwargs={
            "user_id": 7,
            "from_": "2026-09-01T00:00:00Z",
            "to": "2026-09-02T00:00:00Z",
            "limit": 10,
            "offset": 20,
        },
        reply=ROWS,
        label="filtered",
    ),
    case(VoxelsAPI, "history_connection", (42,), "VoxelUpdateHistoryConnection", {"appId": "42"}),
    case(
        VoxelsAPI,
        "history_connection",
        (42,),
        "VoxelUpdateHistoryConnection",
        {"appId": "42", "userId": "7", "to": "2026-09-02T00:00:00Z", "first": 50, "after": "c1"},
        kwargs={"user_id": "7", "to": "2026-09-02T00:00:00Z", "first": 50, "after": "c1"},
        label="paged",
    ),
    by_input(
        VoxelsAPI,
        "rollback",
        "RollbackVoxelUpdates",
        {
            "appId": "42",
            "userId": "7",
            "from": "2026-09-01T00:00:00Z",
            "to": "2026-09-02T00:00:00Z",
            "dryRun": False,
            "idempotencyKey": "retry-1",
        },
        reply=ROWS,
    ),
    # counting and removing recorded edits (Application API v2.95.0): the selection as given
    by_input(
        VoxelsAPI,
        "count",
        "VoxelUpdateCount",
        {"appId": "42", "lowChunk": CHUNK, "highChunk": CHUNK, "from": "2026-12-01T00:00:00Z"},
        reply=COUNTED,
    ),
    by_input(VoxelsAPI, "delete", "DeleteVoxelUpdates", {"appId": "42", "everything": True}),
    case(
        VoxelsAPI,
        "delete_until_complete",
        ({"appId": "42", "everything": True, "dryRun": False},),
        "DeleteVoxelUpdates",
        {"input": {"appId": "42", "everything": True, "dryRun": False}},
        reply={"dryRun": False, "edits": "12", "chunks": 3, "complete": True},
        returns=VoxelUpdatesDeletion(dry_run=False, edits=12, chunks=3, calls=1, complete=True),
    ),
    # actors: uuids are Strings, so nothing is converted
    case(ActorsAPI, "get", (UUID,), "Actor", {"uuid": UUID}),
    case(ActorsAPI, "list", (), "Actors", {}, reply=ROWS),
    case(
        ActorsAPI,
        "list",
        ({"appId": "42", "chunk": CHUNK},),
        "Actors",
        {"filter": {"appId": "42", "chunk": CHUNK}},
        reply=ROWS,
        label="filtered",
    ),
    case(ActorsAPI, "list_connection", (), "ActorsConnection", {}),
    case(
        ActorsAPI,
        "list_connection",
        (),
        "ActorsConnection",
        {"first": 10, "after": "c1", "filter": {"appId": "42"}},
        kwargs={"first": 10, "after": "c1", "filter": {"appId": "42"}},
        label="paged",
    ),
    by_input(ActorsAPI, "batch_lookup", "BatchLookupActors", {"uuids": [UUID]}, reply=ROWS),
    by_input(
        ActorsAPI,
        "create",
        "CreateActor",
        {"appId": "42", "uuid": UUID, "chunk": CHUNK, "publicState": BLOB},
    ),
    case(
        ActorsAPI,
        "update",
        (UUID, {"chunk": CHUNK}),
        "UpdateActor",
        {"uuid": UUID, "input": {"chunk": CHUNK}},
    ),
    case(ActorsAPI, "delete", (UUID,), "DeleteActor", {"uuid": UUID}),
    case(
        ActorsAPI,
        "delete",
        (UUID, "retry-1"),
        "DeleteActor",
        {"uuid": UUID, "idempotencyKey": "retry-1"},
        label="idempotent",
    ),
    case(
        ActorsAPI,
        "update_state",
        (UUID, {"privateState": BLOB}),
        "UpdateActorState",
        {"uuid": UUID, "input": {"privateState": BLOB}},
    ),
    # avatars: ids are BigInt
    case(AvatarsAPI, "list_for_user", (7,), "UserAvatars", {"userId": "7"}, reply=ROWS),
    case(AvatarsAPI, "get", ("8",), "AvatarById", {"id": "8"}),
    case(AvatarsAPI, "mine", (), "MyAvatars", {}, reply=ROWS),
    case(
        AvatarsAPI,
        "app_state",
        (42, 8),
        "AvatarAppState",
        {"appId": "42", "avatarId": "8"},
        reply=None,
    ),
    case(
        AvatarsAPI,
        "app_states",
        (42, [8, "9"]),
        "AvatarAppStates",
        {"appId": "42", "avatarIds": ["8", "9"]},
        reply=ROWS,
    ),
    by_input(AvatarsAPI, "create", "CreateAvatar", {"name": "Scout"}),
    case(
        AvatarsAPI,
        "update",
        (8, {"name": "Ranger"}),
        "UpdateAvatar",
        {"id": "8", "input": {"name": "Ranger"}},
    ),
    case(AvatarsAPI, "delete", (8,), "DeleteAvatar", {"id": "8"}),
    case(
        AvatarsAPI,
        "delete",
        (8, "retry-1"),
        "DeleteAvatar",
        {"id": "8", "idempotencyKey": "retry-1"},
        label="idempotent",
    ),
    case(
        AvatarsAPI,
        "update_state",
        (8, {"publicState": BLOB, "privateState": None}),
        "UpdateAvatarState",
        {"id": "8", "input": {"publicState": BLOB, "privateState": None}},
    ),
    by_input(
        AvatarsAPI,
        "update_app_state",
        "UpdateAvatarAppState",
        {"appId": "42", "avatarId": "8", "state": BLOB},
    ),
    # state
    case(StateAPI, "get_one", (42,), "UserAppState", {"appId": "42"}, reply=None),
    case(StateAPI, "get_all", (), "UserAppStates", {}, reply=ROWS),
    by_input(StateAPI, "update", "UpdateUserAppState", {"appId": "42", "state": BLOB}),
    case(StateAPI, "delete", ("42",), "DeleteUserAppState", {"appId": "42"}),
    # teleport
    by_input(
        TeleportAPI,
        "request",
        "TeleportRequest",
        {"appId": "42", "chunkAddress": CHUNK, "voxelAddress": VOXEL, "uuid": UUID},
        reply={"success": False, "errorCode": "UNAUTHORIZED"},
    ),
    # host
    case(HostAPI, "get", (42,), "GameHost", {"appId": "42"}, reply=None),
    case(HostAPI, "am_i_host", ("42",), "AmIGameHost", {"appId": "42"}, reply=True),
    case(
        HostAPI,
        "heartbeat",
        (42,),
        "ActorHeartbeat",
        {"appId": "42"},
        reply={"hostUserId": "7", "actorCount": 2},
    ),
    # game_apps
    case(GameAppsAPI, "ownership", (42, 5), "GridOwnership", GRID, reply=None),
    by_input(GameAppsAPI, "assign_ownership", "AssignGridOwnership", {**GRID, "ownerUserId": "7"}),
    by_input(
        GameAppsAPI, "transfer_ownership", "TransferGridOwnership", {**GRID, "newOwnerUserId": "8"}
    ),
    case(
        GameAppsAPI,
        "user_permissions",
        (42, "5", 7),
        "GridUserPermissions",
        {**GRID, "userId": "7"},
    ),
    by_input(
        GameAppsAPI,
        "nearby_permissions",
        "NearbyGridPermissions",
        {"appId": "42", "userId": "7", "lowChunk": CHUNK, "highChunk": CHUNK},
        reply=ROWS,
    ),
    by_input(
        GameAppsAPI,
        "nearby_grids",
        "NearbyGrids",
        {"appId": "42", "lowChunk": CHUNK, "highChunk": CHUNK},
        reply=ROWS,
    ),
    case(GameAppsAPI, "permission_limits", (42, 5), "GridPermissionLimits", GRID),
    case(GameAppsAPI, "open_permissions", (42, 5), "GridOpenPermissions", GRID),
    by_input(
        GameAppsAPI,
        "set_open_permissions",
        "SetGridOpenPermissions",
        {**GRID, "permissionKeys": ["update_voxel_data"]},
    ),
    case(
        GameAppsAPI,
        "group_grants",
        (42, 5, 3),
        "GridGroupGrants",
        {**GRID, "groupId": "3"},
        reply=ROWS,
    ),
    by_input(
        GameAppsAPI,
        "create_grid",
        "CreateGrid",
        {"appId": "42", "corner1": CHUNK, "corner2": CHUNK},
    ),
    by_input(GameAppsAPI, "delete_grid", "DeleteGrid", GRID),
    by_input(
        GameAppsAPI,
        "grant_permissions",
        "GrantGridPermissions",
        {**GRID, "userId": "7", "permissionKeys": ["update_voxel_data"]},
    ),
    by_input(
        GameAppsAPI,
        "revoke_permissions",
        "RevokeGridPermissions",
        {**GRID, "userId": "7", "idempotencyKey": "retry-1"},
    ),
    by_input(
        GameAppsAPI,
        "set_permission_limits",
        "SetGridPermissionLimits",
        {**GRID, "permissionKeys": []},
    ),
    by_input(
        GameAppsAPI,
        "assign_group",
        "AssignGroupToGrid",
        {**GRID, "groupId": "3", "permissionKeys": ["teleport"]},
        reply=ROWS,
    ),
    by_input(
        GameAppsAPI, "revoke_group", "RevokeGroupFromGrid", {**GRID, "groupId": "3"}, reply=ROWS
    ),
    # grids
    by_input(GridsAPI, "mint_token", "MintGridToken", {**GRID, "ttlSeconds": 600}),
    by_input(GridsAPI, "create_channel", "CreateGridChannel", {**GRID, "name": "plaza"}),
    case(GridsAPI, "channels", (42, 5), "GridChannels", GRID, reply=ROWS),
]


@pytest.mark.parametrize(
    ("domain", "method", "args", "kwargs", "operation", "variables", "reply", "returned"), CASES
)
async def test_method_sends_its_operation(
    api: MockApi,
    graphql: AsyncGraphQLClient,
    domain: type[Domain],
    method: str,
    args: tuple[Any, ...],
    kwargs: dict[str, Any],
    operation: str,
    variables: dict[str, Any],
    reply: Any,
    returned: Any,
) -> None:
    api.reply_with_root(reply)
    result = await getattr(domain(graphql), method)(*args, **kwargs)
    assert api.last.operation_name == operation
    assert api.last.query == ops.OPERATIONS[operation].document
    assert api.last.variables == variables
    assert result == returned


@pytest.mark.parametrize("domain", list(PORTED), ids=lambda domain: domain.__name__)
def test_public_methods_are_the_crowdyjs_set(domain: type[Domain]) -> None:
    # Methods: a read-only property (`VoxelsAPI.complete_through_served`, CrowdyCPP's
    # `completeThroughServed()`) sends nothing and has no case.
    public = {
        name
        for name, value in vars(domain).items()
        if not name.startswith("_") and not isinstance(value, property)
    }
    assert public == PORTED[domain]
    assert all(inspect.iscoroutinefunction(getattr(domain, name)) for name in public)


def test_every_ported_method_has_a_case() -> None:
    covered = {(param.values[0], param.values[1]) for param in CASES}
    assert covered == {(domain, name) for domain, names in PORTED.items() for name in names}


async def test_input_structs_encode_under_their_graphql_names(
    api: MockApi, graphql: AsyncGraphQLClient
) -> None:
    api.reply_with_root(ROWS)
    await VoxelsAPI(graphql).rollback(
        inputs.RollbackVoxelUpdatesInput(
            app_id="42",
            user_id="7",
            from_="2026-09-01T00:00:00Z",
            to="2026-09-02T00:00:00Z",
            dry_run=True,
            idempotency_key="retry-1",
        )
    )
    assert api.last.variables == {
        "input": {
            "appId": "42",
            "userId": "7",
            "from": "2026-09-01T00:00:00Z",
            "to": "2026-09-02T00:00:00Z",
            "dryRun": True,
            "idempotencyKey": "retry-1",
        }
    }

    api.reply_with_root(ROW)
    await ChunksAPI(graphql).get(
        inputs.GetChunkInput(app_id="42", coordinates=inputs.ChunkCoordinatesInput(**CHUNK))
    )
    assert api.last.variables == {"input": AT_CHUNK}

    await ActorsAPI(graphql).list_connection(first=5, filter=inputs.ActorFilterInput(uuid=UUID))
    assert api.last.variables == {"first": 5, "filter": {"uuid": UUID}}


async def test_state_blobs_stay_base64_both_ways(api: MockApi, graphql: AsyncGraphQLClient) -> None:
    blob = encode_base64(b"\x00\xffsave")
    api.reply_with_root({"appId": "42", "state": blob})
    row = await StateAPI(graphql).update(inputs.CreateUserAppStateInput(app_id="42", state=blob))
    assert api.last.variables == {"input": {"appId": "42", "state": blob}}
    assert row["state"] == blob
    assert decode_base64(row["state"]) == b"\x00\xffsave"


async def test_am_i_host_is_a_bool(api: MockApi, graphql: AsyncGraphQLClient) -> None:
    api.reply_with_root(False)
    assert await HostAPI(graphql).am_i_host(42) is False


@pytest.mark.parametrize(
    "call",
    [
        lambda graphql: HostAPI(graphql).get("app-42"),
        lambda graphql: GameAppsAPI(graphql).user_permissions(42, 5, "7.0"),
        lambda graphql: AvatarsAPI(graphql).app_states(42, ["8", "nine"]),
        lambda graphql: VoxelsAPI(graphql).history(42, user_id="me"),
    ],
    ids=["host.get", "game_apps.user_permissions", "avatars.app_states", "voxels.history"],
)
async def test_bigint_arguments_are_refused_before_sending(
    api: MockApi,
    graphql: AsyncGraphQLClient,
    call: Callable[[AsyncGraphQLClient], Awaitable[Any]],
) -> None:
    with pytest.raises(CrowdyProtocolError, match="not a decimal BigInt"):
        await call(graphql)
    assert api.sent == []


# ---- recorded edits: the count and the delete (Application API v2.95.0) ----

BOX = {"lowChunk": {"x": "-1", "y": "0", "z": "-1"}, "highChunk": {"x": "1", "y": "0", "z": "1"}}


async def test_delete_sends_dry_run_exactly_as_it_is_given(
    api: MockApi, graphql: AsyncGraphQLClient
) -> None:
    voxels = VoxelsAPI(graphql)
    api.reply_with_root({"dryRun": True, "edits": "40", "chunks": 9, "complete": True})

    # Left out, nothing is sent for it: the API's own default is a dry run.
    answer = await voxels.delete({"appId": "42", **BOX})
    assert api.last.variables == {"input": {"appId": "42", **BOX}}
    assert "dryRun" not in api.last.variables["input"]
    assert answer == {"dryRun": True, "edits": "40", "chunks": 9, "complete": True}

    await voxels.delete({"appId": "42", **BOX, "dryRun": True})
    assert api.last.variables["input"]["dryRun"] is True
    await voxels.delete({"appId": "42", **BOX, "dryRun": False})
    assert api.last.variables["input"]["dryRun"] is False

    # The input struct has no default for it: the caller says which.
    with pytest.raises(TypeError):
        inputs.DeleteVoxelUpdatesInput(app_id="42", everything=True)  # type: ignore[call-arg]
    await voxels.delete(
        inputs.DeleteVoxelUpdatesInput(
            app_id="42",
            from_="2026-12-01T00:00:00Z",
            to="2026-12-01T06:00:00Z",
            dry_run=True,
        )
    )
    assert api.last.variables == {
        "input": {
            "appId": "42",
            "from": "2026-12-01T00:00:00Z",
            "to": "2026-12-01T06:00:00Z",
            "dryRun": True,
        }
    }


async def test_count_takes_the_selection_struct(api: MockApi, graphql: AsyncGraphQLClient) -> None:
    api.reply_with_root(COUNTED)
    counted = await VoxelsAPI(graphql).count(
        inputs.VoxelUpdateSelectionInput(
            app_id="42",
            low_chunk=inputs.ChunkCoordinatesInput(x="-1", y="0", z="-1"),
            high_chunk=inputs.ChunkCoordinatesInput(x="1", y="0", z="1"),
        )
    )
    assert api.last.variables == {"input": {"appId": "42", **BOX}}
    assert counted == {"edits": "1204", "chunks": 37}  # edits is a BigInt: a string


def answers_in_turn(api: MockApi, answers: list[dict[str, Any]]) -> None:
    left = list(answers)
    api.responder = lambda sent: {"data": {"deleteVoxelUpdates": left.pop(0)}}


async def test_delete_until_complete_repeats_the_same_input_and_sums(
    api: MockApi, graphql: AsyncGraphQLClient
) -> None:
    answers_in_turn(
        api,
        [
            {"dryRun": False, "edits": "9007199254740993", "chunks": 2048, "complete": False},
            {"dryRun": False, "edits": "5000", "chunks": 700, "complete": False},
            {"dryRun": False, "edits": "7", "chunks": 1, "complete": True},
        ],
    )
    selection = {"appId": "42", "everything": True, "dryRun": False}
    done = await VoxelsAPI(graphql).delete_until_complete(selection)
    assert done == VoxelUpdatesDeletion(
        dry_run=False, edits=9007199254740993 + 5007, chunks=2749, calls=3, complete=True
    )
    assert isinstance(done.edits, int)
    assert [sent.operation_name for sent in api.sent] == ["DeleteVoxelUpdates"] * 3
    assert [sent.variables for sent in api.sent] == [{"input": selection}] * 3


async def test_delete_until_complete_sends_the_selection_as_it_was_when_it_was_called(
    api: MockApi, graphql: AsyncGraphQLClient
) -> None:
    low = {"x": "-1", "y": "0", "z": "-1"}
    selection: dict[str, Any] = {
        "appId": "42",
        "lowChunk": low,
        "highChunk": {"x": "1", "y": "0", "z": "1"},
        "dryRun": False,
    }
    asked = {"appId": "42", **BOX, "dryRun": False}
    calls = 0

    def responder(sent: Any) -> Any:
        nonlocal calls
        calls += 1
        # The caller changes its mapping, and a chunk object inside it, while a call is out.
        selection["everything"] = True
        selection.pop("lowChunk", None)
        low["x"] = "-1000"
        answer = {"dryRun": False, "edits": "5", "chunks": 1, "complete": calls == 3}
        return {"data": {"deleteVoxelUpdates": answer}}

    api.responder = responder
    done = await VoxelsAPI(graphql).delete_until_complete(selection)
    assert done.calls == 3
    assert [sent.variables for sent in api.sent] == [{"input": asked}] * 3

    # The input struct, and the chunk structs in it, are copied the same way.
    calls = 0
    struct = inputs.DeleteVoxelUpdatesInput(
        app_id="42",
        low_chunk=inputs.ChunkCoordinatesInput(x="-1", y="0", z="-1"),
        high_chunk=inputs.ChunkCoordinatesInput(x="1", y="0", z="1"),
        dry_run=False,
    )

    def mutating(sent: Any) -> Any:
        nonlocal calls
        calls += 1
        struct.dry_run = True
        struct.low_chunk.x = "-1000"  # type: ignore[union-attr]
        answer = {"dryRun": False, "edits": "5", "chunks": 1, "complete": calls == 2}
        return {"data": {"deleteVoxelUpdates": answer}}

    api.sent.clear()
    api.responder = mutating
    await VoxelsAPI(graphql).delete_until_complete(struct)
    assert [sent.variables for sent in api.sent] == [{"input": asked}] * 2


async def test_delete_until_complete_stops_at_max_calls_and_says_it_is_not_complete(
    api: MockApi, graphql: AsyncGraphQLClient
) -> None:
    api.reply_with_root({"dryRun": False, "edits": "5000", "chunks": 10, "complete": False})
    selection = {"appId": "42", **BOX, "dryRun": False}
    voxels = VoxelsAPI(graphql)
    done = await voxels.delete_until_complete(selection, max_calls=4)
    assert done == VoxelUpdatesDeletion(
        dry_run=False, edits=20_000, chunks=40, calls=4, complete=False
    )
    assert len(api.sent) == 4
    # Left at its default, it is bounded too.
    assert VOXEL_UPDATES_DELETE_MAX_CALLS == 40
    assert (await voxels.delete_until_complete(selection)).calls == 40


async def test_delete_until_complete_is_a_dry_run_unless_the_input_says_otherwise(
    api: MockApi, graphql: AsyncGraphQLClient
) -> None:
    api.reply_with_root({"dryRun": True, "edits": "40", "chunks": 9, "complete": True})
    done = await VoxelsAPI(graphql).delete_until_complete({"appId": "42", "everything": True})
    assert done == VoxelUpdatesDeletion(dry_run=True, edits=40, chunks=9, calls=1, complete=True)
    assert api.sent[0].variables == {"input": {"appId": "42", "everything": True}}
    assert len(api.sent) == 1


@pytest.mark.parametrize("max_calls", [0, -1, 1.5, True, "3", None])
async def test_delete_until_complete_refuses_a_bad_max_calls_before_any_request(
    api: MockApi, graphql: AsyncGraphQLClient, max_calls: Any
) -> None:
    with pytest.raises(ValueError, match="a whole number of 1 or more"):
        await VoxelsAPI(graphql).delete_until_complete(
            {"appId": "42", "everything": True, "dryRun": False}, max_calls=max_calls
        )
    assert api.sent == []


async def test_a_failed_call_stops_delete_until_complete(
    api: MockApi, graphql: AsyncGraphQLClient
) -> None:
    calls = 0

    def responder(sent: Any) -> Any:
        nonlocal calls
        calls += 1
        if calls == 2:
            return {"errors": [{"message": "no", "extensions": {"code": "FORBIDDEN"}}]}
        return {
            "data": {
                "deleteVoxelUpdates": {
                    "dryRun": False,
                    "edits": "5000",
                    "chunks": 3,
                    "complete": False,
                }
            }
        }

    api.responder = responder
    with pytest.raises(CrowdyGraphQLError) as raised:
        await VoxelsAPI(graphql).delete_until_complete(
            {"appId": "42", "everything": True, "dryRun": False}
        )
    assert raised.value.code == "FORBIDDEN"
    assert calls == 2


def test_the_blocking_client_counts_and_deletes(api: MockApi) -> None:
    client = CrowdyClient(
        http_url="https://ck.example.test",
        http_client=httpx.Client(transport=httpx.MockTransport(api.handler)),
    )
    api.reply_with_root(COUNTED)
    assert client.voxels.count({"appId": "42"}) == COUNTED
    answers_in_turn(
        api,
        [
            {"dryRun": False, "edits": "5000", "chunks": 4, "complete": False},
            {"dryRun": False, "edits": "12", "chunks": 1, "complete": True},
        ],
    )
    done = client.voxels.delete_until_complete({"appId": "42", "everything": True, "dryRun": False})
    # One class in both clients.
    assert done == VoxelUpdatesDeletion(dry_run=False, edits=5012, chunks=5, calls=2, complete=True)
    client.close()


def test_the_new_voxel_names_are_package_names() -> None:
    for name in ("VOXEL_UPDATES_DELETE_MAX_CALLS", "VoxelUpdatesDeletion"):
        assert name in crowdypy.__all__, name
    assert crowdypy.VoxelUpdatesDeletion is VoxelUpdatesDeletion
