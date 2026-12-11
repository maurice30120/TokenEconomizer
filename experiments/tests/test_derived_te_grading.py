"""The derived grading fix corrects one provenance-pinned row and refuses drift."""
import copy
import json
from pathlib import Path

import pytest

from scripts.derive_te_grading import apply_django_fix

FIXTURE = Path(__file__).parent / 'fixtures' / 'django_7530_grading.json'
INSTANCE = 'django__django-7530'
STALE = 'test_squashmigrations_initial_attribute (migrations.test_commands.SquashMigrationsTests)'
REGRESSION = 'test_makemigrations_consistency_checks_respect_routers (migrations.test_commands.MakeMigrationsTests)'


def scored_tests(row, field):
    """The test ids of a grading field, whether the row stores them as JSON text or a list.

    Not `tests_of`: pytest collects every module-level name starting with `test`.
    """
    value = row[field]
    return json.loads(value) if isinstance(value, str) else list(value)


def with_tests(row, field, names):
    row[field] = json.dumps(names) if isinstance(row[field], str) else list(names)


def original_row():
    row = json.loads(FIXTURE.read_text())
    # Public metadata only; the answer key is synthetic and must survive untouched.
    row.update(problem_statement='django__django-7530 public issue',
               patch='SYNTHETIC_ANSWER_KEY', created_at='2018-01-01T00:00:00Z')
    return row


@pytest.fixture()
def row():
    return original_row()


def test_regression_is_graded_and_stale_test_moves_to_pass_to_pass(row):
    assert scored_tests(row, 'FAIL_TO_PASS') == [STALE]
    result = apply_django_fix(row)
    assert scored_tests(result, 'FAIL_TO_PASS') == [REGRESSION]
    corrected = scored_tests(result, 'PASS_TO_PASS')
    original = scored_tests(row, 'PASS_TO_PASS')
    assert corrected.count(STALE) == 1
    assert len(corrected) == len(original) + 1
    assert set(corrected) == set(original) | {STALE}
    # The original order survives; where that one id lands is not this seam's business.
    assert [name for name in corrected if name in original] == original


@pytest.mark.parametrize('field', ['instance_id', 'repo', 'base_commit', 'environment_setup_commit',
                                   'version', 'test_patch', 'problem_statement', 'patch', 'created_at'])
def test_metadata_outside_the_two_lists_is_preserved(row, field):
    assert apply_django_fix(row)[field] == row[field]


def test_result_is_a_copy_and_the_input_is_never_mutated(row):
    before = copy.deepcopy(row)
    result = apply_django_fix(row)
    assert result is not row
    assert row == before
    assert set(before) <= set(result)
    assert scored_tests(result, 'FAIL_TO_PASS') != scored_tests(before, 'FAIL_TO_PASS')


DRIFT = [
    pytest.param(lambda r: r.update(instance_id='django__django-9999'), id='instance'),
    pytest.param(lambda r: r.update(base_commit='0' * 40), id='base-commit'),
    pytest.param(lambda r: r.update(test_patch=r['test_patch'] + '\n# drift'), id='test-patch'),
    pytest.param(lambda r: r.update(FAIL_TO_PASS='[]'), id='stale-entry-missing'),
    pytest.param(lambda r: with_tests(r, 'FAIL_TO_PASS', [STALE, STALE]), id='stale-entry-duplicated'),
    pytest.param(lambda r: with_tests(r, 'FAIL_TO_PASS', [STALE, 'test_extra (migrations.test_commands.Other)']),
                 id='unexpected-fail-to-pass-entry'),
    pytest.param(lambda r: with_tests(r, 'PASS_TO_PASS', scored_tests(r, 'PASS_TO_PASS')[1:]), id='pass-to-pass-entry-missing'),
    pytest.param(lambda r: with_tests(r, 'PASS_TO_PASS', ['test_other (x.Y)'] + scored_tests(r, 'PASS_TO_PASS')[1:]),
                 id='pass-to-pass-entry-changed'),
    pytest.param(lambda r: r.pop('PASS_TO_PASS'), id='grading-field-missing'),
]


@pytest.mark.parametrize('drift', DRIFT)
def test_grading_drift_is_refused(row, drift):
    drift(row)
    with pytest.raises(ValueError):
        apply_django_fix(row)


def test_second_application_is_refused(row):
    corrected = apply_django_fix(row)
    with pytest.raises(ValueError):
        apply_django_fix(corrected)
