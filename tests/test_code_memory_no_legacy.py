"""No spelling from before the rename is read anywhere (spec #189, #220).

The rename that made this mechanism Code Memory left no alias, no migration and no reader of the
old state: an install that holds only the old stocks starts with an empty Code Memory stock, and
the old files are not read, migrated, modified or deleted. Neither are the older session keys,
the ledger's old row key, the old settings and environment variables, the old command or the
installer's old flag: nothing of it can turn Code Memory on.

Every old spelling below is data written by a test, not a name the product or the harness knows.
"""
import json
import os
import shutil
from pathlib import Path

import pytest

from tests.test_code_memory_state import context_of
from tests.test_live_hooks import call, env, repo, store_for  # noqa: F401

# The directories an install that predates the rename filed its state under.
FORMER_STOCK_DIR = "knowledge_state"
FORMER_CAPTURES_DIR = "knowledge_captures"

# A stock the pre-rename name learned: one active entry, and the sessions that folded it.
OLD_STOCK = {
    "now": 3,
    "facts": {"old-read": {
        "spec": {"id": "old-read", "claim": "An entry the pre-rename install learned",
                 "injection": "An entry the pre-rename install learned", "rev": 1,
                 "sources": [], "detector": {},
                 "proof": [{"path": "source.py", "kind": "symbol", "symbol": "observed"}]},
        "life": {"key": "old-read", "high": False, "drift": True, "state": "ACTIVE",
                 "confirms": [[1, ["source.py"]]], "contradicts": [], "fire_num": 1,
                 "fire_den": 1, "promoted_at": 1, "retired_at": None}}},
}


@pytest.fixture
def memory(env):
    """Code Memory on, and nothing else, so only its own state is in play."""
    return dict(env, TE_CODE_MEMORY="on", TE_MICROSKILLS="off", TE_LOOPGUARD="off",
                TE_TOOLPRUNE="off")


def former_stock(ctx):
    """The stock file a pre-rename install left, filed under the file name this version derives.

    The repository's own key names it, so a reader that falls back to the former directory finds
    a stock it can open -- which is the only way that fallback is observable at all.
    """
    from tokeneconomizer.code_memory.paths import stock_path
    directory = Path(ctx.mech_dir) / FORMER_STOCK_DIR
    directory.mkdir(parents=True)
    path = directory / os.path.basename(stock_path(ctx.mech_dir, ctx.repo.key))
    path.write_text(json.dumps(OLD_STOCK))
    return path


# ---- the stock directory ----------------------------------------------------------------
def test_a_stock_under_the_former_directory_is_not_read_even_under_the_current_file_name(
        memory, repo):  # noqa: F811
    """An install holding only the old stock starts EMPTY: nothing loads it, and no inspection
    sees it -- the file keeps every byte it has, and no current stock is created either."""
    from tokeneconomizer.code_memory import cli as memory_cli
    from tokeneconomizer.code_memory.stage import CodeMemory
    ctx = context_of(memory, repo)
    old = former_stock(ctx)
    before = old.read_bytes()

    stage = CodeMemory.load(ctx.repo.key, ctx.mech_dir)
    assert (stage.now, stage.facts) == (0, {})
    assert not memory_cli.has_state(ctx.repo.key, ctx.mech_dir)
    assert memory_cli.state_summary(ctx.repo.key, ctx.mech_dir) == {
        "sessions_folded": 0, "stored": 0, "active": 0}
    assert old.read_bytes() == before
    assert os.listdir(old.parent) == [old.name]


# ---- the capture directory --------------------------------------------------------------
def test_the_fold_reads_no_capture_directory_under_the_former_name(
        tmp_path, memory, repo, monkeypatch):  # noqa: F811
    """A session captured by an install that predates the rename folds with NO captures: the fold
    opens `code_memory_captures/` and nothing else, so the old directory proves no read and keeps
    every byte it has."""
    from types import SimpleNamespace
    from tokeneconomizer.code_memory import capture
    from tokeneconomizer.code_memory.fold import fold_code_memory
    from tokeneconomizer.code_memory.stage import CodeMemory
    ctx = context_of(memory, repo)
    current = Path(capture.session_dir(ctx.store, "s1"))
    current.mkdir(parents=True)
    (current / "index.json").write_text("{}")
    former = Path(ctx.store.path(FORMER_CAPTURES_DIR, current.name))
    former.parent.mkdir(parents=True, exist_ok=True)
    current.rename(former)
    before = (former / "index.json").read_bytes()

    seen = {}
    monkeypatch.setattr(CodeMemory, "update",
                        lambda self, *a, **kwargs: seen.update(kwargs))
    transcript = tmp_path / "t.jsonl"
    transcript.write_text("{}\n")
    fold_code_memory(ctx, SimpleNamespace(env_vocabulary=lambda: {}), str(transcript), "s1")

    assert seen["captures"] == str(current), "the fold read a directory the rename left behind"
    assert (former / "index.json").read_bytes() == before


