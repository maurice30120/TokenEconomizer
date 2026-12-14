"""The derived grading binding refuses drift before any Docker container starts."""
import json
from pathlib import Path

import pytest

from scripts.check_te_grading_control import bind_grading
from scripts.derive_te_grading import (OFFICIAL_MANIFEST, ROOT, PROFILE_ID, TARGET_INSTANCE,
                                       apply_django_fix, check_outputs, digest,
                                       derived_selection_sha256, grading_fields_sha256,
                                       verify_grading_binding, write_private)

FIXTURE = Path(__file__).parent / 'fixtures' / 'django_7530_grading.json'
INSTANCE = 'django__django-7530'
OTHER = 'django__django-11099'
PARENT = 'a' * 64


def grading_rows():
    return {INSTANCE: apply_django_fix(json.loads(FIXTURE.read_text()))}


def other_row():
    """A second included task: synthetic grading fields, no answer key involved."""
    return {'repo': 'django/django', 'base_commit': '1' * 40,
            'environment_setup_commit': '2' * 40, 'version': '4.0',
            'test_patch': 'SYNTHETIC_TEST_PATCH',
            'FAIL_TO_PASS': json.dumps(['test_other_regression (app.tests.Other)']),
            'PASS_TO_PASS': json.dumps(['test_other_baseline (app.tests.Other)'])}


def two_task_rows():
    rows = grading_rows()
    rows[OTHER] = other_row()
    return rows


def derived_manifest(rows):
    tasks = [{'instance_id': ident, 'grader_fields_sha256': grading_fields_sha256(row)}
             for ident, row in rows.items()]
    manifest = {
        'sources': {'verified_canonical_rows_sha256': 'b' * 64},
        'order': 'exact groups arrays from the historical workload',
        'seeds': [0, 1, 2],
        'arms': ['baseline', 'inject-only', 'code-memory-only', 'code-memory-microskills'],
        'state': 'fresh per run/repo/arm/seed', 'split': {'learning_prefix_tasks': 0},
        'cadence': {'historical_reference': 5},
        'sequences': [{'repo': 'django/django', 'tasks': tasks}],
        'derived_label': {'official_comparable_score': False},
        'grading_profile': {'profile_id': PROFILE_ID, 'instance_id': TARGET_INSTANCE,
                            'parent_selection_sha256': PARENT, 'changes': []},
        'grading_rows_sha256': digest(rows)
    }
    return seal(manifest)


def seal(manifest):
    """Recompute the selection fingerprint, so only the intended check can fail."""
    manifest['selection_sha256'] = derived_selection_sha256(manifest)
    return manifest


def task_of(manifest, instance):
    tasks = [task for sequence in manifest['sequences'] for task in sequence['tasks']
             if task['instance_id'] == instance]
    assert len(tasks) == 1
    return tasks[0]


def test_bound_manifest_publishes_both_fingerprints():
    rows = grading_rows()
    manifest = derived_manifest(rows)
    binding = verify_grading_binding(rows, manifest, INSTANCE)
    assert binding == {'profile_id': PROFILE_ID,
                       'selection_sha256': manifest['selection_sha256'],
                       'parent_selection_sha256': PARENT,
                       'grading_rows_sha256': digest(rows)}
    assert binding['selection_sha256'] != binding['parent_selection_sha256']


def test_other_included_task_binds_on_its_own_hash():
    """The profile corrects one row, but its mapping covers every selected task."""
    rows = two_task_rows()
    manifest = derived_manifest(rows)
    binding = verify_grading_binding(rows, manifest, OTHER)
    assert binding['profile_id'] == PROFILE_ID
    assert binding['grading_rows_sha256'] == digest(rows)
    assert binding['selection_sha256'] == manifest['selection_sha256']


def test_changed_grading_rows_are_refused():
    rows = grading_rows()
    manifest = derived_manifest(rows)
    rows[INSTANCE]['PASS_TO_PASS'] = json.dumps(['test_other (x.Y)'])
    with pytest.raises(ValueError):
        verify_grading_binding(rows, manifest, INSTANCE)


def test_changed_selection_fingerprint_is_refused():
    rows = grading_rows()
    manifest = derived_manifest(rows)
    manifest['selection_sha256'] = '0' * 64
    with pytest.raises(ValueError):
        verify_grading_binding(rows, manifest, INSTANCE)


def test_foreign_profile_identity_is_refused():
    rows = grading_rows()
    manifest = derived_manifest(rows)
    manifest['grading_profile']['profile_id'] = 'te277-some-other-profile-v1'
    with pytest.raises(ValueError):
        verify_grading_binding(rows, seal(manifest), INSTANCE)


def test_manifest_without_a_profile_is_refused():
    rows = grading_rows()
    manifest = derived_manifest(rows)
    manifest.pop('grading_profile')
    with pytest.raises(ValueError):
        verify_grading_binding(rows, manifest, INSTANCE)


