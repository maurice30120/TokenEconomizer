"""A Vibe read that returns part of a file, as Code Memory's evidence.

The read-time capture (`code_memory/capture.py`) pins the window against the file's own bytes when
the call returns; this file is what the rest of the lane does with it: the hook takes the
capture, the fold accepts it only when the transcript's structured result still agrees, and the
digest admits a proposal grounded on a declaration the captured window crossed -- or refuses it,
cleanly and without evidence, on every disagreement.

Measured on Vibe 3.2.1: the hook's `post_tool` payload carries the tool's own structured result
under `tool_output` (the host copies it to `tool_response`), the file is named `file_path` in the
input while the log keeps `path`, success is `tool_status`, the call id is `tool_call_id`, and
`offset` is zero-based.
"""
import hashlib
import itertools
import json
from pathlib import Path

import pytest

from fixtures import unified_session
from tokeneconomizer.code_memory.capture import load, session_dir
from tokeneconomizer.code_memory.observation import reads, records
from tests.test_live_hooks import call, env, repo, store_for  # noqa: F401

# The exactly six fields a contract proof carries, as spec #247 states them. This is the
# test's own literal, deliberately independent of any constant the product defines.
SIX_FIELDS = {"path", "symbol", "language", "grammar_version", "runtime_version", "sha256"}

# A file big enough that reading one function is a targeted read: three declarations, and the
# one in the middle is the only one the captured window covers.
SOURCE = ("import os\n"
          "\n"
          "\n"
          "def alpha(value):\n"
          "    \"\"\"First.\"\"\"\n"
          "    return value + 1\n"
          "\n"
          "\n"
          "def beta(value):\n"
          "    \"\"\"Second, and the one the read below covers.\"\"\"\n"
          "    total = value * 2\n"
          "    return total\n"
          "\n"
          "\n"
          "def gamma(value):\n"
          "    \"\"\"Third.\"\"\"\n"
          "    return value - 1\n")


def read_result(root, offset, lines, path="source.py", data=None, **fields):
    """The structured result Vibe 3.2.1's `file_system.read_file` returns for that window:
    the file's own bytes, each returned line keeping its terminating newline (measured)."""
    data = Path(root, path).read_bytes() if data is None else data
    every = data.decode("utf-8").split("\n")
    body = "\n".join(every[offset:offset + lines])
    content = body + "\n" if offset + lines < len(every) else body
    structured = {"content": content, "path": str(Path(root) / path), "offset": offset,
                  "lines_read": lines, "file_size_bytes": len(data),
                  "returned_bytes": len(content.encode("utf-8")), "was_truncated": False}
    structured.update(fields)
    return structured


def read_effect(call_id, root, offset, lines, path="source.py", data=None, **fields):
    """One settled read in a unified session's projection: the tool's own structured result."""
    return {"type": "effect", "toolCallId": call_id,
            "detail": {"kind": "tool", "toolName": "file_system.read_file",
                       "input": {"path": path, "offset": offset, "limit": lines}},
            "state": {"status": "completed",
                      "output": {"type": "success", "content": [],
                                 "structured_content": read_result(root, offset, lines, path,
                                                                   data, **fields)}}}


def message(role, content, **fields):
    return {"message": dict(role=role, content=content, **fields)}


def session_entries(root, call_id, offset, lines, path="source.py", data=None,
                    rendered=None, **fields):
    """A one-prompt session whose only call read that window. `rendered` is the text a hook
    appended to the tool result the model saw: the rendered record, never the tool's record."""
    parts = [{"type": "text", "text": rendered}] if rendered else [{"type": "text", "text": ""}]
    return [message("user", [{"type": "text", "text": "read the part that matters"}]),
            message("assistant", [{"type": "tool_call", "id": call_id, "name": "read_file",
                                   "arguments": {"raw": json.dumps({"path": path})}}]),
            message("tool", parts, tool_call_id=call_id, outcome="success")]


_SESSIONS = itertools.count()


def vibe_reads(tmp_path, root, entries, effects, captures=None, scope=None):
    """The reads one unified session yields; each call writes its own session directory."""
    session = unified_session(tmp_path / f"session{next(_SESSIONS)}", entries, effects)
    return reads(records(session, host="vibe"), root, host="vibe", captures=captures,
                 scope=scope)


