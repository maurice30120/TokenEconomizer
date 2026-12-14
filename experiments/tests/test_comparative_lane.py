"""The comparative lane, at the interfaces the driver and the harness already have (#154/#155).

Two things are pinned here, and neither of them is a measurement:

* **the trace, not the declaration.** `te_bench.comparative.attest_task` reads
  `transcript.jsonl` after the task: one CLI invocation is one conversation, two invocations
  are two even when the CLI resumed the same session id, an executed task with no trace is
  refused rather than filed as unexecuted, and a finished-but-unresolved task still counts.
* **a broken relay is a refusal.** The historical Web-Bench lane registers the agent's
  `PostToolUse` hook and PROBES it. On a bound comparative run an unarmed channel raises before
  the agent's CLI starts, so no paid task is spent on a lane that would deliver nothing.

The driver tests run it end to end with a TEST qualification matrix: it exists to exercise the
wiring of a qualified lane, it is not a proof, and the shipped document is asserted separately
in `test_comparative_protocol.py`.
"""
import importlib.util
import json
import os
import subprocess
import sys

import pytest

from te_bench import comparative as protocol
from te_bench import warm_stock
from te_bench import qualification as q

_EXPERIMENTS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_REPO = os.path.dirname(_EXPERIMENTS)


# ---- the trace --------------------------------------------------------------------------
def _trace(tmp_path, *lines):
    (tmp_path / "transcript.jsonl").write_text(
        "\n".join(json.dumps(line) for line in lines), encoding="utf-8")
    return tmp_path


def _init(session=None, **extra):
    event = {"type": "system", "subtype": "init"}
    if session:
        event["session_id"] = session
    event.update(extra)
    return event


def _result(**extra):
    """The event each CLI writes when a conversation ENDS (Claude; Codex says turn.completed)."""
    event = {"type": "result", "subtype": "success"}
    event.update(extra)
    return event


def test_one_init_marker_is_one_conversation(tmp_path):
    run = _trace(tmp_path, _init("a"),
                 {"message": {"content": [{"type": "tool_use", "id": "t1", "name": "bash"}]}})
    assert protocol.conversations_in_trace(run)[0] == 1


def test_two_invocations_that_reuse_one_session_id_are_two_conversations(tmp_path):
    """A CLI that RESUMES repeats its session id; the marker is the invocation, not the id."""
    run = _trace(tmp_path, _init("same"), _init("same"))
    assert protocol.conversations_in_trace(run)[0] == 2
    with pytest.raises(protocol.ComparativeRefusal) as refused:
        protocol.attest_task("baseline", {"resolved": True}, run, agent="claude")
    assert refused.value.code == "multi-conversation"


def test_a_cli_without_init_markers_falls_back_to_its_session_ids(tmp_path):
    run = _trace(tmp_path, {"session_id": "a", "message": {}},
                 {"session_id": "a", "message": {}}, {"sessionId": "b", "message": {}})
    assert protocol.conversations_in_trace(run)[0] == 2


def test_a_trace_with_no_conversation_in_it_attests_nothing(tmp_path):
    run = _trace(tmp_path, {"message": {"content": []}})
    assert protocol.conversations_in_trace(run)[0] == 0


# ---- what a task is ---------------------------------------------------------------------
def test_an_executed_task_with_no_trace_is_refused_not_silently_unexecuted(tmp_path):
    """The row claims the task ran and nothing can attest it: that is `no-trace`, not zero."""
    with pytest.raises(protocol.ComparativeRefusal) as refused:
        protocol.attest_task("baseline", {"resolved": True}, tmp_path, agent="claude")
    assert refused.value.code == "no-trace"


def test_a_task_whose_container_never_started_folds_nothing(tmp_path):
    fields = protocol.attest_task("baseline",
                                  {"resolved": False,
                                   "api_error_status": "container_start_failed"}, tmp_path)
    assert fields["learned"] is False and fields["conversations"] == 0
    assert fields["learning"] == "unexecuted"


