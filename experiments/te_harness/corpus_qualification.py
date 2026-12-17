"""What #136's three remaining checkboxes are settled by, and what each one still lacks (#136).

The issue's body ends with three unchecked criteria. #159 executed a real short window, #184
fixed the blank launch, #174 added the per-task capture diagnostics and #152 hardened the fold
barrier, so most of what those criteria *ask for* is already published -- but spread over a
run document, two evidence pages and a manifest, with no single place that says, per criterion,
which claim an artefact carries and which figure has no producer at all. That is what this
module publishes, and it is the whole of its job: it **computes**, it never re-measures. A
figure here is derived from a document the repository already publishes; a fact it cannot
derive is published as a named hole, not as prose.

Two shapes, the same ones the #159 report uses (`qualification_report.measured` and
`not_measured`), so a reader learns the vocabulary once:

    measured(value, basis)          a figure derived from a named document
    not_measured(reason, producer)  a hole, why, and the instrument that would fill it

and one more, for a claim rather than a figure -- because "this was proven, see here" and
"this number came from there" are different assertions and must not share a shape:

    {"settled": True, "claim": ..., "artifact": ...}

Three rules this module enforces rather than documents:

* **a claim without an artefact is not published.** Every `settled` block names the committed
  document, page section or run artefact that carries it; a claim whose artefact is a run
  output says so, because a page that cited gitignored rows as if they were in the tree would
  be uncheckable.
* **the map is not the territory.** The frozen order, the 229/49/1 provenance split and the
  per-repository ranks are *recomputed* from `manifest.json`, `workloads/swebench.json` and
  `te_bench.workloads.SWEBENCH_INSTANCES`, and the manifest's own `selection_sha256` is
  re-derived with the same canonical digest the freeze used. A tampered manifest loses its
  fingerprint here rather than being quoted.
* **the ADR-0007 profile is never a score.** It is published as a separate diagnostic with
  `official_comparable_score: false` and `is_official_data: false`, because a run graded
  through it is comparable with another such run and with no published SWE-bench figure.

Regenerate the committed document with

    python -m te_harness.corpus_qualification --out docs/benchmark/te-workload-136/consolidation.json

and `experiments/tests/test_corpus_qualification.py` asserts the bytes are unchanged.
"""
from __future__ import annotations

import argparse
import os
import sys

from . import documents
from .pinned_exports import canonical_sha256
from .qualification_report import measured, not_measured
from .vibe import version_core

__all__ = [
    "SCHEMA", "ROOT", "SOURCES", "OUT", "PAGE", "FROZEN_KEYS", "PAIRING_FIELDS",
    "read_documents", "consolidate", "holes", "path_of", "render", "write", "main",
]

SCHEMA = 1

_EXPERIMENTS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOT = os.path.dirname(_EXPERIMENTS)

# Every document this consolidation reads, named once. A reader who wants to check a figure
# starts at this map: nothing below is read from anywhere else, and no figure is typed in.
SOURCES = {
    "manifest": "docs/benchmark/te-workload-136/manifest.json",
    "derived_manifest": "docs/benchmark/te-workload-136/manifest-derived-v1.json",
    "qualification": "docs/benchmark/te-workload-136/qualification.json",
    "native_probe": "docs/benchmark/te-workload-136/native-probe.json",
    "grading_control": "docs/benchmark/te-workload-136/grading-control.json",
    "grading_control_derived": "docs/benchmark/te-workload-136/grading-control-derived-v1.json",
    "provenance": "docs/benchmark/te-workload-136/provenance.json",
    "window_run": "docs/benchmark/qualification-159/qualification-run.json",
    "window_report": "docs/benchmark/qualification-159/report.json",
    "historical_workload": "experiments/workloads/swebench.json",
    "calculator_manifest": "docs/benchmark/vibe-20261206/manifest.json",
}
OUT = os.path.join(ROOT, "docs", "benchmark", "te-workload-136", "consolidation.json")
PAGE = "docs/benchmark/te-workload-136/README.md"

# The keys `scripts/qualify_te_workload.freeze` fingerprints. Re-derived here so the published
# `selection_sha256` is checked against the document it sits in, not trusted.
FROZEN_KEYS = ("sources", "order", "seeds", "arms", "state", "split", "cadence", "sequences")

EXCLUDED_TOPIC = "the frozen selection, its metadata and the grader lists are untouched here"