def capture_through_the_hook(env, root, sid, native):
    """The production path for one Vibe read: `hook.main --host vibe`, prepared by the host."""
    return call(env, dict(native, hook_event_name="post_tool", session_id=sid), "vibe")


def vibe_ctx(env, root):
    from tokeneconomizer.plugin.context import LiveContext
    from tokeneconomizer.plugin.hosts import Vibe
    return LiveContext.build(Vibe(), str(root), env)


# ---- the hook takes a capture for Vibe, as it does for Pi ------------------------------------

def test_the_vibe_hook_captures_a_read_at_the_instant_it_returns(tmp_path, env, repo):
    """The controller's read-time gate now names every measured lane: a Vibe read is captured
    through the production dispatcher, from the tool's structured result."""
    data = SOURCE.encode("utf-8")
    Path(repo, "source.py").write_bytes(data)
    ctx = vibe_ctx(env, repo)
    native = {"cwd": str(repo), "tool_name": "file_system.read_file", "tool_call_id": "call_1",
              "tool_input": {"file_path": str(Path(repo) / "source.py"), "offset": 8, "limit": 3},
              "tool_status": "success",
              "tool_output": read_result(repo, 8, 3, data=data)}
    capture_through_the_hook(dict(env, TE_CODE_MEMORY="on"), repo, "s1", native)
    captured = load(session_dir(ctx.store, "s1"))
    assert sorted(captured) == ["call_1"]
    assert captured["call_1"]["offset"] == 9 and captured["call_1"]["lines"] == 3
    assert captured["call_1"]["version"] == hashlib.sha256(data).hexdigest()
    assert sorted(captured["call_1"]["symbols"]) == ["beta"]


def test_a_code_memory_off_vibe_session_pays_for_no_capture(tmp_path, env, repo):
    Path(repo, "source.py").write_text(SOURCE)
    ctx = vibe_ctx(env, repo)
    native = {"cwd": str(repo), "tool_name": "file_system.read_file", "tool_call_id": "call_1",
              "tool_input": {"file_path": str(Path(repo) / "source.py"), "offset": 8, "limit": 3},
              "tool_status": "success", "tool_output": read_result(repo, 8, 3)}
    call(dict(env, TE_CODE_MEMORY="off"), dict(native, hook_event_name="post_tool",
                                             session_id="s1"), "vibe")
    assert load(session_dir(ctx.store, "s1")) == {}


# ---- the fold accepts it only when the transcript still agrees -------------------------------

def captured(tmp_path, root, offset=0, lines=1, path="source.py", call_id="call_1", data=None,
             scope=None, structured=None, tool_input=None, tool="file_system.read_file",
             status="success", **fields):
    """The capture the read-time hook writes for one Vibe read; returns its directory.

    `root` is the checkout the reading session runs in; `path` is what the read named, which may
    be another attested root, and then the capture records that root (as the hook does).
    `structured`, `tool_input`, `tool` and `status` override the payload itself, for the shapes
    a result can be malformed in; `fields` override the structured result's own keys."""
    from types import SimpleNamespace
    from tokeneconomizer.code_memory.capture import record
    from tokeneconomizer.plugin.hosts import Vibe
    from tokeneconomizer.plugin.store import Store
    store = Store(str(tmp_path / "state"))
    if structured is None:
        structured = read_result(root, offset, lines, path, data, **fields)
    native = {"hook_event_name": "post_tool", "session_id": "s1", "tool_name": tool,
              "tool_call_id": call_id,
              "tool_input": tool_input if tool_input is not None else
              {"file_path": str(Path(root) / path), "offset": offset, "limit": lines},
              "tool_status": status, "tool_output": structured}
    record(store, "s1", SimpleNamespace(repo=SimpleNamespace(root=str(root))),
           Vibe().prepare(native, {}), scope=scope, host="vibe")
    return session_dir(store, "s1")


