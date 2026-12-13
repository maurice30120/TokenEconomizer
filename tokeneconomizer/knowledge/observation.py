"""Recover only complete, byte-preserving file reads from session transcripts."""
import json
import os
import re
from collections import Counter
from pathlib import Path

from .capture import MAX_CAPTURE_BYTES, load as load_captures, proven_body, vibe_window
from .proof import file_proof, match_declaration, match_fragments
from .provenance import Scope


def _visible_complete(raw, visible, total):
    if raw == visible:
        return True
    if not isinstance(visible, str):
        return False
    variants = [raw.splitlines(), raw.split("\n")]
    return any(lines and len(lines) == total and visible.splitlines() == [f"{i:6d}→{line}"
                                                   for i, line in enumerate(lines, 1)]
               for lines in variants)


def _read(scope, origin, path, record):
    """One observation of `path`, relative to the root it was proved against: the read names
    that root when it is not the session's own, so a session reading another attested checkout
    keeps which checkout each observation belongs to."""
    found = {"path": path, "record": record}
    if origin != scope.primary:
        found["origin"] = origin
    return found


def _complete(scope, origin, proof, text, content):
    """One complete observation: the proof the read yielded, the excerpt the per-session view
    shows, and the content the budget counts and the proposer reads."""
    return _read(scope, origin, proof["path"],
                 {"proof": proof, "excerpt": text[:2000], "content": content})


def records(transcript, host="claude"):
    """A transcript's events in file order, read as its host requires: Pi and Copilot strictly
    (a corrupted recording attests nothing), Claude leniently (its own readers skip what does
    not parse), Vibe strictly (its unified session verifies its own checksums). Empty when the
    file cannot be read."""
    if host == "vibe":
        try:
            return _vibe_records(transcript)
        except (OSError, UnicodeError, ValueError, KeyError, TypeError, AttributeError):
            return []
    if host in ("pi", "copilot"):
        try:
            return _strict_records(transcript)
        except (OSError, UnicodeError, ValueError):
            return []
    try:
        with open(transcript, encoding="utf-8") as stream:
            events = []
            for line in stream:
                try:
                    event = json.loads(line)
                except (ValueError, TypeError):
                    continue
                if isinstance(event, dict):
                    events.append(event)
            return events
    except (OSError, UnicodeError):
        return []


def reads(events, root, host="claude", captures=None, scope=None, recovery=None, lane=False):
    """Every read of the session that can be evidence, in read order, as `(position, read)`
    pairs: `position` is the index in `events` of the event that returned the result, so a
    caller can place the reads against the session's user messages (the `trace` package's
    `*_prompts` report the same index). `read` is `{"path": <root-relative>,
    "record": <observation>}`, plus `"origin"` -- the root it was proved against -- when that
    is not the session's own (see `provenance.Scope`).

    `scope` names the roots the caller attests this session's reads may come from; the default
    is `root` alone, so a read of another checkout, of another repository or of an external path
    proves nothing, exactly as before scopes existed.

    `lane` lets the recovery lane of `_recovered` add observations of the code the conversation
    presented through tools no host reader has a shape for. It is off by default: the reference
    pipeline is the readers' own, unchanged, and the lane is the collection step of the C
    representation alone (`digest.VARIANTS`, `digest.session_unit`).

    `recovery` is an optional dict the additive lane reports itself into -- the observations it
    recovered, how many of them were one block and how many an assembly of pieces, and the tool
    results it refused by name -- for a caller that surfaces diagnostics. It is left untouched
    when the lane does not run, and when it runs and no lane attempted anything, so "nothing was
    presented" stays distinguishable from "presented and refused".

    A read the lane assembled from several results also names them under `positions`, the tool
    results whose fragments it stands for: what the agent wrote between those results is about
    this one read, and the digest attaches it there (`digest.session_unit`).

    Nothing is capped here: the digest needs every read in order and applies its own
    per-session budget.
    """
    scope = scope if scope is not None else Scope(root)
    try:
        found = _host_reads(events, root, host, captures, scope)
    except (OSError, UnicodeError, ValueError, TypeError, AttributeError):
        # A recording that cannot be read end to end yields no evidence at all.
        return []
    recovered, record = [], None
    if lane:
        try:
            recovered, record = _recovered(events, host, scope,
                                          {position for position, _read in found})
        except (OSError, UnicodeError, ValueError, TypeError, KeyError, IndexError,
                AttributeError):
            recovered, record = [], None
    if record is not None and recovery is not None:
        recovery.update(record)
    return sorted(found + recovered, key=lambda item: item[0])