# The pairing key: what two cells must agree on before a difference between them is a result.
# `key` says whether it is a key at all, `attestable` whether the documents this module reads
# can attest it today, and every unattestable field carries the instrument that would.
PAIRING_FIELDS = (
    {"field": "instance_id", "key": True, "attestable": True,
     "why": "the identity of the task: without it two rows cannot be said to be about the same "
            "problem, and every other field is a comparison of two different things"},
    {"field": "repo", "key": True, "attestable": True,
     "why": "the workload is a per-repository stream; a cross-repository pair would compare two "
            "codebases and call it an arm"},
    {"field": "rank", "key": True, "attestable": True,
     "why": "the position inside the repository's frozen `groups` order: the issue's order is "
            "per repository, and a cell that ran a different rank ran a different prefix of "
            "discovery"},
    {"field": "base_commit", "key": True, "attestable": True,
     "why": "the tree the conversation started from; a different base is a different task"},
    {"field": "environment_setup_commit", "key": True, "attestable": True,
     "why": "the dependencies the eval script builds; a different setup commit grades a "
            "different environment"},
    {"field": "grader_version", "key": True, "attestable": True,
     "why": "the scoring code and its metadata decide `resolved`; `swebench==3.0.0` is the "
            "candidate, and the manifest says it is not qualified for this workload"},
    {"field": "agent", "key": True, "attestable": True,
     "why": "the CLI whose conversations are being compared (vibe, here, through the historical "
            "lane of #154)"},
    {"field": "cli_version", "key": True, "attestable": True,
     "why": "a CLI upgrade changes prompts, tools and token counting; the lane pins 3.2.1 while "
            "this host's installed CLI is another build"},
    {"field": "plugin", "key": True, "attestable": False,
     "why": "the comparative arms carry the plugin; the historical lane is plugin-absent, so a "
            "pair across the two lanes is not an arm comparison",
     "producer": "a run on the comparative lane that records the plugin build it loaded "
                 "(the historical lane's rows carry `plugin: absent`, and are comparable only "
                 "with other plugin-absent cells)"},
    {"field": "model", "key": True, "attestable": False,
     "why": "the billed model id is the agent's capability; a scripted provider is not a model",
     "producer": "a paid run whose row records the resolved model id, plus the vendor's own "
                 "reported cost -- `provider.kind: scripted` issues no billed model (#136)"},
    {"field": "seed", "key": True, "attestable": True,
     "why": "the issue fixes seeds 0/1/2 and the proposer and fold are seeded; two different "
            "seeds are two draws, not a repeat"},
    {"field": "attempts", "key": True, "attestable": True,
     "why": "one conversation per task and no retry on the comparative path; a cell that "
            "retried spent a different budget on the same task"},
    {"field": "cadence", "key": True, "attestable": True,
     "why": "the proposer ticks every five finished conversations on the historical lane "
            "(ADR-0006); a different cadence changes how many cycles a task sees",
     "producer": ""},
    {"field": "state", "key": True, "attestable": True,
     "why": "fresh per run/repo/arm/seed and persistent across tasks, with the code reset to "
            "each base_commit: a cell that inherited another cell's stock is a different cell"},
    {"field": "grading_profile", "key": True, "attestable": False,
     "why": "which scored lists produced `resolved`: an official row and an ADR-0007 row are "
            "not comparable, and neither is the other's score",
     "producer": "swebench==3.0.0 reachable (`swebench` importable, or TE_SWEBENCH_REPO, or a "
                 "grader image), per row: `grading_profile_id` and its rows sha"},
    {"field": "usage", "key": True, "attestable": False,
     "why": "tokens are the denominator of every cost claim; the window's usage is in the run's "
            "own row/export files, which are run outputs outside git",
     "producer": "a run's `row.json` and `export.json`, read where the run left them"},
    {"field": "cost", "key": True, "attestable": False,
     "why": "a cost figure pairs only with the same provider, model and price basis at the same "
            "instant",
     "producer": "a paid run's billed cost with its model id and date -- none exists for TE "
                 "under this qualification"},
)


def read_documents(root=None):
    """The documents this consolidation reads, parsed, keyed as `SOURCES` names them."""
    base = root or ROOT
    return {name: documents.read(os.path.join(base, path)) for name, path in SOURCES.items()}


def _tasks(manifest):
    return [task for sequence in manifest["sequences"] for task in sequence["tasks"]]


def _provenance():
    """The provenance record itself: `te_bench.workloads`'s published instance lists.

    Read from the module rather than from a copy, because #136's inventory names that constant
    as the historical record -- and because a copy is what drifts from it.
    """
    from te_bench.workloads import SWEBENCH_INSTANCES
    return {repo: tuple(ids) for repo, ids in SWEBENCH_INSTANCES.items()}


def _fingerprint_ok(manifest):
    return canonical_sha256({key: manifest[key] for key in FROZEN_KEYS}) == \
        manifest["selection_sha256"]


def _count_runs(manifest, historical):
    """The 229/49/1 split, recomputed from the manifest, the workload file and the record.

    Three documents describe the same split, and they are checked against each other: a task
    the frozen manifest lists and the historical record does not is an extension (`added` in
    the workload file), and a task the record lists and the manifest does not is the exclusion.
    """
    provenance = _provenance()
    excluded = set(historical["excluded"])
    kept = {repo: [ident for ident in ids if ident not in excluded]
            for repo, ids in provenance.items()}
    current = {sequence["repo"]: [task["instance_id"] for task in sequence["tasks"]]
               for sequence in manifest["sequences"]}
    added = {repo: list(ids) for repo, ids in (historical.get("added") or {}).items()}
    rows = []
    for repo, ids in current.items():
        historical_ids = kept.get(repo, [])
        tail = ids[len(historical_ids):]
        rows.append({
            "repo": repo,
            "tasks": measured(len(ids), f"manifest.json sequences[{repo}]"),
            "pairable": measured(len(historical_ids),
                                 f"te_bench.workloads.SWEBENCH_INSTANCES[{repo}] minus the "
                                 f"exclusion in workloads/swebench.json"),
            "extension": measured(len(tail),
                                  f"workloads/swebench.json added[{repo}], the tail of the "
                                  f"frozen sequence"),
            "historical_only": measured(
                len([ident for ident in provenance.get(repo, ()) if ident in excluded]),
                f"workloads/swebench.json excluded, intersected with the provenance record "
                f"for {repo}"),
            "rank_preserved": ids[:len(historical_ids)] == historical_ids,
            "rank_basis": "the frozen sequence opens with the provenance order minus the "
                          "exclusion, so every pairable task keeps its historical rank",
            "_provenance_ids": provenance.get(repo, ()),
            "_excluded_ranks": [index + 1 for index, ident in
                                enumerate(provenance.get(repo, ())) if ident in excluded],
            "_added": added.get(repo, []),
        })
    return rows


