"""Finding another endpoint when the one a client holds has stopped answering.

Under direct connect ``game_api_url`` names ONE API instance. When it goes away,
retrying its hostname cannot recover; re-discovery asks something that does not die
with it (the shared discovery origin, or a fresh mint) where to go instead.

Async source; ``crowdypy._sync.rediscover`` is generated from it.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol

import httpx
import msgspec

from crowdypy._scrub import token_problem
from crowdypy.graphql import graphql_endpoint

__all__ = [
    "BOOTSTRAP_QUERY",
    "REDISCOVER_PROBE_TIMEOUT_MS",
    "REDISCOVER_PROBE_TIMEOUT_S",
    "Endpoint",
    "MintCapablePortal",
    "RediscoverFn",
    "create_bootstrap_rediscover",
    "create_mint_rediscover",
]

#: The longest the re-discovery question waits for the shared origin, in seconds. It is
#: asked on the path of a request that has just failed, which has already waited its own
#: timeout; the question is one small query, and the shared origin either answers it quickly
#: or is in no state to say where to go. CrowdyCPP's probe waits the same.
REDISCOVER_PROBE_TIMEOUT_S = 10.0
#: :data:`REDISCOVER_PROBE_TIMEOUT_S` in milliseconds, as CrowdyJS names it.
REDISCOVER_PROBE_TIMEOUT_MS = 10_000

BOOTSTRAP_QUERY = (
    "query CrowdyPyRediscover($appId: BigInt!) {\n"
    "  gameClientBootstrap(appId: $appId) { applicationApiUrl applicationApiWsUrl discoveryUrl }\n"
    "}"
)


@dataclass(frozen=True, slots=True)
class Endpoint:
    """A re-discovery answer. A ``None`` field means no answer for it, not "clear it"."""

    http_url: str | None
    ws_url: str | None


class RediscoverFn(Protocol):
    """Given the app being played (or ``None``), where should the client go?

    Must not raise: ``None`` leaves the client where it is, with its ordinary retry.
    """

    async def __call__(self, app_id: str | None) -> Endpoint | None: ...


class MintCapablePortal(Protocol):
    async def mint_app_token(self, app_id: str | int) -> Any: ...


def create_mint_rediscover(
    portal: MintCapablePortal,
    *,
    app_id: str | None = None,
    logger: logging.Logger | None = None,
) -> RediscoverFn:
    """Re-discover by minting a fresh app token on an identity client."""
    log = logger or logging.getLogger("crowdypy")
    pinned_app_id = app_id

    async def rediscover(app_id: str | None) -> Endpoint | None:
        target = pinned_app_id or app_id
        if not target:
            log.warning("Cannot re-discover: no app id. Pass one to create_mint_rediscover.")
            return None
        try:
            minted = await portal.mint_app_token(target)
        except Exception as exc:  # re-discovery must never raise into a reconnect path
            log.warning("Re-discovery via mint_app_token failed: %s", exc)
            return None
        return Endpoint(
            http_url=minted.application_api_url or minted.game_api_url,
            ws_url=minted.application_api_ws_url or minted.game_api_ws_url,
        )

    return rediscover


def create_bootstrap_rediscover(
    discovery_url: str,
    get_token: Callable[[], str | None],
    *,
    app_id: str | None = None,
    http_client: httpx.AsyncClient | None = None,
    timeout: float = REDISCOVER_PROBE_TIMEOUT_S,
    connect_timeout: float = 5.0,
    logger: logging.Logger | None = None,
) -> RediscoverFn:
    """Re-discover by asking the discovery origin's ``gameClientBootstrap``.

    ``discovery_url`` must be the load balancer (``mint_app_token``'s ``discovery_url``),
    never the instance it exists to replace. The question carries no balancer cookie, so
    the shared origin answers from any instance.
    """
    log = logger or logging.getLogger("crowdypy")
    endpoint = graphql_endpoint(discovery_url) or discovery_url
    pinned_app_id = app_id
    warned_no_app_id = False
    # Connecting waits ``connect_timeout`` at most, apart from the whole question's
    # ``timeout`` (0 sets none of its own).
    waits = httpx.Timeout(
        timeout, connect=min(timeout, connect_timeout) if connect_timeout > 0 else timeout
    )

    async def rediscover(app_id: str | None) -> Endpoint | None:
        nonlocal warned_no_app_id
        target = pinned_app_id or app_id
        if not target:
            # The shared origin is asked where an app is served, and this client cannot say
            # which. Said once: an identity client plays no app, and since 0.42.0 its
            # failing requests would otherwise say this every third time.
            if not warned_no_app_id:
                warned_no_app_id = True
                log.warning(
                    "Cannot re-discover: this client knows no app id. Build it with app_id, "
                    "give it its app token with set_app_token, or pass app_id to "
                    "create_bootstrap_rediscover."
                )
            return None
        headers = {"Content-Type": "application/json"}
        token = get_token()
        if token:
            problem = token_problem(token)
            if problem is not None:
                # The HTTP library would refuse the header and name its whole value, and
                # that text would be logged below.
                log.warning(
                    "Re-discovery was not asked: the client's token cannot travel in a "
                    "header. It is %s.",
                    problem,
                )
                return None
            headers["Authorization"] = f"Bearer {token}"
        body = msgspec.json.encode({"query": BOOTSTRAP_QUERY, "variables": {"appId": str(target)}})
        try:
            # The question carries the bearer, so it goes to the shared origin and nowhere a
            # redirect names: ``follow_redirects`` is off for this request whatever the
            # caller's ``http_client`` does, and a 3xx is an answer that names no endpoint.
            if http_client is not None:
                response = await http_client.post(
                    endpoint,
                    content=body,
                    headers=headers,
                    timeout=waits,
                    follow_redirects=False,
                )
            else:
                async with httpx.AsyncClient(follow_redirects=False) as client:
                    response = await client.post(
                        endpoint,
                        content=body,
                        headers=headers,
                        timeout=waits,
                        follow_redirects=False,
                    )
            if response.status_code < 200 or response.status_code >= 300:
                log.warning("Re-discovery via discovery_url failed: HTTP %s", response.status_code)
                return None
            found = ((msgspec.json.decode(response.content) or {}).get("data") or {}).get(
                "gameClientBootstrap"
            ) or {}
        except (httpx.LocalProtocolError, UnicodeError):
            # The HTTP client refused the request before sending. Its text names the header
            # it refused, value included, so it is not logged.
            log.warning(
                "Re-discovery via discovery_url failed: the HTTP client refused the request "
                "before sending."
            )
            return None
        except Exception as exc:  # re-discovery must never raise into a reconnect path
            log.warning("Re-discovery via discovery_url failed: %s", exc)
            return None
        if not found.get("applicationApiUrl") and not found.get("applicationApiWsUrl"):
            log.warning("Re-discovery returned no endpoint.")
            return None
        return Endpoint(
            http_url=found.get("applicationApiUrl"), ws_url=found.get("applicationApiWsUrl")
        )

    return rediscover
