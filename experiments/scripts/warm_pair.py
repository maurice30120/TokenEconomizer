#!/usr/bin/env python3
"""The paired warm-stock evaluation driver (ticket #106, risk 2 of #107).

One invocation runs ONE task/seed pair: the same prepared starting tree for two arms --
A = `baseline` (no injection) and B = `knowledge-only` in warm mode (stock restored from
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
land under `knowledge-only--warm-stock-v1/`; arm A gets `--protocol-tag warm-stock-v1`
and lands under `baseline--warm-stock-v1/`, so NEITHER arm is filed under a cold-named
directory.

The snapshot itself is prepared independently of both arms (learning phase over tasks
1-16, then a copy of the resulting project state before task 17); this driver never
builds it and never reads future tasks into it. No campaign has been run with this
driver yet -- it is offline preparation only.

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

from te_bench import warm_stock                                     # noqa: E402
from te_bench.warm_stock import (PairLaunchError, PROTOCOL,  # noqa: E402,F401
                                 arm_entry, check_launch_boundary, fingerprint_tree,
                                 prepare_arm_copy, reconcile_pair, write_manifest)

DRIVER = os.path.join(_EXPERIMENTS, "scripts", "run_experiment.py")

# The two arms of the pair, in label order: A is the no-injection baseline, B is Knowledge
# alone in warm mode. Everything else (prompts, model, tools, budgets, grader, versions)
# is identical because both arms go through the same driver with the same arguments.
PAIR_ARMS = (("A", "baseline", False), ("B", "knowledge-only", True))


def _load_stock_state(stock_source):
    from te_bench.warm_stock import _load_stock_file
    with open(_load_stock_file(stock_source), encoding="utf-8") as fh:
        return json.load(fh)


def build_manifest(args, snapshot_id, stock_diagnosis):
    """The pair manifest's skeleton: explicit protocol identity, the snapshot's identity,
    the frozen stock's provenance and diagnosis, and the empty per-arm records."""
    return {"protocol": PROTOCOL, "mode": warm_stock.MODE,
            "snapshot": {"path": os.path.abspath(args.snapshot), "id": snapshot_id},
            "stock": {"source": os.path.abspath(args.stock),
                      "sha256": _file_sha256(_stock_file(args.stock)),
                      "diagnosis": stock_diagnosis},
            "task": {"repo": args.repo, "seed": args.seed, "adapter": args.adapter,
                     "agent": args.agent, "runner": args.runner, "order": args.order,
                     "tasks_file": os.path.abspath(args.tasks_file),
                     "workload": os.path.abspath(args.workload) if args.workload else None,
                     "limit": args.limit, "task_range": args.task_range},
            "arms": [], "pair_valid": None, "problems": []}


def _stock_file(source):
    from te_bench.warm_stock import _load_stock_file
    return _load_stock_file(source)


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
    if warm:
        cmd += ["--warm-stock", args.stock]
    else:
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

    snapshot_id = fingerprint_tree(args.snapshot)
    # The stock gate, against the actual starting tree: a zero/invalid/unrelated stock
    # (including one whose contracts do not hold on this code) stops the pair here.
    stock_state = _load_stock_state(args.stock)
    stock_diagnosis = warm_stock.validate_stock(
        stock_state, repo=args.repo.split("/")[-1] or args.repo, root=args.snapshot)

    order = [l for l in args.order.upper() if l in ("A", "B")]
    if sorted(order) != ["A", "B"]:
        raise SystemExit(f"--order must be a permutation of AB, got {args.order!r}")

    manifest = build_manifest(args, snapshot_id, stock_diagnosis)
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
