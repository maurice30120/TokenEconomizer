"""The five-arm Vibe benchmark model (#284): arms, roles, cells and series, stated once.

Spec #284 puts the TE benchmark on a Vibe-only lane with FIVE arms, where the historical
#133/#136 comparison ran four. The five arms are letters, not registry names, because the
benchmark they name is a different measurement from the four-arm Code Memory comparison:

* **A** -- agent seul, baseline. Vibe in the historical Docker harness, no plugin, no mechanism.
* **B** -- TokenEconomizer **Microsoft** at the pinned upstream SHA. The true Microsoft witness;
  it runs the upstream code, not the fork, so its provenance is a different SHA from C/D/E.
* **C** -- fork Micro-skills alone, `inject-only`. The fork's injection layer and nothing else.
* **D** -- fork Code Memory alone, `knowledge-only`. The fork's Code Memory and no injection.
* **E** -- fork Micro-skills and Code Memory together, `knowledge-microskills`.

Arm B is the one arm with no counterpart in the historical four: the historical comparison ran
the fork's four configurations and had no Microsoft witness. #284 adds B without rewriting the
historical proofs, which is why the five arms are letters -- a letter is a role in THIS
benchmark, not a rename of a registry arm, and ``ARM_REGISTRY_MAP`` states which registry arm
each letter's fork configuration corresponds to (B maps to none: Microsoft upstream is not in
this checkout's registry).

**The workload is #136's freeze, unchanged.** The 277 tasks, their order, the six repositories,
the base commits and the seeds 0/1/2 are #136's candidate manifest; #284 changes the arms, not
the tasks. ``CAMPAIGN_CELLS`` and ``CAMPAIGN_SERIES`` are derived, never restated: a plan that
declares a cell count the arithmetic contradicts is refused, not trusted.

**This module imports the standard library only.** It opens no socket, reads no ledger and
asks no clock. Every constant here is data a plan document can be checked against offline, and
the test suite pins the letters against the spec table and the arithmetic against the manifest.
"""

import os

__all__ = [
    "VIBE_ARMS", "ARM_ROLES", "ARM_REGISTRY_MAP", "ARM_PROVENANCE",
    "MICROSOFT_ARM", "FORK_ARMS", "BASELINE_ARM",
    "CAMPAIGN_TASKS", "CAMPAIGN_REPOS", "CAMPAIGN_SEEDS", "PILOT_SEEDS",
    "CAMPAIGN_CELLS", "CAMPAIGN_SERIES", "CONVERSATIONS_PER_TASK",
    "WORKLOAD_MANIFEST", "FORBIDDEN_ARMS",
    "cell_count", "series_count", "cells", "series_key", "cell_key",
    "arm_role", "arm_provenance", "is_fork_arm", "require_known_arm",
    "VibeArmRefusal",
]

# The five arms of #284, in comparison order. Letters, not registry names: see the module
# docstring. A plan whose scope.arms is not exactly this tuple, in this order, describes a
# different measurement and is refused.
VIBE_ARMS = ("A", "B", "C", "D", "E")

# What each arm IS, in one line a reader can check against the spec table. These are roles,
# not configurations: the configuration of each arm is pinned in the plan's versions block.
ARM_ROLES = {
    "A": "agent seul, baseline (Vibe, harnais historique Docker, sans plugin)",
    "B": "TokenEconomizer Microsoft au SHA amont épinglé (témoin Microsoft)",
    "C": "fork Micro-skills seules, inject-only",
    "D": "fork Code Memory seule, knowledge-only",
    "E": "fork Micro-skills et Code Memory, knowledge-microskills",
}

# Which arm of the historical four-arm registry each Vibe letter's FORK configuration
# corresponds to. B maps to None: Microsoft upstream is not in this checkout's registry, and
# pretending otherwise is exactly the substitution #284 refuses. A maps to "baseline" because
# the baseline arm is the same agent-seul configuration in both benchmarks.
ARM_REGISTRY_MAP = {
    "A": "baseline",
    "B": None,
    "C": "inject-only",
    "D": "code-memory-only",
    "E": "code-memory-microskills",
}

# Where each arm's code comes from. B is the Microsoft witness: its provenance is the pinned
# UPSTREAM SHA, and every other arm's provenance is the pinned FORK SHA. A plan that loads the
# fork's SHA for B, or the upstream SHA for C/D/E, has substituted one arm for another.
MICROSOFT_ARM = "B"
FORK_ARMS = ("C", "D", "E")
BASELINE_ARM = "A"
ARM_PROVENANCE = {
    "A": "fork",         # baseline runs the fork's harness with no mechanism active
    "B": "microsoft",    # the Microsoft witness runs the upstream SHA
    "C": "fork",
    "D": "fork",
    "E": "fork",
}

