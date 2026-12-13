#!/usr/bin/env python3
"""Offline qualification of a symbols-only Knowledge pipeline: A, B and C of one corpus (#188).

#187 left three representations of one folded session and four measured sessions, and named what
it did not measure: the CPU, memory and storage of preparing a digest, any host but Claude Code,
the admissions a symbolic citation changes, and the guard rails around Knowledge. This replay is
that measurement, and it answers one question only: what does the product lose if B or C becomes
the only path, and what in the code becomes dead once it does.

WHAT IS COMPARED, AND WHY THE SPLIT IS TRUSTWORTHY

`variants.representations` folds A and B ONCE and renders them twice, and folds C again with the
recovery lane on. The three therefore share the window (`digest.SESSIONS`), the per-session budget
(`digest.BUDGET`), the readers, the refs, the retention rule and the digest's selection: what
changes between A and B is presentation, what changes between B and C is collection. This replay
does not re-implement any of it -- it renders the product's own `Digest.view`, resolves the
product's own `Digest.evidence` and admits through the product's own `KnowledgeDistiller._admit`.

Every number here comes from a session this file materialises from the committed fixture
`experiments/tests/fixtures/symbolic-variants-sessions.json`: the repository tree, the transcript
in the host's own format, and -- for the two hosts whose partial reads are only evidence through
a read-time capture -- the capture entry the hook would have written, computed here from the same
bytes with the same functions (`capture.result_fingerprint`, `proof.symbol_proofs_in`). No
transcript, capture or root is read from the workstation, and nothing here is a shortened real
session: what the fixture declares is the whole input.

WHAT IS NOT CLAIMED

Nothing here is a measurement of a model. The proposer is a fixed, hand-written candidate list --
one per citation form -- so the admission figures say what the ENGINE does with a citation, never
what a model would write, how useful the Knowledge would be, or what a real run would save. There
is no paid call, no network and no clock in the counters: the same fixture produces the same
document on any machine. The cost figures (`--cost`) are the machine's, not the code's, and are
printed rather than published.

HOSTS, AND THE ONE LIMIT THAT DECIDES THE COMPARISON

The recovery lane is Vibe's alone (`observation._recovered` answers `[], None` for any other
host), so for Claude Code, Pi and Copilot the C row is B's row and the B-to-C collection gain is
NOT MISSING-BUT-ZERO -- it is not attempted at all. This replay reports it as `None` with its
reason, never as a zero, and the page says so: a symbols-only product without the lane would gain
nothing on three hosts, because what B already keeps for them is what their readers produce.

Usage:
    # the whole comparison, as JSON on stdout
    python3 experiments/scripts/replay_symbolic_variants.py --json

    # the published document and the page's measured section
    python3 experiments/scripts/replay_symbolic_variants.py --publish \
        docs/benchmark/symbolic-variants-188

    # the cost of preparing a digest, on this machine (no digits are published from it)
    python3 experiments/scripts/replay_symbolic_variants.py --cost

    # the inventory's line counts, read off the source by AST
    python3 experiments/scripts/replay_symbolic_variants.py --inventory

`--publish` is the only writer: it gathers every counter in one invocation, so no second run
contributes a byte to the committed files.
"""
import argparse
import ast
import hashlib
import io
import json
import os
import resource
import sys
import tempfile
import time
import tracemalloc
from collections import Counter
from contextlib import redirect_stdout
from types import SimpleNamespace
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
for _path in (REPO, os.path.join(REPO, "experiments")):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from tokeneconomizer.knowledge import capture                     # noqa: E402
from tokeneconomizer.knowledge.capture import result_fingerprint  # noqa: E402
from tokeneconomizer.knowledge.digest import Digest, session_unit   # noqa: E402
from tokeneconomizer.knowledge.distiller import (digest_sections,                  # noqa: E402
                                                 proposal_instructions)
from tokeneconomizer.knowledge.proof import declarations_of, symbol_proofs_in  # noqa: E402
from tokeneconomizer.knowledge.stage import Knowledge, knowledge_tokens  # noqa: E402
from tokeneconomizer.plugin.hosts import Vibe                       # noqa: E402
from tokeneconomizer.plugin.store import Store                      # noqa: E402
import knowledge_variants as variants                              # noqa: E402

FIXTURE = os.path.join(HERE, "..", "tests", "fixtures", "symbolic-variants-sessions.json")
PACKAGE = os.path.join(REPO, "docs", "benchmark", "symbolic-variants-188")
STATES = ("A", "B", "C")
HOSTS = ("claude", "pi", "copilot", "vibe")
LANE_HOSTS = ("vibe",)          # the only host whose fold runs the recovery lane (`_recovered`)
MARK_OPEN = "<!-- symbolic-188:measured -->"
MARK_CLOSE = "<!-- symbolic-188:end -->"


# ---- the fixture: a repository tree, four hosts, and one annotated claim per session ---------

def load_document(path=FIXTURE):
    """The declared fixture: the files a session may read and, per session, the calls it made.

    The fixture holds no transcript. It holds what a transcript is derived FROM -- the tree, the
    host, the ordered calls and, for a shell call, which lines of which file the command printed
    -- so the same text the printer showed is the file's own bytes, sliced here, and the
    annotation (`expect`) says what a correct pipeline must make of it.
    """
    with open(path, encoding="utf-8") as stream:
        document = json.load(stream)
    if document.get("schema") != 1:
        raise SystemExit(f"unsupported fixture schema in {path}")
    return document


def _clamped(text, first=None, last=None):
    """Lines `first..last` of `text`, 1-based and inclusive, clamped to the file; `None` for the
    whole text. The trailing empty line a newline-terminated file has is not a line here, exactly
    as `str.splitlines` and a printer both see it."""
    lines = text.splitlines()
    if first is None:
        return "\n".join(lines)
    first = max(1, int(first))
    last = len(lines) if last is None else min(len(lines), int(last))
    return "\n".join(lines[first - 1:last])


def write_tree(document, workdir):
    """The fixture's repository and the file outside every attested root, as plain files.

    The tree is written once per materialisation, so every host and every representation folds
    the same bytes: a session never sees a tree another session has since changed. A file a
    session WRITES is written too, because a checkout holds what its agent created -- the lane
    matches a printed text against the files that exist now, so a written-then-shown file must be
    there for the case to mean anything.
    """
    root = Path(workdir) / "repo"
    root.mkdir(parents=True)
    for name, text in (document.get("files") or {}).items():
        target = root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    for spec in document.get("sessions") or ():
        for call in spec.get("calls") or ():
            if call.get("kind") != "write":
                continue
            target = root / call["path"]
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(call.get("content") or "", encoding="utf-8")
    outside = Path(workdir) / "outside"
    outside.mkdir()
    for name, text in (document.get("outside") or {}).items():
        target = outside / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    return root, outside


def _text_of(call, root, outside):
    """What one call put in front of the agent, as `(text, shown)`.

    `text` is the exact string a result carried; `shown` is what a printer would have had to
    produce for a whole-file print, used to ask the checkouts' files for their bytes rather than
    trusting a copy in the fixture. A read shows the whole file; a shell call shows the lines it
    printed, in the order the fixture names them; a write shows the text it wrote.
    """
    if call["kind"] == "read":
        return (root / call["path"]).read_text(encoding="utf-8")
    if call["kind"] == "write":
        return call.get("content") or ""
    parts = []
    for spec in call.get("prints") or ():
        path, first, last = (list(spec) + [None, None])[:3]
        target = root / path if not str(path).startswith("../") else outside / str(path)[3:]
        parts.append(_clamped(target.read_text(encoding="utf-8"), first, last))
    return "\n".join(parts)




def _total_lines(content):
    """The line count a window reader states for `content`: the text split on newlines, so a
    newline-terminated file reports one line more than `str.splitlines` says, which is what
    `capture.match_read` and the Pi footer both mean by a total."""
    return len(content.split("\n"))


def _window_of(call, content):
    """The 1-based window a windowed read states, as `(offset, lines)` clamped to the file, or
    `None` for a whole-file read."""
    window = call.get("window")
    if not window:
        return None
    first = max(1, int(window[0]))
    last = min(len(content.splitlines()), first + int(window[1]) - 1)
    return first, max(0, last - first + 1)


def _read_text(call, host, root):
    """The exact result text of one read, as that host's own printer returns it: the file, or the
    window and -- for Pi alone -- the footer it appends while content remains.

    One function, so the capture's fingerprint and the transcript's text cannot disagree: they
    are the same string.
    """
    content = (root / call["path"]).read_text(encoding="utf-8")
    window = _window_of(call, content)
    if window is None:
        return content
    body = _clamped(content, window[0], window[0] + window[1] - 1)
    if host != "pi":
        return body
    last = window[0] + window[1] - 1
    return (f"{body}\n\n[Showing lines {window[0]}-{last} of {_total_lines(content)}. "
            f"Use offset={last + 1} to continue.]")


def _call_text(call, host, root, outside):
    """What one call put in front of the agent, as the string its result carried."""
    if call["kind"] == "read":
        return _read_text(call, host, root)
    if call["kind"] == "write":
        return call.get("content") or ""
    return _printed_text(call, root, outside)


