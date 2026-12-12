"""App-scoped tokens and the portal's authorization-code flow (``client.portal``).

Gameplay needs a short-lived **app-scoped token** per app. Mint one on the identity
client with :meth:`PortalAPI.mint_app_token` and hand it to a per-game client pointed at
the ``game_api_url`` the mint returns. The token is also the 64-octet HMAC key the native
replication client signs every datagram with.

A native client that refreshes while connected names the replication server it is on
(:meth:`PortalAPI.refresh` with ``current_server``) so the Game API authorizes the new
token on that same server; a server silently drops datagrams for a token it was never
told about.

Hosted sign-in (CrowdyJS ``portal.signIn`` / ``handleSignInCallback`` /
``handleAuthorizeRequest``) navigates a browser tab and reads its location, so it is a
browser exclusion here, as in CrowdyCPP. The PKCE steps underneath it are not:
:meth:`PortalAPI.begin_entry` builds the authorize URL (open it in the system browser)
and :meth:`PortalAPI.complete_entry` exchanges the code your redirect receives.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Mapping, Sequence
from typing import Any, Protocol, TypeGuard
from urllib.parse import parse_qs, urlencode, urlsplit, urlunsplit

import msgspec

from crowdypy._dropped_read import got_no_answer
from crowdypy._operation import inline_operation
from crowdypy.domains._base import Domain, omit_none, sleep
from crowdypy.errors import (
    CrowdyError,
    CrowdyGraphQLError,
    CrowdyHttpError,
    CrowdyProtocolError,
    is_queue_ticket,
)
from crowdypy.graphql import AsyncGraphQLClient
from crowdypy.pkce import generate_pkce_pair, generate_state
from crowdypy.session import SessionStore
from crowdypy.utils import bigint, pass_or_absent, redacted_rich_repr

__all__ = [
    "APP_TOKEN_REFRESH_RESEND_WAITS_MS",
    "APP_TOKEN_REFRESH_TIMEOUT_S",
    "SIGN_IN_QUEUE_MAX_TICKETS",
    "AcceptedLegalDocument",
    "AppAuthorizationGrant",
    "AppRuntimeGate",
    "AppTokenResponse",
    "AuthorizedServer",
    "CurrentServer",
    "MemoryPkceStore",
    "MinecraftChallenge",
    "PkceStore",
    "PlayerPass",
    "PortalAPI",
    "PortalConsentRequiredError",
    "SignInQueuePlace",
    "default_hosted_sign_in_url",
    "is_email_confirmation_required_error",
    "is_hosted_sign_in_required_error",
    "is_legal_acceptance_required_error",
]


class AuthorizedServer(msgspec.Struct, rename="camel", frozen=True, kw_only=True):
    ip4: str
    client_port: int


class AppRuntimeGate(msgspec.Struct, rename="camel", frozen=True, kw_only=True):
    """An app's runtime gate as a player's client may read it. Any ``status`` but ``ACTIVE``
    means the app is paused: replication delivers nothing and refuses sends with
    ``APP_PAUSED``, and hub calls are refused. Tell the player the world is paused instead of
    showing an empty one (:func:`crowdypy.is_app_paused`)."""

    #: ``ACTIVE``, ``GRACE``, ``DENIED`` or ``SUSPENDED`` (an open set).
    status: str
    #: ``insufficient_funds``, ``spend_cap``, ``subscription_lapsed`` or
    #: ``payment_method_required`` (an open set); ``None`` while active.
    reason: str | None = None


class AppTokenResponse(msgspec.Struct, rename="camel", frozen=True, kw_only=True):
    """A gameplay token and where to use it. Its repr never shows the token or the pass."""

    token: str
    game_token_id: str
    app_id: str
    expires_at: str
    #: The user the token signs in (a decimal string): the id ``users.me()`` returns as
    #: ``userId`` (0.41.0, Application API v2.90.0). A game server that signs a player in
    #: reads the player here and needs no ``me`` call. Every call that answers an app token
    #: carries it; ``None`` for a token adopted from an answer that did not.
    user_id: str | None = None
    application_api_url: str | None = None
    application_api_ws_url: str | None = None
    #: Deprecated: use ``application_api_url`` (the Game API is now the Application API); removed on January 1, 2027.
    game_api_url: str | None = None
    #: Deprecated: use ``application_api_ws_url`` (the Game API is now the Application API); removed on January 1, 2027.
    game_api_ws_url: str | None = None
    discovery_url: str | None = None
    launch_url: str | None = None
    #: Set on a refresh that named its current server and was installed there.
    authorized_server: AuthorizedServer | None = None
    #: A player pass for this token's user and app (0.43.0, Application API v2.96.0): a
    #: signed statement from Crowded Kingdoms that this player is signed in to this app. The
    #: organization's game server shows it on its hub connection (``vouch``), and an app
    #: that requires a pass then takes the hub calls the server makes for the player. It
    #: expires when the token does, and each refresh answers a new one. It signs nobody in
    #: and opens no connection. Keep it on your servers, and out of your logs. ``None`` when
    #: hubs are not set up on the tier, and for an answer you were given that did not
    #: select it. A pass is a string of 1 to 2,048 bytes: anything else an answer carried
    #: is read as ``None``, so ``player_pass is not None`` means there is a pass a hub
    #: server can read.
    player_pass: str | None = None
    #: The app's runtime gate when the token was minted. A paused app still mints, so check
    #: :func:`crowdypy.is_app_paused` before entering the world. ``None`` when the server
    #: could not read it.
    runtime_gate: AppRuntimeGate | None = None

    def __post_init__(self) -> None:
        # However the answer was made (converted from the API's, or built by hand): a pass
        # that no hub server would read is no pass.
        if self.player_pass is not None and pass_or_absent(self.player_pass) is None:
            msgspec.structs.force_setattr(self, "player_pass", None)

    def __repr__(self) -> str:
        return (
            f"AppTokenResponse(app_id={self.app_id!r}, game_token_id={self.game_token_id!r}, "
            f"expires_at={self.expires_at!r}, application_api_url={self.application_api_url!r}, "
            "token=<redacted>)"
        )

    def __rich_repr__(self) -> list[tuple[str, Any]]:
        return redacted_rich_repr(self, ("token", "player_pass"))


class PlayerPass(msgspec.Struct, frozen=True, kw_only=True):
    """:meth:`PortalAPI.player_pass`'s answer: a player pass and when it expires. Its repr
    never shows the pass."""

    #: The pass, for ``vouch`` on the server's hub connection. Keep it on your servers, and
    #: out of your logs. ``pass`` is a Python keyword, so the attribute is ``pass_``. A pass
    #: is a string of 1 to 2,048 bytes: anything else the answer carried is read as
    #: ``None``, so ``pass_ is not None`` means there is a pass a hub server can read.
    pass_: str | None = msgspec.field(name="pass")
    #: ISO-8601 UTC: the expiry of the app token the call was made with.
    expires_at: str = msgspec.field(name="expiresAt")

    def __post_init__(self) -> None:
        if self.pass_ is not None and pass_or_absent(self.pass_) is None:
            msgspec.structs.force_setattr(self, "pass_", None)

    def __repr__(self) -> str:
        shown = "None" if self.pass_ is None else "<redacted>"
        return f"PlayerPass(expires_at={self.expires_at!r}, pass_={shown})"

    def __rich_repr__(self) -> list[tuple[str, Any]]:
        return redacted_rich_repr(self, ("pass_",))


class CurrentServer(msgspec.Struct, rename="camel", frozen=True, kw_only=True):
    """The replication server a native client is connected to."""

    ip4: str
    client_port: int


class AppAuthorizationGrant(msgspec.Struct, rename="camel", frozen=True, kw_only=True):
    grant_id: str
    app_id: str
    status: str
    scopes: list[str] = msgspec.field(default_factory=list)
    app_name: str | None = None
    granted_at: str | None = None
    revoked_at: str | None = None


class SignInQueuePlace(msgspec.Struct, rename="camel", frozen=True, kw_only=True):
    """Where one ticket stands in the sign-in line (:meth:`PortalAPI.sign_in_queue`)."""

    #: How many are ahead of this sign-in. 0 when its turn has come, and for an expired ticket.
    place: int = 0
    #: The platform's estimate, now, of the wait until this sign-in's turn, in milliseconds.
    estimated_wait_ms: float = 0.0
    #: The turn has come: try the sign-in now, with the ticket. A turn is kept for a short
    #: time, so try without delay.
    ready: bool = False
    #: The ticket is no longer good: it was used, its turn passed, the sign-in holds a newer
    #: ticket, or the value is no ticket. Sign in without it; a new one is handed out if
    #: there is still a wait.
    expired: bool = False


def _sign_in_queue_place(entry: object) -> SignInQueuePlace | None:
    """One entry of ``signInQueue``'s answer as a place, or ``None`` when it is not one."""
    if not isinstance(entry, Mapping):
        return None
    place, wait = entry.get("place"), entry.get("estimatedWaitMs")
    ready, expired = entry.get("ready"), entry.get("expired")

    def count(number: object) -> TypeGuard[int | float]:
        if isinstance(number, bool) or not isinstance(number, (int, float)):
            return False
        return math.isfinite(number) and number >= 0

    if not count(place) or not count(wait):
        return None
    if not isinstance(ready, bool) or not isinstance(expired, bool):
        return None
    return SignInQueuePlace(
        place=int(place), estimated_wait_ms=float(wait), ready=ready, expired=expired
    )


