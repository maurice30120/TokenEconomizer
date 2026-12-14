#!/usr/bin/env python3
"""Reproducible driver for the TokenEconomizer main experiments.

One invocation runs ONE arm over ONE repo stream and writes the same results layout the
aggregator + figures consume (``<results-root>/<arm>/<repo>_s<seed>/<run>/row.json`` plus a
per-repo ``_streams/*.jsonl``). It is the single source of truth mapping each *proven* arm
to an exact ``EconomizerConfig`` -- the `ARMS` table below reproduces the flag sets the
original launches used:

    baseline        (no mechanisms)                                -> native cost basis
    baseline-low    baseline at TE_EFFORT_LEVEL=low     (arm-owned, see Arm.env)
    baseline-medium baseline at TE_EFFORT_LEVEL=medium
    inject-only     --mode manual4                                 (micro-skill only)
    untool-only     --untool-evidence 3 --untool-judge              (untooling only)
    spiral-only     --spiral-guard --spiral-judge --spiral-nudge    (spiral only)
    spiral-only-web spiral-only + --spiral-nudge-llm --spiral-frozen-envelope 30
    trimech         inject-only + untool-only + spiral-only         (Claude / Copilot)
    trimech-web     trimech + --spiral-nudge-llm --spiral-frozen-envelope 30
                                                                    (short Web-Bench streams)
    code-memory-only  Code Memory alone; tool pruning and loop guard off (ticket #29)
    code-memory-microskills  code-memory-only + inject-only (tool pruning and loop guard off)
                    These two and `inject-only` are the three LEARNING arms: they tick
                    at ONE cadence (`te_bench.mechanism_arms.PROPOSE_EVERY`), and the
                    combined arm proposes through the product's ONE SharedProposer, so
                    its single call is charged once (ticket #74). The four arms of the
                    Code Memory benchmark -- `baseline`, `inject-only`, `code-memory-only`,
                    `code-memory-microskills` -- are `te_bench.arms.FOUR_ARMS`, which the
                    launcher resolves from the preset `ARMS=four-arms`.
    codex-untool    --codex-recent-adaptive-untool-v7               (Codex untooling)
    codex-spiral    --codex-spiral-resume --codex-spiral-profile defensive
    codex-spiral-postgreen   the shipped post-green-v3 finalize alone (ablation)
    codex-combo     codex-untool + codex-spiral (co-activated)
    codex-trimech   codex-inject + codex-untool + codex-spiral (all three)
    codex-trimech-rtk  codex-trimech + rtk in its INSTRUCTION mode (no hook on Codex;
                    the row carries rtk_compliance)
    codex-trimech-repomap  codex-trimech + aider's repo map as the project AGENTS.md
                    (SWE-bench only; the row carries map_ok / map_chars)

    rtk / serena / repomap     an external tool baseline, no mechanism active
    trimech-rtk / -repomap     trimech co-activated with one of them

The single-mechanism arms use the SAME parameters trimech co-activates, so each is a true
ablation of it rather than a separately tuned arm. The Code Memory arms are the same idea
against the naive cell: `code-memory-only` is `baseline` plus Code Memory, and
`code-memory-microskills` is `code-memory-only` plus `inject-only`'s own settings. Code Memory does
not ride the `injected` prefix -- it is delivered by a `code_memory_after_tool` hook that a
runner calls after an executed tool call -- so a runner without that parameter is REFUSED for
these arms instead of running as a baseline under their name (see
`require_code_memory_channel`). The external tool scaffolds are
implemented in `experiments/te_bench/baselines/` and install into the task container; a
misconfigured one fails at runner construction rather than producing rows that merely look
like a scaffold result.

The arm tables live next to the code they configure -- `experiments/te_bench/mechanism_arms.py`
for everything the economizer drives (including the two `trimech-*` integrations, which sit
beside `trimech`) and `experiments/te_bench/baselines/arms.py` for the pure-baseline arms. They
are assembled in `experiments/te_bench/arms.py` and re-exported here, so this module stays the
entry point the docs point at.

The heavy task-execution harness (Docker + agent CLI + official gold grading) lives BELOW
the ``te_bench.runner.AgentRunner`` seam, in the repo's ``te_harness`` package -- the
one the published rows came from, so ``--runner te_harness.swebench:make_runner`` reproduces
them as committed. Any other harness works the same way: pass
``--runner module:factory`` (a zero-arg callable returning an AgentRunner). ``--runner stub``
selects the built-in offline StubRunner used by the smoke test -- it writes a synthetic
transcript and a plausible row so the full facade -> aggregate -> figures pipeline can be
exercised with no Docker, no datasets, and no LLM.

Usage:
    python scripts/run_experiment.py --arm trimech --agent claude --repo pydata/xarray \\
        --seed 0 --results-root "$TOKENECONOMIZER_RESULTS/claude_swebench" \\
        --tasks-file "$TOKENECONOMIZER_SWEBENCH_TASKS" --runner te_harness.swebench:make_runner

Placeholders (env vars): the driver reads a --tasks-file JSON list per domain
(TOKENECONOMIZER_SWEBENCH_TASKS / _WEBBENCH_TASKS / _CREDDATA_TASKS / _REPOSVUL_TASKS); the
adapters + harness separately read the dataset roots (_WEBBENCH_PROJECTS / _CREDDATA_ROOT /
_REPOSVUL_ROOT). See README.md. The results root is git-ignored.

Warm-stock mode (ticket #106, experimental and opt-in): `--warm-stock PATH` restores the
Code Memory stock snapshot at PATH into this series' own cell and freezes the proposer and
all learning for the measurement (delivery after a tool call stays active). Results are
filed under `<arm>--warm-stock-v1/` and every row carries `protocol: warm-stock-v1`, so the
warm mode is never aggregated with the historical cold cells. `--warm-stock` refuses
`--fresh`; without the flag, cold behaviour (including `--fresh`) is exactly as before. A
zero, invalid or unrelated stock stops the run with a diagnosis before any task, and each
contract is re-verified against the evaluation tree when it is knowable (`--seed-tree`, else
the Web-Bench project's own `src-init` under `TOKENECONOMIZER_WEBBENCH_PROJECTS`); when no
tree can be resolved the run says so on stdout instead of skipping the check silently. The
paired evaluation driver is `scripts/warm_pair.py`.

A frozen stock is ALSO this benchmark's mode on the historical no-plugin lane (ticket #183):
`--benchmark-protocol historical-no-plugin --warm-stock PATH` restores the same supplied stock
and freezes it the same way, and the run then declares the protocol, the lane and the mode it
APPLIED (`[frozen-stock] protocol=... lane=... mode=...` on stdout, the same three words in the
cell's `warm_stock_manifest.json`, and `benchmark_protocol` + `code_memory_frozen` + `lane` on
every row and stream line). No hand-written state in the cell is needed or allowed: the stock
is validated (structure, admission proofs, series, and the contracts against the tree when it is
knowable) and copied under the cell's own series key before the first task. The frozen cell is
filed under `<arm>--historical-no-plugin/` -- a directory identity, not a protocol: the row's
`protocol` field stays the warm-stock measurement's (#106). A frozen stock on any other lane is
refused naming that lane (`frozen-lane`), and the lane is asked of the qualification matrix
(#148) BEFORE the stock is written, so a lane that may not run leaves no restored state behind.

Three more opt-in flags serve the paired evaluation (ticket #106, risk 2 of #107):

  `--seed-tree PATH` (webbench only) makes the evaluator seed every task of this run from
    a content copy of PATH -- the arm's attested snapshot -- instead of the project's own
    `src`/`src-init` (see `te_harness.webbench.stage_seed_project`). Without it the
    evaluator seeds from the project itself, exactly as always.
  `--task-range 17-20` selects the stream's tasks 17..20 by id (1-based, inclusive). Unlike
    `--limit`, which takes the FIRST N tasks, a mid-stream range is staged so the evaluator
    emits no `startTask` -- whose mere presence switches it to the calibration path seeded
    from the solved `src`.
  `--protocol-tag TAG` labels the run (results under `<arm>--<TAG>`, every row carrying
    `protocol: TAG`) without restoring any stock -- the pair mode's baseline arm. It only
    ever names the protocol; it changes no mechanism.

The comparative benchmark (#154/#155) is SELECTED, never inferred from an arm name:
`--benchmark-protocol historical-no-plugin` runs one of the four arms on the historical harness,
one conversation per task, with no plugin on the lane, and attests each task from its own trace.
Without the flag nothing changes -- a `baseline` cell in a warm-stock or paired run keeps every
rule it had. It is not a qualification: the lane is still gated by `te_bench.qualification`
(#148), where the plugin's absence is a prerequisite with its evidence, so the comparative lane
is refused until a real run attests it.

One flag serves the delivery-header A/B of ticket #115, and only on the frozen stock:
`--code-memory-trust-header` delivers Code Memory's block under the header that experiment names
(the sources' contracts were re-verified against this checkout before the block was handed
over) instead of the product's. It requires `--warm-stock` and is refused without it: the
variant exists inside that A/B's arms, is not a setting, and changes nothing else -- the same
stock, mentions, admission, ranking and token cap. Without the flag the product's header is
delivered, byte for byte, exactly as always.

"""
import argparse
import collections
import glob
import importlib
import inspect
import json
import os
import shutil
import sys
import time
from dataclasses import asdict

