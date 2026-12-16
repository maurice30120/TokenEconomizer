"""The hook an agent lane runs, and the driver's Code Memory behind it.

The agent runs in its own process, so nothing it does can call the driver's Python hook: the
CLI executes `guards/code_memory_hook.py`, and that script's only job is to carry one
`PostToolUse` payload to the channel the driver serves and print back the answer. What these
tests pin:

  * the answer is in THIS agent's shape (the plugin's own host adapter), so the CLI puts it
    after the tool's result the way it puts the plugin's live hook's answer;
  * a call that names nothing Code Memory covers answers `{}` -- and so does a dead channel, so
    a broken socket can never look like a delivery;
  * the hook is bounded and always exits 0: it sits between the tool's result and the model's
    next turn, so it may not become the agent's latency or its crash;
  * the counters are the channel's, so a row can tell "no hook fired" from "a hook fired and
    brought nothing".
"""
import importlib.util
import json
import os
import socket
import subprocess
import sys
import time

import pytest

from tokeneconomizer.code_memory.stage import CODE_MEMORY_HEADER
from te_bench.code_memory_channel import CodeMemoryChannel, default_path
from te_harness import webbench as wb
from te_harness.guards import code_memory_hook

BLOCK = CODE_MEMORY_HEADER + "\n- concat() joins the arrays it is given\n"


def _channel(block=BLOCK, seen=None, agent="claude", path=None):
    """A channel over a recording stand-in for the driver's hook.

    The rule itself is Code Memory's and is pinned in `test_code_memory_wiring.py`; what this file
    pins is the transport around it, so the hook here records what it was handed and answers
    `block`.
    """
    def after_tool(tool, args=None, output="", *, workspace=None, ok=True):
        if seen is not None:
            seen.append({"tool": tool, "args": args, "output": output,
                         "workspace": workspace, "ok": ok})
        return block
    return CodeMemoryChannel(after_tool, agent, path=path)


def _claude(path, cwd):
    """A PostToolUse payload as Claude Code sends one (see plugin/hosts.py)."""
    return {"hook_event_name": "PostToolUse", "session_id": "s-1", "cwd": str(cwd),
            "tool_name": "Read", "tool_input": {"file_path": str(path)},
            "tool_response": {"content": "def concat(arrays): ..."}}


def _run_hook(command, payload, timeout=30):
    """Run the installed hook command as the CLI runs it: payload on stdin, answer on stdout."""
    return subprocess.run(command.split(), input=json.dumps(payload), capture_output=True,
                          text=True, timeout=timeout)


# ---- the answer ---------------------------------------------------------------------------
def test_the_answer_is_in_the_agents_own_hook_shape(tmp_path):
    """Claude Code reads `hookSpecificOutput.additionalContext`; Copilot reads a flat
    `additionalContext`. The channel speaks each agent's shape through the plugin's own
    adapter, so a lane cannot invent a third one."""
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    read = _claude(checkout / "concat.py", checkout)

    claude = _channel(agent="claude")
    assert claude.answer(read) == {"hookSpecificOutput": {
        "hookEventName": "PostToolUse", "additionalContext": BLOCK}}

    copilot = _channel(agent="copilot")
    assert copilot.answer(read) == {"additionalContext": BLOCK}


def test_the_hook_is_asked_about_the_workspace_the_agent_reports(tmp_path):
    """Proofs are verified against the revision the agent sees, so the call reaches Code Memory
    with the CLI's own `cwd` and its own reading of the result -- a failed call is reported as
    failed, exactly as the plugin's live hook reads it."""
    seen = []
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    payload = _claude(checkout / "concat.py", checkout)
    _channel(seen=seen).answer(payload)
    assert seen == [{"tool": "Read", "args": {"file_path": str(checkout / "concat.py")},
                     "output": "def concat(arrays): ...",
                     "workspace": str(checkout), "ok": True}]

    # Claude Code reports a failed call on PostToolUseFailure -- an `error` string and no
    # `tool_response` -- and the plugin reads the exit code out of it
    failed = {"hook_event_name": "PostToolUseFailure", "session_id": "s-1",
              "cwd": str(checkout), "tool_name": "Bash",
              "tool_input": {"command": "pytest -q"},
              "error": "Exit code 2\n2 failed, 5 passed"}
    _channel(seen=seen).answer(failed)
    assert seen[-1]["ok"] is False and seen[-1]["tool"] == "Bash"


