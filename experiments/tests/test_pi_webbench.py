"""The pi Web-Bench lane: the four things that are pi's alone, pinned.

Nothing here runs the agent. What must not drift is the surface the lane builds: the argv it
launches (pinned provider/model, isolated agent dir, no session), the environment it hands the
child (no inherited `PI_*`, or every task would attach to the operator's own session), the
accounting it reads out of `--mode json`, and the refusal to run an arm it cannot host.
"""
import json
import os
import subprocess

import pytest

from te_harness import pi, webbench as wb


def _stub(tmp_path, **kw):
    """A runner without construction: `__init__` probes the CLI, and none of these need it.

    The attributes beyond the launch surface are what `_write_run_config` reads, so a test
    can record the effective configuration exactly as a task-run does.
    """
    r = object.__new__(wb.PiWebBenchRunner)
    r.agent = "pi"
    r.model = kw.get("model", "deepseek-v4-1-flash-1017")
    r.provider = kw.get("provider", "mistral")
    r.effort = kw.get("effort", "high")
    r.pi = "/usr/bin/true"
    r.agent_bin = r.pi
    r.cli_version = "pi 1.7.0"
    r.routing_base = f"pi:{r.provider}"
    r.optimizer_model = r.model
    r.optimizer_transport = "cli"
    r.task_timeout = 5
    r.verdict_timeout = 30
    r.start_timeout = 30
    r.retry = 2
    r.max_workers = 4
    r.node = "/usr/bin/node"
    r.repo = "/wb"
    r.scaffold = None
    r.scaffold_name = None
    r._guard_path = None
    r._code_memory_socket = None
    r._stream_broken = False          # `run_task` reads it before the first attempt
    r.protected_tools = pi.PROTECTED_TOOLS
    return r


class _P:
    """A Popen stand-in that records the argv and environment it was handed."""

    seen = {}
    lines = ()
    rc = 0
    stderr_text = ""

    def __init__(self, cmd, **kw):
        _P.seen = {"argv": list(cmd), "env": dict(kw.get("env") or {}), "cwd": kw.get("cwd")}
        self.pid = 1
        self.stdin = None
        self.stdout = iter(list(self.lines))
        self.stderr = type("R", (), {"read": lambda s: self.stderr_text})()
        self.returncode = self.rc

    def wait(self, timeout=None):
        return self.rc

    def kill(self):
        pass

    def poll(self):
        return self.rc


def _popen_stub(lines, rc, stderr_text=""):
    """A `_P` that streams `lines` and exits with `rc` (negative = killed by a signal)."""
    return type("_StreamP", (_P,), {"lines": list(lines), "rc": rc,
                                    "stderr_text": stderr_text})


# ---- the launch ----------------------------------------------------------------------
def test_the_argv_pins_the_provider_the_model_and_an_isolated_config_dir(tmp_path):
    argv = pi.build_argv("go", binary="pi", agent_dir_path=str(tmp_path),
                         model="deepseek-v4-1-flash-1017", provider="mistral",
                         thinking="high", extra=())
    assert argv[:2] == ["pi", "-p"]
    assert "--no-session" in argv, "a task-run must never attach to an existing session"
    assert argv[argv.index("--agent-dir") + 1] == str(tmp_path)
    assert argv[argv.index("--provider") + 1] == "mistral"
    assert argv[argv.index("--model") + 1] == "deepseek-v4-1-flash-1017"
    assert argv[argv.index("--thinking") + 1] == "high"
    # Nothing the other lanes do not also cost: MCP, skills and templates are off.
    for flag in ("--no-mcp", "--no-skills", "--no-prompt-templates"):
        assert flag in argv
    # With no extension the agent loads none at all.
    assert "--no-extensions" in argv and "-e" not in argv


def test_an_extension_is_loaded_instead_of_disabling_them(tmp_path):
    """`--no-extensions` would kill the guard the lane just installed, so the two are
    alternatives, never both."""
    hook = tmp_path / "pi_hooks.mjs"
    hook.write_text("export default function () {}\n")
    argv = pi.build_argv("go", binary="pi", agent_dir_path=str(tmp_path),
                         model="m", provider="mistral", extensions=[str(hook)])
    assert argv[argv.index("-e") + 1] == str(hook)
    assert "--no-extensions" not in argv


