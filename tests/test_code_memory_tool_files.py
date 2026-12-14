"""The one seam that answers which workspace files a tool call names.

`code_memory.mentions.named_files` is the seam both callers share: the gate that admits
Code Memory after a tool call (`Code MemoryController.reports_named`) and the recorder of what
the session named (`Code MemoryController.on_tool`). A mention is a Code Memory Signal found in
the call's text -- a symbol as a whole identifier, its path, or its bare file name --
whatever the tool: a shell `grep` or `cat` naming a covered file, an edit or a write naming
it, a host tool with its own name for reading. The ranking is the Code Memory Signal matcher
(`match_strength`). The seam reads the host's own `tool_call` report; the host adapter is
otherwise free of Code Memory.
"""
import json
from pathlib import Path

import pytest

from tests.test_code_memory_workflow import _learn_source_code_memory, learn_code_memory
from tests.test_live_hooks import call, env, repo, store_for  # noqa: F401

STORAGE = "codetour/src/store/storage.ts"


@pytest.mark.parametrize("args,cwd,expected", [
    ({"path": "/w/template/base.py"}, "/w", ["template/base.py"]),
    ({"path": "./base.py"}, "/w/db", ["db/base.py"]),
    ({"path": "base.py"}, "/w/template", ["template/base.py"]),
    ({"command": "cat ./base.py"}, "/w/template", ["template/base.py"]),
    ({"command": "cat ../db/base.py"}, "/w/template", ["db/base.py"]),
    ({"command": "cat other/db/base.py"}, "/w", []),
    ({"command": "cat 'db/base.py' template/base.py"}, "/w",
     ["db/base.py", "template/base.py"]),
])
def test_explicit_mentions_resolve_from_call_directory(args, cwd, expected):
    from tokeneconomizer.code_memory.mentions import named_files
    from tokeneconomizer.plugin.hosts import Host
    signals = [(p, p, "file") for p in ("db/base.py", "template/base.py")]
    call = dict(tool_name="read" if "path" in args else "bash", tool_input=args)
    assert [m[1] for m in named_files(Host(), call, signals, cwd, "/w")] == expected


def _signals(rel=STORAGE):
    """Nameable signals for one covered file, as `Code Memory.nameable` gives them."""
    return [("moveCurrentCodeTourForward", rel, "symbol"), (rel, rel, "file")]


@pytest.mark.parametrize("payload,signals,cwd,root,expected", [
    # A file-reading tool names the covered file it read, by full path or by bare name.
    ({"tool_name": "Read", "tool_input": {"file_path": STORAGE}}, _signals(),
     "/w", "/w", [(STORAGE, STORAGE, 2, "file")]),
    ({"tool_name": "read", "tool_input": {"path": "src/store/storage.ts"}}, _signals(),
     "/w/codetour", "/w", [(STORAGE, STORAGE, 1, "file")]),
    ({"tool_name": "view", "tool_input": {"path": STORAGE}}, _signals(),
     "/w", "/w", [(STORAGE, STORAGE, 2, "file")]),
    # A shell call names the covered file its command mentions, whatever the command.
    ({"tool_name": "bash", "tool_input": {"command": "grep -n observed storage.ts"}}, _signals(),
     "/w", "/w", [(STORAGE, STORAGE, 1, "file")]),
    ({"tool_name": "bash", "tool_input": {"command": "sed -n '1,20p' storage.ts"}}, _signals(),
     "/w", "/w", [(STORAGE, STORAGE, 1, "file")]),
    ({"tool_name": "bash", "tool_input": {"command": "cat storage.ts"}}, _signals(),
     "/w", "/w", [(STORAGE, STORAGE, 1, "file")]),
    ({"tool_name": "bash", "tool_input": {"command": "ls storage.ts"}}, _signals(),
     "/w", "/w", [(STORAGE, STORAGE, 1, "file")]),
    # A write and an edit name the file they touch, whatever key carries the path.
    ({"tool_name": "write", "tool_input": {"path": STORAGE, "content": "x = 1\n"}},
     _signals(), "/w", "/w", [(STORAGE, STORAGE, 2, "file")]),
    ({"tool_name": "edit", "tool_input": {"path": STORAGE,
                                          "edits": [{"oldText": "a", "newText": "b"}]}},
     _signals(), "/w", "/w", [(STORAGE, STORAGE, 2, "file")]),
    ({"tool_name": "Edit", "tool_input": {"file_path": STORAGE, "old_string": "a",
                                          "new_string": "b"}}, _signals(), "/w", "/w",
     [(STORAGE, STORAGE, 2, "file")]),
])
def test_the_seam_names_every_call_that_mentions_a_signal(payload, signals, cwd, root, expected):
    from tokeneconomizer.code_memory.mentions import named_files
    from tokeneconomizer.plugin.hosts import Host
    host = Host()
    p = dict(payload, hook_event_name="PostToolUse", tool_response={"content": "ok"})
    assert named_files(host, p, signals, cwd=cwd, root=root) == expected


