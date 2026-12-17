"""A Claude Code `Read` of part of a file, as Code Memory's evidence.

Measured on Claude Code 2.1.104 (PostToolUse on a read, payloads kept verbatim): the tool is
`Read`, the call id is `tool_use_id`, and `tool_response` is `{type: "text", file: {filePath,
content, numLines, startLine, totalLines}}` carrying the file's own raw text for the window --
no gutter, no footer. There is no `isError`: a failed read fires `PostToolUseFailure` with an
`error` string and no content at all, so a capture is only ever taken for a success.

Two traps the measurements settle: the *requested* `offset`/`limit` are not the window (Claude
clamped `offset=45, limit=100` down to 17 lines at EOF), and `totalLines` counts the trailing
empty line of a newline-terminated file (61 for a 60-line file) -- the same convention Pi's
footer uses, so the stored range needs no conversion.
"""
import hashlib
import json
from pathlib import Path

import pytest

from tokeneconomizer.code_memory.capture import load, session_dir
from tokeneconomizer.code_memory.observation import reads, records
from tests.test_live_hooks import env, repo  # noqa: F401

# The exactly six fields a contract proof carries, as spec #247 states them. This is the
# test's own literal, deliberately independent of any constant the product defines.
SIX_FIELDS = {"path", "symbol", "language", "grammar_version", "runtime_version", "sha256"}

SOURCE = ("import os\n"
          "\n"
          "\n"
          "def alpha(value):\n"
          "    return value + 1\n"
          "\n"
          "\n"
          "def beta(value):\n"
          "    total = value * 2\n"
          "    return total\n"
          "\n"
          "\n"
          "def gamma(value):\n"
          "    return value - 1\n")
EVERY = SOURCE.split("\n")            # 15 lines plus the empty one past the last newline


def claude_payload(root, first=1, lines=None, path="source.py", call_id="toolu_1",
                   content=None, offset=None, limit=None, **fields):
    """One measured PostToolUse payload for a read of that window.

    `first`/`lines` are what Claude reports it returned; `offset`/`limit` are what the model
    asked for, and are kept apart on purpose -- only the former is the window. `fields` override
    the `file` object's own keys, for the shapes a result can be malformed in.
    """
    data = Path(root, path).read_bytes()
    every = data.decode("utf-8").split("\n")
    lines = len(every) - first + 1 if lines is None else lines
    body = "\n".join(every[first - 1:first - 1 + lines])
    file = {"filePath": str(Path(root) / path), "content": body if content is None else content,
            "numLines": lines, "startLine": first, "totalLines": len(every)}
    file.update(fields)
    tool_input = {"file_path": str(Path(root) / path)}
    if offset is not None:
        tool_input["offset"] = offset
    if limit is not None:
        tool_input["limit"] = limit
    return {"hook_event_name": "PostToolUse", "session_id": "s1", "tool_name": "Read",
            "tool_use_id": call_id, "tool_input": tool_input,
            "tool_response": {"type": "text", "file": file}}


def capture(tmp_path, root, payload, scope=None):
    """What the PostToolUse hook writes for one Claude read; returns the session's captures."""
    from types import SimpleNamespace
    from tokeneconomizer.code_memory.capture import record
    from tokeneconomizer.plugin.store import Store
    store = Store(str(tmp_path / "state"))
    record(store, "s1", SimpleNamespace(repo=SimpleNamespace(root=str(root))), payload,
           scope=scope, host="claude")
    return session_dir(store, "s1")


def captured(tmp_path, root, first, lines, **kwargs):
    """The captures stored for one read of that window, as the fold loads them."""
    return load(capture(tmp_path, root, claude_payload(root, first, lines, **kwargs)))


# ---- the read-time capture -------------------------------------------------------------------

