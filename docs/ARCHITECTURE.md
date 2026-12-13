# Architecture

The mechanisms (see the [main README](../README.md)) know neither the agent, the harness
nor the task domain. Everything specific to those enters through a few small interfaces in the
package `tokeneconomizer` (standard library only, plus the Tree-sitter pair Knowledge uses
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

## Knowledge (experimental, off by default)

Knowledge is the fourth mechanism: what sessions verifiably read of a repository, the
evidence-backed Knowledge proposed from it, and the Relevant Knowledge given after a tool
call names a covered file or symbol. It is off by default (`knowledge=on`, `TE_KNOWLEDGE`)
and lives in its own package, `tokeneconomizer/knowledge/`:

- `stage.py` — selection and injection preparation: the eligible Knowledge a mention makes
  relevant, ranked and cut to the conversation's allowance.
- `distiller.py` — the proposer, admission and state specialized for Knowledge, over the
  micro-skills `Distiller`'s generic extension points.
- `fold.py` — the fold step on a finished session, and the proposer it shares with the native
  Facts (one model call, an independent cap of four candidates per kind).
- `digest.py` — the proposer's digest: the newest finished sessions and what each verifiably
  read.
- `observation.py` — complete, byte-preserving file reads recovered from transcripts
  (Claude Code, Pi, Copilot, Vibe), plus the additive lane below.
- `capture.py` — what a tool result proved at the instant it returned: the window a partial read
  or a presented text covers, and the proofs computed then.
- `proof.py` — file and Tree-sitter symbol contracts.
- `mentions.py` — what a tool call names (the seam the queue decision, the injection and the
  `files_named` record share).
- `controller.py` — Knowledge's share of one live hook call, the session keys a fresh
  conversation resets included.
- `variants.py` — A, B and C of one recorded session, measured from the same folded state: the
  prompt, the volumes, the saturations and the context a symbolic view drops.
- `cli.py` — Knowledge's own commands (`te knowledge`, `te knowledge forget`/`unforget`,
  `te knowledge variants`), and the summary row `te status` prints.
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
record's `knowledge.recovered` row, present only when the lane attempted something and nowhere
else, and it measures apart what one window covered (`whole`) from what several covered
(`assembled`), the windows it weighed as pieces (`fragments`) and the refusals it made by name --
the hook's own, and the fold's three (`capture-missing`, `capture-fingerprint-mismatch`,
`capture-root-unattested`). The replayed 36 sessions of #166 were recorded with no such hook, so
they carry no capture and recover nothing: their replay states an absence, never a gain.

### The representation variants A, B and C

One folded session can be read in three representations, and exactly one of them is the
product. A is the native pipeline, unchanged and the default: the host readers' own
observations, a complete read proved as the file it observed, the whole-file fallback ADR
0004 decides on, and no recovery lane. B is the same observations in a strictly symbolic
presentation. C is B plus the recovery lane above. `KnowledgeDistiller.variant` names the
one a stage folds and proves under (`digest.VARIANTS`, default `A`); nothing in the product
sets it, so B and C are reachable from a test or a harness alone, and the lane of #185/#186/#190
runs only under C. That is what makes A the untouched reference again after those two
tickets: a fold under A reads no lane, adds no unit and writes the fold row it wrote before
the lane existed.

What a variant changes is only what an entry SHOWS and what a citation PROVES, never which
observation a session retained or which ref it took:

- `Digest.view` renders a complete read's entry as the file under A and as the declarations it
  holds under B and C -- the qualified names it proves, and the source of the outermost ones, so a
  class is not repeated line for line by each of its methods. A partial read's entry is a
  declaration's own source in all three.
- `Digest.evidence` returns a declaration's symbol proof whenever the citation names one, in every
  representation. Under A a complete read cited with no symbol is the file it observed, and a
  declaration that cannot be analysed -- no grammar for the language, no parser, a file that does
  not parse -- keeps the whole-file proof and its `fallback` record. Under B and C no proof is ever
  a file's and none ever falls back: the unresolvable declaration is refused
  `symbol-unresolvable` and a source that names none is `symbol-needed`. **That is the explicit
  granularity difference with ADR 0004**, which keeps the whole-file fallback for an impossibility
  of analysis; a symbolic entry whose file declares nothing readable stays in the catalogue with no
  code, so citing it names what is missing instead of hiding it behind `out-of-digest`.
