"""The free preflight of the short xarray series, and the plan it submits (#197, spec #174).

Spec #174 runs ten consecutive tasks of the frozen TE selection -- `pydata/xarray`, positions
12 to 21 -- as two paired series, `baseline` and `code-memory-only`, one seed, in DEVELOPMENT
mode, so that a later paid run can measure whether a Code Memory learned on one task is
delivered during another. This module is the preparation half: it freezes the window, asks the
gates that already exist whether this lane may run at all, preflights the ten images without
pulling one, and writes the plan a maintainer has to approve before the first paid call.

Everything it answers is answered by a module that already owned that answer, and nothing here
re-derives one:

* the window is `docs/benchmark/te-workload-136/manifest.json`'s own `position` field, read
  through `four_arm_qualification.Selection.positions` -- never a hand-typed list and never a
  slice of a tasks file;
* "may this lane run?" is `te_bench.qualification`'s answer about
  `vibe/te_harness.vibe_swebench:make_runner/historical-no-plugin`, which is `qualified: false`
  and `campaign: false`: this series is a development run by construction, and the record says
  so instead of implying otherwise;
* "may this document spend?" is `te_harness.campaign_plan`'s verdict on the committed plan,
  recorded even though a development run does not consult it (#157 says so out loud);
* the image question is `four_arm_qualification.image_preflight`, whose `docker image
  inspect` never pulls: an absent image is recorded `pending` with its reason, never
  `executed`, so this preflight can leave the ten tasks executable for the execution ticket;
* the spend estimate is priced with `tokeneconomizer.api_pricing`'s published Mistral rates on
  measured token volumes, never on a vendor figure somebody remembered.

**What it deliberately does not do.** It does not pull, build or retag an image; it does not
call a model (`paid_model_calls` is 0 and `usd` is 0); it does not mark a task `executed`; and
it does not write under the execution roots, which are named here and created there (#184:
preflight state and execution state stay apart until the state is proven preserved).

    PYTHONPATH=experiments:. python -m te_harness.window_preflight
"""
import argparse
import json
import os
import sys

from tokeneconomizer import api_pricing

from . import campaign_plan, documents, four_arm_qualification
from te_bench import comparative, qualification, mechanism_arms

__all__ = [
    "SCHEMA", "TICKET", "SPEC", "REPO", "POSITIONS", "ARMS", "SEED", "CYCLES", "AGENT",
    "RUNNER", "MODEL", "PACKAGE", "SELECTION_PATH", "PREFLIGHT_PATH", "PREFLIGHT_STATE_ROOT",
    "PREFLIGHT_RESULTS_ROOT", "EXECUTION_STATE_ROOT", "EXECUTION_RESULTS_ROOT", "CAP_USD",
    "CORPUS", "WindowRefusal", "freeze", "proposer_ticks", "spend_estimate", "gates",
    "grading_profile", "launch_plan", "build", "render", "write", "main",
]

SCHEMA = 1
TICKET = 197
SPEC = 174

_EXPERIMENTS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_ROOT = os.path.dirname(_EXPERIMENTS)
MANIFEST = four_arm_qualification.MANIFEST
WORKLOAD = four_arm_qualification.WORKLOAD
DERIVED_MANIFEST = os.path.join(_ROOT, "docs", "benchmark", "te-workload-136",
                                "manifest-derived-v1.json")
GRADING_PIN = os.path.join(_ROOT, "docs", "benchmark", "te-workload-136",
                           "grading-control-derived-v1.json")
ADR = os.path.join(_ROOT, "docs", "adr", "0007-derived-grading-profile-for-one-instance.md")

# The window spec #174 froze, named the way the frozen selection names it: a repository and a
# range of its own 1-based `position`s. The ids are READ from the manifest, so the ten tasks
# below nothing -- this module holds no list of them.
REPO = "pydata/xarray"
POSITIONS = (12, 21)

# The two paired arms, in comparison order, and the seed the spec fixes. `code-memory-only` is
# `baseline` plus Code Memory (tool pruning and the loop guard off); both are members of
# `te_bench.mechanism_arms.FOUR_ARMS`, which is what the runner validates.
ARMS = ("baseline", "code-memory-only")
SEED = 0