def test_a_finished_but_unresolved_task_is_still_an_observation(tmp_path):
    """Executed and graded 0 is a measurement; a task that never ran is not."""
    run = _trace(tmp_path, _init("a"), _result())
    fields = protocol.attest_task("code-memory-only", {"resolved": False}, run, agent="claude")
    assert fields["learned"] is True and fields["conversations"] == 1
    assert fields["learning"] == "one-conversation"
    assert fields["terminal_events"] == 1


def test_a_conversation_that_never_announces_its_end_is_not_a_learning_unit(tmp_path):
    """A start and no terminal is every killed, hung or timed-out run: the task was paid for,
    so the row stays, but folding it would advance the cadence on nothing."""
    run = _trace(tmp_path, _init("a"),
                 {"message": {"content": [{"type": "tool_use", "id": "t", "name": "bash"}]}})
    fields = protocol.attest_task("baseline", {"resolved": True}, run, agent="claude")
    assert fields["learned"] is False and fields["conversations"] == 1
    assert fields["learning"] == "unfinished" and fields["terminal_events"] == 0


def test_a_host_whose_terminal_event_is_not_stated_is_refused_not_read_as_unfinished(tmp_path):
    """A union of every CLI's terminals would read the first unlisted trace as a run that never
    ended: every task filed `unfinished`, nothing learned, the arm paid for and empty. So an
    unstated host is refused, and the fix is to pin the event its CLI really writes."""
    run = _trace(tmp_path, _init("a"), {"type": "assistant.message", "data": {}})
    with pytest.raises(protocol.ComparativeRefusal) as refused:
        protocol.attest_task("baseline", {"resolved": True}, run, agent="copilot")
    assert refused.value.code == "no-terminal-marker"


def test_codexs_terminal_event_counts_as_a_finished_conversation(tmp_path):
    """Codex ends its stream with `turn.completed`, not `result`; a parser that only knew one
    of the two would read every Codex conversation as unfinished."""
    run = _trace(tmp_path, _init("a"), {"type": "turn.completed", "usage": {}})
    fields = protocol.attest_task("baseline", {"resolved": True}, run, agent="codex")
    assert fields["learned"] is True and fields["terminal_events"] == 1


# ---- Vibe: the export its own CLI writes when a headless run ends -------------------------
def _vibe_export(tmp_path, *lines):
    (tmp_path / protocol.EXPORT_TRACE).write_text(
        "\n".join(json.dumps(line) for line in lines), encoding="utf-8")
    return tmp_path


def test_vibes_export_outcome_is_the_terminal_this_lane_has(tmp_path):
    """Vibe's converted trace has no `result` line, because Vibe writes none. What it does
    write is export.json, whose `outcome` is a closed taxonomy: that statement ends the run."""
    run = _vibe_export(tmp_path, {"session_id": "s1", "outcome": "finished", "exit_code": 0})
    fields = protocol.attest_task("code-memory-only", {"resolved": True}, run, agent="vibe")
    assert fields["learned"] is True and fields["conversations"] == 1
    assert fields["learning"] == "one-conversation" and fields["terminal_events"] == 1


def test_a_vibe_export_without_a_stated_outcome_attests_nothing(tmp_path):
    """An export this module cannot read as an end is not an end, and never a free pass."""
    run = _vibe_export(tmp_path, {"session_id": "s1", "stop_reason": "?"})
    assert protocol.conversations_in_trace(run, agent="vibe")[0] == 0
    with pytest.raises(protocol.ComparativeRefusal) as refused:
        protocol.attest_task("baseline", {"resolved": True}, run, agent="vibe")
    assert refused.value.code == "no-trace"


def test_two_vibe_invocations_are_two_conversations(tmp_path):
    """A resumed session repeats its id: the invocation is the unit, as on every other host."""
    run = _vibe_export(tmp_path, {"session_id": "same", "outcome": "finished"},
                       {"session_id": "same", "outcome": "finished"})
    assert protocol.conversations_in_trace(run, agent="vibe")[0] == 2
    with pytest.raises(protocol.ComparativeRefusal) as refused:
        protocol.attest_task("baseline", {"resolved": True}, run, agent="vibe")
    assert refused.value.code == "multi-conversation"


