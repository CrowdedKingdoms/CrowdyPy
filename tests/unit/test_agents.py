from __future__ import annotations

import json
import httpx
import pytest

import crowdypy
from crowdypy import AGENT_CREDENTIAL_PREFIX, AsyncCrowdyClient, CrowdyError


@pytest.mark.asyncio
async def test_agents_sign_in_sends_cka_bearer_and_adopts_app_token() -> None:
    seen: list[tuple[dict[str, str], dict[str, object]]] = []
    key = f"{AGENT_CREDENTIAL_PREFIX}{'b' * 64}"

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode())
        seen.append((dict(request.headers), body))
        return httpx.Response(
            200,
            json={
                "data": {
                    "signInAgent": {
                        "token": "0" * 64,
                        "gameTokenId": "9001",
                        "userId": "777",
                        "appId": "42",
                        "expiresAt": "2027-01-01T00:00:00.000Z",
                        "applicationApiUrl": "https://ck-va.dev.crowdedkingdoms.com",
                        "applicationApiWsUrl": "wss://ck-va.dev.crowdedkingdoms.com",
                        "gameApiUrl": "https://ck-va.dev.crowdedkingdoms.com",
                        "gameApiWsUrl": "wss://ck-va.dev.crowdedkingdoms.com",
                        "discoveryUrl": "https://ck.dev.crowdedkingdoms.com",
                        "launchUrl": None,
                        "playerPass": "h.p.s",
                        "runtimeGate": {"status": "ACTIVE", "reason": None},
                    }
                }
            },
        )

    http_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    client = AsyncCrowdyClient(
        http_url="https://ck.dev.crowdedkingdoms.com",
        http_client=http_client,
    )
    try:
        with pytest.raises(CrowdyError, match="cka_"):
            await client.agents.sign_in("42", agent_key="cko_not_an_agent_key")

        answer = await client.agents.sign_in("42", agent_key=key, session_ttl_seconds=3600)
        assert answer.user_id == "777"
        assert answer.app_id == "42"
        assert answer.player_pass == "h.p.s"
        assert client.get_token() == "0" * 64
        assert len(seen) == 1
        assert seen[0][0]["authorization"] == f"Bearer {key}"
        assert seen[0][1]["variables"] == {
            "input": {"appId": "42", "sessionTtlSeconds": 3600}
        }
    finally:
        await http_client.aclose()


def test_sync_client_exposes_agents_domain() -> None:
    client = crowdypy.CrowdyClient(http_url="https://ck.dev.crowdedkingdoms.com")
    assert hasattr(client, "agents")
    assert hasattr(client.agents, "sign_in")
    assert hasattr(client.apps, "set_agent_policy")