def _host_reads(events, root, host, captures, scope):
    if host == "pi":
        return _pi_reads(events, root, captures, scope)
    if host == "copilot":
        return _copilot_reads(events, scope, captures)
    if host == "vibe":
        return _vibe_reads(events, scope, captures)
    return _claude_reads(events, scope, captures) if host == "claude" else []


def _vibe_records(path):
    """A unified session's own records: the messages in file order, with each settled tool
    call's effect -- the tool's own structured result -- attached to the tool message that
    returned it. Raises on anything the session recorded unreadably; the caller fails closed."""
    from ..trace import vibe as vibe_trace
    events = vibe_trace.messages(path)
    effects = {effect["tool_call_id"]: effect for effect in vibe_trace.tool_effects(path)
               if isinstance(effect.get("tool_call_id"), str)}
    out = []
    for event in events:
        m = event.get("message") if isinstance(event, dict) else None
        effect = effects.get(m.get("tool_call_id")) if isinstance(m, dict) else None
        if effect is not None:
            event = dict(event)
            event["effect"] = effect
        out.append(event)
    return out


def _vibe_reads(events, scope, captures=None):
    """The reads a Vibe session's own tool effects attest: the read tool's structured result
    names the file it opened and says what it covered. The text of a tool result is never read
    here -- hooks append text to results, and appended text is no evidence.

    A result that says it covered the whole file is a file proof, as it always was. One that
    returned a window is evidence only through the capture taken when the read returned: the
    capture is what proves the window against the file's bytes at that instant, and the fold
    checks the transcript's own counts and text against it.
    """
    found = []
    captured = load_captures(captures) if captures else {}
    for position, event in enumerate(events):
        m = event.get("message") if isinstance(event, dict) else None
        if not isinstance(m, dict) or m.get("role") != "tool" or m.get("outcome") != "success":
            continue
        effect = event.get("effect")
        if not isinstance(effect, dict) or effect.get("status") != "completed":
            continue
        data = effect.get("structured")
        if not isinstance(data, dict):
            continue
        content, path = data.get("content"), data.get("path")
        if (not isinstance(content, str) or not isinstance(path, str) or "\ufffd" in content):
            continue
        origin = scope.origin(path)
        if origin is None:
            continue
        proof = _vibe_file_proof(origin, path, data, content)
        if proof:
            found.append((position, _complete(scope, origin, proof, content, content)))
            continue
        partial = _captured_read(scope, captured.get(effect.get("tool_call_id")), content,
                                 window=vibe_window(data.get("offset"), data.get("lines_read")))
        if partial:
            found.append((position, partial))
    return found


def _vibe_file_proof(origin, path, data, content):
    """The file proof of a read that says it covered the whole file, or None.

    The conditions are the ones this host's complete reads have always been held to: no
    truncation flag, no `next_offset`, a window starting at the file's first line, and counts
    that describe the text exactly.
    """
    lines, total, size = (data.get("lines_read"), data.get("total_lines"),
                          data.get("file_size_bytes"))
    if (data.get("was_truncated") is not False or data.get("next_offset") is not None
            or data.get("offset") != 0 or type(lines) is not int or type(total) is not int
            or lines != total or type(size) is not int
            or size != len(content.encode("utf-8"))):
        return None
    return file_proof(origin, path, content.encode("utf-8"), complete=True)