def _printed_text(call, root, outside):
    """The text one shell command printed: the lines the fixture names, in its order, joined.

    A path that starts with `../` names the file outside every attested root, which the lane must
    refuse as `unattested-path` rather than read: the fixture keeps that file out of the tree for
    the same reason.
    """
    parts = []
    for spec in call.get("prints") or ():
        path, first, last = (list(spec) + [None, None])[:3]
        target = (root.parent / str(path)[3:]) if str(path).startswith("../") else root / str(path)
        parts.append(_clamped(target.read_text(encoding="utf-8"), first, last))
    return "\n".join(parts)


# ---- one transcript per host, in the host's own format ---------------------------------------

def _claude_session(spec, root, outside, prompt):
    """A Claude Code transcript: `Read` results carrying `toolUseResult.file`, and the others.

    A complete read is the shape that host's reader proves as a file -- no offset, no limit,
    `startLine` 1, `numLines == totalLines`, the model shown the file's own text -- and every
    other call is a `tool_result` with no `toolUseResult`, which that reader ignores and which no
    other host reader claims either.
    """
    events = [{"type": "user", "message": {"content": [{"type": "text", "text": prompt}]}}]
    for index, call in enumerate(spec["calls"]):
        call_id = f"c{index}"
        text = _call_text(call, "claude", root, outside)
        if call["kind"] == "read":
            target = str((root / call["path"]).resolve())
            lines = len(text.splitlines())
            events.append({"type": "assistant", "message": {"content": [
                {"type": "tool_use", "id": call_id, "name": "Read",
                 "input": {"file_path": target}}]}})
            events.append({"type": "user", "message": {"content": [
                {"type": "tool_result", "tool_use_id": call_id, "content": text}]},
                "toolUseResult": {"type": "text", "file": {
                    "filePath": target, "content": text, "startLine": 1,
                    "numLines": lines, "totalLines": lines}}})
        elif call["kind"] == "shell":
            events.append({"type": "assistant", "message": {"content": [
                {"type": "tool_use", "id": call_id, "name": "Bash",
                 "input": {"command": call["command"]}}]}})
            events.append({"type": "user", "message": {"content": [
                {"type": "tool_result", "tool_use_id": call_id, "content": text}]}})
        else:
            events.append({"type": "assistant", "message": {"content": [
                {"type": "tool_use", "id": call_id, "name": "Write",
                 "input": {"file_path": str(root / call["path"]),
                           "content": call.get("content") or ""}}]}})
            events.append({"type": "user", "message": {"content": [
                {"type": "tool_result", "tool_use_id": call_id,
                 "content": f"File created successfully at: {root / call['path']}"}]}})
    return events


def _pi_session(spec, root, outside, prompt):
    """A Pi session: a header naming the cwd, then the active branch's messages, by id.

    A complete read is a `read` result with no truncation details and no footer; a windowed one
    states its range in the footer Pi appends, and is evidence only through its capture.
    """
    entries = [{"type": "session", "cwd": str(root.resolve())}]
    parent, counter = None, 0

    def entry(message):
        nonlocal parent, counter
        counter += 1
        node = {"id": f"e{counter}", "parentId": parent, "type": "message", "message": message}
        parent = node["id"]
        return node

    entries.append(entry({"role": "user", "content": [{"type": "text", "text": prompt}]}))
    for index, call in enumerate(spec["calls"]):
        call_id = f"c{index}"
        text = _call_text(call, "pi", root, outside)
        if call["kind"] == "read":
            arguments = {"path": call["path"]}
            window = _window_of(call, (root / call["path"]).read_text(encoding="utf-8"))
            if window:
                arguments.update({"offset": window[0], "limit": window[1]})
            entries.append(entry({"role": "assistant", "content": [
                {"type": "toolCall", "id": call_id, "name": "read", "arguments": arguments}]}))
            entries.append(entry({"role": "toolResult", "toolName": "read",
                                  "toolCallId": call_id, "isError": False,
                                  "content": [{"type": "text", "text": text}],
                                  "details": None}))
        elif call["kind"] == "shell":
            entries.append(entry({"role": "assistant", "content": [
                {"type": "toolCall", "id": call_id, "name": "bash",
                 "arguments": {"command": call["command"]}}]}))
            entries.append(entry({"role": "toolResult", "toolName": "bash",
                                  "toolCallId": call_id, "isError": False,
                                  "content": [{"type": "text", "text": text}], "details": None}))
        else:
            entries.append(entry({"role": "assistant", "content": [
                {"type": "toolCall", "id": call_id, "name": "write",
                 "arguments": {"path": call["path"], "content": call.get("content") or ""}}]}))
            entries.append(entry({"role": "toolResult", "toolName": "write",
                                  "toolCallId": call_id, "isError": False,
                                  "content": [{"type": "text", "text": f"wrote {call['path']}"}],
                                  "details": None}))
    return entries


def _copilot_session(spec, root, outside, prompt):
    """A Copilot CLI event log at the version the reader pins: `view` results with telemetry.

    A complete read needs the session to declare 1.0.105, a `view` whose only argument is a path,
    and telemetry whose `resultLength` equals the text's UTF-16 length; the reader refuses a
    session that declares none of it, so the fixture declares the whole shape.
    """
    events = [{"type": "session.start",
               "data": {"copilotVersion": "1.0.105", "context": {"cwd": str(root.resolve())}}},
              {"type": "user.message", "data": {"content": prompt}}]
    for index, call in enumerate(spec["calls"]):
        call_id = f"c{index}"
        text = _call_text(call, "copilot", root, outside)
        if call["kind"] == "read":
            size = len(text.encode("utf-16-le")) // 2
            events.append({"type": "tool.execution_start", "data": {
                "toolName": "view", "toolCallId": call_id,
                "arguments": {"path": call["path"]}}})
            events.append({"type": "tool.execution_complete", "data": {
                "toolCallId": call_id, "success": True, "result": {"content": text},
                "toolTelemetry": {
                    "properties": {"inputs": json.dumps(["path", "command"]),
                                   "options": json.dumps({"truncateBasedOn": "tokenCount",
                                                          "truncateStyle": "middle"}),
                                   "viewType": "file", "command": "view"},
                    "metrics": {"resultLength": size, "resultForLlmLength": size}}}})
        else:
            events.append({"type": "tool.execution_start", "data": {
                "toolName": "bash" if call["kind"] == "shell" else "write",
                "toolCallId": call_id,
                "arguments": {"command": call.get("command", "")}}})
            events.append({"type": "tool.execution_complete", "data": {
                "toolCallId": call_id, "success": True, "result": {"content": text},
                "toolTelemetry": {"properties": {}, "metrics": {}}}})
    return events


def _vibe_result(call, root, outside):
    """The name, the arguments and the structured result of one Vibe call, as the host records
    them: a read names the file and the window it covered, a shell carries `stdout`,
    `was_truncated` and `timed_out`, and a write echoes or reports what it wrote."""
    text = _call_text(call, "vibe", root, outside)
    flags = call.get("flags") or {}
    if flags.get("lossy"):
        text = text.replace("value", "value\ufffd", 1)
    if call["kind"] == "read":
        target = str((root / call["path"]).resolve())
        content = (root / call["path"]).read_text(encoding="utf-8")
        window = _window_of(call, content)
        name, arguments = "file_system.read_file", {"path": target}
        offset = (window[0] - 1) if window else 0
        lines = window[1] if window else _total_lines(content)
        structured = {"content": text, "path": target, "offset": offset,
                      "lines_read": lines, "total_lines": _total_lines(content),
                      "next_offset": (offset + lines) if window else None,
                      "file_size_bytes": len(content.encode("utf-8")),
                      "was_truncated": False}
    elif call["kind"] == "shell":
        name, arguments = "file_system.bash", {"command": call["command"]}
        structured = {"command": call["command"], "returncode": 0, "stderr": "",
                      "stdout": text,
                      "was_truncated": bool(flags.get("was_truncated")),
                      "timed_out": bool(flags.get("timed_out"))}
    else:
        name = "file_system.write_file"
        arguments = {"path": str(root / call["path"]),
                     "content": call.get("content") or ""}
        if call.get("echo") == "path":
            # NOT an observed Vibe payload: a result that echoes what was written AND names
            # the path, which is the shape `_read_result` reserves for the host's reader.
            structured = {"content": text, "path": str(root / call["path"])}
        elif call.get("echo") == "text":
            # NOT an observed Vibe payload either: the same echo without a path, so the lane
            # treats it as any presented text and its own hint resolves the file.
            structured = {"content": text}
        else:
            structured = {"path": str(root / call["path"]),
                          "bytes_written": len((call.get("content") or "").encode())}
    return name, arguments, structured


def _vibe_session(spec, root, outside, prompt):
    """One Vibe unified session, as `trace.vibe` reads it: the capture chunk of messages and the
    projection chunk of settled tool effects.

    A tool message's own `outcome` and the effect's `status` are the host's attestation, and an
    effect's `structured_content` is the result the lane reads -- the very payload `_vibe_result`
    hands the capture step too, so the transcript and the hook cannot disagree.
    """
    messages = [{"message": {"role": "user",
                             "content": [{"type": "text", "text": prompt}]}}]
    for index, call in enumerate(spec["calls"]):
        call_id = f"c{index}"
        name, arguments, structured = _vibe_result(call, root, outside)
        messages.append({"message": {"role": "assistant", "content": [
            {"type": "tool_call", "id": call_id, "name": name,
             "arguments": {"raw": json.dumps(arguments)}}]}})
        messages.append({"message": {"role": "tool", "content": [{"type": "text", "text": ""}],
                                     "tool_call_id": call_id, "outcome": "success"},
                         "effect": {"type": "effect", "toolCallId": call_id,
                                    "detail": {"kind": "tool", "toolName": name,
                                               "input": arguments},
                                    "state": {"status": "completed",
                                              "output": {"type": "success", "content": [],
                                                         "structured_content": structured}}}})
    return messages


