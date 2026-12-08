"""Focused tests for the offline replay's pre/post-retention measurement (#95, PR #105).

The replay's `over_budget` flag used to be computed AFTER `_retain`, whose output can never
sum past BUDGET, so a genuinely truncated session (task-10#attempt1: 21,145 chars before
retention, 15,989 retained) read as "fits" and `ranking_observable` was always False. These
tests drive the replay's measurement seam on synthetic sessions -- one that fits, one whose
FIRST unit alone overflows (the #49 shape), one whose LATER unit crosses the 16,000 cap --
and prove the old post-retention flag cannot fire while the corrected report does.
"""

import json
import os
import sys

_TESTS = os.path.dirname(os.path.abspath(__file__))
_SCRIPTS = os.path.join(os.path.dirname(_TESTS), "scripts")
if _SCRIPTS not in sys.path:
    sys.path.insert(0, _SCRIPTS)

import replay_vibe_digest as replay
from tokeneconomizer.knowledge.digest import BUDGET, session_unit, unit_chars


class _StubStage:
    """The slice of the Knowledge stage `measures` reads: its admitted facts."""

    facts = {}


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


def _session_file(tmp_path, name, reads, comment=None):
    """A Claude-style transcript: one prompt, the given `(rel, content)` complete reads in
    order, and an optional assistant reply (which the digest attaches as a comment)."""
    events = [{"type": "user", "message": {"content": "read the files"}}]
    for n, (rel, content) in enumerate(reads):
        events += _read_call(f"r{n}", _write(tmp_path, rel, content), content)
    if comment:
        events.append({"type": "assistant", "message": {
            "id": "m1", "content": [{"type": "text", "text": comment}]}})
    transcript = tmp_path / name
    transcript.write_text("\n".join(json.dumps(e) for e in events), encoding="utf-8")
    return str(transcript)


def _old_flag(session):
    """The pre-fix `_unit_row` formula: post-retention chars over budget."""
    return sum(unit_chars(u) for u in session["units"]) > BUDGET


def test_fit_session_reports_no_pressure(tmp_path):
    transcript = _session_file(tmp_path, "fit.jsonl", [("src/small.py", "x" * 15_000)])
    row = replay.measure_session(transcript, str(tmp_path), "s0", host="claude")
    assert row["pre_retain_chars"] == row["chars"]      # nothing was dropped
    assert row["over_budget"] is False
    assert row["discarded_observations"] == 0
    assert row["discarded_refs"] == []
    assert row["discarded_comments"] == 0
    assert row["root_present"] is True


def test_first_unit_overflow_is_reported(tmp_path):
    # The #49 historical shape: a 14,309-char read plus a 2,407-char comment cannot both fit.
    transcript = _session_file(tmp_path, "big.jsonl", [("src/big.py", "x" * 14_309)],
                               comment="x" * 2_407)
    row = replay.measure_session(transcript, str(tmp_path), "s0", host="claude")
    session = session_unit(transcript, str(tmp_path), "s0", host="claude")
    assert row["pre_retain_chars"] > BUDGET
    assert row["chars"] == 0 and row["observations"] == 0   # first unit too big: all dropped
    assert _old_flag(session) is False      # the old flag cannot fire on a real overflow
    assert row["over_budget"] is True
    assert row["discarded_observations"] == 1
    assert row["discarded_refs"] == ["s0/0.0"]
    assert row["discarded_comments"] == 1


def test_later_unit_crossing_the_cap_is_reported(tmp_path):
    # The corrected late-drop control: the first unit fits, the second crosses 16,000.
    transcript = _session_file(tmp_path, "late.jsonl",
                               [("src/first.py", "x" * 15_000), ("src/second.py", "y" * 1_500)])
    row = replay.measure_session(transcript, str(tmp_path), "s0", host="claude")
    session = session_unit(transcript, str(tmp_path), "s0", host="claude")
    assert row["pre_retain_chars"] > BUDGET
    assert row["over_budget"] is True and _old_flag(session) is False
    assert row["observations"] == 1                         # only the first unit retained
    assert row["chars"] == unit_chars(session["units"][0])
    assert row["retained_refs"] == ["s0/0.0"]
    assert row["discarded_refs"] == ["s0/0.1"]
    assert row["discarded_observations"] == 1


def test_probe_leaves_retention_unchanged(tmp_path):
    transcript = _session_file(tmp_path, "late.jsonl",
                               [("src/first.py", "x" * 15_000), ("src/second.py", "y" * 1_500)])
    with replay._RetentionProbe() as probe:
        probed = session_unit(transcript, str(tmp_path), "s0", host="claude")
    plain = session_unit(transcript, str(tmp_path), "s0", host="claude")
    assert probed == plain                      # retention semantics untouched
    assert len(probe.consolidated) == 1         # measured exactly at the _retain call
    row = replay.measure_session(transcript, str(tmp_path), "s0", host="claude")
    assert row["retained_refs"] == [ref for u in plain["units"] for ref in u["refs"]]


def test_missing_root_is_reported_separately_from_stale_code(tmp_path):
    transcript = _session_file(tmp_path, "fit.jsonl", [("src/small.py", "x" * 100)])
    gone = os.path.join(str(tmp_path), "ws-attempt1")       # attested root no longer on disk
    row = replay.measure_session(transcript, gone, "s0", host="claude",
                                 attempt={"id": "task-1#attempt1", "transcript": "t",
                                          "root": gone})
    assert row["root_present"] is False
    assert row["absorbed"] is True
    assert row["over_budget"] is False      # a missing root is not budget pressure
    here = replay.measure_session(transcript, str(tmp_path), "s1", host="claude")
    m = replay.measures([row, here], [], _StubStage())
    assert m["roots_present"] == 1 and m["roots_missing"] == 1


def test_measures_compute_ranking_signals_from_pre_retention_pressure(tmp_path):
    fit = replay.measure_session(
        _session_file(tmp_path, "fit.jsonl", [("src/a.py", "x" * 15_000)]),
        str(tmp_path), "s0", host="claude")
    late = replay.measure_session(
        _session_file(tmp_path, "late.jsonl",
                      [("src/first.py", "x" * 15_000), ("src/second.py", "y" * 1_500)]),
        str(tmp_path), "s1", host="claude")
    first = replay.measure_session(
        _session_file(tmp_path, "big.jsonl", [("src/big.py", "x" * 14_309)], comment="x" * 2_407),
        str(tmp_path), "s2", host="claude")
    rows = [fit, late, first]
    m = replay.measures(rows, [], _StubStage())
    assert m["sessions_over_budget"] == 2
    assert m["sessions_truncated"] == 2
    assert m["ranking_observable"] is True
    assert m["largest_session_chars"] == max(r["pre_retain_chars"] for r in rows)
    assert m["largest_session_chars_retained"] == max(r["chars"] for r in rows)
    assert m["budget_headroom"] == BUDGET - m["largest_session_chars"] < 0
    assert m["discarded_observations"] == 2 and m["discarded_refs"] == 2

    m_fit = replay.measures([fit], [], _StubStage())
    assert m_fit["ranking_observable"] is False and m_fit["sessions_over_budget"] == 0
    assert m_fit["budget_headroom"] == BUDGET - fit["pre_retain_chars"] > 0
