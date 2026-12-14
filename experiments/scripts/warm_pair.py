#!/usr/bin/env python3
"""The paired warm-stock evaluation driver (ticket #106, risk 2 of #107).

One invocation runs ONE task/seed pair: the same prepared starting tree for two arms --
A = `baseline` (no injection) and B = `code-memory-only` in warm mode (stock restored from
the frozen snapshot, learning frozen, delivery active) -- in the order `--order` names
(alternate AB / BA across repetitions; seeds 0/1/2 repeat the pair).

The blocking control this driver adds over two plain `run_experiment.py` calls is the
IDENTITY OF THE STARTING TREE (risk 2): one independently prepared task/seed snapshot is
copied into two isolated arm trees, and a deterministic content fingerprint -- over
tracked, uncommitted and untracked files alike, never the git SHA alone -- is verified and
recorded BEFORE each arm launches. A copy whose fingerprint diverges from the snapshot's
is rejected before launch; a divergence discovered after execution is recorded and marks
the pair INVALID in the manifest, so it is never included in the compared deltas. Traces
are always kept.

Each arm is launched through the real `run_experiment.py` CLI (the same interface the
cold benchmark uses), with `TE_KEEP_WORKSPACES=1` so the attempt roots survive for
evidence. Both arms get `--seed-tree <their own fingerprinted copy>`, which stages a
private shadow project in the Web-Bench checkout (writable `projects/` required) whose
`src-init` is that copy; immediately before the evaluator starts, the staged seed's
content map is checked against the arm copy and recorded in `seed_attestation.json` --
a divergent seed blocks the launch. The shadow is removed when the run closes (kept with
`TE_KEEP_WORKSPACES=1`); the original project is never modified. Arm B additionally gets
`--warm-stock`, so its rows carry the protocol identity `warm-stock-v1` and its results
land under `code-memory-only--warm-stock-v1/`; arm A gets `--protocol-tag warm-stock-v1`
and lands under `baseline--warm-stock-v1/`, so NEITHER arm is filed under a cold-named
directory.

The snapshot itself is prepared independently of both arms (learning phase over tasks
1-16, then a copy of the resulting project state before task 17); this driver never
builds it and never reads future tasks into it. No campaign has been run with this
driver yet -- it is offline preparation only.

`--benchmark-protocol NAME` puts the pair on the comparative benchmark's historical lane
(ticket #183), which is the one lane the tickets #125/#126 authorise: both arms carry the
selection (arm A as the lane's control, arm B with `--warm-stock` as its frozen measurement),
neither carries `--protocol-tag` any more, and `pair_manifest.json` states the protocol, the
lane and the mode instead of this driver's own warm-stock identity. The lane is stated once and
checked once (`te_bench.comparative.frozen_fields`): a frozen pair named for another lane is
refused there, naming that lane, before the snapshot is fingerprinted. Without the flag the
pair keeps the warm-stock-v1 identity it always had.

Usage (offline smoke with the stub runner; evaluate the warm range, not a prefix):

    python scripts/warm_pair.py --snapshot /path/to/snap --stock /path/to/learn-cell \
        --repo expressjs --seed 0 --adapter webbench --agent vibe \
        --tasks-file "$TOKENECONOMIZER_WEBBENCH_TASKS" \
        --workload ../workloads/webbench.json --task-range 17-20 --order AB \
        --results-root /path/to/pairs --runner stub

"""

import argparse
import hashlib
import json
import os
import subprocess
import sys

_EXPERIMENTS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [_EXPERIMENTS, os.path.dirname(_EXPERIMENTS)]

from te_bench import comparative                                    # noqa: E402
from te_bench import warm_stock                                     # noqa: E402
from te_bench.warm_stock import (PairLaunchError, PROTOCOL,  # noqa: E402,F401
                                 _load_stock_file, arm_entry, check_launch_boundary,
                                 fingerprint_tree, prepare_arm_copy, reconcile_pair,
                                 write_manifest)

DRIVER = os.path.join(_EXPERIMENTS, "scripts", "run_experiment.py")

# The two arms of the pair, in label order: A is the no-injection baseline, B is Code Memory
# alone in warm mode. Everything else (prompts, model, tools, budgets, grader, versions)
# is identical because both arms go through the same driver with the same arguments.
PAIR_ARMS = (("A", "baseline", False), ("B", "code-memory-only", True))


def _lane_statement(args):
    """The lane this pair states (`--benchmark-protocol`), or '' when it states none (#183).

    Read with `getattr` on purpose: `run_pair` is also called with an arguments object a caller
    built itself -- the warm-stock tests do -- and an object that carries no lane statement
    means this pair keeps the warm-stock-v1 identity it always had, exactly like a CLI
    invocation without the flag.
    """
    return getattr(args, "benchmark_protocol", "") or ""


