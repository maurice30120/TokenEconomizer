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
    """A runner without construction: `__init__` probes the CLI, and none of these need it."""
    r = object.__new__(wb.PiWebBenchRunner)
    r.agent = "pi"
    r.model = kw.get("model", "deepseek-v4-1-flash-1017")
    r.provider = kw.get("provider", "mistral")
    r.effort = kw.get("effort", "high")
    r.pi = "/usr/bin/true"
    r.task_timeout = 5
    r.scaffold = None
    r.scaffold_name = None
    r._guard_path = None
    r._knowledge_socket = None
    r.protected_tools = pi.PROTECTED_TOOLS
    return r


class _P:
    """A Popen stand-in that records the argv and environment it was handed."""

    seen = {}

    def __init__(self, cmd, **kw):
        _P.seen = {"argv": list(cmd), "env": dict(kw.get("env") or {}), "cwd": kw.get("cwd")}
        self.pid = 1
        self.stdin = None
        self.stdout = iter([])
        self.stderr = type("R", (), {"read": lambda s: ""})()

    def wait(self, timeout=None):
        return 0

    def kill(self):
        pass

    def poll(self):
        return 0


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


def test_a_missing_extension_is_reported_not_assumed(tmp_path):
    r = _stub(tmp_path)
    r._extension_path = lambda: str(tmp_path / "nope.mjs")
    assert r._install_net_guard(str(tmp_path), str(tmp_path)) is False
