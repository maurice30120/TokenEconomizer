import hashlib
import json
import os
from pathlib import Path

from tests.conftest import symlink_or_skip
from tokeneconomizer.code_memory.observation import reads, records
from tokeneconomizer.code_memory.provenance import Scope


def session_reads(transcript, root):
    """The reads a session log yields, in read order: what every read of the session attests."""
    return reads(records(transcript), root)


def test_recorded_complete_read_preserves_observed_version(tmp_path):
    path = tmp_path / "source.txt"
    path.write_text("new version\n")
    events = [
        {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "r1", "name": "Read", "input": {"file_path": str(path)}}]}},
        {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "r1", "content": "old version\n"}]}, "toolUseResult": {"type": "text", "file": {"filePath": str(path), "content": "old version\n", "startLine": 1, "numLines": 1, "totalLines": 1}}},
    ]
    transcript = tmp_path / "session.jsonl"
    transcript.write_text("\n".join(map(json.dumps, events)))
    (position, read), = session_reads(transcript, tmp_path)
    assert read["path"] == "source.txt"
    assert read["record"]["proof"]["sha256"] == "6e7b43edb0cd439076a2dab27515ed5d563dda0acc5639ae1f6c922d92d7871c"


def test_partial_truncated_and_failed_reads_are_not_evidence(tmp_path):
    path = str(tmp_path / "source.txt")
    transcript = tmp_path / "session.jsonl"
    use = {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "r", "name": "Read", "input": {"file_path": path}}]}}
    result = {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "r", "content": "prefix\n"}]}, "toolUseResult": {"type": "text", "file": {"filePath": path, "content": "prefix\n", "startLine": 1, "numLines": 1, "totalLines": 2}}}
    transcript.write_text("\n".join(map(json.dumps, [use, result])))
    assert session_reads(transcript, tmp_path) == []
    result["toolUseResult"]["file"]["totalLines"] = 1
    result["message"]["content"][0]["content"] = "truncated"
    transcript.write_text("\n".join(map(json.dumps, [use, result])))
    assert session_reads(transcript, tmp_path) == []
    result["message"]["content"][0].update(content="prefix\n", is_error=True)
    transcript.write_text("\n".join(map(json.dumps, [use, result])))
    assert session_reads(transcript, tmp_path) == []


def test_numbered_model_visible_read_matches_complete_raw_result(tmp_path):
    path = str(tmp_path / "source.txt")
    transcript = tmp_path / "session.jsonl"
    use = {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "r", "name": "Read", "input": {"file_path": path}}]}}
    result = {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "r", "content": "     1→hello\n     2→world"}]}, "toolUseResult": {"type": "text", "file": {"filePath": path, "content": "hello\nworld\n", "startLine": 1, "numLines": 2, "totalLines": 2}}}
    transcript.write_text("\n".join(map(json.dumps, [use, result])))
    assert [read["path"] for _position, read in session_reads(transcript, tmp_path)] == ["source.txt"]
    result["toolUseResult"]["file"]["truncatedByTokenCap"] = True
    transcript.write_text("\n".join(map(json.dumps, [use, result])))
    assert session_reads(transcript, tmp_path) == []


def test_complete_read_with_numbered_terminal_empty_line(tmp_path):
    path = str(tmp_path / "source.txt")
    transcript = tmp_path / "session.jsonl"
    use = {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "r", "name": "Read", "input": {"file_path": path}}]}}
    result = {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "r", "content": "     1→hello\n     2→"}]}, "toolUseResult": {"type": "text", "file": {"filePath": path, "content": "hello\n", "startLine": 1, "numLines": 2, "totalLines": 2}}}
    transcript.write_text("\n".join(map(json.dumps, [use, result])))
    assert [read["path"] for _position, read in session_reads(transcript, tmp_path)] == ["source.txt"]


# ---- read provenance: a session reading another checkout of the same repository -----------
def complete_read_events(reads):
    """A Claude Code session log whose assistant read each `(file_path, content)` completely."""
    events = []
    for n, (path, content) in enumerate(reads):
        lines = len(content.splitlines())
        events += [
            {"type": "assistant", "message": {"content": [
                {"type": "tool_use", "id": f"r{n}", "name": "Read",
                 "input": {"file_path": str(path)}}]}},
            {"type": "user", "message": {"content": [
                {"type": "tool_result", "tool_use_id": f"r{n}", "content": content}]},
             "toolUseResult": {"type": "text", "file": {
                 "filePath": str(path), "content": content, "startLine": 1,
                 "numLines": lines, "totalLines": lines}}}]
    return events


def log_reads(tmp_path, reads, name="session.jsonl"):
    """The transcript of a session that read `reads`, as `(file_path, content)` pairs."""
    path = tmp_path / name
    path.write_text("\n".join(map(json.dumps, complete_read_events(reads))))
    return path


