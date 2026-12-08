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

MODEL = "deepseek-v4-1-flash-1017"
RATES = {"input": 0.3, "cache_read": 0.007, "output": 1.2}
SESSION_ID = "b988997b-0000-4000-8000-000000000001"


def _usage(total_input, cached, output, steps):
    """One native-session `usage` block: Vibe's input is fresh PLUS cached."""
    return {"input_tokens": total_input + cached, "cached_input_tokens": cached,
            "output_tokens": output, "cache_write_tokens": 0, "_steps": steps}


def _journal(session_dir, usage):
    """The journal lines `trace.vibe.usage` sums into a COMPLETE reading."""
    session_dir = Path(session_dir)
    (session_dir / "journal").mkdir(parents=True, exist_ok=True)
    (session_dir / "meta.json").write_text(
        json.dumps({"config": {"model_name": MODEL}}), encoding="utf-8")
    (session_dir / "listing-summary.json").write_text(json.dumps(
        {"entry": {"session": {"tokenUsage": {
            "inputTokens": usage["input_tokens"],
            "outputTokens": usage["output_tokens"],
            "cachedInputTokens": usage["cached_input_tokens"]}}}}), encoding="utf-8")
    lines = []
    for n in range(usage["_steps"]):
        aid = f"a{n}"
        # The counted tokens are the FIRST step's; the rest are free, which is what a
        # two-step session with one counted completion means here.
        step = usage if n == 0 else {"input_tokens": 0, "output_tokens": 0,
                                     "cached_input_tokens": 0, "cache_write_tokens": 0}
        lines.append({"type": "action_intent",
                      "payload": {"kind": "completion", "action_id": aid}})
        lines.append({"type": "action_result",
                      "payload": {"action_id": aid, "result": {
                          "type": "completion_succeeded",
                          "result": {"usage": {k: step[k] for k in
                                               ("input_tokens", "output_tokens",
                                                "cached_input_tokens",
                                                "cache_write_tokens")}}}}})
    with open(session_dir / "journal" / "0000000000000001.jsonl", "w",
              encoding="utf-8") as fh:
        for row in lines:
            fh.write(json.dumps(row) + "\n")


def _price(usage):
    """The tariff applied to one usage block, as a literal the test can predict."""
    fresh = usage["input_tokens"] - usage["cached_input_tokens"]
    return (fresh * RATES["input"] + usage["cached_input_tokens"] * RATES["cache_read"]
            + usage["output_tokens"] * RATES["output"]) / 1e6


def _export(attempt_dir, name, usage):
    """One `vibe-export-<suffix>/`: the native export and the session copy beside it."""
    export = Path(attempt_dir) / name
    export.mkdir(parents=True, exist_ok=True)
    fresh = usage["input_tokens"] - usage["cached_input_tokens"]
    (export / "export.json").write_text(json.dumps({
        "session_id": SESSION_ID,
        "usage": {"input_tokens": usage["input_tokens"],
                  "cached_input_tokens": usage["cached_input_tokens"],
                  "output_tokens": usage["output_tokens"],
                  "total_tokens": usage["input_tokens"] + usage["output_tokens"]},
        "cost_usd": _price(usage),
        "outcome": "finished", "steps": usage["_steps"],
        # A real export carries the whole Vibe config here; the writer must not copy it.
        "config": {"providers": {"te-mistral": {"api_key_env_var": "MISTRAL_API_KEY"}}},
    }), encoding="utf-8")
    _journal(export / "session", usage)
    return export


