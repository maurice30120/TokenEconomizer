"""Test code is not a Code Memory subject (#220).

Maintainer decision (15/12/2026): the tests are filtered, with no option and no exception. A Code
Memory whose target is test code is never proposed, never admitted and never injected -- and it is
not even observed: the observation is dropped in the fold, before it is retained, before it is
charged to the session's budget and before the proposer reads it. An entry an earlier version
admitted keeps every byte it has in the stock, and stops being offered.

This file pins the exclusion at the three seams it reaches -- the digest's own fold (`session_unit`
and `Digest.view`/`evidence`), the stock half selection reads (`signals`, `files`, `nameable`,
`proposer_catalogue`), and the saved window a reload would otherwise resurrect -- and it pins the
one thing the exclusion must NOT do: the agent keeps reading and editing tests, and the session
still records that it did.

Nothing here asserts a matcher's internals: the units a digest holds, the refs it cites, the
admission outcome, the delivered text and `files_named` are the surface.
"""
import json
import os
from pathlib import Path

import pytest

from tokeneconomizer.code_memory.digest import BUDGET, Digest, session_unit, unit_chars
from tokeneconomizer.code_memory.distiller import COMMENTS_HEADER, EXCERPTS_HEADER
from tokeneconomizer.code_memory.stage import CodeMemory, match_strength
from tests.test_code_memory_workflow import (fold_session, named_mentions, observed_module,
                                            observed_stage)
from tests.test_live_hooks import call, env, repo, run_session, store_for  # noqa: F401


# ---- the detection rule: one predicate, explicit, and its choices are written down ------------
#
# The rule is deliberately component-based rather than a substring test, because `"test" in name`
# would make `attestation.py`, `latest.py`, `contest/` and `testament.py` test code. It is the rule
# the benchmark already classifies every path by (`te_bench.code_memory_paths.category`), moved into
# the product: the product can never import `experiments/`, so the product owns the rule and the
# harness delegates (see `experiments/tests/test_code_memory_paths.py`).

TEST_PATHS = [
    "tests/test_store.py",
    "tests/store_test.py",
    "tests/store_tests.py",
    "experiments/tests/test_replay_digest_variants.py",
    "experiments/docker/tests/run.py",
    "test/conftest.py",
    "testing/helpers.py",
    "spec/store_spec.rb",
    "specs/store.json",
    "web/src/components/__tests__/Button.jsx",
    "src/test_store.py",
    "src/test/helpers.py",
    "pkg/tests.py",
    "pkg/test.py",
    "conftest.py",
    "web/store.test.js",
    "web/store.spec.ts",
    "django/test/client.py",
    "Tests/StoreTests.swift",
    "cmd/server/main_test.go",
]

PRODUCTION_PATHS = [
    "src/store.py",
    "tokeneconomizer/code_memory/testcode.py",
    "tokeneconomizer/code_memory/attestation.py",
    "src/latest.py",
    "contest/entry.py",
    "src/testament.py",
    "fixtures/unified_session.py",
    "experiments/te_bench/fixtures/data.json",
    "docs/ARCHITECTURE.md",
    "Makefile",
]


@pytest.mark.parametrize("path", TEST_PATHS)
def test_a_test_file_is_recognised_by_its_path_alone(path):
    """The rule reads a path, never a symbol: a symbol is never detached from its file anywhere in
    the pipeline, so filtering the file takes its declarations with it."""
    from tokeneconomizer.code_memory.testcode import is_test_path

    assert is_test_path(path) is True


@pytest.mark.parametrize("path", PRODUCTION_PATHS)
def test_a_production_file_named_like_a_test_stays_production(path):
    """Nothing is guessed from a substring: `attestation`, `latest`, `contest`, `testament` and this
    package's own `testcode` module are production code, and `fixtures/` is deliberately absent
    from the rule -- `experiments/tests/fixtures/*.json` are data, and many projects ship a
    production `fixtures` package."""
    from tokeneconomizer.code_memory.testcode import is_test_path

    assert is_test_path(path) is False


@pytest.mark.parametrize("path", ["", "/", "src\\", "tests\\", "./tests/test_store.py",
                                  "src\\test_store.py", "none"])
def test_the_rule_reads_a_path_without_raising_on_an_odd_one(path):
    """A stored stock is a file a hand may edit, and a read names a path a shell printed. The rule
    answers, always, and never raises: a path it cannot classify is not test code."""
    from tokeneconomizer.code_memory.testcode import is_test_path

    assert is_test_path(path) in (True, False)


def test_a_windows_separator_is_the_same_directory():
    from tokeneconomizer.code_memory.testcode import is_test_path

    assert is_test_path("src\\tests\\test_store.py") is True


# ---- the fold half: excluded before retention, before the budget, before the proposer --------
#
# `digest.session_unit` is where every host lane and the recovery lane have already converged into
# one ordered list of reads, and where the digest's own machinery -- the candidates, the
# consolidation, the budget, the catalogue the proposer reads -- starts. The exclusion is one
# precondition there, so it needs no second place and no option: `_retain` never charges a test
# read, `_catalogue` never renders one, and `evidence` cannot resolve a ref that no unit carries.

STORE = "def store(): return 1\n"
TEST_STORE = "def test_store(): return 1\n"