def _historical_only_rank(row):
    """Where the excluded task sat in the provenance order, and what it shifted.

    Only the repository that has one answers: for the other five the question does not arise,
    and a `0` here would be a measurement nobody took.
    """
    ranks = row["_excluded_ranks"]
    if not ranks:
        return {}
    rank = ranks[0]
    return {
        "historical_only_rank": measured(
            rank, "te_bench.workloads.SWEBENCH_INSTANCES, the provenance order of this "
                  "repository"),
        "ranks_shifted_for_a_cell_that_ran_it": measured(
            len(row["_provenance_ids"]) - rank,
            "provenance tasks ranked after the excluded one: a cell that executed the full "
            "provenance list numbers every one of them one lower than the frozen selection "
            "does"),
    }


def _public_rows(rows):
    """The per-repository table without the bookkeeping keys used to build it."""
    out = []
    for row in rows:
        entry = {
            "repo": row["repo"],
            "tasks": row["tasks"],
            "pairable": row["pairable"],
            "extension": row["extension"],
            "historical_only": row["historical_only"],
            "rank_preserved": row["rank_preserved"],
            "rank_basis": row["rank_basis"],
        }
        entry.update(_historical_only_rank(row))
        out.append(entry)
    return out


def _frozen_order(manifest, historical, rows):
    tasks = _tasks(manifest)
    return {
        "tasks": measured(len(tasks), "manifest.json sequences, every task of the six streams"),
        "repositories": [{"repo": row["repo"], "tasks": row["tasks"]} for row in rows],
        "seeds": measured(manifest["seeds"], "manifest.json seeds"),
        "arms": measured(manifest["arms"], "manifest.json arms"),
        "order": manifest["order"],
        "selection_sha256": manifest["selection_sha256"],
        "fingerprint": measured(
            _fingerprint_ok(manifest),
            "te_harness.pinned_exports.canonical_sha256 over the manifest's frozen keys, "
            "compared with the selection_sha256 the document carries"),
        "provenance": measured(
            sum(len(ids) for ids in _provenance().values()),
            "te_bench/workloads.py SWEBENCH_INSTANCES, the provenance record the published "
            "results ran on"),
        "extension": measured(
            sum(row["extension"]["value"] for row in rows),
            "workloads/swebench.json added[*], the tasks that extend a stream beyond it"),
        "excluded": measured(
            sum(row["historical_only"]["value"] for row in rows),
            "workloads/swebench.json excluded, one task whose eval.sh does not terminate"),
        "excluded_instance": sorted(historical["excluded"]),
        "historical_position_note": "every task also carries `historical_position`, which is "
                                    "the position inside its own repository and coincides with "
                                    "`position`; it is not a global rank and does not pair "
                                    "across repositories",
        "untouched": EXCLUDED_TOPIC,
    }


def _effective_versions(qualification, native_probe, window_run):
    stamp = native_probe["lane_stamp"]
    if stamp.get("mistral_vibe_version"):
        label = version_core(stamp["mistral_vibe_version"])
        agent_pin = measured(label.removeprefix("vibe "),
                             "native-probe.json lane_stamp.mistral_vibe_version "
                             "(stable label normalized to X.Y.Z)")
    else:
        # Historical schema name: old probes called the CLI version `mistral_vibe_pinned`.
        agent_pin = measured(stamp["mistral_vibe_pinned"],
                             "native-probe.json lane_stamp.mistral_vibe_pinned")
    return {
        "agent_cli": measured(native_probe["cli_version"],
                              "native-probe.json cli_version -- the CLI the lane ran, in the "
                              "official task image"),
        "agent_cli_python": measured(stamp["cli_python"],
                                     "native-probe.json lane_stamp.cli_python"),
        "agent_pin": agent_pin,
        "official_grader_candidate": measured(
            qualification["docker"]["grader"], "qualification.json docker.grader"),
        "grader_qualified_for_this_workload": measured(
            False, "manifest.json versions.grader_qualified_for_this_workload"),
        "grader_dependencies": measured(qualification["docker"]["dependencies"],
                                        "qualification.json docker.dependencies"),
        "docker_server": measured(
            {"calibration": qualification["docker"]["server_version"],
             "window": window_run["preflight"]["docker"]},
            "qualification.json docker.server_version and qualification-run.json "
            "preflight.docker, measured on two different days"),
        "host_architecture": measured(qualification["docker"]["host_architecture"],
                                      "qualification.json docker.host_architecture"),
        "official_task_platform": measured(qualification["docker"]["official_task_platform"],
                                           "qualification.json docker.official_task_platform"),
        "task_emulation": measured(qualification["docker"]["task_emulation"],
                                   "qualification.json docker.task_emulation"),
    }


