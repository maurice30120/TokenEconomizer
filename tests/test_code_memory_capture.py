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

from tokeneconomizer.code_memory.capture import discard, load, match_read, record, session_dir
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

from tokeneconomizer.code_memory.capture import (MAX_CAPTURE_BYTES, discard, load, match_read,
                                               record, session_dir)
from tokeneconomizer.code_memory.proof import symbol_proof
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
    assert [p.name for p in (tmp_path / "state").glob("code_memory_captures/*/*")] \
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
    stale = tmp_path / "state" / "code_memory_captures" / "old"
    stale.mkdir(parents=True)
    (stale / "index.json").write_text("{}")
    old = time.time() - 8 * 24 * 3600
    os.utime(stale, (old, old))
    record(store, "s2", ctx, partial_read_payload(root, tool_use_id="fresh"))
    assert sorted(p.name for p in (tmp_path / "state" / "code_memory_captures").iterdir()) \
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
    assert not list((tmp_path / "state").glob("code_memory_captures/*/*.tmp"))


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
    assert seen == ["code_memory_captures"]
    assert load(session_dir(store, "s1")) == {}


def test_the_controller_loads_code_memory_only_for_a_pi_read():
    """Every hook of every host would otherwise pay for a package it never reaches."""
    out = subprocess.run(
        [sys.executable, "-c",
         "import tokeneconomizer.plugin.controller, sys; "
         "print('tokeneconomizer.code_memory.capture' in sys.modules)"],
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
    from tokeneconomizer.code_memory.provenance import Scope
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


# ---- what a result no reader has a shape for presented --------------------------------------
"""A shell's `stdout`, a viewer's `content`: the text is captured at the instant it is returned.

The hook locates the text in a hinted file AS THAT FILE STANDS THEN -- the only instant at which
the two can be compared -- and keeps the window it covers and, for every declaration that window
crosses, the range it occupies and the proof over its own tokens. Only metadata is kept: at the
fold, several results of one version cover a declaration between them from those stored ranges,
and the file's later state is read by nobody.
"""
import hashlib

import pytest

from tokeneconomizer.code_memory import capture as capture_module
from tokeneconomizer.code_memory.capture import (MAX_CAPTURES, load, record, refusals, session_dir)
from tokeneconomizer.code_memory.proof import symbol_proof
from tokeneconomizer.plugin.hosts import Vibe
from tokeneconomizer.plugin.store import Store

# Three declarations, so a window can hold exactly one of them: `beta` is lines 9 to 12.
PRESENTED_SOURCE = ("import os\n"
                    "\n"
                    "\n"
                    "def alpha(value):\n"
                    "    \"\"\"First.\"\"\"\n"
                    "    return value + 1\n"
                    "\n"
                    "\n"
                    "def beta(value):\n"
                    "    \"\"\"Second, and the one this lane learns.\"\"\"\n"
                    "    total = value * 2\n"
                    "    return total\n"
                    "\n"
                    "\n"
                    "def gamma(value):\n"
                    "    \"\"\"Third.\"\"\"\n"
                    "    return value - 1\n")

PRESENTED_BETA = ("def beta(value):\n"
                  "    \"\"\"Second, and the one this lane learns.\"\"\"\n"
                  "    total = value * 2\n"
                  "    return total")


def presented_root(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    (root / "source.py").write_text(PRESENTED_SOURCE)
    return root


def shell_payload(command, stdout, call_id="call_1", status="success", **fields):
    """The `post_tool` payload Vibe 3.2.1's hook receives for one shell call, as measured: the
    shell's own structured result under `tool_output`, the call's arguments under `tool_input`."""
    structured = {"command": command, "returncode": 0, "stderr": "", "stdout": stdout,
                  "timed_out": False, "was_truncated": False}
    structured.update(fields)
    native = {"hook_event_name": "post_tool", "session_id": "s1",
              "tool_name": "file_system.bash", "tool_call_id": call_id,
              "tool_input": {"command": command, "timeout_seconds": 120},
              "tool_status": status, "tool_output": structured}
    return Vibe().prepare(native, {})


def capture_of(tmp_path, payload, scope=None, store=None, sid="s1", host="vibe"):
    """The captures and the refusals one payload left, through the hook's own `record`."""
    store = store or Store(str(tmp_path / "state"))
    ctx = SimpleNamespace(repo=SimpleNamespace(root=str(tmp_path / "repo")))
    record(store, sid, ctx, payload, scope=scope, host=host)
    directory = session_dir(store, sid)
    return load(directory), refusals(directory)


def test_a_shell_result_is_captured_as_the_window_it_printed_and_what_it_crossed(tmp_path):
    """The lane's tracer: no reader knows a shell's result, and the declaration its `stdout`
    showed whole is captured with the proof over its own tokens and the range it occupies -- the
    window is the bytes' own (`beta` starts at line 9), and the trailing newline a printer adds
    is not part of it."""
    root = presented_root(tmp_path)
    data = (root / "source.py").read_bytes()
    captured, refused = capture_of(tmp_path, shell_payload("sed -n '9,12p' source.py",
                                                           PRESENTED_BETA + "\n"))
    assert refused == {}
    assert captured == {"call_1": {
        "tool_use_id": "call_1", "path": "source.py",
        "version": hashlib.sha256(data).hexdigest(),
        "offset": 9, "lines": 4, "total_lines": 17,
        "result": hashlib.sha256((PRESENTED_BETA + "\n").encode("utf-8")).hexdigest(),
        "symbols": {"beta": symbol_proof(root, "source.py", data, "beta")},
        "declarations": {"beta": {"offset": 9, "lines": 4}}}}
    # metadata only: the one index file, and never a copy of the text or of the file
    assert [p.name for p in Path(session_dir(store_of(tmp_path), "s1")).iterdir()] == ["index.json"]


def store_of(tmp_path):
    return Store(str(tmp_path / "state"))


def test_a_window_inside_a_declaration_records_the_declaration_it_crossed(tmp_path):
    """A window that stops mid-declaration is no observation by itself, and the capture says so
    by recording the range the whole declaration occupies: the fold can then ask whether the
    windows of ONE version covered it between them, and never asks the file."""
    root = presented_root(tmp_path)
    data = (root / "source.py").read_bytes()
    captured, refused = capture_of(tmp_path, shell_payload("sed -n '11,12p' source.py",
                                                           "    total = value * 2\n"
                                                           "    return total\n"))
    assert refused == {}
    entry = captured["call_1"]
    assert (entry["offset"], entry["lines"], entry["total_lines"]) == (11, 2, 17)
    assert entry["declarations"] == {"beta": {"offset": 9, "lines": 4}}
    assert entry["symbols"] == {"beta": symbol_proof(root, "source.py", data, "beta")}


def test_a_window_showing_two_declarations_is_one_entry_listing_both(tmp_path):
    """One tool result is one capture entry, however many declarations its text shows: each
    keeps its own range and its own proof, and the window is the union it really printed."""
    root = presented_root(tmp_path)
    data = (root / "source.py").read_bytes()
    printed = "\n".join(PRESENTED_SOURCE.split("\n")[8:16]) + "\n"     # beta and gamma
    captured, refused = capture_of(tmp_path, shell_payload("sed -n '9,16p' source.py", printed))
    assert refused == {}
    entry = captured["call_1"]
    assert (entry["offset"], entry["lines"]) == (9, 8)
    assert entry["declarations"] == {"beta": {"offset": 9, "lines": 4},
                                    "gamma": {"offset": 15, "lines": 3}}
    assert entry["symbols"] == {name: symbol_proof(root, "source.py", data, name)
                                for name in ("beta", "gamma")}


def test_a_text_the_file_does_not_hold_is_captured_as_its_reason(tmp_path):
    """The instant is the whole point: a print of a version the file no longer holds, a numbered
    print and a line a printer wrapped locate nowhere, and the capture keeps the named reason
    for each result instead of an observation the fold would have to guess at."""
    presented_root(tmp_path)
    for printed, reason in ((PRESENTED_BETA.replace("value * 2", "value * 3") + "\n",
                             "text-not-in-file"),
                            ("9:def beta(value):\n10:    return 1\n", "text-not-in-file")):
        captured, refused = capture_of(tmp_path, shell_payload("sed -n '9,12p' source.py", printed))
        assert captured == {} and refused == {"call_1": reason}


def test_a_text_two_files_carry_or_one_declared_twice_designates_nothing(tmp_path):
    """An identity the instant cannot settle is refused by name: two files carrying the same
    block leave no version to prove, and a name the file declares twice proves nothing."""
    twin = "def beta(value):\n    return value * 2"
    root = presented_root(tmp_path)
    (root / "a.py").write_text(f"{twin}\n")
    (root / "b.py").write_text(f"{twin}\n")
    captured, refused = capture_of(tmp_path, shell_payload("cat a.py b.py", twin + "\n"))
    assert captured == {} and refused == {"call_1": "ambiguous-declaration"}
    (root / "twin.py").write_text(f"{twin}\n\n\n{twin}\n")
    captured, refused = capture_of(tmp_path, shell_payload("sed -n '1,2p' twin.py", twin + "\n"))
    assert captured == {} and refused == {"call_1": "ambiguous-declaration"}


def test_a_result_that_names_no_file_or_no_attested_one_is_refused_by_name(tmp_path):
    """Nothing is searched for: a result with no path-like token to look at, and one naming a
    path outside every root the caller attests, are their own named reasons."""
    from tokeneconomizer.code_memory.provenance import Scope
    root = presented_root(tmp_path)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "source.py").write_text(PRESENTED_SOURCE)
    captured, refused = capture_of(tmp_path, shell_payload("echo", PRESENTED_BETA + "\n"))
    assert captured == {} and refused == {"call_1": "no-path-hint"}
    captured, refused = capture_of(tmp_path, shell_payload(
        f"cat {outside / 'source.py'}", PRESENTED_BETA + "\n", call_id="call_2"),
        scope=Scope(root))
    assert captured == {} and refused["call_2"] == "unattested-path"


def test_a_window_outside_every_declaration_is_refused_and_cost_no_parse(tmp_path, monkeypatch):
    """The hook's cost is the bound the docstring states: only a file the text really locates in
    is parsed. A window over a file's imports locates, crosses no declaration and is refused --
    and a text that locates nowhere is refused without Tree-sitter running at all."""
    presented_root(tmp_path)
    parsed = []
    original = capture_module.crossed_symbols

    def spy(*args, **kwargs):
        parsed.append(args[1])
        return original(*args, **kwargs)

    monkeypatch.setattr(capture_module, "crossed_symbols", spy)
    captured, refused = capture_of(tmp_path, shell_payload("head -1 source.py", "import os\n"))
    assert captured == {} and refused == {"call_1": "outside-declaration"}
    assert parsed == ["source.py"]
    parsed.clear()
    captured, refused = capture_of(tmp_path, shell_payload("cat source.py", "nothing of it\n",
                                                           call_id="call_2"))
    assert captured == {} and refused["call_2"] == "text-not-in-file"
    assert parsed == []


def test_a_read_result_is_the_reader_s_however_the_capture_answers(tmp_path):
    """A result naming a file and returning its text is the read reader's, and the lane never
    revisits what a reader answers for: the read is captured by its own shape, with the window and
    the proofs its counters describe, and no presented window is added for it."""
    root = presented_root(tmp_path)
    data = (root / "source.py").read_bytes()
    captured, refused = capture_of(tmp_path, vibe_payload(root, offset=8, lines=4, call_id="r1"))
    assert refused == {}
    assert "declarations" not in captured["r1"]
    assert (captured["r1"]["offset"], captured["r1"]["lines"]) == (9, 4)
    assert captured["r1"]["symbols"] == {"beta": symbol_proof(root, "source.py", data, "beta")}


def test_the_occurrences_a_result_did_not_name_are_bounded_and_never_crowd_out_a_window(tmp_path):
    """A session's captures are the evidence and its refusals are diagnostics: the two lists are
    bounded apart, so a session full of printed text that located nowhere still captures the one
    window that did, and a replayed hook statement about a call is never replaced."""
    presented_root(tmp_path)
    store = store_of(tmp_path)
    for number in range(MAX_CAPTURES + 3):
        capture_of(tmp_path, shell_payload("cat source.py", f"nothing {number}\n",
                                           call_id=f"n{number}"), store=store)
    directory = session_dir(store, "s1")
    assert len(refusals(directory)) == MAX_CAPTURES and load(directory) == {}
    capture_of(tmp_path, shell_payload("sed -n '9,12p' source.py", PRESENTED_BETA + "\n"),
               store=store)
    assert sorted(load(session_dir(store, "s1"))) == ["call_1"]
    assert len(refusals(directory)) == MAX_CAPTURES
