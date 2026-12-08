"""The metadata and proofs a file read returned, kept for the fold that must prove them.

A read may return only part of a file (an `offset` and/or a `limit`), and its result is stored in
the session log: by the time the session is folded, the file may have changed, and re-reading it
then would prove nothing about what the model actually saw. So the hook validates the logged
result against the file bytes at the instant the read returns -- each host's own contract, below,
recovers exactly one line window whose bytes are the result's body -- and it computes the proofs
of the observed window right then, with Tree-sitter, over the bytes the read returned. Only
metadata is kept: the call, the path, the file version, the observed range, the result's
fingerprint and the proofs. No copy of the file is stored, so nothing later could re-derive or
replace what the read saw; the fold checks the transcript against that metadata and uses the
proofs as they were computed.

Each host states its window differently -- Pi in a footer appended to the result text, Vibe in
the structured result's own zero-based `offset` and `lines_read`, Claude Code in the 1-based
`startLine`/`numLines` its result carries, Copilot CLI only in the text it returned -- so each
has one `_<host>_read` function that reads the payload and returns a `_Read`: the call, the
path, the result text, and a window function over the file's bytes. Everything after that point
is the same code for every host, so a new host adapts a shape here instead of growing a second
engine.

Anything the hook cannot pin down -- a lossy result, a footer whose counts disagree, a window
that is not there, text that is not the file's own bytes -- yields no match, and no proof.
"""
import collections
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

# The hosts whose read-time lane is measured: each has a `_<host>_read` shape below, and only
# they are asked for a capture. A host missing here is not attested -- it keeps whatever read
# evidence its transcript proves on its own, and no read-time metadata.
CAPTURE_HOSTS = ("pi", "vibe", "claude", "copilot")

# A payload that states one record two ways, in disagreement: no record at all.
_MISSING = object()

# One read, as its host states it: the call it answers for, the file, the result text whose
# fingerprint ties it to the transcript, and how to recover the window from the file's bytes.
_Read = collections.namedtuple("_Read", "call_id path text window")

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


def vibe_window(offset, lines):
    """The 1-based range a Vibe read's own counts describe: `offset` is zero-based.

    The same conversion at both ends of the lane -- the capture stores the range it computes
    from the result when the read returns, and the fold recomputes it from the transcript's
    structured result -- so a transcript whose counts moved is caught by comparing the two.
    """
    if type(offset) is not int or type(lines) is not int or offset < 0 or lines < 1:
        return None
    return offset + 1, lines


def proven_body(capture, text, window=None):
    """The text one capture proves for a transcript's read, or None when it proves nothing.

    The one place that decides a capture proves a read, for every host. A capture is the
    read-time record: its fields must be usable, and the transcript's result text must be the
    one it fingerprinted. The window then has to be the same on both sides: a host whose result
    states its own range with no footer (Vibe) passes it as `window`, in the file's 1-based
    numbering, and it must equal the captured range; a host whose text states the range in a
    footer (Pi) passes none, and the text must still describe the stored range itself.

    Returns the observed text: for a footer host, the result text with its footer cut; for a
    host whose result is the window's own bytes, the text itself.
    """
    if (not isinstance(capture, dict) or not isinstance(text, str)
            or not isinstance(capture.get("path"), str)
            or not isinstance(capture.get("version"), str)
            or not isinstance(capture.get("result"), str)
            or not isinstance(capture.get("symbols"), dict)):
        return None
    offset, lines, total = capture.get("offset"), capture.get("lines"), capture.get("total_lines")
    if (type(offset) is not int or type(lines) is not int or type(total) is not int
            or result_fingerprint(text) != capture["result"]):
        return None
    if window is None:
        return observed_body(text, offset, lines, total)
    return text if tuple(window) == (offset, lines) else None


def record(store, session_id, ctx, payload, scope=None, host="pi"):
    """Keep the proofs and metadata this `read` yielded; the hook is where a failure is logged.

    `host` names which host's read this payload is, and so which shape reads it (`_SHAPES`); the
    default is the reference host, whose extension is the only one that ever called this without
    naming itself. `scope` names the roots this session's reads may come from -- another checkout
    of the same logical repository, or the workspace a harness attests for one benchmark attempt
    -- and defaults to the session's own checkout alone (see `provenance.Scope`). A capture taken
    in another root records that root, because a partial read is proved against the checkout it
    was actually made in; a read attributed to no root is not captured at all.
    """
    shape = _SHAPES.get(host)
    read = shape(payload) if shape is not None else None
    if read is None:
        return
    root = os.path.realpath(ctx.repo.root)
    target = os.path.realpath(os.path.join(root, read.path))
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
    match = read.window(data)
    if match is None:
        return
    file = file_proof(origin, os.path.relpath(target, origin), data, complete=True)
    if not file:
        return
    # The proofs are computed now, while the bytes are still the ones the read returned: a later
    # pass could not attribute them to that read. A read that covers the file keeps the file
    # contract instead, which the stored range lets the fold recognize.
    first = match["offset"]
    entry = {"tool_use_id": read.call_id, "path": file["path"], "version": file["sha256"],
             "offset": first, "lines": match["lines"], "total_lines": match["total_lines"],
             "result": result_fingerprint(read.text),
             "symbols": {} if match["complete"]
             else symbol_proofs_in(origin, file["path"], data, first, first + match["lines"] - 1)}
    if origin != scope.primary:
        entry["origin"] = origin
    _store_capture(store, session_id, entry)


