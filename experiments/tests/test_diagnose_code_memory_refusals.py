"""Focused tests for the refused-candidate diagnosis's measurement seams (#107 follow-up).

The diagnosis answers one question about a Code Memory run that kept no proposer journal: were the
cards admission refused true in the tree the task ended in? Three of its answers can be wrong in a
way that still reads plausible:

  * a refusal count read off the `cumulative` running total instead of the per-task delta reports
    a cell that refused one candidate as having refused thirteen;
  * a cost priced on the output rate over `effective_tokens` -- which are already input-equivalent
    -- overstates the replay fourfold;
  * a final-tree verdict that only asks "does it hold now" calls a card with no proofs at all
    true, and one that answers a bare boolean cannot say which file moved.

These tests drive those three pure seams on synthetic material: no paid call, no corpus.
"""

import json
import os
import sys

_TESTS = os.path.dirname(os.path.abspath(__file__))
_SCRIPTS = os.path.join(os.path.dirname(_TESTS), "scripts")
if _SCRIPTS not in sys.path:
    sys.path.insert(0, _SCRIPTS)

import diagnose_code_memory_refusals as diagnosis
from tokeneconomizer.code_memory.proof import symbol_proof


def _stream(*entries):
    return "\n".join(json.dumps(entry) for entry in entries) + "\n"


def _cell(task, per_task=None, cumulative=None):
    ledger = {}
    if per_task is not None:
        ledger["per_task"] = {"refusals": per_task}
    if cumulative is not None:
        ledger["cumulative"] = {"refusals": cumulative}
    return {"instance": task, "code_memory": {"ledger": ledger}}


