"""The SDK follows no redirect on a request that carries a credential. Not exported, apart
from :data:`REDIRECT_NOT_FOLLOWED`. CrowdyJS (``src/no-redirect.ts``) and CrowdyCPP apply the
same rule.

The Application API answers a GraphQL request itself and never with a redirect: when an app
lives elsewhere it says so in a refusal the client reads (``WRONG_DATACENTER``), and the
client follows that address only inside its estate (:mod:`crowdypy.estate`). A redirect
therefore comes from something between the client and the API. Followed, it sends the
request's body (the operation and its variables: a password at sign-in, an assertion, a code
verifier) and its Bearer token to whatever address it names, and the answer from there is
read as the API's.

So every HTTP request the SDK sends asks for no redirect, whatever the HTTP client it was
given does for its own requests, and an answer that is a redirect is a failure whose text
never names where it pointed. A WebSocket the SDK opens (a subscription, a hub connection)
follows none either: what is sent on it after it opens, the Bearer token of a subscription or
a player's pass on a hub connection, goes only to the address the SDK dialled.

Both clients share this module (``scripts/unasync.py`` leaves it out): put nothing that waits
in it.
"""

from __future__ import annotations

import sys
from typing import Any
from urllib.parse import urlsplit

__all__ = [
    "REDIRECT_NOT_FOLLOWED",
    "answered_with_redirect",
    "no_redirect_connect",
    "socket_was_redirected",
    "upgrade_was_redirected",
]

#: What an error says of a redirect that was not followed. It never names where it pointed.
REDIRECT_NOT_FOLLOWED = (
    "the endpoint answered with a redirect, which the SDK does not follow: a request and its "
    "Bearer token go only to the address the client was given or one the Application API "
    "named. Check the URL the client was given (its scheme, host and path)."
)

_DEFAULT_PORTS = {"http": 80, "https": 443, "ws": 80, "wss": 443}


def _place(url: object) -> tuple[str, str, int | None, str] | None:
    """Where a URL points, without its query: scheme, host, port and path."""
    try:
        parts = urlsplit(str(url))
        port = parts.port
    except ValueError:
        return None
    scheme = parts.scheme.lower()
    return (
        scheme,
        (parts.hostname or "").lower(),
        port if port is not None else _DEFAULT_PORTS.get(scheme),
        parts.path or "/",
    )


def answered_with_redirect(response: Any, sent_to: str) -> int | None:
    """The status to report when ``response`` is a redirect, or the answer to a redirect that
    the HTTP client followed although the request asked it not to; ``None`` for an answer
    from the address the request was sent to.

    The SDK asks for no redirect on every request (``follow_redirects=False``), which an
    ``httpx`` client obeys whatever it was built with. An HTTP client that follows one all
    the same shows it in one of two ways, and both are refused: the answer's ``history``
    names the redirects it followed, or the answer's request went somewhere other than
    ``sent_to``. A transport that follows a redirect and shows neither cannot be told from
    one that did not: such a transport must not be given to the SDK."""
    history = getattr(response, "history", None)
    if history:
        first = getattr(history[0], "status_code", None)
        return first if isinstance(first, int) else 302
    status = getattr(response, "status_code", None)
    if isinstance(status, int) and 300 <= status < 400:
        return status
    try:
        answered = getattr(response, "url", None)
    except RuntimeError:  # an httpx response that was given no request
        answered = None
    if answered is None:
        return None
    sent, got = _place(sent_to), _place(answered)
    if sent is not None and got is not None and sent != got:
        return 302
    return None


def no_redirect_connect(connect: Any) -> Any:
    """``connect`` of the ``websockets`` library as one that follows no redirect: an answer
    to the opening handshake that is a redirect is then a refused handshake, as any other
    status that is not 101 is. The library follows up to ten redirects by itself in the
    versions that have ``process_redirect``; in the others it follows none.

    The asyncio ``connect`` is a class with that method. The threading ``connect`` is a
    function over a class of its module, ``reconnect``, which has it."""
    if isinstance(connect, type):
        if not hasattr(connect, "process_redirect"):
            return connect

        class _Connect(connect):  # type: ignore[misc]
            def process_redirect(self, exc: Exception) -> Exception | str:
                return exc

        return _Connect
    module = sys.modules.get(getattr(connect, "__module__", None) or "")
    connecter = getattr(module, "reconnect", None)
    if not (
        isinstance(connecter, type)
        and hasattr(connecter, "process_redirect")
        and callable(getattr(connecter, "connect", None))
    ):
        return connect

    class _Connecter(connecter):  # type: ignore[misc, valid-type]
        def process_redirect(self, exc: Exception) -> Exception | str:
            return exc

    def dial(uri: str, **options: Any) -> Any:
        return _Connecter(uri, **options).connect()

    return dial


def upgrade_was_redirected(error: BaseException) -> bool:
    """Whether a failed opening handshake was answered with a redirect."""
    status = getattr(getattr(error, "response", None), "status_code", None)
    return isinstance(status, int) and 300 <= status < 400


def socket_was_redirected(socket: Any, dialled: str) -> bool:
    """Whether an open WebSocket is connected somewhere other than ``dialled``: the library
    followed a redirect although it was asked not to. Read from the handshake request the
    socket was opened with; a socket that does not say is taken as it is."""
    request = getattr(socket, "request", None)
    headers = getattr(request, "headers", None)
    path = getattr(request, "path", None)
    if headers is None or not isinstance(path, str):
        return False
    try:
        host = headers.get("Host")
    except Exception:
        return False
    if not isinstance(host, str):
        return False
    sent = _place(dialled)
    if sent is None:
        return False
    scheme, name, port, _ = sent
    asked = urlsplit(dialled)
    asked_target = (asked.path or "/") + (f"?{asked.query}" if asked.query else "")
    got = _place(f"{scheme}://{host}")
    if got is None:
        return True
    return (got[1], got[2]) != (name, port) or path != asked_target
