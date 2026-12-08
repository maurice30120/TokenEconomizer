"""The bytes a Pi `read` returned, matched against the file they came from.

Each case reproduces a result the real Pi 1.6.0 `read` tool produced for the call named in
its docstring: the body is the file's own bytes, and the footer is added only while content
remains past it.
"""
import contextlib
import os
import subprocess
import sys
import time
from types import SimpleNamespace

import pytest

from tokeneconomizer.knowledge.capture import discard, load, match_read, record, session_dir
from tokeneconomizer.plugin.store import Store

FIVE = b"line one\nline two\nline three\nline four\nline five\n"


def lines_file(count):
    """`count` real lines, each newline-terminated: Pi counts `count + 1` of them."""
    return "".join(f"line {i}\n" for i in range(1, count + 1)).encode("utf-8")


def test_offset_alone_reads_to_the_end_without_a_footer():
    assert match_read("line two\nline three\nline four\nline five\n", FIVE, 2) == {
        "offset": 2, "lines": 5, "total_lines": 6, "complete": False}


def test_limit_alone_reports_the_lines_it_did_not_read():
    assert match_read("line one\nline two\n\n[4 more lines in file. Use offset=3 to continue.]",
                      FIVE, None, 2) == {
        "offset": 1, "lines": 2, "total_lines": 6, "complete": False}


def test_offset_and_limit_together():
    assert match_read(
        "line two\nline three\n\n[3 more lines in file. Use offset=4 to continue.]",
        FIVE, 2, 2) == {"offset": 2, "lines": 2, "total_lines": 6, "complete": False}


def test_the_trailing_empty_line_counts_as_one_more_line_than_the_reader_sees():
    assert match_read(
        "line one\nline two\nline three\nline four\nline five\n"
        "\n[1 more lines in file. Use offset=6 to continue.]", FIVE, 1, 5) == {
        "offset": 1, "lines": 5, "total_lines": 6, "complete": False}


def test_a_limit_past_the_end_adds_no_footer():
    assert match_read("line two\nline three\nline four\nline five\n", FIVE, 2, 99) == {
        "offset": 2, "lines": 5, "total_lines": 6, "complete": False}


def test_a_read_that_covers_the_whole_file_is_complete_whatever_its_arguments():
    assert match_read("no trailing", b"no trailing", 1, 1) == {
        "offset": 1, "lines": 1, "total_lines": 1, "complete": True}
    assert match_read(FIVE.decode(), FIVE, 1, 99)["complete"] is True


def test_the_default_read_of_a_long_file_is_truncated_at_two_thousand_lines():
    data = lines_file(3000)
    body = "\n".join(data.decode().split("\n")[:2000])
    found = match_read(body + "\n\n[Showing lines 1-2000 of 3001. Use offset=2001 to continue.]",
                       data)
    assert found == {"offset": 1, "lines": 2000, "total_lines": 3001, "complete": False}


def test_the_line_window_footer_carries_the_byte_limit():
    data = lines_file(3000)
    body = "\n".join(data.decode().split("\n")[:2000])
    found = match_read(
        body + "\n\n[Showing lines 1-2000 of 3001 (50.0KB limit). Use offset=2001 to continue.]",
        data)
    assert found == {"offset": 1, "lines": 2000, "total_lines": 3001, "complete": False}


def test_a_late_offset_keeps_its_numbering():
    data = lines_file(3000)
    body = "\n".join(data.decode().split("\n")[1989:2009])
    assert match_read(body + "\n\n[992 more lines in file. Use offset=2010 to continue.]",
                      data, 1990, 20) == {
        "offset": 1990, "lines": 20, "total_lines": 3001, "complete": False}


