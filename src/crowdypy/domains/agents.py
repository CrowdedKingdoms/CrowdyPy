"""AI agent registration, revocable ``cka_`` credentials, and headless sign-in (``client.agents``).

Async source: ``crowdypy._sync.domains.agents`` is generated from this module.
"""

from __future__ import annotations

import builtins
from collections.abc import Mapping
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
    """AI agent lifecycle, ``cka_`` credentials, and headless sign-in."""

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

    async def create(
        self, input: inputs.CreateMyAgentInput | Mapping[str, Any]
    ) -> dict[str, Any]:
        """Register a new person-owned AI agent under the signed-in verified 18+ account."""
        result: dict[str, Any] = await self._request(ops.CREATE_MY_AGENT, {"input": input})
        return result

    async def update(
        self, input: inputs.UpdateMyAgentInput | Mapping[str, Any]
    ) -> dict[str, Any]:
        """Rename, disable or enable a person-owned AI agent."""
        result: dict[str, Any] = await self._request(ops.UPDATE_MY_AGENT, {"input": input})
        return result

    async def end_sessions(self, user_id: str | int) -> bool:
        """Immediately end every live session of one person-owned AI agent."""
        return bool(
            await self._request(ops.END_MY_AGENT_SESSIONS, {"userId": bigint(user_id)})
        )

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
        result: dict[str, Any] = await self._request(
            ops.CREATE_AGENT_CREDENTIAL, {"input": input}
        )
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
