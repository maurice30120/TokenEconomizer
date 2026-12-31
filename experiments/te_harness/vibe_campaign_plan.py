"""The Vibe five-arm pre-execution plan (#284/#286): no paid model call without a plan that
authorizes it, on the five-arm Vibe benchmark.

#286 makes the existing plan-controller pattern accept a VERSIONED, OFFLINE-VERIFIABLE Vibe
plan for the pilot and the full campaign of #133. The historical four-arm controller
(`te_harness/campaign_plan.py`, #151/#157) is untouched: its manifests and attestations stay
valid, and this module is a separate plan kind with its own schema, its own document path and
its own verdict vocabulary. What it shares is the pattern -- a document is read, a verdict is
returned, and only `approved` authorizes spend.

The five arms are A through E (see `te_harness/vibe_arms.py` for the model). The workload is
#136's freeze: 277 tasks, six repositories, seeds 0/1/2, base commits and ranks unchanged.
The campaign is 277 x 5 x 3 = 4155 cells in 6 x 5 x 3 = 90 series; the pilot is one full
repository at seed 0. Both counts are derived by `vibe_arms`, never restated here.

What this module checks, beyond the #151 field-presence and cap rules it mirrors:

* **the arm set is exactly A..E, in order** -- a plan covering four arms, or five in another
  order, or five with Pi among them, describes a different measurement (`scope-not-five-arms`,
  `forbidden-arm`);
* **B is the Microsoft witness and is not substituted** -- the plan pins two SHAs (Microsoft
  upstream and fork), and B's provenance must be the Microsoft SHA while C/D/E's is the fork
  SHA. A plan that loads the fork for B has relabeled C as B (`arm-substitution`);
* **the workload correspondence holds** -- the plan names #136's manifest, and the task count,
  repository count, seeds and per-repository task ids match it exactly (`workload-mismatch`);
* **the cell set is complete and unique** -- no omission, no duplicate, no permutation of the
  frozen order (`scope-order-mismatch`, `cell-duplicate`, `cell-omission`);
* **every version is pinned and the accord is fresh** -- a version that drifted since the
  accord froze, or an accord that postdates the first observation, authorizes nothing
  (`version-drift`, `accord-expired`);
* **the grading profile is named** -- `official` or `derived` (ADR-0007), never a silent
  promotion of the development mode (`grading-profile-unnamed`).

**The judgement is offline, and that is the point.** This module imports the standard library
only, opens no socket and reads no ledger; it never asks the clock for the date -- the only
instants it compares are the ones the document itself provides. Fixtures in the test suite
demonstrate every refusal without a dollar spent.

    PYTHONPATH=experiments:. python -m te_harness.vibe_campaign_plan \\
        docs/benchmark/campaign-plan-284/plan.json

Exit 0 when the plan is `approved`, 1 for anything that authorizes nothing, 2 for a document
that cannot be read as a plan at all.
"""

import argparse
import datetime
import json
import math
import os
import re
import sys

from . import vibe_arms

__all__ = [
    "TICKET", "SCHEMA", "PLAN_PATH", "VIBE_ARMS", "CONVERSATIONS_PER_TASK",
    "PILOT_SEEDS", "CAMPAIGN_SEEDS",
    "INCOMPLETE", "INCONSISTENT", "APPROVED", "REFUSED", "VERDICTS", "PRECEDENCE",
    "AUTHORIZING", "MISSING", "Field", "Check", "Finding", "Verdict", "MalformedPlan",
    "PlanRefused", "FIELDS", "CHECKS", "grouped", "read", "vacancy", "is_set", "assess",
    "verdict_of", "load", "conforms", "require", "render", "main",
    "GRADING_PROFILES", "OFFICIAL_PROFILE", "DERIVED_PROFILE",
    "load_workload_manifest", "workload_tasks", "workload_repositories",
]

TICKET = 286
SCHEMA = 1

_HERE = os.path.dirname(os.path.abspath(__file__))
_REPO = os.path.dirname(os.path.dirname(_HERE))
PLAN_PATH = os.path.join(_REPO, "docs", "benchmark", "campaign-plan-284", "plan.json")

# Re-exported so a caller can ask this module alone what the five arms are; the definition
# lives in vibe_arms and a test pins the two together.
VIBE_ARMS = vibe_arms.VIBE_ARMS
CONVERSATIONS_PER_TASK = vibe_arms.CONVERSATIONS_PER_TASK
PILOT_SEEDS = vibe_arms.PILOT_SEEDS
CAMPAIGN_SEEDS = vibe_arms.CAMPAIGN_SEEDS

# The four names a verdict can take. Same vocabulary as campaign_plan: a reader who knows one
# controller knows the other.
INCOMPLETE = "incomplete"
INCONSISTENT = "inconsistent"
APPROVED = "approved"
REFUSED = "refused"
VERDICTS = (INCOMPLETE, INCONSISTENT, APPROVED, REFUSED)
AUTHORIZING = (APPROVED,)
PRECEDENCE = (REFUSED, INCONSISTENT, INCOMPLETE)

MISSING = object()

