"""Sessions, token stores, PKCE, estates, redirects and small helpers."""

from __future__ import annotations

import base64
import hashlib
import os
import stat
from pathlib import Path

import pytest

from crowdypy.auth_state import AuthState
from crowdypy.datacenter_redirect import move_from_error, move_from_errors
from crowdypy.errors import CrowdyProtocolError
from crowdypy.estate import is_ip_literal, is_same_estate, may_follow, why_not_follow
from crowdypy.pkce import generate_pkce_pair, generate_state
from crowdypy.session import FileTokenStore, MemoryTokenStore, SessionStore
from crowdypy.utils import SequenceAllocator, bigint, generate_crowdy_uuid, validate_crowdy_uuid


def test_session_persists_notifies_and_restores() -> None:
    store = MemoryTokenStore()
    session = SessionStore(store)
    seen: list[str | None] = []
    unsubscribe = session.on_change(seen.append)
    session.set_token("a")
    session.set_token("a")
    session.clear()
    unsubscribe()
    session.set_token("b")
    assert seen == [None, "a", None]
    assert store.get() == "b"
    fresh = AuthState(store)
    assert fresh.restore() == "b"
    assert fresh.get_token() == "b"


def test_restore_does_not_write_back() -> None:
    class Recording(MemoryTokenStore):
        writes = 0

        def set(self, token: str) -> None:
            Recording.writes += 1
            super().set(token)

    store = Recording("x")
    SessionStore(store).restore()
    assert Recording.writes == 0


def test_file_token_store_is_atomic_and_private(tmp_path: Path) -> None:
    path = FileTokenStore.session_path(tmp_path, "https://ck.example.test")
    assert path.name == "crowdy-session-ck.example.test"
    assert FileTokenStore.app_path(tmp_path, 93718654971904).name == "crowdy-app-93718654971904"
    store = FileTokenStore(path)
    assert store.get() is None
    store.set("secret-token")
    assert store.get() == "secret-token"
    if os.name == "posix":
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert [p.name for p in tmp_path.iterdir()] == [path.name]
    store.clear()
    store.clear()
    assert store.get() is None


def test_session_path_ignores_scheme() -> None:
    a = FileTokenStore.session_path("/d", "https://ck.example.test")
    b = FileTokenStore.session_path("/d", "ck.example.test")
    assert a == b


def test_pkce_pair_is_s256() -> None:
    pair = generate_pkce_pair()
    assert pair.method == "S256"
    digest = hashlib.sha256(pair.verifier.encode()).digest()
    assert pair.challenge == base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
    assert len(pair.verifier) == 43
    assert generate_state() != generate_state()


@pytest.mark.parametrize(
    ("current", "candidate", "same"),
    [
        ("wss://ck.example.com/graphql", "wss://ck-va.example.com/realtime", True),
        ("https://ck-or.dev.example.com", "https://ck-va.dev.example.com", True),
        ("wss://ck.example.com", "wss://ck.example.com.evil.net", False),
        ("wss://ck.example.com", "wss://evil.example@ck.attacker.net", False),
        ("wss://localhost", "wss://otherhost", False),
        ("not a url", "wss://ck.example.com", False),
    ],
)
def test_estate(current: str, candidate: str, same: bool) -> None:
    assert is_same_estate(current, candidate) is same


PROD = "https://ck-va.prod.crowdedkingdoms.com/graphql"


@pytest.mark.parametrize(
    "candidate",
    [
        # A name that only ends like the estate's is another site: its last two labels are
        # "evil-crowdedkingdoms" and "com".
        "https://evil-crowdedkingdoms.com",
        "https://ck.evil-crowdedkingdoms.com/graphql",
        "https://crowdedkingdoms.com.evil.tld",
        "https://ck-va.prod.crowdedkingdoms.com.evil.tld/graphql",
        # Userinfo is not the host: this is evil.tld.
        "https://ck.crowdedkingdoms.com@evil.tld",
        "https://ck.crowdedkingdoms.com:443@evil.tld/graphql",
    ],
)
def test_a_name_that_only_looks_like_the_estate_is_refused(candidate: str) -> None:
    assert is_same_estate(PROD, candidate) is False
    assert may_follow(PROD, candidate) is False
    assert why_not_follow(PROD, candidate) is not None


def test_the_estate_is_the_last_two_labels() -> None:
    for candidate in (
        "https://ck.prod.crowdedkingdoms.com",
        "https://ck-va-4.prod.crowdedkingdoms.com/graphql",
        "wss://ck-va-4.prod.crowdedkingdoms.com/graphql",
        "https://crowdedkingdoms.com",
        "https://CK.PROD.CrowdedKingdoms.com.",  # case and one trailing dot are not the name
    ):
        assert is_same_estate(PROD, candidate), candidate
        assert may_follow(PROD, candidate), candidate
    # A single label is on nobody's estate but its own, and an empty label is no name.
    assert not is_same_estate("https://localhost", "https://otherhost")
    assert is_same_estate("http://localhost:3000", "http://localhost:3001")
    assert not is_same_estate("https://ck..com", "https://evil..com")
    assert not is_same_estate("https://ck.example.com.", "https://evil.com.")