def test_a_call_that_names_nothing_answers_empty(tmp_path):
    """Nothing is delivered before a tool call or for a call Code Memory has nothing for: the
    answer is an empty object, which the CLI reads as "no extra context"."""
    channel = _channel(block="")
    assert channel.answer(_claude(tmp_path / "concat.py", tmp_path)) == {}
    assert channel.calls == 1 and channel.chars == 0


def test_the_channel_counts_what_it_answered(tmp_path):
    """A row must be able to tell "the hook never fired" from "the hook fired and delivered
    nothing": the counters are kept here, where both facts are visible."""
    channel = _channel()
    channel.answer(_claude(tmp_path / "a.py", tmp_path))
    channel.answer(_claude(tmp_path / "b.py", tmp_path))
    assert (channel.calls, channel.chars) == (2, 2 * len(BLOCK))


# ---- the process boundary ------------------------------------------------------------------
def test_the_installed_hook_command_carries_the_call_to_the_driver(tmp_path):
    """End to end through the real script: the payload on stdin comes back as the agent's
    answer on stdout, so the CLI has something to append after the tool's result."""
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    with _channel() as channel:
        done = _run_hook(channel.hook_command(sys.executable),
                         _claude(checkout / "concat.py", checkout))
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout)["hookSpecificOutput"]["additionalContext"] == BLOCK
    assert channel.calls == 1


def test_a_dead_channel_answers_empty_and_never_blocks_the_agent(tmp_path):
    """The driver's job can have died, or never started. The hook then answers `{}` and exits
    0: an error there is reported by the CLI while the agent keeps going, which is worse than
    an answer that brings nothing -- and it would look identical on the row."""
    channel = _channel()            # never started: the socket does not exist
    started = time.time()
    done = _run_hook(channel.hook_command(sys.executable), {"tool_name": "Read"})
    assert done.returncode == 0
    assert json.loads(done.stdout) == {}
    assert time.time() - started < 10.0

    # a channel that answered and then stopped, which is the end of every task
    with _channel() as live:
        assert _run_hook(live.hook_command(sys.executable),
                         {"tool_name": "Read"}).returncode == 0
    assert json.loads(_run_hook(live.hook_command(sys.executable),
                                {"tool_name": "Read"}).stdout) == {}


def test_a_hung_up_driver_is_also_an_empty_answer(tmp_path):
    """Half-open sockets are what a killed driver leaves behind. The hook's wait is bounded, so
    the agent gets its turn back rather than waiting out the CLI's own hook timeout."""
    path = default_path()          # short enough for AF_UNIX, as the channel's own is
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(path)
    srv.listen(1)
    try:
        assert code_memory_hook.main(["code_memory_hook", path],
                                   _Stdin(json.dumps({"tool_name": "Read"}))) == "{}"
    finally:
        srv.close()


def test_a_malformed_payload_is_an_empty_answer():
    """A script that raises on an unexpected event would be reported by the CLI on every turn
    of the run, so anything unreadable is simply "nothing this call brought"."""
    assert code_memory_hook.main(["code_memory_hook", "/nonexistent/hook.sock"],
                               _Stdin("{not json")) == "{}"
    assert code_memory_hook.main([], _Stdin("{}")) == "{}"


class _Stdin:
    """Stands in for the CLI's stdin in the direct-script tests."""

    def __init__(self, text):
        self._text = text

    def read(self):
        return self._text


def test_the_script_is_stdlib_only():
    """It is executed as a loose file with the agent's workspace as cwd, where this repository
    is not importable -- the net guard's constraint, and the reason both are plain scripts."""
    source = open(code_memory_hook.__file__, encoding="utf-8").read()
    imported = {line.split()[1].split(".")[0] for line in source.splitlines()
                if line.startswith("import ")}
    assert imported <= set(sys.stdlib_module_names), imported


