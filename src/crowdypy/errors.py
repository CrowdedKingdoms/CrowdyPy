"""Structured errors raised by CrowdyPy.

Every failure the SDK raises is a :class:`CrowdyError`. Transport problems
(:class:`CrowdyHttpError`, :class:`CrowdyNetworkError`, :class:`CrowdyTimeoutError`)
are distinct from API problems (:class:`CrowdyGraphQLError`), so a network blip can be
retried without retrying a rejected mutation.

Branch on the stable ``extensions["code"]`` (``UNAUTHENTICATED``, ``SCOPE_MISSING``,
``FORBIDDEN``, ``IDEMPOTENCY_CONFLICT``, ``RATE_LIMITED``, ...) rather than on a message.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final, Literal, TypeGuard

__all__ = [
    "ACCESS_NOT_GRANTED_CODE",
    "ACCESS_REVOKED_CODE",
    "ACCESS_SUSPENDED_CODE",
    "ACCOUNT_BLOCKED_CODE",
    "ACTOR_EXISTS_CODE",
    "AGE_REQUIRED_CODE",
    "AGE_REQUIREMENT_NOT_MET_CODE",
    "APP_LIMIT_REACHED_CODE",
    "APP_PAUSED_CODE",
    "APP_TOKEN_REQUIRED_CODE",
    "APP_UNAVAILABLE_CODE",
    "ASSERTION_REJECTED_CODE",
    "EMAIL_CONFIRMATION_REQUIRED_CODE",
    "FLEET_SESSION_LIMIT_CODE",
    "GROUP_LIMIT_REACHED_CODE",
    "GROUP_MEMBER_BANNED_CODE",
    "LEGAL_ACCEPTANCE_REQUIRED_CODE",
    "MANAGED_PLAYER_NOT_ALLOWED_CODE",
    "MAX_RETRY_AFTER_WAIT_MS",
    "MINECRAFT_VERIFICATION_FAILED_CODE",
    "MINECRAFT_VERIFICATION_UNAVAILABLE_CODE",
    "NOT_FOUND_CODE",
    "ORG_LEGAL_ACCEPTANCE_REQUIRED_CODE",
    "ORG_TOKEN_REQUIRED_CODE",
    "PARENTAL_CONSENT_UNAVAILABLE_CODE",
    "PLATFORM_BUSY_CODE",
    "QUEUE_TICKET_MAX_CHARS",
    "SAFETY_LOG_REQUIRED_CODE",
    "SAFETY_MODERATOR_REQUIRED_CODE",
    "SOCIAL_LIMIT_REACHED_CODE",
    "TERRITORY_NOT_SUPPORTED_CODE",
    "WRONG_DATACENTER_CODE",
    "ApiFailure",
    "CrowdyAccessRefusal",
    "CrowdyAccountBlocked",
    "CrowdyActorExists",
    "CrowdyAppLimitReached",
    "CrowdyAppPaused",
    "CrowdyAppUnavailableError",
    "CrowdyAssertionRejected",
    "CrowdyError",
    "CrowdyFaultBlame",
    "CrowdyGraphQLError",
    "CrowdyGroupLimitReached",
    "CrowdyHttpError",
    "CrowdyLegalAcceptanceRequired",
    "CrowdyMinecraftVerificationFailed",
    "CrowdyMissingLegalDocument",
    "CrowdyNetworkError",
    "CrowdyParentalConsentUnavailable",
    "CrowdyPlatformBusy",
    "CrowdyPlayerFault",
    "CrowdyProtocolError",
    "CrowdyRealtimeError",
    "CrowdyReplicationError",
    "CrowdySignInQueue",
    "CrowdyTerritoryNotSupported",
    "CrowdyTimeoutError",
    "CrowdyUserCodeFaultError",
    "GridScopeError",
    "SignInLine",
    "access_refusal_of",
    "account_blocked_of",
    "actor_exists_of",
    "age_required_of",
    "age_requirement_not_met_of",
    "api_failure_of",
    "app_limit_reached_of",
    "app_paused_of",
    "app_token_required_of",
    "assertion_rejected_of",
    "fleet_session_limit_of",
    "fleet_session_not_found_of",
    "group_limit_reached_of",
    "group_member_banned_of",
    "is_app_paused",
    "legal_acceptance_required_of",
    "managed_player_not_allowed_of",
    "minecraft_verification_failed_of",
    "minecraft_verification_unavailable_of",
    "org_legal_acceptance_required_of",
    "org_token_required_of",
    "parental_consent_unavailable_of",
    "platform_busy_of",
    "player_fault_of",
    "retry_after_ms_of",
    "retry_wait_ms",
    "safety_log_required_of",
    "safety_moderator_required_of",
    "sign_in_queue_of",
    "social_limit_reached_of",
    "territory_not_supported_of",
]

#: The app's datacenter is not serving clients. Carries no endpoint, on purpose.
APP_UNAVAILABLE_CODE = "APP_UNAVAILABLE"
#: The app lives in another datacenter; the error names the endpoint to move to.
WRONG_DATACENTER_CODE = "WRONG_DATACENTER"
#: An actor with this uuid already exists (HTTP 409); see :func:`actor_exists_of`.
ACTOR_EXISTS_CODE = "ACTOR_EXISTS"
#: The player's access to the app was revoked (HTTP 403).
ACCESS_REVOKED_CODE = "ACCESS_REVOKED"
#: The player is suspended from the app until a time (HTTP 403).
ACCESS_SUSPENDED_CODE = "ACCESS_SUSPENDED"
#: The player holds no access to the app (HTTP 403).
ACCESS_NOT_GRANTED_CODE = "ACCESS_NOT_GRANTED"
#: The app is paused (HTTP 403); see :func:`app_paused_of`.
APP_PAUSED_CODE = "APP_PAUSED"
#: A platform operator blocked the account (HTTP 403); see :func:`account_blocked_of`.
ACCOUNT_BLOCKED_CODE = "ACCOUNT_BLOCKED"
#: The channel or team banned the user (HTTP 403); see :func:`group_member_banned_of`.
GROUP_MEMBER_BANNED_CODE = "GROUP_MEMBER_BANNED"
#: A channel or team cap refused a join, an add or a creation (HTTP 409, ck-api v2.77.0); see
#: :func:`group_limit_reached_of`.
GROUP_LIMIT_REACHED_CODE = "GROUP_LIMIT_REACHED"
#: An organization without a funded wallet or auto-billing has as many apps as it may (HTTP 409,
#: ck-api v2.80.0), on ``createApp`` or restoring an archived app; see :func:`app_limit_reached_of`.
APP_LIMIT_REACHED_CODE = "APP_LIMIT_REACHED"
#: Something an org-managed player cannot do (HTTP 403): it has no wallet, and its mods are
#: refused where its organization has not switched them on; see
#: :func:`managed_player_not_allowed_of`.
MANAGED_PLAYER_NOT_ALLOWED_CODE = "MANAGED_PLAYER_NOT_ALLOWED"
#: A refused org-signed player assertion (HTTP 401), with the failed check in
#: ``extensions.reason``; see :func:`assertion_rejected_of`.
ASSERTION_REJECTED_CODE = "ASSERTION_REJECTED"
#: The player's organization has not accepted the current Org-Managed Players Addendum
#: (HTTP 403), on an org-managed player's sign-in and refresh and on provisioning; see
#: :func:`org_legal_acceptance_required_of`.
ORG_LEGAL_ACCEPTANCE_REQUIRED_CODE = "ORG_LEGAL_ACCEPTANCE_REQUIRED"
#: The call takes an organization's org token, from the organization's own server (HTTP 403):
#: the bearer is a session token, an app token or a fleet token; see
#: :func:`org_token_required_of`. An org token sent from a browser (a request with an
#: ``Origin`` header) is refused ``ORG_TOKEN_NOT_ALLOWED``.
ORG_TOKEN_REQUIRED_CODE = "ORG_TOKEN_REQUIRED"
#: ``extensions.code`` for "this call takes an app token" (HTTP 403, Application API
#: v2.96.0): ``portal.player_pass()`` called with a session token.
APP_TOKEN_REQUIRED_CODE = "APP_TOKEN_REQUIRED"
#: The organization holds as many fleet sessions as it may (HTTP 403), on ``openFleetSession``;
#: see :func:`fleet_session_limit_of`.
FLEET_SESSION_LIMIT_CODE = "FLEET_SESSION_LIMIT"
#: Nothing by that name that the caller may see (HTTP 404). On ``refreshFleetSession`` the
#: session expired, was closed, or was opened with another org token; see
#: :func:`fleet_session_not_found_of`.
NOT_FOUND_CODE = "NOT_FOUND"
#: The platform could not start the call in time (HTTP 503, retryable), with the wait in
#: ``extensions.retryAfterMs``; see :func:`platform_busy_of`.
PLATFORM_BUSY_CODE = "PLATFORM_BUSY"
#: The player has not accepted the current required documents (HTTP 403): the platform's
#: player documents or the app's own, listed in ``extensions.missingDocuments``; see
#: :func:`legal_acceptance_required_of`.
LEGAL_ACCEPTANCE_REQUIRED_CODE = "LEGAL_ACCEPTANCE_REQUIRED"
#: A password account made since 2026-11-11 has not confirmed its email (HTTP 403, ck-api
#: v2.65.0), at a token's mint, portal code or refresh; see
#: :func:`crowdypy.domains.portal.is_email_confirmation_required_error`.
EMAIL_CONFIRMATION_REQUIRED_CODE = "EMAIL_CONFIRMATION_REQUIRED"
#: The player's age is not known (HTTP 403), at a token's mint or refresh, or the developer
#: documents for an account with no age; see :func:`age_required_of`.
AGE_REQUIRED_CODE = "AGE_REQUIRED"
#: By age, the player may not play this (HTTP 403); see :func:`age_requirement_not_met_of`.
AGE_REQUIREMENT_NOT_MET_CODE = "AGE_REQUIREMENT_NOT_MET"
#: Crowded Kingdoms does not serve the player's country (HTTP 403); see
#: :func:`territory_not_supported_of`.
TERRITORY_NOT_SUPPORTED_CODE = "TERRITORY_NOT_SUPPORTED"
#: The app does not keep the safety log where it must (HTTP 403); see
#: :func:`safety_log_required_of`.
SAFETY_LOG_REQUIRED_CODE = "SAFETY_LOG_REQUIRED"
#: The app admits players under 18 and its organization has appointed no safety moderator
#: (HTTP 403); see :func:`safety_moderator_required_of`.
SAFETY_MODERATOR_REQUIRED_CODE = "SAFETY_MODERATOR_REQUIRED"
#: Parental consent cannot be requested right now (HTTP 503), with why in
#: ``extensions.reason``; see :func:`parental_consent_unavailable_of`.
PARENTAL_CONSENT_UNAVAILABLE_CODE = "PARENTAL_CONSENT_UNAVAILABLE"
#: The player has as many contacts, waiting requests or blocks in the app as the platform
#: allows (HTTP 409); see :func:`social_limit_reached_of`.
SOCIAL_LIMIT_REACHED_CODE = "SOCIAL_LIMIT_REACHED"
#: The Minecraft account could not be confirmed (HTTP 401), with the failed check in
#: ``extensions.reason``; see :func:`minecraft_verification_failed_of`.
MINECRAFT_VERIFICATION_FAILED_CODE = "MINECRAFT_VERIFICATION_FAILED"
#: Mojang's session service did not answer (HTTP 503, retryable); see
#: :func:`minecraft_verification_unavailable_of`.
MINECRAFT_VERIFICATION_UNAVAILABLE_CODE = "MINECRAFT_VERIFICATION_UNAVAILABLE"

CrowdyFaultBlame = Literal["PLATFORM", "AUTHOR", "BUDGET"]


class CrowdyError(Exception):
    """Base class for every error the SDK raises."""

    def __init__(self, message: str, *, cause: BaseException | object | None = None) -> None:
        super().__init__(message)
        self.message = message
        #: The underlying cause, if this error wraps another.
        self.cause = cause
        if isinstance(cause, BaseException):
            self.__cause__ = cause


class CrowdyHttpError(CrowdyError):
    """A GraphQL endpoint answered with a non-2xx HTTP status."""

    def __init__(self, status: int, body: str) -> None:
        super().__init__(f"HTTP {status}: {body}")
        self.status = status
        self.body = body


class CrowdyGraphQLError(CrowdyError):
    """A 200 response whose ``errors`` array was non-empty: the primary API error."""

    def __init__(self, errors: Sequence[Mapping[str, Any]]) -> None:
        super().__init__("; ".join(str(e.get("message", "")) for e in errors))
        #: Every GraphQL error entry from the response, in server order.
        self.graphql_errors: list[Mapping[str, Any]] = list(errors)

    @property
    def extensions(self) -> Mapping[str, Any] | None:
        """The ``extensions`` of the first error (``code``, ``remediation``, ...)."""
        if not self.graphql_errors:
            return None
        extensions = self.graphql_errors[0].get("extensions")
        return extensions if isinstance(extensions, Mapping) else None

    @property
    def code(self) -> Any:
        """The stable machine-readable code of the first error, or ``None``."""
        extensions = self.extensions
        return extensions.get("code") if extensions else None


class CrowdyAppUnavailableError(CrowdyGraphQLError):
    """The app's own datacenter is not serving clients.

    Nothing the client can do fixes it, so stop retrying in a loop and show
    ``message``, which the server writes to be shown to a player as-is. It names no
    endpoint; do not fall back to a cached one, because that one is in the
    datacenter that is down.
    """

    @property
    def app_id(self) -> str | None:
        value = (self.extensions or {}).get("appId")
        return value if isinstance(value, str) else None

    @property
    def app_datacenter(self) -> str | None:
        """Diagnostic only; do not show it to a player or try to reach it."""
        value = (self.extensions or {}).get("appDatacenter")
        return value if isinstance(value, str) else None

    @property
    def retryable(self) -> bool:
        return (self.extensions or {}).get("retryable") is not False


@dataclass(frozen=True, slots=True)
class CrowdyPlayerFault:
    """What the platform says about a failure in app-authored code."""

    #: A stable, enumerated reason (an open set: keep a default branch).
    code: str
    #: Whose problem it is.
    blame: CrowdyFaultBlame
    #: Whether repeating the identical call could succeed with nothing else changing.
    retryable: bool
    #: Why an open circuit opened, when the server knows (``watchdog_timeout``).
    cause: str | None = None


def _fault_fields(code: Any, blame: Any, retryable: Any, cause: Any) -> CrowdyPlayerFault:
    return CrowdyPlayerFault(
        code=code if isinstance(code, str) else "PLATFORM_ERROR",
        blame=blame,
        retryable=retryable is True,
        cause=cause if isinstance(cause, str) and cause else None,
    )


def _fault_from_extensions(extensions: Mapping[str, Any] | None) -> CrowdyPlayerFault | None:
    if not extensions or not isinstance(extensions.get("blame"), str):
        return None
    return _fault_fields(
        extensions.get("code"),
        extensions["blame"],
        extensions.get("retryable"),
        extensions.get("cause"),
    )


class CrowdyUserCodeFaultError(CrowdyGraphQLError):
    """A call into code the platform did not write failed, with blame attributed.

    The message is platform-authored and safe to show; you are expected to replace it
    with your own wording, branching on :attr:`fault`.
    """

    @property
    def fault(self) -> CrowdyPlayerFault:
        extensions = self.extensions or {}
        return _fault_fields(
            extensions.get("code"),
            extensions.get("blame", "PLATFORM"),
            extensions.get("retryable"),
            extensions.get("cause"),
        )

    @property
    def blame(self) -> CrowdyFaultBlame:
        return self.fault.blame

    @property
    def retryable(self) -> bool:
        return self.fault.retryable


def player_fault_of(value: object) -> CrowdyPlayerFault | None:
    """Read the platform's attribution from either carrier, so a game branches once.

    Accepts a raised :class:`CrowdyGraphQLError`, a result carrying ``fault`` in band,
    or one raw GraphQL error entry. ``None`` means "not a question about whose code
    failed".
    """
    if isinstance(value, CrowdyGraphQLError):
        return _fault_from_extensions(value.extensions)
    if not isinstance(value, Mapping):
        return None
    fault = value.get("fault")
    if isinstance(fault, Mapping) and isinstance(fault.get("blame"), str):
        return _fault_fields(
            fault.get("code"), fault["blame"], fault.get("retryable"), fault.get("cause")
        )
    extensions = value.get("extensions")
    if isinstance(extensions, Mapping):
        return _fault_from_extensions(extensions)
    return None


@dataclass(frozen=True, slots=True)
class CrowdyActorExists:
    """An ``ACTOR_EXISTS`` refusal: creating an actor whose uuid is taken."""

    #: ``True``: the actor is already yours (a retried create; read it rather than failing).
    #: ``False``: another player holds the uuid. ``None``: the server did not say.
    owned_by_caller: bool | None


@dataclass(frozen=True, slots=True)
class CrowdyAccessRefusal:
    """A refusal of the player's own access to an app. Retrying fixes none of them."""

    code: Literal["ACCESS_REVOKED", "ACCESS_SUSPENDED", "ACCESS_NOT_GRANTED"]
    #: On ``ACCESS_SUSPENDED``: when access returns by itself (ISO-8601).
    suspended_until: str | None = None


