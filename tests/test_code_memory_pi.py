import hashlib
import json
from pathlib import Path

from tokeneconomizer.code_memory.observation import reads, records
from tokeneconomizer.code_memory.stage import CodeMemory, match_strength
from tests.fixtures import work_sequences, workspace_json

# The exactly six fields a contract proof carries, as spec #247 states them. This is the
# test's own literal, deliberately independent of any constant the product defines.
SIX_FIELDS = {"path", "symbol", "language", "grammar_version", "runtime_version", "sha256"}


def session_reads(path, root, captures=None):
    """The reads a Pi session log yields, in read order: what every read of the session attests."""
    return reads(records(path, "pi"), root, host="pi", captures=captures)


def test_real_pi_session_recordings(tmp_path):
    fixtures = Path(__file__).parent / "fixtures" / "code_memory"
    for case in ("complete", "partial", "large"):
        transcript = tmp_path / f"{case}.jsonl"
        transcript.write_text((fixtures / f"pi-{case}.jsonl").read_text().replace("__WORKSPACE__", workspace_json(tmp_path)))
        paths = {read["path"] for _position, read in session_reads(transcript, tmp_path)}
        assert ("source.py" in paths) == (case == "complete")


def session(path, root, args, output, *, details=None, failed=False):
    entries = [
        {"type": "session", "version": 3, "id": "s", "cwd": str(root)},
        {"type": "message", "id": "a", "parentId": None, "message": {"role": "assistant", "content": [{"type": "toolCall", "id": "r", "name": "read", "arguments": args}]}},
        {"type": "message", "id": "b", "parentId": "a", "message": {"role": "toolResult", "toolCallId": "r", "toolName": "read", "isError": failed, "details": details, "content": [{"type": "text", "text": output}]}},
    ]
    path.write_text("\n".join(map(json.dumps, entries)))


def test_pi_complete_read_uses_bytes_observed_before_file_changes(tmp_path):
    path = tmp_path / "session.jsonl"
    session(path, tmp_path, {"path": "source.txt"}, "old version\n")
    (tmp_path / "source.txt").write_text("changed\n")
    (_position, read), = session_reads(path, tmp_path)
    assert read["path"] == "source.txt"
    assert read["record"]["proof"]["sha256"] == "6e7b43edb0cd439076a2dab27515ed5d563dda0acc5639ae1f6c922d92d7871c"


def test_pi_rejects_partial_failed_and_truncated_results(tmp_path):
    path = tmp_path / "session.jsonl"
    for args, text, details, failed in [
        ({"path": "source.txt", "offset": 1}, "partial", None, False),
        ({"path": "source.txt", "limit": 1}, "partial", None, False),
        ({"path": "source.txt"}, "partial", {"truncation": {"truncated": True}}, False),
        ({"path": "source.txt"}, "partial\n\n[Showing lines 1-1 of 2. Use offset=2 to continue.]", None, False),
        ({"path": "source.txt"}, "partial", None, True),
        ({"path": "source.txt"}, "invalid \ufffd bytes", None, False),
    ]:
        session(path, tmp_path, args, text, details=details, failed=failed)
        assert session_reads(path, tmp_path) == []


def test_pi_hook_learns_from_recorded_active_sessions(tmp_path, monkeypatch):
    from tests.test_live_hooks import call, run_session
    fixtures = Path(__file__).parent / "fixtures" / "code_memory"
    from tokeneconomizer.plugin import sidecall
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    (repo / ".git" / "HEAD").write_text("ref: refs/heads/main\n")
    (repo / "source.py").write_text("def observed(): return 1\n")
    (repo / "support.py").write_text("def support(): return 0\n")
    env = {"TOKENECONOMIZER_HOME": str(tmp_path / "home"), "TE_FOLD_SYNC": "1", "TE_CODE_MEMORY": "on", "TE_MICROSKILLS": "off", "TE_TOOLPRUNE": "off", "TE_LOOPGUARD": "off"}
    candidate = {"id": "k", "claim": "Pi observation",
                 "sources": [{"ref": "s1/0.0", "symbol": "observed"}],
                 "detector": {"scope": "pytest", "confirm": "passed"}}
    monkeypatch.setattr(sidecall, "runner_for", lambda *a, **kw: lambda *a: (json.dumps({"facts": [candidate]}), 0))
    counts = []
    from tokeneconomizer.plugin.context import LiveContext
    from tokeneconomizer.plugin.hosts import Pi
    from tokeneconomizer.code_memory.stage import CodeMemory
    ctx = LiveContext.build(Pi(), str(repo), env)
    for i in range(5):
        transcript = tmp_path / f"s{i}.jsonl"
        transcript.write_text((fixtures / "pi-complete.jsonl").read_text().replace("__WORKSPACE__", workspace_json(repo)))
        with transcript.open("a") as f:
            f.write("\n" + json.dumps({"type": "message", "id": "x", "parentId": "474c3ba4", "message": {"role": "assistant", "content": [{"type": "toolCall", "id": "other", "name": "read", "arguments": {"path": "support.py"}}]}}))
            f.write("\n" + json.dumps({"type": "message", "id": "y", "parentId": "x", "message": {"role": "toolResult", "toolCallId": "other", "toolName": "read", "isError": False, "content": [{"type": "text", "text": "def support(): return 0\n"}]}}))
            f.write("\n" + json.dumps({"type": "message", "id": "c", "parentId": "y", "message": {"role": "assistant", "content": [{"type": "toolCall", "id": "t", "name": "bash", "arguments": {"command": "pytest"}}]}}))
            f.write("\n" + json.dumps({"type": "message", "id": "d", "parentId": "c", "message": {"role": "toolResult", "toolCallId": "t", "toolName": "bash", "isError": False, "content": [{"type": "text", "text": "passed"}]}}))
        run_session(env, str(repo), f"s{i}", str(transcript), host="pi")
        stage = CodeMemory.load(ctx.repo.key, ctx.mech_dir)
        stage.workspace = repo
        # A call naming the covered file is the only way the card reaches a context.
        mentions = [(s, p, match_strength("cat source.py", s, k), k)
                    for s, p, k in stage.nameable()]
        counts.append((len(stage.facts),
                      int("Pi observation" in stage.selection(mentions=mentions)[0])))
    # Admitted on the fold that proposes it, and injectable at once: no confirmation to earn.
    assert counts == [(0, 0), (1, 1), (1, 1), (1, 1), (1, 1)]
    start = {"hook_event_name": "SessionStart", "source": "startup", "session_id": "next", "cwd": str(repo)}
    assert call(env, start, host="pi") == {}     # no Code Memory at session start
    payload = dict(start, hook_event_name="UserPromptSubmit", prompt="explain source.py")
    assert call(env, payload, host="pi") == {}   # none after a prompt either
    assert call(env, dict(payload, session_id="other", prompt="rename widget"), host="pi") == {}
    # A read of the covered file: the extension sends it as a steering message after the result.
    read = {"hook_event_name": "PostToolUse", "session_id": "read", "cwd": str(repo), "tool_name": "read",
            "tool_input": {"path": "source.py"}, "tool_response": {"content": "def observed(): return 1\n", "isError": False}}
    assert call(env, dict(read, tool_response={"content": "read failed", "isError": True}),
                host="pi") == {}
    assert "Pi observation" in call(env, read, host="pi")["hookSpecificOutput"]["additionalContext"]
    assert call(env, read, host="pi") == {}
    call(env, dict(read, hook_event_name="SessionEnd", reason="other",
                   transcript_path=str(tmp_path / "s0.jsonl")), host="pi")
    read_row = next(row for row in ctx.store.read_lines("ledger.jsonl") if row["session_id"] == "read")
    fid = next(iter(CodeMemory.load(ctx.repo.key, ctx.mech_dir).facts))
    assert read_row["code_memory"]["injected_cards"] == [fid]
    assert read_row["code_memory"]["injected_tokens"] > 0
    from tokeneconomizer.plugin import cli
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    def command(action):
        return cli.main(["--host", "pi", "--cwd", str(repo), "code-memory", action, fid])
    assert command("forget") == 0
    assert "Pi observation" not in json.dumps(call(env, dict(read, session_id="forgotten"), host="pi"))
    (repo / "source.py").unlink()
    assert command("unforget") == 0
    assert "Pi observation" not in json.dumps(call(env, dict(read, session_id="later"), host="pi"))
    (repo / "source.py").write_text("def observed(): return 1\n")
    assert "Pi observation" in json.dumps(call(env, dict(read, session_id="restored"), host="pi"))


