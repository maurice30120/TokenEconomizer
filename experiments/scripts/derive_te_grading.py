#!/usr/bin/env python3
"""Derive one explicitly authorized local grading protocol for #136. No model, no Docker.

The pinned official row for `django__django-7530` scores a test that already passes and
omits the test the pinned `test_patch` makes fail. A maintainer explicitly authorized deriving
the scored lists of that single row, and the arbitration is recorded in
`docs/adr/0007-derived-grading-profile-for-one-instance.md` (refs #136/#151); the official
snapshots, the original manifest and the SWE-bench scoring code stay untouched.

The emitted grading mapping holds answer keys (gold patch, problem statement). Write it
ONLY outside the checkout or under experiments/.native-runs. The emitted manifest is
public: hashes, test identifiers and provenance, never a patch or problem text. Any score
computed from this manifest is local; it is not official or corrected-official data.
"""
import argparse
import copy
import hashlib
import json
import os
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'experiments'), str(ROOT)]

from scripts.inventory_swebench_cl import FULL_ROWS_SHA, VERIFIED_ROWS_SHA  # noqa: E402
from scripts.qualify_te_workload import digest, freeze, load_rows  # noqa: E402

TARGET_INSTANCE = 'django__django-7530'
STALE_TEST = ('test_squashmigrations_initial_attribute '
              '(migrations.test_commands.SquashMigrationsTests)')
REGRESSION_TEST = ('test_makemigrations_consistency_checks_respect_routers '
                   '(migrations.test_commands.MakeMigrationsTests)')
GRADING_FIELDS = ('repo', 'base_commit', 'environment_setup_commit', 'version',
                  'test_patch', 'FAIL_TO_PASS', 'PASS_TO_PASS')
SCORED_FIELDS = ('FAIL_TO_PASS', 'PASS_TO_PASS')
# digest() of GRADING_FIELDS in the pinned original row; any drift refuses the derivation.
ORIGINAL_GRADING_SHA256 = '7264cad79350c6e64b76a3788f505afcce9e747d921baa767b8250e2b571d64b'
PROFILE_ID = 'te277-django7530-grading-v1'
EXPECTED_TOTAL = 277
AUTHORIZED_ON = '2026-12-10'
OFFICIAL_MANIFEST = ROOT / 'docs/benchmark/te-workload-136/manifest.json'
HISTORICAL = ROOT / 'experiments/workloads/swebench.json'
PRIVATE_ROOT = ROOT / 'experiments/.native-runs'
# Same normal selection fields as qualify.freeze(), plus everything this protocol adds.
DERIVED_SELECTION_FIELDS = ('sources', 'order', 'seeds', 'arms', 'state', 'split', 'cadence',
                            'sequences', 'derived_label', 'grading_profile', 'grading_rows_sha256')
SHA256 = re.compile('[0-9a-f]{64}')


def scored_ids(value):
    """The test ids of a scored field, whether the row stores them as JSON text or a list."""
    ids = json.loads(value) if isinstance(value, str) else list(value)
    if not isinstance(ids, list) or not all(isinstance(name, str) for name in ids):
        raise ValueError('grading-fields: scored field is not a list of test ids')
    return ids


def scored_value(original, names):
    """Keep the container the row already used, so the copy stays byte-compatible."""
    return json.dumps(list(names)) if isinstance(original, str) else list(names)


def grading_fields_sha256(row):
    try:
        fields = {key: row[key] for key in GRADING_FIELDS}
    except (KeyError, TypeError) as exc:
        raise ValueError(f'grading-fields: missing {exc}') from exc
    return digest(fields)


def apply_django_fix(row):
    """Copy one pinned row and correct only its two scored lists; refuse any drift."""
    if row.get('instance_id') != TARGET_INSTANCE:
        raise ValueError(f'grading-drift: unexpected instance {row.get("instance_id")!r}')
    try:
        fail_to_pass = scored_ids(row['FAIL_TO_PASS'])
        pass_to_pass = scored_ids(row['PASS_TO_PASS'])
    except (KeyError, TypeError) as exc:
        raise ValueError(f'grading-drift: missing {exc}') from exc
    if REGRESSION_TEST in fail_to_pass:
        raise ValueError('grading-drift: the derived fix is already applied')
    if grading_fields_sha256(row) != ORIGINAL_GRADING_SHA256:
        raise ValueError('grading-drift: grading fields differ from the pinned original row')
    fixed = copy.deepcopy(row)
    fixed['FAIL_TO_PASS'] = scored_value(row['FAIL_TO_PASS'], [REGRESSION_TEST])
    fixed['PASS_TO_PASS'] = scored_value(row['PASS_TO_PASS'], pass_to_pass + [STALE_TEST])
    return fixed


