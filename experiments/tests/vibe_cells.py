"""Synthetic Vibe results cells, built in a temp dir: the corpus tests' shared fixtures.

CI has no `experiments/results/`, and a test that needs the 220 MB December 6 corpus is a
broken test, so every assertion about the manifest is made on a tree built here. Two cells
are offered, because the manifest attests two kinds of run:

  * `december_cell()` -- a five-line replay whose rows cover every attachment state the
    taxonomy names (attached, `no-attempt-attestation`, `root-released`, `trace-absent`);
  * `diagnostic_cell()` -- a stream that STOPPED: one unattested attempt, two unreached
    rows, and the reason the run recorded for them in its own `run_manifest.json`.

The prices are hand-computable literals, not values read back from the code under test: a
session of two completion steps carrying 100+1000 input, 200 output and 50+500 input, 100
output tokens at 0.30 / 0.007 / 1.20 USD per million is 0.000277 and 0.0001385 USD.
"""
import json
from pathlib import Path

MODEL = "deepseek-v4-1-flash-1017"
RATES = {"input": 0.3, "cache_read": 0.007, "output": 1.2}
SESSION_ID = "b988997b-0000-4000-8000-000000000001"

# How a results tree RECORDED BEFORE the rename spells what this fixture writes (spec #189).
# Listed here by hand, never imported from the reader that has to accept them: a spelling the
# reader forgets must fail the test that uses this, not travel with it.
FORMER_SPELLING = (
    ("code_memory_attempts", "knowledge_attempts"),
    ("code_memory_config", "knowledge_config"),
    ("code_memory_channel_installed", "knowledge_channel_installed"),
    ("code_memory_after_tool_calls", "knowledge_after_tool_calls"),
    ("code_memory_injected_chars", "knowledge_injected_chars"),
    ("code_memory_workspace", "knowledge_workspace"),
    ("code_memory_observed_transcript", "knowledge_observed_transcript"),
    # The block a stream line carries its ledger under, and the stock's directory.
    ("code_memory", "knowledge"),
    ("code_memory_state", "knowledge_state"),
)

# What each synthetic run says about itself: the ids the manifest must carry, and the
# sentence it must quote for a stream that stopped before the last task.
REPLAY_ID = "replay-20261206"
DIAGNOSTIC_ID = "vibe-full-20261206"
DIAGNOSTIC_STOP = "Stopped after task-1 failed both attempts; task-2 was never reached."
REPLAY_STOP = "Stopped after task-1 failed; task-2 was never attempted."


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


def price(usage):
    """The tariff applied to one usage block, as a literal the tests can predict."""
    fresh = usage["input_tokens"] - usage["cached_input_tokens"]
    return (fresh * RATES["input"] + usage["cached_input_tokens"] * RATES["cache_read"]
            + usage["output_tokens"] * RATES["output"]) / 1e6


def _export(attempt_dir, name, usage):
    """One `vibe-export-<suffix>/`: the native export and the session copy beside it."""
    export = Path(attempt_dir) / name
    export.mkdir(parents=True, exist_ok=True)
    (export / "export.json").write_text(json.dumps({
        "session_id": SESSION_ID,
        "usage": {"input_tokens": usage["input_tokens"],
                  "cached_input_tokens": usage["cached_input_tokens"],
                  "output_tokens": usage["output_tokens"],
                  "total_tokens": usage["input_tokens"] + usage["output_tokens"]},
        "cost_usd": price(usage),
        "outcome": "finished", "steps": usage["_steps"],
        # A real export carries the whole Vibe config here; the writer must not copy it.
        "config": {"providers": {"te-mistral": {"api_key_env_var": "MISTRAL_API_KEY"}}},
    }), encoding="utf-8")
    _journal(export / "session", usage)
    return export


def _row(attempt_dir, instance, usage, *, arm, code_memory=None, **extra):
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
        "api_cost_estimate": {"usd": price(usage),
                              "basis": "mistral_standard_api_reference",
                              "model": MODEL, "rates_per_million": dict(RATES),
                              "source": "https://docs.mistral.ai/inference/pricing",
                              "verified_on": "2026-12-06"},
    }
    if code_memory is not None:
        row["code_memory_attempts"] = code_memory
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


