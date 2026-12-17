"""Focused tests for the thin-stock diagnosis's measurement seams (#111).

The diagnosis answers four questions about a recorded series, and each answer can be wrong in
a way that reads plausible: a digest view parsed from a prompt whose headers moved would report
an empty digest; a contract timeline that checked only the cutoff tree would call a card valid
that broke at the next task; a proposer-token reconciliation that compared a price-weighted sum
to a raw one would report a discrepancy that is only a change of basis; and an "was the final
version observed?" check that read the wrong digest would deny an observation that was retained.

These tests drive those four pure seams on synthetic material: no paid call, no corpus, no
product change.
"""

import hashlib
import json
import os
import sys

_TESTS = os.path.dirname(os.path.abspath(__file__))
_SCRIPTS = os.path.join(os.path.dirname(_TESTS), "scripts")
if _SCRIPTS not in sys.path:
    sys.path.insert(0, _SCRIPTS)

import diagnose_code_memory_stock as diagnosis
from tokeneconomizer.code_memory.distiller import (COMMENTS_HEADER, DIGEST_HEADER,
                                                 EXCERPTS_HEADER, SIGNALS_HEADER)
from tokeneconomizer.code_memory.proof import symbol_proof


def _prompt(sessions, excerpts, comments, counts):
    """A proposer prompt carrying the four digest sections, exactly as the product builds it."""
    return ("Mine repository-specific Code Memory: one mechanism per candidate.\n"
            + DIGEST_HEADER + json.dumps(sessions, indent=1)
            + EXCERPTS_HEADER + json.dumps(excerpts, indent=1)
            + COMMENTS_HEADER + json.dumps(comments, indent=1)
            + SIGNALS_HEADER + json.dumps({"counts": counts}, indent=1) + "\n")


