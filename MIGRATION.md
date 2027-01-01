# Migration notes

CrowdyPy is pre-1.0. Within a minor line, patch releases keep source compatibility; each
new minor may change the API. Read the section for every minor you skip.

## 0.47.0

Nothing in your code has to change: 0.47.0 extends `client.agents` with owner readiness, session-only
model provider consent, searchable external-agent app discovery, model discovery, per-agent controller
ACLs (`my_controller_policy`, `set_access_mode`, `grant_controller`, `revoke_controller`, `controllers`,
`controlled_agents`), remote commands and live telemetry (`send_command`, `commands`, `poll_commands`,
`ack_command`, `report_heartbeat`, `live_status`), and per-agent spend caps, usage, and audit events
(`usage`, `set_spend_cap`, `audit_events`); requires Application API v2.109.0. Vendors CrowdyCPP 0.101.0
and pins CrowdyJS 18.47.0.

## 0.46.0

Nothing in your code has to change: 0.46.0 adds AI agent authentication, authorization, and visibility
(`client.agents`, `apps.set_agent_policy`, `managed_players.list(is_agent=...)`, and public `isAgent`
fields; requires Application API v2.108.0). Vendors CrowdyCPP 0.100.0 and pins CrowdyJS 18.46.1.

## 0.45.0

Nothing in your code has to change: 0.45.0 adds calls and changes none, and a program written for 0.44.1
runs as it is, against the same Application API. The vendored core is CrowdyCPP 0.99.0 and the pin is
CrowdyJS 18.45.0.

When more players sign in than the platform can take at that moment, a managed player's sign-in is refused
`PLATFORM_BUSY` with a place in a line, an estimated wait, and a ticket (Application API v2.99.0). A program
that does nothing about it still works: it is told `PLATFORM_BUSY`, as before, and a try without a ticket
keeps its place. What 0.45.0 adds lets a game show the wait:

| New | What it does |
| --- | --- |
| `sign_in_queue_of(error)` | Reads a refused sign-in's `ticket`, `place`, `estimated_wait_ms`, `line`, `retry_after_ms` and `new_challenge`; `None` for any other error. `platform_busy_of` is unchanged |
| `queue_ticket=` on `portal.exchange_managed_player_assertion` and `portal.sign_in_with_minecraft` | Sends the ticket with the next try. Sent only for a string of 1 to 512 characters |
| `portal.sign_in_queue(tickets)` | Up to 1,000 tickets' places in one call, for a server that holds many waiting players |
| `wait_in_sign_in_line(sign_in, ...)`, and `crowdypy.sync.wait_in_sign_in_line` | Tries, reports the place (`on_place`), waits the time the platform asked (200 ms at least, 30 seconds at most), and tries again with the ticket |

- A sign-in that is given no ticket sends exactly what 0.44.1 sent. `sign_in_queue`, and a sign-in that sends a
  ticket, need Application API v2.99.0. Against an older API a sign-in that carried a ticket is refused at
  validation; the SDK drops that refusal, which repeats the request, and sends the sign-in once more without
  the ticket.
- The line is switched on or off for a whole environment. While it is off, no place arrives:
  `sign_in_queue_of` answers `None`, the helper waits on a busy answer as the platform asks, and
  `sign_in_queue` answers every ticket `ready`.
- `sign_in_queue` does not answer a line yet: the published schema has no such field.

## 0.44.1

Nothing in your code changes: no call, argument, type, or default differs from 0.44.0, and it needs the
platform releases 0.44.0 needs. 0.43.0 and 0.44.0 stayed on dev, so this is the first release after 0.42.1 on
test and production: if you come from 0.42.1, read the 0.44.0 and 0.43.0 sections below, which all apply.

- The vendored core is CrowdyCPP 0.98.1 and the pin is CrowdyJS 18.44.1. `schema.gql` is the Application
  API's at v2.100.0 (0.44.0 carried v2.97.0's); the operations are the same documents.
- Receiving is as fast as with 0.43.0 again (`benchmarks/README.md`, "Re-check, 0.44.1").
- The seat-plan fields and the sign-in line's fields that Application API v2.98.0 to v2.100.0 added are in
  the generated inputs and enums and have no wrapper yet: send your own document for them.

## 0.44.0

Refusals that name their player and notices that a carried player changed, for a fleet session on realtime
servers v0.52.0, and what Application API v2.97.0 and ck-exec 0.28.0 add. Vendors CrowdyCPP 0.98.0 and syncs
CrowdyJS 18.44.0's schema and operations. Application API v2.97.0 and ck-exec 0.28.0 are
on dev since December 2, 2026, and realtime servers v0.52.0 since December 3, 2026. Test and
production run realtime servers v0.51.0, Application API v2.96.1, and ck-exec 0.27.0. The release ran live on dev
on December 4, 2026 (57 checks, twice).

**Four calls need a newer server release.** From 0.44.0 `voxels.count`, `usage.app_graphql_operations`,
`exec.instances`, and `exec.status` select fields that Application API v2.97.0 added, so an earlier API refuses
them with HTTP 400 and a GraphQL validation error. Through 0.43.0 `voxels.count` needed v2.95.0 and the other
three an earlier release.
`fleet_sessions.player_changes` and `usage.org_token_operations` are new and need v2.97.0 too. Every other call
stays where it was: `fleet_sessions.read_player` needs nothing newer than the single reads,
`exec.activate_version` and `exec.set_enabled` do not ask for `heldBack`, and `voxels.list_by_distance` asks an
earlier API again without the new field.

**What needs which release:**

| What | Needs |
| --- | --- |
| A refusal that names its player; `player_changed` notices | Realtime servers v0.52.0. An earlier one ignores the request |
| `fleet_sessions.player_changes`, `usage.org_token_operations` | Application API v2.97.0 |
| `voxels.count`, `usage.app_graphql_operations`, `exec.instances`, `exec.status` | Application API v2.97.0, from this release |
| `completeThrough` on `voxels.list_by_distance` | Application API v2.97.0. `None` from an earlier one, and the read still works |
| The fields of a held-back hub, `error.start_failed` | ck-exec 0.28.0 on the hub servers. `None` and never true before it |
| `fleet_sessions.read_player` | The Application API the single reads need |

### What a server that upgrades and touches nothing sees

- **On realtime servers v0.51.0: nothing.** The session's capabilities carry two more bits, which that server
  ignores. Refusals are 3 bytes and no notice is sent.
- **On realtime servers v0.52.0: `send_refused` is called more often.** It reports every verified refusal of a
  player's send, whatever the session's send rate. Through 0.43.0 it reported one only when its sequence number
  could belong to one player. It is also called for a player the session's table no longer holds (`carried`
  false, `user_id` `None`). `not_present` is made on a busy session too.
- **Notices arrive.** With no `player_changed` handler they are counted and dropped.
- **Each refusal is 8 bytes longer and each notice is a datagram.** Both count as data out.
- **`named_refusals=False` and `player_notices=False` restore what 0.43.0 did.**
- **`FleetSendRefused` has four more fields.** Code that compares one with a value it built from four
  arguments now compares `named`, `carried`, `heartbeat`, and `message_type` too.
- **A batch's error row carries two more things.** For a server that reads a `FleetBatch`'s columns: the second
  extra of a `GENERIC_ERROR` row is bits, 1 for a frame that verified and 2 more for a verified refusal that
  names what it was for, so it is 3 where it was 1 on realtime servers v0.52.0. The fourth extra is the player's
  game token id, or 0. `notification.verified` reads the row as before. A send-refused row's fourth extra holds
  `named`, `carried`, `heartbeat`, and the message's type, and a notice is a row of type 61.
- **A redirect is refused.** A client whose `http_client` follows redirects used to follow one. It now raises
  `CrowdyHttpError` with `REDIRECT_NOT_FOLLOWED`.
- **A client whose token cannot travel in a header raises `CrowdyProtocolError`.** It used to raise
  `CrowdyNetworkError`, and three of those in a row started a re-discovery. See [Credentials](#credentials).
- **The socket library's DEBUG lines arrive under `crowdypy.websockets`**, where they arrived under
  `websockets.client`.
- **A hub call refused `START_FAILED` is sent once.** The Game Kit used to send an `Unavailable` call again when
  it carried an action id.

### A refused send names its player (realtime servers v0.52.0)

- **`named_refusals`** (true unless switched off) asks for refusals that name their player, with
  `fleet.set_named_refusals(on)` and the `fleet.named_refusals` property. The session reads both forms of a
  refusal whatever it asked for.
- **`send_refused` is called for every verified refusal that names a player.** `FleetSendRefused` gains
  `named`, `carried`, `heartbeat`, `message_type`, and the properties `unauthorized` and `actor_update`.
- **Carrying again on every `UNAUTHORIZED` loops** in two cases where carrying again changes nothing: an update
  under another player's actor, and a place where the player has no `access`. Carry a player again at most once
  every few seconds, and only when `refused.carried` and `refused.actor_update` are true.
- **The `generic_error` handler's notification** gains `named`, `player_game_token_id`, `names_player`, and
  `sessions_own`. The handler still takes `(notification, verified)`.
- **A refusal that did not verify never names a player.** The session reads the id of a refusal only when the
  frame verified. An unverified 11-byte refusal is handled exactly as the 3 bytes it starts with.
- **A release that names no player** (`fleet.release(0)`) is refused `INVALID_REQUEST` as the session's own
  message. Pass the game token id the player was carried under.
- **Counters:** `named_refusals_received`, `send_refusals_not_carried`, `own_sends_refused`, and
  `send_records_dropped` in `fleet.stats()`. `send_refusals_named` counts every `send_refused` call. The session
  keeps a record of each send for 3 seconds to match a named refusal to it, and never more for one sequence
  number than a session whose players all send at the platform's message budget can reach.

### A notice says a carried player changed (realtime servers v0.52.0)

- **`player_notices`** (true unless switched off) asks for the notices, with `fleet.set_player_notices(on)` and
  the `fleet.player_notices` property.
- **The `player_changed` handler** receives a `FleetPlayerChanged`: `player_game_token_id`, `user_id`, and
  `what`, a `FleetPlayerChangedWhat` with `groups`, `contacts`, `comm`, `app_state`, `raw`, and `flags`. The
  session reads nothing again by itself.
- **A change of contacts, blocks, or communication settings arrives with `contacts` and `comm` both set**, twice,
  two seconds apart. A block notifies both players.
- **App-state changes do not notify today.** When the platform sends them, they will be off by default and
  switched on for each app by its organization. Team and channel notices arrive once the Application API sends
  them. The same handler gets those flags, and your code needs no change then.
- **A notice can be lost.** Keep `fleet_sessions.player_changes` behind it.
- **Counters:** `player_notices_received` and `player_notices_ignored`.
- **`crowdypy.wire`** gains `MessageType.FLEET_PLAYER_CHANGED` (61), `ClientCapability.FLEET_NAMED_REFUSAL` (16)
  and `FLEET_PLAYER_NOTICES` (32), `FleetPlayerChange`, `parse_fleet_refusal`, `parse_fleet_player_changed`,
  `FLEET_REFUSAL_BYTES`, `FLEET_NAMED_REFUSAL_BYTES`, and `FLEET_PLAYER_CHANGED_BYTES`. A batch has the new row
  type `crowdypy.fleet.PLAYER_CHANGED`.

### Application API v2.97.0

- **`fleet_sessions.player_changes(app_id, user_ids, since=None)`** answers `PlayerChanges`: `as_of` and
  `players`, each a `PlayerChange` with `user_id` and four times. It refuses more than 1,000 ids
  (`PLAYER_CHANGES_MAX_USER_IDS`) with `ValueError` before any request. Its `as_of` is 30 seconds behind the
  read, so a read with `since` names again whoever changed in that window: keep each player's four times and
  compare them. A player's presence in the answer is not a change.
- **`fleet_sessions.read_player(app_id, token, what=None)`** reads a player's teams, channels, contacts, blocks,
  and app state, and the communication settings on request, as one request with the player's token. It answers
  a `FleetPlayerRead`. `what` takes a notice's `what` as it is, a mapping, or `FleetPlayerChange` flags.
- **`AsyncGraphQLClient.request` and `query` take `bearer`**: a token for that request alone. The client's own
  token is left as it is, and no later request carries the other.
- **`voxels.list_by_distance` answers `completeThrough`.** Pass it as the next `since`, with no margin of your
  own. It means no more edits will appear dated at or before it. It does not mean that every edit players saw
  before it is stored: an edit made over the realtime path can be stored dated up to 30 seconds after players
  saw it. From an Application API before v2.97.0 it is `None`, and `voxels.complete_through_served` is false.
- **`voxels.count` answers `newestCreatedAt`.**
- **A voxel write, a chunk write, or a rollback that cannot be recorded in time is refused `PLATFORM_BUSY`**, and
  nothing is written. `platform_busy_of` reads it. The SDK does not send a write again by itself.
- **`usage.org_token_operations(org_id, from_, to=, org_token_id=, app_id=, per_minute=)`** answers what an
  organization's servers called with its org tokens. `usage.app_graphql_operations` takes `to`, and each row
  has `calls`.

### ck-exec 0.28.0

- **`exec.instances(app_id, held_back=, node_type=, key=)`** filters the list, and `ExecInstance` gains
  `held_back_since`, `start_failures`, `next_start_at`, `erasures_waiting`, `last_start_fuel`,
  `last_start_fuel_limit`, `last_snapshot_fuel`, `last_snapshot_bytes`, and `fuel_per_call`.
- **`exec.status(app_id).held_back`** is an `ExecHeldBack`: `count`, `erasures_waiting`, and the first few
  `instances`.
- **`CrowdyExecError.start_failed`** is true for an `Unavailable` reply whose message starts `START_FAILED: `
  (`EXEC_START_FAILED`): the hub's own start failed, and the platform is holding it back. Calling again at once
  does not help. `retryable` stays true, as for every `Unavailable`. Nothing in the SDK sends the call again.

### Credentials

- **No redirect is followed.** A request asks for none, whatever the `http_client` it was given does for its
  own requests, and a redirect answer is a `CrowdyHttpError` whose text is `REDIRECT_NOT_FOLLOWED`. A
  subscription's socket and a hub connection follow none either.
- **An `http_client` you supply must not follow a redirect by itself**, in a transport or a hook of its own.
  The SDK refuses an answer it can tell was followed, and cannot tell every one.
- **A hub connection's texts show no connect token.** The token is taken out of a refused upgrade's body, a
  failed connect, a failed send, a close reason, and the reason `on_access_ended` listeners receive, as it is
  and percent-encoded any number of times. Whatever follows `token=` in a quoted URL is taken out too, so a
  token that was cut short does not show. `connection.describe()` and `repr(connection)` show the host and the
  state.
- **A token that cannot travel in a header is refused before a request is made.** A token is visible ASCII
  with no white space. A line break at the end of a token read from a file is the usual cause. `bearer=` on a
  request and `fleet_sessions.read_player` raise a `ValueError` that describes the value and never shows it.
  A client whose own token is malformed raises `CrowdyProtocolError` for each request, where it raised
  `CrowdyNetworkError` with the header in its text. That request is not sent and does not count as a request
  the endpoint did not answer, so three in a row start no re-discovery. Strip the token where you read it.
- **The socket library's log lines arrive under `crowdypy.websockets`.** The `websockets` library logs the
  opening request and every frame at DEBUG, and they used to arrive under `websockets.client` with a hub
  connect token in the request line and a subscription's Bearer token in its first frame. The SDK now gives
  the library its own logger. Each line shows the query as `token=<token>`, a credential header as
  `<not shown>`, and a frame as its kind and size. A handler or a level you set on `websockets.client` for
  these sockets moves to `crowdypy.websockets`.
- **Turning a value into its fields exposes the credential.** `msgspec.to_builtins`, `msgspec.structs.asdict`,
  `msgspec.json.encode`, `dataclasses.asdict`, a named tuple's `_asdict()`, and unpacking it return the token or
  the pass as it is. A repr and a pretty printer show `<redacted>`: `FleetPlayerToken`, `TokenMaterial`, and
  `ExecVouch` now answer a pretty printer themselves, as the token answers did in 0.43.0.

## 0.43.0

The player pass, for an organization's game server that makes hub calls for players. Vendors CrowdyCPP 0.97.1
and syncs CrowdyJS 18.43.0's schema and operations. It follows Application API v2.96.0 and ck-exec 0.27.0, which
have been on dev, test, and prod since December 2, 2026. The pass is proven live on dev with CrowdyJS and
CrowdyCPP. This SDK's live suite has a step for it that has not run yet.

**One change needs a server release:** every call that answers an app token now selects `playerPass`, so
`portal.mint_app_token`, `exchange_code`, `refresh`, `exchange_managed_player_assertion`, and
`sign_in_with_minecraft` need Application API v2.96.0. An older API refuses them with a GraphQL validation error.
Through 0.42.1 those calls needed v2.90.0. `portal.player_pass`, `exec.call_as_policy`, and
`exec.set_call_as_policy` need v2.96.0 too, and `vouch` and the setting need ck-exec 0.27.0 on the hub servers.
Your code needs no change, and nothing else behaves differently until you call `vouch`.

A call a game server makes for a player (`call_as`) names the player, and until now nothing checked the name.
A pass is a short signed statement from the Application API: this player is signed in to this app. A game
server shows a player's pass on its hub connection, and an app can choose to take a call for a player only with
that player's pass.

What is new:

- **`hubs.vouch(player, pass_)`** shows a player's pass on a server connection (`exec.connect_as_server`), on
  the async connection and on the blocking one. It sends client frame `0x06` and returns an `ExecVouchReply`:
  `ok` when the pass was taken, otherwise the refusal, with `status`, `message`, `pass_invalid()`, and `error`
  (the `CrowdyExecError` a call would raise). It raises only when no reply came, `Denied` on a connection that
  is not a server's, and `ValueError` before anything is sent for a pass that is empty or longer than 2,048
  bytes (`EXEC_PASS_MAX_BYTES`).
- **The SDK never vouches by itself.** A hub server before ck-exec 0.27.0 ends a session that sends a frame it
  does not know. Call `vouch` only where the hub servers run ck-exec 0.27.0 or later.
- **A pass belongs to the connection it was shown on.** Vouch again after a reconnect (`on_reconnect`), and
  after each refresh of the player's token, which answers a new pass. A later vouch for the same player replaces
  the earlier one. A vouch costs 4 calls of the connection's call limit.
- **`CrowdyExecError.pass_required()` and `pass_invalid()`** read the two refusals. `pass_required()` is true
  for a `call_as` that was refused because the app takes a call for a player only with the player's pass and
  the connection holds none that is live: vouch, then call again. `pass_invalid()` is true for a pass that was
  not taken: it expired, or it is for another player, another app, or another organization. Both are `Denied`
  replies whose text starts `PASS_REQUIRED: ` or `PASS_INVALID: `.
- **`ExecVouch`** is the frame (`rid`, `player`, `pass_`), encoded by `encode_exec_frame`. Its repr never shows
  the pass, and no message does.

- **`AppTokenResponse.player_pass`** is the pass for the token's player and app, on every call that answers an
  app token. It expires when that token does, and each refresh answers a new one. It is `None` when hubs are not
  set up on the tier, and for an answer you were given that did not select it (`adopt_app_token`).
- **`portal.player_pass()`** answers a `PlayerPass` (`pass_`, `expires_at`) for the app token the client holds
  (`playerPass`). It is for a game server that was given a player's token without the answer the token came in.
  The bearer is the player's app token: the SDK sends whatever token the client holds, and the Application API
  refuses a session token `APP_TOKEN_REQUIRED` (`app_token_required_of`, `APP_TOKEN_REQUIRED_CODE`) and an org
  token `ORG_TOKEN_NOT_ALLOWED`. `pass` is a Python keyword, so the attribute is `pass_`.
- **`exec.call_as_policy(app_id)` and `exec.set_call_as_policy(app_id, requires_pass)`** read and set an app's
  choice of whether a call for a player needs that player's pass. Both answer an `ExecCallAsPolicy` (`app_id`,
  `requires_pass`) and need `manage_apps` on the app, with a person's session: an org token and an app token are
  refused, so a server's credential cannot switch the requirement off. Turn it on after your servers vouch. The
  change reaches the hubs within about a minute and needs no deploy. Turning it on is refused `FEATURE_DISABLED`
  where the hub servers do not check passes yet, and `NOT_FOUND` for an app with no hubs deployed.
  `set_call_as_policy` raises `TypeError` before any request for a `requires_pass` that is not a `bool`.
