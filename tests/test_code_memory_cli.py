"""`te code-memory`: Code Memory's own command surface, and what `te microskills` no longer shows.

Code Memory's entries are inspected, forgotten and brought back through `te code-memory` -- with
Code Memory on or off -- and `te microskills` keeps to the native Facts. Each mechanism reads and
writes its own state only: forgetting an entry of one leaves the other's state, and the Facts'
Injected Block, exactly as they were. An unknown id changes nothing at all, and an inspection
of a repository Code Memory never learned in creates no state directory.

The A/B/C measurement is not part of this surface any more (#192): with one representation there
is nothing to compare, so the command that compared them is the experiment
`experiments/code_memory_variants.py`.
"""
import json
import os
from pathlib import Path

import pytest

from tests.test_live_hooks import call, env, repo, run_session, store_for, trap_session  # noqa: F401

NATIVE = "form_repair:run_tests:pytest"
NATIVE_CLAIM = "`pytest …` fails here with command not found; `python -m pytest …` works."


@pytest.fixture
def code_memory(env):
    """Code Memory on, and nothing else, so a hook call shows Code Memory alone."""
    return dict(env, TE_CODE_MEMORY="on", TE_MICROSKILLS="off", TE_LOOPGUARD="off",
                TE_TOOLPRUNE="off")


@pytest.fixture
def te(repo, monkeypatch, capsys):
    """`te --host claude --cwd REPO ...` in a given environment: (exit code, output)."""
    monkeypatch.chdir("/")

    def run(enabled, *argv):
        for k, v in enabled.items():
            monkeypatch.setenv(k, v)
        capsys.readouterr()
        from tokeneconomizer.plugin import cli
        code = cli.main(["--host", "claude", "--cwd", repo, *argv])
        return code, capsys.readouterr().out
    return run


def post(repo, command, sid="cli"):
    """The PostToolUse of a shell call that names `command`: what a card is delivered after."""
    return {"hook_event_name": "PostToolUse", "session_id": sid, "cwd": repo,
            "tool_name": "Bash", "tool_input": {"command": command},
            "tool_response": {"content": "ok"}}


def cover_symbol(enabled, repo, path, claim, symbol="observed"):
    """Commit one card covering the declaration `symbol` in `path` to the repository's Code
    Memory state, as a fold would under the single six-field contract: a symbol proof over the
    declaration as the file holds it now.

    Local to this module (#249): `tests.test_code_memory_controller.cover` still plants the
    retired whole-file proof for the modules #250 migrates, and a `.txt` file has no grammar a
    symbol proof could be built on, so this module's fixtures stand on a declared `.py` file.
    """
    from tokeneconomizer.code_memory.proof import symbol_proof
    from tokeneconomizer.code_memory.stage import CodeMemory
    from tokeneconomizer.plugin.context import LiveContext
    from tokeneconomizer.plugin.hosts import ClaudeCode
    (Path(repo) / path).parent.mkdir(parents=True, exist_ok=True)
    if not (Path(repo) / path).exists():
        (Path(repo) / path).write_text(f"def {symbol}():\n    return 1\n")
    ctx = LiveContext.build(ClaudeCode(), repo, enabled)
    stage = CodeMemory.load(ctx.repo.key, ctx.mech_dir)
    proof = symbol_proof(repo, path, (Path(repo) / path).read_bytes(), symbol)
    assert proof is not None          # the fixture plants a contract that really verifies
    stage.facts[path] = CodeMemory.FACT_CLS(
        {"id": path, "claim": claim, "injection": claim, "detector": {},
         "proof": [proof],
         "provenance": {"sources": [{"path": path, "session": "s0"}]}})
    stage.save(ctx.mech_dir)