def _write_attempt(tree, arm, stamp, slot, instance, usages, code_memory=False,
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
    if code_memory:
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
        extra.setdefault("code_memory_workspace", str(root))
        extra.setdefault("code_memory_config", {"enabled": True, "max_cards": 4,
                                              "max_tokens": 300, "propose_every": 1})
        extra.setdefault("code_memory_channel_installed", True)
        extra.setdefault("code_memory_after_tool_calls", 3)
        extra.setdefault("code_memory_injected_chars", 0)
        if observed is not None:
            extra.setdefault("code_memory_observed_transcript", str(observed))
    row = _row(attempt, instance, _sum_usages(usages), arm=arm, code_memory=attested,
               **extra)
    (attempt / "row.json").write_text(json.dumps(row), encoding="utf-8")
    return attempt


def _unreached(tree, arm, stamp, slot, instance):
    """One row the evaluator never ran: no verdict, no attempt, no cost, and the flag."""
    attempt = _attempt_dir(tree, arm, stamp, slot, instance)
    attempt.mkdir(parents=True, exist_ok=True)
    (attempt / "row.json").write_text(json.dumps({
        "instance": instance, "repo": "calculator", "seed": 0, "agent": "vibe",
        "arm": arm, "model": MODEL, "resolved": False, "stream_broken": True,
        "unreached": True, "resolved_p1": None, "resolved_p2": None,
        "webbench_attempts": 0, "webbench_attempt_results": [], "run_dir": str(attempt),
        "tokens_total": 0, "input_tokens": 0, "output_tokens": 0,
        "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0,
        "optimizer_tokens": 0, "wall_s": 0.0,
    }), encoding="utf-8")
    return attempt


def _stream(tree, arm, entries):
    """The cell's append-only stream file: one line per task, cumulative where it counts."""
    path = Path(tree) / arm / "calculator_s0" / "_streams" / (
        "calculator__standalone__stream.jsonl")
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        for entry in entries:
            fh.write(json.dumps(entry) + "\n")
    return path


def _code_memory(totals):
    """A stream line's `code_memory` block, with a per-task ledger that adds to the total."""
    return {"series": "calculator--c71ee411", "host": "vibe", "facts": 0,
            "injectable": 0, "stale_facts": 0, "after_tool_calls": 3,
            "cards_injected": 0, "proposer_tokens": 0.0,
            "ledger": {"per_task": totals, "cumulative": totals,
                       "cumulative_base": "series"}}


def _envelope(tree, *, campaign, stop=None, optimizer_tasks=()):
    """The run's own `run_manifest.json` and its proposer log, one envelope above the cell."""
    envelope = Path(tree).parent
    (envelope / "logs").mkdir(parents=True, exist_ok=True)
    results = {"note": "Synthetic: no model called, no socket opened."}
    if stop:
        results["stream_stop_details"] = stop
    (envelope / "run_manifest.json").write_text(json.dumps({
        "model": MODEL, "provider": "mistral", "backend": "mistral",
        "vibe_version": "3.2.1",
        "source_code": {"head": "c5c2e01f11234843e71e331b4b0b4509cece7695",
                        "worktree_sha256": "8563a6285862a53c349e40be5936b48b47485959717ab8f3ba59303699c26aae"},
        "webbench_revision": "7b31ca2b786eef120dd49ce63dd03d0c0006046d",
        "campaign": campaign,
        "pricing": {"basis": "Mistral global Standard API reference estimate",
                    "source": "https://docs.mistral.ai/inference/pricing",
                    "verified_on": "2026-12-06"},
        "results": results,
    }), encoding="utf-8")
    with open(envelope / "logs" / "optimizer_calls.jsonl", "w", encoding="utf-8") as fh:
        for name in optimizer_tasks:
            fh.write(json.dumps({
                "instance_id": name, "arm": "code-memory-only", "model": MODEL,
                "kind": None, "response_chars": 31,
                "response": '{"extractors": [], "facts": []}',
                "usage": {"api_cost_estimate": {"usd": 0.0003}}}) + "\n")
    return envelope


def december_cell(tmp_path, name="vibe_webbench"):
    """A five-line cell covering every attachment state the taxonomy names.

    * baseline task-1 -- two exports, no per-attempt attestation;
    * baseline task-2 -- UNREACHED: the stream stopped, nothing ever ran;
    * code-memory-only task-1 -- attested, trace and transcript present, root released;
    * code-memory-only task-2 -- attested, root still on disk: fully attached;
    * code-memory-only task-3 -- attested but no export at all: trace absent.
    """
    tree = Path(tmp_path) / name
    usage = _usage(100, 1000, 200, 2)
    # Two model attempts on one task: 0.000277 + 0.0001385 USD, i.e. 0.0004155 for the row.
    _write_attempt(tree, "baseline", "20261206T010000Z", 1, "task-1",
                   [usage, _usage(50, 500, 100, 1)])
    _unreached(tree, "baseline", "20261206T020000Z", 2, "task-2")
    _write_attempt(tree, "code-memory-only", "20261206T010000Z", 1, "task-1", [usage],
                   code_memory=True, root_present=False)
    _write_attempt(tree, "code-memory-only", "20261206T020000Z", 2, "task-2", [usage],
                   code_memory=True, root_present=True)
    _write_attempt(tree, "code-memory-only", "20261206T030000Z", 3, "task-3", [],
                   code_memory=True, root_present=False)
    totals = {"proposals": 0, "admitted": 0, "refusals": {}, "cards": 0,
              "injected_tokens": 0, "proposer_tokens": 0.0}
    _stream(tree, "baseline", [
        {"instance": "task-1", "resolved": True, "tokens_total": 1300},
        {"instance": "task-2", "resolved": False, "tokens_total": 0}])
    _stream(tree, "code-memory-only", [
        {"instance": task, "resolved": True, "tokens_total": 1300,
         "code_memory": _code_memory(totals)}
        for task in ("task-1", "task-2", "task-3")])
    state = (Path(tree) / "code-memory-only" / "calculator_s0" / "code_memory_state")
    state.mkdir(parents=True, exist_ok=True)
    (state / "calculator--c71ee411.json").write_text(json.dumps({
        "repo": "calculator--c71ee411", "now": 3, "last_propose": 0, "opt_tokens": 0.0,
        "extractors": {}, "facts": {}, "forgotten": {}, "raw_cmds": [], "window": [],
        "digest": {"sessions": []}}), encoding="utf-8")
    _envelope(tree,
              campaign={"project": "calculator", "tasks_per_arm": 21,
                        "arms": ["baseline", "code-memory-only"], "seed": 0},
              stop={"baseline": REPLAY_STOP},
              optimizer_tasks=("task-1", "task-2", "task-3"))
    return tree


def diagnostic_cell(tmp_path, name="vibe_webbench"):
    """A cell whose stream STOPPED: two unreached rows and no per-attempt attestation.

    This is the shape AC2 needs and the replay cannot show: two of the four rows never
    ran, so a valid series and a total known spend are different sets, and the proposer
    was paid on a task whose row carries no estimate at all.
    """
    tree = Path(tmp_path) / name
    usage = _usage(100, 1000, 200, 2)
    _write_attempt(tree, "baseline", "20261206T050000Z", 1, "task-1", [usage])
    _unreached(tree, "baseline", "20261206T050100Z", 2, "task-2")
    _write_attempt(tree, "code-memory-only", "20261206T050000Z", 1, "task-1", [usage])
    _unreached(tree, "code-memory-only", "20261206T050100Z", 2, "task-2")
    _stream(tree, "baseline", [{"instance": "task-1", "resolved": True,
                                "tokens_total": 1300}])
    _stream(tree, "code-memory-only", [
        {"instance": "task-1", "resolved": True, "tokens_total": 1300,
         "code_memory": _code_memory({"proposals": 0, "admitted": 0, "refusals": {},
                                        "cards": 0, "injected_tokens": 0,
                                        "proposer_tokens": 0.0})}])
    _envelope(tree,
              campaign=None,
              stop={"baseline": DIAGNOSTIC_STOP, "code-memory-only": DIAGNOSTIC_STOP},
              optimizer_tasks=("task-2",))
    return tree


def respell_formerly(tree):
    """Rewrite a synthetic tree in the spelling a pre-rename results tree carries (spec #189).

    Every key of `FORMER_SPELLING` is MOVED to its former name -- in each `row.json` and in each
    stream line -- and the stock's directory is renamed with it, so a reader that knows only the
    current names sees a tree with no config, no counters, no ledger and no stock.
    """
    moves = dict(FORMER_SPELLING)

    def respell(document):
        for current, former in moves.items():
            if current in document:
                document[former] = document.pop(current)
        return document

    tree = Path(tree)
    for path in sorted(tree.rglob("row.json")):
        path.write_text(json.dumps(respell(json.loads(path.read_text(encoding="utf-8")))),
                        encoding="utf-8")
    for path in sorted(tree.rglob("_streams/*.jsonl")):
        lines = [json.dumps(respell(json.loads(line)))
                 for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
        path.write_text("".join(line + "\n" for line in lines), encoding="utf-8")
    stock = tree / "code-memory-only" / "calculator_s0" / "code_memory_state"
    if stock.is_dir():
        stock.rename(stock.with_name("knowledge_state"))
    return tree
