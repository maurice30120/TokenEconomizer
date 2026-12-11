"""The comparative benchmark's protocol: the historical harness, without the plugin (#154/#155).

`#154` decided the main comparison returns to the historical architecture: the benchmark
orchestrates the mechanisms through `run_experiment.py` + `facade.py` + `knowledge_stage.py`,
and the plugin is neither installed nor activated in the agent's lane. `#155` wires that, and
this module pins the protocol it must hold, at the interfaces the driver already uses:

* the four arms and only them are governed -- every other arm keeps whatever it was;
* ONE conversation per task: a lane whose own retry rule makes a task two conversations is
  refused rather than quietly run as two learning units (`ADR-0006`);
* the native plugin lane is refused for these arms: a lane that learns inside the container
  while the facade also folds the task is the double learning `#154` exists to remove;
* an arm that activates Knowledge still needs a runner that names `knowledge_after_tool`,
  because the delivery is the harness's and a runner that swallowed the hook would file rows
  that look like a Knowledge cell with nothing injected;
* the row says which protocol produced it, so a report never mixes this cell with another.

Nothing here runs Docker, calls a model or launches a lane: it is the protocol, and every
statement is about what the driver refuses before the first paid task.
"""
import importlib.util
import json
import os
import tempfile

import pytest

from te_bench import comparative as protocol
from te_bench import qualification as q

