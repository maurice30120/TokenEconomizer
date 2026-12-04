"""Vibe 3.2 hook protocol, replayed through the production dispatcher."""
import io
import json
import os
import subprocess

import pytest

from tokeneconomizer.plugin import hook, hosts


@pytest.mark.parametrize("native, common", [
    ("session_start", "SessionStart"), ("pre_agent", "UserPromptSubmit"),
    ("post_tool", "PostToolUse"), ("post_agent", "Stop"),
    ("session_end", "SessionEnd"), ("unknown", "unknown"),
])
def test_vibe_events_reach_controller(monkeypatch, tmp_path, native, common):
    from tokeneconomizer.plugin.controller import LiveController
    seen = []
    def handle(self):
        seen.append(self.p)
        return self.host.context(common, "full context") if native == "pre_agent" else self.host.notice("notice")
    monkeypatch.setattr(LiveController, "handle", handle)
    payload = {"hook_event_name": native, "session_id": "s", "cwd": str(tmp_path),
               "turn_id": "t", "tool_name": "file_system.bash", "tool_input": {"command": "pwd"},
               "tool_output": {"stdout": "ok", "returncode": 0}, "tool_call_id": "c"}
    result = hook.run(payload, {"TOKENECONOMIZER_HOME": str(tmp_path / "state")}, host_hint="vibe")
    assert seen[0]["hook_event_name"] == common
    assert seen[0]["tool_response"] == payload["tool_output"]
    assert result == ({"hook_specific_output": {"additional_context": "full context"}}
                      if native == "pre_agent" else {"system_message": "notice"})


def test_vibe_explicit_selection_and_disable(tmp_path):
    assert hosts.default_host({"TE_HOST": "vibe"}) == "vibe"
    out = io.StringIO()
    hook.main(["--host", "vibe"], io.StringIO('{"session_id":"s"}'), out,
              {"TE_DISABLE": "1", "TOKENECONOMIZER_HOME": str(tmp_path)})
    assert json.loads(out.getvalue()) == {}


def test_vibe_build_produces_native_plugin(tmp_path):
    import importlib.util
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location("build_plugin", root / "scripts/build_plugin.py")
    build = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(build)
    plugin = Path(build.build_vibe(str(tmp_path)))
    manifest = json.loads((plugin / "plugin.json").read_text())
    assert manifest["extensions"]["ai.mistral.vibe"]["schemaVersion"] == 1
    assert (plugin / "lib/tokeneconomizer/plugin/hook.py").is_file()
    hooks = (plugin / "ai.mistral.vibe/hooks.toml").read_text()
    for event in ("session_start", "pre_agent", "post_tool", "post_agent", "session_end"):
        assert 'type = "' + event + '"' in hooks
    assert '${PLUGIN_ROOT}/scripts/te-hook' in hooks


def test_vibe_start_injects_full_block_and_native_notice(tmp_path):
    from tokeneconomizer.plugin.context import LiveContext
    env = {"TOKENECONOMIZER_HOME": str(tmp_path / "state"), "TE_MICROSKILLS": "envfacts",
           "TE_LOOPGUARD": "off", "TE_TOOLPRUNE": "off", "PATH": ""}
    repo = tmp_path / "repo"
    repo.mkdir()
    ctx = LiveContext.build(hosts.HOSTS["vibe"](), str(repo), env)
    block = "# Learned facts\n- Complete fact with a final word.\n"
    ctx.store.write("injection.json", {"rendered": block})
    out = io.StringIO()
    payload = {"hook_event_name": "session_start", "session_id": "s", "cwd": str(repo),
               "source": "startup", "transcript_path": ""}
    hook.main(["--host", "vibe"], io.StringIO(json.dumps(payload)), out, env)
    result = json.loads(out.getvalue())
    assert result["hook_specific_output"]["additional_context"] == block
    assert "added 1 learned fact" in result["system_message"]


def test_vibe_contexts_and_notices_compose_without_truncation():
    host = hosts.HOSTS["vibe"]()
    result = hosts.merge_outputs(host.context("SessionStart", "first line\nlast line"),
                                 host.context("SessionStart", "other line"),
                                 host.notice("first notice"), host.notice("second notice"))
    assert result == {"hook_specific_output": {"additional_context": "first line\nlast line\n\nother line"},
                      "system_message": "first notice\nsecond notice"}


def test_isolated_shared_refusal_uses_vibe_wire_format(monkeypatch, tmp_path):
    from tokeneconomizer.plugin.controller import LiveController
    monkeypatch.setattr(LiveController, "handle", lambda self: {"continue": False, "stopReason": "Refused"})
    result = hook.run({"hook_event_name": "pre_agent", "session_id": "s", "cwd": str(tmp_path)},
                      {"TOKENECONOMIZER_HOME": str(tmp_path / "state")}, host_hint="vibe")
    assert result == {"decision": "deny", "reason": "Refused"}


