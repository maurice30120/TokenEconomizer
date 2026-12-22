# File-backed Code Memory

For the Code Memory entries produced while developing this repository, see the
[dated inventory](../../docs/CODE_MEMORY_INVENTORY.md).

Symbols are the only representation (#192): a complete read is shown, cited and proved as the
declarations it holds, and there is no file fallback left to select. [The #188
measurement](../../docs/benchmark/symbolic-variants-188/README.md) compares that representation with
the two that were removed -- prompt size, what each citation proves, admissions with a fake proposer,
per-host limits and the CPU, memory and storage of preparing a digest -- and [its removal
inventory](../../docs/benchmark/symbolic-variants-188/inventory.md) names every branch, fallback and
test that became dead, with the order the removal followed. Both stay reproducible off-line with
`experiments/scripts/replay_symbolic_variants.py`, in or out of the container that has no network.
The published reports keep their bytes: since #247 their `proof_kind`/`resolved` kind labels are
derived from contract shape in the replay scripts rather than read from a discriminant the
contract no longer carries, and the inventory remains the pre-#247 census, not regenerated.

Code Memory is experimental and off by default. Set `code_memory=on` with `te config set`
or `TE_CODE_MEMORY=on` to enable it independently of the native mechanisms. It currently
accepts:

- Claude Code `Read` results with complete-file metadata and matching model-visible content, or
  a read of a window that the PostToolUse hook captured when it returned: `startLine`/`numLines`
  state the range, `tool_response.file.content` is the tool's own record of the bytes, and the
  fold requires both to be the captured ones;
- Pi `read` results on the active session branch. A complete file read must carry no
  truncation details or notices; a read of part of a file (`offset` and/or `limit`) counts only
  when the PostToolUse hook validated the logged result against the file's bytes immediately
  after the read returned -- body plus footer -- and computed the proofs of the observed window
  then. The fold accepts it only when the logged result still carries its capture's fingerprint
  and range. An edit inside the read's window between the read and the capture fails closed; an
  edit outside that window is caught only when it changes the line count the footer declares.
  This adapter was checked against the locally installed Pi 1.2.0, and the
  result formats against Pi 1.6.0;
- Copilot `view` file results from session format version 1.0.105: a whole-file read must carry
  no range and no avoided large output, with telemetry confirming that the whole result reached
  the model, while a `view_range` read counts only through the PostToolUse capture taken when it
  returned -- the range is recomputed from the returned text, which is the only count Copilot
  gives. Files at or above 20 KiB and sessions without the required telemetry are rejected
  conservatively;
- Vibe 3.2.1 `file_system.read_file` results: a read whose structured result says it covered the
  file keeps the observed-version identity on the observation record (`file_proof`: the path and
  hash of the bytes returned), which is never a contract proof, and one that returned a window
  counts only through its capture, whose range is pinned by the file's bytes -- `offset` is
  zero-based there, and `total_lines`, `next_offset` and `was_truncated` are not trusted for it;
- a Vibe 3.2.1 result of a tool no reader has a shape for -- a shell's `stdout`, another agent's
  viewer -- counts only through its capture too, taken when it returned: the text it showed is
  located in a file a path-like token names, as that file stands at that instant, and the capture
  keeps the window and, for every declaration the window crosses, the range it occupies and the
  proof over its own tokens. A text that locates nowhere, in more than one file, outside every
  attested root or in a file whose declarations cannot be proved is kept as its named reason
  (`text-not-in-file`, `ambiguous-declaration`, `unattested-path`, `unsupported-language`,
  `unparsed-file`, `no-declaration`, `outside-declaration`, `no-path-hint`). The capture costs at
  most 32 hinted paths, each read whole only up to 8 MiB, and one Tree-sitter pass on the file the
  text really is a window of.

Failed, lossy, transformed and unverifiable reads are ignored, as is a partial read whose
capture is missing or no longer agrees with its transcript. Captures are kept per session
(at most 12 captures and 8 MiB of metadata, expiring after 7 days) and removed after the session
is folded: each holds only metadata -- the call, the path, the file version, the observed
range, the result's fingerprint and the proofs computed at read time -- never a copy of the
file. They live under `code_memory_captures/<session>-<digest>/` in the store as one
`index.json`; captures written by the earlier whole-file layout are ignored cleanly. Treat
that name and layout as a compatibility surface. The reasons a presented result proved nothing
are kept in the same document, under `refusals`, bounded separately at 128 per session: a refusal is a
diagnostic and a capture is evidence, so a session that printed a lot of text no file holds still
keeps the window that located. Several partial reads of one file add up only
when they were captured on the same version of the file; after a change in between, the later
read stands alone. The captured file itself is never stored in
the observation or in the persisted Code Memory state, where only the excerpt the model received
appears.

Four hosts have a measured read-time lane: Pi, Vibe 3.2.1's unified `file_system.read_file`,
Claude Code 2.1.104's `Read`, and Copilot CLI 1.0.119's `view`. Each adapts its own payload
shape into one rule -- a capture proves a read only when the stored range and the stored result
fingerprint still agree with what the transcript says the tool returned -- and no host's
adaptation loosens another's. What remains unsupported is named in
`docs/PLUGIN.md` §5: Vibe's classic 1-based `read_file`, Copilot versions outside the reader's
1.0.105 pin, and Claude Code reads of files large enough to be truncated (never measured). The Pi and
Copilot test fixtures are sanitized local sessions recorded with a simulated model provider;
their file paths and Pi system prompt were replaced, while the tool calls and results were
retained.

What the proposer reads is a digest of **sessions**: one unit per finished session, taken from
the eight newest sessions by the emission time of their newest real user message across every
session folded so far, so a session folded late with older messages lands where its times put it
and the requests of one session are one unit. A session that read nothing still takes its slot;
an injected message (Pi's extension sends its steering that way) and a `system` message open
none. Inside the session, every real user message opens a **work sequence**, which keeps its own
message bounded to 2 000 characters and the reads that followed it up to the next message, so the
proposer still sees what each request asked for and which reads answered it. A sequence that
retained nothing is still shown, with its message and no ref. Refs keep the
`session/sequence.rank` form, the rank counted inside the sequence the read belongs to, and they
are ordered by sequence and then by rank.

A session keeps what all its sequences read -- the code as the read returned it, in read order --
up to 16 000 characters; the first observation that would push it past that ends its retention
for the rest of the session, whichever sequence it stands in, and every session has its own
budget. Only the observations are charged: the messages stay with their sequences, and in the
prompt, as context, outside the cap. One budget per session is the accepted trade-off: a session
with five requests retains less code than five per-request budgets did. Reads are consolidated
before that budget applies: two reads are the same code when the whole-file version they observed
is the same, so a repeated read is charged and shown once. A stored window that cannot be read as
the current shape is dropped rather than converted: a window written by the per-prompt digest
(`sequences` in the state file) starts empty once, and so does a per-session entry that kept bare
`messages` instead of its work sequences; the next fold refills it.

Test code is never an observation (spec #220). A read of a test file is dropped as the session
is folded, before anything is retained: it is in no work sequence's refs, it is charged none of
the 16 000 characters, and the proposer never reads it. The rule is the path, so a declaration
inside a test file goes with its file -- a symbol never leaves the file it was read in -- and it
is component-based rather than a substring test, so `attestation.py`, `latest.py`, `contest/` and
`testament.py` stay production code. `tokeneconomizer/code_memory/testcode.py` is that one rule
(directory components `test`, `tests`, `testing`, `spec`, `specs`, `__tests__`; a `test_*`
basename; a `_test` or `_tests` stem in any extension; a `.test.` or `.spec.` infix; the bare
names `tests.py`, `test.py` and `conftest.py`), and it has no option, no re-activation parameter
and no weighting. A session that read no test code keeps exactly the units, the refs and the
charge it always did. A stored entry whose target is test code -- one of its proofs, since an
entry is delivered as one card and its stored text may name that symbol -- is kept in the stock,
unedited, and offered nowhere: it names no signal, so no call can match it, and it is not in the
proposer's catalogue either, so no proposal can revive it. The agent still reads and edits tests
freely; it is the memory that is silent about them. What the exclusion took is reported rather
than derived: a fold that measures itself records `excluded_test_reads` and
`excluded_test_chars` beside the counts it already reported (`digest.session_unit`'s
`measures`), because no retained unit can account for a read that is not one. The exclusion
has not been checked against a recorded session, and cannot be here: the only recorded series
in this tree admitted no Code Memory entry at all over its 21 tasks, so its coverage is the
declared fixtures of `tests/test_code_memory_test_code.py`.

A session also keeps what the agent itself wrote: the visible `text` blocks of its assistant
messages, attached to the reads of the call series they followed. A reply's text joins the
series whose results are already there, and then that reply's own tool calls close the series --
so the text Pi writes beside the next call still belongs to the reads before it, which is how a
Pi session becomes readable at all, and a comment written after that next series returned
attaches to nothing. A series that returned no read owns nothing, and a user message ends the
window: nothing attaches backwards across it. A comment costs its text in the same 16 000
characters as the code it is about, so a comment that does not fit ends the session's retention
together with the read it was attached to, and a comment about a read the budget dropped is
neither shown nor citable. Identical comments are one entry,
oldest first, keeping their occurrences, the refs they are about and their provenance
(session, work sequence, position). They cost neither a model call nor a tool call: they come
from the transcript the fold already reads. Pi assistant messages, Claude Code assistant
`text` blocks and the visible `content` of a Copilot `assistant.message` are the sources, and
none is invented: no reasoning block, no tool result and no injected text ever becomes a
comment.

The proposer reads a catalogue of that retained code, one entry per path and compatible
version, in first-appearance order: an entry lists every `ref` that hit it, in read order,
with the work sequence, session and read each ref names, and how many reads and sessions it
stands for.
Ranges of one version merge when they overlap, a complete read subsumes the
partial reads of that version, and fragments that do not touch stay separate `fragments` of
the entry, each with its own lines, its crossed declarations and its refs. Another version is
another entry, even when a line shift leaves a declaration's own fingerprint identical: the
whole-file version, never the symbol hash, is what says two reads saw the same code. A partial
entry answers only for the declarations its lines crossed, so no entry becomes citable for
code it did not keep, and a partial read that crossed no declaration is neither shown nor
citable.

The prompt also shows the counts of reads and sessions. Those counts are
signals only -- never evidence: how often code was read says nothing about a functional
relation, recurrence is not proof, and no code path admits a proposal from one.

What the prompt asks the proposer for is a **Code Memory Relation**: a durable mechanism that
explains how code symbols interact. Each candidate names the symbols involved, says which way
the interaction goes -- which one calls, supplies, guards or is changed by the other -- and
what behaviour results. A summary of a file, of a request or of what an agent did is not a
mechanism and is out of scope. The citation rule follows from the relation: a relation between
symbols in different files cites at least one Digest Ref for each file involved, while a
relation inside one file needs one ref, as long as that read covers the whole interaction. When
the retained observations do not establish an interaction, the proposer is told to return an
empty `facts` list, and that is an accepted answer.

The symbols that text names are named by their qualified identity (spec #220). The catalogue
already lists each declaration under the name a contract carries -- the container chain,
outermost first, `DatabaseClient.runshell_db`, and the bare name only for a declaration no
container holds -- so the prompt asks for exactly that form in `claim` and `injection`, never a
short name that several observed declarations answer to, and for the file as well, once, only
when two observed files declare the same qualified name. Nothing is invented: no module name is
derived from a path, and no path is repeated per symbol. The card is the admitted `injection`
verbatim (`stage.CodeMemory._card_line`), so the qualification reaches the model in the text it
reads rather than in the metadata alone, and the engine rewrites nothing at delivery.

The proposer is asked to put the deciding condition and its effect first and leave
incidental callers out, while retaining every necessary source. When a card has two
distinct symbol names on two declaration proofs and mentions both, selection can append
a note outside the quoted text. It names only that pair and reports the fingerprint
matches at delivery. The relation is a model inference. A match does not establish that
the model saw the entire declaration, understood the code correctly or accounted for
dependencies outside those proofs. The note encourages reuse unless details are missing,
code changes or evidence conflicts. Notes use space left after selecting cards and count
toward the conversation allowance.

The agent's comments are shown next to the refs they are about, labelled untrusted data, and
the contract tells the proposer to keep a finding (what the retained code shows), a hypothesis
(what the agent guessed) and a future requirement (what a request or a note expects and the
code does not do yet) apart: a comment, or a spec that is not implemented, never establishes a
Code Memory on its own, because only the retained code observations are proof.

A Code Memory proposal names what it observed in `sources`, one or more
`{ref, symbol?}` entries, and the engine resolves each ref against the retained digest and
computes the proofs itself, so the proposal never carries one. Several refs may support one
mechanism, but one complete read -- or one symbol a partial read crossed -- is enough. The
citation rule above is the prompt's; admission keeps its own rules unchanged and proves what
the claim names, so a relation that names a file it never cited is refused as an uncovered
file. The prompt also carries the catalogue of the Code Memory already stored -- each entry's
identity and description -- so a proposer can revise one instead of restating it under a new id.
That catalogue lists every entry the current checkout's code still proves, with no injection
allowance applied: it is not cut to the cards or the tokens one delivery may carry. An entry this
checkout cannot prove is masked from it, exactly as it is masked from delivery, and stays in the
stock. The proposer runs on the existing micro-skills proposal cadence, but not on the native
grounding gate: the proofs are the evidence, so a Code Memory is admitted and injectable in the
same cycle, with no
second session and no confirmation count. When the native proposer is active and at least one
observation is retained, one model call proposes up to four native Facts and up to four
Code Memory candidates, each kind keeping its own limit: the whole response is parsed and
classified first, then each kind submits its first four eligible candidates, and an admission
refusal still uses its place. A native Fact whose id was already forgotten is dropped before
the native limit, so it uses no native place. The fold ledger records, for each kind under
`injection.shared_proposals`, how many candidates were submitted (`proposed`), how many were
admitted (`admitted`), and how many eligible ones that kind's limit refused
(`dropped_by_cap`); the Code Memory row also counts how many candidates admission refused and why
(`rejected`, a mapping from reason to count, present on that row alone, and `{}` when nothing was
refused). The row of a fold that proposed without the native call records the same `rejected`
counts. Lines written before these counts carry none and stay readable. That one call has one
cost and is charged once, on the native overhead ledger, using the same rule as the native
proposer: the usage the runner reports, else an estimate (the prompt at 1x, the reply at 5x). A
CLI that reports no usage is not free. There is no per-kind breakdown of that cost.
Verification is local. A session is folded once, so messages a resumed session appends never
re-enter the digest.

## Novelty proposer policy (#274)

When Code Memory is enabled, `code_memory_novelty` is **on by default for the #274 trials**. Set
`code_memory_novelty=off` with `te config set` or `TE_CODE_MEMORY_NOVELTY=off` to restore the
unfiltered proposer digest immediately. The flag changes only the fold's proposer view: proof
verification, admission, card selection, and the native Fact cadence keep their existing rules.
History can remain stored while the flag is off; it is not applied until the flag is on again.
`te status` shows the configured and active policy, history size, pending retries, and last
proposer failure.

A response with a `facts` list is usable, including an empty list; `extractors` is optional but
must be a list when present. A usable response records what was presented. Malformed JSON, a
missing or wrongly-typed `facts` list, or a transport failure is a technical failure: it does not
record the presentation and schedules at most two bounded retries while the native cycle
continues. A novelty decline also counts as the Code Memory tick, so switching between shared and
solo proposers does not re-arm cadence early.

Presentation history is bounded by the experimental 90-day / 10 000-fingerprint parameters and is
erased by reset-learning. It is shared by one logical repository and host, but suppression is
consulted only where the proof verifies in the **current consulting checkout**. New declarations,
versions, file context, first joint studies, and new comments can justify re-presentation. A
bounded review also makes a previously presented declaration eligible once per calendar day so a
late distinct mechanism on the same proofs remains discoverable; this is an opportunity, not a
guarantee, and it can increase proposer calls. No token saving or cost parity is promised. See
[ADR-0009](../../docs/adr/0009-novelty-presentation-review.md).

## One repository, one stock

The stock is the logical repository's, not a checkout's. A stage is filed under the repository's
native identity (`plugin.paths.repo_identity`): the normalized `origin` remote when the checkout
has one -- one stock for every clone, linked worktree and re-clone of that repository -- else the
real path of its main checkout, else the directory the session runs in. Nothing is keyed on a
folder name, a branch or a session's own path, and each host keeps its own state beside the
others, so a distinct repository and a distinct host stay isolated by the rules the plugin
already has. The path is built in one place (`code_memory/paths.py`), so the fold that writes it,
the CLI that inspects it and the frames that read it cannot disagree.

A Code Memory learned in one checkout is therefore found from the other checkouts of the repository
and re-validated against the code really present in the one that would deliver it: the entry is
given where every proof verifies there, and nowhere else. Divergent code masks a card in the
checkout that diverged and only there -- it is neither injected, nor retired, nor erased, and it
comes back as soon as that code matches the observed version again, with no fold and no manual
action in between. A card learned in another worktree is masked, not lost.

The stock is fresh, and the file name is a compatibility surface for its own shape only. Before
the stock was shared, every checkout was filed under its own real path
(`code_memory_state/<repo label>--<path digest>.json`); those files keep their name and stay exactly
where they are -- no version of this one reads, migrates, converts or deletes them, and no key it
derives for a repository can equal theirs. A repository that learned under the earlier layout
starts an empty shared stock and learns again from its next sessions.

`te code-memory` is Code Memory's own command: it lists the entry's identity, revision, lifecycle,
proof status in the checkout it runs in, source session and path -- and the checkout a source was
read in, when it is not this one -- and the lines a partial read actually returned, including
forgotten records; it reads the repository's stock from whichever checkout it runs in, works with
`code-memory` on or off, and creates nothing when there is none. Use `te code-memory forget ID` to
suppress one and `te code-memory unforget ID` to restore its saved lifecycle; injection still
requires a valid proof and an unretired lifecycle. The A, B and C measurement is an experiment
now, not a product command: it lives in `experiments/code_memory_variants.py` and is reproduced by
`experiments/scripts/replay_symbolic_variants.py`. `te microskills` shows the native Facts alone,
and `te status` keeps the summary line of both mechanisms.

A shared stock keeps the versions of one mechanism side by side, because an entry can be valid
in a checkout this one is not. A revision is a revision of the *same* contract: a candidate
proposed on the same proofs -- whatever order it cites them in -- revises the entry under its
identity, and replaces its claim, injection and detector at once. A candidate proposed on other
proofs is another version of the mechanism, not a revision of this one, so it becomes a
**variant**: a new identity of its own, at its first revision, standing on its own proofs, while
the entry it varies is left exactly as it was -- another checkout may still verify it. Each is
delivered where its own code holds, and neither is ever merged into the other or erased by it.

Contracts are compared deterministically and over the contract alone: the six fields a proof
carries -- `path`, `symbol`, `language`, `grammar_version`, `runtime_version`, `sha256` -- and
never the order the sources were cited in, nor the sessions and the checkout they were read in,
which are provenance recorded beside the proof. There is one contract shape, so two proofs of the
same declaration are the same contract wherever they were read, and an invalid proof never
compares equal to a valid one. Two entries making the same description --
the case of a claim and the spaces around it say nothing -- on an equivalent contract are one
mechanism on one version, and the second is refused as an exact duplicate (`duplicate`) wherever
in the stock it already stands. The same description on other proofs may exist as a variant, and
two distinct mechanisms may stand on the same proofs. Neither comparison infers meaning and
neither calls a model.

## When Code Memory is injected

Enable Code Memory with `te config set code_memory=on`. Code Memory is given after one thing only: a
tool call that names a covered file or symbol, on a host verified to put that context after the
tool's result (Claude Code, Copilot, Pi). No host receives Code Memory at session start, on
resume or after a prompt. Hermes and Droid get no Code Memory until they have a post-tool channel;
`code_memory=off` disables it everywhere. Settings are read on each hook.

What a session start does say, with Code Memory on, is how much this repository holds: one notice
line with the active count, and the terminal command that lists the entries (`te --host <agent>
code-memory` has no slash command or Codex skill). It is a pointer, not Code Memory given to the
model: no entry text reaches the context there, no token is spent, and the line is repeated only
when the count changes. An empty stock says nothing.

A Code Memory card is the injection line the proposer wrote: one sentence about the mechanism.
The engine keeps the sources and their proofs out of the injected text.

Code Memory has a total budget for the conversation context: `code_memory_max_cards` (default 4)
and `code_memory_max_tokens` (default 300 estimated tokens). Both belong to Code Memory alone: the
native block is capped separately by `microskills_max_facts` and `microskills_max_tokens`. A
map must fit in full.

An already delivered card consumes its allowance only once while it remains in context, and an
entry is never given twice in a conversation. A clear, or a Pi compaction that drops a card,
frees its capacity; Pi compaction keeps the steer messages still in the retained history.

### The trigger: a tool call that names a file or a symbol

The call that carries Code Memory is one naming a Code Memory Signal: a covered file by its path or
its bare file name, or a symbol as a whole identifier in the form its contract carries -- the
qualified one, so `Store.read` matches and neither `read` nor `Store` alone does. Whatever the
tool — a shell `grep`, `sed` or `cat` naming the file, an edit or a write naming it,
a host tool with its own name for reading, or the file-reading tools themselves (`Read`, `read`,
`view`). It runs on `PostToolUse`, with `code_memory=on`, also when the loop guard is off, and only
on a host verified to put that context after the tool's result (`tool_context`: Claude Code,
Copilot, Pi). A host not verified gets nothing.

Structured paths and explicit paths in a command resolve against the call's working
directory inside the workspace. For example, `./base.py` in `db` can name
`db/base.py` only. An unqualified filename in free text remains a weak signal, on one
condition: it names a file only when the workspace holds a single file by that name. When
it holds two (`base.py` for `django/db/models/base.py` and for
`django/template/backends/base.py`), the mention names nothing — no homonym is arbitrated
between, and an entry on just one of them changes nothing. The matcher does not execute shell
expansions or follow a preceding `cd`.

Two failures answer the same way, and neither is logged. A tree the walk cannot cross or
decode, and a tree larger than the walk's cap, both make the question undecidable, which is
reported as ambiguous: the mention names nothing rather than a guess, and the call's other
mentions still stand. That is a **fail-closed** answer, not the hook's fail-open one, and it
leaves no trace: `errors.log` is written by `tokeneconomizer/plugin/`, a package the
mechanisms never import (`tests/test_plugin_package.py` pins that), and no other logging seam
exists for them. `CLAUDE.md`'s pairing of a hook's `{}` with a line in `errors.log` covers an
exception at the hook's own boundary (`plugin/hook.py`), which this code never reaches; so a
mention dropped here is visible only as the card that did not arrive. Closing that gap means a
logging seam the mechanisms may use, and none exists yet. The mention veto is the one drop that
does leave a line, and it is not this seam's doing: the caller takes the records `named_files`
hands it and writes them to `events.jsonl` itself, which is why `mentions.py` writes nothing still.

What a mention makes eligible follows what it names, and an entry whose target is test code
names nothing (#220), so no call at all makes it eligible.
A file named by its path, or by its bare
name when that name designates one file, makes every entry covering that file eligible,
including the entries about its symbols. A symbol named as a whole identifier makes only the
entries covering that symbol eligible. A dot between two identifiers joins them into one name,
so the whole dotted chain has to be written:
`Store.read` matches, while `Outer.Store.read`, `Store.read.more` and `obj.parse_token` name
other symbols. Punctuation delimits the name, so `...Store.read`, `Store.read.`,
`"Store.read"` and `Store.read()` all name `Store.read`. The path a symbol was inferred in is
never a file mention, so a search for `parse_token` does not bring the Code Memory of the file's
other symbols.

A mention is a Code Memory Signal found in the call's text, never a parsed command: an `ls` naming
a covered file and a `cat > file` writing over one name it too, and a search that shows three
lines of a file names as much as a full read; the Contract check at injection time, not the
trigger, covers the stale card that can follow.

When a call names several signals, the strongest mention comes first (a symbol as a whole
identifier, then a file by its full path, then a file by its bare name); equal mentions are
ordered by firing rate, highest first, then registration order. All of them share the one
conversation allowance, and cards covering several files are given at most once. A failed call,
a shadow run and a replayed (queued) hook inject nothing. A subagent's call injects like any
other (#228), drawing on the allowance its own session id names: its own where the host gives a
subagent a session of its own (Vibe), the parent's where the two share one.

**The tool trigger cannot save its own call.** It injects only after the tool result
(`when: "after_call"`), so the Code Memory it gives arrives after the call that named it. The
session state remembers the files the session named (`files_named`, emptied with
`code_memory_given`), so the log says when the file had been named earlier in the session
(`read_before`): then the Code Memory came too late for that call as well. The files are
remembered whenever the host reports the call, also where it cannot inject after one. A
structured path outside the workspace is ignored. Simple explicit absolute and relative paths
in call text outside the workspace are masked before matching; shell expressions, expansions,
and changes of directory are not interpreted, so a mention of an ambiguous bare name names
nothing rather than being guessed at. A card
already given in the session is not given again, and the conversation's card and token budget
is the only cap.

#### Verified hosts: hook before the tool call (probe, 2026-11-24)

Each host ran a scripted OpenAI-compatible endpoint on localhost that read two files, in an
isolated config directory (`COPILOT_HOME`, `PI_CODING_AGENT_DIR`), with a throwaway hook or
extension that emitted a canary string; the requests the model would have received were
recorded, so no real model was involved.

| Host | Accepts context before the call | Tool denied | Seen before the result | Prefix of the next request |
|---|---|---|---|---|
| Copilot CLI 1.0.114 (`PreToolUse`, top-level or `hookSpecificOutput` `additionalContext`) | yes | no | **no**: a user message *after* the tool result ("Additional context from preToolUse hook") | unchanged |
| Pi 1.6.0 (`tool_call`) | **no**: it can only block or edit the input; a message sent from it (`sendMessage`, steer) lands after the result | no | **no** | unchanged |

Result: neither host can inject before the read, so no pre-read injection exists; both deliver
after the tool result, as the next table shows.

#### Verified hosts: context after the tool call (`PostToolUse`)

| Host | Delivery | Placement | Prefix of the next request |
|---|---|---|---|
| Copilot CLI 1.0.114 | top-level `additionalContext` | appended to the tool result ("Additional guidance from postToolUse hooks") | unchanged, system prompt and tools identical |
| Pi 1.6.0 | the extension's steering message (`additionalContext` of the answer) | a user message after the result | unchanged |
| Claude Code | `hookSpecificOutput.additionalContext`, followed in the same turn (`docs/PLUGIN.md`, earlier verification) | after the result | not re-probed here; context goes to the end of the conversation |

Not verified for this trigger, so nothing is injected: Codex (it reads through the shell, with no
file-reading tool), Cursor, Antigravity, Grok, Droid, opencode, Hermes. On Copilot the delivery is
also the display: the block of that row is what the CLI user reads ("What the person sees" above).

Each Code Memory actually injected is logged, one line per Code Memory, in the repository's
`events.jsonl` (the log of the native `inject` events) as `kind: "code_memory"` with
`code_memory_id`, `signal` (the symbol or file the call named), `trigger` (`"tool"`), plus the
usual `at`, `session_id` and `shadow`. It adds `tool`, `tool_use_id` when supplied by the host,
`when` (`"after_call"`: the block lands after the tool result, too late to credit that call) and
`read_before` (one of the Code Memory's own files had been named earlier in the session). It does
not record or classify the command; `bash` alone cannot distinguish a read from a search.
Forgotten, stale-proof or budget-dropped Code Memory never appears, and a call that delivers no
Code Memory leaves no such line. New session ledger records
include `code_memory.injected_cards` (unique card IDs) and `code_memory.injected_tokens` (estimated
tokens delivered across injection blocks, including repeated delivery after context resets).
These are not optimizer costs or a measure of tokens saved. Older records do not have these
fields; use `events.jsonl` for their injection details and `te code-memory` for stored Code Memory.

The mention veto is logged too, and it is the one trace written without a delivery. A call may
name a qualified symbol that more than one file the stock knows declares, and name none of those
files; that mention is given nothing, and leaves one line per vetoed mention in the same
`events.jsonl` as `kind: "code_memory_veto"` with `name` (the qualified name), `candidates` (the
files the stock knows that declare it) and `reason` (`"symbol-ambiguous"`), plus the usual `at`,
`session_id` and `shadow`. It is written where the event's mentions are settled, not where they
are first detected: `CodeMemoryController.on_tool`, which one hook runs per event -- the one that
holds the session's lock, or the one applying what another hook queued -- so a call detected once
by the hook that queued it and once by the hook that applied it leaves one line and not two. An
event no such connector settles writes none: a failed call stops before it, and delivers no card
the veto could have refused. A subagent's call is such an event in its own right (#228), so a
mention it cannot resolve leaves its line too. The line changes no card, adds nothing to the
context and costs no model call. One occurrence is one line, however many times the event's
mentions are searched; a mention with a single candidate, or one the call resolved by naming a
file, records nothing. The stock is all it is compared against, so these lines count the
ambiguities detected, not the ones that exist: a file that declares the same name with no entry in
the stock is invisible here and is not reported as detected. A trace the log cannot take costs no
card, and lands in `errors.log` instead.

`te status` reports Code Memory next to micro-skills, with the same shape:
`N Code Memory entry(s) injected after a tool call (M sessions learned from)`, plus `, +K from
earlier history` for sessions imported from the agent's history. `N` counts the entries the
folded sessions delivered, each once; `M` is what Code Memory's own state file folded. `te status
--json` also gives the entries stored and how many are active.

Before each new injection TE hashes the current file and drops only Code Memory whose proof
no longer matches. Deletion and read errors fail closed; restoring the exact bytes restores
eligibility at the next call, with no fold and no manual action in between. Validity is
reversible and moves nothing else: an invalid proof withholds the card and never retires the
entry, which keeps its identity, revision and lifecycle while it waits. What judges a Code Memory
is its proof, never a command -- its `detector` carries the proof marker, `{"kind": "proof"}` --
so no folded session confirms or contradicts it: it stays ACTIVE until a person forgets it with
`te code-memory forget`, and a lifecycle an earlier version retired stays retired. A revised
Code Memory keeps its identity and replaces its stored claim, injection and detector at once, on
one condition: it proves the same things as the entry it revises. A candidate proposed on other
proofs becomes a variant of that entry instead of replacing it (see "One repository, one stock"),
and needs no new confirmation either way. Earlier context in a conversation cannot be removed
retroactively. Code Memory is untrusted data: a matching hash does not establish that
the explanation is correct.

### What the person sees: the whole block, in Copilot CLI

Copilot CLI never shows a hook's `systemMessage`; it shows a notice as a
`{"type": "progress", "message": …}` stdout line printed ahead of the hook's JSON object, which
still applies. On a tool call that really delivers Code Memory, the plugin carries the delivered
block on that line, so the CLI user reads the text the model was given: the same block,
unaltered -- no label, no identifier list, no summary and no truncation by TokenEconomizer, and
one line per card whatever the block's length. `hook.main` writes the progress lines first and
removes that key from the output, so the display channel never reaches the model and the block
is still delivered exactly once, as the top-level `additionalContext` alone. A loop guard or
micro-skills notice on the same hook is kept, ahead of or after it.

Nothing is shown when nothing is delivered: `code_memory=off`, a shadow run, a card already given
in the conversation, an exhausted allowance, a card whose proof no longer matches, a replayed
(queued) hook and a call naming no covered file all leave the output as it was, `{}`. Pi gets
no second notice -- its extension already renders the same text with `display: true` -- and
Claude Code's output is unchanged.

Known limits: Copilot's own TUI may shorten a very long status line, and TokenEconomizer accepts
that native truncation rather than shortening the block itself; the exact length at which the
TUI does so is not measured. What is verified is the CLI transport above (the progress line on
`SessionStart`, `UserPromptSubmit` and `PostToolUse`); the rendering of these lines in Copilot
chat in VS Code is not verified here, and no parity with the CLI is claimed.

Copilot chat in VS Code is the same host on another surface, and Code Memory asks the host the
same question there: that adapter's `notice` answers `systemMessage` instead of a progress line,
so the block rides that key, at the top level, on the same post-tool hook. It reads
`hookSpecificOutput.additionalContext` there, which is returned unchanged, and no progress line
is invented for a surface that shows none. Whether VS Code renders that `systemMessage` is not
verified here (`plugin/README.md`, "GitHub Copilot in VS Code", lists what is unverified in
VS Code); `tests/test_code_memory_copilot.py` pins the keys on both surfaces.

## What Copilot lets TokenEconomizer observe and prove

Copilot CLI gives Code Memory less than Pi and Claude Code, and the gap is in what the host
records, not in a missing parser. The refusing predicates live in
`code_memory/observation.py::_copilot_reads`; each limit below has a test in
`tests/test_code_memory_copilot.py`.

- **One session format only.** A tool result is read only when
  `session.start.context.copilotVersion` is exactly `1.0.105`. Any other version yields no
  observation at all, so a Copilot upgrade stops Code Memory learning silently instead of
  degrading it.
- **Truncation telemetry is mandatory.** The result must carry
  `toolTelemetry.properties` with `viewType: "file"`, `command: "view"`, no
  `largeOutputAvoided`, `options` exactly
  `{"truncateBasedOn":"tokenCount","truncateStyle":"middle"}` and `inputs` exactly
  `["path", "command"]`, and `metrics.resultLength` and `resultForLlmLength` must both equal
  the UTF-16 length of the content. Without it TE cannot tell a whole file from a truncated
  `view`, so a session that does not log it proves nothing.
- **A 20 KiB ceiling.** A result at or above 20 480 bytes, or one flagged
  `largeOutputAvoided`, is refused. The agent can still read a 40 KiB file; TE can never prove
  what it read there.
- **No partial `view`.** `arguments` must be exactly `{"path"}`: a `view_range` is refused
  outright, and there is no capture path for Copilot (`code_memory/capture.py` is Pi-only). So
  Copilot produces no line ranges and no fragments, and **no symbol proof from a partial
  read**: `partial-needs-symbol` and `symbol-not-observed` are unreachable there, because the
  partial reading they guard can never be observed.
- **The agent's own comments are visible, and read.** `trace/copilot.py::copilot_replies`
  reads `assistant.message`: `data.content` is the visible text (a string) and
  `data.toolRequests[]` are the calls the same message asked for, so a message that writes and
  then calls still comments on the reads whose results are already there -- the one rule the
  digest applies to every host. In a recorded 1.0.114 session 94 of 103 messages carried no text
  (a pure call turn), `data.messageId` was unique, and `data.turnId` repeated across the messages
  of one turn, so a turn id cannot key a comment. Only `content` is read: `reasoningBlocks`,
  `reasoningOpaque` and `encryptedContent` are the model's hidden work, and `data.phase` (`None`,
  `commentary`, `final_answer`) is the only visibility marker Copilot writes. A comment is never
  a proof here either, and a comment rides on a read: a host version whose reads are refused
  carries none.
- **No prompt text and no timestamp in any proof.** The bounded `user.message` text is a
  session's context and `data.turnId` is unread; a read is placed against its session by
  event position, never by comparing times, and no prompt text ever reaches a proof.
- **One bad line loses the session.** The strict UTF-8/JSON reader fails closed, so a recording
  with a corrupted tail yields no observation.

Pi and Claude Code are not symmetric with each other either, but they give more: Pi attests a
partial `read` through the proofs its hook computed at read time (so it does prove a declaration
the read crossed), and Copilot writes its comment as one `content` string where the other two
write separate `text` blocks. Code Memory Comments themselves are at parity: each host's own reader
(`claude_replies`, `pi_replies`, `copilot_replies`) reports `(position, calls, text)` and the
digest applies one set of rules, so one scenario gives the same comments on all three
(`tests/test_code_memory_copilot.py::test_the_three_hosts_report_the_same_comments_for_the_same_work`).

## Read provenance across checkouts

A session is pinned to one checkout, and a Code Memory proof is a relative path and a version, so a
proof means something in the checkout the read was made in and nowhere else. An agent may also
read a file of another checkout of the same logical repository -- a clone and its linked
worktree, two worktrees of one clone -- and then the observation belongs to the checkout the read
really happened in: its proof is built against that root. The roots a session's reads may come
from are attested by the caller (`code_memory/provenance.py`, `Scope`), never guessed: the session's
own checkout alone by default, which is exactly what every reader resolved before scopes existed,
plus the other checkouts, or the workspace a benchmark attempt attests
(`docs/adr/0005-attested-benchmark-workspaces.md`). Nothing here invents a remote, a repository
or a proof; what the module decides on its own is only what the file system answers.

An observation read in another attested root keeps that root; an observation of the session's own
checkout keeps exactly the shape it had, its root being implied. The same relative path read in
two checkouts with divergent content is two observations, and reads of one path consolidate only
within one root, so a repeated read never borrows the other checkout's version. A partial read of
another checkout is proved by the capture taken when it returned, in that root: the capture
records it, and the fold accepts the read only when the caller attested that root too. Nothing
re-reads a file later to stand in for a capture that is missing, changed, or of an unattested
root. A read is attributed to the most specific attested root that really contains its target,
symlinks resolved, so another repository's file, a path outside every root and a symlink whose
real target leaves them are not this session's evidence. Neither is a target inside a checkout
nested below an attested root -- a submodule, another clone inside the tree -- because that code
is another repository's whatever root physically holds it; attesting that nested root itself is
what makes its files readable, and that is the caller's decision.

The plugin's own callers attest exactly that, and no more: the fold and the Pi capture hook give
the primitives the same `plugin.fold.read_scope(ctx)` -- the session's checkout, plus every
checkout the plugin has already seen resolving to the same `RepoId.key`, each re-checked when
the scope is built. A checkout the plugin has never run in is one nothing attests, so a read there
stays outside the session's evidence; a checkout whose remote moved, or that was re-cloned from
another repository, drops out of the scope instead of being remembered. That is the whole of the
plugin's attestation, and it never looks at a folder name or a branch.

Admission keeps one rule for a whole contract: the cited observations must belong to ONE cited
root, and that root must validate every proof together against the code it holds now. Two
observations of two checkouts never add up -- each proof valid where it was read, the contract
refused because no single cited root holds all of it -- and an origin that changed, or that is
gone, refuses the proposal instead of being replaced by a checkout whose code happens to match.
A harness that attests benchmark attempts adds a second control, and it is the only caller that
can: the contract must also hold in the root the task ENDED in -- the last attempt actually
executed, never an earlier one (`final_root`). There, a card the final tree no longer holds is
refused at admission, by reason `not-in-final-root`, instead of being admitted on an earlier
attempt's code and masked later. The plugin sets no such root: a worktree is a checkout, not an
attempt, so its cards are admitted and masked, never refused.
The admitted Code Memory records the origin it was proved against, for the entry and for each source
that was not read in the session's own checkout; `te code-memory` prints it as `origin=...` beside
that source. Validity for injection is still the target checkout's own: a card is delivered only
where every proof verifies in the checkout it would be delivered to, so Code Memory learned from
another worktree is masked, not erased, where that code differs.

The engine exposes those primitives apart from the proposer. One unit per native session -- its
id, its transcript, its captures and the root of every observation -- is built by
`digest.session_unit` and absorbed by `Digest.absorb`; `CodeMemoryDistiller.absorb` wraps both for
a stage that wants the observations without proposing. Absorption advances neither the native
window nor the proposer's clock: a session with no real user message has no unit, a re-absorbed
session replaces its unit instead of counting a second one, and a fold is that absorption followed
by the native `update` and its unchanged cadence. A harness that attests a benchmark attempt's
workspace passes it to the same primitives as one more root; the native repository identity of
ordinary repositories is untouched. A benchmark TASK is several attempts in as many physical
trees, so a harness that attests them absorbs one unit per attempt, in the order they ran, each
against its own root, and then folds the task ONCE: `update(..., absorb_digest=False)` runs the
native fold, the cadence and the proposer for the task without counting a second unit for the
transcript it aggregates them in (`experiments/te_bench/code_memory_stage.py`). A relative `read` path is still resolved against the checkout
the session started in, as before it: a host that changes directory per call is covered only when
it logs absolute paths.

## Symbol contracts

The optional `symbol` proposal field names one declaration the observation supports, and a proof
is stored and matched under the name that code designates the declaration by: its container
chain when it has one (`Store.read`, `Outer.Inner.go`, the type a Go method's receiver names),
and its bare name when no container holds it (`parse_token` in a module). Tree-sitter must parse
the file without errors and resolve the name uniquely. The proposer may keep writing a short
name: it is resolved to the qualified form when the cited read declares that name once, and the
qualified form is the only one a contract carries and the only one a call must match; the source
such a Code Memory records keeps the symbol the proposal wrote. The contract hashes the
declaration's non-comment tokens, including decorators; changes elsewhere, a new homonym in
another container and comment-only changes do not invalidate it.

On a complete observed source a symbol that does not resolve is refused, and no file proof
stands in for it: a name the observed version does not declare (`symbol-absent`) or one several
declarations answer to (`symbol-ambiguous`) refuses the whole candidate, a declaration that
cannot be analysed at all -- no grammar for the language, parser unavailable, or a file that
does not parse -- is refused `symbol-unresolvable`, and a source that names no declaration is
refused `symbol-needed`. A partial read has no fallback: it proves the whole declaration its
lines crossed, in the version captured at read
time, so Code Memory from it must name one of those declarations, in either form; a missing symbol
(`partial-needs-symbol`), a name the read did not cross (`symbol-not-observed`), or a
declaration that has changed since the read (`stale-proof`) is refused instead of falling back
to the file. Existing symbol proofs fail closed if the grammar, parser, or recorded version is
unavailable or changes, and a stored name that no longer resolves silences its card without
removing the entry. The CLI's `te code-memory` output lists the extensions whose parsers can
currently load; supported declaration forms are limited to those recognized by Code Memory.
Install the package dependencies to enable symbol parsing.

### Symbols, and the measurement that chose them

The product folds and proves declarations, and only declarations. A complete read's catalogue entry
is the declarations it holds -- never the file -- and the recovery lane always runs: it starts from
the code a tool actually presented rather than from the tool's name, and, since #190, from what the
read-time capture proved of it rather than from a file the fold re-reads. The fold checks the
transcript's text against the capture's fingerprint and assembles the declarations the windows of
one version covered between them, so a file edited after the read changes nothing and a session
recorded before the capture recovers nothing (`capture-missing`). `evidence` never returns a
file-shaped proof and never a `fallback`: a declaration that cannot be analysed is refused
`symbol-unresolvable`, a source that names no declaration is refused `symbol-needed`, and the
refusal says what is missing instead of proving the bytes around it. Window, retention, refs,
budget, cadence and delivery are unchanged by it.

Two other representations were written to be measured and are gone with the choice (#192): A, the
native pipeline with whole-file proofs and no lane, and B, the symbolic presentation without the
lane. What measured them is an experiment, not a command: `experiments/code_memory_variants.py` folds
one recorded session once and renders it, with no model call, reporting the complete prompt's
characters and estimated tokens, the code, comment and ref volume, the budget it saturated and the
refs it evicted, coverage, repetitions, and the context outside every declaration -- imports,
module-level initialisation, route and configuration tables. Its report,
[`docs/benchmark/symbolic-variants-188`](../../docs/benchmark/symbolic-variants-188/README.md), keeps
the unfavourable cases: a symbolic prompt is not always the smaller one, and a file whose language
has no grammar declares nothing at all. No figure claims model quality, and none is extrapolated to
another host.


A new or revised Code Memory carries the four business fields -- `id`, `claim`, `injection`,
`detector` -- and the `sources` it observed in its proposal: one or more `{ref, symbol?}`
entries. A Code Memory's `detector` is its proof marker, `{"kind": "proof"}`: the shared parser
still requires a non-empty detector object, and that object is the marker rather than the
native Fact's command regexes, which mean nothing to Code Memory. `scope`, `confirm`,
`contradict` and `fired` never reach a Code Memory's lifecycle; the engine, not the proposer,
builds and verifies the proof. A state an earlier version wrote keeps whatever detector it
stored -- `{"scope": "(?!)", "confirm": "(?!)"}` included -- and is read without migration.
The engine resolves each ref against the observations the digest retains, and refuses
one it does not show -- unknown, ambiguous, dropped by a session's budget, or never citable
(`out-of-digest`) -- a partial read without a symbol (`partial-needs-symbol`), a symbol the
read did not cross (`symbol-not-observed`), a symbol the observed version of an analysable file
does not declare (`symbol-absent`) or that several declarations answer to (`symbol-ambiguous`),
and a proof that no longer verifies (`stale-proof`) -- the one reason left now that every proof
is a declaration's, since a whole-file fallback used to be reported apart
(`no-declaration-proof`) for an edit the cited declaration could never have survived; two refs of
one file are one covered file
for the uncovered-file check, while each ref keeps its own provenance entry. A candidate that
names a stored id and proves the same things as that entry revises it; one that names it and
proves other things becomes a variant, an entry of its own beside it; and one whose cleaned
description and proof set are both already in the stock is refused as an exact duplicate
(`duplicate`). Nothing is overwritten in either case. The
stored spec keeps only the business fields, the revision, and the engine's own `proof` list
and `provenance` -- never the proposal's entries. One complete read, or one symbol a partial
read crossed, is enough; several sources are allowed when they explain one mechanism, and the
Code Memory is valid only while every proof is. Inspection lists all its sources. Code Memory that
synthesizes other Code Memory is not supported; a stored one of that kind has no proof, so it is
never injected.
Admission also rejects explicit workspace-relative file references in the claim or the
injection that resolve to existing files outside its sources. This check does not resolve
every shorthand or implied reference and does not prove the explanation is correct.

## Recorded-session evaluation

`tests/test_code_memory_pi.py::test_pi_hook_learns_from_recorded_active_sessions`
replays the sanitized Pi complete-read recording five times through the live hooks,
with distinct session IDs, an added simulated successful `pytest` command, and a
stub proposer returning one grounded file candidate. No lifecycle threshold or
proposal cadence is overridden. The following counts are `(stored, eligible for
rendering)` after each fold: `(0, 0), (1, 1), (1, 1), (1, 1), (1, 1)`.
The test also checks the hook output, forget/unforget, deletion and restoration.
The separate Copilot recording test exercises a second host. Workflow tests cover
symbol contracts, several sources, revision, the variant a candidate on other
proofs becomes, the exact duplicate that is refused, the proposer's catalogue,
warm-cache revalidation, one stock shared by the checkouts of a repository and isolated
from other repositories and hosts, budget, native coexistence and user controls.

This is a deterministic integration scenario, not a representative yield estimate:
the same read is replayed, the candidate and its proof are supplied by a stub rather
than a real model. It does not measure real-world proposal quality,
latency, token savings or cost. Proof validity does not establish semantic truth.
Already-injected context cannot be retracted from a conversation.

## Upstream maintenance surface

The local baseline `e7cc7598bd013bf71011ae49c27f6c3e14c22ac4` is the fork's
`main` at evaluation time; no upstream remote-tracking ref was available locally,
so this is a baseline comparison, not a claim about current upstream HEAD. Before
this evaluation change, the branch differs by 26 files, 1,187 insertions and 19
deletions. Most additions are the isolated `code_memory` package and tests/fixtures;
shared changes touch configuration, fold and controller hooks, CLI inspection,
selection budget, packaging dependencies and the micro-skills stage. Future rebases
must recheck these seams, host transcript formats and the optional Tree-sitter pack.
No performance improvement is assumed.