@pytest.mark.parametrize("agent", ["claude", "copilot"])
def test_both_code_memory_hosts_have_a_channel(agent, tmp_path):
    """Code Memory is documented for Claude Code and Copilot on this lane. A host with no
    adapter is refused rather than served with a guessed shape."""
    assert _channel(agent=agent).answer(_claude(tmp_path / "a.py", tmp_path))
    with pytest.raises(RuntimeError, match="no Code Memory delivery channel"):
        _channel(agent="codex")


# ---- the lane that runs the agent ----------------------------------------------------------
def _stub(agent="claude", cls=None):
    """A runner instance without construction: `__init__` probes a CLI, credentials and an
    endpoint, and nothing under test here depends on any of them (the same stand-in
    `test_copilot_webbench.py` uses)."""
    runner = object.__new__(cls or wb.WebBenchRunner)
    runner.agent = agent
    runner.scaffold = None
    runner.keep_workspaces = False
    return runner


def _hook_in(settings_path, key="PostToolUse"):
    """The Code Memory entries a lane registered, under the event key THAT agent spells."""
    settings = json.loads(open(settings_path, encoding="utf-8").read())
    return [entry for entry in settings["hooks"][key] if "code_memory_hook" in json.dumps(entry)]


def test_the_lane_registers_the_hook_in_the_file_the_agent_reads(tmp_path):
    """The whole point of the wiring: on a Code Memory arm the task's settings file carries a
    `PostToolUse` entry, and running that entry -- as the CLI does, payload on stdin -- brings
    back the block the driver's Code Memory answered with."""
    home, run_dir = tmp_path / "home", tmp_path / "run"
    run_dir.mkdir()
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    runner = _stub()
    channel, installed = runner._open_code_memory_channel(
        _channel().after_tool, str(home), str(run_dir))
    try:
        assert installed is True
        entries = _hook_in(home / ".claude" / "settings.json")
        assert len(entries) == 1
        # no matcher: every tool call reaches Code Memory, not only the shell ones
        assert "matcher" not in entries[0]
        done = _run_hook(entries[0]["hooks"][0]["command"],
                         _claude(checkout / "concat.py", checkout))
        assert json.loads(done.stdout)["hookSpecificOutput"]["additionalContext"] == BLOCK
        assert channel.calls == 1
    finally:
        channel.stop()


def test_the_lanes_hook_does_not_evict_one_already_there(tmp_path):
    """A scaffold (rtk, say) registers its own `PostToolUse`. The Code Memory entry is appended
    beside it, and a re-registration replaces only its own -- two entries would run two hooks,
    one of them always answering nothing."""
    home, run_dir = tmp_path / "home", tmp_path / "run"
    run_dir.mkdir()
    settings_path = home / ".claude" / "settings.json"
    settings_path.parent.mkdir(parents=True)
    scaffold_entry = {"hooks": [{"type": "command", "command": "rtk hook"}]}
    settings_path.write_text(json.dumps({"hooks": {"PostToolUse": [scaffold_entry]}}))

    runner = _stub()
    first, _ = runner._open_code_memory_channel(_channel().after_tool, str(home), str(run_dir))
    second, _ = runner._open_code_memory_channel(_channel().after_tool, str(home), str(run_dir))
    try:
        calls = json.loads(settings_path.read_text())["hooks"]["PostToolUse"]
        assert calls[0] == scaffold_entry, "the scaffold's hook must survive untouched"
        assert len(_hook_in(settings_path)) == 1
        assert second.path in json.dumps(_hook_in(settings_path)), (
            "the entry must name THIS channel's socket, not the previous task's")
    finally:
        first.stop()
        second.stop()


