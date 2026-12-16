"""The delivery header, and the one experimental wording of it (ticket #115).

Pre-agreed test seams:

  1. `code_memory.stage.code_memory_block` and `Code Memory.selection`: the text a tool call's
     result is answered with, header included;
  2. the plugin's settings: the variant has no key, so nobody can switch it on.

What is pinned: the product's header, byte for byte, and the `header` seam beside it -- a
caller can NAME the text #107 validated, and naming it changes the header and nothing else:
the same cards in the same order, admitted and ranked by the same rules, cut by the same
token cap. A caller that names nothing gets the product's header back whatever another caller
did before it. The variant text itself is NOT the package's: it lives in the experiment that
A/Bs it (`te_bench`), so no install ships a claim it does not deliver.

The plugin's own path never names it -- the hook tests (`tests/test_code_memory_vibe.py`,
`tests/test_code_memory_pi.py`, ...) deliver the product's block through the real dispatcher and
this change leaves them byte-identical. What the variant buys is measured by an experiment
(`experiments/tests/test_code_memory_delivery_header_ab.py` pins the arm side), never by a
setting or a default.

Expected values are literals: the two header texts from the ticket and the spec, the rendered
card lines as `- "…"`, and the token counts of those strings' lengths.
"""
import json

import tokeneconomizer.code_memory.stage as stage_module
from tokeneconomizer.code_memory.stage import (CODE_MEMORY_HEADER, code_memory_block,
                                            code_memory_tokens)
from tokeneconomizer.plugin import config as plugin_config
from tests.test_code_memory_workflow import named_mentions, observed_stage

# The header every caller inside `tokeneconomizer/` delivers: the maintainer's wording of
# 15/12/2026 (#221), in the product's English, and the only one it delivers.
PRODUCT_HEADER = ("You're exploring this part of the code. "
                  "Use the following knowledge from previous sessions to guide your exploration.")
# The variant, as the spec wrote it: punctuation included, and no claim of a semantic check
# or of exhaustiveness -- it says what delivery does (the sources' contracts were re-verified
# against this checkout before the block was handed over). It opens with the product's own header
# and differs by the claims that follow it, which is what #115's A/B measured.
VARIANT_HEADER = (PRODUCT_HEADER + "\n"
                  "The source contracts backing this Code Memory were revalidated against this "
                  "checkout before delivery. Use relevant Code Memory to avoid repeating "
                  "exploration of the covered mechanism. Read code for details it omits, "
                  "contradictions, or after relevant changes.")
ALPHA, BETA = "a.py holds alpha", "b.py holds beta"
TWO_CARDS = PRODUCT_HEADER + '\n- "%s"\n- "%s"\n' % (ALPHA, BETA)


def cards_stage(root):
    """A stock holding two cards, one per file, each admitted against its own complete read
    of that file in session `s0`. Returns the stage."""
    root.mkdir(parents=True, exist_ok=True)
    (root / "a.py").write_text("def alpha(): return 1\n")
    (root / "b.py").write_text("def beta(): return 1\n")
    stage = observed_stage(root, names=("a.py", "b.py"))
    for n, (card_id, text) in enumerate((("alpha", ALPHA), ("beta", BETA))):
        assert stage._admit({"id": card_id, "claim": text, "injection": text,
                             "sources": [{"ref": f"s0/0.{n}", "symbol": card_id}]}) == (
            True, "admitted")
    return stage


# ---- seam 1: the block the model is handed -------------------------------------------------

def test_the_product_header_is_the_recorded_default():
    """The default block, byte for byte: the header every install has always received, then
    one line per card -- and nothing at all when no card fits."""
    assert CODE_MEMORY_HEADER == PRODUCT_HEADER
    assert code_memory_block(['- "%s"' % ALPHA]) == PRODUCT_HEADER + '\n- "%s"\n' % ALPHA
    assert code_memory_block([]) == ""


def test_the_package_carries_no_wording_it_does_not_deliver():
    """#115 replaces the header text and only the header text: the wording is the spec's, and
    the product's own header stays where it was. The variant itself is the experiment's -- it
    lives beside the A/B that measures it, so the package never ships a claim no install
    delivers; what the package offers is the `header` seam a caller NAMES."""
    assert VARIANT_HEADER != CODE_MEMORY_HEADER
    assert not hasattr(stage_module, "TRUST_HEADER")
    source = open(stage_module.__file__, encoding="utf-8").read()
    assert "revalidated against this checkout" not in source


def test_naming_the_variant_changes_the_header_and_nothing_else(tmp_path):
    """Same stage, same mentions: the variant's block costs the product's block with another
    header -- the same cards, rendered the same way, in the same rank order."""
    stage = cards_stage(tmp_path)
    mentions = named_mentions(stage, "cat a.py b.py")

    product_text, product_chosen = stage.selection(mentions=mentions)
    variant_text, variant_chosen = stage.selection(mentions=mentions, header=VARIANT_HEADER)

    assert product_text == TWO_CARDS
    assert variant_text == VARIANT_HEADER + product_text[len(PRODUCT_HEADER):]
    assert [(fact.injection, signal) for fact, signal in variant_chosen] == \
           [(fact.injection, signal) for fact, signal in product_chosen]
    assert [fact.injection for fact, _signal in product_chosen] == [ALPHA, BETA]


