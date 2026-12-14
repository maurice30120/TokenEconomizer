#!/usr/bin/env python3
"""Flatten a results tree into per-task and per-cell CSV tables.

Walks a results ROOT of the shape ``<arm>/<repo>_s<seed>/**/row.json`` (the layout the
runner writes and the curated exports keep) and emits, next to it:

  * all_rows.csv        -- one row per task-run (every field the comparisons read)
  * summary_by_cell.csv -- one row per (arm, repo, seed) with resolve rate + summed cost

Cost is the HONEST amortized basis (cache-aware effective execution + mechanism overhead),
computed via the vendored pricing table and the ledger, so a method that mainly prunes
cheap cached re-reads cannot look better than its real spend:

    cost_effective_tokens = pricing.effective_tokens(row) + ledger.overhead(row)

Usage:
    python scripts/aggregate.py <results_root> [--arms baseline trimech ...] [--out DIR]

`--arms` defaults to the immediate sub-directories of the results root that contain any
`row.json`. It narrows the REWRITE, not just the reading, so naming a subset of the tree
while writing to the canonical `<root>/index` is REFUSED -- it would leave the index the
comparisons read describing fewer arms than the tree holds. Pass `--out` to put a subset
index somewhere of its own. The results tree itself is git-ignored (regenerated per run);
this script and its output are placeholders you point at your own runs.
"""
import argparse
import collections
import csv
import glob
import json
import os
import re
import sys

_EXPERIMENTS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# scripts/ too: the warm mode's avoided-work counters are their own module beside this one
# (tickets #106/#110), imported by `_avoided_work` when -- and only when -- a warm row is
# aggregated. A cold tree never imports it, so the historical report path is untouched.
sys.path[:0] = [_EXPERIMENTS, os.path.dirname(_EXPERIMENTS),
                os.path.dirname(os.path.abspath(__file__))]
from tokeneconomizer import ledger                     # noqa: E402
from te_bench import former                            # noqa: E402
from tokeneconomizer import pricing             # noqa: E402

FIELDS = [
    "arm", "repo", "seed", "instance", "repo_full", "mode", "agent",
    "resolved",
    # Web-Bench grades a task with up to `retry` attempts, so it carries two resolve
    # metrics: pass@1 (first attempt -- Web-Bench's own headline) and pass@N (any attempt).
    # Empty on SWE-bench, which is single-attempt.
    "resolved_p1", "resolved_p2", "webbench_attempts",
    "is_error", "aborted", "num_turns",
    # A row whose token fields could not be read in full (the agent was killed before its
    # terminal usage event, or its debug log was unparseable). Such a row is a LOWER BOUND
    # on cost, so it must be visible in the CSV the comparisons read -- an unflagged zero
    # is indistinguishable from a genuinely free task.
    "usage_incomplete", "usage_incomplete_reason", "output_tokens_missing",
    # A row whose eval script never RAN (the grading `docker exec` failed -- usually the
    # container went away under us). `resolved` is False on such a row, which is
    # indistinguishable from a graded miss, so the distinction has to be its own column:
    # a not-graded row must be dropped from a resolve rate, not counted as a failure.
    "not_graded", "not_graded_reason",
    # A Web-Bench stream stops at the first task that fails every attempt, so the driver's
    # remaining tasks are never attempted: `resolved: false` with zero tokens. `unreached`
    # names that absence (it leaves the resolve denominators and the per-task means),
    # `stream_broken` is the runner's own flag on the row that ended the stream.
    "unreached", "stream_broken",
    "tokens_total", "input_tokens", "output_tokens",
    "cache_read_input_tokens", "cache_creation_input_tokens",
    # `cost_usd` is the VENDOR's own dollar figure for the task, read from the
    # `cost_usd_vendor` the runners write. A row that ran but carries no figure is a
    # silent under-count when the column is summed -- its tokens land in the denominator
    # while its dollars do not -- so the absence gets its own column rather than reading
    # as a free task.
    "cost_usd", "vendor_cost_missing", "vendor_cost_missing_reason",
    "api_estimated_cost_usd", "api_estimated_overhead_usd", "api_estimated_total_usd",
    "api_estimate_basis", "api_price_source", "api_price_verified_on",
    "effective_tokens", "overhead_tokens", "cost_effective_tokens",
    "wall_clock_s", "patch_bytes", "model", "effort",
    "run_dir", "source_path",
    # The warm-stock mode's explicit protocol identity (ticket #106); empty on every
    # historical cold row.
    "protocol",
    # A DEVELOPMENT row (#157) is not campaign-qualified, and the column says so. The
    # structural half of the exclusion is `discover_arms`; this column is what lets a
    # development index -- the one written with --include-development -- be read without
    # taking a directory name apart.
    "qualification",
]

# The mark a development run (#157) carries, in its arm directory and in its rows. One
# spelling, shared with `run_experiment.py`.
DEVELOPMENT = "development"

# USD per effective (fresh-input-equivalent) token, for a $5/1M-output-tier model. Adjust
# for your billed model; it only scales the reported dollar figure, not the comparison.
USD_PER_EFFECTIVE_TOKEN = 5.0 / 1_000_000


def is_development_arm(name):
    """Whether an arm directory was produced by a development run (#157).

    `run_experiment.py --development` files its cells under `<arm>--development`, so the mark
    is structural: a development cell can never be mistaken for the campaign cell it exercises
    a combination of. The test is the last `--` segment, because a tagged run stacks its
    markers (`<arm>--warm-stock-v1--development`).
    """
    return str(name).split("--")[-1] == DEVELOPMENT


def discover_arms(root, include_development=False):
    """The arms of a results tree.

    A name starting with `_` is infrastructure, never an arm: `_restarts` holds the old
    trials of a relaunched series (`run_experiment.py --restart`), kept on disk for
    diagnosis and deliberately OUTSIDE every compared trajectory. Its rows are real
    `row.json` files one level down, so without this it would be indexed as a sixth arm.

    A development arm (#157) is not an arm of the OFFICIAL tree either, for the same reason:
    its rows are real, they exercise a real runner, and they are not campaign-qualified, so
    the index the comparisons read must not hold them. `--include-development` writes them,
    marked by their `qualification` column, into an index of their own.
    """
    arms, development = [], []
    for name in sorted(os.listdir(root)):
        if name.startswith("_"):
            continue
        d = os.path.join(root, name)
        if os.path.isdir(d) and glob.glob(os.path.join(d, "**", "row.json"),
                                          recursive=True):
            (development if is_development_arm(name) else arms).append(name)
    if development and not include_development:
        print(f"!! [development] {len(development)} development arm(s) under {root} are NOT "
              f"in this index: {' '.join(development)}. They are not campaign-qualified; pass "
              f"--include-development to write them, marked qualification={DEVELOPMENT}, into "
              f"an index of their own (--out keeps it apart).")
        return arms
    return arms + development


