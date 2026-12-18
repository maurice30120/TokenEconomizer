"""One logical repository, one stock: what one checkout learned, another checkout is given.

A repository has one native identity however it is checked out -- its normalized `origin` when
it has one, else the real path of its main checkout (`plugin.paths.repo_identity`), per host.
Code Memory is filed under that identity, so a card learned in a clone or a linked worktree is
found from the other checkouts of the same repository and re-validated against the code really
present in the checkout that would deliver it: a card the target code no longer holds is masked
there, never erased, and comes back with the code. Distinct repositories, distinct hosts and the
stock an earlier version filed per checkout stay out of reach.

The entry points are the ones Code Memory always has: the fold of a finished session, and the
PostToolUse of a tool call that names a covered file.
"""
import json
import os
from pathlib import Path

import pytest

from tests.test_code_memory_proof import SIX_FIELDS
from tests.test_code_memory_workflow import claude_prompt, claude_read
from tests.test_live_hooks import call, env, repo, run_session  # noqa: F401

REMOTE = "https://github.com/acme/widget.git"


@pytest.fixture
def code_memory_on(env):
    """Code Memory on, and nothing else, so a hook call shows Code Memory alone."""
    return dict(env, TE_CODE_MEMORY="on", TE_MICROSKILLS="off", TE_LOOPGUARD="off",
                TE_TOOLPRUNE="off")


def other_checkout(tmp_path, name="other", remote=REMOTE):
    """One more checkout of the logical repository `remote` names, in its own folder: what a
    second clone, or a worktree made by `git worktree add`, looks like to the native identity."""
    root = tmp_path / name
    (root / ".git").mkdir(parents=True)
    (root / ".git" / "HEAD").write_text("ref: refs/heads/main\n")
    (root / ".git" / "config").write_text(f'[remote "origin"]\n\turl = {remote}\n')
    return root


def planted(monkeypatch, claim="Source is observed", fid="k", ref="s0/0.0", symbol="observed"):
    """Answer every proposer call with one candidate citing `ref`, naming the declaration
    `symbol`, as the shared proposer would. A citation names a declaration because a complete
    read proves only its declarations -- a candidate naming none is refused `symbol-needed`, and
    a card is never learned. The candidates are the real ones admission reads: no model is ever
    called."""
    from tokeneconomizer.plugin import sidecall
    source = {"ref": ref} if symbol is None else {"ref": ref, "symbol": symbol}
    candidate = {"id": fid, "claim": claim, "injection": claim,
                 "sources": [source], "detector": {"kind": "proof"}}
    monkeypatch.setattr(sidecall, "runner_for",
                        lambda *a, **kw: lambda *a: (json.dumps({"facts": [candidate]}), 0))
    return candidate


def read_session(enabled, root, tmp_path, sid, name="source.py"):
    """One finished session in `root` that read `name` completely; its fold runs inline."""
    events = [claude_prompt(f"read {name}"), *claude_read(Path(root), name)]
    path = tmp_path / f"{sid}.jsonl"
    path.write_text("\n".join(map(json.dumps, events)))
    run_session(enabled, str(root), sid, str(path))


def mention(root, sid, name="source.py"):
    """The PostToolUse of a call that names `name` in `root`: what a card follows."""
    return {"hook_event_name": "PostToolUse", "session_id": sid, "cwd": str(root),
            "tool_name": "Read", "tool_input": {"file_path": name},
            "tool_response": {"content": "observed"}}


def cards(enabled, root, sid, name="source.py"):
    """What the call naming `name` is given in `root`, as the hook's own JSON text."""
    return json.dumps(call(enabled, mention(root, sid, name)))


def learn(enabled, root, tmp_path, monkeypatch, sessions=2):
    """Learn one card covering `source.py` in `root`, through the real fold of `sessions`
    finished sessions and the shared proposer's planted answer on the second one."""
    planted(monkeypatch)
    for i in range(sessions):
        read_session(enabled, root, tmp_path, f"s{i}")
    return enabled


def test_a_code_memory_learned_in_one_checkout_is_injected_in_another(
        code_memory_on, repo, tmp_path, monkeypatch):
    """Learn in A, name the covered file in B: B of the same logical repository is given the
    card, because the stock is the repository's and B's own code validates the contract."""
    from tokeneconomizer.plugin.paths import repo_identity
    a = Path(repo)
    (a / "source.py").write_text("def observed(): return 1\n")
    b = other_checkout(tmp_path)
    (b / "source.py").write_text("def observed(): return 1\n")
    assert a.resolve() != b.resolve()
    assert repo_identity(str(a)).key == repo_identity(str(b)).key

    learn(code_memory_on, a, tmp_path, monkeypatch)
    assert "Source is observed" in cards(code_memory_on, a, "a-mention")
    assert "Source is observed" in cards(code_memory_on, b, "b-mention")


