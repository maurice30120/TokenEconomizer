import json
from pathlib import Path

import pytest

from tokeneconomizer.code_memory.observation import reads, records
from tokeneconomizer.code_memory.proof import verify_file
from tests.fixtures import work_sequences, workspace_json
from tests.test_live_hooks import call, env, repo, store_for  # noqa: F401


FIXTURES = Path(__file__).parent / "fixtures" / "code_memory"


def replay(tmp_path, case):
    transcript = tmp_path / "session.jsonl"
    text = (FIXTURES / f"copilot-{case}.jsonl").read_text()
    transcript.write_text(text.replace("__WORKSPACE__", workspace_json(tmp_path)))
    return transcript


def views(transcript, root):
    """The reads a Copilot log yields, in read order: what every view of the session attests."""
    return reads(records(transcript, "copilot"), root, host="copilot")


def test_actual_copilot_complete_view_attests_observed_content(tmp_path):
    transcript = replay(tmp_path, "complete")
    (tmp_path / "source.py").write_text("def observed(): return 9\n")
    (_position, read), = views(transcript, tmp_path)
    assert read["path"] == "source.py"
    proof = read["record"]["proof"]
    assert proof["sha256"] == "430001cddada1b2b29992eca2c9aa1512b555c60854c820b04b32605b303b4e9"


def test_actual_copilot_partial_and_large_reads_do_not_attest(tmp_path):
    for case in ("partial", "large"):
        assert views(replay(tmp_path, case), tmp_path) == []


def test_actual_copilot_preserves_unicode_and_crlf(tmp_path):
    transcript = replay(tmp_path, "unicode")
    (tmp_path / "source.txt").write_bytes("é🙂\r\nend\r\n".encode())
    proof = views(transcript, tmp_path)[0][1]["record"]["proof"]
    assert verify_file(tmp_path, proof)


def test_copilot_without_truncation_telemetry_is_not_evidence(tmp_path):
    transcript = replay(tmp_path, "complete")
    events = [json.loads(x) for x in transcript.read_text().splitlines()]
    del events[-1]["data"]["toolTelemetry"]
    transcript.write_text("\n".join(map(json.dumps, events)))
    assert views(transcript, tmp_path) == []


def test_copilot_changed_version_or_model_truncation_is_not_evidence(tmp_path):
    transcript = replay(tmp_path, "complete")
    original = [json.loads(x) for x in transcript.read_text().splitlines()]
    for mutate in ("version", "truncated"):
        events = json.loads(json.dumps(original))
        if mutate == "version":
            events[0]["data"]["copilotVersion"] = "unknown"
        else:
            events[-1]["data"]["toolTelemetry"]["metrics"]["resultForLlmLength"] = 3
        transcript.write_text("\n".join(map(json.dumps, events)))
        assert views(transcript, tmp_path) == []


def test_corrupted_recording_cannot_attest_a_file(tmp_path):
    transcript = replay(tmp_path, "complete")
    with transcript.open("ab") as stream:
        stream.write(b"\n\xff\n")
    assert views(transcript, tmp_path) == []