@dataclass(frozen=True, slots=True)
class CrowdyAccountBlocked:
    """An ``ACCOUNT_BLOCKED`` refusal: a platform operator blocked the account. Retrying does not
    help; sign out and tell the player."""

    #: When a timed block lapses by itself (ISO-8601); ``None`` while it lasts until lifted.
    blocked_until: str | None = None


@dataclass(frozen=True, slots=True)
class CrowdyGroupLimitReached:
    """A ``GROUP_LIMIT_REACHED`` refusal: the app's policy for the group type caps it. Retrying
    does not help; wait for a member to leave, leave a group, or raise the cap."""

    #: ``maxMembers`` (the group is full) or ``maxGroupsPerUser`` (the user is in as many groups
    #: of the type as the app allows); ``None`` when the server did not say.
    limit: str | None = None
    #: The cap; ``None`` when the server did not say.
    max: int | None = None


@dataclass(frozen=True, slots=True)
class CrowdyAppLimitReached:
    """An ``APP_LIMIT_REACHED`` refusal: an organization without a funded wallet or auto-billing
    may have at most ``max`` apps that are not archived (10). Retrying does not help; fund the
    wallet, turn on auto-billing, or archive an app."""

    #: ``apps``; ``None`` when the server did not say.
    limit: str | None = None
    #: The cap; ``None`` when the server did not say.
    max: int | None = None