def write(root, name, content):
    """Write one fixture file and answer its workspace-relative path."""
    path = Path(root) / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content)
    return name


def folded_units(stage):
    return [unit["path"] for session in stage.digest.sessions for unit in session["units"]]


def test_a_session_reading_production_and_tests_keeps_the_production_read_alone(tmp_path):
    """One session, two reads, one subject. The production read is the digest's, and the test read
    is not there at all -- not retained, not rendered, and not visible to the proposer."""
    write(tmp_path, "src/store.py", STORE)
    write(tmp_path, "tests/test_store.py", TEST_STORE)
    stage = observed_stage(tmp_path, names=("src/store.py", "tests/test_store.py"))
    view = stage.digest.view()
    assert [entry["path"] for entry in view["excerpts"]] == ["src/store.py"]
    assert view["excerpts"][0]["symbols"] == ["store"]
    assert view["excerpts"][0]["refs"] == ["s0/0.0"]
    assert view["counts"] == {"reads": 1, "sessions": 1}
    assert folded_units(stage) == ["src/store.py"]
    # The proposer reads the catalogue, and the catalogue is production only. The user message
    # that named the test file is still there, as context: messages are not observations.
    excerpts = stage._proposal_prompt().split(EXCERPTS_HEADER)[1].split(COMMENTS_HEADER)[0]
    assert "tests/test_store.py" not in excerpts and "test_store" not in excerpts
    assert "src/store.py" in excerpts


def test_a_test_read_that_would_have_saturated_the_budget_costs_the_session_nothing(tmp_path):
    """The acceptance sentence of #220: "les tests auraient saturé le plafond". A test read larger
    than a whole budget stands first in the session; were it observed, it would end retention at
    once and the production read after it would be evicted. It keeps the production read, and what
    the filter dropped is reported rather than charged."""
    huge = write(tmp_path, "tests/test_store.py", observed_module(1300))
    store = write(tmp_path, "src/store.py", STORE)
    assert len((tmp_path / huge).read_text()) > BUDGET
    stage = CodeMemory("repo")
    stage.workspace = tmp_path
    fold_session(stage, tmp_path, 0, names=(huge, store))
    measured = {}
    session = session_unit(tmp_path / "fold0.jsonl", tmp_path, "s0", measures=measured)
    assert [unit["path"] for unit in session["units"]] == [store]
    assert measured["retained"] == 1 and measured["evicted"] == []
    assert measured["charged"] == unit_chars(session["units"][0]) <= BUDGET
    assert measured["reads"] == 1
    # What the filter took away is REPORTED: #130's test-symbol figure cannot be derived from the
    # digest any more, so the fold says how much test code it excluded.
    assert measured["excluded_test_reads"] == 1
    assert measured["excluded_test_chars"] == len((tmp_path / huge).read_text())
    # And the read it kept is citable on its own declaration, unchanged by the exclusion.
    digest = Digest()
    digest.absorb(session)
    # The refs are dense again: the excluded read leaves no gap, so the production read it stood
    # before is the session's first.
    resolved, _session, _origin, reason = digest.evidence({"ref": "s0/0.0", "symbol": "store"},
                                                          tmp_path)
    assert (reason, resolved["symbol"]) == (None, "store")


def test_the_ref_a_test_read_would_have_had_proves_nothing(tmp_path):
    """A simulated proposer that cites the test read -- the rank it would have carried, were it
    observed -- is refused `out-of-digest` at admission, with no new refusal reason: `evidence`
    resolves a ref against the retained units, and no unit carries this one. Nothing is admitted,
    and the fold ledger counts the refusal."""
    write(tmp_path, "src/store.py", STORE)
    write(tmp_path, "tests/test_store.py", TEST_STORE)
    stage = observed_stage(tmp_path, names=("src/store.py", "tests/test_store.py"))
    candidate = {"id": "t", "claim": "The tests exercise the store",
                 "sources": [{"ref": "s0/0.1", "symbol": "test_store"}]}
    assert stage._admit(candidate) == (False, "out-of-digest")
    assert stage.facts == {}
    assert stage._apply_proposals([], [candidate]) == 0
    assert stage.rejected == {"out-of-digest": 1}


def test_a_production_only_session_selects_exactly_what_it_always_did(tmp_path):
    """`aucun changement de sélection si tout tient`: a session that read no test code yields the
    same units, the same refs and the same charge as before the exclusion existed."""
    names = [write(tmp_path, name, "def " + Path(name).stem + "(): return 1\n")
             for name in ("src/first.py", "src/second.py", "src/third.py")]
    stage = CodeMemory("repo")
    stage.workspace = tmp_path
    fold_session(stage, tmp_path, 0, names=tuple(names))
    measured = {}
    session = session_unit(tmp_path / "fold0.jsonl", tmp_path, "s0", measures=measured)
    assert [unit["path"] for unit in session["units"]] == names
    assert [unit["refs"] for unit in session["units"]] == [["s0/0.0"], ["s0/0.1"], ["s0/0.2"]]
    assert measured["reads"] == 3 and measured["retained"] == 3 and measured["evicted"] == []
    assert measured["charged"] == sum(unit_chars(unit) for unit in session["units"])
    assert measured["excluded_test_reads"] == 0 and measured["excluded_test_chars"] == 0
