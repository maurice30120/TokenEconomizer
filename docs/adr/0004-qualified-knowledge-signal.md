# A Knowledge symbol is named by its containers, not by its leaf

## Status

Accepted and implemented. A symbol contract carries the container qualification when its
declaration has a container. The injection gate and the `files_named` record share the
whole-name matching rule below on all three hosts. ADR 0002 keeps its rule unchanged:
Knowledge still reaches the agent only after a tool call that names it, and only on a host
verified to put context after the tool's result. This record settles what a name has to be,
never when Knowledge is given.

## Context

A Knowledge covering one declaration used to be signalled by the declaration's bare name --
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
file proof, and the rules of a partial read are unchanged.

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
  in the plugin ships a command that rewrites or purges Knowledge, and the next folds learn
  again under the qualified names.
- **Keeping the whole-file fallback for a symbol that does not resolve.** Rejected: a file
  proof looked safer, since any change to the file invalidates it, and it in fact admitted a
  claim about a declaration the observation never showed -- a hallucinated or homonymous
  name -- while the contract looked valid. The fallback now covers only what cannot be
  analysed, where nothing about the declaration could be established either way.

## Consequences

- A card about a declaration arrives on a call that writes its qualified name, and no longer
  on a call that writes a common word, or a command another extension rewrote.
- Naming the file still delivers the entries about its symbols, so code reached by path stays
  covered.
- A stored proof carrying an older form of the name stops verifying: its card is withheld and
  the entry stays, until it is forgotten or the state is emptied rather than migrated.
- A candidate that names an absent or ambiguous symbol refuses the whole Knowledge; a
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
offline comparison only (`KnowledgeDistiller.variant`, `docs/ARCHITECTURE.md#the-representation-variants-a-b-and-c`):
there, a complete read proves a declaration or nothing, a source that names no declaration is
refused (`symbol-needed`) and a declaration no grammar can resolve is refused by its own name
(`symbol-unresolvable`), with no whole-file proof and no `fallback` record anywhere. Nothing selects
B or C in the product, so this decision stands unchanged; adopting one of them would be the explicit
amendment this ADR and the glossary are owed before any such activation.