def test_copilot_recorded_views_flow_through_hook(tmp_path, monkeypatch):
    from tests.test_live_hooks import call, run_session
    from tokeneconomizer.plugin import sidecall
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    (repo / ".git" / "HEAD").write_text("ref: refs/heads/main\n")
    (repo / "source.py").write_text("def observed(): return 1\n")
    (repo / "support.py").write_text("def support(): return 0\n")
    env = {"TOKENECONOMIZER_HOME": str(tmp_path / "home"), "TE_FOLD_SYNC": "1", "TE_CODE_MEMORY": "on", "TE_MICROSKILLS": "off", "TE_TOOLPRUNE": "off", "TE_LOOPGUARD": "off"}
    candidate = {"id": "k", "claim": "Copilot observation",
                 "sources": [{"ref": "s0/0.0", "symbol": "observed"}],
                 "detector": {"scope": "pytest", "confirm": "passed"}}
    monkeypatch.setattr(sidecall, "runner_for", lambda *a, **kw: lambda *a: (json.dumps({"facts": [candidate]}), 0))
    for i in range(5):
        transcript = tmp_path / f"s{i}.jsonl"
        text = (FIXTURES / "copilot-complete.jsonl").read_text().replace("__WORKSPACE__", workspace_json(repo))
        # The recorded session starts with its request; the fixture begins at the view.
        text = json.dumps({"type": "user.message", "timestamp": "2026-11-24T10:00:00.000Z",
                           "data": {"content": "check"}}) + "\n" + text
        lines = text.splitlines()      # the request, the session header, then the view
        text += "\n" + "\n".join(line.replace("source.py", "support.py").replace("call_1", "call_2") for line in lines[2:]) + "\n"
        extra = [
            {"type": "tool.execution_start", "data": {"toolCallId": "sh", "toolName": "bash", "arguments": {"command": "pytest"}}},
            {"type": "tool.execution_complete", "data": {"toolCallId": "sh", "success": True, "result": {"content": "passed"}}},
            {"type": "session.shutdown", "data": {}},
        ]
        transcript.write_text(text + "\n".join(map(json.dumps, extra)))
        run_session(env, str(repo), f"s{i}", str(transcript), host="copilot")
    start = {"hook_event_name": "SessionStart", "source": "new", "session_id": "next", "cwd": str(repo)}
    assert "Copilot observation" not in json.dumps(call(env, start, host="copilot"))
    assert "Copilot observation" not in json.dumps(call(env, dict(start, source="resume"),
                                                       host="copilot"))
    payload = dict(start, hook_event_name="UserPromptSubmit", prompt="explain source.py")
    assert call(env, payload, host="copilot") == {}
    # A read of the covered file: top-level additionalContext, after the tool's result.
    read = {"hook_event_name": "PostToolUse", "session_id": "read", "cwd": str(repo), "tool_name": "Read",
            "tool_input": {"path": str(repo / "source.py")}, "tool_result": {"text_result_for_llm": "def observed(): return 1\n"}}
    assert "Copilot observation" in call(env, read, host="copilot")["additionalContext"]
    assert call(env, read, host="copilot") == {}
    (repo / "source.py").write_text("def observed(): return 2\n")
    assert "Copilot observation" not in json.dumps(call(env, dict(read, session_id="changed"),
                                                       host="copilot"))


def test_two_copilot_requests_are_one_session_with_a_work_sequence_each(tmp_path):
    """Two `user.message` events open one session with two work sequences; the `view` that
    follows each is the read of the sequence that message opened."""
    from tests.fixtures import code_memory_digest
    from tokeneconomizer.code_memory.stage import CodeMemory
    (tmp_path / "source.py").write_text("def observed(): return 1\n")
    (tmp_path / "support.py").write_text("def support(): return 0\n")
    events = [json.loads(line) for line in
              replay(tmp_path, "complete").read_text().splitlines()]
    header, view = events[0], events[1:]
    second = json.loads(json.dumps(view))
    for event in second:
        event["data"]["toolCallId"] = "call_2"
        event["data"]["arguments"] = {"path": str(tmp_path / "support.py")}
    request = {"type": "user.message", "timestamp": "2026-11-24T10:00:00.000Z",
               "data": {"content": "check source.py"}}
    later = {"type": "user.message", "timestamp": "2026-11-24T10:05:00.000Z",
             "data": {"content": "now support.py"}}
    transcript = tmp_path / "two.jsonl"
    transcript.write_text("\n".join(map(json.dumps,
                                        [header, request, *view, later, *second])))
    stage = CodeMemory("repo")
    stage.workspace, stage.host = tmp_path, "copilot"
    stage.update(transcript, iid="s0")
    prompts = []
    stage.runner = lambda prompt, model: (prompts.append(prompt) or '{"facts": []}', 0)
    stage._maybe_propose()
    digest = code_memory_digest(prompts[0])
    assert [(s["id"], work_sequences(s), s["refs"]) for s in digest["sessions"]] == [
        ("s0/0", [(0, "check source.py", ["s0/0.0"]),
                  (1, "now support.py", ["s0/1.0"])],
         ["s0/0.0", "s0/1.0"])]
    assert [e["path"] for e in digest["excerpts"]] == ["source.py", "support.py"]
    # This log carries no assistant message: no comment is invented.
    assert digest["comments"] == []


