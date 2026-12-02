"""Fleet sessions for an organization's own game servers (``client.fleet_sessions``, also
``client.admin.fleet_sessions``). Application API v2.89.0; :meth:`FleetSessionsAPI.list` and
an admin's :meth:`FleetSessionsAPI.close` need v2.95.0.

A fleet session is one realtime session a game server opens for itself, in which it carries
the players who are on it. A player still signs in once, when they join the game (the
``mintManagedPlayerToken`` mutation). A player who moves to another of the organization's
servers is carried by that server, with no call to the Application API. The calls here open a
session, keep it, end it and list the open ones; the realtime session itself is in
:mod:`crowdypy.fleet`.

**A game server calls with the organization's org token, on a server the organization runs.**
Build a client for the server and give it the org token (``cko_...``, scope
``fleet:session``) with ``client.set_token(org_token)``, without a ``token_store``. An org
token and a fleet token never go to a player's device or into a browser page: the API refuses
a request that carries an ``Origin`` header, and these methods refuse before any request is
made where Python runs in a browser page or on a phone. :meth:`FleetSessionsAPI.open` and
:meth:`FleetSessionsAPI.refresh` take an org token and nothing else.

**An admin of the organization lists its sessions and ends any of them.**
:meth:`FleetSessionsAPI.list` and :meth:`FleetSessionsAPI.close` also take the session of an
organization admin who holds ``manage_players``. A session is what a page holds, so with a
session as the bearer these two run in a page as well.

**The org token that opened a session is the one that keeps it and ends it.** Another org
token of the same organization gets ``NOT_FOUND`` from :meth:`FleetSessionsAPI.refresh` and
``False`` from :meth:`FleetSessionsAPI.close`. Revoking an org token ends every fleet session
and every hub connection it opened. A session that is neither refreshed nor closed ends at its
``expires_at``, 24 hours after it was opened or last refreshed.

**A game server that is killed leaves its session open.** The session counts toward the
organization's sessions until it expires. :meth:`FleetSessionsAPI.list` shows it: a session
whose ``refreshed_at`` is older than your servers' refresh interval belongs to a server that
has gone. An admin's :meth:`FleetSessionsAPI.close` ends it. ``managed_players.settings(org_id)``
reports how many sessions are open (``fleetSessionsOpen``) beside how many the organization
may hold (``maxFleetSessions``).

Refusals arrive as :class:`crowdypy.errors.CrowdyGraphQLError`; branch on its ``code``, with
the readers in :mod:`crowdypy.errors`:

- ``ORG_TOKEN_REQUIRED``: the bearer is not an org token (``org_token_required_of``).
- ``ORG_TOKEN_NOT_ALLOWED``: the request carried an ``Origin`` header.
- ``FLEET_SESSION_LIMIT``, on ``open``: the organization holds as many sessions as it may
  (``managed_players.settings`` reports ``maxFleetSessions`` and ``fleetSessionsOpen``;
  ``fleet_session_limit_of``).
- ``NOT_FOUND``, on ``refresh``: the session expired, was closed, or was opened with another
  org token (``fleet_session_not_found_of``).
- ``PLATFORM_BUSY``: the platform could not start the call in time; wait ``retry_after_ms``,
  then call again (``platform_busy_of``).
- ``ORG_LEGAL_ACCEPTANCE_REQUIRED``: an admin has not accepted the current Org-Managed Players
  Addendum (``org_legal_acceptance_required_of``).
- ``FORBIDDEN``: fleet sessions are not switched on for the organization, or the org token
  lacks the ``fleet:session`` scope. On ``list`` and ``close`` with a session: the user does
  not hold ``manage_players`` in the organization. On ``list``: the app is not one of the
  organization's.
- ``SCOPE_MISSING``: the app is not in the org token's app list. On ``list``: the org token
  belongs to another organization.
- ``FEATURE_DISABLED``: the tier does not serve org-managed players.
"""

from __future__ import annotations

import builtins  # FleetSessionsAPI.list shadows the builtin in the class's annotations
from collections.abc import Mapping
from typing import Any

import msgspec

