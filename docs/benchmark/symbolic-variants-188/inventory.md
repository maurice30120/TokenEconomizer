# The removal inventory: what a symbols-only Code Memory pipeline makes dead, and in what order it may go (#188)

This is the annex to [`README.md`](README.md). It names, by symbol and file, every branch, reader,
fallback, test and documentation passage that stops meaning anything once B or C is the only path,
what still depends on each today, and the order a removal must follow to stay green. **Nothing here
is applied**: `ticket/188-qualification` deletes no product code, A is still the default, and the
switch is a separate decision.

Recompute the one figure this document rests on with:

```bash
python3 experiments/scripts/replay_symbolic_variants.py --inventory
```

It walks `tokeneconomizer/` with `ast`, and counts the **statement lines that name the
representation** (`variant`, `symbolic`, `SYMBOLIC`, `DEFAULT_VARIANT`) or build A's whole-file
evidence (`kind="file"`, the `fallback` keyword or literal, under `code_memory/` only). It is a
census, not a judgement: prose that says "variant", a local list called `variants` and the pricing
`fallback` curve are not counted, and the one remaining false friend — `plugin/sidecall.py`'s
`runner_for(..., fallback=...)` parameter — is named here so it is not mistaken for the choice.

## The census

| file | statement lines naming the representation | of which in |
| --- | ---: | --- |
| `code_memory/digest.py` | 18 | `symbolic` 1, `session_unit` 2, `_entry` 2, `_catalogue` 2, `Digest.__init__` 2, `view` 1, `evidence` 4, `restore` 2, class-level 2 |
| `code_memory/distiller.py` | 9 | `proposal_instructions` 2, `CodeMemoryDistiller` 7 (class attribute, `absorb`, `_restore_extra`, `_proposal_prompt`, `_unproved_reason`) |
| `code_memory/variants.py` | 5 | `_folded` 1, `_measured` 4 |
| `code_memory/cli.py` | 2 | `show`, which prints a proof's `fallback` record — `variants` is **not** counted, because its marker is the string key `report["variants"]["B"]` and the census matches names, not dictionary keys |
| `plugin/sidecall.py` | 1 | **not this mechanism** (a side-call fallback parameter) |
| **total** | **35** in 20 functions, of 24 311 lines read | 34 lines in 19 functions under `code_memory/` |

Everything else in the product — `microskills/`, `plugin/fold.py`, `plugin/controller.py`, the
delivery selection `stage.CodeMemory.selection`, the capture/`provenance` machinery and the
shell-write path — mentions the representation **nowhere**. That is the measured basis for the
guard-rail section of the report: those rails cannot branch on a choice whose name they never
contain.

## A. What dies, item by item

"Order" refers to the numbered commits of section E. Each row is one symbol, one file, no range that
spans two mechanisms.

