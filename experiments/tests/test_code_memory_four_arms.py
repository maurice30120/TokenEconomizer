"""The four selectable arms of the Code Memory benchmark, and the ONE proposer they share.

Ticket #74 makes the comparison the historical protocol asks for: `baseline`, `inject-only`,
`code-memory-only` and `code-memory-microskills`, launched from the SAME launcher, differing in
nothing but which mechanism is switched on -- same tasks, order, agent, model, budgets and
seeds -- with tool pruning and the loop guard off. The three arms that learn tick at one
common cadence, which is the plugin's own `microskills_propose_every` knob set to the
historical five, and the combined arm proposes through the product's ONE `SharedProposer`
instead of paying two proposers.

What is pinned here, at the entry points the benchmark itself uses (the arm registry the
driver maps a name onto, and the launcher's planner):

  * the four arms exist, and differ ONLY in activation (plus the `manual4` mode label
    injection carries) -- an arm that also moved a budget would not be an ablation;
  * every learning arm ticks at the same cadence, from ONE constant, and that cadence is the
    historical five (the plugin's knob, still configurable; the deviation from the plugin's
    own default of 3 is recorded in experiments/README.md);
  * tool pruning and the loop guard are inert in all four, so `baseline` really is naive;
  * the launcher can select the four together, and refuses a Code Memory arm on the lane that
    cannot deliver it instead of planning cells that cannot run.
"""
import importlib.util
import json
import os
import pathlib

import pytest

from te_bench.facade import Economizer

# The series these tests drive, and the stand-ins it needs (see bench_series).
from bench_series import (MATH, SeriesRunner, code_memory_candidate,  # noqa: E402
                          native_candidate, run_series)


def _reply(*candidates):
    """The proposer's answer: the candidates it was given, and nothing else."""
    return json.dumps({"extractors": [], "facts": list(candidates)})

_REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


RX = _load("_run_experiment_four_arms", os.path.join(_REPO, "scripts", "run_experiment.py"))
SP = _load("_sweep_plan_four_arms", os.path.join(_REPO, "scripts", "sweep_plan.py"))

FOUR = ("baseline", "inject-only", "code-memory-only", "code-memory-microskills")
LEARNING = ("inject-only", "code-memory-only", "code-memory-microskills")


def _active(cfg):
    return {name for name in ("injection", "tooling", "spiral", "code_memory")
            if getattr(cfg, name).enabled}


# ---- criterion 1: four arms, one difference ---------------------------------------------
def test_the_four_arms_are_the_registrys_own_and_in_comparison_order():
    """The preset the launcher resolves is the registry's, not a copy of it: a name that does
    not resolve would plan a cell the driver refuses at `--arm`."""
    assert RX.FOUR_ARMS == FOUR
    assert RX.LEARNING_ARMS == LEARNING
    for name in FOUR:
        assert name in RX.ARMS, name


def test_the_four_arms_activate_exactly_what_their_names_say():
    active = {name: _active(RX.ARMS[name].cfg()) for name in FOUR}
    assert active == {"baseline": set(),
                      "inject-only": {"injection"},
                      "code-memory-only": {"code_memory"},
                      "code-memory-microskills": {"injection", "code_memory"}}


def test_the_four_arms_differ_only_in_activation():
    """Same tasks, order, agent, model, budgets and seeds is not a wish: it is the arms'
    CONFIG being equal everywhere the activation flags are not. A Code Memory arm that also
    retuned the Code Memory allowance, or a combined arm that moved injection's parameters,
    would measure two differences at once."""
    base = RX.ARMS["baseline"].cfg()
    inject = RX.ARMS["inject-only"].cfg()
    code_memory = RX.ARMS["code-memory-only"].cfg()
    combined = RX.ARMS["code-memory-microskills"].cfg()

    # the combined arm is `code-memory-only` plus `inject-only`, exactly
    assert combined.injection == inject.injection
    assert combined.code_memory == code_memory.code_memory
    # Code Memory's allowance is the plugin's native one, identical in both Code Memory arms
    assert (code_memory.code_memory.max_cards, code_memory.code_memory.max_tokens) == (4, 300)
    # no arm owns a harness environment overlay, so the agent/model/effort a caller passes
    # is the one every arm runs at
    assert all(RX.ARMS[name].env == {} for name in FOUR)
    assert all(RX.ARMS[name].scaffold is None for name in FOUR)
    # the mode label aggregates recover from the run-dir name is injection's, and only its
    assert {name: RX.ARMS[name].mode for name in FOUR} == {
        "baseline": "standalone", "inject-only": "manual4",
        "code-memory-only": "standalone", "code-memory-microskills": "manual4"}