@dataclass(frozen=True, slots=True)
class CrowdyAppPaused:
    """An ``APP_PAUSED`` refusal: the app's runtime gate is not ``ACTIVE``."""

    #: ``insufficient_funds``, ``spend_cap``, ``subscription_lapsed`` or ``payment_method_required``
    #: (an open set), or ``None`` when the server did not say. ``payment_method_required``
    #: (ck-api v2.76.0): the environment asks an organization for a saved card before its apps
    #: run, and the app's organization has none and no exemption (from v2.77.0 wallet funds do
    #: not count).
    reason: str | None


@dataclass(frozen=True, slots=True)
class CrowdyAssertionRejected:
    """An ``ASSERTION_REJECTED`` refusal: the organization's signed player assertion failed a
    check. Resending it cannot succeed."""

    #: The check that failed (``expired``, ``replayed``, ``signature``, ...), or ``None`` when
    #: the server did not say.
    reason: str | None


@dataclass(frozen=True, slots=True)
class CrowdyMissingLegalDocument:
    """One document a refused player still has to accept."""

    #: The document's stable id, such as ``player-terms`` or an app's own ``rules``.
    document_id: str
    #: The version the player has to accept.
    version: str
    #: The app whose own document it is; ``None`` for a platform document.
    app_id: str | None = None


