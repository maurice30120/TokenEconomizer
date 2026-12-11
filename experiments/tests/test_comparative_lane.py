"""The comparative lane: a runnable no-plugin Docker lane and ONE traced conversation (#155).

`tests/test_comparative_protocol.py` pins what the driver REFUSES. This module pins what it
ACCEPTS and what it can prove, because a protocol that only refuses is a protocol nobody can
run:

* `te_harness.comparative` is a real lane for the historical harness -- same image, same CLI,
  same official grader -- with no plugin install, and it refuses an agent it has no class for
  instead of falling back to the plugin-native one;
* Knowledge is delivered by the harness through `te_bench.knowledge_channel`'s socket, mounted
  into the container, with a probe that proves the registered command answers; a hook that
  never reaches the channel is a row that says so, never a silent zero;
* `te_bench.comparative.attest_task` reads `transcript.jsonl`: one conversation executed is one
  learning unit, a second invocation is refused, and a task that never ran is filed as
  `learned: false` -- folded by nothing, so the shared proposer's cadence does not advance.

No Docker, no model and no paid call: what is exercised here is the wiring, the trace reading
and the container-side programs, each against a fake that answers like the real thing.
"""
import json
import os
import subprocess
import sys

import pytest

from te_bench import comparative as protocol
from te_harness import comparative as lane
from te_harness.comparative import swebench as lane_swebench

_EXPERIMENTS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


