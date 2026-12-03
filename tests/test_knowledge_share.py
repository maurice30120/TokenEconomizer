"""One logical repository, one stock: what one checkout learned, another checkout is given.

A repository has one native identity however it is checked out -- its normalized `origin` when
it has one, else the real path of its main checkout (`plugin.paths.repo_identity`), per host.
Knowledge is filed under that identity, so a card learned in a clone or a linked worktree is
found from the other checkouts of the same repository and re-validated against the code really
present in the checkout that would deliver it: a card the target code no longer holds is masked
there, never erased, and comes back with the code. Distinct repositories, distinct hosts and the
stock an earlier version filed per checkout stay out of reach.

The entry points are the ones Knowledge always has: the fold of a finished session, and the
PostToolUse of a tool call that names a covered file.
"""
import json
import os
from pathlib import Path

import pytest

from tests.test_knowledge_workflow import claude_prompt, claude_read
from tests.test_live_hooks import call, env, repo, run_session  # noqa: F401

REMOTE = "https://github.com/acme/widget.git"


@pytest.fixture
def knowledge_on(env):
    """Knowledge on, and nothing else, so a hook call shows Knowledge alone."""
    return dict(env, TE_KNOWLEDGE="on", TE_MICROSKILLS="off", TE_LOOPGUARD="off",
                TE_TOOLPRUNE="off")


def other_checkout(tmp_path, name="other", remote=REMOTE):
    """One more checkout of the logical repository `remote` names, in its own folder: what a
    second clone, or a worktree made by `git worktree add`, looks like to the native identity."""
    root = tmp_path / name
    (root / ".git").mkdir(parents=True)
    (root / ".git" / "HEAD").write_text("ref: refs/heads/main\n")
    (root / ".git" / "config").write_text(f'[remote "origin"]\n\turl = {remote}\n')
    return root


def planted(monkeypatch, claim="Source is observed", fid="k", ref="s0/0.0"):
    """Answer every proposer call with one candidate citing `ref`, as the shared proposer
    would. The candidates are the real ones admission reads: no model is ever called."""
    from tokeneconomizer.plugin import sidecall
    candidate = {"id": fid, "claim": claim, "injection": claim,
                 "sources": [{"ref": ref}], "detector": {"kind": "proof"}}
    monkeypatch.setattr(sidecall, "runner_for",
                        lambda *a, **kw: lambda *a: (json.dumps({"facts": [candidate]}), 0))
    return candidate


def read_session(enabled, root, tmp_path, sid, name="source.txt"):
    """One finished session in `root` that read `name` completely; its fold runs inline."""
    events = [claude_prompt(f"read {name}"), *claude_read(Path(root), name)]
    path = tmp_path / f"{sid}.jsonl"
    path.write_text("\n".join(map(json.dumps, events)))
    run_session(enabled, str(root), sid, str(path))


def mention(root, sid, name="source.txt"):
    """The PostToolUse of a call that names `name` in `root`: what a card follows."""
    return {"hook_event_name": "PostToolUse", "session_id": sid, "cwd": str(root),
            "tool_name": "Read", "tool_input": {"file_path": name},
            "tool_response": {"content": "observed"}}


def cards(enabled, root, sid, name="source.txt"):
    """What the call naming `name` is given in `root`, as the hook's own JSON text."""
    return json.dumps(call(enabled, mention(root, sid, name)))


def learn(enabled, root, tmp_path, monkeypatch, sessions=2):
    """Learn one card covering `source.txt` in `root`, through the real fold of `sessions`
    finished sessions and the shared proposer's planted answer on the second one."""
    planted(monkeypatch)
    for i in range(sessions):
        read_session(enabled, root, tmp_path, f"s{i}")
    return enabled


def test_a_knowledge_learned_in_one_checkout_is_injected_in_another(
        knowledge_on, repo, tmp_path, monkeypatch):
    """Learn in A, name the covered file in B: B of the same logical repository is given the
    card, because the stock is the repository's and B's own code validates the contract."""
    from tokeneconomizer.plugin.paths import repo_identity
    a = Path(repo)
    (a / "source.txt").write_text("observed\n")
    b = other_checkout(tmp_path)
    (b / "source.txt").write_text("observed\n")
    assert a.resolve() != b.resolve()
    assert repo_identity(str(a)).key == repo_identity(str(b)).key

    learn(knowledge_on, a, tmp_path, monkeypatch)
    assert "Source is observed" in cards(knowledge_on, a, "a-mention")
    assert "Source is observed" in cards(knowledge_on, b, "b-mention")


