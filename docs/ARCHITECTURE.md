# Architecture

The mechanisms (see the [main README](../README.md)) know neither the agent, the harness
nor the task domain. Everything specific to those enters through a few small interfaces in the
package `tokeneconomizer` (standard library only, plus the Tree-sitter pair Code Memory uses
for its symbol contracts, with a file-proof fallback when the parser is unavailable):

- `tokeneconomizer.trace` is the one place a saved session log is read (`load_trajectory`,
  `call_cwds`, `tool_usage`, `parse_catalog`), with one module per agent's format. A new agent
  needs a reader here and nothing else.
- `tokeneconomizer.ledger` and `tokeneconomizer.pricing` are the one definition of cost.
  Mechanisms record their per-task overhead (in the plugin, a session counts as one task); the
  plugin's session ledger and the experiments' aggregation read it back through the same modules,
  so recorded and reported cost cannot drift.
  Side-call overhead retains only effective token totals, not the raw usage breakdown.
  Accounting corrections do not rewrite existing ledger records; historical overhead cannot
  be recalculated from those totals alone.
- `tokeneconomizer.domain.DomainAdapter` is the interface to the task domain: reading a session,
  the tools pruning protects or excludes, a trajectory's loop signals, the task text for the
  optional judge, and the micro-skill vocabulary. A new domain is a new adapter, with no change
  to a mechanism. The plugin's adapter is `tokeneconomizer.plugin.adapter.LiveAdapter`; the
  benchmark adapters (SWE-Bench, Web-Bench, CredData, ReposVul) are in
  `experiments/te_bench/adapters/`.
- `tokeneconomizer.stage.Stage` is the set of hooks a mechanism offers whoever runs it:
  `before_task`, `build_tools`, `run_kwargs` and `after_task`.

Two callers run the stages, and the mechanisms import neither:

- **The plugin** (`tokeneconomizer.plugin`) runs them inside a person's sessions through each
  agent's hooks: `PrefixStage` and `ToolingStage` over each finished session, and the loop guard
  (`loopguard.TurnGuard`) one tool call at a time. What happens at each hook, and what was
  verified on each agent, is in [`PLUGIN.md`](PLUGIN.md).
- **The experiments** (`experiments/te_bench`) run them over benchmark task streams: the
  `Economizer` facade wires the three stages around one adapter, and
  `te_bench.runner.AgentRunner` is the interface to a task-execution harness (Docker, an agent
  CLI, a grader), with `experiments/te_harness` as the implementation the paper used. The
  benchmark-only controllers -- `SpiralStage`, the streamed `NudgeGuard` and the Codex finalize
  policy -- live there too. See [`experiments/README.md`](../experiments/README.md).

`tests/test_plugin_package.py` pins both boundaries: the mechanisms never import
`tokeneconomizer.plugin`, and nothing under `tokeneconomizer/` imports `experiments/`.

