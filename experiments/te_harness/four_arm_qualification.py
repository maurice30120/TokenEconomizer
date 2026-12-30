"""Four-arm technical qualification of the historical lane (#159, under spec #136).

This is the runner the ticket asks for, and it is deliberately a *thin* one: it plans the
campaign, refuses what cannot be measured, counts what the protocol bounds, grades what the
driver graded, runs the campaign in as many cycles as it was asked for, and remembers which
task it already ran. Everything it decides is decided in a module that already owned that
decision:

* the arm names are `te_bench.mechanism_arms.FOUR_ARMS`, not a second list;
* the task order is `docs/benchmark/te-workload-136/manifest.json` -- the frozen 277-task
  selection -- and it is cross-checked against `experiments/workloads/swebench.json`, whose
  `groups` arrays the manifest says it copies verbatim. Two documents that can disagree are
  asserted to agree here rather than at the end of a campaign;
* the conversation bound is `te_bench.comparative.CONVERSATIONS_PER_TASK`, and the count
  comes from `comparative.conversations_in_trace` reading the task's own transcript;
* the grading verdict is the row's, read by `read_grading`: this module never scores a patch
  itself and never turns a missing grade into an unresolved one;
* the lane question is `te_bench.qualification`'s, asked by the driver (#157). This module
  never answers it a second way and never skips it: it asks the driver, and the driver asks
  the matrix.

**Why a preflight exists, and why it runs every time.** `te_harness.swebench._start` issues a
bare `docker run`, and `docker run` *pulls* on a miss. An image that arrives from the network
inside the task is not an executed cell measured offline; it is an execution whose inputs
nobody attested, and it looks identical from the row. So before *any* cell is attempted this
module asks `docker image inspect` -- an operation that never pulls -- about exactly the tasks
it is about to hand the driver, and a missing image is recorded as `insufficient_evidence`
naming the instance ids. That is true of a fresh cell and of a resumed one: an image that
disappeared between two invocations is refused, not pulled. A silent pull can therefore not
masquerade as an executed cell, because no executor call is made without a fresh answer.

**What is terminal.** A task that consumed its one conversation is finished, whatever else
went wrong with it: spec #136 allows no second attempt, so a task refused for attesting two
conversations -- or for having no graded row -- is not offered to the driver again. A task
that spent nothing (its image was absent) stays `pending` and is retried. The difference is
recorded, so a resume can tell the two apart instead of hiding one behind the other.

**What this module deliberately does not do**: it does not pull, build or retag an image, it
does not invent a metric or a resolution, and it does not grade a patch. A cell it cannot
execute is a cell it reports as not executed, with the reason and the ids.

    python -m te_harness.four_arm_qualification --state-root /tmp/q --results-root /tmp/r \\
        --tasks-file /path/to/tasks.json --dry-run

    python -m te_harness.four_arm_qualification ... --out qualification-run.json
"""
import argparse
import json
import math
import os
import subprocess
import sys

from . import documents

__all__ = [
    "SCHEMA", "MANIFEST", "WORKLOAD", "ARMS", "SEEDS", "TASK_STATES",
    "TERMINAL_TASK_STATES", "VERDICTS", "OFFICIAL_GRADER_KEYS", "UNGRADED_MARKERS",
    "DRIVER_DIRS", "SelectionDrift", "PreflightRefusal", "StateRefusal",
    "Selection", "Cell", "Preflight", "Accounting", "RunState", "DockerProbe", "RowReader",
    "load_selection", "require_agreement", "image_preflight", "cells",
    "account_conversations", "require_code_reset", "driver_command", "run",
    "read_grading", "cycle_windows", "delivery_counts", "grading_summary", "campaign_verdict",
    "technical_qualification", "cell_verdict", "render", "write", "main",
]

SCHEMA = 1

_EXPERIMENTS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_ROOT = os.path.dirname(_EXPERIMENTS)
MANIFEST = os.path.join(_ROOT, "docs", "benchmark", "te-workload-136", "manifest.json")
WORKLOAD = os.path.join(_EXPERIMENTS, "workloads", "swebench.json")

# The four arms and the three seeds come from the frozen documents, and are re-exported here
# only so a caller does not have to read two files to know what this runner is about.
from te_bench.mechanism_arms import FOUR_ARMS as ARMS                    # noqa: E402
from te_bench.mechanism_arms import MECHANISM_ARMS                       # noqa: E402
from te_bench import comparative                                         # noqa: E402
from te_harness.swebench import image_for                                # noqa: E402

SEEDS = (0, 1, 2)

# A task's own state inside one cell. `executed` is the only terminal success, and it is set
# from evidence (a transcript that attests one conversation), never from the driver having
# been invoked. `refused` is terminal too: spec #136 allows one conversation per task and no
# retry, so a task that spent its conversation is finished even when the result is a refusal.
TASK_STATES = ("pending", "executed", "refused")
TERMINAL_TASK_STATES = ("executed", "refused")

# The verdict of one cell, and of the run: a cell is `executed` only when every task of the
# selection ran and was graded. `insufficient_evidence` is what a missing image, an
# unattributed run directory or a refused task yields, and it is never averaged into a smaller
# number.
VERDICTS = ("executed", "insufficient_evidence")

# What `swebench.get_eval_report` writes into `row["eval_report"]`: the keys that say the
# OFFICIAL grader produced the verdict, rather than a caller stating one.
OFFICIAL_GRADER_KEYS = ("tests_status", "FAIL_TO_PASS", "PASS_TO_PASS")

# What `swebench._grade` records when it never reached a verdict: a container that would not
# start, an eval script that printed nothing, a timeout, a parser error. A row carrying one of
# these was NOT graded, and must not be read as `resolved: false`.
UNGRADED_MARKERS = ("grading_error", "eval_exec_failed", "eval_timeout", "empty_patch",
                    "grading_unavailable")


class SelectionDrift(ValueError):
    """The frozen manifest and the workload record do not describe the same campaign."""


class PreflightRefusal(RuntimeError):
    """This cell may not be attempted, and the reason has a stable name.

    `code` is `no-docker` when the daemon cannot be asked at all (a broken host is not 277
    missing images), `insufficient-evidence` when images are absent, and `not-attempted` when
    the preflight was never run, which is the only fact a report may read as "unknown".
    """

    code = "insufficient-evidence"

    def __init__(self, message, code=None, missing=()):
        super().__init__(message)
        if code:
            self.code = code
        self.missing = list(missing)

    def as_dict(self):
        return {"code": self.code, "message": str(self), "missing": list(self.missing)}


class StateRefusal(RuntimeError):
    """The recorded state contradicts the selection, so resuming it would hide a task."""

    code = "state-drift"

    def __init__(self, message, code=None):
        super().__init__(message)
        if code:
            self.code = code


def _read(path):
    """One document, or `documents.DocumentRefusal`: an unreadable file is not an absent one."""
    return documents.read(path)


def _display(path):
    """A path as a committed document should carry it: relative to the checkout.

    A run document is published under `docs/benchmark/`, so its paths must not be somebody's
    home directory. Anything inside the checkout is shown relative; anything outside it is
    shown as given, because a reader reproducing the command needs it.
    """
    text = str(path or "")
    if not text:
        return ""
    absolute = os.path.abspath(text)
    if absolute == _ROOT or absolute.startswith(_ROOT + os.sep):
        return os.path.relpath(absolute, _ROOT)
    return text