def _row(attempt_dir, instance, usage, *, arm, knowledge=None, **extra):
    """A `row.json` priced from its own tariff, as the runner writes it."""
    fresh = usage["input_tokens"] - usage["cached_input_tokens"]
    row = {
        "instance": instance, "repo": "calculator", "seed": 0, "domain": "webbench",
        "agent": "vibe", "arm": arm, "model": MODEL, "effort": "high",
        "cli_version": "vibe 3.2.1", "resolved": True, "resolved_p1": True,
        "resolved_p2": True, "webbench_attempts": 1,
        "webbench_attempt_results": [True],
        "is_error": False, "usage_incomplete": False, "usage_incomplete_reason": None,
        "num_turns": usage["_steps"], "n_api_calls": usage["_steps"],
        "input_tokens": fresh, "cache_read_input_tokens": usage["cached_input_tokens"],
        "cache_creation_input_tokens": usage["cache_write_tokens"],
        "output_tokens": usage["output_tokens"],
        "tokens_total": usage["input_tokens"] + usage["output_tokens"],
        "tokens_source": "vibe_export", "cost_usd_vendor": None,
        "optimizer_tokens": 0, "wall_s": 12.5, "run_dir": str(attempt_dir),
        "api_cost_estimate": {"usd": _price(usage),
                              "basis": "mistral_standard_api_reference",
                              "model": MODEL, "rates_per_million": dict(RATES),
                              "source": "https://docs.mistral.ai/inference/pricing",
                              "verified_on": "2026-12-06"},
    }
    if knowledge is not None:
        row["knowledge_attempts"] = knowledge
    row.update(extra)
    return row


def _attempt_dir(tree, arm, stamp, slot, instance):
    return Path(tree) / arm / "calculator_s0" / (
        f"{stamp}__{slot:03d}__vibe__{instance}__{arm}__s0__standalone")


def _sum_usages(usages):
    """The row's usage: the sum of its attempts' exports, as the harness writes it."""
    return _usage(sum(u["input_tokens"] - u["cached_input_tokens"] for u in usages),
                  sum(u["cached_input_tokens"] for u in usages),
                  sum(u["output_tokens"] for u in usages),
                  sum(u["_steps"] for u in usages))


def _write_attempt(tree, arm, stamp, slot, instance, usages, knowledge=False,
                   root_present=False, **extra):
    """One attempt directory: its row, one export per model attempt, its transcripts."""
    attempt = _attempt_dir(tree, arm, stamp, slot, instance)
    attempt.mkdir(parents=True, exist_ok=True)
    (attempt / "transcript.jsonl").write_text('{"type": "user"}\n', encoding="utf-8")
    observed = None
    for n, usage in enumerate(usages):
        export = _export(attempt, f"vibe-export-{'abcd' if n == 0 else 'efgh'}", usage)
        observed = observed or (export / "session")
    attested = None
    if knowledge:
        root = attempt / "ws-attempt1"
        if root_present:
            root.mkdir(parents=True, exist_ok=True)
        (attempt / "transcript-attempt1.jsonl").write_text('{"type": "user"}\n',
                                                          encoding="utf-8")
        attested = {"attested": True, "series": "calculator--c71ee411", "task": instance,
                    "executed": 1,
                    "attempts": [{"id": f"{instance}#attempt1", "index": 1,
                                  "root": str(root),
                                  "transcript": "transcript-attempt1.jsonl",
                                  "captures": False}]}
        extra.setdefault("knowledge_workspace", str(root))
        extra.setdefault("knowledge_config", {"enabled": True, "max_cards": 4,
                                              "max_tokens": 300, "propose_every": 1})
        extra.setdefault("knowledge_channel_installed", True)
        extra.setdefault("knowledge_after_tool_calls", 3)
        extra.setdefault("knowledge_injected_chars", 0)
        if observed is not None:
            extra.setdefault("knowledge_observed_transcript", str(observed))
    row = _row(attempt, instance, _sum_usages(usages), arm=arm, knowledge=attested,
               **extra)
    (attempt / "row.json").write_text(json.dumps(row), encoding="utf-8")
    return attempt