def test_the_seam_names_nothing_for_a_call_that_mentions_nothing_a_failure_or_a_missing_path():
    from tokeneconomizer.code_memory.mentions import named_files
    from tokeneconomizer.plugin.hosts import Host
    host = Host()
    base = {"hook_event_name": "PostToolUse", "tool_response": {"content": "ok"}}
    signals = _signals()
    # A call that names nothing covered names nothing.
    assert named_files(host, dict(base, tool_name="bash",
                                 tool_input={"command": "git status"}),
                            signals, cwd="/w", root="/w") == []
    # A failed call names nothing, whatever its text.
    assert named_files(host, dict(base, tool_name="read", tool_input={"path": "storage.ts"},
                                 tool_response={"content": "no", "isError": True}),
                            signals, cwd="/w", root="/w") == []
    assert named_files(host, dict(base, tool_name="bash",
                                 tool_input={"command": "cat storage.ts"},
                                 tool_response={"content": "no", "isError": False, "exit_code": 1}),
                            signals, cwd="/w", root="/w") == []
    # A read whose path lies outside the workspace names nothing, even when the bare name
    # matches a covered file: that mention is ignored.
    assert named_files(host, dict(base, tool_name="read",
                                 tool_input={"path": "../outside/storage.ts"}),
                            signals, cwd="/w", root="/w") == []
    for tool, args in [("edit", {"path": "/tmp/storage.ts"}),
                       ("write", {"path": "../outside/storage.ts"}),
                       ("bash", {"command": "cat /tmp/storage.ts"}),
                       ("bash", {"command": "cat ../outside/storage.ts"}),
                       ("bash", {"command": "cat dir/../../outside/storage.ts"}),
                       ("bash", {"command": r"cat C:\outside\storage.ts"}),
                       ("bash", {"command": r"cat dir\..\..\outside\storage.ts"}),
                       ("bash", {"command": r"cat \\server\share\storage.ts"})]:
        assert named_files(host, dict(base, tool_name=tool, tool_input=args),
                                signals, cwd="/w", root="/w") == []
    assert named_files(host, dict(base, tool_name="bash",
                                 tool_input={"command": "cat /tmp/storage.ts storage.ts"}),
                            signals, cwd="/w", root="/w") == [(STORAGE, STORAGE, 1, "file")]


def test_shell_path_through_symlink_outside_workspace_is_ignored(tmp_path):
    from tokeneconomizer.code_memory.mentions import named_files
    from tokeneconomizer.plugin.hosts import Host
    root = tmp_path / "root"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (root / "external").symlink_to(outside, target_is_directory=True)
    payload = {"tool_name": "bash", "tool_input": {"command": "cat external/storage.ts"},
               "tool_response": {"content": "ok"}}
    assert named_files(Host(), payload, _signals(), cwd=str(root), root=str(root)) == []


def test_the_seam_ranks_a_mention_with_the_code_memory_signal_matcher(monkeypatch):
    """A symbol as a whole identifier outranks the file by its full path, which outranks the
    bare file name; the matcher runs on the call's own text, never on a parsed command."""
    import tokeneconomizer.code_memory.mentions as mentions_mod
    from tokeneconomizer.code_memory.mentions import named_files
    from tokeneconomizer.plugin.hosts import Host
    seen = []
    real = mentions_mod.match_strength

    def recording_matcher(text, signal, kind):
        seen.append((text, signal, kind))
        return real(text, signal, kind)

    monkeypatch.setattr(mentions_mod, "match_strength", recording_matcher)
    host = Host()
    base = {"hook_event_name": "PostToolUse", "tool_response": {"content": "ok"}}

    def call(command):
        return named_files(host, dict(base, tool_name="bash",
                                     tool_input={"command": command}), _signals(),
                                cwd="/w", root="/w")
    assert call("grep moveCurrentCodeTourForward storage.ts") == [
        ("moveCurrentCodeTourForward", STORAGE, 3, "symbol"), (STORAGE, STORAGE, 1, "file")]
    assert call("grep -n x codetour/src/store/storage.ts") == [(STORAGE, STORAGE, 2, "file")]
    assert call("grep -n x storage.ts") == [(STORAGE, STORAGE, 1, "file")]
    # The matcher saw the call's own text, never a parsed command, and the kind the contract
    # carries -- never a guess from the name's shape.
    assert all(text.endswith("storage.ts") and "grep" in text for text, _s, _k in seen)
    assert {(signal, kind) for _t, signal, kind in seen} == {
        ("moveCurrentCodeTourForward", "symbol"), (STORAGE, "file")}


