#!/usr/bin/env python3
"""Issue #6, measured on THIS checkout: is a Code Memory injection lost while a fold holds
the `mechanisms` lock?

Ticket #75 has to settle this before a campaign can be called valid: issue #76 says the
campaign validation stays blocked until #6 is resolved, or until the maintainer explicitly
accepts its measured consequences. The measurement itself has to be reproducible on the
checkout a campaign would run, so it lives here rather than in a scratch file.

What it measures, and what it does not:

  * **A** -- the lock, held the way `Store.locked("mechanisms")` holds it (a `flock` on the
    same file), while the real `PostToolUse` hook runs through the public entry point
    (`tokeneconomizer.plugin.hook.main`). Baseline first: the SAME payload with the lock
    free, which is what a delivery looks like.
  * **B** -- a REAL `fold.fold_session` in a thread, its Code Memory fold step slowed to 12 s
    to stand for the paid side call the fold makes while it holds the lock
    (`sidecall.TIMEOUT_S` is 180 s in production, so 12 s is a mild case), and the same
    `PostToolUse` fired concurrently.

Both use the suite's own fixtures (`learn_code_memory`, `call`, `store_for`, `trap_session`),
one learned card covering `accounting.py`, and a fake runner: no model is called, no network
is reached, and everything is written under one `mkdtemp` that is removed at the end.

A verdict is a MEASUREMENT, not an assertion: `LOSS OBSERVED` means the hook answered `{}`
after ~10 s and recorded the RuntimeError; `NO LOSS` means the card came back, which is what
a fixed #6 would print. Either way this exits 0 -- it is a diagnosis, and a fix must not have
to edit the diagnosis to keep the suite green.

Run it from anywhere:

    python3 experiments/scripts/diagnose_issue6.py            # human-readable
    python3 experiments/scripts/diagnose_issue6.py --json     # also one JSON line
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tests")]

from tokeneconomizer.plugin import fold, hook, judge, sidecall      # noqa: E402
from tokeneconomizer.plugin.context import LiveContext             # noqa: E402
from tokeneconomizer.plugin.hosts import HOSTS                     # noqa: E402
from tokeneconomizer.plugin.paths import state_root               # noqa: E402
from tokeneconomizer.plugin.store import _try_lock, _unlock        # noqa: E402
from test_code_memory_workflow import learn_code_memory                # noqa: E402
from test_live_hooks import call, store_for, trap_session          # noqa: E402

CARD = "card for accounting.py"
LOCKED = "a fold of this repository's sessions holds its state"
# The default `Store.locked` wait (`store.py`), i.e. how long the hook waits before giving up.
LOCK_WAIT_S = 10.0
SLOW_FOLD_S = 12.0


class _Patch:
    """The one thing `learn_code_memory` asks of pytest's `monkeypatch`: `setattr`."""

    def setattr(self, target, name, value):
        setattr(target, name, value)


def _sandbox():
    """The suite's autouse guards, which do not apply to a script: a private HOME (so no
    history import reads the person's own agent logs) and inert side calls (so nothing can
    reach a model)."""
    home = tempfile.mkdtemp(prefix="te-issue6-home-")
    for name in ("HOME", "USERPROFILE"):
        os.environ[name] = home
    os.environ["CLAUDE_CONFIG_DIR"] = os.path.join(home, ".claude")
    judge.spawn_job = judge.run_job
    for name in ("claude_call", "codex_call", "copilot_call", "droid_call", "grok_call",
                 "hermes_call", "pi_call"):
        setattr(sidecall, name, lambda *a, **k: ("", None))
    setattr(sidecall, "fm_call", lambda *a, **k: (None, 0))
    sidecall._fm_ok = {}
    return home


def _env(tmp):
    return {"TOKENECONOMIZER_HOME": os.path.join(tmp, "home"), "TE_FOLD_SYNC": "1",
            "TE_TOOLPRUNE_QUIET_MINUTES": "0", "TE_MICROSKILLS": "envfacts",
            "GIT_CEILING_DIRECTORIES": tmp, "PATH": os.environ.get("PATH", "")}


