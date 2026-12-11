"""The piloting page speaks with the spec's authority, and stays true against the JSON it links.

`docs/benchmark/README.md` is the campaign's single entry point, and #151 makes the mother spec
authoritative on "le cadre commun, les priorités et les critères de passage": a branch that graded
itself against a criterion it had rewritten would be measuring itself against a bar of its own
making. So the passage criterion of step 1 is pinned here to the spec's own words -- a known-good
literal, quoted from the issue body -- and the two claims the page makes about grading are pinned to
the documents it links, so the page cannot say "settled" where its own data says "open".

This is not a second test engine for #151: it reads two Markdown pages and two JSON files, and every
assertion is a claim the page already makes in prose. Nothing here runs the harness, calls a model
or touches a container.
"""
import json
import os
import re

import pytest

from scripts.derive_te_grading import derived_selection_sha256

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_FRAME = os.path.join(_ROOT, "docs", "benchmark", "README.md")
_QUALIFICATION = os.path.join(_ROOT, "docs", "benchmark", "te-workload-136", "qualification.json")
_DERIVED_CONTROL = os.path.join(_ROOT, "docs", "benchmark", "te-workload-136",
                                "grading-control-derived-v1.json")
_DERIVED_MANIFEST = os.path.join(_ROOT, "docs", "benchmark", "te-workload-136",
                                 "manifest-derived-v1.json")
_ARBITRATION = os.path.join(_ROOT, "docs", "adr",
                            "0007-derived-grading-profile-for-one-instance.md")

# The step-1 passage criterion of #151, verbatim. Its authority is the issue body: the mother spec
# "fait autorité sur ... les critères de passage", and a detailed ticket keeps its technical
# criteria only where it does not contradict it.
CRITERION = ("Résoudre la provenance/cohérence du grading officiel avec contrôles négatif/positif "
             "corrects ; compléter quatre bras, persistance/reprise et plusieurs cycles natifs "
             "suivis de tâches ultérieures. Aucun contournement par exclusion silencieuse ou "
             "listes de tests inventées.")


def _flat(text):
    """The page with its Markdown line wrapping removed: a pin on a sentence must not fail because
    an editor moved a word to the next line."""
    return re.sub(r"\s+", " ", text)


def _page():
    """The page as it is on disk: the row-wise pins need its lines, the sentence pins flatten it."""
    if not os.path.isfile(_FRAME):
        pytest.skip(f"#151: the piloting page is not in this checkout ({_FRAME})")
    with open(_FRAME, encoding="utf-8") as fh:
        return fh.read()


def _json(path, what):
    if not os.path.isfile(path):
        pytest.skip(f"#151: {what} is not in this checkout ({path})")
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _step_one(page):
    """The step-1 row of the progression table, entire and flattened: the cell the criterion
    lives in."""
    match = re.search(r"\|\s*1\. Qualification TE/Vibe\s*\|(.+?)\n", page)
    assert match, "the page has no step-1 row in its progression table"
    return _flat(match.group(1))


def test_the_step_one_criterion_is_the_specs_own_words_and_the_gains_stay_subordinate():
    row = _step_one(_page())
    assert CRITERION in row, (
        "step 1 no longer states #151's passage criterion verbatim: a branch must not grade itself "
        "against a criterion it softened")
    # What has been achieved is a SUBORDINATE fact: it comes after the criterion, never instead of
    # it, and the unmet half stays named as open.
    achieved = row.find("Acquis à ce jour")
    assert achieved > row.find(CRITERION), "the achievement is stated before the criterion"
    assert "Restent ouverts" in row[achieved:], (
        "the row states what was achieved without naming what is still open")
    assert "pas atteint" in row[achieved:], (
        "the criterion is not met, and the row must say so rather than leave it implied")


def test_the_page_does_not_call_settled_what_its_own_qualification_still_calls_open():
    qualification = _json(_QUALIFICATION, "the qualification record")
    remaining = qualification["remaining"]
    # The JSON is the authority, so the pin starts by checking it still says what it said: the
    # official grading's coherence is an open item, in its own words.
    assert any("grading" in item for item in remaining), (
        "qualification.json no longer names grading metadata among what remains; this pin "
        "described a state the file has left")
    page = _flat(_page())
    assert "n'est plus la question ouverte" not in page, (
        "the page calls the grading question settled while qualification.json's remaining list "
        "still names it")
    assert "qualification.json" in page and "remaining[0]" in page, (
        "the page describes what is open without sending the reader to the field that lists it")


def test_the_container_claim_says_what_this_branch_reran_and_where_the_derived_evidence_is():
    control = _json(_DERIVED_CONTROL, "the derived grading control")
    # The evidence the page points at: the derived controls DID run, in containers, on the day the
    # page names, and they qualify nothing.
    assert control["date"] == "2026-12-10"
    assert control["task_controls_executed"] == 2 and control["native_agent_tasks_executed"] == 0
    assert control["execution_qualified"] is False
    page = _flat(_page())
    assert "Cette branche n'a relancé aucune voie conteneur" in page, (
        "the page still says no container lane was re-run, without saying whose lanes it means")
    assert "10 décembre 2026" in page.split("Cette branche n'a relancé aucune voie conteneur")[1] \
        .split(".")[0], "the claim does not name the day the derived controls ran"
    assert "grading-control-derived-v1.json" in page, (
        "the page says no container ran here without naming the container evidence beside it")


def test_the_derivation_arbitration_is_recorded_in_the_repository_not_in_a_chat():
    # #151: "Une correction des métadonnées ... exige un arbitrage documenté, un nouveau manifeste
    # et des limites de comparabilité explicites". The manifest and the limits were there; the
    # arbitration was asserted as "this chat", which is not an arbitration a reader can check.
    assert os.path.isfile(_ARBITRATION), f"the arbitration is not recorded as an ADR ({_ARBITRATION})"
    with open(_ARBITRATION, encoding="utf-8") as fh:
        decision = _flat(fh.read())
    assert "official graded lists remain the reference" in decision, (
        "the ADR does not say that the official lists stay the reference")
    assert "official_comparable_score" in decision, (
        "the ADR does not state the comparability limit a reader needs")
    authorization = _json(_DERIVED_MANIFEST, "the derived manifest")["grading_profile"]["authorization"]
    assert authorization["approved_by"] == "maintainer"
    assert "0007" in authorization["approved_in"], (
        "the derived manifest still records its authorisation as a conversation; it must point at "
        "the decision that is in the repository")
    assert "chat" not in authorization["approved_in"]
    assert "0007" in _flat(_page()), "the piloting page's decisions table does not link the ADR"


def test_the_derived_manifest_and_the_control_beside_it_bind_the_same_selection():
    # Both published artefacts state a selection fingerprint, and both are the one the derivation
    # computes over the manifest's own fields: a hand-edited manifest is caught here rather than
    # when a container is already running.
    manifest = _json(_DERIVED_MANIFEST, "the derived manifest")
    assert manifest["selection_sha256"] == derived_selection_sha256(manifest), (
        "the committed derived manifest does not hash its own fields; it was edited by hand")
    control = _json(_DERIVED_CONTROL, "the derived grading control")
    assert control["selection_sha256"] == manifest["selection_sha256"]
    assert control["parent_selection_sha256"] == manifest["grading_profile"]["parent_selection_sha256"]
    assert control["grading_rows_sha256"] == manifest["grading_rows_sha256"]
