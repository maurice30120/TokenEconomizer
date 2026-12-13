"""The three representations of one finished session, side by side: A, B and C (#187).

A is the native pipeline, unchanged, and the product's default. B is a strictly symbolic
presentation built from the observations the native readers already produce: a symbol and never a
whole file as the unit of evidence, with no file fallback for any reason. C is B plus the recovery
lane of #185/#186, so it also learns what a tool the readers have no shape for presented.

What this file pins is the boundary between them: the reference path reads no recovery lane and
writes the fold row it always wrote, the symbolic variants prove no file and never fall back, and
the same folded state can be rendered all three ways and measured -- prompt characters, code,
comments, refs, the saturation of the session budget, coverage, repetitions and the context outside
every declaration that a strictly symbolic view loses.

Nothing here asserts a matcher's internals: the units and refs the digest presents, the proofs
`evidence` returns or refuses by name, the admission outcome, the delivered text and the measured
numbers are the surface.
"""
import json
import os
from pathlib import Path
from types import SimpleNamespace

from fixtures import unified_session
from tokeneconomizer.knowledge.capture import record
from tests.test_knowledge_recovery import (BETA, COMMAND, SOURCE, TOTAL_LINES, bash_effect,
                                           hook_captures, post_tool, session_entries, stage_of)
from tests.test_live_hooks import env, repo, run_session, store_for  # noqa: F401

ENABLED = {"TE_KNOWLEDGE": "on", "TE_MICROSKILLS": "off", "TE_LOOPGUARD": "off",
           "TE_TOOLPRUNE": "off"}


def live(env):
    """This file's settings on the fixture's environment: Knowledge on, nothing else."""
    return dict(env, **ENABLED)


def folded(tmp_path, env, repo, sid="s0", command=COMMAND, printed=None, entries=None):
    """Fold one finished Vibe session whose shell printed a declaration, and return its row."""
    Path(repo, "source.py").write_text(SOURCE)
    directory = unified_session(tmp_path / f"vibe-{sid}", entries or session_entries(command),
                                [bash_effect("call_1", command, printed or BETA + "\n")], sid=sid)
    run_session(live(env), repo, sid, str(directory), host="vibe")
    return store_for(live(env), repo, "vibe").read_lines("ledger.jsonl")[-1]


# ---- A: the reference path, with no recovery lane -------------------------------------------

def test_the_reference_fold_reads_no_recovery_lane(tmp_path, env, repo):
    """A finished session whose shell printed a whole declaration is, under A, exactly what it
    was before #185: the reader answers for no tool but the read tool, the digest keeps no unit
    for that result, and the fold row carries no `recovered` key at all."""
    row = folded(tmp_path, env, repo)
    assert "recovered" not in row["knowledge"]
    assert stage_of(live(env), repo).digest.retained() is False


# ---- selecting a representation: the setting, and A when nothing names one -------------------

def folded_under(tmp_path, env, repo, variant=None):
    """One install folding the same finished Vibe session, in its own state home and under the
    representation its SETTINGS name (`knowledge_variant`; nothing when None, which is the
    default every install runs). A second home is a second install: the two folds cannot see
    each other's stock, so the rows below are the two representations and nothing else."""
    name = variant or "default"
    settings = dict(live(env), TOKENECONOMIZER_HOME=os.path.join(env["TOKENECONOMIZER_HOME"], name))
    if variant is not None:
        settings["TE_KNOWLEDGE_VARIANT"] = variant
    Path(repo, "source.py").write_text(SOURCE)
    effects = [bash_effect("call_1", COMMAND, BETA + "\n")]
    directory = unified_session(tmp_path / f"vibe-{name}", session_entries(COMMAND), effects,
                                sid="s0")
    # The hook runs while the session does, so the capture is already in the store the fold will
    # read: since #190 a recovery proves what was captured at read time, and C with no capture
    # has nothing to prove against (`capture-missing`), which is what the reference fold shows.
    context = SimpleNamespace(repo=SimpleNamespace(root=str(repo)))
    store = store_for(settings, repo, "vibe")
    for effect in effects:
        record(store, "s0", context, post_tool(effect, "s0"), host="vibe")
    run_session(settings, repo, "s0", str(directory), host="vibe")
    row = store_for(settings, repo, "vibe").read_lines("ledger.jsonl")[-1]
    state, = Path(store_for(settings, repo, "vibe").path("mechanisms", "knowledge_state")).glob(
        "*.json")
    return row, json.loads(state.read_text(encoding="utf-8"))