- Retention, refs, the eight-session window, the 16 000 characters per session, the injection
  cadence, the quotas and the fold row are the same three times, so an evicted or unshown ref is
  still `out-of-digest` under B and C. The digest's other behaviour -- groups, novelty, the single
  discovery ADR 0003 keeps eligible, the agent's comments and their deduplication, and the memory
  of what one session was already given -- sits above the entry's rendering and is unchanged.

The selection and rendering experiments of #130 (A-I, H's compact rendering and I's
splitting of an over-large group) and the #49 budget are SEPARATE experiments: they install
their own retention on `digest._retain`, this work changes neither that seam nor their
ranking, and B and C retain with the product's `_retain` untouched. The per-entry `symbols`
list a symbolic catalogue emits is not I: no group is split, and no unit that the budget
evicted becomes visible through it.

### What the three representations cost, measured

`variants.representations` renders A, B and C of one recorded session from the same folded
state, with no model call, and reports per representation: the complete prompt's characters
and estimated tokens, the code, comment and ref volume, the session budget's saturation and
the refs it evicted, coverage, repetitions, and the context outside every declaration that a
symbolic view drops. `te knowledge variants SESSION` prints it for a transcript already on
disk, and writes nothing. The tokens are `stage.knowledge_tokens`' estimate, `(characters +
3) // 4`, not a tokenizer's count.

Four measured sessions, on synthetic fixtures whose assertions live in
`tests/test_knowledge_representation.py` (Claude Code unless stated,
`tree_sitter_language_pack` present, and the standing instructions are 3 464 characters
under A and 3 667 under B and C -- 203 more, once per prompt):

| session | representation | prompt (chars / tokens) | code chars | ref chars | retained | lost lines / chars / imports |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| four files, 2 586 chars read (`service.py`, `views.py`, a 42-route `urls.py`, `settings.py`) | A | 7 716 / 1 929 | 2 586 | 60 | 4 of 4 | 0 / 0 / 0 |
| | B, C | 5 759 / 1 440 | 453 | 60 | 4 of 4 | 61 / 2 115 / 8 |
| five files, 18 750 chars read, budget saturated | A | 20 751 / 5 188 | 15 000 | 60 | 4 of 5 | 0 / 0 / 0 |
| | B, C | 21 074 / 5 269 | 14 944 | 60 | 4 of 5 | 4 / 40 / 4 |
| one 266-char `urls.py` | A | 4 620 / 1 155 | 266 | 13 | 1 of 1 | 0 / 0 / 0 |
| | B, C | 4 641 / 1 161 | 77 | 13 | 1 of 1 | 8 / 182 / 3 |
| one 174-char `settings.py`, no declaration at all | A | 4 516 / 1 129 | 174 | 17 | 1 of 1 | 0 / 0 / 0 |
| | B, C | 4 551 / 1 138 | **0** | 17 | 1 of 1 | 5 / 174 / 1 |

The B-to-C difference is a collection difference, and it is measured on a Vibe session
instead: one whose shell printed a whole declaration (`sed -n '9,12p' source.py`) and whose
reader recognised no read at all. Under A and B that session retains nothing, so no proposal
would even be made from it; under C it is one partial unit proving `beta` -- 103 characters
of code, 15 of refs, prompt 4 707 characters against 4 142 (A) and 4 345 (B). The lane's own
refusals are reported with it.

