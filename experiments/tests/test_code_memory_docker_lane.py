"""The Code Memory relay on the container lane: transport, registration, refusal.

The agent runs INSIDE the task container on this lane, so it shares no filesystem with the
driver and cannot see a unix socket. What it can reach is the runtime's host alias, and the
channel listens on the host's own loopback for it -- the same channel, the same answer rule,
the same counters, with one different address.

These tests pin what a real container run would otherwise be the only witness of:

  * the hook script takes both endpoint spellings, and a bare path keeps working, because a
    settings file written before this change is still a file the CLI reads;
  * the registration program merges into the event key THAT agent spells, once, without
    dropping a hook another tool already put there;
  * a lane the comparative protocol bound refuses the task when the relay cannot be armed,
    instead of returning `(None, False)` and filing a paid row that delivered nothing.

What they do NOT prove is that the CLI invokes the hook: that rests on the settings file, the
key and the entry shape, which each lane has to verify against the live CLI. A green probe
does not catch it, and no mock can.
"""
import json
import os
import socket
import subprocess
import sys

import pytest

from tokeneconomizer.code_memory.stage import CODE_MEMORY_HEADER
from te_bench.code_memory_channel import (DOCKER_HOST_ALIAS, CodeMemoryChannel,
                                        CodeMemoryChannelNotArmed)
from te_harness import swebench
from te_harness.guards import code_memory_hook
from te_harness.webbench import CodeMemoryChannelNotArmed as WebbenchNotArmed

BLOCK = CODE_MEMORY_HEADER + "\n- concat() joins the arrays it is given\n"


def _channel(tcp=True, path=None):
    def after_tool(tool, args=None, output="", *, workspace=None, ok=True):
        return BLOCK
    return CodeMemoryChannel(after_tool, "claude", path=path, tcp=tcp)


# ---- the transport ------------------------------------------------------------------------
def test_a_tcp_channel_answers_the_command_it_registered():
    """The probe runs the REGISTERED command and compares the echo: a port that accepts and
    then says nothing would look healthy to a connect-only check."""
    channel = _channel(tcp=True).start()
    try:
        assert channel.port
        assert channel.target.startswith("tcp:127.0.0.1:")
        assert channel.probe(sys.executable) is True
    finally:
        channel.stop()


def test_the_tcp_channel_is_bound_to_loopback_only():
    """The container reaches it through the runtime's host alias, which forwards to the host's
    loopback. A wider bind would put a Code Memory socket on every interface and buy nothing."""
    channel = _channel(tcp=True).start()
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.settimeout(2)
            probe.connect(("127.0.0.1", channel.port))
            probe.sendall(json.dumps({"__te_code_memory_probe__": True}).encode() + b"\n")
            assert json.loads(probe.recv(4096)) == {"__te_code_memory_probe__": True}
    finally:
        channel.stop()


def test_a_container_target_is_refused_for_a_unix_channel():
    """A unix socket bind-mounted into a container carries the PATH, not the socket: every call
    answers `{}`. The channel says so instead of letting a lane mount one and read zeros."""
    channel = _channel(tcp=False)
    with pytest.raises(RuntimeError, match="not reachable from a task container"):
        channel.container_target()
    channel.stop()


def test_the_host_alias_is_what_a_container_target_names():
    channel = _channel(tcp=True).start()
    try:
        assert channel.container_target() == f"tcp:{DOCKER_HOST_ALIAS}:{channel.port}"
        assert (channel.container_target("example.invalid")
                == f"tcp:example.invalid:{channel.port}")
    finally:
        channel.stop()


def test_the_refusal_is_one_exception_for_both_lanes():
    """A host lane and a container lane that both refuse must be catchable as one thing, or a
    caller ends up catching whichever module it imported first."""
    assert WebbenchNotArmed is CodeMemoryChannelNotArmed


# ---- the hook script ----------------------------------------------------------------------
def _answer(target, payload):
    done = subprocess.run([sys.executable, code_memory_hook.__file__, target],
                          input=json.dumps(payload), capture_output=True, text=True,
                          timeout=30)
    return done.returncode, json.loads(done.stdout or "{}")


