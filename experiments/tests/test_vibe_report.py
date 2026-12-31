"""The offline report for the Vibe five-arm benchmark (#284/#288): six paired comparisons and
three verdicts, reproduced on synthetic known results.

#288 reproduces the report of #133 on SYNTHETIC results whose answers are known in advance.
Every expected value in these tests is computed by hand from the fixture, not derived from the
code under test -- a tautological test would pass by construction and prove nothing. No model
is called, no socket is opened, no dollar is spent.

The seams under test are the public ones: `compare` (pairing and differences), `verdict`
(three names against frozen thresholds), `report` (the full document), `pilot_compatibility`
(deduction vs isolation), `detect_tampering` and `detect_secrets` (publication safety).
"""
import json
import os
import sys

import pytest

EXPERIMENTS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO = os.path.dirname(EXPERIMENTS)
if EXPERIMENTS not in sys.path:
    sys.path.insert(0, EXPERIMENTS)

from te_harness import vibe_arms                          # noqa: E402
from te_harness import vibe_report as r                   # noqa: E402


# --- fixtures: synthetic results with known answers -----------------------------------------
# The fixture is a 2-repository x 2-task x 1-seed world where every arm's resolution is known:
#
#   repo="example/project", seed=0:
#     task-1:  A=fail  B=fail  C=pass  D=fail  E=pass
#     task-2:  A=fail  B=pass  C=pass  D=pass  E=pass
#   repo="example/other", seed=0:
#     task-a:  A=pass  B=pass  C=pass  D=fail  E=pass
#     task-b:  A=fail  B=fail  C=fail  D=fail  E=pass
#
# Resolution counts (of 4): A=1, B=2, C=3, D=1, E=4.
# Expected mean resolution diffs (left − right, over 4 paired cells):
#   E−B = (4−2)/4 =  0.50   B−A = (2−1)/4 =  0.25   C−B = (3−2)/4 =  0.25
#   D−A = (1−1)/4 =  0.00   E−C = (4−3)/4 =  0.25   E−A = (4−1)/4 =  0.75

TASKS = (("example/project", "task-1"), ("example/project", "task-2"),
         ("example/other", "task-a"), ("example/other", "task-b"))

# arm -> {task_key: resolved_bool}
RESOLUTIONS = {
    "A": {("example/project", "task-1"): False, ("example/project", "task-2"): False,
          ("example/other", "task-a"): True, ("example/other", "task-b"): False},
    "B": {("example/project", "task-1"): False, ("example/project", "task-2"): True,
          ("example/other", "task-a"): True, ("example/other", "task-b"): False},
    "C": {("example/project", "task-1"): True, ("example/project", "task-2"): True,
          ("example/other", "task-a"): True, ("example/other", "task-b"): False},
    "D": {("example/project", "task-1"): False, ("example/project", "task-2"): True,
          ("example/other", "task-a"): False, ("example/other", "task-b"): False},
    "E": {("example/project", "task-1"): True, ("example/project", "task-2"): True,
          ("example/other", "task-a"): True, ("example/other", "task-b"): True},
}

# arm -> reads_avoided per task (same for all tasks of an arm, for hand-computed diffs)
READS_AVOIDED = {"A": 0, "B": 5, "C": 10, "D": 3, "E": 15}

# arm -> cost per cell in USD
COSTS = {"A": 1.0, "B": 2.0, "C": 1.5, "D": 1.2, "E": 2.5}