#: How an Application API before v2.99.0 says it has no ``queueTicket`` field, as the text
#: stands in an error's message and, escaped, in an HTTP 400's body.
_NO_QUEUE_TICKET_FIELD = re.compile(r'queueTicket\\?" is not defined by type')


def _queue_ticket_field_refused(error: BaseException) -> bool:
    """Whether a refusal is an Application API saying it has no ``queueTicket`` field: HTTP
    400 or ``BAD_USER_INPUT``, naming the field as not defined. Only the two sign-ins ask,
    and only for a request that carried a ticket."""
    if isinstance(error, CrowdyHttpError):
        return error.status == 400 and bool(_NO_QUEUE_TICKET_FIELD.search(error.body))
    if isinstance(error, CrowdyGraphQLError):
        for entry in error.graphql_errors:
            extensions = entry.get("extensions") if isinstance(entry, Mapping) else None
            code = extensions.get("code") if isinstance(extensions, Mapping) else None
            message = entry.get("message") if isinstance(entry, Mapping) else None
            if (
                code in ("BAD_USER_INPUT", "GRAPHQL_VALIDATION_FAILED")
                and isinstance(message, str)
                and _NO_QUEUE_TICKET_FIELD.search(message)
            ):
                return True
    return False


class MinecraftChallenge(msgspec.Struct, rename="camel", frozen=True, kw_only=True):
    """:meth:`PortalAPI.minecraft_challenge`'s answer: a one-time server id for Mojang's
    session join."""

    #: 40 hex characters: pass it unchanged as the server id of Mojang's session join, then to
    #: :meth:`PortalAPI.sign_in_with_minecraft`.
    server_id: str
    #: ISO-8601 UTC; the server id is refused after it (two minutes).
    expires_at: str


class AcceptedLegalDocument(msgspec.Struct, rename="camel", frozen=True, kw_only=True):
    """A document the player accepted in game, at the version they saw."""

    document_id: str
    version: str


class PortalConsentRequiredError(Exception):
    """The player has not consented to this app yet."""

    def __init__(self, app_id: str, app_name: str | None) -> None:
        super().__init__(f"Consent required for app {app_id}")
        self.app_id = app_id
        self.app_name = app_name