| # | Item | Where | Why it is dead under B/C | What depends on it today | Order |
| --- | --- | --- | --- | --- | --- |
| A1 | `representations`, `summary`, `_folded`, `_measured`, `_code`, `_comments`, `_refs`, `_lost`, `_nothing_lost` — the whole A/B/C comparison | `code_memory/variants.py` (204 lines) | It exists to compare A with B and C. With one path there is nothing to compare: `_measured` takes a `variant`, `_folded` folds "the same transcript in one representation". | `code_memory/cli.variants`; `plugin/cli.py` (`te code-memory variants`); `plugin/pi/tokeneconomizer.ts` (announces the action); `tests/test_code_memory_cli.py::{…_variants_measures…, …_variants_needs_a_session…}`; `tests/test_code_memory_representation.py` (2 tests); `docs/ARCHITECTURE.md` §"What the three representations cost, measured"; this ticket's report page and its replay script. | 1 |
| A2 | `variants(transcript, workspace, host, sid, repo)` | `code_memory/cli.py:125-157` (33 lines) | The command that renders A, B and C. | `plugin/cli.py:383-388`, `:14`, `:1116-1122`; the Pi plugin's action list; two CLI tests. | 1 |
| A3 | the three `code-memory variants` mentions and the `choices=("show","forget","unforget","variants")` wiring | `plugin/cli.py` (14 lines) | With A2 gone there is no command to dispatch. | The Pi plugin action list, `tests/test_code_memory_cli.py`. | 1 |
| A4 | `"variants"` in the Pi plugin's Code Memory action list | `plugin/pi/tokeneconomizer.ts:160` (1 line) | The same command, announced to Pi's UI. | Nothing else. | 1 |
| A5 | `symbolic(variant)` | `code_memory/digest.py:66-69` (4 lines) | A predicate over a choice that no longer exists. Its three call sites become unconditional. | `digest._entry:439`, `digest.evidence:654`, `:662`, `distiller.proposal_instructions:175`, `variants._measured:116`. | 2 |
| A6 | `VARIANTS`, `DEFAULT_VARIANT`, `SYMBOLIC` | `code_memory/digest.py:61-64` (3 code lines + comment) | A table, a default and a set, all describing the choice. | `Digest.__init__`, `Digest.restore`, `session_unit`, `_entry`, `_catalogue`, `distiller` (import, class attribute, `_proposal_prompt`), `variants.py`. | 2 |
| A7 | the `variant` parameter and attribute: `Digest.__init__`, `Digest.restore`, `Digest.view`, `_entry`, `_catalogue`, `session_unit`, `CodeMemoryDistiller.variant`, `absorb`'s "the stage is authoritative" assignment, `_restore_extra`, `_proposal_prompt`, `proposal_instructions`, the settings that select it (`LiveConfig.code_memory_variant` with its `_CHOICES` entry and `TE_CODE_MEMORY_VARIANT`, `CodeMemoryConfig.variant` with `from_args`'s `code_memory_variant`, the launcher's `--code-memory-variant`) and the two helpers that apply it (`fold._variant`, `fold._load_stage`) | `digest.py` (~12 lines), `distiller.py` (~8 lines), `plugin/config.py` (5 lines), `config.py` (4 lines), `fold.py` (31 lines) | Every one of them carries the choice from the stage to the render. With one path the value is a constant and the parameter is dead weight. | Every test that constructs a stage or a digest with `variant=`; `tests/test_code_memory_recovery.py`'s autouse fixture (it names C through `TE_CODE_MEMORY_VARIANT`, line 39), `tests/test_code_memory_representation.py`'s `test_the_settings_select_the_representation_and_an_unset_one_is_the_reference` — **removing the attribute breaks 30+ tests unless that fixture goes in the same commit**. | 2 |
| A8 | the A-only branch of `Digest.evidence`: `if reason != "symbol-unresolvable" or symbolic(self.variant)` and the whole-file return `dict(unit["proof"], kind="file", fallback={...})` | `code_memory/digest.py:602-664`, the return at `:656-659` (~9 lines) | Under B/C this branch is unreachable: `symbolic()` is always true, so `symbol-unresolvable` always refuses. | `Digest.evidence` callers only (`distiller._admit`); the refusal reason `no-declaration-proof` downstream (A9); `code_memory/cli.show`, which prints a `fallback` record (A10). | 3 |
| A9 | the `no-declaration-proof` branch of `_unproved_reason` | `code_memory/distiller.py:449-451` (3 lines) | It exists to explain a failed **fallback** proof. No proof carries `fallback` after A8, so the branch cannot be reached. | `tests/test_code_memory_workflow.py::test_a_declaration_asked_for_in_a_file_with_no_grammar_names_its_own_refusal` (which asserts the string), and the ledger's refusal vocabulary. | 3 |
| A10 | the `fallback` display in `te code-memory show` | `code_memory/cli.py:104-105` (2 lines of the `show` printer) | It prints a proof's `fallback` record, which no proof will carry. Stored legacy entries may still hold one, so this is a *display* of history: keep it or drop it with a note, and never let it look like a live outcome. | Nothing. | 3 |
| A11 | the A-only sentence of `proposal_instructions`, and the `variant` it branches on | `code_memory/distiller.py:175-181` (~7 lines) | The prompt tells the proposer what evidence it may promise: under one path the symbolic wording is the only wording. | `variants.representations`, the shared proposer's one prompt (`digest_sections` follows it), and four prompt tests. | 2 |
| A12 | `reads(..., lane=False)` and its guard | `code_memory/observation.py:71,106-112` (3 lines) | The lane is no longer optional: `session_unit` always folds the representation whose collection includes it. | `digest.session_unit` (the only caller), `tests/test_code_memory_recovery.py`'s `lane=True` calls, `tests/test_code_memory_representation.py`. | 4 |
| A13 | the "the lane is C's collection step" comment block | `code_memory/fold.py:46-50` (5 comment lines) | It explains a variant that no longer exists. The `recovery` dict it introduces **stays**. | Nobody; comments are not code. | 6 |

