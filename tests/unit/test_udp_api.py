"""``client.udp``: the native connection behind CrowdyJS's UdpAPI names, with the Game API
mocked and a fake replication server on 127.0.0.1."""

from __future__ import annotations

import asyncio
import socket
import threading
import time
from collections.abc import Callable, Iterator
from typing import Any

import httpx
import pytest

from crowdypy import media, wire
from crowdypy.client import AsyncCrowdyClient
from crowdypy.datacenter_redirect import DatacenterMove
from crowdypy.domains.portal import AppTokenResponse
from crowdypy.errors import (
    ApiFailure,
    CrowdyGraphQLError,
    CrowdyReplicationError,
    retry_wait_ms,
)
from crowdypy.rediscover import Endpoint
from crowdypy.replication import ConnState
from crowdypy.sync import CrowdyClient
from crowdypy.wire import DecayRate, MessageType

TOKEN = "t" * 64
FRESH = "f" * 64
ME = "a" * 32
OPTIONS = {"session_ready_wait_ms": 0, "advertise_capabilities": False, "bundle_window_ms": 0}


def app_token(token: str = TOKEN) -> AppTokenResponse:
    return AppTokenResponse(
        token=token, game_token_id="42", app_id="7", expires_at="2099-01-01T00:00:00Z"
    )


class World:
    """The Game API (GraphQL over httpx's mock transport) and one replication server."""

    def __init__(self) -> None:
        self.udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.udp.bind(("127.0.0.1", 0))
        self.udp.settimeout(3.0)
        self.port = self.udp.getsockname()[1]
        self.calls: list[tuple[str, str]] = []
        self.lock = threading.Lock()
        self.pending: list[wire.LongSpatialMessage] = []
        self.channel: list[bytes] = []
        self.audio: list[bytes] = []
        self.client: Any = None
        #: While set, the Application API refuses the server assignment with these extensions.
        self.refusal: dict[str, Any] | None = None
        #: While set, the Application API refuses a refresh with these extensions.
        self.refresh_refusal: dict[str, Any] | None = None
        #: The address a refresh's answer names (``applicationApiUrl``).
        self.refresh_url: str | None = None
        #: Whether a refresh that names its server is answered as installed there.
        self.authorize_on_server = False

    def handle(self, request: httpx.Request) -> httpx.Response:
        body = httpx.Request("POST", "http://x", content=request.content).read()
        import json

        payload = json.loads(body)
        name = payload.get("operationName") or ""
        with self.lock:
            self.calls.append((name, request.headers.get("authorization", "")))
        if name == "ServerWithLeastClients" and self.refusal is not None:
            error = {"message": "the platform is busy", "extensions": self.refusal}
            return httpx.Response(200, json={"errors": [error]})
        if name == "ServerWithLeastClients":
            data = {
                "serverWithLeastClients": {"ip4": "127.0.0.1", "ip6": None, "clientPort": self.port}
            }
        elif name.startswith("RefreshAppToken") and self.refresh_refusal is not None:
            error = {"message": "refused", "extensions": self.refresh_refusal}
            return httpx.Response(200, json={"errors": [error]})
        elif name.startswith("RefreshAppToken"):
            server = (payload.get("variables") or {}).get("currentServer")
            data = {
                "refreshAppToken": {
                    "token": FRESH, "gameTokenId": "43", "appId": "7",
                    "expiresAt": "2099-01-01T00:00:00Z",
                    "authorizedServer": server if self.authorize_on_server else None,
                    "applicationApiUrl": self.refresh_url,
                }
            }  # fmt: skip
        else:
            data = {}
        return httpx.Response(200, json={"data": data})

    def count(self, name: str) -> int:
        with self.lock:
            return sum(1 for n, _ in self.calls if n.startswith(name))

    def pump_once(self) -> None:
        """Read one datagram: bundles unpacked, channel messages kept apart, heartbeats skipped."""
        data, self.client = self.udp.recvfrom(2048)
        for message in wire.split_datagram(data):
            if message[0] == MessageType.CHANNEL_MESSAGE_REQUEST:
                self.channel.append(message)
                continue
            if message[0] == MessageType.CHANNEL_AUDIO_REQUEST:
                self.audio.append(message)
                continue
            parsed = wire.parse_long_spatial(message)
            if parsed.type != MessageType.CLIENT_ACTOR_HEARTBEAT:
                self.pending.append(parsed)

    def recv(self) -> wire.LongSpatialMessage:
        """The next spatial message the client sent."""
        while not self.pending:
            self.pump_once()
        return self.pending.pop(0)

    def echo(self, sent: wire.LongSpatialMessage, token: str = TOKEN) -> None:
        """Answer a send with its notification, as the server's fan-out includes the sender."""
        kind = {
            MessageType.ACTOR_UPDATE_REQUEST: MessageType.ACTOR_UPDATE_NOTIFICATION,
            MessageType.VOXEL_UPDATE_REQUEST: MessageType.VOXEL_UPDATE_NOTIFICATION,
        }[MessageType(sent.type)]
        self.udp.sendto(
            wire.encode_long_spatial(
                token, kind, sent.app_id, sent.chunk, sent.uuid, sent.payload,
                distance=sent.distance, game_token_id=1_700_000_000_000, sequence=sent.sequence,
            ),
            self.client,
        )  # fmt: skip

    def close(self) -> None:
        self.udp.close()