def _results(seed=0, skip=None, status_override=None, cost_override=None):
    """The full 5-arm x 4-task x 1-seed fixture. `skip` drops a (arm, repo, task) cell."""
    skip = skip or set()
    status_override = status_override or {}
    cost_override = cost_override or {}
    out = []
    for arm in vibe_arms.VIBE_ARMS:
        for repo, task in TASKS:
            if (arm, repo, task) in skip:
                continue
            resolved = RESOLUTIONS[arm][(repo, task)]
            status = status_override.get((arm, repo, task),
                                         r.RESOLVED if resolved else r.FAILED)
            cost = cost_override.get((arm, repo, task), COSTS[arm])
            out.append(r.CellResult(
                arm=arm, repository=repo, instance_id=task, seed=seed, status=status,
                turns=4, reads_avoided=READS_AVOIDED[arm], relectures=1,
                latency_ms=1000.0, tokens_input=100, tokens_output=50,
                cache_read_tokens=20, cache_creation_tokens=10,
                cycles=2, admissions=3, refusals=1, deliveries=2,
                cost_usd=cost, agent_usd=cost * 0.8 if cost else 0.0,
                proposer_usd=cost * 0.2 if cost else 0.0,
                cold_start=(task in ("task-1", "task-a")),
            ))
    return out


THRESHOLDS = {"resolution_margin": 0.10, "avoided_work_gain": 2.0}


# --- pairing ---------------------------------------------------------------------------------

def test_pairing_matches_by_repo_task_seed_not_by_arm():
    results = _results()
    pairs, unpaired_left, unpaired_right = r.paired_cells(results, "E", "B")
    assert len(pairs) == 4
    assert unpaired_left == []
    assert unpaired_right == []
    for pair in pairs:
        assert pair.left.arm == "E"
        assert pair.right.arm == "B"
        assert pair.left.key == pair.right.key


def test_an_unpaired_cell_is_reported_by_name_not_dropped():
    results = _results(skip={("B", "example/project", "task-1")})
    pairs, unpaired_left, unpaired_right = r.paired_cells(results, "E", "B")
    assert len(pairs) == 3
    assert len(unpaired_left) == 1
    assert unpaired_left[0].arm == "E"
    assert unpaired_left[0].instance_id == "task-1"
    assert unpaired_right == []


# --- the six comparisons: hand-computed differences ------------------------------------------

@pytest.mark.parametrize("left,right,expected", [
    ("E", "B", 0.50),
    ("B", "A", 0.25),
    ("C", "B", 0.25),
    ("D", "A", 0.00),
    ("E", "C", 0.25),
    ("E", "A", 0.75),
])
def test_the_six_comparisons_reproduce_their_known_differences(left, right, expected):
    comp = r.compare(_results(), left, right)
    assert comp.n_paired == 4
    assert comp.n_scored_pairs == 4
    assert comp.complete
    mean = comp.mean_resolution_diff()
    assert mean is not None
    assert abs(mean - expected) < 1e-9, f"{left}-{right}: got {mean}, want {expected}"


def test_the_comparison_questions_match_the_spec_table():
    assert r.COMPARISON_QUESTIONS[("E", "B")] == "Quel gain global face à Microsoft ?"
    assert r.COMPARISON_QUESTIONS[("B", "A")] == "Quel apport de Microsoft ?"
    assert r.COMPARISON_QUESTIONS[("C", "B")] == "Quel écart sur le périmètre Micro-skills commun ?"
    assert r.COMPARISON_QUESTIONS[("D", "A")] == "Quel apport de Code Memory seule ?"
    assert r.COMPARISON_QUESTIONS[("E", "C")] == "Quel apport de Code Memory avec Micro-skills ?"
    assert r.COMPARISON_QUESTIONS[("E", "A")] == "Quel gain total face à Vibe seul ?"


def test_per_repo_diffs_are_reported_for_dispersion():
    comp = r.compare(_results(), "E", "A")
    per_repo = comp.per_repo_resolution_diffs()
    # example/project: E solves both, A solves neither -> diff = 1.0
    # example/other:   E solves both, A solves one   -> diff = 0.5
    assert abs(per_repo["example/project"] - 1.0) < 1e-9
    assert abs(per_repo["example/other"] - 0.5) < 1e-9


def test_uncertainty_is_computed_over_series_not_cells():
    """Cells within one series share learning; the uncertainty groups by (repo, seed)."""
    comp = r.compare(_results(), "E", "A")
    unc = comp.uncertainty()
    assert unc is not None
    # Two series: (example/project, 0) with diffs [1,1] -> mean 1.0;
    #              (example/other, 0)   with diffs [0,1] -> mean 0.5.
    # Series means: [1.0, 0.5]; grand mean 0.75; sample variance =
    # ((1.0-0.75)^2 + (0.5-0.75)^2) / 1 = 0.125; SE = sqrt(0.125/2) = 0.25.
    assert abs(unc - 0.25) < 1e-9


