"""The corpus manifest: every line and every attempt, attached or listed with its reason.

#129's first criterion is a versioned manifest that links each `row.json` -- baseline
included -- to the native trace it came from, without putting that trace in git. The
versioned artifact therefore holds **references** (a relative path, a sha256, a byte count)
and the four reasons an attempt can fail to attach, never content.

Two seams are exercised:

  * `manifest_vibe_corpus.build(tree)` -- the offline writer's whole output as a document;
  * `manifest_vibe_corpus.main()` -- the CLI that regenerates
    `docs/benchmark/vibe-20261206/manifest.json` from a results cell.

Every test runs on a **synthetic tree** built in `tmp_path`: CI has no
`experiments/results/`, and a test that needs the 220 MB corpus is a broken test. The one
exception is the byte-identity check against the real corpus, which skips when it is absent.

The figures asserted here are hand-computed literals, not recomputed from the code under
test: the synthetic session below is two completion steps of 100+1000/200 and 50+500/100
tokens at 0.30 / 0.007 / 1.20 USD per million, i.e. 0.000277 and 0.0001385 USD.
"""
import hashlib
import json
import os
import sys
from pathlib import Path

import pytest

_TESTS = Path(__file__).resolve().parent
_EXPERIMENTS = _TESTS.parent
_SCRIPTS = _EXPERIMENTS / "scripts"
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

import manifest_vibe_corpus as corpus_manifest          # noqa: E402
import native_export_check                              # noqa: E402
import vibe_cells                                       # noqa: E402
from vibe_cells import MODEL, SESSION_ID                # noqa: E402


def build(tree, role="reference", *, id="replay-20261206"):
    """The document one writer run produces for a single cell, as the CLI would."""
    return corpus_manifest.build([corpus_manifest.run(tree, role, id=id)])


def run_doc(tree, role="reference", *, id="replay-20261206"):
    """The one run a single-cell document attests: what a reader opens to read a figure."""
    return build(tree, role, id=id)["runs"][0]


def test_a_cell_becomes_a_schema_versioned_manifest_with_one_line_per_row(tree):
    """Five rows on disk, five lines in the document, each naming where it came from."""
    manifest, run = build(tree), run_doc(tree)
    assert manifest["schema"] == "vibe-corpus-manifest/2"
    assert [line["source_path"] for line in run["lines"]] == [
        "baseline/calculator_s0/20261206T010000Z__001__vibe__task-1__baseline__s0__standalone/row.json",
        "baseline/calculator_s0/20261206T020000Z__002__vibe__task-2__baseline__s0__standalone/row.json",
        "code-memory-only/calculator_s0/20261206T010000Z__001__vibe__task-1__code-memory-only__s0__standalone/row.json",
        "code-memory-only/calculator_s0/20261206T020000Z__002__vibe__task-2__code-memory-only__s0__standalone/row.json",
        "code-memory-only/calculator_s0/20261206T030000Z__003__vibe__task-3__code-memory-only__s0__standalone/row.json",
    ]
    assert [(line["arm"], line["instance"]) for line in run["lines"]] == [
        ("baseline", "task-1"), ("baseline", "task-2"),
        ("code-memory-only", "task-1"), ("code-memory-only", "task-2"),
        ("code-memory-only", "task-3")]


