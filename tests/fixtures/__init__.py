"""Tiny synthetic fixtures for the offline test suite (no Docker, no datasets)."""
import json
import os
from pathlib import Path


def write_claude_transcript(path, calls):
    """Write a minimal Claude-schema transcript.jsonl.
    `calls` is a list of (tool_name, input_dict, result_text[, cwd]); a cwd is recorded on the
    call's entry, as Claude Code records the directory its shell is in."""
    lines = []
    for i, (name, inp, res, *cwd) in enumerate(calls):
        tid = f"t{i}"
        lines.append(dict({"message": {"content": [
            {"type": "tool_use", "id": tid, "name": name, "input": inp}]}},
            **({"cwd": cwd[0]} if cwd else {})))
        lines.append({"message": {"content": [
            {"type": "tool_result", "tool_use_id": tid, "content": res}]}})
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(json.dumps(x) for x in lines))
    return path


def workspace_json(root):
    r"""A workspace path as it must appear INSIDE a JSON string: `str(root)` pasted into a
    transcript would carry Windows backslashes (`\U`, `\t`, ...), which JSON reads as escapes."""
    return json.dumps(str(root))[1:-1]


def code_memory_digest(prompt):
    """The digest a Code Memory proposal prompt shows, parsed back out of its labelled JSON blocks:
    the sessions the proposer may draw on, the catalogue of retained observations it cites
    by ref, the agent's own comments about those refs, and the counts of reads and sessions it
    must treat as signals only
    (`tokeneconomizer.code_memory.stage.DIGEST_HEADER`/`EXCERPTS_HEADER`/`COMMENTS_HEADER`/
    `SIGNALS_HEADER`)."""
    from tokeneconomizer.code_memory.stage import (COMMENTS_HEADER, DIGEST_HEADER, EXCERPTS_HEADER,
                                                 SIGNALS_HEADER)
    decoder = json.JSONDecoder()
    view = {}
    for key, header in (("sessions", DIGEST_HEADER), ("excerpts", EXCERPTS_HEADER),
                        ("comments", COMMENTS_HEADER), ("signals", SIGNALS_HEADER)):
        view[key], _end = decoder.raw_decode(prompt[prompt.index(header) + len(header):])
    return view


def work_sequences(session):
    """One session's work sequences as the digest shows them: `(index, message, refs)` each."""
    return [(sequence["index"], sequence["message"], sequence["refs"])
            for sequence in session["sequences"]]


def write_codex_transcript(path, items):
    """Write a minimal Codex-schema transcript.jsonl.
    `items` is a list of dicts merged into an `item.completed` event's `item`."""
    lines = []
    for i, item in enumerate(items):
        it = {"id": f"i{i}", "status": "completed"}
        it.update(item)
        lines.append({"type": "item.completed", "item": it})
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(json.dumps(x) for x in lines))
    return path


def run_dir_with(tmp_path, transcript_lines_writer):
    """Make a run dir containing a transcript.jsonl written by the given writer."""
    d = os.path.join(str(tmp_path), "run")
    os.makedirs(d, exist_ok=True)
    transcript_lines_writer(os.path.join(d, "transcript.jsonl"))
    return d


def write_claude_transcript_with_catalog(path, tools, calls):
    """Claude transcript that also carries the `system/init` line naming the LOADED tools.

    The tool catalog is only recoverable from that init line (trace.parse_catalog ->
    reflect.parse_tool_catalog_claude), so a fixture without it cannot exercise the
    evidence-untooling path at all: the stage would see an empty catalog forever and
    correctly drop nothing.
    """
    import json as _json
    lines = [{"type": "system", "subtype": "init", "tools": list(tools)}]
    for i, (name, inp, res) in enumerate(calls):
        tid = f"t{i}"
        lines.append({"type": "assistant", "message": {"content": [
            {"type": "tool_use", "id": tid, "name": name, "input": inp}]}})
        lines.append({"type": "user", "message": {"content": [
            {"type": "tool_result", "tool_use_id": tid, "content": res}]}})
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(_json.dumps(x) for x in lines))
    return path


def opencode_session_export(sid="ses_f"):
    """`opencode session export` on 2.2.5, as #118 shows it: flat messages -- the prompt, an
    answer with a bash call that fails and one that passes, and the turn's end."""
    tokens = {"input": 18348, "output": 68, "reasoning": 2, "cache": {"read": 896, "write": 0}}
    msgs = [{"id": "msg_u", "time": {}, "type": "user", "text": "Run the tests", "files": []},
            {"id": "msg_a", "time": {}, "type": "assistant", "agent": "build",
             "model": {"id": "gpt-5.6-sol", "providerID": "openai"}, "content": [
                 {"type": "text", "text": "I'll run them."},
                 {"type": "tool", "id": "c1", "name": "bash", "executed": True,
                  "state": {"status": "error", "input": {"command": "pytest -q"},
                            "error": {"message": "bash: pytest: command not found"}}},
                 {"type": "tool", "id": "c2", "name": "bash", "executed": True,
                  "state": {"status": "completed", "input": {"command": "python -m pytest -q"},
                            "content": [{"type": "text", "text": "1 passed in 0.1s"}]}}],
             "cost": 0.0056, "tokens": tokens},
            {"id": "msg_i", "time": {}, "type": "idle", "outcome": "completed"}]
    return json.dumps({"info": {"id": sid, "projectID": "p", "cost": 0.0056},
                       "messages": msgs})


VIBE_SESSION_END = "2026-12-05T11:00:00+00:00"    # a unified session's meta.json end_time
VIBE_SESSION_CREATED = "2026-12-05T12:00:00Z"     # the manifest's created_at, after the end


def unified_session(path, capture, effects=None, sid="", cwd=None, end=VIBE_SESSION_END,
                    manifest=None, checkpoint=None):
    """A minimal finished Vibe unified session directory: the checkpoint chunk (`capture`,
    JSON text or a Python value) that holds the messages, an optional projection chunk
    (`effects`, the settled tool effects), the empty recovery journal the manifest names,
    and meta.json holding the session id, its end time and, when given, the directory the
    session ran in (`cwd`). `manifest` updates the written manifest; `checkpoint` is written
    to generations/0001/checkpoint.json (a compaction). Returns the session path."""
    path = Path(path)

    def text(value):
        return value if isinstance(value, str) else json.dumps(value)

    (path / "chunks").mkdir(parents=True)
    (path / "journal").mkdir()
    (path / "generations" / "0001").mkdir(parents=True)
    (path / "CURRENT").write_text(json.dumps({"generation": "0001"}))
    doc = {"checkpoint": {"chunks": ["capture"]}, "execution_state": "quiescent",
           "created_at": VIBE_SESSION_CREATED,
           "recovery_journal_segment": {"path": "journal/0000000000000001.jsonl",
                                        "first_sequence": 1}}
    if effects is not None:
        doc["projection_state"] = {"chunks": ["projection"]}
        (path / "chunks" / "projection.json").write_text(text(effects))
    doc.update(manifest or {})
    (path / "generations" / "0001" / "manifest.json").write_text(json.dumps(doc))
    (path / "chunks" / "capture.json").write_text(text(capture))
    (path / "journal" / "0000000000000001.jsonl").write_text("")
    meta = {"session_id": sid, "end_time": end}
    if cwd:
        meta["origin_directory"] = cwd
    (path / "meta.json").write_text(json.dumps(meta))
    if checkpoint is not None:
        (path / "generations" / "0001" / "checkpoint.json").write_text(text(checkpoint))
    return path