def _claude_reads(events, scope, captures=None):
    calls, found = {}, []
    captured = load_captures(captures) if captures else {}
    for position, event in enumerate(events):
        blocks = (event.get("message") or {}).get("content") or []
        if not isinstance(blocks, list):
            continue
        for block in blocks:
            if not isinstance(block, dict):
                continue
            if (event.get("type") == "assistant" and block.get("type") == "tool_use"
                    and block.get("name") == "Read"):
                calls[block.get("id")] = block.get("input") or {}
            if (event.get("type") != "user" or len(blocks) != 1
                    or block.get("type") != "tool_result" or block.get("is_error")):
                continue
            args = calls.get(block.get("tool_use_id"))
            meta = event.get("toolUseResult") or {}
            file = meta.get("file") or {} if isinstance(meta, dict) else {}
            if not isinstance(args, dict) or not isinstance(file, dict):
                continue
            content = file.get("content")
            path = args.get("file_path")
            start, lines = file.get("startLine"), file.get("numLines")
            total = file.get("totalLines")
            if (meta.get("type") != "text" or not isinstance(path, str)
                    or file.get("filePath") != path
                    or not isinstance(content, str) or "\ufffd" in content
                    or file.get("truncatedByTokenCap") or file.get("originalSize")
                    or type(start) is not int or type(lines) is not int
                    or start < 1 or lines < 1):
                continue
            origin = scope.origin(path)
            if origin is None:
                continue
            if (args.get("offset") is None and args.get("limit") is None
                    and start == 1
                    and _visible_complete(content, block.get("content"), total)
                    and type(total) is int
                    and lines == total
                    and total in (len(content.splitlines()), len(content.split("\n")))):
                proof = file_proof(origin, path, content.encode("utf-8"), complete=True)
                if proof:
                    found.append((position, _complete(scope, origin, proof, content, content)))
                    continue
            # A whole-file read is Knowledge's strongest claim, so it also needs the model to
            # have been shown all of the file. The capture is taken from `tool_response.file`,
            # which the hook sees; the rendering is a transcript-side fact the hook never
            # observes, so no capture can attest what the model saw. A result returned whole but
            # rendered truncated therefore yields nothing, rather than upgrading to a file proof.
            if (type(total) is int and start == 1 and lines == total
                    and not _visible_complete(content, block.get("content"), total)):
                continue
            # A read of a window is evidence only through the capture taken when it returned:
            # `startLine`/`numLines` state the range, and the capture must hold that same range
            # over that same text. The rendered gutter text is never the record -- only the
            # whole-file guard above reads it, to ask whether the model was shown all of it.
            partial = _captured_read(scope, captured.get(block.get("tool_use_id")), content,
                                     window=(start, lines))
            if partial:
                found.append((position, partial))
    return found


def _strict_records(transcript):
    with open(transcript, encoding="utf-8", errors="strict") as stream:
        events = [json.loads(line) for line in stream if line.strip()]
    if not all(isinstance(event, dict) for event in events):
        raise ValueError("invalid session record")
    return events