def test_every_attempt_is_either_attached_or_listed_with_its_reason(tree):
    """The four reasons are distinct, and only `reason: null` means fully verifiable.

    This is AC1's second sentence: an attempt that cannot be attached is not dropped and
    not called "missing" -- it is listed with the one reason that describes it.
    """
    lines = {(line["arm"], line["instance"]): line for line in run_doc(tree)["lines"]}

    # The stream stopped before task-2 of the baseline arm: nothing ran, nothing is claimed.
    stopped = lines[("baseline", "task-2")]
    assert stopped["attempts"] == []
    assert stopped["reason"] == "unreached"

    # Baseline installs no Code Memory channel, so nothing attests an attempt: two exports,
    # two unattributed attempts, each still pointing at the export it might have been.
    baseline = lines[("baseline", "task-1")]
    assert len(baseline["attempts"]) == 2
    assert {a["reason"] for a in baseline["attempts"]} == {"no-attempt-attestation"}
    assert {a["attested"] for a in baseline["attempts"]} == {False}
    assert all(a["native_export"] and a["native_trace"] for a in baseline["attempts"])

    # Attested, traced, transcript kept -- but the workspace was released after the run.
    released = lines[("code-memory-only", "task-1")]["attempts"]
    assert [(a["id"], a["reason"]) for a in released] == [
        ("task-1#attempt1", "root-released")]
    assert released[0]["root"]["present"] is False

    # Attested AND the workspace is still on disk: the only reason value that is null.
    attached = lines[("code-memory-only", "task-2")]["attempts"]
    assert [(a["id"], a["reason"], a["attested"]) for a in attached] == [
        ("task-2#attempt1", None, True)]
    assert attached[0]["root"]["present"] is True

    # Attested and named, but the run left no native session behind.
    absent = lines[("code-memory-only", "task-3")]["attempts"]
    assert [(a["id"], a["reason"], a["native_trace"], a["native_export"])
            for a in absent] == [("task-3#attempt1", "trace-absent", None, None)]

    for line in run_doc(tree)["lines"]:
        assert line["reason"] in corpus_manifest.REASONS + (None,), line["reason"]
        for attempt in line["attempts"]:
            assert attempt["reason"] in corpus_manifest.REASONS + (None,)


def test_the_manifest_names_traces_by_relative_path_and_pins_them_by_sha256(tree):
    """AC4 in one assertion: a reader can verify a trace it is not given, and no home
    directory leaks into the versioned file."""
    line = next(l for l in run_doc(tree)["lines"]
                if l["arm"] == "code-memory-only" and l["instance"] == "task-2")
    attempt = line["attempts"][0]
    attempt_dir = (tree / os.path.dirname(line["source_path"]))

    export = attempt["native_export"]
    assert export["rel"] == "vibe-export-abcd/export.json"
    assert export["path"] == line["source_path"].rsplit("/", 1)[0] + "/" + export["rel"]
    data = (attempt_dir / export["rel"]).read_bytes()
    assert export["sha256"] == hashlib.sha256(data).hexdigest()
    assert export["bytes"] == len(data)
    # The native accounting travels with the reference: usage, its price and the verdict.
    assert export["usage"] == {"input_tokens": 1100, "cached_input_tokens": 1000,
                               "output_tokens": 200, "total_tokens": 1300}
    assert export["cost_usd"] == pytest.approx(0.000277)
    assert export["session_id"] == SESSION_ID
    assert export["outcome"] == "finished"

    trace = attempt["native_trace"]
    assert trace["rel"] == "vibe-export-abcd/session"
    assert trace["journal_files"] == 1
    assert trace["bytes"] == sum(
        len(p.read_bytes()) for p in sorted((attempt_dir / trace["rel"] / "journal").iterdir()))
    assert len(trace["sha256"]) == 64

    # Nothing absolute, no transcript content, no prompt: only references and counters.
    text = corpus_manifest.render(build(tree))
    assert str(tree) not in text
    assert "/Users/" not in text and "/private/" not in text
    assert "api_key_env_var" not in text, "the export's config block is not the manifest's"
    assert "MISTRAL_API_KEY" not in text


