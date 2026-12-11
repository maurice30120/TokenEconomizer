"""Four-arm technical qualification of the historical lane (#159, under spec #136).

This is the runner the ticket asks for, and it is deliberately a *thin* one: it plans the
campaign, refuses what cannot be measured, counts what the protocol bounds, and remembers
which task it already ran. Everything it decides is decided in a module that already owned
that decision:

* the arm names are `te_bench.mechanism_arms.FOUR_ARMS`, not a second list;
* the task order is `docs/benchmark/te-workload-136/manifest.json` -- the frozen 277-task
  selection -- and it is cross-checked against `experiments/workloads/swebench.json`, whose
  `groups` arrays the manifest says it copies verbatim. Two documents that can disagree are
  asserted to agree here rather than at the end of a campaign;
* the conversation bound is `te_bench.comparative.CONVERSATIONS_PER_TASK`, and the count
  comes from `comparative.conversations_in_trace` reading the task's own transcript;
* the lane question is `te_bench.qualification`'s, asked with `development=True` (the
  explicit mode #157 added). This module never answers it a second way and never skips it:
  it asks the driver, and the driver asks the matrix.

**Why a preflight exists.** `te_harness.swebench._start` issues a bare `docker run`, and
`docker run` *pulls* on a miss. An image that arrives from the network inside the task is not
an executed cell measured offline; it is an execution whose inputs nobody attested, and it
looks identical from the row. So before any cell is attempted this module asks
`docker image inspect` -- an operation that never pulls -- and a missing image is recorded as
`insufficient_evidence` naming the instance ids. A silent pull can therefore not masquerade
as an executed cell: the cell never reaches `docker run`.

What this module deliberately does **not** do: it does not pull, build or retag an image, it
does not retry a task, it does not grade, and it does not invent a metric. A cell it cannot
execute is a cell it reports as not executed, with the reason and the ids.

    python -m te_harness.four_arm_qualification --state-root /tmp/q --results-root /tmp/r \\
        --tasks-file /path/to/tasks.json --dry-run

    python -m te_harness.four_arm_qualification ... --out qualification-run.json
"""
import argparse
import json
import os
import subprocess
import sys

__all__ = [
    "SCHEMA", "MANIFEST", "WORKLOAD", "ARMS", "SEEDS", "TASK_STATES", "VERDICTS",
    "SelectionDrift", "PreflightRefusal", "StateRefusal",
    "Selection", "Cell", "Preflight", "Accounting", "RunState", "DockerProbe",
    "load_selection", "require_agreement", "image_preflight", "cells",
    "account_conversations", "require_code_reset", "driver_command", "run",
    "render", "write", "main",
]

SCHEMA = 1

_EXPERIMENTS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_ROOT = os.path.dirname(_EXPERIMENTS)
MANIFEST = os.path.join(_ROOT, "docs", "benchmark", "te-workload-136", "manifest.json")
WORKLOAD = os.path.join(_EXPERIMENTS, "workloads", "swebench.json")

# The four arms and the three seeds come from the frozen documents, and are re-exported here
# only so a caller does not have to read two files to know what this runner is about.
from te_bench.mechanism_arms import FOUR_ARMS as ARMS                    # noqa: E402
from te_bench import comparative                                         # noqa: E402
from te_harness.swebench import image_for                                # noqa: E402

SEEDS = (0, 1, 2)

# A task's own state inside one cell. `executed` is the only terminal success, and it is set
# from evidence (a transcript that attests one conversation), never from the driver having
# been invoked.
TASK_STATES = ("pending", "executed", "refused")

# The verdict of one cell, and of the run: a cell is `executed` only when every task of the
# selection ran. `insufficient_evidence` is what a missing image, an unattributed run
# directory or a refused task yields, and it is never averaged into a smaller number.
VERDICTS = ("executed", "insufficient_evidence")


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
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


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

    def __len__(self):
        return len(self.order)

    def base_commit(self, instance_id):
        return self._base.get(instance_id)

    def tasks_of(self, repo):
        return [task.get("instance_id") for task in self.tasks
                if task.get("repo") == repo]

    def as_document(self):
        return {
            "manifest": _display(self.manifest_path),
            "workload": _display(self.workload_path),
            "order": list(self.order), "repos": list(self.repos),
            "arms": list(self.arms), "seeds": list(self.seeds),
            "total_tasks": len(self.order),
            "cells": len(self.repos) * len(self.arms) * len(self.seeds),
            "task_cells": len(self.order) * len(self.arms) * len(self.seeds),
        }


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

    `instances` narrows the question to one cell's tasks; the default is the whole selection.
    A probe that is not given is the real daemon, and it is asked whether it is there at all
    first -- a missing daemon raises `no-docker` rather than reporting 277 absent images.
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