def test_the_code_memory_lane_lets_pi_write_the_attempts_own_session(tmp_path, monkeypatch):
    """#73: an attempt's transcript is the session PI writes, never a reconstruction of its
    stream. The lane names that file (`PI_SESSION_FILE`) and drops `--no-session` so pi may
    write it -- and it replaces any inherited handle, which would point at the operator's own
    session."""
    monkeypatch.setattr(subprocess, "Popen", _P)
    monkeypatch.setenv("PI_SESSION_FILE", "/tmp/operator-session.jsonl")
    ws = tmp_path / "run" / "workspace"
    ws.mkdir(parents=True)
    r = _stub(tmp_path)
    session = str(tmp_path / "session-attempt1.jsonl")
    record = type("R", (), {"session_file": session, "write": lambda self, line: None,
                            "flush": lambda self: None})()
    r._segment(str(ws), "go", record, [], 80, None)
    assert "--no-session" not in _P.seen["argv"], "pi must be allowed to record the attempt"
    assert _P.seen["env"]["PI_SESSION_FILE"] == session
    # And a lane that attests nothing keeps the isolation: no session of its own, none inherited.
    _P.seen = {}
    with open(tmp_path / "t.jsonl", "w") as fh:
        r._segment(str(ws), "go", fh, [], 80, None)
    assert "--no-session" in _P.seen["argv"]
    assert "PI_SESSION_FILE" not in _P.seen["env"]


def test_a_task_segment_never_inherits_the_operators_pi_session(tmp_path, monkeypatch):
    """This harness runs pi inside pi. Inherited PI_SESSION_FILE / PI_MODEL would make the
    child write into the operator's own session and bill a model the lane did not pin."""
    monkeypatch.setattr(subprocess, "Popen", _P)
    monkeypatch.setenv("PI_SESSION_FILE", "/tmp/operator-session.jsonl")
    monkeypatch.setenv("PI_MODEL", "some-other-model")
    ws = tmp_path / "run" / "workspace"
    ws.mkdir(parents=True)
    r = _stub(tmp_path)
    with open(tmp_path / "t.jsonl", "w") as fh:
        r._segment(str(ws), "go", fh, [], 80, None)
    env = _P.seen["env"]
    assert not [k for k in env if k.startswith("PI_")], \
        f"the child inherited PI_* variables: {[k for k in env if k.startswith('PI_')]}"
    assert _P.seen["cwd"] == str(ws)
    # The lane's own knobs travel separately, so they cannot be confused with a session.
    assert "TE_PI_NET_GUARD" not in env or r._guard_path is not None


# ---- what the launch refuses to guess ---------------------------------------------------
def test_an_explicit_pi_bin_that_is_not_executable_fails_instead_of_falling_back(
        monkeypatch, tmp_path):
    """`PI_BIN` is the binary the operator NAMED. Falling through to the managed install or
    to PATH would run a CLI nobody asked for while `run_config.json` records the pinned
    model, so the launch would look healthy and describe a binary it did not use."""
    bogus = tmp_path / "pi-not-executable"
    bogus.write_text("#!/bin/sh\nexit 0\n")          # present, readable, NOT executable
    monkeypatch.setenv("PI_BIN", str(bogus))
    with pytest.raises(RuntimeError, match="PI_BIN"):
        pi.pi_bin()


def test_a_missing_explicit_pi_bin_is_refused_by_name(monkeypatch, tmp_path):
    monkeypatch.setenv("PI_BIN", str(tmp_path / "no-such-pi"))
    with pytest.raises(RuntimeError) as e:
        pi.require_install()                          # what the runner constructs first
    assert "PI_BIN" in str(e.value) and "no-such-pi" in str(e.value)


def test_a_valid_explicit_pi_bin_is_the_one_that_wins(monkeypatch, tmp_path):
    exe = tmp_path / "pi"
    exe.write_text("#!/bin/sh\nexit 0\n")
    exe.chmod(0o755)
    monkeypatch.setenv("PI_BIN", str(exe))
    assert pi.pi_bin() == str(exe)


def test_an_unprefixed_model_with_no_provider_is_refused_rather_than_guessed(monkeypatch):
    """The DeepSeek lane: `deepseek-v4-1-flash-1017` names no vendor, so only
    `TE_PI_PROVIDER` can say what it is billed to. A silent default would record one
    provider for a run that may have billed another."""
    monkeypatch.delenv("TE_PI_PROVIDER", raising=False)
    with pytest.raises(RuntimeError, match="TE_PI_PROVIDER"):
        pi.provider_for("deepseek-v4-1-flash-1017")


