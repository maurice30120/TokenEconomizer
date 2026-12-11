"""Reading and writing the JSON documents this harness publishes, in one place.

Two modules of the #159 machinery publish a document -- the qualification runner's run
document and the report built from it -- and both have to be byte-stable, because a committed
rendering is diff-checked against a regeneration. `render`/`write` therefore live here rather
than in each of them: a copy is what drifts, and a drifted copy would make "reproducible"
mean two different things on two pages.

`read` is deliberately not forgiving. An unreadable file is not an absent one: a truncated
row, a marker written by a half-finished run and a permissions mistake are three different
facts from "the file is not there", and a reader that folds them together publishes the
absence of a measurement as a measurement of zero. `read_optional` is the only function here
that answers a missing file, and it answers it with the caller's own default.
"""
from __future__ import annotations

import json
import os

__all__ = [
    "DocumentRefusal",
    "read",
    "read_optional",
    "render",
    "write",
]


class DocumentRefusal(ValueError):
    """A document is present and cannot be read, or does not parse.

    Never swallowed into a default: `pinned_exports` refuses a present-but-wrong export
    rather than reading it as absent, and this is the same rule for every JSON document the
    #159 machinery reads.
    """

    code = "unreadable-document"

    def __init__(self, message, code=None, path=None):
        super().__init__(message)
        if code:
            self.code = code
        self.path = str(path or "")

    def as_dict(self):
        return {"code": self.code, "message": str(self), "path": self.path}


def read(path):
    """The parsed document at `path`, or `DocumentRefusal` naming it and what failed."""
    try:
        with open(str(path), encoding="utf-8") as handle:
            return json.load(handle)
    except OSError as error:
        raise DocumentRefusal(
            f"unreadable-document: {path} exists but could not be read ({error}); an "
            f"unreadable file is not an absent one, so nothing is inferred from it",
            code="unreadable-document", path=path)
    except ValueError as error:
        raise DocumentRefusal(
            f"unreadable-document: {path} is not valid JSON ({error}); a truncated document "
            f"is not an absent one, so nothing is inferred from it",
            code="malformed-document", path=path)


def read_optional(path, default=None):
    """`read(path)`, or `default` when `path` does not exist. Never a silent parse failure."""
    if not os.path.exists(str(path)):
        return default
    return read(path)


def render(document):
    """Byte-stable JSON, so a committed rendering can be diff-checked."""
    return json.dumps(document, indent=2, sort_keys=True) + "\n"


def write(path, document):
    """Write `render(document)` to `path`, creating its directory. Returns `path`."""
    directory = os.path.dirname(str(path))
    if directory:
        os.makedirs(directory, exist_ok=True)
    with open(str(path), "w", encoding="utf-8") as handle:
        handle.write(render(document))
    return path