class Selection:
    """The 277 tasks in the frozen order, the four arms and the three seeds.

    `tasks` keeps the document's own dicts (instance_id, repo, base_commit, position); `order`
    is the instance-id list every loop here walks, so "the manifest's exact order" is one
    attribute rather than a convention each caller re-derives.
    """

    def __init__(self, manifest, workload, manifest_path=MANIFEST, workload_path=WORKLOAD):
        self.manifest = dict(manifest or {})
        self.workload = dict(workload or {})
        self.manifest_path = manifest_path
        self.workload_path = workload_path
        self.tasks = [dict(task) for sequence in (self.manifest.get("sequences") or [])
                      for task in (sequence.get("tasks") or [])]
        self.order = [task.get("instance_id") for task in self.tasks]
        self.arms = list(self.manifest.get("arms") or [])
        self.seeds = list(self.manifest.get("seeds") or [])
        self.repos = [sequence.get("repo") for sequence
                      in (self.manifest.get("sequences") or [])]
        self._base = {task.get("instance_id"): task.get("base_commit")
                      for task in self.tasks}
        self._repo = {task.get("instance_id"): task.get("repo") for task in self.tasks}

    def __len__(self):
        return len(self.order)

    def base_commit(self, instance_id):
        return self._base.get(instance_id)

    def repo_of(self, instance_id):
        return self._repo.get(instance_id)

    def tasks_of(self, repo):
        return [task.get("instance_id") for task in self.tasks
                if task.get("repo") == repo]

    def positions(self, repo, first, last):
        """The tasks of `repo` whose frozen `position` lies in `[first, last]`, in that order.

        `position` is the field `experiments/scripts/qualify_te_workload.py` assigns and then
        asserts (1-based, per repository), so a window in the MIDDLE of a repo's order is named
        by the frozen document instead of by an offset into whichever list a caller holds --
        which is what #197 needs: positions 12..21 of `pydata/xarray` are ten tasks no prefix
        can name.

        A selection whose positions are not `1..N`, a repository the selection does not hold,
        and a window partially or wholly outside it are all refused: a silently shortened
        window would evaluate fewer tasks than the caller believes, the same failure
        `--task-range` refuses on the driver's side.
        """
        held = [task for task in self.tasks if task.get("repo") == repo]
        if not held:
            raise SelectionDrift(f"selection-drift: {repo!r} is not a repository of the frozen "
                                 f"selection ({_named(self.repos)})")
        numbered = {int(task.get("position") or index): task.get("instance_id")
                    for index, task in enumerate(held, 1)}
        if sorted(numbered) != list(range(1, len(held) + 1)):
            raise SelectionDrift(
                f"selection-drift: {repo}'s frozen positions are not 1..{len(held)} "
                f"({sorted(numbered)[:6]} …); a window read by position would select the "
                f"wrong tasks")
        first, last = int(first), int(last)
        if first < 1 or last < first:
            raise SelectionDrift(f"selection-drift: positions {first}-{last} of {repo} name no "
                                 f"window; a position is 1-based and a window runs forwards")
        window = [numbered[position] for position in range(first, last + 1)
                  if position in numbered]
        if len(window) != last - first + 1:
            raise SelectionDrift(
                f"selection-drift: positions {first}-{last} of {repo} are not all in the frozen "
                f"selection, which holds 1..{len(held)} be they consecutive or not; the window "
                f"would be shorter than the caller believes")
        return window

    def by_repo(self):
        """The selection as `{repo: [instance_id, ...]}`, in the manifest's own order.

        A report that breaks a figure down per repository needs the task -> repo mapping, and
        this is the frozen document's answer. Deriving it again from instance ids (splitting
        on `__`) would be a second answer that can disagree with the manifest.
        """
        grouped = {}
        for task in self.tasks:
            grouped.setdefault(task.get("repo"), []).append(task.get("instance_id"))
        return grouped

    def as_document(self):
        return {
            "manifest": _display(self.manifest_path),
            "workload": _display(self.workload_path),
            "order": list(self.order), "repos": list(self.repos),
            "by_repo": self.by_repo(),
            "arms": list(self.arms), "seeds": list(self.seeds),
            "total_tasks": len(self.order),
            "cells": len(self.repos) * len(self.arms) * len(self.seeds),
            "task_cells": len(self.order) * len(self.arms) * len(self.seeds),
        }


def window_tasks(selection, repo, window=0, positions=None):
    """The tasks of `repo` this run is about: a position window, a first-N prefix, or all.

    One function, so the cells, the preflight's denominator and the document's `window` can
    never be cut three different ways. `positions` wins when it is given; the prefix is what
    #159 asked for and keeps its meaning.
    """
    if positions:
        return selection.positions(repo, *positions)
    tasks = selection.tasks_of(repo)
    return tasks[:int(window)] if window else tasks


def require_agreement(manifest, workload):
    """Refuse unless the two documents describe the same campaign, in the same order.

    The manifest's own `order` field says it holds "exact groups arrays from
    `experiments/workloads/swebench.json`; never reorder or shuffle by seed". That claim is
    checkable, so it is checked: same repos in the same order, same instance ids in the same
    order, same seeds, and the same arms as `mechanism_arms.FOUR_ARMS`. A campaign that ran a
    different order than the frozen selection published would be a different campaign, and the
    comparison it feeds would be unpairable.

    Returns the divergences rather than raising, so a report can print them; `load_selection`
    is the raising caller.
    """
    drift = []
    sequences = manifest.get("sequences") or []
    groups = workload.get("groups") or {}
    manifest_repos = [sequence.get("repo") for sequence in sequences]
    workload_repos = list(groups.keys())
    if manifest_repos != workload_repos:
        drift.append({"what": "repos", "manifest": manifest_repos, "workload": workload_repos})
    for sequence in sequences:
        repo = sequence.get("repo")
        held = [task.get("instance_id") for task in (sequence.get("tasks") or [])]
        published = list(groups.get(repo) or [])
        if held != published:
            first = next((index for index, (left, right) in enumerate(zip(held, published))
                          if left != right), min(len(held), len(published)))
            drift.append({"what": "order", "repo": repo, "at": first,
                          "manifest": held[first:first + 3], "workload": published[first:first + 3],
                          "manifest_count": len(held), "workload_count": len(published)})
    manifest_tasks = sum(len(sequence.get("tasks") or []) for sequence in sequences)
    workload_tasks = sum(len(ids) for ids in groups.values())
    if manifest_tasks != workload_tasks:
        drift.append({"what": "total", "manifest": manifest_tasks, "workload": workload_tasks})
    for document, name in ((manifest, "manifest"), (workload, "workload")):
        published = document.get("total_tasks")
        if published is not None and published != manifest_tasks:
            drift.append({"what": "total_tasks", "document": name, "declared": published,
                          "counted": manifest_tasks})
    if list(manifest.get("seeds") or []) != list(workload.get("seeds") or []):
        drift.append({"what": "seeds", "manifest": manifest.get("seeds"),
                      "workload": workload.get("seeds")})
    if list(manifest.get("arms") or []) != list(ARMS):
        drift.append({"what": "arms", "manifest": manifest.get("arms"),
                      "arms": list(ARMS)})
    # The tag the harness will name must be the tag the frozen selection published, or the
    # preflight would ask the daemon about an image nobody froze.
    for sequence in sequences:
        for task in (sequence.get("tasks") or []):
            tag = task.get("image_tag")
            if tag and image_for(task.get("instance_id")) != tag:
                drift.append({"what": "image_tag", "instance": task.get("instance_id"),
                              "manifest": tag, "harness": image_for(task.get("instance_id"))})
    return drift


def load_selection(manifest_path=MANIFEST, workload_path=WORKLOAD):
    """The frozen selection, or a `SelectionDrift` naming what disagrees."""
    manifest, workload = _read(manifest_path), _read(workload_path)
    drift = require_agreement(manifest, workload)
    if drift:
        raise SelectionDrift(
            f"selection-drift: {os.path.basename(manifest_path)} and "
            f"{os.path.basename(workload_path)} do not describe the same campaign: "
            + json.dumps(drift[:4], sort_keys=True))
    selection = Selection(manifest, workload, manifest_path, workload_path)
    if not selection.order:
        raise SelectionDrift("selection-drift: the manifest carries no task at all; an empty "
                             "selection would let a run report success over nothing")
    return selection


class Cell:
    """One `<arm>/<repo>_s<seed>` cell: the unit a Series is made of."""

    def __init__(self, arm, repo, seed):
        self.arm = arm
        self.repo = repo
        self.seed = int(seed)

    @property
    def repo_tag(self):
        return (str(self.repo).split("/")[-1] or "repo").replace("-", "_")

    @property
    def key(self):
        return f"{self.arm}/{self.repo_tag}_s{self.seed}"

    def as_dict(self):
        return {"arm": self.arm, "repo": self.repo, "seed": self.seed, "key": self.key}

    def __repr__(self):
        return f"Cell({self.key!r})"


