# Code Memory produced in this repository

This is an inventory of the **Code Memory entries actually produced** while working on
TokenEconomizer, as observed on 7 December 2026. It is a snapshot of the local
Code Memory stock, not a list of every mechanism the product can learn. The entries
describe relationships observed in source code; they are not benchmark results.

The current, shared Vibe stock contains eight entries. `te code-memory --host vibe`
reported every one as `ACTIVE`, revision 1, with a valid proof in this checkout.
The old Pi stock contains six further entries in the retired per-checkout layout.
The current `te code-memory --host pi` does not load that layout and reports no
Code Memory for the shared repository stock. The older entries are retained here
as a record of what was produced, not as currently injectable Code Memory. No
other host's inspected stock contained an entry.

This document records IDs, mechanisms and source files, but no session IDs,
absolute checkout paths, transcript text or local state files. The live stock
is host-specific under `$TOKENECONOMIZER_HOME` (or `~/.tokeneconomizer`), not
part of Git. Proof validity is checked against the checkout that would receive
an entry, so the status reported here can change as the code changes. See the
[Code Memory guide](../tokeneconomizer/code_memory/README.md) for admission,
delivery, variants and lifecycle rules, and the [glossary](../GLOSSARY.md) for
the terms used here.

For the paired Vibe walkthroughs and the next reuse experiment, see the
[Vibe trial retrospective](benchmark/vibe-code-memory-retrospective-2026-12-07.md).

## Current shared Vibe stock

| ID | Mechanism learned | Evidence in this checkout |
| --- | --- | --- |
| `8cdb3c846ff046d3a8056dd5729135c3` | A file mention selects entries proved on that file, including symbol proofs; a symbol mention selects only entries proved on that symbol. Eligibility checks the entry's lifecycle and contract before ranking. | [`code_memory/stage.py`](../tokeneconomizer/code_memory/stage.py), `CodeMemory.named`, `covering`, `covering_symbol` |
| `52db90464ca142478b1267f899be7ed8` | `CodeMemory.nameable` emits a file signal for every proof and a separate symbol signal for symbol proofs. `match_strength` interprets the signal by its explicit kind, so a symbol-contracted entry can also be found by its file name. | [`code_memory/stage.py`](../tokeneconomizer/code_memory/stage.py), `CodeMemory.nameable`, `match_strength` |
| `43c19567b73d4ac8a3a6c2d2de29826f` | Selection skips entries already delivered, passes over an entry that exceeds the token allowance, and records accepted IDs in the caller's `given` list. The card count stops selection when full. | [`code_memory/stage.py`](../tokeneconomizer/code_memory/stage.py), `CodeMemory.selection`, `code_memory_tokens` |
| `a4ec9ad5976940759ae4f4a6db7ac20a` | `fold_code_memory` runs only with Code Memory enabled, a transcript and a supported host. It binds the stock to the repository, uses the current workspace and attested read scope, passes read-time captures to the update, saves the result, and records Code Memory refusals in its row. | [`code_memory/fold.py`](../tokeneconomizer/code_memory/fold.py), `fold_code_memory` |
| `a12e3d0505134c7b932ee531d2e3af5f` | The shared proposer makes one call for native Facts and Code Memory candidates. It classifies the parsed response, applies a separate cap to each kind and admits them independently; a Code Memory save failure is counted without discarding native admissions. | [`code_memory/fold.py`](../tokeneconomizer/code_memory/fold.py), `SharedProposer.propose` |
| `05352f66680f47e6ae3328c6f93d7ca8` | The Code Memory ledger separates candidates dropped by its cap from candidates refused at admission. Its row adds `rejected` to the common `proposed`, `admitted` and `dropped_by_cap` counts. | [`code_memory/fold.py`](../tokeneconomizer/code_memory/fold.py), `_code_memory_row`, `_kind_row` |
| `0a8adeadc8c04b3682d9f85317d45b05` | `Scope` resolves each read against the most specific attested real root. Reads outside those roots or inside a nested checkout have no valid origin for a Code Memory proof. | [`code_memory/provenance.py`](../tokeneconomizer/code_memory/provenance.py), `Scope` |
| `a9178ee054804cdc8944396907160524` | The hook reads and decodes input, keeps mechanism output away from the single JSON reply, and turns a dispatch failure into an empty reply while recording the error. Side-call and disabled hooks skip dispatch. | [`plugin/hook.py`](../tokeneconomizer/plugin/hook.py), `main`, `run` |

The first two entries cover different steps of the same delivery path: one
constructs nameable signals; the other selects eligible entries from a mention.
All eight entries are revision 1 in the observed stock.

## Historical Pi per-checkout stock

These six records came from one Pi stock file under the earlier
`code_memory_state/<repo label>--<path digest>.json` layout. That layout is not
migrated into the shared stock. Their original claims may describe code that
has since changed; the table preserves their subject and evidence rather than
asserting current proof validity.

| ID | Mechanism recorded at the time | Source of the original evidence |
| --- | --- | --- |
| `34a74e1583664037add8ee2c6f762b98` | The former `workspace_id` and `state_path` mapped a checkout's real path to a per-checkout Code Memory file without creating state during inspection. The current shared-stock path is different. | [`code_memory/paths.py`](../tokeneconomizer/code_memory/paths.py) |
| `a8a45029683441a3b11e5646e2d642f6` | `repo_identity` uses the normalized origin remote when available, otherwise the main checkout's real path, to give related checkouts one repository key. | [`plugin/paths.py`](../tokeneconomizer/plugin/paths.py), `repo_identity` |
| `eb3a5a8ea3ee4c9a8f29f434b3431d07` | `repo_state_dir` puts each host's state beneath the same repository key in a separate host directory. | [`plugin/paths.py`](../tokeneconomizer/plugin/paths.py), `repo_state_dir` |
| `27f2efdea6d948f9bd410a4557fdfd62` | The experiment arm registry combines mechanism and baseline arms and requires every arm to appear exactly in the declared order. | [`te_bench/_armspec.py`](../experiments/te_bench/_armspec.py), [`te_bench/arms.py`](../experiments/te_bench/arms.py) |
| `3882d137ead44df6a70e26e4dc114bb2` | The former Code Memory controller acquired the mechanisms lock for injection and dropped an injection if a fold held that lock. This is a historical behavior claim. | [`code_memory/controller.py`](../tokeneconomizer/code_memory/controller.py) |
| `cec9b22587a04ccd87ffb533d6f0d509` | Pi delivery tracked card IDs and token cost by tool call; compaction could release the allowance for calls removed from retained history. | [`code_memory/controller.py`](../tokeneconomizer/code_memory/controller.py) |

To inspect the live inventory from a checkout, run `te code-memory --host vibe`.
That command validates each entry against the checkout's code and includes
forgotten records, which this dated snapshot does not contain.
