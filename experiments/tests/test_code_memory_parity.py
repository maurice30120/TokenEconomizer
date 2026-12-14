"""Parity: the benchmark's observable events against the components it claims to reuse.

Ticket #74 asks for a DETERMINISTIC comparison, on the same checkout, between what the
benchmark does and what this repository's own product does -- calls and prompts,
observations and proofs, learned state, order and text of injection, counters and costs,
Code Memory off included. It is the test that keeps the harness from becoming a second
implementation that merely resembles the plugin.

How the comparison is made. Each arm runs a short deterministic series through the facade
(`bench_series`), and the state the series stood at BEFORE a task is snapshotted. The
product is then driven over the SAME saved state, from the SAME transcript, in a copied cell
-- `Distiller.update` for the micro-skills manual, `CodeMemory.update` for the stock,
`SharedProposer` on the distiller for the combined arm -- and the two are compared:

  * the prompt the benchmark's proposer was asked is the product's own prompt for that state
    and that session, byte for byte;
  * the manual delivered before a task is the product's `render()` of the state it starts
    from; the block delivered after a tool call is the product's `selection()` over the
    mentions the product's own detector finds;
  * the learned state is what `CodeMemory.load` reads back, and every entry's proofs verify
    against the tree the read happened in (`verify_proof`);
  * the costs and counters are the product's own figures (`opt_tokens` deltas), not a
    harness-side approximation;
  * `code_memory=off` runs make no call, deliver nothing, write no state and record no
    Code Memory field -- the historical arms are untouched.

What this does NOT claim, deliberately, and what experiments/README.md states: the
historical TRANSPORT differs (the block reaches the agent through each CLI's own hook and a
unix socket, not through the plugin's in-process hook call), and the CADENCE is per TASK
here against the plugin's per SESSION. Parity is of the components and their inputs and
outputs, not of the delivery path.
"""
import json
import os
import shutil

import pytest

from bench_series import MATH, SeriesRunner, code_memory_candidate, native_candidate, run_series
from te_bench.code_memory_stage import HarnessCall
from tokeneconomizer.code_memory import mentions as code_memory_mentions
from tokeneconomizer.code_memory.fold import SharedProposer
from tokeneconomizer.code_memory.proof import verify_proof
from tokeneconomizer.code_memory.stage import CodeMemory, workspace_id
from tokeneconomizer.microskills import distiller as _distiller
from tokeneconomizer.microskills.distiller import Distiller

REPO = "web-bench/calculator"
TASKS = 4                       # the fourth task is the cadence-of-five tick
CADENCE = 5


def _reply(*candidates):
    return json.dumps({"extractors": [], "facts": list(candidates)})


class _Recorder:
    """The paid side call, as the product makes it: it answers and keeps the prompts."""

    def __init__(self, reply):
        self.reply = reply
        self.prompts = []

    def __call__(self, prompt, model="agent"):
        self.prompts.append(prompt)
        return self.reply, 7.0


class _Snapshots:
    """The series root as each task found it, copied aside."""

    def __init__(self, root):
        self.root = root
        self.dirs = {}

    def __call__(self, index, cell):
        if not os.path.isdir(cell) or not os.listdir(cell):
            return
        dest = os.path.join(str(self.root), f"before{index}")
        shutil.copytree(cell, dest)
        self.dirs[index] = dest


def _snapshot(tmp_path, arm, replies, tasks=TASKS):
    snaps = _Snapshots(tmp_path / "snapshots" / arm)
    result = run_series(tmp_path, arm, replies, tasks=tasks, before_task=snaps)
    return result + (snaps,)


def _series_state(cell):
    return workspace_id(REPO, cell)


# ---- Code Memory off: the historical arms are untouched ------------------------------------
def test_a_code_memory_off_arm_makes_no_call_delivers_nothing_and_writes_no_state(tmp_path):
    """`baseline` is the historical naive cell: no proposer, no prefix, no hook, no state.
    Anything the wiring added would show up here as a difference from what the arm was."""
    econ, runner, rows, cell, _snaps = _snapshot(tmp_path, "baseline", [])

    assert econ.code_memory is None and econ.shared is None
    assert runner.calls == []
    for result in rows:
        assert result["injected"] == ""
        assert "code_memory_after_tool" not in econ.run_kwargs(result["task"])
        assert "code_memory" not in result["srow"] and "shared_proposer" not in result["srow"]
        assert result["paid"] == 0
    # no Code Memory state, no captures: the arm leaves the cell as an arm without Code Memory does
    assert not os.path.exists(os.path.join(str(cell), "code_memory_state"))
    assert not os.path.exists(os.path.join(str(cell), "code_memory_captures"))
    # the product agrees: an off config builds nothing and renders nothing
    from te_bench.arms import ARMS
    from tokeneconomizer.microskills import PrefixStage
    assert ARMS["baseline"].cfg().code_memory.enabled is False
    assert PrefixStage(ARMS["baseline"].cfg().injection, REPO, str(cell), True).render() == ""


