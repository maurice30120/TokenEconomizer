"""The frozen development window (#174): ten xarray tasks, two paired series, seed 0.

#174 asks for a SHORT development benchmark before any paid series: two paired arms -- baseline
and Code Memory only -- over ten consecutive tasks of the TE corpus whose subjects overlap, so
the agent has a plausible occasion to come back to code it already read. It asks for that window
to be **frozen before the first paid call**, for each arm's state to be its own, and for the
preflight to leave the tasks the series plans to run still runnable.

**What is frozen, and where it comes from.** `docs/benchmark/te-workload-136/manifest.json`
numbers every task of the corpus inside its repo's own sequence. The window is `pydata/xarray`,
**positions 12 to 21 inclusive**, in that order:

    pydata__xarray-6798, 6804, 6823, 6857, 6882, 6889, 6938, 6971, 6992, 6999

Those ids are written down here (`WINDOW`) and checked against the manifest by `frozen()`, which
REFUSES BY NAME a manifest that moved one of them (`window-drift`). A substitution and a
reordering are different mistakes and get different refusals, because the fix differs: one means
the corpus changed under the window, the other that somebody re-sorted it. Nothing here picks
tasks -- a window that could be recomputed is not frozen.

**No new infrastructure, no new protocol.** A series is the campaign's own `Cell` driven by the
campaign's own `driver_command` (`four_arm_qualification`), with `--development` (#157): the
driver still asks the qualification matrix for a campaign, still announces the refusal, and
files the rows under `<arm>--development` carrying `qualification=development`, so nothing here
can be read as a qualification. The lane is the historical one (`--benchmark-protocol
historical-no-plugin`, #154) on the historical Vibe runner. The cadence is the arm's own
(`te_bench.mechanism_arms.PROPOSE_EVERY`, five for the learning arms) and nothing here forces a
first cycle: the window records the cycles the run observed, and forcing one would be a second
cadence. One conversation per task without retry is `comparative.require_single_attempt`'s rule,
which the driver enforces on every comparative row.

**The state, and what a preflight may touch.** The two arms get their own cell root -- different
arm directories, so different Knowledge stocks -- and the Code Memory arm starts from an EMPTY
stock: no `--warm-stock`, no seed tree, nothing restored. That empty stock is what persists
between the tasks of the series, and it is the state directory the driver keeps under the cell.

The preflight is FREE and writes no state. It reads what a resume would read (each cell's
`RunState`) and asks the daemon whether each image the next tasks need is present, which never
pulls; its answer is written under `preflight_root` -- a preflight root, not the state root.
#174 asked for preflight and execution to keep SEPARATE state roots "for as long as #184 does
not guarantee state preservation". #184 landed, and `four_arm_qualification.main(dry_run=True)`
now says what this module relies on: a blank launch writes nothing, which is exactly what lets a
plan and its execution share one state root. So this window keeps ONE state root and no separate
preflight STATE root; what it keeps separate is the preflight's EVIDENCE, because a report's
document is not a state a resume reads. `preflight()` is the proof, not the promise: it opens the
state files, never writes them, and `require_state_kept()` says so to a caller that compares the
bytes before and after.

Nothing here calls a model, starts a container or reads a clock.
"""
import json
import os

from .four_arm_qualification import Cell, RunState, driver_command, image_preflight

__all__ = ["ARMS", "DEVELOPMENT", "FIRST", "LAST", "MANIFEST", "MODEL", "PROTOCOL", "REPO",
           "RUNNER", "SEED", "WINDOW", "Window", "WindowDrift", "frozen", "plan", "preflight",
           "require_frozen", "require_state_kept", "tasks_of", "window_tasks"]

REPO = "pydata/xarray"
FIRST, LAST = 12, 21                        # manifest positions, 1-based and INCLUSIVE
SEED = 0
# The two paired series the ticket names: the control, and Code Memory alone. `baseline` is the
# arm every comparison is against; `knowledge-only` is Knowledge without tool pruning or the loop
# guard, which is what "Code Memory only" means in the arm table.
ARMS = ("baseline", "knowledge-only")
PROTOCOL = "historical-no-plugin"           # #154's historical lane, no plugin
RUNNER = "te_harness.vibe_swebench:make_runner"   # the historical Vibe lane (#166)
MODEL = "agent"                             # the lane's own default; a paid run pins one
DEVELOPMENT = "development"                 # #157's mark, on rows, arm dirs and this plan
MANIFEST = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                        "docs", "benchmark", "te-workload-136", "manifest.json")

