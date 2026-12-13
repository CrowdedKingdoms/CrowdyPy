"""Waiting in the sign-in line (0.45.0, Application API v2.99.0).

When more players sign in than the platform can take, a managed player's sign-in is refused
``PLATFORM_BUSY`` with its place in a line, its estimated wait, and a ticket
(:func:`crowdypy.errors.sign_in_queue_of`). The sign-in is let in when its turn comes.
:func:`wait_in_sign_in_line` is the loop every caller would write: try, show the place, wait
as long as the platform asked, try again with the ticket.

The line is switched on or off for a whole environment. While it is off no place arrives, and
the helper waits on a busy answer as the platform asks, which is what a caller did before the
line.

Async source: ``crowdypy._sync.domains.sign_in_line`` is generated from this module by
``scripts/unasync.py``. Use nothing from asyncio here but ``sleep`` of ``domains._base``.
"""

from __future__ import annotations

import random
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Final

from crowdypy.domains._base import settle, sleep
from crowdypy.errors import CrowdyError, platform_busy_of, retry_wait_ms, sign_in_queue_of

__all__ = [
    "SIGN_IN_LINE_DEFAULT_MAX_WAIT_MS",
    "SIGN_IN_LINE_DEFAULT_WAIT_MS",
    "SIGN_IN_LINE_MIN_WAIT_MS",
    "SignInLinePlace",
    "SignInLineStopped",
    "SignInLineTry",
    "wait_in_sign_in_line",
]

#: The wait after a busy answer that named none, in milliseconds. The helper adds up to a
#: tenth to it, so callers refused at the same moment do not come back in step.
SIGN_IN_LINE_DEFAULT_WAIT_MS: Final = 1_000
#: The shortest the helper waits between two tries, in milliseconds, whatever an answer
#: asked: the platform's own shortest wait for a sign-in in the line.
SIGN_IN_LINE_MIN_WAIT_MS: Final = 200
#: How long :func:`wait_in_sign_in_line` waits in all when ``max_wait_ms`` is not given: ten
#: minutes.
SIGN_IN_LINE_DEFAULT_MAX_WAIT_MS: Final = 10 * 60_000
#: The longest one sleep lasts while ``should_stop`` is watched, in seconds.
_STOP_CHECK_S: Final = 0.1


class SignInLineStopped(CrowdyError):
    """``should_stop`` answered true: the wait in the sign-in line was ended by its caller."""

    def __init__(self) -> None:
        super().__init__("the wait in the sign-in line was stopped")


@dataclass(frozen=True, slots=True)
class SignInLineTry:
    """What one try of the sign-in is given (:func:`wait_in_sign_in_line`). Its repr never
    shows the ticket."""

    #: The ticket to send with this try as ``queue_ticket``, or ``None`` on the first try and
    #: whenever the platform has handed none.
    queue_ticket: str | None
    #: For ``sign_in_with_minecraft``: whether this try needs a new server id from
    #: ``portal.minecraft_challenge``. ``True`` on the first try and whenever the last refusal
    #: said so; ``False`` when the platform said the server id already sent is still good.
    #: Other sign-ins ignore it.
    new_challenge: bool
    #: 1 for the first try, 2 for the second, and so on.
    attempt: int

    def __repr__(self) -> str:
        held = "None" if self.queue_ticket is None else f"<{len(self.queue_ticket)} characters>"
        return (
            f"SignInLineTry(queue_ticket={held}, new_challenge={self.new_challenge}, "
            f"attempt={self.attempt})"
        )


@dataclass(frozen=True, slots=True)
class SignInLinePlace:
    """What ``on_place`` is told each time the platform says the sign-in must wait."""

    #: How many sign-ins are ahead, or ``None`` when the platform is busy and named no place.
    place: int | None
    #: The wait until the sign-in's turn, in milliseconds, estimated now; ``None`` with no
    #: place.
    estimated_wait_ms: float | None
    #: Which line holds the sign-in, or ``None`` when the platform does not say.
    line: str | None
    #: How long the helper now waits before the next try, in milliseconds.
    retry_after_ms: float
    #: The try that was refused: 1 for the first.
    attempt: int


def _now_ms() -> float:
    return time.monotonic() * 1000.0


def _spread() -> float:
    return random.random()