A third boundary is a written convention rather than a pinned test, because the directory it
covers may not exist: `integrations/` holds optional, personal integrations that are not part of
the package. The one there today is `integrations/rex/`, a read-only observer of Code Memory for
the Rex terminal multiplexer (#238): its own `te-rex` command line, its own README and its own
tests, and `rm -rf integrations/rex` is the whole uninstall. The rule is one-way. A module there
may read the package's state through the package's own public paths
(`tokeneconomizer.plugin.paths`, `tokeneconomizer.code_memory.paths`) instead of restating the
layout, and no code outside the directory may import it or reference it — `tokeneconomizer/`,
`plugin/`, `experiments/` and `scripts/` included — with one exception: `scripts/install-dev.sh`
guards its Rex step with a directory test and returns at once when the directory is gone, which
is how deleting it removes the feature. A documentation mention is not a dependency: this page,
`CLAUDE.md` and a run book may name the directory and its commands, and the observer's own tests
scan the code for the other direction.

## Code Memory (experimental, off by default)

Code Memory is the fourth mechanism: what sessions verifiably read of a repository, the
evidence-backed entries proposed from it, and the Relevant Code Memory given after a tool
call names a covered file or symbol. It is off by default (`code_memory=on`, `TE_CODE_MEMORY`)
and lives in its own package, `tokeneconomizer/code_memory/`:

- `stage.py` — selection and injection preparation: the eligible entries a mention makes
  relevant, ranked and cut to the conversation's allowance. The block it composes opens with the
  product's one introduction (#221, adopted 15/12/2026) and continues with one line per card:
  nothing selects a header by host or by the kind of mention that triggered the delivery.
- `distiller.py` — the proposer, admission and state specialized for Code Memory, over the
  micro-skills `Distiller`'s generic extension points.
- `fold.py` — the fold step on a finished session, and the proposer it shares with the native
  Facts (one model call, an independent cap of four candidates per kind).
- `digest.py` — the proposer's digest: the newest finished sessions and what each verifiably
  read.
- `observation.py` — complete, byte-preserving file reads recovered from transcripts
  (Claude Code, Pi, Copilot, Vibe), plus the additive lane below.
- `capture.py` — what a tool result proved at the instant it returned: the window a partial read
  or a presented text covers, and the proofs computed then.
- `proof.py` — Tree-sitter symbol contracts, and the file proofs a stock learned before #192
  still verifies.
- `mentions.py` — what a tool call names (the seam the queue decision, the injection and the
  `files_named` record share). A symbol's bare name obeys the same shape of rule as a file's: a
  qualified name two files declare designates neither, so it names nothing unless the call also
  named one of those files, and selection then asks for the `(file, symbol)` pair on one proof.
  The name it drops that way is the mention veto, and the seam hands that drop to its caller as a
  record -- the name, the candidate files the stock knows, `symbol-ambiguous` -- which
  `controller.py` writes as the single `code_memory_veto` line the event leaves
  (`code_memory/README.md`, ADR 0004).
- `workspace.py` — what the workspace tree itself holds, asked once per name: whether two files
  carry the one a bare-name mention writes. A bounded, pruned walk; a tree it cannot see whole
  answers "ambiguous", so such a mention names nothing.
- `testcode.py` — the one rule that says a path is test code (`is_test_path`): directory
  components, basenames and infixes, no option and no weighting. `digest.session_unit` drops a
  read it recognises, and `distiller` refuses to offer an entry whose target it holds.
- `controller.py` — Code Memory's share of one live hook call, the session keys a fresh
  conversation resets included.
- `cli.py` — its own commands (`te code-memory`, `te code-memory forget`/`unforget`), and
  the summary row `te status` prints.
- `paths.py` — the one place the stock's path is built, used by the distiller and the CLI:
  one stock per logical repository and host, filed under the repository's native identity, so
  the checkouts of that repository share it.

The recovery lane starts from what the conversation presented rather than from the tool's own
syntax (#185), and it proves it at the instant the result was returned (#190,
`observation._recovered`). A settled tool result the host's own reader produced no read for is a
candidate -- a shell's `stdout`, another agent's viewer -- and the PostToolUse hook captures it
then (`capture.record`): the text it showed is located in a hinted file AS THAT FILE STANDS, and
the capture keeps the file's version, the window and, for every declaration the window crosses,
the range it occupies and the proof over its own tokens. Only metadata is kept -- never the text,
never a copy of the file -- and the cost is bounded: at most `HINTS` hinted paths are looked at,
each read whole only up to `MAX_CAPTURE_BYTES`, and Tree-sitter runs once, on the one file the text
really is a window of. Path-like tokens in the call's input or in its result are search hints only:
no shell command is parsed, and no tool name means "read". A text that locates nowhere, in more
than one file, outside every attested root or in a file whose declarations cannot be proved is
stored as its named reason instead (`text-not-in-file`, `ambiguous-declaration`,
`unattested-path`, `unsupported-language`, `unparsed-file`, `no-declaration`,
`outside-declaration`), and the refusals live in the same per-session index as the captures,
bounded apart from them so a session that printed a lot of nothing keeps the window that located.

The fold reads those captures and never the disk (`observation._windowed`). It checks that the
transcript's result is the one the capture fingerprinted (`capture.proven_window`, the counterpart
of `proven_body` for a read) and that the capture's root is one the caller attests
(`provenance.Scope`), and it gathers the windows per path, root and VERSION. A declaration whose
stored range is covered by the union of those windows is one observation, whose `observed.reads`
lists the ranges that contributed -- so a declaration the agent saw in complementary pieces is the
same one unit, with the declaration's own source and its own symbol proof, and its ref is taken at
the first piece's place in read order. Nothing assembles across a version, a root or a session: a
proof names one version of one file, one path whose windows land in two attested roots is
`cross-root`, and one line no window of the same version covered refuses the assembly
(`uncovered-line`). The result a reader already answered for is never revisited, a reader's
refusal included, so the reference path's own observations and refs are exactly what they were.

