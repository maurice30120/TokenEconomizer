"""The comparative benchmark's protocol, and the one gate that may refuse a lane (#154/#155).

`#154` (11 December 2026) returns the main comparison to the historical architecture: the
benchmark orchestrates the mechanisms through `run_experiment.py` + `facade.py` +
`code_memory_stage.py`, and the plugin is neither installed nor activated in the agent's lane.
`#155` wires that. This module pins the two decisions the wiring must not blur:

* the protocol is SELECTED (`--benchmark-protocol`), never inferred from an arm name: a
  `baseline` row also exists in the warm-stock and paired runs, and those are unchanged;
* QUALIFICATION stays where it was. The four arms go through `te_bench.qualification` like
  every other lane, and the plugin's absence is stated as a prerequisite with its evidence --
  not as an exemption.

Nothing here runs Docker, calls a model or launches a lane.
"""
import importlib.util
import json
import os

import pytest

from te_bench import comparative as protocol
from te_bench import qualification as q

_EXPERIMENTS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_REPO = os.path.dirname(_EXPERIMENTS)


def _driver():
    """The driver module the launchers import, loaded the way the other tests load it."""
    path = os.path.join(_EXPERIMENTS, "scripts", "run_experiment.py")
    spec = importlib.util.spec_from_file_location("_run_experiment_comparative_protocol", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Historical:
    """A lane of the historical harness: Docker for isolation, the driver for learning."""

    refuses_broken_relay = True
    # The protocol counts a FINISHED conversation, so a lane must name a host whose terminal
    # trace event it states (`te_bench.comparative.TERMINAL_EVENTS`).
    agent = "claude"

    def run_task(self, task, *, arm, injected, exclude_tools, run_dir_path,
                 code_memory_after_tool=None, **run_kwargs):
        return {"resolved": None}, run_dir_path

    def optimizer_call(self, prompt, model="agent"):
        return "{}", 0.0


class Retried(Historical):
    retry = 2


class Swallows(Historical):
    def run_task(self, task, *, arm, injected, exclude_tools, run_dir_path, **run_kwargs):
        return {"resolved": None}, run_dir_path


class PluginLane(Historical):
    plugin_learning = True


class NoRefusal(Historical):
    refuses_broken_relay = False


class UnstatedTerminal(Historical):
    """A host whose terminal trace event this module does not state (Copilot, Pi today)."""
    agent = "copilot"


# ---- selection is explicit, and it governs four arms -------------------------------------
def test_the_protocol_is_selected_by_name_and_governs_the_four_arms():
    assert protocol.require_selection("baseline", protocol.PROTOCOL) == protocol.PROTOCOL
    for arm in protocol.FOUR_ARMS:
        assert protocol.require_selection(arm, protocol.PROTOCOL) == protocol.PROTOCOL
    with pytest.raises(protocol.ComparativeRefusal) as refused:
        protocol.require_selection("trimech", protocol.PROTOCOL)
    assert refused.value.code == "protocol-arm"
    with pytest.raises(protocol.ComparativeRefusal) as refused:
        protocol.require_selection("baseline", "historical-with-plugin")
    assert refused.value.code == "unknown-protocol"


def test_an_arm_name_alone_never_selects_the_protocol():
    """`baseline` is also a warm-stock and paired arm: the name cannot identify a protocol."""
    assert protocol.require_protocol is not None
    driver = _driver()
    # no --benchmark-protocol: nothing about the protocol is asked or written
    assert driver.require_comparative_protocol("baseline", None, Historical(),
                                               "te_harness.webbench:make_runner") is None


# ---- what the lane must be ----------------------------------------------------------------
def test_the_four_arms_are_accepted_on_a_historical_lane():
    for arm in protocol.FOUR_ARMS:
        fields = protocol.require_protocol(arm, Historical(),
                                           "te_harness.webbench:make_runner")
        assert fields["benchmark_protocol"] == protocol.PROTOCOL
        assert fields["conversations_per_task"] == 1
        assert fields["plugin"] == "absent"


def test_a_lane_whose_retry_rule_makes_two_conversations_is_refused():
    """`#154`: one task executed = one finished conversation = one learning unit."""
    with pytest.raises(protocol.ComparativeRefusal) as refused:
        protocol.require_protocol("baseline", Retried(), "te_harness.webbench:make_runner")
    assert refused.value.code == "multi-conversation"


def test_a_lane_whose_terminal_trace_event_is_not_stated_is_refused_before_it_runs():
    """The protocol counts FINISHED conversations, so a host with no terminal event stated here
    is refused at launch -- not read as "never finished" once the tasks have been paid for."""
    with pytest.raises(protocol.ComparativeRefusal) as refused:
        protocol.require_protocol("baseline", UnstatedTerminal(),
                                  "te_harness.swebench:make_runner")
    assert refused.value.code == "no-terminal-marker"


def test_the_plugin_native_lane_is_refused_for_the_four_arms():
    with pytest.raises(protocol.ComparativeRefusal) as refused:
        protocol.require_protocol("baseline", PluginLane(),
                                  "te_harness.docker_native.swebench:make_runner")
    assert refused.value.code == "plugin-on-lane"
    # ... and the plugin's own lane keeps its own proofs: this protocol does not govern trimech
    assert protocol.require_protocol("trimech", PluginLane(),
                                     "te_harness.docker_native.swebench:make_runner") is None


def test_a_code_memory_arm_needs_a_runner_that_names_the_relay():
    with pytest.raises(protocol.ComparativeRefusal) as refused:
        protocol.require_protocol("code-memory-only", Swallows(),
                                  "te_harness.webbench:make_runner")
    assert refused.value.code == "no-code-memory-relay"
    # an arm without Code Memory does not need one
    assert protocol.require_protocol("baseline", Swallows(), "te_harness.webbench:make_runner")


def test_a_code_memory_arm_needs_a_lane_that_refuses_a_broken_relay():
    """A lane that logs a dead channel and runs the task spends it for nothing (#154/#155)."""
    with pytest.raises(protocol.ComparativeRefusal) as refused:
        protocol.require_protocol("code-memory-only", NoRefusal(),
                                  "te_harness.webbench:make_runner")
    assert refused.value.code == "relay-not-refusing"


def test_a_spiral_guard_is_a_second_conversation_inside_one_task():
    with pytest.raises(protocol.ComparativeRefusal) as refused:
        protocol.require_single_attempt({"spiral_guard": object()})
    assert refused.value.code == "multi-conversation"
    assert protocol.require_single_attempt({}) is True


def test_binding_marks_the_lane_for_the_protocol_it_is_running():
    runner = Historical()
    assert protocol.bind(runner) is runner
    assert runner.comparative_protocol == protocol.PROTOCOL


# ---- qualification stays the single gate --------------------------------------------------
def _lane(**kwargs):
    return q.Lane(kwargs.get("agent", ""), kwargs.get("runner", ""),
                  kwargs.get("configuration", ""))


def _matrix(tmp_path, rows, name="qualification.json"):
    path = tmp_path / name
    path.write_text(json.dumps({"schema": q.SCHEMA, "rows": rows}))
    return q.load(str(path))


def _attested_row(lane, **overrides):
    row = {
        "lane": lane, "agent": lane.split("/")[0], "runner": lane.split("/")[1],
        "configuration": lane.split("/")[2], "qualified": True, "proof_strength": "session",
        "conversations": 1, "campaign": False, "tracker": "#155",
        "versions": {"python": "3.12"}, "hooks": [],
        "effective": {"cadence": 5}, "series_identity": {"fields": ["arm", "seed"]},
        "proof": {"tickets": [155], "attests": ["the protocol"]},
        "command": "python3 -m pytest experiments/tests/test_comparative_protocol.py",
        "prerequisites": {
            "docker": {"evidence": "the Web-Bench evaluator runs in its own container"},
            "plugin": {"absent": True, "evidence": "no bundle, no TE_CODE_MEMORY, no hook"},
            "volume": {"evidence": "the attempt workspace is a host tree"},
            "hooks": {"evidence": "the driver registers the relay in the agent's own file"},
            "trace": {"evidence": "transcript.jsonl, read after the run"},
            "parity": {"evidence": "one conversation per task on both sides"},
        },
    }
    row.update(overrides)
    return row


def test_plugin_absence_is_a_prerequisite_that_owes_its_evidence(tmp_path):
    lane = "claude/te_harness.webbench:make_runner/historical-no-plugin"
    matrix = _matrix(tmp_path, [_attested_row(lane, hooks=[])])
    assert matrix.require(_lane(agent="claude", runner="te_harness.webbench:make_runner",
                                configuration="historical-no-plugin"), pins=None)
    bare = _attested_row(lane, hooks=[])
    bare["prerequisites"]["plugin"] = {"absent": True}
    with pytest.raises(q.QualificationRefusal) as refused:
        _matrix(tmp_path, [bare]).require(_lane(
            agent="claude", runner="te_harness.webbench:make_runner",
            configuration="historical-no-plugin"), pins=None)
    assert refused.value.code == "no-plugin"


def test_a_row_cannot_claim_an_absent_plugin_and_registered_plugin_hooks(tmp_path):
    lane = "claude/te_harness.webbench:make_runner/historical-no-plugin"
    with pytest.raises(q.QualificationRefusal) as refused:
        _matrix(tmp_path, [_attested_row(lane, hooks=["PostToolUse"])])
    assert refused.value.code == "bad-matrix"


def test_the_shipped_matrix_states_the_comparative_lane_and_does_not_qualify_it():
    """An honest row: the lane exists, it says the plugin is absent, and it is NOT qualified."""
    matrix = q.load()
    lane = f"claude/te_harness.webbench:make_runner/{protocol.PROTOCOL}"
    row = matrix.row(lane)
    assert row is not None, f"{lane} must be stated, not omitted"
    assert row.qualified is False, "no proof exists yet: the row may not be qualified"
    assert row.campaign is False
    assert row.prerequisites["plugin"]["absent"] is True
    assert row.prerequisites["plugin"]["evidence"]
    decision = q.decide(agent="claude", runner="te_harness.webbench:make_runner",
                        configuration=protocol.PROTOCOL, campaign=True)
    assert decision.qualified is False
    assert decision.code in ("unqualified-lane", "smoke-only", "no-campaign")


def test_the_shipped_matrix_states_the_vibe_comparative_lane_but_its_old_pin_is_stale():
    """The historical five-task proof stays on record; it does not qualify the latest channel.

    Vibe writes no `result` line, so its row must name the export its CLI does write; a row
    that borrowed Claude's terminal would be a claim about a trace this lane never produces.
    The row remains qualified historically, but its 3.2.1 pins fail parity before the campaign
    gate is reached, and development mode cannot convert that refusal."""
    matrix = q.load()
    lane = f"vibe/te_harness.webbench:make_runner/{protocol.PROTOCOL}"
    row = matrix.row(lane)
    assert row is not None, f"{lane} must be stated, not omitted"
    assert row.qualified is True, "the five-task proof is what qualified this row historically"
    assert row.campaign is False, "five tasks on one seed is not a campaign"
    assert row.prerequisites["plugin"]["absent"] is True
    assert protocol.EXPORT_TRACE in row.prerequisites["trace"]["evidence"]
    for campaign in (False, True):
        decision = matrix.decide(lane=lane, campaign=campaign)
        assert decision.qualified is False
        assert decision.code == "no-parity"
    loose = matrix.decide(lane=lane, campaign=True, development=True)
    assert loose.code == "no-parity" and loose.development is False


def test_the_driver_asks_the_matrix_for_the_lane_it_routes(monkeypatch):
    """The configuration is the ROUTE's answer: two lanes, two rows, never a wildcard."""
    driver = _driver()
    seen = {}

    def refuse(**kwargs):
        seen.update(kwargs)
        raise q.QualificationRefusal("unqualified-lane: stated for the test",
                                     code="unqualified-lane")

    monkeypatch.setattr(q, "require_qualified", refuse)
    with pytest.raises(SystemExit):
        driver.load_runner("te_harness.webbench:make_runner", "claude", arm="baseline")
    assert seen["configuration"] == protocol.HISTORICAL_CONFIGURATION
    with pytest.raises(SystemExit):
        driver.load_runner("te_harness.webbench:make_runner", "claude", arm="baseline",
                           protocol=protocol.PROTOCOL)
    assert seen["configuration"] == protocol.PROTOCOL


# ---- the driver's one chokepoint ----------------------------------------------------------
def test_the_driver_gates_every_nonsynthetic_runner_through_the_matrix(monkeypatch):
    driver = _driver()
    with pytest.raises(SystemExit) as refused:
        driver.load_runner("te_harness.swebench:make_runner", "claude", arm="baseline")
    assert "unqualified-lane" in str(refused.value)
    # an arbitrary factory is a lane too: no exemption, no import, no runner
    with pytest.raises(SystemExit) as refused:
        driver.load_runner("some.caller:FACTORY", "claude", arm="baseline")
    assert "no-qualification" in str(refused.value)


def test_the_driver_gates_the_four_arms_the_same_way(monkeypatch):
    driver = _driver()
    # `development=False` since #157: the driver offers the mode to the gate, and the gate
    # answers the campaign question either way -- the four arms are not exempt from it.
    monkeypatch.setattr(driver, "gate_qualified_lane",
                        lambda agent, spec, configuration, development=False: (
                            _ for _ in ()).throw(
                            SystemExit("unqualified-lane: four arms are not exempt")))
    for arm in protocol.FOUR_ARMS:
        with pytest.raises(SystemExit) as refused:
            driver.load_runner("te_harness.swebench:make_runner", "claude", arm=arm)
        assert "four arms are not exempt" in str(refused.value)


def test_the_stub_is_synthetic_and_announced(capsys):
    driver = _driver()
    runner = driver.load_runner("stub", "claude", arm="baseline")
    assert type(runner).__name__ == "StubRunner"
    assert "SYNTHETIC" in capsys.readouterr().err