def captures(host):
    """Whether this host's reads are captured at read time: the measured lanes `record` reads."""
    return host in CAPTURE_HOSTS


def _pi_read(payload):
    """One Pi `read`: `tool_response.content` is the result text, whose footer states the window,
    and `match_read` pins it against the file's bytes."""
    response, args = payload.get("tool_response"), payload.get("tool_input")
    if (payload.get("tool_name") != "read" or not isinstance(response, dict)
            or response.get("isError") is not False or not isinstance(args, dict)):
        return None
    offset = args.get("offset")
    limit = args.get("limit")
    if (("offset" not in args and "limit" not in args) or not isinstance(args.get("path"), str) \
            or ("offset" in args and _count(offset, 1) is None) \
            or ("limit" in args and _count(limit, 0) is None)):
        return None
    call_id, text = payload.get("tool_use_id"), response.get("content")
    if not isinstance(call_id, str) or not call_id or not isinstance(text, str):
        return None
    return _Read(call_id, args["path"], text, lambda data: match_read(text, data, offset, limit))


def _line_window(content, data, first, lines=None):
    """`content` as lines `first..` of the file's own text, joined, or None.

    Claude Code and Copilot CLI both return a window as the file's lines joined by newlines --
    no gutter, no footer, and no newline past the last line returned -- and both state the
    window in 1-based line numbers, which is the convention `symbol_proofs_in` and the digest
    already use. `lines` is passed when the host states the count (Claude); a host that states
    none (Copilot) has it counted from the text itself, and the join is what checks it.
    """
    if not isinstance(content, str) or type(first) is not int or first < 1:
        return None
    try:
        every = data.decode("utf-8").split("\n")
    except UnicodeDecodeError:
        return None
    if lines is None:
        lines = len(content.split("\n"))
    if type(lines) is not int or lines < 1:
        return None
    last = first + lines - 1
    if last > len(every) or "\n".join(every[first - 1:last]) != content:
        return None
    return {"offset": first, "lines": lines, "total_lines": len(every),
            "complete": first == 1 and last == len(every)}


def _claude_read(payload):
    """One Claude Code `Read`, as measured on 2.1.104.

    `tool_response.file` is the tool's own record: the raw text of the window plus the counts it
    returned. The requested `offset`/`limit` are deliberately not read -- Claude clamps them
    (`offset=45, limit=100` came back as 17 lines at EOF) -- and `totalLines` counts the empty
    line past a file's last newline, which is the convention this module already stores. A read
    that failed never reaches here: it fires `PostToolUseFailure`, with no content and no
    `isError` field.
    """
    response, args = payload.get("tool_response"), payload.get("tool_input")
    if (payload.get("tool_name") != "Read" or not isinstance(response, dict)
            or response.get("type") != "text" or not isinstance(args, dict)):
        return None
    call_id, path, file = payload.get("tool_use_id"), args.get("file_path"), response.get("file")
    if (not isinstance(call_id, str) or not call_id or not isinstance(path, str)
            or not isinstance(file, dict)):
        return None
    content, named = file.get("content"), file.get("filePath")
    if not isinstance(content, str) \
            or (isinstance(named, str) and os.path.isabs(named)
                and os.path.realpath(named) != os.path.realpath(path)):
        return None
    start, lines, total = file.get("startLine"), file.get("numLines"), file.get("totalLines")
    if type(start) is not int or type(lines) is not int or type(total) is not int:
        return None
    return _Read(call_id, path, content,
                 lambda data: _claude_window(content, data, start, lines, total))


def _claude_window(content, data, start, lines, total):
    """The window Claude states, once the file's own bytes confirm its counts."""
    window = _line_window(content, data, start, lines)
    return window if window and window["total_lines"] == total else None


def _one(*values):
    """The one value a payload states under several spellings, or None.

    `_MISSING` when the spellings disagree: a host's native key and the alias this plugin's
    adapters use name one record, and two readings of it that differ name none.
    """
    found = [value for value in values if value is not None]
    if not found:
        return None
    return found[0] if all(value == found[0] for value in found[1:]) else _MISSING