def test_a_partial_read_of_a_large_file_is_matched_in_one_pass():
    """Rebuilding every candidate prefix took ~20 s on this file, in a hook: the walk must
    stop as soon as the body's end is passed, and still find the exact same window."""
    data = lines_file(60000)
    lines = data.decode().split("\n")
    body = "\n".join(lines[:2000])
    assert match_read(body + "\n\n[Showing lines 1-2000 of 60001. Use offset=2001 to continue.]",
                      data) == {"offset": 1, "lines": 2000, "total_lines": 60001,
                                "complete": False}
    # one line off the file's own body: no window, and no walk to the end of the file either
    assert match_read("\n".join(lines[:1999] + ["line 2000, edited"]), data) is None


@pytest.mark.parametrize("text, offset, limit", [
    # the first line is too large: the result carries no content at all
    ("[Line 3 is 60.0KB, exceeds 50.0KB limit. Use bash: sed -n '3p']", None, None),
    # a lossy decode of the file it claims to come from
    ("line two\ufffd\nline three\n", 2, None),
    # a footer whose counts do not hold
    ("line one\nline two\n\n[9 more lines in file. Use offset=3 to continue.]", None, None),
    # a body that is not in the file
    ("line two\nline NINE\n", 2, None),
    # out of bounds
    ("line five\n", 9, None),
    ("line one\n", 0, None),
    # a limit stopped before the end but no footer says so
    ("line one\nline two", 1, 2),
    ("line one\nline two", None, None),
])
def test_an_unmatching_result_is_never_captured(text, offset, limit):
    assert match_read(text, FIVE, offset, limit) is None


def test_a_file_that_ends_in_a_footer_is_ambiguous_and_refused():
    data = b"observed\n\n[2 more lines in file. Use offset=2 to continue.]"
    assert match_read(data.decode(), data) is None


def test_a_read_wider_than_its_limit_is_refused():
    data = lines_file(3000)
    body = "\n".join(data.decode().split("\n")[:1500])
    text = body + "\n\n[Showing lines 1-1500 of 3001. Use offset=1501 to continue.]"
    assert match_read(text, data, 1, 1000) is None
    assert match_read(text, data, 1, 1500) is not None


def test_an_empty_file_is_a_complete_read_of_one_empty_line():
    assert match_read("", b"") == {"offset": 1, "lines": 1, "total_lines": 1, "complete": True}


# ---- capture store -----------------------------------------------------------------------
"""The metadata a `record` keeps: the fingerprints and proofs of what one read returned.

The whole file is never copied -- only what the fold needs to check the transcript and use
the proofs computed at read time, so a capture is a few hundred bytes, not the file.
"""
import hashlib
import json
from pathlib import Path

from tokeneconomizer.knowledge.capture import (MAX_CAPTURE_BYTES, discard, load, match_read,
                                               record, session_dir)
from tokeneconomizer.knowledge.proof import symbol_proof
from tokeneconomizer.plugin.store import Store
def partial_read_payload(root, path="source.py", limit=1, tool_use_id="call_1",
                         is_error=False, tool="read"):
    data = (root / path).read_bytes()
    body = "\n".join(data.decode("utf-8").split("\n")[:limit])
    rest = len(data.decode("utf-8").split("\n")) - limit
    text = body + f"\n\n[{rest} more lines in file. Use offset={limit + 1} to continue.]"
    return {"hook_event_name": "PostToolUse", "session_id": "s1", "tool_name": tool,
            "tool_use_id": tool_use_id,
            "tool_input": {"path": path, "limit": limit},
            "tool_response": {"content": text, "isError": is_error}}


