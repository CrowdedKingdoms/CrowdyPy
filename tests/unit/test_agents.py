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
        assert seen[0][1]["variables"] == {"input": {"appId": "42", "sessionTtlSeconds": 3600}}
    finally:
        await http_client.aclose()


def test_sync_client_exposes_agents_domain() -> None:
    client = crowdypy.CrowdyClient(http_url="https://ck.dev.crowdedkingdoms.com")
    assert hasattr(client, "agents")
    for method in (
        "sign_in",
        "readiness",
        "set_model_provider_consent",
        "external_agent_apps",
        "available_models",
        "controllers",
        "controlled_agents",
        "set_access_mode",
        "grant_controller",
        "revoke_controller",
        "my_controller_policy",
        "send_command",
        "commands",
        "poll_commands",
        "ack_command",
        "report_heartbeat",
        "live_status",
        "usage",
        "set_spend_cap",
        "audit_events",
    ):
        assert hasattr(client.agents, method), f"missing sync agents.{method}"
    assert hasattr(client.apps, "set_agent_policy")


@pytest.mark.asyncio
async def test_agents_hub_methods_dispatch_expected_variables() -> None:
    seen: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode())
        seen.append(body)
        op = body.get("operationName", "")
        if op == "MyAgentReadiness":
            return httpx.Response(
                200, json={"data": {"myAgentReadiness": {"isAdultVerified": True}}}
            )
        if op == "ExternalAgentApps":
            return httpx.Response(
                200, json={"data": {"externalAgentApps": [{"appId": "42", "name": "Demo"}]}}
            )
        if op == "SetAgentAccessMode":
            return httpx.Response(
                200, json={"data": {"setAgentAccessMode": {"accessMode": "ALLOWLIST"}}}
            )
        if op == "SendAgentCommand":
            return httpx.Response(
                200, json={"data": {"sendAgentCommand": {"commandId": "1", "kind": "STOP"}}}
            )
        if op == "PollAgentCommands":
            return httpx.Response(200, json={"data": {"pollAgentCommands": []}})
        if op == "ReportAgentHeartbeat":
            return httpx.Response(200, json={"data": {"reportAgentHeartbeat": {"online": True}}})
        if op == "SetAgentSpendCap":
            return httpx.Response(
                200, json={"data": {"setAgentSpendCap": {"dailySpendLimitMicrousd": "500000"}}}
            )
        return httpx.Response(200, json={"data": {}})

    http_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    client = AsyncCrowdyClient(
        http_url="https://ck.dev.crowdedkingdoms.com",
        http_client=http_client,
    )
    try:
        r = await client.agents.readiness(app_ids=["42"])
        assert r["isAdultVerified"] is True
        apps = await client.agents.external_agent_apps(query="demo", limit=5)
        assert apps[0]["appId"] == "42"
        m = await client.agents.set_access_mode({"agentUserId": "777", "accessMode": "ALLOWLIST"})
        assert m["accessMode"] == "ALLOWLIST"
        cmd = await client.agents.send_command({"agentUserId": "777", "kind": "STOP"})
        assert cmd["kind"] == "STOP"
        polled = await client.agents.poll_commands(limit=5)
        assert polled == []
        hb = await client.agents.report_heartbeat({"status": "idle"})
        assert hb["online"] is True
        cap = await client.agents.set_spend_cap(
            {"agentUserId": "777", "dailySpendLimitMicrousd": "500000"}
        )
        assert cap["dailySpendLimitMicrousd"] == "500000"
        assert len(seen) == 7
    finally:
        await http_client.aclose()