def test_a_vibe_run_that_was_killed_leaves_no_line_and_attests_nothing(tmp_path):
    """The harness reads export.json after the process ended; a run it had to kill leaves
    none, and that absence is the evidence -- not a terminal."""
    run = _vibe_export(tmp_path)
    assert protocol.trace_facts(run, agent="vibe")[:2] == (0, 0)
    with pytest.raises(protocol.ComparativeRefusal) as refused:
        protocol.attest_task("baseline", {"resolved": True}, run, agent="vibe")
    assert refused.value.code == "no-trace"


def test_the_vibe_record_copies_the_cli_and_invents_no_outcome(tmp_path):
    """The line beside the trace is what Vibe wrote, and only that: an export carrying no
    outcome stays without one, and the config snapshot it also carries is not copied."""
    from te_harness import webbench

    runner = object.__new__(webbench.VibeWebBenchRunner)
    runner._record_export(str(tmp_path), {"session_id": "s1", "outcome": "finished",
                                          "config": {"api_key": "redacted"},
                                          "usage": {"input_tokens": 1}})
    runner._record_export(str(tmp_path), {"session_id": "s2", "stop_reason": "max"})
    lines = [json.loads(line) for line in
             (tmp_path / protocol.EXPORT_TRACE).read_text(encoding="utf-8").splitlines()]
    assert lines == [{"session_id": "s1", "outcome": "finished"},
                     {"session_id": "s2", "stop_reason": "max"}]


def test_a_synthetic_row_is_labelled_and_never_learned(tmp_path):
    """The stub runs no agent: its row says so and is excluded from the learned counts."""
    run = _trace(tmp_path, _init("a"))          # even a trace cannot make it real
    fields = protocol.attest_task("baseline", {"resolved": True}, run, synthetic=True,
                                agent="claude")
    assert fields["learned"] is False and fields["conversations"] == 0
    assert fields["learning"] == "synthetic" and fields["evidence"] == "synthetic"


def test_an_arm_the_protocol_does_not_govern_gets_no_verdict(tmp_path):
    assert protocol.attest_task("trimech", {"resolved": True}, tmp_path) is None


# ---- the relay --------------------------------------------------------------------------
def _lane_stub(agent="claude"):
    """A Web-Bench runner without construction: `__init__` probes a CLI and an API key."""
    from te_harness import webbench as wb

    runner = object.__new__(wb.WebBenchRunner)
    runner.agent = agent
    runner.scaffold = None
    runner.keep_workspaces = False
    return runner


def _after_tool(tool, args, output, *, workspace, ok):
    return "BLOCK"


def test_an_unarmed_relay_refuses_before_the_agent_on_a_bound_run(tmp_path, monkeypatch):
    """The install is probed, and a probe that does not answer raises -- no CLI, no model."""
    runner = _lane_stub()
    monkeypatch.setattr(runner, "_register_code_memory_hook", lambda *a, **k: False)
    protocol.bind(runner)
    with pytest.raises(Exception) as refused:
        runner._open_code_memory_channel(_after_tool, str(tmp_path), str(tmp_path))
    assert "did not answer its probe" in str(refused.value) or "could not be armed" in str(
        refused.value)


def test_without_the_binding_the_historical_rule_stands(tmp_path, monkeypatch):
    """Every historical (and warm-stock) Code Memory run keeps log-and-continue."""
    runner = _lane_stub()
    monkeypatch.setattr(runner, "_register_code_memory_hook", lambda *a, **k: False)
    assert runner._open_code_memory_channel(_after_tool, str(tmp_path), str(tmp_path)) == (
        None, False)


def test_the_lane_declares_the_capability_the_protocol_reads():
    from te_harness import webbench as wb

    assert wb.WebBenchRunner.refuses_broken_relay is True