def _file(root, rel, content):
    path = os.path.join(root, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(content)
    return path


def _sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# ---- the digest the proposer was actually sent ---------------------------------------------

def test_digest_view_recovers_the_four_sections_the_proposer_read():
    sessions = [{"id": "task-4#attempt1/0", "session": "task-4#attempt1",
                 "refs": ["task-4#attempt1/0.0"], "sequences": []}]
    excerpts = [{"path": "index.js", "version": "4cf8bac53046", "refs": ["task-4#attempt1/0.0"],
                 "counts": {"reads": 1, "sessions": 1}, "text": "app.use(express.json())"}]
    comments = [{"text": "adding the json body parser", "refs": ["task-4#attempt1/0.0"],
                 "occurrences": 1, "provenance": []}]
    view = diagnosis.digest_view(_prompt(sessions, excerpts, comments,
                                         {"reads": 1, "sessions": 1}))
    assert view["sessions"] == sessions
    assert view["excerpts"] == excerpts
    assert view["comments"] == comments
    assert view["counts"] == {"reads": 1, "sessions": 1}   # unwrapped from {"counts": ...}


def test_digest_view_refuses_a_prompt_it_cannot_read_rather_than_reporting_an_empty_digest():
    # A truncated or reshaped prompt must fail loudly: reporting "the digest was empty" would
    # turn a collection gap into a finding about the digest.
    try:
        diagnosis.digest_view("Mine repository-specific Code Memory: " + DIGEST_HEADER + "[]")
    except ValueError:
        pass
    else:                                   # pragma: no cover - the failure this test forbids
        raise AssertionError("a prompt with no excerpts section must not parse")


# ---- the contract's validity over the tasks that followed ----------------------------------

def test_contract_timeline_names_the_first_task_that_breaks_the_contract(tmp_path):
    v1 = b"function f() { return 1; }\n"
    v2 = b"function f() { return 2; }\n"
    roots = []
    for task, content in (("task-4", v1), ("task-5", v2), ("task-6", v2)):
        root = os.path.join(str(tmp_path), task)
        _file(root, "index.js", content.decode("utf-8"))
        roots.append((task, "attempt1", root))
    # the contract the card was admitted on: a six-field symbol proof over task-4's declaration
    proof = symbol_proof(roots[0][2], "index.js", v1, "f")
    assert proof is not None          # the fixture plants a contract that really verifies
    timeline = diagnosis.contract_timeline([proof], roots)
    assert [row["holds"] for row in timeline["timeline"]] == [True, False, False]
    assert timeline["first_broken_at"]["task"] == "task-5"
    assert timeline["holds_at_last"] is False


def test_contract_timeline_reports_a_contract_that_held_throughout(tmp_path):
    stable = b"function api() { return 1; }\n"
    roots = []
    for task in ("task-4", "task-9", "task-16"):
        root = os.path.join(str(tmp_path), task)
        _file(root, "routes/products/api.js", stable.decode("utf-8"))
        roots.append((task, "attempt1", root))
    proof = symbol_proof(roots[0][2], "routes/products/api.js", stable, "api")
    assert proof is not None          # the fixture plants a contract that really verifies
    timeline = diagnosis.contract_timeline([proof], roots)
    assert timeline["first_broken_at"] is None
    assert timeline["holds_at_last"] is True


# ---- the proposer-token figure, on the basis that produced it -------------------------------

def _call(task, input_tokens, output_tokens):
    usage = {"input_tokens": input_tokens, "cache_read_input_tokens": 0,
             "cache_creation_input_tokens": 0, "output_tokens": output_tokens,
             "tokens_total": input_tokens + output_tokens}
    return {"instance_id": task, "usage": usage,
            "model": "deepseek-v4-1-flash-1017", "agent": "vibe"}


def test_proposer_tokens_separate_the_raw_sum_from_the_charged_effective_sum():
    # The published ratios for this model are input 1.0 and output 4.0, so 1,000 input and
    # 250 output tokens are 2,000 fresh-input equivalents but 1,250 raw tokens.
    calls = [_call("task-4", 600, 150), _call("task-9", 400, 100)]
    rows = [{"optimizer_tokens": 1200.0}, {"optimizer_tokens": 800.0}]
    tokens = diagnosis.reconcile_proposer_tokens(calls, rows)
    assert tokens["raw_total"] == 1250
    assert tokens["effective_total"] == 2000
    assert tokens["charged_total"] == 2000
    assert tokens["reconciles"] is True
    assert tokens["per_tick"][0]["raw"] == 750 and tokens["per_tick"][0]["effective"] == 1200


def test_proposer_tokens_report_a_mismatch_against_the_rows_rather_than_rounding_it_away():
    calls = [_call("task-4", 600, 150), _call("task-9", 400, 100)]
    rows = [{"optimizer_tokens": 750.0}, {"optimizer_tokens": 500.0}]   # raw basis, not charged
    tokens = diagnosis.reconcile_proposer_tokens(calls, rows)
    assert tokens["reconciles"] is False
    assert tokens["charged_total"] == 1250


# ---- whether an attested observation of the final version existed --------------------------

def _state(*units):
    sessions = [{"session": "s", "units": [
        {"path": path, "refs": refs, "proof": {"path": path, "sha256": sha}}
        for path, sha, refs in units]}]
    return {"digest": {"sessions": sessions}}


def test_attested_versions_group_the_retained_refs_by_path_and_version():
    versions = diagnosis.attested_versions(_state(
        ("index.js", "aaaa", ["s/0.0"]),
        ("index.js", "bbbb", ["s/0.1"]),
        ("views/products.pug", "aaaa", ["s/0.2"])))
    assert versions["index.js"] == {"aaaa": ["s/0.0"], "bbbb": ["s/0.1"]}
    assert versions["views/products.pug"] == {"aaaa": ["s/0.2"]}


def test_final_version_attested_says_yes_only_for_the_bytes_the_final_tree_holds(tmp_path):
    _file(str(tmp_path), "index.js", "final")
    digest = diagnosis.attested_versions(_state(("index.js", _sha("final"), ["s/0.0"]),
                                                ("index.js", _sha("older"), ["s/0.1"])))
    assert diagnosis.final_version_attested(digest, str(tmp_path), "index.js") is True
    older_only = diagnosis.attested_versions(_state(("index.js", _sha("older"), ["s/0.1"])))
    assert diagnosis.final_version_attested(older_only, str(tmp_path), "index.js") is False


# ---- what a tick could have known about the stock it was shown ------------------------------

def test_a_tick_catalogue_never_lists_the_card_that_cycle_admits():
    # The stock is filed by the ordinal admission stamped: the two entries a tick admits carry
    # that tick's own `now`, so only the earlier one can appear in the prompt it read.
    stock = {"insert-lastid-callback": 4, "json-body-parse": 4, "product-card-link": 9}
    assert diagnosis.catalogue_before_tick(stock, 4) == []
    assert diagnosis.catalogue_before_tick(stock, 9) == ["insert-lastid-callback",
                                                         "json-body-parse"]
    assert diagnosis.catalogue_before_tick(stock, 14) == ["insert-lastid-callback",
                                                          "json-body-parse",
                                                          "product-card-link"]


def test_contract_timeline_ignores_the_tasks_that_ran_before_the_card_existed(tmp_path):
    # A card admitted from task-4's tree was never broken by tasks 1-3: their code predates it
    # and is not a write that invalidated anything.
    older = b"function f() { return 0; }\n"
    at_task_4 = b"function f() { return 4; }\n"
    rewritten = b"function f() { return 5; }\n"
    roots = []
    for task, content in (("task-1", older), ("task-2", older), ("task-4", at_task_4),
                          ("task-5", rewritten), ("task-6", rewritten)):
        root = os.path.join(str(tmp_path), task)
        _file(root, "index.js", content.decode("utf-8"))
        roots.append((task, "attempt1", root))
    proof = symbol_proof(roots[2][2], "index.js", at_task_4, "f")
    assert proof is not None          # the fixture plants a contract that really verifies
    timeline = diagnosis.contract_timeline([proof], roots, since=4)
    assert [row["task"] for row in timeline["timeline"]] == ["task-4", "task-5", "task-6"]
    assert timeline["first_broken_at"]["task"] == "task-5"
    unbounded = diagnosis.contract_timeline([proof], roots)
    assert unbounded["first_broken_at"]["task"] == "task-1"     # the trap `since` closes


def test_candidate_paths_resolve_a_refusal_against_the_digest_that_was_sent():
    view = {"excerpts": [
        {"path": "index.js", "refs": ["t/0.0", "t/0.3"], "counts": {"reads": 2, "sessions": 1}},
        {"path": "libs/db.js", "refs": ["t/0.1"], "counts": {"reads": 1, "sessions": 1}},
    ]}
    assert diagnosis.ref_paths(view) == {"t/0.0": "index.js", "t/0.3": "index.js",
                                         "t/0.1": "libs/db.js"}
    assert diagnosis.candidate_paths(view, ["t/0.1", "t/0.0"]) == ["index.js", "libs/db.js"]
    # A ref the proposer was not shown resolves to nothing rather than to a guessed path.
    assert diagnosis.candidate_paths(view, ["t/9.9"]) == []