def test_the_settings_select_the_representation_and_an_unset_one_is_the_reference(
        tmp_path, env, repo):
    """The representation a fold proves under is a SETTING, not something a caller reaches into
    the stage for -- and with no setting at all the fold is A.

    The same recorded session, whose shell printed a whole declaration: folded with nothing
    selected, it writes the row the reference has always written (no `recovered` key, no unit in
    the digest, so nothing of that declaration is citable); folded with C named, the lane runs,
    its row says what it collected, and the digest holds the observation it collected -- a
    symbol proof of the declaration, covering only the lines the shell really printed.
    """
    reference_row, reference_state = folded_under(tmp_path, env, repo)
    assert "recovered" not in reference_row["knowledge"]
    assert [unit for session in reference_state["digest"]["sessions"]
            for unit in session["units"]] == []

    symbolic_row, symbolic_state = folded_under(tmp_path, env, repo, "C")
    assert symbolic_row["knowledge"]["recovered"] == {
        "observations": 1, "whole": 1, "assembled": 0, "fragments": 0, "refused": {}}
    (session,) = symbolic_state["digest"]["sessions"]
    (unit,) = session["units"]
    assert (unit["path"], unit["partial"], unit["refs"]) == ("source.py", True, ["s0/0.0"])
    assert unit["content"] == BETA
    assert sorted(unit["symbols"]) == ["beta"]
    assert unit["symbols"]["beta"]["kind"] == "symbol"
    assert unit["observed"] == {"reads": [{"offset": 9, "lines": 4}], "total_lines": TOTAL_LINES}


# ---- B and C: symbols only, and the granularity difference with ADR 0004 ---------------------
#
# A complete read is a file proof under A, and the candidate may cite it with no symbol at all.
# Under B and C the unit of evidence is a symbol: a complete read is shown as the declarations it
# holds, a source that names none is refused, and a declaration that cannot be resolved is refused
# by its own name instead of falling back to the file. A keeps both behaviours: it is the control.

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


def folded_digest(tmp_path, root, names, variant="A"):
    """A digest holding one Claude session that read each of `names` completely, rendered in
    `variant`: the same observations, whichever representation reads them."""
    from tokeneconomizer.knowledge.digest import Digest, session_unit
    transcript = claude_session(tmp_path / f"session-{variant}.jsonl", root, names)
    digest = Digest(variant=variant)
    digest.absorb(session_unit(transcript, root, "s0", variant=variant))
    return digest


def test_b_and_c_never_prove_a_file(tmp_path):
    """The explicit granularity difference with ADR 0004.

    A proves what it observed: a complete read cited with a symbol no grammar can resolve keeps
    the whole file's proof and its `fallback` record, and a source that names no symbol is the
    file itself. B and C prove symbols only -- the same page cited with that symbol is
    `symbol-unresolvable`, a source naming no symbol is `symbol-needed` -- and neither ever hands
    back a proof whose kind is a file.
    """
    root = tmp_path / "repo"
    root.mkdir()
    (root / "index.html").write_text("<button id='x'>1</button>\n")
    reference = folded_digest(tmp_path, root, ("index.html",), "A")
    proof, _session, _origin, reason = reference.evidence({"ref": "s0/0.0", "symbol": "button"},
                                                          root)
    assert reason is None and proof["kind"] == "file"
    assert proof["fallback"] == {"symbol": "button", "reason": "symbol-unresolvable"}
    assert reference.evidence({"ref": "s0/0.0"}, root)[0]["sha256"]   # the file's own bytes
    for variant in ("B", "C"):
        digest = folded_digest(tmp_path, root, ("index.html",), variant)
        assert digest.evidence({"ref": "s0/0.0", "symbol": "button"}, root)[3] == (
            "symbol-unresolvable")
        assert digest.evidence({"ref": "s0/0.0"}, root)[3] == "symbol-needed"
    (root / "store.py").write_text("class Store:\n    def read(self):\n        return 1\n")
    for variant in ("B", "C"):
        digest = folded_digest(tmp_path, root, ("store.py",), variant)
        proof, _session, _origin, reason = digest.evidence({"ref": "s0/0.0", "symbol": "read"},
                                                           root)
        assert (reason, proof["kind"], proof["symbol"]) == (None, "symbol", "Store.read")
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