def _load_stock_state(stock_source):
    with open(_load_stock_file(stock_source), encoding="utf-8") as fh:
        return json.load(fh)


def build_manifest(args, snapshot_id, stock_diagnosis, frozen=None):
    """The pair manifest's skeleton: explicit protocol identity, the snapshot's identity,
    the frozen stock's provenance and diagnosis, and the empty per-arm records.

    `frozen` is the declaration `te_bench.comparative.frozen_fields` returned for the lane the
    pair states (#183): a pair launched on the historical no-plugin lane files its protocol,
    its lane and the MODE it applied, instead of this driver's own warm-stock identity.
    """
    manifest = {"protocol": PROTOCOL, "mode": warm_stock.MODE,
                "snapshot": {"path": os.path.abspath(args.snapshot), "id": snapshot_id},
                "stock": {"source": os.path.abspath(args.stock),
                          "sha256": _file_sha256(_load_stock_file(args.stock)),
                          "diagnosis": stock_diagnosis},
                "task": {"repo": args.repo, "seed": args.seed, "adapter": args.adapter,
                         "agent": args.agent, "runner": args.runner, "order": args.order,
                         "tasks_file": os.path.abspath(args.tasks_file),
                         "workload": os.path.abspath(args.workload) if args.workload else None,
                         "limit": args.limit, "task_range": args.task_range},
                "arms": [], "pair_valid": None, "problems": []}
    if frozen:
        manifest.update({"protocol": comparative.PROTOCOL, "lane": frozen["lane"],
                         "mode": comparative.FROZEN})
    return manifest