def test_a_contract_the_other_checkout_does_not_hold_is_masked_there_not_erased(
        code_memory_on, repo, tmp_path, monkeypatch):
    """Divergent code masks the card in the checkout that diverged, and only there: A keeps it,
    B is given nothing, and B is given it again once its code is the observed one."""
    a = Path(repo)
    (a / "source.py").write_text("def observed(): return 1\n")
    b = other_checkout(tmp_path)
    (b / "source.py").write_text("def observed(): return 1\n")
    learn(code_memory_on, a, tmp_path, monkeypatch)
    assert "Source is observed" in cards(code_memory_on, b, "b-compatible")

    (b / "source.py").write_text("def observed(): return 2\n")
    assert "Source is observed" not in cards(code_memory_on, b, "b-diverged")
    assert "Source is observed" in cards(code_memory_on, a, "a-unchanged")

    (b / "source.py").write_text("def observed(): return 1\n")
    assert "Source is observed" in cards(code_memory_on, b, "b-compatible-again")


def test_a_linked_worktree_and_its_clone_share_one_stock(code_memory_on, tmp_path, monkeypatch):
    """No remote is needed: a linked worktree is the same logical repository as the clone it was
    made from, so what the clone learned reaches the worktree, and the folder names decide
    nothing."""
    from tests.test_live_repos import git_repo, worktree
    from tokeneconomizer.plugin.paths import repo_identity
    main = Path(git_repo(str(tmp_path / "plain")))
    linked = Path(worktree(str(main), str(tmp_path / "linked")))
    (main / "source.py").write_text("def observed(): return 1\n")
    (linked / "source.py").write_text("def observed(): return 1\n")
    assert repo_identity(str(main)).key == repo_identity(str(linked)).key

    learn(code_memory_on, main, tmp_path, monkeypatch)
    assert "Source is observed" in cards(code_memory_on, main, "main-mention")
    assert "Source is observed" in cards(code_memory_on, linked, "linked-mention")


def test_distinct_repositories_keep_their_own_stock(code_memory_on, repo, tmp_path, monkeypatch):
    """A fork on its own remote is another repository: identical paths and identical bytes
    share nothing, because nothing keys Code Memory on a folder name."""
    from tokeneconomizer.plugin.paths import repo_identity
    a = Path(repo)
    (a / "source.py").write_text("def observed(): return 1\n")
    stranger = other_checkout(tmp_path, "stranger", remote="https://github.com/acme/gadget.git")
    (stranger / "source.py").write_text("def observed(): return 1\n")
    assert repo_identity(str(a)).key != repo_identity(str(stranger)).key

    learn(code_memory_on, a, tmp_path, monkeypatch)
    assert "Source is observed" in cards(code_memory_on, a, "a-mention")
    assert "Source is observed" not in cards(code_memory_on, stranger, "stranger-mention")


def test_another_host_keeps_its_own_stock(code_memory_on, repo, tmp_path, monkeypatch, capsys):
    """Code Memory learned for one agent is that agent's: another host's state is another
    store, and its inspection says nothing was ever learned there."""
    from tokeneconomizer.plugin import cli
    (Path(repo) / "source.py").write_text("def observed(): return 1\n")
    learn(code_memory_on, repo, tmp_path, monkeypatch)
    assert "Source is observed" in cards(code_memory_on, repo, "claude-mention")

    for name, value in code_memory_on.items():
        monkeypatch.setenv(name, value)
    capsys.readouterr()
    assert cli.main(["--host", "pi", "--cwd", repo, "code-memory"]) == 0
    assert "no Code Memory learned here yet" in capsys.readouterr().out


# ---- a session that reads another checkout of its repository --------------------------------
def cross_read_session(enabled, root, tmp_path, sid, read_from, name="shared.py"):
    """One finished session in `root` whose only read is of `name` in `read_from`, another
    checkout: the same relative path in two checkouts, and possibly divergent bytes."""
    events = [claude_prompt(f"read {name}"), *claude_read(Path(read_from), name)]
    path = tmp_path / f"{sid}.jsonl"
    path.write_text("\n".join(map(json.dumps, events)))
    run_session(enabled, str(root), sid, str(path))


def seen_checkout(enabled, root):
    """Let the plugin see one checkout, as a session started in it does: its index records the
    checkout under the repository's native key, which is what attests that root to the other
    checkouts. Nothing else is written, and no fold runs."""
    from tokeneconomizer.plugin.context import LiveContext
    from tokeneconomizer.plugin.hosts import ClaudeCode
    LiveContext.build(ClaudeCode(), str(root), enabled)


def learned(enabled, root, host=None):
    """The Code Memory stage `root`'s folds left, read as `host`'s: what was admitted, and the
    proofs it stands on."""
    from tokeneconomizer.code_memory.stage import CodeMemory
    from tokeneconomizer.plugin.context import LiveContext
    from tokeneconomizer.plugin.hosts import ClaudeCode, Pi
    ctx = LiveContext.build(Pi() if host == "pi" else ClaudeCode(), str(root), enabled)
    return CodeMemory.load(ctx.repo.key, ctx.mech_dir)


