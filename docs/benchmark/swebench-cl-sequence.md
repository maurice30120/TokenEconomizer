# A SWE-Bench-CL technical sequence with persistent native state (ticket #144)

One **Series** (`#141`) over an **attested order** of real SWE-Bench instances, each run in its
**own official image** from its **own `base_commit`**, graded **per task** by the official grader
(`#143`). The Series' state (`state/`, `vibe/`) persists between tasks; the workspace and the
container are rebuilt for every task, so no task inherits a previous task's patch and no
conversation stands in for another.

```bash
# the free qualification only: no task, no container for a task, no model call
python -m te_harness.docker_native.sequence --qualify --json

# re-measure every pin inside its official image and refuse any drift (no task runs)
python -m te_harness.docker_native.sequence --attest

# the sequence (run from experiments/, with the pinned official grader on the host)
TE_SWEBENCH_REPO=<site-packages of the pinned grader> \
TE_SWEBENCH_GRADING=<host-only grading table> \
TOKENECONOMIZER_SWEBENCH_TASKS=<the driver's task list> \
python -m te_harness.docker_native.sequence --root <run directory>

# a prefix of the pinned order, and an explicit named resume of the Series it created
python -m te_harness.docker_native.sequence --root <run directory> --tasks 3
python -m te_harness.docker_native.sequence --root <run directory> --resume <series run id>

# the Docker suite (refusals + the qualification, one full run per session)
TE_SWEBENCH_CL_QUALIFY=1 ... bash scripts/launch/docker_native_smoke.sh -k sequence
```

The run directory is `<root>/`:

```
sequence.json / sequence.md      what ran, the five counts, and what it does not claim
qualification.json               the free pre-flight (written by the test and by --qualify)
native/native_series/<run id>/   the Series: series.json, state/, vibe/, sessions/,
                                 exports/<label>/ (the CLI's export, archived per task),
                                 requests.jsonl (every provider request, in order),
                                 tasks/01/row.json, model_patch.diff, eval.log,
                                 tasks/01/run_config.json and the contract readings
```

## The pinned curriculum

Task artifacts belong to the Series directory, so independent launches cannot overwrite
one another's checkpoints. Explicit resume restores the graded, archived prefix and starts
at the next task. A partially executed session without a matching durable row is refused
with `incomplete-sequence`: its native state may already have learned, so replay would
contaminate the curriculum. Preserve it for inspection and launch a fresh Series.

`experiments/workloads/swebench_cl_requests.json` pins **seven** `psf/requests` instances of
`SWE-bench_Verified`, in an attested order. Per task it pins the instance, its `base_commit`, its
official image tag, a digest of its grading row (the five fields `make_test_spec` and
`get_eval_report` read), the test counts and test-patch size, and the digest of the module the
sequence reads. It pins **no test name, no test patch and no gold patch**: the answer key stays
on the host, exactly as `#143` requires.

The order is chronological through task 4 and then deliberately revisits two revisions, because
the ticket asks the sequence to exercise a **mask** and a **restore** of the same contract and no
`psf/requests` revision from 2015 onwards presents a 2013-2014 version of the covered module
again:

| order | instance | base_commit | covered role |
|---|---|---|---|
| 1 | `psf__requests-1724` | 2013-11-03 | first |
| 2 | `psf__requests-1766` | 2013-11-27 | unchanged |
| 3 | `psf__requests-2931` | 2015-12-15 | first |
| 4 | `psf__requests-5414` | 2021-12-05 | **admit** |
| 5 | `psf__requests-2317` | 2014-10-26 | **changed** (mask) |
| 6 | `psf__requests-6028` | 2022-01-03 | **restored** |
| 7 | `psf__requests-1921` | 2014-02-13 | changed (mask) |

`psf__requests-1142` is **excluded**, and the curriculum says why: its official image carries an
untracked `build/` directory at the pinned commit, so `git status --porcelain` is not empty and
`#143`'s initial-code rule refuses the task `not-at-base`. The rule is not reordered to make the
sequence pass; the instance is left out and the exclusion is recorded.

