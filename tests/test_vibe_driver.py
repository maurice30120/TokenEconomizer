"""Offline regressions for the real-CLI scripted provider."""
import importlib.util
from pathlib import Path


spec = importlib.util.spec_from_file_location(
    "vibe_local", Path(__file__).parent / "drivers" / "vibe_local.py")
driver = importlib.util.module_from_spec(spec)
spec.loader.exec_module(driver)


def test_code_memory_provider_answers_compaction_without_tools():
    delta, reason = driver.code_memory_script({"messages": [
        {"role": "user", "content": "again summarize the previous conversation"}]})
    assert reason == "stop"
    assert delta.get("content") and not delta.get("tool_calls")


def test_resumed_code_memory_turn_uses_a_new_tool_call_identity():
    request = {"messages": [{"role": "user", "content": "again inspect source.txt"}],
               "tools": [{"function": {"name": "file_system.bash"}}]}
    delta, reason = driver.code_memory_script(request)
    call = delta["tool_calls"][0]
    assert reason == "tool_calls" and call["id"] == "call_2"
    request["messages"].append({"role": "tool", "tool_call_id": call["id"], "content": "ok"})
    delta, reason = driver.code_memory_script(request)
    assert reason == "stop" and not delta.get("tool_calls")