def _stream(tree, arm, entries):
    """The cell's append-only stream file: one line per task, cumulative counters."""
    cell = Path(tree) / arm / "calculator_s0"
    (cell / "_streams").mkdir(parents=True, exist_ok=True)
    with open(cell / "_streams" / "calculator__standalone__stream.jsonl", "w",
              encoding="utf-8") as fh:
        for entry in entries:
            fh.write(json.dumps(entry) + "\n")


@pytest.fixture()
def tree(tmp_path):
    """A five-line cell covering every attachment state the taxonomy names.

    * baseline task-1 -- two exports, no per-attempt attestation;
    * baseline task-2 -- UNREACHED: the stream stopped, nothing ever ran;
    * knowledge-only task-1 -- attested, trace and transcript present, root released;
    * knowledge-only task-2 -- attested, root still on disk: fully attached;
    * knowledge-only task-3 -- attested but no export at all: trace absent.
    """
    tree = tmp_path / "vibe_webbench"
    usage = _usage(100, 1000, 200, 2)
    # Two model attempts on one task: 0.000277 + 0.0001385 USD, i.e. 0.0004155 for the row.
    _write_attempt(tree, "baseline", "20261206T010000Z", 1, "task-1",
                   [usage, _usage(50, 500, 100, 1)])
    unreached = _attempt_dir(tree, "baseline", "20261206T020000Z", 2, "task-2")
    unreached.mkdir(parents=True, exist_ok=True)
    (unreached / "row.json").write_text(json.dumps({
        "instance": "task-2", "repo": "calculator", "seed": 0, "agent": "vibe",
        "arm": "baseline", "model": MODEL, "resolved": False, "stream_broken": True,
        "unreached": True, "resolved_p1": None, "resolved_p2": None,
        "webbench_attempts": 0, "webbench_attempt_results": [], "run_dir": str(unreached),
        "tokens_total": 0, "input_tokens": 0, "output_tokens": 0,
        "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0,
        "optimizer_tokens": 0, "wall_s": 0.0,
    }), encoding="utf-8")
    _write_attempt(tree, "knowledge-only", "20261206T010000Z", 1, "task-1", [usage],
                   knowledge=True, root_present=False)
    _write_attempt(tree, "knowledge-only", "20261206T020000Z", 2, "task-2", [usage],
                   knowledge=True, root_present=True)
    _write_attempt(tree, "knowledge-only", "20261206T030000Z", 3, "task-3", [],
                   knowledge=True, root_present=False)
    ledger = {"per_task": {"proposals": 0, "admitted": 0, "refusals": {}, "cards": 0,
                           "injected_tokens": 0, "proposer_tokens": 0.0},
              "cumulative": {"proposals": 0, "admitted": 0, "refusals": {}, "cards": 0,
                             "injected_tokens": 0, "proposer_tokens": 0.0},
              "cumulative_base": "series"}
    _stream(tree, "baseline", [
        {"instance": "task-1", "resolved": True, "tokens_total": 1300},
        {"instance": "task-2", "resolved": False, "tokens_total": 0}])
    _stream(tree, "knowledge-only", [
        {"instance": name, "resolved": True, "tokens_total": 1300,
         "knowledge": {"series": "calculator--c71ee411", "host": "vibe", "facts": 0,
                       "injectable": 0, "stale_facts": 0, "after_tool_calls": 3,
                       "cards_injected": 0, "proposer_tokens": 0.0, "ledger": ledger}}
        for name in ("task-1", "task-2", "task-3")])
    state = (Path(tree) / "knowledge-only" / "calculator_s0" / "knowledge_state")
    state.mkdir(parents=True, exist_ok=True)
    (state / "calculator--c71ee411.json").write_text(json.dumps({
        "repo": "calculator--c71ee411", "now": 3, "last_propose": 0, "opt_tokens": 0.0,
        "extractors": {}, "facts": {}, "forgotten": {}, "raw_cmds": [], "window": [],
        "digest": {"sessions": []}}), encoding="utf-8")
    envelope = Path(tree).parent
    (envelope / "logs").mkdir(parents=True, exist_ok=True)
    (envelope / "run_manifest.json").write_text(json.dumps({
        "model": MODEL, "provider": "mistral", "backend": "mistral",
        "vibe_version": "3.2.1",
        "source_code": {"head": "c5c2e01f11234843e71e331b4b0b4509cece7695",
                        "worktree_sha256": "8563a6285862a53c349e40be5936b48b47485959717ab8f3ba59303699c26aae"},
        "webbench_revision": "7b31ca2b786eef120dd49ce63dd03d0c0006046d",
        "campaign": {"project": "calculator", "tasks_per_arm": 21,
                     "arms": ["baseline", "knowledge-only"], "seed": 0},
        "pricing": {"basis": "Mistral global Standard API reference estimate",
                    "source": "https://docs.mistral.ai/inference/pricing",
                    "verified_on": "2026-12-06"},
    }), encoding="utf-8")
    with open(envelope / "logs" / "optimizer_calls.jsonl", "w", encoding="utf-8") as fh:
        for name in ("task-1", "task-2", "task-3"):
            fh.write(json.dumps({
                "instance_id": name, "arm": "knowledge-only", "model": MODEL,
                "kind": None, "response_chars": 31,
                "response": '{"extractors": [], "facts": []}',
                "usage": {"api_cost_estimate": {"usd": 0.0003}}}) + "\n")
    return tree


