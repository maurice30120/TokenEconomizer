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
import pathlib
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


# ---- malformed paths, unsafe roots and hostile values fail closed (review at a5f92e8) ----
#
# final_tree_verdict must handle EVERY malformed entry BEFORE any path operation: a non-dict
# entry, or a dict with a missing/extra/malformed field (including a non-string `path`), never
# reaches os.path.join / isfile / open. Safe path resolution enforces the product's
# root-containment policy (proof.resolve_in_root), so nothing is ever read outside root, and the
# verdict stays JSON-serializable (None when an entry has no valid string path).

_DROP = object()                        # sentinel: remove the field entirely
_MALFORMED_PATHS = [123, ["a.py"], {"a": 1}, b"a.py", True, 3.14, None, ""]


def _with(proof, **fields):
    """A copy of `proof` with fields replaced; a value of `_DROP` removes the field."""
    out = dict(proof)
    for key, value in fields.items():
        if value is _DROP:
            out.pop(key, None)
        else:
            out[key] = value
    return out


def test_final_tree_verdict_malformed_path_types_alone_fail_closed_without_raising(tmp_path):
    """Every reviewer-reported path type (int, list, dict, bytes, bool, float, None, empty)
    fails closed ALONE: holds=False, no exception, no valid string path (broken reports None),
    nothing present/resolved, and the verdict is JSON-serializable."""
    root = tmp_path / "final"
    valid = _verifying_proof(root)
    for bad in _MALFORMED_PATHS:
        verdict = diagnosis.final_tree_verdict([_with(valid, path=bad)], str(root))
        assert verdict["holds"] is False, bad
        assert verdict["checked"] == 1, bad
        assert verdict["broken"] == [None], bad          # no valid string path -> None
        assert verdict["present"] == [] and verdict["symbols_resolved"] == [], bad
        json.dumps(verdict)                               # must stay JSON-serializable


def test_final_tree_verdict_malformed_path_types_beside_a_valid_proof(tmp_path):
    """The same malformed path types BESIDE a valid proof, in BOTH orders: the whole contract
    fails, checked counts both entries, and only the valid file is reported present/resolved."""
    root = tmp_path / "final"
    valid = _verifying_proof(root)
    for bad in _MALFORMED_PATHS:
        malformed = _with(valid, path=bad)
        for entries in ([valid, malformed], [malformed, valid]):
            verdict = diagnosis.final_tree_verdict(entries, str(root))
            assert verdict["holds"] is False, bad
            assert verdict["checked"] == 2, bad
            assert verdict["present"] == ["route.js"], bad
            assert verdict["symbols_resolved"] == ["route.js"], bad
            json.dumps(verdict)


def test_final_tree_verdict_unsafe_paths_never_read_outside_root(tmp_path):
    """Absolute paths, ../ escapes and null-byte paths are well-formed STRINGS but unsafe: they
    fail closed, are never read outside root, and stay out of present/symbols_resolved."""
    root = tmp_path / "root"
    outside = tmp_path / "outside"
    _file(str(outside), "secret.py", "function secret() { return 9; }\n")
    valid = _verifying_proof(root)
    canary = str(outside / "secret.py")          # absolute path outside root
    escape = "../outside/secret.py"              # ../ escape outside root
    nullbyte = "a\0b.py"                         # embedded null byte
    for bad in (canary, escape, nullbyte):
        verdict = diagnosis.final_tree_verdict([_with(valid, path=bad)], str(root))
        assert verdict["holds"] is False, bad
        assert verdict["present"] == [], bad            # never reported present (not read)
        assert verdict["symbols_resolved"] == [], bad   # never resolved (not read)
        json.dumps(verdict)
        # beside a valid proof the outside file is still never read
        v = diagnosis.final_tree_verdict([valid, _with(valid, path=bad)], str(root))
        assert v["holds"] is False and v["present"] == ["route.js"], bad
        assert v["symbols_resolved"] == ["route.js"], bad


def test_final_tree_verdict_missing_extra_and_malformed_fields_fail_closed(tmp_path):
    """Missing fields, extra fields and malformed symbol/sha/language/version fields are handled
    BEFORE any path operation: no isfile/open, holds=False, JSON-serializable, alone and beside
    a valid proof in both orders."""
    root = tmp_path / "final"
    valid = _verifying_proof(root)
    cases = {
        "missing-sha256": _with(valid, sha256=_DROP),
        "missing-symbol": _with(valid, symbol=_DROP),
        "missing-path": _with(valid, path=_DROP),
        "extra-field": _with(valid, arbitrary="x"),
        "symbol-int": _with(valid, symbol=123),
        "symbol-empty": _with(valid, symbol=""),
        "sha-int": _with(valid, sha256=123),
        "language-empty": _with(valid, language=""),
        "grammar_version-none": _with(valid, grammar_version=None),
        "runtime_version-list": _with(valid, runtime_version=["1"]),
    }
    for name, proof in cases.items():
        verdict = diagnosis.final_tree_verdict([proof], str(root))
        assert verdict["holds"] is False, name
        assert verdict["present"] == [], name           # no path operation for malformed fields
        assert verdict["symbols_resolved"] == [], name
        json.dumps(verdict)
        for entries in ([valid, proof], [proof, valid]):
            v = diagnosis.final_tree_verdict(entries, str(root))
            assert v["holds"] is False and v["checked"] == 2, name
            assert v["present"] == ["route.js"], name
            json.dumps(v)


