"""The arms of #132's two creation-prompt comparisons: what each changes, and what it holds.

#132 asks for two SEPARATE reports, and this module is the second one plus the ticket's own
separate A/B:

  * the creation prompt as the product writes it, against the same prompt with the two additions
    spec #122 froze (`CREATION_ARMS`);
  * the proposer as #220 leaves it, against the same proposer with the two-distinct-symbols
    threshold (`PROPOSER_ARMS`).

Nothing here selects: the digest is the product's own window, rendered by the product's own
`distiller.digest_sections`, so a prompt effect is never read with a selection effect inside it
(`replay_digest_variants` carries those arms). The two comparisons never carry each other's text
either, because the ticket's third criterion is that selection, prompt and threshold stay three
distinct effects.

Both arms of both comparisons are composed at call time from ONE
`distiller.proposal_instructions` and ONE `proposer_catalogue`, so the proposer version is frozen
by construction -- the one the installed product carries, post-#220, never a copy -- and the
catalogue is the product's, test-code exclusion included, once for both arms.
`proposer_version` is the fingerprint a run records of that shared text.

The arms are text and nothing else: no model call, no state, no clock, no storage. `main` renders
them over one recorded session so a reader can see the two prompts before anyone spends anything.

Everything frozen here lives in the experiment because the product does not deliver it:
`tokeneconomizer/` carries neither addition, and `test_code_memory_creation_arms.py` asserts it.
"""
import argparse
import hashlib

from tokeneconomizer.code_memory.digest import Digest, session_unit
from tokeneconomizer.code_memory.distiller import digest_sections, proposal_instructions
from tokeneconomizer.code_memory.stage import CodeMemory, code_memory_tokens

# Spec #122, Implementation Decisions: the two additions, frozen word for word. They are activable
# in the experiment alone, never by default, and the second is separable because #122 story 24 has
# the report say whether it duplicates the first.
ADDITIONS = (
    "Prefer mechanisms whose knowledge would save a future agent unnecessary exploration, "
    "reasoning or mistakes.",
    "Capitalize on any well-grounded discovery that could help avoid unnecessary exploration "
    "or mistakes, even if it is rare or observed only once.",
)

# #132's separate proposer A/B: arm B is arm A plus this ONE instruction, and nothing else. The
# clauses are the ticket's requirements, in the product prompt's own imperative register.
TWO_SYMBOL_INSTRUCTION = (
    "Relate at least two distinct symbols in every candidate: each of them is named in `sources` "
    "and each is covered by a valid symbol proof. If no relevant functional relation between two "
    "symbols can be demonstrated, return an empty facts list: a monosymbol explanation is not a "
    "candidate here. Never name a symbol the retained observations do not show, and never group "
    "unrelated symbols to reach the threshold. Cover every symbol the explanation depends on, "
    "not only the first two."
)

CREATION_ARMS = ("current", "with-additions")
PROPOSER_ARMS = ("monosymbol", "multisymbol")

# Where an arm's own text goes: after the standing rules, before the digest's first section. One
# insertion point for both comparisons, so a diff between two prompts is the experiment's text.
_BREAK = "\n\n"


def additions_text(additions=ADDITIONS):
    """The frozen additions an arm carries, as the one block they are in the spec: the sentences in
    their order, separated by a blank line."""
    additions = tuple(additions)
    unknown = [sentence for sentence in additions if sentence not in ADDITIONS]
    if unknown:
        raise ValueError(f"not an addition of #122: {unknown[0]!r}")
    return _BREAK.join(additions)


def digest_text(code_memory):
    """The digest half of the prompt, from the product's stage: the ONE window every arm renders, so
    the comparison is of prompt text and not of what the window kept."""
    return digest_sections(code_memory.digest.view())


def creation_prompt(code_memory, arm, additions=ADDITIONS):
    """The creation prompt arm `arm` sends the proposer.

    `"current"` is the product's prompt byte for byte -- the control ignores `additions`, because
    an arm carrying text under the control's name would not be a control. `"with-additions"` is
    that same prompt with the frozen additions inserted once, after the standing rules and before
    the digest; `additions` selects which of them an arm carries (both, unless a report asks about
    one sentence alone).
    """
    if arm == "current":
        return _composed(code_memory, "")
    if arm == "with-additions":
        return _composed(code_memory, additions_text(additions))
    raise ValueError(f"not a creation arm of #132: {arm!r}")


def proposer_prompt(code_memory, arm):
    """The prompt the separate proposer A/B sends, arm `arm`, at the same digest.

    `"monosymbol"` is the control: the product's proposer unchanged, monosymbol explanations
    allowed. `"multisymbol"` adds `TWO_SYMBOL_INSTRUCTION` at the same insertion point the creation
    additions use, and changes nothing else.
    """
    if arm == "monosymbol":
        return _composed(code_memory, "")
    if arm == "multisymbol":
        return _composed(code_memory, TWO_SYMBOL_INSTRUCTION)
    raise ValueError(f"not a proposer arm of #132: {arm!r}")


