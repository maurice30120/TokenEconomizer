"""An interrupted series must restart clean, and a mixed one must not read as complete.

A Web-Bench series is a *stream*: task i is graded cumulatively on the project the earlier
tasks built, so the rows of one series belong to ONE invocation, in stream order. Two
things break that and both look fine in a row count:

  * a re-run in the SAME cell root (the historical resume: `main_sweep.sh` re-invokes the
    driver with `--fresh` in place, so a partial re-run leaves the newest rows of tasks 0..k
    beside the previous invocation's rows for k+1..n -- a trajectory no single stream ever
    produced), and
  * duplicated lines: the cell's `_streams/*.jsonl` is rewritten per invocation, so it
    describes the LAST invocation only. A compared trajectory longer than that file is
    stitching two of them.

The honest remedy the ticket asks for is a restart into a FRESH series root, with the old
trials kept on disk but outside the compared trajectory. `run_experiment.py --restart` moves
the cell root (its rows AND its Code Memory state) under `<results_root>/_restarts/` before it
runs, and `aggregate.py` refuses to count that archive as an arm.

These tests are offline: synthetic trees, no agent, no dataset.
"""
import csv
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


AGG = _load("_aggregate_series", os.path.join(_REPO, "scripts", "aggregate.py"))
RX = _load("_run_experiment_series", os.path.join(_REPO, "scripts", "run_experiment.py"))


def _row(instance, **kw):
    row = {"instance": instance, "repo": "demo", "seed": 0, "resolved": True,
           "resolved_p1": True, "resolved_p2": True, "webbench_attempts": 1,
           "num_turns": 4, "tokens_total": 100, "model": "claude-sonnet-5",
           "agent": "claude", "cost_usd_vendor": 0.01}
    row.update(kw)
    return row


def _run(cell, stamp, idx, instance, **kw):
    d = os.path.join(cell, f"{stamp}__{idx:03d}__claude__{instance}__"
                           f"baseline__s0__standalone")
    os.makedirs(d, exist_ok=True)
    row = _row(instance, **kw)
    row["run_dir"] = d
    with open(os.path.join(d, "row.json"), "w") as f:
        json.dump(row, f)
    return d


def _stream(cell, lines):
    """The cell's stream file: one JSON line per task the LAST invocation ran."""
    d = os.path.join(cell, "_streams")
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "demo__standalone__stream.jsonl"), "w") as f:
        for line in lines:
            f.write(json.dumps(line) + "\n")


@pytest.fixture
def series(tmp_path):
    """A three-task series that was interrupted after task 1 and re-run in place."""
    root = str(tmp_path / "claude_webbench_sonnet5")
    cell = os.path.join(root, "baseline", "demo_s0")
    _run(cell, "20260915T000000Z", 0, "t0")          # first invocation, tasks 0 and 1
    _run(cell, "20260915T000010Z", 1, "t1")
    _run(cell, "20260915T000020Z", 2, "t2")          # ... never reached (process killed)
    _run(cell, "20260916T000000Z", 0, "t0", num_turns=9)   # re-run of tasks 0 and 1 only
    _run(cell, "20260916T000010Z", 1, "t1", num_turns=9)
    _stream(cell, [{"instance": "t0", "num_turns": 9}, {"instance": "t1", "num_turns": 9}])
    return root, cell


# ---- what a cell's trajectory actually is ------------------------------------------------

def test_an_in_place_rerun_is_detected_as_a_mixed_trajectory(series):
    """Rows from two invocations, ordered by stream index, do not run forward in time."""
    root, cell = series
    state = AGG.cell_state(cell)

    assert state["rows"] == 5, "every run dir is on disk"
    assert state["compared"] == 3, "one row per task -- the newest wins"
    assert state["superseded"] == 2
    assert state["stream_lines"] == 2, "the stream file describes the LAST invocation only"
    assert any("mixed" in p for p in state["problems"]), state["problems"]


def test_a_duplicated_stream_line_is_a_problem(tmp_path):
    """A stream file with the same task twice cannot describe a sequential stream."""
    cell = os.path.join(str(tmp_path / "tree"), "baseline", "demo_s0")
    _run(cell, "20260916T000000Z", 0, "t0")
    _run(cell, "20260916T000010Z", 1, "t1")
    _stream(cell, [{"instance": "t0"}, {"instance": "t0"}, {"instance": "t1"}])

    state = AGG.cell_state(cell)
    assert any("duplicated" in p for p in state["problems"]), state["problems"]


def test_a_complete_single_invocation_series_has_no_problems(tmp_path):
    cell = os.path.join(str(tmp_path / "tree"), "baseline", "demo_s0")
    _run(cell, "20260916T000000Z", 0, "t0")
    _run(cell, "20260916T000010Z", 1, "t1")
    _stream(cell, [{"instance": "t0"}, {"instance": "t1"}])

    state = AGG.cell_state(cell)
    assert state["problems"] == []
    assert (state["rows"], state["compared"], state["stream_lines"]) == (2, 2, 2)


