"""The acceptance criteria of #262, proven against the prevalidation simulation.

Each test names the criterion it proves. The simulation itself lives in
`experiments/code_memory_prevalidation.py`; these tests drive it on short independent
sessions and assert what the ticket asks: the stale declaration excluded over two cycles
even under the ceiling, the valid neighbor kept, the proof cases of ADR 0004/#247 covered,
the final control intact, the native call alone when nothing is provable, the cadence
preserved, and the control's cost measured.
"""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import code_memory_prevalidation as P
from tokeneconomizer.code_memory.digest import BUDGET, Digest, unit_chars
from tokeneconomizer.code_memory.stage import CodeMemory
from tokeneconomizer.code_memory import proof as proof_module

ALPHA_V3 = "def alpha():\n    return 1\n\n\ndef beta():\n    return alpha() + 1\n"
ALPHA_V4 = P.ALPHA_V1 + "\n\ndef beta():\n    return 0\n"
GAMMA = "def gamma():\n    return 42\n"


def _stage(digest, root, repo="t-repo"):
    stage = CodeMemory(repo)
    stage.workspace = str(root)
    stage.digest = digest
    return stage


def _digest_with(root, tmp, files, reads):
    """A digest holding one claude session that completely read `reads` of `files`."""
    P.write_tree(root, files)
    transcript = P.claude_transcript(tmp / "s1.jsonl", root,
                                     [{"prompt": "work", "reads": reads}])
    digest = Digest()
    P.fold_session(transcript, root, "s1", digest)
    return digest


# ---- criterion 1: stale declaration excluded over two cycles, even under the ceiling ------

def test_edit_excluded_over_two_cycles_under_ceiling(tmp_path):
    """After a modification between read and proposal, the stale declaration and its refs are
    excluded at BOTH post-edit ticks, though the session sits far under the 16 000-character
    ceiling -- retention is not the cause. The witness arm keeps proposing on the stale
    declaration and admission refuses it `stale-proof` at both ticks."""
    arms = P.scenario_edit_two_cycles(tmp_path)
    witness, prevalidated = arms["witness"]["rows"], arms["prevalidated"]["rows"]
    assert [row["fold"] for row in witness] == [2, 5, 8]      # cadence three, preserved
    assert [row["fold"] for row in prevalidated] == [2, 5, 8]
    # Before the edit (fold 2) the arms are identical: nothing is stale yet.
    assert witness[0]["prompt_chars"] == prevalidated[0]["prompt_chars"]
    assert witness[0]["proposed"] == prevalidated[0]["proposed"] == 2
    assert witness[0]["admitted"] == prevalidated[0]["admitted"] == 2
    # After the edit (folds 5 and 8): the witness pays for the stale declaration twice...
    for row in witness[1:]:
        assert row["refused"] == {"stale-proof": 1}
        assert row["proposed"] == 2
    # ...while prevalidation excludes it at both ticks and never proposes it.
    for w_row, p_row in zip(witness[1:], prevalidated[1:]):
        assert p_row["refused"] == {}
        assert p_row["proposed"] == 1                     # only the valid neighbor beta
        assert p_row["report"]["excluded_symbols"] == 1
        assert p_row["report"]["units"][0]["excluded"] == {"alpha": "stale"}
        assert p_row["prompt_chars"] < w_row["prompt_chars"]
    # The valid neighbor is admitted in BOTH arms at every tick.
    assert [row["admitted"] for row in witness] == [2, 1, 1]
    assert [row["admitted"] for row in prevalidated] == [2, 1, 1]
    assert arms["witness"]["stock"] == arms["prevalidated"]["stock"]