def _pi_reads(events, root, captures=None, scope=None):
    from ..trace.pi import pi_active_branch, pi_positions
    header = events[0] if events and events[0].get("type") == "session" else {}
    cwd = header.get("cwd") if isinstance(header.get("cwd"), str) else None
    if not isinstance(cwd, str) or not os.path.isabs(cwd):
        return []
    branch = pi_active_branch(events)
    if not branch or branch[0].get("parentId") is not None:
        return []
    positions = pi_positions(events)
    calls, found = {}, []
    scope = scope if scope is not None else Scope(root)
    captured = load_captures(captures) if captures else {}
    for event in branch:
        if event.get("type") != "message":
            continue
        message = event.get("message") or {}
        if not isinstance(message, dict):
            continue
        if message.get("role") == "assistant":
            for block in message.get("content") or []:
                if isinstance(block, dict) and block.get("type") == "toolCall" and block.get("name") == "read":
                    calls[block.get("id")] = block.get("arguments")
        elif message.get("role") == "toolResult":
            args = calls.pop(message.get("toolCallId"), None)
            blocks = message.get("content")
            if (message.get("toolName") != "read" or message.get("isError") is not False
                    or not isinstance(args, dict) or not isinstance(args.get("path"), str)
                    or not isinstance(blocks, list) or len(blocks) != 1
                    or not isinstance(blocks[0], dict) or blocks[0].get("type") != "text"):
                continue
            text = blocks[0].get("text")
            if not isinstance(text, str):
                continue
            position = positions.get(event.get("id"))
            if position is None:
                continue
            if "offset" in args or "limit" in args:
                partial = _captured_read(scope, captured.get(message.get("toolCallId")), text)
                if partial:
                    found.append((position, partial))
                continue
            if (message.get("details") not in (None, {}) or "\ufffd" in text
                    or len(text.encode("utf-8")) >= 50 * 1024
                    or len(text.splitlines()) >= 2000
                    or re.search(r"\[(?:Showing lines |\d+ more lines in file\.|Line \d+ is )", text)):
                continue
            target = os.path.join(cwd, args["path"])
            origin = scope.origin(target)
            proof = origin and file_proof(origin, target, text.encode("utf-8"), complete=True)
            if proof:
                found.append((position, _complete(scope, origin, proof, text, text)))
    return found


def _captured_read(scope, capture, text, window=None):
    """One partial read, proven by the metadata captured when it returned; None if not.

    The capture holds the fingerprints and the proofs computed at read time, over the bytes the
    read returned -- there is no copy to re-read here. What is checked is agreement with the
    transcript, and `capture.proven_body` is the one place that decides it, for Pi and Vibe
    alike: the result text's fingerprint, and the range the transcript states. `window` is how a
    host whose result carries no footer states that range, in the file's 1-based numbering
    (Vibe's zero-based offset converted); Pi states it in the text itself and passes none.

    A read that covered the file keeps the file-proof contract; otherwise the proof is over the
    whole declaration the read crossed, never over the file: the model read an excerpt, so
    `content` is that excerpt and no file proof is ever the fallback.
    """
    body = proven_body(capture, text, window)
    if body is None:
        return None
    # The capture was taken in one root, at read time: that root is the one it proves, and the
    # fold must be given it, or the read stays unproven rather than being re-attributed.
    origin = capture.get("origin") or scope.primary
    if origin is None or not scope.holds(origin):
        return None
    try:
        base = Path(origin).resolve()
        relative = str((base / capture["path"]).resolve().relative_to(base))
    except (OSError, RuntimeError, TypeError, ValueError):
        return None
    offset, lines, total = capture["offset"], capture["lines"], capture["total_lines"]
    proof = {"path": relative, "sha256": capture["version"]}
    if offset == 1 and offset + lines - 1 == total:
        return _complete(scope, origin, proof, text, body)
    return _read(scope, origin, relative, {
        "partial": True, "version": capture["version"], "excerpt": text[:2000],
        "content": body, "symbols": capture["symbols"],
        "observed": {"reads": [{"offset": offset, "lines": lines}],
                     "total_lines": total}})


