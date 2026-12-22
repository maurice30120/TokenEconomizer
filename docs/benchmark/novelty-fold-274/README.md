# Novelty fold flag (#274) — mechanism and real paired evidence

Spec #274, tickets #275/#279. This directory contains two distinct evidence layers:

- **Offline mechanism evidence:** `report.json` and the offline sections below use a simulated,
  deterministic canned proposer. They establish product mechanics only, never real-model quality,
  cost, or token savings.
- **Exploratory real-model evidence:** [`real-report.md`](real-report.md) and
  [`real-evidence-summary.json`](real-evidence-summary.json) are the reviewed, sanitized aggregates
  from product campaign run 002. Raw prompts, responses, exports, absolute paths, and provider
  identifiers remain local under ignored `experiments/.native-runs/`.

No simulated response is used as success evidence. The real campaign is exploratory, not an
official campaign or a production-adoption decision. A new paid campaign or calls beyond the
original authorization require separate authorization.

## Real paired campaign — run 002

### Scope and provenance

- Three synthetic scenarios (`pure_reread`, `new_comment`, `qualified_collision`), two flag modes,
  eight folds with cadence 3, and paid ticks 2/5/8: 18 real calls maximum, one draw per arm/tick.
- Every fold used a fresh worker OS process and the real plugin fold/shared-proposer/native path
  with state reload. All 48 fold results completed with distinct workers; all 18 calls were
  answered in 18 distinct model sessions, with zero invalid-response records and zero provenance
  errors. Initial prompt parity and the pre-registered off-baseline gate passed.
- Model `mistral-5-0-flash`, thinking off, Vibe 3.2.7; product-compatible response validation and
  the declared Vibe sidecall prefix. Authorization was capped at 18 calls, 2 USD, and about 60
  minutes. Reported cost 0.0 is an export value, not proof of actual zero cost elsewhere.
- Actual `protocol-precall.json` SHA-256:
  `728694e78252a9558aff48a45bd25b5e302370e7f623c486828d436773e9ada3`.
- Published file SHA-256: `real-report.md`
  `80a5e8201d8e1a480ebf99d6f6fdbdb3a1e48f28637b319acde36cc1e2175024`;
  `real-evidence-summary.json`
  `2e12dcb85da38a2a708ac5e42cdbeaee391c822f768192c1e687cc3fd3777d61`.

### Decision

**`adopt_for_further_validation`; production adoption: no.** All gates in the frozen implemented
rule passed: complete real calls, clean provenance, initial parity, established off baseline,
known exported economics, zero invalid calls, and zero frozen useful-loss candidates. The reject
threshold was not met (0 useful-loss scenarios; 2 required). This verdict does not establish
general causality, production readiness, token savings, or cost parity.

The regression disclosure and repetition-union labeling in the published report are post-run
descriptive clarifications. They did not change the frozen loss classifier, decision inputs, or
verdict. The original terminal outputs remain preserved locally for comparison.

### Paired results

| Scenario | Prompt repetition identities off → on | Admission events off → on | Readmission identity events off → on | Δ total tokens | Frozen loss candidates | Redundant omissions | Response regressions |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `pure_reread` | 2 → 0 | 1 → 1 | 0 → 0 | -4 192 | 0 | 2 | 0 |
| `new_comment` | 2 → 2 | 2 → 1 | 2 → 0 | +150 | 0 | 1 | 4 |
| `qualified_collision` | 4 → 4 | 2 → 3 | 0 → 1 | -2 994 | 0 | 0 | 0 |
| **Total (scenario sum)** | **8 → 6** | **5 → 5** | **2 → 1** | **-7 036** | **0** | **3** | **4** |

The total repetition row sums per-scenario identity counts; it is **not cross-scenario
deduplicated**. The cross-scenario union of repetition identity keys is **6 → 6**. Admissions and
readmissions are events, not distinct facts; readmissions use earlier paid ticks only.

Exact active duplicate groups and shared-proof identity groups were both **0 → 0** in every
scenario and at every paid tick. Shared proofs can represent distinct mechanisms and are not
automatically duplicates. These zero measurements do not prove a general stock-deduplication
effect.

### Economics and variability

