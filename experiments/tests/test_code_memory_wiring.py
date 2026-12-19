"""Code Memory on the historical harness: the three arms, the real cycle, live delivery.

Ticket #29 wires Code Memory into `experiments/` WITHOUT a campaign and without a second
harness: the arms are registered beside the historical ones, the facade drives the real
`tokeneconomizer.code_memory` cycle, and the block reaches the conversation after a tool call
that names a file or symbol it covers -- never as a task prefix.

What these tests pin, in this order:
  * the two Code Memory arms differ from `baseline` only in the mechanisms they switch on;
  * a task is a conversation: nothing is delivered before a tool call, and the block a call
    brings is the one the PREVIOUS tasks taught (inter-task state, one series);
  * a series' state is its own: another arm or seed directory starts empty;
  * the proofs are checked against the revision the agent sees, so a stale one is not given,
    and a task the series has not run proves nothing;
  * a lane that cannot deliver is refused instead of filed as a Code Memory result;
  * an arm without Code Memory builds no stage and records nothing new;
  * a finished task's line is in the stream file, ledger and all, before the next one runs.
"""
import importlib.util
import io
import json
import os
import re
import sys
from contextlib import redirect_stdout
from unittest.mock import patch

import pytest

from te_bench.arms import ARMS
from te_bench.facade import Economizer
from tokeneconomizer.code_memory.stage import CODE_MEMORY_HEADER

_EXPERIMENTS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _active(cfg):
    """The mechanisms this config switches on, by their stage's own `enabled`."""
    return {name for name in ("injection", "tooling", "spiral", "code_memory")
            if getattr(cfg, name).enabled}


# ---- the arms ---------------------------------------------------------------------------
def test_the_code_memory_arms_differ_from_the_baseline_only_in_their_mechanisms():
    """`code-memory-only` is `baseline` plus Code Memory, and `code-memory-microskills` is
    `code-memory-only` plus the micro-skills arm's own settings -- unretuned, because an arm
    that moved two things at once could not attribute a difference to either."""
    base, only = ARMS["baseline"].cfg(), ARMS["code-memory-only"].cfg()
    both = ARMS["code-memory-microskills"].cfg()
    assert _active(base) == set()
    assert _active(only) == {"code_memory"}
    assert _active(both) == {"code_memory", "injection"}
    # toolprune and loopguard stay off in all three: no extra factor enters the comparison
    for cfg in (base, only, both):
        assert cfg.tooling.enabled is False and cfg.spiral.enabled is False
    # apart from the mechanisms, the arms are the same configuration
    assert only.injection == base.injection and only.tooling == base.tooling
    assert both.code_memory == only.code_memory, "Code Memory's parameters must not differ"
    assert both.injection == ARMS["inject-only"].cfg().injection


# ---- the facade ----------------------------------------------------------------------------
# The cadence these tests need is the one that makes the paid tick land on the task they say it
# does. It is stated HERE, not read from the arm: the arms' own cadence is one number shared by
# all three learning arms (ticket #74), pinned in `test_code_memory_four_arms.py`, and reading it
# here would turn every assertion below into a statement about the cadence instead of the wiring.
WIRING_PROPOSE_EVERY = 3


def _cfg(arm_name):
    """The arm's config at this module's own cadence (see WIRING_PROPOSE_EVERY)."""
    cfg = ARMS[arm_name].cfg()
    cfg.code_memory.propose_every = WIRING_PROPOSE_EVERY
    if cfg.injection.enabled:
        cfg.injection.propose_every = WIRING_PROPOSE_EVERY
    return cfg


def _economizer(cfg, results_root, *, agent="claude", repo="pydata/xarray", fresh=True,
                runner=None):
    return Economizer(cfg, agent=agent, repo=repo, results_root=str(results_root),
                      fresh=fresh, runner=runner or _runner([]))


def _runner(candidates, calls=None):
    """The between-task optimizer: it answers with `candidates` as Code Memory proposals, and
    records each prompt it was asked (one entry per paid tick)."""
    def call(prompt, model="agent"):
        if calls is not None:
            calls.append(prompt)
        return json.dumps({"extractors": [], "facts": candidates}), 7.0
    return call