def test_final_tree_verdict_hostile_dict_values_fail_closed(tmp_path):
    """Hostile dict values (circular references, arbitrary objects, bytes, nested containers) in
    any field fail closed without raising and keep the verdict JSON-serializable."""
    root = tmp_path / "final"
    valid = _verifying_proof(root)
    circular = {}
    circular["self"] = circular
    cases = [
        _with(valid, path=circular),
        _with(valid, symbol=circular),
        _with(valid, sha256=object()),
        _with(valid, language=b"python"),
        _with(valid, grammar_version={"nested": [1, 2]}),
        _with(valid, path=["route.js"]),
    ]
    for proof in cases:
        verdict = diagnosis.final_tree_verdict([proof], str(root))
        assert verdict["holds"] is False
        assert verdict["present"] == [] and verdict["symbols_resolved"] == []
        json.dumps(verdict)                              # broken uses None for non-string paths


def test_final_tree_verdict_unsafe_root_fails_closed_without_raising(tmp_path):
    """An unsafe root (None, a non-path value, a null-byte path) fails closed without raising,
    because safe resolution rejects it before any path operation."""
    root = tmp_path / "final"
    valid = _verifying_proof(root)
    for bad_root in (None, 123, "a\0b"):
        verdict = diagnosis.final_tree_verdict([valid], bad_root)
        assert verdict["holds"] is False, bad_root
        assert verdict["present"] == [] and verdict["symbols_resolved"] == [], bad_root
        json.dumps(verdict)


def test_final_tree_verdict_no_filesystem_access_on_malformed_values(tmp_path, monkeypatch):
    """Malformed values never reach the filesystem: with Path.resolve forbidden, a verdict over
    purely malformed entries still returns holds=False without raising (well_formed gates every
    path operation, and verify_proof fails closed before resolving)."""
    root = tmp_path / "final"
    valid = _verifying_proof(root)                       # built BEFORE the guard goes up
    malformed = [_with(valid, path=bad) for bad in _MALFORMED_PATHS]
    malformed.append(_with(valid, sha256=_DROP))
    malformed.append(_with(valid, symbol=object()))
    malformed.append(None)

    def forbidden(self, *args, **kwargs):
        raise AssertionError("filesystem access on a malformed value")

    monkeypatch.setattr(pathlib.Path, "resolve", forbidden)
    for entry in malformed:
        verdict = diagnosis.final_tree_verdict([entry], str(root))
        assert verdict["holds"] is False
        json.dumps(verdict)


def test_final_tree_verdict_every_verdict_is_json_serializable(tmp_path):
    """No verdict — for any malformed entry, alone or beside a valid proof — may break JSON
    serialization or the holds/checked types."""
    root = tmp_path / "root"
    outside = tmp_path / "outside"
    _file(str(outside), "secret.py", "function secret() { return 9; }\n")
    valid = _verifying_proof(root)
    circular = {}
    circular["self"] = circular
    canary = str(outside / "secret.py")
    battery = [
        [], [None], ["x"], [42], [valid],
        [_with(valid, path=123)], [_with(valid, path=["a"])], [_with(valid, path={"a": 1})],
        [_with(valid, path=b"a")], [_with(valid, path=True)], [_with(valid, path="")],
        [_with(valid, path="a\0b")], [_with(valid, path=canary)], [_with(valid, path="../outside/secret.py")],
        [_with(valid, sha256=_DROP)], [_with(valid, symbol=object())],
        [_with(valid, path=circular)],
        [valid, _with(valid, path=123)], [_with(valid, path=None), valid],
    ]
    for entries in battery:
        verdict = diagnosis.final_tree_verdict(entries, str(root))
        json.dumps(verdict)                              # must not raise
        assert isinstance(verdict["holds"], bool)
        assert isinstance(verdict["checked"], int)
        assert isinstance(verdict["broken"], list)
        assert isinstance(verdict["present"], list)
        assert isinstance(verdict["symbols_resolved"], list)
