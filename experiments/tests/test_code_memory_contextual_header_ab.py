"""The delivery-header pair of ticket #221, at constant memory.

Pre-agreed test seam: the block a session is handed (`code_memory_header_arms.delivery_block`),
built by the product's own `code_memory.stage.code_memory_block` from the same cards in both arms.

What is pinned: arm A is the product's block, byte for byte; arm B is the maintainer's wording,
word for word, followed directly by the same cards -- so the two arms differ by the header alone;
a mere mention never claims a read happened and keeps the same invitation; the header asks for no
avoidance of "useless" exploration, forbids no re-read, promises no semantic truth from a valid
proof, and is never the purely informative variant; and no frozen word of it is in the package.

The maintained sentence is typed here from #221, not imported from the module under test.
"""
import re
from pathlib import Path

import code_memory_header_arms as header_arms
from tokeneconomizer.code_memory.stage import CODE_MEMORY_HEADER, code_memory_block

# Ticket #221, the wording the maintainer fixed for an attested read.
SPEC_HEADER = ("Code Memory — Tu viens de lire un fichier couvert par les connaissances "
               "suivantes. Appuie-toi sur ces connaissances pour orienter ton exploration.")
INVITATION = "Appuie-toi sur ces connaissances pour orienter ton exploration."

REPO = Path(__file__).resolve().parents[2]

# One hand-written memory, the same text in both arms: a card is whatever the product would send.
CARDS = ['- "DatabaseClient.runshell_db reads the database DatabaseClient.runshell opened"',
         '- "the store page lists the rows Store.read returns"']


# ---- criterion: one memory, two headers, nothing else -----------------------------------------

def test_the_control_arm_is_the_products_own_block():
    assert header_arms.ARMS == ("current", "contextual")
    assert header_arms.header("current") == CODE_MEMORY_HEADER
    assert header_arms.delivery_block(CARDS, "current") == code_memory_block(CARDS)


def test_the_contextual_arm_is_the_maintainers_wording_word_for_word():
    assert header_arms.header("contextual") == SPEC_HEADER
    assert header_arms.header("contextual", "read") == SPEC_HEADER


def test_the_two_arms_deliver_the_same_memory_text():
    """The A/B holds the memory constant (#221): after each header, the rest of the block is the
    same bytes -- the cards are not rewritten, reordered or trimmed by the arm."""
    current = header_arms.delivery_block(CARDS, "current")
    contextual = header_arms.delivery_block(CARDS, "contextual")
    assert contextual[len(SPEC_HEADER):] == current[len(CODE_MEMORY_HEADER):]
    for card in CARDS:
        assert contextual.count(card) == 1 and current.count(card) == 1


def test_the_block_is_the_products_own_composition():
    """No second renderer: the arm names a header to the product's block function, so the cap, the
    card line and the trailing newline are the product's whatever the header says."""
    assert header_arms.delivery_block(CARDS, "contextual") == code_memory_block(
        CARDS, header=SPEC_HEADER)


def test_the_code_memory_title_is_not_repeated():
    """#221: the introduction is followed by the content directly, never by a second title."""
    block = header_arms.delivery_block(CARDS, "contextual")
    assert "# Code Memory" not in block
    assert block.count("Code Memory") == 1


# ---- criterion: a mention is not a read ------------------------------------------------------

def test_the_mention_form_never_claims_a_read():
    mentioned = header_arms.header("contextual", "mention")
    assert mentioned != SPEC_HEADER
    assert not re.search(r"\b(lire|lu|lecture|relire|lues?)\b", mentioned, re.IGNORECASE)
    assert "mentionner" in mentioned


def test_both_forms_keep_the_same_invitation():
    """The invitation is what this A/B tests, so the factual adaptation of a mention cannot cost
    it -- and the purely informative variant is not the one retained (#221)."""
    assert header_arms.TRIGGERS == ("read", "mention")
    for trigger in header_arms.TRIGGERS:
        assert header_arms.header("contextual", trigger).endswith(INVITATION)


def test_an_unknown_trigger_is_refused_rather_than_guessed():
    """A block whose header claims a read that did not happen is the one thing #221 forbids, so
    the arm refuses a trigger it does not know instead of falling back to the read wording."""
    for wrong in ("", None, "read?", "mention/read"):
        try:
            header_arms.header("contextual", wrong)
        except ValueError:
            continue
        raise AssertionError(f"a {wrong!r} trigger was accepted")


# ---- criteria: what the header may not say ---------------------------------------------------

def test_the_header_neither_avoids_exploration_nor_forbids_re_reading():
    """#221 forbids both: no instruction against "useless" exploration, no ban on re-reading."""
    forbidden = ("inutile", "unnecessary", "évite", "evite", "avoid", "ne relis", "ne pas relire",
                 "do not read", "ne lis pas")
    for trigger in header_arms.TRIGGERS:
        text = header_arms.header("contextual", trigger).casefold()
        for phrase in forbidden:
            assert phrase.casefold() not in text, (trigger, phrase)


def test_the_header_never_presents_a_valid_proof_as_semantic_truth():
    """A valid contract proves bytes, not meaning (#132's review complement): the introduction
    claims no more than where the knowledge comes from."""
    for trigger in header_arms.TRIGGERS:
        text = header_arms.header("contextual", trigger).casefold()
        for phrase in ("preuve", "validé", "valide", "certifi", "garantie", "garantit", "proof",
                       "verified", "guarantee"):
            assert phrase not in text, (trigger, phrase)


# ---- criterion: the product's default path is untouched ---------------------------------------

def test_the_product_still_delivers_its_own_header():
    """Nothing here is reachable from the product: its header is unchanged, its block is unchanged,
    and the experimental wording exists in no module of the package."""
    assert CODE_MEMORY_HEADER != SPEC_HEADER
    assert code_memory_block(CARDS) == CODE_MEMORY_HEADER + "\n" + "\n".join(CARDS) + "\n"
    package = "\n".join(path.read_text(encoding="utf-8")
                        for path in sorted(REPO.glob("tokeneconomizer/**/*.py")))
    assert SPEC_HEADER not in package
    assert "Appuie-toi sur ces connaissances" not in package
