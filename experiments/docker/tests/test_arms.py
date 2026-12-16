"""The four arms, their cadences, their deliveries and their costs, attested (#142, design D8).

The Docker-only suite, as #140's and #141's are: never collected by `python -m pytest -q`, and
run through `experiments/scripts/launch/docker_native_smoke.sh`, which fails rather than skips
when a prerequisite is missing.

What this file holds the code to, arm by arm, and every number read back rather than assumed:

* the **effective configuration** the hooks actually read (`te config show`, inside the
  container), including `microskills_propose_every`: the benchmark cadence for the three
  learning arms, the product default untouched for `baseline`;
* **three separate counts** -- tasks, finished conversations and proposer cycles -- from three
  independent records, and the position the one tick really landed on;
* the **delivery** the arm exists to produce: none, Facts through the Injected Block, Relevant
  Code Memory, or both with no second prefix and no second proposer;
* **one learner**: the four host-side double-learning sites of `benchmark.md` §3.4 are off on
  the native path, each named;
* the **cost**, reconciled from the native export and the ledger without double counting, with
  an unknown usage kept unknown and the scripted provider labelled as not a paid measurement.
"""
import copy
import json
import os
import subprocess

import pytest

from te_bench.mechanism_arms import FOUR_ARMS, LEARNING_ARMS, PROPOSE_EVERY
from tokeneconomizer.code_memory.stage import CODE_MEMORY_HEADER

pytestmark = pytest.mark.docker_native

HERE = os.path.dirname(os.path.abspath(__file__))
EXPERIMENTS = os.path.dirname(os.path.dirname(HERE))
RUN_ROOT_ENV = "TE_NATIVE_RUN_ROOT"
DEFAULT_RUN_ROOT = os.path.join(EXPERIMENTS, ".native-runs")

# The plugin's own words for each kind of request, and the two headers the two kinds of
# delivery open with (`microskills.distiller.render`, `code_memory.stage.CODE_MEMORY_HEADER`).
FACT_PROPOSER_MARK = "DURABLE, REPO-SPECIFIC operating manual"
CODE_MEMORY_PROPOSER_MARK = "Mine repository-specific Code Memory"
BLOCK_HEAD = "# repo operating manual"
CODE_MEMORY_HEAD = CODE_MEMORY_HEADER


def _run_root():
    root = os.environ.get(RUN_ROOT_ENV) or DEFAULT_RUN_ROOT
    os.makedirs(root, exist_ok=True)
    return root


@pytest.fixture(scope="module")
def reports(pins, image, docker_bin):
    """The four arms, run once: four Series, real containers, the one scripted scenario.

    Module-scoped because a report is one document: the assertions below read the same four
    attested arms rather than re-running a container per test.
    """
    from te_harness.docker_native import cleanup
    from te_harness.docker_native.arms import Report

    root = os.path.join(_run_root(), f"arms-{os.getpid()}")
    cleanup(root)
    os.makedirs(root, exist_ok=True)
    try:
        report = Report.run(root, pins=pins, image=image, binary=docker_bin,
                            log=lambda *_a, **_k: None)
    finally:
        pass
    assert set(report.document["arms"]) == set(FOUR_ARMS), report.document["arms"].keys()
    return report


def _arm(reports, name):
    return reports.document["arms"][name]


def _texts(text):
    return str(text or "")


# -- the attestation every arm must carry ---------------------------------------------------
def test_every_arm_attests_the_configuration_the_hooks_read(reports):
    """The effective configuration, read back from the container's own `te config show`."""
    for name in FOUR_ARMS:
        arm = _arm(reports, name)
        configuration = arm["configuration"]
        assert configuration["effective"], (name, configuration)
        assert configuration["agree_across_sessions"] is True, (name, configuration)
        for session in arm["trace"]["sessions"]:
            assert session["configuration"], (name, session["label"])
        # The declared settings are the arm's own, and the effective ones match them: an arm
        # cannot report one profile and have run another (`benchmark.md` §3.3's silent
        # substitution).
        for key, value in configuration["declared"].items():
            assert configuration["effective"][key] == value, (name, key, configuration)