# ---- the session keys a delivery counts in ----------------------------------------------
def test_an_allowance_recorded_under_the_former_session_keys_is_not_honoured(memory, repo):  # noqa: F811
    """A session document that carries only the former names counts for nothing: the hook hands
    the card over, as it would to a session that had been given none -- and it rewrites none of
    the names it did not read."""
    from tokeneconomizer.code_memory.stage import CodeMemory
    from tests.test_code_memory_controller import cover
    ctx = context_of(memory, repo)
    cover(memory, repo, "source.txt", "Source is observed")
    (fid,) = CodeMemory.load(ctx.repo.key, ctx.mech_dir).facts
    store = store_for(memory, repo)
    before = {"knowledge_given": [fid], "knowledge_tokens": 0}
    store.write("sessions/read.json", dict(before))

    out = call(memory, {"hook_event_name": "PostToolUse", "session_id": "read", "cwd": repo,
                        "tool_name": "Bash", "tool_input": {"command": "cat source.txt"},
                        "tool_response": {"content": "ok"}})
    assert "Source is observed" in json.dumps(out), "an old key withheld the card"
    after = store.read("sessions/read.json")
    assert {key: after[key] for key in before} == before


def test_the_files_a_session_named_are_not_read_from_the_former_key(memory, repo):  # noqa: F811
    """`files_read` is the pre-tool-trigger name of the list: it is neither read nor dropped. The
    call is recorded afresh, and a delivery made after it does not claim the file had been read
    before -- nothing in this session named it."""
    from tokeneconomizer.code_memory.stage import CodeMemory
    from tests.test_code_memory_controller import cover
    ctx = context_of(memory, repo)
    cover(memory, repo, "source.txt", "Source is observed")
    (fid,) = CodeMemory.load(ctx.repo.key, ctx.mech_dir).facts
    store = store_for(memory, repo)
    store.write("sessions/read.json", {"session_id": "read", "files_read": ["source.txt"]})

    call(memory, {"hook_event_name": "PostToolUse", "session_id": "read", "cwd": repo,
                  "tool_name": "Bash", "tool_input": {"command": "cat source.txt"},
                  "tool_response": {"content": "ok"}})
    doc = store.read("sessions/read.json")
    assert doc["files_named"] == ["source.txt"]
    assert doc["files_read"] == ["source.txt"], "the old list was read, migrated or dropped"
    entry = next(e for e in store.read_lines("events.jsonl") if e.get("code_memory_id") == fid)
    assert entry["read_before"] is False, "the old list said a file had been read"


def test_the_cards_a_session_was_given_under_the_former_keys_never_reach_the_ledger(
        tmp_path, memory, repo):  # noqa: F811
    """The fold merges the cards a session's own record carries, under the current key only: a
    document written before the rename rows no delivery at all."""
    from tests.test_code_memory_controller import cover
    cover(memory, repo, "source.txt", "Source is observed")
    assert "Source is observed" in json.dumps(
        call(memory, {"hook_event_name": "PostToolUse", "session_id": "read", "cwd": repo,
                      "tool_name": "Bash", "tool_input": {"command": "cat source.txt"},
                      "tool_response": {"content": "ok"}}))

    store = store_for(memory, repo)
    document = store.read("sessions/read.json")
    assert document["code_memory_injected_cards"]
    store.write("sessions/read.json",
                {key.replace("code_memory_", "knowledge_", 1): value
                 for key, value in document.items()})

    transcript = tmp_path / "read.jsonl"
    transcript.write_text(json.dumps(
        {"type": "user", "message": {"role": "user", "content": "explain source.txt"}}) + "\n")
    call(memory, {"hook_event_name": "SessionEnd", "session_id": "read", "cwd": repo,
                  "reason": "other", "transcript_path": str(transcript)})

    row = next(r for r in store.read_lines("ledger.jsonl") if r.get("session_id") == "read")
    assert "injected_cards" not in (row.get("code_memory") or {})