def derived_selection_sha256(manifest):
    try:
        fields = {key: manifest[key] for key in DERIVED_SELECTION_FIELDS}
    except KeyError as exc:
        raise ValueError(f'grading-binding: derived manifest is missing {exc}') from exc
    return digest(fields)


def verify_grading_binding(grading, manifest, instance):
    """Bind a private grading mapping to a derived manifest before anything is executed.

    The profile names the one corrected row, while its mapping covers every selected task.
    So the profile identity is fixed, but the requested instance only has to be an included
    task whose grading-fields hash still matches the manifest.
    """
    if not isinstance(grading, dict) or not grading:
        raise ValueError('grading-binding: grading mapping is empty or not an object')
    profile = manifest.get('grading_profile')
    if not isinstance(profile, dict):
        raise ValueError('grading-binding: manifest has no grading_profile')
    if profile.get('profile_id') != PROFILE_ID:
        raise ValueError(f'grading-binding: unexpected profile {profile.get("profile_id")!r}')
    if profile.get('instance_id') != TARGET_INSTANCE:
        raise ValueError(f'grading-binding: profile must define the {TARGET_INSTANCE} correction, '
                         f'not {profile.get("instance_id")!r}')
    expected_rows = manifest.get('grading_rows_sha256')
    if not isinstance(expected_rows, str) or not SHA256.fullmatch(expected_rows):
        raise ValueError('grading-binding: manifest has no grading_rows_sha256')
    actual_rows = digest(grading)
    if actual_rows != expected_rows:
        raise ValueError('grading-binding: grading rows digest differs from the manifest')
    selection = manifest.get('selection_sha256')
    if derived_selection_sha256(manifest) != selection:
        raise ValueError('grading-binding: derived selection fingerprint does not reproduce')
    parent = profile.get('parent_selection_sha256')
    if not isinstance(parent, str) or not SHA256.fullmatch(parent):
        raise ValueError('grading-binding: profile has no parent selection fingerprint')
    if parent == selection:
        raise ValueError('grading-binding: parent and derived selection fingerprints collide')
    row = grading.get(instance)
    if row is None:
        raise ValueError(f'grading-binding: {instance} is not in the grading mapping')
    tasks = [task for sequence in manifest.get('sequences') or [] for task in sequence['tasks']
             if task['instance_id'] == instance]
    if len(tasks) != 1:
        raise ValueError(f'grading-binding: {instance} must appear exactly once in the manifest')
    if tasks[0].get('grader_fields_sha256') != grading_fields_sha256(row):
        raise ValueError(f'grading-binding: {instance} grader fields differ from the manifest')
    return {'profile_id': profile['profile_id'], 'selection_sha256': selection,
            'parent_selection_sha256': parent, 'grading_rows_sha256': actual_rows}


def check_outputs(grading_out, manifest_out, guarded=()):
    """Answer keys never land in a tracked path; no output may overwrite an input."""
    grading, manifest = Path(grading_out).resolve(), Path(manifest_out).resolve()
    if grading == manifest:
        raise ValueError('outputs: --out-grading and --out-manifest must differ')
    blocked = {Path(path).resolve() for path in guarded} | {OFFICIAL_MANIFEST.resolve()}
    for flag, path in (('--out-grading', grading), ('--out-manifest', manifest)):
        if path in blocked:
            raise ValueError(f'outputs: {flag} would overwrite an input or a frozen manifest: {path}')
        if path.exists():
            raise ValueError(f'outputs: {flag} already exists; refusing to overwrite: {path}')
    tracked = ROOT in grading.parents or grading == ROOT
    if tracked and PRIVATE_ROOT not in grading.parents:
        raise ValueError('outputs: --out-grading holds answer keys; keep it outside the checkout '
                         f'or under {PRIVATE_ROOT.relative_to(ROOT)}: {grading}')
    return grading, manifest