def test_exclusion_is_not_retention(tmp_path):
    """The excluded declaration was retained and shown by the product: the session is under
    the ceiling, so the witness rendering carries it and only prevalidation removes it."""
    root = P.write_tree(tmp_path / "tree", {"alpha.py": P.ALPHA_V1})
    digest = _digest_with(root, tmp_path, {"alpha.py": P.ALPHA_V1}, ["alpha.py"])
    (unit,) = digest.sessions[0]["units"]
    assert unit_chars(unit) < BUDGET
    (Path(root) / "alpha.py").write_text(P.ALPHA_V2, encoding="utf-8")
    witness_view = digest.view()
    assert witness_view["excerpts"]                   # the product still shows it
    assert "alpha" in witness_view["excerpts"][0]["symbols"]
    view, report = P.prevalidated_view(digest, root)
    assert report["dropped_units"] == 0               # the neighbor keeps the unit alive
    assert view["excerpts"][0]["symbols"] == ["beta"]
    assert "def alpha" not in view["excerpts"][0]["text"]


# ---- criterion 1 arbitrage: the valid neighbor and still-supported associations -----------

def test_valid_neighbor_and_associations_kept(tmp_path):
    """The valid neighbor from the same file stays shown and citable, and an association
    across two files whose proofs both still verify is admitted through the product's own
    admission, in the prevalidated arm as in the witness."""
    root = P.write_tree(tmp_path / "tree", {"alpha.py": P.ALPHA_V1, "gamma.py": GAMMA})
    digest = _digest_with(root, tmp_path, {"alpha.py": P.ALPHA_V1, "gamma.py": GAMMA},
                          ["alpha.py", "gamma.py"])
    (Path(root) / "alpha.py").write_text(P.ALPHA_V2, encoding="utf-8")   # alpha only
    view, report = P.prevalidated_view(digest, root)
    by_path = {entry["path"]: entry for entry in view["excerpts"]}
    assert by_path["alpha.py"]["symbols"] == ["beta"]     # the neighbor stays citable
    assert by_path["gamma.py"]["symbols"] == ["gamma"]
    refs = {entry["path"]: entry["refs"][0] for entry in view["excerpts"]}
    stage = _stage(digest, root)
    association = {"id": "assoc", "claim": "mechanism linking beta and gamma",
                   "sources": [{"ref": refs["alpha.py"], "symbol": "beta"},
                               {"ref": refs["gamma.py"], "symbol": "gamma"}],
                   "detector": {"kind": "proof"}}
    admitted, reason = stage._admit(association)
    assert admitted, reason                                # the association still holds


# ---- criterion 2: the proof cases of ADR 0004/#247 on attested roots ----------------------

def test_restoration_restores_freshness_without_new_read(tmp_path):
    """Restoring the declaration's exact bytes makes its retained proof valid again, with no
    new read: the prevalidated view excludes it after the edit and shows it again after the
    restoration, on the same digest."""
    root = P.write_tree(tmp_path / "tree", {"alpha.py": P.ALPHA_V1})
    digest = _digest_with(root, tmp_path, {"alpha.py": P.ALPHA_V1}, ["alpha.py"])
    target = Path(root) / "alpha.py"
    target.write_text(P.ALPHA_V2, encoding="utf-8")
    _view, report = P.prevalidated_view(digest, root)
    assert report["units"][0]["excluded"] == {"alpha": "stale"}
    target.write_text(P.ALPHA_V1, encoding="utf-8")       # exact restoration
    view, report = P.prevalidated_view(digest, root)
    assert report["excluded_symbols"] == 0
    assert view["excerpts"][0]["symbols"] == ["alpha", "beta"]
    assert len(digest.sessions) == 1                      # no new read was folded


