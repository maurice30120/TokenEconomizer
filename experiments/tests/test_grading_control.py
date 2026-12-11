"""The negative/positive grading control, reduced to one named verdict.

`check_te_grading_control.py` used to answer with a bare `controls_passed` boolean, so a
failure never said WHICH half failed or WHY, and `resolved: true` read the same whether the
official metadata was inconsistent or the harness was broken. The verdict here names one of
four outcomes and carries the reasons that produced it:

  * `controlled`              -- the unmodified tree does not resolve, the reference patch
                                 does, and `grading_audit` finds no invariant violated;
  * `metadata_inconsistent`   -- the official scored lists cannot express this instance's
                                 discriminating test (the audit's own vocabulary, delegated);
  * `positive_control_failed` -- the reference patch does not reach `resolved: true`;
  * `harness_failed`          -- the run produced no usable status map at all.

Offline by construction: no Docker, no `swebench` import, no network, no clock. The real
case at the bottom reads the artefacts a container lane left behind, and skips LOUDLY when
this checkout does not hold them.
"""
import json
import os
import subprocess
import sys

import pytest

from te_harness.grading_control import (
    CONTROLLED,
    Control,
    HARNESS_FAILED,
    METADATA_INCONSISTENT,
    POSITIVE_CONTROL_FAILED,
    control_document,
    controls_passed,
    decide,
    exit_code,
    report_statuses,
    run_summary,
)
from te_harness.grading_audit import (COHERENT, EMPTY_FAIL_TO_PASS,
                                      FAIL_TO_PASS_ALSO_PASSES_TO_PASS,
                                      METADATA_INCONSISTENT as AUDIT_INCONSISTENT,
                                      SCORED_LISTS, UNSCORED_TEST_PATCH_TEST, audit_row)
from te_harness.grading_control import _audit_reason

# experiments/ is the tests' repo root (see conftest.py).
_REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

UNITTEST_FIX = "test_the_fix (tests.test_mod.Tests)"
UNITTEST_STILL = "test_still_passing (tests.test_mod.Tests)"


def _row(**overrides):
    """A coherent instance: a scored fail-to-pass whose own body the test patch changes."""
    row = {
        "instance_id": "example__example-1",
        "repo": "example/example",
        "test_patch": (
            "diff --git a/tests/test_mod.py b/tests/test_mod.py\n"
            "--- a/tests/test_mod.py\n"
            "+++ b/tests/test_mod.py\n"
            "@@ -1,4 +1,4 @@ def test_the_fix():\n"
            "     assert True\n"
            "-    assert 1 == 2\n"
            "+    assert 1 == 1\n"
            " \n"
            "     def test_untouched():\n"
        ),
        "FAIL_TO_PASS": '["test_the_fix (tests.test_mod.Tests)"]',
        "PASS_TO_PASS": '["test_still_passing (tests.test_mod.Tests)"]',
    }
    row.update(overrides)
    return row


def _report(resolved, *, applied=True):
    """Just enough of a `get_eval_report` entry to decide the control."""
    return {"patch_is_None": False, "patch_exists": True,
            "patch_successfully_applied": applied, "resolved": resolved}


def _reports(*, no_fix_resolved=False, gold_resolved=True, no_fix_applied=True, gold_applied=True):
    return {"no-fix": _report(no_fix_resolved, applied=no_fix_applied),
            "gold": _report(gold_resolved, applied=gold_applied)}


def _statuses(*, base="FAILED", gold="PASSED"):
    """The two logs' test status maps: what each half observed of every test it parsed."""
    return {"no-fix": {UNITTEST_FIX: base, UNITTEST_STILL: "PASSED"},
            "gold": {UNITTEST_FIX: gold, UNITTEST_STILL: "PASSED"}}


# --------------------------------------------------------------------------------------
# the four verdicts
# --------------------------------------------------------------------------------------
def test_a_clean_control_is_controlled():
    """The unmodified tree misses and the reference patch lands, on coherent metadata."""
    control = decide(_row(), _reports(), _statuses())
    assert control.verdict == CONTROLLED
    assert control.reasons == ()