def test_code_memory_rides_a_tool_call_and_never_the_task_prefix(tmp_path):
    """Code Memory's delivery rule survives the wiring: nothing before a tool call, and a call
    that names nothing it covers brings nothing either. The facade offers the runner one hook
    per task; the prefix micro-skills use stays empty."""
    econ = _economizer(_cfg("code-memory-only"), tmp_path / "code-memory-only" / "xarray_s0")
    task = {"instance_id": "pydata__xarray-1"}
    assert econ.injection_prefix(task) == ""
    hook = econ.run_kwargs(task)["code_memory_after_tool"]
    assert hook("Read", {"file_path": "core/concat.py"}, "observed\n",
                workspace=str(tmp_path)) == ""


# ---- one series: learned after a task, given to the next -------------------------------
CONCAT = '''"""Concatenate arrays."""
import itertools


def concat(arrays, dim=0):
    """Join arrays along an existing dimension."""
    return list(itertools.chain.from_iterable(arrays))


def _merge_dims(first, second):
    return first + second
'''


def _checkout(root):
    """The revision a series' tasks run against: one file, with one symbol in it."""
    path = root / "xarray" / "core" / "concat.py"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(CONCAT)
    return path


def _task_run(run_dir, checkout, name="xarray/core/concat.py", command="pytest",
              output="1 passed"):
    """A finished task as Claude Code logs one: a real user message, a complete read of
    `name`, then a test run. The read is what the digest retains, and the file it was
    observed from is what its proof is verified against."""
    content = (checkout / name).read_text()
    path = str(checkout / name)
    lines = len(content.splitlines())
    events = [
        {"type": "user", "timestamp": "2026-12-02T10:00:00.000Z",
         "message": {"role": "user", "content": [{"type": "text",
                                                       "text": f"fix {name}"}]}},
        {"type": "assistant", "message": {"content": [
            {"type": "tool_use", "id": "r0", "name": "Read",
             "input": {"file_path": path}}]}},
        {"type": "user", "message": {"content": [
            {"type": "tool_result", "tool_use_id": "r0", "content": content}]},
         "toolUseResult": {"type": "text", "file": {
             "filePath": path, "content": content, "startLine": 1,
             "numLines": lines, "totalLines": lines}}},
        {"type": "assistant", "message": {"content": [
            {"type": "tool_use", "id": "sh", "name": "Bash",
             "input": {"command": command}}]}},
        {"type": "user", "message": {"content": [
            {"type": "tool_result", "tool_use_id": "sh", "content": output}]}},
    ]
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "transcript.jsonl").write_text(
        "\n".join(json.dumps(event) for event in events))
    return str(run_dir)


def _candidate(ref, symbol="concat"):
    """A Code Memory a proposer can admit on one observed read."""
    return {"id": "concat-joins",
            "claim": "concat joins the arrays it is given along one dimension",
            "injection": "concat() joins the arrays it is given along one dimension",
            "sources": [{"ref": ref, "symbol": symbol}],
            "detector": {"scope": "pytest", "confirm": "passed"}}


def _fold(econ, series, checkout, task_id, run_dir):
    """One task, in the order the driver runs it: prefix, launch kwargs, then the hook."""
    task = {"instance_id": task_id}
    econ.injection_prefix(task)
    econ.run_kwargs(task)
    srow = {"resolved": True}
    row = {"code_memory_workspace": str(checkout)}
    paid, reason = econ.after_task(task, row, _task_run(run_dir, checkout), srow)
    return paid, reason, srow