class PkceStore(Protocol):
    """Keeps each PKCE verifier between :meth:`PortalAPI.begin_entry` and the redirect."""

    def get(self, state: str) -> str | None: ...

    def set(self, state: str, verifier: str) -> None: ...

    def remove(self, state: str) -> None: ...


class MemoryPkceStore:
    """The default: verifiers live in this process only and never leave it."""

    def __init__(self) -> None:
        self._verifiers: dict[str, str] = {}

    def get(self, state: str) -> str | None:
        return self._verifiers.get(state)

    def set(self, state: str, verifier: str) -> None:
        self._verifiers[state] = verifier

    def remove(self, state: str) -> None:
        self._verifiers.pop(state, None)


def default_hosted_sign_in_url(graphql_endpoint: str) -> str:
    """Studio's hosted ``/authorize`` for the API an endpoint names.

    ``ck.<tier>.`` maps to ``studio.<tier>.``; a local API on port 3000 maps to the local
    Studio on 3001.
    """
    parts = urlsplit(graphql_endpoint)
    host = (parts.hostname or "").lower()
    if host in ("localhost", "127.0.0.1"):
        return f"{parts.scheme}://{host}:3001/authorize"
    if host.startswith("ck."):
        return f"https://studio.{host[len('ck.') :]}/authorize"
    raise ValueError(
        f"Cannot derive the hosted sign-in page from {graphql_endpoint}; pass authorize_url "
        "explicitly (the tier's Studio origin + /authorize)."
    )


def is_hosted_sign_in_required_error(error: object) -> bool:
    """The API refused direct sign-in because the caller presented a browser origin."""
    code = getattr(error, "code", None)
    if code == "HOSTED_SIGN_IN_REQUIRED":
        return True
    for entry in getattr(error, "graphql_errors", None) or ():
        if (entry.get("extensions") or {}).get("code") == "HOSTED_SIGN_IN_REQUIRED":
            return True
    message = str(error)
    return (
        "HOSTED_SIGN_IN_REQUIRED" in message or "only available to first-party" in message.lower()
    )


def is_legal_acceptance_required_error(error: object) -> bool:
    """``LEGAL_ACCEPTANCE_REQUIRED``: the player has not stored the current required documents
    (the platform's player documents, the app's own since ck-api v2.60.0, and the
    age-of-majority attestation while the platform asks for it), so no gameplay token is issued
    (:meth:`PortalAPI.mint_app_token`, :meth:`PortalAPI.create_authorization_code`,
    :meth:`PortalAPI.refresh`). Show your own clickwrap, then call
    ``auth.record_player_consents``; :func:`crowdypy.errors.legal_acceptance_required_of`
    reads which documents are missing."""
    code = getattr(error, "code", None)
    if code == "LEGAL_ACCEPTANCE_REQUIRED":
        return True
    extensions = getattr(error, "extensions", None)
    if isinstance(extensions, dict) and extensions.get("code") == "LEGAL_ACCEPTANCE_REQUIRED":
        return True
    for entry in getattr(error, "graphql_errors", None) or ():
        if (entry.get("extensions") or {}).get("code") == "LEGAL_ACCEPTANCE_REQUIRED":
            return True
    # Not the organization's ORG_LEGAL_ACCEPTANCE_REQUIRED: no player clickwrap answers that.
    return re.search(r"(^|[^A-Z_])LEGAL_ACCEPTANCE_REQUIRED", str(error)) is not None


def is_email_confirmation_required_error(error: object) -> bool:
    """``EMAIL_CONFIRMATION_REQUIRED`` (ck-api v2.65.0): a password account made since
    2026-11-11 has not confirmed its email address, so no gameplay token is issued
    (:meth:`PortalAPI.mint_app_token`, :meth:`PortalAPI.create_authorization_code`,
    :meth:`PortalAPI.refresh`). Retrying cannot succeed: ask the player to open the emailed
    link, offer ``auth.resend_confirmation_email(email)``, then mint again. Accounts made
    before then and players an organization manages are not asked."""
    code = getattr(error, "code", None)
    if code == "EMAIL_CONFIRMATION_REQUIRED":
        return True
    extensions = getattr(error, "extensions", None)
    if isinstance(extensions, dict) and extensions.get("code") == "EMAIL_CONFIRMATION_REQUIRED":
        return True
    for entry in getattr(error, "graphql_errors", None) or ():
        if (entry.get("extensions") or {}).get("code") == "EMAIL_CONFIRMATION_REQUIRED":
            return True
    return "EMAIL_CONFIRMATION_REQUIRED" in str(error)


_APP_TOKEN_FIELDS = (
    "token gameTokenId userId appId expiresAt applicationApiUrl applicationApiWsUrl "
    "gameApiUrl: applicationApiUrl gameApiWsUrl: applicationApiWsUrl discoveryUrl launchUrl "
    "playerPass runtimeGate { status reason }"
)

