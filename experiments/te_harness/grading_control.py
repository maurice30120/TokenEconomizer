"""One named verdict for the negative/positive grading control.

`experiments/scripts/check_te_grading_control.py` used to answer with a bare
`controls_passed` boolean, so a failure never said WHICH half failed or WHY, and
`resolved: true` read the same whether the official metadata was inconsistent or the
harness was broken. This module decides *why*, from evidence, without inventing a
corrected evaluator: it edits no list, excludes no task, and never re-derives a
`FAIL_TO_PASS`.

The four outcomes, and what distinguishes them:

    controlled               the unmodified tree does not resolve, the reference patch
                             does, and `grading_audit` finds no invariant violated, on the
                             graded row the containers were actually given;
    metadata_inconsistent    the scored lists in force cannot express this instance's
                             discriminating test -- `grading_audit`'s own vocabulary,
                             delegated rather than reimplemented. Without a bound
                             manifest that means the official lists reproduce the anomaly:
                             an unmodified tree that resolves;
    positive_control_failed  coherent metadata, a usable run, and a reference patch that
                             does not reach `resolved: true`;
    harness_failed           the run produced no usable status map at all.

Absence of data is never a pass: a half whose status map is missing, or whose patch did
not apply, refuses as `harness_failed` instead of blaming the metadata or the patch.

Which lists were judged is part of the verdict, not decoration. `grading_audit` NAMES a
violation of the official row (`unscored_test_patch_test`, `fail_to_pass_passes_at_base`)
and `derive_te_grading` CORRECTS it in a derived profile; this module says which of the two
it judged, because the same two runs mean opposite things under each.

Offline by construction -- standard library only, no `swebench` import, no Docker, no
network, no clock. `experiments/` is excluded from the distributed package.
"""
from __future__ import annotations

from .grading_audit import (COHERENT, EMPTY_FAIL_TO_PASS, FAIL_TO_PASS_ALSO_PASSES_TO_PASS,
                            FAIL_TO_PASS_PASSES_AT_BASE, NO_ROW, SCORED_LISTS,
                            UNSCORED_TEST_PATCH_TEST, audit_row)

__all__ = [
    "CONTROLLED",
    "GOLD",
    "HARNESS_FAILED",
    "METADATA_INCONSISTENT",
    "NEGATIVE_CONTROL_RESOLVED",
    "NO_FIX",
    "NO_USABLE_STATUS_MAP",
    "PATCH_NOT_APPLIED",
    "POSITIVE_CONTROL_FAILED",
    "POSITIVE_CONTROL_NOT_RESOLVED",
    "Control",
    "Reason",
    "control_document",
    "controls_passed",
    "decide",
    "exit_code",
    "report_statuses",
    "run_summary",
]

CONTROLLED = "controlled"
METADATA_INCONSISTENT = "metadata_inconsistent"
POSITIVE_CONTROL_FAILED = "positive_control_failed"
HARNESS_FAILED = "harness_failed"

# The two halves of a control: the marker-only patch on the unmodified tree, and the
# dataset's own reference patch. The names are `SCORE`'s, in the script and in reports.json.
NO_FIX = "no-fix"
GOLD = "gold"
HALVES = (NO_FIX, GOLD)

# The reason the control adds to the audit's vocabulary: the grader's own verdict on the
# unmodified tree. `grading_audit` cannot state it -- it never reads `resolved`.
NEGATIVE_CONTROL_RESOLVED = "negative_control_resolved"
POSITIVE_CONTROL_NOT_RESOLVED = "positive_control_not_resolved"

# The two ways a half can produce no evidence a verdict may rest on.
NO_USABLE_STATUS_MAP = "no_usable_status_map"
PATCH_NOT_APPLIED = "patch_not_applied"

# The audit's own rule for what it cannot evaluate without a run: a gap there is never
# enough to withhold a verdict, because the alternative is a row nobody can decide. The
# control applies the same rule to its reasons, or this one name would appear on nearly
# every instance and bury the facts that differ between them.
_SUPPLEMENTARY_AUDIT_GAPS = (FAIL_TO_PASS_PASSES_AT_BASE,)