from crowdypy._generated import inputs
from crowdypy._generated import operations as ops
from crowdypy._server_only import (
    assert_organization_server,
    assert_organization_server_for_org_token,
)
from crowdypy.domains._base import Domain, omit_none
from crowdypy.utils import bigint, redacted_rich_repr

__all__ = [
    "FleetServer",
    "FleetSessionAnswer",
    "FleetSessionListing",
    "FleetSessionsAPI",
    "fleet_current_server",
]


class FleetServer(msgspec.Struct, rename="camel", frozen=True, kw_only=True):
    """The realtime server a fleet session connects to."""

    ip4: str | None = None
    ip6: str | None = None
    client_port: int
    server_id: str | None = None
    status: str | None = None
    clients: int | None = None


class FleetSessionAnswer(msgspec.Struct, rename="camel", frozen=True, kw_only=True):
    """A fleet session as the Application API answers it (``openFleetSession`` and
    ``refreshFleetSession``).

    **Keep the token on the server.** It signs for every player the session carries. It never
    goes to a player's device, and the Application API does not accept it as a bearer. The
    repr never shows it.
    """

    #: The session's token: 64 characters, the key the game server signs the session's
    #: realtime messages with.
    token: str
    #: The token's id: what ``refresh`` and ``close`` name the session by.
    game_token_id: str
    app_id: str
    #: When the session ends unless it is refreshed first (ISO 8601): 24 hours after it was
    #: opened or last refreshed.
    expires_at: str | None = None
    #: How many players the session may carry at once.
    max_players: int | None = None
    #: The realtime server to connect to.
    server: FleetServer

    def __repr__(self) -> str:
        return (
            f"FleetSessionAnswer(app_id={self.app_id!r}, game_token_id={self.game_token_id!r}, "
            f"expires_at={self.expires_at!r}, max_players={self.max_players!r}, "
            f"server={self.server!r}, token=<redacted>)"
        )

    def __rich_repr__(self) -> list[tuple[str, Any]]:
        return redacted_rich_repr(self, ("token",))


class FleetSessionListing(msgspec.Struct, rename="camel", frozen=True, kw_only=True):
    """One of an organization's open fleet sessions, as :meth:`FleetSessionsAPI.list` answers
    it (0.42.0, Application API v2.95.0). It carries no token: a session's token is given
    once, to the game server that opened it."""

    #: The session's id: what :meth:`FleetSessionsAPI.close` names it by.
    game_token_id: str
    #: The app the session is in.
    app_id: str
    #: The id of the org token that opened the session, never the token. Revoking that org
    #: token ends every session it opened.
    org_token_id: str
    #: How many players the session may carry at once.
    max_players: int
    #: When the session was opened (ISO 8601).
    opened_at: str
    #: When the session was last kept: when it was opened, or its last refresh. A game
    #: server refreshes its session about every 12 hours (``fleet.refresh_due()``), so a
    #: session opened long ago and not refreshed since belongs to a server that has gone.
    refreshed_at: str
    #: When the session ends unless it is refreshed first: 24 hours after ``refreshed_at``.
    expires_at: str


def _server_fields(server: Any) -> tuple[Any, Any, Any]:
    """``(ip4, ip6, client_port)`` of a server: a :class:`FleetServer`, an input struct, a
    mapping with the API's names or these, or an ``(ip4, ip6, client_port)`` tuple."""
    if isinstance(server, Mapping):
        port = server.get("clientPort", server.get("client_port"))
        return server.get("ip4"), server.get("ip6"), port
    if isinstance(server, tuple) and not hasattr(server, "client_port"):
        return server if len(server) == 3 else (None, None, None)
    return (
        getattr(server, "ip4", None),
        getattr(server, "ip6", None),
        getattr(server, "client_port", None),
    )