def test_a_cell_becomes_a_schema_versioned_manifest_with_one_line_per_row(tree):
    """Five rows on disk, five lines in the document, each naming where it came from."""
    manifest = corpus_manifest.build(tree)
    assert manifest["schema"] == "vibe-corpus-manifest/1"
    assert [line["source_path"] for line in manifest["lines"]] == [
        "baseline/calculator_s0/20261206T010000Z__001__vibe__task-1__baseline__s0__standalone/row.json",
        "baseline/calculator_s0/20261206T020000Z__002__vibe__task-2__baseline__s0__standalone/row.json",
        "knowledge-only/calculator_s0/20261206T010000Z__001__vibe__task-1__knowledge-only__s0__standalone/row.json",
        "knowledge-only/calculator_s0/20261206T020000Z__002__vibe__task-2__knowledge-only__s0__standalone/row.json",
        "knowledge-only/calculator_s0/20261206T030000Z__003__vibe__task-3__knowledge-only__s0__standalone/row.json",
    ]
    assert [(line["arm"], line["instance"]) for line in manifest["lines"]] == [
        ("baseline", "task-1"), ("baseline", "task-2"),
        ("knowledge-only", "task-1"), ("knowledge-only", "task-2"),
        ("knowledge-only", "task-3")]


def test_every_attempt_is_either_attached_or_listed_with_its_reason(tree):
    """The four reasons are distinct, and only `reason: null` means fully verifiable.

    This is AC1's second sentence: an attempt that cannot be attached is not dropped and
    not called "missing" -- it is listed with the one reason that describes it.
    """
    manifest = corpus_manifest.build(tree)
    lines = {(line["arm"], line["instance"]): line for line in manifest["lines"]}

    # The stream stopped before task-2 of the baseline arm: nothing ran, nothing is claimed.
    stopped = lines[("baseline", "task-2")]
    assert stopped["attempts"] == []
    assert stopped["reason"] == "unreached"

    # Baseline installs no Knowledge channel, so nothing attests an attempt: two exports,
    # two unattributed attempts, each still pointing at the export it might have been.
    baseline = lines[("baseline", "task-1")]
    assert len(baseline["attempts"]) == 2
    assert {a["reason"] for a in baseline["attempts"]} == {"no-attempt-attestation"}
    assert {a["attested"] for a in baseline["attempts"]} == {False}
    assert all(a["native_export"] and a["native_trace"] for a in baseline["attempts"])

    # Attested, traced, transcript kept -- but the workspace was released after the run.
    released = lines[("knowledge-only", "task-1")]["attempts"]
    assert [(a["id"], a["reason"]) for a in released] == [
        ("task-1#attempt1", "root-released")]
    assert released[0]["root"]["present"] is False

    # Attested AND the workspace is still on disk: the only reason value that is null.
    attached = lines[("knowledge-only", "task-2")]["attempts"]
    assert [(a["id"], a["reason"], a["attested"]) for a in attached] == [
        ("task-2#attempt1", None, True)]
    assert attached[0]["root"]["present"] is True

    # Attested and named, but the run left no native session behind.
    absent = lines[("knowledge-only", "task-3")]["attempts"]
    assert [(a["id"], a["reason"], a["native_trace"], a["native_export"])
            for a in absent] == [("task-3#attempt1", "trace-absent", None, None)]

    for line in manifest["lines"]:
        assert line["reason"] in corpus_manifest.REASONS + (None,), line["reason"]
        for attempt in line["attempts"]:
            assert attempt["reason"] in corpus_manifest.REASONS + (None,)