# ---- inject-only: the product's own manual and prompt ------------------------------------
def test_the_injection_arms_prompt_is_the_products_own_prompt_for_that_state(tmp_path):
    """The call the benchmark made on the tick task is the call this checkout's `Distiller`
    makes on the same saved state and the same transcript: same prompt, byte for byte."""
    _econ, runner, rows, cell, snaps = _snapshot(tmp_path, "inject-only", [_reply()])

    assert len(runner.calls) == 1, "one tick in four tasks at a cadence of five"
    reproduced = _Recorder(_reply())
    previous = _distiller.PROPOSE_EVERY
    _distiller.PROPOSE_EVERY = CADENCE
    try:
        # the state the tick task STARTED from, exactly as the benchmark had it
        distiller = Distiller.load(REPO, snaps.dirs[TASKS - 1])
        distiller.runner = reproduced
        distiller.update(os.path.join(rows[-1]["run_dir"], "transcript.jsonl"),
                         iid=rows[-1]["task"]["instance_id"], resolved=True)
    finally:
        _distiller.PROPOSE_EVERY = previous
    assert reproduced.prompts == runner.calls
    # and the manual it renders is the one the benchmark delivers, task by task
    for index, result in enumerate(rows):
        if index == 0:
            assert result["injected"] == ""
            continue
        state = Distiller.load(REPO, snaps.dirs[index])
        assert result["injected"] == state.render(), index


# ---- code-memory-only: the product's own detection, selection, proofs ---------------------
def test_the_code_memory_arms_prompt_is_the_products_own_code_memory_prompt(tmp_path):
    """The Code Memory prompt the benchmark paid for is the one the same checkout's
    `CodeMemory` builds on the state that task started from."""
    replies = [_reply(code_memory_candidate("calculator-1/0.0"))]
    _econ, runner, rows, cell, snaps = _snapshot(tmp_path, "code-memory-only", replies)

    assert len(runner.calls) == 1
    reproduced = _Recorder(replies[0])
    # The state file is named after the series key, and the key hashes the SERIES ROOT: the
    # copy is loaded under the original key, which is what the product itself would read.
    base = snaps.dirs[TASKS - 1]
    stock = CodeMemory.load(_series_state(cell), base, runner=reproduced)
    stock.workspace = _checkout_of(rows[-1])
    previous = _distiller.PROPOSE_EVERY
    _distiller.PROPOSE_EVERY = CADENCE
    try:
        stock.update(os.path.join(rows[-1]["run_dir"], "transcript.jsonl"),
                     iid=rows[-1]["task"]["instance_id"], resolved=True)
    finally:
        _distiller.PROPOSE_EVERY = previous
    assert reproduced.prompts == runner.calls


def test_the_code_memory_arm_delivers_the_products_own_selection(tmp_path):
    """What a tool call is given is what the product's detector and selection give for the
    same state, the same call and the same revision: the mentions, the ranking, the text."""
    replies = [_reply(code_memory_candidate("calculator-1/0.0"))]
    _econ, runner, rows, cell, _snaps = _snapshot(tmp_path, "code-memory-only", replies,
                                                  tasks=5)

    delivered = runner.tasks[-1][3][0]
    checkout = str(runner.tasks[-1][1])
    stock = CodeMemory.load(_series_state(cell), cell)
    stock.workspace = checkout
    call = HarnessCall("Read", {"file_path": os.path.join(checkout, "src", "math.js")}, MATH)
    named = code_memory_mentions.named_files(call, call.payload, stock.nameable(),
                                           cwd=checkout, root=checkout)
    assert named, "the product's own detector names the file the call read"
    assert stock.selection(mentions=named, max_facts=4, max_tokens=300)[0] == delivered