def test_a_later_task_is_given_what_this_series_learned(tmp_path):
    """The whole journey through the facade: tasks 1-2 are folded, the proposer ticks on the
    second one and admits a Code Memory on task 1's own read, and task 3's tool call -- naming
    the covered symbol, then the covered file -- is given it AFTER that call. A call that
    names nothing it covers brings nothing, and a card is not given twice in one
    conversation."""
    checkout = tmp_path / "checkout"
    _checkout(checkout)
    series = tmp_path / "code-memory-only" / "xarray_s0"
    prompts = []
    econ = _economizer(_cfg("code-memory-only"), series,
                       runner=_runner([_candidate("pydata__xarray-1/0.0")], prompts))
    folds = [_fold(econ, series, checkout, f"pydata__xarray-{i}", tmp_path / f"run{i}")
             for i in (1, 2)]
    assert [paid for paid, _reason, _srow in folds] == [0, 7.0], (
        "the tick is the second task's, and its cost lands on that task")
    assert folds[-1][1] == "code_memory"
    learned = folds[-1][2]["code_memory"]
    assert learned["facts"] == 1 and learned["injectable"] == 1
    assert learned["proposer_tokens"] == 7.0 and learned["workspace"] == str(checkout)
    # the series' state is where the plugin keeps it, under its own root
    state = os.path.join(str(series), "code_memory_state")
    assert os.path.isdir(state) and os.listdir(state)

    task = {"instance_id": "pydata__xarray-3"}
    hook = econ.run_kwargs(task)["code_memory_after_tool"]
    assert hook("Bash", {"command": "git status"}, "clean\n",
                workspace=str(checkout)) == ""
    # a symbol mention alone: the file is named nowhere in this call
    symbol_block = hook("Bash", {"command": "grep -rn 'def concat' xarray/core/merge.py"},
                        "", workspace=str(checkout))
    assert "concat() joins the arrays" in symbol_block
    assert symbol_block.startswith(CODE_MEMORY_HEADER)
    # one conversation's allowance: the card is not given again
    assert hook("Bash", {"command": "sed -n 1,20p xarray/core/concat.py"}, "",
                workspace=str(checkout)) == ""

    paid, reason, srow = _fold(econ, series, checkout, "pydata__xarray-4", tmp_path / "run4")
    assert paid == 0 and srow["code_memory"]["cards_injected"] == 1
    # a fresh conversation starts with the whole allowance and is given the card again
    hook = econ.run_kwargs({"instance_id": "pydata__xarray-5"})["code_memory_after_tool"]
    assert "concat() joins the arrays" in hook(
        "Bash", {"command": "cat xarray/core/concat.py"}, "", workspace=str(checkout))


def test_another_arm_or_seed_cannot_see_this_series_state(tmp_path):
    """A series is repository/project x agent/model x arm x seed, and its state is the cell
    the driver hands the facade: another arm, or another seed of the same arm, starts empty.
    The same series resumed (`fresh=False`) finds what it learned."""
    checkout = tmp_path / "checkout"
    _checkout(checkout)
    cfg = _cfg("code-memory-only")
    series = tmp_path / "code-memory-only" / "xarray_s0"
    learn = _economizer(cfg, series, runner=_runner([_candidate("pydata__xarray-1/0.0")]))
    for i in (1, 2):
        _fold(learn, series, checkout, f"pydata__xarray-{i}", tmp_path / f"run{i}")

    def _nothing(candidate_arm, cell):
        # resumed, not fresh: a state keyed too widely (by repository alone, say) would be
        # read back here and delivered
        other = _economizer(candidate_arm, cell, fresh=False,
                            runner=_runner([_candidate("pydata__xarray-1/0.0")]))
        hook = other.run_kwargs({"instance_id": "pydata__xarray-9"})["code_memory_after_tool"]
        return hook("Bash", {"command": "cat xarray/core/concat.py"}, "",
                    workspace=str(checkout))

    assert _nothing(_cfg("code-memory-microskills"),
                    tmp_path / "code-memory-microskills" / "xarray_s0") == ""
    assert _nothing(cfg, tmp_path / "code-memory-only" / "xarray_s1") == ""

    resumed = _economizer(cfg, series, fresh=False)
    hook = resumed.run_kwargs({"instance_id": "pydata__xarray-9"})["code_memory_after_tool"]
    assert "concat() joins the arrays" in hook(
        "Bash", {"command": "cat xarray/core/concat.py"}, "", workspace=str(checkout))