def fleet_current_server(server: Any, prefer_ipv6: bool = False) -> dict[str, Any]:
    """The ``currentServer`` that names a realtime server (0.41.0): its ``ip4`` when it has
    one, its ``ip6`` otherwise (its ``ip6`` first with ``prefer_ipv6``), and its
    ``clientPort``. A fleet session connects to a server the same way
    (:func:`crowdypy.replication.connect_address`), so this names the address the session
    connected to. Give it a session answer's ``server`` as it is: the Application API takes
    exactly one address (v2.90.0; an earlier one takes ``ip4`` only), and refuses the
    server's other fields.

    Raises :class:`ValueError` for a server with no ``ip4`` and no ``ip6``, or no port. The
    message names no value."""
    ip4, ip6, port = _server_fields(server)
    ip4 = ip4 if isinstance(ip4, str) and ip4 else None
    ip6 = ip6 if isinstance(ip6, str) and ip6 else None
    if isinstance(port, bool) or not isinstance(port, int) or not 0 < port <= 0xFFFF:
        raise ValueError("currentServer names no clientPort from 1 to 65535")
    if ip6 is not None and (prefer_ipv6 or ip4 is None):
        return {"ip6": ip6, "clientPort": port}
    if ip4 is not None:
        return {"ip4": ip4, "clientPort": port}
    raise ValueError("currentServer names no ip4 and no ip6 address")


def _named(input: Any) -> Any:
    """A mapping's ``appId`` and ``gameTokenId`` as the decimal strings a BigInt travels as,
    so a session's own integers (``fleet.app_id``, ``fleet.game_token_id``) are taken as they
    are. A generated input struct is sent as given."""
    if not isinstance(input, Mapping):
        return input
    named = dict(input)
    for field in ("appId", "gameTokenId"):
        if field in named:
            named[field] = bigint(named[field])
    return named


def _refresh_input(input: Any) -> Any:
    """``refreshFleetSession``'s input with its ``currentServer`` as one address and the
    port: the API refuses both addresses, neither, and a server's other fields."""
    if isinstance(input, inputs.RefreshFleetSessionInput):
        current = input.current_server
        if current is None or current is msgspec.UNSET:
            return input
        named = fleet_current_server(current)
        return msgspec.structs.replace(
            input,
            current_server=inputs.FleetCurrentServerInput(
                ip4=named.get("ip4", msgspec.UNSET),
                ip6=named.get("ip6", msgspec.UNSET),
                client_port=named["clientPort"],
            ),
        )
    named_input = _named(input)
    if isinstance(named_input, dict) and named_input.get("currentServer") is not None:
        named_input["currentServer"] = fleet_current_server(named_input["currentServer"])
    return named_input