def test_a_captured_partial_read_is_an_observation_of_the_lines_it_returned(tmp_path):
    """The targeted read of one function in a large file: the window arrives as a partial
    observation carrying the proofs computed at read time, and never the rest of the file."""
    root = tmp_path / "repo"
    root.mkdir()
    (root / "source.py").write_text(SOURCE)
    entries = session_entries(root, "call_1", 8, 4)
    effects = [read_effect("call_1", root, 8, 4)]
    assert vibe_reads(tmp_path, root, entries, effects) == []
    captures = captured(tmp_path, root, 8, 4)
    (_position, read), = vibe_reads(tmp_path, root, entries, effects, captures)
    assert read["path"] == "source.py"
    record = read["record"]
    assert "proof" not in record and record["partial"] is True
    # Vibe's offset is zero-based, so line 9 of the file is the first line returned
    assert record["observed"] == {"reads": [{"offset": 9, "lines": 4}], "total_lines": 17}
    assert record["content"] == "def beta(value):\n    \"\"\"Second, and the one the read below " \
                               "covers.\"\"\"\n    total = value * 2\n    return total\n"
    assert record["version"] == hashlib.sha256(SOURCE.encode("utf-8")).hexdigest()
    assert sorted(record["symbols"]) == ["beta"]
    assert set(record["symbols"]["beta"]) == SIX_FIELDS
    assert record["symbols"]["beta"]["symbol"] == "beta"
    # the declarations the read did not cross are not presented as observed
    assert "def alpha" not in record["content"] and "def gamma" not in record["content"]


