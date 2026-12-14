#!/usr/bin/env python3
"""Documentary inventory only: no runner, grader, model or benchmark execution.

Inputs are the pinned official CL JSON and Verified rows exported as JSON from
the pinned Parquet (pyarrow.parquet.read_table(...).to_pylist()). Gold metadata
and source audits are for analysts only, never for the agent's task context.
"""
import argparse
import ast
import copy
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import re
import sys
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'experiments'), str(ROOT)]

# The two pinned exports are attested by the library that reads them for the calibration, so
# their digests (and the dataset revisions they came from) have exactly one home:
# `te_harness/pinned_exports.py`. One-way: `te_harness` never imports from `scripts/`.
from te_harness.pinned_exports import (FULL_ROWS_SHA, PINNED_EXPORTS,  # noqa: E402
                                       VERIFIED_ROWS_SHA, canonical_sha256)

CL_REV = "74a38a90baace25635f3827ee2f98caff24b3768"
CL_SHA = "91bc39a769b6218419bd44308650e5d2c846ecd3e6f7a6c086f74a37b6db90f7"
HF_REV = PINNED_EXPORTS["te-cl-verified.json"]["revision"]
FULL_REV = PINNED_EXPORTS["te-historical-full.json"]["revision"]


def sha(data):
    return hashlib.sha256(data).hexdigest()


def source_paths(task):
    # Explicit scope: non-test Python files in the reference patch, not reads.
    return [p for p in task['continual_learning']['modified_files']
            if p.endswith('.py') and not re.search(r'(^|/)(tests?|test_[^/]*)(/|$)', p)]


def declarations(data):
    """AST identity of declarations, excluding positions; no code is exported."""
    try:
        tree = ast.parse(data)
    except (SyntaxError, ValueError, UnicodeError):
        return None
    result = {}

    def walk(node, scope=''):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                name = scope + child.name
                result[name] = sha(ast.dump(child, include_attributes=False).encode())
                walk(child, name + '.')
            else:
                walk(child, scope)
    walk(tree)
    return result


def fetch_source(key):
    repo, commit, path = key
    url = f'https://raw.githubusercontent.com/{repo}/{commit}/{path}'
    try:
        with urllib.request.urlopen(url, timeout=40) as response:
            data = response.read()
        return key, {'status': 'ok', 'sha256': sha(data), 'bytes': len(data),
                     'declarations': declarations(data)}
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return key, {'status': 'unavailable', 'reason': str(exc)}


