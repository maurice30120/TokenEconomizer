"""A Copilot CLI `view` of part of a file, as Code Memory's evidence.

Measured on Copilot CLI 1.0.119 (postToolUse on a read, payload kept verbatim): the tool is
`view` -- not `Read` -- the call id is `toolCallId`, and the payload carries `toolArgs.path` with
an optional `toolArgs.view_range: [firstLine, lastLine]` (both 1-based, both **inclusive**), and
`toolResult: {resultType: "success", textResultForLlm: <raw text>}`. The plugin's Copilot adapter
has no `prepare`, so the controller sees those native keys; the snake_case spelling its own
readers use is accepted too, and two spellings that disagree name nothing.

The result states no line count at all, so the window is recomputed from the returned text
against the file's bytes, anchored at `view_range[0]` -- never at `view_range[1]`, which is a
request Copilot clamps (`[45, 144]` came back as 17 lines at EOF).
"""
import hashlib
import json
from pathlib import Path

import pytest

from tokeneconomizer.code_memory.capture import load, session_dir
from tokeneconomizer.code_memory.observation import reads, records
from tests.test_live_hooks import call, env, repo  # noqa: F401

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
EVERY = SOURCE.split("\n")


def window_text(root, first, lines, path="source.py", data=None):
    """The text Copilot returns for those lines: the file's own, joined, no gutter."""
    data = Path(root, path).read_bytes() if data is None else data
    every = data.decode("utf-8").split("\n")
    return "\n".join(every[first - 1:first - 1 + lines])


def copilot_payload(root, first=1, lines=None, path="source.py", call_id="call_1",
                    text=None, view_range=None, result_type="success", **fields):
    """One measured postToolUse payload for a read of that window."""
    every = Path(root, path).read_text(encoding="utf-8").split("\n")
    lines = len(every) - first + 1 if lines is None else lines
    args = {"path": str(Path(root) / path)}
    if view_range is not None or (first, lines) != (1, len(every)):
        args["view_range"] = view_range if view_range is not None else [first, first + lines - 1]
    result = {"resultType": result_type,
              "textResultForLlm": window_text(root, first, lines, path) if text is None
              else text}
    payload = {"hook_event_name": "PostToolUse", "sessionId": "s1", "cwd": str(root),
               "toolCallId": call_id, "toolName": "view", "toolArgs": args,
               "toolResult": result}
    payload.update(fields)
    return payload


def capture(tmp_path, root, payload, scope=None):
    """What the post-tool hook writes for one Copilot read; returns the session's captures."""
    from types import SimpleNamespace
    from tokeneconomizer.code_memory.capture import record
    from tokeneconomizer.plugin.store import Store
    store = Store(str(tmp_path / "state"))
    record(store, "s1", SimpleNamespace(repo=SimpleNamespace(root=str(root))), payload,
           scope=scope, host="copilot")
    return session_dir(store, "s1")


def captured(tmp_path, root, first=1, lines=None, **kwargs):
    return load(capture(tmp_path, root, copilot_payload(root, first, lines, **kwargs)))


# ---- the read-time capture -------------------------------------------------------------------

