# Product novelty flag — real paired campaign

**Decision: `adopt_for_further_validation`; production adoption: no.**

This is a new exploratory campaign of the product `code_memory_novelty` flag, not the historical experimental adapter. Raw artifacts remain local; this report contains aggregates only. `analysis.json` is local-only raw evidence; only `evidence-summary.json` and this report are sanitized for sharing.

Regression disclosure and repetition-union labeling are post-run descriptive clarifications; the frozen loss classifier and decision rule are unchanged.

## Integrity

- Call statuses: `{"answered": 18}`.
- Distinct model sessions: 18; fresh worker instances: 48/48.
- Provenance errors: `[]`.
- Effective model settings: `[{"active_model": "mistral-5-0-flash", "input_price": 0.0, "output_price": 0.0, "seed": null, "temperature": 1.0, "thinking": "off", "vibe_version": "3.2.7"}]`; mismatches: `[]`.
- Validation fidelity (product, prefix vibe): product-mode invalid evidence is preserved and forces defer while the fixed product schedules its bounded retry; empty replies and non-zero exits are conservative technical failures (0 invalid-response records).
- Frozen gates: complete real calls=True; clean provenance=True; initial parity=True; off baseline=True; economics known=True; useful-loss scenarios=0/2 for reject; reject threshold met=False.

## Paired results

| Scenario | Prompt repetition identities off → on | Admission events off → on | Readmission identity events off → on | Δ total tokens | Δ cost USD | Loss candidates | Redundant omissions | Response regressions |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `pure_reread` | 2 → 0 | 1 → 1 | 0 → 0 | -4192 | 0.0 | 0 | 2 | 0 |
| `new_comment` | 2 → 2 | 2 → 1 | 2 → 0 | 150 | 0.0 | 0 | 1 | 4 |
| `qualified_collision` | 4 → 4 | 2 → 3 | 0 → 1 | -2994 | 0.0 | 0 | 0 | 0 |
| **Total (scenario sum)** | 8 → 6 | 5 → 5 | 2 → 1 | -7036 | 0.0 | 0 | 3 | 4 |

Cross-scenario union of repetition identity keys: **6 → 6**. The total row sums per-scenario identity counts and is not cross-scenario deduplicated; admissions and readmissions are events, not distinct facts.

### Active stock duplicates

Paid-tick group occurrences are summed within each arm; they are not distinct cross-tick identities.

| Scenario | Exact duplicate groups off → on | Shared-proof identity groups off → on |
|---|---:|---:|
| `pure_reread` | 0 → 0 | 0 → 0 |
| `new_comment` | 0 → 0 | 0 → 0 |
| `qualified_collision` | 0 → 0 | 0 → 0 |
| **Total (scenario/tick sum)** | 0 → 0 | 0 → 0 |

### Stock-retained response regressions

Each row is a usable paired off=true → on=false response transition with on-stock=true. These stock-retained regressions are descriptive adverse evidence, not frozen-rule useful-loss candidates; they do not count toward the two-scenario reject threshold and do not establish single-variable attribution.

| Scenario | Fold | Expectation | Component | Off response | On response | Off stock | On stock |
|---|---:|---|---|---:|---:|---:|---:|
| `new_comment` | 5 | `primary` | `correct_relation` | true | false | true | true |
| `new_comment` | 5 | `primary` | `exact_value` | true | false | true | true |
| `new_comment` | 5 | `primary` | `source_completeness` | true | false | true | true |
| `new_comment` | 5 | `primary` | `admission_complete` | true | false | true | true |

Shared proofs may be distinct mechanisms and are not automatically duplicates. Raw repetitions include new contexts and bounded retries; `retry_events` distinguishes them.

## Economics and variability

Provider usage includes invalid attempts when an export exists. Unknown values stay null. Per-call min/max/mean/pstdev are in the summary; one draw per arm/tick does not estimate stochastic variance or general cost equivalence. A reported cost of 0.0 is only the export value.

## Quality and limits

Response quality and actual per-tick stock quality are separate. Frozen loss candidates are paired-arm differences, not proof of a single-variable causal effect. Descriptive regressions above do not alter that frozen gate. Missing or invalid calls force defer; no simulated response is used as success evidence.

- one draw per arm and tick: stochastic variation is not separated from the flag effect
- independent arms diverge after their first real response; later differences are cumulative
- a paired arm crossing a UTC day boundary can measure the bounded daily review, not same-day suppression
- shared-to-native fallback changes prompt composition as well as Code Memory visibility
- synthetic fixtures measure these cases only, not production generalization
- reported zero cost is an export value, not proof of zero cost on another account or provider
- post-strict-run analysis clarifications are not retroactive pre-registered evidence; run 001 artifacts stay preserved
- a crash before the ledger append has no durable do-not-replay evidence; global caps still apply and missing provenance forces defer
- analysis.json is local-only raw evidence; only evidence-summary.json and report.md are sanitized for sharing
- product-mode invalid evidence is preserved and forces defer while the fixed product schedules its bounded retry; empty replies and non-zero exits are conservative technical failures
- the campaign sends the declared production Vibe sidecall prefix plus the exact runner prompt; absolute production tokens are not estimated
- raw prompt repetitions include legitimate new contexts and bounded retries; retry_events stay separate

**Reasons:** `none`.
