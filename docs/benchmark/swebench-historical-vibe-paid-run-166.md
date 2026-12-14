# The historical Vibe lane, paid: ten Django tasks, two arms, one seed (#166)

This page documents the **first paid run** of the historical SWE-Bench lane on Vibe
(`experiments/te_harness/vibe_swebench.py`, #166): ten consecutive Django tasks, seed 0,
`baseline` and `knowledge-only`, one conversation per task, twenty conversations in
total. It states what ran, what it measured, what it cost, and — the part that matters
most — what it does not establish.

Its figures are unchanged since it was written. What changed is the part below the tables: the
diagnosis of #172, the session-storage fix of #173, the fact that its archives hold no shell
capture, the later Vibe series that did learn (and the delivery it verified outside the series),
what the −19.4 % does and does not cover, and what a future effect measurement would need.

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
characters the Knowledge relay delivered into the agent's context.

| task | baseline tokens | knowledge tokens | Δ | baseline $ | knowledge $ | injected |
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

The Knowledge arm delivered **nothing**: `knowledge_injected_chars` is 0 on all ten tasks,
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
install), and a tick whose call dies records *why* on the row (`knowledge.proposer_failure`)
instead of reading as a mechanism with nothing to say.

The delivery seam itself was never the problem: it works off the call's TEXT, whatever the
tool. On the real command this run issued (`cat django/core/validators.py | sed -n '1,120p'`),
the matcher finds no mention with no Knowledge, and exactly one the moment a card covers that
file:

```console
no Knowledge                    -> 0 mentions
a card covering validators.py   -> 1 mention ('validators.py', 'django/core/validators.py', 2, 'file')
```

So a `cat` in a shell would have delivered; there was simply nothing to deliver, because
nothing had ever been learned.

The difference is therefore the trajectory variance of one agent on these tasks, and it is
large enough to swallow any effect of this size:

- across arms, per task, from **−81.5 %** to **+58.7 %**;
- within one arm on one task, across two runs of the same conversation budget:
  `django__django-7530` in `knowledge-only` took **1 207 509 tokens / 39 turns** on the first
  pass and **607 603 tokens / 23 turns** on the second, with nothing delivered in either.

When the transport is fixed and a window does produce facts, the same page has to be rewritten:
**this run measures the lane, not the mechanism**.

## What was diagnosed afterwards: two defects, not a narrow window (#172, #173)

The paragraph above ended on a hypothesis — that a window producing facts was what this run was
waiting for. The re-run of the same ten tasks, seed 0, with `TE_VIBE_HOST_BIN` set, refuted it: the
proposer DOES run (`last_propose` 4 then 9, `opt_tokens` 12 971, no `proposer_failure` on any row),
`knowledge_injected_chars` is still 0 on all ten, and `facts`/`extractors` are 0. Two separate
defects were behind that, and neither of them is the size of a window.