- **A pass is a string of 1 to 2,048 bytes, or there is none.** A `playerPass` that is null, missing, of another
  type, empty, or longer is read as `None`, in a token answer and in `PlayerPass.pass_`. So
  `answer.player_pass is not None` means there is a pass a hub server can read, and a pass that is no pass never
  fails the sign-in it came with.
- **No repr and no message shows a pass.** The repr of a `PlayerPass` shows `pass_=<redacted>`, and the repr of
  an `AppTokenResponse` shows neither its token nor its pass.
- **A pretty printer is shown no token and no pass.** `rich` asks a value for its fields, whatever its repr
  says, and until 0.43.0 that showed the token of an `AppTokenResponse`, an `AuthResponse`, a
  `FleetSessionAnswer`, and an `ExecEndpoint`. Each now answers `<redacted>` for its token and its pass. The repr
  of a `TokenMaterial` showed its token, and now redacts it. If you print these values with `rich`, log
  tracebacks that show locals, or log a `TokenMaterial`, check what your earlier logs hold.

New names on the package: `PlayerPass`, `ExecCallAsPolicy`, `ExecVouchReply`, `EXEC_PASS_REQUIRED`,
`EXEC_PASS_INVALID`, `EXEC_PASS_MAX_BYTES`, `APP_TOKEN_REQUIRED_CODE`, and `app_token_required_of`.

What is not in this release:

- **A sign-out does not end a pass.** A pass stays good until its expiry, 30 minutes at most.

## 0.42.1

0.42.0 with CrowdyCPP 0.96.1 vendored in place of 0.96.0. It needs what 0.42.0 needs, and your code needs no
change. 0.42.0 stayed on dev: 0.42.1 is the 0.42 release for test and prod, so read the 0.42.0 section below if
you come from 0.41.0. Application API v2.95.1 has been on dev and test since December 1, 2026, and on prod since
December 2, 2026.

One thing behaves differently:

- **A hub gateway whose host is not plain ASCII is refused.** `client.exec.connect` and
  `client.exec.connect_as_server` dial the gateway the Application API names only when `exec_gateway_refusal`
  passes it. A gateway whose host or port has a percent sign or a character outside ASCII is now refused, on
  any estate, by the same function the follow rule uses (`crowdypy.estate.why_host_not_plain`). The check
  compares the host as it is written and decodes nothing, so a host that a WebSocket client could read as
  another name is never dialed with a connect token. No gateway the platform names has such a host.

CrowdyCPP 0.96.1 behaves as 0.96.0 does. It changes nothing in the realtime connection, the world session, or
the fleet session.

## 0.42.0

Vendors CrowdyCPP 0.96.0 and syncs CrowdyJS 18.42.0's schema and operations. It follows Application API v2.95.0
and v2.95.1. CrowdyCPP 0.96.0 changes nothing in the realtime connection, the world session, or the fleet session.

**One change needs a server release:** `managed_players.settings` now selects `fleetSessionsOpen`, so it needs
Application API v2.95.0. An older API refuses it with a GraphQL validation error. The new calls
(`fleet_sessions.list`, `voxels.count`, `voxels.delete`, and `voxels.delete_until_complete`) need v2.95.0 too, and
so do an organization admin's `fleet_sessions.close` and a refresh sent again after a lost answer. The address in
a refresh's answer is meant for v2.95.1 and later. Everything else needs what 0.41.0 needs.

**Your code needs a change in three cases:**

- It builds a client that only makes requests for an app (no realtime connection), and that client should
  recover when its API instance goes away. Build it with `discovery_url`, and give it its token with
  `client.set_app_token(minted)` or its app with `app_id=`.
- It counted on a refused realtime server assignment being asked again at once. A refusal is now raised to you.
  Wait `retry_wait_ms(failure.retry_after_ms)`, then call `connect()` again.
- It must not move because requests failed. Build the client with `rediscover_after_failures=0`, which switches
  the count off. A client with no `discovery_url` and no `rediscover` never re-discovers, as before. Every client
  follows the address a refresh's answer names: read "The client's requests follow the address a refresh's
  answer names" below.

**Eight things behave differently with no change to your code:**

- **A refresh whose answer is lost is sent again.** From Application API v2.95.0, the old app token stays valid
  for one minute after a refresh, or until its own expiry if that is sooner, and a refresh sent again with it
  answers the same new token. `portal.refresh()`, and `client.refresh_gameplay_token()` and a connection's own
  refresh, which call it, now send a refresh again when no answer came: a network failure, a timeout, or a
  gateway's 502, 503, or 504. They send it up to twice more, 0.5 and 2 seconds apart
  (`crowdypy.domains.portal.APP_TOKEN_REFRESH_RESEND_WAITS_MS`), with the token the client still holds, to the
  address the first send went to, and then raise the last failure. A refusal is raised at once, as before. Your
  own retry is safe now: after a failed refresh the client still holds the old token, and calling `refresh()`
  again within the minute answers the same new token. A game server that refreshes its players' tokens with its
  own HTTP client can send a lost refresh again in the same way. Signing out with either token ends both. An
  Application API before v2.95.0 ends the old token at once, so there a resend after a lost answer is refused,
  and the refusal is what `refresh()` raises.
- **A refresh waits 10 seconds for its answer, where it waited 60.** On a client built without a `timeout`,
  each send of a refresh waits `APP_TOKEN_REFRESH_TIMEOUT_S` (10 seconds), so that three sends and their waits
  end in 32.5 seconds, inside the minute the old token has left. At 60 seconds the first send alone used that
  minute up. A client built with a `timeout` of its own waits that long for a refresh, as for every request. Every
  other request waits 60 seconds as before. `timeout` is now `None` when you leave it out, which means 60.
- **The client's requests follow the address a refresh's answer names.** From Application API v2.95.1, a refresh
  is answered with the address of the instance that answered it, while that instance stays in service. The
  answer's `application_api_url` then names another address than the one in use in two cases: the instance is
  about to be removed, or the call went through the shared origin. After a refresh, the client's next request
  goes to that address, and `client.ws_endpoint` moves with it. An instance that is about to be removed keeps
  answering for longer than a token's lifetime, so a client that refreshes its token leaves in time. A live
  realtime connection is left as it is: nothing is closed and nothing is reassigned. Nothing moves for an answer
  with no address, for the address in use, for an address the client could not reach in the last 5 minutes, and
  for an address outside the client's estate. Before v2.95.1 a refresh's answer names the instance with the
  fewest realtime connections, another one most of the time, and the client follows that too. Its requests are
  answered the same way there, but clients that only make requests are not counted, so they can all be sent to
  one instance: against an older Application API, build such clients with `follow_refresh_address=False`. If your
  code builds a
  second client from `refreshed.application_api_url`, it can stop: the client that refreshed has moved.
- **A client that only makes requests finds its app again.** A client built with `discovery_url` or `rediscover`
  counts the requests in a row that got no answer. After `rediscover_after_failures` of them (3), it asks the
  shared origin where its app is served and moves there. Until 0.42.0 only a failed realtime server assignment
  asked, so a client with no realtime connection stayed on an instance that had stopped answering. The request
  that reached the count still raises its error and is not sent again. Any answer starts the count again, and a
  refusal is an answer. The client asks about `client.active_app_id()`: the app of the token given to
  `client.set_app_token(minted)`, or the `app_id` the client was built with. A client that knows neither logs one
  warning and stays where it is.
- **The client follows no answer onto an address it could not reach.** It remembers the addresses its requests
  could not reach and the ones you name: at most 8, each for 5 minutes (`UnreachableAddresses`). When the shared
  origin's answer names one of them, the client moves to the shared origin itself (`discovery_url`), which has
  just answered. Its requests then go through the shared origin until something moves it again: a
  `WRONG_DATACENTER` answer, a refresh's answer, or another re-discovery. The same-estate rule applies to this
  move as to any other. Three smaller things follow from it. An answer that names no API address moves nothing,
  where a WebSocket address alone used to move `client.ws_endpoint`. A move with no WebSocket address in the
  answer now takes `client.ws_endpoint` to the same instance, where it used to stay behind. The question to the
  shared origin goes through the `http_client` you gave the client, and waits 10 seconds at most.
- **A refused realtime server assignment asks nothing more.** When `serverWithLeastClients` is refused,
  `client.udp.connect()` fails with the refusal's code and its `retry_after_ms` in `failure`, as in 0.41.0. Until
  0.42.0, a client built with `discovery_url` then asked the shared origin at once, and asked for an assignment
  again at once if the answer named another instance. A wave of joins that the platform had told to wait
  (`PLATFORM_BUSY`) came straight back. Now an answer is raised as it is: `PLATFORM_BUSY` with its wait, any other
  refusal code, an HTTP status, or an answer that names no server. Wait `retry_wait_ms(failure.retry_after_ms)`
  before you call `connect()` again, and call it from one place. Only an assignment that got no answer
  re-discovers and asks once more. A `WRONG_DATACENTER` answer is still followed inside the request.
- **A request waits 5 seconds for a connection, where it waited as long as for its answer.** `connect_timeout`
  is apart from `timeout`: an address where nothing answers now fails as a `CrowdyTimeoutError` after 5 seconds,
  counts as a request that got no answer, and three of them start the re-discovery. A request that connected
  still waits `timeout` for its answer. The error's `timeout_ms` says which wait ended. Pass `connect_timeout=0`
  for the old behaviour.
- **An address a server names is followed only where the token stays safe.** A `WRONG_DATACENTER` answer, a
  re-discovery's answer, the fall back to the shared origin, and a refresh's answer all move the client through
  one rule, `may_follow(current, candidate)`. Two parts of it are new. A client on `https` or `wss` no longer
  follows an `http` or `ws` address, where its token would travel in the clear; `http` to `http` is still
  followed, for local development. And two different IP addresses are never one estate: until 0.42.0,
  `1.2.3.4` and `5.6.3.4` passed as one, because their last two labels match. `is_same_estate` answers by the
  same IP rule now, and so does the check on a hub gateway (`exec_gateway_refusal`), which already had it. An
  address with userinfo, a backslash, a blank, or a control character in it is refused too, and so is one whose
  host or port has a percent sign or a character outside ASCII: the rule compares the host as it is written and
  decodes nothing. A host with a trailing dot matches only itself. A move's two addresses, for requests and for
  the WebSocket, are asked about together, and the move is refused whole when either fails. An address that
  fails the rule is logged once and not followed, and the client stays where it is. If your local stack names
  its instances by IP address, a move between two of them is now refused: name them by host name, or use one
  address with different ports.

Four fixes:

