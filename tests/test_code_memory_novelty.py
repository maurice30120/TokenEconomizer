"""The novelty presentation policy of spec #274: the bounded history, the retry book, the
keep rule, and the fold integration behind the `code_memory_novelty` flag.

The spec asks for a flag-gated novelty selection in the Code Memory fold: an unchanged
declaration already presented is not shown to the proposer again unless novel context (a new
version, a first joint study, a new comment) justifies it; the current behavior stays available
by disabling the flag; the history is bounded, persistent, shared across checkouts with local
proof validation, and erased by reset-learning; a technical failure schedules at most two
retries and is never recorded as a presentation seen.

These tests observe the highest relevant seam: the history and retry book directly (bounds,
expiry, persistence, cross-checkout validation), the digest view under a keep filter (what the
proposer is shown), and the stage's proposal prompt in both flag modes.
"""
import json
from pathlib import Path

import pytest

from tokeneconomizer.code_memory.digest import Digest
from tokeneconomizer.code_memory.novelty import (MAX_AGE_DAYS, MAX_FINGERPRINTS, MAX_RETRIES,
                                                 NoveltySelection, PresentationHistory,
                                                 RetryBook, identity, info_fp, unit_proofs,
                                                 unit_version)
from tokeneconomizer.code_memory.proof import resolve_symbol, verify_proof
from tokeneconomizer.code_memory.stage import CodeMemory
from tokeneconomizer.plugin.config import load_config

SOURCE = "def observed(): return 1\n"
SOURCE_V2 = "def observed(): return 2\n"
OTHER = "def other(): return 3\n"


def _write(root, name, content):
    path = Path(root) / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def _proof(root, name, content, symbol):
    proof, reason = resolve_symbol(str(root), name, content.encode("utf-8"), symbol)
    assert proof is not None, reason
    return proof


def _complete_unit(root, name, content, iid="s0", refs=("s0/0.0",), comments=None):
    """One citable digest unit for a complete read of `name` at `root`, as `session_unit`
    builds it: the observed content, its file proof and its refs."""
    import hashlib
    data = content.encode("utf-8")
    unit = {"path": name, "refs": list(refs),
            "content": content,
            "proof": {"path": name, "sha256": hashlib.sha256(data).hexdigest()}}
    if comments:
        unit["comments"] = comments
    return unit


def _digest_with(root, units_per_session):
    """A Digest whose sessions hold the given units: `units_per_session` is a list of unit
    lists, one per session."""
    digest = Digest()
    for index, units in enumerate(units_per_session):
        digest.absorb({"id": f"s{index}/0", "session": f"s{index}", "emitted": float(index),
                       "sequences": [{"index": 0, "message": "work"}],
                       "units": units})
    return digest


# ---- the flag ------------------------------------------------------------------------------


def test_the_flag_defaults_on_for_the_trials(tmp_path):
    """Spec #274: novelty is active by default for the trials."""
    assert load_config(str(tmp_path), env={}).code_memory_novelty == "on"


def test_the_flag_turns_off_and_restores_the_current_behavior(tmp_path):
    cfg = load_config(str(tmp_path), env={"TE_CODE_MEMORY_NOVELTY": "off"})
    assert cfg.code_memory_novelty == "off"


def test_an_invalid_flag_value_is_ignored_with_a_warning(tmp_path):
    """Per the product's config conventions: a typo must not break the hooks."""
    cfg = load_config(str(tmp_path), env={"TE_CODE_MEMORY_NOVELTY": "sometimes"})
    assert cfg.code_memory_novelty == "on"      # the default stands
    assert any("code_memory_novelty" in w for w in cfg.warnings)


# ---- declaration identity -------------------------------------------------------------------


def test_identity_distinguishes_same_body_in_different_files(tmp_path):
    """User story 7: two declarations of the same name or body in different files are two
    identities -- a body hash alone would conflate them."""
    _write(tmp_path, "a.py", SOURCE)
    _write(tmp_path, "b.py", SOURCE)
    pa = _proof(tmp_path, "a.py", SOURCE, "observed")
    pb = _proof(tmp_path, "b.py", SOURCE, "observed")
    assert pa["sha256"] == pb["sha256"]          # same body fingerprint
    assert identity(pa) != identity(pb)          # but different declarations


