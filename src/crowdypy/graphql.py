"""The GraphQL HTTP transport.

One endpoint, one token read fresh from the session on every request, the sticky
load-balancer cookie, a timeout, and every failure normalized into a typed
:class:`~crowdypy.errors.CrowdyError`.

This module is the async source; ``crowdypy._sync.graphql`` is generated from it by
``scripts/unasync.py``. Write it so that removing ``async``/``await`` yields correct
blocking code.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Awaitable, Callable, Mapping
from http.cookiejar import CookieJar, DefaultCookiePolicy
from typing import Any

import httpx
import msgspec

from crowdypy._default_origin import CROWDY_DEFAULT_HTTP_ORIGIN
from crowdypy._dropped_read import got_no_answer
from crowdypy._no_redirect import REDIRECT_NOT_FOLLOWED, answered_with_redirect
from crowdypy._operation import Operation
from crowdypy._scrub import token_problem
from crowdypy._version import __version__
from crowdypy.datacenter_redirect import DatacenterMove, move_from_errors
from crowdypy.errors import (
    APP_UNAVAILABLE_CODE,
    CrowdyAppUnavailableError,
    CrowdyError,
    CrowdyGraphQLError,
    CrowdyHttpError,
    CrowdyNetworkError,
    CrowdyProtocolError,
    CrowdyTimeoutError,
    CrowdyUserCodeFaultError,
)
from crowdypy.lb_cookie import LbCookieStore
from crowdypy.reach import UnreachableEndpoint
from crowdypy.session import SessionStore

__all__ = [
    "DEFAULT_CONNECT_TIMEOUT_S",
    "DEFAULT_TIMEOUT_S",
    "REDIRECT_NOT_FOLLOWED",
    "AsyncGraphQLClient",
    "UnreachableHandler",
    "WrongDatacenterHandler",
    "graphql_endpoint",
]

WrongDatacenterHandler = Callable[[DatacenterMove], bool]
#: Called when requests in a row got no answer from the endpoint
#: (``set_unreachable_handler``), with the endpoint, the count and the last failure.
UnreachableHandler = Callable[[UnreachableEndpoint], Awaitable[None]]
#: How long a request waits for its answer when the client was given no ``timeout``, in seconds.
DEFAULT_TIMEOUT_S = 60.0
#: How long a request waits for a connection when the client was given no
#: ``connect_timeout``, in seconds.
DEFAULT_CONNECT_TIMEOUT_S = 5.0

_USER_AGENT = f"crowdypy/{__version__}"
_JSON_DECODER = msgspec.json.Decoder()
_JSON_ENCODER = msgspec.json.Encoder()


def graphql_endpoint(url: str | None, suffix: str = "graphql") -> str | None:
    """``https://host`` and ``https://host/graphql`` both become ``https://host/graphql``."""
    if url is None or not url.strip():
        return None
    trimmed = url.strip().rstrip("/")
    return trimmed if trimmed.endswith(f"/{suffix}") else f"{trimmed}/{suffix}"


def _no_cookie_jar() -> CookieJar:
    # httpx would otherwise remember every Set-Cookie and replay it. The only cookie
    # this SDK carries is the LB pin, sent explicitly so the realtime socket can send
    # the identical value.
    return CookieJar(policy=DefaultCookiePolicy(allowed_domains=[]))


def _one_line(error: BaseException) -> str:
    """An error's message on one line, at most 200 characters, for a log or a report."""
    return " ".join(str(error).split())[:200]


class _NotSent(Exception):
    """A request that never left this machine: its token cannot travel in a header, or the
    HTTP client refused it before sending. It says nothing about the endpoint, so the
    transport neither counts it as a request that got no answer nor as an answer. Its text
    is fixed and never holds a header."""


#: What an error says of a request the HTTP client refused before sending. The HTTP
#: client's own text is not shown: it names the header it refused, value included.
_REFUSED_BY_HTTP_CLIENT = (
    "the request was not sent: the HTTP client refused it before sending, for a header's "
    "value it cannot carry or for the state of its connection. What the HTTP client said "
    "is not shown, because it can hold the request's headers."
)