@dataclass(frozen=True, slots=True)
class CrowdyLegalAcceptanceRequired:
    """A ``LEGAL_ACCEPTANCE_REQUIRED`` refusal and what the player still has to accept."""

    #: Empty when the server did not list them (an older API, or a refused ``register`` or
    #: ``record_player_consents``).
    missing_documents: tuple[CrowdyMissingLegalDocument, ...] = ()


@dataclass(frozen=True, slots=True)
class CrowdyTerritoryNotSupported:
    """A ``TERRITORY_NOT_SUPPORTED`` refusal: Crowded Kingdoms does not serve the player's
    country."""

    #: ``extensions.country`` (ISO 3166-1 alpha-2), or ``None`` when the server did not say.
    country: str | None


@dataclass(frozen=True, slots=True)
class CrowdyMinecraftVerificationFailed:
    """A ``MINECRAFT_VERIFICATION_FAILED`` refusal: the Minecraft account was not confirmed."""

    #: ``malformed``, ``forged``, ``expired``, ``not_joined`` or ``replayed`` (an open set), or
    #: ``None`` when the server did not say.
    reason: str | None


@dataclass(frozen=True, slots=True)
class CrowdyParentalConsentUnavailable:
    """A ``PARENTAL_CONSENT_UNAVAILABLE`` refusal: a parent cannot be asked right now."""

    #: ``extensions.reason``: ``not_configured`` (the deployment has no consent service),
    #: ``provider_refused`` (the service refused the request) or ``provider_unavailable`` (it
    #: did not answer), an open set; ``None`` from an API that does not say.
    reason: str | None


@dataclass(frozen=True, slots=True)
class CrowdyPlatformBusy:
    """A ``PLATFORM_BUSY`` refusal: the platform could not start the call in time, and nothing
    about the caller caused it."""

    #: How long to wait before calling again, in milliseconds (``extensions.retryAfterMs``);
    #: 0 when the server named no wait. Callers refused together are each told a different
    #: wait, so wait the one you were given.
    retry_after_ms: float = 0.0


#: Which sign-in line holds a sign-in (:attr:`CrowdySignInQueue.line`): ``TIER`` (the line
#: for everyone signing in to the environment: the platform is admitting sign-ins as fast
#: as it can), ``ORGANIZATION`` (the organization's own line: it is at its sign-ins a
#: minute) or ``MOJANG`` (the check of a Minecraft account: Minecraft's own sign-in service
#: is slow).
SignInLine = Literal["TIER", "ORGANIZATION", "MOJANG"]

#: The longest a sign-in ticket is: what the Application API takes as ``queueTicket``.
QUEUE_TICKET_MAX_CHARS: Final = 512

#: What a line's name looks like: a short upper-case word. Anything else is not shown.
_SIGN_IN_LINE_NAME: Final = re.compile(r"[A-Z][A-Z_]{0,31}")


def is_queue_ticket(value: object) -> TypeGuard[str]:
    """Whether a value can be sent as a sign-in ticket: a string of 1 to
    :data:`QUEUE_TICKET_MAX_CHARS` characters. The one check: the refusal's reader, the two
    sign-ins and ``portal.sign_in_queue`` all ask it, so none of them sends what the
    Application API would refuse at validation. It reads nothing inside the string.
    Internal: not part of the package's API."""
    return isinstance(value, str) and 1 <= len(value) <= QUEUE_TICKET_MAX_CHARS


@dataclass(frozen=True, slots=True)
class CrowdySignInQueue:
    """A sign-in the platform could not take yet, and its place in the sign-in line
    (:func:`sign_in_queue_of`; 0.45.0, Application API v2.99.0). Its repr never shows the
    ticket."""

    #: The sign-in's ticket: an opaque string of 1 to 512 characters. Send it as
    #: ``queue_ticket`` with the next try of the SAME sign-in (the same organization, app and
    #: player). It is no credential and names nobody.
    ticket: str
    #: How many sign-ins are ahead of this one.
    place: int = 0
    #: The wait until its turn, in milliseconds, estimated when the refusal was made.
    estimated_wait_ms: float = 0.0
    #: Which line holds the sign-in (:data:`SignInLine`), another short upper-case word as
    #: the API sent it, or ``None`` when the API does not say. An API that sends no line
    #: names only the Minecraft account check (``extensions.reason: "mojang"``), which reads
    #: as ``MOJANG``.
    line: str | None = None
    #: When to try again, in milliseconds, as the API sent it: from 200 ms to about 33
    #: seconds; 0 when it named no wait. Wait :func:`retry_wait_ms` of it and at least 200
    #: ms. ``retry_wait_ms`` stops at 30 seconds, so the longest hints are waited up to 3
    #: seconds short; a try that comes back early keeps its place.
    retry_after_ms: float = 0.0
    #: ``sign_in_with_minecraft`` only: ``True`` when the next try needs a new server id from
    #: ``portal.minecraft_challenge``, ``False`` when the server id already sent is still
    #: good, ``None`` for every other sign-in.
    new_challenge: bool | None = None

    def __repr__(self) -> str:
        return (
            f"CrowdySignInQueue(ticket=<{len(self.ticket)} characters>, place={self.place}, "
            f"estimated_wait_ms={self.estimated_wait_ms}, line={self.line!r}, "
            f"retry_after_ms={self.retry_after_ms}, new_challenge={self.new_challenge})"
        )


