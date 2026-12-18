"""The Code Memory controller: one mention search per event, recomputed only when it must be.

The native live controller delegates Code Memory's work to `code_memory.controller` and keeps
only its connectors (#32); these tests pin the delivery rule that delegation must keep. A
PostToolUse's mentions are detected once and reused by every caller -- the hookqueue's
decision to wait, the `files_named` record, the injection -- and the detection runs again
only where its answer could have changed: when a fold commits between the detection and the
selection under the mechanisms lock, and when a queued event is replayed by a later hook.
The seam the tests instrument is the mention search itself (`code_memory.mentions.named_files`);
everything else is asserted as behaviour the host or the session can see.
"""
import json
from pathlib import Path

import pytest

from tests.test_hook_queue import behind_the_lock, short_waits, waiting  # noqa: F401
from tests.test_live_hooks import call, env, repo, store_for  # noqa: F401


@pytest.fixture
def code_memory_on(env):
    return dict(env, TE_CODE_MEMORY="on", TE_MICROSKILLS="off", TE_LOOPGUARD="off",
                TE_TOOLPRUNE="off")


def cover(enabled, repo, path, claim, symbol="observed", host=None):
    """Commit one card covering the declaration `symbol` in `path` to the repository's Code
    Memory state, as a fold would under the single six-field contract (#247): a symbol proof
    over the declaration as the file holds it now. A file no grammar covers -- a `.txt` -- can
    hold no symbol proof, so callers name a declared `.py` file; the file itself stays the
    mention that makes the card eligible. The stock is the host's (`host` defaults to Claude
    Code), so a test that drives another host asks for that host's state."""
    from tokeneconomizer.code_memory.proof import symbol_proof
    from tokeneconomizer.code_memory.stage import CodeMemory
    from tokeneconomizer.plugin.context import LiveContext
    from tokeneconomizer.plugin.hosts import ClaudeCode
    (Path(repo) / path).parent.mkdir(parents=True, exist_ok=True)
    if not (Path(repo) / path).exists():
        (Path(repo) / path).write_text(f"def {symbol}():\n    return 1\n")
    ctx = LiveContext.build(host or ClaudeCode(), repo, enabled)
    stage = CodeMemory.load(ctx.repo.key, ctx.mech_dir)
    proof = symbol_proof(repo, path, (Path(repo) / path).read_bytes(), symbol)
    assert proof is not None          # the fixture plants a contract that really verifies
    stage.facts[path] = CodeMemory.FACT_CLS(
        {"id": path, "claim": claim, "injection": claim, "detector": {},
         "proof": [proof],
         "provenance": {"sources": [{"path": path, "session": "s0"}]}})
    stage.save(ctx.mech_dir)


def _search_spy(monkeypatch):
    """Count every run of the mention search, passing each through to the real one."""
    import tokeneconomizer.code_memory.mentions as mentions_mod
    real, calls = mentions_mod.named_files, []

    def counting(host, p, signals=(), cwd="", root="", vetoes=None):
        calls.append(p)
        return real(host, p, signals, cwd=cwd, root=root, vetoes=vetoes)

    monkeypatch.setattr(mentions_mod, "named_files", counting)
    return calls


def _post(repo, sid, command):
    return {"hook_event_name": "PostToolUse", "session_id": sid, "cwd": repo,
            "tool_name": "Bash", "tool_input": {"command": command},
            "tool_response": {"content": "ok"}}


def test_one_tool_event_searches_for_its_mentions_once(repo, monkeypatch, code_memory_on,
                                                       short_waits):  # noqa: F401
    """The queue decision, the `files_named` record and the injection all ask what one call
    names; without a concurrent change they share a single search, not one each. Driven with
    the session's lock held, so the hook misses it and the queue decision asks first."""
    cover(code_memory_on, repo, "source.py", "Source is observed")
    calls = _search_spy(monkeypatch)
    out = behind_the_lock(code_memory_on, _post(repo, "once", "cat source.py"), sid="once")
    assert "Source is observed" in json.dumps(out)
    doc = store_for(code_memory_on, repo).read("sessions/once.json")
    assert doc.get("files_named") == ["source.py"] and doc.get("code_memory_given")
    assert len(calls) == 1