MINT_APP_TOKEN = inline_operation(
    "MintAppToken",
    "mutation",
    "mintAppToken",
    "mutation MintAppToken($input: MintAppTokenInput!) { mintAppToken(input: $input) { "
    + _APP_TOKEN_FIELDS
    + " } }",
)
CREATE_PORTAL_AUTHORIZATION_CODE = inline_operation(
    "CreatePortalAuthorizationCode",
    "mutation",
    "createPortalAuthorizationCode",
    "mutation CreatePortalAuthorizationCode($input: CreatePortalAuthorizationCodeInput!) { "
    "createPortalAuthorizationCode(input: $input) { code redirectUri expiresAt } }",
)
EXCHANGE_PORTAL_CODE = inline_operation(
    "ExchangePortalCode",
    "mutation",
    "exchangePortalCode",
    "mutation ExchangePortalCode($input: ExchangePortalCodeInput!) { exchangePortalCode(input: $input) { "
    + _APP_TOKEN_FIELDS
    + " } }",
)
REFRESH_APP_TOKEN = inline_operation(
    "RefreshAppToken",
    "mutation",
    "refreshAppToken",
    "mutation RefreshAppToken { refreshAppToken { " + _APP_TOKEN_FIELDS + " } }",
)
REFRESH_APP_TOKEN_ON_SERVER = inline_operation(
    "RefreshAppTokenOnServer",
    "mutation",
    "refreshAppToken",
    "mutation RefreshAppTokenOnServer($currentServer: CurrentServerInput) { "
    "refreshAppToken(currentServer: $currentServer) { "
    + _APP_TOKEN_FIELDS
    + " authorizedServer { ip4 clientPort } } }",
)
EXCHANGE_MANAGED_PLAYER_ASSERTION = inline_operation(
    "ExchangeManagedPlayerAssertion",
    "mutation",
    "exchangeManagedPlayerAssertion",
    "mutation ExchangeManagedPlayerAssertion($input: ExchangeManagedPlayerAssertionInput!) { "
    "exchangeManagedPlayerAssertion(input: $input) { " + _APP_TOKEN_FIELDS + " } }",
)
PLAYER_PASS = inline_operation(
    "PlayerPass",
    "query",
    "playerPass",
    "query PlayerPass { playerPass { pass expiresAt } }",
)
MINECRAFT_CHALLENGE = inline_operation(
    "MinecraftChallenge",
    "mutation",
    "minecraftChallenge",
    "mutation MinecraftChallenge($appId: BigInt!) { minecraftChallenge(appId: $appId) "
    "{ serverId expiresAt } }",
)
SIGN_IN_WITH_MINECRAFT = inline_operation(
    "SignInWithMinecraft",
    "mutation",
    "signInWithMinecraft",
    "mutation SignInWithMinecraft($input: SignInWithMinecraftInput!) { "
    "signInWithMinecraft(input: $input) { " + _APP_TOKEN_FIELDS + " } }",
)
SIGN_IN_QUEUE = inline_operation(
    "SignInQueue",
    "query",
    "signInQueue",
    "query SignInQueue($tickets: [String!]!) { signInQueue(tickets: $tickets) "
    "{ place estimatedWaitMs ready expired } }",
)
#: The most tickets one :meth:`PortalAPI.sign_in_queue` call reads.
SIGN_IN_QUEUE_MAX_TICKETS = 1_000
#: What every org token starts with: an organization's server credential, never a device's.
ORG_TOKEN_PREFIX = "cko_"
#: How long :meth:`PortalAPI.refresh` waits before it sends a refresh again after one that
#: got no answer, in milliseconds: one entry for each resend, so two resends at most.
APP_TOKEN_REFRESH_RESEND_WAITS_MS: tuple[int, ...] = (500, 2_000)
#: How long one send of a refresh waits for its answer, in seconds, on a client that was
#: given no ``timeout`` of its own. A token a refresh replaced stays valid for one minute, so
#: a send that waited the client's 60 seconds would use that minute up before the resend. At
#: 10 seconds the three sends and their waits end within 32.5 seconds, the last one leaving
#: 22.5 seconds after the first, and the first two fit inside the 30 seconds a realtime
#: connection waits for its session provider. The re-discovery probe waits the same.
APP_TOKEN_REFRESH_TIMEOUT_S = 10.0
PORTAL_CONSENT = inline_operation(
    "PortalConsent",
    "query",
    "portalConsent",
    "query PortalConsent($appId: BigInt!) { portalConsent(appId: $appId) { "
    "appId appName trusted alreadyGranted consentRequired } }",
)
AUTHORIZE_APP = inline_operation(
    "AuthorizeApp",
    "mutation",
    "authorizeApp",
    "mutation AuthorizeApp($input: AuthorizeAppInput!) { authorizeApp(input: $input) { "
    "grantId appId status scopes } }",
)
REVOKE_APP_AUTHORIZATION = inline_operation(
    "RevokeAppAuthorization",
    "mutation",
    "revokeAppAuthorization",
    "mutation RevokeAppAuthorization($appId: BigInt!) { revokeAppAuthorization(appId: $appId) }",
)
MY_AUTHORIZED_APPS = inline_operation(
    "MyAuthorizedApps",
    "query",
    "myAuthorizedApps",
    "query MyAuthorizedApps { myAuthorizedApps { "
    "grantId appId appName scopes status grantedAt revokedAt } }",
)
SET_APP_CLIENT_SETTINGS = inline_operation(
    "SetAppClientSettings",
    "mutation",
    "setAppClientSettings",
    "mutation SetAppClientSettings($input: SetAppClientSettingsInput!) { "
    "setAppClientSettings(input: $input) { appId appName trusted consentRequired } }",
)

INLINE_OPERATIONS = (
    MINT_APP_TOKEN,
    CREATE_PORTAL_AUTHORIZATION_CODE,
    EXCHANGE_PORTAL_CODE,
    REFRESH_APP_TOKEN,
    REFRESH_APP_TOKEN_ON_SERVER,
    EXCHANGE_MANAGED_PLAYER_ASSERTION,
    PLAYER_PASS,
    MINECRAFT_CHALLENGE,
    SIGN_IN_WITH_MINECRAFT,
    PORTAL_CONSENT,
    AUTHORIZE_APP,
    REVOKE_APP_AUTHORIZATION,
    MY_AUTHORIZED_APPS,
    SET_APP_CLIENT_SETTINGS,
)


def _app_token(answer: object) -> AppTokenResponse:
    """An app-token answer as the API (or an organization's server) made it. A ``playerPass``
    that is not a pass (another type, empty, longer than a hub server reads) is read as
    none before the answer is checked, so it never fails the sign-in it came with."""
    if isinstance(answer, Mapping) and "playerPass" in answer:
        answer = {**answer, "playerPass": pass_or_absent(answer["playerPass"])}
    return msgspec.convert(answer, AppTokenResponse)


