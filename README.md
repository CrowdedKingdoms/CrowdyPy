# CrowdyPy

The official Python SDK for **Crowded Kingdoms**: typed clients for the platform's one
GraphQL API (identity, studio administration, world data, ck-exec) and a native UDP
replication core.

CrowdyPy follows the [CrowdyJS](https://github.com/CrowdedKingdoms/CrowdyJS) API surface
(the same domains, the same two-token model, the same error codes) the way
[CrowdyCPP](https://github.com/CrowdedKingdoms/CrowdyCPP) does, with Python names
(`mintAppToken` is `mint_app_token`). Its realtime path is CrowdyCPP's native replication
client, bound with [nanobind](https://github.com/wjakob/nanobind) and shipped inside the
wheel. Python never touches a datagram.

**v0.47.0: Player AI Agent Studio Hub & Control.** Extends `client.agents` with owner readiness (`readiness`), session-only model provider consent (`set_model_provider_consent`), searchable external-agent app picker (`external_agent_apps`), active billable model discovery (`available_models`), per-agent controller ACLs (`controllers`, `controlled_agents`, `set_access_mode`, `grant_controller`, `revoke_controller`, `my_controller_policy`), remote command queue and live telemetry (`send_command`, `commands`, `poll_commands`, `ack_command`, `report_heartbeat`, `live_status`), and per-agent spend caps, usage, and audit history (`usage`, `set_spend_cap`, `audit_events`), requiring Application API v2.109.0. Mirrors CrowdyJS 18.47.0 and vendors CrowdyCPP 0.101.0.

**v0.46.0: AI agents.** Adds `client.agents` for revocable `cka_` credential sign-in (`sign_in`, passing the credential per-request only and adopting the 30-minute app token and `player_pass`) plus owner/organization agent and credential management, `apps.set_agent_policy`, `managed_players.list(is_agent=...)`, and public `isAgent` fields across user/profile/safety-report models (Application API v2.108.0). Mirrors CrowdyJS 18.46.1 and vendors CrowdyCPP 0.100.0.

**v0.45.0: the sign-in line.** When more players sign in than the platform can take at that moment, a managed player's sign-in is refused `PLATFORM_BUSY` with a place in a line, an estimated wait, and a ticket (Application API v2.99.0). `sign_in_queue_of(error)` reads that refusal; `portal.exchange_managed_player_assertion` and `sign_in_with_minecraft` take the ticket as `queue_ticket`; `portal.sign_in_queue(tickets)` reads up to 1,000 places in one call; and `wait_in_sign_in_line` tries, tells you the place, waits what the platform asked, and tries again. No existing call changes, and a sign-in that is given no ticket sends what 0.44.1 sent. See [the sign-in line](#the-sign-in-line). Mirrors CrowdyJS 18.45.0 and vendors CrowdyCPP 0.99.0.

**v0.44.1: 0.44.0 for test and production.** No call is added or changed, and a program written for 0.44.0 runs as it is. The vendored core is CrowdyCPP 0.98.1 (0.98.0 stayed on dev), the pin is CrowdyJS 18.44.1, and `schema.gql` is the Application API's at v2.100.0. Receiving on a connection is as fast as with 0.43.0 again: 0.44.0 delivered about 7% fewer notifications a second, from one line of the vendored core's receive path, which CrowdyCPP 0.98.1 moved out of line (`benchmarks/README.md`). 0.44.0 stayed on dev, so this is the first release after 0.42.1 on test and production. It needs what 0.44.0 needs.

**v0.44.0: a refused send names its player, a notice says a carried player changed, and Application API v2.97.0.** From realtime servers v0.52.0 a fleet session is sent every refusal with the carried player its send was for (`send_refused`, with `named`, `carried`, and `message_type`) and a notice when something about a carried player changed (`player_changed`). The session asks for both unless you switch them off (`named_refusals`, `player_notices`), and an earlier realtime server ignores the request. `fleet_sessions.player_changes` says when each player's teams and channels, contacts and blocks, communication settings, and app state last changed, and `fleet_sessions.read_player` reads them in one request with the player's token. `voxels.list_by_distance` answers `completeThrough`, the mark to pass as the next `since`, and still works against an Application API before v2.97.0. `exec.status` and `exec.instances` say which hubs the platform is holding back, and a call to one is refused with `start_failed`, which nothing sends again. No request and no socket follows a redirect. **From this release `voxels.count`, `usage.app_graphql_operations`, `exec.instances`, and `exec.status` need Application API v2.97.0**, and `fleet_sessions.player_changes` and `usage.org_token_operations` are new with it. Application API v2.97.0 and ck-exec 0.28.0 are on dev since December 2, 2026, and realtime servers v0.52.0 since December 3, 2026. Test and production run earlier releases, where those six calls are refused. Run live on dev on December 4, 2026. Vendors CrowdyCPP 0.98.0; schema at CrowdyJS 18.44.0. See [A refused send names its player](#a-refused-send-names-its-player), [A notice says a carried player changed](#a-notice-says-a-carried-player-changed), and [MIGRATION.md](MIGRATION.md).

**v0.43.0: the player pass.** Every call that answers an app token answers the player's pass with it (`player_pass`), and `portal.player_pass()` answers one for a token in hand. A game server shows it on its hub connection with `hubs.vouch(player, pass_)`, and an app chooses with `exec.set_call_as_policy(app_id, True)` to take a call for a player only with that player's pass. A refused call reads as `pass_required()` or `pass_invalid()`. The SDK never vouches by itself: a hub server before ck-exec 0.27.0 ends a session that sends the frame. Needs Application API v2.96.0 for every call that answers an app token, because those calls now select `playerPass`, and ck-exec 0.27.0 on the hub servers for `vouch` and the setting. Both have been on dev, test, and prod since December 2, 2026. The pass is proven live on dev with CrowdyJS and CrowdyCPP, and this SDK's live suite has not run it yet. Not in this release: a sign-out does not end a pass before its expiry, 30 minutes at most. Vendors CrowdyCPP 0.97.1; schema at CrowdyJS 18.43.0. See [A call for a player can need the player's pass](#a-call-for-a-player-can-need-the-players-pass) and [MIGRATION.md](MIGRATION.md).

**v0.42.1: 0.42.0 with CrowdyCPP 0.96.1 vendored.** 0.42.0 stayed on dev, and 0.42.1 is the 0.42 release for test and prod. It needs what 0.42.0 needs, and your code needs no change. One thing behaves differently: the hub gateway that `client.exec.connect` dials is refused when its host or port has a percent sign or a character outside ASCII (`crowdypy.estate.why_host_not_plain`, the check the follow rule makes). Vendors CrowdyCPP 0.96.1; schema at CrowdyJS 18.42.0. See [MIGRATION.md](MIGRATION.md).

**v0.42.0: open fleet sessions are listed, recorded voxel edits are counted and removed, and a game client stays on an address that answers.** `fleet_sessions.list(org_id)` lists an organization's open fleet sessions, an admin of the organization closes any of them with `fleet_sessions.close`, and `managed_players.settings` reports `fleetSessionsOpen`. `voxels.count` counts an app's recorded voxel edits, and `voxels.delete` and `voxels.delete_until_complete` remove them; a removal is a dry run unless the input says `dryRun` false. `portal.refresh` sends a refresh again when no answer came, and the client's requests follow the address a refresh's answer names. A client built with `discovery_url` re-discovers after three requests in a row got no answer, and follows no answer onto an address it could not reach (`client.rediscover_away_from`). Needs Application API v2.95.0; the address in a refresh's answer is meant for v2.95.1 and later. Vendors CrowdyCPP 0.96.0; schema at CrowdyJS 18.42.0. See [A game client stays on an address that answers](#a-game-client-stays-on-an-address-that-answers) and [MIGRATION.md](MIGRATION.md).

**v0.41.0: a refused keepalive is reported once, and a wait on a server's hint ends in 30 seconds.** From realtime servers v0.51.0, the server refuses a keepalive where the player has no `access`; the connection, the world session, and the fleet session report the refusal once (`not_present`) and say when the report ends. `connection.last_assignment_failure()` and `ExecConnection.last_connect_failure()` keep the Application API's refusal code and its `retry_after_ms`. A fleet session's table has a limit (`table_limit`, `table_full`), its silence timeout goes down to 3,000 ms, and `refresh_input()` names an IPv4 or an IPv6 server. From Application API v2.90.0, every app-token answer has `user_id`, and `managed_players.delete_many` deletes up to 100 players in one call. Vendors CrowdyCPP 0.95.0; schema at CrowdyJS 18.41.0. See [MIGRATION.md](MIGRATION.md).

**v0.40.0: fleet sessions for an organization's game servers.** A game server opens one realtime session with the organization's org token (`client.fleet_sessions`), carries its players on it (`crowdypy.fleet`), and reaches hubs as itself (`client.exec.connect_as_server`, `call_as`). A player who moves between the organization's servers signs in once. Needs Application API v2.89.0 or later, realtime servers v0.50.3, and ck-exec 0.25.0 for the hub connection, and a Crowded Kingdoms operator switches fleet sessions on for an organization. See [Game servers: fleet sessions](#game-servers-fleet-sessions) and [MIGRATION.md](MIGRATION.md).

**v0.39.1: a dropped build-status read no longer ends a Studio deploy.** `CrowdyStudioController`'s build wait and `exec.wait_for_mod_build` read the status again after no answer, an HTTP 5xx or 429 that is not the API's answer, or `PLATFORM_BUSY`, and a CLIENT-only project's mod listing and mod starter get one more try. A refusal still ends the wait. See [MIGRATION.md](MIGRATION.md).

**v0.39.0: the Game API is now the Application API.** Results carry `application_api_url` / `application_api_ws_url` beside the deprecated `game_api_url` / `game_api_ws_url`, which go on January 1, 2027; needs Application API v2.85.0. See [MIGRATION.md](MIGRATION.md).

**v0.38.0: choose whose voice and video each player receives.** From replication server v0.49.0, `client.udp.set_speakers(voice=[...], video=[...])` names the actors a player receives spatial voice and webcam video from (`None` for everyone again); streams a list leaves out are neither sent nor billed. See [MIGRATION.md](MIGRATION.md).

**v0.37.0: a speaker's own voice and video stop coming back.** From replication server v0.48.0 a session is not sent its own spatial voice and video; `client.udp.set_own_media_echo(True)` asks for the copy and `False` stops it, for a game that confirms capture by playing back what came round (`own_media_echo=True` on `connect` is the starting value). The same server counts keepalives as data in. See [MIGRATION.md](MIGRATION.md).

**v0.36.0: an organization's cap of apps.** `app_limit_reached_of(err)` reads Game API v2.80.0's `APP_LIMIT_REACHED` (an organization without a funded wallet or auto-billing past 10 apps) as `CrowdyAppLimitReached(limit, max)`, and the exec status reports the compute ceiling an unfunded organization's apps share. Vendors CrowdyCPP 0.89.0; schema at CrowdyJS 18.35.0.

**v0.35.0: a full channel says so.** `group_limit_reached_of(err)` reads Game API v2.77.0's `GROUP_LIMIT_REACHED` (a join, an add or a creation past a channel or team cap) as `CrowdyGroupLimitReached(limit, max)`, and `payment_method_required` no longer counts wallet funds. Vendors CrowdyCPP 0.88.0 and follows CrowdyJS 18.34.0; works with every Game API on dev, test and prod. See [MIGRATION.md](MIGRATION.md).

**v0.34.0: a mod knows the Studio revision it runs.** `client.exec.mod_build` and `mod_client_build` take the Studio project and saved revision a crate is (`ExecStudioSource`), and the build, the mod version and the CLIENT half deployed from it report them; the Studio controller sends them. `client.exec.mod_client_starter` is the platform's CLIENT half starter, which a new project's CLIENT target now starts from, and `client.crowdy_studio.links()` is this tier's Studio origin and wallet page. Vendors CrowdyCPP 0.87.0 and follows CrowdyJS 18.33.0; needs Game API v2.73.0. See [MIGRATION.md](MIGRATION.md).

**v0.33.0: a voxel's time is its chunk's whole-chunk write.** The chunk store dates a copy's voxels by `voxelsUpdatedAt` (Game API v2.70.0, where an `updateChunk` or `world.set_chunk` supersedes older edits), so a chunk-state or LOD write drops no newer change; `CachedChunk.row_at` orders copies. Vendors CrowdyCPP 0.85.0. Needs ck-api v2.70.0. See [MIGRATION.md](MIGRATION.md).

v0.32.0: CrowdyCPP 0.84.0's chunk store. The store merges by the server's time (`chunks.confirmed_at`): an older change is dropped, a change made while a chunk loads survives the copy, another client's edit goes under your unanswered one, `catch_up(since, boxes=None)` covers every tracked chunk and merges edits by their time, `evict` and `prune_if` prune any view, and `hydrate` returns whether it applied. After a v0.46.0 server acknowledges the bound control frames, legacy reconnects and releases are dropped. Needs ck-api v2.69.0. See [MIGRATION.md](MIGRATION.md).

**v0.31.0: hardening from CrowdyCPP 0.83.0.** MessagePack keys that are containers are refused (a nested key blew up memory), a NaN serialises as `null` in place, unchanged keyframes of many actors are not gameplay input, and a legacy reconnect command is paced (`legacy_reconnect_window_ms`). See [MIGRATION.md](MIGRATION.md).

**v0.30.0: the ChunkStore rework.** `ensure_around` reads only what is missing, as boxes, paged; `set_voxel` is paced and returns an edit id, and an edit the server refuses or never echoes is undone (`on_edit_refused`); a replaced chunk is read again and a reconnect catches up; realtime edits are no longer written back. CrowdyJS 18.30.0 and CrowdyCPP 0.82.0. See [MIGRATION.md](MIGRATION.md).

**v0.29.0: reconnect commands verify, bound control frames, and `chunk_changed`.** A server's `COMMAND_RECONNECT` verifies again; against replication servers v0.45.0 the reconnect and release frames carry a per-assignment nonce under their HMAC, so one captured earlier is refused (`stats()["stale_bound_control"]`); `chunk_changed` reports a chunk a hub's or mod's `world.set_chunk` replaced. CrowdyJS 18.29.0 and CrowdyCPP 0.81.0. See [MIGRATION.md](MIGRATION.md).

**v0.28.0: region reads.** `chunks.by_distance()` and `voxels.list_by_distance()` take a box (`lowChunk`, `highChunk`) as well as a cube, pages are stable and answer the paging applied, `since` filters a chunk read, `voxels.list()` pages, and `game_apps.nearby_grids()` returns your own `permissionKeys`. Needs ck-api v2.67.0. CrowdyJS 18.28.0 and CrowdyCPP 0.80.0. See [MIGRATION.md](MIGRATION.md).

**v0.27.0: a replayed idle release cannot end a playing player's session.** An idle release that arrives within a minute of this client's own gameplay input reconnects instead of going `ConnState.INACTIVE` (`idle_release_guard_ms`, counted in `stats()["idle_releases_after_input"]`), and a reassignment left over from the session that ended no longer reassigns the next one. The native chunk store keeps unechoed local edits over a stored copy. CrowdyJS 18.27.0 and CrowdyCPP 0.79.0. See [MIGRATION.md](MIGRATION.md).

**v0.26.0: a new account confirms its email.** Since ck-api v2.65.0 a password account made since 2026-11-11 gets no gameplay token until it opens the link `auth.register` emailed: minting raises `EMAIL_CONFIRMATION_REQUIRED`, which `crowdypy.is_email_confirmation_required_error` reads. Tell the player to check their inbox, offer `auth.resend_confirmation_email(email)`, then mint again. Accounts made before then and players an organization manages are not asked. CrowdyJS 18.27.0 and CrowdyCPP 0.78.0. See [MIGRATION.md](MIGRATION.md).

**v0.25.0: a session released for idleness is final.** The replication server ends a session that sends no gameplay input for the app's idle timeout (15 minutes unless the app sets its own `idleTimeoutSeconds` with `apps.update()`; `0` turns it off), and the connection moves to `ConnState.INACTIVE` instead of reconnecting: call `client.udp.connect()` on the player's next input. It needs ck-api v2.64.0 on the tier. CrowdyJS 18.26.0 and CrowdyCPP 0.77.0. See [MIGRATION.md](MIGRATION.md).

**v0.24.0: appointed moderators, regions, and the consent refusal's reason.** ck-api v2.61.0 refuses a player under 18 `SAFETY_MODERATOR_REQUIRED` in an app whose organization has appointed no safety moderator (`crowdypy.errors.safety_moderator_required_of`; `apps.app()` reads `hasSafetyModerator` for the organization's members), checks some countries by region (`region` on an org-managed player's mint and assertion, `regionCode` on `platform.territory_policies()`), and says why parental consent cannot be requested: `parental_consent_unavailable_of` now returns a `CrowdyParentalConsentUnavailable` with its `reason`, or `None`. An age refusal at sign-up stops the same client for 24 hours. It needs ck-api v2.61.0 on the tier. CrowdyJS 18.25.0 and CrowdyCPP 0.76.0. See [MIGRATION.md](MIGRATION.md).

**v0.23.0: teen safety.** ck-api v2.60.0's age, territory and documents gate, and a player's own safety controls. `auth.register` takes the age screen's `birth_date`, `country` and `parental_confirmation`, `auth.record_player_age` gives an account its age once, and `crowdypy.errors` reads the gate's refusals (`age_requirement_not_met_of` is deliberately a boolean: no refusal names an age). `client.safety` holds the voice and video scopes, contacts, blocks, a parent's consent and reports; `client.moderation` is the app's moderators'; `apps.recording` is what the notice and the indicator show. Org-managed players carry `ageYears` and `country`. It also brings CrowdyJS 18.23's Studio game editor (`CrowdyStudioController(draft_store=...)`). It needs ck-api v2.60.0 on the tier. CrowdyJS 18.24.0 and CrowdyCPP 0.75.0. See [MIGRATION.md](MIGRATION.md).

**v0.22.0: a deploy's dropped node types.** `exec.instances` returns `orphaned`, true for an instance whose node type the app's active version no longer deploys: ck-exec 0.19 stops such an instance at once when a deploy or a rollback drops its type, and keeps its saved state. It needs Game API v2.58.0 on the tier. CrowdyJS 18.22.0 and CrowdyCPP 0.74.0. See [MIGRATION.md](MIGRATION.md).

**v0.21.0: a send waiting across a reassignment is resent then.** An actor or voxel update still waiting for its echo when the connection is reassigned is resent as soon as the new session is connected, rather than at its timeout, since its echo went to the session it left. That is its one retry; audio, text and events are never resent. CrowdyJS 18.21.0 and CrowdyCPP 0.73.0. See [MIGRATION.md](MIGRATION.md).

**v0.20.0: a session's first awaited send is not lost.** Every `*_and_wait` retries the first awaited send of a session once, with a fresh sequence, when it is refused `UNAUTHORIZED` or, for the echoed actor and voxel updates, when it times out: how a replication server older than v0.42.0 answers a session's first message (v0.42.0 holds it until the session is ready). CrowdyJS 18.20.0 and CrowdyCPP 0.72.0; no API change. See [MIGRATION.md](MIGRATION.md).

**v0.19.0: a draining instance is left at once.** Game API v2.56.0 expires the balancer's affinity cookie on a draining instance's responses; CrowdyPy forgets the expired cookie, so the next request lands on an instance that is staying. CrowdyJS 18.19.0 and CrowdyCPP 0.71.0; no API change. See [MIGRATION.md](MIGRATION.md).

**v0.18.0: text chat and direct-message keys, and the recording switch.** Game API v2.55.0 adds the app-level `use_text_chat` and `use_direct_messages` keys: without them the realtime servers refuse a player's text, channel text and direct messages with `UNAUTHORIZED`. A tier that grants `access` gets both unless `applyCommunicationDefaults` is false, and `replayLoggingRecordsMedia` leaves voice and video out of an app's recording. Deleting a managed player now erases its content, and a legal hold refuses it with `LEGAL_HOLD`. See [MIGRATION.md](MIGRATION.md).

**v0.17.0: the Org-Managed Players Addendum.** ck-api v2.53.0 serves org-managed players on every tier, once an admin of the organization has accepted the addendum in Studio; until then its sign-ins and refreshes answer `ORG_LEGAL_ACCEPTANCE_REQUIRED`, which `crowdypy.errors.org_legal_acceptance_required_of` reads, and `client.managed_players.settings(org_id)` says where the organization stands. CrowdyJS 18.17.0 and CrowdyCPP 0.69.0. See [MIGRATION.md](MIGRATION.md).

**v0.16.0: org-managed players.** An organization that runs its own accounts signs its players in itself: its server mints a player's app token with an org token, or its sign-in service signs an assertion. A device holds the first with `client.portal.adopt_app_token(response)` (it refuses an org token, which stays on the organization's server; there is no org-token mint wrapper) or trades the second with `client.portal.exchange_managed_player_assertion(app_id, assertion)`, and gives the result to `client.set_app_token`. `client.managed_players` is the organization's administration. CrowdyJS 18.16.0 and CrowdyCPP 0.68.0. See [MIGRATION.md](MIGRATION.md).

**v0.15.0: a voxel edit that waits for the server, and opcode 140 from `client.udp`.** `chunks.set_voxel(..., optimistic=False)` changes nothing locally until the server's echo of the edit arrives; `client.udp.send_generic_spatial` sends an app-defined spatial message. CrowdyJS 18.15.0 and CrowdyCPP 0.67.4. See [MIGRATION.md](MIGRATION.md).

**v0.14.2: CrowdyJS 18.14.0 and CrowdyCPP 0.67.3.** `player_wallet.charges()` is deprecated: read `transactions()`, whose `usage_debit` entries are the usage charges.

**v0.14.1: the exec socket names a paused app and a switched-off app or type.** `AppPaused`, `AppDisabled`, and `TypeDisabled`. Still CrowdyJS 18.13.0 and CrowdyCPP 0.66.0.

**v0.14.0: the economy (CrowdyJS 18.13.0, CrowdyCPP 0.66.0).** `kit.player`, the caller's own
`player` hub, and its views `kit.inventory`, `kit.wallet`, `kit.progression`,
`kit.achievements`, `kit.quests`, `kit.crafting`, `kit.loot` and `kit.production`; markets by
name: `kit.shops.at(key)`, `kit.market.at(key)` and `kit.trades.at(key)`. It lives in hub state
and is not a ledger. A change refused `unavailable` is sent again with its action id. They need
ckx-sdk 0.12.1 in the tier's compute toolchain (dev: v1.15.0).

**v0.13.0: the genre starters (CrowdyJS 18.12.0, CrowdyCPP 0.65.0).** Nine more kit modules,
one per ck-exec genre starter: `kit.leaderboards.board(name)`, `kit.tables.table(key)` (the
caller's hand as private state), `kit.tactics.battle(key)`, `kit.encounters.encounter(key)`,
`kit.minigames.duel(key)`, `kit.instances.run(key)`, `kit.arenas.arena(key)`,
`kit.racing.race(key)` / `ball(key)` and `kit.territory.map(key)` / `zone(key)`, in both clients.
They need a compute toolchain with ckx-sdk 0.11.0 on the tier.

**v0.12.0: the Game Kit on ck-exec (CrowdyJS 18.11.0, CrowdyCPP 0.64.0).** `client.kit(app_id)`
gains typed clients for the ck-exec starter hubs, the client half of the game kit whose server
half is `ckx_sdk::kit`: `kit.world` (conditions and resource nodes mirrored, harvests, liveops for
developers), `kit.matchmaking.queue(name)` (parties matched whole), `kit.sessions.open(key)` (lobby
to result), `kit.npcs.area(key)` (mobs, NPCs, players' pets), `kit.topology` (compose, check, build
and deploy the starters), and `kit.spectate`, `kit.emotes` and `kit.shards`. They share one exec
connection (`kit.runtime`) that paces calls under the gateway's limit, resends only what is safe
and mirrors topics with resync on gaps, epochs and reconnects; a hub's refusal is a `KitError`
with its `code`. Both clients have it: the blocking one runs a mirror's resync beside the
connection's reader thread. Exec reconnects wait with jitter. See [MIGRATION.md](MIGRATION.md).

**v0.11.0: access that ends ends for good, and channel and team bans (CrowdyJS 18.10.0, CrowdyCPP
0.63.0).** A host's `4403` close (ck-exec 0.16: the player was suspended, revoked, signed out or
blocked) is final: `ExecConnection.on_access_ended` hears the reason, the call in flight fails
`Denied`, and the connection does not redial. `client.channels.ban` / `unban` and
`client.teams.ban` / `unban` manage bans, and `account_blocked_of` / `group_member_banned_of` read
the two refusals. See [MIGRATION.md](MIGRATION.md).

**v0.10.0: the input log says what it lost (CrowdyJS 18.9.0, CrowdyCPP 0.62.0).** Every session
from `client.input_log.sessions` carries `missingRecords`, the inputs the replication server
accepted that never reached the log, which needs the Game API release after v2.40.2. Its
docstrings name the new end reasons (`paused` among them), the two read refusals worth retrying
with the same cursor, and how to stop a read nobody will see: cancel its task, which closes the
request and frees its server read share. See [MIGRATION.md](MIGRATION.md).

**v0.9.1: the input log's session filter sends `userId` as a string, and its reads document when
to retry.** See the 0.9.1 bullet below; 0.9.0 added the SDK a build compiled against.

**v0.8.0: voice, channel audio, wide voxels, and pause and access refusals (CrowdyJS 18.7.0, CrowdyCPP 0.60.0).**
- Voice: `crowdypy.media`'s voice helpers (an optional 10-byte header per codec frame,
  `VoicePacketizer`, `VoiceJitterBuffer`), and `client.udp.send_channel_audio()` with the
  `channel_audio` handler, which reaches every member of a channel wherever they are (party
  and guild voice).
- World Stores: `ChunkStore` keeps voxel edits the 16x16x16 one-byte grid cannot hold in an
  overlay, and applies the echo of your own edit once. `session.on("voxel_update")` and
  `session.on("generic_spatial")` reach a game that keeps its own world.
- Refusals: `crowdypy.is_app_paused()` reads the runtime gate that tokens and the bootstrap
  carry, and `app_paused_of`, `access_refusal_of` and `actor_exists_of` read the new refusals.
- New calls: `users.player_profile(s)`, `app_access.suspend` and `unsuspend`, and
  `exec.restart_type`.
- 0.9.0: every build (`exec.build`, `build_status`, `wait_for_build` and the mod builds) carries
  `sdk_version`, the `ckx-sdk` (CLIENT half: `crowdy-client-sdk`) version the platform compiled it
  against, whatever the crate names. It needs ck-api v2.40.2, since the build documents select it.
- 0.8.0 needs the ck-api release after v2.39.0, since the token mutations select
  `runtimeGate`. Channel audio and the voxel echo need replication server v0.37.0.
- 0.7.0 brought the input log (`client.input_log.sessions()` and `messages()`, and
  `replayLoggingEnabled`). 0.6.0 brought distance-limited channel messages
  (`udp.send_ranged_channel_message()`) and the terms gate (`auth.record_player_consents()`).
- 0.5.1 made `ChunkStore.hydrate()` keep every recorded voxel edit (`voxelStates`) and
  `ensure_around()` keep a chunk it already loaded.
- 0.5.0 brought the ck-exec gateway check (`client.exec.connect()` sends the connect token
  only to a gateway on the game API's estate, and reports a refusal as `Denied`) and open
  grids (`game_apps.open_permissions()` and `set_open_permissions()`).
- 0.4 brought the headless Crowdy Studio (`crowdypy.studio`), player-host observation
  (`crowdypy.player_host`), the roots CrowdyCPP covers beyond CrowdyJS, and the strict parity
  gate ([`docs/parity-matrix.md`](docs/parity-matrix.md) has no gaps); 0.3.0 the World Stores,
  the Game Kit, ck-exec and subscriptions; 0.2.0 native UDP replication (`client.udp`); 0.1.0
  the GraphQL client.

See [MIGRATION.md](MIGRATION.md).

## Install

```bash
pip install crowdypy
```

Wheels: CPython 3.12+ (one `abi3` wheel per platform) and free-threaded CPython 3.14, on
Linux x86_64 / aarch64, macOS arm64 / x86_64 and Windows x64. OpenSSL is linked statically;
nothing else native is needed. [`docs/compatibility.md`](docs/compatibility.md) has the
details, including the tier versions below.

Each tier of the platform has its own release line, and a build defaults to its own tier's
API origin (`crowdypy.CROWDY_DEFAULT_TIER` says which):

| Tier | PyPI version | Pin |
|---|---|---|
| dev | `X.Y.Z.devN` | `crowdypy==0.4.0.dev1` |
| test | `X.Y.ZrcN` | `crowdypy==0.4.0rc1` |
| prod | `X.Y.Z` | `crowdypy==0.4.0` |

pip skips pre-releases unless a requirement names one, so a prod range never picks up a dev
or test build. The same wheels and the sdist are attached to each
[GitHub release](https://github.com/CrowdedKingdoms/CrowdyPy/releases), and pip installs one
from its URL (`pip install https://github.com/CrowdedKingdoms/CrowdyPy/releases/download/<tag>/<wheel>`).

## Quick start

```python
import asyncio

import crowdypy

API = "https://ck.dev.crowdedkingdoms.com"


async def main() -> None:
    # The identity client: sign-in, account and studio calls, minting.
    async with crowdypy.AsyncCrowdyClient(http_url=API) as identity:
        await identity.auth.login("player@example.com", "correct-horse-battery")
        minted = await identity.portal.mint_app_token("42")

    # The game client: one per app, at the app's own datacenter.
    async with crowdypy.AsyncCrowdyClient(
        http_url=minted.game_api_url or API, discovery_url=minted.discovery_url
    ) as game:
        game.set_app_token(minted)
        print(await game.server_status.server_with_least_clients())


asyncio.run(main())
```

Without an event loop, `crowdypy.sync.CrowdyClient` has the same methods, without `await`:

```python
from crowdypy.sync import CrowdyClient

with CrowdyClient(http_url=API) as identity:
    identity.auth.login("player@example.com", "correct-horse-battery")
    print(identity.users.me())
```

## Two tokens, two clients

There is one API origin but two tokens, as in every Crowded Kingdoms SDK:

1. Sign-in (`auth.login`, a magic link, or social/OIDC) yields an **identity session
   token**: account, studio administration and minting. It is not accepted for gameplay.
2. Gameplay needs a short-lived **app-scoped token** per app
   (`portal.mint_app_token(app_id)`), which is also the HMAC key for native UDP. Refresh it
   with `client.refresh_gameplay_token()` (concurrent callers share one refresh). It is
   refused with `LEGAL_ACCEPTANCE_REQUIRED` until the player's agreement to the legal
   documents and age attestation are stored: show both checkboxes, then call
   `auth.record_player_consents(accept_legal=True, attest_age_of_majority=True)`. With an
   app's own documents (`auth.app_required_documents(app_id)`), pass its `app_id` too.
3. Build one identity client and one client per game. The game client points at the app's
   datacenter (`game_api_url`) with `discovery_url` set, so it can find the app again if
   that instance stops answering: see
   [A game client stays on an address that answers](#a-game-client-stays-on-an-address-that-answers).

Persist them the same way: `FileTokenStore.session_path(directory, api_origin)` names the
session file (one per origin, shared by every game) and `FileTokenStore.app_path(directory,
app_id)` the gameplay one (one per app):

```python
from crowdypy import FileTokenStore

identity = crowdypy.AsyncCrowdyClient(
    http_url=API, token_store=FileTokenStore(FileTokenStore.session_path(state_dir, API))
)
```

CrowdyPy sends no `Origin` header, so direct sign-in is served to it; hosted browser
sign-in (`portal.signIn` in CrowdyJS) is a browser flow and is not part of this SDK.

## A game client stays on an address that answers

A game client's `application_api_url` names one API instance, and `discovery_url` names the
shared origin, which every instance answers. From 0.42.0, three things keep the client on an
address that answers. Build the game client with `discovery_url`, and give it its token with
`client.set_app_token(minted)` or its app with `app_id`:

```python
game = crowdypy.AsyncCrowdyClient(
    http_url=minted.application_api_url or API, discovery_url=minted.discovery_url
)
game.set_app_token(minted)
```

### A refresh whose answer is lost is sent again

After a refresh the old token stays valid for one minute, or until its own expiry if that is
sooner (Application API v2.95.0). A refresh sent again with the old token in that minute
answers the same new token. `portal.refresh()` uses this, and so do
`client.refresh_gameplay_token()` and the realtime connection's own refresh, which call it:
when a refresh gets no answer (a network failure, a timeout, or a gateway's 502, 503, or
504), it sends the refresh again with the token it still holds, up to twice, 0.5 and 2
seconds apart, to the address the first send went to.

- **A refusal is an answer.** The SDK sends a refused refresh once and raises the refusal.
- **Each send waits 10 seconds.** Three sends and their waits end in 32.5 seconds, inside
  the minute. A client built with a `timeout` of its own waits that long for a refresh, as
  for every request; without one, other requests wait 60 seconds.
- **If every send fails, the client still holds the old token.** Call
  `refresh_gameplay_token()` or `portal.refresh()` again within the minute and the answer is
  the same new token.
- **After the minute the old token is refused,** and the player signs in again.
- **Signing out with either token ends both.**
- **A failed `refresh_gameplay_token()` leaves the realtime connection running.** The call
  closes a live connection for the refresh and opens it under the new token. When the refresh
  fails, it opens the connection again under the token it had, and raises the refresh's
  error.
- **An Application API before v2.95.0 ends the old token at once.** There a refresh sent
  again after a lost answer is refused.

### A refresh's answer names the address to use

From Application API v2.95.1, a refresh is answered with the address of the instance that
answered it, while that instance stays in service. So the answer's `application_api_url`
names another address than the one in use in two cases: the instance is about to be
removed, or the call went through the shared origin. The client's requests follow it. After
`portal.refresh()`, `client.refresh_gameplay_token()`, or the realtime connection's own
refresh, the next request goes to the address the answer names.

- **A client that refreshes its token leaves an instance before the instance goes.** An
  instance that is about to be removed keeps answering for longer than a token's lifetime,
  so the refresh that names the new address arrives in time, and no request fails.
- **A live realtime connection stays as it is.** Nothing is closed and nothing is
  reassigned. `client.ws_endpoint` moves with the requests, for subscriptions opened
  afterwards.
- **Nothing moves** for an answer with no address, for the address in use, for an address
  the client could not reach in the last 5 minutes, and for an address the client may not
  follow (below).
- **A refresh your own code makes** is followed with `client.follow_refresh_address(answer)`,
  which takes the answer as the API sent it and returns whether the client moved.
- **A client built with `follow_refresh_address=False` stays on the endpoint it was built
  with.** A refresh then installs its token and moves nothing. A call of your own to
  `client.follow_refresh_address(answer)` still follows.
- **Before v2.95.1** a refresh's answer names the instance with the fewest realtime
  connections, another one most of the time, and the client follows that too. Its requests
  are answered the same way there, but clients that only make requests are not counted, so
  they can all be sent to one instance. Against an older Application API, build such
  clients with `follow_refresh_address=False`.

### Requests that get no answer start a re-discovery

A client built with `discovery_url` (or with a `rediscover` of your own) counts the requests
in a row that got no answer. After three (`rediscover_after_failures`; 0 switches the count
off), it asks the shared origin where its app is served and moves there. It needs no realtime
connection for this.

- **The request that reached the count still raises its error.** The SDK does not send it
  again, because a mutation that timed out may have been applied. The next request goes to
  the new address.
- **Any answer starts the count again,** and a refusal is an answer.
- **The client asks about its app** (`client.active_app_id()`): the app of the token given
  to `client.set_app_token(minted)`, or the `app_id` the client was built with. A client
  that knows neither logs one warning and stays where it is.
- **The client follows no answer onto an address it could not reach.** It remembers those
  addresses: at most 8, each for 5 minutes. When the shared origin's answer names one of
  them, the client moves to the shared origin itself, which has just answered. Its requests
  then go through the shared origin until something moves it again: a `WRONG_DATACENTER`
  answer, a refresh's answer, or another re-discovery.
- **The question waits 10 seconds at most,** or the client's `timeout` when that is shorter.
- **Connecting waits 5 seconds** (`connect_timeout`), apart from the 60 seconds a request
  waits for its answer. An address where nothing answers fails as a `CrowdyTimeoutError`
  after 5 seconds and counts as a request that got no answer, so three of them take the
  client away in seconds. `connect_timeout` is never longer than `timeout`, and 0 sets none
  of its own.

`client.rediscover_away_from(app_id, unreachable)` is the same call for your own evidence.
`unreachable` are URLs or hosts you failed to reach, and the address in use counts as one of
them:

```python
result = await game.rediscover_away_from(game.active_app_id(), ["ck-va-2.example.com"])
if result.nowhere_else:
    ...  # the client asked, and no other address answers: wait, then try again
```

| `RediscoverResult` | Meaning |
| --- | --- |
| `moved` | The client moved: its requests and `client.ws_endpoint` go to `endpoint` |
| `endpoint` | The GraphQL endpoint in use when the call returned, moved or not |
| `on_shared_origin` | `endpoint` is on the shared origin. True after a fall back to it, and for a client that was there all along |
| `nowhere_else` | The client asked and had nowhere else to go: no re-discovery is configured, the shared origin gave no answer, the client knows no app, the answer named the address already held, or it named only addresses the client could not reach and the shared origin was no way out |

### An address a server names is followed only where the token stays safe

A `WRONG_DATACENTER` answer, a re-discovery's answer, the fall back to the shared origin,
and a refresh's answer each name an address, and the client's token follows a move. So every
one of them asks one rule, `crowdypy.may_follow(current, candidate)`, before it moves. A move
names an address for requests and, sometimes, one for the WebSocket: the rule is asked
about both, and the move is refused whole when either fails.

- **The estate rule.** The address is on the site the client is on: the same host, or the
  same last two DNS labels.
- **The IP rule.** An IP address has no site. When either host is an IP address, the client
  moves only to the same host.
- **The scheme rule.** A client on `https` or `wss` moves only to `https` or `wss`. A client
  on `http` moves to `http` too, which is how local development works.
- **The host rule.** The address's host is written in plain ASCII with no percent sign. The
  rule compares the host as it is written and decodes nothing, so a host that an HTTP
  client could read as another name is refused. An address with userinfo, a backslash, a
  blank, or a control character in it is refused too.

An address that fails the rule is not followed. The client logs it once, stays where it is,
and its requests go on. `crowdypy.why_not_follow(current, candidate)` returns the reason as a
phrase, or `None`. The hub gateway that `client.exec.connect` dials passes the same estate
and IP rules, and from 0.42.1 the same host rule. Every request the SDK makes verifies the server's certificate and its name:
nothing in it turns that off.

`client.rediscover_endpoint(app_id)` works as before and returns whether the client moved.
An answer that names the address in use is no move for it. Both calls share the remembered
addresses, and a transport you build yourself gets the same count from
`AsyncGraphQLClient.set_unreachable_handler(handler, after_failures=3)`.

### No redirect is followed

The Application API answers a GraphQL request itself and never with a redirect. A redirect
therefore comes from something between the client and the API, and following it would send
the request, with its Bearer token and its variables, to whatever address it names. From
0.44.0 nothing the SDK opens follows one.

- **A request asks for no redirect, whatever its HTTP client does for its own requests.**
  An `httpx` client built with `follow_redirects=True` still follows them for your own
  calls, and the SDK's requests through it do not.
- **A redirect answer is a `CrowdyHttpError`** whose text is
  `crowdypy.REDIRECT_NOT_FOLLOWED`. It never says where the redirect pointed, and nothing
  of the answer is read: not its body and not its cookies. Check the URL the client was
  given (its scheme, host, and path).
- **An `http_client` you supply must not follow a redirect by itself**, in a transport or a
  hook of its own that sends the request on. The SDK refuses an answer it can tell was
  followed (the answer names the redirects it followed, or it came from another address
  than the request was sent to). It cannot tell every one.
- **A subscription's socket and a hub connection follow none either.** The Bearer token of
  a subscription and a player's pass on a hub connection go out after the socket opens, so
  the socket opens only at the address that was dialled.

## Errors

Every error is a `crowdypy.CrowdyError`. A GraphQL refusal is a `CrowdyGraphQLError` with the
server's stable `code` (`error.code == "FORBIDDEN"`) and `extensions`; HTTP, network and
timeout failures have their own classes. `CrowdyAppUnavailableError` (the app's datacenter
is not serving) and `CrowdyUserCodeFaultError` (a player module faulted;
`player_fault_of(error)` reads the fault) mirror CrowdyJS. A `WRONG_DATACENTER` refusal
moves the client to the app's datacenter and retries once, by itself.

A paused app (its organization ran out of funds, hit a spend cap, or let a subscription
lapse) still mints a token, so check `crowdypy.is_app_paused(minted.runtime_gate)` before
entering the world, and tell the player it is paused. Replication then refuses sends with UDP
error 33 (`APP_PAUSED`). `crowdypy.app_paused_of(error)`, `access_refusal_of(error)`
(`ACCESS_REVOKED`, `ACCESS_SUSPENDED` with `suspended_until`, `ACCESS_NOT_GRANTED`) and
`actor_exists_of(error)` read those refusals. None of them clears by retrying.

Every mint and refresh passes the player gate (ck-api v2.60.0), and its refusals have readers
too: `territory_not_supported_of` (with the `country`), `age_required_of` (give the age with
`auth.record_player_age`), `age_requirement_not_met_of` (a boolean: no refusal names an age),
`legal_acceptance_required_of` (with the `missing_documents`), `safety_log_required_of` and
`safety_moderator_required_of` (ck-api v2.61.0). `client.safety` answers
`social_limit_reached_of` and `parental_consent_unavailable_of` (with the `reason`). After an
age refusal at sign-up or at `record_player_age`, the same client is refused both for 24 hours
whatever it sends: do not ask again.

A hub call is refused `Unavailable` with `error.start_failed` true when the hub did not
start because its own start failed, in the app's code or its saved state (0.44.0, ck-exec
0.28.0). The platform holds such a hub back, so calling again at once starts nothing, and
neither the connection nor the Game Kit sends the call again. `exec.status(app_id).held_back`
counts the hubs that are held back and lists the first few, and
`exec.instances(app_id, held_back=True)` lists every one with its reason, how many starts
failed, and when the next is tried. Deploying a version that changes the node type, or
`exec.restart_type`, ends the hold. Every other `Unavailable` is the platform's and is worth
calling again shortly.

A managed player's sign-in that must wait in [the sign-in line](#the-sign-in-line) is a
`PLATFORM_BUSY` too: `sign_in_queue_of(error)` (0.45.0) reads its place, wait and ticket.

A `PLATFORM_BUSY` refusal names a wait (`platform_busy_of(error).retry_after_ms`). Pass it
through `crowdypy.retry_wait_ms` before you wait on it: the result is never below 0 or above
30 seconds (`MAX_RETRY_AFTER_WAIT_MS`), whatever the answer said. Every wait the SDK makes on
a server's hint goes through it. When a connection could not be made, an `ApiFailure` says
why: `code`, `retry_after_ms`, `message`, and `platform_busy()`.
`connection.last_assignment_failure()` has it for a realtime server assignment, the error a
failed `client.udp.connect()` raises carries it as `failure`, and a hub connection's
`last_connect_failure()` has it for the connect call. A refused assignment is raised as it
is (0.42.0): the SDK asks nothing more, of the instance or of the shared origin. After
`PLATFORM_BUSY`, wait `retry_wait_ms(failure.retry_after_ms)` before you call `connect()`
again, and call it from one place. Only an assignment that got no answer re-discovers and
asks once more.

## The sign-in line

When more players sign in than the platform can take at that moment, a managed player's
sign-in is refused `PLATFORM_BUSY` with a place in a line, an estimated wait, and a ticket
(0.45.0, Application API v2.99.0). The sign-in is let in when its turn comes. Three sign-ins
stand in the line: `portal.exchange_managed_player_assertion`,
`portal.sign_in_with_minecraft`, and the `mintManagedPlayerToken` request your own server
sends. Crowded Kingdoms switches the line on or off for a whole environment. While it is off
no place arrives, and everything below still works.

**Read the refusal** with `crowdypy.sign_in_queue_of(error)`. It answers `None` for any other
error, and otherwise:

| Field | Meaning |
| --- | --- |
| `ticket` | Send it as `queue_ticket` with the next try of the same sign-in. A string of 1 to 512 characters; a refusal whose ticket is anything else reads as `None` |
| `place` | How many sign-ins are ahead |
| `estimated_wait_ms` | The wait until its turn, estimated when the refusal was made |
| `line` | Which line holds the sign-in: `TIER` (the platform is admitting sign-ins as fast as it can), `ORGANIZATION` (your organization is at its own sign-ins a minute), `MOJANG` (Minecraft's own sign-in service is slow), or `None` when the Application API does not say. Always a short upper-case word or `None` |
| `retry_after_ms` | When to try again; wait `retry_wait_ms` of it, and at least 200 ms |
| `new_challenge` | `sign_in_with_minecraft` only: `True` when the next try needs a new server id |

**Let the SDK wait** with `wait_in_sign_in_line`. You give it a function that makes one try
of your sign-in. It tries, tells you the place, waits the time the platform asked, and tries
again with the ticket, until the player is in:

```python
from crowdypy import wait_in_sign_in_line

access = await wait_in_sign_in_line(
    lambda attempt: game.portal.exchange_managed_player_assertion(
        app_id, assertion, queue_ticket=attempt.queue_ticket
    ),
    on_place=lambda at: show_wait(at.place, at.estimated_wait_ms, at.line),
    max_wait_ms=5 * 60_000,  # default: ten minutes
)
```

The blocking form is `crowdypy.sync.wait_in_sign_in_line`, with the same arguments and a
blocking `sign_in`.

- **How long it waits on one answer:** what the platform asked, never less than 200 ms
  (`SIGN_IN_LINE_MIN_WAIT_MS`) and never more than 30 seconds. The platform's longest hints
  are about 33 seconds, so a try can come back up to 3 seconds before the platform asked.
  That try is told to wait again and keeps its place.
- `on_place` is told `place=None` when the platform is busy and named no place (a line that
  is full, or the line switched off). The helper waits on that answer too. It may be a
  coroutine function: the helper awaits it, and an exception it raises ends the wait and is
  yours.
- Any other error is raised at once, as it is: `ASSERTION_REJECTED`, `RATE_LIMITED`, the
  player gate's refusals. Waiting does not help those.
- When `max_wait_ms` would be passed it raises the last busy refusal, so `sign_in_queue_of`
  still reads the place. A try in flight is not cut short: it ends by its own timeout.
- **To end the wait**, cancel the task, or pass `should_stop`: a function the helper asks
  before and after each try and every 100 ms of a wait. When it answers true the helper
  raises `SignInLineStopped`. The blocking form has `should_stop` only.
- A sign-in that is told to wait has not spent its assertion: send the same one again while
  it lasts. An assertion lives at most 300 seconds, so for a longer wait your function asks
  your sign-in service for a new one.
- A Minecraft sign-in asks `portal.minecraft_challenge` for a new server id only when
  `attempt.new_challenge` is true.

**A game server that holds many waiting players** reads all their places with one call.
`portal.sign_in_queue(tickets)` takes up to 1,000 tickets (`SIGN_IN_QUEUE_MAX_TICKETS`) and
answers a `SignInQueuePlace` (`place`, `estimated_wait_ms`, `ready`, `expired`) for each, in
the order asked. It tries no sign-in, needs no credential, and costs the platform far less
than a sign-in:

```python
# Once a second, for every player your server keeps waiting.
asked = list(waiting)  # players come and go while the call is away
places = await client.portal.sign_in_queue([player.queue_ticket for player in asked])
for player, at in zip(asked, places, strict=True):
    if at.ready:
        sign_in(player, player.queue_ticket)  # its turn has come: try now, with the ticket
    elif at.expired:
        sign_in(player, None)  # no ticket, or one no longer good: try without it
    else:
        tell(player, at.place, at.estimated_wait_ms)
```

Take each player's first ticket from `sign_in_queue_of` on the error your server's own mint
raised, and replace it with the ticket of each later refusal.

- **A player with no ticket is safe in the list.** An entry that cannot be a ticket (`None`,
  an empty string, a string over 512 characters) is answered `expired` without being sent,
  and the rest are sent in their order. A string the platform does not know answers
  `expired` too.
- **The answer is checked.** A list of another length, or an entry that is not a place, is
  refused whole with a `CrowdyProtocolError`: no place is given to the wrong player.
- Reads are counted by network address, in tickets. An address that reads far more than
  once a second is refused `RATE_LIMITED` with `retryAfterMs`. Send only tickets the
  platform handed your own sign-ins.

A try without its ticket keeps its place, so a client that sends none is served in its turn
as well. The ticket lets the platform skip work, and `sign_in_queue` needs it.

**An Application API without the line** (one before v2.99.0) has no `queueTicket` field and
refuses a sign-in that carries one, in a text that repeats the request, the assertion or the
joined server id included. The SDK drops that refusal, sends the sign-in once more without
the ticket, and gives you the second answer. Only an environment taken back to an older
release while clients hold tickets meets this.

## Player safety

`client.safety` is the player's own controls in one app, on the game client (the app token):
voice and video scopes (`comm_settings`, `set_comm_settings`; a player can only lower them),
contacts (`request_contact`, `accept_contact`, `remove_contact`, `contacts`,
`contact_requests`), blocks (`block`, `unblock`, `blocks`), a parent's consent for a player
under 18 (`request_parental_consent`) and reports to the app's moderators (`file_report`). The
platform enforces all of it on the realtime servers. When `apps.recording(app_id)` says voice
or video is recorded, show the player your notice and indicator. An app's moderators
(`moderate_safety`) read and decide reports with `client.moderation`.

## Replication

```python
minted = await identity.portal.mint_app_token("42")
async with crowdypy.AsyncCrowdyClient(
    http_url=minted.game_api_url or API, discovery_url=minted.discovery_url
) as game:
    await game.udp.connect(minted)  # assign a server, open the socket
    game.udp.subscribe({"actor_update": lambda n: print(n.uuid, n.chunk, n.payload)})
    await game.udp.send_actor_update((0, 0, 0), my_uuid, pose_bytes)
    echo = await game.udp.send_actor_update_and_wait((0, 0, 0), my_uuid, pose_bytes)
```

For a game loop, use the connection underneath: send a frame's entities in one call, and
read whole batches.

```python
conn = game.udp.connection
conn.send_actor_updates(chunks, uuids, poses, stride=88)  # numpy (n, 3) int64, n x 32 octets
async for batch in conn.batches():
    actors = batch.types == crowdypy.wire.MessageType.ACTOR_UPDATE_NOTIFICATION
    positions = batch.chunks[actors]  # a view, not a copy
```

`crowdypy.replication.ReplicationConnection` is the same for code without an event loop:
`wait()` and then `poll()` from your own loop.

Voxel positions and types are the app's signed 16-bit values, and a voxel state is at most
1,024 bytes (`InvalidArgument` otherwise, nothing sent). Replication server v0.37.0 echoes
every accepted voxel edit back to its sender as a `voxel_update`.

From v0.51.0, the realtime servers accept a heartbeat (`send_heartbeat`) only where they
would accept the player's actor update. Where the player has no `access`, the server answers
every heartbeat `UNAUTHORIZED`, tells no other player of the actor, and sends the session
nothing of the place. The session stays connected. The connection reports the refusal once
for each actor and place:

```python
game.udp.subscribe(
    {
        "not_present": lambda report: hud.show_no_access(report.chunk),
        # `end` is accepted, moved, or stopped.
        "not_present_ended": lambda report, end: hud.clear(report.chunk),
    }
)
report = game.udp.connection.not_present(my_uuid)  # the report that stands, or None
```

Keep sending heartbeats at the same rate. Once access is granted, the next heartbeat is
accepted within about 6 seconds, with no new sign-in. A world session does the same
(`session.on("not_present", ...)`, `session.not_present()`) and records one `heartbeat`
error for the report. The refusals that follow every few seconds reach `generic_error`
only, where `notification.keepalive` is true.

A player's connection drops a notification that nothing signed and one that names another
app, before any handler, and counts them in `connection.stats()`
(`unsigned_notifications`, `wrong_app`). It reassigns on a `TOKEN_EXPIRED` refusal that
arrived inside a signed bundle. For one that arrived alone, it asks its session provider
for a fresh token instead, at most once every 30 seconds (`unverified_token_expired`).

## Voice

`send_audio_packet` reaches players near a chunk and carries whatever bytes it is given; a game
with a voice format of its own keeps it. The voice helpers in `crowdypy.media` are an optional
format that every Crowded Kingdoms SDK shares, byte for byte. Each packet is a 10-byte header
(version 1, the codec, a `u16` seq, a `u32` timestamp in codec samples, the frame's duration
and two talk-spurt flags) followed by one codec frame. `VoicePacketizer` numbers one sender's
frames. `VoiceJitterBuffer` puts each sender's packets back in order and plays them out 60 ms
after the first packet of a talk spurt arrived. It reports a frame that never came as a gap,
drops one that arrives after its playout time, and holds at most 64 frames a sender.

`send_channel_audio` reaches every member of a channel wherever they are (party or guild
voice), at most 1,024 bytes a packet. The sender needs the channel's `send_voice`
(`members_can_speak=True` on creation gives it to the member role) and the player's
`use_voice_chat`. There is no echo, and members receive `channel_audio`:

```python
from crowdypy.media import VoiceCodec, VoiceJitterBuffer, VoicePacketizer

party = VoicePacketizer(VoiceCodec.OPUS, 20)
# Every 20 ms while the player talks (`opus_frame` from your own encoder):
await game.udp.send_channel_audio(channel_id, my_uuid, party.packetize(opus_frame, last=released))
# ...and party.skip() for every 20 ms of silence that is not sent.

voices = VoiceJitterBuffer()
game.udp.subscribe({"channel_audio": lambda n: voices.push(f"{n.channel_id}:{n.uuid}", n.payload)})
for slot in voices.poll():  # at least once a frame, from your audio clock
    if slot.gap:
        conceal(slot.key, slot.frame_ms)  # the frame never came
    else:
        play(slot.key, slot.codec, slot.frame)
```

No codec ships with CrowdyPy, and the wheel links none: which codec an app uses (Opus, or
G.711 µ-law where it has no Opus), and the library that encodes and decodes it, is the app's
choice. Where a voice sits in the world (panning, distance attenuation) is the game's too.

## Game servers: fleet sessions

A fleet session is one realtime session that a game server opens for itself and uses for
every player on that server. A player signs in once, when they join the game. When the
player moves to another of your servers, that server starts to carry them with one UDP
message, and neither server calls the Application API.

**A fleet session runs on a server your organization runs.** Your organization's org token
opens it, and its fleet token signs for every player the session carries. An org token and a
fleet token never go to a player's device or into a browser page. A game on a player's device
uses `client.udp` with that player's own app token.

**CrowdyPy 0.40.0 carries fleet sessions.** They need Application API v2.89.0 or later,
realtime servers v0.50.3, and ck-exec 0.25.0 for the hub connection. All three have been on
dev, test, and prod since November 26, 2026. Fleet sessions stay off for an organization
until a Crowded Kingdoms operator switches them on, and the organization also needs
org-managed players (`client.managed_players`). Until then, the Application API refuses
`fleet_sessions.open` with `FORBIDDEN`.

```python
import os
import crowdypy
from crowdypy.fleet import AsyncFleetSession

# A client for this server, holding the org token (cko_..., scope fleet:session).
# Give it no token_store: the org token stays where your server keeps its secrets.
api = crowdypy.AsyncCrowdyClient(http_url="https://ck.dev.crowdedkingdoms.com")
api.set_token(os.environ["CK_ORG_TOKEN"])

fleet = AsyncFleetSession(
    await api.fleet_sessions.open(app_id),  # one session for each game server
    handlers={
        "actor_update": lambda n, players: world.apply(n),  # state arrives once for the session
        "text": lambda n, players: chat.deliver(players, n),  # only these players
        "released": lambda r: roster.remove(r.player_game_token_id),  # the platform ended a carry
    },
)
await fleet.connect()

# A player joined this server. `minted` is the app token your server minted for them
# (mintManagedPlayerToken): its token and its gameTokenId.
carry = await fleet.carry(minted)
if carry.carried:
    fleet.send_actor_update(carry.player_game_token_id, chunk, uuid, state)

# The player left the game.
fleet.release(carry.player_game_token_id)

# In your loop: keep the session, and follow it to another realtime server.
if fleet.refresh_due():
    fleet.apply_refresh(await api.fleet_sessions.refresh(fleet.refresh_input()))

# The server stops.
await api.fleet_sessions.close({"appId": fleet.app_id, "gameTokenId": fleet.game_token_id})
await fleet.close()
```

`crowdypy.fleet.FleetSession` is the same session for code without an event loop: call
`poll()` every tick, `carry_nowait(player)` to start a carry, and read its result in the
`carry_result` handler. The session is CrowdyCPP's, bound as a player's connection is: its
network thread verifies every frame with the fleet token before Python sees it, and Python
takes events in batches.

### The org token that opens a session keeps it and ends it

`client.fleet_sessions` (also `client.admin.fleet_sessions`) wraps the four Application API
calls, on the async client and on the blocking one. A game server makes them with the org
token as the client's bearer.

| Call | Application API | Answer |
| --- | --- | --- |
| `open(app_id)` | `openFleetSession` | `FleetSessionAnswer`: `token` (64 characters), `game_token_id`, `app_id`, `expires_at` (24 hours away), `max_players`, and the realtime `server` (`ip4`, `ip6`, `client_port`) |
| `refresh({"appId", "gameTokenId", "currentServer"})` | `refreshFleetSession` | The same token and `game_token_id`, with `expires_at` moved to 24 hours from now |
| `close({"appId", "gameTokenId"})` | `closeFleetSession` | `True` when a session was ended |
| `list(org_id, app_id=None)` | `fleetSessions` | The organization's open sessions, each a `FleetSessionListing` (0.42.0, Application API v2.95.0) |

- **One org token owns a session.** `refresh` and `close` work with the org token that
  opened the session. Another org token of the same organization gets `NOT_FOUND` from
  `refresh` and `False` from `close`.
- **An admin of the organization ends any of its sessions** (0.42.0, Application API
  v2.95.0). With an admin's session that holds `manage_players`, `close` ends any session of
  the organization in that app, whichever org token opened it, and `list` lists them.
- **Revoking an org token ends what it opened:** every fleet session and every hub
  connection.
- **A session ends at its `expires_at`** when it is neither refreshed nor closed: 24 hours
  after it was opened or last refreshed.
- **Limits.** `client.managed_players.settings(org_id)` reports the organization's:
  `fleetSessionsEnabled`, `maxFleetSessions` (sessions held at once, over all its apps),
  `fleetSessionsOpen` (sessions held now; 0.42.0, Application API v2.95.0), and
  `maxFleetPlayers` (players one session carries). The answer's `max_players` is the
  session's own number. Open one session for each game server.
- **The fleet token is a signing key.** The Application API does not accept it as a bearer,
  and the repr of a `FleetSessionAnswer` and of a session never shows it.

The session makes no Application API call. A server that calls the API with its own HTTP
client gives `AsyncFleetSession` the same fields, as the API names them.

### A killed server leaves its session open

A game server that stops closes its session. A server that is killed does not, and its
session counts toward the organization's sessions (`maxFleetSessions`) until it expires, up
to 24 hours later. `fleet_sessions.list` shows the open sessions, and `close` ends one
(0.42.0, Application API v2.95.0).

```python
from datetime import UTC, datetime, timedelta

# `client` is signed in as an admin of the organization who holds manage_players.
gone_before = datetime.now(UTC) - timedelta(hours=13)  # your servers refresh every 12 hours
for listed in await client.fleet_sessions.list(org_id):
    if datetime.fromisoformat(listed.refreshed_at) < gone_before:
        await client.fleet_sessions.close(
            {"appId": listed.app_id, "gameTokenId": listed.game_token_id}
        )
```

- **A `FleetSessionListing` has** `game_token_id`, `app_id`, `org_token_id` (the id of the
  org token that opened the session), `max_players`, `opened_at`, `refreshed_at`, and
  `expires_at`. It has no token: a session's token is given once, to the server that opened
  the session.
- **`refreshed_at` tells you which servers have gone.** It is when the session was opened or
  last refreshed. A session whose `refreshed_at` is older than your servers' refresh
  interval belongs to a server that has gone. The list does not say whether a server is
  connected to a session right now.
- **Two callers.** An org token with scope `fleet:session` lists its own organization's
  sessions (its app list, if it has one, limits what it sees) and closes the ones it opened.
  An admin of the organization, with a session that holds `manage_players`, lists them all
  and closes any of them.
- **`list(org_id, app_id=...)`** keeps the sessions in one app.
- **With an org token, `list` and `close` run on a server,** as `open` and `refresh` do. With
  an admin's session they also run where Python is in a browser page. The two calls read
  the bearer from the transport that sends the request (`AsyncGraphQLClient.bearer()`), so
  the check and the request cannot disagree.

### Carrying a player takes one message and proof of the player's token

`await fleet.carry(player)` sends `FLEET_CARRY`. `player` is the answer of
`mintManagedPlayerToken` or `refreshAppToken`, a mapping with its `token` and `gameTokenId`,
or a `FleetPlayerToken`. The message names the player's game token id and carries a proof
that your server holds the player's token: an HMAC keyed with that token over the session's
game token id, the player's game token id, and the time. The result says how the carry ended:

| `status` | Meaning |
| --- | --- |
| `carried` | The session carries the player. `user_id` is the player's user id, the same one the sign-in's answer names (`userId`, Application API v2.90.0). |
| `no_live_token` | The realtime servers know no live token by that id: it expired, the sign-in ended, or it belongs to another app. The session asked twice before it settled on this answer. |
| `other_organization` | The token belongs to another organization's player. |
| `proof_failed` | The proof or its time failed. A clock more than 30 seconds from the server's fails too. |
| `session_full` | The session carries as many players as it may (`max_players`). |
| `table_full` | The session's own table is full, and nothing was sent. Release the players who left, or open another session. |
| `timed_out` | No answer came within 5 seconds of the first send. |
| `refused` | A status this version of the SDK does not know. `wire_status` has the byte. |
| `released`, `closed` | You called `release` for the player, or `close`, while the carry was waiting. |

- **An unanswered carry is sent again** every 250 ms, each time with a new time and a new
  proof (`carry_retry_ms`, `carry_timeout_ms`).
- **A carry answered "no live token" is sent once more**, 250 ms later. The carry settles on
  the answer to that second send.
- **Carries are paced.** After a burst of `max_players` carries (32 at least), the session
  sends at most 50 `FLEET_CARRY` messages a second, first sends and retries together
  (`max_carries_per_second`, at most 63). The realtime servers drop a session's carries past
  64 a second without an answer.
- **The table holds `max_players` rows and 32 more** (`fleet.table_limit`): carried players
  and carries that wait for their answer, together. A carry for a new player past the limit
  ends `table_full`, and `fleet.stats()` counts it (`carries_refused_table_full`). A carry
  for a player the table already holds is never refused this way. A refresh's answer can
  name another `max_players`, and the limit follows.
- **A crossing is a carry on the next server.** Stop sending for the player on this server,
  then give the next server the player's token over your own link. Its session carries the
  player, and this session's `released` handler fires with reason 1.
- **`fleet.release(player_game_token_id)`** sends `FLEET_RELEASE` when the player leaves the
  game. The message has no answer. If it is lost, the carry stays on the platform until
  another session carries the player, their sign-in ends, or they idle out.

The `released` handler reports a carry the platform ended, with its reason: 1 another
session carries the player, 2 the player's sign-in ended or their token expired, 5 the
player sent no gameplay input for the app's idle timeout (15 minutes unless the app sets its
own). The platform sends that message once. It can be lost, and it can arrive up to about 6
seconds after the carry ended, so after a crossing the refusal of the previous server's next
send for the player (`UNAUTHORIZED`) is the sure sign.

### A refreshed token replaces the old one with no gap

A player's token expires. Whoever holds the token refreshes it with `refreshAppToken`
before then, and the answer has a new token and a new game token id. Carry the player again
with both, and name the id the player is carried under now:

```python
result = await fleet.carry(
    FleetPlayerToken(refreshed.token, refreshed.game_token_id, replaces=previous_game_token_id)
)
```

- **The player stays carried throughout**, with their actors and their idle clock. No
  `released` event fires.
- **Every send names the new id from the moment the new `FLEET_CARRY` is sent.** A send you
  make with either id goes out under the old id before that moment and under the new id
  after it.
- **Use the new id once the result is `carried`.** From then on the old id names nobody: a
  send with it raises `FleetNotCarriedError`, and `fleet.carries` answers false for it.
- **A late message about the old id changes nothing.** The session ignores it and counts it
  (`replaced_id_frames` in `fleet.stats()`).
- **A refused replacement leaves the player carried under the old id.** A replacement with
  no answer in 5 seconds ends the carry under both ids.

### Every send names the carried player it is for

Each of `client.udp`'s sends has a form that takes the carried player's game token id first:
`send_actor_update`, `send_voxel_update`, `send_client_event`, `send_text_packet`,
`send_audio_packet`, `send_video_packet`, `send_video_frame`, `send_generic_spatial`,
`send_single_actor_message`, `send_channel_message`, `send_channel_audio`,
`send_ranged_channel_message`, `send_heartbeat`, and `set_speakers`. The message is the one
that player's own session would send, signed with the fleet token, and the platform applies
that player's permissions, blocks, age rules, speaker lists, rate budget (500 messages a
second), and idle timeout to it. Each send returns the message's sequence number.

- **A send for a player the session does not carry now raises `FleetNotCarriedError`** and
  sends nothing.
- **A tick of players is one call.** `fleet.send_actor_updates(players, chunks, uuids,
  states)` sends one actor update for each player and releases the GIL once. It returns how
  many left and the rows it skipped because their player is not carried now.
- **The session sends no heartbeat for an actor by itself.** Call `send_heartbeat(player,
  chunk, uuid)` every 2 seconds for an actor that sends nothing else, so that it stays
  present. A heartbeat is not gameplay input and does not hold off the idle timeout.

### A heartbeat the server refuses is reported once

From v0.51.0, the realtime servers accept a heartbeat only where they would accept the
player's actor update. Where a carried player has no `access`, the server answers each of
that player's heartbeats `UNAUTHORIZED`.

- **The `not_present` handler is called once** for each player, actor, and place, with an
  `ActorNotPresent`: `player_game_token_id`, `uuid`, `chunk`, `sequence`, and `verified`.
  `fleet.not_present(player, uuid)` returns the report while it stands.
- **The `not_present_ended` handler is called once** when the report ends, with the reason:
  `accepted` (a heartbeat there had no refusal for 3 seconds), `moved` (the player's next
  heartbeat or update named another chunk), or `stopped` (no heartbeat was sent there for
  30 seconds).
- **Keep sending the player's heartbeats at the same rate.** The session carries the player
  as before. Once access is granted, the next heartbeat is accepted within about 6 seconds.
- **A fleet session reports only a refusal that verified.** The refusals reach
  `generic_error` too, where `notification.keepalive` is true, and none of them reaches
  `send_refused`. `fleet.stats()` counts them (`keepalives_refused`, `not_present_reports`).
- **On realtime servers v0.52.0 the report is made on a busy session too.** A refusal there
  names its player, so the session no longer needs the sequence number to be one player's
  alone. The report cannot say why the heartbeat was refused: the player has no access at
  the place, or the realtime server no longer counts the player as carried by this session.

### State arrives once for the session, and communications name their players

Every notification handler receives `(notification, players)`:

- **`players` is `None` for state**: actor updates and departures, voxel edits, server
  events, and chunk changes. State arrives once for the session, for every one of your
  players in range, and your server decides which of them see it.
- **`players` is a tuple of game token ids for a communication**: spatial voice, text, and
  video, direct messages, channel messages, and channel audio. The notification arrived
  inside a `FLEET_DELIVERY`, which lists the only carried players who may receive it (1 to
  32). Deliver it to those players and no others.
- **A client's event or an app-defined spatial message arrives either way.** It has a list
  when blocks, age rules, or scopes exclude some of your players in range, and `None` when
  all of them may receive it.

The session verifies every frame with the fleet token before a handler runs, and no option
turns that off. It drops a frame that fails and counts it in `fleet.stats()`
(`hmac_failures`, `unsigned_notifications`, `malformed`), and it does the same with a
notification that names another app than the session's (`wrong_app`). The largest datagram a
fleet session is sent is 1,242 bytes. A server that receives thousands of notifications a
second reads whole batches: `fleet.poll()` and `fleet.batches()` give a `FleetBatch`, whose
columns are the ones a player's connection has, with `listed`, `recipient_offsets`, and
`recipient_ids` for the players of each row.

### A refused send is signed, and the handler says so

The `generic_error` handler receives a refused send and a second argument, `verified`. A
refusal is 3 bytes (the message type, the sequence number of the send, and a code), or 11
from realtime servers v0.52.0, where the last 8 name the player the send was for.

- **`verified` is true for a refusal that arrived inside a bundle the session verified with
  the fleet token.** Realtime servers from v0.50.3 send a fleet session every refusal that
  way.
- **`verified` is false for a refusal that arrived alone.** A refusal has no room for a
  signature of its own, so anyone who can reach the session's socket could have sent it.
  Treat one as a hint: stop sending for that player, then carry the player again and act
  on that answer.
- **The session changes nothing on a refusal.** Your code decides what a refusal means for
  the player. `TOKEN_EXPIRED` is about a carried player's token: refresh it and carry again
  with `replaces`.

### A refused send names its player

From realtime servers v0.52.0 a fleet session is sent every refusal with the game token id
its send carried. The session asks for that by default (`named_refusals=True`), and
`fleet.set_named_refusals(False)` stops asking. An earlier realtime server ignores the
request and sends 3 bytes, and the session reads both forms whatever it asked for.

```python
last_carry: dict[int, float] = {}


def on_refused(refused):  # the `send_refused` handler
    if not (refused.unauthorized and refused.carried and refused.actor_update):
        return
    now = time.monotonic()
    if now - last_carry.get(refused.player_game_token_id, 0.0) < 5.0:
        return  # carrying again changes nothing here
    last_carry[refused.player_game_token_id] = now
    fleet.carry_nowait(tokens[refused.player_game_token_id])
```

- **`send_refused` is called for every verified refusal that names a player**, for every
  code, whatever the session's send rate. A `FleetSendRefused` has `player_game_token_id`,
  `user_id`, `sequence`, `code`, and four things 0.44.0 adds: `named` (the refusal itself
  named the player), `carried` (this session's table held the player when the refusal
  arrived), `heartbeat`, and `message_type` (`MessageType.ACTOR_UPDATE_REQUEST` for a pose,
  or `None` when the session cannot tell).
- **`UNAUTHORIZED` for a player's own pose is the sign that the realtime server no longer
  counts the player as carried here.** A `FLEET_RELEASED` can be lost, and this refusal
  then says which player it was. Carry the player again, or stop serving them.
- **Carry a player again at most once every few seconds.** The same refusal arrives in two
  cases where carrying again changes nothing: an update under another player's actor, and
  a place where the player has no `access`. A server that carries on every `UNAUTHORIZED`
  loops there.
- **A refusal for a player the table no longer holds is reported too**, with `carried`
  false and `user_id` `None`: a send that left just before a release. Ignore it.
- **The `generic_error` handler gets the same refusals**, with `notification.named` true
  and `notification.player_game_token_id` set. A refusal of a message the session sent
  under its own id has `notification.sessions_own` true and does not reach `send_refused`.
- **A refusal that did not verify never names a player.** Anyone who can reach the socket
  can write any id into 11 bytes, so the session reads the id of a verified refusal only.
- **From a realtime server before v0.52.0** a refusal names nobody. `send_refused` is then
  called only when no send for another player used the same sequence number in the last 3
  seconds (`named` false), as in 0.43.0.
- **Keep the handler cheap.** On v0.52.0 it runs for every refused send.

`fleet.stats()` counts them: `named_refusals_received`, `send_refusals_named` (every
`send_refused` call), `send_refusals_not_carried`, `own_sends_refused`, and
`send_records_dropped`, which stays 0 unless your players send past the platform's message
budget.

### A notice says a carried player changed

From realtime servers v0.52.0 a fleet session is told when something about a player it
carries changed. The session asks for that by default (`player_notices=True`), and
`fleet.set_player_notices(False)` stops asking. An earlier realtime server sends no notice.

```python
def on_changed(change):  # the `player_changed` handler
    # Read what the notice names again, with the player's own token. Do it off the
    # session's loop: here the read is a task of its own.
    asyncio.get_running_loop().create_task(read_again(change))


async def read_again(change):
    token = tokens[change.player_game_token_id].token
    read = await api.fleet_sessions.read_player(app_id, token, change.what)
    roster.update(change.user_id, read)  # read.contacts, read.blocks, read.comm_settings


# The backstop, every few seconds, with the last answer's as_of.
changes = await api.fleet_sessions.player_changes(app_id, roster.user_ids(), since=as_of)
as_of = changes.as_of
for player in changes.players:
    times = (
        player.groups_changed_at,
        player.contacts_changed_at,
        player.comm_changed_at,
        player.app_state_changed_at,
    )
    if times != held.get(player.user_id):  # presence in the answer is not a change
        held[player.user_id] = times
        ...  # read that player again
```

- **A notice says which player and what kind of thing changed**, and nothing of who changed
  it or the new value: `change.what.groups` (teams and channels), `contacts` (contacts and
  blocks), `comm` (communication settings), `app_state`, and `raw`. The session reads
  nothing again by itself.
- **`fleet_sessions.read_player(app_id, token, what)` is one request with the player's
  token.** It reads `teams`, `channels`, `contacts`, `blocks`, `app_state`, and
  `comm_settings` when asked. A notice's `what` can be passed as it is. The client keeps
  its own bearer, and the player's token is used for that request alone.
- **A change of contacts, blocks, or communication settings arrives with both `contacts` and
  `comm` set.** The realtime servers are told that one of them changed and not which.
- **The same change arrives twice, two seconds apart.** Reading again twice is harmless.
- **A block notifies both players.** The blocker and the blocked player are each told when
  a session carries them.
- **App-state changes do not notify today.** When the platform sends them, they will be off
  by default and switched on for each app by its organization. The same handler then gets
  `app_state`.
- **Team and channel notices arrive once the Application API sends them.** The same handler
  then gets `groups`. Until then `player_changes` is how a server hears of both.
- **A notice is a hint and can be lost.** It is one datagram with no resend, at most one a
  second for a player. A notice for a player the session does not hold is counted
  (`player_notices_ignored`) and not delivered. A notice is not a release.

**`player_changes` is the backstop**, and the one way to hear of a change on a realtime
server before v0.52.0. It needs Application API v2.97.0.

- **Its `as_of` is 30 seconds behind the read**, so that a change being saved during one
  call is in the next. A read with `since` therefore names again whoever changed in that
  window.
- **A player's presence in the answer is not a change.** Keep each player's four times
  (`groups_changed_at`, `contacts_changed_at`, `comm_changed_at`, `app_state_changed_at`)
  and read a player again only when one differs from the one you hold.
- **A player who is missing from the answer is one to keep as you have them.**
- It names at most 1,000 players a call (`PLAYER_CHANGES_MAX_USER_IDS`), with an org token
  that holds `fleet:session` or an admin's session that holds `manage_players`.

### What a server that upgrades and touches nothing sees

- **On realtime servers v0.51.0: nothing.** The session's capabilities carry two more bits,
  which that server ignores. Refusals are 3 bytes and no notice is sent.
- **On realtime servers v0.52.0: `send_refused` is called more often.** It reports every
  verified refusal of a player's send, where 0.43.0 reported one only when its sequence
  number could belong to one player. It is also called for a player the table no longer
  holds. `not_present` is made on a busy session too. Notices arrive, and with no
  `player_changed` handler they are dropped. Each refusal is 8 bytes longer and each notice
  is a datagram, and both count as data out.
- **`named_refusals=False` and `player_notices=False` restore what 0.43.0 did.**
- **A server that reads a batch's columns** finds 3 where it found 1 in the second extra of
  an error row for a verified refusal that names what it was for: bit 0 says the frame
  verified and bit 1 that it is named. `notification.verified` reads it as before.
- **On any server, four calls now need Application API v2.97.0:** `voxels.count`,
  `usage.app_graphql_operations`, `exec.instances`, and `exec.status`. An earlier API
  refuses them with HTTP 400. `voxels.list_by_distance` makes one extra request for each
  client on an earlier API, then asks without the new field.
- **A redirect is refused** where an HTTP client that follows redirects used to follow it.
- **A client whose token cannot travel in a header raises `CrowdyProtocolError`** where it
  raised `CrowdyNetworkError`, and its requests no longer count as unanswered. See
  [Keep the tokens out of your logs](#keep-the-tokens-out-of-your-logs).

### The session refreshes before it expires, and follows a move

`fleet.refresh_due()` is true once 12 of the session's 24 hours have passed. It is also true
as soon as the realtime server tells the session to connect to another server, releases it,
or says nothing that verifies for 45 seconds (`silence_timeout_ms`, 3,000 ms at least, or 0
for no timeout; the `move_ordered` and `session_released` handlers). Call `refreshFleetSession` then, with `fleet.refresh_input()`,
and give the answer to `fleet.apply_refresh`.

- **`refresh_input()` names the server the session is on**, so the session stays there
  while that server still serves the app. It names the one address the session connected
  to: the `ip4`, or the `ip6` for a server with no `ip4` (Application API v2.90.0 takes
  either). After a move order it names no server, and the answer's `server` is the next one.
  `crowdypy.fleet_current_server(server)` makes the same `currentServer` from a session
  answer's `server`.
- **The same server:** the carries stand, and the session sends its capabilities again.
- **Another server**, or the same one after it released the session or went quiet: the
  session connects, sends its capabilities, and carries every player again with a new time
  and proof. Until a player's answer arrives, sends for that player raise
  `FleetNotCarriedError`. Each answer reaches the `carry_result` handler.
- **A refresh refused `NOT_FOUND`** (`fleet_session_not_found_of`) means the session ended.
  Open a new one and carry your players again.
- **`session_released` carries a reason:** 0 the fleet token was revoked (the session was
  closed through the Application API, or its org token was revoked), 2 the fleet token
  expired, and 1, 3, and 4 the server stopped serving the session. Every reason makes a
  refresh due.

### The server connects to hubs as itself

`client.exec.connect_as_server(app_id)` opens one hub connection for the game server, with
the org token as the client's bearer. Its plain calls are the server's own, and `call_as`
makes a call for one of your players:

```python
hubs = await api.exec.connect_as_server(app_id)

await hubs.call("lobby", "", "report", {"players": len(roster)})  # the server's own call
await hubs.call_as(carry.user_id, "player", player_key, "grant", {"gold": 10})  # for a player
```

- **A hub sees `Caller::Org`**, with the player the server named or none. Crowded Kingdoms
  checks that the connection is your organization's. The player a call names is your
  organization's word, and a hub treats it as that.
- **`player` is the player's user id** (a carry result's `user_id`), as an `int` or a
  decimal string.
- **Limits.** A server connection has a budget of 2,000 calls a second, and an organization
  holds at most 256 server connections to one app on one execution host.
- **Hubs built with ckx-sdk before 0.15** answer such a call `Denied` until they are built
  again.
- **On any other connection `call_as` raises `CrowdyExecError` with `Denied`**, and nothing
  is sent.
- **The connection reconnects** with a fresh server connect token. `on_access_ended` fires
  when the org token is revoked or fleet sessions are switched off.
- **A refused connect call says why.** The first `connect_as_server` raises the Application
  API's error. For the reconnects that follow, `hubs.last_connect_failure()` is an
  `ApiFailure` with the refusal's `code` and `retry_after_ms`: `platform_busy()` means wait
  that long and call again.

### A call for a player can need the player's pass

A call made with `call_as` names a player, and the name is your organization's word. An app
can choose to take such a call only with the player's pass (0.43.0, ck-exec 0.27.0,
Application API v2.96.0). A pass is a short signed statement from the Application API: this
player is signed in to this app. Your server shows it once for a player on a connection:

```python
# `signed_in` is the answer of the call that signed the player in or refreshed their token.
# A server that was given only the token asks for the pass with the client that holds it:
#     held = await player_client.portal.player_pass()   # held.pass_, held.expires_at
reply = await hubs.vouch(signed_in.user_id, signed_in.player_pass)
if not reply.ok:
    ...  # reply.pass_invalid(): the pass expired, or it is another player's or another app's

try:
    await hubs.call_as(signed_in.user_id, "player", player_key, "grant", {"gold": 10})
except CrowdyExecError as refused:
    if not refused.pass_required():
        raise
    ...  # the connection holds no live pass for this player: vouch, then call again
```

| Call | Application API | Answer |
| --- | --- | --- |
| `AppTokenResponse.player_pass` | every call that answers an app token | The pass for the token's player and app. `None` when hubs are not set up on the tier |
| `portal.player_pass()` | `playerPass` | A `PlayerPass` (`pass_`, `expires_at`) for the app token the client holds |
| `exec.call_as_policy(app_id)` | `execCallAsPolicy` | An `ExecCallAsPolicy` (`app_id`, `requires_pass`) |
| `exec.set_call_as_policy(app_id, requires_pass)` | `setExecCallAsPolicy` | The `ExecCallAsPolicy` that stands |

- **Every answer that carries an app token carries the player's pass** (`playerPass`), and
  the pass expires when that token does.
- **A pass is a string of 1 to 2,048 bytes, or there is none.** Anything else an answer
  carries is read as `None`, so `signed_in.player_pass is not None` means there is a pass a
  hub server can read. The same holds for `PlayerPass.pass_`.
- **The SDK never vouches by itself.** A hub server before ck-exec 0.27.0 ends a session
  that sends a frame it does not know. Call `vouch` only where the hub servers run ck-exec
  0.27.0 or later.
- **A pass belongs to the connection it was shown on.** Vouch again after a reconnect
  (`hubs.on_reconnect`), and after each refresh of the player's token, which answers a new
  pass. A later vouch for the same player replaces the earlier one.
- **`vouch` returns the reply.** `reply.ok` is true when the pass was taken. Otherwise
  `reply.status` and `reply.message` are the refusal, `reply.pass_invalid()` reads a pass
  that was not taken, and `reply.error` is the `CrowdyExecError` a call would raise. `vouch`
  raises only when no reply came.
- **A refused call says which.** `CrowdyExecError.pass_required()` is true when the app
  needs a pass and the connection holds none that is live for the player.
  `pass_invalid()` is true for a pass that was not taken.
- **A vouch costs 4 calls** of the connection's call limit.
- **Keep a pass out of your logs,** as you keep a token. The repr of the frame and of a
  `PlayerPass` shows `pass_=<redacted>`, the repr of an `AppTokenResponse` shows neither its
  token nor its pass, and no error message shows a pass. A pretty printer that asks a value
  for its fields (`rich`) is shown `<redacted>` in their place.
- **With the setting off, nothing changes:** a call for a player passes without a pass, as
  before.

- **`portal.player_pass()` takes the player's app token as the bearer.** The SDK sends
  whatever token the client holds. The Application API refuses a session token
  `APP_TOKEN_REQUIRED` (`app_token_required_of(err)`) and an org token
  `ORG_TOKEN_NOT_ALLOWED`: an org token is what a pass is proof against, so it cannot ask
  for one.
- **The app's developer turns the setting on last,** after the app's servers vouch:
  `exec.set_call_as_policy(app_id, True)`, with a person's session that holds `manage_apps`.
  An org token and an app token are refused, so a server's credential cannot switch the
  requirement off. The change reaches the hubs within about a minute and needs no deploy.
  It is refused `FEATURE_DISABLED` where the hub servers do not check passes yet, and
  `NOT_FOUND` for an app with no hubs deployed.
- **Every call that answers an app token needs Application API v2.96.0,** because those
  calls now select `playerPass`: `portal.mint_app_token`, `exchange_code`, `refresh`,
  `exchange_managed_player_assertion`, and `sign_in_with_minecraft`.

What is not in this release: a sign-out does not end a pass. It stays good until its expiry,
30 minutes at most.

### Refusals carry a code

The calls raise `CrowdyGraphQLError`. Branch on its `code` with these readers:

| `code` | Meaning | Reader |
| --- | --- | --- |
| `ORG_TOKEN_REQUIRED` | The bearer is not an org token | `org_token_required_of(err)` |
| `ORG_TOKEN_NOT_ALLOWED` | The request carried an `Origin` header | `err.code` |
| `FLEET_SESSION_LIMIT` | `open`: the organization holds as many sessions as it may | `fleet_session_limit_of(err)` |
| `NOT_FOUND` | `refresh`: the session expired, was closed, or was opened with another org token | `fleet_session_not_found_of(err)` |
| `PLATFORM_BUSY` | The platform could not start the call in time. Wait `retry_after_ms`, then call again | `platform_busy_of(err)` |
| `ORG_LEGAL_ACCEPTANCE_REQUIRED` | An admin has not accepted the current Org-Managed Players Addendum | `org_legal_acceptance_required_of(err)` |
| `FORBIDDEN` | Fleet sessions are not switched on for the organization, or the org token lacks the `fleet:session` scope. `list` and `close` with a session: the user does not hold `manage_players` in the organization. `list`: the app is not one of the organization's | `err.code` |
| `SCOPE_MISSING` | The app is not in the org token's app list. `list`: the org token belongs to another organization | `err.code` |

### Keep the tokens out of your logs

- **Never log the `token` of what `fleet_sessions.open`, `fleet_sessions.refresh`, or
  `exec.server_endpoint` answers.** The first two hold the fleet token, and the third holds
  a hub connect token. Their repr shows `token=<redacted>`, and the repr of a session and of
  a `FleetPlayerToken` shows no token.
- **The hub connect token travels in the WebSocket URL's query string**, as a player's does.
  It lasts one minute, and the connection asks for a new one at each reconnect. Keep that
  URL out of your logs too. Log `repr(connection)` or `connection.describe()`: the host,
  whether it is a server's, whether it is open, and how many topics it subscribes to. The
  SDK takes the connect token out of every text of the connection, as it is and
  percent-encoded: a refused upgrade, a failed connect, a failed send, a close reason, and
  the reason `on_access_ended` listeners receive.
- **Strip a token where you read it.** A token is visible ASCII with no white space. A
  token with a line break at its end, a space, or a byte-order mark cannot travel in a
  header. `bearer=` on a request and `fleet_sessions.read_player` refuse one with a
  `ValueError`, and a client whose own token is malformed raises `CrowdyProtocolError` for
  each request. Both describe the value (its length and what is wrong with it) and never
  show it. Such a request is not sent, and it does not count as a request the endpoint did
  not answer.
- **With DEBUG logging on, the socket library's lines show no token.** The `websockets`
  library logs the opening request and every frame at DEBUG. The SDK gives it the logger
  `crowdypy.websockets`, which shows a query as `token=<token>`, a credential header as
  `<not shown>`, and a frame as its kind and size. Set a level or a handler for these
  sockets on that name.
- **A crash reporter that records local variables records your tokens.** A traceback's
  frames hold the arguments you passed: a `bearer`, a player's token, a pass. Switch that
  off for the SDK's frames, or scrub them.
- **A pretty printer is shown `<redacted>`.** `rich` reads a value's fields, whatever its
  repr says. Every value that holds a credential answers that itself: the token answers,
  `PlayerPass`, `FleetPlayerToken`, `TokenMaterial`, and `ExecVouch`.
- **Turning a value into its fields exposes the credential.** `msgspec.to_builtins`,
  `msgspec.structs.asdict`, `msgspec.json.encode`, `dataclasses.asdict`, a named tuple's
  `_asdict()`, and unpacking it all return the token or the pass as it is. Never log their
  result for an `AppTokenResponse`, a `PlayerPass`, an `AuthResponse`, a
  `FleetSessionAnswer`, an `ExecEndpoint`, a `FleetPlayerToken`, a `TokenMaterial`, or an
  `ExecVouch`.
- **A replayed `FLEET_RELEASED` makes the session report a player released.** The frame is
  signed, so a copy that someone captured verifies when it is sent again. If the player is
  still on your server, carry them again.

### The session follows CrowdyCPP where CrowdyJS's differs

CrowdyPy's session is CrowdyCPP's `replication::FleetSession`, so four things differ from
`FleetSession` in CrowdyJS:

- **Ids are integers.** Game token ids and user ids are `int` in results, and every method
  that takes one also takes its decimal string.
- **Actors get no automatic heartbeat.** CrowdyJS sends one every 2 seconds for each actor
  it has sent an update for. Here your server calls `send_heartbeat`.
- **The state is the connection's.** `fleet.state` is a `ConnState`, as on a player's
  connection, where CrowdyJS has `status`. The `session_released` and `move_ordered`
  handlers report what CrowdyJS's `released` status does.
- **The `generic_error` handler takes two arguments**, `(notification, verified)`. CrowdyJS
  passes `keepalive` as a third and the player of a named refusal as a fourth. Here they
  are `notification.keepalive` and `notification.player_game_token_id`, with
  `notification.named`, `names_player`, and `sessions_own`.
- **`send_refused` is also called for a three-byte refusal** whose sequence number can only
  be one player's, with `named` false, and it says what kind of message was refused
  (`message_type`). CrowdyJS calls it for a named refusal only.

The wire codecs are in `crowdypy.wire` for a server that builds the messages itself:
`fleet_carry_proof`, `encode_fleet_carry`, `encode_fleet_release`, `verify_fleet_frame`,
`parse_fleet_carry_result`, `parse_fleet_released`, `parse_fleet_delivery`, and for
realtime servers v0.52.0 `parse_fleet_refusal` and `parse_fleet_player_changed`.

## Recorded voxel edits: count them and remove them

Every voxel a player places or breaks is recorded as an edit, one for each voxel position
that holds one. `client.voxels.list_by_distance` reads the edits back, and `client.chunks.get`
applies them to the chunk it returns. With CrowdyPy 0.42.0 and Application API v2.95.0,
`client.voxels` also counts an app's recorded edits and removes them. Both need
`manage_apps` on the app: call them with an app token of an account that holds it, as you
call `voxels.rollback`.

```python
# How much does the app's edit log hold?
counted = await game.voxels.count({"appId": app_id})  # {"edits": "1204", "chunks": 37}

# What would a removal take? A removal is a dry run unless the input says dryRun false.
box = {"lowChunk": {"x": "-4", "y": "0", "z": "-4"}, "highChunk": {"x": "4", "y": "0", "z": "4"}}
preview = await game.voxels.delete({"appId": app_id, **box})

# Remove the edits in the box. One call removes for a bounded time, so repeat until complete.
done = await game.voxels.delete_until_complete({"appId": app_id, **box, "dryRun": False})
if not done.complete:
    ...  # max_calls was reached first: call again with the same input
```

| Call | Application API | Answer |
| --- | --- | --- |
| `count(selection)` | `voxelUpdateCount` | `edits` (a decimal string) and `chunks` |
| `delete(input)` | `deleteVoxelUpdates` | `dryRun`, `edits` and `chunks` (removed by this call, or in a dry run what matches), and `complete` |
| `delete_until_complete(input, max_calls=40)` | `deleteVoxelUpdates`, called again until `complete` | A `VoxelUpdatesDeletion`: `dry_run`, the summed `edits` (an `int`) and `chunks`, `calls`, and `complete` |

- **The selection** is `appId` with a box of chunks (`lowChunk` and `highChunk`, both
  inclusive, of any size), a time window (`from`, `to`, both inclusive, on each edit's
  `createdAt`), or both. An edit carries the time of its last write: a position edited twice
  has the later time, and a reverted edit has the time of the rollback.
- **A removal is a dry run unless the input says `dryRun` false.** The SDK sends `dryRun`
  exactly as you give it, and the Application API's default is a dry run. A dry run removes
  nothing and answers what the same call with `dryRun` false would remove. The input struct
  (`crowdypy.inputs.DeleteVoxelUpdatesInput`) has no default for `dry_run`: you say which.
- **`dryRun` false is destructive.** Removed edits cannot be brought back, and a later
  `voxels.rollback` does not restore them.
- **No selection removes nothing.** With neither a box nor a time window, the call is refused
  unless it says `everything` true. `everything` true together with a box or a window is
  refused too.
- **One call removes for a bounded time,** about 15 seconds at the longest. When `complete`
  is false, matching edits are left: call again with the same input, or use
  `delete_until_complete`. Keep the client's `timeout` above that time (the default is 60
  seconds).
- **`delete_until_complete` stops after `max_calls` calls** (40 unless you pass another
  number) and says so: `complete` is false. A call that fails stops it and raises. What the
  earlier calls removed stays removed, and calling again with the same input removes the
  rest. Its `chunks` is the sum of each call's number, so a chunk that two calls removed
  edits from is counted twice.
- **What a removal leaves.** Where an edit is removed, the chunk reads as it did before the
  edit: its stored grid if it has one, otherwise whatever the game generates there. Stored
  chunk grids are not touched. The edit history (`voxels.history`) keeps every edit and
  records each removal.
- **The app's hubs hear of the chunks** as they hear of any voxel change, unless one call
  removed edits from more than 2,048 chunks.

### Keeping a region current with `since`

A reader that keeps a region current calls `voxels.list_by_distance` with `since`. Read the
region once without it. From then on pass the `completeThrough` of the last read as
`since`, and add no margin of your own (0.44.0, Application API v2.97.0).

```python
page = await client.voxels.list_by_distance({"appId": app_id, "lowChunk": low, "highChunk": high})
mark = page["completeThrough"]  # None from an Application API before v2.97.0
...
page = await client.voxels.list_by_distance(
    {"appId": app_id, "lowChunk": low, "highChunk": high, "since": mark}
)
```

- **`completeThrough` means no more edits will appear dated at or before it.** The next
  read returns again the edits dated at or after it, which you already hold. For a read of
  several pages, send every page with the same `since` and keep the first page's
  `completeThrough`.
- **It does not mean that every edit players saw before it is stored.** An edit made over
  the realtime path can be stored with a date up to 30 seconds later than the moment
  players saw it. A reader that keeps the mark reads it once, under that later date.
- **Against an Application API before v2.97.0 `completeThrough` is `None`, and the read
  works as it did.** The first read asks for the field, the API refuses a field it does
  not have, and the client asks again without it, once, and from then on asks without it
  (`client.voxels.complete_through_served` is then false). There, pass the newest
  `createdAt` you have read, less a few seconds.
- **`voxels.count` answers `newestCreatedAt`**, the newest `createdAt` among the edits it
  counted. From 0.44.0 that call needs Application API v2.97.0.
- **A write that cannot be recorded in time is refused `PLATFORM_BUSY`, and nothing is
  written.** `platform_busy_of(error)` reads it, with the wait the API names. The SDK does
  not send a write again by itself.

| What happened | Does a read with `since` report it? |
| --- | --- |
| A new edit, or a position edited again | Yes |
| An edit reverted by `voxels.rollback` | Yes: the reverted edit carries the rollback's time |
| A whole-chunk write that replaced a chunk's earlier edits | No. Read `chunks.by_distance` with its `since`: the chunk's own time moves |
| Edits removed by `voxels.delete` | No. Read the region again after a removal |

## World Stores

```python
from crowdypy.codecs import f32, struct_codec, u16
from crowdypy.stores import create_world_session

pose = struct_codec({"x": f32(), "y": f32(), "z": f32(), "yaw": u16()})
session = create_world_session(game, app_id, actor_codec=pose, host=True, save=True)
session.self.join((0, 0, 0), {"x": 0.0, "y": 64.0, "z": 0.0, "yaw": 0})
session.actors.on_join(lambda actor: print("joined", actor.uuid, actor.value))
asyncio.create_task(session.run())  # tick 60 times a second

snapshot = session.actors.snapshot()  # once a frame: every actor at once
states = pose.decode_many(snapshot.state_offsets, snapshot.state_data)  # numpy, no loop
```

`session.chunks` is a helper for 16x16x16 chunks with one byte per voxel. An edit that grid
cannot hold (a type outside 0-255, a position outside 0-15) is kept in the chunk's
`overlay()`, and `voxel_type_at` reads it first. The echo of your own `set_voxel` is not
applied a second time; with `optimistic=False` the edit is applied only when that echo arrives,
and nothing is queued for write-back. A game with other addressing reads every edit from
`session.on("voxel_update", ...)`, which includes those echoes.

## Game Kit

`client.kit(app_id)` drives the ck-exec starter hubs (the server half is `ckx_sdk::kit`), with
the same modules as CrowdyJS's `client.kit(appId)`:

```python
kit = game.kit(app_id)
await kit.world.conditions.start()  # mirrored: time of day, weather, liveops modifiers
queue = kit.matchmaking.queue("ranked")
queue.on_matched(lambda session: print("matched into", session))
await queue.join(1200)
watching = asyncio.create_task(queue.watch())  # asks while the player waits
try:
    await kit.npcs.area_at(12, -3).attack(4)
except KitError as e:
    if e.code == "cooldown":
        ...
```

`kit.world`, `kit.matchmaking`, `kit.sessions`, `kit.npcs` and `kit.topology` (compose, check,
build and deploy the starters) share one exec connection (`kit.runtime`): it paces calls under the
gateway's 120 per 10 s, sends a call again only when that is safe (it did not run, or it carries
an `action_id` the hub answers once), and its mirrors (`HubState`, `CollectionMirror`,
`PrivateState`) take a new snapshot after a gap, another epoch or a reconnect. `kit.spectate`,
`kit.emotes` and `kit.shards` are the client conventions, and `kit.social` the parties, guilds and
chat rooms. The blocking client's kit is the same, with blocking calls.