# ---- the ledger's record key ------------------------------------------------------------
def test_a_ledger_record_under_the_former_key_counts_nothing():
    """The ledger row of a delivery is read under its own key alone: a record that carries the
    former one names no cards and no imported session, which is what a reader of the summary
    must not be told happened."""
    from tokeneconomizer.plugin import accounting
    summary = accounting.summarize([
        {"kind": "session", "knowledge": {"injected_cards": ["a", "b"]}},
        {"kind": "session", "imported": True, "knowledge": {"injected_cards": ["b"]}},
        {"kind": "session", "code_memory": {"injected_cards": ["c"]}},
        {"kind": "session", "imported": True, "code_memory": {"injected_cards": ["d", "c"]}},
    ])
    # The current key's own records: one imported session, and the one card a session delivered.
    assert summary["code_memory_cards"] == 1
    assert summary["code_memory_imported_sessions"] == 1


# ---- the settings, the config file and the environment variables -------------------------
def test_the_former_settings_and_environment_variables_cannot_turn_code_memory_on(tmp_path):
    """Code Memory's former setting names select nothing: neither a config file written under
    them nor the old environment variables change a single one of its settings."""
    from tokeneconomizer.plugin.config import LiveConfig, load_config
    defaults = LiveConfig()

    from_env = load_config(str(tmp_path), env={"TE_KNOWLEDGE": "on",
                                              "TE_KNOWLEDGE_MAX_CARDS": "2",
                                              "TE_KNOWLEDGE_MAX_TOKENS": "40"})
    assert from_env.code_memory is False
    assert (from_env.code_memory_max_cards, from_env.code_memory_max_tokens) == (
        defaults.code_memory_max_cards, defaults.code_memory_max_tokens)

    root = tmp_path / "home"
    root.mkdir()
    (root / "config.json").write_text(json.dumps({
        "knowledge": "on", "knowledge_max_cards": 2, "knowledge_max_tokens": 40}))
    from_file = load_config(str(root), env={})
    assert from_file.code_memory is False
    assert (from_file.code_memory_max_cards, from_file.code_memory_max_tokens) == (
        defaults.code_memory_max_cards, defaults.code_memory_max_tokens)


# ---- the command and the installer's flag ----------------------------------------------
def test_the_former_command_is_not_a_command_and_its_help_is_not_offered(
        memory, repo, monkeypatch, capsys):  # noqa: F811
    """`te knowledge` was the earlier name of `te code-memory`: it is refused as an unknown
    command, and neither help text offers it."""
    from tokeneconomizer.plugin import cli
    from tokeneconomizer.plugin.cli import build_parser
    from tests.test_code_memory_controller import cover
    cover(memory, repo, "source.txt", "Source is observed")
    for name, value in memory.items():
        monkeypatch.setenv(name, value)
    monkeypatch.chdir("/")
    capsys.readouterr()
    assert cli.main(["--host", "claude", "--cwd", repo, "code-memory"]) == 0
    assert "Source is observed" in capsys.readouterr().out
    with pytest.raises(SystemExit) as refused:
        cli.main(["--host", "claude", "--cwd", repo, "knowledge"])
    assert refused.value.code != 0
    assert "knowledge" not in build_parser().format_help()


BASH = shutil.which("bash")
INSTALLER = Path(__file__).parent.parent / "scripts" / "install-beta.sh"


@pytest.mark.skipif(BASH is None, reason="needs bash")
def test_the_installer_refuses_the_former_flag_and_does_not_offer_it():
    """`--knowledge` was the earlier name of `--code-memory`: the installer rejects it as an
    unknown option and turns nothing on, and its help names only the current flag."""
    import subprocess

    def run(*argv):
        # `--hosts none` is refused before anything is downloaded, so this stays offline.
        return subprocess.run([BASH, str(INSTALLER), *argv, "--hosts", "none"],
                              capture_output=True, text=True, timeout=60)
    former = run("--knowledge")
    assert former.returncode == 2 and "unknown option: --knowledge" in former.stderr
    assert "deprecated" not in former.stderr
    help_text = subprocess.run([BASH, str(INSTALLER), "--help"], capture_output=True, text=True,
                               timeout=60).stdout
    assert "--code-memory" in help_text and "--knowledge" not in help_text