@pytest.mark.parametrize("spelling", ["tcp", "unix", "bare path"])
def test_the_hook_reaches_the_channel_however_the_install_spelled_it(spelling):
    """`tcp:` and `unix:` are what this lane writes; a bare path is what every earlier install
    wrote, and it must keep working -- an operator's existing settings file is not migrated by
    a code change."""
    channel = _channel(tcp=(spelling == "tcp")).start()
    try:
        target = {"tcp": channel.target, "unix": channel.target,
                  "bare path": channel.path}[spelling]
        rc, answer = _answer(target, {"__te_code_memory_probe__": True})
        assert rc == 0
        assert answer == {"__te_code_memory_probe__": True}
    finally:
        channel.stop()


def test_a_tcp_target_that_names_nothing_answers_empty():
    """A closed port is "nothing this call brought", exactly like a dead unix socket: the hook
    may not become the agent's crash."""
    rc, answer = _answer("tcp:127.0.0.1:9", {"__te_code_memory_probe__": True})
    assert rc == 0
    assert answer == {}


# ---- the container registration -----------------------------------------------------------
def test_the_registration_program_merges_the_entry_under_the_key_it_is_given(tmp_path):
    """One program serves both hooks and both CLIs: the event key and the needle come from the
    caller, because `PostToolUse` on Claude and `postToolUse` on Copilot are different keys and
    a wrong one is a hook the CLI never fires. Merged, not replaced: a scaffold's own entry has
    to survive, and re-running the install may not stack a second copy."""
    path = tmp_path / "settings.json"
    path.write_text(json.dumps(
        {"hooks": {"PostToolUse": [{"hooks": [{"command": "a-scaffolds-hook"}]}]}}))
    entry = {"hooks": [{"type": "command",
                        "command": "python /tmp/agent-home/code_memory_hook.py tcp:host:1"}]}
    program = swebench.ClaudeSwebenchRunner._hook_merge_program(
        entry, "PostToolUse", "code_memory_hook")
    for _ in (1, 2):
        done = subprocess.run([sys.executable, "-c", program, str(path)],
                              capture_output=True, text=True, timeout=60)
        assert done.returncode == 0, done.stderr
        assert "armed" in done.stdout
        calls = json.loads(path.read_text())["hooks"]["PostToolUse"]
        assert calls[0] == {"hooks": [{"command": "a-scaffolds-hook"}]}
        assert len(calls) == 2          # the entry, appended exactly once


def test_the_claude_lane_registers_no_matcher_and_a_string_timeout():
    """Claude nests the entry and takes `"60"`. It also has to fire on Read/Grep/Edit, which is
    most of what Code Memory delivers on -- the guard's `Bash` matcher is a different question."""
    runner = object.__new__(swebench.ClaudeSwebenchRunner)
    runner.agent = "claude"
    entry = runner.code_memory_hook_entry("python k.py tcp:h:1")
    assert "matcher" not in entry
    assert entry["hooks"][0]["timeout"] == "60"


def test_the_copilot_lane_registers_its_own_key_and_a_numeric_timeout():
    """Given a string timeout this CLI rejects the whole settings document: the file loads,
    nothing is armed, and the counters read like a hook that never fired."""
    copilot = object.__new__(swebench.CopilotSwebenchRunner)
    copilot.agent = "copilot"
    entry = copilot.code_memory_hook_entry("python k.py tcp:h:1")
    assert entry["timeout"] == 60
    assert copilot.CODE_MEMORY_HOOK_KEY == "postToolUse"
    assert (copilot.code_memory_settings_path("te-probe-1")
            == f"{copilot.scaffold_profile.home}/.copilot/settings.json")


def test_the_entry_shape_has_one_owner_for_both_lanes():
    """The host and container lanes must not spell the hook differently: a wrong key or a
    string timeout on Copilot is a hook the CLI never fires, while the probe still passes."""
    from te_bench.code_memory_channel import CodeMemoryChannel
    from te_harness import webbench

    for agent in ("claude", "copilot"):
        host = object.__new__(webbench.WebBenchRunner)
        host.agent = agent
        box = object.__new__(swebench.ClaudeSwebenchRunner)
        box.agent = agent
        assert host.code_memory_hook_entry("cmd") == box.code_memory_hook_entry("cmd")
        assert box.code_memory_hook_entry("cmd") == CodeMemoryChannel.hook_entry(agent, "cmd")


