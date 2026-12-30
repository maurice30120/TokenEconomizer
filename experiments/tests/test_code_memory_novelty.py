"""The acceptance criteria of #263, proven against the novelty simulation.

Each test names the criterion it proves. The simulation itself lives in
`experiments/code_memory_novelty.py` and reuses #262's prevalidation module; these tests drive
it on short independent sessions and assert what the ticket asks: cold start identical across
arms, an identical reread relaunching nothing, unique discovery without a recurrence threshold,
a first unsuccessful (empty) proposal closing without retry, a new version presented by all
arms, an unprecedented relation between already-seen symbols re-presented by the novelty arm
only, a new comment treated as a hint, direct context measured separately from full context,
the bounded retry book, the bounded shared history with local validation, and the systematic
arm identical to #262's prevalidated witness.
"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import code_memory_novelty as N
import code_memory_prevalidation as P
from tokeneconomizer.code_memory.digest import Digest
from tokeneconomizer.code_memory.proof import resolve_symbol
from tokeneconomizer.code_memory.stage import CodeMemory

A_PY = "def fa():\n    return 1\n\n\ndef fb():\n    return 2\n"
A_PY_V2 = "def fa():\n    return 99\n\n\ndef fb():\n    return 2\n"
B_PY = "def fc():\n    return 3\n"
C_PY = "def fd():\n    return 4\n"
ONE_PY = "def fa():\n    return 1\n"


def _symbols(view):
    return P.presented_symbol_names(view)


def _read(tmp_path, root, name, reads):
    return P.claude_transcript(tmp_path / name, root, [{"prompt": "work", "reads": reads}])


def _reread_arms(tmp_path, files=None, per_fold=8):
    """The identical-reread scenario: one transcript re-folded every fold, ticks at 2, 5, 8."""
    root = P.write_tree(tmp_path / "tree", files or {"a.py": A_PY, "b.py": B_PY})
    transcript = _read(tmp_path, root, "s.jsonl", sorted(files or {"a.py": A_PY, "b.py": B_PY}))
    return N.run_novelty_scenario(root, [transcript] * per_fold)


# ---- cold start: the three arms are identical on the first tick ---------------------------


def test_cold_start_arms_are_identical(tmp_path):
    """Démarrage à froid: with an empty history every arm presents the same declarations at
    the first tick -- same prompt, same proposals, same admissions. Suppression starts only
    once something has been presented."""
    arms = _reread_arms(tmp_path)
    first = {arm: data["rows"][0] for arm, data in arms.items()}
    assert {arm: row["fold"] for arm, row in first.items()} == \
        {"systematic": 2, "exact": 2, "novelty": 2}
    assert len({row["prompt_chars"] for row in first.values()}) == 1
    assert len({row["presented"] for row in first.values()}) == 1
    assert len({row["admitted"] for row in first.values()}) == 1
    assert all(row["suppressed"] == 0 for row in first.values())
    assert all(row["outcome"] == "ok" for row in first.values())


# ---- an identical reread relaunches nothing ------------------------------------------------


def test_identical_reread_relaunches_nothing(tmp_path):
    """A reread of unchanged code adds no novelty: under `exact` and `novelty` the following
    ticks present nothing, the shared call is declined before any Code Memory prompt is built
    and the native call runs alone. `systematic` re-presents and pays for the repetition. The
    cadence (ticks at folds 2, 5, 8) is preserved in every arm."""
    arms = _reread_arms(tmp_path)
    for arm in ("exact", "novelty"):
        rows = arms[arm]["rows"]
        assert [row["fold"] for row in rows] == [2, 5, 8]
        assert rows[0]["outcome"] == "ok" and rows[0]["presented"] > 0
        for row in rows[1:]:
            assert row["outcome"] == "declined"
            assert row["call"] == "native-solo"       # the native cycle is preserved
            assert row["cm_prompt_built"] is False
            assert row["prompt_chars"] == 0
            assert row["presented"] == 0
            assert row["suppressed"] > 0              # source-déjà-présentée, counted
    systematic = arms["systematic"]["rows"]
    assert [row["fold"] for row in systematic] == [2, 5, 8]
    assert all(row["outcome"] == "ok" for row in systematic)
    assert all(row["presented"] == systematic[0]["presented"] for row in systematic)
    # The repetition is measurable: systematic re-admits at every tick, the other arms once.
    assert arms["systematic"]["stock"] > arms["exact"]["stock"] == arms["novelty"]["stock"]


# ---- unique discovery: no recurrence threshold ---------------------------------------------


def test_unique_discovery_needs_no_recurrence(tmp_path):
    """Découverte unique: a declaration read ONCE is presented at the first tick (no
    recurrence threshold), and a declaration that appears later is presented immediately by
    every arm -- `exact` presents the new `fc` at the second tick though it was never seen."""
    root = P.write_tree(tmp_path / "tree", {"a.py": A_PY, "b.py": B_PY})
    alone = _read(tmp_path, root, "s1.jsonl", ["a.py"])
    together = _read(tmp_path, root, "s2.jsonl", ["a.py", "b.py"])
    arms = N.run_novelty_scenario(root, [alone, alone, together, together, together,
                                         together, together, together])
    # First tick: fa and fb presented though each was read only once so far.
    assert arms["exact"]["rows"][0]["presented"] == 2
    # Second tick: fc appears for the first time and is presented by ALL arms immediately.
    second = {arm: data["rows"][1] for arm, data in arms.items()}
    assert all(row["outcome"] == "ok" for row in second.values())
    assert second["exact"]["presented"] == 1          # fc only -- fa, fb already presented
    assert second["exact"]["admitted"] == 1


# ---- first unsuccessful proposal: usable empty closes the attempt, no retry ----------------


def test_first_unsuccessful_proposal_closes_without_retry(tmp_path):
    """Première proposition infructueuse: a usable response with an empty facts list completes
    the attempt -- no error, no retry scheduled -- and the information counts as presented, so
    `exact` and `novelty` do not bring it back at the following tick. `systematic` re-presents
    (that is its policy), still without any retry event."""
    root = P.write_tree(tmp_path / "tree", {"a.py": ONE_PY})
    transcript = _read(tmp_path, root, "s.jsonl", ["a.py"])

    def always_empty(tick, view, history):
        return ("empty",)

    arms = N.run_novelty_scenario(root, [transcript] * 11, script=always_empty)
    for arm, data in arms.items():
        assert data["retries"] == []                   # no retry, no error, nothing scheduled
        assert all(row["outcome"] in ("empty", "declined") for row in data["rows"])
        assert all("error" not in row for row in data["rows"])
    for arm in ("exact", "novelty"):
        rows = arms[arm]["rows"]
        assert rows[0]["outcome"] == "empty" and rows[0]["presented"] == 1
        assert all(row["outcome"] == "declined" for row in rows[1:])
    assert all(row["outcome"] == "empty" for row in arms["systematic"]["rows"])


# ---- new version: presented by every arm ---------------------------------------------------


def test_new_version_presented_by_all_arms(tmp_path):
    """Nouvelle version: after an edit, the changed declaration carries a new fingerprint and
    is presented by ALL arms at the next tick; the stale proof of the old version is excluded
    by prevalidation everywhere. `exact` presents only the changed declaration; `novelty`
    re-presents the unchanged neighbor once, because the new co-read set is a first joint
    study; `systematic` presents both entries."""
    root = P.write_tree(tmp_path / "tree", {"a.py": A_PY})
    digest = Digest()
    digest.absorb(P.complete_session("v1", root, "a.py"))
    viewed = {}
    for arm in ("systematic", "exact", "novelty"):
        history = N.PresentationHistory("repo/vibe")
        view, _report, record = N.arm_view(digest, root, history, arm)
        assert _symbols(view) == {"fa", "fb"}
        record()
        (Path(root) / "a.py").write_text(A_PY_V2, encoding="utf-8")
        digest.absorb(P.complete_session("v2", root, "a.py"))   # reads the edited bytes
        view, report, _record = N.arm_view(digest, root, history, arm)
        viewed[arm] = (_symbols(view), report)
        (Path(root) / "a.py").write_text(A_PY, encoding="utf-8")
        # rebuild the digest for the next arm on the same timeline
        digest = Digest()
        digest.absorb(P.complete_session("v1", root, "a.py"))
    assert viewed["exact"][0] == {"fa"}                 # only the new version
    assert viewed["novelty"][0] == {"fa", "fb"}         # + the neighbor, once, new context
    assert viewed["systematic"][0] == {"fa", "fb"}
    for arm, (_symbols_view, report) in viewed.items():
        assert report["excluded_symbols"] >= 1          # the stale V1 fa, excluded everywhere


# ---- unprecedented relation between already-seen symbols -----------------------------------


def test_unprecedented_relation_represented_by_novelty_only(tmp_path):
    """Relation inédite entre symboles déjà vus: `a.py` was read alone, then `a.py` and `b.py`
    are read together for the first time. The novelty arm re-presents fa and fb in their new
    joint context (and fc, new); the exact arm -- blind to context -- presents only fc and
    LOSES the useful relation, which the comparison shows honestly rather than hides."""
    root = P.write_tree(tmp_path / "tree", {"a.py": A_PY, "b.py": B_PY})
    alone = _read(tmp_path, root, "s1.jsonl", ["a.py"])
    together = _read(tmp_path, root, "s2.jsonl", ["a.py", "b.py"])
    arms = N.run_novelty_scenario(root, [alone, alone, together, together, together,
                                         together, together, together])
    second = {arm: data["rows"][1] for arm, data in arms.items()}
    assert second["novelty"]["presented"] == 3          # fa, fb (new joint study) + fc
    assert second["novelty"]["admitted"] == 3
    assert second["systematic"]["presented"] == 3
    assert second["exact"]["presented"] == 1            # fc only: the relation is lost
    assert second["exact"]["admitted"] == 1
    assert second["exact"]["suppressed"] > second["novelty"]["suppressed"]
    # The joint study is novel ONCE: at the third tick the association is recorded and the
    # novelty arm declines like the exact arm.
    assert arms["novelty"]["rows"][2]["outcome"] == "declined"
    assert arms["exact"]["rows"][2]["outcome"] == "declined"


# ---- a new comment is a hint, not a proof ---------------------------------------------------


def test_new_comment_represented_by_novelty_only(tmp_path):
    """A new comment tied to the observations is novel context: the novelty arm re-presents the
    declaration it is about and renders the comment; the exact arm suppresses both. The comment
    is a hint only -- it adds no citation, and admission still runs the product's proof
    control. Once recorded, the same comment adds no novelty at the following tick."""
    root = P.write_tree(tmp_path / "tree", {"a.py": ONE_PY})
    digest = Digest()
    digest.absorb(P.complete_session("c1", root, "a.py"))
    comment = "fa is the entry point"
    outcomes = {}
    for arm in ("systematic", "exact", "novelty"):
        history = N.PresentationHistory("repo/vibe")
        _view, _report, record = N.arm_view(digest, root, history, arm)
        record()
        session = P.complete_session("c2", root, "a.py")
        session["units"][0]["comments"] = [
            {"text": comment, "refs": list(session["units"][0]["refs"])}]
        digest.absorb(session)
        view, _report, record = N.arm_view(digest, root, history, arm)
        outcomes[arm] = (_symbols(view), [c["text"] for c in view["comments"]])
        if arm == "novelty":
            # The comment rode the prompt but cites nothing: candidates cite entry refs only.
            prompt = P.render_prompt(view)
            assert comment in prompt
            candidates = P.simulated_candidates(view, 5)
            assert {c["sources"][0]["symbol"] for c in candidates} == _symbols(view)
            record()
            # The same comment again: recorded, so it adds no novelty at the next tick.
            again = P.complete_session("c3", root, "a.py")
            again["units"][0]["comments"] = [
                {"text": comment, "refs": list(again["units"][0]["refs"])}]
            digest.absorb(again)
            view3, _r3, _rec3 = N.arm_view(digest, root, history, arm)
            outcomes["novelty-third-tick"] = _symbols(view3)
        digest = Digest()
        digest.absorb(P.complete_session("c1", root, "a.py"))
    assert outcomes["exact"] == (set(), [])             # blind to the comment
    assert outcomes["systematic"] == ({"fa"}, [comment])
    assert outcomes["novelty"] == ({"fa"}, [comment])
    assert outcomes["novelty-third-tick"] == set()      # recorded comment: no novelty left


# ---- direct context measured separately from full context -----------------------------------


def test_direct_context_vs_full_context(tmp_path):
    """Past association A-B, then a first joint study A-C: the novelty arm keeps A and C (the
    novel pair) and DROPS B -- direct context is measured separately from full context, which
    `systematic` keeps entire. `exact` keeps only the new C. Prompt sizes order accordingly."""
    root = P.write_tree(tmp_path / "tree", {"a.py": ONE_PY, "b.py": B_PY, "c.py": C_PY})
    ab = _read(tmp_path, root, "s1.jsonl", ["a.py", "b.py"])
    ac = _read(tmp_path, root, "s2.jsonl", ["a.py", "c.py"])
    arms = N.run_novelty_scenario(root, [ab, ab, ac, ac, ac, ac, ac, ac])
    second = {arm: data["rows"][1] for arm, data in arms.items()}
    assert second["systematic"]["presented"] == 3       # fa, fb, fc -- full context
    assert second["novelty"]["presented"] == 2          # fa + fc -- the novel pair, B dropped
    assert second["exact"]["presented"] == 1            # fc only
    assert second["systematic"]["prompt_chars"] > second["novelty"]["prompt_chars"] \
        > second["exact"]["prompt_chars"]


# ---- the retry book -------------------------------------------------------------------------


def test_technical_failure_retries_at_most_twice_then_abandons(tmp_path):
    """A technical failure leaves the attempt incomplete and schedules at most TWO new attempts
    at the following ticks for the same information, errors exposed in the rows; the third
    failure abandons the attempt and the information is withheld at the following tick -- in
    every arm, the attempt layer sitting above the presentation policy."""
    root = P.write_tree(tmp_path / "tree", {"a.py": ONE_PY})
    transcript = _read(tmp_path, root, "s.jsonl", ["a.py"])

    def always_fail(tick, view, history):
        return ("fail", "timeout")

    arms = N.run_novelty_scenario(root, [transcript] * 11, script=always_fail)
    for arm, data in arms.items():
        kinds = [(e["tick"], e["kind"]) for e in data["retries"]]
        assert kinds == [(2, "retry-scheduled"), (5, "retry-scheduled"), (8, "abandoned")]
        rows = data["rows"]
        assert [row["outcome"] for row in rows] == \
            ["failure", "failure", "failure", "declined"]
        assert all(row["error"] == "timeout" for row in rows[:3])   # errors exposed
        assert [row["retry"] for row in rows[:3]] == [True, True, False]
        assert all(row["presented"] == 1 for row in rows[:3])       # forced re-presentation
        assert rows[3]["presented"] == 0 and rows[3]["call"] == "native-solo"


def test_retry_then_usable_response_closes_the_attempt(tmp_path):
    """A usable response at the retry tick completes the attempt: the pending retry closes,
    nothing is abandoned, and the information -- now recorded as presented -- is not brought
    back by `exact` and `novelty` at the following tick."""
    root = P.write_tree(tmp_path / "tree", {"a.py": ONE_PY})
    transcript = _read(tmp_path, root, "s.jsonl", ["a.py"])

    def fail_once(tick, view, history):
        if tick == 2:
            return ("fail", "timeout")
        return ("ok", P.simulated_candidates(view, tick))

    arms = N.run_novelty_scenario(root, [transcript] * 11, script=fail_once)
    for arm, data in arms.items():
        kinds = [(e["tick"], e["kind"]) for e in data["retries"]]
        assert kinds == [(2, "retry-scheduled"), (5, "completed")]
    for arm in ("exact", "novelty"):
        rows = arms[arm]["rows"]
        assert [row["outcome"] for row in rows] == ["failure", "ok", "declined", "declined"]
        assert rows[1]["admitted"] == 1


def test_retry_lapses_when_the_information_no_longer_verifies(tmp_path):
    """A pending retry never resurrects a stale proof: when the code is edited after the
    failure, the forced re-presentation finds nothing verifiable, the retry lapses with its
    reason exposed, and the native call runs alone."""
    root = P.write_tree(tmp_path / "tree", {"a.py": ONE_PY})
    transcript = _read(tmp_path, root, "s.jsonl", ["a.py"])

    def edit(_digest):
        (Path(root) / "a.py").write_text("def fa():\n    return 42\n", encoding="utf-8")

    def reset():
        (Path(root) / "a.py").write_text(ONE_PY, encoding="utf-8")

    def always_fail(tick, view, history):
        return ("fail", "timeout")

    steps = [transcript, transcript, edit] + [transcript] * 8
    arms = N.run_novelty_scenario(root, steps, reset=reset, script=always_fail)
    for arm, data in arms.items():
        kinds = [(e["tick"], e["kind"]) for e in data["retries"]]
        assert kinds == [(2, "retry-scheduled"), (5, "retry-lapsed")]
        assert data["retries"][1]["detail"] == "no longer verifiable"
        rows = data["rows"]
        assert rows[1]["outcome"] == "declined" and rows[1]["presented"] == 0
        assert rows[1]["excluded"] > 0                  # the stale proof, excluded


# ---- the bounded history --------------------------------------------------------------------


def test_history_expires_and_bounds_all_categories():
    history = N.PresentationHistory("repo/vibe", max_fingerprints=2, max_age_days=2)
    history.record_declaration("a", "v1")
    history.record_association({"a", "b"})
    history.record_comment("old comment")
    history.record_pair("ref", "a")
    history.advance(2)
    history.record_declaration("a", "v2")
    history.advance(1)
    assert history.seen_under("a", "v2")
    assert not history.seen_under("a", "v1")
    assert not history.seen_association({"a", "b"})
    assert not history.seen_comment("old comment")
    assert not history.seen_pair("ref", "a")
    for i in range(3):
        history.record_declaration("a", str(i))
        history.record_association({"a", str(i)})
        history.record_comment(str(i))
        history.record_pair(str(i), "a")
    assert len(history.declarations["a"]["versions"]) == 2
    assert len(history.associations) == len(history.comments) == len(history.pairs) == 2


def test_history_cap_evicts_the_oldest(tmp_path):
    """The history is bounded: past `max_fingerprints` declaration fingerprints the oldest are
    evicted (the ticket's bound is 10 000, tested here at a small cap for speed)."""
    assert N.MAX_FINGERPRINTS == 10_000
    history = N.PresentationHistory("repo/vibe", max_fingerprints=5)
    for index in range(7):
        history.record_declaration(f"fp{index}")
    assert sorted(history.declarations) == ["fp2", "fp3", "fp4", "fp5", "fp6"]
    assert len(history._order) == 5


def test_history_sliding_window_and_no_permanent_rule(tmp_path):
    """The sliding window (90 days by default) forgets: after the window expires, repetition
    alone no longer suppresses -- the exact arm re-presents the declaration at the next tick.
    No permanent rule follows from repetition alone."""
    assert N.MAX_AGE_DAYS == 90
    history = N.PresentationHistory("repo/vibe", max_age_days=2)
    history.record_declaration("fpA")
    history.advance(3)
    assert history.declarations == {}
    # At arm level: 91 simulated days between ticks and the exact arm presents again.
    root = P.write_tree(tmp_path / "tree", {"a.py": ONE_PY})
    transcript = _read(tmp_path, root, "s.jsonl", ["a.py"])
    arms = N.run_novelty_scenario(root, [transcript] * 8, days={4: 91})
    rows = arms["exact"]["rows"]
    assert [row["outcome"] for row in rows] == ["ok", "ok", "declined"]
    assert rows[1]["presented"] == 1                    # forgotten, so presented again
    assert arms["exact"]["history"]["day"] == 91


def test_history_erase_is_reset_learning(tmp_path):
    """Reset-learning erases the whole history -- nothing is migrated -- and what was presented
    before the erase is presented again after it."""
    root = P.write_tree(tmp_path / "tree", {"a.py": ONE_PY})
    digest = Digest()
    digest.absorb(P.complete_session("e1", root, "a.py"))
    history = N.PresentationHistory("repo/vibe")
    _view, _report, record = N.arm_view(digest, root, history, "exact")
    record()
    assert history.stats()["declarations"] == 1
    history.erase()
    assert history.stats() == {"day": 0, "declarations": 0, "associations": 0,
                               "comments": 0, "pairs": 0}
    view, _report, _record = N.arm_view(digest, root, history, "exact")
    assert _symbols(view) == {"fa"}                     # presented again after the erase


def test_history_shared_across_checkouts_validates_locally(tmp_path):
    """The history is per repository and host, shared across checkouts, but consultation
    validates locally: an identity learned in one checkout suppresses the presentation in
    another checkout only where the proof still verifies there -- same bytes, suppressed;
    different bytes, presented. A proof that does not verify on the consulting root suppresses
    nothing even when its identity is recorded."""
    code = ONE_PY
    root1 = P.write_tree(tmp_path / "r1", {"a.py": code})
    root2 = P.write_tree(tmp_path / "r2", {"a.py": code})                    # same bytes
    root3 = P.write_tree(tmp_path / "r3", {"a.py": "def fa():\n    return 2\n"})  # different
    history = N.PresentationHistory("repo/vibe")
    digest1 = Digest()
    digest1.absorb(P.complete_session("x1", root1, "a.py"))
    _v, _r, record = N.arm_view(digest1, root1, history, "exact")
    record()
    digest2 = Digest()
    digest2.absorb(P.complete_session("x2", root2, "a.py"))
    view2, report2, _rec2 = N.arm_view(digest2, root2, history, "exact")
    assert _symbols(view2) == set() and report2["suppressed_symbols"] == 1   # same code
    digest3 = Digest()
    digest3.absorb(P.complete_session("x3", root3, "a.py"))
    view3, report3, _rec3 = N.arm_view(digest3, root3, history, "exact")
    assert _symbols(view3) == {"fa"} and report3["suppressed_symbols"] == 0  # different code
    # Direct consultation: the recorded identity with a proof that fails locally.
    data1 = (Path(root1) / "a.py").read_bytes()
    proof1, _reason = resolve_symbol(root1, "a.py", data1, "fa")
    fp = N.identity(proof1)
    assert history.presented(fp, root1, proof1) is True
    assert history.presented(fp, root3, proof1) is False


def test_identity_is_the_declaration_not_the_body_text(tmp_path):
    """The fold keys on path + qualified name + body fingerprint: two files declaring the same
    text are two declarations, so the second is a new discovery and not a reread of the first.
    A body-only fingerprint conflated them and suppressed a file the model had never seen."""
    root = P.write_tree(tmp_path / "tree", {"a.py": ONE_PY, "b.py": ONE_PY})
    splits = [P.complete_session("x1", root, "a.py"), P.complete_session("x2", root, "b.py")]
    first = Digest()
    first.absorb(splits[0])
    history = N.PresentationHistory("repo/vibe")
    _v, _r, record = N.arm_view(first, root, history, "novelty")
    record()
    data_a = (Path(root) / "a.py").read_bytes()
    proof_a, _reason = resolve_symbol(root, "a.py", data_a, "fa")
    data_b = (Path(root) / "b.py").read_bytes()
    proof_b, _reason = resolve_symbol(root, "b.py", data_b, "fa")
    assert proof_a["sha256"] == proof_b["sha256"]          # identical text
    assert N._fp(proof_a) == N._fp(proof_b)                # ... and identical body fingerprint
    assert N.identity(proof_a) != N.identity(proof_b)      # ... but two distinct declarations
    # The reread of the learned declaration is suppressed; the same text in the other file is not.
    _v, _r, record = N.arm_view(first, root, history, "novelty")
    assert _symbols(_v) == set()
    second = Digest()
    second.absorb(splits[1])
    view, report, _rec = N.arm_view(second, root, history, "novelty")
    assert _symbols(view) == {"fa"} and report["suppressed_symbols"] == 0
    # The association a work sequence records is a set of identities, so it stays matchable.
    assert N.sequence_fps(splits[1], root)[0] == {N.identity(proof_b)}


# ---- the systematic arm is #262's prevalidated witness --------------------------------------


def test_edited_file_brings_back_its_unchanged_declarations(tmp_path):
    """Useful-context protection: a declaration whose own body is unchanged comes back when its
    file was observed under a catalogue version it was never presented under, while the reread of
    an unchanged file stays suppressed -- the repetition the arm exists to remove."""
    root = P.write_tree(tmp_path / "tree", {"a.py": A_PY})
    history = N.PresentationHistory("repo/vibe")
    first = Digest()
    first.absorb(P.complete_session("v1", root, "a.py"))
    view, _report, record = N.arm_view(first, root, history, "novelty")
    assert _symbols(view) == {"fa", "fb"}
    record()

    reread = Digest()
    reread.absorb(P.complete_session("v2", root, "a.py"))
    view, report, _rec = N.arm_view(reread, root, history, "novelty")
    assert _symbols(view) == set() and report["suppressed_symbols"] == 2

    (Path(root) / "a.py").write_text(A_PY_V2, encoding="utf-8")   # only fa's body changes
    edited = Digest()
    edited.absorb(P.complete_session("v3", root, "a.py"))
    view, report, _rec = N.arm_view(edited, root, history, "novelty")
    assert _symbols(view) == {"fa", "fb"} and report["suppressed_symbols"] == 0


def test_catalogue_is_scoped_to_what_the_view_shows(tmp_path):
    """The catalogue keeps only the claims whose admitted proofs are exactly what the view shows.

    The product's `proposer_catalogue` is a listing: a claim learned from `a.py` keeps naming its
    symbols while the prompt shows only `b.py`, even when both files hold the same bytes and every
    proof still verifies. Scoped to the view, that claim is dropped -- which is what stops the
    catalogue from reintroducing a symbol the selection suppressed."""
    root = P.write_tree(tmp_path / "tree", {"a.py": A_PY, "b.py": A_PY})   # identical bodies
    stage = CodeMemory("repo")
    stage.workspace = str(root)
    history = N.PresentationHistory("repo/vibe")

    from_a = Digest()
    from_a.absorb(P.complete_session("s1", root, "a.py"))
    stage.digest = from_a
    view_a, _report, _record = N.arm_view(from_a, root, history, "systematic")
    outcomes = [stage._admit(spec) for spec in
                P.simulated_candidates(view_a, 1, digest=from_a, root=root)]
    assert all(admitted for admitted, _reason in outcomes)
    assert len(stage.facts) == 2
    assert len(stage.proposer_catalogue()) == 2        # the product lists both claims

    # The view shows a.py: both claims are exactly what is shown, so both stay.
    assert len(N.catalogue_for_view(stage, from_a, root, view_a)) == 2

    # The view shows only b.py, same bytes: every proof still verifies, so the product still
    # lists both claims -- but neither identity is shown, so the scoped catalogue keeps none.
    from_b = Digest()
    from_b.absorb(P.complete_session("s2", root, "b.py"))
    view_b, _report, _record = N.arm_view(from_b, root, history, "systematic")
    assert P.presented_symbol_names(view_b) == {"fa", "fb"}
    assert len(stage.proposer_catalogue()) == 2
    assert N.catalogue_for_view(stage, from_b, root, view_b) == []

    # Nothing shown at all: no claim survives either.
    empty = {"excerpts": [], "sessions": [], "comments": [], "counts": {}}
    assert N.catalogue_for_view(stage, from_b, root, empty) == []


def test_systematic_arm_is_the_prevalidated_witness(tmp_path):
    """The comparison is against the prevalidated witness of #262: with an empty history the
    systematic arm's view is EXACTLY `prevalidated_view`'s -- same entries, same symbols, same
    comments, no suppression -- so prompt and admission differences measured between arms are
    attributable to the presentation policy alone."""
    root = P.write_tree(tmp_path / "tree", {"a.py": A_PY, "b.py": B_PY})
    digest = Digest()
    digest.absorb(P.complete_session("w1", root, "a.py"))
    digest.absorb(P.complete_session("w2", root, "b.py"))
    history = N.PresentationHistory("repo/vibe")
    view, report, _record = N.arm_view(digest, root, history, "systematic")
    witness, witness_report = P.prevalidated_view(digest, root)
    assert view == witness
    assert report["suppressed_symbols"] == witness_report["suppressed_symbols"] == 0
    assert report["excluded_symbols"] == witness_report["excluded_symbols"]


# ---- a distinct mechanism on the same proofs ------------------------------------------------


def _mechanism_script(tick, view, history):
    """A proposer that answers a DIFFERENT mechanism (description) on the same proofs at every
    tick -- the case the product's own duplicate control keeps distinct (`exact_duplicate`
    refuses only the same description AND an equivalent proof set)."""
    candidates = []
    for entry in view["excerpts"]:
        for region in P.entry_regions(entry):
            for symbol in region.get("symbols") or ():
                ref = P.ref_for_symbol(view, entry, region, symbol)
                if ref is None:
                    continue
                claim = f"mechanism number {tick} about {symbol}"
                candidate_id = f"m{tick}-{symbol}"
                if candidate_id in {candidate["id"] for candidate in candidates}:
                    candidate_id = f"{candidate_id}-{len(candidates)}"
                candidates.append({"id": candidate_id, "claim": claim, "injection": claim,
                                   "sources": [{"ref": ref, "symbol": symbol}],
                                   "detector": {"kind": "proof"}})
    return ("ok", candidates)


def test_distinct_mechanism_on_the_same_proofs(tmp_path):
    """Mécanisme distinct sur les mêmes preuves: the product admits two distinct mechanisms
    standing on the same proofs (its duplicate control refuses only the same description AND
    the same proof set). The measurement shows what each presentation policy does to that case:
    `systematic` re-presents the declaration and the second mechanism is proposed and ADMITTED
    (not refused as a duplicate); `exact` and `novelty` do not re-present it on an identical
    reread, so the distinct mechanism is never proposed -- a useful source lost, shown honestly.
    Under the novelty arm a novel context (a new comment) re-opens the presentation and the
    distinct mechanism rides it -- no permanent rule from repetition alone."""
    root = P.write_tree(tmp_path / "tree", {"a.py": ONE_PY})
    transcript = _read(tmp_path, root, "s.jsonl", ["a.py"])
    arms = N.run_novelty_scenario(root, [transcript] * 8, script=_mechanism_script)
    systematic = arms["systematic"]["rows"]
    assert [row["outcome"] for row in systematic] == ["ok", "ok", "ok"]
    assert systematic[1]["admitted"] == 1
    assert systematic[1]["refused"] == {}                # admitted, NOT a duplicate
    assert arms["systematic"]["stock"] == 3              # three distinct mechanisms admitted
    for arm in ("exact", "novelty"):
        rows = arms[arm]["rows"]
        assert [row["outcome"] for row in rows] == ["ok", "declined", "declined"]
        assert arms[arm]["stock"] == 1                   # the second mechanism never proposed
    # The same script under a novel context: a new comment re-presents fa and the distinct
    # mechanism rides it -- proposed and admitted by the novelty arm, still lost by exact.
    first = P.complete_session("k1", root, "a.py")
    commented = P.complete_session("k2", root, "a.py")
    commented["units"][0]["comments"] = [
        {"text": "fa is the entry point", "refs": list(commented["units"][0]["refs"])}]
    steps = [first, first, commented, commented, commented, commented, commented, commented]
    arms = N.run_novelty_scenario(root, steps, script=_mechanism_script)
    assert arms["novelty"]["rows"][1]["outcome"] == "ok"
    assert arms["novelty"]["rows"][1]["admitted"] == 1
    assert arms["novelty"]["rows"][1]["refused"] == {}
    assert arms["exact"]["rows"][1]["outcome"] == "declined"


# ---- per-cycle counting: presented / refused / admitted stay distinct -----------------------


def test_repetitions_counted_per_cycle_by_kind(tmp_path):
    """Per cycle the simulation counts repeated references, proofs and combinations by kind --
    source-déjà-présentée (suppressed at the presentation layer), proposition-refusée (refused
    at admission) and relation-admise (admitted) -- and the history's counters (declarations,
    associations, pairs) expose the combinations. The three kinds stay distinct: in the
    new-version scenario the systematic arm has all three non-zero at the same tick."""
    root = P.write_tree(tmp_path / "tree", {"a.py": A_PY})
    first = _read(tmp_path, root, "s1.jsonl", ["a.py"])
    (Path(root) / "a.py").write_text(A_PY_V2, encoding="utf-8")
    second = _read(tmp_path, root, "s2.jsonl", ["a.py"])
    (Path(root) / "a.py").write_text(A_PY, encoding="utf-8")

    def edit(_digest):
        (Path(root) / "a.py").write_text(A_PY_V2, encoding="utf-8")

    def reset():
        (Path(root) / "a.py").write_text(A_PY, encoding="utf-8")

    arms = N.run_novelty_scenario(root, [first, first, edit, second, second, second,
                                         second, second], reset=reset)
    row = arms["systematic"]["rows"][1]
    assert row["fold"] == 5
    assert row["suppressed"] == 0                       # systematic suppresses nothing
    assert row["excluded"] >= 1                         # the stale proof, excluded
    assert row["refused"].get("duplicate", 0) >= 1      # proposition-refusée, counted apart
    assert row["admitted"] >= 1                         # relation-admise
    exact_row = arms["exact"]["rows"][1]
    assert exact_row["suppressed"] > 0                  # source-déjà-présentée, counted apart
    assert exact_row["refused"] == {}
    # The history's combination counters: pairs (ref, symbol) grow under systematic repetition
    # and stay at the first tick's under exact suppression.
    assert arms["systematic"]["history"]["pairs"] > arms["exact"]["history"]["pairs"]
    assert arms["exact"]["history"]["declarations"] >= 1
