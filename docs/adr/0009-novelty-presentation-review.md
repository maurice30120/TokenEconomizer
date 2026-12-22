# Novelty presentation is reversible, local, and bounded by review

Status: accepted for the #274 trials. This supersedes ADR-0003's rejection of hiding covered code
**only for the optional flag-on proposer presentation**. It does not change stock, admission, or
delivery: several Code Memory entries may still describe distinct mechanisms on the same proofs.

ADR-0003 rejected permanently hiding code already covered by an entry because a later distinct
mechanism could need the same observation. #274 explicitly authorizes a reversible novelty trial
to reduce repeated proposer context. The decision is therefore neither permanent suppression nor
an unfiltered digest:

- `code_memory_novelty=on` filters only the fold's proposer view and is the trial default; `off`
  restores the unfiltered view immediately, even when history remains stored.
- Declaration identity is relative path + qualified symbol + proof fingerprint, never body hash
  alone. History is shared by logical repository and host, but consultation verifies the proof in
  the **current consulting checkout**, not only in the observation's origin.
- New declarations, declaration or file versions, first joint studies, and new comments justify
  re-presentation. A previously presented declaration also becomes eligible for one bounded review
  per calendar day. A usable review updates its last-presented day, so identical same-day rereads
  are suppressed again. This bounds late-mechanism discovery without promising that the model will
  find a distinct mechanism.
- A response with a `facts` list is usable, including an empty list; `extractors` is optional but
  list-typed when present. Usable responses alone record presentation. Malformed or missing-facts
  responses and transport failures schedule at most two retries and never count as seen; native
  proposal and Fact creation continue. A novelty decline counts as the Code Memory tick.

Permanent suppression was rejected because it blocks late mechanisms; no filtering was rejected
because it leaves the repetition problem unchanged; origin-only validation was rejected because a
presentation in one checkout could mask different code in another. The 90-day / 10 000-fingerprint
bounds and daily review interval remain experimental parameters, not evidence of token savings or
cost parity. Reset-learning erases the history. The daily review can increase proposer calls, and
flag-off remains the immediate rollback.
