"""Realtime servers v0.52.0 on a fleet session (0.44.0): the refusal that names its player
(CLIENT_CAPABILITIES bit 4, GENERIC_ERROR in 3 or 11 bytes) and the notice that something
about a carried player changed (bit 5, FLEET_PLAYER_CHANGED, 61).

``tests/fixtures/fleet-v0.52-frames.json`` is CrowdyJS's fixture, byte for byte: the bytes of
the wire format for v0.52.0 and the frames a reader must drop. Every case in it is held here
twice: against the codec (``crowdypy.wire``), and through a session's own receive path, whose
handlers and counters say what was delivered, what was dropped and why.

The session is CrowdyCPP's, bound, so these tests hold the binding and the facade: what
reaches a Python handler, in which shape, and that nothing a handler does can stall or
corrupt the session.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from crowdypy import fleet as fleet_module
from crowdypy import wire
from crowdypy.errors import CrowdyProtocolError, CrowdyReplicationError
from crowdypy.fleet import (
    PLAYER_CHANGED,
    SEND_REFUSED,
    ActorNotPresent,
    AsyncFleetSession,
    FleetCarryOutcome,
    FleetPlayerChange,
    FleetPlayerChanged,
    FleetPlayerChangedWhat,
    FleetPlayerToken,
    FleetSendRefused,
    FleetSession,
)
from crowdypy.replication import ConnState, Notification
from crowdypy.wire import ClientCapability, ErrorCode, MessageType

from .test_fleet_session import (
    ACTOR,
    FLEET_TOKEN,
    OTHER,
    PLAYER_ID,
    PLAYER_TOKEN,
    QUIET,
    USER_ID,
    FakeServer,
    Seen,
    carry_as,
    carry_result,
    le64,
    open_connected,
    own,
    poll_until,
    read_capabilities,
    settle,
    token_for,
)

FIXTURE_PATH = Path(__file__).resolve().parents[1] / "fixtures" / "fleet-v0.52-frames.json"
FIXTURE_SHA256 = "2524bebc103a1840587b29f39a5e15a11d4839bea3e5648b3c76d77ff6c56ac9"
FIXTURE: dict[str, Any] = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
INPUTS: dict[str, Any] = FIXTURE["inputs"]
F_TOKEN: str = INPUTS["fleetToken"]
F_FLEET_ID = int(INPUTS["fleetGameTokenId"])
F_APP_ID = int(INPUTS["appId"])
F_PLAYER = int(INPUTS["playerGameTokenId"])
F_USER = 4242

BOTH = ClientCapability.FLEET_NAMED_REFUSAL | ClientCapability.FLEET_PLAYER_NOTICES
UNAUTHORIZED = ErrorCode.UNAUTHORIZED


@pytest.fixture
def server() -> Iterator[FakeServer]:
    fake = FakeServer()
    yield fake
    fake.close()


def signed(members: list[bytes], key: str = FLEET_TOKEN) -> bytes:
    """MESSAGE_BUNDLE_SIGNED (30) over ``members``, signed with ``key``."""
    body = bytes([MessageType.MESSAGE_BUNDLE_SIGNED]) + b"".join(
        len(member).to_bytes(2, "little") + member for member in members
    )
    return body + wire.spatial_hmac(key, body)


def refusal(sequence: int, code: int, player: int | None = None) -> bytes:
    """A refusal: three bytes, or with ``player`` the 11-byte form that names it (0: the
    session's own message)."""
    frame = bytes([MessageType.GENERIC_ERROR, sequence, code])
    return frame if player is None else frame + le64(player)


def notice(player: int, what: int) -> bytes:
    return bytes([MessageType.FLEET_PLAYER_CHANGED]) + le64(player) + bytes([what])


def ident(value: Any) -> int | None:
    """An id as the fixture writes it: a decimal string, or null."""
    return None if value is None else int(value)


# ---------------------------------------------------------------- the fixture, the codec


def test_the_fixture_is_the_shared_one() -> None:
    assert hashlib.sha256(FIXTURE_PATH.read_bytes()).hexdigest() == FIXTURE_SHA256
    assert (len(F_TOKEN), F_FLEET_ID, F_APP_ID) == (64, 7001, 77)
    assert int(INPUTS["playerGameTokenIdHex"], 16) == F_PLAYER
    counts = {key: len(FIXTURE[key]) for key in FIXTURE if isinstance(FIXTURE[key], list)}
    assert counts == {"capabilities": 2, "refusals": 6, "playerChanged": 3, "rejected": 16}


def test_the_numbers_are_the_wires() -> None:
    assert MessageType.FLEET_PLAYER_CHANGED == 61
    assert (ClientCapability.FLEET_NAMED_REFUSAL, ClientCapability.FLEET_PLAYER_NOTICES) == (16, 32)
    assert [(flag.name, flag.value) for flag in FleetPlayerChange] == [
        ("GROUPS", 1),
        ("CONTACTS", 2),
        ("COMM", 4),
        ("APP_STATE", 8),
    ]
    assert wire.FLEET_REFUSAL_BYTES == 3
    assert wire.FLEET_NAMED_REFUSAL_BYTES == 11
    assert wire.FLEET_PLAYER_CHANGED_BYTES == 10
    assert fleet_module.PLAYER_CHANGED == 61
    assert fleet_module.FleetPlayerChange is wire.FleetPlayerChange
    for name in (
        "FLEET_NAMED_REFUSAL_BYTES",
        "FLEET_PLAYER_CHANGED_BYTES",
        "FLEET_REFUSAL_BYTES",
        "FleetPlayerChange",
        "FleetPlayerChangedFrame",
        "FleetRefusalFrame",
        "parse_fleet_player_changed",
        "parse_fleet_refusal",
    ):
        assert name in wire.__all__, name


@pytest.mark.parametrize("case", FIXTURE["capabilities"], ids=lambda case: case["name"])
def test_the_capabilities_are_the_fixtures_bytes(case: dict[str, Any]) -> None:
    expected = bytes.fromhex(case["hex"])
    assert len(expected) == case["bytes"]
    encoded = wire.encode_long_spatial(
        F_TOKEN,
        MessageType.CLIENT_CAPABILITIES,
        F_APP_ID,
        (0, 0, 0),
        bytes.fromhex(case["uuidHex"]),
        case["flags"].to_bytes(4, "little"),
        distance=0,
        decay=0,
        game_token_id=F_FLEET_ID,
        sequence=case["sequence"],
    )
    assert encoded == expected
    assert wire.verify_long_spatial(F_TOKEN, expected)
    message = wire.parse_long_spatial(expected)
    assert (message.type, message.app_id, message.epoch_or_token_id, message.sequence) == (
        MessageType.CLIENT_CAPABILITIES,
        F_APP_ID,
        F_FLEET_ID,
        case["sequence"],
    )
    flags = ClientCapability(int.from_bytes(message.payload, "little"))
    assert flags & BOTH == BOTH


@pytest.mark.parametrize("case", FIXTURE["refusals"], ids=lambda case: case["name"])
def test_a_refusal_is_three_or_eleven_bytes(case: dict[str, Any]) -> None:
    datagram = bytes.fromhex(case["hex"])
    expect = case["expect"]
    assert len(datagram) == case["bytes"]
    if case["envelope"] == "signedBundle":
        assert wire.verify_signed_bundle(F_TOKEN, datagram)
        (frame,) = wire.split_datagram(datagram)
    else:
        assert case["envelope"] == "alone"
        frame = datagram
    assert len(frame) in (wire.FLEET_REFUSAL_BYTES, wire.FLEET_NAMED_REFUSAL_BYTES)
    parsed = wire.parse_fleet_refusal(frame)
    assert parsed == wire.FleetRefusalFrame(
        expect["sequence"],
        expect["errorCode"],
        expect["named"],
        ident(expect["playerGameTokenId"]),
    )
    assert ErrorCode(parsed.code).name == expect["errorName"]
    # The older reader still reads the first three bytes of either form.
    assert wire.parse_generic_error(frame) == (expect["sequence"], expect["errorCode"])
    # Verified is the bundle's word: a refusal has no HMAC of its own.
    assert expect["verified"] == (case["envelope"] == "signedBundle")


@pytest.mark.parametrize("case", FIXTURE["playerChanged"], ids=lambda case: case["name"])
def test_a_notice_is_ten_bytes_in_releaseds_envelope(case: dict[str, Any]) -> None:
    datagram = bytes.fromhex(case["hex"])
    expect = case["expect"]
    assert len(datagram) == case["bytes"]
    if case["envelope"] == "signedBundle":
        assert wire.verify_signed_bundle(F_TOKEN, datagram)
        (frame,) = wire.split_datagram(datagram)
    elif case["envelope"] == "ownHmac":
        frame = wire.verify_fleet_frame(F_TOKEN, datagram)
        with pytest.raises(CrowdyProtocolError):
            wire.verify_fleet_frame(FLEET_TOKEN, datagram)  # another session's token
    else:
        assert case["envelope"] == "frame"
        frame = datagram
    parsed = wire.parse_fleet_player_changed(frame)
    assert parsed == (int(expect["playerGameTokenId"]), expect["what"])
    what = FleetPlayerChangedWhat.of(parsed.what)
    assert (what.groups, what.contacts, what.comm, what.app_state, what.raw) == (
        expect["groups"],
        expect["contacts"],
        expect["comm"],
        expect["appState"],
        expect["what"],
    )


@pytest.mark.parametrize("case", FIXTURE["rejected"], ids=lambda case: case["name"])
def test_the_codec_refuses_what_a_reader_must_drop(case: dict[str, Any]) -> None:
    datagram = bytes.fromhex(case["hex"])
    expect = case["expect"]
    assert len(datagram) == case["bytes"]
    assert expect["messages"] == 0
    assert (expect["hmacFailures"], expect["malformed"]) in ((1, 0), (0, 1))
    kind = datagram[0]
    if kind == MessageType.MESSAGE_BUNDLE_SIGNED:
        held = wire.verify_signed_bundle(F_TOKEN, datagram)
        assert held == (expect["hmacFailures"] == 0)
        if not held:
            return
        (member,) = wire.split_datagram(datagram)
    elif kind == MessageType.FLEET_PLAYER_CHANGED:
        if expect["hmacFailures"]:
            with pytest.raises(CrowdyProtocolError):
                wire.verify_fleet_frame(F_TOKEN, datagram)
            return
        member = wire.verify_fleet_frame(F_TOKEN, datagram)
    else:
        member = datagram
    parse = (
        wire.parse_fleet_refusal
        if member[0] == MessageType.GENERIC_ERROR
        else wire.parse_fleet_player_changed
    )
    with pytest.raises(CrowdyProtocolError):
        parse(member)


def test_the_codec_keeps_unknown_bits_and_refuses_other_frames() -> None:
    parsed = wire.parse_fleet_player_changed(notice(5, 0x96))
    assert parsed == (5, 0x96)
    what = FleetPlayerChangedWhat.of(parsed.what)
    assert (what.groups, what.contacts, what.comm, what.app_state) == (False, True, True, False)
    assert what.raw == 0x96
    assert what.flags == FleetPlayerChange.CONTACTS | FleetPlayerChange.COMM | 0x90
    assert int(what.flags) == 0x96
    # A negative id is an id: the wire carries an i64.
    assert wire.parse_fleet_refusal(refusal(1, 7, -2)).player_game_token_id == -2
    for other in (b"", b"\x03", bytes([52]) + le64(5) + b"\x03", refusal(1, 7)[:2]):
        with pytest.raises(CrowdyProtocolError):
            wire.parse_fleet_player_changed(other)
    for other in (b"", bytes([61, 9, 7]), bytes([4, 9, 7]) + le64(5)):
        with pytest.raises(CrowdyProtocolError):
            wire.parse_fleet_refusal(other)


# ---------------------------------------------------------------- the fixture, a session


def fixture_session(server: FakeServer, seen: Seen, **options: Any) -> FleetSession:
    """A connected session with the fixture's token, id and app."""
    answer = server.answer(token=F_TOKEN, gameTokenId=str(F_FLEET_ID), appId=str(F_APP_ID))
    fleet = FleetSession(answer, handlers=seen.handlers(), **{**QUIET, **options})
    fleet.connect()
    message = wire.parse_long_spatial(server.recv())
    assert (message.type, message.epoch_or_token_id) == (
        MessageType.CLIENT_CAPABILITIES,
        F_FLEET_ID,
    )
    poll_until(fleet, lambda: fleet.state == ConnState.CONNECTED)
    return fleet


def carry_fixture_player(fleet: FleetSession, server: FakeServer) -> None:
    fleet.carry_nowait(FleetPlayerToken(token_for(F_PLAYER), F_PLAYER))
    server.recv()
    server.send(own(carry_result(F_PLAYER, F_USER, 0), F_TOKEN))
    poll_until(fleet, lambda: fleet.carries(F_PLAYER))


@pytest.mark.parametrize("carried", [True, False], ids=["player carried", "player not held"])
def test_the_fixtures_refusals_through_a_session(server: FakeServer, carried: bool) -> None:
    seen = Seen()
    fleet = fixture_session(server, seen)
    try:
        if carried:
            carry_fixture_player(fleet, server)
        reported = 0
        own_refused = 0
        named_received = 0
        for index, case in enumerate(FIXTURE["refusals"], start=1):
            expect = case["expect"]
            server.send(bytes.fromhex(case["hex"]))
            poll_until(fleet, lambda index=index: len(seen.of("generic_error")) == index)
            settle(fleet, 0.05)
            (error, verified) = seen.of("generic_error")[-1]
            player = ident(expect["playerGameTokenId"])
            assert (error.sequence, error.error_code, verified) == (
                expect["sequence"],
                expect["errorCode"],
                expect["verified"],
            ), case["name"]
            named_received += 1 if expect["named"] else 0
            # The id of a refusal is read only when the frame verified: an unverified
            # 11-byte refusal is handled exactly as the three bytes it starts with.
            read = expect["named"] and expect["verified"]
            assert error.named is read, case["name"]
            assert error.player_game_token_id == (player if read else None), case["name"]
            assert error.names_player is (read and player is not None), case["name"]
            assert error.sessions_own is (read and player is None), case["name"]
            if read and player is not None:
                reported += 1
                (refused,) = seen.of("send_refused")[-1]
                # Nothing was sent under that number, so the session cannot say what kind
                # of message it was; it still says whose.
                assert refused == FleetSendRefused(
                    F_PLAYER,
                    F_USER if carried else None,
                    expect["sequence"],
                    UNAUTHORIZED,
                    named=True,
                    carried=carried,
                    heartbeat=False,
                    message_type=None,
                ), case["name"]
                assert refused.unauthorized
                assert not refused.actor_update
                assert not refused.player_token_expired
            elif read:
                own_refused += 1
            assert len(seen.of("send_refused")) == reported, case["name"]
        stats = fleet.stats()
        assert stats["named_refusals_received"] == named_received == 4
        assert stats["send_refusals_named"] == reported == 1
        assert stats["send_refusals_not_carried"] == (0 if carried else 1)
        assert stats["own_sends_refused"] == own_refused == 1
        assert (stats["malformed"], stats["hmac_failures"]) == (0, 0)
        # No refusal changes a carry or the session.
        assert fleet.carries(F_PLAYER) is carried
        assert not fleet.refresh_due()
        assert seen.of("not_present") == []
        assert seen.of("released") == []
    finally:
        fleet.close()


@pytest.mark.parametrize("carried", [True, False], ids=["player carried", "player not held"])
def test_the_fixtures_notices_through_a_session(server: FakeServer, carried: bool) -> None:
    seen = Seen()
    fleet = fixture_session(server, seen)
    try:
        if carried:
            carry_fixture_player(fleet, server)
        delivered = 0
        verified_notices = 0
        failures = 0
        for case in FIXTURE["playerChanged"]:
            expect = case["expect"]
            server.send(bytes.fromhex(case["hex"]))
            if case["envelope"] == "frame":
                # Alone in its datagram the frame has no HMAC: dropped, and counted.
                failures += 1
                poll_until(
                    fleet, lambda failures=failures: fleet.stats()["hmac_failures"] == failures
                )
            else:
                verified_notices += 1
                poll_until(
                    fleet,
                    lambda count=verified_notices: (
                        fleet.stats()["player_notices_received"] == count
                    ),
                )
                delivered += 1 if carried else 0
            settle(fleet, 0.05)
            assert len(seen.of("player_changed")) == delivered, case["name"]
            if carried and case["envelope"] != "frame":
                (change,) = seen.of("player_changed")[-1]
                assert change == FleetPlayerChanged(
                    int(expect["playerGameTokenId"]),
                    F_USER,
                    FleetPlayerChangedWhat(
                        expect["groups"],
                        expect["contacts"],
                        expect["comm"],
                        expect["appState"],
                        expect["what"],
                    ),
                )
        stats = fleet.stats()
        assert stats["player_notices_received"] == 2
        # A notice for a player the table does not hold is counted and not delivered.
        assert stats["player_notices_ignored"] == (0 if carried else 2)
        assert (stats["malformed"], stats["hmac_failures"]) == (0, 1)
        # A notice is not a release and changes nothing.
        assert fleet.carries(F_PLAYER) is carried
        assert seen.of("released") == []
        assert seen.of("carry_result") == ([] if not carried else seen.of("carry_result"))
    finally:
        fleet.close()


def test_the_session_drops_what_the_fixture_says_to_drop(server: FakeServer) -> None:
    seen = Seen()
    fleet = fixture_session(server, seen)
    try:
        carry_fixture_player(fleet, server)
        before_calls = len(seen.calls)
        malformed = 0
        failures = 0
        for case in FIXTURE["rejected"]:
            expect = case["expect"]
            server.send(bytes.fromhex(case["hex"]))
            malformed += expect["malformed"]
            failures += expect["hmacFailures"]

            def counted(malformed: int = malformed, failures: int = failures) -> bool:
                stats = fleet.stats()
                return (stats["malformed"], stats["hmac_failures"]) == (malformed, failures)

            poll_until(fleet, counted)
            settle(fleet, 0.03)
            assert counted(), case["name"]
            # Nothing reached a handler: not as an error, a refusal or a notice.
            assert len(seen.calls) == before_calls, (case["name"], seen.calls[before_calls:])
        assert (malformed, failures) == (11, 5)
        stats = fleet.stats()
        assert stats["player_notices_received"] == 0
        assert stats["send_refusals_named"] == 0
        assert stats["own_sends_refused"] == 0
        assert fleet.carries(F_PLAYER)
    finally:
        fleet.close()


# ---------------------------------------------------------------- the two requests


def test_the_session_asks_for_both_unless_switched_off(server: FakeServer) -> None:
    fleet = FleetSession(server.answer(), **QUIET)
    fleet.connect()
    try:
        flags, _ = read_capabilities(server.recv())
        assert flags & BOTH == BOTH
        assert (fleet.named_refusals, fleet.player_notices) == (True, True)
        poll_until(fleet, lambda: fleet.state == ConnState.CONNECTED)

        # A runtime setter for each: advertised at once, and only when it changed.
        fleet.set_named_refusals(False)
        flags, _ = read_capabilities(server.recv())
        assert flags & BOTH == ClientCapability.FLEET_PLAYER_NOTICES
        assert (fleet.named_refusals, fleet.player_notices) == (False, True)
        fleet.set_named_refusals(False)
        server.expect_nothing()
        fleet.set_player_notices(False)
        flags, _ = read_capabilities(server.recv())
        assert flags & BOTH == 0
        # With both off the session advertises what 0.43.0 advertised.
        assert flags == ClientCapability.BUNDLE_SIGNED | ClientCapability.BOUND_CONTROL
        fleet.set_player_notices(True)
        fleet.set_named_refusals(True)
        server.recv()
        flags, _ = read_capabilities(server.recv())
        assert flags & BOTH == BOTH
    finally:
        fleet.close()


def test_a_config_switch_for_each(server: FakeServer) -> None:
    for named, notices in ((False, False), (True, False), (False, True)):
        fleet = FleetSession(server.answer(), named_refusals=named, player_notices=notices, **QUIET)
        fleet.connect()
        try:
            flags, _ = read_capabilities(server.recv())
            assert bool(flags & ClientCapability.FLEET_NAMED_REFUSAL) is named
            assert bool(flags & ClientCapability.FLEET_PLAYER_NOTICES) is notices
            assert (fleet.named_refusals, fleet.player_notices) == (named, notices)
        finally:
            fleet.close()
    # A misspelt option is refused, and the refusal shows no token.
    with pytest.raises(CrowdyReplicationError) as refused:
        AsyncFleetSession(server.answer(), named_refusal=False, **QUIET)
    assert FLEET_TOKEN not in str(refused.value)


def test_with_both_switched_off_the_session_behaves_as_0_43_0(server: FakeServer) -> None:
    # The session reads both forms whatever it asked for; a server sends a session that
    # did not ask three bytes and no notice, which is what this one is sent.
    seen = Seen()
    fleet = open_connected(server, seen, named_refusals=False, player_notices=False)
    try:
        carry_as(fleet, server)
        sequence = fleet.send_actor_update(PLAYER_ID, (0, 0, 0), ACTOR, b"x")
        server.recv()
        server.send(signed([refusal(sequence, UNAUTHORIZED)]))
        poll_until(fleet, lambda: len(seen.of("send_refused")) == 1)
        (error, verified) = seen.of("generic_error")[0]
        assert (verified, error.named, error.player_game_token_id) == (True, False, None)
        assert not error.names_player
        assert not error.sessions_own
        (refused,) = seen.of("send_refused")[0]
        assert (refused.named, refused.carried, refused.player_game_token_id) == (
            False,
            True,
            PLAYER_ID,
        )
        stats = fleet.stats()
        assert stats["named_refusals_received"] == 0
        assert stats["player_notices_received"] == 0
        assert seen.of("player_changed") == []
    finally:
        fleet.close()


# ---------------------------------------------------------------- a refusal names its player


def test_a_refusal_names_its_player_whatever_the_send_rate(server: FakeServer) -> None:
    seen = Seen()
    fleet = open_connected(server, seen)
    second, third = PLAYER_ID + 1, PLAYER_ID + 2
    try:
        carry_as(fleet, server)
        carry_as(fleet, server, second, USER_ID + 1, token_for(second))
        carry_as(fleet, server, third, USER_ID + 2, token_for(third))
        # A busy session: every sequence number is used by all three players inside the
        # time a refusal can still arrive, so no number can only be one player's.
        players = (PLAYER_ID, second, third)
        used: dict[int, set[int]] = {}
        for index in range(256 * 3):
            player = players[(index + index // 256) % 3]
            sequence = fleet.send_actor_update(player, (0, 0, 0), ACTOR, b"x")
            used.setdefault(sequence, set()).add(player)
        fleet.flush_sends()
        assert all(len(who) == 3 for who in used.values())
        sequence = 77

        # Three bytes: the session cannot tell whose send it was, and reports none.
        server.send(signed([refusal(sequence, UNAUTHORIZED)]))
        poll_until(fleet, lambda: len(seen.of("generic_error")) == 1)
        settle(fleet, 0.05)
        assert seen.of("send_refused") == []

        # Eleven bytes: it is told.
        server.send(signed([refusal(sequence, UNAUTHORIZED, second)]))
        poll_until(fleet, lambda: len(seen.of("send_refused")) == 1)
        (error, verified) = seen.of("generic_error")[1]
        assert (verified, error.named, error.player_game_token_id) == (True, True, second)
        assert error.names_player
        assert not error.sessions_own
        (refused,) = seen.of("send_refused")[0]
        assert refused == FleetSendRefused(
            second,
            USER_ID + 1,
            sequence,
            UNAUTHORIZED,
            named=True,
            carried=True,
            heartbeat=False,
            message_type=MessageType.ACTOR_UPDATE_REQUEST,
        )
        assert refused.unauthorized
        assert refused.actor_update
        # The handlers are called in order: the error frame first, then whose it was.
        names = [name for name, _ in seen.calls if name in ("generic_error", "send_refused")]
        assert names == ["generic_error", "generic_error", "send_refused"]

        # Every code is reported, and a code this build does not know is a number.
        server.send(signed([refusal(sequence, ErrorCode.TOKEN_EXPIRED, third)]))
        server.send(signed([refusal(sequence, 201, PLAYER_ID)]))
        poll_until(fleet, lambda: len(seen.of("send_refused")) == 3)
        expired, unknown = (args[0] for args in seen.of("send_refused")[1:])
        assert (expired.player_game_token_id, expired.player_token_expired) == (third, True)
        assert (unknown.player_game_token_id, unknown.code) == (PLAYER_ID, 201)

        # A player the table no longer holds: reported, with what the table held.
        fleet.release(third)
        server.send(signed([refusal(sequence, UNAUTHORIZED, third)]))
        poll_until(fleet, lambda: len(seen.of("send_refused")) == 4)
        (gone,) = seen.of("send_refused")[3]
        assert (gone.player_game_token_id, gone.user_id, gone.carried, gone.named) == (
            third,
            None,
            False,
            True,
        )
        # A player the session never heard of is reported the same way: the id is what the
        # session itself wrote in the refused message, and the realtime server signed it.
        server.send(signed([refusal(sequence, UNAUTHORIZED, 999_999)]))
        poll_until(fleet, lambda: len(seen.of("send_refused")) == 5)
        (stranger,) = seen.of("send_refused")[4]
        assert (stranger.player_game_token_id, stranger.user_id, stranger.carried) == (
            999_999,
            None,
            False,
        )
        assert stranger.message_type is None

        # The session's own message: no player, and send_refused is not called.
        server.send(signed([refusal(sequence, ErrorCode.INVALID_REQUEST, 0)]))
        poll_until(fleet, lambda: len(seen.of("generic_error")) == 7)
        (error, verified) = seen.of("generic_error")[6]
        assert (error.named, error.sessions_own, error.names_player) == (True, True, False)
        assert error.player_game_token_id is None
        assert len(seen.of("send_refused")) == 5

        stats = fleet.stats()
        assert stats["named_refusals_received"] == 6
        assert stats["send_refusals_named"] == 5
        assert stats["send_refusals_not_carried"] == 2
        assert stats["own_sends_refused"] == 1
        assert stats["send_records_dropped"] == 0
        # No refusal changed a carry.
        assert fleet.carries(PLAYER_ID)
        assert fleet.carries(second)
        assert not fleet.refresh_due()
    finally:
        fleet.close()


def test_an_unverified_refusal_names_nobody(server: FakeServer) -> None:
    # Anyone who can send a datagram to the session's socket can write any id into 11
    # bytes. The same unverified traffic, in three bytes and in eleven with misleading ids,
    # reaches the handlers the same way and moves the same counters, the form's own apart.
    def run(named: bool) -> tuple[list[tuple[Any, ...]], dict[str, Any]]:
        fake = FakeServer()
        seen = Seen()
        fleet = open_connected(fake, seen)
        try:
            carry_as(fleet, fake)
            update = fleet.send_actor_update(PLAYER_ID, (0, 0, 0), ACTOR, b"x")
            fake.recv()
            beat = fleet.send_heartbeat(PLAYER_ID, (1, 2, 3), ACTOR)
            fake.recv()
            forged = [
                (update, UNAUTHORIZED, PLAYER_ID),
                (update, ErrorCode.TOKEN_EXPIRED, PLAYER_ID + 5),
                (beat, UNAUTHORIZED, PLAYER_ID),
                (update, ErrorCode.INVALID_REQUEST, 0),
            ]
            for sequence, code, player in forged:
                fake.send(refusal(sequence, code, player if named else None))
            poll_until(fleet, lambda: len(seen.of("generic_error")) == len(forged))
            settle(fleet, 0.05)
            calls = [
                (
                    name,
                    *(
                        (a.sequence, a.error_code, a.keepalive, a.named, a.player_game_token_id)
                        if name == "generic_error" and index == 0
                        else a
                        for index, a in enumerate(args)
                    ),
                )
                for name, args in seen.calls
                if name not in ("status", "carry_result")
            ]
            assert fleet.carries(PLAYER_ID)
            assert fleet.not_present(PLAYER_ID, ACTOR) is None
            return calls, fleet.stats()
        finally:
            fleet.close()
            fake.close()

    three, three_stats = run(False)
    eleven, eleven_stats = run(True)
    assert eleven == three
    assert [call[0] for call in three] == ["generic_error"] * 4
    assert all(call[1][3:] == (False, None) and call[2] is False for call in three)
    own_counters = (
        "send_refusals_named",
        "send_refusals_not_carried",
        "own_sends_refused",
        "not_present_reports",
        "keepalives_refused",
        "malformed",
        "hmac_failures",
    )
    for name in own_counters:
        assert eleven_stats[name] == three_stats[name], name
    assert three_stats["send_refusals_named"] == 0
    assert three_stats["own_sends_refused"] == 0
    # The form's own counter says the 11-byte form arrived, verified or not.
    assert (three_stats["named_refusals_received"], eleven_stats["named_refusals_received"]) == (
        0,
        4,
    )


def test_a_refused_heartbeat_is_reported_by_name(server: FakeServer) -> None:
    seen = Seen()
    fleet = open_connected(server, seen)
    second = PLAYER_ID + 1
    try:
        carry_as(fleet, server)
        carry_as(fleet, server, second, USER_ID + 1, token_for(second))
        # Both players' heartbeats share every sequence number: a three-byte refusal could
        # not say whose it was.
        beats: dict[int, int] = {}
        for index in range(512):
            player = (PLAYER_ID, second)[(index + index // 256) % 2]
            where = (1, 2, 3) if player == PLAYER_ID else (4, 5, 6)
            sequence = fleet.send_heartbeat(player, where, ACTOR if player == PLAYER_ID else OTHER)
            beats[sequence] = beats.get(sequence, 0) + 1
        fleet.flush_sends()
        assert set(beats.values()) == {2}
        sequence = 40
        server.send(signed([refusal(sequence, UNAUTHORIZED)]))
        poll_until(fleet, lambda: len(seen.of("generic_error")) == 1)
        settle(fleet, 0.05)
        assert seen.of("not_present") == []

        server.send(signed([refusal(sequence, UNAUTHORIZED, second)]))
        poll_until(fleet, lambda: len(seen.of("not_present")) == 1)
        (report,) = seen.of("not_present")[0]
        assert report == ActorNotPresent(OTHER, (4, 5, 6), sequence, True, second)
        assert fleet.not_present(second, OTHER) == report
        assert fleet.not_present(PLAYER_ID, ACTOR) is None
        (error, verified) = seen.of("generic_error")[1]
        assert (verified, error.keepalive, error.named, error.player_game_token_id) == (
            True,
            True,
            True,
            second,
        )
        # Once for each player, actor and place; and a heartbeat's UNAUTHORIZED for a
        # player the session holds does not also reach send_refused.
        server.send(signed([refusal(sequence + 1, UNAUTHORIZED, second)]))
        poll_until(fleet, lambda: len(seen.of("generic_error")) == 3)
        settle(fleet, 0.05)
        assert len(seen.of("not_present")) == 1
        assert seen.of("send_refused") == []
        stats = fleet.stats()
        assert stats["not_present_reports"] == 1
        assert stats["send_refusals_named"] == 0
        assert fleet.carries(second)
    finally:
        fleet.close()


# ---------------------------------------------------------------- the notice


def test_a_notice_says_which_player_and_what_changed(server: FakeServer) -> None:
    seen = Seen()
    fleet = open_connected(server, seen)
    try:
        carry_as(fleet, server)
        # With its own HMAC, as a session that did not ask for signed bundles is sent it.
        server.send(own(notice(PLAYER_ID, 6)))
        poll_until(fleet, lambda: len(seen.of("player_changed")) == 1)
        (change,) = seen.of("player_changed")[0]
        assert change == FleetPlayerChanged(
            PLAYER_ID, USER_ID, FleetPlayerChangedWhat(False, True, True, False, 6)
        )
        assert change.what.flags == FleetPlayerChange.CONTACTS | FleetPlayerChange.COMM

        # In a signed bundle, beside other members; bits this build does not know are kept.
        server.send(signed([notice(PLAYER_ID, 0x19), refusal(3, UNAUTHORIZED, 0)]))
        poll_until(fleet, lambda: len(seen.of("player_changed")) == 2)
        (change,) = seen.of("player_changed")[1]
        assert (change.what.groups, change.what.app_state, change.what.raw) == (True, True, 0x19)
        assert (change.what.contacts, change.what.comm) == (False, False)

        # A player the table does not hold: counted, and not delivered.
        server.send(own(notice(PLAYER_ID + 9, 1)))
        poll_until(fleet, lambda: fleet.stats()["player_notices_ignored"] == 1)
        # Another session's token, and a frame with no signature: dropped.
        server.send(own(notice(PLAYER_ID, 1), "x" * 64))
        server.send(notice(PLAYER_ID, 1))
        poll_until(fleet, lambda: fleet.stats()["hmac_failures"] == 2)
        settle(fleet, 0.05)
        assert len(seen.of("player_changed")) == 2
        stats = fleet.stats()
        assert (stats["player_notices_received"], stats["player_notices_ignored"]) == (3, 1)

        # A notice is a row of the batch too, for a server that reads columns.
        server.send(own(notice(PLAYER_ID, 8)))
        deadline = time.monotonic() + 3.0
        rows: list[Any] = []
        while not rows and time.monotonic() < deadline:
            fleet.wait(0.02)
            rows = [event for event, _ in fleet.poll() if event.type == PLAYER_CHANGED]
        (row,) = rows
        assert row.extras == (PLAYER_ID, USER_ID, 8, 0)
        assert row.message_type == MessageType.FLEET_PLAYER_CHANGED

        # A notice changes no carry, and after a release there is nobody to tell.
        assert fleet.carries(PLAYER_ID)
        fleet.release(PLAYER_ID)
        server.send(own(notice(PLAYER_ID, 2)))
        poll_until(fleet, lambda: fleet.stats()["player_notices_ignored"] == 2)
        assert len(seen.of("player_changed")) == 3
    finally:
        fleet.close()


def test_a_refreshed_players_notice_names_the_id_held_now(server: FakeServer) -> None:
    seen = Seen()
    fleet = open_connected(server, seen)
    newer = PLAYER_ID + 1000
    try:
        carry_as(fleet, server)
        fleet.carry_nowait(FleetPlayerToken(token_for(newer), newer, replaces=PLAYER_ID))
        server.recv()
        server.send(own(carry_result(newer, USER_ID, 0)))
        poll_until(fleet, lambda: fleet.carries(newer) and len(seen.of("carry_result")) == 2)
        server.send(own(notice(newer, 4)))
        poll_until(fleet, lambda: len(seen.of("player_changed")) == 1)
        (change,) = seen.of("player_changed")[0]
        assert (change.player_game_token_id, change.user_id) == (newer, USER_ID)
        assert (change.what.comm, change.what.raw) == (True, 4)
    finally:
        fleet.close()


# ---------------------------------------------------------------- bounds


def test_the_send_records_are_bounded(server: FakeServer) -> None:
    # The session keeps a record of each send for 3 seconds, to match a named refusal to
    # it, and never more for one sequence number than a session whose players all send at
    # the platform's message budget can reach. A one-player session sending far past it
    # fills every number to that bound and no further: 14 records a number, which is the
    # budget's 2,500 messages in 3 seconds over the 256 numbers, and 4 for the session's own.
    seen = Seen()
    fleet = FleetSession(server.answer(maxPlayers=1), handlers=seen.handlers(), **QUIET)
    fleet.connect()
    try:
        read_capabilities(server.recv())
        poll_until(fleet, lambda: fleet.state == ConnState.CONNECTED)
        carry_as(fleet, server)
        first = fleet.send_actor_update(PLAYER_ID, (0, 0, 0), ACTOR, b"x")
        rounds = 40
        for _ in range(256 * rounds - 1):
            last = fleet.send_actor_update(PLAYER_ID, (0, 0, 0), ACTOR, b"x")
        fleet.flush_sends()
        assert last == (first - 1) % 256
        dropped = fleet.stats()["send_records_dropped"]
        # Each of the 256 numbers keeps 14 records; the two the session's own first
        # messages used had one more to drop.
        assert 256 * (rounds - 14) <= dropped <= 256 * (rounds - 14) + 4
        # A refusal of a send still names its player, and the newest is still matched.
        server.send(signed([refusal(last, UNAUTHORIZED, PLAYER_ID)]))
        poll_until(fleet, lambda: len(seen.of("send_refused")) == 1)
        (refused,) = seen.of("send_refused")[0]
        assert (refused.named, refused.carried, refused.actor_update) == (True, True, True)
        # More sends drop more records and keep the same number.
        for _ in range(256):
            fleet.send_actor_update(PLAYER_ID, (0, 0, 0), ACTOR, b"x")
        assert fleet.stats()["send_records_dropped"] == dropped + 256
    finally:
        fleet.close()


def test_a_flood_for_players_the_table_does_not_hold_grows_nothing(server: FakeServer) -> None:
    seen = Seen()
    fleet = open_connected(server, seen)
    try:
        carry_as(fleet, server)
        before = {
            name: len(value) for name, value in vars(fleet).items() if hasattr(value, "__len__")
        }
        flood = 4_000
        for start in range(0, flood, 20):
            server.send(
                signed(
                    [refusal(start % 256, UNAUTHORIZED, 10_000_000 + start + i) for i in range(20)]
                )
            )
            server.send(signed([notice(20_000_000 + start + i, 1 + i % 15) for i in range(20)]))
            if start % 400 == 0:
                fleet.wait(0.01)
                fleet.poll()

        def drained() -> bool:
            stats = fleet.stats()
            got = stats["player_notices_received"] + stats["ring_dropped"]
            return stats["player_notices_ignored"] == stats["player_notices_received"] and got > 0

        poll_until(fleet, drained)
        settle(fleet, 0.2)
        stats = fleet.stats()
        # Every notice that arrived was for a stranger: counted, none delivered.
        assert stats["player_notices_ignored"] == stats["player_notices_received"]
        assert seen.of("player_changed") == []
        # Every refusal that arrived was reported once, for a player not carried, and no
        # report made the session hold anything of that player.
        reports = seen.of("send_refused")
        assert len(reports) == stats["send_refusals_named"] == stats["send_refusals_not_carried"]
        assert all(not r.carried and r.user_id is None for (r,) in reports)
        assert seen.of("not_present") == []
        assert [player.game_token_id for player in fleet.players()] == [PLAYER_ID]
        assert fleet.carried_count == 1
        after = {
            name: len(value) for name, value in vars(fleet).items() if hasattr(value, "__len__")
        }
        assert after == before
        assert fleet._carry_waiters == {}
        assert fleet._backlog == []
        assert fleet.carries(PLAYER_ID)
    finally:
        fleet.close()


# ---------------------------------------------------------------- handlers that call back


def test_a_handler_may_carry_again_from_inside_send_refused(server: FakeServer) -> None:
    # The carry is asked for from inside the handler, with the blocking call and with the
    # one that does not wait: neither stalls the session, and both carries are answered.
    seen = Seen()
    fleet = open_connected(server, seen)
    blocking: list[Any] = []
    answered = threading.Event()

    def answer_carries() -> None:
        # The fake server answers the two carries the handler starts.
        for _ in range(2):
            datagram = server.recv(5.0)
            message = wire.parse_long_spatial(datagram)
            assert message.type == MessageType.FLEET_CARRY
            player = int.from_bytes(message.payload[:8], "little", signed=True)
            server.send(own(carry_result(player, USER_ID, 0)))
        answered.set()

    def carry_again(refused: FleetSendRefused) -> None:
        seen.calls.append(("send_refused", (refused,)))
        if refused.unauthorized and refused.carried and refused.actor_update:
            fleet.carry_nowait(FleetPlayerToken(PLAYER_TOKEN, PLAYER_ID))
            blocking.append(fleet.carry(FleetPlayerToken(PLAYER_TOKEN, PLAYER_ID)))

    try:
        carry_as(fleet, server)
        fleet.set_handlers({**seen.handlers(), "send_refused": carry_again})
        sequence = fleet.send_actor_update(PLAYER_ID, (0, 0, 0), ACTOR, b"x")
        server.recv()
        helper = threading.Thread(target=answer_carries, daemon=True)
        helper.start()
        server.send(signed([refusal(sequence, UNAUTHORIZED, PLAYER_ID)]))
        poll_until(fleet, lambda: bool(blocking), timeout=8.0)
        helper.join(5.0)
        assert answered.is_set()
        assert blocking[0].status is FleetCarryOutcome.CARRIED
        assert fleet.carries(PLAYER_ID)
        assert [player.game_token_id for player in fleet.players()] == [PLAYER_ID]
        assert len(seen.of("send_refused")) == 1
        # The session goes on: the next send and the next refusal are handled as before.
        fleet.set_handlers(seen.handlers())
        sequence = fleet.send_actor_update(PLAYER_ID, (0, 0, 0), ACTOR, b"x")
        server.recv()
        server.send(signed([refusal(sequence, UNAUTHORIZED, PLAYER_ID)]))
        poll_until(fleet, lambda: len(seen.of("send_refused")) == 2)
        while fleet.poll():  # the batches read while the handler's carry waited
            pass
        assert fleet._backlog == []
        assert fleet._carry_waiters == {}
    finally:
        fleet.close()


def test_a_handler_may_close_the_session_from_inside_player_changed(server: FakeServer) -> None:
    seen = Seen()
    fleet = open_connected(server, seen)
    closed: list[bool] = []

    def close(change: FleetPlayerChanged) -> None:
        seen.calls.append(("player_changed", (change,)))
        fleet.close()
        closed.append(True)

    try:
        carry_as(fleet, server)
        waiting = fleet.carry_nowait(FleetPlayerToken(token_for(PLAYER_ID + 1), PLAYER_ID + 1))
        server.recv()
        fleet.set_handlers({**seen.handlers(), "player_changed": close})
        # The notice and two more events in one datagram: the rows after the close are
        # still the batch's, and reach their handlers.
        server.send(signed([notice(PLAYER_ID, 2), notice(PLAYER_ID, 4), refusal(1, 7, 0)]))
        poll_until(fleet, lambda: bool(closed))
        # Both notices were delivered, and the refusal after them: closing twice is harmless.
        assert closed == [True, True]
        assert len(seen.of("player_changed")) == 2
        assert [error.sessions_own for error, _ in seen.of("generic_error")] == [True]
        assert fleet.state != ConnState.CONNECTED
        assert not fleet.carries(PLAYER_ID)
        assert fleet.players() == []
        # The carry that waited ended `closed`, once.
        ended = [r for (r,) in seen.of("carry_result") if r.player_game_token_id == waiting]
        assert ended == []  # no handler: a closed session reports to the waiter alone
        assert fleet._carry_waiters == {}
        # Polling a closed session is harmless, and it can be opened again.
        assert len(fleet.poll()) == 0
        fleet.set_handlers(seen.handlers())
        fleet.connect()
        read_capabilities(server.recv())
        poll_until(fleet, lambda: fleet.state == ConnState.CONNECTED)
        assert not fleet.carries(PLAYER_ID)
    finally:
        fleet.close()


async def test_the_asyncio_session_survives_handlers_that_call_back(server: FakeServer) -> None:
    refused: list[FleetSendRefused] = []
    changed: list[FleetPlayerChanged] = []
    closing: list[asyncio.Task[None]] = []
    fleet: AsyncFleetSession

    def carry_again(report: FleetSendRefused) -> None:
        refused.append(report)
        fleet.carry_nowait(FleetPlayerToken(PLAYER_TOKEN, PLAYER_ID))

    def close(change: FleetPlayerChanged) -> None:
        changed.append(change)
        if not closing:
            closing.append(asyncio.get_running_loop().create_task(fleet.close()))

    fleet = AsyncFleetSession(
        server.answer(),
        handlers={"send_refused": carry_again, "player_changed": close},
        **QUIET,
    )
    await fleet.connect()
    try:
        await asyncio.to_thread(server.recv)
        carrying = asyncio.ensure_future(fleet.carry(FleetPlayerToken(PLAYER_TOKEN, PLAYER_ID)))
        await asyncio.to_thread(server.recv)
        server.send(own(carry_result(PLAYER_ID, USER_ID, 0)))
        assert (await carrying).carried
        sequence = fleet.send_actor_update(PLAYER_ID, (0, 0, 0), ACTOR, b"x")
        await asyncio.to_thread(server.recv)
        server.send(signed([refusal(sequence, UNAUTHORIZED, PLAYER_ID)]))
        carry = await asyncio.to_thread(server.recv)  # the carry the handler asked for
        assert wire.parse_long_spatial(carry).type == MessageType.FLEET_CARRY
        server.send(own(carry_result(PLAYER_ID, USER_ID, 0)))
        assert len(refused) == 1
        assert refused[0].named
        server.send(own(notice(PLAYER_ID, 2)))
        for _ in range(300):
            if closing:
                break
            await asyncio.sleep(0.01)
        await asyncio.wait_for(closing[0], 5.0)
        assert len(changed) == 1
        assert fleet.players() == []
        with pytest.raises(Exception, match="closed"):
            fleet.carry_nowait(FleetPlayerToken(PLAYER_TOKEN, PLAYER_ID))
    finally:
        await fleet.close()


def test_rows_of_the_new_kinds_are_the_sessions_own(server: FakeServer) -> None:
    fleet = open_connected(server)
    try:
        carry_as(fleet, server)
        sequence = fleet.send_actor_update(PLAYER_ID, (0, 0, 0), ACTOR, b"x")
        server.recv()
        server.send(signed([refusal(sequence, UNAUTHORIZED, PLAYER_ID), notice(PLAYER_ID, 3)]))
        deadline = time.monotonic() + 3.0
        rows: list[tuple[Any, Any]] = []
        while len(rows) < 3 and time.monotonic() < deadline:
            fleet.wait(0.02)
            rows += list(fleet.poll())
        kinds = [event.type for event, _ in rows]
        assert kinds == [MessageType.GENERIC_ERROR, SEND_REFUSED, PLAYER_CHANGED]
        assert all(players is None for _, players in rows)
        error, named_refusal, changed = (event for event, _ in rows)
        # An error row: the code, bit 0 verified and bit 1 named, the heartbeat flag, and
        # the id a verified named refusal carries.
        assert error.extras == (UNAUTHORIZED, 3, 0, PLAYER_ID)
        assert (error.verified, error.named, error.keepalive) == (True, True, False)
        assert named_refusal.sequence == sequence
        assert named_refusal.extras[:3] == (PLAYER_ID, USER_ID, UNAUTHORIZED)
        assert changed.extras == (PLAYER_ID, USER_ID, 3, 0)
        # The properties of a refusal say nothing on any other row.
        assert (changed.named, changed.player_game_token_id) == (False, None)
        assert not changed.names_player
        assert not changed.sessions_own
        # And an id is read only beside `named`: a row made by hand that carries an id
        # without the bit (verified or not) names nobody.
        for flags in (0, 1):
            forged = Notification(
                MessageType.GENERIC_ERROR, 0, (0, 0, 0), "", b"", 0, 9, (7, flags, 0, PLAYER_ID)
            )
            assert (forged.named, forged.player_game_token_id) == (False, None)
            assert not forged.names_player
            assert not forged.sessions_own
        own = Notification(MessageType.GENERIC_ERROR, 0, (0, 0, 0), "", b"", 0, 9, (15, 3, 0, 0))
        assert (own.named, own.sessions_own, own.player_game_token_id) == (True, True, None)
    finally:
        fleet.close()