def _extensions_with_code(value: object, code: str) -> Mapping[str, Any] | None:
    """The extensions of the first error entry carrying ``code``, from a raised
    :class:`CrowdyGraphQLError` or one raw GraphQL error entry."""
    if isinstance(value, CrowdyGraphQLError):
        entries: Sequence[Any] = value.graphql_errors
    elif isinstance(value, Mapping):
        entries = [value]
    else:
        return None
    for entry in entries:
        extensions = entry.get("extensions") if isinstance(entry, Mapping) else None
        if isinstance(extensions, Mapping) and extensions.get("code") == code:
            return extensions
    return None


def actor_exists_of(value: object) -> CrowdyActorExists | None:
    """An ``ACTOR_EXISTS`` refusal from a raised error or a raw error entry, or ``None``."""
    extensions = _extensions_with_code(value, ACTOR_EXISTS_CODE)
    if extensions is None:
        return None
    owned = extensions.get("ownedByCaller")
    return CrowdyActorExists(owned if isinstance(owned, bool) else None)


def access_refusal_of(value: object) -> CrowdyAccessRefusal | None:
    """An access refusal (``ACCESS_REVOKED``, ``ACCESS_SUSPENDED`` or ``ACCESS_NOT_GRANTED``,
    all HTTP 403) from a raised error or a raw error entry, or ``None``. None of them is
    fixed by retrying; tell the player."""
    codes: tuple[Literal["ACCESS_SUSPENDED", "ACCESS_REVOKED", "ACCESS_NOT_GRANTED"], ...] = (
        "ACCESS_SUSPENDED",
        "ACCESS_REVOKED",
        "ACCESS_NOT_GRANTED",
    )
    for code in codes:
        extensions = _extensions_with_code(value, code)
        if extensions is None:
            continue
        until = extensions.get("suspendedUntil")
        return CrowdyAccessRefusal(code, until if isinstance(until, str) and until else None)
    return None


def account_blocked_of(value: object) -> CrowdyAccountBlocked | None:
    """An ``ACCOUNT_BLOCKED`` refusal (HTTP 403, on a sign-in and on every request of a blocked
    account) from a raised error or a raw error entry, or ``None``."""
    extensions = _extensions_with_code(value, ACCOUNT_BLOCKED_CODE)
    if extensions is None:
        return None
    until = extensions.get("blockedUntil")
    return CrowdyAccountBlocked(until if isinstance(until, str) and until else None)


def group_member_banned_of(value: object) -> bool:
    """Whether a channel or team refused the call with ``GROUP_MEMBER_BANNED`` (joining,
    requesting to join, or being added or invited). Only an unban lifts it."""
    return _extensions_with_code(value, GROUP_MEMBER_BANNED_CODE) is not None


def group_limit_reached_of(value: object) -> CrowdyGroupLimitReached | None:
    """A ``GROUP_LIMIT_REACHED`` refusal (HTTP 409, on a join, an add or a creation past the
    app's ``channelPolicy`` / ``teamPolicy``) from a raised error or a raw error entry, or
    ``None``."""
    extensions = _extensions_with_code(value, GROUP_LIMIT_REACHED_CODE)
    if extensions is None:
        return None
    limit = extensions.get("limit")
    cap = extensions.get("max")
    return CrowdyGroupLimitReached(
        limit if isinstance(limit, str) and limit else None,
        cap if isinstance(cap, int) and not isinstance(cap, bool) else None,
    )


def app_limit_reached_of(value: object) -> CrowdyAppLimitReached | None:
    """An ``APP_LIMIT_REACHED`` refusal (HTTP 409, on ``createApp`` or restoring an archived app
    past the cap of an organization without a funded wallet or auto-billing) from a raised error
    or a raw error entry, or ``None``."""
    extensions = _extensions_with_code(value, APP_LIMIT_REACHED_CODE)
    if extensions is None:
        return None
    limit = extensions.get("limit")
    cap = extensions.get("max")
    return CrowdyAppLimitReached(
        limit if isinstance(limit, str) and limit else None,
        cap if isinstance(cap, int) and not isinstance(cap, bool) else None,
    )


def managed_player_not_allowed_of(value: object) -> bool:
    """Whether an org-managed player was refused with ``MANAGED_PLAYER_NOT_ALLOWED``: a
    wallet, or a mod, a Crowdy Studio write or the Studio agent in an app whose organization
    has not switched its managed players' mods on. Not fixed by retrying."""
    return _extensions_with_code(value, MANAGED_PLAYER_NOT_ALLOWED_CODE) is not None


def assertion_rejected_of(value: object) -> CrowdyAssertionRejected | None:
    """An ``ASSERTION_REJECTED`` refusal from ``portal.exchange_managed_player_assertion``, or
    ``None``. ``reason`` is the check that failed (for example ``expired``, ``replayed``,
    ``signature``, ``audience`` or ``unknown_key``). Resending the same assertion cannot
    succeed; ask the organization's sign-in service for a new one."""
    extensions = _extensions_with_code(value, ASSERTION_REJECTED_CODE)
    if extensions is None:
        return None
    reason = extensions.get("reason")
    return CrowdyAssertionRejected(reason if isinstance(reason, str) and reason else None)


def org_legal_acceptance_required_of(value: object) -> bool:
    """Whether the player's organization has not accepted the current Org-Managed Players
    Addendum (``ORG_LEGAL_ACCEPTANCE_REQUIRED``, ck-api v2.53.0): it signs no player in,
    provisions none, and its players' tokens do not refresh. Neither the player nor the
    organization's server can fix it: an admin of the organization accepts it in Studio. Not
    fixed by retrying. Distinct from the player's own ``LEGAL_ACCEPTANCE_REQUIRED``, which a
    managed player never gets."""
    return _extensions_with_code(value, ORG_LEGAL_ACCEPTANCE_REQUIRED_CODE) is not None


def org_token_required_of(value: object) -> bool:
    """Whether a call was refused with ``ORG_TOKEN_REQUIRED`` (HTTP 403): it takes the
    organization's org token (``cko_...``) and was sent something else. The fleet session calls
    and ``execConnectAsServer`` take an org token and nothing else, from a server the
    organization runs; an org token sent from a browser (a request with an ``Origin`` header)
    is refused ``ORG_TOKEN_NOT_ALLOWED``. Not fixed by retrying."""
    return _extensions_with_code(value, ORG_TOKEN_REQUIRED_CODE) is not None


def app_token_required_of(value: object) -> bool:
    """Whether a call was refused with ``APP_TOKEN_REQUIRED`` (HTTP 403, Application API
    v2.96.0): it takes a player's app token and was sent a session token.
    ``portal.player_pass()`` answers it. Call with the client that holds the player's app
    token. Not fixed by retrying."""
    return _extensions_with_code(value, APP_TOKEN_REQUIRED_CODE) is not None