def test_the_document_carries_the_envelope_the_two_cost_bases_and_the_ledger(tree):
    """AC2 and AC3 need figures a reviewer can point at, not prose.

    The envelope says what ran, `cost` says what the agent and the proposer cost apart,
    `tokens` reproduces the index's effective-token columns, and the mechanism ledger says
    what the gate did: nothing proposed, nothing admitted, nothing refused, nothing
    delivered -- and the proposer's own ticks, which are the only paid part.
    """
    manifest = build(tree)["runs"][0]
    envelope = manifest["envelope"]
    assert envelope["model"] == MODEL
    assert envelope["vibe_version"] == "3.2.1"
    assert envelope["source_code"]["head"] == "c5c2e01f11234843e71e331b4b0b4509cece7695"
    assert envelope["webbench_revision"] == "7b31ca2b786eef120dd49ce63dd03d0c0006046d"
    assert envelope["pricing"]["verified_on"] == "2026-12-06"

    cells = {c["arm"]: c for c in manifest["cells"]}
    assert set(cells) == {"baseline", "code-memory-only"}
    assert cells["baseline"]["series"] is None
    assert cells["baseline"]["code_memory_config"] is None
    code_memory = cells["code-memory-only"]
    assert code_memory["series"] == "calculator--c71ee411"
    assert code_memory["code_memory_config"]["propose_every"] == 1
    assert code_memory["state"]["path"] == (
        "code-memory-only/calculator_s0/code_memory_state/calculator--c71ee411.json")
    assert code_memory["stream"]["lines"] == 3

    # The gate, as the stream's ledger states it: per-task shares that add up to the
    # cumulative final value, which must never be summed line by line.
    ledger = code_memory["ledger"]
    assert ledger["per_task_totals"] == {"proposals": 0, "admitted": 0, "refusals": {},
                                        "cards": 0, "injected_tokens": 0,
                                        "proposer_tokens": 0.0}
    assert ledger["cumulative_final"] == ledger["per_task_totals"]
    assert code_memory["delivery"] == {"after_tool_calls": 3, "injected_chars": 0,
                                     "cards_injected": 0, "channel_installed": 3}

    # The proposer's paid ticks: counters and a reply hash, never the reply.
    proposer = manifest["ledger"]
    assert proposer["ticks"] == 3
    assert proposer["cost_usd"] == pytest.approx(0.0009)
    assert proposer["by_task"] == {"task-1": pytest.approx(0.0003),
                                   "task-2": pytest.approx(0.0003),
                                   "task-3": pytest.approx(0.0003)}
    assert proposer["candidates_by_task"] == {"task-1": 0, "task-2": 0, "task-3": 0}
    assert len(proposer["calls"]["sha256"]) == 64
    assert proposer["calls"]["path"] == "../logs/optimizer_calls.jsonl"
    assert proposer["replies"][0]["response_chars"] == 31
    assert proposer["replies"][0]["reply_sha256"] == hashlib.sha256(
        b'{"extractors": [], "facts": []}').hexdigest()


def test_a_tree_written_before_the_rename_reads_as_the_same_measurement(tree, former_tree):
    """Spec #189: a results tree recorded before the rename is READ, never reported as absent.

    The December 6 campaign -- and every results tree the published qualification archives
    address -- carries `knowledge_config`, `knowledge_channel_installed`, `knowledge` for the
    stream's ledger block and a `knowledge_state/` stock. A reader that knows only the current
    spelling answers `code_memory_config: null`, a delivery counter of zero and an EMPTY ledger,
    which a reader cannot tell from "this arm delivered nothing". Both trees here hold the same
    five lines, so the same document has to come out of both.
    """
    current, former = run_doc(tree), run_doc(former_tree)
    delivered = {cell["arm"]: cell for cell in former["cells"]}["code-memory-only"]

    # The four values that are null or zero when the former keys are not read.
    assert delivered["code_memory_config"]["propose_every"] == 1
    assert delivered["delivery"]["after_tool_calls"] == 3
    assert delivered["delivery"]["channel_installed"] == 3
    assert delivered["ledger"]["per_task_totals"] == {
        "proposals": 0, "admitted": 0, "refusals": {}, "cards": 0, "injected_tokens": 0,
        "proposer_tokens": 0.0}
    # The other reads of the same block and of the attested row: the series, and the stock.
    assert delivered["series"] == "calculator--c71ee411"
    assert delivered["state"]["sha256"] == next(
        cell["state"]["sha256"] for cell in current["cells"] if cell["state"])

    # The attachment taxonomy reads `knowledge_attempts`: unattested, released and absent have
    # to come back as themselves, not as three identical "no attestation" lines.
    assert [(line["arm"], line["instance"], [a["reason"] for a in line["attempts"]])
            for line in former["lines"]] == [
        (line["arm"], line["instance"], [a["reason"] for a in line["attempts"]])
        for line in current["lines"]]

    # Every interpreted figure is the one the tree written in the current spelling produces.
    # The stream's own `sha256` is NOT: it digests the bytes the tree recorded, and a recorded
    # line spells its block the way the recording did -- six bytes shorter here.
    written_now = {cell["arm"]: cell for cell in current["cells"]}["code-memory-only"]
    for field in ("series", "code_memory_config", "delivery", "ledger"):
        assert delivered[field] == written_now[field], field


