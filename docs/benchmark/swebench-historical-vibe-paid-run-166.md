# The historical Vibe lane, paid: ten Django tasks, two arms, one seed (#166)

This page documents the **first paid run** of the historical SWE-Bench lane on Vibe
(`experiments/te_harness/vibe_swebench.py`, #166): ten consecutive Django tasks, seed 0,
`baseline` and `code-memory-only`, one conversation per task, twenty conversations in
total. It states what ran, what it measured, what it cost, and — the part that matters
most — what it does not establish.

> **This is not a qualification and not a benchmark score.** The run is
> `--development` (#157): every row carries `qualification=development` and stays out of the
> official aggregate. The grading table is the **derived** profile of ADR-0007, so a resolve
> here is comparable with another run graded through that same table and with no published
> SWE-bench figure. Nothing below opens a campaign.

## What ran

| piece | value |
|---|---|
| lane | `vibe/te_harness.vibe_swebench:make_runner/historical-no-plugin` — plugin **absent** |
| CLI | Vibe 3.2.1, Linux standalone tree mounted read-only, attested from its own metadata |
| model | `deepseek-v4-1-flash-1017`, `--thinking high` |
| grading | `swebench==3.0.0` `make_test_spec(...).eval_script` in the container, `get_eval_report` on the host |
| grading rows | the derived TE profile (`te277-django7530-grading-v1`, ADR-0007), 277 rows |
| window | the first 10 Django tasks of the frozen TE order, one seed (0), one repo |
| host | Docker 29.10.1, x86_64, official amd64 images, `TE_SWEBENCH_MAX_CPUS=8` |

## What it measured

Ten comparable pairs, one conversation per task per arm. `injected` is the number of
characters the Code Memory relay delivered into the agent's context.

| task | baseline tokens | code-memory tokens | Δ | baseline $ | code-memory $ | injected |
|---|---:|---:|---:|---:|---:|---:|
| `django__django-7530` | 553 128 | 607 603 | +9.8 % | 0.0233 | 0.0243 | 0 |
| `django__django-10097` | 888 510 | 797 334 | −10.3 % | 0.0285 | 0.0319 | 0 |
| `django__django-10554` | 827 356 | 755 940 | −8.6 % | 0.0277 | 0.0258 | 0 |
| `django__django-10880` | 191 297 | 263 344 | +37.7 % | 0.0102 | 0.0120 | 0 |
| `django__django-10914` | 692 010 | 351 711 | −49.2 % | 0.0192 | 0.0181 | 0 |
| `django__django-10973` | 615 261 | 212 578 | −65.4 % | 0.0265 | 0.0143 | 0 |
| `django__django-10999` | 402 709 | 434 773 | +8.0 % | 0.0181 | 0.0186 | 0 |
| `django__django-11066` | 297 113 | 54 940 | −81.5 % | 0.0144 | 0.0037 | 0 |
| `django__django-11087` | 1 437 010 | 1 114 248 | −22.5 % | 0.0405 | 0.0330 | 0 |
| `django__django-11095` | 215 234 | 341 654 | +58.7 % | 0.0096 | 0.0133 | 0 |
| **total** | **6 119 628** | **4 934 125** | **−19.4 %** | **0.2180** | **0.1950** | **0** |

Resolved: **9 of 10 in both arms**, on the same task (`django__django-10097` fails in both,
with the patch applied and its tests red). The official grader ran on all twenty
conversations; every row carries `patch_successfully_applied: true`.

Spent on the whole exercise, including the passes Docker killed and the cells re-run:
**0.6502 USD** of the 15 USD cap.

## Why the −19.4 % is not a saving

The Code Memory arm delivered **nothing**: `code_memory_injected_chars` is 0 on all ten tasks,
the series' state ends with `facts: {}`, `extractors: {}`, `opt_tokens: 0.0` and
`last_propose: 10`. The arm ran as a baseline with the relay attached.

**And the proposer never ran.** `last_propose` advanced to 10 while `opt_tokens` stayed at 0
is the fingerprint: `distiller._maybe_propose` swallows the side call's exception, advances the
tick, and returns. The call it swallowed was this lane's own transport bug (#170): the
mechanisms run their proposer on the HOST, and `optimizer_call` handed it `self.vibe` — the
**Linux** tree the task container needs, which this host cannot execute:

```console
$ /path/to/vibe-linux/bin/vibe --version
zsh: exec format error
```

One binary cannot serve both sides. It is now resolved apart (`TE_VIBE_HOST_BIN`, else the host
install), and a tick whose call dies records *why* on the row (`code_memory.proposer_failure`)
instead of reading as a mechanism with nothing to say.

The delivery seam itself was never the problem: it works off the call's TEXT, whatever the
tool. On the real command this run issued (`cat django/core/validators.py | sed -n '1,120p'`),
the matcher finds no mention with no Code Memory, and exactly one the moment a card covers that
file:

```console
no Code Memory                 -> 0 mentions
a card covering validators.py   -> 1 mention ('validators.py', 'django/core/validators.py', 2, 'file')
```

So a `cat` in a shell would have delivered; there was simply nothing to deliver, because
nothing had ever been learned.

The difference is therefore the trajectory variance of one agent on these tasks, and it is
large enough to swallow any effect of this size:

- across arms, per task, from **−81.5 %** to **+58.7 %**;
- within one arm on one task, across two runs of the same conversation budget:
  `django__django-7530` in `code-memory-only` took **1 207 509 tokens / 39 turns** on the first
  pass and **607 603 tokens / 23 turns** on the second, with nothing delivered in either.

When the transport is fixed and a window does produce facts, the same page has to be rewritten:
**this run measures the lane, not the mechanism**.

## What this is

A real, paid, end-to-end run of the lane: the official image, the real CLI, a native export
per conversation, the answer-key guard, the official grader, and twenty conversations for
under a dollar. It is the evidence the matrix row was waiting for, and it found two defects
the offline tests could not (`#168`: the project env's `-e` flags reaching the CLI's argv, and
the Code Memory fold refusing a container-recorded session origin, ADR-0008).

## What this is not

- **Not a qualification.** Development mark, ten of 277 tasks, one seed, one repository; a
  campaign is refused `unqualified-lane` and stays refused.
- **Not comparable to a published score.** One grading row comes from the derived profile
  (ADR-0007); the official lists are untouched and still reproduce their anomaly.
- **Not a measurement of the mechanism.** Nothing was delivered, so nothing was saved or
  spent by it. The arm's cost difference is variance, not effect.
- **Not a statement about the other 267 tasks**, the other repositories, or the other arms.

## Reproducing it

```bash
cd /Users/damien/Documents/TokenEconomizer
export MISTRAL_API_KEY="$(security find-generic-password -s ai.mistral.vibe -a MISTRAL_API_KEY -w)"
env PYTHONPATH=experiments:. \
  VIBE_BIN=<linux tree>/bin/vibe \
  TE_SWEBENCH_GRADING=$PWD/experiments/.native-runs/te136-derived/grading.json \
  TE_SWEBENCH_REPO=<site-packages of swebench 3.0.0> \
  TE_SWEBENCH_MAX_CPUS=8 \
  .venv/bin/python -m te_harness.four_arm_qualification \
  --repo django/django --tasks 10 --seed 0 --arm baseline --arm code-memory-only \
  --cycles 1 --development --agent vibe --runner te_harness.vibe_swebench:make_runner \
  --model deepseek-v4-1-flash-1017 \
  --state-root <state> --results-root <results> \
  --tasks-file <the 277 tasks, with their problem statements> --out <document.json>
```

The images are pulled once per instance (~4.4 GB each, ~6 GB in total here: instances share
their base layers per Django version). The driver resumes by skipping tasks that already have
a row, so a killed pass is continued rather than repeated — provided its state file was not
overwritten by a pass that never reached the daemon.