def test_the_four_arms_leave_toolpruning_and_the_loop_guard_off():
    """A baseline that pruned tools or ran the guard would not be the historical naive cell,
    and the Code Memory arms would carry two mechanisms they do not name."""
    inert = (RX.ARMS["baseline"].cfg().tooling, RX.ARMS["baseline"].cfg().spiral)
    for name in FOUR:
        cfg = RX.ARMS[name].cfg()
        assert cfg.tooling == inert[0], name
        assert cfg.spiral == inert[1], name
        assert not cfg.tooling.enabled and not cfg.spiral.enabled, name


# ---- criterion 2: one cadence, the historical five --------------------------------------
def test_every_learning_arm_ticks_at_the_same_cadence():
    """The plugin has ONE proposer cadence (`microskills_propose_every`); the benchmark's
    arms must not tick at two. One constant, read by both settings dicts."""
    from te_bench import mechanism_arms as MA

    assert MA.PROPOSE_EVERY == 5, "the historical benchmark cadence"
    assert MA.INJECT["propose_every"] == MA.PROPOSE_EVERY
    assert MA.CODE_MEMORY["propose_every"] == MA.PROPOSE_EVERY
    for name in LEARNING:
        cfg = RX.ARMS[name].cfg()
        if cfg.injection.enabled:
            assert cfg.injection.propose_every == MA.PROPOSE_EVERY, name
        if cfg.code_memory.enabled:
            assert cfg.code_memory.propose_every == MA.PROPOSE_EVERY, name


def test_a_real_proposal_event_happens_on_the_cadences_task(tmp_path):
    """`propose_every` is only a number until a tick fires. The plugin's gate is
    `now - last_propose >= PROPOSE_EVERY`, and its first proposal therefore comes one task
    early. Driven through the SAME checkout's distiller rather than restated here, so an arm
    whose cadence never reached the proposer is caught."""
    from fixtures import write_claude_transcript
    from tokeneconomizer.microskills import distiller as _distiller

    calls = []

    def runner(prompt, model="agent"):
        calls.append(prompt)
        return '{"extractors": [], "facts": []}', 7.0

    before = _distiller.PROPOSE_EVERY
    _distiller.PROPOSE_EVERY = RX.ARMS["code-memory-only"].cfg().code_memory.propose_every
    try:
        d = _distiller.Distiller("pydata/xarray", runner=runner)
        for task in range(1, 11):
            run_dir = tmp_path / f"run{task}"
            run_dir.mkdir()
            transcript = str(run_dir / "transcript.jsonl")
            write_claude_transcript(transcript, [("bash", {"command": "pytest -q"}, "1 passed")])
            d.update(transcript, iid=f"task-{task}", resolved=True)
        # one tick per five tasks, the first one on the fourth (one early, as the plugin
        # documents): 4 and 9 of a ten-task stream
        assert len(calls) == 2, len(calls)
        assert (d.now, d.last_propose) == (10, 9)
    finally:
        _distiller.PROPOSE_EVERY = before


# ---- criterion 1 (launcher): the four are selectable, and refusals are early ------------
def test_the_launcher_resolves_the_four_arm_preset():
    assert SP.resolve_arms("webbench", ["four-arms"]) == list(FOUR)
    assert SP.resolve_arms("webbench", ["baseline"]) == ["baseline"]


def test_a_code_memory_arm_can_be_planned_on_both_lanes():
    """`te_harness.swebench` relays the hook out of the container (#154/#155), so planning a
    Code Memory cell there no longer enumerates runs the driver refuses. Whether the lane MAY run
    is the qualification matrix's answer, and an agent with no Code Memory host adapter is
    refused by the driver itself, before the first paid task."""
    assert SP.resolve_arms("swebench", ["code-memory-only"]) == ["code-memory-only"]
    assert SP.resolve_arms("swebench", ["four-arms"]) == list(FOUR)
    assert SP.resolve_arms("webbench", ["four-arms"]) == list(FOUR)