class Reason:
    """One fact the verdict rests on, named so a reader can check it.

    `code` is the invariant's own name (the audit's, when the audit decided it) so the two
    vocabularies cannot drift; `half` says which control it came from, because the defect
    this replaces was a boolean that never said which half failed.
    """

    __slots__ = ("code", "half", "detail")

    def __init__(self, code, half="", detail=""):
        self.code = code
        self.half = half
        self.detail = detail

    def _key(self):
        return (self.code, self.half, self.detail)

    def __eq__(self, other):
        return isinstance(other, Reason) and self._key() == other._key()

    def __hash__(self):
        return hash(self._key())

    def __repr__(self):
        return f"Reason({self.code!r}, {self.half!r})"

    def as_dict(self):
        return {"code": self.code, "half": self.half, "detail": self.detail}


class Control:
    """The verdict, the reasons that produced it, the profile judged, and what each half saw.

    `profile_id` is the derived grading profile the row came from, or None when the row is
    the official one. It is part of the verdict, not decoration: the same two runs mean
    opposite things under the official lists and under the correction.
    """

    __slots__ = ("instance_id", "verdict", "reasons", "halves", "audit", "profile_id")

    def __init__(self, instance_id, verdict, reasons=(), halves=None, audit=None,
                 profile_id=None):
        self.instance_id = instance_id
        self.verdict = verdict
        self.reasons = tuple(reasons)
        self.halves = dict(halves or {})
        self.audit = audit
        self.profile_id = profile_id

    def _key(self):
        return (self.instance_id, self.verdict, self.reasons,
                sorted((half, sorted(value.items())) for half, value in self.halves.items()),
                self.profile_id)

    def __eq__(self, other):
        return isinstance(other, Control) and self._key() == other._key()

    def __repr__(self):
        return f"Control({self.instance_id!r}, {self.verdict!r}, {self.reasons!r})"


def decide(row, reports, statuses, *, binding=None):
    """One control's verdict, from the row, the two reports and the two status maps.

    `row` is the graded metadata the containers were ACTUALLY given -- the official row, or
    the derived one a bound manifest names; `reports` maps `no-fix`/`gold` to what
    `get_eval_report` returned for it; `statuses` maps each half to the `{test id: status}`
    map its log parsed to; `binding` is what `verify_grading_binding` returned, or None
    when no derived manifest was bound and the official profile is what is being judged.

    The audit judges that same row, so `grading_audit` names the violation and
    `derive_te_grading` corrects it in a profile: `control.audit` carries the audit's answer
    for whichever profile ran, and `control.profile_id` says which one it was.
    """
    instance_id = (row or {}).get("instance_id") or ""
    profile_id = (binding or {}).get("profile_id")
    reports, statuses = reports or {}, statuses or {}
    audit = audit_row(row or {}, statuses=statuses.get(NO_FIX))
    halves = {half: {"resolved": (reports.get(half) or {}).get("resolved") is True,
                     "patch_successfully_applied":
                         (reports.get(half) or {}).get("patch_successfully_applied") is True,
                     "statuses": len(statuses.get(half) or {})}
              for half in HALVES}
    broken = _harness_reasons(halves, statuses)
    if broken:
        # First, and deliberately: an observation the run does not have cannot support a
        # verdict about the metadata or about the reference patch. `resolved: false` after
        # a patch that never applied is orchestration, not a fix that missed. The metadata
        # question is deferred to a re-run that produces evidence, so only the harness
        # reasons are reported here.
        return Control(instance_id, HARNESS_FAILED, broken, halves, audit, profile_id)

    # The reasons, in a fixed order: the audit's own refusals first, then the run-level
    # observation the audit cannot state. Every fact that holds is reported, not only the
    # one that won, because a refused control has to say which halves missed.
    metadata = [_audit_reason(code, audit) for code in _audit_reasons(audit)]
    if halves[NO_FIX]["resolved"]:
        metadata.append(Reason(NEGATIVE_CONTROL_RESOLVED, NO_FIX,
                               "the unmodified tree resolved with no source fix under "
                               + _profile_name(profile_id)))
    reasons = list(metadata)
    if not halves[GOLD]["resolved"]:
        reasons.append(Reason(POSITIVE_CONTROL_NOT_RESOLVED, GOLD,
                              "the reference patch did not reach resolved"))

    # Precedence, here and nowhere else:
    #   1. harness_failed        -- no evidence (above);
    #   2. metadata_inconsistent -- the scored lists cannot express the instance, which is
    #                               terminal: a re-run cannot change it, and a missed gold
    #                               is expected *because* of it, so it is not the diagnosis;
    #   3. positive_control_failed -- coherent metadata, a usable run, a fix that missed;
    #   4. controlled            -- everything above ruled out.
    if metadata:
        verdict = METADATA_INCONSISTENT
    elif not halves[GOLD]["resolved"]:
        verdict = POSITIVE_CONTROL_FAILED
    else:
        verdict = CONTROLLED
    return Control(instance_id, verdict, reasons, halves, audit, profile_id)


