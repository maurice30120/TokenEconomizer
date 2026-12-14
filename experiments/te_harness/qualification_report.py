"""What the four-arm qualification measured, and what it could not (#159, spec #136).

The ticket's reporting obligation is unusual in one respect: it asks for saturation,
granularity and accounting *even when the result is unfavourable*, and `docs/benchmark/digest-
variants-130/README.md:394` already established the rule that makes that possible -- a metric
with no producer is published as **non mesuré**, with the reason, never as a zero.

So every figure here is one of two shapes and nothing else:

    measured(value, basis)          a number this report computed, and what from
    not_measured(reason, producer)  a hole, why it is a hole, and what would fill it

A third shape -- `0` standing in for "we did not measure" -- is what this module exists to
prevent. A reader can therefore ask any line "was this measured?" and get an answer.

Two rules the code enforces rather than documents:

* **an absent tree is not a tree of zeros.** `measured` means *computed from an existing
  artefact*. When the results root does not exist, nothing was inspected, so every figure
  derived from it is `not_measured` -- the same fact the aggregate calls "the absence of a
  run". An existing but empty tree *was* inspected, and its zero is a measurement.
* **a development row is never campaign evidence.** `experiments/scripts/run_experiment.py`
  writes `row["qualification"]` only for a development run (it is that field's only writer),
  and #157 also drops `_development.json` beside the cell. Either marker excludes the cell
  from the official aggregate, and the exclusion is *counted and named* rather than dropped:
  an aggregate that quietly held four arms' worth of development rows would publish a
  combination nobody qualified (`aggregate.py` refuses the same thing on its side).

The one thing this report cannot measure over an absent tree is anything about a run, and the
page beside it says so: `docs/benchmark/qualification-159/README.md` names the exact command
that regenerates both published documents, and `test_the_committed_report_is_reproducible_
from_the_committed_run_document` runs it.

Where the figures come from, when a run exists: the driver writes one stream row per task to
`<arm>/<cell>/_streams/*.jsonl`, and `te_bench.code_memory_stage.CodeMemoryStage.row()` puts the
learning ledger in it (`code_memory.ledger.per_task`, whose keys add up to `cumulative`). That is
the ONE base this report sums -- the top-level `cards_injected`/`proposer_tokens` are running
totals of the series, so adding them across a stream double-counts (`code_memory_stage.py:604`).

    python -m te_harness.qualification_report --results-root <tree> --run <run.json>
        [--out report.json]
"""
import argparse
import glob
import json
import os
import sys

from te_bench import former

from . import documents

__all__ = [
    "SCHEMA", "MARKER", "STREAMS", "SECTIONS", "ReportRefusal",
    "PARITY_PAGE", "PARITY_TICKET", "PARITY_PROOFS", "parity",
    "measured", "not_measured", "cells_of", "mark_of", "read_rows", "read_streams",
    "granularity", "saturation", "accounting", "grading", "dimensions", "official",
    "build", "render", "write", "main",
]

SCHEMA = 1
MARKER = "_development.json"
STREAMS = "_streams"

# Every section `_holes` walks. Declared once, so a new figure cannot be added to the document
# without appearing in the collected list of holes (a test asserts the two agree).
#
# `parity` is deliberately NOT here, and the reason is the one that already keeps
# `marking.official_aggregate` out: a verdict is not a figure. The 23 holes of `not_measured` are
# the technical qualification's own missing figures, read by
# `te_harness.corpus_qualification` as that count; the parity verdict publishes its own gap
# inside itself, with the producer that would fill it, so neither list silently grows the other.
SECTIONS = ("saturation", "granularity", "accounting", "grading", "dimensions", "marking",
            "execution")

# ---- the second verdict: parity with the native plugin (#156, absorbed by #159) --------------
# #159's last checkbox asks for a parity verdict that is DISTINCT from the technical one, in the
# same ticket. It is published from here -- the derived document, and the one this host can
# regenerate byte-identically -- because the run document beside it is a run output only the
# machine that ran the window can produce; a verdict nobody can regenerate is a verdict nobody
# can check. The proofs are named by test node id rather than summarised, so a reader runs the
# proof instead of believing the verdict, and a test asserts every id below still exists (this
# table cannot rot into a citation of a test nobody has).
PARITY_TICKET = 156
PARITY_ISSUE = "https://github.com/maurice30120/TokenEconomizer/issues/156"
PARITY_PAGE = "docs/benchmark/parity-156/README.md"
PARITY_PINS = os.path.join("experiments", "docker", "pins.json")

_REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# The thirteen offline tests the parity page carries, in its own order, each with the one claim it
# establishes. §2 is the captures (5), §3 and §4 the common sequence and its resume (8).
PARITY_PROOFS = (
    {"claim": "one tool result is captured to the same entry on both paths: the same path, offset,"
              " lines, total_lines, the version the read was taken on, the result fingerprint and"
              " the same symbols map",
     "test": "experiments/tests/test_parity_156_captures.py"
             "::test_the_same_read_is_captured_to_the_same_entry"},
    {"claim": "each store's root is the tree its read really happened in, and the only difference"
              " -- which root is named at all -- is asserted rather than waved through",
     "test": "experiments/tests/test_parity_156_captures.py"
             "::test_each_store_names_the_tree_its_read_really_happened_in"},
    {"claim": "both folds retain the same observation under the same ref (calculator-1/0.0),"
              " which is what a proposer is shown and what a citation resolves through",
     "test": "experiments/tests/test_parity_156_captures.py"
             "::test_both_folds_retain_the_same_observation_under_the_same_ref"},
    {"claim": "the negative control: a store armed and never written retains nothing on either"
              " path, so the comparisons above are a claim and not a tautology",
     "test": "experiments/tests/test_parity_156_captures.py"
             "::test_a_read_with_no_capture_is_retained_by_neither_path"},
    {"claim": "a replayed hook is answered once: one stored entry per tool_use_id",
     "test": "experiments/tests/test_parity_156_captures.py"
             "::test_the_same_capture_answers_a_replayed_hook_once"},
    {"claim": "twelve common conversations at cadence 5 tick on conversations 4 and 9 on both"
              " paths, with no cycle forced on the first conversation",
     "test": "experiments/tests/test_parity_156_sequence.py"
             "::test_the_two_paths_reach_the_same_conversation_with_the_same_tick"},
    {"claim": "the proposer is asked the same Code Memory question, byte for byte, once each path's"
              " series name and minted id are replaced by a placeholder",
     "test": "experiments/tests/test_parity_156_sequence.py"
             "::test_the_proposer_is_asked_what_the_same_observations_support"},
    {"claim": "both paths admit the same contract and then refuse the same candidate for the same"
              " reason (out-of-digest), with the same per-kind counts",
     "test": "experiments/tests/test_parity_156_sequence.py"
             "::test_both_paths_admit_the_same_contract_and_refuse_the_next_one_the_same_way"},
    {"claim": "the state both paths hold is the same eight observations by ref after twelve"
              " conversations: one fact, so nothing was learned twice",
     "test": "experiments/tests/test_parity_156_sequence.py"
             "::test_the_state_both_paths_hold_is_the_same_eight_observations"},
    {"claim": "the delivered text is identical on all twelve conversations -- the same empty block"
              " four times, then the same 182-character card eight times",
     "test": "experiments/tests/test_parity_156_sequence.py"
             "::test_the_same_text_is_delivered_after_the_same_cycle"},
    {"claim": "the shared proposer's tick is charged once, to the fold that paid it, with"
              " Code Memory's own row at 0.0 on both paths",
     "test": "experiments/tests/test_parity_156_sequence.py"
             "::test_the_shared_tick_is_charged_once_and_the_code_memory_fold_charges_nothing"},
    {"claim": "a resume after an interruption between the eighth and ninth conversation reaches"
              " the same observable record as an uninterrupted run of the same twelve",
     "test": "experiments/tests/test_parity_156_sequence.py"
             "::test_a_resume_after_an_interruption_reaches_the_same_observable_result"},
    {"claim": "a conversation already folded is never folded, proposed or charged twice on resume",
     "test": "experiments/tests/test_parity_156_sequence.py"
             "::test_a_conversation_already_folded_is_never_folded_proposed_or_charged_twice"},
)


class ReportRefusal(RuntimeError):
    """This document may not be published, and the reason has a stable name.

    `development-rows` is the one that matters: an official aggregate asked to hold rows from
    a development run is refused, because those rows are the absence of a qualification rather
    than a smaller one. `not-measured` is raised when a caller asks for a figure this run has
    no producer for, which is a refusal rather than a zero.
    """

    code = "refused"

    def __init__(self, message, code=None):
        super().__init__(message)
        if code:
            self.code = code


def measured(value, basis):
    """One number this report computed, and what it was computed from."""
    return {"measured": True, "value": value, "basis": basis}


def not_measured(reason, producer=""):
    """One figure this report did not compute, why, and what would compute it.

    `producer` is the exact instrument, because "not measured" with a named instrument is a
    statement about the repository, while "not measured" alone is a shrug.
    """
    return {"measured": False, "value": None, "reason": reason, "producer": producer}