def test_nameable_names_each_signal_with_its_file_and_its_kind(
        tmp_path, env, repo, monkeypatch):
    """A symbol contract is nameable by its symbol and by its file. Each signal carries what it
    is -- a symbol or a file -- so no matcher has to guess it. A contract learned now is always
    a symbol contract: the file-only form is stored stock, and its own file signal is the same
    one this contract's second entry emits."""
    pytest.importorskip("tree_sitter_language_pack")
    from tokeneconomizer.code_memory.stage import CodeMemory
    from tokeneconomizer.plugin.context import LiveContext
    from tokeneconomizer.plugin.hosts import ClaudeCode
    enabled = learn_code_memory(
        tmp_path, env, repo, monkeypatch,
        {"second.py": "def target():\n    return 1\n"},
        [{"id": "sym", "claim": "target returns one", "source": "second.py", "symbol": "target"}])
    ctx = LiveContext.build(ClaudeCode(), repo, enabled)
    stage = CodeMemory.load(ctx.repo.key, ctx.mech_dir)
    assert stage.nameable() == [("target", "second.py", "symbol"),
                                ("second.py", "second.py", "file")]


# ---- the trigger, end to end, on the campaign's own call shapes -----------------------------
def _pi_code_memory(tmp_path, env, repo, monkeypatch):
    """The learned card, copied into the Pi host's mechanism state (as the campaign had it)."""
    from tokeneconomizer.code_memory.stage import CodeMemory
    from tokeneconomizer.plugin.context import LiveContext
    from tokeneconomizer.plugin.hosts import ClaudeCode, Pi
    enabled = _learn_source_code_memory(tmp_path, env, repo, monkeypatch)
    source_ctx = LiveContext.build(ClaudeCode(), repo, enabled)
    stage = CodeMemory.load(source_ctx.repo.key, source_ctx.mech_dir)
    stage.save(LiveContext.build(Pi(), repo, enabled).mech_dir)
    return enabled


@pytest.mark.parametrize("tool,args,signal", [
    # The call names the declaration itself, so the symbol is the signal that ranks first.
    ("bash", {"command": "grep -n observed source.py"}, "observed"),
    ("bash", {"command": "sed -n '1p' source.py"}, "source.py"),
    ("bash", {"command": "cat source.py"}, "source.py"),
    # The campaign's own shell shape (run 01/07, which received no card on it): a `wc -l`
    # naming the covered file, from the real trace.
    ("bash", {"command": "cd /workspace && ls && echo \"---\" && wc -l source.py"}, "source.py"),
    # A write's own body names the declaration; an edit of other lines names the file.
    ("write", {"path": "source.py", "content": "observed\n"}, "observed"),
    ("edit", {"path": "source.py", "edits": [{"oldText": "a", "newText": "b"}]}, "source.py"),
])
def test_a_call_that_names_a_covered_file_gets_its_code_memory_after_the_result(
        tmp_path, env, repo, monkeypatch, tool, args, signal):
    enabled = _pi_code_memory(tmp_path, env, repo, monkeypatch)
    out = call(enabled, {"hook_event_name": "PostToolUse", "session_id": "k1", "cwd": repo,
                         "tool_name": tool, "tool_input": args, "tool_use_id": "c1",
                         "tool_response": {"content": "ok"}}, "pi")
    assert "Source is observed" in json.dumps(out)
    assert out["hookSpecificOutput"]["hookEventName"] == "PostToolUse"
    (entry,) = [e for e in store_for(enabled, repo, "pi").read_lines("events.jsonl")
                if e["kind"] == "code_memory"]
    assert (entry["signal"], entry["trigger"], entry["when"], entry["tool"]) == (
        signal, "tool", "after_call", tool)
    assert entry["tool_use_id"] == "c1"
    assert "command" not in entry


