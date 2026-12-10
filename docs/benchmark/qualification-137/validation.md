# Qualification rerun — 10 December 2026

Code validated: `b4cf773`, on `integration/137-docker-native` (PR #149 of
`maurice30120/TokenEconomizer`, base `integration/96-vibe-stabilization`).

## Offline suite in Docker

**3,431 passed, 52 skipped in 50.58 s.** The checkout was mounted read-only, local
`experiments/.env` masked, networking disabled and UID/GID set to 65534. The command
and the image recipe are recorded in `experiments/README.md` and
`experiments/docker/offline-tests/Dockerfile`. Optional platform/tool tests account
for the skips; this suite makes no claim to official grading.

## Native Docker gate and official sequence

The full native gate passed with `TE_SWEBENCH_CL_QUALIFY=1`, using
`/tmp/te143-venv/bin/python`, the official grader installed there, and the host-only
`/tmp/te144-requests_{grading,tasks}.json` tables. These temporary prerequisites must
be recreated after reboot; see `swebench-cl-sequence.md` and the generated report.

Seven actual instances were graded: `psf__requests-1724`, `1766`, `2931`, `5414`,
`2317`, `6028`, `1921`. Each row is graded and attested. All resolve verdicts were
false, as expected from the scripted provider, which attempted no fix.

The native records show seven tasks, seven finished conversations, one proposer
cycle, one active admission and two delivered requests in conversation 06. Contract
verdicts: empty, empty, empty, empty, masked, available, masked. The completed
sequence was resumed without replaying a task or adding a provider request.

The gate also exercised the official Web-Bench evaluator control, native reuse and
four arms. Official single-task SWE-Bench opt-in tests were not enabled in this
rerun; their prior evidence remains separately documented. The prerequisite and
review regression subset passed all 11 tests, including 16 simultaneous fresh
Series and retained diagnostics on CLI timeout.

## Review disposition

Standards review identified stale image reuse and non-atomic Series identity
reservation. Both were fixed: current build contexts always reach Docker's layer
cache, and Series directories are reserved atomically.

Spec review identified stale image reuse, curriculum replay on resume and deletion
of containers on CLI timeout. All were fixed and covered by regression tests.
Unknown factories can no longer bypass qualification. The matrix now distinguishes
five registered hooks from the four events actually emitted by the pinned CLI.
The final static recheck found no remaining blocking issue in these corrections.

## Limits

The host is arm64 and official SWE-Bench images run under amd64 emulation. This
proves execution, not comparable timings or per-test verdicts on native x86_64.
Only one proposer cycle was observed. Web-Bench's default multi-conversation lane,
Pi and the other agents remain unqualified for a campaign. Workload #136, full
parity and budget approval remain separate gates. There was no paid model call,
no paid measurement and no claimed saving.

The seven clean ticket worktrees were removed after their commits were integrated;
their branches were retained. The three unrelated #136 paths remained untouched.
