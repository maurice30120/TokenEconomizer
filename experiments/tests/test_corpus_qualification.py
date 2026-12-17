"""What #136's consolidation states, and what it refuses to state.

The issue's three remaining checkboxes were published without a document that says, per
criterion, which claim an artefact settles and which figure has no producer. This suite pins
the two properties that make such a document checkable: a *claim* is never asserted without
naming the artefact that carries it, and a *figure* is never published as a value without a
basis or a named missing producer. The rest of the tests pin that the figures are derived --
they follow a mutated input -- so no number is a transcription.
"""
import copy
import json
import os

import pytest

from te_harness import corpus_qualification as consolidation


def _walk(node, path=""):
    """Every (path, dict) pair in the document, so a rule can be asserted at any depth."""
    if isinstance(node, dict):
        yield path, node
        for key, value in node.items():
            yield from _walk(value, f"{path}.{key}" if path else str(key))
    elif isinstance(node, list):
        for index, value in enumerate(node):
            yield from _walk(value, f"{path}[{index}]")


@pytest.fixture(scope="module")
def documents():
    return consolidation.read_documents()


@pytest.fixture(scope="module")
def published(documents):
    return consolidation.consolidate(documents)


# --- the document is derived, not transcribed ------------------------------------------------

def test_the_committed_consolidation_is_regenerated_from_the_committed_documents(documents):
    rendered = consolidation.render(consolidation.consolidate(documents))
    with open(consolidation.OUT, encoding="utf-8") as handle:
        committed = handle.read()
    assert rendered == committed, (
        "the committed consolidation is not what its own inputs produce; regenerate it with "
        "`python -m te_harness.corpus_qualification --out "
        f"{consolidation.OUT}` rather than editing it")


def test_a_current_probe_records_the_actual_cli_version_without_rewriting_history(documents):
    """The new lane stamp is evidence; the historical probe keeps its original basis bytes."""
    historical = consolidation.consolidate(documents)["effective_versions"]["agent_pin"]
    assert historical["basis"] == "native-probe.json lane_stamp.mistral_vibe_pinned"

    current = copy.deepcopy(documents)
    stamp = current["native_probe"]["lane_stamp"]
    stamp["mistral_vibe_version"] = (
        "vibe " + stamp.pop("mistral_vibe_pinned").replace("3.2.1", "3.2.4")
        + " (build deadbeef)")
    agent = consolidation.consolidate(current)["effective_versions"]["agent_pin"]
    assert agent["value"] == historical["value"].replace("3.2.1", "3.2.4")
    assert agent["basis"] == (
        "native-probe.json lane_stamp.mistral_vibe_version "
        "(stable label normalized to X.Y.Z)")


def test_a_current_probe_refuses_a_prerelease(documents):
    current = copy.deepcopy(documents)
    stamp = current["native_probe"]["lane_stamp"]
    stamp.pop("mistral_vibe_pinned")
    stamp["mistral_vibe_version"] = "vibe 3.2.4-rc1"
    with pytest.raises(RuntimeError, match="stable semantic version"):
        consolidation.consolidate(current)


def test_the_sources_it_reads_are_named_so_a_reader_can_check_each_one(published):
    assert published["sources"] == consolidation.SOURCES
    for path in published["sources"].values():
        assert os.path.exists(os.path.join(consolidation.ROOT, path)), path


# --- the three remaining criteria -------------------------------------------------------------

def test_the_three_remaining_criteria_are_the_issues_three_in_its_order(published):
    criteria = published["criteria"]
    assert [criterion["key"] for criterion in criteria] == ["i", "ii", "iii"]
    for criterion in criteria:
        assert criterion["criterion"].strip()
        assert criterion["title"].strip()


def test_no_criterion_is_claimed_met_while_it_has_an_open_hole(published):
    for criterion in published["criteria"]:
        assert criterion["meets"] is False
        assert criterion["open"], criterion["key"]
        for hole in criterion["open"]:
            assert hole["code"].strip()
            assert hole["producer"].strip(), (
                f"criterion {criterion['key']} names a hole without the instrument that would "
                "fill it, which is a shrug rather than a statement")
        assert criterion["settled"]
        for claim in criterion["settled"]:
            assert claim["claim"].strip()
            assert claim["artifact"].strip(), claim["claim"]


def test_the_grading_half_of_criterion_one_names_the_official_grader_it_lacks(published):
    criterion = published["criteria"][0]
    producers = " ".join(hole["producer"] for hole in criterion["open"])
    assert "swebench==3.0.0" in producers
    assert "TE_SWEBENCH_REPO" in producers


def test_criterion_two_names_the_scripted_provider_and_the_absent_accounting(published):
    codes = {hole["code"] for hole in published["criteria"][1]["open"]}
    assert {"model-resolution", "vendor-cost"} <= codes