# The grading profiles ADR-0007 distinguishes. The official profile is the reference; the
# derived profile is a separately-identified correction for one instance (django__django-7530)
# and its success alone never qualifies the official profile. A plan must name which one it
# runs; a plan that promotes the derived profile to "official" is refused.
OFFICIAL_PROFILE = "official"
DERIVED_PROFILE = "derived"
GRADING_PROFILES = (OFFICIAL_PROFILE, DERIVED_PROFILE)

# A git SHA: 40 lowercase hex characters. Both the Microsoft upstream SHA and the fork SHA
# must be pinned to this shape -- a branch name or a short SHA is not a pin.
_SHA = re.compile(r"^[0-9a-f]{40}$")

# What counts as "still a placeholder". Same closed list as campaign_plan: a plan cannot be
# approved by writing a word the checker happens to like.
PLACEHOLDER = re.compile(
    r"^(?:tbd|t\.b\.d\.?|todo|fixme|xxx+|placeholder|changeme|change me|pending|"
    r"à déterminer|a determiner|to be determined|to determine|n/a|na|none|null|nil|unknown|"
    r"-+|\.{3,}|\?+)$",
    re.IGNORECASE,
)
TEMPLATE = re.compile(r"^(?:<[^<>]*>|\$\{[^{}]*\}|\{\{[^{}]*\}\})$")


class MalformedPlan(ValueError):
    """The document cannot be read as a plan at all -- a missing file, no JSON, no schema."""


class PlanRefused(RuntimeError):
    """An execution may not start on this plan, and the reason has a stable name.

    `code` is `plan-malformed`, `plan-<verdict>` or `plan-scope-mismatch` -- the last being
    #157's second question, carried over: the document may be approved and still not be the
    plan of the execution asked for.
    """

    def __init__(self, message, code="plan-refused", verdict=None):
        super().__init__(message)
        self.code = code
        self.verdict = verdict

    def as_dict(self):
        return {"code": self.code, "message": str(self),
                "verdict": (self.verdict.verdict if self.verdict else "")}


class Field:
    """One required value, and what its absence means. Same contract as campaign_plan.Field."""

    __slots__ = ("path", "label", "vacant", "code", "group")

    def __init__(self, path, label, vacant=INCOMPLETE, code="", group=""):
        self.path = path
        self.label = label
        self.vacant = vacant
        self.code = code or "missing-" + path.replace(".", "-")
        self.group = group

    def __repr__(self):
        return f"<Field {self.path} vacant={self.vacant} code={self.code}>"


def grouped(group):
    """The paths of every field declared in `group`, in declaration order."""
    return tuple(field.path for field in FIELDS if field.group == group)


class Check:
    """One rule that reads the document, and the verdict it produces when it fires."""

    __slots__ = ("code", "verdict", "where", "rule")

    def __init__(self, code, verdict, where, rule):
        self.code = code
        self.verdict = verdict
        self.where = where
        self.rule = rule

    def __repr__(self):
        return f"<Check {self.code} ({self.verdict})>"


class Finding:
    """One reason, with the verdict it argues for and the field it is about."""

    __slots__ = ("verdict", "code", "where", "reason")

    def __init__(self, verdict, code, where, reason):
        self.verdict = verdict
        self.code = code
        self.where = where
        self.reason = reason

    def as_dict(self):
        return {"verdict": self.verdict, "code": self.code, "where": self.where,
                "reason": self.reason}

    def __repr__(self):
        return f"<Finding {self.verdict} {self.code} {self.where}>"


class Verdict:
    """The answer, as a name plus the findings that produced it. Never a boolean."""

    __slots__ = ("verdict", "findings")

    def __init__(self, verdict, findings=()):
        if verdict not in VERDICTS:
            raise ValueError(f"{verdict!r} is not one of {VERDICTS}")
        self.verdict = verdict
        self.findings = tuple(findings)

    @property
    def reasons(self):
        return tuple(f"{finding.code} {finding.where}: {finding.reason}"
                     for finding in self.findings)

    def as_dict(self):
        return {"verdict": self.verdict,
                "findings": [finding.as_dict() for finding in self.findings]}

    def __repr__(self):
        return f"<Verdict {self.verdict} ({len(self.findings)} finding(s))>"


# --- reading a value, and deciding whether it is a value at all ---------------------------

def read(document, path):
    """The value at a dotted `path`, or `MISSING` when the document does not carry it."""
    node = document
    for part in path.split("."):
        if not isinstance(node, dict) or part not in node:
            return MISSING
        node = node[part]
    return node


def _text(value):
    """A value as one comparable string: lists joined, mappings as their keys and values."""
    if isinstance(value, str):
        return value
    if isinstance(value, (list, tuple)):
        return " ".join(_text(item) for item in value)
    if isinstance(value, dict):
        return " ".join(f"{key} {_text(item)}" for key, item in value.items())
    return str(value)


def vacancy(value):
    """Why a value is not recorded, or `None` when it is. Same contract as campaign_plan."""
    if value is MISSING:
        return "absent"
    if value is None:
        return "null"
    if isinstance(value, bool):
        return None
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return "blank"
        if PLACEHOLDER.match(text):
            return f"a placeholder ({text!r})"
        if TEMPLATE.match(text):
            return f"a placeholder ({text!r})"
        return None
    if isinstance(value, dict):
        if not value:
            return "empty"
        if all(vacancy(item) for item in value.values()):
            return "empty (every entry is unset)"
        return None
    if isinstance(value, (list, tuple, set, frozenset)):
        if not value:
            return "empty"
        if all(vacancy(item) for item in value):
            return "empty (every entry is unset)"
        return None
    return None