def proposer_version(code_memory):
    """The proposer version both arms of both comparisons send: the `sha256` of the product's own
    standing rules over the product's own catalogue. A run records it beside its results, which is
    what makes "frozen after #220" checkable rather than asserted."""
    rules = proposal_instructions(code_memory.repo, code_memory.proposer_catalogue())
    return hashlib.sha256(rules.encode("utf-8")).hexdigest()


def _composed(code_memory, extra):
    """The product's prompt with `extra` inserted at the one seam, `""` for the control."""
    rules = proposal_instructions(code_memory.repo, code_memory.proposer_catalogue())
    if extra:
        rules = rules + _BREAK + extra
    return rules + digest_sections(code_memory.digest.view())


def symbol_report(view, proposal):
    """What the digest offered against what the proposal cited: the two ways a candidate can miss,
    counted apart, as #132 requires.

    `offered` maps each qualified name the digest presents to the refs it is citable under, and
    `cited` maps each ref the proposal returned to the symbols it named on it. A returned name
    answers to an offered one when it IS that qualified name, or when it is a short name exactly
    one offered name ends with -- the product's own rule for a short citation, applied here to a
    name and not to a proof, so this reports a citation and never admits one. `not_cited` is an
    offered name no returned name answers to ("available but the proposer did not cite it"), and
    `unattested` is a returned name no offered name answers to ("this digest never showed it").
    """
    offered = {}
    for entry in view.get("excerpts") or ():
        for symbol in entry.get("symbols") or ():
            refs = offered.setdefault(symbol, [])
            refs.extend(ref for ref in entry.get("refs") or () if ref not in refs)
    cited = {}
    for source in (proposal or {}).get("sources") or ():
        if not isinstance(source, dict):
            continue
        names = cited.setdefault(source.get("ref"), [])
        if isinstance(source.get("symbol"), str) and source["symbol"]:
            names.append(source["symbol"])
    returned = {name for names in cited.values() for name in names}
    answered = {name for name in offered if _answers(name, returned, offered)}
    return {"offered": offered,
            "cited": {ref: sorted(names) for ref, names in cited.items()},
            "not_cited": sorted(name for name in offered if name not in answered),
            "unattested": sorted(name for name in returned
                                 if not _is_offered(name, offered))}


def _is_offered(name, offered):
    """Whether a returned name designates something the digest offered."""
    if name in offered:
        return True
    siblings = _short_matches(name, offered)
    return "." not in name and len(siblings) == 1


def _answers(name, returned, offered):
    """Whether some returned name designates the offered name `name`."""
    if name in returned:
        return True
    short = name.rsplit(".", 1)[-1]
    return short in returned and len(_short_matches(short, offered)) == 1


def _short_matches(short, offered):
    """The offered names a short name could designate: the ones whose last dotted segment it is."""
    return [name for name in offered if name.rsplit(".", 1)[-1] == short]


def main(argv=None):
    """Render the arms over one recorded session, offline: the prompt each would send, its cost, and
    the shared proposer version. Nothing is paid, written or stored."""
    parser = argparse.ArgumentParser(description="Render #132's creation-prompt arms, offline.")
    parser.add_argument("transcript", help="a finished session, in the host's own format")
    parser.add_argument("--root", default=".", help="the checkout the session read")
    parser.add_argument("--repo", default="repo", help="the repository the prompt names")
    parser.add_argument("--iid", default="s0", help="the session's id in the digest")
    parser.add_argument("--host", default="claude", help="the reader of that transcript")
    args = parser.parse_args(argv)
    digest = Digest()
    digest.absorb(session_unit(args.transcript, args.root, args.iid, host=args.host))
    stage = CodeMemory(args.repo, runner=None, model="offline")
    stage.digest = digest
    stage.workspace = args.root
    arms = {f"creation:{arm}": creation_prompt(stage, arm) for arm in CREATION_ARMS}
    arms.update({f"proposer:{arm}": proposer_prompt(stage, arm) for arm in PROPOSER_ARMS})
    shared = digest_text(stage)
    print(f"proposer version {proposer_version(stage)}")
    for name, prompt in arms.items():
        print(f"{name:24} {len(prompt):6} chars {code_memory_tokens(prompt):5} tokens "
              f"(digest {len(shared)} chars)")
    control = arms["creation:current"]
    for name, prompt in arms.items():
        print(f"{name:24} +{len(prompt) - len(control):5} chars over the control")


if __name__ == "__main__":   # pragma: no cover - the operator's own entry point
    main()