def _file(root, rel, content):
    path = os.path.join(root, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(content)
    return path


# ---- the refusals a run recorded ------------------------------------------------------------

def test_refusal_counts_read_the_per_task_delta_not_the_cumulative_running_total(tmp_path):
    stream = tmp_path / "stream.jsonl"
    stream.write_text(_stream(
        _cell("task-4", {"stale-proof": 1, "not-in-final-root": 2},
              {"stale-proof": 1, "not-in-final-root": 2}),
        _cell("task-9", {"stale-proof": 4},
              {"stale-proof": 5, "not-in-final-root": 2}),
    ), encoding="utf-8")
    assert diagnosis.refusal_counts(str(stream)) == {
        "task-4": {"stale-proof": 1, "not-in-final-root": 2},
        "task-9": {"stale-proof": 4},
    }


def test_refusal_counts_ignore_a_cell_that_proposed_nothing(tmp_path):
    stream = tmp_path / "stream.jsonl"
    stream.write_text(_stream(
        _cell("task-1", {}, {}),
        _cell("task-4", {"stale-proof": 1}, {"stale-proof": 1}),
    ), encoding="utf-8")
    assert diagnosis.refusal_counts(str(stream)) == {"task-4": {"stale-proof": 1}}


def test_refusal_total_sums_every_reason_of_every_tick():
    assert diagnosis.refusal_total({"task-4": {"stale-proof": 1, "not-in-final-root": 2},
                                    "task-9": {"stale-proof": 4}}) == 7


# ---- what the replay costs ------------------------------------------------------------------

def test_cost_prices_effective_tokens_on_the_input_rate_only():
    # `effective_tokens` is already weighted to fresh-input equivalents, so the output premium
    # is inside the number: pricing it again would charge the replay four times its cost.
    assert diagnosis.cost_usd(205797.28, "deepseek-v4-1-flash-1017") == (
        205797.28 * 0.30 / 1e6)


def test_cost_refuses_a_model_it_has_no_published_rate_for():
    try:
        diagnosis.cost_usd(1000, "no-such-model")
    except KeyError as exc:
        assert "no-such-model" in str(exc)
    else:
        raise AssertionError("an unpriced model must not be priced by guesswork")


# ---- was the refused card true in the final tree ---------------------------------------------

def test_final_tree_verdict_names_the_path_that_moved_past_the_card(tmp_path):
    root = tmp_path / "final"
    _file(str(root), "index.js", "function handler() { return 2; }\n")
    # a stored contract proof is a six-field symbol proof, built over the bytes the read
    # returned -- here the declaration as it was before the final tree moved past it
    stale = symbol_proof(str(root), "index.js", b"function handler() { return 1; }\n", "handler")
    _file(str(root), "route.js", "function route() { return 1; }\n")
    fresh = symbol_proof(str(root), "route.js", b"function route() { return 1; }\n", "route")
    assert stale is not None and fresh is not None  # the grammar must be available
    verdict = diagnosis.final_tree_verdict([stale, fresh], str(root))
    assert verdict == {"holds": False, "checked": 2, "broken": ["index.js"],
                       "present": ["index.js", "route.js"],
                       "symbols_resolved": ["index.js", "route.js"]}


def test_final_tree_verdict_reports_a_cited_file_the_final_tree_no_longer_has(tmp_path):
    root = tmp_path / "final"
    os.makedirs(str(root))
    gone = symbol_proof(str(root), "libs/gone.js", b"function gone() { return 1; }\n", "gone")
    assert gone is not None
    assert diagnosis.final_tree_verdict([gone], str(root)) == {
        "holds": False, "checked": 1, "broken": ["libs/gone.js"],
        "present": [], "symbols_resolved": []}


def test_final_tree_verdict_does_not_call_a_card_with_no_proof_true(tmp_path):
    root = tmp_path / "final"
    os.makedirs(str(root))
    assert diagnosis.final_tree_verdict([], str(root)) == {
        "holds": False, "checked": 0, "broken": [], "present": [], "symbols_resolved": []}


def _verifying_proof(root):
    """A six-field symbol proof that really verifies against `root`: built over the very bytes
    the file holds, so `verify_proof` rebuilds the same proof and the contract holds."""
    _file(str(root), "route.js", "function route() { return 1; }\n")
    proof = symbol_proof(str(root), "route.js", b"function route() { return 1; }\n", "route")
    assert proof is not None          # the grammar must be available
    return proof


def test_final_tree_verdict_a_malformed_entry_beside_a_valid_one_invalidates_the_whole_contract(
        tmp_path):
    """#248: an incomplete or malformed proof invalidates the WHOLE contract without raising,
    even when the other sources are valid -- it is never filtered out before the verdict, so
    `[valid, None]` and `[valid, "malformed"]` must not report the valid-only `holds=True`."""
    root = tmp_path / "final"
    valid = _verifying_proof(root)
    for malformed in (None, "malformed", 42):
        verdict = diagnosis.final_tree_verdict([valid, malformed], str(root))
        assert verdict["holds"] is False, malformed
        assert verdict["checked"] == 2, malformed


def test_final_tree_verdict_a_bare_non_list_container_follows_the_list_container_invariant(
        tmp_path):
    """#248: the stored proof value is a LIST, and a present non-list container is not a list
    contract -- it fails closed without raising, exactly as `distiller.contract_valid` does. A
    bare number must not crash the verdict, and a bare otherwise-valid dict is not a contract."""
    root = tmp_path / "final"
    valid = _verifying_proof(root)
    for container in (valid, "proof", 42, 3.14):
        verdict = diagnosis.final_tree_verdict(container, str(root))
        assert verdict["holds"] is False, container


def test_final_tree_verdict_a_single_verifying_proof_still_holds(tmp_path):
    """Valid-only behavior is unchanged: one proof that verifies holds the contract, checked=1,
    nothing broken, and the file and its declaration are still reported present/resolved."""
    root = tmp_path / "final"
    valid = _verifying_proof(root)
    assert diagnosis.final_tree_verdict([valid], str(root)) == {
        "holds": True, "checked": 1, "broken": [],
        "present": ["route.js"], "symbols_resolved": ["route.js"]}
