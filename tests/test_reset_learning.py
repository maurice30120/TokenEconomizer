"""`te --host vibe reset-learning`: the blank slate #237 asks for, and what it refuses to do.

The ticket's decision (17/12/2026) is a one-off command that erases every repository's learned
state for one agent -- no backup, no archive, no extra question -- and that errors instead of
guessing when the scope cannot be established or something is plausibly writing. So these tests
are mostly about the refusals: each one holds a real lock (the plugin's own `Store.locked`), then
proves *nothing was deleted*, not merely that the command returned non-zero.

What it must leave alone is stated here as a literal inventory, and so is what it must remove
(`tests/drivers/learning_state.py`); the run book in `plugin/vibe/README.md` names the same list,
and a test below keeps the two in step.
"""
import json
import os
import subprocess
import sys
import time

import pytest

from drivers.learning_state import seed_learning_state
from tokeneconomizer.plugin import cli, fold, hosts
from tokeneconomizer.plugin.context import LiveContext
from tokeneconomizer.plugin.paths import repo_identity
from tokeneconomizer.plugin.store import Store

HOST = "vibe"


def git_repo(root, remote="https://github.com/owner/repo.git"):
    os.makedirs(os.path.join(root, ".git"), exist_ok=True)
    with open(os.path.join(root, ".git", "HEAD"), "w") as fh:
        fh.write("ref: refs/heads/main\n")
    with open(os.path.join(root, ".git", "config"), "w") as fh:
        fh.write('[core]\n\trepositoryformatversion = 0\n'
                 f'[remote "origin"]\n\turl = {remote}\n')
    return root


