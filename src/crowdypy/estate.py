"""Whether a client may follow an address a server names.

A client is told where to go by several voices: a ``WRONG_DATACENTER`` refusal, the shared
origin's answer to a re-discovery, the address a token refresh answers, and the gateway a
hub connection is handed. Each arrives from a server the client already trusts, and each
moves the client's requests or opens a socket, with its bearer token on them.
:func:`why_not_follow` is the one rule every path that moves a client asks before it moves,
so the paths cannot drift:

1. **The estate rule** (:func:`is_same_estate`): the address is on the site the client is
   already on, which is the same host or the same last two DNS labels.
2. **The IP rule**: an IP address has no site. When either host is an IP literal, the two
   hosts are the same host.
3. **The scheme rule**: a client on ``https`` or ``wss`` is not moved to ``http`` or ``ws``,
   where its token would travel in the clear. ``http`` to ``http`` is followed (local
   development), and any client follows an ``https`` or ``wss`` address.

CrowdyJS (``src/estate.ts``: ``isSameEstate``, ``whyNotFollow``, ``mayFollow``) and CrowdyCPP
(``isSameEstate``) carry the same three rules; change them together. Two refusals here are
this module's own, and only ever stricter: an address that carries userinfo, and one with a
backslash, a blank or a control character in it, are never followed.
"""

from __future__ import annotations

import re
from urllib.parse import urlsplit

__all__ = [
    "estate_hostname",
    "is_ip_literal",
    "is_same_estate",
    "may_follow",
    "same_estate_hosts",
    "why_not_follow",
]

_SECURE = frozenset({"https", "wss"})
_PLAIN = frozenset({"http", "ws"})
_IPV4 = re.compile(r"\d{1,3}(\.\d{1,3}){3}")
_NUMBER = re.compile(r"\d+|0[xX][0-9a-fA-F]*")
#: What no address a server names legitimately holds: a backslash (a path separator to a
#: browser, part of the userinfo to Python), a blank or a control character.
_NOT_IN_A_URL = re.compile(r"[\\\x00-\x20\x7f]")


def estate_hostname(url: str) -> str | None:
    """The lowercased host of an absolute URL, or ``None`` when it has none. An IPv6 literal
    keeps its brackets, and one trailing dot is dropped."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return None
    if not parts.scheme or not parts.netloc:
        return None
    host = parts.hostname
    if not host:
        return None
    if ":" in host:
        return f"[{host}]"
    return host.lower().removesuffix(".") or None


def is_ip_literal(host: str) -> bool:
    """Whether a host is an IP address and so has no site: a bracketed IPv6 literal, an IPv4
    address, or a name whose last label is a number (which an HTTP client reads as an IPv4
    address in another notation)."""
    if host.startswith("["):
        return True
    if _IPV4.fullmatch(host) is not None:
        return True
    return _NUMBER.fullmatch(host.rsplit(".", 1)[-1]) is not None


def same_estate_hosts(a: str, b: str) -> bool:
    """The estate rule and the IP rule for two hosts, each lowercased with an IPv6 literal in
    brackets: the same host, or two DNS names with the same last two labels. Never two
    different IP literals, never a bare single-label name with another, and never a name
    with an empty label."""
    a = a.removesuffix(".")
    b = b.removesuffix(".")
    if not a or not b:
        return False
    if a == b:
        return True
    if is_ip_literal(a) or is_ip_literal(b):
        return False
    site_a = a.split(".")[-2:]
    site_b = b.split(".")[-2:]
    return site_a == site_b and len(site_a) == 2 and all(site_a)


def is_same_estate(current: str, candidate: str) -> bool:
    """Whether following ``candidate`` keeps a client on the site it is on at ``current``
    (two absolute URLs): the same host, or the same last two DNS labels, so
    ``ck-va-4.prod.example.com`` and ``ck.prod.example.com`` match and ``example.com.evil.net``
    does not.

    An IP literal has no site: "the last two labels" of ``203.0.113.1`` and of
    ``192.168.113.1`` are both ``113.1``, which would put two unrelated machines on one
    estate. When either host is an IP literal, the two must be the same host (0.42.0).

    It says nothing of the scheme: ask :func:`may_follow` before following an address.
    """
    a = estate_hostname(current)
    b = estate_hostname(candidate)
    if a is None or b is None:
        return False
    return same_estate_hosts(a, b)


def _scheme(url: str) -> str | None:
    try:
        return urlsplit(url).scheme.lower() or None
    except ValueError:
        return None


def why_not_follow(current: str, candidate: str) -> str | None:
    """Why a client on ``current`` may not follow a server-named ``candidate``, as a phrase
    for a log, or ``None`` when it may (0.42.0). The one rule for every path that follows an
    address a server names; CrowdyJS's ``whyNotFollow``.

    - Either value is not an absolute URL: refused.
    - ``candidate`` is not ``http``, ``https``, ``ws`` or ``wss``: refused.
    - ``candidate`` carries userinfo, or a backslash, a blank or a control character: refused.
    - ``candidate`` is outside the estate of ``current`` (:func:`is_same_estate`, which
      requires the same host when either is an IP literal): refused.
    - ``current`` is ``https`` or ``wss`` and ``candidate`` is ``http`` or ``ws``: refused,
      because the client's token would travel in the clear. A client on ``http`` (local
      development) may follow an ``http`` address, and any client may follow an ``https`` or
      ``wss`` one.

    The phrase names no URL: the caller's log line names the addresses.
    """
    source = _scheme(current)
    target = _scheme(candidate)
    current_host = estate_hostname(current)
    candidate_host = estate_hostname(candidate)
    if source is None or current_host is None:
        return "the endpoint in use is not an absolute URL"
    if target is None or candidate_host is None or _NOT_IN_A_URL.search(candidate):
        return "it is not an absolute URL"
    if target not in _SECURE and target not in _PLAIN:
        return "it is not an http or WebSocket address"
    try:
        named = urlsplit(candidate)
        credentials = bool(named.username) or bool(named.password) or "@" in named.netloc
        named.port  # noqa: B018 -- a malformed port raises here
    except ValueError:
        return "it is not an absolute URL"
    if credentials:
        return "it carries credentials"
    if not same_estate_hosts(current_host, candidate_host):
        if is_ip_literal(current_host) or is_ip_literal(candidate_host):
            return "it is another host, and an IP address is followed only to itself"
        return "it is outside this client's estate"
    if source in _SECURE and target not in _SECURE:
        return "it is not https or wss, and the endpoint in use is"
    return None


def may_follow(current: str, candidate: str) -> bool:
    """Whether a client on ``current`` may follow a server-named ``candidate``:
    :func:`why_not_follow` found nothing. CrowdyJS's ``mayFollow``."""
    return why_not_follow(current, candidate) is None
