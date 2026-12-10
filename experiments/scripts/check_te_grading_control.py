#!/usr/bin/env python3
"""Negative/positive controls: official TE grading, entirely in Docker, no agent.

The host only orchestrates containers. Keep --out outside git: it holds answer keys.

The run concludes with one named verdict from `te_harness.grading_control` -- `controlled`,
`metadata_inconsistent`, `positive_control_failed` or `harness_failed` -- with the reasons
that produced it, so a refusal says WHICH half failed and WHY. `controls_passed` keeps its
old meaning beside it, and every key `control.json` already had is carried over, because
the published artefact is annotated by hand after the only container run.

Exit 0 only for `controlled`; 1 otherwise, the one refusal code this lane has always used.
"""
import argparse
import json
from pathlib import Path
import subprocess
import sys

sys.path[:0] = [str(Path(__file__).resolve().parents[1])]

from te_bench.workloads import swebench_image_tag
from te_harness.grading_control import (control_document, controls_passed, decide,  # noqa: E402
                                        exit_code, report_statuses)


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


def instance_row(path, instance_id):
    """The instance's own official grading row -- the one the containers are given."""
    rows = json.loads(Path(path).read_text())
    if isinstance(rows, dict):
        return rows.get(instance_id) or {}
    return next((row for row in rows if row.get('instance_id') == instance_id), {})


def previous_document(path):
    """The control.json already there, whose hand-added keys this run must not drop."""
    try:
        return json.loads(Path(path).read_text())
    except FileNotFoundError:
        return None


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--grading', required=True)
    ap.add_argument('--instance', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--grader-image', required=True, help='use the recorded image ID/digest')
    args = ap.parse_args()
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
    control = decide(instance_row(grading, args.instance), reports,
                     {half: report_statuses(report) for half, report in reports.items()})
    summary = {'instance_id': args.instance, 'official_image_id': image_id,
               'official_repo_digests': image.get('RepoDigests'),
               'grader_image': args.grader_image, 'paid_model_calls': 0,
               'controls_passed': controls_passed(reports), 'reports': reports}
    document = control_document(previous_document(out / 'control.json'), summary, control)
    (out / 'control.json').write_text(json.dumps(document, indent=2) + '\n')
    print(json.dumps({k: document[k] for k in ('instance_id', 'controls_passed', 'verdict',
                                               'paid_model_calls')}))
    return exit_code(control)


if __name__ == '__main__':
    raise SystemExit(main())
