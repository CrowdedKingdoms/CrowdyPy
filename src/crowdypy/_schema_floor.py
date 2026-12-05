"""Reading what an Application API answers a document that selects a field its schema does
not have yet. Not exported. CrowdyJS (``src/schema-floor.ts``) and CrowdyCPP
(``crowdy/graphql/schema_floor.hpp``) apply the same rule; change all three together.

A GraphQL server checks a whole document against its schema before it runs any of it, so one
newer field refuses the request: HTTP 400, with one error for each thing it does not know,
code ``GRAPHQL_VALIDATION_FAILED``, and nothing done.

Almost every SDK call simply needs the Application API it was built against
(``docs/compatibility.md``). A call a game makes at run time must not stop working on a tier
whose API is one release behind for a field the game may not need, so such a call asks with
the field, and on exactly this refusal asks again without it.

Both clients share this module (``scripts/unasync.py`` leaves it out): put nothing that waits
in it.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from typing import Any

from crowdypy._operation import Operation
from crowdypy.errors import CrowdyGraphQLError, CrowdyHttpError

__all__ = ["refused_only_for_unknown_field", "without_field"]

_VALIDATION_FAILED = "GRAPHQL_VALIDATION_FAILED"
_NAME = re.compile(r"[_A-Za-z][_0-9A-Za-z]*")


def _refusal_entries(error: object) -> list[Any] | None:
    """The entries of ``errors[]`` an error carries: a GraphQL error's own, or a 400's JSON
    body's."""
    if isinstance(error, CrowdyGraphQLError):
        return list(error.graphql_errors)
    if not isinstance(error, CrowdyHttpError) or error.status != 400:
        return None
    try:
        body = json.loads(error.body)
    except ValueError:
        return None
    errors = body.get("errors") if isinstance(body, dict) else None
    return errors if isinstance(errors, list) else None


def refused_only_for_unknown_field(error: object, type_name: str, field: str) -> bool:
    """True when ``error`` is an Application API refusing a document for one reason alone:
    its schema has no ``field`` on ``type_name``. Every entry of the refusal must say exactly
    that (the validation code, and GraphQL's own sentence for an unknown field), so a
    document refused for anything else as well is not taken for this: asking again without
    the field would be refused again. CrowdyJS's ``refusedOnlyForUnknownField``."""
    entries = _refusal_entries(error)
    if not entries:
        return False
    sentence = f'Cannot query field "{field}" on type "{type_name}".'
    for entry in entries:
        if not isinstance(entry, Mapping):
            return False
        extensions = entry.get("extensions")
        code = extensions.get("code") if isinstance(extensions, Mapping) else None
        message = entry.get("message")
        if code != _VALIDATION_FAILED or not isinstance(message, str):
            return False
        # GraphQL may add a suggestion after the sentence ("Did you mean ...?").
        if message != sentence and not message.startswith(f"{sentence} "):
            return False
    return True


def without_field(operation: Operation, under: str, field: str) -> Operation:
    """``operation`` without the field ``field`` where it is selected directly under the root
    field ``under``: the same operation, name and variables, for an Application API whose
    schema does not have the field yet. CrowdyJS's ``withoutField``.

    The field is one of the SDK's own documents', selected by its bare name (no alias, no
    arguments, no selection of its own). Raises :class:`ValueError` when the document does
    not select it exactly once there, so a document that changed shape fails where it is
    made and never at a caller."""
    document = operation.document
    found: list[tuple[int, int]] = []
    depth = 0
    #: The name of the root field whose selection set is open, while inside one.
    root: str | None = None
    last_name: str | None = None
    #: How deep in ``(`` an argument list is: names there are arguments and values.
    parens = 0
    index = 0
    length = len(document)
    while index < length:
        char = document[index]
        if char == "#":  # a comment runs to the end of its line
            end = document.find("\n", index)
            index = length if end == -1 else end
            continue
        if char == '"':
            block = document.startswith('"""', index)
            close = '"""' if block else '"'
            index += len(close)
            while index < length and not document.startswith(close, index):
                index += 2 if document[index] == "\\" and not block else 1
            index += len(close)
            continue
        if char == "(":
            parens += 1
        elif char == ")":
            parens -= 1
        elif char == "{":
            depth += 1
            if depth == 2:
                root = last_name
        elif char == "}":
            if depth == 2:
                root = None
            depth -= 1
        elif parens == 0 and (match := _NAME.match(document, index)) is not None:
            name = match.group()
            start, index = index, match.end()
            if depth == 2 and root == under and name == field:
                found.append((start, index))
            if depth >= 1:
                last_name = name
            continue
        index += 1
    if len(found) != 1:
        raise ValueError(
            f"{operation.name} selects {field!r} under {under!r} {len(found)} time(s), not once"
        )
    start, end = found[0]
    rest = document[end:].lstrip(" \t")
    if rest[:1] in ("(", "{", ":", "@"):
        raise ValueError(f"{operation.name} selects {field!r} with more than its name")
    # The field goes with the white space before it, so the line it stood on goes too.
    before = document[:start].rstrip()
    if before.endswith(":"):
        raise ValueError(f"{operation.name} selects {field!r} under an alias")
    return Operation(
        name=operation.name,
        kind=operation.kind,
        document=before + document[end:],
        root_fields=operation.root_fields,
    )