def cells(selection, arms=None, repos=None, seeds=None):
    """Every cell of the campaign, **seed-major**.

    The order is `sweep_plan.cells`'s and for its reason: a seed is one complete pass over the
    repo set, so an interrupted campaign leaves whole seeds finished. It is restated here
    rather than imported because `experiments/scripts/` sits above this package and a harness
    module importing a launcher would invert the layering the package header describes.
    """
    arms = list(arms or selection.arms)
    repos = list(repos or selection.repos)
    seeds = [int(seed) for seed in (seeds or selection.seeds)]
    unknown = [arm for arm in arms if arm not in ARMS]
    if unknown:
        raise SelectionDrift(f"selection-drift: {unknown} name no arm of {list(ARMS)}; "
                             f"a campaign cannot invent one")
    return [Cell(arm, repo, seed) for seed in seeds for repo in repos for arm in arms]


class DockerProbe:
    """Whether a task image is present **locally**, asked in a way that cannot pull.

    `docker image inspect` never fetches: a miss is a non-zero exit and nothing on disk moves.
    The daemon itself is asked once, by `available()`, because "the host cannot answer" and
    "the image is absent" are different facts and only the second is a statement about the
    corpus -- reading them as one would turn a broken Docker into 277 missing images.
    """

    def __init__(self, docker="docker", timeout=60):
        self.docker = docker
        self.timeout = timeout

    def available(self):
        try:
            probe = subprocess.run([self.docker, "version", "--format", "{{.Server.Version}}"],
                                   capture_output=True, text=True, timeout=self.timeout)
        except (OSError, subprocess.SubprocessError) as error:
            raise PreflightRefusal(
                f"no-docker: {self.docker!r} could not be run ({error}); the image preflight "
                f"cannot answer, and an unanswered preflight is not an empty corpus",
                code="no-docker")
        if probe.returncode != 0:
            raise PreflightRefusal(
                f"no-docker: the daemon did not answer (`{self.docker} version` -> "
                f"{probe.returncode}: {probe.stderr.strip()[-300:]}). Every image would read "
                f"as absent, which is a fact about the host, not about the workload",
                code="no-docker")
        return probe.stdout.strip()

    def present(self, tag):
        try:
            probe = subprocess.run(
                [self.docker, "image", "inspect", "--format", "{{.Id}}", tag],
                capture_output=True, text=True, timeout=self.timeout)
        except (OSError, subprocess.SubprocessError):
            return False
        return probe.returncode == 0 and bool(probe.stdout.strip())


class Preflight:
    """What the daemon holds of the selection, and what the run may therefore attempt."""

    def __init__(self, required, present, missing, docker=""):
        self.required = list(required)
        self.present = list(present)
        self.missing = list(missing)
        self.docker = docker

    @property
    def verdict(self):
        return "admitted" if not self.missing else "insufficient_evidence"

    @property
    def missing_ids(self):
        return [instance for instance, _tag in self.missing]

    def as_document(self):
        return {
            "schema": SCHEMA,
            "probe": "docker image inspect (never pulls)",
            "docker": self.docker,
            "required": len(self.required),
            "present": len(self.present),
            "missing": len(self.missing),
            "verdict": self.verdict,
            "missing_instance_ids": self.missing_ids,
            "present_instance_ids": [instance for instance, _tag in self.present],
            "missing_images": [{"instance_id": instance, "image": tag}
                               for instance, tag in self.missing],
        }


def image_preflight(selection, probe=None, instances=None):
    """Ask the daemon about every image the selection needs, before any cell is attempted.

    `instances` narrows the question to the tasks one invocation is about to hand the driver;
    the default is the whole selection. A probe that is not given is the real daemon, and it
    is asked whether it is there at all first -- a missing daemon raises `no-docker` rather
    than reporting 277 absent images.
    """
    probe = probe if probe is not None else DockerProbe()
    environment = ""
    if hasattr(probe, "available"):
        environment = probe.available()
    required, present, missing = [], [], []
    for instance in (instances if instances is not None else selection.order):
        tag = image_for(instance)
        required.append((instance, tag))
        (present if probe.present(tag) else missing).append((instance, tag))
    return Preflight(required, present, missing, docker=environment)


def _named(instances, limit=6):
    """Ids as prose: `a, b, c, … (+33 more)`. A tuple repr is not a sentence."""
    instances = list(instances)
    shown = ", ".join(instances[:limit])
    if len(instances) > limit:
        shown += f", … (+{len(instances) - limit} more)"
    return shown


class Accounting:
    """What the transcripts prove about conversations, task by task."""

    def __init__(self, per_task, expected, second_attempts, unattributed, missing):
        self.per_task = dict(per_task)
        self.expected = int(expected)
        self.second_attempts = list(second_attempts)
        self.unattributed = list(unattributed)
        self.missing = list(missing)

    @property
    def observed(self):
        return sum(self.per_task.values())

    @property
    def tasks_with_one(self):
        return sum(1 for count in self.per_task.values()
                   if count == comparative.CONVERSATIONS_PER_TASK)

    def problems(self):
        """Every way this accounting is not the protocol's, in the protocol's own words."""
        bound = comparative.CONVERSATIONS_PER_TASK
        found = []
        for instance, count in sorted(self.per_task.items()):
            if count > bound:
                found.append({
                    "code": "multi-conversation", "instance_id": instance,
                    "conversations": count,
                    "detail": (f"{instance} attests {count} conversation(s) and the comparative "
                               f"protocol is {bound} per task (#154): a second invocation is a "
                               f"second learning unit, and it is not filed as an observation")})
            elif count < bound:
                found.append({
                    "code": "no-trace", "instance_id": instance, "conversations": count,
                    "detail": (f"{instance} attests {count} conversation(s) where the protocol "
                               f"requires exactly {bound}; the task is not attested as run")})
        for instance in self.second_attempts:
            found.append({
                "code": "second-attempt", "instance_id": instance,
                "detail": (f"{instance} has more than one run directory in this cell: the task "
                           f"was started again, which is the retry #154 removes")})
        for name in self.unattributed:
            found.append({
                "code": "unattributed-run", "instance_id": "", "run_dir": name,
                "detail": (f"{name} names no task of the selection, so it proves nothing about "
                           f"the campaign and is not counted")})
        return found

    def as_document(self):
        return {
            "expected": self.expected, "observed": self.observed,
            "tasks_with_one_conversation": self.tasks_with_one,
            "conversations_per_task": comparative.CONVERSATIONS_PER_TASK,
            "per_task": dict(sorted(self.per_task.items())),
            "second_attempts": list(self.second_attempts),
            "unattributed": list(self.unattributed),
            "missing": list(self.missing),
            "problems": self.problems(),
        }


def _attribute(name, known):
    """The selection instance a run-dir name belongs to, or None.

    The driver's run directory is `<stamp>__<i>__<agent>__<instance>__<arm>__s<seed>__<mode>`
    and `instance_id` itself contains `__` (`django__django-7530`), so the field cannot be
    counted from the left. It is matched against the selection instead: a directory that names
    no task of the campaign is *unattributed*, never silently folded into a neighbour.
    """
    wrapped = f"__{name}__"
    matches = [instance for instance in known if f"__{instance}__" in wrapped]
    if not matches:
        return None
    return max(matches, key=len)


# The driver's own bookkeeping under a cell root, and NOT task attempts:
#
#   `_streams`           the run's stream index
#   `manual_state`       the driver's cross-task state
#   `code_memory_state`    the arm's persistent learning stock (what makes a later cycle later)
#   `code_memory_captures` the read-time capture diagnostic (#174/#190)
#
# Measured on the first real window (#159, 14 December 2026): counting any of them as a run
# directory gave the cell an `unattributed-run` refusal it could never clear -- a refusal about
# the harness's own files, standing in front of the ones the cell had actually earned. The list
# is the driver's, so it is named here rather than inferred from a name's shape.
DRIVER_DIRS = ("_streams", "manual_state", "code_memory_state", "code_memory_captures")


def directories_by_task(cell_root, expected):
    """`({instance: [run-dir name, ...]}, [unattributed names])` under one cell root."""
    known = set(expected)
    seen, unattributed = {}, []
    root = str(cell_root)
    if os.path.isdir(root):
        for name in sorted(os.listdir(root)):
            if name in DRIVER_DIRS:
                continue
            if not os.path.isdir(os.path.join(root, name)):
                continue
            instance = _attribute(name, known)
            if instance is None:
                unattributed.append(name)
                continue
            seen.setdefault(instance, []).append(name)
    return seen, unattributed


