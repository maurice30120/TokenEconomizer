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


def symbol_report(digest, proposal, root=""):
    """What each digest ref offered a citation, against what the proposal actually cited: the ways
    a candidate can miss, counted apart, as #132 requires.

    `digest` is the product's `Digest` the proposer read -- or, for a caller that kept only what it
    rendered, that view (`view()`); a view alone cannot say what a ref proves, so its verdicts are
    `undecided` rather than guessed. Everything else is the product's own: a citation is resolved
    by `Digest.evidence`, the very call admission makes, and a pair is offered when `evidence`
    resolves it. Nothing here admits, ranks or proofs anything twice.

    The report is REF-SCOPED on purpose. A qualified name is not a declaration: `a.py` and `b.py`
    may both declare `Store.read`, on two versions, and a name-keyed table would merge them -- and
    then credit `{ref: a, symbol: Store.read}` with a citation the `b.py` ref never made. So
    `offered` is `{ref: [names]}`, `cited` is what the raw proposal returned per ref, and
    `verdicts` carries one line per citation:

      * `cited` / `cited-short` -- it designates a declaration that ref proves, under its
        qualified name, or through the product's short-name rule applied inside that ref;
      * `presented-elsewhere` -- the digest showed it, but on another ref: the wrong ref, the
        ticket's first trap;
      * `absent` -- no ref shows it at all;
      * `ambiguous` -- several declarations of that ref answer to the short name;
      * `unresolvable` -- the ref's file yields no readable declaration;
      * `unknown-ref` / `out-of-digest` -- the ref is not one the catalogue showed, or not one a
        proposal may cite;
      * `no-symbol` -- the source names no declaration (`symbol-needed`);
      * `undecided` -- only a view was given, so the ref's declarations are not available.

    `not_cited` is every `(ref, name)` the digest offered that no citation answered -- what #132
    reads as "available and not cited", with no implied obligation: a symbol the digest did not need
    to cover is not an omission. `unattested` is the citations designating nothing the digest ever
    showed. Two homonym declarations stay two lines, and one of them being cited never answers for
    the other.
    """
    view, digest = (digest.view(), digest) if hasattr(digest, "evidence") else (digest, None)
    offered, undecided = _offered(digest, view, root)
    cited = {}
    verdicts = []
    for source in (proposal or {}).get("sources") or ():
        if not isinstance(source, dict):
            continue
        ref = source.get("ref")
        symbol = source.get("symbol") if isinstance(source.get("symbol"), str) else None
        names = cited.setdefault(ref, [])
        if symbol:
            names.append(symbol)
        verdict, resolved = _verdict(digest, view, offered, ref, symbol, root)
        verdicts.append({"ref": ref, "symbol": symbol, "verdict": verdict,
                         "resolved": resolved})
    cited = {ref: sorted(names) for ref, names in cited.items()}
    answered = {(line["ref"], line["resolved"]) for line in verdicts
                if line["verdict"] in ("cited", "cited-short")}
    return {"offered": {ref: sorted(names) for ref, names in offered.items()},
            "cited": cited,
            "verdicts": verdicts,
            "counts": {verdict: sum(1 for line in verdicts if line["verdict"] == verdict)
                       for verdict in dict.fromkeys(line["verdict"] for line in verdicts)},
            "undecided": undecided,
            "not_cited": sorted([{"ref": ref, "symbol": name}
                                 for ref, names in offered.items() for name in names
                                 if (ref, name) not in answered],
                                key=lambda pair: (pair["ref"] or "", pair["symbol"])),
            "unattested": [line for line in verdicts
                           if line["verdict"] in ("absent", "unresolvable")]}


def _offered(digest, view, root):
    """`({ref: [name]}, undecided)`: what each ref can cite, per the catalogue, and only where the
    digest agrees.

    An entry that aggregates a complete read with partial ones shows the whole file's declarations
    beside every ref it holds, and a region the walk read in pieces shows each piece's own. So a
    name is credited to a ref only when `evidence` resolves THAT pair, and a fragment's symbols are
    never spread over its sibling's refs. Handed a view alone, `evidence` is not available: a
    region carrying one ref is unambiguous and is credited, and a region carrying several is
    `undecided` -- the association a view cannot show is never invented."""
    offered, asked, undecided = {}, {}, []

    def citable(ref, name):
        if (ref, name) not in asked:
            proof, _session, _origin, reason = digest.evidence({"ref": ref, "symbol": name}, root)
            asked[ref, name] = proof is not None and reason is None
        return asked[ref, name]

    def add(ref, name):
        names = offered.setdefault(ref, [])
        if name not in names:
            names.append(name)

    for entry in view.get("excerpts") or ():
        regions = (entry.get("fragments") or [{"refs": entry.get("refs"),
                                               "symbols": entry.get("symbols")}])
        for region in regions:
            refs = list(region.get("refs") or ())
            for ref in refs:
                for name in region.get("symbols") or ():
                    if digest is None:
                        if len(refs) == 1:
                            add(ref, name)
                        elif {"ref": ref, "symbol": name} not in undecided:
                            undecided.append({"ref": ref, "symbol": name})
                    elif citable(ref, name):
                        add(ref, name)
    return offered, undecided


def _verdict(digest, view, offered, ref, symbol, root):
    """`(verdict, resolved)`: what one citation of the raw proposal is, per `symbol_report`."""
    if not symbol:
        return "no-symbol", None
    if ref not in offered:
        # The ref the catalogue never showed is the first trap; a ref it showed but that proves
        # nothing citable is the same answer for the citation.
        return ("unknown-ref" if not _shows(view, ref) else "out-of-digest"), None
    if digest is None:
        return "undecided", None
    proof, _session, _origin, reason = digest.evidence({"ref": ref, "symbol": symbol}, root)
    if proof is not None:
        resolved = proof.get("symbol")
        return ("cited" if resolved == symbol else "cited-short"), resolved
    if reason == "symbol-ambiguous":
        return "ambiguous", None
    if reason == "symbol-unresolvable":
        return "unresolvable", None
    if reason == "symbol-needed" or reason is None:
        return "no-symbol", None
    # The declaration is not this ref's. Whether the digest showed it elsewhere is what separates
    # the wrong ref from a name the digest never held -- asked of the other refs, never of the one
    # the proposal named.
    for other, names in offered.items():
        if other == ref:
            continue
        if symbol in names or ("." not in symbol
                               and any(name.rsplit(".", 1)[-1] == symbol for name in names)):
            return "presented-elsewhere", None
    return "absent", None


def _shows(view, ref):
    """Whether the catalogue showed this ref at all, whatever it proves."""
    for entry in view.get("excerpts") or ():
        regions = entry.get("fragments") or [entry]
        for region in regions:
            if ref in (region.get("refs") or ()):
                return True
    return False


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