def is_set(value):
    """True when the value is recorded -- `vacancy()` with the reason dropped."""
    return vacancy(value) is None


# --- the schema: one declaration of the required values ----------------------------------

FIELDS = (
    Field("_status", "the status this document declares"),

    # The plan kind: this schema reads exactly one benchmark, the five-arm Vibe comparison.
    Field("benchmark", "the benchmark this plan governs (must name the five-arm Vibe benchmark)"),

    # The pilot repository: one full repository at seed 0 (#160 owns the effective choice; the
    # plan names it so the controller can check the execution against it).
    Field("pilot.repository", "the pilot repository (owner/name)"),

    # The workload freeze: #136's candidate manifest, unchanged. The plan names the manifest
    # and the counts it implies; the correspondence check opens the manifest and compares.
    Field("workload.manifest", "the #136 workload manifest path", group="workload"),
    Field("workload.total_tasks", "the frozen task count (277)", group="workload"),
    Field("workload.repositories", "the frozen repository count (6)", group="workload"),

    # The two SHAs. B runs the Microsoft upstream SHA; A/C/D/E run the fork SHA. Both must be
    # pinned to 40 hex characters -- a branch name is not a pin.
    Field("versions.microsoft_sha", "the pinned Microsoft upstream SHA", group="version"),
    Field("versions.fork_sha", "the pinned fork SHA", group="version"),
    Field("versions.vibe", "the Vibe CLI version", group="version"),
    Field("versions.model", "the model revision", group="version"),
    Field("versions.provider", "the effective provider", group="version"),
    Field("versions.image_digests", "the image digests", group="version"),

    # The effective agent: which provider and model actually answer.
    Field("effective.provider", "the effective provider"),
    Field("effective.model", "the effective model"),

    # What one call is and what one attempt is.
    Field("parameters.generation", "the generation parameters"),
    Field("parameters.attempt", "the attempt parameters"),

    # The predefined analysis: two thresholds, the method, and the freeze date -- before the
    # first real call, never after.
    Field("analysis.resolution_margin", "the acceptable resolution-degradation margin",
          group="threshold"),
    Field("analysis.avoided_work_gain", "the avoided-work gain sought", group="threshold"),
    Field("analysis.method", "the analysis method"),
    Field("analysis.frozen_at", "the date the thresholds and the method were frozen"),

    # The grading profile: official or derived (ADR-0007), named explicitly.
    Field("grading.profile", "the grading profile (official or derived)"),

    # The cap. Absent, zero or negative is a refusal.
    Field("cap.amount_usd", "the consumption cap, in USD", REFUSED, "no-cap"),

    # The estimate (#157): what the execution costs and what it covers.
    Field("estimate.task_runs", "the number of task-runs the execution pays for"),
    Field("estimate.usd", "the estimated consumption, in USD"),

    # The stop and resume conditions.
    Field("stop.conditions", "the stop conditions"),
    Field("resume.condition", "the resume condition", REFUSED, "no-resume-condition"),

    # The accord: the maintainer's explicit, dated authorization, linked to this plan by
    # fingerprint. An accord that postdates the first observation is expired.
    Field("accord.reference", "the maintainer accord reference"),
    Field("accord.frozen_at", "the date the accord was frozen"),
    Field("accord.plan_sha256", "the SHA-256 of the plan this accord authorizes"),

    # The reference control: the existing digest and prompt, byte-identical.
    Field("reference_control.description", "what the reference control holds constant",
          REFUSED, "no-reference-control"),
    Field("reference_control.digest_unchanged", "the reference digest is unchanged",
          REFUSED, "no-reference-control"),
    Field("reference_control.prompt_unchanged", "the reference prompt is unchanged",
          REFUSED, "no-reference-control"),

    # The scope is executable data: the five arms in order, the seeds, the conversation rule,
    # and the frozen order the launchers walk.
    Field("scope.arms", "the arms the plan covers, in frozen order"),
    Field("scope.seeds", "the seeds the plan covers"),
    Field("scope.conversations_per_task", "the conversations one task is allowed"),
    Field("scope.order", "the frozen execution order, one cell per arm, repository, task, seed"),
)


# --- the workload correspondence: read #136's manifest and compare -------------------------

def load_workload_manifest(path=None):
    """The #136 candidate manifest, or `MalformedPlan` when it cannot be read.

    The manifest is the freeze #284 attaches to without changing: 277 tasks, six repositories,
    seeds 0/1/2. A plan that names a manifest this checker cannot read authorizes nothing.
    """
    path = path or vibe_arms.WORKLOAD_MANIFEST
    try:
        with open(path, encoding="utf-8") as stream:
            document = json.load(stream)
    except OSError as error:
        raise MalformedPlan(f"{path}: {error}") from error
    except json.JSONDecodeError as error:
        raise MalformedPlan(f"{path}: not JSON ({error})") from error
    if not isinstance(document, dict) or "sequences" not in document:
        raise MalformedPlan(f"{path}: not a #136 workload manifest (no 'sequences')")
    return document