# Arms that may never appear in a #284 plan. Pi is out of scope by the spec's own Out of Scope
# section; a plan that names it describes a different benchmark.
FORBIDDEN_ARMS = ("Pi", "pi", "PI")

# --- the workload: #136's freeze, unchanged ------------------------------------------------
# 277 tasks across six repositories, seeds 0/1/2. These are #136's candidate manifest values;
# #284 changes the arms, not the tasks. The manifest path is stated so a plan can name it and a
# checker can open it -- but this module never opens it: the correspondence check lives in the
# plan validator, which reads the manifest the plan names.
CAMPAIGN_TASKS = 277
CAMPAIGN_REPOS = 6
CAMPAIGN_SEEDS = (0, 1, 2)
PILOT_SEEDS = (0,)
CONVERSATIONS_PER_TASK = 1

_HERE = os.path.dirname(os.path.abspath(__file__))
_REPO = os.path.dirname(os.path.dirname(_HERE))
WORKLOAD_MANIFEST = os.path.join(
    _REPO, "docs", "benchmark", "swebench-cl-136", "candidate-manifest.json")

# Derived, never restated: 277 tasks x 5 arms x 3 seeds = 4155 cells; 6 repos x 5 arms x 3 seeds
# = 90 series. A plan that declares a different count is refused by arithmetic, not by trust.
CAMPAIGN_CELLS = CAMPAIGN_TASKS * len(VIBE_ARMS) * len(CAMPAIGN_SEEDS)
CAMPAIGN_SERIES = CAMPAIGN_REPOS * len(VIBE_ARMS) * len(CAMPAIGN_SEEDS)


class VibeArmRefusal(ValueError):
    """An arm name this benchmark does not know, and the reason has a stable name."""

    def __init__(self, message, code="unknown-arm"):
        super().__init__(message)
        self.code = code

    def as_dict(self):
        return {"code": self.code, "message": str(self)}


def require_known_arm(arm):
    """The arm, or a refusal: #284 compares exactly A through E and nothing else."""
    name = str(arm or "")
    if name in FORBIDDEN_ARMS:
        raise VibeArmRefusal(
            f"forbidden-arm: {name!r} is out of scope for #284 (Out of Scope: Pi, autres "
            f"agents). The five arms are {', '.join(VIBE_ARMS)}.",
            code="forbidden-arm")
    if name not in VIBE_ARMS:
        raise VibeArmRefusal(
            f"unknown-arm: {name!r} is not one of the five Vibe arms "
            f"({', '.join(VIBE_ARMS)}).",
            code="unknown-arm")
    return name


def arm_role(arm):
    """The one-line role of `arm`, or a refusal for an arm this benchmark does not know."""
    return ARM_ROLES[require_known_arm(arm)]


def arm_provenance(arm):
    """Where `arm`'s code comes from: "microsoft" for B, "fork" for every other arm."""
    return ARM_PROVENANCE[require_known_arm(arm)]


def is_fork_arm(arm):
    """True when `arm` runs the fork's SHA (A, C, D, E); False for the Microsoft witness B."""
    return arm_provenance(arm) == "fork"


def cell_count(tasks, arms=VIBE_ARMS, seeds=CAMPAIGN_SEEDS):
    """The number of cells `tasks` x `arms` x `seeds` implies. Derived, never restated."""
    return tasks * len(tuple(arms)) * len(tuple(seeds))


def series_count(repos, arms=VIBE_ARMS, seeds=CAMPAIGN_SEEDS):
    """The number of series `repos` x `arms` x `seeds` implies. Derived, never restated."""
    return repos * len(tuple(arms)) * len(tuple(seeds))


def cell_key(arm, repository, instance_id, seed):
    """The identity of one cell: (arm, repository, instance_id, seed).

    A cell is one task of one repository, run under one arm at one seed. The instance_id is
    part of the identity because two tasks of one repository are two cells, not one.
    """
    return (require_known_arm(arm), str(repository), str(instance_id), int(seed))


def series_key(arm, repository, seed):
    """The identity of one series: (arm, repository, seed).

    A series is one repository's ordered task stream under one arm at one seed, sharing the
    learning accumulated within that run (GLOSSARY: Benchmark Series).
    """
    return (require_known_arm(arm), str(repository), int(seed))


def cells(repositories_tasks, arms=VIBE_ARMS, seeds=CAMPAIGN_SEEDS):
    """Every cell of the campaign, in execution order: seed-major, then repository, then arm,
    then the repository's tasks in their frozen order.

    `repositories_tasks` is an ordered mapping of repository name to its ordered task id list --
    exactly the shape of #136's candidate manifest `sequences`. The order here is the order a
    launcher walks and a plan declares; a plan whose `scope.order` disagrees is refused.
    """
    out = []
    for seed in seeds:
        for repository, task_ids in repositories_tasks:
            for arm in arms:
                for instance_id in task_ids:
                    out.append(cell_key(arm, repository, instance_id, seed))
    return tuple(out)