def test_the_learning_arms_run_the_benchmark_cadence_and_baseline_keeps_the_product_one(reports):
    """Design D7: 5 for the three learning arms, the product default 3 left alone."""
    from tokeneconomizer.plugin.config import LiveConfig

    for name in LEARNING_ARMS:
        cadence = _arm(reports, name)["configuration"]["cadence"]
        assert cadence["effective"] == PROPOSE_EVERY == 5, (name, cadence)
        assert cadence["overridden_by_arm"] is True, (name, cadence)
        # The number is the arms' one cadence constant, read through this arm's own config --
        # never a literal in the Docker lane (`benchmark.md` §3.1).
        assert cadence["source"].startswith("te_bench.mechanism_arms.PROPOSE_EVERY"), (name,
                                                                                      cadence)
        assert cadence["product_default"] == 3, (name, cadence)
    baseline = _arm(reports, "baseline")["configuration"]
    assert baseline["cadence"]["effective"] == 3, baseline["cadence"]
    assert baseline["cadence"]["effective"] == LiveConfig.microskills_propose_every, \
        baseline["cadence"]
    assert baseline["cadence"]["overridden_by_arm"] is False, baseline["cadence"]
    assert "microskills_propose_every" not in baseline["declared"], baseline["declared"]
    # Nothing lowered a cadence, and no arm carries the host driver's `TE_PROPOSE_EVERY=1`.
    for name in FOUR_ARMS:
        assert _arm(reports, name)["configuration"]["cadence"]["effective"] in (3, 5), name


def test_tasks_conversations_and_cycles_are_three_numbers(reports):
    """AC2: three units counted separately, from three independent records."""
    for name in FOUR_ARMS:
        arm = _arm(reports, name)
        counts = arm["counts"]
        assert counts["tasks"] == len(arm["tasks"]) == 5, (name, counts)
        assert counts["conversations"] == 5, (name, counts)
        assert counts["conversations"] == len(arm["trace"]["sessions"]), (name, counts)
        if name in LEARNING_ARMS:
            assert counts["proposer_cycles"] == 1, (name, counts)
        else:
            assert counts["proposer_cycles"] == 0, (name, counts)
        # Each number names where it came from: a reader can check it, not trust it.
        for key in ("tasks_source", "conversations_source", "cycles_source"):
            assert counts[key], (name, key)


def test_the_tick_lands_where_the_plugin_puts_it_not_where_five_tasks_would(reports):
    """ADR-0006: configuring five does not promise calls on tasks 5, 10 and 15."""
    for name in LEARNING_ARMS:
        cycles = _arm(reports, name)["counts"]
        # One tick, on the fourth finished conversation: `Distiller.update` fires once
        # PROPOSE_EVERY finished sessions exist, and the first is the fourth.
        assert cycles["tick_positions"] == [4], (name, cycles)
        assert 5 not in cycles["tick_positions"], (name, cycles)
        assert "does not promise" in cycles["note"], (name, cycles)


def test_baseline_learns_nothing_and_delivers_nothing(reports):
    """AC3: the baseline arm has no proposer and produces no delivery."""
    arm = _arm(reports, "baseline")
    assert arm["expected_delivery"] == []
    assert arm["delivered"] == {"facts": False, "code_memory": False}, arm["delivered"]
    assert arm["counts"]["proposer_cycles"] == 0, arm["counts"]
    assert arm["delivery"]["facts"]["sessions"] == [], arm["delivery"]["facts"]
    assert arm["delivery"]["code_memory"]["sessions"] == [], arm["delivery"]["code_memory"]
    # Nothing was learned: no injection block, no card, no proposer request.
    assert arm["delivery"]["facts"]["rendered"] == "", arm["delivery"]["facts"]
    assert arm["delivery"]["code_memory"]["cards"] == [], arm["delivery"]["code_memory"]
    for session in arm["trace"]["sessions"]:
        assert session["proposer_requests"] == 0, session


def test_inject_only_delivers_facts_through_the_injected_block(reports):
    """AC3: Facts, learned natively and given back at the next session's start."""
    arm = _arm(reports, "inject-only")
    assert arm["expected_delivery"] == ["facts"], arm["expected_delivery"]
    assert arm["delivered"] == {"facts": True, "code_memory": False}, arm["delivered"]
    facts = arm["delivery"]["facts"]
    assert facts["sessions"] == ["05"], facts
    assert facts["facts"] == 1, facts
    assert "pytest" in facts["rendered"], facts["rendered"]
    # It arrives in the model request (the provider's own log), not in a harness log, and it
    # is ONE block: `SessionStart` delivered it once and the prefix is not repeated.
    carrier = facts["requests"][0]
    assert carrier["label"] == "05", carrier
    assert carrier["occurrences"] == 1, carrier
    assert _texts(carrier["text"]).count(BLOCK_HEAD) == 1, carrier["text"][:400]
    # Code Memory is off in this arm, so nothing of that kind was delivered and nothing of that
    # kind was proposed: one proposer, one kind.
    assert arm["delivery"]["code_memory"]["sessions"] == [], arm["delivery"]["code_memory"]
    assert arm["counts"]["proposer_cycles"] == 1, arm["counts"]