| Measure | Off | On | On − off |
| --- | ---: | ---: | ---: |
| Input tokens | 96 412 | 91 371 | -5 041 |
| Output tokens | 10 299 | 8 304 | -1 995 |
| Total tokens | 106 711 | 99 675 | -7 036 |
| Reported cost USD (export value only) | 0.0 | 0.0 | 0.0 |

Per-call min/max/mean/pstdev and any missing-usage markers are in `real-evidence-summary.json`.
One draw per arm/tick does not estimate stochastic variance or general cost equivalence. The
`new_comment` arm increased by 150 tokens, and independent arms diverged after their first real
response; later differences are cumulative rather than single-variable causal estimates.

### Adverse evidence and limits

- **`new_comment` fold 5 has four stock-retained response regressions.** Off response versus on
  response changed true → false for `correct_relation`, `exact_value`, `source_completeness`, and
  `admission_complete`; on-stock remained true for all four. Off readmitted the earlier relation,
  while on returned no candidate. Both arms had `context_correct=false` and `correct_answer=false`
  at that tick, so the new comment context was **not** preserved successfully in either arm.
  These regressions remain adverse evidence for further validation. Under the frozen rule they
  are not useful-stock loss candidates and do not count toward the two-scenario reject threshold;
  reclassifying them now would be a post-hoc rule change.
- Novelty did not eliminate every repetition or readmission: `new_comment` repetitions stayed
  2 → 2 and `qualified_collision` stayed 4 → 4, with readmissions 0 → 1 in the latter.
- Shared-to-native fallback changes prompt composition as well as Code Memory visibility. Raw
  prompt repetitions can include legitimate new contexts and bounded retries; `retry_events`
  remains separate.
- Previously presented declarations can become eligible once per calendar day for late distinct
  mechanisms. Same-day rereads remain suppressed and abandoned retries retain precedence in the
  product tests. A paired arm crossing a UTC day boundary can measure that bounded review rather
  than same-day suppression; the real campaign does not isolate this effect.
- Synthetic fixtures cover these cases only. Absolute production tokens are not estimated from
  the declared sidecall prefix, and exported session metadata does not reveal internal model
  memory.
- **Strict run 001 is preserved unchanged.** Its original strict-validator conclusion is limited
  and is not product-faithful evidence. Later analysis clarifications are not retroactive
  pre-registered evidence, and neither run 001 nor its original analysis was rewritten.

### Reproduce and sharing boundary

Reanalyzing an existing authorized local run makes no model calls:

```
.venv/bin/python experiments/code_memory_novelty_product_real_analysis.py --out experiments/.native-runs/novelty-product-real-002
```

The raw run directory is intentionally not published. Recreating it requires the campaign driver
`experiments/code_memory_novelty_product_real.py`, the same fixtures/protocol, and new paid-call
authorization. The published summary retains sanitized protocol, hash, usage, quality, admission,
and provenance aggregates; `analysis.json`, raw exports, and raw identifiers stay local.

## Offline mechanism comparison (simulated)

The proposer here is a **simulated, deterministic canned runner — never a model**. This layer
establishes that the product integration behaves as designed: the flag changes what the proposer
sees, novelty signals fire, history persists, and off mode restores the pre-novelty behavior. It
says nothing about real-model cost, quality, or token savings.

Figures are quoted from `report.json`, produced by
`experiments/code_memory_novelty_product_compare.py` and pinned by
`experiments/tests/test_code_memory_novelty_product_compare.py`.

### Method

Free and deterministic: no agent runs, no model is called, no Docker daemon is needed. The
product's own `CodeMemory` stage is driven through `stage.update()` over scripted Claude
transcripts, in both flag modes, with `propose_every=1` so every fold is a proposer tick. The
simulated proposer captures each prompt and returns one canned candidate citing the first ref and
symbol it finds. Prompt characters and declaration identities shown are measured from the
captured prompts; calls made vs declined from whether a prompt was built.

### Results