# One pass over the window, one conversation per task, no retry: `cycles` is how many passes
# the runner makes, and this series makes one. The proposer cadence is not a pass -- it ticks
# inside the code-memory-only arm, which is why `proposer_ticks` is the figure that moves.
CYCLES = 1
AGENT = "vibe"
RUNNER = "te_harness.vibe_swebench:make_runner"

# The only model `tokeneconomizer.api_pricing` prices, and the one #166 ran this lane on.
MODEL = "deepseek-v4-1-flash-1017"

PACKAGE = os.path.join(_ROOT, "docs", "benchmark", "xarray-window-174")
SELECTION_PATH = os.path.join(PACKAGE, "selection.json")
PREFLIGHT_PATH = os.path.join(PACKAGE, "preflight.json")

# Two root pairs, never one (#184 does not yet guarantee that execution state survives a
# preflight, so the preflight may not touch it). Both are outside the checkout: none of this is
# a run output and none of it may land in the tree.
PREFLIGHT_STATE_ROOT = "/tmp/te174-preflight/state"
PREFLIGHT_RESULTS_ROOT = "/tmp/te174-preflight/results"
EXECUTION_STATE_ROOT = "/tmp/te174-run/state"
EXECUTION_RESULTS_ROOT = "/tmp/te174-run/results"

# What the maintainer is asked to authorize, and not a dollar more: ten times the estimate
# below, and well under the 15 USD cap #166 spent 0.6502 USD of.
CAP_USD = 5.0

# The measured corpus this estimate is priced from: 21 finished task-runs in each of the two
# arms of THIS lane on THIS model, committed because the tests that reconcile it pin its
# figures (`experiments/tests/test_vibe_row_reconciliation.py`, 0.477627 / 0.485642 USD).
CORPUS = os.path.join(_EXPERIMENTS, "tests", "fixtures", "vibe-20261206-rows.jsonl")


class WindowRefusal(RuntimeError):
    """This window may not be prepared, and the reason has a stable name.

    `code` is `roots-not-distinct` when the preflight would write where the execution writes,
    and `no-measurement` when the corpus the estimate is priced from holds nothing to price.
    Neither is a smaller result: a preflight that guesses at either would authorize a run on a
    figure nobody measured.
    """

    code = "roots-not-distinct"

    def __init__(self, message, code=None):
        super().__init__(message)
        if code:
            self.code = code

    def as_dict(self):
        return {"code": self.code, "message": str(self)}


def _display(path):
    """A path as a committed document carries it; the rule the run documents already use.

    `four_arm_qualification._display` shows anything inside the checkout relative and anything
    outside it as given, because a reader reproducing a command needs the absolute path. It is
    imported rather than copied: two relpath rules are two answers to one question.
    """
    return four_arm_qualification._display(path)


def _task_rows(manifest):
    """`{instance_id: manifest task}` for a workload manifest, in the document's own order."""
    return {task.get("instance_id"): task
            for sequence in (manifest.get("sequences") or [])
            for task in (sequence.get("tasks") or [])}


def freeze(selection=None, positions=POSITIONS, repo=REPO):
    """The frozen window: the tasks at `positions` of `repo`, with the digests that pin them.

    The selection is derived from the manifest every time -- the ids, the `base_commit`, the
    official image and the statement and grader digests -- and the document carries no
    timestamp, so a regeneration is byte-identical and a diff on it is a real drift.

    The statement digest is what makes "the same statement in both arms" checkable: both arms
    are handed the same row of the same tasks file, so a run whose two arms disagree on a
    statement digest disagrees with this document.
    """
    selection = selection if selection is not None else four_arm_qualification.load_selection()
    order = selection.positions(repo, *positions)
    held = {task.get("instance_id"): task for task in selection.tasks}
    manifest = documents.read(selection.manifest_path)
    return {
        "schema": SCHEMA,
        "ticket": TICKET,
        "spec": SPEC,
        "repository": repo,
        "positions": [int(positions[0]), int(positions[1])],
        "count": len(order),
        "order": list(order),
        "tasks": [{"instance_id": instance_id,
                   "position": int(held[instance_id].get("position") or 0),
                   "dataset": held[instance_id].get("dataset") or "",
                   "base_commit": held[instance_id].get("base_commit") or "",
                   "image_tag": held[instance_id].get("image_tag") or "",
                   "problem_statement_sha256": held[instance_id].get(
                       "problem_statement_sha256") or "",
                   "grader_fields_sha256": held[instance_id].get("grader_fields_sha256") or ""}
                  for instance_id in order],
        "selection": {
            "manifest": _display(selection.manifest_path),
            "manifest_selection_sha256": manifest.get("selection_sha256") or "",
            "workload": _display(selection.workload_path),
            "workload_slice": f"groups[{repo!r}][{int(positions[0]) - 1}:{int(positions[1])}]",
            "selector": "four_arm_qualification.Selection.positions",
        },
        "note": ("Generated from the frozen selection by "
                 "`python -m te_harness.window_preflight`; the ids are the manifest's, never "
                 "hand-typed. Regenerate it rather than editing it."),
    }


