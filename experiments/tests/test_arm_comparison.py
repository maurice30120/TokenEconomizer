"""The four-arm comparison must pair real repetitions and show what it dropped.

A cell is a series: project x agent/model x arm x repetition (the seed). Two cells can only
be paired task by task when they describe the SAME thing -- same project, same task id, same
repetition -- and were produced by the same agent and model, because cost is only comparable
within one cost basis. Pairing on the task id alone (what the historical two-cell comparison
did) silently pairs a `demo_s0` task with its `demo_s1` namesake and an Opus cell with a
Sonnet one: two different measurements averaged as a delta.

The other half is honesty about what the comparison LEFT OUT. A task the evaluator never
reached, never graded, or measured with incomplete usage cannot enter a paired cost delta --
one arm would carry a measurement the other does not -- so it leaves the paired set and is
reported as an exclusion, next to every arm's own denominators (how many tasks it has, how
many are valid, how many entered the paired set).
"""
import importlib.util
import json
import os
import sys

import pytest

_REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


CMP = _load("_compare_arms_ticket72", os.path.join(_REPO, "scripts", "compare_arms.py"))

ARMS = ("baseline", "inject-only", "code-memory-only", "code-memory-microskills")


def _row(instance, **kw):
    row = {"instance": instance, "repo": "demo", "seed": 0, "agent": "claude",
           "model": "claude-sonnet-5", "resolved": True, "resolved_p1": True,
           "resolved_p2": True, "webbench_attempts": 1, "num_turns": 3,
           "tokens_total": 100}
    row.update(kw)
    return row


def _trial(cell, row, stamp, idx, mode="standalone"):
    """One run dir, in the shape the driver writes (`<UTC>__<idx>__<agent>__...`)."""
    d = os.path.join(cell, f"{stamp}__{idx:03d}__claude__{row['instance']}__"
                           f"{os.path.basename(os.path.dirname(cell))}__s0__{mode}")
    os.makedirs(d, exist_ok=True)
    row.setdefault("run_dir", d)
    with open(os.path.join(d, "row.json"), "w") as f:
        json.dump(row, f)
    return d


def _cell(tmp_path, arm, project="demo", seed=0):
    return os.path.join(str(tmp_path / "claude_webbench_sonnet5"), arm, f"{project}_s{seed}")


# ---- pairing: project + task + repetition, same agent/model ------------------------------

def test_pairing_is_on_project_task_and_repetition_not_on_the_task_id_alone(tmp_path):
    """`demo_s0/t0` and `demo_s1/t0` are two repetitions, not one pair."""
    base = _cell(tmp_path, "baseline", seed=0)
    arm = _cell(tmp_path, "inject-only", seed=1)
    _trial(base, _row("t0"), "20260916T000000Z", 0)
    _trial(arm, _row("t0"), "20260916T000000Z", 0)

    result = CMP.paired({"baseline": base, "inject-only": arm})

    assert result["pairs"] == [], "no repetition id is shared, so nothing pairs"
    assert result["excluded"], "the dropped tasks are visible, not silently ignored"
    assert any("repetition" in p for p in result["problems"]), result["problems"]


def test_two_tasks_of_one_project_and_repetition_pair(tmp_path):
    base = _cell(tmp_path, "baseline")
    arm = _cell(tmp_path, "inject-only")
    for i, inst in enumerate(("t0", "t1")):
        _trial(base, _row(inst), "20260916T000000Z", i)
        _trial(arm, _row(inst, tokens_total=50), "20260916T000000Z", i)

    result = CMP.paired({"baseline": base, "inject-only": arm})

    assert result["pairs"] == [("demo", "t0", "0"), ("demo", "t1", "0")]
    assert result["excluded"] == []
    per = result["per_arm"]["inject-only"]
    assert (per["n_tasks"], per["n_paired"], per["n_resolved"]) == (2, 2, 2)


def test_cells_from_different_agents_or_models_are_refused(tmp_path):
    """Cost is only comparable within one cost basis -- refuse rather than average."""
    base = _cell(tmp_path, "baseline")
    arm = _cell(tmp_path, "inject-only")
    _trial(base, _row("t0"), "20260916T000000Z", 0)
    _trial(arm, _row("t0", agent="copilot", model="gpt-5.6-sol"), "20260916T000000Z", 0)

    with pytest.raises(ValueError) as err:
        CMP.paired({"baseline": base, "inject-only": arm})
    assert "agent" in str(err.value) or "model" in str(err.value)

    old = sys.argv
    sys.argv = ["compare_arms.py", "--cell", f"baseline={base}",
                "--cell", f"inject-only={arm}"]
    try:
        with pytest.raises(SystemExit):
            CMP.main()
    finally:
        sys.argv = old


# ---- what leaves the paired set, and why ------------------------------------------------