@pytest.fixture
def world() -> Iterator[World]:
    fake = World()
    yield fake
    fake.close()


def async_client(world: World) -> AsyncCrowdyClient:
    return AsyncCrowdyClient(
        http_url="https://ck.example.test",
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(world.handle)),
    )


async def until(condition: Callable[[], bool], timeout: float = 3.0) -> None:
    deadline = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < deadline, "condition not met in time"
        await asyncio.sleep(0.01)


async def test_connect_assigns_through_the_game_api_and_sends_with_defaults(world: World) -> None:
    client = async_client(world)
    status = await client.udp.connect(app_token(), **OPTIONS)
    assert status.server_ip4 == "127.0.0.1"
    assert status.server_client_port == world.port
    assert world.calls[0] == ("ServerWithLeastClients", f"Bearer {TOKEN}")
    assert client.get_token() == TOKEN
    await until(
        lambda: (
            client.udp.connection is not None and client.udp.connection.state == ConnState.CONNECTED
        )
    )
    assert (await client.udp.connection_status()).connected

    await client.udp.send_actor_update((1, 2, 3), ME, b"pose")
    client.udp.flush_sends()
    actor = await asyncio.to_thread(world.recv)
    assert (actor.type, actor.distance, actor.decay) == (
        MessageType.ACTOR_UPDATE_REQUEST,
        8,
        DecayRate.EXPONENTIAL,
    )

    await client.udp.send_text_packet((1, 2, 3), ME, "hi")
    await client.udp.send_voxel_update((1, 2, 3), ME, (1, 2, 3), 9)
    client.udp.flush_sends()
    text = await asyncio.to_thread(world.recv)
    voxel = await asyncio.to_thread(world.recv)
    assert (text.type, text.distance, text.decay, text.payload) == (
        MessageType.CLIENT_TEXT_PACKET,
        8,
        0,
        b"hi",
    )
    assert (voxel.type, voxel.distance, voxel.decay) == (MessageType.VOXEL_UPDATE_REQUEST, 8, 0)
    await client.aclose()
    assert client.udp.connection is None


async def test_connect_without_an_app_token_says_what_it_needs(world: World) -> None:
    client = async_client(world)
    with pytest.raises(CrowdyReplicationError, match="app token"):
        await client.udp.connect()
    with pytest.raises(CrowdyReplicationError) as caught:
        await client.udp.send_actor_update((0, 0, 0), ME)
    assert caught.value.code == "NotConnected"


async def test_a_refused_assignment_says_why_on_the_error_connect_raises(world: World) -> None:
    # CrowdyCPP 0.95.0's GameSession::failure: PLATFORM_BUSY means wait and connect again.
    client = async_client(world)
    world.refusal = {"code": "PLATFORM_BUSY", "retryAfterMs": 500}
    with pytest.raises(CrowdyReplicationError) as refused:
        await client.udp.connect(app_token(), **OPTIONS)
    failure = refused.value.failure
    assert failure == ApiFailure("Rejected", "PLATFORM_BUSY", 500, "the platform is busy")
    assert failure is not None
    assert failure.platform_busy()
    connection = client.udp.connection
    assert connection is not None
    assert connection.last_assignment_failure() == failure

    world.refusal = None
    await asyncio.sleep(retry_wait_ms(failure.retry_after_ms) / 1000)
    status = await client.udp.connect()
    assert status.state in (ConnState.CONNECTING, ConnState.CONNECTED)
    assert not connection.last_assignment_failure().failed()
    await client.udp.disconnect()
    await client.aclose()