WINDOW = ("pydata__xarray-6798", "pydata__xarray-6804", "pydata__xarray-6823",
          "pydata__xarray-6857", "pydata__xarray-6882", "pydata__xarray-6889",
          "pydata__xarray-6938", "pydata__xarray-6971", "pydata__xarray-6992",
          "pydata__xarray-6999")


class WindowDrift(ValueError):
    """What was handed in is not this window: the id (or the order) that disagrees."""


def _read(path):
    with open(path, encoding="utf-8") as stream:
        return json.load(stream)


def require_frozen(ids, window=WINDOW):
    """Refuse anything but the frozen ten ids, in the frozen order, naming what differs.

    A substitution -- an id this window does not hold, or a hole where one of its ids should be
    -- is `substituted`; the same ten ids in another order is `reordered`. The refusal names the
    position and the id, because "the window changed" is not something an operator can fix.
    """
    ids = [str(ident) for ident in ids]
    if len(ids) != len(window):
        raise WindowDrift(f"window-drift: {len(ids)} task(s) where the frozen window holds "
                          f"{len(window)}; {list(window)} is the window #174 froze")
    for position, (given, frozen) in enumerate(zip(ids, window), start=FIRST):
        if given == frozen:
            continue
        if given in window:
            raise WindowDrift(
                f"window-drift: reordered -- position {position} holds {given!r}, where the "
                f"frozen window has {frozen!r}; the ten ids are the same and the order is not, "
                f"and #174 froze the order because a later task has to sit after an earlier one")
        raise WindowDrift(
            f"window-drift: substituted -- position {position} holds {given!r}, which is not in "
            f"the frozen window; {frozen!r} is the task #174 froze there")
    return tuple(ids)


class Window:
    """The frozen selection: one repo, ten positions, ten ids, and the arm/seed it runs with."""

    def __init__(self, ids=WINDOW, repo=REPO, first=FIRST, last=LAST, seed=SEED, arms=ARMS):
        self.ids = require_frozen(ids)
        self.repo, self.first, self.last, self.seed = repo, int(first), int(last), int(seed)
        self.arms = tuple(arms)

    # `image_preflight` asks a selection for its order; this IS the selection, narrowed.
    @property
    def order(self):
        return list(self.ids)

    def tasks_of(self, repo=None):
        """The window's ids for `repo` -- the repo's frozen order, cut to these positions."""
        return list(self.ids) if (repo or self.repo) == self.repo else []

    def as_document(self):
        return {"repo": self.repo, "positions": [self.first, self.last], "seed": self.seed,
                "arms": list(self.arms), "protocol": PROTOCOL, "tasks": list(self.ids)}


def window_tasks(manifest, first=FIRST, last=LAST, repo=REPO):
    """The ids the manifest states at `first`..`last` of `repo`'s own sequence, in that order."""
    sequences = [sequence for sequence in (_read(manifest).get("sequences") or [])
                 if sequence.get("repo") == repo]
    if len(sequences) != 1:
        raise WindowDrift(f"window-drift: {manifest} states {len(sequences)} sequences of {repo}, "
                          f"and the window is a range of one of them")
    placed = sorted((int(task.get("position") or 0), str(task.get("instance_id") or ""))
                    for task in sequences[0].get("tasks") or [])
    return tuple(ident for position, ident in placed if first <= position <= last)


def frozen(manifest=MANIFEST):
    """The frozen window, refused unless the manifest still states it at those positions."""
    stated = window_tasks(manifest)
    try:
        return Window(stated)
    except WindowDrift as drift:
        raise WindowDrift(f"{drift} (read from {manifest}, positions {FIRST}-{LAST})") from None


def tasks_of(tasks_file, window=None):
    """The window's ten tasks as `tasks_file` states them, with the file's order checked.

    A tasks file holds the whole corpus in the order the driver will run it, so the window's ten
    are taken in FILE order and then required to be the frozen order: a file that lists them
    shuffled would run a different benchmark, and the driver would not notice -- it runs what it
    is given.
    """
    window = window or frozen()
    wanted = dict.fromkeys(window.ids)
    found = [task for task in _read(tasks_file)
             if str(task.get("instance_id") or "") in wanted]
    missing = [ident for ident in window.ids
               if ident not in {str(task.get("instance_id") or "") for task in found}]
    if missing:
        raise WindowDrift(f"window-drift: {tasks_file} does not hold "
                          f"{', '.join(missing)}: the frozen window cannot be run from it")
    require_frozen([str(task["instance_id"]) for task in found])
    return found