def test_identity_changes_with_the_declarations_tokens(tmp_path):
    """User story 8: a changed version is a new identity."""
    _write(tmp_path, "a.py", SOURCE)
    p1 = _proof(tmp_path, "a.py", SOURCE, "observed")
    p2 = _proof(tmp_path, "a.py", SOURCE_V2, "observed")
    assert identity(p1) != identity(p2)


# ---- the presentation history ----------------------------------------------------------------


def test_history_round_trips_through_its_state():
    history = PresentationHistory("repo/vibe")
    history.record_declaration("fp1", version="abc123")
    history.record_association(["fp1", "fp2"])
    history.record_comment("a comment")
    restored = PresentationHistory.restore("repo/vibe", history.state())
    assert restored.stats() == history.stats()
    assert restored.seen_under("fp1", "abc123")
    assert restored.seen_association(["fp1", "fp2"])
    assert restored.seen_comment("a comment")


def test_an_absent_or_invalid_history_restores_empty_and_suppresses_nothing():
    """Spec #274: an absent, old or invalid state preserves the product's functioning -- it
    suppresses nothing it should not."""
    for state in (None, "not-a-dict", {"declarations": "not-a-dict"},
                  {"declarations": {"fp": "not-an-entry"}}):
        history = PresentationHistory.restore("repo/vibe", state)
        assert history.stats()["declarations"] == 0
        assert not history.presented("fp", "/nonexistent", {})


def test_history_is_bounded_by_the_fingerprint_cap():
    history = PresentationHistory("repo/vibe", max_fingerprints=5)
    for index in range(7):
        history.record_declaration(f"fp{index}")
    assert len(history.declarations) == 5
    assert "fp0" not in history.declarations       # oldest evicted first
    assert "fp6" in history.declarations


def test_restore_enforces_the_fingerprint_cap_immediately():
    day = PresentationHistory("repo/vibe").day
    state = {"day": day, "declarations": {
        f"fp{index}": {"first": day, "last": day, "count": 1} for index in range(7)}}
    restored = PresentationHistory.restore("repo/vibe", state, max_fingerprints=5)
    assert len(restored.declarations) == 5
    assert "fp0" not in restored.declarations
    assert "fp6" in restored.declarations


def test_history_expires_by_the_sliding_window():
    history = PresentationHistory("repo/vibe", max_age_days=2)
    history.record_declaration("fpA")
    history.advance(3)
    assert "fpA" not in history.declarations


def test_history_erase_is_the_reset_learning_erasure():
    history = PresentationHistory("repo/vibe")
    history.record_declaration("fp1")
    history.record_comment("text")
    history.erase()
    assert history.stats()["declarations"] == 0
    assert history.stats()["comments"] == 0


def test_consultation_validates_locally_across_checkouts(tmp_path):
    """User story 18: a history learned in one checkout suppresses nothing where the code
    differs -- the consultation validates the proof on the consulting root."""
    root1 = _write(tmp_path / "r1", "a.py", SOURCE).parent
    root2 = _write(tmp_path / "r2", "a.py", SOURCE).parent
    root3 = _write(tmp_path / "r3", "a.py", SOURCE_V2).parent
    proof = _proof(root1, "a.py", SOURCE, "observed")
    fp = identity(proof)
    shared = PresentationHistory("repo/vibe")
    shared.record_declaration(fp)
    assert shared.presented(fp, str(root1), proof)      # same code: presented here
    assert shared.presented(fp, str(root2), proof)      # identical bytes: presented there too
    assert not shared.presented(fp, str(root3), proof)  # different code: NOT masked


def test_selection_revalidates_shared_history_in_each_checkout(tmp_path):
    root1 = _write(tmp_path / "r1", "a.py", SOURCE).parent
    root2 = _write(tmp_path / "r2", "a.py", SOURCE).parent
    unit1 = _complete_unit(root1, "a.py", SOURCE, iid="s0", refs=("s0/0.0",))
    unit1["origin"] = str(root1)
    digest1 = _digest_with(root1, [[unit1]])
    shared = PresentationHistory("repo/claude")
    selection = NoveltySelection(digest1, str(root1), shared, RetryBook())
    selection.record(digest1.view(keep=selection.keep))

    restored = PresentationHistory.restore("repo/claude", shared.state())
    unit2 = _complete_unit(root2, "a.py", SOURCE, iid="s1", refs=("s1/0.0",))
    unit2["origin"] = str(root2)
    digest2 = _digest_with(root2, [[unit2]])
    assert NoveltySelection(digest2, str(root2), restored, RetryBook()).keep(
        unit2, "observed") is False

    (root2 / "a.py").write_text(SOURCE_V2, encoding="utf-8")
    assert NoveltySelection(digest2, str(root2), restored, RetryBook()).keep(
        unit2, "observed") is True