async def test_an_answered_refusal_is_raised_with_no_re_discovery(world: World) -> None:
    # A refusal is an answer: the instance has not gone away. So the assignment is asked
    # once, and the discovery origin is not asked at all, whatever the refusal's code.
    # Whoever connects again after PLATFORM_BUSY waits ``failure.retry_after_ms`` first.
    asked: list[str | None] = []

    async def rediscover(app_id: str | None) -> Endpoint | None:
        asked.append(app_id)
        return Endpoint("https://ck-2.example.test", None)

    client = AsyncCrowdyClient(
        http_url="https://ck.example.test",
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(world.handle)),
        rediscover=rediscover,
    )
    world.refusal = {"code": "PLATFORM_BUSY", "retryAfterMs": 60_000}
    with pytest.raises(CrowdyReplicationError) as refused:
        await client.udp.connect(app_token(), **OPTIONS)
    assert refused.value.failure is not None
    assert refused.value.failure.platform_busy()
    assert refused.value.failure.retry_after_ms == 30_000  # the hint, 30 seconds at most
    assert world.count("ServerWithLeastClients") == 1

    for code in ("INTERNAL_SERVER_ERROR", "NO_LOCAL_BUDDY", "FORBIDDEN"):
        world.refusal = {"code": code}
        with pytest.raises(CrowdyReplicationError) as refused:
            await client.udp.connect()
        assert refused.value.failure is not None
        assert refused.value.failure.code == code
    assert world.count("ServerWithLeastClients") == 4
    assert asked == []
    assert client.graphql_endpoint == "https://ck.example.test/graphql"
    await client.udp.disconnect()
    await client.aclose()


async def test_an_assignment_that_got_no_answer_re_discovers_and_asks_again(
    world: World,
) -> None:
    asked: list[str | None] = []

    async def rediscover(app_id: str | None) -> Endpoint | None:
        asked.append(app_id)
        return Endpoint("https://ck-2.example.test", None)

    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.host == "ck.example.test":
            raise httpx.ConnectError("connection refused", request=request)
        return world.handle(request)

    client = AsyncCrowdyClient(
        http_url="https://ck.example.test",
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handle)),
        rediscover=rediscover,
    )
    status = await client.udp.connect(app_token(), **OPTIONS)
    assert status.server_client_port == world.port
    assert asked == ["7"]
    assert client.graphql_endpoint == "https://ck-2.example.test/graphql"
    await client.aclose()


async def test_an_assignment_that_ended_the_request_paths_count_asks_discovery_once(
    world: World,
) -> None:
    # The request path counts unanswered requests and may move the client itself. When the
    # assignment was the last of that count, the discovery origin has been asked already:
    # the assignment is asked again at the new endpoint, and discovery is not asked twice.
    asked: list[str | None] = []

    async def rediscover(app_id: str | None) -> Endpoint | None:
        asked.append(app_id)
        return Endpoint("https://ck-2.example.test", None)

    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.host == "ck.example.test":
            raise httpx.ConnectError("connection refused", request=request)
        return world.handle(request)

    client = AsyncCrowdyClient(
        http_url="https://ck.example.test",
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handle)),
        rediscover=rediscover,
        rediscover_after_failures=1,
    )
    status = await client.udp.connect(app_token(), **OPTIONS)
    assert status.server_client_port == world.port
    assert asked == ["7"]
    assert client.graphql_endpoint == "https://ck-2.example.test/graphql"
    assert world.count("ServerWithLeastClients") == 1  # the one that reached an instance
    await client.aclose()


async def test_a_datacenter_move_reassigns_the_udp_session(world: World) -> None:
    client = async_client(world)
    await client.udp.connect(app_token(), **OPTIONS)
    assert world.count("ServerWithLeastClients") == 1
    assert client.move_to_datacenter(DatacenterMove(game_api_url="https://ck-va.example.test"))
    await until(lambda: world.count("ServerWithLeastClients") == 2)
    await client.aclose()


async def test_a_gameplay_refresh_quiesces_and_resumes_the_connection(world: World) -> None:
    client = async_client(world)
    seen: list[Any] = []
    client.udp.subscribe({"status": seen.append})
    await client.udp.connect(app_token(), **OPTIONS)
    connection = client.udp.connection
    assert connection is not None
    refreshed = await client.refresh_gameplay_token()
    assert refreshed.token == FRESH
    assert client.app_token is refreshed
    assert client.get_token() == FRESH
    assert world.count("RefreshAppToken") == 1
    assert world.count("ServerWithLeastClients") == 2
    assert client.udp.connection is connection  # the same connection, resumed
    await client.udp.send_actor_update((0, 0, 0), ME, b"x")
    client.udp.flush_sends()
    sent = await asyncio.to_thread(world.recv)
    assert sent.epoch_or_token_id == 43  # signed with the fresh token's id
    await until(lambda: ConnState.CONNECTED in [e.state for e in seen])
    await client.aclose()