def test_a_call_that_names_nothing_covered_a_failed_call_a_subagent_and_a_shadow_inject_nothing(
        tmp_path, env, repo, monkeypatch):
    enabled = _pi_code_memory(tmp_path, env, repo, monkeypatch)
    base = {"hook_event_name": "PostToolUse", "session_id": "k2", "cwd": repo,
            "tool_name": "bash", "tool_input": {"command": "grep -n observed source.py"},
            "tool_response": {"content": "ok"}}
    assert call(enabled, dict(base, tool_input={"command": "git status"}), "pi") == {}
    assert call(enabled, dict(base, hook_event_name="PostToolUseFailure"), "pi") == {}
    assert call(enabled, dict(base, agent_id="sub-1"), "pi") == {}
    assert call(dict(enabled, TE_SHADOW="on"), base, "pi") == {}
    assert not [e for e in store_for(enabled, repo, "pi").read_lines("events.jsonl")
                if e["kind"] == "code_memory"]


def test_a_replayed_hook_injects_nothing_and_the_card_is_given_once(
        tmp_path, env, repo, monkeypatch):
    from tokeneconomizer.plugin.context import LiveContext
    from tokeneconomizer.plugin.controller import LiveController
    from tokeneconomizer.plugin.hosts import Pi
    enabled = _pi_code_memory(tmp_path, env, repo, monkeypatch)
    payload = {"hook_event_name": "PostToolUse", "session_id": "k3", "cwd": repo,
               "tool_name": "bash", "tool_input": {"command": "grep -n observed source.py"},
               "tool_use_id": "c1", "tool_response": {"content": "ok"}}
    ctx = LiveContext.build(Pi(), repo, enabled)
    first = LiveController(ctx, payload)._code_memory().on_tool()
    assert "Source is observed" in json.dumps(first)
    replayed = LiveController(ctx, payload)
    replayed.replaying = True
    assert replayed._code_memory().on_tool() == {}
    again = LiveController(ctx, payload)._code_memory().on_tool()
    assert again == {}          # already given: once per session


def test_an_invalid_contract_excludes_the_card_whatever_the_call_names(
        tmp_path, env, repo, monkeypatch):
    """The mention is the trigger, not the proof: a card whose contract no longer holds is
    dropped at injection time, as it always was."""
    enabled = _pi_code_memory(tmp_path, env, repo, monkeypatch)
    Path(repo, "support.py").write_text("changed\n")     # one of the card's two sources
    out = call(enabled, {"hook_event_name": "PostToolUse", "session_id": "k5", "cwd": repo,
                         "tool_name": "bash", "tool_use_id": "c1",
                         "tool_input": {"command": "grep -n observed source.py"},
                         "tool_response": {"content": "ok"}}, "pi")
    assert out == {}
    assert not [e for e in store_for(enabled, repo, "pi").read_lines("events.jsonl")
                if e["kind"] == "code_memory"]


def test_a_selection_error_leaves_the_hook_output_empty(
        tmp_path, env, repo, monkeypatch):
    from tokeneconomizer.code_memory.stage import CodeMemory
    enabled = _pi_code_memory(tmp_path, env, repo, monkeypatch)
    with monkeypatch.context() as m:
        m.setattr(CodeMemory, "load", lambda *a, **kw: 1 / 0)
        out = call(enabled, {"hook_event_name": "PostToolUse", "session_id": "k4",
                             "cwd": repo, "tool_name": "bash",
                             "tool_input": {"command": "grep -n observed source.py"},
                             "tool_response": {"content": "ok"}}, "pi")
        assert out == {}


def test_a_read_still_injects_and_logs_exactly_as_before(tmp_path, env, repo, monkeypatch):
    """The widened trigger leaves the read path untouched: same injection, same log fields."""
    enabled = _pi_code_memory(tmp_path, env, repo, monkeypatch)
    source = str(Path(repo) / "source.py")
    out = call(enabled, {"hook_event_name": "PostToolUse", "session_id": "r1", "cwd": repo,
                         "tool_name": "Read", "tool_input": {"file_path": source},
                         "tool_response": {"content": "observed"},
                         "tool_result": {"text_result_for_llm": "observed"}}, "pi")
    assert "Source is observed" in json.dumps(out)
    assert out["hookSpecificOutput"]["hookEventName"] == "PostToolUse"
    (entry,) = [e for e in store_for(enabled, repo, "pi").read_lines("events.jsonl")
                if e["kind"] == "code_memory"]
    assert (entry["signal"], entry["trigger"], entry["when"], entry["tool"],
            entry["read_before"]) == ("source.py", "tool", "after_call", "Read", False)
    assert "tool_use_id" not in entry