def test_an_unmodified_tree_that_resolves_names_the_negative_half():
    """`resolved: true` with no source fix: the scored lists do not discriminate the patch.

    Both reasons hold and both are reported: the audit sees the scored FAIL_TO_PASS test
    PASSED in the base log (`fail_to_pass_passes_at_base`), and the run itself is the
    published django__django-7530 observation -- a bare `controls_passed: false` could say
    neither, and in particular could not name the negative half as the one that failed.
    """
    control = decide(_row(), _reports(no_fix_resolved=True), _statuses(base="PASSED"))
    assert control.verdict == METADATA_INCONSISTENT
    assert [reason.code for reason in control.reasons] == [
        "fail_to_pass_passes_at_base", "negative_control_resolved"]
    assert control.reasons[1].half == "no-fix"
    assert control.halves["no-fix"]["resolved"] is True


def test_a_resolve_the_audit_cannot_see_from_its_lists_is_still_named():
    """The run-level observation stands on its own when no scored id is attributable.

    Here the base log names none of the scored tests -- a parser gap or a spelling the
    lists do not carry -- so the audit assesses nothing and stays coherent. The grader's
    own `resolved: true` on an unmodified tree is still a fact, and it is not the audit's
    invariant restated: the audit never reads `resolved`.
    """
    statuses = {"no-fix": {"some_unscored_helper (tests.test_mod.Tests)": "PASSED"},
                "gold": {UNITTEST_FIX: "PASSED"}}
    control = decide(_row(), _reports(no_fix_resolved=True), statuses)
    assert control.audit.verdict == COHERENT
    assert control.verdict == METADATA_INCONSISTENT
    assert [reason.code for reason in control.reasons] == ["negative_control_resolved"]


def test_a_reference_patch_that_does_not_resolve_is_positive_control_failed():
    """A usable run on coherent metadata whose gold half misses: the patch, not the lists.

    This is the outcome the old boolean could not separate from `metadata_inconsistent`:
    the control proved nothing about the harness because the fix itself did not land.
    """
    control = decide(_row(), _reports(gold_resolved=False), _statuses(gold="FAILED"))
    assert control.verdict == POSITIVE_CONTROL_FAILED
    assert [(reason.code, reason.half) for reason in control.reasons] == [
        ("positive_control_not_resolved", "gold")]
    assert control.halves["gold"]["resolved"] is False


def test_a_run_that_parsed_no_test_at_all_is_harness_failed():
    """No status map, no evidence: neither the lists nor the patch may be blamed."""
    control = decide(_row(), _reports(no_fix_resolved=False, gold_resolved=False),
                     {"no-fix": {}, "gold": {}})
    assert control.verdict == HARNESS_FAILED
    assert [(reason.code, reason.half) for reason in control.reasons] == [
        ("no_usable_status_map", "no-fix"), ("no_usable_status_map", "gold")]


def test_one_half_without_a_status_map_is_enough_to_refuse_as_harness_failed():
    """The verdict compares two halves: the one that parsed nothing makes it unsound."""
    control = decide(_row(), _reports(), {"no-fix": _statuses()["no-fix"], "gold": {}})
    assert control.verdict == HARNESS_FAILED
    assert [(reason.code, reason.half) for reason in control.reasons] == [
        ("no_usable_status_map", "gold")]


def test_a_patch_that_did_not_apply_is_harness_failed_not_a_failed_positive_control():
    """`resolved: false` after a failed `git apply` is orchestration, not a patch that missed."""
    control = decide(_row(), _reports(gold_resolved=False, gold_applied=False), _statuses())
    assert control.verdict == HARNESS_FAILED
    assert [(reason.code, reason.half) for reason in control.reasons] == [
        ("patch_not_applied", "gold")]
    assert control.halves["gold"]["patch_successfully_applied"] is False


# --------------------------------------------------------------------------------------
# precedence, when two conditions hold at once
# --------------------------------------------------------------------------------------
_UNSCORED_ROW = _row(test_patch=(
    "diff --git a/tests/test_mod.py b/tests/test_mod.py\n"
    "--- a/tests/test_mod.py\n"
    "+++ b/tests/test_mod.py\n"
    "@@ -10,3 +10,4 @@ def test_never_scored():\n"
    "     assert True\n"
    "+    assert 2 == 2\n"
))