- **A failed `client.refresh_gameplay_token()` leaves the realtime connection running.** The call closes a live
  connection for the refresh and opens it under the new token. When the refresh failed, the connection stayed
  closed. Now it is opened again under the token it had, and the refresh's error is raised.
- **A cancelled `client.refresh_gameplay_token()` reconnects nothing.** A cancellation (`asyncio.CancelledError`,
  or `KeyboardInterrupt` in the blocking client) is obeyed at once: the realtime connection is left closed, and
  `client.udp.connect()` opens it again under the token the client holds.
- **`voxels.delete_until_complete` copies its input once**, before the first call. Every call sends the
  selection as it was when you called the method, whatever your code does to the mapping, the input struct, or
  the chunk objects inside while the calls are out.
- **The re-discovery question follows no redirect.** It carries the client's token to the shared origin and
  nowhere a redirect names, whatever the `http_client` you gave the client does for its other requests.

What is new:

- **`client.fleet_sessions.list(org_id, app_id=None)`** lists an organization's open fleet sessions
  (`fleetSessions`), oldest first within an app. Each is a `FleetSessionListing`: `game_token_id`, `app_id`,
  `org_token_id`, `max_players`, `opened_at`, `refreshed_at`, and `expires_at`. None has a token. A game server
  that is killed leaves its session open until it expires. A session whose `refreshed_at` is older than your
  servers' refresh interval belongs to a server that has gone: end it with `fleet_sessions.close`. An org token
  with scope `fleet:session` lists its own organization's sessions, and so does an admin of the organization with
  a session that holds `manage_players`. The README's
  [A killed server leaves its session open](README.md#a-killed-server-leaves-its-session-open) has an example.
- **An admin of the organization closes any of its fleet sessions.** `fleet_sessions.close` keeps its arguments
  and its answer. With the org token that opened the session it ends that session, as before, and it answers
  `False` for a session another org token opened. With an admin's session that holds `manage_players` it ends any
  session of the organization in that app, whichever org token opened it. With a session as the bearer, `list`
  and `close` also run where Python is in a browser page. With an org token they refuse to run there, as before.
  The two calls read the bearer from the transport that sends the request (`AsyncGraphQLClient.bearer()`).
- **`client.managed_players.settings(org_id)`** reports `fleetSessionsOpen`: the number of fleet sessions the
  organization holds now, over all its apps, beside `maxFleetSessions`.
- **`client.voxels.count(selection)`** counts an app's recorded voxel edits (`voxelUpdateCount`). It answers
  `edits` (a decimal string) and `chunks` for every edit of the app, a box of chunks, a time window, or both. It
  needs `manage_apps` on the app, with an app token of an account that holds it.
- **`client.voxels.delete(input)`** removes recorded voxel edits (`deleteVoxelUpdates`), **and it is a dry run
  unless the input says `dryRun` false.** The SDK sends `dryRun` exactly as you give it, and the Application API's
  default is a dry run. A removal with neither a box nor a time window is refused unless it says `everything`
  true. Removed edits cannot be brought back. One call removes for a bounded time and answers `complete` false
  when matching edits are left: call again with the same input.
- **`client.voxels.delete_until_complete(input, max_calls=40)`** repeats `delete` with the same input until the
  answer is `complete` or `max_calls` calls were made (`VOXEL_UPDATES_DELETE_MAX_CALLS`). It returns a
  `VoxelUpdatesDeletion`: `dry_run`, the summed `edits` (an `int`) and `chunks`, `calls`, and `complete`. It raises
  `ValueError` before any request for a `max_calls` that is not a whole number of 1 or more.
- **A read with `since` cannot report an edit that is gone.** A reader that keeps a region current with
  `voxels.list_by_distance` and `since` reads the region again after a removal. Pass `since` the newest
  `createdAt` you have read, less a few seconds. The README's
  [Recorded voxel edits](README.md#recorded-voxel-edits-count-them-and-remove-them) has the rules.
- **`client.rediscover_away_from(app_id, unreachable=())`** asks where to go, having failed to reach
  `unreachable` (URLs or hosts), and says what happened. The address in use counts as one of them. It returns a
  `RediscoverResult`: `moved`, the `endpoint` now in use, `on_shared_origin`, and `nowhere_else` (the client asked
  and had nowhere else to go). `client.rediscover_endpoint(app_id)` works as before and returns whether the
  client moved: an answer that names the address in use is no move. Both share the remembered addresses.
- **`client.follow_refresh_address(answer)`** points the client's requests at the address a refresh's answer
  names, and returns whether they moved. The SDK calls it after every refresh it makes. Call it with the answer of
  a refresh your own code made. A client built with `follow_refresh_address=False` does not call it by itself: a
  refresh then installs its token and moves nothing, and a call of your own still follows.
- **`AsyncCrowdyClient(connect_timeout=...)`** is how long a request waits for a connection, apart from
  `timeout`: 5 seconds when you leave it out, never longer than `timeout`, and 0 for none of its own. See "A
  request waits 5 seconds for a connection" above. `AsyncGraphQLClient` takes it too, and so does
  `create_bootstrap_rediscover`.
- **`AsyncCrowdyClient(app_id=...)` and `client.active_app_id()`**: the app a client plays when it holds no app
  token that says, which is what re-discovery asks about.
- **`AsyncGraphQLClient.set_unreachable_handler(handler, after_failures=3)`** is what the client uses to count
  unanswered requests. The handler receives an `UnreachableEndpoint` (`endpoint`, `failures`, `last_error`) once
  for requests that fail together. A transport you build yourself calls your handler the same way.
- **`AsyncGraphQLClient.request` and `query` take `timeout=` and `endpoint=`** for one request, and
  `timeout_is_default` says whether the client was built without a `timeout`. `PortalAPI` takes `on_refresh=`,
  called with every refresh's answer.
- **`may_follow(current, candidate)` and `why_not_follow(current, candidate)`** (`crowdypy.estate`) are the rule
  every move asks: the first returns whether a client on `current` may follow `candidate`, and the second
  returns the reason it may not as a phrase, or `None`. `crowdypy.estate.why_not_move(current, http_url,
  ws_url)` asks it about a move's two addresses together. CrowdyJS and CrowdyCPP have the same rule as
  `mayFollow` and `whyNotFollow`.
- **`AsyncGraphQLClient.bearer()`** returns the token the next request will carry, or `None`.

New names on the package: `FleetSessionListing`, `VoxelUpdatesDeletion`, `VOXEL_UPDATES_DELETE_MAX_CALLS`,
`RediscoverResult`, `UnreachableAddresses`, `UnreachableEndpoint`, `address_key`, `UNREACHABLE_ADDRESSES_MAX`,
`UNREACHABLE_ADDRESS_FORGET_MS`, `REDISCOVER_PROBE_TIMEOUT_MS`, `may_follow`, and `why_not_follow`, and in
`crowdypy.inputs` the generated `VoxelUpdateSelectionInput` and `DeleteVoxelUpdatesInput`.

## 0.41.0

Vendors CrowdyCPP 0.95.0 and syncs CrowdyJS 18.41.0's schema and operations. It follows Application API v2.90.0,
realtime servers v0.51.0, and ck-exec 0.26.1, which have been on dev, test, and prod since November 27, 2026.

**One change needs a server release:** every call that answers an app token now selects `userId`, so
`portal.mint_app_token`, `exchange_code`, `refresh`, `exchange_managed_player_assertion`, and
`sign_in_with_minecraft` need Application API v2.90.0. An older API refuses them with a GraphQL validation error.
`managed_players.delete_many` and an `ip6` in a fleet refresh's `currentServer` need v2.90.0 too. Everything else
needs what 0.40.0 needs.

**Three things behave differently with no change to your code:**

- **A player's connection drops what is not its own.** A notification that nothing signed, and one that names
  another app than the connection's, reaches no handler. `connection.stats()` counts them
  (`unsigned_notifications`, `wrong_app`). A connection made with `verify_notifications=False` still takes an
  unsigned one.
- **A `TOKEN_EXPIRED` refusal reassigns only when it arrived inside a signed bundle.** For one that arrived
  alone, the connection asks its session provider for a fresh token instead, at most once every 30 seconds, and
  does what the answer says (`unverified_token_expired` in `stats()`). Until 0.41.0 it reassigned on either.
- **A wait on a server's hint is 30 seconds at most.** `CrowdyExecError.retry_after_ms`, the Game Kit's hold
  after a rate-limited call, and the waits of `CrowdyStudioController` and `exec.wait_for_mod_build` after a
  dropped read never exceed `MAX_RETRY_AFTER_WAIT_MS` (30,000), whatever the server sent.
  `retry_after_ms_of(err)` and `platform_busy_of(err)` still return what the server sent: pass it through
  `retry_wait_ms` before you wait on it.

What is new:

- **A refused keepalive is reported once** (for realtime servers v0.51.0). From v0.51.0, the realtime servers
  accept a keepalive (`send_heartbeat`) only where they would accept the player's actor update. Where the player
  has no `access`, the server answers every keepalive `UNAUTHORIZED`, tells no other player there of the actor,
  and sends the session nothing of the place. The session stays connected. Subscribe to `not_present(report)` and
  `not_present_ended(report, end)` on `client.udp`, a connection, a world session (`session.on`), or a fleet
  session (`handlers`). `report` is an `ActorNotPresent` (`uuid`, `chunk`, `sequence`, `verified`, and
  `player_game_token_id` on a fleet session), and `end` is a `NotPresentEnd`: `accepted`, `moved`, or `stopped`.
  `connection.not_present(uuid)`, `session.not_present()`, and `fleet.not_present(player, uuid)` return the report
  that stands. Keep sending keepalives at the same rate: once access is granted, the next one is accepted within
  about 6 seconds. A `generic_error` notification has `keepalive`, true when the frame answers a keepalive, and
  `stats()` gains `keepalives_refused` and `not_present_reports`. A world session records one `heartbeat` error
  for a report, where each refusal used to be recorded as an error of an unknown or a stale kind.
- **Why a connection could not be made.** `ApiFailure` has `error`, `code`, `retry_after_ms`, `message`,
  `failed()`, and `platform_busy()`. `connection.last_assignment_failure()` returns it for a realtime server
  assignment, and the `CrowdyReplicationError` that a failed `client.udp.connect()` or `connection.connect()`
  raises carries it as `failure`. `AsyncExecConnection.last_connect_failure()` and
  `ExecConnection.last_connect_failure()` return it for a hub connection's connect call.
  `api_failure_of(error)` reads one from any error the SDK raised. The `retry_after_ms` is bounded, and the
  `code` and `message` are one line of bounded length. A session provider of your own raises
  `CrowdyGraphQLError` from `assign_server` as before, and the connection keeps its code.
- **`retry_wait_ms(hint_ms)` and `MAX_RETRY_AFTER_WAIT_MS`**: 0 for a hint of 0 or below, the hint up to 30,000,
  and 30,000 for anything longer.
- **Fleet sessions:**
  - `fleet.table_limit` is the most rows the table holds: `max_players` and 32 more (`TABLE_MARGIN`). A carry
    for a new player past it ends `FleetCarryOutcome.TABLE_FULL` with nothing sent, and `stats()` counts it
    (`carries_refused_table_full`). If your code branches on every `FleetCarryOutcome`, add the case. A refresh's
    answer that names another `max_players` moves the limit.
  - `silence_timeout_ms` goes down to 3,000 (`MIN_SILENCE_TIMEOUT_MS`). 0.40.0 raised a shorter one to 4,500. If
    you passed a value under 4,500, the session now orders a move sooner.
  - `refresh_input()` names the one address the session connected to: `{"ip4", "clientPort"}`, or
    `{"ip6", "clientPort"}` for a server with no `ip4` and for a session made with `prefer_ipv6`. 0.40.0 sent no
    `currentServer` for a server with no `ip4`. `fleet_sessions.refresh` sends one address whatever it is given,
    the `ip4` when there is one, and raises `ValueError` before any request for a `currentServer` with neither.
    `fleet_current_server(server, prefer_ipv6=False)` builds the same `currentServer` from a session answer's
    `server`, and `crowdypy.replication.connect_address(server, prefer_ipv6=False)` returns the address a
    connection opens its socket to.
- **`AppTokenResponse.user_id`**: the user the token signs in, as a decimal string, on every call that answers
  an app token. `adopt_app_token` reads it from the answer your server hands the device, and it is `None` for an
  answer without it.
- **`client.managed_players.delete_many(org_id, external_ids)`** deletes 1 to 100 players in one call
  (`deleteManagedPlayers`; CrowdyJS's `deleteMany`, CrowdyCPP's `removeMany`). It raises `ValueError` before
  any request for no ids or more than `MANAGED_PLAYERS_DELETE_MAX`. The answer counts `deleted`, `notFound`, and
  `held`, and `players` names each id once with its `outcome`: `DELETED`, `NOT_FOUND`, or `LEGAL_HOLD`. A held
  player does not fail the call.
- **`client.managed_players.settings(org_id)`** reports the organization's fleet limits: `fleetSessionsEnabled`,
  `maxFleetSessions`, and `maxFleetPlayers`.
- **`client.exec.org_compute_ceiling(org_id)`** returns an `OrgComputeCeiling`: `max_instances`,
  `max_reserved_mb`, `operator_set`, `funded`, `default_max_instances`, `default_max_reserved_mb`, `reason`, and
  `updated_at`. It needs `view_compute_diagnostics` on the organization (Application API v2.88.0).
- **`pump()` reads 1,024 datagrams at most** (`RECEIVE_PASS_DATAGRAMS`). In manual-pump mode, call it until it
  returns fewer. `disconnect()` returns while datagrams are still arriving: the network thread stops reading at
  the 16 datagrams it has in hand.
- **Error messages show no value that may be a secret.** A hub gateway is named by its scheme, host, and port,
  and a failed hub connect never shows the connect token. `exec_gateway_refusal` describes an Application API URL
  that is not absolute by its length.

## 0.40.0

Vendors CrowdyCPP 0.94.1 and syncs CrowdyJS 18.40.0's schema and operations. Your code needs no change, and
nothing here changes a client that does not use it. This release adds fleet sessions. They need Application API
v2.89.0 or later, realtime servers v0.50.3, and ck-exec 0.25.0 for the hub connection. All three have been on dev,
test, and prod since November 26, 2026. Fleet sessions stay off for an organization until a Crowded Kingdoms
operator switches them on, and the organization also needs org-managed players. Until then, the Application API
refuses `fleet_sessions.open` with `FORBIDDEN`. Every other call needs what 0.39.0 needs: Application API v2.85.0
or later. The README's [Game servers: fleet sessions](README.md#game-servers-fleet-sessions) is the guide.

A fleet session is one realtime session a game server opens for itself, in which it carries the players who are on
it. It runs on a server your organization runs. An org token and a fleet token never go to a player's device or
into a browser page.

- **`client.fleet_sessions`** (also `client.admin.fleet_sessions`), on the async client and the blocking one:
  `open(app_id)`, `refresh({"appId", "gameTokenId", "currentServer"})`, and `close({"appId", "gameTokenId"})` wrap
  `openFleetSession`, `refreshFleetSession`, and `closeFleetSession`, with the organization's org token (`cko_...`,
  scope `fleet:session`) as the client's bearer. `open` and `refresh` answer a `FleetSessionAnswer`: `token`,
  `game_token_id`, `app_id`, `expires_at`, `max_players`, `server`. Its repr never shows the token. The org token
  that opened a session is the one that refreshes and closes it: another org token of the same organization gets
  `NOT_FOUND` from `refresh` and `False` from `close`. Revoking an org token ends every session and hub connection
  it opened. A session that is neither refreshed nor closed ends at its `expires_at`, 24 hours after it was opened
  or last refreshed. The calls refuse before any request where Python runs in a browser page or on a phone.
- **`crowdypy.fleet`**: `AsyncFleetSession` for an asyncio loop and `FleetSession` for a loop of your own, over
  CrowdyCPP's `replication::FleetSession`. `connect`, `carry`, `carry_nowait`, `release`, a send for a carried
  player for each of `client.udp`'s sends, `send_actor_updates` for a tick of players in one call, `set_speakers`,
  handlers that receive the players a notification is for, `refresh_due`, `refresh_input`, `apply_refresh`, `stats`,
  and `close`. A carry's result is a `FleetCarryResult` whose `status` is a `FleetCarryOutcome`. After a player's
  token is refreshed, `carry(FleetPlayerToken(token, game_token_id, replaces=old_id))` keeps the player carried:
  sends name the new id from the moment the new `FLEET_CARRY` is sent, and a late message about the old id is
  ignored (`stats()["replaced_id_frames"]`). A carry answered "no live token" is sent once more, 250 ms later,
  before it settles (`stats()["no_live_token_retries"]`). The `generic_error` handler receives
  `(notification, verified)`: a refusal that arrived alone carries no signature, so `verified` is false for it,
  and the session changes nothing on a refusal. A send for a player the session does not carry now raises
  `FleetNotCarriedError`.
- **`client.exec.connect_as_server(app_id)`** and `server_endpoint(app_id)` wrap `execConnectAsServer`: one hub
  connection for a game server. `call_as(player, node_type, key, method, args)` and `call_as_raw` on the
  connection make a call for one of the organization's players (client frame `0x05`) and raise `CrowdyExecError`
  `Denied`, with nothing sent, on a connection that is not a server's. `AsyncExecConnection.open_as_server` and
  `ExecConnection.open_as_server`, the `is_server` property, and the `ExecCallAs` frame are new.
- **Refusals:** `org_token_required_of` (`ORG_TOKEN_REQUIRED`), `fleet_session_limit_of` (`FLEET_SESSION_LIMIT`),
  `fleet_session_not_found_of` (`NOT_FOUND` on a refresh), and `platform_busy_of` (`PLATFORM_BUSY`, a
  `CrowdyPlatformBusy` with `retry_after_ms`), each with its `*_CODE` constant.
- **Wire codecs** in `crowdypy.wire`: `fleet_carry_proof`, `encode_fleet_carry` (49), `encode_fleet_release` (50),
  `verify_fleet_frame`, `parse_fleet_carry_result` (51), `parse_fleet_released` (52), and `parse_fleet_delivery`
  (53), with the `FLEET_*` constants, `FleetCarryStatus`, `FleetReleaseReason`, `SessionReleaseReason`,
  `ClientCapability` (with `BOUND_CONTROL` and `FLEET_OWN_STATE`), `SpeakerListMode`, `MAX_MEDIA_SPEAKERS`, and
  `CONTROL_NONCE_BYTES`. `MessageType` gains 47 and 49 to 53.
- **On a player's connection:** a `generic_error` notification has `verified`, true when the refusal arrived inside
  a signed bundle whose HMAC held. A player's connection acts on a refusal either way, as before. `stats()` gains
  `wrong_app` and `unsigned_notifications`, which stay 0 there.
- **Where the session differs from CrowdyJS's `FleetSession`:** ids are `int`; the table has no limit of its own,
  so no carry ends `tableFull`; the session sends no heartbeat for an actor by itself, so call `send_heartbeat`
  every 2 seconds for an idle actor; `state` is a `ConnState`; and a `silence_timeout_ms` under 4,500 that is not 0
  is raised to 4,500.
- **Unchanged:** `client.udp`, what a player's session advertises, and every existing call. The SDK still has no
  wrapper for `mintManagedPlayerToken`.

`schema.gql` and the generated inputs are the Application API's at v2.89.1. Beside the fleet session fields they
carry the project profile's review, the organization's compute ceiling, and `portalReturnAllowed`; the SDK wraps
none of those in this change.

## 0.39.1

Vendors CrowdyCPP 0.93.0 and pins CrowdyJS 18.39.1, whose schema and operations are 18.39.0's. Your code needs no
change.

- **A dropped build-status read no longer ends a Studio deploy.** Until this release, one dropped read of a build's
  status ended a `CrowdyStudioController` deploy. A dropped read is one with no answer (a network failure, a body
  that does not parse, or a timeout), an HTTP 5xx or 429 that is not the API's answer, or `PLATFORM_BUSY`. The
  controller's build wait now counts it as a missed poll toward `compile_poll_limit`, waiting at least the API's
  `retryAfterMs`, and a wait that runs out after one names the last failure. A CLIENT-only project's mod listing and
  mod starter get one more try. `exec.wait_for_mod_build` (async and blocking) reads again until `timeout_ms`, then
  raises the last failure. A refusal still ends the wait at once, and the controller never repeats a build, deploy,
  switch-on, attach, or consent call.

## 0.39.0

Vendors CrowdyCPP 0.92.0 and syncs CrowdyJS 18.39.0's schema and operations. **Needs Application API v2.85.0.**
Nothing is removed before January 1, 2027.

- **The Game API is now the Application API.** Every result that carried its URLs carries the new names beside the
  old ones, with the same values: `application_api_url` and `application_api_ws_url` on `AppTokenResponse`,
  `AppEndpoint` (`discovery.apps`), `AppRoute` and `DatacenterMove`. `game_api_url` and `game_api_ws_url` are
  deprecated and go on January 1, 2027, when the Application API removes the old fields. A `WRONG_DATACENTER` from an
  older API still moves, through its `gameApiUrl`.
- **`set_app_budget`:** the monthly cap pauses the app at its limit (Application API v2.84.0), and `0` removes it.
- **The async client's `tick()` outside an event loop** no longer raises when a background job is due: the job is
  skipped and one warning is logged (a periodic job runs at its next interval).

## 0.38.0

Vendors CrowdyCPP 0.91.0 and syncs CrowdyJS 18.38.0's schema and operations. Nothing is removed.

- **Choose whose voice and video each player receives** (replication server v0.49.0). By default a player receives
  everyone in range, and each stream delivered is billed. `client.udp.set_speakers(voice=[...], video=[...])` names
  whose it receives instead: a list of actor uuids receives only those (none when empty), `None` everyone in range
  again, and a kind you leave out stays as it is. Streams a list leaves out are neither sent nor billed. A list names at
  most the app's `gameClientBootstrap.maxVoiceSpeakers` / `maxVideoSpeakers` (an org admin sets them with `updateApp`;
  32 at most); the server refuses a longer one `INVALID_REQUEST` and keeps the list it had. The same method is on a
  `ReplicationConnection`; the connection sends the lists again with each capabilities advertisement.