def test_a_vendor_prefixed_model_carries_its_own_provider(monkeypatch):
    monkeypatch.delenv("TE_PI_PROVIDER", raising=False)
    assert pi.provider_for("mistral/deepseek-v4-1-flash-1017") == "mistral"


def test_an_explicit_provider_wins_over_the_models_prefix(monkeypatch):
    """The operator's explicit pin is the authority: it is what the campaign validated."""
    monkeypatch.setenv("TE_PI_PROVIDER", "deepseek")
    assert pi.provider_for("mistral/deepseek-v4-1-flash-1017") == "deepseek"


def test_run_config_records_the_provider_model_binary_and_effort_actually_used(tmp_path):
    """The effective configuration, on the artifact a campaign reader keeps: the shared
    fields cannot say WHICH provider the CLI was pinned to, and that decides the bill."""
    class _Sess:
        config_path = "/wb/_webbench_calculator/evaluator_config.json"
        log_path = "/wb/_webbench_calculator/eval.log"
        hash = "deadbeef"

    r = _stub(tmp_path)
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    r._write_run_config(str(run_dir), {"instance_id": "calculator-1",
                                       "repo": "web-bench/calculator"},
                        "baseline", "", [], 80, {}, _Sess(), "calculator")
    cfg = json.loads((run_dir / "run_config.json").read_text())
    assert cfg["pi"] == {"binary": "/usr/bin/true", "cli_version": "pi 1.7.0",
                         "provider": "mistral",
                         "model": "deepseek-v4-1-flash-1017", "thinking": "high"}
    # The historical keys are unchanged, so an existing reader still finds what it reads.
    assert cfg["agent"] == "pi" and cfg["model"] == "deepseek-v4-1-flash-1017"
    assert cfg["routing"]["base_url"] == "pi:mistral"
    assert cfg["agent_bin"] == "/usr/bin/true"


# ---- the accounting -------------------------------------------------------------------
_STREAM = [
    {"type": "tool_execution_start", "toolName": "bash", "args": {"command": "ls"}},
    {"type": "turn_end", "message": {"stopReason": "tool_use",
                                     "usage": {"input": 1000, "output": 50, "cacheRead": 4000,
                                               "cacheWrite": 200, "cost": {"total": 0.0125}}}},
    {"type": "turn_end", "message": {"stopReason": "stop",
                                     "usage": {"input": 10, "output": 20, "cacheRead": 5000,
                                               "cacheWrite": 0, "cost": {"total": 0.0025}}}},
]


def test_the_stream_reports_tokens_and_the_vendors_own_cost():
    lines = [json.dumps(e) for e in _STREAM] + ["", "not json"]
    usage = pi.parse_stream(lines)
    assert usage["input_tokens"] == 1010
    assert usage["output_tokens"] == 70
    assert usage["cache_read_input_tokens"] == 9000
    assert usage["cache_creation_input_tokens"] == 200
    assert usage["num_turns"] == 2 and usage["n_api_calls"] == 2
    assert usage["tokens_source"] == "json_stream"
    assert usage["cost_usd_vendor"] == pytest.approx(0.015)
    assert usage["tool_calls"][0]["tool"] == "bash"
    assert usage["is_error"] is False


def test_the_row_carries_a_token_total_like_every_other_lane():
    """`tokens_total` is what the aggregator and the comparison scripts read; a pi row
    without it would silently drop out of any total that uses the column."""
    usage = pi.parse_stream([json.dumps(_STREAM[1]), json.dumps(_STREAM[2])])
    row = _stub(None)._row_from_segment(usage)
    assert row["tokens_total"] == 1010 + 70 + 9000 + 200
    assert row["usage_incomplete"] is False


def test_an_all_error_stream_is_flagged_not_counted_as_a_cheap_task():
    lines = [json.dumps({"type": "turn_end", "message": {"stopReason": "error",
                                                         "usage": {"input": 0, "output": 0}}})]
    usage = pi.parse_stream(lines)
    assert usage["is_error"] is True and usage["num_turns"] == 1