def test_a_row_carrying_both_spellings_is_read_as_the_current_one_says(former_tree):
    """A document that names both must not have the old spelling overwrite the new measurement.

    That is what the precedence is for: a row that says `code_memory_config: {...}` measured what
    it says, and a reader that preferred `knowledge_config` beside it would publish a value the
    writer had already replaced. The two spellings here hold deliberately different figures, so a
    reader that gets the order wrong answers 1 instead of 9.
    """
    row_path = next(path for path in sorted(former_tree.rglob("row.json"))
                    if "code-memory-only" in str(path))
    row = json.loads(row_path.read_text(encoding="utf-8"))
    assert row["knowledge_config"]["propose_every"] == 1
    row["code_memory_config"] = {"enabled": False, "max_cards": 9, "max_tokens": 9,
                                 "propose_every": 9}
    row_path.write_text(json.dumps(row), encoding="utf-8")

    cell = {cell["arm"]: cell for cell in run_doc(former_tree)["cells"]}["code-memory-only"]
    assert cell["code_memory_config"]["propose_every"] == 9, (
        "the current spelling lost to the former one beside it")


def test_two_runs_of_the_same_tree_render_identical_bytes(tree, tmp_path):
    """The acceptance check: the committed manifest is a regeneration, byte for byte."""
    first = tmp_path / "a" / "manifest.json"
    second = tmp_path / "b" / "manifest.json"
    corpus_manifest.write(build(tree), str(first))
    corpus_manifest.write(build(tree), str(second))
    assert first.read_bytes() == second.read_bytes()
    # ...and the CLI is that same writer: no other path may produce the versioned file.
    cli = tmp_path / "c" / "manifest.json"
    old = sys.argv
    sys.argv = ["manifest_vibe_corpus.py", "--run", "replay-20261206", str(tree),
                "reference", "--out", str(cli)]
    try:
        corpus_manifest.main()
    finally:
        sys.argv = old
    assert cli.read_bytes() == first.read_bytes()


# --- the native-export leg --------------------------------------------------------------
# Until #129 no code path opened a `vibe-export-*/export.json`: the reconciliation was
# rows <-> stream counter, never rows <-> the agent's own accounting. These drive
# `native_export_check.reconcile()`, which re-reads the export and the native session it
# sits beside, and prices both with the same tariff the row was priced with.


def test_each_row_reconciles_against_the_native_exports_it_was_priced_from(tree, tmp_path):
    """Two exports under one row, one under each Code Memory task: three sources, one price.

    The figures are the synthetic session's, priced by hand: 0.000277 + 0.0001385 for the
    two-attempt baseline task, 0.000277 for each single-attempt Code Memory task.
    """
    manifest = build(tree)
    report = native_export_check.reconcile(manifest, str(tree))
    totals = report["totals"]
    assert totals["exports"] == 4
    assert totals["journal_complete"] == 4
    assert totals["row_usd"] == pytest.approx(0.0004155 + 0.000277 + 0.000277)
    assert totals["export_usd"] == pytest.approx(0.0009695)
    assert totals["journal_usd"] == pytest.approx(0.0009695)
    assert totals["lines"] == 5
    assert totals["lines_without_export"] == 2          # the unreached one and task-3

    for line in report["runs"][0]["lines"]:
        if not line["exports"]:
            assert line["verdicts"]["row_usage_matches_exports"] is None
            continue
        assert line["verdicts"]["row_usage_matches_exports"] is True, line["source_path"]
        assert line["verdicts"]["row_usd_matches_exports"] is True
        assert line["verdicts"]["row_turns_match_exports"] is True
        assert line["verdicts"]["journal_matches_exports"] is True
        assert line["verdicts"]["export_hashes_match"] is True

    out = tmp_path / "report.json"
    old = sys.argv
    sys.argv = ["native_export_check.py", "--manifest", str(tmp_path / "m.json"),
                "--root", str(tree), "--out", str(out)]
    try:
        corpus_manifest.write(manifest, str(tmp_path / "m.json"))
        native_export_check.main()
    finally:
        sys.argv = old
    assert json.loads(out.read_text(encoding="utf-8"))["totals"]["exports"] == 4