## 0.37.0

Vendors CrowdyCPP 0.90.0 and syncs CrowdyJS 18.37.0's schema and operations. Nothing is removed.

- **From replication server v0.48.0 a speaker is not sent its own spatial voice and video.** Nobody listening needed
  the copy, and it was billed as data out. If your game confirms capture by playing back what the server returns,
  call `client.udp.set_own_media_echo(True)` for the check and `set_own_media_echo(False)` after it (the same method
  is on a `ReplicationConnection`): each change is advertised at once, with bit 2 of the capabilities, and the server
  sends the copy while it is set. `own_media_echo=True` on `connect` is the starting value. An older server ignores
  the bit and keeps sending the copy.
- **Keepalives count as data in** on the same server, as the Billing Basis says. Nothing to change in a client.

## 0.36.0

Vendors CrowdyCPP 0.89.0 and syncs CrowdyJS 18.35.0's schema and operations (Game API v2.80.0). Nothing is removed.

- **An organization without a funded wallet or auto-billing may have 10 apps.** `createApp`, or restoring an archived
  app, past 10 apps that are not archived fails with `APP_LIMIT_REACHED` (HTTP 409). `app_limit_reached_of(err)`
  returns `CrowdyAppLimitReached(limit, max)` (`apps` and the cap), or `None` for any other error;
  `APP_LIMIT_REACHED_CODE` is the code. New apps are created `UNLISTED`.
- **The exec status reports the organization's shared ceiling** (`orgMaxInstances`, `orgMaxReservedMb`,
  `orgInstances`, `orgReservedMb`; null without one): the status query needs Game API v2.80.0.

## 0.35.0

Vendors CrowdyCPP 0.88.0 and syncs CrowdyJS 18.34.0's schema and operations (Game API v2.77.0). Works with every
Game API on dev, test and prod. Nothing is removed.

- **A channel or team cap now refuses.** Game API v2.77.0 enforces `maxMembers` and `maxGroupsPerUser`: a join, an
  add (including approving a request) or a creation past either fails with `GROUP_LIMIT_REACHED` (HTTP 409).
  `group_limit_reached_of(err)` returns `CrowdyGroupLimitReached(limit, max)`, the cap (`maxMembers` or
  `maxGroupsPerUser`) and its value, or `None` for any other error; `GROUP_LIMIT_REACHED_CODE` is the code.
- **`payment_method_required`** on `CrowdyAppPaused.reason` means the app's organization has no saved card and no
  exemption; from Game API v2.77.0 wallet funds do not count. Nothing a game does changes.
- **Voice and video distance:** `send_audio_packet` and `send_video_packet` already default to 1 chunk; the vendored
  CrowdyCPP now does the same for its own sends, so the two agree.

## 0.34.0

Vendors CrowdyCPP 0.87.0 and syncs CrowdyJS 18.33.0's schema and operations. **Needs ck-api
v2.73.0**: every exec mod build, mod and CLIENT half read selects `studioProjectId` and
`studioRevision`, which an older Game API refuses. Nothing is removed.

- **A build names its Studio source.** `client.exec.mod_build(app_id, crate, studio)` and
  `mod_client_build(app_id, crate, studio)` take an optional `ExecStudioSource(project_id,
  revision)` (or `{"projectId", "revision"}`): a Studio project of yours in the app at a saved
  revision it has reached. Another player's project is `NOT_FOUND`, a revision past the project's
  `BAD_REQUEST`. `ExecBuild`, `ExecMod` and `ExecModClient` gain `studio_project_id` and
  `studio_revision`; an install, a build that named none and a version deployed before v2.73.0
  read `None`. `CrowdyStudioController` sends the open project and its saved revision on every
  draft test and live deploy, so a `mods` of your own takes the third argument.
- **The CLIENT half starter comes from the platform.** `client.exec.mod_client_starter(app_id)`
  returns the `client-half` crate. `create_crowdy_studio_starter_project(..., client_starter=)`
  takes it and renames its package to the CLIENT module; without it the CLIENT target is the SDK's
  copy. `CrowdyStudioController.create_project` asks `mods.mod_client_starter` when `mods` has it,
  and keeps the SDK's copy when the API host answers with `httpStatus` 503 (its toolchain
  predates the starter).
- **Studio's address.** `client.crowdy_studio.links()` (public `crowdyStudioLinks`) returns
  `CrowdyStudioLinks(origin, wallet_url)`: this tier's Studio, where a dock opens popups and sends
  a player for funds.

## 0.33.0

Vendors CrowdyCPP 0.85.0 and syncs CrowdyJS 18.32.0's schema and operations. **Needs ck-api
v2.70.0**: `client.chunks.get` and the bulk load select `Chunk.voxelsUpdatedAt`, which an older
Game API refuses.

- **A whole-chunk write wins on the server.** Game API v2.70.0 supersedes every voxel edit recorded
  at or before an `updateChunk` or a mod's `world.set_chunk`, so the chunk reads back as written,
  and reports the time as `voxelsUpdatedAt`. Chunk-state and LOD writes move only `updatedAt`. A
  grid read earlier and written back now erases the edits made since that read.
- **The chunk store dates a copy by that write.** `CachedChunk.stored_at` is the copy's
  `voxelsUpdatedAt`: the time of every voxel it has no entry for, so a chunk-state or LOD write no
  longer drops a newer change. It is None for a chunk not written whole since v2.70.0; then a copy
  and later changes are ordered by arrival, as the server shows any recorded edit over its grid.
- **`CachedChunk.row_at` (new) is the row's `updatedAt`.** `catch_up` reads a chunk again when its
  row moved, a chunk-state write included.
- **The native core's `hydrate` takes `voxels_updated_at_ms`** (None: date the copy by
  `updated_at_ms`, as before).
- **CrowdyCPP 0.85.0's limits** come with the vendored core: stored-chunk replies are held to the
  Game API's own limits before they are decoded. CrowdyPy's own GraphQL reads use httpx.

## 0.32.0

