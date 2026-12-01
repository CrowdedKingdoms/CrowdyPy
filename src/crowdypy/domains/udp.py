"""Native UDP replication for one game client (``client.udp``).

CrowdyJS's ``client.udp`` sends through a server-side proxy because a page cannot open a UDP
socket. CrowdyPy's is CrowdyCPP's native client: the same methods (snake_case), signed
datagrams straight to the replication server the Game API assigns, notifications drained in
batches. Defaults per message type are CrowdyJS's: actor updates replicate 8 chunks with
exponential decay, voxel, text and event messages 8 chunks with none, audio and video 1.

Payloads are bytes, not base64. Sends return the message's sequence number (0-255); the
``*_and_wait`` forms wait for its echo (only actor and voxel updates echo) or a server error
naming it, as in CrowdyJS. As there, the first awaited send of a session (the first connect,
and every reassignment: a move, ``COMMAND_RECONNECT``, the watchdog) is retried once with a
fresh sequence when it is refused ``UNAUTHORIZED`` or, for the actor and voxel updates the
server echoes, when it times out: how a realtime server older than v0.42.0 answers a session's
first message. Audio, text and events have no echo and succeed by timing out, so their
timeout is never retried. An actor or voxel update still waiting when the connection is
reassigned is resent as soon as the new session is connected, rather than at its timeout: its
echo went to the session it left. That is the send's one retry.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import TYPE_CHECKING, Any, NamedTuple

from crowdypy._dropped_read import got_no_answer
from crowdypy.domains.portal import AppTokenResponse, CurrentServer
from crowdypy.errors import CrowdyError, CrowdyRealtimeError, CrowdyReplicationError
from crowdypy.replication import (
    HANDLER_NAMES,
    KEEP_SPEAKERS,
    Assignment,
    AsyncReplicationConnection,
    ConnState,
    KeepSpeakers,
    Notification,
    TokenMaterial,
    _SessionChanged,
    token_material,
)
from crowdypy.wire import DecayRate

if TYPE_CHECKING:
    from crowdypy.client import AsyncCrowdyClient

__all__ = ["ConnectionStatus", "UdpAPI"]

_LIVE = (ConnState.CONNECTING, ConnState.CONNECTED, ConnState.RECONNECTING)


class ConnectionStatus(NamedTuple):
    """Where the connection stands, and the server it uses when it has one."""

    connected: bool
    state: ConnState
    server_ip4: str | None = None
    server_ip6: str | None = None
    server_client_port: int | None = None


class _GameSessionProvider:
    """Assignment and refresh through the game client's own Game API calls."""

    def __init__(self, client: AsyncCrowdyClient, app_id: str) -> None:
        self._client = client
        self._app_id = app_id

    async def assign_server(self) -> Assignment:
        asked_at = self._client.graphql_endpoint
        try:
            return await self._assign_once()
        except CrowdyError as error:
            # AN ANSWERED REFUSAL IS RAISED AS IT IS (0.42.0; CrowdyCPP 0.96.0 has the same
            # rule). Until then every failed assignment asked the discovery origin and, when
            # that moved the client, asked for a server again at once, which sent a wave of
            # joins the platform had told to wait (PLATFORM_BUSY, with its retryAfterMs)
            # straight back. The API that answered is there. Its refusal (a code, a wait, an
            # HTTP status, an answer that names no server) goes to the connection
            # (``last_assignment_failure()``), and whoever connects again waits what it
            # names. A WRONG_DATACENTER answer never arrives here as a refusal: the transport
            # follows it and asks once more before it raises.
            if not got_no_answer(error):
                raise
            # No answer at all often means the instance the client is pinned to went away;
            # only a move can recover from that. The request path counts unanswered requests
            # too, and may have moved the client already when this one was the last of its
            # count: then the discovery origin has been asked, and the retry goes where the
            # client moved.
            moved = self._client.graphql_endpoint != asked_at
            if not moved and not await self._client.rediscover_endpoint(self._app_id):
                raise
            return await self._assign_once()

    async def _assign_once(self) -> Assignment:
        server = await self._client.server_status.server_with_least_clients()
        if (
            not server
            or not server.get("clientPort")
            or not (server.get("ip4") or server.get("ip6"))
        ):
            raise CrowdyReplicationError("no replication server was assigned", code="Rejected")
        return Assignment(
            server.get("ip4") or "", server.get("ip6") or "", int(server["clientPort"])
        )

    async def refresh_token(self, current: Assignment | None) -> TokenMaterial:
        # Naming the server the client is on gets the new token installed there, so the
        # connection keeps its socket instead of being placed again.
        server = (
            CurrentServer(ip4=current.ip4, client_port=current.client_port)
            if current is not None and current.ip4 and current.client_port > 0
            else None
        )
        token = await self._client.portal.refresh(server)
        self._client.app_token = token
        return token_material(token, current)