# The same module with a route table of a realistic size: what a file view carries and a symbolic
# view drops, and enough of it that the presentation is measured on more than its own instructions.
BIG_URLS = URLS.replace('urlpatterns = [\n',
                        'urlpatterns = [\n'
                        + "".join(f'    path("page{number}/", views.page{number}),\n'
                                  for number in range(40)))


def test_the_symbolic_catalogue_shows_declarations_and_never_the_whole_file(tmp_path):
    """What B and C show for a complete read: the declarations it holds, under the qualified names
    they are cited by, and never the whole file.

    The route table, the imports and the module-level initialisation are the context outside every
    declaration. A keeps them -- they are what a file proof is over -- and B/C drop them, which is
    the measurement's "lost out-of-symbol context" and the reason `evidence` refuses a source of
    that read that names no declaration.
    """
    root = tmp_path / "repo"
    root.mkdir()
    (root / "urls.py").write_text(URLS)
    (reference,) = folded_digest(tmp_path, root, ("urls.py",), "A").view()["excerpts"]
    assert reference["text"] == URLS and "urlpatterns" in reference["text"]
    for variant in ("B", "C"):
        (entry,) = folded_digest(tmp_path, root, ("urls.py",), variant).view()["excerpts"]
        assert entry["refs"] == reference["refs"] == ["s0/0.0"]   # the same read, the same ref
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
    digest = folded_digest(tmp_path, root, ("store.py",), "B")
    (entry,) = digest.view()["excerpts"]
    assert entry["symbols"] == ["Store", "Store.read", "Store.write"]
    assert entry["text"] == code.rstrip("\n")
    assert entry["text"].count("def read") == 1
    for symbol, proof in (("Store", "Store"), ("Store.read", "Store.read"),
                          ("Store.write", "Store.write")):
        evidence, _session, _origin, reason = digest.evidence(
            {"ref": "s0/0.0", "symbol": symbol}, root)
        assert (reason, evidence["kind"], evidence["symbol"]) == (None, "symbol", proof)


def test_the_symbolic_prompt_stops_offering_a_file_proof(tmp_path, monkeypatch):
    """The instructions follow the representation, because they must not offer what the variant
    refuses: under A a source with no symbol is admissible on the file proof it becomes, and under
    B and C the prompt says a source must name a declaration and that naming none, or one that
    cannot be resolved, is refused -- by the names admission would use."""
    from tokeneconomizer.knowledge.stage import Knowledge
    root = tmp_path / "repo"
    root.mkdir()
    (root / "store.py").write_text("def read():\n    return 1\n")
    monkeypatch.setattr(Knowledge, "variant", "A")
    reference = Knowledge("repo")._proposal_prompt()
    assert "stays admissible on a file proof" in reference
    assert "symbol-needed" not in reference
    for variant in ("B", "C"):
        monkeypatch.setattr(Knowledge, "variant", variant)
        prompt = Knowledge("repo")._proposal_prompt()
        assert "stays admissible on a file proof" not in prompt
        assert "symbol-needed" in prompt and "symbol-unresolvable" in prompt
        # The rest of the contract is the same prompt: only the evidence it may promise changed.
        assert prompt.startswith(reference.split("omit it then")[0])


# ---- the measurement: one session, three representations, the same folded state -------------