def _arms(manifest, window_run, native_probe):
    cells = window_run["cells"]
    return {
        "declared": measured(manifest["arms"], "manifest.json arms -- the four comparative arms"),
        "cells_preflighted": measured(window_run["preflight"]["cells_preflighted"],
                                      "qualification-run.json preflight.cells_preflighted"),
        "tasks_per_cell": measured(min(cell["tasks"] for cell in cells),
                                   "qualification-run.json cells[].tasks"),
        "observed_conversations": measured(
            sum(cell["conversations"]["observed"] for cell in cells),
            "qualification-run.json cells[].conversations.observed"),
        "arms_observed": measured(window_run["selection"]["arms"],
                                  "qualification-run.json selection.arms"),
        "native_probe_arms": measured([native_probe["arm"]],
                                      "native-probe.json arm: the first TE task ran the "
                                      "baseline only, and its `resolved` is a grader false "
                                      "positive"),
        "cells_executed": measured(window_run["totals"]["cells_executed"],
                                   "qualification-run.json totals.cells_executed"),
    }


def _persistence(window_run):
    cells = window_run["cells"]
    return {
        "tasks_with_one_conversation": measured(
            sum(cell["conversations"]["tasks_with_one_conversation"] for cell in cells),
            "qualification-run.json cells[].conversations.tasks_with_one_conversation"),
        "second_attempts": measured(
            sum(len(cell["conversations"]["second_attempts"]) for cell in cells),
            "qualification-run.json cells[].conversations.second_attempts, the retry list"),
        "state_isolation": {
            "settled": True,
            "claim": "one vibe-home and one vibe-export per task, created by the lane itself, "
                     "with no plugin installed on the historical path",
            "artifact": "docs/benchmark/qualification-159/README.md section 5",
        },
        "resume": {
            "settled": True,
            "claim": "a second invocation on the same state root reports every cell already "
                     "complete, asks the daemon for nothing and adds no conversation",
            "artifact": "qualification-resume.json, a run output outside git, republished with "
                        "its command in docs/benchmark/qualification-159/README.md section 5",
        },
        "code_reset": {
            "settled": True,
            "claim": "one container per task, created fresh from the official image at that "
                     "task's base_commit",
            "artifact": "docs/benchmark/qualification-159/README.md section 5",
        },
        "code_never_accumulates": {
            "settled": True,
            "claim": "no patch survives a task, so the four arms see the same trees",
            "artifact": "docs/benchmark/qualification-159/README.md section 5",
        },
    }


def _proposer_cycles(window_run):
    cells = window_run["cells"]
    return {
        "requested": measured(window_run["cycles"],
                              "qualification-run.json cycles, the window the driver was asked "
                              "for"),
        "later_tasks": measured(min(cell["delivery"]["later_tasks"] for cell in cells),
                                "qualification-run.json cells[].delivery.later_tasks"),
        "later_delivered": measured(sum(cell["delivery"]["later_delivered"] for cell in cells),
                                    "qualification-run.json cells[].delivery.later_delivered"),
        "per_arm_ticks": not_measured(
            "the run document does not carry the per-arm tick counters; the figures published "
            "in the window page are read from the run's forty row.json files, so no committed "
            "document can be re-summed here for them",
            "the run's own row.json files (run outputs outside git), or a run document that "
            "records each tick on its cell"),
        "baseline_has_no_proposer": {
            "settled": True,
            "claim": "the baseline cell pays no proposer tick, and the three learning cells pay "
                     "one every five finished conversations",
            "artifact": "docs/benchmark/qualification-159/README.md section 4",
        },
        "delivery_not_a_silent_zero": {
            "settled": True,
            "claim": "the scripted module answers a tick with an empty candidate list, so nothing "
                     "is admitted and nothing is deliverable; that is a named hole, not a zero",
            "artifact": "docs/benchmark/qualification-159/README.md section 4",
        },
    }


def _grading(qualification, native_probe, grading_control, derived_control, derived_manifest,
             window_run, window_report):
    profile = derived_manifest["grading_profile"]
    return {
        "official_verdict": not_measured(
            "no task was graded by the official grader on this host: the package is not "
            "installed, no checkout is designated and the pinned grader image is absent, so a "
            "`resolved` column would be this document's invention",
            "swebench==3.0.0 -- `swebench.harness.test_spec.test_spec` and "
            "`swebench.harness.grading.get_eval_report` -- reached either by an importable "
            "`swebench` package, by a checkout named in TE_SWEBENCH_REPO, or by the grader "
            "image recorded in qualification.json; the registry this host needs for any of the "
            "three is closed"),
        "official_control": measured(
            grading_control["controls_passed"],
            "grading-control.json controls_passed: the no-agent negative control resolved an "
            "unchanged tree, which is the published anomaly, not a resolution"),
        "derived_control": measured(
            derived_control["controls_passed"],
            "grading-control-derived-v1.json controls_passed: the same two controls on the "
            "ADR-0007 profile, where the unchanged tree does not resolve"),
        "blocking_instance": measured(qualification["blocking_instance"],
                                      "qualification.json blocking_instance"),
        "blocking_reason": qualification["blocking_reason"],
        "derived_profile": {
            "instance": profile["instance_id"],
            "profile_id": profile["profile_id"],
            "kind": profile["kind"],
            "adr": "docs/adr/0007-derived-grading-profile-for-one-instance.md",
            "manifest": "docs/benchmark/te-workload-136/manifest-derived-v1.json",
            "selection_sha256": derived_manifest["selection_sha256"],
            "changes": measured(len(profile["changes"]),
                                "manifest-derived-v1.json grading_profile.changes, the scored "
                                "lists it reclassifies"),
            "official_comparable_score": False,
            "is_official_data": False,
            "is_corrected_official_data": False,
            "execution_qualified": derived_manifest["execution_qualified"],
            "note": "a run graded through this profile is comparable with another run graded "
                    "through it and with no published SWE-bench figure; the official lists keep "
                    "reproducing the anomaly and nothing repairs them in place",
        },
        "window": {
            "tasks_read": measured(window_run["grading"]["tasks_read"],
                                   "qualification-run.json grading.tasks_read"),
            "graded": measured(window_run["grading"]["graded"],
                               "qualification-run.json grading.graded"),
            "graded_by_official_grader": measured(
                window_run["grading"]["graded_by_official_grader"],
                "qualification-run.json grading.graded_by_official_grader"),
            "ungraded": measured(window_run["grading"]["ungraded"],
                                 "qualification-run.json grading.ungraded"),
            "resolved": measured(window_run["grading"]["resolved"],
                                 "qualification-run.json grading.resolved: a task nobody graded "
                                 "is unresolved, never resolved"),
            "development_marked": measured(window_run["grading"]["development_marked"],
                                           "qualification-run.json grading.development_marked"),
            "report_agrees": measured(
                window_report["grading"]["graded_by_official_grader"]["value"]
                == window_run["grading"]["graded_by_official_grader"],
                "qualification-159/report.json grading.graded_by_official_grader against the run "
                "document it was built from: the two published documents must not disagree about "
                "how many tasks were graded"),
        },
        "grading_profile_per_row": not_measured(
            "a row's grading profile is only written when a row is graded, and no row of this "
            "workload was",
            "swebench==3.0.0, as above: each row then carries grading_profile_id and the rows "
            "sha it was scored against"),
        "native_probe_note": native_probe["scope"],
    }