def code_memory_state(env, repo):  # noqa: F811
    """Code Memory's state file for this repository: its stock, filed under the repository's
    native key."""
    from tokeneconomizer.names import repo_filename
    from tokeneconomizer.plugin.context import LiveContext
    from tokeneconomizer.plugin.hosts import ClaudeCode
    ctx = LiveContext.build(ClaudeCode(), repo, env)
    return os.path.join(ctx.store.base, "mechanisms", "code_memory_state",
                        repo_filename(ctx.repo.key) + ".json")


def learn_facts(env, repo, tmp_path):  # noqa: F811
    """Fold six trap sessions so the native Facts hold `NATIVE`, and return the block."""
    start = {}
    for i in range(6):
        path = str(tmp_path / f"s{i}.jsonl")
        if not os.path.exists(path):
            trap_session(path, repo, i)
        start = run_session(env, repo, f"s{i}", path)
    return (start.get("hookSpecificOutput") or {}).get("additionalContext", "")


def test_te_code_memory_lists_the_entries_with_their_proofs_and_sources(
        code_memory, repo, te, capsys):  # noqa: F811
    """The entry, its identity, its proof's validity and where the evidence came from: what
    `te microskills` used to print, under the command that owns it."""
    cover_symbol(code_memory, repo, "source.py", "Source is observed")
    code, out = te(code_memory, "code-memory")
    assert code == 0
    assert "symbol grammars: " in out
    assert "1 Code Memory entry tracked here" in out
    assert "ACTIVE" in out and "rev=1" in out and "proof=valid" in out
    assert "source.py  Source is observed" in out
    assert "sources=source.py" in out
    assert "evidence=source.py session=s0" in out


def test_a_valid_named_declaration_prints_proof_valid(code_memory, repo, te):  # noqa: F811
    """The verdict a contract earns: an entry whose six-field symbol proof still verifies
    against this checkout prints `proof=valid` -- one verdict whatever the proof's shape, and
    no line added beside it."""
    cover_symbol(code_memory, repo, "source.py", "Source is observed")
    code, out = te(code_memory, "code-memory")
    assert code == 0
    lines = out.splitlines()
    assert lines[0].startswith("symbol grammars: ")
    assert lines[1:] == [
        "",
        "1 Code Memory entry tracked here (`code-memory forget ID` stops one being injected, "
        "`code-memory unforget ID` brings it back):",
        "  ACTIVE    rev=1 proof=valid source.py  Source is observed",
        "    sources=source.py",
        "    evidence=source.py session=s0",
    ]


@pytest.mark.parametrize("shape", ["fallback-key", "missing-field"])
def test_an_incomplete_contract_prints_proof_invalid_and_no_extra_line(
        code_memory, repo, te, shape):  # noqa: F811
    """`proof=invalid` and not one line more (#247): a stored contract that is incomplete or
    malformed -- a proof still carrying the retired whole-file `fallback` history key (an extra
    field), or one missing a field -- prints the invalid verdict and no additional line. The
    `fallback` display block is gone, and nothing else is printed for an invalid contract."""
    from tokeneconomizer.code_memory.proof import symbol_proof
    from tokeneconomizer.code_memory.stage import CodeMemory
    from tokeneconomizer.plugin.context import LiveContext
    from tokeneconomizer.plugin.hosts import ClaudeCode
    ctx = LiveContext.build(ClaudeCode(), repo, code_memory)
    data = b"def observed():\n    return 1\n"
    (Path(repo) / "source.py").write_bytes(data)
    proof = symbol_proof(repo, "source.py", data, "observed")
    assert proof is not None          # the fixture itself must be well built
    if shape == "fallback-key":
        stored = dict(proof, fallback="whole-file, before #192")    # an extra field: malformed
    else:
        stored = {k: v for k, v in proof.items() if k != "sha256"}   # incomplete
    stage = CodeMemory.load(ctx.repo.key, ctx.mech_dir)
    stage.facts["source.py"] = CodeMemory.FACT_CLS(
        {"id": "source.py", "claim": "Source is observed", "injection": "Source is observed",
         "detector": {}, "rev": 1, "proof": [stored],
         "provenance": {"sources": [{"path": "source.py", "session": "s0"}]}})
    stage.save(ctx.mech_dir)
    code, out = te(code_memory, "code-memory")
    assert code == 0
    assert "fallback" not in out
    lines = out.splitlines()
    assert lines[0].startswith("symbol grammars: ")
    assert lines[1:] == [
        "",
        "1 Code Memory entry tracked here (`code-memory forget ID` stops one being injected, "
        "`code-memory unforget ID` brings it back):",
        "  ACTIVE    rev=1 proof=invalid source.py  Source is observed",
        "    sources=source.py",
        "    evidence=source.py session=s0",
    ]


