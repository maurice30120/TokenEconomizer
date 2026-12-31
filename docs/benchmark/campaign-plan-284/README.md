# Campaign plan — Vibe five-arm benchmark (#284/#286)

Skeleton of the pre-execution plan required before any real execution of the five-arm Vibe
benchmark. Every required field is present and empty: no value in `plan.json` is a decision.
The values are the maintainer's to determine; spec #284 does not supply them.

Verify with:

```sh
PYTHONPATH=experiments:. python -m te_harness.vibe_campaign_plan docs/benchmark/campaign-plan-284/plan.json
```

Exit 0 when the plan is `approved`, 1 for anything that authorizes nothing, 2 for a document
that cannot be read as a plan at all.

## The five arms

| Arm | Role | Provenance | Registry map |
|-----|------|-----------|--------------|
| A | Agent seul, baseline (Vibe, historical Docker harness, no plugin) | fork | `baseline` |
| B | TokenEconomizer Microsoft at the pinned upstream SHA (Microsoft witness) | microsoft | none |
| C | Fork Micro-skills alone, `inject-only` | fork | `inject-only` |
| D | Fork Code Memory alone, `knowledge-only` | fork | `code-memory-only` |
| E | Fork Micro-skills and Code Memory, `knowledge-microskills` | fork | `code-memory-microskills` |

Arm B is the one arm with no counterpart in the historical four-arm registry. Its provenance is
the pinned Microsoft upstream SHA, distinct from the fork SHA that A/C/D/E run. A plan that
loads the fork SHA for B has substituted C for B and is refused (`arm-substitution`).

## The workload

The workload is #136's freeze, unchanged: 277 tasks across six repositories
(`django/django`, `matplotlib/matplotlib`, `scikit-learn/scikit-learn`, `sphinx-doc/sphinx`,
`sympy/sympy`, `pydata/xarray`), seeds 0/1/2, base commits and ranks exactly as the candidate
manifest records them. #284 changes the arms, not the tasks.

- Campaign: 277 tasks x 5 arms x 3 seeds = **4155 cells** in 6 x 5 x 3 = **90 series**.
- Pilot: one full repository at seed 0 (the repository choice belongs to #160).

## Required fields

The checker (`te_harness/vibe_campaign_plan.py`) declares every required field in `FIELDS` and
every cross-field rule in `CHECKS`. The fields, by group:

- **identity** — `_status`, `benchmark` (must name the five-arm Vibe benchmark)
- **pilot** — `pilot.repository`
- **workload** — `workload.manifest`, `workload.total_tasks`, `workload.repositories`
- **versions** — `versions.microsoft_sha`, `versions.fork_sha`, `versions.vibe`,
  `versions.model`, `versions.provider`, `versions.image_digests`
- **effective agent** — `effective.provider`, `effective.model`
- **parameters** — `parameters.generation`, `parameters.attempt`
- **analysis** — `analysis.resolution_margin`, `analysis.avoided_work_gain`,
  `analysis.method`, `analysis.frozen_at`
- **grading** — `grading.profile` (`official` or `derived`, ADR-0007)
- **cap** — `cap.amount_usd` (absent, zero or negative is a refusal)
- **estimate** — `estimate.task_runs`, `estimate.usd`
- **stop/resume** — `stop.conditions`, `resume.condition` (must name a version)
- **accord** — `accord.reference`, `accord.frozen_at`, `accord.plan_sha256`
- **reference control** — `reference_control.description`,
  `reference_control.digest_unchanged`, `reference_control.prompt_unchanged`
- **arms** — `arms.<letter>.provenance`, `arms.<letter>.sha` for each of A..E
- **scope** — `scope.arms` (exactly A..E in order), `scope.seeds` (`[0]` pilot or
  `[0,1,2]` campaign), `scope.conversations_per_task` (exactly 1),
  `scope.order` (the frozen cell order)

## Verdicts

Four verdicts, never a boolean: `incomplete` (a required field is absent, null, empty or a
placeholder), `inconsistent` (the document contradicts itself), `refused` (the document makes a
claim the campaign may not run on), `approved` (every field is filled, every rule holds). Only
`approved` authorizes spend. A refusal wins over an inconsistency, and an inconsistency over a
gap.

## What this plan does not decide

- The effective qualification of arm B and the pilot repository choice belong to #160.
- No threshold, provider, pilot repository or amount is chosen by spec #284.
- The historical four-arm plan (`docs/benchmark/campaign-plan-151/`) is a separate document
  validated by `te_harness/campaign_plan.py`; this skeleton does not replace it.