def test_partial_read_window_dropped_when_its_declaration_is_stale(tmp_path):
    """A partial read crossing only the edited declaration loses its last valid proof: the
    prevalidated view drops the unit with its refs, while the witness still shows it and
    admission refuses the citation `stale-proof`."""
    root = P.write_tree(tmp_path / "tree", {"alpha.py": P.ALPHA_V1})
    session = P.partial_session("s1", root, "alpha.py", offset=5, lines=2)   # beta's lines
    digest = Digest()
    digest.absorb(session)
    (Path(root) / "alpha.py").write_text(ALPHA_V3, encoding="utf-8")       # beta edited
    view, report = P.prevalidated_view(digest, root)
    assert view["excerpts"] == []                       # nothing citable remains
    assert report["dropped_units"] == 1
    assert report["excluded_refs"] == 1
    assert report["units"][0]["excluded"] == {"beta": "stale"}
    # The witness arm still renders it, and the product's admission refuses the citation.
    stage = _stage(digest, root)
    admitted, reason = stage._admit({"id": "c", "claim": "mechanism naming beta",
                                     "sources": [{"ref": "s1/0.0", "symbol": "beta"}],
                                     "detector": {"kind": "proof"}})
    assert not admitted and reason == "stale-proof"


def test_partial_read_keeps_its_valid_neighbor(tmp_path):
    """A partial window crossing two declarations keeps the one that still verifies: the
    prevalidated entry lists only the valid symbol."""
    root = P.write_tree(tmp_path / "tree", {"alpha.py": P.ALPHA_V1})
    session = P.partial_session("s1", root, "alpha.py", offset=1, lines=5)   # crosses both
    digest = Digest()
    digest.absorb(session)
    (Path(root) / "alpha.py").write_text(P.ALPHA_V2, encoding="utf-8")       # alpha edited
    view, report = P.prevalidated_view(digest, root)
    assert report["dropped_units"] == 0
    assert view["excerpts"][0]["symbols"] == ["beta"]
    assert report["units"][0]["excluded"] == {"alpha": "stale"}


def test_deletion_is_excluded_as_unreadable(tmp_path):
    """A file deleted after its read proves nothing anymore: prevalidation excludes the
    declaration with the reason `unreadable`, and the witness admission refuses `stale-proof`."""
    root = P.write_tree(tmp_path / "tree", {"alpha.py": P.ALPHA_V1})
    digest = _digest_with(root, tmp_path, {"alpha.py": P.ALPHA_V1}, ["alpha.py"])
    (Path(root) / "alpha.py").unlink()
    view, report = P.prevalidated_view(digest, root)
    assert view["excerpts"] == []
    assert report["units"][0]["excluded"] == {"alpha": "unreadable", "beta": "unreadable"}
    stage = _stage(digest, root)
    admitted, reason = stage._admit({"id": "c", "claim": "mechanism naming alpha",
                                     "sources": [{"ref": "s1/0.0", "symbol": "alpha"}],
                                     "detector": {"kind": "proof"}})
    assert not admitted and reason == "stale-proof"


def test_ambiguity_is_excluded_by_name(tmp_path):
    """A name a second declaration answers to after the read proves nothing: prevalidation
    excludes it as `symbol-ambiguous`, and the witness admission refuses `stale-proof`."""
    root = P.write_tree(tmp_path / "tree", {"alpha.py": P.ALPHA_V1})
    digest = _digest_with(root, tmp_path, {"alpha.py": P.ALPHA_V1}, ["alpha.py"])
    (Path(root) / "alpha.py").write_text(ALPHA_V4, encoding="utf-8")   # a second beta
    view, report = P.prevalidated_view(digest, root)
    assert view["excerpts"][0]["symbols"] == ["alpha"]
    assert report["units"][0]["excluded"] == {"beta": "symbol-ambiguous"}
    stage = _stage(digest, root)
    admitted, reason = stage._admit({"id": "c", "claim": "mechanism naming beta",
                                     "sources": [{"ref": "s1/0.0", "symbol": "beta"}],
                                     "detector": {"kind": "proof"}})
    assert not admitted and reason == "stale-proof"