def account_conversations(cell_root, expected, agent="claude"):
    """Read each task's own transcript under `cell_root` and count conversations.

    One conversation per task is the protocol (#154), so this is the counter the ticket asks
    for: it is read from `transcript.jsonl` by `comparative.conversations_in_trace`, which
    counts CLI `system`/`init` markers and falls back to distinct session ids. A task with no
    run directory is `missing`; a task with two is a `second-attempt`; a directory naming no
    task of the selection is `unattributed`. None of the three is folded away.
    """
    known = set(expected)
    per_task = {}
    seen = {}
    unattributed = []
    root = str(cell_root)
    if os.path.isdir(root):
        for name in sorted(os.listdir(root)):
            if not os.path.isdir(os.path.join(root, name)):
                continue
            instance = _attribute(name, known)
            if instance is None:
                unattributed.append(name)
                continue
            seen.setdefault(instance, []).append(name)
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
            entry["state"] = "executed"
        else:
            entry["state"] = state
        entry.update(fields)
        if instance_id not in self.document["task_order"]:
            self.document["task_order"].append(instance_id)
        return entry

    def pending(self, expected):
        """The tasks of `expected` that are not `executed`, in the selection's own order."""
        return [instance for instance in expected
                if (self.tasks.get(instance) or {}).get("state") != "executed"]

    def complete(self, expected):
        return not self.pending(expected)

    def save(self):
        directory = os.path.dirname(self.path)
        if directory:
            os.makedirs(directory, exist_ok=True)
        temporary = self.path + ".tmp"
        with open(temporary, "w", encoding="utf-8") as handle:
            json.dump(self.document, handle, indent=2, sort_keys=True)
            handle.write("\n")
        os.replace(temporary, self.path)
        return self.path

    def as_document(self):
        return json.loads(json.dumps(self.document, sort_keys=True))


def driver_command(cell, tasks_file, results_root, agent="claude",
                   runner="te_harness.swebench:make_runner", model="agent"):
    """The one command that runs this cell, with the modes the ticket requires spelled out.

    `--development` is #157's explicit mode: the matrix is still asked (`campaign=True`), the
    refusal is still announced with its own reason, and the rows are written under
    `<arm>--development` carrying `qualification=development`, so no official aggregate can
    hold them. `--benchmark-protocol` selects the historical no-plugin lane (#154) whose
    qualification this campaign is about.
    """
    return [sys.executable, os.path.join(_EXPERIMENTS, "scripts", "run_experiment.py"),
            "--arm", cell.arm,
            "--agent", agent,
            "--adapter", "swebench",
            "--repo", cell.repo,
            "--seed", str(cell.seed),
            "--tasks-file", tasks_file,
            "--results-root", results_root,
            "--runner", runner,
            "--model", model,
            "--benchmark-protocol", comparative.PROTOCOL,
            "--development"]


class DriverExecutor:
    """Run one cell's pending tasks through the driver, in the selection's own order.

    A partial cell is resumed by handing the driver a tasks file that holds exactly the
    pending tasks -- the driver has no per-task checkpoint of its own, and inventing one here
    would be a second resume mechanism beside the one the state already is. The cell's
    cross-task learning state is the driver's, under the cell root, and it is left alone: that
    is what "persistent across tasks" means.
    """

    def __init__(self, tasks, results_root, agent="claude",
                 runner="te_harness.swebench:make_runner", model="agent", echo=True):
        self.tasks = list(tasks)
        self.results_root = results_root
        self.agent = agent
        self.runner = runner
        self.model = model
        self.echo = echo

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
                                 runner=self.runner, model=self.model)
        if self.echo:
            print(f"[qualification] {cell.key}: {' '.join(command)}")
        completed = subprocess.run(command, capture_output=True, text=True)
        if completed.returncode != 0:
            raise PreflightRefusal(
                f"driver-failed: {cell.key} exited {completed.returncode}: "
                f"{(completed.stderr or completed.stdout).strip()[-800:]}",
                code="driver-failed")
        return completed


