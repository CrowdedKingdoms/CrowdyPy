"""Voxel edits: the edit log, its history and rollback, and counting and removing recorded
edits (``client.voxels``).

A voxel edit is one row of an app's edit log: the chunk and local position that changed, the
new voxel type, an optional base64 ``state`` blob, and who made it when. A background job
later folds edits into the chunk's packed grid (:class:`~crowdypy.domains.chunks.ChunksAPI`).
Use this for authoritative reads, audit history and rollback; realtime edits are far cheaper
over the UDP replication path.

Chunk coordinates are int64 decimal strings, voxel positions 0-15 per axis, and ``appId`` /
``userId`` BigInt decimal strings. Every call needs a bearer token, and an app-scoped token
reaches only its own app (``UNAUTHENTICATED`` / ``FORBIDDEN``). :meth:`VoxelsAPI.rollback`,
:meth:`VoxelsAPI.count`, :meth:`VoxelsAPI.delete` and :meth:`VoxelsAPI.delete_until_complete`
need ``manage_apps`` on the app (``SCOPE_MISSING`` / ``FORBIDDEN``): call them with an app
token of an account that holds it.
"""

from __future__ import annotations

import builtins  # VoxelsAPI.list shadows the builtin in the class's annotations
from collections.abc import Mapping
from typing import Any

import msgspec

from crowdypy._generated import inputs
from crowdypy._generated import operations as ops
from crowdypy.domains._base import Domain, omit_none
from crowdypy.utils import bigint

__all__ = ["VOXEL_UPDATES_DELETE_MAX_CALLS", "VoxelUpdatesDeletion", "VoxelsAPI"]

#: The most ``deleteVoxelUpdates`` calls :meth:`VoxelsAPI.delete_until_complete` makes unless
#: it is given its own ``max_calls``.
VOXEL_UPDATES_DELETE_MAX_CALLS = 40


class VoxelUpdatesDeletion(msgspec.Struct, frozen=True, kw_only=True):
    """What :meth:`VoxelsAPI.delete_until_complete` did, over all the calls it made."""

    #: As the calls answered it: true when nothing was removed and the numbers are what a
    #: removal would remove.
    dry_run: bool
    #: Edits removed over all the calls. In a dry run, the edits that match.
    edits: int
    #: The sum of each call's ``chunks``. A chunk that two calls removed edits from is
    #: counted in both, so this can be more than the chunks that held a matching edit. A dry
    #: run makes one call and its number is exact.
    chunks: int
    #: How many ``deleteVoxelUpdates`` calls were made.
    calls: int
    #: True when the last call answered ``complete``: no matching edit is left. False when
    #: ``max_calls`` was reached first: call again with the same input.
    complete: bool