def fleet_session_limit_of(value: object) -> bool:
    """Whether ``fleet_sessions.open`` was refused with ``FLEET_SESSION_LIMIT`` (HTTP 403): the
    organization holds as many fleet sessions as it may (``managed_players.settings`` reports
    ``maxFleetSessions``, and ``fleetSessionsOpen`` beside it is how many it holds now). Close
    the sessions of game servers that have stopped (``fleet_sessions.list`` finds the ones a
    killed server left open), or wait for them to end at their ``expires_at``. Not fixed by
    retrying before one has closed."""
    return _extensions_with_code(value, FLEET_SESSION_LIMIT_CODE) is not None


def fleet_session_not_found_of(value: object) -> bool:
    """Whether an error is the ``NOT_FOUND`` refusal (HTTP 404) ``fleet_sessions.refresh``
    answers for a session that expired, was closed, or was opened with another org token. Open
    a new session. Not fixed by retrying."""
    return _extensions_with_code(value, NOT_FOUND_CODE) is not None


#: The longest the SDK waits on a server's ``retryAfterMs``, in milliseconds. The platform's
#: own hints run from 200 ms to 10 s; this is three times the longest of them.
MAX_RETRY_AFTER_WAIT_MS: Final = 30_000


def retry_wait_ms(hint_ms: float | None) -> float:
    """How long to wait on a server's ``retryAfterMs`` hint, in milliseconds: 0 for a hint of 0
    or below (or one that is not a number), the hint up to :data:`MAX_RETRY_AFTER_WAIT_MS`,
    and :data:`MAX_RETRY_AFTER_WAIT_MS` for anything longer. Every wait the SDK makes on a
    server's hint goes through it. :func:`retry_after_ms_of` and :func:`platform_busy_of`
    return what the server sent: pass that through here before you wait on it."""
    if isinstance(hint_ms, bool) or not isinstance(hint_ms, (int, float)) or not hint_ms > 0:
        return 0
    return MAX_RETRY_AFTER_WAIT_MS if hint_ms > MAX_RETRY_AFTER_WAIT_MS else hint_ms


def retry_after_ms_of(error: object) -> float:
    """The wait an error's ``extensions.retryAfterMs`` asks for, in milliseconds, or 0 when it
    names none. The one reader of that field: :func:`platform_busy_of` and the SDK's own
    retries use it. It returns what the server sent, however long: wait
    :func:`retry_wait_ms` of it."""
    if isinstance(error, Mapping):  # one raw GraphQL error entry
        extensions = error.get("extensions")
    else:
        extensions = getattr(error, "extensions", None)
    value = extensions.get("retryAfterMs") if isinstance(extensions, Mapping) else None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0.0
    return float(value) if math.isfinite(value) and value > 0 else 0.0


def platform_busy_of(value: object) -> CrowdyPlatformBusy | None:
    """A ``PLATFORM_BUSY`` refusal (HTTP 503), or ``None``: the platform could not start the
    call in time. ``retry_after_ms`` is how long to wait before calling again."""
    extensions = _extensions_with_code(value, PLATFORM_BUSY_CODE)
    if extensions is None:
        return None
    return CrowdyPlatformBusy(retry_after_ms_of({"extensions": extensions}))


def sign_in_queue_of(value: object) -> CrowdySignInQueue | None:
    """A sign-in that was told to wait in the sign-in line, or ``None``: a ``PLATFORM_BUSY``
    refusal of ``exchange_managed_player_assertion``, ``sign_in_with_minecraft`` or an
    organization's own ``mintManagedPlayerToken`` whose ``extensions.queue`` carries a
    ticket (Application API v2.99.0), from a raised error or a raw error entry. Show the
    player ``place`` and ``estimated_wait_ms``, wait ``retry_after_ms``, and send the sign-in
    again with ``ticket`` as its ``queue_ticket``; ``wait_in_sign_in_line`` does that for you.

    ``None`` for every other error, and for a ``PLATFORM_BUSY`` with no place: a line that is
    full or switched off answers that, and :func:`platform_busy_of` still reads its wait. A
    refusal whose ticket could not be sent back (not a string of 1 to 512 characters) reads
    as one with no place."""
    extensions = _extensions_with_code(value, PLATFORM_BUSY_CODE)
    queue = extensions.get("queue") if extensions is not None else None
    if extensions is None or not isinstance(queue, Mapping):
        return None
    ticket = queue.get("ticket")
    if not is_queue_ticket(ticket):
        return None

    def count(number: object) -> float:
        if isinstance(number, bool) or not isinstance(number, (int, float)):
            return 0.0
        return float(number) if math.isfinite(number) and number > 0 else 0.0

    # A line is a name a game may show, so only a short upper-case word is passed on.
    line = queue.get("line")
    if not (isinstance(line, str) and _SIGN_IN_LINE_NAME.fullmatch(line)):
        line = "MOJANG" if extensions.get("reason") == "mojang" else None
    new_challenge = extensions.get("newChallenge")
    return CrowdySignInQueue(
        ticket=ticket,
        place=int(count(queue.get("place"))),
        estimated_wait_ms=count(queue.get("estimatedWaitMs")),
        line=line,
        retry_after_ms=retry_after_ms_of({"extensions": extensions}),
        new_challenge=new_challenge if isinstance(new_challenge, bool) else None,
    )


_SERVER_TEXT_MAX_CHARS: Final = 500
_API_FAILURE_CODE_MAX_CHARS: Final = 64
_BLANKS: Final = re.compile(r"[\x00-\x20\x7f]+")


def _server_text(text: object, max_chars: int = _SERVER_TEXT_MAX_CHARS) -> str:
    """Text a server sent, made fit to log or to keep: every run of whitespace and control
    characters is one space, the ends are trimmed, and it is cut at ``max_chars`` bytes of
    UTF-8, on a character boundary. CrowdyCPP's ``serverText``."""
    if not isinstance(text, str):
        return ""
    out = _BLANKS.sub(" ", text).strip(" ")
    raw = out.encode("utf-8", errors="replace")
    if len(raw) > max_chars:
        out = raw[:max_chars].decode("utf-8", errors="ignore").rstrip(" ")
    return out