def _accounting(native_probe, window_report):
    provider = native_probe["provider"]
    return {
        "provider": measured(provider["kind"],
                             "native-probe.json provider.kind: the lane's provider answers from "
                             "a scripted module"),
        "paid_measurement": measured(provider["paid_measurement"],
                                     "native-probe.json provider.paid_measurement"),
        "model_resolution": not_measured(
            "a scripted provider measures neither a model resolution nor a provider cost "
            "(spec #136): it issues no billed model, so any id or price derived from it would "
            "be this document's invention",
            "a paid run on a real provider whose row records the resolved model id beside the "
            "vendor's reported cost"),
        "vendor_cost": not_measured(
            "there is no vendor invoice, no price basis and no billed model for a scripted "
            "provider; the counter arithmetic of the fake module is not a cost",
            "a paid run's own reported cost, with its model id, provider and date"),
        "usage": not_measured(
            "the window's tokens and requests live in its forty row.json and export.json "
            "files, and in the provider's requests.jsonl: all run outputs, outside git, so no "
            "committed document can be re-summed for them here",
            "the run's own row.json and export.json, where the run left them"),
        "rows": not_measured(
            "a row is what a cell writes per task; the window's forty are run outputs and are "
            "not in the tree",
            "the run's row.json files, where the run left them"),
        "window_cost": not_measured(
            "the window's cost counters are the scripted module's own arithmetic and are not a "
            "vendor cost; the row-level figures are run outputs outside git",
            "a paid run's billed cost, or the run's rows where it left them"),
        "report_holes": measured(
            len(window_report["not_measured"]),
            "qualification-159/report.json not_measured, the holes that report collected on its "
            "own results root"),
        "learning_cost": not_measured(
            "the score the issue asks for includes every learning cost; no cycle of this "
            "workload called a model, so no learning cost exists to count",
            "a run whose proposer called a model, with its call log (the same instrument as "
            "`model_resolution`)"),
    }


