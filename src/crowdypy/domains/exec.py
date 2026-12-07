"""ck-exec, the hub-and-spoke execution service (``client.exec``), a dev-tier preview.

An app's code runs as **hubs** (stateful nodes, one per key, one handler at a time) and
**spokes** (stateless, replicated) on execution hosts, built from ``ckx-sdk`` crates for
``wasm32-unknown-unknown``. A player reaches any node of the app through one host's gateway:
:meth:`ExecAPI.endpoint` asks the Game API for that host and a connect token, valid for about
a minute, with the app-scoped token of the app as the session token.

:class:`ExecAPI` also builds and deploys an app's nodes (and the starter packs), operates
them (logs, instances, versions, rollback, the kill switch, developer endpoints), and runs
players' mods on the grids they own, with their CLIENT halves: client-side WASM built from a
``crowdy-client-sdk`` crate, which :meth:`ExecAPI.mod_client_artifact_bytes` fetches and
refuses unless its bytes, ABI and capability summary check out.
"""

from __future__ import annotations

import builtins  # ExecModClientArtifactBytes.bytes shadows the builtin in its annotations
import hashlib
import json
import re
import time
from collections.abc import Mapping, Sequence
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Final, Literal, NamedTuple, TypeGuard
from urllib.parse import urlsplit

import msgspec

from crowdypy._default_origin import CROWDY_DEFAULT_HTTP_ORIGIN
from crowdypy._dropped_read import dropped_read_wait_ms, is_dropped_read
from crowdypy._generated import operations as ops
from crowdypy._generated.enums import ExecModScope
from crowdypy._server_only import assert_organization_server
from crowdypy.domains._base import Domain, omit_none, sleep
from crowdypy.errors import (
    MAX_RETRY_AFTER_WAIT_MS,
    CrowdyError,
    CrowdyProtocolError,
    retry_wait_ms,
)
from crowdypy.estate import same_estate_hosts, why_host_not_plain
from crowdypy.utils import bigint, decode_base64, encode_base64, redacted_rich_repr

if TYPE_CHECKING:
    from crowdypy.exec_gateway import AsyncExecConnection

__all__ = [
    "EXEC_CLIENT_ABI_IMPORTS",
    "EXEC_CLIENT_ABI_VERSION",
    "EXEC_PASS_INVALID",
    "EXEC_PASS_REQUIRED",
    "EXEC_START_FAILED",
    "EXEC_STATUSES",
    "CrowdyExecError",
    "ExecAPI",
    "ExecAppStatus",
    "ExecBuild",
    "ExecBuildArtifact",
    "ExecCallAsPolicy",
    "ExecCrate",
    "ExecDeployResult",
    "ExecEndpoint",
    "ExecEndpointStat",
    "ExecGridClientMod",
    "ExecHeldBack",
    "ExecHeldBackInstance",
    "ExecInstance",
    "ExecLogLine",
    "ExecMod",
    "ExecModClient",
    "ExecModClientArtifact",
    "ExecModClientArtifactBytes",
    "ExecModListing",
    "ExecModScope",
    "ExecModSwitch",
    "ExecRestartResult",
    "ExecSourceFile",
    "ExecStarter",
    "ExecStarterPack",
    "ExecStatus",
    "ExecVersion",
    "OrgComputeCeiling",
    "exec_gateway_refusal",
    "exec_mod_type",
    "exec_status",
    "is_name_list",
]

ExecStatus = Literal[
    "Ok",
    "AppError",
    "Busy",
    "Moved",
    "NotFound",
    "DeadlineExceeded",
    "Denied",
    "RateLimited",
    "Unavailable",
    "Internal",
    "Trapped",
    "BadRequest",
    "AppPaused",
    "AppDisabled",
    "TypeDisabled",
    "Unknown",
]

#: Call statuses as the gateway sends them, by wire value.
EXEC_STATUSES: Final[tuple[ExecStatus, ...]] = (
    "Ok",
    "AppError",
    "Busy",
    "Moved",
    "NotFound",
    "DeadlineExceeded",
    "Denied",
    "RateLimited",
    "Unavailable",
    "Internal",
    "Trapped",
    "BadRequest",
    "AppPaused",
    "AppDisabled",
    "TypeDisabled",
)

#: The CLIENT ABI version this SDK runs (crowdy-client-sdk ``ABI_VERSION``).
EXEC_CLIENT_ABI_VERSION: Final = 0

#: Every import a ck-exec CLIENT half may have (CLIENT ABI 0), by module.
EXEC_CLIENT_ABI_IMPORTS: Final[Mapping[str, tuple[str, ...]]] = MappingProxyType(
    {
        "ck": ("log", "now_ms", "state_get", "state_set", "host_call"),
        "wasi_snapshot_preview1": ("random_get",),
    }
)

_RETRYABLE: Final[frozenset[ExecStatus]] = frozenset(
    {"Busy", "Moved", "Unavailable", "RateLimited"}
)
_RETRY_IN = re.compile(r"retry in ([0-9]+) ms")


def exec_status(value: int) -> ExecStatus:
    """The status name for a wire value; ``Unknown`` for one this SDK does not know."""
    return EXEC_STATUSES[value] if 0 <= value < len(EXEC_STATUSES) else "Unknown"


def exec_mod_type(name: str) -> str:
    """The node type players call a mod by: ``mod:<name>``, keyed by its grid id."""
    return f"mod:{name}"


def is_name_list(value: object) -> TypeGuard[list[str]]:
    """A list of strings, as a capability summary's ``hostFunctions`` must be."""
    return isinstance(value, list) and all(isinstance(name, str) for name in value)


#: How a ``Denied`` reply's text starts, before ``": "``, when a call for a player needs the
#: player's pass.
EXEC_PASS_REQUIRED: Final = "PASS_REQUIRED"
#: How a ``Denied`` reply's text starts, before ``": "``, when a pass that was shown was not
#: taken.
EXEC_PASS_INVALID: Final = "PASS_INVALID"
#: How an ``Unavailable`` reply starts, before ``": "``, when the hub called did not start
#: because its own code failed its start (ck-exec 0.28.0): its ``spawn`` or ``load``
#: returned an error, trapped, ran out of fuel or time, or its module could not be loaded.
#: The reason follows the colon, and may change: match the code.
EXEC_START_FAILED: Final = "START_FAILED"


def _retry_in_ms(digits: str) -> int:
    """A gateway's "retry in N ms" as the SDK waits on it. Past the ceiling the digits only
    say "longer", so a number too long to read is the ceiling."""
    if len(digits) > 12:
        return MAX_RETRY_AFTER_WAIT_MS
    return int(retry_wait_ms(int(digits)))


class CrowdyExecError(CrowdyError):
    """A call, subscription or connection that ck-exec refused or could not complete.

    ``status`` is the platform's (``AppError`` carries the handler's own message);
    ``retryable`` says whether trying again later can succeed.

    The SDK never retries a ``Busy`` reply. A gateway refuses a player's call over its limit
    (120 calls per 10 s per player and app on a host) as ``Busy`` with a message starting
    ``rate limited``: ``rate_limited`` is then true and ``retry_after_ms`` says how long to
    wait. Calling again sooner is refused again and does not shorten the wait.

    One ``Unavailable`` is the app's own and is not worth calling again at once (ck-exec
    0.28.0): ``start_failed``, a hub whose start failed in its own code and that the
    platform is holding back. Every other ``Unavailable`` is the platform's (a hub being
    placed, an app at its limit, no host, a connection that closed) and is worth calling
    again shortly.
    """

    def __init__(
        self, status: ExecStatus, message: str, cause: BaseException | object | None = None
    ) -> None:
        super().__init__(f"{status}: {message}", cause=cause)
        self.status: ExecStatus = status
        self.retryable: bool = status in _RETRYABLE
        #: The caller's call limit refused it (``Busy`` "rate limited ...", or ``RateLimited``).
        self.rate_limited: bool = status == "RateLimited" or (
            status == "Busy" and message.startswith("rate limited")
        )
        retry_in = _RETRY_IN.search(message) if self.rate_limited else None
        #: How long to wait before calling again, when the refusal says (``retry in N ms``):
        #: never below 0 or above ``MAX_RETRY_AFTER_WAIT_MS`` (30 s), whatever the gateway's
        #: text said.
        self.retry_after_ms: int | None = _retry_in_ms(retry_in.group(1)) if retry_in else None
        #: ``Unavailable`` with a message that starts ``START_FAILED: `` (0.44.0, ck-exec
        #: 0.28.0): the hub called did not start because its own start failed, in the app's
        #: code or its saved state, and the platform is holding it back. **Calling again at
        #: once does not help:** no start is tried before the hold ends, and each failed
        #: start makes the hold longer. It starts again once its code or its saved state
        #: lets it: deploying a version that changes the node type, or
        #: ``exec.restart_type``, ends the hold at once. ``exec.status(app_id).held_back``
        #: and ``exec.instances(app_id, held_back=True)`` say which hubs are held back,
        #: why, and when each is tried next (``next_start_at``).
        #:
        #: The message after the code says why, and may change. ``retryable`` stays true,
        #: as for every ``Unavailable``: a later call can succeed once the hub starts. The
        #: SDK itself never sends a call again for this refusal.
        self.start_failed: bool = status == "Unavailable" and message.startswith(
            f"{EXEC_START_FAILED}: "
        )
        self._reason = message

    def pass_required(self) -> bool:
        """The app takes a call for a player only with the player's pass (0.43.0, ck-exec
        0.27.0): a ``Denied`` reply whose text starts ``PASS_REQUIRED: ``. The connection has
        no live pass for the player a ``call_as`` named. Show the player's pass with
        ``vouch(player, pass_)``, then call again."""
        return self.status == "Denied" and self._reason.startswith(f"{EXEC_PASS_REQUIRED}: ")

    def pass_invalid(self) -> bool:
        """A pass was not taken (0.43.0, ck-exec 0.27.0): a ``Denied`` reply whose text
        starts ``PASS_INVALID: ``. The pass expired, or it is for another player, another app
        or another organization, or it is no pass at all. Showing the same pass again is
        refused again: get the player's current one."""
        return self.status == "Denied" and self._reason.startswith(f"{EXEC_PASS_INVALID}: ")