def test_selection_validates_the_consulting_checkout_not_only_the_observation_origin(tmp_path):
    origin = _write(tmp_path / "origin", "a.py", SOURCE).parent
    consulting = _write(tmp_path / "consulting", "a.py", SOURCE_V2).parent
    same = _write(tmp_path / "same", "a.py", SOURCE).parent
    unit = _complete_unit(origin, "a.py", SOURCE, iid="s0", refs=("s0/0.0",))
    unit["origin"] = str(origin)
    digest = _digest_with(origin, [[unit]])
    shared = PresentationHistory("repo/claude")
    book = RetryBook()
    selection = NoveltySelection(digest, str(origin), shared, book)
    selection.record(digest.view(keep=selection.keep))

    assert NoveltySelection(digest, str(consulting), shared, book).keep(
        unit, "observed") is True
    assert NoveltySelection(digest, str(same), shared, book).keep(
        unit, "observed") is False


def test_the_history_holds_no_code_text():
    """Spec #274: the history data includes no source code and no secrets -- identities only."""
    history = PresentationHistory("repo/vibe")
    history.record_declaration("fp1", version="abc")
    history.record_comment("fa is the entry point")
    blob = json.dumps(history.state())
    assert "def observed" not in blob
    assert "return 1" not in blob


# ---- the retry book --------------------------------------------------------------------------


def test_a_usable_response_closes_a_pending_retry():
    book = RetryBook()
    triples = {("a.py", "v1", "observed")}
    assert book.on_failure(1, "info1", triples, "timeout") is True
    assert book.force_triples() == triples
    book.on_usable(2, triples, empty=False)
    assert book.force_triples() == set()
    assert any(e["kind"] == "completed" for e in book.events)


def test_an_empty_but_usable_response_completes_the_attempt():
    """User story 21: an empty but exploitable response is a completed attempt, not a
    failure -- it closes the retry without scheduling another."""
    book = RetryBook()
    triples = {("a.py", "v1", "observed")}
    book.on_failure(1, "info1", triples, "timeout")
    book.on_usable(2, triples, empty=True)
    assert book.force_triples() == set()
    assert any(e["kind"] == "closed-empty" for e in book.events)


def test_retries_are_bounded_and_abandonment_is_visible():
    """User story 23: at most MAX_RETRIES new attempts, then the attempt is abandoned and its
    information suppressed going forward."""
    book = RetryBook()
    triples = {("a.py", "v1", "observed")}
    assert book.on_failure(1, "info1", triples, "timeout") is True    # retry 1
    assert book.on_failure(2, "info1", triples, "timeout") is True    # retry 2
    assert book.on_failure(3, "info1", triples, "timeout") is False   # abandoned
    assert book.force_triples() == set()
    assert book.suppress_triples() == triples
    assert any(e["kind"] == "abandoned" for e in book.events)


def test_a_retry_whose_information_no_longer_verifies_lapses():
    book = RetryBook()
    book.on_failure(1, "info1", {("a.py", "v1", "observed")}, "timeout")
    book.lapse_missing(2, presented=set())     # nothing presented: the information is gone
    assert book.force_triples() == set()
    assert any(e["kind"] == "retry-lapsed" for e in book.events)


def test_the_retry_book_round_trips_through_its_state():
    book = RetryBook()
    book.on_failure(1, "info1", {("a.py", "v1", "observed")}, "timeout")
    restored = RetryBook.restore(book.state())
    assert restored.force_triples() == {("a.py", "v1", "observed")}
    assert len(restored.events) == 1


def test_an_invalid_retry_state_restores_empty():
    book = RetryBook.restore({"pending": "not-a-dict"})
    assert book.force_triples() == set()
    assert book.suppress_triples() == set()


# ---- the keep rule ---------------------------------------------------------------------------


def test_cold_start_presents_everything(tmp_path):
    """User story 5: the first cycle presents the available information."""
    _write(tmp_path, "a.py", SOURCE)
    unit = _complete_unit(tmp_path, "a.py", SOURCE)
    digest = _digest_with(tmp_path, [[unit]])
    history = PresentationHistory("repo/vibe")
    selection = NoveltySelection(digest, str(tmp_path), history, RetryBook())
    assert selection.keep(unit, "observed") is True


