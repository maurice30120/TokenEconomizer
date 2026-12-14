"""What an install that predates the rename left behind is still read (#189).

The mechanism is Code Memory now, and the product writes the current names. For every persisted
identifier it renamed it keeps a READ path for the former one: the stock directory, the capture
directory, the ledger's record key, the session keys a delivery counts in, the environment
variables, the config keys and the command. Each test below loads a fixture written in the
FORMER shape and then checks that the next write goes to the current name.

Every former name in this file is a deliberate, deprecated alias (spec #189), marked as such on
its own line: reading it is the whole point, and nothing here rewrites, converts or migrates it
in place. A grep for the former word under `tests/` finding only these lines is the acceptance
check.
"""
import json
import os
import shutil
from pathlib import Path

import pytest

from tests.test_code_memory_controller import cover
from tests.test_live_hooks import call, env, repo, store_for  # noqa: F401

FORMER = Path(__file__).parent / "fixtures" / "code_memory" / "former"
# Deprecated alias, read only: the stock directory before the rename.
FORMER_STOCK_DIR = "knowledge_state"
# Deprecated alias, read only: the capture directory before the rename.
FORMER_CAPTURES_DIR = "knowledge_captures"


@pytest.fixture
def memory(env):
    """Code Memory on, and nothing else, so only its own state is in play."""
    return dict(env, TE_CODE_MEMORY="on", TE_MICROSKILLS="off", TE_LOOPGUARD="off",
                TE_TOOLPRUNE="off")


# ---- the stock directory ----------------------------------------------------------------
def test_a_stock_filed_under_the_former_directory_is_loaded_and_never_rewritten(memory, repo):
    """A stock written under the former directory loads as it stands, an inspection sees it,
    and the next save writes the current directory beside it, leaving the former file byte for
    byte -- no migration, no conversion, no deletion."""
    from tokeneconomizer.code_memory import cli as memory_cli
    from tokeneconomizer.code_memory.paths import stock_path
    from tokeneconomizer.code_memory.stage import CodeMemory
    from tokeneconomizer.plugin.context import LiveContext
    from tokeneconomizer.plugin.hosts import ClaudeCode
    ctx = LiveContext.build(ClaudeCode(), repo, memory)
    former = Path(ctx.mech_dir) / FORMER_STOCK_DIR
    former.mkdir(parents=True)
    former_file = former / os.path.basename(stock_path(ctx.mech_dir, ctx.repo.key))
    shutil.copyfile(FORMER / "store_stock.json", former_file)
    before = former_file.read_bytes()

    # The stock itself: the entry the former install admitted, and the sessions it folded.
    stage = CodeMemory.load(ctx.repo.key, ctx.mech_dir)
    assert list(stage.facts) == ["store-read"]
    assert stage.facts["store-read"].claim == "`Store.read` reads the mapping a `Store` holds."
    assert stage.now == 3
    # What `te status` and `te code-memory` read: the repository has learned here.
    assert memory_cli.has_state(ctx.repo.key, ctx.mech_dir)
    assert memory_cli.state_summary(ctx.repo.key, ctx.mech_dir)["stored"] == 1

    stage.save(ctx.mech_dir)
    assert os.path.exists(stock_path(ctx.mech_dir, ctx.repo.key))
    assert former_file.read_bytes() == before
    assert os.listdir(former) == [former_file.name]


# ---- the ledger and the session keys a delivery counts in --------------------------------
def test_a_ledger_record_written_under_the_former_key_is_still_aggregated():
    """A record folded before the rename carries its row under the former key: the summary
    counts its cards and its imported sessions exactly as it counts a current record's."""
    from tokeneconomizer.plugin import accounting
    summary = accounting.summarize([
        # "knowledge" is the deprecated alias of the ledger's record key (spec #189).
        {"kind": "session", "knowledge": {"injected_cards": ["a", "b"]}},
        {"kind": "session", "knowledge": {"injected_cards": ["b", "c"]}},
        {"kind": "session", "imported": True, "knowledge": {"optimizer_tokens": 12}},
        {"kind": "session", "code_memory": {"injected_cards": ["d"]}},
    ])
    assert summary["code_memory_cards"] == 4
    assert summary["code_memory_imported_sessions"] == 1