# ---- partial reads, captured at the instant they returned --------------------------------
STATE = "state"


def pi_read(data, offset=None, limit=None, max_lines=2000):
    """The exact text Pi 1.6.0's `read` returns for these arguments over `data`."""
    lines = data.decode("utf-8").split("\n")
    start = 1 if offset is None else offset
    wanted = max_lines if limit is None else min(limit, max_lines)
    end = min(len(lines), start - 1 + wanted)
    body = "\n".join(lines[start - 1:end])
    rest = len(lines) - end
    if rest <= 0:
        return body
    if limit is not None and end == start - 1 + limit:
        return body + f"\n\n[{rest} more lines in file. Use offset={end + 1} to continue.]"
    return (body + f"\n\n[Showing lines {start}-{end} of {len(lines)}. "
            f"Use offset={end + 1} to continue.]")


def capture_read(root, args, text, tool_use_id="r", session_id="s"):
    """What the PostToolUse hook writes for one read; returns the session's capture directory."""
    from types import SimpleNamespace
    from tokeneconomizer.code_memory.capture import record, session_dir
    from tokeneconomizer.plugin.store import Store
    store = Store(str(root / STATE))
    record(store, session_id, SimpleNamespace(repo=SimpleNamespace(root=str(root))),
           {"hook_event_name": "PostToolUse", "session_id": session_id, "tool_name": "read",
            "tool_use_id": tool_use_id, "tool_input": args,
            "tool_response": {"content": text, "isError": False}})
    return session_dir(store, session_id)


def reads_session(path, root, reads, bash=None, details=None,
                  message="Work on the files.", stamp="2026-11-24T10:00:00.000Z"):
    """A Pi session log: one real user message, then an assistant turn per (id, args) and its
    tool result. The message opens the session, so the reads are its
    first units (`<iid>/0.0`, `<iid>/0.1`...)."""
    entries = [{"type": "session", "version": 3, "id": "s", "cwd": str(root)},
               {"type": "message", "id": "p", "parentId": None, "timestamp": stamp,
                "message": {"role": "user", "content": [{"type": "text", "text": message}]}}]
    parent = "p"
    for i, (call_id, args, text, failed) in enumerate(reads):
        call = {"type": "message", "id": f"a{i}", "parentId": parent,
                "message": {"role": "assistant", "content": [
                    {"type": "toolCall", "id": call_id, "name": "read", "arguments": args}]}}
        result = {"type": "message", "id": f"b{i}", "parentId": f"a{i}",
                  "message": {"role": "toolResult", "toolCallId": call_id, "toolName": "read",
                              "isError": failed, "details": details,
                              "content": [{"type": "text", "text": text}]}}
        entries += [call, result]
        parent = f"b{i}"
    if bash:
        entries += [
            {"type": "message", "id": "c", "parentId": parent,
             "message": {"role": "assistant", "content": [
                 {"type": "toolCall", "id": "t", "name": "bash",
                  "arguments": {"command": bash[0]}}]}},
            {"type": "message", "id": "d", "parentId": "c",
             "message": {"role": "toolResult", "toolCallId": "t", "toolName": "bash",
                         "isError": False, "content": [{"type": "text", "text": bash[1]}]}}]
    path.write_text("\n".join(map(json.dumps, entries)))


SOURCE = b"def alpha():\n    return 1\n\ndef beta():\n    # beta marker\n    return 2\n"


def test_a_partial_read_proves_the_symbol_it_crossed(tmp_path):
    from tokeneconomizer.code_memory.capture import load
    source = tmp_path / "source.py"
    source.write_bytes(SOURCE)
    args, text = {"path": "source.py", "offset": 2, "limit": 1}, pi_read(SOURCE, 2, 1)
    path = tmp_path / "session.jsonl"
    reads_session(path, tmp_path, [("r", args, text, False)])
    captures = capture_read(tmp_path, args, text)
    (_position, read), = session_reads(path, tmp_path, captures)
    assert read["path"] == "source.py"
    record = read["record"]
    assert "proof" not in record and record is not None
    assert record["partial"] is True
    assert sorted(record["symbols"]) == ["alpha"]
    assert set(record["symbols"]["alpha"]) == SIX_FIELDS
    assert record["symbols"]["alpha"]["symbol"] == "alpha"
    assert record["observed"] == {"reads": [{"offset": 2, "lines": 1}], "total_lines": 7}
    # the part that was never read is not presented as observed
    assert record["content"] == "    return 1"
    assert "beta marker" not in json.dumps(record)
    # the capture keeps the read's metadata and proofs, never a copy of the file
    from tokeneconomizer.code_memory.capture import load
    assert load(captures)["r"] == {
        "tool_use_id": "r", "path": "source.py",
        "version": hashlib.sha256(SOURCE).hexdigest(),
        "offset": 2, "lines": 1, "total_lines": 7,
        "result": hashlib.sha256(text.encode("utf-8")).hexdigest(),
        "symbols": {"alpha": record["symbols"]["alpha"]}}
    assert not [p for p in Path(captures).iterdir() if p.name != "index.json"]


def test_a_partial_read_without_its_capture_is_not_an_observation(tmp_path):
    source = tmp_path / "source.py"
    source.write_bytes(SOURCE)
    args, text = {"path": "source.py", "offset": 2, "limit": 1}, pi_read(SOURCE, 2, 1)
    path = tmp_path / "session.jsonl"
    reads_session(path, tmp_path, [("r", args, text, False)])
    assert session_reads(path, tmp_path) == []
    assert session_reads(path, tmp_path, captures=tmp_path / "missing") == []


def test_a_capture_of_another_version_proves_nothing(tmp_path):
    source = tmp_path / "source.py"
    old = SOURCE
    source.write_bytes(old)
    args, text = {"path": "source.py", "offset": 2, "limit": 1}, pi_read(old, 2, 1)
    captures = capture_read(tmp_path, args, text)
    source.write_bytes(old.replace(b"return 1", b"return 4"))
    path = tmp_path / "session.jsonl"
    reads_session(path, tmp_path, [("r", args, pi_read(source.read_bytes(), 2, 1), False)])
    assert session_reads(path, tmp_path, captures) == []


def test_a_capture_outside_the_workspace_proves_nothing(tmp_path):
    source = tmp_path / "source.py"
    source.write_bytes(SOURCE)
    args, text = {"path": "source.py", "offset": 2, "limit": 1}, pi_read(SOURCE, 2, 1)
    captures = Path(capture_read(tmp_path, args, text))
    index = json.loads((captures / "index.json").read_text())
    index["captures"][0]["path"] = "../source.py"
    (captures / "index.json").write_text(json.dumps(index))
    path = tmp_path / "session.jsonl"
    reads_session(path, tmp_path, [("r", args, text, False)])
    assert session_reads(path, tmp_path, str(captures)) == []


