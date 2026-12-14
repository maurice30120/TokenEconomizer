"""The free preflight of the short xarray series (#197, spec #174): what it freezes and refuses.

Two claims are under test. The first is the WINDOW: positions 12 to 21 of `pydata/xarray`, in
the manifest's order, the same statements in both arms, seed 0, two arms, the historical
protocol, development mode -- and every one of those read out of the frozen documents rather
than typed here as a source of truth (the ten ids below are the spec's own list, and they are
asserted EQUAL to what the manifest yields; they are never the thing that generates it).

The second is the BUDGET of claims around a preflight that has spent nothing: no task executed,
no image pulled, no model called, execution roots untouched, and a spend estimate whose basis a
reader can recompute from the committed corpus. Everything here is offline and free.
"""
import http.client
import json
import os
import socket
import urllib.request

import pytest

from te_bench import comparative, mechanism_arms
from te_harness import campaign_plan
from te_harness import four_arm_qualification as runner
from te_harness import window_preflight as preflight
from tokeneconomizer.microskills import Distiller
from tokeneconomizer.microskills import distiller as distiller_module

from fixtures import write_claude_transcript

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
COMMITTED = os.path.join(ROOT, "docs", "benchmark", "xarray-window-174")
MANIFEST = os.path.join(ROOT, "docs", "benchmark", "te-workload-136", "manifest.json")
WORKLOAD = os.path.join(ROOT, "experiments", "workloads", "swebench.json")

# Spec #174's own list, verbatim from its "Décisions d'implémentation". It is the EXPECTED
# value of the derivation below, never its input.
SPEC_LIST = [
    "pydata__xarray-6798", "pydata__xarray-6804", "pydata__xarray-6823", "pydata__xarray-6857",
    "pydata__xarray-6882", "pydata__xarray-6889", "pydata__xarray-6938", "pydata__xarray-6971",
    "pydata__xarray-6992", "pydata__xarray-6999",
]


def _committed(name):
    path = os.path.join(COMMITTED, name)
    if not os.path.exists(path):                                   # pragma: no cover
        pytest.skip(f"#197: {path} is not in this checkout (the preflight package is generated "
                    f"by `python -m te_harness.window_preflight`)")
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def _preflight():
    return _committed("preflight.json")


def _manifest():
    with open(MANIFEST, encoding="utf-8") as handle:
        return json.load(handle)


def _workload():
    with open(WORKLOAD, encoding="utf-8") as handle:
        return json.load(handle)


# --- the window, derived from the frozen manifest and asserted against the spec ---------------

def test_the_frozen_window_is_positions_12_to_21_of_the_committed_manifest():
    """The ids are derived twice from committed documents, then compared with the spec's list."""
    from_manifest = [task["instance_id"]
                     for task in _manifest()["sequences"][5]["tasks"]
                     if 12 <= task["position"] <= 21]
    from_workload = _workload()["groups"]["pydata/xarray"][11:21]
    assert from_manifest == from_workload == SPEC_LIST
    # And the selection this package froze is the same ten, in the same order.
    assert _committed("selection.json")["order"] == SPEC_LIST
    assert preflight.freeze()["order"] == SPEC_LIST


def test_the_committed_selection_regenerates_byte_identically():
    """A committed window nobody can regenerate is a window a reader has to trust."""
    genuine = _committed("selection.json")
    assert preflight.render(preflight.freeze()) == preflight.render(genuine)
    assert genuine["positions"] == [12, 21] and genuine["count"] == 10
    assert genuine["repository"] == "pydata/xarray"
    # No timestamp, by construction: a date here would make every regeneration a diff.
    assert not {"date", "generated_at", "timestamp"} & set(genuine)
    assert [task["position"] for task in genuine["tasks"]] == list(range(12, 22))


def test_the_selection_is_the_regeneration_target_and_the_record_is_one_host():
    """Two committed documents, two different claims -- and the package says which is which.

    `selection.json` is derived from the frozen manifest alone: no timestamp and no host fact, so
    it regenerates byte for byte anywhere (`test_the_committed_selection_regenerates_byte_identically`
    is the pin). `preflight.json` cannot, and pretending otherwise would be the claim this test
    exists to stop: it records THIS host -- the Docker version the probe asked, which of the ten
    task images are present, and the roots the preflight wrote under. It is committed anyway
    (a maintainer approves the plan from it), so what is pinned of it is its window, its structure
    and its figures, and its host facts are asserted to be there rather than wished away.
    """
    selection = json.dumps(_committed("selection.json"))
    for host_fact in ("/tmp/te174", "docker", "present", "missing"):
        assert host_fact not in selection, f"{host_fact!r} is a host fact in a regeneration target"
    record = _preflight()
    asked = record["runner_document"]["preflight"]
    assert asked["docker"] and (asked["present"], asked["missing"], asked["required"]) == (0, 10, 10)
    assert record["roots"]["preflight"]["state_root"].startswith("/tmp/te174-preflight")