def test_the_same_folded_session_is_measured_in_all_three_representations(tmp_path):
    """What the ticket asks a measurement to show, on one session.

    Each representation reports the complete prompt it would send (characters and the estimated
    tokens), the code, comment and ref volume it carries, how much of the session's budget it
    saturated and which refs the budget evicted, how many reads it covered and how many it
    deduplicated, and -- for a symbolic one -- the context outside every declaration that a file
    view kept (`lost`). The same folded state feeds all three: A and B are the same observations,
    C adds the recovery lane's, and nothing here calls a model.
    """
    from tokeneconomizer.knowledge.variants import representations
    root = tmp_path / "repo"
    root.mkdir()
    (root / "urls.py").write_text(BIG_URLS)
    (root / "store.py").write_text("class Store:\n    def read(self):\n        return 1\n")
    transcript = claude_session(tmp_path / "measured.jsonl", root, ("urls.py", "store.py"))
    report = representations(transcript, root, "s0", host="claude", repo="acme/widget")
    assert sorted(report["variants"]) == ["A", "B", "C"]
    reference, symbolic_only, collected = (report["variants"][name] for name in ("A", "B", "C"))
    # The same folded state: the same reads, the same refs, the same budget.
    assert reference["coverage"]["reads"] == symbolic_only["coverage"]["reads"] == 2
    assert collected["coverage"]["reads"] >= symbolic_only["coverage"]["reads"]
    assert reference["prompt_tokens"] == (reference["prompt_chars"] + 3) // 4
    assert reference["saturation"]["budget"] == 16_000
    assert symbolic_only["saturation"] == reference["saturation"]
    assert reference["repetitions"]["merged"] == 0 and reference["repetitions"]["entries"] == 2
    # The presentation alone already costs less: the route table and the imports are outside
    # every declaration, and a symbolic view keeps neither of them.
    assert reference["code_chars"] > symbolic_only["code_chars"] > 0
    assert symbolic_only["ref_chars"] == reference["ref_chars"] > 0
    assert reference["prompt_chars"] > symbolic_only["prompt_chars"]
    assert reference["lost"] == {"lines": 0, "chars": 0, "imports": 0, "files": []}
    assert symbolic_only["lost"]["imports"] == 3 and symbolic_only["lost"]["lines"] > 3
    assert symbolic_only["lost"]["chars"] > 0
    # C collects one result more than the readers answered for -- here, none, so it equals B.
    assert collected["refusals"] == {} and reference["refusals"] is None
    assert representations(transcript, root, "s0", host="claude", repo="acme/widget") == report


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
    for variant in ("A", "B", "C"):
        from tokeneconomizer.knowledge.digest import Digest, session_unit
        digest = Digest(variant=variant)
        digest.absorb(session_unit(transcript, root, "s0", variant=variant))
        (comment,) = digest.view()["comments"]
        assert comment["text"] == "both return one"
        assert sorted(comment["refs"]) == ["s0/0.0", "s0/0.1", "s0/1.0"]
        assert comment["occurrences"] == 2
        assert sorted(entry["sequence"] for entry in comment["provenance"]) == ["s0/0", "s0/1"]


def test_a_ref_the_budget_evicted_is_not_citable_in_a_symbolic_view(tmp_path):
    """An optimisation never makes an evicted ref citable: the budget is the one it always was, and
    the unit it dropped is not in the catalogue, so citing it is `out-of-digest` under B as under
    A -- a symbolic presentation changes what a shown entry proves, never what was retained."""
    from tokeneconomizer.knowledge.digest import BUDGET
    root = tmp_path / "repo"
    root.mkdir()
    (root / "first.py").write_text("def alpha():\n    return 1\n")
    body = "".join(f"    line_{number} = {number}\n" for number in range(900))
    (root / "second.py").write_text(f"def beta():\n{body}    return 1\n")
    assert len((root / "second.py").read_text()) > BUDGET
    transcript = claude_session(tmp_path / "over-budget.jsonl", root, ("first.py", "second.py"))
    for variant in ("A", "B", "C"):
        digest = folded_digest(tmp_path, root, ("first.py", "second.py"), variant)
        assert [entry["path"] for entry in digest.view()["excerpts"]] == ["first.py"]
        assert digest.evidence({"ref": "s0/0.1", "symbol": "beta"}, root)[3] == "out-of-digest"


def test_a_multi_source_candidacy_on_the_retained_symbols_is_admitted(tmp_path, monkeypatch):
    """The Multi-source Knowledge the digest must keep working for: one candidacy citing two
    retained symbols of two files is admitted under C, on two symbol proofs, and its contract still
    verifies and still delivers after a mention -- the relation between the files is what a symbol
    view has to keep, and it does."""
    from tokeneconomizer.knowledge.stage import Knowledge
    monkeypatch.setattr(Knowledge, "variant", "C")
    root = tmp_path / "repo"
    root.mkdir()
    (root / "a.py").write_text("def alpha():\n    return 1\n")
    (root / "b.py").write_text("def beta():\n    return alpha()\n")
    transcript = claude_session(tmp_path / "two-files.jsonl", root, ("a.py", "b.py"))
    stage = Knowledge("repo")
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
    assert [(proof["kind"], proof["path"], proof["symbol"]) for proof in fact.spec["proof"]] == [
        ("symbol", "a.py", "alpha"), ("symbol", "b.py", "beta")]
    assert stage.contract_valid(fact)
    assert "b.py's beta returns a.py's alpha" in stage.selection(
        mentions=[("beta", "b.py", 3, "symbol")])[0]