Vendors CrowdyCPP 0.84.0 (ChunkStore v3, the Unreal team's B1 to B8) and syncs CrowdyJS 18.31.1's
schema and operations. **Needs ck-api v2.69.0**: `client.chunks.get` selects each voxel state's
`updatedAt`, which an older Game API refuses.

- **The chunk store merges by the server's time.** Each voxel keeps the value the server confirmed
  last and when (a stored row's `updatedAt`, an entry's, a notification's time, a recorded edit's
  `createdAt`); a change older than the value held is dropped, and a time more than 5 minutes past
  this machine's clock counts as 5 minutes ahead. `chunks.confirmed_at(chunk, x, y, z)` reads it.
- **A change that arrives while a chunk loads is kept.** A bulk load and `hydrate` merge their copy
  under what arrived meanwhile; a newer change stays. A bulk row used to replace the grid outright.
- **Another client's edit goes under your unanswered edit**, which keeps showing until the server
  answers; a refusal or a timeout shows that edit (`VoxelEditRefusal.restored` is true whenever the
  voxel stopped showing yours). An echo matches by its value too: sender, sequence, voxel, type and
  state.
- **`catch_up(since, boxes=None)` covers every tracked chunk**, the never-stored (`missing`) ones
  included, in boxes of at most 17^3, or the boxes you pass (more than 64 returns False); the edits
  merge by their `createdAt` instead of re-reading each chunk. It returns whether anything was read.
- **`evict(chunk)` and `prune_if(predicate)`** forget chunks for a view that is not a cube; a chunk
  queued for write-back stays. **`hydrate` returns whether its copy was applied**: False for a chunk
  never stored, or one evicted while the read was out.
- **`stats()["bound_control_acks"]` and `["legacy_control_dropped"]`**: a realtime server v0.46.0
  acknowledges the bound control frames (`MessageType.CONTROL_BOUND_ACK`, 46), and a legacy 22 or 28
  on that assignment afterwards is dropped.

## 0.31.0

Vendors CrowdyCPP 0.83.0 (the Unreal team's hardening, A1 to A6). Nothing new is needed on the tier.

- **MessagePack maps with an array, map, binary or extension key fail to decode** (a kit actor state
  or a mod's reply): a key nested in keys was escaped again at every level, so about 130 bytes asked
  for gigabytes and froze or crashed the decoding thread. Number, boolean and nil keys still become
  their JSON text.
- **A NaN or an infinity in a decoded value is written as `null` in place** when the native core
  serialises it, instead of turning the whole value into `null`.
- **Unchanged keyframes of more than 8 actors no longer count as gameplay input** for
  `idle_release_guard_ms`, so a genuine idle release ends a session whose host keeps many actors'
  keyframes going.
- **A legacy `COMMAND_RECONNECT` (22) is paced** (`client.udp.connect(legacy_reconnect_window_ms=...)`,
  30 s): one per assignment, each at least a window after the last honoured one, the window
  doubling to 10 minutes; the rest are dropped and counted in
  `stats()["legacy_reconnects_suppressed"]`. `0` honours every verified one, as before.

## 0.30.0

CrowdyJS 18.30.0 and CrowdyCPP 0.82.0 (the ChunkStore rework). Box reads and `since` need ck-api
v2.67.0. **Breaking** for code that keeps `set_voxel()`'s return value or relies on a realtime
edit being written back.

- **`ensure_around` reads only what the store does not hold**, as boxes (`lowChunk`/`highChunk`)
  read in pages of the size the server applied; a chunk two pages return is applied once
  (`duplicate_page_chunks`). A step along one axis at range 8 reads the 289 chunks it uncovers.
  Range 0 reads one chunk. `CachedChunk` has `voxel_states_truncated` and `stored_at`.
- **`set_voxel()` returns an edit id, is paced, and is not written back.** At most
  `max_edits_in_flight` (128) are unanswered and `max_edits_per_second` (250) go out a second
  (`chunk_options`); the rest wait, already shown (`queued_edits`, `edits_in_flight`). The server
  records realtime edits, so the chunk is no longer queued for write-back (it was, whole).
- **A refused edit is undone.** One the server refuses, the connection does not take, or whose
  echo does not come back within `edit_timeout_ms` (10 s) puts the voxel back and reaches
  `on_edit_refused` as a `VoxelEditRefusal` (`reason` `refused`, `not_sent` or `timeout`,
  `restored`, `error_code`, `edit_id`).
- **A replaced chunk is read again** (`chunk_changed`, `reload_replaced_chunks`), and a seed queued
  for write-back gives way to it. **After the connection comes back**, `catch_up(since)` reads the
  last area's rewritten chunks and those with edits since 30 s before the drop
  (`catch_up_on_reconnect`).
- A hydration replaces the chunk's states and overlay with the stored copy's and keeps this
  client's unanswered edits over it (the native store's rule since CrowdyCPP 0.82.0).

## 0.29.0

CrowdyJS 18.29.0 and CrowdyCPP 0.81.0. It needs nothing new on the tier; the bound frames and
`chunk_changed` come from replication servers v0.45.0.

- **A server's reconnect command is honoured.** The native verifier had computed the HMAC of
  `COMMAND_RECONNECT` (22) over the type byte and the game token, while the replication servers
  sign the type byte alone, so no reconnect command ever verified: each counted in
  `stats()["hmac_failures"]` and the client stayed until its watchdog moved it.
  `wire.verify_command_reconnect` checks the servers' form.
- **Reconnect and release frames are bound to the assignment.** Each assignment draws a random
  8-byte nonce, which the capabilities message carries; a v0.45.0 server sends
  `COMMAND_RECONNECT_BOUND` (44) and `COMMAND_SESSION_RELEASED_BOUND` (45) with it inside the
  HMAC. One carrying another assignment's nonce, captured earlier and sent again, is dropped and
  counted in `stats()["stale_bound_control"]`. A verified bound idle release is final at once;
  `idle_release_guard_ms` applies only to the legacy 28, which older servers and the Game API's
  relay still send (the client cannot tell an older server from a replay, so it still accepts
  them).
- **`chunk_changed`** (handler name, `MessageType.CHUNK_CHANGED_NOTIFICATION`, 146): a chunk near
  the player was replaced as a whole by a hub's or mod's `world.set_chunk`;
  `notification.updated_at_ms` is its new `updatedAt`. Read it again. It arrives with or without a
  world session attached.

## 0.28.0

CrowdyJS 18.28.0 and CrowdyCPP 0.80.0. **It needs ck-api v2.67.0**: `game_apps.nearby_grids()`
selects `permissionKeys`, which an older Game API refuses as a whole query.

- **Region reads take a box.** `chunks.by_distance()` and `voxels.list_by_distance()` read either
  a cube (`centerCoordinate` and `maxDistance`) or a box (`lowChunk` and `highChunk`, both
  inclusive, in either order, at most 4,913 chunks). A box streams in only the slab a step
  uncovers: at range 8 a step along one axis reads 289 chunks instead of 4,913.
- **Pages are stable.** A cube comes nearest first and then by x, y, z, a box by x, y, z, so each
  chunk is on exactly one page; the answer's `limit` and `skip` are the ones applied (1,000 and 0
  by default), never null.
- **`since` on `chunks.by_distance()`** keeps only chunks whose stored row was written at or after
  it (`updateChunk`, `updateChunkState`, `updateChunkLods`). A voxel edit does not move it: read
  edits with `voxels.list_by_distance()`'s `since`.
- **`voxels.list()` pages**: `limit` (1-65,536, the default) and `skip`, ordered by position. It
  was newest first and unbounded. `chunks.voxel_list()` is its first page.
- **`game_apps.nearby_grids()` returns each grid's `permissionKeys` for the caller**, so a game can
  grey out a build tool before an edit is refused. The grid that decides a voxel edit is the
  smallest one covering its chunk (the lower `gridId` on a tie), and the edit needs
  `update_voxel_data` there.

## 0.27.0

CrowdyJS 18.27.0 and CrowdyCPP 0.79.0. It needs nothing new on the tier.

- **An idle release that arrives within a minute of this client's own gameplay input
  reconnects instead of ending the session**, and counts in
  `connection.stats()["idle_releases_after_input"]`. The release frame is signed over fixed
  bytes only, so one captured earlier verifies again for as long as the app token lives; a
  genuine one cannot follow input the server counted within the platform's shortest idle
  timeout (60 s). Gameplay input is what the server counts: actor updates whose payload changed,
  voxel edits, text, events, generic spatial and single-actor messages, audio, video and channel
  publishes; never heartbeats or capability notices. `client.udp.connect(idle_release_guard_ms=0)`
  makes every verified idle release final again.
- **A reassignment asked for in the same pass as an idle release no longer reassigns the next
  session right after `connect()`.**
- **The native chunk store keeps this client's unechoed edits over a stored copy it applies**
  (`ChunkStore.hydrate()`), so a copy read before the server recorded them does not undo them on
  the native side.

## 0.26.0

CrowdyJS 18.27.0 and CrowdyCPP 0.78.0. It selects nothing ck-api v2.64.0 lacks.

- **A password account made since 2026-11-11 gets no gameplay token until it confirms its
  email** (ck-api v2.65.0): `portal.mint_app_token`, `create_authorization_code` and `refresh`
  raise `EMAIL_CONFIRMATION_REQUIRED`, the player gate's last check. Accounts made before then
  and players an organization manages are not asked.
- **`crowdypy.is_email_confirmation_required_error(error)`** and
  **`crowdypy.EMAIL_CONFIRMATION_REQUIRED_CODE`** are new. A client that signs players up with
  `auth.register` checks it at the mint, tells the player to open the emailed link, offers
  `auth.resend_confirmation_email(email)` (always `True`), then mints again.

## 0.25.0

CrowdyJS 18.26.0 and CrowdyCPP 0.77.0. `apps.app()` and `apps.update()` select
`idleTimeoutSeconds` and `effectiveIdleTimeoutSeconds`, so they need ck-api v2.64.0 on the tier
(an older API refuses the fields with a GraphQL validation error).

- **A session released for idleness is final.** The replication server (v0.44.0) ends a session
  that sends no gameplay input (movement, edits, messages, voice, video; not heartbeats, and not
  keyframes repeating an unchanged state) for the app's idle timeout: 15 minutes unless the app
  sets its own with `apps.update()`'s `idleTimeoutSeconds` (60 to 86400, `0` for never, `None`
  for the default). The connection moves to the new `ConnState.INACTIVE` (6) and nothing
  reconnects it: the watchdog, the token refresh and reassignment stop. Call
  `client.udp.connect()` on the player's next input. Code that maps every `ConnState` needs the
  new member; `client.udp.connection_status()` reports it with `connected=False`.
- `crowdypy.wire.MessageType.COMMAND_SESSION_RELEASED` (28) and `crowdypy.wire.ReleaseReason`
  name the release and its reasons; the connection verifies and handles it, so a game reads only
  the state.

## 0.24.0

CrowdyJS 18.25.0 and CrowdyCPP 0.76.0. `apps.app()` and `apps.update()` select
`hasSafetyModerator`, and `platform.territory_policies()` selects `regionCode`, so they need
ck-api v2.61.0 on the tier (an older API refuses the fields with a GraphQL validation error).
Dev runs it with players from 13 admitted.

- **One change of type:** `crowdypy.errors.parental_consent_unavailable_of(error)` returns a
  `CrowdyParentalConsentUnavailable` or `None` instead of a boolean. Its `reason` is
  `not_configured` (the deployment has no consent service), `provider_refused` or
  `provider_unavailable` (the service refused or did not answer), or `None` from an API that
  does not say (v2.61.0 does not; the release after it does). `if
  parental_consent_unavailable_of(error):` works as before; replace a comparison with `True`.
- **Appointed moderators.** A player under 18 is refused `SAFETY_MODERATOR_REQUIRED`
  (`safety_moderator_required_of`, `SAFETY_MODERATOR_REQUIRED_CODE`) in an app that admits
  players under 18 while its organization has appointed no safety moderator: a member whose own
  role grants `moderate_safety` (an admin alone does not count). `apps.app()` reads
  `hasSafetyModerator`, whether it has one, for the organization's members (`None` for anyone
  else).