def test_two_segments_add_up_and_keep_the_cost():
    a = pi.parse_stream([json.dumps(_STREAM[1])])
    b = pi.parse_stream([json.dumps(_STREAM[2])])
    merged = pi.merge_usage(a, b)
    assert merged["num_turns"] == 2
    assert merged["input_tokens"] == 1010
    assert merged["cost_usd_vendor"] == pytest.approx(0.015)


def test_a_turn_without_usage_is_an_incomplete_accounting_not_a_free_turn():
    """pi's `turn_end` normally carries `message.usage`. When it does not, the turn happened
    and its tokens are unknown -- recording a flat zero would read as a free turn, so the
    row says LOWER BOUND and the measured turns are still reported."""
    lines = [json.dumps({"type": "turn_end", "message": {"stopReason": "tool_use"}}),
             json.dumps(_STREAM[1])]
    usage = pi.parse_stream(lines)
    assert usage["num_turns"] == 2
    assert usage["usage_incomplete"] is True
    assert "usage" in usage["usage_incomplete_reason"]
    assert usage["input_tokens"] == 1000, "the measured turn must still be reported"


def test_a_partial_vendor_cost_is_a_lower_bound_and_says_so():
    """Known, partial and unknown cost are three different states, never one zero."""
    no_cost = {"type": "turn_end", "message": {"stopReason": "stop",
                                               "usage": {"input": 5, "output": 1}}}
    partial = pi.parse_stream([json.dumps(_STREAM[1]), json.dumps(no_cost)])
    assert partial["cost_usd_vendor"] == pytest.approx(0.0125)
    assert partial["cost_usd_vendor_incomplete"] is True
    assert partial["usage_incomplete"] is False, "the TOKENS were measured, the dollars were not"
    known = pi.parse_stream([json.dumps(_STREAM[1]), json.dumps(_STREAM[2])])
    assert known["cost_usd_vendor_incomplete"] is False
    unknown = pi.parse_stream([json.dumps(no_cost)])
    assert unknown["cost_usd_vendor"] is None, "no reported cost is unknown, never 0"


def test_a_merged_segment_keeps_the_incompleteness_of_either_half():
    """A spiral restart or a retry can interrupt one segment of a task; the merged
    accounting is a lower bound and must not be presented as complete."""
    complete = pi.parse_stream([json.dumps(_STREAM[1])])
    interrupted = dict(pi.parse_stream([json.dumps(_STREAM[2])]),
                       usage_incomplete=True,
                       usage_incomplete_reason="segment stopped by TE_TASK_TIMEOUT")
    merged = pi.merge_usage(complete, interrupted)
    assert merged["usage_incomplete"] is True
    assert "TE_TASK_TIMEOUT" in merged["usage_incomplete_reason"]
    assert merged["input_tokens"] == 1010


# ---- an interrupted segment is a lower bound, and says so --------------------------------
def _segment_of(tmp_path, r, monkeypatch):
    ws = tmp_path / "run" / "ws-attempt1"
    ws.mkdir(parents=True, exist_ok=True)
    with open(tmp_path / "t.jsonl", "w") as fh:
        return r._segment(str(ws), "go", fh, [], 80, None)


def test_a_segment_killed_by_a_signal_reports_incomplete_accounting(tmp_path, monkeypatch):
    """A pi that died on a signal never reported its last turn, so its tokens are a floor.
    A row that stayed `usage_incomplete: false` would read as a complete, cheap run."""
    monkeypatch.setattr(subprocess, "Popen",
                        _popen_stub([json.dumps(_STREAM[1])], rc=-15))
    usage = _segment_of(tmp_path, _stub(tmp_path), monkeypatch)
    assert usage["usage_incomplete"] is True
    assert "signal" in usage["usage_incomplete_reason"]
    assert usage["input_tokens"] == 1000, "what was measured is still reported"
    row = _stub(tmp_path)._row_from_segment(usage)
    assert row["usage_incomplete"] is True and row["usage_incomplete_reason"]


def test_a_segment_stopped_by_the_task_timeout_names_the_bound(tmp_path, monkeypatch):
    import os as _os
    monkeypatch.setattr(subprocess, "Popen",
                        _popen_stub([json.dumps(_STREAM[1])], rc=-9))
    monkeypatch.setattr(_os, "killpg", lambda *a, **k: None)   # never a real process group
    monkeypatch.setattr(wb.time, "sleep", lambda *_: None)
    r = _stub(tmp_path)
    r.task_timeout = 0                      # the deadline has already passed
    usage = _segment_of(tmp_path, r, monkeypatch)
    assert usage["usage_incomplete"] is True
    assert "TE_TASK_TIMEOUT" in usage["usage_incomplete_reason"]