def test_a_code_memory_whose_proof_no_longer_holds_is_not_given(tmp_path):
    """Proofs are checked against the revision the agent sees, at delivery time. The card is
    given while the file is the one that was observed; once the file changes under it, the
    same call brings nothing and the row counts the stale entry."""
    checkout = tmp_path / "checkout"
    path = _checkout(checkout)
    cfg = _cfg("code-memory-only")
    series = tmp_path / "code-memory-only" / "xarray_s0"
    econ = _economizer(cfg, series, runner=_runner([_candidate("pydata__xarray-1/0.0")]))
    for i in (1, 2):
        _fold(econ, series, checkout, f"pydata__xarray-{i}", tmp_path / f"run{i}")
    call = ("Bash", {"command": "cat xarray/core/concat.py"}, "")
    given = econ.run_kwargs({"instance_id": "pydata__xarray-3"})["code_memory_after_tool"]
    assert "concat() joins the arrays" in given(*call, workspace=str(checkout))

    # the agent now sees a revision the observation no longer describes
    path.write_text(CONCAT.replace("list(itertools.chain.from_iterable(arrays))",
                                   "list(arrays)"))
    stale = econ.run_kwargs({"instance_id": "pydata__xarray-4"})["code_memory_after_tool"]
    assert stale(*call, workspace=str(checkout)) == ""
    srow = {"resolved": True}
    econ.after_task({"instance_id": "pydata__xarray-4"},
                    {"code_memory_workspace": str(checkout)}, str(tmp_path / "run4"), srow)
    assert srow["code_memory"]["stale_facts"] == 1


def test_a_proof_from_a_task_the_series_has_not_run_yet_proves_nothing(tmp_path):
    """A series learns from the tasks it folded, in stream order. A candidate citing a task
    that has not run (a future one, or a reference patch turned into a citation) resolves
    against no retained observation, so it is refused and nothing is delivered."""
    checkout = tmp_path / "checkout"
    _checkout(checkout)
    series = tmp_path / "code-memory-only" / "xarray_s0"
    econ = _economizer(_cfg("code-memory-only"), series,
                       runner=_runner([_candidate("pydata__xarray-7/0.0")]))
    for i in (1, 2):
        _paid, _reason, srow = _fold(econ, series, checkout, f"pydata__xarray-{i}",
                                     tmp_path / f"run{i}")
    assert srow["code_memory"]["facts"] == 0
    hook = econ.run_kwargs({"instance_id": "pydata__xarray-3"})["code_memory_after_tool"]
    assert hook("Bash", {"command": "cat xarray/core/concat.py"}, "",
                workspace=str(checkout)) == ""


# ---- a lane that cannot deliver is refused, not filed as a Code Memory result -------------
def test_an_arm_on_a_host_without_a_verified_channel_is_refused(tmp_path):
    """Code Memory is documented for Claude Code, Copilot and Pi. A Codex arm has no channel
    the plugin verifies, so it is refused instead of producing rows that read as Code Memory
    cells with nothing injected."""
    with pytest.raises(RuntimeError, match="documented for claude, pi, copilot"):
        _economizer(_cfg("code-memory-only"), tmp_path / "cell", agent="codex")


