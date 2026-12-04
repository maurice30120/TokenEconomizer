"""The metadata and proofs a Pi `read` returned, kept for the fold that must prove things about them.

A Pi read may return only part of a file (`offset` and/or `limit`), and its result is stored in
the session log as text: by the time the session is folded, the file may have changed, and
re-reading it then would prove nothing about what the model actually saw. So the hook validates
the logged result against the file bytes at the instant the read returns -- `match_read` is the
contract, and it recovers exactly one line window whose bytes are the result's body -- and it
computes the proofs of the observed window right then, with Tree-sitter, over the bytes the
read returned. Only metadata is kept: the call, the path, the file version, the observed range,
the result's fingerprint and the proofs. No copy of the file is stored, so nothing later could
re-derive or replace what the read saw; the fold checks the transcript against that metadata
and uses the proofs as they were computed.

Anything the hook cannot pin down -- a lossy result, a footer whose counts disagree, a window
that is not there -- yields no match, and therefore no proof.
"""
import hashlib
import json
import os
import re
import shutil
import time

from .proof import file_proof, symbol_proofs_in
from .provenance import Scope

MAX_CAPTURE_BYTES = 8 * 1024 * 1024   # one captured file
MAX_CAPTURES = 12                     # captured reads kept per session
MAX_SESSION_BYTES = 8 * 1024 * 1024   # captured metadata kept per session
EXPIRE_SECONDS = 7 * 24 * 3600        # older session directories go

# Pi appends one footer while content remains, and only then: `<body>\n\n[<footer>]`. The
# trailing empty line of a newline-terminated file is a line, which is why a five-line file
# reports `[4 more lines in file. Use offset=3 ...]` after two lines.
_FOOTER = re.compile(
    r"\n\n\[(?:(?P<showing>Showing lines (?P<first>\d+)-(?P<last>\d+) of (?P<total>\d+)"
    r"(?: \([^)]*KB limit\))?)|(?:(?P<more>\d+) more lines in file))\. "
    r"Use offset=(?P<next>\d+) to continue\.\]\Z")
# The first line alone is over the byte limit: the result carries no content to match.
_OVERSIZE = re.compile(r"\A\[Line \d+ is [^\]]*exceeds [\d.]+KB limit")


def match_read(text, data, offset=None, limit=None):
    """The line window `text` reports, read from `data`; None when it is not pinned down."""
    if not isinstance(text, str) or not isinstance(data, bytes) or "\ufffd" in text \
            or _OVERSIZE.match(text):
        return None
    try:
        lines = data.decode("utf-8").split("\n")
    except UnicodeDecodeError:
        return None
    total = len(lines)
    start = 1 if offset is None else offset
    if type(start) is not int or start < 1 or start > total \
            or (limit is not None and (type(limit) is not int or limit < 0)):
        return None
    readings = [(text, None)]
    footer = _FOOTER.search(text)
    if footer:
        # The same text may be the file's own last lines: keep both readings, accept one only.
        readings.append((text[:footer.start()], footer))
    found = [m for m in (_window(lines, body, tail, start, total, limit)
                         for body, tail in readings) if m is not None]
    return found[0] if len(found) == 1 else None


def _window(lines, body, footer, start, total, limit):
    # Walk the candidate ends once, tracking how far into `body` the joined lines reach: adding
    # a line only ever lengthens the join, so the walk can stop as soon as the body's end is
    # passed. Comparing in place keeps the whole search over the file's bytes, where rebuilding
    # each prefix made a partial read of a large file quadratic (and stalled the hook).
    end, pos, found = start, 0, None
    while end <= total:
        if end > start:
            if pos >= len(body) or body[pos] != "\n":
                break
            pos += 1
        line = lines[end - 1]
        if not body.startswith(line, pos):
            break
        pos += len(line)
        if pos >= len(body):
            found = end if pos == len(body) else None
            break
        end += 1
    if found is None:
        return None
    end = found
    if footer is None:
        if end != total or (limit is not None and limit < end - start + 1):
            return None
    elif int(footer.group("next")) != end + 1:
        return None
    elif footer.group("showing") is not None:
        if (int(footer.group("first")) != start or int(footer.group("last")) != end
                or int(footer.group("total")) != total
                or (limit is not None and end - start + 1 > limit)):
            return None
    elif int(footer.group("more")) != total - end:
        return None
    return {"offset": start, "lines": end - start + 1, "total_lines": total,
            "complete": start == 1 and end == total}


