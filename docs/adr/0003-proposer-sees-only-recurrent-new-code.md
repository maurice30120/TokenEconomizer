# The proposer sees only recurrent code with new reads

The Knowledge proposer is shown a symbol (or a file, when no symbol applies) only once it has been read in at least two distinct sessions of the Knowledge Digest, and then only when it has a read newer than the last proposal that showed it; a tick with nothing to show calls no model. We chose this because the proposer's cost is driven by what the Digest carries, and on recorded sessions each tick re-read the same files and saturated its four candidates on code read once (12 admissions over 8 sessions, co-occurrence pairs on `rules.py` and `accounting.py`, a digest signal since removed). Recurrence only selects what is shown: admission is unchanged, one valid proof still makes a Knowledge active in the cycle that proposes it, and recurrence is never evidence.

## Considered Options

- **A confirmation count at admission**, as native Facts have: rejected, it would delay every Knowledge and contradict proof-based admission.
- **Hide code already covered by a valid Knowledge**: rejected, several Knowledge may cover one symbol when they describe different mechanisms; covered code is instead shown again on a new read, with the existing claims beside it.
- **Only a slower cadence** (`microskills_propose_every`): fewer calls, but each still pays for the whole Digest.

## Consequences

Code read in a single session never reaches the proposer, so a repository yields its first Knowledge only after some code is read twice; the threshold is a setting.