_EXPERIMENTS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)),  # _env, sweep_plan
                _EXPERIMENTS,                               # te_harness
                os.path.dirname(_EXPERIMENTS)]              # the core, at the repository root
from _env import load_env                                           # noqa: E402
from te_bench import warm_stock                                     # noqa: E402
from te_bench.facade import Economizer                              # noqa: E402
from tokeneconomizer import EconomizerConfig                        # noqa: E402
from tokeneconomizer import ledger                                  # noqa: E402
from tokeneconomizer.config import needs_optimizer               # noqa: E402
from te_bench.code_memory_stage import TRUST_HEADER                # noqa: E402


# ---- arm registry ------------------------------------------------------------------------
# Re-exported so this module stays the entry point the docs and every existing import point
# at. The definitions moved next to the code they configure:
#
#   experiments/te_bench/mechanism_arms.py  naive, effort variants, single-mechanism ablations,
#                                       trimech, trimech-web, the two trimech-<scaffold>
#                                       integrations (siblings of trimech), codex-*
#   experiments/te_bench/baselines/arms.py   rtk / serena / repomap -- external tool only
#   experiments/te_bench/arms.py             assembles both in canonical order
#
# `Arm`, `cfg` and `arm` come from te_bench._armspec; `_cfg`/`_arm` remain as aliases
# because tests and older callers refer to them by those names.
from te_bench.arms import (ARMS, FOUR_ARMS, LEARNING_ARMS,  # noqa: E402,F401
                          PROPOSE_EVERY, SCAFFOLD_ARMS)
from te_bench._armspec import Arm, arm as _arm, cfg as _cfg  # noqa: E402,F401


# ---- built-in offline StubRunner (smoke test only) ---------------------------------------
class StubRunner:
    """A harness stand-in that runs NO agent. It writes a synthetic transcript in the
    agent's schema and returns a plausible cache-heavy row, so the mechanisms' post-task
    hooks and the aggregator/figures pipeline can be exercised end-to-end offline.

    It is NOT a benchmark: `resolved` is a fixed deterministic pattern, not a real grade.
    """
    def __init__(self, agent):
        self.agent = agent
        self._codex = agent == "codex"

    def optimizer_call(self, prompt, model="agent"):
        # Benign, parseable optimizer output; ~40 effective tokens per call.
        return '{"extractors": [], "facts": []}', 40.0

    def _write_transcript(self, run_dir_path):
        path = os.path.join(run_dir_path, "transcript.jsonl")
        # Tool calls, in the CLI's shape -- and deliberately NO `system`/`init` marker and no
        # session id: no agent ran here, so this trace attests no conversation. A trace that
        # named one would be evidence the stub manufactures about itself, and
        # `te_bench.comparative` excludes synthetic rows from the learned counts instead.
        if self._codex:
            items = [{"type": "command_execution", "command": "python -m pytest -q"},
                     {"type": "command_execution", "command": "sed -n '1,40p' setup.py"}]
            lines = []
            for i, item in enumerate(items):
                it = {"id": f"i{i}", "status": "completed"}
                it.update(item)
                lines.append({"type": "item.completed", "item": it})
        else:
            calls = [("bash", {"command": "python -m pytest -q"}, "ok"),
                     ("read", {"file_path": "setup.py"}, "...")]
            lines = []
            for i, (name, inp, res) in enumerate(calls):
                tid = f"t{i}"
                lines.append({"message": {"content": [
                    {"type": "tool_use", "id": tid, "name": name, "input": inp}]}})
                lines.append({"message": {"content": [
                    {"type": "tool_result", "tool_use_id": tid, "content": res}]}})
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("\n".join(json.dumps(x) for x in lines))

    def run_task(self, task, *, arm, injected, exclude_tools, run_dir_path,
                 code_memory_after_tool=None, **run_kwargs):
        os.makedirs(run_dir_path, exist_ok=True)
        self._write_transcript(run_dir_path)
        idx = int(task.get("_index", 0))
        # A real billed model id so the vendored pricing table resolves a weight; the
        # originals billed claude-opus-4-8 (Claude Code / Copilot) and gpt-5.6-sol (Codex).
        billed = run_kwargs.get("model") or ("gpt-5.6-sol" if self._codex
                                             else "claude-opus-4-8")
        if billed == "agent":
            billed = "gpt-5.6-sol" if self._codex else "claude-opus-4-8"
        row = {
            # cache-heavy token breakdown pricing.effective_tokens() reads
            "input_tokens": 900, "cache_read_input_tokens": 7000,
            "cache_creation_input_tokens": 400, "output_tokens": 350,
            "tokens_total": 8650,
            "resolved": (idx % 3 != 0),          # deterministic, NOT a real grade
            "num_turns": 24 + idx, "is_error": False,
            "instance": task.get("instance_id", ""),
            "repo": task.get("repo", ""),
            "model": billed,
            "codex_spiral_nudges": 0,
        }
        if code_memory_after_tool is not None:
            # Delivered the way a real runner delivers it: after a call the transcript shows.
            # No checkout is named, so a Code Memory arm runs its hook and injects nothing --
            # the stub proves the CHANNEL, never a delivery.
            block = code_memory_after_tool("Read", {"file_path": "setup.py"}, "...",
                                         workspace=None, ok=True)
            row["code_memory_after_tool_calls"] = 1
            row["code_memory_injected_chars"] = len(block or "")
        return row, run_dir_path


# The mark a development run (#157) carries in its rows, its arm directory and the index.
# One spelling, shared with `aggregate.py`, so a report filters on a value rather than on a
# naming convention it has to reverse-engineer.
DEVELOPMENT = "development"


