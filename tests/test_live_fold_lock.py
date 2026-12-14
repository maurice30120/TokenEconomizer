"""The fold's shared mechanisms lock: without it, no mechanism writes and the session waits.

A fold rewrites every mechanism's state -- micro-skills, tool pruning and Code Memory -- inside the
repository's one `mechanisms` lock, and so does a live Code Memory injection, `te code-memory
forget` and a pending deny list. A fold that ran without the lock would rewrite state from a
stale read, losing whatever the other writer just committed, and would then record the session
as folded so that nothing retried it. These tests hold the lock from another writer, drive the
fold's own entry points and the exposed manual operations, then release it and let the native
retry (`fold.pending_sessions`, the next session start, `te fold`) fold the session once.
"""
import contextlib
import glob
import json
import os
import time
from pathlib import Path

import pytest

from tokeneconomizer.plugin import fold, hosts
from tokeneconomizer.plugin.context import LiveContext
from tokeneconomizer.plugin.store import Store, _try_lock, _unlock

from tests.test_live_hooks import call, env, repo, run_session, store_for, trap_session  # noqa: F401

SHORT_WAIT_S = 0.2      # a lock wait short enough that a lock a test holds costs it nothing


@pytest.fixture
def mechanisms(monkeypatch):
    """The mechanisms lock's wait, short enough that a held lock costs a test nothing."""
    monkeypatch.setattr(fold, "MECHANISMS_LOCK_WAIT_S", SHORT_WAIT_S)


@pytest.fixture
def short_lock(monkeypatch):
    """Every default lock wait, short: a command whose call site names no wait cannot hang a
    test on a lock the test holds itself."""
    real = Store.locked

    def short(self, name="state", timeout=SHORT_WAIT_S):
        return real(self, name, timeout=min(timeout, SHORT_WAIT_S))
    monkeypatch.setattr(Store, "locked", short)


@pytest.fixture
def code_memory(env):
    """Code Memory on, and nothing else, so the fold's Code Memory step is what is asserted."""
    return dict(env, TE_CODE_MEMORY="on", TE_MICROSKILLS="off", TE_LOOPGUARD="off",
                TE_TOOLPRUNE="off")


def code_memory_state(store):
    """The Code Memory state document this repository's folds wrote, or None when none did."""
    found = glob.glob(store.path("mechanisms", "code_memory_state", "*.json"))
    assert len(found) <= 1, found
    return json.load(open(found[0], encoding="utf-8")) if found else None


@contextlib.contextmanager
def held(base):
    """The mechanisms lock, taken as another writer takes it, for the duration of a block."""
    path = os.path.join(base, ".mechanisms.lock")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fh = open(path, "a+")
    _try_lock(fh)
    try:
        yield
    finally:
        _unlock(fh)
        fh.close()


def read_session_log(path, repo, i):
    """One session's log: a prompt and a complete read of the repository's `source.txt`."""
    content = "observed\n"
    events = [
        {"type": "user", "timestamp": "2026-12-01T10:00:00.000Z",
         "message": {"role": "user", "content": [{"type": "text", "text": f"look {i}"}]}},
        {"type": "assistant", "message": {"content": [{
            "type": "tool_use", "id": "r", "name": "Read",
            "input": {"file_path": os.path.join(repo, "source.txt")}}]}},
        {"type": "user", "message": {"content": [{
            "type": "tool_result", "tool_use_id": "r", "content": content}]},
         "toolUseResult": {"type": "text", "file": {
             "filePath": os.path.join(repo, "source.txt"), "content": content,
             "startLine": 1, "numLines": 1, "totalLines": 1}}},
    ]
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(json.dumps(event) for event in events) + "\n")
    return str(path)


def test_a_fold_that_cannot_take_the_mechanisms_lock_writes_nothing_and_waits(
        env, repo, tmp_path, mechanisms):  # noqa: F811
    """The fold lock alone does not let a fold write: while another writer holds the mechanisms
    lock, the fold writes no mechanism's state and the session stays unfolded, for the native
    retry that folds it once the lock is free."""
    t = trap_session(str(tmp_path / "s.jsonl"), repo, 0)
    base = {"session_id": "s", "transcript_path": t, "cwd": repo}
    call(env, dict(base, hook_event_name="SessionStart", source="startup"))
    st = store_for(env, repo)
    ctx = LiveContext.build(hosts.ClaudeCode(), repo, env)
    with held(st.base):
        call(env, dict(base, hook_event_name="SessionEnd", reason="other"))   # folds inline
        assert st.read_lines("ledger.jsonl") == []
        assert "s" not in (st.read("folded.json") or {})
        assert "s" in fold.pending_sessions(ctx)
        assert not os.path.exists(st.path("injection.json"))
        assert not os.path.exists(st.path("untool.json"))
    assert fold.fold_session(ctx, "s") is not None
    assert [rec["session_id"] for rec in st.read_lines("ledger.jsonl")] == ["s"]
    assert "s" in st.read("folded.json")
    assert os.path.exists(st.path("injection.json")) and os.path.exists(st.path("untool.json"))
    assert fold.fold_session(ctx, "s") is None                  # folded exactly once