@pytest.mark.parametrize("row, reports, statuses, expected", [
    # Two conditions at once, and the verdict each must yield. Order, and why:
    pytest.param(_UNSCORED_ROW, _reports(gold_resolved=False), {"no-fix": {}, "gold": {}},
                 HARNESS_FAILED, id="no-evidence-outranks-an-inconsistent-metadata"),
    pytest.param(_UNSCORED_ROW, _reports(gold_resolved=False), _statuses(),
                 METADATA_INCONSISTENT, id="inconsistent-metadata-outranks-a-missed-gold"),
    pytest.param(_row(), _reports(no_fix_resolved=True, gold_resolved=False),
                 _statuses(), METADATA_INCONSISTENT, id="a-base-resolve-outranks-a-missed-gold"),
    pytest.param(_row(), _reports(gold_resolved=False), _statuses(),
                 POSITIVE_CONTROL_FAILED, id="a-missed-gold-on-coherent-metadata"),
    pytest.param(_row(), _reports(), _statuses(), CONTROLLED, id="the-one-passing-verdict"),
])
def test_precedence_is_explicit_when_two_conditions_hold_at_once(row, reports, statuses, expected):
    assert decide(row, reports, statuses).verdict == expected


def test_the_reasons_of_a_refused_control_name_every_half_that_missed():
    """A reader of a refused control must not have to re-run it to learn the other half failed."""
    control = decide(_UNSCORED_ROW, _reports(gold_resolved=False), _statuses())
    assert control.verdict == METADATA_INCONSISTENT
    assert [reason.code for reason in control.reasons] == [
        "unscored_test_patch_test", "positive_control_not_resolved"]


def test_a_row_the_audit_cannot_assess_is_refused_never_controlled():
    """An absence of data is not a pass (#151 user story 30).

    The audit answers `insufficient_evidence` here, not `metadata_inconsistent`: the row
    declares no scored list, so no invariant could be evaluated. The control still refuses,
    and the reason carries the audit's own verdict so the gap is never read as a violation.
    """
    row = {"instance_id": "example__example-3", "test_patch": _row()["test_patch"]}
    control = decide(row, _reports(), _statuses())
    assert control.audit.verdict != COHERENT
    assert control.verdict == METADATA_INCONSISTENT
    assert [reason.code for reason in control.reasons] == ["scored_lists"]
    assert "insufficient_evidence" in control.reasons[0].detail


def test_the_control_never_edits_what_it_was_given():
    row, reports, statuses = _UNSCORED_ROW, _reports(no_fix_resolved=True), _statuses()
    before = json.dumps([row, reports, statuses], sort_keys=True)
    decide(row, reports, statuses)
    assert json.dumps([row, reports, statuses], sort_keys=True) == before


# --------------------------------------------------------------------------------------
# the archived instance this exists for
# --------------------------------------------------------------------------------------
# The container lane's output, gitignored, so a clean clone has none of it. The same
# `TE_NATIVE_RUN_ROOT` override the Docker suite's conftest uses lets a worktree -- which
# cannot hold a gitignored run artefact -- read the checkout that does.
_ARCHIVED_INSTANCE = "django__django-7530"
_RUN_ROOT = os.environ.get("TE_NATIVE_RUN_ROOT") or os.path.join(_REPO, ".native-runs")
_ARCHIVED_ROW = os.path.join(_RUN_ROOT, "te136-inputs", "single-grading.json")
_ARCHIVED_REPORTS = os.path.join(_RUN_ROOT, "te136-grading-controls", "reports.json")

UNSCORED_TEST = "tests/migrations/test_commands::test_makemigrations_consistency_checks_respect_routers"
FAIL_TO_PASS_AT_BASE = ("test_squashmigrations_initial_attribute "
                        "(migrations.test_commands.SquashMigrationsTests)")