**Not in this list on purpose:** `Digest.restore`'s dropping of a per-prompt state, `_readable`, the
ref grammar, the merge/consolidation rules, `citable`, `_crossed_name` and the comment machinery are
*not* about the representation — they read the same under one path and stay.

## B. What looks dead and must stay

Deleting any of these would break a mechanism that survives the switch. They are the "no premature
deletion" side of the inventory.

| Item | Where | Why it stays |
| --- | --- | --- |
| `proof.file_proof`, `proof.verify_file`, and the `file_proof(...)` call in every reader | `proof.py:7-30`; `observation.py:202,246,326,418`; `capture.py:249` | A read's **version identity** is a file hash: consolidation ("two reads are the same code when the whole-file version is the same"), the capture's `version`, and `file_proof`'s own `(path, sha256)` are how a unit is merged, charged and cited. A symbol proof names the same version and adds a symbol; it does not replace the identity. |
| `proof.verify_proof`'s file branch and `distiller.CONTRACT_FIELDS["file"]` | `proof.py:521-535`; `distiller.py:30-34` | **Stored stock.** An entry admitted before the switch holds a file proof (or a `fallback` record). It must keep verifying where its file still matches, be masked where it does not, and never be rewritten: this ticket's glossary amendment says *no forced legacy migration*. |
| `proof.symbol_proof` | `proof.py:212-216`, called only from `verify_proof:532` | Verification of a stored symbol proof. |
| `proof.match_declaration`, `proof.match_fragments` (122 lines together) | `proof.py:399-520` | The matcher the symbolic granularity needs, written by #185/#186 and **kept** by the switch. This is the complexity that is not new: it exists either way, so the switch adds no matcher and removes a dimension of choice. |
| `observation._recovered`'s `if host != "vibe": return [], None` | `observation.py:666-712` | A per-host limit, not a variant condition: the lane is Vibe's alone in this branch. Keep it, and keep the report's `N/A` honest; extending it is a separate ticket. |
| `observation._read_result` (the "the host's reader answers for this shape" guard) | `observation.py:509-522` | It is what keeps the lane from re-reading a result its host reader already answered — and, as the report measures, what makes a write result carrying path + content invisible to the lane. |
| `digest.Digest.restore`'s shape checks (`_readable`) | `digest.py:522-530, 671-679` | A saved state written by an older layout is dropped, never converted. Unrelated to the choice, and it is what makes the switch migration-free. |
| `distiller._admit_code_memory`'s "variant" | `distiller.py:468-500` | A **Code Memory Variant** — another version of the same mechanism — not a representation. Same English word, different mechanism. |
| `stage.CodeMemory.selection`, `_card_line`, `code_memory_block` | `stage.py:160-189` | Delivery and the Code Memory Allowance, measured as passing guard rails. |
| the shell-write path (#178) | outside `code_memory/` | The lane never looks at a tool's name (measured); write handling is a different mechanism and this switch does not touch it. |

## C. Tests

### C1. Tests that go with the comparison (die at order 1–2)

| Test | File | Why |
| --- | --- | --- |
| `test_the_same_folded_session_is_measured_in_all_three_representations` | `tests/test_code_memory_representation.py:247` | It measures A, B and C side by side through `variants.representations`. |
| `test_the_collection_a_lane_adds_is_the_b_to_c_difference` | same file:360 | Its subject is the B→C difference; with one path the lane's collection is simply "the fold". |
| `test_the_stage_is_authoritative_for_the_representation_it_reads` | same file:419 | It guards that a harness cannot fold under C and have `evidence` answer as A. No A, no authority to guard. |
| `test_te_code_memory_variants_measures_one_recorded_session_and_creates_nothing` | `tests/test_code_memory_cli.py:282` | The command dies with A2. |
| `test_te_code_memory_variants_needs_a_session_that_exists` | same file:301 | Same. |

### C2. Tests that must be **rewritten**, not deleted (same subject, one path)

| Test | File | What changes |
| --- | --- | --- |
| `test_the_reference_fold_reads_no_recovery_lane` | `test_code_memory_representation.py:46` | Its A half dies; its other half ("a fold whose lane attempted nothing writes no `recovered` key") survives and is what the report measures on three hosts. Keep the second assertion, drop the variant. |
| `test_b_and_c_never_prove_a_file` | same:108 | Becomes "the pipeline never proves a file", without the loop over B and C. |
| `test_the_symbolic_catalogue_shows_declarations_and_never_the_whole_file` | same:172 | Becomes "the catalogue shows declarations", without `variant=`. |
| `test_the_symbolic_prompt_stops_offering_a_file_proof` | same:223 | Becomes "the prompt offers no file proof"; its A-contrast half goes. |
| `test_a_ref_the_budget_evicted_is_not_citable_in_a_symbolic_view` | same:310 | Drop the variant loop; the eviction rule is unchanged. |
| `test_a_complete_read_without_a_symbol_keeps_its_file_proof` | `test_code_memory_workflow.py:622` | Its subject **inverts**: a complete read with no symbol is now refused `symbol-needed`. The test must assert the refusal, or it is a false green. |
| `test_the_file_fallback_stays_for_declarations_that_cannot_be_read` | same:629 | Its subject inverts: the fallback is gone and the refusal is `symbol-unresolvable`. |
| `test_a_declaration_asked_for_in_a_file_with_no_grammar_names_its_own_refusal` | same:646 | The expected reason changes from `no-declaration-proof` to `symbol-unresolvable`. |
| `test_symbol_requested_in_session_survives_unrelated_edits_and_fails_closed` | same:500 | One assertion in it reads `evidence["fallback"]` (line 531); the durability claim it guards survives untouched. |
| the autouse fixture `under_c` (`monkeypatch.setattr(Code Memory, "variant", "C")`) | `test_code_memory_recovery.py:34-39` | With no variant the fixture must be deleted **in the same commit** as A7, or every test in the file fails on an attribute that no longer exists. |

### C3. Tests to **keep as they are** — they guard a mechanism that survives

`tests/test_code_memory_recovery.py` in full (32 tests: the lane, its refusals, the assembly, the fold
row "one block vs assembled", the budget eviction of an assembled unit, comments reaching an
assembled read). `tests/test_code_memory_proof.py` (proofs and their reasons; `symbol_proof` and
`verify_proof` survive). `tests/test_code_memory_capture*.py`, `test_code_memory_pi.py`,
`test_code_memory_claude_partial.py`, `test_code_memory_copilot_partial.py`,
`test_code_memory_vibe_partial.py` (read captures are unchanged). `test_code_memory_off_guardrail.py`
(the disabled rail). `test_code_memory_share.py`, `tests/test_code_memory_workflow.py`'s shared-proposer
and budget/cadence tests, `test_code_memory_delivery_header.py`,
`experiments/tests/test_code_memory_delivery_header_ab.py` (delivery), the provenance tests
(`test_two_checkouts_of_one_version_keep_their_own_root_when_cited`,
`test_a_session_reading_two_checkouts_keeps_each_observation_in_its_own_root`,
`test_a_multi_source_contract_is_admitted_in_one_cited_root_that_validates_it_whole`, and the four
`*_origin` tests), and the digest/window/comment tests of `test_code_memory_workflow.py`. They are the
proof that the switch changes what an entry shows, not how a session is folded, retained, cited or
delivered — and they are exactly what will say so if the removal breaks one.

`tests/test_code_memory_representation.py` **survives as a file**, smaller: the parent/child listing,
the shared comment, the multi-source candidacy, the two-checkout provenance and the evicted-ref rule
are all one-path rules too.

### C4. This ticket's own tests

`experiments/tests/test_replay_symbolic_variants.py` pins the replay's cases (per host, per
annotation, admissions, rails, limits). `experiments/tests/test_symbolic_variants_report.py` pins the
published page to a fresh run. Both are `A/B/C` artefacts: at the switch the first is **deleted**
(A, B and C no longer exist) and the second must be **re-pointed** at the switched code, with the page
re-published and re-framed as the pre-switch decision record.

