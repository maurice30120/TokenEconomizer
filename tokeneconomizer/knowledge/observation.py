"""Recover only complete, byte-preserving file reads from session transcripts."""
import json
import os
import re
from pathlib import Path

from .capture import load as load_captures, observed_body, result_fingerprint
from .proof import file_proof


def _visible_complete(raw, visible, total):
    if raw == visible:
        return True
    if not isinstance(visible, str):
        return False
    variants = [raw.splitlines(), raw.split("\n")]
    return any(lines and len(lines) == total and visible.splitlines() == [f"{i:6d}→{line}"
                                                   for i, line in enumerate(lines, 1)]
               for lines in variants)


def _complete(path, proof, text, content):
    """One complete observation: the proof the read yielded, the excerpt the per-session view
    shows, and the content the budget counts and the proposer reads."""
    return {"path": path, "record": {"proof": proof, "excerpt": text[:2000],
                                     "content": content}}


def records(transcript, host="claude"):
    """A transcript's events in file order, read as its host requires: Pi and Copilot strictly
    (a corrupted recording attests nothing), Claude leniently (its own readers skip what does
    not parse). Vibe's native store is a directory of checkpoint chunks, so it is converted to
    Claude's shape in memory; a path that is already that converted trace is read line by line.
    Empty when the file cannot be read."""
    if host == "vibe":
        return _vibe_records(transcript)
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


def reads(events, root, host="claude", captures=None):
    """Every read of the session that can be evidence, in read order, as `(position, read)`
    pairs: `position` is the index in `events` of the event that returned the result, so a
    caller can place the reads against the session's user messages (the `trace` package's
    `*_prompts` report the same index). `read` is `{"path": <workspace-relative>,
    "record": <observation>}`.

    Nothing is capped here: the digest needs every read in order and applies its own
    per-session budget.
    """
    try:
        return _host_reads(events, root, host, captures)
    except (OSError, UnicodeError, ValueError, TypeError, AttributeError):
        # A recording that cannot be read end to end yields no evidence at all.
        return []


def _host_reads(events, root, host, captures):
    if host == "pi":
        return _pi_reads(events, root, captures)
    if host == "copilot":
        return _copilot_reads(events, root)
    if host == "vibe":
        return _vibe_reads(events, root)
    return _claude_reads(events, root) if host == "claude" else []


# Vibe's own read tool, by the qualified name its projection records and by the bare one a
# legacy `messages.jsonl` keeps. Its result is one JSON object the engine builds: the text it
# returned, its size, and whether the read covered the file.
VIBE_READ_TOOLS = ("file_system.read_file", "read_file")


def _vibe_records(transcript):
    """Vibe's session as Claude-shaped events, converted in memory (see `records`)."""
    try:
        if os.path.isdir(transcript):
            from ..trace.vibe import converted_entries
            return converted_entries(transcript)
        with open(transcript, encoding="utf-8", errors="replace") as stream:
            return [event for event in (json.loads(line) for line in stream if line.strip())
                    if isinstance(event, dict)]
    except (OSError, UnicodeError, ValueError, TypeError, KeyError, AttributeError):
        return []


def _vibe_reads(events, root):
    """Every read of the session that can be evidence: a result Vibe's own `read_file` built,
    whose text it reports as the whole file, proved against the bytes it returned.

    Vibe keeps no capture of a read, so a call that named an offset or a limit is no evidence
    here, and the result must agree with itself -- the whole file, untruncated, with the line and
    byte counts of the text it holds -- before the proof is built from that text. A result that
    carries more than one block is one a hook appended its own text to (Vibe puts the plugin's
    post-tool context in the tool's own message), so it is no longer the engine's own report and
    proves nothing: what a hook wrote can never become the code a Knowledge stands on.
    """
    calls, found = {}, []
    for position, event in enumerate(events):
        blocks = (event.get("message") or {}).get("content") or []
        if not isinstance(blocks, list):
            continue
        for block in blocks:
            if not isinstance(block, dict):
                continue
            if (event.get("type") == "assistant" and block.get("type") == "tool_use"
                    and block.get("name") in VIBE_READ_TOOLS):
                calls[block.get("id")] = block.get("input") or {}
                continue
            if (event.get("type") != "user" or block.get("type") != "tool_result"
                    or block.get("is_error")):
                continue
            args = calls.pop(block.get("tool_use_id"), None)
            if len(blocks) != 1:
                continue
            read = _vibe_read(root, args, block.get("content"))
            if read:
                found.append((position, read))
    return found


def _vibe_read(root, args, text):
    """One complete read Vibe's result describes, or None."""
    if (not isinstance(args, dict) or not isinstance(args.get("path"), str)
            or not isinstance(text, str) or "offset" in args or "limit" in args):
        return None
    try:
        result = json.loads(text)
    except ValueError:
        return None
    content = result.get("content") if isinstance(result, dict) else None
    offset = result.get("offset") if isinstance(result, dict) else None
    if (not isinstance(content, str) or "\ufffd" in content
            or result.get("was_truncated") is not False or result.get("next_offset") is not None
            or (offset is not None and (type(offset) is not int or offset != 0))
            or not isinstance(result.get("path"), str)):
        return None
    lines, total = result.get("lines_read"), result.get("total_lines")
    returned, size = result.get("returned_bytes"), result.get("file_size_bytes")
    observed = content.encode("utf-8")
    if (type(lines) is not int or type(total) is not int or lines != total
            or type(returned) is not int or returned != len(observed)
            or type(size) is not int or size != returned):
        return None
    try:
        if os.path.realpath(result["path"]) != os.path.realpath(args["path"]):
            return None
    except (OSError, ValueError, TypeError):
        return None
    proof = file_proof(root, args["path"], observed, complete=True)
    return _complete(proof["path"], proof, content, content) if proof else None