def _raise_for_errors(errors: list[Mapping[str, Any]]) -> None:
    # Subclasses rather than codes to remember: every existing `except
    # CrowdyGraphQLError` keeps working, and only code that wants to tell "your app is
    # offline" or "the app's own code failed" apart has to look further.
    if any((e.get("extensions") or {}).get("code") == APP_UNAVAILABLE_CODE for e in errors):
        raise CrowdyAppUnavailableError(errors)
    if any(isinstance((e.get("extensions") or {}).get("blame"), str) for e in errors):
        raise CrowdyUserCodeFaultError(errors)
    raise CrowdyGraphQLError(errors)


class AsyncGraphQLClient:
    """POSTs operations to one endpoint and returns their ``data``.

    Most callers use the typed sub-clients on the client; ``client.graphql`` is the
    escape hatch for a field no sub-client wraps yet.

    **It follows no HTTP redirect.** The Application API never answers a GraphQL request
    with one, so a redirect is refused as a :class:`~crowdypy.errors.CrowdyHttpError` whose
    text is :data:`REDIRECT_NOT_FOLLOWED`, and the request, with its Bearer token, goes
    nowhere else. Every request asks for no redirect whatever the ``http_client`` it was
    given does for its own requests, and an ``httpx`` client obeys that. **An
    ``http_client`` you supply must not follow a redirect by itself** (a transport or a
    hook of its own that sends the request on): the SDK refuses an answer it can tell was
    followed, and cannot tell every one.
    """

    def __init__(
        self,
        session: SessionStore,
        *,
        endpoint: str | None = None,
        timeout: float | None = None,
        connect_timeout: float | None = None,
        logger: logging.Logger | None = None,
        lb_cookie_store: LbCookieStore | None = None,
        http_client: httpx.AsyncClient | None = None,
        on_wrong_datacenter: WrongDatacenterHandler | None = None,
    ) -> None:
        # The last resort is the tier's PUBLIC origin from the generated default, never
        # localhost: an unconfigured client should reach the real API, not "connection
        # refused" against its own machine.
        self._endpoint = endpoint or f"{CROWDY_DEFAULT_HTTP_ORIGIN}/graphql"
        self._timeout = DEFAULT_TIMEOUT_S if timeout is None else timeout
        self._timeout_is_default = timeout is None
        # 0 (or below) sets no connect timeout of its own: connecting then waits as long as
        # the request may.
        self._connect_timeout = (
            DEFAULT_CONNECT_TIMEOUT_S if connect_timeout is None else max(0.0, connect_timeout)
        )
        self._session = session
        self._logger = logger or logging.getLogger("crowdypy")
        self._lb_cookie_store = lb_cookie_store
        self._owns_http = http_client is None
        self._http = http_client or httpx.AsyncClient(cookies=_no_cookie_jar())
        self._on_wrong_datacenter = on_wrong_datacenter
        # The unreachable count and its handler, under one lock with the flag that says the
        # handler is running. The handler itself runs outside it.
        self._reach_lock = threading.Lock()
        self._on_unreachable: UnreachableHandler | None = None
        self._unreachable_after = 0
        #: Requests in a row that got no answer from the endpoint in use.
        self._unreachable_count = 0
        self._unreachable_handler_running = False

    @property
    def endpoint(self) -> str:
        return self._endpoint

    def get_endpoint(self) -> str:
        return self._endpoint

    def bearer(self) -> str | None:
        """The bearer token the next request will carry, or ``None`` when it will carry
        none. It reads the session the requests read, so a check made on it (a call that
        must not send an org token from a page) is a check on what is sent."""
        return self._session.get_token()

    def set_endpoint(self, endpoint: str) -> None:
        """Point later requests at another instance (direct connect re-discovery). Requests
        already out keep the endpoint they were sent to."""
        with self._reach_lock:
            if endpoint != self._endpoint:
                # What the endpoint it left did not answer says nothing about this one.
                self._unreachable_count = 0
            self._endpoint = endpoint

    @property
    def timeout(self) -> float:
        """How long a request waits for its answer, in seconds."""
        return self._timeout

    @property
    def connect_timeout(self) -> float:
        """How long a request waits for a connection, in seconds, apart from
        :attr:`timeout`, which each later step of the request waits
        (:data:`DEFAULT_CONNECT_TIMEOUT_S`, 5 seconds, unless the client was given another;
        0 for none of its own). An address where nothing answers is told from a request
        that is slow: the call fails as a :class:`~crowdypy.errors.CrowdyTimeoutError`
        after this long, counts as a request that got no answer, and the request path's
        re-discovery starts that much sooner. Never longer than the request's timeout: the
        shorter of the two is used. CrowdyCPP's ``ClientConfig::connectTimeoutMs``."""
        return self._connect_timeout

    @property
    def timeout_is_default(self) -> bool:
        """Whether the client was given no ``timeout`` of its own (:data:`DEFAULT_TIMEOUT_S`
        applies). A call with a shorter wait of its own, such as ``portal.refresh``, uses it
        only then: a ``timeout`` the caller set is kept for every request."""
        return self._timeout_is_default

    def set_wrong_datacenter_handler(self, handler: WrongDatacenterHandler | None) -> None:
        self._on_wrong_datacenter = handler

    def set_unreachable_handler(
        self, handler: UnreachableHandler | None, after_failures: int = 3
    ) -> None:
        """Call ``handler`` once ``after_failures`` requests in a row got no answer from the
        endpoint in use (a network failure, a timeout, or a gateway's 502, 503 or 504 with no
        GraphQL errors), with an :class:`~crowdypy.reach.UnreachableEndpoint`. No handler, or
        an ``after_failures`` of 0, counts nothing.

        Under direct connect the endpoint names one API instance, and a client that only
        makes requests has no socket to tell it that the instance went away. The client's
        handler asks the discovery origin where to go, naming the endpoint that did not
        answer. Any answer, a refusal included, starts the count again; so does
        :meth:`set_endpoint`. The outcome of a request sent to an endpoint the client has
        since left counts for nothing. While the handler runs no failure is counted, so
        requests that fail together report once. The request that reached the count still
        raises its own error: it is not sent again. A handler that raises is contained.
        CrowdyCPP's ``setUnreachableHandler``."""
        with self._reach_lock:
            # The count is kept: what the endpoint did not answer before still counts.
            self._on_unreachable = handler
            self._unreachable_after = max(0, after_failures)

    async def request(
        self,
        operation: Operation,
        variables: Mapping[str, Any] | None = None,
        *,
        timeout: float | None = None,
        endpoint: str | None = None,
        bearer: str | None = None,
    ) -> dict[str, Any]:
        """Send one generated (or inline) operation and return its ``data``. ``timeout``,
        ``endpoint`` and ``bearer`` are :meth:`query`'s."""
        result: dict[str, Any] = await self.query(
            operation.document,
            variables,
            operation_name=operation.name,
            timeout=timeout,
            endpoint=endpoint,
            bearer=bearer,
        )
        return result

    async def query(
        self,
        document: str,
        variables: Mapping[str, Any] | None = None,
        *,
        operation_name: str | None = None,
        timeout: float | None = None,
        endpoint: str | None = None,
        bearer: str | None = None,
    ) -> Any:
        """Send a raw GraphQL document. Prefer :meth:`request` with an :class:`Operation`.

        ``timeout`` (seconds) is this request's own wait in place of the client's.
        ``endpoint`` sends this request to that GraphQL endpoint in place of the one in use,
        which is how a call that is sent again reaches the address its first try went to; a
        ``WRONG_DATACENTER`` retry still goes where the client moved.

        ``bearer`` sends this request with that Bearer token in place of the client's own,
        which is left as it is (0.44.0). For a server that holds its players' app tokens
        and reads for one of them (``fleet_sessions.read_player``): one request, no second
        client. It is used for this request alone (its one ``WRONG_DATACENTER`` retry
        included) and kept nowhere: :meth:`bearer` still answers the client's own token,
        and the next request carries that.

        A token is a string of visible ASCII characters with no white space. Anything else
        is refused before a request is made, with a ``ValueError`` that describes the value
        and never shows it: a line break at the end of a token read from a file is the
        usual cause. The client's own token is held to the same rule when a request is
        sent: a request whose token cannot travel in a header raises
        :class:`~crowdypy.errors.CrowdyProtocolError`, is not sent, and does not count as a
        request the endpoint did not answer."""
        if bearer is not None:
            problem = token_problem(bearer)
            if problem is not None:
                # Described and never shown: a message is logged. An HTTP library that
                # refuses a header names the whole value, so the check is made here.
                raise ValueError(
                    "a request's own bearer is a token of visible ASCII characters with no "
                    f"white space, and was given {problem}"
                )
        sent_to = endpoint or self._endpoint
        try:
            return await self._attempt(
                document, variables, operation_name, sent_to, timeout, bearer
            )
        except CrowdyGraphQLError as error:
            move = move_from_errors(error.graphql_errors)
            if move is None or self._on_wrong_datacenter is None:
                raise
            # ONE retry, and only after the endpoint actually moved. Without the retry
            # every call fails once and the application has to repeat it; without the
            # "actually moved" check a declined or no-op move re-sends to the same
            # instance and is refused identically, forever. A second WRONG_DATACENTER
            # after a real move is a placement problem for an operator, not a loop.
            try:
                moved = self._on_wrong_datacenter(move) is True
            except Exception:
                self._logger.warning(
                    "datacenter redirect handler failed; surfacing the original error",
                    exc_info=True,
                )
                raise error from None
            # Another request's redirect may have moved the client while this one was out.
            # The client then sits somewhere other than where this request was sent, so the
            # retry reaches the new datacenter; with the endpoint unchanged the refusal stands.
            if not moved and self._endpoint == sent_to:
                raise
            self._logger.info(
                "moved to %s at %s and retrying",
                move.app_datacenter or "the app's datacenter",
                move.application_api_url,
            )
            return await self._attempt(
                document, variables, operation_name, self._endpoint, timeout, bearer
            )

    async def prime_lb_cookie(self) -> None:
        """Ask the load balancer for its pin before opening a realtime socket."""
        if self._lb_cookie_store is None or self._lb_cookie_store.get_value():
            return
        await self._attempt("{ __typename }", None, None, self._endpoint, None, None)

    async def _attempt(
        self,
        document: str,
        variables: Mapping[str, Any] | None,
        operation_name: str | None,
        sent_to: str,
        timeout: float | None,
        bearer: str | None,
    ) -> Any:
        not_sent: str | None = None
        result: Any = None
        try:
            result = await self._send(document, variables, operation_name, sent_to, timeout, bearer)
        except _NotSent as refused:
            not_sent = str(refused)
        except CrowdyError as error:
            if got_no_answer(error):
                await self._note_no_answer(sent_to, error)
            else:
                self._note_answer(sent_to)  # a refusal is an answer: the endpoint is there
            raise
        if not_sent is not None:
            # Raised here, outside the handler, so the error has no cause and no context.
            # The request never left this machine: it says nothing about the endpoint, and
            # the count of requests it did not answer is left as it is.
            raise CrowdyProtocolError(not_sent)
        self._note_answer(sent_to)
        return result

    def _note_answer(self, sent_to: str) -> None:
        with self._reach_lock:
            if sent_to == self._endpoint:
                self._unreachable_count = 0

    async def _note_no_answer(self, sent_to: str, error: CrowdyError) -> None:
        with self._reach_lock:
            handler = self._on_unreachable
            # A request out across a move reports on the endpoint the client left. And while
            # the handler decides where to go, more failures against the same endpoint are
            # the same news: counting them would call it again the moment it returned (and a
            # handler that asks through this transport, and fails, would start itself).
            if (
                sent_to != self._endpoint
                or handler is None
                or self._unreachable_after <= 0
                or self._unreachable_handler_running
            ):
                return
            self._unreachable_count += 1
            if self._unreachable_count < self._unreachable_after:
                return
            gone = UnreachableEndpoint(sent_to, self._unreachable_count, _one_line(error))
            self._unreachable_count = 0
            self._unreachable_handler_running = True
        try:
            await handler(gone)
        except Exception:  # the request's own error is what the caller is owed
            self._logger.warning("the unreachable-endpoint handler failed", exc_info=True)
        finally:
            with self._reach_lock:
                self._unreachable_handler_running = False

    async def _send(
        self,
        document: str,
        variables: Mapping[str, Any] | None,
        operation_name: str | None,
        sent_to: str,
        timeout: float | None,
        bearer: str | None,
    ) -> Any:
        wait = self._timeout if timeout is None else timeout
        connect = min(wait, self._connect_timeout) if self._connect_timeout > 0 else wait
        headers = {"Content-Type": "application/json", "User-Agent": _USER_AGENT}
        # This request's own bearer when it has one; the client's otherwise. Read here and
        # kept nowhere, so no later request can carry another request's token.
        token = bearer if bearer is not None else self._session.get_token()
        if token:
            problem = token_problem(token)
            if problem is not None:
                # The client's own token (a request's own was checked in `query`). The HTTP
                # library would refuse the header and name its whole value.
                raise _NotSent(
                    "the request was not sent: the client's token cannot travel in a header. "
                    f"It is {problem}. Strip the token where it is read, then give it to the "
                    "client again."
                )
            headers["Authorization"] = f"Bearer {token}"
        lb_cookie = self._lb_cookie_store.header_value() if self._lb_cookie_store else None
        if lb_cookie:
            headers["Cookie"] = lb_cookie
        body: dict[str, Any] = {"query": document, "variables": dict(variables or {})}
        if operation_name:
            body["operationName"] = operation_name
        response: Any = None
        try:
            response = await self._http.post(
                sent_to,
                content=_JSON_ENCODER.encode(body),
                headers=headers,
                timeout=httpx.Timeout(wait, connect=connect),
                # The request and its Bearer token go to `sent_to` and nowhere a redirect
                # names, whatever the HTTP client the caller gave does for its own requests.
                follow_redirects=False,
            )
        except (httpx.LocalProtocolError, UnicodeError):
            # The HTTP client refused the request before it sent it: a header it cannot
            # carry (the caller's client's own, or the balancer cookie), or the state of
            # its connection. Its text names the header's whole value, so nothing of it is
            # kept: the error is raised below, outside this handler.
            response = None
        except httpx.ConnectTimeout as exc:
            # No connection in the time connecting may take: nothing answers there.
            raise CrowdyTimeoutError(connect * 1000) from exc
        except httpx.TimeoutException as exc:
            raise CrowdyTimeoutError(wait * 1000) from exc
        except httpx.HTTPError as exc:
            raise CrowdyNetworkError(exc) from exc
        if response is None:
            raise _NotSent(_REFUSED_BY_HTTP_CLIENT)
        redirect = answered_with_redirect(response, sent_to)
        if redirect is not None:
            # Nothing of the answer is read: not its body, its cookies or where it pointed.
            raise CrowdyHttpError(redirect, REDIRECT_NOT_FOLLOWED)
        if self._lb_cookie_store is not None:
            self._lb_cookie_store.ingest_set_cookie(response.headers.get_list("set-cookie"))
        if response.status_code < 200 or response.status_code >= 300:
            raise CrowdyHttpError(response.status_code, response.text)
        try:
            result = _JSON_DECODER.decode(response.content)
        except msgspec.DecodeError as exc:
            raise CrowdyNetworkError(exc) from exc
        if not isinstance(result, dict):
            raise CrowdyNetworkError(f"unexpected GraphQL response: {type(result).__name__}")
        errors = result.get("errors")
        if errors:
            _raise_for_errors(errors)
        return result.get("data")

    async def aclose(self) -> None:
        if self._owns_http:
            await self._http.aclose()

    async def __aenter__(self) -> AsyncGraphQLClient:
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        await self.aclose()