def _driver():
    """`scripts/run_experiment.py` as a module, as tests/test_sweep_arms.py loads it."""
    path = os.path.join(_EXPERIMENTS, "scripts", "run_experiment.py")
    spec = importlib.util.spec_from_file_location("_run_experiment_code_memory", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_launcher_has_nothing_left_to_select():
    """Code Memory is symbols only (#192), so there is no representation for a run to name: the
    config object an arm builds carries no such field, and the launcher publishes no flag that
    could set one. A campaign's cells are therefore the same pipeline by construction, which is
    what makes them comparable -- and a flag that silently did nothing would be worse than none."""
    from tokeneconomizer.config import CodeMemoryConfig
    driver = _driver()
    assert not hasattr(CodeMemoryConfig(), "variant")
    assert not [name for name in dir(driver) if "variant" in name]
    with patch.object(sys, "argv", ["run_experiment.py", "--help"]):
        with pytest.raises(SystemExit), redirect_stdout(io.StringIO()) as printed:
            driver.main()
    flags = printed.getvalue()
    # No option names one: the launcher's help may discuss the stock's own variant, a different
    # mechanism that shares the word, but it offers no flag to select a representation.
    assert not re.findall(r"--[a-z-]*variant[a-z-]*", flags)
    assert "--code-memory-trust-header" in flags      # the launcher's other Code Memory flag stays


def test_the_driver_refuses_a_runner_that_cannot_deliver_the_hook():
    """The hook rides in `run_kwargs`, so a runner that only takes `**run_kwargs` would
    swallow it and run as a baseline wearing the arm's name."""
    driver = _driver()

    class SwallowingRunner:
        def run_task(self, task, *, arm, injected, exclude_tools, run_dir_path, **run_kwargs):
            return {}, run_dir_path

    with pytest.raises(SystemExit, match="code_memory_after_tool"):
        driver.require_code_memory_channel(SwallowingRunner(), "my_harness:make_runner")
    # the offline stub takes it explicitly, which is what makes the arms runnable offline
    driver.require_code_memory_channel(driver.StubRunner("claude"), "stub")


def test_the_offline_stub_runner_calls_the_hook_the_driver_hands_it(tmp_path):
    """The one runner that runs offline delivers the hook, so the arms exercise the channel
    end to end through the real driver (--runner stub) instead of only in unit tests."""
    seen = []

    def hook(tool, args, output, *, workspace=None, ok=True):
        seen.append((tool, args, workspace, ok))
        return ""

    runner = _driver().StubRunner("claude")
    row, _run_dir = runner.run_task({"instance_id": "x", "_index": 0}, arm="code-memory-only",
                                    injected="", exclude_tools=[],
                                    run_dir_path=str(tmp_path / "run"),
                                    code_memory_after_tool=hook)
    # the file its synthetic transcript reads, named with no checkout: the call is made and
    # injects nothing, which proves the channel rather than a delivery
    assert seen == [("Read", {"file_path": "setup.py"}, None, True)]
    assert row["code_memory_after_tool_calls"] == 1


# ---- Code Memory off changes nothing ------------------------------------------------------
def test_a_historical_arm_builds_no_code_memory_stage_and_records_nothing(tmp_path):
    """The wiring is inert for every arm that existed before it: no stage, no hook in the
    launcher's kwargs, and no field on the stream row -- so a stored cell re-run today is
    the same cell it was."""
    econ = _economizer(ARMS["baseline"].cfg(), tmp_path / "baseline" / "xarray_s0")
    assert econ.code_memory is None
    task = {"instance_id": "pydata__xarray-1"}
    assert "code_memory_after_tool" not in econ.run_kwargs(task)
    srow = {"resolved": True}
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    assert econ.after_task(task, {}, str(run_dir), srow) == (0, None)
    assert "code_memory" not in srow


# ---- the artifacts stay what the aggregator reads ---------------------------------------
def test_a_code_memory_cell_keeps_the_results_format_the_aggregator_reads(tmp_path):
    """The arms go through the real driver and the real aggregator, offline: a Code Memory
    cell writes the same `row.json` / `transcript.jsonl` / stream layout every other arm
    writes, plus its own `code_memory_config`, and the index pairs it like any other arm."""
    import subprocess
    import sys

    tasks = tmp_path / "tasks.json"
    tasks.write_text(json.dumps([
        {"instance_id": "xarray-1", "problem_statement": "fix", "repo": "pydata/xarray"},
        {"instance_id": "xarray-2", "problem_statement": "fix", "repo": "pydata/xarray"}]))
    results = tmp_path / "results"
    for arm in ("baseline", "code-memory-only"):
        done = subprocess.run(
            [sys.executable, os.path.join(_EXPERIMENTS, "scripts", "run_experiment.py"),
             "--arm", arm, "--agent", "claude", "--repo", "pydata/xarray", "--seed", "0",
             "--adapter", "swebench", "--tasks-file", str(tasks),
             "--results-root", str(results), "--runner", "stub", "--fresh"],
            cwd=_EXPERIMENTS, capture_output=True, text=True, timeout=300)
        assert done.returncode == 0, done.stderr[-2000:]

    rows = sorted(results.glob("code-memory-only/xarray_s0/*/row.json"))
    assert len(rows) == 2
    row = json.loads(rows[-1].read_text())
    # the arm's own cadence, as the registry states it (one number for all three learning
    # arms: ticket #74) -- what the row records is what the run used
    # ... including the representation it folded under (A unless the run named another), so a
    # cell's row says which A/B/C it is
    assert row["code_memory_config"] == {"enabled": True, "max_cards": 4, "max_tokens": 300,
                                       "propose_every": ARMS["code-memory-only"].cfg()
                                       .code_memory.propose_every,
                                       "novelty": True}
    assert row["code_memory_after_tool_calls"] == 1
    assert (rows[-1].parent / "transcript.jsonl").is_file()
    (stream,) = (results / "code-memory-only" / "xarray_s0" / "_streams").glob("*.jsonl")
    # the driver hands the ledger from the stage to the line: the stub proposes nothing, so
    # the figures are zeros, but the shape a report reads must be there
    line = json.loads(stream.read_text().splitlines()[0])
    assert set(line["code_memory"]["ledger"]["per_task"]) == {
        "proposals", "admitted", "refusals", "cards", "injected_tokens", "proposer_tokens"}
    # the historical arm's row carries nothing this wiring added
    base = json.loads(sorted(results.glob("baseline/xarray_s0/*/row.json"))[-1].read_text())
    assert not [key for key in base if "code_memory" in key]

    agg = subprocess.run(
        [sys.executable, os.path.join(_EXPERIMENTS, "scripts", "aggregate.py"), str(results)],
        cwd=_EXPERIMENTS, capture_output=True, text=True, timeout=300)
    assert agg.returncode == 0, agg.stderr[-2000:]
    by_cell = (results / "index" / "summary_by_cell.csv").read_text()
    assert "code-memory-only,xarray,0" in by_cell and "baseline,xarray,0" in by_cell


# ---- the stream keeps what the cell measured, even when the cell ends --------------------
def test_a_finished_tasks_ledger_is_in_the_stream_file_without_closing_it(tmp_path):
    """The per-task ledger rides the STREAM row (README), and the driver keeps that file open
    for the whole cell. A text file is block-buffered, so a cell that ends without closing it
    keeps nothing it has written -- `row.json` carries no ledger to recover that from.

    That is not hypothetical: the 2026-12-07 Code Memory cell finished 18 tasks and left a
    0-byte stream, and with it the refusal reason it had just measured for the first time.
    A finished task's line must be readable from the file while the writer still holds it.
    """
    per_task = {"proposals": 4, "admitted": 0, "refusals": {"stale-proof": 4}, "cards": 0,
                "injected_tokens": 0, "proposer_tokens": 0.0}
    srow = {"instance": "task-13", "resolved": True,
            "code_memory": {"facts": 0,
                          "ledger": {"per_task": per_task, "cumulative": dict(per_task),
                                     "cumulative_base": "series"}}}
    row = {"input_tokens": 10, "output_tokens": 2, "optimizer_tokens": 0.0}

    stream_path = tmp_path / "stream.jsonl"
    with open(stream_path, "w", encoding="utf-8") as stream:
        _driver().write_stream_line(stream, srow, row)
        # A reader on the same file, while the writer still holds it open and unclosed:
        # exactly what a cell killed at this point leaves behind for the next run.
        with open(stream_path, encoding="utf-8") as reader:
            lines = [json.loads(line) for line in reader if line.strip()]

    assert len(lines) == 1
    # the refusal reason the product named, on the artifact a report reads it from
    assert lines[0]["code_memory"]["ledger"]["per_task"]["refusals"] == {"stale-proof": 4}
    # and the line is still the row it was: the caller's record plus the row's cost fields
    assert lines[0]["instance"] == "task-13" and lines[0]["resolved"] is True
    assert lines[0]["input_tokens"] == 10 and lines[0]["output_tokens"] == 2
