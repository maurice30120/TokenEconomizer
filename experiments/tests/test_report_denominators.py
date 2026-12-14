"""A cell summary must say what was measured, what was not, and what was spent anyway.

A Web-Bench stream is sequentially dependent, so a project stops at the first task that
fails every attempt and the driver's remaining tasks come back `unreached` with zero
tokens. Three readings of such a cell are wrong and all three flatter or blame the arm:

  * an unreached task counted as EVALUATED (its `resolved: false` would sit in the
    resolve denominator, blaming the agent for a task the evaluator never ran);
  * an unreached task counted as a zero-cost task in a per-task mean (it divides the
    cell's mean cost by tasks that spent nothing because they never ran);
  * a relaunched or interrupted trial counted as if it were the series (its spend
    disappears from the report while the money was really spent).

So the summary separates the VALID SERIES (`sum_effective_tokens_valid`: reached, graded,
usage-complete rows of the compared trajectory) from the TOTAL KNOWN SPEND
(`sum_effective_tokens_total_known`: every `row.json` on disk, relaunches and interrupted
trials included), and it keeps the failures: a task the agent attempted and missed is a
result, not an absence.
"""
import csv
import importlib.util
import json
import os
import sys

import pytest

_REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_AGGREGATE = os.path.join(_REPO, "scripts", "aggregate.py")


def _agg():
    spec = importlib.util.spec_from_file_location("_aggregate_denom", _AGGREGATE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


AGG = _agg()


def _srow(**kw):
    """A row in the shape `collect()` hands to `summarize()`."""
    row = {"arm": "baseline", "repo": "demo", "seed": 0, "instance": "1",
           "resolved": True, "resolved_p1": True, "resolved_p2": True,
           "webbench_attempts": 1, "is_error": False, "num_turns": 5,
           "cost_effective_tokens": 100.0, "usage_incomplete": False,
           "not_graded": False, "vendor_cost_missing": False, "unreached": False}
    row.update(kw)
    return row


def _miss(**kw):
    return _srow(resolved=False, resolved_p1=False, resolved_p2=False, **kw)


def _unreached(**kw):
    row = dict(resolved=False, resolved_p1=None, resolved_p2=None,
               webbench_attempts=0, unreached=True, num_turns=0,
               cost_effective_tokens=0.0)
    row.update(kw)
    return _srow(**row)


# ---- what counts as a measurement -------------------------------------------------------

def test_unreached_is_read_from_the_row_not_guessed_from_the_verdict():
    """A never-attempted Web-Bench task is not a miss; a graded miss is not unreached."""
    assert AGG.unreached({"unreached": True}) is True
    assert AGG.unreached({"stream_broken": True}) is True
    assert AGG.unreached({"resolved_p1": None, "webbench_attempts": 0}) is True
    assert AGG.unreached({"resolved_p1": False, "webbench_attempts": 2}) is False
    assert AGG.unreached({"resolved": False}) is False, "a SWE-bench miss has no attempt column"


def test_unreached_tasks_are_neither_evaluated_nor_failures():
    rows = [_srow(instance="a"), _miss(instance="b"), _unreached(instance="c")]
    a = AGG.summarize(rows)[("baseline", "demo", "0")]

    assert a["n"] == 3, "the row still exists -- it is what the stream actually did"
    assert a["n_reached"] == 2
    assert a["n_unreached"] == 1
    assert a["graded"] == 2, "a task the agent MISSED is still a graded result"
    assert a["resolved"] == 1
    assert a["resolved"] / a["graded"] == 0.5


def test_a_failed_task_stays_in_the_resolve_denominator():
    """Officially failed tasks count as failures -- not as absences."""
    a = AGG.summarize([_miss(instance="a"), _miss(instance="b")])[("baseline", "demo", "0")]
    assert (a["graded"], a["resolved"]) == (2, 0)


def test_the_per_task_mean_divides_by_reached_tasks_only():
    """An unreached task spent nothing because it never ran -- not a free measured task."""
    rows = [_srow(instance="a", cost_effective_tokens=100.0),
            _miss(instance="b", cost_effective_tokens=200.0),
            _unreached(instance="c")]
    a = AGG.summarize(rows)[("baseline", "demo", "0")]
    assert a["n_reached"] == 2
    assert a["eff"] / a["n_reached"] == 150.0


# ---- the valid series vs everything that was spent --------------------------------------

def _run(dirpath, row, stamp="20260916T000000Z", idx=0, mode="standalone"):
    """Write one synthetic run dir. The report prices a row from its TOKEN fields, so the
    fixture's `cost_effective_tokens` is also written as `tokens_total` (no breakdown, no
    overhead: effective tokens == tokens_total, which is the identity the assertions use)."""
    d = os.path.join(dirpath, f"{stamp}__{idx:03d}__claude__{row['instance']}__"
                              f"baseline__s0__{mode}")
    os.makedirs(d, exist_ok=True)
    row.setdefault("run_dir", d)
    row.setdefault("tokens_total", row["cost_effective_tokens"])
    with open(os.path.join(d, "row.json"), "w") as f:
        json.dump(row, f)
    return d


@pytest.fixture
def cell_root(tmp_path):
    """One cell, three tasks: an interrupted trial then a complete one, a miss, unreached."""
    root = str(tmp_path / "claude_webbench_sonnet5")
    cell = os.path.join(root, "baseline", "demo_s0")
    _run(cell, _unreached(instance="t1", usage_incomplete=True,
                          cost_effective_tokens=70.0),
         stamp="20260915T000000Z")
    _run(cell, _srow(instance="t1", cost_effective_tokens=100.0), stamp="20260916T000000Z")
    _run(cell, _miss(instance="t2", cost_effective_tokens=200.0), stamp="20260916T000010Z",
         idx=1)
    _run(cell, _unreached(instance="t3"), stamp="20260916T000020Z", idx=2)
    return root


def _run_main(argv):
    mod = _agg()
    old = sys.argv
    sys.argv = ["aggregate.py"] + argv
    try:
        mod.main()
    finally:
        sys.argv = old


def _summary(root):
    with open(os.path.join(root, "index", "summary_by_cell.csv")) as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 1, rows
    return rows[0]


def test_the_summary_separates_the_valid_series_from_everything_spent(cell_root):
    _run_main([cell_root])
    s = _summary(cell_root)

    assert s["n_tasks"] == "3", "the compared trajectory is one row per task"
    assert s["n_unreached"] == "1"
    assert s["n_reached"] == "2"
    # valid series: the two reached rows that are complete measurements
    assert float(s["sum_effective_tokens_valid"]) == pytest.approx(300.0, rel=1e-6)
    assert s["n_valid"] == "2"
    # total known: the superseded interrupted trial is still money that was spent
    assert float(s["sum_effective_tokens_total_known"]) == pytest.approx(370.0, rel=1e-6)
    assert s["n_trials_total_known"] == "4"
    assert s["n_total_known_incomplete"] == "1", "the interrupted trial is a lower bound"
    # the compared trajectory's own sum, unchanged, and the mean over REACHED tasks only
    assert float(s["sum_effective_tokens"]) == pytest.approx(300.0, rel=1e-6)
    assert float(s["mean_effective_tokens"]) == pytest.approx(150.0, rel=1e-6)


def test_an_unreached_task_is_flagged_in_the_report(cell_root, capsys):
    _run_main([cell_root])
    out = capsys.readouterr().out
    assert "unreached" in out
    assert "not evaluated" in out


def test_a_cell_with_a_relaunch_shows_that_the_report_is_not_the_whole_spend(cell_root,
                                                                           capsys):
    _run_main([cell_root])
    out = capsys.readouterr().out
    assert "total_known" in out
    assert "sum_effective_tokens_total_known" in out


# ---- cumulative snapshots are never summed as deltas -------------------------------------

def _stream(cell, lines):
    """The cell's stream file: one JSON line per task, in stream order."""
    d = os.path.join(cell, "_streams")
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "demo__standalone__stream.jsonl"), "w") as f:
        for line in lines:
            f.write(json.dumps(line) + "\n")