def workload_repositories(manifest):
    """The ordered (repository, [instance_id, ...]) pairs of a #136 manifest."""
    return tuple(
        (str(seq["repo"]), tuple(str(task["instance_id"]) for task in seq["tasks"]))
        for seq in manifest["sequences"]
    )


def workload_tasks(manifest):
    """The total task count of a #136 manifest, summed over its sequences."""
    return sum(len(tasks) for _repo, tasks in workload_repositories(manifest))


# --- the rules that read more than one field ---------------------------------------------

def _instant(text):
    """A naive UTC instant from an ISO-8601 date or datetime, or `None`. No clock is asked."""
    text = str(text).strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        moment = datetime.datetime.fromisoformat(
            text if "T" in text or " " in text else text + "T00:00:00")
    except ValueError:
        return None
    if moment.tzinfo is not None:
        moment = moment.astimezone(datetime.timezone.utc).replace(tzinfo=None)
    return moment


def _mentions(text, value):
    """True when `text` names `value` verbatim, ignoring case and surrounding blanks."""
    wanted = " ".join(_text(value).split()).lower()
    return len(wanted) >= 3 and wanted in " ".join(text.split()).lower()


def _cap_not_positive(document, findings):
    """A recorded cap must be a number of dollars strictly above zero."""
    value = read(document, "cap.amount_usd")
    if vacancy(value):
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return (f"cap.amount_usd must be a number of US dollars, not "
                f"{type(value).__name__} {value!r}")
    if value <= 0 or (isinstance(value, float) and not math.isfinite(value)):
        return f"cap.amount_usd must be finite and strictly positive, not {value!r}"
    return None


