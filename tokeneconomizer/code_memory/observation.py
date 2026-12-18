"""Recover only complete, byte-preserving file reads from session transcripts."""
import json
import os
import re
from collections import Counter
from pathlib import Path

from .capture import (hints, input_texts, load as load_captures, presented_text, proven_body,
                      proven_window, read_shape, refusals as load_refusals, result_fingerprint,
                      vibe_window)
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


def reads(events, root, host="claude", captures=None, scope=None, recovery=None):
    """Every read of the session that can be evidence, in read order, as `(position, read)`
    pairs: `position` is the index in `events` of the event that returned the result, so a
    caller can place the reads against the session's user messages (the `trace` package's
    `*_prompts` report the same index). `read` is `{"path": <root-relative>,
    "record": <observation>}`, plus `"origin"` -- the root it was proved against -- when that
    is not the session's own (see `provenance.Scope`).

    `scope` names the roots the caller attests this session's reads may come from; the default
    is `root` alone, so a read of another checkout, of another repository or of an external path
    proves nothing, exactly as before scopes existed.

    The recovery lane of `_recovered` always runs: it adds the observations of the code the
    conversation presented through tools no host reader has a shape for. It was a switch while a
    representation that could not name a declaration refused those observations; there is one
    representation now, so there is nothing to switch (#192).

    `captures` is the session's capture directory, where the hook kept what it proved at the
    instant each result was returned (`capture.record`): the lane reads those records and never the
    files they were taken from, so a result no capture answered for recovers nothing, by name.

    `recovery` is an optional dict the additive lane reports itself into -- the observations it
    recovered, how many of them one window covered alone and how many the windows of one version
    covered between them, and the tool results it refused by name -- for a caller that surfaces
    diagnostics. It is left untouched when the lane does not run, and when it runs and no lane
    attempted anything, so "nothing was presented" stays distinguishable from "presented and
    refused".

    A read the lane assembled from several results also names them under `positions`, the tool
    results whose windows it stands for: what the agent wrote between those results is about this
    one read, and the digest attaches it there (`digest.session_unit`).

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
    try:
        recovered, record = _recovered(events, host, scope,
                                      {position for position, _read in found}, captures)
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

    A result that says it covered the whole file keeps the observed-version identity `file_proof`
    builds -- the path and hash of the bytes it returned -- which is never a contract. One that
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
        path = scope.localise(path)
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
            # A whole-file read is Code Memory's strongest claim, so it also needs the model to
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

    A read that covered the file and one that returned a window alike keep the observed-version
    identity -- the path and hash of the bytes the capture proved -- which is never a contract:
    the six-field contract proof of the declaration is built later, at admission, never here, and
    no file proof is ever a fallback.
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
#
# The code a tool showed is evidence only through the capture taken at the instant the result was
# returned (#190): the hook located that text in a hinted file as the file stood THEN, and kept the
# window and the declarations it crossed, with the proof of each over its own tokens. So the lane
# reads the session's captures, never the disk: it checks that the transcript's result is the one
# the capture fingerprinted, that the capture's root is one the caller attests, and it assembles
# the declarations the stored windows of ONE version covered between them. A session whose results
# were recorded before this lane existed has no captures, and recovers nothing by name
# (`capture-missing`): the fold never goes looking for the text in a file that may have moved.


def _recovered(events, host, scope, claimed, captures):
    """The observations the recovery lane adds for this host, and its own record of what it
    refused: `([], None)` when no lane for this host attempted anything.

    A host's own reader answers for the tool results it recognises, `claimed` being the positions
    of the reads it produced and `read_shape` the shape it answers for even when its answer is
    "no": this lane reads neither again, so a session the reference path already decides on yields
    exactly the observations it yielded before. Everything else is a candidate, and the tool's
    NAME decides nothing -- a shell, another agent's viewer and any result of a shape no reader
    handles are one case. What decides is the capture the hook took when that result was returned:
    a candidate is an observation only when its text is the one captured, the capture's root is
    attested, and the stored windows cover one whole declaration.

    The record is `{"observations": n, "whole": w, "assembled": a, "fragments": f, "refused":
    {reason: count}}`: how many observations the lane added, how many of them one window covered
    alone, how many the windows of one version covered between them, how many windows were weighed
    as pieces at all, and one named reason per refusal. The two kinds are counted apart so neither
    can hide behind the other. `unattested-output` (the host did not settle the call as a success,
    or its text is not the file's bytes -- a replacement character means the rendering was lossy)
    and `truncated-output` (the tool says it cut the output or timed out) are the transcript's own
    facts, so they are named without a capture; `no-path-hint` is the capture's own, a result with
    no path-like token to look at. `capture-missing` (the session was recorded before this lane,
    or the hook skipped the result), `capture-fingerprint-mismatch` (the transcript's text is not
    the one captured) and `capture-root-unattested` (the capture was taken in a checkout the
    caller does not attest) are the three ways a capture proves nothing here. The rest are the
    capture's own, reported as the hook recorded them: `unsupported-language`, `unreadable-file`,
    `unparsed-file`, `no-declaration`, `outside-declaration`, `text-not-in-file`,
    `ambiguous-declaration`, `unattested-path`; and the assembly adds `cross-root` (one path whose
    windows land in two attested checkouts) and `uncovered-line` (a declaration one line of which
    no stored window of its version covered). `partial-declaration` is nobody's reason here: it is
    the question the windows answer.

    Its limits, so that nothing here over-claims. The lane reads the session being folded and the
    captures the hook left for it: it cannot re-read an earlier session's code, because the
    captures are discarded once a fold succeeds -- a declaration learned earlier is evidence
    through the digest unit it became, never through this lane. And because a recovery is a
    partial unit, its proof is a symbol: no language, no parse, no declaration or no capture means
    no observation, never a fallback to the file.
    """
    if host != "vibe":
        return [], None
    try:
        captured = load_captures(captures) if captures else {}
        missed = load_refusals(captures) if captures else {}
        return _vibe_recovered(events, scope, claimed, captured, missed)
    except (OSError, UnicodeError, ValueError, TypeError, KeyError, IndexError, AttributeError):
        return [], None


def _vibe_recovered(events, scope, claimed, captured, missed):
    """One Vibe session's unclaimed tool effects, as the observations their read-time captures
    prove.

    The effect is the session's own record of what the tool returned, which is why a rendering a
    hook appended to is never the text read here. `status` and the tool message's `outcome` are
    the host's attestation: a call it did not settle as a success is no evidence, however much
    code its output shows, and neither is one the tool says it cut.

    What the lane then reads is the capture, by the call's id: its stored result fingerprint must
    be the transcript's text, its root must be one the caller attests, and its window must still
    be the lines the text carries (`proven_window`). A result with no capture is named, not looked
    for -- `missed` is the reason the hook recorded, when it recorded one.
    """
    found, refused, attempted, windows = [], Counter(), 0, []
    for position, event in enumerate(events):
        if position in claimed:
            continue
        message = event.get("message") if isinstance(event, dict) else None
        if not isinstance(message, dict) or message.get("role") != "tool":
            continue
        effect = event.get("effect")
        data = effect.get("structured") if isinstance(effect, dict) else None
        if read_shape(data):
            continue    # the host's read reader answers for this one, whatever it answered
        text = presented_text(data)
        if text is None:
            continue    # the result presented no text: there is nothing to capture or to read
        attempted += 1
        if (effect.get("status") != "completed" or message.get("outcome") != "success"
                or "\ufffd" in text):
            refused["unattested-output"] += 1
            continue
        if data.get("was_truncated") is True or data.get("timed_out") is True:
            refused["truncated-output"] += 1
            continue
        if not hints(text, *input_texts(effect.get("input"))):
            refused["no-path-hint"] += 1
            continue
        call_id = effect.get("tool_call_id")
        entry = captured.get(call_id) if isinstance(call_id, str) else None
        if entry is None:
            refused[missed.get(call_id) or "capture-missing"] += 1
            continue
        if not isinstance(entry.get("result"), str) or result_fingerprint(text) != entry["result"]:
            refused["capture-fingerprint-mismatch"] += 1
            continue
        origin = entry.get("origin") or scope.primary
        if origin is None or not scope.holds(origin):
            refused["capture-root-unattested"] += 1
            continue
        every = proven_window(entry, text)
        if every is None:
            refused["capture-fingerprint-mismatch"] += 1
            continue
        windows.append((position, origin, entry, every))
    reads, whole, assembled, fragments, reasons = _windowed(scope, windows)
    refused.update(reasons)
    found += reads
    if not attempted:
        return [], None
    return found, {"observations": len(found), "whole": whole, "assembled": assembled,
                   "fragments": fragments, "refused": dict(refused)}


def _windowed(scope, windows):
    """The observations the stored windows of one session assemble, and the named reasons they
    were refused: `([(position, read)], whole, assembled, fragments, reasons)`.

    `windows` are `(position, origin, entry, every)` in read order, `entry` the capture and `every`
    the lines the transcript's text carries. They are gathered per path, root and VERSION, because
    a proof names one version of one file: a declaration's stored range is covered -- or not -- by
    the windows of that same version alone, and another version, root or session never
    contributes. Coverage is arithmetic over the stored ranges and those lines; nothing here opens
    a file, and no line nobody saw is ever supplied.

    One declaration covered by one window is what a single result showed; covered by several, it is
    the same one observation the conversation saw in pieces, and its `observed.reads` lists the
    ranges that contributed, in file order. Its content is the declaration's own source as those
    results returned it, so the digest charges and shows it once. A declaration one of whose lines
    no window covered is `uncovered-line`, and a path whose windows land in two attested checkouts
    assembles nothing (`cross-root`): a proof is relative to the root it was read in, and the
    session cannot say which checkout the agent looked at.
    """
    found, refused = [], Counter()
    whole = assembled = fragments = 0
    groups = {}
    for position, origin, entry, every in windows:
        groups.setdefault((origin, entry["path"], entry["version"]), []).append(
            (position, entry, every))
    roots = {}
    for origin, path, _version in groups:
        roots.setdefault(path, set()).add(origin)
    mixed = {path for path, seen in roots.items() if len(seen) > 1}
    if mixed:
        refused["cross-root"] = len(mixed)
    for key in groups:
        if key[1] in mixed:
            continue
        members = groups[key]
        # A window that lists a declaration it does not cover by itself is a piece the assembly
        # had to weigh, however it ends: what the fold reports is what the read-time capture made
        # possible, never a proof it retried.
        for _position, entry, every in members:
            last = entry["offset"] + len(every) - 1
            if any(declaration["offset"] < entry["offset"]
                   or declaration["offset"] + declaration["lines"] - 1 > last
                   for declaration in (entry.get("declarations") or {}).values()):
                fragments += 1
        declared = _declared_ranges(members, refused)
        for name in sorted(declared, key=lambda name: (declared[name][0]["offset"], name)):
            observation, multi = _covered(scope, key, name, declared[name], members, refused)
            if observation is None:
                continue
            found.append(observation)
            if multi:
                assembled += 1
            else:
                whole += 1
    return found, whole, assembled, fragments, refused


def _declared_ranges(members, refused):
    """The declarations these windows state, by name: `{name: (range, proof)}`.

    Two captures of one version are parses of the same bytes, so they can only agree; one that
    states another range or another proof for a name this version already stated designates
    neither, and is refused `ambiguous-declaration` rather than resolved in either's favour.
    """
    declared = {}
    for _position, entry, _every in members:
        for name, where in (entry.get("declarations") or {}).items():
            proof = (entry.get("symbols") or {}).get(name)
            if (not isinstance(where, dict) or not isinstance(proof, dict)
                    or type(where.get("offset")) is not int or type(where.get("lines")) is not int
                    or where["offset"] < 1 or where["lines"] < 1):
                continue
            known = declared.get(name)
            if known is None:
                declared[name] = (where, proof)
            elif known != (where, proof):
                declared.pop(name)
                refused["ambiguous-declaration"] += 1
    return declared


def _covered(scope, key, name, declared, members, refused):
    """One declaration, as the observation its windows prove -- and whether it took several of
    them: `((position, read) | None, multi)`.

    The declaration's stored range is what must be covered: every line of it, by a window of this
    version, in the lines the transcript carries. A missing line is `uncovered-line` and nothing
    else -- the disk is not asked for it, and no other version's window counts.
    """
    where, proof = declared
    first, last = where["offset"], where["offset"] + where["lines"] - 1
    origin, path, version = key
    covered, keeping = {}, []
    for _position, entry, every in members:
        window_first, window_last = entry["offset"], entry["offset"] + len(every) - 1
        if window_last < first or window_first > last:
            continue
        keeping.append((_position, entry, every))
        for number in range(max(window_first, first), min(window_last, last) + 1):
            covered.setdefault(number, every[number - window_first])
    if set(covered) != set(range(first, last + 1)):
        refused["uncovered-line"] += 1
        return None, False
    content = "\n".join(covered[number] for number in range(first, last + 1))
    ranges = sorted({(max(first, entry["offset"]),
                      min(last, entry["offset"] + len(every) - 1))
                     for _position, entry, every in keeping})
    positions = sorted({position for position, _entry, _every in keeping})
    excerpt = "\n".join(keeping[0][2])[:2000]
    read = _read(scope, origin, path, {
        "partial": True, "version": version, "excerpt": excerpt, "content": content,
        "symbols": {name: proof},
        "observed": {"reads": [{"offset": first_line, "lines": last_line - first_line + 1}
                               for first_line, last_line in ranges],
                     "total_lines": keeping[0][1]["total_lines"]}})
    if len(positions) > 1:
        read["positions"] = positions
    alone = any(entry["offset"] <= first and last <= entry["offset"] + len(every) - 1
                for _position, entry, every in keeping)
    return (positions[0], read), not alone