## Crowdy Studio

```python
from crowdypy.studio import CrowdyStudioController

studio = CrowdyStudioController.for_client(game, app_id=app_id, grid_id=grid_id)
await studio.initialize()  # opens the first project
studio.update_file("SERVER", "src/lib.rs", source)  # autosaves
result = await studio.test_draft()  # build, deploy and switch on the mod
print(result.status, studio.get_state().build_output)
```

A CLIENT target runs in a host you pass as `broker_factory`; the browser Studio runs it in a
Web Worker. A bound Construct game opens its repository draft instead of the mod crates when
you pass `draft_store=`, a factory returning the project's `crowdypy.studio.DraftStore`, such
as a `GitHubDraftStore` over `game.crowdy_studio_github`.

## Performance

Python does no work per datagram. Receive, HMAC verification and decoding happen on
CrowdyCPP's network thread, which never takes the GIL; Python sees one batch object per
poll. Sends release the GIL, and a batch releases it once for the whole batch. An asyncio
loop is woken through a socket, not by polling. Measured against CrowdyCPP on the same
machine ([`benchmarks/README.md`](benchmarks/README.md)): a 200-entity batch costs 1.06x
CrowdyCPP's own send path per entity, Python takes in two million verified notifications a
second, a notification reaches an asyncio handler 47 µs after it hits the wire (p50), and a
60 Hz loop stays within 0.2 ms of its schedule while receiving 60,000 a second.

