"""Focused tests for the comment-budget comparison (#49).

`replay_comment_budget` asks one question of a session's consolidated observations: does charging
a **Code Memory Comment** against the same 16 000 characters as the code evict code? These tests
drive its seams on synthetic Claude transcripts -- the retention variants (`retained`, `compare`),
the cause split (`pressure`) and the pre-truncation measurement (`measure_comment_lengths`,
`proposed_cap`) -- and pin the rules #49 names: a comment stays whole or is dropped, a comment
whose carrying read was dropped survives on a retained ref, a comment never becomes a proof, a ref
is never dangling, and today's retention is untouched.

The first test is the comparator's positive control. It reproduces #49's own historical shape --
a 14 309-character read and a 2 407-character comment -- where a comment really does evict the
code read. Without it the null result the real corpus produces would only say the instrument never
moves; with it, that corpus says a specific thing.
"""

import json
import os
import sys

_TESTS = os.path.dirname(os.path.abspath(__file__))
_SCRIPTS = os.path.join(os.path.dirname(_TESTS), "scripts")
if _SCRIPTS not in sys.path:
    sys.path.insert(0, _SCRIPTS)

import replay_comment_budget as budget
import replay_vibe_digest as replay
from tokeneconomizer.code_memory.digest import BUDGET, Digest, session_unit