def test_the_cards_a_session_was_given_under_the_former_keys_reach_the_ledger(memory, repo,
                                                                            tmp_path):
    """A session document written before the rename keeps its counts under the former session
    keys: the fold reads them, and the row it writes carries the current key."""
    from tokeneconomizer.code_memory.stage import CodeMemory
    from tokeneconomizer.plugin.context import LiveContext
    from tokeneconomizer.plugin.hosts import ClaudeCode
    ctx = LiveContext.build(ClaudeCode(), repo, memory)
    cover(memory, repo, "source.txt", "Source is observed")
    delivered = {"hook_event_name": "PostToolUse", "session_id": "read", "cwd": repo,
                 "tool_name": "Bash", "tool_input": {"command": "cat source.txt"},
                 "tool_response": {"content": "ok"}}
    assert "Source is observed" in json.dumps(call(memory, delivered))

    # The document an install that predates the rename left: the same counts, former keys.
    store = store_for(memory, repo)
    document = store.read("sessions/read.json")
    assert document["code_memory_injected_cards"]
    former = {key.replace("code_memory_", "knowledge_", 1): value  # deprecated alias, read only
              for key, value in document.items()}
    store.write("sessions/read.json", former)

    transcript = tmp_path / "read.jsonl"
    transcript.write_text("\n".join(json.dumps(row) for row in [
        {"type": "user", "message": {"role": "user", "content": "explain source.txt"}},
        {"type": "assistant", "message": {
            "id": "m1", "model": "claude-opus-5-5", "role": "assistant",
            "usage": {"input_tokens": 10, "cache_read_input_tokens": 0,
                      "cache_creation_input_tokens": 0, "output_tokens": 5},
            "content": [{"type": "tool_use", "id": "tu1", "name": "Bash",
                         "input": {"command": "cat source.txt"}}]}},
        {"type": "user", "message": {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": "tu1", "content": "observed\n",
             "is_error": False}]}}]) + "\n")
    call(memory, {"hook_event_name": "SessionEnd", "session_id": "read", "cwd": repo,
                  "reason": "other", "transcript_path": str(transcript)})

    row = next(r for r in store.read_lines("ledger.jsonl") if r.get("session_id") == "read")
    fid = next(iter(CodeMemory.load(ctx.repo.key, ctx.mech_dir).facts))
    assert row["code_memory"]["injected_cards"] == [fid]
    assert row["code_memory"]["injected_tokens"] > 0


def test_a_session_that_started_before_the_rename_keeps_its_allowance(memory, repo):
    """A session resumed after the rename still carries what it was already given, under the
    former keys: the hook does not hand the same card over twice, and it rewrites none of the
    former names it read."""
    from tokeneconomizer.code_memory.stage import CodeMemory
    from tokeneconomizer.plugin.context import LiveContext
    from tokeneconomizer.plugin.hosts import ClaudeCode
    ctx = LiveContext.build(ClaudeCode(), repo, memory)
    cover(memory, repo, "source.txt", "Source is observed")
    fid = next(iter(CodeMemory.load(ctx.repo.key, ctx.mech_dir).facts))

    store = store_for(memory, repo)
    # The document a session that started before the rename left: the card it was given, and
    # what it cost, under the former keys. Nothing named the former names' current twins.
    before = {"knowledge_given": [fid], "knowledge_tokens": 0}   # deprecated, read only
    store.write("sessions/read.json", dict(before))

    out = call(memory, {"hook_event_name": "PostToolUse", "session_id": "read", "cwd": repo,
                        "tool_name": "Bash", "tool_input": {"command": "cat source.txt"},
                        "tool_response": {"content": "ok"}})
    assert "Source is observed" not in json.dumps(out)      # given once, and not again
    after = store.read("sessions/read.json")
    assert {key: after[key] for key in before} == before    # read, never rewritten in place


# ---- the capture directory --------------------------------------------------------------
def test_a_capture_filed_under_the_former_directory_still_proves_its_read(tmp_path):
    """A session captured before the rename is read from the former directory, and the next
    capture of that session goes to the current one."""
    from types import SimpleNamespace
    from tokeneconomizer.code_memory import capture
    from tokeneconomizer.plugin.store import Store
    from tests.test_code_memory_capture import partial_read_payload, workspace
    root, store = workspace(tmp_path), Store(str(tmp_path / "state"))
    ctx = SimpleNamespace(repo=SimpleNamespace(root=str(root)))
    capture.record(store, "s1", ctx, partial_read_payload(root))
    written = Path(capture.session_dir(store, "s1"))
    former = written.parent.parent / FORMER_CAPTURES_DIR / written.name
    os.makedirs(former.parent, exist_ok=True)
    written.rename(former)

    directory = capture.read_dir(store, "s1")
    assert os.path.dirname(directory) == str(former.parent)
    assert set(capture.load(directory)) == {"call_1"}

    capture.record(store, "s1", ctx, partial_read_payload(root, tool_use_id="call_2"))
    assert os.path.dirname(capture.read_dir(store, "s1")) == str(written.parent)