def result_fingerprint(text):
    """The identity of one read's result text: what ties a stored capture to its transcript."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def observed_body(text, offset, lines, total):
    """The observed lines of a captured read's result text, when its stored range still agrees.

    `match_read` pinned the text against the file's bytes when the read returned, and the
    stored range is the window it found; here, without the bytes, the text and the range must
    still tell one story. The text is either the window itself -- the read ran to the file's
    end and Pi appended no footer -- or the window plus the footer, whose counts must describe
    the stored range. A range that fits both readings is the ambiguity `match_read` refuses,
    so it is refused here too, as is a range that fits neither.
    """
    if (not isinstance(text, str) or type(offset) is not int or type(lines) is not int
            or type(total) is not int or offset < 1 or lines < 1
            or offset + lines - 1 > total):
        return None
    plain = text if offset + lines - 1 == total and len(text.split("\n")) == lines else None
    cut = None
    footer = _FOOTER.search(text)
    if footer is not None:
        cut = text[:footer.start()]
        if not _footer_agrees(footer, offset, lines, total) or len(cut.split("\n")) != lines:
            cut = None
    if plain is not None and cut is not None:
        return None
    return plain if plain is not None else cut


def _footer_agrees(footer, offset, lines, total):
    last = offset + lines - 1
    if int(footer.group("next")) != last + 1:
        return False
    if footer.group("showing") is not None:
        return (int(footer.group("first")) == offset and int(footer.group("last")) == last
                and int(footer.group("total")) == total)
    return int(footer.group("more")) == total - last


def session_dir(store, session_id):
    """Where one session's captures live: the hook that writes them and the fold share a store.

    The sanitized id alone can name two sessions at once (`a/b` and `a__b` both read
    `a__b`), so the raw id's digest keeps their captures apart.
    """
    raw = str(session_id)
    name = re.sub(r"[^A-Za-z0-9_.-]", "__", raw).rstrip(". ") or "session"
    digest = hashlib.sha256(os.fsencode(raw)).hexdigest()[:12]
    return store.path("knowledge_captures", f"{name}-{digest}")


def record(store, session_id, ctx, payload, scope=None):
    """Keep the proofs and metadata this `read` yielded; the hook is where a failure is logged.

    `scope` names the roots this session's reads may come from -- another checkout of the same
    logical repository, or the workspace a harness attests for one benchmark attempt -- and
    defaults to the session's own checkout alone (see `provenance.Scope`). A capture taken in
    another root records that root, because a partial read is proved against the checkout it was
    actually made in; a read attributed to no root is not captured at all.
    """
    response, args = payload.get("tool_response"), payload.get("tool_input")
    if (payload.get("tool_name") != "read" or not isinstance(response, dict)
            or response.get("isError") is not False or not isinstance(args, dict)):
        return
    offset = args.get("offset")
    limit = args.get("limit")
    if ("offset" not in args and "limit" not in args) or not isinstance(args.get("path"), str) \
            or ("offset" in args and _count(offset, 1) is None) \
            or ("limit" in args and _count(limit, 0) is None):
        return
    tool_use_id = payload.get("tool_use_id")
    if not isinstance(tool_use_id, str) or not tool_use_id:
        return
    root = os.path.realpath(ctx.repo.root)
    target = os.path.realpath(os.path.join(root, args["path"]))
    scope = scope if scope is not None else Scope(root)
    origin = scope.origin(target)
    if origin is None or not os.path.isfile(target):
        return
    if os.path.getsize(target) > MAX_CAPTURE_BYTES:
        return
    with open(target, "rb") as stream:
        data = stream.read(MAX_CAPTURE_BYTES + 1)
    if len(data) > MAX_CAPTURE_BYTES:
        return
    text = response.get("content")
    match = match_read(text, data, offset, limit)
    if match is None:
        return
    file = file_proof(origin, os.path.relpath(target, origin), data, complete=True)
    if not file:
        return
    # The proofs are computed now, while the bytes are still the ones the read returned: a later
    # pass could not attribute them to that read. A read that covers the file keeps the file
    # contract instead, which the stored range lets the fold recognize.
    first = match["offset"]
    entry = {"tool_use_id": tool_use_id, "path": file["path"], "version": file["sha256"],
             "offset": first, "lines": match["lines"], "total_lines": match["total_lines"],
             "result": result_fingerprint(text),
             "symbols": {} if match["complete"]
             else symbol_proofs_in(origin, file["path"], data, first, first + match["lines"] - 1)}
    if origin != scope.primary:
        entry["origin"] = origin
    _store_capture(store, session_id, entry)


def _count(value, floor):
    return value if type(value) is int and value >= floor else None


def _store_capture(store, session_id, entry):
    """Add the entry to the session's index, under the store's capture lock.

    Two hooks of one session may run at once; a lock that stayed taken skips the capture,
    which fails closed: the read then has nothing to prove itself against at the fold.
    """
    with store.locked("knowledge_captures") as got:
        if not got:
            return
        directory = session_dir(store, session_id)
        _expire(store)
        index = _read_index(directory)
        # The same call may be delivered again (a hook replay): the first capture is the closest
        # to the read, so a later one never replaces it.
        if any(c.get("tool_use_id") == entry["tool_use_id"] for c in index):
            return
        captures = [c for c in index if _valid(c)]
        size = sum(len(json.dumps(c, sort_keys=True)) for c in captures)
        if (len(captures) >= MAX_CAPTURES
                or size + len(json.dumps(entry, sort_keys=True)) > MAX_SESSION_BYTES):
            return
        store.write(_relative(store, directory, "index.json"),
                    {"captures": list(index) + [entry]})


def _relative(store, directory, name):
    return os.path.join(os.path.relpath(directory, store.base), name)


def _read_index(directory):
    try:
        with open(os.path.join(directory, "index.json"), encoding="utf-8") as stream:
            document = json.load(stream)
    except (OSError, ValueError):
        return []
    captures = document.get("captures") if isinstance(document, dict) else None
    return [c for c in captures if isinstance(c, dict)] if isinstance(captures, list) else []


def _valid(entry):
    """A capture the fold can read: the metadata and proofs one read-time capture stored.

    An entry of an older layout -- the whole-file bytes this fold no longer reads -- has none
    of these fields, and is ignored rather than guessed from.
    """
    return (isinstance(entry, dict) and isinstance(entry.get("tool_use_id"), str)
            and isinstance(entry.get("path"), str) and isinstance(entry.get("version"), str)
            and isinstance(entry.get("result"), str)
            and type(entry.get("offset")) is int and type(entry.get("lines")) is int
            and type(entry.get("total_lines")) is int
            and (entry.get("origin") is None or isinstance(entry["origin"], str))
            and isinstance(entry.get("symbols"), dict)
            and all(isinstance(proof, dict) for proof in entry["symbols"].values()))


def _expire(store):
    parent = store.path("knowledge_captures")
    cutoff = time.time() - EXPIRE_SECONDS
    try:
        with os.scandir(parent) as entries:
            for entry in entries:
                if entry.is_dir() and entry.stat().st_mtime < cutoff:
                    shutil.rmtree(entry.path, ignore_errors=True)
    except OSError:
        pass


def load(directory):
    """The captures of one session directory, by the tool call that made them: the metadata
    and the proofs computed when the read returned. Historical captures -- the old whole-file
    layout the fold no longer reads -- are ignored cleanly, never inferred."""
    return {entry["tool_use_id"]: entry
            for entry in _read_index(directory) if _valid(entry)}


def discard(directory):
    """Forget one session's captures: the fold has taken what it can from them."""
    shutil.rmtree(directory, ignore_errors=True)