def account_conversations(cell_root, expected, agent="claude"):
    """Read each task's own transcript under `cell_root` and count conversations.

    One conversation per task is the protocol (#154), so this is the counter the ticket asks
    for: it is read from `transcript.jsonl` by `comparative.conversations_in_trace`, which
    counts CLI `system`/`init` markers and falls back to distinct session ids. A task with no
    run directory is `missing`; a task with two is a `second-attempt`; a directory naming no
    task of the selection is `unattributed`. None of the three is folded away.

    `expected` must be the WHOLE cell, not the tasks a resume still has to run: the run
    directory of a task the previous invocation finished is still on disk, and resolving
    names against a narrower list would call it `unattributed-run` and flip a resumed cell to
    insufficient evidence for having done what it was asked.
    """
    seen, unattributed = directories_by_task(cell_root, expected)
    per_task = {}
    root = str(cell_root)
    for instance in expected:
        directories = seen.get(instance) or []
        if not directories:
            per_task[instance] = 0
            continue
        # The whole cell's directories for this task, summed: a resumed trial that left the
        # earlier directory in place must not read as one conversation.
        per_task[instance] = sum(comparative.conversations_in_trace(
            os.path.join(root, name), agent)[0] for name in directories)
    second_attempts = sorted(instance for instance, names in seen.items() if len(names) > 1)
    missing = [instance for instance in expected if not seen.get(instance)]
    return Accounting(per_task, len(expected), second_attempts, unattributed, missing)


class RowReader:
    """The `row.json` the driver wrote for one task, or `{}` when it wrote none.

    The driver grades inside the task's own container with the OFFICIAL SWE-bench eval script
    and log parser (`swebench._grade`), and persists the verdict in the row. This reads that
    verdict back; it never scores anything itself, and a row it cannot find is reported as
    `graded: false` rather than as `resolved: false`.
    """

    def __init__(self, name="row.json"):
        self.name = name

    def __call__(self, cell_root, instance):
        root = str(cell_root)
        seen, _unattributed = directories_by_task(root, [instance])
        for name in seen.get(instance) or []:
            path = os.path.join(root, name, self.name)
            if os.path.exists(path):
                row = _read(path)
                if isinstance(row, dict):
                    return row
        return {}


def read_grading(row):
    """What a row says about grading, and whether the OFFICIAL grader said it.

    `by` is `official` when the row carries `get_eval_report`'s own keys, `stated` when it
    merely asserts a verdict (a stub, or an empty patch the runner decided without running
    the eval script), and empty when nothing was graded. A campaign may only be qualified
    from `official` rows: a stated verdict is somebody's claim, not a measurement.
    """
    row = row or {}
    mark = str(row.get("qualification") or "")
    report = row.get("eval_report")
    report = report if isinstance(report, dict) else {}
    resolved = row.get("resolved")
    if any(marker in report for marker in UNGRADED_MARKERS):
        return {"graded": False, "resolved": None, "by": "", "mark": mark}
    if not isinstance(resolved, bool):
        return {"graded": False, "resolved": None, "by": "", "mark": mark}
    official = any(key in report for key in OFFICIAL_GRADER_KEYS)
    profile = row.get("derived_grading_profile") or report.get("derived_grading_profile")
    if official and profile:
        return {"graded": True, "resolved": resolved, "by": "derived",
                "profile": profile, "mark": mark}
    return {"graded": True, "resolved": resolved,
            "by": "official" if official else "stated", "mark": mark}


def _delivered(row):
    """Whether this task's row shows a card delivered to it -- the later-delivery evidence."""
    row = row or {}
    if int(row.get("cards_injected") or 0) > 0:
        return True
    return int(row.get("code_memory_injected_chars") or 0) > 0


def cycle_windows(order, cycles=1):
    """`order` split into `cycles` consecutive windows, covering each task exactly once.

    #159 asks for "plusieurs cycles et livraison ultérieure": a cycle is one pass over the
    selection, and the tasks of a later cycle are the ones that can receive what the earlier
    ones folded. The split is consecutive and complete -- reordering would break the frozen
    order, and dropping a task would let a cycle look finished while hiding work.
    """
    order = list(order)
    cycles = max(1, int(cycles or 1))
    if cycles == 1 or not order:
        return [order]
    windows, start = [], 0
    for index in range(cycles):
        remaining_tasks = len(order) - start
        remaining_windows = cycles - index
        take = math.ceil(remaining_tasks / remaining_windows) if remaining_windows else 0
        windows.append(order[start:start + take])
        start += take
    return [window for window in windows if window]


def delivery_counts(state, expected):
    """How many tasks sit in a later cycle, and how many of those show a delivery."""
    later = [instance for instance in expected
             if int((state.task(instance) or {}).get("cycle") or 0) > 0]
    delivered = [instance for instance in later if (state.task(instance) or {}).get("delivered")]
    return {"later_tasks": len(later), "later_delivered": len(delivered)}


def require_code_reset(state, selection):
    """Refuse a state that cannot vouch for a per-task reset to the task's own `base_commit`.

    The reset itself is structural, not procedural: each task runs in its own container
    (`te_harness/swebench.py:_start`, named from the run directory) and the container is
    created fresh, so no patch can survive into the next task. What a *record* can add is that
    the campaign did not depart from that: exactly one entry per task, carrying the
    `base_commit` the frozen selection publishes for it. A second entry means a task ran twice;
    a different commit means the run was not on the frozen selection.
    """
    problems = []
    for instance, entry in sorted((state.tasks or {}).items()):
        if entry.get("state") != "executed":
            continue
        attempts = entry.get("attempts") or []
        if len(attempts) > 1:
            problems.append(f"{instance} was executed {len(attempts)} times")
            continue
        recorded = entry.get("base_commit")
        expected = selection.base_commit(instance)
        if recorded and expected and recorded != expected:
            problems.append(f"{instance} ran on {recorded}, the selection freezes {expected}")
    if problems:
        raise StateRefusal(
            "patch-accumulation: " + "; ".join(problems[:5])
            + (" ..." if len(problems) > 5 else ""))
    return True


class RunState:
    """One cell's per-task record, on disk, written after every task.

    The document is the resume proof, so it is written atomically (`os.replace` over a
    temporary beside it) and it records *why* a task is not done: a task left `pending`
    because its image is absent is not the same fact as a task that never came up, and only
    the second would be a reason to stop.
    """

    def __init__(self, path, document=None):
        self.path = str(path)
        self.document = dict(document or {})
        self.document.setdefault("schema", SCHEMA)
        self.document.setdefault("task_order", [])
        self.document.setdefault("tasks", {})
        self.document.setdefault("verdict", "")

    @classmethod
    def load(cls, path):
        if os.path.exists(str(path)):
            return cls(path, _read(path))
        return cls(path)

    @property
    def tasks(self):
        return self.document.get("tasks") or {}

    @property
    def verdict(self):
        return self.document.get("verdict") or ""

    def task(self, instance_id):
        return self.tasks.get(instance_id) or {}

    def record(self, instance_id, state, **fields):
        entry = self.document["tasks"].setdefault(instance_id, {})
        if state == "executed":
            entry.setdefault("attempts", []).append(dict(fields, state=state))
        entry["state"] = state
        entry.update(fields)
        if instance_id not in self.document["task_order"]:
            self.document["task_order"].append(instance_id)
        return entry

    def pending(self, expected):
        """The tasks of `expected` this invocation may still hand the driver.

        A task that consumed its conversation is terminal -- `executed`, or `refused` for a
        reason that will not change -- because #136 allows one conversation per task and no
        retry. Only a task that spent nothing stays pending.
        """
        return [instance for instance in expected
                if (self.tasks.get(instance) or {}).get("state") not in TERMINAL_TASK_STATES]

    def complete(self, expected):
        return not self.pending(expected)

    def save(self):
        return documents.write(self.path, self.as_document())

    def as_document(self):
        return json.loads(json.dumps(self.document, sort_keys=True))