def test_te_code_memory_names_the_checkout_each_source_was_read_in(code_memory, repo, te):  # noqa: F811
    """Inspection keeps the physical provenance: a source read in another checkout of the
    repository is listed with the root its proof belongs to, and a source read in the checkout
    itself keeps the line it always had."""
    from tokeneconomizer.code_memory.proof import symbol_proof
    from tokeneconomizer.code_memory.stage import CodeMemory
    from tokeneconomizer.plugin.context import LiveContext
    from tokeneconomizer.plugin.hosts import ClaudeCode
    ctx = LiveContext.build(ClaudeCode(), repo, code_memory)
    data = b"def observed():\n    return 1\n"
    (Path(repo) / "source.py").write_bytes(data)
    worktree = Path(repo).parent / "worktree"
    worktree.mkdir()
    alpha = b"def alpha():\n    return 1\n"
    (worktree / "alpha.py").write_bytes(alpha)
    stage = CodeMemory.load(ctx.repo.key, ctx.mech_dir)
    stage.facts["k"] = CodeMemory.FACT_CLS({
        "id": "k", "claim": "Alpha guards beta", "injection": "alpha guards beta",
        "detector": {}, "rev": 1,
        "proof": [symbol_proof(repo, "source.py", data, "observed"),
                  symbol_proof(str(worktree), "alpha.py", alpha, "alpha")],
        "provenance": {"sources": [{"path": "source.py", "session": "s0"},
                                   {"path": "alpha.py", "session": "s1",
                                    "origin": str(worktree.resolve())}],
                       "origin": str(worktree.resolve())}})
    stage.save(ctx.mech_dir)
    code, out = te(code_memory, "code-memory")
    assert code == 0
    assert "sources=source.py, alpha.py" in out
    assert "evidence=source.py session=s0\n" in out
    assert f"evidence=alpha.py session=s1 origin={worktree.resolve()}" in out


def test_te_code_memory_inspects_a_state_code_memory_is_off_for(code_memory, repo, te):  # noqa: F811
    """An entry learned earlier stays inspectable with Code Memory off: reading it back never
    needs the mechanism to be learning anything."""
    cover_symbol(code_memory, repo, "source.py", "Source is observed")
    off = {k: v for k, v in code_memory.items() if k != "TE_CODE_MEMORY"}
    off["TE_CODE_MEMORY"] = "off"
    code, out = te(off, "code-memory")
    assert code == 0 and "Source is observed" in out


def test_te_code_memory_says_so_and_creates_nothing_when_code_memory_never_learned(
        repo, env, te):  # noqa: F811
    """Nothing learned here: the command says it, and no state directory appears for a
    repository an inspection only looked at."""
    code, out = te(env, "code-memory")
    assert code == 0 and "no Code Memory learned here yet" in out
    assert not os.path.exists(code_memory_state(env, repo))