def test_a_segment_with_no_completed_turn_is_not_a_free_task(tmp_path, monkeypatch):
    monkeypatch.setattr(subprocess, "Popen", _popen_stub([], rc=0))
    usage = _segment_of(tmp_path, _stub(tmp_path), monkeypatch)
    assert usage["usage_incomplete"] is True
    assert "no completed turn" in usage["usage_incomplete_reason"]
    assert usage["cost_usd_vendor"] is None


def test_a_complete_segment_stays_complete(tmp_path, monkeypatch):
    """The flag has to be usable as a filter, so a clean stream must not pick it up."""
    monkeypatch.setattr(subprocess, "Popen",
                        _popen_stub([json.dumps(_STREAM[1]), json.dumps(_STREAM[2])], rc=0))
    usage = _segment_of(tmp_path, _stub(tmp_path), monkeypatch)
    assert usage["usage_incomplete"] is False
    assert usage["usage_incomplete_reason"] == ""
    assert usage["num_turns"] == 2


def test_an_unmeasured_optimizer_call_is_priced_as_unknown_not_as_free(tmp_path, monkeypatch):
    """`pi.call` hands back a usage dict even when the CLI reported no turn at all. Turned
    into effective tokens that becomes 0, i.e. a proposer call that looks free; the ledger
    must see an unknown call instead (`None`)."""
    r = _stub(tmp_path)
    monkeypatch.setattr(pi, "call", lambda *a, **k: ("", pi.parse_stream([])))
    text, tokens = r.optimizer_call("propose")
    assert text == "" and tokens is None


def test_a_launch_level_refusal_in_a_task_is_a_configuration_error(tmp_path, monkeypatch):
    """pi refuses an unknown provider/model before its first turn. Filing that as
    `resolved: false` would read as a model that failed the task, so it stops the lane and
    names the parameters to fix."""
    monkeypatch.setattr(subprocess, "Popen",
                        _popen_stub([], rc=1,
                                    stderr_text="Error: Unknown provider 'deepseek'"))
    with pytest.raises(RuntimeError) as e:
        _segment_of(tmp_path, _stub(tmp_path), monkeypatch)
    assert "Unknown provider" in str(e.value)
    assert "provider='mistral'" in str(e.value)


# ---- what the lane refuses --------------------------------------------------------------
def test_a_router_directive_is_not_a_cost_basis():
    with pytest.raises(RuntimeError, match="pinned model"):
        pi.validate_priceable(pi.normalize_model("auto"), "pi")


def test_the_spiral_arm_reads_this_lanes_stream():
    """The guard folds pi's `tool_execution_start/end` into completed calls, so a pi stream
    that is failing the same way trip it. Without that fold the guard would see no turns,
    never fire, and file a row that reads like a mechanism with nothing to do."""
    from tokeneconomizer.loopguard.state import completed_calls
    pend = {}
    start = {"type": "tool_execution_start", "toolCallId": "a", "toolName": "bash",
             "args": {"command": "npm test"}}
    end = {"type": "tool_execution_end", "toolCallId": "a", "toolName": "bash",
           "result": {"content": [{"type": "text", "text": "Error: 3 failed"}]}}
    assert list(completed_calls(json.dumps(start), pend)) == []
    assert list(completed_calls(json.dumps(end), pend)) == [
        ("bash", {"command": "npm test"}, "Error: 3 failed")]


def test_the_spiral_guard_is_built_for_this_lane(tmp_path):
    guard = _stub(tmp_path)._make_guard({"spiral_guard": True})
    assert guard is not None and hasattr(guard, "monitor")
    assert _stub(tmp_path)._make_guard({}) is None


def test_a_scaffold_is_refused_on_this_lane():
    # Construction is what refuses, and it does so before it can bill anything:
    try:
        wb.PiWebBenchRunner(agent="pi", model="m", scaffold="rtk")
    except RuntimeError as e:
        assert "no pi lane hosts an external scaffold" in str(e)
    else:                                     # pragma: no cover - only if refusal is gone
        raise AssertionError("a scaffold was accepted on the pi lane")


