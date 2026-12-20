# Novelty fold flag (#274) — offline mechanism comparison

Spec #274, tickets #275/#279. It asks for a paired comparison of the two `code_memory_novelty`
flag modes over multiple cycles, measuring repetitions presented, readmissions and active
duplicates separately, with explicit gaps.

This page is the **offline mechanism-level** half of that comparison. The proposer is a
**simulated, deterministic canned runner — never a model**. Per the spec, simulated responses
are not success evidence: nothing here says anything about real-model cost, quality or token
savings. Real-model paired campaigns need their own authorization (\"Une campagne officielle ou
un nouvel appel payant au-delà du budget déjà autorisé nécessite son autorisation propre\").
What this page establishes is that the **product integration behaves as designed**: the flag
changes what the proposer sees, the novelty signals fire, the history persists, and the off
mode is the pre-novelty behavior.

Figures are quoted from `report.json` beside this page, produced by
`experiments/code_memory_novelty_product_compare.py` and pinned by
`experiments/tests/test_code_memory_novelty_product_compare.py`.

## Method

Free and deterministic: no agent runs, no model is called, no Docker daemon is needed. The
product's own `CodeMemory` stage is driven through `stage.update()` over scripted Claude
transcripts, in both flag modes, with `propose_every=1` so every fold is a proposer tick. The
simulated proposer captures each prompt and returns one canned candidate citing the first ref
and symbol it finds. Prompt characters and declaration identities shown are measured from the
captured prompts; calls made vs declined from whether a prompt was built.

## Results

| Scenario | Mode | Calls made | Total prompt chars | Repetitions (symbol: ticks shown) |
| --- | --- | --- | --- | --- |
| `identical_reread` (6 folds, same transcript) | novelty **on** | 1 | 4 588 | none |
| | novelty **off** | 6 | 30 175 | fa:6, fb:6, fc:6 |
| `new_version` (fa edited at fold 3) | novelty **on** | 4 | 18 773 | fa:4, fb:2 |
| | novelty **off** | 5 | 23 957 | fa:5, fb:5 |
| `new_file` (b.py added at fold 3) | novelty **on** | 2 | 9 290 | fa:2, fb:2 |
| | novelty **off** | 5 | 24 245 | fa:5, fb:5, fc:3 |
| `restart_persistence` (stage reloaded at fold 3) | novelty **on** | 1 | 4 588 | none |
| | novelty **off** | 4 | 19 489 | fa:4, fb:4, fc:4 |

## What is asserted, and what is not

| #275/#279 criterion | Verdict | Evidence |
| --- | --- | --- |
| **Identical reread suppressed under novelty** — unchanged declarations not re-presented | **asserted** (mechanism level) | `identical_reread`: 1 call vs 6, zero repetitions vs 6x each; `test_identical_reread_novelty_declines_and_off_represents` |
| **Cold start presents everything** | **asserted** (mechanism level) | fold 1 shows all declarations in both modes; `test_code_memory_novelty.py::test_cold_start_presents_everything` |
| **New version re-presented** | **asserted** (mechanism level) | `new_version` fold 4 shows fa after the edit; `test_new_version_presented_in_both_modes` |
| **New declaration presented immediately** | **asserted** (mechanism level) | `new_file` fold 3 shows fc; `test_new_file_presented_in_both_modes` |
| **First joint study re-presents** | **asserted** (mechanism level) | `new_file` fold 3 shows fa+fb again beside the new fc (co-read set not seen before); `test_code_memory_novelty.py` joint-study tests |
| **Off mode is the pre-novelty behavior** | **asserted** | every due tick calls, no suppression; `test_off_mode_represents_everything_every_cycle`; `Digest.view(keep=None)` byte-identical pinned by the existing suite |
| **History survives restarts** | **asserted** (mechanism level) | `restart_persistence`: post-restart rereads still declined under novelty (history persisted to disk and reloaded); `test_history_survives_restart_under_novelty` |
| **Novelty never presents more than off** | **asserted** | `test_novelty_never_presented_more_than_off` |
| **Repetitions vs readmissions vs active duplicates measured separately** | **partial** | repetitions presented are measured above; readmissions and active duplicates are pinned by unit tests (`test_code_memory_novelty.py`) but not measured in this report's scenarios |
| **Real-model cost, quality, token savings** | **not measured** | the proposer is simulated; the spec refuses simulated responses as success evidence; needs authorized paid campaign |
| **Useful-information loss under real model behavior** | **not measured** | requires real-model paired trials (#279) |

## Known characteristics (documented, not hidden)

- **Stale-proof entries are re-presented.** A declaration whose proof no longer verifies
  against the current checkout (an old session's version of an edited file) is treated as
  \"not presented\" because `PresentationHistory.presented()` validates locally and returns
  False when verification fails. This matches the product's existing digest semantics — the
  unfiltered view also shows stale entries, and admission refuses them (`stale-proof`). It is
  visible in `new_version`: fa appears at folds 5-6 from the pre-edit session's retained
  entry. The novelty filter reduces what is shown relative to off mode; it does not introduce
  this behavior.
- **Prompt-char reduction is not a token saving.** The characters measured are prompt sides
  only, from a simulated proposer. No cost claim is made.
- **The 90-day / 10 000-fingerprint bounds are experimental parameters**, not frozen product
  defaults; the spec asks to verify them before freezing.

## Reproduce

```
.venv/bin/python experiments/code_memory_novelty_product_compare.py docs/benchmark/novelty-fold-274/report.json
.venv/bin/python -m pytest experiments/tests/test_code_memory_novelty_product_compare.py -q
```