def run(selection, state_root, results_root, tasks_file=None, execute=None, probe=None,
        arms=None, seeds=None, repos=None, limit=0, agent="claude",
        runner="te_harness.swebench:make_runner", model="agent", echo=True):
    """Plan the campaign, preflight it, then resume every cell as far as it can go.

    Returns the run document. Nothing in it is estimated: a cell is `executed` only when the
    selection's every task in it is `executed`, and a cell that cannot be attempted carries
    the instance ids that stopped it.
    """
    chosen = cells(selection, arms=arms, repos=repos, seeds=seeds)
    if limit:
        chosen = chosen[:int(limit)]
    executor = execute if execute is not None else DriverExecutor(
        _read(tasks_file) if tasks_file else [], results_root,
        agent=agent, runner=runner, model=model, echo=echo)
    documents = []
    preflights = {}
    for cell in chosen:
        expected = selection.tasks_of(cell.repo)
        state = RunState.load(os.path.join(state_root, cell.arm,
                                           f"{cell.repo_tag}_s{cell.seed}.json"))
        state.document.setdefault("arm", cell.arm)
        state.document.setdefault("repo", cell.repo)
        state.document.setdefault("seed", cell.seed)
        state.document["task_order"] = list(expected)
        pending = state.pending(expected)
        cell_document = dict(cell.as_dict(), tasks=len(expected), pending=len(pending))
        if not pending:
            cell_document.update(verdict="executed", resumed="already complete")
            state.document["verdict"] = "executed"
            state.save()
            documents.append(cell_document)
            continue
        try:
            if pending == expected:
                preflight = image_preflight(selection, probe=probe, instances=pending)
                preflights[cell.key] = preflight.as_document()
            else:
                # A resumed cell keeps its first answer: the images it already used were
                # attested by the run that used them, and re-asking would let a corpus that
                # shrank look like a corpus that was never attempted.
                preflight = None
            if preflight is not None and preflight.missing:
                for instance in pending:
                    state.record(instance, "pending", reason="insufficient_evidence")
                state.document["verdict"] = "insufficient_evidence"
                state.save()
                cell_document.update(
                    verdict="insufficient_evidence",
                    reason=(f"{len(preflight.missing)} of {preflight.required} image(s) are not "
                            f"present locally; `docker run` would pull them silently, so the "
                            f"cell was not attempted"),
                    missing_images=preflight.missing_ids)
                documents.append(cell_document)
                continue
            executor(cell, pending)
            accounting = account_conversations(results_cell_dir(results_root, cell), pending,
                                               agent=agent)
            for instance in pending:
                state.record(instance, "executed",
                             conversations=accounting.per_task.get(instance),
                             base_commit=selection.base_commit(instance))
            problems = accounting.problems()
            if problems:
                for problem in problems:
                    instance = problem.get("instance_id")
                    if instance:
                        state.record(instance, "refused", reason=problem["code"],
                                     detail=problem["detail"])
            require_code_reset(state, selection)
            state.document["verdict"] = ("insufficient_evidence" if problems or accounting.missing
                                         else "executed")
            state.save()
            cell_document.update(verdict=state.document["verdict"],
                                 conversations=accounting.as_document())
            documents.append(cell_document)
        except PreflightRefusal as refusal:
            state.document["verdict"] = "insufficient_evidence"
            state.save()
            cell_document.update(verdict="insufficient_evidence",
                                 reason=str(refusal), code=refusal.code,
                                 missing_images=refusal.missing)
            documents.append(cell_document)
    return _document(selection, documents, preflights, state_root, results_root,
                     tasks_file, execute is None)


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


