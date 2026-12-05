import json
from pathlib import Path

import pytest

from tests.test_knowledge_workflow import _learn_source_knowledge, learn_knowledge
from tests.test_live_hooks import call, env, repo, store_for  # noqa: F401

CLAIM = "Source is observed"


@pytest.mark.parametrize(
    "host,name,key", [("pi", "read", "path"), ("copilot", "view", "path"),
                      ("vibe", "file_system.read_file", "file_path")])
def test_a_card_reaches_each_host_after_read_and_stops_when_a_proof_changes(
        tmp_path, env, repo, monkeypatch, host, name, key):
    from tokeneconomizer.knowledge.stage import Knowledge, workspace_id
    from tokeneconomizer.plugin.context import LiveContext
    from tokeneconomizer.plugin.hosts import ClaudeCode, Copilot, Pi, Vibe
    enabled = _learn_source_knowledge(tmp_path, env, repo, monkeypatch)
    source_ctx = LiveContext.build(ClaudeCode(), repo, enabled)
    stage = Knowledge.load(workspace_id(source_ctx.repo.label, repo), source_ctx.mech_dir)
    dest_ctx = LiveContext.build({"pi": Pi, "copilot": Copilot, "vibe": Vibe}[host](),
                                 repo, enabled)
    stage.save(dest_ctx.mech_dir)
    path = str(Path(repo) / "source.txt")
    out = _read(enabled, repo, "host1", path, host=host, name=name, key=key)
    card = json.dumps(out)
    assert CLAIM in card
    (Path(repo) / "support.txt").write_text("changed\n")
    assert CLAIM not in json.dumps(_read(enabled, repo, "host2", path, host=host, name=name, key=key))


def _read(enabled, repo, sid, path, host=None, event="PostToolUse", name="Read", key="file_path",
          call_id=None):
    return call(enabled, {"hook_event_name": event, "session_id": sid, "cwd": repo,
                          "tool_name": name, "tool_input": {key: path}, "tool_use_id": call_id,
                          "tool_response": {"content": "observed"},
                          "tool_result": {"text_result_for_llm": "observed"}}, host)


def _prompt(enabled, repo, sid, text, host=None):
    return call(enabled, {"hook_event_name": "UserPromptSubmit", "session_id": sid,
                          "cwd": repo, "prompt": text}, host)


def _logged(enabled, repo):
    return [e for e in store_for(enabled, repo).read_lines("events.jsonl") if e["kind"] == "knowledge"]


def test_reading_a_covered_file_injects_its_knowledge_once_after_the_read(
        tmp_path, env, repo, monkeypatch):
    enabled = _learn_source_knowledge(tmp_path, env, repo, monkeypatch)   # loopguard is off
    source = str(Path(repo) / "source.txt")
    assert _read(enabled, repo, "r1", str(Path(repo) / "other.txt")) == {}
    out = _read(enabled, repo, "r1", source)
    assert CLAIM in json.dumps(out)
    assert out["hookSpecificOutput"]["hookEventName"] == "PostToolUse"
    (entry,) = _logged(enabled, repo)
    assert (entry["signal"], entry["trigger"], entry["when"], entry["tool"],
            entry["read_before"]) == ("source.txt", "tool", "after_call", "Read", False)
    assert CLAIM not in json.dumps(_read(enabled, repo, "r1", source))      # once per session
    assert len(_logged(enabled, repo)) == 1


def test_a_file_read_earlier_in_the_session_is_flagged(tmp_path, env, repo, monkeypatch):
    enabled = _learn_source_knowledge(tmp_path, env, repo, monkeypatch)
    source = str(Path(repo) / "source.txt")
    Path(source).write_text("changed\n")                # its proof fails: nothing to inject yet
    assert _read(enabled, repo, "r2", source) == {}
    Path(source).write_text("observed\n")
    out = _read(enabled, repo, "r2", "./source.txt")
    assert CLAIM in json.dumps(out)
    assert _logged(enabled, repo)[-1]["read_before"] is True


def test_a_prompt_never_injects_knowledge(tmp_path, env, repo, monkeypatch):
    """No host receives Knowledge from a user message: Claude Code's prompt hook carries none."""
    from tokeneconomizer.plugin.hosts import ClaudeCode
    enabled = _learn_source_knowledge(tmp_path, env, repo, monkeypatch)   # loopguard is off
    assert _prompt(enabled, repo, "n1", "rename the widget") == {}
    assert _prompt(enabled, repo, "p1", "check source.txt") == {}
    with monkeypatch.context() as m:
        m.setattr(ClaudeCode, "prompt_context", True)
        assert _prompt(enabled, repo, "p2", "check source.txt") == {}
    assert _logged(enabled, repo) == []


def test_knowledge_given_after_a_read_is_not_given_again_by_a_later_read_or_a_prompt(
        tmp_path, env, repo, monkeypatch):
    enabled = _learn_source_knowledge(tmp_path, env, repo, monkeypatch)
    source = str(Path(repo) / "source.txt")
    assert CLAIM in json.dumps(_read(enabled, repo, "r3", source))
    assert CLAIM not in json.dumps(_read(enabled, repo, "r3", source))
    assert _prompt(enabled, repo, "r3", "check source.txt") == {}
    assert [e["trigger"] for e in _logged(enabled, repo)] == ["tool"]


def test_card_has_its_own_budget_even_when_native_facts_fill_theirs(tmp_path, env, repo, monkeypatch):
    enabled = _learn_source_knowledge(tmp_path, env, repo, monkeypatch)
    store = store_for(enabled, repo)
    store.write("injection.json", {"rendered": "# native\n- A\n- B\n- C\n- D\n"})
    both = dict(enabled, TE_MICROSKILLS="envfacts")
    call(both, {"hook_event_name": "SessionStart", "source": "startup", "session_id": "budget", "cwd": repo})
    assert CLAIM in json.dumps(_read(both, repo, "budget", str(Path(repo) / "source.txt")))