A recovery is a partial unit, so it proves a symbol and never the file: no grammar for the
language, no parse, no declaration, an unreadable file, a truncated or unattested result, a hint
outside every attested root and a session recorded before this hook existed (`capture-missing`) are
all named refusals, and none of them falls back to a file proof. The observations are kept in the
digest state like any other unit, under the same 16 000-character session budget and the same refs,
so a declaration learned earlier is evidence through the unit it became. The lane needs no store,
lock, cap, expiry or model call of its own: it is the one `capture.py` already had, and the fold
discards it once it has taken what it can. What the lane did is reported additively in the fold
record's `code_memory.recovered` row, present only when the lane attempted something and nowhere
else, and it measures apart what one window covered (`whole`) from what several covered
(`assembled`), the windows it weighed as pieces (`fragments`) and the refusals it made by name --
the hook's own, and the fold's three (`capture-missing`, `capture-fingerprint-mismatch`,
`capture-root-unattested`). The replayed 36 sessions of #166 were recorded with no such hook, so
they carry no capture and recover nothing: their replay states an absence, never a gain.

### Symbols are the only representation

A folded session is read one way. A complete read's catalogue entry is the declarations it
holds -- the qualified names it proves, and the source of the outermost ones, so a class is not
repeated line for line by each of its methods -- and never the file it observed. A partial
read's entry is a declaration's own source. The recovery lane of `_recovered` always runs, so a
session whose shell printed a declaration no host reader has a shape for contributes the
partial unit that proves it (#185, #186, #190).

`Digest.evidence` builds a declaration's proof when the citation names one and refuses the
citation by name otherwise: `symbol-needed` when the source names no declaration,
`symbol-unresolvable` when the declaration it names cannot be read at all -- no grammar for the
language, no parser, a file that does not parse -- and `symbol-absent`/`symbol-ambiguous` when
the observed version does not declare that name, or declares it twice. No proof the engine
builds is a file's, and none falls back to one: that is the granularity ADR 0004 is amended to
(#192). An entry whose file declares nothing readable stays in the catalogue with no code, so
citing it names what is missing instead of hiding it behind `out-of-digest`.

Retention, refs, the eight-session window, the 16 000 characters per session, the injection
cadence, the quotas and the fold row sit above the entry's rendering and are unchanged: an
evicted or unshown ref is still `out-of-digest`.

The qualified name is also what the entry's own text writes (#220). The proposer is told to name
every symbol its claim and injection mention by the form the digest lists for it -- the container
chain, outermost first, the bare name only for a declaration no container holds -- never a short
name several observed declarations answer to, and the file once, only when two observed files
declare the same qualified name. Nothing is derived for it, so no module name is invented, and no
path is repeated per symbol. The card is the admitted text, verbatim
(`stage.CodeMemory._card_line`): the identity travels in the prose the model reads, not in the
metadata alone, and the engine qualifies nothing at delivery.

Test code is never an observation (#220). `testcode.is_test_path` classifies a file from its
path -- one predicate, the standard library, no option -- and the fold drops a read it
recognises before building any candidate, so the read is in no ref, charges none of the
16 000 characters and never reaches the proposer. Selection applies the same rule to a stored
reference: an entry whose target is test code contributes no signal and no file
(`distiller.deliverable_proofs`, one predicate in `distiller.targets_test_code`), so an entry the
stock already holds for one is kept unedited and offered nowhere -- not injectable, and not in the
proposer's catalogue either -- and admission refuses such a candidate by name
(`test-code-target`) rather than admitting an entry no delivery could ever offer. The exclusion is
the entry's, never the proof's: an entry proved on one production and one test declaration is
delivered nowhere, because its stored card text may name the test symbol.

A stock learned before #192 may still hold whole-file proofs, and one it holds still verifies:
`proof.verify_file`, `verify_proof`'s file branch and `distiller.CONTRACT_FIELDS["file"]` stay
for exactly that stored stock, which is never migrated. What is gone is the ability to build a
new one. `file_proof` itself stays where version identity and the capture's own bookkeeping
need it.

### The A, B and C comparison, as an experiment

The representation was measured before it was chosen: #188 folded one declared corpus under A
(the native pipeline), B (the same observations, symbolically presented) and C (B plus the
recovery lane) on four hosts, offline and with no model call, and compared them on the stock,
the digest, the two guard rails and the cost of preparing each render. That comparison lives in
`experiments/` now: `experiments/code_memory_variants.py` renders the one representation of a
recorded session from the same folded state and reports the complete prompt's characters and
estimated tokens, the code, comment and ref volume, the session budget's saturation and the refs
it evicted, coverage, repetitions, and the context outside every declaration that the symbolic
view drops. Its report is
[`docs/benchmark/symbolic-variants-188`](benchmark/symbolic-variants-188/README.md), which
`experiments/scripts/replay_symbolic_variants.py` regenerates byte for byte; no product CLI
reaches it, and nothing here is a measurement of a model. The tokens are
`stage.code_memory_tokens`' estimate, `(characters + 3) // 4`, not a tokenizer's count.

What it found is why the symbol stays the only proof, and it is worth keeping readable: a
symbolic catalogue shows only what a proof can carry -- imports, module-level initialisation,
decorators' surrounding wiring, route and configuration tables are dropped -- so it does not
always cost less, and a declaration-dense corpus can save 0.4 % of its code while the `symbols`
lists cost more; a file whose language has no grammar declares nothing and cannot be covered at
all. The choice was never about the prompt's size. It was that a file proof answers for bytes
no claim is about, and that the entry must show what a citation can prove.

The stock belongs to the logical repository, not to a checkout of it: it is keyed by the native
`RepoId.key` (`plugin/paths.py`), which every clone, linked worktree and re-clone of a repository
shares, so an entry learned in one checkout is found from the others -- and another repository
or another host keeps its own. Each delivery re-validates the entry's proofs against the code of
the checkout it would inject into, so divergent code masks a card there without erasing it. The
files the earlier per-checkout layout wrote are left in place and are never read.

Because one stock holds the code of several checkouts, a revision is a revision of the same
contract only: the same proofs -- compared as a set of contract fields, so citation order and the
sessions they were read in never matter, and a file proof stays distinct from a symbol proof --
keep the entry's identity and change what it says, while a candidate on other proofs becomes a
variant under an identity of its own and leaves the entry it varies exactly as it was. The same
description on an equivalent contract is an exact duplicate, refused wherever in the stock it
stands; the same description on other proofs, and two distinct mechanisms on the same proofs, are
both admitted. Neither check infers meaning and neither calls a model. The proposer's catalogue
lists every entry the current checkout still proves, with no injection allowance applied, and masks
the ones it cannot prove without erasing them.

The native side keeps only the connectors. Live hooks and automatic session folds use
function-local imports behind the Code Memory activation gate, so those paths load no Code Memory
modules when it is off. The `te code-memory` and `te status` commands can load Code Memory's CLI
module to inspect existing state even when Code Memory is off.

- `plugin/controller.py` — the activation gates and the delegation to Code Memory's controller;
  the Pi read capture at the instant of the read; one conditional call for a fresh
  conversation's reset, which the Code Memory controller performs.
- `plugin/hosts.py` — the per-host `tool_context` flag (Claude Code, Pi, Copilot and Vibe are the
  hosts verified to put hook context after the tool's result).
- `plugin/hookqueue.py` — a `PostToolUse` that may carry Code Memory waits for the lock instead
  of queueing (`LiveController.code_memory_on_tool()`).
- `plugin/fold.py` — the call site of `code_memory.fold` (`fold_code_memory`, `shared_for`), in
  one `try` so a fold that cannot even be built leaves the native fold its own; the
  execution order and the ledger rows.
- `plugin/cli.py` — the registration of `te code-memory`, its mechanisms lock, and one
  delegation per view to `code_memory.cli`; the `code_memory` row of `te status`.
- `plugin/config.py` — the settings themselves (`code_memory`, `code_memory_max_cards`,
  `code_memory_max_tokens`, their `TE_CODE_MEMORY*` variables, the obsolete keys).
- `plugin/accounting.py` — the `code_memory_cards` and `code_memory_imported_sessions` rows of the
  ledger summary.
- `microskills/distiller.py` — the generic extension points the Code Memory distiller
  specializes (proposal prompt, admission, fact class, state keys, `shared_propose`).

The micro-skills hold no Code Memory seam at all: `microskills/stage.py` inspects, forgets and
lists the Facts alone, and `tests/test_plugin_package.py` fails if that module imports
Code Memory again.