@pytest.mark.parametrize(
    ("current", "candidate", "same"),
    [
        # Two different addresses whose last two octets match are two machines.
        ("https://1.2.3.4", "https://5.6.3.4", False),
        ("http://203.0.113.1:3000", "http://192.168.113.1:3000", False),
        ("https://1.2.3.4", "https://1.2.3.4", True),
        ("http://127.0.0.1:3000/graphql", "http://127.0.0.1:3001/graphql", True),
        ("https://[2001:db8::10]", "https://[2001:db8::10]:8443/graphql", True),
        ("https://[2001:db8::10]", "https://[2001:db8::11]", False),
        # A name and an address are never one estate, whichever way round.
        ("https://ck.3.4", "https://1.2.3.4", False),
        ("https://1.2.3.4", "https://ck.3.4", False),
        # An address in another notation is still an address.
        ("https://1.2.0x3.4", "https://5.6.0x3.4", False),
        ("https://3.4", "https://9.3.4", False),
    ],
)
def test_an_ip_address_is_one_estate_only_with_itself(
    current: str, candidate: str, same: bool
) -> None:
    assert is_same_estate(current, candidate) is same
    assert may_follow(current, candidate) is same
    assert is_ip_literal("[2001:db8::10]")
    assert is_ip_literal("203.0.113.1")
    assert not is_ip_literal("ck.example.com")


@pytest.mark.parametrize(
    ("current", "candidate", "why"),
    [
        # A client on https or wss is not moved to http or ws: its token would be in clear.
        ("https://ck.example.com", "http://ck-va.example.com", "not https or wss"),
        ("https://ck.example.com", "ws://ck-va.example.com", "not https or wss"),
        ("wss://ck.example.com", "http://ck.example.com", "not https or wss"),
        ("https://ck.example.com/graphql", "http://ck.example.com/graphql", "not https or wss"),
        ("https://1.2.3.4", "http://1.2.3.4", "not https or wss"),
        # Local development: http to http, and any client to https or wss.
        ("http://localhost:3000", "http://localhost:3001", None),
        ("http://ck.example.com", "http://ck-va.example.com", None),
        ("http://ck.example.com", "ws://ck-va.example.com/graphql", None),
        ("http://ck.example.com", "https://ck-va.example.com", None),
        ("https://ck.example.com", "wss://ck-va.example.com/graphql", None),
        ("wss://ck.example.com", "https://ck-va.example.com", None),
        # The other refusals.
        ("https://ck.example.com", "https://ck.attacker.net", "outside this client's estate"),
        ("https://1.2.3.4", "https://5.6.3.4", "an IP address is followed only to itself"),
        ("https://ck.example.com", "ftp://ck-va.example.com", "not an http or WebSocket"),
        ("https://ck.example.com", "javascript:alert(1)", "not an absolute URL"),
        ("https://ck.example.com", "ck-va.example.com", "not an absolute URL"),
        ("https://ck.example.com", "", "not an absolute URL"),
        ("https://ck.example.com", "https://ck-va.example.com:port", "not an absolute URL"),
        ("not a url", "https://ck.example.com", "the endpoint in use is not an absolute URL"),
        # Stricter than the estate needs, and never a server's honest answer.
        ("https://ck.example.com", "https://user@ck-va.example.com", "carries credentials"),
        ("https://ck.example.com", "https://u:p@ck-va.example.com", "carries credentials"),
        ("https://ck.example.com", "https://@ck-va.example.com", "carries credentials"),
        ("https://ck.example.com", "https://evil.net\\@ck.example.com", "not an absolute URL"),
        ("https://ck.example.com", "https://ck-va.example.com/a b", "not an absolute URL"),
        ("https://ck.example.com", "https://ck-va.example.com\n", "not an absolute URL"),
    ],
)
def test_why_not_follow_is_the_estate_the_ip_and_the_scheme(
    current: str, candidate: str, why: str | None
) -> None:
    said = why_not_follow(current, candidate)
    if why is None:
        assert said is None
        assert may_follow(current, candidate)
    else:
        assert said is not None
        assert why in said
        assert not may_follow(current, candidate)
        # The phrase names no URL: the caller's log line names the addresses.
        assert "example" not in said
        assert "://" not in said


def test_the_follow_rule_is_on_the_package_root() -> None:
    import crowdypy

    assert crowdypy.may_follow is may_follow
    assert crowdypy.why_not_follow is why_not_follow
    assert crowdypy.is_same_estate is is_same_estate


def test_redirect_needs_code_and_endpoint() -> None:
    assert move_from_error({"extensions": {"code": "WRONG_DATACENTER"}}) is None
    assert move_from_error({"extensions": {"code": "OTHER", "gameApiUrl": "https://x"}}) is None
    move = move_from_errors(
        [
            {"extensions": {}},
            {"extensions": {"code": "WRONG_DATACENTER", "gameApiUrl": " https://x "}},
        ]
    )
    assert move is not None
    assert move.game_api_url == "https://x"


def test_sequence_wraps_at_256() -> None:
    seq = SequenceAllocator(seed=255)
    assert [seq.next(), seq.next(), seq.next()] == [255, 0, 1]


def test_uuid_helpers() -> None:
    uuid = generate_crowdy_uuid()
    assert len(uuid) == 32
    validate_crowdy_uuid(uuid)
    with pytest.raises(CrowdyProtocolError):
        validate_crowdy_uuid("short")


def test_bigint() -> None:
    assert bigint(93718654971904) == "93718654971904"
    assert bigint(" -42 ") == "-42"
    with pytest.raises(CrowdyProtocolError):
        bigint("12a")
    with pytest.raises(TypeError):
        bigint(True)