def driver_command(cell, tasks_file, results_root, agent="claude",
                   runner="te_harness.swebench:make_runner", model="agent",
                   development=False):
    """The one command that runs this cell, with the mode the caller asked for named.

    Without `--development` the driver asks the qualification matrix for a CAMPAIGN and
    refuses an unqualified lane before building a runner or starting a container: that is the
    refusal #156 wants, and it is the only way this runner could ever produce a qualified
    result. `--development` is #157's explicit mode -- the matrix is still asked
    (`campaign=True`), the refusal is still announced with its own reason, and the rows are
    written under `<arm>--development` carrying `qualification=development`, so no official
    aggregate can hold them. `--benchmark-protocol` selects the historical no-plugin lane
    (#154) whose qualification this campaign is about.

    Nothing here resets the cell's learning: a later cycle has to inherit what the earlier one
    folded, so no `--fresh` is passed in either mode.
    """
    command = [sys.executable, os.path.join(_EXPERIMENTS, "scripts", "run_experiment.py"),
               "--arm", cell.arm,
               "--agent", agent,
               "--adapter", "swebench",
               "--repo", cell.repo,
               "--seed", str(cell.seed),
               "--tasks-file", tasks_file,
               "--results-root", results_root,
               "--runner", runner,
               "--model", model,
               "--benchmark-protocol", comparative.PROTOCOL]
    if development:
        command.append("--development")
    return command


class DriverExecutor:
    """Run one window of a cell's pending tasks through the driver, in the frozen order.

    A partial cell is resumed by handing the driver a tasks file that holds exactly the
    pending tasks -- the driver has no per-task checkpoint of its own, and inventing one here
    would be a second resume mechanism beside the one the state already is. The cell's
    cross-task learning state is the driver's, under the cell root, and it is left alone: that
    is what "persistent across tasks" means, and it is what makes a later cycle a later cycle.
    """

    def __init__(self, tasks, results_root, agent="claude",
                 runner="te_harness.swebench:make_runner", model="agent", echo=True,
                 development=False):
        self.tasks = list(tasks)
        self.results_root = results_root
        self.agent = agent
        self.runner = runner
        self.model = model
        self.echo = echo
        self.development = development

    def tasks_file(self, cell, pending):
        """A tasks file holding exactly `pending`, in the frozen order, written under state."""
        directory = os.path.join(self.results_root, "_tasks")
        os.makedirs(directory, exist_ok=True)
        path = os.path.join(directory, f"{cell.arm}__{cell.repo_tag}_s{cell.seed}.json")
        wanted = [task for task in self.tasks if task.get("instance_id") in set(pending)]
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(wanted, handle, indent=2)
        return path

    def __call__(self, cell, pending):
        path = self.tasks_file(cell, pending)
        command = driver_command(cell, path, self.results_root, agent=self.agent,
                                 runner=self.runner, model=self.model,
                                 development=self.development)
        if self.echo:
            print(f"[qualification] {cell.key}: {' '.join(command)}")
        completed = subprocess.run(command, capture_output=True, text=True)
        if completed.returncode != 0:
            raise PreflightRefusal(
                f"driver-failed: {cell.key} exited {completed.returncode}: "
                f"{(completed.stderr or completed.stdout).strip()[-800:]}",
                code="driver-failed")
        return completed


def _grading_of(state, expected):
    """The grading record of every task of the cell, read back from the state."""
    empty = read_grading({})
    return {instance: (state.task(instance).get("grading") or empty)
            for instance in expected}


def _delivery_required(cell):
    """Whether this arm's own configuration activates Code Memory."""
    return MECHANISM_ARMS[cell.arm].cfg().code_memory.enabled


def cell_verdict(state, expected, accounting, delivery=None, require_delivery=True):
    """The verdict of one cell, and the refusals behind it. Never a partial success.

    Three sources, each named: what the state recorded per task (`refused`), what the
    transcripts prove (`accounting.problems`) and, when `require_delivery` is true, whether
    a later cycle received anything. A cell without Code Memory still publishes its delivery
    counts, but zero cards is not a refusal. A cell is `executed` only when every task is
    `executed` and every applicable source is empty.
    """
    found = []
    for instance in expected:
        entry = state.task(instance)
        if entry.get("state") == "refused":
            found.append({"instance_id": instance, "code": entry.get("reason") or "refused",
                          "detail": entry.get("detail") or ""})
    for problem in accounting.problems():
        found.append({"instance_id": problem.get("instance_id") or "",
                      "code": problem["code"], "detail": problem["detail"]})
    delivery = delivery or {}
    if require_delivery and delivery.get("later_tasks") and not delivery.get("later_delivered"):
        found.append({
            "instance_id": "", "code": "later-delivery",
            "detail": (f"{delivery['later_tasks']} task(s) sit in a later cycle and none shows "
                       f"a card delivered: the later-delivery path #159 asks for was not "
                       f"exercised, and a cycle that delivered nothing is not evidence of one")})
    for instance in expected:
        entry = state.task(instance)
        if entry.get("state") not in TERMINAL_TASK_STATES and entry.get("reason"):
            # Pending *with a recorded reason* is a fact, not a hole: the image was absent and
            # nothing was spent, so a later invocation may still prepare it and resume. It is
            # still not an executed task, and the cell cannot pass with it in the list.
            found.append({"instance_id": instance,
                          "code": entry.get("reason") or "unattempted",
                          "detail": entry.get("detail") or ""})
    unique, codes = [], set()
    for refusal in sorted(found, key=lambda item: (str(item.get("code")),
                                                   str(item.get("instance_id")))):
        key = (refusal["code"], refusal["instance_id"])
        if key in codes:
            continue
        codes.add(key)
        unique.append(refusal)
    unexplained = [instance for instance in expected
                   if state.task(instance).get("state") not in TERMINAL_TASK_STATES
                   and not state.task(instance).get("reason")]
    if unexplained:
        # Neither finished nor refused: the state cannot say what happened to these, and a
        # cell that cannot say is not a cell that succeeded.
        raise StateRefusal(
            "state-drift: " + _named(unexplained) + " ended this invocation without a terminal "
            "state; a resume could not tell whether they spent their conversation")
    return ("executed" if not unique else "insufficient_evidence"), unique


def grading_summary(documents_):
    """The run's grading figures, counted from the per-task records of every cell."""
    records = [record for cell in documents_ for record in (cell.get("grading") or {}).values()]
    graded = [record for record in records if record.get("graded")]
    return {
        "tasks_read": len(records),
        "graded": len(graded),
        "ungraded": len(records) - len(graded),
        "graded_by_official_grader": sum(1 for record in graded
                                         if record.get("by") == "official"),
        "stated_only": sum(1 for record in graded if record.get("by") == "stated"),
        "resolved": sum(1 for record in graded if record.get("resolved") is True),
        "development_marked": sum(1 for record in records if record.get("mark")),
    }


def technical_qualification(documents_, window=0, cycles=1, missing=()):
    """Whether this run qualifies the *machinery* on a short consecutive sequence (#159).

    The arbitration of 11 December 2026 separates two claims. A technical qualification is one
    repo, four arms, seed 0, several cycles over a consecutive prefix of that repo's frozen
    order, every task graded from its own row. The 277-task campaign is the other claim, and
    `campaign_verdict` owns it. Answering them in one function would let a ten-task run wear
    the campaign's name, which is exactly the confusion the arbitration forbids.
    """
    reasons = []

    def refuse(code, detail):
        reasons.append({"code": code, "detail": detail})

    repos = sorted({cell.get("repo") for cell in documents_})
    arms = {cell.get("arm") for cell in documents_}
    seeds = {cell.get("seed") for cell in documents_}
    if not window:
        refuse("no-window",
               "a technical qualification is a short consecutive sequence of one repo's tasks "
               "(`--tasks N`); the 277-task selection is the campaign, not this")
    if len(repos) != 1:
        refuse("not-one-repo",
               f"this run covers {len(repos)} repo(s) ({_named(repos)}); the short "
               f"qualification asks for one, whose prefix is consecutive by construction")
    if set(arms) != set(ARMS):
        refuse("not-four-arms",
               f"this run covers {len(arms)} arm(s) ({_named(sorted(arms))}); #159 asks for "
               f"the four arms `te_bench.mechanism_arms.FOUR_ARMS` names")
    if len(seeds) != 1:
        refuse("several-seeds",
               f"this run covers {len(seeds)} seed(s); the short qualification is one seed, "
               f"and the three-seed sweep belongs to the campaign")
    if int(cycles) < 2:
        refuse("single-cycle",
               f"the run made {int(cycles)} cycle(s); a later cycle is the only place a "
               f"delivery can be measured")
    if missing:
        refuse("images-absent",
               f"{len(missing)} task image(s) are not present locally ({_named(list(missing))}); "
               f"they were not attempted, so the sequence is not complete")
    refused = [cell for cell in documents_ if cell.get("verdict") != "executed"]
    if refused:
        refuse("cells-not-executed",
               f"{len(refused)} of {len(documents_)} cell(s) are not executed "
               f"({_named([cell.get('key', '') for cell in refused])})")
    summary = grading_summary(documents_)
    if not summary["tasks_read"] or summary["ungraded"]:
        refuse("grading",
               f"{summary['tasks_read']} executed task(s) were read for a grading verdict and "
               f"{summary['ungraded']} carry none: a task nobody graded is unresolved, not "
               f"resolved")
    if summary["graded_by_official_grader"] != summary["graded"]:
        refuse("graded-by-official-grader",
               f"{summary['graded'] - summary['graded_by_official_grader']} of "
               f"{summary['graded']} graded task(s) carry a stated verdict rather than the "
               f"official grader's eval report")
    delivered = sum(int((cell.get("delivery") or {}).get("later_delivered") or 0)
                    for cell in documents_)
    if not delivered:
        refuse("later-delivery",
               "no task of a later cycle shows a card delivered: the later-delivery path was "
               "not exercised, and a cycle that delivered nothing is not evidence of one")
    return (not reasons), reasons