def _write_vibe(directory, messages, prompt):
    """One finished Vibe unified session directory: the messages one chunk, the effects another,
    and the manifest that names both -- the layout `_vibe_records` reconstructs."""
    directory = Path(directory)
    (directory / "chunks").mkdir(parents=True)
    (directory / "journal").mkdir()
    (directory / "generations" / "0001").mkdir(parents=True)
    (directory / "CURRENT").write_text(json.dumps({"generation": "0001"}))
    capture = [{key: value for key, value in event.items() if key != "effect"}
               for event in messages]
    effects = [event["effect"] for event in messages if "effect" in event]
    (directory / "chunks" / "capture.json").write_text(json.dumps(capture))
    (directory / "chunks" / "projection.json").write_text(json.dumps(effects))
    (directory / "generations" / "0001" / "manifest.json").write_text(json.dumps({
        "checkpoint": {"chunks": ["capture"]}, "execution_state": "quiescent",
        "created_at": "2026-12-15T10:00:00Z",
        "projection_state": {"chunks": ["projection"]},
        "recovery_journal_segment": {"path": "journal/0000000000000001.jsonl",
                                     "first_sequence": 1}}))
    (directory / "journal" / "0000000000000001.jsonl").write_text("")
    (directory / "meta.json").write_text(json.dumps({"session_id": directory.name,
                                                     "end_time": "2026-12-15T11:00:00+00:00"}))
    return directory


def _captures(directory, spec, host, root, outside):
    """The read-time captures of one session, as `capture.load` reads them.

    A window is evidence only through the record taken when it returned, so the entry carries the
    file's version, the range, the result's fingerprint and the proofs of the declarations the
    window crossed -- the same four things `capture.record` stores, computed here from the bytes
    the tree holds with the same functions.

    A shell's printed result is captured by the PRODUCT's hook, not by a copy of it (#190): the
    payload a Vibe session really sends is rebuilt for each settled shell call and handed to
    `capture.record`, so what this replay folds is byte for byte what a real session would have
    stored -- the window, the declarations it crossed and, when nothing locates, the named reason.
    """
    entries = []
    for index, call in enumerate(spec["calls"]):
        if call["kind"] != "read" or not call.get("window"):
            continue
        content = (root / call["path"]).read_text(encoding="utf-8")
        window = _window_of(call, content)
        data = content.encode("utf-8")
        entries.append({
            "tool_use_id": f"c{index}", "path": call["path"],
            "version": hashlib.sha256(data).hexdigest(),
            "offset": window[0], "lines": window[1], "total_lines": _total_lines(content),
            "result": result_fingerprint(_read_text(call, host, root)),
            "symbols": symbol_proofs_in(str(root), call["path"], data,
                                        window[0], window[0] + window[1] - 1)})
    refused = {}
    if host == "vibe":
        entries += _presented_entries(directory, spec, root, outside, refused)
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "index.json").write_text(
        json.dumps({"captures": entries, "refusals": list(refused.values())}))
    return directory


def _presented_entries(directory, spec, root, outside, refused):
    """What the Vibe hook records for this session's results, run for real.

    `capture.record` is the product's own read-time capture, given the payload `Vibe.prepare`
    hands the hook -- so the shape asserted here is the shape a session produces, and a change to
    the hook changes this replay instead of drifting from it. Every call is handed over: a read
    result is the reader's and a write that echoes its content is a presented text, and which of
    them the hook captures is the hook's own rule, never this harness's.
    """
    store = Store(str(directory / "hook"))
    session = f"{spec['name']}.session"
    ctx = SimpleNamespace(repo=SimpleNamespace(root=str(root)))
    for index, call in enumerate(spec["calls"]):
        name, arguments, structured = _vibe_result(call, root, outside)
        native = {"hook_event_name": "post_tool", "session_id": session,
                  "tool_name": name, "tool_call_id": f"c{index}",
                  "tool_input": arguments, "tool_status": "success",
                  "tool_output": structured}
        capture.record(store, session, ctx, Vibe().prepare(native, {}), host="vibe")
    directory_hook = capture.session_dir(store, session)
    refused.update({call_id: {"tool_use_id": call_id, "reason": reason}
                    for call_id, reason in capture.refusals(directory_hook).items()})
    return list(capture.load(directory_hook).values())


def materialise(document, workdir):
    """Every session of the fixture under `workdir`: one entry per host the session declares, with
    the tree, the transcript and, where a window needs one, its capture.

    The whole fixture is materialised from one tree, so every host and every representation folds
    the same bytes and no session sees a tree another has since changed.
    """
    root, outside = write_tree(document, workdir)
    sessions = []
    for spec in document["sessions"]:
        prompt = spec.get("prompt") or "what does this code do?"
        for host in spec.get("hosts") or ():
            sid = f"{spec['name']}.{host}"
            directory = Path(workdir) / "sessions" / sid
            directory.mkdir(parents=True)
            if host == "vibe":
                transcript = _write_vibe(directory / "session",
                                         _vibe_session(spec, root, outside, prompt), prompt)
            else:
                writer = {"claude": _claude_session, "pi": _pi_session,
                          "copilot": _copilot_session}[host]
                transcript = directory / "transcript.jsonl"
                transcript.write_text("\n".join(json.dumps(event) for event
                                                in writer(spec, root, outside, prompt)))
            captures = (_captures(directory / "captures", spec, host, root, outside)
                        if _windowed(spec, host) else None)
            sessions.append({"name": spec["name"], "host": host, "id": sid,
                             "root": root, "transcript": transcript, "captures": captures,
                             "expect": spec.get("expect") or {},
                             "synthetic": bool(spec.get("synthetic"))})
    return sessions


def _windowed(spec, host):
    """Whether anything in this session is captured at read time: a windowed read anywhere, or any
    Vibe session at all -- the one host whose hook also captures the text a result presented."""
    return host == "vibe" or any(call["kind"] == "read" and call.get("window")
                                 for call in spec["calls"])


# ---- what one session measures, in the three representations ---------------------------------

def folded(session, variant):
    """One session folded in one representation, as a `Digest`: the window the proposer reads and
    the evidence it can resolve, built by the product's own `session_unit` and `Digest.absorb`."""
    digest = Digest(variant=variant)
    digest.absorb(session_unit(session["transcript"], session["root"], session["id"],
                               host=session["host"], captures=session["captures"],
                               variant=variant))
    return digest


def entries_of(digest):
    """The catalogue's entries by path, as the proposer reads them (refs, symbols, code)."""
    return {entry["path"]: entry for entry in digest.view()["excerpts"]}


def _code_chars(entry):
    """The characters of code one entry shows: the whole file under A, the outermost declarations
    under B and C, and a fragment's own text for a partial read."""
    if "fragments" in entry:
        return sum(len(fragment.get("text") or "") for fragment in entry["fragments"])
    return len(entry.get("text") or "")


def _symbols_by_file(document):
    """Which file declares which qualified symbol, read from the tree the fixture declares: the
    annotation's side of the false-positive and false-negative check, computed with the product's
    own declaration reader rather than restated in the fixture."""
    table = {}
    for name, text in (document.get("files") or {}).items():
        declarations, _reason = declarations_of(name, text.encode("utf-8"))
        for declaration in declarations:
            table.setdefault(declaration["symbol"], set()).add(name)
    return {symbol: sorted(paths)[0] for symbol, paths in table.items() if len(paths) == 1}


def annotation_checks(digest, session, symbols_by_file):
    """What a symbolic view claims of the symbols this session actually saw, against the fixture's
    annotation: the covered symbols a variant can still prove, the ones it cannot (a false
    negative), and any symbol the session never saw that it would resolve anyway (a false
    positive).

    A covered symbol is asked of `Digest.evidence` on the ref of the entry for its file, which is
    the surface a proposal goes through -- never an internal of the matcher. "Uncovered" is the
    annotation's own list: a declaration of the tree the session did not present in full.
    """
    expect = session.get("expect") or {}
    by_path = entries_of(digest)
    resolved, missing, leaked = [], [], []
    for symbol in expect.get("covered") or ():
        path = symbols_by_file.get(symbol)
        entry = by_path.get(path) if path else None
        if entry is None:
            missing.append({"symbol": symbol, "why": "no-entry"})
            continue
        if "symbols" in entry and symbol not in entry["symbols"]:
            missing.append({"symbol": symbol, "why": "not-in-catalogue"})
            continue
        evidence, _session, _origin, reason = digest.evidence({"ref": entry["refs"][0],
                                                               "symbol": symbol},
                                                              session["root"])
        if evidence is None:
            missing.append({"symbol": symbol, "why": reason})
        else:
            resolved.append({"symbol": symbol, "kind": evidence.get("kind") or "file"})
    for symbol in expect.get("uncovered") or ():
        path = symbols_by_file.get(symbol)
        for candidate in by_path.values():
            if path is not None and candidate["path"] != path:
                continue
            evidence, _session, _origin, reason = digest.evidence(
                {"ref": candidate["refs"][0], "symbol": symbol}, session["root"])
            if evidence is not None:
                leaked.append({"symbol": symbol, "ref": candidate["refs"][0]})
    return {"resolved": resolved, "false_negatives": missing, "false_positives": leaked,
            "uncovered_asked": len(expect.get("uncovered") or ())}