- **Regions.** A country Crowded Kingdoms checks by region (Ukraine today) needs the player's
  ISO 3166-2 region: `region` on the managed-player mint's input
  (`crowdypy.inputs.MintManagedPlayerTokenInput`) and on `ManagedPlayerAssertionClaims`.
  Without it, or in a blocked region, the sign-in is refused `TERRITORY_NOT_SUPPORTED`.
  `platform.territory_policies()` rows carry `regionCode` (`None` on a country's own row).
- **No refusal names an age** (`AGE_REQUIREMENT_NOT_MET` has no extensions), the same client
  is refused at sign-up and `auth.record_player_age` for 24 hours after one, an account that
  answers `record_player_age` under 13 is deleted, and an org-managed player said to be under
  13 is too.
- **A player's own records.** On an app with the safety log a player reads its own sessions
  with `input_log.sessions(app_id)` and `messages`; on an app that admits players under 18,
  `manage_apps` reads nothing more and moderators read the sessions a report covers.

The operator's `childSafetyReports`, `eraseAccount` and `recordParentalConsentWithdrawal` are
not wrapped. The schema is ck-api's at `dev/v2.61.0`.

## 0.23.0

CrowdyJS 18.24.0 and CrowdyCPP 0.75.0. Additive, but `users.me()`, `apps.app()` and
`apps.update()` now select the teen safety fields, so they need ck-api v2.60.0 on the tier
(an older API refuses the fields with a GraphQL validation error).

**The teen safety program (ck-api v2.60.0).** Every tier admits adults only until the
platform admits players from 13; the calls below work today and carry the rest.

- **Age and country.** `auth.register(..., birth_date=, country=, parental_confirmation=)`
  takes the answers of a neutral age screen (the date of birth and the country, no age shown,
  the parental line only for a player under 18). An account with no age
  (`users.me()["ageBracket"] == "unknown"`) gives it once with
  `auth.record_player_age(birth_date=, country=, parental_confirmation=)`; asking again is
  `CONFLICT`. Only the year and month are kept. `users.me()` reads `ageBracket` and `country`.
- **Documents.** `auth.player_legal_documents()` and `auth.app_required_documents(app_id)` are
  public; `auth.record_player_consents(accept_legal=True, app_id=..., method=...)` records the
  platform's and the app's documents (`attest_age_of_majority` is optional now), and
  `auth.player_legal_acceptance(app_id=...)` counts the app's. The call with both flags and
  nothing else sends the v2.35.0 document, so it still works against an older API. An app's
  admins set its own documents with `apps.set_required_documents(app_id, documents)`; the
  developer set is `auth.developer_legal_documents()`, `developer_legal_acceptance()` and
  `record_developer_consents(accept_developer_terms=True)`.
- **The gate's refusals,** in `crowdypy.errors` and on the package root, each with its
  `*_CODE`: `legal_acceptance_required_of` (its `missing_documents`), `age_required_of`,
  `age_requirement_not_met_of`, `territory_not_supported_of` (its `country`),
  `safety_log_required_of`, `parental_consent_unavailable_of`, `social_limit_reached_of`,
  `minecraft_verification_failed_of` (its `reason`) and `minecraft_verification_unavailable_of`.
  `age_requirement_not_met_of` is a boolean on purpose: it does not surface the `minimumAge` or
  `ageBracket` an older API sent, and a game must not show an age.
- **`client.safety`** (the app token, on the game client): `comm_settings`,
  `set_comm_settings`, `request_parental_consent`, `contacts`, `contact_requests`,
  `request_contact`, `accept_contact`, `remove_contact`, `blocks`, `block`, `unblock` and
  `file_report`. The platform enforces all of it; a player can only lower its scopes.
- **`client.moderation`** (also `client.admin.moderation`; `moderate_safety`, an identity
  session at the app's datacenter): `reports`, `resolve_report` and `escalate_report`. A
  moderator reads a reported session with `input_log.messages` on an app token.
- **The safety log.** `apps.recording(app_id)` (the app token works) says what is recorded, for
  the notice and the indicator. `apps.update` takes `replayLoggingRecordsVoice`,
  `replayLoggingRecordsVideo` and `minPlayerAge`; turning the log off in an app that admits
  players under 18 is `SAFETY_LOG_REQUIRED`.
- `platform.territory_policies()` (public) lists the countries the platform does not serve and
  the ones with a higher minimum age.
- **Org-managed players.** The organization's server passes `ageYears` and `country` to
  `mintManagedPlayerToken` (`crowdypy.inputs.MintManagedPlayerTokenInput`) or as the assertion's
  claims (`ManagedPlayerAssertionClaims`); both become required once players under 18 are
  admitted.
- `portal.minecraft_challenge(app_id)` and `portal.sign_in_with_minecraft(...)` serve Crowded
  Kingdoms' own apps only; any other app is `FORBIDDEN`.
- The operator fields (`setTerritoryPolicy`, `exportPlayerData`) are not wrapped.

**The Studio game editor (CrowdyJS 18.23.0).** A GitHub project the API classifies as a
Construct game (`CrowdyStudioGitHubLayout.kind == "CONSTRUCT_GAME"`) opens its repository
draft when the host passes `CrowdyStudioController(draft_store=factory)`, a factory that
returns the project's `crowdypy.studio.DraftStore`: `draft_store`, `when_editor_known`,
`refresh_repository_mode`, `reload_repository`, `open_repository_file`,
`update_repository_file`, `commit_repository`, `discard_repository_files`,
`resolve_repository_conflict`, the `repository_*` state fields and `REPOSITORY` file refs.
`crowdypy.studio.GitHubDraftStore` is the hosted backend, over `client.crowdy_studio_github`:
an overlay over the bound branch, published as one commit, which carries what does not
collide onto a moved branch and lists the rest as conflicts. It keeps the overlay in a
`DraftOverlayStorage` (`MemoryDraftOverlayStorage` by default; CrowdyJS's IndexedDB storage is
the browser's). Without a factory, or for a mod, nothing changes.
`client.crowdy_studio_github.get_files` reads up to 100 files at one commit and `commit_files`
writes up to 100 changes as one commit.

## 0.22.0

CrowdyJS 18.22.0 and CrowdyCPP 0.74.0. No breaking change, but `exec.instances` now selects
`orphaned`, so it needs Game API v2.58.0 on the tier (an older API refuses the field).

`ExecInstance.orphaned` is true when the instance's node type is not in the app's active
version. ck-exec 0.19 stops such an instance at once when a deploy or a rollback drops its
type, keeps its saved state for a version that deploys the type again, and drops the type
from `disabled_types`. It is `None` from a manager older than 0.19. The docstrings of
`deploy`, `activate_version`, `set_enabled` and `restart_type` say so.

## 0.21.0

CrowdyJS 18.21.0 and CrowdyCPP 0.73.0. No API change. An actor or voxel update still waiting
for its echo when the connection was reassigned (a move, `COMMAND_RECONNECT`, the watchdog)
had its echo sent to the session it left, and waited out its whole timeout. It is now resent
once, with a fresh sequence, as soon as the new session is connected. That is the send's one
retry, as the first-send retry is; audio, text and events are never resent.
`wait_for_sequence` is unchanged.

The Game API on the same tier refuses a gamertag or disambiguation with a control,
line-break or bidirectional-formatting character (`BAD_REQUEST`).

## 0.20.0

CrowdyJS 18.20.0 and CrowdyCPP 0.72.0. No API change. A replication server older than
v0.42.0 drops or refuses a session's first message while the session's permissions load, so
the first awaited send after `client.udp.connect()` or a reassignment (a move,
`COMMAND_RECONNECT`, the watchdog) used to fail or time out. Every `*_and_wait` now retries
the first awaited send of a session once, with a fresh sequence, when it is refused
`UNAUTHORIZED` or, for the actor and voxel updates the server echoes, when it times out
(`UDP_SEQUENCE_TIMEOUT`). Audio, text and events have no echo and succeed by timing out, so
their timeout is never retried. From v0.42.0 the server holds that first message until the
session is ready, so the retry does not fire; a warm-up send is no longer needed.

## 0.19.0

CrowdyJS 18.19.0 and CrowdyCPP 0.71.0. No API change. ck-api v2.56.0 makes a draining
instance easy to leave: it answers with the balancer's affinity cookie (`cks_ga`) expired,
so the next request is placed on an instance that is staying. `LbCookieStore` now forgets a
`cks_ga` that a response expires (an empty value, `Max-Age` of zero or less, or an `Expires`
in the past) instead of sending it again, and gains `clear()`, CrowdyJS's way of dropping
the affinity on a move.

## 0.18.0

CrowdyJS 18.18.0 and CrowdyCPP 0.70.0. No API change. ck-api v2.55.0 adds two app-level
permission keys, and the realtime servers enforce them:

- **`use_text_chat`** for proximity text (`client.udp.send_text_packet`, `World.send_text`,
  the replication connection's `send_text_packet`) and for text on a channel
  (`send_channel_message`, `send_ranged_channel_message`).
- **`use_direct_messages`** for `send_single_actor_message` and `World.send_to_actor`.

Without the key the server answers `UNAUTHORIZED` for the send's sequence number. Every
access tier that grants `access` has both: ck-api adds them when a tier is created or updated
(`client.app_access.create_tier` / `update_tier`) unless `applyCommunicationDefaults` is false,
and an operator backfilled the existing tiers. An app that wants some players without chat
removes a key from their tier.

Also from ck-api v2.54.0 and v2.55.0:

- `client.managed_players.delete` now erases the player's content within minutes; a legal hold
  on the player or its organization refuses it with `LEGAL_HOLD`.
- `client.apps.update(app_id, {"replayLoggingRecordsMedia": False})` leaves voice and video out
  of the app's recording (default true).
- The operator fields for account erasure and legal holds are not wrapped, as in CrowdyJS and
  CrowdyCPP: the SDK is for players, developers and org-admins.

## 0.17.0

CrowdyJS 18.17.0 and CrowdyCPP 0.69.0. Additive. ck-api v2.53.0 serves org-managed players on
dev, test and prod, and refuses an organization's managed sign-ins (both ways), refreshes and
provisioning with `ORG_LEGAL_ACCEPTANCE_REQUIRED` until an admin of the organization accepts
the Org-Managed Players Addendum in Studio.

- **`crowdypy.errors.org_legal_acceptance_required_of`** reads that refusal
  (`ORG_LEGAL_ACCEPTANCE_REQUIRED_CODE`). Neither the player nor the organization's server can
  fix it, so do not retry.
- **`client.managed_players.settings(org_id)`** also returns `termsVersion`, `termsUrl`,
  `termsAccepted`, `termsAcceptedVersion`, `termsAcceptedAt`, `termsAcceptedByUserId` and
  `viewerMayAcceptTerms`.
- **Fix:** `crowdypy.domains.portal.is_legal_acceptance_required_error` no longer matches the
  organization's code by its message: a managed player has no clickwrap to show.
- No wrapper for `acceptManagedPlayerTerms`, as in CrowdyJS and CrowdyCPP: it binds the
  organization, so a person accepts it in Studio.

## 0.16.0

CrowdyJS 18.16.0 and CrowdyCPP 0.68.0. Additive, and served on the dev tier only at the time
(every other tier answered `FEATURE_DISABLED` until ck-api v2.53.0): org-managed players, an
organization's own players that it signs in itself.

- **`client.portal.adopt_app_token(response)`** holds the app token the organization's server
  minted with its org token (`mintManagedPlayerToken`) and returns it as an
  `AppTokenResponse`; on a game client pass that to `client.set_app_token` so native UDP signs
  with it. It raises `ValueError` and holds nothing for a response without a token or with an
  org token (`cko_...`). There is no org-token mint wrapper, on purpose.
- **`client.portal.exchange_managed_player_assertion(app_id, assertion)`** trades an assertion
  the organization's sign-in service signed; public, and each assertion works once.
  `crowdypy.errors.assertion_rejected_of` reads the refusal's `reason`.
- **`client.managed_players`** (also `client.admin.managed_players`): `list`, `get`,
  `provision` (up to 500 a call), `update`, `end_sessions`, `delete`, `settings`,
  `signing_keys`, `register_signing_key` (a JWK with private members raises `ValueError` before
  any request; `publicJwk` may be a mapping), `revoke_signing_key`, `app_mods_enabled` and
  `set_app_mods`.
- `client.organizations.revoke_token(id, end_sessions=True)` also ends the sessions a token
  signed in. `crowdypy.errors.managed_player_not_allowed_of` reads `MANAGED_PLAYER_NOT_ALLOWED`.

## 0.15.0

CrowdyJS 18.15.0 and CrowdyCPP 0.67.4. Additive.

- **`chunks.set_voxel(..., optimistic=False)`**, CrowdyJS's `setVoxel({ optimistic: false })`:
  nothing changes locally and nothing is queued for write-back; the edit is applied when the
  server's echo of it arrives, so the cache holds only what the server accepted. The default
  (`True`) is the edit as before. The native core carries the flag since CrowdyCPP 0.67.4
  (`ChunkStore::setVoxel(..., optimistic)`).
- **`client.udp.send_generic_spatial(chunk, uuid, payload)`**: an app-defined spatial message
  (opcode 140) that the actors near `chunk` receive as `generic_spatial`; CrowdyJS 18.15.0's
  `udp.sendGenericSpatial`. The replication connection had `send_generic_spatial` already.

## 0.14.2

CrowdyJS 18.14.0 and CrowdyCPP 0.67.3. No breaking change. `PlayerWalletAPI.charges()` is
deprecated and warns (`DeprecationWarning`), as the `playerUsageCharges` field it wraps is: it
reads the cents-era hourly rows, which the lossless ledger does not write. Read
`transactions()`: each `usage_debit` entry is one usage charge. The schema's billing
descriptions are 18.14.0's. The vendored native core moves from CrowdyCPP 0.66.0 to 0.67.3;
the replication client it binds is unchanged.

## 0.14.1

CrowdyJS 18.13.0 and CrowdyCPP 0.66.0. Additive. A paused app, an app switched off, and a type switched off used to arrive as a bare denial. They are now `AppPaused`, `AppDisabled`, and `TypeDisabled`.

## 0.14.0

CrowdyJS 18.13.0 and CrowdyCPP 0.66.0. Additive: the economy, which lives in hub state and is
not a ledger (HS-52); the `player` and `market` starters need ckx-sdk 0.12.0.

- **`kit.player`** (`PlayerKit`), the caller's own hub, keyed by `player_id` (pass it to
  `client.kit()` or let the kit ask who the player is): `watch(*parts)`, `me`, `rules`,
  `profile_of`, `on_event`, and the stores `profile`, `inventory`, `wallet`, `progress`, filled
  as they are read. Its views: `kit.inventory` (`items`, `count`, `discard`, `take_mail`),
  `kit.wallet` (`balances`, `balance`), `kit.progression` (`on_level`, `profile_of`),
  `kit.achievements` (`list`, `on_unlock`), `kit.quests` (`list`, `accept`, `claim`, `step`),
  `kit.crafting` (`recipes`, `craft(recipe, times)`), `kit.loot` (`tables`, `open`),
  `kit.production` (`view`, `collect`).
- **Markets**: `kit.shops.at(key)` (`vendors`, `buy`, `sell`), `kit.market.at(key)` (`book`,
  `order(item=, side=, price=, count=)`, `cancel`, `orders` mirrored) and `kit.trades.at(key)`
  (`open`, `offer`, `accept`, `decline`, `mine` mirrored).
- **`KIT_CODES["UNAVAILABLE"]`**: a hub refuses a change it could not finish because another hub
  did not answer and keeps no receipt; the kit sends a call with an action id again.

## 0.13.0

CrowdyJS 18.12.0 and CrowdyCPP 0.65.0. Additive: a kit module per ck-exec genre starter
(ckx-sdk 0.11.0, which the tier's compute toolchain must carry; `kit.topology` lists, builds and
deploys them like the others). Against an app that does not run one, its calls are refused with
`NotFound` (the app has no such node type).

- **The modules.** `kit.leaderboards.board(name)` (`view` mirrored, `top(limit=, offset=)`,
  `around(player=, radius=)`, `me`, `season`; `submit`, `configure`, `roll` for developers),
  `kit.tables.table(key)` (`table` mirrored, `hand` private, `join`, `start`, `play(card, suit)`,
  `draw`, `pass_`), `kit.tactics.battle(key)` (`move(x, z)`, `attack`, `end_turn`, `my_units`),
  `kit.encounters.encounter(key)` (`build(x, z)`, `hit`), `kit.minigames.duel(key)` (`throw`,
  `rematch`), `kit.instances.run(key)` (`open(seed=, party=)`, `invite`, `join`, `enter`,
  `descend`, `abandon`), `kit.arenas.arena(key)` (`join(hero_class)`, `start`, `move(x, z)`,
  `cast(ability, x, z)`), `kit.racing.race(key)` (`pos`, `ghost`) and `kit.racing.ball(key)`
  (`claim`, `pass_`, `shoot`), `kit.territory.map(key)` (`join(faction)`, `reset`) and
  `kit.territory.zone(key)`. `pass` is a Python keyword, so it is `pass_`.
- **Node types** a game deployed under other names go in `nodes=`: `leaderboard`, `deck`,
  `tactics`, `director`, `minigame`, `instance`, `arena`, `race`, `ball`, `territory`, `zone`.
- **Positions the hub keeps.** `move` / `pos` answer `[x, z]`, the position the hub's movement
  warden kept, and go without an action id: the next report replaces a lost one.

## 0.12.0

CrowdyJS 18.11.0 and CrowdyCPP 0.64.0. Additive. The kit's typed clients drive the ck-exec
starter hubs, whose server half is `ckx_sdk::kit` (ckx-sdk 0.10.0): the tier's compute toolchain
must carry it (dev's v1.12.0 does) and the app must run the starters (`kit.topology.deploy`).

- **The modules.** `kit.world` (`conditions` and `nodes` mirrored; `state`, `harvest`, and
  `schedule` / `cancel` for developers), `kit.matchmaking.queue(name)` (`join(rating, party=...,
  leader=...)`, `leave`, `accept`, `decline`, `status`, `configure`, `place`, `watch` / `unwatch`,
  `on_matched`), `kit.sessions.open(key)` (`watch`, `join`, `ready`, `start_game`, `act`,
  `configure`, `current_turn`, `is_my_turn`, `state` mirrored), `kit.npcs.area(key)` /
  `area_at(x, z)` (`mobs`, `npcs`, `pets`, `attack`, `talk`, `adopt`, `rename`, `summon`,
  `dismiss`, `release`, `my_pets`), `kit.topology` (`pack`, `types`, `plan(select,
  overrides=...)`, `deploy`; `kit_manifest_problems`), `kit.spectate.observe(uuid, chunk)` (a
  heartbeat to `run()` beside the game), `kit.emotes` (`send`, `parse`: client event 101 with
  `{"emote", "targetUuid"}`) and `kit.shards`. Replies are the hub's msgpack as Python values:
  snake_case keys as the hub sends them, and a hub's integer-keyed maps (a session's `scores`) keep
  integer keys.
- **Refusals.** A hub's `kit:<code>:` refusal raises `KitError` (a `CrowdyExecError` with status
  `AppError`): branch on `code`, show `text`. `KitError.from_error` and `kit_error_code` read one
  out of any exec error.
- **The runtime.** `kit.runtime` (`KitRuntime`) is one exec connection for every module, opened
  on first use: as the player with an app token, or as a developer with `developer=True`. It paces
  what it sends to `call_budget` (100) a `budget_window_ms` (10 s), holds as long as a `Busy` "rate
  limited" refusal says, sends a call again when it did not run (`Busy`, `RateLimited`) or when it
  carries an action id and its outcome is unknown (`DeadlineExceeded`, `Unavailable`, `Moved`), at
  most `retries` (2) times, and refuses a 257th subscription with code `limit`. `call(...,
  action=True)` sends a fresh `action_id` the hub answers once.
- **Mirrors.** `HubState`, `CollectionMirror` (`list`, `member`), `PrivateState` (read with a
  caller-scoped call, again on a `changed` that names the player) and `WritableKitStore`. A mirror
  takes a new snapshot on another epoch, a gap in a collection's `seq`, and a reconnect. In the
  blocking client the resync a push or a reconnect starts runs on a thread of its own
  (`run_detached`), because those handlers run on the connection's reader thread.
- **Realtime.** `decode_kit_actor_state` and `kit_actor_lanes` for the actors hubs show,
  `KIT_EVENT_TYPES`, `parse_kit_server_event`; `crowdypy.kit.wire` adds events 99 (encounter), 100
  (possession) and 101 (emote) with their parsers and `EVENT_APP_FIRST` (1000).
- **Exec reconnects** wait half their backoff plus up to as much again at random, in both
  connections, so the players of a host that went away do not all dial at once.
- `tests/fixtures/kit-protocol.json` is ck-exec's golden record of the starters (by way of
  CrowdyJS); `tests/unit/test_kit_protocol.py` replays it through a gateway that answers only the
  next recorded step, with both clients. The parity gate reads CrowdyJS `src/kit/modules/` too.

## 0.11.0

CrowdyJS 18.10.0 and CrowdyCPP 0.63.0. Additive.

- **Access that ends ends for good.** ck-exec 0.16 closes a session with code `4403` (now
  `EXEC_CLOSE_ACCESS_ENDED`) and the reason when what it rests on ends: the player's access
  (suspended, revoked, an expired grant), their session (signed out, everywhere too, or the app's
  authorization withdrawn), or the account (blocked). `ExecConnection` and `AsyncExecConnection`
  treat it as final: `on_access_ended(listener)` is called once with the reason, the call in flight
  fails `Denied`, and the connection does not reconnect. Until 0.10.0 it redialed, and the redial
  was refused (HTTP 401 "access ended") after one retry. Tell the player; connect again only once
  they hold access again.
- **Channel and team bans.** `client.channels.ban(group_id, user_id, reason=None)` /
  `unban(group_id, user_id)` and the same on `client.teams`, with the group's `manage_members`
  permission (never the group's owner, never yourself). A banned user is removed, stops receiving
  the channel, and joining, requesting to join and being added are refused with
  `GROUP_MEMBER_BANNED` until the ban is lifted; leaving or being removed does not lift it.
- **Two refusal readers.** `account_blocked_of(error)` returns `CrowdyAccountBlocked(blocked_until)`
  for `ACCOUNT_BLOCKED` (a platform operator blocked the account: every request and sign-in is
  refused; `blocked_until` is set for a timed block), and `group_member_banned_of(error)` is `True`
  for `GROUP_MEMBER_BANNED`. Neither is fixed by retrying. `ACCOUNT_BLOCKED_CODE` and
  `GROUP_MEMBER_BANNED_CODE` name the codes.
- `blockAccount`, `unblockAccount` and `accountBlock` are super-admin operations and are not
  wrapped (`docs/parity-matrix.md`).

## 0.10.0

CrowdyJS 18.9.0 and CrowdyCPP 0.62.0. Additive, with one floor: every sessions read selects
`InputLogSession.missingRecords`, so `client.input_log.sessions` needs the Game API release after
v2.40.2 (an older one refuses the selection).

- **`missingRecords`** on every recorded session: inputs the replication server accepted that
  never reached the log (an overloaded server or a broker outage). 0 when the recording is
  complete as far as it is known; `None` on one recorded before the count existed. A lost end of
  the recording cannot be counted: that session closes as `unrecorded`.
- **End reasons.** `endReason` may also be `logging_off`, `shutdown`, `paused` (recording paused
  while the app's logging setting could not be confirmed; a later record reopens the session) or
  `unrecorded`; the `sessions` docstring says what each means.
- **Retrying a read.** `INPUT_LOG_TEMPORARILY_UNAVAILABLE` and `INPUT_LOG_RATE_LIMITED` carry
  `extensions["retryable"]`: retry with the same cursor after a short back-off, a bounded number
  of times. A malformed cursor, or one from another session, is `BAD_USER_INPUT`.
- **Stopping a read** (CrowdyJS's `signal`): cancel its task, or wrap it in `asyncio.timeout`. The
  request is closed, which frees its share of the server's reads (one per user, two per app and
  per org at a time); the client's own timeout applies either way. CrowdyCPP 0.62.0's
  `CancelToken` is the C++ form; CrowdyPy's GraphQL client is Python's, so it needs none.
- **`INPUT_LOG_FUNDS_NEEDED`** on `client.apps.update(app_id, {"replayLoggingEnabled": True})` carries
  `extensions["requiredMicrousd"]` and `["spendableMicrousd"]`: the balance turning logging on
  needs and what the org wallet can spend.
- The vendored CrowdyCPP adds `Errc.Cancelled` beside the codes the replication layer reports;
  nothing in the native client returns it.

## 0.9.1

A patch release with the same API as 0.9.0, the same CrowdyJS (18.8.0) and CrowdyCPP (0.61.0) pins.

- **`client.input_log` sends a session filter's `userId` as a string**, the decimal string every
  id is on the wire. An `int` used to go out as a JSON number.
- **Its docstrings say when a read is retryable.** From the Game API release after v2.40.2,
  `InputLogAPI.messages` answers `INPUT_LOG_TEMPORARILY_UNAVAILABLE` when the log cannot be read
  right now and `INPUT_LOG_RATE_LIMITED` while another read of yours is running; both carry
  `extensions.retryable`, so retry with the same cursor after a short back-off.

## 0.9.0

CrowdyJS 18.8.0 and CrowdyCPP 0.61.0. Additive, with one floor: the build documents select
`ExecBuild.sdkVersion`, so `exec.build`, `build_status`, `wait_for_build`, `mod_build`,
`mod_client_build`, `mod_build_status` and `wait_for_mod_build` need ck-api v2.40.2 (an older
one refuses the selection).

- **`ExecBuild.sdk_version`**: the version of `ckx-sdk` the platform compiled the build against
  (`crowdy-client-sdk` for a CLIENT half), from the toolchain of the API instance that ran it. The
  platform points a crate at its own copy of the SDK whatever version the crate names, so this,
  not your manifest, says what your code was checked against. `None` until the build starts.

## 0.8.0

CrowdyJS 18.7.0 and CrowdyCPP 0.60.0. Additive, with reads that change for values they used to
get wrong (wide voxels) and one new floor: every token mutation (`portal.mint_app_token`,
`exchange_code`, `refresh`) selects `runtimeGate`, so 0.8.0 needs the ck-api release after
v2.39.0 that serves it; an older one refuses the selection. Channel audio and the echo of your
own voxel edits need replication server v0.37.0.

- **Voice helpers** (`crowdypy.media`), an optional convention for what an audio payload
  carries: a 10-byte little-endian header in front of each codec frame (version 1, codec 0 raw,
  1 Opus 48 kHz mono or 2 G.711 µ-law 8 kHz, `u16` seq, `u32` timestamp in codec samples,
  the frame's duration in ms, and the talk-spurt flags `VoiceFlag.SPURT_START` and
  `SPURT_END`).
  - `encode_voice_header(VoiceHeader(...))` and `encode_voice_packet(header, frame)` write it;
    `decode_voice_packet(packet)` returns `None` for a packet shorter than 10 bytes or of
    another version, and never raises on bytes from the network.
  - `VoicePacketizer(codec, frame_ms, *, seq=0, timestamp=0)` numbers one sender's frames
    across the seq and timestamp wraps (`packetize(frame, last=)`, `skip(frames)` for
    silence).
  - `VoiceJitterBuffer(target_delay_ms=60, max_frames=64, reset_after_ms=200)`:
    `push(key, packet, now_ms)` answers `"buffered"`, `"late"`, `"duplicate"` or
    `"malformed"`, and `pull(key, now_ms)` / `poll(now_ms)` return the due `VoicePlayout`s in
    seq order, a gap (`frame` `None`) for each frame that never came.
  - CrowdyCPP's implementation runs natively. Arguments are checked as CrowdyJS checks them, so
    an option or field out of range raises `ValueError` where CrowdyCPP would clamp it.
  - The helpers replay CrowdyJS's `voice-frames.json` byte for byte.
  - No codec ships, and the wheel links none: which codec an app uses, and the library that
    encodes it, is the app's choice.
- **Channel audio** (party and guild voice).
  - `client.udp.send_channel_audio(channel_id, uuid, payload)` sends message type 35, the
    channel message's layout and signing with its own type byte, at most 1,024 bytes. It needs
    the channel's `send_voice` and the player's `use_voice_chat`; without them the server
    answers `UNAUTHORIZED` for the returned sequence. The sender gets no echo.
  - Members receive message type 36, standalone or bundled, on the new `channel_audio` handler
    of `udp.subscribe` (`notification.channel_id`, the sender's `uuid`, `payload`).
  - In the World Stores it is `session.on("channel_audio", ...)`; the channel inbox does not
    get it. Key a jitter buffer by channel and sender, so one player in two channels is two
    streams.
  - `channels.create`, `grids.create_channel` and `GridScope.channels.create` take
    `members_can_speak` (default false), which gives the member role `send_voice`.
    `GridScope.channels.send_audio(channel_id, uuid, payload)` sends on the grid's channels.
  - Underneath are `ReplicationConnection.send_channel_audio`, and
    `crowdypy.wire.encode_channel_audio` and `ChannelAudioNotification` (from `parse_datagram`)
    for a custom transport.
- **App-defined spatial messages** (`GENERIC_SPATIAL_1`, 140) reach
  `session.on("generic_spatial", ...)` while a World Stores session is attached
  (CrowdyCPP's `onGenericSpatial`). Without a session, `udp.subscribe`'s `generic_spatial`
  already received them.
- **`session.on("voxel_update", ...)`** fires for every inbound voxel edit after
  `session.chunks` merged it, with its sender, voxel and state: CrowdyCPP's `onVoxel`, for a
  game that keeps its own world. It includes the echo of your own edits; compare the uuid and
  sequence with your send's.
- **`ChunkStore` keeps wide voxel types and other addresses.** Positions and types are the app's
  signed 16-bit values, which the platform does not check.
  - An edit the 16x16x16 one-byte grid cannot hold (a type outside 0-255, a position outside
    0-15) is kept whole in the chunk's overlay. That covers a realtime update, a hydrated
    `voxelStates` entry and a local `set_voxel`.
  - `ChunkStore.overlay(chunk)` returns the overlay as `ChunkOverlayVoxel(x, y, z,
    voxel_type, state)` values keyed by `voxel_key(x, y, z)` (`"x:y:z"`), and `voxel_type_at`
    and `voxel_state_at` read it first.
  - What changes: hydration no longer stores a type outside 0-255 truncated (300 used to read
    as 44), and keeps an entry outside 0-15 instead of skipping it. `voxels()` holds 0 under
    an in-grid voxel whose type is in the overlay.
  - `set_voxel` keeps a position outside 0-15 in the overlay and sends it, where it used to be
    refused. It raises `ValueError`, before anything changes or is sent, for a position or type
    outside 16 bits or a state over 1,024 bytes (`crowdypy.wire.assert_voxel_edit`,
    `VOXEL_STATE_MAX_BYTES`).
  - `udp.send_voxel_update` and `ReplicationConnection.send_voxel_update` refuse a state over
    1,024 bytes (`CrowdyReplicationError`, `InvalidArgument`); the server refuses one with
    `INVALID_REQUEST`.
- **The echo of your own voxel edit.** Replication server v0.37.0 delivers every accepted edit
  back to its sender. `ChunkStore` matches the echo to the `set_voxel` that sent it (sender,
  sequence, voxel) and does not apply it again, so a local edit fires `on_chunk_changed` once.
  The echo is applied only when another client's edit of the voxel arrived in between (the
  server ordered yours last).
- **Hydration goes through the native store.** `ChunkStore.hydrate()` hands each loaded chunk
  to CrowdyCPP's `ChunkStore`, which puts the entries the grid cannot hold in the overlay. An
  entry without a state now clears the voxel's state, also one a local `set_voxel` gave it (0.5.1
  kept that until the next realtime update). `voxel_state_at` reads the native cache only, and
  `prune_beyond` keeps a dirty chunk's states and overlay as well as its grid.
- **UDP error 33, `APP_PAUSED`** (`crowdypy.wire.ErrorCode.APP_PAUSED`): the replication
  server refuses a paused app's sends.
- **Pause and access refusals.**
  - `crowdypy.is_app_paused(gate)` reads `AppTokenResponse.runtime_gate` (`AppRuntimeGate`,
    `status` and `reason`) and the `runtimeGate` of `server_status.game_client_bootstrap`.
    Anything but `ACTIVE` is paused. A paused app still mints, so check before entering the
    world.
  - `crowdypy.app_paused_of(error)` reads `APP_PAUSED` (`reason`).
  - `crowdypy.access_refusal_of(error)` reads `ACCESS_REVOKED`, `ACCESS_SUSPENDED`
    (`suspended_until`) or `ACCESS_NOT_GRANTED`.
  - `crowdypy.actor_exists_of(error)` reads `ACTOR_EXISTS` (`owned_by_caller`).
  - Each reader takes a raised `CrowdyGraphQLError` or one raw error entry. The `*_CODE`
    constants name the codes.
- **New API wraps.**
  - `users.player_profile(user_id)` and `users.player_profiles(user_ids)` return the public
    `userId`, `gamertag` and `disambiguation`. `player_profiles` takes at most
    `PLAYER_PROFILES_MAX` (100) ids, raises `ValueError` above that, and sends nothing for
    none. `users.get` documents that another user's private fields come back `None`.
  - `app_access.suspend(app_id, user_id, until, idempotency_key=None)` takes a timezone-aware
    `datetime` or an ISO-8601 string. With it come `unsuspend` and
    `resync_tier_grid_permissions` (`manage_access_tiers`), and `suspendedUntil` on every
    access record.
  - `exec.restart_type(app_id, node_type)` returns `ExecRestartResult(node_type, stopped)`
    (`manage_compute`). `ExecAppStatus` gains `budget_pause_reason`, `max_instances`,
    `max_reserved_mb`, `instance_limit`, `instances` and `reserved_mb`.
  - `apps.get` and `apps.update` carry `claimOwnerKeys`, chunk reads `voxelStatesTruncated`,
    and `game_client_bootstrap` `runtimeGate` and `wildernessWritesOpen`.
- The keyframe and heartbeat defaults stay. Idle players on different servers meet at the first
  full update after joining (replication server v0.37.0).

## 0.7.0

CrowdyJS 18.6.0 and CrowdyCPP 0.59.0. Additive.

- **The input log.** An app with replay logging on has every client input the realtime
  servers accept recorded. `client.input_log.sessions(app_id, *, first=, after=, filter=)`
  lists the app's recorded sessions, newest first (`edges`, `pageInfo`, `totalCount`; a
  session is one game token's inputs), and `client.input_log.messages(app_id, game_token_id,
  *, first=, after=, filter=)` reads one session's inputs, oldest first. `body` is the client
  message in base64 without its authentication tail (`decode_base64` gives the bytes), and
  `sizeBytes` is what stored input logs are billed on. Keep paging while
  `pageInfo.hasNextPage` is true: a page can be short, or empty, when it reached the server's
  time or scan limit. Both are game plane (the app-scoped client). A player reads their own
  sessions, and a holder of `manage_apps` reads every one; without it, listing another
  user's sessions is `FORBIDDEN` and reading another user's session is `NOT_FOUND`. Both
  answer `INPUT_LOG_UNAVAILABLE` on a deployment without input logging, and `messages` also
  answers it, retryable with the same cursor, when the log cannot be read right now.
- **`replayLoggingEnabled`** is selected on every app read. Turning it on with
  `client.apps.update` is refused with `INPUT_LOG_FUNDS_NEEDED` unless the org's wallet has a
  spendable balance or the org is exempt from billing.

## 0.6.0

CrowdyJS 18.5.0 and CrowdyCPP 0.58.0. Additive.

- **Distance-limited channel messages.**
  `client.udp.send_ranged_channel_message(channel_id, uuid, payload, *, chunk, max_distance)`
  publishes to a channel but reaches only the members whose own actor is within
  `max_distance` chunks of `chunk`. Distance is the straight line between chunk coordinates,
  inclusive: 0 reaches only the origin chunk, and 5 reaches a member 3 chunks east and 4
  north but not one 4 east and 4 north (about 5.66). It takes the same right as
  `send_channel_message`, and members receive the ordinary `channel_message`, so receivers
  change nothing. A member with no actor of its own is not reached, nor is the sender.
  `max_distance` is 0 to `crowdypy.wire.CHANNEL_RANGED_MAX_DISTANCE` (2^31 - 1); the origin's
  app is the connection's. Underneath it is
  `ReplicationConnection.send_ranged_channel_message(channel_id, uuid, payload, chunk,
  max_distance)`, and `crowdypy.wire.encode_ranged_channel_message` encodes the
  CHANNEL_MESSAGE_RANGED_REQUEST (32) for a custom transport. It needs a replication server
  that serves message type 32; one that does not delivers nothing.
- **The terms and age gate** (CrowdyJS 18.4.0). Since ck-api v2.35.0 no gameplay token
  (`portal.mint_app_token`, `portal.create_authorization_code`, `portal.refresh`) is issued
  until the player has agreed to the current required legal documents and attested that they
  are at least 18, or the age of majority where they live if higher; the refusal is
  `LEGAL_ACCEPTANCE_REQUIRED`, which `crowdypy.is_legal_acceptance_required_error` reads.
  Show your own two checkboxes, linking each document, then call
  `client.auth.record_player_consents(accept_legal=True, attest_age_of_majority=True)` before
  minting; `client.auth.player_legal_acceptance()` says whether that is still needed.
  `client.auth.register` takes `accept_legal` and `attest_age_of_majority`, and an account
  registered with both `True` starts accepted. Record them only for a player who ticked both
  boxes: they are the player's agreement. Against an older API the two new calls fail as
  GraphQL validation errors.

## 0.5.1

CrowdyJS 18.2.0 and CrowdyCPP 0.56.0. No API change; one behaviour fix.

- **Chunk loads keep recorded voxel edits** (OI-2026-10-02-006). Since ck-api v2.33.0 every
  voxel edit recorded for a chunk (a hub's or mod's `world.set_voxels`, `updateVoxel`, a
  realtime voxel update) arrives only in the chunk's `voxelStates`, never in its `voxels`.
  `ChunkStore.hydrate()` now applies each entry's voxel type at its voxel, also on a chunk
  stored with `voxels: null`, and an entry without a state clears the hydrated state there.
  `ensure_around()` no longer reloads a chunk it already holds when a bulk load around a new
  center returns it again; prune the chunk to load it afresh. Turn on
  `hydrate_voxel_states` to see hub and mod edits after a reload.
- A state a local `set_voxel` gave a voxel is not cleared by a later hydration that says the
  voxel has none: the native core keeps it until the next realtime update there.

## 0.5.0

CrowdyJS 18.1.0 and CrowdyCPP 0.55.0. Additive, plus one refusal that is a security fix.

- **The ck-exec connect token goes only to a gateway on the estate.** `client.exec.connect`
  and `connect_as_developer` dial a gateway only when `exec_gateway_refusal` (in
  `crowdypy.domains.exec`) passes it. That means `ws` or `wss` without credentials (only
  `wss` under an `https` game API), on the estate of the game API or of this release's default
  origin (two IP addresses only when equal), or a loopback gateway for a loopback game API.
  Any other gateway the game API names is refused before the token leaves the process, with
  `CrowdyExecError("Unavailable", "refusing the gateway …")`. `AsyncExecConnection.open` and
  `ExecConnection.open` still dial what they are given. The rule answers the 19 cases CrowdyJS
  and CrowdyCPP check (`exec-gateway-cases.json`).
- **A refused upgrade carries the gateway's answer.** HTTP `401` (a token it will not take) is
  `Denied` and anything else `Unavailable`, each with the gateway's reason, as in "the
  gateway refused the connection (HTTP 401: bad signature)". Both used to be `Unavailable`
  "connecting … failed".
- **Open grids:** `GameAppsAPI.open_permissions(app_id, grid_id)` and
  `set_open_permissions(input)` (`manage_apps`) cover the keys a grid grants every player with
  access to the app. An empty list closes it.
- CrowdyCPP 0.55.0 also builds on Windows when `<windows.h>` comes first (its `far` and
  `near` macros broke a session header).
- New live suite `tests/e2e/test_e2e_open_grid_exec_gateway.py`, which runs as a throwaway
  org admin with `CROWDY_E2E_THROWAWAY_OWNER=1`.

## 0.4.1

Documentation only; nothing the package does changed. Still CrowdyJS 18.0.4 and CrowdyCPP
0.54.0.

- The README, which PyPI shows, carries the current tier pins and an example of installing a
  wheel straight from a GitHub release.
- The roots CrowdyPy wraps beyond CrowdyJS are described precisely: CrowdyJS's portable API
  sends none of them, CrowdyCPP covers them, and CrowdyJS's in-browser agent does send the
  two provider-consent roots and the model-usage root.
- 0.4.1 is the first version PyPI receives from the release workflow, by trusted publishing.

## 0.4.0

Headless Crowdy Studio and full CrowdyJS parity. Additive; still CrowdyJS 18.0.4 and
CrowdyCPP 0.54.0.

- **`crowdypy.studio`.**
  - `CrowdyStudioController` is CrowdyJS's controller on asyncio, and
    `CrowdyStudioController.for_client(client, app_id=, grid_id=)` builds one over a
    client.
  - Its state is an immutable `CrowdyStudioState`, replaced on every change; `subscribe`
    to follow it. Autosave, retries and the polled surfaces are timers on the running
    loop.
  - A CLIENT target runs in the `broker_factory` you pass: a host for the attached CLIENT
    half. Without one, a CLIENT run fails with a message saying so.
  - A cancelled agent operation raises `CrowdyStudioError`, the module's error class.
- **Studio helpers.**
  - `StudioLayoutController` persists CrowdyJS's layout JSON.
  - `parse_rustc_diagnostics` parses build logs.
  - `create_crowdy_studio_starter_project`, `github_new_repository_url` and
    `parse_client_tick_interval_ms` port their CrowdyJS namesakes.
  - `canonical_json`, `digest_canonical_json` and `project_content_hash` compute the
    approval digests CrowdyJS computes.
- **The roots CrowdyCPP covers and CrowdyJS's portable API leaves out:**
  - `AuthAPI.confirm_email` and `resend_confirmation_email`;
  - `UsageAPI.org_summary`, `app_projection` and `org_projection`;
  - `AppsAPI.compute_budget`, `set_compute_budget` and `clear_compute_budget`;
  - `MarketplaceAPI.app_listing_versions`;
  - CrowdyCPP's narrow `CrowdyStudioAPI` mutations: `save_project_metadata` (fields
    left `UNCHANGED` keep their value), `save_project_files`, `set_project_archived`,
    `set_personal_library_file_archived` and `publish_common_file`;
  - the new `client.crowdy_studio_agent` (`CrowdyStudioAgentAPI`): provider consent,
    model usage and the agent policy.
- **`crowdypy.player_host`.** The typed observation contract a game implements so tooling
  can read the player it controls:
  - `PlayerHostAdapterV1` and the observation, capability and command types;
  - CrowdyJS's schemas for them, generated verbatim from CrowdyJS;
  - `validate_json_schema_value` and `assert_bounded_json_schema`, which give CrowdyJS's
    verdict on every value;
  - the agent error vocabulary (`CrowdyAgentError`, with CrowdyJS's message redaction).
- **The parity gate is strict.** A portable gap fails the build.

## 0.3.0

The World Stores, the Game Kit, the ck-exec gateway and GraphQL subscriptions. Additive,
except for one fix to the blocking client (the last item). Still CrowdyJS 18.0.4 and
CrowdyCPP 0.54.0.

- **World Stores** (`crowdypy.stores`, `create_world_session(game, app_id)` over a
  connected `game.udp`) bind CrowdyCPP's `WorldSession`. `session.tick()` applies every
  notification since the last tick to the stores natively, runs your actor's send loop and
  reaping, and then fires your callbacks. The stores are:
  - `self` (`LocalActorStore`: join, set and patch state, send-on-change with keyframes and
    heartbeats, `last_ack` / `last_error` / `status`);
  - `actors` (`RemoteActorStore`: staleness, sample history, `on_join` / `on_leave` /
    `on_update`, native lanes filtered by `state[offset] & mask == value`, and
    `snapshot()` columns);
  - `chunks` (`ChunkStore`: real-time voxel merge, optimistic `set_voxel`, `ensure_around`
    / `hydrate` from the Game API, write-back with CrowdyJS's refuse-or-retry rules, and an
    `on_missing` worldgen hook);
  - `errors`, `direct_inbox`, `channel_inbox` and `events`.

  `HostTracker`, `SaveStateStore` and `AvatarStateStore` make their GraphQL calls from the
  session's timers. Nothing a tick does waits on the network.
- **Codecs** (`crowdypy.codecs`): `json_codec`, `raw_codec`, `text_codec`, and
  `struct_codec`, which declares a fixed layout and decodes a whole lane's states at once
  into a numpy structured array (`codec.decode_many(snapshot.state_offsets,
  snapshot.state_data)`).
- **`client.world(app_id).actor()`** (`WorldClient` / `ActorClient`): an actor that
  remembers its chunk after `join`, over `client.udp`.
- **The Game Kit** (`crowdypy.kit`, `client.kit(app_id)`):
  - parties, guilds and chat rooms (`kit.social`);
  - the 48-byte engine pose (`encode_engine_pose`, `engine_pose_codec`), and
    `engine_lanes()` as native lane filters;
  - the engine event parsers;
  - `run_optimistic_action`.
- **The ck-exec gateway** (`crowdypy.exec_gateway`): `client.exec.connect(app_id)` and
  `connect_as_developer` return a connection with `call` (msgpack), `call_raw`,
  `subscribe`, `ping` and `on_reconnect`.
  - It redials with backoff and renews its subscriptions, and follows a `Moved` reply to
    the new host. The frames match the platform's shared fixture.
  - `AsyncExecConnection` runs in asyncio; `ExecConnection` is the blocking form.
- **`GraphQLSubscriptions.for_client(client)`**: `graphql-transport-ws` subscriptions
  authenticated as CrowdyJS's are.
- **Fix: the blocking client raises and returns the async client's classes.** Before,
  every class in a generated module was a copy, so `except
  crowdypy.PortalConsentRequiredError` did not catch what `crowdypy.sync.CrowdyClient`
  raised. A class with no async code (errors, result structs, records) is now one class in
  both clients.

## 0.2.0

Native UDP replication: CrowdyCPP's connection, now at CrowdyCPP 0.54.0, bound for Python.
Additive; still CrowdyJS 18.0.4.

- **`client.udp`** has CrowdyJS's UdpAPI methods (`connect`, `disconnect`,
  `connection_status`, every `send_*` and `send_*_and_wait`, `send_video_frame`,
  `flush_sends`, `subscribe`), sent as signed datagrams straight to the replication
  server the Game API assigns rather than through the GraphQL UDP proxy. Defaults per
  message type are CrowdyJS's (actor updates: 8 chunks, exponential decay; audio and video:
  1 chunk). Payloads are `bytes`, not base64, and sends return the sequence number.
- **`connect(app_token)`** takes the `AppTokenResponse` from `portal.mint_app_token`; the
  native client needs its token id and expiry as well as the token. `client.set_app_token(
  minted)` installs one on a game client (the bearer and `client.app_token`), so
  `connect()` can then be called without it.
- **`*_and_wait`** resolves on the send's echo (only actor and voxel updates echo) and, as in
  CrowdyJS, raises `CrowdyRealtimeError` with `code` set to the server's error name
  (`UNAUTHORIZED`, ...) or to `UDP_SEQUENCE_TIMEOUT`.
- **The connection lifecycle runs natively.** Assignment and token refresh are GraphQL
  calls the native side asks Python to make. A proactive refresh names the current server,
  so the socket is kept when the Game API installs the new token there. A failed
  assignment tries endpoint re-discovery once. `move_to_datacenter` re-assigns the UDP
  session, and `refresh_gameplay_token()` with a live connection quiesces it and resumes it
  under the new token. `aclose()` also closes the connection.
- **`crowdypy.replication`** is the layer underneath, for games that drive it themselves:
  - `AsyncReplicationConnection`, and `ReplicationConnection` for code without an event
    loop (`poll()` / `wait()`), both with a `SessionProvider` of your own.
  - `NotificationBatch`: the events one poll drained, as zero-copy columns (numpy arrays
    when numpy is installed, `memoryview` otherwise), or `Notification` objects one at a
    time.
  - `send_actor_updates` / `send_spatial_batch`: many entities in one call, with the GIL
    released once.
  - `stats()`, and `manual_pump=True` with `pump()`.
- **`crowdypy.media`**: `fragment_frame`, `VideoFrameAssembler` (including `ingest_batch`
  for a whole batch at once), `parse_video_fragment_header`, `is_newer_frame_id`.
- **`GridScope.send.*` and `GridScope.channels.send`** check the grid box and send on
  `client.udp`.
- `benchmarks/` measures it against CrowdyCPP on the same machine. A batch of 200 entity
  updates costs 1.06x CrowdyCPP's `sendActorUpdate` per entity, and Python receives two
  million verified notifications a second in batches. See `benchmarks/README.md`.

## 0.1.0

The first release. CrowdyPy follows CrowdyJS 18.0.4 (the pinned commit in
`pyproject.toml`) the way CrowdyCPP does, and runs its native core on CrowdyCPP 0.53.0.

- **The client.** `AsyncCrowdyClient` (asyncio) and its generated blocking twin
  `CrowdyClient`, one origin, the two-token model, the full CrowdyJS error hierarchy
  (`CrowdyGraphQLError.code`, `CrowdyAppUnavailableError`, `CrowdyUserCodeFaultError`
  with `player_fault_of`), the `WRONG_DATACENTER` move with one retry, the sticky
  load-balancer cookie and endpoint re-discovery (`discovery_url`).
- **Names.** Every CrowdyJS method is the snake_case of its name (`mintAppToken` ->
  `mint_app_token`, `listConnection` -> `list_connection`); domains likewise
  (`client.appAccess` -> `client.app_access`). `register` and `delete` keep their names.
- **Big integers** are decimal strings on the wire, as everywhere on the platform; methods
  accept `int` or `str` for a `BigInt` argument and send the string.
- **Typed results where they carry credentials.** `auth.login` returns `AuthResponse` and
  `portal.mint_app_token` / `refresh` / `exchange_code` return `AppTokenResponse`; their
  reprs never show the token. Other results are plain `dict`s, decoded with msgspec.
- **Inputs** are generated msgspec structs (`crowdypy.inputs`); a plain mapping keyed by the
  GraphQL field names works too.
- **The wire codec** (`crowdypy.wire`) is CrowdyCPP's, byte-identical to CrowdyJS's
  serializer on the shared fixtures.
- **Grid scope.** `client.grid(app_id, grid_id)` returns a `GridScope`: `mint_token()` (which
  learns the grid box), `contains()` / `assert_contains()` (raising `GridScopeError`) and the
  grid's channels. Its replication sends (`send.*`, `channels.send`) arrive with the
  connection in 0.2.0.
- **A response without its root field** raises `CrowdyProtocolError`, where CrowdyJS hands
  back `undefined`.
- **Moves stay in the estate.** A `WRONG_DATACENTER` move or a re-discovery answer is
  followed only to a host in the current endpoint's estate (`crowdypy.estate`), since the
  bearer token follows the move; anything else is refused and the error surfaces. CrowdyCPP
  bounds moves the same way; CrowdyJS bounds only its relay reconnects.
- **Licenses.** The wheels link OpenSSL statically, so the distribution is
  `MIT AND Apache-2.0`; every license ships in the wheel's metadata.
- **Not in a non-browser SDK** (as in CrowdyCPP): hosted browser sign-in navigation
  (`portal.signIn`, `handleSignInCallback`, `handleAuthorizeRequest`), the Crowdy Games
  shell bridge and bundle hosting, the Studio browser UI, the in-browser agent pane and the
  Web Worker player runtime. `docs/parity-matrix.md` lists every exclusion with its reason.
  Crowdy Games was retired on 2026-10-29. Its shell bridge and bundle hosting were
  browser-only, no Python wrapper is planned, and developers now host their games on their
  own origins.

Not in 0.1.0, and listed as portable gaps in `docs/parity-matrix.md` until they landed:
the native replication connection, video frames and traffic metrics (0.2.0); the World
Stores, the ck-exec gateway connection, the Game Kit and the subscriptions client (0.3.0);
the headless Studio, and the roots CrowdyCPP covers beyond CrowdyJS (0.4.0).