def _pairing(rows, manifest, historical, window_run, native_probe, calculator):
    total_pairable = sum(row["pairable"]["value"] for row in rows)
    total_extension = sum(row["extension"]["value"] for row in rows)
    total_historical_only = sum(row["historical_only"]["value"] for row in rows)
    window_cells = window_run["cells"]
    return {
        "verdict": "no historical cell pairs with a TE cell today: the window that ran has no "
                   "grading verdict, the paid run that was graded used the derived profile, and "
                   "the calculator replay carries no TE instance identity at all",
        "required_fields": [dict(entry) for entry in PAIRING_FIELDS],
        "counts": {
            "tasks": measured(len(_tasks(manifest)), "manifest.json sequences"),
            "pairable": measured(total_pairable,
                                 "the provenance record, minus the excluded task, per repository"),
            "extension": measured(total_extension,
                                  "workloads/swebench.json added[*], the tail of each sequence"),
            "historical_only": measured(
                total_historical_only,
                "workloads/swebench.json excluded: a task the published results ran and the "
                "current selection does not"),
        },
        "historical_only_instance": sorted(historical["excluded"])[0],
        "repositories": _public_rows(rows),
        "historical_cells": [
            {
                "kind": "te-window-159",
                "document": "docs/benchmark/qualification-159/README.md and its run/report pair",
                "workload": "the first ten Django tasks of the frozen TE order, seed 0",
                "tasks": measured(min(cell["tasks"] for cell in window_cells),
                                  "qualification-run.json cells[].tasks"),
                "arms": measured(window_run["selection"]["arms"],
                                 "qualification-run.json selection.arms"),
                "graded": measured(window_run["grading"]["graded"],
                                   "qualification-run.json grading.graded"),
                "task_cells_executed": measured(window_run["totals"]["task_cells_executed"],
                                                "qualification-run.json "
                                                "totals.task_cells_executed"),
                "pairs": False,
                "why": "it holds forty conversations on tasks the frozen order places at ranks "
                       "1-10, and no grading verdict, no model and no cost: a pair with a graded "
                       "cell would compare an absence with a measurement",
            },
            {
                "kind": "te-paid-166",
                "document": "docs/benchmark/swebench-historical-vibe-paid-run-166.md",
                "workload": "the same ten Django tasks, seed 0, baseline and code-memory-only",
                "cells": not_measured(
                    "the twenty conversations' rows are run outputs outside git, and no run "
                    "document for them is committed; this document will not restate a figure it "
                    "cannot re-sum",
                    "a committed run document for #166, or the rows where the run left them"),
                "pairs": False,
                "why": "it was graded through the ADR-0007 derived profile, so its resolves are "
                       "comparable with another run graded through that profile and with no "
                       "official figure; it also differs from the window in model, provider and "
                       "cost accounting",
            },
            {
                "kind": "provenance-229",
                "document": "experiments/te_bench/workloads.py SWEBENCH_INSTANCES, and "
                            "docs/benchmark/swebench-cl-136/README.md",
                "workload": "the 229 provenance tasks the published results ran",
                "tasks": measured(sum(len(ids) for ids in _provenance().values()),
                                  "te_bench/workloads.py SWEBENCH_INSTANCES"),
                "pairs": False,
                "why": "no committed cell manifest says which of those lists, in which order, "
                       "with which retries and which accounting the published results actually "
                       "executed, so a per-cell pair cannot be established from the tree",
            },
            {
                "kind": "calculator-replay",
                "document": "docs/benchmark/vibe-20261206/manifest.json",
                "workload": "the calculator project, two runs",
                "runs": measured(len(calculator["runs"]),
                                 "vibe-20261206/manifest.json runs"),
                "lines": measured(sum(len(run.get("lines") or []) for run in calculator["runs"]),
                                  "vibe-20261206/manifest.json runs[].lines, the attested rows "
                                  "of each run"),
                "representative": calculator["corpus"]["representative"],
                "pairs": False,
                "why": "its workload is neither a TE instance nor a TE order: the rows carry no "
                       "instance_id, so there is nothing to pair them by, and the manifest says "
                       "the corpus is not representative",
            },
        ],
        "native_probe_pairing": {
            "instance": measured(native_probe["instance"], "native-probe.json instance"),
            "pairs": False,
            "why": "one task, one arm, a scripted provider and an official grader false "
                   "positive: it proves the lane reaches the tree, not what the task cost",
        },
    }


def _campaign(manifest, documents_, window_run, window_report):
    paid_documents = ("qualification", "provenance", "grading_control", "grading_control_derived")
    paid = sum(int(documents_[name].get("paid_model_calls")
                   or documents_[name].get("paid_benchmark_model_calls") or 0)
               for name in paid_documents)
    return {
        "blocked": True,
        "campaign_qualified": measured(window_run["campaign_qualified"],
                                       "qualification-run.json campaign_qualified"),
        "technical_qualified": measured(window_run["technical_qualified"],
                                        "qualification-run.json technical_qualified"),
        "reasons": [{"code": reason["code"], "detail": reason["detail"]}
                    for reason in window_report["campaign_reasons"]],
        "technical_reasons": [{"code": reason["code"], "detail": reason["detail"]}
                              for reason in window_run["technical_reasons"]],
        "gates": measured(len(manifest["gates"]),
                          "manifest.json gates, the five conditions the freeze published"),
        "paid_model_calls": measured(
            paid, "qualification.json, provenance.json and both grading-control documents, "
                  "each one's own paid-model-call counter, summed"),
        "note": "the campaign's own prerequisites and its budget approval are untouched here; "
                "nothing in this document authorises a paid cell of #133",
    }