def _row(row):
    """The measured parts of one representation, as the document publishes them: what it costs to
    send, what it shows, what it kept and lost, and what a symbolic view cannot show."""
    return {"prompt_chars": row["prompt_chars"], "prompt_tokens": row["prompt_tokens"],
            "code_chars": row["code_chars"], "comment_chars": row["comment_chars"],
            "ref_chars": row["ref_chars"],
            "saturation": row["saturation"], "coverage": row["coverage"],
            "repetitions": row["repetitions"], "lost": row["lost"],
            "lane": row["refusals"]}


def measure(sessions, document, repo="acme/shop"):
    """Every session, measured in A, B and C, with the annotation check and the two deltas the
    ticket's comparison turns on.

    `presentation` is `B - A` -- the same observations rendered symbolically -- and `collection`
    is `C - B` -- the same rendering over the observations the recovery lane adds. The second is
    `None` on every host whose fold runs no lane, with its reason: a host that attempts no
    collection has no collection gain, and a zero would be a fabricated one.
    """
    symbols_by_file = _symbols_by_file(document)
    rows = []
    for session in sessions:
        report = variants.representations(session["transcript"], session["root"], session["id"],
                                          host=session["host"], captures=session["captures"],
                                          repo=repo)
        variants_row = report["variants"]
        checks = {variant: annotation_checks(folded(session, variant), session, symbols_by_file)
                  for variant in STATES}
        by_path = {variant: entries_of(folded(session, variant)) for variant in STATES}
        rows.append({
            "session": session["name"], "host": session["host"], "id": session["id"],
            "synthetic": session["synthetic"],
            "variants": {variant: dict(_row(variants_row[variant]),
                                       entries=[{"path": entry["path"],
                                                 "refs": list(entry["refs"]),
                                                 "symbols": entry.get("symbols"),
                                                 "code_chars": _code_chars(entry)}
                                                for entry in by_path[variant].values()],
                                       annotation=checks[variant])
                         for variant in STATES},
            "presentation": {"prompt_chars": variants_row["B"]["prompt_chars"]
                                            - variants_row["A"]["prompt_chars"],
                             "prompt_tokens": variants_row["B"]["prompt_tokens"]
                                             - variants_row["A"]["prompt_tokens"],
                             "code_chars": variants_row["B"]["code_chars"]
                                           - variants_row["A"]["code_chars"],
                             "lost_lines": variants_row["B"]["lost"]["lines"],
                             "lost_chars": variants_row["B"]["lost"]["chars"],
                             "lost_imports": variants_row["B"]["lost"]["imports"]},
            "collection": ({"reads": variants_row["C"]["coverage"]["reads"]
                                     - variants_row["B"]["coverage"]["reads"],
                            "entries": variants_row["C"]["repetitions"]["entries"]
                                       - variants_row["B"]["repetitions"]["entries"],
                            "code_chars": variants_row["C"]["code_chars"]
                                          - variants_row["B"]["code_chars"],
                            "prompt_chars": variants_row["C"]["prompt_chars"]
                                            - variants_row["B"]["prompt_chars"],
                            "refusals": variants_row["C"]["refusals"]}
                           if session["host"] in LANE_HOSTS else None),
            "no_collection": (None if session["host"] in LANE_HOSTS else
                              "the recovery lane is Vibe's alone: `observation._recovered` "
                              "returns `[], None` for this host, so C attempts no collection "
                              "and the B-to-C difference is not measured here"),
        })
    return rows


# ---- admissions, with a fake proposer --------------------------------------------------------

# The citation forms the proposer can write, one per surface the representations disagree on. A
# candidate is a dict, so nothing here is parsed: this IS the fake proposer's answer, and the
# figures below say what the engine does with it, never what a model would write.
CITATIONS = (
    {"name": "file-on-declaring-file", "parts": [("complete-reads", "claude")],
     "sources": [{"part": 0, "path": "service.py"}],
     "claim": "the cart total sums the prices it is given"},
    {"name": "symbol-on-declaring-file", "parts": [("complete-reads", "claude")],
     "sources": [{"part": 0, "path": "service.py", "symbol": "total"}],
     "claim": "the cart total sums the prices it is given"},
    {"name": "child-symbol", "parts": [("complete-reads", "claude")],
     "sources": [{"part": 0, "path": "service.py", "symbol": "Store.find"}],
     "claim": "the store finds the one item a SKU names"},
    {"name": "file-on-route-table", "parts": [("complete-reads", "claude")],
     "sources": [{"part": 0, "path": "urls.py"}],
     "claim": "the store routes resolve to one view each"},
    {"name": "symbol-on-route-table", "parts": [("complete-reads", "claude")],
     "sources": [{"part": 0, "path": "urls.py", "symbol": "urlpatterns"}],
     "claim": "the store routes resolve to one view each"},
    {"name": "file-on-settings", "parts": [("complete-reads", "claude")],
     "sources": [{"part": 0, "path": "settings.py"}],
     "claim": "the shop stores its catalogue in one database"},
    {"name": "file-on-unsupported", "parts": [("complete-reads", "claude")],
     "sources": [{"part": 0, "path": "theme.rb"}],
     "claim": "the theme upcases the colour it is given"},
    {"name": "symbol-on-unsupported", "parts": [("complete-reads", "claude")],
     "sources": [{"part": 0, "path": "theme.rb", "symbol": "Theme"}],
     "claim": "the theme upcases the colour it is given"},
    {"name": "symbol-on-unparsed", "parts": [("broken-read", "claude")],
     "sources": [{"part": 0, "path": "broken.py", "symbol": "total"}],
     "claim": "the cart total sums the prices it is given"},
    {"name": "multi-source", "parts": [("complete-reads", "claude"), ("second-file", "claude")],
     "sources": [{"part": 0, "path": "service.py", "symbol": "total"},
                 {"part": 1, "path": "pricing.py", "symbol": "Shipping"}],
     "claim": "shipping delegates the cart total to the service"},
    {"name": "unknown-ref", "parts": [("complete-reads", "claude")],
     "sources": [{"ref": "zzz/9.9"}],
     "claim": "the cart total sums the prices it is given"},
    {"name": "partial-needs-symbol", "parts": [("windowed-read", "pi")],
     "sources": [{"part": 0, "path": "service.py"}],
     "claim": "the store finds the one item a SKU names"},
    {"name": "partial-symbol", "parts": [("windowed-read", "pi")],
     "sources": [{"part": 0, "path": "service.py", "symbol": "Store.find"}],
     "claim": "the store finds the one item a SKU names"},
    {"name": "partial-unseen-symbol", "parts": [("windowed-read", "pi")],
     "sources": [{"part": 0, "path": "service.py", "symbol": "total"}],
     "claim": "the cart total sums the prices it is given"},
    {"name": "lane-symbol", "parts": [("printed-whole", "vibe")],
     "sources": [{"part": 0, "path": "source.py", "symbol": "beta"}],
     "claim": "beta doubles the value it is given"},
    {"name": "lane-no-symbol", "parts": [("printed-whole", "vibe")],
     "sources": [{"part": 0, "path": "source.py"}],
     "claim": "beta doubles the value it is given"},
)


def _stage(parts, variant, repo="acme/shop"):
    """A fresh stage holding these sessions' folds in one representation, as the proposer's
    window would hold them: one in-memory stage per question, so no candidate can mask another."""
    stage = Knowledge(repo)
    stage.variant = variant
    stage.workspace = str(parts[0]["root"])
    for part in parts:
        stage.host = part["host"]
        stage.update(part["transcript"], iid=part["id"], captures=part["captures"])
    return stage


def reference_map(parts, variant, repo="acme/shop"):
    """`{(session id, path): ref}` for one representation: the refs a proposer would cite, read
    from the catalogue the stage itself renders -- never rebuilt from the transcript."""
    stage = _stage(parts, variant, repo)
    return {(part_id, entry["path"]): entry["refs"][0]
            for part_id, entry in ((part["id"], entry) for part in parts
                                   for entry in stage.digest.view()["excerpts"])}


def admissions(sessions, repo="acme/shop"):
    """Every citation form admitted per representation, with the engine's own reason.

    The candidate is the fake proposer's answer; the admission step is the product's
    (`KnowledgeDistiller._admit`, the one `_apply_proposals` calls), on a stage folded in the
    representation being measured. A ref an entry does not have -- because the representation
    retains no such observation -- is still cited, and refused `out-of-digest`: the proposer that
    saw nothing would cite nothing, and a candidate that cites it anyway must not be believed.
    """
    by_key = {(session["name"], session["host"]): session for session in sessions}
    canonical = {key: reference_map([by_key[part] for part in candidate["parts"]], "C", repo)
                 for key, candidate in ((candidate["name"], candidate) for candidate in CITATIONS)}
    rows = []
    for candidate in CITATIONS:
        parts = [by_key[part] for part in candidate["parts"]]
        outcomes = {}
        for variant in STATES:
            refs = reference_map(parts, variant, repo)
            sources = []
            for source in candidate["sources"]:
                entry = {key: value for key, value in source.items() if key != "part"}
                if "ref" not in entry:
                    key = (parts[source["part"]]["id"], source["path"])
                    entry["ref"] = refs.get(key) or canonical[candidate["name"]][key]
                sources.append(entry)
            spec = {"id": candidate["name"], "claim": candidate["claim"],
                    "injection": candidate["claim"], "sources": sources,
                    "detector": {"kind": "proof"}}
            admitted, reason = _stage(parts, variant, repo)._admit(spec)
            outcomes[variant] = {"admitted": bool(admitted), "reason": None if admitted else reason,
                                 "sources": sources}
        rows.append({"name": candidate["name"], "claim": candidate["claim"],
                     "kinds": [("symbol" if "symbol" in source else
                                ("file" if "ref" not in source or "path" in source else "unknown"))
                               for source in candidate["sources"]],
                     "variants": outcomes})
    return rows


