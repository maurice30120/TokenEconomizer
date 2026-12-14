# Where the Code Memory chain stops, per task (#196)

One offline replay of a recorded series through the whole chain -- read-time capture, the fold,
admission into the stock, delivery after a mention -- and a report that says, task by task, which
rung produced nothing and why. The script is
`experiments/scripts/replay_code_memory_chain.py`; it writes a `report.json` under `--out` and
commits nothing. No model is called anywhere: the proposer's answer is the reply the run logged.

> **What this page does not establish.** It publishes no figure. No recorded corpus is replayed
> on this page, and the traces this report reads are out of git by design: what is pinned is the
> machinery, on the synthetic trace of
> `experiments/tests/test_code_memory_chain_196.py`. So what the page fixes is the diagnostic's
> vocabulary and what each column counts -- not a measurement of a saving, a quality or a
> resolution, and certainly not the paid series #199, which is what this report is a reading
> instrument FOR. And a `N/A` is never a zero: where the recorded traces cannot decide a column,
> the document says so with its reason instead of printing one.

## Why a second offline replay

#190 (#190's page: [`readtime-captures-190`](../readtime-captures-190/README.md)) replays the hook
and one capture whose inputs are real. It answers "what would the capture have pinned?". It does
not answer the question #199's series raises once per task -- **a task learned nothing: which
rung threw the evidence away, and was it even there?** The four answers differ in what a
maintainer would do next, and today all four read as the same zero:

| the task's evidence | what a reader must conclude |
| --- | --- |
| no eligible read | the session settled no result that could be a read: nothing to prove, nothing to fix |
| capture absent or lost | code was shown and nothing pinned it: the hook did not run, was not installed, or the store is gone |
| capture refused, by name | the hook ran and the window did not locate (`text-not-in-file`, `no-path-hint`, `unattested-path`, `unsupported-language`, `ambiguous-declaration`, ...) |
| observation dropped from the digest | the window located and the fold built it, and the session's own budget dropped it before the proposer ever read it |

The reason strings of the second and third cases are the product's own
(`tokeneconomizer/code_memory/capture.py`, `observation._vibe_recovered`, `digest._retain`). None is
invented here.