def _positive_money(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False, f"a number of US dollars, not {type(value).__name__} {value!r}"
    if value <= 0 or (isinstance(value, float) and not math.isfinite(value)):
        return False, f"finite and strictly positive, not {value!r}"
    return True, ""


def _estimate_not_positive(document, findings):
    runs, dollars = read(document, "estimate.task_runs"), read(document, "estimate.usd")
    if not vacancy(runs):
        if isinstance(runs, bool) or not isinstance(runs, int) or runs <= 0:
            return (f"estimate.task_runs must be a whole number of task-runs above zero, not "
                    f"{type(runs).__name__} {runs!r}")
    if vacancy(dollars):
        return None
    ok, why = _positive_money(dollars)
    if not ok:
        return f"estimate.usd must be {why}"
    return None


def _benchmark_not_vibe(document, findings):
    """The plan must name the five-arm Vibe benchmark, not the historical four-arm one."""
    value = read(document, "benchmark")
    if vacancy(value):
        return None
    text = _text(value).strip().lower()
    if text in ("vibe-five-arm", "vibe-5-arm", "five-arm-vibe", "#284", "284",
                "vibe", "vibe-five-arms"):
        return None
    return (f"benchmark is {_text(value)!r}, and this controller reads exactly one benchmark: "
            f"the five-arm Vibe comparison of #284. The historical four-arm plan belongs to "
            f"te_harness/campaign_plan.py (#151).")


def _scope_arms(document):
    value = read(document, "scope.arms")
    if vacancy(value) or not isinstance(value, (list, tuple)):
        return None
    return tuple(str(arm) for arm in value)


def _scope_not_five_arms(document, findings):
    """The comparison is five arms A..E in order, or it is not the comparison (#284)."""
    arms = _scope_arms(document)
    if arms is None or arms == VIBE_ARMS:
        return None
    return (f"scope.arms is {list(arms)}, and the Vibe benchmark is the five arms "
            f"{list(VIBE_ARMS)} in that order: a plan covering another set, or the same set "
            f"in another order, describes a different measurement")


def _forbidden_arm_present(document, findings):
    """Pi and every other out-of-scope arm refuse the plan by name."""
    arms = _scope_arms(document)
    if arms is None:
        return None
    for arm in arms:
        if arm in vibe_arms.FORBIDDEN_ARMS:
            return (f"scope.arms names {arm!r}, which #284 puts out of scope (Pi, autres "
                    f"agents). The five arms are {list(VIBE_ARMS)}.")
    return None


def _scope_seeds(document):
    value = read(document, "scope.seeds")
    if vacancy(value) or not isinstance(value, (list, tuple)):
        return None
    return tuple(value)


def _scope_not_valid_seeds(document, findings):
    """The pilot is seed 0; the campaign is seeds 0/1/2. Any other set is a different plan."""
    seeds = _scope_seeds(document)
    if seeds is None:
        return None
    if seeds == tuple(PILOT_SEEDS) or seeds == tuple(CAMPAIGN_SEEDS):
        return None
    return (f"scope.seeds is {list(seeds)}: the pilot is seed {list(PILOT_SEEDS)} and the "
            f"campaign is seeds {list(CAMPAIGN_SEEDS)}. Any other set describes a different "
            f"execution.")


def _scope_not_one_conversation(document, findings):
    """#154: one task executed is one finished conversation, and a retry is a second one."""
    value = read(document, "scope.conversations_per_task")
    if vacancy(value):
        return None
    if isinstance(value, bool) or value != CONVERSATIONS_PER_TASK:
        return (f"scope.conversations_per_task is {value!r} and the protocol of #154 runs "
                f"{CONVERSATIONS_PER_TASK} conversation per task, without retry")
    return None


def _sha_not_pinned(document, findings):
    """Both SHAs must be pinned to 40 hex characters: a branch name is not a pin."""
    for path in ("versions.microsoft_sha", "versions.fork_sha"):
        value = read(document, path)
        if vacancy(value):
            continue
        text = _text(value).strip()
        if not _SHA.match(text):
            return (f"{path} is {text!r}, not a 40-character lowercase hex SHA: a branch name "
                    f"or short SHA is not a pin, and #284 refuses silent drift")
    return None


def _arm_substitution(document, findings):
    """B must run the Microsoft SHA; C/D/E must run the fork SHA. No relabeling.

    The plan declares each arm's provenance explicitly (`arms.<letter>.provenance` and
    `arms.<letter>.sha`). A plan that loads the fork SHA for B has substituted C for B -- the
    one substitution #284 names -- and a plan that loads the Microsoft SHA for a fork arm has
    done the reverse.
    """
    microsoft_sha = read(document, "versions.microsoft_sha")
    fork_sha = read(document, "versions.fork_sha")
    if vacancy(microsoft_sha) or vacancy(fork_sha):
        return None
    microsoft_sha, fork_sha = _text(microsoft_sha).strip(), _text(fork_sha).strip()
    if microsoft_sha == fork_sha:
        return ("versions.microsoft_sha and versions.fork_sha are the same SHA: B is the "
                "Microsoft witness and must run the upstream SHA, distinct from the fork "
                "SHA that C/D/E run")
    arms_block = read(document, "arms")
    if vacancy(arms_block) or not isinstance(arms_block, dict):
        return None
    for arm in VIBE_ARMS:
        entry = arms_block.get(arm)
        if not isinstance(entry, dict):
            continue
        provenance = str(entry.get("provenance", "")).strip().lower()
        sha = str(entry.get("sha", "")).strip()
        expected = vibe_arms.ARM_PROVENANCE[arm]
        if provenance and provenance != expected:
            return (f"arms.{arm}.provenance is {provenance!r}, and arm {arm} runs the "
                    f"{expected} SHA ({vibe_arms.ARM_ROLES[arm]}): a different provenance is "
                    f"a substitution")
        if sha:
            wanted = microsoft_sha if expected == "microsoft" else fork_sha
            if sha != wanted:
                return (f"arms.{arm}.sha is {sha!r}, and arm {arm} must run the {expected} "
                        f"SHA {wanted!r}: loading a different SHA substitutes one arm for "
                        f"another")
    return None


def _workload_mismatch(document, findings):
    """The plan's workload declaration must match #136's manifest exactly.

    The manifest is opened read-only and compared: task count, repository count, seeds. A plan
    that declares a different workload than the freeze it names is refused, not trusted.
    """
    manifest_path = read(document, "workload.manifest")
    if vacancy(manifest_path):
        return None
    try:
        manifest = load_workload_manifest(_text(manifest_path))
    except MalformedPlan as error:
        return f"workload.manifest cannot be read: {error}"
    declared_tasks = read(document, "workload.total_tasks")
    if not vacancy(declared_tasks):
        actual = workload_tasks(manifest)
        if declared_tasks != actual:
            return (f"workload.total_tasks is {declared_tasks!r}, and the manifest at "
                    f"{_text(manifest_path)} holds {actual}: #284 attaches to #136's freeze "
                    f"without changing the tasks")
    declared_repos = read(document, "workload.repositories")
    if not vacancy(declared_repos):
        actual = len(manifest["sequences"])
        if declared_repos != actual:
            return (f"workload.repositories is {declared_repos!r}, and the manifest holds "
                    f"{actual}: the repository set is #136's, unchanged")
    declared_seeds = read(document, "workload.seeds")
    manifest_seeds = tuple(manifest.get("seeds", ()))
    if not vacancy(declared_seeds) and tuple(declared_seeds) != manifest_seeds:
        return (f"workload.seeds is {list(declared_seeds)}, and the manifest freezes "
                f"{list(manifest_seeds)}")
    return None


def _declared_cells(document):
    """The cells the document's own declarations imply, in execution order.

    Seed-major, then repository, then arm, then the repository's tasks in frozen order -- the
    order `vibe_arms.cells()` produces, so the frozen order a launcher compares against is the
    order the plan declares rather than a second one this module invents.

    Returns `None` when the declarations cannot imply a cell set: a scope whose arms are not
    the five known arms is already refused by `scope-not-five-arms` or `forbidden-arm`, and a
    pilot whose repository is unnamed cannot scope its cells -- the gap is reported by the
    field itself, and this check stays silent rather than reporting a comparison it cannot
    make.
    """
    arms, seeds = _scope_arms(document), _scope_seeds(document)
    manifest_path = read(document, "workload.manifest")
    if arms is None or seeds is None or vacancy(manifest_path):
        return None
    if any(arm not in vibe_arms.VIBE_ARMS for arm in arms):
        return None                       # the arm-set checks name the refusal already
    try:
        manifest = load_workload_manifest(_text(manifest_path))
    except MalformedPlan:
        return None
    repos = workload_repositories(manifest)
    pilot = read(document, "pilot.repository")
    if seeds == tuple(PILOT_SEEDS):
        if not is_set(pilot):
            return None                   # no pilot named: the field's own gap says so
        repos = tuple((repo, tasks) for repo, tasks in repos if repo == _text(pilot))
    return vibe_arms.cells(repos, arms=arms, seeds=seeds)


def _render_cells(cells):
    return ", ".join(f"{arm}/{repo}/{iid}/s{seed}" for arm, repo, iid, seed in cells) or "empty"


def _scope_order_mismatch(document, findings):
    """The frozen order is executable data: it must name the declared cells, in that order."""
    order = read(document, "scope.order")
    if vacancy(order):
        return None
    expected = _declared_cells(document)
    if expected is None:
        return None                       # the declarations already refused; stay silent
    if not isinstance(order, (list, tuple)):
        return f"scope.order must be a list of cells, not {type(order).__name__}"
    found = []
    for entry in order:
        if not isinstance(entry, dict):
            return (f"scope.order carries {entry!r}, and one cell is "
                    f"{{arm, repository, instance_id, seed}}")
        try:
            found.append((str(entry.get("arm", "")), str(entry.get("repository", "")),
                          str(entry.get("instance_id", "")), int(entry.get("seed"))))
        except (TypeError, ValueError):
            return f"scope.order carries a cell with an unreadable seed: {entry!r}"
    found = tuple(found)
    if found == expected:
        return None
    counts = {}
    for cell in found:
        counts[cell] = counts.get(cell, 0) + 1
    duplicates = sorted(cell for cell, n in counts.items() if n > 1)
    if duplicates:
        return (f"scope.order carries duplicate cells {_render_cells(duplicates)}: every cell "
                f"of the campaign is unique")
    found_set, expected_set = set(found), set(expected)
    missing = sorted(expected_set - found_set)
    if missing:
        return (f"scope.order omits {len(missing)} cell(s), starting with "
                f"{_render_cells(missing[:3])}: the frozen order executes every declared cell")
    extra = sorted(found_set - expected_set)
    if extra:
        return (f"scope.order names {len(extra)} cell(s) the scope does not declare, starting "
                f"with {_render_cells(extra[:3])}")
    return (f"scope.order names the right cells in a different order: the frozen order is "
            f"seed-major, then repository, then arm, then the repository's tasks in their "
            f"#136 order")


def _threshold_without_method(document, findings):
    fixed = [path for path in grouped("threshold") if not vacancy(read(document, path))]
    if not fixed:
        return None
    if not vacancy(read(document, "analysis.method")):
        return None
    return (f"{' and '.join(fixed)} fix a threshold with no analysis method: #151 freezes the "
            f"thresholds, the avoided-work gain and the method together, before the real calls")


def _freeze_unreadable(document, findings):
    frozen = read(document, "analysis.frozen_at")
    if not vacancy(frozen) and _instant(_text(frozen)) is None:
        return (f"analysis.frozen_at {frozen!r} is not an ISO-8601 date, so the freeze cannot "
                f"be verified before an execution")
    observed = read(document, "observations.first_at")
    if not vacancy(observed) and _instant(_text(observed)) is None:
        return (f"observations.first_at {observed!r} is not an ISO-8601 date, so no freeze can "
                f"be shown to precede it")
    return None


def _frozen_after_evidence(document, findings):
    """The freeze must precede the evidence it is supposed to be blind to."""
    frozen = read(document, "analysis.frozen_at")
    when = None if vacancy(frozen) else _instant(_text(frozen))
    if not vacancy(frozen) and when is None:
        return None
    observed = read(document, "observations.first_at")
    if vacancy(observed):
        return None
    evidence = _instant(_text(observed))
    if evidence is None:
        return None
    if vacancy(frozen):
        return ("observations already exist and analysis.frozen_at records no freeze: #151 "
                "forbids deciding a threshold after observing the results")
    if when >= evidence:
        return (f"thresholds were frozen at {_text(frozen)} while observations already exist "
                f"from {_text(observed)}: the freeze must precede the evidence")
    return None


def _accord_expired(document, findings):
    """The accord must predate the first observation, and name the plan it authorizes.

    An accord frozen after observations exist was decided with knowledge of the results, which
    is the opportunistic decision #284 refuses. An accord that names a different plan SHA
    authorizes a document it never saw.
    """
    frozen = read(document, "accord.frozen_at")
    when = None if vacancy(frozen) else _instant(_text(frozen))
    if not vacancy(frozen) and when is None:
        return (f"accord.frozen_at {frozen!r} is not an ISO-8601 date, so the accord cannot be "
                f"shown to precede the evidence")
    observed = read(document, "observations.first_at")
    if not vacancy(observed):
        evidence = _instant(_text(observed))
        if evidence is not None and when is not None and when >= evidence:
            return (f"the accord was frozen at {_text(frozen)} while observations already exist "
                    f"from {_text(observed)}: an accord decided after seeing results is "
                    f"expired")
        if evidence is not None and vacancy(frozen):
            return ("observations already exist and accord.frozen_at records no accord: the "
                    "maintainer's authorization must predate the evidence")
    return None


def _grading_profile_unnamed(document, findings):
    """The grading profile must be named: official or derived (ADR-0007), never silent."""
    value = read(document, "grading.profile")
    if vacancy(value):
        return None
    text = _text(value).strip().lower()
    if text in GRADING_PROFILES:
        return None
    return (f"grading.profile is {_text(value)!r}, and ADR-0007 distinguishes exactly "
            f"{list(GRADING_PROFILES)}: a profile that names neither is a silent promotion of "
            f"the development mode")


def _reference_control_changed(document, findings):
    digest = read(document, "reference_control.digest_unchanged")
    prompt = read(document, "reference_control.prompt_unchanged")
    if vacancy(digest) and vacancy(prompt):
        return None
    changed = [name for name, value in (("digest_unchanged", digest),
                                        ("prompt_unchanged", prompt)) if value is not True]
    if changed:
        return ("the reference control must hold the existing digest and prompt unchanged; "
                f"{' and '.join('reference_control.' + name for name in changed)} is not true, "
                "so the plan measures a control it has already moved")
    return None


def _resume_without_versions(document, findings):
    """A resume is explicitly named or it is a new, independent execution (ADR-0006)."""
    condition = read(document, "resume.condition")
    if vacancy(condition):
        return None
    text = _text(condition)
    named = [path for path in grouped("version") if _mentions(text, read(document, path))]
    if named:
        return None
    return (f"the resume condition names none of the versions it must be compatible with "
            f"({', '.join(grouped('version'))}): an unnamed resume mixes two executions")


CHECKS = (
    Check("bad-cap", REFUSED, "cap.amount_usd", _cap_not_positive),
    Check("bad-estimate", REFUSED, "estimate", _estimate_not_positive),
    Check("benchmark-not-vibe", REFUSED, "benchmark", _benchmark_not_vibe),
    Check("scope-not-five-arms", REFUSED, "scope.arms", _scope_not_five_arms),
    Check("forbidden-arm", REFUSED, "scope.arms", _forbidden_arm_present),
    Check("scope-not-valid-seeds", REFUSED, "scope.seeds", _scope_not_valid_seeds),
    Check("scope-not-one-conversation", REFUSED, "scope.conversations_per_task",
          _scope_not_one_conversation),
    Check("sha-not-pinned", REFUSED, "versions", _sha_not_pinned),
    Check("arm-substitution", REFUSED, "arms", _arm_substitution),
    Check("workload-mismatch", REFUSED, "workload", _workload_mismatch),
    Check("scope-order-mismatch", REFUSED, "scope.order", _scope_order_mismatch),
    Check("threshold-without-method", INCONSISTENT, "analysis.method", _threshold_without_method),
    Check("threshold-freeze-unreadable", REFUSED, "analysis.frozen_at", _freeze_unreadable),
    Check("threshold-recorded-after-observations", REFUSED, "analysis.frozen_at",
          _frozen_after_evidence),
    Check("accord-expired", REFUSED, "accord.frozen_at", _accord_expired),
    Check("grading-profile-unnamed", REFUSED, "grading.profile", _grading_profile_unnamed),
    Check("reference-control-changed", REFUSED, "reference_control", _reference_control_changed),
    Check("resume-without-versions", REFUSED, "resume.condition", _resume_without_versions),
)


# --- the one validation pass --------------------------------------------------------------

def verdict_of(findings):
    """The strongest verdict the findings argue for; `approved` when they argue for nothing."""
    for verdict in PRECEDENCE:
        if any(finding.verdict == verdict for finding in findings):
            return verdict
    return APPROVED


def _absent(field, value):
    return Finding(field.vacant, field.code, field.path,
                   f"{field.label}: {vacancy(value)}")


def assess(document):
    """Read one plan document and return its `Verdict`. Pure: no clock, no file, no network.

    The one exception is the workload correspondence check, which opens the manifest the plan
    names -- read-only, from the checkout, never from the network. A plan that names a
    manifest this checker cannot read is refused by that check, not trusted.
    """
    if not isinstance(document, dict):
        raise MalformedPlan(f"a plan is a JSON object, not {type(document).__name__}")
    findings = []
    for field in FIELDS:
        value = read(document, field.path)
        if not is_set(value):
            findings.append(_absent(field, value))
    for check in CHECKS:
        reason = check.rule(document, findings)
        if reason:
            findings.append(Finding(check.verdict, check.code, check.where, reason))
    return Verdict(verdict_of(findings), findings)


def load(path=PLAN_PATH):
    """The plan document at `path`, or `MalformedPlan` when it is not a plan at all."""
    try:
        with open(path, encoding="utf-8") as stream:
            document = json.load(stream)
    except OSError as error:
        raise MalformedPlan(f"{path}: {error}") from error
    except json.JSONDecodeError as error:
        raise MalformedPlan(f"{path}: not JSON ({error})") from error
    if not isinstance(document, dict):
        raise MalformedPlan(f"{path}: a plan is a JSON object, not "
                            f"{type(document).__name__}")
    if document.get("schema") != SCHEMA:
        raise MalformedPlan(f"{path}: schema {document.get('schema')!r}, this checker reads "
                            f"{SCHEMA}")
    return document


def _requested_repositories(repository):
    if not repository:
        return ()
    if isinstance(repository, str):
        return (repository,) if repository.strip() else ()
    return tuple(str(name) for name in repository if str(name).strip())


def conforms(document, arms=(), seeds=(), repository="", conversations=None):
    """The reasons the execution asked for is NOT the one this plan validates. Empty when it is.

    Same second question as campaign_plan.conforms (#157): the document may be approved and
    still not be the plan of THIS execution. A subset is inside the scope; a fact outside it
    is a refusal, not a warning.
    """
    reasons = []
    planned_arms = list(_scope_arms(document) or ())
    for arm in arms:
        if str(arm) not in planned_arms:
            reasons.append(f"arm {arm!r} is not in the plan's scope "
                           f"({', '.join(planned_arms) or 'no arm declared'})")
    planned_seeds = _scope_seeds(document) or ()
    for seed in seeds:
        if seed not in planned_seeds:
            reasons.append(f"seed {seed!r} is not in the plan's scope "
                           f"({', '.join(map(str, planned_seeds)) or 'no seed declared'})")
    pilot = read(document, "pilot.repository")
    for name in _requested_repositories(repository):
        if not is_set(pilot) or name != _text(pilot):
            reasons.append(f"repository {name!r} is not the plan's pilot repository "
                           f"({_text(pilot) if is_set(pilot) else 'none declared'})")
    planned_conversations = read(document, "scope.conversations_per_task")
    if conversations is not None and conversations != planned_conversations:
        reasons.append(f"{conversations!r} conversation(s) per task is not the plan's "
                       f"{planned_conversations!r}")
    return tuple(reasons)


def require(path=PLAN_PATH, arms=(), seeds=(), repository="", conversations=None):
    """The `Verdict`, or `PlanRefused`: the execution it describes may not start.

    The one chokepoint a launcher calls, so "may I spend?" is answered in one place. It never
    returns an unapproved verdict and never falls back to another document.
    """
    try:
        document = load(path)
    except MalformedPlan as error:
        raise PlanRefused(str(error), code="plan-malformed") from error
    verdict = assess(document)
    if verdict.verdict not in AUTHORIZING:
        reasons = "; ".join(verdict.reasons) or "no finding"
        raise PlanRefused(f"{path}: {verdict.verdict} -- authorizes nothing ({reasons})",
                          code=f"plan-{verdict.verdict}", verdict=verdict)
    mismatches = conforms(document, arms=arms, seeds=seeds, repository=repository,
                          conversations=conversations)
    if mismatches:
        raise PlanRefused(f"{path}: the execution asked for is not the one this plan "
                          f"validates -- {'; '.join(mismatches)}",
                          code="plan-scope-mismatch", verdict=verdict)
    return verdict


def render(verdict, path=""):
    head = f"{path}: " if path else ""
    if verdict.verdict in AUTHORIZING:
        lines = [f"[plan] {head}{verdict.verdict} -- this plan authorizes the execution it "
                 f"describes, within its cap"]
    else:
        lines = [f"[plan] {head}{verdict.verdict} -- authorizes nothing: no paid model call"]
        for finding in verdict.findings:
            lines.append(f"[plan]   {finding.code} {finding.where}: {finding.reason}")
    counts = {}
    for finding in verdict.findings:
        counts[finding.verdict] = counts.get(finding.verdict, 0) + 1
    if counts:
        lines.append("[plan] " + ", ".join(f"{counts[name]} {name}"
                                           for name in VERDICTS if name in counts))
    return "\n".join(lines) + "\n"


def _parse(argv):
    parser = argparse.ArgumentParser(
        prog="python -m te_harness.vibe_campaign_plan",
        description="Read the five-arm Vibe pre-execution plan of #284/#286 and say whether "
                    "it authorizes a paid model call. Exit 0 approved, 1 authorizes nothing, "
                    "2 malformed.")
    parser.add_argument("plan", nargs="?", default=PLAN_PATH,
                        help=f"the plan document (default: {PLAN_PATH})")
    parser.add_argument("--arms", nargs="*", default=None,
                        help="the arms the execution would run; each must be inside the plan's "
                             "scope, or nothing is authorized")
    parser.add_argument("--seeds", nargs="*", type=int, default=None,
                        help="the seeds the execution would run")
    parser.add_argument("--repository", nargs="*", default=None,
                        help="the repository (or repositories) the execution would run")
    parser.add_argument("--conversations", type=int, default=None,
                        help="the conversations per task the execution allows")
    return parser.parse_args(argv)


def main(argv=None):
    args = _parse(argv)
    try:
        document = load(args.plan)
    except MalformedPlan as error:
        print(f"!! {error}", file=sys.stderr)
        return 2
    verdict = assess(document)
    sys.stdout.write(render(verdict, args.plan))
    if verdict.verdict not in AUTHORIZING:
        return 1
    mismatches = conforms(document, arms=args.arms or (), seeds=args.seeds or (),
                          repository=args.repository or "", conversations=args.conversations)
    if mismatches:
        for reason in mismatches:
            print(f"[plan]!! scope: {reason}", file=sys.stderr)
        print(f"[plan] {args.plan}: the execution asked for is outside the plan's scope -- "
              f"authorizes nothing", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
