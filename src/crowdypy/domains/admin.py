"""The studio-administration sub-clients under one namespace (``client.admin``).

Keeps the management surface a studio backend drives with a privileged token apart from
the player-facing one (sign-in, realtime, the world). These are the same instances the
client exposes at the top level: ``client.admin.billing`` is ``client.billing``.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from crowdypy.domains.app_access import AppAccessAPI
    from crowdypy.domains.apps import AppsAPI
    from crowdypy.domains.billing import BillingAPI
    from crowdypy.domains.fleet_sessions import FleetSessionsAPI
    from crowdypy.domains.game_apps import GameAppsAPI
    from crowdypy.domains.managed_players import ManagedPlayersAPI
    from crowdypy.domains.moderation import ModerationAPI
    from crowdypy.domains.organizations import OrganizationsAPI
    from crowdypy.domains.payments import PaymentsAPI
    from crowdypy.domains.quotas import QuotasAPI
    from crowdypy.domains.shared_environment import SharedEnvironmentAPI
    from crowdypy.domains.usage import UsageAPI

__all__ = ["AdminAPI"]


class AdminAPI:
    """The studio-administration sub-clients, grouped for discoverability."""

    #: Organizations, members, RBAC roles and org API tokens.
    organizations: OrganizationsAPI
    #: Org-managed players: the organization's own players and signing keys.
    managed_players: ManagedPlayersAPI
    #: Fleet sessions for the organization's own game servers (open, refresh, close, list),
    #: with the organization's org token as the client's bearer, on a server the organization
    #: runs. An admin's session with ``manage_players`` lists the open sessions and closes
    #: any of them.
    fleet_sessions: FleetSessionsAPI
    #: The app registry, routing and player-code admission policy.
    apps: AppsAPI
    #: App access tiers and per-user access grants.
    app_access: AppAccessAPI
    #: Org wallets and per-app spend budgets.
    billing: BillingAPI
    #: Payment checkouts (wallet top-ups, purchases).
    payments: PaymentsAPI
    #: Usage quotas at the org and app scope.
    quotas: QuotasAPI
    #: Replication and GraphQL usage reporting.
    usage: UsageAPI
    #: Shared-environment publishing, runtime gating and auto-billing.
    shared_environment: SharedEnvironmentAPI
    #: App grids and grid runtime-permission administration.
    grids: GameAppsAPI
    #: An app's safety reports, for its moderators (``moderate_safety``).
    moderation: ModerationAPI

    def __init__(
        self,
        *,
        organizations: OrganizationsAPI,
        managed_players: ManagedPlayersAPI,
        fleet_sessions: FleetSessionsAPI,
        apps: AppsAPI,
        app_access: AppAccessAPI,
        billing: BillingAPI,
        payments: PaymentsAPI,
        quotas: QuotasAPI,
        usage: UsageAPI,
        shared_environment: SharedEnvironmentAPI,
        grids: GameAppsAPI,
        moderation: ModerationAPI,
    ) -> None:
        self.organizations = organizations
        self.managed_players = managed_players
        self.fleet_sessions = fleet_sessions
        self.apps = apps
        self.app_access = app_access
        self.billing = billing
        self.payments = payments
        self.quotas = quotas
        self.usage = usage
        self.shared_environment = shared_environment
        self.grids = grids
        self.moderation = moderation
