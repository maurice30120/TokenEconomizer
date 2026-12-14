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

## What the arm could read, and what it could capture

The section above says nothing had been learned. These are the reasons, in the order the chain lost
the evidence, and the reason a replay of these archives cannot recover it either.

**The one reader that could learn asked for a tool this lane's agent never called.** The plugin is
absent from this lane (`historical-no-plugin`, ADR-0006), so the only thing that can inject is the
harness's own relay (`experiments/te_bench/code_memory_channel.py`) and the only thing that can learn
is the fold's Vibe reader, `_vibe_reads` in `tokeneconomizer/code_memory/observation.py`. That reader
keeps a tool effect only when the tool's structured result names both `path` and `content` — Vibe's
`file_system.read_file`. This lane's agent reads code the way a shell user does: an instrumented
session of the run called `file_system.bash` 38 times and `file_system.edit` 7, and never
`file_system.read_file`. `file_system.bash` answers `{command, returncode, stdout, stderr}` — "no
path, no content, deliberately", appended text being no evidence. So no read was ever attested, no
candidate could cite one, and admission had nothing to admit
([#172](https://github.com/maurice30120/TokenEconomizer/issues/172), defect two).

**The fold was handed the store, not the session inside it (#172, fixed by #173).** The stage
attests the store the CLI writes into, because a task container mints the session id and writes it
only at the end (ADR-0008); the session is the directory inside that store. The fold absorbed the
store, so the reader looked for `CURRENT` one level above where it is, `records` caught the
`FileNotFoundError` and returned `[]`, `session_unit` found no prompt, and `Digest.absorb(None)` did
nothing — silently. The finished run's state says it twice:

```console
digest: {"sessions": []}      # after ten sessions
window: 8 entries             # the native fold's window is fine
```

and the proposer was handed a blank manual (`Sessions, oldest first: []`, `Counts: reads 0,
sessions 0`). [#173](https://github.com/maurice30120/TokenEconomizer/issues/173) resolved the store
in `tokeneconomizer/trace/vibe.py`, the reader every caller shares, so a session directory, a store
holding exactly one session, and a refusal for zero or two are decided where the reading happens.
On the real store of a task of the re-run, `records(store, "vibe")` went from 0 to 82 events, and
each of the ten runs yields a digest unit with 1–2 sequences. #172's re-run, made after #170's fix
(merged as #171), shows what survived that repair: the proposer did run (`last_propose` 4 then 9,
12 971 proposer tokens, never a `proposer_failure`), and delivery was still 0 on all ten tasks.

**Nothing was captured, and nothing can be captured after the fact (#190).** A shell window is
evidence only through a capture taken at the instant the result is returned: the hook locates the
printed text in the file as it stands then, and keeps the window and the declarations it crosses,
never the text (`capture.record`). This lane had no such hook. What the capture lane armed at the
time was Pi's own reader — `capture.record` takes its host as an argument and still defaults to Pi,
"whose extension is the only one that ever called this without naming itself" — and a shell result
had no capture shape to be read through. So the archives hold the transcripts and the attempt's
trees, and no capture.

**Which is why replaying them recovers nothing.** The
[#190 replay](readtime-captures-190/README.md) reads all 36 archived sessions of this exercise — the
paid pass and the re-run #172 measured, the two series `replay_readtime_captures.py --series` names
— and the fold can only report the absence by name (`capture-missing`): a window with no capture
proves nothing, and the lane says so instead of re-reading a tree that has moved. What that replay
answers is the neighbouring question, what the hook *would* have captured on this corpus: 156
declarations from 1 107 settled results as recorded, 169 when `/testbed` is read as the archived
tree. Its own page states the two limits that keep those counts an indication: the archived tree is
the attempt's **end** state and not the file as it stood at each read — which is what the 244
`text-not-in-file` refusals under the alias are — and the trees as they were at each read are not
archived at all. Nothing in this repository turns that corpus into a delta for the mechanism.

## The −19.4 %, the hand-written trial, and the #138 series

The total is one number over ten paired conversations, and it is smaller than the spread it sits
inside. What it covers, and what it does not:

- It is a **development** run: ten of 277 tasks, one repository, one seed, one conversation per
  task, graded through the derived profile of ADR-0007. Nothing here is a qualification.
- Its Δ is the trajectory of one agent on these tasks. Across arms it ranges from −81.5 % to
  +58.7 %; within one arm, on one task, two passes of the same budget gave 1 207 509 tokens in 39
  turns and 607 603 in 23. An effect of this size is not readable inside that spread.
- It says nothing about Code Memory, because the arm delivered **0** characters on all ten tasks.
  It measures the lane.

**The delivery trial with a hand-written entry.** The console block above — a card conjured by hand
over `validators.py`, matched against the `cat … | sed -n '1,120p'` this run actually issued — is a
rehearsal of the seam, not a result of this series. One command, one hand-written entry, no agent,
no fold, no stock: it establishes that the mention matcher would have delivered had anything been
there to deliver, which is why "delivered nothing" on these ten tasks reads as a statement about the
stock and not about the seam.

The other hand-written trial is [#190](https://github.com/maurice30120/TokenEconomizer/issues/190)'s
second half, a shape check for the same reason: a capture whose inputs are real — one declaration of
`docs/assets/results_overview.py`, printed the way a shell result carries it — folded end to end
with a **hand-written candidate standing in for the proposer**: one catalogue entry, admitted on a
symbol proof, 221 characters delivered after a mention. Real file, real payload shape, invented
proposal, and no claim about what a model would write or about a saving.

**The paid series [#138](https://github.com/maurice30120/TokenEconomizer/issues/138), and the
delivery verified after it.** #138 ran the same ten Django tasks again, paid, in the `knowledge-only`
arm — today's `code-memory-only` — at representation C, once the proposer's transport was fixed: 9
of 10 resolved, as here; 60 917 proposer tokens over two real ticks, which #138's own record places
on the `django__django-10914` and `django__django-11095` tasks — the fifth and the tenth of the
window; **6 entries admitted**. In series the result did not move —
`knowledge_injected_chars` was 0 on all ten rows, because no later task of the window names the file
those entries cover.

Beside that record, the arithmetic the product's own rule derives, because the two disagree: at
cadence 5 a tick fires on the **fourth** finished conversation and then every five
(`tokeneconomizer/microskills/distiller.py`: `Distiller.__init__` starts `last_propose` at -1,
`Distiller.update` increments `now` and then tests `now - last_propose >= PROPOSE_EVERY`). For this
window that is `django__django-10880` and `django__django-11087` — the fourth and the ninth — not
the fifth and the tenth #138 recorded. The off-by-one is #138's, and a paid run has now settled it:
[the xarray series of #199](xarray-window-174/run-199.md) is the same shape — ten tasks, seed 0,
cadence 5 — and its proposer ticked on the **fourth** and the **ninth** finished conversations
(`code_memory.proposer_tokens` 7 891.653 on the fourth, and `last_propose: 9` at `now: 10` in the
series' state), which is where the rule above puts them. What this page still cannot see is #138's
own traces, so what it can say is that a real run of the lane agrees with the arithmetic and not
with the fifth-and-tenth numbering; that the rule is what the code does, and not what this page
wishes it did, is pinned against the product itself in
`experiments/tests/test_xarray_window_preflight.py`.

The delivery was verified **after** the ten tasks, outside the series, on the state the series had
really learned: a real tool call naming `tests/queries/test_qs_combinators.py` received 958
characters in 4 cards. So #138 establishes that an entry can be learned from a read this chain
proved and then delivered on a mention. It does not establish a delivery *during* a series, and says
nothing about this page's figures. Its own note is worth carrying: the same arm now produces entries,
so the cost comparison of #166 no longer measures the same thing.

## Names: the ones this page uses, and the ones its archives carry (#189)

This page is written after [#189](https://github.com/maurice30120/TokenEconomizer/issues/189), which
renamed Knowledge to **Code Memory** with no alias and no migration: state directories, ledger keys,
the delivery event type and the arm names all changed, the old files stay on disk untouched, and a
new stock starts empty (`CLAUDE.md`). So the page says `code-memory-only`,
`code_memory_injected_chars` and `code_memory.recovered`, while the artifacts of this run say
`knowledge-only` — the arm directory the #190 replay reads,
`results-paid/knowledge-only--development/django_s0` — `knowledge_injected_chars` and
`knowledge.recovered`. The last of those is today the `recovered` key of the fold row
(`tokeneconomizer/plugin/fold.py`), which is what carries the diagnostics of a composed read: how
many observations the lane added, how many one window covered (`whole`), how many several covered
between them (`assembled`), how many windows were weighed as pieces (`fragments`), and one named
refusal per loss (`cross-root`, `uncovered-line`, `capture-missing`, `no-declaration`,
`text-not-in-file`, …), as [docs/ARCHITECTURE.md](../ARCHITECTURE.md) states the lane. A reader
matching a line of the table above to a file on disk maps the two spellings; nothing in the product
does it for them. The rules the run is read under keep their own pages: [ADR-0004](../adr/0004-qualified-code-memory-signal.md)
for the name a symbol is signalled by, [ADR-0006](../adr/0006-product-and-benchmark-proposer-cadences.md)
for the cadence and the counting unit, [ADR-0007](../adr/0007-derived-grading-profile-for-one-instance.md)
for the derived profile, [ADR-0008](../adr/0008-container-recorded-session-origin.md) for the
session origin a container lane records.

## What a later series would have to observe

Nothing above measures the effect of a learned and delivered entry, and none of the observations
below exists for this series. They are what a run has to retain, task by task, for that effect to be
readable at all:

- **The read.** How many settled tool results a reader answered, how many the presented-result lane
  captured (the windows, and the declarations they state), and every refusal by name — the stage
  where this run lost everything.
- **The fold.** The lane's own record — `observations`, `whole`, `assembled`, `fragments`,
  `refused` — kept apart so a declaration several windows proved cannot hide behind one a single
  window did, and what the digest retained of it under the session budget.
- **The admission.** Proposals, admissions and refusals by reason, against a stock that starts empty
  and persists between tasks, with the entry's identity and the reads of *this* series it cites.
- **The delivery.** A natural mention in a later task of the same series, naming the covered path or
  symbol, with the entry's id and the characters and tokens delivered — and, counted apart, a
  mention that produced no delivery and a re-read of the covered code afterwards.
- **The cost and its unit.** Tasks, finished Sessions and proposer cycles counted separately
  (ADR-0006); the proposer's own tokens; the injected text counted once, and flagged when the agent
  usage already includes it; `N/A` wherever the traces cannot tell the two cases apart, never a zero.
- **A variance bound.** At least two passes of the same arm on the same task, on the model and
  profile the series pins — this page's own bound is 1 207 509 against 607 603 tokens on one task —
  because an effect smaller than that spread is not one a reader can see.
- **The archives that make any of it checkable.** The tree as it stood at each read, or the capture
  taken at that instant; without one, an off-line replay of the series can only state a lower bound
  (#190).

The chain stood at its first stage when this run ended, and reached the delivery stage only outside a
series (#138). A run that observes a delivery **during** the series, on an entry whose provenance is
a read of that same series, is the first whose cost difference would be evidence about Code Memory;
until one exists, the figures above stay what they were measured as.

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
cd <this checkout>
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

## Run outputs

This page adds no run output to the repository: no transcript, no row, no stream, and no table
derived from one. The repository keeps those out of git (`.gitignore`), and the exception list is
exhaustive -- the paper's headline results in `README.md`, the run outputs of
`docs/benchmark/refusals-113/` and `experiments/tests/fixtures/` re-included by name (the
December 6 fixture and the two `refusals-113/` streams, each with its reason beside the `!` line),
the committed `qualification-159` pair, and the `xarray-window-174` selection-and-preflight pair.
`docs/benchmark/vibe-20261206/manifest.json` is an exception of a different kind, versioned as
references and derived tables instead of content; `CLAUDE.md` states all of it and is the list this
section does not restate.

A page is a report, not a run output, and this one says where each figure came from. The tables
above are the **paid run's**, read from rows that stay outside git: this page is their record, which
is the reason it exists and the reason it is not a re-inclusion. The figures in "What the arm could
read, and what it could capture" -- `last_propose` 4 then 9, the 12 971 proposer tokens, the
store's 0 -> 82 events, the tool-call histogram -- are read from the **re-run's** outputs, which
also stay outside git and which no committed document reproduces: they are the diagnosis's
evidence, each one next to the defect it located, not a figure a reader recomputes from this tree.
Everything else quoted above is either an attested counter of the issues it cites or a figure the
[#190 page](readtime-captures-190/README.md) publishes with its own provenance and limits.

## The chain, proven through the lane rather than around it (#174)

The two attempts above are a matcher probe and a hand-written candidate on a captured checkout. What
neither of them did was go through the HISTORICAL VIBE LANE itself, which is what a series on this
lane actually uses. That is now the shape of the proof
(`experiments/tests/test_delivery_174.py`), and it is still not a measurement of effect:

- the lane's entry point builds the runner (`te_harness.vibe_swebench:make_runner`);
- the relay is the one that lane registers -- a TCP `CodeMemoryChannel` in the Vibe home's
  `hooks.toml`, `type = "post_tool"`, with a command string that this test executes as the CLI
  would, payload on stdin, block on stdout;
- the block is produced at the instant the result is presented (`capture.record`), folded by the
  product, admitted on a symbol by a HAND-WRITTEN candidate, and delivered on a LATER task's
  ordinary `grep`. The admitted entry's own id and its own text are what come back; a second
  candidate is refused by name (`symbol-not-observed`) and never delivered;
- no container, no CLI, no model call, and the stock starts EMPTY.

What it establishes is that the delivery half of the chain is wired on the lane this run used, and
that the earlier failure was "nothing admitted", not "nothing deliverable". What it does not
establish is unchanged: a proposer's quality, a saving, or an effect. The window the next series
runs on is frozen in [`xarray-window-174/`](xarray-window-174/README.md), and its preflight spends
nothing.