def test_vibe_has_no_implicit_hosted_side_calls():
    from tokeneconomizer.plugin import sidecall
    from tokeneconomizer.plugin.config import LiveConfig
    assert sidecall.runner_for("vibe", LiveConfig()) is None


def test_captured_vibe_session_replays_all_five_events(monkeypatch, tmp_path):
    """The real 3.2.0 payloads reach the controller and preserve the tool result."""
    from pathlib import Path
    from tokeneconomizer.plugin.context import LiveContext
    from tokeneconomizer.plugin.controller import LiveController

    fixture = Path(__file__).parent / "fixtures" / "vibe"
    repo = tmp_path / "repo"
    repo.mkdir()
    env = {"TOKENECONOMIZER_HOME": str(tmp_path / "state"), "TE_MICROSKILLS": "envfacts",
           "TE_LOOPGUARD": "off", "TE_TOOLPRUNE": "off", "PATH": ""}
    ctx = LiveContext.build(hosts.HOSTS["vibe"](), str(repo), env)
    block = "# Learned facts\n- Complete captured-session fact.\n"
    ctx.store.write("injection.json", {"rendered": block})
    seen = []
    original = LiveController.handle

    def observe(controller):
        seen.append(dict(controller.p))
        return original(controller)

    monkeypatch.setattr(LiveController, "handle", observe)
    results = []
    for event in ("session_start", "pre_agent", "post_tool", "post_agent", "session_end"):
        payload = json.loads((fixture / (event + ".json")).read_text())
        payload["cwd"] = str(repo)
        payload["transcript_path"] = str(tmp_path / "transcript")
        out = io.StringIO()
        assert hook.main(["--host", "vibe"], io.StringIO(json.dumps(payload)), out, env) == 0
        results.append(json.loads(out.getvalue()))
    assert [p["hook_event_name"] for p in seen] == [
        "SessionStart", "UserPromptSubmit", "PostToolUse", "Stop", "SessionEnd"]
    assert seen[2]["tool_name"] == "file_system.bash"
    assert seen[2]["tool_call_id"] == "call_1"
    assert seen[2]["tool_response"]["stdout"] == "vibe-ok"
    assert results[0]["hook_specific_output"]["additional_context"] == block
    assert "added 1 learned fact" in results[0]["system_message"]
    assert not (tmp_path / "state" / "errors.log").exists()


def test_captured_event_disabled_and_unknown_are_nonblocking(tmp_path):
    from pathlib import Path
    fixture = Path(__file__).parent / "fixtures" / "vibe" / "pre_agent.json"
    payload = json.loads(fixture.read_text())
    payload["cwd"] = str(tmp_path)
    payload["transcript_path"] = str(tmp_path / "transcript")
    for event, disabled in (("pre_agent", True), ("future_event", False)):
        payload["hook_event_name"] = event
        state = tmp_path / event
        env = {"TOKENECONOMIZER_HOME": str(state), "PATH": ""}
        if disabled:
            env["TE_DISABLE"] = "1"
        out = io.StringIO()
        assert hook.main(["--host", "vibe"], io.StringIO(json.dumps(payload)), out, env) == 0
        assert json.loads(out.getvalue()) == {}
        assert not (state / "errors.log").exists()
        if disabled:
            assert not state.exists()


def test_vibe_side_calls_are_off_unless_the_person_enables_them(tmp_path, monkeypatch):
    from tokeneconomizer.plugin import sidecall
    from tokeneconomizer.plugin.config import load_config
    assert sidecall.vibe_enabled({}) is False
    assert sidecall.vibe_enabled({"TE_VIBE_SIDECALL": "1"}) is True
    cfg = load_config(str(tmp_path), env={})
    monkeypatch.delenv("TE_VIBE_SIDECALL", raising=False)
    assert sidecall.runner_for("vibe", cfg) is None
    monkeypatch.setenv("TE_VIBE_SIDECALL", "1")
    assert callable(sidecall.runner_for("vibe", cfg))


def test_the_vibe_setting_turns_side_calls_on_without_a_variable(tmp_path, monkeypatch):
    """The desktop app cannot set an environment variable for its hooks, so the same switch
    is a setting."""
    from tokeneconomizer.plugin import sidecall
    from tokeneconomizer.plugin.config import load_config, write_config
    monkeypatch.delenv("TE_VIBE_SIDECALL", raising=False)
    write_config(str(tmp_path / "config.json"), {"vibe_sidecall": "on"})
    cfg = load_config(str(tmp_path), env={})
    assert cfg.vibe_sidecall is True
    assert callable(sidecall.runner_for("vibe", cfg))


