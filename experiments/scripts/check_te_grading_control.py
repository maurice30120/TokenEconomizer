#!/usr/bin/env python3
"""Negative/positive controls: official TE grading, entirely in Docker, no agent.

The host only orchestrates containers. Keep --out outside git: it holds answer keys.

Pass --grading-manifest to bind an explicitly derived grading file: its rows digest,
profile identity, selection fingerprint and target grader-fields hash are checked here,
before any container starts. Without it the original official controls are reproduced.

The run concludes with one named verdict from `te_harness.grading_control` -- `controlled`,
`metadata_inconsistent`, `positive_control_failed` or `harness_failed` -- decided on the row
the containers were ACTUALLY given, with the reasons that produced it, so a refusal says
which profile was judged and WHY. `controls_passed` keeps its old meaning beside it, and
each run writes fresh artifact hashes. A nonempty output directory is refused before
any container starts, so archived evidence is never overwritten by a replay.

Exit 0 only for `controlled`; 1 for a refused control, 2 for invalid command inputs.
"""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys

# `experiments/` holds this benchmark's packages (`te_bench`, `te_harness`, `scripts`) and the
# repository root holds `tokeneconomizer`; both are needed, and both are roots, never modules.
sys.path[:0] = [str(Path(__file__).resolve().parents[1]),
                str(Path(__file__).resolve().parents[2])]

from te_bench.workloads import swebench_image_tag
# The module meant is `experiments/scripts/derive_te_grading.py`, the derivation CLI. The dotted
# name says so: BOTH `experiments/scripts/` and this repository's own `scripts/` answer to the
# top-level name `scripts`, so a bare `import scripts.derive_te_grading` resolved only because
# Python merged the two directories into one implicit namespace package -- the file that won was
# decided by which root came first on the path, not by anything written here.
from experiments.scripts.derive_te_grading import verify_grading_binding
from te_harness.grading_control import (control_document, controls_passed, decide,  # noqa: E402
                                        exit_code, report_statuses, run_summary)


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


def instance_row(path, instance_id):
    """The instance's own grading row -- the one the containers are given, derived or not."""
    rows = json.loads(Path(path).read_text())
    if isinstance(rows, dict):
        return rows.get(instance_id) or {}
    return next((row for row in rows if row.get('instance_id') == instance_id), {})


def prepare_output(path):
    """Keep archived evidence intact; a pre-created empty output directory is supported."""
    path.mkdir(parents=True, exist_ok=True)
    if any(path.iterdir()):
        raise ValueError(f'--out must be empty: {path}; choose a fresh directory for this control')
    return path


def artifact_evidence(out):
    """Hashes of this run's files, excluding the control document that will contain them."""
    names = ('eval.sh', 'gold.diff', 'probe.diff', 'no-fix.log', 'gold.log', 'reports.json')
    return {'raw_artifacts_root': str(out),
            'artifact_sha256': {name: hashlib.sha256((out / name).read_bytes()).hexdigest()
                                for name in names}}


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
    try:
        prepare_output(out)
    except ValueError as exc:
        ap.error(str(exc))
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
                     {half: report_statuses(report) for half, report in reports.items()},
                     binding=binding)
    summary = run_summary(args.instance, image_id, image.get('RepoDigests'),
                          args.grader_image, reports, binding=binding)
    summary.update(artifact_evidence(out))
    document = control_document(None, summary, control)
    (out / 'control.json').write_text(json.dumps(document, indent=2) + '\n')
    print(json.dumps({k: document[k] for k in ('instance_id', 'grading_manifest_bound',
                                               'grading_profile_id', 'controls_passed',
                                               'verdict', 'paid_model_calls')}))
    return exit_code(control)


if __name__ == '__main__':
    raise SystemExit(main())
