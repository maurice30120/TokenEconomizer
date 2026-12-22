# TokenEconomizer

What the plugin teaches an agent about a repository before it reads anything (Micro-skills), and
what it later reuses as understanding of code mechanisms (Code Memory). They meet in one proposer
call but keep separate languages.

## Language

### Benchmark

**Benchmark Series**:
An ordered run of benchmark tasks for one project, agent and model, arm, and seed, sharing the learning accumulated within that run.
Independent executions with the same project, agent, model, arm and seed are distinct Series; only an explicit resume continues an existing Series.

**Benchmark Attempt**:
One conversation trying to solve a benchmark task. A task may have several attempts; each attempt has its own workspace.

**Benchmark Workspace**:
The working files assigned to one Benchmark Attempt, including files the agent creates there. Its relationship to a Benchmark Series does not imply that it is a Git checkout or an export of one.

**Benchmark Repetition**:
The seed id a Benchmark Series carries (`<project>_s<seed>`). It names a repetition of a
series; it does not promise that the provider served the same model state or sampling, so it
is a pairing key, never evidence of a deterministic draw.
_Avoid_: trial, run number, replicate (as a claim of reproducibility)

**Comparative Benchmark Protocol**:
The protocol of the main comparison, selected by name (`historical-no-plugin`) and never inferred from an arm name: the historical harness, one conversation per task, and no TokenEconomizer plugin installed or activated on the agent's lane.
It states its own counting unit and the plugin's **absence**; that absence is a prerequisite attested in the qualification matrix with its evidence, not an exemption from it, and no row is qualified for it until a real run proves one.
A task is a learning unit only when the agent's own trace attests exactly one conversation **and** that conversation's terminal event; a trace that shows a start and no end is a conversation that never finished, so it is filed but folds nothing. The terminal event is stated per host, because each CLI writes its own; a host this repository cannot state is refused before the first task rather than read as never finishing.
Every task row then carries `learned` (whether it folded) and `learning`, one of `one-conversation` (the only learned value), `unfinished` (started, never ended), `unexecuted` (the container never started) or `synthetic` (the offline stub; it runs no agent and is excluded from the learned counts).
_Avoid_: plugin-off benchmark, default comparison