def campaign_verdict(documents_, missing=(), development=False, cycles=1, campaign_cells=None,
                     window=0, positions=()):
    """Whether this run may be called a qualified campaign, and why not when it may not.

    This is the whole of the "no-go" (#159): it is a list of the evidence that is absent, so
    the same document says `true` on the day the preconditions hold. The preconditions are
    the ticket's own: every task image present locally, every cell executed, every task graded
    by the official grader, no development marking, and several cycles with a later delivery.

    `positions` is the same short window under the other selector (#197), and it changes the
    sentence that names the window -- never the verdict: a window is a window whichever field
    named it, and a run that covers ten tasks is not the campaign.
    """
    reasons = []

    def refuse(code, detail):
        reasons.append({"code": code, "detail": detail})

    if window:
        covered = (f"positions {int(positions[0])}-{int(positions[1])} of each selected repo"
                   if positions else f"the first {int(window)} task(s) of each selected repo")
        refuse("short-window",
               f"this run covers {covered}: a "
               f"qualified campaign is the whole frozen selection, and #159's short sequence "
               f"is a technical qualification reported under `technical_qualified`")
    if development:
        refuse("development-mode",
               "the run was made in #157's development mode, which exercises a lane and does "
               "not qualify it: every row carries qualification=development and stays out of "
               "the official aggregate")
    if campaign_cells is not None and len(documents_) != int(campaign_cells):
        refuse("partial-selection",
               f"this run holds {len(documents_)} of the campaign's {int(campaign_cells)} "
               f"cell(s): a qualified campaign is the whole frozen selection, so a narrower "
               f"run reports what it measured and no more")
    if missing:
        refuse("images-absent",
               f"{len(missing)} task image(s) are not present locally ({_named(list(missing))}); "
               f"`docker run` would pull them, so no cell holding one of them was attempted")
    refused = [cell for cell in documents_ if cell.get("verdict") != "executed"]
    if refused:
        refuse("cells-not-executed",
               f"{len(refused)} of {len(documents_)} cell(s) are not executed "
               f"({_named([cell.get('key', '') for cell in refused])})")
    summary = grading_summary(documents_)
    if not summary["tasks_read"] or summary["ungraded"]:
        refuse("grading",
               f"{summary['tasks_read']} executed task(s) were read for a grading verdict and "
               f"{summary['ungraded']} carry none: grading is what the ticket asks the official "
               f"grader for, and a task nobody graded is unresolved, not resolved")
    if summary["graded_by_official_grader"] != summary["graded"]:
        refuse("graded-by-official-grader",
               f"{summary['graded'] - summary['graded_by_official_grader']} of "
               f"{summary['graded']} graded task(s) carry a stated verdict rather than the "
               f"official grader's eval report: a stated verdict is a claim, not a measurement")
    if summary["development_marked"]:
        refuse("development-marked-row",
               f"{summary['development_marked']} row(s) carry a development mark, so the run "
               f"is not a campaign whatever the flags said")
    if int(cycles) < 2:
        refuse("single-cycle",
               f"the campaign ran {int(cycles)} cycle(s); #159 asks for several, and a later "
               f"cycle is the only place a delivery can be measured")
    return (not reasons), reasons


