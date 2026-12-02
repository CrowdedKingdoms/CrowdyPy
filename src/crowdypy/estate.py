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
4. **The host rule**: the address's host is written in plain ASCII with no percent sign.
   This module compares host strings and decodes nothing, and an HTTP client may decode
   ``%2e`` to a dot or turn a name outside ASCII into another one before it connects. So
   such a host is refused and never decoded: what was compared is what is dialed.

A move names an address for requests and, sometimes, one for the WebSocket.
:func:`why_not_move` asks :func:`why_not_follow` about both, and every path that moves a
client calls it, so that no path carries a copy of the rule of its own.

CrowdyCPP (``crowdy/graphql/estate.hpp``: ``isSameEstate``, ``whyNotFollow``, ``whyNotMove``)
carries these rules line for line, and CrowdyJS (``src/estate.ts``: ``isSameEstate``,
``whyNotFollow``, ``mayFollow``) the first three, its URL parser doing the fourth's work;
change them together. Like CrowdyCPP, this module also refuses an address that carries
userinfo, and one with a backslash, a blank or a control character in it: no address the
platform names has one, and HTTP clients disagree about which host such a URL means.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import urlsplit

__all__ = [
    "RefusedMove",
    "estate_hostname",
    "is_ip_literal",
    "is_same_estate",
    "may_follow",
    "same_estate_hosts",
    "why_host_not_plain",
    "why_not_follow",
    "why_not_move",
]

_SECURE = frozenset({"https", "wss"})
_PLAIN = frozenset({"http", "ws"})
_NUMBER = re.compile(r"\d+|0[xX][0-9a-fA-F]+")
#: What no address a server names legitimately holds: a backslash (a path separator to a
#: browser, part of the userinfo to Python), a blank or a control character.
_NOT_IN_A_URL = re.compile(r"[\\\x00-\x20\x7f]")


def estate_hostname(url: str) -> str | None:
    """The lowercased host of an absolute URL, or ``None`` when it has none. An IPv6 literal
    keeps its brackets."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return None
    if not parts.scheme or not parts.netloc:
        return None
    host = parts.hostname
    if not host:
        return None
    return f"[{host}]" if ":" in host else host.lower()


def is_ip_literal(host: str) -> bool:
    """Whether a host is an IP address and so has no site: a bracketed IPv6 literal, or a
    host whose last label is a number. The second is wider than four dotted decimals on
    purpose: resolvers also read ``127.1``, ``2130706433`` and ``0x7f.0.0.1`` as IPv4
    addresses, and each of those has a numeric last label."""
    if not host:
        return False
    if host.startswith("["):
        return True
    return _NUMBER.fullmatch(host.removesuffix(".").rsplit(".", 1)[-1]) is not None


def _has_empty_label(host: str) -> bool:
    # ``ck.example.com.`` names the same machine as ``ck.example.com``, and its "last two
    # labels" are ``com.``, which every other name with a trailing dot shares.
    return not host or host.startswith(".") or host.endswith(".") or ".." in host


def same_estate_hosts(a: str, b: str) -> bool:
    """The estate rule and the IP rule for two hosts, each lowercased with an IPv6 literal in
    brackets: the same host, or two DNS names with the same last two labels. Never two
    different IP literals, never a bare single-label name with another, and a name with an
    empty label (a trailing dot) only with itself."""
    if not a or not b:
        return False
    if a == b:
        return True
    if is_ip_literal(a) or is_ip_literal(b):
        return False
    if _has_empty_label(a) or _has_empty_label(b):
        return False
    site_a = a.split(".")[-2:]
    return site_a == b.split(".")[-2:] and len(site_a) == 2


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


def why_host_not_plain(url: str) -> str | None:
    """Why the host of an address a server names cannot be trusted as it is written, as a
    phrase, or ``None`` when it can (0.42.1; the check itself is 0.42.0's, in
    :func:`why_not_follow`). The host or port has a percent sign or a character outside
    ASCII. The rules here compare host strings and decode nothing, and an HTTP or WebSocket
    client may decode ``%2e`` to a dot or convert a name outside ASCII before it connects, so
    what was compared would not be what is dialed. Such a host is refused and never decoded.

    One function, asked by both rules that decide where a credential may go on a server's
    word: :func:`why_not_follow` (the player's bearer) and
    ``crowdypy.domains.exec.exec_gateway_refusal`` (a hub connect token). CrowdyCPP's
    ``whyHostNotPlain``. A URL that does not parse has no host to judge and answers
    ``None``: both callers refuse it before they ask."""
    try:
        authority = urlsplit(url).netloc
    except ValueError:
        return None
    if "%" in authority or not authority.isascii():
        return "its host has a percent sign or a character outside ASCII"
    return None


def why_not_follow(current: str, candidate: str) -> str | None:
    """Why a client on ``current`` may not follow a server-named ``candidate``, as a phrase
    for a log, or ``None`` when it may (0.42.0). The one rule for every path that follows an
    address a server names; CrowdyCPP's and CrowdyJS's ``whyNotFollow``.

    - Either value is not an absolute URL: refused.
    - ``candidate`` is not ``http``, ``https``, ``ws`` or ``wss``: refused.
    - ``candidate`` carries userinfo, a backslash, a blank or a control character: refused.
    - ``candidate`` has a percent sign or a character outside ASCII in its host or port:
      refused, to itself as well. ``ck%2eevil.com`` has one label here and two once an HTTP
      client has decoded it, a percent-encoded label inside the estate is another name than
      the one compared, a name outside ASCII is dialed as whatever the HTTP client converts
      it to, and an IPv6 zone id (``[fe80::1%25eth0]``) names an interface of this machine.
      Nothing is decoded to find out: no address the platform names has any of them.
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
    if target is None or candidate_host is None:
        return "it is not an absolute URL"
    if target not in _SECURE and target not in _PLAIN:
        return "it is not an http or WebSocket address"
    try:
        named = urlsplit(candidate)
        authority = named.netloc
        named.port  # noqa: B018 -- a malformed port raises here
    except ValueError:
        return "it is not an absolute URL"
    if "@" in authority:
        return "it carries credentials"
    if _NOT_IN_A_URL.search(candidate):
        return "it has a character no address has"
    not_plain = why_host_not_plain(candidate)
    if not_plain is not None:
        return not_plain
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


@dataclass(frozen=True, slots=True)
class RefusedMove:
    """Which address of a move was refused, and why (:func:`why_not_follow`'s phrase)."""

    #: The WebSocket's address; false, the requests'.
    web_socket: bool
    why: str


def why_not_move(current: str, http_url: str, ws_url: str | None = None) -> RefusedMove | None:
    """Why a client on ``current`` may not make a server-named move, or ``None`` when it may
    (0.42.0; CrowdyCPP's ``whyNotMove``). A move names an address for requests (``http_url``)
    and, when ``ws_url`` is given, one for the WebSocket. The bearer goes to both, so both
    are asked about, and the whole move is refused when either fails. Every path that moves
    a client on a server's word calls this one function."""
    why = why_not_follow(current, http_url)
    if why is not None:
        return RefusedMove(False, why)
    if ws_url:
        why = why_not_follow(current, ws_url)
        if why is not None:
            return RefusedMove(True, why)
    return None