def test_multiple_files_share_a_budget_and_pi_compaction_tracks_the_whole_block(
        tmp_path, env, repo, monkeypatch):
    from tokeneconomizer.code_memory.stage import CodeMemory
    from tokeneconomizer.plugin.context import LiveContext
    from tokeneconomizer.plugin.controller import LiveController
    from tokeneconomizer.plugin.hosts import ClaudeCode, Pi
    enabled = learn_code_memory(tmp_path, env, repo, monkeypatch,
                              {"a.py": "def one(): return 1\n",
                               "b.py": "def two(): return 2\n"},
                              [{"id": "a", "claim": "first card", "source": "a.py"},
                               {"id": "b", "claim": "second card", "source": "b.py"}],
                              also=("support.py",))
    source = LiveContext.build(ClaudeCode(), repo, enabled)
    ctx = LiveContext.build(Pi(), repo, enabled)
    stage = CodeMemory.load(source.repo.key, source.mech_dir)
    stage.save(ctx.mech_dir)
    payload = {"hook_event_name": "PostToolUse", "session_id": "multi", "cwd": repo,
               "tool_name": "bash", "tool_use_id": "call-1",
               "tool_input": {"command": "cat a.py b.py support.py"},
               "tool_response": {"content": "ok"}}
    out = json.dumps(call(enabled, payload, "pi"))
    assert "first card" in out and "second card" in out
    assert call(enabled, payload, "pi") == {}
    doc = ctx.store.read("sessions/multi.json")
    assert len(doc["code_memory_read_blocks"]["call-1"]["cards"]) == 2
    assert len(doc["code_memory_given"]) == 2
    controller = LiveController(ctx, payload)
    controller._code_memory().compact_pi([])
    assert len(ctx.store.read("sessions/multi.json")["code_memory_given"]) == 0
    assert "first card" in json.dumps(call(enabled, payload, "pi"))
    limited = dict(enabled, TE_CODE_MEMORY_MAX_CARDS="1")
    out = json.dumps(call(limited, dict(payload, session_id="limited"), "pi"))
    assert ("first card" in out) != ("second card" in out)


def test_the_session_list_says_named_and_an_older_files_read_state_still_loads(
        tmp_path, env, repo, monkeypatch):
    """The record claims no read that did not happen: the session keeps `files_named`, and a
    pre-change state whose list holds `files_read` is read as it was."""
    from tokeneconomizer.plugin.context import LiveContext
    from tokeneconomizer.plugin.controller import LiveController
    from tokeneconomizer.plugin.hosts import Pi
    enabled = _pi_code_memory(tmp_path, env, repo, monkeypatch)
    ctx = LiveContext.build(Pi(), repo, enabled)
    payload = {"hook_event_name": "PostToolUse", "session_id": "k6", "cwd": repo,
               "tool_name": "bash", "tool_use_id": "c1",
               "tool_input": {"command": "grep -n observed source.py"},
               "tool_response": {"content": "ok"}}
    LiveController(ctx, payload)._code_memory().on_tool()
    doc = ctx.store.read("sessions/k6.json")
    assert doc.get("files_named") == ["source.py"] and "files_read" not in doc
    # A pre-change state file is read as it was and migrated on the next write.
    ctx.store.write("sessions/k7.json",
                    {"session_id": "k7", "files_read": ["source.py"]})
    prompt = {"hook_event_name": "UserPromptSubmit", "session_id": "k7", "cwd": repo,
              "prompt": "check source.py"}
    LiveController(ctx, prompt).user_prompt()
    assert ctx.store.read("sessions/k7.json").get("files_read") == ["source.py"]
    LiveController(ctx, dict(payload, session_id="k7"))._code_memory().on_tool()  # migrated
    doc = ctx.store.read("sessions/k7.json")
    assert doc.get("files_named") == ["source.py"] and "files_read" not in doc
