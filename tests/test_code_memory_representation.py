"""One representation of one finished session: symbols only, and the rules that follow (#192).

Code Memory used to offer a choice of three -- A, the native pipeline; B, the same observations shown
and proved symbols only; C, B plus the recovery lane -- and #187/#188 measured them. The owner then
decided that the symbolic granularity is the only one, so there is nothing left to select: a
complete read is shown as the declarations it holds, a symbol is the unit of evidence, no proof is
a file's and none ever falls back to one, and the recovery lane runs on every fold.

What this file pins is the surviving surface and its boundary with the stored past: the fold row a
session writes, the catalogue a complete read renders as, the two refusals a citation of the wrong
kind earns (`symbol-needed`, `symbol-unresolvable`), the prompt that offers only what admission
accepts, and the retention rules that no rendering may change -- the parent/child listing, the
shared comment, the evicted ref, the multi-source candidacy, and the two checkouts of one version.

Nothing here asserts a matcher's internals: the units and refs the digest presents, the proofs
`evidence` returns or refuses by name, the admission outcome and the delivered text are the surface.
"""
import json
import os
from pathlib import Path
from types import SimpleNamespace

from fixtures import unified_session
from tokeneconomizer.code_memory.capture import record
from tests.test_code_memory_recovery import (BETA, COMMAND, SOURCE, TOTAL_LINES, bash_effect,
                                           hook_captures, post_tool, session_entries, stage_of)
from tests.test_live_hooks import env, repo, run_session, store_for  # noqa: F401

# The exactly six fields a contract proof carries, as spec #247 states them. This is the
# test's own literal, deliberately independent of any constant the product defines.
SIX_FIELDS = {"path", "symbol", "language", "grammar_version", "runtime_version", "sha256"}

ENABLED = {"TE_CODE_MEMORY": "on", "TE_MICROSKILLS": "off", "TE_LOOPGUARD": "off",
           "TE_TOOLPRUNE": "off"}


def live(env):
    """This file's settings on the fixture's environment: Code Memory on, nothing else."""
    return dict(env, **ENABLED)


# ---- the fold row: the lane always runs, and a fold that attempted nothing writes no key -------

def test_a_fold_whose_lane_attempted_nothing_writes_no_recovered_key(tmp_path, env, repo):
    """A session every one of whose results its own host reader answered: the recovery lane runs on
    that fold like every other, and there is nothing for it to look at -- `observation._recovered`
    answers a host that is not Vibe with nothing at all -- so it attempts nothing and the fold row
    is the row every install wrote before #185, with no `recovered` key in it. That is the case the
    #188 report measures on three of its four hosts, and it is why a refusal is never confusable
    with silence."""
    Path(repo, "source.py").write_text(SOURCE)
    transcript = claude_session(tmp_path / "reads-only.jsonl", repo, ("source.py",))
    run_session(live(env), repo, "s0", transcript, host="claude")
    row = store_for(live(env), repo, "claude").read_lines("ledger.jsonl")[-1]
    assert "recovered" not in row["code_memory"]
    # The read is the reader's own observation and nothing else: one unit, and no lane unit beside
    # it, which is what "attempted nothing" means.
    from tokeneconomizer.code_memory.stage import CodeMemory
    from tokeneconomizer.plugin.context import LiveContext
    from tokeneconomizer.plugin.hosts import ClaudeCode
    ctx = LiveContext.build(ClaudeCode(), str(repo), live(env))
    stock = CodeMemory.load(ctx.repo.key, ctx.mech_dir)
    stock.workspace = str(repo)
    assert stock.digest.retained() is True
    assert [unit.get("partial") for session in stock.digest.sessions
            for unit in session["units"]] == [None]      # a complete read, not a lane fragment


# ---- one path: a fold names no representation, and it still runs the lane ---------------------

def folded_once(tmp_path, env, repo):
    """One install folding the same finished Vibe session from a fresh state home, with NOTHING
    named beyond the plugin's own settings: no environment variable selecting a representation,
    no stage attribute, no caller passing one. What comes back is what an installation does."""
    Path(repo, "source.py").write_text(SOURCE)
    effects = [bash_effect("call_1", COMMAND, BETA + "\n")]
    directory = unified_session(tmp_path / "vibe-once", session_entries(COMMAND), effects, sid="s0")
    # The hook runs while the session does, so the capture is already in the store the fold will
    # read: since #190 a recovery proves what was captured at read time, and a fold with no
    # capture has nothing to prove against (`capture-missing`).
    context = SimpleNamespace(repo=SimpleNamespace(root=str(repo)))
    store = store_for(live(env), repo, "vibe")
    for effect in effects:
        record(store, "s0", context, post_tool(effect, "s0"), host="vibe")
    run_session(live(env), repo, "s0", str(directory), host="vibe")
    row = store_for(live(env), repo, "vibe").read_lines("ledger.jsonl")[-1]
    state, = Path(store_for(live(env), repo, "vibe").path("mechanisms", "code_memory_state")).glob(
        "*.json")
    return row, json.loads(state.read_text(encoding="utf-8"))