def test_a_failed_read_never_becomes_an_observation(tmp_path):
    source = tmp_path / "source.py"
    source.write_bytes(SOURCE)
    args, text = {"path": "source.py", "offset": 2, "limit": 1}, pi_read(SOURCE, 2, 1)
    captures = capture_read(tmp_path, args, text)
    path = tmp_path / "session.jsonl"
    reads_session(path, tmp_path, [("r", args, text, True)])
    assert session_reads(path, tmp_path, captures) == []


def test_a_file_changed_between_the_read_and_the_fold_still_proves_the_read(tmp_path):
    """The proofs were computed at read time over the bytes the read returned: a later edit of
    the file neither rewrites them nor invalidates the observation -- it only makes them stale,
    which delivery checks against the file as it is now."""
    from tokeneconomizer.code_memory.proof import verify_proof
    source = tmp_path / "source.py"
    source.write_bytes(SOURCE)
    args, text = {"path": "source.py", "offset": 2, "limit": 1}, pi_read(SOURCE, 2, 1)
    captures = capture_read(tmp_path, args, text)
    source.write_bytes(SOURCE.replace(b"return 1", b"return 9"))
    path = tmp_path / "session.jsonl"
    reads_session(path, tmp_path, [("r", args, text, False)])
    (_position, read), = session_reads(path, tmp_path, captures)
    proof = read["record"]["symbols"]["alpha"]
    assert proof["symbol"] == "alpha" and verify_proof(tmp_path, proof) is False
    # the file's own version as it was read is what the record carries
    assert read["record"]["version"] == hashlib.sha256(SOURCE).hexdigest()
    assert read["record"]["observed"] == {"reads": [{"offset": 2, "lines": 1}],
                                           "total_lines": 7}


def test_a_captured_read_whose_transcript_text_no_longer_agrees_is_refused(tmp_path):
    """The capture answers for one result text, pinned by its fingerprint: another range's
    text, an edited body or an edited footer is not the read it vouches for."""
    source = tmp_path / "source.py"
    source.write_bytes(SOURCE)
    args, text = {"path": "source.py", "offset": 2, "limit": 1}, pi_read(SOURCE, 2, 1)
    captures = capture_read(tmp_path, args, text)
    path = tmp_path / "session.jsonl"
    for other in (pi_read(SOURCE, 6, 1),                       # another range's text
                  pi_read(SOURCE, 2, 1).replace("return 1", "return 9"),  # an edited body
                  pi_read(SOURCE, 2, 1).replace("[5 more", "[4 more")):   # an edited footer
        reads_session(path, tmp_path, [("r", args, other, False)])
        assert session_reads(path, tmp_path, captures) == []


def test_a_capture_whose_stored_range_disagrees_with_its_text_is_refused(tmp_path):
    """The result text and the stored range must still describe the same window: metadata that
    no longer reads as the text's own range proves nothing, whatever its fingerprint says."""
    source = tmp_path / "source.py"
    source.write_bytes(SOURCE)
    args, text = {"path": "source.py", "offset": 2, "limit": 1}, pi_read(SOURCE, 2, 1)
    captures = Path(capture_read(tmp_path, args, text))
    path = tmp_path / "session.jsonl"
    reads_session(path, tmp_path, [("r", args, text, False)])
    document = json.loads((captures / "index.json").read_text())
    for field, value in (("offset", 3), ("lines", 2), ("total_lines", 6)):
        entry = dict(document["captures"][0])
        entry[field] = value
        (captures / "index.json").write_text(json.dumps({"captures": [entry]}))
        assert session_reads(path, tmp_path, captures) == []


def test_an_ambiguous_symbol_never_becomes_a_file_proof(tmp_path):
    """Two declarations of one name prove nothing, and a partial read has no file proof to fall
    back on: the observation is kept with no symbols, and no proof is inferred for it."""
    data = b"def alpha():\n    return 1\n\n\ndef alpha():\n    return 2\n"
    source = tmp_path / "source.py"
    source.write_bytes(data)
    args, text = {"path": "source.py", "offset": 2, "limit": 1}, pi_read(data, 2, 1)
    path = tmp_path / "session.jsonl"
    reads_session(path, tmp_path, [("r", args, text, False)])
    captures = capture_read(tmp_path, args, text)
    (_position, read), = session_reads(path, tmp_path, captures)
    record = read["record"]
    assert record["partial"] is True and record["symbols"] == {}
    assert "proof" not in record


def test_a_historical_capture_proves_nothing_at_the_fold(tmp_path):
    """A capture written by the whole-file layout carries no result fingerprint, so the fold
    cannot check the transcript against it: it is ignored cleanly, without a crash and without
    inferring a proof from the bytes it still holds."""
    source = tmp_path / "source.py"
    source.write_bytes(SOURCE)
    args, text = {"path": "source.py", "offset": 2, "limit": 1}, pi_read(SOURCE, 2, 1)
    captures = Path(capture_read(tmp_path, args, text))
    document = json.loads((captures / "index.json").read_text())
    entry = document["captures"][0]
    digest = hashlib.sha256(SOURCE).hexdigest()
    (captures / (digest + ".bin")).write_bytes(SOURCE)
    (captures / "index.json").write_text(json.dumps({"captures": [
        {"tool_use_id": "r", "path": "source.py", "sha256": digest,
         "offset": 2, "lines": 1}]}))
    path = tmp_path / "session.jsonl"
    reads_session(path, tmp_path, [("r", args, text, False)])
    assert session_reads(path, tmp_path, captures) == []


def test_a_capture_directory_that_cannot_be_read_proves_nothing(tmp_path):
    source = tmp_path / "source.py"
    source.write_bytes(SOURCE)
    args, text = {"path": "source.py", "offset": 2, "limit": 1}, pi_read(SOURCE, 2, 1)
    path = tmp_path / "session.jsonl"
    reads_session(path, tmp_path, [("r", args, text, False)])
    broken = tmp_path / "broken"
    broken.mkdir()
    (broken / "index.json").write_text("not json at all")
    for captures in (broken, tmp_path / "missing"):
        assert session_reads(path, tmp_path, captures) == []


def test_reading_the_same_session_again_yields_the_same_observations(tmp_path):
    source = tmp_path / "source.py"
    source.write_bytes(SOURCE)
    args, text = {"path": "source.py", "offset": 2, "limit": 1}, pi_read(SOURCE, 2, 1)
    path = tmp_path / "session.jsonl"
    reads_session(path, tmp_path, [("r", args, text, False)])
    captures = capture_read(tmp_path, args, text)
    assert session_reads(path, tmp_path, captures) == session_reads(path, tmp_path, captures)


