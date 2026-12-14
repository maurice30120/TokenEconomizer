"""Vibe 3.2 hook protocol, replayed through the production dispatcher."""
import io
import json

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


@pytest.mark.real_sidecalls
def test_vibe_side_calls_are_off_unless_the_person_enables_them(tmp_path, monkeypatch):
    """`vibe -p` writes a session of its own under VIBE_HOME, so a side call is opt-in,
    like Droid's: off (the default, by setting or by `TE_VIBE_SIDECALL`) there is no
    runner, and the free layer still learns; on, the runner drives `vibe -p`."""
    from tokeneconomizer.plugin import sidecall
    from tokeneconomizer.plugin.config import LiveConfig, load_config, write_config

    monkeypatch.delenv("TE_VIBE_SIDECALL", raising=False)
    assert sidecall.vibe_enabled({}) is False
    assert sidecall.vibe_enabled({"TE_VIBE_SIDECALL": "1"}) is True
    assert sidecall.runner_for("vibe", LiveConfig()) is None

    monkeypatch.setattr(sidecall, "program", lambda cli: [cli])
    seen = {}

    def fake_run(cmd, **kw):
        seen["cmd"] = cmd
        return sidecall.subprocess.CompletedProcess(cmd, 0, stdout="ok", stderr="")

    monkeypatch.setattr(sidecall.subprocess, "run", fake_run)

    monkeypatch.setenv("TE_VIBE_SIDECALL", "1")
    runner = sidecall.runner_for("vibe", LiveConfig())
    assert callable(runner)
    assert runner("propose facts")[0] == "ok"
    assert seen["cmd"][:2] == ["vibe", "-p"] and "propose facts" in seen["cmd"][2]

    monkeypatch.delenv("TE_VIBE_SIDECALL", raising=False)
    write_config(str(tmp_path / "config.json"), {"vibe_sidecall": "on"})
    cfg = load_config(str(tmp_path), env={})
    assert cfg.vibe_sidecall is True
    seen.clear()
    sidecall.runner_for("vibe", cfg)("propose facts")
    assert seen["cmd"][:2] == ["vibe", "-p"] and "propose facts" in seen["cmd"][2]


@pytest.mark.real_sidecalls
@pytest.mark.parametrize("writes, expected", [(200, 1260.0), (None, 1010.0)])
def test_a_vibe_side_call_bills_the_cache_writes_its_session_recorded(
        tmp_path, monkeypatch, writes, expected):
    """#91: Vibe reports a cache write BESIDE `input_tokens`, never inside it -- the input is
    fresh plus cached -- so a writer must be billed at the cache-write weight instead of
    reading as free, and must not be taken out of the input the way Codex's is. A session that
    reports none keeps the figure the plugin records today. The counts are the ones the session
    recorded: `listing-summary.json`'s `inputTokens`/`cachedInputTokens`/`outputTokens`,
    reconciled with the journal's completion usage, whose `cache_write_tokens` is optional (an
    omitting journal leaves the usage partial and prices no writes)."""
    from tokeneconomizer.plugin import sidecall
    from tokeneconomizer.trace import vibe

    monkeypatch.setattr(sidecall, "program", lambda cli: [cli])
    monkeypatch.setenv("VIBE_HOME", str(tmp_path / "vibe"))
    unified = tmp_path / "vibe" / "logs" / "session" / "unified"
    unified.mkdir(parents=True)
    seen = {}

    def fake_run(cmd, **kw):
        session = unified / "ours"
        (session / "journal").mkdir(parents=True)
        (session / "meta.json").write_text(json.dumps({"origin_directory": kw["cwd"]}))
        (session / "listing-summary.json").write_text(json.dumps(
            {"entry": {"session": {"tokenUsage": {
                "inputTokens": 900, "cachedInputTokens": 100, "outputTokens": 40,
                "totalTokens": 940}}}}))
        usage = {"input_tokens": 900, "cached_input_tokens": 100, "output_tokens": 40}
        if writes is not None:
            usage["cache_write_tokens"] = writes
        rows = ({"type": "action_intent", "payload": {"kind": "completion", "action_id": "a1"}},
                {"type": "action_result", "payload": {"action_id": "a1", "result": {
                    "type": "completion_succeeded", "result": {"usage": usage}}}})
        (session / "journal" / "0001.jsonl").write_text(
            "\n".join(json.dumps(row) for row in rows) + "\n")
        seen["session"] = session
        return sidecall.subprocess.CompletedProcess(cmd, 0, stdout="ok\n", stderr="")

    monkeypatch.setattr(sidecall.subprocess, "run", fake_run)
    text, effective = sidecall.vibe_call("reply ok")
    assert text == "ok"
    # 800 fresh (900 less the 100 cached), 100 cache reads, 40 out; 200 writes beside the
    # input, so 800 + 10 + 250 + 200 with them and 800 + 10 + 200 without.
    recorded = vibe.usage(str(seen["session"]))
    assert (recorded["input_tokens"], recorded["cache_read_input_tokens"],
            recorded["cache_creation_input_tokens"]) == (800, 100, writes)
    assert effective == pytest.approx(expected)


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


def test_only_vibe_enables_the_short_code_memory_notice():
    """Vibe displays the short notice through the hook's `system_message`."""
    from tokeneconomizer.plugin import hosts
    assert hosts.Vibe().code_memory_notice is True
    for name, cls in hosts.HOSTS.items():
        if name != "vibe":
            assert cls().code_memory_notice is False, name


def test_a_code_memory_notice_names_the_files_and_the_tool():
    from tokeneconomizer.code_memory.controller import notice_text
    files = [("s1", "/repo/pkg/a.py", 1.0, "file"), ("s2", "/repo/pkg/a.py", 1.0, "symbol"),
             ("s3", "/repo/b.py", 1.0, "file"), ("s4", "/repo/c.py", 1.0, "file")]
    assert notice_text(files, "file_system.read_file") == (
        "TokenEconomizer: injected Relevant Code Memory for a.py, b.py (+1 more) "
        "after file_system.read_file")
    assert notice_text([], "read_file") == (
        "TokenEconomizer: injected Relevant Code Memory after read_file")


def test_a_call_that_spells_its_input_tool_args_is_still_that_call():
    """Vibe spells a call's result `tool_output` and, on the same payload, its input `toolArgs`.

    The adapter read only `tool_input`, so such a call reached Code Memory with no arguments at
    all: the mention detection it feeds then names no file, the hook answers on every call, and
    the arm delivers nothing while its counters climb -- measured over 78 calls on one task
    (#174). Both spellings are read here, as the channel already rewrites both.
    """
    host = hosts.Vibe()
    payload = {"hook_event_name": "post_tool", "tool_name": "file_system.bash",
               "toolArgs": {"command": "cat concat.py"},
               "tool_response": {"command": "cat concat.py", "stdout": "x", "returncode": 0}}
    name, args, _text, _code = host.tool_call(payload)
    assert name == "file_system.bash" and args == {"command": "cat concat.py"}
    # A payload that states its input the usual way is unchanged.
    assert host.tool_call(dict(payload, tool_input={"command": "grep x"}))[1] == {"command": "grep x"}