def dump(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + '\n')


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--curriculum', type=Path, required=True)
    ap.add_argument('--verified', type=Path, required=True)
    ap.add_argument('--full', type=Path, required=True,
                    help='Pinned full SWE-bench test rows exported from Parquet as JSON')
    ap.add_argument('--historical', type=Path, default=Path('experiments/workloads/swebench.json'))
    ap.add_argument('--out-dir', type=Path, required=True)
    ap.add_argument('--fetch-base-files', action='store_true',
                    help='Read public source snapshots for adjacent-base stability audit')
    args = ap.parse_args()
    # Git core.autocrlf may rewrite checkout newlines; pin the source LF blob.
    raw = args.curriculum.read_bytes().replace(b'\r\n', b'\n')
    if sha(raw) != CL_SHA:
        raise SystemExit('Curriculum bytes differ from pinned source')
    curriculum = json.loads(raw)
    verified_rows = json.loads(args.verified.read_text())
    if canonical_sha256(verified_rows) != VERIFIED_ROWS_SHA:
        raise SystemExit('Verified rows differ from pinned Parquet export')
    verified = {r['instance_id']: r for r in verified_rows}
    full_rows = json.loads(args.full.read_text())
    if canonical_sha256(full_rows) != FULL_ROWS_SHA:
        raise SystemExit('Full SWE-bench rows differ from pinned Parquet export')
    full = {r['instance_id']: r for r in full_rows}
    historical = json.loads(args.historical.read_text())
    sequences = {s['repo']: s for s in curriculum['sequences']}
    out = args.out_dir
    out.mkdir(parents=True, exist_ok=True)
    manifest = {
        'schema_version': 1, 'status': 'candidate_not_execution_authorized',
        'issue': 'https://github.com/maurice30120/TokenEconomizer/issues/136',
        'sources': {'curriculum_repo_revision': CL_REV, 'curriculum_sha256': CL_SHA,
                    'curriculum_path': 'data/SWE-Bench-CL-Curriculum.json',
                    'verified_dataset': 'princeton-nlp/SWE-bench_Verified',
                    'verified_revision': HF_REV,
                    'verified_canonical_rows_sha256': VERIFIED_ROWS_SHA,
                    'verified_parquet_sha256': 'a45b1fe4e2f0c8390b2b2938ac83e92ed5979000856808f3679c07812e9e6dcd',
                    'historical_path': str(args.historical),
                    'historical_sha256_lf': sha(args.historical.read_bytes().replace(b'\r\n', b'\n'))},
        'order': 'official curriculum array (difficulty then created_at); never shuffle by seed',
        'seeds': historical['seeds'],
        'arms': ['baseline', 'inject-only', 'code-memory-only', 'code-memory-microskills'],
        'state': 'fresh per run/repo/arm/seed; persistent across tasks; reset code to each base_commit; no agent patch carryover',
        'split': {'learning_prefix_tasks': 15,
                  'evaluation': 'positions 16..N, predict then native learning; online evaluation, not frozen holdout',
                  'learning_continues_during_evaluation': True,
                  'prefix_cost_included': True, 'report_all_tasks_and_suffix_separately': True},
        'cadence': {'historical_reference': 5, 'historical_unit': 'tasks',
                    'product_default': 3, 'product_unit': 'finished native conversations',
                    'required_lane': 'already one native conversation per task; preserve retry rules',
                    'expected_conversations_per_task_conditional': 1,
                    'scheduled_cycle_positions': None, 'actual_cycles': None,
                    'note': 'native eligibility retained; 5 does not promise calls at 5,10,15; baseline has no proposer'},
        'versions': {'official_grader_candidate': 'swebench==3.0.0',
                     'grader_qualified_for_this_workload': False,
                     'agent_runner_model_plugin_image_digests': None},
        'gates': ['Docker lane and persistent Series qualification #137/#144',
                  'scikit-learn__scikit-learn-14710 grader timeout disposition',
                  'approve workload and split; pin runner/model/plugin and image digests',
                  'verify parity and effective cadence units for every arm',
                  'approve paid budget before model calls'],
        'sequences': []}
    inventory = {'scope': 'analyst only; gold-derived paths/dependencies must not enter agent context',
                 'method': 'reference patch paths and changed lines; not actual agent reads or inferred causal dependencies',
                 'repositories': []}
    transitions = []
    keys = set()
    for repo, old in historical['groups'].items():
        tasks = sequences[repo]['tasks']
        ids = [t['metadata']['instance_id'] for t in tasks]
        old_set, cl_set = set(old), set(ids)
        dates = [t['metadata']['created_at'] for t in tasks]
        chronological = sorted(ids, key=lambda i: (verified[i]['created_at'], i))
        file_counts = Counter(p for t in tasks for p in source_paths(t))
        changed_lines = Counter()
        records, audit_tasks = [], []
        for pos, t in enumerate(tasks, 1):
            m = t['metadata']; ident = m['instance_id']; v = verified[ident]
            if v['base_commit'] != m['base_commit']:
                raise SystemExit(f'base mismatch: {ident}')
            for field in ('patch', 'test_patch'):
                if (v[field] or '').replace('\r\n', '\n') != (t['evaluation'][field] or '').replace('\r\n', '\n'):
                    raise SystemExit(f'{field} mismatch: {ident}')
            record = {**m, 'position': pos, 'chronological_rank': chronological.index(ident)+1,
                      'historical_position': old.index(ident)+1 if ident in old_set else None,
                      'version': v['version'], 'environment_setup_commit': v['environment_setup_commit'],
                      'phase': 'learning_prefix' if pos <= 15 else 'online_evaluation',
                      'qualification': 'blocked_historical_grader_timeout' if ident in historical['excluded'] else 'pending_docker'}
            records.append(record)
            paths = source_paths(t)
            per_file = Counter(); current = None
            for line in t['evaluation']['patch'].splitlines():
                match = re.match(r'diff --git a/(.*?) b/', line)
                if match:
                    current = match[1]
                elif current in paths and line.startswith(('+', '-')) and not line.startswith(('+++', '---')):
                    per_file[current] += 1
            changed_lines.update(per_file)
            deps = t['continual_learning']['dependencies']
            audit_tasks.append({'instance_id': ident, 'source_files': paths,
                'reference_files_all': t['continual_learning']['modified_files'],
                'source_changed_lines': dict(per_file),
                'largest_file_changed_line_share': max(per_file.values(), default=0)/sum(per_file.values()) if per_file else None,
                'dependencies_earlier_in_curriculum': sorted(d for d in deps if d in ids[:pos-1]),
                'dependencies_later_in_curriculum': sorted(d for d in deps if d in ids[pos:]),
                'dependencies_outside_curriculum': sorted(set(deps)-cl_set)})
        for a, b in zip(tasks, tasks[1:]):
            ma, mb = a['metadata'], b['metadata']
            paths = source_paths(a)
            transitions.append({'repo': repo, 'from': ma['instance_id'], 'to': mb['instance_id'],
                                'base_from': ma['base_commit'], 'base_to': mb['base_commit'], 'paths': paths})
            for p in paths:
                keys.update([(repo, ma['base_commit'], p), (repo, mb['base_commit'], p)])
        inventory['repositories'].append({'repo': repo, 'historical_count': len(old), 'cl_count': len(ids),
            'intersection': [i for i in ids if i in old_set],
            'cl_only': [i for i in ids if i not in old_set],
            'historical_only': [i for i in old if i not in cl_set],
            'adjacent_date_reversals': [{'from': ids[i-1], 'to': ids[i]} for i in range(1,len(ids)) if dates[i]<dates[i-1]],
            'distinct_base_commits': len({t['metadata']['base_commit'] for t in tasks}),
            'source_file_task_incidence': dict(file_counts.most_common()),
            'source_changed_lines': dict(changed_lines.most_common()),
            'multifile_source_tasks': sum(len(source_paths(t))>1 for t in tasks), 'tasks': audit_tasks})
        manifest['sequences'].append({'repo': repo, 'task_count': len(ids),
            'evaluation_task_count': len(ids)-15, 'tasks': records})
    manifest['role'] = 'secondary_cl_analysis_not_primary_te_comparison'
    dump(out/'cl-candidate-manifest.json', manifest)
    primary = copy.deepcopy(manifest)
    primary['role'] = 'primary_existing_te_workload'
    primary['order'] = 'exact groups arrays from experiments/workloads/swebench.json; never reorder or shuffle by seed'
    primary['sources'].update({
        'full_dataset': 'princeton-nlp/SWE-bench', 'full_revision': FULL_REV,
        'full_canonical_rows_sha256': FULL_ROWS_SHA,
        'full_parquet_sha256': 'db4f70ef735b3162c74801ddcdf8d7bae8d704193788c6d844f898c20b571cbb'})
    primary['split'] = {
        'learning_prefix_tasks': 0,
        'evaluation': 'all historical tasks, online native learning across the entire stream',
        'learning_continues_during_evaluation': True,
        'primary_score_includes_all_tasks_and_learning_costs': True,
        'note': 'No new 15-task warmup exclusion or frozen holdout; temporal analyses are secondary'}
    primary['gates'] = [g for g in primary['gates'] if not g.startswith('scikit-learn__')]
    primary['gates'].append('match exact historical results cells: workloads.py records 229 provenance tasks versus 277 current runnable tasks')
    primary['excluded'] = historical['excluded']
    primary['historical_extensions'] = historical['added']
    primary['qualification'] = {
        'base_stability_audit': 'CL-order audit only; historical-order transition audit remains pending',
        'comparability': 'same workload alone does not establish parity of models, runners, versions, retries or cost accounting'}
    primary['sequences'] = []
    for repo, ids in historical['groups'].items():
        tasks = []
        for pos, ident in enumerate(ids, 1):
            v = verified.get(ident) or full.get(ident)
            if v is None:
                raise SystemExit(f'Missing historical dataset row: {ident}')
            tasks.append({k: v[k] for k in ('instance_id', 'repo', 'base_commit',
                          'created_at', 'version', 'environment_setup_commit')})
            tasks[-1].update({'position': pos, 'historical_position': pos,
                             'dataset': 'Verified' if ident in verified else 'full',
                             'phase': 'online_evaluation', 'qualification': 'pending_docker'})
        primary['sequences'].append({'repo': repo, 'task_count': len(ids),
                                     'evaluation_task_count': len(ids), 'tasks': tasks})
    primary['total_tasks'] = sum(s['task_count'] for s in primary['sequences'])
    dump(out/'candidate-manifest.json', primary)
    dump(out/'selection-inventory.json', inventory)
    if args.fetch_base_files:
        with ThreadPoolExecutor(max_workers=12) as pool:
            snapshots = dict(pool.map(fetch_source, sorted(keys)))
        for t in transitions:
            results = []
            for p in t.pop('paths'):
                a = snapshots[(t['repo'], t['base_from'], p)]
                b = snapshots[(t['repo'], t['base_to'], p)]
                d = {'path': p, 'from': a, 'to': b, 'byte_identical': None,
                     'unchanged_declarations': None, 'changed_or_removed_declarations': None}
                if a['status'] == b['status'] == 'ok':
                    d['byte_identical'] = a['sha256'] == b['sha256']
                    if a['declarations'] is not None and b['declarations'] is not None:
                        d['unchanged_declarations'] = sorted(k for k,v in a['declarations'].items() if b['declarations'].get(k)==v)
                        d['changed_or_removed_declarations'] = sorted(k for k,v in a['declarations'].items() if b['declarations'].get(k)!=v)
                # Retain hashes of whole files and declaration names, not source
                # bodies or a redundant hash for every declaration at every base.
                d['from'] = {k: v for k, v in a.items() if k != 'declarations'}
                d['to'] = {k: v for k, v in b.items() if k != 'declarations'}
                results.append(d)
            t['files'] = results
        dump(out/'base-stability-audit.json', {
            'parser_python_version': sys.version.split()[0],
            'curriculum_revision': CL_REV,
            'curriculum_sha256_lf': CL_SHA,
            'scope': 'previous task gold non-test Python paths at adjacent base commits; no agent reads or post-agent patches',
            'symbol_method': 'qualified AST declaration SHA256 without location fields; includes body/decorators, not runtime semantics',
            'transitions': transitions})
    print(json.dumps({'primary_te_tasks': primary['total_tasks'],
                      'secondary_cl_tasks': sum(s['task_count'] for s in manifest['sequences']),
                      'source_snapshots_requested': len(keys) if args.fetch_base_files else 0}))


if __name__ == '__main__':
    main()