def test_a_fold_between_the_detection_and_the_selection_is_selected_on(
        repo, monkeypatch, code_memory_on):
    """The selection runs under the mechanisms lock against the state as it is then: a fold
    that commits after the event's detection adds what the call names, and the mentions are
    recomputed there -- the newly covered file's card is given with the one detected first."""
    cover(code_memory_on, repo, "a.py", "card for a.py")
    calls = []
    # The state change lands between the detection and the selection: after the search has
    # answered with the coverage it was given, and before the lock is taken.
    import tokeneconomizer.code_memory.mentions as mentions_mod
    real = mentions_mod.named_files

    def folding(host, p, signals=(), cwd="", root="", vetoes=None):
        found = real(host, p, signals, cwd=cwd, root=root, vetoes=vetoes)
        if not calls:
            cover(code_memory_on, repo, "b.py", "card for b.py")
        calls.append(p)
        return found

    monkeypatch.setattr(mentions_mod, "named_files", folding)
    out = json.dumps(call(code_memory_on, _post(repo, "s", "cat a.py b.py")))
    assert "card for a.py" in out and "card for b.py" in out
    assert len(calls) == 2       # the event's detection, then the one under the lock


def test_a_replayed_event_searches_for_its_mentions_again(env, repo, monkeypatch,
                                                           code_memory_on, short_waits):  # noqa: F401
    """A queued event is replayed by a later hook of its session, and its mentions are
    searched again there: a card that covers what the call names only after the event was
    queued still reaches the `files_named` record, while a replay never injects."""
    calls = _search_spy(monkeypatch)
    assert behind_the_lock(code_memory_on, _post(repo, "replay", "cat source.py"),
                           sid="replay") == {}
    assert waiting(env, sid="replay") == 1 and len(calls) == 1
    cover(code_memory_on, repo, "source.py", "Source is observed")
    # Any later hook of the session applies the queue before its own event.
    assert call(code_memory_on, {"hook_event_name": "UserPromptSubmit",
                               "session_id": "replay", "cwd": repo,
                               "prompt": "go on"}) == {}
    assert waiting(env, sid="replay") == 0 and len(calls) == 2
    doc = store_for(env, repo).read("sessions/replay.json")
    assert doc.get("files_named") == ["source.py"]
    assert "code_memory_given" not in doc
    assert not [e for e in store_for(env, repo).read_lines("events.jsonl")
                if e["kind"] == "code_memory"]


def test_a_fresh_conversation_resets_code_memory_tracking_and_nothing_else(
        repo, code_memory_on):
    """The session keys a fresh conversation drops are Code Memory's alone: what it was given,
    what that cost, the blocks a compaction tracked and the files it named go, and the rest of
    the session's record stays. The new conversation then has its whole allowance again."""
    cover(code_memory_on, repo, "source.py", "Source is observed")
    assert "Source is observed" in json.dumps(
        call(code_memory_on, _post(repo, "fresh", "cat source.py")))
    doc = store_for(code_memory_on, repo).read("sessions/fresh.json")
    assert doc["code_memory_given"] and doc["files_named"] == ["source.py"]

    call(code_memory_on, {"hook_event_name": "SessionStart", "source": "clear",
                        "session_id": "fresh", "cwd": repo})
    doc = store_for(code_memory_on, repo).read("sessions/fresh.json")
    for key in ("code_memory_given", "code_memory_tokens", "code_memory_read_blocks",
                "files_named"):
        assert key not in doc
    assert doc["session_id"] == "fresh" and doc["source"] == "clear"
    assert "Source is observed" in json.dumps(
        call(code_memory_on, _post(repo, "fresh", "cat source.py")))