**The fold digested the session STORE, not the session (#172 defect 1, fixed by #173).** The stage
attests the store — a task container mints the session id and writes it only at the end — and
resolves it to the single session inside for validation, then absorbed the store itself.
`trace.vibe.messages` looked for `CURRENT` at the store, one level above the directory that holds
it, raised `FileNotFoundError`; `records` fails closed and returned `[]`; `session_unit` returned
`None` for want of a prompt; `Digest.absorb(None)` did nothing and said nothing. The fingerprint on
the finished run is `digest: {"sessions": []}` **after ten sessions**, and the proposer was handed
an empty manual (`Counts: reads 0, sessions 0`) — so `{"extractors": [], "facts": []}` was the
correct answer to the question it was actually asked. #173 moved that resolution into
`tokeneconomizer/trace/vibe.py`, the reader every caller shares: a session directory is read as
itself, a store as the ONE session inside it, and zero or two sessions are refused rather than
guessed (#73). On the real store of `django__django-11095`, `records` went from 0 to 82 events,
prompts from 0 to 1 and replies from 0 to 36.

**This lane never produced the evidence the digest retains (#172 defect 2).** With the path fixed,
the ten units still carried 0 retained observations: `_vibe_reads` keeps a tool effect only when
its STRUCTURED result names a `path` and returns `content`, which is what `file_system.read_file`
does — and this agent reads code with the shell. Instrumenting one finished session:
`tool calls: [('file_system.bash', 38), ('file_system.edit', 7)]`. `file_system.bash` returns
`{command, returncode, stdout, stderr}` by design, because a result's rendered TEXT is never
evidence (a hook may append to a rendering). The answer is not a relaxation of that rule but a proof
taken at the instant the result is returned: the read-time capture of #190.

So the perimeter is now stated rather than assumed: on THIS run the only reader that could have
attested a read was `_vibe_reads` (`file_system.read_file`), no capture existed in the binary that
produced it, and the symbolic proofs it generated are therefore **none**. What that reader and the
fold do with a symbol is measured off-line on the same archives — see
[`docs/benchmark/readtime-captures-190/README.md`](readtime-captures-190/README.md) and the
qualified signal in [ADR 0004](../adr/0004-qualified-knowledge-signal.md).

**No shell capture exists in these archives.** The thirty-six Vibe sessions this run's corpus holds
were recorded before that capture existed, so they carry none, and the fold names the absence
(`capture-missing`) instead of going to look for the text in a tree that has moved since. A replay
of the archives therefore cannot show what a capture would have proved, and the #190 page publishes
what the hook WOULD have captured on them as an INDICATION — 28 windows and 156 declarations as
recorded, 31 and 169 with `/testbed` read as the archived tree — under the two limits that decide
those figures: the archived tree is the END state of the attempt, and these sessions ran in a
container whose checkout was `/testbed`. It publishes no before/after delta for the same reason, and
nothing here re-measures it.

## The later Vibe series, and the delivery it verified (#138)

A series run AFTER this one — the same ten Django tasks and seed, `knowledge-only`, agent Vibe,
with the read-time capture in place — did learn, and its numbers are its own, not a correction of
the table above: **9 of 10 resolved, identical to this run**, 60 917 proposer tokens over two real
ticks (tasks `10914` and `11095`), and **6 Knowledge admitted**. The isolated task it ran first
yielded one retained symbolic unit: `MigrationExecutor.should_skip_detecting_model`, window 299–312
of `django/db/migrations/executor.py`, proof `kind: symbol`, ref
`django__django-7530#attempt1/0.0`.

Its delivery is the case this page has to be careful about. `knowledge_injected_chars` is 0 on all
ten of its rows, and that is not a delivery failure: no LATER task in the series names the file the
six cards are about (all six are about `tests/queries/test_qs_combinators.py`, which is a finding
about the proposer's quality — #122 — and not about delivery). The delivery that WAS verified —
**958 characters, 4 cards**, on a real tool call naming
`tests/queries/test_qs_combinators.py` — was made on the state the series actually learned, **outside
the ten-task series**. A reader must not add it to a per-task row, and must not read this later
series as a measurement of effect either: same 9/10, zero delivered characters inside the series,
and one task's variance is larger than any effect (see the two bullets above).

## The hand-written delivery attempt, and what it does and does not establish

Two different things get read as "delivery was verified", and neither is a measurement of effect.

1. The **matcher probe** quoted above, in *Why the −19.4 % is not a saving*: the real command this
   run issued finds no mention with no Knowledge and exactly one the moment a card covers
   `django/core/validators.py`. That shows the seam reads the TEXT of a shell call — it says nothing
   about a card existing, because nothing had been learned.
2. **#190's second half** — one capture whose inputs are real, taken on a checkout:
   `sed -n '62,73p' docs/assets/results_overview.py`, the declaration `rounded_bar` at lines 62–73
   (proof `480e9e2b2883`), one catalogue entry of 736 characters, `admitted` on `symbol`, and **221
   characters** delivered after a mention of the symbol. The candidate that cites it is
   HAND-WRITTEN: no model wrote it, and the file, the command and the printed text are a real
   checkout's while the sessions are not this run's. What it establishes is the shape end to end —
   capture, fold, admission on a symbol, delivery after a mention, with no model call — and nothing
   about what a proposer would write, how much of it would be useful, or what it would save.

## What a future effect measurement of a learned and delivered Knowledge needs

#159 keeps its own qualification criteria and #133 its own measurement protocol; nothing here
shortens either. What this run and its successors make checkable is the evidence CHAIN, so a future
measurement has to observe, per task, in this order:

1. **a capture** — `knowledge.capture.state` is `observed` on the task row (#174). Any other state
   (`capture-absent`, `capture-refused`, `capture-lost`, `not-in-digest`, `no-eligible-read`,
   `host-read`, `n/a`) names why the chain stops there and is a reason to fix the lane, never a
   zero to average.
2. **a symbolic proof** — `knowledge.capture.symbols` is non-empty and the observation's proof is a
   declaration's (`kind: symbol`), not a file's.
3. **an admission citing that unit** — `knowledge.ledger.per_task.admitted` and
   `knowledge.ledger.per_task.refusals`, by the product's own reason; a refusal here is a different
   finding from nothing captured.
4. **retention** — `knowledge.capture.digest.retained` > 0, so the unit reached the digest at all
   (the per-session budget is 16 000 characters and a session that retains nothing can prove
   nothing).
5. **a delivery after a mention** — `knowledge.delivery.state` (#174) with
   `knowledge.ledger.per_task.cards` and `injected_tokens`, read apart from the four above. It needs
   a LATER call in the series that names the covered file or symbol: this run had none, and the next
   series had six admitted cards whose file no later task named. A series of ten tasks may simply
   have no mention, and that is not an effect of zero. `delivery` names WHICH case a task is —
   `delivered`, `no-mention`, `nothing-injectable`, `allowance-spent`, `unattributable`, or `n/a`
   when no call reached the relay at all — because the three silences were previously one zero.
6. **the version the card was read on** — a read-time proof verifies against the bytes the read
   returned, so the trees have to be kept (`TE_KEEP_WORKSPACES=1`) and `stale-proof` counts read as
   what they are.
7. **a comparison that can see an effect** — both arms, more than one seed, and enough tasks that
   one agent's trajectory variance (±58.7 %/−81.5 % per task above) cannot stand in for it; the
   frozen-stock comparison of #120 is that design, and only then does #133 measure cost and value.

## What a reader no longer has to assume

Before #173 and #174, a row saying `knowledge_injected_chars: 0` had to be read on faith. It could
be a task that read nothing in a shape Knowledge keeps, a capture the wiring never took, a capture
that was refused, an observation its session's budget dropped, a cycle that admitted nothing, or a
delivery that found no mention — and the section above had to be reconstructed by hand from
symptoms (the proposer's tick against `opt_tokens`, an empty `digest.sessions`, the tool names
inside one session). Each of those is now its own field, and the task row names the case:
`knowledge.capture` with its `state`, `observations`, `whole`/`assembled`/`fragments`, `symbols`,
`refused`, `hook_refusals`, `digest` and the `limits` of its counters; `knowledge.skipped` for a
task the series could not learn from, with the reason; the fold's own `recovered` record; and
`knowledge.proposer_failure`, so a tick whose side call died never reads as a mechanism with nothing
to say. Capture and fold stay apart from admission (`knowledge.ledger`) and from delivery
(`cards_injected`), which is what makes the four-way question answerable at all. A reader no longer
has to assume WHY a task delivered nothing — and does not have to assume that −19.4 % is a saving,
which it is not.

## What this is

A real, paid, end-to-end run of the lane: the official image, the real CLI, a native export
per conversation, the answer-key guard, the official grader, and twenty conversations for
under a dollar. It is the evidence the matrix row was waiting for, and it found two defects
the offline tests could not (`#168`: the project env's `-e` flags reaching the CLI's argv, and
the Knowledge fold refusing a container-recorded session origin, ADR-0008).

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
  --repo django/django --tasks 10 --seed 0 --arm baseline --arm knowledge-only \
  --cycles 1 --development --agent vibe --runner te_harness.vibe_swebench:make_runner \
  --model deepseek-v4-1-flash-1017 \
  --state-root <state> --results-root <results> \
  --tasks-file <the 277 tasks, with their problem statements> --out <document.json>
```

The images are pulled once per instance (~4.4 GB each, ~6 GB in total here: instances share
their base layers per Django version). The driver resumes by skipping tasks that already have
a row, so a killed pass is continued rather than repeated — provided its state file was not
overwritten by a pass that never reached the daemon.

## Run outputs

This page adds no run output to the repository: no transcript, no row, no stream, and no table
derived from one. The repository keeps those out of git (`.gitignore`), and the exception list is
exhaustive — the paper's headline results in `README.md`, the three run outputs re-included by name
(the December 6 fixture and the two `refusals-113/` streams, each with its reason beside the `!`
line), the two `docs/benchmark/` artifacts versioned as references and derived tables instead of
content (`vibe-20261206/manifest.json`, `te-workload-136/consolidation.json`), and the one
committed `qualification-159` pair.

A page is a report, not a run output, and this one says where each figure came from. The two tables
above are the **paid run's**, read from rows that stay outside git: this page is their record, which
is the reason it exists and the reason it is not a re-inclusion. The figures in "What was diagnosed
afterwards" — `last_propose` 4 then 9, `opt_tokens` 12 971, the store's 0 → 82 events, the tool-call
histogram — are read from the **re-run's** outputs, which also stay outside git and which no
committed document reproduces: they are the diagnosis's evidence, each one next to the defect it
located, not a figure a reader recomputes from this tree. Everything else quoted above is either an
attested counter of the issues it cites or a figure the
[#190 page](readtime-captures-190/README.md) publishes with its own provenance and limits.

## The chain, proven through the lane rather than around it (#174)

The two attempts above are a matcher probe and a hand-written candidate on a captured checkout. What
neither of them did was go through the HISTORICAL VIBE LANE itself, which is what a series on this
lane actually uses. That is now the shape of the proof
(`experiments/tests/test_delivery_174.py`), and it is still not a measurement of effect:

- the lane's entry point builds the runner (`te_harness.vibe_swebench:make_runner`);
- the relay is the one that lane registers — a TCP `KnowledgeChannel` in the Vibe home's
  `hooks.toml`, `type = "post_tool"`, with a command string that this test executes as the CLI
  would, payload on stdin, block on stdout;
- the block is produced at the instant the result is presented (`capture.record`), folded by the
  product, admitted on a symbol by a HAND-WRITTEN candidate, and delivered on a LATER task's
  ordinary `grep`. The admitted entry's own id and its own text are what come back; a second
  candidate is refused by name (`symbol-not-observed`) and never delivered;
- no container, no CLI, no model call, and the stock starts EMPTY.

What it establishes is that the delivery half of the chain is wired on the lane this run used, and
that the earlier failure was "nothing admitted", not "nothing deliverable". What it does not
establish is unchanged: a proposer's quality, a saving, or an effect.

## The development window this run's successor uses (#174)

The next series on this lane is frozen before any paid call: `pydata/xarray` positions 12 to 21 of
the TE manifest, in that order, two paired arms (`baseline`, `knowledge-only`), seed 0, protocol
`historical-no-plugin`, one conversation per task without retry, cadence five with no forced first
cycle, and each arm in its own cell from an EMPTY stock
(`experiments/te_harness/development_window.py`). It runs in `--development`, so its rows are filed
under `<arm>--development` with `qualification=development` and no aggregate can hold them as a
campaign row; its preflight asks `docker image inspect` (which never pulls) and writes nothing under
the state root, which is what `four_arm_qualification.main`'s #184 note now guarantees. The window
is checked against the manifest by name: a substituted task and a reordered window are different
refusals, because a series whose later task is not later measures nothing.

None of this touches the −19.4 %: it is a different corpus, a different lane arm and a development
run. What a series on this window could show is whether an entry admitted from one task's read is
delivered on a later one — the evidence chain above, per task, which this run had no way to state.