def test_a_complete_read_subsumes_an_earlier_partial_one(tmp_path):
    """The digest consolidates the session's reads: a whole-file read of the same version answers
    for everything the partial read returned, so the session retains one complete unit."""
    from tokeneconomizer.code_memory.digest import session_unit
    source = tmp_path / "source.py"
    source.write_bytes(SOURCE)
    first = {"path": "source.py", "offset": 2, "limit": 1}
    whole = {"path": "source.py", "offset": 1, "limit": 99}
    path = tmp_path / "session.jsonl"
    reads_session(path, tmp_path, [("a", first, pi_read(SOURCE, 2, 1), False),
                                   ("b", whole, pi_read(SOURCE, 1, 99), False)])
    captures = capture_read(tmp_path, first, pi_read(SOURCE, 2, 1), tool_use_id="a")
    capture_read(tmp_path, whole, pi_read(SOURCE, 1, 99), tool_use_id="b")
    (unit,) = session_unit(path, tmp_path, "s0", host="pi", captures=captures)["units"]
    assert unit.get("partial") is None and unit["content"] == SOURCE.decode()
    assert unit["proof"]["sha256"]


def test_a_partial_read_that_covers_the_file_is_a_complete_observation(tmp_path):
    source = tmp_path / "source.py"
    source.write_bytes(SOURCE)
    args, text = {"path": "source.py", "offset": 1, "limit": 99}, pi_read(SOURCE, 1, 99)
    path = tmp_path / "session.jsonl"
    reads_session(path, tmp_path, [("r", args, text, False)])
    captures = capture_read(tmp_path, args, text)
    (_position, read), = session_reads(path, tmp_path, captures)
    assert read["path"] == "source.py"
    record = read["record"]
    assert record.get("partial") is None
    assert record["content"] == SOURCE.decode()


def test_a_pi_partial_read_reaches_the_fold_creates_and_invalidates_code_memory(tmp_path, monkeypatch):
    from tests.test_live_hooks import call, run_session
    from tokeneconomizer.code_memory.capture import load, session_dir
    from tokeneconomizer.code_memory.stage import CodeMemory
    from tokeneconomizer.plugin import sidecall
    from tokeneconomizer.plugin.context import LiveContext
    from tokeneconomizer.plugin.hosts import Pi
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    (repo / ".git" / "HEAD").write_text("ref: refs/heads/main\n")
    (repo / "source.py").write_bytes(SOURCE)
    (repo / "support.txt").write_text("support\n")
    env = {"TOKENECONOMIZER_HOME": str(tmp_path / "home"), "TE_FOLD_SYNC": "1",
           "TE_CODE_MEMORY": "on", "TE_MICROSKILLS": "off", "TE_TOOLPRUNE": "off",
           "TE_LOOPGUARD": "off"}
    candidate = {"id": "k", "claim": "Alpha returns one",
                 "sources": [{"ref": "s1/0.0", "symbol": "alpha"}],
                 "detector": {"scope": "pytest", "confirm": "passed"}}
    monkeypatch.setattr(sidecall, "runner_for",
                        lambda *a, **kw: lambda *a: (json.dumps({"facts": [candidate]}), 0))
    ctx = LiveContext.build(Pi(), str(repo), env)
    args, text = {"path": "source.py", "offset": 2, "limit": 1}, pi_read(SOURCE, 2, 1)
    for i in range(5):
        transcript = tmp_path / f"s{i}.jsonl"
        reads_session(transcript, repo, [("r", args, text, False), ("support", {"path": "support.txt"}, "support\n", False)],
                      bash=("pytest", "1 passed"))
        call(env, {"hook_event_name": "PostToolUse", "session_id": f"s{i}",
                   "transcript_path": str(transcript), "cwd": str(repo),
                   "tool_name": "read", "tool_use_id": "r", "tool_input": args,
                   "tool_response": {"content": text, "isError": False}}, host="pi")
        captures = session_dir(ctx.store, f"s{i}")
        assert load(captures)["r"]["version"] == hashlib.sha256(SOURCE).hexdigest()
        run_session(env, str(repo), f"s{i}", str(transcript), host="pi")
        assert load(captures) == {}, "the fold takes the capture and removes it"
    stage = CodeMemory.load(ctx.repo.key, ctx.mech_dir)
    stage.workspace, stage.host = repo, "pi"
    assert len(stage.facts) == 1
    proof = next(iter(stage.facts.values())).spec["proof"][0]
    assert set(proof) == SIX_FIELDS and proof["symbol"] == "alpha"
    mentions = [(s, p, match_strength("call alpha()", s, k), k)
                for s, p, k in stage.nameable()]
    assert "Alpha returns one" in stage.selection(mentions=mentions)[0]
    start = {"hook_event_name": "PostToolUse", "cwd": str(repo), "tool_name": "read",
             "tool_input": {"path": "source.py"}, "tool_response": {"content": "observed"}}
    assert "Alpha returns one" in json.dumps(call(env, dict(start, session_id="next"), host="pi"))
    # the symbol's unread line, a comment inside it, and the rest of the file
    (repo / "source.py").write_bytes(SOURCE.replace(b"    return 1", b"    return 9"))
    assert "Alpha returns one" not in json.dumps(call(env, dict(start, session_id="edited"), host="pi"))
    (repo / "source.py").write_bytes(SOURCE.replace(b"    return 1", b"    # why\n    return 1"))
    assert "Alpha returns one" in json.dumps(call(env, dict(start, session_id="comment"), host="pi"))
    (repo / "source.py").write_bytes(SOURCE)
    assert "Alpha returns one" in json.dumps(call(env, dict(start, session_id="restored"), host="pi"))


def test_a_read_pi_truncated_is_observable_through_its_capture(tmp_path):
    data = "".join(f"line {i}\n" for i in range(1, 3001)).encode("utf-8")
    source = tmp_path / "big.py"
    source.write_bytes(data)
    args, text = {"path": "big.py", "offset": 1, "limit": 5000}, pi_read(data, 1, 5000)
    assert text.endswith("[Showing lines 1-2000 of 3001. Use offset=2001 to continue.]")
    path = tmp_path / "session.jsonl"
    reads_session(path, tmp_path, [("r", args, text, False)],
                  details={"truncation": {"truncated": True}})
    captures = capture_read(tmp_path, args, text)
    (_position, read), = session_reads(path, tmp_path, captures)
    assert read["path"] == "big.py"
    record = read["record"]
    assert record["partial"] is True
    assert record["observed"] == {"reads": [{"offset": 1, "lines": 2000}], "total_lines": 3001}


def test_a_capture_that_raises_keeps_the_hook_answer_and_the_guard(tmp_path, monkeypatch):
    """A capture failure is a line in `errors.log`, as for any hook, not a lost answer."""
    from tests.test_live_hooks import call, store_for
    from tokeneconomizer.code_memory import capture
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    (repo / ".git" / "HEAD").write_text("ref: refs/heads/main\n")
    (repo / "source.py").write_bytes(SOURCE)
    home = tmp_path / "home"
    env = {"TOKENECONOMIZER_HOME": str(home), "TE_CODE_MEMORY": "on",
           "TE_MICROSKILLS": "off", "TE_LOOPGUARD": "on", "TE_TOOLPRUNE": "off"}
    args, text = {"path": "source.py", "offset": 2, "limit": 1}, pi_read(SOURCE, 2, 1)

    def payload(session_id):
        return {"hook_event_name": "PostToolUse", "session_id": session_id,
                "prompt_id": "p1", "transcript_path": "", "cwd": str(repo),
                "tool_name": "read", "tool_use_id": "r", "tool_input": args,
                "tool_response": {"content": text, "isError": False}}

    expected = call(env, payload("capturing"), host="pi")

    def boom(*args, **kwargs):
        raise RuntimeError("capture bug")

    monkeypatch.setattr(capture, "record", boom)
    assert call(env, payload("broken"), host="pi") == expected
    # the guard still folded and saved the call: only the capture was lost
    state = store_for(env, str(repo), host="pi").read("sessions/broken.json")
    assert state["turn"]["cum_turns"] == 1
    log = (home / "errors.log").read_text(encoding="utf-8")
    assert "Traceback (most recent call last)" in log
    assert "RuntimeError: capture bug" in log


