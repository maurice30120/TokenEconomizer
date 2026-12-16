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

import pytest

import manifest_vibe_corpus as corpus_manifest
import replay_vibe_digest as replay
from fixtures import unified_session
from tokeneconomizer.code_memory.digest import BUDGET, session_unit, unit_chars


class _StubStage:
    """The slice of the Code Memory stage `measures` reads: its admitted facts."""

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


# --- the manifest input (AC5) -----------------------------------------------------------
# A manifest has to be enough on its own: the ordered lines, the series, the cadence, the
# recorded reply per tick and the state to reconcile against. The directory walk is what
# the manifest replaces -- not what it complements.


def test_a_manifest_loads_the_cell_without_walking_a_directory(tree):
    """The Code Memory cell's three tasks fold from the manifest, in recorded order.

    The baseline arm is in the same document and is not folded: it installs no Code Memory
    channel, so it has no series and no cadence to advance.
    """
    manifest = corpus_manifest.build([corpus_manifest.run(tree, "reference",
                                                         id="replay-20261206")])
    stage, units, cycles, key, corpus = replay.replay_manifest(manifest, str(tree))
    assert key == "calculator--c71ee411"
    assert corpus["state"].endswith("calculator--c71ee411.json")
    assert corpus["cell"] == "code-memory-only/calculator_s0"
    assert [cycle["task"] for cycle in cycles] == ["task-1", "task-2", "task-3"]
    assert len(units) == 3
    # Two roots were released after the run and one survives: the replay says which.
    measures = replay.measures(units, cycles, stage)
    assert (measures["roots_present"], measures["roots_missing"]) == (1, 2)
    assert (measures["transcripts_present"], measures["transcripts_missing"]) == (3, 0)
    # The cadence came from the manifest (propose_every 1), and every tick answered with
    # the reply the run logged -- which proposed nothing.
    assert [cycle["tick"] for cycle in cycles] == [True, True, True]
    assert measures["candidates_parsed"] == 0 and measures["admitted_total"] == 0
    assert stage.facts == {}
    # A transcript with no read in it yields no digest unit, so the digest never advances.
    # Reporting that apart from "folded" is what AC5 asks of a manifest-only load.
    assert measures["attempts_with_unit"] == 0 and measures["digest_advanced"] is False


@pytest.mark.parametrize("artifact", ["calls", "transcript", "state"])
def test_manifest_replay_rejects_modified_inputs_before_folding(tree, monkeypatch, artifact):
    manifest = corpus_manifest.build([corpus_manifest.run(tree, "reference")])
    doc = manifest["runs"][0]
    cell = next(cell for cell in doc["cells"] if cell["series"])
    line = next(line for line in doc["lines"] if line["arm"] == "code-memory-only")
    reference = {"calls": doc["ledger"]["calls"],
                 "transcript": line["attempts"][0]["transcript"],
                 "state": cell["state"]}[artifact]
    path = tree / reference["path"]
    # Keep valid JSON/JSONL and the same byte count: this requires the SHA check.
    before = path.read_bytes()
    old, new = {"calls": (b"facts", b"Facts"),
                "transcript": (b'"user"', b'"USER"'),
                "state": (b'"now": 3', b'"now": 4')}[artifact]
    changed = before.replace(old, new, 1)
    assert changed != before and len(changed) == len(before)
    path.write_bytes(changed)

    def unexpected_fold(*args, **kwargs):
        pytest.fail("a modified corpus must be rejected before the fold starts")

    monkeypatch.setattr(replay, "_fold", unexpected_fold)
    with pytest.raises(ValueError, match="manifest integrity mismatch") as exc:
        replay.replay_manifest(manifest, str(tree))
    assert str(path.resolve()) in str(exc.value)


def test_a_manifest_with_no_corpus_reports_the_missing_roots_and_transcripts(tmp_path,
                                                                           tree):
    """The traces are out of git by design, so a manifest alone must still run and say so.

    Printing `0/3 roots` and then crashing on the first transcript would be exactly the
    "fail or pretend" AC5 forbids.
    """
    manifest = corpus_manifest.build([corpus_manifest.run(tree, "reference",
                                                         id="replay-20261206")])
    stage, units, cycles, key, _corpus = replay.replay_manifest(
        manifest, str(tmp_path / "no-corpus-here"))
    assert len(cycles) == 3
    measures = replay.measures(units, cycles, stage)
    assert measures["roots_missing"] == 3
    assert measures["transcripts_missing"] == 3
    assert all(unit["absorbed"] is False for unit in units)