def test_temporary_error_is_visible_and_recovers(tmp_path):
    """A root temporarily gone makes every proof fail as `unreadable` -- the error is named,
    no fallback invents a proof -- and the same digest verifies again once the root returns."""
    root = P.write_tree(tmp_path / "tree", {"alpha.py": P.ALPHA_V1})
    digest = _digest_with(root, tmp_path, {"alpha.py": P.ALPHA_V1}, ["alpha.py"])
    away = Path(str(root) + "-away")
    Path(root).rename(away)
    try:
        _view, report = P.prevalidated_view(digest, root)
        assert report["units"][0]["excluded"] == {"alpha": "unreadable", "beta": "unreadable"}
    finally:
        away.rename(root)
    view, report = P.prevalidated_view(digest, root)
    assert report["excluded_symbols"] == 0
    assert view["excerpts"][0]["symbols"] == ["alpha", "beta"]


def test_grammar_or_runtime_change_invalidates_proofs(tmp_path, monkeypatch):
    """An analyzer upgrade between read and proposal invalidates capture-stored proofs (the
    contract carries the grammar and runtime versions): prevalidation excludes them as
    `analyzer-changed`, and restoring the versions makes the same digest valid again.

    The case is proven on a partial-read unit because that is where a symbol proof is STORED
    at read time: a complete-read unit keeps only its file proof and derives symbol proofs at
    evidence time under the current analyzer, so an upgrade is invisible there by construction
    -- it bites stored proofs (captures, admitted entries) at verification, which is what this
    test pins."""
    root = P.write_tree(tmp_path / "tree", {"alpha.py": P.ALPHA_V1})
    session = P.partial_session("s1", root, "alpha.py", offset=5, lines=2)   # beta's lines
    digest = Digest()
    digest.absorb(session)
    proof_module._versions()                                  # populate the cache
    monkeypatch.setitem(proof_module._VERSIONS, "grammar", "9.9.9")
    monkeypatch.setitem(proof_module._VERSIONS, "runtime", "9.9.9")
    _view, report = P.prevalidated_view(digest, root)
    assert report["units"][0]["excluded"] == {"beta": "analyzer-changed"}
    # The witness admission refuses the same citation all the same.
    stage = _stage(digest, root)
    admitted, reason = stage._admit({"id": "c", "claim": "mechanism naming beta",
                                     "sources": [{"ref": "s1/0.0", "symbol": "beta"}],
                                     "detector": {"kind": "proof"}})
    assert not admitted and reason == "stale-proof"
    monkeypatch.undo()
    _view, report = P.prevalidated_view(digest, root)
    assert report["excluded_symbols"] == 0


# ---- criterion 4: the final control stays intact ------------------------------------------

def test_modification_during_the_call_is_still_refused(tmp_path):
    """Prevalidation does not replace the final control: a declaration valid at rendering time
    but edited before admission is refused `stale-proof` in BOTH arms -- the contract is
    checked again after the call, exactly as the product does."""
    root = P.write_tree(tmp_path / "tree", {"alpha.py": P.ALPHA_V1})
    transcript = P.claude_transcript(tmp_path / "s1.jsonl", root,
                                     [{"prompt": "work", "reads": ["alpha.py"]}])

    def edit_during_call(_view, _prompt):
        (Path(root) / "alpha.py").write_text(P.ALPHA_V2, encoding="utf-8")

    def reset():
        (Path(root) / "alpha.py").write_text(P.ALPHA_V1, encoding="utf-8")

    quiet = P.claude_transcript(tmp_path / "s2.jsonl", root, [{"prompt": "later"}])
    arms = P.run_scenario(root, [transcript, quiet], reset=reset, between=edit_during_call)
    for name in ("witness", "prevalidated"):
        (row,) = arms[name]["rows"]
        assert row["refused"].get("stale-proof") == 1, (name, row["refused"])
        assert row["admitted"] == 1                  # beta, untouched, still admitted