def test_criterion_three_is_open_because_no_cell_pairs_yet(published):
    assert published["pairing"]["verdict"]
    assert published["criteria"][2]["meets"] is False


# --- every figure is either measured or a named hole -----------------------------------------

def test_no_figure_is_published_as_a_value_without_a_basis_or_a_missing_producer(published):
    for path, node in _walk(published):
        if node.get("measured") is True:
            assert node.get("basis"), f"{path} is measured without saying what from"
        elif node.get("measured") is False:
            assert node.get("value") is None, f"{path} is a hole that carries a value"
            assert (node.get("producer") or "").strip(), f"{path} is a hole with no producer"


def test_the_holes_are_collected_with_their_section_so_nobody_greps_for_them(published):
    holes = published["not_measured"]
    assert holes
    for hole in holes:
        assert hole["section"].strip()
        assert hole["metric"].strip()
        assert hole["producer"].strip()
        assert hole["reason"].strip()
    assert {"criteria", "accounting", "grading", "pairing"} <= {h["section"] for h in holes}


def test_the_holes_are_exactly_the_ones_the_document_carries(published):
    found = {f"{path}"
             for path, node in _walk(published)
             if node.get("measured") is False and not path.startswith("not_measured")}
    collected = {consolidation.path_of(hole) for hole in published["not_measured"]}
    assert collected == found


# --- the frozen order and its attestation ----------------------------------------------------

def test_the_frozen_order_is_counted_from_the_manifest(published, documents):
    order = published["frozen_order"]
    assert order["tasks"]["value"] == documents["manifest"]["total_tasks"] == 277
    assert order["tasks"]["value"] == sum(entry["tasks"]["value"] for entry in order["repositories"])
    assert order["seeds"]["value"] == documents["manifest"]["seeds"]
    assert order["arms"]["value"] == documents["manifest"]["arms"]
    assert order["selection_sha256"] == documents["manifest"]["selection_sha256"]


def test_the_fingerprint_is_recomputed_and_the_published_manifest_matches_it(published):
    fingerprint = published["frozen_order"]["fingerprint"]
    assert fingerprint["measured"] is True
    assert fingerprint["value"] is True, "the committed manifest no longer fingerprints itself"
    assert "canonical_sha256" in fingerprint["basis"]


def test_a_manifest_that_was_tampered_with_loses_its_fingerprint(documents):
    mutated = copy.deepcopy(documents)
    mutated["manifest"]["seeds"] = [0, 1]
    assert consolidation.consolidate(mutated)["frozen_order"]["fingerprint"]["value"] is False


def test_the_count_follows_the_manifest_instead_of_being_written_down(documents):
    mutated = copy.deepcopy(documents)
    mutated["manifest"]["sequences"][0]["tasks"].pop()
    documents_less_one = consolidation.consolidate(mutated)
    assert documents_less_one["frozen_order"]["tasks"]["value"] == 276


# --- pairing ---------------------------------------------------------------------------------

def test_the_pairing_key_names_every_field_and_why_it_does_or_does_not_pair(published):
    key = {entry["field"]: entry for entry in published["pairing"]["required_fields"]}
    assert {"instance_id", "repo", "rank", "base_commit", "agent", "cli_version", "model",
            "seed", "attempts", "cadence", "grading_profile", "usage", "cost"} <= set(key)
    for field, entry in key.items():
        assert isinstance(entry["key"], bool), field
        assert isinstance(entry["attestable"], bool), field
        assert entry["why"].strip(), field


def test_a_field_the_documents_cannot_attest_names_the_instrument_that_would(published):
    key = {entry["field"]: entry for entry in published["pairing"]["required_fields"]}
    unattestable = [name for name, entry in key.items() if not entry["attestable"]]
    assert {"model", "cost"} <= set(unattestable)
    for name in unattestable:
        assert key[name]["producer"].strip(), name


def test_the_pairing_counts_add_up_and_name_the_task_no_current_cell_carries(published):
    counts = published["pairing"]["counts"]
    assert counts["pairable"]["value"] == 228
    assert counts["extension"]["value"] == 49
    assert counts["historical_only"]["value"] == 1
    assert (counts["pairable"]["value"] + counts["extension"]["value"]
            == published["frozen_order"]["tasks"]["value"] == 277)
    assert published["pairing"]["historical_only_instance"] == "scikit-learn__scikit-learn-14710"


def test_every_repository_keeps_the_historical_rank_of_its_pairable_tasks(published):
    entries = {entry["repo"]: entry for entry in published["pairing"]["repositories"]}
    assert len(entries) == 6
    for repo, entry in entries.items():
        assert entry["rank_preserved"] is True, repo
        assert entry["tasks"]["value"] == entry["pairable"]["value"] + entry["extension"]["value"]