def _archived():
    """The two archived artefacts, or a skip that names the one this checkout lacks."""
    missing = [path for path in (_ARCHIVED_ROW, _ARCHIVED_REPORTS) if not os.path.exists(path)]
    if missing:
        pytest.skip("the archived django__django-7530 control (its two logs and the "
                    "reports.json that carries their test statuses) is not in this "
                    "checkout: " + ", ".join(missing) + " is missing. Point "
                    "TE_NATIVE_RUN_ROOT at a checkout whose experiments/.native-runs holds "
                    "it; see docs/benchmark/te-workload-136/README.md")
    with open(_ARCHIVED_ROW, encoding="utf-8") as handle:
        row = json.load(handle)[_ARCHIVED_INSTANCE]
    with open(_ARCHIVED_REPORTS, encoding="utf-8") as handle:
        reports = json.load(handle)
    return row, reports, {half: report_statuses(report) for half, report in reports.items()}


def test_the_archived_django_7530_control_is_metadata_inconsistent_with_both_reasons():
    """The published controls, decided: the metadata is what is wrong, not the harness.

    Both halves report `resolved: true`, so the bare boolean said only "not passed". The
    verdict names the cause and both facts behind it -- the test the `test_patch` modifies
    that no scored list carries, and the `FAIL_TO_PASS` test that already passes on the
    unmodified tree -- and the gate stays refused.
    """
    row, reports, statuses = _archived()
    control = decide(row, reports, statuses)

    assert control.verdict == METADATA_INCONSISTENT
    assert control.halves["no-fix"]["resolved"] is True      # the published false success
    assert control.halves["gold"]["resolved"] is True

    codes = [reason.code for reason in control.reasons]
    # The ticket's two reasons, then the third fact the run adds on top of them.
    assert set(codes) >= {"unscored_test_patch_test", "fail_to_pass_passes_at_base"}
    assert codes == ["unscored_test_patch_test", "fail_to_pass_passes_at_base",
                     "negative_control_resolved"]
    assert control.reasons[0].detail == UNSCORED_TEST + " (decorated)"
    assert control.reasons[1].detail == FAIL_TO_PASS_AT_BASE
    assert control.reasons[2].half == "no-fix"

    # Delegated, not restated: these are the audit's own verdict and violations on the row.
    assert control.audit.verdict == AUDIT_INCONSISTENT
    assert control.audit.violations == ("unscored_test_patch_test",
                                       "fail_to_pass_passes_at_base")


# --------------------------------------------------------------------------------------
# what control.json says, and what a re-run may not lose
# --------------------------------------------------------------------------------------
_PUBLISHED = os.path.join(_REPO, "..", "docs", "benchmark", "te-workload-136",
                          "grading-control.json")
_FIXTURE = os.path.join(_REPO, "tests", "fixtures", "django_7530_grading.json")
_PUBLISHED_DERIVED = os.path.join(_REPO, "..", "docs", "benchmark", "te-workload-136",
                                  "grading-control-derived-v1.json")
_BINDING_KEYS = ("grading_manifest_bound", "grading_profile_id", "selection_sha256",
                 "parent_selection_sha256", "grading_rows_sha256")


def test_a_missed_gold_on_a_bound_profile_is_still_the_positive_control():
    """Binding a derived profile does not turn a fix that missed into a metadata problem."""
    control = decide(_row(), _reports(gold_resolved=False), _statuses(),
                     binding={"profile_id": "te-example-grading-v1"})
    assert control.verdict == POSITIVE_CONTROL_FAILED
    assert control.profile_id == "te-example-grading-v1"


def test_the_legacy_boolean_still_means_exactly_what_it_meant():
    """`controls_passed` is kept as the same conjunction; the verdict is what is added."""
    assert controls_passed(_reports()) is True
    assert controls_passed(_reports(no_fix_resolved=True)) is False
    assert controls_passed(_reports(gold_resolved=False)) is False
    assert controls_passed(_reports(gold_applied=False)) is False


@pytest.mark.parametrize("path", [_PUBLISHED, _PUBLISHED_DERIVED],
                         ids=["official", "derived"])