class ExecEndpoint(msgspec.Struct, rename="camel", frozen=True, kw_only=True):
    """Where to dial an execution host's gateway, and the token to dial it with.

    Its repr never shows the token.
    """

    gateway_url: str
    #: The connect token, bound to the caller, the app and ``host``.
    token: str
    host: str
    #: When the token expires, about a minute after it was issued.
    expires_at: str | None = None

    def __repr__(self) -> str:
        return (
            f"ExecEndpoint(gateway_url={self.gateway_url!r}, host={self.host!r}, "
            f"expires_at={self.expires_at!r}, token=<redacted>)"
        )

    def __rich_repr__(self) -> list[tuple[str, Any]]:
        return redacted_rich_repr(self, ("token",))


class ExecLogLine(msgspec.Struct, rename="camel", frozen=True, kw_only=True):
    """One log line of an app's instances: a line its code logged (``ctx.log``), or one the
    platform wrote about an instance (ck-exec 0.28.0: an error line starting
    ``START_FAILED: `` when an instance's start fails in the app's own code, at the first
    failure and then now and then while it keeps failing; an info line when it starts
    again; an error line for a crash loop; a warning when a start or a snapshot used most
    of its fuel). A platform line carries the instance's node type and key and no flow.
    ``level`` is 0 error, 1 warn, 2 info, 3 debug.

    ``flow`` is the call it was written in (32 lowercase hex digits, shared by everything
    that call caused, on any host), or ``None`` outside a call; pass it as ``flow`` to
    :meth:`ExecAPI.logs` to follow it.
    """

    id: str
    node_type: str
    key: str
    level: int
    host: str
    at: str
    text: str
    flow: str | None = None


class ExecInstance(msgspec.Struct, rename="camel", frozen=True, kw_only=True):
    """An instance the execution manager has placed.

    ``orphaned`` is true when its node type is not in the app's active version: a deploy
    or a rollback dropped the type and stopped the instance, which keeps its saved state
    for a version that deploys the type again. It is ``None`` from a manager older than
    ck-exec 0.19.

    **Held back (0.44.0, Application API v2.97.0, ck-exec 0.28.0).** ``held_back`` is why
    the platform is holding the instance back, or ``None`` when it is not: its start
    failed, or it crashes in a loop. A reason that starts ``START_FAILED: `` is a start
    that failed in the app's own code or saved state; its callers are answered
    ``Unavailable`` with that reason (:attr:`CrowdyExecError.start_failed`). With it:
    ``held_back_since`` (since when it has been failing), ``start_failures`` (how many
    starts of it failed in a row in the app's own code; 0 for an instance that starts),
    ``next_start_at`` (the earliest time its next start is tried, when something next asks
    for it; a deploy that changes the node type, or :meth:`ExecAPI.restart_type`, ends the
    wait) and ``erasures_waiting`` (how many deleted players' erasures wait on it; they
    stay open until it starts).

    **What a start and a snapshot cost.** ``last_start_fuel`` is the fuel its last start
    used, and ``last_start_fuel_limit`` the fuel that start was given: a start that needs
    more than it is given fails. ``last_snapshot_fuel`` is the fuel its last stored
    snapshot took, which has ``fuel_per_call`` to spend, and ``last_snapshot_bytes`` the
    size of the snapshot its next start loads. Each of these fields is ``None`` from a
    manager older than ck-exec 0.28, and the fuel figures are ``None`` until the instance
    has started, or stored a snapshot, since the execution manager last changed leader.
    """

    instance_id: str
    node_type: str
    key: str
    kind: str
    phase: str
    host: str | None = None
    epoch: int
    since_ms: float
    held_back: str | None = None
    held_back_since: str | None = None
    start_failures: int | None = None
    next_start_at: str | None = None
    erasures_waiting: int | None = None
    last_start_fuel: float | None = None
    last_start_fuel_limit: float | None = None
    last_snapshot_fuel: float | None = None
    last_snapshot_bytes: int | None = None
    fuel_per_call: float | None = None
    orphaned: bool | None = None


class ExecVersion(msgspec.Struct, rename="camel", frozen=True, kw_only=True):
    """A deployed version: ``manifest`` is ``manifest_json`` parsed.

    Both are ``None`` when the version's row is gone.
    """

    version: int
    created_by: str | None = None
    created_at: str
    types: int
    active: bool
    manifest_json: str | None = None
    manifest: dict[str, Any] | None = None


class ExecEndpointStat(msgspec.Struct, rename="camel", frozen=True, kw_only=True):
    """Calls to one endpoint (a node type's ``method``) over a window, by outcome.

    ``busy`` includes calls refused by the caller's call limit; the latencies are over
    ``timed_calls`` and ``None`` when none was timed.
    """

    node_type: str
    method: str
    calls: float
    app_errors: float
    busy: float
    denied: float
    deadline_exceeded: float
    other_errors: float
    timed_calls: float
    latency_ms_avg: float | None = None
    latency_ms_max: float | None = None
    first_minute: str
    last_minute: str


class ExecHeldBackInstance(msgspec.Struct, rename="camel", frozen=True, kw_only=True):
    """One instance the platform is holding back, as :class:`ExecHeldBack` lists it."""

    instance_id: str
    node_type: str
    key: str
    #: Why, as :attr:`ExecInstance.held_back` says it.
    reason: str | None = None
    #: Since when it has been failing.
    since: str | None = None
    start_failures: int | None = None
    #: The earliest time its next start is tried.
    next_start_at: str | None = None


class ExecHeldBack(msgspec.Struct, rename="camel", frozen=True, kw_only=True):
    """The instances of an app that the platform is holding back because their start failed
    or they crash in a loop (:attr:`ExecAppStatus.held_back`). :meth:`ExecAPI.instances`
    with ``held_back=True`` lists every one."""

    #: How many are held back now.
    count: int
    #: How many deleted players' erasures wait on one of them.
    erasures_waiting: int | None = None
    #: The first few of them.
    instances: list[ExecHeldBackInstance] = []


class ExecAppStatus(msgspec.Struct, rename="camel", frozen=True, kw_only=True):
    """An app's active version, kill switches, pause and placement limits in this datacenter.

    ``budget_paused`` is true while the app's runtime gate is not active or it is over its
    compute budget, and ``budget_pause_reason`` says which (``insufficient_funds``,
    ``spend_cap``, ``subscription_lapsed`` or ``compute_budget``). ``max_instances`` and
    ``max_reserved_mb`` are the app's limits (``None``: the manager's default, no memory
    limit); ``instance_limit`` is the instance limit in force, and ``instances`` /
    ``reserved_mb`` what is placed now, mods included (``None`` from a manager older than
    ck-exec 0.15).

    ``held_back`` (0.44.0, Application API v2.97.0, ck-exec 0.28.0) is on the answer of
    :meth:`ExecAPI.status` alone: the instances the platform is holding back
    (:class:`ExecHeldBack`). A ``count`` of 0 means none is. It is ``None`` from a manager
    older than ck-exec 0.28, and on the answers of :meth:`ExecAPI.activate_version` and
    :meth:`ExecAPI.set_enabled`, which do not ask for it.
    """

    active_version: int | None = None
    disabled: bool
    disabled_types: list[str]
    budget_paused: bool
    budget_pause_reason: str | None = None
    max_instances: int | None = None
    max_reserved_mb: int | None = None
    instance_limit: int | None = None
    instances: int | None = None
    reserved_mb: int | None = None
    held_back: ExecHeldBack | None = None


class ExecCallAsPolicy(msgspec.Struct, rename="camel", frozen=True, kw_only=True):
    """An app's choice of whether a hub call a game server makes for a player needs that
    player's pass (:meth:`ExecAPI.call_as_policy`)."""

    app_id: str
    #: True when a ``call_as`` passes only for a player whose pass the server has shown on
    #: its connection (``vouch``). False for an app that has not chosen, and for an app with
    #: no hubs deployed.
    requires_pass: bool


