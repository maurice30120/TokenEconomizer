"""The pre-execution plan (#151): no paid model call without a plan that authorizes it.

Spec #151 ends on a prerequisite: *"un plan chiffré désignant le dépôt pilote, le fournisseur
et le modèle effectifs, leurs versions, les paramètres de génération et de tentative, les
seuils et la méthode d'analyse, le plafond de consommation et les conditions d'arrêt/reprise.
Ces valeurs seront déterminées et validées à cette étape, sans être supposées dans la présente
spec. La publication de la spec n'autorise aucun appel modèle payant."*

A sentence in a specification enforces nothing, so this module turns that paragraph into a
verdict with a name. It reads one committed document -- `docs/benchmark/campaign-plan-151/
plan.json`, whose skeleton is filled in by the maintainer -- and answers one question: **may
the execution this document describes spend money?** Four verdicts, never a boolean:

* `incomplete` -- a required field is absent, null, empty or still holding a placeholder. The
  document describes an intention, not a plan; it authorizes nothing;
* `inconsistent` -- the document contradicts itself: a threshold with no analysis method, which
  cannot be frozen because it cannot be interpreted;
* `refused` -- the document makes a claim the campaign may not run on: a threshold recorded
  after observations exist, a freeze date nobody can read, no reference control, no cap (or a
  zero or negative one), a resume condition that names no version;
* `approved` -- every required field is filled in, every rule holds, and the plan authorizes
  the execution it describes, within its own cap.

Only `approved` authorizes anything (`AUTHORIZING`). A refusal wins over an inconsistency, and
an inconsistency over a gap (`PRECEDENCE`), so a document with a disqualifying claim is never
downgraded to "just incomplete" by a field somebody forgot.

**The schema is data.** `FIELDS` is one declaration of the required values and what each one's
absence means; `CHECKS` is one declaration of the rules that read more than one of them;
`assess()` is one pass over the two. Adding a field is one `Field` entry -- its absence, its
code and its reason follow from the declaration, not from another `if`.

**The judgement is offline, and that is the point.** This module imports the standard library
only, opens no socket and reads no ledger; it never asks the clock for the date -- the only
instants it compares are the two the document itself provides (`analysis.frozen_at`,
`observations.first_at`). A checker that consulted a clock could not re-derive last month's
verdict.

**What it does not trust.** A self-declaration is a label, never evidence: the document's own
`_status` is required so that a plan says where it stands, and it is then ignored -- `approved`
in the file authorizes nothing, and a document that says `incomplete` while every field is
filled in is still approved on its content. The verdict is the authority; the skeleton under
`docs/benchmark/campaign-plan-151/` carries `incomplete` for its reader while this check reads
`refused`, because three of the values it lacks are refusals rather than gaps. Both say the one
thing that matters: this document authorizes no paid model call.

    PYTHONPATH=experiments:. python -m te_harness.campaign_plan \\
        docs/benchmark/campaign-plan-151/plan.json

Exit 0 when the plan is `approved`, 1 for anything that authorizes nothing (the verdict and its
reasons go to stdout), 2 for a document that cannot be read as a plan at all.

**Wired, and no longer optional (#157).** `run_experiment.load_runner`, `sweep_plan` and
`main_sweep.sh` all call `require()` before a cell exists, so a missing, incomplete,
inconsistent or refused plan stops an execution before a runner is created or imported -- and
before a paid call. The verdict answers "is this document a plan?"; `conforms()` answers the
second half of #157's requirement, "is it the plan of THIS execution?", comparing the arms,
seeds, pilot repository, conversation rule and the plugin state of the lane the caller is about
to run with the scope and versions the document validated. `approved` here is still a fact about
a document, not a permission a launcher grants itself: a completeness verdict is not human
approval, which is why the scope must match too.

What this module deliberately does **not** do: it does not launch anything, it does not write a
document, and it never decides that a development run needs a campaign plan -- the driver's
`--development`, or the launchers' `MODE=development`, is announced, marked and excluded
instead of being authorized by this document.
"""
import argparse
import datetime
import json
import math
import os
import re
import sys