@pytest.mark.parametrize("host,tool", [("pi", "read"), ("copilot", "view")])
def test_the_allowance_is_per_conversation_and_cards_are_not_repeated(
        tmp_path, env, repo, monkeypatch, host, tool):
    """A conversation holds `knowledge_max_cards` cards and its own token budget; the native
    block neither gives nor takes a Knowledge place; a context reset frees the allowance."""
    from tokeneconomizer.knowledge.stage import Knowledge, workspace_id
    from tokeneconomizer.plugin.context import LiveContext
    from tokeneconomizer.plugin.hosts import ClaudeCode, Copilot, Pi
    names = ["a.txt", "b.txt", "c.txt", "d.txt"]
    enabled = learn_knowledge(tmp_path, env, repo, monkeypatch,
                              dict.fromkeys(names, "observed\n"),
                              [{"id": n[0], "claim": f"card for {n}", "source": n} for n in names])
    enabled.update(TE_KNOWLEDGE_MAX_CARDS="3", TE_KNOWLEDGE_MAX_TOKENS="300",
                   TE_MICROSKILLS="envfacts")
    src = LiveContext.build(ClaudeCode(), repo, enabled)
    dst = LiveContext.build(Pi() if host == "pi" else Copilot(), repo, enabled)
    stage = Knowledge.load(workspace_id(src.repo.label, repo), src.mech_dir)
    for fact in stage.facts.values():
        fact.life.fire_num = 9 if fact.spec["proof"][0]["path"] == "b.txt" else 5
        fact.life.fire_den = 10
    stage.save(dst.mech_dir)
    dst.store.write("injection.json", {"rendered": "# native\n- native fact\n"})
    start = {"hook_event_name": "SessionStart", "source": "startup", "session_id": "cards",
             "cwd": repo}

    def read(name, settings=enabled, sid="cards"):
        return json.dumps(_read(settings, repo, sid, name, host=host, name=tool, key="path",
                                call_id=name))

    startup = json.dumps(call(enabled, start, host=host))
    assert "native fact" in startup and "card for" not in startup
    assert "card for b.txt" in read("b.txt")           # the higher firing rate first
    assert "card for b.txt" not in read("b.txt")       # never twice in a conversation
    assert "card for a.txt" in read("a.txt")
    assert "card for c.txt" in read("c.txt")
    assert "card for d.txt" not in read("d.txt")       # three cards filled the allowance
    call(enabled, dict(start, source="clear"), host=host)
    assert "card for d.txt" in read("d.txt")
    # A fitting card has about 39 tokens; the token cap is the conversation's own.
    tight = dict(enabled, TE_KNOWLEDGE_MAX_TOKENS="61")
    assert "card for a.txt" in read("a.txt", tight, "tokens")
    assert "card for b.txt" not in read("b.txt", tight, "tokens")


def test_a_host_not_verified_and_every_other_case_inject_nothing(tmp_path, env, repo, monkeypatch):
    from tokeneconomizer.plugin.hosts import ClaudeCode
    enabled = _learn_source_knowledge(tmp_path, env, repo, monkeypatch)
    source = str(Path(repo) / "source.txt")
    # A host not verified to accept context after a tool call gets nothing.
    with monkeypatch.context() as m:
        m.setattr(ClaudeCode, "tool_context", False, raising=False)
        assert _read(enabled, repo, "u1", source) == {}
    # A failed read, a shadow run and a disabled mechanism inject nothing.
    assert _read(enabled, repo, "f1", source, event="PostToolUseFailure") == {}
    assert _read(dict(enabled, TE_SHADOW="on"), repo, "s1", source) == {}
    assert _read(dict(enabled, TE_KNOWLEDGE="off"), repo, "o1", source) == {}
    # A selection error leaves the hook's output empty.
    from tokeneconomizer.knowledge.stage import Knowledge
    with monkeypatch.context() as m:
        m.setattr(Knowledge, "load", lambda *a, **kw: 1 / 0)
        assert _read(enabled, repo, "e1", source) == {}


def test_a_read_after_a_clear_gives_the_knowledge_again(tmp_path, env, repo, monkeypatch):
    enabled = _learn_source_knowledge(tmp_path, env, repo, monkeypatch)
    source = str(Path(repo) / "source.txt")
    _read(enabled, repo, "k1", source)
    call(enabled, {"hook_event_name": "SessionStart", "source": "clear", "session_id": "k1", "cwd": repo})
    assert CLAIM in json.dumps(_read(enabled, repo, "k1", source))
    assert _logged(enabled, repo)[-1]["read_before"] is False


def test_a_later_read_flags_the_file_read_earlier_on_an_unverified_host(
        tmp_path, env, repo, monkeypatch):
    from tokeneconomizer.plugin.hosts import ClaudeCode
    enabled = _learn_source_knowledge(tmp_path, env, repo, monkeypatch)
    source = str(Path(repo) / "source.txt")

    def read_before(sid):
        out = _read(enabled, repo, sid, source)
        assert CLAIM in json.dumps(out)
        entry = _logged(enabled, repo)[-1]
        assert entry["trigger"] == "tool"
        return entry["read_before"]
    assert read_before("p1") is False
    # A host whose read cannot inject still reports the read, and the flag follows it.
    with monkeypatch.context() as m:
        m.setattr(ClaudeCode, "tool_context", False, raising=False)
        assert _read(enabled, repo, "p2", source) == {}
    assert read_before("p2") is True
