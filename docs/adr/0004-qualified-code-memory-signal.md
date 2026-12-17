# A Code Memory symbol is named by its containers, not by its leaf

## Status

Accepted and implemented. A symbol contract carries the container qualification when its
declaration has a container. The injection gate and the `files_named` record share the
whole-name matching rule below on all three hosts, and a bare file name names a file only when
it designates one. ADR 0002 keeps its rule unchanged: Code Memory still reaches the agent only
after a tool call that names it, and only on a host verified to put context after the tool's
result. This record settles what a name has to be,
never when Code Memory is given.

## Context

A Code Memory covering one declaration used to be signalled by the declaration's bare name --
`read`, `Store`, `parse_token` -- and a tool call names a signal by writing it as a whole
identifier. So a covered symbol called `read` made its card eligible on any call writing
`read`: the `read` tool itself, a `Store` mentioned in passing, and a command another
extension had already rewritten into `rtk read src/store.py`. The call's text cannot tell a
mention of the declaration apart from a common word, and nothing in it says which was meant.
The card then arrives on a call that never touched the declaration.

The declarations a read proves are already parsed: the container chain of each one is known
where the proof is built, so the name the code designates a declaration by is available
without any new analysis.

## Decision

A symbol is carried, matched and delivered under the name its code designates it by: its
container chain when it has one, outermost first (`Store.read`, `Outer.Inner.go`, the type a
Go method's receiver names), and its bare name only for a declaration no container holds -- a
module-level function, a symbol in a file whose language declares no containers. A call must
write that name as a whole identifier: `Store.read` names the entry about that method, and
`read` or `Store` alone names nothing of it. Naming the file -- its path or its bare file
name -- still makes every entry covering that file eligible, the entries about its symbols
included, so a reader that reaches code by path loses nothing.

For textual matching, a dot joins two adjacent identifiers into one name. A call naming
`Outer.Store.read` or `Store.read.more` names a different symbol from `Store.read`.
Likewise, `obj.parse_token` names a different symbol from the bare `parse_token`.
Punctuation delimits the name. For example, `...Store.read`, `Store.read.`,
`"Store.read"`, and `Store.read()` all name `Store.read`. The same rule applies to
the executed arguments on Pi, Copilot CLI, and Claude Code.

The proposer may keep writing the short form of a name: when the read it cites declares that
name once, the engine resolves it to the qualified form, which is the one a contract carries
and the one a call must match. A candidate naming a symbol the observed version does not
declare, or one several declarations answer to, is refused as a whole (`symbol-absent`,
`symbol-ambiguous`) instead of being proved on the file: the claim describes a declaration
the observation does not establish. A whole-file proof stands in for a named declaration only
when that declaration cannot be analysed at all -- no grammar for the language, no parser
available, or a file that does not parse. A complete read that names no declaration keeps its
file proof, and the rules of a partial read are unchanged. (Amended by #192: both of those
fallbacks are gone -- see the note of 2026-12-13 at the end, which decides the granularity this
ADR leaves open here.)

The mention seam is untouched: it still reads the text of a call and never parses a command,
and Pi, Copilot CLI and Claude Code go through it alike.

## Considered options

- **Only paths and file names count.** The call's text carries a path without any parse of
  the file, so the simplest signal is the file. Rejected: it discards the narrower contract
  the engine already builds. A file proof is invalidated by any change anywhere in the file,
  while a symbol proof answers for one declaration, so a claim about a mechanism inside
  `Store.read` would be lost by an edit to `Store.write`; and a call that writes one symbol
  asks about that declaration, which a file-wide signal can only answer with every entry
  about the file. Removing symbols would have made the weaker evidence the only one.
- **A migration of the stored bare-name proofs.** Not written. A stored proof carries the
  name the old rule wrote, `read`, while the name that now designates that declaration --
  `Store.read` -- is what a proof carries and what verification recomputes, so the old proof
  no longer matches and its card is withheld. Nothing rewrites a stored name, and a bare name
  that no container held keeps verifying. A checkout that holds such proofs is emptied by the
  local cleanup that belongs to this change (issue #58) and its state restarts empty: nothing
  in the plugin ships a command that rewrites or purges Code Memory, and the next folds learn
  again under the qualified names.
- **Keeping the whole-file fallback for a symbol that does not resolve.** Rejected: a file
  proof looked safer, since any change to the file invalidates it, and it in fact admitted a
  claim about a declaration the observation never showed -- a hallucinated or homonymous
  name -- while the contract looked valid. The fallback now covers only what cannot be
  analysed, where nothing about the declaration could be established either way. (#192 removed
  this last remnant too: an indistinguishable fallback still admits a claim the observation
  never showed, and "cannot be analysed" is not a fact about the code that the product can
  tell from a missing grammar. The refusal names it instead -- `symbol-unresolvable`.)

## Consequences

- A card about a declaration arrives on a call that writes its qualified name, and no longer
  on a call that writes a common word, or a command another extension rewrote.
- Naming the file still delivers the entries about its symbols, so code reached by path stays
  covered.
- A stored proof carrying an older form of the name stops verifying: its card is withheld and
  the entry stays, until it is forgotten or the state is emptied rather than migrated.
- A candidate that names an absent or ambiguous symbol refuses the whole Code Memory; a
  whole-file proof remains only where the declaration cannot be analysed.
- **Known limitation.** The plugin matches the arguments the host reports for the executed
  call. Another extension may rewrite those arguments before the call runs -- a Pi `tool_call`
  handler can edit a call's input -- so the text matched is what was executed, never the
  model's original arguments, which the plugin does not read. A qualified name the model
  wrote and an extension rewrote names nothing, and one an extension added names the entry.
  Shell expressions, expansions and changes of directory in the arguments are not
  interpreted either.

## Note (2026-12-13, issue #187 -- not a change of decision)

The granularity this ADR decides -- a symbol proof when a declaration can be resolved, a whole-file
proof where nothing about it can be analysed -- is what the product still does, and it is what the
reference representation A is. Two strictly symbolic representations, B and C, exist beside it as an
offline comparison only (`CodeMemoryDistiller.variant`, `docs/ARCHITECTURE.md#the-representation-variants-a-b-and-c`):
there, a complete read proves a declaration or nothing, a source that names no declaration is
refused (`symbol-needed`) and a declaration no grammar can resolve is refused by its own name
(`symbol-unresolvable`), with no whole-file proof and no `fallback` record anywhere. Nothing selects
B or C in the product, so this decision stands unchanged; adopting one of them would be the explicit
amendment this ADR and the glossary are owed before any such activation. **That adoption is the note
below (#192)**, and the representation A described here is gone: this paragraph is kept as what was
true on 2026-12-13, not as what the product does now.

## Amendment (2026-12-13, issue #192 -- the granularity is now the only one)

**Decision.** A Code Memory is proved on declarations and on nothing else. A complete read is
shown as the declarations it holds, never as the file it observed; a citation proves one of
those declarations or it is refused, by name, and no proof the engine builds is a file's. The
whole-file proof of the Decision above, and the fallback it kept for a declaration that cannot
be analysed, are both retired from what the engine BUILDS. Three refusals state what is missing
instead: `symbol-needed` when a source names no declaration, `symbol-unresolvable` when the
declaration it names cannot be read at all (no grammar for the language, no parser, a file that
does not parse), and the `symbol-absent`/`symbol-ambiguous` pair the Decision already had when
the observed version does not declare that name, or declares it twice.

**Why the fallback goes too.** #187 kept it for what "cannot be analysed", on the reasoning
that nothing about the declaration could then be established either way. Measured over one
declared corpus ([`docs/benchmark/symbolic-variants-188`](../../docs/benchmark/symbolic-variants-188/README.md)),
that fallback turned out to be the one proof the engine could build for a whole class of files
-- an `.html` page, a `Makefile`, a truncated parse -- and it makes the contract of a claim the
observation never showed, on bytes a change anywhere in the file invalidates. It also made the
ledger lie about causes: the 2026-12-07 Code Memory run filed sixteen `stale-proof` entries on a
single-file HTML project, which reads as "the code moved sixteen times" when the truth is that
this proof level never had a chance (#93). A refusal that names the fact is worth more than a
proof that cannot discriminate.

**The switch existed, and is gone.** #188 measured three representations of one folded session
-- A (the native pipeline, whole-file proofs, no recovery lane), B (the same observations,
symbolically presented) and C (B plus the recovery lane) -- on four hosts, offline, from the
same folded state, and compared them against the stock, the digest and the two guard rails. It
existed to decide, not to ship: nothing in the product selected B or C (`digest.VARIANTS`,
`DEFAULT_VARIANT = "A"`, `CodeMemoryDistiller.variant`, `CodeMemoryConfig.variant`, the plugin
setting `TE_KNOWLEDGE_VARIANT` and the `--knowledge-variant` launcher flag were the whole of
it), so both the choice and the code that offered it are removed together. Those are the two
names it was retired with, and the rename that later renamed this mechanism minted no other: a
config file or an environment that still carries the setting is read as the obsolete setting it
is, and no spelling of it anywhere selects a representation again. What is left is the
representation #188's C names, with the recovery lane always on: it is the one that collects the
code a conversation presented through tools no host reader has a shape for, and a product that
is symbols-only without it would gain nothing on three hosts of four.

**What does NOT change.** A stock learned before this amendment still verifies: `proof.verify_file`
and `verify_proof`'s file branch stay, `CONTRACT_FIELDS["file"]` stays, and no state is migrated
or rewritten. What is gone is the ability to BUILD a new file proof, not the ability to read an
old one. `file_proof` itself stays for version identity and for the capture's own bookkeeping,
which records what a result proved at the instant it returned; `symbol_proof`, the matchers, the
Vibe-only gate on the recovery lane and the shape checks of `restore` are untouched. The stock's
own "variant" -- a second entry on other proofs -- is a different mechanism that happens to share
the word, and it is unchanged. (Amended in part by #247/#251 -- see the amendment of 2026-12-17 at
the end: the stocks were cleaned, so the `verify_proof` file branch and `CONTRACT_FIELDS["file"]`
kept above are gone; what stays is only `file_proof`/`verify_file` as the observed-version
identity, never a contract, and a stored proof of the old shape is invalid rather than verified.)

**Consequences.** A file whose language has no grammar in the installed pack cannot be covered by
Code Memory at all: its citations are refused `symbol-unresolvable`, and the entry stays in the
catalogue with no code so the refusal can say what is missing rather than `out-of-digest`. The
`fallback` key disappears from newly built proofs and `no-declaration-proof` from the ledger; a
report that counted either has to re-measure, and the two published ones did.

## Amendment (2026-12-14, issue #203 -- a file name names the file it designates)

**Decision.** The whole-name rule of this ADR now covers a file name as well. A call names a
covered file when the path it writes resolves, against the call's working directory inside the
attested root, to that file: by its full path, by `./base.py` from the file's own directory, or
by its bare name in free text. A name that belongs to a longer path pointing elsewhere names
that other file and nothing of the entry. Reading `django/template/backends/base.py` no longer
makes an entry proved on `django/db/models/base.py` eligible.

**Why.** The rule for symbols was that `obj.parse_token` names a different symbol from
`parse_token`; no equivalent existed for files, so any call writing a common file name matched
every entry carrying that name wherever it lived. On the Django development series
(`docs/benchmark/xarray-window-174/diagnostic-203.md`) two of three admitted cards were
delivered that way -- 909 characters on one task -- while the agent read another `base.py` for
an unrelated mechanism. A wrong delivery of this kind is indistinguishable from a correct one in
the ledger, which is what made it worth fixing rather than measuring again.

**What does NOT change.** A bare file name that sits in free text -- a `grep` pattern, a comment
-- still names its file as a weak signal, so a homonym can still be delivered to a call that
writes no path at all; that remainder is the cost of never parsing a command. The seam still
reads the text of a call and never parses a command, never expands a shell expression and never
follows a preceding `cd`. A path is resolved with the working directory the host reports, and one
that resolves outside the attested root names nothing. Symbol matching, the ranking
(symbol, then full path, then bare name) and the mention records are untouched; `match_strength`
keeps reading a signal by the kind its contract carries.

**Consequence.** The ranking now means what it states: an exact path outranks a bare name
because, of the three, only a bare name can be a coincidence of spelling.

## Amendment (2026-12-15, issue #220 Lot 2 -- an ambiguous name names nothing)

**Decision.** The bare-name signal the #203 amendment kept now has one condition: a bare file
name sitting in free text names its file only when the workspace holds **one** file by that
name. When it holds two -- `django/db/models/base.py` and `django/template/backends/base.py`
for a call writing `base.py` -- the mention names nothing and nothing is delivered on it.

**Why.** The remainder #203 accepted was not a small one: on the same Django series the
homonym still reached calls that wrote no path at all, and a delivery that arrives on the
wrong homonym is, as #203 already said, indistinguishable from a correct one in the ledger.
The maintainer's decision of 15/12/2026 is that an ambiguous mention injects nothing, rather
than being resolved by a heuristic.

**What is not done about it.** No homonym is arbitrated between: the rule depends on the call
and on the tree, never on which of the two files a Code Memory happens to cover, so an entry
on one of them injects no more than entries on both. No shell parsing, no `cd` following and
no ranking heuristic are added to break the tie -- the tie is not broken, the mention is
dropped. `match_strength` is unchanged: the ambiguity rule is a veto on a `FILE_NAME` match,
not a fourth strength, so symbol matching, the ranking (symbol, then full path, then bare
name) and the mention records stand as they were.

**What does NOT change.** Explicit and call-directory-relative paths keep their resolution: a
path the call writes, resolving inside the workspace to one file, still names that file at
`PATH` strength, and a structured `path`/`file_path` naming it still does at `FILE_NAME`. A
bare name the workspace holds once keeps the weak signal it has always had. The remaining
fallbacks are #203's own: the seam never parses a command and never follows a preceding `cd`.

**Consequence.** Under-delivery, not wrong delivery, is now the failure mode of a mention --
and under-delivery is invisible in the ledger, which is why the case is pinned by tests
(`tests/test_code_memory_mention_ambiguity.py`) and why the scan answering "is this name
ambiguous" is bounded and answers "ambiguous" when it cannot see the whole tree.

## Amendment (2026-12-15, issue #220 Lot 4 -- the delivered text writes the qualified name)

**Decision.** The identity this ADR fixes for a contract and for a mention is also the one the
Code Memory's own text writes. The proposer is instructed to name every symbol its `claim` and
its `injection` mention by the qualified form the digest lists for that declaration -- the
container chain, outermost first, as `DatabaseClient.runshell_db`, and the bare name only for a
declaration no container holds -- never a short name that several observed declarations answer
to, and to name the file as well, once, only when two observed files declare the same qualified
name.

**Why.** The value of a card is that the model can find the declarations again. A delivered text
naming `runshell_db` alone leaves the reader to guess which container declares it, and where two
observed files declare one qualified name, the name alone designates two declarations. The
maintainer's decision of 15/12/2026 is that the qualification lives in the text the LLM actually
reads, never in the metadata or the contract alone.

**What is NOT done about it.** No contract, no storage and no trigger change, and the engine
rewrites nothing at delivery: the card is the admitted `injection` verbatim
(`stage.CodeMemory._card_line`). Admission is unchanged, so `sources[].symbol` may still carry the
short form of a name the cited read declares once and is resolved as before; a refusal for a short
name in the prose would be a new admission rule, and it is not this amendment. No module name is
derived from a path -- the file is the disambiguator, not an invented dotted module -- and no path
is repeated per symbol.

**Consequence.** The rule is only as good as the proposer's obedience, and the deterministic tests
that cover it prove transport and instruction, not the quality of a real model's text; the A/B
that would decide that belongs to #132 (`tests/test_code_memory_qualified_symbols.py` pins what
can be pinned today).

## Amendment (2026-12-15, review of #220 Lot 2 -- a root file's name, and a walk that hides)

**Decision.** Two residuals of the Lot 2 amendment are closed. A file at the workspace root has no
path to write -- `base.py` IS its whole name -- so `match_strength` names it by its bare name, the
weakest signal, and it obeys the ambiguity veto exactly as a name in a subdirectory does; a `/` is
what makes a name a path. And the walk takes `os.walk`'s `onerror`: a directory it cannot list now
makes the answer "not certain", which the veto reports as ambiguous, instead of being skipped in
silence.

**Why.** The first was an accident of spelling: asking the path before the name ranked a root file
at `PATH`, and the veto is asked of `FILE_NAME` alone, so `cat base.py` could deliver the root
file's memory while another `base.py` sat in the tree. The second was the one way the answer could
be wrong without anyone noticing -- an unread subtree is where a homonym hides -- and the fail-closed
contract this ADR adopted is only as good as the walk it rests on.

**What is NOT done about it.** No new mechanism: no shell analysis, no index, and no change to the
ranking (symbol, then full path, then bare name) beyond refusing to call a bare name a path.
Explicit and call-directory-relative paths keep the resolution they had, so `./base.py` and
`pkg/base.py` still name their file. An absent or unreadable root is the same error at the first
`scandir`, so it answers "ambiguous" too: the tree a mention is made in is the premise of every
answer it gives.

**Consequence.** Under-delivery grows by exactly one case -- a mention made in a workspace that
cannot be read whole -- and it stays the failure mode, which is the one the ledger cannot see.
`tests/test_code_memory_mention_ambiguity.py` pins both, including the hook-level proof that the
root file's card arrives on a written path and on nothing else.

## Amendment (2026-12-15, review of #220 -- a symbol's name is not its declaration)

**Decision.** A mention of a symbol selects a contract by the `(file, symbol)` pair, read from ONE
proof, and an upstream veto guards the mention itself: a qualified name that two observed files
declare designates neither, so a mention of it delivers nothing unless the call also named one of
those files -- by a path it wrote, or by a bare name the workspace resolves to one file.

**Why.** `CodeMemory.named` compared the symbol alone, so `cache.py::Store.read` and
`database.py::Store.read` -- two contracts, two declarations -- were both eligible for a mention
resolved to either file. The text a call wrote is what says which declaration was meant; the stock
is not, and a stored entry on one homonym is no evidence that the call meant it.

**What is NOT done about it.** No contract change, no storage, no persistent index, no graph and no
new shell analysis: the ambiguity is judged from the nameable signals the stock already lists, plus
the paths the call already wrote. A multisymbol entry stays reachable through any symbol the call
did identify, every proof it holds is still checked before delivery, and the call's other mentions
stand when one is dropped. The limit is stated rather than papered over: a file that declares the
same qualified name but has no entry in this stock is invisible to the veto, so it does not make the
name ambiguous -- a symbol index is what closing that would take, and this ADR does not add one.

**Consequence.** Two declarations of one name stop arriving together, and a bare symbol name alone
stops being a trigger. `tests/test_code_memory_qualified_symbols.py` pins the pair-on-one-proof
rule, the veto, the multisymbol case and the uncarded-homonym limit, at the seam and end to end.

## Amendment (2026-12-16, issue #223 -- the veto's trace, and the scope it measures)

**Decision.** The **Mention Veto** of the review amendment above now leaves a diagnostic trace.
Where a call names a qualified symbol that more than one file the stock knows declares, and names
none of those files, the mention seam hands its caller one record -- the qualified name, the
candidate files the stock knows, and the reason `symbol-ambiguous` -- and `CodeMemoryController`
writes it as a `code_memory_veto` event in the `events.jsonl` the plugin already writes, beside the
`code_memory` line of each delivered card: `name`, `candidates`, `reason`, plus the usual `at`,
`session_id` and `shadow`. It is written where the event's mentions are SETTLED and not where they
are first detected: `on_tool`, the PostToolUse connector, which one hook runs per event -- the one
holding the session's lock, or the one applying the event another hook queued, never both. One
vetoed occurrence is one line: an event whose mentions are searched again, by a fold committed
between the detection and the selection or by the second controller a queued event is replayed
through, adds no second one; and none is written for a mention with one candidate or a mention the
call resolved by naming a file. The seam itself still writes nothing: the caller owns the log.

**What it costs.** A veto is traced where a mention is settled for delivery, so an event no
PostToolUse connector settles writes none: a subagent's call and a failed call, both of which the
live controller stops before the connector, leave no `code_memory_veto` line. That is the right
trade and not a lost measurement -- those events deliver no card at all, so the veto refused
nothing there -- but it is a scope, and it is stated here rather than left to be discovered.

**Why.** The veto was the one answer Code Memory gave without saying so: a call that named a symbol
and received nothing looked exactly like a call that named nothing, so the limit that amendment
named could not be counted in real use. Counting is what would decide whether it is worth another
arbitration, and the maintainer's decision of 16/12/2026 asks for the trace on one occurrence
already, not on a repetition.

**The scope of the diagnostic.** The veto compares a name against the declarations the stock knows
-- one per injectable card -- so the trace measures the ambiguities that were actually detected, not
their real exhaustive frequency. A file that declares the same qualified name with no entry in the
stock is invisible to the veto: the name looks unique, the card of the covered declaration is
delivered, and no line is written. That is the limit the previous amendment named, this one keeps it,
and a case the veto cannot see is not reported as one it detected. The trace is a diagnostic of the
mechanism's own answer, never a measurement of the repository.

**What is NOT done about it.** No index, no storage, no counter, no extra walk of the repository and
no model call: the records come from the signals the stock already lists and the paths the call
already wrote, and they go to the log the hook already writes. No card and no context changes --
the contract check before delivery is the one it was, the delivered text is still the proposer's
verbatim -- so the LLM reads exactly what it read before. And nothing is traced for an unambiguous
mention: the trace is of vetoes, not a systematic log of mentions.

**Consequence.** A veto's frequency can be read off `events.jsonl` without a counter, and it reads at
most the ambiguities the stock can show -- under-delivery stays invisible where an uncarded homonym
exists. A trace the log refuses costs no card, since the mentions do not depend on it; the
failure is recorded in `errors.log`, as every step that fails open is, rather than swallowed.
`tests/test_code_memory_qualified_symbols.py` pins the record at the seam and end to end, its absence
for a resolved mention and for a single candidate, the one line a re-detection after a fold leaves,
the one line a queued event leaves once another hook applies it, and the fail-open write.

## Amendment (2026-12-17, issue #228 -- a subagent's call is settled like any other)

**Decision.** A subagent's `PostToolUse` is settled by the same connector as the session's own:
the live controller no longer stops it before `on_tool`. It draws on the allowance of the session
id its host gives it -- its own where a subagent is given a session of its own (Vibe opens one per
child), the parent's where the two share one -- and the loop guard stays out of it, because the
guard's turn state is keyed by session and a child's call would close a turn the parent never
ended.

**What it costs.** The scope the #223 amendment above stated is superseded: a subagent's call does
deliver a card, so an ambiguous mention on it is a real refusal and leaves its
`code_memory_veto` line. Only a failed call still stops before the connector, and traces nothing.
`tests/test_code_memory_qualified_symbols.py::test_a_subagents_call_traces_the_veto_it_could_not_resolve`
pins that line; `tests/test_live_hooks.py::test_with_code_memory_on_a_subagents_stuck_calls_still_reach_no_guard`
pins the guard's exclusion, which is the part of the old silence that stays a decision.

**Why.** A subagent reads the repository for real, and its reads were already captured and folded
into the stock; refusing it delivery kept the mechanism silent exactly where half the reading
happens. The parent's behaviour is unchanged: the same contract check, the same ranking, the same
delivered text, the same veto, and its own counters untouched.

## Amendment (2026-12-17, issues #247/#251 -- one contract of six fields, no file branch left)

**Decision.** This amendment supersedes the #192 amendment's "What does NOT change" paragraph
insofar as it kept `verify_proof`'s file branch and `CONTRACT_FIELDS["file"]` for old stock. The
premise changed: #247 records that the workstation stocks were cleaned, so no migration or
compatibility scenario remains. A contract proof now carries exactly six fields -- `path`,
`symbol`, `language`, `grammar_version`, `runtime_version`, `sha256` -- and names one declaration
of the observed version under the qualified name this ADR fixes; there is no `kind` discriminant
and no second contract shape. `verify_proof` validates exactly that shape -- a field missing,
extra or malformed invalidates the whole contract, failing closed without raising -- and rebuilds
the named declaration from the current bytes; `CONTRACT_FIELDS` is the single six-field tuple;
comparison keys a well-formed proof as those six fields and any invalid proof under a marker no
valid key takes, so an invalid proof never compares equal to a valid one, in verification and in
comparison alike.

**What stays, and is not a contract.** `file_proof` and `verify_file` remain as the
observed-version identity -- the path and hash of the bytes a read returned -- which observation
records, consolidation and the capture's own bookkeeping keep beside the contract; they were
never contract verification, and the #192 sentence that grouped them with the contract's file
branch is superseded. A path mention still names a file and proves nothing; the mention tuples'
own `kind`, the detector marker `{"kind": "proof"}`, the full/partial-read rules, capture, and
the duplicate, revision and variant rules are unchanged.

**What an old-shape stored proof is now.** Not a verified legacy contract but an invalid one: the
entry stays in the stock, masked from delivery and from the proposer's catalogue, and the CLI's
verdict is `proof=invalid`. No migration and no compatibility reader exists or is planned.

**Measurement provenance.** The #130 and #188 published reports keep their bytes: their
`proof_kind`/`resolved[].kind` labels are now derived from contract shape in the replay scripts
rather than read from a discriminant the contract no longer carries, and
`docs/benchmark/symbolic-variants-188/inventory.md` remains the pre-#247 census, not regenerated.
This note lives here and in the #251 handoff notes, never in the frozen artifacts.