def test_partial_reads_of_two_versions_of_a_file_do_not_merge():
    """The digest's consolidation is the production merge: overlapping partial reads share one
    unit only on the same version of the file; another version never joins them."""
    from tokeneconomizer.code_memory.digest import _merge
    lines = {1: "one", 2: "two", 3: "three"}

    def unit(version, offset):
        return {"path": "source.py", "refs": [f"s0/0.{offset}"], "partial": True,
                "version": version,
                "content": "\n".join(lines[number] for number in range(offset, offset + 2)),
                "symbols": {version: {}},
                "observed": {"reads": [{"offset": offset, "lines": 2}], "total_lines": 7}}

    same = _merge(unit("v1", 1), unit("v1", 2))
    assert sorted(same["symbols"]) == ["v1"] and len(same["refs"]) == 2
    assert _merge(unit("v1", 1), unit("v2", 2)) is None


# ---- the digest on Pi: real messages, the active branch, one session each ----------------
def pi_session(root, turns):
    """A Pi session log on one branch: `turns` is [(stamp, message, reads)], where `message` is
    the entry-level `message` dict to write (None for none) and `reads` are the reads it made,
    `(call_id, args, text, failed)`."""
    entries = [{"type": "session", "version": 3, "id": "s", "cwd": str(root)}]
    parent, n = None, 0
    for stamp, message, reads in turns:
        if message is not None:
            entry = {"type": "message", "id": f"m{n}", "parentId": parent,
                     "message": message}
            if stamp:
                entry["timestamp"] = stamp
            entries.append(entry)
            parent, n = entry["id"], n + 1
        for call_id, args, text, failed in reads:
            entries += [
                {"type": "message", "id": f"a{n}", "parentId": parent,
                 "message": {"role": "assistant", "content": [
                     {"type": "toolCall", "id": call_id, "name": "read",
                      "arguments": args}]}},
                {"type": "message", "id": f"b{n}", "parentId": f"a{n}",
                 "message": {"role": "toolResult", "toolCallId": call_id, "toolName": "read",
                             "isError": failed,
                             "content": [{"type": "text", "text": text}]}}]
            parent, n = f"b{n}", n + 1
    return entries


def pi_digest(stage):
    """Write the session's log and return the digest its proposer is shown."""
    from tests.fixtures import code_memory_digest
    prompts = []
    stage.runner = lambda prompt, model: (prompts.append(prompt) or '{"facts": []}', 0)
    stage._maybe_propose()
    return code_memory_digest(prompts[0])


def test_a_recorded_pi_request_opens_the_first_session(tmp_path):
    fixtures = Path(__file__).parent / "fixtures" / "code_memory"
    transcript = tmp_path / "complete.jsonl"
    transcript.write_text((fixtures / "pi-complete.jsonl").read_text()
                          .replace("__WORKSPACE__", workspace_json(tmp_path)))
    (tmp_path / "source.py").write_text("def observed(): return 1\n")
    stage = CodeMemory("repo")
    stage.workspace, stage.host = tmp_path, "pi"
    stage.update(transcript, iid="s0")
    view = pi_digest(stage)
    # The recording's own `system` message opens nothing; its one real prompt opens a sequence.
    assert [(s["id"], work_sequences(s), s["refs"]) for s in view["sessions"]] == [
        ("s0/0", [(0, "Read source.py and finish.", ["s0/0.0"])], ["s0/0.0"])]
    assert [(e["refs"], e["path"], len(e["version"])) for e in view["excerpts"]] == [
        (["s0/0.0"], "source.py", 12)]
    # What the agent said after that read is shown next to it.
    assert [(c["text"], c["refs"]) for c in view["comments"]] == [("Done.", ["s0/0.0"])]


def test_pi_injected_and_system_messages_open_no_session(tmp_path):
    (tmp_path / "source.txt").write_text("observed\n")
    path = tmp_path / "pi.jsonl"
    path.write_text("\n".join(map(json.dumps, pi_session(tmp_path, [
        ("2026-11-24T10:00:00.000Z", {"role": "system", "content": ""}, []),
        ("2026-11-24T10:00:01.000Z",
         {"role": "custom", "customType": "tokeneconomizer",
          "content": [{"type": "text", "text": "steering after a read"}]}, []),
        ("2026-11-24T10:00:02.000Z",
         {"role": "user", "content": [{"type": "text", "text": "read source.txt"}]},
         [("r", {"path": "source.txt"}, "observed\n", False)]),
    ]))))
    stage = CodeMemory("repo")
    stage.workspace, stage.host = tmp_path, "pi"
    stage.update(path, iid="s0")
    view = pi_digest(stage)
    assert [(s["id"], work_sequences(s), s["refs"]) for s in view["sessions"]] == [
        ("s0/0", [(0, "read source.txt", ["s0/0.0"])], ["s0/0.0"])]


def test_pi_follows_the_active_branch_only(tmp_path):
    """An abandoned exchange stays in the log; its message opens no work sequence."""
    (tmp_path / "first.txt").write_text("first\n")
    (tmp_path / "second.txt").write_text("second\n")
    (tmp_path / "abandoned.txt").write_text("abandoned\n")
    path = tmp_path / "pi.jsonl"
    entries = pi_session(tmp_path, [
        ("2026-11-24T10:00:00.000Z",
         {"role": "user", "content": [{"type": "text", "text": "read first.txt"}]},
         [("r1", {"path": "first.txt"}, "first\n", False)]),
        ("2026-11-24T10:01:00.000Z",
         {"role": "user", "content": [{"type": "text", "text": "read second.txt"}]},
         [("r2", {"path": "second.txt"}, "second\n", False)]),
    ])
    # An abandoned request hangs off the first result: the active branch never reaches it.
    entries.insert(-2, {"type": "message", "id": "gone", "parentId": "b1",
                        "timestamp": "2026-11-24T10:00:30.000Z",
                        "message": {"role": "user", "content": [
                            {"type": "text", "text": "read abandoned.txt"}]}})
    path.write_text("\n".join(map(json.dumps, entries)))
    stage = CodeMemory("repo")
    stage.workspace, stage.host = tmp_path, "pi"
    stage.update(path, iid="s0")
    view = pi_digest(stage)
    assert [(s["id"], work_sequences(s)) for s in view["sessions"]] == [
        ("s0/0", [(0, "read first.txt", ["s0/0.0"]),
                  (1, "read second.txt", ["s0/1.0"])])]
    assert [(e["path"], e["refs"]) for e in view["excerpts"]] == [
        ("first.txt", ["s0/0.0"]), ("second.txt", ["s0/1.0"])]


def test_a_pi_request_naming_an_issue_or_a_skill_is_an_ordinary_request(tmp_path):
    (tmp_path / "source.txt").write_text("observed\n")
    path = tmp_path / "pi.jsonl"
    path.write_text("\n".join(map(json.dumps, pi_session(tmp_path, [
        ("2026-11-24T10:00:00.000Z",
         {"role": "user", "content": [{"type": "text",
                                       "text": "fix #123 with /codetour"}]},
         [("r", {"path": "source.txt"}, "observed\n", False)]),
    ]))))
    stage = CodeMemory("repo")
    stage.workspace, stage.host = tmp_path, "pi"
    stage.update(path, iid="s0")
    view = pi_digest(stage)
    assert [(s["id"], work_sequences(s), s["refs"]) for s in view["sessions"]] == [
        ("s0/0", [(0, "fix #123 with /codetour", ["s0/0.0"])], ["s0/0.0"])]