def _profile_name(profile_id):
    """Which lists judged this run, in the words a reader of `control.json` needs."""
    return f"the bound profile {profile_id}" if profile_id else "the official profile"


def _harness_reasons(halves, statuses):
    """Which halves produced nothing a verdict could rest on, in a fixed half order."""
    reasons = []
    for half in HALVES:
        if not statuses.get(half):
            reasons.append(Reason(NO_USABLE_STATUS_MAP, half,
                                  "the log parsed to no test status at all"))
        if not halves[half]["patch_successfully_applied"]:
            reasons.append(Reason(PATCH_NOT_APPLIED, half,
                                  "the patch did not apply, so the log grades another tree"))
    return reasons


def _audit_reasons(audit):
    """The audit's refusals and gaps, in its own vocabulary -- delegated, not restated.

    A violation is the audit's own name for a statement the metadata made and broke. A
    gap is the name of an invariant the audit could not *evaluate*; both refuse, and
    `_audit_reason` keeps the two apart in the reason's detail.
    """
    if audit.verdict == COHERENT:
        return ()
    return (*audit.violations, *[name for name in audit.not_assessed
                                 if name not in _SUPPLEMENTARY_AUDIT_GAPS])


def _evidence_list(audit, code):
    """The test ids the audit recorded under one evidence key, joined; empty when it listed none."""
    return ", ".join((audit.evidence or {}).get(code) or [])


def _unscored_tests(audit, code):
    """The tests the patch touches and no scored list names, each with the audit's own basis."""
    listed = [(item["test"], item.get("basis")) for item in
              (audit.evidence or {}).get("unscored") or []]
    return ", ".join(f"{test} ({basis})" if basis else test for test, basis in listed)


def _overlapping_pairs(audit, code):
    """The pairs the audit found in both scored lists, already in its own description."""
    return ", ".join(", ".join(pair) for pair
                     in (audit.evidence or {}).get("overlap") or [])


def _empty_fail_to_pass(audit, code):
    """`FAIL_TO_PASS` declares no test, and there is no id to list: state the consequence."""
    return ("FAIL_TO_PASS names no test, so a green PASS_TO_PASS alone resolves the row: "
            "the lists cannot discriminate a fix")


def _not_assessed(audit, code):
    """The one detail every reason can fall back on: it names the verdict and the code, so a
    code nobody wrote a detail for is still something a reader can look up."""
    return f"grading_audit: {audit.verdict}, {code} not assessed"


# The ONE place a reason's detail is decided. Every code the control can emit is a key: the
# audit's refusals render the evidence it already computed, its gaps say so, and a code added
# to the audit tomorrow falls through to `_not_assessed` rather than to an empty string --
# which is what `empty_fail_to_pass` used to do, and the reason this table exists.
_DETAILS = {
    EMPTY_FAIL_TO_PASS: _empty_fail_to_pass,
    FAIL_TO_PASS_ALSO_PASSES_TO_PASS: _overlapping_pairs,
    UNSCORED_TEST_PATCH_TEST: _unscored_tests,
    FAIL_TO_PASS_PASSES_AT_BASE: _evidence_list,
    SCORED_LISTS: _not_assessed,
    NO_ROW: _not_assessed,
}