# ---- what the agent itself wrote: Copilot's own visible messages -----------------------------
# Shapes taken from a real 1.0.114 session (`~/.copilot/session-state/<id>/events.jsonl`) and from
# the 1.0.105 recording the fixtures above replay: an `assistant.message` carries the visible
# `data.content` (a string), the `data.toolRequests[]` it asked for (`{toolCallId, name,
# arguments}`), and -- on every message -- the model's hidden work (`reasoningBlocks`,
# `reasoningOpaque`, `encryptedContent`). `data.messageId` is unique per message while
# `data.turnId` repeats across the messages of one assistant turn.
def copilot_header(root, version="1.0.105"):
    """The `session.start` a session opens with: the version gates what a read may prove
    (1.0.105) and the cwd places its paths."""
    return {"type": "session.start", "timestamp": "2026-11-24T10:00:00.000Z",
            "data": {"sessionId": "b1cd93fa-732e-4ac8-a7c4-74c77fd7a191",
                     "copilotVersion": version, "selectedModel": "gpt-4o",
                     "context": {"cwd": str(root)}}}


def copilot_request(text, stamp="2026-11-24T10:00:00.000Z"):
    """A real user message: `user.message`, whose `data.content` is the text."""
    return {"type": "user.message", "timestamp": stamp, "data": {"content": text}}


def copilot_says(text, calls=(), message_id="m0", phase=None, turn="0"):
    """An `assistant.message`: what the person can read (`content`) and the requests it asked for,
    which Copilot writes in the same event. `phase` is the only visibility marker it writes
    (`None`, `commentary`, `final_answer`)."""
    return {"type": "assistant.message", "timestamp": "2026-11-24T10:00:00.000Z",
            "data": {"messageId": message_id, "content": text, "phase": phase, "turnId": turn,
                     "reasoningBlocks": [{"text": "hidden reasoning"}],
                     "reasoningOpaque": "b3BhcXVl", "encryptedContent": "c2VhbGVk",
                     "toolRequests": [{"toolCallId": cid, "name": name, "arguments": args,
                                       "type": "function"} for cid, name, args in calls]}}


def copilot_call(call_id, name, args, result="done"):
    """One tool call's start and its result, as Copilot logs them: `tool.execution_start` and
    `tool.execution_complete`, paired by call id."""
    return [{"type": "tool.execution_start", "timestamp": "2026-11-24T10:00:00.000Z",
             "data": {"toolCallId": call_id, "toolName": name, "arguments": args}},
            {"type": "tool.execution_complete", "timestamp": "2026-11-24T10:00:01.000Z",
             "data": {"toolCallId": call_id, "success": True, "result": {"content": result}}}]


def copilot_view(root, name, call_id):
    """One complete `view` of a workspace file: what a read is only evidence with, the truncation
    telemetry included."""
    content = (root / name).read_text()
    size = len(content.encode("utf-16-le")) // 2
    started, completed = copilot_call(call_id, "view", {"path": str(root / name)})
    completed["data"].update(result={"content": content}, toolTelemetry={
        "properties": {"command": "view", "viewType": "file",
                       "inputs": json.dumps(["path", "command"]),
                       "options": json.dumps({"truncateBasedOn": "tokenCount",
                                              "truncateStyle": "middle"})},
        "metrics": {"resultLength": size, "resultForLlmLength": size}})
    return [started, completed]


def fold_copilot(tmp_path, events, version="1.0.105"):
    """Fold one Copilot session into a Code Memory stage, as the hook does (host `copilot`)."""
    from tokeneconomizer.code_memory.stage import CodeMemory
    transcript = tmp_path / "session.jsonl"
    transcript.write_text("\n".join(map(json.dumps,
                                        [copilot_header(tmp_path, version), *events])))
    stage = CodeMemory("repo")
    stage.workspace, stage.host = tmp_path, "copilot"
    stage.update(transcript, iid="s0")
    return stage


def comments_of(stage):
    """The agent's own comments as the digest shows them: what it wrote, the refs they are about
    and how many times it wrote exactly that."""
    return [(c["text"], c["refs"], c["occurrences"]) for c in stage.digest.view()["comments"]]