def test_disjoint_fragments_of_one_version_are_one_entry_with_their_own_lines(tmp_path):
    """Two partial reads of one file, on the same version, are one catalogue entry: their ranges
    do not touch, so each stays a fragment with its own lines, its own declarations and its own
    ref. A symbol one fragment crossed cannot be cited through the other."""
    (tmp_path / "source.py").write_bytes(SOURCE)
    first = {"path": "source.py", "offset": 2, "limit": 1}
    second = {"path": "source.py", "offset": 6, "limit": 1}
    path = tmp_path / "session.jsonl"
    reads_session(path, tmp_path, [("a", first, pi_read(SOURCE, 2, 1), False),
                                   ("b", second, pi_read(SOURCE, 6, 1), False)])
    captures = capture_read(tmp_path, first, pi_read(SOURCE, 2, 1), tool_use_id="a")
    assert capture_read(tmp_path, second, pi_read(SOURCE, 6, 1), tool_use_id="b") == captures
    stage = CodeMemory("repo")
    stage.workspace, stage.host = tmp_path, "pi"
    stage.update(path, iid="s0", captures=captures)
    (entry,) = pi_digest(stage)["excerpts"]
    assert entry["path"] == "source.py" and entry["refs"] == ["s0/0.0", "s0/0.1"]
    assert entry["counts"] == {"reads": 2, "sessions": 1}
    assert [(f["refs"], f["symbols"], f["observed_lines"], f["text"])
            for f in entry["fragments"]] == [
        (["s0/0.0"], ["alpha"], "2-2 of 7", "    return 1"),
        (["s0/0.1"], ["beta"], "6-6 of 7", "    return 2")]
    base = {"id": "k", "claim": "a return", "detector": {"scope": "pytest", "confirm": "passed"}}
    assert stage._admit(dict(base, sources=[{"ref": "s0/0.0", "symbol": "alpha"}])) == (
        True, "admitted")
    assert stage._admit(dict(base, id="k2", claim="b return",
                             sources=[{"ref": "s0/0.0", "symbol": "beta"}])) == (
        False, "symbol-not-observed")
    assert stage._admit(dict(base, id="k3", claim="c return",
                             sources=[{"ref": "s0/0.1", "symbol": "alpha"}])) == (
        False, "symbol-not-observed")
    assert stage._admit(dict(base, id="k4", claim="d return",
                             sources=[{"ref": "s0/0.1", "symbol": "beta"}])) == (
        True, "admitted")


def test_overlapping_partial_reads_of_one_version_merge_their_ranges(tmp_path):
    """Lines 2-3 and lines 3-4 of one version are one fragment: the entry keeps the lines either
    read returned, once, with both refs and both reads' declarations."""
    (tmp_path / "source.py").write_bytes(SOURCE)
    first = {"path": "source.py", "offset": 2, "limit": 2}
    second = {"path": "source.py", "offset": 3, "limit": 2}
    path = tmp_path / "session.jsonl"
    reads_session(path, tmp_path, [("a", first, pi_read(SOURCE, 2, 2), False),
                                   ("b", second, pi_read(SOURCE, 3, 2), False)])
    captures = capture_read(tmp_path, first, pi_read(SOURCE, 2, 2), tool_use_id="a")
    capture_read(tmp_path, second, pi_read(SOURCE, 3, 2), tool_use_id="b")
    stage = CodeMemory("repo")
    stage.workspace, stage.host = tmp_path, "pi"
    stage.update(path, iid="s0", captures=captures)
    (entry,) = pi_digest(stage)["excerpts"]
    assert entry["refs"] == ["s0/0.0", "s0/0.1"]
    assert (entry["observed_lines"], entry["symbols"], entry["text"]) == (
        "2-4 of 7", ["alpha", "beta"], "    return 1\n\ndef beta():")
    # The merged range is what both refs now answer for, and it is what admission records.
    assert stage._admit({"id": "k", "claim": "alpha returns one",
                         "sources": [{"ref": "s0/0.1", "symbol": "alpha"}],
                         "detector": {"scope": "pytest", "confirm": "passed"}}) == (
        True, "admitted")
    assert next(iter(stage.facts.values())).spec["provenance"]["observed"] == {
        "source.py": {"reads": [{"offset": 2, "lines": 3}], "total_lines": 7}}


def test_two_versions_are_two_entries_even_when_the_symbol_is_unchanged(tmp_path):
    """A line shift leaves alpha's tokens -- and so its fingerprint -- identical, but the file's
    bytes are another snapshot: the same fingerprint is not proof of the same version."""
    from tokeneconomizer.code_memory.proof import symbol_proof
    shifted = b"# header\n" + SOURCE
    (tmp_path / "source.py").write_bytes(SOURCE)
    assert (symbol_proof(tmp_path, "source.py", SOURCE, "alpha")["sha256"]
            == symbol_proof(tmp_path, "source.py", shifted, "alpha")["sha256"])
    first = {"path": "source.py", "offset": 2, "limit": 1}
    second = {"path": "source.py", "offset": 3, "limit": 1}
    path = tmp_path / "session.jsonl"
    reads_session(path, tmp_path, [("a", first, pi_read(SOURCE, 2, 1), False),
                                   ("b", second, pi_read(shifted, 3, 1), False)])
    captures = capture_read(tmp_path, first, pi_read(SOURCE, 2, 1), tool_use_id="a")
    (tmp_path / "source.py").write_bytes(shifted)
    capture_read(tmp_path, second, pi_read(shifted, 3, 1), tool_use_id="b")
    stage = CodeMemory("repo")
    stage.workspace, stage.host = tmp_path, "pi"
    stage.update(path, iid="s0", captures=captures)
    entries = pi_digest(stage)["excerpts"]
    assert [(e["refs"], e["symbols"], e["observed_lines"], e["text"])
            for e in entries] == [
        (["s0/0.0"], ["alpha"], "2-2 of 7", "    return 1"),
        (["s0/0.1"], ["alpha"], "3-3 of 8", "    return 1")]
    assert len({e["version"] for e in entries}) == 2


def test_a_repeat_of_a_read_only_adds_its_ref(tmp_path):
    """An identical read is the same code: it adds its own ref to the unit, and the whole-file
    read that follows subsumes both -- one entry, three refs, the file shown once."""
    (tmp_path / "source.py").write_bytes(SOURCE)
    part = {"path": "source.py", "offset": 2, "limit": 1}
    whole = {"path": "source.py", "offset": 1, "limit": 99}
    path = tmp_path / "session.jsonl"
    reads_session(path, tmp_path, [("a", part, pi_read(SOURCE, 2, 1), False),
                                   ("b", part, pi_read(SOURCE, 2, 1), False),
                                   ("c", whole, pi_read(SOURCE, 1, 99), False)])
    captures = capture_read(tmp_path, part, pi_read(SOURCE, 2, 1), tool_use_id="a")
    capture_read(tmp_path, part, pi_read(SOURCE, 2, 1), tool_use_id="b")
    capture_read(tmp_path, whole, pi_read(SOURCE, 1, 99), tool_use_id="c")
    stage = CodeMemory("repo")
    stage.workspace, stage.host = tmp_path, "pi"
    stage.update(path, iid="s0", captures=captures)
    (entry,) = pi_digest(stage)["excerpts"]
    assert entry["refs"] == ["s0/0.0", "s0/0.1", "s0/0.2"]
    assert entry["text"] == SOURCE.decode().rstrip("\n") and "observed_lines" not in entry