def test_an_identical_reread_is_suppressed(tmp_path):
    """User story 1: unchanged declarations are not presented again."""
    _write(tmp_path, "a.py", SOURCE)
    unit = _complete_unit(tmp_path, "a.py", SOURCE)
    digest = _digest_with(tmp_path, [[unit]])
    history = PresentationHistory("repo/vibe")
    book = RetryBook()
    # Tick 1: present and record (a usable response saw it).
    selection = NoveltySelection(digest, str(tmp_path), history, book)
    view = digest.view(keep=selection.keep)
    assert selection.keep(unit, "observed") is True
    selection.record(view)
    # Tick 2: the identical reread adds no novelty.
    selection2 = NoveltySelection(digest, str(tmp_path), history, book)
    assert selection2.keep(unit, "observed") is False
    assert not selection2.has_sources()


def test_a_bounded_daily_reexam_allows_late_distinct_mechanisms(tmp_path):
    """User story 12: suppression is not permanent; one review opportunity per day is bounded."""
    _write(tmp_path, "a.py", SOURCE)
    unit = _complete_unit(tmp_path, "a.py", SOURCE)
    digest = _digest_with(tmp_path, [[unit]])
    history = PresentationHistory("repo/vibe")
    book = RetryBook()
    selection = NoveltySelection(digest, str(tmp_path), history, book)
    selection.record(digest.view(keep=selection.keep))
    assert NoveltySelection(digest, str(tmp_path), history, book).keep(unit, "observed") is False

    history.advance(1)
    review = NoveltySelection(digest, str(tmp_path), history, book)
    assert review.keep(unit, "observed") is True
    review.record(digest.view(keep=review.keep))
    assert NoveltySelection(digest, str(tmp_path), history, book).keep(unit, "observed") is False


def test_a_new_declaration_is_presented_immediately(tmp_path):
    """User story 6: a never-seen symbol is presented at once."""
    _write(tmp_path, "a.py", SOURCE)
    unit_a = _complete_unit(tmp_path, "a.py", SOURCE, iid="s0", refs=("s0/0.0",))
    digest = _digest_with(tmp_path, [[unit_a]])
    history = PresentationHistory("repo/vibe")
    book = RetryBook()
    selection = NoveltySelection(digest, str(tmp_path), history, book)
    selection.record(digest.view(keep=selection.keep))
    # A new session reads a NEW file c.py, in its own work sequence: its declaration was never
    # presented. (Read BESIDE a.py in one sequence, the first joint study would be a novelty
    # signal of its own -- user story 10 -- and both would be presented.)
    _write(tmp_path, "c.py", OTHER)
    unit_c = _complete_unit(tmp_path, "c.py", OTHER, iid="s1", refs=("s1/0.0",))
    digest2 = _digest_with(tmp_path, [[unit_c]])
    selection2 = NoveltySelection(digest2, str(tmp_path), history, book)
    assert selection2.keep(unit_c, "other") is True


def test_a_new_version_is_presented(tmp_path):
    """User story 8: a declaration whose version changed is shown again."""
    _write(tmp_path, "a.py", SOURCE)
    unit = _complete_unit(tmp_path, "a.py", SOURCE)
    digest = _digest_with(tmp_path, [[unit]])
    history = PresentationHistory("repo/vibe")
    book = RetryBook()
    selection = NoveltySelection(digest, str(tmp_path), history, book)
    selection.record(digest.view(keep=selection.keep))
    # The file changes; the new observed content has a new fingerprint.
    _write(tmp_path, "a.py", SOURCE_V2)
    unit_v2 = _complete_unit(tmp_path, "a.py", SOURCE_V2, iid="s1", refs=("s1/0.0",))
    digest2 = _digest_with(tmp_path, [[unit_v2]])
    selection2 = NoveltySelection(digest2, str(tmp_path), history, book)
    assert selection2.keep(unit_v2, "observed") is True