def test_a_contract_the_other_checkout_does_not_hold_is_masked_there_not_erased(
        knowledge_on, repo, tmp_path, monkeypatch):
    """Divergent code masks the card in the checkout that diverged, and only there: A keeps it,
    B is given nothing, and B is given it again once its code is the observed one."""
    a = Path(repo)
    (a / "source.txt").write_text("observed\n")
    b = other_checkout(tmp_path)
    (b / "source.txt").write_text("observed\n")
    learn(knowledge_on, a, tmp_path, monkeypatch)
    assert "Source is observed" in cards(knowledge_on, b, "b-compatible")

    (b / "source.txt").write_text("diverged\n")
    assert "Source is observed" not in cards(knowledge_on, b, "b-diverged")
    assert "Source is observed" in cards(knowledge_on, a, "a-unchanged")

    (b / "source.txt").write_text("observed\n")
    assert "Source is observed" in cards(knowledge_on, b, "b-compatible-again")


def test_a_linked_worktree_and_its_clone_share_one_stock(knowledge_on, tmp_path, monkeypatch):
    """No remote is needed: a linked worktree is the same logical repository as the clone it was
    made from, so what the clone learned reaches the worktree, and the folder names decide
    nothing."""
    from tests.test_live_repos import git_repo, worktree
    from tokeneconomizer.plugin.paths import repo_identity
    main = Path(git_repo(str(tmp_path / "plain")))
    linked = Path(worktree(str(main), str(tmp_path / "linked")))
    (main / "source.txt").write_text("observed\n")
    (linked / "source.txt").write_text("observed\n")
    assert repo_identity(str(main)).key == repo_identity(str(linked)).key

    learn(knowledge_on, main, tmp_path, monkeypatch)
    assert "Source is observed" in cards(knowledge_on, main, "main-mention")
    assert "Source is observed" in cards(knowledge_on, linked, "linked-mention")


def test_distinct_repositories_keep_their_own_stock(knowledge_on, repo, tmp_path, monkeypatch):
    """A fork on its own remote is another repository: identical paths and identical bytes
    share nothing, because nothing keys Knowledge on a folder name."""
    from tokeneconomizer.plugin.paths import repo_identity
    a = Path(repo)
    (a / "source.txt").write_text("observed\n")
    stranger = other_checkout(tmp_path, "stranger", remote="https://github.com/acme/gadget.git")
    (stranger / "source.txt").write_text("observed\n")
    assert repo_identity(str(a)).key != repo_identity(str(stranger)).key

    learn(knowledge_on, a, tmp_path, monkeypatch)
    assert "Source is observed" in cards(knowledge_on, a, "a-mention")
    assert "Source is observed" not in cards(knowledge_on, stranger, "stranger-mention")


def test_another_host_keeps_its_own_stock(knowledge_on, repo, tmp_path, monkeypatch, capsys):
    """Knowledge learned for one agent is that agent's: another host's state is another
    store, and its inspection says nothing was ever learned there."""
    from tokeneconomizer.plugin import cli
    (Path(repo) / "source.txt").write_text("observed\n")
    learn(knowledge_on, repo, tmp_path, monkeypatch)
    assert "Source is observed" in cards(knowledge_on, repo, "claude-mention")

    for name, value in knowledge_on.items():
        monkeypatch.setenv(name, value)
    capsys.readouterr()
    assert cli.main(["--host", "pi", "--cwd", repo, "knowledge"]) == 0
    assert "no Knowledge learned here yet" in capsys.readouterr().out


def test_knowledge_off_files_no_stock_and_gives_nothing(env, repo, tmp_path, monkeypatch):
    """Knowledge off stays an install without Knowledge: no stock file is written for the
    repository, and a call naming a covered file is given nothing."""
    from tokeneconomizer.knowledge.paths import stock_path
    from tokeneconomizer.plugin.context import LiveContext
    from tokeneconomizer.plugin.hosts import ClaudeCode
    (Path(repo) / "source.txt").write_text("observed\n")
    off = dict(env, TE_MICROSKILLS="off", TE_LOOPGUARD="off", TE_TOOLPRUNE="off")
    planted(monkeypatch)
    read_session(off, repo, tmp_path, "s0")

    ctx = LiveContext.build(ClaudeCode(), repo, off)
    assert not os.path.exists(stock_path(ctx.mech_dir, ctx.repo.key))
    assert call(off, mention(repo, "off-mention")) == {}