def test_a_fold_that_names_no_representation_still_collects_the_code_presented(
        tmp_path, env, repo):
    """There is no setting to select and no attribute to flip: with nothing named at all, the fold
    runs the lane, its row says what it collected, and the digest holds the observation it
    collected -- a symbol proof of the declaration, covering only the lines the shell really
    printed. A session whose code was presented and collected needs no second install to look
    different from one that did not."""
    row, state = folded_once(tmp_path, env, repo)
    assert row["code_memory"]["recovered"] == {
        "observations": 1, "whole": 1, "assembled": 0, "fragments": 0, "refused": {}}
    (session,) = state["digest"]["sessions"]
    (unit,) = session["units"]
    assert (unit["path"], unit["partial"], unit["refs"]) == ("source.py", True, ["s0/0.0"])
    assert unit["content"] == BETA
    assert sorted(unit["symbols"]) == ["beta"]
    assert set(unit["symbols"]["beta"]) == SIX_FIELDS
    assert unit["symbols"]["beta"]["symbol"] == "beta"
    assert unit["observed"] == {"reads": [{"offset": 9, "lines": 4}], "total_lines": TOTAL_LINES}


# ---- symbols only: the granularity ADR 0004 now fixes permanently ------------------------------
#
# The unit of evidence is a symbol: a complete read is shown as the declarations it holds, a source
# that names none is refused, and a declaration that cannot be resolved is refused by its own name
# instead of falling back to the file.

def claude_session(path, root, names, said=None):
    """A Claude Code transcript whose one request read each of `names` completely, with the text
    the agent itself wrote after those reads (`said`) when a comment is what is being observed."""
    return claude_turns(path, root, [{"prompt": "work on " + ", ".join(names), "reads": names,
                                      "said": said}])


def claude_turns(path, root, turns):
    """A Claude Code transcript of `turns`: per turn, one real user message, a complete read of
    each of its `reads`, and the text the agent wrote afterwards, which is a comment about the
    reads of that call series."""
    events, number = [], 0
    for turn_number, turn in enumerate(turns):
        events.append({"type": "user", "timestamp": f"2026-11-24T10:0{turn_number}:00.000Z",
                       "message": {"role": "user", "content": [
                           {"type": "text", "text": turn["prompt"]}]}})
        uses, results = [], []
        for name in turn["reads"]:
            content = (Path(root) / name).read_text()
            lines = len(content.splitlines())
            uses.append({"type": "tool_use", "id": f"r{number}", "name": "Read",
                         "input": {"file_path": str(Path(root) / name)}})
            results.append({"type": "user", "message": {"content": [
                {"type": "tool_result", "tool_use_id": f"r{number}", "content": content}]},
                "toolUseResult": {"type": "text", "file": {
                    "filePath": str(Path(root) / name), "content": content,
                    "startLine": 1, "numLines": lines, "totalLines": lines}}})
            number += 1
        events += [{"type": "assistant", "message": {"content": uses}}, *results]
        if turn.get("said"):
            events.append({"type": "assistant", "message": {
                "content": [{"type": "text", "text": turn["said"]}]}})
    Path(path).write_text("\n".join(map(json.dumps, events)))
    return str(path)


def folded_digest(tmp_path, root, names):
    """A digest holding one Claude session that read each of `names` completely: the fold an
    installation makes, and the window the proposer would read."""
    from tokeneconomizer.code_memory.digest import Digest, session_unit
    transcript = claude_session(tmp_path / "session.jsonl", root, names)
    digest = Digest()
    digest.absorb(session_unit(transcript, root, "s0"))
    return digest


def test_the_pipeline_never_proves_a_file(tmp_path):
    """The granularity ADR 0004 now fixes permanently: symbols only.

    A complete read cited with a symbol no grammar can resolve is `symbol-unresolvable` -- there
    is no whole-file proof to keep and no `fallback` record to keep it -- and a source that names
    no symbol is `symbol-needed`. A proof whose kind is a file is never handed back, on any read.
    """
    root = tmp_path / "repo"
    root.mkdir()
    (root / "index.html").write_text("<button id='x'>1</button>\n")
    page = folded_digest(tmp_path, root, ("index.html",))
    assert page.evidence({"ref": "s0/0.0", "symbol": "button"}, root)[3] == "symbol-unresolvable"
    assert page.evidence({"ref": "s0/0.0"}, root) == (None, None, None, "symbol-needed")
    (root / "store.py").write_text("class Store:\n    def read(self):\n        return 1\n")
    digest = folded_digest(tmp_path, root, ("store.py",))
    proof, _session, _origin, reason = digest.evidence({"ref": "s0/0.0", "symbol": "read"}, root)
    assert reason is None and set(proof) == SIX_FIELDS and proof["symbol"] == "Store.read"
    assert "fallback" not in proof