def gate_qualified_lane(agent, spec, configuration, development=False):
    """Refuse a lane the qualification matrix does not attest (#148, `benchmark.md` §4.5).

    This is the driver's chokepoint: every launcher and every lane goes through `load_runner`,
    so the verdict reaches all of them from `te_bench/qualification.py` rather than from a
    second list of what is allowed. The matrix is a document in this repository and the
    refusal names its own rule (`no-qualification` for a lane with no row, `unqualified-lane`
    for an explicit NO, `ambiguous-lane` when the query names more than one), so a reader can
    look the sentence up.

    `configuration` is passed on purpose, and it is the ROUTE's answer rather than the
    caller's: a lane is `agent/runner/configuration`, and `historical-host` (the historical
    harness as it has always run) and `historical-no-plugin` (the comparative protocol of
    #154/#155) are two lanes with two rows. A wildcard query would read whichever row exists.

    Only `stub` is synthetic: it runs no agent, grades nothing, and is labelled at launch.
    Every other runner needs its own qualification, including caller-supplied factories and
    the four comparative arms.

    Nothing here falls back to the host: a refusal is a `SystemExit`, before the harness is
    imported, so no CLI is started and no model call is made.

    `development` is #157's mode, and it asks the SAME question: `campaign=True` is still
    passed, so the matrix answers the strictest one, and the flag only decides what a "this
    lane is not qualified" answer means. With it, such a lane is exercised under a loud
    announcement carrying the matrix's own reason; without it -- the default -- the lane is
    refused as a campaign. It never converts a synthetic runner, a lane with no row, an
    ambiguous lane, a missing attestation or versions that moved: those are not modes, they
    are the absence of a lane.
    """
    from te_bench import qualification

    if not spec or spec == "stub":
        print(f"[qualification] runner {spec or '(none)'!r} is SYNTHETIC: no lane, no proof — "
              f"rows from it are not a benchmark", file=sys.stderr)
        return None
    try:
        return qualification.require_qualified(agent=agent, runner=spec,
                                               configuration=configuration, campaign=True,
                                               development=development)
    except qualification.QualificationRefusal as refusal:
        if refusal.development:
            # Before any runner is built, any container is started and any model is called:
            # what is missing, that it is still missing, and what this run is worth.
            key = refusal.lane or qualification.Lane(agent, spec, configuration).key
            print(f"!! [development] {key} is NOT qualified: {refusal}", file=sys.stderr)
            print(f"!! [development] it runs because development mode was selected "
                  f"explicitly; its rows carry qualification={DEVELOPMENT}, land under "
                  f"<arm>--{DEVELOPMENT}, and stay out of the official aggregates. This is "
                  f"not a Docker qualification and it opens no campaign.", file=sys.stderr)
            return None
        raise SystemExit(
            f"{refusal.code}: {refusal}\n"
            f"(`python3 -m te_bench.qualification --manifest` lists what IS attested, and "
            f"experiments/qualification.json is where a row would have to be added. An "
            f"unqualified combination can be exercised with --development, which marks its "
            f"results as not campaign-qualified.)")


def lane_configuration(protocol=None):
    """The matrix configuration a run is filed under: the ROUTE's answer, never a guess.

    `historical-no-plugin` (#154/#155) and `historical-host` are two lanes with two rows, so
    the selection decides which one is asked about. One helper, because the gate and the
    durable marker of a development run must not be able to disagree.

    The protocol is a NAME, not a flag: an unnamed protocol is the historical host lane, the
    comparative protocol selects its own lane, and any other spelling is refused by the module
    that states the protocol (`comparative.require_protocol_name`) rather than accepted
    because it is truthy. A truthiness test here would file a run under a lane nobody wrote,
    or worse under the historical host row while the driver ran the comparative protocol.
    """
    from te_bench import comparative

    if protocol is None or protocol == "":
        return comparative.HISTORICAL_CONFIGURATION
    return comparative.require_protocol_name(protocol)


def write_development_marker(arm_root, arm, repo, seed, agent, runner, protocol=None):
    """State, beside the rows, what authorized this development cell (#157).

    `_development.json` sits next to `_streams` in the cell root and carries the same verdict
    the gate announced: the lane, the matrix's own refusal code and reason, and the fact that
    this run is NOT campaign-qualified. Reading it is how a reader of one cell answers "what
    let this run happen?" without inferring it from a directory name.

    The decision is read again from the one decider rather than carried out of the gate: it is
    a document, the read costs nothing, and a second copy of the rule is what this repository
    refuses to keep.
    """
    from te_bench import qualification

    matrix_path = os.environ.get(qualification.MATRIX_ENV) or qualification.MATRIX_PATH
    decision = qualification.decide(agent=agent, runner=runner,
                                    configuration=lane_configuration(protocol),
                                    campaign=True, development=True)
    document = {
        "qualification": DEVELOPMENT,
        "campaign_qualified": False,
        "lane": decision.lane,
        "code": decision.code,
        "detail": decision.detail,
        "matrix": os.path.basename(matrix_path),
        "arm": arm, "repo": repo, "seed": seed,
        "note": ("a development run is not a Docker qualification and not a campaign row: it "
                 "is excluded from the official index (aggregate.py) unless asked for"),
    }
    os.makedirs(arm_root, exist_ok=True)
    path = os.path.join(arm_root, "_development.json")
    with open(path, "w", encoding="utf-8") as stream:
        json.dump(document, stream, indent=2)
    return path


def require_campaign_plan(arm, seed=None, repository="", protocol=None, development=False,
                          plan_path=None):
    """Refuse a campaign the pre-execution plan (#151) does not authorize (#157).

    The verdict is asked ONCE, of `te_harness.campaign_plan.require`, by the driver, the
    launchers and the planner, and it is asked BEFORE a runner exists: a missing, incomplete,
    inconsistent or refused plan stops the run while it still costs nothing. `approved` alone
    is not enough -- the arms, the seed, the pilot repository, the conversation rule and the
    plugin state THIS CELL's lane has must be inside the scope and the versions the document
    validated, because a completeness verdict is not an approval of THIS execution.

    A development run does not consult it: this document authorizes a campaign, and a
    development run is not one (it is announced, marked and excluded instead). `plan_path`
    names another document -- the driver never falls back to a second one by itself.
    """
    from te_bench import comparative
    from te_harness import campaign_plan

    if development:
        print(f"!! [development] the campaign plan is NOT consulted: this run is not a "
              f"campaign, so no plan authorizes it and none is written against it",
              file=sys.stderr)
        return None
    conversations = comparative.CONVERSATIONS_PER_TASK if protocol else None
    # The PLUGIN state of the LANE this cell is about (#157), asked of the one module that
    # states lanes: #154's comparative lane runs "sans exiger le plugin", so a plan says
    # `versions.plugin: "absent"` for it and no file has a say; every other lane builds the
    # plugin this checkout packages. The launchers' shell gate asks the same function about
    # the same lane, so the two surfaces cannot give the plan two different questions.
    plugin = comparative.plugin_statement(lane_configuration(protocol))
    try:
        return campaign_plan.require(
            plan_path or campaign_plan.PLAN_PATH,
            arms=(arm,) if arm else (), seeds=(seed,) if seed is not None else (),
            repository=repository or "", conversations=conversations, plugin=plugin)
    except campaign_plan.PlanRefused as refused:
        raise SystemExit(
            f"{refused.code}: {refused}\n"
            f"(docs/benchmark/campaign-plan-151/plan.json is the document a campaign is "
            f"authorized by; an unqualified combination to exercise does not need it -- run "
            f"with --development, which marks the results as not campaign-qualified.)")