def test_the_window_pins_one_statement_per_task_for_both_arms():
    """Paired series are only paired if both arms are handed the same statements."""
    window = _preflight()["window"]
    tasks = _preflight()["runner_document"]["cells"]
    held = {task["instance_id"]: task for task in _manifest()["sequences"][5]["tasks"]}
    assert [task["problem_statement_sha256"] for task in window["tasks"]] == [
        held[instance]["problem_statement_sha256"] for instance in SPEC_LIST]
    assert len({task["problem_statement_sha256"] for task in window["tasks"]}) == 10
    # One window, two cells, and each cell's order is the window's own.
    assert [cell["arm"] for cell in tasks] == ["baseline", "code-memory-only"]
    assert [cell["tasks"] for cell in tasks] == [10, 10]
    assert [cell["seed"] for cell in tasks] == [0, 0]


def test_the_preflight_is_a_development_run_of_the_historical_protocol_and_says_so():
    document = _preflight()
    assert document["lane"]["protocol"] == comparative.PROTOCOL == "historical-no-plugin"
    assert document["lane"]["mode"] == "development"
    assert document["runner_document"]["mode"] == "development"
    assert document["runner_document"]["cycles"] == 1
    assert document["runner_document"]["dry_run"] is True
    # The lane is unqualified and not campaign-worthy: development is the only mode it has,
    # so a reader cannot mistake this series for a qualification.
    assert document["lane"]["qualified"] is False
    assert document["lane"]["campaign"] is False


# --- what is asked of the two gates that already exist ----------------------------------------

def test_both_gates_are_the_existing_modules_answers_not_a_second_rule():
    gates = _preflight()["gates"]
    assert gates["lane"]["code"] == "unqualified-lane"
    assert gates["lane"]["development_authorized"] is True
    assert gates["lane"]["qualified"] is False
    # The plan gate is recorded as what a CAMPAIGN would be told, and as not consulted.
    assert gates["campaign_plan"]["consulted"] is False
    fresh = campaign_plan.assess(campaign_plan.load(campaign_plan.PLAN_PATH))
    assert gates["campaign_plan"]["verdict"] == fresh.verdict
    assert gates["campaign_plan"]["codes"] == sorted({finding.code
                                                      for finding in fresh.findings})
    assert fresh.verdict != "approved", "an incomplete plan authorizes nothing"


# --- one conversation per task, an empty per-arm stock, a cadence nobody forces ---------------

def test_the_plan_keeps_one_conversation_per_task_and_an_empty_stock_per_arm():
    protocol = _preflight()["plan"]["protocol"]
    assert protocol["conversations_per_task"] == comparative.CONVERSATIONS_PER_TASK == 1
    assert protocol["retry"]["per_task"] == 1
    assert protocol["stock"]["initial"] == "empty"
    assert protocol["stock"]["persists_between_tasks"] is True
    assert protocol["stock"]["isolated_per_arm"] is True
    assert protocol["stock"]["root_rule"] == "<results-root>/<arm>--development/<repo_tag>_s<seed>/"
    # Nothing in the command could warm the stock or reset it: both would change the series.
    command = _preflight()["plan"]["command"]
    assert "--warm-stock" not in command and "--fresh" not in command


def test_the_proposer_cadence_is_five_and_no_tick_is_forced_or_faked():
    proposer = _preflight()["plan"]["protocol"]["proposer"]
    assert proposer["propose_every"] == mechanism_arms.PROPOSE_EVERY == 5
    # `last_propose` starts at -1, so a cadence of five first fires on the FOURTH finished
    # conversation, then every five: 10 conversations give 2 ticks, at 4 and 9.
    assert proposer["at_conversations"] == [4, 9]
    assert proposer["ticks_expected"] == 2
    assert proposer["ticks_observed"] == 0, "a preflight that ran nothing observed no tick"


