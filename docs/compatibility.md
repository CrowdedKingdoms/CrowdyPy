# Compatibility

This page records what this build of CrowdyPy was made against. The authoritative values
are in `pyproject.toml` (`[project].version`, `[tool.crowdypy.crowdyjs]`,
`[tool.crowdypy.crowdycpp]`); `tests/unit/test_release_versions.py` refuses this page when
its version disagrees.

- CrowdyPy `0.44.0`
- API surface: CrowdyJS (the pinned version and commit in `pyproject.toml`); the generated
  `docs/parity-matrix.md` lists every covered method, every native equivalent and every
  browser exclusion with its reason. The gate is strict: there are no portable gaps, and a
  new one fails the build.
- Native core: CrowdyCPP (the pinned tag and commit in `pyproject.toml`), vendored under
  `vendor/CrowdyCPP/` and re-derived from that commit in CI.
- GraphQL schema: CrowdyJS's `schema.gql` at the pinned commit.
- Python: CPython 3.12 or later (one `cp312-abi3` wheel per platform), plus free-threaded
  CPython 3.14 (`cp314t`).
- Platforms with wheels: Linux x86_64 and aarch64 (manylinux_2_28 and musllinux_1_2), macOS
  11+ arm64 and x86_64, Windows x64. Elsewhere, pip builds the sdist (a C++20 compiler,
  CMake 3.22+ and OpenSSL 3 development headers are needed).

## Tiers

Each branch publishes one tier and carries that tier's default API origin:

| Branch | Git tag | PyPI version | Consumers pin |
|---|---|---|---|
| `dev` | `dev/vX.Y.Z` | `X.Y.Z.devN` | `crowdypy==X.Y.Z.devN` |
| `test` | `test/vX.Y.Z` | `X.Y.ZrcN` | `crowdypy==X.Y.ZrcN` |
| `prod` | `prod/vX.Y.Z` | `X.Y.Z` | `crowdypy==X.Y.Z` (or a range) |

A consumer on one tier pins only that tier's versions: pip ignores pre-releases unless a
requirement names one exactly, the same way a caret never matches an npm prerelease.

## Server compatibility

- 0.44.0 follows realtime servers v0.52.0 (on dev since December 3, 2026), Application API v2.97.0, and ck-exec
  0.28.0 (both on dev since December 2, 2026). Test and production run realtime servers v0.51.0, Application API v2.96.1, and ck-exec
  0.27.0. It ran live on dev on December 4, 2026 (`docs/e2e-coverage.md`).
  - **Realtime servers v0.52.0:** a fleet session's refusals that name their player (`send_refused` with
    `named`, the player on `generic_error`'s notification, `not_present` on a busy session) and the
    `player_changed` notices. The session asks for both by default, and an earlier realtime server ignores the
    request: refusals stay 3 bytes, `send_refused` reports as in 0.43.0, and no notice is sent.
    `named_refusals=False` and `player_notices=False` send what 0.43.0 sent.
  - **Application API v2.97.0, from this release:** `voxels.count` (it selects `newestCreatedAt`),
    `usage.app_graphql_operations` (it selects `calls` and takes `to`), `exec.instances` (the filter and the new
    fields), and `exec.status` (it selects `heldBack`). An earlier Application API refuses them with HTTP 400 and
    a GraphQL validation error. `fleet_sessions.player_changes` and `usage.org_token_operations` are new with
    v2.97.0. `tests/unit/domains/test_application_api_v2_97.py` holds the list: it validates every document the
    SDK sends against a schema without what v2.97.0 added.
  - **Works on an earlier Application API:** `voxels.list_by_distance` asks for `completeThrough`, and on
    exactly the refusal that says the API has no such field it asks again without it, once, and remembers. The
    answer's `completeThrough` is then `None`. `fleet_sessions.read_player` needs nothing newer than the
    single reads, and `exec.activate_version` and `exec.set_enabled` do not ask for `heldBack`.
  - **ck-exec 0.28.0 on the hub servers:** the fields of a held-back hub on `exec.instances` and `exec.status`
    (`None` before it), and `CrowdyExecError.start_failed` (never true before it).
- 0.43.0 selects `playerPass` on every call that answers an app token (`portal.mint_app_token`, `exchange_code`,
  `refresh`, `exchange_managed_player_assertion`, and `sign_in_with_minecraft`), so those need Application API
  v2.96.0; through 0.42.1 they needed v2.90.0. `portal.player_pass`, `exec.call_as_policy`, and
  `exec.set_call_as_policy` need v2.96.0 too. An older Application API answers these with a GraphQL validation
  error. `vouch` needs hub servers on ck-exec 0.27.0 or later: an earlier one ends a session that sends the
  frame, so the SDK never sends it by itself. The app's setting that makes call-as need a pass needs both, and
  `pass_required()` and `pass_invalid()` read what ck-exec 0.27.0 answers. Application API v2.96.0 and ck-exec
  0.27.0 have been on dev, test, and prod since December 2, 2026. The pass is proven live on dev with CrowdyJS
  and CrowdyCPP; this SDK's live suite has not run it yet (`docs/e2e-coverage.md`).
- 0.42.1 needs what 0.42.0 needs, and nothing more. It vendors CrowdyCPP 0.96.1 where 0.42.0 vendors 0.96.0, and
  it is the 0.42 release for test and prod: 0.42.0 stayed on dev. Application API v2.95.1 has been on dev and
  test since December 1, 2026, and on prod since December 2, 2026.