def load_runner(spec, agent, model=None, scaffold=None, arm=None, protocol=None, seed=None,
                repo="", development=False, plan_path=None, lane_checked=False):
    """`spec` is 'stub' or 'module.path:factory' -> AgentRunner.

    The factory is offered the `--agent` label first and called zero-arg only if it does
    not accept one. That fallback exists for older harnesses, and it is the reason the
    label is ALSO exported as TE_AGENT: a factory that silently ignores which agent was
    asked for will run whatever it hardcodes while the driver files the rows under
    `--agent`'s name -- plausible numbers attributed to an agent that never ran, which is
    worse than a crash. A harness that cannot honour the label should raise.

    `scaffold` (from the arm) is offered the same way. A harness that accepts NEITHER the
    keyword nor TE_SCAFFOLD would run NATIVE and file the rows under a scaffold's name --
    the same class of error as the agent label -- so that case raises rather than runs.

    Before any of that, the lane is checked against the qualification matrix (#148): a lane
    with no attested row does not get a runner built at all.

    The ROUTE comes first: `protocol` (the launch's `--benchmark-protocol`) names which lane
    this run means, and that name is part of the lane's identity in the matrix. The gate
    answers for that lane, and only then is a runner built. The comparative protocol of
    #154/#155 is a lane like any other: `te_bench.comparative` never decides whether a lane may
    run, and nothing here is exempt from the matrix.

    `lane_checked` says the caller already asked THIS lane of the same gate, before doing
    something the refusal has to come before: a frozen stock is restored into a cell (#183),
    and a lane that may not run must leave no restored state behind. Asked once, then -- and
    never skipped, since the caller that passes it holds the verdict already.
    """
    configuration = lane_configuration(protocol)
    if not lane_checked:
        gate_qualified_lane(agent, spec, configuration, development=development)
    if spec == "stub":
        if scaffold:
            # The stub runs no agent and installs nothing, so a "scaffold" row from it
            # would be indistinguishable from a real one once it is sitting in results/.
            print(f"[runner stub] scaffold {scaffold!r} NOT installed -- "
                  f"synthetic rows, for wiring checks only")
        return StubRunner(agent)
    # The pre-execution plan (#151) before the factory is imported: a campaign runs only on
    # the scope and versions a validated document states (#157). A development run is not a
    # campaign and says so instead of borrowing the authority of a document it is not covered
    # by -- `require_campaign_plan` announces that and returns.
    require_campaign_plan(arm=arm, seed=seed, repository=repo, protocol=protocol,
                          development=development, plan_path=plan_path)
    if ":" not in spec:
        raise SystemExit(f"--runner must be 'stub' or 'module:factory', got {spec!r}")
    mod_name, fac_name = spec.split(":", 1)
    factory = getattr(importlib.import_module(mod_name), fac_name)
    os.environ.setdefault("TE_AGENT", agent or "")
    try:
        sig = inspect.signature(factory)
    except (TypeError, ValueError):          # builtins / C callables: no signature
        return factory()
    takes_kwargs = any(p.kind is inspect.Parameter.VAR_KEYWORD
                       for p in sig.parameters.values())
    kw = {}
    if "agent" in sig.parameters or takes_kwargs:
        kw["agent"] = agent
    # `--model` defaults to the sentinel "agent" (= "whatever the agent is configured to
    # use"), which is NOT a model id -- forwarding it would make the CLI ask for a model
    # called "agent". Only a real id is passed through; otherwise the runner falls back to
    # its own env var (ANTHROPIC_MODEL / COPILOT_MODEL), which is the historical behaviour.
    if model and model != "agent" and ("model" in sig.parameters or takes_kwargs):
        kw["model"] = model
    if scaffold:
        if "scaffold" in sig.parameters or takes_kwargs:
            kw["scaffold"] = scaffold
        else:
            raise SystemExit(
                f"runner {spec!r} does not accept a scaffold, but this arm needs "
                f"{scaffold!r}. A harness that ignored it would run NATIVE and file the "
                f"rows under the scaffold's name. Add a `scaffold=` parameter (see "
                f"experiments/te_bench/baselines/) or pick an arm without one.")
        os.environ.setdefault("TE_SCAFFOLD", scaffold)
    return factory(**kw) if kw else factory()


def require_code_memory_channel(runner, spec):
    """Refuse a runner that cannot deliver Code Memory after a tool call.

    The hook rides in `run_kwargs`, so a runner that takes only `**run_kwargs` would swallow
    it and run exactly as a baseline while its rows are filed under a Code Memory arm's name --
    the same class of error as a harness that ignores `--agent`, and the same answer
    `load_runner` gives a scaffold it cannot install: refuse, before the first paid task. A
    runner delivers Code Memory by naming `code_memory_after_tool` in its `run_task` signature,
    which is the only proof that it calls the hook.

    The rule itself lives in `te_bench.comparative` (#154/#155) so the comparative protocol has
    one statement of it; this name stays the driver's chokepoint.
    """
    from te_bench import comparative

    try:
        return comparative.require_relay(runner, spec)
    except comparative.ComparativeRefusal as refused:
        raise SystemExit(f"{refused.code}: {refused}")


def require_comparative_protocol(arm, protocol, runner, spec):
    """The comparative benchmark's protocol (#154/#155), or a `SystemExit` naming the refusal.

    `protocol` is the launch's own selection (`--benchmark-protocol`). Without it nothing here
    is asked and no row gains a field: `baseline` is also a warm-stock and a paired-run arm, so
    an arm name alone must never turn this on.

    Asked once, before the first paid task, next to the other lane gates: the four arms run on
    the historical harness with one conversation per task and no plugin on the lane, and a lane
    that would break that is refused rather than run. Returns the fields every row of the run
    then carries, and binds the lane so that a Code Memory relay that cannot be armed refuses the
    task before the agent's CLI starts.

    Whether the lane may be launched at all is NOT answered here: that is
    `gate_qualified_lane` (#148), and it has already refused this lane if it had to.
    """
    from te_bench import comparative

    if not protocol:
        return None
    try:
        comparative.require_selection(arm, protocol)
        fields = comparative.require_protocol(arm, runner, spec)
        comparative.bind(runner)
        return fields
    except comparative.ComparativeRefusal as refused:
        raise SystemExit(f"{refused.code}: {refused}")


def load_adapter(name, tasks_file, repo=""):
    from te_bench.adapters import (
        SwebenchAdapter, WebBenchAdapter, CredDataAdapter, ReposVulAdapter)
    if name == "swebench":
        return SwebenchAdapter(tasks_path=tasks_file)
    if name == "webbench":
        # the Web-Bench project (= one stream) is selected by --repo; the per-task judge
        # then reads <projects>/<project>/tasks.jsonl. Defaults to 'dom' if --repo is unset.
        return WebBenchAdapter(repo.split("/")[-1] or "dom")
    return {"creddata": CredDataAdapter, "reposvul": ReposVulAdapter}[name]()


def workload_ids(workload_file, repo):
    """The set of task ids named by a `workloads/<domain>.json` manifest.

    With `repo` set, restrict to that group (SWE-bench repo slug / Web-Bench project).
    Single-group domains (CredData, ReposVul) ignore `repo` and use their only group. An
    unrecognized group is an error, never a silent widening."""
    with open(workload_file, encoding="utf-8") as fh:
        groups = json.load(fh)["groups"]
    if repo and repo in groups:
        return set(groups[repo])
    if len(groups) == 1:
        return set(next(iter(groups.values())))
    if repo:
        raise SystemExit(f"--repo {repo!r} is not a group in {workload_file}; "
                         f"expected one of {sorted(groups)}")
    return {i for ids in groups.values() for i in ids}


def _same_group(task, repo):
    """True when `task` belongs to the group `repo` names, by its own `repo` label.

    Matches the full slug and the bare repo name, so both a SWE-bench `pydata/xarray`
    and a Web-Bench `zustand` label resolve against the same --repo value."""
    label = str(task.get("repo") or "")
    if not label:
        return False
    return label == repo or label.split("/")[-1] == repo.split("/")[-1]


def parse_task_range(spec):
    """'A-B' (1-based, inclusive) -> the inclusive integer bounds, or SystemExit."""
    try:
        a, b = spec.split("-", 1)
        lo, hi = int(a), int(b)
    except ValueError:
        raise SystemExit(f"--task-range expects A-B (1-based, inclusive), got {spec!r}")
    if lo < 1 or hi < lo:
        raise SystemExit(f"--task-range expects 1 <= A <= B, got {spec!r}")
    return lo, hi