def test_the_agent_dir_is_seeded_with_auth_only(tmp_path, monkeypatch):
    """The isolated config dir needs the credentials and must NOT inherit the operator's
    settings: a copied settings.json would override the lane's pinned model."""
    real = tmp_path / "real"
    real.mkdir()
    (real / "auth.json").write_text('{"mistral": {"type": "api_key", "key": "k"}}')
    (real / "models.json").write_text("{}")
    (real / "settings.json").write_text('{"model": "operator-pick"}')
    monkeypatch.setenv("PI_AGENT_DIR", str(real))
    home = tmp_path / "task" / ".pi-agent"
    _stub(tmp_path).prepare_agent_home(str(home))
    assert (home / "auth.json").is_file() and (home / "models.json").is_file()
    assert not (home / "settings.json").exists()


def test_the_guard_extension_is_the_one_the_segment_loads(tmp_path, monkeypatch):
    """`_install_net_guard` decides, `_segment` loads: if they disagreed the row would say
    `net_guard_installed: true` over an agent that never loaded the extension."""
    r = _stub(tmp_path)
    home = tmp_path / "run" / ".pi-agent"
    home.mkdir(parents=True)
    assert r._install_net_guard(str(home), str(tmp_path / "run")) is True
    assert r._guard_path == r._extension_path()
    assert os.path.isfile(r._guard_path)
    # The extension parses: pi would otherwise load nothing and run on, silently.
    check = subprocess.run(["node", "--check", r._guard_path], capture_output=True, text=True)
    assert check.returncode == 0, check.stderr


def test_a_missing_extension_stops_the_series_instead_of_running_unguarded(tmp_path):
    """A row-level `net_guard_installed: false` is a flag nobody has to read, and pi then
    runs with no answer-key block at all. On this lane that makes the task's verdict
    meaningless, so the command is refused -- no agent is launched -- and the series stops
    with the reason instead of filing an unflagged number."""
    r = _stub(tmp_path)
    r._extension_path = lambda: str(tmp_path / "nope.mjs")
    with pytest.raises(wb.NetGuardNotArmed, match="pi_hooks.mjs"):
        r._install_net_guard(str(tmp_path), str(tmp_path))


def test_a_guard_that_does_not_refuse_its_probe_stops_the_series(tmp_path):
    """Writing the extension proves nothing: the guard must still refuse a fetch-shaped
    command, or the file is decoration."""
    r = _stub(tmp_path)
    r._verify_net_guard = lambda home: False
    with pytest.raises(wb.NetGuardNotArmed, match="probe"):
        r._install_net_guard(str(tmp_path), str(tmp_path))


def test_an_unarmable_code_memory_channel_stops_the_series(tmp_path):
    """A Code Memory arm whose channel never answered is NOT a task where no Code Memory
    applied: both count 0 injections, but the first is a delivery failure. It stops the
    series with a diagnostic a campaign reader can tell apart from an empty result."""
    r = _stub(tmp_path)
    r._register_code_memory_hook = lambda home, run_dir, channel: False
    with pytest.raises(wb.CodeMemoryChannelNotArmed, match="Code Memory"):
        r._open_code_memory_channel(lambda **kw: "", str(tmp_path), str(tmp_path))


def test_a_working_code_memory_channel_is_armed_and_may_answer_nothing(tmp_path):
    """The normal absence of applicable Code Memory: a channel that is installed and has not
    fired yet. That must stay a normal run, or every Code Memory task would stop the series."""
    r = _stub(tmp_path)
    channel, installed = r._open_code_memory_channel(
        lambda **kw: "", str(tmp_path), str(tmp_path))
    try:
        assert channel is not None and installed is True
        assert channel.calls == 0 and channel.chars == 0
    finally:
        channel.stop()


def test_a_historical_arm_opens_no_channel_and_is_not_a_failure(tmp_path):
    """`code_memory=off` arms carry no hook at all; the stop rule must not touch them."""
    channel, installed = _stub(tmp_path)._open_code_memory_channel(
        None, str(tmp_path), str(tmp_path))
    assert channel is None and installed is False