def test_a_copilot_view_is_captured_from_the_text_it_returned(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    (root / "source.py").write_text(SOURCE)
    payload = copilot_payload(root, 8, 3)
    assert payload["toolName"] == "view" and payload["toolArgs"]["view_range"] == [8, 10]
    (entry,) = load(capture(tmp_path, root, payload)).values()
    assert (entry["offset"], entry["lines"], entry["total_lines"]) == (8, 3, 15)
    assert entry["version"] == hashlib.sha256(SOURCE.encode("utf-8")).hexdigest()
    assert entry["result"] == hashlib.sha256(
        payload["toolResult"]["textResultForLlm"].encode("utf-8")).hexdigest()
    assert sorted(entry["symbols"]) == ["beta"]


def test_the_window_comes_from_the_text_not_from_the_requested_range(tmp_path):
    """`view_range: [45, 144]` over a file of 15 lines came back as the last 11 lines: the end of
    the range is a request, the start is the anchor, and the text decides the rest."""
    root = tmp_path / "repo"
    root.mkdir()
    (root / "source.py").write_text(SOURCE)
    (entry,) = captured(tmp_path, root, 5, 99, view_range=[5, 144]).values()
    assert (entry["offset"], entry["lines"], entry["total_lines"]) == (5, 11, 15)
    # a whole-file read names no range at all
    (whole,) = captured(tmp_path / "whole", root).values()
    assert (whole["offset"], whole["lines"], whole["total_lines"]) == (1, 15, 15)
    assert whole["symbols"] == {}, "a read that covered the file keeps the file contract"


def test_the_repo_s_own_snake_case_spelling_is_read_too(tmp_path):
    """The adapter has no `prepare`, so the controller sees Copilot's native keys; the plugin's
    own readers and fixtures use snake_case. Both name the same record."""
    root = tmp_path / "repo"
    root.mkdir()
    (root / "source.py").write_text(SOURCE)
    payload = {"hook_event_name": "PostToolUse", "session_id": "s1", "cwd": str(root),
               "tool_call_id": "call_1", "tool_name": "view",
               "tool_input": {"path": str(root / "source.py"), "view_range": [8, 10]},
               "tool_result": {"result_type": "success",
                               "text_result_for_llm": window_text(root, 8, 3)}}
    (entry,) = load(capture(tmp_path, root, payload)).values()
    assert (entry["offset"], entry["lines"]) == (8, 3)
    # and two spellings that disagree name nothing
    conflicting = dict(payload, tool_name="Read")
    assert load(capture(tmp_path / "b", root, conflicting)) == {}


@pytest.mark.parametrize("fields", [
    {"text": "def beta(value):\n"},                    # not the file's text for that window
    {"text": "    return total\n"},                    # starts somewhere else
    {"view_range": [9, 10]},                           # anchored one line past its text
    {"view_range": [0, 10]},                           # no line 0
    {"view_range": [8]},                               # not a range
    {"view_range": ["8", 10]},                         # not line numbers
    {"view_range": [8, 10], "text": "x\ny\nz"},        # a range and a text that disagree
    {"result_type": "failure"},                        # not a success (failure value unmeasured)
    {"text": "garbled \ufffd bytes"},                   # lossy text
])
def test_a_copilot_window_the_file_does_not_confirm_is_never_captured(tmp_path, fields):
    root = tmp_path / "repo"
    root.mkdir()
    (root / "source.py").write_text(SOURCE)
    assert captured(tmp_path, root, 8, 3, **fields) == {}


def test_a_copilot_read_outside_the_attested_scope_is_never_captured(tmp_path):
    from tokeneconomizer.code_memory.provenance import Scope
    root, outside = tmp_path / "repo", tmp_path / "elsewhere"
    root.mkdir()
    outside.mkdir()
    (root / "source.py").write_text(SOURCE)
    (outside / "source.py").write_text(SOURCE)
    assert load(capture(tmp_path, root, copilot_payload(outside, 8, 3), scope=Scope(root))) == {}


# ---- the fold --------------------------------------------------------------------------------

def copilot_log(path, root, first=8, lines=3, version="1.0.105", success=True, text=None,
                view_range=None, telemetry=True):
    """A Copilot session log holding one `view` call and its result, as the reader expects."""
    every = SOURCE.split("\n")
    args = {"path": str(Path(root) / "source.py")}
    if view_range is not None or (first, lines) != (1, len(every)):
        args["view_range"] = view_range if view_range is not None else [first, first + lines - 1]
    body = window_text(root, first, lines) if text is None else text
    complete = {"type": "tool.execution_complete",
                "data": {"toolCallId": "call_1", "success": success,
                         "result": {"content": body}}}
    if telemetry:
        complete["data"]["toolTelemetry"] = {
            "properties": {"viewType": "file", "command": "view",
                           "inputs": json.dumps(["path", "command"]), "options":
                           json.dumps({"truncateBasedOn": "tokenCount",
                                       "truncateStyle": "middle"})},
            "metrics": {"resultLength": len(body.encode("utf-16-le")) // 2,
                        "resultForLlmLength": len(body.encode("utf-16-le")) // 2}}
    events = [{"type": "session.start", "data": {"copilotVersion": version,
                                                 "context": {"cwd": str(root)}}},
              {"type": "user.message", "data": {"content": "read the part that matters"}},
              {"type": "tool.execution_start",
               "data": {"toolCallId": "call_1", "toolName": "view", "arguments": args}},
              complete]
    Path(path).write_text("\n".join(json.dumps(e) for e in events))
    return path


def copilot_reads(tmp_path, root, captures=None, **kwargs):
    path = copilot_log(tmp_path / f"log{len(list(tmp_path.iterdir()))}.jsonl", root, **kwargs)
    return reads(records(path, "copilot"), root, host="copilot", captures=captures)


def test_a_captured_copilot_view_is_an_observation_of_its_window(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    (root / "source.py").write_text(SOURCE)
    assert copilot_reads(tmp_path, root) == []
    captures = capture(tmp_path, root, copilot_payload(root, 8, 3))
    (_position, read), = copilot_reads(tmp_path, root, captures)
    record = read["record"]
    assert record["partial"] is True
    assert record["observed"] == {"reads": [{"offset": 8, "lines": 3}], "total_lines": 15}
    assert record["content"] == "def beta(value):\n    total = value * 2\n    return total"
    assert sorted(record["symbols"]) == ["beta"]


def test_a_copilot_window_the_log_no_longer_states_is_refused(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    (root / "source.py").write_text(SOURCE)
    captures = capture(tmp_path, root, copilot_payload(root, 8, 3))
    assert copilot_reads(tmp_path, root, captures, first=7) == []
    assert copilot_reads(tmp_path, root, captures, first=8, lines=2) == []
    assert copilot_reads(tmp_path, root, captures, success=False) == []


def test_a_copilot_complete_view_keeps_its_file_proof(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    (root / "source.py").write_text(SOURCE)
    for captures in (None, capture(tmp_path, root, copilot_payload(root))):
        (_position, read), = copilot_reads(tmp_path, root, captures, first=1, lines=15)
        assert read["record"]["proof"] == {
            "path": "source.py", "sha256": hashlib.sha256(SOURCE.encode("utf-8")).hexdigest()}
        assert read["record"].get("partial") is None


# ---- through the hook, and into the digest ---------------------------------------------------

def test_the_copilot_hook_captures_a_view_at_the_instant_it_returns(tmp_path, env):
    from tokeneconomizer.plugin.context import LiveContext
    from tokeneconomizer.plugin.hosts import Copilot
    root = tmp_path / "repo"
    (root / ".git").mkdir(parents=True)
    (root / ".git" / "HEAD").write_text("ref: refs/heads/main\n")
    (root / "source.py").write_text(SOURCE)
    enabled = dict(env, TE_CODE_MEMORY="on", TE_MICROSKILLS="off", TE_LOOPGUARD="off",
                   TE_TOOLPRUNE="off")
    payload = copilot_payload(root, 8, 3, cwd=str(root))
    # the probe's payload names the session `sessionId`; the adapter reads `session_id`
    call(enabled, dict(payload, session_id="s1"), "copilot")
    ctx = LiveContext.build(Copilot(), str(root), enabled)
    (entry,) = load(session_dir(ctx.store, "s1")).values()
    assert (entry["offset"], entry["lines"], entry["total_lines"]) == (8, 3, 15)
    assert sorted(entry["symbols"]) == ["beta"]


def test_a_captured_copilot_window_reaches_the_digest_and_is_admitted(tmp_path):
    from tokeneconomizer.code_memory.stage import CodeMemory
    root = tmp_path / "repo"
    root.mkdir()
    (root / "source.py").write_text(SOURCE)
    captures = capture(tmp_path, root, copilot_payload(root, 8, 3))
    path = copilot_log(tmp_path / "log.jsonl", root)
    stage = CodeMemory("repo")
    stage.workspace, stage.host = root, "copilot"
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
    assert stage._admit(dict(candidate, id="other", sources=[{"ref": "s0/0.0",
                                                              "symbol": "alpha"}])) \
        == (False, "symbol-not-observed")