def cell_of(path, root, arm):
    """(repo, seed) from a row.json path under <root>/<arm>/<repo>_s<seed>/..."""
    rel = os.path.relpath(path, os.path.join(root, arm))
    return split_cell(rel.split(os.sep)[0])


def split_cell(name):
    """(project, repetition) from a cell directory name `<project>_s<seed>`."""
    if "_s" in name:
        return tuple(name.rsplit("_s", 1))
    return name, ""


def normalize_repo(rs, inst):
    rs = rs or (inst.rsplit("-", 1)[0] if inst else "")
    rs = rs.replace("scikit-learn", "sklearn").replace("pydata__xarray", "xarray")
    return rs.split("__")[0] if "__" in rs else rs


_STAMP_RE = re.compile(r"^(\d{8}T\d{6}Z)__")
_RUN_SLOT_RE = re.compile(r"^\d{8}T\d{6}Z__(\d{3,})__")


def _stream_slot(rj):
    """The stream index a run dir carries (`<UTC>__<index>__...`), or -1 when unreadable.

    A Web-Bench series is ONE sequential stream, so the tasks of a single invocation keep
    their index order. Two invocations stitched together by a re-run do not -- which is
    what `cell_state` reports as a mixed trajectory.
    """
    m = _RUN_SLOT_RE.match(os.path.basename(os.path.dirname(rj)))
    return int(m.group(1)) if m else -1


def _run_order(rj):
    """Sort key putting the NEWEST run of a task last.

    Run dirs are named `<UTC>__<index>__...`, so the stamp orders them directly; a dir from
    an older layout with no stamp falls back to its mtime. Both are compared as strings
    against a fixed-width stamp, so an unstamped dir never outranks a stamped one by
    accident -- it is ordered by its own mtime instead."""
    name = os.path.basename(os.path.dirname(rj))
    m = _STAMP_RE.match(name)
    if m:
        return (1, m.group(1), name)
    try:
        return (0, str(int(os.path.getmtime(rj))), name)
    except OSError:
        return (0, "", name)


def usage_incomplete(d):
    """(is_incomplete, reason) for one row: are its token fields a LOWER BOUND?

    Two sources, because the flag has to cover rows from a harness that does not set it:

      * The harness says so itself. `te_harness` sets `usage_incomplete` when the agent was
        killed before its terminal usage event and the row had to be rebuilt from the
        transcript (input/cache exact, `output_tokens` unrecoverable), or when Copilot's
        debug log could not be parsed.
      * A row with no flag is recognised by its signature (`legacy_zero_usage`): a flat
        zero for every token field, yet the task demonstrably ran (it resolved, or it left
        a patch). The alternative reading, a task that really cost nothing and still
        produced a diff, is not a thing that happens. Only guarded arms kill a rollout
        mid-stream, so leaving such rows unmarked would bias every economized arm's mean
        DOWNWARD.

    `pricing.effective_tokens` is deliberately left alone: this reports the lower bound, it
    does not paper over it. A recovered figure is a floor and gets labelled as one.
    """
    if d.get("usage_incomplete"):
        return True, d.get("usage_incomplete_reason") or "harness_flagged"
    ran = bool(d.get("resolved")) or (d.get("patch_bytes") or 0) > 0
    if ran and not (d.get("tokens_total") or 0) and not (d.get("input_tokens") or 0):
        return True, "legacy_zero_usage"
    return False, ""


def unreached(d):
    """True for a task the evaluator never ran, so it has no verdict and no cost.

    A Web-Bench stream is sequentially dependent and graded cumulatively: once a task
    fails every attempt the project stops, and the driver's remaining tasks come back
    `resolved: false` with zero tokens. That `false` is not a miss (nothing was
    attempted) and the zero is not a cheap task (nothing was spent because nothing ran),
    so such a row must leave the resolve denominator AND the per-task mean.

    The flag is the runner's (`unreached` / `stream_broken`, te_harness/webbench.py).
    A row written before those existed is recognised by having a per-attempt column with
    no verdict and no attempt: `resolved_p1: None` plus zero attempts is exactly what an
    unreached row carries, while a graded miss carries `False` and at least one attempt.
    """
    if d.get("unreached") or d.get("stream_broken"):
        return True
    return "resolved_p1" in d and d["resolved_p1"] is None and not d.get("webbench_attempts")


def not_graded(d):
    """(never_graded, reason) for one row: did the official eval script actually run?

    `_grade` flags `eval_exec_failed` when the grading `docker exec` came back nonzero
    with nothing on stdout -- the eval did not run, so the patch was never scored. The
    row still carries `resolved: False`, because there is no third value for it, and that
    is precisely the trap: an ungraded row read as a graded miss depresses a resolve rate
    with a task nobody evaluated. Counted separately and excluded from the denominator.
    """
    rep = d.get("eval_report") or {}
    if isinstance(rep, dict) and rep.get("eval_exec_failed"):
        return True, (rep.get("eval_exec_error")
                      or f"eval exec rc={rep.get('eval_exec_rc')}")
    if isinstance(rep, dict) and rep.get("grading_error"):
        return True, f"grading_error: {rep['grading_error']}"
    return False, ""


def vendor_usd(d):
    """The vendor's own dollar figure for one task, or "" when the row carries none.

    The runners write it as `cost_usd_vendor` (Claude Code's `total_cost_usd`, copied
    from its final `result` event); only the older curated exports carry it under the
    plain name `cost_usd`. Reading just `cost_usd` would leave the column EMPTY for every
    tree this repo generates. The COLUMN is still named `cost_usd` so its consumers keep
    working; only the source key differs.
    """
    for k in ("cost_usd_vendor", "cost_usd"):
        v = d.get(k)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            return v
    return ""