def _claude_reads(events, root):
    calls, found = {}, []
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
            if (meta.get("type") != "text" or not isinstance(path, str)
                    or file.get("filePath") != path
                    or args.get("offset") is not None or args.get("limit") is not None
                    or not isinstance(content, str) or "\ufffd" in content
                    or not _visible_complete(content, block.get("content"),
                                             file.get("totalLines"))
                    or file.get("truncatedByTokenCap") or file.get("originalSize")
                    or file.get("startLine") != 1
                    or type(file.get("totalLines")) is not int
                    or file.get("numLines") != file.get("totalLines")
                    or file.get("totalLines") not in
                       (len(content.splitlines()), len(content.split("\n")))):
                continue
            proof = file_proof(root, path, content.encode("utf-8"), complete=True)
            if proof:
                found.append((position, _complete(proof["path"], proof, content, content)))
    return found


def _strict_records(transcript):
    with open(transcript, encoding="utf-8", errors="strict") as stream:
        events = [json.loads(line) for line in stream if line.strip()]
    if not all(isinstance(event, dict) for event in events):
        raise ValueError("invalid session record")
    return events


def _pi_reads(events, root, captures=None):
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
                partial = _captured_read(root, captured.get(message.get("toolCallId")), text)
                if partial:
                    found.append((position, partial))
                continue
            if (message.get("details") not in (None, {}) or "\ufffd" in text
                    or len(text.encode("utf-8")) >= 50 * 1024
                    or len(text.splitlines()) >= 2000
                    or re.search(r"\[(?:Showing lines |\d+ more lines in file\.|Line \d+ is )", text)):
                continue
            proof = file_proof(root, os.path.join(cwd, args["path"]),
                               text.encode("utf-8"), complete=True)
            if proof:
                found.append((position, _complete(proof["path"], proof, text, text)))
    return found


def _captured_read(root, capture, text):
    """One partial read, proven by the metadata captured when it returned; None if not.

    The capture holds the fingerprints and the proofs computed at read time, over the bytes the
    read returned -- there is no copy to re-read here. What is checked is agreement with the
    transcript: the result text's fingerprint, and the range its body and footer still describe.
    A read that covered the file keeps the file-proof contract; otherwise the proof is over the
    whole declaration the read crossed, never over the file: the model read an excerpt, so
    `content` is that excerpt and no file proof is ever the fallback.
    """
    if not isinstance(capture, dict) or not isinstance(capture.get("path"), str) \
            or not isinstance(text, str):
        return None
    try:
        base = Path(root).resolve()
        relative = str((base / capture["path"]).resolve().relative_to(base))
    except (OSError, RuntimeError, TypeError, ValueError):
        return None
    offset, lines, total = capture.get("offset"), capture.get("lines"), capture.get("total_lines")
    if (type(offset) is not int or type(lines) is not int or type(total) is not int
            or not isinstance(capture.get("version"), str)
            or not isinstance(capture.get("result"), str)
            or not isinstance(capture.get("symbols"), dict)
            or result_fingerprint(text) != capture["result"]):
        return None
    body = observed_body(text, offset, lines, total)
    if body is None:
        return None
    proof = {"path": relative, "sha256": capture["version"]}
    if offset == 1 and offset + lines - 1 == total:
        return _complete(relative, proof, text, body)
    return {"path": relative, "record": {
        "partial": True, "version": capture["version"], "excerpt": text[:2000],
        "content": body, "symbols": capture["symbols"],
        "observed": {"reads": [{"offset": offset, "lines": lines}],
                     "total_lines": total}}}


def _copilot_reads(events, root):
    """Read the verified Copilot 1.0.105 event format, requiring truncation telemetry."""
    calls, found, cwd, supported = {}, [], None, False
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
            if (not supported or not isinstance(cwd, str) or not os.path.isabs(cwd)
                    or not isinstance(args, dict) or not isinstance(args.get("path"), str)
                    or set(args) != {"path"} or data.get("success") is not True
                    or not isinstance(props, dict) or not isinstance(metrics, dict)
                    or not isinstance(result, dict) or props.get("viewType") != "file"
                    or props.get("command") != "view" or props.get("largeOutputAvoided")):
                continue
            text = result.get("content")
            inputs = json.loads(props.get("inputs", "null"))
            options = json.loads(props.get("options", "null"))
            if (not isinstance(text, str) or "\ufffd" in text or not isinstance(inputs, list)
                    or set(inputs) != {"path", "command"}
                    or options != {"truncateBasedOn": "tokenCount", "truncateStyle": "middle"}
                    or len(text.encode("utf-8")) >= 20480
                    or text.startswith("File too large to read at once")
                    or type(metrics.get("resultLength")) is not int
                    or type(metrics.get("resultForLlmLength")) is not int
                    or metrics["resultLength"] != metrics["resultForLlmLength"]
                    or metrics["resultLength"] != len(text.encode("utf-16-le")) // 2):
                continue
            proof = file_proof(root, os.path.join(cwd, args["path"]),
                               text.encode("utf-8"), complete=True)
            if proof:
                found.append((position, _complete(proof["path"], proof, text, text)))
    return found