def test_the_combined_arm_proposes_once_for_both_kinds(tmp_path):
    """The plugin proposes native Facts and Code Memory in ONE call. The combined arm did it in
    two -- one proposer per mechanism -- and paid two cadences. Driven through the facade, the
    series must make ONE call, and that call must produce both kinds."""
    replies = [json.dumps({"extractors": [], "facts": [
        native_candidate(["calculator-1", "calculator-2"]),
        code_memory_candidate("calculator-1/0.0")]})]
    _econ, runner, rows, _cell = run_series(tmp_path, "code-memory-microskills", replies)

    # four tasks, one cadence of five: exactly one tick, and so exactly one call
    assert len(runner.calls) == 1, len(runner.calls)
    assert [r["paid"] for r in rows] == [0.0, 0.0, 0.0, 7.0]
    # one call carried both contexts: the native one and Code Memory's, as the product builds them
    prompt = runner.calls[0]
    assert "One proposer call produces two distinct kinds of candidates." in prompt
    assert "Native Fact context" in prompt and "Code Memory context" in prompt
    assert "Mine repository-specific Code Memory" in prompt
    # and both kinds were admitted, from that single reply
    shared = rows[-1]["srow"]["shared_proposer"]
    assert shared["called"] is True and shared["failed"] is False
    assert shared["counts"]["native"]["proposed"] == 1
    assert shared["counts"]["native"]["admitted"] == 1
    assert shared["counts"]["code_memory"]["proposed"] == 1
    assert shared["counts"]["code_memory"]["admitted"] == 1
    # the learned state is real: both the manual and the stock hold their entry
    from tokeneconomizer.code_memory.stage import CodeMemory
    from tokeneconomizer.microskills.distiller import Distiller
    cell = str(_cell)
    assert [f.claim for f in Distiller.load("web-bench/calculator", cell).facts.values()] == [
        "the suite runs before an edit"]
    stock = CodeMemory.load(_econ.code_memory.series, cell)
    assert [f.claim for f in stock.facts.values()] == ["mul multiplies two numbers"]


def test_the_shared_call_is_counted_once_and_never_as_free(tmp_path):
    """Criterion 3's cheap half: no extra call, no fictional split. The single call is charged
    to the task's `optimizer_tokens` -- the field the cost basis sums -- and the Code Memory side
    says where it went instead of reporting a zero that a report could read as free."""
    replies = [json.dumps({"extractors": [], "facts": [
        native_candidate(["calculator-1", "calculator-2"]),
        code_memory_candidate("calculator-1/0.0")]})]
    _econ, runner, rows, _cell = run_series(tmp_path, "code-memory-microskills", replies)

    assert len(runner.calls) == 1
    assert rows[-1]["row"]["optimizer_tokens"] == 7.0, "the one call, charged once"
    assert sum(r["row"]["optimizer_tokens"] for r in rows) == 7.0, "never twice"
    shared = rows[-1]["srow"]["shared_proposer"]
    assert shared["tokens"] == 7.0 and shared["charged_to"] == "optimizer_tokens"
    code_memory_row = rows[-1]["srow"]["code_memory"]
    assert code_memory_row["proposer_tokens"] == 0.0, (
        "the Code Memory stage made no call of its own: its own spend is 0, and the shared "
        "cost is named rather than copied here")
    assert code_memory_row["shared_proposer"] == {"charged_to": "optimizer_tokens"}, (
        "the Code Memory row names WHERE the shared cost is counted instead of copying the "
        "number: no second attribution, and no zero a report could read as free")


def test_a_failed_shared_call_is_reported_not_recorded_as_a_free_one(tmp_path):
    """The product's native error handling skips a tick whose side call raised. The benchmark
    must not turn that into a zero cost: the row says the call failed and that its cost is
    unknown, and the cadence still advances so the series does not retry every task."""
    class _Failing(SeriesRunner):
        def optimizer_call(self, prompt, model="agent"):
            self.calls.append(prompt)
            raise RuntimeError("the CLI answered nothing")

    runner = _Failing(tmp_path, [])
    cfg = RX.ARMS["code-memory-microskills"].cfg()
    cell = tmp_path / "code-memory-microskills" / "calculator_s0"
    econ = Economizer(cfg, agent="claude", repo="web-bench/calculator",
                      results_root=str(cell), fresh=True, runner=runner)
    rows = []
    for i in range(4):
        task = {"instance_id": f"calculator-{i + 1}", "_index": i}
        injected = econ.injection_prefix(task)
        kwargs = econ.run_kwargs(task)
        run_dir = str(tmp_path / "runs" / task["instance_id"])
        row, saved = runner.run_task(task, arm="code-memory-microskills", injected=injected,
                                    exclude_tools=[], run_dir_path=run_dir, **kwargs)
        srow = {"resolved": row.get("resolved")}
        paid, _reason = econ.after_task(task, row, saved, srow)
        assert paid == 0
        rows.append(srow)

    assert len(runner.calls) == 1, "one tick, not one per task"
    shared = rows[-1]["shared_proposer"]
    assert shared["called"] is False and shared["failed"] is True
    assert shared["tokens"] is None, "an unavailable cost is signalled, never assumed zero"
    assert rows[-1]["code_memory"]["proposer_tokens"] == 0.0