class VoxelsAPI(Domain):
    async def list(
        self, input: inputs.ListVoxelsInput | Mapping[str, Any]
    ) -> builtins.list[dict[str, Any]]:
        """The recorded edits of one chunk, by position; ``since`` keeps those at or after it.

        Pages with ``limit`` (1-65,536, the default) and ``skip`` (ck-api v2.67.0; before it the
        list was newest first and unbounded). A page shorter than ``limit`` is the last.
        Read-only.
        """
        result: builtins.list[dict[str, Any]] = await self._request(
            ops.LIST_VOXELS, {"input": input}
        )
        return result

    async def list_by_distance(
        self, input: inputs.ListVoxelUpdatesByDistanceInput | Mapping[str, Any]
    ) -> dict[str, Any]:
        """Recorded edits of the chunks of a region, grouped per chunk.

        A cube (``centerCoordinate`` and ``maxDistance``, 1-8, by increasing distance) or a box
        (``lowChunk`` and ``highChunk``, at most 4,913 chunks, by x, y, z; ck-api v2.67.0).
        Paginated over chunks, not voxels (``limit`` default 1000, ``skip``); ``since`` bounds
        the edits. It reads the edit log alone, so it returns edits in chunks whose grid was
        never stored; for a box ``centerCoordinate`` is its middle chunk. ``BAD_USER_INPUT`` for
        a ``maxDistance`` outside 1-8 or a box over 4,913 chunks. Read-only.

        **Keeping a region current with ``since``.** Pass the newest ``createdAt`` you have
        read, less a few seconds. An edit's ``createdAt`` is the time it was taken, and it
        becomes readable a moment later, so a read from exactly the newest time can miss an
        edit taken just before it and stored just after. Reading the overlap again returns
        edits you already hold. A read with ``since`` reports a new edit, an edit written
        again and a reverted edit (:meth:`rollback` stamps the revert with its own time). It
        cannot report an edit that is no longer there: edits a whole-chunk write replaced
        (the chunk's own time moves, so read ``chunks.by_distance`` with its ``since``) and
        edits :meth:`delete` removed (read the region again after a delete).
        """
        result: dict[str, Any] = await self._request(
            ops.LIST_VOXEL_UPDATES_BY_DISTANCE, {"input": input}
        )
        return result

    async def update(self, input: inputs.UpdateVoxelInput | Mapping[str, Any]) -> dict[str, Any]:
        """Record (upsert) one voxel edit; a background job folds it into the chunk's grid.

        Writes world state. ``location`` is 0-15 per axis and ``voxelType`` 0-255. Needs active
        app access and ``update_voxel_data`` (on a covering grid too, where grids cover the
        chunk), and is refused while the app's wilderness is closed for a chunk only its world
        grid covers (``SCOPE_MISSING`` / ``FORBIDDEN``).
        """
        result: dict[str, Any] = await self._request(ops.UPDATE_VOXEL, {"input": input})
        return result

    async def history(
        self,
        app_id: str | int,
        *,
        user_id: str | int | None = None,
        from_: str | None = None,
        to: str | None = None,
        limit: int | None = None,
        offset: int | None = None,
    ) -> builtins.list[dict[str, Any]]:
        """The app's immutable voxel edit history, newest first.

        Filter by ``user_id`` and an inclusive ISO-8601 ``from_`` / ``to`` window. ``limit``
        (default 500, 1-50000) and ``offset`` are deprecated offset paging: prefer
        :meth:`history_connection` for a large history. Read-only.
        """
        variables = omit_none(
            {
                "appId": bigint(app_id),
                "userId": bigint(user_id) if user_id is not None else None,
                "from": from_,
                "to": to,
                "limit": limit,
                "offset": offset,
            }
        )
        result: builtins.list[dict[str, Any]] = await self._request(
            ops.VOXEL_UPDATE_HISTORY, variables
        )
        return result

    async def history_connection(
        self,
        app_id: str | int,
        *,
        user_id: str | int | None = None,
        from_: str | None = None,
        to: str | None = None,
        first: int | None = None,
        after: str | None = None,
    ) -> dict[str, Any]:
        """Cursor-paginated :meth:`history`: ``edges { cursor node }``, ``pageInfo``, ``totalCount``.

        Page with ``first`` (default 50, max 200) and the previous page's
        ``pageInfo.endCursor`` as ``after``; the filters are :meth:`history`'s. Read-only.
        """
        variables = omit_none(
            {
                "appId": bigint(app_id),
                "userId": bigint(user_id) if user_id is not None else None,
                "from": from_,
                "to": to,
                "first": first,
                "after": after,
            }
        )
        result: dict[str, Any] = await self._request(ops.VOXEL_UPDATE_HISTORY_CONNECTION, variables)
        return result

    async def rollback(
        self, input: inputs.RollbackVoxelUpdatesInput | Mapping[str, Any]
    ) -> builtins.list[dict[str, Any]]:
        """Revert every edit ``userId`` made in ``appId`` between ``from`` and ``to``.

        A dry run unless ``dryRun`` is false: one result per affected voxel, nothing written,
        and ``applied`` true only for an edit actually reverted. Needs ``manage_apps`` on the
        org that owns the app (``SCOPE_MISSING`` / ``FORBIDDEN``). The idempotency key is a
        field of the input (``idempotencyKey``): the same key with identical input replays
        the first result, with different input it is ``IDEMPOTENCY_CONFLICT``; keys expire
        after 24 hours.
        """
        result: builtins.list[dict[str, Any]] = await self._request(
            ops.ROLLBACK_VOXEL_UPDATES, {"input": input}
        )
        return result

    async def count(
        self, selection: inputs.VoxelUpdateSelectionInput | Mapping[str, Any]
    ) -> dict[str, Any]:
        """Count an app's recorded voxel edits and the chunks that hold them
        (``voxelUpdateCount``; 0.42.0, Application API v2.95.0): every edit of the app, or
        those in a box of chunks, those made in a time window, or both. One edit is counted
        for each voxel position that holds one. Use it to see how much a world's edit log
        holds before you read it or remove from it. Read-only. Needs ``manage_apps`` on the
        app: call it with an app token of an account that holds it, as :meth:`rollback`.

        ``selection`` is ``appId``, an optional box (``lowChunk`` and ``highChunk``, both
        inclusive, of any size) and an optional time window (``from``, ``to``, both
        inclusive, on each edit's ``createdAt``). An edit carries the time of its last write:
        a position edited twice has the later time, and a reverted edit the time of the
        rollback. The answer is ``edits`` (a BigInt as a decimal string) and ``chunks``.
        """
        result: dict[str, Any] = await self._request(ops.VOXEL_UPDATE_COUNT, {"input": selection})
        return result

    async def delete(
        self, input: inputs.DeleteVoxelUpdatesInput | Mapping[str, Any]
    ) -> dict[str, Any]:
        """Remove an app's recorded voxel edits, whoever made them (``deleteVoxelUpdates``;
        0.42.0, Application API v2.95.0): those in a box of chunks, those made in a time
        window, a box and a window together, or every edit of the app (``everything``
        true). Needs ``manage_apps`` on the app: call it with an app token of an account that
        holds it, as :meth:`rollback`.

        - **A dry run unless the input says ``dryRun`` false.** The Application API's default
          is a dry run, and this method sends ``dryRun`` exactly as you give it: a mapping
          without it is a dry run. A dry run removes nothing and answers what the same call
          with ``dryRun`` false would remove.
        - **``dryRun`` false is destructive.** Removed edits cannot be brought back, and a
          later :meth:`rollback` does not restore them.
        - **No selection removes nothing.** With neither a box nor a time window the call is
          refused unless it says ``everything`` true. ``everything`` true together with a box
          or a window is refused too.
        - **One call removes for a bounded time,** about 15 seconds at the longest. When
          ``complete`` is false, matching edits are left: call again with the same input
          until it is true (:meth:`delete_until_complete` does that). Keep the client's
          ``timeout`` above that time.

        Where an edit is removed, the chunk reads as it did before the edit: its stored grid
        if it has one, otherwise whatever the game generates there. Stored chunk grids are not
        touched. The edit history (:meth:`history`) keeps every edit and records each
        removal. A :meth:`list_by_distance` read with ``since`` does not report a removal, so
        a reader that keeps a region current reads the region again afterwards. The chunks
        are announced to the app's hubs as any voxel change is, unless one call removed edits
        from more than 2,048 chunks.

        The answer is ``dryRun``, ``edits`` (a BigInt as a decimal string: removed by this
        call, or in a dry run the edits that match), ``chunks`` (removed from by this call,
        or in a dry run holding a matching edit) and ``complete`` (always true in a dry run).
        ``BAD_USER_INPUT`` for no selection, or ``everything`` with one.
        """
        result: dict[str, Any] = await self._request(ops.DELETE_VOXEL_UPDATES, {"input": input})
        return result

    async def delete_until_complete(
        self,
        input: inputs.DeleteVoxelUpdatesInput | Mapping[str, Any],
        *,
        max_calls: int = VOXEL_UPDATES_DELETE_MAX_CALLS,
    ) -> VoxelUpdatesDeletion:
        """:meth:`delete`, called again with the same input until the answer is ``complete``
        or ``max_calls`` calls were made, with the totals. For a removal too large for one
        call. ``dryRun`` is passed as you give it, so this is a dry run too unless the input
        says ``dryRun`` false; a dry run completes in one call.

        A call that fails stops the loop and its error is raised. What the earlier calls
        removed stays removed, and calling again with the same input removes the rest. A
        selection that other clients keep adding edits to may never complete: ``max_calls``
        bounds it.

        Raises :class:`ValueError` before any request for a ``max_calls`` that is not a whole
        number of 1 or more.
        """
        if isinstance(max_calls, bool) or not isinstance(max_calls, int) or max_calls < 1:
            raise ValueError(
                "voxels.delete_until_complete takes a max_calls that is a whole number of 1 or more"
            )
        # One copy, made before the first call: every call sends the selection as it was
        # when this method was called, whatever the caller does to its mapping (or its input
        # struct, or the chunk objects inside) while the calls are out. A removal that
        # changed its selection halfway would remove what nobody asked for.
        selection: dict[str, Any] = msgspec.to_builtins(input)
        edits = chunks = calls = 0
        dry_run = True
        complete = False
        while not complete and calls < max_calls:
            answer = await self.delete(selection)
            calls += 1
            edits += int(answer["edits"])
            chunks += int(answer["chunks"])
            dry_run = bool(answer["dryRun"])
            complete = bool(answer["complete"])
        return VoxelUpdatesDeletion(
            dry_run=dry_run, edits=edits, chunks=chunks, calls=calls, complete=complete
        )