# ---- the refusal --------------------------------------------------------------------------
def _bound_runner():
    """A Claude lane whose container calls are answered here, so only the RULE is under test."""
    runner = object.__new__(swebench.ClaudeSwebenchRunner)
    runner.agent = "claude"
    runner.comparative_protocol = "historical-no-plugin"
    return runner


def _armed(monkeypatch, runner, probe_answer, root="/host/tree"):
    monkeypatch.setattr(swebench, "_run",
                        lambda *a, **k: subprocess.CompletedProcess([], 0, "", ""))
    monkeypatch.setattr(runner, "_container_python", lambda name: "/usr/bin/python3")
    monkeypatch.setattr(runner, "_write_hook_entry", lambda *a, **k: True)
    monkeypatch.setattr(runner, "_export_tree", lambda name, run_dir: root)
    monkeypatch.setattr(runner, "_container_hook",
                        lambda name, argv, payload, timeout=60: (0, probe_answer))


# ---- the tree the agent read, on the host that verifies it ---------------------------------
def test_a_container_path_is_read_as_this_hosts_copy():
    """The agent reports `/testbed/x`; Code Memory verifies real bytes. Unmapped, the stage
    resolves no root and answers `{}` on every call while the counters climb."""
    channel = _channel(tcp=True)
    channel.mounts = {"/testbed": "/host/tree"}
    payload = {"cwd": "/testbed", "tool_name": "Read",
               "tool_input": {"file_path": "/testbed/pkg/concat.py"},
               "tool_response": {"content": "see /testbed/pkg/concat.py"}}
    local = channel.localise(payload)
    assert local["cwd"] == "/host/tree"
    assert local["tool_input"]["file_path"] == "/host/tree/pkg/concat.py"
    # the file's CONTENT is never rewritten: it is what Code Memory is asked to verify
    assert local["tool_response"]["content"] == "see /testbed/pkg/concat.py"
    assert payload["cwd"] == "/testbed"          # the caller's dict is untouched


def test_a_result_that_names_the_file_it_opened_has_that_path_rewritten_too():
    """A Vibe read's structured result carries `path` BESIDE `content`, and the read-time
    capture refuses a payload whose argument and result name two different absolute files --
    so an unrewritten result path silently captures nothing on every container run (#191).
    Only the path moves: the content is the bytes Code Memory verifies, and it is untouched."""
    channel = _channel(tcp=True)
    channel.mounts = {"/testbed": "/host/tree"}
    content = "def beta(value):\n    return value\n"
    payload = {"cwd": "/testbed", "tool_name": "file_system.read_file",
               "tool_input": {"file_path": "/testbed/pkg/concat.py"},
               "tool_output": {"path": "/testbed/pkg/concat.py", "content": content}}
    local = channel.localise(payload)
    assert local["tool_output"]["path"] == "/host/tree/pkg/concat.py"
    assert local["tool_output"]["content"] == content
    assert payload["tool_output"]["path"] == "/testbed/pkg/concat.py"


def test_a_path_no_mount_covers_is_left_exactly_as_it_was():
    """The stage then refuses the call, which is the honest outcome -- it must never resolve a
    path that means something else on this host."""
    channel = _channel(tcp=True)
    channel.mounts = {"/testbed": "/host/tree"}
    assert channel.localise({"cwd": "/somewhere/else"})["cwd"] == "/somewhere/else"