def test_the_first_joint_study_represents_then_records_the_association(tmp_path):
    """User story 10: individually seen declarations return for their first co-read set."""
    _write(tmp_path, "a.py", SOURCE)
    _write(tmp_path, "b.py", OTHER)
    history = PresentationHistory("repo/vibe")
    book = RetryBook()
    unit_a = _complete_unit(tmp_path, "a.py", SOURCE, iid="s0", refs=("s0/0.0",))
    digest_a = _digest_with(tmp_path, [[unit_a]])
    selection = NoveltySelection(digest_a, str(tmp_path), history, book)
    selection.record(digest_a.view(keep=selection.keep))
    unit_b = _complete_unit(tmp_path, "b.py", OTHER, iid="s1", refs=("s1/0.0",))
    digest_b = _digest_with(tmp_path, [[unit_b]])
    selection = NoveltySelection(digest_b, str(tmp_path), history, book)
    selection.record(digest_b.view(keep=selection.keep))

    joint_a = _complete_unit(tmp_path, "a.py", SOURCE, iid="s2", refs=("s2/0.0",))
    joint_b = _complete_unit(tmp_path, "b.py", OTHER, iid="s2", refs=("s2/0.1",))
    joint = _digest_with(tmp_path, [[joint_a, joint_b]])
    first = NoveltySelection(joint, str(tmp_path), history, book)
    assert first.keep(joint_a, "observed") is True
    assert first.keep(joint_b, "other") is True
    first.record(joint.view(keep=first.keep))
    later = NoveltySelection(joint, str(tmp_path), history, book)
    assert later.keep(joint_a, "observed") is False
    assert later.keep(joint_b, "other") is False


def test_an_unchanged_declaration_returns_under_a_new_file_version(tmp_path):
    """User story 9: file context changes even when the declaration's own tokens do not."""
    path = _write(tmp_path, "a.py", SOURCE)
    history = PresentationHistory("repo/vibe")
    book = RetryBook()
    original = _complete_unit(tmp_path, "a.py", SOURCE, iid="s0", refs=("s0/0.0",))
    digest = _digest_with(tmp_path, [[original]])
    selection = NoveltySelection(digest, str(tmp_path), history, book)
    selection.record(digest.view(keep=selection.keep))
    original_fp = identity(unit_proofs(original, str(tmp_path))["observed"])

    updated_text = "# new surrounding context\n" + SOURCE
    path.write_text(updated_text, encoding="utf-8")
    updated = _complete_unit(tmp_path, "a.py", updated_text, iid="s1", refs=("s1/0.0",))
    assert identity(unit_proofs(updated, str(tmp_path))["observed"]) == original_fp
    assert unit_version(updated) != unit_version(original)
    changed = _digest_with(tmp_path, [[updated]])
    selection = NoveltySelection(changed, str(tmp_path), history, book)
    assert selection.keep(updated, "observed") is True
    selection.record(changed.view(keep=selection.keep))
    assert NoveltySelection(changed, str(tmp_path), history, book).keep(
        updated, "observed") is False


def test_a_new_comment_makes_the_context_useful_again(tmp_path):
    """User story 11: a relevant comment can make a context new again -- without being a
    proof."""
    _write(tmp_path, "a.py", SOURCE)
    unit = _complete_unit(tmp_path, "a.py", SOURCE)
    digest = _digest_with(tmp_path, [[unit]])
    history = PresentationHistory("repo/vibe")
    book = RetryBook()
    selection = NoveltySelection(digest, str(tmp_path), history, book)
    selection.record(digest.view(keep=selection.keep))
    # The same code, re-read with a new comment tied to the observation.
    commented = _complete_unit(tmp_path, "a.py", SOURCE, iid="s1", refs=("s1/0.0",),
                               comments=[{"text": "observed is the entry point",
                                          "refs": ["s1/0.0"], "position": 1}])
    digest2 = _digest_with(tmp_path, [[commented]])
    selection2 = NoveltySelection(digest2, str(tmp_path), history, book)
    assert selection2.keep(commented, "observed") is True


def test_a_pending_retry_forces_representation(tmp_path):
    """Spec #274: a pending retry forces the re-presentation of its information, bypassing the
    novelty suppression -- that is what a retry is."""
    _write(tmp_path, "a.py", SOURCE)
    unit = _complete_unit(tmp_path, "a.py", SOURCE)
    digest = _digest_with(tmp_path, [[unit]])
    history = PresentationHistory("repo/vibe")
    book = RetryBook()
    selection = NoveltySelection(digest, str(tmp_path), history, book)
    view = digest.view(keep=selection.keep)
    selection.record(view)
    # The call failed technically: a retry is scheduled for what was presented.
    presented = selection.presented_triples(view)
    book.on_failure(1, info_fp(presented), presented, "timeout")
    # The next tick: the identical reread would be suppressed, but the retry forces it.
    selection2 = NoveltySelection(digest, str(tmp_path), history, book)
    assert selection2.keep(unit, "observed") is True