# ---- traces ------------------------------------------------------------------------------
def _trace(run_dir, sessions, init_markers=True):
    """Write a transcript the way a CLI writes one, with `sessions` conversations in it."""
    os.makedirs(run_dir, exist_ok=True)
    lines = []
    for index, session in enumerate(sessions):
        if init_markers:
            lines.append({"type": "system", "subtype": "init", "session_id": session})
        lines.append({"type": "assistant", "session_id": session,
                      "message": {"content": [{"type": "text", "text": f"turn {index}"}]}})
        lines.append({"type": "result", "session_id": session, "num_turns": 12})
    with open(os.path.join(run_dir, "transcript.jsonl"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(json.dumps(line) for line in lines))
    return run_dir


def test_one_conversation_in_the_trace_is_one_learning_unit(tmp_path):
    """`#154`: a task executed is a finished conversation is one learning unit, and the
    proof is the trace -- a row's `retry` attribute is a declaration, not evidence."""
    run_dir = _trace(str(tmp_path / "run"), ["session-a"])
    fields = protocol.attest_task("knowledge-only", {"resolved": True, "num_turns": 12}, run_dir)
    assert fields["learned"] is True
    assert fields["conversations"] == 1
    assert fields["learning"] == "one-conversation"
    assert fields["benchmark_protocol"] == protocol.PROTOCOL
    assert fields["plugin"] == "absent"


def test_a_second_conversation_in_the_trace_is_refused(tmp_path):
    """A lane that retried, or whose spiral nudged, made a second learning unit inside one
    task. The trace shows it whatever the lane declared, so the row is refused."""
    run_dir = _trace(str(tmp_path / "run"), ["session-a", "session-b"])
    with pytest.raises(protocol.ComparativeRefusal) as refused:
        protocol.attest_task("baseline", {"resolved": False, "num_turns": 30}, run_dir)
    assert refused.value.code == "multi-conversation"
    assert "2 conversation(s)" in str(refused.value)


def test_the_trace_is_counted_from_init_markers_when_the_cli_omits_session_ids(tmp_path):
    """Claude announces a session with `system`/`init`; a CLI that omits the id still starts
    every conversation with the marker, so the count is not silently zero."""
    run_dir = _trace(str(tmp_path / "run"), ["", ""], init_markers=True)
    assert protocol.conversations_in_trace(run_dir)[0] == 2


def test_an_executed_task_with_no_trace_is_not_attested(tmp_path):
    """No trace, no conversation: `#154` refuses to call that a learning unit rather than
    folding a task nobody can show was executed."""
    run_dir = tmp_path / "run"
    os.makedirs(run_dir)
    (run_dir / "row.json").write_text("{}", encoding="utf-8")
    with pytest.raises(protocol.ComparativeRefusal) as refused:
        protocol.attest_task("inject-only", {"num_turns": 4}, str(run_dir))
    assert refused.value.code == "no-trace"


def test_a_task_that_never_ran_is_not_a_learning_unit(tmp_path):
    """A container that never started bought no conversation: it is filed, and it folds
    nothing -- so neither the cadence nor the shared proposer moves on it."""
    run_dir = str(tmp_path / "run")
    os.makedirs(run_dir)
    (tmp_path / "run" / "transcript.jsonl").write_text("", encoding="utf-8")
    fields = protocol.attest_task("knowledge-microskills",
                                  {"resolved": None, "num_turns": 0,
                                   "api_error_status": "container_start_failed"}, run_dir)
    assert fields["learned"] is False
    assert fields["conversations"] == 0
    assert fields["learning"] == "unexecuted"
    # an arm the protocol does not govern is untouched, whatever its trace looks like
    assert protocol.attest_task("trimech", {"resolved": None}, run_dir) is None


def test_a_spiral_guard_is_refused_as_a_second_conversation():
    """The retry `#154` removes can arrive through the mechanism too: a nudge re-invokes the
    agent in the same container. Refused before the task runs, not folded afterwards."""
    with pytest.raises(protocol.ComparativeRefusal) as refused:
        protocol.require_single_attempt({"spiral_guard": True, "max_turns": 80})
    assert refused.value.code == "multi-conversation"
    assert protocol.require_single_attempt({"max_turns": 80}) is True


# ---- the lane ----------------------------------------------------------------------------
def test_the_lane_refuses_an_agent_it_has_no_class_for():
    """`--agent vibe` has no historical in-container runner -- its CLI lives in the plugin
    lane -- so the refusal names the gap. It must never fall back to that lane."""
    with pytest.raises(RuntimeError) as refused:
        lane.make_runner(agent="vibe")
    message = str(refused.value)
    assert "no comparative" in message and "vibe" in message
    assert "not a substitute" in message


def test_the_lane_is_routed_for_the_historical_spec_and_nothing_else():
    """The routing rule is one spec wide: the historical SWE-bench factory for the four
    arms. Every other spec keeps its owner, so nothing else is silently rewritten."""
    assert lane.HISTORICAL_SPEC == "te_harness.swebench:make_runner"
    assert lane.build("te_harness.webbench:make_runner", arm="baseline") is None
    assert lane.build("te_harness.swebench:make_runner", arm="trimech") is None
    assert lane.build("stub", arm="baseline") is None


def test_the_lane_declares_what_the_protocol_asks_of_it(monkeypatch):
    """The class attributes the protocol reads, and the relay parameter that proves the
    runner CALLS the hook instead of swallowing it in `**run_kwargs`."""
    import inspect

    runner_class = lane.ComparativeClaudeRunner
    assert runner_class.plugin_learning is False
    assert runner_class.retry == protocol.CONVERSATIONS_PER_TASK
    assert "knowledge_after_tool" in inspect.signature(runner_class.run_task).parameters
    # and the protocol accepts it: no plugin on the lane, one conversation, relay named
    class Fake(runner_class):
        def __init__(self):                      # no CLI, no key, no container
            pass

    assert protocol.require_protocol("knowledge-microskills", Fake(),
                                     "te_harness.comparative:make_runner")


def test_the_lane_mounts_the_socket_directory_only_when_there_is_one():
    """A baseline task mounts nothing extra: the historical command is unchanged. A task
    with a channel mounts exactly the directory holding the socket, read-only."""
    runner = object.__new__(lane.ComparativeClaudeRunner)
    runner._knowledge_mount = None
    assert runner.extra_mounts() == []
    runner._knowledge_mount = "/tmp/te-knowledge-abc"
    assert runner.extra_mounts() == [f"/tmp/te-knowledge-abc:{lane_swebench.CONTAINER_DIR}:ro"]


def test_the_hook_entry_is_the_shape_the_cli_reads_and_matches_every_tool():
    """Nested, no matcher, one command: the plugin's own `hooks/hooks.json` shape, so the
    comparison cannot differ from the product about which calls Knowledge sees."""
    runner = object.__new__(lane.ComparativeClaudeRunner)
    entry = runner.knowledge_hook_entry("/usr/bin/python3 /tmp/hook.py /tmp/hook.sock")
    assert entry == {"hooks": [{"type": "command",
                                "command": "/usr/bin/python3 /tmp/hook.py /tmp/hook.sock",
                                "timeout": "60"}]}
    assert "matcher" not in entry


def test_the_registration_program_is_idempotent_and_keeps_other_hooks(tmp_path):
    """Run the container-side program for real, twice, over a settings file that already
    carries a `PreToolUse` guard: one `PostToolUse` entry, and the guard untouched."""
    settings = tmp_path / ".claude" / "settings.json"
    settings.parent.mkdir(parents=True)
    settings.write_text(json.dumps({"hooks": {"PreToolUse": [{"matcher": "Bash"}]}}),
                        encoding="utf-8")
    entry = {"hooks": [{"type": "command", "command": "/usr/bin/python3 /tmp/te_knowledge_hook.py"}]}
    program = lane_swebench.merge_program(entry)
    program_path = tmp_path / "install.py"
    program_path.write_text(program, encoding="utf-8")
    for _ in range(2):
        done = subprocess.run([sys.executable, str(program_path), str(settings)],
                              capture_output=True, text=True, timeout=60)
        assert done.returncode == 0, done.stderr
        assert "armed" in done.stdout
    document = json.loads(settings.read_text(encoding="utf-8"))
    assert document["hooks"]["PostToolUse"] == [entry]
    assert document["hooks"]["PreToolUse"] == [{"matcher": "Bash"}]


class _FakeExec:
    """Stands in for `docker exec`: answers the install with `armed`, the probe with what the
    channel would say, and counts the probes it was asked for."""

    def __init__(self, probe_answer):
        self.probe_answer = probe_answer
        self.scripts = []

    def __call__(self, name, script, timeout=300, workdir="/testbed"):
        self.scripts.append(script)
        if "te_knowledge_install.py" in script:
            return subprocess.CompletedProcess([], 0, "armed\n", "")
        if "te_knowledge_hook.py" in script:
            return subprocess.CompletedProcess([], 0, json.dumps(self.probe_answer), "")
        return subprocess.CompletedProcess([], 0, "/usr/bin/python3\n", "")


def _installed_runner(monkeypatch, probe_answer):
    runner = object.__new__(lane.ComparativeClaudeRunner)
    runner.scaffold_profile = type("P", (), {"home": "/tmp/agent-home"})()
    runner._exec = _FakeExec(probe_answer)
    runner._python_in = lambda name: "/usr/bin/python3"
    copied = []

    def fake_run(cmd, timeout=120, check=False):
        copied.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(lane_swebench.historical, "_run", fake_run)
    runner._copied = copied
    return runner


def test_a_relay_whose_probe_is_answered_by_the_channel_is_installed(monkeypatch):
    """The probe is the payload the channel echoes without counting, so a green install
    cannot inflate the row's counters -- and it is the only proof the command works."""
    runner = _installed_runner(monkeypatch, {lane_swebench.PROBE: True})
    assert runner._install_knowledge_hook("container-1") is True
    assert runner._copied and "docker" == runner._copied[0][0]
    assert any("te_knowledge_hook.py" in script for script in runner._exec.scripts)


def test_a_relay_that_answers_nothing_is_recorded_as_not_installed(monkeypatch):
    """`knowledge_hook` prints `{}` on a dead socket. A row that looked healthy there would
    be a Knowledge cell with no delivery channel, which is the failure to catch."""
    runner = _installed_runner(monkeypatch, {})
    assert runner._install_knowledge_hook("container-1") is False


# ---- the driver, end to end and offline ---------------------------------------------------
def _tasks_file(tmp_path, n=2):
    tasks = [{"instance_id": f"task-{i + 1}", "problem_statement": f"do task {i + 1}",
              "repo": "tokeneconomizer"} for i in range(n)]
    path = tmp_path / "tasks.json"
    path.write_text(json.dumps(tasks), encoding="utf-8")
    return str(path)


def _driver(tmp_path, tasks_file, *extra, arm="baseline"):
    return subprocess.run(
        [sys.executable, os.path.join(_EXPERIMENTS, "scripts", "run_experiment.py"),
         "--arm", arm, "--agent", "claude", "--repo", "tokeneconomizer",
         "--seed", "0", "--adapter", "webbench", "--tasks-file", tasks_file,
         "--results-root", str(tmp_path / "results"), "--runner", "stub", *extra],
        capture_output=True, text=True, timeout=300,
        env={**os.environ, "PYTHONPATH": os.pathsep.join(
            p for p in (_EXPERIMENTS, os.path.dirname(_EXPERIMENTS),
                        os.environ.get("PYTHONPATH", "")) if p)})


def _rows(results_root):
    found = []
    for base, _dirs, files in os.walk(results_root):
        if "row.json" in files:
            with open(os.path.join(base, "row.json"), encoding="utf-8") as fh:
                found.append((base, json.load(fh)))
    return found


def test_the_driver_runs_a_comparative_arm_offline_and_files_its_trace(tmp_path):
    """A real invocation of the driver on a comparative arm: the row states the protocol,
    the conversations the trace attests, and that this task was a learning unit."""
    done = _driver(tmp_path, _tasks_file(tmp_path))
    assert done.returncode == 0, done.stderr
    rows = _rows(tmp_path / "results")
    assert len(rows) == 2
    for _path, row in rows:
        assert row["benchmark_protocol"] == protocol.PROTOCOL
        assert row["conversations"] == 1 and row["learned"] is True
        assert row["conversations_per_task"] == 1
        assert row["plugin"] == "absent"


def test_the_driver_refuses_a_second_traced_conversation(tmp_path):
    """A runner that wrote two sessions into one task's trace is refused before the fold:
    the row is never filed as a comparative observation."""
    helper = tmp_path / "twice.py"
    helper.write_text(
        "import json, os\n"
        "class Twice:\n"
        "    def __init__(self, agent=None): self.agent = agent or 'claude'\n"
        "    def optimizer_call(self, prompt, model='agent'): return '{}', 0.0\n"
        "    def run_task(self, task, *, arm, injected, exclude_tools, run_dir_path,\n"
        "                 knowledge_after_tool=None, **kw):\n"
        "        os.makedirs(run_dir_path, exist_ok=True)\n"
        "        lines = [{'type': 'system', 'subtype': 'init', 'session_id': s}\n"
        "                 for s in ('a', 'b')]\n"
        "        open(os.path.join(run_dir_path, 'transcript.jsonl'), 'w').write(\n"
        "            chr(10).join(json.dumps(x) for x in lines))\n"
        "        return {'resolved': True, 'num_turns': 9}, run_dir_path\n"
        "def make_runner(agent=None): return Twice(agent)\n", encoding="utf-8")
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(
        p for p in (str(tmp_path), _EXPERIMENTS, os.path.dirname(_EXPERIMENTS)) if p)}
    done = subprocess.run(
        [sys.executable, os.path.join(_EXPERIMENTS, "scripts", "run_experiment.py"),
         "--arm", "baseline", "--agent", "claude", "--repo", "tokeneconomizer",
         "--seed", "0", "--adapter", "webbench", "--tasks-file", _tasks_file(tmp_path, 1),
         "--results-root", str(tmp_path / "results"), "--runner", "twice:make_runner"],
        capture_output=True, text=True, timeout=300, env=env)
    assert done.returncode != 0
    assert "multi-conversation" in (done.stderr + done.stdout)


