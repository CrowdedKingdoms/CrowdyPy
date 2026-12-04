"""Replication and GraphQL usage reporting (``client.usage``).

Read-only, and every method needs an identity session with the org's ``view_usage``
permission. ``since`` is an ISO-8601 ``DateTime`` string; byte and message counters come
back as strings because they can exceed 32 bits. :meth:`UsageAPI.app_graphql_operations`
and :meth:`UsageAPI.org_token_operations` need Application API v2.97.0.
"""

from __future__ import annotations

from typing import Any

from crowdypy._generated import operations as ops
from crowdypy._operation import inline_operation
from crowdypy.domains._base import Domain, omit_none
from crowdypy.utils import bigint

__all__ = ["UsageAPI"]


# CrowdyCPP's UsageAPI sends these; CrowdyJS wraps neither.
ORG_USAGE_SUMMARY = inline_operation(
    "OrgUsageSummary",
    "query",
    "orgUsageSummary",
    "query OrgUsageSummary($orgId: BigInt!, $since: DateTime) { orgUsageSummary(orgId: $orgId, "
    "since: $since) { orgId replicationSendBytes replicationRecvBytes graphqlSendBytes "
    "graphqlRecvBytes totalOps } }",
)
APP_USAGE_PROJECTION = inline_operation(
    "AppUsageProjection",
    "query",
    "appUsageProjection",
    "query AppUsageProjection($orgId: BigInt!, $appId: BigInt!) { appUsageProjection(orgId: "
    "$orgId, appId: $appId) { appId currentEgressBytes sufficientData daysElapsed "
    "projectedBytes freeAllowanceBytes projectedPctOfFree onTrackToExceed } }",
)
ORG_USAGE_PROJECTION = inline_operation(
    "OrgUsageProjection",
    "query",
    "orgUsageProjection",
    "query OrgUsageProjection($orgId: BigInt!) { orgUsageProjection(orgId: $orgId) { "
    "sufficientData daysElapsed totalProjectedBytes totalFreeAllowanceBytes apps { appId "
    "appName currentEgressBytes projectedBytes onTrackToExceed } } }",
)
INLINE_OPERATIONS = (ORG_USAGE_SUMMARY, APP_USAGE_PROJECTION, ORG_USAGE_PROJECTION)