`--attest` re-reads all of it inside the images (ancestor, no content moved, **clean tree**,
covered digest and size) and refuses any drift, naming the field.

## The contracts are read on the code the agent is given

Before `vibe -p` touches `/testbed`, and again after the task's fold, the sequence runs
`experiments/docker/scripts/native_contract_probe.py` **inside the task's container**. It loads the
Series' own Code Memory stock and asks the **product's** rule -- `code_memory.stage.CodeMemory.
contract_valid`, the predicate the delivery seam walks, and `CodeMemory.selection`, the seam
itself -- what would be delivered if a tool call named the covered file. The verdict is the
product's, on this task's tree; the digests it prints beside each proof are evidence, not the
rule. Nothing is compared by the harness, no contract is evaluated against a mirror or a copy,
and no benchmark-specific re-implementation of the rule exists in this repository.

So the sequence shows, on real trees:

* a covered file whose bytes moved with the task's revision reads **masked** -- no card, no
  lifecycle transition, nothing erased (`CodeMemoryFact.observe`);
* a task that presents the admitting bytes again reads **available**, and the card is delivered
  (the delivery is counted from the provider's own `requests.jsonl`, not from a configuration);
* an empty stock reads **empty**, which is not a mask.

## Counts, and what each one comes from

| what | record |
|---|---|
| tasks | the sequence's rows, one per pinned task |
| finished conversations | `folded.json`, the plugin's own record of a finished session |
| proposer cycles | the provider's `requests.jsonl` (a request carrying a proposer prompt), cross-checked against the ledger rows that charged one |
| admissions | the Code Memory stock under the Series' state home |
| deliveries | the provider's `requests.jsonl`, searched for Code Memory's delivery header |

**The native scheduler counts folded sessions, not tasks.** `microskills.distiller.update` ticks
when `now - last_propose >= PROPOSE_EVERY` with `last_propose` starting at -1, so at the attested
benchmark cadence of five the **first call lands on the fourth finished conversation** and then
one every five. Seven tasks therefore give **one** proposer cycle and three tasks after it; it is
what this technical sequence measures, and it is reported rather than glossed. Several cycles need
a curriculum of nine tasks or more in one repository, which `SWE-bench_Verified` does not offer for
`psf/requests` -- that is a limit of the qualification, and precisely the kind of choice the #136
value workload has to make. Nothing here promises that an admitted card is useful: admissions and
deliveries are counted, not judged.

## Comparability with the historical results

* The historical SWE-Bench rows come from a **paid** vendor model with the harness's own Code Memory
  channel; this sequence is answered by a **scripted provider**, so it measures the native lane,
  not a model, and nothing here is comparable to a resolved-rate.
* The historical workload uses other repositories, other instance sets and the harness's cadence
  accounting per task; this sequence counts **finished conversations**.
* Every task here is graded by the official grader with the instance's own `test_patch` and
  `FAIL_TO_PASS`/`PASS_TO_PASS`, and every patch is a probe marker, so `resolved: false` with
  `patch_successfully_applied: true` is the expected answer -- a resolve is neither required nor
  invented, and an empty patch would be recorded `graded: false, empty_patch` rather than scored.
* The host is **arm64** and the official images are **amd64**: every task runs under emulation.
  That is real execution, but the wall times are not a measurement of the instance's own cost.

## What this sequence is not

* It does **not** freeze the #136 value workload. Task order, repository mix, seeds and arm for a
  value measurement stay to be qualified; this is a technical sequence of one repository's
  Verified instances, chosen because their images exist and their grader rows are pinned.
* It is **not** a budget authorization. Every request was answered by the scripted provider:
  `paid_measurement: false`, no credential, no vendor price.
* It does **not** promise useful Code Memory, and it does not establish SWE-Bench coverage for any
  other agent: `#143`'s lane is Vibe's, and multi-conversation lanes remain explicitly unqualified.