# ---- the environment variables and the config keys --------------------------------------
def test_the_former_environment_variables_are_still_read(tmp_path):
    """`TE_KNOWLEDGE*` is the deprecated alias of `TE_CODE_MEMORY*` (spec #189): it sets the
    same setting, and a current name set beside it wins, as for every renamed variable."""
    from tokeneconomizer.plugin.config import load_config
    former = load_config(str(tmp_path), env={
        "TE_KNOWLEDGE": "on",              # deprecated alias of TE_CODE_MEMORY
        "TE_KNOWLEDGE_MAX_CARDS": "2",     # deprecated alias of TE_CODE_MEMORY_MAX_CARDS
        "TE_KNOWLEDGE_MAX_TOKENS": "40",   # deprecated alias of TE_CODE_MEMORY_MAX_TOKENS
    })
    assert former.code_memory is True
    assert (former.code_memory_max_cards, former.code_memory_max_tokens) == (2, 40)
    both = load_config(str(tmp_path), env={"TE_KNOWLEDGE_MAX_CARDS": "2",  # deprecated alias
                                           "TE_CODE_MEMORY_MAX_CARDS": "5"})
    assert both.code_memory_max_cards == 5


def test_a_config_file_written_under_the_former_keys_is_still_read(tmp_path):
    """A `config.json` written before the rename sets the same settings by their former names,
    and `te config set` writes the current ones."""
    from tokeneconomizer.plugin.config import load_config, write_config
    root = tmp_path / "home"
    root.mkdir()
    # Deprecated aliases of `code_memory`, `code_memory_max_cards` and `code_memory_max_tokens`.
    (root / "config.json").write_text(json.dumps({
        "knowledge": "on", "knowledge_max_cards": 2, "knowledge_max_tokens": 40}))
    cfg = load_config(str(root), env={})
    assert cfg.code_memory is True
    assert (cfg.code_memory_max_cards, cfg.code_memory_max_tokens) == (2, 40)
    assert cfg.warnings == []       # read, as every renamed setting is: no complaint for it

    write_config(str(root / "config.json"), {"code_memory_max_cards": 3})
    written = json.loads((root / "config.json").read_text())
    assert written["code_memory_max_cards"] == 3
    assert "knowledge_max_cards" not in written   # the deprecated alias, dropped by the write


# ---- the CLI ----------------------------------------------------------------------------
@pytest.fixture
def te(repo, monkeypatch, capsys):
    """`te --host claude --cwd REPO ...` in a given environment: (exit code, output)."""
    monkeypatch.chdir("/")

    def run(enabled, *argv):
        for name, value in enabled.items():
            monkeypatch.setenv(name, value)
        capsys.readouterr()
        from tokeneconomizer.plugin import cli
        code = cli.main(["--host", "claude", "--cwd", repo, *argv])
        return code, capsys.readouterr().out
    return run


def test_the_former_command_still_lists_the_entries_and_the_help_marks_it_deprecated(
        memory, repo, te, capsys):
    """`te knowledge` is the earlier name of `te code-memory`: it still runs the command, and
    both help texts say it is deprecated."""
    from tokeneconomizer.plugin.cli import build_parser
    cover(memory, repo, "source.txt", "Source is observed")
    assert te(memory, "code-memory")[0] == 0
    code, out = te(memory, "knowledge")      # deprecated alias of `code-memory`
    assert code == 0 and "Source is observed" in out

    top = build_parser().format_help()
    assert "te code-memory" in top
    assert "deprecated" in top.split("te knowledge", 1)[1][:200]   # the deprecated alias
    # `te code-memory --help` says it about the former name in its own help, too.
    with pytest.raises(SystemExit):
        build_parser().parse_args(["code-memory", "--help"])
    assert "deprecated" in capsys.readouterr().out


# ---- the installer ----------------------------------------------------------------------
BASH = shutil.which("bash")
INSTALLER = Path(__file__).parent.parent / "scripts" / "install-beta.sh"


@pytest.mark.skipif(BASH is None, reason="needs bash")
def test_the_installer_accepts_the_former_flag_and_says_it_is_deprecated():
    """`--knowledge` is the earlier name of `--code-memory`: the installer keeps taking it, warns
    once on stderr, and turns Code Memory on, which is all the current flag ever did here."""
    import subprocess
    def run(*argv):
        # `--hosts none` is refused before anything is downloaded, so this stays offline.
        return subprocess.run([BASH, str(INSTALLER), *argv, "--hosts", "none"],
                              capture_output=True, text=True, timeout=60)
    former = run("--knowledge")            # deprecated alias of --code-memory
    assert "warning: --knowledge is deprecated; use --code-memory" in former.stderr
    current = run("--code-memory")
    assert "deprecated" not in current.stderr
    help_text = subprocess.run([BASH, str(INSTALLER), "--help"], capture_output=True, text=True,
                               timeout=60).stdout
    assert "--knowledge" in help_text and "deprecated" in help_text