def test_a_copilot_reply_reports_its_text_its_calls_and_its_position():
    """The reader the digest shares with Claude Code and Pi: every `assistant.message` in log
    order, with what the person can read and how many tool requests it carried. A message with
    text *and* requests is one reply, not two events to merge."""
    from tokeneconomizer.trace.copilot import copilot_replies
    events = [copilot_says("I will read both files", message_id="m1"),
              *copilot_call("c1", "view", {"path": "/repo/first.txt"}),
              copilot_says("", message_id="m2",
                           calls=[("c2", "view", {"path": "/repo/a.txt"}),
                                  ("c3", "view", {"path": "/repo/b.txt"})])]
    assert copilot_replies(events) == [(0, 0, "I will read both files"), (3, 2, "")]


def test_copilot_messages_of_one_turn_stay_separate_replies():
    """`turnId` repeats across the messages of one assistant turn and `messageId` is unique, so the
    turn cannot be the message key: each message keeps its own position, text and calls."""
    from tokeneconomizer.trace.copilot import copilot_replies
    events = [copilot_says("first", calls=[("c1", "view", {"path": "/r/a.txt"})],
                           message_id="a", turn="7"),
              copilot_says("second", calls=[("c2", "view", {"path": "/r/b.txt"}),
                                            ("c3", "glob", {"pattern": "*"})],
                           message_id="b", turn="7")]
    assert copilot_replies(events) == [(0, 1, "first"), (1, 2, "second")]


def test_only_the_agent_own_message_is_a_copilot_reply():
    """A prompt, an injected system message, a model-internal message and a tool result are
    entries the session carries: none of them is what the agent wrote."""
    from tokeneconomizer.trace.copilot import copilot_replies
    events = [copilot_request("read a.txt"),
              copilot_says("", message_id="m1"),
              {"type": "system.message", "data": {"content": "injected system text"}},
              {"type": "model.message", "data": {"content": "model-internal text"}},
              *copilot_call("c1", "view", {"path": "/r/a.txt"}, result="visible result")]
    assert copilot_replies(events) == [(1, 0, "")]


def test_an_incomplete_assistant_message_carries_no_text_and_no_call():
    """A message cut short or written without a payload adds no comment: no text, no call, never
    an exception that would cost the session its digest."""
    from tokeneconomizer.trace.copilot import copilot_replies
    events = [{"type": "assistant.message"},
              {"type": "assistant.message", "data": {"messageId": "m", "content": ["x"],
                                                     "toolRequests": "none"}},
              copilot_says("complete", message_id="m2")]
    assert copilot_replies(events) == [(1, 0, ""), (2, 0, "complete")]


def test_a_copilot_comment_says_which_reads_it_is_about(tmp_path):
    (tmp_path / "first.txt").write_text("observed\n")
    (tmp_path / "second.txt").write_text("also observed\n")
    stage = fold_copilot(tmp_path, [
        copilot_request("read both"),
        *copilot_view(tmp_path, "first.txt", "c1"),
        *copilot_view(tmp_path, "second.txt", "c2"),
        copilot_says("both files return text", message_id="m1")])
    assert comments_of(stage) == [("both files return text", ["s0/0.0", "s0/0.1"], 1)]
    (shown,) = stage.digest.view()["comments"]
    assert [p["session"] for p in shown["provenance"]] == ["s0"]


def test_a_copilot_text_beside_its_next_calls_belongs_to_the_reads_before_it(tmp_path):
    """Copilot writes a message's text and the requests it asked for in ONE event: the text joins
    the series whose results are already there, and the message's own calls open the series the
    next comment is about -- the same rule as Claude Code and Pi."""
    for name in ("first.txt", "second.txt", "third.txt"):
        (tmp_path / name).write_text(f"{name} returns its name\n")
    stage = fold_copilot(tmp_path, [
        copilot_request("read them all"),
        *copilot_view(tmp_path, "first.txt", "c1"),
        copilot_says("first returns its name", message_id="m1",
                     calls=[("c2", "view", {"path": str(tmp_path / "second.txt")}),
                            ("c3", "view", {"path": str(tmp_path / "third.txt")})]),
        *copilot_view(tmp_path, "second.txt", "c2"),
        *copilot_view(tmp_path, "third.txt", "c3"),
        copilot_says("both carry their name", message_id="m2", phase="final_answer")])
    assert comments_of(stage) == [("first returns its name", ["s0/0.0"], 1),
                                  ("both carry their name", ["s0/0.1", "s0/0.2"], 1)]