# Agents that never report a per-task dollar figure at all: Copilot meters premium
# requests and Codex bills a subscription, so a null `cost_usd_vendor` on those lanes is
# the normal case, not a defect. Matched on the agent prefix,
# so a suffixed label is covered without a new entry.
AGENTS_WITHOUT_VENDOR_USD = ("copilot", "codex", "vibe")


def vendor_cost_missing(d):
    """(missing, reason) for one row: did a task that RAN lose its vendor dollar figure?

    When the agent's final `result` event arrives without `total_cost_usd` the row stores
    None, and nothing but this flag marks it. The row is not otherwise damaged, which
    is what makes it dangerous: token accounting is complete (so `usage_incomplete` stays
    False and the effective-token basis is exact) and the task grades normally, so the
    row looks healthy from every other column. Summing `cost_usd` across the cell then
    UNDER-counts -- the row's tokens are in the denominator while its dollars are not.

    It concentrates in the longest trajectories, i.e. the most expensive tasks, so a few
    such rows can move an arm's billed total enough to change its rank in a comparison.

    The effective-token basis is immune, which is the argument for reporting on it; this
    flag is what keeps the vendor column honest when someone sums it anyway.
    """
    agent = str(d.get("agent") or "")
    if agent.startswith(AGENTS_WITHOUT_VENDOR_USD):
        return False, ""
    if vendor_usd(d) != "":
        return False, ""
    # "Ran" on the same evidence usage_incomplete() uses: a verdict, a patch, or tokens.
    ran = (d.get("resolved") is True or (d.get("patch_bytes") or 0) > 0
           or (d.get("tokens_total") or 0) > 0 or (d.get("input_tokens") or 0) > 0)
    if not ran:
        return False, ""
    return True, f"{agent or 'agent'} reported no total_cost_usd"


def collect(root, arms):
    """The compared trajectory: one row per task, the NEWEST run of it."""
    return _public(_compared(_rows_on_disk(root, arms)))


def _public(rows):
    """Rows as the CSVs see them: the ordering keys are for de-duplication only."""
    for r in rows:
        r.pop("_order", None)
        r.pop("_slot", None)
    return rows


def _rows_on_disk(root, arms):
    """Every task-run the tree holds, superseded runs included (unsorted, undeduped)."""
    rows = []
    for arm in arms:
        for rj in glob.glob(os.path.join(root, arm, "**", "row.json"), recursive=True):
            try:
                d = json.load(open(rj))
            except Exception as e:
                print("SKIP (unreadable):", rj, e)
                continue
            repo_cell, seed = cell_of(rj, root, arm)
            rows.append(_row_from(rj, d, arm, repo_cell, seed,
                                  os.path.relpath(rj, root)))
    return rows


def _row_from(rj, d, arm, repo_cell, seed, source_path):
    """One collected row from a loaded row.json (the shape every consumer below reads)."""
    inst = d.get("instance") or d.get("instance_id", "")
    repo = normalize_repo(repo_cell, inst)
    rd = d.get("run_dir", "")
    mode = ("manual4" if "manual4" in rd
            else "standalone" if "standalone" in rd else "")
    eff = pricing.effective_tokens(d)
    oh = ledger.overhead(d)
    incomplete, reason = usage_incomplete(d)
    ungraded, ungraded_reason = not_graded(d)
    vmissing, vreason = vendor_cost_missing(d)
    api = d.get("api_cost_estimate") or {}
    # Vibe tasks and their optimizer use the same pinned model and exact cache-aware
    # curve. Its input rate converts overhead equivalents to dollars without inventing
    # a vendor-reported charge.
    api_usd = api.get("usd", "")
    input_rate = (api.get("rates_per_million") or {}).get("input")
    api_overhead = (oh * input_rate / 1e6 if api_usd != "" and input_rate is not None
                    else "")
    return {
        "arm": arm, "repo": repo, "seed": d.get("seed", seed),
        "instance": inst, "repo_full": d.get("repo", ""), "mode": mode,
        # The lane, as the runner recorded it. `summarize` reads it to suppress the
        # generic per-token multiplier on the Vibe lane, whose dollars are a sourced API
        # estimate (`api_estimated_*`) rather than a vendor figure; without it every Vibe
        # cell reports both bases and the generic one is the misleading number.
        "agent": d.get("agent", ""),
        "resolved": d.get("resolved", ""),
        # Web-Bench grades a task with up to `retry` attempts, so it has two
        # resolve metrics: pass@1 (first attempt -- Web-Bench's own headline) and
        # pass@N (any attempt). SWE-bench is single-attempt and leaves these empty,
        # where they fall back to `resolved` in the cell rollup below.
        "resolved_p1": d.get("resolved_p1", ""),
        "resolved_p2": d.get("resolved_p2", ""),
        "webbench_attempts": d.get("webbench_attempts", ""),
        "unreached": unreached(d),
        "stream_broken": d.get("stream_broken", False),
        "is_error": d.get("is_error", ""),
        "aborted": d.get("aborted", ""), "num_turns": d.get("num_turns", ""),
        "tokens_total": d.get("tokens_total", ""),
        "input_tokens": d.get("input_tokens", ""),
        "output_tokens": d.get("output_tokens", ""),
        "cache_read_input_tokens": d.get("cache_read_input_tokens", ""),
        "cache_creation_input_tokens": d.get("cache_creation_input_tokens", ""),
        "cost_usd": vendor_usd(d),
        "api_estimated_cost_usd": api_usd,
        "api_estimated_overhead_usd": api_overhead,
        "api_estimated_total_usd": api_usd + api_overhead if api_overhead != "" else "",
        "api_estimate_basis": api.get("basis", ""),
        "api_price_source": api.get("source", ""),
        "api_price_verified_on": api.get("verified_on", ""),
        "vendor_cost_missing": vmissing,
        "vendor_cost_missing_reason": vreason,
        "effective_tokens": round(eff, 1),
        "overhead_tokens": round(oh, 1),
        "cost_effective_tokens": round(eff + oh, 1),
        # The runners write the task's duration as `wall_s`; `wall_clock_s` is the column
        # name and wins where a row carries it. An exact 0.0 is a measured duration and
        # stays one -- it is the absence of a row that is missing, not a zero.
        "wall_clock_s": (d["wall_clock_s"] if d.get("wall_clock_s") is not None
                         else d.get("wall_s", "")),
        "patch_bytes": d.get("patch_bytes", ""),
        "model": d.get("model", ""), "effort": d.get("effort", ""),
        "usage_incomplete": incomplete,
        "usage_incomplete_reason": reason,
        "not_graded": ungraded,
        "not_graded_reason": ungraded_reason,
        "output_tokens_missing": d.get("output_tokens_missing", ""),
        "run_dir": rd, "source_path": source_path,
        "protocol": d.get("protocol", ""),
        "qualification": d.get("qualification", ""),
        "_order": _run_order(rj),
        "_slot": _stream_slot(rj),
    }