def test_the_combined_arm_folds_code_memory_before_the_one_tick(tmp_path):
    """The one call can only propose Code Memory the fold has already absorbed: the combined
    arm folds Code Memory first and then lets the micro-skills fold make the call, exactly as
    the plugin's fold order does. A tick made before the fold would propose on a digest that
    does not yet hold the task it is about."""
    replies = [json.dumps({"extractors": [], "facts": [
        code_memory_candidate("calculator-1/0.0")]})]
    econ, runner, rows, _cell = run_series(tmp_path, "code-memory-microskills", replies)
    assert len(runner.calls) == 1
    # the Code Memory context of the single call shows the sessions that had folded by then
    from fixtures import code_memory_digest
    view = code_memory_digest(runner.calls[0])
    # one digest session per task, in stream order, tagged with the task it folded
    assert [s["id"].split("/")[0] for s in view["sessions"]] == [
        f"calculator-{n}" for n in (1, 2, 3, 4)]
    assert rows[-1]["srow"]["code_memory"]["facts"] == 1


# =========================================================================================
# criterion 5: what the mechanisms expose to the existing reports
# =========================================================================================
def _reply(*candidates):
    return json.dumps({"extractors": [], "facts": list(candidates)})


def test_the_code_memory_row_reports_proposals_admissions_and_refusals(tmp_path):
    """A report can say what a proposer cycle DID: how many candidates it submitted, how many
    admission took, and what it refused them for. The product already keeps the reasons
    (`CodeMemoryDistiller.rejected`); the row was not carrying them."""
    replies = [_reply(code_memory_candidate("calculator-1/0.0"),
                      code_memory_candidate("calculator-9/0.0", ident=None) if False
                      else dict(code_memory_candidate("calculator-9/0.0"), id="future",
                                claim="something no task has read yet"))]
    _econ, _runner, rows, _cell = run_series(tmp_path, "code-memory-only", replies)

    ledger = rows[-1]["srow"]["code_memory"]["ledger"]
    assert ledger["per_task"]["proposals"] == 2
    assert ledger["per_task"]["admitted"] == 1
    assert ledger["per_task"]["refusals"] == {"out-of-digest": 1}
    # one tick in the series, so the cumulative figure is the same cycle's
    assert ledger["cumulative"]["proposals"] == 2
    assert ledger["cumulative"]["admitted"] == 1
    assert ledger["cumulative"]["refusals"] == {"out-of-digest": 1}
    # a task with no tick declares nothing rather than repeating the last cycle's numbers
    assert rows[0]["srow"]["code_memory"]["ledger"]["per_task"]["proposals"] == 0


def test_the_ledger_separates_the_task_from_the_series(tmp_path):
    """The historical `proposer_tokens` is a RUNNING TOTAL, so summing it across a stream's
    lines double-counts. The ledger states both bases side by side, and the per-task figures
    of a nine-task stream add up to the series figure exactly."""
    replies = [_reply(code_memory_candidate("calculator-1/0.0")),
               _reply(dict(code_memory_candidate("calculator-1/0.0"), id="second",
                           claim="add sums two numbers",
                           sources=[{"ref": "calculator-2/0.0", "symbol": "mul"}],
                           injection="add() sums the two numbers it is given"))]
    _econ, runner, rows, _cell = run_series(tmp_path, "code-memory-only", replies, tasks=9)

    # the cadence of five ticks on the fourth and the ninth task
    assert [i + 1 for i, r in enumerate(rows) if r["paid"]] == [4, 9]
    per_task = [r["srow"]["code_memory"]["ledger"]["per_task"] for r in rows]
    assert [p["proposals"] for p in per_task] == [0, 0, 0, 1, 0, 0, 0, 0, 1]
    last = rows[-1]["srow"]["code_memory"]["ledger"]["cumulative"]
    assert last["proposals"] == sum(p["proposals"] for p in per_task) == 2
    assert last["admitted"] == sum(p["admitted"] for p in per_task) == 2
    # the per-task proposer figure is the row's own cost, and it is what the series total is
    assert [p["proposer_tokens"] for p in per_task] == [r["paid"] for r in rows]
    assert rows[-1]["srow"]["code_memory"]["proposer_tokens"] == 14.0
    assert last["proposer_tokens"] == 14.0