__all__ = [
    "TICKET", "SCHEMA", "PLAN_PATH", "FOUR_ARMS", "CONVERSATIONS_PER_TASK", "PILOT_SEEDS",
    "INCOMPLETE", "INCONSISTENT", "APPROVED", "REFUSED", "VERDICTS", "PRECEDENCE",
    "AUTHORIZING", "MISSING", "Field", "Check", "Finding", "Verdict", "MalformedPlan",
    "PlanRefused", "FIELDS", "CHECKS", "NO_PLUGIN", "PLUGIN_UNSET", "grouped", "read",
    "vacancy", "assess", "verdict_of", "load", "plugin_version", "conforms", "require",
    "render", "main",
]

TICKET = 151
SCHEMA = 1

_HERE = os.path.dirname(os.path.abspath(__file__))
_REPO = os.path.dirname(os.path.dirname(_HERE))
PLAN_PATH = os.path.join(_REPO, "docs", "benchmark", "campaign-plan-151", "plan.json")

# The four names a verdict can take. `AUTHORIZING` is the one that lets money be spent;
# `PRECEDENCE` is strongest-first, and is why `refused` is never reported as `incomplete`.
INCOMPLETE = "incomplete"
INCONSISTENT = "inconsistent"
APPROVED = "approved"
REFUSED = "refused"
VERDICTS = (INCOMPLETE, INCONSISTENT, APPROVED, REFUSED)
AUTHORIZING = (APPROVED,)
PRECEDENCE = (REFUSED, INCONSISTENT, INCOMPLETE)

# A value nobody wrote yet. Distinct from `None`, which is a decision to leave it unset: the
# reason a field is missing says which of the two happened ("absent" vs "null").
MISSING = object()

# The four arms of the Code Memory benchmark (#74), in comparison order. Restated as data
# because this module imports the standard library only (a property its own suite pins), and
# `test_the_frozen_four_arms_are_the_benchmark_registry_s_own` holds the two together: a
# registry that grows a fifth arm fails that test rather than silently refusing every plan.
FOUR_ARMS = ("baseline", "inject-only", "code-memory-only", "code-memory-microskills")
# #154's protocol: one task executed is one finished conversation and one learning unit.
CONVERSATIONS_PER_TASK = 1
# The pilot runs the first seed. A plan that covers three seeds is a campaign, not a pilot.
PILOT_SEEDS = (0,)

# What a lane states about a plugin it does not have (#154's historical lane, "sans exiger le
# plugin"). A plan says the same word in `versions.plugin`, so this module and
# `te_bench/comparative.py` spell it once each and a test holds the two together: a plan forced
# to name a version could not describe a lane that installs none, and the lane is not the
# document's to change. `PLUGIN_UNSET` is not a state of a lane but the absence of a statement
# about one: the caller has not said what the lane has, so the plugin THIS checkout builds is
# measured instead -- the only case in which a manifest is opened at all.
NO_PLUGIN = "absent"
PLUGIN_UNSET = "unset"

# What counts as "still a placeholder". A closed list, so a plan cannot be approved by writing
# a word the checker happens to like: these are markers of a draft, and a threshold typed as
# "TBD" is a draft, not a decision.
PLACEHOLDER = re.compile(
    r"^(?:tbd|t\.b\.d\.?|todo|fixme|xxx+|placeholder|changeme|change me|pending|"
    r"à déterminer|a determiner|to be determined|to determine|n/a|na|none|null|nil|unknown|"
    r"-+|\.{3,}|\?+)$",
    re.IGNORECASE,
)
TEMPLATE = re.compile(r"^(?:<[^<>]*>|\$\{[^{}]*\}|\{\{[^{}]*\}\})$")


class MalformedPlan(ValueError):
    """The document cannot be read as a plan at all -- a missing file, no JSON, no schema.

    This is the only failure that is not a verdict: a verdict needs a document to be about. It
    maps to exit status 2, so a caller can tell "this plan authorizes nothing" (1) from "this
    file is not a plan" (2).
    """


class PlanRefused(RuntimeError):
    """An execution may not start on this plan, and the reason has a stable name.

    `code` is `plan-malformed`, `plan-<verdict>` (`plan-incomplete`, `plan-inconsistent`,
    `plan-refused`) or `plan-scope-mismatch` -- the last one being #157's second question: the
    document may well be approved, and still not be the plan of the execution asked for.

    The driver, the launchers and the planner all raise this rather than reading a verdict
    themselves, so "may I start?" has one answer and one vocabulary. A malformed or
    unapproved plan authorises nothing: there is no default document and no environment
    fallback, exactly as a lane absent from the qualification matrix is refused.
    """

    def __init__(self, message, code="plan-refused", verdict=None):
        super().__init__(message)
        self.code = code
        self.verdict = verdict

    def as_dict(self):
        return {"code": self.code, "message": str(self),
                "verdict": (self.verdict.verdict if self.verdict else "")}