# --- metrics beyond resolution -----------------------------------------------------------------

def test_reads_avoided_diff_is_computed_without_double_counting():
    comp = r.compare(_results(), "E", "A")
    # E avoids 15 reads per cell, A avoids 0: mean diff = 15.0
    assert comp.metric_mean_diff("reads_avoided") == 15.0


def test_cost_bases_are_kept_apart():
    """Valid Series (scored, known cost) vs Total Known Spend (every recorded cost)."""
    results = _results()
    comp = r.compare(results, "E", "A")
    # E: 4 cells x 2.5 USD = 10.0; A: 4 cells x 1.0 USD = 4.0
    assert comp.total_known_spend("E") == 10.0
    assert comp.total_known_spend("A") == 4.0


def test_agent_and_proposer_costs_are_ventilated_separately():
    rep = r.report(_results(), THRESHOLDS)
    # Every cell: agent = 0.8 * cost, proposer = 0.2 * cost.
    # Total cost = 4*(1.0+2.0+1.5+1.2+2.5) = 4*8.2 = 32.8
    # Agent = 0.8 * 32.8 = 26.24; proposer = 0.2 * 32.8 = 6.56
    assert abs(rep["costs"]["agent_spend"] - 26.24) < 1e-9
    assert abs(rep["costs"]["proposer_spend"] - 6.56) < 1e-9
    assert abs(rep["costs"]["total_known_spend"] - 32.8) < 1e-9


# --- status distinctions ------------------------------------------------------------------------

def test_score_absent_is_not_a_failure_and_not_in_the_denominator():
    results = _results(status_override={("A", "example/project", "task-1"): r.SCORE_ABSENT})
    comp = r.compare(results, "E", "A")
    # The pair on (example/project, task-1) has A unscored: 3 scored pairs, not 4.
    assert comp.n_paired == 4
    assert comp.n_scored_pairs == 3
    assert not comp.complete


def test_unreached_task_is_distinguished_from_failure():
    results = _results(status_override={("A", "example/other", "task-b"): r.UNREACHED})
    rep = r.report(results, THRESHOLDS)
    assert rep["coverage"][r.UNREACHED] == 1
    assert rep["coverage"][r.FAILED] == sum(
        1 for arm in vibe_arms.VIBE_ARMS for repo, task in TASKS
        if not RESOLUTIONS[arm][(repo, task)]
    ) - 1  # one failure became unreached


def test_an_unknown_cost_is_counted_not_assumed_zero():
    results = _results(cost_override={("E", "example/project", "task-1"): None})
    rep = r.report(results, THRESHOLDS)
    assert rep["costs"]["unknown_cost_cells"] == 1
    # Total Known Spend excludes the unknown cost but does not treat it as zero:
    # 32.8 - 2.5 = 30.3
    assert abs(rep["costs"]["total_known_spend"] - 30.3) < 1e-9


# --- the three verdicts -------------------------------------------------------------------------

def test_benefit_demonstrated_when_the_diff_clears_the_margin_and_uncertainty():
    comp = r.compare(_results(), "E", "A")   # mean diff 0.75, margin 0.10
    v = r.verdict(comp, resolution_margin=0.10, avoided_work_threshold=2.0,
                  metric="resolution")
    assert v == r.BENEFIT_DEMONSTRATED


def test_unfavorable_when_the_diff_crosses_the_margin_in_the_harmful_direction():
    comp = r.compare(_results(), "A", "E")   # mean diff -0.75
    v = r.verdict(comp, resolution_margin=0.10, avoided_work_threshold=2.0,
                  metric="resolution")
    assert v == r.UNFAVORABLE