def test_cell_state_is_readable_from_the_command_line_for_the_launcher(series):
    """`main_sweep.sh` decides on this line; it must be cheap and machine-readable."""
    _root, cell = series
    mod = AGG
    old = sys.argv
    sys.argv = ["aggregate.py", "--cell-state", cell]
    try:
        mod.main()
    finally:
        sys.argv = old


def test_an_unreached_task_does_not_make_a_series_incomplete(tmp_path):
    """The stream legitimately stops: the driver still writes a row for every task."""
    cell = os.path.join(str(tmp_path / "tree"), "baseline", "demo_s0")
    _run(cell, "20260916T000000Z", 0, "t0")
    _run(cell, "20260916T000010Z", 1, "t1", resolved=False, resolved_p1=None,
         resolved_p2=None, webbench_attempts=0, unreached=True, stream_broken=True,
         tokens_total=0)
    _stream(cell, [{"instance": "t0", "num_turns": 4}, {"instance": "t1", "num_turns": 0}])

    state = AGG.cell_state(cell)
    assert state["problems"] == []
    assert (state["rows"], state["compared"]) == (2, 2)


# ---- restarting an interrupted series ---------------------------------------------------

def _summary(root):
    with open(os.path.join(root, "index", "summary_by_cell.csv")) as f:
        return list(csv.DictReader(f))


def test_restart_moves_the_cell_root_aside_so_the_trajectory_is_only_the_new_run(series):
    root, cell = series
    archived = RX.restart_cell(cell, root)

    assert archived and os.path.isdir(archived), archived
    assert "20260915T000000Z__000__claude__t0__baseline__s0__standalone" in os.listdir(
        archived), "every old trial is kept"
    assert not glob_rows(cell), "the series root the new run writes is empty"

    # the new run: a complete three-task invocation in the now-empty cell
    for idx, inst in enumerate(("t0", "t1", "t2")):
        _run(cell, "20260917T000000Z", idx, inst)
    _stream(cell, [{"instance": i} for i in ("t0", "t1", "t2")])

    state = AGG.cell_state(cell)
    assert state["problems"] == [], state["problems"]
    assert (state["rows"], state["superseded"]) == (3, 0)

    # the archive is NOT an arm: the tree still holds exactly one
    assert AGG.discover_arms(root) == ["baseline"]


def glob_rows(cell):
    found = []
    for dirpath, _dirs, files in os.walk(cell):
        found += [os.path.join(dirpath, f) for f in files if f == "row.json"]
    return found


def test_restart_also_takes_the_series_code_memory_state_with_it(series):
    """The series state lives in the cell root: a restart must start it EMPTY."""
    root, cell = series
    state_dir = os.path.join(cell, "code_memory_state")
    os.makedirs(state_dir, exist_ok=True)
    with open(os.path.join(state_dir, "series.json"), "w") as f:
        json.dump({"facts": {"f1": {}}}, f)

    archived = RX.restart_cell(cell, root)

    assert os.path.isfile(os.path.join(archived, "code_memory_state", "series.json"))
    assert not os.path.exists(os.path.join(cell, "code_memory_state"))


def test_two_interrupted_restarts_keep_both_archives_apart(series):
    """Each restart gets its own root: two relaunches must not overwrite one another."""
    root, cell = series
    first = RX.restart_cell(cell, root)
    _run(cell, "20260917T000000Z", 0, "t0")            # interrupted again
    second = RX.restart_cell(cell, root)

    assert first != second
    assert os.path.isdir(first) and os.path.isdir(second)
    assert glob_rows(first) and glob_rows(second)
    assert not glob_rows(cell)


def test_restart_on_an_empty_cell_is_a_noop(tmp_path):
    """A lane that starts from nothing must not create an empty archive."""
    root = str(tmp_path / "tree")
    cell = os.path.join(root, "baseline", "demo_s0")
    os.makedirs(cell)
    assert RX.restart_cell(cell, root) is None
    assert not os.path.exists(os.path.join(root, "_restarts"))


def test_the_archive_is_outside_the_compared_trajectory(series):
    """`_restarts` holds history, never a cell the index describes.

    Its rows are real `row.json` files one level down, so the arm discovery has to skip
    the archive explicitly -- otherwise every relaunched trial would enter the next
    index as an arm named `_restarts`.
    """
    root, cell = series
    RX.restart_cell(cell, root)
    for idx, inst in enumerate(("t0", "t1", "t2")):
        _run(cell, "20260917T000000Z", idx, inst)
    _stream(cell, [{"instance": i} for i in ("t0", "t1", "t2")])

    mod = AGG
    old = sys.argv
    sys.argv = ["aggregate.py", root]
    try:
        mod.main()
    finally:
        sys.argv = old

    cells = _summary(root)
    assert [(c["arm"], c["n_tasks"]) for c in cells] == [("baseline", "3")]