async def test_a_failed_gameplay_refresh_resumes_the_connection_under_the_token_it_had(
    world: World,
) -> None:
    client = async_client(world)
    await client.udp.connect(app_token(), **OPTIONS)
    connection = client.udp.connection
    assert connection is not None
    world.refresh_refusal = {"code": "LEGAL_ACCEPTANCE_REQUIRED"}
    with pytest.raises(CrowdyGraphQLError) as refused:
        await client.refresh_gameplay_token()
    assert refused.value.code == "LEGAL_ACCEPTANCE_REQUIRED"  # the refresh's own error
    # The token is the one the client held, and the connection is live again under it.
    assert client.get_token() == TOKEN
    assert client.udp.connection is connection
    assert connection.state in (ConnState.CONNECTING, ConnState.CONNECTED)
    assert world.count("ServerWithLeastClients") == 2
    await client.udp.send_actor_update((0, 0, 0), ME, b"x")
    client.udp.flush_sends()
    sent = await asyncio.to_thread(world.recv)
    assert sent.epoch_or_token_id == 42  # signed with the token it had
    await client.aclose()


async def test_a_cancelled_gameplay_refresh_reconnects_nothing(world: World) -> None:
    started = asyncio.Event()
    never = asyncio.Event()

    async def handle(request: httpx.Request) -> httpx.Response:
        if b"RefreshAppToken" in request.content:
            started.set()
            await never.wait()  # the refresh is out, and no answer comes
        return world.handle(request)

    client = AsyncCrowdyClient(
        http_url="https://ck.example.test",
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handle)),
    )
    await client.udp.connect(app_token(), **OPTIONS)
    connection = client.udp.connection
    assert connection is not None
    refresh = asyncio.create_task(client.refresh_gameplay_token())
    await started.wait()
    refresh.cancel()
    with pytest.raises(asyncio.CancelledError):
        await refresh
    # A cancellation is obeyed at once: no assignment was asked for, the connection is left
    # closed, and the client holds the token it had.
    assert world.count("ServerWithLeastClients") == 1
    assert connection.state not in (ConnState.CONNECTING, ConnState.CONNECTED)
    assert client.get_token() == TOKEN
    # The caller opens it again under that token.
    status = await client.udp.connect()
    assert status.state in (ConnState.CONNECTING, ConnState.CONNECTED)
    assert world.count("ServerWithLeastClients") == 2
    await client.aclose()


async def test_a_refresh_that_names_another_address_moves_requests_and_keeps_the_connection(
    world: World,
) -> None:
    client = async_client(world)
    seen: list[Any] = []
    client.udp.subscribe({"status": seen.append})
    status = await client.udp.connect(app_token(), **OPTIONS)
    connection = client.udp.connection
    assert connection is not None
    await until(lambda: ConnState.CONNECTED in [e.state for e in seen])
    states = len(seen)

    # The connection's own refresh names the server it is on, and the answer names the
    # address to use from now on: the instance that answered is about to be removed.
    world.authorize_on_server = True
    world.refresh_url = "https://ck-2.example.test"
    refreshed = await client.portal.refresh(
        {"ip4": status.server_ip4, "clientPort": status.server_client_port}
    )
    assert refreshed.authorized_server is not None

    # Requests moved, with the new token.
    assert client.graphql_endpoint == "https://ck-2.example.test/graphql"
    assert client.get_token() == FRESH
    # The realtime connection is the one it was: nothing closed it, nothing reassigned it,
    # and it still sends.
    assert client.udp.connection is connection
    assert connection.state == ConnState.CONNECTED
    assert world.count("ServerWithLeastClients") == 1
    assert int(connection.stats().get("reconnects", 0)) == 0
    await client.udp.send_actor_update((0, 0, 0), ME, b"x")
    client.udp.flush_sends()
    assert (await asyncio.to_thread(world.recv)).payload == b"x"
    await asyncio.sleep(0.1)
    assert world.count("ServerWithLeastClients") == 1
    assert len(seen) == states, "no status change: the connection was left as it was"
    await client.aclose()