def test_an_abandoned_attempt_suppresses_going_forward(tmp_path):
    _write(tmp_path, "a.py", SOURCE)
    unit = _complete_unit(tmp_path, "a.py", SOURCE)
    digest = _digest_with(tmp_path, [[unit]])
    history = PresentationHistory("repo/vibe")
    book = RetryBook()
    selection = NoveltySelection(digest, str(tmp_path), history, book)
    view = digest.view(keep=selection.keep)
    presented = selection.presented_triples(view)
    for tick in (1, 2, 3):
        book.on_failure(tick, info_fp(presented), presented, "timeout")
    # Abandoned: the information is suppressed even though it was never recorded as seen, and a
    # bounded daily review never overrides that suppression.
    history.advance(1)
    selection2 = NoveltySelection(digest, str(tmp_path), history, book)
    assert selection2.keep(unit, "observed") is False


# ---- the filtered digest view -----------------------------------------------------------------


def test_the_unfiltered_view_is_byte_identical(tmp_path):
    """The keep=None path changes nothing: the product's existing rendering is preserved."""
    _write(tmp_path, "a.py", SOURCE)
    unit = _complete_unit(tmp_path, "a.py", SOURCE)
    digest = _digest_with(tmp_path, [[unit]])
    assert digest.view() == digest.view(keep=None)


def test_the_filtered_view_drops_suppressed_symbols(tmp_path):
    """User story 15: a masked symbol is not reintroduced through the catalogue."""
    content = SOURCE + "\n\n" + OTHER
    _write(tmp_path, "a.py", content)
    unit = _complete_unit(tmp_path, "a.py", content)
    digest = _digest_with(tmp_path, [[unit]])
    view = digest.view(keep=lambda u, s: s == "observed")
    entry = view["excerpts"][0]
    assert entry["symbols"] == ["observed"]
    assert "other" not in entry["text"]
    assert "def observed" in entry["text"]


def test_the_filtered_view_drops_a_fully_suppressed_unit(tmp_path):
    _write(tmp_path, "a.py", SOURCE)
    unit = _complete_unit(tmp_path, "a.py", SOURCE)
    digest = _digest_with(tmp_path, [[unit]])
    view = digest.view(keep=lambda u, s: False)
    assert view["excerpts"] == []
    assert view["counts"]["reads"] == 0


def test_nested_declarations_do_not_reintroduce_a_masked_symbol(tmp_path):
    """User story 15: a masked method is not reintroduced through the class that contains
    it."""
    content = ("class Store:\n"
               "    def read(self):\n"
               "        return 1\n"
               "\n"
               "    def write(self):\n"
               "        return 2\n")
    _write(tmp_path, "a.py", content)
    unit = _complete_unit(tmp_path, "a.py", content)
    digest = _digest_with(tmp_path, [[unit]])
    # Keep the class and `write`, mask `read`: the class's rendered text must not carry
    # `read`'s body.
    view = digest.view(keep=lambda u, s: s != "Store.read")
    entry = view["excerpts"][0]
    assert "Store.read" not in entry["symbols"]
    assert "Store.write" in entry["symbols"]
    assert "def read" not in entry["text"]
    assert "def write" in entry["text"]


# ---- the stage integration ---------------------------------------------------------------------


def _stage(tmp_path, novelty="on"):
    stage = CodeMemory("repo")
    stage.workspace = str(tmp_path)
    stage.host = "claude"
    stage.novelty = novelty
    stage.history.key = stage._novelty_key()
    return stage


def test_the_stage_prompt_is_unfiltered_when_novelty_is_off(tmp_path):
    """User story 4: disabling the flag restores the current behavior immediately."""
    _write(tmp_path, "a.py", SOURCE)
    unit = _complete_unit(tmp_path, "a.py", SOURCE)
    stage = _stage(tmp_path, novelty="off")
    stage.digest = _digest_with(tmp_path, [[unit]])
    prompt_off = stage._proposal_prompt()
    # Record a presentation directly in the history, then rebuild: off still shows everything.
    stage.history.record_declaration("anything")
    assert stage._proposal_prompt() == prompt_off