def workspace(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    (root / "source.py").write_text("def target():\n    return 1\n")
    return root


def test_record_keeps_the_metadata_and_proofs_of_the_read(tmp_path):
    root, store = workspace(tmp_path), Store(str(tmp_path / "state"))
    ctx = SimpleNamespace(repo=SimpleNamespace(root=str(root)))
    payload = partial_read_payload(root)
    record(store, "s1", ctx, payload)
    data = (root / "source.py").read_bytes()
    captured = load(session_dir(store, "s1"))
    assert captured == {"call_1": {
        "tool_use_id": "call_1", "path": "source.py",
        "version": hashlib.sha256(data).hexdigest(),
        "offset": 1, "lines": 1, "total_lines": 3,
        "result": hashlib.sha256(payload["tool_response"]["content"]
                                  .encode("utf-8")).hexdigest(),
        "symbols": {"target": symbol_proof(root, "source.py", data, "target")}}}
    # the file's bytes are not kept: no copy, only the metadata the fold needs
    directory = Path(session_dir(store, "s1"))
    assert [p.name for p in directory.iterdir()] == ["index.json"]


def test_record_keeps_one_entry_per_read_and_no_file_copy(tmp_path):
    root, store = workspace(tmp_path), Store(str(tmp_path / "state"))
    ctx = SimpleNamespace(repo=SimpleNamespace(root=str(root)))
    record(store, "s1", ctx, partial_read_payload(root, tool_use_id="a"))
    record(store, "s1", ctx, partial_read_payload(root, tool_use_id="b"))
    captured = load(session_dir(store, "s1"))
    assert sorted(captured) == ["a", "b"]
    assert captured["a"]["version"] == captured["b"]["version"]
    assert [p.name for p in (tmp_path / "state").glob("knowledge_captures/*/*")] \
        == ["index.json"]


def test_a_file_past_the_capture_bound_is_not_captured(tmp_path):
    root, store = workspace(tmp_path), Store(str(tmp_path / "state"))
    ctx = SimpleNamespace(repo=SimpleNamespace(root=str(root)))
    (root / "huge.py").write_bytes(b"x\n" * (MAX_CAPTURE_BYTES // 2 + 1))
    record(store, "s1", ctx, partial_read_payload(root, path="huge.py"))
    assert load(session_dir(store, "s1")) == {}


def test_record_refuses_what_it_cannot_vouch_for(tmp_path):
    root, store = workspace(tmp_path), Store(str(tmp_path / "state"))
    ctx = SimpleNamespace(repo=SimpleNamespace(root=str(root)))
    (root / "other.py").write_text("x\n")
    payload = partial_read_payload(root)
    outside = dict(payload, tool_input={"path": "../outside.py", "limit": 1})
    changed = dict(payload, tool_response={"content": "def other():\n", "isError": False})
    unknown = dict(payload, tool_response={"content": "nope", "isError": True})
    shell = dict(payload, tool_name="bash", tool_input={"command": "head -1 source.py"})
    (tmp_path / "outside.py").write_text("def outside():\n    pass\n")
    for bad in (outside, changed, unknown, shell,
                dict(payload, tool_input={"path": "source.py"})):
        record(store, "s1", ctx, bad)
    assert load(session_dir(store, "s1")) == {}


def test_a_capture_failure_reaches_the_hook_instead_of_being_swallowed(tmp_path):
    root, store = workspace(tmp_path), Store(str(tmp_path / "state"))
    ctx = SimpleNamespace(repo=SimpleNamespace(root=str(root)))
    payload = partial_read_payload(root)
    # a file the capture cannot vouch for is no failure: nothing is kept, nothing is raised
    (root / "source.py").write_bytes(b"\xff\xfe\x00def")
    record(store, "s1", ctx, payload)
    assert load(session_dir(store, "s1")) == {}
    # anything going wrong raises: `LiveController.handle` is the boundary that logs it
    (root / "source.py").write_text("def target():\n    return 1\n")
    ctx.repo = None
    with pytest.raises(AttributeError):
        record(store, "s1", ctx, payload)
    assert load(session_dir(store, "s1")) == {}


def test_capture_is_bounded_per_session_and_purged(tmp_path):
    root, store = workspace(tmp_path), Store(str(tmp_path / "state"))
    ctx = SimpleNamespace(repo=SimpleNamespace(root=str(root)))
    for i in range(13):
        (root / f"m{i}.py").write_text("".join(f"line {n}\n" for n in range(1, i + 3)))
        record(store, "s1", ctx, partial_read_payload(root, path=f"m{i}.py", tool_use_id=f"r{i}"))
    assert len(load(session_dir(store, "s1"))) == 12
    stale = tmp_path / "state" / "knowledge_captures" / "old"
    stale.mkdir(parents=True)
    (stale / "index.json").write_text("{}")
    old = time.time() - 8 * 24 * 3600
    os.utime(stale, (old, old))
    record(store, "s2", ctx, partial_read_payload(root, tool_use_id="fresh"))
    assert sorted(p.name for p in (tmp_path / "state" / "knowledge_captures").iterdir()) \
        == sorted(os.path.basename(session_dir(store, name)) for name in ("s1", "s2"))


def test_two_session_ids_that_sanitize_alike_keep_separate_captures(tmp_path):
    """`a/b` and `a__b` both sanitize to `a__b`: distinct ids must not share captures."""
    root, store = workspace(tmp_path), Store(str(tmp_path / "state"))
    ctx = SimpleNamespace(repo=SimpleNamespace(root=str(root)))
    first, second = session_dir(store, "a/b"), session_dir(store, "a__b")
    assert os.path.basename(first).startswith("a__b-")
    assert first != second
    record(store, "a/b", ctx, partial_read_payload(root, tool_use_id="slash"))
    assert load(first)["slash"]["path"] == "source.py"
    assert load(second) == {}


def test_discard_removes_the_session_directory(tmp_path):
    root, store = workspace(tmp_path), Store(str(tmp_path / "state"))
    ctx = SimpleNamespace(repo=SimpleNamespace(root=str(root)))
    record(store, "s1", ctx, partial_read_payload(root))
    discard(session_dir(store, "s1"))
    assert load(session_dir(store, "s1")) == {}
    discard(session_dir(store, "s1"))     # already gone: still no error


def test_a_replayed_hook_never_replaces_the_capture_of_the_read(tmp_path):
    root, store = workspace(tmp_path), Store(str(tmp_path / "state"))
    ctx = SimpleNamespace(repo=SimpleNamespace(root=str(root)))
    payload = partial_read_payload(root)
    record(store, "s1", ctx, payload)
    first = load(session_dir(store, "s1"))["call_1"]
    # the same call delivered again, on the unchanged file: the first capture is the closest to
    # the read, so a later one never replaces it
    record(store, "s1", ctx, payload)
    assert load(session_dir(store, "s1"))["call_1"] == first
    # and once the file has changed under it, the replay still proves the read that happened
    (root / "source.py").write_text("def target():\n    return 2\n")
    record(store, "s1", ctx, payload)
    assert load(session_dir(store, "s1"))["call_1"] == first
    assert first["version"] == hashlib.sha256(b"def target():\n    return 1\n").hexdigest()


def test_a_capture_writes_its_metadata_through_the_store(tmp_path, monkeypatch):
    root, store = workspace(tmp_path), Store(str(tmp_path / "state"))
    ctx = SimpleNamespace(repo=SimpleNamespace(root=str(root)))
    written = []
    original = Store.write

    def spy(self, name, obj):
        written.append((name, obj))
        return original(self, name, obj)

    monkeypatch.setattr(Store, "write", spy)
    record(store, "s1", ctx, partial_read_payload(root))
    assert written and written[0][0].endswith("index.json")
    assert written[0][1]["captures"][-1]["tool_use_id"] == "call_1"
    assert not list((tmp_path / "state").glob("knowledge_captures/*/*.tmp"))


def test_a_capture_whose_lock_stays_taken_is_skipped(tmp_path, monkeypatch):
    """A skipped capture fails closed: the read has nothing to prove itself against later."""
    root, store = workspace(tmp_path), Store(str(tmp_path / "state"))
    ctx = SimpleNamespace(repo=SimpleNamespace(root=str(root)))
    seen = []

    @contextlib.contextmanager
    def busy(self, name="state", timeout=10.0):
        seen.append(name)
        yield False

    monkeypatch.setattr(Store, "locked", busy)
    record(store, "s1", ctx, partial_read_payload(root))
    assert seen == ["knowledge_captures"]
    assert load(session_dir(store, "s1")) == {}


def test_the_controller_loads_knowledge_only_for_a_pi_read():
    """Every hook of every host would otherwise pay for a package it never reaches."""
    out = subprocess.run(
        [sys.executable, "-c",
         "import tokeneconomizer.plugin.controller, sys; "
         "print('tokeneconomizer.knowledge.capture' in sys.modules)"],
        capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "False"


def test_a_capture_whose_metadata_cannot_be_read_is_not_loaded(tmp_path):
    """A tampered entry has no metadata the fold can trust: it is ignored, never guessed from
    what remains. The entries of the old whole-file layout have none of these fields either,
    so a session directory a previous version wrote is simply empty."""
    root, store = workspace(tmp_path), Store(str(tmp_path / "state"))
    ctx = SimpleNamespace(repo=SimpleNamespace(root=str(root)))
    record(store, "s1", ctx, partial_read_payload(root))
    directory = Path(session_dir(store, "s1"))
    document = json.loads((directory / "index.json").read_text())
    old_layout = dict(document["captures"][0], sha256=document["captures"][0]["version"])
    for field in ("version", "result", "symbols", "offset", "lines", "total_lines"):
        del old_layout[field]
    for entry in (old_layout,
                  dict(document["captures"][0], offset="1"),
                  dict(document["captures"][0], lines=None),
                  dict(document["captures"][0], total_lines=3.0),
                  dict(document["captures"][0], version=12),
                  dict(document["captures"][0], result=[]),
                  dict(document["captures"][0], symbols="target")):
        (directory / "index.json").write_text(json.dumps({"captures": [entry]}))
        assert load(directory) == {}


def test_a_historical_capture_of_the_old_layout_is_ignored_cleanly(tmp_path):
    """A capture that kept the whole file's bytes is not metadata the fold can read: it is
    skipped without a crash and without inferring a proof, and a fresh capture still lands."""
    root, store = workspace(tmp_path), Store(str(tmp_path / "state"))
    ctx = SimpleNamespace(repo=SimpleNamespace(root=str(root)))
    directory = Path(session_dir(store, "s1"))
    directory.mkdir(parents=True)
    data = (root / "source.py").read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    (directory / "index.json").write_text(json.dumps({"captures": [
        {"tool_use_id": "old", "path": "source.py", "sha256": digest,
         "offset": 1, "lines": 2}]}))
    (directory / (digest + ".bin")).write_bytes(data)
    assert load(directory) == {}
    record(store, "s1", ctx, partial_read_payload(root, tool_use_id="new"))
    assert sorted(load(directory)) == ["new"]
    # the old layout's bytes are left to the expiry and the discard that clean the directory


def test_a_partial_read_of_another_attested_checkout_is_captured_with_its_root(tmp_path):
    """A read of another checkout of the same repository is captured against the root it was
    really made in: its version and symbol proofs come from that checkout's bytes, the capture
    names the root so the fold proves the read where it happened, and a read no attested root
    contains is not captured at all."""
    from tokeneconomizer.knowledge.provenance import Scope
    root = workspace(tmp_path)
    other = tmp_path / "worktree"
    other.mkdir()
    (other / "source.py").write_text("def target():\n    return 2\n")
    store = Store(str(tmp_path / "state"))
    ctx = SimpleNamespace(repo=SimpleNamespace(root=str(root)))
    scope = Scope(root, (other,))
    there = partial_read_payload(other, path=str(other / "source.py"), tool_use_id="first")
    record(store, "s1", ctx, there, scope=scope)
    (tmp_path / "outside.py").write_text("def outside():\n    return 3\n")
    record(store, "s1", ctx,
           partial_read_payload(root, path="../outside.py", tool_use_id="second"), scope=scope)
    data = (other / "source.py").read_bytes()
    assert load(session_dir(store, "s1")) == {"first": {
        "tool_use_id": "first", "path": "source.py",
        "version": hashlib.sha256(data).hexdigest(),
        "offset": 1, "lines": 1, "total_lines": 3,
        "result": hashlib.sha256(there["tool_response"]["content"].encode("utf-8")).hexdigest(),
        "symbols": {"target": symbol_proof(str(other), "source.py", data, "target")},
        "origin": str(other.resolve())}}


# ---- Vibe: the read carries its own counts, and the file pins them ---------------------------
"""A Vibe read result is the tool's own `structured_content`: raw file text with no gutter and
no footer, plus `offset` (zero-based) and `lines_read`. `total_lines` and `next_offset` are not
guaranteed -- 398 of 1,526 measured reads carry neither -- and `was_truncated: false` does not
mean the read covered the file (52 measured reads are false with a mid-file offset). So the
window is pinned by the bytes: the text must be the file's own slice of those lines.
"""


def vibe_payload(root, path="source.py", offset=0, lines=1, call_id="call_1",
                 status="success", content=None, **fields):
    """The `post_tool` payload Vibe 3.2.1's hook receives for one read, as measured: the tool's
    own structured result under `tool_output`, the file named `file_path` in the input (Vibe
    renames the log's `path`), the call id as `tool_call_id`, and no `isError`/`tool_use_id`.
    Prepared by the host, as the hook prepares it before the controller sees it."""
    from tokeneconomizer.plugin.hosts import Vibe
    data = (root / path).read_bytes()
    structured = {"content": vibe_text(data, offset, lines) if content is None else content,
                  "path": str(root / path), "offset": offset, "lines_read": lines,
                  "file_size_bytes": len(data),
                  "returned_bytes": len(vibe_text(data, offset, lines).encode("utf-8")),
                  "was_truncated": False}
    structured.update(fields)
    native = {"hook_event_name": "post_tool", "session_id": "s1",
              "tool_name": "file_system.read_file", "tool_call_id": call_id,
              "tool_input": {"file_path": str(root / path), "offset": offset, "limit": lines},
              "tool_status": status, "tool_output": structured}
    return Vibe().prepare(native, {})


def vibe_text(data, offset, count):
    """The text Vibe returns for `count` lines from the zero-based `offset`: the file's own
    bytes, each returned line keeping its terminating newline (verified on 1,526 real reads)."""
    every = data.decode("utf-8").split("\n")
    body = "\n".join(every[offset:offset + count])
    return body + "\n" if offset + count < len(every) else body


def test_a_vibe_read_is_captured_from_the_tool_s_own_structured_result(tmp_path):
    root, store = workspace(tmp_path), Store(str(tmp_path / "state"))
    ctx = SimpleNamespace(repo=SimpleNamespace(root=str(root)))
    payload = vibe_payload(root, offset=1, lines=1, call_id="call_1")
    record(store, "s1", ctx, payload, host="vibe")
    data = (root / "source.py").read_bytes()
    text = payload["tool_response"]["content"]
    assert text == "    return 1\n"
    assert load(session_dir(store, "s1")) == {"call_1": {
        "tool_use_id": "call_1", "path": "source.py",
        "version": hashlib.sha256(data).hexdigest(),
        "offset": 2, "lines": 1, "total_lines": 2,
        "result": hashlib.sha256(text.encode("utf-8")).hexdigest(),
        "symbols": {"target": symbol_proof(root, "source.py", data, "target")}}}
    directory = Path(session_dir(store, "s1"))
    assert [p.name for p in directory.iterdir()] == ["index.json"]