def run(selection, state_root, results_root, tasks_file=None, execute=None, probe=None,
        arms=None, seeds=None, repos=None, limit=0, agent="claude",
        runner="te_harness.swebench:make_runner", model="agent", echo=True,
        development=False, cycles=1, read_row=None, window=0, positions=None,
        dry_run=False):
    """Plan the campaign, preflight it, then resume every cell as far as it can go.

    Returns the run document. Nothing in it is estimated: a cell is `executed` only when the
    selection's every task in it is `executed`, graded from its own row, and a cell that
    cannot be attempted carries the instance ids that stopped it.

    `window` narrows each selected repo to its first N tasks **in the frozen order** -- the
    short consecutive sequence #159's arbitration asks for (one repo, four arms, seed 0).
    `positions` narrows it to the frozen `position` range `(first, last)` instead, which is the
    only way to name a window in the MIDDLE of a repo's order (#197, spec #174's positions
    12..21 of `pydata/xarray`); the two name different selections, so asking for both is
    refused rather than resolved in one direction. Images are admitted one task at a time: a
    task whose image is absent stays `pending` with its reason recorded, and its neighbours
    run. That is the difference between "prepare and attest progressively" and "refuse the
    whole cell because one image is missing"; the cell still cannot report `executed` while one
    of its tasks was never attempted.

    `dry_run` is the blank launch (#184): it publishes the plan and the preflight and stops
    there. It resolves the state each cell's resume would read, asks the daemon about exactly
    the tasks that resume would hand the driver, and **writes nothing** -- no state file, no
    `pending` marker, no verdict, no row. That is what lets a plan and the execution it
    prepares share one pair of roots: a blank launch that recorded what it did not observe
    would leave the next invocation reading its own phantom refusals as `already complete`.
    """
    positions = tuple(int(value) for value in positions) if positions else ()
    if positions and window:
        raise SelectionDrift("selection-drift: `window` is a prefix and `positions` is a range "
                             "of the frozen positions; they name two different selections, so "
                             "say one")
    chosen = cells(selection, arms=arms, repos=repos, seeds=seeds)
    if limit:
        chosen = chosen[:int(limit)]
    executor = execute if execute is not None else DriverExecutor(
        _read(tasks_file) if tasks_file else [], results_root,
        agent=agent, runner=runner, model=model, echo=echo, development=development)
    reader = read_row if read_row is not None else RowReader()
    planned = []
    preflights = {}

    def cell_root(cell):
        """Where the driver put this cell, asked AFTER it ran.

        A development run marks the arm directory it creates (#157), so the answer is not
        known before the executor runs, and a stale answer would make every task read as
        "no trace".
        """
        return results_cell_dir(results_root, cell)

    def expected_tasks(cell):
        """The cell's tasks: the repo's frozen order, cut to the short window when asked.

        Cutting a prefix keeps the sequence consecutive, which is what makes several cycles
        comparable to the campaign's: the manifest's order is the only order in which a task
        can sit "later" than another.
        """
        return window_tasks(selection, cell.repo, window=window, positions=positions)

    recorded = {}
    for cell in chosen:
        expected = expected_tasks(cell)
        state = RunState.load(os.path.join(state_root, cell.arm,
                                           f"{cell.repo_tag}_s{cell.seed}.json"))
        if isinstance(state.document.get("preflight"), dict) and state.document["preflight"]:
            recorded[cell.key] = state.document["preflight"]
        state.document.setdefault("arm", cell.arm)
        state.document.setdefault("repo", cell.repo)
        state.document.setdefault("seed", cell.seed)
        state.document["task_order"] = list(expected)
        pending = state.pending(expected)
        cell_document = dict(cell.as_dict(), tasks=len(expected), pending=len(pending))
        planned.append(cell_document)
        if dry_run:
            # #184: the blank launch plans and preflights, and stops there. Nothing below this
            # branch may run and nothing here may save: a task recorded as `refused`/`no-trace`
            # would be a refusal this invocation never observed (it read a cell root no driver
            # has written), and the next execution on the same roots would read the state as
            # `already complete` and call the executor zero times. The plan is the state the
            # next invocation would resume, without the writing that would change it.
            if not pending:
                cell_document["resumed"] = "already complete"
                continue
            try:
                preflight = image_preflight(selection, probe=probe, instances=pending)
            except PreflightRefusal as refusal:
                cell_document.update(reason=str(refusal), code=refusal.code,
                                     missing_images=refusal.missing)
                continue
            preflights[cell.key] = preflight.as_document()
            if preflight.missing:
                # The preflight evidence is the plan's own answer: these are the tasks a
                # resume would find unattempted, named by the probe that never pulls.
                cell_document["missing_images"] = list(preflight.missing_ids)
                cell_document["reason"] = _missing_reason(preflight)
            continue
        if not pending:
            # Nothing can be attempted, so nothing can pull: no preflight is owed here. The
            # verdict is still derived -- from the cell root and the state -- because a cell
            # that finished with a refused task is not a completed cell.
            accounting = account_conversations(cell_root(cell), expected, agent=agent)
            require_code_reset(state, selection)
            delivery = delivery_counts(state, expected)
            verdict, refusals = cell_verdict(
                state, expected, accounting, delivery, _delivery_required(cell))
            state.document["verdict"] = verdict
            state.save()
            cell_document.update(verdict=verdict, resumed="already complete",
                                 conversations=accounting.as_document(),
                                 refusals=refusals, delivery=delivery,
                                 grading=_grading_of(state, expected))
            continue
        try:
            # A resumed cell is a cell. The daemon is asked again about exactly the tasks this
            # invocation is about to hand the driver: an image that disappeared since the
            # previous invocation must be a refusal, not a silent pull.
            preflight = image_preflight(selection, probe=probe, instances=pending)
            preflights[cell.key] = preflight.as_document()
            # Written to the cell's own state so a later invocation can republish what was
            # MEASURED here. Without it a resume owes no preflight -- correctly, nothing can be
            # attempted -- and then had no figure to publish and published one anyway.
            state.document["preflight"] = preflight.as_document()
            state.save()
            if preflight.missing:
                # Progressive attestation: a task whose image is absent spends nothing and is
                # recorded as such, so a later invocation can prepare that image and resume it.
                # Its neighbours in the same cell are still attempted -- the cell, not the
                # task, is the unit that may not report `executed` with a hole in it.
                for instance in preflight.missing_ids:
                    state.record(instance, "pending", reason="insufficient_evidence",
                                 detail=("the task image is not present locally; `docker run` "
                                         "would pull it, so nothing was attempted"))
                state.save()
                cell_document["missing_images"] = list(preflight.missing_ids)
                if len(preflight.missing) == len(pending):
                    state.document["verdict"] = "insufficient_evidence"
                    state.save()
                    cell_document.update(
                        verdict="insufficient_evidence",
                        reason=_missing_reason(preflight))
                    continue
                pending = [instance for instance in pending
                           if instance not in set(preflight.missing_ids)]
                cell_document["reason"] = _missing_reason(preflight)
            for index, window_ in enumerate(cycle_windows(expected, cycles)):
                work = [instance for instance in window_ if instance in set(pending)]
                if not work:
                    continue
                executor(cell, work)
                root = cell_root(cell)
                accounting = account_conversations(root, expected, agent=agent)
                problems = {problem.get("instance_id"): problem
                            for problem in accounting.problems() if problem.get("instance_id")}
                for instance in work:
                    row = reader(root, instance)
                    record = read_grading(row)
                    problem = problems.get(instance)
                    if problem:
                        state.record(instance, "refused", reason=problem["code"],
                                     detail=problem["detail"], cycle=index,
                                     conversations=accounting.per_task.get(instance),
                                     grading=record)
                    elif not record["graded"]:
                        # The conversation is spent, so this is terminal: #136 forbids the
                        # retry that a `pending` task would authorize.
                        state.record(instance, "refused", reason="ungraded",
                                     detail=("the task consumed its one conversation and no "
                                             "row carries a grading verdict for it: the score "
                                             "is missing, and re-running it would be a second "
                                             "attempt"),
                                     cycle=index,
                                     conversations=accounting.per_task.get(instance),
                                     grading=record)
                    else:
                        state.record(instance, "executed", cycle=index,
                                     conversations=accounting.per_task.get(instance),
                                     base_commit=selection.base_commit(instance),
                                     delivered=_delivered(row), grading=record)
            accounting = account_conversations(cell_root(cell), expected, agent=agent)
            require_code_reset(state, selection)
            delivery = delivery_counts(state, expected)
            verdict, refusals = cell_verdict(
                state, expected, accounting, delivery, _delivery_required(cell))
            state.document["verdict"] = verdict
            state.save()
            cell_document.update(verdict=verdict, conversations=accounting.as_document(),
                                 refusals=refusals, delivery=delivery,
                                 grading=_grading_of(state, expected))
        except PreflightRefusal as refusal:
            state.document["verdict"] = "insufficient_evidence"
            state.save()
            cell_document.update(verdict="insufficient_evidence",
                                 reason=str(refusal), code=refusal.code,
                                 missing_images=refusal.missing)
    # A resume that owed no preflight republishes the one its state recorded, and says so.
    return _document(selection, planned, preflights or recorded, state_root, results_root,
                     tasks_file, execute is None, development=development, cycles=cycles,
                     window=window, positions=positions, dry_run=dry_run,
                     preflight_recorded=bool(not preflights and recorded))


def _missing_reason(preflight):
    """Why a cell was not attempted, in prose: a count, then the ids it names."""
    return (f"{len(preflight.missing)} of {len(preflight.required)} image(s) are not present "
            f"locally ({_named(preflight.missing_ids)}); `docker run` would pull them "
            f"silently, so the cell was not attempted")


def results_cell_dir(results_root, cell):
    """Where the driver actually put this cell's rows, found rather than re-derived.

    A development run does not land under `<arm>/`: the driver appends its own mark to the arm
    directory (#157, `arm_dir = f"{arm_dir}--{DEVELOPMENT}"`), and `aggregate.is_development_arm`
    reads that same suffix later. This runner therefore *finds* the directory -- the name of the
    cell is its own, under any arm directory that belongs to this arm -- instead of keeping a
    second copy of a suffix the driver and the aggregator already agree on. A copy is what
    drifts, and a drifted copy here would make every task read as "no trace".
    """
    root = str(results_root)
    if not os.path.isdir(root):
        return os.path.join(root, cell.arm, f"{cell.repo_tag}_s{cell.seed}")
    candidates = [name for name in sorted(os.listdir(root))
                  if os.path.isdir(os.path.join(root, name))
                  and not name.startswith("_")
                  and (name == cell.arm or name.startswith(cell.arm + "--"))]
    marked = [name for name in candidates
              if os.path.exists(os.path.join(root, name,
                                             f"{cell.repo_tag}_s{cell.seed}", "_development.json"))]
    chosen = (marked or [cell.arm] if cell.arm in candidates else candidates or [cell.arm])
    return os.path.join(root, chosen[0], f"{cell.repo_tag}_s{cell.seed}")