def test_the_proposer_ticks_follow_the_code_s_own_counter():
    """`microskills.distiller` ticks on `now - last_propose >= PROPOSE_EVERY`, from -1."""
    assert preflight.proposer_ticks(1, 5) == []
    assert preflight.proposer_ticks(4, 5) == [4]
    assert preflight.proposer_ticks(5, 5) == [4]
    assert preflight.proposer_ticks(10, 5) == [4, 9]
    assert preflight.proposer_ticks(21, 5) == [4, 9, 14, 19]
    assert preflight.proposer_ticks(10, 3) == [2, 5, 8]


def _folded_by_the_product(tmp_path, conversations, every):
    """The conversations at which the PRODUCT's distiller proposes, over `conversations` folds.

    `tokeneconomizer.microskills.distiller` is driven itself -- `CodeMemory` inherits the clock
    from it -- one synthetic finished conversation per fold, and the runner records the clock it
    was asked at. A change to the rule there (`last_propose` starting at 0, the increment moved
    after the test) moves these positions, which is the whole point: the literals above pin this
    module against itself, this pins it against the code whose arithmetic the plan publishes.
    """
    asked, holder = [], {}

    def runner(prompt, model="agent"):
        asked.append(holder["d"].now)          # the clock AFTER the fold, 1-based
        return json.dumps({"extractors": [], "facts": []}), 1.0

    distiller_ = Distiller("acme/widget", runner=runner)
    holder["d"] = distiller_
    saved = distiller_module.PROPOSE_EVERY
    distiller_module.PROPOSE_EVERY = every
    try:
        for index in range(conversations):
            transcript = str(tmp_path / f"t{index}.jsonl")
            write_claude_transcript(transcript, [("bash", {"command": "pytest"}, "1 passed")])
            distiller_.update(transcript, iid=f"w-{index}", resolved=True)
    finally:
        distiller_module.PROPOSE_EVERY = saved
    return asked, distiller_


@pytest.mark.parametrize("conversations,every",
                         [(1, 5), (3, 5), (4, 5), (5, 5), (10, 5), (21, 5), (10, 3)])
def test_the_tick_positions_this_module_predicts_are_the_product_s_own(tmp_path, conversations,
                                                                      every):
    """`proposer_ticks` is a copy of a rule the product owns: the copy is checked against it."""
    asked, folded = _folded_by_the_product(tmp_path, conversations, every)
    assert folded.now == conversations, "one fold, one tick of the product's clock"
    assert asked == preflight.proposer_ticks(conversations, every)
    assert folded.last_propose == (asked[-1] if asked else -1)


def test_the_corpus_the_estimate_is_priced_from_ticks_where_the_rule_says():
    """The committed corpus is a second, independent witness of the same arithmetic.

    Its four non-zero `optimizer_tokens` rows are conversations 4, 9, 14 and 19 of 21 at cadence
    5 -- the positions `proposer_ticks(21, 5)` computes -- and each tick spends on its own row,
    one conversation per task-run, which is what makes the mean a per-TICK volume.
    """
    rows = preflight._corpus_rows()
    spent = [index for index, row in enumerate(rows["code-memory-only"], 1)
             if float(row.get("optimizer_tokens") or 0) > 0]
    assert spent == preflight.proposer_ticks(21, 5)
    assert {row["code_memory_config"]["propose_every"] for row in rows["code-memory-only"]} == {5}


# --- nothing executed, nothing pulled, no root shared ----------------------------------------

def test_the_preflight_marks_no_task_executed_and_leaves_the_execution_roots_alone(tmp_path):
    preflight_state = str(tmp_path / "preflight" / "state")
    preflight_results = str(tmp_path / "preflight" / "results")
    execution_state = str(tmp_path / "execution" / "state")
    execution_results = str(tmp_path / "execution" / "results")
    document = preflight.build(
        preflight_state, preflight_results, execution_state, execution_results,
        probe=type("Probe", (), {"available": lambda self: "test",
                                 "present": lambda self, tag: False})())
    # 1. No task of the series is executed, and each of the ten names its own reason.
    assert document["executed_tasks"] == []
    assert [task["instance_id"] for task in document["series"]] == SPEC_LIST
    assert {task["state"] for task in document["series"]} == {"pending"}
    assert {task["reason"] for task in document["series"]} == {"insufficient_evidence"}
    assert document["verdict"] == "insufficient_evidence"
    assert document["runner_document"]["totals"]["task_cells_executed"] == 0
    assert document["runner_document"]["preflight"]["required"] == 10
    assert document["runner_document"]["preflight"]["missing"] == 10
    # 2. The preflight wrote under its own roots only.
    assert os.path.isdir(os.path.join(preflight_state, "baseline"))
    assert os.path.isdir(os.path.join(preflight_state, "code-memory-only"))
    assert not os.path.exists(execution_state) and not os.path.exists(execution_results)
    assert document["roots"]["execution"] == {"state_root": execution_state,
                                              "results_root": execution_results}
    assert document["roots"]["distinct"] is True