def test_a_copilot_series_that_read_nothing_owns_no_comment(tmp_path):
    """A bash call and its result are a call series without a read: what the agent says about them
    is no comment on any observation."""
    (tmp_path / "source.txt").write_text("observed\n")
    stage = fold_copilot(tmp_path, [
        copilot_request("run the tests"),
        *copilot_call("b1", "bash", {"command": "pytest"}, result="passed"),
        copilot_says("the tests pass", message_id="m1"),
        *copilot_view(tmp_path, "source.txt", "c1"),
        copilot_says("source.txt says observed", message_id="m2")])
    assert comments_of(stage) == [("source.txt says observed", ["s0/0.0"], 1)]


def test_a_copilot_user_message_closes_the_comment_window(tmp_path):
    """A new user message opens the next work sequence: a reply written after it comments on that
    sequence's reads, never on the ones before, and one written before that sequence read anything
    owns nothing."""
    for name in ("first.txt", "second.txt"):
        (tmp_path / name).write_text(f"{name} returns its name\n")
    stage = fold_copilot(tmp_path, [
        copilot_request("read first.txt"),
        *copilot_view(tmp_path, "first.txt", "c1"),
        copilot_says("first.txt is observed", message_id="m1"),
        copilot_request("now second.txt", "2026-11-24T10:05:00.000Z"),
        copilot_says("about to look", message_id="m2"),
        *copilot_view(tmp_path, "second.txt", "c2"),
        copilot_says("second.txt is observed", message_id="m3")])
    shown = stage.digest.view()["comments"]
    assert [(c["text"], c["refs"], [p["sequence"] for p in c["provenance"]])
            for c in shown] == [("first.txt is observed", ["s0/0.0"], ["s0/0"]),
                                ("second.txt is observed", ["s0/1.0"], ["s0/1"])]


def test_identical_copilot_comments_are_one_entry_with_their_occurrences(tmp_path):
    (tmp_path / "source.txt").write_text("observed\n")
    stage = fold_copilot(tmp_path, [
        copilot_request("read source.txt"),
        *copilot_view(tmp_path, "source.txt", "c1"),
        copilot_says("source.txt is observed", message_id="m1"),
        copilot_says("it holds one line", message_id="m2"),
        copilot_says("source.txt is observed", message_id="m3")])
    assert comments_of(stage) == [("source.txt is observed", ["s0/0.0"], 2),
                                  ("it holds one line", ["s0/0.0"], 1)]
    first, _second = stage.digest.view()["comments"]
    assert [p["position"] for p in first["provenance"]] == sorted(
        p["position"] for p in first["provenance"])


def test_a_copilot_session_that_wrote_nothing_has_no_comment(tmp_path):
    (tmp_path / "source.txt").write_text("observed\n")
    stage = fold_copilot(tmp_path, [copilot_request("read source.txt"),
                                    *copilot_view(tmp_path, "source.txt", "c1")])
    view = stage.digest.view()
    assert view["comments"] == []
    assert [e["path"] for e in view["excerpts"]] == ["source.txt"]


def test_reasoning_tool_results_and_injections_are_no_copilot_comment(tmp_path):
    """What the person cannot read is no comment: Copilot writes the model's hidden work on every
    message (`reasoningBlocks`, `reasoningOpaque`, `encryptedContent`), and its results and
    injections as other events."""
    (tmp_path / "source.txt").write_text("observed\n")
    hidden = copilot_says("", message_id="m1",
                          calls=[("c1", "view", {"path": str(tmp_path / "source.txt")})])
    hidden["data"]["reasoningBlocks"] = [{"text": "I should read the source file"}]
    stage = fold_copilot(tmp_path, [
        copilot_request("read source.txt"),
        {"type": "system.message", "data": {"content": "injected system text"}},
        {"type": "human_response.recorded", "data": {"content": "an answer nobody typed"}},
        hidden,
        *copilot_view(tmp_path, "source.txt", "c1"),
        {"type": "model.message", "data": {"content": "model-internal text"}}])
    view = stage.digest.view()
    assert [e["path"] for e in view["excerpts"]] == ["source.txt"]
    assert view["comments"] == []


