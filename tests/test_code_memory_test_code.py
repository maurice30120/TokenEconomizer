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

What this file cannot do is check the exclusion against a RECORDED session, which CLAUDE.md asks
of a change to what the plugin learns. Nothing recorded in this tree can: the December 6 2026
replay is the only recorded material here, its transcripts are out of git by design, and its
Code Memory arm admitted no entry at all over 21 tasks --
`experiments/tests/test_vibe_row_reconciliation.py::test_the_recorded_campaign_admitted_no_code_memory`
pins that, and is the tripwire for the day a recorded stock appears. Every fixture below is
therefore declared by hand, and none of it is a replay.
"""
import json
import os
from pathlib import Path

import pytest

from tokeneconomizer.code_memory.digest import BUDGET, Digest, session_unit, unit_chars
from tokeneconomizer.code_memory.distiller import COMMENTS_HEADER, EXCERPTS_HEADER
from tokeneconomizer.code_memory.stage import CodeMemory
from tests.test_code_memory_workflow import (fold_session, named_mentions, observed_module,
                                            observed_stage)
from tests.test_live_hooks import call, repo, store_for  # noqa: F401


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


# ---- the stock half: never injectable, never proposable, whatever the call names -------------
#
# An entry admitted before this decision keeps every byte of its proof: nothing here migrates,
# rewrites or forgets a stored stock. What changes is that its target is read before it is
# offered. `signals`, `files` and `nameable` are the only lists a tool call is matched against, so
# dropping a test-code proof from them makes the entry unreachable -- and
# `proposer_catalogue` drops the same proof so the proposer is not shown an entry to revise.

from tokeneconomizer.code_memory.proof import resolve_symbol  # noqa: E402


def stored(stage, root, path, symbol, claim):
    """An ACTIVE entry an earlier version admitted, proved on one declaration of `path`: the
    `_admit`-shaped spec, with the symbol proof `_admit` builds. Its contract really holds, so
    what hides it is the exclusion and not a stale proof."""
    proof, reason = resolve_symbol(str(root), path, (Path(root) / path).read_bytes(), symbol)
    assert reason is None, reason
    spec = {"id": path, "claim": claim, "injection": claim, "detector": {}, "rev": 1,
            "proof": [proof], "provenance": {"sources": [{"path": path, "session": "s0",
                                                          "symbol": symbol}]}}
    fact = stage.FACT_CLS(spec)
    stage.facts[path] = fact
    return fact


def _proved(root, path, symbol):
    """The symbol proof `_admit` builds for one declaration of `path`, the file as it stands now."""
    proof, reason = resolve_symbol(str(root), path, (Path(root) / path).read_bytes(), symbol)
    assert reason is None, reason
    return proof


def stored_mixed(stage, root, path, symbol, test_path, test_symbol, claim):
    """An ACTIVE entry an earlier version admitted on TWO proofs, one production and one test code:
    the shape that made a per-proof filter deliverable while it dropped only half of it."""
    spec = {"id": path, "claim": claim, "injection": claim, "detector": {}, "rev": 1,
            "proof": [_proved(root, path, symbol), _proved(root, test_path, test_symbol)],
            "provenance": {"sources": [{"path": path, "session": "s0", "symbol": symbol},
                                       {"path": test_path, "session": "s0",
                                        "symbol": test_symbol}]}}
    fact = stage.FACT_CLS(spec)
    stage.facts[path] = fact
    return fact


def stocked(tmp_path):
    write(tmp_path, "src/store.py", STORE)
    write(tmp_path, "tests/test_store.py", TEST_STORE)
    stage = CodeMemory("repo")
    stage.workspace = str(tmp_path)
    return stage


def test_a_stored_entry_about_test_code_is_never_named_injectable_or_proposable(tmp_path):
    """The entry is in the stock, its contract holds, and it is still offered nowhere: no mention
    of its file or of its symbol can reach it, and the proposer does not read it either."""
    stage = stocked(tmp_path)
    fact = stored(stage, tmp_path, "tests/test_store.py", "test_store",
                  "The tests exercise the store")
    assert stage.contract_valid(fact) is True
    assert stage.facts == {"tests/test_store.py": fact}      # kept, not erased and not migrated
    assert stage.signals(fact) == [] and stage.files(fact) == []
    assert stage.nameable() == []
    assert stage.covering("tests/test_store.py") == []
    assert stage.covering_symbol("test_store") == []
    for text in ("cat tests/test_store.py", "call test_store()", "pytest tests/test_store.py"):
        assert stage.selection(mentions=named_mentions(stage, text)) == ("", [])
    assert stage.proposer_catalogue() == []


def test_a_stored_entry_that_proves_one_test_and_one_production_declaration_is_offered_nowhere(
        tmp_path):
    """The exclusion is about the ENTRY's target, never about one proof of it (#220).

    An entry proved on one production declaration and one test declaration keeps its stored
    `injection` text, and that text is delivered as one card: a half-deliverable entry would put a
    sentence about the test symbol in front of the model while claiming production only. So one
    test-code proof withholds the whole entry -- no mention reaches it, it is in no catalogue, and
    the stock keeps every byte it has.
    """
    stage = stocked(tmp_path)
    fact = stored_mixed(stage, tmp_path, "src/store.py", "store",
                        "tests/test_store.py", "test_store",
                        "Store returns one, as `test_store` checks")
    assert stage.contract_valid(fact) is True           # the contract really holds, both halves
    assert [proof["path"] for proof in fact.spec["proof"]] == ["src/store.py",
                                                               "tests/test_store.py"]
    assert stage.facts == {"src/store.py": fact}        # kept, not erased and not migrated
    assert stage.signals(fact) == [] and stage.files(fact) == []
    assert stage.nameable() == []
    assert stage.covering("src/store.py") == []
    assert stage.covering_symbol("store") == []
    for text in ("cat src/store.py", "call store()", "cat tests/test_store.py"):
        assert stage.selection(mentions=named_mentions(stage, text)) == ("", [])
    assert stage.proposer_catalogue() == []
    assert fact.injection == "Store returns one, as `test_store` checks"   # stored text untouched


def test_admission_refuses_a_candidate_any_of_whose_proofs_target_test_code(tmp_path):
    """The same rule where the entry is born: admission refuses a candidate whose proofs include a
    test-code target, with its own reason, and stores nothing."""
    stage = stocked(tmp_path)
    spec = {"id": "mixed", "claim": "Store returns one", "injection": "Store returns one",
            "detector": {}, "rev": 1, "proof": [_proved(tmp_path, "src/store.py", "store"),
                                               _proved(tmp_path, "tests/test_store.py",
                                                       "test_store")],
            "provenance": {"sources": [{"path": "src/store.py", "session": "s0"},
                                      {"path": "tests/test_store.py", "session": "s0"}]}}
    assert stage._admit_code_memory(spec) == (False, "test-code-target")
    assert stage.facts == {}


def test_a_production_entry_beside_it_still_injects_under_the_same_rules(tmp_path):
    """`Les Code Memories ciblant du code de production restent éligibles`: the exclusion takes
    the test entry and nothing else -- the production entry keeps its signals, its card and its
    place in the catalogue, and the test entry is not offered even to be revised."""
    stage = stocked(tmp_path)
    stored(stage, tmp_path, "tests/test_store.py", "test_store", "The tests exercise the store")
    stored(stage, tmp_path, "src/store.py", "store", "Store returns one")
    assert stage.nameable() == [("store", "src/store.py", "symbol"), ("src/store.py",
                                                                     "src/store.py", "file")]
    text, chosen = stage.selection(mentions=named_mentions(stage, "cat src/store.py"))
    assert [fact.id for fact, _signal in chosen] == ["src/store.py"]
    assert "Store returns one" in text
    assert [entry["id"] for entry in stage.proposer_catalogue()] == ["src/store.py"]


def test_a_reloaded_window_does_not_resurrect_a_test_unit():
    """A window saved before the exclusion existed still holds test units. Rebuilding it must not
    make them citable again: the filter is re-applied to what a state holds, not only to what a
    fold writes."""
    session = {"id": "s0/0", "session": "s0", "emitted": 1.0, "seq": 0,
               "sequences": [{"index": 0, "message": "work"}],
               "units": [{"path": "tests/test_store.py", "content": TEST_STORE,
                          "refs": ["s0/0.0"], "proof": {"path": "tests/test_store.py",
                                                        "sha256": "0" * 64}},
                         {"path": "src/store.py", "content": STORE, "refs": ["s0/0.1"],
                          "proof": {"path": "src/store.py", "sha256": "1" * 64}}]}
    digest = Digest.restore({"sessions": [session]})
    assert [unit["path"] for held in digest.sessions for unit in held["units"]] == ["src/store.py"]
    assert [entry["path"] for entry in digest.view()["excerpts"]] == ["src/store.py"]
    assert digest.evidence({"ref": "s0/0.0", "symbol": "test_store"}, "/")[-1] == "out-of-digest"


def learned(settings, repo_dir, path, symbol, claim):
    """Commit one entry to the repository's stock as a fold admits one: a symbol proof over one
    declaration of `path`, the file as it stands now."""
    from tokeneconomizer.code_memory.stage import CodeMemory
    from tokeneconomizer.plugin.context import LiveContext
    from tokeneconomizer.plugin.hosts import ClaudeCode
    full = Path(repo_dir) / path
    proof, reason = resolve_symbol(str(repo_dir), path, full.read_bytes(), symbol)
    assert reason is None, reason
    ctx = LiveContext.build(ClaudeCode(), str(repo_dir), settings)
    stage = CodeMemory.load(ctx.repo.key, ctx.mech_dir)
    stage.workspace = str(repo_dir)
    stage.facts[path] = stage.FACT_CLS(
        {"id": path, "claim": claim, "injection": claim, "detector": {}, "rev": 1,
         "proof": [proof], "provenance": {"sources": [{"path": path, "session": "s0",
                                                      "symbol": symbol}]}})
    stage.save(ctx.mech_dir)


def read_call(settings, repo_dir, path, sid):
    """The PostToolUse of a Read of one file, as the hook receives it."""
    return call(settings, {"hook_event_name": "PostToolUse", "session_id": sid, "cwd": repo_dir,
                           "tool_name": "Read", "tool_input": {"file_path": path},
                           "tool_response": {"content": "read"}})


def test_the_agent_still_reads_and_edits_tests_while_only_production_is_delivered(repo, tmp_path):
    """The exclusion is Code Memory's, not the session's: a Read of a test file is answered
    exactly as it would be without Code Memory -- no card, no refusal -- and a later Read of the
    production file in the same session still gets the card. Nothing about the agent's freedom to
    read or edit tests changes, and a test mention never swallows a production one."""
    settings = dict(os.environ, TOKENECONOMIZER_HOME=str(tmp_path / "home"), TE_FOLD_SYNC="1",
                    TE_CODE_MEMORY="on", TE_MICROSKILLS="off", TE_LOOPGUARD="off",
                    TE_TOOLPRUNE="off", GIT_CEILING_DIRECTORIES=str(tmp_path),
                    PATH=os.environ.get("PATH", ""))
    write(repo, "tests/test_store.py", TEST_STORE)
    write(repo, "src/store.py", STORE)
    learned(settings, repo, "tests/test_store.py", "test_store", "The tests exercise the store")
    learned(settings, repo, "src/store.py", "store", "Store returns one")
    assert read_call(settings, repo, "tests/test_store.py", "sid") == {}
    assert "Store returns one" in json.dumps(read_call(settings, repo, "src/store.py", "sid"))
    logged = store_for(settings, repo).read_lines("events.jsonl")
    assert [row.get("code_memory_id") for row in logged if row.get("code_memory_id")] == \
        ["src/store.py"]