# A Django-shaped module: the imports, the module-level initialisation and the route table stand
# outside every declaration, which is exactly what a file view kept and a symbolic view loses.
URLS = ('import os\n'
        '\n'
        'from django.urls import path\n'
        '\n'
        'from . import views\n'
        '\n'
        'DEBUG = os.environ.get("DJANGO_DEBUG") == "1"\n'
        '\n'
        'urlpatterns = [\n'
        '    path("", views.home),\n'
        '    path("about/", views.about),\n'
        ']\n'
        '\n'
        '\n'
        'def home(request):\n'
        '    """Render the index."""\n'
        '    return views.home(request)\n')

HOME = ('def home(request):\n'
        '    """Render the index."""\n'
        '    return views.home(request)')


def test_the_catalogue_shows_declarations_and_never_the_whole_file(tmp_path):
    """What the catalogue shows for a complete read: the declarations it holds, under the qualified
    names they are cited by, and never the whole file.

    The route table, the imports and the module-level initialisation are the context outside every
    declaration. The catalogue drops them, which is the measurement's "lost out-of-symbol context"
    and the reason `evidence` refuses a source of that read that names no declaration.
    """
    root = tmp_path / "repo"
    root.mkdir()
    (root / "urls.py").write_text(URLS)
    (entry,) = folded_digest(tmp_path, root, ("urls.py",)).view()["excerpts"]
    assert entry["refs"] == ["s0/0.0"]                     # the read, and its own ref
    assert entry["symbols"] == ["home"]
    assert entry["text"] == HOME
    assert "urlpatterns" not in entry["text"] and "import os" not in entry["text"]


def test_a_parent_and_its_children_are_listed_once_and_all_stay_citable(tmp_path):
    """Deduplication by qualified identity: a class and its methods are three symbols of one file,
    one version and one ref.

    The text a symbolic view shows is the outermost declaration's, so a method is never repeated
    line for line inside the class that already holds it -- and every name stays citable, because
    the proof of a child is resolved inside the same observed version.
    """
    root = tmp_path / "repo"
    root.mkdir()
    code = ("class Store:\n"
            "    def read(self):\n"
            "        return 1\n"
            "\n"
            "    def write(self, value):\n"
            "        return value\n")
    (root / "store.py").write_text(code)
    digest = folded_digest(tmp_path, root, ("store.py",))
    (entry,) = digest.view()["excerpts"]
    assert entry["symbols"] == ["Store", "Store.read", "Store.write"]
    assert entry["text"] == code.rstrip("\n")
    assert entry["text"].count("def read") == 1
    for symbol, proof in (("Store", "Store"), ("Store.read", "Store.read"),
                          ("Store.write", "Store.write")):
        evidence, _session, _origin, reason = digest.evidence(
            {"ref": "s0/0.0", "symbol": symbol}, root)
        assert reason is None and set(evidence) == SIX_FIELDS and evidence["symbol"] == proof


def test_the_prompt_offers_no_file_proof(tmp_path):
    """The instructions must not offer what admission refuses: no source is admissible on a file
    proof, so the prompt says a source must name a declaration and that naming none, or one that
    cannot be resolved, is refused -- by the very names admission uses (`symbol-needed`,
    `symbol-unresolvable`)."""
    from tokeneconomizer.code_memory.stage import CodeMemory
    root = tmp_path / "repo"
    root.mkdir()
    (root / "store.py").write_text("def read():\n    return 1\n")
    prompt = CodeMemory("repo")._proposal_prompt()
    assert "stays admissible on a file proof" not in prompt
    assert "symbol-needed" in prompt and "symbol-unresolvable" in prompt
    assert "name a declaration on every source" in prompt


# ---- the optimisations the digest already had, kept ------------------------------------------

def test_a_shared_comment_is_one_entry_that_keeps_every_ref(tmp_path):
    """Deduplication of what the agent said, on the same terms as the code: a sentence written
    once about two reads names both of them, and the same sentence written in two work sequences
    is one entry with two occurrences -- never two entries that would read as two findings."""
    root = tmp_path / "repo"
    root.mkdir()
    (root / "a.py").write_text("def alpha():\n    return 1\n")
    (root / "b.py").write_text("def beta():\n    return 2\n")
    transcript = claude_turns(tmp_path / "two-turns.jsonl", root, [
        {"prompt": "read both", "reads": ["a.py", "b.py"], "said": "both return one"},
        {"prompt": "and again", "reads": ["a.py"], "said": "both return one"}])
    from tokeneconomizer.code_memory.digest import Digest, session_unit
    digest = Digest()
    digest.absorb(session_unit(transcript, root, "s0"))
    (comment,) = digest.view()["comments"]
    assert comment["text"] == "both return one"
    assert sorted(comment["refs"]) == ["s0/0.0", "s0/0.1", "s0/1.0"]
    assert comment["occurrences"] == 2
    assert sorted(entry["sequence"] for entry in comment["provenance"]) == ["s0/0", "s0/1"]


