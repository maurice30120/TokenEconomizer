# Parity with the native plugin (#156) — offline report

Ticket #156, under #154. It asks for a comparison of the historical harness and the native
plugin **on the same inputs, one conversation per task, with a scripted provider**, over:
captures, selection/admission, contract, effective delivery, cadence and costs, isolated state
and resume — with **explicit gaps**, no product change and no paid call.

This page is that report. It is written as `asserted / partial / not compared / not measured`,
because a parity claim that does not say which of those it is has already stopped being one. A
figure is quoted with the artifact it was read from; a figure with no producer is published as
**not measured**, never as a zero and never as parity.

The 11 December arbitration reopened the ticket to COMPLETE four proofs. They are §2 to §5
below, each next to the test that establishes it. Everything the first round established stays
as it was, in §1.

## Method

Free and deterministic: no agent runs, no model is called, no Docker daemon is needed. Each arm
is driven through the facade (`experiments/tests/bench_series.py`: `run_series`,
`SeriesRunner`, canned `optimizer_call` replies), and the product's own modules are then driven
over the same saved state and the same transcript. Costs are the product's `opt_tokens` figures,
never a harness-side approximation.

## 1. What the first round established, unchanged

| #156's criterion | Where it is asserted | Verdict |
| --- | --- | --- |
| **Selection / admission** — the facts learned, their proofs and provenance | `test_code_memory_parity.py::test_the_learned_state_is_the_products_own_and_its_proofs_verify` | asserted |
| **Contract** — the block handed to the agent for a given call | `test_code_memory_parity.py::test_the_code_memory_arm_delivers_the_products_own_selection` (byte-for-byte against `CodeMemory.selection`) | asserted |
| **Prompts** — what the paid call is asked, per arm | `test_the_injection_arms_prompt_is_the_products_own_prompt_for_that_state`, `test_the_code_memory_arms_prompt_is_the_products_own_code_memory_prompt` | asserted |
| **Costs** — one tick, charged once, never as free | `test_the_shared_call_is_counted_once_and_never_as_free` | asserted |
| **Unknown cost** — a failed side call | `test_a_failed_shared_call_is_reported_not_recorded_as_a_free_one` (`kind: failed`, `tokens: null`) | asserted |
| **Effective delivery vs legitimate absence vs dead channel** | `test_parity_156.py` (three tests) | asserted, harness side |
| **`code_memory=off`** — no call, no state, no field | `test_a_code_memory_off_arm_makes_no_call_delivers_nothing_and_writes_no_state` | asserted |
| **Native lifecycle** — `fold_session` + `hook.run` over the same transcript, the same proposer answer and the same tool call | `test_plugin_lifecycle_parity.py` (4 tests: same admitted contract, same delivered text, a naming-nothing call, two isolated state roots) | asserted |
| **Cadence** — 5 finished conversations per tick on the benchmark, 3 as the product default | `mechanism_arms.PROPOSE_EVERY` / `CODE_MEMORY`, and ADR-0006's revision | declared divergence, **and see §3** |
| **Captures** — what the two paths store from a tool call | harness side only (`attest_attempt`, ADR-0005) | **superseded by §2** |
| **Isolated state and resume** | `docker_native.series` (container lanes) | **superseded by §5** |

### The three "no delivery" cases

The ticket names three cases that a report can easily collapse into one empty block. They are
three distinct facts:

- **legitimate absence** — the relay was asked once and answered `""`:
  `code_memory_after_tool_calls == 1`, `code_memory_injected_chars == 0`;
- **dead channel** — the agent never fired the hook the lane armed:
  `code_memory_after_tool_calls == 0`, and the fold still runs over the task's transcript;
- **unknown cost** — the proposer's side call raised: `shared_proposer.kind == "failed"` and
  `tokens is None`, never `0.0`.

A refused launch is a fourth case and lives elsewhere: a runner that does not name the relay is
refused before the first task (`te_bench/comparative.py`, code `no-code-memory-relay`).

## 2. The captures, compared directly on the same read

Arbitrage box *a*: compare the captures of the two paths on the same events, reads and attested
versions, **including the observations actually retained and their references**.

`test_parity_156_captures.py` (5 tests). One tool result — a **partial** read of one file, the
one case a capture exists for — is handed to both seams: `plugin.controller.handle` →
`code_memory.capture.record`, at the instant the result returns, and
`te_bench.code_memory_stage.CodeMemoryStage.record_capture`, keyed by the attested attempt. The
same conversation (`src/math.js`, `startLine=1`, `numLines=3`, `totalLines=8`) is then folded on
both sides.

- the stored entry is the **same entry**: the same `path`, `offset`, `lines`, `total_lines`, the
  same `version` — asserted equal to the `sha256` the test computes from the file, so the number
  is a fact about the read and not one path agreeing with the other — the same `result`
  fingerprint, and the **same `symbols` map** (one `add` proof, fingerprinting the declaration's
  own tokens, never the file);
- the observed window and the retained observation are the same, and the **ref** is the same:
  `calculator-1/0.0`, which is what a proposer is shown and what `Digest.evidence` resolves a
  citation through;