def proposer_ticks(conversations, every=mechanism_arms.PROPOSE_EVERY, last_propose=-1):
    """The finished conversations at which the proposer ticks, counted the way the code counts.

    `tokeneconomizer.microskills.distiller` advances `now` once per folded conversation and
    ticks when `now - last_propose >= PROPOSE_EVERY`, with `last_propose` starting at -1. A
    cadence of five therefore first fires on the FOURTH finished conversation and then every
    five -- the count `experiments/qualification.json` attests for this lane ("the fourth
    finished conversation (last_propose starts at -1)"), not one tick per five tasks.

    Nothing here forces the first cycle, and nothing here reports one as observed: a preflight
    that has run nothing says `ticks_observed: 0` beside this count.
    """
    ticks, last = [], int(last_propose)
    for conversation in range(1, int(conversations) + 1):
        if conversation - last >= int(every):
            ticks.append(conversation)
            last = conversation
    return ticks


def _corpus_rows(corpus=CORPUS):
    """The committed corpus, per arm: only the `row.json` lines, never a stream line."""
    rows = {}
    with open(corpus, encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            entry = json.loads(line)
            if not str(entry.get("path", "")).endswith("/row.json"):
                continue
            row = json.loads(entry["text"])
            rows.setdefault(str(row.get("arm") or ""), []).append(row)
    return rows


def spend_estimate(task_runs=None, corpus=CORPUS):
    """What the series would cost, priced from measured task-runs and published rates.

    The basis, stated because a figure nobody can check is worse than no figure:

    * **agent spend** is the mean `api_cost_estimate.usd` of the committed December-6 corpus,
      one mean per arm, over 21 finished task-runs each, on this lane and this model
      (`experiments/tests/fixtures/vibe-20261206-rows.jsonl`). The unit is one task-run: one
      task, one conversation, one arm -- no retry, so no second run to pay for.
    * **proposer spend** is `len(ticks) * per_tick_tokens * rate`, and nothing else.
      `per_tick_tokens` is the mean `optimizer_tokens` of the corpus's code-memory-only rows
      whose figure is NON-ZERO -- 4 of its 21 rows, which is the divisor as well as the sum --
      and `rate` is the dearest published one (`MISTRAL_RATES[...]['output']`), so the figure is
      an upper bound rather than a guess. That mean is a per-TICK volume only because in this
      corpus a row is one finished conversation and therefore carries at most one tick: at
      cadence 5 over 21 conversations the ticks are 4, 9, 14 and 19, which is exactly those four
      rows (`experiments/tests/test_xarray_window_preflight.py` checks the two against each
      other). A row that folded two conversations would make the mean per ROW, and the figure
      would then be too big by the ticks that row carried -- the divisor is published with it
      (`proposer.tick_rows`) so a corpus that changes that can be spotted.
    * the result is an **order of magnitude**, not a quote: the corpus is Web-Bench smoke work,
      so a SWE-bench task may cost several times more. The cross-check recorded beside it is
      #166's ten Django tasks on this lane, whose two arms came to 0.2180 and 0.1950 USD.
    """
    task_runs = int(task_runs if task_runs is not None else 10 * len(ARMS))
    per_arm_runs = task_runs // len(ARMS)
    rows = _corpus_rows(corpus)
    per_task = {}
    for arm in ARMS:
        known = [(row.get("api_cost_estimate") or {}).get("usd")
                 for row in rows.get(arm) or []]
        known = [value for value in known if isinstance(value, (int, float))]
        if not known:
            raise WindowRefusal(
                f"no-measurement: {os.path.basename(corpus)} holds no priced task-run for arm "
                f"{arm!r}, so the estimate would be a guess about spend", code="no-measurement")
        per_task[arm] = round(sum(known) / len(known), 6)
    agent = round(sum(per_task[arm] * per_arm_runs for arm in ARMS), 6)
    ticks = proposer_ticks(per_arm_runs, mechanism_arms.PROPOSE_EVERY)
    measured = rows.get("code-memory-only") or []
    # The rows that spent anything on the proposer ARE the ticks of this corpus (one finished
    # conversation per row, cadence 5), so their mean is a per-tick volume -- and the divisor is
    # published beside it, because that is the assumption a different corpus could break.
    volumes = [float(row.get("optimizer_tokens") or 0) for row in measured]
    volumes = [value for value in volumes if value > 0]
    per_tick_tokens = round(sum(volumes) / len(volumes), 4) if volumes else 0.0
    rate = api_pricing.MISTRAL_RATES[MODEL]["output"]
    proposer = round(len(ticks) * per_tick_tokens * rate / 1e6, 6)
    return {
        "unit": ("USD per task-run (one task, one conversation, one arm) and per finished "
                 "conversation for the proposer"),
        "task_runs": task_runs,
        "task_runs_per_arm": per_arm_runs,
        "agent": {
            "usd": agent,
            "per_task_usd": per_task,
            "basis": (f"measured per-task agent spend on this lane and model in "
                      f"{_display(corpus)} (21 finished task-runs per arm, priced there by "
                      f"tokeneconomizer.api_pricing)"),
        },
        "proposer": {
            "ticks": len(ticks),
            "at_conversations": list(ticks),
            "per_tick_tokens": per_tick_tokens,
            "tick_rows": len(volumes),
            "measured_rows": len(measured),
            "usd": proposer,
            "basis": (f"the mean optimizer_tokens of the {len(volumes)} of {len(measured)} "
                      f"code-memory-only rows of the corpus that spent anything on the proposer "
                      f"(one finished conversation per row, at most one tick each), times the "
                      f"{len(ticks)} tick(s) this window would fire, at MISTRAL_RATES[{MODEL!r}]"
                      f"['output'] ({rate} USD/M), the dearest published rate: an upper bound"),
        },
        "usd": round(agent + proposer, 6),
        "order_of_magnitude": True,
        "cross_check": {
            "source": "docs/benchmark/swebench-historical-vibe-paid-run-166.md",
            "agent_usd": round(0.2180 + 0.1950, 4),
            "basis": ("the same lane and model on ten Django tasks, two arms: 0.2180 USD "
                      "baseline and 0.1950 USD code-memory-only, measured there. That page also "
                      "publishes 0.6502 USD of total spend of a 15 USD cap, which this module "
                      "does not decompose"),
        },
        "limits": [
            "the corpus is Web-Bench `calculator` smoke work: a SWE-bench task is larger, which "
            "is why the total is a lower bound to read as an order of magnitude",
            "cache-read rates apply to the corpus rows as they were recorded; a different cache "
            "mix moves the agent figure",
            "grading, image pulls and the Docker daemon are not model spend and are not in this "
            "figure",
        ],
    }


def gates(matrix=None, plan_path=None):
    """The two gates that already exist, asked rather than restated.

    The lane question is `te_bench.qualification`'s, asked in development mode because
    `vibe/te_harness.vibe_swebench:make_runner/historical-no-plugin` is `qualified: false` and
    `campaign: false`: the answer this record publishes is "a development run may proceed, and
    it is not a qualification". The spend question is `te_harness.campaign_plan`'s verdict on
    the committed plan; a development run does not consult it (#157 says so out loud), so its
    verdict is recorded as what a CAMPAIGN would be told today, with `consulted: false`.
    """
    plan_path = plan_path or campaign_plan.PLAN_PATH
    decision = qualification.decide(agent=AGENT, runner=RUNNER,
                                    configuration=comparative.PROTOCOL,
                                    development=True, matrix=matrix)
    verdict = campaign_plan.assess(campaign_plan.load(plan_path))
    return {
        "lane": dict(decision.as_dict(),
                     source=_display(qualification.MATRIX_PATH),
                     asked="te_bench.qualification.decide(development=True)",
                     development_authorized=bool(decision.development)),
        "campaign_plan": {
            "path": _display(plan_path),
            "verdict": verdict.verdict,
            "codes": sorted({finding.code for finding in verdict.findings}),
            "consulted": False,
            "why": ("a development run does not consult the campaign plan: "
                    "run_experiment.require_campaign_plan returns early and prints that no plan "
                    "authorizes it (#157). Its verdict is recorded here as what a campaign "
                    "would be told today"),
        },
    }


def grading_profile(window, manifest_path=None, derived_path=DERIVED_MANIFEST,
                    pin_path=GRADING_PIN):
    """The grading profile this window is graded under, and what it does NOT claim.

    ADR 0007's derived profile (`te277-django7530-grading-v1`) changes the scored lists of one
    instance. Which one is not taken on trust: the official manifest and the derived one are
    both committed, so the instances whose grader digest they disagree on are computed here and
    intersected with the window. The answer is what the record publishes, and a run binds the
    profile through `TE_SWEBENCH_GRADING` exactly as #166 did.

    ADR 0007's own limits travel with the figure, because a derived result is not an official
    score: `official_comparable_score`, `is_official_data` and `is_corrected_official_data` stay
    false, and `execution_qualified` stays false.
    """
    manifest_path = manifest_path or MANIFEST
    official = _task_rows(documents.read(manifest_path))
    derived = _task_rows(documents.read(derived_path))
    pin = documents.read(pin_path)
    changed = sorted(instance for instance, task in official.items()
                     if (derived.get(instance) or {}).get("grader_fields_sha256")
                     != task.get("grader_fields_sha256"))
    in_window = sorted(set(changed) & {task["instance_id"] for task in window["tasks"]})
    profile = documents.read(derived_path).get("grading_profile") or {}
    return {
        "profile": pin.get("grading_profile_id") or profile.get("profile_id") or "",
        "kind": pin.get("grading_metadata_origin") or profile.get("kind") or "",
        "derived_manifest": _display(derived_path),
        "pin": _display(pin_path),
        "adr": _display(ADR),
        "binding": "TE_SWEBENCH_GRADING",
        "changed_instances": changed,
        "changes": list(profile.get("changes") or []),
        "in_window": in_window,
        "outside_window": not in_window,
        "limits": {
            "official_comparable_score": False,
            "is_official_data": False,
            "is_corrected_official_data": False,
            "execution_qualified": bool(pin.get("execution_qualified")),
            "source": _display(ADR),
        },
        "note": ("the derived profile's changed scored lists concern "
                 + (", ".join(changed) or "no instance")
                 + (", outside this window" if not in_window else ", INSIDE this window")
                 + "; the ten tasks' grader digests are identical in the official and the "
                   "derived manifest, so binding the profile changes no grading row here"),
    }


def launch_plan(window, estimate=None, execution_state_root=EXECUTION_STATE_ROOT,
                execution_results_root=EXECUTION_RESULTS_ROOT):
    """What the execution ticket would run, and what the maintainer has to approve first.

    The command is the runner's own, with the window, the two arms, one seed, one pass and the
    development mark spelled out; the tasks file and the environment are named as the
    prerequisites they are, because neither can be produced on this host (the datasets are not
    in this tree and no xarray image is present). Nothing in this document spends anything: it
    is the document an approval is written against.
    """
    task_runs = len(window["tasks"]) * len(ARMS)
    estimate = estimate if estimate is not None else spend_estimate(task_runs)
    return {
        "model": MODEL,
        "thinking": {
            "level": "high",
            "source": ("te_harness.vibe_swebench reads TE_EFFORT_LEVEL and defaults it to "
                       "`high`; neither arm of this window overrides it"),
        },
        "arms": list(ARMS),
        "seed": SEED,
        "positions": list(window["positions"]),
        "tasks": list(window["order"]),
        "task_runs": task_runs,
        "estimate": estimate,
        "cap": {
            "amount_usd": CAP_USD,
            "basis": (f"ten times the estimate above, and far under the 15 USD cap #166 spent "
                      f"0.6502 USD of; a cap is a ceiling on what a surprising run may cost, "
                      f"not a prediction"),
        },
        "command": [
            "<python>", "-m", "te_harness.four_arm_qualification",
            "--repo", REPO, "--positions", f"{window['positions'][0]}-{window['positions'][1]}",
            "--seed", str(SEED),
            "--arm", ARMS[0], "--arm", ARMS[1],
            "--cycles", str(CYCLES),
            "--development",
            "--agent", AGENT, "--runner", RUNNER, "--model", MODEL,
            "--state-root", execution_state_root,
            "--results-root", execution_results_root,
            "--tasks-file", "<data>/swebench/swebench_tasks.json",
            "--out", "<data>/xarray-window-174-run.json",
        ],
        "working_directory": _display(_ROOT),
        "placeholders": {
            "<python>": "an interpreter carrying the harness's pins, not this checkout's venv "
                        "path: a committed command may not name somebody's home directory",
            "<data>": "one directory outside the checkout holding the exported tasks file, the "
                      "grading table, the run document and the pulled images",
        },
        "environment": {
            "PYTHONPATH": "experiments:.",
            "VIBE_BIN": "<the Linux Vibe tree whose `--version` is in vibe.VERIFIED_VERSIONS>",
            "TE_SWEBENCH_GRADING": "<data>/te136-derived/grading.json",
            "TE_SWEBENCH_REPO": "<the site-packages holding swebench==3.0.0>",
            "TE_SWEBENCH_MAX_CPUS": "8",
            "MISTRAL_API_KEY": "read from the keychain at launch; never written to disk",
        },
        "prerequisites": [
            "the ten official task images, absent on this host; `docker run` would pull them, "
            "and pulling is the execution ticket's decision, not the preflight's",
            "the tasks file the driver reads (`{instance_id, repo, problem_statement}`): "
            "`experiments/scripts/export_swebench_tasks.py --out-dir <data>/swebench`, which "
            "needs the `datasets` package and the two pinned SWE-bench splits",
            "the grading table `TE_SWEBENCH_GRADING` points at: the derived one is written by "
            "`experiments/scripts/derive_te_grading.py` from the two pinned exports",
        ],
        "protocol": {
            "name": comparative.PROTOCOL,
            "mode": "development",
            "conversations_per_task": comparative.CONVERSATIONS_PER_TASK,
            "retry": {
                "per_task": comparative.CONVERSATIONS_PER_TASK,
                "env": "TE_WEBBENCH_RETRY",
                "note": ("the driver sets it from comparative.CONVERSATIONS_PER_TASK and "
                         "require_one_conversation reads `runner.retry` back, never the "
                         "variable"),
            },
            "cycles": CYCLES,
            "proposer": {
                "propose_every": mechanism_arms.PROPOSE_EVERY,
                "source": "te_bench.mechanism_arms.PROPOSE_EVERY",
                "first_tick": "the fourth finished conversation (last_propose starts at -1)",
                "at_conversations": proposer_ticks(len(window["tasks"]),
                                                   mechanism_arms.PROPOSE_EVERY),
                "ticks_expected": len(proposer_ticks(len(window["tasks"]),
                                                     mechanism_arms.PROPOSE_EVERY)),
                "ticks_observed": 0,
                "note": ("the cycles actually observed are reported by the run, not forced "
                         "here: a preflight that has finished no conversation has no tick to "
                         "report"),
            },
            "stock": {
                "initial": "empty",
                "why": ("a new results root holds no `code_memory_state/`, `--fresh` and "
                        "`--warm-stock` are both absent from the driver command, and #189's "
                        "rename left no alias that could read a pre-rename stock"),
                "persists_between_tasks": True,
                "isolated_per_arm": True,
                "root_rule": "<results-root>/<arm>--development/<repo_tag>_s<seed>/",
            },
        },
        "stop": [
            "at the end of the ten-task window, whatever the arms produced",
            "at the first sign that a task spent more than one conversation",
            "if the spend approaches the cap: the run stops rather than borrowing",
        ],
        "resume": ("the runner's state file resumes a cell that spent nothing; a task that "
                   "consumed its conversation is terminal and is never retried"),
        "approval": {
            "requested_from": "the maintainer, before the first paid call",
            "covers": "this model, this window, these two arms, one seed, one pass, this cap",
            "does_not_cover": ("a retry, a second cycle, another repository, another arm, a "
                               "prolongation or a relaunch: each needs its own agreement"),
        },
        "spent": {"paid_model_calls": 0, "usd": 0.0},
    }


def _require_distinct(preflight_state, preflight_results, execution_state, execution_results):
    """Refuse a preflight that writes where the execution writes (#184).

    `#184` does not yet guarantee that an execution's state survives a preflight, so the two
    are kept apart structurally: four roots, and a preflight that may not touch two of them. The
    check is on the resolved paths, because `<root>/../state` is the same directory as
    `<root>/state` and a preflight that accepted the first would write to the second.
    """
    roots = {"preflight state": preflight_state, "preflight results": preflight_results,
             "execution state": execution_state, "execution results": execution_results}
    resolved = {name: os.path.realpath(str(path)) for name, path in roots.items()}
    for left, path in resolved.items():
        for right, other in resolved.items():
            if left >= right:
                continue
            if path == other or path.startswith(other + os.sep) or other.startswith(path + os.sep):
                raise WindowRefusal(
                    f"roots-not-distinct: the {left} root ({roots[left]}) and the {right} root "
                    f"({roots[right]}) are the same directory or nested; #184 does not yet "
                    f"guarantee that execution state survives a preflight, so the two may not "
                    f"share a root", code="roots-not-distinct")
    return True


def _series(state_root, window, arms=ARMS):
    """The per-task state of the window, read back from the cells this preflight wrote.

    A task is `pending` with its reason or it is `executed`, and the record publishes the
    states rather than a count of them: "no task was executed" is only worth reading if a
    reader can see WHICH state each of the ten tasks is in.
    """
    repo_tag = four_arm_qualification.Cell(arms[0], REPO, SEED).repo_tag
    states = {}
    for arm in arms:
        state = four_arm_qualification.RunState.load(
            os.path.join(state_root, arm, f"{repo_tag}_s{SEED}.json"))
        for instance_id in window["order"]:
            entry = state.task(instance_id) or {}
            states.setdefault(instance_id, {})[arm] = {
                "state": entry.get("state") or "unknown",
                "reason": entry.get("reason") or "",
            }
    series = []
    for task in window["tasks"]:
        held = states.get(task["instance_id"]) or {}
        series.append({
            "instance_id": task["instance_id"],
            "position": task["position"],
            "state": ("executed" if any(item["state"] == "executed" for item in held.values())
                      else (sorted({item["state"] for item in held.values()}) or ["unknown"])[0]),
            "reason": (sorted({item["reason"] for item in held.values() if item["reason"]})
                       or [""])[0],
            "arms": held,
        })
    return series


def build(state_root=PREFLIGHT_STATE_ROOT, results_root=PREFLIGHT_RESULTS_ROOT,
          execution_state_root=EXECUTION_STATE_ROOT,
          execution_results_root=EXECUTION_RESULTS_ROOT, probe=None, matrix=None,
          manifest_path=None, workload_path=None, plan_path=None):
    """Freeze the window, ask both gates, preflight the images, and return the record.

    The runner is called with an executor that does nothing (`execute=` injected), so no driver
    runs and no container starts; what it still does is the image preflight, per task, with a
    probe that cannot pull. Every task whose image is absent is recorded `pending` with
    `insufficient_evidence` and its reason -- which is why the verdict here is
    `insufficient_evidence` on a host with no xarray image, and why that verdict does not mean
    "the series failed": nothing was attempted, and nothing was spent.
    """
    _require_distinct(state_root, results_root, execution_state_root, execution_results_root)
    selection = four_arm_qualification.load_selection(manifest_path or MANIFEST,
                                                      workload_path or WORKLOAD)
    window = freeze(selection)
    runner = four_arm_qualification.run(
        selection, state_root, results_root, arms=list(ARMS), seeds=[SEED], repos=[REPO],
        positions=POSITIONS, cycles=CYCLES, development=True, agent=AGENT, runner=RUNNER,
        model=MODEL, echo=False, probe=probe, execute=lambda cell, pending: None)
    runner["executor"] = "none (preflight: nothing was attempted)"
    runner["dry_run"] = True
    series = _series(state_root, window)
    executed = [task["instance_id"] for task in series if task["state"] == "executed"]
    return {
        "schema": SCHEMA,
        "ticket": TICKET,
        "spec": SPEC,
        "title": ("Préflight gratuit de la série xarray courte, et le plan soumis "
                  "(spec #174, positions 12 à 21)"),
        "lane": {
            "agent": AGENT, "runner": RUNNER, "configuration": comparative.PROTOCOL,
            "protocol": comparative.PROTOCOL, "mode": "development",
            "qualified": False, "campaign": False,
        },
        "window": window,
        "series": series,
        "executed_tasks": executed,
        "pending_tasks": [task["instance_id"] for task in series
                          if task["state"] not in ("executed",)],
        "runner_document": runner,
        "roots": {
            "preflight": {"state_root": _display(state_root),
                          "results_root": _display(results_root)},
            "execution": {"state_root": _display(execution_state_root),
                          "results_root": _display(execution_results_root)},
            "distinct": True,
            "why": ("#184 does not yet guarantee that execution state survives a preflight, so "
                    "this preflight writes only under its own roots and leaves the execution "
                    "roots untouched"),
        },
        "plan": launch_plan(window, execution_state_root=execution_state_root,
                            execution_results_root=execution_results_root),
        "gates": gates(matrix=matrix, plan_path=plan_path),
        "grading": grading_profile(window, manifest_path=manifest_path),
        "spent": {"paid_model_calls": 0, "usd": 0.0},
        "verdict": "insufficient_evidence" if not executed else "executed",
        "note": ("a preflight is not a run: no task is executed, no image is pulled and no model "
                 "is called. `insufficient_evidence` here means the ten images are absent from "
                 "this host, so nothing was attempted -- not that the series failed"),
    }


def render(document):
    """Byte-stable JSON, so a committed rendering can be diff-checked."""
    return documents.render(document)


def write(path, document):
    return documents.write(path, document)


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Freeze the xarray window and preflight it, without spending anything "
                    "(#197).")
    parser.add_argument("--state-root", default=PREFLIGHT_STATE_ROOT,
                        help="the PREFLIGHT state root; never the execution one")
    parser.add_argument("--results-root", default=PREFLIGHT_RESULTS_ROOT,
                        help="the PREFLIGHT results root; never the execution one")
    parser.add_argument("--execution-state-root", default=EXECUTION_STATE_ROOT,
                        help="declared in the plan, untouched by this command")
    parser.add_argument("--execution-results-root", default=EXECUTION_RESULTS_ROOT,
                        help="declared in the plan, untouched by this command")
    parser.add_argument("--selection-out", default=SELECTION_PATH,
                        help="where to write the frozen window")
    parser.add_argument("--out", default=PREFLIGHT_PATH, help="where to write the record")
    parser.add_argument("--manifest", default=MANIFEST)
    parser.add_argument("--workload", default=WORKLOAD)
    args = parser.parse_args(argv)

    try:
        selection = four_arm_qualification.load_selection(args.manifest, args.workload)
        window = freeze(selection)
        document = build(args.state_root, args.results_root,
                         args.execution_state_root, args.execution_results_root,
                         manifest_path=args.manifest, workload_path=args.workload)
    except (four_arm_qualification.SelectionDrift, four_arm_qualification.PreflightRefusal,
            WindowRefusal, documents.DocumentRefusal) as error:
        print(str(error), file=sys.stderr)
        return 1
    if args.selection_out:
        write(args.selection_out, window)
    if args.out:
        write(args.out, document)
    print(render(document))
    return 0 if document["verdict"] == "executed" else 2


if __name__ == "__main__":
    sys.exit(main())
