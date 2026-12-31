"""The CrowdyPy client: one API origin, one token, every domain sub-client.

Two tokens, two clients. Sign in on an identity client (session token: account, studio
administration, minting), mint an app-scoped token per game with
``identity.portal.mint_app_token(app_id)``, and build one game client per app pointed at
the ``game_api_url`` the mint returns, with ``discovery_url`` set so it can recover if
that instance stops answering.

Async source: ``crowdypy._sync.client.CrowdyClient`` is generated from this module.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable, Mapping
from typing import Any

import httpx

from crowdypy._concurrency import AsyncSingleFlight
from crowdypy._default_origin import CROWDY_DEFAULT_HTTP_ORIGIN, CROWDY_DEFAULT_WS_ORIGIN
from crowdypy._grid import GridBox
from crowdypy.auth_state import AuthState
from crowdypy.datacenter_redirect import DatacenterMove
from crowdypy.domains.actors import ActorsAPI
from crowdypy.domains.admin import AdminAPI
from crowdypy.domains.agents import AgentsAPI
from crowdypy.domains.app_access import AppAccessAPI
from crowdypy.domains.apps import AppsAPI
from crowdypy.domains.auth import AuthAPI
from crowdypy.domains.avatars import AvatarsAPI
from crowdypy.domains.billing import BillingAPI
from crowdypy.domains.channels import ChannelsAPI
from crowdypy.domains.chunks import ChunksAPI
from crowdypy.domains.crowdy_studio import CrowdyStudioAPI
from crowdypy.domains.crowdy_studio_agent import CrowdyStudioAgentAPI
from crowdypy.domains.crowdy_studio_github import CrowdyStudioGitHubTransport
from crowdypy.domains.discovery import DiscoveryDomain
from crowdypy.domains.exec import ExecAPI
from crowdypy.domains.fleet_sessions import FleetSessionsAPI
from crowdypy.domains.game_apps import GameAppsAPI
from crowdypy.domains.grids import GridsAPI
from crowdypy.domains.host import HostAPI
from crowdypy.domains.input_log import InputLogAPI
from crowdypy.domains.managed_players import ManagedPlayersAPI
from crowdypy.domains.marketplace import MarketplaceAPI
from crowdypy.domains.moderation import ModerationAPI
from crowdypy.domains.organizations import OrganizationsAPI
from crowdypy.domains.payments import PaymentsAPI
from crowdypy.domains.platform import PlatformAPI
from crowdypy.domains.player_wallet import PlayerWalletAPI
from crowdypy.domains.portal import AppTokenResponse, PkceStore, PortalAPI
from crowdypy.domains.quotas import QuotasAPI
from crowdypy.domains.safety import SafetyAPI
from crowdypy.domains.server_status import ServerStatusAPI
from crowdypy.domains.shared_environment import SharedEnvironmentAPI
from crowdypy.domains.state import StateAPI
from crowdypy.domains.teams import TeamsAPI
from crowdypy.domains.teleport import TeleportAPI
from crowdypy.domains.udp import UdpAPI
from crowdypy.domains.usage import UsageAPI
from crowdypy.domains.users import UsersAPI
from crowdypy.domains.voxels import VoxelsAPI
from crowdypy.estate import why_not_move
from crowdypy.graphql import AsyncGraphQLClient, graphql_endpoint
from crowdypy.grid_scope import GridScope
from crowdypy.kit.kit import GameKitClient
from crowdypy.lb_cookie import LbCookieStore
from crowdypy.reach import (
    RediscoverResult,
    UnreachableAddresses,
    UnreachableEndpoint,
    address_key,
)
from crowdypy.rediscover import (
    REDISCOVER_PROBE_TIMEOUT_S,
    RediscoverFn,
    create_bootstrap_rediscover,
)
from crowdypy.replication import ConnState, token_material
from crowdypy.session import TokenStore
from crowdypy.world import WorldClient

__all__ = ["AsyncCrowdyClient", "create_crowdy_client"]


#: How many refused addresses one client says of; past it, refusals are silent.
_REFUSED_MOVES_SAID = 32


def _address_for_log(url: str) -> str:
    """A server-named address as a log line may show it: one line, at most 200 characters,
    with anything before an ``@`` in its authority left out."""
    text = " ".join(url.split())[:200]
    scheme, sep, rest = text.partition("://")
    if not sep:
        return text
    authority, slash, path = rest.partition("/")
    return f"{scheme}://{authority.rpartition('@')[2]}{slash}{path}"


def _ws_form(http_endpoint: str) -> str:
    """``https://`` as ``wss://`` and ``http://`` as ``ws://``; anything else as it is."""
    if http_endpoint.startswith("https://"):
        return "wss://" + http_endpoint[len("https://") :]
    if http_endpoint.startswith("http://"):
        return "ws://" + http_endpoint[len("http://") :]
    return http_endpoint