def test_a_tampered_export_is_reported_rather_than_believed(tree):
    """The manifest pins the export's bytes: a reader that trusts the path alone is blind
    to a trace that changed after the manifest was written."""
    manifest = build(tree)
    line = next(l for l in manifest["runs"][0]["lines"]
                if l["arm"] == "baseline" and l["instance"] == "task-1")
    path = tree / line["attempts"][0]["native_export"]["path"]
    data = json.loads(path.read_text(encoding="utf-8"))
    data["usage"]["output_tokens"] += 1
    path.write_text(json.dumps(data), encoding="utf-8")

    report = native_export_check.reconcile(manifest, str(tree))
    checked = next(l for l in report["runs"][0]["lines"]
                   if l["source_path"] == line["source_path"])
    assert checked["verdicts"]["export_hashes_match"] is False
    assert checked["verdicts"]["row_usage_matches_exports"] is False


@pytest.mark.parametrize("change", ["append", "rename"])
def test_a_changed_native_journal_is_reported_even_when_its_usage_still_matches(tree, change):
    manifest = build(tree)
    line = next(line for line in manifest["runs"][0]["lines"]
                if line["arm"] == "code-memory-only" and line["instance"] == "task-2")
    session = tree / line["attempts"][0]["native_trace"]["path"]
    journal = next((session / "journal").iterdir())
    if change == "append":
        with journal.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({"type": "note", "payload": {"content": "changed"}}) + "\n")
    else:
        journal.rename(journal.with_name("0000000000000002.jsonl"))

    report = native_export_check.reconcile(manifest, str(tree))
    checked = next(item for item in report["runs"][0]["lines"]
                   if item["source_path"] == line["source_path"])
    assert checked["verdicts"]["journal_matches_exports"] is True
    assert checked["verdicts"]["export_hashes_match"] is True
    assert checked["verdicts"]["native_trace_hashes_match"] is False
    assert report["totals"]["disagreements"] == 1


def test_an_incomplete_native_journal_is_named_and_not_priced(tree):
    """Vibe's journal can be cut mid-session (the task timed out): `usage()` then returns
    `partial`, and an estimate on incomplete counters would be an invented figure."""
    manifest = build(tree)
    line = next(l for l in manifest["runs"][0]["lines"]
                if l["arm"] == "code-memory-only" and l["instance"] == "task-2")
    session = tree / line["attempts"][0]["native_trace"]["path"]
    journal = sorted((session / "journal").iterdir())[0]
    kept = [l for l in journal.read_text(encoding="utf-8").splitlines()
            if '"action_result"' not in l]
    journal.write_text("\n".join(kept) + "\n", encoding="utf-8")

    report = native_export_check.reconcile(manifest, str(tree))
    checked = next(l for l in report["runs"][0]["lines"]
                   if l["source_path"] == line["source_path"])
    assert checked["journal_status"] == {"complete": 0, "partial": 1, "absent": 0}
    assert checked["verdicts"]["journal_matches_exports"] is None
    assert report["totals"]["journal_complete"] == 3
    assert report["totals"]["journal_usd"] == pytest.approx(0.0009695 - 0.000277)


# --- the versioned artifact --------------------------------------------------------------
# Everything above builds a manifest in a temp dir. These assertions are about the one the
# repository COMMITS, and they run with no corpus on disk: they are the guard that the
# versioned file exists, attests both December 6 2026 runs, reconciles to the published
# figures, carries the Unreached Tasks and the unattributed spend, and holds no run data.