def _repo(tmp):
    root = os.path.join(tmp, "repo")
    os.makedirs(os.path.join(root, ".git", "info"), exist_ok=True)
    with open(os.path.join(root, ".git", "HEAD"), "w", encoding="utf-8") as fh:
        fh.write("ref: refs/heads/main\n")
    with open(os.path.join(root, ".git", "config"), "w", encoding="utf-8") as fh:
        fh.write('[remote "origin"]\n\turl = https://github.com/acme/widget.git\n')
    with open(os.path.join(root, "pyproject.toml"), "w", encoding="utf-8") as fh:
        fh.write("[project]\nname='w'\n")
    return root


def _learn(tmp, env, repo):
    """One learned card covering `accounting.py`, through the product's own five-session
    learning path (the fixture the Code Memory tests use), with a canned proposer."""
    enabled = learn_code_memory(
        _P(tmp), env, repo, _Patch(), {"accounting.py": "observed\n"},
        [{"id": "acc", "claim": CARD, "source": "accounting.py"}])
    enabled.update(TE_CODE_MEMORY_MAX_CARDS="3", TE_CODE_MEMORY_MAX_TOKENS="1000")
    return dict(enabled, TE_CODE_MEMORY="on")


class _P:
    """`tmp_path`: the fixture calls `tmp_path / "name.jsonl"` and writes through it."""

    def __init__(self, tmp):
        self.tmp = tmp

    def __truediv__(self, name):
        return _P(os.path.join(self.tmp, name))

    def __str__(self):
        return self.tmp

    def write_text(self, text, encoding="utf-8"):
        with open(self.tmp, "w", encoding=encoding) as fh:
            fh.write(text)
        return self


def _post_tool(enabled, repo, sid, tool_use_id):
    """One `PostToolUse` on the file the card covers, through the real hook entry point."""
    return call(enabled, {
        "hook_event_name": "PostToolUse", "session_id": sid, "cwd": repo,
        "tool_name": "Read", "tool_input": {"file_path": f"{repo}/accounting.py"},
        "tool_use_id": tool_use_id, "tool_response": {"content": "observed"}})


def _errors_log(enabled):
    try:
        with open(os.path.join(state_root(enabled), "errors.log"), encoding="utf-8") as fh:
            return fh.read()
    except OSError:
        return ""


def _hold_mechanisms(store):
    """Take `mechanisms` exactly as `Store.locked("mechanisms")` does: one `flock`."""
    holder = open(store.path(".mechanisms.lock"), "a+")
    _try_lock(holder)
    return holder


def _mechanisms_held(store):
    """Is `.mechanisms.lock` held? `flock` is per open file description, so a second fd in
    this process conflicts with the holder's."""
    try:
        fh = open(store.path(".mechanisms.lock"), "a+")
    except OSError:
        return True
    try:
        _try_lock(fh)
        return False
    except OSError:
        return True
    finally:
        try:
            _unlock(fh)
        except OSError:
            pass
        fh.close()


