# One instance carries an explicit derived grading profile; the official lists stay the reference

Status: accepted, 10 December 2026. See [issue #136](https://github.com/maurice30120/TokenEconomizer/issues/136)
and [issue #151](https://github.com/maurice30120/TokenEconomizer/issues/151).

The pinned official grading metadata of `django__django-7530` scores a test that passes
without any fix and omits the regression the pinned `test_patch` makes fail, so the official
negative control announces a false success. What is decided here, on the audit's evidence and
on the maintainer's arbitration of that day, is that the **official graded lists remain the
reference and keep reproducing that anomaly**, and that this single instance additionally
carries an explicit **derived** grading profile: the regression joins `FAIL_TO_PASS` and the
test that already passed without a fix joins `PASS_TO_PASS`. #151 requires a documented
arbitration, a new manifest and explicit comparability limits for any correction of grading
metadata; this decision is the arbitration, `docs/benchmark/te-workload-136/manifest-derived-v1.json`
is the new manifest, and the limits are stated below. Neither #136 nor #151 is relaxed: the
execution of the workload remains unqualified.

What this does not change: the 277 tasks, their exact TE order, seeds 0/1/2, the four arms, the
task images, the `test_patch`, the SWE-bench 3.0.0 scoring code and the official score are
untouched, and the `eval.sh` the profile produces is byte-identical to the original's. Only two
scored lists of one instance differ, and only for a caller that names the derived manifest: the
same command without `--grading-manifest` replays the official controls from the published
table, so the two proofs stay separate and nothing repairs the official lists in place.

What a derived result is not: an official SWE-bench score. A run graded through this profile is
comparable with another run graded through the same profile and with no published official
figure, so `official_comparable_score` stays false, `is_official_data` and
`is_corrected_official_data` stay false, and `execution_qualified` stays false wherever any of
them is reported. A false success observed on this row says nothing about the other 276 tasks,
and an empty control is not a resolution.

Reproduce it with the pinned exports and no model: `experiments/scripts/derive_te_grading.py`
writes the public manifest and the private grading table from `te-cl-verified.json` and
`te-historical-full.json`, and `experiments/scripts/check_te_grading_control.py` runs the two
no-agent controls over that manifest. `docs/benchmark/te-workload-136/README.md` gives both
commands, with the images and their digests; the derived controls' published evidence is
`docs/benchmark/te-workload-136/grading-control-derived-v1.json`, and the manifest's own
`grading_profile.changes` lists the exact old and new scored lists.