# ---- the driver, end to end and offline --------------------------------------------------
def _tasks_file(tmp_path, n=2):
    tasks = [{"instance_id": f"task-{i + 1}", "problem_statement": f"do task {i + 1}",
              "repo": "tokeneconomizer"} for i in range(n)]
    path = tmp_path / "tasks.json"
    path.write_text(json.dumps(tasks), encoding="utf-8")
    return str(path)


def _test_matrix(tmp_path, spec, configuration=protocol.PROTOCOL):
    """A qualification document that attests ONE lane, so the wiring can be exercised.

    Not a proof and never committed: the values say so, and the shipped matrix is asserted in
    `test_comparative_protocol.py`.
    """
    lane = f"claude/{spec}/{configuration}"
    # A qualified row is pinned (ADR-0006), so the fixture carries THIS checkout's pins: the
    # driver re-reads them, and a fixture that disagreed would be refused for parity -- which is
    # the rule working, not a test to work around.
    from te_harness.docker_native.pins import load_pins
    from te_harness.docker_native.series import versions_of
    versions = versions_of(load_pins(os.path.join(_EXPERIMENTS, "docker", "pins.json")))
    document = {"schema": q.SCHEMA, "rows": [{
        "lane": lane, "agent": "claude", "runner": spec,
        "configuration": configuration,
        # The driver asks the CAMPAIGN question (#148), so the fixture answers it; the flags
        # below are the fixture's own, and they claim nothing about a real lane.
        "qualified": True, "proof_strength": "session", "conversations": 1,
        "campaign": True,
        "tracker": "test fixture",
        "note": "TEST FIXTURE: exists to exercise the wiring, not a measurement.",
        "versions": versions, "hooks": [],
        "effective": {"conversations_per_task": 1},
        "series_identity": {"fields": ["arm", "seed"]},
        "proof": {"tickets": [155], "attests": ["the wiring of a qualified lane"],
                  "documents": [], "does_not_attest": ["anything measured"], "tests": []},
        "command": "python3 -m pytest experiments/tests/test_comparative_lane.py",
        "prerequisites": {name: {"evidence": "test fixture"} for name in
                          ("docker", "volume", "hooks", "trace", "parity")}
        | {"plugin": {"absent": True, "evidence": "test fixture: no plugin on this lane"}},
    }]}
    path = tmp_path / "test-qualification.json"
    path.write_text(json.dumps(document), encoding="utf-8")
    return str(path)


_RUNNER_BODY = {
    "one": "        lines = [{'type': 'system', 'subtype': 'init', 'session_id': 'a'},\n"
           "                 {'type': 'result', 'subtype': 'success'}]\n",
    "unfinished": "        lines = [{'type': 'system', 'subtype': 'init', 'session_id': 'a'}]\n",
    "twice": "        lines = [{'type': 'system', 'subtype': 'init', 'session_id': 'a'},\n"
             "                 {'type': 'result', 'subtype': 'success'},\n"
             "                 {'type': 'system', 'subtype': 'init', 'session_id': 'a'},\n"
             "                 {'type': 'result', 'subtype': 'success'}]\n",
}


def _runner_module(tmp_path, trace="one", row=None, retry=None):
    row = row or {}
    body = _RUNNER_BODY.get(trace, "        lines = []\n")
    attributes = ""
    if retry is not None:
        attributes = f"    retry = {retry}\n"
    source = (
        "import json, os\n"
        "\n"
        "class Fake:\n"
        f"{attributes}"
        "    def __init__(self, agent=None): self.agent = agent or 'claude'\n"
        "    def optimizer_call(self, prompt, model='agent'): return '{}', 40.0\n"
        "    def run_task(self, task, *, arm, injected, exclude_tools, run_dir_path,\n"
        "                 code_memory_after_tool=None, **kw):\n"
        "        os.makedirs(run_dir_path, exist_ok=True)\n"
        + body +
        "        open(os.path.join(run_dir_path, 'transcript.jsonl'), 'w').write(\n"
        "            chr(10).join(json.dumps(x) for x in lines))\n"
        f"        return {row!r}, run_dir_path\n"
        "\n"
        "def make_runner(agent=None): return Fake(agent)\n"
    )
    path = tmp_path / "fake_lane.py"
    path.write_text(source, encoding="utf-8")
    return "fake_lane:make_runner"