def test_the_manifest_input_is_a_single_document_not_a_second_directory_walk(tmp_path,
                                                                           tree):
    """`--manifest` reproduces the directory walk's fold on the same tree, and its report
    carries the manifest's own accounting. The two must not drift apart."""
    manifest = corpus_manifest.build([corpus_manifest.run(tree, "reference",
                                                         id="replay-20261206")])
    out = tmp_path / "replay"
    argv = ["replay_vibe_digest.py", "--manifest", str(tmp_path / "manifest.json"),
            "--root", str(tree), "--out", str(out)]
    corpus_manifest.write(manifest, str(tmp_path / "manifest.json"))
    old = sys.argv
    sys.argv = argv
    try:
        replay.main()
    finally:
        sys.argv = old
    report = json.load(open(out / "replay.json", encoding="utf-8"))
    assert report["series"] == "calculator--c71ee411"
    assert report["provenance"]["run"] == "replay-20261206"
    assert report["provenance"]["role"] == "reference"
    assert report["provenance"]["attempts"] == 3
    assert report["provenance"]["folded_cell"] == "code-memory-only/calculator_s0"
    # One provenance key, not two spellings of the same dict.
    assert "manifest" not in report and "provenance" in report
    # One root survived the run and two were released: the manifest's attempt-relative
    # paths have to resolve to exactly that, or the replay is counting the wrong trees.
    assert report["measures"]["roots_present"] == 1
    assert report["measures"]["roots_missing"] == 2
    assert report["measures"]["tasks_folded"] == 3


def test_the_manifest_alone_says_what_it_buys_and_what_it_cannot_read(tmp_path, tree):
    """AC5's honest half: with no corpus at all, the document still names what it holds.

    `--manifest` on its own carries the tasks, the attested attempts, the series, the cadence,
    the paid ticks and the counters -- enough to state the corpus and to plan the fold. It
    cannot carry the transcripts or the proposer's replies (AC4 keeps both out of git), so
    the fold is 0 and every skip says WHICH gap stopped it. The claim is the one tested here:
    not "the manifest replaces the corpus", but "the manifest alone names everything it can
    and reads nothing it does not have".
    """
    manifest = corpus_manifest.build([corpus_manifest.run(tree, "reference",
                                                         id="replay-20261206")])
    # The manifest is written somewhere with no corpus beside it.
    documents = tmp_path / "documents"
    corpus_manifest.write(manifest, str(documents / "manifest.json"))
    out = tmp_path / "replay-alone"
    old = sys.argv
    sys.argv = ["replay_vibe_digest.py", "--manifest", str(documents / "manifest.json"),
                "--out", str(out)]
    try:
        replay.main()
    finally:
        sys.argv = old
    report = json.load(open(out / "replay.json", encoding="utf-8"))
    declared = report["provenance"]["declared"]
    assert declared["tasks"] == 3
    assert declared["attempts"] == 3
    assert declared["ticks"] == 3
    assert declared["candidates"] == 0
    assert declared["state_counters"]["facts"] == 0
    assert report["provenance"]["replies_present"] is False
    assert report["provenance"]["corpus_present"] is False

    measures = report["measures"]
    assert (measures["tasks_folded"], measures["tasks_skipped"]) == (0, 3)
    assert (measures["transcripts_present"], measures["transcripts_missing"]) == (0, 3)
    assert measures["attempts_absorbed"] == 3        # listed from the document, not read
    assert measures["ticks"] == 0                    # no reply, no tick invented
    # Every skipped cycle names the missing trace, so nothing is skipped in silence.
    skipped = [cycle["skipped"] for cycle in report["cycles"]]
    assert all("no transcript on disk under" in reason for reason in skipped), skipped
    assert "reconciliation_absent" in report


