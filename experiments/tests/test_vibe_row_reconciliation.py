"""A Vibe benchmark row reconciles to the dollars its campaign published.

The December 6 2026 replay is the only Vibe Web-Bench series this repository can re-price
without spending anything: its 42 `row.json` files and its two stream files are recorded in
`fixtures/vibe-20261206-rows.jsonl` (provenance in the README beside it) and re-aggregated
here, offline.

Two seams are exercised, because they are the two ways a figure reaches a reader:

  * `collect()` + `summarize()` -- what `compare_arms.py` and the launchers read, and the only
    place a row's own tariff becomes a dollar estimate;
  * `main()` -> `index/all_rows.csv` + `index/summary_by_cell.csv` -- what an evaluator opens.

The tripwire is the figure, not the shape: `0.477627 USD` for baseline and `0.485642 USD` for
Code Memory-only (`0.006829` of it the proposer). The historical rows are evidence: a test that
moves one of these numbers has to be wrong, never the row. Where the suite needs an INVALID
trial (a killed rollout, a re-run task) it synthesizes one instead of editing the fixture.

`0.477627`/`0.485642` are the figures #93 and #101 quote for the campaign (the published
`index/summary_by_cell.csv` of `3068d6e`); they are literals here, not recomputed from the
script under test.
"""
import csv
import importlib.util
import json
import os
import sys
from pathlib import Path

import pytest

_HERE = Path(__file__).resolve().parent
_EXPERIMENTS = _HERE.parent
_FIXTURE = _HERE / "fixtures" / "vibe-20261206-rows.jsonl"

# The campaign's arms, model and figure. Named once so a typo cannot silently weaken a test.
BASELINE = ("baseline", "calculator", "0")
CODE_MEMORY_ONLY = ("code-memory-only", "calculator", "0")
MODEL = "deepseek-v4-1-flash-1017"
BASELINE_AGENT_USD = 0.477627
CODE_MEMORY_AGENT_USD = 0.478813
CODE_MEMORY_PROPOSER_USD = 0.006829
CODE_MEMORY_TOTAL_USD = 0.485642
# The proposer's four calls (tasks 3, 8, 13, 18), in effective tokens: the per-task deltas the
# rows carry AND the running total the series' stream lines end on.
PROPOSER_TOKENS = 22763.613