def _document(selection, documents_, preflights, state_root, results_root, tasks_file,
              real, development=False, cycles=1, window=0, positions=(),
              dry_run=False, preflight_recorded=False):
    executed = [cell for cell in documents_ if cell.get("verdict") == "executed"]
    refused = [cell for cell in documents_ if cell.get("verdict") != "executed"]
    missing = sorted({instance for document in refused
                      for instance in (document.get("missing_images") or [])})
    # A position window is a width like a prefix is, so the two claims below read one number
    # whichever selector named the tasks.
    width = (int(positions[1]) - int(positions[0]) + 1) if positions else int(window)
    campaign_cells = (len(selection.repos) * len(selection.arms) * len(selection.seeds))
    qualified, reasons = campaign_verdict(documents_, missing, development, cycles,
                                          campaign_cells=campaign_cells, window=width,
                                          positions=positions)
    technical, technical_reasons = technical_qualification(documents_, window=width,
                                                           cycles=cycles, missing=missing)
    # The tasks THIS run asked about: the campaign's 277, or the short window's tasks. The
    # preflight is per task, so its `required` must count the tasks of the run, never the
    # reference selection -- reading 277 there while ten ran would be a wrong denominator.
    scoped = []
    for repo in sorted({cell.get("repo") for cell in documents_}):
        scoped.extend(window_tasks(selection, repo, window=window, positions=positions))
    # The scope of THIS run, counted from the cells it planned: 72 cells over the six repos is
    # the campaign's 3324 task-cells, and a narrower run reports its own smaller number rather
    # than the campaign's.
    task_cells = sum(document.get("tasks", 0) for document in documents_)
    # What produced this document, named: the driver, an injected executor, or nothing at all.
    # A blank launch (#184) says it attempted nothing instead of borrowing the driver's name
    # for a plan.
    if dry_run:
        executor = "none (dry run: nothing was attempted)"
    elif real:
        executor = "driver (te_harness.swebench)"
    else:
        executor = "injected"
    return {
        "schema": SCHEMA,
        "ticket": 159,
        "lane": comparative.PROTOCOL,
        "mode": "development" if development else "campaign",
        "scope": "campaign" if not width else "technical-short",
        "window": int(width),
        "positions": [int(positions[0]), int(positions[1])] if positions else [],
        "cycles": int(cycles),
        "campaign_qualified": qualified,
        "campaign_reasons": reasons,
        "technical_qualified": technical,
        "technical_reasons": technical_reasons,
        "selection": selection.as_document(),
        "state_root": _display(state_root),
        "results_root": _display(results_root),
        "tasks_file": _display(tasks_file),
        "executor": executor,
        "dry_run": bool(dry_run),
        "cells": documents_,
        # The preflight's own identity, once. Each cell already carries the instance ids that
        # stopped IT, so repeating those ids here would count a task twelve times for the
        # twelve cells it belongs to. The run's distinct answer is `missing_instance_ids`.
        "preflight": {
            "probe": (next(iter(preflights.values()), {}) or {}).get("probe", ""),
            "docker": (next(iter(preflights.values()), {}) or {}).get("docker", ""),
            # True when these figures come from the state of an earlier invocation, because
            # THIS one ran no preflight: a resume owes none, and inventing `present` from
            # `required - missing` would publish a count nobody asked the daemon for.
            "recorded": bool(preflight_recorded),
            "cells_preflighted": 0 if preflight_recorded else len(preflights),
            "required": len(scoped),
            "present": len(set(scoped) - set(missing)),
            "missing": len(set(missing)),
        },
        "grading": grading_summary(documents_),
        "totals": {
            "cells": len(documents_),
            "cells_executed": len(executed),
            "cells_insufficient_evidence": len(refused),
            "task_cells": task_cells,
            "task_cells_executed": sum(document.get("tasks", 0) for document in executed),
            "tasks_without_local_image": len(missing),
        },
        "verdict": "executed" if not refused else "insufficient_evidence",
        "missing_instance_ids": missing,
        "note": ("`campaign_qualified` is the campaign's claim and `technical_qualified` the "
                 "short sequence's; neither implies the other, and no run qualifies a lane by "
                 "itself. `campaign_reasons` and `technical_reasons` name every missing piece "
                 "of evidence. In development mode the driver marks every row "
                 "qualification=development and the report keeps those rows out of the "
                 "official aggregate"),
    }


def render(document):
    """Byte-stable JSON, so a committed rendering can be diff-checked."""
    return documents.render(document)


def write(path, document):
    return documents.write(path, document)


def _parse_positions(text):
    """`A-B` -> `(A, B)`: the SHAPE only. Whether the window exists is `Selection.positions`' call.

    One spelling, one reader. The spelling is the frozen selection's -- `position`, 1-based
    inside one repository -- and a caller who mistyped it gets an error rather than the prefix
    they did not ask for. The rule that a window is 1-based, runs forwards and lies inside the
    repository is `Selection.positions`', and is not restated here: two copies of a rule are two
    answers to one question, and the shallow one would win whenever it was reached first.
    """
    text = str(text or "").strip()
    if not text:
        return None
    first, _, last = text.partition("-")
    try:
        return (int(first), int(last))
    except ValueError:
        raise ValueError(f"{text!r} is not a window; write it `A-B`, e.g. `12-21`")


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Plan and preflight the four-arm TE qualification (#159).")
    parser.add_argument("--state-root", default="", help="per-cell resume state")
    parser.add_argument("--results-root", default="", help="where the driver writes")
    parser.add_argument("--tasks-file", default="", help="the 277 tasks, as the driver reads them")
    parser.add_argument("--arm", action="append", default=None)
    parser.add_argument("--seed", action="append", type=int, default=None)
    parser.add_argument("--repo", action="append", default=None)
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--tasks", type=int, default=0,
                        help="first N consecutive tasks of each selected repo, in the frozen "
                             "order: the short technical sequence of #159, not the campaign")
    parser.add_argument("--positions", default="",
                        help="a window of the frozen `position`s, `A-B` inclusive and 1-based "
                             "as docs/benchmark/te-workload-136/manifest.json numbers them: a "
                             "window in the MIDDLE of a repo's order, which --tasks cannot name")
    parser.add_argument("--agent", default="claude")
    parser.add_argument("--runner", default="te_harness.swebench:make_runner")
    parser.add_argument("--model", default="agent")
    parser.add_argument("--cycles", type=int, default=1,
                        help="how many consecutive cycles the selection is split into")
    parser.add_argument("--development", action="store_true",
                        help="#157's development mode: exercises a lane, never qualifies it")
    parser.add_argument("--dry-run", action="store_true",
                        help="plan and preflight only: no driver, no container")
    parser.add_argument("--out", default="", help="write the run document here")
    parser.add_argument("--manifest", default=MANIFEST)
    parser.add_argument("--workload", default=WORKLOAD)
    args = parser.parse_args(argv)

    try:
        positions = _parse_positions(args.positions)
    except ValueError as error:
        parser.error(f"--positions: {error}")
    if positions and args.tasks:
        # Two selectors, two selections: `--tasks N` is a prefix of each selected repo's order and
        # `--positions A-B` is a range of the frozen positions. `run` refuses the pair as well, for
        # callers in Python; here it is a usage error, so a mistyped invocation exits like one
        # instead of raising `selection-drift` out of the middle of a run.
        parser.error("--tasks and --positions name two different selections; say one")
    try:
        selection = load_selection(args.manifest, args.workload)
    except SelectionDrift as drift:
        print(f"{drift}", file=sys.stderr)
        return 1
    except documents.DocumentRefusal as refusal:
        print(str(refusal), file=sys.stderr)
        return 1
    # The blank launch: the plan and its preflight, written to `--out`, and no cell resume
    # state touched (#184). It takes the same roots the execution will, which is the point.
    try:
        if args.dry_run:
            out = args.out or os.path.join(args.state_root or ".", "qualification-plan.json")
            document = run(selection, args.state_root, args.results_root,
                           arms=args.arm, seeds=args.seed, repos=args.repo,
                           limit=args.limit, agent=args.agent, runner=args.runner,
                           development=args.development, cycles=args.cycles,
                           window=args.tasks, positions=positions, dry_run=True)
            write(out, document)
            print(render(document))
            return 0 if document["verdict"] == "executed" else 2
        if not (args.state_root and args.results_root and args.tasks_file):
            parser.error("--state-root, --results-root and --tasks-file are required to execute")
        document = run(selection, args.state_root, args.results_root, tasks_file=args.tasks_file,
                       arms=args.arm, seeds=args.seed, repos=args.repo, limit=args.limit,
                       agent=args.agent, runner=args.runner, model=args.model,
                       development=args.development, cycles=args.cycles, window=args.tasks,
                       positions=positions)
    except SelectionDrift as drift:
        # `run` refuses a window the frozen selection does not hold, before any cell is planned.
        # From the CLI that is a mistyped selector, so it exits as one: the alternative is a
        # traceback that reads like the frozen document had drifted.
        parser.error(str(drift))
    if args.out:
        write(args.out, document)
    print(render(document))
    return 0 if document["verdict"] == "executed" else 2


if __name__ == "__main__":
    sys.exit(main())