def test_effective_injections_and_their_tokens_are_reported(tmp_path):
    """A card that was DELIVERED, and what it cost in context: the row counts the blocks the
    agent was actually given, not the proposals that could have been."""
    replies = [_reply(code_memory_candidate("calculator-1/0.0"))]
    _econ, runner, rows, cell = run_series(tmp_path, "code-memory-only", replies, tasks=5)

    # task 5 reads the covered file, after the tick admitted the Code Memory
    block = runner.tasks[-1][3][0]
    assert "mul() multiplies the two numbers it is given" in block
    per_task = rows[-1]["srow"]["code_memory"]["ledger"]["per_task"]
    assert per_task["cards"] == 1
    assert per_task["injected_tokens"] == (len(block) + 3) // 4
    assert rows[-1]["srow"]["code_memory"]["ledger"]["cumulative"]["cards"] == 1
    # the delivered text is the product's own selection over the series' stock
    from tokeneconomizer.code_memory.stage import CodeMemory
    stock = CodeMemory.load(_econrun_series(cell), cell)
    checkout = runner.tasks[-1][1]
    stock.workspace = str(checkout)
    from tokeneconomizer.code_memory import mentions as _mentions
    from te_bench.code_memory_stage import HarnessCall
    call = HarnessCall("Read", {"file_path": str(checkout / "src" / "math.js")}, MATH)
    named = _mentions.named_files(call, call.payload, stock.nameable(),
                                  cwd=str(checkout), root=str(checkout))
    assert stock.selection(mentions=named, max_facts=4, max_tokens=300)[0] == block


def _econrun_series(cell):
    """The series key a cell root holds, as the stage computes it."""
    from tokeneconomizer.code_memory.stage import workspace_id
    return workspace_id("web-bench/calculator", str(cell))


def test_validity_is_stated_per_task_only_when_there_is_something_to_say(tmp_path):
    """A task whose fold succeeded says nothing about validity: `invalid` and `skipped` mean
    something went wrong with THAT task, and a carried-over value would accuse a healthy one.
    The ledger is stated for every task, at zero when nothing happened."""
    # two tasks, so the cadence of five fires no cycle at all: a task's ledger then states
    # zeros rather than whatever the last cycle happened to propose
    _econ, _runner, rows, _cell = run_series(tmp_path, "code-memory-only", [_reply()], tasks=2)
    for r in rows:
        code_memory = r["srow"]["code_memory"]
        assert "skipped" not in code_memory and "invalid" not in code_memory
        assert code_memory["ledger"]["per_task"] == {
            "proposals": 0, "admitted": 0, "refusals": {}, "cards": 0,
            "injected_tokens": 0, "proposer_tokens": 0.0}


def test_the_combined_arms_ledger_reports_what_the_shared_tick_admitted(tmp_path):
    """The Code Memory row is re-snapshotted after the ONE call, so it states the entries that
    tick admitted -- the stock read before the call would report an empty series. And the two
    cost bases stay distinct: this stage's own spend is 0, the shared tick's is the one
    charged to `optimizer_tokens`."""
    replies = [_reply(code_memory_candidate("calculator-1/0.0"))]
    _econ, runner, rows, _cell = run_series(tmp_path, "code-memory-microskills", replies)

    assert len(runner.calls) == 1
    code_memory = rows[-1]["srow"]["code_memory"]
    assert code_memory["facts"] == 1
    assert code_memory["ledger"]["per_task"]["admitted"] == 1
    assert code_memory["ledger"]["per_task"]["proposer_tokens"] == 0.0
    assert code_memory["ledger"]["cumulative"]["admitted"] == 1
    assert code_memory["proposer_tokens"] == 0.0
    assert rows[-1]["srow"]["shared_proposer"]["tokens"] == 7.0
    # exactly one cost figure for the tick, on the basis the reports sum
    assert sum(r["row"]["optimizer_tokens"] for r in rows) == 7.0