def _audit_reason(code, audit):
    """One audit reason, carrying the evidence the audit already computed, not a restatement.

    The renderer comes from `_DETAILS` and nowhere else, and the result is checked rather than
    trusted: an audit that returns a code with no evidence still yields a reason whose detail
    names the verdict and the code.
    """
    detail = _DETAILS.get(code, _not_assessed)(audit, code)
    return Reason(code, detail=detail.strip() or _not_assessed(audit, code))


# --------------------------------------------------------------------------------------
# what control.json says
# --------------------------------------------------------------------------------------
def run_summary(instance_id, official_image_id, official_repo_digests, grader_image, reports,
                *, binding=None, paid_model_calls=0):
    """The keys a run itself computes, in the order the published artefacts carry them.

    The five `grading_*`/`selection_*` keys are the derived binding, and they are always
    present: `grading_manifest_bound` false is the official profile, stated rather than
    implied, because a reader has to be able to tell which lists were judged. Non-run
    annotations may be kept by `control_document`; artifact identities come from this run.
    """
    binding = binding or {}
    return {"instance_id": instance_id,
            "official_image_id": official_image_id,
            "official_repo_digests": official_repo_digests,
            "grader_image": grader_image,
            "paid_model_calls": paid_model_calls,
            "grading_manifest_bound": bool(binding),
            "grading_profile_id": binding.get("profile_id"),
            "selection_sha256": binding.get("selection_sha256"),
            "parent_selection_sha256": binding.get("parent_selection_sha256"),
            "grading_rows_sha256": binding.get("grading_rows_sha256"),
            "controls_passed": controls_passed(reports),
            "reports": reports}


def controls_passed(reports):
    """The conjunction `control.json` has always carried, unchanged in meaning.

    Kept beside the verdict rather than replaced by it: the boolean is what the published
    artefact and the preflight summary quote, and a reader comparing two runs needs the
    same expression. `controlled` implies it; it does not imply `controlled`, because it
    never looked at the metadata.
    """
    reports = reports or {}
    no_fix, gold = reports.get(NO_FIX) or {}, reports.get(GOLD) or {}
    return (no_fix.get("patch_successfully_applied") is True
            and no_fix.get("resolved") is False
            and gold.get("patch_successfully_applied") is True
            and gold.get("resolved") is True)


# The keys this module decides. A previous document's values for them are stale by
# definition once a new run concludes. Artifact identities belong to the run too:
# copying a previous hash would attribute new evidence to old bytes.
_CONCLUDED = ("verdict", "reasons", "halves", "raw_artifacts_root", "artifact_sha256")


def control_document(previous, summary, control):
    """The `control.json` to write: this run's keys, its verdict, and what was already there.

    Non-run annotations such as `scope` may be retained from `previous`. Artifact roots
    and hashes are retained only when this run supplies them in `summary`: a previous
    document cannot identify the bytes produced by a new run.
    """
    document = dict(summary or {})
    document["verdict"] = control.verdict
    document["reasons"] = [reason.as_dict() for reason in control.reasons]
    document["halves"] = control.halves
    for key, value in (previous or {}).items():
        if key not in document and key not in _CONCLUDED:
            document[key] = value
    return document


def report_statuses(report):
    """One half's `{test id: status}` map, as its official report records it.

    `get_eval_report(..., include_tests_status=True)` buckets every scored test into
    success/failure per list, which is the log's own answer for those tests. The parse of
    the whole log stays inside `get_logs_eval` and is not published, so a test in neither
    scored list has no status here. That silence is why the control also reads each half's
    own `resolved` verdict: it is the one fact the lists cannot hide.
    """
    statuses = {}
    for bucket in ((report or {}).get("tests_status") or {}).values():
        statuses.update({test: "PASSED" for test in bucket.get("success") or ()})
        statuses.update({test: "FAILED" for test in bucket.get("failure") or ()})
    return statuses


def exit_code(control):
    """0 only for `controlled`.

    One refusal code, not one per verdict: the published README already documents that
    this lane exits 1 when the gate is refused, and a script that started exiting 2 would
    make that claim stale. The verdict, not the code, is what names the reason.
    """
    return 0 if control.verdict == CONTROLLED else 1