def test_the_learned_state_is_the_products_own_and_its_proofs_verify(tmp_path):
    """The stock the series ends with is what `CodeMemory.load` reads back, and every entry's
    proofs hold against the tree the read happened in -- the property admission is built on,
    re-checked here rather than assumed."""
    replies = [_reply(code_memory_candidate("calculator-1/0.0"))]
    _econ, _runner, rows, cell, _snaps = _snapshot(tmp_path, "code-memory-only", replies)

    stock = CodeMemory.load(_series_state(cell), cell)
    [fact] = stock.facts.values()
    assert fact.claim == "mul multiplies two numbers"
    first_checkout = str(rows[0]["row"]["code_memory_workspace"])
    assert all(verify_proof(first_checkout, proof) for proof in fact.spec["proof"])
    # the provenance names the file the series' first task read, in that task's tree
    assert [source["path"] for source in fact.spec["provenance"]["sources"]] == ["src/math.js"]
    assert fact.spec["provenance"]["sources"][0]["session"] == "calculator-1"
    # the row agrees with the state, on both bases
    code_memory = rows[-1]["srow"]["code_memory"]
    assert code_memory["facts"] == len(stock.facts) == 1
    assert code_memory["ledger"]["cumulative"]["admitted"] == 1


# ---- code-memory-microskills: the product's own SHARED proposer ----------------------------
def test_the_combined_arms_one_call_is_the_products_shared_proposer(tmp_path):
    """The combined arm's single call must be `code_memory.fold.SharedProposer`'s, not a
    harness-built prompt: the same state, the same transcript and the same product call
    produce the same prompt, and both kinds come back from it."""
    replies = [_reply(native_candidate(["calculator-1", "calculator-2"]),
                      code_memory_candidate("calculator-1/0.0"))]
    _econ, runner, rows, cell, snaps = _snapshot(tmp_path, "code-memory-microskills", replies)

    assert len(runner.calls) == 1
    reproduced = _Recorder(replies[0])
    previous = _distiller.PROPOSE_EVERY
    _distiller.PROPOSE_EVERY = CADENCE
    try:
        base = snaps.dirs[TASKS - 1]
        transcript = os.path.join(rows[-1]["run_dir"], "transcript.jsonl")
        task_id = rows[-1]["task"]["instance_id"]
        native = Distiller.load(REPO, base)
        native.runner = reproduced
        stock = CodeMemory.load(_series_state(cell), base)
        stock.workspace = _checkout_of(rows[-1])
        # the plugin's order, and the harness's: Code Memory folds first (so the digest holds
        # the task the call is about), then the micro-skills fold makes the shared call
        stock.update(transcript, iid=task_id, resolved=True)
        shared = SharedProposer()
        shared.stage, shared.root = stock, base
        native.shared_propose = shared.propose
        native.update(transcript, iid=task_id, resolved=True)
    finally:
        _distiller.PROPOSE_EVERY = previous
    assert reproduced.prompts == runner.calls
    # the product's own tick classified both kinds out of that one answer
    assert shared.counts["native"]["admitted"] == 1
    assert shared.counts["code_memory"]["admitted"] == 1
    # and the benchmark reported the same tick
    reported = rows[-1]["srow"]["shared_proposer"]["counts"]
    assert (reported["native"]["admitted"], reported["code_memory"]["admitted"]) == (1, 1)


# ---- counters and costs, on the basis the reports sum ------------------------------------
def test_every_arms_costs_are_the_products_own_figures(tmp_path):
    """`optimizer_tokens` per task is the product's own `opt_tokens` delta, and the series
    total is the sum of those deltas -- the basis `aggregate.py` costs a row on. Code Memory off
    makes no call, so its cost is a real zero, not an unmeasured one."""
    replies = [_reply(native_candidate(["calculator-1", "calculator-2"]),
                      code_memory_candidate("calculator-1/0.0"))]
    totals = {}
    for arm in ("baseline", "inject-only", "code-memory-only", "code-memory-microskills"):
        _econ, runner, rows, _cell, _snaps = _snapshot(tmp_path, arm, replies)
        assert len(runner.calls) == len([r for r in rows if r["paid"]]), arm
        assert [r["paid"] for r in rows] == [r["row"]["optimizer_tokens"] for r in rows], arm
        totals[arm] = sum(r["row"]["optimizer_tokens"] for r in rows)

    assert totals["baseline"] == 0.0, "no proposer at all"
    assert totals["inject-only"] == 7.0
    assert totals["code-memory-only"] == 7.0
    # ONE call in the combined arm: the two mechanisms do not each pay for the same tick
    assert totals["code-memory-microskills"] == 7.0


def _checkout_of(result):
    """The tree the task ended in, as the runner reported it."""
    return str(result["row"]["code_memory_workspace"])