def test_a_code_memory_fold_waits_and_its_retry_folds_the_session_once(
        code_memory, repo, tmp_path, mechanisms):  # noqa: F811
    """Code Memory's state is one of the mechanisms' documents: a fold that cannot take the lock
    writes none of it and deletes no read capture, so the Code Memory of the session is still to
    be learned; the next session start, the native retry, folds it once -- absorbed into the
    session digest once, with the mechanisms' state and accounting carried on from there."""
    (Path(repo) / "source.txt").write_text("observed\n")
    first = read_session_log(str(tmp_path / "k0.jsonl"), repo, 0)
    call(code_memory, {"hook_event_name": "SessionStart", "source": "startup",
                     "session_id": "s0", "transcript_path": first, "cwd": repo})
    st = store_for(code_memory, repo)
    with held(st.base):
        call(code_memory, {"hook_event_name": "SessionEnd", "reason": "other",
                         "session_id": "s0", "transcript_path": first, "cwd": repo})
        assert code_memory_state(st) is None              # nothing of Code Memory's was written
        assert st.read_lines("ledger.jsonl") == []
    second = read_session_log(str(tmp_path / "k1.jsonl"), repo, 1)
    run_session(code_memory, repo, "s1", second)         # its start retries s0, then folds s1
    ledger = st.read_lines("ledger.jsonl")
    assert [rec["session_id"] for rec in ledger] == ["s0", "s1"]
    assert all("code_memory" in rec for rec in ledger)
    state = code_memory_state(st)
    assert [unit["session"] for unit in state["digest"]["sessions"]] == ["s0", "s1"]
    ctx = LiveContext.build(hosts.ClaudeCode(), repo, code_memory)
    assert fold.fold_session(ctx, "s0") is None        # folded once: nothing to redo
    assert st.read_lines("ledger.jsonl") == ledger
    assert code_memory_state(st) == state


def test_a_pending_deny_list_is_not_written_without_the_mechanisms_lock(
        env, repo, mechanisms):  # noqa: F811
    """`toolprune apply-pending` -- the waiter a fold leaves, and the one a person runs --
    rewrites tool pruning's state from what it reads under the mechanisms lock. A busy lock
    writes neither the settings file nor that state: it asks to be looked at again, and the
    look after the release applies the list."""
    from tokeneconomizer.plugin import denylist
    st = store_for(env, repo)
    st.write("untool.json", {"auto_pending": {"items": ["Workflow", "CronCreate"],
                                              "root": repo, "since": time.time() - 3700},
                             "proposal": ["Workflow", "CronCreate"]})
    before = st.read("untool.json")
    ctx = LiveContext.build(hosts.ClaudeCode(), repo, env)
    with held(st.base):
        assert fold.apply_pending(ctx) == fold.WAITER_POLL_S
        assert not os.path.exists(denylist.settings_path(repo))
        assert st.read("untool.json") == before
    assert fold.apply_pending(ctx) is None
    assert sorted(json.load(open(denylist.settings_path(repo)))["permissions"]["deny"]) == [
        "CronCreate", "Workflow"]
    assert "auto_pending" not in st.read("untool.json")


def test_te_code_memory_forget_changes_nothing_without_the_mechanisms_lock(
        code_memory, repo, monkeypatch, capsys, short_lock):  # noqa: F811
    """`te code-memory forget` is the exposed manual write of Code Memory's state, and takes the
    mechanisms lock as the fold does: a busy lock changes nothing and says so, and the same
    command goes through once the holder releases it."""
    from tests.test_code_memory_controller import cover
    from tokeneconomizer.plugin import cli
    cover(code_memory, repo, "source.txt", "Source is observed")
    st = store_for(code_memory, repo)
    (state_file,) = glob.glob(st.path("mechanisms", "code_memory_state", "*.json"))
    before = open(state_file, encoding="utf-8").read()
    for key, value in code_memory.items():
        monkeypatch.setenv(key, value)

    def te(*argv):
        capsys.readouterr()
        code = cli.main(["--host", "claude", "--cwd", repo, *argv])
        return code, capsys.readouterr().out
    with held(st.base):
        code, out = te("code-memory", "forget", "source.txt")
        assert code == 1 and "not changed" in out
        assert open(state_file, encoding="utf-8").read() == before
    assert te("code-memory", "forget", "source.txt")[0] == 0
    assert set(json.load(open(state_file, encoding="utf-8"))["forgotten"]) == {"source.txt"}


def test_a_live_injection_reads_the_published_state_without_the_mechanisms_lock(
        code_memory, repo, short_lock):  # noqa: F811
    """#6: the selection takes NO part of the mechanisms lock a fold holds. It reads the last
    published stock -- publication is atomic, so the read sees the state before or after a fold,
    never a half-written file -- and a call that names a covered file is given its card while
    the fold still runs, with its allowance advanced and no contention error. Waiting for the
    lock is what lost that card, and it arrived on the call after."""
    from tests.test_code_memory_controller import cover
    cover(code_memory, repo, "source.txt", "Source is observed")
    st = store_for(code_memory, repo)
    (stock_path,) = glob.glob(st.path("mechanisms", "code_memory_state", "*.json"))
    stock = open(stock_path, "rb").read()

    def post(sid):
        return {"hook_event_name": "PostToolUse", "session_id": sid, "cwd": repo,
                "tool_name": "Bash", "tool_input": {"command": "cat source.txt"},
                "tool_response": {"content": "ok"}}
    with held(st.base):
        started = time.time()
        out = json.dumps(call(code_memory, post("waiting")))
        took = time.time() - started
        assert "Source is observed" in out
        doc = st.read("sessions/waiting.json") or {}
        assert doc.get("code_memory_given"), "the allowance advanced under the fold's lock"
    assert took < 5.0, f"the hook never waited on the fold's lock ({took:.2f}s)"
    # Selecting wrote no state of its own: the stock is byte for byte what the fold published.
    assert open(stock_path, "rb").read() == stock