async def wait_in_sign_in_line[T](
    sign_in: Callable[[SignInLineTry], Awaitable[T]],
    *,
    on_place: Callable[[SignInLinePlace], Awaitable[None] | None] | None = None,
    max_wait_ms: float = SIGN_IN_LINE_DEFAULT_MAX_WAIT_MS,
    should_stop: Callable[[], bool] | None = None,
) -> T:
    """Sign a player in, waiting in the sign-in line for as long as the platform asks.

    ``sign_in`` makes ONE try of your sign-in and is called again after each wait:
    ``portal.exchange_managed_player_assertion``, ``portal.sign_in_with_minecraft``, or an
    organization's server's own ``mintManagedPlayerToken`` request. Pass the try's
    ``queue_ticket`` on to it. The helper:

    - returns what ``sign_in`` returns, as soon as a try succeeds;
    - on a refusal that carries a place (:func:`crowdypy.errors.sign_in_queue_of`), tells
      ``on_place``, waits the time the platform asked, and tries again with the ticket of
      that refusal;
    - on a ``PLATFORM_BUSY`` with no place (a full line, or the line switched off), tells
      ``on_place`` with ``place`` ``None``, waits the same way (about one second when no wait
      was named), and tries again;
    - raises any other error as it is, at once: a refusal for the sign-in's own reason
      (``ASSERTION_REJECTED``, the player gate's, ``RATE_LIMITED``) is not waited on.

    **How long it waits on one answer:** what the platform asked, never less than
    :data:`SIGN_IN_LINE_MIN_WAIT_MS` (200 ms) and never more than 30 seconds. The platform's
    longest hints are about 33 seconds, so a try can come back up to 3 seconds before the
    platform asked; that try is told to wait again and keeps its place.

    ``on_place`` may be a coroutine function: it is awaited, and an exception it raises ends
    the wait and is the caller's. ``max_wait_ms`` is the longest to wait in all: when the next
    wait would pass it, the last busy refusal is raised, so the caller still reads the place
    from it. A try in flight is not cut short: it ends by its own timeout.

    **To end the wait:** cancel the task (the async form), or give ``should_stop``, a
    function the helper asks before each try, after each try, and every 100 ms of a wait.
    When it answers true the helper raises :class:`SignInLineStopped`, and ``on_place`` is
    not called again. The blocking form (``crowdypy.sync``) has only ``should_stop``.

    It keeps one ticket, the newest, and gives it to no other sign-in. Start one call for
    each player.
    """
    limit = max_wait_ms if max_wait_ms >= 0 else SIGN_IN_LINE_DEFAULT_MAX_WAIT_MS
    started = _now_ms()
    queue_ticket: str | None = None
    new_challenge = True
    attempt = 0
    while True:
        attempt += 1
        if should_stop is not None and should_stop():
            raise SignInLineStopped
        try:
            return await sign_in(SignInLineTry(queue_ticket, new_challenge, attempt))
        except CrowdyError as refusal:
            waiting = sign_in_queue_of(refusal)
            busy = waiting if waiting is not None else platform_busy_of(refusal)
            # Anything but "busy" is the sign-in's own answer.
            if busy is None:
                raise
            if should_stop is not None and should_stop():
                raise SignInLineStopped from None
            # What the platform asked, 30 seconds at most; a little over a second when it
            # named no wait; and never under the floor, so no answer can make this loop spin.
            asked = retry_wait_ms(busy.retry_after_ms)
            wait_ms = max(
                float(SIGN_IN_LINE_MIN_WAIT_MS),
                asked
                if asked > 0
                else float(round(SIGN_IN_LINE_DEFAULT_WAIT_MS * (1 + _spread() / 10))),
            )
            if _now_ms() - started + wait_ms > limit:
                raise
        if waiting is not None:
            queue_ticket = waiting.ticket
            # A Minecraft sign-in is told whether its server id is still good; anything else,
            # and a refusal that does not say, asks for a new one, which is always right.
            new_challenge = True if waiting.new_challenge is None else waiting.new_challenge
        else:
            new_challenge = True
        if on_place is not None:
            await settle(
                on_place(
                    SignInLinePlace(
                        place=waiting.place if waiting is not None else None,
                        estimated_wait_ms=waiting.estimated_wait_ms
                        if waiting is not None
                        else None,
                        line=waiting.line if waiting is not None else None,
                        retry_after_ms=wait_ms,
                        attempt=attempt,
                    )
                )
            )
        if should_stop is None:
            await sleep(wait_ms / 1000.0)
        else:
            # In slices, so that a stop ends the wait.
            left = wait_ms / 1000.0
            while left > 0:
                if should_stop():
                    raise SignInLineStopped
                await sleep(min(left, _STOP_CHECK_S))
                left -= _STOP_CHECK_S
            if should_stop():
                raise SignInLineStopped