def test_a_ref_the_budget_evicted_is_not_citable(tmp_path):
    """An optimisation never makes an evicted ref citable: the budget is the one it always was, and
    the unit it dropped is not in the catalogue, so citing it is `out-of-digest` -- the rendering
    changes what a shown entry proves, never what was retained."""
    from tokeneconomizer.code_memory.digest import BUDGET
    root = tmp_path / "repo"
    root.mkdir()
    (root / "first.py").write_text("def alpha():\n    return 1\n")
    body = "".join(f"    line_{number} = {number}\n" for number in range(900))
    (root / "second.py").write_text(f"def beta():\n{body}    return 1\n")
    assert len((root / "second.py").read_text()) > BUDGET
    digest = folded_digest(tmp_path, root, ("first.py", "second.py"))
    assert [entry["path"] for entry in digest.view()["excerpts"]] == ["first.py"]
    assert digest.evidence({"ref": "s0/0.1", "symbol": "beta"}, root)[3] == "out-of-digest"


def test_a_multi_source_candidacy_on_the_retained_symbols_is_admitted(tmp_path):
    """The Multi-source Code Memory the digest must keep working for: one candidacy citing two
    retained symbols of two files is admitted, on two symbol proofs, and its contract still
    verifies and still delivers after a mention -- the relation between the files is what a
    symbols-only view has to keep, and it does."""
    from tokeneconomizer.code_memory.stage import CodeMemory
    root = tmp_path / "repo"
    root.mkdir()
    (root / "a.py").write_text("def alpha():\n    return 1\n")
    (root / "b.py").write_text("def beta():\n    return alpha()\n")
    transcript = claude_session(tmp_path / "two-files.jsonl", root, ("a.py", "b.py"))
    stage = CodeMemory("repo")
    stage.workspace = root
    stage.update(transcript, iid="s0")
    (entry_a, entry_b) = stage.digest.view()["excerpts"]
    assert [(entry["path"], entry["symbols"]) for entry in (entry_a, entry_b)] == [
        ("a.py", ["alpha"]), ("b.py", ["beta"])]
    candidate = {"id": "chain", "claim": "beta is alpha returned",
                 "injection": "b.py's beta returns a.py's alpha",
                 "sources": [{"ref": "s0/0.0", "symbol": "alpha"},
                             {"ref": "s0/0.1", "symbol": "beta"}],
                 "detector": {"kind": "proof"}}
    assert stage._admit(candidate) == (True, "admitted")
    (fact,) = stage.facts.values()
    assert all(set(proof) == SIX_FIELDS for proof in fact.spec["proof"])
    assert [(proof["path"], proof["symbol"]) for proof in fact.spec["proof"]] == [
        ("a.py", "alpha"), ("b.py", "beta")]
    assert stage.contract_valid(fact)
    assert "b.py's beta returns a.py's alpha" in stage.selection(
        mentions=[("beta", "b.py", 3, "symbol")])[0]


def test_two_checkouts_of_one_version_keep_their_own_root_when_cited(tmp_path):
    """Deduplication never merges two checkouts into one proof: the same file read to the same
    bytes in two attested roots is one catalogue entry keeping both refs, and citing either resolves
    to the root that read was proved against -- so a symbolic proof still answers for the tree it
    was read in."""
    from tokeneconomizer.code_memory.digest import Digest, session_unit
    from tokeneconomizer.code_memory.provenance import Scope
    root, other = tmp_path / "repo", tmp_path / "worktree"
    root.mkdir()
    other.mkdir()
    for checkout in (root, other):
        (checkout / "store.py").write_text("class Store:\n    def read(self):\n        return 1\n")
    digest = Digest()
    for number, checkout in enumerate((root, other)):
        transcript = claude_session(tmp_path / f"session{number}.jsonl", checkout, ("store.py",))
        digest.absorb(session_unit(transcript, root, f"s{number}",
                                   scope=Scope(root, (other,))))
    (entry,) = digest.view()["excerpts"]
    assert entry["refs"] == ["s0/0.0", "s1/0.0"]
    assert entry["symbols"] == ["Store", "Store.read"]
    assert [Path(digest.evidence({"ref": ref, "symbol": "Store.read"}, root)[2])
            for ref in entry["refs"]] == [root.resolve(), other.resolve()]