**Unfavourable cases, kept.** A symbolic presentation does not always cost less. The third
and fourth rows are sessions where B's prompt is 21 and 35 characters LONGER than A's: the
context outside the declarations costs 182 and 174 characters to show there, less than the
extra instruction sentence (203), and a session holds only what it read. The second row is
the worst case of the same kind: five declaration-dense files, so the symbolic catalogue
saves 56 characters of code out of 15 000 -- 0.4 % -- while the instruction sentence and the
`symbols` lists add 323 characters, and B's prompt is larger. The saving belongs to the
shape of the code, not to the variant: the first row's route table alone is 1 562 of the 2
115 characters B drops, and `settings.py` -- configuration, no declaration -- is dropped
whole. What B and C lose is exactly the context outside a declaration: imports, module-level
initialisation, decorators' surrounding wiring, route and configuration tables. A claim
about any of them can no longer be cited from that entry, only from a declaration the file
holds.

**Limits.** These are the volumes of text a proposer would be sent and of what a symbolic
view cannot show; they say nothing about the quality of the Knowledge a model would write
from either, and nothing about the savings a real run would produce. The preparation a symbolic
catalogue costs -- one parse of each complete entry per render, where a file view parses nothing
-- is not measured here either, and no figure above covers the CPU, memory or storage of a real
fold.
The code a language has no grammar for (`.rb`, `.html`, `.css`, a `Makefile`) declares nothing
here, so a symbolic catalogue shows none of it and refuses its citations; a grammar pack that is
absent or a file that does not parse behaves the same way. Every figure above comes from one
host's reader on synthetic fixtures, never from a paid campaign, and is not extrapolated to
another host: the comparative qualification is owed, and #188 wrote it --
[`docs/benchmark/symbolic-variants-188`](../benchmark/symbolic-variants-188/README.md) replays A, B
and C over one declared corpus on four hosts, measures the parses, the digest state, the CPU,
memory and time of preparing each representation, admits sixteen citation forms with a fake
proposer, replays the guard rails and records which cells have no attested corpus (three of the four
hosts) as N/A. Its
[inventory](../benchmark/symbolic-variants-188/inventory.md) names what becomes dead if B or C
becomes the only path, and in what order a removal may follow; nothing there is applied, and A is
still the default.

The stock belongs to the logical repository, not to a checkout of it: it is keyed by the native
`RepoId.key` (`plugin/paths.py`), which every clone, linked worktree and re-clone of a repository
shares, so a Knowledge learned in one checkout is found from the others -- and another repository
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
function-local imports behind the Knowledge activation gate, so those paths load no Knowledge
modules when it is off. The `te knowledge` and `te status` commands can load Knowledge's CLI
module to inspect existing state even when Knowledge is off.

- `plugin/controller.py` — the activation gates and the delegation to Knowledge's controller;
  the Pi read capture at the instant of the read; one conditional call for a fresh
  conversation's reset, which the Knowledge controller performs.
- `plugin/hosts.py` — the per-host `tool_context` flag (Claude Code, Pi, Copilot and Vibe are the
  hosts verified to put hook context after the tool's result).
- `plugin/hookqueue.py` — a `PostToolUse` that may carry Knowledge waits for the lock instead
  of queueing (`LiveController.knowledge_on_tool()`).
- `plugin/fold.py` — the call site of `knowledge.fold` (`fold_knowledge`, `shared_for`), in
  one `try` so a Knowledge that cannot even be built leaves the native fold its own; the
  execution order and the ledger rows.
- `plugin/cli.py` — the registration of `te knowledge`, its mechanisms lock, and one
  delegation per view to `knowledge.cli`; the `knowledge` row of `te status`.
- `plugin/config.py` — the settings themselves (`knowledge`, `knowledge_max_cards`,
  `knowledge_max_tokens`, their `TE_KNOWLEDGE*` variables, the obsolete keys).
- `plugin/accounting.py` — the `knowledge_cards` and `knowledge_imported_sessions` rows of the
  ledger summary.
- `microskills/distiller.py` — the generic extension points the Knowledge distiller
  specializes (proposal prompt, admission, fact class, state keys, `shared_propose`).

The micro-skills hold no Knowledge seam at all: `microskills/stage.py` inspects, forgets and
lists the Facts alone, and `tests/test_plugin_package.py` fails if that module imports
Knowledge again.
