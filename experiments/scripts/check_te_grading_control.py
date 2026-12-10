#!/usr/bin/env python3
"""Negative/positive controls: official TE grading, entirely in Docker, no agent.

The host only orchestrates containers. Keep --out outside git: it holds answer keys.
Exit 1 if an unchanged source tree resolves or if the reference patch does not.

Pass --grading-manifest to bind an explicitly derived grading file: its rows digest,
profile identity, selection fingerprint and target grader-fields hash are checked here,
before any container starts. Without it the original official controls are reproduced.
"""
import argparse
import json
from pathlib import Path
import subprocess
import sys

sys.path[:0] = [str(Path(__file__).resolve().parents[1]),
                str(Path(__file__).resolve().parents[2])]

from te_bench.workloads import swebench_image_tag
from scripts.derive_te_grading import verify_grading_binding


PREPARE = '''
import json, pathlib, sys
from swebench.harness.test_spec.test_spec import make_test_spec
rows=json.load(open('/input/grading.json')); row=rows[sys.argv[1]]
row=dict(row, instance_id=sys.argv[1])
out=pathlib.Path('/control')
(out/'eval.sh').write_text(make_test_spec(row).eval_script)
(out/'gold.diff').write_text(row['patch'])
(out/'probe.diff').write_text('diff --git a/TE_NATIVE_PROBE.md b/TE_NATIVE_PROBE.md\\n'
    'new file mode 100644\\n--- /dev/null\\n+++ b/TE_NATIVE_PROBE.md\\n'
    '@@ -0,0 +1 @@\\n+No source fix attempted.\\n')
'''

SCORE = '''
import json, pathlib, sys
from swebench.harness.test_spec.test_spec import make_test_spec
from swebench.harness.grading import get_eval_report
row=json.load(open('/input/grading.json'))[sys.argv[1]]
spec=make_test_spec(dict(row, instance_id=sys.argv[1]))
out=pathlib.Path('/control'); reports={}
for name in ('no-fix', 'gold'):
    patch=(out/('gold.diff' if name=='gold' else 'probe.diff')).read_text()
    reports[name]=get_eval_report(test_spec=spec,
        prediction={'instance_id':sys.argv[1], 'model_patch':patch, 'model_name_or_path':'te-control'},
        test_log_path=out/(name+'.log'), include_tests_status=True)[sys.argv[1]]
(out/'reports.json').write_text(json.dumps(reports,indent=2)+'\\n')
'''


def run(command, **kwargs):
    return subprocess.run(command, check=True, **kwargs)


def bind_grading(grading, manifest_path, instance):
    """Refuse an explicitly supplied manifest that does not bind this grading file."""
    path = Path(manifest_path)
    if not path.is_file():
        raise SystemExit(f'grading-manifest: not found: {path}; refusing to run unbound')
    try:
        return verify_grading_binding(json.loads(Path(grading).read_text()),
                                      json.loads(path.read_text()), instance)
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--grading', required=True)
    ap.add_argument('--instance', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--grader-image', required=True, help='use the recorded image ID/digest')
    ap.add_argument('--grading-manifest',
                    help='public derived manifest binding an explicitly derived grading file')
    args = ap.parse_args()
    binding = bind_grading(args.grading, args.grading_manifest, args.instance) \
        if args.grading_manifest else None
    out = Path(args.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    grading = Path(args.grading).resolve()
    mounts = ['-v', f'{grading}:/input/grading.json:ro', '-v', f'{out}:/control']
    grader = ['docker', 'run', '--rm', *mounts, args.grader_image, 'python', '-c']
    run([*grader, PREPARE, args.instance], timeout=300)
    tag = swebench_image_tag(args.instance)
    image = json.loads(subprocess.check_output(['docker', 'image', 'inspect', tag]))[0]
    image_id = image['Id']
    for name in ('no-fix', 'gold'):
        command = 'cd /testbed && '
        patch = 'gold.diff' if name == 'gold' else 'probe.diff'
        command += f'git apply /control/{patch} && '
        command += 'bash /control/eval.sh'
        # A nonzero test exit is evidence, not an orchestration failure.
        with (out / f'{name}.log').open('w') as log:
            completed = subprocess.run(['docker', 'run', '--rm', '--network', 'none',
                '--platform', 'linux/amd64', '-v', f'{out}:/control:ro',
                '--entrypoint', 'bash', image_id, '-lc', command],
                stdout=log, stderr=subprocess.STDOUT, timeout=1800)
        if completed.returncode not in (0, 1):
            raise RuntimeError(f'{name}: Docker/eval exited {completed.returncode}; inspect log')
    run([*grader, SCORE, args.instance], timeout=300)
    reports = json.loads((out / 'reports.json').read_text())
    passed = (reports['no-fix'].get('patch_successfully_applied') is True
              and reports['no-fix'].get('resolved') is False
              and reports['gold'].get('patch_successfully_applied') is True
              and reports['gold'].get('resolved') is True)
    summary = {'instance_id': args.instance, 'official_image_id': image_id,
               'official_repo_digests': image.get('RepoDigests'),
               'grader_image': args.grader_image, 'paid_model_calls': 0,
               'grading_manifest_bound': binding is not None,
               'grading_profile_id': (binding or {}).get('profile_id'),
               'selection_sha256': (binding or {}).get('selection_sha256'),
               'parent_selection_sha256': (binding or {}).get('parent_selection_sha256'),
               'grading_rows_sha256': (binding or {}).get('grading_rows_sha256'),
               'controls_passed': passed, 'reports': reports}
    (out / 'control.json').write_text(json.dumps(summary, indent=2) + '\n')
    print(json.dumps({k: summary[k] for k in ('instance_id', 'grading_manifest_bound',
                                              'grading_profile_id', 'controls_passed',
                                              'paid_model_calls')}))
    return 0 if passed else 1


if __name__ == '__main__':
    raise SystemExit(main())