def _compared(rows, announce=True):
    """One row per (arm, cell, instance): keep the NEWEST run, leave the earlier on disk."""
    rows = list(rows)
    # One row per (arm, cell, instance): keep the NEWEST run and leave the earlier
    # attempts on disk. Re-running a cell adds timestamped run dirs beside the old ones, so
    # without this a re-run would double the cell's task count and average a task's cost
    # with a superseded attempt of itself. A tree that was never re-run is unaffected.
    newest = {}
    superseded = 0
    for r in rows:
        key = (r["arm"], str(r["repo"]), str(r["seed"]), r["instance"])
        prev = newest.get(key)
        if prev is None:
            newest[key] = r
        else:
            superseded += 1
            if r["_order"] > prev["_order"]:
                newest[key] = r
    if superseded and announce:
        print(f"superseded runs skipped: {superseded} "
              f"(older attempts of a re-run task; still on disk)")
    rows = list(newest.values())
    # The ordering keys stay on the rows here: `cell_state` needs them to tell a single
    # forward-running stream from two invocations stitched together. `_public` is what
    # drops them, i.e. the boundary between de-duplication and the CSVs.
    rows.sort(key=lambda r: (r["arm"], str(r["repo"]), str(r["seed"]), r["instance"]))
    return rows


def total_known(rows):
    """Per cell, what EVERY task-run on disk spent -- relaunches and interrupted trials too.

    `summarize` describes the compared trajectory (one row per task: the newest run). That
    is the right basis for a resolve rate and for a valid-series cost, and the wrong one
    for "what did this arm cost us": a cell that was interrupted and relaunched carries
    real spend in the superseded run dirs, and an interrupted trial's tokens are a LOWER
    BOUND on what it cost. Reporting only the trajectory would make a relaunch free, so
    the total known spend is reported apart from it, with a count of the trials whose usage
    is incomplete. `_rows_on_disk` is the input, i.e. BEFORE the newest-run de-duplication.

    Both cost bases are carried, because both are published: the cache-aware effective tokens
    and, where the lane has one, the row's own API estimate in dollars. A Vibe row's dollars
    are the only cost figure that lane has, so a superseded or killed trial's dollars have to
    land here rather than in the valid series that is compared.
    """
    out = {}
    for r in rows:
        key = (r["arm"], str(r["repo"]), str(r["seed"]))
        t = out.setdefault(key, {"n": 0, "eff": 0.0, "incomplete": 0,
                                 "n_api": 0, "api": 0.0, "api_overhead": 0.0})
        t["n"] += 1
        try:
            t["eff"] += float(r["cost_effective_tokens"])
        except (TypeError, ValueError):
            pass
        if r.get("api_estimated_cost_usd", "") != "":
            t["n_api"] += 1
            t["api"] += r["api_estimated_cost_usd"]
            t["api_overhead"] += r["api_estimated_overhead_usd"]
        if r.get("usage_incomplete") is True:
            t["incomplete"] += 1
    return out


def _stream_instances(cell):
    """The task ids the cell's `_streams/*.jsonl` files name, in file order.

    The driver rewrites that file on every invocation (`open(stream_path, "w")`), so it
    describes the LAST invocation only. A compared trajectory longer than it is stitching
    invocations together, and a task named twice in it cannot come from a sequential stream.
    """
    ids = []
    for path in sorted(glob.glob(os.path.join(cell, "_streams", "*.jsonl"))):
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    ids.append(json.loads(line).get("instance", ""))
                except ValueError:
                    ids.append("")
    return ids


def stream_snapshots(cell):
    """The CUMULATIVE figures a cell's stream lines carry, as a FINAL value.

    A mechanism that reports its spend as a running total (Code Memory's
    `code_memory.proposer_tokens` counts the whole series so far) writes the same running
    number on every stream line: 10, 25, 40 for tasks 0, 1, 2. Summing the column charges
    task 0's spend once per later task, so these fields are only ever read as the series'
    last value. The per-task figure is `optimizer_tokens` on each row, which is what
    `total_known()` and the cost basis read.

    Returns the largest final value across the cell's stream files (one per mode): the
    counter never decreases within a series, so the largest is the series total.
    """
    final = None
    files = 0
    for path in sorted(glob.glob(os.path.join(cell, "_streams", "*.jsonl"))):
        files += 1
        last = None
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    v = former.block(json.loads(line)).get("proposer_tokens")
                except ValueError:
                    continue
                if isinstance(v, (int, float)) and not isinstance(v, bool):
                    last = v
        if last is not None and (final is None or last > final):
            final = last
    return {"files": files, "proposer_tokens": final, "cumulative": True}


