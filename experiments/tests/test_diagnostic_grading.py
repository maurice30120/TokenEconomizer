"""The diagnostic replay must never convert an ambiguous control into a qualification."""
import hashlib
import json
from types import SimpleNamespace

import pytest

from te_harness.diagnostic_grading import NO_FIX_PATCH, replay_control
from te_harness.grading_control import controls_passed


@pytest.fixture
def case(tmp_path):
    key = "django__django-1"
    row = dict(instance_id=key, repo="django/django", patch="fix", test_patch="",
               FAIL_TO_PASS=["test_fix"], PASS_TO_PASS=["test_other"])
    manifest = dict(grading_profile={"profile_id": "derived"},
                    selection_sha256="selection", grading_rows_sha256="rows")
    reports = {}
    for half, success in [("no-fix", False), ("gold", True)]:
        reports[half] = {
            "resolved": success, "patch_successfully_applied": True,
            "tests_status": {
                "FAIL_TO_PASS": {"success" if success else "failure": ["test_fix"]},
                "PASS_TO_PASS": {"success": ["test_other"]},
            },
        }

    def score(instance, patch, path):
        report = reports[path.stem]
        return report["resolved"], report

    grader = SimpleNamespace(rows={key: row}, eval_script=lambda key: "script", score=score)
    grader.control_statuses = lambda key, logs: {
        "no-fix": {"test_fix": "FAILED"}, "gold": {"test_fix": "PASSED"}}

    def save():
        files = {"eval.sh": "script", "gold.diff": "fix", "probe.diff": NO_FIX_PATCH,
                 "gold.log": "passed", "no-fix.log": "failed",
                 "reports.json": json.dumps(reports)}
        for name, text in files.items():
            (tmp_path / name).write_text(text)
        document = dict(instance_id=key, official_image_id="image", grading_manifest_bound=True,
                        grading_profile_id="derived", selection_sha256="selection",
                        grading_rows_sha256="rows", controls_passed=True,
                        artifact_sha256={k: hashlib.sha256(v.encode()).hexdigest()
                                         for k, v in files.items()})
        (tmp_path / "control.json").write_text(json.dumps(document))

    save()
    return (tmp_path, grader, key, manifest, "image"), reports, save


def test_discriminating_logs_preserve_strict_refusal(case):
    args, reports, _ = case
    assert controls_passed(reports)
    evidence = replay_control(*args)
    assert evidence["strict_verdict"] == "metadata_inconsistent"
    assert evidence["warnings"][0]["code"] == "unscored_test_patch_test"


@pytest.mark.parametrize("half,field,value", [
    ("no-fix", "resolved", True), ("gold", "resolved", False),
    ("no-fix", "patch_successfully_applied", False),
])
def test_summary_boolean_cannot_override_bad_reports(case, half, field, value):
    args, reports, save = case
    reports[half][field] = value
    save()
    with pytest.raises(ValueError):
        replay_control(*args)


def test_missing_test_is_not_an_observed_failure(case):
    args, _, _ = case
    args[1].control_statuses = lambda key, logs: {
        "no-fix": {"test_other": "PASSED"}, "gold": {"test_fix": "PASSED"}}
    with pytest.raises(ValueError, match="no scored regression"):
        replay_control(*args)


def test_control_is_bound_to_image_profile_artifacts_and_replay(case):
    args, reports, _ = case
    directory, grader, key, manifest, image = args
    with pytest.raises(ValueError, match="official_image_id"):
        replay_control(directory, grader, key, manifest, "other")
    with pytest.raises(ValueError, match="grading_rows_sha256"):
        replay_control(directory, grader, key, dict(manifest, grading_rows_sha256="other"), image)
    reports["gold"]["resolved"] = False
    with pytest.raises(ValueError, match="replay"):
        replay_control(*args)
    (directory / "gold.log").write_text("different")
    with pytest.raises(ValueError, match="artifact changed"):
        replay_control(*args)


def test_vibe_only_replays_for_the_bound_local_profile(case, monkeypatch):
    from pathlib import Path
    from te_harness import vibe_swebench as lane
    from te_harness.pinned_exports import canonical_sha256

    args, _, _ = case
    directory, grader, key, manifest, image = args
    row = grader.rows[key]
    fields = ("repo", "base_commit", "environment_setup_commit", "version",
              "test_patch", "FAIL_TO_PASS", "PASS_TO_PASS")
    task = dict(instance_id=key, grader_fields_sha256=canonical_sha256(
        {f: row.get(f) for f in fields}))
    manifest.update(grading_rows_sha256=canonical_sha256(grader.rows),
                    sequences=[dict(tasks=[task])])
    control = directory / "control.json"
    document = json.loads(control.read_text())
    document["grading_rows_sha256"] = manifest["grading_rows_sha256"]
    control.write_text(json.dumps(document))
    root = directory
    (root / key).mkdir()
    for file in root.iterdir():
        if file.is_file():
            file.rename(root / key / file.name)
    monkeypatch.setenv("TE_VIBE_GRADING_CONTROLS", str(root))
    original = Path.read_text

    def read(path, *args, **kwargs):
        if path.name in ("manifest.json", "manifest-derived-v1.json"):
            return json.dumps(manifest)
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", read)
    monkeypatch.setattr(lane.subprocess, "check_output", lambda *a, **kw: image)
    runner = lane.VibeHistoricalSwebenchRunner.__new__(lane.VibeHistoricalSwebenchRunner)
    runner.grader = grader
    runner.begin_stream([task])
    assert runner.grading_profile == "derived"
    assert runner.grading_controls[key]["strict_verdict"] == "metadata_inconsistent"
    manifest["grading_rows_sha256"] = "other"
    with pytest.raises(lane.VibeSwebenchRefusal, match="insufficient_evidence"):
        runner.begin_stream([task])


def test_django_subtest_must_identify_the_scored_parent_in_test_output(tmp_path):
    from te_harness.diagnostic_grading import _observed_failure

    log = tmp_path / "no-fix.log"
    name = "test_ascii_validator (auth_tests.test_validators.UsernameValidatorsTests)"
    row = {"repo": "django/django", "FAIL_TO_PASS": [name]}
    statuses = {"no-fix": {}, "gold": {name: "PASSED"}}
    line = f"FAIL: {name} (invalid='trailingnewline\\n')"
    log.write_text(f"{line}\n>>>>> Start Test Output\n>>>>> End Test Output\n")
    assert not _observed_failure(row, statuses, log)
    log.write_text(f">>>>> Start Test Output\n{line}\n>>>>> End Test Output\n")
    assert _observed_failure(row, statuses, log)
    statuses["no-fix"][name] = "PASSED"
    assert not _observed_failure(row, statuses, log)