@dataclass(frozen=True, slots=True)
class ApiFailure:
    """Why the Application API did not do what a connection asked of it (0.41.0, CrowdyCPP's
    ``ApiFailure``): a realtime server assignment
    (``connection.last_assignment_failure()``, and ``failure`` on the error a failed
    ``client.udp.connect()`` raises) or a hub connection's connect call
    (``ExecConnection.last_connect_failure()``).

    ``PLATFORM_BUSY`` with a ``retry_after_ms`` means "wait that long and ask again"; any
    other code is a refusal that the same call meets again until its cause is dealt with."""

    #: What failed, as CrowdyCPP names it (``Rejected``, ``Timeout``, ...); ``Ok`` when the
    #: last attempt succeeded, or none was made.
    error: str = "Ok"
    #: The Application API's refusal code (``extensions.code``), such as ``PLATFORM_BUSY``;
    #: empty when the failure carried none. At most 64 characters.
    code: str = ""
    #: How long the Application API asked the caller to wait before asking again, in
    #: milliseconds; 0 when it named no wait. Never below 0 or above
    #: :data:`MAX_RETRY_AFTER_WAIT_MS` (30 s), whatever the answer said.
    retry_after_ms: int = 0
    #: The Application API's message, or the transport's: a server's text on one line, at
    #: most 500 bytes. Show it; do not act on it.
    message: str = ""

    def failed(self) -> bool:
        return self.error != "Ok"

    def platform_busy(self) -> bool:
        """The platform was shedding load: wait ``retry_after_ms``, then ask again."""
        return self.code == PLATFORM_BUSY_CODE


def api_failure_of(error: object, kind: str = "Rejected") -> ApiFailure:
    """What a failed call says of why, as an :class:`ApiFailure`: the first GraphQL error's
    code and message and the first ``retryAfterMs`` any of its errors names, or the error's
    own message when the API gave no answer of its own. What the API sent is bounded: the
    wait to :data:`MAX_RETRY_AFTER_WAIT_MS`, the code and the message in length and to one
    line. ``kind`` is the ``error`` to report (a timeout reports ``Timeout``)."""
    if isinstance(error, (TimeoutError, CrowdyTimeoutError)):
        kind = "Timeout"
    code: object = None
    wait: float = 0
    message: object = getattr(error, "message", None)
    if isinstance(error, CrowdyGraphQLError) and error.graphql_errors:
        code = error.code
        message = error.graphql_errors[0].get("message")
        for entry in error.graphql_errors:
            wait = retry_wait_ms(retry_after_ms_of(entry))
            if wait > 0:
                break
    elif isinstance(error, CrowdyHttpError):
        message = f"HTTP {error.status}"
    if not isinstance(message, str):
        message = str(error) if isinstance(error, BaseException) else ""
    return ApiFailure(
        kind,
        _server_text(code, _API_FAILURE_CODE_MAX_CHARS),
        int(wait),
        _server_text(message),
    )


def legal_acceptance_required_of(value: object) -> CrowdyLegalAcceptanceRequired | None:
    """A ``LEGAL_ACCEPTANCE_REQUIRED`` refusal (HTTP 403), or ``None``. ``missing_documents``
    is what the player still has to accept: the platform's player documents (``app_id``
    ``None``) and the app's own (``app_id`` set). Show those documents, then record the
    player's agreement (``auth.record_player_consents``, with the app's ``app_id`` for its
    own). Not fixed by retrying. Distinct from the organization's
    ``ORG_LEGAL_ACCEPTANCE_REQUIRED`` (:func:`org_legal_acceptance_required_of`)."""
    extensions = _extensions_with_code(value, LEGAL_ACCEPTANCE_REQUIRED_CODE)
    if extensions is None:
        return None
    listed = extensions.get("missingDocuments")
    documents: list[CrowdyMissingLegalDocument] = []
    if isinstance(listed, Sequence) and not isinstance(listed, (str, bytes)):
        for item in listed:
            if not isinstance(item, Mapping):
                continue
            document_id, version = item.get("documentId"), item.get("version")
            if not isinstance(document_id, str) or not isinstance(version, str):
                continue
            app_id = item.get("appId")
            documents.append(
                CrowdyMissingLegalDocument(
                    document_id,
                    version,
                    app_id
                    if isinstance(app_id, str) and app_id
                    else str(app_id)
                    if isinstance(app_id, int) and not isinstance(app_id, bool)
                    else None,
                )
            )
    return CrowdyLegalAcceptanceRequired(tuple(documents))


def age_required_of(value: object) -> bool:
    """Whether an error is an ``AGE_REQUIRED`` refusal (HTTP 403): the player's age is not
    known. For an account, ask the player's birth date and country on your own neutral screen
    and call ``auth.record_player_age``, then mint again. For an org-managed player, the
    organization sends ``ageYears`` and ``country`` when it signs the player in. Not fixed by
    retrying as is."""
    return _extensions_with_code(value, AGE_REQUIRED_CODE) is not None


def age_requirement_not_met_of(value: object) -> bool:
    """Whether an error is an ``AGE_REQUIREMENT_NOT_MET`` refusal (HTTP 403): by age, the
    player may not play this app, or create or administer an organization. Not retryable, and
    asking for the age again changes nothing: an account keeps the answer it gave, and since
    ck-api v2.61.0 the same client (address and user agent) is refused at sign-up and
    ``auth.record_player_age`` for 24 hours whatever it sends, and an org-managed player at its
    sign-ins. An account that answers ``record_player_age`` with an age under 13 is deleted.

    Deliberately a boolean. No refusal names an age: tell the player they cannot play this,
    without naming an age or a minimum, and do not offer to enter the date again. v2.60.0 put
    ``minimumAge`` and ``ageBracket`` in the extensions (v2.61.0 does not); this reader never
    surfaces them, and a game must not show them."""
    return _extensions_with_code(value, AGE_REQUIREMENT_NOT_MET_CODE) is not None


def territory_not_supported_of(value: object) -> CrowdyTerritoryNotSupported | None:
    """A ``TERRITORY_NOT_SUPPORTED`` refusal (HTTP 403), or ``None``: Crowded Kingdoms does not
    serve the player's country (the one they connect from, the one they declared, or the one
    their organization asserted) or, since ck-api v2.61.0, their region of a country it checks
    by region. Not retryable; tell the player it is not available where they are."""
    extensions = _extensions_with_code(value, TERRITORY_NOT_SUPPORTED_CODE)
    if extensions is None:
        return None
    country = extensions.get("country")
    return CrowdyTerritoryNotSupported(country if isinstance(country, str) and country else None)