def test_a_cumulative_snapshot_is_a_final_value_and_is_never_summed(tmp_path, capsys):
    """`code_memory.proposer_tokens` counts the SERIES, not the task.

    The mechanism reports its spend as a running total, so the stream line of task i carries
    everything tasks 0..i spent -- summing those lines charges task i's spend once per later
    task. The per-task delta is `optimizer_tokens` on each row, which is what the cost basis
    reads; the snapshot is only ever reported as the series' final figure.
    """
    root = str(tmp_path / "claude_webbench_sonnet5")
    cell = os.path.join(root, "baseline", "demo_s0")
    deltas = {"t0": 10.0, "t1": 15.0, "t2": 15.0}
    cumulative = {"t0": 10.0, "t1": 25.0, "t2": 40.0}
    for i, inst in enumerate(("t0", "t1", "t2")):
        _run(cell, _srow(instance=inst, cost_effective_tokens=100.0,
                         optimizer_tokens=deltas[inst]),
             stamp="20260916T000000Z", idx=i)
    _stream(cell, [{"instance": i, "code_memory": {"proposer_tokens": cumulative[i]}}
                   for i in ("t0", "t1", "t2")])

    snap = _agg().stream_snapshots(cell)
    assert snap["proposer_tokens"] == pytest.approx(40.0), "the LAST value, not 10+25+40"
    assert snap["cumulative"] is True

    _run_main([root])
    out = capsys.readouterr().out
    assert "cumulative" in out, "the report says the figure is a running total"
    with open(os.path.join(root, "index", "all_rows.csv")) as f:
        rows = list(csv.DictReader(f))
    assert sum(float(r["overhead_tokens"]) for r in rows) == pytest.approx(40.0), \
        "the cost basis adds the per-task deltas, never the cumulative snapshots"