class OrgComputeCeiling(msgspec.Struct, rename="camel", frozen=True, kw_only=True):
    """What each of an organization's apps may run of compute modules in one datacenter once
    the organization is funded: ``max_instances`` placed at once and ``max_reserved_mb`` of
    memory they reserve (each instance reserves its type's memory limit times its copies).

    ``operator_set`` is true when a Crowded Kingdoms operator set them for this organization,
    with ``reason`` and ``updated_at``; otherwise they are the platform's defaults
    (``default_max_instances``, ``default_max_reserved_mb``). While ``funded`` is false the
    organization's apps keep the free tier limits whatever this says:
    :meth:`ExecAPI.status` reports what an app has now.
    """

    org_id: str
    max_instances: int
    max_reserved_mb: int
    operator_set: bool
    funded: bool
    default_max_instances: int
    default_max_reserved_mb: int
    reason: str | None = None
    updated_at: str | None = None


class ExecRestartResult(msgspec.Struct, rename="camel", frozen=True, kw_only=True):
    """What :meth:`ExecAPI.restart_type` did: the node type, and how many running instances
    it persisted and stopped (0 when none ran)."""

    node_type: str
    stopped: int


class ExecSourceFile(msgspec.Struct, rename="camel", frozen=True, kw_only=True):
    """One file of a crate: its path (``Cargo.toml``, ``src/lib.rs``, ...) and content."""

    path: str
    content: str


class ExecCrate(msgspec.Struct, rename="camel", frozen=True, kw_only=True):
    """One crate to build: its files by path, or as a list."""

    name: str
    files: dict[str, str] | list[ExecSourceFile]


class ExecStudioSource(msgspec.Struct, rename="camel", frozen=True, kw_only=True):
    """The Crowdy Studio project and saved revision a mod build is made from (ck-api v2.73.0).

    A project of yours in the app, at a revision it has reached (``revision`` is the project's).
    The build reports it back, and so do the mod version and the CLIENT half deployed from it.
    """

    project_id: str
    revision: str


class ExecStarter(msgspec.Struct, rename="camel", frozen=True, kw_only=True):
    """A starter crate, with its files ready for :meth:`ExecAPI.build`."""

    crate: str
    node_type: str
    description: str
    files: list[ExecSourceFile]


class ExecStarterPack(msgspec.Struct, rename="camel", frozen=True, kw_only=True):
    """The starter crates, and the manifest that deploys them as one app.

    The manifest's types name their crates, for :meth:`ExecAPI.deploy` with the build's id.
    """

    manifest: dict[str, Any]
    starters: list[ExecStarter]


class ExecBuildArtifact(msgspec.Struct, rename="camel", frozen=True, kw_only=True):
    """One module of a build.

    A CLIENT build's carries its capability summary (``capability_summary``, parsed), the
    hash visitors consent to and its tick interval; a ck-exec module's are ``None``.
    """

    crate: str
    digest: str
    size_bytes: int
    capability_summary_json: str | None = None
    capability_hash: str | None = None
    tick_interval_ms: int | None = None
    capability_summary: dict[str, Any] | None = None


class ExecBuild(msgspec.Struct, rename="camel", frozen=True, kw_only=True):
    """A build, its log and one module per crate.

    ``status`` is ``queued``, ``building``, ``succeeded`` or ``failed``; ``kind`` is ``exec``
    for ck-exec modules and ``client`` for the CLIENT half of a mod. ``sdk_version`` is the
    ``ckx-sdk`` version the platform compiled against (``crowdy-client-sdk``'s for a CLIENT
    half), whatever version the crate names; ``None`` until the build starts (ck-api v2.40.2).
    """

    build_id: str
    status: str
    kind: str
    log: str | None = None
    sdk_version: str | None = None
    created_at: str
    started_at: str | None = None
    finished_at: str | None = None
    artifacts: list[ExecBuildArtifact]
    #: The Studio project and revision the build named (``studio``); ``None`` when it named none.
    studio_project_id: str | None = None
    studio_revision: str | None = None


class ExecMod(msgspec.Struct, rename="camel", frozen=True, kw_only=True):
    """A mod: a player's code on a grid they own.

    Players in the grid call it as the node type ``mod:<name>`` (:func:`exec_mod_type`)
    keyed by the grid id. It runs as its owner while ``enabled`` and ``blocked`` is ``None``.
    """

    mod_id: str
    grid_id: str
    name: str
    owner_id: str
    version: int
    digest: str
    enabled: bool
    listing_id: str | None = None
    blocked: str | None = None
    running: bool
    updated_at: str
    #: The Studio project and revision this version was deployed from; ``None`` for an
    #: install, a build that named none, or a version deployed before ck-api v2.73.0.
    studio_project_id: str | None = None
    studio_revision: str | None = None


class ExecModListing(msgspec.Struct, rename="camel", frozen=True, kw_only=True):
    """A published mod other grid owners may install (no payments).

    The ``client_*`` fields describe the CLIENT half it had when published (``None``
    without one), which an install attaches to the installer's mod;
    ``client_capability_summary`` is that summary parsed, for an installer to review first.
    """

    listing_id: str
    title: str
    description: str | None = None
    publisher_id: str
    source_mod_id: str
    source_version: int
    digest: str
    installs: int
    client_digest: str | None = None
    client_capability_summary_json: str | None = None
    client_capability_hash: str | None = None
    client_tick_interval_ms: int | None = None
    created_at: str
    delisted_at: str | None = None
    client_capability_summary: dict[str, Any] | None = None


class ExecModSwitch(msgspec.Struct, rename="camel", frozen=True, kw_only=True):
    """A rung of the app's mods kill ladder that is off; ``scope`` is an :class:`ExecModScope`."""

    scope: str
    target: str
    reason: str | None = None
    created_by: str | None = None
    created_at: str


class ExecModClient(msgspec.Struct, rename="camel", frozen=True, kw_only=True):
    """The CLIENT half attached to a mod.

    The mod's grid serves it to visitors who consent to its ``capability_hash`` or trust its
    author; ``capability_summary`` is ``capability_summary_json`` parsed.
    """

    mod_id: str
    grid_id: str
    name: str
    owner_id: str
    client_version: int
    digest: str
    size_bytes: int
    capability_summary_json: str
    capability_hash: str
    tick_interval_ms: int
    updated_at: str
    #: The Studio project and revision its build named; ``None`` when it named none.
    studio_project_id: str | None = None
    studio_revision: str | None = None
    capability_summary: dict[str, Any] | None = None


class ExecGridClientMod(msgspec.Struct, rename="camel", frozen=True, kw_only=True):
    """A CLIENT half a grid serves, with the caller's consent and trust in its author.

    ``capability_summary`` and ``author_capability_summary`` are the two JSON fields parsed
    (``None`` when they do not parse); the author's is the union a one-per-author trust
    prompt shows.
    """

    mod_id: str
    name: str
    grid_id: str
    author_id: str
    listing_id: str | None = None
    client_version: int
    digest: str
    capability_summary_json: str
    capability_hash: str
    tick_interval_ms: int
    caller_consented: bool
    author_capability_summary_json: str
    author_capability_hash: str
    caller_trusts_author: bool
    updated_at: str
    capability_summary: dict[str, Any] | None = None
    author_capability_summary: dict[str, Any] | None = None


class ExecModClientArtifact(msgspec.Struct, rename="camel", frozen=True, kw_only=True):
    """A served CLIENT half's module as the Game API returns it.

    ``wasm_base64`` is the module, ``digest`` what to check it against, and
    ``fuel_per_dispatch`` (a decimal string) the budget for its ``ck_fuel`` global. Its repr
    shows the module's length, not the module.
    """

    mod_id: str
    name: str
    grid_id: str
    client_version: int
    digest: str
    wasm_base64: str
    size_bytes: int
    capability_summary_json: str
    capability_hash: str
    tick_interval_ms: int
    fuel_per_dispatch: str
    abi_version: int
    capability_summary: dict[str, Any] | None = None

    def __repr__(self) -> str:
        return (
            f"ExecModClientArtifact(mod_id={self.mod_id!r}, name={self.name!r}, "
            f"client_version={self.client_version!r}, digest={self.digest!r}, "
            f"wasm_base64=<{len(self.wasm_base64)} chars>)"
        )


class ExecModClientArtifactBytes(msgspec.Struct, rename="camel", frozen=True, kw_only=True):
    """A CLIENT half's module, decoded and checked by :meth:`ExecAPI.mod_client_artifact_bytes`.

    Run it with ``digest`` as its identity, ``fuel_per_dispatch``, ``tick_interval_ms``, and
    only the host calls in ``capability_summary["hostFunctions"]``. Its repr shows the
    module's length, not the module.
    """

    mod_id: str
    #: The mod's name: its name on the grid event bus.
    name: str
    grid_id: str
    client_version: int
    #: The module; its SHA-256 is ``digest``.
    bytes: builtins.bytes
    #: SHA-256 of ``bytes``, lowercase hex.
    digest: str
    size_bytes: int
    #: Fuel for each dispatch (init, tick, invoke, event).
    fuel_per_dispatch: int
    #: How often to tick it, in milliseconds (16-1000).
    tick_interval_ms: int
    capability_summary_json: str
    #: What the player consented to; its ``hostFunctions`` bound the module's host calls.
    capability_summary: dict[str, Any]
    capability_hash: str
    abi_version: int

    def __repr__(self) -> str:
        return (
            f"ExecModClientArtifactBytes(mod_id={self.mod_id!r}, name={self.name!r}, "
            f"client_version={self.client_version!r}, digest={self.digest!r}, "
            f"bytes=<{len(self.bytes)} bytes>)"
        )


