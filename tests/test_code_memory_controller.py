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


def cover(enabled, repo, path, claim):
    """Commit one card covering `path` to the repository's Code Memory state, as a fold would:
    a complete file proof over the file as it is now."""
    from tokeneconomizer.code_memory.proof import file_proof
    from tokeneconomizer.code_memory.stage import CodeMemory
    from tokeneconomizer.plugin.context import LiveContext
    from tokeneconomizer.plugin.hosts import ClaudeCode
    (Path(repo) / path).parent.mkdir(parents=True, exist_ok=True)
    if not (Path(repo) / path).exists():
        (Path(repo) / path).write_text("observed\n")
    ctx = LiveContext.build(ClaudeCode(), repo, enabled)
    stage = CodeMemory.load(ctx.repo.key, ctx.mech_dir)
    stage.facts[path] = CodeMemory.FACT_CLS(
        {"id": path, "claim": claim, "injection": claim, "detector": {},
         "proof": [file_proof(repo, path, (Path(repo) / path).read_bytes(), complete=True)],
         "provenance": {"sources": [{"path": path, "session": "s0"}]}})
    stage.save(ctx.mech_dir)


def _search_spy(monkeypatch):
    """Count every run of the mention search, passing each through to the real one."""
    import tokeneconomizer.code_memory.mentions as mentions_mod
    real, calls = mentions_mod.named_files, []

    def counting(host, p, signals=(), cwd="", root=""):
        calls.append(p)
        return real(host, p, signals, cwd=cwd, root=root)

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
    cover(code_memory_on, repo, "source.txt", "Source is observed")
    calls = _search_spy(monkeypatch)
    out = behind_the_lock(code_memory_on, _post(repo, "once", "cat source.txt"), sid="once")
    assert "Source is observed" in json.dumps(out)
    doc = store_for(code_memory_on, repo).read("sessions/once.json")
    assert doc.get("files_named") == ["source.txt"] and doc.get("code_memory_given")
    assert len(calls) == 1


def test_a_fold_between_the_detection_and_the_selection_is_selected_on(
        repo, monkeypatch, code_memory_on):
    """The selection runs under the mechanisms lock against the state as it is then: a fold
    that commits after the event's detection adds what the call names, and the mentions are
    recomputed there -- the newly covered file's card is given with the one detected first."""
    (Path(repo) / "a.txt").write_text("one\n")
    (Path(repo) / "b.txt").write_text("two\n")
    cover(code_memory_on, repo, "a.txt", "card for a.txt")
    calls = []
    # The state change lands between the detection and the selection: after the search has
    # answered with the coverage it was given, and before the lock is taken.
    import tokeneconomizer.code_memory.mentions as mentions_mod
    real = mentions_mod.named_files

    def folding(host, p, signals=(), cwd="", root=""):
        found = real(host, p, signals, cwd=cwd, root=root)
        if not calls:
            cover(code_memory_on, repo, "b.txt", "card for b.txt")
        calls.append(p)
        return found

    monkeypatch.setattr(mentions_mod, "named_files", folding)
    out = json.dumps(call(code_memory_on, _post(repo, "s", "cat a.txt b.txt")))
    assert "card for a.txt" in out and "card for b.txt" in out
    assert len(calls) == 2       # the event's detection, then the one under the lock


def test_a_replayed_event_searches_for_its_mentions_again(env, repo, monkeypatch,
                                                           code_memory_on, short_waits):  # noqa: F401
    """A queued event is replayed by a later hook of its session, and its mentions are
    searched again there: a card that covers what the call names only after the event was
    queued still reaches the `files_named` record, while a replay never injects."""
    calls = _search_spy(monkeypatch)
    assert behind_the_lock(code_memory_on, _post(repo, "replay", "cat source.txt"),
                           sid="replay") == {}
    assert waiting(env, sid="replay") == 1 and len(calls) == 1
    cover(code_memory_on, repo, "source.txt", "Source is observed")
    # Any later hook of the session applies the queue before its own event.
    assert call(code_memory_on, {"hook_event_name": "UserPromptSubmit",
                               "session_id": "replay", "cwd": repo,
                               "prompt": "go on"}) == {}
    assert waiting(env, sid="replay") == 0 and len(calls) == 2
    doc = store_for(env, repo).read("sessions/replay.json")
    assert doc.get("files_named") == ["source.txt"]
    assert "code_memory_given" not in doc
    assert not [e for e in store_for(env, repo).read_lines("events.jsonl")
                if e["kind"] == "code_memory"]


def test_a_fresh_conversation_resets_code_memory_tracking_and_nothing_else(
        repo, code_memory_on):
    """The session keys a fresh conversation drops are Code Memory's alone: what it was given,
    what that cost, the blocks a compaction tracked and the files it named go -- including the
    earlier name of that list -- and the rest of the session's record stays. The new
    conversation then has its whole allowance again."""
    cover(code_memory_on, repo, "source.txt", "Source is observed")
    assert "Source is observed" in json.dumps(
        call(code_memory_on, _post(repo, "fresh", "cat source.txt")))
    doc = store_for(code_memory_on, repo).read("sessions/fresh.json")
    assert doc["code_memory_given"] and doc["files_named"] == ["source.txt"]
    doc["files_read"] = ["source.txt"]        # a state an earlier version wrote
    doc.pop("files_named")
    store_for(code_memory_on, repo).write("sessions/fresh.json", doc)

    call(code_memory_on, {"hook_event_name": "SessionStart", "source": "clear",
                        "session_id": "fresh", "cwd": repo})
    doc = store_for(code_memory_on, repo).read("sessions/fresh.json")
    for key in ("code_memory_given", "code_memory_tokens", "code_memory_read_blocks",
                "files_named", "files_read"):
        assert key not in doc
    assert doc["session_id"] == "fresh" and doc["source"] == "clear"
    assert "Source is observed" in json.dumps(
        call(code_memory_on, _post(repo, "fresh", "cat source.txt")))