def test_reassessing_a_control_keeps_annotations_but_not_old_artifact_identities(path):
    """A new decision may keep annotations; only its own run can supply artifact hashes."""
    with open(path, encoding="utf-8") as handle:
        published = json.load(handle)
    bound = published.get("grading_manifest_bound") is True
    reports = published["reports"]
    row = _derived_row() if bound else _official_row()
    binding = _binding_of(published) if bound else None
    control = decide(row, reports,
                     {half: report_statuses(report) for half, report in reports.items()},
                     binding=binding)
    summary = run_summary(published["instance_id"], published["official_image_id"],
                          published["official_repo_digests"], published["grader_image"],
                          reports, binding=binding)
    document = control_document(published, summary, control)

    assert "artifact_sha256" not in document
    assert "raw_artifacts_root" not in document
    for key in published.keys() - {"artifact_sha256", "raw_artifacts_root"}:
        assert json.dumps(document[key], sort_keys=True) == json.dumps(published[key],
                                                                       sort_keys=True), key
    # Which profile was judged is always stated, on the official document too.
    assert set(_BINDING_KEYS) <= set(document)
    assert document["grading_manifest_bound"] is bound
    assert document["verdict"] == (CONTROLLED if bound else METADATA_INCONSISTENT)


def test_a_control_refuses_used_output_before_starting_any_container(tmp_path):
    """A replay cannot overwrite the logs an existing control's hashes identify."""
    out = tmp_path / "archived-control"
    out.mkdir()
    evidence = {"control.json": b'{"artifact_sha256":{"gold.log":"old-hash"}}\n',
                "gold.log": b"the previous control's log\n"}
    for name, content in evidence.items():
        (out / name).write_bytes(content)
    script = os.path.join(_REPO, "scripts", "check_te_grading_control.py")
    completed = subprocess.run(
        [sys.executable, script, "--grading", "not-read.json", "--instance", "example__example-1",
         "--out", str(out), "--grader-image", "not-started"],
        capture_output=True, text=True)
    assert completed.returncode == 2
    assert "--out must be empty" in completed.stderr
    assert {path.name: path.read_bytes() for path in out.iterdir()} == evidence


def test_a_control_accepts_a_precreated_empty_directory(tmp_path):
    from experiments.scripts.check_te_grading_control import prepare_output

    out = tmp_path / "control"
    out.mkdir()
    assert prepare_output(out) == out
    assert list(out.iterdir()) == []


def test_new_artifact_hashes_replace_old_proof_when_logs_change(tmp_path):
    from experiments.scripts.check_te_grading_control import artifact_evidence

    names = ('eval.sh', 'gold.diff', 'probe.diff', 'no-fix.log', 'gold.log', 'reports.json')
    for name in names:
        (tmp_path / name).write_bytes(("old " + name).encode())
    previous = artifact_evidence(tmp_path)
    (tmp_path / "gold.log").write_bytes(b"new control's log")
    current = artifact_evidence(tmp_path)
    assert current["artifact_sha256"]["gold.log"] != previous["artifact_sha256"]["gold.log"]
    assert "control.json" not in current["artifact_sha256"]  # no self-referential digest
    summary = run_summary("example__example-1", None, None, None, _reports())
    summary.update(current)
    control = decide(_row(), _reports(), _statuses())
    document = control_document(previous, summary, control)
    assert document["artifact_sha256"] == current["artifact_sha256"]
    assert document["raw_artifacts_root"] == str(tmp_path)


def test_a_document_is_built_from_nothing_when_the_destination_is_empty():
    """No previous document, no problem: the run's keys and the verdict, nothing invented."""
    reports = _reports()
    summary = run_summary("example__example-1", None, None, None, reports)
    control = decide(_row(), reports, _statuses())
    document = control_document(None, summary, control)
    assert set(document) == set(summary) | {"verdict", "reasons", "halves"}
    assert set(_BINDING_KEYS) <= set(document)
    assert document["verdict"] == CONTROLLED
    assert document["reasons"] == []


def test_a_report_becomes_the_status_map_of_its_log():
    """`tests_status` buckets every SCORED test into success/failure, per list.

    That is the log's own answer, recorded by the grader, and it is the only map the
    published report carries: the parse of the whole log is not published.
    """
    report = {"tests_status": {"FAIL_TO_PASS": {"success": [], "failure": [UNITTEST_FIX]},
                               "PASS_TO_PASS": {"success": [UNITTEST_STILL], "failure": []}}}
    assert report_statuses(report) == {UNITTEST_FIX: "FAILED", UNITTEST_STILL: "PASSED"}
    assert report_statuses({"resolved": False}) == {}