COMMITTED = (_EXPERIMENTS.parent / "docs" / "benchmark" / "vibe-20261206"
             / "manifest.json")
FORBIDDEN_KEYS = {"prompt", "prompt_head", "prompt_tail", "response", "text", "content",
                  "messages", "tool_result", "config", "stdout", "stderr"}
# The longest string the document may hold. Three of them are the runs' own sentences about
# where a stream stopped (168 and 196 characters), which the reader is entitled to have
# verbatim; anything longer is a transcript or a reply and has no business here.
LONGEST_STRING = 200
REPLAY = "replay-20261206"
DIAGNOSTIC = "vibe-full-20261206"


def _walk(value, path="manifest"):
    """Every (key path, value) of a JSON document, keys included."""
    if isinstance(value, dict):
        for key, item in value.items():
            yield from _walk(item, f"{path}.{key}")
    elif isinstance(value, list):
        for n, item in enumerate(value):
            yield from _walk(item, f"{path}[{n}]")
    else:
        yield path, value


@pytest.fixture(scope="module")
def committed():
    """The versioned manifest, with its runs keyed by id (read once, never written)."""
    manifest = json.loads(COMMITTED.read_text(encoding="utf-8"))
    return {run["id"]: run for run in manifest["runs"]}, manifest


def test_the_committed_manifest_attests_both_december_six_runs(committed):
    """Two results trees back this report, and the document says which is which."""
    runs, manifest = committed
    assert manifest["schema"] == corpus_manifest.SCHEMA
    assert [(run["id"], run["role"]) for run in manifest["runs"]] == [
        (REPLAY, "reference"), (DIAGNOSTIC, "diagnostic")]
    assert {run["cell"] for run in runs.values()} == {
        "vibe_webbench_deepseekv41flash1017"}
    for run in runs.values():
        assert len(run["lines"]) == 42, run["id"]
        assert {line["arm"] for line in run["lines"]} == {"baseline", "code-memory-only"}
        assert [cell["arm"] for cell in run["cells"]] == ["baseline", "code-memory-only"]
        assert run["envelope"]["model"] == MODEL
        assert run["envelope"]["vibe_version"] == "3.2.1"
        assert run["envelope"]["webbench_revision"].startswith("7b31ca2")
    # The two runs are two commits, and the document keeps them apart.
    assert runs[REPLAY]["envelope"]["source_code"]["head"].startswith("c5c2e01")
    assert runs[DIAGNOSTIC]["envelope"]["source_code"]["head"].startswith("998fa8b")
    assert {line["verdicts"]["resolved"] for line in runs[REPLAY]["lines"]} == {True}


def test_the_committed_manifest_reconciles_to_the_published_dollars(committed):
    """The two cost bases the report publishes, summed from the reference run's lines.

    A manifest that cannot reproduce them is not an attestation of this campaign. The four
    figures are the literals `test_vibe_row_reconciliation.py` pins the index to, imported
    from there rather than copied here: one campaign has one set of published dollars.
    """
    from test_vibe_row_reconciliation import (BASELINE_AGENT_USD, CODE_MEMORY_AGENT_USD,
                                             CODE_MEMORY_PROPOSER_USD, CODE_MEMORY_TOTAL_USD)
    run = committed[0][REPLAY]
    agent, proposer = {}, {}
    for line in run["lines"]:
        agent[line["arm"]] = agent.get(line["arm"], 0.0) + line["cost"]["agent_usd"]
        proposer[line["arm"]] = (proposer.get(line["arm"], 0.0)
                                 + line["cost"]["proposer_usd"])
    assert agent["baseline"] == pytest.approx(BASELINE_AGENT_USD, abs=5e-7)
    assert agent["code-memory-only"] == pytest.approx(CODE_MEMORY_AGENT_USD, abs=5e-7)
    assert proposer["baseline"] == 0.0
    assert proposer["code-memory-only"] == pytest.approx(CODE_MEMORY_PROPOSER_USD, abs=5e-7)
    assert (agent["code-memory-only"] + proposer["code-memory-only"]
            == pytest.approx(CODE_MEMORY_TOTAL_USD, abs=5e-7))
    assert sum(agent.values()) + sum(proposer.values()) == pytest.approx(0.963269, abs=5e-7)

    # ...and the summary says the same thing without re-summing a line.
    summary = {cell["arm"]: cell for cell in run["summary"]}
    assert summary["baseline"]["total_known_usd"]["agent"] == pytest.approx(
        BASELINE_AGENT_USD, abs=5e-7)
    assert summary["code-memory-only"]["valid_series_usd"]["total"] == pytest.approx(
        CODE_MEMORY_TOTAL_USD, abs=5e-7)