class Field:
    """One required value, and what its absence means.

    `path` is the dotted key a reader finds in `plan.json`, `label` is what the finding says it
    wanted, `vacant` is the verdict produced when no value is there, and `code` is the name
    that verdict carries (derived from the path when the field does not name one). A field whose
    absence must be a *refusal* rather than a gap says so here, once.

    `group` is how a rule finds its fields instead of listing them a second time: a version is
    one of `grouped("version")`, a threshold one of `grouped("threshold")`. Adding a version
    therefore widens the resume vocabulary without a second edit, and a table that listed the
    paths again could drift from `FIELDS`.
    """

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
    """One rule that reads the document, and the verdict it produces when it fires.

    `rule(document, findings)` returns a reason, or `None` when the rule holds. It receives the
    findings collected so far as well as the document, so a rule that needs to know how the
    document already reads is not forced into a second pass of its own.
    """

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
    """Why a value is not recorded, or `None` when it is.

    A field is recorded when it holds something a reader could act on: a non-blank string that
    is not a placeholder, a collection with at least one recorded entry, a number (zero included
    -- a zero cap is a deliberate claim, and the cap rule refuses it by name), or a boolean.
    """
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

# Grouped by the sentence of #151 that demands them, in the order that sentence reads. Every
# entry is one required value; `vacant=` marks the three groups whose absence is a *refusal*
# rather than a gap, because the spec refuses a campaign with no cap, no reference control and
# no named resume -- "we did not get to it" is not a state those three may be in.
FIELDS = (
    # The document's own declaration of its state -- `incomplete` on the skeleton, `approved`
    # once the maintainer has validated it. It is required so that a plan says where it stands,
    # and it is deliberately never read as evidence: see "what this module does not trust".
    Field("_status", "the status this document declares"),

    # The pilot repository: the one full repository the reference starts on.
    Field("pilot.repository", "the pilot repository (owner/name)"),

    # The effective agent: which provider and which model actually answer, named twice because
    # the model id and the model revision are not the same fact.
    Field("effective.provider", "the effective provider"),
    Field("effective.model", "the effective model"),

    # Their versions, spelled out one by one: a resume that names the plugin but not the CLI
    # mixes two executions, and the digests are what makes an image the same image.
    Field("versions.plugin", "the plugin version", group="version"),
    Field("versions.cli", "the agent CLI version", group="version"),
    Field("versions.model", "the model revision", group="version"),
    Field("versions.provider_revision", "the provider revision", group="version"),
    Field("versions.image_digests", "the image digests", group="version"),

    # What one call is and what one attempt is.
    Field("parameters.generation", "the generation parameters"),
    Field("parameters.attempt", "the attempt parameters"),

    # The predefined analysis (#151, "Analyse prédéfinie"): the two thresholds, the method that
    # interprets them, and the date they were frozen -- before the first real call, never after.
    Field("analysis.resolution_margin", "the acceptable resolution-degradation margin",
          group="threshold"),
    Field("analysis.avoided_work_gain", "the avoided-work gain sought", group="threshold"),
    Field("analysis.method", "the analysis method"),
    Field("analysis.frozen_at", "the date the thresholds and the method were frozen"),

    # The cap. Absent, zero or negative is a refusal: an unbounded campaign is the one thing
    # #151 puts out of scope in as many words ("dépense illimitée").
    Field("cap.amount_usd", "the consumption cap, in USD", REFUSED, "no-cap"),

    # The stop and resume conditions. A resume is explicitly named or it is a new execution.
    Field("stop.conditions", "the stop conditions"),
    Field("resume.condition", "the resume condition", REFUSED, "no-resume-condition"),

    # What the plan is measured against (#151, "Référence avant optimisation"): the existing
    # digest and prompt, unchanged. A plan with no reference control measures nothing.
    Field("reference_control.description", "what the reference control holds constant",
          REFUSED, "no-reference-control"),
    Field("reference_control.digest_unchanged", "the reference digest is unchanged",
          REFUSED, "no-reference-control"),
    Field("reference_control.prompt_unchanged", "the reference prompt is unchanged",
          REFUSED, "no-reference-control"),

    # #157, "estimation de consommation et périmètre exploitable". A cap says what the
    # execution may not exceed; it says neither what it costs nor what it covers, so the
    # ticket requires both here rather than reading them out of the cap.
    Field("estimate.task_runs", "the number of task-runs the execution pays for"),
    Field("estimate.usd", "the estimated consumption, in USD"),
    # The scope is executable data, not prose: it names the arms in comparison order, the one
    # seed of the pilot, the conversation rule of #154's protocol, and the frozen order the
    # launchers walk. A campaign publishes them; a development run (the driver's
    # `--development`, the launchers' `MODE=development`) needs none of them.
    Field("scope.arms", "the arms the plan covers, in frozen order"),
    Field("scope.seeds", "the seeds the plan covers"),
    Field("scope.conversations_per_task", "the conversations one task is allowed"),
    Field("scope.order", "the frozen execution order, one cell per arm, repository and seed"),
)