def write_private(path, text):
    """Another user never reads the answer keys: owner-only, and never over an existing file."""
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, 'w', encoding='utf-8', newline='\n') as handle:
        handle.write(text)


def verify_source_manifest(source, verified, full):
    """Reproduce the frozen selection from the pinned rows before deriving anything."""
    historical = json.loads(HISTORICAL.read_text())
    raw = HISTORICAL.read_bytes().replace(b'\r\n', b'\n')
    if hashlib.sha256(raw).hexdigest() != source.get('sources', {}).get('historical_sha256_lf'):
        raise ValueError('source-manifest: historical workload bytes drifted')
    frozen = freeze(source, historical, verified, full)
    if source.get('total_tasks') != EXPECTED_TOTAL or frozen['total_tasks'] != EXPECTED_TOTAL:
        raise ValueError(f'source-manifest: expected the exact {EXPECTED_TOTAL} frozen tasks')
    if frozen['selection_sha256'] != source.get('selection_sha256'):
        raise ValueError('source-manifest: selection fingerprint does not reproduce')
    if frozen['seeds'] != source.get('seeds') or frozen['arms'] != source.get('arms'):
        raise ValueError('source-manifest: seeds or arms drifted')


def build_grading(source, verified, full):
    """All selected rows in TE order, fixed only at the profiled target, plus that original."""
    grading, original_target = {}, None
    for sequence in source['sequences']:
        for task in sequence['tasks']:
            ident = task['instance_id']
            if ident in grading:
                raise ValueError(f'grading-rows: duplicate task {ident}')
            row = verified.get(ident) or full.get(ident)
            if row is None:
                raise ValueError(f'grading-rows: {ident} is missing from both pinned datasets')
            if ident == TARGET_INSTANCE:
                if task.get('grader_fields_sha256') != ORIGINAL_GRADING_SHA256:
                    raise ValueError('grading-rows: target row differs from the pinned original')
                original_target = copy.deepcopy(row)
                grading[ident] = apply_django_fix(row)
                continue
            if grading_fields_sha256(row) != task.get('grader_fields_sha256'):
                raise ValueError(f'grading-rows: {ident} grading fields differ from the selection')
            grading[ident] = copy.deepcopy(row)
    if original_target is None:
        raise ValueError(f'grading-rows: {TARGET_INSTANCE} is not in the frozen selection')
    if len(grading) != EXPECTED_TOTAL or len(grading) != source['total_tasks']:
        raise ValueError(f'grading-rows: expected exactly {EXPECTED_TOTAL} selected tasks')
    return grading, original_target


def scored_changes(original, fixed):
    changes = []
    for field in SCORED_FIELDS:
        old, new = scored_ids(original[field]), scored_ids(fixed[field])
        changes.append({'field': field, 'removed': [n for n in old if n not in new],
                        'added': [n for n in new if n not in old]})
    if not all(change['removed'] or change['added'] for change in changes):
        raise ValueError('grading-profile: the derived row does not change both scored lists')
    return changes