class UsageAPI(Domain):
    """Usage of an organization's apps over a time window."""

    async def app_graphql_operations(
        self,
        org_id: str | int,
        app_id: str | int,
        since: str,
        limit: int | None = None,
        to: str | None = None,
    ) -> list[dict[str, Any]]:
        """An app's GraphQL operations over a time range, the largest by bytes first: what
        was called with its players' app tokens (and any other token of a signed-in account
        that names the app), summed over every player. Each row has the operation's name,
        its calls and its bytes.

        - **Read ``calls`` for the number of calls** (0.44.0): the calls of the operation
          that succeeded, one for each root field resolved. ``totalOps`` is kept as it was
          and counts each call twice (received and answered).
        - **Calls made with an org token are not here.** Read :meth:`org_token_operations`.
        - A subscription's pushes are rows of their own, named ``<operation>:push``, with
          bytes and no calls.

        ``since`` starts the range: an ISO-8601 time, or a duration back from now such as
        ``1d``, ``7d`` or ``1h``. ``limit`` defaults to 20. ``to`` ends it, exclusive
        (ISO-8601; 0.44.0); left out, the range runs until now. A ``to`` that is not after
        ``since`` is refused ``BAD_REQUEST``.

        **From 0.44.0 it needs Application API v2.97.0:** it selects ``calls`` and sends
        ``to``, which an earlier API refuses (HTTP 400).
        """
        result: list[dict[str, Any]] = await self._request(
            ops.APP_GRAPHQL_OPERATIONS,
            omit_none(
                {
                    "orgId": bigint(org_id),
                    "appId": bigint(app_id),
                    "since": since,
                    "limit": limit,
                    "to": to,
                }
            ),
        )
        return result

    async def org_token_operations(
        self,
        org_id: str | int,
        from_: str,
        *,
        to: str | None = None,
        org_token_id: str | int | None = None,
        app_id: str | int | None = None,
        per_minute: bool | None = None,
    ) -> dict[str, Any]:
        """What an organization's servers called with its org tokens between two times
        (``orgTokenOperations``; 0.44.0, Application API v2.97.0): for each operation, the
        calls and how many of them were answered with an error. Use it to see what your game
        servers ask of Crowded Kingdoms (sign-ins, fleet sessions, hub connections) without
        counting on your own side.

        - **Narrow it** to one org token (``org_token_id``, one of the organization's,
          revoked or not) or one app (``app_id``). ``per_minute`` answers a row for each
          operation in each minute it was called.
        - **The window** runs from ``from_`` (an ISO-8601 time, or a duration back from now
          such as ``15m`` or ``1h``) to ``to`` (exclusive; now when left out). A window
          that is too long is refused ``BAD_REQUEST``, and the window may be shorter with
          ``per_minute``. A minute is counted when it starts in the window.
        - **Counts are kept by the minute:** a call is in the answer a few seconds after it
          is made, and a minute is final a few seconds after it ends. Counting began with
          Application API v2.97.0; earlier calls have no rows.
        - **A call that names another organization's app, or none,** is counted with the
          calls that name no app, so the organization's total is every call.
        - **The calls a server makes with a player's app token are not here.** Read
          :meth:`app_graphql_operations` for the app.
        - It is not a billing meter.

        Needs the ``view_usage`` org permission, with a person's session: an org token and
        an app token are refused.

        The answer is ``from``, ``to`` (the window answered), ``rows`` and ``truncated``
        (true when there were more rows than one answer carries: ask for a shorter window).
        A row has ``operationName`` (the root field called: ``mintManagedPlayerToken``,
        ``openFleetSession``, ``refreshFleetSession``, ``execConnectAsServer``,
        ``fleetSessions``, and so on), ``minute`` (with ``per_minute``, the start of the
        minute the row counts; otherwise ``None``), ``calls`` (calls answered, with a
        result or an error) and ``errors`` (of those, the calls answered with an error).
        ``calls`` and ``errors`` are decimal strings.

        Raises :class:`crowdypy.errors.CrowdyGraphQLError` with ``NOT_FOUND`` for an org
        token or an app that is not the organization's, and ``BAD_REQUEST`` for a window
        that is too long.
        """
        result: dict[str, Any] = await self._request(
            ops.ORG_TOKEN_OPERATIONS,
            omit_none(
                {
                    "orgId": bigint(org_id),
                    "from": from_,
                    "to": to,
                    "orgTokenId": bigint(org_token_id) if org_token_id is not None else None,
                    "appId": bigint(app_id) if app_id is not None else None,
                    "perMinute": per_minute,
                }
            ),
        )
        return result

    async def app_summary(
        self,
        org_id: str | int,
        app_id: str | int,
        since: str,
        operation_limit: int | None = None,
    ) -> dict[str, Any]:
        """An app's replication and GraphQL byte totals plus its top operations since ``since``.

        ``operation_limit`` caps the top operations (default 20).
        """
        result: dict[str, Any] = await self._request(
            ops.APP_USAGE_SUMMARY,
            omit_none(
                {
                    "orgId": bigint(org_id),
                    "appId": bigint(app_id),
                    "since": since,
                    "operationLimit": operation_limit,
                }
            ),
        )
        return result

    async def player_pulse(self, org_id: str | int) -> dict[str, Any]:
        """An org's live concurrent players against its all-time peak.

        Also the site-wide live total (aggregate only) and the org's percentile among
        studios.
        """
        result: dict[str, Any] = await self._request(ops.PLAYER_PULSE, {"orgId": bigint(org_id)})
        return result

    async def org_summary(self, org_id: str | int, since: str | None = None) -> dict[str, Any]:
        """Replication and GraphQL byte totals and operation counts across the org's apps."""
        result: dict[str, Any] = await self._request(
            ORG_USAGE_SUMMARY, omit_none({"orgId": bigint(org_id), "since": since})
        )
        return result

    async def app_projection(self, org_id: str | int, app_id: str | int) -> dict[str, Any]:
        """A shared app's linear end-of-month egress projection from the month so far.

        ``sufficientData`` is false until three days of the month have elapsed.
        """
        result: dict[str, Any] = await self._request(
            APP_USAGE_PROJECTION, {"orgId": bigint(org_id), "appId": bigint(app_id)}
        )
        return result

    async def org_projection(self, org_id: str | int) -> dict[str, Any]:
        """The org's per-app monthly egress projections against the free allowance."""
        result: dict[str, Any] = await self._request(
            ORG_USAGE_PROJECTION, {"orgId": bigint(org_id)}
        )
        return result