# ---- the guard rails, replayed around the representation -------------------------------------

def _card(stage):
    """The Knowledge block this stage would inject for a mention of everything it holds."""
    mentions = [(signal, path, 4, kind) for signal, path, kind in stage.nameable()]
    return stage.selection(mentions=mentions)


def guardrails(sessions, document, repo="acme/shop"):
    """The five rails the ticket names, replayed on a symbolic fold: Knowledge disabled, the
    Micro-skills allowance, the shared proposer's prompt, provenance, and delivery.

    Each row names the surface it executed and the verdict; none is a restatement of a test.
    The rails this replay cannot execute mechanically -- the shared call itself, inside the
    plugin's fold -- are reported with the code evidence that decides them, which `--inventory`
    prints: the representation is mentioned nowhere in `microskills/`, in `plugin/fold.py`, in
    the delivery selection or in the shell-write path, so no rail can branch on it.
    """
    from types import SimpleNamespace
    from tokeneconomizer.knowledge.fold import fold_knowledge

    by_key = {(session["name"], session["host"]): session for session in sessions}
    claude = by_key[("complete-reads", "claude")]
    rows = []

    def stub(host, knowledge):
        """A fold context with only what the disabled gate reads: Knowledge's own settings, the
        host's name, and a store whose writes are counted rather than made."""
        writes = []
        ctx = SimpleNamespace(config=SimpleNamespace(knowledge=knowledge),
                              host=SimpleNamespace(name=host),
                              repo=SimpleNamespace(key="acme/shop", root=str(claude["root"])),
                              store=SimpleNamespace(write=lambda *a, **k: writes.append(a)),
                              mech_dir=str(claude["root"]))
        return ctx, writes

    for label, host, knowledge in (("disabled", "vibe", False), ("host-unreadable", "codex", True)):
        ctx, writes = stub(host, knowledge)
        row = fold_knowledge(ctx, SimpleNamespace(env_vocabulary=lambda: {}),
                             str(claude["transcript"]), "rail", runner_for=lambda _ctx: None)
        rows.append({"rail": f"knowledge-{label}", "surface": "fold.fold_knowledge",
                     "verdict": "pass" if row is None and not writes else "fail",
                     "observed": {"row": row, "store_writes": len(writes)}})

    # The allowance: a card admitted on a SYMBOL proof is one card, charged like any other.
    stage = _stage([claude], "C", repo)
    admitted, reason = stage._admit({"id": "rail-allowance", "claim": "the cart total sums prices",
                                     "injection": "the cart total sums the prices it is given",
                                     "sources": [{"ref": reference_map([claude], "C", repo)[
                                         (claude["id"], "service.py")], "symbol": "total"}],
                                     "detector": {"kind": "proof"}})
    block, chosen = _card(stage)
    mentions = [(signal, path, 4, kind) for signal, path, kind in stage.nameable()]

    def at(tokens):
        """The block one mention set yields under a Knowledge Allowance of `tokens` tokens."""
        text, cards = stage.selection(mentions=mentions, max_facts=4, max_tokens=tokens)
        return {"cards": len(cards), "tokens": knowledge_tokens(text), "text": text}

    tight, roomy = at(30), at(150)
    rows.append({"rail": "microskills-allowance", "surface": "stage.Knowledge.selection",
                 "verdict": ("pass" if admitted and len(chosen) == 1 and tight["cards"] == 0
                             and roomy["cards"] == 1 and tight["tokens"] <= 30
                             and roomy["tokens"] <= 150 else "fail"),
                 "observed": {"admitted": admitted, "reason": reason,
                              "uncapped": {"cards": len(chosen),
                                           "tokens": knowledge_tokens(block)},
                              "allowance_30": {"cards": tight["cards"], "tokens": tight["tokens"]},
                              "allowance_150": {"cards": roomy["cards"],
                                                "tokens": roomy["tokens"]}}})

    # The shared proposer's prompt: the one `variants` measures IS the one the stage sends.
    measured = variants.representations(claude["transcript"], claude["root"], claude["id"],
                                        host="claude", captures=claude["captures"], repo=repo)
    empty = _stage([claude], "C", repo)          # an empty stock: the catalogue adds its own text
    sent = empty._proposal_prompt()
    rows.append({"rail": "shared-proposer-prompt", "surface": "distiller._proposal_prompt",
                 "verdict": "pass" if sent == proposal_instructions(repo, [], "C")
                 + digest_sections(empty.digest.view())
                 and len(sent) == measured["variants"]["C"]["prompt_chars"] else "fail",
                 "observed": {"chars": len(sent),
                              "measured_C": measured["variants"]["C"]["prompt_chars"],
                              "same_text": sent == proposal_instructions(repo, [], "C")
                                           + digest_sections(empty.digest.view()),
                              "one_call_not_two": "the one builder the shared tick sends"}})

    # Provenance: the proof is checked against the checkout it would inject into, never a stored
    # hash -- and a symbol proof survives an edit OUTSIDE its declaration, which a file proof of
    # the same read does not. That difference is the granularity decision, measured.
    import shutil
    copy = Path(str(claude["root"]) + "-second")
    shutil.rmtree(copy, ignore_errors=True)      # a re-run of this rail measures the same tree
    shutil.copytree(claude["root"], copy)
    (fact,) = stage.facts.values()
    under_c = stage.contract_valid(fact)
    original = (copy / "service.py").read_text(encoding="utf-8")
    (copy / "service.py").write_text(original.replace("        self.items = list(items)",
                                                      "        self.items = tuple(items)"),
                                     encoding="utf-8")
    after_c = stage.contract_valid(fact)
    a_stage = _stage([claude], "A", repo)
    a_admitted, _reason = a_stage._admit({"id": "rail-a", "claim": "the cart total sums prices",
                                          "injection": "the cart total sums the prices",
                                          "sources": [{"ref": reference_map([claude], "A", repo)[
                                              (claude["id"], "service.py")]}],
                                          "detector": {"kind": "proof"}})
    (a_fact,) = a_stage.facts.values()
    a_stage.workspace = str(copy)
    after_a = a_stage.contract_valid(a_fact)
    rows.append({"rail": "provenance-and-delivery", "surface": "stage.contract_valid",
                 "verdict": "pass" if under_c and after_c and a_admitted and not after_a else "fail",
                 "observed": {"valid_then_edited_declaration_outside_the_proof": after_c,
                              "file_proof_of_the_same_read_survives": after_a,
                              "proof_kind": [proof.get("kind") for proof in fact.spec["proof"]],
                              "edit": "Store.__init__ body, outside the cited declaration"}})

    # Shell writes (#178) stay distinct: the lane reads a result's SHAPE, never a call's tool, and
    # the two synthetic write shapes measure both sides of that rule.
    writes = {}
    for name in ("written-only", "written-echo-synthetic", "written-echo-textonly-synthetic"):
        session = by_key[(name, "vibe")]
        row = variants.representations(session["transcript"], session["root"], session["id"],
                                       host="vibe", captures=session["captures"], repo=repo)
        writes[name] = {"reads": row["variants"]["C"]["coverage"]["reads"],
                        "lane": row["variants"]["C"]["refusals"]}
    rows.append({"rail": "shell-writes-178", "surface": "observation._vibe_recovered",
                 "verdict": "pass" if writes["written-only"]["reads"] == 0
                 and writes["written-echo-synthetic"]["reads"] == 0 else "fail",
                 "observed": writes,
                 "note": "the lane never looks at a tool's name; a result shaped like the host's "
                         "read (path + content) is skipped whole. The third case is synthetic "
                         "and is published as a limit, not as a Vibe observation."})
    return rows


# ---- what it costs to prepare a digest --------------------------------------------------------