def test_a_task_invalid_in_one_arm_leaves_the_four_arm_comparison(tmp_path):
    """One arm's absence is not the others' zero: the task leaves the paired set."""
    cells = {}
    for arm in ARMS:
        cells[arm] = _cell(tmp_path, arm)
        for i, inst in enumerate(("t0", "t1", "t2")):
            _trial(cells[arm], _row(inst), "20260916T000000Z", i)
    # t2: never reached by code-memory-only, and an incomplete measurement on
    # code-memory-microskills (a killed rollout: its tokens are a lower bound).
    unreached = _row("t2", resolved=False, resolved_p1=None, resolved_p2=None,
                     webbench_attempts=0, unreached=True, stream_broken=True,
                     tokens_total=0)
    _trial(cells["code-memory-only"], unreached, "20260916T000010Z", 2)
    _trial(cells["code-memory-microskills"],
           _row("t2", usage_incomplete=True, usage_incomplete_reason="killed"), 
           "20260916T000010Z", 2)

    result = CMP.paired(cells)

    assert result["pairs"] == [("demo", "t0", "0"), ("demo", "t1", "0")]
    reasons = {(e["arm"], e["task"]): e["reason"] for e in result["excluded"]}
    assert reasons[("code-memory-only", "t2")] == "unreached"
    assert reasons[("code-memory-microskills", "t2")] == "usage_incomplete"
    # every arm still shows its own denominators, so the exclusion is legible
    per = result["per_arm"]
    assert all(per[a]["n_tasks"] == 3 for a in ARMS)
    assert per["code-memory-only"]["n_valid"] == 2
    assert per["baseline"]["n_valid"] == 3
    assert all(per[a]["n_paired"] == 2 for a in ARMS)


def test_a_task_absent_from_one_arm_is_an_exclusion_not_a_zero(tmp_path):
    base = _cell(tmp_path, "baseline")
    arm = _cell(tmp_path, "inject-only")
    _trial(base, _row("t0"), "20260916T000000Z", 0)
    _trial(base, _row("t1"), "20260916T000010Z", 1)
    _trial(arm, _row("t0"), "20260916T000000Z", 0)

    result = CMP.paired({"baseline": base, "inject-only": arm})

    assert result["pairs"] == [("demo", "t0", "0")]
    reasons = {(e["arm"], e["task"]): e["reason"] for e in result["excluded"]}
    assert reasons[("inject-only", "t1")] == "absent"


# ---- valid series cost vs total known spend ---------------------------------------------

def test_the_comparison_separates_the_valid_series_cost_from_the_total_known_spend(tmp_path):
    """A relaunched trial was really paid for, and is not part of the paired delta."""
    base = _cell(tmp_path, "baseline")
    arm = _cell(tmp_path, "inject-only")
    _trial(base, _row("t0"), "20260916T000000Z", 0)
    _trial(arm, _row("t0", tokens_total=50), "20260916T000000Z", 0)
    # an interrupted attempt of the same task, then the clean one that superseded it
    _trial(arm, _row("t0", tokens_total=40, usage_incomplete=True,
                     usage_incomplete_reason="killed"), "20260915T000000Z", 0)
    # a task that was interrupted and never re-run: a lower bound, not a measurement
    _trial(arm, _row("t1", tokens_total=70, usage_incomplete=True,
                     usage_incomplete_reason="killed"), "20260915T000010Z", 1)

    result = CMP.paired({"baseline": base, "inject-only": arm})
    per = result["per_arm"]["inject-only"]

    assert per["valid_cost"] == pytest.approx(50.0), "the paired, valid series"
    assert per["total_known"] == pytest.approx(160.0), "50 + 40 + 70 really spent"
    assert per["n_trials"] == 3
    assert per["n_incomplete"] == 2


def test_the_command_line_prints_denominators_exclusions_and_both_cost_bases(tmp_path,
                                                                           capsys):
    cells = {}
    for arm in ARMS:
        cells[arm] = _cell(tmp_path, arm)
        _trial(cells[arm], _row("t0"), "20260916T000000Z", 0)
        _trial(cells[arm], _row("t1"), "20260916T000010Z", 1)
    _trial(cells["code-memory-only"],
           _row("t1", resolved=False, resolved_p1=None, resolved_p2=None,
                webbench_attempts=0, unreached=True, tokens_total=0),
           "20260916T000020Z", 1)

    old = sys.argv
    sys.argv = ["compare_arms.py"] + [a for arm in ARMS
                                      for a in ("--cell", f"{arm}={cells[arm]}")]
    try:
        CMP.main()
    finally:
        sys.argv = old

    out = capsys.readouterr().out
    for arm in ARMS:
        assert arm in out
    assert "paired" in out.lower()
    assert "unreached" in out, "the exclusion reason is printed"
    assert "total_known" in out, "the spend the paired delta leaves out is printed"
