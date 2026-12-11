"""The frozen selection must refuse drift before any task or paid request."""
import copy
import json

import pytest

from scripts.qualify_te_workload import ROOT, digest, freeze


@pytest.fixture()
def selection():
    candidate = json.loads((ROOT / 'docs/benchmark/swebench-cl-136/candidate-manifest.json').read_text())
    historical = json.loads((ROOT / 'experiments/workloads/swebench.json').read_text())
    verified, full = {}, {}
    # Metadata from the selection; synthetic answer keys only for drift tests.
    for sequence in candidate['sequences']:
        for task in sequence['tasks']:
            row = {k: task[k] for k in ('instance_id', 'repo', 'base_commit',
                   'environment_setup_commit', 'version', 'created_at')}
            row.update(test_patch='analyst-only', FAIL_TO_PASS='["fails"]',
                       PASS_TO_PASS='["passes"]', problem_statement='public issue',
                       patch='NEVER PUBLISH THE SOLUTION')
            (verified if task['dataset'] == 'Verified' else full)[task['instance_id']] = row
    return candidate, historical, verified, full


def test_frozen_selection_has_exact_order_and_no_answer_key(selection):
    result = freeze(*selection)
    assert result['total_tasks'] == 277
    assert result['status'] == 'workload_frozen_execution_unqualified'
    assert 'analyst-only' not in json.dumps(result)
    assert 'NEVER PUBLISH THE SOLUTION' not in json.dumps(result)
    assert result == freeze(*selection)


@pytest.mark.parametrize('field', ['version', 'base_commit', 'environment_setup_commit',
                                  'repo', 'position', 'dataset'])
def test_metadata_drift_is_refused(selection, field):
    candidate, historical, verified, full = copy.deepcopy(selection)
    candidate['sequences'][0]['tasks'][0][field] = 'drifted'
    with pytest.raises(ValueError, match='drift'):
        freeze(candidate, historical, verified, full)


def test_reordering_is_refused(selection):
    candidate, historical, verified, full = copy.deepcopy(selection)
    candidate['sequences'][0]['tasks'].reverse()
    with pytest.raises(ValueError, match='workload-drift'):
        freeze(candidate, historical, verified, full)


def test_version_and_grading_changes_change_the_fingerprint(selection):
    before = freeze(*selection)
    candidate, historical, verified, full = copy.deepcopy(selection)
    task = candidate['sequences'][0]['tasks'][0]
    row = (verified if task['dataset'] == 'Verified' else full)[task['instance_id']]
    row['test_patch'] += '\nchanged'
    after = freeze(candidate, historical, verified, full)
    assert after['selection_sha256'] != before['selection_sha256']


def test_published_selection_fingerprint_and_source_match():
    frozen = json.loads((ROOT / 'docs/benchmark/te-workload-136/manifest.json').read_text())
    source = json.loads((ROOT / 'experiments/workloads/swebench.json').read_text())
    assert {s['repo']: [t['instance_id'] for t in s['tasks']] for s in frozen['sequences']} == source['groups']
    assert frozen['selection_sha256'] == digest({k: frozen[k] for k in
        ('sources', 'order', 'seeds', 'arms', 'state', 'split', 'cadence', 'sequences')})