def test_a_truncated_copilot_trace_attests_nothing(tmp_path):
    """A Copilot log is read strictly: one line cut in half yields no event at all, so the session
    keeps neither its read nor a comment -- and the fold still completes."""
    from tokeneconomizer.code_memory.stage import CodeMemory
    (tmp_path / "source.txt").write_text("observed\n")
    text = "\n".join(map(json.dumps, [
        copilot_header(tmp_path), copilot_request("read source.txt"),
        *copilot_view(tmp_path, "source.txt", "c1"),
        copilot_says("source.txt is observed", message_id="m1")]))
    transcript = tmp_path / "session.jsonl"
    transcript.write_text(text[:-20])
    stage = CodeMemory("repo")
    stage.workspace, stage.host = tmp_path, "copilot"
    stage.update(transcript, iid="s0")
    view = stage.digest.view()
    assert view["sessions"] == [] and view["comments"] == []


# ---- parity: the same work on the three hosts ------------------------------------------------
def claude_read_and_say(root, name, n, said):
    """A complete `Read` of a file as Claude Code logs it, then what the agent wrote about it."""
    content = (root / name).read_text()
    lines = len(content.splitlines())
    return [{"type": "assistant", "message": {"content": [
                {"type": "tool_use", "id": f"r{n}", "name": "Read",
                 "input": {"file_path": str(root / name)}}]}},
            {"type": "user", "message": {"content": [
                {"type": "tool_result", "tool_use_id": f"r{n}", "content": content}]},
             "toolUseResult": {"type": "text", "file": {
                 "filePath": str(root / name), "content": content, "startLine": 1,
                 "numLines": lines, "totalLines": lines}}},
            {"type": "assistant", "message": {"content": [{"type": "text", "text": said}]}}]


def pi_read_and_say(root, name, n, said):
    """A complete `read` of a file as Pi logs it (an assistant `toolCall`, its `toolResult`), then
    what the agent wrote about it."""
    content = (root / name).read_text()
    return [{"role": "assistant", "content": [
                {"type": "toolCall", "id": f"r{n}", "name": "read",
                 "arguments": {"path": str(root / name)}}]},
            {"role": "toolResult", "toolCallId": f"r{n}", "toolName": "read", "isError": False,
             "content": [{"type": "text", "text": content}]},
            {"role": "assistant", "content": [{"type": "text", "text": said}]}]


def pi_transcript(root, messages):
    """The same messages as a Pi session: a `session` header, then entries linked to the one
    before it (Pi stores a conversation as a tree)."""
    events = [{"type": "session", "id": "head", "version": 3, "cwd": str(root),
               "timestamp": "2026-11-24T10:00:00.000Z"}]
    for n, message in enumerate(messages):
        events.append({"type": "message", "id": f"e{n}", "parentId": events[-1]["id"],
                       "timestamp": "2026-11-24T10:00:01.000Z", "message": message})
    return events


def test_the_three_hosts_report_the_same_comments_for_the_same_work(tmp_path):
    """One work sequence on Claude Code, Pi and Copilot -- a prompt, a complete read, the agent's
    own comment, a second request, a complete read, its comment -- gives the same Code Memory
    Comments: the host's trace representation changes, the digest's rules do not."""
    from tokeneconomizer.code_memory.digest import Digest, session_unit
    for name in ("first.txt", "second.txt"):
        (tmp_path / name).write_text(f"{name} returns its name\n")
    expected = [("first.txt returns its name", ["s0/0.0"], 1),
                ("second.txt returns its name", ["s0/1.0"], 1)]
    claude = [{"type": "user", "message": {"content": [{"type": "text", "text": "read first.txt"}]}},
              *claude_read_and_say(tmp_path, "first.txt", 0, expected[0][0]),
              {"type": "user", "message": {"content": [{"type": "text",
                                                        "text": "now second.txt"}]}},
              *claude_read_and_say(tmp_path, "second.txt", 1, expected[1][0])]
    pi = pi_transcript(tmp_path, [
        {"role": "user", "content": [{"type": "text", "text": "read first.txt"}]},
        *pi_read_and_say(tmp_path, "first.txt", 0, expected[0][0]),
        {"role": "user", "content": [{"type": "text", "text": "now second.txt"}]},
        *pi_read_and_say(tmp_path, "second.txt", 1, expected[1][0])])
    copilot = [copilot_header(tmp_path), copilot_request("read first.txt"),
               *copilot_view(tmp_path, "first.txt", "c1"),
               copilot_says(expected[0][0], message_id="m1"),
               copilot_request("now second.txt", "2026-11-24T10:05:00.000Z"),
               *copilot_view(tmp_path, "second.txt", "c2"),
               copilot_says(expected[1][0], message_id="m2", phase="final_answer")]
    for host, events in (("claude", claude), ("pi", pi), ("copilot", copilot)):
        transcript = tmp_path / f"{host}.jsonl"
        transcript.write_text("\n".join(map(json.dumps, events)))
        digest = Digest([session_unit(transcript, tmp_path, "s0", host=host)])
        assert [(c["text"], c["refs"], c["occurrences"])
                for c in digest.view()["comments"]] == expected, host


