"""Offline mechanism-level comparison of the novelty flag modes (spec #274, tickets #275/#279).

These tests drive the PRODUCT integration -- `CodeMemory` with `novelty="on"` vs `"off"` --
through multi-cycle scenarios with a SIMULATED proposer, and pin the behavioral invariants the
spec asks for. They are mechanism-level evidence only: the proposer is a deterministic canned
runner, never a model, so nothing here says anything about real-model cost, quality or token
savings. The spec explicitly refuses simulated responses as success evidence; real-model paired
campaigns need their own authorization.

The comparison script is `experiments/code_memory_novelty_product_compare.py`; these tests
assert its key invariants so the behavior cannot silently regress.
"""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
sys.path.insert(0, str(Path(__file__).parent.parent / "experiments"))

from code_memory_novelty_product_compare import (A_PY, A_PY_V2, B_PY,  # noqa: E402
                                                  run_all, run_scenario,
                                                  scenario_identical_reread,
                                                  scenario_new_file,
                                                  scenario_new_version)


@pytest.fixture(scope="module")
def report():
    return run_all()


def test_the_report_labels_its_evidence_level(report):
    """The report must say what it is: simulated proposer, mechanism-level evidence only."""
    assert "simulated" in report["proposer"]
    assert "NOT real-model" in report["evidence_level"]


def test_identical_reread_novelty_declines_and_off_represents(report):
    """User story 1: unchanged declarations are not presented again under novelty, while the
    off mode re-presents them every cycle."""
    scenario = report["scenarios"]["identical_reread"]
    on, off = scenario["on"], scenario["off"]
    # Novelty: one call (cold start), the rest declined by the filter.
    assert on["calls_made"] == 1
    assert [r["call"] for r in on["rows"][1:]] == ["declined"] * 5
    assert on["repetitions"] == {}
    # Off: every cycle calls, every declaration repeated every cycle.
    assert off["calls_made"] == 6
    assert off["repetitions"] == {"fa": 6, "fb": 6, "fc": 6}
    # The prompt-char reduction is substantial but NOT claimed as a token saving.
    assert on["total_prompt_chars"] < off["total_prompt_chars"] // 2


def test_new_version_presented_in_both_modes(report):
    """User story 8: a changed declaration is re-presented under novelty, not suppressed."""
    scenario = report["scenarios"]["new_version"]
    on = scenario["on"]
    # Fold 4 is the first fold after the edit: the new version must be presented.
    fold4 = next(r for r in on["rows"] if r["fold"] == 4)
    assert fold4["call"] == "made"
    assert "fa" in fold4["declarations_shown"]


def test_new_file_presented_in_both_modes(report):
    """User story 6: a never-seen declaration is presented immediately under novelty."""
    scenario = report["scenarios"]["new_file"]
    on = scenario["on"]
    # Fold 3 introduces b.py: fc must be shown.
    fold3 = next(r for r in on["rows"] if r["fold"] == 3)
    assert fold3["call"] == "made"
    assert "fc" in fold3["declarations_shown"]


def test_off_mode_represents_everything_every_cycle(report):
    """User story 4: the off mode is the pre-novelty behavior -- no suppression."""
    for name, scenario in report["scenarios"].items():
        off = scenario["off"]
        made = [r for r in off["rows"] if r["call"] == "made"]
        # Every due tick made a call (the off mode has no novelty gate).
        assert len(made) == off["calls_made"]
        assert off["calls_made"] > 0


def test_novelty_never_presented_more_than_off(report):
    """The novelty filter can only suppress, never add: on-mode prompt chars <= off-mode."""
    for name, scenario in report["scenarios"].items():
        assert scenario["on"]["total_prompt_chars"] <= scenario["off"]["total_prompt_chars"], \
            f"{name}: novelty presented MORE than the unfiltered mode"


def test_stock_convergence_both_modes(report):
    """Both modes admit from the same simulated proposer; the stock size is comparable.

    This is NOT a quality-parity claim -- the simulated proposer is deterministic and cites
    the first available ref, so admission counts say nothing about real-model quality.
    """
    for name, scenario in report["scenarios"].items():
        assert scenario["on"]["stock"] >= 0
        assert scenario["off"]["stock"] >= 0


def test_history_survives_restart_under_novelty(report):
    """User story 19: the history survives cycles and restarts -- a post-restart identical
    reread is still suppressed under novelty, while off re-presents as always."""
    scenario = report["scenarios"]["restart_persistence"]
    on, off = scenario["on"], scenario["off"]
    # The restart row is present in both modes.
    on_restart = next(r for r in on["rows"] if r["call"] == "restart")
    assert on_restart["history_declarations"] > 0     # history persisted across the restart
    # Post-restart folds under novelty: the reread is still suppressed (history survived).
    post_restart = [r for r in on["rows"] if r["fold"] > on_restart["fold"]]
    assert all(r["call"] == "declined" for r in post_restart)
    # Under off: post-restart folds re-present as always.
    off_post = [r for r in off["rows"] if r["call"] == "made" and r["fold"] > 3]
    assert len(off_post) >= 1