def test_insufficient_evidence_when_the_diff_is_within_the_margin():
    comp = r.compare(_results(), "D", "A")   # mean diff 0.00, margin 0.10
    v = r.verdict(comp, resolution_margin=0.10, avoided_work_threshold=2.0,
                  metric="resolution")
    assert v == r.INSUFFICIENT_EVIDENCE


def test_no_gain_is_declared_on_incomplete_data():
    """An unpaired cell makes the comparison incomplete: insufficient_evidence, never a gain."""
    results = _results(skip={("A", "example/project", "task-1")})
    comp = r.compare(results, "E", "A")
    assert not comp.complete
    v = r.verdict(comp, resolution_margin=0.10, avoided_work_threshold=2.0,
                  metric="resolution")
    assert v == r.INSUFFICIENT_EVIDENCE


def test_no_gain_is_declared_when_scores_are_absent():
    results = _results(status_override={("A", "example/project", "task-1"): r.SCORE_ABSENT})
    comp = r.compare(results, "E", "A")
    v = r.verdict(comp, resolution_margin=0.10, avoided_work_threshold=2.0,
                  metric="resolution")
    assert v == r.INSUFFICIENT_EVIDENCE


def test_resolution_is_judged_before_avoided_work():
    """The two metrics get separate verdicts; profitability is never blended into resolution."""
    results = _results()
    rep = r.report(results, THRESHOLDS)
    e_a = rep["comparisons"]["E-A"]
    assert e_a["verdict_resolution"] == r.BENEFIT_DEMONSTRATED
    assert e_a["verdict_avoided_work"] == r.BENEFIT_DEMONSTRATED
    # D−A: resolution diff is 0.00 (insufficient) but reads_avoided diff is 3.0 (benefit).
    d_a = rep["comparisons"]["D-A"]
    assert d_a["verdict_resolution"] == r.INSUFFICIENT_EVIDENCE
    assert d_a["verdict_avoided_work"] == r.BENEFIT_DEMONSTRATED


def test_avoided_work_verdict_refuses_unknown_costs():
    results = _results(cost_override={("E", "example/project", "task-1"): None})
    comp = r.compare(results, "E", "A")
    v = r.verdict(comp, resolution_margin=0.10, avoided_work_threshold=2.0,
                  metric="avoided_work")
    assert v == r.INSUFFICIENT_EVIDENCE


# --- pilot deduction ------------------------------------------------------------------------------

def test_a_compatible_pilot_is_counted_once():
    attrs = {"microsoft_sha": "a" * 40, "fork_sha": "b" * 40, "vibe_version": "3.2.1",
             "model": "m1", "protocol": "historical-no-plugin", "grader": "official",
             "accounting": "v1"}
    compatible, mismatched = r.pilot_compatibility(attrs, attrs)
    assert compatible
    assert mismatched == []


def test_an_incompatible_pilot_is_isolated_with_its_mismatched_axes():
    pilot_attrs = {"microsoft_sha": "a" * 40, "fork_sha": "b" * 40, "vibe_version": "3.2.1",
                   "model": "m1", "protocol": "historical-no-plugin", "grader": "official",
                   "accounting": "v1"}
    campaign_attrs = dict(pilot_attrs, fork_sha="c" * 40, grader="derived")
    compatible, mismatched = r.pilot_compatibility(pilot_attrs, campaign_attrs)
    assert not compatible
    assert set(mismatched) == {"fork_sha", "grader"}


def test_the_report_isolates_an_incompatible_pilot():
    results = _results()
    pilot = _results(skip={("A", "example/other", "task-a"),
                           ("A", "example/other", "task-b"),
                           ("B", "example/other", "task-a"),
                           ("B", "example/other", "task-b"),
                           ("C", "example/other", "task-a"),
                           ("C", "example/other", "task-b"),
                           ("D", "example/other", "task-a"),
                           ("D", "example/other", "task-b"),
                           ("E", "example/other", "task-a"),
                           ("E", "example/other", "task-b")})
    campaign_attrs = {"microsoft_sha": "a" * 40, "fork_sha": "b" * 40,
                      "vibe_version": "3.2.1", "model": "m1",
                      "protocol": "historical-no-plugin", "grader": "official",
                      "accounting": "v1"}
    pilot_attrs = dict(campaign_attrs, fork_sha="f" * 40)   # incompatible: different fork
    rep = r.report(results, THRESHOLDS, campaign_attrs=campaign_attrs,
                   pilot_results=pilot, pilot_attrs=pilot_attrs)
    assert rep["pilot_deduction"]["compatible"] == []
    assert len(rep["pilot_deduction"]["isolated"]["cells"]) == len(pilot)
    assert "fork_sha" in rep["pilot_deduction"]["isolated"]["mismatched_axes"]