def test_profile_must_define_the_known_correction():
    """A grading file may only bind to the correction this profile exists to define."""
    rows = two_task_rows()
    manifest = derived_manifest(rows)
    manifest['grading_profile']['instance_id'] = OTHER
    with pytest.raises(ValueError, match='profile must define'):
        verify_grading_binding(rows, seal(manifest), OTHER)


def test_requested_task_must_be_in_the_grading_mapping():
    rows = grading_rows()
    manifest = derived_manifest(rows)
    with pytest.raises(ValueError, match='not in the grading mapping'):
        verify_grading_binding(rows, manifest, OTHER)


def test_requested_task_must_appear_exactly_once_in_the_manifest():
    rows = two_task_rows()
    manifest = derived_manifest(rows)
    manifest['sequences'][0]['tasks'] = [task for task in manifest['sequences'][0]['tasks']
                                         if task['instance_id'] != OTHER]
    with pytest.raises(ValueError, match='exactly once'):
        verify_grading_binding(rows, seal(manifest), OTHER)


def test_duplicated_requested_task_is_refused():
    rows = two_task_rows()
    manifest = derived_manifest(rows)
    manifest['sequences'][0]['tasks'].append(dict(task_of(manifest, OTHER)))
    with pytest.raises(ValueError, match='exactly once'):
        verify_grading_binding(rows, seal(manifest), OTHER)


def test_target_task_hash_must_match_the_graded_row():
    rows = grading_rows()
    manifest = derived_manifest(rows)
    task_of(manifest, INSTANCE)['grader_fields_sha256'] = 'd' * 64
    with pytest.raises(ValueError):
        verify_grading_binding(rows, seal(manifest), INSTANCE)


def test_other_task_hash_must_match_its_graded_row():
    rows = two_task_rows()
    manifest = derived_manifest(rows)
    task_of(manifest, OTHER)['grader_fields_sha256'] = 'd' * 64
    with pytest.raises(ValueError, match='grader fields differ'):
        verify_grading_binding(rows, seal(manifest), OTHER)


def test_target_task_must_be_in_the_manifest():
    rows = grading_rows()
    manifest = derived_manifest(rows)
    manifest['sequences'][0]['tasks'] = [{'instance_id': 'django__django-9999',
                                          'grader_fields_sha256': 'c' * 64}]
    with pytest.raises(ValueError):
        verify_grading_binding(rows, seal(manifest), INSTANCE)


def test_missing_manifest_file_is_refused_instead_of_falling_back(tmp_path):
    grading = tmp_path / 'grading.json'
    grading.write_text(json.dumps(grading_rows()))
    with pytest.raises(SystemExit):
        bind_grading(grading, tmp_path / 'absent-manifest.json', INSTANCE)


def test_cli_seam_returns_the_binding_of_a_valid_pair(tmp_path):
    rows = grading_rows()
    grading = tmp_path / 'grading.json'
    grading.write_text(json.dumps(rows))
    manifest = tmp_path / 'manifest.json'
    manifest.write_text(json.dumps(derived_manifest(rows)))
    binding = bind_grading(str(grading), str(manifest), INSTANCE)
    assert binding['grading_rows_sha256'] == digest(rows)


def test_cli_seam_reads_a_path_string_and_refuses_an_unbound_manifest(tmp_path):
    """main() passes args.grading as a string; reading attributes off it raised AttributeError."""
    rows = grading_rows()
    grading = tmp_path / 'grading.json'
    grading.write_text(json.dumps(rows))
    manifest = derived_manifest(rows)
    manifest['grading_rows_sha256'] = 'e' * 64
    manifest_path = tmp_path / 'manifest.json'
    manifest_path.write_text(json.dumps(manifest))
    with pytest.raises(SystemExit, match='grading rows digest'):
        bind_grading(str(grading), str(manifest_path), INSTANCE)


def test_private_grading_output_is_owner_only_and_never_overwritten(tmp_path):
    path = tmp_path / 'grading.json'
    write_private(path, '{}\n')
    assert path.read_text() == '{}\n'
    assert (path.stat().st_mode & 0o077) == 0
    with pytest.raises(FileExistsError):
        write_private(path, '{}\n')


def test_answer_keys_cannot_land_in_a_tracked_path(tmp_path):
    with pytest.raises(ValueError):
        check_outputs(ROOT / 'docs/benchmark/derived-grading.json', tmp_path / 'm.json')
    grading, manifest = check_outputs(tmp_path / 'grading.json', tmp_path / 'm.json')
    assert grading.parent == tmp_path.resolve() and manifest.parent == tmp_path.resolve()


def test_outputs_are_distinct_never_overwritten_and_never_over_an_input(tmp_path):
    grading, manifest = tmp_path / 'grading.json', tmp_path / 'manifest.json'
    with pytest.raises(ValueError):
        check_outputs(grading, grading)
    with pytest.raises(ValueError):
        check_outputs(grading, OFFICIAL_MANIFEST)
    grading.write_text('{}')
    with pytest.raises(ValueError):
        check_outputs(grading, manifest)
    with pytest.raises(ValueError):
        check_outputs(tmp_path / 'other.json', manifest, guarded=[manifest])