def test_two_incompatible_origins_are_refused_by_the_final_control(tmp_path):
    """Two checkouts holding different bytes for one relative path: prevalidation verifies each
    observation against its OWN origin and keeps both, but a candidate citing both is refused
    because no single cited root validates the whole contract -- in both arms."""
    root1 = P.write_tree(tmp_path / "r1", {"alpha.py": P.ALPHA_V1})
    root2 = P.write_tree(tmp_path / "r2", {"alpha.py": P.ALPHA_V2})
    digest = Digest()
    digest.absorb(P.complete_session("sA", root1, "alpha.py", origin=root1))
    digest.absorb(P.complete_session("sB", root2, "alpha.py", origin=root2))
    view, report = P.prevalidated_view(digest, root1)
    assert report["excluded_symbols"] == 0              # each verifies against its own root
    assert len(view["excerpts"]) == 2                   # two versions, one path
    refs = {id(e): e["refs"][0] for e in view["excerpts"]}
    both = [e["refs"][0] for e in view["excerpts"]]
    for prevalidate in (False, True):
        stage = _stage(digest, root1)
        admitted, reason = stage._admit({
            "id": f"cross-{prevalidate}", "claim": "mechanism across two checkouts",
            "sources": [{"ref": both[0], "symbol": "alpha"},
                        {"ref": both[1], "symbol": "alpha"}],
            "detector": {"kind": "proof"}})
        assert not admitted and reason == "stale-proof"


# ---- criterion 3: no usable proof -> the native call alone, quotas independent -------------

def test_all_stale_means_the_native_call_alone(tmp_path):
    """When every declaration is stale at a due tick, the prevalidated arm builds no Code
    Memory prompt at all: the shared call is declined and the native call due at this tick runs
    alone -- a avoided Code Memory participation, not an avoided call. The witness arm still
    sends the stale context on the shared call. The candidate cap stays the product's own."""
    both_changed = "def alpha():\n    return 9\n\n\ndef beta():\n    return alpha() + 1\n"
    root = P.write_tree(tmp_path / "tree", {"alpha.py": P.ALPHA_V1})
    transcript = P.claude_transcript(tmp_path / "s1.jsonl", root,
                                     [{"prompt": "work", "reads": ["alpha.py"]}])

    def edit_all(_digest):
        (Path(root) / "alpha.py").write_text(both_changed, encoding="utf-8")

    def reset():
        (Path(root) / "alpha.py").write_text(P.ALPHA_V1, encoding="utf-8")

    quiet = P.claude_transcript(tmp_path / "s2.jsonl", root, [{"prompt": "later"}])
    steps = [transcript, quiet, edit_all, quiet, quiet]
    arms = P.run_scenario(root, steps, reset=reset)
    w_gate = [g for g in arms["witness"]["gate"] if g["tick"] == "due"][-1]
    p_gate = [g for g in arms["prevalidated"]["gate"] if g["tick"] == "due"][-1]
    assert w_gate["call"] == "shared" and w_gate["cm_participation"] is True
    assert p_gate["call"] == "native-solo" and p_gate["cm_participation"] is False
    w_row = arms["witness"]["rows"][-1]
    p_row = arms["prevalidated"]["rows"][-1]
    assert w_row["cm_prompt_built"] is True and w_row["refused"].get("stale-proof")
    assert p_row["cm_prompt_built"] is False and p_row["prompt"] is None
    assert p_row["proposed"] == 0                          # no Code Memory candidate at all
    # The native call is still due at this tick: the participation was avoided, not the call.
    assert p_gate["tick"] == "due"


def test_candidate_cap_is_the_products_own(tmp_path):
    """The simulated proposer respects the product's independent per-kind cap (MAX_CANDS)."""
    from tokeneconomizer.microskills.distiller import MAX_CANDS
    root = P.write_tree(tmp_path / "tree", {"many.py": "".join(
        f"def f{i}():\n    return {i}\n\n\n" for i in range(8))})
    digest = _digest_with(root, tmp_path, {"many.py": (Path(root) / "many.py").read_text()},
                          ["many.py"])
    view = digest.view()
    assert len(view["excerpts"][0]["symbols"]) == 8
    assert len(P.simulated_candidates(view, tick=1)) == MAX_CANDS