def cell_state(cell):
    """What a cell's compared trajectory actually IS, and what is wrong with it.

    `rows` counts the run dirs on disk, `compared` the tasks of the trajectory the index
    describes (newest run per task) and `superseded` the difference. Two problems make a
    trajectory unfit to read as one complete series, and both look healthy in a row count:

      * MIXED RUNS -- rows of two invocations stitched together. A Web-Bench task is graded
        cumulatively on what the earlier tasks built, so a relaunch in the same cell root
        leaves the new rows of tasks 0..k beside the old rows for k+1..n: a trajectory no
        single stream produced. Detected by the stream order not running forward in time,
        and by the stream file being shorter than the trajectory.
      * DUPLICATED LINES -- a task named more than once in the stream file (a concatenated
        or replayed stream), which no sequential stream produces.

    `main_sweep.sh` reads this line to decide whether a cell is finished and whether it must
    be relaunched into a fresh root (`RESTART=1`), instead of trusting a count of row.json
    files that a superseded run inflates.
    """
    cell = os.path.abspath(cell)
    arm = os.path.basename(os.path.dirname(cell))
    repo_cell, seed = split_cell(os.path.basename(cell))
    trials = []
    for rj in sorted(glob.glob(os.path.join(cell, "**", "row.json"), recursive=True)):
        try:
            d = json.load(open(rj))
        except Exception:
            continue
        trials.append(_row_from(rj, d, arm, repo_cell, seed, os.path.relpath(rj, cell)))
    compared = _compared(trials, announce=False)

    named = _stream_instances(cell)
    problems = []
    if len(named) != len(set(named)):
        repeated = sorted({i for i in named if named.count(i) > 1})
        problems.append(
            f"duplicated stream lines: {len(named) - len(set(named))} line(s) repeat a "
            f"task ({' '.join(repeated[:5])}); a sequential stream names each task once")
    ordered = sorted(compared, key=lambda r: (r["_slot"], r["_order"]))
    stamps = [r["_order"][1] for r in ordered]
    if stamps != sorted(stamps):
        problems.append(
            "mixed runs: the compared trajectory does not run forward in time, so its "
            "rows come from more than one invocation (a relaunch in the same cell root)")
    if named and len(named) < len(compared):
        problems.append(
            f"mixed runs: the stream file describes {len(named)} task(s) but the "
            f"trajectory holds {len(compared)}; the extra rows are from an earlier "
            f"invocation")

    return {"rows": len(trials), "compared": len(compared),
            "superseded": len(trials) - len(compared), "stream_lines": len(named),
            "unreached": sum(1 for r in compared if r.get("unreached") is True),
            "proposer_tokens_final": stream_snapshots(cell)["proposer_tokens"],
            "problems": problems}