def _document(selection, documents, preflights, state_root, results_root, tasks_file,
              real):
    executed = [cell for cell in documents if cell.get("verdict") == "executed"]
    refused = [cell for cell in documents if cell.get("verdict") != "executed"]
    missing = sorted({instance for document in refused
                      for instance in (document.get("missing_images") or [])})
    # The scope of THIS run, counted from the cells it planned: 72 cells over the six repos is
    # the campaign's 3324 task-cells, and a narrower run reports its own smaller number rather
    # than the campaign's.
    task_cells = sum(document.get("tasks", 0) for document in documents)
    return {
        "schema": SCHEMA,
        "ticket": 159,
        "lane": comparative.PROTOCOL,
        "mode": "development",
        "campaign_qualified": False,
        "selection": selection.as_document(),
        "state_root": _display(state_root),
        "results_root": _display(results_root),
        "tasks_file": _display(tasks_file),
        "executor": "driver (te_harness.swebench)" if real else "injected",
        "cells": documents,
        # The preflight's own identity, once. Each cell already carries the instance ids that
        # stopped IT, so repeating those ids here would count a task twelve times for the
        # twelve cells it belongs to. The run's distinct answer is `missing_instance_ids`.
        "preflight": {
            "probe": (next(iter(preflights.values()), {}) or {}).get("probe", ""),
            "docker": (next(iter(preflights.values()), {}) or {}).get("docker", ""),
            "cells_preflighted": len(preflights),
            "required": len(selection.order),
            "present": len(set(selection.order) - set(missing)),
            "missing": len(set(missing)),
        },
        "totals": {
            "cells": len(documents),
            "cells_executed": len(executed),
            "cells_insufficient_evidence": len(refused),
            "task_cells": task_cells,
            "task_cells_executed": sum(document.get("tasks", 0) for document in executed),
            "tasks_without_local_image": len(missing),
        },
        "verdict": "executed" if not refused else "insufficient_evidence",
        "missing_instance_ids": missing,
        "note": ("a development run exercises the lane and is not a qualification: the four "
                 "arms with this runner are unqualified by design (experiments/qualification.json) "
                 "and every row here is marked qualification=development"),
    }


def render(document):
    """Byte-stable JSON, so a committed rendering can be diff-checked."""
    return json.dumps(document, indent=2, sort_keys=True) + "\n"


def write(path, document):
    directory = os.path.dirname(str(path))
    if directory:
        os.makedirs(directory, exist_ok=True)
    with open(str(path), "w", encoding="utf-8") as handle:
        handle.write(render(document))
    return path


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
    parser.add_argument("--agent", default="claude")
    parser.add_argument("--runner", default="te_harness.swebench:make_runner")
    parser.add_argument("--model", default="agent")
    parser.add_argument("--dry-run", action="store_true",
                        help="plan and preflight only: no driver, no container")
    parser.add_argument("--out", default="", help="write the run document here")
    parser.add_argument("--manifest", default=MANIFEST)
    parser.add_argument("--workload", default=WORKLOAD)
    args = parser.parse_args(argv)

    try:
        selection = load_selection(args.manifest, args.workload)
    except SelectionDrift as drift:
        print(f"{drift}", file=sys.stderr)
        return 1
    if args.dry_run:
        out = args.out or os.path.join(args.state_root or ".", "qualification-plan.json")
        document = run(selection, args.state_root, args.results_root,
                       arms=args.arm, seeds=args.seed, repos=args.repo,
                       limit=args.limit, agent=args.agent, runner=args.runner,
                       execute=lambda cell, pending: None)
        document["executor"] = "none (dry run: nothing was attempted)"
        document["dry_run"] = True
        write(out, document)
        print(render(document))
        return 0 if document["verdict"] == "executed" else 2
    if not (args.state_root and args.results_root and args.tasks_file):
        parser.error("--state-root, --results-root and --tasks-file are required to execute")
    document = run(selection, args.state_root, args.results_root, tasks_file=args.tasks_file,
                   arms=args.arm, seeds=args.seed, repos=args.repo, limit=args.limit,
                   agent=args.agent, runner=args.runner, model=args.model)
    if args.out:
        write(args.out, document)
    print(render(document))
    return 0 if document["verdict"] == "executed" else 2


if __name__ == "__main__":
    sys.exit(main())