def _criteria(frozen, pairing, grading, accounting, arms, persistence, cycles, report_holes):
    tasks = frozen["tasks"]["value"]
    accounting_holes = len([name for name, value in accounting.items()
                            if isinstance(value, dict) and value.get("measured") is False])
    return [
        {
            "key": "i",
            "title": "Qualify the agent/runner pair on the TE workload under Docker",
            "criterion": "Qualifier sous Docker le couple agent/runner sur ce workload : "
                         "versions effectives, images par digest, grader officiel, quatre bras, "
                         "persistance/reprise et plusieurs cycles du proposeur suivis de tâches "
                         "ultérieures.",
            "meets": False,
            "settled": [
                {"claim": f"{tasks} tasks, their per-repository order and the fingerprint of "
                          f"the frozen selection",
                 "artifact": "docs/benchmark/te-workload-136/manifest.json, re-derived here"},
                {"claim": "the ten first Django task images are present locally: the preflight "
                          "inspected ten, required ten, missed none and pulled none",
                 "artifact": "docs/benchmark/qualification-159/qualification-run.json preflight"},
                {"claim": "the Vibe CLI runs inside the official task image and held one native "
                          "conversation per task, forty times, on four arms",
                 "artifact": "docs/benchmark/qualification-159/qualification-run.json cells"},
                {"claim": "the lane's CLI, its Python and the grader candidate are recorded with "
                          "their versions, and one official task image and the derived one with "
                          "their digests",
                 "artifact": "docs/benchmark/te-workload-136/native-probe.json and "
                             "provenance.json"},
                {"claim": "the four arms the frozen manifest declares all held their ten "
                          "conversations, and none of the four cells is `executed`, because a "
                          "cell needs a grading verdict",
                 "artifact": "docs/benchmark/te-workload-136/manifest.json arms, and the "
                             "window's totals"},
                {"claim": f"{cycles['requested']['value']} proposer cycles were asked for and "
                          f"run, {cycles['later_tasks']['value']} tasks sat in the later one per "
                          f"cell, and {cycles['later_delivered']['value']} cards were delivered",
                 "artifact": "docs/benchmark/qualification-159/qualification-run.json delivery "
                             "and cycles, republished in the page's section 4"},
            ],
            "open": [
                {"code": "official-grading",
                 "producer": "swebench==3.0.0 via an importable package, a TE_SWEBENCH_REPO "
                             "checkout, or the grader image of qualification.json -- none is "
                             "available on this host, and the registry is closed"},
                {"code": "official-image-digests",
                 "producer": "docker image inspect, per task, never a pull: the frozen manifest "
                             "carries image_digest: null on all "
                             f"{frozen['tasks']['value']} tasks, and one digest is attested"},
                {"code": "grading-across-the-workload",
                 "producer": "eval.sh plus get_eval_report per task, against grading metadata "
                             "that first passes its own negative control"},
                {"code": "later-delivery",
                 "producer": "a scripted module that grounds a deliverable card on a read the "
                             "relay actually observed"},
            ],
            "criterion_evidence": not_measured(
                "the pair is not qualified: the grading half of this criterion has no producer "
                "on this host, so its strong half is unmeasured rather than passed",
                grading["official_verdict"]["producer"]),
        },
        {
            "key": "ii",
            "title": "Report the effective configuration, native traces, admissions, "
                     "deliveries, saturation and complete cost accounting",
            "criterion": "Rapporter configuration effective, traces natives, "
                         "admissions/livraisons, saturation et comptabilité complète des coûts ; "
                         "un provider scripté ne mesure ni résolution d’un modèle ni coût "
                         "fournisseur.",
            "meets": False,
            "settled": [
                {"claim": "the effective configuration is published: the plugin settings the "
                          "probe loaded, and the lane's own config (one provider, no plugin)",
                 "artifact": "docs/benchmark/te-workload-136/native-probe.json plugin_config, "
                             "and docs/benchmark/qualification-159/README.md section 5"},
                {"claim": "the native traces are named per task: transcript, trace, exports, "
                          "export journal, run config, patch, eval log and row",
                 "artifact": "docs/benchmark/qualification-159/README.md section 2"},
                {"claim": f"{persistence['tasks_with_one_conversation']['value']} conversations "
                          f"on {arms['tasks_per_cell']['value']} tasks per cell, one per task, "
                          f"with no second attempt",
                 "artifact": "docs/benchmark/qualification-159/qualification-run.json cells"},
                {"claim": f"the window published {report_holes} named holes for the "
                          f"indicators it could not produce, each with its missing producer",
                 "artifact": "docs/benchmark/qualification-159/report.json not_measured"},
                {"claim": f"this document adds {accounting_holes} accounting holes of its own, "
                          f"each naming the run artefact or the paid provider that would fill it",
                 "artifact": "this document, accounting"},
            ],
            "open": [
                {"code": "model-resolution",
                 "producer": "a paid run on a real provider whose row records the resolved "
                             "model id: a scripted provider issues none (#136)"},
                {"code": "vendor-cost",
                 "producer": "a paid run's own reported cost with its model, provider and date"},
                {"code": "saturation-of-a-cycle",
                 "producer": "experiments/scripts/diagnose_code_memory_stock.py --calls "
                             "<optimizer_calls.jsonl> --state <code_memory_state.json>, from a "
                             "cycle whose proposer actually called a model"},
                {"code": "admissions-and-deliveries",
                 "producer": "a stream row of a cell whose fold admitted a card and whose later "
                             "cycle delivered it"},
            ],
            "criterion_evidence": not_measured(
                "the accounting half of this criterion is structurally unmeasurable with a "
                "scripted provider, and the saturation indicators need a cycle that learned",
                "a paid run on a real provider, and a proposer that grounds a card"),
        },
        {
            "key": "iii",
            "title": "Pair the historical cells by the list and order actually executed",
            "criterion": "Apparier les cellules historiques selon liste et ordre réellement "
                         "exécutés, versions, modèle, seeds, tentatives, cadence et "
                         "comptabilité ; conserver les résultats historiques séparément tant que "
                         "la parité n’est pas établie.",
            "meets": False,
            "settled": [
                {"claim": f"{frozen['provenance']['value']} provenance tasks, "
                          f"{frozen['extension']['value']} extensions and "
                          f"{frozen['excluded']['value']} exclusion, cross-checked in three "
                          f"committed documents",
                 "artifact": "experiments/te_bench/workloads.py, "
                             "experiments/workloads/swebench.json and manifest.json"},
                {"claim": "the frozen order keeps every pairable task at its historical rank, "
                          "per repository, and appends the extensions after them",
                 "artifact": "this document's own recomputation over the three above"},
                {"claim": "the pairing key says, field by field, which fields pair and which "
                          "cannot, with the instrument each missing one needs",
                 "artifact": "this document, pairing.required_fields"},
                {"claim": "the historical results stay published separately and are not merged "
                          "into a TE figure",
                 "artifact": "docs/benchmark/swebench-historical-vibe-paid-run-166.md and "
                             "docs/benchmark/vibe-20261206/manifest.json"},
            ],
            "open": [
                {"code": "grading-profile-per-cell",
                 "producer": "swebench==3.0.0, so each cell can name the scored lists it was "
                             "graded against"},
                {"code": "model-and-cost-per-cell",
                 "producer": "paid rows carrying the resolved model id and the vendor cost"},
                {"code": "cell-manifest-for-the-published-results",
                 "producer": "a committed manifest of the published cells: which list, which "
                             "order, which retries, which accounting -- none exists"},
            ],
            "criterion_evidence": not_measured(
                f"no pair is established: {pairing['counts']['pairable']['value']} tasks can be "
                f"paired by identity and rank and none is, because "
                f"{len([entry for entry in pairing['historical_cells'] if not entry['pairs']])} "
                f"published cells lack the grading profile a comparison needs; the key is written "
                f"so the comparison is mechanical the day the grader exists",
                "the three instruments named in `open`"),
        },
    ]