def test_the_stage_prompt_is_filtered_when_novelty_is_on(tmp_path):
    """User stories 1 and 5: on, an identical reread is withheld; cold start presents."""
    _write(tmp_path, "a.py", SOURCE)
    unit = _complete_unit(tmp_path, "a.py", SOURCE)
    stage = _stage(tmp_path, novelty="on")
    stage.digest = _digest_with(tmp_path, [[unit]])
    # Cold start: everything is presented.
    prompt_cold = stage._proposal_prompt()
    assert "observed" in prompt_cold
    # Simulate a usable response: record what the view presented.
    stage._propose_succeeded()
    # The identical reread: the declaration was presented, so it is withheld.
    prompt_reread = stage._proposal_prompt()
    assert "def observed" not in prompt_reread


def test_the_novelty_state_survives_a_save_and_reload(tmp_path):
    """User story 19: the history survives cycles and restarts."""
    _write(tmp_path, "a.py", SOURCE)
    unit = _complete_unit(tmp_path, "a.py", SOURCE)
    stage = _stage(tmp_path, novelty="on")
    stage.digest = _digest_with(tmp_path, [[unit]])
    stage._proposal_prompt()
    stage._propose_succeeded()
    stage.save(str(tmp_path))
    # Reload: the history comes back, and the identical reread is still suppressed.
    restored = CodeMemory.load("repo", str(tmp_path))
    restored.workspace = str(tmp_path)
    restored.host = "claude"
    restored.novelty = "on"
    restored.history.key = restored._novelty_key()
    restored.digest = _digest_with(tmp_path, [[unit]])
    assert restored.history.stats()["declarations"] >= 1
    prompt = restored._proposal_prompt()
    assert "def observed" not in prompt


def test_the_flag_flips_through_save_and_reload_without_losing_rollback(tmp_path):
    _write(tmp_path, "a.py", SOURCE)
    unit = _complete_unit(tmp_path, "a.py", SOURCE)
    stage = _stage(tmp_path, novelty="on")
    stage.digest = _digest_with(tmp_path, [[unit]])
    stage._proposal_prompt()
    stage._propose_succeeded()
    stage.save(str(tmp_path))

    restored = CodeMemory.load("repo", str(tmp_path))
    restored.workspace = str(tmp_path)
    restored.host = "claude"
    restored.novelty = "off"
    assert "def observed" in restored._proposal_prompt()
    restored.novelty = "on"
    restored.history.key = restored._novelty_key()
    assert "def observed" not in restored._proposal_prompt()


def test_the_novelty_state_is_absent_when_never_used(tmp_path):
    """An install that never ran a novelty tick writes exactly the state it wrote before."""
    stage = _stage(tmp_path, novelty="off")
    extra = stage._state_extra()
    assert "novelty" not in extra
    assert set(extra.keys()) == {"digest"}


def test_has_proposal_sources_declines_an_identical_reread(tmp_path):
    """Spec #274: when the filtered view has no exploitable source, the shared call is
    declined and the native cycle runs alone."""
    _write(tmp_path, "a.py", SOURCE)
    unit = _complete_unit(tmp_path, "a.py", SOURCE)
    stage = _stage(tmp_path, novelty="on")
    stage.digest = _digest_with(tmp_path, [[unit]])
    assert stage.has_proposal_sources() is True       # cold start
    stage._proposal_prompt()
    stage._propose_succeeded()
    assert stage.has_proposal_sources() is False      # identical reread: nothing new


def test_has_proposal_sources_off_mode_is_the_product_default(tmp_path):
    _write(tmp_path, "a.py", SOURCE)
    unit = _complete_unit(tmp_path, "a.py", SOURCE)
    stage = _stage(tmp_path, novelty="off")
    stage.digest = _digest_with(tmp_path, [[unit]])
    assert stage.has_proposal_sources() is True


def test_a_technical_failure_schedules_a_retry_and_records_nothing(tmp_path):
    """User stories 21-23: a transport failure is not a presentation seen -- it schedules a
    bounded retry, and the history learns nothing the proposer never saw."""
    _write(tmp_path, "a.py", SOURCE)
    unit = _complete_unit(tmp_path, "a.py", SOURCE)
    stage = _stage(tmp_path, novelty="on")
    stage.digest = _digest_with(tmp_path, [[unit]])
    stage._proposal_prompt()
    assert stage.history.stats()["declarations"] == 0     # nothing recorded yet
    stage._propose_failed(RuntimeError("timeout"))
    assert stage.history.stats()["declarations"] == 0     # still nothing: never seen
    assert len(stage.retries.pending) == 1                 # a retry is scheduled
    assert any(e["kind"] == "retry-scheduled" for e in stage.retries.events)
    # The next tick: the retry forces the re-presentation.
    stage._proposal_prompt()
    assert stage._selection is not None
    assert stage._selection.keep(unit, "observed") is True