- 0.42.0 selects `fleetSessionsOpen` in `managed_players.settings`, so that call needs Application API v2.95.0; so
  do `fleet_sessions.list`, `voxels.count`, `voxels.delete`, and `voxels.delete_until_complete`. An older
  Application API answers these with a GraphQL validation error. An organization admin's `fleet_sessions.close`
  and a refresh sent again after a lost answer (`portal.refresh`) rely on v2.95.0 too: an older API refuses
  both. The client's requests follow the address a refresh's answer names, which is meant for Application API
  v2.95.1 and later: from then a refresh is answered with the instance that answered it while that instance
  stays in service. An older API names the instance with the fewest realtime connections, which
  can be one instance for every request-only client: set `follow_refresh_address=False` against it. Every
  other call needs what 0.41.0 needs.
- 0.41.0 selects `userId` on every call that answers an app token (`portal.mint_app_token`, `exchange_code`,
  `refresh`, `exchange_managed_player_assertion`, and `sign_in_with_minecraft`), so those need Application API
  v2.90.0; so do `managed_players.delete_many` and an `ip6` in a fleet refresh's `currentServer`.
  `managed_players.settings` selects the fleet limits (v2.89.0) and `exec.org_compute_ceiling` needs v2.88.0. An
  older Application API answers these with a GraphQL validation error. The refused-keepalive report
  (`not_present`) describes realtime servers v0.51.0; an older server accepts a keepalive wherever it is sent, so
  no report is made. Application API v2.90.0, realtime servers v0.51.0, and ck-exec 0.26.1 have been on dev, test,
  and prod since November 27, 2026.
- 0.40.0's fleet sessions (`client.fleet_sessions`, `crowdypy.fleet`) need Application API v2.89.0 or later and
  realtime servers v0.50.3, and `client.exec.connect_as_server` with `call_as` needs ck-exec 0.25.0 as well. All
  three have been on dev, test, and prod since November 26, 2026. A Crowded Kingdoms operator switches fleet
  sessions on for an organization, which also needs org-managed players; until then `fleet_sessions.open` answers
  `FORBIDDEN`. An older Application API answers the four calls with a GraphQL validation error. Hubs built with
  ckx-sdk before 0.15 answer a server's call `Denied` until they are built again. Nothing else in 0.40.0 needs
  more than 0.39.0 does (Application API v2.85.0).

- ck-exec (`client.exec`) runs on dev and test, and on prod from its migration; a Game API that does not serve the
  `exec*` roots answers those calls with a GraphQL validation error.
- Direct sign-in (`auth.login`, `auth.register`) is served to non-browser callers. CrowdyPy
  sends no `Origin` header, so it is exempt from `HOSTED_SIGN_IN_REQUIRED`.
- `auth.record_player_consents` and `auth.player_legal_acceptance` need ck-api v2.35.0; an
  older API answers them with a GraphQL validation error. From v2.35.0 a gameplay token
  waits for both consents (`LEGAL_ACCEPTANCE_REQUIRED`).
- 0.23.0 selects the teen safety fields in `users.me()` (`ageBracket`, `country`),
  `apps.app()` and `apps.update()` (`recording`, `replayLoggingRecordsVoice` / `Video`,
  `minPlayerAge`, `effectiveMinPlayerAge`), so those need ck-api v2.60.0; so do `client.safety`,
  `client.moderation`, `apps.recording`, `apps.set_required_documents`,
  `platform.territory_policies`, the new `auth` methods, the Minecraft sign-in, and
  `record_player_consents` / `player_legal_acceptance` with an `app_id`, a `method` or no
  attestation. `record_player_consents` with both flags and nothing else still sends the
  v2.35.0 document.
- 0.34.0 selects `studioProjectId` and `studioRevision` in every exec mod build, mod and CLIENT
  half read (`mod_build`, `mod_build_status`, `mod_deploy`, `mods`, `my_mods`, `mod_client_deploy`
  and the rest), so those need ck-api v2.73.0; so do `exec.mod_client_starter` and
  `crowdy_studio.links()`.
- 0.25.0 selects `idleTimeoutSeconds` and `effectiveIdleTimeoutSeconds` in `apps.app()` and
  `apps.update()`, so those need ck-api v2.64.0. `ConnState.INACTIVE` comes from replication
  server v0.44.0; an older server never releases a session for idleness.
- 0.24.0 selects `hasSafetyModerator` in `apps.app()` and `apps.update()` and `regionCode` in
  `platform.territory_policies()`, so those need ck-api v2.61.0; so does `region` on an
  org-managed player's mint. The `reason` that `parental_consent_unavailable_of` reads comes
  with the ck-api release after v2.61.0; v2.61.0 and older send none, so it reads `None`.
- The input log (`client.input_log`, 0.7.0) needs ck-api v2.39.0 or later: every app read selects
  `replayLoggingEnabled`, which an older API refuses with a GraphQL validation error. The retryable
  `INPUT_LOG_TEMPORARILY_UNAVAILABLE` / `INPUT_LOG_RATE_LIMITED` and the `logging_off` / `shutdown`
  end reasons come with the ck-api release after v2.40.2.
- `udp.send_ranged_channel_message` needs a replication server that serves message type 32
  (CHANNEL_MESSAGE_RANGED_REQUEST); one that does not delivers nothing.
- 0.8.0 selects `runtimeGate` on every token mutation (`portal.mint_app_token`,
  `exchange_code`, `refresh`) and on `game_client_bootstrap`, so it needs the ck-api release
  after v2.39.0 that serves it; an older API refuses those calls with a GraphQL validation
  error. The same release serves `playerProfile(s)`, the access suspension and
  `execRestartType`.
- Channel audio (message types 35 and 36) and the echo of your own voxel edits need replication
  server v0.37.0; an older one drops message type 35 and echoes nothing.
- The wheels link no audio codec (CrowdyCPP's optional libopus wrapper is built OFF): the
  voice helpers carry an app's codec frames without reading them.
