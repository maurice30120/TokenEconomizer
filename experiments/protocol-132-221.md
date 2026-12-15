# The small experiments of #132 and #221 — preparation only

Nothing here has been run. There has been no model call, no session and no spend: this page
records the arms that are ready, what each one changes, what it must hold constant, and what a
human still has to do before a run. Any execution — even one cheap session — needs its own
agreement on the model and a ceiling (#132, #221: *« Aucun appel payant sans accord »*).

Four effects are in play and the preparation keeps them apart: **selection** (the digest variants
of #130, untouched here), the **creation prompt** with its two frozen additions (#132, first
comparison), the **proposer threshold** (#132's separate A/B), and the **delivery header** (#221).
No arm of one carries the text of another, and `experiments/tests/test_code_memory_creation_arms.py` and
`.../test_code_memory_contextual_header_ab.py` assert it.

## Where the arms live

| what | module | text |
| --- | --- | --- |
| #132 creation prompt, A and B | `code_memory_creation_arms.py` (`CREATION_ARMS`) | `ADDITIONS`, frozen word for word from spec #122 |
| #132 proposer threshold, A and B | `code_memory_creation_arms.py` (`PROPOSER_ARMS`) | `TWO_SYMBOL_INSTRUCTION` |
| #221 delivery header, A and B | `code_memory_header_arms.py` (`ARMS`, `TRIGGERS`) | `READ_HEADER`, `MENTION_HEADER` |
| citable-versus-cited report | `code_memory_creation_arms.symbol_report` | — |

Nothing in `tokeneconomizer/` carries any of this text, and a test says so: the product's default
path — prompt, header, block, admission, delivery rules — is unchanged.

## #132 — the creation prompt, at constant digest

Arm A is the product's prompt byte for byte (`creation_prompt(cm, "current")` is
`cm._proposal_prompt()`); arm B is that same prompt with the two additions inserted once, after
the standing rules and before the digest's first section.

| arm | changes | holds constant |
| --- | --- | --- |
| A — current prompt | nothing; the control | digest, catalogue, model, parameters, cadence, state |
| B — with additions | one block of two sentences, at one insertion point | the same digest and catalogue, rendered by the same `proposal_instructions` + `digest_sections` |

`additions=ADDITIONS[:1]` gives the first sentence alone, which is what the report needs to say
whether the second duplicates the first (#122 story 24) — an observation, not a third arm.

Both arms are composed from ONE `distiller.proposal_instructions` over ONE
`proposer_catalogue()`, so the proposer version is the installed product's (post-#220, its
symbol qualification included), identical in both arms by construction.
`proposer_version(stage)` records the `sha256` of that shared text; a report states it, so a run
made before #220 lot 4 landed is visible as such instead of being called "the frozen version".

Render both arms over one recorded session, with no model call:

```bash
PYTHONPATH=experiments:. python3 experiments/code_memory_creation_arms.py SESSION.jsonl --root CHECKOUT
```

## #132 — the proposer threshold, a separate A/B

Same digests as each other, same model, parameters, initial catalogue, quota and budget; the two
arms differ by one instruction and nothing else. Test code is excluded once, by the product, for
both (#220's exclusion), which a test pins rather than restates.

| arm | changes | holds constant |
| --- | --- | --- |
| A — monosymbol | nothing; the control (monosymbol memories allowed) | digest, catalogue, model, parameters, quota, budget, test-code exclusion |
| B — multisymbol | one instruction: at least two distinct symbols, each in `sources` and each covered by a valid symbol proof; zero facts when no relation is demonstrable; no artificial grouping, no invented symbol, every symbol the explanation needs | the same |

`symbol_report(view, proposal)` is what the report needs to keep #132's distinction: `not_cited`
is a symbol the digest offered and the proposer ignored, `unattested` is a symbol the proposer
named and the digest never showed. It projects names, it admits nothing — a name the digest lists
can still be refused at admission for the read it cites.

The per-memory figures of the two reports cost nothing: rejected candidates and their reasons are
the admission verdicts the run already records, the injectable text's length is
`stage.code_memory_tokens` on the text the product would deliver, and the rest — relation
accuracy, concision, artificial grouping, useful monosymbol discoveries lost in B — is the blind
judge's reading of the text against the code observed. No counter is added anywhere.

Do not rebuild a digest: use the recorded artifacts of an authorised series (#217/#219), as #132
requires, never the final stock.

## #221 — the delivery header, at constant memory

Arm A is the header the product delivers today; arm B is the maintained introduction, followed
directly by the same cards. `delivery_block(cards, arm)` composes both with the product's own
`code_memory_block`, so the block, the card line and the trailing newline are the product's, and
the two arms differ by the introduction alone.

| arm | changes | holds constant |
| --- | --- | --- |
| A — current header | nothing; the control | the memory text, the task, model, initial state, starting read, parameters |
| B — contextual header | the introduction only (`READ_HEADER`) | the same, plus the invitation being tested |

Two forms of B, chosen by the trigger, because the trigger decides what is true: an attested read
(`"read"`) uses the maintained sentence; a mere mention (`"mention"`) says a file was mentioned and
claims no read (`MENTION_HEADER`), keeping the same invitation. An unknown trigger raises rather
than falling back to the read wording. The retained wording instructs no avoidance of "useless"
exploration, forbids no re-reading, and presents a valid proof as no guarantee of semantic truth —
all three are asserted.

This pair is **dedicated**, not borrowed: #221 allows reusing arm C of #132's four hand-written
memories only if its conditions are identical and documented, and no such arm exists in this tree
before the four forms are written and run. The four forms' headers stay as #132 fixes them.

## What a human still does

1. Choose the single small task, the commit, the model, and the starting file; read it in every
   session, and disable Code Memory and Micro-skills so nothing is injected or learned.
2. Write the hand-written memory texts of #132 (B, C, D) from the starting code alone — exact
   qualified symbols, no solution, no hidden tests — and fix card C before the #221 pair so the
   header is the only thing that varies.
3. Deliver each text by hand in an existing channel, in the same turn position, and keep the text
   actually received with its moment. Do not simulate an admission proof.
4. Read what is already recorded: code tokens returned by reads, including the files other than
   the one that triggered the delivery (#110's counters and the native traces), distinct files,
   re-reads, total tokens including the new header's cost, turns, and the same grader's verdict.
   No new counter, no new storage.
5. Evaluate blind and outside the code: one external judge, the same for every arm, given the code
   observed and the delivered text. Keep unfavourable and null results.
6. Bring the results to the maintainer. Without a demonstrated gain the recommendation is to keep
   today's prompt and header; adopting anything is a separate ticket with its own minimal diff.

Four runs at most for the first #132 exploration, and the initial reads belong to the task's
balance rather than to any injection's effect. One run is a signal, not statistical evidence, and
the hand delivery is not a validation of the plugin's own injection.

One known limit of the #221 pair, to state in its report rather than paper over: the maintained
wording is in French and the product's header is in English, so the two arms differ by the whole
introduction — its language included — and not by its reason alone. Reading the B arm as "the
effect of explaining why", with the language held, would be a different pair, and #221 does not
authorise one.