## D. The minimal diff, quantified

Counted with `ast` spans and `wc`, not estimated by eye:

| | lines | where |
| --- | ---: | --- |
| whole symbols that die | 244 | `variants.py` 204, `code_memory/cli.variants` 33, `digest.symbolic` 4, the `VARIANTS`/`DEFAULT_VARIANT`/`SYMBOLIC` block 3 |
| A-only branches and parameters inside surviving functions | ~39 | `digest` ≈ 20 (`evidence`, `_entry`, `_catalogue`, `__init__`, `restore`, `view`, `session_unit`), `distiller` ≈ 14, `observation.reads` 3, `fold` comments 6 |
| the CLI wiring and the Pi action | 15 | `plugin/cli.py` 14, `plugin/pi/tokeneconomizer.ts` 1 |
| **product code removed** | **≈ 295** | of 4 267 lines in `code_memory/*.py` (**6.9 %**), plus 15 outside it |
| added | **≈ 0** | no new module, no new storage, no new lock, no new hook |

Two things the figure must not hide:

1. **`variants.py` moves rather than vanishes.** The report's reproduction depends on it, and so does
   the `_lost` figure that says what a symbolic view drops. Removing 204 lines from the product
   package and keeping them under `experiments/` is a **move**, so the repository's line count falls
   by ≈ 91, not by 295. A reader who wants the net repo saving must not add the two.