def test_the_driver_files_an_unexecuted_task_without_learning_from_it(tmp_path):
    """A task whose container never started: filed, `learned: false`, and no proposer cost
    booked on its row -- the cadence did not move."""
    helper = tmp_path / "quiet.py"
    helper.write_text(
        "import os\n"
        "class Quiet:\n"
        "    def __init__(self, agent=None): self.agent = agent or 'claude'\n"
        "    def optimizer_call(self, prompt, model='agent'): return '{}', 40.0\n"
        "    def run_task(self, task, *, arm, injected, exclude_tools, run_dir_path,\n"
        "                 knowledge_after_tool=None, **kw):\n"
        "        os.makedirs(run_dir_path, exist_ok=True)\n"
        "        open(os.path.join(run_dir_path, 'transcript.jsonl'), 'w').close()\n"
        "        return {'resolved': None, 'num_turns': 0,\n"
        "                'api_error_status': 'container_start_failed'}, run_dir_path\n"
        "def make_runner(agent=None): return Quiet(agent)\n", encoding="utf-8")
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(
        p for p in (str(tmp_path), _EXPERIMENTS, os.path.dirname(_EXPERIMENTS)) if p)}
    done = subprocess.run(
        [sys.executable, os.path.join(_EXPERIMENTS, "scripts", "run_experiment.py"),
         "--arm", "baseline", "--agent", "claude", "--repo", "tokeneconomizer",
         "--seed", "0", "--adapter", "webbench", "--tasks-file", _tasks_file(tmp_path, 1),
         "--results-root", str(tmp_path / "results"), "--runner", "quiet:make_runner"],
        capture_output=True, text=True, timeout=300, env=env)
    assert done.returncode == 0, done.stderr
    rows = _rows(tmp_path / "results")
    assert len(rows) == 1
    _path, row = rows[0]
    assert row["learned"] is False and row["conversations"] == 0
    assert row["optimizer_tokens"] == 0