def test_the_committed_manifest_attaches_every_attempt_and_names_what_is_missing(committed):
    """Every attempt of both runs is linked to a native trace it hashes.

    None of the reference run's attempts is fully verifiable, and the document says which of
    the two reasons applies rather than calling them all "missing": 29 baseline attempts
    have no per-attempt attestation, and the 28 attested ones lost the workspace they were
    proved against. The diagnostic run attests no attempt identity at all.
    """
    runs, _manifest = committed
    attempts = [a for line in runs[REPLAY]["lines"] for a in line["attempts"]]
    assert len(attempts) == 57
    assert all(a["native_trace"] and a["native_export"] for a in attempts)
    assert sum(1 for a in attempts if a["reason"] is None) == 0
    reasons = {}
    for attempt in attempts:
        reasons[attempt["reason"]] = reasons.get(attempt["reason"], 0) + 1
    assert reasons == {"no-attempt-attestation": 29, "root-released": 28}
    assert sum(1 for a in attempts if a["attribution"] == "recorded") == 21
    # No line was unreached and none was superseded: this run streamed the whole task list.
    assert {line["reason"] for line in runs[REPLAY]["lines"]} == {
        "no-attempt-attestation", "root-released"}

    stopped = [a for line in runs[DIAGNOSTIC]["lines"] for a in line["attempts"]]
    assert len(stopped) == 27
    assert {a["reason"] for a in stopped} == {"no-attempt-attestation"}
    assert all(a["attested"] is False for a in stopped)
    assert {a["attribution"] for a in stopped} == {"mtime-order"}
    assert all(a["native_trace"] and a["native_export"] for a in stopped)


def test_the_committed_manifest_states_the_unreached_tasks_and_the_unattributed_spend(
        committed):
    """AC2 where it can actually be shown: the run whose streams stopped early.

    The 22 unreached lines are listed with their reason and the run's own sentence about
    where each arm stopped, and the two cost bases disagree in the way the criterion is
    about: 7 proposer ticks were paid, 6 of them on a task that never ran, so 0.054452780
    USD of the 0.062991276 paid is spend no valid series may absorb.
    """
    run = committed[0][DIAGNOSTIC]
    unreached = [line for line in run["lines"] if line["reason"] == "unreached"]
    assert len(unreached) == 22
    assert {line["arm"] for line in unreached} == {"baseline", "code-memory-only"}
    assert sum(1 for line in unreached if line["arm"] == "baseline") == 4
    cells = {cell["arm"]: cell for cell in run["cells"]}
    for line in unreached:
        assert line["attempts"] == []
        assert line["reason_text"] == cells[line["arm"]]["stream_stop"]
        assert line["reason_text"].startswith("Stopped after task-")
    assert cells["baseline"]["stream_stop"].startswith("Stopped after task-16 failed")
    assert cells["code-memory-only"]["stream_stop"].startswith("Stopped after task-2 failed")

    summary = {cell["arm"]: cell for cell in run["summary"]}
    baseline, code_memory = summary["baseline"], summary["code-memory-only"]
    assert (baseline["n_reached"], baseline["n_unreached"], baseline["n_valid"],
            baseline["n_trials_total_known"]) == (17, 4, 17, 21)
    assert (code_memory["n_reached"], code_memory["n_unreached"], code_memory["n_valid"],
            code_memory["n_trials_total_known"]) == (3, 18, 3, 21)
    assert baseline["total_known_usd"]["agent"] == pytest.approx(0.356977348, abs=5e-9)
    assert code_memory["total_known_usd"]["agent"] == pytest.approx(0.052192064, abs=5e-9)
    assert code_memory["total_known_usd"]["proposer"] == pytest.approx(0.008538496, abs=5e-9)
    assert code_memory["proposer"] == {"ticks": 7, "ticks_on_unreached": 6,
                                     "paid_usd": pytest.approx(0.062991276, abs=5e-9),
                                     "unattributed_usd": pytest.approx(0.054452780,
                                                                       abs=5e-9)}
    # The sentence the report quotes: 86.4 % of what the proposer was paid is unattributed.
    share = code_memory["proposer"]["unattributed_usd"] / code_memory["proposer"]["paid_usd"]
    assert round(share * 100, 1) == 86.4
    # The reference run has nothing to attribute: every tick landed on a reached task.
    replay_code_memory = {cell["arm"]: cell for cell in committed[0][REPLAY]["summary"]}[
        "code-memory-only"]
    assert replay_code_memory["proposer"] == {"ticks": 4, "ticks_on_unreached": 0,
                                            "paid_usd": pytest.approx(0.006829084,
                                                                      abs=5e-9),
                                            "unattributed_usd": 0.0}


