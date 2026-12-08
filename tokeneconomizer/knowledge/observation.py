"""Recover only complete, byte-preserving file reads from session transcripts."""
import json
import os
import re
from pathlib import Path

from .capture import load as load_captures, proven_body, vibe_window
from .proof import file_proof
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


def reads(events, root, host="claude", captures=None, scope=None):
    """Every read of the session that can be evidence, in read order, as `(position, read)`
    pairs: `position` is the index in `events` of the event that returned the result, so a
    caller can place the reads against the session's user messages (the `trace` package's
    `*_prompts` report the same index). `read` is `{"path": <root-relative>,
    "record": <observation>}`, plus `"origin"` -- the root it was proved against -- when that
    is not the session's own (see `provenance.Scope`).

    `scope` names the roots the caller attests this session's reads may come from; the default
    is `root` alone, so a read of another checkout, of another repository or of an external path
    proves nothing, exactly as before scopes existed.

    Nothing is capped here: the digest needs every read in order and applies its own
    per-session budget.
    """
    scope = scope if scope is not None else Scope(root)
    try:
        return _host_reads(events, root, host, captures, scope)
    except (OSError, UnicodeError, ValueError, TypeError, AttributeError):
        # A recording that cannot be read end to end yields no evidence at all.
        return []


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