def test_the_stock_belongs_to_the_repository_not_to_the_checkout(
        code_memory, repo, tmp_path, monkeypatch, capsys):  # noqa: F811
    """An entry learned in one checkout is that repository's: the other checkout of it inspects
    the same stock, files nothing of its own, and creates no second state file."""
    from tests.test_code_memory_share import other_checkout
    from tokeneconomizer.plugin import cli
    cover_symbol(code_memory, repo, "source.py", "Source is observed")
    other = other_checkout(tmp_path)
    (other / "source.py").write_bytes((Path(repo) / "source.py").read_bytes())

    for name, value in code_memory.items():
        monkeypatch.setenv(name, value)
    capsys.readouterr()
    assert cli.main(["--host", "claude", "--cwd", str(other), "code-memory"]) == 0
    out = capsys.readouterr().out
    assert "1 Code Memory entry tracked here" in out and "proof=valid" in out
    stock = os.path.dirname(code_memory_state(code_memory, repo))
    assert os.listdir(stock) == [os.path.basename(code_memory_state(code_memory, repo))]


def test_a_state_written_before_the_stock_was_shared_is_never_read(
        code_memory, repo, te, tmp_path):  # noqa: F811
    """The stock an earlier version filed per checkout is left exactly where it is and never
    read: an inspection says nothing was learned here, a call naming the covered file is given
    nothing, and the old file is still on disk, byte for byte, afterwards."""
    from tokeneconomizer.code_memory.paths import stock_path, workspace_id
    from tokeneconomizer.code_memory.proof import symbol_proof
    from tokeneconomizer.code_memory.stage import CodeMemory
    from tokeneconomizer.plugin.context import LiveContext
    from tokeneconomizer.plugin.hosts import ClaudeCode
    ctx = LiveContext.build(ClaudeCode(), repo, code_memory)
    data = b"def observed():\n    return 1\n"
    (Path(repo) / "source.py").write_bytes(data)
    # What an earlier version wrote: this checkout's paths, filed under its own digest key.
    legacy_key = workspace_id(ctx.repo.label, ctx.repo.root)
    stage = CodeMemory(legacy_key)
    stage.facts["source.py"] = CodeMemory.FACT_CLS(
        {"id": "source.py", "claim": "Source is observed", "injection": "Source is observed",
         "detector": {}, "rev": 1,
         "proof": [symbol_proof(repo, "source.py", data, "observed")],
         "provenance": {"sources": [{"path": "source.py", "session": "s0"}]}})
    stage.save(ctx.mech_dir)
    legacy = stock_path(ctx.mech_dir, legacy_key)
    assert os.path.exists(legacy)
    before = Path(legacy).read_bytes()

    code, out = te(code_memory, "code-memory")
    assert code == 0 and "no Code Memory learned here yet" in out
    assert "Source is observed" not in json.dumps(call(code_memory, post(repo, "cat source.py")))
    assert Path(legacy).read_bytes() == before


def test_loading_creates_no_state_directory_and_only_saving_does(env, repo):  # noqa: F811
    """Building the state path is pure: a load -- what an inspection and every tool hook do --
    leaves no `code_memory_state/` behind, and the save that writes the state creates the
    directory it needs."""
    from tokeneconomizer.code_memory.stage import CodeMemory
    from tokeneconomizer.plugin.context import LiveContext
    from tokeneconomizer.plugin.hosts import ClaudeCode
    ctx = LiveContext.build(ClaudeCode(), repo, env)
    directory = os.path.join(ctx.mech_dir, "code_memory_state")
    stage = CodeMemory.load(ctx.repo.key, ctx.mech_dir)
    assert stage.facts == {}
    assert not os.path.exists(directory)
    stage.save(ctx.mech_dir)
    assert os.path.exists(code_memory_state(env, repo))


def test_te_microskills_shows_the_facts_alone_with_code_memory_state_present(
        code_memory, repo, te):  # noqa: F811
    """The two mechanisms have two views: a stored Code Memory entry never appears under
    `te microskills`, which is the Facts' own command."""
    cover_symbol(code_memory, repo, "source.py", "Source is observed")
    code, out = te(code_memory, "microskills")
    assert code == 0 and "Source is observed" not in out
    assert "symbol grammars" not in out and "tracked here" not in out