def test_the_manifest_names_traces_by_relative_path_and_pins_them_by_sha256(tree):
    """AC4 in one assertion: a reader can verify a trace it is not given, and no home
    directory leaks into the versioned file."""
    manifest = corpus_manifest.build(tree)
    line = next(l for l in manifest["lines"]
                if l["arm"] == "knowledge-only" and l["instance"] == "task-2")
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
    text = corpus_manifest.render(manifest)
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
    manifest = corpus_manifest.build(tree)
    envelope = manifest["envelope"]
    assert envelope["model"] == MODEL
    assert envelope["vibe_version"] == "3.2.1"
    assert envelope["source_code"]["head"] == "c5c2e01f11234843e71e331b4b0b4509cece7695"
    assert envelope["webbench_revision"] == "7b31ca2b786eef120dd49ce63dd03d0c0006046d"
    assert envelope["pricing"]["verified_on"] == "2026-12-06"

    cells = {c["arm"]: c for c in manifest["cells"]}
    assert set(cells) == {"baseline", "knowledge-only"}
    assert cells["baseline"]["series"] is None
    assert cells["baseline"]["knowledge_config"] is None
    knowledge = cells["knowledge-only"]
    assert knowledge["series"] == "calculator--c71ee411"
    assert knowledge["knowledge_config"]["propose_every"] == 1
    assert knowledge["state"]["path"] == (
        "knowledge-only/calculator_s0/knowledge_state/calculator--c71ee411.json")
    assert knowledge["stream"]["lines"] == 3

    # The gate, as the stream's ledger states it: per-task shares that add up to the
    # cumulative final value, which must never be summed line by line.
    ledger = knowledge["ledger"]
    assert ledger["per_task_totals"] == {"proposals": 0, "admitted": 0, "refusals": {},
                                        "cards": 0, "injected_tokens": 0,
                                        "proposer_tokens": 0.0}
    assert ledger["cumulative_final"] == ledger["per_task_totals"]
    assert knowledge["delivery"] == {"after_tool_calls": 3, "injected_chars": 0,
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


def test_two_runs_of_the_same_tree_render_identical_bytes(tree, tmp_path):
    """The acceptance check: the committed manifest is a regeneration, byte for byte."""
    first = tmp_path / "a" / "manifest.json"
    second = tmp_path / "b" / "manifest.json"
    corpus_manifest.write(corpus_manifest.build(tree), str(first))
    corpus_manifest.write(corpus_manifest.build(tree), str(second))
    assert first.read_bytes() == second.read_bytes()
    # ...and the CLI is that same writer: no other path may produce the versioned file.
    cli = tmp_path / "c" / "manifest.json"
    old = sys.argv
    sys.argv = ["manifest_vibe_corpus.py", "--tree", str(tree), "--out", str(cli)]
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
    """Two exports under one row, one under each Knowledge task: three sources, one price.

    The figures are the synthetic session's, priced by hand: 0.000277 + 0.0001385 for the
    two-attempt baseline task, 0.000277 for each single-attempt Knowledge task.
    """
    manifest = corpus_manifest.build(tree)
    report = native_export_check.reconcile(manifest, str(tree))
    totals = report["totals"]
    assert totals["exports"] == 4
    assert totals["journal_complete"] == 4
    assert totals["row_usd"] == pytest.approx(0.0004155 + 0.000277 + 0.000277)
    assert totals["export_usd"] == pytest.approx(0.0009695)
    assert totals["journal_usd"] == pytest.approx(0.0009695)
    assert totals["lines"] == 5
    assert totals["lines_without_export"] == 2          # the unreached one and task-3

    for line in report["lines"]:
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
    manifest = corpus_manifest.build(tree)
    line = next(l for l in manifest["lines"]
                if l["arm"] == "baseline" and l["instance"] == "task-1")
    path = tree / line["attempts"][0]["native_export"]["path"]
    data = json.loads(path.read_text(encoding="utf-8"))
    data["usage"]["output_tokens"] += 1
    path.write_text(json.dumps(data), encoding="utf-8")

    report = native_export_check.reconcile(manifest, str(tree))
    checked = next(l for l in report["lines"] if l["source_path"] == line["source_path"])
    assert checked["verdicts"]["export_hashes_match"] is False
    assert checked["verdicts"]["row_usage_matches_exports"] is False


def test_an_incomplete_native_journal_is_named_and_not_priced(tree):
    """Vibe's journal can be cut mid-session (the task timed out): `usage()` then returns
    `partial`, and an estimate on incomplete counters would be an invented figure."""
    manifest = corpus_manifest.build(tree)
    line = next(l for l in manifest["lines"]
                if l["arm"] == "knowledge-only" and l["instance"] == "task-2")
    session = tree / line["attempts"][0]["native_trace"]["path"]
    journal = sorted((session / "journal").iterdir())[0]
    kept = [l for l in journal.read_text(encoding="utf-8").splitlines()
            if '"action_result"' not in l]
    journal.write_text("\n".join(kept) + "\n", encoding="utf-8")

    report = native_export_check.reconcile(manifest, str(tree))
    checked = next(l for l in report["lines"] if l["source_path"] == line["source_path"])
    assert checked["journal_status"] == {"complete": 0, "partial": 1, "absent": 0}
    assert checked["verdicts"]["journal_matches_exports"] is None
    assert report["totals"]["journal_complete"] == 3
    assert report["totals"]["journal_usd"] == pytest.approx(0.0009695 - 0.000277)


# --- the versioned artifact ------------------------------------------------------------
# Everything above builds a manifest in a temp dir. These assertions are about the one the
# repository COMMITS, and they run with no corpus on disk: they are the guard that the
# versioned file exists, describes the December 6 2026 replay, reconciles to the published
# figures, and holds no run data.

COMMITTED = (_EXPERIMENTS.parent / "docs" / "benchmark" / "vibe-20261206"
             / "manifest.json")
FORBIDDEN_KEYS = {"prompt", "prompt_head", "prompt_tail", "response", "text", "content",
                  "messages", "tool_result", "config", "stdout", "stderr"}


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


def test_the_committed_manifest_describes_the_december_six_cell():
    """42 rows, two arms of 21 tasks, one Vibe model, and the campaign's identity."""
    manifest = json.loads(COMMITTED.read_text(encoding="utf-8"))
    assert manifest["schema"] == corpus_manifest.SCHEMA
    assert len(manifest["lines"]) == 42
    assert {line["arm"] for line in manifest["lines"]} == {"baseline", "knowledge-only"}
    assert {line["verdicts"]["resolved"] for line in manifest["lines"]} == {True}
    assert manifest["envelope"]["model"] == MODEL
    assert manifest["envelope"]["vibe_version"] == "3.2.1"
    assert manifest["envelope"]["source_code"]["head"].startswith("c5c2e01")
    assert manifest["envelope"]["webbench_revision"].startswith("7b31ca2")
    assert [cell["arm"] for cell in manifest["cells"]] == ["baseline", "knowledge-only"]


def test_the_committed_manifest_reconciles_to_the_published_dollars():
    """The two cost bases the report publishes, summed from the lines' own cost fields.

    A manifest that cannot reproduce 0.477627 / 0.478813 / 0.006829 / 0.485642 is not an
    attestation of this campaign. These are the published literals of
    `test_vibe_row_reconciliation.py`, not numbers recomputed here.
    """
    manifest = json.loads(COMMITTED.read_text(encoding="utf-8"))
    agent = {}
    proposer = {}
    for line in manifest["lines"]:
        agent[line["arm"]] = agent.get(line["arm"], 0.0) + line["cost"]["agent_usd"]
        proposer[line["arm"]] = (proposer.get(line["arm"], 0.0)
                                 + line["cost"]["proposer_usd"])
    assert agent["baseline"] == pytest.approx(0.477627, abs=5e-7)
    assert agent["knowledge-only"] == pytest.approx(0.478813, abs=5e-7)
    assert proposer["baseline"] == 0.0
    assert proposer["knowledge-only"] == pytest.approx(0.006829, abs=5e-7)
    assert (agent["knowledge-only"] + proposer["knowledge-only"]
            == pytest.approx(0.485642, abs=5e-7))
    assert sum(agent.values()) + sum(proposer.values()) == pytest.approx(0.963269, abs=5e-7)


def test_the_committed_manifest_attaches_every_attempt_and_names_what_is_missing():
    """57 attempts on disk, every one of them linked to a native trace it hashes.

    None of them is fully verifiable, and the manifest says which of the two reasons
    applies rather than calling them all "missing": 29 baseline attempts have no
    per-attempt attestation, and the 28 attested ones lost the workspace they were proved
    against.
    """
    manifest = json.loads(COMMITTED.read_text(encoding="utf-8"))
    attempts = [a for line in manifest["lines"] for a in line["attempts"]]
    assert len(attempts) == 57
    assert all(a["native_trace"] and a["native_export"] for a in attempts)
    assert sum(1 for a in attempts if a["reason"] is None) == 0
    reasons = {}
    for attempt in attempts:
        reasons[attempt["reason"]] = reasons.get(attempt["reason"], 0) + 1
    assert reasons == {"no-attempt-attestation": 29, "root-released": 28}
    assert all(a["attribution"] in ("recorded", "mtime-order") for a in attempts)
    assert sum(1 for a in attempts if a["attribution"] == "recorded") == 21
    # No line was unreached and none was superseded: this cell ran the whole stream once.
    assert {line["reason"] for line in manifest["lines"]} == {
        "no-attempt-attestation", "root-released"}


def test_the_committed_manifest_holds_no_forbidden_run_data():
    """AC4, mechanically: references and counters only, and nothing a home directory names.

    A trace, a prompt or a model reply inlined here would be a long string, and the field
    names that carry them are named explicitly. Absolute paths are refused outright: the
    repository has committed them before, and this artifact does not.
    """
    text = COMMITTED.read_text(encoding="utf-8")
    manifest = json.loads(text)
    assert "/Users/" not in text and "/home/" not in text and "/private/" not in text
    assert not text.startswith("/")
    for key in FORBIDDEN_KEYS:
        assert not any(path.endswith("." + key) for path, _ in _walk(manifest)), key
    long_values = [(path, len(value)) for path, value in _walk(manifest)
                   if isinstance(value, str) and len(value) > 160]
    assert long_values == [], long_values
    for path, value in _walk(manifest):
        if isinstance(value, str) and path.endswith(".path"):
            assert not value.startswith("/"), (path, value)
