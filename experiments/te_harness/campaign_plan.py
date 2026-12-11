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
  after observations exist, no reference control, no cap (or a zero or negative one), a resume
  condition that names no version;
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

What this module deliberately does **not** do: it does not launch anything, it does not write a
document, and it is not consulted by the campaign launcher yet. Wiring it into the launcher is
the next free step and a decision of its own (#151): the seam already exists
(`te_bench.qualification` refuses an unqualified lane) and changing it was out of this ticket's
scope. Until then this check runs when a person runs it, and `approved` here is a fact about a
document, not a permission granted by a launcher.
"""
import argparse
import datetime
import json
import math
import os
import re
import sys

__all__ = [
    "TICKET", "SCHEMA", "PLAN_PATH",
    "INCOMPLETE", "INCONSISTENT", "APPROVED", "REFUSED", "VERDICTS", "PRECEDENCE",
    "AUTHORIZING", "MISSING", "Field", "Check", "Finding", "Verdict", "MalformedPlan",
    "FIELDS", "CHECKS", "grouped", "read", "vacancy", "assess", "verdict_of", "load",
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


def _threshold_without_method(document, findings):
    """A threshold nobody stated a method for cannot be interpreted, let alone frozen."""
    fixed = [path for path in grouped("threshold") if not vacancy(read(document, path))]
    if not fixed:
        return None
    if not vacancy(read(document, "analysis.method")):
        return None
    return (f"{' and '.join(fixed)} fix a threshold with no analysis method: #151 freezes the "
            f"thresholds, the avoided-work gain and the method together, before the real calls")


def _frozen_after_evidence(document, findings):
    """The freeze must precede the evidence it is supposed to be blind to.

    Only the two dates in the document are compared -- nothing here reads a clock. A freeze that
    cannot be read as a date cannot be shown to precede anything either, so it is refused the
    same way: "we froze it at some point" is the claim the spec forbids.
    """
    frozen = read(document, "analysis.frozen_at")
    when = None
    if not vacancy(frozen):
        when = _instant(_text(frozen))
        if when is None:
            return (f"analysis.frozen_at {frozen!r} is not an ISO-8601 date, so the freeze "
                    "cannot be verified before an execution")
    observed = read(document, "observations.first_at")
    if vacancy(observed):
        return None                       # a readable freeze needs no comparison yet
    evidence = _instant(_text(observed))
    if evidence is None:
        return (f"observations.first_at {observed!r} is not an ISO-8601 date, so no freeze can "
                f"be shown to precede it")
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
    Check("threshold-without-method", INCONSISTENT, "analysis.method", _threshold_without_method),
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


def render(verdict, path=""):
    """The verdict and its reasons as lines a person reads and a test greps."""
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
    return parser.parse_args(argv)


def main(argv=None):
    args = _parse(argv)
    try:
        verdict = assess(load(args.plan))
    except MalformedPlan as error:
        print(f"!! {error}", file=sys.stderr)
        return 2
    sys.stdout.write(render(verdict, args.plan))
    return 0 if verdict.verdict in AUTHORIZING else 1


if __name__ == "__main__":
    sys.exit(main())