_EXPERIMENTS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _driver():
    """The driver module the launchers import, loaded the way the other tests load it."""
    path = os.path.join(_EXPERIMENTS, "scripts", "run_experiment.py")
    spec = importlib.util.spec_from_file_location("_run_experiment_comparative", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Historical:
    """A lane of the historical harness: Docker for isolation, the driver for learning."""

    def run_task(self, task, *, arm, injected, exclude_tools, run_dir_path,
                 knowledge_after_tool=None, **run_kwargs):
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


# ---- the four arms, and only them --------------------------------------------------------
def test_the_four_arms_are_the_protocols_and_nothing_else_is_governed():
    for arm in ("baseline", "inject-only", "knowledge-only", "knowledge-microskills"):
        fields = protocol.require_protocol(arm, Historical(),
                                          "te_harness.webbench:make_runner")
        assert fields["benchmark_protocol"] == protocol.PROTOCOL
    # an arm the comparison does not name keeps whatever it had: no refusal, no new rule
    assert protocol.require_protocol("trimech", Historical(),
                                     "te_harness.swebench:make_runner") is None


# ---- one conversation per task -----------------------------------------------------------
def test_a_lane_whose_retry_rule_makes_two_conversations_is_refused():
    """`#154`: one task executed = one finished conversation = one learning unit. A lane
    that retries its tasks counts two, so the four arms cannot run on it -- and it is
    refused, never silently lowered: a lowered retry is a protocol the report does not state."""
    with pytest.raises(protocol.ComparativeRefusal) as refused:
        protocol.require_protocol("knowledge-only", Retried(), "te_harness.webbench:make_runner")
    assert refused.value.code == "multi-conversation"
    assert "retry" in str(refused.value).lower() or "conversation" in str(refused.value).lower()
    # a lane with no retry rule at all (SWE-Bench) satisfies it by construction
    assert protocol.require_protocol("knowledge-only", Historical(), "te_harness.swebench:make_runner")


# ---- no plugin in the comparative lane ---------------------------------------------------
def test_the_native_plugin_lane_is_refused_for_the_four_arms():
    """The comparative path must not install or activate the plugin: the benchmark is the
    only thing that learns. A native lane that learns inside the container *and* is folded by
    the facade is exactly the double learning `#154` removes."""
    with pytest.raises(protocol.ComparativeRefusal) as refused:
        protocol.require_protocol("knowledge-only", PluginLane(),
                                  "te_harness.webbench:make_runner")
    assert refused.value.code == "plugin-on-lane"
    with pytest.raises(protocol.ComparativeRefusal) as by_spec:
        protocol.require_protocol("baseline", Historical(),
                                  "te_harness.docker_native.swebench:VibeSwebenchRunner")
    assert by_spec.value.code == "plugin-on-lane"


def test_the_plugin_lane_is_still_qualified_for_its_own_work():
    """Refusing it here is a statement about the COMPARISON, not a verdict on the lane: the
    plugin's integration rows keep whatever the qualification matrix already says."""
    row = q.Matrix(q.load().document).row(
        "vibe/te_harness.docker_native.swebench/swebench-single-task")
    assert row is not None and row.qualified


# ---- Knowledge still needs its relay -----------------------------------------------------
def test_a_knowledge_arm_still_needs_a_runner_that_names_the_relay():
    """The delivery is the harness's (`knowledge_after_tool`), and a runner that took it in
    `**run_kwargs` and dropped it would file a Knowledge cell with nothing injected."""
    with pytest.raises(protocol.ComparativeRefusal) as refused:
        protocol.require_protocol("knowledge-only", Swallows(), "my_harness:make_runner")
    assert refused.value.code == "no-knowledge-relay"
    # an arm with no Knowledge is not asking for the relay and is not refused for it
    assert protocol.require_protocol("inject-only", Swallows(), "my_harness:make_runner")


# ---- what the row says -------------------------------------------------------------------
def test_the_protocol_fields_state_one_conversation_and_an_absent_plugin():
    fields = protocol.require_protocol("knowledge-microskills", Historical(),
                                      "te_harness.webbench:make_runner")
    assert fields == {"benchmark_protocol": "historical-no-plugin",
                      "conversations_per_task": 1,
                      "plugin": "absent"}


# ---- the driver asks before the first paid task -------------------------------------------
def test_the_driver_refuses_through_one_chokepoint_before_any_task(monkeypatch):
    """The guard is the driver's, in the place `require_knowledge_channel` already is: a
    launcher cannot reach the task loop without passing it."""
    driver = _driver()
    fields = driver.require_comparative_protocol("baseline", Historical(),
                                                 "te_harness.webbench:make_runner")
    assert fields["benchmark_protocol"] == "historical-no-plugin"
    with pytest.raises(SystemExit) as refused:
        driver.require_comparative_protocol("knowledge-only", Retried(),
                                            "te_harness.webbench:make_runner")
    assert "multi-conversation" in str(refused.value)
    with pytest.raises(SystemExit) as plugin:
        driver.require_comparative_protocol("inject-only", PluginLane(),
                                            "te_harness.webbench:make_runner")
    assert "plugin-on-lane" in str(plugin.value)
    # an arm outside the comparison is not governed by it
    assert driver.require_comparative_protocol("trimech", Retried(),
                                               "te_harness.webbench:make_runner") is None


# ---- the qualification matrix's own vocabulary -------------------------------------------
def test_the_plugin_prerequisite_may_be_attested_absent():
    """`#154`: "l'absence du plugin dans cette voie n'est plus un échec de qualification".
    A comparative lane attests the ABSENCE -- and the absence has to be attested, like every
    other prerequisite: a bare `absent: true` is not evidence."""
    attested = q.Row({"prerequisites": {
        "plugin": {"absent": True,
                   "evidence": "no install in the image or the mounted $VIBE_HOME; "
                               "`disabled_plugins = [\"*\"]` is written by the lane"}}})
    assert "plugin" not in attested.missing()

    bare = q.Row({"prerequisites": {"plugin": {"absent": True}}})
    assert bare.missing().get("plugin") == "no-plugin"

    installed = q.Row({"prerequisites": {"plugin": {"evidence": "plugin.json + five hooks"}}})
    assert "plugin" not in installed.missing()


def test_a_row_cannot_claim_an_absent_plugin_and_registered_plugin_hooks():
    """The two halves of the same fact: a lane with no plugin registers none of its hooks,
    so a row that says both is not a lane this matrix can attest."""
    document = json.loads(open(q.MATRIX_PATH, encoding="utf-8").read())
    row = next(row for row in document["rows"] if row.get("hooks"))
    row["prerequisites"] = dict(row.get("prerequisites") or {})
    row["prerequisites"]["plugin"] = {"absent": True, "evidence": "attested absent"}
    path = _write(document)
    with pytest.raises(q.QualificationRefusal) as refused:
        q.load(path)
    assert refused.value.code == "bad-matrix"


def _write(document, name="qualification.json"):
    path = os.path.join(tempfile.mkdtemp(prefix="te-154-matrix-"), name)
    with open(path, "w", encoding="utf-8") as stream:
        json.dump(document, stream)
    return path