def summarize(rows):
    agg = collections.OrderedDict()
    for r in rows:
        key = (r["arm"], r["repo"], str(r["seed"]))
        a = agg.setdefault(key, {"n": 0, "graded": 0, "resolved": 0, "errors": 0,
                                 "eff": 0.0, "turns": 0, "incomplete": 0,
                                 "ungraded": 0, "p1": 0, "p2": 0, "graded_pn": 0,
                                 "vendor_missing": 0, "vibe": False,
                                 "api_count": 0, "api_cost": 0.0, "api_overhead": 0.0,
                                 "api_valid_count": 0, "api_valid_cost": 0.0,
                                 "api_valid_overhead": 0.0,
                                 "n_reached": 0, "n_unreached": 0, "n_valid": 0,
                                 "eff_valid": 0.0})
        a["n"] += 1
        a["vibe"] = a["vibe"] or r.get("agent") == "vibe"
        api_usd = r.get("api_estimated_cost_usd", "")
        if api_usd != "":
            a["api_count"] += 1
            a["api_cost"] += api_usd
            a["api_overhead"] += r["api_estimated_overhead_usd"]
        if r.get("usage_incomplete") is True:
            a["incomplete"] += 1
        if r.get("vendor_cost_missing") is True:
            a["vendor_missing"] += 1
        if r.get("unreached") is True:
            a["n_unreached"] += 1
        else:
            a["n_reached"] += 1
        if r.get("not_graded") is True:
            # The eval never ran. Not a miss -- an absence. Leaving it in `graded` would
            # let a lost container look like the model failing the task.
            a["ungraded"] += 1
        elif r["resolved"] != "" and r.get("unreached") is not True:
            a["graded"] += 1
            if r["resolved"] is True:
                a["resolved"] += 1
            # pass@1 / pass@N. A row with no per-attempt verdicts (SWE-bench, or a
            # Web-Bench row written before this field existed) falls back to `resolved`,
            # which for a single-attempt domain is the same number. An UNREACHED row has
            # resolved_p1 = None: never attempted, so it counts in neither numerator nor
            # denominator -- scoring it as a miss would blame the agent for a task the
            # evaluator never ran.
            p1, p2 = r.get("resolved_p1", ""), r.get("resolved_p2", "")
            att = r.get("webbench_attempts", "")
            if p1 == "" and p2 == "":
                if att != "":
                    # A Web-Bench row written before resolved_p1/p2 existed. The metrics
                    # are still RECOVERABLE: the runner breaks out of the attempt loop on
                    # the first pass, so a resolved row that took 2 attempts necessarily
                    # failed attempt 1. Deriving them beats falling back to `resolved`,
                    # which would silently report pass@N under the pass@1 column.
                    att = int(att or 0)
                    if att == 0:
                        p1 = p2 = None          # unreached: never attempted
                    else:
                        p2 = r["resolved"] is True
                        p1 = p2 and att == 1
                else:
                    # Single-attempt domain (SWE-bench): one attempt, so the two coincide.
                    p1 = p2 = r["resolved"]
            if p1 is not None and p1 != "":
                a["graded_pn"] += 1
                if p1 is True:
                    a["p1"] += 1
                if p2 is True:
                    a["p2"] += 1
        if r["is_error"] is True:
            a["errors"] += 1
        try:
            a["eff"] += float(r["cost_effective_tokens"])
        except (TypeError, ValueError):
            pass
        if (r.get("unreached") is not True and r.get("not_graded") is not True
                and r.get("usage_incomplete") is not True):
            # A valid measurement: the evaluator reached it, graded it, and its usage is
            # complete. This is the cost the series can be compared on; the rest is a
            # lower bound or an absence, and stays in the total-known column instead.
            a["n_valid"] += 1
            try:
                a["eff_valid"] += float(r["cost_effective_tokens"])
            except (TypeError, ValueError):
                pass
            # The same split on the API-DOLLAR basis. On the Vibe lane the sourced estimate IS
            # the cost basis (there is no vendor figure), so a cell whose trajectory holds an
            # unreached, ungraded or killed trial would otherwise report that trial's dollars
            # as if a complete measurement had produced them -- the one thing the effective-
            # token columns already refuse to do.
            if api_usd != "":
                a["api_valid_count"] += 1
                a["api_valid_cost"] += api_usd
                a["api_valid_overhead"] += r["api_estimated_overhead_usd"]
        try:
            a["turns"] += int(r["num_turns"])
        except (TypeError, ValueError):
            pass
    return agg


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("root", nargs="?",
                    help="results tree root (<arm>/<repo>_s<seed>/**/row.json)")
    ap.add_argument("--arms", nargs="*", default=None, help="arm dirs (default: auto)")
    ap.add_argument("--out", default=None, help="output dir (default: <root>/index)")
    ap.add_argument("--cell-state", default=None, metavar="DIR",
                    help="print one machine-readable line describing that cell's compared "
                         "trajectory (rows, compared, superseded, stream_lines, problems) "
                         "and exit; main_sweep.sh reads it")
    ap.add_argument("--include-development", action="store_true",
                    help="also index the development arms (#157, <arm>--development) and the "
                         "rows marked qualification=development. They are NOT campaign-"
                         "qualified, so the canonical index excludes them by default; write "
                         "them with --out to keep the development index apart")
    ap.add_argument("--stock", default=None,
                    help="the frozen stock (a learning cell root or its JSON) the warm rows "
                         "were run against; without it a delivered block's card id and the "
                         "sources it covers are N/A. Defaults to the stock a "
                         "<root>/pair_manifest.json names")
    ap.add_argument("--avoided-report", default=None, metavar="PATH",
                    help="write the warm-stock-v1 paired report's avoided-work section, as "
                         "Markdown, to PATH (outside the results tree: this repository keeps "
                         "no run outputs)")
    args = ap.parse_args()

    if args.cell_state:
        state = cell_state(args.cell_state)
        print(f"rows={state['rows']} compared={state['compared']} "
              f"superseded={state['superseded']} stream_lines={state['stream_lines']} "
              f"unreached={state['unreached']} problems={len(state['problems'])} "
              f"proposer_tokens_final={state['proposer_tokens_final']}")
        for problem in state["problems"]:
            print(f"problem={problem}")
        return
    if not args.root:
        ap.error("a results root is required (or --cell-state DIR)")

    root = os.path.abspath(args.root)
    present = discover_arms(root, include_development=args.include_development)
    if not present:
        ap.error(f"no arm dirs with row.json under {root}")
    arms = args.arms or present
    out = args.out or os.path.join(root, "index")

    # `--arms` limits the REWRITE, not just the reading. The two CSVs are written whole
    # every time, so narrowing the arm list while writing to the canonical <root>/index
    # replaces an index describing the tree with one describing a subset -- at the path
    # compare_arms.py reads, under a name that says nothing about being partial. A lane
    # that runs one arm per invocation (the Codex lane) is the easy way to do it. So a
    # subset write to the canonical path is refused rather than warned about -- pass --out
    # to put the subset somewhere of its own, or drop --arms and aggregate the tree.
    if args.arms and args.out is None:
        dropped = [a for a in present if a not in arms]
        if dropped:
            ap.error(
                "--arms would rewrite the canonical index with a SUBSET of the tree.\n"
                f"  index:   {os.path.join(root, 'index')}\n"
                f"  keeping: {' '.join(arms)}\n"
                f"  DROPPED: {' '.join(dropped)}\n"
                "  The index is what compare_arms.py reads, so this would\n"
                "  silently discard those arms' rows. Either\n"
                f"    aggregate the whole tree:  {os.path.basename(sys.argv[0])} {args.root}\n"
                "    or write the subset apart: --out <dir>")

    # `--include-development` widens what the index is WRITTEN from, and the canonical
    # <root>/index is the index compare_arms.py reads. Those arms are marked precisely because
    # their rows are not campaign-qualified (#157): an aggregate of record that held them
    # would publish a combination nobody qualified, under a name that says nothing about it.
    # Same rule as the subset above, same reason -- a development index needs its own --out.
    if args.include_development and args.out is None:
        development = [a for a in present if is_development_arm(a)]
        if development:
            ap.error(
                "--include-development would write the DEVELOPMENT arms into the canonical "
                "index.\n"
                f"  index:   {os.path.join(root, 'index')}\n"
                f"  NOT campaign-qualified: {' '.join(development)}\n"
                "  Their rows are marked qualification=development so that the official\n"
                "  aggregate cannot hold them, and the index is what compare_arms.py reads.\n"
                "  Write the development index apart:\n"
                "    --include-development --out <dir>")

    unknown = [a for a in arms if a not in present]
    if unknown:
        print(f"!! --arms named {len(unknown)} dir(s) with no row.json under {root}: "
              f"{' '.join(unknown)}")

    os.makedirs(out, exist_ok=True)

    trials = _rows_on_disk(root, arms)
    known = total_known(trials)
    rows = _public(_compared(trials))
    with open(os.path.join(out, "all_rows.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(rows)

    agg = summarize(rows)
    with open(os.path.join(out, "summary_by_cell.csv"), "w", newline="") as f:
        w = csv.writer(f)
        # n_usage_incomplete: how many of this cell's rows are a cost LOWER BOUND. A cell
        # with any is not comparable to one without on cost until they are accounted for,
        # so the count travels with the mean instead of being a separate audit step.
        w.writerow(["arm", "repo", "seed", "n_tasks", "n_graded", "n_resolved",
                    "resolve_rate",
                    "n_attempted", "n_resolved_p1", "resolve_rate_p1",
                    "n_resolved_p2", "resolve_rate_p2",
                    "n_errors", "n_usage_incomplete", "n_not_graded",
                    "n_vendor_cost_missing",
                    "sum_effective_tokens",
                    "sum_cost_usd", "sum_turns", "mean_effective_tokens",
                    "mean_cost_usd",
                    # Reached tasks vs tasks the evaluator never ran. An unreached task
                    # has no verdict and spent nothing because it never ran, so it leaves
                    # n_graded AND the per-task means; it stays visible here.
                    "n_reached", "n_unreached",
                    # The VALID SERIES: rows that were reached, graded and whose usage is
                    # complete. This is the cost two cells can be compared on.
                    "n_valid", "sum_effective_tokens_valid",
                    # TOTAL KNOWN SPEND: every row.json on disk for the cell, relaunches
                    # and interrupted trials included, with the count of trials whose
                    # usage is a LOWER BOUND (never read as a complete figure).
                    "n_trials_total_known", "sum_effective_tokens_total_known",
                    "n_total_known_incomplete",
                    # API reference estimates, never vendor invoices: the Vibe lane's
                    # dollars come from a sourced tariff, so they get their own columns
                    # rather than borrowing the generic per-token multiplier above.
                    "n_api_estimated",
                    "sum_api_estimated_cost_usd", "sum_api_estimated_overhead_usd",
                    "sum_api_estimated_total_usd",
                    # The SAME three dollars on the two bases above, because on the Vibe lane
                    # the estimate IS the cost basis. `_valid` is the comparable figure;
                    # `_total_known` is what the cell really cost, a killed trial's dollars
                    # included. Without this a relaunched Vibe cell had one dollar figure
                    # that described neither.
                    "n_api_estimated_valid", "sum_api_estimated_cost_usd_valid",
                    "sum_api_estimated_overhead_usd_valid",
                    "sum_api_estimated_total_usd_valid",
                    "n_api_estimated_total_known",
                    "sum_api_estimated_cost_usd_total_known",
                    "sum_api_estimated_overhead_usd_total_known",
                    "sum_api_estimated_total_usd_total_known"])
        for (arm, repo, seed), a in agg.items():
            n, g = a["n"], a["graded"]
            reached = a["n_reached"]
            cost = a["eff"] * USD_PER_EFFECTIVE_TOKEN
            gp = a["graded_pn"]
            t = known.get((arm, repo, seed), {"n": 0, "eff": 0.0, "incomplete": 0})
            w.writerow([arm, repo, seed, n, g, a["resolved"],
                        round(a["resolved"] / g, 4) if g else "",
                        gp, a["p1"], round(a["p1"] / gp, 4) if gp else "",
                        a["p2"], round(a["p2"] / gp, 4) if gp else "",
                        a["errors"], a["incomplete"], a["ungraded"],
                        a["vendor_missing"],
                        round(a["eff"], 1), round(cost, 4) if not a["vibe"] else "",
                        a["turns"],
                        # Per-task means divide by the tasks that actually ran.
                        round(a["eff"] / reached, 1) if reached else "",
                        round(cost / reached, 6) if reached and not a["vibe"] else "",
                        reached, a["n_unreached"],
                        a["n_valid"], round(a["eff_valid"], 1),
                        t["n"], round(t["eff"], 1), t["incomplete"],
                        a["api_count"], a["api_cost"] if a["api_count"] else "",
                        a["api_overhead"] if a["api_count"] else "",
                        a["api_cost"] + a["api_overhead"] if a["api_count"] else "",
                        a["api_valid_count"],
                        a["api_valid_cost"] if a["api_valid_count"] else "",
                        a["api_valid_overhead"] if a["api_valid_count"] else "",
                        (a["api_valid_cost"] + a["api_valid_overhead"]
                         if a["api_valid_count"] else ""),
                        t["n_api"], t["api"] if t["n_api"] else "",
                        t["api_overhead"] if t["n_api"] else "",
                        t["api"] + t["api_overhead"] if t["n_api"] else ""])

    print(f"arms: {arms}")
    bad = [r for r in rows if r.get("usage_incomplete") is True]
    if bad:
        by_arm = collections.Counter(r["arm"] for r in bad)
        print(f"!! usage_incomplete: {len(bad)} of {len(rows)} rows have token fields that "
              f"are a LOWER BOUND, not a measurement -- their cost is understated and "
              f"their cells' means with it")
        for arm, k in sorted(by_arm.items()):
            print(f"     {arm}: {k}")
        print("   see the usage_incomplete_reason column in all_rows.csv")
    vbad = [r for r in rows if r.get("vendor_cost_missing") is True]
    if vbad:
        by_arm = collections.Counter(r["arm"] for r in vbad)
        print(f"!! vendor_cost_missing: {len(vbad)} of {len(rows)} rows RAN but carry no "
              f"vendor dollar figure -- summing the cost_usd column under-counts those "
              f"cells, while their effective_tokens are complete. Compare on "
              f"cost_effective_tokens, or re-run those tasks")
        for arm, k in sorted(by_arm.items()):
            print(f"     {arm}: {k}")
        print("   see the vendor_cost_missing_reason column in all_rows.csv")
    never = [r for r in rows if r.get("not_graded") is True]
    if never:
        by_arm = collections.Counter(r["arm"] for r in never)
        print(f"!! not_graded: {len(never)} of {len(rows)} rows were NEVER GRADED -- their "
              f"eval script did not run, so `resolved` is an absence, not a miss. They are "
              f"excluded from n_graded/resolve_rate; re-run those cells")
        for arm, k in sorted(by_arm.items()):
            print(f"     {arm}: {k}")
        print("   see the not_graded_reason column in all_rows.csv")
    never_ran = [r for r in rows if r.get("unreached") is True]
    if never_ran:
        by_arm = collections.Counter(r["arm"] for r in never_ran)
        print(f"!! unreached: {len(never_ran)} of {len(rows)} tasks were never attempted "
              f"-- a Web-Bench stream stops at the first task that fails every attempt. "
              f"They are not evaluated (out of n_graded/resolve_rate and out of the "
              f"per-task means) and not zero-cost measurements: they are absences")
        for arm, k in sorted(by_arm.items()):
            print(f"     {arm}: {k}")
    spent_more = [(k, t) for k, t in known.items()
                  if t["n"] > agg[k]["n"] or t["incomplete"]]
    if spent_more:
        print(f"!! total_known: {len(spent_more)} cell(s) spent more than their compared "
              f"trajectory shows (relaunched or interrupted trials). Compare on "
              f"sum_effective_tokens_valid; report what was really spent as "
              f"sum_effective_tokens_total_known, and read n_total_known_incomplete as "
              f"the count of LOWER BOUNDs in it")
        for (arm, repo, seed), t in sorted(spent_more):
            print(f"     {arm}/{repo}/s{seed}: {t['n']} trials, {t['incomplete']} incomplete")
    # Cumulative mechanism counters. The rows carry the PER-TASK delta (optimizer_tokens)
    # and the cost basis sums those; the stream lines carry a running total for the series,
    # so they are only ever reported as a final figure. Printed once per cell that has one,
    # as a running total, so nobody adds the column up.
    cumulative = []
    for arm in arms:
        for cell_dir in sorted(glob.glob(os.path.join(root, arm, "*"))):
            if not os.path.isdir(cell_dir):
                continue
            snap = stream_snapshots(cell_dir)
            if snap["proposer_tokens"] is not None:
                cumulative.append((f"{arm}/{os.path.basename(cell_dir)}", snap))
    if cumulative:
        print(f"!! cumulative snapshots: {len(cumulative)} cell(s) report mechanism spend "
              f"as a RUNNING TOTAL on their stream lines (code_memory.proposer_tokens). "
              f"These are final values for the series, never deltas: the per-task figure "
              f"is optimizer_tokens on each row, which is what the cost basis sums")
        for name, snap in cumulative:
            print(f"     {name}: {snap['proposer_tokens']:g} tokens cumulative (final)")
    print(f"all_rows.csv: {len(rows)} task-runs -> {out}")
    print(f"summary_by_cell.csv: {len(agg)} cells -> {out}")
    # The warm mode's avoided-work counters (tickets #106/#110). Gated on the protocol the
    # warm rows carry, so a historical (cold) tree writes the two CSVs above and nothing
    # else: same files, same stdout, byte for byte.
    _avoided_work(root, out, rows, args)


def _avoided_work(root, out, rows, args):
    """Write and print the warm-stock-v1 avoided-work counters, or do nothing at all.

    A delivered card is only worth reporting against the stock it came from: the card's id
    and the sources it covers come from that stock, and without it both are N/A rather than
    guessed. The counters themselves need nothing but the rows and the transcripts beside
    them.
    """
    warm = [r for r in rows if (r.get("protocol") or "") == "warm-stock-v1"]
    if not warm:
        if args.avoided_report:
            raise SystemExit("--avoided-report needs a warm-stock-v1 tree: no row under "
                             f"{root} carries that protocol")
        return
    import warm_avoided                       # warm trees only; a cold run never loads it

    manifest = None
    manifest_path = os.path.join(root, "pair_manifest.json")
    if os.path.isfile(manifest_path):
        with open(manifest_path, encoding="utf-8") as fh:
            manifest = json.load(fh)
    stock = args.stock or ((manifest or {}).get("stock") or {}).get("source") or ""
    cards = warm_avoided.stock_cards(stock) if stock else []
    if not cards:
        print(f"!! avoided work: no stock ({stock or 'none named'}) -- a delivered block's "
              f"card id and the sources it covers are N/A; pass --stock or aggregate the "
              f"pair root that holds pair_manifest.json")

    # Two passes: the first finds the cards actually DELIVERED in each pair, so the second
    # can give a non-delivering arm its control over exactly those sources. A card nobody
    # delivered cannot be "read of the same sources".
    runs = [(row, warm_avoided.run_counters(row, cards)) for row in warm]
    delivered = {}
    for _row, run in runs:
        if run["delivery"] and run["card_ids"]:
            delivered.setdefault((run["seed"], run["task"]), set()).update(
                run["card_ids"].split(","))
    for index, (row, run) in enumerate(runs):
        if run["delivery"] is not False:
            continue
        pair_cards = [card for card in cards
                      if card.id in delivered.get((run["seed"], run["task"]), set())]
        if pair_cards and len(pair_cards) != len(cards):
            runs[index] = (row, warm_avoided.run_counters(row, pair_cards))
    runs = [run for _row, run in runs]
    with open(os.path.join(out, "warm_avoided_work.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(warm_avoided.CSV_FIELDS)
        w.writerows(warm_avoided.csv_row(run) for run in runs)

    print(f"!! warm-stock-v1: {len(warm)} task-run(s) carry avoided-work counters (#110) -- "
          f"calls by category, the call that delivered a card, and the reads/searches that "
          f"name the sources it covers, before and after the injection")
    print(f"     {'task':10s} {'arm':16s} {'turns':>5s} {'calls':>5s} {'read':>4s} "
          f"{'search':>6s} {'edit':>4s} {'test':>4s} {'other':>5s} {'batched':>7s} "
          f"{'deliv':>5s} {'before':>6s} {'after':>5s} {'ambig':>5s}")
    for run in runs:
        print(f"     {run['task']:10s} {run['arm']:16s} "
              f"{_avoided_cell(run['turns']):>5s} {_avoided_cell(run['calls']):>5s} "
              f"{_avoided_cell(run['calls_read']):>4s} "
              f"{_avoided_cell(run['calls_search']):>6s} "
              f"{_avoided_cell(run['calls_edit']):>4s} "
              f"{_avoided_cell(run['calls_test']):>4s} "
              f"{_avoided_cell(run['calls_other']):>5s} "
              f"{_avoided_cell(run['batched_turns']):>7s} "
              f"{'yes' if run['delivery'] else 'no' if run['delivery'] is False else 'N/A':>5s} "
              f"{_avoided_cell(run['covered_before']):>6s} "
              f"{_avoided_cell(run['covered_after']):>5s} "
              f"{_avoided_cell(run['covered_ambiguous']):>5s}")
    deliveries = [run for run in runs if run["delivery"] is True]
    print(f"     delivered: {len(deliveries)} of {len(runs)} run(s); turns the delivery "
          f"itself consumed: {sum(run['delivery_turns'] or 0 for run in deliveries)} (a block "
          f"rides a tool result the agent asked for)")
    print(f"     the runner's own stream lines agree with the transcripts on "
          f"{sum(1 for run in runs if run['cards_agree'] is True)}/"
          f"{sum(1 for run in runs if run['cards_agree'] is not None)} run(s) that have one")
    print(f"     a read/search of a covered source AFTER the injection: "
          f"{sum(run['covered_after'] or 0 for run in deliveries)}; an ambiguous bare-name "
          f"mention attributed to nothing: "
          f"{sum(run['covered_ambiguous'] or 0 for run in runs)}")
    print(f"warm_avoided_work.csv: {len(runs)} task-runs -> {out}")

    if args.avoided_report:
        os.makedirs(os.path.dirname(os.path.abspath(args.avoided_report)), exist_ok=True)
        with open(args.avoided_report, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(warm_avoided.markdown_report(
                runs, cards=cards, manifest=manifest, root=root,
                title="# Travail évité — rapport apparié du protocole warm-stock-v1"))
        print(f"avoided-work report -> {args.avoided_report}")


def _avoided_cell(value):
    return "N/A" if value is None else str(value)


if __name__ == "__main__":
    main()