# ---- the full text of an effective injection, shown in the CLI ---------------------------
CODE_MEMORY_ON = {"TE_CODE_MEMORY": "on", "TE_MICROSKILLS": "off", "TE_LOOPGUARD": "off",
                "TE_TOOLPRUNE": "off"}
MULTILINE = "The retry bound is two attempts,\nand the second one is logged."
LONG = ("Prefer `python -m pytest` over the bare command: the bare one is not installed "
        "in this repository's environment, so it fails before any test is collected, and the "
        "failure looks like a broken test file rather than a missing tool.")


def code_memory_for(env, repo, claims, symbol="observed"):
    """Commit one card per `(file, claim)` to this repository's Code Memory, as a fold would
    under the single six-field contract (#247): a symbol proof over the declaration the file
    holds, saved for the hosts these tests drive. A file no grammar covers -- a `.txt` -- can
    hold no symbol proof, so the claims name declared `.py` files; the file itself stays the
    mention that makes the card eligible."""
    from tokeneconomizer.code_memory.proof import symbol_proof
    from tokeneconomizer.code_memory.stage import CodeMemory
    from tokeneconomizer.plugin.context import LiveContext
    from tokeneconomizer.plugin.hosts import ClaudeCode, Copilot, Pi
    enabled = dict(env, **CODE_MEMORY_ON)
    source = LiveContext.build(ClaudeCode(), repo, enabled)
    stage = CodeMemory.load(source.repo.key, source.mech_dir)
    for path, claim in claims.items():
        (Path(repo) / path).write_text(f"def {symbol}():\n    return 1\n")
        proof = symbol_proof(repo, path, (Path(repo) / path).read_bytes(), symbol)
        assert proof is not None      # the fixture plants a contract that really verifies
        stage.facts[path] = CodeMemory.FACT_CLS(
            {"id": path, "claim": claim, "injection": claim, "detector": {},
             "proof": [proof],
             "provenance": {"sources": [{"path": path, "session": "s0"}]}})
    for host in (ClaudeCode(), Copilot(), Pi()):
        stage.save(LiveContext.build(host, repo, enabled).mech_dir)
    return enabled


def tool_call(repo, sid="shown", command="cat a.py b.py"):
    """A Copilot PostToolUse whose shell command names the covered files of `code_memory_for`."""
    return {"hook_event_name": "PostToolUse", "session_id": sid, "cwd": repo,
            "tool_name": "Bash", "tool_input": {"command": command},
            "tool_response": {"content": "observed\n"}}


def test_an_effective_injection_is_shown_in_full_and_delivered_unchanged(env, repo):
    """The CLI shows exactly the block the model was given -- every card, the multiline claim,
    the long claim, no label, no summary, no truncation -- and the model channel is the same
    object it would be without the display."""
    enabled = code_memory_for(env, repo, {"a.py": MULTILINE, "b.py": LONG})
    out = call(enabled, tool_call(repo), host="copilot")
    block = out["additionalContext"]
    # The model channel: one block, one line per card, the claim text verbatim as the card's.
    assert block.endswith("\n") and block.count("\n- ") == 2
    assert json.dumps(MULTILINE) in block and json.dumps(LONG) in block
    assert len(block.splitlines()) == 3 and len(LONG) > 200
    # The display channel: the same text, integral, and nothing else printed.
    assert set(out) == {"additionalContext", "progress"}
    assert out["progress"] == [block]
    # The model channel is what it was without the display: a host that shows no notice
    # delivers the same bytes for the same stage.
    assert call(enabled, tool_call(repo, sid="no-display"), host="claude")[
        "hookSpecificOutput"]["additionalContext"] == block
    # One injection, accounted once.
    doc = store_for(enabled, repo, "copilot").read("sessions/shown.json")
    assert doc["code_memory_given"] == ["a.py", "b.py"]