def test_the_copilot_lane_registers_where_that_cli_reads(tmp_path):
    """Copilot reads `$COPILOT_HOME/settings.json`, never `.claude/`, so the lane that runs it
    registers there -- the file the CLI actually reads is the only useful answer."""
    home, run_dir = tmp_path / "home", tmp_path / "run"
    run_dir.mkdir()
    runner = _stub(agent="copilot", cls=wb.CopilotWebBenchRunner)
    channel, installed = runner._open_code_memory_channel(
        _channel(agent="copilot").after_tool, str(home), str(run_dir))
    try:
        assert installed is True
        assert _hook_in(run_dir / ".copilot-home" / "settings.json", key="postToolUse")
        assert not (home / ".claude" / "settings.json").exists()
    finally:
        channel.stop()


def test_an_arm_without_code_memory_starts_no_channel_and_writes_nothing(tmp_path):
    """Every historical arm takes this path: no listener, no settings file, no new row field."""
    home, run_dir = tmp_path / "home", tmp_path / "run"
    run_dir.mkdir()
    assert _stub()._open_code_memory_channel(None, str(home), str(run_dir)) == (None, False)
    assert not (home / ".claude" / "settings.json").exists()


def test_a_channel_that_cannot_answer_is_reported_not_assumed(tmp_path):
    """A hook that does not answer its probe delivers nothing, and the row must say so rather
    than read like an arm whose Code Memory was simply never relevant. The script answers `{}`
    on a dead socket, so a probe that settled for that would call every broken lane healthy."""
    channel = _channel()                 # never started
    assert channel.probe(sys.executable) is False
    with _channel() as live:
        assert live.probe(sys.executable) is True
    assert live.probe(sys.executable) is False      # stopped: the socket is gone


# ---- the driver's own gate ----------------------------------------------------------------
def test_the_driver_accepts_both_lanes_that_deliver_code_memory():
    """`require_code_memory_channel` exists so a runner that swallows the hook cannot wear an
    arm's name. Both historical lanes now name it: Web-Bench relays over a unix socket on the
    host, SWE-bench over a loopback TCP port behind the container's host alias (#154/#155)."""
    driver = _driver_module()
    driver.require_code_memory_channel(_stub(), "te_harness.webbench:make_runner")
    driver.require_code_memory_channel(_swebench_runner(),
                                    "te_harness.swebench:make_runner")


def test_the_driver_still_refuses_a_runner_that_swallows_the_hook():
    """A `**run_kwargs` signature is what a harness that drops the hook looks like: the arm
    would file rows that read like a Code Memory cell with nothing injected."""
    driver = _driver_module()

    class _Swallows:
        agent = "claude"

        def run_task(self, task, *, arm, injected, **run_kwargs):
            return {}, ""

    with pytest.raises(SystemExit, match="code_memory_after_tool"):
        driver.require_code_memory_channel(_Swallows(), "te_harness.swebench:make_runner")


def test_the_driver_refuses_an_agent_with_no_code_memory_channel():
    """Code Memory is documented for a list of hosts and answers in each agent's own shape, so
    a lane on another agent cannot deliver it however its hooks are registered."""
    driver = _driver_module()
    with pytest.raises(SystemExit, match="no Code Memory delivery channel"):
        driver.require_code_memory_channel(_stub(agent="codex"),
                                        "te_harness.swebench:make_runner")


def _swebench_runner():
    from te_harness import swebench
    return object.__new__(swebench.ClaudeSwebenchRunner)