class ExecDeployResult(msgspec.Struct, rename="camel", frozen=True, kw_only=True):
    version: int


def _reject_constant(name: str) -> Any:
    raise ValueError(f"{name} is not JSON")


def _parse_object(text: str | None) -> dict[str, Any] | None:
    """A JSON-object field parsed: ``None`` when empty, not JSON, or not an object."""
    if not text:
        return None
    try:
        # As JSON.parse: NaN and Infinity are not JSON.
        parsed = json.loads(text, parse_constant=_reject_constant)
    except (ValueError, RecursionError):
        return None
    return parsed if isinstance(parsed, dict) else None


def _build(payload: Mapping[str, Any]) -> ExecBuild:
    artifacts = [
        {**artifact, "capabilitySummary": _parse_object(artifact.get("capabilitySummaryJson"))}
        for artifact in payload["artifacts"]
    ]
    return msgspec.convert({**payload, "artifacts": artifacts}, ExecBuild)


def _listing(payload: Mapping[str, Any]) -> ExecModListing:
    summary = _parse_object(payload.get("clientCapabilitySummaryJson"))
    return msgspec.convert({**payload, "clientCapabilitySummary": summary}, ExecModListing)


def _source_file(file: ExecSourceFile | Mapping[str, Any]) -> dict[str, Any]:
    if isinstance(file, ExecSourceFile):
        return {"path": file.path, "content": file.content}
    return dict(file)


def _crate_input(crate: ExecCrate | Mapping[str, Any]) -> dict[str, Any]:
    name, files = (
        (crate.name, crate.files)
        if isinstance(crate, ExecCrate)
        else (crate["name"], crate["files"])
    )
    if isinstance(files, Mapping):
        return {
            "name": name,
            "files": [{"path": path, "content": content} for path, content in files.items()],
        }
    return {"name": name, "files": [_source_file(file) for file in files]}


def _mod_build_variables(
    app_id: str | int,
    crate: ExecCrate | Mapping[str, Any],
    studio: ExecStudioSource | Mapping[str, Any] | None,
) -> dict[str, Any]:
    variables: dict[str, Any] = {"appId": bigint(app_id), "crate": _crate_input(crate)}
    if studio is not None:
        project_id, revision = (
            (studio.project_id, studio.revision)
            if isinstance(studio, ExecStudioSource)
            else (studio["projectId"], studio["revision"])
        )
        variables["studio"] = {"projectId": project_id, "revision": bigint(revision)}
    return variables


def _optional_bigint(value: str | int | None) -> str | None:
    return None if value is None else bigint(value)


class _Url(NamedTuple):
    scheme: str
    #: Lowercased, with an IPv6 address in brackets, as a browser's ``URL.hostname`` has it.
    host: str
    credentials: bool


_LOOPBACK_V4 = re.compile(r"127\.\d{1,3}\.\d{1,3}\.\d{1,3}")


def _parse_url(raw: str) -> _Url | None:
    try:
        parts = urlsplit(raw.strip())
        host = parts.hostname
        parts.port  # noqa: B018 -- a malformed port raises here, as the URL parser refuses it
    except ValueError:
        return None
    if not parts.scheme or not parts.netloc or not host:
        return None
    if ":" in host:
        host = f"[{host}]"
    return _Url(parts.scheme.lower(), host, bool(parts.username) or bool(parts.password))


def _is_loopback(host: str) -> bool:
    return (
        host == "localhost"
        or host.endswith(".localhost")
        or host == "[::1]"
        or _LOOPBACK_V4.fullmatch(host) is not None
    )


def _same_estate(a: _Url, b: _Url) -> bool:
    # One rule for every address a server names (crowdypy.estate): one host, or two DNS
    # names on one site; never two different IP addresses.
    return same_estate_hosts(a.host, b.host)


def _gateway_name(gateway_url: object) -> str:
    """A gateway URL as an error message may show it: its scheme, host and port, and nothing
    after them. The URL comes beside a connect token, so a URL that already carries
    ``?token=``, or the token passed in the URL's place, must not reach a message. What is not
    a URL is described by its length or its type."""
    if not isinstance(gateway_url, str):
        return f"a gateway URL of type {type(gateway_url).__name__}"
    try:
        parts = urlsplit(gateway_url)
        scheme, host, port = parts.scheme, parts.hostname, parts.port
    except ValueError:
        scheme, host, port = "", None, None
    if not scheme or not host:
        return f"a gateway URL that does not parse (a string of {len(gateway_url)} characters)"
    if ":" in host:
        host = f"[{host}]"
    return f"{scheme}://{host}{f':{port}' if port is not None else ''}"


def exec_gateway_refusal(game_api_url: str, gateway_url: str) -> str | None:
    """Why :meth:`ExecAPI.connect` would not dial ``gateway_url`` for a game API at
    ``game_api_url``, or ``None`` when it would.

    It dials a ``ws``/``wss`` URL without credentials (only ``wss`` under an ``https`` game
    API) on the estate of the game API or of this release's default origin, or a loopback
    gateway for a loopback game API; two IP addresses are one estate only when equal. The
    connect token goes nowhere else, whatever the game API answers.

    A gateway whose host or port has a percent sign or a character outside ASCII is refused,
    on any estate (0.42.1, :func:`crowdypy.estate.why_host_not_plain`, the check
    :func:`crowdypy.estate.why_not_follow` makes): the host is compared as it is written and
    never decoded. CrowdyJS needs no such case: its URL parser normalizes the host it
    compares.
    """
    gateway = _parse_url(gateway_url)
    if gateway is None:
        return "it is not an absolute URL"
    if gateway.scheme not in ("ws", "wss"):
        return f"{gateway.scheme}: is not a WebSocket scheme"
    if gateway.credentials:
        return "it carries credentials"
    # The same refusal crowdypy.estate.why_not_follow makes, by the same function (0.42.1):
    # the estate check below compares the gateway's host as it is written, and a WebSocket
    # client may decode a percent sign or convert a name outside ASCII before it dials. The
    # connect token rides in the query string to whatever is dialed.
    not_plain = why_host_not_plain(gateway_url)
    if not_plain is not None:
        return not_plain
    api = _parse_url(game_api_url)
    if api is None:
        # Described and never shown: a URL that is not absolute can still carry credentials.
        return f"the Application API URL is not absolute ({len(game_api_url)} characters)"
    if api.scheme == "https" and gateway.scheme != "wss":
        return "a game API on https: hands out wss: gateways only"
    if _same_estate(api, gateway):
        return None
    tier = _parse_url(CROWDY_DEFAULT_HTTP_ORIGIN)
    if tier is not None and _same_estate(tier, gateway):
        return None
    if _is_loopback(api.host) and _is_loopback(gateway.host):
        return None
    estates = (
        f"{api.host} and {tier.host}" if tier is not None and tier.host != api.host else api.host
    )
    return f"{gateway.host} is outside the estate of {estates}"