## Development

```bash
uv sync                       # builds the extension (CMake, a C++20 compiler) and installs dev tools
uv run pytest tests/unit
uv run ruff check . && uv run ruff format --check . && uv run mypy
```

The live suites in `tests/e2e/` run against a deployment when the `CROWDY_E2E_*` variables
are set; [`docs/e2e-coverage.md`](docs/e2e-coverage.md) lists them, how to configure them
and the last live runs. The fleet session suite reads `CROWDY_FLEET_*`.

The gates CI runs, all from a clean checkout:

| Gate | Command |
|---|---|
| Vendored CrowdyCPP is the pinned commit's tree | `python scripts/vendor_crowdycpp.py --check` |
| schema.gql and operations are CrowdyJS's at the pin | `python scripts/schema_sync.py --check` |
| Generated code is current | `python scripts/codegen.py --check` |
| The blocking client is generated from the async one | `python scripts/unasync.py --check` |
| Parity with CrowdyJS | `python tools/parity/parity.py --crowdyjs ../CrowdyJS --check docs/parity-matrix.md` |
| No internal names in the tree or the artifacts | `python scripts/ci/check_content_policy.py` |

[AGENTS.md](AGENTS.md) covers maintenance: re-pinning CrowdyJS and CrowdyCPP, the tier
branches and the release path.

## License

MIT. Wheels also contain CrowdyCPP (MIT), yyjson (MIT) and OpenSSL (Apache-2.0).