def test_code_memory_only_delivers_relevant_code_memory_and_no_block(reports):
    """AC3: Relevant Code Memory after a tool call, and no micro-skill prefix."""
    arm = _arm(reports, "code-memory-only")
    assert arm["expected_delivery"] == ["code_memory"], arm["expected_delivery"]
    assert arm["delivered"] == {"facts": False, "code_memory": True}, arm["delivered"]
    code_memory = arm["delivery"]["code_memory"]
    assert code_memory["sessions"] == ["05"], code_memory
    assert len(code_memory["cards"]) == 1, code_memory
    carrier = code_memory["requests"][0]
    assert carrier["label"] == "05" and carrier["occurrences"] >= 1, carrier
    assert _texts(carrier["text"]).count(CODE_MEMORY_HEAD) == 1, carrier["text"][:400]
    # The Block is what this arm does not deliver -- and its profile is off, not merely empty.
    assert arm["configuration"]["effective"]["microskills"] == "off", arm["configuration"]
    assert arm["delivery"]["facts"]["rendered"] == "", arm["delivery"]["facts"]
    assert arm["counts"]["proposer_cycles"] == 1, arm["counts"]


def test_the_combined_arm_delivers_both_without_a_second_prefix_or_a_second_proposer(reports):
    """AC3: both kinds, one prefix, ONE proposer call at the tick."""
    arm = _arm(reports, "code-memory-microskills")
    assert arm["expected_delivery"] == ["facts", "code_memory"], arm["expected_delivery"]
    assert arm["delivered"] == {"facts": True, "code_memory": True}, arm["delivered"]
    assert arm["delivery"]["facts"]["sessions"] == ["05"], arm["delivery"]["facts"]
    assert arm["delivery"]["code_memory"]["sessions"] == ["05"], arm["delivery"]["code_memory"]
    # No double prefix: the Block header is carried once per request of the session, and the
    # Code Memory block once.
    for carrier in arm["delivery"]["facts"]["requests"]:
        assert carrier["occurrences"] == 1, carrier
        assert _texts(carrier["text"]).count(BLOCK_HEAD) == 1, carrier["text"][:400]
    for carrier in arm["delivery"]["code_memory"]["requests"]:
        assert _texts(carrier["text"]).count(CODE_MEMORY_HEAD) == 1, carrier["text"][:400]
    # ONE proposer: exactly one request carried a proposer prompt at the tick, and it carried
    # BOTH kinds' prompts -- that is what the one shared proposer is.
    cycles = arm["counts"]
    assert cycles["proposer_cycles"] == 1, cycles
    tick = [session for session in arm["trace"]["sessions"] if session["proposer_requests"]]
    assert len(tick) == 1 and tick[0]["proposer_requests"] == 1, tick
    assert tick[0]["proposer_kinds"] == ["facts", "code_memory"], tick[0]
    # And the fold's own row states both kinds were proposed in that one call.
    shared = tick[0]["shared_proposals"] or {}
    assert shared.get("native", {}).get("admitted") == 1, shared
    assert shared.get("code_memory", {}).get("admitted") == 1, shared


def test_the_host_harness_runs_no_second_learning_or_injection_path(reports):
    """AC4: the four sites of `benchmark.md` §3.4, named and off on the native path."""
    expected = ("facade.shared_proposer", "code_memory_stage.fold",
                "distiller.module_global_cadence", "vibe.host_invoke")
    for name in FOUR_ARMS:
        sites = _arm(reports, name)["learning_sites"]
        assert tuple(site["site"] for site in sites) == expected, (name, sites)
        for site in sites:
            assert site["on"] is False, (name, site)
            assert site["evidence"], (name, site)
            assert site["where"], (name, site)