def _development_arm_dir(arm):
    """The arm directory `run_experiment.py --development` creates, spelled the way it does."""
    return f"{arm}--{DEVELOPMENT}"


def plan(tasks_file, results_root, state_root=None, preflight_root=None, window=None,
         agent="vibe", runner=RUNNER, model=MODEL):
    """The two commands this window runs, and what authorizes them.

    `tasks_file` is the corpus the driver is pointed at (its `--tasks-file`); the ten ids are
    selected from it and REQUIRED to be in the frozen order. `results_root` holds the two arm
    directories, so the two series cannot share a stock; `state_root` is where each cell's
    `RunState` lives (default: `<results_root>/state`), and `preflight_root` is where the free
    preflight writes its evidence (default: `<results_root>/preflight`).

    Every command carries `--development`, so every row this plan produces is marked
    `qualification=development`: the plan states a development run and nothing else.
    """
    window = window or frozen()
    tasks_file, results_root = str(tasks_file), str(results_root)
    tasks = [str(task.get("instance_id") or "") for task in tasks_of(tasks_file, window)]
    state_root = state_root or os.path.join(results_root, "state")
    preflight_root = preflight_root or os.path.join(results_root, "preflight")
    series = []
    for arm in window.arms:
        cell = Cell(arm, window.repo, window.seed)
        arm_root = os.path.join(results_root, _development_arm_dir(arm))
        series.append({
            "arm": arm, "cell": cell.key, "repo": cell.repo, "seed": cell.seed,
            # The `--development` mark is in the DIRECTORY, so no aggregate can pair these rows
            # with a campaign cell of the same arm (see `aggregate.is_development_arm`).
            "arm_dir": _development_arm_dir(arm),
            "cell_dir": os.path.join(arm_root, f"{cell.repo_tag}_s{cell.seed}"),
            "state": os.path.join(state_root, arm, f"{cell.repo_tag}_s{cell.seed}.json"),
            "command": driver_command(cell, tasks_file, results_root, agent=agent,
                                      runner=runner, model=model, development=True),
            # An EMPTY stock: the driver is told nothing about a warm one, so the series starts
            # from nothing and what it learns during the window is its own.
            "stock": None,
        })
    return {"schema": 1, "ticket": 174, "qualification": DEVELOPMENT, "mode": "--development",
            "window": window.as_document(), "tasks": tasks,
            "protocol": PROTOCOL, "runner": runner, "agent": agent, "model": model,
            "results_root": results_root, "state_root": state_root,
            "preflight_root": preflight_root, "series": series,
            "cadence": {"forced_first_cycle": False,
                        "conversations_per_task": 1, "retry": False},
            "counts_as": "a development run: not a Docker qualification, not a campaign row, "
                         "and not comparable with a published score"}


def preflight(document, probe=None):
    """The FREE preflight: what each cell would resume, and whether its images are here.

    It READS the two cells' `RunState` documents -- what a resume would read -- and asks the
    daemon about exactly the tasks those states leave pending. The daemon is asked with
    `docker image inspect`, which never pulls; a probe may be handed in instead, and one that
    cannot answer raises rather than reporting every image as absent.

    The answer goes to `preflight_root`, one document per cell, and nothing is written under
    `state_root`: a preflight that recorded what it did not observe would leave the execution
    reading its own phantom refusals (`four_arm_qualification.main`'s #184 note, which is what
    lets a plan and its execution share one state root).
    """
    cells = []
    for series in document["series"]:
        state = RunState.load(series["state"])
        pending = state.pending(document["tasks"])
        cell = {"cell": series["cell"], "arm": series["arm"], "state": series["state"],
                "recorded": len(state.tasks), "pending": list(pending)}
        if pending:
            answer = image_preflight(Window(document["window"]["tasks"]), probe=probe,
                                     instances=pending)
            cell["verdict"] = answer.verdict
            cell["missing_images"] = list(answer.missing_ids)
            cell["present_images"] = [instance for instance, _tag in answer.present]
            cell["probe"] = answer.as_document()
        else:
            cell["verdict"] = "admitted"
            cell["missing_images"], cell["present_images"], cell["probe"] = [], [], {}
        _write(os.path.join(document["preflight_root"], series["arm"] + ".json"),
               dict(cell, schema=1, ticket=174, qualification=DEVELOPMENT,
                    state_root=document["state_root"],
                    note="a preflight writes no state: this document is evidence, and the cells "
                         "it read are unchanged"))
        cells.append(cell)
    return {"schema": 1, "ticket": 174, "qualification": DEVELOPMENT,
            "preflight_root": document["preflight_root"], "state_root": document["state_root"],
            "verdict": "admitted" if not any(cell["missing_images"] for cell in cells)
                       else "insufficient_evidence",
            "cells": cells,
            "wrote": "nothing under state_root"}


