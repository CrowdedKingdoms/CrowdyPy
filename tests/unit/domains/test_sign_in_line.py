"""The sign-in line (0.45.0, Application API v2.99.0; CrowdyJS 18.45.0).

A managed player's sign-in that the platform cannot take yet is refused ``PLATFORM_BUSY``
with a place, a wait and a ticket. The SDK reads that refusal (``sign_in_queue_of``), sends
the ticket back (``queue_ticket``), reads many places at once (``portal.sign_in_queue``) and
waits for a caller (``wait_in_sign_in_line``), with the rules CrowdyJS's security review set:
a floor on every wait, one check of what a ticket is, a checked ``signInQueue`` answer, and a
second send without the ticket to an API that has no such field.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any

import pytest

import crowdypy
from conftest import MockApi, Sent
from crowdypy._sync.domains import sign_in_line as blocking_line
from crowdypy.auth_state import AuthState
from crowdypy.domains import sign_in_line as line_module
from crowdypy.domains.portal import SIGN_IN_QUEUE_MAX_TICKETS, PortalAPI, SignInQueuePlace
from crowdypy.domains.sign_in_line import (
    SIGN_IN_LINE_MIN_WAIT_MS,
    SignInLinePlace,
    SignInLineStopped,
    SignInLineTry,
    wait_in_sign_in_line,
)
from crowdypy.errors import (
    QUEUE_TICKET_MAX_CHARS,
    CrowdyGraphQLError,
    CrowdyHttpError,
    CrowdyNetworkError,
    CrowdyProtocolError,
    assertion_rejected_of,
    is_queue_ticket,
    minecraft_verification_failed_of,
    platform_busy_of,
    sign_in_queue_of,
)
from crowdypy.graphql import AsyncGraphQLClient

TICKET = "ckq1.eyJ3IjoiYSJ9.c2lnbmF0dXJl"
ASSERTION = "eyJhbGciOiJFZERTQSJ9.ASSERTIONPAYLOADSECRET.c2lnbmF0dXJl"
SERVER_ID = "JOINEDSERVERIDSECRET"
TOKEN: dict[str, Any] = {
    "token": "c" * 64,
    "gameTokenId": "9",
    "appId": "7",
    "expiresAt": "2026-12-22T00:00:00.000Z",
}
MINECRAFT: dict[str, Any] = {
    "app_id": 42,
    "username": "Steve",
    "server_id": SERVER_ID,
    "birth_date": "2001-02-03",
    "country": "US",
    "accepted_documents": [{"documentId": "player-terms", "version": "2026-11-10"}],
}


def busy(queue: object = None, **extensions: Any) -> CrowdyGraphQLError:
    """The refusal as the Application API sends it. ``retryAfterMs=None`` names no wait."""
    given = {"retryAfterMs": 13_500, **extensions}
    if given["retryAfterMs"] is None:
        del given["retryAfterMs"]
    if queue is not None:
        given["queue"] = queue
    return CrowdyGraphQLError(
        [
            {
                "message": "The service is busy. Please try again in a moment.",
                "extensions": {"code": "PLATFORM_BUSY", "retryable": True, **given},
            }
        ]
    )


def refusal(code: str, **extensions: Any) -> CrowdyGraphQLError:
    return CrowdyGraphQLError([{"message": code, "extensions": {"code": code, **extensions}}])


def place(ticket: str = TICKET, at: int = 3, wait: int = 900, **more: Any) -> dict[str, Any]:
    return {"ticket": ticket, "place": at, "estimatedWaitMs": wait, **more}


# ----- the reader ---------------------------------------------------------------------------


def test_the_reader_reads_the_place_the_wait_the_ticket_and_when_to_try_again() -> None:
    read = sign_in_queue_of(busy(place(at=1482, wait=15_000)))
    assert read is not None
    assert (read.ticket, read.place, read.estimated_wait_ms) == (TICKET, 1482, 15_000.0)
    assert (read.line, read.retry_after_ms, read.new_challenge) == (None, 13_500.0, None)
    # platform_busy_of is unchanged and still answers.
    busy_too = platform_busy_of(busy(place(), retryAfterMs=350))
    assert busy_too is not None
    assert busy_too.retry_after_ms == 350
    # A raw error entry reads the same.
    assert sign_in_queue_of(busy(place(at=5)).graphql_errors[0]).place == 5  # type: ignore[union-attr]
    # The repr never shows the ticket.
    assert TICKET not in repr(read)
    assert "characters" in repr(read)


@pytest.mark.parametrize("line", ["TIER", "ORGANIZATION", "MOJANG", "A_FOURTH_LINE", "X", "A" * 32])
def test_a_line_is_passed_on_when_it_is_a_short_upper_case_word(line: str) -> None:
    assert sign_in_queue_of(busy(place(line=line))).line == line  # type: ignore[union-attr]


@pytest.mark.parametrize(
    "line",
    [
        "tier",
        "Tier",
        "A" * 33,
        "TIER 2",
        "TIER\n",
        "_TIER",
        "<b>TIER</b>",
        "TIER-2",
        "T1ER",
        "",
        None,
        7,
        {},
    ],
)
def test_any_other_line_reads_as_none(line: object) -> None:
    assert sign_in_queue_of(busy(place(line=line))).line is None  # type: ignore[union-attr]


def test_a_minecraft_refusal_reads_the_reason_as_the_line_and_the_server_id_rule() -> None:
    held = sign_in_queue_of(busy(place(at=40), reason="mojang", newChallenge=False))
    assert held is not None
    assert (held.line, held.new_challenge) == ("MOJANG", False)
    # The line the API names wins over the older reason.
    named = sign_in_queue_of(busy(place(line="TIER"), reason="mojang", newChallenge=True))
    assert named is not None
    assert (named.line, named.new_challenge) == ("TIER", True)
    # Anything but a boolean is "not said".
    assert sign_in_queue_of(busy(place(), newChallenge="yes")).new_challenge is None  # type: ignore[union-attr]


def test_the_reader_answers_none_for_a_busy_answer_with_no_place_and_any_other_error() -> None:
    full = busy(retryAfterMs=2_000)
    assert sign_in_queue_of(full) is None
    assert platform_busy_of(full).retry_after_ms == 2_000  # type: ignore[union-attr]
    for queue in ("x", 7, {}, {"ticket": ""}, {"ticket": 9, "place": 1}, {"place": 4}):
        assert sign_in_queue_of(busy(queue)) is None, queue
    # The same fields under another code are not a place in the line.
    assert sign_in_queue_of(refusal("RATE_LIMITED", retryAfterMs=500, queue=place())) is None
    for value in (None, "PLATFORM_BUSY", 5, ValueError("PLATFORM_BUSY"), {}):
        assert sign_in_queue_of(value) is None


def test_a_ticket_is_a_string_of_1_to_512_characters_by_one_check() -> None:
    assert QUEUE_TICKET_MAX_CHARS == 512
    for yes in ("x", TICKET, "k" * 512):
        assert is_queue_ticket(yes)
    for no in ("", "k" * 513, None, 7, {}, [], True, ["a"], b"ckq1"):
        assert not is_queue_ticket(no)
    # A refusal whose ticket could not be sent back reads as one with no place.
    assert sign_in_queue_of(busy(place(ticket="k" * 512))) is not None
    assert sign_in_queue_of(busy(place(ticket="k" * 513))) is None
    # A place, a wait or a retry time that is no positive number reads as 0.
    odd = sign_in_queue_of(
        busy({"ticket": "t", "place": -4, "estimatedWaitMs": "soon"}, retryAfterMs=None)
    )
    assert odd is not None
    assert (odd.place, odd.estimated_wait_ms, odd.retry_after_ms) == (0, 0.0, 0.0)


def test_the_sign_in_line_is_exported_from_the_package() -> None:
    for name in (
        "sign_in_queue_of",
        "wait_in_sign_in_line",
        "CrowdySignInQueue",
        "SignInQueuePlace",
        "SignInLineTry",
        "SignInLinePlace",
        "SignInLineStopped",
        "SIGN_IN_QUEUE_MAX_TICKETS",
        "SIGN_IN_LINE_MIN_WAIT_MS",
        "QUEUE_TICKET_MAX_CHARS",
    ):
        assert getattr(crowdypy, name) is not None, name
    assert crowdypy.SIGN_IN_QUEUE_MAX_TICKETS == 1_000
    assert crowdypy.sync.wait_in_sign_in_line is blocking_line.wait_in_sign_in_line
    # The ticket check is internal.
    assert "is_queue_ticket" not in crowdypy.__all__


# ----- queue_ticket on the two sign-ins -------------------------------------------------------


async def test_a_sign_in_without_a_ticket_sends_what_the_last_release_sent(
    api: MockApi, graphql: AsyncGraphQLClient, session: AuthState
) -> None:
    api.reply_with_root(TOKEN)
    portal = PortalAPI(graphql, session)
    for bad in (None, "", "k" * 513, 7, ["a"]):
        await portal.exchange_managed_player_assertion(7, "h.p.s", queue_ticket=bad)  # type: ignore[arg-type]
        await portal.sign_in_with_minecraft(**MINECRAFT, queue_ticket=bad)  # type: ignore[arg-type]
    await portal.exchange_managed_player_assertion(7, "h.p.s")
    await portal.sign_in_with_minecraft(**MINECRAFT)
    for sent in api.sent:
        assert "queueTicket" not in sent.variables["input"], sent.operation_name
    assert api.sent[-2].variables == {"input": {"appId": "7", "assertion": "h.p.s"}}
    assert set(api.sent[-1].variables["input"]) == {
        "appId", "username", "serverId", "birthDate", "country", "acceptedDocuments",
    }  # fmt: skip


async def test_a_sign_in_with_a_ticket_sends_it_as_queue_ticket(
    api: MockApi, graphql: AsyncGraphQLClient, session: AuthState
) -> None:
    api.reply_with_root(TOKEN)
    portal = PortalAPI(graphql, session)
    token = await portal.exchange_managed_player_assertion(7, "h.p.s", queue_ticket=TICKET)
    assert token.token == "c" * 64
    assert session.get_token() == "c" * 64
    assert api.last.variables == {
        "input": {"appId": "7", "assertion": "h.p.s", "queueTicket": TICKET}
    }
    await portal.sign_in_with_minecraft(**MINECRAFT, queue_ticket="k" * 512)
    assert len(api.last.variables["input"]["queueTicket"]) == 512
    assert api.last.variables["input"]["serverId"] == SERVER_ID


async def test_a_refused_sign_in_holds_no_token_and_its_error_reads_as_a_place(
    api: MockApi, graphql: AsyncGraphQLClient, session: AuthState
) -> None:
    api.responder = lambda sent: {
        "errors": busy(
            place(at=12, wait=4_000, line="ORGANIZATION"), retryAfterMs=3_600
        ).graphql_errors,
        "data": None,
    }
    with pytest.raises(CrowdyGraphQLError) as raised:
        await PortalAPI(graphql, session).exchange_managed_player_assertion(7, "h.p.s")
    read = sign_in_queue_of(raised.value)
    assert read is not None
    assert (read.place, read.line, read.retry_after_ms) == (12, "ORGANIZATION", 3_600)
    assert session.get_token() is None


# ----- an Application API without the field ----------------------------------------------------


def old_api_refusal(variables: dict[str, Any], input_type: str) -> dict[str, Any]:
    """What Application API v2.96.1 answered a sign-in that carried a ticket: HTTP 400, with
    graphql-js's text, which repeats the request's input."""
    shown = ", ".join(
        f'{key}: "{value}"' if isinstance(value, str) else f"{key}: [[Object]]"
        for key, value in variables["input"].items()
    )
    return {
        "errors": [
            {
                "message": f'Variable "$input" got invalid value {{ {shown} }}; '
                f'Field "queueTicket" is not defined by type "{input_type}".',
                "extensions": {"code": "BAD_USER_INPUT"},
            }
        ]
    }


def scripted(api: MockApi, *answers: Callable[[Sent], tuple[int, Any]]) -> None:
    """Answer the n-th request with ``answers[n]``: a status and a body."""

    def responder(sent: Sent) -> Any:
        status, body = answers[len(api.sent) - 1](sent)
        api.status = status
        return body

    api.responder = responder


async def test_an_api_without_queue_ticket_is_asked_once_more_without_it(
    api: MockApi, graphql: AsyncGraphQLClient, session: AuthState
) -> None:
    scripted(
        api,
        lambda sent: (400, old_api_refusal(sent.variables, "ExchangeManagedPlayerAssertionInput")),
        lambda sent: (200, {"data": {"exchangeManagedPlayerAssertion": TOKEN}}),
    )
    token = await PortalAPI(graphql, session).exchange_managed_player_assertion(
        7, ASSERTION, queue_ticket=TICKET
    )
    assert token.token == "c" * 64
    assert len(api.sent) == 2
    assert api.sent[0].variables["input"]["queueTicket"] == TICKET
    assert api.sent[1].variables == {"input": {"appId": "7", "assertion": ASSERTION}}


async def test_when_the_second_send_is_refused_too_nothing_raised_holds_the_request(
    api: MockApi, graphql: AsyncGraphQLClient, session: AuthState
) -> None:
    scripted(
        api,
        lambda sent: (400, old_api_refusal(sent.variables, "ExchangeManagedPlayerAssertionInput")),
        lambda sent: (
            200,
            {
                "errors": refusal("ASSERTION_REJECTED", reason="expired").graphql_errors,
                "data": None,
            },
        ),
    )
    with pytest.raises(CrowdyGraphQLError) as raised:
        await PortalAPI(graphql, session).exchange_managed_player_assertion(
            7, ASSERTION, queue_ticket=TICKET
        )
    error = raised.value
    assert assertion_rejected_of(error).reason == "expired"  # type: ignore[union-attr]
    everything = "\n".join([str(error), repr(error), repr(error.graphql_errors)])
    assert "ASSERTIONPAYLOADSECRET" not in everything
    assert "ckq1." not in everything
    # The first refusal is not kept: not as the cause, and not as the context.
    assert error.__cause__ is None
    assert error.__context__ is None

    api.sent.clear()
    scripted(
        api,
        lambda sent: (400, old_api_refusal(sent.variables, "SignInWithMinecraftInput")),
        lambda sent: (
            200,
            {
                "errors": refusal(
                    "MINECRAFT_VERIFICATION_FAILED", reason="not_joined"
                ).graphql_errors,
                "data": None,
            },
        ),
    )
    with pytest.raises(CrowdyGraphQLError) as refused:
        await PortalAPI(graphql, session).sign_in_with_minecraft(**MINECRAFT, queue_ticket=TICKET)
    assert len(api.sent) == 2
    assert "queueTicket" not in api.sent[1].variables["input"]
    assert minecraft_verification_failed_of(refused.value).reason == "not_joined"  # type: ignore[union-attr]
    assert SERVER_ID not in str(refused.value)
    assert refused.value.__context__ is None


async def test_only_that_refusal_is_sent_again(
    api: MockApi, graphql: AsyncGraphQLClient, session: AuthState
) -> None:
    portal = PortalAPI(graphql, session)
    # Another 400 of a request that carried a ticket: raised as it is, one request.
    other = {
        "errors": [
            {
                "message": 'Variable "$input" got invalid value "x" at "input.appId"',
                "extensions": {"code": "BAD_USER_INPUT"},
            }
        ]
    }
    scripted(api, lambda sent: (400, other))
    with pytest.raises(CrowdyHttpError) as raised:
        await portal.exchange_managed_player_assertion(7, "h.p.s", queue_ticket=TICKET)
    assert raised.value.status == 400
    assert len(api.sent) == 1

    # The same text for a request that carried no ticket is not this case.
    api.sent.clear()
    scripted(
        api,
        lambda sent: (
            400,
            old_api_refusal(
                {"input": {"appId": "7", "queueTicket": "x"}}, "ExchangeManagedPlayerAssertionInput"
            ),
        ),
    )
    with pytest.raises(CrowdyHttpError):
        await portal.exchange_managed_player_assertion(7, "h.p.s")
    assert len(api.sent) == 1

    # A busy answer is the helper's to wait on, never sent again here.
    api.sent.clear()
    scripted(
        api,
        lambda sent: (
            200,
            {
                "errors": busy(place(ticket="ckq1.new.s", at=2), retryAfterMs=900).graphql_errors,
                "data": None,
            },
        ),
    )
    with pytest.raises(CrowdyGraphQLError) as queued:
        await portal.exchange_managed_player_assertion(7, "h.p.s", queue_ticket=TICKET)
    assert sign_in_queue_of(queued.value).place == 2
    assert len(api.sent) == 1


# ----- sign_in_queue ---------------------------------------------------------------------------

PLACE_A = {"place": 3, "estimatedWaitMs": 900, "ready": False, "expired": False}
PLACE_B = {"place": 12, "estimatedWaitMs": 4_000, "ready": False, "expired": False}
READY = {"place": 0, "estimatedWaitMs": 0, "ready": True, "expired": False}
LOCAL = SignInQueuePlace(place=0, estimated_wait_ms=0.0, ready=False, expired=True)


async def test_sign_in_queue_asks_in_order_and_answers_one_place_for_each_ticket(
    api: MockApi, graphql: AsyncGraphQLClient, session: AuthState
) -> None:
    api.reply_with_root([PLACE_A, READY, PLACE_B])
    places = await PortalAPI(graphql, session).sign_in_queue(("a", "b", "c"))
    assert [p.place for p in places] == [3, 0, 12]
    assert places[1].ready
    assert not places[1].expired
    assert places[2].estimated_wait_ms == 4_000
    assert api.last.operation_name == "SignInQueue"
    assert api.last.variables == {"tickets": ["a", "b", "c"]}
    # Only what every Application API with the line answers: `line` is not selected yet.
    assert (
        "signInQueue(tickets: $tickets) { place estimatedWaitMs ready expired }" in api.last.query
    )


async def test_sign_in_queue_answers_an_entry_that_is_no_ticket_as_expired_and_sends_the_rest(
    api: MockApi, graphql: AsyncGraphQLClient, session: AuthState
) -> None:
    api.reply_with_root([PLACE_A, PLACE_B])
    portal = PortalAPI(graphql, session)
    # What a server's list looks like: a player whose busy answer had no place has no ticket.
    places = await portal.sign_in_queue([None, "ckq1.a.s", "", "k" * 513, 42, "ckq1.b.s", {}])
    assert api.last.variables == {"tickets": ["ckq1.a.s", "ckq1.b.s"]}
    assert [p.expired for p in places] == [True, False, True, True, True, False, True]
    assert places[0] == LOCAL
    assert places[1].place == 3
    assert places[5].place == 12
    # Nothing that could be a ticket: nothing is sent, also for an empty list.
    assert await portal.sign_in_queue([None, "", 9]) == [LOCAL, LOCAL, LOCAL]
    assert await portal.sign_in_queue([]) == []
    assert len(api.sent) == 1


async def test_sign_in_queue_takes_1000_tickets_and_refuses_1001_before_any_request(
    api: MockApi, graphql: AsyncGraphQLClient, session: AuthState
) -> None:
    assert SIGN_IN_QUEUE_MAX_TICKETS == 1_000
    api.responder = lambda sent: {"data": {"signInQueue": [READY] * len(sent.variables["tickets"])}}
    portal = PortalAPI(graphql, session)
    many = [f"ckq1.ticket-{i}.sig" for i in range(1_000)]
    assert len(await portal.sign_in_queue(many)) == 1_000
    with pytest.raises(ValueError) as raised:
        await portal.sign_in_queue([*many, "ckq1.one-too-many.sig"])
    assert "1001" in str(raised.value)
    assert "1000" in str(raised.value)
    assert "ckq1" not in str(raised.value)
    assert len(api.sent) == 1


@pytest.mark.parametrize(
    "answered",
    [
        [PLACE_A],
        [PLACE_A, PLACE_A, PLACE_A],
        None,
        {"0": PLACE_A, "1": PLACE_A},
        [PLACE_A, None],
        [PLACE_A, {**PLACE_A, "ready": "yes"}],
        [PLACE_A, {"place": 1, "estimatedWaitMs": 1, "ready": True}],
        [PLACE_A, {**PLACE_A, "place": -1}],
        [PLACE_A, {**PLACE_A, "place": "3"}],
        [PLACE_A, {**PLACE_A, "place": True}],
        [{**PLACE_A, "estimatedWaitMs": None}, PLACE_A],
    ],
)
async def test_sign_in_queue_refuses_an_answer_that_is_not_one_place_for_each_ticket_sent(
    api: MockApi, graphql: AsyncGraphQLClient, session: AuthState, answered: object
) -> None:
    api.reply_with_root(answered)
    with pytest.raises(CrowdyProtocolError) as raised:
        await PortalAPI(graphql, session).sign_in_queue(
            ["ckq1.SECRETPAYLOAD.sig", "ckq1.other.sig"]
        )
    assert "SECRETPAYLOAD" not in str(raised.value)
    assert "ckq1" not in str(raised.value)
    assert any(ch.isdigit() for ch in str(raised.value))


async def test_sign_in_queue_names_a_bad_entry_by_position_and_length_and_hands_on_four_fields(
    api: MockApi, graphql: AsyncGraphQLClient, session: AuthState
) -> None:
    api.reply_with_root([PLACE_A, {**PLACE_A, "ready": 1}])
    portal = PortalAPI(graphql, session)
    with pytest.raises(CrowdyProtocolError) as raised:
        await portal.sign_in_queue([None, "ckq1.SECRETPAYLOAD.sig", "ckq1.other.sig"])
    assert "answer 1 of 2" in str(raised.value)
    assert "index 2, 14 characters" in str(raised.value)
    # An entry's other fields are not handed on, and the list is read once, when called.
    api.reply_with_root(
        [{**PLACE_A, "line": "TIER", "__typename": "SignInQueuePlace", "extra": {"deep": True}}]
    )
    waiting = ["ckq1.a.s"]
    pending = asyncio.ensure_future(portal.sign_in_queue(waiting))
    await asyncio.sleep(0)  # the call has begun, and its request is away
    waiting.clear()
    places = await pending
    assert places == [
        SignInQueuePlace(place=3, estimated_wait_ms=900.0, ready=False, expired=False)
    ]


# ----- wait_in_sign_in_line ---------------------------------------------------------------------


class Clock:
    """A clock that moves only when the helper sleeps."""

    def __init__(
        self, monkeypatch: pytest.MonkeyPatch, module: Any = line_module, spread: float = 0.0
    ) -> None:
        self.sleeps: list[float] = []
        self.at = 1_000_000.0
        monkeypatch.setattr(module, "_now_ms", lambda: self.at)
        monkeypatch.setattr(module, "_spread", lambda: spread)
        if module is line_module:

            async def sleep(seconds: float) -> None:
                self.note(seconds)

            monkeypatch.setattr(module, "sleep", sleep)
        else:
            monkeypatch.setattr(module, "sleep", self.note)

    def note(self, seconds: float) -> None:
        self.sleeps.append(round(seconds * 1000))
        self.at += seconds * 1000


class Scripted:
    """A sign-in that answers each try from a script: an error to raise, or a value."""

    def __init__(self, *script: object) -> None:
        self.script = script
        self.tries: list[SignInLineTry] = []

    def next(self, attempt: SignInLineTry) -> object:
        self.tries.append(attempt)
        answer = self.script[len(self.tries) - 1]
        if isinstance(answer, BaseException):
            raise answer
        return answer

    async def sign_in(self, attempt: SignInLineTry) -> object:
        return self.next(attempt)


async def test_it_returns_the_first_answer_without_waiting_when_nobody_is_ahead(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = Clock(monkeypatch)
    run = Scripted("token")
    places: list[SignInLinePlace] = []
    assert await wait_in_sign_in_line(run.sign_in, on_place=places.append) == "token"
    assert run.tries == [SignInLineTry(None, True, 1)]
    assert clock.sleeps == []
    assert places == []
    assert TICKET not in repr(SignInLineTry(TICKET, True, 2))


async def test_it_waits_what_the_platform_asked_and_sends_each_refusals_ticket_with_the_next_try(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = Clock(monkeypatch)
    run = Scripted(
        busy(place("ckq1.first.s", 1482, 15_000, line="TIER"), retryAfterMs=13_500),
        busy(place("ckq1.second.s", 310, 3_000, line="TIER"), retryAfterMs=2_700),
        "token",
    )
    places: list[SignInLinePlace] = []
    order: list[str] = []

    def on_place(at: SignInLinePlace) -> None:
        places.append(at)
        order.append(f"place {at.place} before {len(clock.sleeps)} sleeps")

    assert await wait_in_sign_in_line(run.sign_in, on_place=on_place) == "token"
    assert clock.sleeps == [13_500, 2_700]
    assert [(t.attempt, t.queue_ticket) for t in run.tries] == [
        (1, None), (2, "ckq1.first.s"), (3, "ckq1.second.s"),
    ]  # fmt: skip
    assert places == [
        SignInLinePlace(1482, 15_000.0, "TIER", 13_500.0, 1),
        SignInLinePlace(310, 3_000.0, "TIER", 2_700.0, 2),
    ]
    assert order == ["place 1482 before 0 sleeps", "place 310 before 1 sleeps"]


@pytest.mark.parametrize(
    ("hint", "expected"),
    [(1, 200), (0.001, 200), (50, 200), (199, 200), (200, 200), (201, 201), (86_400_000, 30_000)],
)
async def test_no_answer_makes_it_wait_under_200_ms_or_over_30_seconds(
    monkeypatch: pytest.MonkeyPatch, hint: float, expected: int
) -> None:
    clock = Clock(monkeypatch)
    told: list[float] = []
    run = Scripted(busy(place(), retryAfterMs=hint), "token")
    await wait_in_sign_in_line(run.sign_in, on_place=lambda at: told.append(at.retry_after_ms))
    assert clock.sleeps == [expected]
    assert told == [expected], "on_place is told the wait that is made"
    assert SIGN_IN_LINE_MIN_WAIT_MS == 200


async def test_a_platform_that_keeps_answering_1_ms_is_tried_five_times_a_second_at_most(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = Clock(monkeypatch)
    tries = 0

    async def sign_in(attempt: SignInLineTry) -> str:
        nonlocal tries
        tries += 1
        raise busy(place(at=1, wait=1), retryAfterMs=1)

    with pytest.raises(CrowdyGraphQLError) as raised:
        await wait_in_sign_in_line(sign_in, max_wait_ms=60_000)
    assert sign_in_queue_of(raised.value) is not None
    assert tries == 301
    assert set(clock.sleeps) == {200}


@pytest.mark.parametrize(("spread", "expected"), [(0.0, 1_000), (0.5, 1_050), (0.999999, 1_100)])
async def test_the_wait_after_an_answer_that_named_none_is_spread_over_1000_to_1100_ms(
    monkeypatch: pytest.MonkeyPatch, spread: float, expected: int
) -> None:
    clock = Clock(monkeypatch, spread=spread)
    places: list[SignInLinePlace] = []
    run = Scripted(busy(retryAfterMs=None), "token")
    await wait_in_sign_in_line(run.sign_in, on_place=places.append)
    assert clock.sleeps == [expected]
    # A busy answer with no place: no place is told, and the next try asks for a new server id.
    assert (places[0].place, places[0].estimated_wait_ms, places[0].line) == (None, None, None)
    assert run.tries[1] == SignInLineTry(None, True, 2)


async def test_the_default_wait_is_spread_with_the_real_random_number(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sleeps: list[int] = []

    async def sleep(seconds: float) -> None:
        sleeps.append(round(seconds * 1000))

    monkeypatch.setattr(line_module, "sleep", sleep)
    for _ in range(200):
        await wait_in_sign_in_line(Scripted(busy(retryAfterMs=0), "token").sign_in)
    assert all(1_000 <= ms <= 1_100 for ms in sleeps)
    assert len(set(sleeps)) > 5


async def test_it_keeps_the_ticket_through_a_busy_answer_with_no_place_and_passes_new_challenge_on(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = Clock(monkeypatch)
    run = Scripted(
        busy(place(at=9, wait=700), retryAfterMs=600, reason="mojang", newChallenge=False),
        busy(retryAfterMs=2_000),
        busy(place("ckq1.newer.s", 2, 500), retryAfterMs=400, newChallenge=True),
        busy(place("ckq1.newest.s", 1, 300), retryAfterMs=300),
        busy(place("k" * 513, 1, 300), retryAfterMs=250),
        "token",
    )
    lines: list[str | None] = []
    await wait_in_sign_in_line(run.sign_in, on_place=lambda at: lines.append(at.line))
    assert clock.sleeps == [600, 2_000, 400, 300, 250]
    assert [t.new_challenge for t in run.tries] == [True, False, True, True, True, True]
    assert [t.queue_ticket for t in run.tries] == [
        None, TICKET, TICKET, "ckq1.newer.s", "ckq1.newest.s", "ckq1.newest.s",
    ]  # fmt: skip
    assert lines == ["MOJANG", None, None, None, None]


@pytest.mark.parametrize(
    "thrown",
    [
        refusal("RATE_LIMITED", retryAfterMs=500),
        refusal("ASSERTION_REJECTED", reason="expired"),
        refusal("HTTPS_REQUIRED"),
        CrowdyNetworkError("could not connect"),
        CrowdyHttpError(503, "upstream"),
        TypeError("not the SDK's"),
    ],
)
async def test_it_raises_any_other_error_at_once_as_it_is(
    monkeypatch: pytest.MonkeyPatch, thrown: BaseException
) -> None:
    clock = Clock(monkeypatch)
    run = Scripted(busy(place(at=1, wait=300), retryAfterMs=250), thrown)
    with pytest.raises(type(thrown)) as raised:
        await wait_in_sign_in_line(run.sign_in)
    assert raised.value is thrown
    assert clock.sleeps == [250]
    assert len(run.tries) == 2


async def test_it_stops_when_the_next_wait_would_pass_max_wait_ms_with_the_last_refusal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = Clock(monkeypatch)
    last = busy(place("ckq1.last.s", 700, 40_000), retryAfterMs=30_000)
    run = Scripted(
        busy(place(at=900), retryAfterMs=30_000),
        busy(place(at=800), retryAfterMs=30_000),
        last,
        "never",
    )
    places: list[int | None] = []
    with pytest.raises(CrowdyGraphQLError) as raised:
        await wait_in_sign_in_line(
            run.sign_in, max_wait_ms=60_000, on_place=lambda at: places.append(at.place)
        )
    assert raised.value is last
    assert sign_in_queue_of(raised.value).place == 700  # type: ignore[union-attr]
    assert clock.sleeps == [30_000, 30_000]
    assert places == [900, 800]
    assert len(run.tries) == 3
    # max_wait_ms 0 makes one try; the default is ten minutes.
    only = busy(place(), retryAfterMs=400)
    with pytest.raises(CrowdyGraphQLError):
        await wait_in_sign_in_line(Scripted(only, "never").sign_in, max_wait_ms=0)
    clock.sleeps.clear()
    with pytest.raises(CrowdyGraphQLError):
        await wait_in_sign_in_line(Scripted(*[busy(place(), retryAfterMs=30_000)] * 40).sign_in)
    assert sum(clock.sleeps) == 600_000


async def test_an_async_on_place_is_awaited_and_what_it_raises_is_the_callers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = Clock(monkeypatch)
    order: list[str] = []

    async def on_place(at: SignInLinePlace) -> None:
        await asyncio.sleep(0.01)
        order.append(f"place {at.place} told before {len(clock.sleeps)} sleeps")

    await wait_in_sign_in_line(
        Scripted(busy(place(at=5), retryAfterMs=800), "token").sign_in, on_place=on_place
    )
    assert order == ["place 5 told before 0 sleeps"]
    assert clock.sleeps == [800]

    gone = RuntimeError("the player disconnected")

    async def failing(at: SignInLinePlace) -> None:
        raise gone

    clock.sleeps.clear()
    run = Scripted(busy(place(at=5), retryAfterMs=800), "token")
    with pytest.raises(RuntimeError) as raised:
        await wait_in_sign_in_line(run.sign_in, on_place=failing)
    assert raised.value is gone
    assert clock.sleeps == []
    assert len(run.tries) == 1


async def test_should_stop_ends_it_before_a_try_after_a_try_and_during_a_wait(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = Clock(monkeypatch)
    # Before the first try.
    never = Scripted("token")
    with pytest.raises(SignInLineStopped):
        await wait_in_sign_in_line(never.sign_in, should_stop=lambda: True)
    assert never.tries == []
    # During a try: on_place is not called afterwards, and no wait is made.
    stop = False
    places: list[SignInLinePlace] = []

    async def sign_in(attempt: SignInLineTry) -> str:
        nonlocal stop
        stop = True
        raise busy(place(at=9), retryAfterMs=800)

    with pytest.raises(SignInLineStopped) as raised:
        await wait_in_sign_in_line(sign_in, should_stop=lambda: stop, on_place=places.append)
    assert places == []
    assert clock.sleeps == []
    assert raised.value.__cause__ is None, "the busy refusal is not chained"
    # During a wait: it is asked every 100 ms, and the wait ends on its word.
    asked = 0

    def after_three() -> bool:
        nonlocal asked
        asked += 1
        return asked > 5

    run = Scripted(busy(place(at=50), retryAfterMs=30_000), "token")
    with pytest.raises(SignInLineStopped):
        await wait_in_sign_in_line(run.sign_in, should_stop=after_three)
    assert clock.sleeps == [100, 100, 100]
    assert len(run.tries) == 1
    # Without a stop the wait is one sleep.
    clock.sleeps.clear()
    await wait_in_sign_in_line(
        Scripted(busy(place(), retryAfterMs=30_000), "token").sign_in, should_stop=lambda: False
    )
    assert len(clock.sleeps) == 300
    assert sum(clock.sleeps) == 30_000


async def test_cancelling_the_task_ends_a_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    run = Scripted(busy(place(at=50), retryAfterMs=30_000), "token")
    task = asyncio.ensure_future(wait_in_sign_in_line(run.sign_in))
    await asyncio.sleep(0.05)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert len(run.tries) == 1


async def test_it_drives_a_real_sign_in_the_ticket_reaches_the_request_and_rides_over_an_old_api(
    monkeypatch: pytest.MonkeyPatch, api: MockApi, graphql: AsyncGraphQLClient, session: AuthState
) -> None:
    clock = Clock(monkeypatch)
    scripted(
        api,
        lambda sent: (
            200,
            {"errors": busy(place(at=7), retryAfterMs=800).graphql_errors, "data": None},
        ),
        # The tier was taken back below v2.99.0 while the client holds a ticket.
        lambda sent: (400, old_api_refusal(sent.variables, "ExchangeManagedPlayerAssertionInput")),
        lambda sent: (200, {"data": {"exchangeManagedPlayerAssertion": TOKEN}}),
    )
    portal = PortalAPI(graphql, session)
    token = await wait_in_sign_in_line(
        lambda attempt: portal.exchange_managed_player_assertion(
            7, ASSERTION, queue_ticket=attempt.queue_ticket
        )
    )
    assert token.token == "c" * 64
    assert session.get_token() == "c" * 64
    assert clock.sleeps == [800]
    assert ["queueTicket" in sent.variables["input"] for sent in api.sent] == [False, True, False]


# ----- the blocking twin -------------------------------------------------------------------------


def test_the_blocking_twin_follows_the_same_rules(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = Clock(monkeypatch, module=blocking_line)
    run = Scripted(
        busy(place("ckq1.first.s", 5, 900), retryAfterMs=1),
        busy(retryAfterMs=None),
        "token",
    )
    places: list[SignInLinePlace] = []
    assert blocking_line.wait_in_sign_in_line(run.next, on_place=places.append) == "token"
    assert clock.sleeps == [200, 1_000]
    assert [t.queue_ticket for t in run.tries] == [None, "ckq1.first.s", "ckq1.first.s"]
    assert [p.place for p in places] == [5, None]
    # Any other refusal is raised at once; the last busy refusal at max_wait_ms; a stop ends it.
    thrown = refusal("ASSERTION_REJECTED", reason="expired")
    with pytest.raises(CrowdyGraphQLError) as raised:
        blocking_line.wait_in_sign_in_line(Scripted(thrown).next)
    assert raised.value is thrown
    last = busy(place(at=700), retryAfterMs=30_000)
    with pytest.raises(CrowdyGraphQLError) as timed:
        blocking_line.wait_in_sign_in_line(Scripted(last, "never").next, max_wait_ms=20_000)
    assert timed.value is last
    with pytest.raises(blocking_line.SignInLineStopped):
        blocking_line.wait_in_sign_in_line(Scripted("token").next, should_stop=lambda: True)