def load_tasks(tasks_file, repo, limit, workload=None, task_range=""):
    """Task stream as a list of {instance_id, problem_statement, repo}.

    With `workload` set (a `workloads/<domain>.json` manifest), keep exactly the ids it
    names — the reproducible path, and the one that survives repo slugs whose org differs
    from the repo name. Otherwise fall back to the legacy `repo` prefix match."""
    with open(tasks_file, encoding="utf-8") as fh:
        tasks = json.load(fh)
    if workload:
        wanted = workload_ids(workload, repo)
        tasks = [t for t in tasks if str(t.get("instance_id", "")) in wanted]
        # Ids are only unique WITHIN a group in some domains: every Web-Bench project
        # numbers its stream `init`, `task-1`..`task-20`, so an id match alone pulls in
        # all five projects' tasks interleaved -- and a Web-Bench stream is sequentially
        # dependent, so a mixed stream is not a smaller run but a meaningless one. When
        # the task file labels its rows with a group, narrow to the requested one.
        # SWE-bench ids are globally unique and its rows carry the exact repo slug, so
        # this is a no-op there; an unlabeled task file falls through unchanged.
        if repo:
            grouped = [t for t in tasks if _same_group(t, repo)]
            if grouped:
                tasks = grouped
        if not tasks:
            raise SystemExit(
                f"no tasks left after applying workload {workload}"
                + (f" (repo={repo})" if repo else "")
                + f"; {tasks_file} does not contain any of its {len(wanted)} ids")
    elif repo:
        tok = repo.split("/")[-1].replace("-", "_")
        alt = repo.split("/")[-1]
        tasks = [t for t in tasks
                 if str(t.get("instance_id", "")).replace("-", "_").startswith(tok)
                 or str(t.get("instance_id", "")).startswith(alt)] or tasks
    if task_range:
        lo, hi = parse_task_range(task_range)
        # Web-Bench streams number their tasks `task-1`..`task-N`; select by id, in
        # stream order, and refuse an id the stream does not have -- a silent partial
        # range would evaluate fewer tasks than the caller believes.
        wanted = {f"task-{i}" for i in range(lo, hi + 1)}
        selected = [t for t in tasks if str(t.get("instance_id", "")) in wanted]
        missing = wanted - {str(t.get("instance_id", "")) for t in selected}
        if missing:
            raise SystemExit(f"--task-range {task_range}: {sorted(missing)} are not in the "
                             f"task stream of {repo or 'the tasks file'}")
        tasks = selected
    for t in tasks:
        t.setdefault("repo", repo)
    return tasks[:limit] if limit else tasks


def restart_cell(cell, results_root, stamp=None):
    """Move an interrupted series root aside so a relaunch starts from an EMPTY series.

    A Web-Bench series is ONE sequential stream graded cumulatively: task i's verdict
    assumes the project tasks 0..i-1 built. Relaunching such a series in the same cell root
    (the historical resume: `--fresh` in place) therefore leaves the new rows of tasks 0..k
    beside the previous invocation's rows for k+1..n -- a trajectory no single stream
    produced, in which task k+1 is graded on files the current trajectory never built. The
    cell also still holds the series' Code Memory state, so the relaunch would learn on top
    of it.

    `--restart` moves the whole cell root -- rows, transcripts, run configs and state --
    under `<results_root>/_restarts/<UTC>/<arm>/<cell>`, then the driver runs the series
    again from the beginning into an empty root. The old trials stay on disk for diagnosis,
    outside the compared trajectory: aggregate.py skips `_`-prefixed top-level entries, so
    the archive is never indexed as an arm. Returns the archive path, or None when there was
    nothing to move (a lane starting from nothing must not create empty archives).
    """
    cell = os.path.abspath(cell)
    if not os.path.isdir(cell):
        return None
    if not glob.glob(os.path.join(cell, "**", "row.json"), recursive=True):
        return None
    stem = stamp or time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    parent = os.path.join(os.path.abspath(results_root), "_restarts", stem,
                          os.path.basename(os.path.dirname(cell)))
    os.makedirs(parent, exist_ok=True)
    dest = os.path.join(parent, os.path.basename(cell))
    n = 2
    while os.path.exists(dest):        # two restarts inside one second stay apart
        dest = os.path.join(parent, f"{os.path.basename(cell)}__{n}")
        n += 1
    shutil.move(cell, dest)
    return dest


def lift_overhead(row, srow):
    """Copy mechanism-overhead fields a mechanism reported on `srow` into `row`.

    row.json is the only artifact aggregate.py reads, so an overhead field that exists
    solely on the stream row is invisible to the cost basis. `untool_judge_tokens` is one:
    `tooling.after_task` writes the per-task instruction-aware tool judge's spend to `srow`
    alone, so without the lift every arm with judge=True -- untool-only and all four
    trimech variants -- would drop that line item from `cost_effective_tokens`. The bias
    would be one-directional: a baseline runs no judge, so only the arms under test would
    be flattered. Same shape as usage_incomplete in aggregate.py.

    A value the runner already put on `row` WINS: the harness sets spiral_judge_tokens
    itself during run_task, and `srow` may carry a stale or zeroed copy of it.

    Driven by ledger.OVERHEAD_KEYS so a newly added overhead field cannot silently open
    the same gap. Returns `row` for convenience.
    """
    for k in ledger.OVERHEAD_KEYS:
        if k not in row and srow.get(k) is not None:
            row[k] = srow[k]
    return row


def stream_line(srow, row):
    """One task's stream row: the caller's record -- where a mechanism attaches its own
    telemetry, the per-task Code Memory ledger included -- and the cost fields the row carries,
    so a report reads both bases off the same line.

    The comparative protocol's own fields travel too (`benchmark_protocol`, `conversations`,
    `learned`): a per-task stream that said nothing about the counting unit would leave a
    reader to infer it from the arm name, which is exactly what #154 forbids.
    """
    return {**srow, **{k: row.get(k) for k in (
        "input_tokens", "cache_read_input_tokens",
        "cache_creation_input_tokens", "output_tokens", "tokens_total",
        "optimizer_tokens", "codex_spiral_nudges", "protocol",
        "benchmark_protocol", "conversations", "learned",
        "code_memory_frozen", "lane") + ledger.OVERHEAD_KEYS
        if row.get(k) is not None or k in srow}}


def write_stream_line(stream, srow, row):
    """Append one task's line, and hand it to the OS now.

    The driver keeps the stream open for the whole cell, and a text file is block-buffered:
    an unflushed line lives in the process's own buffer and goes when the process does. The
    2026-12-07 Code Memory cell finished 18 tasks and left a 0-byte stream, taking every
    per-task ledger with it -- and `row.json` carries no ledger, so nothing else could say
    why admission had refused. A flushed line outlives the process; the task whose line is
    being written is the most an abrupt end can cost.
    """
    stream.write(json.dumps(stream_line(srow, row)) + "\n")
    stream.flush()


