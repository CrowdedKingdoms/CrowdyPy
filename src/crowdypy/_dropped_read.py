"""Which failed reads the SDK's own waits read again: the Studio controller's build wait and
``wait_for_mod_build``. Not exported. CrowdyJS (``src/dropped-read.ts``) and CrowdyCPP
(``crowdy/graphql/dropped_read.hpp``) apply the same rule; change all three together."""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

from crowdypy.errors import (
    CrowdyHttpError,
    CrowdyNetworkError,
    CrowdyTimeoutError,
    player_fault_of,
    retry_after_ms_of,
    retry_wait_ms,
)

__all__ = ["dropped_read_wait_ms", "got_no_answer", "is_dropped_read", "retry_after_ms_of"]


def dropped_read_wait_ms(error: object, floor_ms: float) -> float:
    """How long to wait before reading again after a dropped read: the API's ``retryAfterMs``,
    never below ``floor_ms`` (the caller's own poll interval) and never more than the SDK
    waits on a server's hint (``MAX_RETRY_AFTER_WAIT_MS``, or ``floor_ms`` when that is
    longer)."""
    return max(floor_ms, retry_wait_ms(retry_after_ms_of(error)))


def got_no_answer(error: BaseException) -> bool:
    """Whether a failed request got no answer from the Application API at all: it failed on
    the network (a connection refused or dropped, or a body that does not parse), it timed
    out, or a gateway in front of the API answered 502, 503 or 504 with no GraphQL errors in
    the body. Narrower than :func:`is_dropped_read`: a refusal is an answer, ``PLATFORM_BUSY``
    included, and so is any other HTTP status. CrowdyJS's ``gotNoAnswer``.

    It is the rule for the one mutation the SDK sends again, ``refreshAppToken``
    (``portal.refresh``): from Application API v2.95.0 a refresh sent again with the token
    still held answers the same new token for a minute. Every other mutation is still sent
    once. The transport also counts by it the requests in a row that an endpoint did not
    answer (``AsyncGraphQLClient.set_unreachable_handler``)."""
    if isinstance(error, (CrowdyNetworkError, CrowdyTimeoutError)):
        return True
    return (
        isinstance(error, CrowdyHttpError)
        and error.status in (502, 503, 504)
        and _graphql_errors_in(error.body) is None
    )


def is_dropped_read(error: BaseException) -> bool:
    """Whether a failed read is worth reading again: nothing came back (a network failure, a
    body that does not parse, or a timeout), what came back is not the API's answer (an HTTP
    5xx or 429 without GraphQL errors), or the API said it was busy (a refusal it marks
    retryable and blames on the platform, ``PLATFORM_BUSY``). A GraphQL refusal, any other HTTP
    status, a ``CrowdyProtocolError`` (the SDK refused what came back) and a cancellation are
    answers, and reading again would only repeat them."""
    if isinstance(error, (CrowdyNetworkError, CrowdyTimeoutError)):
        return True
    if isinstance(error, CrowdyHttpError):
        if error.status < 500 and error.status != 429:
            return False
        errors = _graphql_errors_in(error.body)
        return errors is None or _is_busy(errors[0])
    return _is_busy(error)


def _is_busy(value: object) -> bool:
    fault = player_fault_of(value)
    return fault is not None and fault.blame == "PLATFORM" and fault.retryable


def _graphql_errors_in(body: str) -> list[Mapping[str, Any]] | None:
    try:
        parsed = json.loads(body)
    except ValueError:
        return None
    errors = parsed.get("errors") if isinstance(parsed, dict) else None
    if not isinstance(errors, list) or not errors or not isinstance(errors[0], Mapping):
        return None
    return errors
