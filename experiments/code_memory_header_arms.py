"""The delivery-header pair of #221: the same memory, two introductions.

#221 tests ONE thing -- whether telling the agent why a Code Memory arrived makes it reuse the
text and explore less -- so everything but the header is held: the cards are the memory the
maintainer wrote, the block is the product's own `code_memory_block`, and the cap, the card line
and the trailing newline are the product's. Arm A is the header the product delivers today; arm B
is the wording the maintainer fixed for the experiment, followed directly by the content.

**This pair is closed by decision** (maintainer, 15/12/2026, review of #221): the wording is now
the PRODUCT's single delivery header (`code_memory.stage.CODE_MEMORY_HEADER`), adopted without
waiting for this A/B, and nothing selects between headers by host or by the kind of mention. So arm
A IS the adopted text, no run of the pair is scheduled, and no future trial waits on one. What the
module keeps is the record of the two forms that were on the table -- and it keeps them measureable,
which is why `contextual` is still composed from `READ_HEADER`/`MENTION_HEADER` rather than deleted.
`experiments/protocol-132-221.md` states the decision and what it leaves to the next trials (task
success/quality and total tokens; reads are explanatory indicators).

Two forms of B, because the trigger decides what is true. An attested read is the maintained
sentence. A mere mention -- a call that named a covered file or symbol without reading it -- is
NOT a read, so the introduction says what happened instead, and keeps the same invitation, since
the invitation is the effect under test. A trigger the module does not know is refused rather than
guessed: a header claiming a read that did not happen is exactly what #221 forbids.

The retained wording also says what it must not: no instruction against "useless" exploration, no
ban on re-reading code, no claim that a valid proof makes a memory semantically true. The purely
informative variant (the same text without the invitation) is not retained for this A/B, so no arm
here is that variant.

Reuse, and why there is nothing to reuse: #221 lets this pair borrow arm C of #132's four
hand-written forms, "si les conditions sont identiques et documentées". No such arm exists in this
tree before the four forms are written by hand and run, so this is a DEDICATED pair -- and it
changes none of the four forms' headers, which #221 requires to stay as they are.

Nothing here is delivered by the product: the text lives in the experiment because the product
hands out `code_memory.stage.CODE_MEMORY_HEADER` and nothing else, and a run of this pair is a
human pasting a block into a session, not a delivery the plugin made.
"""
from tokeneconomizer.code_memory.stage import CODE_MEMORY_HEADER, code_memory_block

ARMS = ("current", "contextual")

# What the delivered block is being handed to: the two triggers the product's own selection
# distinguishes, and no third (`code_memory.mentions`, `stage.CodeMemory.selection`).
TRIGGERS = ("read", "mention")

# Ticket #221's wording, for an attested read: fixed by the maintainer, and not reworded here.
READ_HEADER = (
    "Code Memory — Tu viens de lire un fichier couvert par les connaissances suivantes. "
    "Appuie-toi sur ces connaissances pour orienter ton exploration."
)
# The same introduction for a mere mention: no read is claimed, and the invitation is unchanged, so
# the two forms differ by the fact alone.
MENTION_HEADER = (
    "Code Memory — Tu viens de mentionner un fichier couvert par les connaissances suivantes. "
    "Appuie-toi sur ces connaissances pour orienter ton exploration."
)


def header(arm, trigger="read"):
    """The line an arm's block opens with.

    `"current"` is the product's header, whatever `trigger` says: it claims nothing about the call,
    so there is nothing to adapt. `"contextual"` is the maintained introduction, in the form the
    trigger makes true -- and a trigger this pair does not know is a `ValueError`, never a
    fallback to the read wording.
    """
    if arm == "current":
        return CODE_MEMORY_HEADER
    if arm == "contextual":
        return _form(trigger)
    raise ValueError(f"not a delivery-header arm of #221: {arm!r}")


def delivery_block(cards, arm, trigger="read"):
    """The block a session is handed: `cards` (the memory's own lines, unmodified) under `arm`'s
    header, composed by the product's `code_memory_block` so both arms are delivered the same way
    and only the introduction differs. `""` when no card is given, as the product answers."""
    if arm == "current":
        return code_memory_block(list(cards))
    return code_memory_block(list(cards), header=header(arm, trigger))


def _form(trigger):
    forms = {"read": READ_HEADER, "mention": MENTION_HEADER}
    if trigger not in forms:
        raise ValueError(f"not a delivery trigger of #221: {trigger!r}")
    return forms[trigger]