def cost(document, sessions, rounds=3):
    """What preparing each representation costs: parses, state bytes, and -- on this machine
    only -- wall time, CPU time and peak allocation.

    The first two are the code's and are reproducible to the digit: a symbolic render parses each
    complete entry once per render (`digest._declared`), a file view parses nothing, and the
    digest state it keeps is bytes. The last three are the machine's: they are PRINTED, never
    published, and a reader reproduces them by running this on their own hardware. Each
    representation is measured as fold plus render, so B pays for its own fold even though a
    comparison fold reuses A's -- the figure is the safe side of the real ordering.
    """
    import tokeneconomizer.knowledge.digest as kdigest
    import knowledge_variants as kvariants

    parses = {"A": 0, "B": 0, "C": 0}
    timed = {"A": [], "B": [], "C": []}
    memory = {"A": 0, "B": 0, "C": 0}

    def counted(module, variant):
        """`declarations_of` as this representation calls it, counted: the parse a symbolic render
        pays and a file view does not."""
        real = module.declarations_of

        def wrapper(*args, **kwargs):
            parses[variant] += 1
            return real(*args, **kwargs)
        return real, wrapper

    for variant in STATES:
        order = [(kdigest, "declarations_of"), (kvariants, "declarations_of")]
        saved = []
        for module, name in order:
            real, wrapper = counted(module, variant)
            saved.append((module, name, real))
            setattr(module, name, wrapper)
        try:
            for _round in range(rounds):
                before_cpu = time.process_time()
                tracemalloc.start()
                started = time.perf_counter()
                for session in sessions:
                    digest = folded(session, variant)
                    digest.view()
                    digest.state()
                elapsed = time.perf_counter() - started
                _current, peak = tracemalloc.get_traced_memory()
                tracemalloc.stop()
                timed[variant].append({"wall_ms": round(elapsed * 1000, 1),
                                       "cpu_ms": round((time.process_time() - before_cpu) * 1000, 1),
                                       "peak_kib": round(peak / 1024, 1)})
                memory[variant] = max(memory[variant], round(peak / 1024, 1))
        finally:
            for module, name, real in saved:
                setattr(module, name, real)

    state_bytes = {}
    for variant in STATES:
        stage = _stage(sessions, variant)
        state_bytes[variant] = len(json.dumps(stage.digest.state()))

    captures = sum(os.path.getsize(os.path.join(root, name))
                   for session in sessions if session["captures"]
                   for root, _dirs, names in os.walk(session["captures"])
                   for name in names)
    return {"parses": parses,
            "state_bytes": state_bytes,
            "captures_bytes": captures,
            "sessions": len(sessions),
            "rounds": rounds,
            "measured": {variant: {"wall_ms": min(r["wall_ms"] for r in timed[variant]),
                                   "cpu_ms": min(r["cpu_ms"] for r in timed[variant]),
                                   "peak_kib": memory[variant]}
                         for variant in STATES},
            "max_rss_mib": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
                                 / (1024 * 1024 if sys.platform == "darwin" else 1024), 1),
            "not_published": "wall time, CPU time, peak allocation and RSS are this machine's, "
                             "not the code's: they are printed and never committed"}


VIEW_KEYS = ("prompt_chars", "code_chars", "comment_chars", "ref_chars", "coverage",
             "entries", "lost", "saturation")


def _same_view(first, second):
    """Whether two representations show the same thing: everything a proposer reads, and nothing
    of the bookkeeping -- `lane` is `None` for A and B by construction and `{}` for a C that
    attempted nothing, which says nothing about what the entry shows."""
    return all(first[key] == second[key] for key in VIEW_KEYS)


def host_limits(rows):
    """The per-host limits, as the measurement found them: which hosts the fixture exercises,
    whether their fold runs the recovery lane, and whether B and C are the same fold for them.

    `collection` is `None` where no lane runs, and this is where that `None` becomes a sentence a
    reader can check against the code (`observation._recovered` returns `[], None` for any host
    but Vibe) rather than a figure nobody can reproduce.
    """
    limits = {}
    for host in HOSTS:
        mine = [row for row in rows if row["host"] == host]
        if not mine:
            limits[host] = {"sessions": 0, "measured": False,
                            "why": "the fixture declares no session for this host"}
            continue
        same = all(_same_view(row["variants"]["B"], row["variants"]["C"]) for row in mine)
        limits[host] = {
            "sessions": len(mine),
            "measured": True,
            "reads": {variant: sum(row["variants"][variant]["coverage"]["reads"] for row in mine)
                      for variant in STATES},
            "lane": host in LANE_HOSTS,
            "b_equals_c": same,
            "why": ("the recovery lane runs for this host, so C can collect more than B"
                    if host in LANE_HOSTS else
                    "the recovery lane is Vibe's alone (`observation._recovered`): C collects "
                    "exactly what B does, so the B to C gain is not measured here -- not zero, "
                    "unattempted"),
        }
    return limits


def diagnostics(sessions, manifest=os.path.join(REPO, "docs", "benchmark", "vibe-20261206",
                                               "manifest.json")):
    """What the Vibe lane's own diagnostics and the corpus in this checkout actually hold.

    Two halves, both read rather than asserted. The corpus half counts what the committed
    manifest declares against what is on disk: the traces are out of git (#129 AC4), so a clean
    checkout holds the manifest and none of the bytes, and a missing transcript is a MISSING
    INPUT -- never a session that avoided work. The diagnostic half runs the operator's own
    `te knowledge variants` on one materialised session and keeps what it printed.
    """
    from knowledge_variants import variants as cli_variants
    out = io.StringIO()
    session = [row for row in sessions if row["name"] == "complete-reads"
               and row["host"] == "claude"][0]
    with redirect_stdout(out):
        code = cli_variants(str(session["transcript"]), str(session["root"]), host="claude",
                            sid=session["id"], repo="acme/shop")
    # The diagnostic prints absolute paths, which are the machine's. They are rewritten to the
    # fixture's own names here, so the published section is byte-identical on any checkout: a
    # figure whose text carried /tmp would be a figure nobody could reproduce.
    names = ((str(session["transcript"]), "<session>/transcript.jsonl"),
             (str(Path(session["transcript"]).parent), "<session>"),
             (str(session["root"]), "<repo>"))
    printed = []
    for line in out.getvalue().splitlines():
        for real, name in names:
            line = line.replace(real, name)
        printed.append(line)
    corpus = {"manifest": os.path.relpath(manifest, REPO) if os.path.isfile(manifest) else None,
              "declared": 0, "streams_present": 0, "streams_missing": 0, "sha256_checked": 0,
              "hosts": [], "hosts_missing": [],
              "why": ("the only attested corpus in this checkout is one Vibe replay, so no "
                      "A/B/C figure over attested sessions is published: the clips it names are "
                      "out of git, and #130 measures the same absence")}
    if os.path.isfile(manifest):
        with open(manifest, encoding="utf-8") as stream:
            document = json.load(stream)
        base = os.path.dirname(manifest)
        corpus["hosts"] = sorted({token for run in document.get("runs") or ()
                                  for token in str(run.get("cell") or "").split("_")
                                  if token in HOSTS})
        corpus["hosts_missing"] = [host for host in HOSTS if host not in corpus["hosts"]]
        for run in document.get("runs") or ():
            for cell in run.get("cells") or ():
                corpus["declared"] += 1
                stream = cell.get("stream") or {}
                rel = stream.get("rel") or stream.get("path")
                path = os.path.join(base, rel) if rel else None
                if path and os.path.isfile(path):
                    corpus["streams_present"] += 1
                    with open(path, "rb") as handle:
                        if stream.get("sha256") and hashlib.sha256(handle.read()).hexdigest() \
                                == stream["sha256"]:
                            corpus["sha256_checked"] += 1
                else:
                    corpus["streams_missing"] += 1
    return {"corpus": corpus,
            "cli": {"command": "te knowledge variants SESSION", "exit": code, "lines": printed,
                    "rows": [line for line in printed
                             if line.startswith(("  A ", "  B ", "  C "))],
                    "refusals": [line for line in printed if "refused" in line.lower()]}}


def aggregate(rows, admission_rows, rail_rows):
    """The document's headline figures, summed from the per-session and per-citation rows -- never
    computed twice, so a published total cannot disagree with the table beside it."""
    totals = {"sessions": len(rows),
              "by_host": {}, "admissions": {}, "presentation": {}, "collection": {},
              "annotation": {}, "lane_refusals": {}}
    for host in HOSTS:
        mine = [row for row in rows if row["host"] == host]
        totals["by_host"][host] = {
            "sessions": len(mine),
            "reads": {variant: sum(row["variants"][variant]["coverage"]["reads"] for row in mine)
                      for variant in STATES},
            "prompt_chars": {variant: sum(row["variants"][variant]["prompt_chars"]
                                          for row in mine) for variant in STATES},
            "lost_lines": sum(row["variants"]["B"]["lost"]["lines"] for row in mine),
            "lost_chars": sum(row["variants"]["B"]["lost"]["chars"] for row in mine),
            "lost_imports": sum(row["variants"]["B"]["lost"]["imports"] for row in mine)}
    for variant in STATES:
        admitted = [row for row in admission_rows if row["variants"][variant]["admitted"]]
        reasons = Counter(row["variants"][variant]["reason"] for row in admission_rows
                          if not row["variants"][variant]["admitted"])
        totals["admissions"][variant] = {"admitted": len(admitted),
                                        "refused": len(admission_rows) - len(admitted),
                                        "reasons": dict(sorted(reasons.items()))}
        totals["annotation"][variant] = {
            "resolved": sum(len(row["variants"][variant]["annotation"]["resolved"]) for row in rows),
            "false_negatives": sum(len(row["variants"][variant]["annotation"]["false_negatives"])
                                   for row in rows),
            "false_positives": sum(len(row["variants"][variant]["annotation"]["false_positives"])
                                   for row in rows),
            "uncovered_asked": sum(row["variants"][variant]["annotation"]["uncovered_asked"]
                                   for row in rows)}
    for variant in ("presentation", "collection"):
        keys = set()
        for row in rows:
            if isinstance(row.get(variant), dict):
                keys.update(key for key, value in row[variant].items() if isinstance(value, int))
        totals[variant] = {key: sum(row[variant][key] for row in rows
                                    if isinstance(row.get(variant), dict)
                                    and isinstance(row[variant].get(key), int))
                           for key in sorted(keys)}
    for row in rows:
        for reason, count in ((row["collection"] or {}).get("refusals") or {}).get(
                "refused", {}).items():
            totals["lane_refusals"][reason] = totals["lane_refusals"].get(reason, 0) + count
    totals["rails"] = {row["rail"]: row["verdict"] for row in rail_rows}
    return totals