# ---- arbitrage 3: cadence preserved, control cost measured ---------------------------------

def test_cadence_and_control_cost(tmp_path):
    """Ticks fall exactly every three folds (the product cadence), and the prevalidation
    control reports its own CPU time and peak memory at every tick it runs."""
    arms = P.scenario_edit_two_cycles(tmp_path)
    for name, arm in arms.items():
        due = [g["fold"] for g in arm["gate"] if g["tick"] == "due"]
        assert due == [2, 5, 8], (name, due)
    for row in arms["prevalidated"]["rows"]:
        assert row["report"]["cpu_seconds"] > 0
        assert row["report"]["peak_memory_bytes"] > 0
    for row in arms["witness"]["rows"]:
        assert row["report"] is None


def test_catalogue_refs_keep_the_products_session_order(tmp_path):
    """Refs tied on read rank stay grouped by session, as `digest._refs` renders them.

    A set followed by a rank-only sort loses that session grouping and can make the cold
    witness and prevalidated prompts differ only by ref order.
    """
    root = P.write_tree(tmp_path / "tree", {
        "a.py": "def fa():\n    return 1\n",
        "b.py": "def fb():\n    return 2\n",
    })
    digest = Digest()
    for index in range(1, 5):
        transcript = P.claude_transcript(tmp_path / f"s{index}.jsonl", root,
                                         [{"prompt": "work", "reads": ["a.py", "b.py"]}])
        P.fold_session(transcript, root, f"s{index}", digest)
    view, report = P.prevalidated_view(digest, root)
    assert report["excluded_symbols"] == 0
    assert view["excerpts"] == digest.view()["excerpts"]
    assert P.render_prompt(view, "repo") == P.render_prompt(digest.view(), "repo")
    for entry in view["excerpts"]:
        rank = 0 if entry["path"] == "a.py" else 1
        assert entry["refs"] == [f"s{index}/0.{rank}" for index in range(1, 5)]


def test_disjoint_partial_reads_match_product_fragments(tmp_path):
    """Disjoint windows stay distinct, with all their symbols, text and observed lines."""
    root = P.write_tree(tmp_path / "tree", {"alpha.py": P.ALPHA_V1})
    digest = Digest()
    digest.absorb(P.partial_session("alpha", root, "alpha.py", offset=1, lines=2))
    digest.absorb(P.partial_session("beta", root, "alpha.py", offset=5, lines=2))
    expected = digest.view()
    assert len(expected["excerpts"][0]["fragments"]) == 2

    view, report = P.prevalidated_view(digest, root)

    assert report["excluded_symbols"] == 0
    assert view["excerpts"] == expected["excerpts"]
    assert P.render_prompt(view, "repo") == P.render_prompt(expected, "repo")


def test_complete_read_subsumes_an_earlier_partial_read(tmp_path):
    """A complete read wins over an earlier partial one, as in the product catalogue."""
    root = P.write_tree(tmp_path / "tree", {"alpha.py": P.ALPHA_V1})
    partial = P.partial_session("a-partial", root, "alpha.py", offset=5, lines=2)
    transcript = P.claude_transcript(
        tmp_path / "complete.jsonl", root,
        [{"prompt": "work", "reads": ["alpha.py"]}],
    )
    complete = P.session_unit(transcript, root, "z-complete", host="claude")
    digest = Digest([partial, complete])
    assert [session["session"] for session in digest.sessions] == ["a-partial", "z-complete"]
    expected = digest.view()
    assert expected["excerpts"][0]["symbols"] == ["alpha", "beta"]
    assert "fragments" not in expected["excerpts"][0]

    view, report = P.prevalidated_view(digest, root)

    assert report["excluded_symbols"] == 0
    assert view["excerpts"] == expected["excerpts"]
    assert P.render_prompt(view, "repo") == P.render_prompt(expected, "repo")