def _solo_reply_stage(tmp_path, raw):
    _write(tmp_path, "a.py", SOURCE)
    unit = _complete_unit(tmp_path, "a.py", SOURCE)
    stage = _stage(tmp_path, novelty="on")
    stage.digest = _digest_with(tmp_path, [[unit]])
    stage.window = [{"iid": "s0", "edited_files": []}]
    stage.runner = lambda _prompt, _model="agent": (raw, 1.0)
    stage.now = 1
    stage.last_propose = -1
    stage._maybe_propose()
    return stage


@pytest.mark.parametrize("raw", [
    "not json",
    '{"extractors":[]}',
    '{"extractors":null,"facts":[]}',
])
def test_malformed_solo_reply_schedules_a_persisted_retry(tmp_path, raw):
    stage = _solo_reply_stage(tmp_path, raw)

    assert stage.history.stats()["declarations"] == 0
    assert len(stage.retries.pending) == 1
    assert "unusable" in stage.last_propose_failure
    stage.save(str(tmp_path))
    restored = CodeMemory.load("repo", str(tmp_path))
    assert len(restored.retries.pending) == 1
    assert "unusable" in restored.last_propose_failure
    assert restored.history.stats()["declarations"] == 0


@pytest.mark.parametrize("raw", ['{"extractors":[],"facts":[]}', '{"facts":[]}'])
def test_valid_empty_solo_reply_is_usable(tmp_path, raw):
    stage = _solo_reply_stage(tmp_path, raw)

    assert stage.history.stats()["declarations"] == 1
    assert stage.retries.pending == {}
    assert stage.last_propose_failure == ""


def test_retry_then_success_records_and_closes(tmp_path):
    """A failure followed by a usable response: the retry closes and the presentation is
    recorded exactly once."""
    _write(tmp_path, "a.py", SOURCE)
    unit = _complete_unit(tmp_path, "a.py", SOURCE)
    stage = _stage(tmp_path, novelty="on")
    stage.digest = _digest_with(tmp_path, [[unit]])
    stage._proposal_prompt()
    stage._propose_failed(RuntimeError("timeout"))
    assert len(stage.retries.pending) == 1
    # Next tick: the retry forces the view, the response is usable.
    stage._proposal_prompt()
    stage._propose_succeeded()
    assert len(stage.retries.pending) == 0                 # closed
    assert stage.history.stats()["declarations"] == 1      # recorded once
    assert any(e["kind"] == "completed" for e in stage.retries.events)


def test_the_scoped_catalogue_masks_entries_the_view_no_longer_shows(tmp_path):
    """User story 16: the catalogue matches the presented view -- a suppressed symbol does not
    come back as a catalogue claim the proposer could cite around the filter."""
    from tokeneconomizer.code_memory.distiller import CodeMemoryFact

    _write(tmp_path, "a.py", SOURCE)
    unit = _complete_unit(tmp_path, "a.py", SOURCE)
    stage = _stage(tmp_path, novelty="on")
    stage.digest = _digest_with(tmp_path, [[unit]])
    # Admit an entry on the observed declaration.
    proofs = unit_proofs(unit, str(tmp_path))
    proof = proofs["observed"]
    stage.facts["k1"] = CodeMemoryFact(
        {"id": "k1", "claim": "observed returns 1", "injection": "observed returns 1",
         "detector": {"kind": "proof"}, "proof": [proof]})
    # Cold start: the view shows `observed`, so the catalogue lists the entry.
    view = stage.digest.view(keep=lambda u, s: True)
    catalogue = stage._scoped_catalogue(view)
    assert [e["id"] for e in catalogue] == ["k1"]
    # Filtered view: `observed` is suppressed, so the entry is masked from the catalogue.
    view_filtered = stage.digest.view(keep=lambda u, s: False)
    catalogue_filtered = stage._scoped_catalogue(view_filtered)
    assert catalogue_filtered == []
    # The stock keeps the entry: masking is not erasure.
    assert "k1" in stage.facts