@pytest.mark.real_sidecalls
def test_a_vibe_side_call_leaves_every_tool_outside_the_allowlist(monkeypatch):
    """Vibe 3.2.0 puts eight harness tools in the request whatever the filter says, so the call
    names an allowlist that matches no tool: the filter, not the approval policy, is what denies
    them (a forged call under `--auto-approve` alone runs)."""
    from pathlib import Path
    from tokeneconomizer.plugin import sidecall
    monkeypatch.setattr(sidecall, "program", lambda cli: [cli])
    seen = {}

    def fake_run(cmd, **kw):
        seen.update(cmd=cmd, **kw)
        out = Path(cmd[cmd.index("--output-dir") + 1])
        out.mkdir(parents=True, exist_ok=True)
        (out / "export.json").write_text(json.dumps(
            {"usage": {"input_tokens": 900, "output_tokens": 40, "cached_input_tokens": 100}}))
        return subprocess.CompletedProcess(cmd, 0, stdout="- use python -m pytest\n", stderr="")

    monkeypatch.setattr(sidecall.subprocess, "run", fake_run)
    text, eff = sidecall.vibe_call("propose facts", model="vibe-large")
    assert text == "- use python -m pytest" and eff and eff > 0
    cmd = seen["cmd"]
    assert cmd[:2] == ["vibe", "-p"]
    assert cmd[cmd.index("--enabled-tools") + 1] == sidecall.VIBE_NO_TOOLS == "__none__"
    assert cmd[cmd.index("--max-turns") + 1] == "1"
    assert cmd[cmd.index("--model") + 1] == "vibe-large"
    assert "--auto-approve" not in cmd and "--smart-approve" not in cmd
    assert seen["env"]["TE_SIDECALL"] == "1" and seen["stdin"] == subprocess.DEVNULL
    assert seen["cwd"] != os.getcwd()


def test_vibe_export_usage_is_normalized_for_pricing():
    """`pricing.effective_tokens` expects fresh input and bills a cached re-read on its own
    fraction, while Vibe's export counts the cached tokens inside `input_tokens`: handed over
    unchanged, they are charged twice. An export without a usage object, or with every count at
    zero -- what Vibe writes when the provider reported none -- leaves the call unpriced rather
    than free."""
    from tokeneconomizer.plugin import sidecall
    assert sidecall.vibe_usage({}) is None
    assert sidecall.vibe_usage({"usage": {}}) is None
    assert sidecall.vibe_usage({"usage": {"input_tokens": 0, "output_tokens": 0,
                                         "cached_input_tokens": 0}}) is None
    # 900 in of which 100 came from the cache: 800 fresh, 100 cached.
    assert sidecall.vibe_usage({"usage": {"input_tokens": 900, "output_tokens": 40,
                                          "cached_input_tokens": 100}}) == {
        "input_tokens": 800, "output_tokens": 40, "cache_read_input_tokens": 100}
    # Cached above the reported input floors at zero instead of going negative.
    assert sidecall.vibe_usage({"usage": {"input_tokens": 5, "output_tokens": 7,
                                          "cached_input_tokens": 11}}) == {
        "input_tokens": 0, "output_tokens": 7, "cache_read_input_tokens": 11}


def test_a_warm_vibe_side_call_is_charged_on_its_fresh_input_only():
    """Measured on Vibe 3.2.1 answering one word: the export holds 7 831 input tokens, of which
    7 808 came from the cache. Charged on all 7 831, the call reads as 8 626.8 effective tokens
    on the curve it is priced with (input 1, cache read 0.1, output 5); on its 23 fresh tokens it
    is 818.8, the factor of 10.5 that made an opt-in side call look far dearer than it is."""
    from tokeneconomizer.plugin import accounting, sidecall
    usage = sidecall.vibe_usage({"usage": {"input_tokens": 7831, "output_tokens": 3,
                                           "cached_input_tokens": 7808}})
    assert usage == {"input_tokens": 23, "output_tokens": 3, "cache_read_input_tokens": 7808}
    eff, priced_by = accounting.effective(dict(usage, model=None))
    assert priced_by == "model" and eff == pytest.approx(818.8)


def test_only_vibe_announces_a_knowledge_card():
    """The card already reaches the model after the tool's result; a second line per card is
    noise in an agent whose hook messages the person does not watch, so only Vibe announces it
    (its client shows a hook's `system_message`)."""
    from tokeneconomizer.plugin import hosts
    assert hosts.Vibe().knowledge_notice is True
    for name, cls in hosts.HOSTS.items():
        if name != "vibe":
            assert cls().knowledge_notice is False, name


def test_a_knowledge_notice_names_the_files_and_the_tool():
    from tokeneconomizer.knowledge.controller import notice_text
    files = [("s1", "/repo/pkg/a.py", 1.0, "file"), ("s2", "/repo/pkg/a.py", 1.0, "symbol"),
             ("s3", "/repo/b.py", 1.0, "file"), ("s4", "/repo/c.py", 1.0, "file")]
    assert notice_text(files, "file_system.read_file") == (
        "TokenEconomizer: injected Relevant Knowledge for a.py, b.py (+1 more) "
        "after file_system.read_file")
    assert notice_text([], "read_file") == (
        "TokenEconomizer: injected Relevant Knowledge after read_file")
