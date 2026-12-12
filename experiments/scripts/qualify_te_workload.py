#!/usr/bin/env python3
"""Freeze #136's selection and check official grader coverage, without any model.

Run inside Docker with pinned dataset exports mounted ONLY in the grader container.
The official grader can fetch requirements at environment_setup_commit during construction.
This checks eval-script construction, not test execution or native learning.
"""
import argparse
import copy
import hashlib
import importlib.metadata
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'experiments'), str(ROOT)]

# One home for the two pinned digests, in the library that reads the same exports for the
# calibration audit; `te_harness` never imports from `scripts/`. `digest` is that module's
# canonical serialisation under the name this script's callers already import.
from te_harness.pinned_exports import (FULL_ROWS_SHA, VERIFIED_ROWS_SHA,  # noqa: E402
                                       canonical_sha256)

digest = canonical_sha256


def load_rows(path, expected):
    rows = json.loads(Path(path).read_text())
    if digest(rows) != expected:
        raise ValueError(f'dataset-drift: {path}')
    return {row['instance_id']: row for row in rows}


def freeze(candidate, historical, verified, full):
    """Verify exact order AND metadata before freezing; never publish answer keys."""
    from te_bench.workloads import swebench_image_tag

    expected = historical['groups']
    actual = {s['repo']: [t['instance_id'] for t in s['tasks']]
              for s in candidate['sequences']}
    if list(actual) != list(expected) or actual != expected:
        raise ValueError('workload-drift: repository/task order differs from TE')
    if candidate['seeds'] != historical['seeds']:
        raise ValueError('seed-drift')
    from te_bench.mechanism_arms import FOUR_ARMS
    if candidate['arms'] != list(FOUR_ARMS):
        raise ValueError('arm-drift')
    out = copy.deepcopy(candidate)
    out.update(status='workload_frozen_execution_unqualified',
               selection_date='2026-12-10', paid_measurement=False)
    out['versions']['grader_qualified_for_this_workload'] = False
    grading_fields = ('repo', 'base_commit', 'environment_setup_commit', 'version',
                      'test_patch', 'FAIL_TO_PASS', 'PASS_TO_PASS')
    for sequence in out['sequences']:
        repo = sequence['repo']
        if sequence['task_count'] != len(expected[repo]):
            raise ValueError(f'count-drift: {repo}')
        for position, task in enumerate(sequence['tasks'], 1):
            ident = task['instance_id']
            source = verified if ident in verified else full
            row = source[ident]
            for key in ('repo', 'base_commit', 'environment_setup_commit', 'version', 'created_at'):
                if task[key] != row[key]:
                    raise ValueError(f'metadata-drift: {ident} {key}')
            if task['repo'] != repo or task['position'] != position or task['historical_position'] != position:
                raise ValueError(f'position-drift: {ident}')
            if task['dataset'] != ('Verified' if ident in verified else 'full'):
                raise ValueError(f'dataset-drift: {ident}')
            task.update(image_tag=swebench_image_tag(ident), image_digest=None,
                        grader_fields_sha256=digest({k: row[k] for k in grading_fields}),
                        problem_statement_sha256=digest(row['problem_statement']))
    if out['total_tasks'] != sum(len(ids) for ids in expected.values()) or out['total_tasks'] != 277:
        raise ValueError('count-drift: expected 277 tasks')
    out['selection_sha256'] = digest({k: out[k] for k in
        ('sources', 'order', 'seeds', 'arms', 'state', 'split', 'cadence', 'sequences')})
    return out


def check_grader(manifest, verified, full):
    """Construct the official eval script for EVERY task, recording failures individually."""
    from swebench.harness.test_spec.test_spec import make_test_spec
    from te_harness.docker_native.arms import native_config

    version = importlib.metadata.version('swebench')
    if version != '3.0.0':
        raise ValueError(f'grader-drift: expected 3.0.0, got {version}')
    tasks = []
    for sequence in manifest['sequences']:
        for task in sequence['tasks']:
            ident = task['instance_id']
            row = verified.get(ident) or full[ident]
            result = {'instance_id': ident, 'repo': sequence['repo'],
                      'position': task['position'], 'version': task['version']}
            try:
                spec = make_test_spec(row)
                script = spec.eval_script
                if not script or not spec.FAIL_TO_PASS:
                    raise ValueError('empty eval script or FAIL_TO_PASS')
                result.update(eval_script_constructed=True,
                              eval_script_sha256=hashlib.sha256(script.encode()).hexdigest())
            except Exception as exc:
                result.update(eval_script_constructed=False,
                              error=f'{type(exc).__name__}: {exc}')
            tasks.append(result)
    return {'schema_version': 1, 'selection_sha256': manifest['selection_sha256'],
            'scope': 'Docker eval-script construction; official grader may fetch setup requirements; no task tests or native agent run',
            'grader_version': version, 'python_version': sys.version.split()[0],
            'paid_model_calls': 0, 'task_tests_executed': 0,
            'eval_scripts_constructed': sum(t['eval_script_constructed'] for t in tasks),
            'task_count': len(tasks), 'tasks': tasks,
            'declared_native_arms': {a: native_config(a) for a in manifest['arms']},
            'effective_native_arms_observed_on_te': False,
            'execution_qualified': False,
            'pending': ['official image digests and initial-code attestation for 277 TE tasks',
                        'official test execution on TE images',
                        'four native arms on TE, effective configuration and cost reconciliation',
                        'inter-task persistence/resume and multiple observed native cycles',
                        'saturation, actual reads, admission and delivery measurements',
                        'paid Vibe model/version, parity and budget decision after #130']}


def write(path, value):
    Path(path).write_text(json.dumps(value, indent=2, ensure_ascii=False) + '\n')


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--candidate', default=str(ROOT / 'docs/benchmark/swebench-cl-136/candidate-manifest.json'))
    ap.add_argument('--historical', default=str(ROOT / 'experiments/workloads/swebench.json'))
    ap.add_argument('--verified', required=True)
    ap.add_argument('--full', required=True)
    ap.add_argument('--out-dir', required=True)
    args = ap.parse_args()
    verified = load_rows(args.verified, VERIFIED_ROWS_SHA)
    full = load_rows(args.full, FULL_ROWS_SHA)
    candidate = json.loads(Path(args.candidate).read_text())
    historical_path = Path(args.historical)
    if hashlib.sha256(historical_path.read_bytes().replace(b'\r\n', b'\n')).hexdigest() != candidate['sources']['historical_sha256_lf']:
        raise ValueError('workload-drift: historical source bytes changed')
    manifest = freeze(candidate, json.loads(historical_path.read_text()), verified, full)
    report = check_grader(manifest, verified, full)
    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    write(out / 'manifest.json', manifest)
    write(out / 'grader-preflight.json', report)
    print(json.dumps({k: report[k] for k in ('task_count', 'eval_scripts_constructed', 'execution_qualified', 'paid_model_calls')}))
    return 0 if report['eval_scripts_constructed'] == report['task_count'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