def _copilot_reads(events, scope, captures=None):
    """Read the verified Copilot 1.0.105 event format, requiring truncation telemetry.

    A `view` carries no line counts at all, so a whole-file read is still recognised by its
    telemetry; a window is evidence only through the capture taken when it returned, with its
    range recomputed from the returned text and anchored at `view_range[0]`.
    """
    calls, found, cwd, supported = {}, [], None, False
    captured = load_captures(captures) if captures else {}
    for position, event in enumerate(events):
        data = event.get("data") or {}
        if not isinstance(data, dict):
            continue
        kind = event.get("type")
        if kind == "session.start":
            supported = data.get("copilotVersion") == "1.0.105"
            cwd = (data.get("context") or {}).get("cwd")
        elif kind == "tool.execution_start" and data.get("toolName") == "view":
            calls[data.get("toolCallId")] = data.get("arguments")
        elif kind == "tool.execution_complete":
            args = calls.pop(data.get("toolCallId"), None)
            telemetry = data.get("toolTelemetry") or {}
            props = telemetry.get("properties") or {}
            metrics = telemetry.get("metrics") or {}
            result = data.get("result") or {}
            if (not supported or not isinstance(args, dict) or not isinstance(args.get("path"), str)
                    or data.get("success") is not True
                    or not isinstance(props, dict) or not isinstance(metrics, dict)
                    or not isinstance(result, dict)):
                continue
            text = result.get("content")
            inputs = json.loads(props.get("inputs", "null"))
            options = json.loads(props.get("options", "null"))
            if not isinstance(text, str) or "\ufffd" in text:
                continue
            if (isinstance(cwd, str) and os.path.isabs(cwd) and set(args) == {"path"}
                    and props.get("viewType") == "file" and props.get("command") == "view"
                    and not props.get("largeOutputAvoided")
                    and isinstance(inputs, list) and set(inputs) == {"path", "command"}
                    and options == {"truncateBasedOn": "tokenCount", "truncateStyle": "middle"}
                    and len(text.encode("utf-8")) < 20480
                    and not text.startswith("File too large to read at once")
                    and type(metrics.get("resultLength")) is int
                    and type(metrics.get("resultForLlmLength")) is int
                    and metrics["resultLength"] == metrics["resultForLlmLength"]
                    and metrics["resultLength"] == len(text.encode("utf-16-le")) // 2):
                target = os.path.join(cwd, args["path"])
                origin = scope.origin(target)
                proof = origin and file_proof(origin, target, text.encode("utf-8"),
                                              complete=True)
                if proof:
                    found.append((position, _complete(scope, origin, proof, text, text)))
                    continue
            partial = _captured_read(scope, captured.get(data.get("toolCallId")), text,
                                     window=_copilot_window_of(args, text))
            if partial:
                found.append((position, partial))
    return found


def _copilot_window_of(args, text):
    """The range a `view` log entry states: its text, from the line it was anchored on.

    The result counts no lines, so the count is the text's own -- the same derivation the
    capture made over the file's bytes, which is what lets the two be compared at all.
    """
    window = args.get("view_range")
    if window is None:
        return 1, len(text.split("\n"))
    if (not isinstance(window, list) or len(window) != 2
            or any(type(number) is not int for number in window) or window[0] < 1):
        return None
    return window[0], len(text.split("\n"))


# ---- the recovery lane: the code the conversation presented, whatever the tool was ----------

# A path-like token in a call's text. It is a search hint and never a proof, and nothing here
# parses a shell command: the scanner sees characters, so a quoted argument, a redirect and an
# operator are just more text.
_HINT = re.compile(r"[A-Za-z0-9_@+.\-/]+")
HINTS = 32          # hints one tool result may name; the lane opens at most this many files
_HINT_CHARS = 256   # longer than any path a repository holds


def _hints(*texts):
    """The path-like tokens these texts carry, deduplicated and bounded, in the order they
    appear.

    A token must look like a path -- a separator or an extension -- to cost a filesystem
    lookup, and the declaration's own text is what decides once a file is opened, so a token
    that names nothing costs one failed lookup and proves nothing.
    """
    out = []
    for text in texts:
        if not isinstance(text, str):
            continue
        for token in _HINT.findall(text):
            token = token.rstrip(".")
            if (not 3 <= len(token) <= _HINT_CHARS or token.endswith("/")
                    or ("/" not in token and "." not in token)):
                continue
            if token not in out:
                out.append(token)
            if len(out) >= HINTS:
                return out
    return out


def _input_texts(value, depth=0):
    """Every string one call's input carries, bounded: the arguments a tool was given, whatever
    shape they have. They are search hints like the output's, and they prove nothing."""
    if depth > 4:
        return []
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [text for key in list(value)[:32] for text in _input_texts(value[key], depth + 1)]
    if isinstance(value, (list, tuple)):
        return [text for item in list(value)[:32] for text in _input_texts(item, depth + 1)]
    return []


def _presented(data):
    """The text a tool result put in front of the model, or None when it presented none.

    Vibe's own results carry code under `content` (a file tool) or under `stdout` (a shell).
    Which tool it was is never asked: a result of another shape, or one that shows no code at
    all, is simply nothing to match against.
    """
    if not isinstance(data, dict):
        return None
    for key in ("content", "stdout"):
        value = data.get(key)
        if isinstance(value, str) and value.strip():
            return value
    return None


def _read_result(data):
    """Whether the host's own read reader answers for this result: it names a file and returns
    its text.

    Those results are the reader's, however it answered. A window it refused stays refused --
    only a capture taken when the read returned proves a window against the file's bytes at that
    instant -- so the lane reads none of them again, and a session the reference path already
    decides on yields exactly the observations it yielded before. Vibe's reader recognises a read
    by this shape and never by the tool's name, so the lane loses no tool independence by staying
    out of it: what the lane adds are the shapes no reader handles at all.
    """
    return (isinstance(data, dict) and isinstance(data.get("content"), str)
            and isinstance(data.get("path"), str))


def _candidates_of(scope, hint):
    """The paths one hint may name: itself when it is absolute, otherwise that relative path
    under each root the caller attests."""
    if os.path.isabs(hint):
        return [hint]
    return [os.path.join(root, hint) for root in scope.roots]


def _declared(scope, text, hints):
    """The declarations of an attested root whose source is exactly this text, as
    `(origin, path, declaration)` triples, with the named reasons the hinted files answered with
    none, and `(origin, path)` for each file that could carry the text as a FRAGMENT of one of
    its declarations.

    The hints locate candidates and nothing else: a file the hints do not name is never opened,
    so the lane cannot grow a search of its own, and a text that no hinted file declares whole is
    no observation at all -- unless it is a piece of a declaration, which is not a refusal but a
    question only several results together can answer (see `_assembled`). A hint that names no
    file at all is no refusal either -- printed code is full of dotted tokens that look like paths,
    and counting them would bury the reasons a maintainer reads.
    """
    matches, reasons, seen, pieces = [], Counter(), set(), []
    for hint in hints:
        for target in _candidates_of(scope, hint):
            real = os.path.realpath(target)
            if real in seen:
                continue
            seen.add(real)
            origin = scope.origin(real)
            if origin is None:
                # Another repository, a path outside every attested root, a nested checkout: the
                # caller never attested it, so its code is no evidence of this one.
                reasons["unattested-path"] += 1
                continue
            try:
                size = os.path.getsize(real)
            except OSError:
                continue    # the hint names no file: code is full of tokens that look like paths
            if size > MAX_CAPTURE_BYTES:
                reasons["unreadable-file"] += 1
                continue
            try:
                data = Path(real).read_bytes()
            except OSError:
                reasons["unreadable-file"] += 1
                continue
            path = os.path.relpath(real, origin)
            declaration, reason = match_declaration(origin, path, text, data)
            if reason is None:
                matches.append((origin, path, declaration))
            elif reason == "partial-declaration":
                pieces.append((origin, path))
            else:
                reasons[reason] += 1
    return matches, reasons, pieces


def _recovered_read(scope, text, origin, path, declaration, positions=None):
    """One recovered observation: the declaration the result presented, in the partial shape a
    captured window already has -- so it is retained, charged and cited like any other partial
    unit, and it proves only the symbol it names, never the file.

    Its `content` is the declaration's own source, the lines its window states, without the
    blank lines a printer put around them: the digest merges partial units by line number, so
    the text it keeps must be the lines it says it kept.

    A declaration several results assembled states every fragment's range in `observed` and
    names `positions`, the tool results those fragments came from: what the agent wrote between
    those results is about the one read they became, so the digest attaches it there
    (`digest.session_unit`). The read itself stands at the first of them, so the ref it takes
    follows the read order and not the moment its last piece happened to arrive.
    """
    found = _read(scope, origin, path, {
        "partial": True, "version": declaration["version"], "excerpt": text[:2000],
        "content": declaration["content"], "symbols": declaration["symbols"],
        "observed": declaration["observed"]})
    if positions:
        found["positions"] = list(positions)
    return found


def _assembled(scope, candidates):
    """The observations this session's complementary fragments assemble, and the named reasons
    they were refused: `([(position, read)], reasons)`.

    `candidates` are `(position, text, [(origin, path)])` in read order: the presented texts no
    hinted file declares whole, and the files that could carry each as a piece. The pieces are
    gathered per path and per root, so the fragments of one assembly are those of ONE file in ONE
    checkout: `proof.match_fragments` locates each piece in the file's current version, keeps it
    only when every place it occurs lies inside one and the same declaration, and reports
    `uncovered-line` for a declaration one of their lines does not cover. Nothing here fills a
    gap, and a lone fragment assembles nothing.

    Two boundaries the caller cannot see from inside one file. A path whose pieces land in two
    attested roots is `cross-root` and assembles nothing -- a proof is relative to the root it
    was read in, and the session cannot say which checkout the agent looked at -- and a fragment
    that contributes to two assemblies of this session designates neither, so both are refused
    `ambiguous-declaration`, exactly as two files declaring the same text whole designate
    neither. The comments the agent wrote between the results it read are the digest's to attach
    (`digest.session_unit`): nothing here is ever evidence of coverage.
    """
    groups, order = {}, []
    for position, text, files in candidates:
        for origin, path in files:
            key = (origin, path)
            if key not in groups:
                groups[key] = []
                order.append(key)
            groups[key].append((position, text))
    origins = {}
    for origin, path in order:
        origins.setdefault(path, set()).add(origin)
    mixed = {path for path, roots in origins.items() if len(roots) > 1}
    refused = Counter()
    if mixed:
        refused["cross-root"] = len(mixed)
    assemblies = []
    for key in order:
        if key[1] in mixed:
            continue
        found, reasons = match_fragments(key[0], key[1],
                                         [text for _position, text in groups[key]])
        refused.update(reasons)
        assemblies += [(key, declaration, used) for declaration, used in found]
    holders = {}
    for number, (key, _declaration, used) in enumerate(assemblies):
        for index in used:
            holders.setdefault(groups[key][index][1], set()).add(number)
    shared = {text for text, numbers in holders.items() if len(numbers) > 1}
    if shared:
        refused["ambiguous-declaration"] += len(shared)
    reads = []
    for key, declaration, used in assemblies:
        texts = [groups[key][index][1] for index in sorted(used)]
        if any(text in shared for text in texts):
            continue
        positions = sorted(groups[key][index][0] for index in used)
        reads.append((positions[0], _recovered_read(scope, "\n".join(texts), *key, declaration,
                                                   positions=positions)))
    return reads, refused


def _recovered(events, host, scope, claimed):
    """The observations the recovery lane adds for this host, and its own record of what it
    refused: `([], None)` when no lane for this host attempted anything.

    A host's own reader answers for the tool results it recognises, `claimed` being the positions
    of the reads it produced and `_read_result` the shape it answers for even when its answer is
    "no": this lane reads neither again, so a session the reference path already decides on
    yields exactly the observations it yielded before. Everything else is a candidate, and the
    tool's NAME decides nothing -- a shell, another agent's viewer and any result of a shape no
    reader handles are one case. What decides is the text: a candidate is an observation only
    when the code its result presented is, byte for byte, ONE whole declaration of a file of an
    attested root, exactly as that declaration stands there now -- or when the pieces the session
    presented assemble one (`_assembled`).

    The record is `{"observations": n, "whole": w, "assembled": a, "fragments": f, "refused":
    {reason: count}}`: how many observations the lane added, how many of them were a declaration
    read in one block, how many were assembled from pieces, how many pieces it weighed at all,
    and one named reason per refusal. The two kinds are counted apart so neither can hide behind
    the other. The reasons are `unattested-output` (the host did not settle the call as a success,
    or its text is not the file's bytes -- a replacement character means the rendering was
    lossy), `truncated-output` (the tool says it cut the output or timed out, so no declaration
    can be trusted whole), `no-path-hint` (no path-like token to look at), `unattested-path` (a
    hint that names code outside every root the caller attests), `cross-root` (one path whose
    pieces land in two attested checkouts), and the matchers' own -- `unsupported-language`,
    `unreadable-file`, `unparsed-file`, `no-declaration`, `ambiguous-declaration`,
    `fragment-elsewhere` (a piece no line of this version of the file holds) and `uncovered-line`
    (a declaration one line of which no piece covered). `partial-declaration` is nobody's reason
    here: it is the question the pieces answer. A lane that cannot read a recording recovers
    nothing and reports nothing: the host reader's observations remain the session's evidence,
    and this lane is only ever additive to them.

    Its limits, so that nothing here over-claims. The lane reads the session being folded and
    the files the checkout holds NOW: it cannot re-read an earlier session's code, because the
    digest keeps the units a fold retained and the read-time captures are discarded once a fold
    succeeds -- a declaration learned earlier is evidence through the digest unit it became,
    never through this lane. A harness validates at the cycle's own moment: the workspace it
    attests is the `scope` the fold hands in, so a file reset after the attempt matches nothing.
    And because a recovery is a partial unit, its proof is a symbol: no language, no parse or no
    declaration means no observation, never a fallback to the file.
    """
    if host != "vibe":
        return [], None
    try:
        return _vibe_recovered(events, scope, claimed)
    except (OSError, UnicodeError, ValueError, TypeError, KeyError, IndexError, AttributeError):
        return [], None


def _vibe_recovered(events, scope, claimed):
    """One Vibe session's unclaimed tool effects, as the observations the text they presented
    earns.

    The effect is the session's own record of what the tool returned, which is why a rendering a
    hook appended to is never the text read here. `status` and the tool message's `outcome` are
    the host's attestation: a call it did not settle as a success is no evidence, however much
    code its output shows.

    A result whose text is one whole declaration of a file of an attested root is an observation
    on its own. Anything else a hinted file declares none of is a PIECE, kept until the session
    has been read to its end: the pieces are then assembled per file, so a declaration the
    conversation saw across several results -- out of order, overlapping, without its signature
    -- is the same one citable observation as a declaration seen in one block (`_assembled`).
    """
    found, refused, attempted, whole, pieces = [], Counter(), 0, 0, []
    for position, event in enumerate(events):
        if position in claimed:
            continue
        message = event.get("message") if isinstance(event, dict) else None
        if not isinstance(message, dict) or message.get("role") != "tool":
            continue
        effect = event.get("effect")
        data = effect.get("structured") if isinstance(effect, dict) else None
        if _read_result(data):
            continue    # the host's read reader answers for this one, whatever it answered
        text = _presented(data)
        if text is None:
            continue    # the result presented no text: there is nothing to match
        attempted += 1
        if (effect.get("status") != "completed" or message.get("outcome") != "success"
                or "\ufffd" in text):
            refused["unattested-output"] += 1
            continue
        if data.get("was_truncated") is True or data.get("timed_out") is True:
            refused["truncated-output"] += 1
            continue
        hints = _hints(text, *_input_texts(effect.get("input")))
        if not hints:
            refused["no-path-hint"] += 1
            continue
        matches, reasons, files = _declared(scope, text, hints)
        for reason, count in reasons.items():
            refused[reason] += count
        if len(matches) > 1:
            # Two files carry the same declaration: which one the result showed is not knowable.
            refused["ambiguous-declaration"] += 1
        elif matches:
            found.append((position, _recovered_read(scope, text, *matches[0])))
            whole += 1
        elif files:
            pieces.append((position, text, files))
    assembled, assembly_reasons = _assembled(scope, pieces)
    refused.update(assembly_reasons)
    found += assembled
    if not attempted:
        return [], None
    return found, {"observations": len(found), "whole": whole, "assembled": len(assembled),
                   "fragments": len(pieces), "refused": dict(refused)}