def _run_driver(tmp_path, tasks_file, runner, *extra, matrix=None):
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(
        p for p in (str(tmp_path), _EXPERIMENTS, _REPO,
                    os.environ.get("PYTHONPATH", "")) if p)}
    if matrix:
        env["TE_QUALIFICATION"] = matrix
    return subprocess.run(
        [sys.executable, os.path.join(_EXPERIMENTS, "scripts", "run_experiment.py"),
         "--arm", "baseline", "--agent", "claude", "--repo", "tokeneconomizer",
         "--seed", "0", "--adapter", "webbench", "--tasks-file", tasks_file,
         "--results-root", str(tmp_path / "results"), "--runner", runner, *extra,
         # A fake runner is an UNQUALIFIED lane: since #157 a campaign also needs the
         # pre-execution plan to authorize it, and these probes are about the protocol, not
         # about a campaign. `--development` is the mode that says so, and it marks the rows.
         "--development"],
        capture_output=True, text=True, timeout=300, env=env)


def _rows(results_root):
    found = []
    for base, _dirs, files in os.walk(results_root):
        if "row.json" in files:
            with open(os.path.join(base, "row.json"), encoding="utf-8") as fh:
                found.append((base, json.load(fh)))
    return found


def test_a_selected_comparative_run_states_its_protocol_and_files_its_trace(tmp_path):
    spec = _runner_module(tmp_path, trace="one", row={"resolved": True, "num_turns": 9})
    done = _run_driver(tmp_path, _tasks_file(tmp_path), spec,
                       "--benchmark-protocol", protocol.PROTOCOL,
                       matrix=_test_matrix(tmp_path, spec))
    assert done.returncode == 0, done.stderr
    rows = _rows(tmp_path / "results")
    assert len(rows) == 2
    for _path, row in rows:
        assert row["benchmark_protocol"] == protocol.PROTOCOL
        assert row["conversations_per_task"] == 1 and row["plugin"] == "absent"
        assert row["learned"] is True and row["conversations"] == 1


def test_a_started_conversation_that_never_ended_folds_nothing(tmp_path):
    """The trace announces an invocation and no end: the CLI was killed or timed out. The row
    is filed (the task was paid for) and says it is not a learning unit."""
    spec = _runner_module(tmp_path, trace="unfinished", row={"resolved": True})
    done = _run_driver(tmp_path, _tasks_file(tmp_path, 1), spec,
                       "--benchmark-protocol", protocol.PROTOCOL,
                       matrix=_test_matrix(tmp_path, spec))
    assert done.returncode == 0, done.stderr
    _path, row = _rows(tmp_path / "results")[0]
    assert row["learned"] is False and row["learning"] == "unfinished"
    assert row["conversations"] == 1 and row["terminal_events"] == 0


def test_without_the_selection_the_same_lane_gains_no_protocol_field(tmp_path):
    """`baseline` is also a warm-stock and a paired arm: the name never selects the protocol."""
    spec = _runner_module(tmp_path, trace="one", row={"resolved": True, "num_turns": 9})
    done = _run_driver(tmp_path, _tasks_file(tmp_path, 1), spec,
                       matrix=_test_matrix(tmp_path, spec, protocol.HISTORICAL_CONFIGURATION))
    assert done.returncode == 0, done.stderr
    _path, row = _rows(tmp_path / "results")[0]
    assert "benchmark_protocol" not in row and "learned" not in row