@pytest.mark.parametrize("verdict, expected", [
    (CONTROLLED, 0),
    (METADATA_INCONSISTENT, 1),
    (POSITIVE_CONTROL_FAILED, 1),
    (HARNESS_FAILED, 1),
])
def test_the_process_exits_zero_only_for_controlled(verdict, expected):
    """The published lane has always refused with 1; a named verdict does not add codes."""
    assert exit_code(Control("example__example-1", verdict)) == expected


# --------------------------------------------------------------------------------------
# which profile was judged: the official lists, or the derived ones that correct them
# --------------------------------------------------------------------------------------
# `grading_audit` NAMES the violation (`unscored_test_patch_test`,
# `fail_to_pass_passes_at_base`) and `derive_te_grading` CORRECTS it in a derived profile.
# The control must say which of the two it judged, because the same two runs mean opposite
# things under each: an unmodified tree that resolves is a broken instance on the official
# row and a broken run on the derived one.
def _official_row():
    with open(_FIXTURE, encoding="utf-8") as handle:
        return json.load(handle)


def _derived_row():
    from scripts.derive_te_grading import apply_django_fix
    return apply_django_fix(_official_row())


def _binding_of(published):
    return {"profile_id": published["grading_profile_id"],
            "selection_sha256": published["selection_sha256"],
            "parent_selection_sha256": published["parent_selection_sha256"],
            "grading_rows_sha256": published["grading_rows_sha256"]}


def test_the_published_official_profile_is_metadata_inconsistent_unnamed_as_it_is():
    """No derived manifest bound, and the official row reproduces the anomaly.

    The row and the reports are both committed, so this case never skips: it is the
    published observation, and the reason's detail has to say which profile produced it.
    """
    with open(_PUBLISHED, encoding="utf-8") as handle:
        published = json.load(handle)
    reports = published["reports"]
    control = decide(_official_row(), reports,
                     {half: report_statuses(report) for half, report in reports.items()})

    assert control.verdict == METADATA_INCONSISTENT
    assert control.profile_id is None
    assert [reason.code for reason in control.reasons] == [
        "unscored_test_patch_test", "fail_to_pass_passes_at_base", "negative_control_resolved"]
    assert "official" in control.reasons[2].detail
    # This fixture is committed: the decorated-test contract is checked even without archives.
    assert control.reasons[0].detail == UNSCORED_TEST + " (decorated)"


def test_the_published_derived_profile_is_controlled():
    """The authorised correction, judged: the same two runs now pass, on the derived row.

    `apply_django_fix` puts the modified regression test in `FAIL_TO_PASS` and moves the
    test that already passed into `PASS_TO_PASS`, so the unmodified tree no longer
    resolves and the reference patch does. Both halves are the committed derived report.
    """
    with open(_PUBLISHED_DERIVED, encoding="utf-8") as handle:
        published = json.load(handle)
    reports = published["reports"]
    control = decide(_derived_row(), reports,
                     {half: report_statuses(report) for half, report in reports.items()},
                     binding=_binding_of(published))

    assert control.verdict == CONTROLLED
    assert control.reasons == ()
    assert control.profile_id == published["grading_profile_id"]
    assert control.halves["no-fix"]["resolved"] is False
    assert control.halves["gold"]["resolved"] is True


def test_the_audit_judges_the_row_the_containers_were_given():
    """The link between the two modules, as behaviour: name it, then correct it.

    On the official row the audit refuses (`unscored_test_patch_test`, and
    `fail_to_pass_passes_at_base` once the log is available); on the derived row it is
    coherent. The control reports the audit's verdict for the row in force, so a reader
    can see which vocabulary applied to which profile.
    """
    with open(_PUBLISHED, encoding="utf-8") as handle:
        official_reports = json.load(handle)["reports"]
    with open(_PUBLISHED_DERIVED, encoding="utf-8") as handle:
        derived_published = json.load(handle)
    derived_reports = derived_published["reports"]

    official = decide(_official_row(), official_reports,
                      {half: report_statuses(report)
                       for half, report in official_reports.items()})
    derived = decide(_derived_row(), derived_reports,
                     {half: report_statuses(report) for half, report in derived_reports.items()},
                     binding=_binding_of(derived_published))

    assert official.audit.verdict == AUDIT_INCONSISTENT
    assert official.audit.violations == ("unscored_test_patch_test",
                                        "fail_to_pass_passes_at_base")
    assert derived.audit.verdict == COHERENT
    assert derived.audit.violations == ()