def test_cost_reconciles_without_double_counting(reports):
    """AC5: agent usage, proposer overhead, both cache kinds and injections, each counted once."""
    for name in FOUR_ARMS:
        arm = _arm(reports, name)
        cost = arm["cost"]
        # The paid/scripted distinction is stated wherever a cost appears.
        assert cost["basis"]["paid_measurement"] is False, cost["basis"]
        assert cost["basis"]["provider"] == "scripted", cost["basis"]
        agent = cost["agent"]
        assert agent["sessions"] == 5, (name, agent)
        # Cache reads and cache writes are two numbers, never one.
        for key in ("input_tokens", "cache_read_input_tokens",
                    "cache_creation_input_tokens", "output_tokens"):
            assert key in agent, (name, key)
        assert set(agent["usage_status"]) <= {"complete", "partial", "absent"}, (name, agent)
        # The proposer's overhead comes from the ledger and is charged ONCE: the one shared
        # call appears on one row, not on two.
        proposer = cost["proposer"]
        assert proposer["cycles"] == arm["counts"]["proposer_cycles"], (name, proposer)
        if arm["counts"]["proposer_cycles"]:
            assert proposer["effective_tokens"] and proposer["effective_tokens"] > 0, (name,
                                                                                       proposer)
            assert proposer["rows"] == 1, (name, proposer)
        else:
            assert proposer["effective_tokens"] == 0, (name, proposer)
        # The injections are counted once each, from the sessions' own records.
        injections = cost["injections"]
        assert injections["block_sessions"] == len(arm["delivery"]["facts"]["sessions"]), name
        assert injections["code_memory_cards"] == len(arm["delivery"]["code_memory"]["cards"]), name
        # `plugin.accounting.summarize` is the one place these numbers come from.
        assert cost["accounting"]["sessions"] == 5, (name, cost["accounting"])
        assert cost["accounting"]["overhead_tokens"] == cost["proposer"]["effective_tokens"], \
            (name, cost["accounting"], cost["proposer"])
        assert cost["accounting"]["code_memory_cards"] == injections["code_memory_cards"], name


def test_an_unknown_usage_stays_unknown_and_is_never_a_zero(reports):
    """AC5: absent usage is None, not 0 -- proven on a real attested arm, mutated."""
    from te_harness.docker_native.arms import cost_of

    arm = copy.deepcopy(_arm(reports, "inject-only"))
    for session in arm["records"]:
        session["usage"] = {"input_tokens": None, "output_tokens": None, "tokens": 0,
                            "usage_status": "absent"}
        session["save"]["effective_tokens"] = None
        session["save"]["input_tokens"] = None
        session["save"]["output_tokens"] = None
        session["save"]["usage_status"] = "absent"
    cost = cost_of(arm["records"])
    assert cost["agent"]["input_tokens"] is None, cost["agent"]
    assert cost["agent"]["output_tokens"] is None, cost["agent"]
    assert cost["agent"]["effective_tokens"] is None, cost["agent"]
    assert cost["agent"]["priced_sessions"] == 0, cost["agent"]
    assert cost["total_effective_tokens"] is None, cost


# -- the report, and the gate that refuses an incomplete attestation -------------------------
def test_the_report_is_written_outside_git(reports):
    """AC6: the JSON and the readable rendering, in a directory git ignores."""
    from te_harness.docker_native.image import checkout_root

    json_path, text_path = reports.paths
    for path in (json_path, text_path):
        assert os.path.isfile(path), path
        assert str(path).startswith(checkout_root()), path
    document = json.load(open(json_path, encoding="utf-8"))
    assert set(document["arms"]) == set(FOUR_ARMS), document["arms"].keys()
    text = open(text_path, encoding="utf-8").read()
    for name in FOUR_ARMS:
        assert name in text, name
    assert "not a paid measurement" in text, text[:400]
    done = subprocess.run(["git", "-C", checkout_root(), "check-ignore", "-q",
                           os.path.dirname(json_path)], capture_output=True, text=True)
    assert done.returncode == 0, (done.stdout, done.stderr, json_path)


@pytest.mark.parametrize("broken,code", [
    ("configuration", "no-configuration"),
    ("trace", "no-trace"),
    ("delivery", "no-delivery"),
    ("expected", "no-expectation"),
])
def test_the_gate_refuses_an_arm_missing_its_configuration_trace_or_delivery(reports, broken,
                                                                            code):
    """The ticket's own test: what is missing is named, and nothing is written."""
    from te_harness.docker_native import NativeRefusal
    from te_harness.docker_native.arms import require_attested

    document = copy.deepcopy(reports.document)
    arm = document["arms"]["inject-only"]
    if broken == "configuration":
        arm["configuration"]["effective"] = {}
    elif broken == "trace":
        arm["trace"]["sessions"] = []
    elif broken == "delivery":
        arm["delivery"]["facts"]["sessions"] = []
        arm["delivered"]["facts"] = False
    else:
        arm["expected_delivery"] = []
    with pytest.raises(NativeRefusal) as found:
        require_attested(document)
    assert found.value.code == code, (found.value.code, str(found.value))
    assert "inject-only" in str(found.value), str(found.value)


def test_a_report_that_cannot_be_attested_is_not_written(tmp_path):
    """`write` runs the gate first: an unprovable arm leaves no report behind."""
    from te_harness.docker_native import NativeRefusal
    from te_harness.docker_native.arms import Report

    report = Report({"arms": {"inject-only": {"arm": "inject-only"}}})
    target = os.path.join(_run_root(), f"refused-{os.getpid()}")
    with pytest.raises(NativeRefusal):
        report.write(target)
    assert not os.path.isfile(os.path.join(target, "report.json"))
