#!/usr/bin/env python3
"""Compare whole arms task by task, within ONE cost basis, and show what was left out.

A pair is (project, task, repetition id): the seed is part of a measurement, so
`demo_s0/t3` never pairs with `demo_s1/t3`, and the cells must come from the same agent and
model, because effective tokens describe one cost basis only. A task that is invalid in ANY
arm -- never reached by the evaluator, never graded, or measured with incomplete usage --
leaves the paired set entirely: one side would carry a measurement the other does not. Every
exclusion, every arm's own denominators and both cost bases are printed, so a partial
comparison cannot read as a complete one.

Two cost bases are reported apart:

  * `valid series` -- the paired, complete measurements. This is what two arms can be
    compared on.
  * `total known`   -- every `row.json` the cell holds, relaunches and interrupted trials
    included, with the count of trials whose usage is a LOWER BOUND (a killed rollout). It is
    never read as a complete figure and never enters a paired delta, but a relaunched trial
    was really paid for.

Two modes, one pairing rule:

    # the four-arm table
    python3 scripts/compare_arms.py \
        --cell baseline=$TE_DATA/results/<tree>/baseline/<cell> \
        --cell inject-only=$TE_DATA/results/<tree>/inject-only/<cell> \
        --cell code-memory-only=$TE_DATA/results/<tree>/code-memory-only/<cell> \
        --cell code-memory-microskills=$TE_DATA/results/<tree>/code-memory-microskills/<cell>

    # the historical two-cell comparison, plus the arm's own telemetry
    python3 scripts/compare_arms.py \
        --baseline $TE_DATA/results/<tree>/baseline/<cell> \
        --arm      $TE_DATA/results/<tree>/codex-inject/<cell>

Cost is the honest amortized basis (`pricing.effective_tokens` + `ledger.overhead`, so an
arm's own mechanism spend is charged to it). Stdlib only.
"""
import argparse
import glob
import importlib.util
import json
import os
import statistics as st
import sys

_EXPERIMENTS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [_EXPERIMENTS, os.path.dirname(_EXPERIMENTS)]  # te_harness; the core at the root
from tokeneconomizer import ledger                    # noqa: E402
from tokeneconomizer import pricing            # noqa: E402