# --- the rules that read more than one field ---------------------------------------------

def _instant(text):
    """A naive UTC instant from an ISO-8601 date or datetime, or `None` when it is not one.

    Parsing is not asking the clock: the two instants this module ever compares come from the
    document (`analysis.frozen_at`, `observations.first_at`). A naive value is read as UTC and a
    ``Z`` suffix is accepted on 3.10 as well, so the same plan reads the same on every host.
    """
    text = str(text).strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        moment = datetime.datetime.fromisoformat(text if "T" in text or " " in text
                                                 else text + "T00:00:00")
    except ValueError:
        return None
    if moment.tzinfo is not None:
        moment = moment.astimezone(datetime.timezone.utc).replace(tzinfo=None)
    return moment


def _mentions(text, value):
    """True when `text` names `value` verbatim, ignoring case and surrounding blanks.

    Values shorter than three characters are not searchable (a version spelled "1" would match
    half of any sentence), and a collection is matched as the joined string a reader would type.
    """
    wanted = " ".join(_text(value).split()).lower()
    return len(wanted) >= 3 and wanted in " ".join(text.split()).lower()


def _cap_not_positive(document, findings):
    """A recorded cap must be a number of dollars strictly above zero."""
    value = read(document, "cap.amount_usd")
    if vacancy(value):
        return None                       # no cap at all: the field's own refusal says so
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return (f"cap.amount_usd must be a number of US dollars, not "
                f"{type(value).__name__} {value!r}")
    if value <= 0 or (isinstance(value, float) and not math.isfinite(value)):
        return f"cap.amount_usd must be finite and strictly positive, not {value!r}"
    return None