def _copilot_read(payload):
    """One Copilot CLI `view`, as measured on 1.0.119.

    The tool is `view`, not `Read` -- a matcher copied from Claude Code captures nothing -- and
    the result states no line count at all, so the window comes from the text itself, anchored
    at `view_range[0]`. `view_range[1]` is a request Copilot clamps (`[45, 144]` returned 17
    lines), never the window. The payload arrives in Copilot's own camelCase; the snake_case
    spelling this plugin's readers use is accepted as the same record.
    """
    name = _one(payload.get("toolName"), payload.get("tool_name"))
    args = _one(payload.get("toolArgs"), payload.get("tool_input"))
    result = _one(payload.get("toolResult"), payload.get("tool_result"))
    call_id = _one(payload.get("toolCallId"), payload.get("tool_use_id"),
                   payload.get("tool_call_id"))
    if not isinstance(args, dict) or not isinstance(result, dict):
        return None
    status = _one(result.get("resultType"), result.get("result_type"))
    text = _one(result.get("textResultForLlm"), result.get("text_result_for_llm"))
    path = args.get("path")
    if (name != "view" or status != "success" or not isinstance(call_id, str) or not call_id
            or not isinstance(text, str) or not isinstance(path, str) or not path):
        return None
    window = args.get("view_range")
    if window is not None and (not isinstance(window, list) or len(window) != 2
                               or any(type(number) is not int for number in window)
                               or window[0] < 1):
        return None
    first = window[0] if window is not None else 1
    return _Read(call_id, path, text, lambda data: _copilot_window(text, data, first, window))


def _copilot_window(text, data, first, window=None):
    """The window Copilot returned: its text at `first`, and not past what it was asked for."""
    found = _line_window(text, data, first)
    if not found:
        return None
    if window is not None and found["offset"] + found["lines"] - 1 > window[1]:
        return None
    return found


def _vibe_read(payload):
    """One unified-harness Vibe `file_system.read_file`.

    The payload is the one measured on Vibe 3.2.1: `tool_output` is the tool's own structured
    result (the host copies it to `tool_response`), `tool_status` is the success flag, the call id
    is `tool_call_id`, and the file is named `file_path` in the input because Vibe renames the
    log's `path`. The text a hook may have appended to the rendered result never reaches here:
    only the structured result is the tool's record.
    """
    response, args = payload.get("tool_response"), payload.get("tool_input")
    if (payload.get("tool_name") != "file_system.read_file"
            or payload.get("tool_status") != "success"
            or not isinstance(response, dict) or not isinstance(args, dict)):
        return None
    call_id, text, path = (payload.get("tool_call_id"), response.get("content"),
                          response.get("path"))
    if (not isinstance(call_id, str) or not call_id or not isinstance(text, str)
            or not isinstance(path, str) or not path):
        return None
    # The hook's argument and the result's path are one record under two spellings (the log keeps
    # `path`, the hook renames it): two different absolute files would be two reads, so refuse.
    named = args.get("file_path")
    if isinstance(named, str) and os.path.isabs(named) \
            and os.path.realpath(named) != os.path.realpath(path):
        return None
    return _Read(call_id, path, text, lambda data: _vibe_window(response, text, data))


def _vibe_window(response, text, data):
    """The lines a Vibe read returned, pinned by the file's own bytes.

    `offset` is zero-based -- Vibe's own projection computes `start_line = offset + 1` -- and
    `lines_read` counts the lines it returned, so the window is lines `offset + 1` to
    `offset + lines_read`. The file decides the rest: the text must be exactly those lines' bytes,
    and `total_lines` is counted here, never taken from the result. `total_lines` and
    `next_offset` are absent on 398 of 1,526 measured reads, so neither is required; both are
    cross-checked when the host does report them. `was_truncated` is read for nothing: 52 measured
    reads report it false with a window that starts mid-file, so it is no completeness flag.

    Vibe counts the lines of a newline-terminated file as an editor does -- the empty line past
    the last newline is no line of it -- where Pi's footer counts it as one more. Both hosts keep
    the same rule for the stored range (`offset == 1` and `offset + lines - 1 == total_lines` is
    the whole file), so the fold reads one convention per capture, never one per host.
    """
    offset, lines = response.get("offset"), response.get("lines_read")
    window = vibe_window(offset, lines)
    if window is None:
        return None
    first, count = window
    try:
        every = data.decode("utf-8").split("\n")
    except UnicodeDecodeError:
        return None
    total = len(every) - 1 if data.endswith(b"\n") else len(every)
    last = first + count - 1
    if total < 1 or last > total:
        return None
    # The text starts at the first byte of line `offset + 1`, and ends either at the file's end
    # or on the newline that terminates the last line it returned: a window cannot stop mid-line.
    start = sum(len(line.encode("utf-8")) + 1 for line in every[:offset])
    raw = text.encode("utf-8")
    end = start + len(raw)
    if data[start:end] != raw or (end != len(data) and data[end - 1:end] != b"\n"):
        return None
    # The text must also cover exactly the lines it says it did: one newline per returned line,
    # and no newline after a last line the file does not terminate.
    covered = text.count("\n") + (0 if text.endswith("\n") else 1)
    if covered != lines:
        return None
    if response.get("returned_bytes") not in (None, len(raw)) \
            or response.get("file_size_bytes") not in (None, len(data)) \
            or response.get("next_offset") not in (None, offset + lines):
        return None
    return {"offset": first, "lines": lines, "total_lines": total,
            "complete": first == 1 and last == total}


_SHAPES = {"pi": _pi_read, "vibe": _vibe_read, "claude": _claude_read,
           "copilot": _copilot_read}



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
