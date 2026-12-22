# Considered: the proposer would have seen only recurrent code with new reads

Status: considered, and not implemented. No shipped version limits what the Code Memory
proposer sees by recurrence: the **Code Memory Digest** shows the proposer every citable
retained **Code Memory Observation**, and one retained observation is enough for the
proposer to be consulted on the shared tick. Recurrence appears only as the counts of
reads and sessions -- signals the prompt itself says are never evidence. This record
keeps the option as it was weighed.

Revision for #274: [ADR-0009](0009-novelty-presentation-review.md) supersedes the rejection of
“Hide code already covered by a valid Code Memory” **only for the optional flag-on proposer
presentation**. The stock and admission rule stands: distinct mechanisms may share proofs. The
novelty flag is reversible, validates in the consulting checkout, and provides a bounded daily
review rather than permanent suppression.

## The option

The Code Memory proposer would have been shown a symbol (or a file, when no symbol
applies) only once it had been read in at least two distinct sessions of the Code Memory
Digest, and then only when it had a read newer than the last proposal that showed it; a
tick with nothing to show would have called no model. The motivation: the proposer's cost
is driven by what the Digest carries, and on recorded sessions each tick re-read the same
files and saturated its four candidates on code read once (12 admissions over 8 sessions,
co-occurrence pairs on `rules.py` and `accounting.py`, a digest signal since removed).

Recurrence would only have selected what was shown: admission was to stay unchanged, one
valid proof still making a Code Memory entry active in the cycle that proposes it, and recurrence
would never have been evidence.

## Considered options

- **A confirmation count at admission**, as native Facts have: rejected, it would delay every
  Code Memory entry and contradict proof-based admission.
- **Hide code already covered by a valid Code Memory**: rejected, several Code Memory entries may cover
  one symbol when they describe different mechanisms; covered code is instead shown again on
  a new read, with the existing claims beside it.
- **Only a slower cadence** (`microskills_propose_every`): fewer calls, but each still pays for
  the whole Digest.

## Consequences

None in the code. What bounds the proposer's cost is the Code Memory Digest itself: eight
sessions, each retaining observations only while they fit its own 16 000 characters. The
counts of reads and sessions remain signals, never evidence, and admission needs one
valid proof, with no second session and no confirmation count.