# ---- the stop reaches the whole series ---------------------------------------------------
class _Session:
    """The evaluator's place in a task-run: `run_task` reads these, and nothing more, when the
    guard refuses the task before the first attempt."""

    config_path = "/wb/_webbench_calculator/evaluator_config.json"
    log_path = "/wb/_webbench_calculator/eval.log"
    hash = "deadbeef"
    finished = False


def test_a_task_on_an_unarmable_guard_raises_before_the_agent_is_launched(tmp_path, monkeypatch):
    """The seam `_install_net_guard` is called from, not the method alone: `run_task` is where
    a campaign's task actually starts, and it must refuse the task BEFORE pi is spawned. An
    assertion on the installer alone would still pass if the launch came first."""
    launched = []
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **kw: launched.append(a))
    r = _stub(tmp_path)
    r._extension_path = lambda: str(tmp_path / "nope.mjs")
    r.session_for = lambda project: _Session()
    run_dir = tmp_path / "run"
    with pytest.raises(wb.NetGuardNotArmed, match="pi_hooks.mjs"):
        r.run_task({"instance_id": "calculator-1", "repo": "web-bench/calculator"},
                   arm="baseline", injected="", exclude_tools=[], run_dir_path=str(run_dir))
    assert launched == [], "an unguarded task must not launch the agent at all"
    assert not (run_dir / "row.json").exists(), "no verdict may be filed for a refused task"
    # What it DID write is the provenance, so a refused task stays identifiable afterwards.
    assert json.loads((run_dir / "run_config.json").read_text())["pi"]["provider"] == "mistral"


_REFUSING_RUNNER = """import os
from te_harness.webbench import NetGuardNotArmed


class _Refusing:
    def optimizer_call(self, prompt, model='agent'):
        return '', 0.0

    def run_task(self, task, *, arm, injected, exclude_tools, run_dir_path, **run_kwargs):
        with open(os.environ['TE_T71_ATTEMPTS'], 'a', encoding='utf-8') as fh:
            fh.write(task['instance_id'] + '\\n')
        raise NetGuardNotArmed('the answer-key guard extension is missing')


def make_runner(agent=None, model=None):
    return _Refusing()
"""


def test_a_refused_task_stops_the_series_with_a_diagnostic(tmp_path):
    """The driver files one row per task and keeps going, so the one thing a stop must not be
    is a `resolved: false` row: the loop dies, the reason reaches stderr, and the tasks after
    the refused one are never attempted. A campaign reads the exit status, not a row."""
    import sys

    experiments = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    tasks = tmp_path / "tasks.json"
    tasks.write_text(json.dumps([
        {"instance_id": "xarray-1", "problem_statement": "fix", "repo": "pydata/xarray"},
        {"instance_id": "xarray-2", "problem_statement": "fix", "repo": "pydata/xarray"}]))
    (tmp_path / "t71_refusing_runner.py").write_text(_REFUSING_RUNNER)
    attempts = tmp_path / "attempts.txt"
    results = tmp_path / "results"
    # This offline fake deliberately tests the later answer-key refusal. Patch the
    # qualification boundary inside the probe process, never in the production driver.
    bootstrap = ("import sys; from unittest.mock import patch; "
                 f"sys.path.insert(0, {os.path.join(experiments, 'scripts')!r}); "
                 "import run_experiment as driver; "
                 "guard = patch.object(driver, 'gate_qualified_lane'); "
                 "guard.start(); driver.main()")
    done = subprocess.run(
        [sys.executable, "-c", bootstrap,
         "--arm", "baseline", "--agent", "pi", "--repo", "pydata/xarray", "--seed", "0",
         "--adapter", "swebench", "--tasks-file", str(tasks), "--results-root", str(results),
         "--runner", "t71_refusing_runner:make_runner", "--fresh",
         # An unqualified probe lane: since #157 a campaign also needs the pre-execution plan,
         # and this probe is about the later answer-key refusal, so it is a development run.
         "--development"],
        cwd=experiments, capture_output=True, text=True, timeout=300,
        env=dict(os.environ, PYTHONPATH=str(tmp_path), TE_T71_ATTEMPTS=str(attempts)))
    assert done.returncode != 0, "a refused task must not exit 0"
    assert "answer-key guard" in done.stderr, done.stderr[-2000:]
    assert not list(results.rglob("row.json")), "a refused task must not leave a row"
    assert attempts.read_text().split() == ["xarray-1"], "the series must stop at the refusal"