The second case has two shapes, and the report tells them apart in `reason` rather than in `case`,
because they are the same fact seen from two places: a capture that was never taken leaves the store
EMPTY (the hook did not run, or was not installed, or refused silently), and the report writes its
own sentence about the results that presented text; a store the wiring LOST -- deleted, redirected,
unmounted before the fold -- is the harness's own `capture-lost: attempt N's captures are gone
from ...` on the row, with `reason_source: harness`, and the fold's columns stay `N/A` with that
sentence beside them. `CodeMemoryStage.attest_attempt` creates the directory before the agent runs,
which is what makes the two distinguishable at all: a directory that is gone at fold time was lost,
and one that is there and empty never held anything.

## What it composes

Nothing in the chain is restated. The script drives the objects the harness's own per-task cycle
drives, and reads the records they leave:

| rung | what the report reads | whose record |
| --- | --- | --- |
| read | the session's settled tool results | `trace.vibe.tool_effects`, the session's own projection |
| capture | the capture store, **before** the fold discards it | `capture.load` / `capture.refusals` |
| fold | the observations `session_unit` handed to `_retain` | `replay_vibe_digest._RetentionProbe` (the #95 measurement seam) |
| fold (the lane) | how many windows the additive lane weighed as pieces, how many observations it added and assembled, and what it refused by name | `observation._recovered`'s own record, kept on the harness row as `recovered` |
| digest | what the session's budget kept, and whether it is citable | `Digest.sessions`, `digest.citable` |
| admission | the per-task ledger and the row | `CodeMemoryStage.ledger()["per_task"]` / `row()` |
| delivery | the cards this task's calls were given | `CodeMemoryStage`'s `_given`, and `mentions.named_files` on the same call |

The hook is replayed by `replay_readtime_captures.post_tool` on the attempt's archived `tree`; the
proposer is `replay_vibe_digest.RecordedProposer`; the fold, the ledger and the row are
`CodeMemoryStage`'s. Two trusts follow from that and are worth stating: the capture store is read
before `after_task` because the product discards it once the fold has taken what it can, and the
mention list is asked of the same seam the gate asks, on the same call and a stock the gate did not
change.

## What a line says

`render()` prints one line per task and the unit of every column above it. Each column is one
figure in its own unit -- declarations, observations, digest units, proposals, cards -- and no
figure is ever summed with another column's:

```
task      case              verdict     reached    stopped   read capt decl obs asm frag kept drop prop adm cards reason
<task-2>  capture-refused   delivered   delivery   -         1    0    0    0   0   0    0    0    0    0   1     -
```

That block, and the `followed entries` one below, are the shape the synthetic trace of
`experiments/tests/test_code_memory_chain_196.py` produces, with the figures left as
placeholders: this page publishes no run.

That line is the whole point: the task's own capture was refused, AND it was given the card an
earlier task earned. `case` answers "what became of this task's own evidence"; `verdict`,
`stopped_at` and `reason` answer "where did this task's chain end". Masking either behind the
other would misname what happened, so the report states both.

Two read columns keep "code was shown" precise: `read.presented` counts the results that put text
in front of the model, and `read.reader` the ones that name their file and show its text -- a
window the host's own read reader answers for, which is evidence only through a capture. So the
absent-capture case can say whether the code was shown as a window or as a printed result, which
are not the same failure.

Two more figures keep a line honest at the cadence the paid series runs. `admission.ticked` says
whether this task's fold made the proposer call at all -- the product ticks when
`now - last_propose` reaches the cadence, and `last_propose` starts at -1, so a short series can
end with no cycle ever having run. Without it, "nothing was admitted" would be a false reason: the
proposer was never asked, and the line says so (`no-proposer-tick`). `delivery.injectable` counts
the entries the stock held when this task's calls ran, which separates "nothing was deliverable"
from "nothing named what was there".

`stopped_at` is the rung AFTER the last one that produced anything -- and `reached` is that last
one. Both are derived from one walk of the rungs, including for a task the fold refused: a task
whose capture held reached the capture even when the fold then refused to learn from it, and the
line says `reached: capture`, not `reached: read` because the fold was refused. A task whose
admission an earlier task's later mention completed has `stopped_at: null`: its chain did not stop,
it continued.

`reason` is why that rung produced nothing, and `reason_source` says whose string it is, because
three kinds are printed there and they are not interchangeable:

- `product` -- a refusal the product recorded: a capture or observation refusal (`text-not-in-file`,
  `capture-missing`, `uncovered-line`, ...), an admission refusal, or the row's own
  `proposer_failure` (a tick whose side call raised, #170);
- `harness` -- the benchmark stage's own sentence on the row: `skipped: capture-lost: attempt 1's
  captures are gone from ...`, `invalid: ...`, or why it refused to fold the task at all;
- `report` -- a sentence this script writes out of the columns (`1 result(s) presented text and the
  capture store answered for none of them`, the cadence sentence, `the recorded reply proposed
  nothing that was admitted`, ...).

An earlier version of this page said `reason` was "one of the product's own strings or a count",
and the script has always written prose of its own there: the column now says which voice is
speaking. A count is never a reason on its own -- a count in the sentence is part of a report's own
reading, and is labelled as such.

## One entry, from admission to delivery

The report also follows entries, not just tasks, because "delivered" is only worth reading if you
can say WHAT was delivered and where it came from. Each followed entry carries its claim, its
injection, its contracts (path, symbol and the proof's own `sha256`), the task that admitted it,
and every call that was given it, with the mention that earned that (`signal`, `path`, `strength`,
`kind`):

```
followed entries:
  '<the entry's claim>' on <path> <symbol>@<proof sha256>: admitted in <task>, delivered in
  <task> on a <tool> call