def test_the_one_historical_task_absent_from_the_selection_is_where_the_ranks_shift(published):
    sklearn = {entry["repo"]: entry
               for entry in published["pairing"]["repositories"]}["scikit-learn/scikit-learn"]
    assert sklearn["historical_only"]["value"] == 1
    assert sklearn["historical_only_rank"]["value"] == 22
    assert sklearn["ranks_shifted_for_a_cell_that_ran_it"]["value"] == 10


def test_a_historical_cell_on_another_workload_is_published_as_unpairable(published):
    cells = {cell["kind"]: cell for cell in published["pairing"]["historical_cells"]}
    assert {"te-window-159", "te-paid-166", "provenance-229", "calculator-replay"} == set(cells)
    for kind, cell in cells.items():
        assert cell["document"].strip(), kind
        assert cell["pairs"] is False, kind
        assert cell["why"].strip(), kind
    assert cells["calculator-replay"]["runs"]["value"] == 2
    assert cells["calculator-replay"]["representative"] is False


def test_the_window_that_ran_cannot_pair_because_nothing_was_graded(published):
    cells = {cell["kind"]: cell for cell in published["pairing"]["historical_cells"]}
    window = cells["te-window-159"]
    assert window["pairs"] is False
    assert window["graded"]["value"] == 0
    assert window["task_cells_executed"]["value"] == 0


# --- what ran, what persisted, what cycled ---------------------------------------------------

def test_the_four_arms_are_declared_and_the_conversations_counted(published, documents):
    arms = published["arms"]
    assert arms["declared"]["value"] == documents["manifest"]["arms"]
    assert arms["observed_conversations"]["value"] == 40
    assert arms["cells_preflighted"]["value"] == 4
    assert arms["tasks_per_cell"]["value"] == 10


def test_one_conversation_per_task_and_no_second_attempt(published):
    persistence = published["persistence"]
    assert persistence["tasks_with_one_conversation"]["value"] == 40
    assert persistence["second_attempts"]["value"] == 0
    for key in ("state_isolation", "resume", "code_reset", "code_never_accumulates"):
        assert persistence[key]["settled"] is True, key
        assert persistence[key]["artifact"].strip(), key


def test_several_cycles_were_asked_for_and_the_later_delivery_is_counted(published):
    cycles = published["proposer_cycles"]
    assert cycles["requested"]["value"] == 2
    assert cycles["later_tasks"]["value"] == 5
    assert cycles["later_delivered"]["value"] == 0
    assert cycles["per_arm_ticks"]["measured"] is False
    assert cycles["per_arm_ticks"]["producer"].strip()


# --- grading ---------------------------------------------------------------------------------

def test_the_official_grading_verdict_is_not_measured_and_names_its_producer(published):
    official = published["grading"]["official_verdict"]
    assert official["measured"] is False
    assert official["value"] is None
    assert "swebench==3.0.0" in official["producer"]


def test_the_official_control_is_the_refusal_the_repository_already_published(published):
    control = published["grading"]["official_control"]
    assert control["measured"] is True
    assert control["value"] is False, "an unchanged tree resolving is the anomaly, not a pass"
    assert "negative control" in control["basis"]
    assert published["grading"]["derived_control"]["value"] is True


def test_the_derived_profile_is_a_separate_diagnostic_and_never_a_comparable_score(published):
    derived = published["grading"]["derived_profile"]
    assert derived["official_comparable_score"] is False
    assert derived["is_official_data"] is False
    assert derived["instance"] == "django__django-7530"
    assert derived["manifest"].endswith("manifest-derived-v1.json")
    assert derived["changes"]["value"] == 2
    assert derived["adr"].endswith("0007-derived-grading-profile-for-one-instance.md")


def test_a_scripted_provider_measures_no_model_resolution_and_no_vendor_cost(published):
    accounting = published["accounting"]
    assert accounting["model_resolution"]["measured"] is False
    assert "scripted" in accounting["model_resolution"]["reason"]
    assert accounting["vendor_cost"]["measured"] is False
    assert "scripted" in accounting["vendor_cost"]["reason"]
    assert accounting["provider"]["value"] == "scripted"


# --- the campaign ----------------------------------------------------------------------------

def test_the_campaign_stays_blocked_with_the_reasons_the_window_already_published(published):
    campaign = published["campaign"]
    assert campaign["blocked"] is True
    assert campaign["campaign_qualified"]["value"] is False
    codes = {reason["code"] for reason in campaign["reasons"]}
    assert {"grading", "cells-not-executed", "development-mode"} <= codes
    assert campaign["paid_model_calls"]["value"] == 0
    assert campaign["gates"]["value"] == 5


def test_the_document_is_the_one_the_readme_points_a_reader_at(published):
    page = os.path.join(consolidation.ROOT, consolidation.PAGE)
    with open(page, encoding="utf-8") as handle:
        text = handle.read()
    assert os.path.basename(consolidation.OUT) in text