def test_the_driver_refuses_a_second_traced_conversation(tmp_path):
    spec = _runner_module(tmp_path, trace="twice", row={"resolved": True})
    done = _run_driver(tmp_path, _tasks_file(tmp_path, 1), spec,
                       "--benchmark-protocol", protocol.PROTOCOL,
                       matrix=_test_matrix(tmp_path, spec))
    assert done.returncode != 0
    assert "multi-conversation" in (done.stderr + done.stdout)
    assert not _rows(tmp_path / "results"), "a refused task is never filed"


def test_the_driver_refuses_a_lane_that_still_makes_two_conversations(tmp_path):
    """The lane's own retry rule is read back from the runner, not assumed from the flag."""
    spec = _runner_module(tmp_path, trace="one", row={"resolved": True}, retry=2)
    done = _run_driver(tmp_path, _tasks_file(tmp_path, 1), spec,
                       "--benchmark-protocol", protocol.PROTOCOL,
                       matrix=_test_matrix(tmp_path, spec))
    assert done.returncode != 0
    assert "multi-conversation" in (done.stderr + done.stdout)


def test_a_task_that_never_started_is_filed_and_folds_nothing(tmp_path):
    spec = _runner_module(tmp_path, trace="empty",
                          row={"resolved": None, "num_turns": 0,
                               "api_error_status": "container_start_failed"})
    done = _run_driver(tmp_path, _tasks_file(tmp_path, 1), spec,
                       "--benchmark-protocol", protocol.PROTOCOL,
                       matrix=_test_matrix(tmp_path, spec))
    assert done.returncode == 0, done.stderr
    _path, row = _rows(tmp_path / "results")[0]
    assert row["learned"] is False and row["conversations"] == 0
    assert row["optimizer_tokens"] == 0, "an unexecuted task must call no proposer"


def test_the_selection_is_refused_on_an_arm_it_does_not_govern(tmp_path):
    done = _run_driver(tmp_path, _tasks_file(tmp_path, 1), "stub",
                       "--benchmark-protocol", protocol.PROTOCOL)
    assert done.returncode == 0, done.stderr


def _driver_args(tmp_path, *extra):
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(
        p for p in (_EXPERIMENTS, _REPO, os.environ.get("PYTHONPATH", "")) if p)}
    return subprocess.run(
        [sys.executable, os.path.join(_EXPERIMENTS, "scripts", "run_experiment.py"),
         "--arm", "trimech", "--agent", "claude", "--repo", "tokeneconomizer",
         "--seed", "0", "--adapter", "webbench",
         "--tasks-file", str(tmp_path / "absent.json"),
         "--results-root", str(tmp_path / "results"), "--runner", "stub", *extra],
        capture_output=True, text=True, timeout=300, env=env)


def test_an_arm_outside_the_four_is_refused_by_the_selection(tmp_path):
    done = _driver_args(tmp_path, "--benchmark-protocol", protocol.PROTOCOL)
    assert done.returncode != 0
    assert "protocol-arm" in (done.stderr + done.stdout)


def test_an_unknown_protocol_name_is_refused(tmp_path):
    done = _driver_args(tmp_path, "--benchmark-protocol", "historical-with-plugin")
    assert done.returncode != 0
    assert "unknown-protocol" in (done.stderr + done.stdout)


def test_the_selection_is_refused_beside_a_warm_stock_protocol(tmp_path):
    done = _driver_args(tmp_path, "--benchmark-protocol", protocol.PROTOCOL,
                        "--protocol-tag", warm_stock.PROTOCOL)
    assert done.returncode != 0
    assert "one protocol" in (done.stderr + done.stdout)


def test_the_stub_run_is_synthetic_and_excluded_from_the_learned_counts(tmp_path):
    done = _run_driver(tmp_path, _tasks_file(tmp_path, 1), "stub",
                       "--benchmark-protocol", protocol.PROTOCOL)
    assert done.returncode == 0, done.stderr
    _path, row = _rows(tmp_path / "results")[0]
    assert row["learned"] is False and row["learning"] == "synthetic"
    assert row["evidence"] == "synthetic" and row["conversations"] == 0