def _refuse_the_network(monkeypatch):
    """Close every way out of this process, so "spends nothing" is checked and not asserted."""
    def refuse(*args, **kwargs):
        raise AssertionError("this path constructed a network client")

    for module, name in ((socket, "socket"), (socket, "create_connection"),
                         (http.client, "HTTPConnection"), (http.client, "HTTPSConnection"),
                         (urllib.request, "urlopen")):
        monkeypatch.setattr(module, name, refuse)


def test_the_preflight_build_cannot_construct_a_paid_client(tmp_path, monkeypatch):
    """`paid_model_calls: 0` is a literal in `build`, so a test that reads it can never fail.

    Here the build path is made unable to spend: every socket raises, and the driver executor --
    the only object in this package that owns a paid lane -- raises if it is constructed at all.
    The record still says 0 calls and 0 USD, and that is a fact about the code path now rather
    than a sentence about it.
    """
    _refuse_the_network(monkeypatch)

    def off_limits(*args, **kwargs):
        raise AssertionError("the preflight constructed a driver executor")

    monkeypatch.setattr(runner, "DriverExecutor", off_limits)
    document = preflight.build(
        str(tmp_path / "preflight" / "state"), str(tmp_path / "preflight" / "results"),
        str(tmp_path / "execution" / "state"), str(tmp_path / "execution" / "results"),
        probe=type("Probe", (), {"available": lambda self: "test",
                                 "present": lambda self, tag: False})())
    assert document["spent"] == {"paid_model_calls": 0, "usd": 0.0}
    assert document["plan"]["spent"] == {"paid_model_calls": 0, "usd": 0.0}
    assert document["runner_document"]["totals"]["task_cells_executed"] == 0
    assert document["executed_tasks"] == []


def test_two_roots_that_share_a_directory_are_refused(tmp_path):
    """#184: until execution state is proven preserved, the preflight may not write there."""
    with pytest.raises(preflight.WindowRefusal) as raised:
        preflight.build(str(tmp_path / "both" / "state"), str(tmp_path / "preflight-results"),
                        str(tmp_path / "both" / "state"), str(tmp_path / "execution-results"),
                        probe=type("Probe", (), {"available": lambda self: "test",
                                                 "present": lambda self, tag: True})())
    assert raised.value.code == "roots-not-distinct"
    with pytest.raises(preflight.WindowRefusal):
        preflight.build(str(tmp_path / "roots" / "state"), str(tmp_path / "roots" / "state"),
                        str(tmp_path / "exec-state"), str(tmp_path / "exec-results"),
                        probe=type("Probe", (), {"available": lambda self: "test",
                                                 "present": lambda self, tag: True})())


# --- the grading profile, and its limits -----------------------------------------------------

def test_the_derived_grading_profile_changes_nothing_inside_this_window():
    grading = _preflight()["grading"]
    assert grading["profile"] == "te277-django7530-grading-v1"
    assert grading["binding"] == "TE_SWEBENCH_GRADING"
    # Computed from the two committed manifests, not from a note about them.
    assert grading["changed_instances"] == ["django__django-7530"]
    assert grading["in_window"] == []
    assert grading["outside_window"] is True
    # ADR 0007's limits travel with the figure.
    assert grading["limits"]["official_comparable_score"] is False
    assert grading["limits"]["is_official_data"] is False
    assert grading["limits"]["is_corrected_official_data"] is False
    assert grading["limits"]["execution_qualified"] is False
    assert [change["field"] for change in grading["changes"]] == ["FAIL_TO_PASS", "PASS_TO_PASS"]


# --- the plan to be approved: model, estimate, cap, nothing spent -----------------------------