def test_a_partial_read_the_fold_has_no_capture_for_is_no_observation(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    (root / "source.py").write_text(SOURCE)
    entries = session_entries(root, "call_1", 8, 4)
    effects = [read_effect("call_1", root, 8, 4)]
    assert vibe_reads(tmp_path, root, entries, effects) == []
    assert vibe_reads(tmp_path, root, entries, effects,
                      captures=tmp_path / "missing") == []


def test_a_capture_never_proves_a_read_the_transcript_does_not_match(tmp_path):
    """The capture is the read-time record and the transcript is the session's: they prove the
    read only when the result text is the one that was fingerprinted AND the range the result
    states is the captured one. Either disagreement is no observation at all."""
    root = tmp_path / "repo"
    root.mkdir()
    (root / "source.py").write_text(SOURCE)
    captures = captured(tmp_path, root, 8, 4)
    # the same call, but the transcript's structured result now says other lines ran
    for offset, lines in ((8, 3), (9, 4), (0, 4)):
        entries = session_entries(root, "call_1", offset, lines)
        effects = [read_effect("call_1", root, offset, lines)]
        assert vibe_reads(tmp_path, root, entries, effects, captures) == []
    # and the same range, but the transcript's text is not the one the capture fingerprinted
    effects = [read_effect("call_1", root, 8, 4)]
    effects[0]["state"]["output"]["structured_content"]["content"] = "rewritten bytes\n"
    assert vibe_reads(tmp_path, root, session_entries(root, "call_1", 8, 4), effects,
                      captures) == []


def test_a_read_in_another_attested_root_keeps_the_root_it_was_proved_against(tmp_path):
    """A capture was taken in one checkout: that root is the one it proves, and the fold is
    given it. A capture whose root this session does not attest proves nothing."""
    from tokeneconomizer.code_memory.provenance import Scope
    root, other = tmp_path / "repo", tmp_path / "worktree"
    root.mkdir()
    other.mkdir()
    (root / "source.py").write_text(SOURCE)
    (other / "source.py").write_text(SOURCE.replace("value * 2", "value * 3"))
    from tokeneconomizer.code_memory.provenance import Scope as _Scope
    captures = captured(tmp_path, root, 8, 4, path=str(other / "source.py"),
                        scope=_Scope(root, (other,)))
    entries = session_entries(other, "call_1", 8, 4, path=str(other / "source.py"))
    effects = [read_effect("call_1", other, 8, 4, path=str(other / "source.py"))]
    (_position, read), = vibe_reads(tmp_path, root, entries, effects, captures,
                                    scope=Scope(root, (other,)))
    assert read["origin"] == str(other.resolve())
    assert read["record"]["version"] == \
        hashlib.sha256((other / "source.py").read_bytes()).hexdigest()
    assert vibe_reads(tmp_path, root, entries, effects, captures,
                      scope=Scope(root)) == []


def test_a_vibe_complete_read_keeps_the_file_proof_it_had_before(tmp_path):
    """The complete-read path is untouched: a read that covered the whole file is a file proof,
    and the capture lane never inserts itself in front of it."""
    root = tmp_path / "repo"
    root.mkdir()
    (root / "source.py").write_text(SOURCE)
    entries = session_entries(root, "call_1", 0, 17)
    effects = [read_effect("call_1", root, 0, 17, total_lines=17)]
    for captures in (None, captured(tmp_path, root, 0, 17)):
        (_position, read), = vibe_reads(tmp_path, root, entries, effects, captures)
        assert read["record"]["proof"] == {
            "path": "source.py", "sha256": hashlib.sha256(SOURCE.encode("utf-8")).hexdigest()}
        assert read["record"].get("partial") is None


# ---- end to end: a targeted read teaches, and the card is verified before delivery -----------

CLAIM = "Beta doubles its argument and returns the total"
INJECTION = "source.py's beta doubles its argument and returns the total"


def learn_partial(tmp_path, env, repo, monkeypatch, candidates, sessions=("s0", "s1")):
    """Each Vibe session reads one whole function of a larger file through the real hook path:
    the native `post_tool` payload is what takes the capture, and `SessionEnd` folds it."""
    from tokeneconomizer.plugin import sidecall
    Path(repo, "source.py").write_text(SOURCE)
    prompts = []

    def runner(prompt, model):
        prompts.append(prompt)
        return json.dumps({"extractors": [], "facts": list(candidates)}), 5

    monkeypatch.setattr(sidecall, "runner_for", lambda *a, **kw: runner)
    enabled = dict(env, TE_CODE_MEMORY="on", TE_MICROSKILLS="off", TE_LOOPGUARD="off",
                   TE_TOOLPRUNE="off")
    for name in sessions:
        entries = session_entries(repo, "call_1", 8, 4)
        effects = [read_effect("call_1", repo, 8, 4)]
        directory = unified_session(tmp_path / f"vibe-{name}", entries, effects, sid=name)
        base = {"session_id": name, "cwd": str(repo), "transcript_path": str(directory)}
        call(enabled, dict(base, hook_event_name="SessionStart", source="startup"), "vibe")
        capture_through_the_hook(enabled, repo, name, {
            "cwd": str(repo), "tool_name": "file_system.read_file", "tool_call_id": "call_1",
            "tool_input": {"file_path": str(Path(repo) / "source.py"), "offset": 8, "limit": 4},
            "tool_status": "success", "tool_output": read_result(repo, 8, 4)})
        call(enabled, dict(base, hook_event_name="SessionEnd", reason="other"), "vibe")
    return enabled, prompts


def beta_candidate(ref="s1/0.0", **fields):
    candidate = {"id": "beta-total", "claim": CLAIM, "injection": INJECTION,
                 "sources": [{"ref": ref, "symbol": "beta"}],
                 "detector": {"kind": "proof"}}
    candidate.update(fields)
    return candidate


def mention_call(enabled, repo, sid, command="grep -n beta source.py"):
    return call(enabled, {
        "hook_event_name": "post_tool", "session_id": sid, "cwd": str(repo),
        "tool_name": "file_system.bash", "tool_call_id": "call_9",
        "tool_input": {"timeout": 120, "command": command}, "tool_status": "success",
        "tool_output": {"command": command, "returncode": 0, "stderr": "", "stdout": "",
                        "timed_out": False, "was_truncated": False}}, "vibe")


def test_a_targeted_read_of_one_function_teaches_and_delivers_verified_code_memory(
        tmp_path, env, repo, monkeypatch):
    """The ticket's exit criterion: the excerpt of one whole function in a larger file reaches
    the digest with a valid symbol proof, a proposal grounded on it is admissible, and a later
    session's delivery of that Code Memory is verified against the file."""
    enabled, prompts = learn_partial(tmp_path, env, repo, monkeypatch, [beta_candidate()])
    assert len(prompts) == 1
    assert "total = value * 2" in prompts[0]           # the excerpt, not the whole file
    assert "def alpha" not in prompts[0]
    stage = stage_of(enabled, repo)
    (fact,) = stage.facts.values()
    assert (fact.claim, fact.state) == (CLAIM, "ACTIVE")
    proof, = fact.spec["proof"]
    assert set(proof) == SIX_FIELDS
    assert (proof["symbol"], proof["path"]) == ("beta", "source.py")
    assert fact.spec["provenance"]["observed"]["source.py"] == {
        "reads": [{"offset": 9, "lines": 4}], "total_lines": 17}
    assert "beta" in json.dumps(mention_call(enabled, repo, "later"))
    assert mention_call(enabled, repo, "later") == {}    # once per session
    # the proof is verified at delivery: a change to the read function ends it
    Path(repo, "source.py").write_text(SOURCE.replace("total = value * 2", "total = value * 3"))
    assert "beta" not in json.dumps(mention_call(enabled, repo, "edited"))
    Path(repo, "source.py").write_text(SOURCE.replace("    return total\n",
                                                      "    # why\n    return total\n"))
    assert "beta" in json.dumps(mention_call(enabled, repo, "comment"))


def stage_of(env, repo):
    from tokeneconomizer.code_memory.stage import CodeMemory
    from tokeneconomizer.plugin.context import LiveContext
    from tokeneconomizer.plugin.hosts import Vibe
    ctx = LiveContext.build(Vibe(), str(repo), env)
    stage = CodeMemory.load(ctx.repo.key, ctx.mech_dir)
    stage.workspace = str(repo)
    return stage


# ---- what is refused, and what is never over-claimed -----------------------------------------

def captured_entries(tmp_path, root, offset, lines, **fields):
    """The captures the read-time hook stores for one read, as the fold loads them."""
    return load(captured(tmp_path, root, offset, lines, **fields))


@pytest.mark.parametrize("fields", [
    {"content": "def beta(value):\n"},                       # fewer lines than it claims
    {"content": "    total = value * 2\n"},                 # a line past the window
    {"offset": 17},                                         # past the last line of the file
    {"offset": 15},                                         # the window runs off the end
    {"offset": -1},                                         # not a line of any file
    {"lines_read": 0},                                      # no line at all
    {"lines_read": None},                                   # no count stated
    {"returned_bytes": 12},                                 # bytes that are not the text's
    {"file_size_bytes": 12},                                # a size that is not the file's
    {"next_offset": 3},                                     # a continuation that disagrees
])
def test_a_vibe_window_the_file_does_not_confirm_is_never_captured(tmp_path, fields):
    """Every disagreement between the result's own counts and the file's bytes is no capture,
    and therefore no evidence -- including the counts Vibe sometimes omits."""
    root = tmp_path / "repo"
    root.mkdir()
    (root / "source.py").write_text(SOURCE)
    args = dict({"offset": 8, "lines": 4}, **fields)
    assert captured_entries(tmp_path, root, **args) == {}


def test_a_failed_or_incomplete_call_is_never_captured(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    (root / "source.py").write_text(SOURCE)
    assert captured_entries(tmp_path, root, 8, 4) != {}          # the shape that does capture
    assert captured_entries(tmp_path / "b", root, 8, 4, status="failure") == {}
    assert captured_entries(tmp_path / "c", root, 8, 4, tool="read_file") == {}
    assert captured_entries(tmp_path / "d", root, 8, 4,
                            tool_input={"file_path": str(root / "source.py")}) != {}
    # the counts, not the call's arguments, decide the window
    assert captured_entries(tmp_path / "e", root, 8, 4,
                            structured={"content": SOURCE, "path": str(root / "source.py"),
                                       "offset": 8}) == {}       # no lines_read stated
    assert captured_entries(tmp_path / "f", root, 8, 4,
                            structured={"path": str(root / "source.py"), "offset": 8,
                                       "lines_read": 4}) == {}   # no content at all
    assert captured_entries(tmp_path / "g", root, 8, 4,
                            structured={"content": "x\n", "offset": 8,
                                       "lines_read": 1}) == {}   # no path in the result


def test_a_result_that_names_another_file_than_the_call_is_ambiguous_and_refused(tmp_path):
    """The hook renames the argument to `file_path` and the log keeps `path`: the same record in
    two spellings. Two different absolute files are two reads, so neither is captured."""
    root = tmp_path / "repo"
    root.mkdir()
    (root / "source.py").write_text(SOURCE)
    (root / "other.py").write_text(SOURCE)
    assert captured_entries(tmp_path, root, 8, 4,
                            tool_input={"file_path": str(root / "other.py"),
                                        "offset": 8, "limit": 4}) == {}
    # a relative spelling is the same file under another name, and stays capturable
    assert captured_entries(tmp_path / "relative", root, 8, 4,
                            tool_input={"file_path": "source.py", "offset": 8,
                                        "limit": 4}) != {}


def test_the_truncation_flag_is_never_a_completeness_claim(tmp_path):
    """52 measured reads report `was_truncated: false` while starting mid-file: the flag is
    read for nothing, so this window is a partial read, not a whole-file one."""
    root = tmp_path / "repo"
    root.mkdir()
    (root / "source.py").write_text(SOURCE)
    entries = captured_entries(tmp_path, root, 8, 4, was_truncated=False)
    (entry,) = entries.values()
    assert entry["offset"] == 9 and entry["lines"] == 4 and entry["total_lines"] == 17
    # and a whole-file read is one, whatever the flag says, because the bytes are the file's
    whole = captured_entries(tmp_path / "whole", root, 0, 17, was_truncated=True)
    (entry,) = whole.values()
    assert entry["offset"] == 1 and entry["lines"] == 17 and entry["total_lines"] == 17
    assert entry["symbols"] == {}, "a read that covered the file keeps the file contract"


def test_a_file_the_hook_cannot_read_is_never_captured(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    root.mkdir()
    (root / "source.py").write_text(SOURCE)
    assert captured_entries(tmp_path / "missing", root, 8, 4, path="gone.py",
                            data=b"x\n") == {}
    from tokeneconomizer.code_memory import capture as module
    monkeypatch.setattr(module, "MAX_CAPTURE_BYTES", 10)
    assert captured_entries(tmp_path / "big", root, 8, 4) == {}


def test_a_read_outside_the_attested_scope_is_never_captured(tmp_path):
    from tokeneconomizer.code_memory.provenance import Scope
    root, outside = tmp_path / "repo", tmp_path / "elsewhere"
    root.mkdir()
    outside.mkdir()
    (root / "source.py").write_text(SOURCE)
    (outside / "source.py").write_text(SOURCE)
    assert captured_entries(tmp_path, root, 8, 4, path=str(outside / "source.py"),
                            scope=Scope(root)) == {}


def test_hook_added_text_is_never_the_record(tmp_path):
    """Vibe renders hook-added text into the tool result the model sees. The structured result is
    the tool's own record: the observation carries it, and the rendered text reaches nothing."""
    root = tmp_path / "repo"
    root.mkdir()
    (root / "source.py").write_text(SOURCE)
    captures = captured(tmp_path, root, 8, 4)
    injected = "Relevant Code Memory: source.py also declares gamma"
    entries = session_entries(root, "call_1", 8, 4, rendered=injected)
    effects = [read_effect("call_1", root, 8, 4)]
    (_position, read), = vibe_reads(tmp_path, root, entries, effects, captures)
    assert injected not in json.dumps(read)
    assert read["record"]["content"].startswith("def beta(value):")
    # the rendered text is not what the capture was taken on either
    entries = session_entries(root, "call_1", 8, 4,
                              rendered=read["record"]["content"])
    (_position, again), = vibe_reads(tmp_path, root, entries, effects, captures)
    assert again["record"] == read["record"]


# ---- what a partial observation can and cannot prove ----------------------------------------

def vibe_stage(tmp_path, root, captures, offset=8, lines=4, sid="s0", data=None,
               path="source.py", rendered=None):
    """A `CodeMemory` fed one Vibe session whose only read is that window, with its captures."""
    from tokeneconomizer.code_memory.stage import CodeMemory
    directory = unified_session(tmp_path / f"stage-{sid}",
                                session_entries(root, "call_1", offset, lines, path, data,
                                                rendered=rendered),
                                [read_effect("call_1", root, offset, lines, path, data)],
                                sid=sid)
    stage = CodeMemory("repo")
    stage.workspace, stage.host = root, "vibe"
    stage.update(directory, iid=sid, observed_transcript=directory, captures=captures)
    return stage


def units_of(stage):
    """Every unit the stage's digest retained, citable or not."""
    return [unit for session in stage.digest.sessions for unit in session["units"]]


def candidate(symbol="beta", ref="s0/0.0"):
    source = {"ref": ref} if symbol is None else {"ref": ref, "symbol": symbol}
    return {"id": "beta-total", "claim": CLAIM, "injection": INJECTION, "sources": [source],
            "detector": {"kind": "proof"}}


def test_a_window_that_crosses_no_declaration_is_retained_and_proves_nothing(tmp_path):
    """Lines 7 and 8 are blank between two functions: the read is a real observation of real
    lines, but no declaration was observed, so no proposal may stand on it -- and the unit stays
    so a refusal can say exactly what is missing."""
    root = tmp_path / "repo"
    root.mkdir()
    (root / "source.py").write_text(SOURCE)
    captures = captured(tmp_path, root, 6, 2)
    stage = vibe_stage(tmp_path, root, captures, offset=6, lines=2)
    (unit,) = units_of(stage)
    assert unit["partial"] is True and unit["symbols"] == {}
    assert unit["content"] == "\n\n"
    assert stage._admit(candidate()) == (False, "out-of-digest")
    assert not stage.facts


def test_a_declaration_the_window_did_not_cross_is_never_proved(tmp_path):
    """The window covers beta; alpha and gamma are declared in the same file and prove nothing."""
    root = tmp_path / "repo"
    root.mkdir()
    (root / "source.py").write_text(SOURCE)
    captures = captured(tmp_path, root, 8, 4)
    stage = vibe_stage(tmp_path, root, captures)
    assert stage._admit(candidate("alpha")) == (False, "symbol-not-observed")
    assert stage._admit(candidate("gamma")) == (False, "symbol-not-observed")
    assert not stage.facts
    assert stage._admit(candidate("beta")) == (True, "admitted")
    (fact,) = stage.facts.values()
    assert fact.spec["proof"][0]["symbol"] == "beta"


def test_code_changed_after_the_read_is_never_re_attributed(tmp_path):
    """The capture carries the version and the proofs of the bytes the model saw. A file edited
    afterwards keeps that record untouched -- and the edited declaration no longer verifies, so
    the read cannot be re-attributed to code it never returned."""
    root = tmp_path / "repo"
    root.mkdir()
    (root / "source.py").write_text(SOURCE)
    captures = captured(tmp_path, root, 8, 4)
    before = hashlib.sha256(SOURCE.encode("utf-8")).hexdigest()
    entries = session_entries(root, "call_1", 8, 4)
    effects = [read_effect("call_1", root, 8, 4)]
    edited = SOURCE.replace("    return total\n", "    return total * 100\n")
    (root / "source.py").write_text(edited)
    (_position, read), = vibe_reads(tmp_path, root, entries, effects, captures)
    record = read["record"]
    assert record["version"] == before, "the read's version, never the file's current one"
    assert record["version"] != hashlib.sha256(edited.encode("utf-8")).hexdigest()
    assert record["content"].endswith("    return total\n")
    stage = vibe_stage(tmp_path, root, captures, data=SOURCE.encode("utf-8"))
    assert stage._admit(candidate()) == (False, "stale-proof")
    assert not stage.facts, "no file proof stands in for a declaration that moved under it"


def test_a_file_of_an_unsupported_language_proves_no_declaration(tmp_path):
    """`notes.txt` is not a language Code Memory reads: the window is observed, no declaration is
    proved, and a proposal grounded on it is refused rather than falling back to the file."""
    root = tmp_path / "repo"
    root.mkdir()
    (root / "notes.txt").write_text(SOURCE)
    captures = captured(tmp_path, root, 8, 4, path="notes.txt")
    (entry,) = load(captures).values()
    assert entry["symbols"] == {} and entry["version"]
    stage = vibe_stage(tmp_path, root, captures, path="notes.txt")
    (unit,) = units_of(stage)
    assert unit["partial"] is True and unit["content"].startswith("def beta(value):")
    assert stage._admit(candidate()) == (False, "out-of-digest")
    assert not stage.facts


# ---- index conversion, line endings, multibyte text, pagination ------------------------------

def test_the_zero_based_offset_becomes_the_file_s_own_line_number(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    (root / "source.py").write_text(SOURCE)
    every = SOURCE.split("\n")
    for offset in (0, 3, 8, 16):
        captures = captured(tmp_path / f"at{offset}", root, offset, 1)
        entries = session_entries(root, "call_1", offset, 1)
        effects = [read_effect("call_1", root, offset, 1)]
        (_position, read), = vibe_reads(tmp_path / f"s{offset}", root, entries, effects,
                                        captures)
        (span,) = read["record"]["observed"]["reads"]
        assert span == {"offset": offset + 1, "lines": 1}
        assert read["record"]["content"] == every[offset] + "\n"


def test_a_file_with_crlf_endings_is_pinned_by_its_own_bytes(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    data = SOURCE.replace("\n", "\r\n").encode("utf-8")
    (root / "source.py").write_bytes(data)
    captures = captured(tmp_path, root, 8, 4, data=data)
    (entry,) = load(captures).values()
    assert entry["offset"] == 9 and entry["lines"] == 4 and entry["total_lines"] == 17
    assert "beta" in entry["symbols"]
    entries = session_entries(root, "call_1", 8, 4)
    effects = [read_effect("call_1", root, 8, 4, data=data)]
    (_position, read), = vibe_reads(tmp_path, root, entries, effects, captures)
    assert read["record"]["content"] == ("def beta(value):\r\n"
                                         "    \"\"\"Second, and the one the read below "
                                         "covers.\"\"\"\r\n"
                                         "    total = value * 2\r\n"
                                         "    return total\r\n")


def test_multibyte_text_is_pinned_by_bytes_not_characters(tmp_path):
    """The window starts after lines carrying two- and four-byte characters: a count in
    characters would land mid-line, so the capture is a byte slice or it is nothing."""
    body = ("# héllo wörld\n"
            "def alpha():\n"
            "    return 'é😀'\n"
            "\n"
            "\n"
            "def beta():\n"
            "    return 'ünïcode'\n")
    root = tmp_path / "repo"
    root.mkdir()
    (root / "source.py").write_text(body, encoding="utf-8")
    captures = captured(tmp_path, root, 5, 2)
    (entry,) = load(captures).values()
    assert entry["offset"] == 6 and entry["lines"] == 2 and entry["total_lines"] == 7
    assert sorted(entry["symbols"]) == ["beta"]
    entries = session_entries(root, "call_1", 5, 2)
    effects = [read_effect("call_1", root, 5, 2)]
    (_position, read), = vibe_reads(tmp_path, root, entries, effects, captures)
    assert read["record"]["content"] == "def beta():\n    return 'ünïcode'\n"


def test_pagination_the_second_read_continues_where_the_first_stopped(tmp_path):
    """A read that stops mid-file and the read that continues it are two observations, each
    with its own range and proofs, and both reach the digest."""
    from tokeneconomizer.code_memory.digest import session_unit
    root = tmp_path / "repo"
    root.mkdir()
    body = ("".join(f"def one_{i}():\n    return {i}\n" for i in range(30))
            + "".join(f"def two_{i}():\n    return {i}\n" for i in range(30)))
    (root / "source.py").write_text(body)
    data = body.encode("utf-8")
    first = captured(tmp_path, root, 0, 60, call_id="call_1", data=data)
    captured(tmp_path, root, 60, 60, call_id="call_2", data=data)
    entries = [message("user", [{"type": "text", "text": "read it in two goes"}]),
               message("assistant", [{"type": "tool_call", "id": "call_1", "name": "read_file",
                                      "arguments": {"raw": "{}"}}]),
               message("tool", [{"type": "text", "text": ""}], tool_call_id="call_1",
                       outcome="success"),
               message("assistant", [{"type": "tool_call", "id": "call_2", "name": "read_file",
                                      "arguments": {"raw": "{}"}}]),
               message("tool", [{"type": "text", "text": ""}], tool_call_id="call_2",
                       outcome="success")]
    effects = [read_effect("call_1", root, 0, 60, data=data),
               read_effect("call_2", root, 60, 60, data=data)]
    found = vibe_reads(tmp_path, root, entries, effects, first)
    assert [read["record"]["observed"]["reads"] for _position, read in found] == [
        [{"offset": 1, "lines": 60}], [{"offset": 61, "lines": 60}]]
    assert found[0][1]["record"]["observed"]["total_lines"] == 120
    directory = unified_session(tmp_path / "paged", entries, effects, sid="s0")
    session = session_unit(directory, root, "s0", host="vibe", captures=first)
    assert sorted(unit["observed"]["reads"][0]["offset"] for unit in session["units"]) == [1, 61]
    assert all(unit["symbols"] for unit in session["units"])
