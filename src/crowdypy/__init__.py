"""CrowdyPy: the official Python SDK for Crowded Kingdoms.

Typed clients for the platform's one GraphQL API (identity, studio administration, world
data, ck-exec) and a native UDP replication core, CrowdyCPP's, bound with nanobind.

    import crowdypy

    identity = crowdypy.AsyncCrowdyClient(http_url="https://ck.dev.crowdedkingdoms.com")
    await identity.auth.login("player@example.com", "correct-horse-battery")
    minted = await identity.portal.mint_app_token(app_id)
    game = crowdypy.AsyncCrowdyClient(http_url=minted.application_api_url, discovery_url=minted.discovery_url)
    game.set_app_token(minted)

Names resolve lazily, so ``import crowdypy`` stays cheap; ``crowdypy.sync`` is the blocking
client.
"""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING, Any

from crowdypy._default_origin import (
    CROWDY_DEFAULT_HOST,
    CROWDY_DEFAULT_HTTP_ORIGIN,
    CROWDY_DEFAULT_TIER,
    CROWDY_DEFAULT_WS_ORIGIN,
)
from crowdypy._version import __version__

_LAZY: dict[str, str] = {
    # clients and transport
    "AsyncCrowdyClient": "crowdypy.client",
    "create_crowdy_client": "crowdypy.client",
    "CrowdyClient": "crowdypy._sync.client",
    "AsyncGraphQLClient": "crowdypy.graphql",
    "GraphQLClient": "crowdypy._sync.graphql",
    "Operation": "crowdypy._operation",
    "GridBox": "crowdypy._grid",
    "GridChunk": "crowdypy._grid",
    "GridScope": "crowdypy.grid_scope",
    "WorldClient": "crowdypy.world",
    "ActorClient": "crowdypy.world",
    "GameKitClient": "crowdypy.kit",
    "run_optimistic_action": "crowdypy.kit",
    "WorldSessionCore": "crowdypy.stores",
    "create_world_session": "crowdypy.stores",
    "GraphQLSubscriptions": "crowdypy.subscriptions",
    "AsyncExecConnection": "crowdypy.exec_gateway",
    "ExecConnection": "crowdypy.exec_gateway",
    "EXEC_CLOSE_ACCESS_ENDED": "crowdypy.exec_gateway",
    # the player pass (ck-exec 0.27.0, Application API v2.96.0)
    "EXEC_PASS_MAX_BYTES": "crowdypy.exec_gateway",
    "ExecVouchReply": "crowdypy.exec_gateway",
    "EXEC_PASS_REQUIRED": "crowdypy.domains.exec",
    "EXEC_PASS_INVALID": "crowdypy.domains.exec",
    "ExecCallAsPolicy": "crowdypy.domains.exec",
    "PlayerPass": "crowdypy.domains.portal",
    # errors
    "ACCESS_NOT_GRANTED_CODE": "crowdypy.errors",
    "ACCOUNT_BLOCKED_CODE": "crowdypy.errors",
    "ACCESS_REVOKED_CODE": "crowdypy.errors",
    "ACCESS_SUSPENDED_CODE": "crowdypy.errors",
    "ACTOR_EXISTS_CODE": "crowdypy.errors",
    "AGE_REQUIRED_CODE": "crowdypy.errors",
    "AGE_REQUIREMENT_NOT_MET_CODE": "crowdypy.errors",
    "APP_PAUSED_CODE": "crowdypy.errors",
    "APP_UNAVAILABLE_CODE": "crowdypy.errors",
    "ASSERTION_REJECTED_CODE": "crowdypy.errors",
    "EMAIL_CONFIRMATION_REQUIRED_CODE": "crowdypy.errors",
    "GROUP_LIMIT_REACHED_CODE": "crowdypy.errors",
    "APP_LIMIT_REACHED_CODE": "crowdypy.errors",
    "GROUP_MEMBER_BANNED_CODE": "crowdypy.errors",
    "LEGAL_ACCEPTANCE_REQUIRED_CODE": "crowdypy.errors",
    "MANAGED_PLAYER_NOT_ALLOWED_CODE": "crowdypy.errors",
    "MINECRAFT_VERIFICATION_FAILED_CODE": "crowdypy.errors",
    "MINECRAFT_VERIFICATION_UNAVAILABLE_CODE": "crowdypy.errors",
    "ORG_LEGAL_ACCEPTANCE_REQUIRED_CODE": "crowdypy.errors",
    "ORG_TOKEN_REQUIRED_CODE": "crowdypy.errors",
    "APP_TOKEN_REQUIRED_CODE": "crowdypy.errors",
    "FLEET_SESSION_LIMIT_CODE": "crowdypy.errors",
    "NOT_FOUND_CODE": "crowdypy.errors",
    "PLATFORM_BUSY_CODE": "crowdypy.errors",
    "PARENTAL_CONSENT_UNAVAILABLE_CODE": "crowdypy.errors",
    "SAFETY_LOG_REQUIRED_CODE": "crowdypy.errors",
    "SAFETY_MODERATOR_REQUIRED_CODE": "crowdypy.errors",
    "SOCIAL_LIMIT_REACHED_CODE": "crowdypy.errors",
    "TERRITORY_NOT_SUPPORTED_CODE": "crowdypy.errors",
    "WRONG_DATACENTER_CODE": "crowdypy.errors",
    "CrowdyAccessRefusal": "crowdypy.errors",
    "CrowdyAccountBlocked": "crowdypy.errors",
    "CrowdyGroupLimitReached": "crowdypy.errors",
    "CrowdyAppLimitReached": "crowdypy.errors",
    "CrowdyAssertionRejected": "crowdypy.errors",
    "CrowdyActorExists": "crowdypy.errors",
    "CrowdyAppPaused": "crowdypy.errors",
    "CrowdyAppUnavailableError": "crowdypy.errors",
    "CrowdyError": "crowdypy.errors",
    "CrowdyGraphQLError": "crowdypy.errors",
    "CrowdyHttpError": "crowdypy.errors",
    "CrowdyLegalAcceptanceRequired": "crowdypy.errors",
    "CrowdyMinecraftVerificationFailed": "crowdypy.errors",
    "CrowdyMissingLegalDocument": "crowdypy.errors",
    "CrowdyNetworkError": "crowdypy.errors",
    "CrowdyParentalConsentUnavailable": "crowdypy.errors",
    "CrowdyPlatformBusy": "crowdypy.errors",
    "CrowdyPlayerFault": "crowdypy.errors",
    "CrowdyProtocolError": "crowdypy.errors",
    "CrowdyRealtimeError": "crowdypy.errors",
    "CrowdyReplicationError": "crowdypy.errors",
    "CrowdyTerritoryNotSupported": "crowdypy.errors",
    "CrowdyTimeoutError": "crowdypy.errors",
    "CrowdyUserCodeFaultError": "crowdypy.errors",
    "GridScopeError": "crowdypy.errors",
    "access_refusal_of": "crowdypy.errors",
    "account_blocked_of": "crowdypy.errors",
    "age_required_of": "crowdypy.errors",
    "age_requirement_not_met_of": "crowdypy.errors",
    "assertion_rejected_of": "crowdypy.errors",
    "actor_exists_of": "crowdypy.errors",
    "app_paused_of": "crowdypy.errors",
    "group_limit_reached_of": "crowdypy.errors",
    "app_limit_reached_of": "crowdypy.errors",
    "group_member_banned_of": "crowdypy.errors",
    "legal_acceptance_required_of": "crowdypy.errors",
    "managed_player_not_allowed_of": "crowdypy.errors",
    "minecraft_verification_failed_of": "crowdypy.errors",
    "minecraft_verification_unavailable_of": "crowdypy.errors",
    "org_legal_acceptance_required_of": "crowdypy.errors",
    "org_token_required_of": "crowdypy.errors",
    "app_token_required_of": "crowdypy.errors",
    "fleet_session_limit_of": "crowdypy.errors",
    "fleet_session_not_found_of": "crowdypy.errors",
    "platform_busy_of": "crowdypy.errors",
    "parental_consent_unavailable_of": "crowdypy.errors",
    "safety_log_required_of": "crowdypy.errors",
    "safety_moderator_required_of": "crowdypy.errors",
    "social_limit_reached_of": "crowdypy.errors",
    "territory_not_supported_of": "crowdypy.errors",
    "is_app_paused": "crowdypy.errors",
    "player_fault_of": "crowdypy.errors",
    # sessions, tokens, routing
    "AuthState": "crowdypy.auth_state",
    "FileTokenStore": "crowdypy.session",
    "MemoryTokenStore": "crowdypy.session",
    "SessionStore": "crowdypy.session",
    "TokenStore": "crowdypy.session",
    "LbCookieStore": "crowdypy.lb_cookie",
    "DatacenterMove": "crowdypy.datacenter_redirect",
    "move_from_error": "crowdypy.datacenter_redirect",
    "move_from_errors": "crowdypy.datacenter_redirect",
    "is_same_estate": "crowdypy.estate",
    "may_follow": "crowdypy.estate",
    "why_not_follow": "crowdypy.estate",
    "Endpoint": "crowdypy.rediscover",
    "create_bootstrap_rediscover": "crowdypy.rediscover",
    "create_mint_rediscover": "crowdypy.rediscover",
    "PkcePair": "crowdypy.pkce",
    "generate_pkce_pair": "crowdypy.pkce",
    "generate_state": "crowdypy.pkce",
    # helpers
    "SequenceAllocator": "crowdypy.utils",
    "decode_base64": "crowdypy.utils",
    "encode_base64": "crowdypy.utils",
    "generate_crowdy_uuid": "crowdypy.utils",
    "validate_chunk_coordinates": "crowdypy.utils",
    "validate_crowdy_uuid": "crowdypy.utils",
    # identity results and helpers
    "AcceptedLegalDocument": "crowdypy.domains.portal",
    "AppRuntimeGate": "crowdypy.domains.portal",
    "AppTokenResponse": "crowdypy.domains.portal",
    "CurrentServer": "crowdypy.domains.portal",
    "MemoryPkceStore": "crowdypy.domains.portal",
    "MinecraftChallenge": "crowdypy.domains.portal",
    "PortalConsentRequiredError": "crowdypy.domains.portal",
    "default_hosted_sign_in_url": "crowdypy.domains.portal",
    "is_email_confirmation_required_error": "crowdypy.domains.portal",
    "is_hosted_sign_in_required_error": "crowdypy.domains.portal",
    "is_legal_acceptance_required_error": "crowdypy.domains.portal",
    "PlayerAge": "crowdypy.domains.auth",
    "ManagedPlayerAssertionClaims": "crowdypy.domains.managed_players",
    "AuthResponse": "crowdypy.domains.auth",
    "is_already_registered_error": "crowdypy.domains.auth",
    "is_invalid_current_password_error": "crowdypy.domains.auth",
    "is_no_password_set_error": "crowdypy.domains.auth",
    "is_password_already_set_error": "crowdypy.domains.auth",
    "is_password_unconfirmed_error": "crowdypy.domains.auth",
    # domain sub-clients
    "ActorsAPI": "crowdypy.domains.actors",
    "AdminAPI": "crowdypy.domains.admin",
    "AppAccessAPI": "crowdypy.domains.app_access",
    "AppsAPI": "crowdypy.domains.apps",
    "AuthAPI": "crowdypy.domains.auth",
    "AvatarsAPI": "crowdypy.domains.avatars",
    "BillingAPI": "crowdypy.domains.billing",
    "ChannelsAPI": "crowdypy.domains.channels",
    "ChunksAPI": "crowdypy.domains.chunks",
    "CrowdyStudioAPI": "crowdypy.domains.crowdy_studio",
    "CrowdyStudioAgentAPI": "crowdypy.domains.crowdy_studio_agent",
    "CrowdyStudioGitHubTransport": "crowdypy.domains.crowdy_studio_github",
    "DiscoveryDomain": "crowdypy.domains.discovery",
    "ExecAPI": "crowdypy.domains.exec",
    "CrowdyExecError": "crowdypy.domains.exec",
    "GameAppsAPI": "crowdypy.domains.game_apps",
    "GridsAPI": "crowdypy.domains.grids",
    "HostAPI": "crowdypy.domains.host",
    "MarketplaceAPI": "crowdypy.domains.marketplace",
    "ManagedPlayersAPI": "crowdypy.domains.managed_players",
    "AgentsAPI": "crowdypy.domains.agents",
    "AGENT_CREDENTIAL_PREFIX": "crowdypy.domains.agents",
    "FleetSessionsAPI": "crowdypy.domains.fleet_sessions",
    "FleetSessionAnswer": "crowdypy.domains.fleet_sessions",
    "FleetServer": "crowdypy.domains.fleet_sessions",
    "ModerationAPI": "crowdypy.domains.moderation",
    "OrganizationsAPI": "crowdypy.domains.organizations",
    "PaymentsAPI": "crowdypy.domains.payments",
    "PlatformAPI": "crowdypy.domains.platform",
    "PlayerWalletAPI": "crowdypy.domains.player_wallet",
    "PortalAPI": "crowdypy.domains.portal",
    "QuotasAPI": "crowdypy.domains.quotas",
    "SafetyAPI": "crowdypy.domains.safety",
    "ServerStatusAPI": "crowdypy.domains.server_status",
    "SharedEnvironmentAPI": "crowdypy.domains.shared_environment",
    "StateAPI": "crowdypy.domains.state",
    "TeamsAPI": "crowdypy.domains.teams",
    "TeleportAPI": "crowdypy.domains.teleport",
    "InputLogAPI": "crowdypy.domains.input_log",
    "UsageAPI": "crowdypy.domains.usage",
    "UsersAPI": "crowdypy.domains.users",
    "VoxelsAPI": "crowdypy.domains.voxels",
    "UdpAPI": "crowdypy.domains.udp",
    "ConnectionStatus": "crowdypy.domains.udp",
    # native replication
    "AsyncReplicationConnection": "crowdypy.replication",
    "ReplicationConnection": "crowdypy.replication",
    "NotificationBatch": "crowdypy.replication",
    "Notification": "crowdypy.replication",
    "ConnState": "crowdypy.replication",
    "TokenMaterial": "crowdypy.replication",
    # fleet sessions: an organization's game server carrying its players (server side only)
    "AsyncFleetSession": "crowdypy.fleet",
    "FleetSession": "crowdypy.fleet",
    "FleetBatch": "crowdypy.fleet",
    "FleetCarryOutcome": "crowdypy.fleet",
    "FleetCarryResult": "crowdypy.fleet",
    "FleetNotCarriedError": "crowdypy.fleet",
    "FleetPlayer": "crowdypy.fleet",
    "FleetPlayerToken": "crowdypy.fleet",
    "FleetReleased": "crowdypy.fleet",
    "FleetSendRefused": "crowdypy.fleet",
    "fleet_current_server": "crowdypy.domains.fleet_sessions",
    # CrowdyCPP 0.95.0: a refused keepalive's report, why a connection could not be made, and
    # the longest wait on a server's hint
    "ActorNotPresent": "crowdypy.replication",
    "NotPresentEnd": "crowdypy.replication",
    "connect_address": "crowdypy.replication",
    "ApiFailure": "crowdypy.errors",
    "api_failure_of": "crowdypy.errors",
    "MAX_RETRY_AFTER_WAIT_MS": "crowdypy.errors",
    "retry_wait_ms": "crowdypy.errors",
    "MANAGED_PLAYERS_DELETE_MAX": "crowdypy.domains.managed_players",
    # Application API v2.95.0: an organization's open fleet sessions, and counting and
    # removing an app's recorded voxel edits
    "FleetSessionListing": "crowdypy.domains.fleet_sessions",
    "VOXEL_UPDATES_DELETE_MAX_CALLS": "crowdypy.domains.voxels",
    "VoxelUpdatesDeletion": "crowdypy.domains.voxels",
    # realtime servers v0.52.0, Application API v2.97.0 and ck-exec 0.28.0 (0.44.0): a
    # refusal that names its player, a notice that a carried player changed, and the reads
    # behind it
    "FleetPlayerChange": "crowdypy.wire",
    "FleetPlayerChanged": "crowdypy.fleet",
    "FleetPlayerChangedWhat": "crowdypy.fleet",
    "FleetPlayerRead": "crowdypy.domains.fleet_sessions",
    "PlayerChange": "crowdypy.domains.fleet_sessions",
    "PlayerChanges": "crowdypy.domains.fleet_sessions",
    "PLAYER_CHANGES_MAX_USER_IDS": "crowdypy.domains.fleet_sessions",
    "EXEC_START_FAILED": "crowdypy.domains.exec",
    "ExecHeldBack": "crowdypy.domains.exec",
    "ExecHeldBackInstance": "crowdypy.domains.exec",
    "REDIRECT_NOT_FOLLOWED": "crowdypy.graphql",
    # the addresses a client could not reach, and what a re-discovery did
    "RediscoverResult": "crowdypy.reach",
    "UnreachableAddresses": "crowdypy.reach",
    "UnreachableEndpoint": "crowdypy.reach",
    "address_key": "crowdypy.reach",
    "UNREACHABLE_ADDRESSES_MAX": "crowdypy.reach",
    "UNREACHABLE_ADDRESS_FORGET_MS": "crowdypy.reach",
    "REDISCOVER_PROBE_TIMEOUT_MS": "crowdypy.rediscover",
    # the sign-in line (0.45.0, Application API v2.99.0)
    "CrowdySignInQueue": "crowdypy.errors",
    "QUEUE_TICKET_MAX_CHARS": "crowdypy.errors",
    "SignInLine": "crowdypy.errors",
    "sign_in_queue_of": "crowdypy.errors",
    "SIGN_IN_QUEUE_MAX_TICKETS": "crowdypy.domains.portal",
    "SignInQueuePlace": "crowdypy.domains.portal",
    "SIGN_IN_LINE_DEFAULT_MAX_WAIT_MS": "crowdypy.domains.sign_in_line",
    "SIGN_IN_LINE_DEFAULT_WAIT_MS": "crowdypy.domains.sign_in_line",
    "SIGN_IN_LINE_MIN_WAIT_MS": "crowdypy.domains.sign_in_line",
    "SignInLinePlace": "crowdypy.domains.sign_in_line",
    "SignInLineStopped": "crowdypy.domains.sign_in_line",
    "SignInLineTry": "crowdypy.domains.sign_in_line",
    "wait_in_sign_in_line": "crowdypy.domains.sign_in_line",
}
_SUBMODULES = {
    "codecs",
    "enums",
    "errors",
    "exec_gateway",
    "fleet",
    "inputs",
    "kit",
    "media",
    "player_host",
    "replication",
    "stores",
    "studio",
    "subscriptions",
    "sync",
    "wire",
}