def test_a_card_is_admitted_or_refused_by_the_same_rules_with_the_variant(tmp_path):
    """The header is a rendering choice, never an input to eligibility: the same candidate is
    admitted on a stage that will deliver the variant, the same bad one is refused with the
    same reason, and the conversation's allowance is filled the same way (`given`)."""
    product = cards_stage(tmp_path / "product")
    variant = cards_stage(tmp_path / "variant")
    bad = {"id": "bad", "claim": "nowhere", "injection": "nowhere",
           "sources": [{"ref": "s9/0.0"}]}
    assert product._admit(bad) == variant._admit(bad) == (False, "out-of-digest")
    injected = sorted(fact.injection for fact in product.facts.values())
    assert injected == sorted(fact.injection for fact in variant.facts.values())
    assert injected == [ALPHA, BETA]

    given = []
    text, chosen = variant.selection(
        mentions=named_mentions(variant, "cat a.py b.py"), given=given,
        header=VARIANT_HEADER)
    assert text.startswith(VARIANT_HEADER)
    assert given == [fact.id for fact, _signal in chosen]
    assert [fact.injection for fact, _signal in chosen] == [ALPHA, BETA]


def test_the_token_cap_cuts_the_same_way_in_both_arms(tmp_path):
    """The cap is the whole block's token count, header included, in both arms -- the same
    greedy cut, not a second budget.

    Lengths here are arithmetic on the literals above: the product's header is 117 characters,
    each card line is `- "…"`, so its one-card block is 35 tokens and its two-card block 40;
    the variant's header is 376 characters, so its blocks are 100 and 105. At 102 tokens both
    arms keep exactly what fits: the product's two cards, and the variant's first only --
    which is the product's own first card, never a different one."""
    stage = cards_stage(tmp_path)
    mentions = named_mentions(stage, "cat a.py b.py")

    product_text, product_chosen = stage.selection(mentions=mentions, max_tokens=102)
    variant_text, variant_chosen = stage.selection(mentions=mentions, max_tokens=102,
                                                   header=VARIANT_HEADER)

    assert product_text == TWO_CARDS
    assert code_memory_tokens(product_text) == 40
    assert variant_text == VARIANT_HEADER + '\n- "%s"\n' % ALPHA
    assert code_memory_tokens(variant_text) == 100
    assert code_memory_tokens(product_text) <= 102 and code_memory_tokens(variant_text) <= 102
    assert [fact.injection for fact, _signal in product_chosen] == [ALPHA, BETA]
    assert [fact.injection for fact, _signal in variant_chosen] == [ALPHA]


def test_the_default_block_is_unchanged_by_an_earlier_variant_call(tmp_path):
    """The header is an argument, never module state: after a variant selection on the same
    stage, the next default selection is the recorded block again, and so is a fresh
    stage's."""
    stage = cards_stage(tmp_path)
    mentions = named_mentions(stage, "cat a.py b.py")

    first, _ = stage.selection(mentions=mentions)
    stage.selection(mentions=mentions, header=VARIANT_HEADER)
    again, _ = stage.selection(mentions=mentions)
    fresh_stage = cards_stage(tmp_path / "fresh")
    fresh, _ = fresh_stage.selection(
        mentions=named_mentions(fresh_stage, "cat a.py b.py"))

    assert first == again == TWO_CARDS
    assert fresh == TWO_CARDS


# ---- seam 2: the settings ---------------------------------------------------------------

def test_no_setting_can_choose_the_delivery_header(tmp_path):
    """Nothing a user can write reaches the header: the plugin's environment vocabulary has no
    header key, and a config file naming one is refused as unknown. The variant is the
    experiment's, not an install's."""
    assert not [var for var in plugin_config._ENV if "HEADER" in var.upper()]
    (tmp_path / "config.json").write_text(json.dumps({"code_memory_header": "trust"}))
    cfg = plugin_config.load_config(str(tmp_path), env={"TE_CODE_MEMORY_HEADER": "trust"})
    assert cfg.warnings == [f"global {tmp_path / 'config.json'}: unknown key 'code_memory_header'"]
    assert not [name for name in dir(cfg) if "header" in name.lower()]


def test_relation_note_only_attests_named_declarations_and_uses_spare_space(tmp_path):
    (tmp_path / "a.py").write_text("def alpha(): return beta()\n")
    (tmp_path / "b.py").write_text("def beta(): return 1\n")
    stage = observed_stage(tmp_path, names=("a.py", "b.py"))
    sources = [{"ref": "s0/0.0", "symbol": "alpha"},
               {"ref": "s0/0.1", "symbol": "beta"}]
    for claim in ("alpha returns beta()", "alpha delegates"):
        assert stage._admit({"id": claim, "claim": claim, "sources": sources}) == (
            True, "admitted")
    mentions = named_mentions(stage, "cat a.py")
    plain = code_memory_block(['- "alpha returns beta()"', '- "alpha delegates"'])
    text, chosen = stage.selection(mentions)
    assert len(chosen) == 2
    assert 'Declaration fingerprints match for ["alpha", "beta"]. Relation inferred.' in text
    assert text.count("skip redundant reads") == 1
    assert text.endswith('- "alpha delegates"\n')
    assert stage.selection(mentions, max_tokens=code_memory_tokens(plain)) == (plain, chosen)
    (tmp_path / "b.py").write_text("def beta(): return 2\n")
    assert stage.selection(mentions) == ("", [])