def _positive_money(value):
    """(is a number of dollars strictly above zero, why not). `bool` is not a number."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False, f"a number of US dollars, not {type(value).__name__} {value!r}"
    if value <= 0 or (isinstance(value, float) and not math.isfinite(value)):
        return False, f"finite and strictly positive, not {value!r}"
    return True, ""


def _estimate_not_positive(document, findings):
    """The estimate is a count and an amount, and both have to be amounts of something."""
    runs, dollars = read(document, "estimate.task_runs"), read(document, "estimate.usd")
    if not vacancy(runs):
        if isinstance(runs, bool) or not isinstance(runs, int) or runs <= 0:
            return (f"estimate.task_runs must be a whole number of task-runs above zero, not "
                    f"{type(runs).__name__} {runs!r}")
    if vacancy(dollars):
        return None                       # the field's own gap says so
    ok, why = _positive_money(dollars)
    if not ok:
        return f"estimate.usd must be {why}"
    return None


def _scope_arms(document):
    """The declared arms as a tuple of strings, or `None` when the value is not one."""
    value = read(document, "scope.arms")
    if vacancy(value) or not isinstance(value, (list, tuple)):
        return None
    return tuple(str(arm) for arm in value)


def _scope_not_four_arms(document, findings):
    """The comparison is four arms or it is not the comparison (#74)."""
    arms = _scope_arms(document)
    if arms is None or arms == FOUR_ARMS:
        return None
    return (f"scope.arms is {list(arms)}, and the Code Memory benchmark is the four arms "
            f"{list(FOUR_ARMS)} in that order: a plan covering another set, or the same set "
            f"in another order, describes a different measurement")


def _scope_seeds(document):
    value = read(document, "scope.seeds")
    if vacancy(value) or not isinstance(value, (list, tuple)):
        return None
    return tuple(value)


def _scope_not_seed_zero(document, findings):
    """The pilot is the first seed. A three-seed scope is the campaign, and #160 owns it."""
    seeds = _scope_seeds(document)
    if seeds is None or seeds == PILOT_SEEDS:
        return None
    return (f"scope.seeds is {list(seeds)} and the pilot is seed {list(PILOT_SEEDS)}: a plan "
            f"that covers several seeds describes the campaign, whose values #160 owns")


def _scope_not_one_conversation(document, findings):
    """#154: one task executed is one finished conversation, and a retry is a second one."""
    value = read(document, "scope.conversations_per_task")
    if vacancy(value):
        return None
    if isinstance(value, bool) or value != CONVERSATIONS_PER_TASK:
        return (f"scope.conversations_per_task is {value!r} and the protocol of #154 runs "
                f"{CONVERSATIONS_PER_TASK} conversation per task, without retry")
    return None


def _declared_cells(document):
    """The cells the document's own declarations imply, in execution order.

    Seed-major, then repository, then arm -- the order `scripts/sweep_plan.cells()` produces
    and `main_sweep.sh` walks, so the frozen order a launcher compares against is the order
    the plan declares rather than a second one this module invents.
    """
    arms, seeds = _scope_arms(document), _scope_seeds(document)
    pilot = read(document, "pilot.repository")
    if arms is None or seeds is None or not is_set(pilot):
        return None
    return tuple((arm, _text(pilot), seed) for seed in seeds for arm in arms)


def _scope_order_mismatch(document, findings):
    """The frozen order is executable data: it must name the declared cells, in that order."""
    order = read(document, "scope.order")
    if vacancy(order):
        return None
    expected = _declared_cells(document)
    if expected is None:
        return None                       # the field the order derives from already refused
    if not isinstance(order, (list, tuple)):
        return f"scope.order must be a list of cells, not {type(order).__name__}"
    found = []
    for entry in order:
        if not isinstance(entry, dict):
            return f"scope.order carries {entry!r}, and one cell is {{arm, repository, seed}}"
        found.append((str(entry.get("arm", "")), str(entry.get("repository", "")),
                      entry.get("seed")))
    found = tuple(found)
    if found == expected:
        return None
    return (f"scope.order is {_render_cells(found)}, and the plan declares "
            f"{_render_cells(expected)}: the frozen order has to execute exactly the cells the "
            f"scope names, in that order")


def _render_cells(cells):
    return ", ".join(f"{arm}/{repository}/s{seed}" for arm, repository, seed in cells) or "empty"


def _threshold_without_method(document, findings):
    """A threshold nobody stated a method for cannot be interpreted, let alone frozen."""
    fixed = [path for path in grouped("threshold") if not vacancy(read(document, path))]
    if not fixed:
        return None
    if not vacancy(read(document, "analysis.method")):
        return None
    return (f"{' and '.join(fixed)} fix a threshold with no analysis method: #151 freezes the "
            f"thresholds, the avoided-work gain and the method together, before the real calls")


def _freeze_unreadable(document, findings):
    """A date nobody can read is not a date ordered wrongly, and it gets its own code.

    Two different violations used to share one name, which made a report unable to say which
    one it had found: an unreadable date cannot be *shown* to precede anything, while
    `threshold-recorded-after-observations` says a readable freeze came too late. The first is
    about the document's form, the second about its ordering, so each keeps a name a reader can
    look up -- and neither is reported as the other.

    Only the two dates in the document are read -- nothing here asks a clock.
    """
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
    """The freeze must precede the evidence it is supposed to be blind to.

    The ORDERING violation, and only it: a readable freeze at or after the first observation,
    or no freeze at all beside observations that exist. An unreadable date belongs to
    `_freeze_unreadable` -- a document with an unreadable freeze is refused there, and this
    rule stays silent rather than reporting a comparison it could not make.
    """
    frozen = read(document, "analysis.frozen_at")
    when = None if vacancy(frozen) else _instant(_text(frozen))
    if not vacancy(frozen) and when is None:
        return None                       # unreadable: `_freeze_unreadable` says so, by name
    observed = read(document, "observations.first_at")
    if vacancy(observed):
        return None                       # a readable freeze needs no comparison yet
    evidence = _instant(_text(observed))
    if evidence is None:
        return None                       # ditto: an unreadable observation has its own code
    if vacancy(frozen):
        return ("observations already exist and analysis.frozen_at records no freeze: #151 "
                "forbids deciding a threshold after observing the results")
    if when >= evidence:
        return (f"thresholds were frozen at {_text(frozen)} while observations already exist "
                f"from {_text(observed)}: the freeze must precede the evidence")
    return None


def _reference_control_changed(document, findings):
    """The reference control is the existing digest and prompt, byte-identical."""
    digest = read(document, "reference_control.digest_unchanged")
    prompt = read(document, "reference_control.prompt_unchanged")
    if vacancy(digest) and vacancy(prompt):
        return None                       # nothing declared: the field's own refusal says so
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
        return None                       # no resume condition at all: the field's refusal
    text = _text(condition)
    named = [path for path in grouped("version") if _mentions(text, read(document, path))]
    if named:
        return None
    return (f"the resume condition names none of the versions it must be compatible with "
            f"({', '.join(grouped('version'))}): an unnamed resume mixes two executions")


CHECKS = (
    Check("bad-cap", REFUSED, "cap.amount_usd", _cap_not_positive),
    Check("bad-estimate", REFUSED, "estimate", _estimate_not_positive),
    Check("scope-not-four-arms", REFUSED, "scope.arms", _scope_not_four_arms),
    Check("scope-not-seed-zero", REFUSED, "scope.seeds", _scope_not_seed_zero),
    Check("scope-not-one-conversation", REFUSED, "scope.conversations_per_task",
          _scope_not_one_conversation),
    Check("scope-order-mismatch", REFUSED, "scope.order", _scope_order_mismatch),
    Check("threshold-without-method", INCONSISTENT, "analysis.method", _threshold_without_method),
    Check("threshold-freeze-unreadable", REFUSED, "analysis.frozen_at", _freeze_unreadable),
    Check("threshold-recorded-after-observations", REFUSED, "analysis.frozen_at",
          _frozen_after_evidence),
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
    """Read one plan document and return its `Verdict`. Pure: no clock, no file, no network."""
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


def plugin_version(root=_REPO):
    """The version of the plugin THIS checkout builds, or "" when it cannot be read.

    Read from the manifest the pins' build rule packages (`plugin/vibe/plugin.json`), never
    inferred: `versions.plugin` in a plan is a claim about a version, and a launcher can only
    compare it with the version in the tree it is about to run.
    """
    try:
        with open(os.path.join(root, "plugin", "vibe", "plugin.json"), encoding="utf-8") as s:
            return str(json.load(s).get("version") or "")
    except (OSError, ValueError, TypeError):
        return ""


def _lane_plugin_state(plugin):
    """The plugin state a lane states, or "" when its version cannot be named.

    Only `PLUGIN_UNSET` opens a file, and it means "the lane this checkout builds". A version
    and `NO_PLUGIN` are statements about the lane itself, so no manifest can contradict them
    and none is read: #154's lane has no plugin for `plugin/vibe/plugin.json` to be right or
    wrong about, and a checkout whose manifest cannot be read must not refuse it.
    """
    return plugin_version() if plugin == PLUGIN_UNSET else str(plugin)


def _requested_repositories(repository):
    """The repositories a caller asks about, as a tuple: one name, or several.

    One spelling is not enough because the two callers know different things: the driver holds
    one cell, whose repository it states as a string, and `main_sweep.sh` holds the plan's whole
    cell set, whose repositories it states as a list. Anything a caller states is a claim about
    where the execution runs, so a blank entry claims nothing and is not a repository.
    """
    if not repository:
        return ()
    if isinstance(repository, str):
        return (repository,) if repository.strip() else ()
    return tuple(str(name) for name in repository if str(name).strip())


def conforms(document, arms=(), seeds=(), repository="", conversations=None,
             plugin=PLUGIN_UNSET):
    """The reasons the execution asked for is NOT the one this plan validates. Empty when it is.

    A verdict answers "is this document a plan?"; this answers "is it the plan of THIS
    execution?" -- the second half of #157's requirement that the execution match the scope and
    the versions actually validated. A subset is inside the scope (a launcher may run two of the
    four arms); a fact outside it is a refusal, not a warning.

    `repository` is one name or a list of them, and the document names one pilot: the driver
    states its cell's repository and a launcher states every repository its sweep enumerates,
    so the second spelling is not a special case -- it is several answers to the same question.

    `plugin` is the LANE's state, not this checkout's: `NO_PLUGIN` for a lane that installs
    no plugin (#154 spells it the same way), a version for one that does, and
    `PLUGIN_UNSET` -- the default -- for the lane that builds this checkout's plugin, the one
    case in which a manifest is read at all. `""` states nothing, so nothing is compared: the
    CLI's default, for a reader asking the verdict alone. Every launcher states its lane
    instead (`_env.sh::te_lane_plugin` relays `comparative.plugin_statement`), because an
    unasked version is not a satisfied one -- and the driver and the planner ask the same
    function, so the three entry points cannot put two questions to one document.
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
    if plugin not in ("", None):
        live = _lane_plugin_state(plugin)
        planned_plugin = read(document, "versions.plugin")
        if not live:
            reasons.append("this checkout cannot say which plugin version it builds, so the "
                           "plan's versions.plugin cannot be checked against it")
        elif is_set(planned_plugin) and _text(planned_plugin) != live:
            if live == NO_PLUGIN:
                reasons.append(f"versions.plugin is {_text(planned_plugin)!r} and this lane "
                               f"has no plugin at all ({NO_PLUGIN!r}): #154's historical "
                               f"lane runs the harness as it always has, without one")
            else:
                reasons.append(f"versions.plugin is {_text(planned_plugin)!r} and this "
                               f"checkout builds {live!r}")
    return tuple(reasons)


def require(path=PLAN_PATH, arms=(), seeds=(), repository="", conversations=None,
            plugin=PLUGIN_UNSET):
    """The `Verdict`, or `PlanRefused`: the execution it describes may not start.

    The one chokepoint the driver, the launchers and the planner call, so "may I spend?" is
    answered in one place. It never returns an unapproved verdict and never falls back to
    another document: a missing file, an incomplete plan, an inconsistency, a refusal and a
    scope that is not the requested one are five reasons to stop, and each keeps its name.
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
                          conversations=conversations, plugin=plugin)
    if mismatches:
        raise PlanRefused(f"{path}: the execution asked for is not the one this plan "
                          f"validates -- {'; '.join(mismatches)}",
                          code="plan-scope-mismatch", verdict=verdict)
    return verdict


def render(verdict, path=""):
    head = f"{path}: " if path else ""
    if verdict.verdict in AUTHORIZING:
        # `approved` carries no finding by construction: every finding argues for another name.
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
        prog="python -m te_harness.campaign_plan",
        description="Read the pre-execution plan of #151 and say whether it authorizes a "
                    "paid model call. Exit 0 approved, 1 authorizes nothing, 2 malformed.")
    parser.add_argument("plan", nargs="?", default=PLAN_PATH,
                        help=f"the plan document (default: {PLAN_PATH})")
    parser.add_argument("--arms", nargs="*", default=None,
                        help="the arms the execution would run; each must be inside the plan's "
                             "scope, or nothing is authorized (a launcher's own lint)")
    parser.add_argument("--seeds", nargs="*", type=int, default=None,
                        help="the seeds the execution would run")
    parser.add_argument("--repository", nargs="*", default=None,
                        help="the repository (or repositories) the execution would run; every "
                             "one of them must be the plan's pilot")
    parser.add_argument("--conversations", type=int, default=None,
                        help="the conversations per task the execution allows")
    parser.add_argument("--plugin", default="",
                        help="the plugin version to compare with versions.plugin (default: not "
                             "stated, so not compared -- the driver measures it instead)")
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
                          repository=args.repository or "", conversations=args.conversations,
                          plugin=args.plugin)
    if mismatches:
        for reason in mismatches:
            print(f"[plan]!! scope: {reason}", file=sys.stderr)
        print(f"[plan] {args.plan}: the execution asked for is outside the plan's scope -- "
              f"authorizes nothing", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
