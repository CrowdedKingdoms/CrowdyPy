"""AI agent registration, ``cka_`` credentials, headless sign-in, ACLs, commands, heartbeats, and spend caps (``client.agents``).

Async source: ``crowdypy._sync.domains.agents`` is generated from this module.
"""

from __future__ import annotations

import builtins
from collections.abc import Mapping, Sequence
from typing import Any

from crowdypy._generated import inputs
from crowdypy._generated import operations as ops
from crowdypy.domains._base import Domain, omit_none
from crowdypy.domains.portal import AppTokenResponse, PortalAPI
from crowdypy.errors import CrowdyError
from crowdypy.graphql import AsyncGraphQLClient
from crowdypy.utils import bigint

__all__ = ["AGENT_CREDENTIAL_PREFIX", "AgentsAPI"]

#: Prefix of every revocable AI agent sign-in credential (``cka_<64hex>``).
AGENT_CREDENTIAL_PREFIX = "cka_"


class AgentsAPI(Domain):
    """AI agent lifecycle, ``cka_`` credentials, headless sign-in, ACLs, commands, heartbeats, and spend caps."""

    def __init__(self, graphql: AsyncGraphQLClient, portal: PortalAPI) -> None:
        super().__init__(graphql)
        self._portal = portal

    async def sign_in(
        self,
        app_id: str | int,
        *,
        agent_key: str,
        session_ttl_seconds: int | None = None,
    ) -> AppTokenResponse:
        """Sign an AI agent into ``app_id`` using its revocable ``cka_`` credential and
        adopt the returned 30-minute app-scoped token and ``player_pass`` onto this client."""
        key = agent_key.strip() if isinstance(agent_key, str) else ""
        if not key.startswith(AGENT_CREDENTIAL_PREFIX):
            raise CrowdyError(
                f"agents.sign_in requires an AI agent credential starting with "
                f"{AGENT_CREDENTIAL_PREFIX!r}."
            )
        variables = {
            "input": omit_none(
                {
                    "appId": bigint(app_id),
                    "sessionTtlSeconds": session_ttl_seconds,
                }
            )
        }
        data = await self._graphql.request(ops.SIGN_IN_AGENT, variables, bearer=key)
        raw = data["signInAgent"] if isinstance(data, Mapping) and "signInAgent" in data else data
        return self._portal.adopt_app_token(raw)

    async def list(self) -> list[dict[str, Any]]:
        """List active person-owned AI agents belonging to the signed-in human session."""
        result: list[dict[str, Any]] = await self._request(ops.MY_AGENTS)
        return result

    async def get(self, user_id: str | int) -> dict[str, Any] | None:
        """Look up one person-owned AI agent by user id, or ``None``."""
        result: dict[str, Any] | None = await self._request(
            ops.MY_AGENT, {"userId": bigint(user_id)}
        )
        return result

    async def create(self, input: inputs.CreateMyAgentInput | Mapping[str, Any]) -> dict[str, Any]:
        """Register a new person-owned AI agent under the signed-in verified 18+ account."""
        result: dict[str, Any] = await self._request(ops.CREATE_MY_AGENT, {"input": input})
        return result

    async def update(self, input: inputs.UpdateMyAgentInput | Mapping[str, Any]) -> dict[str, Any]:
        """Update a person-owned AI agent's display name, description, defaultModel, paused, or disabled state."""
        result: dict[str, Any] = await self._request(ops.UPDATE_MY_AGENT, {"input": input})
        return result

    async def end_sessions(self, user_id: str | int) -> bool:
        """Immediately end every live session of one person-owned AI agent."""
        return bool(await self._request(ops.END_MY_AGENT_SESSIONS, {"userId": bigint(user_id)}))

    async def delete(self, user_id: str | int) -> bool:
        """Soft-delete a person-owned AI agent, revoke all credentials, and schedule erasure."""
        return bool(await self._request(ops.DELETE_MY_AGENT, {"userId": bigint(user_id)}))

    async def credentials(self, agent_user_id: str | int) -> builtins.list[dict[str, Any]]:
        """List revocable ``cka_`` credentials for a person-owned or org-owned AI agent."""
        result: builtins.list[dict[str, Any]] = await self._request(
            ops.AGENT_CREDENTIALS, {"agentUserId": bigint(agent_user_id)}
        )
        return result

    async def create_credential(
        self, input: inputs.CreateAgentCredentialInput | Mapping[str, Any]
    ) -> dict[str, Any]:
        """Mint a new revocable ``cka_`` credential for an AI agent; ``secret`` is shown once."""
        result: dict[str, Any] = await self._request(ops.CREATE_AGENT_CREDENTIAL, {"input": input})
        return result

    async def revoke_credential(
        self,
        agent_credential_id: str | int,
        *,
        end_sessions: bool | None = None,
    ) -> bool:
        """Revoke an AI agent ``cka_`` credential and (by default) end its live sessions."""
        return bool(
            await self._request(
                ops.REVOKE_AGENT_CREDENTIAL,
                omit_none(
                    {
                        "agentCredentialId": bigint(agent_credential_id),
                        "endSessions": end_sessions,
                    }
                ),
            )
        )

    # ── Workstream A: Readiness, Consent, App Picker & Models ────────────────

    async def readiness(self, *, app_ids: Sequence[str | int] | None = None) -> dict[str, Any]:
        """Read the signed-in owner's AI agent readiness checklist, wallet balance, and app consents."""
        variables = omit_none(
            {"appIds": [bigint(a) for a in app_ids] if app_ids is not None else None}
        )
        result: dict[str, Any] = await self._request(ops.MY_AGENT_READINESS, variables)
        return result

    async def set_model_provider_consent(
        self, input: inputs.SetMyModelProviderConsentInput | Mapping[str, Any]
    ) -> dict[str, Any]:
        """Record or revoke model provider-data consent for one app from a human session."""
        result: dict[str, Any] = await self._request(
            ops.SET_MY_MODEL_PROVIDER_CONSENT, {"input": input}
        )
        return result

    async def external_agent_apps(
        self, *, query: str | None = None, limit: int | None = None
    ) -> builtins.list[dict[str, Any]]:
        """Search live apps admitting external person-owned AI agents."""
        result: builtins.list[dict[str, Any]] = await self._request(
            ops.EXTERNAL_AGENT_APPS, omit_none({"query": query, "limit": limit})
        )
        return result

    async def available_models(
        self, *, app_id: str | int | None = None
    ) -> builtins.list[dict[str, Any]]:
        """List active billable models available for an agent's defaultModel setting."""
        result: builtins.list[dict[str, Any]] = await self._request(
            ops.AVAILABLE_AGENT_MODELS,
            omit_none({"appId": bigint(app_id) if app_id is not None else None}),
        )
        return result

    # ── Workstream B: Per-Agent Access Control Lists ─────────────────────────

    async def controllers(self, agent_user_id: str | int) -> builtins.list[dict[str, Any]]:
        """List explicit ALLOWLIST controller entries for one owned AI agent."""
        result: builtins.list[dict[str, Any]] = await self._request(
            ops.AGENT_CONTROLLERS, {"agentUserId": bigint(agent_user_id)}
        )
        return result

    async def controlled_agents(self) -> builtins.list[dict[str, Any]]:
        """List AI agents owned by other players that the signed-in user may control."""
        result: builtins.list[dict[str, Any]] = await self._request(ops.MY_CONTROLLED_AGENTS)
        return result

    async def set_access_mode(
        self, input: inputs.SetAgentAccessModeInput | Mapping[str, Any]
    ) -> dict[str, Any]:
        """Set an owned AI agent's controller access mode and mode-level scopes."""
        result: dict[str, Any] = await self._request(ops.SET_AGENT_ACCESS_MODE, {"input": input})
        return result

    async def grant_controller(
        self, input: inputs.GrantAgentControllerInput | Mapping[str, Any]
    ) -> dict[str, Any]:
        """Grant or update an ALLOWLIST controller entry on an owned AI agent."""
        result: dict[str, Any] = await self._request(ops.GRANT_AGENT_CONTROLLER, {"input": input})
        return result

    async def revoke_controller(
        self, input: inputs.RevokeAgentControllerInput | Mapping[str, Any]
    ) -> bool:
        """Revoke a delegated controller entry from an owned AI agent."""
        return bool(await self._request(ops.REVOKE_AGENT_CONTROLLER, {"input": input}))

    async def my_controller_policy(self, *, app_id: str | int | None = None) -> dict[str, Any]:
        """Agent app-token only: read this agent's candidate controller policy for the token's app."""
        result: dict[str, Any] = await self._request(
            ops.MY_CONTROLLER_POLICY,
            omit_none({"appId": bigint(app_id) if app_id is not None else None}),
        )
        return result

    # ── Workstream C: Remote Command Queue & Live Telemetry ──────────────────

    async def send_command(
        self, input: inputs.SendAgentCommandInput | Mapping[str, Any]
    ) -> dict[str, Any]:
        """Queue a structured remote command for an AI agent (owner or authorized controller)."""
        result: dict[str, Any] = await self._request(ops.SEND_AGENT_COMMAND, {"input": input})
        return result

    async def commands(
        self,
        agent_user_id: str | int,
        *,
        limit: int | None = None,
        status: str | None = None,
        app_id: str | int | None = None,
    ) -> builtins.list[dict[str, Any]]:
        """List recent remote commands and execution outcomes for an AI agent."""
        result: builtins.list[dict[str, Any]] = await self._request(
            ops.AGENT_COMMANDS,
            omit_none(
                {
                    "agentUserId": bigint(agent_user_id),
                    "limit": limit,
                    "status": status,
                    "appId": bigint(app_id) if app_id is not None else None,
                }
            ),
        )
        return result

    async def poll_commands(self, *, limit: int | None = None) -> builtins.list[dict[str, Any]]:
        """Agent app-token only: poll pending remote commands and transition queued commands to acked."""
        result: builtins.list[dict[str, Any]] = await self._request(
            ops.POLL_AGENT_COMMANDS, omit_none({"limit": limit})
        )
        return result

    async def ack_command(
        self, input: inputs.AckAgentCommandInput | Mapping[str, Any]
    ) -> dict[str, Any]:
        """Agent app-token only: report execution status and summary for a polled remote command."""
        result: dict[str, Any] = await self._request(ops.ACK_AGENT_COMMAND, {"input": input})
        return result

    async def report_heartbeat(
        self, input: inputs.ReportAgentHeartbeatInput | Mapping[str, Any]
    ) -> dict[str, Any]:
        """Agent app-token only: publish a live telemetry heartbeat for Studio status cards."""
        result: dict[str, Any] = await self._request(ops.REPORT_AGENT_HEARTBEAT, {"input": input})
        return result

    async def live_status(
        self, agent_user_id: str | int, *, app_id: str | int | None = None
    ) -> dict[str, Any]:
        """Read the latest live heartbeat status and saved waypoints for an AI agent."""
        result: dict[str, Any] = await self._request(
            ops.AGENT_LIVE_STATUS,
            omit_none(
                {
                    "agentUserId": bigint(agent_user_id),
                    "appId": bigint(app_id) if app_id is not None else None,
                }
            ),
        )
        return result

    # ── Workstream D: Per-Agent Costs, Spend Caps & Activity Audit ───────────

    async def usage(
        self,
        agent_user_id: str | int,
        *,
        app_id: str | int | None = None,
        window_days: int | None = None,
        recent_limit: int | None = None,
    ) -> dict[str, Any]:
        """Read owner-session per-agent model/platform usage breakdown and active caps."""
        result: dict[str, Any] = await self._request(
            ops.MY_AGENT_USAGE,
            omit_none(
                {
                    "agentUserId": bigint(agent_user_id),
                    "appId": bigint(app_id) if app_id is not None else None,
                    "windowDays": window_days,
                    "recentLimit": recent_limit,
                }
            ),
        )
        return result

    async def set_spend_cap(
        self, input: inputs.SetAgentSpendCapInput | Mapping[str, Any]
    ) -> dict[str, Any]:
        """Set or clear per-agent UTC-day and UTC-month model spend caps (micro-USD)."""
        result: dict[str, Any] = await self._request(ops.SET_AGENT_SPEND_CAP, {"input": input})
        return result

    async def audit_events(
        self, agent_user_id: str | int, *, limit: int | None = None
    ) -> builtins.list[dict[str, Any]]:
        """Read chronological sign-in, credential, ACL, pause, and spend-cap audit events."""
        result: builtins.list[dict[str, Any]] = await self._request(
            ops.AGENT_AUDIT_EVENTS,
            omit_none({"agentUserId": bigint(agent_user_id), "limit": limit}),
        )
        return result
