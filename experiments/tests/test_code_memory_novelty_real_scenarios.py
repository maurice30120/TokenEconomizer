"""Offline protocol tests; no model, network or paid call is made."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import code_memory_novelty_real_scenarios as R
import code_memory_symbol_repetition as S
from code_memory_context_cleanup_replay import CM_MARKER


def _run(name, root, policy):
    sessions = R.build_sessions(name, root)
    return S.run_arm(sessions, policy=policy, cadence=R.CADENCE,
                     responder=lambda _prompt, _index: S.EMPTY_RESPONSE)


def _kinds(result):
    return [call["kind"] for tick in result["ticks"] for call in tick["calls"]]


@pytest.mark.parametrize("name", R.SCENARIOS)
def test_protocol_has_three_paired_ticks_and_real_relations(name, tmp_path):
    witness = _run(name, tmp_path / "shared-fixtures", "witness")
    novelty = _run(name, tmp_path / "shared-fixtures", "novelty")

    assert [tick["fold"] for tick in witness["ticks"]] == list(R.TICKS)
    assert [tick["fold"] for tick in novelty["ticks"]] == list(R.TICKS)
    assert _kinds(witness) == ["shared", "shared", "shared"]
    first_witness = witness["runner"].calls[0]["prompt"]
    first_novelty = novelty["runner"].calls[0]["prompt"]
    assert first_witness == first_novelty
    expectation = R.expectation(name, R.TICKS[0])
    assert expectation["question"] in first_witness
    assert expectation["value"] in first_witness
    assert expectation["relation"][0] in first_witness
    assert expectation["relation"][1] in first_witness
    assert CM_MARKER in first_witness


def test_pure_reread_novelty_falls_back_to_native_without_cm_context(tmp_path):
    result = _run("pure_reread", tmp_path / "fixtures", "novelty")

    assert _kinds(result) == ["shared", "native", "native"]
    for call in result["runner"].calls[1:]:
        assert CM_MARKER not in call["prompt"]


@pytest.mark.parametrize("name", ["new_comment", "qualified_collision"])
def test_new_context_is_presented_then_a_plain_reread_is_suppressed(name, tmp_path):
    result = _run(name, tmp_path / "fixtures", "novelty")

    assert _kinds(result) == ["shared", "shared", "native"], name
    assert CM_MARKER in result["runner"].calls[1]["prompt"]
    assert CM_MARKER not in result["runner"].calls[2]["prompt"]


def test_expectations_distinguish_comment_context_and_qualified_identity():
    comment = R.expectation("new_comment", 5)
    assert comment["context_terms"] == ["public", "entry"]
    assert comment["comment_only"] is True

    first = R.expectation("qualified_collision", 2)
    later = R.expectation("qualified_collision", 5)
    assert first["path"] == "a.py" and first["value"] == "A-17"
    assert later["path"] == "b.py" and later["value"] == "B-42"
    assert later["relation"] == ("read", "source_value")


def test_protocol_predeclares_quality_and_context_criteria():
    protocol = R.protocol()

    assert protocol["arms"] == ["witness", "novelty"]
    assert protocol["primary_comparison"] == "without-novelty-filter vs with-novelty-filter"
    assert protocol["ticks"] == [2, 5, 8]
    for criterion in ("correct_relation", "exact_value", "useful_information_lost",
                      "source_completeness", "admission", "cumulative_provider_tokens",
                      "provider_cost", "retained_context"):
        assert criterion in protocol["criteria"]
    assert protocol["context_rule"] == "inspect every session; never infer savings from one prompt"
