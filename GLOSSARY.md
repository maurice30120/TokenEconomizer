# TokenEconomizer

What the plugin teaches an agent about a repository before it reads anything (Micro-skills), and
what it later reuses as understanding of code mechanisms (Knowledge). They meet in one proposer
call but keep separate languages.

## Language

### Micro-skills

**Fact**:
A claim about this repository that the plugin learned from earlier sessions and may inject, with
the evidence shape that shows it still applies. A Fact is not Knowledge: it describes a habit or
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

### Knowledge

**Knowledge**:
A durable understanding of how the code works, grounded in one observed file or symbol, or in several observed sources that explain one coherent mechanism. The engine proves each source a proposal references, so a Knowledge is admitted and available in the cycle that proposes it; one sufficient observation is enough, with no second session and no confirmation count.
Knowledge is distinct from a native Fact and from a collection of separate file summaries.
Several Knowledge entries can cover the same file when they describe different mechanisms.
_Avoid_: Knowledge card, carte Knowledge

**Multi-source Knowledge**:
Knowledge supported by more than one observed source file or symbol, all explaining one mechanism. Each source has its own evidence, and the Knowledge is valid only while every one of them is.

**Knowledge Relation**:
An interaction between code symbols that explains how one affects another and what behavior results.
It is grounded in an observation from each participating file, or one observation covering the whole interaction within a single file.

**Knowledge Evidence**:
An observation supporting Knowledge whose validity establishes that the relevant code still matches the observed version, but does not establish that the finding is correct.
An observation supports a named symbol only when the observed version declares that name exactly once; a source naming a symbol that is absent or declared several times supports nothing. Code whose declarations cannot be read is supported as a whole file.

**Knowledge Contract**:
The evidence that determines whether a **Knowledge** entry remains valid in the current checkout.
Only entries with a valid **Knowledge Contract** can be given as **Relevant Knowledge**.

**Session**:
One finished conversation in a workspace, whatever requests and subjects it held. A session with no real user message contributes no **Knowledge Digest** unit; any other session is one unit, however many requests it holds, ordered by the emission time of its newest real user message.

**Work Sequence**:
A user message and the work that follows it until the next user message or the end of the session. A message with no work still starts a sequence. A subdivision of one finished session: it carries its message and bounds a comment's window, but it is never a unit of the **Knowledge Digest** on its own.

**Knowledge Digest**:
The view the proposer reads: the eight newest finished sessions, ordered by their last user message, each with its **Work Sequences** and the refs of the **Knowledge Observations** it retained, plus the **Knowledge Catalogue** of that code, the **Knowledge Comments** about its refs and the **Read Co-occurrence** pairs. One session is one unit however many requests and topics it holds, and a session that retained nothing still takes its place. A session retains observations in read order while they fit its own 16 000 characters, so what one session drops can prove nothing. Its bounded messages travel with it as context, outside that cap: only observations are charged.
_Avoid_: window, prompt digest

**Recurrent Code**:
A symbol, or a file when no symbol applies, read in at least two distinct **Sessions** of the **Knowledge Digest**. Several reads in one session count once, and reads of different versions of the file count for the same symbol. Recurrence selects what the proposer sees, and is never **Knowledge Evidence**.
Recurrent code is shown to the proposer only when it has a read newer than the last proposal that showed it, together with the claims of the valid **Knowledge** already covering it, so the proposer can find another mechanism rather than restate one. With nothing to show, the proposer is not consulted.
_Avoid_: confirmed code, validated code

**Knowledge Catalogue**:
The retained **Recurrent Code** a **Knowledge Digest** shows the proposer, one entry per path and compatible version of the file, with every ref that hit it and the work sequence, session and read each ref names. Ranges of one version merge when they overlap, a complete read subsumes the partial reads of that version, and fragments that do not touch stay separate fragments of the entry. Another version of the file is another entry, even when a declaration's own fingerprint is unchanged.

**Read Co-occurrence**:
A pair of catalogue paths read in the same finished session, with how many sessions show that pair. A signal that two files were explored together, never **Knowledge Evidence**: it cannot admit anything, and recurrence is not proof.

**Knowledge Comment**:
What the agent itself wrote: the visible text of one of its assistant messages, kept with the refs of the **Knowledge Observations** the call series it followed returned. A reply's text joins the series whose results are already there, and then that reply's own tool calls close the series, so a comment written beside the next call still belongs to the reads before it; a user message ends the window, and a series that returned no read owns nothing. An identical comment repeated is one entry with its occurrences and its provenance (session, sequence, position), and its text counts in its session's own 16 000 characters. A comment is untrusted data, never evidence: a finding it states, a hypothesis it guesses or a future requirement it expects never establishes a Knowledge, because only a retained code observation does.
_Avoid_: agent note, conclusion, rationale

**Digest Ref**:
The short stable name of one read a **Knowledge Digest** retains, and the only thing a **Knowledge** proposal cites: a ref resolves against the retained digest alone, never against a file path or a session. Several refs name the same code when they read one version, so a proposal names the read it means.
_Avoid_: source id, anchor

**Knowledge Observation**:
What a session actually read of a source: the whole file for a complete read, the returned lines for a partial one. Its scope is recorded; the part that was not read is never presented as observed.

**Read Capture**:
The bytes of a file kept by the hook as a Pi `read` returned them, so a partial read can be proved against the version it observed. Bounded per session, discarded once the session is folded, and never shown to the model as reading.

**Knowledge Signal**:
A file covered by a Knowledge entry, or a symbol it covers, as identified by its **Knowledge Contract**. A tool call names a signal when it explicitly mentions the file by path or name, or the symbol as a whole identifier. Naming a symbol alone names only that symbol. Naming a file makes entries covering that file relevant, including entries about its symbols.

**Relevant Knowledge**:
Knowledge with a valid **Knowledge Contract** and at least one **Knowledge Signal** explicitly named by the current tool call. The agent may receive it immediately after that call when its host supports delivery at that point.
_Avoid_: matching knowledge, applicable knowledge

**Knowledge Allowance**:
What the conversation may receive of Knowledge in total: how many Knowledge entries and how many tokens.
_Avoid_: knowledge budget, knowledge quota, startup share

**Knowledge Revision**:
A marker identifying a particular revision of a Knowledge entry, separate from its stable identity.

## Relationships

- **Micro-skills ↔ Knowledge**: one proposer call may return both a **Native Fact** and a
  **Knowledge**. The two kinds have independent candidate limits. The **Injected Block** carries
  Facts only.
- **Micro-skills → Knowledge**: a read the **Injected Block** made unnecessary is a session that
  reads less, so the same session offers fewer **Knowledge Observations**.