def safety_log_required_of(value: object) -> bool:
    """Whether an error is a ``SAFETY_LOG_REQUIRED`` refusal (HTTP 403): the app does not keep
    the safety log (replay logging) where it must. A player under 18 gets it at the mint of an
    app without one, and an app admitting players under 18 cannot turn its log off. The player
    cannot fix it: the app's admins turn the log on (``apps.update``) or raise its minimum
    age."""
    return _extensions_with_code(value, SAFETY_LOG_REQUIRED_CODE) is not None


def safety_moderator_required_of(value: object) -> bool:
    """Whether an error is a ``SAFETY_MODERATOR_REQUIRED`` refusal (HTTP 403, ck-api v2.61.0): a
    player under 18 is refused a token in an app that admits players under 18 while the app's
    organization has appointed no safety moderator (a member whose own role grants
    ``moderate_safety``; an admin alone does not count). The player cannot fix it: tell them
    the app cannot admit them yet. The organization appoints one; ``hasSafetyModerator`` on
    ``apps.app`` (for the organization's members) says whether it has."""
    return _extensions_with_code(value, SAFETY_MODERATOR_REQUIRED_CODE) is not None


def parental_consent_unavailable_of(value: object) -> CrowdyParentalConsentUnavailable | None:
    """A ``PARENTAL_CONSENT_UNAVAILABLE`` refusal (HTTP 503) from
    ``safety.request_parental_consent``, or ``None``: a parent cannot be asked right now.
    ``reason`` is ``not_configured`` (the deployment has no consent service; retrying soon does
    not help), ``provider_refused`` or ``provider_unavailable`` (the service refused or did not
    answer), or ``None`` from an API that does not say. Voice and video stay off for the player
    meanwhile.

    Since 0.24.0 a refusal reads as a :class:`CrowdyParentalConsentUnavailable` instead of
    ``True``: ``if parental_consent_unavailable_of(error):`` works as before."""
    extensions = _extensions_with_code(value, PARENTAL_CONSENT_UNAVAILABLE_CODE)
    if extensions is None:
        return None
    reason = extensions.get("reason")
    return CrowdyParentalConsentUnavailable(reason if isinstance(reason, str) and reason else None)


def social_limit_reached_of(value: object) -> bool:
    """Whether an error is a ``SOCIAL_LIMIT_REACHED`` refusal (HTTP 409): the player already
    has as many contacts, waiting contact requests or blocks in the app as the platform allows
    (the message says which). Remove some first; not fixed by retrying."""
    return _extensions_with_code(value, SOCIAL_LIMIT_REACHED_CODE) is not None


def minecraft_verification_failed_of(value: object) -> CrowdyMinecraftVerificationFailed | None:
    """A ``MINECRAFT_VERIFICATION_FAILED`` refusal (HTTP 401) from
    ``portal.sign_in_with_minecraft``, or ``None``. Never resend the same server id: ask for a
    new challenge (``portal.minecraft_challenge``) and join it again."""
    extensions = _extensions_with_code(value, MINECRAFT_VERIFICATION_FAILED_CODE)
    if extensions is None:
        return None
    reason = extensions.get("reason")
    return CrowdyMinecraftVerificationFailed(reason if isinstance(reason, str) and reason else None)


def minecraft_verification_unavailable_of(value: object) -> bool:
    """Whether an error is a ``MINECRAFT_VERIFICATION_UNAVAILABLE`` refusal (HTTP 503):
    Mojang's session service did not answer, so the account was not confirmed. Retryable
    shortly, with a new challenge."""
    return _extensions_with_code(value, MINECRAFT_VERIFICATION_UNAVAILABLE_CODE) is not None


def app_paused_of(value: object) -> CrowdyAppPaused | None:
    """An ``APP_PAUSED`` refusal (HTTP 403: the app's runtime gate is not ``ACTIVE``) from a
    raised error or a raw error entry, or ``None``. Show the player that the world is paused
    instead of retrying in a loop."""
    extensions = _extensions_with_code(value, APP_PAUSED_CODE)
    if extensions is None:
        return None
    reason = extensions.get("reason")
    return CrowdyAppPaused(reason if isinstance(reason, str) and reason else None)


def is_app_paused(gate: object) -> bool:
    """Whether an app's runtime gate (``AppTokenResponse.runtime_gate``, the
    ``runtimeGate`` of ``server_status.game_client_bootstrap``) says the app is paused: any
    status but ``ACTIVE``. A missing gate (an older server) reads as not paused. A paused app
    still mints tokens, so check before entering the world."""
    if gate is None:
        return False
    status = gate.get("status") if isinstance(gate, Mapping) else getattr(gate, "status", None)
    return status != "ACTIVE"


class CrowdyNetworkError(CrowdyError):
    """A failure before any HTTP response arrived (DNS, TLS, refused). Retryable."""

    def __init__(self, cause: BaseException | object) -> None:
        super().__init__(f"Network error: {cause}", cause=cause)


class CrowdyTimeoutError(CrowdyError):
    """An HTTP request exceeded the configured timeout.

    Safe to retry for idempotent operations and for mutations sent with an
    ``idempotency_key``: the server replays the first result.
    """

    def __init__(self, timeout_ms: float) -> None:
        super().__init__(f"Request timed out after {timeout_ms:g}ms")
        self.timeout_ms = timeout_ms


class CrowdyRealtimeError(CrowdyError):
    """A realtime failure: a subscription refused or dropped, or a wait timed out."""

    def __init__(
        self,
        message: str,
        *,
        code: str | None = None,
        retryable: bool | None = None,
        cause: BaseException | object | None = None,
    ) -> None:
        super().__init__(message, cause=cause)
        self.code = code
        self.retryable = retryable


class CrowdyReplicationError(CrowdyError):
    """The native replication client refused an operation.

    ``code`` is the CrowdyCPP error name: ``NotConnected``, ``InvalidArgument``, ``Timeout``,
    ``SocketError``, ``WouldBlock`` (the kernel's send buffer was full and nothing was sent;
    retry shortly), ...
    """

    def __init__(
        self, message: str, *, code: str | None = None, failure: ApiFailure | None = None
    ) -> None:
        super().__init__(message)
        self.code = code
        #: Why the server assignment failed, when a ``connect()`` failed there (0.41.0): the
        #: Application API's refusal code and its ``retry_after_ms``. ``None`` otherwise.
        self.failure = failure


class GridScopeError(CrowdyError):
    """Raised locally, before any request, when a ``GridScope`` call would leave the grid."""


class CrowdyProtocolError(CrowdyError):
    """A response or input failed the SDK's structural validation."""