def _write(root, rel, content):
    path = os.path.join(str(root), rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(content)
    return path


def _read_call(rid, path, content):
    lines = len(content.split("\n"))
    return [
        {"type": "assistant", "message": {"content": [
            {"type": "tool_use", "id": rid, "name": "Read", "input": {"file_path": path}}]}},
        {"type": "user", "message": {"content": [
            {"type": "tool_result", "tool_use_id": rid, "content": content}]},
         "toolUseResult": {"type": "text", "file": {
             "filePath": path, "content": content, "startLine": 1,
             "numLines": lines, "totalLines": lines}}},
    ]


def _parallel_call(paths):
    """One assistant message carrying SEVERAL reads, then their results: the shape that makes one
    call series return several reads, so a comment of that series names all of them."""
    events = [{"type": "assistant", "message": {"content": [
        {"type": "tool_use", "id": f"p{n}", "name": "Read", "input": {"file_path": path}}
        for n, (path, _content) in enumerate(paths)]}}]
    for n, (path, content) in enumerate(paths):
        events.append({"type": "user", "message": {"content": [
            {"type": "tool_result", "tool_use_id": f"p{n}", "content": content}]},
            "toolUseResult": {"type": "text", "file": {
                "filePath": path, "content": content, "startLine": 1,
                "numLines": len(content.split("\n")),
                "totalLines": len(content.split("\n"))}}})
    return events


def _reply(mid, text):
    return {"type": "assistant", "message": {"id": mid, "content": [{"type": "text", "text": text}]}}


def _session(tmp_path, name, steps):
    """A Claude-style transcript: one prompt, then the given steps in order. A step is
    `("read", rel, content)`, `("reads", [(rel, content), ...])` for one parallel series, or
    `("comment", text)` for a reply the digest attaches as a Code Memory Comment."""
    events = [{"type": "user", "message": {"content": "read the files"}}]
    for n, step in enumerate(steps):
        if step[0] == "read":
            events += _read_call(f"r{n}", _write(tmp_path, step[1], step[2]), step[2])
        elif step[0] == "reads":
            events += _parallel_call([(_write(tmp_path, rel, content), content)
                                      for rel, content in step[1]])
        else:
            events.append(_reply(f"m{n}", step[1]))
    transcript = tmp_path / name
    transcript.write_text("\n".join(json.dumps(e) for e in events), encoding="utf-8")
    return str(transcript)


def _fold(tmp_path, name, steps, iid="s0"):
    """One synthetic session as the digest folds it: the unit `session_unit` returns, and the
    consolidated observations it handed to `_retain`, captured where the product calls it."""
    transcript = _session(tmp_path, name, steps)
    with replay._RetentionProbe() as probe:
        session = session_unit(transcript, str(tmp_path), iid, host="claude")
    return session, (probe.consolidated[-1] if probe.consolidated else [])


def _units_with(*texts):
    """One consolidated observation carrying the given comment texts, in order."""
    return [{"refs": ["s0/0.0"],
             "comments": [{"text": text, "refs": ["s0/0.0"], "position": n}
                          for n, text in enumerate(texts)]}]


def test_the_comparator_recovers_an_observation_a_comment_evicted(tmp_path):
    # #49's own historical shape: 14 309 characters of code and a 2 407-character comment.
    session, consolidated = _fold(tmp_path, "big.jsonl",
                                  [("read", "src/big.py", "x" * 14_309),
                                   ("comment", "y" * 2_407)])
    assert session["units"] == []                       # first unit too large: today keeps nothing
    assert budget.pressure(consolidated)["over_only_with_comments"] is True

    row = budget.compare(session, consolidated, (4_000,))
    assert row["current"]["observations"] == 0          # the comment evicted the code read
    assert row["code-first"]["observations"] == 1       # ...and selecting the code first recovers it
    assert row["code-first"]["comments"] == 0           # the comment no longer fits the balance
    assert row["code-first"]["chars"] <= BUDGET         # the single budget is never exceeded
    assert row["independent"][4_000]["observations"] == 1
    assert row["independent"][4_000]["comments"] == 1   # a separate budget buys the comment, not code
    assert row["independent"][4_000]["comment_chars"] == 2_407


def test_a_very_long_comment_is_dropped_whole_and_never_cut(tmp_path):
    session, consolidated = _fold(tmp_path, "long.jsonl",
                                  [("read", "src/small.py", "x" * 1_000),
                                   ("comment", "z" * 20_000)])
    row = budget.compare(session, consolidated, (8_000, 25_000))
    assert row["current"]["observations"] == 0           # today the comment takes the session
    assert row["code-first"]["observations"] == 1
    assert row["code-first"]["comments"] == 0            # 20 000 do not fit 15 000 remaining
    assert row["independent"][8_000]["comments"] == 0
    assert row["independent"][25_000]["comments"] == 1   # whole, never a prefix
    assert row["independent"][25_000]["comment_chars"] == 20_000


def test_accumulated_comments_are_kept_whole_in_their_order(tmp_path):
    session, consolidated = _fold(tmp_path, "many.jsonl",
                                  [("read", "a.py", "x" * 100), ("comment", "a" * 30),
                                   ("read", "b.py", "y" * 100), ("comment", "b" * 30),
                                   ("read", "c.py", "z" * 100), ("comment", "c" * 30)])
    assert len(consolidated) == 3 and len(budget._comments_in_order(consolidated)) == 3
    row = budget.compare(session, consolidated, (65, 30))
    assert row["current"]["comment_chars"] == 90         # today all three fit the session
    assert row["independent"][65]["comments"] == 2
    assert row["independent"][65]["comment_chars"] == 60
    assert row["independent"][65]["comment_refs"] == ["s0/0.0", "s0/0.1"]
    assert row["independent"][30]["comment_refs"] == ["s0/0.0"]


def test_a_comment_survives_the_discard_of_its_carrying_read(tmp_path):
    # One call series returns two reads; the reply's comment names both, and only the second is
    # dropped. Today the comment dies with the read that owns it.
    session, consolidated = _fold(tmp_path, "carry.jsonl",
                                  [("reads", [("src/big.py", "x" * 15_000),
                                              ("src/two.py", "y" * 1_500)]),
                                   ("comment", "w" * 100)])
    carried = budget._comments_in_order(consolidated)
    assert [comment["refs"] for comment in carried] == [["s0/0.0", "s0/0.1"]]
    row = budget.compare(session, consolidated, (100,))
    assert row["current"]["observations"] == 1 and row["current"]["comments"] == 0
    assert row["code-first"]["observations"] == 1         # same code, and the comment too
    assert row["code-first"]["comments"] == 1
    assert row["code-first"]["comment_refs"] == ["s0/0.0"]  # only the ref it still has
    assert row["code-first"]["comment_chars"] == 100


def test_a_duplicate_comment_is_one_entry_with_its_occurrences(tmp_path):
    session, consolidated = _fold(tmp_path, "same.jsonl",
                                  [("read", "a.py", "x" * 100), ("comment", "twice said"),
                                   ("read", "b.py", "y" * 100), ("comment", "twice said")])
    row = budget.compare(session, consolidated, (10,))
    assert row["current"]["comments"] == 1                # one entry, not two
    assert row["current"]["comment_occurrences"] == 2
    assert row["current"]["comment_refs"] == ["s0/0.0", "s0/0.1"]
    assert row["independent"][10]["comment_occurrences"] == 2   # identical text costs once


def test_a_comment_about_no_retained_observation_is_left_out(tmp_path):
    session, consolidated = _fold(tmp_path, "stale.jsonl",
                                  [("read", "a.py", "x" * 10_000),
                                   ("read", "b.py", "y" * 10_000), ("comment", "v" * 50)])
    assert len(budget._comments_in_order(consolidated)) == 1     # the fold did attach it
    row = budget.compare(session, consolidated, (10_000,))
    for variant in ("current", "code-first"):
        assert row[variant]["comments"] == 0 and row[variant]["comment_refs"] == []
    assert row["independent"][10_000]["comments"] == 0
    assert row["independent"][10_000]["observations"] == 1        # no dangling ref, ever


def test_a_comment_never_becomes_a_proof(tmp_path):
    session, consolidated = _fold(tmp_path, "proof.jsonl",
                                  [("reads", [("src/big.py", "x" * 15_000),
                                              ("src/two.py", "y" * 1_500)]),
                                   ("comment", "w" * 100)])
    kept = budget.retained(consolidated, "code-first")
    mine = Digest([dict(session, units=kept)])
    today = Digest([dict(session, units=session["units"])])
    assert mine.view()["excerpts"] == today.view()["excerpts"]    # no comment text in the code
    assert all("w" * 100 not in (entry.get("text") or "") for entry in mine.view()["excerpts"])
    ref = kept[0]["refs"][0]
    assert mine.evidence({"ref": ref}, str(tmp_path))[0] == today.evidence({"ref": ref},
                                                                          str(tmp_path))[0]
    # A ref only a comment names proves nothing: out of the digest, as before.
    assert mine.evidence({"ref": "s0/0.1"}, str(tmp_path))[3] == "out-of-digest"


def test_the_historical_path_is_unchanged(tmp_path):
    session, consolidated = _fold(tmp_path, "fit.jsonl",
                                  [("read", "a.py", "x" * 100), ("comment", "q" * 50)])
    assert budget.retained(consolidated, "current") == session["units"]
    assert budget.retained(consolidated, "current") == budget.retained(consolidated, "current")
    row = budget.compare(session, consolidated, (4_000,))
    assert row["current"]["chars"] == 6 + 4 + 100 + 50            # the product's own unit_chars
    for variant in ("current", "code-first"):
        assert row[variant]["observations"] == 1 and row[variant]["comments"] == 1


def test_pressure_tells_an_observation_overflow_from_a_comment_overflow(tmp_path):
    _session_, evicted = _fold(tmp_path, "by-comment.jsonl",
                               [("read", "src/big.py", "x" * 14_309), ("comment", "y" * 2_407)],
                               iid="s0")
    _other, alone = _fold(tmp_path, "by-code.jsonl", [("read", "src/huge.py", "x" * 20_000)],
                          iid="s1")
    by_comment = budget.pressure(evicted)
    assert by_comment["over_only_with_comments"] is True
    assert by_comment["over_on_observations_alone"] is False
    by_code = budget.pressure(alone)
    assert by_code["over_on_observations_alone"] is True
    assert by_code["over_only_with_comments"] is False


def test_comment_lengths_are_measured_before_any_truncation():
    measure = budget.measure_comment_lengths([_units_with("aa", "bbbb"), _units_with("cccccc"), []])
    assert measure["sessions"] == 3 and measure["sessions_with_comments"] == 2
    assert measure["comments"] == 3 and measure["duplicates"] == 0
    assert measure["total_chars"] == 12 and measure["deduplicated_chars"] == 12
    assert measure["length"] == {"count": 3, "median": 4, "p95": 6, "max": 6}
    assert measure["per_session"] == {"count": 3, "median": 6, "p95": 6, "max": 6}
    assert measure["deduplicated_per_session"]["max"] == 6
    assert budget.proposed_cap(measure) == 1_000        # rounded up to the next thousand

    twice = budget.measure_comment_lengths([_units_with("aa", "aa"), _units_with("aa")])
    assert twice["comments"] == 3 and twice["duplicates"] == 2
    assert twice["total_chars"] == 6 and twice["deduplicated_chars"] == 2
    assert twice["per_session"]["max"] == 4             # raw, before deduplication
    assert twice["deduplicated_per_session"]["max"] == 2


def test_a_measurement_of_no_comment_is_na_never_zero():
    measure = budget.measure_comment_lengths([[], []])
    assert measure["comments"] == 0 and measure["sessions_with_comments"] == 0
    # A length nothing has can only be N/A: a median of no comment is not 0 characters.
    assert measure["length"]["median"] is None and measure["length"]["p95"] is None
    assert measure["per_session"]["max"] == 0          # measured: the sessions exist, and hold none
    assert budget.proposed_cap(measure) is None        # a cap cannot be proposed from nothing


def test_replayed_windows_distinguish_recovered_and_stale_proofs(tmp_path):
    import replay_digest_variants as corpus
    before = "def f():\n    return 1\n"
    lines = corpus.materialise({"cycles": [
        {"name": "first", "sessions": [{"id": "s0", "reads": [
            {"path": "old.py", "content": before},
            {"path": "new.py", "content": before, "comment": "x" * 16_000}]}]},
        {"name": "next", "sessions": [{"id": "s1", "reads": [
            {"path": "other.py", "content": before, "comment": "y" * 5_000}]}]}
    ]}, tmp_path)
    (tmp_path / "repo/old.py").write_text("def f():\n    return 2\n")
    report = budget.compare_windows(lines, "claude", every=1)
    first, next_cycle = report["cycles"]
    assert first["current"]["proofs"] == {"stale-proof": 1}
    recovered = first["code-first"]
    assert recovered["proofs"] == {"stale-proof": 1, "valid": 1}
    assert recovered["gained"]["refs"] == ["s0/0.1"]
    assert recovered["prompt_chars"] > first["current"]["prompt_chars"]
    assert next_cycle["4000"]["lost"]["relations"] == 1
    assert next_cycle["8000"]["lost"]["relations"] == 0
    assert report["measurement"]["deduplicated_per_session"]["median"] == 5000


def test_comment_diagnostic_preserves_cadence_and_per_session_allowances(tmp_path):
    import replay_digest_variants as corpus
    lines = corpus.materialise({"cycles": [
        {"name": str(n), "sessions": [{"id": f"s{n}", "reads": [
            {"path": "f.py", "content": "def f(): pass\n", "comment": "same"}]}]}
        for n in range(10)]}, tmp_path)
    report = budget.compare_windows(lines, "claude", every=5)
    assert [row["task"] for row in report["cycles"]] == ["3", "8"]
    assert report["cycles"][1]["4000"]["kept"] == {
        "observations": 1, "refs": 8, "comments": 1, "relations": 8}
    assert report["measurement"]["deduplicated_per_session"]["median"] == 4


def test_historical_export_with_empty_capture_index_is_not_a_zero_gain(tmp_path):
    import pytest
    transcript = tmp_path / "session.jsonl"
    transcript.write_text("")
    (tmp_path / "index.json").write_text('{"captures":[]}')
    lines = [{"task": "missing", "run_dir": str(tmp_path), "attempts": [
        {"id": "s0", "root": str(tmp_path), "transcript": transcript.name,
         "captures": str(tmp_path)}]}]
    with pytest.raises(ValueError, match="missing captures"):
        budget.compare_windows(lines, "vibe", every=1)