# ---- the document, the page, and the census the inventory quotes ------------------------------

# The files whose bytes produce these figures. The measurement itself is an experiment now
# (`experiments/knowledge_variants.py`, #192): it left the product with the choice it compares.
CODE_FILES = ("tokeneconomizer/knowledge/digest.py", "tokeneconomizer/knowledge/distiller.py",
              "tokeneconomizer/knowledge/observation.py", "tokeneconomizer/knowledge/proof.py",
              "experiments/knowledge_variants.py", "tokeneconomizer/knowledge/fold.py")


def _digest_of(path):
    """The sha256 of one file's bytes, so a reader can tell whether a published figure still
    belongs to the code that produced it."""
    with open(os.path.join(REPO, path), "rb") as stream:
        return hashlib.sha256(stream.read()).hexdigest()


def document(source_path=None, rounds=3, with_cost=False):
    """The whole measurement in one call: every session in A, B and C, every citation form
    admitted or refused, the rails, the hosts, the diagnostics and the totals.

    The work directory is temporary and removed: nothing here writes into the repository, and the
    same fixture produces the same document on any machine -- no clock, no set iteration, no
    filesystem order. `with_cost` adds the machine's own figures, which are printed and never
    published.
    """
    fixture = os.path.abspath(source_path or FIXTURE)
    declared = load_document(fixture)
    with tempfile.TemporaryDirectory(prefix="te-188-") as workdir:
        sessions = materialise(declared, workdir)
        rows = measure(sessions, declared)
        admission_rows = admissions(sessions)
        rail_rows = guardrails(sessions, declared)
        diagnostic = diagnostics(sessions)
        measured_cost = cost(declared, sessions, rounds) if with_cost else None
    result = {"schema": 1, "ticket": 188, "spec": 138,
              "fixture": {"path": os.path.relpath(fixture, REPO), "sha256": _digest_of(
                  os.path.relpath(fixture, REPO)), "sessions": len(declared["sessions"]),
                  "hosts": sorted({host for spec in declared["sessions"]
                                   for host in spec.get("hosts") or ()})},
              "code": {path: _digest_of(path) for path in CODE_FILES},
              "sessions": rows, "admissions": admission_rows, "rails": rail_rows,
              "diagnostics": diagnostic, "hosts": host_limits(rows),
              "totals": aggregate(rows, admission_rows, rail_rows)}
    if measured_cost is not None:
        result["cost"] = measured_cost
    return result


def _cell(value):
    """One Markdown table cell: the number, or an em dash where the input does not exist."""
    return "—" if value is None else str(value)


def render(result):
    """The page's measured section, as the Markdown a reader scans: the per-session table, the
    coverage table, the lane's refusals, the citation census, the rails, the hosts and the corpus.

    Every figure is read off `result` and nothing is recomputed here, so a published number has
    one source. The section is delimited by markers and `--publish` is its only writer.
    """
    lines = [MARK_OPEN, "", "## Measured: A, B and C of one corpus", "",
             f"Replayed from `{result['fixture']['path']}` (sha256 "
             f"`{result['fixture']['sha256'][:12]}`), {result['fixture']['sessions']} declared "
             f"sessions over {', '.join(result['fixture']['hosts'])}. No model call, no network, "
             f"no clock: `python3 experiments/scripts/replay_symbolic_variants.py --publish "
             f"docs/benchmark/symbolic-variants-188` regenerates this section byte for byte.", ""]
    lines += ["### What each representation sends, and what it can no longer show", "",
              "| session | host | prompt A | prompt B | Δ presentation (prompt / code) "
              "| prompt C | Δ collection (prompt / reads) | code A | code B "
              "| out of symbol (l / c / i) | reads A / B / C | refs A / B / C |",
              "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for row in result["sessions"]:
        variants = row["variants"]
        collection = row["collection"]
        presented = row["presentation"]
        lines.append(
            f"| {row['session']} | {row['host']} "
            f"| {variants['A']['prompt_chars']} | {variants['B']['prompt_chars']} "
            f"| {presented['prompt_chars']:+d} / {presented['code_chars']:+d} "
            f"| {variants['C']['prompt_chars']} "
            f"| {('%+d / %+d' % (collection['prompt_chars'], collection['reads'])
                 if collection else 'N/A')} "
            f"| {variants['A']['code_chars']} | {variants['B']['code_chars']} "
            f"| {variants['B']['lost']['lines']} / {variants['B']['lost']['chars']} / "
            f"{variants['B']['lost']['imports']} "
            f"| {variants['A']['coverage']['reads']} / {variants['B']['coverage']['reads']} / "
            f"{variants['C']['coverage']['reads']} "
            f"| {sum(len(entry['refs']) for entry in variants['A']['entries'])} / "
            f"{sum(len(entry['refs']) for entry in variants['B']['entries'])} / "
            f"{sum(len(entry['refs']) for entry in variants['C']['entries'])} |")
    lines += ["", "`presentation Δ` is `B - A` on the complete prompt: the same observations "
                  "rendered symbolically. `collection Δ` is `C - B`: the same rendering over what "
                  "the recovery lane added, and `N/A` where the host runs no lane. A negative "
                  "presentation Δ is a saving, a positive one a cost.", ""]
    lines += ["### Coverage of what the session actually showed", "",
              "| session | host | A resolved / false neg. / false pos. | B resolved / false neg. / "
              "false pos. | C resolved / false neg. / false pos. | catalogue symbols A | B and C |",
              "| --- | --- | ---: | ---: | ---: | ---: | ---: |"]
    for row in result["sessions"]:
        variants = row["variants"]
        cells = []
        for variant in STATES:
            annotation = variants[variant]["annotation"]
            cells.append(f"{len(annotation['resolved'])} / "
                         f"{len(annotation['false_negatives'])} / "
                         f"{len(annotation['false_positives'])}")
        symbols = sum(len(entry["symbols"] or ()) for entry in variants["B"]["entries"])
        lines.append(f"| {row['session']} | {row['host']} | {cells[0]} | {cells[1]} | {cells[2]} "
                     f"| {sum(len(entry['symbols'] or ()) for entry in variants['A']['entries'])} "
                     f"| {symbols} |")
    lines += ["", "A symbol is *covered* when the fixture says the session showed that declaration "
                  "in full and `Digest.evidence` still resolves it on the entry's own ref; a false "
                  "negative is a covered symbol a representation cannot prove, a false positive "
                  "one it would prove although the session never showed it. A COMPLETE read's "
                  "entry lists no symbols under A because a file view names the file and not the "
                  "declarations it holds; a PARTIAL read's entry carries the declarations its "
                  "window crossed in all three, which is why that column is not always zero.",
              ""]
    totals = result["totals"]
    lines += ["### Refusals of the recovery lane, by reason", "",
              "| reason | count |", "| --- | ---: |"]
    for reason, count in sorted(totals["lane_refusals"].items()):
        lines.append(f"| `{reason}` | {count} |")
    lines += ["", "The reason strings are the lane's own. A refusal is not a silent drop: a "
                  "session whose code was presented and refused keeps its named reason in the "
                  "fold row's `knowledge.recovered` record.", ""]
    lines += ["### Admissions, with a fake proposer", "",
              "| citation | source kinds | A | B | C |", "| --- | --- | --- | --- | --- |"]
    for row in result["admissions"]:
        cells = []
        for variant in STATES:
            outcome = row["variants"][variant]
            cells.append("admitted" if outcome["admitted"] else f"`{outcome['reason']}`")
        lines.append(f"| `{row['name']}` | {', '.join(row['kinds'])} | "
                     + " | ".join(cells) + " |")
    lines += ["", "The candidate is written here and not by a model: these figures say what the "
                  "ENGINE does with a citation form, never what a proposer would write or how "
                  "useful the result would be. A = "
                  f"{totals['admissions']['A']['admitted']} admitted, B = "
                  f"{totals['admissions']['B']['admitted']}, C = "
                  f"{totals['admissions']['C']['admitted']} of {len(result['admissions'])}.", ""]
    lines += ["### The guard rails, replayed", "",
              "| rail | surface | verdict |", "| --- | --- | --- |"]
    for row in result["rails"]:
        lines.append(f"| {row['rail']} | `{row['surface']}` | {row['verdict']} |")
    lines += [""]
    lines += ["### Per-host limits", "",
              "| host | sessions | reads A / B / C | recovery lane | B and C identical |",
              "| --- | ---: | ---: | --- | --- |"]
    for host, limit in result["hosts"].items():
        reads = limit.get("reads") or {}
        lines.append(f"| {host} | {_cell(limit.get('sessions'))} "
                     f"| {reads.get('A', 'N/A')} / {reads.get('B', 'N/A')} / "
                     f"{reads.get('C', 'N/A')} | {'yes' if limit.get('lane') else 'no'} "
                     f"| {'yes' if limit.get('b_equals_c') else 'no'} |")
    corpus = result["diagnostics"]["corpus"]
    lines += ["", f"The attested corpus: `{corpus['manifest']}` declares {corpus['declared']} "
                  f"cells, of which {corpus['streams_present']} streams are on disk "
                  f"({corpus['streams_missing']} missing, {corpus['sha256_checked']} verified by "
                  f"hash). Hosts with an attested corpus: {', '.join(corpus['hosts'])}; "
                  f"no attested corpus: {', '.join(corpus['hosts_missing'])}. No A/B/C figure "
                  f"over attested sessions is published, and none is replaced by a zero.", ""]
    cli = result["diagnostics"]["cli"]
    lines += [f"`{cli['command']}` on one measured session exits {cli['exit']} and prints "
              f"{len(cli['rows'])} representation rows:", "", "```"]
    lines += cli["lines"]
    lines += ["```", "", MARK_CLOSE]
    return "\n".join(lines) + "\n"


