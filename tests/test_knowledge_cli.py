"""`te knowledge`: Knowledge's own command surface, and what `te microskills` no longer shows.

Knowledge's entries are inspected, forgotten and brought back through `te knowledge` -- with
Knowledge on or off -- and `te microskills` keeps to the native Facts. Each mechanism reads and
writes its own state only: forgetting an entry of one leaves the other's state, and the Facts'
Injected Block, exactly as they were. An unknown id changes nothing at all, and an inspection
of a repository Knowledge never learned in creates no state directory.
"""
import json
import os
from pathlib import Path

import pytest

from tests.test_knowledge_controller import cover
from tests.test_live_hooks import call, env, repo, run_session, store_for, trap_session  # noqa: F401

NATIVE = "form_repair:run_tests:pytest"
NATIVE_CLAIM = "`pytest …` fails here with command not found; `python -m pytest …` works."


@pytest.fixture
def knowledge(env):
    """Knowledge on, and nothing else, so a hook call shows Knowledge alone."""
    return dict(env, TE_KNOWLEDGE="on", TE_MICROSKILLS="off", TE_LOOPGUARD="off",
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


def knowledge_state(env, repo):  # noqa: F811
    """Knowledge's state file for this repository: its stock, filed under the repository's
    native key."""
    from tokeneconomizer.names import repo_filename
    from tokeneconomizer.plugin.context import LiveContext
    from tokeneconomizer.plugin.hosts import ClaudeCode
    ctx = LiveContext.build(ClaudeCode(), repo, env)
    return os.path.join(ctx.store.base, "mechanisms", "knowledge_state",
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


def test_te_knowledge_lists_the_entries_with_their_proofs_and_sources(
        knowledge, repo, te, capsys):  # noqa: F811
    """The entry, its identity, its proof's validity and where the evidence came from: what
    `te microskills` used to print, under the command that owns it."""
    cover(knowledge, repo, "source.txt", "Source is observed")
    code, out = te(knowledge, "knowledge")
    assert code == 0
    assert "symbol grammars: " in out
    assert "1 Knowledge entry tracked here" in out
    assert "ACTIVE" in out and "rev=1" in out and "proof=valid" in out
    assert "source.txt  Source is observed" in out
    assert "sources=source.txt" in out
    assert "evidence=source.txt session=s0" in out


def test_te_knowledge_names_the_checkout_each_source_was_read_in(knowledge, repo, te):  # noqa: F811
    """Inspection keeps the physical provenance: a source read in another checkout of the
    repository is listed with the root its proof belongs to, and a source read in the checkout
    itself keeps the line it always had."""
    from pathlib import Path
    from tokeneconomizer.knowledge.proof import file_proof
    from tokeneconomizer.knowledge.stage import Knowledge
    from tokeneconomizer.plugin.context import LiveContext
    from tokeneconomizer.plugin.hosts import ClaudeCode
    ctx = LiveContext.build(ClaudeCode(), repo, knowledge)
    (Path(repo) / "source.txt").write_text("observed\n")
    worktree = Path(repo).parent / "worktree"
    worktree.mkdir()
    (worktree / "alpha.txt").write_text("observed there\n")
    stage = Knowledge.load(ctx.repo.key, ctx.mech_dir)
    stage.facts["k"] = Knowledge.FACT_CLS({
        "id": "k", "claim": "Alpha guards beta", "injection": "alpha guards beta",
        "detector": {}, "rev": 1,
        "proof": [file_proof(repo, "source.txt", b"observed\n", complete=True),
                  file_proof(str(worktree), "alpha.txt", b"observed there\n", complete=True)],
        "provenance": {"sources": [{"path": "source.txt", "session": "s0"},
                                   {"path": "alpha.txt", "session": "s1",
                                    "origin": str(worktree.resolve())}],
                       "origin": str(worktree.resolve())}})
    stage.save(ctx.mech_dir)
    code, out = te(knowledge, "knowledge")
    assert code == 0
    assert "sources=source.txt, alpha.txt" in out
    assert "evidence=source.txt session=s0\n" in out
    assert f"evidence=alpha.txt session=s1 origin={worktree.resolve()}" in out


def test_te_knowledge_inspects_a_state_knowledge_is_off_for(knowledge, repo, te):  # noqa: F811
    """An entry learned earlier stays inspectable with Knowledge off: reading it back never
    needs the mechanism to be learning anything."""
    cover(knowledge, repo, "source.txt", "Source is observed")
    off = {k: v for k, v in knowledge.items() if k != "TE_KNOWLEDGE"}
    off["TE_KNOWLEDGE"] = "off"
    code, out = te(off, "knowledge")
    assert code == 0 and "Source is observed" in out


def test_te_knowledge_says_so_and_creates_nothing_when_knowledge_never_learned(
        repo, env, te):  # noqa: F811
    """Nothing learned here: the command says it, and no state directory appears for a
    repository an inspection only looked at."""
    code, out = te(env, "knowledge")
    assert code == 0 and "no Knowledge learned here yet" in out
    assert not os.path.exists(knowledge_state(env, repo))


def test_the_stock_belongs_to_the_repository_not_to_the_checkout(
        knowledge, repo, tmp_path, monkeypatch, capsys):  # noqa: F811
    """An entry learned in one checkout is that repository's: the other checkout of it inspects
    the same stock, files nothing of its own, and creates no second state file."""
    from tests.test_knowledge_share import other_checkout
    from tokeneconomizer.plugin import cli
    cover(knowledge, repo, "source.txt", "Source is observed")
    other = other_checkout(tmp_path)
    (other / "source.txt").write_text("observed\n")

    for name, value in knowledge.items():
        monkeypatch.setenv(name, value)
    capsys.readouterr()
    assert cli.main(["--host", "claude", "--cwd", str(other), "knowledge"]) == 0
    out = capsys.readouterr().out
    assert "1 Knowledge entry tracked here" in out and "proof=valid" in out
    stock = os.path.dirname(knowledge_state(knowledge, repo))
    assert os.listdir(stock) == [os.path.basename(knowledge_state(knowledge, repo))]


def test_a_state_written_before_the_stock_was_shared_is_never_read(
        knowledge, repo, te, tmp_path):  # noqa: F811
    """The stock an earlier version filed per checkout is left exactly where it is and never
    read: an inspection says nothing was learned here, a call naming the covered file is given
    nothing, and the old file is still on disk, byte for byte, afterwards."""
    from pathlib import Path
    from tokeneconomizer.knowledge.paths import stock_path, workspace_id
    from tokeneconomizer.knowledge.proof import file_proof
    from tokeneconomizer.knowledge.stage import Knowledge
    from tokeneconomizer.plugin.context import LiveContext
    from tokeneconomizer.plugin.hosts import ClaudeCode
    ctx = LiveContext.build(ClaudeCode(), repo, knowledge)
    (Path(repo) / "source.txt").write_text("observed\n")
    # What an earlier version wrote: this checkout's paths, filed under its own digest key.
    legacy_key = workspace_id(ctx.repo.label, ctx.repo.root)
    stage = Knowledge(legacy_key)
    stage.facts["source.txt"] = Knowledge.FACT_CLS(
        {"id": "source.txt", "claim": "Source is observed", "injection": "Source is observed",
         "detector": {}, "rev": 1,
         "proof": [file_proof(repo, "source.txt", b"observed\n", complete=True)],
         "provenance": {"sources": [{"path": "source.txt", "session": "s0"}]}})
    stage.save(ctx.mech_dir)
    legacy = stock_path(ctx.mech_dir, legacy_key)
    assert os.path.exists(legacy)
    before = Path(legacy).read_bytes()

    code, out = te(knowledge, "knowledge")
    assert code == 0 and "no Knowledge learned here yet" in out
    assert "Source is observed" not in json.dumps(call(knowledge, post(repo, "cat source.txt")))
    assert Path(legacy).read_bytes() == before


def test_loading_creates_no_state_directory_and_only_saving_does(env, repo):  # noqa: F811
    """Building the state path is pure: a load -- what an inspection and every tool hook do --
    leaves no `knowledge_state/` behind, and the save that writes the state creates the
    directory it needs."""
    from tokeneconomizer.knowledge.stage import Knowledge
    from tokeneconomizer.plugin.context import LiveContext
    from tokeneconomizer.plugin.hosts import ClaudeCode
    ctx = LiveContext.build(ClaudeCode(), repo, env)
    directory = os.path.join(ctx.mech_dir, "knowledge_state")
    stage = Knowledge.load(ctx.repo.key, ctx.mech_dir)
    assert stage.facts == {}
    assert not os.path.exists(directory)
    stage.save(ctx.mech_dir)
    assert os.path.exists(knowledge_state(env, repo))


def test_te_microskills_shows_the_facts_alone_with_knowledge_state_present(
        knowledge, repo, te):  # noqa: F811
    """The two mechanisms have two views: a stored Knowledge entry never appears under
    `te microskills`, which is the Facts' own command."""
    cover(knowledge, repo, "source.txt", "Source is observed")
    code, out = te(knowledge, "microskills")
    assert code == 0 and "Source is observed" not in out
    assert "symbol grammars" not in out and "tracked here" not in out


def test_a_forgotten_entry_leaves_the_injection_and_unforget_brings_it_back(
        knowledge, repo, te):  # noqa: F811
    """`knowledge forget ID` stops the entry being delivered, `knowledge unforget ID` restores
    it -- the lifecycle and the proof it had, unchanged."""
    cover(knowledge, repo, "source.txt", "Source is observed")
    assert "Source is observed" in json.dumps(call(knowledge, post(repo, "cat source.txt")))

    code, out = te(knowledge, "knowledge", "forget", "source.txt")
    assert code == 0 and "forgotten: source.txt  (Source is observed)" in out
    assert "Source is observed" not in json.dumps(
        call(knowledge, post(repo, "cat source.txt", sid="after-forget")))
    state = json.load(open(knowledge_state(knowledge, repo), encoding="utf-8"))
    assert "source.txt" not in state["facts"] and "source.txt" in state["forgotten"]

    # An id already forgotten changes nothing, and is no error.
    code, out = te(knowledge, "knowledge", "forget", "source.txt")
    assert code == 0 and "already forgotten: source.txt" in out

    code, out = te(knowledge, "knowledge", "unforget", "source.txt")
    assert code == 0 and "brought back: source.txt" in out
    state = json.load(open(knowledge_state(knowledge, repo), encoding="utf-8"))
    assert "source.txt" in state["facts"] and state["forgotten"] == {}
    assert "Source is observed" in json.dumps(
        call(knowledge, post(repo, "cat source.txt", sid="back")))


def test_an_unknown_id_is_refused_without_changing_anything(knowledge, repo, te):  # noqa: F811
    """A refused id leaves the entries as they were, the named-known one included, and so does
    an `unforget` of an id no entry ever had."""
    cover(knowledge, repo, "source.txt", "Source is observed")
    before = open(knowledge_state(knowledge, repo), encoding="utf-8").read()
    code, out = te(knowledge, "knowledge", "forget", "source.txt", "no-such-entry")
    assert code == 1 and "no-such-entry" in out and "not changed" in out
    assert open(knowledge_state(knowledge, repo), encoding="utf-8").read() == before
    assert te(knowledge, "knowledge", "unforget", "no-such-entry")[0] == 1
    assert te(knowledge, "knowledge", "forget")[0] == 2         # no id at all
    assert "Source is observed" in json.dumps(call(knowledge, post(repo, "cat source.txt")))


def test_a_knowledge_forget_leaves_the_native_facts_and_their_block_alone(
        env, repo, tmp_path, te):  # noqa: F811
    """The mechanisms are independent: forgetting a Knowledge entry neither rebuilds the Facts'
    Injected Block nor writes their state, and the Facts' own forget leaves Knowledge's state
    byte for byte."""
    with_facts = dict(env, TE_KNOWLEDGE="on")
    assert NATIVE_CLAIM in learn_facts(with_facts, repo, tmp_path)
    cover(with_facts, repo, "source.txt", "Source is observed")
    store = store_for(with_facts, repo)
    injection = store.path("injection.json")
    facts = store.path("mechanisms", "envfacts_state")
    (facts_path,) = [os.path.join(facts, n) for n in os.listdir(facts)]
    block = open(injection, encoding="utf-8").read()
    saved = open(facts_path, encoding="utf-8").read()

    assert te(with_facts, "knowledge", "forget", "source.txt")[0] == 0
    assert open(injection, encoding="utf-8").read() == block
    assert open(facts_path, encoding="utf-8").read() == saved

    # The Facts' own forget leaves Knowledge's state byte for byte, and rebuilds their block.
    knowledge_before = open(knowledge_state(with_facts, repo), encoding="utf-8").read()
    assert te(with_facts, "microskills", "forget", NATIVE)[0] == 0
    assert open(knowledge_state(with_facts, repo), encoding="utf-8").read() == knowledge_before
    assert NATIVE not in store.read("injection.json")["rendered"]


def test_te_knowledge_variants_measures_one_recorded_session_and_creates_nothing(
        knowledge, repo, te):  # noqa: F811
    """`te knowledge variants SESSION` renders A, B and C of a session already on disk, with no
    model call and no state written: an inspection measures what a symbolic digest would send
    beside the reference, and creates nothing for a repository it only looked at."""
    from tests.test_knowledge_representation import BIG_URLS, claude_session
    (Path(repo) / "urls.py").write_text(BIG_URLS)
    transcript = claude_session(Path(repo) / "session.jsonl", repo, ("urls.py",))
    code, out = te(knowledge, "knowledge", "variants", transcript)
    assert code == 0
    rows = [line for line in out.splitlines()
            if line.startswith(("  A ", "  B ", "  C "))]
    assert [row.split()[0] for row in rows] == ["A", "B", "C"]
    assert all("prompt=" in row and "lost=" in row for row in rows)
    # A carries the route table, B and C present the one declaration the module holds.
    assert "What B and C no longer show, per file" in out and "urls.py" in out
    assert not os.path.exists(knowledge_state(knowledge, repo))


def test_te_knowledge_variants_needs_a_session_that_exists(knowledge, repo, te):  # noqa: F811
    """A path that is not a recorded session is refused with what to pass instead, and nothing is
    measured: the command reads a session, it never guesses one."""
    code, out = te(knowledge, "knowledge", "variants", os.path.join(repo, "missing.jsonl"))
    assert code == 2 and "pass the transcript of a finished session" in out
    code, out = te(knowledge, "knowledge", "variants")
    assert code == 2 and "needs the transcript of one finished session" in out