- each path's stored root is the tree its read really happened in — asserted on both — and the
  one field that differs is which root is named at all: the harness attests one tree per attempt
  and writes `origin` on every observation, the plugin's session has one primary checkout and
  writes none. **Legitimate difference**, checked rather than waved through;
- the negative control: the store armed and never written retains **nothing** on either path.
  This is what makes the comparisons above a claim rather than a tautology, and it also fixes
  what each side says about it: on the Claude Code shape neither can name the absence (the
  `capture-missing` refusal is Vibe's own lane, `observation._recovered`), and the harness row
  says `no-eligible-read` with that limit stated, not `capture-absent`;
- a replayed hook neither path answers twice: one stored entry per `tool_use_id`.

The capture lane is compared on **the Claude Code read shape only**. Pi, Vibe and Copilot each
have their own `_<host>_read` translator and their own tests; they are **not compared** here.

## 3. One common sequence: twelve conversations, two cycles, later delivery

Arbitrage box *b*: run a common sequence of several finished conversations, one per task on the
benchmark side, with the cadence set **only in the test** (five), several effective cycles and a
later delivery; compare triggers, proposer inputs, admissions/refusals, contracts, proofs, state
and delivered text; check that nothing is learned twice and that the shared proposer's accounting
matches. Change neither the product default of 3 nor the benchmark reference of 5, and force no
first cycle.

`test_parity_156_sequence.py` (8 tests, §3 and §4 together). Twelve conversations
`calculator-1` … `calculator-12`, one file read and one test run each, the same canned proposer
answer on both paths, and one candidate citing `calculator-1/0.0` with the symbol `mul`.

| Compared | The measurement | Result |
| --- | --- | --- |
| **Triggers** | the conversations whose fold paid a call | `calculator-4` and `calculator-9` on **both** paths — the product's own rule (`now - last_propose >= cadence`, `last_propose` starting at `-1`), so two effective cycles and **no cycle on the first conversation**: the test sets the cadence and forces nothing |
| **Proposer inputs** | the Code Memory half of the one shared prompt (`SharedProposer`), byte for byte | equal on both cycles once each path's own series name and the id admission minted are replaced by a placeholder — and those two are the only things that differ |
| **Admissions / refusals** | the shared proposer's per-kind counts | `code_memory: {proposed: 1, admitted: 1}` then `{proposed: 1, admitted: 0, rejected: {'out-of-digest': 1}}`, identical on both paths — the second cycle refuses the same candidate for the same reason, because the digest keeps only its eight newest sessions |
| **Contracts and proofs** | `spec["proof"]` and `spec["provenance"]` of the admitted entry | equal, and each proven in **its own** tree (`verify_proof` on the plugin's checkout and on the arm's task tree); the provenance names the same path, session and symbol |
| **State** | the digest, by ref | the same eight refs `calculator-5/0.0` … `calculator-12/0.0`, one unit per finished conversation, and one fact after twelve conversations: **no double learning** |
| **Delivered text** | the block each conversation's read was given | identical on all twelve: `""` four times, then the **same 186-character card** eight times, opening on the product's own header |
| **The shared proposer's accounting** | the fold's own charge, both sides | 7.0 + 7.0 = 14.0, charged once per tick, to the fold that paid it: the plugin's `injection.optimizer_tokens` and the arm's task `optimizer_tokens`, with Code Memory's own row at `0.0` on both sides and `shared_proposer.kind == "shared"` twice on the arm |

The two shipped numbers are asserted where the test sets its own: `InjectionConfig().propose_every
== 5` (the benchmark reference), `CodeMemoryConfig().propose_every == 3` (the product default),
`plugin.config` `microskills_propose_every == 3`, `mechanism_arms.PROPOSE_EVERY == 5`.

## 4. The resume, at the boundary that matters

Arbitrage box *c*: verify the resume after an interruption at a relevant boundary — no
conversation replayed, no fold, proposal or accounting doubled, no state lost — comparing
observable results rather than internal formats.

`test_parity_156_sequence.py::test_a_resume_after_an_interruption_reaches_the_same_observable_result`
and `::test_a_conversation_already_folded_is_never_folded_proposed_or_charged_twice`.

- the interruption sits **between the eighth and ninth conversation**: cycle one has been paid,
  cycle two is due on the next conversation. The arm resumes as a new process over the same cell
  (`Economizer(..., fresh=False)`); the plugin resumes as the next `SessionStart` folds what ended
  unfolded (`fold.pending_sessions` + `fold.spawn_fold`, the product's own two seams);
- then the two runs are compared as **one observable record** — ticks, charges, per-kind counts,
  facts with their proofs and provenance, refs, and the delivered text of all twelve
  conversations — against an uninterrupted run of the same twelve. The records are equal,
  including the tick on conversation nine;
- a conversation whose fold already ran is not folded again: `fold_session` answers `None` for a
  session in `folded.json`, the resume finds nothing pending for it, and the ledger, the charge
  and the proposal count do not move;
- the arm's half of the same fact is structural and is asserted as such: one fold record per
  task, `N` records for `N` tasks, two charges for twelve tasks.

**Legitimate difference, stated rather than papered over**: the plugin keeps a `folded.json`
because its fold is event-triggered, and the arm's driver knows which task it is on. The
*structures* are not compared; the observable results are.

## 5. What is not compared, and what is not measured

| Item | Verdict | Why, and what would produce it |
| --- | --- | --- |
| **The transport** | not comparable | the historical block reaches the agent through each CLI's own hook and the harness relay (unix socket on a host lane, loopback TCP behind `host.docker.internal` on a container lane); the plugin delivers in-process. Equivalence is claimed for inputs, state and delivered text only. |
| **The stored id** | legitimate difference | admission mints a fresh uuid4 per admission (`code_memory.distiller._admit_code_memory`), so no two admissions share one; the comparable identity is the claim and its contract, which is what §3 compares. |
| **The state-file key** | legitimate difference | the arm names a series `workspace_id(repo, cell)`, the plugin names a checkout `repo.key`; it surfaces only in the proposer's `Repo:` line, which §3 normalizes. |
| **The attempt counter** | no plugin counterpart | `code_memory_after_tool_calls` is a harness row field; the plugin returns before touching the session when a call names nothing, so it persists no equivalent. The count is taken at the seam both sides share, the product's own mention detection. |
| **The other hosts' read shapes** | not compared | §2 compares the Claude Code payload. Pi, Vibe and Copilot have their own translators and their own tests. |
| **The container resume** | not measured | `docker_native.series` / `series-diverged` is the native lane's own guard; no test here exercises it, and nothing in this repo runs the plugin in a container on this host (see below). |
| **Container-level parity** | not measured — **not zero, not parity** | the plugin's container lane is built from the pinned `python:3.12-slim@sha256:5b5fe805…`, which is absent from this host, and new pulls are blocked: `docker image inspect` refuses it. No producer exists here, so no container-level parity figure is published. |

### What #159's executed window does and does not establish

The short Docker window #159 executed is committed as
[`docs/benchmark/qualification-159/qualification-run.json`](../qualification-159/qualification-run.json)
and re-derived byte-for-byte by `experiments/tests/test_qualification_report.py`. Read from that
file, it establishes, for the **historical lane only** (`lane: historical-no-plugin`):

- 4 cells (baseline, inject-only, `knowledge-only`, `knowledge-microskills` on `django/django`, seed
  0), `cycles: 2`, `window: 10`, `totals.task_cells: 40`, and `conversations.observed == 10` of
  `expected == 10` **in every cell** — 40 conversations, one per task, with the scripted provider;
- `preflight.present: 10`, `required: 10`, `missing: 0`, `tasks_without_local_image: 0`.

It does **not** establish a later delivery: every cell carries
`delivery: {"later_delivered": 0, "later_tasks": 5}` and the run's own refusal says so —
`later-delivery: no task of a later cycle shows a card delivered: the later-delivery path was not
exercised, and a cycle that delivered nothing is not evidence of one`. Nor a score: 40 task-runs
read for a grading verdict and 0 graded (`grading: 40 read, 0 graded`), so no cell qualifies as
executed (`totals.cells_executed: 0`).

So the later-delivery proof of §3 rests on **this ticket's offline test**, not on that window,
and no figure is transferred from one to the other. This ticket did not re-run that window: it
would cost the same forty conversations to reproduce an artifact already committed, and it cannot
add the other half of a parity claim, which needs a plugin lane this host cannot build.

## Status

- **asserted**: selection and admission, contract, effective delivery, the three "no delivery"
  cases, costs, the native lifecycle (§1); the captures on the same read with the same retained
  observations and refs (§2); two effective cycles on twelve common conversations with equal
  triggers, proposer inputs, admissions and refusals, contracts, proofs, state, delivered text and
  shared accounting (§3); the resume across an interruption, compared as observable results (§4).
- **declared divergence**: the cadence as a number — the benchmark proposes every 5 finished
  conversations, the product defaults to 3, and ADR-0006 keeps the two apart on purpose. §3
  states it and sets both to 5 in the test, changing neither shipped value.
- **not comparable, by construction**: the transport, the minted id, the state-file key, the
  attempt counter, and the two resume structures.
- **not measured, with its missing producer**: container-level parity, and the plugin's container
  lane — the pinned `python:3.12-slim` base is absent and pulls are blocked.

Nothing here changes the product, no issue was written, and no call was paid for. The full suite
that carries all of it is `python -m pytest tests experiments/tests -q -o addopts=""`.

The **second verdict** #159 publishes — distinct from that ticket's technical verdict, over this
one common sequence — is `report.json → parity` in
[`docs/benchmark/qualification-159/`](../qualification-159/report.json) (`verdict: "offline-only"`,
`parity_established: false`, reason `container-level-not-measured`), explained in §8 of
[that package's page](../qualification-159/README.md#8-le-second-verdict--la-parité-avec-le-plugin-natif-156-absorbé-ici).
It names the thirteen tests below by node id and publishes the container-level gap as
**not measured** with its missing producer: the pinned base image this host lacks.