def test_a_claude_read_is_captured_from_its_own_file_payload(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    (root / "source.py").write_text(SOURCE)
    payload = claude_payload(root, first=8, lines=3)
    assert capture(tmp_path, root, payload)
    data = SOURCE.encode("utf-8")
    (entry,) = load(capture(tmp_path, root, payload)).values()
    assert entry["offset"] == 8 and entry["lines"] == 3 and entry["total_lines"] == 15
    assert entry["version"] == hashlib.sha256(data).hexdigest()
    assert entry["result"] == hashlib.sha256(
        payload["tool_response"]["file"]["content"].encode("utf-8")).hexdigest()
    assert sorted(entry["symbols"]) == ["beta"]


def test_the_requested_window_is_never_the_captured_one(tmp_path):
    """Claude clamped `offset=45, limit=100` to 17 lines at EOF: the arguments are a request,
    `startLine`/`numLines` are the read."""
    root = tmp_path / "repo"
    root.mkdir()
    (root / "source.py").write_text(SOURCE)
    (entry,) = captured(tmp_path, root, 1, 15, offset=45, limit=100).values()
    assert (entry["offset"], entry["lines"]) == (1, 15)
    # a whole-file read states startLine 1 and totalLines, which is the file's own split count
    (whole,) = captured(tmp_path / "whole", root, 1, None).values()
    assert (whole["offset"], whole["lines"], whole["total_lines"]) == (1, 15, 15)
    assert whole["symbols"] == {}, "a read that covered the file keeps the file contract"


@pytest.mark.parametrize("fields", [
    {"content": "def beta(value):\n"},          # fewer lines than it claims
    {"content": "    return total\n"},          # not where it says it starts
    {"startLine": 8, "content": "wrong\n"},     # a window the file does not hold
    {"startLine": 15, "numLines": 3},           # runs off the end of the file
    {"startLine": 0},                           # no line 0
    {"numLines": 0},                            # no line at all
    {"totalLines": 14},                         # a total that is not the file's
    {"startLine": "8"},                         # not a number
    {"numLines": None},                         # no count stated
    {"filePath": "/somewhere/else.py"},         # another file than the call named
    {"content": "garbled \ufffd bytes"},         # lossy text
])
def test_a_claude_window_the_file_does_not_confirm_is_never_captured(tmp_path, fields):
    root = tmp_path / "repo"
    root.mkdir()
    (root / "source.py").write_text(SOURCE)
    assert captured(tmp_path, root, 8, 3, **fields) == {}


def test_a_failed_claude_read_is_not_a_payload_to_capture(tmp_path):
    """A failed read fires PostToolUseFailure: no `tool_response`, no content, no `isError`.
    Anything that is not a successful read payload captures nothing."""
    root = tmp_path / "repo"
    root.mkdir()
    (root / "source.py").write_text(SOURCE)
    failed = {"hook_event_name": "PostToolUseFailure", "session_id": "s1", "tool_name": "Read",
              "tool_use_id": "toolu_1", "tool_input": {"file_path": str(root / "source.py")},
              "error": "File does not exist.", "is_interrupt": False}
    assert load(capture(tmp_path, root, failed)) == {}
    empty = claude_payload(root, 8, 3)
    empty["tool_response"] = {}
    assert load(capture(tmp_path / "b", root, empty)) == {}
    other = claude_payload(root, 8, 3)
    other["tool_name"] = "read"
    assert load(capture(tmp_path / "c", root, other)) == {}


def test_a_claude_read_outside_the_attested_scope_is_never_captured(tmp_path):
    from tokeneconomizer.code_memory.provenance import Scope
    root, outside = tmp_path / "repo", tmp_path / "elsewhere"
    root.mkdir()
    outside.mkdir()
    (root / "source.py").write_text(SOURCE)
    (outside / "source.py").write_text(SOURCE)
    payload = claude_payload(outside, 8, 3, path="source.py")
    assert load(capture(tmp_path, root, payload, scope=Scope(root))) == {}


# ---- the fold --------------------------------------------------------------------------------

def claude_transcript(path, root, window, path_in_repo="source.py", total=None, gutter=True,
                      hook_text=None, visible_lines=None):
    """A Claude transcript entry pair for one read: the call, then the result block whose visible
    text is Claude's `%6d→line` gutter rendering, and `toolUseResult.file` -- the tool's own
    record -- beside it.

    `visible_lines` renders fewer lines than the tool returned, which is what a truncated
    rendering of a whole-file result looks like: the record stays whole, the model saw a part.
    """
    first, lines = window
    every = SOURCE.split("\n")
    content = "\n".join(every[first - 1:first - 1 + lines])
    shown = lines if visible_lines is None else visible_lines
    visible = "\n".join(f"{i:6d}→{line}"
                        for i, line in enumerate(every[first - 1:first - 1 + shown], first))
    if hook_text:
        visible += "\n" + hook_text
    asked = {"file_path": str(Path(root) / path_in_repo)}
    if (first, lines) != (1, len(every)):       # a whole-file read names no window at all
        asked.update({"offset": first, "limit": lines})
    events = [
        {"type": "user", "message": {"role": "user",
                                     "content": "read the part that matters"}},
        {"type": "assistant", "message": {"content": [
            {"type": "tool_use", "id": "toolu_1", "name": "Read", "input": asked}]}},
        {"type": "user", "toolUseResult": {"type": "text", "file": {
            "filePath": str(Path(root) / path_in_repo), "content": content,
            "numLines": lines, "startLine": first,
            "totalLines": len(every) if total is None else total}},
         "message": {"content": [{"type": "tool_result", "tool_use_id": "toolu_1",
                                  "content": visible if gutter else content}]}},
    ]
    Path(path).write_text("\n".join(json.dumps(e) for e in events))
    return path


def claude_reads(tmp_path, root, window, captures=None, **kwargs):
    path = claude_transcript(tmp_path / f"c{len(list(tmp_path.iterdir()))}.jsonl", root, window,
                             **kwargs)
    return reads(records(path, "claude"), root, host="claude", captures=captures)


def test_a_captured_claude_read_is_an_observation_of_its_window(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    (root / "source.py").write_text(SOURCE)
    assert claude_reads(tmp_path, root, (8, 3)) == []
    captures = capture(tmp_path, root, claude_payload(root, 8, 3))
    (_position, read), = claude_reads(tmp_path, root, (8, 3), captures)
    record = read["record"]
    assert record["partial"] is True
    assert record["observed"] == {"reads": [{"offset": 8, "lines": 3}], "total_lines": 15}
    assert record["content"] == "def beta(value):\n    total = value * 2\n    return total"
    assert record["version"] == hashlib.sha256(SOURCE.encode("utf-8")).hexdigest()
    assert sorted(record["symbols"]) == ["beta"]


def test_a_claude_window_the_transcript_no_longer_states_is_refused(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    (root / "source.py").write_text(SOURCE)
    captures = capture(tmp_path, root, claude_payload(root, 8, 3))
    for window in ((7, 3), (8, 2), (1, 3)):
        assert claude_reads(tmp_path, root, window, captures) == []


def test_hook_added_text_never_reaches_a_claude_observation(tmp_path):
    """The rendered tool_result is not the record: `toolUseResult.file.content` is."""
    root = tmp_path / "repo"
    root.mkdir()
    (root / "source.py").write_text(SOURCE)
    captures = capture(tmp_path, root, claude_payload(root, 8, 3))
    injected = "Relevant Code Memory: alpha takes a value"
    (_position, read), = claude_reads(tmp_path, root, (8, 3), captures, hook_text=injected)
    assert injected not in json.dumps(read)
    assert read["record"]["content"] == "def beta(value):\n    total = value * 2\n    return total"


def test_a_claude_complete_read_keeps_its_file_proof(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    (root / "source.py").write_text(SOURCE)
    for captures in (None, capture(tmp_path, root, claude_payload(root, 1, 15))):
        (_position, read), = claude_reads(tmp_path, root, (1, 15), captures)
        assert read["record"]["proof"] == {
            "path": "source.py", "sha256": hashlib.sha256(SOURCE.encode("utf-8")).hexdigest()}
        assert read["record"].get("partial") is None


def test_a_truncated_rendering_never_upgrades_to_a_whole_file_proof(tmp_path):
    """The capture is taken from `tool_response.file`, which the hook sees; the rendered
    `tool_result` is a transcript-side fact the hook never observes. So no capture can attest
    what the model was shown: a whole file returned to the tool but rendered truncated yields no
    evidence at all, rather than upgrading to Code Memory's strongest claim.

    Reproduces the regression the #108 merge introduced, when `_visible_complete` stopped being a
    precondition of every whole-file proof and became a condition of only the capture-free path.
    """
    root = tmp_path / "repo"
    root.mkdir()
    (root / "source.py").write_text(SOURCE)
    captures = capture(tmp_path, root, claude_payload(root, 1, 15))
    # The model was shown every line: the file proof a whole-file read always had.
    (_position, read), = claude_reads(tmp_path, root, (1, 15), captures)
    assert read["record"]["proof"] == {
        "path": "source.py", "sha256": hashlib.sha256(SOURCE.encode("utf-8")).hexdigest()}
    assert read["record"].get("partial") is None
    # The same record, rendered as 3 of its 15 lines: nothing is proved, by the capture or not.
    assert claude_reads(tmp_path, root, (1, 15), captures, visible_lines=3) == []


# ---- through the hook, and into the digest ---------------------------------------------------

def test_the_claude_hook_captures_a_read_at_the_instant_it_returns(tmp_path):
    from tests.test_live_hooks import call
    from tokeneconomizer.plugin.context import LiveContext
    from tokeneconomizer.plugin.hosts import ClaudeCode
    root = tmp_path / "repo"
    (root / ".git").mkdir(parents=True)
    (root / ".git" / "HEAD").write_text("ref: refs/heads/main\n")
    (root / "source.py").write_text(SOURCE)
    env = {"TOKENECONOMIZER_HOME": str(tmp_path / "home"), "TE_CODE_MEMORY": "on",
           "TE_MICROSKILLS": "off", "TE_LOOPGUARD": "off", "TE_TOOLPRUNE": "off",
           "PATH": ""}
    payload = claude_payload(root, 8, 3)
    call(env, dict(payload, session_id="s1", cwd=str(root)), "claude")
    ctx = LiveContext.build(ClaudeCode(), str(root), env)
    (entry,) = load(session_dir(ctx.store, "s1")).values()
    assert (entry["offset"], entry["lines"], entry["total_lines"]) == (8, 3, 15)
    assert sorted(entry["symbols"]) == ["beta"]


def test_a_captured_claude_window_reaches_the_digest_and_is_admitted(tmp_path):
    from tokeneconomizer.code_memory.stage import CodeMemory
    root = tmp_path / "repo"
    root.mkdir()
    (root / "source.py").write_text(SOURCE)
    captures = capture(tmp_path, root, claude_payload(root, 8, 3))
    path = claude_transcript(tmp_path / "session.jsonl", root, (8, 3))
    stage = CodeMemory("repo")
    stage.workspace, stage.host = root, "claude"
    stage.update(path, iid="s0", observed_transcript=path, captures=captures)
    candidate = {"id": "beta-total", "claim": "Beta doubles and returns the total",
                 "injection": "beta doubles its argument",
                 "sources": [{"ref": "s0/0.0", "symbol": "beta"}],
                 "detector": {"kind": "proof"}}
    assert stage._admit(candidate) == (True, "admitted")
    (fact,) = stage.facts.values()
    proof, = fact.spec["proof"]
    assert set(proof) == SIX_FIELDS
    assert proof["symbol"] == "beta"
    # a declaration the window did not cross proves nothing, and no file proof stands in
    assert stage._admit(dict(candidate, id="other", sources=[{"ref": "s0/0.0",
                                                              "symbol": "gamma"}])) \
        == (False, "symbol-not-observed")
    # the code changed after the read is never re-attributed
    ours = tmp_path / "ours"
    ours.mkdir()
    stage2 = CodeMemory("repo")
    stage2.workspace, stage2.host = ours, "claude"
    (ours / "source.py").write_text(SOURCE)
    captures2 = capture(ours, ours, claude_payload(ours, 8, 3))
    path2 = claude_transcript(ours / "session.jsonl", ours, (8, 3))
    (ours / "source.py").write_text(SOURCE.replace("total = value * 2", "total = value * 9"))
    stage2.update(path2, iid="s0", observed_transcript=path2, captures=captures2)
    assert stage2._admit(candidate) == (False, "stale-proof")