def require_state_kept(before, document):
    """Refuse a preflight that moved the execution state, comparing what the caller captured.

    `before` is `{path: bytes}` read before the preflight and this re-reads the same paths: the
    state a resume will read must be the state it would have read, byte for byte. A caller that
    skips this has no proof, which is why the test that uses it does not.
    """
    for path, digest in before.items():
        if not os.path.exists(path):
            raise WindowDrift(f"state-lost: the preflight removed {path}; the execution state a "
                              f"resume reads has to survive it")
        with open(path, "rb") as stream:
            if stream.read() != digest:
                raise WindowDrift(f"state-moved: the preflight rewrote {path}; a preflight "
                                  f"records no observation and may change no state")
    return document


def _write(path, payload):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    temporary = path + ".tmp"
    with open(temporary, "w", encoding="utf-8") as stream:
        json.dump(payload, stream, indent=2, sort_keys=True)
    os.replace(temporary, path)
    return path


def main(argv=None):
    """The operator's command: print the frozen plan, and the free preflight if asked.

        PYTHONPATH=experiments python -m te_harness.development_window \\
            --tasks-file "$TOKENECONOMIZER_SWEBENCH_TASKS" \\
            --results-root "$TOKENECONOMIZER_RESULTS/xarray-window-174" --preflight

    It launches NOTHING: #174 authorizes no spend, so what it publishes is the two
    `run_experiment.py` commands the window runs, with `--development` on both, and -- with
    `--preflight` -- the daemon's answer about the images those commands need. A run is started
    by running those commands, in that order, one series after the other.
    """
    import argparse

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--tasks-file", required=True,
                        help="the corpus the driver is pointed at (its --tasks-file)")
    parser.add_argument("--results-root", required=True,
                        help="where the two --development arm directories will be written")
    parser.add_argument("--state-root", default="",
                        help="where each cell's RunState lives (default: <results-root>/state)")
    parser.add_argument("--preflight-root", default="",
                        help="where the preflight's evidence is filed (default: <preflight>)")
    parser.add_argument("--model", default=MODEL,
                        help="the model the lane will run; a PAID window pins one explicitly")
    parser.add_argument("--preflight", action="store_true",
                        help="ask the daemon about the images the window needs (never pulls)")
    parser.add_argument("--json", action="store_true", help="the plan as one JSON document")
    args = parser.parse_args(argv)

    planned = plan(args.tasks_file, args.results_root,
                   state_root=args.state_root or None,
                   preflight_root=args.preflight_root or None,
                   model=args.model)
    if args.json:
        print(json.dumps(planned, indent=2, sort_keys=True))
    else:
        print(f"#174 development window: {planned['window']['repo']} positions "
              f"{planned['window']['positions'][0]}-{planned['window']['positions'][1]}, "
              f"seed {planned['window']['seed']}, protocol {planned['protocol']}")
        print(f"qualification: {planned['qualification']} -- {planned['counts_as']}")
        for series in planned["series"]:
            print(f"\n[{series['arm']}] {series['cell']} -> {series['cell_dir']}")
            print("  " + " ".join(series["command"]))
    if not args.preflight:
        print("\n# preflight not asked for: pass --preflight to ask the daemon (never pulls)")
        return 0
    answer = preflight(planned)
    if args.json:
        print(json.dumps(answer, indent=2, sort_keys=True))
    else:
        print(f"\npreflight: {answer['verdict']} ({answer['wrote']})")
        for cell in answer["cells"]:
            print(f"  [{cell['arm']}] {len(cell['pending'])} pending, "
                  f"{len(cell['missing_images'])} image(s) missing"
                  + (f": {', '.join(cell['missing_images'])}" if cell['missing_images'] else ""))
    return 0 if answer["verdict"] == "admitted" else 1


if __name__ == "__main__":
    raise SystemExit(main())