class AsyncCrowdyClient:
    """The async client. ``CrowdyClient`` (``crowdypy.CrowdyClient``) is its blocking twin.

    With no origin configured it dials the public API of the tier this build was
    published for (``crowdypy._default_origin``).
    """

    def __init__(
        self,
        *,
        http_url: str | None = None,
        ws_url: str | None = None,
        graphql_endpoint_url: str | None = None,
        ws_endpoint_url: str | None = None,
        timeout: float | None = None,
        token_store: TokenStore | None = None,
        logger: logging.Logger | None = None,
        lb_cookie_store: LbCookieStore | None = None,
        http_client: httpx.AsyncClient | None = None,
        pkce_store: PkceStore | None = None,
        discovery_url: str | None = None,
        rediscover: RediscoverFn | None = None,
        rediscover_after_failures: int = 3,
        app_id: str | int | None = None,
        follow_refresh_address: bool = True,
        connect_timeout: float | None = None,
    ) -> None:
        """``timeout`` is how long a request waits for its answer, in seconds (60 when left
        out; a refresh then waits 10, see ``portal.refresh``). ``connect_timeout`` is how
        long a request waits for a connection, apart from that (5 seconds when left out,
        never longer than ``timeout``; 0 sets none of its own): an address where nothing
        answers fails as a timeout after this long and counts as a request that got no
        answer.

        ``follow_refresh_address`` (true when left out) is whether the client's requests
        follow the address a token refresh answers (:meth:`follow_refresh_address`). False
        keeps the client on the endpoint it was built with: a refresh then installs its
        token and moves nothing, and a call of your own to the method still follows.

        ``discovery_url`` is the shared origin (``mint_app_token``'s ``discovery_url``): with
        it, or with a ``rediscover`` of your own, the client finds its app again when
        ``rediscover_after_failures`` requests in a row got no answer (0 switches the count
        off). ``app_id`` is the app this client plays, for a client that only makes requests
        and was not given its token with :meth:`set_app_token`: re-discovery asks where that
        app is served.
        """
        self._logger = logger or logging.getLogger("crowdypy")
        configured = any(
            value and value.strip()
            for value in (http_url, ws_url, graphql_endpoint_url, ws_endpoint_url)
        )
        if not configured:
            http_url, ws_url = CROWDY_DEFAULT_HTTP_ORIGIN, CROWDY_DEFAULT_WS_ORIGIN
        self.session = AuthState(token_store)
        self.lb_cookie_store = lb_cookie_store or LbCookieStore()
        self.graphql = AsyncGraphQLClient(
            self.session,
            endpoint=graphql_endpoint_url or graphql_endpoint(http_url),
            timeout=timeout,
            connect_timeout=connect_timeout,
            logger=self._logger,
            lb_cookie_store=self.lb_cookie_store,
            http_client=http_client,
        )
        #: The GraphQL WebSocket endpoint realtime subscriptions dial; moves with the HTTP one.
        self.ws_endpoint: str | None = ws_endpoint_url or graphql_endpoint(ws_url)
        self.discovery_url = discovery_url
        self.rediscover_after_failures = rediscover_after_failures
        #: The app this client plays when it holds no app token that says
        #: (:meth:`active_app_id`).
        self.app_id: str | None = None if app_id is None else str(app_id)
        #: Whether re-discovery is the client's own question to ``discovery_url``, whose
        #: answer proves the shared origin answers; a ``rediscover`` of the caller's does not.
        self._asks_shared_origin = rediscover is None and bool(discovery_url)
        self._rediscover: RediscoverFn | None = rediscover or (
            create_bootstrap_rediscover(
                discovery_url,
                self.session.get_token,
                # Through the HTTP client this client was given, when it was given one: what
                # reaches the API for its requests (a proxy, a trust store) reaches the
                # shared origin for this question.
                http_client=http_client,
                # The client's own timeout when that is shorter: the question is one small
                # query, asked on the path of a request that has just failed.
                timeout=REDISCOVER_PROBE_TIMEOUT_S
                if timeout is None
                else min(timeout, REDISCOVER_PROBE_TIMEOUT_S),
                connect_timeout=self.graphql.connect_timeout,
                logger=self._logger,
            )
            if discovery_url
            else None
        )
        #: The addresses this client could not reach lately: no re-discovery answer and no
        #: refresh answer that names one of them is followed.
        self._unreachable = UnreachableAddresses()
        #: The server-named addresses this client refused to follow and has said so of, so
        #: that an answer repeated at every refresh is logged once.
        self._refused_moves: set[str] = set()
        self._rediscover_flight: AsyncSingleFlight[RediscoverResult] = AsyncSingleFlight()
        self._refresh_flight: AsyncSingleFlight[AppTokenResponse] = AsyncSingleFlight()
        self.graphql.set_wrong_datacenter_handler(self.move_to_datacenter)
        if self._rediscover is not None:
            # A client that only makes requests has no socket and no realtime connection to
            # tell it that its instance went away, so the request path counts for itself.
            self.graphql.set_unreachable_handler(
                self._rediscover_after_unreachable, rediscover_after_failures
            )

        self.auth = AuthAPI(self.graphql, self.session)
        self.users = UsersAPI(self.graphql)
        self.apps = AppsAPI(self.graphql)
        self.portal = PortalAPI(
            self.graphql,
            self.session,
            pkce_store,
            on_refresh=self.follow_refresh_address if follow_refresh_address else None,
        )
        self.discovery = DiscoveryDomain(self.graphql)
        self.platform = PlatformAPI(self.graphql)
        self.organizations = OrganizationsAPI(self.graphql)
        self.managed_players = ManagedPlayersAPI(self.graphql)
        self.agents = AgentsAPI(self.graphql, self.portal)
        #: Fleet sessions for the organization's own game servers: open, refresh, close and
        #: list, with the organization's org token as this client's bearer. For a server the
        #: organization runs: an org token and a fleet token never go to a player's device.
        #: An organization admin's session (``manage_players``) may ``list`` the open
        #: sessions and ``close`` any of them.
        self.fleet_sessions = FleetSessionsAPI(self.graphql)
        self.app_access = AppAccessAPI(self.graphql)
        self.billing = BillingAPI(self.graphql)
        self.payments = PaymentsAPI(self.graphql)
        self.quotas = QuotasAPI(self.graphql)
        self.usage = UsageAPI(self.graphql)
        self.shared_environment = SharedEnvironmentAPI(self.graphql)
        #: An app's safety reports for its moderators (``moderate_safety``; identity session).
        self.moderation = ModerationAPI(self.graphql)
        self.chunks = ChunksAPI(self.graphql)
        self.voxels = VoxelsAPI(self.graphql)
        self.actors = ActorsAPI(self.graphql)
        self.teleport = TeleportAPI(self.graphql)
        self.input_log = InputLogAPI(self.graphql)
        #: The player's own safety controls in an app (app token): voice and video scopes,
        #: contacts, blocks, a parent's consent, and reports to the app's moderators.
        self.safety = SafetyAPI(self.graphql)
        self.state = StateAPI(self.graphql)
        self.server_status = ServerStatusAPI(self.graphql)
        self.channels = ChannelsAPI(self.graphql)
        self.grids = GridsAPI(self.graphql)
        self.teams = TeamsAPI(self.graphql)
        self.exec = ExecAPI(self.graphql)
        self.crowdy_studio = CrowdyStudioAPI(self.graphql)
        self.crowdy_studio_github = CrowdyStudioGitHubTransport(self.graphql)
        self.crowdy_studio_agent = CrowdyStudioAgentAPI(self.graphql)
        self.player_wallet = PlayerWalletAPI(self.graphql)
        self.marketplace = MarketplaceAPI(self.graphql)
        self.avatars = AvatarsAPI(self.graphql)
        self.host = HostAPI(self.graphql)
        self.game_apps = GameAppsAPI(self.graphql)
        self.admin = AdminAPI(
            organizations=self.organizations,
            managed_players=self.managed_players,
            fleet_sessions=self.fleet_sessions,
            apps=self.apps,
            app_access=self.app_access,
            billing=self.billing,
            payments=self.payments,
            quotas=self.quotas,
            usage=self.usage,
            shared_environment=self.shared_environment,
            grids=self.game_apps,
            moderation=self.moderation,
        )
        #: Native UDP replication for this client's app (CrowdyCPP's connection).
        self.udp = UdpAPI(self)
        #: The app token this client last installed or refreshed, with what native UDP needs.
        self.app_token: AppTokenResponse | None = None

    # ------------------------------------------------------------------ the token

    def set_token(self, token: str | None) -> None:
        self.session.set_token(token)

    def get_token(self) -> str | None:
        return self.session.get_token()

    def set_app_token(self, token: AppTokenResponse) -> None:
        """Install a minted app token: the bearer, plus the token id and expiry ``udp`` signs
        with. Prefer it to ``set_token(minted.token)`` on a game client."""
        self.app_token = token
        self.session.set_token(token.token)

    async def refresh_gameplay_token(self) -> AppTokenResponse:
        """Refresh this game client's app token; concurrent callers share one refresh. A
        refresh that got no answer is sent again with the same token, and the client's
        requests follow the address the answer names (``portal.refresh``). A live realtime
        connection is closed for the refresh and opened under the new token; when the
        refresh fails, it is opened again under the token it had (0.42.0)."""
        return await self._refresh_flight.run(self._perform_gameplay_token_refresh)

    async def _perform_gameplay_token_refresh(self) -> AppTokenResponse:
        # A live UDP connection is quiesced first and resumed under the new token, so nothing
        # leaves signed with a key the server no longer accepts once the bearer has changed.
        connection = self.udp.connection
        resume = connection is not None and connection.state in (
            ConnState.CONNECTING,
            ConnState.CONNECTED,
            ConnState.RECONNECTING,
        )
        if connection is not None and resume:
            await connection.disconnect()
        try:
            token = await self.portal.refresh()
        except Exception:
            # The refresh failed, so the token the connection was signing with is still the
            # one this client holds, and it is as valid as it was. Until 0.42.0 the
            # connection stayed closed here, and a refresh that failed took the realtime
            # session with it. The refresh's error is the one raised.
            #
            # ``Exception``, so a cancelled refresh (asyncio's CancelledError, or a
            # KeyboardInterrupt in the blocking client) opens nothing: a cancellation is
            # obeyed at once, and a reconnect is an assignment over the network. The
            # connection is then left closed and the client holds whichever token the
            # refresh left it; ``client.udp.connect()`` opens it again under that token.
            if connection is not None and resume:
                try:
                    await connection.connect()
                except Exception:
                    self._logger.warning(
                        "the realtime connection could not be resumed after a failed refresh",
                        exc_info=True,
                    )
            raise
        self.app_token = token
        if connection is not None and resume:
            connection.set_token(token_material(token))
            await connection.connect()
        return token

    async def wait_for_gameplay_token_refresh(self) -> None:
        """Wait for an in-flight refresh, if any, ignoring its outcome."""
        await self._refresh_flight.wait()

    # ------------------------------------------------------------------ scopes

    def grid(self, app_id: str | int, grid_id: str | int, box: GridBox | None = None) -> GridScope:
        """One grid, bound once: the grid calls with the app and grid filled in.

        The box is learned from the first :meth:`GridScope.mint_token`, or pass it here.
        """
        return GridScope(self.grids, self.channels, app_id, grid_id, box, self.udp)

    def world(self, app_id: str | int) -> WorldClient:
        """The app-scoped realtime facade: actors that remember their chunk, over ``udp``."""
        return WorldClient(app_id, self.udp)

    def kit(self, app_id: str | int, **options: Any) -> GameKitClient:
        """The app-scoped Game Kit: typed clients for the ck-exec starter hubs (``world``,
        ``matchmaking``, ``sessions``, ``npcs``), ``topology``, ``spectate``, ``emotes``,
        ``shards`` and ``social`` (parties, guilds and chat rooms). Options are
        :class:`~crowdypy.kit.GameKitClient`'s."""

        async def who_am_i() -> str | None:
            me = await self.users.me()
            user_id = (me or {}).get("userId")
            return None if user_id is None else str(user_id)

        return GameKitClient(
            app_id,
            self.game_apps,
            teams=self.teams,
            channels=self.channels,
            udp=self.udp,
            exec=self.exec,
            who_am_i=who_am_i,
            **options,
        )

    # -------------------------------------------------------- moving the endpoint

    @property
    def graphql_endpoint(self) -> str:
        return self.graphql.endpoint

    def move_to_datacenter(self, move: DatacenterMove) -> bool:
        """Follow a ``WRONG_DATACENTER`` refusal: move HTTP and realtime endpoints together.

        Returns ``False`` (and moves nothing) when the endpoint is the one already held,
        so the transport's single retry cannot loop, and when the client may not follow the
        target (:func:`crowdypy.estate.why_not_follow`: outside this client's estate,
        another IP address, or ``http`` for a client on ``https``).
        """
        target = move.application_api_url
        if not target:
            return False
        endpoint = graphql_endpoint(target) or target
        if not self._move_requests(endpoint, graphql_endpoint(move.application_api_ws_url)):
            return False
        if self.udp.connection is not None:
            # Assignment comes through the API client, so it now answers from the new
            # datacenter; without this the UDP session would stay in the old one.
            self.udp.connection.request_reassignment()
        self._logger.info("moved to %s", move.app_datacenter or endpoint)
        return True

    def _may_move(self, http: str, ws: str | None) -> bool:
        """Whether this client may make a server-named move to ``http`` for its requests
        and, when given, ``ws`` for its WebSocket endpoint
        (:func:`crowdypy.estate.why_not_move`). The move is refused whole when either
        address fails, and a refusal is logged once for each address.

        A move target comes from the server over an authenticated connection. The rule
        bounds what one compromised instance may ASK for, since the bearer token follows the
        move: an address on this client's estate, the same host when either is an IP
        address, ``https`` (``wss``) for a client that is on ``https``, and a host written
        in plain ASCII with no percent sign."""
        current = self.graphql.get_endpoint()
        refused = why_not_move(current, http, ws)
        if refused is None:
            return True
        target = ws if refused.web_socket and ws else http
        said = f"{target} {refused.why}"
        if said not in self._refused_moves and len(self._refused_moves) < _REFUSED_MOVES_SAID:
            self._refused_moves.add(said)
            self._logger.warning(
                "refused to follow a server-named %s address (%s): %s; staying on %s",
                "WebSocket" if refused.web_socket else "API",
                _address_for_log(target),
                refused.why,
                current,
            )
        return False

    def active_app_id(self) -> str | None:
        """The app this client plays: the app of the app token given to
        :meth:`set_app_token` (or held since a refresh), otherwise the ``app_id`` the client
        was built with. ``None`` when neither names one. Re-discovery asks about it."""
        return self.app_token.app_id if self.app_token is not None else self.app_id

    def _move_requests(self, http: str, ws: str | None) -> bool:
        """Point requests at ``http`` (a GraphQL endpoint) and the WebSocket endpoint with
        them; False, with nothing moved, for the endpoint already held and for a target
        this client may not make (:meth:`_may_move`). A live realtime connection and an
        open subscription are left as they are.

        THE ONE FUNCTION EVERY MOVE GOES THROUGH: a ``WRONG_DATACENTER`` refusal, a
        re-discovery's answer, the fall back to the shared origin and a refresh's answer.
        Anything new that follows an address a server names moves the client here, so that
        the estate rule, the IP rule and the scheme rule hold for it."""
        if http == self.graphql.get_endpoint():
            return False
        # A client that has a WebSocket endpoint keeps it on the same instance: HTTP moving
        # alone would split one session over two instances.
        if ws is None and self.ws_endpoint is not None:
            ws = _ws_form(http)
        # Both addresses are asked about together, and the move is refused whole when either
        # fails: the bearer goes to both.
        if not self._may_move(http, ws):
            return False
        self.graphql.set_endpoint(http)
        if ws:
            self.ws_endpoint = ws
        return True

    async def _rediscover_after_unreachable(self, gone: UnreachableEndpoint) -> None:
        # ``rediscover_after_failures`` requests in a row got no answer from the endpoint.
        # It is named to the re-discovery, so an answer that sends the client back to it is
        # not followed.
        app_id = self.active_app_id()
        if app_id is not None or not self._asks_shared_origin:
            self._logger.warning(
                "%d requests in a row got no answer from %s (%s); re-discovering an endpoint",
                gone.failures,
                gone.endpoint,
                gone.last_error,
            )
        await self.rediscover_away_from(app_id, [gone.endpoint])

    async def rediscover_endpoint(self, app_id: str | None) -> bool:
        """Ask the discovery origin where this app lives now; True when the client moved.

        Concurrent triggers (a failed assignment, requests that got no answer) share one
        attempt. An answer that names the endpoint already held is no move. It shares the
        addresses :meth:`rediscover_away_from` remembers, so it follows no answer that names
        one of them.
        """
        return (await self._rediscover_from(app_id, (), False)).moved

    async def rediscover_away_from(
        self, app_id: str | None, unreachable: Iterable[str] = ()
    ) -> RediscoverResult:
        """Ask where to go, having failed to reach ``unreachable``, and say what happened
        (0.42.0; CrowdyCPP's ``rediscoverEndpoint(appId, unreachable)``). Call it when you
        have your own evidence that the address in use does not answer. The request path
        calls it by itself after ``rediscover_after_failures`` requests in a row got no
        answer, with :meth:`active_app_id`.

        ``unreachable`` are URLs or hosts (``https://ck-va-2.example.com/graphql``,
        ``ck-va-2.example.com``) the caller could not reach. They are remembered with the
        ones the request path could not reach: at most 8 addresses, each for 5 minutes
        (:class:`~crowdypy.reach.UnreachableAddresses`). The address in use counts as one of
        them for this call.

        The shared origin's answer is followed unless it names a remembered address or the
        one in use. Then the client falls back to the shared origin itself
        (``discovery_url``) as its endpoint: that is the address that answered the question,
        where an instance's own name may be gone. Requests then go through the shared origin
        until something moves the client again (a ``WRONG_DATACENTER`` answer, a refresh's
        answer, another re-discovery). The follow rule
        (:func:`crowdypy.estate.why_not_follow`) holds for the fall back as for any move. A live realtime connection is left as it is.

        The result says whether the client ``moved``, the ``endpoint`` now in use, whether
        that is ``on_shared_origin``, and ``nowhere_else`` when the call asked and found no
        other place to go. Never raises for a failed lookup; concurrent calls share one
        attempt and its result.
        """
        return await self._rediscover_from(app_id, unreachable, True)

    def _rediscover_result(self, moved: bool, nowhere_else: bool) -> RediscoverResult:
        endpoint = self.graphql.get_endpoint()
        shared = address_key(self.discovery_url)
        return RediscoverResult(
            moved=moved,
            endpoint=endpoint,
            on_shared_origin=bool(shared) and shared == address_key(endpoint),
            nowhere_else=nowhere_else,
        )

    async def _rediscover_from(
        self, app_id: str | None, unreachable: Iterable[str], current_counts: bool
    ) -> RediscoverResult:
        """Both forms. ``current_counts`` is :meth:`rediscover_away_from`'s rule that the
        address in use is one the caller could not reach."""
        if isinstance(unreachable, str):
            unreachable = (unreachable,)
        for url in unreachable:
            self._unreachable.remember(url)
        if self._rediscover is None:
            return self._rediscover_result(False, True)
        rediscover = self._rediscover

        async def attempt() -> RediscoverResult:
            try:
                found = await rediscover(app_id)
            except Exception:  # a callback of the caller's that raises moves nothing
                self._logger.warning("re-discovery failed", exc_info=True)
                found = None
            # No answer, or one that names no API origin. A WebSocket-only answer moves
            # nothing: HTTP staying behind would split one session over two instances.
            http = graphql_endpoint(found.http_url) if found is not None else None
            if found is None or not http:
                return self._rediscover_result(False, True)
            # The client's own question was answered BY the shared origin, so whatever was
            # remembered of it, it answers now. A callback of the caller's (a fresh mint)
            # proves nothing about it.
            if self._asks_shared_origin:
                self._unreachable.forget(self.discovery_url)

            current = self.graphql.get_endpoint()
            names_current = address_key(http) == address_key(current)
            if not self._unreachable.contains(http) and not (
                names_current and (current_counts or self._unreachable.contains(current))
            ):
                # The endpoint already held is no move: reporting one would let a caller
                # believe it had recovered while it sat on the endpoint that just failed.
                moved = self._move_requests(http, graphql_endpoint(found.ws_url))
                return self._rediscover_result(moved, not moved)

            # THE ANSWER NAMES AN ADDRESS THIS CLIENT COULD NOT REACH. The shared origin
            # names what it believes is serving; following it would be a move from one
            # address that does not answer to another, or no move at all. The shared origin
            # itself has just answered this question, so it becomes the endpoint.
            shared = graphql_endpoint(self.discovery_url)
            if (
                not shared
                or address_key(shared) == address_key(current)
                or self._unreachable.contains(shared)
            ):
                self._logger.warning(
                    "re-discovery named %s, which this client could not reach, and there is "
                    "nowhere else to go; staying on %s",
                    http,
                    current,
                )
                return self._rediscover_result(False, True)
            moved = self._move_requests(shared, None)
            self._logger.warning(
                "re-discovery named %s, which this client could not reach; %s the shared origin %s",
                http,
                "using" if moved else "could not move to",
                shared,
            )
            return self._rediscover_result(moved, not moved)

        return await self._rediscover_flight.run(attempt)

    def follow_refresh_address(self, answer: AppTokenResponse | Mapping[str, Any]) -> bool:
        """Point this client's requests at the address a refresh's answer names (0.42.0, for
        Application API v2.95.1 and later; CrowdyCPP's ``followRefreshAddress``); True when
        they moved. ``portal.refresh``, :meth:`refresh_gameplay_token` and the realtime
        connection's own refresh call it with every answer, unless the client was built with
        ``follow_refresh_address=False``. Call it yourself with the answer of a refresh your
        own code made: the switch does not stop a call you make.

        From v2.95.1 a refresh is answered with the address of the instance that answered it
        while that instance stays in service. So the answer's ``application_api_url`` names
        another address than the one in use in two cases: the instance is about to be
        removed, or the call went through the shared origin. Following it takes the client
        off an instance before that instance goes, with no failed request.

        Nothing moves for an answer with no address, for the address already in use, for an
        address this client could not reach in the last minutes
        (:meth:`rediscover_away_from`), and for one this client may not follow
        (:func:`crowdypy.estate.why_not_follow`: outside its estate, another IP address, or
        ``http`` for a client on ``https``). The
        WebSocket endpoint moves with the requests, for subscriptions opened afterwards. A
        live realtime connection and an open subscription are left as they are: nothing is
        reassigned and nothing is closed.
        """
        http_url: object
        ws_url: object
        if isinstance(answer, AppTokenResponse):
            http_url = answer.application_api_url or answer.game_api_url
            ws_url = answer.application_api_ws_url or answer.game_api_ws_url
        else:
            http_url = answer.get("applicationApiUrl") or answer.get("gameApiUrl")
            ws_url = answer.get("applicationApiWsUrl") or answer.get("gameApiWsUrl")
        target = graphql_endpoint(http_url if isinstance(http_url, str) else None)
        if not target:
            return False
        current = self.graphql.get_endpoint()
        if address_key(target) == address_key(current):
            return False
        if self._unreachable.contains(target):
            self._logger.info(
                "a refresh's answer named %s, which this client could not reach; staying on %s",
                target,
                current,
            )
            return False
        moved = self._move_requests(
            target, graphql_endpoint(ws_url if isinstance(ws_url, str) else None)
        )
        if moved:
            self._logger.info("a refresh's answer moved this client's requests to %s", target)
        return moved

    # ------------------------------------------------------------------ lifecycle

    async def aclose(self) -> None:
        """Close the UDP connection and the HTTP transport, and forget the token held in memory."""
        await self.udp.disconnect()
        await self.graphql.aclose()
        self.session.set_token(None, persist=False)

    async def __aenter__(self) -> AsyncCrowdyClient:
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        await self.aclose()


def create_crowdy_client(**kwargs: object) -> AsyncCrowdyClient:
    """Build an :class:`AsyncCrowdyClient` (``crowdypy.sync`` has the blocking factory)."""
    return AsyncCrowdyClient(**kwargs)  # type: ignore[arg-type]
