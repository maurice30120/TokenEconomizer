"""Replay bound controls for diagnostic Vibe runs. Never changes the strict verdict."""
import hashlib
import json
import re

from .grading_audit import (FAIL_TO_PASS_PASSES_AT_BASE, UNSCORED_TEST_PATCH_TEST,
                            scored_tests)
from .grading_control import controls_passed, decide

NO_FIX_PATCH = (
    "diff --git a/TE_NATIVE_PROBE.md b/TE_NATIVE_PROBE.md\n"
    "new file mode 100644\n--- /dev/null\n+++ b/TE_NATIVE_PROBE.md\n"
    "@@ -0,0 +1 @@\n+No source fix attempted.\n"
)

# Only these audit findings can coexist with a discriminating local control.
_WARNINGS = {FAIL_TO_PASS_PASSES_AT_BASE, UNSCORED_TEST_PATCH_TEST}


def _observed_failure(row, statuses, log):
    """Django records a failing subTest under the parent id plus its parameters."""
    fail_to_pass, _ = scored_tests(row)
    candidates = [test for test in fail_to_pass if statuses['gold'].get(test) == 'PASSED']
    if any(statuses['no-fix'].get(test) in ('FAILED', 'ERROR') for test in candidates):
        return True
    if row['repo'] != 'django/django':
        return False
    # SWE-bench 3.0 can drop the parameterised failure. Never infer it from
    # absence alone or from a traceback that merely mentions a test name.
    output = log.read_text(errors='replace').partition('>>>>> Start Test Output')[2]
    output = output.partition('>>>>> End Test Output')[0]
    failures = set(re.findall(r'^(?:FAIL|ERROR): (test\w* \([\w.]+\)) \(\w+=.+\)$',
                              output, re.MULTILINE))
    return any(test in failures and test not in statuses['no-fix'] for test in candidates)


def replay_control(directory, grader, key, manifest, image_id):
    """Read check_te_grading_control.py's private output and score both logs again."""
    document = json.loads((directory / 'control.json').read_text())
    expected = {
        'instance_id': key,
        'official_image_id': image_id,
        'grading_manifest_bound': True,
        'grading_profile_id': manifest['grading_profile']['profile_id'],
        'selection_sha256': manifest['selection_sha256'],
        'grading_rows_sha256': manifest['grading_rows_sha256'],
    }
    for field, value in expected.items():
        if not value or document.get(field) != value:
            raise ValueError(f'control mismatch: {field}')
    hashes = document['artifact_sha256']
    for name in ('eval.sh', 'probe.diff', 'gold.diff', 'no-fix.log', 'gold.log', 'reports.json'):
        if hashlib.sha256((directory / name).read_bytes()).hexdigest() != hashes[name]:
            raise ValueError(f'control artifact changed: {name}')

    row = grader.rows[key]
    if (directory / 'probe.diff').read_text() != NO_FIX_PATCH:
        raise ValueError('negative control must only add the marker file')
    if (directory / 'gold.diff').read_text() != row['patch']:
        raise ValueError('reference patch differs from bound grading row')
    if (directory / 'eval.sh').read_text() != grader.eval_script(key):
        raise ValueError('control script differs from current evaluation script')
    reports = {}
    for half, patch in [('no-fix', 'probe.diff'), ('gold', 'gold.diff')]:
        _, reports[half] = grader.score(key, (directory / patch).read_text(),
                                        directory / f'{half}.log')
    if reports != json.loads((directory / 'reports.json').read_text()):
        raise ValueError('control reports differ from replay')
    if not controls_passed(reports):
        raise ValueError('negative and positive controls do not discriminate')
    statuses = grader.control_statuses(key, {h: directory / f'{h}.log' for h in reports})
    if not _observed_failure(row, statuses, directory / 'no-fix.log'):
        raise ValueError('no scored regression changed from failure to success')
    control = decide(row, reports, statuses, binding={'profile_id': expected['grading_profile_id']})
    if any(reason.code not in _WARNINGS for reason in control.reasons):
        raise ValueError(f'control refused: {control.reasons}')
    return {**expected, 'strict_verdict': control.verdict,
            'warnings': [reason.as_dict() for reason in control.reasons],
            'artifact_sha256': hashes}