def _driver_module():
    """`scripts/run_experiment.py` as a module, loaded the way the wiring tests load it."""
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "scripts", "run_experiment.py")
    spec = importlib.util.spec_from_file_location("_run_experiment_channel", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_copilot_lane_speaks_copilot_hook_shapes(tmp_path):
    """Copilot keys the event camelCase and takes a FLAT entry; Claude Code nests it under
    `PostToolUse`. A lane that inherited the Claude shape would write a hook this CLI never
    fires, and the probe would still pass -- the row would read `installed: true` over an arm
    that delivers nothing for the whole series."""
    home, run_dir = tmp_path / "home", tmp_path / "run"
    run_dir.mkdir()
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    runner = _stub(agent="copilot", cls=wb.CopilotWebBenchRunner)
    channel, installed = runner._open_code_memory_channel(
        _channel(agent="copilot").after_tool, str(home), str(run_dir))
    try:
        assert installed is True
        hooks = json.loads((run_dir / ".copilot-home" / "settings.json").read_text())["hooks"]
        entry = hooks["postToolUse"][0]
        assert "PostToolUse" not in hooks and "PreToolUse" not in hooks
        # FLAT: the handler sits at the entry's own level, not under a nested `hooks` list
        assert entry["type"] == "command" and "hooks" not in entry
        # The CLI validates `timeout` as a NUMBER. Given the `"60"` Claude Code accepts, it
        # rejects the WHOLE settings document -- the net guard's entry with it -- so nothing
        # is armed and a live row reads exactly like a lane whose hooks never had to fire
        # (verified live on 1.0.119: "hooks.postToolUse[0].timeout: timeout must be a number").
        assert entry["timeout"] == 60, "a string timeout disarms this CLI's whole settings file"
        done = _run_hook(entry["command"], _claude(checkout / "concat.py", checkout))
        assert json.loads(done.stdout)["additionalContext"] == BLOCK
    finally:
        channel.stop()


# ---- what the fold reads afterwards ---------------------------------------------------------
def test_a_code_memory_task_keeps_the_revision_the_fold_must_verify(tmp_path):
    """The fold runs AFTER `run_task` returns and verifies every proof against a revision root.
    Deleting the attempt's checkout at the verdict -- the default -- leaves it verifying against
    a path that is gone: every proof refused, nothing learned, nothing delivered for the rest of
    the series, and no field on the row to say why. So a Code Memory task keeps its attempts and
    states the last one for the fold, which re-verifies an earlier attempt's refs against it."""
    workspace = tmp_path / "ws-attempt1"
    workspace.mkdir()
    (workspace / "app.ts").write_text("export const a = 1\n")

    historical = {}
    _stub()._discard_workspace(historical, None, str(workspace))
    assert not workspace.exists(), "an arm without Code Memory still deletes its checkout"
    assert historical == {}, "and records nothing new"

    row = {}
    kept = tmp_path / "ws-attempt2"
    kept.mkdir()
    (kept / "app.ts").write_text("export const a = 2\n")
    _stub()._discard_workspace(row, _channel(), str(kept))
    assert (kept / "app.ts").is_file(), "a Code Memory task keeps the tree its fold must read"
    assert row["code_memory_workspace"] == str(kept)


def test_a_shell_call_whose_command_is_only_in_its_result_still_reaches_the_driver(tmp_path):
    """A host whose only record of a shell command is the tool's own structured result would
    make every such call nameless: the channel answers, the counters climb, and Code Memory is
    handed a call that names nothing -- 78 calls and one injectable stock delivered zero
    characters on a measured task (#174).

    The command is offered as the call's input when the payload carries none. What the tool
    returned keeps its own bytes: only the call's statement is filled in.
    """
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    seen = []
    shell = _channel(agent="vibe", seen=seen)
    payload = {"hook_event_name": "post_tool", "cwd": str(checkout),
               "tool_name": "file_system.bash", "tool_input": {},
               "tool_response": {"command": "cat concat.py", "returncode": 0,
                                 "stdout": "x", "stderr": ""}}
    assert shell.answer(payload)
    assert seen[0]["args"] == {"command": "cat concat.py"}


def test_a_call_that_states_its_own_input_is_handed_over_untouched(tmp_path):
    """The command a payload already names wins: nothing is filled in beside it."""
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    seen = []
    shell = _channel(agent="vibe", seen=seen)
    payload = {"hook_event_name": "post_tool", "cwd": str(checkout),
               "tool_name": "file_system.bash", "tool_input": {"command": "grep -n x concat.py"},
               "tool_response": {"command": "cat concat.py", "returncode": 0}}
    shell.answer(payload)
    assert seen[0]["args"] == {"command": "grep -n x concat.py"}