class ExecAPI(Domain):
    """ck-exec on the Application API: gateway endpoints for players, developers and an
    organization's game servers, building, deploying and operating an app's nodes, and
    players' mods with their CLIENT halves.
    """

    async def developer_endpoint(
        self, app_id: str | int, *, node_type: str | None = None, key: str | None = None
    ) -> ExecEndpoint:
        """A host and a developer connect token for ``app_id``, valid for about a minute.

        The session's calls arrive as ``Caller::Developer`` with your user id and may reach
        any node type, not only ``client`` ones. Requires the org ``manage_compute``
        permission and your own session token, not an app token.
        """
        payload = await self._request(
            ops.EXEC_CONNECT_AS_DEVELOPER,
            omit_none({"appId": bigint(app_id), "nodeType": node_type, "key": key}),
        )
        return msgspec.convert(payload, ExecEndpoint)

    async def connect_as_developer(
        self,
        app_id: str | int,
        *,
        node_type: str | None = None,
        key: str | None = None,
        **options: Any,
    ) -> AsyncExecConnection:
        """A gateway connection as the developer (see :meth:`developer_endpoint`); it redials
        with a fresh token whenever it reconnects."""
        from crowdypy.exec_gateway import AsyncExecConnection

        async def dial() -> ExecEndpoint:
            return self._checked(
                await self.developer_endpoint(app_id, node_type=node_type, key=key)
            )

        connection = AsyncExecConnection(dial, **options)
        await connection.connect()
        return connection

    async def server_endpoint(
        self, app_id: str | int, *, node_type: str | None = None, key: str | None = None
    ) -> ExecEndpoint:
        """A host and a server connect token for ``app_id`` (``execConnectAsServer``,
        Application API v2.89.0), valid for about a minute and for opening one socket: what
        ``AsyncExecConnection.open_as_server`` takes. With ``node_type`` (and ``key``) the
        connection lands on the host that runs that instance, placing it if needed.

        Takes the organization's org token (``cko_...``, scope ``fleet:session``) as this
        client's bearer, on a server the organization runs; an org token never goes to a
        player's device or into a browser page. The checks of ``fleet_sessions.open`` apply,
        and so do its refusals (``ORG_TOKEN_REQUIRED``, ``FORBIDDEN``,
        ``ORG_LEGAL_ACCEPTANCE_REQUIRED``, ``PLATFORM_BUSY`` with ``retryAfterMs``).
        """
        assert_organization_server("exec.server_endpoint")
        payload = await self._request(
            ops.EXEC_CONNECT_AS_SERVER,
            omit_none({"appId": bigint(app_id), "nodeType": node_type, "key": key}),
        )
        return msgspec.convert(payload, ExecEndpoint)

    async def connect_as_server(
        self,
        app_id: str | int,
        *,
        node_type: str | None = None,
        key: str | None = None,
        **options: Any,
    ) -> AsyncExecConnection:
        """Connect the organization's game server to the app's hubs as itself (ck-exec
        0.25.0): one connection for each game server. Its plain calls are the server's own
        (``Caller::Org { player: None }`` in a hub) and ``call_as`` makes a call for one of the
        organization's players. It may call and subscribe to any node type of the app, has its
        own budget of 2,000 calls a second, and a hub it places counts toward no player's
        limit. The same connection as :meth:`connect`: it dials only a gateway
        :func:`exec_gateway_refusal` passes, and reconnects with a fresh server connect token.

        Takes the organization's org token as this client's bearer, on a server the
        organization runs (see :meth:`server_endpoint`). The host closes the connection for
        good when the org token is revoked or fleet sessions are switched off
        (``on_access_ended``).
        """
        from crowdypy.exec_gateway import AsyncExecConnection

        assert_organization_server("exec.connect_as_server")

        async def dial() -> ExecEndpoint:
            return self._checked(await self.server_endpoint(app_id, node_type=node_type, key=key))

        connection = AsyncExecConnection(dial, **{**options, "server": True})
        await connection.connect()
        return connection

    async def logs(
        self,
        app_id: str | int,
        *,
        node_type: str | None = None,
        key: str | None = None,
        max_level: int | None = None,
        before: str | None = None,
        limit: int | None = None,
        flow: str | None = None,
    ) -> list[ExecLogLine]:
        """Guest log lines, newest first, kept for 24 hours.

        ``max_level`` is the least severe level included (0 errors only ... 3 everything, the
        default); ``before`` pages back from a line id; ``limit`` defaults to 100, at most
        500; ``flow`` (a line's ``flow``) follows one call through every hub and host.
        Requires ``view_compute_diagnostics``.
        """
        rows = await self._request(
            ops.EXEC_LOGS,
            omit_none(
                {
                    "appId": bigint(app_id),
                    "nodeType": node_type,
                    "key": key,
                    "maxLevel": max_level,
                    "before": before,
                    "limit": limit,
                    "flow": flow,
                }
            ),
        )
        return msgspec.convert(rows, list[ExecLogLine])

    async def instances(
        self,
        app_id: str | int,
        *,
        held_back: bool | None = None,
        node_type: str | None = None,
        key: str | None = None,
    ) -> list[ExecInstance]:
        """What the execution manager has placed for the app: its instances, each with its
        phase and host, whether the platform is holding it back and why, and what its last
        start and its last snapshot used of their fuel (:class:`ExecInstance`). Sorted by
        node type and key. Requires ``view_compute_diagnostics``.

        Without a filter it lists every instance. ``held_back=True`` lists only what is
        wrong: an instance whose start failed, or that crashes in a loop (``False``: only
        those the platform is not holding back). ``node_type`` (a type of the manifest, or
        a mod as ``mod:<name>``) and ``key`` (with ``node_type``, the one instance at that
        address; the root hub's key is the empty string) narrow it to one node type or one
        instance, so an app with thousands of instances is not read whole to find one.

        **From 0.44.0 it needs Application API v2.97.0,** with or without a filter: it
        selects the new fields, which an earlier API refuses (HTTP 400). The fields
        themselves need hub servers on ck-exec 0.28.0 and are ``None`` before it.
        """
        rows = await self._request(
            ops.EXEC_INSTANCES,
            omit_none(
                {
                    "appId": bigint(app_id),
                    "heldBack": held_back,
                    "nodeType": node_type,
                    "key": key,
                }
            ),
        )
        return msgspec.convert(rows, list[ExecInstance])

    async def versions(self, app_id: str | int) -> list[ExecVersion]:
        """The app's versions, newest first, with their manifests.

        Requires ``view_compute_diagnostics``.
        """
        rows: list[dict[str, Any]] = await self._request(
            ops.EXEC_VERSIONS, {"appId": bigint(app_id)}
        )
        return [
            msgspec.convert(
                {**row, "manifest": _parse_object(row.get("manifestJson"))}, ExecVersion
            )
            for row in rows
        ]

    async def endpoint_stats(
        self,
        app_id: str | int,
        *,
        node_type: str | None = None,
        since_minutes: int | None = None,
    ) -> list[ExecEndpointStat]:
        """Calls to each endpoint of the app's code by outcome, with latency, most called first.

        Over the last ``since_minutes`` (default 60, at most 10 080: 7 days); each host
        reports a minute once it ends. Requires ``view_compute_diagnostics``.
        """
        rows = await self._request(
            ops.EXEC_ENDPOINT_STATS,
            omit_none(
                {"appId": bigint(app_id), "nodeType": node_type, "sinceMinutes": since_minutes}
            ),
        )
        return msgspec.convert(rows, list[ExecEndpointStat])

    async def status(self, app_id: str | int) -> ExecAppStatus:
        """The active version and the switches, and ``held_back``: how many of the app's
        instances the platform is holding back because their start failed or they crash in
        a loop, with the first few (:class:`ExecHeldBack`). Read it at the start of a run:
        a hub that cannot start is down until its code or its saved state changes, and
        calling it again does not help. Requires ``view_compute_diagnostics``.

        **From 0.44.0 it needs Application API v2.97.0:** it selects ``heldBack``, which an
        earlier API refuses (HTTP 400). ``held_back`` is ``None`` from hub servers before
        ck-exec 0.28.0."""
        payload = await self._request(ops.EXEC_APP_STATUS, {"appId": bigint(app_id)})
        return msgspec.convert(payload, ExecAppStatus)

    async def org_compute_ceiling(self, org_id: str | int) -> OrgComputeCeiling:
        """The organization's compute ceiling: what each of its apps may run in one datacenter
        once it is funded, and whether an operator set it for this organization (0.41.0,
        Application API v2.88.0). Read-only: an operator changes it. Requires
        ``view_compute_diagnostics`` on the organization."""
        payload = await self._request(ops.ORG_COMPUTE_CEILING, {"orgId": bigint(org_id)})
        return msgspec.convert(payload, OrgComputeCeiling)

    async def call_as_policy(self, app_id: str | int) -> ExecCallAsPolicy:
        """Whether a hub call the organization's game server makes for a player
        (``call_as``) needs that player's pass (``execCallAsPolicy``; 0.43.0, Application
        API v2.96.0). ``requires_pass`` is false for an app that has not chosen, and for an
        app with no hubs deployed. Requires ``manage_apps`` on the app, with a person's
        session: an org token and an app token are refused."""
        payload = await self._request(ops.EXEC_CALL_AS_POLICY, {"appId": bigint(app_id)})
        return msgspec.convert(payload, ExecCallAsPolicy)

    async def set_call_as_policy(self, app_id: str | int, requires_pass: bool) -> ExecCallAsPolicy:
        """Choose whether a call-as needs the player's pass (``setExecCallAsPolicy``; 0.43.0,
        Application API v2.96.0). By default the hubs take the game server's word for the
        player a call names. With ``requires_pass`` true a ``call_as`` is refused
        (``CrowdyExecError.pass_required()``) unless the server has shown that player's pass
        on its connection (``vouch``). Use it when people play the app with their own
        Crowded Kingdoms accounts, so that holding the organization's org token is not
        enough to act for them in the app's hubs.

        **Turn it on after your servers vouch:** from then on a call for a player without a
        pass is refused. The change reaches the hubs within about a minute and needs no
        deploy. Requires ``manage_apps`` on the app, with a person's session: an org token
        and an app token are refused, so a server's credential cannot switch the
        requirement off.

        Raises :class:`crowdypy.errors.CrowdyGraphQLError` with ``NOT_FOUND`` for an app with
        no hubs deployed, and ``FEATURE_DISABLED`` when ``requires_pass`` is true and the hub
        servers of the tier do not check passes yet (nothing is changed; false always
        works). :class:`TypeError` before any request for a ``requires_pass`` that is not a
        ``bool``: a value that only reads as true must not switch the requirement on."""
        if not isinstance(requires_pass, bool):
            raise TypeError("requires_pass is True or False")
        payload = await self._request(
            ops.SET_EXEC_CALL_AS_POLICY,
            {"input": {"appId": bigint(app_id), "requiresPass": requires_pass}},
        )
        return msgspec.convert(payload, ExecCallAsPolicy)

    async def activate_version(self, app_id: str | int, version: int) -> ExecAppStatus:
        """Make an earlier version active again, a rollback.

        As after a deploy, instances of the types it keeps pick it up when they next start,
        and those of a type it lacks are persisted and stopped at once; a type it lacks
        leaves the switched-off list. Requires ``manage_compute``.
        """
        payload = await self._request(
            ops.EXEC_ACTIVATE_VERSION, {"appId": bigint(app_id), "version": version}
        )
        return msgspec.convert(payload, ExecAppStatus)

    async def set_enabled(
        self, app_id: str | int, enabled: bool, node_type: str | None = None
    ) -> ExecAppStatus:
        """The kill switch, for the whole app or one node type.

        Off: nothing of it is placed, what runs is persisted and stopped, and calls are
        refused with ``Denied``. A type's switch lasts while the active version deploys the
        type: a deploy or a rollback that drops the type drops its switch. Requires
        ``manage_compute``.
        """
        payload = await self._request(
            ops.EXEC_SET_ENABLED,
            omit_none({"appId": bigint(app_id), "enabled": enabled, "nodeType": node_type}),
        )
        return msgspec.convert(payload, ExecAppStatus)

    async def restart_type(self, app_id: str | int, node_type: str) -> ExecRestartResult:
        """Move one node type's running instances to the app's active version: each is
        persisted and stopped, and starts again on the active version at its next call.

        A deploy changes what new instances run and leaves the running ones of the types it
        keeps on their version (it stops those of a type it drops itself); this moves them
        without switching the type off. It also ends the wait of the type's instances that
        are held back (:class:`ExecInstance`): each is started at its next call, from the
        same saved state, so restart a type whose start failed only once what made it fail
        has changed. Requires ``manage_compute``.
        """
        payload = await self._request(
            ops.EXEC_RESTART_TYPE, {"appId": bigint(app_id), "nodeType": node_type}
        )
        return msgspec.convert(payload, ExecRestartResult)

    async def starters(self, app_id: str | int) -> ExecStarterPack:
        """The starter packs: a world tick (the root hub), a matchmaker, game sessions and an
        NPC and mob engine.

        Build them with :meth:`build` and deploy the build with ``manifest``. Requires
        ``manage_compute``.
        """
        pack: dict[str, Any] = await self._request(ops.EXEC_STARTERS, {"appId": bigint(app_id)})
        manifest = _parse_object(pack["manifestJson"])
        if manifest is None:
            raise CrowdyProtocolError("the starter pack's manifestJson is not a JSON object")
        return msgspec.convert(
            {"manifest": manifest, "starters": pack["starters"]}, ExecStarterPack
        )

    async def build(
        self, app_id: str | int, crates: Sequence[ExecCrate | Mapping[str, Any]]
    ) -> ExecBuild:
        """Build crates into modules on the platform (``ckx-sdk``, ``wasm32-unknown-unknown``).

        No Rust toolchain needed. Returns at once with the build queued; wait with
        :meth:`wait_for_build`, then :meth:`deploy` with its ``build_id``. A mapping crate
        has ``name`` and ``files``. Requires ``manage_compute``.
        """
        payload = await self._request(
            ops.EXEC_BUILD,
            {"input": {"appId": bigint(app_id), "crates": [_crate_input(c) for c in crates]}},
        )
        return _build(payload)

    async def build_status(self, app_id: str | int, build_id: str) -> ExecBuild | None:
        """A build's status, log and modules, or ``None``. Builds are kept for 7 days.

        Requires ``view_compute_diagnostics``.
        """
        payload = await self._request(
            ops.EXEC_BUILD_STATUS, {"appId": bigint(app_id), "buildId": build_id}
        )
        return None if payload is None else _build(payload)

    async def wait_for_build(
        self,
        app_id: str | int,
        build_id: str,
        *,
        interval_ms: float | None = None,
        timeout_ms: float | None = None,
    ) -> ExecBuild:
        """Poll a build every ``interval_ms`` (default 2000) until it succeeds or fails.

        Returns it either way; a failed build's ``log`` says why. Raises
        :class:`~crowdypy.errors.CrowdyError` when there is no such build, or when it is not
        done in ``timeout_ms`` (default 10 minutes).
        """
        until = time.monotonic() + (600_000 if timeout_ms is None else timeout_ms) / 1000
        while True:
            build = await self.build_status(app_id, build_id)
            if build is None:
                raise CrowdyError(f"no build {build_id} in app {app_id}")
            if build.status in ("succeeded", "failed"):
                return build
            if time.monotonic() > until:
                raise CrowdyError(f"build {build_id} is still {build.status}")
            await sleep((2_000 if interval_ms is None else interval_ms) / 1000)

    async def mod_starter(self, app_id: str | int) -> ExecStarter:
        """The mod starter (``grid-mod``), a crate to build with :meth:`mod_build`.

        Requires access to the app.
        """
        payload = await self._request(ops.EXEC_MOD_STARTER, {"appId": bigint(app_id)})
        return msgspec.convert(payload, ExecStarter)

    async def mod_build(
        self,
        app_id: str | int,
        crate: ExecCrate | Mapping[str, Any],
        studio: ExecStudioSource | Mapping[str, Any] | None = None,
    ) -> ExecBuild:
        """Build a mod from one ``ckx-sdk`` crate, as :meth:`build` builds a developer's.

        Returns at once; wait with :meth:`wait_for_mod_build`, then :meth:`mod_deploy`. One
        build at a time per player. ``studio`` names the Studio project and saved revision the
        crate is (another player's project is ``NOT_FOUND``, a revision past the project's
        ``BAD_REQUEST``); the mod version deployed from the build reports them. Requires
        ``write_server_code`` in the app.
        """
        payload = await self._request(
            ops.EXEC_MOD_BUILD, _mod_build_variables(app_id, crate, studio)
        )
        return _build(payload)

    async def mod_build_status(self, app_id: str | int, build_id: str) -> ExecBuild:
        """A mod build of yours: a mod's (``kind`` ``exec``) or a CLIENT half's (``client``)."""
        payload = await self._request(
            ops.EXEC_MOD_BUILD_STATUS, {"appId": bigint(app_id), "buildId": build_id}
        )
        return _build(payload)

    async def wait_for_mod_build(
        self,
        app_id: str | int,
        build_id: str,
        *,
        interval_ms: float | None = None,
        timeout_ms: float | None = None,
    ) -> ExecBuild:
        """Poll a mod build, server or CLIENT, until it succeeds or fails, like
        :meth:`wait_for_build`. A dropped status read (no answer, an HTTP 5xx or 429 that is not
        the API's answer, or ``PLATFORM_BUSY``) is read again until ``timeout_ms``, then raised;
        a refusal is raised at once.
        """
        until = time.monotonic() + (600_000 if timeout_ms is None else timeout_ms) / 1000
        interval = 2_000 if interval_ms is None else interval_ms
        while True:
            try:
                build = await self.mod_build_status(app_id, build_id)
            except Exception as error:
                if not is_dropped_read(error) or time.monotonic() > until:
                    raise
                await sleep(dropped_read_wait_ms(error, interval) / 1000)
                continue
            if build.status in ("succeeded", "failed"):
                return build
            if time.monotonic() > until:
                raise CrowdyError(f"build {build_id} is still {build.status}")
            await sleep(interval / 1000)

    async def mod_deploy(
        self, app_id: str | int, grid_id: str | int, name: str, build_id: str
    ) -> ExecMod:
        """Deploy a mod build of yours to a grid you own.

        A new mod starts switched off; a running one restarts on the new version. Requires
        being the grid's owner and ``write_server_code`` on the app tier and the grid.
        """
        payload = await self._request(
            ops.EXEC_MOD_DEPLOY,
            {"appId": bigint(app_id), "gridId": bigint(grid_id), "name": name, "buildId": build_id},
        )
        return msgspec.convert(payload, ExecMod)

    async def mod_set_enabled(
        self, app_id: str | int, grid_id: str | int, name: str, enabled: bool
    ) -> ExecMod:
        """Switch a mod on your grid on or off.

        On, it runs as you once the app's code admission admits it. Requires
        ``run_server_code`` on the app tier and the grid.
        """
        payload = await self._request(
            ops.EXEC_MOD_SET_ENABLED,
            {"appId": bigint(app_id), "gridId": bigint(grid_id), "name": name, "enabled": enabled},
        )
        return msgspec.convert(payload, ExecMod)

    async def mod_delete(self, app_id: str | int, grid_id: str | int, name: str) -> bool:
        """Stop and remove a mod on your grid, with its state."""
        return bool(
            await self._request(
                ops.EXEC_MOD_DELETE,
                {"appId": bigint(app_id), "gridId": bigint(grid_id), "name": name},
            )
        )

    async def mods(self, app_id: str | int, grid_id: str | int) -> list[ExecMod]:
        """A grid's mods, which players in it call as ``mod:<name>`` keyed by the grid id."""
        rows = await self._request(
            ops.EXEC_MODS, {"appId": bigint(app_id), "gridId": bigint(grid_id)}
        )
        return msgspec.convert(rows, list[ExecMod])

    async def my_mods(self, app_id: str | int) -> list[ExecMod]:
        """Your mods in the app, on every grid."""
        rows = await self._request(ops.EXEC_MY_MODS, {"appId": bigint(app_id)})
        return msgspec.convert(rows, list[ExecMod])

    async def mod_logs(
        self,
        app_id: str | int,
        grid_id: str | int,
        name: str,
        *,
        max_level: int | None = None,
        before: str | None = None,
        limit: int | None = None,
    ) -> list[ExecLogLine]:
        """A mod of yours' guest log lines, newest first, kept for 24 hours.

        ``max_level``, ``before`` and ``limit`` work as in :meth:`logs`.
        """
        rows = await self._request(
            ops.EXEC_MOD_LOGS,
            omit_none(
                {
                    "appId": bigint(app_id),
                    "gridId": bigint(grid_id),
                    "name": name,
                    "maxLevel": max_level,
                    "before": before,
                    "limit": limit,
                }
            ),
        )
        return msgspec.convert(rows, list[ExecLogLine])

    async def mod_publish(
        self,
        app_id: str | int,
        grid_id: str | int,
        name: str,
        title: str,
        description: str | None = None,
    ) -> ExecModListing:
        """Publish a mod of yours, at its current version, for other grid owners to install.

        ``title`` is 1-80 characters and ``description`` at most 2000.
        """
        payload = await self._request(
            ops.EXEC_MOD_PUBLISH,
            omit_none(
                {
                    "appId": bigint(app_id),
                    "gridId": bigint(grid_id),
                    "name": name,
                    "title": title,
                    "description": description,
                }
            ),
        )
        return _listing(payload)

    async def mod_listings(self, app_id: str | int) -> list[ExecModListing]:
        """The app's listed mods, most installed first, each with its CLIENT half, if any."""
        rows: list[dict[str, Any]] = await self._request(
            ops.EXEC_MOD_LISTINGS, {"appId": bigint(app_id)}
        )
        return [_listing(row) for row in rows]

    async def mod_unpublish(self, app_id: str | int, listing_id: str | int) -> bool:
        """Delist a listing you published; installed copies keep running."""
        return bool(
            await self._request(
                ops.EXEC_MOD_UNPUBLISH, {"appId": bigint(app_id), "listingId": bigint(listing_id)}
            )
        )

    async def mod_install(
        self, app_id: str | int, grid_id: str | int, name: str, listing_id: str | int
    ) -> ExecMod:
        """Install a listing onto a grid you own as your own mod, switched off.

        It comes with the listing's CLIENT half if it has one; visitors, you too, consent to
        that CLIENT half afresh.
        """
        payload = await self._request(
            ops.EXEC_MOD_INSTALL,
            {
                "appId": bigint(app_id),
                "gridId": bigint(grid_id),
                "name": name,
                "listingId": bigint(listing_id),
            },
        )
        return msgspec.convert(payload, ExecMod)

    async def app_mods(
        self,
        app_id: str | int,
        *,
        grid_id: str | int | None = None,
        owner_id: str | int | None = None,
    ) -> list[ExecMod]:
        """The app's mods on one grid or of one owner, or all of them (at most 1000).

        Requires ``view_compute_diagnostics``.
        """
        rows = await self._request(
            ops.EXEC_APP_MODS,
            omit_none(
                {
                    "appId": bigint(app_id),
                    "gridId": _optional_bigint(grid_id),
                    "ownerId": _optional_bigint(owner_id),
                }
            ),
        )
        return msgspec.convert(rows, list[ExecMod])

    async def mod_switches(self, app_id: str | int) -> list[ExecModSwitch]:
        """The app's mod switches that are off. Requires ``view_compute_diagnostics``."""
        rows = await self._request(ops.EXEC_MOD_SWITCHES, {"appId": bigint(app_id)})
        return msgspec.convert(rows, list[ExecModSwitch])

    async def mod_set_switch(
        self,
        app_id: str | int,
        scope: ExecModScope | str,
        off: bool,
        *,
        target: str | None = None,
        reason: str | None = None,
    ) -> list[ExecModSwitch]:
        """The mods kill ladder: switch off (or on) what ``scope`` names.

        ``target`` is the mod id for ``MOD``, the player's user id for ``PLAYER``, the grid id
        for ``GRID``, the listing id for ``LISTING``, and none for ``ALL``; ``reason`` (at
        most 200 characters) reaches the players whose calls it refuses. Returns the switches
        that are off. Requires ``manage_compute``.
        """
        rows = await self._request(
            ops.EXEC_MOD_SET_SWITCH,
            omit_none(
                {
                    "appId": bigint(app_id),
                    "scope": scope,
                    "off": off,
                    "target": target,
                    "reason": reason,
                }
            ),
        )
        return msgspec.convert(rows, list[ExecModSwitch])

    async def mod_client_build(
        self,
        app_id: str | int,
        crate: ExecCrate | Mapping[str, Any],
        studio: ExecStudioSource | Mapping[str, Any] | None = None,
    ) -> ExecBuild:
        """Build the CLIENT half of a mod from one ``crowdy-client-sdk`` crate.

        Compiled for ``wasm32-unknown-unknown`` in the build sandbox, fuel-metered and
        optimized there, checked against the CLIENT ABI and at most 512 KiB, with its
        capability summary derived from the module. Its ``Cargo.toml`` may have only
        ``[package]``, ``[lib]`` as a cdylib, ``[dependencies]`` on ``crowdy-client-sdk``,
        ``serde`` and ``serde_json``, and ``[package.metadata.crowdy] tick_interval_ms``.
        Returns at once with the build queued (``kind`` ``client``); wait with
        :meth:`wait_for_mod_build`, then attach it with :meth:`mod_client_deploy`. One build,
        server or CLIENT, at a time per player. ``studio`` names the Studio project and saved
        revision the crate is, as for :meth:`mod_build`; the CLIENT half attached from the
        build reports them. Requires ``write_client_code`` in the app.
        """
        payload = await self._request(
            ops.EXEC_MOD_CLIENT_BUILD, _mod_build_variables(app_id, crate, studio)
        )
        return _build(payload)

    async def mod_client_starter(self, app_id: str | int) -> ExecStarter:
        """The CLIENT half starter (``client-half``), a ``crowdy-client-sdk`` crate.

        Build it with :meth:`mod_client_build` once its package is renamed to the CLIENT module.
        Requires access to the app. An API host whose build toolchain predates it (ck-api
        v2.73.0 on an older toolchain) answers ``INTERNAL_SERVER_ERROR`` with ``httpStatus`` 503.
        """
        payload = await self._request(ops.EXEC_MOD_CLIENT_STARTER, {"appId": bigint(app_id)})
        return msgspec.convert(payload, ExecStarter)

    async def mod_client_deploy(
        self, app_id: str | int, grid_id: str | int, name: str, build_id: str
    ) -> ExecModClient:
        """Attach a succeeded CLIENT build of yours to your mod ``name`` on a grid you own.

        It replaces the CLIENT half the mod had, and ``client_version`` rises by one; a
        visitor's consent carries over only while the capability hash is unchanged. The mod
        must exist and run as you. Requires being the grid's owner, ``write_client_code`` on
        the app tier and the grid, and the app's code admission admitting the new version.
        """
        payload: dict[str, Any] = await self._request(
            ops.EXEC_MOD_CLIENT_DEPLOY,
            {"appId": bigint(app_id), "gridId": bigint(grid_id), "name": name, "buildId": build_id},
        )
        summary = _parse_object(payload.get("capabilitySummaryJson"))
        return msgspec.convert({**payload, "capabilitySummary": summary}, ExecModClient)

    async def mod_client_delete(self, app_id: str | int, grid_id: str | int, name: str) -> bool:
        """Detach the CLIENT half of a mod on your grid, with every visitor's consent to it.

        The mod keeps running.
        """
        return bool(
            await self._request(
                ops.EXEC_MOD_CLIENT_DELETE,
                {"appId": bigint(app_id), "gridId": bigint(grid_id), "name": name},
            )
        )

    async def grid_client_mods(
        self, app_id: str | int, grid_id: str | int
    ) -> list[ExecGridClientMod]:
        """The CLIENT halves a grid serves.

        Those of its mods that are switched on, not stopped by the kill ladder, running as
        the grid's owner and admitted, each with whether you consented to it and whether you
        trust its author. Prompt once per author (:meth:`trust_author`) or per CLIENT half
        (:meth:`consent_client_mod`), fetch with :meth:`mod_client_artifact_bytes`, cache by
        ``digest``, and poll this to stop the CLIENT halves no longer listed or whose digest
        changed. Requires access to the app.
        """
        rows: list[dict[str, Any]] = await self._request(
            ops.EXEC_GRID_CLIENT_MODS, {"appId": bigint(app_id), "gridId": bigint(grid_id)}
        )
        return [
            msgspec.convert(
                {
                    **row,
                    "capabilitySummary": _parse_object(row.get("capabilitySummaryJson")),
                    "authorCapabilitySummary": _parse_object(
                        row.get("authorCapabilitySummaryJson")
                    ),
                },
                ExecGridClientMod,
            )
            for row in rows
        ]

    async def consent_client_mod(
        self, app_id: str | int, mod_id: str, capability_hash: str
    ) -> bool:
        """Consent to run one mod's CLIENT half at ``capability_hash``, as
        :meth:`grid_client_mods` showed it.

        A CLIENT half whose capabilities change carries a new hash, and the consent stops
        holding until you consent again; a hash that is not the current one is refused as
        ``CONFLICT``. Requires access to the app.
        """
        return bool(
            await self._request(
                ops.EXEC_CONSENT_CLIENT_MOD,
                {"appId": bigint(app_id), "modId": mod_id, "capabilityHash": capability_hash},
            )
        )

    async def trust_author(
        self, app_id: str | int, grid_id: str | int, author_id: str | int, capability_hash: str
    ) -> bool:
        """Trust one author's CLIENT halves on a grid you stand in, at the hash of their union.

        The trust covers their CLIENT halves there while the union is no wider, and consents
        to each current one at its own hash. A hash that is not the current one is
        ``CONFLICT``; not standing in the grid, or an author with nothing served there, is
        ``NOT_FOUND``. Requires access to the app.
        """
        return bool(
            await self._request(
                ops.EXEC_TRUST_AUTHOR,
                {
                    "appId": bigint(app_id),
                    "gridId": bigint(grid_id),
                    "authorId": bigint(author_id),
                    "capabilityHash": capability_hash,
                },
            )
        )

    async def revoke_client_mod_consent(self, app_id: str | int, mod_id: str) -> bool:
        """Take back your consent to one mod's CLIENT half; ``True`` when you had consented.

        While you trust its author on its grid it is still served to you:
        :meth:`revoke_author_trust` takes that back. Needs only the app's app-scoped token.
        """
        return bool(
            await self._request(
                ops.EXEC_REVOKE_CLIENT_MOD_CONSENT, {"appId": bigint(app_id), "modId": mod_id}
            )
        )

    async def revoke_author_trust(
        self, app_id: str | int, grid_id: str | int, author_id: str | int
    ) -> bool:
        """Stop trusting an author on a grid, and take back your consent to each of their
        CLIENT halves there; ``True`` when anything was taken back.

        Works from anywhere, not only inside the grid. Needs only the app's app-scoped token.
        """
        return bool(
            await self._request(
                ops.EXEC_REVOKE_AUTHOR_TRUST,
                {"appId": bigint(app_id), "gridId": bigint(grid_id), "authorId": bigint(author_id)},
            )
        )

    async def mod_client_artifact(self, app_id: str | int, mod_id: str) -> ExecModClientArtifact:
        """A served CLIENT half's module, base64, with what a runtime needs to run it.

        Served only to a player holding ``run_client_code`` in the app, standing in the mod's
        grid now, who consented to it at its current hash or trusts its author at a union no
        wider; every refusal is ``NOT_FOUND``. At most 12 fetches a minute per player and mod
        on each API instance (``RATE_LIMITED``): the module never changes for its digest, so
        cache it by ``digest``.
        """
        payload: dict[str, Any] = await self._request(
            ops.EXEC_MOD_CLIENT_ARTIFACT, {"appId": bigint(app_id), "modId": mod_id}
        )
        summary = _parse_object(payload.get("capabilitySummaryJson"))
        return msgspec.convert({**payload, "capabilitySummary": summary}, ExecModClientArtifact)

    async def mod_client_artifact_bytes(
        self, app_id: str | int, mod_id: str
    ) -> ExecModClientArtifactBytes:
        """:meth:`mod_client_artifact` decoded and checked: the module's bytes, their SHA-256
        recomputed, and the fuel budget as an ``int``.

        A module built for a CLIENT ABI other than :data:`EXEC_CLIENT_ABI_VERSION`, a
        capability summary that does not parse, or bytes that differ from ``digest`` raise
        :class:`~crowdypy.errors.CrowdyProtocolError` and are never returned. ``NOT_FOUND``
        and ``RATE_LIMITED`` pass through as the GraphQL errors they are.
        """
        artifact = await self.mod_client_artifact(app_id, mod_id)
        if artifact.abi_version != EXEC_CLIENT_ABI_VERSION:
            raise CrowdyProtocolError(
                f"CLIENT half of mod {artifact.mod_id} is built for CLIENT ABI "
                f"{artifact.abi_version}; this SDK runs ABI {EXEC_CLIENT_ABI_VERSION}"
            )
        summary = artifact.capability_summary
        if summary is None or not is_name_list(summary.get("hostFunctions")):
            raise CrowdyProtocolError(
                f"CLIENT half of mod {artifact.mod_id}: its capability summary does not parse, "
                "so nothing bounds its host calls"
            )
        try:
            module = decode_base64(artifact.wasm_base64)
        except ValueError as exc:
            raise CrowdyProtocolError(
                f"CLIENT half of mod {artifact.mod_id}: its module is not base64"
            ) from exc
        digest = artifact.digest.lower()
        actual = hashlib.sha256(module).hexdigest()
        if actual != digest:
            raise CrowdyProtocolError(
                f"CLIENT half of mod {artifact.mod_id}: the module's SHA-256 is {actual}, "
                f"not the digest {digest} it was served with"
            )
        try:
            fuel_per_dispatch = int(artifact.fuel_per_dispatch)
        except ValueError as exc:
            raise CrowdyProtocolError(
                f"CLIENT half of mod {artifact.mod_id}: fuelPerDispatch "
                f"{artifact.fuel_per_dispatch!r} is not an integer"
            ) from exc
        return ExecModClientArtifactBytes(
            mod_id=artifact.mod_id,
            name=artifact.name,
            grid_id=artifact.grid_id,
            client_version=artifact.client_version,
            bytes=module,
            digest=digest,
            size_bytes=artifact.size_bytes,
            fuel_per_dispatch=fuel_per_dispatch,
            tick_interval_ms=artifact.tick_interval_ms,
            capability_summary_json=artifact.capability_summary_json,
            capability_summary=summary,
            capability_hash=artifact.capability_hash,
            abi_version=artifact.abi_version,
        )

    async def endpoint(
        self, app_id: str | int, *, node_type: str | None = None, key: str | None = None
    ) -> ExecEndpoint:
        """A host for this player and its connect token, valid for about a minute.

        The session token must be the app-scoped token of ``app_id``. With ``node_type``
        (and ``key``) the host is the one running that instance, placing it if needed.
        """
        payload = await self._request(
            ops.EXEC_CONNECT,
            omit_none({"appId": bigint(app_id), "nodeType": node_type, "key": key}),
        )
        return msgspec.convert(payload, ExecEndpoint)

    def _checked(self, endpoint: ExecEndpoint) -> ExecEndpoint:
        why = exec_gateway_refusal(
            self._graphql.endpoint or CROWDY_DEFAULT_HTTP_ORIGIN, endpoint.gateway_url
        )
        if why:
            raise CrowdyExecError(
                "Unavailable", f"refusing the gateway {_gateway_name(endpoint.gateway_url)}: {why}"
            )
        return endpoint

    async def connect(
        self,
        app_id: str | int,
        *,
        node_type: str | None = None,
        key: str | None = None,
        **options: Any,
    ) -> AsyncExecConnection:
        """A gateway connection as this player (see :meth:`endpoint`); it redials with a fresh
        token whenever it reconnects. ``options``: ``call_timeout``, ``reconnect``,
        ``open_timeout``."""
        from crowdypy.exec_gateway import AsyncExecConnection

        async def dial() -> ExecEndpoint:
            return self._checked(await self.endpoint(app_id, node_type=node_type, key=key))

        connection = AsyncExecConnection(dial, **options)
        await connection.connect()
        return connection

    async def deploy(
        self,
        app_id: str | int,
        root: str,
        types: Mapping[str, Mapping[str, Any]],
        build_id: str | None = None,
    ) -> ExecDeployResult:
        """Deploy a new version of the app's nodes and make it active.

        ``root`` is the root hub's type and ``types`` each node type's manifest settings
        (``kind``, ``parent``, ``client``, ``calls``, ``persist_every_ms``, ...). A type gives
        its compiled module as ``wasm`` (bytes), or names a ``crate`` of ``build_id``, whose
        modules the platform already holds; each distinct module is uploaded once, by its
        SHA-256. Running instances of the types it keeps pick the version up when they next
        start; those of a type it drops are persisted and stopped at once, and the type leaves
        the switched-off list. Requires the org ``manage_compute`` permission.
        """
        manifest_types: dict[str, Any] = {}
        artifacts: dict[str, str] = {}
        for name, node_type in types.items():
            spec = {field: value for field, value in node_type.items() if field != "wasm"}
            wasm = node_type.get("wasm")
            if wasm is None:
                if not spec.get("crate") or not build_id:
                    raise CrowdyError(
                        f"type '{name}' needs its wasm, or a crate of the deploy's buildId"
                    )
                manifest_types[name] = spec
                continue
            module = bytes(wasm)
            digest = hashlib.sha256(module).hexdigest()
            if digest not in artifacts:
                artifacts[digest] = encode_base64(module)
            manifest_types[name] = {**spec, "digest": digest}
        payload = await self._request(
            ops.EXEC_DEPLOY,
            {
                "input": omit_none(
                    {
                        "appId": bigint(app_id),
                        # As JSON.stringify: compact, keys in insertion order, non-ASCII as is.
                        "manifestJson": json.dumps(
                            {"root": root, "types": manifest_types},
                            separators=(",", ":"),
                            ensure_ascii=False,
                        ),
                        "artifacts": [
                            {"digest": digest, "wasmBase64": wasm_base64}
                            for digest, wasm_base64 in artifacts.items()
                        ],
                        "buildId": build_id,
                    }
                )
            },
        )
        return msgspec.convert(payload, ExecDeployResult)