def test_a_read_in_another_checkout_is_learned_with_that_checkouts_provenance(
        code_memory_on, repo, tmp_path, monkeypatch):
    """A session in A that reads B -- the same relative path, divergent bytes -- learns from B's
    own version: the card is the repository's, proven on B's bytes, so B is given it, and A,
    whose copy diverged, is masked rather than proved by its own homonym."""
    a = Path(repo)
    (a / "shared.py").write_text("def shared(): return 1\n")
    b = other_checkout(tmp_path)
    (b / "shared.py").write_text("def shared(): return 2\n")
    seen_checkout(code_memory_on, b)

    planted(monkeypatch, claim="Beta is the second", ref="s1/0.0", symbol="shared")
    read_session(code_memory_on, a, tmp_path, "s0", name="shared.py")
    cross_read_session(code_memory_on, a, tmp_path, "s1", read_from=b)

    (fact,) = learned(code_memory_on, a).facts.values()
    # The proof is the declaration B was observed holding, not a hash of either file's bytes.
    assert [set(p) for p in fact.spec["proof"]] == [SIX_FIELDS]
    assert [(p["path"], p["symbol"]) for p in fact.spec["proof"]] == [
        ("shared.py", "shared")]
    assert "Beta is the second" in cards(code_memory_on, b, "b-mention", name="shared.py")
    assert "Beta is the second" not in cards(code_memory_on, a, "a-mention", name="shared.py")


def test_a_pi_partial_read_in_another_checkout_is_captured_against_that_checkout(
        code_memory_on, repo, tmp_path, monkeypatch):
    """A Pi session in A that reads a window of B's file, by a path that leaves A: the capture
    taken when the read returned names B as the origin it was proved in, and the fold proves the
    declaration it crossed on B's bytes -- never on A's own, which diverged."""
    from tests.test_code_memory_pi import SOURCE, pi_read, reads_session
    from tokeneconomizer.code_memory.capture import load, session_dir
    from tokeneconomizer.plugin.context import LiveContext
    from tokeneconomizer.plugin.hosts import Pi
    a, b = Path(repo), other_checkout(tmp_path)
    (a / "source.py").write_bytes(SOURCE.replace(b"    return 1", b"    return 7"))
    (b / "source.py").write_bytes(SOURCE)
    seen_checkout(code_memory_on, b)
    args = {"path": os.path.relpath(b / "source.py", a), "offset": 2, "limit": 1}
    text = pi_read(SOURCE, 2, 1)

    planted(monkeypatch, claim="Alpha returns one", ref="s1/0.0", symbol="alpha")
    store = LiveContext.build(Pi(), str(a), code_memory_on).store
    for sid in ("s0", "s1"):
        transcript = tmp_path / f"{sid}.jsonl"
        reads_session(transcript, a, [("r", args, text, False)])
        call(code_memory_on, {"hook_event_name": "PostToolUse", "session_id": sid,
                            "transcript_path": str(transcript), "cwd": str(a),
                            "tool_name": "read", "tool_use_id": "r", "tool_input": args,
                            "tool_response": {"content": text, "isError": False}}, host="pi")
        assert (load(session_dir(store, sid)).get("r") or {}).get("origin") == str(b.resolve())
        run_session(code_memory_on, str(a), sid, str(transcript), host="pi")

    (fact,) = learned(code_memory_on, a, host="pi").facts.values()
    (proof,) = fact.spec["proof"]
    assert set(proof) == SIX_FIELDS
    assert (proof["path"], proof["symbol"]) == ("source.py", "alpha")
    # The declaration as B holds it -- A's own copy, divergent outside the read window, would be
    # another version and is never the one the proof stands on.
    from tokeneconomizer.code_memory.proof import symbol_proof
    assert proof["sha256"] == symbol_proof(
        str(b), "source.py", (b / "source.py").read_bytes(), "alpha")["sha256"]
    assert proof["sha256"] != symbol_proof(
        str(a), "source.py", (a / "source.py").read_bytes(), "alpha")["sha256"]
    named = {"hook_event_name": "PostToolUse", "cwd": str(b), "tool_name": "read",
             "tool_input": {"path": "source.py"}, "tool_response": {"content": "observed"}}
    assert "Alpha returns one" in json.dumps(call(code_memory_on, dict(named, session_id="nb"),
                                                  host="pi"))
    assert "Alpha returns one" not in json.dumps(
        call(code_memory_on, dict(named, session_id="na", cwd=str(a)), host="pi"))


def test_code_memory_off_files_no_stock_and_gives_nothing(env, repo, tmp_path, monkeypatch):
    """Code Memory off stays an install without Code Memory: no stock file is written for the
    repository, and a call naming a covered file is given nothing."""
    from tokeneconomizer.code_memory.paths import stock_path
    from tokeneconomizer.plugin.context import LiveContext
    from tokeneconomizer.plugin.hosts import ClaudeCode
    (Path(repo) / "source.py").write_text("def observed(): return 1\n")
    off = dict(env, TE_MICROSKILLS="off", TE_LOOPGUARD="off", TE_TOOLPRUNE="off")
    planted(monkeypatch)
    read_session(off, repo, tmp_path, "s0")

    ctx = LiveContext.build(ClaudeCode(), repo, off)
    assert not os.path.exists(stock_path(ctx.mech_dir, ctx.repo.key))
    assert call(off, mention(repo, "off-mention")) == {}
