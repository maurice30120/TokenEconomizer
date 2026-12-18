"""Regression tests for the #159 scripted Code Memory probe."""

import importlib.util
import json
import shlex
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "experiments" / "docker" / "scripts" / "vibe_swebench_probe_card.py"


@pytest.fixture
def probe(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT))
    monkeypatch.syspath_prepend(str(ROOT / "tests" / "drivers"))
    spec = importlib.util.spec_from_file_location("vibe_swebench_probe_card_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _read_call(probe, stdout):
    request = {
        "messages": [{"role": "tool", "tool_call_id": "call_probe", "content": json.dumps({
            "command": probe.PROBE, "returncode": 0, "stderr": "", "stdout": stdout,
            "timed_out": False, "was_truncated": False})}],
        "tools": [{"function": {"name": "file_system.read_file"}}],
    }
    delta, reason = probe.respond(request)
    assert reason == "tool_calls"
    return json.loads(delta["tool_calls"][0]["function"]["arguments"])


def test_find_excludes_test_components_without_excluding_testbed(probe, tmp_path):
    root = tmp_path / "testbed"
    source = root / "pkg" / "source.py"
    keep = root / "contest" / "keep.py"
    source.parent.mkdir(parents=True)
    keep.parent.mkdir(parents=True)
    source.write_text("def alpha():\n    return 1\n", encoding="utf-8")
    keep.write_text("def beta():\n    return 2\n", encoding="utf-8")
    (root / "pkg" / "test_sample.py").write_text("def test_sample():\n    pass\n", encoding="utf-8")
    (root / "pkg" / "__init__.py").write_text("", encoding="utf-8")
    (root / "tests").mkdir()
    (root / "tests" / "test_other.py").write_text("def test_other():\n    pass\n", encoding="utf-8")

    command = probe.PROBE.replace("/testbed", shlex.quote(str(root)))
    done = subprocess.run(command, shell=True, text=True, capture_output=True, check=True)
    paths = done.stdout.splitlines()

    assert str(source) in paths
    assert str(keep) in paths
    assert not any("test_sample" in path or "test_other" in path or "__init__" in path
                   for path in paths)


def test_read_target_takes_the_first_stdout_line(probe):
    args = _read_call(probe, "/testbed/pkg/source.py\n/testbed/pkg/other.py\n")
    assert args == {"path": "/testbed/pkg/source.py"}
    assert _read_call(probe, "/testbed/../outside.py\n/testbed/pkg/source.py\n") == {
        "path": "/testbed/pkg/source.py"}


def test_proposer_grounds_a_candidate_in_a_retained_symbol(probe):
    entry = {"path": "pkg/source.py", "refs": ["session/0.0"], "symbols": ["alpha"]}
    prompt = probe.CODE_MEMORY_PROPOSER_MARKER + probe.EXCERPTS_HEADER + json.dumps([entry])
    delta, reason = probe.respond({"messages": [{"role": "user", "content": prompt}], "tools": []})
    payload = json.loads(delta["content"])
    assert reason == "stop"
    assert payload["facts"][0]["sources"] == [{"ref": "session/0.0", "symbol": "alpha"}]


def test_combined_proposer_keeps_the_grounded_code_memory_candidate(probe):
    entry = {"path": "pkg/source.py", "refs": ["session/0.0"], "symbols": ["alpha"]}
    prompt = (probe.FACT_PROPOSER_MARKER + "\n\n" + probe.CODE_MEMORY_PROPOSER_MARKER
              + probe.EXCERPTS_HEADER + json.dumps([entry]))

    delta, reason = probe.respond({"messages": [{"role": "user", "content": prompt}], "tools": []})
    payload = json.loads(delta["content"])

    assert reason == "stop"
    assert payload["extractors"] == []
    assert [fact["sources"] for fact in payload["facts"]] == [
        [{"ref": "session/0.0", "symbol": "alpha"}]]


def test_fact_only_proposer_does_not_invent_a_code_memory_candidate(probe):
    entry = {"path": "pkg/source.py", "refs": ["session/0.0"], "symbols": ["alpha"]}
    prompt = probe.FACT_PROPOSER_MARKER + probe.EXCERPTS_HEADER + json.dumps([entry])

    delta, reason = probe.respond({"messages": [{"role": "user", "content": prompt}], "tools": []})

    assert reason == "stop"
    assert json.loads(delta["content"]) == {"extractors": [], "facts": []}


def test_combined_proposer_flows_through_shared_admission_and_delivery(
        probe, monkeypatch, tmp_path):
    monkeypatch.syspath_prepend(str(ROOT / "experiments" / "tests"))
    from bench_series import SeriesRunner, run_series

    def answer(self, prompt, model="agent"):
        self.calls.append(prompt)
        delta, _reason = probe.respond(
            {"messages": [{"role": "user", "content": prompt}], "tools": []})
        return delta["content"], 7.0

    monkeypatch.setattr(SeriesRunner, "optimizer_call", answer)
    _econ, runner, rows, _cell = run_series(
        tmp_path, "code-memory-microskills", [""], tasks=6)

    assert len(runner.calls) == 1
    counts = rows[3]["srow"]["shared_proposer"]["counts"]
    assert counts["native"]["proposed"] == 0
    assert counts["code_memory"]["proposed"] == 1
    assert counts["code_memory"]["admitted"] == 1
    assert any((row["row"].get("code_memory_injected_chars") or 0) > 0
               for row in rows[4:])


def test_candidate_is_admitted_and_delivered_on_a_later_task(probe, monkeypatch, tmp_path):
    monkeypatch.syspath_prepend(str(ROOT / "experiments" / "scripts"))
    import replay_code_memory_chain as replay
    import test_code_memory_chain_196 as helper

    class ProbeProposer:
        def __init__(self, replies):
            self.task = None
            self.prompts = []

        def __call__(self, prompt, model):
            self.prompts.append(prompt)
            delta, _reason = probe.respond({
                "messages": [{"role": "user", "content": prompt}], "tools": []})
            return delta["content"], None

    monkeypatch.setattr(replay, "RecordedProposer", ProbeProposer)
    series, _calls = helper.recorded_series(tmp_path)
    report = replay.chain(series, {}, str(tmp_path / "work"), propose_every=1)

    assert report["tasks"][0]["admission"]["admitted"] == 1, report["tasks"][0]
    assert report["tasks"][1]["delivery"]["cards"] == 1, report["tasks"][1]


def test_probe_read_flows_through_capture_digest_and_later_delivery(
        probe, monkeypatch, tmp_path):
    monkeypatch.syspath_prepend(str(ROOT / "experiments" / "scripts"))
    from fixtures import unified_session
    from replay_readtime_captures import post_tool
    from te_bench.code_memory_channel import CodeMemoryChannel
    from te_bench.code_memory_stage import CodeMemoryStage
    from tokeneconomizer.config import CodeMemoryConfig
    from tokeneconomizer.trace import vibe as vibe_trace

    guest = "/testbed"
    relative = "pkg/source.py"
    path = f"{guest}/{relative}"
    text = "def alpha(value):\n    return value + 1\n"
    tree = tmp_path / "tree"
    source = tree / relative
    source.parent.mkdir(parents=True)
    source.write_text(text, encoding="utf-8")

    command = probe.PROBE.replace("/testbed", shlex.quote(str(tree)))
    done = subprocess.run(command, shell=True, text=True, capture_output=True, check=True)
    stdout = done.stdout.replace(str(tree), guest)
    assert path in stdout.splitlines()
    request = {"messages": [{"role": "tool", "tool_call_id": "call_probe", "content": json.dumps({
        "command": probe.PROBE, "returncode": done.returncode, "stderr": done.stderr,
        "stdout": stdout, "timed_out": False, "was_truncated": False})}],
        "tools": [{"function": {"name": "file_system.read_file"}}]}
    delta, reason = probe.respond(request)
    assert reason == "tool_calls"
    assert json.loads(delta["tool_calls"][0]["function"]["arguments"]) == {"path": path}

    def effect(call_id, tool, arguments, structured):
        return {"type": "effect", "toolCallId": call_id,
                "detail": {"kind": "tool", "toolName": tool, "input": arguments},
                "state": {"status": "completed", "output": {
                    "type": "success", "content": [], "structured_content": structured}}}

    def call_message(call_id, name, arguments):
        return {"message": {"role": "assistant", "content": [{
            "type": "tool_call", "id": call_id, "name": name,
            "arguments": {"raw": json.dumps(arguments)}}]}}

    def result_message(call_id):
        return {"message": {"role": "tool", "content": [{"type": "text", "text": ""}],
                            "tool_call_id": call_id, "outcome": "success"}}

    def payload(effect, sid):
        return post_tool({"name": effect["detail"]["toolName"],
                          "tool_call_id": effect["toolCallId"],
                          "input": effect["detail"]["input"],
                          "status": effect["state"]["status"],
                          "structured": effect["state"]["output"]["structured_content"]}, sid)

    bash = effect("call_probe", "file_system.bash", {"command": probe.PROBE}, {
        "command": probe.PROBE, "returncode": 0, "stderr": "", "stdout": stdout,
        "timed_out": False, "was_truncated": False})
    lines = len(text.splitlines())
    size = len(text.encode("utf-8"))
    read = effect("call_read", "file_system.read_file", {"file_path": path}, {
        "content": text, "path": path, "offset": 0, "lines_read": lines,
        "total_lines": lines, "file_size_bytes": size, "returned_bytes": size,
        "was_truncated": False, "next_offset": None})
    entries = [
        {"message": {"role": "user", "content": [{"type": "text", "text": "run the probe"}]}},
        call_message("call_probe", "bash", {"command": probe.PROBE}),
        result_message("call_probe"),
        call_message("call_read", "read_file", {"path": path}),
        result_message("call_read"),
    ]
    session = unified_session(str(tmp_path / "session"), entries, [bash, read],
                              sid="s1", cwd=guest)

    class Runner:
        def __init__(self):
            self.prompts = []

        def __call__(self, prompt, model):
            self.prompts.append(prompt)
            answer, _reason = probe.respond({
                "messages": [{"role": "user", "content": prompt}], "tools": []})
            return answer["content"], None

    runner = Runner()
    stage = CodeMemoryStage(
        CodeMemoryConfig(enabled=True, max_cards=4, max_tokens=300, propose_every=1),
        "django/django", str(tmp_path / "cell"), fresh=True, runner=runner,
        optimizer_model="agent", agent="vibe")
    task = {"instance_id": "task-1", "repo": "django/django"}
    hook = stage.run_kwargs(task)["code_memory_after_tool"]
    stage.attest_attempt(attempt_id="task-1#attempt1", index=1, root=str(tree),
                         transcript=str(session), container_root=guest)
    channel = CodeMemoryChannel(hook, "vibe", mounts={guest: str(tree)})
    for settled in (bash, read):
        channel.answer(dict(payload(settled, "s1"), cwd=guest))
    run_dir = tmp_path / "run1"
    run_dir.mkdir()
    vibe_trace.to_claude(str(session), str(run_dir / "transcript.jsonl"))
    row = {}
    stage.after_task(task, {}, str(run_dir), row)

    assert row["code_memory"]["capture"]["digest"]["retained"] == 1, row
    assert row["code_memory"]["ledger"]["per_task"]["admitted"] == 1, row
    assert any(entry.get("symbols") for entry in probe._excerpts(runner.prompts[0]))

    later_command = "grep -n 'def alpha' pkg/source.py"
    later = effect("call_later", "file_system.bash", {"command": later_command}, {
        "command": later_command, "returncode": 0, "stderr": "",
        "stdout": "1:def alpha(value):\n", "timed_out": False, "was_truncated": False})
    later_entries = [
        {"message": {"role": "user", "content": [{"type": "text", "text": "inspect alpha"}]}},
        call_message("call_later", "bash", {"command": later_command}),
        result_message("call_later"),
    ]
    later_session = unified_session(str(tmp_path / "later-session"), later_entries, [later],
                                    sid="s2", cwd=guest)
    later_task = {"instance_id": "task-2", "repo": "django/django"}
    later_hook = stage.run_kwargs(later_task)["code_memory_after_tool"]
    stage.attest_attempt(attempt_id="task-2#attempt1", index=1, root=str(tree),
                         transcript=str(later_session), container_root=guest)
    later_channel = CodeMemoryChannel(later_hook, "vibe", mounts={guest: str(tree)})
    later_channel.answer(dict(payload(later, "s2"), cwd=guest))
    later_run = tmp_path / "run2"
    later_run.mkdir()
    vibe_trace.to_claude(str(later_session), str(later_run / "transcript.jsonl"))
    later_row = {}
    stage.after_task(later_task, {}, str(later_run), later_row)

    assert later_row["code_memory"]["delivery"]["cards"] == 1, later_row


def test_proposer_prefers_the_newest_retained_ref(probe):
    old = {"path": "pkg/source.py", "refs": ["old/0.0"], "symbols": ["old_symbol"]}
    new = {"path": "pkg/source.py", "refs": ["new/0.0"], "symbols": ["new_symbol"]}
    sessions = [{"id": "old/0", "refs": ["old/0.0"], "sequences": []},
                {"id": "new/0", "refs": ["new/0.0"], "sequences": []}]
    prompt = (probe.CODE_MEMORY_PROPOSER_MARKER + "\n\nSessions, oldest first\n"
              + json.dumps(sessions) + probe.EXCERPTS_HEADER + json.dumps([old, new]))

    fact = probe._grounded_fact(prompt)

    assert fact["sources"] == [{"ref": "new/0.0", "symbol": "new_symbol"}]