def derive_manifest(source, grading, original_target):
    """Copy the frozen selection, re-point one grader-fields hash, bind the new rows."""
    out = copy.deepcopy(source)
    parent = source.get('selection_sha256')
    if not isinstance(parent, str) or not SHA256.fullmatch(parent):
        raise ValueError('source-manifest: missing selection fingerprint')
    if source.get('versions', {}).get('grader_qualified_for_this_workload') is not False:
        raise ValueError('source-manifest: grader qualification is not explicitly false')
    fixed = grading.get(TARGET_INSTANCE)
    if fixed is None:
        raise ValueError(f'grading-rows: {TARGET_INSTANCE} is not in the grading mapping')
    tasks = [task for sequence in out['sequences'] for task in sequence['tasks']
             if task['instance_id'] == TARGET_INSTANCE]
    if len(tasks) != 1:
        raise ValueError(f'source-manifest: {TARGET_INSTANCE} must appear exactly once')
    changes = scored_changes(original_target, fixed)
    tasks[0]['grader_fields_sha256'] = grading_fields_sha256(fixed)
    out['status'] = 'workload_frozen_derived_grading_unqualified'
    out['execution_qualified'] = False
    out['versions']['grader_qualified_for_this_workload'] = False
    out['grading_rows_sha256'] = digest(grading)
    out['derived_label'] = {
        'kind': 'local_derived_grading_protocol',
        'is_official_data': False,
        'is_corrected_official_data': False,
        'official_comparable_score': False,
        'official_data_unchanged': True,
        'task_selection_unchanged': True,
        'score_comparability': ('separate: only the scored lists of one task differ, so any '
                                'score from this manifest is local and must never be reported '
                                'as an official or corrected-official SWE-bench result'),
        'note': ('Explicitly authorized local derivation for one row; the original manifest, the '
                 'pinned snapshots, the grader code and the published official no-go stay as is.')}
    out['grading_profile'] = {
        'profile_id': PROFILE_ID,
        'kind': 'local_derived_grading_protocol',
        'instance_id': TARGET_INSTANCE,
        'parent_selection_sha256': parent,
        'rationale': ('The pinned official grading metadata of this row scores a test that passes '
                      'without any fix and omits the test that the pinned test_patch makes fail '
                      '(docs/benchmark/te-workload-136/provenance.json). The maintainer explicitly '
                      'authorized deriving this local protocol for that single row; the exact old '
                      'and new scored lists are in `changes`.'),
        'authorization': {
            'approved_by': 'maintainer',
            'approved_in': ('docs/adr/0007-derived-grading-profile-for-one-instance.md '
                            '(arbitration accepted 2026-12-10)'),
            'approved_on': AUTHORIZED_ON,
            'issue_refs': ['#136', '#151'],
            'scope': ('one instance, scored lists only; same test_patch, same eval-script '
                      'construction, same official task image')},
        'changes': changes,
        'compatibility': ('identical task selection, task order, seeds and four arms; only the '
                          'scored lists of this one row differ')}
    out['selection_sha256'] = derived_selection_sha256(out)
    return out


def public_manifest(manifest):
    """A public manifest carries hashes and test identifiers, never a patch or problem text."""
    forbidden = {'patch', 'test_patch', 'problem_statement'}

    def walk(value):
        if isinstance(value, dict):
            if forbidden & set(value):
                raise ValueError(f'public-manifest: leaks {sorted(forbidden & set(value))}')
            for item in value.values():
                walk(item)
        elif isinstance(value, list):
            for item in value:
                walk(item)
    walk(manifest)
    return manifest


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--verified', required=True, help='pinned SWE-bench Verified export (JSON)')
    ap.add_argument('--full', required=True, help='pinned full SWE-bench export (JSON)')
    ap.add_argument('--source-manifest', default=str(OFFICIAL_MANIFEST))
    ap.add_argument('--out-grading', required=True, help='PRIVATE: holds answer keys')
    ap.add_argument('--out-manifest', required=True, help='public derived manifest')
    args = ap.parse_args(argv)
    grading_path, manifest_path = check_outputs(
        args.out_grading, args.out_manifest,
        guarded=[args.verified, args.full, args.source_manifest, OFFICIAL_MANIFEST])
    verified = load_rows(args.verified, VERIFIED_ROWS_SHA)
    full = load_rows(args.full, FULL_ROWS_SHA)
    source = json.loads(Path(args.source_manifest).read_text())
    verify_source_manifest(source, verified, full)
    grading, original_target = build_grading(source, verified, full)
    manifest = public_manifest(derive_manifest(source, grading, original_target))
    private_text = json.dumps(grading, indent=2, ensure_ascii=False) + '\n'
    public_text = json.dumps(manifest, indent=2, ensure_ascii=False) + '\n'
    grading_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    write_private(grading_path, private_text)
    manifest_path.write_text(public_text)
    print(json.dumps({'profile_id': PROFILE_ID, 'instance_id': TARGET_INSTANCE,
                      'grading_rows': len(grading),
                      'selection_sha256': manifest['selection_sha256'],
                      'parent_selection_sha256': manifest['grading_profile']['parent_selection_sha256'],
                      'grading_rows_sha256': manifest['grading_rows_sha256'],
                      'out_grading': str(grading_path),
                      'out_manifest': str(manifest_path)}))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