def test_a_parent_component_is_not_localized_lexically():
    """Live capture and fold both refuse to erase a traversal before proving its origin."""
    channel = _channel(tcp=True)
    channel.mounts = {"/testbed": "/host/tree"}
    payload = {"cwd": "/testbed/link/../secret.py",
               "tool_input": {"file_path": "/testbed-other/../testbed/secret.py"},
               "tool_output": {"path": "/testbed/link/../secret.py", "content": "secret\n"}}
    local = channel.localise(payload)
    assert local["cwd"] == payload["cwd"]
    assert local["tool_input"]["file_path"] == payload["tool_input"]["file_path"]
    assert local["tool_output"]["path"] == payload["tool_output"]["path"]
    assert local["tool_output"]["content"] == "secret\n"


def test_the_stage_is_handed_the_attested_root_not_the_container_path():
    seen = []

    def after_tool(tool, args=None, output="", *, workspace=None, ok=True):
        seen.append(workspace)
        return BLOCK

    channel = CodeMemoryChannel(after_tool, "claude", tcp=True, mounts={"/testbed": "/host/tree"})
    channel.mounts = {"/testbed": "/host/tree"}
    channel.answer({"hook_event_name": "PostToolUse", "cwd": "/testbed",
                    "tool_name": "Read", "tool_input": {"file_path": "/testbed/a.py"},
                    "tool_response": {"content": ""}})
    assert seen == ["/host/tree"]


def test_the_lane_attests_the_tree_it_exported(monkeypatch, tmp_path):
    """Attested BEFORE the agent runs, and it is the exported copy: that is what the fold and
    every contract are verified against."""
    runner = _bound_runner()
    _armed(monkeypatch, runner, '{"__te_code_memory_probe__": true}')
    attested = []

    class _Hook:
        def __call__(self, *a, **k):
            return BLOCK

        def attest_attempt(self, **kwargs):
            attested.append(kwargs)

    channel, installed = runner._open_code_memory_channel(
        "te-probe-1", _Hook(), str(tmp_path), "task-1")
    try:
        assert installed is True
        assert attested == [{"attempt_id": "task-1#attempt1", "index": 1,
                             "root": "/host/tree",
                             "transcript": os.path.join(str(tmp_path), "transcript.jsonl")}]
    finally:
        channel.stop()


def test_a_failing_tree_export_refuses_a_bound_run(monkeypatch):
    runner = _bound_runner()
    _armed(monkeypatch, runner, '{"__te_code_memory_probe__": true}')

    def boom(name, run_dir):
        raise RuntimeError("docker cp failed")
    monkeypatch.setattr(runner, "_export_tree", boom)
    with pytest.raises(CodeMemoryChannelNotArmed, match="paid"):
        runner._open_code_memory_channel("te-probe-1", lambda *a, **k: BLOCK, "/run", "t")


def test_a_bound_lane_refuses_the_task_when_the_relay_cannot_be_armed(monkeypatch):
    runner = _bound_runner()
    _armed(monkeypatch, runner, "{}")
    with pytest.raises(CodeMemoryChannelNotArmed, match="paid"):
        runner._open_code_memory_channel("te-probe-1", lambda *a, **k: BLOCK)


def test_an_unbound_lane_keeps_the_historical_rule(monkeypatch):
    """Outside the comparative protocol a failure still costs the task and flags the row --
    changing that would change every historical Code Memory run's behaviour."""
    runner = _bound_runner()
    runner.comparative_protocol = None
    _armed(monkeypatch, runner, "{}")
    assert runner._open_code_memory_channel("te-probe-1", lambda *a, **k: BLOCK) == (None, False)


def test_an_armed_relay_returns_the_channel_that_answered(monkeypatch):
    runner = _bound_runner()
    _armed(monkeypatch, runner, '{"__te_code_memory_probe__": true}')
    channel, installed = runner._open_code_memory_channel(
        "te-probe-1", lambda *a, **k: BLOCK)
    try:
        assert installed is True
        assert channel.calls == 0            # the probe never counts as a delivery
    finally:
        channel.stop()


def test_both_container_runners_declare_that_they_refuse_a_broken_relay():
    """`te_bench.comparative` reads this attribute before the first paid task: a harness that
    ignored the switch would look exactly like one that obeyed it."""
    assert swebench.ClaudeSwebenchRunner.refuses_broken_relay is True
    assert swebench.CopilotSwebenchRunner.refuses_broken_relay is True