def _native_export(run_dir, tree, name="source.py"):
    """The session Vibe natively leaves behind: a unified session DIRECTORY, not a jsonl file.

    The CLI mints the session id as it goes and writes the store at the end, so an attempt
    attests the directory it wrote -- `vibe.messages` reads either the session itself or the
    store holding exactly one. A read counts as an observation here because the tool's own
    structured result says it returned the whole file.
    """
    content = "def alpha():\n    return 1\n"
    (tree / name).write_text(content, encoding="utf-8")
    absolute = str((tree / name).resolve())
    size = len(content.encode("utf-8"))
    data = {"content": content, "path": absolute, "offset": 0, "next_offset": None,
            "lines_read": len(content.splitlines()), "total_lines": len(content.splitlines()),
            "was_truncated": False, "file_size_bytes": size, "returned_bytes": size}
    call_id = "c0"
    messages = [
        {"message": {"role": "user", "content": [{"type": "text", "text": "read it"}]}},
        {"message": {"role": "assistant", "content": [
            {"type": "tool_call", "id": call_id, "name": "tool",
             "arguments": {"value": {"path": absolute}}}]}},
        {"message": {"role": "tool", "content": [{"type": "text", "text": ""}],
                     "tool_call_id": call_id, "outcome": "success"}},
    ]
    effects = [{"type": "effect", "toolCallId": call_id,
                "detail": {"kind": "tool", "toolName": "file_system.read",
                           "input": {"path": absolute}},
                "state": {"status": "completed",
                          "output": {"type": "success", "content": [],
                                     "structured_content": data}}}]
    return unified_session(run_dir / "vibe-export" / "session", messages, effects=effects,
                           sid="session-1", cwd=str(tree))


def test_a_native_export_directory_is_a_transcript_not_a_missing_trace(tmp_path):
    """A recorded cell attests the native export DIRECTORY the CLI wrote, and the walk must fold it.

    Every attempt of the only recorded cells on this machine names a `vibe-export-*/session`
    directory: that IS this host's transcript, as `vibe.messages` documents. A walk that only
    accepts regular files skips all of them and then fails with a count mismatch, so a cell that
    recorded twenty sessions is reported as a trace that is not on disk. The gate asks whether
    the transcript is there, and the reader -- which fails closed -- decides whether it is
    readable.
    """
    series = tmp_path / "series" / "code-memory-only" / "calculator_s0"
    run_dir = series / "20261212T100000Z__000__vibe__task-1__code-memory-only__s0"
    tree = run_dir / "tree"
    tree.mkdir(parents=True)
    _native_export(run_dir, tree)
    (run_dir / "transcript.jsonl").write_text("", encoding="utf-8")
    row = {"instance": "task-1",
           "code_memory_attempts": {
               "attested": True, "series": "calculator--0123456789abcdef", "task": "task-1",
               "attempts": [{"id": "task-1#attempt1", "index": 1, "root": str(tree),
                             "transcript": "vibe-export/session"}]},
           "code_memory_config": {"propose_every": 1}}
    (run_dir / "row.json").write_text(json.dumps(row), encoding="utf-8")
    calls = tmp_path / "logs" / "optimizer_calls.jsonl"
    calls.parent.mkdir(parents=True)
    calls.write_text(json.dumps({"instance_id": "task-1", "arm": "code-memory-only",
                                 "response": json.dumps({"extractors": [], "facts": []})}) + "\n",
                     encoding="utf-8")

    _stage, units, cycles, _key = replay.replay(str(series), replay.recorded_replies(str(calls)))

    assert [unit["absorbed"] for unit in units] == [True]
    assert units[0]["observations"] == 1 and units[0]["retained_refs"] == ["task-1#attempt1/0.0"]
    assert units[0]["pre_retain_chars"] == units[0]["chars"]
    assert "no transcript on disk" not in json.dumps(cycles)
    assert cycles[0]["folded"] is True and cycles[0]["tick"] is True


def test_the_run_to_fold_can_be_named_when_a_manifest_attests_several(tmp_path, tree,
                                                                     diagnostic):
    """A second run must never be folded by accident: the cell that ran no series is not it,
    and a name that is not in the document is an error rather than a silent default."""
    manifest = corpus_manifest.build([
        corpus_manifest.run(tree, "reference", id="replay-20261206"),
        corpus_manifest.run(diagnostic, "diagnostic", id="vibe-full-20261206")])
    # Only the reference run attests a Code Memory series, so it is found without --run...
    corpus = replay.manifest_corpus(manifest, str(tree))
    assert corpus["run"] == "replay-20261206"
    # ...and asking for a run the document does not attest is refused, not defaulted.
    with pytest.raises(SystemExit):
        replay.manifest_corpus(manifest, str(tree), "no-such-run")
    with pytest.raises(SystemExit):
        replay.replay_manifest(manifest, str(tree), "vibe-full-20261206")