2. **The complexity in the matcher is not new.** `proof.match_declaration` (50 lines) and
   `proof.match_fragments` (72) are 122 lines of matcher that the symbolic granularity needs and that
   #185/#186 wrote whether or not the switch happens. The switch *keeps* them and *removes* the
   second rendering path: nothing moves out of `proof.py` and nothing moves into it.

Test lines: ≈ 130 removed with C1, ≈ 60 rewritten for C2. No test is deleted that guards a surviving
mechanism, and C3 lists the ones that must stay green untouched as the removal's own check.

## E. The order, and the gate that keeps it green

Each step is one commit; the gate is the full suite
(`pytest tests experiments/tests -o addopts="" -q`) plus `--inventory` recomputed.

1. **Move the measurement out of the product.** `variants.py` → `experiments/` (its A row deleted
   there once A is gone; until then it keeps compiling), `code_memory/cli.variants` and the
   `plugin/cli.py`/Pi wiring deleted with their two CLI tests. *Nothing imports `code_memory.variants`
   afterwards* (`grep` it in the commit message). Gate: green, and the report re-published from the
   moved script.
   *Why first:* everything else changes signatures the script and the page depend on.
2. **Retire the choice.** A6 constants and A5 `symbolic` with its call sites inlined; A7's parameters
   and the `CodeMemoryDistiller.variant` attribute; A11's A-only sentence. Update in the same commit:
   `tests/test_code_memory_recovery.py`'s autouse `under_c` fixture, and every `variant=` in
   `tests/test_code_memory_representation.py`. Gate: green; `--inventory` shows only A8/A9/A10/A12/A13
   left.
3. **Delete the fallback.** A8, A10, A9 — and rewrite the four `test_code_memory_workflow.py` tests of
   C2 in the same commit, because they are the only place the removed behaviour is asserted.
   *Keep* `verify_proof`'s file branch (B): the stored stock is not migrated.
4. **Make the lane unconditional.** A12: `reads(..., lane=True)` at its one caller, `lane` parameter
   removed, the `try/except` around the lane kept. Gate: green, including the 32 recovery tests
   without their fixture.
5. **Prune this ticket's A/B/C tests.** C1's remaining row and C4's first module; re-point the page
   pin test and re-publish the page as the decision record (its measured section no longer has an A
   row: the prose says A **was** the reference).
6. **Amend the documents.** The glossary entries, ADR 0004's superseding amendment, the two
   ARCHITECTURE sections, `code_memory/README.md`, and A13's comment. Apply the wording prepared in
   the report's "If the switch is decided" section rather than inventing it in the diff.

Nothing in this order touches `code_memory/proof.py`'s matchers, `capture.py`, `provenance.py`,
`microskills/`, the shell-write path or any stored state, and no step requires a migration: an entry
admitted before step 3 keeps its file proof and verifies exactly where it did.