def test_a_complete_read_of_one_version_subsumes_a_partial_read_of_it(tmp_path):
    """A whole-file read answers for everything a partial read of the same version returned: one
    catalogue entry, both refs, the file shown once -- and the partial ref still answers for the
    declaration its own lines crossed."""
    (tmp_path / "source.py").write_bytes(SOURCE)
    part = {"path": "source.py", "offset": 2, "limit": 1}
    stage = CodeMemory("repo")
    stage.workspace, stage.host = tmp_path, "pi"
    first = tmp_path / "s0.jsonl"
    reads_session(first, tmp_path, [("a", part, pi_read(SOURCE, 2, 1), False)])
    captures = capture_read(tmp_path, part, pi_read(SOURCE, 2, 1), tool_use_id="a")
    stage.update(first, iid="s0", captures=captures)
    second = tmp_path / "s1.jsonl"
    reads_session(second, tmp_path, [("b", {"path": "source.py"}, SOURCE.decode(), False)],
                  stamp="2026-11-24T10:05:00.000Z")
    stage.update(second, iid="s1")
    (entry,) = pi_digest(stage)["excerpts"]
    assert entry["refs"] == ["s0/0.0", "s1/0.0"]
    assert entry["counts"] == {"reads": 2, "sessions": 2}
    assert entry["text"] == SOURCE.decode().rstrip("\n") and "observed_lines" not in entry
    assert stage._admit({"id": "k", "claim": "alpha returns one",
                         "sources": [{"ref": "s0/0.0", "symbol": "alpha"}],
                         "detector": {"scope": "pytest", "confirm": "passed"}}) == (
        True, "admitted")


# ---- the agent's own comments, attached to the reads they followed -------------------------
def pi_comment(text):
    """An assistant message that only writes, as Pi logs it: no tool call, so what it says
    belongs to the reads of the series before it."""
    return {"role": "assistant", "content": [{"type": "text", "text": text}]}


def comments(stage):
    """The comments the digest shows the proposer: text, the refs each is about, occurrences."""
    return [(c["text"], c["refs"], c["occurrences"]) for c in pi_digest(stage)["comments"]]


def test_a_pi_comment_after_a_read_attaches_to_that_reads_ref(tmp_path):
    (tmp_path / "source.py").write_bytes(SOURCE)
    path = tmp_path / "session.jsonl"
    path.write_text("\n".join(map(json.dumps, pi_session(tmp_path, [
        ("2026-11-24T10:00:00.000Z",
         {"role": "user", "content": [{"type": "text", "text": "read source.py"}]}, []),
        ("2026-11-24T10:00:01.000Z", None,
         [("r", {"path": "source.py"}, SOURCE.decode(), False)]),
        ("2026-11-24T10:00:02.000Z", pi_comment("alpha returns one"), []),
    ]))))
    stage = CodeMemory("repo")
    stage.workspace, stage.host = tmp_path, "pi"
    stage.update(path, iid="s0")
    assert comments(stage) == [("alpha returns one", ["s0/0.0"], 1)]


def test_a_pi_comment_written_with_the_next_tool_call_joins_the_series_before_it(tmp_path):
    """Pi writes a reply's text in the same message as its next call, so that text cannot wait for
    a reply that only writes: it joins the reads whose results are already there, and the reply's
    own calls then close the series -- a comment after that call's results attaches to nothing."""
    (tmp_path / "source.py").write_bytes(SOURCE)
    path = tmp_path / "session.jsonl"
    path.write_text("\n".join(map(json.dumps, pi_session(tmp_path, [
        ("2026-11-24T10:00:00.000Z",
         {"role": "user", "content": [{"type": "text", "text": "read source.py"}]}, []),
        ("2026-11-24T10:00:01.000Z", None,
         [("r", {"path": "source.py"}, SOURCE.decode(), False)]),
        ("2026-11-24T10:00:02.000Z", pi_comment("alpha returns one"), []),
        ("2026-11-24T10:00:03.000Z",
         {"role": "assistant", "content": [
             {"type": "text", "text": "now I will run the tests"},
             {"type": "toolCall", "id": "t", "name": "bash",
              "arguments": {"command": "pytest"}}]}, []),
        ("2026-11-24T10:00:04.000Z",
         {"role": "toolResult", "toolCallId": "t", "toolName": "bash", "isError": False,
          "content": [{"type": "text", "text": "passed"}]}, []),
        ("2026-11-24T10:00:05.000Z", pi_comment("the tests pass"), []),
    ]))))
    stage = CodeMemory("repo")
    stage.workspace, stage.host = tmp_path, "pi"
    stage.update(path, iid="s0")
    assert comments(stage) == [("alpha returns one", ["s0/0.0"], 1),
                               ("now I will run the tests", ["s0/0.0"], 1)]


def test_a_pi_comment_after_a_series_with_no_read_attaches_to_nothing(tmp_path):
    (tmp_path / "source.py").write_bytes(SOURCE)
    path = tmp_path / "session.jsonl"
    path.write_text("\n".join(map(json.dumps, pi_session(tmp_path, [
        ("2026-11-24T10:00:00.000Z",
         {"role": "user", "content": [{"type": "text", "text": "run the tests"}]}, []),
        ("2026-11-24T10:00:01.000Z",
         {"role": "assistant", "content": [
             {"type": "toolCall", "id": "t", "name": "bash",
              "arguments": {"command": "pytest"}}]}, []),
        ("2026-11-24T10:00:02.000Z",
         {"role": "toolResult", "toolCallId": "t", "toolName": "bash", "isError": False,
          "content": [{"type": "text", "text": "passed"}]}, []),
        ("2026-11-24T10:00:03.000Z", pi_comment("the tests pass"), []),
        ("2026-11-24T10:00:04.000Z", None,
         [("r", {"path": "source.py"}, SOURCE.decode(), False)]),
    ]))))
    stage = CodeMemory("repo")
    stage.workspace, stage.host = tmp_path, "pi"
    stage.update(path, iid="s0")
    assert comments(stage) == []
    assert [e["refs"] for e in pi_digest(stage)["excerpts"]] == [["s0/0.0"]]


def test_a_pi_user_message_ends_the_comment_window(tmp_path):
    (tmp_path / "source.py").write_bytes(SOURCE)
    path = tmp_path / "session.jsonl"
    path.write_text("\n".join(map(json.dumps, pi_session(tmp_path, [
        ("2026-11-24T10:00:00.000Z",
         {"role": "user", "content": [{"type": "text", "text": "read source.py"}]}, []),
        ("2026-11-24T10:00:01.000Z", None,
         [("r", {"path": "source.py"}, SOURCE.decode(), False)]),
        ("2026-11-24T10:00:02.000Z",
         {"role": "user", "content": [{"type": "text", "text": "and now explain it"}]}, []),
        ("2026-11-24T10:00:03.000Z", pi_comment("alpha returns one"), []),
    ]))))
    stage = CodeMemory("repo")
    stage.workspace, stage.host = tmp_path, "pi"
    stage.update(path, iid="s0")
    assert comments(stage) == []
    # The second message opens its own sequence, which retained nothing and so names no ref.
    assert [(s["id"], work_sequences(s), s["refs"]) for s in pi_digest(stage)["sessions"]] == [
        ("s0/0", [(0, "read source.py", ["s0/0.0"]), (1, "and now explain it", [])],
         ["s0/0.0"])]