def test_the_report_deducts_a_compatible_pilot_once():
    results = _results()
    pilot = [res for res in _results() if res.repository == "example/project"]
    attrs = {"microsoft_sha": "a" * 40, "fork_sha": "b" * 40, "vibe_version": "3.2.1",
             "model": "m1", "protocol": "historical-no-plugin", "grader": "official",
             "accounting": "v1"}
    rep = r.report(results, THRESHOLDS, campaign_attrs=attrs,
                   pilot_results=pilot, pilot_attrs=attrs)
    assert len(rep["pilot_deduction"]["compatible"]) == len(pilot)
    assert rep["pilot_deduction"]["isolated"] == []


# --- tampering and secrets ---------------------------------------------------------------------

def test_tampering_is_detected_by_rehashing(tmp_path):
    artifact = tmp_path / "report.json"
    artifact.write_text(json.dumps({"clean": True}), encoding="utf-8")
    digest = r.sha256_file(str(artifact))
    assert not r.detect_tampering(str(artifact), digest)
    artifact.write_text(json.dumps({"clean": False, "injected": "x"}), encoding="utf-8")
    assert r.detect_tampering(str(artifact), digest)


def test_a_missing_artifact_is_treated_as_tampered(tmp_path):
    assert r.detect_tampering(str(tmp_path / "absent.json"), "0" * 64)


def test_secrets_are_detected_in_public_exports():
    clean = json.dumps({"resolution": 0.75, "arm": "E"})
    assert r.detect_secrets(clean) == []
    dirty = "api_key = 'sk-abcdefghijklmnopqrstuvwxyz'"
    found = r.detect_secrets(dirty)
    assert len(found) >= 1


def test_a_github_token_is_detected():
    assert r.detect_secrets("token: ghp_" + "a" * 36)


def test_a_private_key_block_is_detected():
    assert r.detect_secrets("-----BEGIN RSA PRIVATE KEY-----\nMIIB...")


# --- the full report ------------------------------------------------------------------------------

def test_the_full_report_reproduces_all_six_comparisons():
    rep = r.report(_results(), THRESHOLDS)
    assert set(rep["comparisons"]) == {"E-B", "B-A", "C-B", "D-A", "E-C", "E-A"}
    for name, entry in rep["comparisons"].items():
        assert "mean_resolution_diff" in entry
        assert "verdict_resolution" in entry
        assert "verdict_avoided_work" in entry
        assert "n_paired" in entry
        assert "dispersion" in entry
        assert "uncertainty" in entry


def test_the_report_is_offline_reproducible():
    """The same inputs produce the same report: no clock, no network, no randomness."""
    a = r.report(_results(), THRESHOLDS)
    b = r.report(_results(), THRESHOLDS)
    assert json.dumps(a, sort_keys=True, default=str) == \
        json.dumps(b, sort_keys=True, default=str)


def test_the_report_counts_coverage_by_status():
    rep = r.report(_results(), THRESHOLDS)
    assert rep["coverage"][r.RESOLVED] == sum(
        1 for arm in vibe_arms.VIBE_ARMS for repo, task in TASKS
        if RESOLUTIONS[arm][(repo, task)])
    assert rep["coverage"][r.FAILED] == sum(
        1 for arm in vibe_arms.VIBE_ARMS for repo, task in TASKS
        if not RESOLUTIONS[arm][(repo, task)])
    assert rep["coverage"][r.SCORE_ABSENT] == 0
    assert rep["coverage"][r.UNREACHED] == 0