def test_the_collection_a_lane_adds_is_the_b_to_c_difference(tmp_path):
    """The lane is what C adds, and the measurement shows it as such: a Vibe session whose shell
    printed a whole declaration, which no host reader answered for.

    A and B retain nothing from it -- there is no unit to propose from, so no proposal would be
    made at all -- and C retains the one symbol it presented, with the lane's own record of what
    it did. Same window, same budget, same session: the difference is collection, not
    presentation.
    """
    from tokeneconomizer.knowledge.digest import Digest, session_unit
    from tokeneconomizer.knowledge.variants import representations
    root = tmp_path / "repo"
    root.mkdir()
    (root / "source.py").write_text(SOURCE)
    effects = [bash_effect("call_1", "sed -n '9,12p' source.py", BETA + "\n")]
    session = unified_session(tmp_path / "vibe", session_entries("sed -n '9,12p' source.py"),
                              effects, sid="s0")
    # the hook captures what the result showed, at the instant it was returned
    captures = hook_captures(tmp_path, root, effects)
    for variant in ("A", "B"):
        digest = Digest(variant=variant)
        digest.absorb(session_unit(session, root, "s0", host="vibe", captures=captures,
                                   variant=variant))
        assert digest.retained() is False
        assert digest.view()["excerpts"] == []
    digest = Digest(variant="C")
    digest.absorb(session_unit(session, root, "s0", host="vibe", captures=captures, variant="C"))
    assert digest.retained() is True
    (entry,) = digest.view()["excerpts"]
    assert (entry["path"], entry["symbols"], entry["text"]) == ("source.py", ["beta"], BETA)
    report = representations(session, root, "s0", host="vibe", captures=captures,
                             repo="acme/widget")["variants"]
    assert [report[name]["coverage"]["reads"] for name in ("A", "B", "C")] == [0, 0, 1]
    assert report["C"]["coverage"]["fraction"] == 1.0
    assert report["A"]["coverage"]["fraction"] is None
    assert report["C"]["refusals"] == {"observations": 1, "whole": 1, "assembled": 0,
                                       "fragments": 0, "refused": {}}


def test_two_checkouts_of_one_version_keep_their_own_root_when_cited(tmp_path):
    """Deduplication never merges two checkouts into one proof: the same file read to the same
    bytes in two attested roots is one catalogue entry keeping both refs, and citing either resolves
    to the root that read was proved against -- so a symbolic proof still answers for the tree it
    was read in."""
    from tokeneconomizer.knowledge.digest import Digest, session_unit
    from tokeneconomizer.knowledge.provenance import Scope
    root, other = tmp_path / "repo", tmp_path / "worktree"
    root.mkdir()
    other.mkdir()
    for checkout in (root, other):
        (checkout / "store.py").write_text("class Store:\n    def read(self):\n        return 1\n")
    digest = Digest(variant="B")
    for number, checkout in enumerate((root, other)):
        transcript = claude_session(tmp_path / f"session{number}.jsonl", checkout, ("store.py",))
        digest.absorb(session_unit(transcript, root, f"s{number}", variant="B",
                                   scope=Scope(root, (other,))))
    (entry,) = digest.view()["excerpts"]
    assert entry["refs"] == ["s0/0.0", "s1/0.0"]
    assert entry["symbols"] == ["Store", "Store.read"]
    assert [Path(digest.evidence({"ref": ref, "symbol": "Store.read"}, root)[2])
            for ref in entry["refs"]] == [root.resolve(), other.resolve()]


def test_the_stage_is_authoritative_for_the_representation_it_reads(tmp_path, monkeypatch):
    """A representation named after a stage exists is the one its next fold and its window use: a
    harness that flips the stage cannot fold under one and have `evidence` answer as another."""
    from tokeneconomizer.knowledge.stage import Knowledge
    root = tmp_path / "repo"
    root.mkdir()
    (root / "store.py").write_text("class Store:\n    def read(self):\n        return 1\n")
    transcript = claude_session(tmp_path / "session.jsonl", root, ("store.py",))
    stage = Knowledge("repo")
    stage.workspace = root
    assert stage.digest.variant == "A"
    monkeypatch.setattr(stage, "variant", "B")
    stage.update(transcript, iid="s0")
    assert stage.digest.variant == "B"
    assert stage.digest.evidence({"ref": "s0/0.0"}, root)[3] == "symbol-needed"
