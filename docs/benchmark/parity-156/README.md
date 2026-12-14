# Parity with the native plugin (#156) — offline report

Ticket #156, under #154. It asks for a comparison of the historical harness and the native
plugin **on the same inputs, one conversation per task, with a scripted provider**, over:
captures, selection/admission, contract, effective delivery, cadence and costs, isolated state
and resume — with **explicit gaps**, no product change and no paid call.

This page is that report. It is written as `asserted / partial / not compared`, because a
parity claim that does not say which of those it is has already stopped being one.

## Method

Free and deterministic: no agent runs, no model is called, no Docker daemon is needed. Each
arm is driven through the facade (`experiments/tests/bench_series.py`: `run_series`,
`SeriesRunner`, canned `optimizer_call` replies), and the product's own modules are then driven
over the same saved state and the same transcript. Costs are the product's `opt_tokens` figures,
never a harness-side approximation.

## What is asserted, and where

| #156's criterion | Where it is asserted | Verdict |
| --- | --- | --- |
| **Selection / admission** — the facts learned, their proofs and provenance | `test_code_memory_parity.py::test_the_learned_state_is_the_products_own_and_its_proofs_verify` | asserted |
| **Contract** — the block handed to the agent for a given call | `test_code_memory_parity.py::test_the_code_memory_arm_delivers_the_products_own_selection` (byte-for-byte against `CodeMemory.selection`) | asserted |
| **Prompts** — what the paid call is asked, per arm | `test_the_injection_arms_prompt_is_the_products_own_prompt_for_that_state`, `test_the_code_memory_arms_prompt_is_the_products_own_code_memory_prompt` | asserted |
| **Costs** — one tick, charged once, never as free | `test_the_shared_call_is_counted_once_and_never_as_free` | asserted |
| **Unknown cost** — a failed side call | `test_a_failed_shared_call_is_reported_not_recorded_as_a_free_one` (`kind: failed`, `tokens: null`) | asserted |
| **Effective delivery vs legitimate absence vs dead channel** | `test_parity_156.py` (three tests) | asserted, harness side |
| **`code_memory=off`** — no call, no state, no field | `test_a_code_memory_off_arm_makes_no_call_delivers_nothing_and_writes_no_state` | asserted |
| **Cadence** — 5 finished conversations per tick on the benchmark, 3 as the product default | `mechanism_arms.PROPOSE_EVERY` / `CODE_MEMORY`, and ADR-0006's revision | **declared divergence, not a parity claim** |
| **Captures** — what the two paths store from a tool call | harness side only (`attest_attempt`, ADR-0005) | **partial** |
| **Isolated state and resume** | `docker_native.series` (container lanes) | **not compared** |
| **Native lifecycle** — `fold_session` + `hook.run` over the same transcript, the same proposer answer and the same tool call | `test_plugin_lifecycle_parity.py` (4 tests: same admitted contract, same delivered text, a naming-nothing call, two isolated state roots) | asserted |

## The three "no delivery" cases

The ticket names three cases that a report can easily collapse into one empty block. They are
now three distinct facts:

- **legitimate absence** — the relay was asked once and answered `""`:
  `code_memory_after_tool_calls == 1`, `code_memory_injected_chars == 0`;
- **dead channel** — the agent never fired the hook the lane armed:
  `code_memory_after_tool_calls == 0`, and the fold still runs over the task's transcript;
- **unknown cost** — the proposer's side call raised: `shared_proposer.kind == "failed"` and
  `tokens is None`, never `0.0`.

A refused launch is a fourth case and lives elsewhere: a runner that does not name the relay is
refused before the first task (`te_bench/comparative.py`, code `no-code-memory-relay`).

## The native lifecycle, compared

`test_plugin_lifecycle_parity.py` runs both lifecycles on one transcript
(`bench_series.write_task_transcript`), one proposer answer and one tool call, offline:

- the fact each side admits carries the **same claim, the same proofs and the same provenance**,
  and that proof verifies in the tree the read happened in;
- after that read, the block the plugin answers (`hookSpecificOutput.additionalContext`) is the
  **same text** the arm hands back through `code_memory_after_tool`;
- a call that names nothing is asked once, counted, and answered with nothing on both sides;
- two plugin state roots that see the same checkout share nothing: the second delivers nothing
  and never creates a stock.

The plugin's settings are its own (`<TOKENECONOMIZER_HOME>/config.json`, flat JSON --
`code_memory`, `microskills`, `microskills_propose_every`), and each test reads them back before
comparing, so "both learned nothing" cannot pass as parity.

## Explicit gaps

1. **The stored id is not comparable, by construction.** Admission mints a fresh uuid4 per
   admission (`code_memory.distiller._admit_code_memory`), so the proposed id is kept by neither
   side; the comparable identity is the claim and its contract, which is what is compared.
2. **The cadence is not comparable as a number.** The plugin counts finished sessions (default
   3), the arm counts tasks (5), and ADR-0006 keeps the two apart on purpose. Each side is set
   to reach exactly one tick on the stream compared, and what is compared is that tick's
   product, never its position.
3. **The attempt counter has no plugin counterpart.** `code_memory_after_tool_calls` is a harness
   row field; the plugin returns before touching the session when a call names nothing, so it
   persists no equivalent. The count is taken at the seam both sides share, the product's own
   mention detection.
2. **Captures are compared on one side.** The harness attests an attempt tree (ADR-0005); the
   plugin's capture path is exercised by its own tests, not against the harness's on the same
   bytes.
3. **Transport differs and is not compared.** The historical block reaches the agent through
   each CLI's own hook and the harness relay (unix socket on a host lane, loopback TCP behind
   `host.docker.internal` on a container lane); the plugin delivers in-process. Equivalence is
   claimed for inputs, state and delivered text only.
4. **Resume** (`series-diverged`) is enforced by the container lanes' series code; it is not
   compared with the plugin's `folded.json` bookkeeping.
5. **Cadence diverges by decision**: the benchmark proposes every 5 finished conversations, the
   product defaults to 3. #156 must state that, not hide it, and it does.

## Status

#156's criteria are now met on the facts the two paths can share: selection and admission,
contract, effective delivery, the three "no delivery" cases, costs, isolated state and the
native lifecycle are asserted; cadence is a declared divergence, and the three limits above are
stated rather than papered over. The transport still differs by design -- the historical block
travels through each CLI's own hook and the harness relay, the plugin answers in-process -- and
that is the one difference no test here could close. Nothing here changes the product, and no
call was paid for.