**Lane**:
The `agent/runner/configuration` triple a benchmark row is filed under, and the unit the
qualification matrix attests. Two rows of the historical harness are two lanes
(`historical-host` is the harness as it has always run, `historical-no-plugin` is the
comparative protocol of #154), so a lane's configuration is a NAME the run states, never a
flag and never inferred from an arm name. A runner name alone is not a lane, and nothing is
qualified at the level of an agent or a provider.
_Avoid_: backend, provider (a lane is not a model vendor), benchmark mode

**Campaign**:
A run of the frozen selection in the strict mode: every cell of the selection, the lane
attested for a campaign by the qualification matrix, and the pre-execution plan covering the
cells it will run. A run is a campaign only when the evidence says so — every task image
present locally, every cell executed, every task graded by the official grader, no
development marking, several cycles with a delivery in a later one — and a document that
cannot state each of those reports what blocked it instead. A campaign is never inferred from
a launcher, a directory or a budget.
_Avoid_: sweep (the thing that runs cells, not the thing that qualifies them), benchmark run

**Development Run**:
The explicit mode of #157: it exercises a lane the matrix has not qualified, announces the
matrix's own reason before anything is built or imported, files its rows under
`<arm>--development` with `qualification: "development"`, and is excluded from the official
aggregate unless a reader asks for it by name. It is never a qualification and never a
campaign, and it converts no other refusal: a synthetic runner, a lane nobody described, an
ambiguous lane, a missing attestation or moved versions stay refused in both modes.
_Avoid_: dry run (that one attempts nothing), test run, trial

**Unreached Task**:
A task of a sequential stream the evaluator never ran, because an earlier task failed every
attempt. Its row exists (`resolved: false`, `resolved_p1`/`resolved_p2: null`, zero attempts,
no usage) but it is neither an evaluated task nor a zero-cost measurement.
_Avoid_: failed task, skipped task, free task

**Valid Series / Total Known Spend**:
The two cost bases a report keeps apart. The Valid Series sums the reached, graded,
usage-complete rows of the compared trajectory, and is the only figure two arms are
comparable on. The Total Known Spend sums every trial on disk — relaunches and interrupted
trials included — and counts the trials whose usage is a lower bound. Neither is ever
assumed to be zero.

### Micro-skills

**Fact**:
A claim about this repository that the plugin learned from earlier sessions and may inject, with
the evidence shape that shows it still applies. A Fact is not Code Memory: it describes a habit or
a shape of work, never the relationships inside a mechanism.

**Native Fact**:
A Fact the paid proposer authored from earlier sessions, with its own injection line and the evidence shape that keeps it honest.
_Avoid_: manual fact, micro-skill, learned fact

**Environment Fact**:
A Fact the free layer derives from a recurring failure of the environment itself (a missing
command, a missing dependency, a command written in a form that does not work here), with no
model call.
_Avoid_: envfact, free fact, system fact

**Injected Block**:
The text a session receives at start: one header, then one line per Fact the block carries.
_Avoid_: prefix, micro-skills block, injected manual, context block

**Block Budget**:
The caps on the Injected Block — how many lines and how many tokens — shared by every layer that
composes it. A line that does not fit is left out whole; the next candidate is still tried.
_Avoid_: per-layer budget, micro-skills limit

**Injection Credit**:
The rule that a Fact the session was actually given, whose waste did not occur, counts as having
fired: the block did the work, and the Fact must not lose its rate for succeeding.
_Avoid_: prevention credit, seeded firing

**Firing Gate**:
The condition a Fact must clear to enter the Injected Block: it is `ACTIVE`, and the waste it prevents has occurred often enough on the sessions that exercised it. Being `ACTIVE` is not enough, and "injected" means nothing weaker than passing this gate.
_Avoid_: injection threshold, firing rate gate

**Micro-skills**:
The mechanism that learns Facts and injects the Injected Block, both layers together. It is never the content: the content is Facts.
_Avoid_: micro-skills meaning the Facts themselves, injection layer

### Code Memory

**Code Memory**:
The feature: a durable understanding of how the code works, grounded in one observed file or symbol, or in several observed sources that explain one coherent mechanism. One durable understanding is a **Code Memory entry**, and several are **Code Memory entries**.
The engine proves each source a proposal references, so an entry is admitted and available in the cycle that proposes it; one sufficient observation is enough, with no second session and no confirmation count.
Code Memory is distinct from a native Fact and from a collection of separate file summaries.
Several Code Memory entries can cover the same file when they describe different mechanisms.
_Avoid_: Knowledge (the feature's former name)

**Multi-source Code Memory**:
A Code Memory entry supported by more than one observed source file or symbol, all explaining one mechanism. Each source has its own evidence, and the entry is valid only while every one of them is.

**Code Memory Relation**:
An interaction between code symbols that explains how one affects another and what behavior results.
It is grounded in an observation from each participating file, or one observation covering the whole interaction within a single file.

**Code Memory Evidence**:
An observation supporting a Code Memory entry whose validity establishes that the relevant code still matches the observed version, but does not establish that the finding is correct.
A complete read proves the declarations it holds, under the **Code Memory Signal** names that designate them, and never the file it observed: a name the observed version does not declare (`symbol-absent`), one several declarations answer to (`symbol-ambiguous`), one that cannot be analysed at all (`symbol-unresolvable` — no grammar for the language, no parser available, a file that does not parse) or a source that names no declaration (`symbol-needed`) proves nothing, and one refused source refuses the whole Code Memory entry. There is no whole-file proof to fall back on and no `fallback` record; a partial read keeps its own rules and already never fell back to the file. The proof a source carries is the six-field **Code Memory Contract** of the declaration it names -- never the file, and never a path mention -- and a stored proof of any other shape is invalid: the entry stays in the **Code Memory Stock**, masked from delivery and from the proposer's catalogue (#247).

**Code Memory Contract**:
The evidence that determines whether a **Code Memory** entry remains valid in the current checkout.
Only entries with a valid **Code Memory Contract** can be given as **Relevant Code Memory**.
It is verified against the code of the checkout that would deliver the entry, never against the name of a branch and never once for all checkouts: the same entry can be valid in one and not in another.
A contract proof carries exactly six fields -- `path`, `symbol`, `language`, `grammar_version`, `runtime_version`, `sha256` -- and names one declaration of the observed version under its **Code Memory Signal** name: a field missing, extra or malformed invalidates the whole contract, and an invalid proof never compares equal to a valid one (#247). Contracts are compared over those six fields alone, never the citation order nor the provenance recorded beside them, which is what keeps the duplicate, revision and variant rules deterministic. The contract is distinct from two things that are not contracts: a path mention, which names a file and proves nothing, and the observed-version identity -- the path and hash of the bytes a read returned, built by `file_proof` and verified by `verify_file` on the observation record -- which consolidation and the capture's bookkeeping keep beside the contract.

**Code Memory Stock**:
The persisted Code Memory of one logical repository for one host: its entries, the **Code Memory Digest** it proposes from, and its forgotten records. It is filed under the repository's native identity, so every checkout of that repository -- clone, linked worktree, re-clone -- finds the same stock, and another repository or another host finds its own. Nothing is keyed on a folder name, a branch or a checkout's path.
Because the stock is shared and its **Code Memory Contract** is local, an entry the current checkout's code no longer holds is masked there and not erased: it stays valid wherever its code does, and comes back with the code.
_Avoid_: workspace state, per-checkout code memory, store

**Code Memory Revision**:
A marker identifying a particular revision of a Code Memory entry, separate from its stable identity.
A revision restates one entry on the same **Code Memory Contract** -- in any citation order -- and replaces its claim, injection and detector at once. A candidate that proves something else is a **Code Memory Variant** of that entry, never a revision of it, so nothing overwrites a **Code Memory Contract** another checkout may still verify.
_Avoid_: version, update

**Code Memory Variant**:
An entry of the same **Code Memory Stock** that explains the same mechanism on a different **Code Memory Contract** -- typically the same code as another checkout holds it -- under its own stable identity.
A variant is created instead of a revision when an explicitly requested revision stands on other proofs: both entries stay, each is delivered where its own proofs verify, and neither is merged into or erased by the other. The stock therefore holds every locally valid version of a mechanism, masked where the current checkout's code does not hold it.
A description and a contract that are BOTH already in the stock are not a variant: they are an exact duplicate, and refused wherever in the stock it stands. The same description on other proofs, and two distinct mechanisms on the same proofs, are both legitimate.
_Avoid_: copy, fork, override, duplicate

**Code Memory Proposer Catalogue**:
The listing of stored Code Memory the proposer reads: each entry's identity and description, for every entry the current checkout's code still proves. It is not the **Code Memory Catalogue**, which is the retained code a proposal cites.
It is a listing, not a **Code Memory Allowance**: it is never cut to the cards or the tokens one delivery may carry, and an entry this checkout cannot prove -- or one that stands on **Test Code** alone -- is masked from it, as it is masked from delivery, and kept in the **Code Memory Stock**.
_Avoid_: code memory index, prompt facts, inventory

**Session**:
One finished conversation in a workspace, whatever requests and subjects it held. A session with no real user message contributes no **Code Memory Digest** unit; any other session is one unit, however many requests it holds, ordered by the emission time of its newest real user message.
In a benchmark, distinct finished conversations from attempts of the same task remain distinct Sessions; the task is not a Session-counting unit.

**Work Sequence**:
A user message and the work that follows it until the next user message or the end of the session. A message with no work still starts a sequence. A subdivision of one finished session: it carries its message and bounds a comment's window, but it is never a unit of the **Code Memory Digest** on its own.

**Code Memory Digest**:
The view the proposer reads: the eight newest finished sessions, ordered by their last user message, each with its **Work Sequences** and the refs of the **Code Memory Observations** it retained, plus the **Code Memory Catalogue** of that code, the **Code Memory Comments** about its refs and the counts of its reads and sessions. One session is one unit however many requests and topics it holds, and a session that retained nothing still takes its place. A session retains observations in read order while they fit its own 16 000 characters, so what one session drops can prove nothing. Its bounded messages travel with it as context, outside that cap: only observations are charged. **Test Code** is never among them: its reads are dropped before retention, so they are neither charged nor shown.
_Avoid_: window, prompt digest

**Code Memory Presentation History**:
The bounded record of what earlier proposer ticks already presented, kept in the **Code Memory Stock** under the novelty policy (#274): one identity per presented declaration -- its relative path, qualified name and proof fingerprint, never the body hash alone, so two files declaring the same code stay distinct -- plus the co-read associations of work sequences and the fingerprints of comments seen. It holds identities and counters only, never code text or secrets; it is bounded by a fingerprint cap and a sliding day window, shared across the checkouts of one logical repository, and consulted with local validation: an identity suppresses a presentation only where its proof still verifies on the consulting checkout's root. Reset-learning erases it with the rest of the stock.
_Avoid_: dedup cache, seen-set

**Novelty Selection**:
The flag-gated filter (`code_memory_novelty`, on by default for the #274 trials) that withholds from the proposer's **Code Memory Digest** a declaration the **Code Memory Presentation History** already recorded, unless novel context justifies showing it again: a new version of the declaration, a catalogue version it was never presented under (the file changed around it), a first joint study of its work sequence's co-read set, a comment not seen before tied to the observations, or a bounded daily review that keeps late distinct mechanisms discoverable. An identical same-day reread of unchanged code adds no novelty and relaunches nothing; when the filtered view holds no citable declaration, the shared proposer call is declined and the native cycle runs alone. Only a usable response records a presentation; a technical failure does not. A comment is a signal, never a proof: it can make a context worth re-presenting, and admission still verifies the proofs. Disabling the flag restores the unfiltered digest exactly, even when history remains stored.
_Avoid_: deduplication, repetition filter, cache invalidation

**Code Memory Catalogue**:
The retained **Code Memory Observations** a **Code Memory Digest** shows the proposer, gathered into one entry per path and compatible version of the file, with every ref that hit it and the work sequence, session and read each ref names. Ranges of one version merge when they overlap, a complete read subsumes the partial reads of that version, and fragments that do not touch stay separate fragments of the entry. An observation several pieces assembled is not one contiguous window, so it merges only with a unit carrying the same text -- the same declaration read another way, which adds its ref and what the agent said about it. Another version of the file is another entry, even when a declaration's own fingerprint is unchanged.

**Code Memory Comment**:
What the agent itself wrote: the visible text of one of its assistant messages, kept with the refs of the **Code Memory Observations** the call series it followed returned. A reply's text joins the series whose results are already there, and then that reply's own tool calls close the series, so a comment written beside the next call still belongs to the reads before it; a user message ends the window, and a series that returned no read owns nothing. A comment written between the reads that assembled one **Code Memory Observation** is about that observation, whatever piece the series had reached: every piece answers at the one read the pieces became. An identical comment repeated is one entry with its occurrences and its provenance (session, sequence, position), and its text counts in its session's own 16 000 characters. A comment is untrusted data, never evidence: a finding it states, a hypothesis it guesses or a future requirement it expects never establishes a Code Memory entry, because only a retained code observation does.
_Avoid_: agent note, conclusion, rationale

**Digest Ref**:
The short stable name of one read a **Code Memory Digest** retains, and the only thing a **Code Memory** proposal cites: a ref resolves against the retained digest alone, never against a file path or a session. Several refs name the same code when they read one version, so a proposal names the read it means.
_Avoid_: source id, anchor

**Code Memory Observation**:
What a session actually read of a source: the whole file for a complete read, the returned lines for a partial one. A read of **Test Code** is never one of these. Its scope is recorded; the part that was not read is never presented as observed. A partial observation may be assembled from several tool results, whatever tool returned them: each piece is located as whole lines of the file's current version, every place a piece occurs must lie inside one and the same declaration, and every line of the declaration must be covered by a piece. The observation then keeps the declaration's own source and the range each piece returned, and its ref is the first piece's place in read order. A piece of another version, of two declarations, of two **Attested Roots** or of two files designates nothing, and a lone piece assembles nothing: the disk locates and verifies the code the conversation presented, and never fills a line nobody read.

**Test Code**:
Any file this project's own tests live in, recognised by its path alone: a `test`, `tests`, `testing`, `spec`, `specs` or `__tests__` directory component, a `test_*` basename, a `_test` or `_tests` stem in any extension, a `.test.` or `.spec.` infix, or one of the bare names `tests.py`, `test.py` and `conftest.py`. A symbol's test-ness is its file's: a declaration never leaves the file it was read in, so filtering the path takes every declaration inside it. Test Code is not a subject of Code Memory, with no option and no exception: its reads are dropped before retention and before the proposer sees them, no entry standing on it is proposed, admitted or injected, and an entry the **Code Memory Stock** already holds for it is kept exactly as it stands and offered nowhere. The agent reads and edits tests as it always did: it is the memory that is silent about them.
_Avoid_: test symbol, test file as a source, skipping tests

**Read Capture**:
The metadata and proofs a Pi `read` returned, kept by the hook at the instant the read returned: the call, the path, the file version, the observed range, the result's fingerprint and the proofs computed over what the read returned. No copy of the file is kept. Bounded per session, discarded once the session is folded, and never shown to the model as reading. A capture taken in another **Attested Root** than the session's own records that root, because the read was proved against the checkout it really happened in.

**Attested Root**:
A checkout whose code one session's reads may be proved against, named by the caller and never guessed: the session's own checkout, and -- when the caller attests them -- other checkouts of the same logical repository (a clone and its linked worktree, two worktrees of one clone) or the workspace a benchmark attempt attests. A target no attested root really contains is not evidence: another repository's file, a path outside every root, a symlink whose real target leaves them, and a checkout nested below an attested root (a submodule) alike. Attesting the nested checkout itself is what makes its files readable.
_Avoid_: workspace, worktree meaning the session's own checkout

**Read Provenance**:
Which **Attested Root** each **Code Memory Observation** of a session was read in. It travels with the observation and with the source it becomes, because a proof is a relative path and a version and means nothing in another checkout: the same relative path in two checkouts with divergent content is two observations. Admission requires one cited root to validate a whole **Code Memory Contract** together, so observations of two checkouts never add up, and an origin that changed or is gone is never replaced by a checkout that was not cited.
_Avoid_: origin meaning a git remote

**Code Memory Signal**:
A file covered by a Code Memory entry, or a symbol it covers, as identified by its **Code Memory Contract**. A symbol is named as its code designates it: qualified by the containers it is declared in when it has any, outermost first, and by its bare name only when no container holds it. A tool call names a signal when it explicitly mentions the file by path or name, or the symbol by its entire qualified or bare name. A source whose target is **Test Code** names no signal at all. A dot between adjacent identifiers joins them into one name. Surrounding punctuation delimits the name, as in `...Store.read`, `Store.read.`, `"Store.read"` and `Store.read()`. Naming a symbol alone names only that symbol. Naming a file makes entries covering that file relevant, including entries about its symbols, and a file name counts for the file it designates: an explicit path resolves against the call's working directory inside the **Attested Root**, so a homonym in another directory names nothing, and a bare name in free text names its file only when the workspace holds a single file by that name, and an ambiguous one names nothing, whatever the stock covers.
A symbol's bare name obeys the same shape of rule against the declarations the **Code Memory Stock** knows, not against the tree: a name two covered files declare designates neither, so a mention of it names nothing unless the call also named one of those files -- the **Mention Veto**. Its scope is that stock alone: a file that declares the same name with no entry in it is invisible to the veto, so the covered declaration is then still named, and a case the veto cannot see is not reported as one it did detect (ADR 0004).
_Avoid_: symbol index

**Mention Veto**:
The refusal of a **Code Memory Signal** a tool call named without saying which declaration it meant. It fires when a qualified symbol name answers to a second file the **Code Memory Stock** knows and the call named neither of them: the name designates no declaration then, so that mention is given nothing and makes no entry **Relevant Code Memory** -- the call's other mentions stand, and a multi-symbol entry stays reachable through any symbol the call did identify. No file is arbitrated between and no evidence is weighed: the stock's declarations plus the paths the call wrote are the whole of the judgement, and the call that named one of those files is not vetoed at all. Each vetoed occurrence leaves one `code_memory_veto` line in `events.jsonl` -- the qualified name, the candidate files the stock knows, and the reason `symbol-ambiguous` -- and a mention with one candidate leaves nothing, so the log is of vetoes and never a systematic log of mentions. That line is the only record a veto keeps: nothing counts, indexes or stores it, and no card and no delivered context change because of it. It is written once per event, when the event's mentions are settled -- the hook that applies the event, whether it held the session's lock or is applying what another hook queued -- so the same call detected again by the hook that queued it adds no second line, and an event nothing settles -- a failed call -- writes none; a subagent's call settles its own event and leaves its line (ADR 0004).
_Avoid_: ambiguity index, exhaustive symbol ambiguity, veto as a detection of the repository, counting a veto anywhere but `events.jsonl`

**Relevant Code Memory**:
A Code Memory entry with a valid **Code Memory Contract** and at least one **Code Memory Signal** explicitly named by the current tool call. The agent may receive it immediately after that call when its host supports delivery at that point. A mention the **Mention Veto** drops names no signal, so no entry becomes relevant through it: the agent is given nothing for that mention, and the `code_memory_veto` line is the only record that it was refused.
The proposer is **asked** to name every symbol its claim and injection mention by that symbol's **Code Memory Signal** identity: the qualified form, outermost container first, and the file as well -- once -- only when two observed files declare the same qualified name. What the engine does is carry the entry's own text verbatim: it qualifies nothing at delivery and rewrites nothing, so the qualified name is in what the model reads only when the proposer wrote it there -- a rule as good as the proposer's obedience (ADR 0004), never an enforced property of a delivered card.
_Avoid_: matching code memory, applicable code memory

**Code Memory Allowance**:
What one session may receive of Code Memory in total: how many Code Memory entries and how many tokens. A session is the account, whatever its host makes of a subagent: one given a session of its own (Vibe opens one per child) has its own, and one that shares its parent's session shares the parent's.
_Avoid_: code memory budget, code memory quota, startup share

## Relationships

- **Micro-skills ↔ Code Memory**: one proposer call may return both a **Native Fact** and a
  **Code Memory entry**. The two kinds have independent candidate limits. The **Injected Block** carries
  Facts only.
- **Micro-skills → Code Memory**: a read the **Injected Block** made unnecessary is a session that
  reads less, so the same session offers fewer **Code Memory Observations**.