def test_the_blocking_client_has_the_same_udp(world: World) -> None:
    client = CrowdyClient(
        http_url="https://ck.example.test",
        http_client=httpx.Client(transport=httpx.MockTransport(world.handle)),
    )
    status = client.udp.connect(app_token(), **OPTIONS)
    assert status.server_client_port == world.port
    client.udp.send_client_event((4, 5, 6), ME, 3, b"st")
    client.udp.flush_sends()
    event = world.recv()
    assert (event.type, event.chunk, event.distance) == (
        MessageType.CLIENT_EVENT_NOTIFICATION,
        (4, 5, 6),
        8,
    )
    assert (int.from_bytes(event.payload[:2], "little"), event.payload[2:]) == (3, b"st")
    sequence = client.udp.send_channel_audio(9, ME, b"voice")
    client.udp.flush_sends()
    while not world.audio:
        world.pump_once()
    assert (world.audio[0][0], world.audio[0][-1]) == (MessageType.CHANNEL_AUDIO_REQUEST, sequence)
    client.close()


def test_the_blocking_client_has_the_new_calls_as_plain_functions() -> None:
    import inspect

    client = CrowdyClient(http_url="https://ck.example.test")
    for method in (
        client.udp.send_channel_audio,
        client.users.player_profile,
        client.users.player_profiles,
        client.app_access.suspend,
        client.app_access.unsuspend,
        client.app_access.resync_tier_grid_permissions,
        client.exec.restart_type,
    ):
        assert callable(method)
        assert not inspect.iscoroutinefunction(method), method
    client.close()


async def test_grid_sends_check_the_box_then_use_udp(world: World) -> None:
    from crowdypy import GridBox, GridChunk, GridScopeError

    client = async_client(world)
    await client.udp.connect(app_token(), **OPTIONS)
    grid = client.grid("7", "5", GridBox(GridChunk(0, 0, 0), GridChunk(2, 2, 2)))
    with pytest.raises(GridScopeError):
        await grid.send.actor_update((3, 0, 0), ME, b"x")
    await grid.send.actor_update((1, 1, 1), ME, b"x")
    await grid.channels.send("9", ME, b"hi")
    client.udp.flush_sends()
    actor = await asyncio.to_thread(world.recv)
    assert (actor.type, actor.chunk) == (MessageType.ACTOR_UPDATE_REQUEST, (1, 1, 1))
    while not world.channel:  # it may have left in a datagram of its own
        await asyncio.to_thread(world.pump_once)
    assert len(world.channel) == 1
    await client.aclose()


async def test_channel_audio_goes_out_on_udp_and_through_the_grid_scope(world: World) -> None:
    client = async_client(world)
    await client.udp.connect(app_token(), **OPTIONS)
    packet = media.VoicePacketizer(media.VoiceCodec.OPUS, 20).packetize(b"\x01\x02")
    first_sequence = await client.udp.send_channel_audio("9", ME, packet)
    second_sequence = await client.grid("7", "5").channels.send_audio(10, ME, b"raw")
    client.udp.flush_sends()
    while len(world.audio) < 2:
        await asyncio.to_thread(world.pump_once)
    for frame, channel_id, payload, sequence in (
        (world.audio[0], 9, packet, first_sequence),
        (world.audio[1], 10, b"raw", second_sequence),
    ):
        assert frame[0] == MessageType.CHANNEL_AUDIO_REQUEST
        assert int.from_bytes(frame[1:9], "little") == channel_id
        assert frame[9:41] == ME.encode()
        assert frame[43 : 43 + len(payload)] == payload
        assert frame[-1] == sequence
    assert world.channel == []
    await client.aclose()


async def test_a_world_actor_remembers_its_chunk(world: World) -> None:
    client = async_client(world)
    await client.udp.connect(app_token(), **OPTIONS)
    actor = client.world("7").actor(uuid=ME)
    with pytest.raises(ValueError, match="join a chunk"):
        await actor.send_state(b"x")

    joining = asyncio.create_task(actor.join((1, 2, 3), b"hello"))
    sent = await asyncio.to_thread(world.recv)
    assert (sent.chunk, sent.payload, sent.decay) == ((1, 2, 3), b"hello", DecayRate.EXPONENTIAL)
    world.echo(sent)
    echo = await asyncio.wait_for(joining, 3)
    assert (echo.uuid, echo.payload) == (ME, b"hello")
    assert actor.chunk == (1, 2, 3)

    other = "c" * 32
    await actor.send_to_actor(other, b"dm", (4, 5, 6))
    client.udp.flush_sends()
    direct = await asyncio.to_thread(world.recv)
    assert (direct.type, direct.chunk, direct.uuid) == (
        MessageType.SINGLE_ACTOR_MESSAGE,
        (4, 5, 6),
        other.encode(),
    )
    await client.aclose()