def test_a_comment_survives_the_whole_file_read_that_subsumes_its_read(tmp_path):
    """A complete read of the same version absorbs the partial read a comment followed: one unit
    keeps both refs and the comment, and the text is charged once."""
    (tmp_path / "source.py").write_bytes(SOURCE)
    part = {"path": "source.py", "offset": 2, "limit": 1}
    whole = {"path": "source.py", "offset": 1, "limit": 99}
    path = tmp_path / "session.jsonl"
    path.write_text("\n".join(map(json.dumps, pi_session(tmp_path, [
        ("2026-11-24T10:00:00.000Z",
         {"role": "user", "content": [{"type": "text", "text": "read source.py"}]}, []),
        ("2026-11-24T10:00:01.000Z", None,
         [("a", part, pi_read(SOURCE, 2, 1), False)]),
        ("2026-11-24T10:00:02.000Z", pi_comment("alpha returns one"), []),
        ("2026-11-24T10:00:03.000Z", None,
         [("b", whole, pi_read(SOURCE, 1, 99), False)]),
    ]))))
    captures = capture_read(tmp_path, part, pi_read(SOURCE, 2, 1), tool_use_id="a")
    capture_read(tmp_path, whole, pi_read(SOURCE, 1, 99), tool_use_id="b")
    stage = CodeMemory("repo")
    stage.workspace, stage.host = tmp_path, "pi"
    stage.update(path, iid="s0", captures=captures)
    (entry,) = pi_digest(stage)["excerpts"]
    assert entry["refs"] == ["s0/0.0", "s0/0.1"]
    assert entry["text"] == SOURCE.decode().rstrip("\n") and "observed_lines" not in entry
    assert comments(stage) == [("alpha returns one", ["s0/0.0"], 1)]


def test_a_comment_on_one_call_series_survives_the_merge_of_its_reads(tmp_path):
    """Two overlapping partial reads of one version are one unit: the comment the agent wrote
    after that call series names both refs, is shown once, and costs its text once."""
    from tokeneconomizer.code_memory.digest import unit_chars
    (tmp_path / "source.py").write_bytes(SOURCE)
    first = {"path": "source.py", "offset": 2, "limit": 2}
    second = {"path": "source.py", "offset": 3, "limit": 2}
    entries = [
        {"type": "session", "version": 3, "id": "s", "cwd": str(tmp_path)},
        {"type": "message", "id": "p", "parentId": None,
         "timestamp": "2026-11-24T10:00:00.000Z",
         "message": {"role": "user", "content": [{"type": "text", "text": "read it"}]}},
        {"type": "message", "id": "a", "parentId": "p", "message": {"role": "assistant",
         "content": [{"type": "toolCall", "id": "a1", "name": "read", "arguments": first},
                     {"type": "toolCall", "id": "a2", "name": "read", "arguments": second}]}},
        {"type": "message", "id": "b1", "parentId": "a", "message": {
            "role": "toolResult", "toolCallId": "a1", "toolName": "read", "isError": False,
            "content": [{"type": "text", "text": pi_read(SOURCE, 2, 2)}]}},
        {"type": "message", "id": "b2", "parentId": "b1", "message": {
            "role": "toolResult", "toolCallId": "a2", "toolName": "read", "isError": False,
            "content": [{"type": "text", "text": pi_read(SOURCE, 3, 2)}]}},
        {"type": "message", "id": "c", "parentId": "b2",
         "timestamp": "2026-11-24T10:00:03.000Z",
         "message": pi_comment("lines two to four are one declaration")},
    ]
    path = tmp_path / "session.jsonl"
    path.write_text("\n".join(map(json.dumps, entries)))
    captures = capture_read(tmp_path, first, pi_read(SOURCE, 2, 2), tool_use_id="a1")
    assert capture_read(tmp_path, second, pi_read(SOURCE, 3, 2), tool_use_id="a2") == captures
    stage = CodeMemory("repo")
    stage.workspace, stage.host = tmp_path, "pi"
    stage.update(path, iid="s0", captures=captures)
    (entry,) = pi_digest(stage)["excerpts"]
    assert entry["refs"] == ["s0/0.0", "s0/0.1"] and entry["observed_lines"] == "2-4 of 7"
    assert comments(stage) == [("lines two to four are one declaration",
                                ["s0/0.0", "s0/0.1"], 1)]
    # The comment costs its text once, in the unit the two reads merged into.
    (unit,) = stage.digest.sessions[0]["units"]
    assert unit["comments"] == [{"text": "lines two to four are one declaration",
                                 "refs": ["s0/0.0", "s0/0.1"], "position": 5}]
    assert unit_chars(unit) == (len("source.py") + len("s0/0.0") + len("s0/0.1")
                                + len(entry["text"])
                                + len("lines two to four are one declaration"))


def test_a_comment_about_a_read_that_proves_nothing_is_not_shown(tmp_path):
    """A partial read of a file with no declaration is retained but not citable, so the comment
    about it names no ref the digest shows: it is left out rather than pointing at nothing."""
    (tmp_path / "notes.txt").write_bytes(b"first\nsecond\n")
    part = {"path": "notes.txt", "offset": 2, "limit": 1}
    path = tmp_path / "session.jsonl"
    path.write_text("\n".join(map(json.dumps, pi_session(tmp_path, [
        ("2026-11-24T10:00:00.000Z",
         {"role": "user", "content": [{"type": "text", "text": "read notes.txt"}]}, []),
        ("2026-11-24T10:00:01.000Z", None, [("r", part, pi_read(b"first\nsecond\n", 2, 1),
                                              False)]),
        ("2026-11-24T10:00:02.000Z", pi_comment("line two says second"), []),
    ]))))
    captures = capture_read(tmp_path, part, pi_read(b"first\nsecond\n", 2, 1))
    stage = CodeMemory("repo")
    stage.workspace, stage.host = tmp_path, "pi"
    stage.update(path, iid="s0", captures=captures)
    view = pi_digest(stage)
    assert len(stage.digest.sessions[0]["units"]) == 1     # retained
    assert view["excerpts"] == [] and view["comments"] == []


def test_a_malformed_transcript_entry_costs_the_digest_nothing(tmp_path):
    """Building the digest fails open: a recording the readers cannot walk leaves the digest
    exactly as it was, and the session is still folded for the mechanisms the fold exists for."""
    (tmp_path / "source.py").write_bytes(SOURCE)
    good = tmp_path / "good.jsonl"
    good.write_text("\n".join(map(json.dumps, pi_session(tmp_path, [
        ("2026-11-24T10:00:00.000Z",
         {"role": "user", "content": [{"type": "text", "text": "read source.py"}]}, []),
        ("2026-11-24T10:00:01.000Z", None,
         [("r", {"path": "source.py"}, SOURCE.decode(), False)]),
    ]))))
    stage = CodeMemory("repo")
    stage.workspace, stage.host = tmp_path, "pi"
    stage.update(good, iid="s0")
    before = stage.digest.state()
    # An entry whose `id` is not a string: the readers index entries by it, and cannot.
    malformed = tmp_path / "malformed.jsonl"
    malformed.write_text("\n".join(map(json.dumps, [
        {"type": "session", "version": 3, "id": "broken", "cwd": str(tmp_path)},
        {"type": "message", "id": {"not": "an id"}, "parentId": None,
         "message": {"role": "user",
                     "content": [{"type": "text", "text": "read source.py"}]}}])))
    stage.update(malformed, iid="s1")
    assert stage.digest.state() == before
    assert stage.now == 2                                  # the fold completed