```

An entry is identified by its claim and its contracts, **never** by the id it carries in the
stock: that id is a `uuid4` minted at admission, so it differs between two replays of one trace.
That is also what makes the report reproduce: replaying the same trace twice writes byte-identical
`report.json`, which `experiments/tests/test_code_memory_chain_196.py` asserts, together with the
fact that no model is called.

## What is `N/A`, and why it is not a bug

Per task, a column is `None` when its record does not exist for that task, and the report carries
the reason in `not_established` and prints `N/A` with it -- a `0` there would read as a rung that
ran and found nothing, which is a different fact. A fold the stage refused is one such case: no
observation was built, so no window was weighed.

`fold.fragments` is a column like the others, not a permanent `N/A`. It was one until the harness
kept what the product already produced: `observation.reads` always runs the additive lane and
writes its record -- `observations`, `whole`, `assembled`, `fragments`, `refused` -- into the
`recovery` dict its caller passes, and `CodeMemoryStage` passed none, so the record was built and
thrown away. The stage now keeps it per task (summed over its attempts) on the row, under the same
`recovered` key the plugin's own row uses -- `tokeneconomizer/code_memory/fold.py::fold_code_memory`
puts it on the record `tokeneconomizer/plugin/fold.py` files as `record["code_memory"]` -- and this
report reads it from there. A row WITHOUT the key is not a lane
that found nothing: `_recovered` returns no record at all when nothing in the session was a
candidate for it -- the host's own reader answered for the result, or it presented no text -- so
the line says which of the two it is.

Two counts of "assembled" are published and are deliberately not merged, because they do not count
the same thing: the digest's `asm` counts every observation whose `observed.reads` lists more than
one range, whichever path built it (the host's own reader or the lane), while the lane's
`recovery.assembled` counts only the ones the lane itself assembled. On the traces this repository
has they agree; a session whose host reader assembled a unit on its own would move `asm` and not
the lane's count, and a reader who needs to know which record said so can tell from the column's
name.

## Reproducing this

```
# a recorded series, and the proposer replies the run logged (both out of git, by design)
python experiments/scripts/replay_code_memory_chain.py \
    --series CORPUS/results/<bench>/code-memory-only--development/<repo>_s<seed> \
    --calls CORPUS/results/logs/optimizer_calls.jsonl --out /tmp/chain-196

# the same, at the cadence the paid series runs at, or with a container's checkout aliased
python experiments/scripts/replay_code_memory_chain.py --series … --calls … --propose-every 3 …
python experiments/scripts/replay_code_memory_chain.py --series … --calls … --alias /testbed …
```

`--propose-every` defaults to 1 so that every task of a short trace reaches admission; the paid
series ticks at its own cadence, and the report prints the one it replayed at.
`experiments/tests/test_code_memory_chain_196.py` pins the machinery on a fabricated trace of two
to six tasks -- a declaration captured and delivered, a task that read nothing, a capture that is
absent, a capture refused by name, and an observation the budget dropped -- so the script cannot
rot silently while the corpus stays out of git.

## Reading the next paid series with it

For each task of #199, read the line left to right and stop at `stopped_at`:

- `read` -- the agent's calls presented nothing to prove. Check the transcript before blaming the
  mechanism: a series whose shell results are empty or unstructured has no evidence to capture.
- `capture` -- the evidence existed and did not survive. `reason` names which of the three ways
  (absent, lost, refused by name), and a refusal string is the one to search for in the product.
- `fold` or `digest` -- the capture located and the observation was built, and either the fold
  refused it or the session's budget dropped it. The `drop` column says how much the budget took.
- `admission` -- the proposer was shown evidence and nothing was admitted: `reason` is the
  admission's own refusal, or `proposer_failure` if the call raised, or the cadence if the fold
  never reached the tick (`no-proposer-tick`).
- `delivery` -- this task admitted an entry and no later call of the series named it. That is a
  fact about the tasks chosen and their statements, not about the mechanism, and the `followed
  entries` block says which entry it was.