def _aggregate():
    """`scripts/aggregate.py`, loaded the way every sibling script loads it."""
    spec = importlib.util.spec_from_file_location(
        "_vibe_row_reconciliation_aggregate", _EXPERIMENTS / "scripts" / "aggregate.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def materialize(dest):
    """Write the recorded tree under `dest` and return it (the fixture's only job)."""
    dest = Path(dest)
    for line in _FIXTURE.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        recorded = json.loads(line)
        path = dest / recorded["path"]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(recorded["text"], encoding="utf-8")
    return dest


def published(tree):
    """Run `aggregate.py` over `tree` and return both index CSVs, keyed for lookup."""
    aggregate = _aggregate()
    old = sys.argv
    sys.argv = ["aggregate.py", str(tree)]
    try:
        aggregate.main()
    finally:
        sys.argv = old
    with open(os.path.join(str(tree), "index", "all_rows.csv"), encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    with open(os.path.join(str(tree), "index", "summary_by_cell.csv"), encoding="utf-8") as f:
        cells = {(r["arm"], r["repo"], r["seed"]): r for r in csv.DictReader(f)}
    return rows, cells


@pytest.fixture(scope="module")
def december_six(tmp_path_factory):
    """The December 6 tree, materialized once: it is read, never written in place."""
    return materialize(tmp_path_factory.mktemp("december-six") / "vibe_webbench")


def _synthetic_row(instance, usd, **kw):
    """A Vibe row priced from its own tariff, with the usage a priced row must carry."""
    row = {"instance": instance, "repo": "calculator", "seed": 0, "agent": "vibe",
           "model": MODEL, "resolved": True, "num_turns": 3, "tokens_total": 1300,
           "input_tokens": 100, "output_tokens": 200,
           "cache_read_input_tokens": 1000, "cache_creation_input_tokens": 0,
           "api_cost_estimate": {"usd": usd, "basis": "mistral_standard_api_reference",
                                 "model": MODEL,
                                 "rates_per_million": {"input": 0.3, "cache_read": 0.007,
                                                       "output": 1.2},
                                 "source": "https://docs.mistral.ai/inference/pricing",
                                 "verified_on": "2026-12-06"}}
    row.update(kw)
    return row


def _write_run(root, arm, stamp, instance, **kw):
    run = Path(root) / arm / "calculator_s0" / f"{stamp}__{instance}__vibe__standalone"
    run.mkdir(parents=True, exist_ok=True)
    row = _synthetic_row(instance, **kw)
    row["run_dir"] = str(run)
    (run / "row.json").write_text(json.dumps(row), encoding="utf-8")
    return run


def test_the_recorded_tree_is_the_forty_two_rows_of_the_sixth_of_december(december_six):
    """The fixture has to BE the campaign: two arms of 21 tasks, one Vibe model each."""
    aggregate = _aggregate()
    assert aggregate.discover_arms(str(december_six)) == ["baseline", "code-memory-only"]
    rows = aggregate.collect(str(december_six), ["baseline", "code-memory-only"])
    assert len(rows) == 42
    assert {r["arm"] for r in rows} == {"baseline", "code-memory-only"}
    assert {r["agent"] for r in rows} == {"vibe"}
    assert {r["model"] for r in rows} == {MODEL}
    # Every task was reached, graded and measured, so this tree has no absence to explain and
    # its two cost bases coincide -- which the pin below then proves on the dollars.
    assert not [r for r in rows if r["unreached"] or r["not_graded"] or r["usage_incomplete"]]


def test_the_recorded_campaign_admitted_no_code_memory(december_six):
    """The one recorded Code Memory stock in this tree is EMPTY, and that is a limitation to state.

    CLAUDE.md asks that a change to what the plugin learns or decides be checked against recorded
    sessions, not only against unit tests. The recorded sessions this repository holds are the
    December 6 2026 replay -- 42 rows and two streams, its transcripts out of git by design -- and
    its Code Memory arm records exactly what the exclusion of #220 would act on: 21 tasks, 388
    tool calls, and not one admitted entry, injectable entry or injected card, the proposer having
    been called on empty counts (#93). So the test-code exclusion has NO recorded session to be
    checked against, and its coverage is the synthetic fixtures of
    `tests/test_code_memory_test_code.py`, which the page beside it must not present as a replay.

    This test is the tripwire on that sentence rather than a claim about the product: the day a
    recorded stock holding an entry appears here, it fails, and the exclusion has to be exercised
    on it.
    """
    stream = (december_six / "code-memory-only" / "calculator_s0" / "_streams"
              / "calculator__standalone__stream.jsonl")
    tasks = [json.loads(line)["code_memory"] for line in
             stream.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(tasks) == 21
    assert {task["facts"] for task in tasks} == {0}
    assert {task["injectable"] for task in tasks} == {0}
    assert {task["cards_injected"] for task in tasks} == {0}
    assert {task["stale_facts"] for task in tasks} == {0}
    # The calls the hook did answer, and the cumulative ledger's own zeros: a card injected, an
    # entry admitted or a refusal recorded would all break the sentence above.
    assert tasks[-1]["after_tool_calls"] == 388
    assert tasks[-1]["ledger"]["cumulative"]["admitted"] == 0
    assert tasks[-1]["ledger"]["cumulative"]["cards"] == 0
    assert {tuple(sorted(task["ledger"]["cumulative"]["refusals"])) for task in tasks} == {()}


def test_the_two_arms_reaggregate_to_the_published_dollars(december_six):
    """0.477627 USD and 0.485642 USD, to the last published digit, from the recorded rows."""
    aggregate = _aggregate()
    rows = aggregate.collect(str(december_six), ["baseline", "code-memory-only"])
    summary = aggregate.summarize(rows)

    baseline = summary[BASELINE]
    assert (baseline["n"], baseline["n_valid"]) == (21, 21)
    assert baseline["api_cost"] == pytest.approx(BASELINE_AGENT_USD, abs=5e-7)
    assert baseline["api_overhead"] == pytest.approx(0.0, abs=0.0), \
        "baseline pays no proposer, so nothing may be charged to it"

    code_memory = summary[CODE_MEMORY_ONLY]
    assert (code_memory["n"], code_memory["n_valid"]) == (21, 21)
    assert code_memory["api_cost"] == pytest.approx(CODE_MEMORY_AGENT_USD, abs=5e-7)
    assert code_memory["api_overhead"] == pytest.approx(CODE_MEMORY_PROPOSER_USD, abs=5e-7)
    assert (code_memory["api_cost"] + code_memory["api_overhead"]) == pytest.approx(
        CODE_MEMORY_TOTAL_USD, abs=5e-7)


def test_the_proposer_charge_is_the_rows_deltas_and_the_series_final_counter(december_six):
    """The proposer's dollars have two independent sources, and they have to agree.

    `optimizer_tokens` on a row is the PER-TASK delta the cost basis charges; the series'
    stream line carries a RUNNING total, which is the same spend counted once. Charging the
    stream's figure per task (or summing the stream lines) would bill the series several times
    over, so the row deltas are what `summarize()` adds and the stream value only proves it.
    """
    aggregate = _aggregate()
    rows = aggregate.collect(str(december_six), ["code-memory-only"])
    # `overhead_tokens` is rounded to a tenth of a token per row, so four rows drift by up to
    # 0.2 from the unrounded spend; anything bigger is a second charge, not a rounding.
    per_task = sum(float(r["overhead_tokens"]) for r in rows if r["arm"] == "code-memory-only")
    assert per_task == pytest.approx(PROPOSER_TOKENS, abs=0.2)

    # It is four paid calls, one every fifth task, not one per task.
    charged = [(r["instance"], r["overhead_tokens"]) for r in rows if r["overhead_tokens"]]
    assert sorted(charged) == [("task-13", 5674.7), ("task-18", 5704.7),
                               ("task-3", 5720.7), ("task-8", 5663.7)]

    cell = os.path.join(str(december_six), "code-memory-only", "calculator_s0")
    assert aggregate.stream_snapshots(cell)["proposer_tokens"] == pytest.approx(
        PROPOSER_TOKENS, abs=1e-3), \
        "the stream's final counter is the same spend the rows carry as deltas"


def test_a_published_row_carries_every_field_a_reader_needs(december_six):
    """Any one row of the index answers 'what did this task cost, and on what basis?'."""
    rows, cells = published(december_six)
    assert len(rows) == 42
    row = next(r for r in rows if r["arm"] == "code-memory-only" and r["instance"] == "task-3")
    for field in ("agent", "model", "wall_clock_s", "tokens_total", "input_tokens",
                  "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens",
                  "effective_tokens", "overhead_tokens", "cost_effective_tokens"):
        assert row[field] != "", field
    assert row["agent"] == "vibe" and row["model"] == MODEL
    # The two dollars are read apart and only then added, so a proposer charge can never hide
    # inside the agent's figure.
    assert float(row["api_estimated_cost_usd"]) > 0
    assert float(row["api_estimated_overhead_usd"]) > 0
    assert float(row["api_estimated_total_usd"]) == pytest.approx(
        float(row["api_estimated_cost_usd"]) + float(row["api_estimated_overhead_usd"]))

    # The cell keeps what was MEASURED apart from what was SPENT, on both cost bases.
    code_memory = cells[CODE_MEMORY_ONLY]
    assert float(code_memory["sum_api_estimated_cost_usd"]) == pytest.approx(
        CODE_MEMORY_AGENT_USD, abs=5e-7)
    assert float(code_memory["sum_api_estimated_total_usd"]) == pytest.approx(
        CODE_MEMORY_TOTAL_USD, abs=5e-7)
    # This tree has 21 valid rows and no superseded trial, so both bases hold the same dollars
    # -- the campaign's published figure -- and the split cannot move it.
    for column in ("sum_api_estimated_cost_usd", "sum_api_estimated_cost_usd_valid",
                   "sum_api_estimated_cost_usd_total_known"):
        assert float(code_memory[column]) == pytest.approx(CODE_MEMORY_AGENT_USD, abs=5e-7), column
    for column in ("sum_api_estimated_total_usd", "sum_api_estimated_total_usd_valid",
                   "sum_api_estimated_total_usd_total_known"):
        assert float(code_memory[column]) == pytest.approx(CODE_MEMORY_TOTAL_USD, abs=5e-7), column
    assert code_memory["n_api_estimated_valid"] == "21"
    assert code_memory["n_api_estimated_total_known"] == "21"


def test_the_summary_keeps_valid_series_dollars_apart_from_total_known_spend(tmp_path):
    """A re-run task and a killed rollout cost real dollars that no valid series may claim.

    Worked example, priced by hand from the synthetic rows written below:

      * task-0 ran twice: the newest run estimated 0.001 USD, the superseded one 0.0005;
      * task-1 was killed before its usage arrived: 0.002 USD, a LOWER BOUND, and 1000
        proposer-equivalent tokens at the model's 0.3 USD/1M input rate = 0.0003 USD.

    The compared trajectory is task-0 (newest) + task-1 = 0.003; the VALID SERIES is task-0
    alone = 0.001; the TOTAL KNOWN SPEND is all three trials = 0.0035 (0.0003 of it proposer).
    """
    _write_run(tmp_path, "code-memory-only", "20261206T010000Z", "task-0", usd=0.001)
    _write_run(tmp_path, "code-memory-only", "20261206T000000Z", "task-0", usd=0.0005)
    _write_run(tmp_path, "code-memory-only", "20261206T020000Z", "task-1", usd=0.002,
               optimizer_tokens=1000, usage_incomplete=True,
               usage_incomplete_reason="killed_before_terminal_usage")

    aggregate = _aggregate()
    trials = aggregate._rows_on_disk(str(tmp_path), ["code-memory-only"])
    rows = aggregate._public(aggregate._compared(trials, announce=False))
    cell = aggregate.summarize(rows)[("code-memory-only", "calculator", "0")]
    known = aggregate.total_known(trials)[("code-memory-only", "calculator", "0")]

    assert (cell["n"], cell["n_valid"]) == (2, 1)
    assert cell["api_cost"] == pytest.approx(0.003)
    assert cell["api_valid_cost"] == pytest.approx(0.001)
    assert cell["api_valid_overhead"] == pytest.approx(0.0)
    assert (known["n"], known["incomplete"]) == (3, 1)
    assert known["api"] == pytest.approx(0.0035)
    assert known["api_overhead"] == pytest.approx(0.0003)
    assert known["api"] > cell["api_valid_cost"], \
        "a relaunch and a killed rollout are spend no valid series may absorb"