def test_the_launch_plan_states_the_model_the_estimate_and_the_cap():
    document = _preflight()
    plan = document["plan"]
    assert plan["model"] == "deepseek-v4-1-flash-1017"
    assert plan["arms"] == ["baseline", "code-memory-only"]
    assert plan["seed"] == 0 and plan["positions"] == [12, 21]
    assert plan["tasks"] == SPEC_LIST
    # 10 tasks x 2 arms, one conversation each, no retry to pay for.
    assert plan["task_runs"] == 20
    estimate = plan["estimate"]
    # The per-task rates are the committed corpus's own means per arm (hand-computed literals,
    # not read back from the code under test).
    assert estimate["agent"]["per_task_usd"] == {"baseline": 0.022744,
                                                 "code-memory-only": 0.022801}
    assert estimate["agent"]["usd"] == 0.45545
    assert estimate["proposer"]["per_tick_tokens"] == 5690.9033
    assert estimate["proposer"]["usd"] == 0.013658
    # The divisor travels with the figure: 4 of the corpus's 21 rows spent anything on the
    # proposer, and those four rows ARE its four ticks (see the cadence tests above). A mean over
    # a different denominator would be a different number, so the denominator is published.
    assert (estimate["proposer"]["tick_rows"], estimate["proposer"]["measured_rows"]) == (4, 21)
    assert "4 of 21" in estimate["proposer"]["basis"]
    assert estimate["usd"] == 0.469108
    assert estimate["order_of_magnitude"] is True
    assert plan["cap"]["amount_usd"] == 5.0
    assert plan["cap"]["amount_usd"] > 5 * estimate["usd"]


def test_the_launch_command_is_the_window_and_spends_nothing_by_itself():
    plan = _preflight()["plan"]
    command = plan["command"]
    assert command[1:3] == ["-m", "te_harness.four_arm_qualification"]
    assert ["--positions", "12-21"] == command[command.index("--positions"):
                                               command.index("--positions") + 2]
    assert "--development" in command
    assert ["--cycles", "1"] == command[command.index("--cycles"):command.index("--cycles") + 2]
    assert ["--model", "deepseek-v4-1-flash-1017"] == command[
        command.index("--model"):command.index("--model") + 2]
    assert command.count("--arm") == 2
    assert command[command.index("--state-root") + 1] == "/tmp/te174-run/state"
    # The preflight itself made no call and bought nothing.
    assert plan["spent"] == {"paid_model_calls": 0, "usd": 0.0}
    assert _preflight()["spent"] == {"paid_model_calls": 0, "usd": 0.0}


def test_the_estimate_is_regenerable_from_the_committed_corpus():
    """A figure a reader cannot recompute is a figure they have to trust."""
    fresh = preflight.spend_estimate(20)
    committed = _preflight()["plan"]["estimate"]
    assert preflight.render(fresh) == preflight.render(committed)
    # And the arithmetic is the arithmetic: task-runs x rate per arm, plus the proposer.
    assert fresh["agent"]["usd"] == round(
        fresh["task_runs_per_arm"] * fresh["agent"]["per_task_usd"]["baseline"]
        + fresh["task_runs_per_arm"] * fresh["agent"]["per_task_usd"]["code-memory-only"], 6)
    assert fresh["usd"] == round(fresh["agent"]["usd"] + fresh["proposer"]["usd"], 6)


def test_the_page_a_maintainer_reads_agrees_with_the_record():
    """The prose and the machine document may not drift: the plan is approved from the page."""
    with open(os.path.join(COMMITTED, "launch-plan.md"), encoding="utf-8") as handle:
        page = handle.read()
    plan = _preflight()["plan"]
    assert plan["model"] in page
    assert "--positions 12-21" in page
    assert "0,469108 USD" in page.split("**Total estimé**")[1]
    assert f"{plan['cap']['amount_usd']:.2f}".replace(".", ",") in page
    for instance_id in SPEC_LIST:
        assert instance_id not in page, "the window is derived, never typed into the page"


def test_the_preflight_record_is_the_window_this_package_froze():
    """The record may not describe a window other than the committed one."""
    assert _preflight()["window"] == _committed("selection.json")
    assert _preflight()["spec"] == 174 and _preflight()["ticket"] == 197
    assert [task["instance_id"] for task in _preflight()["series"]] == SPEC_LIST
    # `--positions` is the runner's own selector: the committed window is what it returns.
    selection = runner.load_selection(MANIFEST, WORKLOAD)
    assert selection.positions("pydata/xarray", 12, 21) == SPEC_LIST