def version(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def test_a_read_in_another_attested_checkout_is_proved_against_that_checkout(tmp_path):
    """A session pinned to checkout `a` that reads a file of checkout `b` -- same logical
    repository, attested by the caller -- is proved against `b`: the proof is `b`-relative and
    the read says which root it was observed in. Without that attested root the read is
    another checkout's code, which this session may not prove anything about."""
    a, b = tmp_path / "a", tmp_path / "b"
    for root, text in ((a, "a version\n"), (b, "b version\n")):
        root.mkdir()
        (root / "source.txt").write_text(text)
    transcript = log_reads(tmp_path, [(b / "source.txt", "b version\n")])
    (position, read), = reads(records(transcript), a, scope=Scope(a, (b,)))
    assert position == 1
    assert read["path"] == "source.txt"
    assert read["origin"] == str(b.resolve())
    assert read["record"]["proof"] == {"path": "source.txt", "sha256": version("b version\n")}
    assert reads(records(transcript), a) == []


def test_homonymous_relative_paths_of_two_checkouts_stay_two_observations(tmp_path):
    """The same relative path read in two checkouts with divergent content is two observations:
    each proof answers for the code its own root held, and the session's own checkout records
    no origin, as it always did."""
    a, b = tmp_path / "a", tmp_path / "b"
    for root, text in ((a, "a version\n"), (b, "b version\n")):
        root.mkdir()
        (root / "source.txt").write_text(text)
    transcript = log_reads(tmp_path, [(a / "source.txt", "a version\n"),
                                      (b / "source.txt", "b version\n")])
    found = reads(records(transcript), a, scope=Scope(a, (b,)))
    assert [(read["path"], read.get("origin"), read["record"]["proof"]["sha256"])
            for _position, read in found] == [
        ("source.txt", None, version("a version\n")),
        ("source.txt", str(b.resolve()), version("b version\n"))]


def test_a_read_outside_every_attested_root_is_not_an_observation(tmp_path):
    """A path outside the session's checkout and outside every attested root proves nothing --
    another repository's file, a file of the parent folder, and a symlink that leaves the root
    (its real target is what decides) alike."""
    a, other = tmp_path / "a", tmp_path / "other"
    a.mkdir()
    other.mkdir()
    (other / "source.txt").write_text("other version\n")
    (tmp_path / "outside.txt").write_text("outside version\n")
    symlink_or_skip(tmp_path / "outside.txt", a / "link.txt")
    transcript = log_reads(tmp_path, [(other / "source.txt", "other version\n"),
                                      (a / "link.txt", "outside version\n")])
    assert reads(records(transcript), a) == []
    assert reads(records(transcript), a, scope=Scope(a, (other,))).__len__() == 1


def test_a_nested_checkout_inside_an_attested_root_proves_nothing(tmp_path):
    """A checkout nested below an attributed root -- a submodule, another clone inside the
    tree -- is another repository: its code is never the root's code. Attesting that nested
    root itself is what makes its files readable, and that is the caller's decision."""
    a, nested = tmp_path / "a", tmp_path / "a" / "vendor" / "lib"
    nested.mkdir(parents=True)
    (nested / "source.txt").write_text("nested version\n")
    (nested / ".git").mkdir()
    transcript = log_reads(tmp_path, [(nested / "source.txt", "nested version\n")])
    assert reads(records(transcript), a, scope=Scope(a)) == []
    (position, read), = reads(records(transcript), a, scope=Scope(a, (nested,)))
    assert (position, read["path"], read["origin"]) == (1, "source.txt", str(nested.resolve()))


def test_a_session_started_in_one_worktree_proves_the_reads_of_the_other(tmp_path):
    """A clone and its linked worktree are one logical repository, so a session started in the
    clone attests the worktree and its read there is proved against the worktree: the same
    relative path keeps the version of the checkout the read happened in. Another repository's
    file of the same name is not this session's evidence, whatever it holds."""
    from tests.test_live_repos import git_repo, worktree
    clone = git_repo(str(tmp_path / "clone"), remote="git@example.com:Owner/Repo.git")
    linked = worktree(clone, str(tmp_path / "feature"))
    for root, text in ((clone, "clone version\n"), (linked, "worktree version\n"),
                       (git_repo(str(tmp_path / "other"), remote="git@example.com:O/Other.git"),
                        "other version\n")):
        with open(os.path.join(root, "source.txt"), "w", encoding="utf-8", newline="") as fh:
            fh.write(text)
    transcript = log_reads(tmp_path, [
        (Path(linked) / "source.txt", "worktree version\n"),
        (tmp_path / "other" / "source.txt", "other version\n")])
    (position, read), = reads(records(transcript), clone, scope=Scope(clone, (linked,)))
    assert position == 1
    assert (read["path"], read["origin"]) == ("source.txt", str(Path(linked).resolve()))
    assert read["record"]["proof"]["sha256"] == version("worktree version\n")
    assert reads(records(transcript), clone) == []