def test_a_bound_profile_that_still_resolves_at_base_is_named_by_its_profile():
    """A derived profile that does not discriminate is still `metadata_inconsistent`.

    The distinction from the official case is the reason's detail, not the verdict: with a
    manifest bound, the reader has to know which profile failed to separate the two halves.
    """
    with open(_PUBLISHED_DERIVED, encoding="utf-8") as handle:
        published = json.load(handle)
    reports = json.loads(json.dumps(published["reports"]))
    reports["no-fix"]["resolved"] = True
    control = decide(_derived_row(), reports,
                     {half: report_statuses(report) for half, report in reports.items()},
                     binding=_binding_of(published))

    assert control.verdict == METADATA_INCONSISTENT
    assert published["grading_profile_id"] in control.reasons[0].detail
    assert [reason.code for reason in control.reasons] == ["negative_control_resolved"]


# --------------------------------------------------------------------------------------
# every reason says something a reader can check
# --------------------------------------------------------------------------------------
# Two ways to reach the audit's vocabulary: a row the audit refuses, and a row it cannot
# assess. Both go through the public `audit_row`, so the codes below are the audit's own
# and not a list this test keeps in parallel.
_AUDIT_ROWS = {
    "an empty FAIL_TO_PASS": {"instance_id": "example__example-2", "repo": "example/example",
                              "test_patch": "", "FAIL_TO_PASS": "[]",
                              "PASS_TO_PASS": '["test_still_passing (tests.test_mod.Tests)"]'},
    "one test in both lists": _row(PASS_TO_PASS='["test_the_fix (tests.test_mod.Tests)"]'),
    "a test patch nothing scores": _row(
        test_patch="diff --git a/tests/test_mod.py b/tests/test_mod.py\n"
                   "--- a/tests/test_mod.py\n"
                   "+++ b/tests/test_mod.py\n"
                   "@@ -9,3 +9,4 @@ def test_untouched():\n"
                   "     def test_added_sibling():\n"
                   "+        assert True\n"),
    "no scored lists at all": {"instance_id": "example__example-3", "repo": "example/example"},
}


def test_every_code_the_audit_can_hand_the_control_is_rendered_with_a_detail():
    """A named verdict whose reasons are bare names is half a verdict.

    The audit's refusals and gaps arrive as codes, and the control has to turn each into a
    detail a reader can check. The four names below are the audit's own; each is rendered
    through the control and must come back with something non-empty.
    """
    seen = {}
    for label, row in _AUDIT_ROWS.items():
        verdict = audit_row(row)
        for code in (*verdict.violations, *verdict.not_assessed):
            seen.setdefault(code, []).append(label)
    for code in (EMPTY_FAIL_TO_PASS, FAIL_TO_PASS_ALSO_PASSES_TO_PASS, UNSCORED_TEST_PATCH_TEST,
                 SCORED_LISTS):
        assert code in seen, f"no case above reaches {code}"
        verdict = audit_row(_AUDIT_ROWS[seen[code][0]])
        detail = _audit_reason(code, verdict).detail
        assert detail.strip(), f"{code} reached the control with an empty detail"


def test_a_code_no_detail_was_written_for_still_states_what_it_is():
    """The fallback is the guarantee: a code added to the audit tomorrow is not silently blank."""
    reason = _audit_reason("an_invariant_added_tomorrow", audit_row(_row()))
    assert reason.detail.strip()
    assert "an_invariant_added_tomorrow" in reason.detail


def test_an_empty_fail_to_pass_reaches_the_verdict_with_a_detail_beside_it():
    """The measured defect: `empty_fail_to_pass` fell through to `detail=""`."""
    control = decide(_AUDIT_ROWS["an empty FAIL_TO_PASS"], _reports(), _statuses())
    # That row declares no test patch either, so the audit also reports the gap it cannot fill;
    # the point is the refused invariant, not the number of reasons.
    reported = {reason.code: reason.detail for reason in control.reasons}
    assert EMPTY_FAIL_TO_PASS in reported
    assert reported[EMPTY_FAIL_TO_PASS].strip(), "the reason states its name and nothing else"