def write(path, text="x\n"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
    return path


def remaining(seeded):
    """The files of `gone` that are still on disk: empty once the slate is blank."""
    return {name: path for name, path in seeded["gone"].items() if os.path.exists(path)}


@pytest.fixture
def home(tmp_path, monkeypatch):
    """A state root of its own, with two repositories and one agent that must not move."""
    root = tmp_path / "state"
    monkeypatch.setenv("TOKENECONOMIZER_HOME", str(root))
    one = seed_learning_state(root, key="one-aaaaaaaaaa", label="owner/one")
    two = seed_learning_state(root, key="two-bbbbbbbbbb", label="owner/two")
    other = seed_learning_state(root, host="claude", key="one-aaaaaaaaaa", label="owner/one")
    return {"root": root, "seeds": [one, two], "other": other}


def run(*args):
    return cli.main(["--host", HOST, *args])


# ---- what it does ------------------------------------------------------------------------

def test_it_clears_every_repository_and_leaves_the_rest_of_the_state_alone(home, capsys):
    assert run("reset-learning") == 0, capsys.readouterr()

    for seed in home["seeds"]:
        assert remaining(seed) == {}, "every listed file of both repositories is removed"
        for name, path in seed["kept"].items():
            assert os.path.exists(path), f"{name} must survive the blank slate"
    for name, path in home["other"]["gone"].items():
        assert os.path.exists(path), f"another agent's state is not this command's ({name})"


def test_it_says_what_it_removed_and_what_it_kept(home, capsys):
    assert run("reset-learning") == 0
    out = capsys.readouterr().out

    assert str(home["root"]) in out, "the state root it worked under"
    assert "owner/one" in out and "owner/two" in out
    assert "code_memory_state" in out and "envfacts_state" in out and "injection.json" in out
    assert "history.json" in out, "the file whose removal would re-arm an old import is named"
    assert "2 repositories" in out


def test_no_old_session_is_pending_afterwards_and_nothing_is_injected_from_memory(tmp_path,
                                                                                monkeypatch):
    """The point of the exercise: the next fold has nothing to re-learn, the hooks nothing to
    inject."""
    root = tmp_path / "state"
    monkeypatch.setenv("TOKENECONOMIZER_HOME", str(root))
    repo = git_repo(str(tmp_path / "checkout"), remote="https://github.com/owner/one")
    key = repo_identity(repo, dict(os.environ)).key
    seed_learning_state(root, key=key, label="owner/one")
    before = LiveContext.build(hosts.HOSTS[HOST](), repo, env=dict(os.environ), settle=False)
    assert before.store.read("injection.json") is not None, "the fixture really seeds a cache"

    assert run("reset-learning") == 0

    after = LiveContext.build(hosts.HOSTS[HOST](), repo, env=dict(os.environ), settle=False)
    assert fold.pending_sessions(after) == []
    assert after.store.read("injection.json") is None
    assert after.store.read("folded.json") is None


def test_clones_and_worktrees_of_one_repository_share_one_stock_removed_once(tmp_path, monkeypatch,
                                                                           capsys):
    root = tmp_path / "state"
    monkeypatch.setenv("TOKENECONOMIZER_HOME", str(root))
    seed = seed_learning_state(root, key="owner__repo-deadbeef00", label="owner/repo")
    write(os.path.join(str(root), "index.json"),
          json.dumps({"layout": 2, "checkouts": {
              "/src/repo": {"key": "owner__repo-deadbeef00"},
              "/src/repo-feature": {"key": "owner__repo-deadbeef00"},
              "/src/repo-again": {"key": "owner__repo-deadbeef00"}}}))

    assert run("reset-learning", "--dry-run") == 0
    out = capsys.readouterr().out

    assert "1 repository" in out, "three checkouts, one logical repository"
    assert (tmp_path / "state" / "repos" / "owner__repo-deadbeef00" / HOST).is_dir()
    assert "/src/repo-feature" in out, "the checkouts that share the stock are shown"
    assert out.count("code_memory_state") == 1, "one stock, removed once"


# ---- a dry run --------------------------------------------------------------------------

def test_a_dry_run_previews_every_path_and_deletes_nothing(home, capsys):
    assert run("reset-learning", "--dry-run") == 0
    out = capsys.readouterr().out

    for seed in home["seeds"]:
        assert remaining(seed) == seed["gone"], "a dry run removes nothing at all"
        for path in seed["gone"].values():
            # The preview names the unit it removes -- a directory, or the file itself -- so a
            # seeded file is covered by its own path or by the directory that takes it.
            parts = os.path.relpath(path, str(home["root"])).split(os.sep)
            prefixes = [os.sep.join(parts[:i]) for i in range(len(parts), 3, -1)]
            assert any(prefix in out for prefix in prefixes), path
    assert "dry run" in out and "nothing" in out


def test_a_dry_run_writes_no_lock_file_and_no_directory(home):
    before = sorted(os.walk(str(home["root"])))

    assert run("reset-learning", "--dry-run") == 0

    assert sorted(os.walk(str(home["root"]))) == before


# ---- refusals: nothing is deleted, and the command says why -----------------------------

def locks_refuse(home, capsys, holder):
    """Run the reset with `holder` holding a lock; nothing may be removed."""
    with holder():
        assert run("reset-learning") != 0
        captured = capsys.readouterr()
    for seed in home["seeds"]:
        assert remaining(seed) == seed["gone"], "a refusal removes nothing"
    assert captured.out or captured.err
    return captured.out + captured.err


def test_a_fold_that_is_running_refuses(home, capsys):
    store = Store(os.path.join(home["seeds"][0]["store"]))

    said = locks_refuse(home, capsys, lambda: store.locked("fold", timeout=0))

    assert "fold" in said


def test_a_code_memory_injection_in_a_live_session_refuses(home, capsys):
    store = Store(os.path.join(home["seeds"][1]["store"]))

    said = locks_refuse(home, capsys, lambda: store.locked("mechanisms", timeout=0))

    assert "mechanisms" in said


def test_a_live_session_refuses(home, capsys):
    locks = os.path.join(str(home["root"]), "locks", HOST)

    said = locks_refuse(home, capsys, lambda: Store(locks).locked("sess-1", timeout=0))

    assert "session" in said.lower()


def test_a_history_import_that_still_has_a_heartbeat_refuses(tmp_path, monkeypatch, capsys):
    root = tmp_path / "state"
    monkeypatch.setenv("TOKENECONOMIZER_HOME", str(root))
    seed = seed_learning_state(root)
    write(os.path.join(seed["store"], "history.json"),
          json.dumps({"state": "running", "pid": os.getpid(), "heartbeat": time.time()}))

    assert run("reset-learning") != 0

    assert remaining(seed) == seed["gone"]
    assert "history" in capsys.readouterr().out


def test_a_stale_history_import_does_not_refuse(tmp_path, monkeypatch):
    """A dead import is not a writer: its heartbeat is older than the plugin's own threshold."""
    root = tmp_path / "state"
    monkeypatch.setenv("TOKENECONOMIZER_HOME", str(root))
    seed = seed_learning_state(root)
    write(os.path.join(seed["store"], "history.json"),
          json.dumps({"state": "running", "pid": 1, "heartbeat": time.time() - 4000}))

    assert run("reset-learning") == 0
    assert remaining(seed) == {}


def test_a_state_root_that_is_not_a_directory_refuses(tmp_path, monkeypatch, capsys):
    root = tmp_path / "state-file"
    root.write_text("not a state root\n")
    monkeypatch.setenv("TOKENECONOMIZER_HOME", str(root))

    assert run("reset-learning") != 0

    assert "state root" in capsys.readouterr().out
    assert root.read_text() == "not a state root\n"


def test_a_state_root_that_is_the_home_directory_refuses(tmp_path, monkeypatch, capsys):
    """Whatever the variable says: this command never works on a person's whole home."""
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("TOKENECONOMIZER_HOME", str(home))
    write(os.path.join(str(home), "repos", "k-1", HOST, "folded.json"), "{}\n")

    assert run("reset-learning") != 0

    assert "home" in capsys.readouterr().out.lower()
    assert os.path.exists(str(home / "repos" / "k-1" / HOST / "folded.json"))


def test_a_repository_state_directory_that_escapes_the_root_refuses(home, capsys):
    """A symlinked store is not a state directory: it may point anywhere."""
    from tests.conftest import symlink_or_skip
    outside = home["root"].parent / "elsewhere"
    outside.mkdir()
    (outside / "stock.json").write_text("keep me\n")
    store = home["seeds"][0]["store"]
    import shutil
    shutil.rmtree(store)
    symlink_or_skip(str(outside), store)

    assert run("reset-learning") != 0

    assert (outside / "stock.json").exists(), "nothing outside the state root is touched"
    assert "outside" in capsys.readouterr().out.lower()


def test_it_needs_the_agent_named_explicitly(home, capsys):
    """No `--host`: the command cannot tell which agent's learning you meant, so it asks."""
    assert cli.main(["--cwd", str(home["root"]), "reset-learning"]) != 0

    said = capsys.readouterr()
    assert "--host" in said.out
    for seed in home["seeds"]:
        assert remaining(seed) == seed["gone"]


def test_a_scope_that_cannot_be_established_is_an_error(tmp_path, monkeypatch, capsys):
    """A missing or wrong `TOKENECONOMIZER_HOME` is not an empty store.

    #237: \"une indisponibilité du périmètre ... provoque une erreur plutôt qu'une suppression à
    l'aveugle\". \"Nothing to do\" here would let the preset carry on against a root that holds
    nothing, or against another machine's.
    """
    missing = tmp_path / "no-such-state"
    monkeypatch.setenv("TOKENECONOMIZER_HOME", str(missing))

    assert run("reset-learning") != 0

    said = capsys.readouterr().out
    assert str(missing) in said, "the scope it could not establish is named"
    assert "nothing to do" not in said.lower()
    assert not missing.exists(), "it does not create the state root to say so"


def test_a_store_with_nothing_learned_is_a_successful_no_op(tmp_path, monkeypatch, capsys):
    """`repos/` exists and holds no state: the scope is there, there is just nothing in it."""
    root = tmp_path / "state"
    (root / "repos").mkdir(parents=True)
    monkeypatch.setenv("TOKENECONOMIZER_HOME", str(root))

    assert run("reset-learning") == 0

    assert "nothing" in capsys.readouterr().out.lower()


def test_a_scope_it_cannot_read_is_an_error(tmp_path, monkeypatch, capsys):
    """Unreadable is not empty: a directory the command cannot list is a scope it cannot check."""
    if getattr(os, "geteuid", lambda: 1)() == 0:
        pytest.skip("this account reads every directory")
    root = tmp_path / "state"
    (root / "repos").mkdir(parents=True)
    monkeypatch.setenv("TOKENECONOMIZER_HOME", str(root))
    os.chmod(str(root / "repos"), 0o000)
    try:
        assert run("reset-learning") != 0
        assert "repos" in capsys.readouterr().out
    finally:
        os.chmod(str(root / "repos"), 0o700)


# ---- what stops an old history being read again -------------------------------------------

def import_context(root, repo, **env):
    """A Claude Code session start in `repo`, with the history import switched on."""
    from tokeneconomizer.plugin import history
    ctx = LiveContext.build(hosts.HOSTS["claude"](), repo, settle=False,
                            env=dict(os.environ, TE_HISTORY_IMPORT="1", TE_FOLD_SYNC="1",
                                     CLAUDE_CONFIG_DIR=str(root.parent / "claude-projects"),
                                     **env))
    return history, ctx


def test_the_ledger_is_what_holds_the_import_gate_after_a_reset(tmp_path, monkeypatch):
    """Not `history.json`: the gate is `folded.json` OR a `kind:"session"` record in the ledger,
    and the ledger is kept. A store that lost its `folded.json` and had no `history.json` still
    has the ledger's session record, so a session start finds nothing to import."""
    root = tmp_path / "state"
    monkeypatch.setenv("TOKENECONOMIZER_HOME", str(root))
    repo = git_repo(str(tmp_path / "checkout"), remote="https://github.com/owner/one")
    key = repo_identity(repo, dict(os.environ)).key
    seed = seed_learning_state(root, host="claude", key=key, label="owner/one")
    os.remove(seed["kept"]["history"])                 # no state machine either

    assert cli.main(["--host", "claude", "reset-learning"]) == 0

    history, ctx = import_context(root, repo)
    assert history.maybe_start(ctx) is None, "no import starts"
    assert (history.read_state(ctx) or {}).get("state") == "skipped"


def test_a_torn_store_cannot_reopen_the_history_import(tmp_path, monkeypatch):
    """The narrow hole: folded sessions, no session record in the ledger and no `history.json`.

    That store looks never-imported once `folded.json` is gone, so a session start with
    `history_import=on` would read the agent's old logs again. The reset answers it by writing
    the `skipped` marker `maybe_start` would otherwise write itself."""
    root = tmp_path / "state"
    monkeypatch.setenv("TOKENECONOMIZER_HOME", str(root))
    repo = git_repo(str(tmp_path / "checkout"), remote="https://github.com/owner/one")
    key = repo_identity(repo, dict(os.environ)).key
    seed = seed_learning_state(root, host="claude", key=key, label="owner/one")
    write(os.path.join(seed["store"], "ledger.jsonl"), '{"kind": "overhead", "sessions": 1}\n')
    os.remove(seed["kept"]["history"])

    assert cli.main(["--host", "claude", "reset-learning"]) == 0

    assert os.path.exists(seed["kept"]["history"]), "the reset writes the marker it kept room for"
    history, ctx = import_context(root, repo)
    assert history.maybe_start(ctx) is None, "no import starts"
    assert (history.read_state(ctx) or {}).get("state") == "skipped"


# ---- interrupted half-way ------------------------------------------------------------------

def cli_process(*args, env=None):
    """The real `te reset-learning`, in its own process: a traceback would be visible here."""
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return subprocess.run([sys.executable, "-m", "tokeneconomizer.plugin.cli", *args],
                          capture_output=True, text=True, timeout=180,
                          env=dict(os.environ, PYTHONPATH=here, **(env or {})))


def test_an_interrupted_reset_says_so_and_a_rerun_finishes_it(home):
    """The delete loop has no rollback, and #237 forbids adding one. What it has is a clear
    message instead of a traceback, and a command that can be run again: the second
    repository's `sessions/` is made unwritable, so the first repository is cleared and the
    second is left half-way; made writable again, a rerun completes both."""
    if getattr(os, "geteuid", lambda: 1)() == 0:
        pytest.skip("this account writes every directory")
    first, second = home["seeds"]
    sessions = os.path.dirname(second["gone"]["session"])
    os.chmod(sessions, 0o500)
    try:
        done = cli_process("--host", HOST, "reset-learning")
    finally:
        os.chmod(sessions, 0o700)

    assert done.returncode == 1, done.stdout + done.stderr
    text = done.stdout + done.stderr
    assert "Traceback" not in text, "a person gets a sentence, not a stack trace"
    assert sessions in text, "the path it stopped at is named"
    assert "again" in text.lower(), "and that running it again finishes the job"
    assert "nothing is rolled back" in text, "with no pretence of an undo"
    assert remaining(first) == {}, "what it had already removed stays removed"
    assert os.path.exists(second["gone"]["session"]), "and the rest is still there"

    again = cli_process("--host", HOST, "reset-learning")

    assert again.returncode == 0, again.stdout + again.stderr
    assert remaining(first) == {} and remaining(second) == {}, "the rerun completes the reset"


def test_an_interrupted_marker_write_is_finished_by_the_rerun(tmp_path, monkeypatch, capsys):
    """The marker is a work item in its own right, not a footnote to a deletion.

    This run stops after its last delete -- the marker write itself fails -- leaving a store
    with no `folded.json` and no `history.json`: the torn store the marker exists to close. A
    rerun that answered "nothing to remove ... nothing to do" would leave the import gate open
    for good while the message promised it was finishing the job.
    """
    root = tmp_path / "state"
    monkeypatch.setenv("TOKENECONOMIZER_HOME", str(root))
    repo = git_repo(str(tmp_path / "checkout"), remote="https://github.com/owner/one")
    key = repo_identity(repo, dict(os.environ)).key
    seed = seed_learning_state(root, host="claude", key=key, label="owner/one")
    write(os.path.join(seed["store"], "ledger.jsonl"), '{"kind": "overhead", "sessions": 1}\n')
    os.remove(seed["kept"]["history"])
    real_write = Store.write

    def no_room_for_the_marker(store, name, obj):
        if name == "history.json":
            raise OSError(28, "No space left on device", store.path(name))
        return real_write(store, name, obj)

    monkeypatch.setattr(Store, "write", no_room_for_the_marker)
    assert cli.main(["--host", "claude", "reset-learning"]) == 1
    assert "interrupted" in capsys.readouterr().out
    assert not os.path.exists(seed["gone"]["folded"]), "the deletions did happen"
    assert not os.path.exists(seed["kept"]["history"]), "and the marker did not"

    monkeypatch.setattr(Store, "write", real_write)
    assert cli.main(["--host", "claude", "reset-learning"]) == 0, capsys.readouterr()

    assert os.path.exists(seed["kept"]["history"]), "the rerun writes the marker it still owed"
    history, ctx = import_context(root, repo)
    assert history.maybe_start(ctx) is None, "and the gate is closed"
    assert (history.read_state(ctx) or {}).get("state") == "skipped"
    assert cli.main(["--host", "claude", "reset-learning"]) == 0
    assert "nothing to do" in capsys.readouterr().out.lower(), "and a third run converges"


def test_a_store_with_settings_only_still_owes_the_import_record(tmp_path, monkeypatch, capsys):
    """The rule is one sentence: a store under that agent with no `history.json` is written one.

    Here nothing was ever learned -- only the settings the reset keeps -- but the store has no
    `history.json`, so the reset writes the record. Nothing is created for a store that already
    has one, which is what makes a second run converge."""
    root = tmp_path / "state"
    monkeypatch.setenv("TOKENECONOMIZER_HOME", str(root))
    repo_dir = root / "repos" / "one-aaaaaaaaaa"
    write(str(repo_dir / "config.json"), '{"shadow": false}\n')
    write(str(repo_dir / "claude" / "untool.json"), "{}\n")

    assert cli.main(["--host", "claude", "reset-learning"]) == 0
    said = capsys.readouterr().out

    assert (repo_dir / "claude" / "history.json").exists()
    assert "nothing left to delete" in said, said
    assert cli.main(["--host", "claude", "reset-learning"]) == 0
    assert "nothing to do" in capsys.readouterr().out.lower()


def test_a_store_it_cannot_lock_is_a_refusal_not_an_interruption(home, capsys):
    """Nothing was deleted, so there is nothing to finish.

    A store whose lock file cannot even be created -- an unwritable directory -- makes the run
    stop before it touches anything. That is the pre-flight refusal the run book describes, not
    an interrupted deletion: the state is exactly what it was, and the next run is a first run.
    """
    if getattr(os, "geteuid", lambda: 1)() == 0:
        pytest.skip("this account writes every directory")
    first, second = home["seeds"]
    os.chmod(second["store"], 0o500)
    try:
        assert run("reset-learning") == 2, "a refusal is its own exit code"
        said = capsys.readouterr().out
    finally:
        os.chmod(second["store"], 0o700)

    assert "refus" in said.lower(), said
    assert "interrupted" not in said.lower()
    assert "nothing was deleted" in said
    assert remaining(first) == first["gone"], "the refusal came before any deletion"
    assert remaining(second) == second["gone"]

    assert run("reset-learning") == 0, "and a rerun is a first run, not a repair"
    assert remaining(first) == {} and remaining(second) == {}


# ---- the run book and the code agree -----------------------------------------------------
def test_the_retired_product_name_stays_retired():
    """`GLOSSARY.md` lists *Knowledge* as Code Memory's avoided former name (#189 retired it),
    so the reset's description, the installer's help and the run book say Micro-skills and Code
    Memory. #237's French wording is not a reason to bring a retired name back."""
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for name in ("tokeneconomizer/plugin/cli.py", "scripts/install-dev.sh",
                 os.path.join("plugin", "vibe", "README.md"), os.path.join("docs", "PLUGIN.md")):
        with open(os.path.join(here, name), encoding="utf-8") as fh:
            text = fh.read()
        # `mechanisms/knowledge_state/` is the retired pre-#189 *directory*, which the run book
        # must still name because it is kept; the mechanism's old name is what may not return.
        assert "Knowledge" not in text.replace("knowledge_state", ""), name

def test_the_run_book_names_every_state_type_the_reset_removes():
    from tokeneconomizer.plugin import reset
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(here, "plugin", "vibe", "README.md"), encoding="utf-8") as fh:
        readme = fh.read()
    missing = [entry.what for entry in reset.REMOVES if entry.what not in readme]
    assert missing == [], f"the Vibe run book must name what a blank slate removes: {missing}"
    missing = [entry.what for entry in reset.KEEPS if entry.what not in readme]
    assert missing == [], f"... and what it deliberately leaves: {missing}"