def _no_delivery(enabled, repo, case):
    """The environment, or the repository state, of one case where nothing is delivered."""
    if case == "off":
        return dict(enabled, TE_CODE_MEMORY="off")
    if case == "shadow":
        return dict(enabled, TE_SHADOW="1")
    if case == "budget":
        return dict(enabled, TE_CODE_MEMORY_MAX_TOKENS="1")
    if case == "stale":
        (Path(repo) / "a.py").write_text("changed\n")
        return enabled
    raise AssertionError(f"unknown case {case}")


@pytest.mark.parametrize("case", ["off", "shadow", "budget", "stale"])
def test_nothing_delivered_shows_nothing(env, repo, case):
    """Code Memory off, shadow, an exhausted allowance and a card whose proof no longer matches
    all deliver no block; none of them shows a notification either."""
    enabled = code_memory_for(env, repo, {"a.py": MULTILINE})
    assert call(_no_delivery(enabled, repo, case), tool_call(repo, sid=f"no-{case}",
                                                      command="cat a.py"),
                host="copilot") == {}


def test_a_repeat_call_delivers_nothing_and_shows_nothing(env, repo):
    """The card is given once per conversation; the repeat that the allowance refuses is as
    silent in the display as it is for the model."""
    enabled = code_memory_for(env, repo, {"a.py": MULTILINE})
    read = tool_call(repo, command="cat a.py")
    assert json.dumps(MULTILINE) in call(enabled, read, host="copilot")["additionalContext"]
    assert call(enabled, read, host="copilot") == {}


@pytest.mark.parametrize("host", ["claude", "pi"])
def test_only_copilot_was_asked_for_the_display(env, repo, host):
    """Claude Code's output is unchanged, and Pi's extension shows the same block itself
    (`sendMessage` with `display: true`), so a notice here would show it twice."""
    enabled = code_memory_for(env, repo, {"a.py": MULTILINE})
    out = call(enabled, tool_call(repo, sid=host, command="cat a.py"),
               host=None if host == "claude" else host)
    assert json.dumps(MULTILINE) in out["hookSpecificOutput"]["additionalContext"]
    assert set(out) == {"hookSpecificOutput"}


def test_a_notice_another_mechanism_puts_on_the_same_hook_is_kept(env, repo, monkeypatch):
    """Code Memory's notice rides the native merge: the loop guard's notice on the same
    PostToolUse still reaches the CLI, and the model channel stays the block alone."""
    from tokeneconomizer.plugin import hosts
    from tokeneconomizer.plugin.controller import LiveController
    enabled = code_memory_for(env, repo, {"a.py": MULTILINE})
    monkeypatch.setattr(LiveController, "_guard_tool",
                        lambda _self: hosts.Copilot().notice("stuck turn notice"))
    out = call(enabled, tool_call(repo, command="cat a.py"), host="copilot")
    assert out["progress"] == [out["additionalContext"], "stuck turn notice"]
    assert set(out) == {"additionalContext", "progress"}


def test_the_vs_code_chat_variant_carries_the_block_on_its_own_notice_key(env, repo):
    """Copilot chat in VS Code is the same host on another surface: it reads
    `hookSpecificOutput.additionalContext` and, having no progress line, answers
    `notice` with `systemMessage`. Code Memory asks the host for a notice, so the block rides
    that key there -- no `progress` line is invented -- and the model channel is unchanged."""
    enabled = code_memory_for(env, repo, {"a.py": MULTILINE})
    payload = dict(tool_call(repo, sid="vscode", command="cat a.py"),
                   transcript_path="/h/workspaceStorage/x/GitHub.copilot-chat/transcripts/v.jsonl")
    out = call(enabled, payload)                    # no `--host`: the transcript names the surface
    block = out["hookSpecificOutput"]["additionalContext"]
    assert json.dumps(MULTILINE) in block
    assert out["systemMessage"] == block
    assert set(out) == {"hookSpecificOutput", "systemMessage"}