def test_a_forgotten_entry_leaves_the_injection_and_unforget_brings_it_back(
        code_memory, repo, te):  # noqa: F811
    """`code-memory forget ID` stops the entry being delivered, `code-memory unforget ID` restores
    it -- the lifecycle and the proof it had, unchanged."""
    cover_symbol(code_memory, repo, "source.py", "Source is observed")
    assert "Source is observed" in json.dumps(call(code_memory, post(repo, "cat source.py")))

    code, out = te(code_memory, "code-memory", "forget", "source.py")
    assert code == 0 and "forgotten: source.py  (Source is observed)" in out
    assert "Source is observed" not in json.dumps(
        call(code_memory, post(repo, "cat source.py", sid="after-forget")))
    state = json.load(open(code_memory_state(code_memory, repo), encoding="utf-8"))
    assert "source.py" not in state["facts"] and "source.py" in state["forgotten"]

    # An id already forgotten changes nothing, and is no error.
    code, out = te(code_memory, "code-memory", "forget", "source.py")
    assert code == 0 and "already forgotten: source.py" in out

    code, out = te(code_memory, "code-memory", "unforget", "source.py")
    assert code == 0 and "brought back: source.py" in out
    state = json.load(open(code_memory_state(code_memory, repo), encoding="utf-8"))
    assert "source.py" in state["facts"] and state["forgotten"] == {}
    assert "Source is observed" in json.dumps(
        call(code_memory, post(repo, "cat source.py", sid="back")))


def test_an_unknown_id_is_refused_without_changing_anything(code_memory, repo, te):  # noqa: F811
    """A refused id leaves the entries as they were, the named-known one included, and so does
    an `unforget` of an id no entry ever had."""
    cover_symbol(code_memory, repo, "source.py", "Source is observed")
    before = open(code_memory_state(code_memory, repo), encoding="utf-8").read()
    code, out = te(code_memory, "code-memory", "forget", "source.py", "no-such-entry")
    assert code == 1 and "no-such-entry" in out and "not changed" in out
    assert open(code_memory_state(code_memory, repo), encoding="utf-8").read() == before
    assert te(code_memory, "code-memory", "unforget", "no-such-entry")[0] == 1
    assert te(code_memory, "code-memory", "forget")[0] == 2         # no id at all
    assert "Source is observed" in json.dumps(call(code_memory, post(repo, "cat source.py")))


def test_a_code_memory_forget_leaves_the_native_facts_and_their_block_alone(
        env, repo, tmp_path, te):  # noqa: F811
    """The mechanisms are independent: forgetting a Code Memory entry neither rebuilds the Facts'
    Injected Block nor writes their state, and the Facts' own forget leaves Code Memory's state
    byte for byte."""
    with_facts = dict(env, TE_CODE_MEMORY="on")
    assert NATIVE_CLAIM in learn_facts(with_facts, repo, tmp_path)
    cover_symbol(with_facts, repo, "source.py", "Source is observed")
    store = store_for(with_facts, repo)
    injection = store.path("injection.json")
    facts = store.path("mechanisms", "envfacts_state")
    (facts_path,) = [os.path.join(facts, n) for n in os.listdir(facts)]
    block = open(injection, encoding="utf-8").read()
    saved = open(facts_path, encoding="utf-8").read()

    assert te(with_facts, "code-memory", "forget", "source.py")[0] == 0
    assert open(injection, encoding="utf-8").read() == block
    assert open(facts_path, encoding="utf-8").read() == saved

    # The Facts' own forget leaves Code Memory's state byte for byte, and rebuilds their block.
    code_memory_before = open(code_memory_state(with_facts, repo), encoding="utf-8").read()
    assert te(with_facts, "microskills", "forget", NATIVE)[0] == 0
    assert open(code_memory_state(with_facts, repo), encoding="utf-8").read() == code_memory_before
    assert NATIVE not in store.read("injection.json")["rendered"]