def _sibling(name):
    """Import the report script next to this one.

    `aggregate.py` owns the verdicts this comparison must agree with (is this row a
    measurement? was the task reached? was it graded?). A second copy of those predicates
    would drift, and the two reports would then disagree about which tasks are comparable.
    """
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), name + ".py")
    spec = importlib.util.spec_from_file_location("_te_" + name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


AGG = _sibling("aggregate")


def load_cell(cell):
    """{instance: row} -- the LATEST run dir per instance (a re-run archives beside the old)."""
    rows, cfgs = {}, {}
    for rowf in sorted(glob.glob(os.path.join(cell, "20*", "row.json"))):
        try:
            r = json.load(open(rowf, encoding="utf-8"))
        except ValueError:
            continue
        inst = r.get("instance") or r.get("instance_id")
        if not inst:
            continue
        rows[inst] = r
        cf = os.path.join(os.path.dirname(rowf), "run_config.json")
        if os.path.exists(cf):
            try:
                cfgs[inst] = json.load(open(cf, encoding="utf-8"))
            except ValueError:
                pass
    return rows, cfgs


def load_trials(cell):
    """EVERY run dir of the cell, superseded attempts included (what was really spent)."""
    trials = []
    for rowf in sorted(glob.glob(os.path.join(cell, "20*", "row.json"))):
        try:
            trials.append(json.load(open(rowf, encoding="utf-8")))
        except ValueError:
            continue
    return trials


def cost(r):
    return pricing.effective_tokens(r) + ledger.overhead(r)


def cell_key(cell):
    """(project, repetition) from the cell directory name `<project>_s<seed>`."""
    return AGG.split_cell(os.path.basename(os.path.abspath(cell)))


def invalid(r):
    """Why this row cannot enter a paired cost comparison ("" when it can).

    Same verdicts as the cell summary, because a task one report calls a measurement and the
    other calls an absence makes the two reports disagree about the same series.
    """
    if AGG.unreached(r):
        return "unreached"
    ungraded, _ = AGG.not_graded(r)
    if ungraded:
        return "not_graded"
    incomplete, _ = AGG.usage_incomplete(r)
    if incomplete:
        return "usage_incomplete"
    return ""


def identity(rows, cfgs):
    """The cost basis a cell was produced on: agent, model, endpoint."""
    r0 = next(iter(rows.values()), {})
    c0 = next(iter(cfgs.values()), {})
    agents = sorted({str(r.get("agent") or "") for r in rows.values()} - {""})
    models = sorted({str(r.get("model") or "") for r in rows.values()} - {""})
    return {"agent": r0.get("agent"), "model": r0.get("model"),
            "agents": agents, "models": models,
            "endpoint": (c0.get("routing") or {}).get("base_url")}


def _parse_cells(specs):
    """`["baseline=/path", ...]` -> OrderedDict {label: path}."""
    cells = {}
    for spec in specs:
        if "=" not in spec:
            raise SystemExit(f"!! --cell needs LABEL=PATH, got {spec!r}")
        label, path = spec.split("=", 1)
        if label in cells:
            raise SystemExit(f"!! --cell {label}= given twice")
        cells[label] = path
    return cells


def paired(cells, allow_mixed_basis=False):
    """Pair 2+ cells on (project, task, repetition) within one cost basis.

    `cells` maps a label to a cell directory (`<results>/<arm>/<project>_s<seed>`).

    Returns {"pairs", "excluded", "per_arm", "problems", "identity"}:

      * `pairs`    -- the (project, task, repetition) keys valid in EVERY arm: the only tasks
                      a delta may be computed on.
      * `excluded` -- one entry per (arm, task) that left the set, with its reason:
                      "unreached" (the evaluator never ran it), "not_graded" (its eval did
                      not run), "usage_incomplete" (a killed rollout: a lower bound) or
                      "absent" (that arm has no such task). None of these is a zero.
      * `per_arm`  -- denominators and both cost bases for each arm: n_tasks (every task the
                      cell holds), n_valid (its own valid measurements), n_paired (how many
                      entered the shared set), resolve counts on both sets, mean/median/
                      pooled cost over the paired set, `valid_cost` (its own valid series)
                      and `total_known` (every trial on disk, `n_incomplete` of them lower
                      bounds).
      * `problems` -- why the comparison is partial: different repetitions or projects,
                      a cell that mixes agents/models, no shared task.

    A mixed basis (two agents or two models in one comparison) is REFUSED: their effective
    tokens are not the same unit, and averaging them produces a number that describes
    neither. `allow_mixed_basis=True` keeps the historical cross-endpoint case available but
    flags it in `problems`.
    """
    loaded = {}
    for label, path in cells.items():
        project, repetition = cell_key(path)
        rows, cfgs = load_cell(path)
        loaded[label] = {"path": path, "project": project, "repetition": repetition,
                         "rows": rows, "cfgs": cfgs, "trials": load_trials(path),
                         "identity": identity(rows, cfgs)}

    problems = []
    reps = sorted({c["repetition"] for c in loaded.values()})
    projects = sorted({c["project"] for c in loaded.values()})
    if len(reps) > 1:
        problems.append(f"repetition mismatch: the cells describe repetitions {reps}; a "
                        f"paired comparison needs the SAME repetition id on every arm (a "
                        f"seed is a repetition of the series, not a synonym for another)")
    if len(projects) > 1:
        problems.append(f"project mismatch: the cells describe projects {projects}; their "
                        f"tasks are different tasks, so nothing pairs")

    agents = sorted({a for c in loaded.values() for a in c["identity"]["agents"]})
    models = sorted({m for c in loaded.values() for m in c["identity"]["models"]})
    if len(agents) > 1 or len(models) > 1:
        msg = (f"mixed cost basis: agents={agents} models={models}. Effective tokens are "
               f"priced per model, so two agents or two models are not one unit -- run one "
               f"comparison per (agent, model) tree")
        if not allow_mixed_basis:
            raise ValueError(msg)
        problems.append(msg)
    for label, c in loaded.items():
        if len(c["identity"]["agents"]) > 1 or len(c["identity"]["models"]) > 1:
            problems.append(f"{label}: the cell ITSELF mixes agents/models "
                            f"({c['identity']['agents']} / {c['identity']['models']}); "
                            f"its mean describes no single cost basis")

    by_key = {}
    for label, c in loaded.items():
        for inst, row in c["rows"].items():
            key = (c["project"], inst, c["repetition"])
            by_key.setdefault(key, {})[label] = row

    pairs, excluded = [], []
    for key in sorted(by_key):
        present = by_key[key]
        reasons = {}
        for label in cells:
            row = present.get(label)
            if row is None:
                reasons[label] = "absent"
            else:
                why = invalid(row)
                if why:
                    reasons[label] = why
        if reasons:
            for label, why in sorted(reasons.items()):
                excluded.append({"key": key, "project": key[0], "task": key[1],
                                 "repetition": key[2], "arm": label, "reason": why})
        else:
            pairs.append(key)
    if not pairs:
        problems.append(f"no task pairs: none of the {len(cells)} arm(s) shares a valid "
                        f"(project, task, repetition) with all the others")

    per_arm = {}
    for label, c in loaded.items():
        rows, trials = c["rows"], c["trials"]
        valid = {inst: r for inst, r in rows.items() if not invalid(r)}
        paired_rows = [rows[key[1]] for key in pairs]
        costs = [cost(r) for r in paired_rows]
        incomplete = [r for r in trials if AGG.usage_incomplete(r)[0]]
        per_arm[label] = {
            "path": c["path"], "project": c["project"], "repetition": c["repetition"],
            "identity": c["identity"],
            "n_tasks": len(rows), "n_valid": len(valid), "n_paired": len(paired_rows),
            "n_resolved": sum(1 for r in paired_rows if r.get("resolved") is True),
            "n_resolved_valid": sum(1 for r in valid.values()
                                    if r.get("resolved") is True),
            "costs": costs,
            "mean": st.mean(costs) if costs else None,
            "median": st.median(costs) if costs else None,
            "pooled": sum(costs),
            "valid_cost": sum(cost(r) for r in valid.values()),
            "total_known": sum(cost(r) for r in trials),
            "n_trials": len(trials), "n_incomplete": len(incomplete),
        }
    return {"pairs": pairs, "excluded": excluded, "per_arm": per_arm,
            "problems": problems,
            "identity": {label: c["identity"] for label, c in loaded.items()}}


def describe(rows, cfgs, label):
    r0 = next(iter(rows.values()), {})
    c0 = next(iter(cfgs.values()), {})
    routing = c0.get("routing") or {}
    print(f"  {label:9s} n={len(rows):3d} agent={r0.get('agent')} model={r0.get('model')} "
          f"effort={r0.get('effort')} endpoint={routing.get('base_url')} "
          f"cli={r0.get('cli_version')}")


def _delta(per, ref, key):
    a, b = per[key], per[ref]
    if a["mean"] is None or not b["mean"]:
        return "n/a"
    return f"{100.0 * (a['mean'] - b['mean']) / b['mean']:+.1f}%"


def _print_multi(result, reference=None):
    """The four-arm table: denominators, paired figures, exclusions, both cost bases."""
    per = result["per_arm"]
    labels = list(per)
    ref = reference or labels[0]
    if ref not in per:
        raise SystemExit(f"!! --reference {ref!r} is not one of the cells: {labels}")
    print("== cells ==")
    for label in labels:
        ident = per[label]["identity"]
        print(f"  {label:22s} project={per[label]['project']} "
              f"repetition=s{per[label]['repetition']} n_tasks={per[label]['n_tasks']:3d} "
              f"agent={ident['agent']} model={ident['model']} "
              f"endpoint={ident['endpoint']}")
    if result["problems"]:
        print("  !! this comparison is PARTIAL:")
        for problem in result["problems"]:
            print(f"     - {problem}")

    print(f"\n== paired comparison over {len(result['pairs'])} task(s) "
          f"(project, task, repetition) ==")
    head = (f"  {'arm':22s} {'n_tasks':>7s} {'n_valid':>7s} {'n_paired':>8s} "
            f"{'resolved':>8s} {'mean eff':>10s} {'delta':>8s}")
    print(head)
    for label in labels:
        a = per[label]
        mean = f"{a['mean']:,.0f}" if a["mean"] is not None else "n/a"
        delta = _delta(per, ref, label) if label != ref else "-"
        print(f"  {label:22s} {a['n_tasks']:7d} {a['n_valid']:7d} {a['n_paired']:8d} "
              f"{a['n_resolved']:8d} {mean:>10s} {delta:>8s}")
    print(f"  (delta is the paired mean effective-token cost against {ref}; the "
          f"per-arm n_valid column is each arm's OWN valid measurements, the n_paired column "
          f"is what the deltas actually rest on)")

    if result["excluded"]:
        print(f"\n== excluded from the paired set ({len(result['excluded'])}) ==")
        print(f"  {'arm':22s} {'task':22s} {'repetition':10s} reason")
        for e in result["excluded"]:
            print(f"  {e['arm']:22s} {e['task']:22s} s{e['repetition']:9s} {e['reason']}")
        print("  (an unreached task was never attempted, a not_graded one was never "
              "scored and an incomplete-usage one is a LOWER BOUND: none of them is a zero, "
              "and none may enter a paired delta)")

    print("\n== cost bases (eff tokens) ==")
    print(f"  {'arm':22s} {'valid_series':>13s} {'total_known':>12s} {'trials':>7s} "
          f"{'incomplete':>11s}")
    for label in labels:
        a = per[label]
        print(f"  {label:22s} {a['valid_cost']:13,.0f} {a['total_known']:12,.0f} "
              f"{a['n_trials']:7d} {a['n_incomplete']:11d}")
    print("  (valid_series = the paired arms' complete measurements; total_known = every "
          "trial on disk, relaunches and interrupted ones included; incomplete counts the "
          "trials whose usage is a lower bound, never a complete figure)")


def _print_two_arm(base, arm, bcfg, acfg, labels):
    """The historical single-arm comparison: cost, flips, and the arm's telemetry."""
    print("== cells ==")
    describe(base, bcfg, labels[0])
    describe(arm, acfg, labels[1])


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--baseline", help="baseline cell (<results>/<arm>/<project>_s<seed>)")
    ap.add_argument("--arm", help="arm cell to compare against the baseline")
    ap.add_argument("--cell", action="append", default=[], metavar="LABEL=PATH",
                    help="one cell of the multi-arm table; repeat it once per arm "
                         "(e.g. --cell baseline=<path> --cell code-memory-only=<path>)")
    ap.add_argument("--reference", help="arm the deltas are taken against (default: first)")
    ap.add_argument("--allow-mixed-basis", action="store_true",
                    help="compare cells from different agents/models anyway, and say loudly "
                         "that the figures are not one unit")
    ap.add_argument("--json", help="write the comparison here")
    args = ap.parse_args()

    if args.cell:
        cells = _parse_cells(args.cell)
        try:
            result = paired(cells, allow_mixed_basis=args.allow_mixed_basis)
        except ValueError as err:
            sys.exit(f"!! {err}")
        _print_multi(result, args.reference)
        if args.json:
            json.dump({"pairs": [list(k) for k in result["pairs"]],
                       "excluded": result["excluded"], "problems": result["problems"],
                       "per_arm": {k: {kk: vv for kk, vv in v.items() if kk != "costs"}
                                   for k, v in result["per_arm"].items()}},
                      open(args.json, "w"), indent=1)
        return

    if not (args.baseline and args.arm):
        ap.error("give --baseline and --arm, or --cell LABEL=PATH once per arm")
    labels = ("baseline", "arm")
    try:
        result = paired({"baseline": args.baseline, "arm": args.arm},
                        allow_mixed_basis=args.allow_mixed_basis)
    except ValueError as err:
        sys.exit(f"!! {err}")
    base, bcfg = load_cell(args.baseline)
    arm, acfg = load_cell(args.arm)
    _print_two_arm(base, arm, bcfg, acfg, labels)
    for problem in result["problems"]:
        print(f"  !! {problem}")

    pairs = result["pairs"]
    if not pairs:
        sys.exit("no paired, valid task to compare (see the exclusions below)")
    insts = [key[1] for key in pairs]
    excluded = result["excluded"]
    if excluded:
        print(f"  excluded from the paired set: {len(excluded)} "
              f"(unreached / not_graded / usage_incomplete / absent -- see --cell mode for "
              f"the detail)")
        for e in excluded[:8]:
            print(f"    {e['arm']:9s} {e['task']} s{e['repetition']} {e['reason']}")

    bc = [cost(base[i]) for i in insts]
    ac = [cost(arm[i]) for i in insts]
    deltas = [(a - b) / b if b else 0.0 for a, b in zip(ac, bc)]
    br = sum(1 for i in insts if base[i].get("resolved") is True)
    ar = sum(1 for i in insts if arm[i].get("resolved") is True)
    flips_lost = [i for i in insts
                  if base[i].get("resolved") is True and arm[i].get("resolved") is not True]
    flips_won = [i for i in insts
                 if arm[i].get("resolved") is True and base[i].get("resolved") is not True]
    oh = sum(ledger.overhead(arm[i]) for i in insts)

    print(f"\n== paired comparison over {len(insts)} tasks "
          f"(project, task, repetition) ==")
    print(f"  {'':22s} {'baseline':>12s} {'arm':>12s} {'delta':>9s}")
    print(f"  {'resolved':22s} {br:12d} {ar:12d} {ar - br:+9d}")
    print(f"  {'mean eff tokens':22s} {st.mean(bc):12,.0f} {st.mean(ac):12,.0f} "
          f"{100 * (st.mean(ac) - st.mean(bc)) / st.mean(bc):+8.1f}%")
    print(f"  {'median eff tokens':22s} {st.median(bc):12,.0f} {st.median(ac):12,.0f} "
          f"{100 * (st.median(ac) - st.median(bc)) / st.median(bc):+8.1f}%")
    print(f"  {'pooled eff tokens':22s} {sum(bc):12,.0f} {sum(ac):12,.0f} "
          f"{100 * (sum(ac) - sum(bc)) / sum(bc):+8.1f}%")
    print(f"  {'mean steps':22s} {st.mean(base[i].get('num_turns') or 0 for i in insts):12.1f} "
          f"{st.mean(arm[i].get('num_turns') or 0 for i in insts):12.1f}")
    print(f"  paired per-task delta: mean {100 * st.mean(deltas):+.1f}%, median "
          f"{100 * st.median(deltas):+.1f}%; arm cheaper on {sum(1 for d in deltas if d < 0)}/{len(deltas)} tasks")
    print(f"  mechanism overhead charged to the arm: {oh:,.0f} eff tokens")
    print(f"  resolve flips: lost {len(flips_lost)} {flips_lost[:6]}  won {len(flips_won)} {flips_won[:6]}")

    # ---- valid series vs total known spend, for both sides ------------------------------
    print("\n== cost bases (eff tokens) ==")
    print(f"  {'cell':22s} {'valid_series':>13s} {'total_known':>12s} {'trials':>7s} "
          f"{'incomplete':>11s}")
    for label in labels:
        a = result["per_arm"][label]
        print(f"  {label:22s} {a['valid_cost']:13,.0f} {a['total_known']:12,.0f} "
              f"{a['n_trials']:7d} {a['n_incomplete']:11d}")
    print(f"  (the paired delta above rests on the {len(insts)} complete tasks both sides "
          f"share; total_known is everything the cells spent, relaunches and interrupted "
          f"trials included, and is NOT comparable)")

    # ---- injection telemetry on the arm ----
    with_prefix = sum(1 for i in insts if (acfg.get(i, {}).get("injection") or {}).get("present"))
    chars = [acfg[i]["injection"]["chars"] for i in insts
             if (acfg.get(i, {}).get("injection") or {}).get("present")]
    print(f"\n== injection telemetry (arm) ==")
    print(f"  tasks with a prefix: {with_prefix}/{len(insts)}; prefix chars mean "
          f"{st.mean(chars) if chars else 0:,.0f} (~{(st.mean(chars) / 4) if chars else 0:,.0f} tokens)")
    if with_prefix:
        wp = [i for i in insts if (acfg.get(i, {}).get("injection") or {}).get("present")]
        wo = [i for i in insts if i not in set(wp)]
        for name, grp in (("with prefix", wp), ("without", wo)):
            if grp:
                print(f"  {name:12s} n={len(grp):3d} arm mean={st.mean(cost(arm[i]) for i in grp):,.0f} "
                      f"baseline mean={st.mean(cost(base[i]) for i in grp):,.0f} "
                      f"delta={100 * (st.mean(cost(arm[i]) for i in grp) / st.mean(cost(base[i]) for i in grp) - 1):+.1f}% "
                      f"resolved arm={sum(1 for i in grp if arm[i].get('resolved') is True)} "
                      f"base={sum(1 for i in grp if base[i].get('resolved') is True)}")

    # ---- learned environment facts (envfacts profile state saved beside the cell) ----
    for state in glob.glob(os.path.join(args.arm, "envfacts_state", "*.json")):
        d = json.load(open(state, encoding="utf-8"))
        print(f"\n== learned facts ({os.path.basename(state)}, {d.get('now')} tasks folded) ==")
        for fid, f in sorted(d.get("facts", {}).items()):
            life = f["life"]
            print(f"  {life['state']:9s} fire={life['fire_num']}/{life['fire_den']} "
                  f"promoted@{life.get('promoted_at')} retired@{life.get('retired_at')}  {fid}")
        # the block that would be rendered next, from the saved state
        from tokeneconomizer.microskills import EnvFactsDistiller
        dist = EnvFactsDistiller.load(d["repo"], args.arm)
        block = dist.render()
        print("  current block:" + ("\n    " + block.replace("\n", "\n    ") if block else " (none)"))
    # ---- per-task telemetry from the stream: when did the block first appear ----
    for sp in glob.glob(os.path.join(args.arm, "_streams", "*.jsonl")):
        first = None
        with open(sp, encoding="utf-8") as fh:
            for i, line in enumerate(fh):
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                mf = row.get("manual_facts") or {}
                if first is None and any(isinstance(v, dict) and v.get("inject") for v in mf.values()):
                    first = i
        print(f"  first task index with an injectable fact (stream): {first}")

    if args.json:
        json.dump({"pairs": len(insts), "baseline_resolved": br, "arm_resolved": ar,
                   "baseline_mean": st.mean(bc), "arm_mean": st.mean(ac),
                   "baseline_median": st.median(bc), "arm_median": st.median(ac),
                   "paired_delta_mean": st.mean(deltas), "paired_delta_median": st.median(deltas),
                   "flips_lost": flips_lost, "flips_won": flips_won,
                   "tasks_with_prefix": with_prefix,
                   "excluded": excluded, "problems": result["problems"],
                   "valid_cost": {k: result["per_arm"][k]["valid_cost"] for k in labels},
                   "total_known": {k: result["per_arm"][k]["total_known"] for k in labels}},
                  open(args.json, "w"), indent=1)


if __name__ == "__main__":
    main()