class FleetSessionsAPI(Domain):
    """Open, keep, end and list fleet sessions with the organization's org token. An
    organization admin's session lists them and ends any of them.

    ``list`` and ``close`` read the token the transport's next request carries
    (``AsyncGraphQLClient.bearer()``), to tell an org token (a server's) from an admin's
    session (which a page may hold). With a transport that cannot say, both calls run only
    on a server."""

    def _assert_server_for_org_token(self, what: str) -> None:
        read = getattr(self._graphql, "bearer", None)
        token = read() if callable(read) else NotImplemented
        if token is None or isinstance(token, str):
            assert_organization_server_for_org_token(what, token)
        else:
            assert_organization_server_for_org_token(what, None, unknown=True)

    async def open(self, app_id: str | int) -> FleetSessionAnswer:
        """Open a fleet session in one of the organization's apps (``openFleetSession``), when
        the game server starts. Open one session for each game server. The answer carries the
        session's token, its ``game_token_id``, when it expires (24 hours away), how many
        players it may carry at once and the realtime server to connect to; give it to the
        session in :mod:`crowdypy.fleet`."""
        assert_organization_server("fleet_sessions.open")
        payload = await self._request(ops.OPEN_FLEET_SESSION, {"input": {"appId": bigint(app_id)}})
        return msgspec.convert(payload, FleetSessionAnswer)

    async def refresh(
        self, input: inputs.RefreshFleetSessionInput | Mapping[str, Any]
    ) -> FleetSessionAnswer:
        """Keep a fleet session (``refreshFleetSession``): the same token and ``game_token_id``,
        with ``expires_at`` moved to 24 hours from now. Call it with the org token that opened
        the session, before ``expires_at``. The session's ``refresh_due()`` says when, and its
        ``refresh_input()`` builds this input (``appId``, ``gameTokenId``, ``currentServer``).

        Name the realtime server the session is connected to (``currentServer``: the ``ip4``
        or the ``ip6`` it connected to, and the ``clientPort``) and the session stays there
        while that server still serves the app. Leave it out, or name one that no longer
        serves, and the answer's ``server`` is another one to connect to: do that after a
        realtime server told the session to move. A ``currentServer`` with both addresses (a
        session answer's ``server`` as it is) is sent with one of them, the ``ip4`` when there
        is one (:func:`fleet_current_server`); one with neither raises :class:`ValueError`
        before any request. Naming an ``ip6`` needs Application API v2.90.0.

        Raises :class:`crowdypy.errors.CrowdyGraphQLError` with ``NOT_FOUND`` for a session
        that expired, was closed, or was opened with another org token
        (:func:`crowdypy.errors.fleet_session_not_found_of`): open a new one."""
        assert_organization_server("fleet_sessions.refresh")
        payload = await self._request(ops.REFRESH_FLEET_SESSION, {"input": _refresh_input(input)})
        return msgspec.convert(payload, FleetSessionAnswer)

    async def close(self, input: inputs.CloseFleetSessionInput | Mapping[str, Any]) -> bool:
        """End a fleet session now (``closeFleetSession``). The players it carries are
        released (their actors leave, as when a player's own session ends) and it no longer
        counts toward the organization's sessions. ``True`` when a session was ended and
        ``False`` when there was none by that id. Two callers:

        - **A game server, when it stops,** with the org token that opened the session. It
          ends its own session. For a session another org token opened the answer is
          ``False``.
        - **An admin of the organization** (0.42.0, Application API v2.95.0), with a session
          that holds ``manage_players``. It ends any session of the organization in that
          app, whichever org token opened it. That is how a session a killed server left
          open is ended: find it with :meth:`list`. With a session as the bearer the call
          also runs in a page.

        Revoking an org token still ends every session that token opened."""
        self._assert_server_for_org_token("fleet_sessions.close")
        return bool(await self._request(ops.CLOSE_FLEET_SESSION, {"input": _named(input)}))

    async def list(
        self, org_id: str | int, app_id: str | int | None = None
    ) -> builtins.list[FleetSessionListing]:
        """The organization's open fleet sessions (``fleetSessions``; 0.42.0, Application API
        v2.95.0), oldest first within an app. Each has its ``game_token_id``, its ``app_id``,
        the id of the org token that opened it, ``max_players``, ``opened_at``,
        ``refreshed_at`` and ``expires_at``. No answer carries a session's token.

        Use it to find the sessions that stopped servers left open. A game server refreshes
        its session about every 12 hours (``fleet.refresh_due()``), so a session whose
        ``refreshed_at`` is older than your servers' refresh interval belongs to a server that
        has gone. End it with :meth:`close`. The list does not say whether a server is
        connected to a session right now.

        Two callers: an org token with scope ``fleet:session``, for its own organization (its
        app list, if it has one, limits what it sees), or an admin of the organization with a
        session that holds ``manage_players``. With a session as the bearer the call also
        runs in a page.

        ``org_id`` is the organization; with an org token, the token's own. ``app_id`` keeps
        only the sessions in that app, one of the organization's; left out, the answer covers
        every app of the organization.

        Raises :class:`crowdypy.errors.CrowdyGraphQLError` with ``SCOPE_MISSING`` (the org
        token belongs to another organization, or the app is not in its app list) or
        ``FORBIDDEN`` (the user does not hold ``manage_players``, the org token lacks
        ``fleet:session``, or the app is not one of the organization's)."""
        self._assert_server_for_org_token("fleet_sessions.list")
        variables = omit_none(
            {"orgId": bigint(org_id), "appId": bigint(app_id) if app_id is not None else None}
        )
        payload = await self._request(ops.FLEET_SESSIONS, variables)
        return msgspec.convert(payload, builtins.list[FleetSessionListing])