| Scenario | Mode | Calls made | Total prompt chars | Repetitions (symbol: ticks shown) |
| --- | --- | ---: | ---: | --- |
| `identical_reread` (6 folds, same transcript) | novelty **on** | 1 | 4 588 | none |
| | novelty **off** | 6 | 30 175 | fa:6, fb:6, fc:6 |
| `new_version` (fa edited at fold 3) | novelty **on** | 4 | 18 773 | fa:4, fb:2 |
| | novelty **off** | 5 | 23 957 | fa:5, fb:5 |
| `new_file` (b.py added at fold 3) | novelty **on** | 2 | 9 290 | fa:2, fb:2 |
| | novelty **off** | 5 | 24 245 | fa:5, fb:5, fc:3 |
| `restart_persistence` (stage reloaded at fold 3) | novelty **on** | 1 | 4 588 | none |
| | novelty **off** | 4 | 19 489 | fa:4, fb:4, fc:4 |

### What is asserted, and what is not

| #275/#279 criterion | Verdict | Evidence |
| --- | --- | --- |
| **Identical reread suppressed under novelty** | **asserted at mechanism level** | Offline `identical_reread`: 1 call vs 6, zero repetitions vs 6x each; `test_identical_reread_novelty_declines_and_off_represents` |
| **Cold start presents everything** | **asserted at mechanism level** | Fold 1 shows all declarations in both modes; `test_code_memory_novelty.py::test_cold_start_presents_everything` |
| **New version re-presented** | **asserted at mechanism level** | Offline `new_version` fold 4 shows fa after the edit; `test_new_version_presented_in_both_modes` |
| **New declaration presented immediately** | **asserted at mechanism level** | Offline `new_file` fold 3 shows fc; `test_new_file_presented_in_both_modes` |
| **First joint study re-presents** | **asserted at mechanism level** | Offline `new_file` fold 3 shows fa+fb again beside new fc; joint-study tests in `test_code_memory_novelty.py` |
| **Off mode is the pre-novelty behavior** | **asserted** | Every due tick calls, no suppression; `test_off_mode_represents_everything_every_cycle`; `Digest.view(keep=None)` byte-identical pinned by the existing suite |
| **History survives restarts** | **asserted at mechanism level** | Offline `restart_persistence`; real run 002 also reloaded product state every fold with fresh workers |
| **Novelty never presents more than off** | **asserted at mechanism level** | `test_novelty_never_presented_more_than_off` |
| **Repetitions vs readmissions vs active duplicates measured separately** | **measured in run 002 aggregates** | `real-report.md` and `real-evidence-summary.json`; offline scenarios alone did not measure all three |
| **Real-model cost, quality, token variability** | **measured exploratorily; one draw only** | Run 002 provider exports and sanitized aggregates; no general savings or cost-parity claim |
| **Useful-information loss under real model behavior** | **no frozen useful-stock loss; adverse response regressions remain** | Four stock-retained `new_comment` fold-5 regressions and both-arm comment-context failure documented above; further validation required |
| **Explicit verdict** | **`adopt_for_further_validation`; production adoption no** | Frozen gates and reject threshold in `real-report.md`; not a production generalization |

### Known offline characteristics (documented, not hidden)

- **Stale-proof entries are re-presented.** A declaration whose proof no longer verifies against
  the current checkout is treated as "not presented" because `PresentationHistory.presented()`
  validates locally and returns False when verification fails. This matches the existing digest
  semantics: the unfiltered view also shows stale entries, and admission refuses them. It is
  visible in `new_version`: fa appears at folds 5-6 from the pre-edit session's retained entry.
- **Prompt-char reduction is not a token saving.** The offline characters are prompt-side measurements
  from a simulated proposer. No cost claim is made.
- **The 90-day / 10 000-fingerprint bounds are experimental parameters**, not frozen product
  defaults; the spec asks to verify them before freezing.

### Offline reproduction

```
.venv/bin/python experiments/code_memory_novelty_product_compare.py docs/benchmark/novelty-fold-274/report.json
.venv/bin/python -m pytest experiments/tests/test_code_memory_novelty_product_compare.py -q
```

## Verification and skipped tests

Run the complete suite with skip reasons visible:

```
.venv/bin/python -m pytest -o addopts='' -q -rs
```

The skipped tests are explicit rather than silently removed: Windows batch/PowerShell/path
semantics; optional real Codex, Hermes, opencode, Vibe, and Web-Bench pilots; and unavailable
local tools or preserved artifacts (`aider`, `/proc`, authorized corpora, and archived controls).
They are not counted as passes or as real-model evidence. The novelty product, workflow,
campaign-driver, analysis, sanitization, and hash-attestation tests run in the main suite; no
skipped test is used to claim campaign success.