def main():
    # Credentials + data roots come from the git-ignored repo-root .env (see .env.example);
    # anything already exported in the shell wins. Harmless for --runner stub, which needs
    # no credentials at all.
    load_env()
    # The module that states the comparative protocol and its lanes (#154/#183): bound once
    # here, because the run's declaration outlives the branch that selected it.
    from te_bench import comparative
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--arm", required=True, choices=sorted(ARMS),
                    help="arm to run; %s additionally install an external tool scaffold "
                         "(experiments/te_bench/baselines/)"
                         % ", ".join(sorted(SCAFFOLD_ARMS)))
    ap.add_argument("--agent", default="claude", choices=["claude", "copilot", "codex", "pi", "vibe"],
                    help="the sealed agent (selects transcript schema + generic-vs-codex "
                         "mechanisms)")
    ap.add_argument("--repo", default="", help="repo slug, e.g. pydata/xarray")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--limit", type=int, default=0, help="cap tasks (0 = all)")
    ap.add_argument("--adapter", default="swebench",
                    choices=["swebench", "webbench", "creddata", "reposvul"])
    ap.add_argument("--tasks-file", required=True,
                    help="JSON list of {instance_id, problem_statement, repo} (a placeholder "
                         "you point at your dataset export; see README.md)")
    ap.add_argument("--workload", default="",
                    help="workloads/<domain>.json manifest naming the exact evaluated "
                         "instances; --tasks-file is filtered to it (and to --repo's group). "
                         "Committed in this repo — the reproducible way to pin a run.")
    ap.add_argument("--results-root", required=True,
                    help="<domain> results root; the arm subdir is created under it")
    ap.add_argument("--runner", default="stub",
                    help="'stub' (offline) or 'module:factory' returning an AgentRunner, "
                         "e.g. te_harness.swebench:make_runner (the published harness)")
    ap.add_argument("--model", default="agent")
    # An AGENT LABEL, not a model id. The between-task optimizer runs on the agent's own
    # model by construction (see the harness runners), so naming a model here would be the
    # one remaining way to charge mechanism overhead to a cheaper model than the arm was
    # measured on -- which would flatter the economized arm against a baseline that made
    # no such calls. A model id is refused rather than quietly diverting the ledger.
    ap.add_argument("--optimizer-model", default="agent",
                    help="agent label whose model runs the between-task optimizer "
                         "(agent|claude|copilot|codex|pi...); NOT a model id")
    ap.add_argument("--max-turns", type=int, default=80)
    ap.add_argument("--fresh", action="store_true",
                    help="ignore any saved cross-task state (start the stream cold)")
    ap.add_argument("--warm-stock", metavar="PATH", default=None,
                    help="EXPERIMENTAL opt-in warm-stock mode (ticket #106): restore the "
                         "Code Memory stock snapshot at PATH (a learning cell root or a "
                         "stock JSON) into this series' own cell, freeze the proposer and "
                         "all learning for the measurement (delivery stays active), and "
                         "file the results under <arm>--warm-stock-v1 with protocol identity "
                         "in every row. Refuses --fresh; a zero/invalid/unrelated stock "
                         "stops the run with a diagnosis before any task. Beside "
                         "--benchmark-protocol it is that lane's FROZEN mode (ticket #183): "
                         "the same restore and freeze, filed under "
                         "<arm>--historical-no-plugin and declared with protocol, lane and "
                         "mode. Without this flag nothing changes: same cold defaults as "
                         "always.")
    ap.add_argument("--protocol-tag", metavar="TAG", default=None,
                    help="EXPERIMENTAL opt-in label (ticket #106): file results under "
                         "<arm>--<TAG> and stamp every row with protocol: TAG, without "
                         "restoring any stock -- the paired mode's baseline arm, so both "
                         "arms of a pair are isolated and identified. --warm-stock sets "
                         "the tag to warm-stock-v1 by itself.")
    ap.add_argument("--code-memory-trust-header", action="store_true",
                    help="EXPERIMENTAL, ticket #115: deliver Code Memory's block under the "
                         "delivery header of that ticket's A/B instead of the product's. "
                         "Requires --warm-stock (the variant lives only on the frozen "
                         "stock); it changes no proof, admission, trigger, budget, storage "
                         "or cadence, and is not a setting.")
    ap.add_argument("--seed-tree", metavar="PATH", default=None,
                    help="EXPERIMENTAL (ticket #106, webbench only): stage PATH as the "
                         "evaluator's seed for this run -- a private shadow project whose "
                         "src-init is a content copy of PATH and whose task list is this "
                         "run's tasks, so the agent sees exactly the tree the pair "
                         "fingerprinted and no startTask (calibration) is emitted. Without "
                         "it the evaluator seeds from the project's own src/src-init.")
    ap.add_argument("--task-range", metavar="A-B", default="",
                    help="EXPERIMENTAL: evaluate the stream's tasks A..B (1-based, "
                         "inclusive, e.g. 17-20) instead of --limit's first N. Selects by "
                         "task id; refuses unknown ids.")
    ap.add_argument("--restart", action="store_true",
                    help="move an existing cell root aside into "
                         "<results-root>/_restarts/ and run the series again from the "
                         "beginning in an empty one (the honest way to relaunch an "
                         "interrupted series: see restart_cell)")
    ap.add_argument("--development", action="store_true",
                    help="run an UNQUALIFIED agent/runner/configuration combination as a "
                         "DEVELOPMENT run (#157): the absence of qualification is announced "
                         "before anything is built, every row carries "
                         "qualification=development, the results land under "
                         "<arm>--development, and aggregate.py keeps them out of the official "
                         "index. It converts only the 'not qualified' refusals -- a synthetic "
                         "runner, a lane with no matrix row, an ambiguous lane, a missing "
                         "attestation and versions that moved stay refused -- it does not "
                         "fall back to the host, it substitutes no runner, and it is not a "
                         "Docker qualification. Without this flag a campaign is strict, and it "
                         "also needs the pre-execution plan to authorize it.")
    ap.add_argument("--campaign-plan", metavar="PATH", default=None,
                    help="the pre-execution plan a CAMPAIGN is authorized by (#151/#157); "
                         "defaults to docs/benchmark/campaign-plan-151/plan.json. A missing, "
                         "incomplete, inconsistent or refused plan stops the run before a "
                         "runner is created, and the cell must fall inside its scope and "
                         "versions. A --development run does not consult it.")
    ap.add_argument("--benchmark-protocol", metavar="NAME", default=None,
                    help="EXPLICIT protocol selection (#154/#155): 'historical-no-plugin' "
                         "runs one of the four comparative arms on the historical harness, one "
                         "conversation per task, with no plugin on the lane, and attests each "
                         "task from its trace. Without this flag nothing changes: no protocol "
                         "field, no trace rule, no retry override. It is not a qualification: "
                         "the lane is still gated by te_bench.qualification.")
    args = ap.parse_args()

    if "-" in args.optimizer_model and any(
            args.optimizer_model.startswith(p)
            for p in ("claude-", "gpt-", "gemini-", "o1-", "o3-", "o4-")):
        raise SystemExit(
            f"--optimizer-model {args.optimizer_model!r} looks like a model id, but this "
            "flag takes an AGENT LABEL. The between-task optimizer runs on the agent's "
            "own model so mechanism overhead is priced on the same basis as the task "
            "rows; pass --optimizer-model agent (or the agent's name).")

    # The warm-stock mode is opt-in and mutually exclusive with the cold reset: restoring a
    # prepared stock and starting cold are two different protocols, and mixing them would
    # file a measurement that is neither.
    warm = args.warm_stock is not None
    if warm and args.fresh:
        raise SystemExit(
            "--warm-stock restores a prepared stock snapshot and freezes learning, so it "
            "cannot be combined with --fresh; the historical cold path (with or without "
            "--fresh) is unchanged and stays the default")
    # The delivery header of ticket #115 belongs to the warm-stock A/B, and to nothing else:
    # a cold run (learning, or no Code Memory at all) keeps the product's header, so the flag
    # is refused there rather than allowed to dress a cell that the experiment never measures.
    if args.code_memory_trust_header and not warm:
        raise SystemExit(
            "--code-memory-trust-header is ticket #115's delivery-header A/B and runs ONLY on "
            "the frozen stock: pass --warm-stock PATH with it. Without the flag the "
            "product's header is delivered, as always")
    # The protocol identity a run carries: the warm mode's own, an explicit opt-in tag
    # (the pair mode's baseline arm), or none -- the historical cold default. A FROZEN run on
    # the comparative lane carries none: its protocol is stated by that lane's own fields
    # (#154), and the mode by `code_memory_frozen` (#183).
    protocol_tag = (warm_stock.PROTOCOL
                    if warm and not args.benchmark_protocol else args.protocol_tag)

    # The comparative protocol (#154/#155) is SELECTED, never inferred from the arm name: a
    # `baseline`/`code-memory-only` cell also exists in the warm-stock and paired runs, and those
    # keep every rule they had. Two protocols on one run would file a measurement that is
    # neither, so the combination is refused rather than resolved -- while `--warm-stock` is the
    # frozen MODE of that one lane (#183): the stock is supplied, restored into the cell and
    # frozen, and the run states the protocol, the lane and the mode it applied.
    protocol = args.benchmark_protocol
    frozen = None
    if protocol:
        if args.protocol_tag:
            raise SystemExit(
                f"--benchmark-protocol {protocol!r} is the comparative benchmark's own protocol "
                f"and cannot be combined with --protocol-tag: a run is one protocol, and the "
                f"warm-stock and paired measurements keep their rules unchanged. A frozen stock "
                f"is this lane's own mode: pass --warm-stock PATH beside the selection instead.")
        try:
            protocol = comparative.require_selection(args.arm, protocol)
            if warm:
                # The declaration and the lane rule come from one function: a lane that may not
                # host a frozen stock is refused here, naming it, before anything is written.
                frozen = comparative.frozen_fields(lane_configuration(protocol))
        except comparative.ComparativeRefusal as refused:
            raise SystemExit(f"{refused.code}: {refused}")
        # The lane's own retry rule is what makes a task more than one conversation, and it is
        # read at CONSTRUCTION. One task is one conversation here, so the lane is constructed at
        # one attempt -- for THIS run, explicitly, and not by changing the historical default
        # (TE_WEBBENCH_RETRY stays 2 for every other use of the benchmark).
        os.environ["TE_WEBBENCH_RETRY"] = str(comparative.CONVERSATIONS_PER_TASK)
        print(f"[protocol {protocol}] {args.arm}: one conversation per task "
              f"(TE_WEBBENCH_RETRY={comparative.CONVERSATIONS_PER_TASK} for this run), plugin "
              f"{comparative.PLUGIN}")

    arm = ARMS[args.arm]
    mode, cfg_factory = arm.mode, arm.cfg
    # An arm-owned environment overlay (reasoning effort) is applied BEFORE the runner is
    # built, because the harness reads it at construction. The arm WINS over an inherited
    # value -- the name is the authority for what the cell contains -- so say so when it
    # overrides something the caller had set, rather than changing it silently.
    for key, value in arm.env.items():
        prior = os.environ.get(key)
        if prior is not None and prior != value:
            print(f"[arm {args.arm}] {key}: overriding inherited {prior!r} with {value!r}")
        os.environ[key] = value
    if arm.env:
        print(f"[arm {args.arm}] env: " +
              " ".join(f"{k}={v}" for k, v in sorted(arm.env.items())))
    if arm.scaffold:
        print(f"[arm {args.arm}] external tool scaffold: {arm.scaffold}")
    if args.code_memory_trust_header:
        print("[Code Memory] delivery header: trust (#115 experimental A/B, frozen stock only)")
    config = cfg_factory()
    # Tell the harness whether any mechanism on this arm will make a paid between-task
    # call, BEFORE the runner is built. A harness whose mechanism transport needs a live
    # preflight (te_harness.copilot's Messages endpoint) must not bill one, or depend on
    # one, for `baseline` -- which never calls it. Same launcher->harness seam as TE_AGENT
    # / TE_SCAFFOLD / TE_EFFORT_APPLIES; unset means "assume it might", which is the safe
    # default for any caller that does not set it. The warm measurement is the exception:
    # its Code Memory stage is frozen, so it makes NO proposer call and must not even pay
    # the endpoint preflight -- hence "0" whenever --warm-stock is active.
    os.environ["TE_OPTIMIZER_PREFLIGHT"] = (
        "1" if needs_optimizer(config) and not warm else "0")

    repo_tag = (args.repo.split("/")[-1] or "repo").replace("-", "_")
    cell = f"{repo_tag}_s{args.seed}"
    # Warm-mode (or explicitly tagged) results, state and manifests live under their own
    # arm subdir, so the aggregator indexes them as a separate arm and never mixes them
    # with the cold cells of the same arm name. A FROZEN cell is filed under its lane's own
    # name (`<arm>--historical-no-plugin`) for the same reason (#183): a learning cell and a
    # frozen one of one arm must never be one cell, one series and one stock directory. That
    # is a DIRECTORY identity only -- the row's `protocol` field stays the warm-stock
    # measurement's (#106), and the mode is stated by `code_memory_frozen`.
    lane_tag = frozen["lane"] if frozen else ""
    arm_dir = (f"{args.arm}--{protocol_tag or lane_tag}"
               if (protocol_tag or lane_tag) else args.arm)
    if args.development:
        # The development mark comes LAST so the markers compose: a tagged run stacks them
        # (`<arm>--warm-stock-v1--development`) and `aggregate.is_development_arm` reads the
        # last segment. Structural is the point -- a development cell must never be indexed
        # as the campaign cell it exercises a combination of.
        arm_dir = f"{arm_dir}--{DEVELOPMENT}"
    arm_root = os.path.join(args.results_root, arm_dir, cell)

    # --restart archives the EXISTING cell BEFORE anything is restored into it: doing it
    # the other way round would move the just-restored stock snapshot aside with the old
    # trials, and the run would measure an empty cell while the manifest claimed a
    # restored one.
    if args.restart:
        archived = restart_cell(arm_root, args.results_root)
        if archived:
            print(f"[restart] series root moved aside -> {archived}")
            print("[restart] the series starts from task 0 with empty state; the old "
                  "trials stay on disk, outside the compared trajectory")

    lane_checked = False
    if warm:
        # The stock gate fires BEFORE any runner is built (a paid preflight must not run
        # for a measurement that will not happen): a zero, invalid or unrelated stock
        # stops here with its diagnosis.
        if frozen:
            # ... and the LANE is asked before the stock is restored (#183): a frozen run
            # writes the stock into its cell, so a lane that may not run is refused while
            # the cell is still empty. `load_runner` is told the verdict was already given.
            gate_qualified_lane(args.agent, args.runner, frozen["lane"],
                                development=args.development)
            lane_checked = True
        os.makedirs(arm_root, exist_ok=True)
        # Each contract is re-verified against the tree the evaluator will actually seed
        # from, when that tree is knowable here (--seed-tree, else the Web-Bench project's
        # own src-init). When no tree can be resolved the gap is announced, not skipped:
        # the rest of the gate (structure, provenance, series) still runs, and the
        # delivery-time revalidation in after_tool still fails closed.
        label = comparative.FROZEN if frozen else warm_stock.PROTOCOL
        eval_root, root_reason = warm_stock._evaluation_root(
            args.seed_tree, repo=args.repo or repo_tag, adapter=args.adapter)
        if eval_root is None:
            print(f"[{label}] contracts not re-verified on a tree: {root_reason}")
        declaration = {}
        if frozen:
            # The cell states the identity of the RUN that restored it (#183), not this
            # module's default: the comparative lane's protocol, its lane, and the mode.
            declaration = {"protocol": comparative.PROTOCOL, "mode": comparative.FROZEN,
                           "lane": frozen["lane"]}
        manifest = warm_stock.restore_stock_snapshot(
            args.warm_stock, arm_root, args.repo or repo_tag, root=eval_root, **declaration)
        print(f"[{label}] protocol={manifest['protocol']} series={manifest['series']} "
              f"stock={manifest['source']} facts={manifest['diagnosis']['facts']} "
              f"contracts_valid_on_root={manifest['diagnosis']['contracts_valid_on_root']} "
              f"learning=frozen -> {arm_root}")
        if frozen:
            print(f"[{label}] lane={manifest['lane']} mode={manifest['mode']} "
                  f"(the stock is supplied and frozen: this run delivers it and never "
                  f"proposes, learns or saves)")

    adapter = load_adapter(args.adapter, args.tasks_file, args.repo)
    runner = load_runner(args.runner, args.agent, args.model, arm.scaffold,
                         arm=args.arm, protocol=protocol, seed=args.seed, repo=args.repo,
                         development=args.development, plan_path=args.campaign_plan,
                         lane_checked=lane_checked)
    if config.code_memory.enabled:
        # Before the first paid task: a runner with no delivery channel would file this
        # arm's rows as a Code Memory cell that never injected anything.
        require_code_memory_channel(runner, args.runner)
    # The comparative benchmark's own protocol (#154/#155), asked in the same place and for
    # the same reason: the four arms are the historical harness, one conversation per task,
    # and no plugin on the lane. Refused here, before any container or model call.
    protocol_fields = require_comparative_protocol(args.arm, protocol, runner, args.runner)
    synthetic = args.runner == "stub"
    tasks = load_tasks(args.tasks_file, args.repo, args.limit, args.workload,
                       task_range=args.task_range)
    if not tasks:
        raise SystemExit("no tasks after filtering")
    streams_dir = os.path.join(arm_root, "_streams")
    os.makedirs(streams_dir, exist_ok=True)

    econ = Economizer(config, agent=args.agent, repo=args.repo or repo_tag,
                      results_root=arm_root, fresh=args.fresh,
                      optimizer_model=args.optimizer_model, max_turns=args.max_turns,
                      runner=runner, adapter=adapter, frozen_code_memory=warm,
                      code_memory_delivery_header=(
                          TRUST_HEADER if args.code_memory_trust_header else None))

    # Optional stream-level seam. Most harnesses own nothing beyond a single task, but
    # some own the whole stream: Web-Bench's evaluator drives its project's 20 sequentially
    # dependent tasks itself, so it has to be told the stream before the first task and be
    # allowed to shut down after the last. A harness without these hooks is unaffected.
    if hasattr(runner, "begin_stream"):
        runner.begin_stream(tasks, results_root=arm_root, arm=args.arm,
                            repo=args.repo, seed=args.seed, seed_tree=args.seed_tree)

    stream_path = os.path.join(streams_dir, f"{repo_tag}__{mode}__stream.jsonl")
    if args.development:
        # Here, and not a line earlier: what authorized this cell (#157) is written only
        # once the cell is ADMITTED -- the qualification gate, the plan gate, the Code Memory
        # channel, the comparative protocol and the task list have all passed. A run that
        # was refused in development mode therefore leaves no marker claiming it happened;
        # the announcement on stderr is the refusal's own record, and the marker is the
        # execution's.
        marker = write_development_marker(arm_root, args.arm, args.repo or repo_tag, args.seed,
                                          args.agent, args.runner, protocol=protocol)
        print(f"!! [development] marked -> {marker} (qualification={DEVELOPMENT}, not "
              f"campaign-qualified)", file=sys.stderr)
    n_resolved = 0
    try:
        with open(stream_path, "w", encoding="utf-8") as stream:
            for i, task in enumerate(tasks):
                task["_index"] = i
                injected = econ.injection_prefix(task)
                exclude_tools = econ.build_tools(task, i)
                run_kwargs = dict(econ.run_kwargs(task))
                run_kwargs.setdefault("model", args.model)

                # Run-dir name: UTC timestamp first, then the stream index. The stamp
                # makes the directory unique, so re-running a cell ARCHIVES the previous
                # attempt beside the new one instead of overwriting its transcript in
                # place -- traces are the primary artifact and are not reproducible after
                # the fact. Timestamp-first also matches the historical results trees and
                # sorts chronologically; the index keeps stream order explicit and breaks
                # ties when two tasks land in the same second (an unreached Web-Bench task
                # costs no wall-clock at all). `mode` stays in the name because
                # aggregate.py recovers it from there.
                stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
                run_name = (f"{stamp}__{i:03d}__{args.agent}"
                            f"__{task.get('instance_id','inst')}"
                            f"__{args.arm}__s{args.seed}__{mode}")
                run_dir = os.path.join(arm_root, run_name)
                if protocol_fields:
                    # Before the task: an arm whose run_kwargs carries a spiral guard would
                    # nudge the agent into a SECOND conversation in the same container, which
                    # is the retry #154 removes -- refused loudly rather than folded as one
                    # learning unit.
                    try:
                        comparative.require_single_attempt(run_kwargs)
                    except comparative.ComparativeRefusal as refused:
                        raise SystemExit(f"{refused.code}: {refused}")
                row, saved_dir = runner.run_task(
                    task, arm=args.arm, injected=injected, exclude_tools=exclude_tools,
                    run_dir_path=run_dir, **run_kwargs)

                srow = {"resolved": row.get("resolved"), "num_turns": row.get("num_turns"),
                        "instance": task.get("instance_id", "")}
                # After the task, before the fold: what the trace says actually happened. A
                # task that was not executed is not a learning unit (#154) -- it folds
                # nothing, advances no cadence and calls no proposer, and it is still filed.
                attestation = None
                if protocol_fields:
                    try:
                        attestation = comparative.attest_task(args.arm, row, saved_dir,
                                                              synthetic=synthetic,
                                                              agent=args.agent)
                    except comparative.ComparativeRefusal as refused:
                        raise SystemExit(f"{refused.code}: {refused}")
                if attestation is not None and not attestation["learned"]:
                    opt_tokens, reason = 0, attestation["learning"]
                else:
                    opt_tokens, reason = econ.after_task(task, row, saved_dir, srow)
                row.setdefault("seed", args.seed)
                row.setdefault("run_dir", saved_dir)
                if args.development:
                    # The durable, per-row mark (#157): a development row is real, and it is
                    # not campaign-qualified. `aggregate.py` carries the same value in its
                    # `qualification` column, and keeps these arms out of the official index.
                    row["qualification"] = DEVELOPMENT
                if protocol_tag:
                    # Explicit protocol identity on every tagged row (the warm mode and
                    # the pair's baseline arm): these results are never aggregated or
                    # compared as if they came from the cold mode.
                    row["protocol"] = protocol_tag
                if protocol_fields:
                    # Which comparative protocol produced this row (#154/#155). It states
                    # its own counting unit and the plugin's absence, so a report reads the
                    # effective protocol off the row instead of assuming one.
                    row.update(protocol_fields)
                if frozen:
                    # The frozen MODE this run applied, and the lane it applied it on (#183):
                    # a row that carries it was measured on a restored stock, never learned.
                    row.update(frozen)
                if attestation is not None:
                    # What the trace attests: conversations started, and whether this task is
                    # a learning unit at all. `learned: false` cannot be mistaken for a fold.
                    row.update(attestation)
                row["optimizer_tokens"] = row.get("optimizer_tokens", 0) + (opt_tokens or 0)
                if config.code_memory.enabled:
                    # The parameters ACTUALLY used, in the artifact a reader and the
                    # aggregator see: run_config.json is the harness's, and it knows nothing
                    # of a mechanism the harness does not implement.
                    row["code_memory_config"] = asdict(config.code_memory)
                lift_overhead(row, srow)

                with open(os.path.join(saved_dir, "row.json"), "w", encoding="utf-8") as fh:
                    json.dump(row, fh, indent=2)
                write_stream_line(stream, srow, row)
                n_resolved += 1 if row.get("resolved") is True else 0
    finally:
        # A harness holding a stream-level resource (an evaluator process, a container
        # pool) must be able to release it even when the loop died mid-stream.
        if hasattr(runner, "end_stream"):
            runner.end_stream()

    print(f"arm={args.arm} agent={args.agent} repo={args.repo or repo_tag} "
          f"seed={args.seed} tasks={len(tasks)} resolved={n_resolved} -> {arm_root}")
    if frozen:
        print(f"protocol={comparative.PROTOCOL} lane={frozen['lane']} mode={comparative.FROZEN} "
              f"(the historical lane with a supplied, frozen stock: restored, delivery active, "
              f"nothing proposed, learned or saved)")
    elif warm:
        print(f"protocol={warm_stock.PROTOCOL} (warm-stock mode: stock restored, "
              f"learning frozen, delivery active)")
    print(f"stream -> {stream_path}")


if __name__ == "__main__":
    main()