class UdpAPI:
    def __init__(self, client: AsyncCrowdyClient) -> None:
        self._client = client
        self._connection: AsyncReplicationConnection | None = None
        self._subscriptions: list[Mapping[str, Callable[..., Any]]] = []
        #: How many times :meth:`connect` opened a connection; with the connection's own
        #: reassignment count it names the current session.
        self._generation = 0
        #: The session of the last awaited send that was answered.
        self._confirmed: tuple[int, int] | None = None
        #: The last :meth:`set_own_media_echo`; a connection made later starts with it.
        self._own_media_echo = False
        #: The speaker lists :meth:`set_speakers` last set (None: everyone in range); a
        #: connection made later starts with them.
        self._speakers: dict[str, list[str] | None] = {"voice": None, "video": None}

    @property
    def connection(self) -> AsyncReplicationConnection | None:
        """The native connection, once :meth:`connect` made one: batches, stats, batch sends."""
        return self._connection

    async def connect(
        self, app_token: AppTokenResponse | None = None, **options: Any
    ) -> ConnectionStatus:
        """Assign a replication server and open the socket. Idempotent while connected.

        ``app_token`` is the minted (or refreshed) token for the app; without it the client's
        :attr:`~crowdypy.AsyncCrowdyClient.app_token` is used. ``options`` tune the native
        connection (``bundle_window_ms``, ``ring_capacity``, ``manual_pump``, ...).
        ``own_media_echo=True`` asks the server for this player's own spatial voice and video
        back, which from replication server v0.48.0 a speaker is not otherwise sent.
        """
        if self._connection is not None and self._connection.state in _LIVE:
            return await self.connection_status()
        token = app_token or self._client.app_token
        if token is None:
            raise CrowdyReplicationError(
                "connect needs the app token: pass the AppTokenResponse from "
                "portal.mint_app_token, or call client.set_app_token() first",
                code="NotConnected",
            )
        if app_token is not None:
            self._client.set_app_token(app_token)
        if self._connection is None or options:
            if self._connection is not None:
                await self._connection.close()
            self._own_media_echo = bool(options.get("own_media_echo", self._own_media_echo))
            self._connection = AsyncReplicationConnection(
                _GameSessionProvider(self._client, token.app_id),
                token_material(token),
                app_id=token.app_id,
                subscriptions=self._subscriptions,
                **{**options, "own_media_echo": self._own_media_echo},
            )
            listed = {kind: names for kind, names in self._speakers.items() if names is not None}
            if listed:
                self._connection.set_speakers(**listed)
        else:
            self._connection.set_token(token_material(token))
        self._generation += 1
        await self._connection.connect()
        return await self.connection_status()

    async def disconnect(self) -> bool:
        """Close the socket and release the connection; subscriptions are kept for the next one."""
        connection, self._connection = self._connection, None
        if connection is not None:
            await connection.close()
        return True

    async def connection_status(self) -> ConnectionStatus:
        connection = self._connection
        if connection is None:
            return ConnectionStatus(False, ConnState.IDLE)
        state = connection.state
        if state not in _LIVE:
            return ConnectionStatus(False, state)
        server = connection.assignment()
        return ConnectionStatus(
            state == ConnState.CONNECTED,
            state,
            server.ip4 or None,
            server.ip6 or None,
            server.client_port or None,
        )

    def flush_sends(self) -> None:
        """Put the pending bundle on the wire now (at the end of a frame)."""
        if self._connection is not None:
            self._connection.flush_sends()

    def set_own_media_echo(self, on: bool) -> None:
        """Start or stop asking for this player's own spatial voice and video, which from
        replication server v0.48.0 a speaker is not sent otherwise: on for a microphone or
        camera check, off after it. A change is advertised at once on a live connection, and
        a connection made later starts with it."""
        self._own_media_echo = on
        if self._connection is not None:
            self._connection.set_own_media_echo(on)

    def set_speakers(
        self,
        *,
        voice: Sequence[str] | KeepSpeakers | None = KEEP_SPEAKERS,
        video: Sequence[str] | KeepSpeakers | None = KEEP_SPEAKERS,
    ) -> None:
        """The speakers whose spatial voice and webcam video this player receives (replication
        server v0.49.0). Per kind: a list of actor uuids receives only those (none when empty),
        ``None`` everyone in range again, and a kind left out stays as it is. Streams a list
        leaves out are neither sent nor billed. A list names at most the app's
        ``gameClientBootstrap.maxVoiceSpeakers`` / ``maxVideoSpeakers`` (32 at most); the server
        refuses a longer one INVALID_REQUEST and keeps the list it had. A connection made later
        starts with the lists."""
        for kind, names in (("voice", voice), ("video", video)):
            if not isinstance(names, KeepSpeakers):
                self._speakers[kind] = None if names is None else [str(n) for n in names]
        if self._connection is not None:
            self._connection.set_speakers(voice=voice, video=video)

    async def wait_for_in_flight_actor_updates(self) -> None:
        """Native sends complete when they return; this only flushes the pending bundle."""
        self.flush_sends()

    def subscribe(self, handlers: Mapping[str, Callable[..., Any]]) -> Callable[[], None]:
        """Call ``handlers[name](notification)`` per event (names in
        :data:`crowdypy.replication.HANDLER_NAMES`); kept across reconnects. Returns the
        unsubscribe function. On a hot path read ``connection.batches()`` instead."""
        unknown = set(handlers) - HANDLER_NAMES
        if unknown:
            raise ValueError(f"unknown handler name(s): {', '.join(sorted(unknown))}")
        entry = dict(handlers)
        self._subscriptions.append(entry)

        def unsubscribe() -> None:
            if entry in self._subscriptions:
                self._subscriptions.remove(entry)

        return unsubscribe

    def _session(self, connection: AsyncReplicationConnection) -> tuple[int, int]:
        return (self._generation, int(connection.stats().get("reconnects", 0)))

    async def _send_and_wait(
        self,
        send: Callable[[AsyncReplicationConnection], int],
        uuid: str,
        timeout: float,
        *,
        echoed: bool,
    ) -> Notification:
        """Send, wait, and retry once: a session's first awaited send, or an echoed send that
        waited across a reassignment (see the module doc). ``send`` allocates a fresh
        sequence each time it is called."""
        connection = self._live()
        session = self._session(connection)
        sent = session  # the session the answered attempt went to
        try:
            try:
                answer = await self._send_once(
                    connection, send, uuid, timeout, end_on_new_session=echoed
                )
            except _SessionChanged:
                sent = self._session(connection)
                answer = await self._send_once(connection, send, uuid, timeout)
            except CrowdyRealtimeError as error:
                if session == self._confirmed or not _first_send_failure(error, echoed):
                    raise
                sent = self._session(connection)
                answer = await self._send_once(connection, send, uuid, timeout)
        except CrowdyRealtimeError as error:
            # A send the server does not echo succeeds by timing out, and that answers
            # for the session as well as an echo would.
            if not echoed and error.code == "UDP_SEQUENCE_TIMEOUT":
                self._confirmed = sent
            raise
        self._confirmed = sent
        return answer

    async def _send_once(
        self,
        connection: AsyncReplicationConnection,
        send: Callable[[AsyncReplicationConnection], int],
        uuid: str,
        timeout: float,
        *,
        end_on_new_session: bool = False,
    ) -> Notification:
        sequence = send(connection)
        connection.flush_sends()
        return await connection._await_sequence(
            sequence, uuid, timeout, end_on_new_session=end_on_new_session
        )

    def _live(self) -> AsyncReplicationConnection:
        connection = self._connection
        if connection is None:
            raise CrowdyReplicationError("call client.udp.connect() first", code="NotConnected")
        return connection

    # ----- sends

    async def send_actor_update(
        self,
        chunk: Sequence[int],
        uuid: str,
        state: Any = b"",
        *,
        distance: int = 8,
        decay: int = DecayRate.EXPONENTIAL,
    ) -> int:
        return self._live().send_actor_update(chunk, uuid, state, distance=distance, decay=decay)

    async def send_actor_update_and_wait(
        self,
        chunk: Sequence[int],
        uuid: str,
        state: Any = b"",
        *,
        distance: int = 8,
        decay: int = DecayRate.EXPONENTIAL,
        timeout: float = 5.0,
    ) -> Notification:
        return await self._send_and_wait(
            lambda c: c.send_actor_update(chunk, uuid, state, distance=distance, decay=decay),
            uuid,
            timeout,
            echoed=True,
        )

    async def send_voxel_update(
        self,
        chunk: Sequence[int],
        uuid: str,
        voxel: Sequence[int],
        voxel_type: int,
        voxel_state: Any = b"",
        *,
        distance: int = 8,
        decay: int = DecayRate.NONE,
    ) -> int:
        """One voxel edit: the position and type are the app's signed 16-bit values and the
        state is at most 1,024 bytes (``InvalidArgument`` otherwise, nothing sent). The server
        echoes every accepted edit to its sender as a ``voxel_update``."""
        return self._live().send_voxel_update(
            chunk, uuid, voxel, voxel_type, voxel_state, distance=distance, decay=decay
        )

    async def send_voxel_update_and_wait(
        self,
        chunk: Sequence[int],
        uuid: str,
        voxel: Sequence[int],
        voxel_type: int,
        voxel_state: Any = b"",
        *,
        distance: int = 8,
        decay: int = DecayRate.NONE,
        timeout: float = 5.0,
    ) -> Notification:
        return await self._send_and_wait(
            lambda c: c.send_voxel_update(
                chunk, uuid, voxel, voxel_type, voxel_state, distance=distance, decay=decay
            ),
            uuid,
            timeout,
            echoed=True,
        )

    async def send_audio_packet(
        self,
        chunk: Sequence[int],
        uuid: str,
        audio: Any,
        *,
        distance: int = 1,
        decay: int = DecayRate.NONE,
    ) -> int:
        return self._live().send_audio_packet(chunk, uuid, audio, distance=distance, decay=decay)

    async def send_audio_packet_and_wait(
        self,
        chunk: Sequence[int],
        uuid: str,
        audio: Any,
        *,
        distance: int = 1,
        decay: int = DecayRate.NONE,
        timeout: float = 5.0,
    ) -> Notification:
        """Audio is never echoed: this surfaces a server error inline, and otherwise times out
        (``UDP_SEQUENCE_TIMEOUT``), as in CrowdyJS."""
        return await self._send_and_wait(
            lambda c: c.send_audio_packet(chunk, uuid, audio, distance=distance, decay=decay),
            uuid,
            timeout,
            echoed=False,
        )

    async def send_video_packet(
        self,
        chunk: Sequence[int],
        uuid: str,
        fragment: Any,
        *,
        distance: int = 1,
        decay: int = DecayRate.NONE,
    ) -> int:
        return self._live().send_video_packet(chunk, uuid, fragment, distance=distance, decay=decay)

    async def send_video_frame(
        self,
        chunk: Sequence[int],
        uuid: str,
        frame: Any,
        frame_id: int,
        *,
        codec: int = 0,
        distance: int = 1,
        decay: int = DecayRate.NONE,
    ) -> int:
        """Fragment one encoded frame and send every fragment; returns how many were sent."""
        return self._live().send_video_frame(
            chunk, uuid, frame, frame_id, codec=codec, distance=distance, decay=decay
        )

    async def send_text_packet(
        self,
        chunk: Sequence[int],
        uuid: str,
        text: str | bytes,
        *,
        distance: int = 8,
        decay: int = DecayRate.NONE,
    ) -> int:
        """Proximity text. Needs the player's ``use_text_chat`` for the app (Game API v2.55.0);
        without it the server answers ``UNAUTHORIZED`` for the returned sequence."""
        return self._live().send_text_packet(chunk, uuid, text, distance=distance, decay=decay)

    async def send_text_packet_and_wait(
        self,
        chunk: Sequence[int],
        uuid: str,
        text: str | bytes,
        *,
        distance: int = 8,
        decay: int = DecayRate.NONE,
        timeout: float = 5.0,
    ) -> Notification:
        """Text is never echoed: see :meth:`send_audio_packet_and_wait`. Needs
        ``use_text_chat``, as :meth:`send_text_packet` does."""
        return await self._send_and_wait(
            lambda c: c.send_text_packet(chunk, uuid, text, distance=distance, decay=decay),
            uuid,
            timeout,
            echoed=False,
        )

    async def send_client_event(
        self,
        chunk: Sequence[int],
        uuid: str,
        event_type: int,
        state: Any = b"",
        *,
        distance: int = 8,
        decay: int = DecayRate.NONE,
    ) -> int:
        return self._live().send_client_event(
            chunk, uuid, event_type, state, distance=distance, decay=decay
        )

    async def send_client_event_and_wait(
        self,
        chunk: Sequence[int],
        uuid: str,
        event_type: int,
        state: Any = b"",
        *,
        distance: int = 8,
        decay: int = DecayRate.NONE,
        timeout: float = 5.0,
    ) -> Notification:
        """Events are never echoed: see :meth:`send_audio_packet_and_wait`."""
        return await self._send_and_wait(
            lambda c: c.send_client_event(
                chunk, uuid, event_type, state, distance=distance, decay=decay
            ),
            uuid,
            timeout,
            echoed=False,
        )

    async def send_generic_spatial(
        self,
        chunk: Sequence[int],
        uuid: str,
        payload: Any,
        *,
        distance: int = 8,
        decay: int = DecayRate.NONE,
    ) -> int:
        """An app-defined spatial message (opcode 140): the server fans it out to the actors
        near ``chunk`` without reading ``payload`` (at most ``wire.MAX_LONG_SPATIAL_PAYLOAD``,
        1,123 bytes), and they receive it as ``generic_spatial``. CrowdyJS's
        ``udp.sendGenericSpatial`` (18.15.0) and CrowdyCPP's ``Connection::sendGenericSpatial``."""
        return self._live().send_generic_spatial(
            chunk, uuid, payload, distance=distance, decay=decay
        )

    async def send_single_actor_message(self, chunk: Sequence[int], uuid: str, payload: Any) -> int:
        """A direct message to one actor: ``chunk`` and ``uuid`` address the TARGET. Not echoed.
        Needs the player's ``use_direct_messages`` for the app (Game API v2.55.0); without it
        the server answers ``UNAUTHORIZED`` for the returned sequence."""
        return self._live().send_single_actor_message(chunk, uuid, payload)

    async def send_channel_message(self, channel_id: str | int, uuid: str, payload: Any) -> int:
        """Publish to a channel (needs membership and ``send_messages``, and from Game API
        v2.55.0 the player's ``use_text_chat`` for the channel's app; ``UNAUTHORIZED``
        otherwise)."""
        return self._live().send_channel_message(channel_id, uuid, payload)

    async def send_channel_audio(self, channel_id: str | int, uuid: str, payload: Any) -> int:
        """Send audio to a channel: every active member receives it wherever they are, as a
        ``channel_audio`` notification (party or guild voice). ``payload`` is at most 1,024
        bytes, typically one :class:`crowdypy.media.VoicePacketizer` packet. Needs the
        channel's ``send_voice`` (``members_can_speak`` on creation gives the member role it)
        and the player's ``use_voice_chat``; without either the server answers
        ``UNAUTHORIZED`` for the returned sequence. The sender gets no echo. Every member's
        downlink is billed as egress, so keep voice channels small."""
        return self._live().send_channel_audio(channel_id, uuid, payload)

    async def send_ranged_channel_message(
        self,
        channel_id: str | int,
        uuid: str,
        payload: Any,
        *,
        chunk: Sequence[int],
        max_distance: int,
    ) -> int:
        """Publish to a channel, delivered only to members whose own actor is within
        ``max_distance`` chunks of ``chunk``: straight-line distance between chunk
        coordinates, inclusive (``max_distance`` 0 reaches only the origin chunk). The same
        rights as :meth:`send_channel_message` (``send_messages`` and ``use_text_chat``);
        members receive an ordinary
        ``channel_message``. Members with no actor of their own, and the sender, are never
        reached."""
        return self._live().send_ranged_channel_message(
            channel_id, uuid, payload, chunk, max_distance
        )


def _first_send_failure(error: CrowdyRealtimeError, echoed: bool) -> bool:
    """How a session's first message fails on a realtime server that does not hold it."""
    return error.code == "UNAUTHORIZED" or (echoed and error.code == "UDP_SEQUENCE_TIMEOUT")