def _player_pass(answer: object) -> PlayerPass:
    """``playerPass``'s answer, with a ``pass`` that is not a pass read as none."""
    if isinstance(answer, Mapping):
        answer = {**answer, "pass": pass_or_absent(answer.get("pass"))}
    return msgspec.convert(answer, PlayerPass)


def _server_input(server: CurrentServer | Mapping[str, Any]) -> dict[str, Any]:
    if isinstance(server, CurrentServer):
        return {"ip4": server.ip4, "clientPort": server.client_port}
    port = server.get("clientPort", server.get("client_port"))
    return {"ip4": str(server["ip4"]), "clientPort": int(port) if port is not None else 0}


def _query_params(url_or_query: str) -> dict[str, str]:
    query = urlsplit(url_or_query).query if "://" in url_or_query else url_or_query.lstrip("?")
    return {key: values[0] for key, values in parse_qs(query, keep_blank_values=True).items()}


class PortalAPI(Domain):
    def __init__(
        self,
        graphql: AsyncGraphQLClient,
        session: SessionStore,
        pkce_store: PkceStore | None = None,
        on_refresh: Callable[[AppTokenResponse], object] | None = None,
    ) -> None:
        """``on_refresh`` is called with every refresh's answer, after the new token is
        held: the client gives its own, which moves its requests to the address the answer
        names (``client.portal.refresh``)."""
        super().__init__(graphql)
        self._session = session
        self._pkce_store: PkceStore = pkce_store or MemoryPkceStore()
        self._on_refresh = on_refresh

    async def mint_app_token(self, app_id: str | int) -> AppTokenResponse:
        """Mint an app-scoped token on the identity client. It is NOT stored here.

        Give it to the per-game client (``game.set_token(minted.token)``).

        **The player gate (ck-api v2.60.0)** runs at every mint and refresh, in this order:
        ``TERRITORY_NOT_SUPPORTED`` (:func:`crowdypy.errors.territory_not_supported_of`) for a
        country Crowded Kingdoms does not serve; ``AGE_REQUIRED``
        (:func:`crowdypy.errors.age_required_of`) while the player's age is unknown
        (``auth.record_player_age``); ``AGE_REQUIREMENT_NOT_MET``
        (:func:`crowdypy.errors.age_requirement_not_met_of`) under the app's, the country's or
        the platform's youngest age; then the documents (``LEGAL_ACCEPTANCE_REQUIRED``). A
        player under 18 is also refused ``SAFETY_LOG_REQUIRED``
        (:func:`crowdypy.errors.safety_log_required_of`) in an app without the safety log,
        then ``SAFETY_MODERATOR_REQUIRED``
        (:func:`crowdypy.errors.safety_moderator_required_of`, ck-api v2.61.0) in one whose
        organization has appointed no safety moderator. None of them is fixed by retrying,
        and no refusal names an age.
        """
        payload = await self._request(MINT_APP_TOKEN, {"input": {"appId": bigint(app_id)}})
        return _app_token(payload)

    async def create_authorization_code(
        self,
        app_id: str | int,
        code_challenge: str,
        redirect_uri: str,
        code_challenge_method: str | None = None,
    ) -> dict[str, Any]:
        input_ = omit_none(
            {
                "appId": bigint(app_id),
                "codeChallenge": code_challenge,
                "codeChallengeMethod": code_challenge_method,
                "redirectUri": redirect_uri,
            }
        )
        result: dict[str, Any] = await self._request(
            CREATE_PORTAL_AUTHORIZATION_CODE, {"input": input_}
        )
        return result

    async def exchange_code(self, code: str, code_verifier: str | None = None) -> AppTokenResponse:
        """Exchange an authorization code for an app token, and hold it on this client."""
        payload = await self._request(
            EXCHANGE_PORTAL_CODE,
            {"input": omit_none({"code": code, "codeVerifier": code_verifier})},
        )
        token = _app_token(payload)
        self._session.set_token(token.token)
        return token

    def adopt_app_token(self, response: AppTokenResponse | Mapping[str, Any]) -> AppTokenResponse:
        """Hold an app token the player's organization minted for it (org-managed players), so
        this client plays with it and :meth:`refresh` rotates it.

        The organization's server calls ``mintManagedPlayerToken`` with its org token and sends
        the response to the player's device, which passes it here. On a game client, give the
        returned token to ``client.set_app_token`` too, so native UDP signs with it. It
        refreshes until the sign-in's lifetime (the organization's setting) ends; then the
        device asks its organization again. A refresh is also refused with
        ``ORG_LEGAL_ACCEPTANCE_REQUIRED`` (:func:`crowdypy.errors.org_legal_acceptance_required_of`)
        while the organization has not accepted the current Org-Managed Players Addendum. Since
        ck-api v2.60.0 the organization's server passes the player's ``ageYears`` and
        ``country`` to the mint (``crowdypy.inputs.MintManagedPlayerTokenInput``), and the mint
        and every refresh answer the player gate's refusals (:meth:`mint_app_token`); a refresh
        only has the stored age bracket, so it is refused once that bracket is wholly below the
        app's youngest age.

        Raises :class:`ValueError` and holds nothing for a response without a token or with an
        org token (``cko_...``): an org token signs in any of the organization's players, so a
        device must never hold one.
        """
        token = (
            response
            if isinstance(response, AppTokenResponse)
            else _app_token(response)
            if isinstance(response, Mapping) and response.get("token")
            else None
        )
        if token is None or not token.token:
            raise ValueError("adopt_app_token: the response has no token")
        if token.token.startswith(ORG_TOKEN_PREFIX):
            raise ValueError(
                "adopt_app_token: that is an org token, your organization's server credential. "
                "Give the device the app token mintManagedPlayerToken returns, never the org token."
            )
        self._session.set_token(token.token)
        return token

    async def exchange_managed_player_assertion(
        self, app_id: str | int, assertion: str, *, queue_ticket: str | None = None
    ) -> AppTokenResponse:
        """Trade an assertion the player's organization signed for the player's app token, and
        hold it (as :meth:`adopt_app_token` does). Public: needs no session and no org token.

        Each assertion works once. A refusal is ``ASSERTION_REJECTED``, with the failed check in
        ``extensions.reason`` (:func:`crowdypy.errors.assertion_rejected_of`); resending the same
        assertion cannot succeed. A valid assertion is refused with
        ``ORG_LEGAL_ACCEPTANCE_REQUIRED`` while the organization has not accepted the current
        Org-Managed Players Addendum, and with the player gate's refusals
        (:meth:`mint_app_token`) for the age and country it asserts: the claims ``ageYears``
        and ``country`` (ck-api v2.60.0), which become required once the platform admits
        players under 18.

        ``queue_ticket`` is the ticket a refused try of this sign-in was handed
        (``sign_in_queue_of(error).ticket``; 0.45.0, Application API v2.99.0). Leave it out on
        the first try. It is sent only when it can be a ticket (a string of 1 to 512
        characters), so a sign-in without one asks what 0.44.1 asked. A sign-in that is told
        to wait has not spent its assertion: send the same one again while it lasts.
        """
        payload = await self._with_ticket(
            EXCHANGE_MANAGED_PLAYER_ASSERTION,
            {"appId": bigint(app_id), "assertion": assertion},
            queue_ticket,
        )
        token = _app_token(payload)
        self._session.set_token(token.token)
        return token

    async def _with_ticket(self, operation: Any, body: dict[str, Any], queue_ticket: object) -> Any:
        """One sign-in, sent with its ticket when it has one that can be a ticket. An
        Application API before v2.99.0 has no ``queueTicket`` field and refuses the request at
        validation, in a text that repeats the request's input, the assertion or the joined
        server id included. That refusal is dropped, never raised, logged or chained, and the
        sign-in is sent once more without the ticket: it is then the request 0.44.1 sent."""
        if not is_queue_ticket(queue_ticket):
            return await self._request(operation, {"input": body})
        refused_the_field = False
        try:
            return await self._request(operation, {"input": {**body, "queueTicket": queue_ticket}})
        except (CrowdyHttpError, CrowdyGraphQLError) as error:
            # Decided here, and the error is let go of here: nothing holds its text afterwards.
            refused_the_field = _queue_ticket_field_refused(error)
            if not refused_the_field:
                raise
        return await self._request(operation, {"input": body})

    # ------------------------------------------------------------------ Minecraft sign-in

    async def minecraft_challenge(self, app_id: str | int) -> MinecraftChallenge:
        """Start a Minecraft sign-in: a one-time server id for the app, good for two minutes.
        The Minecraft client joins it through Mojang's session service as the account signed
        in to the game (the request a client makes to join any online-mode server), then calls
        :meth:`sign_in_with_minecraft`. Ask for it yourself, and never join a server id
        something else hands you: whoever holds a joined server id can sign in as that account.

        Open only to Crowded Kingdoms' own apps: any other app is refused ``FORBIDDEN``, and a
        tier without Minecraft sign-in ``FEATURE_DISABLED``. Public; rate-limited per address.
        ck-api v2.60.0.
        """
        payload = await self._request(MINECRAFT_CHALLENGE, {"appId": bigint(app_id)})
        return msgspec.convert(payload, MinecraftChallenge)

    async def sign_in_with_minecraft(
        self,
        *,
        app_id: str | int,
        username: str,
        server_id: str,
        birth_date: str,
        country: str,
        accepted_documents: Sequence[AcceptedLegalDocument | Mapping[str, Any]],
        parental_confirmation: bool | None = None,
        queue_ticket: str | None = None,
    ) -> AppTokenResponse:
        """Sign a Minecraft player in to one of Crowded Kingdoms' own apps, and hold the app
        token (as :meth:`adopt_app_token` does). The API asks Mojang whether ``username``
        joined with the challenge's ``server_id`` and admits the player only on a yes; the
        player is an org-managed player of the app's organization, identified by its Minecraft
        account, and refreshes with :meth:`refresh`. Public. ck-api v2.60.0.

        ``birth_date`` (``YYYY-MM-DD`` or ``YYYY-MM``; only the age bracket is kept),
        ``country`` (ISO 3166-1 alpha-2) and, under 18, ``parental_confirmation`` come from the
        age screen. ``accepted_documents`` is every document ``auth.player_legal_documents()``
        and ``auth.app_required_documents(app_id)`` name, at those versions, which the player
        accepted in game (recorded with method ``IN_GAME``).

        Refusals: ``MINECRAFT_VERIFICATION_FAILED``
        (:func:`crowdypy.errors.minecraft_verification_failed_of`, with the reason: start again
        from :meth:`minecraft_challenge`), ``MINECRAFT_VERIFICATION_UNAVAILABLE``
        (:func:`crowdypy.errors.minecraft_verification_unavailable_of`: Mojang did not answer;
        retry shortly), the player gate's (:meth:`mint_app_token`),
        ``LEGAL_ACCEPTANCE_REQUIRED`` when ``accepted_documents`` misses one
        (:func:`crowdypy.errors.legal_acceptance_required_of` lists them), and
        ``ORG_LEGAL_ACCEPTANCE_REQUIRED``.

        ``queue_ticket`` is the ticket a refused try of this sign-in was handed
        (``sign_in_queue_of(error).ticket``; 0.45.0, Application API v2.99.0). Leave it out on
        the first try. It is sent only when it can be a ticket, so a sign-in without one asks
        what 0.44.1 asked.
        """
        documents = []
        for document in accepted_documents:
            if isinstance(document, AcceptedLegalDocument):
                documents.append({"documentId": document.document_id, "version": document.version})
            else:
                documents.append(
                    {"documentId": document["documentId"], "version": document["version"]}
                )
        payload = await self._with_ticket(
            SIGN_IN_WITH_MINECRAFT,
            {
                "appId": bigint(app_id),
                "username": username,
                "serverId": server_id,
                "birthDate": birth_date,
                "country": country,
                "acceptedDocuments": documents,
                **omit_none({"parentalConfirmation": parental_confirmation}),
            },
            queue_ticket,
        )
        token = _app_token(payload)
        self._session.set_token(token.token)
        return token

    # ------------------------------------------------------------------ the sign-in line

    async def sign_in_queue(self, tickets: Sequence[object]) -> list[SignInQueuePlace]:
        """Where sign-ins stand in the sign-in line (``signInQueue``; 0.45.0, Application API
        v2.99.0): for each ticket a refused sign-in was handed
        (:func:`crowdypy.errors.sign_in_queue_of`), how many are ahead, the wait estimated
        now, and whether to try. It tries no sign-in, so it costs the platform far less than
        one: a game server that holds many waiting players reads all their places with one
        call a second, shows each player theirs, and sends the sign-in only for those that
        are ``ready``.

        The answer is in the order of ``tickets``, one place for each. ``ready``: try the
        sign-in now, with the ticket. ``expired``: try it without the ticket. An entry that
        cannot be a ticket (``None``, not a string, empty, or longer than 512 characters) is
        answered as an expired one without being sent, and the rest are sent in their order,
        so a player who holds no ticket is safe in the list. A string the platform does not
        know answers as an expired one too. While the line is switched off, every ticket
        answers ``ready``.

        The list is read once, when the call is made. The answer is checked: a list of another
        length, or an entry that is not a place, is refused whole with
        :class:`crowdypy.errors.CrowdyProtocolError`, because a caller pairs places with
        players by position. Its text names a position and a length, never a ticket.

        It needs no credential. An address that reads far more than once a second is refused
        ``RATE_LIMITED`` with ``extensions.retryAfterMs``. Send only tickets the platform
        handed your own sign-ins.

        :raises ValueError: for more than :data:`SIGN_IN_QUEUE_MAX_TICKETS` tickets, before
            any request. The message names the count and no ticket.
        """
        asked = list(tickets)
        if len(asked) > SIGN_IN_QUEUE_MAX_TICKETS:
            raise ValueError(
                f"portal.sign_in_queue reads at most {SIGN_IN_QUEUE_MAX_TICKETS} tickets a "
                f"call, and was given {len(asked)}: ask in several calls"
            )
        sent = [ticket for ticket in asked if is_queue_ticket(ticket)]
        sent_at = [index for index, ticket in enumerate(asked) if is_queue_ticket(ticket)]
        places = [SignInQueuePlace(expired=True) for _ in asked]
        if not sent:
            return places
        answered = await self._request(SIGN_IN_QUEUE, {"tickets": sent})
        if not isinstance(answered, list) or len(answered) != len(sent):
            got = f"{len(answered)} places" if isinstance(answered, list) else "no list"
            raise CrowdyProtocolError(
                f"signInQueue was asked about {len(sent)} tickets and was answered {got}: "
                "no place is used"
            )
        for position, entry in enumerate(answered):
            place = _sign_in_queue_place(entry)
            if place is None:
                raise CrowdyProtocolError(
                    f"signInQueue's answer {position} of {len(sent)} (the ticket at index "
                    f"{sent_at[position]}, {len(sent[position])} characters) is not a place: "
                    "no place is used"
                )
            places[sent_at[position]] = place
        return places

    async def refresh(
        self, current_server: CurrentServer | Mapping[str, Any] | None = None
    ) -> AppTokenResponse:
        """Refresh this client's app token and hold the new one.

        With ``current_server`` (the ``ip4`` and ``client_port`` the client is connected
        to) the Game API also authorizes the new token on that server and answers
        ``authorized_server``: when it is set, keep the socket and sign with the new
        token; when it is ``None``, place again.

        **A refresh whose answer never arrives is sent again** (0.42.0, Application API
        v2.95.0). After a refresh the old token stays valid for one minute, or until its own
        expiry if that is sooner, and a refresh sent again with the old token in that minute
        answers the same new token. So when a refresh gets no answer (a network failure, a
        timeout, or a gateway's 502, 503 or 504), this method sends it again with the token
        it still holds, to the address the first send went to, up to twice, 0.5 and 2 seconds
        apart, and then raises the last failure. A refusal is an answer and is never sent
        again. If every send fails, the token on this client is unchanged: call
        ``refresh()`` again within the minute and the answer is the same new token. After the
        minute the old token is refused and the player signs in again. Signing out with
        either token ends both. An Application API older than v2.95.0 ends the old token at
        once, so there a resend after a lost answer is refused.

        **Each send waits 10 seconds** (:data:`APP_TOKEN_REFRESH_TIMEOUT_S`) on a client that
        was given no ``timeout``, so that the resends leave inside that minute. A client
        built with a ``timeout`` of its own waits that long, as for every request.

        **The client's requests follow the address the answer names** (0.42.0, for
        Application API v2.95.1 and later). On ``client.portal`` the answer's
        ``application_api_url`` becomes the endpoint of the client's next request when it
        names another address than the one in use (``client.follow_refresh_address``). From
        v2.95.1 a refresh is answered with the address of the instance that answered it while
        that instance stays in service, so the two differ only when that instance is about
        to be removed, or when the call went through the shared origin.
        """
        operation = REFRESH_APP_TOKEN
        variables: dict[str, Any] = {}
        if current_server is not None:
            operation = REFRESH_APP_TOKEN_ON_SERVER
            variables = {"currentServer": _server_input(current_server)}
        # SENT AGAIN WHEN NO ANSWER CAME. Until Application API v2.95.0 the old token ended
        # the moment the new one existed, so a refresh whose answer was lost could not be sent
        # again: the resend was refused, and the SDK sent every mutation once. From v2.95.0
        # the old token lives one more minute and a refresh with it answers the same new
        # token, so a resend with the token still held is safe. Only for no answer at all
        # (``got_no_answer``): a refusal is the API's answer. Not sent again if the session's
        # token changed during the wait (a sign-out, another sign-in): the transport reads
        # the bearer for each request, and the resend would refresh a token this call was
        # never about.
        #
        # Every send goes to the address the first one went to, whatever moved the client
        # meanwhile (the request path's own re-discovery can, on the third send that got no
        # answer): the address the answer names is followed once an answer has arrived.
        held = self._session.get_token()
        sent_to = self._graphql.get_endpoint()
        timeout = APP_TOKEN_REFRESH_TIMEOUT_S if self._graphql.timeout_is_default else None
        resends = 0
        while True:
            try:
                data = await self._graphql.request(
                    operation, variables, timeout=timeout, endpoint=sent_to
                )
                break
            except CrowdyError as error:
                if resends >= len(APP_TOKEN_REFRESH_RESEND_WAITS_MS) or not got_no_answer(error):
                    raise
                await sleep(APP_TOKEN_REFRESH_RESEND_WAITS_MS[resends] / 1000)
                if self._session.get_token() != held:
                    raise
            resends += 1
        if not isinstance(data, Mapping) or "refreshAppToken" not in data:
            raise CrowdyProtocolError(
                f"{operation.name}: the response has no 'refreshAppToken' field"
            )
        token = _app_token(data["refreshAppToken"])
        self._session.set_token(token.token)
        if self._on_refresh is not None:
            self._on_refresh(token)
        return token

    async def player_pass(self) -> PlayerPass:
        """A player pass for the app token this client holds (``playerPass``; 0.43.0,
        Application API v2.96.0): for that token's player and app, expiring when the token
        does. For a game server that was given a player's token without the answer the
        token came in. Every call that answers an app token already answers a pass with it
        (:attr:`AppTokenResponse.player_pass`), so a server that keeps those answers does
        not need this. The server shows the pass on its hub connection with ``vouch``.

        **The bearer is the player's app token.** The SDK sends whatever token the client
        holds and lets the Application API refuse another kind: a session token is refused
        ``APP_TOKEN_REQUIRED`` (:func:`crowdypy.errors.app_token_required_of`) and an org
        token ``ORG_TOKEN_NOT_ALLOWED``. An org token is what a pass is proof against, so it
        cannot ask for one. A player whose access to the app has ended is refused with the
        reason, as at sign-in. Read-only: it stores nothing on this client.

        ``pass_`` is ``None`` when the answer carried no pass a hub server can read (a pass
        is a string of 1 to 2,048 bytes), so check it before you vouch with it."""
        return _player_pass(await self._request(PLAYER_PASS))

    async def get_consent(self, app_id: str | int) -> dict[str, Any]:
        result: dict[str, Any] = await self._request(PORTAL_CONSENT, {"appId": bigint(app_id)})
        return result

    async def authorize_app(
        self, app_id: str | int, scopes: Sequence[str] | None = None
    ) -> AppAuthorizationGrant:
        input_: dict[str, Any] = {"appId": bigint(app_id)}
        if scopes is not None:
            input_["scopes"] = list(scopes)
        return msgspec.convert(
            await self._request(AUTHORIZE_APP, {"input": input_}), AppAuthorizationGrant
        )

    async def revoke_app_authorization(self, app_id: str | int) -> bool:
        return bool(await self._request(REVOKE_APP_AUTHORIZATION, {"appId": bigint(app_id)}))

    async def my_authorized_apps(self) -> list[AppAuthorizationGrant]:
        return msgspec.convert(await self._request(MY_AUTHORIZED_APPS), list[AppAuthorizationGrant])

    async def set_app_client_settings(
        self,
        app_id: str | int,
        redirect_uris: Sequence[str] | None = None,
        client_type: str | None = None,
        launch_url: str | None = None,
    ) -> dict[str, Any]:
        input_ = omit_none(
            {
                "appId": bigint(app_id),
                "redirectUris": list(redirect_uris) if redirect_uris is not None else None,
                "clientType": client_type,
                "launchUrl": launch_url,
            }
        )
        result: dict[str, Any] = await self._request(SET_APP_CLIENT_SETTINGS, {"input": input_})
        return result

    async def begin_entry(
        self, app_id: str | int, authorize_url: str, redirect_uri: str, state: str | None = None
    ) -> str:
        """Start the PKCE flow: remember a verifier and return the authorize URL to open.

        The verifier never leaves this process; :meth:`complete_entry` looks it up by the
        ``state`` the redirect carries back.
        """
        state = state or generate_state()
        pkce = generate_pkce_pair()
        self._pkce_store.set(state, pkce.verifier)
        parts = urlsplit(authorize_url)
        params = {
            key: values[0] for key, values in parse_qs(parts.query, keep_blank_values=True).items()
        }
        params.update(
            {
                "app_id": str(app_id),
                "code_challenge": pkce.challenge,
                "code_challenge_method": pkce.method,
                "redirect_uri": redirect_uri,
                "state": state,
            }
        )
        return urlunsplit(
            (parts.scheme, parts.netloc, parts.path, urlencode(params), parts.fragment)
        )

    async def complete_entry(self, redirect: str) -> AppTokenResponse | None:
        """Finish the PKCE flow from the URL (or query string) your redirect received.

        Returns ``None`` when it carries no ``code``, and for a GitHub App callback, whose
        ``code`` is GitHub's and must never be spent as a portal code.
        """
        params = _query_params(redirect)
        if {"github", "installation_id", "setup_action"} & params.keys():
            return None
        code = params.get("code")
        if not code:
            return None
        state = params.get("state", "")
        verifier = self._pkce_store.get(state)
        token = await self.exchange_code(code, verifier)
        if state:
            self._pkce_store.remove(state)
        return token