__all__ = [
    "CROWDY_DEFAULT_HOST",
    "CROWDY_DEFAULT_HTTP_ORIGIN",
    "CROWDY_DEFAULT_TIER",
    "CROWDY_DEFAULT_WS_ORIGIN",
    "__version__",
    *sorted(_LAZY),
]


def __getattr__(name: str) -> Any:
    if name in _LAZY:
        value = getattr(importlib.import_module(_LAZY[name]), name)
        globals()[name] = value
        return value
    if name in _SUBMODULES:
        module = importlib.import_module(f"crowdypy.{name}")
        globals()[name] = module
        return module
    raise AttributeError(f"module 'crowdypy' has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted({*__all__, *_SUBMODULES})


if TYPE_CHECKING:
    from crowdypy._grid import (
        GridBox as GridBox,
    )
    from crowdypy._grid import (
        GridChunk as GridChunk,
    )
    from crowdypy._operation import (
        Operation as Operation,
    )
    from crowdypy._sync.client import (
        CrowdyClient as CrowdyClient,
    )
    from crowdypy._sync.graphql import (
        GraphQLClient as GraphQLClient,
    )
    from crowdypy.auth_state import (
        AuthState as AuthState,
    )
    from crowdypy.client import (
        AsyncCrowdyClient as AsyncCrowdyClient,
    )
    from crowdypy.client import (
        create_crowdy_client as create_crowdy_client,
    )
    from crowdypy.datacenter_redirect import (
        DatacenterMove as DatacenterMove,
    )
    from crowdypy.datacenter_redirect import (
        move_from_error as move_from_error,
    )
    from crowdypy.datacenter_redirect import (
        move_from_errors as move_from_errors,
    )
    from crowdypy.domains.actors import (
        ActorsAPI as ActorsAPI,
    )
    from crowdypy.domains.admin import (
        AdminAPI as AdminAPI,
    )
    from crowdypy.domains.agents import (
        AGENT_CREDENTIAL_PREFIX as AGENT_CREDENTIAL_PREFIX,
    )
    from crowdypy.domains.agents import (
        AgentsAPI as AgentsAPI,
    )
    from crowdypy.domains.app_access import (
        AppAccessAPI as AppAccessAPI,
    )
    from crowdypy.domains.apps import (
        AppsAPI as AppsAPI,
    )
    from crowdypy.domains.auth import (
        AuthAPI as AuthAPI,
    )
    from crowdypy.domains.auth import (
        AuthResponse as AuthResponse,
    )
    from crowdypy.domains.auth import (
        PlayerAge as PlayerAge,
    )
    from crowdypy.domains.auth import (
        is_already_registered_error as is_already_registered_error,
    )
    from crowdypy.domains.auth import (
        is_invalid_current_password_error as is_invalid_current_password_error,
    )
    from crowdypy.domains.auth import (
        is_no_password_set_error as is_no_password_set_error,
    )
    from crowdypy.domains.auth import (
        is_password_already_set_error as is_password_already_set_error,
    )
    from crowdypy.domains.auth import (
        is_password_unconfirmed_error as is_password_unconfirmed_error,
    )
    from crowdypy.domains.avatars import (
        AvatarsAPI as AvatarsAPI,
    )
    from crowdypy.domains.billing import (
        BillingAPI as BillingAPI,
    )
    from crowdypy.domains.channels import (
        ChannelsAPI as ChannelsAPI,
    )
    from crowdypy.domains.chunks import (
        ChunksAPI as ChunksAPI,
    )
    from crowdypy.domains.crowdy_studio import (
        CrowdyStudioAPI as CrowdyStudioAPI,
    )
    from crowdypy.domains.crowdy_studio_agent import (
        CrowdyStudioAgentAPI as CrowdyStudioAgentAPI,
    )
    from crowdypy.domains.crowdy_studio_github import (
        CrowdyStudioGitHubTransport as CrowdyStudioGitHubTransport,
    )
    from crowdypy.domains.discovery import (
        DiscoveryDomain as DiscoveryDomain,
    )
    from crowdypy.domains.exec import (
        EXEC_PASS_INVALID as EXEC_PASS_INVALID,
    )
    from crowdypy.domains.exec import (
        EXEC_PASS_REQUIRED as EXEC_PASS_REQUIRED,
    )
    from crowdypy.domains.exec import (
        EXEC_START_FAILED as EXEC_START_FAILED,
    )
    from crowdypy.domains.exec import (
        CrowdyExecError as CrowdyExecError,
    )
    from crowdypy.domains.exec import (
        ExecAPI as ExecAPI,
    )
    from crowdypy.domains.exec import (
        ExecCallAsPolicy as ExecCallAsPolicy,
    )
    from crowdypy.domains.exec import (
        ExecHeldBack as ExecHeldBack,
    )
    from crowdypy.domains.exec import (
        ExecHeldBackInstance as ExecHeldBackInstance,
    )
    from crowdypy.domains.fleet_sessions import (
        PLAYER_CHANGES_MAX_USER_IDS as PLAYER_CHANGES_MAX_USER_IDS,
    )
    from crowdypy.domains.fleet_sessions import (
        FleetPlayerRead as FleetPlayerRead,
    )
    from crowdypy.domains.fleet_sessions import (
        FleetServer as FleetServer,
    )
    from crowdypy.domains.fleet_sessions import (
        FleetSessionAnswer as FleetSessionAnswer,
    )
    from crowdypy.domains.fleet_sessions import (
        FleetSessionListing as FleetSessionListing,
    )
    from crowdypy.domains.fleet_sessions import (
        FleetSessionsAPI as FleetSessionsAPI,
    )
    from crowdypy.domains.fleet_sessions import (
        PlayerChange as PlayerChange,
    )
    from crowdypy.domains.fleet_sessions import (
        PlayerChanges as PlayerChanges,
    )
    from crowdypy.domains.fleet_sessions import fleet_current_server as fleet_current_server
    from crowdypy.domains.game_apps import (
        GameAppsAPI as GameAppsAPI,
    )
    from crowdypy.domains.grids import (
        GridsAPI as GridsAPI,
    )
    from crowdypy.domains.host import (
        HostAPI as HostAPI,
    )
    from crowdypy.domains.input_log import (
        InputLogAPI as InputLogAPI,
    )
    from crowdypy.domains.managed_players import (
        MANAGED_PLAYERS_DELETE_MAX as MANAGED_PLAYERS_DELETE_MAX,
    )
    from crowdypy.domains.managed_players import (
        ManagedPlayerAssertionClaims as ManagedPlayerAssertionClaims,
    )
    from crowdypy.domains.managed_players import (
        ManagedPlayersAPI as ManagedPlayersAPI,
    )
    from crowdypy.domains.marketplace import (
        MarketplaceAPI as MarketplaceAPI,
    )
    from crowdypy.domains.moderation import (
        ModerationAPI as ModerationAPI,
    )
    from crowdypy.domains.organizations import (
        OrganizationsAPI as OrganizationsAPI,
    )
    from crowdypy.domains.payments import (
        PaymentsAPI as PaymentsAPI,
    )
    from crowdypy.domains.platform import (
        PlatformAPI as PlatformAPI,
    )
    from crowdypy.domains.player_wallet import (
        PlayerWalletAPI as PlayerWalletAPI,
    )
    from crowdypy.domains.portal import (
        SIGN_IN_QUEUE_MAX_TICKETS as SIGN_IN_QUEUE_MAX_TICKETS,
    )
    from crowdypy.domains.portal import (
        AcceptedLegalDocument as AcceptedLegalDocument,
    )
    from crowdypy.domains.portal import (
        AppRuntimeGate as AppRuntimeGate,
    )
    from crowdypy.domains.portal import (
        AppTokenResponse as AppTokenResponse,
    )
    from crowdypy.domains.portal import (
        CurrentServer as CurrentServer,
    )
    from crowdypy.domains.portal import (
        MemoryPkceStore as MemoryPkceStore,
    )
    from crowdypy.domains.portal import (
        MinecraftChallenge as MinecraftChallenge,
    )
    from crowdypy.domains.portal import (
        PlayerPass as PlayerPass,
    )
    from crowdypy.domains.portal import (
        PortalAPI as PortalAPI,
    )
    from crowdypy.domains.portal import (
        PortalConsentRequiredError as PortalConsentRequiredError,
    )
    from crowdypy.domains.portal import (
        SignInQueuePlace as SignInQueuePlace,
    )
    from crowdypy.domains.portal import (
        default_hosted_sign_in_url as default_hosted_sign_in_url,
    )
    from crowdypy.domains.portal import (
        is_email_confirmation_required_error as is_email_confirmation_required_error,
    )
    from crowdypy.domains.portal import (
        is_hosted_sign_in_required_error as is_hosted_sign_in_required_error,
    )
    from crowdypy.domains.portal import (
        is_legal_acceptance_required_error as is_legal_acceptance_required_error,
    )
    from crowdypy.domains.quotas import (
        QuotasAPI as QuotasAPI,
    )
    from crowdypy.domains.safety import (
        SafetyAPI as SafetyAPI,
    )
    from crowdypy.domains.server_status import (
        ServerStatusAPI as ServerStatusAPI,
    )
    from crowdypy.domains.shared_environment import (
        SharedEnvironmentAPI as SharedEnvironmentAPI,
    )
    from crowdypy.domains.sign_in_line import (
        SIGN_IN_LINE_DEFAULT_MAX_WAIT_MS as SIGN_IN_LINE_DEFAULT_MAX_WAIT_MS,
    )
    from crowdypy.domains.sign_in_line import (
        SIGN_IN_LINE_DEFAULT_WAIT_MS as SIGN_IN_LINE_DEFAULT_WAIT_MS,
    )
    from crowdypy.domains.sign_in_line import (
        SIGN_IN_LINE_MIN_WAIT_MS as SIGN_IN_LINE_MIN_WAIT_MS,
    )
    from crowdypy.domains.sign_in_line import (
        SignInLinePlace as SignInLinePlace,
    )
    from crowdypy.domains.sign_in_line import (
        SignInLineStopped as SignInLineStopped,
    )
    from crowdypy.domains.sign_in_line import (
        SignInLineTry as SignInLineTry,
    )
    from crowdypy.domains.sign_in_line import (
        wait_in_sign_in_line as wait_in_sign_in_line,
    )
    from crowdypy.domains.state import (
        StateAPI as StateAPI,
    )
    from crowdypy.domains.teams import (
        TeamsAPI as TeamsAPI,
    )
    from crowdypy.domains.teleport import (
        TeleportAPI as TeleportAPI,
    )
    from crowdypy.domains.udp import (
        ConnectionStatus as ConnectionStatus,
    )
    from crowdypy.domains.udp import (
        UdpAPI as UdpAPI,
    )
    from crowdypy.domains.usage import (
        UsageAPI as UsageAPI,
    )
    from crowdypy.domains.users import (
        UsersAPI as UsersAPI,
    )
    from crowdypy.domains.voxels import (
        VOXEL_UPDATES_DELETE_MAX_CALLS as VOXEL_UPDATES_DELETE_MAX_CALLS,
    )
    from crowdypy.domains.voxels import (
        VoxelsAPI as VoxelsAPI,
    )
    from crowdypy.domains.voxels import (
        VoxelUpdatesDeletion as VoxelUpdatesDeletion,
    )
    from crowdypy.errors import (
        ACCESS_NOT_GRANTED_CODE as ACCESS_NOT_GRANTED_CODE,
    )
    from crowdypy.errors import (
        ACCESS_REVOKED_CODE as ACCESS_REVOKED_CODE,
    )
    from crowdypy.errors import (
        ACCESS_SUSPENDED_CODE as ACCESS_SUSPENDED_CODE,
    )
    from crowdypy.errors import (
        ACCOUNT_BLOCKED_CODE as ACCOUNT_BLOCKED_CODE,
    )
    from crowdypy.errors import (
        ACTOR_EXISTS_CODE as ACTOR_EXISTS_CODE,
    )
    from crowdypy.errors import (
        AGE_REQUIRED_CODE as AGE_REQUIRED_CODE,
    )
    from crowdypy.errors import (
        AGE_REQUIREMENT_NOT_MET_CODE as AGE_REQUIREMENT_NOT_MET_CODE,
    )
    from crowdypy.errors import (
        APP_LIMIT_REACHED_CODE as APP_LIMIT_REACHED_CODE,
    )
    from crowdypy.errors import (
        APP_PAUSED_CODE as APP_PAUSED_CODE,
    )
    from crowdypy.errors import (
        APP_TOKEN_REQUIRED_CODE as APP_TOKEN_REQUIRED_CODE,
    )
    from crowdypy.errors import (
        APP_UNAVAILABLE_CODE as APP_UNAVAILABLE_CODE,
    )
    from crowdypy.errors import (
        ASSERTION_REJECTED_CODE as ASSERTION_REJECTED_CODE,
    )
    from crowdypy.errors import (
        EMAIL_CONFIRMATION_REQUIRED_CODE as EMAIL_CONFIRMATION_REQUIRED_CODE,
    )
    from crowdypy.errors import (
        FLEET_SESSION_LIMIT_CODE as FLEET_SESSION_LIMIT_CODE,
    )
    from crowdypy.errors import (
        GROUP_LIMIT_REACHED_CODE as GROUP_LIMIT_REACHED_CODE,
    )
    from crowdypy.errors import (
        GROUP_MEMBER_BANNED_CODE as GROUP_MEMBER_BANNED_CODE,
    )
    from crowdypy.errors import (
        LEGAL_ACCEPTANCE_REQUIRED_CODE as LEGAL_ACCEPTANCE_REQUIRED_CODE,
    )
    from crowdypy.errors import (
        MANAGED_PLAYER_NOT_ALLOWED_CODE as MANAGED_PLAYER_NOT_ALLOWED_CODE,
    )
    from crowdypy.errors import MAX_RETRY_AFTER_WAIT_MS as MAX_RETRY_AFTER_WAIT_MS
    from crowdypy.errors import (
        MINECRAFT_VERIFICATION_FAILED_CODE as MINECRAFT_VERIFICATION_FAILED_CODE,
    )
    from crowdypy.errors import (
        MINECRAFT_VERIFICATION_UNAVAILABLE_CODE as MINECRAFT_VERIFICATION_UNAVAILABLE_CODE,
    )
    from crowdypy.errors import (
        NOT_FOUND_CODE as NOT_FOUND_CODE,
    )
    from crowdypy.errors import (
        ORG_LEGAL_ACCEPTANCE_REQUIRED_CODE as ORG_LEGAL_ACCEPTANCE_REQUIRED_CODE,
    )
    from crowdypy.errors import (
        ORG_TOKEN_REQUIRED_CODE as ORG_TOKEN_REQUIRED_CODE,
    )
    from crowdypy.errors import (
        PARENTAL_CONSENT_UNAVAILABLE_CODE as PARENTAL_CONSENT_UNAVAILABLE_CODE,
    )
    from crowdypy.errors import (
        PLATFORM_BUSY_CODE as PLATFORM_BUSY_CODE,
    )
    from crowdypy.errors import (
        QUEUE_TICKET_MAX_CHARS as QUEUE_TICKET_MAX_CHARS,
    )
    from crowdypy.errors import (
        SAFETY_LOG_REQUIRED_CODE as SAFETY_LOG_REQUIRED_CODE,
    )
    from crowdypy.errors import (
        SAFETY_MODERATOR_REQUIRED_CODE as SAFETY_MODERATOR_REQUIRED_CODE,
    )
    from crowdypy.errors import (
        SOCIAL_LIMIT_REACHED_CODE as SOCIAL_LIMIT_REACHED_CODE,
    )
    from crowdypy.errors import (
        TERRITORY_NOT_SUPPORTED_CODE as TERRITORY_NOT_SUPPORTED_CODE,
    )
    from crowdypy.errors import (
        WRONG_DATACENTER_CODE as WRONG_DATACENTER_CODE,
    )
    from crowdypy.errors import ApiFailure as ApiFailure
    from crowdypy.errors import (
        CrowdyAccessRefusal as CrowdyAccessRefusal,
    )
    from crowdypy.errors import (
        CrowdyAccountBlocked as CrowdyAccountBlocked,
    )
    from crowdypy.errors import (
        CrowdyActorExists as CrowdyActorExists,
    )
    from crowdypy.errors import (
        CrowdyAppLimitReached as CrowdyAppLimitReached,
    )
    from crowdypy.errors import (
        CrowdyAppPaused as CrowdyAppPaused,
    )
    from crowdypy.errors import (
        CrowdyAppUnavailableError as CrowdyAppUnavailableError,
    )
    from crowdypy.errors import (
        CrowdyAssertionRejected as CrowdyAssertionRejected,
    )
    from crowdypy.errors import (
        CrowdyError as CrowdyError,
    )
    from crowdypy.errors import (
        CrowdyGraphQLError as CrowdyGraphQLError,
    )
    from crowdypy.errors import (
        CrowdyGroupLimitReached as CrowdyGroupLimitReached,
    )
    from crowdypy.errors import (
        CrowdyHttpError as CrowdyHttpError,
    )
    from crowdypy.errors import (
        CrowdyLegalAcceptanceRequired as CrowdyLegalAcceptanceRequired,
    )
    from crowdypy.errors import (
        CrowdyMinecraftVerificationFailed as CrowdyMinecraftVerificationFailed,
    )
    from crowdypy.errors import (
        CrowdyMissingLegalDocument as CrowdyMissingLegalDocument,
    )
    from crowdypy.errors import (
        CrowdyNetworkError as CrowdyNetworkError,
    )
    from crowdypy.errors import (
        CrowdyParentalConsentUnavailable as CrowdyParentalConsentUnavailable,
    )
    from crowdypy.errors import (
        CrowdyPlatformBusy as CrowdyPlatformBusy,
    )
    from crowdypy.errors import (
        CrowdyPlayerFault as CrowdyPlayerFault,
    )
    from crowdypy.errors import (
        CrowdyProtocolError as CrowdyProtocolError,
    )
    from crowdypy.errors import (
        CrowdyRealtimeError as CrowdyRealtimeError,
    )
    from crowdypy.errors import (
        CrowdyReplicationError as CrowdyReplicationError,
    )
    from crowdypy.errors import (
        CrowdySignInQueue as CrowdySignInQueue,
    )
    from crowdypy.errors import (
        CrowdyTerritoryNotSupported as CrowdyTerritoryNotSupported,
    )
    from crowdypy.errors import (
        CrowdyTimeoutError as CrowdyTimeoutError,
    )
    from crowdypy.errors import (
        CrowdyUserCodeFaultError as CrowdyUserCodeFaultError,
    )
    from crowdypy.errors import (
        GridScopeError as GridScopeError,
    )
    from crowdypy.errors import (
        SignInLine as SignInLine,
    )
    from crowdypy.errors import (
        access_refusal_of as access_refusal_of,
    )
    from crowdypy.errors import (
        account_blocked_of as account_blocked_of,
    )
    from crowdypy.errors import (
        actor_exists_of as actor_exists_of,
    )
    from crowdypy.errors import (
        age_required_of as age_required_of,
    )
    from crowdypy.errors import (
        age_requirement_not_met_of as age_requirement_not_met_of,
    )
    from crowdypy.errors import api_failure_of as api_failure_of
    from crowdypy.errors import (
        app_limit_reached_of as app_limit_reached_of,
    )
    from crowdypy.errors import (
        app_paused_of as app_paused_of,
    )
    from crowdypy.errors import (
        app_token_required_of as app_token_required_of,
    )
    from crowdypy.errors import (
        assertion_rejected_of as assertion_rejected_of,
    )
    from crowdypy.errors import (
        fleet_session_limit_of as fleet_session_limit_of,
    )
    from crowdypy.errors import (
        fleet_session_not_found_of as fleet_session_not_found_of,
    )
    from crowdypy.errors import (
        group_limit_reached_of as group_limit_reached_of,
    )
    from crowdypy.errors import (
        group_member_banned_of as group_member_banned_of,
    )
    from crowdypy.errors import (
        is_app_paused as is_app_paused,
    )
    from crowdypy.errors import (
        legal_acceptance_required_of as legal_acceptance_required_of,
    )
    from crowdypy.errors import (
        managed_player_not_allowed_of as managed_player_not_allowed_of,
    )
    from crowdypy.errors import (
        minecraft_verification_failed_of as minecraft_verification_failed_of,
    )
    from crowdypy.errors import (
        minecraft_verification_unavailable_of as minecraft_verification_unavailable_of,
    )
    from crowdypy.errors import (
        org_legal_acceptance_required_of as org_legal_acceptance_required_of,
    )
    from crowdypy.errors import (
        org_token_required_of as org_token_required_of,
    )
    from crowdypy.errors import (
        parental_consent_unavailable_of as parental_consent_unavailable_of,
    )
    from crowdypy.errors import (
        platform_busy_of as platform_busy_of,
    )
    from crowdypy.errors import (
        player_fault_of as player_fault_of,
    )
    from crowdypy.errors import retry_wait_ms as retry_wait_ms
    from crowdypy.errors import (
        safety_log_required_of as safety_log_required_of,
    )
    from crowdypy.errors import (
        safety_moderator_required_of as safety_moderator_required_of,
    )
    from crowdypy.errors import (
        sign_in_queue_of as sign_in_queue_of,
    )
    from crowdypy.errors import (
        social_limit_reached_of as social_limit_reached_of,
    )
    from crowdypy.errors import (
        territory_not_supported_of as territory_not_supported_of,
    )
    from crowdypy.estate import (
        is_same_estate as is_same_estate,
    )
    from crowdypy.estate import (
        may_follow as may_follow,
    )
    from crowdypy.estate import (
        why_not_follow as why_not_follow,
    )
    from crowdypy.exec_gateway import (
        EXEC_CLOSE_ACCESS_ENDED as EXEC_CLOSE_ACCESS_ENDED,
    )
    from crowdypy.exec_gateway import (
        EXEC_PASS_MAX_BYTES as EXEC_PASS_MAX_BYTES,
    )
    from crowdypy.exec_gateway import (
        AsyncExecConnection as AsyncExecConnection,
    )
    from crowdypy.exec_gateway import (
        ExecConnection as ExecConnection,
    )
    from crowdypy.exec_gateway import (
        ExecVouchReply as ExecVouchReply,
    )
    from crowdypy.fleet import (
        AsyncFleetSession as AsyncFleetSession,
    )
    from crowdypy.fleet import (
        FleetBatch as FleetBatch,
    )
    from crowdypy.fleet import (
        FleetCarryOutcome as FleetCarryOutcome,
    )
    from crowdypy.fleet import (
        FleetCarryResult as FleetCarryResult,
    )
    from crowdypy.fleet import (
        FleetNotCarriedError as FleetNotCarriedError,
    )
    from crowdypy.fleet import (
        FleetPlayer as FleetPlayer,
    )
    from crowdypy.fleet import (
        FleetPlayerChanged as FleetPlayerChanged,
    )
    from crowdypy.fleet import (
        FleetPlayerChangedWhat as FleetPlayerChangedWhat,
    )
    from crowdypy.fleet import (
        FleetPlayerToken as FleetPlayerToken,
    )
    from crowdypy.fleet import (
        FleetReleased as FleetReleased,
    )
    from crowdypy.fleet import (
        FleetSendRefused as FleetSendRefused,
    )
    from crowdypy.fleet import (
        FleetSession as FleetSession,
    )
    from crowdypy.graphql import (
        REDIRECT_NOT_FOLLOWED as REDIRECT_NOT_FOLLOWED,
    )
    from crowdypy.graphql import (
        AsyncGraphQLClient as AsyncGraphQLClient,
    )
    from crowdypy.grid_scope import (
        GridScope as GridScope,
    )
    from crowdypy.kit import (
        GameKitClient as GameKitClient,
    )
    from crowdypy.kit import (
        run_optimistic_action as run_optimistic_action,
    )
    from crowdypy.lb_cookie import (
        LbCookieStore as LbCookieStore,
    )
    from crowdypy.pkce import (
        PkcePair as PkcePair,
    )
    from crowdypy.pkce import (
        generate_pkce_pair as generate_pkce_pair,
    )
    from crowdypy.pkce import (
        generate_state as generate_state,
    )
    from crowdypy.reach import (
        UNREACHABLE_ADDRESS_FORGET_MS as UNREACHABLE_ADDRESS_FORGET_MS,
    )
    from crowdypy.reach import (
        UNREACHABLE_ADDRESSES_MAX as UNREACHABLE_ADDRESSES_MAX,
    )
    from crowdypy.reach import (
        RediscoverResult as RediscoverResult,
    )
    from crowdypy.reach import (
        UnreachableAddresses as UnreachableAddresses,
    )
    from crowdypy.reach import (
        UnreachableEndpoint as UnreachableEndpoint,
    )
    from crowdypy.reach import (
        address_key as address_key,
    )
    from crowdypy.rediscover import (
        REDISCOVER_PROBE_TIMEOUT_MS as REDISCOVER_PROBE_TIMEOUT_MS,
    )
    from crowdypy.rediscover import (
        Endpoint as Endpoint,
    )
    from crowdypy.rediscover import (
        create_bootstrap_rediscover as create_bootstrap_rediscover,
    )
    from crowdypy.rediscover import (
        create_mint_rediscover as create_mint_rediscover,
    )
    from crowdypy.replication import ActorNotPresent as ActorNotPresent
    from crowdypy.replication import (
        AsyncReplicationConnection as AsyncReplicationConnection,
    )
    from crowdypy.replication import (
        ConnState as ConnState,
    )
    from crowdypy.replication import (
        Notification as Notification,
    )
    from crowdypy.replication import (
        NotificationBatch as NotificationBatch,
    )
    from crowdypy.replication import NotPresentEnd as NotPresentEnd
    from crowdypy.replication import (
        ReplicationConnection as ReplicationConnection,
    )
    from crowdypy.replication import (
        TokenMaterial as TokenMaterial,
    )
    from crowdypy.replication import connect_address as connect_address
    from crowdypy.session import (
        FileTokenStore as FileTokenStore,
    )
    from crowdypy.session import (
        MemoryTokenStore as MemoryTokenStore,
    )
    from crowdypy.session import (
        SessionStore as SessionStore,
    )
    from crowdypy.session import (
        TokenStore as TokenStore,
    )
    from crowdypy.stores import (
        WorldSessionCore as WorldSessionCore,
    )
    from crowdypy.stores import (
        create_world_session as create_world_session,
    )
    from crowdypy.subscriptions import (
        GraphQLSubscriptions as GraphQLSubscriptions,
    )
    from crowdypy.utils import (
        SequenceAllocator as SequenceAllocator,
    )
    from crowdypy.utils import (
        decode_base64 as decode_base64,
    )
    from crowdypy.utils import (
        encode_base64 as encode_base64,
    )
    from crowdypy.utils import (
        generate_crowdy_uuid as generate_crowdy_uuid,
    )
    from crowdypy.utils import (
        validate_chunk_coordinates as validate_chunk_coordinates,
    )
    from crowdypy.utils import (
        validate_crowdy_uuid as validate_crowdy_uuid,
    )
    from crowdypy.wire import (
        FleetPlayerChange as FleetPlayerChange,
    )
    from crowdypy.world import (
        ActorClient as ActorClient,
    )
    from crowdypy.world import (
        WorldClient as WorldClient,
    )