def test_the_committed_manifest_pins_the_gate_with_one_reply_shape(committed):
    """AC3's figures, and the shape of the four paid replies: one, not four.

    All four replies are the same 31-character empty answer, so `reply_sha256` holds ONE
    digest four times. A table that read it as four distinct replies would be wrong about
    the only thing the gate statement rests on.
    """
    run = committed[0][REPLAY]
    ledger = run["ledger"]
    assert ledger["ticks"] == 4
    assert [reply["instance"] for reply in ledger["replies"]] == [
        "task-3", "task-8", "task-13", "task-18"]
    assert ledger["reply_summary"] == {"ticks": 4, "distinct_digests": 1, "min_chars": 31,
                                       "max_chars": 31, "candidates_total": 0}
    assert len({reply["reply_sha256"] for reply in ledger["replies"]}) == 1
    assert ledger["cost_usd"] == pytest.approx(0.006829084, abs=5e-9)

    code_memory = next(cell for cell in run["cells"] if cell["arm"] == "code-memory-only")
    assert code_memory["ledger"]["per_task_totals"]["proposals"] == 0
    assert code_memory["ledger"]["per_task_totals"]["admitted"] == 0
    assert code_memory["ledger"]["per_task_totals"]["refusals"] == {}
    assert code_memory["state"]["counters"]["facts"] == 0
    assert code_memory["state"]["counters"]["digest_sessions"] == 0
    assert code_memory["state"]["counters"]["opt_tokens"] == pytest.approx(22763.613333,
                                                                        abs=1e-5)
    assert code_memory["delivery"] == {"after_tool_calls": 388, "injected_chars": 0,
                                     "cards_injected": 0, "channel_installed": 21}
    # The diagnostic run's proposer did return candidates -- 24 of them, on 6 of 7 ticks.
    assert committed[0][DIAGNOSTIC]["ledger"]["reply_summary"]["candidates_total"] == 24


def test_the_committed_manifest_holds_no_forbidden_run_data(committed):
    """AC4, mechanically: references and counters only, and nothing a home directory names.

    A trace, a prompt or a model reply inlined here would be a long string, and the field
    names that carry them are named explicitly. Absolute paths are refused outright: the
    repository has committed them before, and this artifact does not.
    """
    text = COMMITTED.read_text(encoding="utf-8")
    _runs, manifest = committed
    assert "/Users/" not in text and "/home/" not in text and "/private/" not in text
    assert not text.startswith("/")
    for key in FORBIDDEN_KEYS:
        assert not any(path.endswith("." + key) for path, _ in _walk(manifest)), key
    long_values = [(path, len(value)) for path, value in _walk(manifest)
                   if isinstance(value, str) and len(value) > LONGEST_STRING]
    assert long_values == [], long_values
    for path, value in _walk(manifest):
        if isinstance(value, str) and path.endswith(".path"):
            assert not value.startswith("/"), (path, value)