def _events(path):
    try:
        with open(path, encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    yield json.loads(line)
                except ValueError:
                    continue
    except OSError:
        return


def cells_of(results_root):
    """Every cell directory under the results root, with the markers it carries.

    The layout is the driver's: `<root>/<arm>/<repo>_s<seed>/<run dir>/row.json`, plus
    `_development.json` and `_streams/` beside the run dirs (#157). An entry whose name starts
    with `_` is infrastructure -- `aggregate.discover_arms` skips those for the same reason.

    A present but unreadable row or marker raises `documents.DocumentRefusal`: an unreadable
    file is not an absent one, and a report that read it as absent would publish a figure over
    a file it never saw.
    """
    found = []
    root = str(results_root)
    if not os.path.isdir(root):
        return found
    for arm in sorted(os.listdir(root)):
        arm_dir = os.path.join(root, arm)
        if arm.startswith("_") or not os.path.isdir(arm_dir):
            continue
        for cell in sorted(os.listdir(arm_dir)):
            cell_dir = os.path.join(arm_dir, cell)
            if not os.path.isdir(cell_dir):
                continue
            marker = documents.read_optional(os.path.join(cell_dir, MARKER), None)
            rows = []
            for path in sorted(glob.glob(os.path.join(cell_dir, "*", "row.json"))):
                row = documents.read(path)
                if isinstance(row, dict):
                    rows.append(dict(row, _path=path))
            # Three markers, any one of which is enough: the row's own field, the cell's
            # `_development.json`, and the arm directory the driver named. They are written by
            # one decision (#157) and read here as evidence rather than re-derived.
            development = (any(mark_of(row) for row in rows)
                           or marker is not None
                           or arm.split("--")[-1] == "development")
            found.append({
                "arm": arm, "cell": cell, "path": cell_dir,
                "marker": marker, "rows": rows,
                "development": development,
                "marked_rows": [row for row in rows if mark_of(row)],
            })
    return found


def mark_of(row):
    """The development mark a row carries, or "" -- read by presence, not by a second spelling.

    `run_experiment.py:1060` is the only writer of `row["qualification"]`, and it writes it
    only for a development run. So the field's *presence* is the signal: comparing against a
    literal here would be a third copy of a spelling the driver and `aggregate.py` already
    share, and a copy is what drifts.
    """
    value = (row or {}).get("qualification")
    return str(value) if value else ""


def read_rows(cells):
    """Every row, with the cell and the mark that came with it, in a stable order."""
    rows = []
    for cell in cells:
        for row in cell["rows"]:
            rows.append(dict(row, _cell=cell["cell"], _arm=cell["arm"],
                             _mark=mark_of(row) or ("development" if cell["development"] else "")))
    return sorted(rows, key=lambda row: (row.get("_arm", ""), row.get("_cell", ""),
                                         str(row.get("instance", row.get("instance_id", "")))))


def read_streams(cells):
    """The stream rows, which carry the learning ledger. `[]` when a cell wrote none."""
    rows = []
    for cell in cells:
        for path in sorted(glob.glob(os.path.join(cell["path"], STREAMS, "*.jsonl"))):
            for event in _events(path):
                if isinstance(event, dict):
                    rows.append(dict(event, _cell=cell["cell"], _arm=cell["arm"],
                                     _stream=os.path.basename(path)))
    return rows


def _code_memory_rows(streams):
    """The stream rows that carry a Code Memory ledger, and that ledger's task shares."""
    shares = []
    for event in streams:
        code_memory = former.field(event, "code_memory")
        if not isinstance(code_memory, dict):
            continue
        ledger = code_memory.get("ledger") or {}
        share = ledger.get("per_task") if isinstance(ledger, dict) else None
        if isinstance(share, dict):
            shares.append(share)
    return shares


def granularity(streams):
    """Proposed / admitted / refused-with-reason / delivered, and the parts nobody persists.

    The derivable half is the ledger, summed over `per_task` (the base that adds up to the
    series). `proposals` is DERIVED by the product -- `admitted + sum(refusals)`
    (`code_memory_stage.py:580`) -- so it is published as the product derives it and is not read
    as a vendor counter.
    """
    shares = _code_memory_rows(streams)
    if not shares:
        missing = (
            "no task of this run finished a fold, so no stream row carries "
            "`code_memory.ledger`; with no executed cell there is no proposal to count")
        return {
            "basis": "te_bench.code_memory_stage.CodeMemoryStage.row() -> code_memory.ledger.per_task",
            "proposals": not_measured(missing, "a stream row from a cell that folded"),
            "admitted": not_measured(missing, "a stream row from a cell that folded"),
            "refused_by_reason": not_measured(missing, "a stream row from a cell that folded"),
            "delivered_cards": not_measured(missing, "a stream row from a cell that folded"),
            "injected_tokens": not_measured(missing, "a stream row from a cell that folded"),
            "file_vs_symbol": not_measured(
                "the ledger counts proposals, admissions and refusals, and carries no field "
                "that says whether a proof was a file or a symbol; the proof kind lives on the "
                "Fact (tokeneconomizer/code_memory/proof.py) and is never persisted per cycle",
                "a per-cycle field naming each Fact's proof kind"),
            "whole_vs_partial_reads": not_measured(
                "`digest._entry` emits no symbol list for a complete read, unlike `_fragment` "
                "(#136's open question), so a whole read cannot be told from a partial one by "
                "anything the run persists",
                "an explicit symbol list on `_entry`"),
            "still_valid_at_cycle_instant": not_measured(
                "proofs are verified at admission and again before every delivery, but the "
                "ledger keeps no per-cycle validity verdict; the per-cycle audit is "
                "replay_digest_variants' guard table over a replay corpus",
                "experiments/scripts/replay_digest_variants.py on a replay corpus"),
        }
    proposals = sum(int(share.get("proposals") or 0) for share in shares)
    admitted = sum(int(share.get("admitted") or 0) for share in shares)
    refusals = {}
    for share in shares:
        for reason, count in (share.get("refusals") or {}).items():
            refusals[reason] = refusals.get(reason, 0) + int(count or 0)
    return {
        "basis": "te_bench.code_memory_stage.CodeMemoryStage.row() -> code_memory.ledger.per_task",
        "proposals": measured(proposals, f"sum of per_task.proposals over {len(shares)} tasks"),
        "admitted": measured(admitted, f"sum of per_task.admitted over {len(shares)} tasks"),
        "refused_by_reason": measured(dict(sorted(refusals.items())),
                                      f"sum of per_task.refusals over {len(shares)} tasks"),
        "delivered_cards": measured(sum(int(share.get("cards") or 0) for share in shares),
                                    "sum of per_task.cards"),
        "injected_tokens": measured(sum(int(share.get("injected_tokens") or 0) for share in shares),
                                    "sum of per_task.injected_tokens"),
        "file_vs_symbol": not_measured(
            "the ledger counts proposals, admissions and refusals, and carries no field that "
            "says whether a proof was a file or a symbol",
            "a per-cycle field naming each Fact's proof kind"),
        "whole_vs_partial_reads": not_measured(
            "`digest._entry` emits no symbol list for a complete read, so a whole read cannot "
            "be told from a partial one by anything the run persists",
            "an explicit symbol list on `_entry`"),
        "still_valid_at_cycle_instant": not_measured(
            "the ledger keeps no per-cycle validity verdict; the per-cycle audit is "
            "replay_digest_variants' guard table over a replay corpus",
            "experiments/scripts/replay_digest_variants.py on a replay corpus"),
    }


def saturation(streams):
    """The 8 December list, item by item: what has a producer here, and what does not.

    **Most of this list has no producer in a campaign tree at all**, which is the honest
    finding rather than a gap in this module: the instrument is
    `experiments/scripts/diagnose_code_memory_stock.py`, and it does not fold anything itself --
    it drives `replay_vibe_digest` over a recorded proposer call log (`--calls
    optimizer_calls.jsonl`) plus a saved `code_memory_state.json`, both of which only a paid
    proposer run writes (#111). A scripted provider writes neither.
    """
    from tokeneconomizer.code_memory.digest import BUDGET

    no_cycles = ("no proposer cycle ran in this run, so no session had a volume to measure "
                 "before or after retention")
    replay = ("experiments/scripts/diagnose_code_memory_stock.py --calls <optimizer_calls.jsonl> "
              "--state <code_memory_state.json>, from a run where the proposer actually called "
              "a model")
    # The end-of-series stock validity is genuinely derivable when a stream exists, and it is
    # published under its own name because it is NOT the cycle-instant measure the ticket asks
    # for: it is what is left at the end, not what was dropped and still valid mid-cycle.
    stock = not_measured(no_cycles, "a stream row carrying code_memory.facts")
    if streams:
        facts = [former.field(event, "code_memory") for event in streams
                 if isinstance(former.field(event, "code_memory"), dict)]
        if facts:
            last = facts[-1]
            injectable = last.get("injectable")
            stale = last.get("stale_facts")
            stock = measured({"injectable": injectable, "stale": stale},
                             "the last stream row's code_memory.facts/injectable/stale_facts")
    return {
        "basis": "spec #136, decision of 8 December 2026",
        "budget_cap_chars": measured(BUDGET, "tokeneconomizer/code_memory/digest.py::BUDGET, a "
                                             "product constant and not a measurement of this run"),
        "code_volume_before_after_retention": not_measured(
            no_cycles + "; the producer's per-tick `before_retention`/`after_retention` blocks "
            "live in diagnose_code_memory_stock._tick_rows and need a recorded proposer log",
            replay),
        "saturated_sessions_count_and_proportion": not_measured(
            "the count has a producer (replay_vibe_digest.measures() -> sessions_over_budget / "
            "sessions_truncated) but the PROPORTION has none anywhere in the repository, and a "
            "denominator invented here would be this report's, not the harness's",
            "replay_vibe_digest.measures() plus a session denominator the harness states"),
        "discarded_observations_and_symbols": not_measured(
            "discarded_observations / discarded_refs / discarded_comment_chars exist in "
            "replay_vibe_digest.measures() and need the same replay corpus; no discarded "
            "symbol is counted by any producer today",
            replay),
        "discarded_evidence_still_valid": not_measured(
            "the per-cycle 'is the dropped proof still valid in this cycle's tree' audit exists "
            "only as replay_digest_variants' guard table over a replay corpus; this run has no "
            "cycle to audit",
            "experiments/scripts/replay_digest_variants.py on a replay corpus"),
        "per_file_concentration_and_largest_file_share": not_measured(
            "NO producer: no module in this repository computes per-file volume concentration "
            "or the largest file's share of a session, which is the gap "
            "docs/benchmark/digest-variants-130/README.md:394 names",
            "a new measurement in diagnose_code_memory_stock (none exists)"),
        "budget_saturation_vs_prompt_after_dedup": not_measured(
            "the two halves are instrumented differently and neither ran: budget saturation "
            "comes from replay_vibe_digest.measures(), while the prompt actually sent after "
            "deduplication is diagnose_code_memory_stock's per-tick `prompt_chars`",
            replay),
        "stock_validity_at_end_of_series": stock,
    }


def accounting(rows, absence=""):
    """Cost and usage, on the bases the repository keeps apart -- and what a scripted provider
    cannot say.

    `token_income`-style vendor cost is not derivable from a scripted provider: it issues no
    billed model, so `pricing.effective_tokens` would have to be handed a billed id nobody
    ever saw. The mechanism's own counters are derivable and are published as such.

    `absence` is set when the results root does not exist: then `rows: 0` would be a figure
    nobody computed, and the row count is a hole like the usage beside it.
    """
    if not rows:
        missing = absence or "no row was written, so no usage was recorded"
        return {
            "rows": (not_measured(missing, "an existing results tree holding row.json files")
                     if absence else
                     measured(0, "row.json files under the results root")),
            "usage": not_measured(missing, "a run that executed a task"),
            "cost": not_measured(missing, "a run that executed a task"),
            "model_resolution_or_vendor_cost": not_measured(
                "un fournisseur scripté ne mesure ni résolution d'un modèle ni coût "
                "fournisseur (spec #136); a scripted provider issues no billed model, so a "
                "vendor cost computed from it would be this report's invention",
                "a paid run on a real provider with its billed model id"),
        }
    # A row is priceable only when its model id has an entry in the product's own table:
    # `pricing.effective_tokens` HARD-FAILS on an unknown billed id rather than mispricing it
    # (`tokeneconomizer/pricing.py:20-22`), and a scripted provider's name is exactly such an
    # id. Asking the table is the only honest test of "this row could be costed".
    from tokeneconomizer import pricing

    billed = sorted({str(row.get("model") or "") for row in rows} & set(pricing.MODEL_WEIGHTS))
    usage = {
        "tasks": len(rows),
        "resolved": sum(1 for row in rows if row.get("resolved") is True),
        "optimizer_tokens": sum(float(row.get("opt_tokens") or 0) for row in rows),
        "cards_injected": sum(int(row.get("cards_injected") or 0) for row in rows),
    }
    return {
        "rows": measured(len(rows), "row.json files under the results root"),
        "usage": measured(usage, "the rows' own counters (opt_tokens, cards_injected, resolved)"),
        "cost": (measured({"billed_models": billed},
                          "pricing.MODEL_WEIGHTS keyed on the billed ids the rows name")
                 if billed else
                 not_measured(
                     "no row names a billed model id, so pricing.effective_tokens has nothing "
                     "to price: a scripted provider bills nothing",
                     "a paid run whose rows carry their billed model id")),
        "model_resolution_or_vendor_cost": not_measured(
            "un fournisseur scripté ne mesure ni résolution d'un modèle ni coût fournisseur "
            "(spec #136): this run measures the LAYER, not the model",
            "a paid run on a real provider"),
    }


def grading(run_document=None):
    """What the runner's grading records say: graded, ungraded, and by which grader.

    `te_harness.four_arm_qualification` reads each task's `row.json` after the driver wrote
    it, and publishes the counts. This section republishes them; without a run document there
    is nothing to republish, and a zero would be this report's invention.
    """
    summary = (run_document or {}).get("grading")
    if not isinstance(summary, dict) or not summary:
        missing = ("no run document was given, so no grading record reached this report; a "
                   "task nobody graded is not an unresolved task")
        return {name: not_measured(missing, "te_harness.four_arm_qualification --out")
                for name in ("graded", "ungraded", "graded_by_official_grader", "resolved",
                             "development_marked")}
    basis = "the run document's per-task grading records, read from each task's row.json"
    return {
        "graded": measured(summary.get("graded"), basis),
        "ungraded": measured(summary.get("ungraded"), basis),
        "graded_by_official_grader": measured(summary.get("graded_by_official_grader"), basis),
        "resolved": measured(summary.get("resolved"),
                             basis + "; `resolved` is the grader's verdict, never a re-score"),
        "development_marked": measured(summary.get("development_marked"), basis),
    }


def dimensions(rows, run_document=None, absence=""):
    """The breakdowns spec #136 names -- per cycle, per repository, per language.

    The ticket asks to measure "par cycle, dépôt et langage". Two of the three have no
    breakdown in this report's older shape, which is why they are stated here as their own
    lines instead of being left to the reader's imagination:

    * **per repository** is measurable from the rows, joined to the frozen manifest's task ->
      repo map, which the run document copies (`selection.by_repo`). Without rows it is a
      hole, not a zero.
    * **per language** has NO producer anywhere in this repository: neither the frozen
      manifest nor a row carries the language of the repository it names, so a map invented
      here would be this report's, not the workload's.
    * **per cycle** is a hole this report cannot close by itself: the runner records the cycle
      per task in its resume state (`state_root/<arm>/<cell>.json`), and no row or stream
      field carries it, so nothing this report reads can be grouped by cycle.
    """
    run_document = run_document or {}
    by_repo = (run_document.get("selection") or {}).get("by_repo") or {}
    if by_repo:
        selection = measured({repo: len(ids) for repo, ids in sorted(by_repo.items())},
                             "the frozen manifest's task -> repo map, copied by the run "
                             "document's `selection.by_repo`; a count of the SELECTION, not of "
                             "a run")
    else:
        selection = not_measured(
            "no run document was given, so the selection's per-repository task counts were not "
            "read here; the counts live in the frozen manifest, not in this report",
            "te_harness.four_arm_qualification --out (its `selection.by_repo`)")
    repository_of = {instance: repo for repo, ids in by_repo.items() for instance in ids}
    if not rows:
        per_repo = not_measured(
            absence or ("no row was written, so no per-repository figure exists: a count of "
                        "the selection is not a measurement of the corpus"),
            "one row per task, grouped by the run document's task -> repo map")
    else:
        grouped = {}
        for row in rows:
            instance = str(row.get("instance") or row.get("instance_id") or "")
            repo = repository_of.get(instance) or "(unmapped)"
            bucket = grouped.setdefault(repo, {"rows": 0, "resolved": 0})
            bucket["rows"] += 1
            bucket["resolved"] += 1 if row.get("resolved") is True else 0
        for repo, ids in by_repo.items():
            grouped.setdefault(repo, {"rows": 0, "resolved": 0}).setdefault("tasks", len(ids))
        per_repo = measured(dict(sorted(grouped.items())),
                            "row.json files grouped by the run document's task -> repo map")
    return {
        "selection_tasks": selection,
        "per_repo": per_repo,
        "per_cycle": not_measured(
            "no row and no stream row names the cycle a task ran in, so nothing this report "
            "reads can be grouped by cycle; the runner's own cycle figures are published in "
            "the run document's per-cell `delivery` block",
            "the per-task `cycle` of the runner's resume state "
            "(<state_root>/<arm>/<cell>.json), joined to the rows by this report, or a "
            "`cycle` field in the row"),
        "per_language": not_measured(
            "NO producer: neither the frozen manifest, nor a SWE-bench row, nor any module of "
            "this repository states the language of the repository a task belongs to, so a "
            "language breakdown here would be this report's invention",
            "a repo -> language table committed beside the frozen manifest (none exists), "
            "then the same per-repo grouping applied to it"),
    }


def _pinned_base_image():
    """The base image `experiments/docker/pins.json` pins, or the file that pins it.

    Read rather than typed: a digest copied into a report is a digest that drifts from the pin
    set the moment somebody re-pins the image, and the parity gap is *about* that image. When the
    pin set is not in this checkout the producer still names the document to read.
    """
    try:
        pins = documents.read(os.path.join(_REPO, PARITY_PINS))
    except documents.DocumentRefusal:
        return "", PARITY_PINS
    image = str(pins.get("base_image") or "")
    return image, PARITY_PINS


def parity(run_document=None):
    """The parity verdict: what the offline proofs establish, and the half nobody measured.

    #159 absorbed #156 and asks for a verdict that is **distinct** from the technical one, so
    this is a second verdict and not a paragraph of the first: it is never `parity`, never a
    zero, and its missing half is published with the instrument that is missing. `offline-only`
    is the only code it can carry here -- the container-level comparison needs the pinned base
    image, which this host does not hold and cannot pull.
    """
    run_document = run_document or {}
    lane = str(run_document.get("lane") or "")
    executed = (f"{lane}: the window executed the historical lane, one conversation per task and"
                f" no plugin installed, so the plugin's half of a container-level comparison"
                f" does not exist" if lane else
                "no run document was given to this report, so no executed lane was read: the"
                " window's own document is what would name it")
    image, source = _pinned_base_image()
    pinned = f"{image} (`{source}`)" if image else f"the base image `{source}` pins"
    proofs = [dict(proof) for proof in PARITY_PROOFS]
    return {
        "ticket": PARITY_TICKET,
        "issue": PARITY_ISSUE,
        "absorbed_by": 159,
        "page": PARITY_PAGE,
        "verdict": "offline-only",
        "parity_established": False,
        "reasons": [{
            "code": "container-level-not-measured",
            "detail": ("the offline proofs compare the two paths on the same saved state and the"
                       " same transcripts, which is what they establish; a container-level"
                       " comparison of the plugin's lane against the harness's lane was not run,"
                       " so no parity figure is published and this verdict is not one"),
        }],
        "executed_window_lane": executed,
        "established": {
            "measured": True,
            "value": len(proofs),
            "basis": (f"{len(proofs)} offline tests, one per claim, run by `python -m pytest"
                      f" experiments/tests -q` with no daemon, no model and no Docker image"),
            "proofs": proofs,
        },
        "not_measured": {
            "container_level": not_measured(
                "no container of the plugin's lane ran here, so the two container lanes were"
                " never compared: this is a hole, not a parity and not a zero. The plugin's"
                " lane is built from the pinned base image, the pin set's `docker image inspect`"
                " answers `No such image` on this host, and a new pull is blocked --"
                f" {executed}",
                f"a host holding the pinned base image ({pinned}): `docker image inspect` present,"
                f" then `te_harness.docker_native.image.build()` and the same twelve-conversation"
                f" sequence run in both container lanes"),
        },
    }


def official(cells, include_development=False):
    """The cells an official aggregate may hold -- or a refusal naming what it had to leave out.

    `include_development=True` is the only way to ask for the marked cells, and it is refused:
    a development run is not a Docker qualification and not a campaign row (#157), so an
    aggregate that held it would publish a combination nobody qualified.
    """
    eligible = [cell for cell in cells if not cell["development"]]
    marked = [cell for cell in cells if cell["development"]]
    if include_development and marked:
        raise ReportRefusal(
            f"development-rows: {len(marked)} cell(s) carry a development mark "
            f"({', '.join(cell['arm'] + '/' + cell['cell'] for cell in marked[:4])}"
            f"{' ...' if len(marked) > 4 else ''}) and cannot enter an official aggregate. "
            f"A development run exercises a lane; it does not qualify it, and the aggregate "
            f"of record must not hold a combination nobody qualified.",
            code="development-rows")
    return eligible, marked


def _campaign(run_document, marked):
    """The runner's qualification verdict, and every reason this report can add to it.

    The runner decides it from evidence it holds (images present, cells executed, every task
    graded by the official grader, no development marking, several cycles); the report states
    that verdict rather than recomputing it, and withholds it when its own reading of the tree
    contradicts the claim -- a development-marked cell under a `campaign_qualified: true` is
    the one contradiction that matters, and it is resolved in the refusing direction.
    """
    if not run_document:
        return False, [{"code": "no-run-document",
                        "detail": ("this report was built without a run document, so no one "
                                   "measured whether this campaign may be qualified: an "
                                   "invocation without evidence is not a qualification")}]
    reasons = [dict(reason) for reason in (run_document.get("campaign_reasons") or [])]
    qualified = run_document.get("campaign_qualified") is True
    if marked:
        reasons.append({"code": "development-rows",
                        "detail": (f"{len(marked)} cell(s) of this tree carry a development "
                                   f"mark, so no official aggregate may hold them whatever the "
                                   f"run document claims")})
        qualified = False
    return qualified, reasons


def build(results_root="", run_document=None):
    """The report document: every section derived from files, nothing estimated."""
    run_document = run_document or {}
    root = str(results_root)
    present = bool(root) and os.path.isdir(root)
    cells = cells_of(root) if present else []
    rows = read_rows(cells)
    streams = read_streams(cells)
    eligible, marked = official(cells)
    totals = run_document.get("totals") or {}
    executed = sum(len(cell["rows"]) for cell in eligible)
    absence = ("" if present else
               "the results root this report was given does not exist, so no cell directory "
               "and no row could be read: that is the absence of a run, not a run with no "
               "effect")
    qualified, campaign_reasons = _campaign(run_document, marked)

    if not present:
        aggregate = {
            "verdict": "insufficient_evidence",
            "reason": (absence + "; there is nothing to aggregate"),
            "rows": not_measured(absence, "an existing results tree holding row.json files"),
        }
    elif not cells:
        aggregate = {
            "verdict": "insufficient_evidence",
            "reason": ("no cell directory exists under the results root, so there is nothing to "
                       "aggregate; this is an empty tree, not a run with no effect"),
            "rows": measured(0, "row.json files under the results root"),
        }
    elif not eligible:
        aggregate = {
            "verdict": "insufficient_evidence",
            "reason": (f"all {len(marked)} cell(s) are development-marked, so an official "
                       f"aggregate would be empty; an empty aggregate is not a measurement"),
            "rows": measured(0, "no unmarked row exists"),
            "excluded": [f"{cell['arm']}/{cell['cell']}" for cell in marked],
        }
    else:
        aggregate = {
            "verdict": "published" if executed else "insufficient_evidence",
            "reason": (f"{executed} unmarked row(s) under {len(eligible)} unmarked cell(s)"
                       if executed else
                       "unmarked cells exist but none holds a row"),
            "rows": measured(executed, "unmarked row.json files"),
            "excluded": [f"{cell['arm']}/{cell['cell']}" for cell in marked],
        }

    document = {
        "schema": SCHEMA,
        "ticket": 159,
        "issue": "https://github.com/maurice30120/TokenEconomizer/issues/159",
        "spec": "https://github.com/maurice30120/TokenEconomizer/issues/136",
        "lane": run_document.get("lane") or "historical-no-plugin",
        "mode": run_document.get("mode") or "development",
        "campaign_qualified": qualified,
        "campaign_reasons": campaign_reasons,
        "verdict": (run_document.get("verdict") or
                    ("insufficient_evidence" if not executed else "executed")),
        "parity": parity(run_document),
        "selection": run_document.get("selection") or {},
        "results": {"present": present, "reason": absence},
        "execution": {
            "cells_in_run": measured(totals.get("cells"), "the run document's own totals")
            if totals else not_measured("no run document was given",
                                        "te_harness.four_arm_qualification --out"),
            "cells_executed": measured(totals.get("cells_executed"), "the run document")
            if totals else not_measured("no run document was given",
                                        "te_harness.four_arm_qualification --out"),
            "cells_insufficient_evidence": measured(totals.get("cells_insufficient_evidence"),
                                                    "the run document")
            if totals else not_measured("no run document was given",
                                        "te_harness.four_arm_qualification --out"),
            "task_cells_total": measured(totals.get("task_cells"), "tasks x arms x seeds")
            if totals else not_measured("no run document was given",
                                        "the frozen manifest's own arithmetic"),
            "task_cells_executed": measured(totals.get("task_cells_executed"), "the run document")
            if totals else not_measured("no run document was given",
                                        "te_harness.four_arm_qualification --out"),
            "tasks_without_local_image": measured(totals.get("tasks_without_local_image"),
                                                  "the image preflight, per instance id")
            if totals else not_measured("no run document was given",
                                        "te_harness.four_arm_qualification preflight"),
        },
        "marking": {
            "development_cells": (measured(len(marked), "cells carrying a development marker")
                                  if present else
                                  not_measured(absence,
                                               "an existing results tree holding cells")),
            "excluded_from_official": [f"{cell['arm']}/{cell['cell']}" for cell in marked],
            "official_aggregate": aggregate,
        },
        "saturation": saturation(streams),
        "granularity": granularity(streams),
        "accounting": accounting(rows, absence=absence),
        "grading": grading(run_document),
        "dimensions": dimensions(rows, run_document, absence=absence),
        "limits": [
            "un fournisseur scripté ne mesure ni résolution d'un modèle ni coût fournisseur: "
            "this run measures the harness layer and nothing about a model's value",
            "a development run is not a Docker qualification: every row is marked "
            "qualification=development and stays out of the official index",
            "a task whose image is absent locally is insufficient_evidence, never a task "
            "counted as attempted",
            "an absent results root measures nothing: `measured` is only ever computed from "
            "an existing artefact, so a zero here is an inspected zero or a named hole",
        ],
    }
    document["not_measured"] = _holes(document)
    return document


def _holes(document):
    """Every hole in the document, collected, so nobody has to grep for `measured: false`."""
    holes = []
    for section in SECTIONS:
        for name, item in (document.get(section) or {}).items():
            if isinstance(item, dict) and item.get("measured") is False:
                holes.append({"section": section, "metric": name,
                              "reason": item.get("reason"), "producer": item.get("producer", "")})
    return holes


def render(document):
    """Byte-stable JSON, so a committed rendering can be diff-checked."""
    return documents.render(document)


def write(path, document):
    return documents.write(path, document)


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Report what the four-arm qualification measured (#159).")
    parser.add_argument("--results-root", default="", help="the tree the driver wrote")
    parser.add_argument("--run", default="", help="the run document from the qualification runner")
    parser.add_argument("--out", default="", help="write the machine-readable report here")
    parser.add_argument("--include-development", action="store_true",
                        help="ask for the development rows in an official aggregate (refused)")
    args = parser.parse_args(argv)
    try:
        run_document = documents.read(args.run) if args.run else {}
        document = build(args.results_root, run_document)
        cells = cells_of(args.results_root)
        official(cells, include_development=args.include_development)
    except documents.DocumentRefusal as refusal:
        print(str(refusal), file=sys.stderr)
        return 2
    except ReportRefusal as refusal:
        print(str(refusal), file=sys.stderr)
        return 2
    if args.out:
        write(args.out, document)
    print(render(document))
    return 0 if document["verdict"] == "executed" else 2


if __name__ == "__main__":
    sys.exit(main())