def _file_sha256(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def _arm_command(args, label, arm, warm, results_root, seed_tree):
    """The real driver invocation for one arm of the pair.

    `seed_tree` is THIS arm's fingerprinted copy of the snapshot: it is handed to the
    driver, which stages it as the evaluator's actual seed (`--seed-tree`), so the
    recorded fingerprint attests the code the agent sees. Both arms carry the pair's
    protocol tag -- the baseline arm via `--protocol-tag`, the warm arm via
    `--warm-stock` -- so neither is filed under a cold-named arm dir.

    `--benchmark-protocol` (#183) replaces that tag on BOTH arms: a pair on the historical
    no-plugin lane states the lane once, for the arm that measures a frozen stock and for the
    control that must run beside it on the same one, and the driver's own protocol fields are
    what identify the cell. The warm arm keeps `--warm-stock`: the stock, not the name, is
    what makes its stock frozen.
    """
    cmd = [sys.executable, DRIVER,
           "--arm", arm, "--agent", args.agent, "--repo", args.repo,
           "--seed", str(args.seed), "--adapter", args.adapter,
           "--tasks-file", args.tasks_file, "--results-root", results_root,
           "--runner", args.runner, "--model", args.model,
           "--max-turns", str(args.max_turns),
           "--seed-tree", seed_tree]
    if args.workload:
        cmd += ["--workload", args.workload]
    if args.task_range:
        cmd += ["--task-range", args.task_range]
    elif args.limit:
        cmd += ["--limit", str(args.limit)]
    lane = _lane_statement(args)
    if lane:
        cmd += ["--benchmark-protocol", lane]
    if warm:
        cmd += ["--warm-stock", args.stock]
    elif not lane:
        cmd += ["--protocol-tag", PROTOCOL]
    return cmd


def run_pair(args, between_arms=None):
    """Run the pair. Returns the manifest; refuses (PairLaunchError/StockError) before any
    launch when the stock is unusable or a starting tree diverges.

    `between_arms(label, manifest)`, when given, runs after each arm's launch -- the seam
    a repetition harness uses to alternate or to observe the pair between arms.
    """
    if not os.path.isdir(args.snapshot):
        raise warm_stock.StockError(f"warm pair: no snapshot tree at {args.snapshot!r}")

    # The lane this pair states, when it states one (#183): a frozen pair on the historical
    # no-plugin lane. `frozen_fields` is the module that owns the rule, so a pair named for
    # another lane is refused there -- naming the lane -- before any snapshot or stock is read.
    lane = _lane_statement(args)
    frozen = comparative.frozen_fields(lane) if lane else None

    snapshot_id = fingerprint_tree(args.snapshot)
    # The stock gate, against the actual starting tree: a zero/invalid/unrelated stock
    # (including one whose contracts do not hold on this code) stops the pair here.
    stock_state = _load_stock_state(args.stock)
    stock_diagnosis = warm_stock.validate_stock(
        stock_state, repo=args.repo.split("/")[-1] or args.repo, root=args.snapshot)

    order = [l for l in args.order.upper() if l in ("A", "B")]
    if sorted(order) != ["A", "B"]:
        raise SystemExit(f"--order must be a permutation of AB, got {args.order!r}")

    manifest = build_manifest(args, snapshot_id, stock_diagnosis, frozen=frozen)
    manifest_path = os.path.join(args.results_root, "pair_manifest.json")
    os.makedirs(args.results_root, exist_ok=True)

    labels = {label: arm for label, arm, _warm in PAIR_ARMS}
    warms = {label: warm for label, _arm, warm in PAIR_ARMS}
    for label in order:
        arm = labels[label]
        pair_dir = os.path.join(args.results_root, label)
        copy = prepare_arm_copy(args.snapshot, os.path.join(pair_dir, "tree"))
        fingerprint = fingerprint_tree(copy)
        entry = arm_entry(label, arm, copy, fingerprint, snapshot_id)
        entry["seed_tree"] = os.path.abspath(copy)  # handed to the runner as --seed-tree
        manifest["arms"].append(entry)
        write_manifest(manifest_path, manifest)      # recorded BEFORE the launch
        # The blocking control: a divergent starting tree is refused before launch.
        check_launch_boundary(snapshot_id, fingerprint, label=label,
                              snapshot_id=snapshot_id)
        results_root = os.path.join(pair_dir, "results")
        env = dict(os.environ)
        env["TE_KEEP_WORKSPACES"] = "1"             # roots survive for evidence
        proc = subprocess.run(
            _arm_command(args, label, arm, warms[label], results_root, copy), env=env)
        entry["launched"] = True
        entry["exit_code"] = proc.returncode
        entry["results_root"] = results_root
        write_manifest(manifest_path, manifest)
        if proc.returncode != 0:
            raise PairLaunchError(
                f"warm pair: arm {label} ({arm}) exited {proc.returncode}; the pair is "
                f"incomplete, see {manifest_path}")
        if between_arms is not None:
            between_arms(label, manifest)

    manifest = reconcile_pair(manifest)
    write_manifest(manifest_path, manifest)
    return manifest


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--snapshot", required=True,
                    help="the one independently prepared task/seed snapshot (a tree) both "
                         "arms start from")
    ap.add_argument("--stock", required=True,
                    help="the frozen stock: a learning cell root or a stock JSON file")
    ap.add_argument("--repo", required=True, help="Web-Bench project, e.g. expressjs")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--adapter", default="webbench",
                    choices=["swebench", "webbench", "creddata", "reposvul"])
    ap.add_argument("--agent", default="vibe",
                    choices=["claude", "copilot", "codex", "pi", "vibe"])
    ap.add_argument("--model", default="agent")
    ap.add_argument("--runner", default="stub",
                    help="'stub' (offline) or 'module:factory', as in run_experiment.py")
    ap.add_argument("--tasks-file", required=True)
    ap.add_argument("--workload", default="")
    ap.add_argument("--limit", type=int, default=0, help="cap tasks (0 = all); takes the "
                         "FIRST N tasks of the stream")
    ap.add_argument("--task-range", default="", metavar="A-B",
                    help="evaluate the stream's tasks A..B (1-based, inclusive, e.g. "
                         "17-20) instead of --limit's first N; preferred for the warm "
                         "evaluation phase because a mid-stream range is staged without "
                         "startTask, so the evaluator never switches to the calibration "
                         "seed (the solved src)")
    ap.add_argument("--max-turns", type=int, default=80)
    ap.add_argument("--order", default="AB",
                    help="arm order for this pair: AB or BA (alternate across seeds)")
    ap.add_argument("--benchmark-protocol", metavar="NAME", default="",
                    help="run the pair on the comparative benchmark's historical lane "
                         "(ticket #183), whose one name is the frozen mode's only home: both "
                         "arms carry it, arm A without a stock and arm B with --warm-stock "
                         "frozen. Without it the pair keeps the warm-stock-v1 identity it had "
                         "(`--protocol-tag` on A, `--warm-stock` on B).")
    ap.add_argument("--results-root", required=True,
                    help="the pair's root; each arm gets <root>/<label>/{tree,results} and "
                         "the manifest is <root>/pair_manifest.json")
    args = ap.parse_args()

    manifest = run_pair(args)
    print(f"protocol={manifest['protocol']} snapshot={manifest['snapshot']['id'][:12]} "
          f"pair_valid={manifest['pair_valid']}")
    for entry in manifest["arms"]:
        print(f"  arm {entry['label']}={entry['arm']} fingerprint="
              f"{entry['fingerprint'][:12]} launched={entry['launched']} "
              f"-> {entry.get('results_root')}")
    if manifest["problems"]:
        for problem in manifest["problems"]:
            print(f"  PROBLEM: {problem}")
    print(f"manifest -> {os.path.join(args.results_root, 'pair_manifest.json')}")


if __name__ == "__main__":
    main()