def publish(result, destination):
    """Write the published artefacts: `report.json` and the measured section of the page.

    It is the only writer, and it writes both in one invocation so no second run contributes a
    byte. The page's prose is a person's; only the marked section is replaced.
    """
    os.makedirs(destination, exist_ok=True)
    report = os.path.join(destination, "report.json")
    with open(report, "w", encoding="utf-8") as stream:
        json.dump(result, stream, indent=2, ensure_ascii=False)
        stream.write("\n")
    page = os.path.join(destination, "README.md")
    section = render(result)
    if os.path.isfile(page):
        with open(page, encoding="utf-8") as stream:
            text = stream.read()
        start, end = text.find(MARK_OPEN), text.find(MARK_CLOSE)
        if start < 0 or end < 0:
            raise SystemExit(f"no measured section markers in {page}: refusing to guess where "
                             f"the generated text belongs")
        text = text[:start] + section + text[end + len(MARK_CLOSE) + 1:]
        with open(page, "w", encoding="utf-8") as stream:
            stream.write(text)
    else:
        with open(page, "w", encoding="utf-8") as stream:
            stream.write(section)
    return report, page


# ---- the census: what the symbols-only switch would have to touch -----------------------------

# The names that only exist because a representation can be chosen, and the shapes of A's
# whole-file evidence. They are matched as AST NODES, never as text: a comment that says
# "variant" and a local list called `variants` are not the choice, and counting them would
# inflate the inventory's figure with prose.
MARKER_NAMES = ("variant", "SYMBOLIC", "symbolic", "DEFAULT_VARIANT")


def _marks(tree, knowledge=False):
    """Every place this module names the representation or builds A's whole-file evidence, as
    `(line, kind)` pairs: a name, an attribute, a keyword argument, or the literal reason.

    `fallback` is counted only under `knowledge/`: it names A's whole-file stand-in there, while
    a price fallback and a `fallback=` parameter elsewhere are other mechanisms with the same
    English word, and folding them into this figure would be a claim the census cannot make.
    """
    marks = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id in MARKER_NAMES:
            marks.append((node.lineno, node.id))
        elif isinstance(node, ast.Attribute) and node.attr in MARKER_NAMES:
            marks.append((node.lineno, "." + node.attr))
        elif isinstance(node, ast.Call):
            for keyword in node.keywords:
                if keyword.arg in MARKER_NAMES + ("fallback",):
                    marks.append((getattr(keyword.value, "lineno", node.lineno), keyword.arg + "="))
                if (keyword.arg == "kind" and isinstance(keyword.value, ast.Constant)
                        and keyword.value.value == "file"):
                    marks.append((keyword.value.lineno, 'kind="file"'))
        elif knowledge and isinstance(node, ast.Constant) and node.value == "fallback":
            marks.append((node.lineno, '"fallback"'))
        elif (knowledge and isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Constant)
              and node.slice.value in ("kind", "fallback")):
            marks.append((node.lineno, f'["{node.slice.value}"]'))
    return marks


def inventory(root=os.path.join(REPO, "tokeneconomizer")):
    """The line census the removal inventory quotes, read off the source by AST.

    Per file and per function: its span, how many of its lines name the representation or build a
    whole-file proof, across how many distinct statement lines, and which kinds they are. It
    measures where the choice lives; it decides nothing -- the inventory document says what is
    dead under one path and in which order it may go, and this is the figure that has to be
    recomputed to check that claim.
    """
    files = []
    for base, _dirs, names in sorted(os.walk(root)):
        for name in sorted(names):
            if name.endswith(".py"):
                files.append(_census_of(os.path.join(base, name)))
    return {"markers": list(MARKER_NAMES), "files": files,
            "totals": {"lines": sum(entry["lines"] for entry in files),
                       "marked_lines": sum(entry["marked_lines"] for entry in files),
                       "functions": sum(len(entry["functions"]) for entry in files)}}


def _census_of(path):
    """One file's census: its lines, the lines naming the representation, and the functions and
    classes those lines stand in."""
    with open(path, encoding="utf-8") as stream:
        source = stream.read()
    tree = ast.parse(source)
    text = source.splitlines()
    marks = _marks(tree, knowledge=os.sep + "knowledge" + os.sep in path)
    entries = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        first = min([node.lineno] + [decorator.lineno for decorator in
                                     getattr(node, "decorator_list", [])])
        inside = [(line, kind) for line, kind in marks if first <= line <= node.end_lineno]
        if not inside:
            continue
        entries.append({"symbol": node.name, "line": first,
                        "lines": node.end_lineno - first + 1,
                        "marked_lines": len({line for line, _kind in inside}),
                        "kinds": sorted({kind for _line, kind in inside})})
    return {"path": os.path.relpath(path, REPO), "lines": len(text),
            "marked_lines": len({line for line, _kind in marks}), "functions": entries}


def print_inventory(census, stream=None):
    """The census as the table the inventory document quotes."""
    stream = stream or sys.stdout
    print("lines carrying a representation marker, by file and function:", file=stream)
    for entry in census["files"]:
        if not entry["marked_lines"]:
            continue
        print(f"  {entry['path']}: {entry['marked_lines']} of {entry['lines']} lines", file=stream)
        for function in entry["functions"]:
            print(f"    {function['symbol']} (line {function['line']}, "
                  f"{function['lines']} lines): {function['marked_lines']} marked "
                  f"[{', '.join(function['kinds'])}]", file=stream)
    print(f"  total: {census['totals']['marked_lines']} marked lines in "
          f"{census['totals']['functions']} functions, of "
          f"{census['totals']['lines']} lines read", file=stream)
    return census


def print_cost(measured, stream=None):
    """The cost table: the two counters a reader can reproduce to the digit, then the machine's."""
    stream = stream or sys.stdout
    print(f"cost of preparing {measured['sessions']} sessions "
          f"(best of {measured['rounds']} rounds, fold plus render):", file=stream)
    print("  repr  parses  state bytes  wall ms  cpu ms  peak KiB", file=stream)
    for variant in STATES:
        row = measured["measured"][variant]
        print(f"  {variant}     {measured['parses'][variant]:>4}   "
              f"{measured['state_bytes'][variant]:>9}   {row['wall_ms']:>7}  "
              f"{row['cpu_ms']:>6}  {row['peak_kib']:>8}", file=stream)
    print(f"  captures on disk: {measured['captures_bytes']} bytes "
          f"(the same three times); process max RSS: {measured['max_rss_mib']} MiB", file=stream)
    print(f"  {measured['not_published']}", file=stream)
    return measured


def main(argv=None):
    """Print the measurement, or write the artefacts, with no model call and no network."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--fixture", default=FIXTURE,
                        help="the declared sessions to replay (default: the committed fixture)")
    parser.add_argument("--json", action="store_true", help="print the whole document as JSON")
    parser.add_argument("--out", help="write report.json and the rendered section to this dir")
    parser.add_argument("--publish", help="write the published page and report.json (the only "
                                         "writer of the committed artefacts)")
    parser.add_argument("--cost", action="store_true",
                        help="measure this machine's cost of preparing each representation")
    parser.add_argument("--rounds", type=int, default=3, help="rounds per representation for --cost")
    parser.add_argument("--inventory", action="store_true",
                        help="print the representation census the removal inventory quotes")
    args = parser.parse_args(argv)
    if args.inventory:
        print_inventory(inventory())
        return 0
    result = document(args.fixture, rounds=args.rounds, with_cost=args.cost)
    if args.cost:
        print_cost(result["cost"])
    if args.json:
        print(json.dumps(result, indent=1, ensure_ascii=False))
    elif args.publish:
        report, page = publish(result, os.path.abspath(args.publish))
        print(f"wrote {os.path.relpath(report, REPO)} and the measured section of "
              f"{os.path.relpath(page, REPO)}")
    elif args.out:
        os.makedirs(args.out, exist_ok=True)
        with open(os.path.join(args.out, "report.json"), "w", encoding="utf-8") as stream:
            json.dump(result, stream, indent=2, ensure_ascii=False)
        with open(os.path.join(args.out, "section.md"), "w", encoding="utf-8") as stream:
            stream.write(render(result))
        print(f"wrote {args.out}/report.json and {args.out}/section.md")
    else:
        print(render(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
