# The cut: what the warm-stock measurement can mean (ticket #112)

Where an evaluation range has to be learnt from a learning range, the cut decides which question
the measurement answers. The warm-stock protocol (#106) learns natively on ExpressJS tasks 1-16,
freezes the stock, then measures on 17-20. That is a **reuse** measurement only where 17-20 asks
for interface 1-16 already required. Where it asks for something new, the task is implementation,
and a card cannot name a class its learning phase never saw — the stock is out of reach by
construction.

This note settles three things before any further paid call: the overlap table per task, the
alternatives, and an anti-leak guard that holds for each of them. Nothing here is read off an
A/B result, so it cannot be fitted to the one it interprets.

Reproduce all of it with `experiments/scripts/webbench_cut_overlap.py` — `--costs` for the
alternatives, `--leak-guard --snapshot <tree>` for the guard, `--legacy strict|lenient` to
re-derive the two superseded drafts.

**Prices are not in this file.** The cost model behind the alternatives is read off a paid run and
its ledger, and this repository keeps run-derived figures out of git (`CLAUDE.md`, "No run outputs
in the repository"). The dollar figure for each row below is published, with the per-task prices it
rests on, on ticket #106.

## Method

Per task, out of `test/task-<n>.spec.js`, three token kinds — all of them read from the dataset,
never from a run:

- **route** — a path a spec navigates to (`page.goto`) or asserts (`toHaveURL`), folded to a
  template: `${id}` and the test-util's `user_task_<n>_<k>` usernames become `:p`, numeric segments
  too. Routes compare segment by segment; a differing segment matches when either side is a
  parameter.
- **selector** — every class/id inside a `locator(...)` literal, with Playwright pseudo-classes
  stripped first (`:has-text(...)`, `:has(...)`, `:nth-child(...)`), `${x}` folded to `*`, the
  `'#admin_product_' + id` concatenation folded to `_*`. Generic element locators (`body`, `h1`,
  `input`, …) are dropped: they ask nothing of the product.
- **helper** — what the spec imports from the benchmark's shared `@web-bench/shop-test-util`,
  counted but reported separately: every task imports the same harness library, so its overlap
  says nothing about the cut.

A token is **seen** when the same kind of token appears in a task of the learning range.

Two published figures had to be reconciled: #112 carried 52 % (task-17 at 79 %), an earlier draft
49 % (task-17 at 71 %). They are the **same token set under one route-matching rule** — strict
route identity gives 32/65, the segment rule 34/65 — and `--legacy strict|lenient` re-derives both
so the disagreement can be settled rather than inherited. Both drafts also counted 19
infrastructure tokens (16 shared helpers + 3 `body`) as if they were product interface.

## Result — the current cut (learn 1-16, evaluate 17-20)

| Task | Routes | Selectors | Domain tokens | Already required by task-1-16 | Helpers | New domain tokens | New, named by no statement |
| --- | ---: | ---: | ---: | ---: | ---: | --- | ---: |
| task-17 | 4 | 5 | 9 | **8 / 9 = 89 %** | 4 | class:.pay-my-order | 0 |
| task-18 | 4 | 6 | 10 | **4 / 10 = 40 %** | 6 | class:.home-go-order-portal-link, class:.pass-refund-review-button, class:.pay-my-order, class:.refund-button, id:#admin_order_*, route:/admin/orders | 0 |
| task-19 | 3 | 15 | 18 | **3 / 18 = 17 %** | 5 | class:.comment-form, class:.comment-item, class:.comment-rating, class:.comment-submit-button, class:.comment-text, class:.comment-textarea, class:.comment-username, class:.pay-my-order, class:.product-average-rating, class:.rate-1-star … class:.rate-5-star, class:.rate-input | 2 |
| task-20 | 4 | 3 | 7 | **5 / 7 = 71 %** | 7 | class:.referral-code, class:.referral-code-input | 0 |

Distinct domain tokens over the whole target range: **10 / 32 = 31 %** already required by
task-1-16. Shared harness helpers, counted apart: 7 / 10 seen.

The pooled 31 % is the least informative number in the table. Reimbursement, comments/ratings and
referral do not exist before task 17, so task-19 asks for eighteen tokens of which three were ever
seen — while task-17 asks for nine of which eight were. **A pooled figure averages a reuse task
with an implementation task and describes neither.** The last column is what keeps the two apart:
"new, named by no statement" counts the tokens the task's own statement does not spell out. It is
0, 0, 2, 0 — so the low-overlap tasks are implementation of *announced* interfaces, not discovery
of unannounced ones.

## The second cut the ticket suggested (learn 1-12, evaluate 13-16)

| Task | Domain tokens | Already required by task-1-12 | New, named by no statement |
| --- | ---: | ---: | ---: |
| task-13 | 10 | **2 / 10 = 20 %** | 3 |
| task-14 | 12 | **3 / 12 = 25 %** | 5 |
| task-15 | 7 | **2 / 7 = 29 %** | 0 |
| task-16 | 10 | **3 / 10 = 30 %** | 0 |

Distinct domain tokens over the range: **4 / 31 = 13 %**. Helpers, apart: 5 / 7.

**This cut measures less reuse than the status quo, and more discovery**: 8 of its new tokens are
named by no statement, against 2 for the current cut — four times as many. Tasks 13-16 introduce
the admin portals, the wishlist, the cart and the order flow — features 1-12 never touched. A
second cut point is therefore not the lever it was assumed to be.

## Alternatives

`trajectory runs` prices the start trees a mid-stream range needs: with one tree per seed, only the
range's FIRST task begins from an identical state on both arms, so the trees before the next three
tasks are produced outside the pairs — one arm, one task. A row that quoted a full pair count
without them would price pairs that cannot be attested.

| Alternative | Pairs | Runs | Snapshots |
| --- | ---: | ---: | ---: |
| current cut, seed 0 as run (3 of 4 pairs descriptive) | 4 | 24 | 1 |
| current cut, seeds 1-2 only, every pair attested | 8 | 54 | 8 |
| current cut, seeds 0-2, every pair attested | 12 | 81 | 12 |
| current cut, seeds 0-2, two repetitions, every pair attested | 24 | 105 | 12 |
| second cut 1-12 → 13-16, seed 0, every pair attested | 4 | 23 | 4 |
| second cut 1-12 → 13-16, seeds 0-2, every pair attested | 12 | 69 | 12 |

All six fit under #107's 50 USD global cap; their dollar figures are on #106.

## Anti-leak guard, per cut

`--leak-guard` names four surfaces and **reports exactly what it read**. A surface nobody read says
so; it is never rendered clean.

- **ranges** — the learning and target ranges must be disjoint. This is set arithmetic on the
  ranges the caller asked for, not a reading of a staged stream: a target id cannot survive into a
  task list built from the learning range.
- **statements** — no target task's description may appear verbatim in a learning task's row. A
  mis-staged stream fails here. **A target statement repeated only in part does not** — there is no
  token-level statement diff, and this guard does not pretend to one.
- **patch fields** — every row's key set must be exactly `{date, description, id, level}`. Web-Bench
  ships no patch field, so that is the whole patch surface — checked, not asserted in prose.
- **learning tree** — when a snapshot is given: no file may carry a target spec's text or a target
  statement, and the directory must not be a project root (`tasks.jsonl`, `test/`, `src/`), which
  would carry every task's grader spec and the solved `src`.

The shared checkout is reported, never proven: it holds every task's spec, statement and the solved
`src`, nothing in this repo filters those, and an agent that reads outside its workspace by
absolute path reaches them.

| Cut | Learning | Target | Ranges | Statements | Patch fields | Learning tree | Residual in the checkout |
| --- | --- | --- | --- | --- | --- | --- | --- |
| current cut | task-1-16 | task-17-20 | clean | clean | clean | clean | 4 spec(s), 4 statement(s), solved `src` |
| second cut | task-1-12 | task-13-16 | clean | clean | clean | not checked | 4 spec(s), 4 statement(s), solved `src` |

**The second cut's tree is "not checked" and that is the point.** The only snapshot that exists is
the attested state at task 16. It is the current cut's learning tree; for the second cut it would
be the *wrong* tree — it already contains 13-16's code — and the tree that cut would need is the
state at task 12, which no run has produced. One snapshot belongs to one cut, so `--snapshot` is
read for that cut alone.

## Recommendation (pending the maintainer's arbitration)

1. **Keep the current cut.** The second cut is measurably worse for the question #107 asks: 13 %
   overlap against 31 %, and four times the unannounced new tokens.
2. **Report reuse per task, never the pooled figure alone.** 89 % and 17 % sit in the same table; a
   claim about "the range" is a claim about their average, which is a real quantity answering no
   useful question. A reuse verdict is bounded to the tasks that actually reuse (17 and 20).
3. **Spend any marginal budget on seeds and repetitions, not on a new cut.** At 4 pairs per seed
   the between-task spread dominates; the repetition row adds twelve pairs and answers the variance
   risk #107 raises, which a different cut does not.
4. **State the residual.** The overlap says what the target range *demands*, never whether a proof
   still verifies on the tree after task 16 — that is read from `knowledge.invalid` / `skipped` /
   `facts` in a run — and never whether reuse saves anything, which is the paired run's business.

What would change this recommendation: a cut whose pooled domain overlap clearly exceeds 31 % *and*
whose new tokens are mostly announced by their statements. Neither property is on offer in 13-16.

## Arbitration status

Recommended on 2026-12-08 from the tables above; **maintainer confirmation pending**. Ticket #114
stays blocked until it is recorded, because it consolidates on "la coupure arbitrée" and this note
is a proposal, not the arbitration itself.

> **Replaced on 11 December 2026 (#155) — the status sentence only.** The measurements and the
> recommendation above are dated evidence of 2026-12-08 and are kept as written; they are not a
> criterion of an active spec. What this page no longer states is #114's state: "stays blocked"
> described the 8 December arrangement, and the blocked/unblocked status of #114 belongs to
> #114 (digest ownership: [#122](https://github.com/maurice30120/TokenEconomizer/issues/122)),
> not to a proposal page. Read the passage as: *the arbitration this recommendation needs was
> not recorded here*. Whether the cut was arbitrated, and with what effect, is to be read from
> #114 and #122 — not inferred from this note, and not from the absence of a follow-up here.