def measure(tmp):
    """Both measurements; returns one dict of the facts, plus a verdict."""
    env = _env(tmp)
    repo = _repo(tmp)
    enabled = _learn(tmp, env, repo)
    store = store_for(enabled, repo)
    out = {"baseline_delivers": False, "a": {}, "b": {}}

    # Baseline: the same payload with the lock free is a delivery. Without this, "{}" below
    # could equally be a card that never covered the file.
    base = json.dumps(_post_tool(enabled, repo, "s-base", "tu-base"))
    out["baseline_delivers"] = CARD in base
    print(f"[baseline] lock free -> {base[:160]}")

    # ---- A: the lock, held by hand -------------------------------------------------------
    holder = _hold_mechanisms(store)
    try:
        held = _mechanisms_held(store)
        t0 = time.time()
        answer = _post_tool(enabled, repo, "s-locked", "tu-locked")
        out["a"] = {"held": held, "seconds": round(time.time() - t0, 2),
                    "delivered": CARD in json.dumps(answer),
                    "answer": answer}
        print(f"[A] .mechanisms.lock held={held}; hook answered in "
              f"{out['a']['seconds']}s -> {json.dumps(answer)[:160]}")
        if LOCKED in _errors_log(enabled):
            print("[A] errors.log records: " + LOCKED)
            out["a"]["error_recorded"] = True
    finally:
        _unlock(holder)
        holder.close()
    after = json.dumps(_post_tool(enabled, repo, "s-after", "tu-after"))
    out["a"]["next_call_delivers"] = CARD in after
    print(f"[A] the next PostToolUse, lock released -> {after[:160]}")

    # ---- B: a REAL fold, holding the lock across its paid step ---------------------------
    ctx = LiveContext.build(HOSTS["claude"](), repo, enabled)
    transcript = trap_session(str(os.path.join(tmp, "slate.jsonl")), repo, 0)
    call(enabled, {"hook_event_name": "SessionStart", "session_id": "slate",
                   "transcript_path": transcript, "cwd": repo, "source": "startup"})
    sess = store.read(os.path.join("sessions", "slate.json")) or {}
    sess["ended"] = True
    sess["transcript"] = transcript
    store.write(os.path.join("sessions", "slate.json"), sess)
    pending = "slate" in fold.pending_sessions(ctx)
    print(f"[B] one ended, unfolded session is pending={pending}")

    from tokeneconomizer.code_memory import fold as code_memory_fold
    original = code_memory_fold.fold_code_memory

    def slow(*a, **kw):
        time.sleep(SLOW_FOLD_S)
        return original(*a, **kw)

    code_memory_fold.fold_code_memory = slow
    result = {}

    def run_fold():
        result["record"] = fold.fold_session(ctx, "slate")

    thread = threading.Thread(target=run_fold)
    try:
        thread.start()
        deadline = time.time() + LOCK_WAIT_S
        while not _mechanisms_held(store) and time.time() < deadline:
            time.sleep(0.02)
        held = _mechanisms_held(store)
        t0 = time.time()
        answer = _post_tool(enabled, repo, "s-b", "tu-b")
        out["b"] = {"fold_held_lock": held, "seconds": round(time.time() - t0, 2),
                    "delivered": CARD in json.dumps(answer), "answer": answer,
                    "pending_before": pending}
        print(f"[B] real fold_session holds the lock={held}; hook answered in "
              f"{out['b']['seconds']}s -> {json.dumps(answer)[:160]}")
        if LOCKED in _errors_log(enabled):
            out["b"]["error_recorded"] = True
    finally:
        thread.join(timeout=120)
        code_memory_fold.fold_code_memory = original
    out["b"]["fold_completed"] = result.get("record") is not None
    out["b"]["lock_released"] = not _mechanisms_held(store)
    after = json.dumps(_post_tool(enabled, repo, "s-b2", "tu-b2"))
    out["b"]["next_call_delivers"] = CARD in after
    print(f"[B] fold completed={out['b']['fold_completed']} and released the lock="
          f"{out['b']['lock_released']}; the next PostToolUse -> {after[:160]}")

    lost = [name for name in ("a", "b")
            if not out[name]["delivered"] and out[name]["seconds"] >= LOCK_WAIT_S - 1]
    out["verdict"] = ("LOSS OBSERVED" if lost and out["baseline_delivers"] else
                      "NO LOSS" if out["baseline_delivers"] else "INCONCLUSIVE")
    out["lost_where"] = lost
    return out


def _sha():
    try:
        return subprocess.run(["git", "-C", ROOT, "rev-parse", "HEAD"], capture_output=True,
                              text=True, timeout=30).stdout.strip() or "unknown"
    except (OSError, subprocess.SubprocessError):
        return "unknown"


def main(argv):
    home = _sandbox()
    tmp = tempfile.mkdtemp(prefix="te-issue6-")
    try:
        print(f"[#6] checkout {ROOT}\n[#6] HEAD     {_sha()}")
        facts = measure(tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        shutil.rmtree(home, ignore_errors=True)
    print()
    print(f"[#6] baseline delivery: {facts['baseline_delivers']}")
    for name in ("a", "b"):
        m = facts[name]
        print(f"[#6] {name.upper()}: delivered={m.get('delivered')} "
              f"waited={m.get('seconds')}s error_recorded={bool(m.get('error_recorded'))} "
              f"next_call_delivers={m.get('next_call_delivers')}")
    print(f"[#6] VERDICT: {facts['verdict']}"
          + (f" (no delivery while the lock was held: {', '.join(facts['lost_where'])})"
             if facts["lost_where"] else ""))
    if "--json" in argv:
        print(json.dumps({k: v for k, v in facts.items() if k != "answer"}))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