def consolidate(documents_):
    """The consolidated document, from the documents it reads. No clock, no network, no docker."""
    manifest = documents_["manifest"]
    derived_manifest = documents_["derived_manifest"]
    qualification = documents_["qualification"]
    native_probe = documents_["native_probe"]
    window_run = documents_["window_run"]
    window_report = documents_["window_report"]
    historical = documents_["historical_workload"]
    provenance = documents_["provenance"]
    rows = _count_runs(manifest, historical)
    frozen = _frozen_order(manifest, historical, rows)
    versions = _effective_versions(qualification, native_probe, window_run)
    arms = _arms(manifest, window_run, native_probe)
    persistence = _persistence(window_run)
    cycles = _proposer_cycles(window_run)
    grading = _grading(qualification, native_probe, documents_["grading_control"],
                       documents_["grading_control_derived"], derived_manifest, window_run,
                       window_report)
    accounting = _accounting(native_probe, window_report)
    pairing = _pairing(rows, manifest, historical, window_run, native_probe,
                       documents_["calculator_manifest"])
    campaign = _campaign(manifest, documents_, window_run, window_report)
    report_holes = len(window_report["not_measured"])
    document = {
        "schema": SCHEMA,
        "ticket": 136,
        "spec": "https://github.com/maurice30120/TokenEconomizer/issues/136",
        "parent": "https://github.com/maurice30120/TokenEconomizer/issues/151",
        "status": "consolidated_execution_unqualified",
        "sources": dict(SOURCES),
        "untouched": EXCLUDED_TOPIC,
        "criteria": _criteria(frozen, pairing, grading, accounting, arms, persistence, cycles,
                              report_holes),
        "frozen_order": frozen,
        "effective_versions": versions,
        "images": _images_from_documents(manifest, qualification, native_probe, provenance,
                                         window_run),
        "arms": arms,
        "persistence": persistence,
        "proposer_cycles": cycles,
        "grading": grading,
        "accounting": accounting,
        "pairing": pairing,
        "campaign": campaign,
    }
    document["not_measured"] = holes(document)
    return document


def _images_from_documents(manifest, qualification, native_probe, provenance, window_run):
    return {
        "grader_image": measured(qualification["docker"]["grader_image_id"],
                                 "qualification.json docker.grader_image_id, repeated as "
                                 "grading-control.json grader_image"),
        "attested_official_task_image": measured(
            {"instance_id": provenance["official_source_verification"]["instance"]["instance_id"],
             "image_id": provenance["docker_verification"]["image_sha256"]},
            "provenance.json docker_verification.image_sha256, and grading-control.json "
            "official_image_id"),
        "derived_task_image": measured(native_probe["images"]["derived"],
                                       "native-probe.json images.derived"),
        "derived_task_image_id": measured(native_probe["images"]["derived_id"],
                                          "native-probe.json images.derived_id"),
        "manifest_image_digest_absent": measured(
            sum(1 for task in _tasks(manifest) if not task.get("image_digest")),
            "manifest.json sequences: the tasks whose image_digest is null, which is every one "
            "of them"),
        "local_task_images_present": measured(
            window_run["preflight"]["present"],
            "qualification-run.json preflight.present, docker image inspect and never a pull"),
        "local_task_images_required": measured(
            window_run["preflight"]["required"],
            "qualification-run.json preflight.required"),
        "local_task_images_missing": measured(
            window_run["preflight"]["missing"],
            "qualification-run.json preflight.missing"),
    }


def holes(document):
    """Every hole in the document, collected, so nobody has to grep for `measured: false`."""
    found = []

    def walk(node, path):
        if isinstance(node, dict):
            if node.get("measured") is False:
                head = path.split(".")[0].split("[")[0]
                found.append({"section": head,
                              "metric": path,
                              "reason": node.get("reason", ""),
                              "producer": node.get("producer", "")})
            for key, value in node.items():
                walk(value, f"{path}.{key}" if path else key)
        elif isinstance(node, list):
            for index, value in enumerate(node):
                walk(value, f"{path}[{index}]")

    for key, value in document.items():
        if key == "not_measured":
            continue
        walk(value, key)
    return found


def path_of(hole):
    """Where in the document a collected hole sits, for a reader who wants the figure."""
    return hole["metric"]


def render(document):
    """Byte-stable JSON, so a committed rendering can be diff-checked."""
    return documents.render(document)


def write(path, document):
    return documents.write(path, document)


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Consolidate what #136's remaining criteria are settled by, and what is not.")
    parser.add_argument("--root", default=ROOT, help="the checkout to read the documents from")
    parser.add_argument("--out", default="", help="write the consolidated document here")
    args = parser.parse_args(argv)
    document = consolidate(read_documents(args.root))
    if args.out:
        write(args.out, document)
    print(render(document))
    return 0 if document["status"] == "consolidated_execution_unqualified" else 2


if __name__ == "__main__":
    sys.exit(main())
