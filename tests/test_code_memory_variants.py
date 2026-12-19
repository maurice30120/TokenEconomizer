"""Variants of one mechanism, and no exact duplicate twice.

A Code Memory stands on the proofs the engine builds from the code it cites, and a shared stock can
hold several versions of that code at once. An explicitly requested revision therefore changes what
an entry says, not what it proves: on the same contract -- in any citation order -- it keeps that
entry's identity, while a candidate on another version of the code becomes a variant with an
identity of its own and leaves the entry another checkout still verifies exactly as it was. What is
refused is a second entry making the same description on an equivalent contract, anywhere in the
stock; the same description on other proofs, and two distinct mechanisms on the same proofs, are
both legitimate.

Comparison is over the contract alone: the fields a proof is verified by -- its path and hash, plus
a symbol's qualified name, language and analysis versions -- never the order the sources were cited
in and never the sessions or the checkout they were read in. There is one contract shape -- the six
fields of a single declaration -- and no file-proof branch; the observed-version identity a read
records beside the contract is not a contract and never enters the comparison.

The proposer reads the catalogue of every entry this checkout's code still proves: the whole stock,
with no Code Memory Allowance applied. An entry it cannot prove here is masked from that catalogue, as
it is masked from delivery, and kept.

The entry points are the ones Code Memory has: the fold that admits a proposal, the selection a
mention drives, and a hook call around them.
"""
import json
import threading
from pathlib import Path

import pytest

from tokeneconomizer.code_memory.proof import available_languages
from tokeneconomizer.code_memory.stage import CodeMemory
from tests.test_code_memory_share import cards, other_checkout, read_session
from tests.test_code_memory_workflow import fold_session, observed_stage, symbols_stage
from tests.test_live_hooks import env, repo  # noqa: F401  (the live hook fixtures)

HAS_PYTHON_GRAMMAR = ".py" in available_languages()


@pytest.fixture
def code_memory_on(env):
    """Code Memory on, and nothing else, so a fold or a hook call shows Code Memory alone."""
    return dict(env, TE_CODE_MEMORY="on", TE_MICROSKILLS="off", TE_LOOPGUARD="off",
                TE_TOOLPRUNE="off")


# The declaration each digest ref of these fixtures stands on: `source.py` declares
# `observed`, the `support.py` read beside it declares `support`. A complete read proves its
# declarations, so a source naming none is refused `symbol-needed` and no card is learned.
SYMBOLS = {"s0/0.0": "observed", "s0/0.1": "support", "s1/0.0": "observed",
           "s2/0.0": "observed", "s3/0.0": "observed"}


def candidate(refs=("s0/0.0",), fid="k", claim="Source is observed", injection=None,
              detector=None, symbols=SYMBOLS):
    """A proposal as the proposer writes one: the id it names, its description, and the digest
    refs it stands on -- no proof, which the engine builds from those refs.

    Each source names the declaration it is about, looked up in `symbols`.
    """
    sources = []
    for ref in refs:
        source = {"ref": ref} if isinstance(ref, str) else dict(ref)
        if isinstance(ref, str) and ref in symbols:
            source["symbol"] = symbols[ref]
        sources.append(source)
    return {"id": fid, "claim": claim,
            "injection": claim if injection is None else injection,
            "sources": sources,
            "detector": {"kind": "proof"} if detector is None else detector}


def ids_and_claims(stage):
    """The stock as the catalogue lists it: which identity makes which description."""
    return [(fact.id, fact.claim) for fact in stage.facts.values()]


# ---- a revision of the same contract -------------------------------------------------------
def test_a_revision_on_the_same_proofs_keeps_its_identity_whatever_the_citation_order(tmp_path):
    """The same contract stays one entry: two sources cited the other way round are the same
    contract, so the revision keeps the identity it was asked to revise."""
    (tmp_path / "source.py").write_text("def observed(): return 1\n")
    (tmp_path / "support.py").write_text("def support(): return 0\n")
    stage = observed_stage(tmp_path, names=("source.py", "support.py"))
    both = ("s0/0.0", "s0/0.1")
    assert stage._admit(candidate(refs=both)) == (True, "admitted")
    (fid,) = stage.facts

    assert stage._admit(candidate(refs=tuple(reversed(both)), fid=fid,
                                  claim="Source and support are observed")) == (True, "revised")
    assert list(stage.facts) == [fid]
    fact = stage.facts[fid]
    assert (fact.spec["rev"], fact.claim) == (2, "Source and support are observed")
    # The stored proofs are the new citation order: what made them one contract is the set, not
    # the list.
    assert [proof["path"] for proof in fact.spec["proof"]] == ["support.py", "source.py"]


def test_a_revision_whose_proofs_differ_becomes_a_variant_and_keeps_the_original(tmp_path):
    """Another version of the code is another contract, not another wording: the entry the
    checkout that learned it still verifies is left exactly as it was, and the new contract gets
    an identity of its own. Each is delivered where its own version of the code holds, and
    returning to that version brings its card back with both entries still stored."""
    (tmp_path / "source.py").write_text("def observed(): return 1\n")
    stage = observed_stage(tmp_path)
    assert stage._admit(candidate()) == (True, "admitted")
    (fid,) = stage.facts
    first = json.dumps(stage.facts[fid].spec["proof"], sort_keys=True)

    (tmp_path / "source.py").write_text("def observed(): return 2\n")
    fold_session(stage, tmp_path, 1, ("source.py",))
    assert stage._admit(candidate(refs=("s1/0.0",), fid=fid)) == (True, "variant")

    assert len(stage.facts) == 2
    assert stage.facts[fid].spec["rev"] == 1
    assert json.dumps(stage.facts[fid].spec["proof"], sort_keys=True) == first
    variant = next(fact for key, fact in stage.facts.items() if fact.id != fid)
    assert variant.id != fid and variant.spec["rev"] == 1
    assert variant.claim == stage.facts[fid].claim == "Source is observed"

    # Masked, never merged: each entry covers the file where its own version holds.
    assert [fact.id for fact, _ in stage.covering("source.py")] == [variant.id]
    (tmp_path / "source.py").write_text("def observed(): return 1\n")
    assert [fact.id for fact, _ in stage.covering("source.py")] == [fid]
    assert len(stage.facts) == 2


@pytest.mark.skipif(not HAS_PYTHON_GRAMMAR, reason="no grammar for .py on this install")
def test_two_proofs_of_one_read_are_two_contracts(tmp_path):
    """One read can prove more than one declaration -- the method and the class holding it --
    and the two proofs are different evidence about the same bytes: revising one into the other
    is a variant, so the entry the first stands on stays exactly as it was.

    A whole-file proof used to be the other side of this comparison; no read builds one any
    more, so the comparison is between two declarations of one observation.
    """
    stage = symbols_stage(tmp_path)
    assert stage._admit(candidate(claim="The store reads one value", symbols=SYMBOLS,
                                  refs=({"ref": "s0/0.0", "symbol": "read"},))) == (
        True, "admitted")
    (fid,) = stage.facts

    assert stage._admit(candidate(refs=({"ref": "s0/0.0", "symbol": "Store"},), fid=fid,
                                  claim="The store reads one value")) == (True, "variant")
    assert len(stage.facts) == 2
    symbols = sorted(proof["symbol"] for fact in stage.facts.values()
                     for proof in fact.spec["proof"])
    assert symbols == ["Store", "Store.read"]


# ---- no exact duplicate --------------------------------------------------------------------
def test_an_identical_description_on_equivalent_proofs_is_refused_as_a_duplicate(tmp_path):
    """One mechanism on one version of the code is one entry, whichever id and wording a
    proposal arrives under: the case and the surrounding spaces of a description say nothing."""
    (tmp_path / "source.py").write_text("def observed(): return 1\n")
    stage = observed_stage(tmp_path)
    assert stage._admit(candidate()) == (True, "admitted")
    (fid,) = stage.facts

    duplicate = candidate(fid="other", claim="  source is OBSERVED ", injection="restated")
    assert stage._apply_proposals([], [duplicate]) == 0
    assert stage.rejected == {"duplicate": 1}
    assert ids_and_claims(stage) == [(fid, "Source is observed")]

    # The entry's own identity on its own contract is still a revision, and still one entry.
    assert stage._admit(candidate(fid=fid, claim="Source is observed, restated",
                                  injection="card")) == (True, "revised")
    assert list(stage.facts) == [fid]


def test_the_same_description_on_other_proofs_may_vary_and_two_mechanisms_may_share_proofs(
        tmp_path):
    """Duplication is judged on description AND contract together: another version of the code
    may carry the same description, and two distinct mechanisms may stand on the same proofs --
    neither is a duplicate, and neither is merged."""
    (tmp_path / "source.py").write_text("def observed(): return 1\n")
    stage = observed_stage(tmp_path)
    assert stage._admit(candidate()) == (True, "admitted")

    # Another version of the code, and no id to revise: a second entry, not a duplicate.
    (tmp_path / "source.py").write_text("def observed(): return 2\n")
    fold_session(stage, tmp_path, 1, ("source.py",))
    assert stage._admit(candidate(refs=("s1/0.0",), fid="fresh")) == (True, "admitted")
    assert sorted(claim for _id, claim in ids_and_claims(stage)) == ["Source is observed"] * 2
    assert len({key for key, _claim in ids_and_claims(stage)}) == 2

    # Two mechanisms on the same observations are two entries, and stay two.
    assert stage._admit(candidate(refs=("s1/0.0",), fid="mechanism",
                                  claim="Another mechanism on the same lines")) == (
        True, "admitted")
    assert len(stage.facts) == 3
    assert ids_and_claims(stage)[-1][1] == "Another mechanism on the same lines"


# ---- the proposer's catalogue --------------------------------------------------------------
def test_the_proposer_catalogue_holds_every_locally_valid_code_memory_without_the_allowance(
        tmp_path):
    """The proposer reads the whole catalogue, not what fits in one delivery: six entries while a
    conversation may be given four. An entry this checkout's code no longer holds is masked from
    that catalogue, as it is masked from delivery, and kept in the stock."""
    (tmp_path / "source.py").write_text("def observed(): return 1\n")
    stage = observed_stage(tmp_path)
    claims = [f"Mechanism {n} reads the source" for n in range(6)]
    for n, claim in enumerate(claims):
        assert stage._admit(candidate(fid=f"k{n}", claim=claim)) == (True, "admitted")

    catalogue = stage.proposer_catalogue()
    assert [entry["claim"] for entry in catalogue] == claims
    assert [entry["id"] for entry in catalogue] == [fact.id for fact in stage.facts.values()]
    prompt = stage._proposal_prompt()
    assert all(claim in prompt and fid in prompt
               for (fid, claim) in ids_and_claims(stage))

    # Masked, not erased: the code moves, the proposer is offered nothing, the stock keeps all 6.
    (tmp_path / "source.py").write_text("def observed(): return 2\n")
    assert stage.proposer_catalogue() == []
    assert len(stage.facts) == 6
    assert claims[0] not in stage._proposal_prompt()
    (tmp_path / "source.py").write_text("def observed(): return 1\n")
    assert len(stage.proposer_catalogue()) == 6


# ---- persistence: nothing is lost -----------------------------------------------------------
def test_both_variants_survive_a_save_and_a_reload(tmp_path):
    """A variant is written beside the entry it varies, not over it: a stock reloaded from disk
    holds both contracts, each with its own identity and proofs."""
    (tmp_path / "source.py").write_text("def observed(): return 1\n")
    stage = observed_stage(tmp_path)
    assert stage._admit(candidate()) == (True, "admitted")
    (fid,) = stage.facts
    (tmp_path / "source.py").write_text("def observed(): return 2\n")
    fold_session(stage, tmp_path, 1, ("source.py",))
    assert stage._admit(candidate(refs=("s1/0.0",), fid=fid)) == (True, "variant")
    stage.save(tmp_path)

    loaded = CodeMemory.load("repo", tmp_path)
    loaded.workspace = tmp_path
    assert sorted(loaded.facts) == sorted(stage.facts)
    assert {key: json.dumps(f.spec["proof"], sort_keys=True) for key, f in loaded.facts.items()} \
        == {key: json.dumps(f.spec["proof"], sort_keys=True) for key, f in stage.facts.items()}
    assert len({json.dumps(f.spec["proof"], sort_keys=True) for f in loaded.facts.values()}) == 2


# ---- the shared stock, and two folds at once -----------------------------------------------
def test_a_variant_learned_in_another_checkout_never_erases_the_one_the_first_holds(
        code_memory_on, repo, tmp_path, monkeypatch):
    """Two checkouts of one repository keep one stock, and it keeps both versions of the code.
    The catalogue gives the second checkout the identity the first learned under; revising it on
    the code the second one really holds makes a variant, so the entry the first still verifies
    is left exactly as it was, masked where the code differs and delivered again when it comes
    back. Every hook call reads the stock from disk."""
    from tokeneconomizer.plugin import sidecall
    from tokeneconomizer.plugin.context import LiveContext
    from tokeneconomizer.plugin.hosts import ClaudeCode

    a = Path(repo)
    b = other_checkout(tmp_path)
    enabled = dict(code_memory_on, TE_PROPOSE_EVERY="1")

    def plant(claim, ref, fid="k"):
        candidate_spec = candidate(refs=(ref,), fid=fid, claim=claim)
        monkeypatch.setattr(sidecall, "runner_for",
                            lambda *args, **kwargs: lambda *call_args:
                            (json.dumps({"facts": [candidate_spec]}), 0))

    def once(enabled_cfg, root, sid):
        """Does the call naming the file receive exactly one card?"""
        return cards(enabled_cfg, root, sid).count("Source is observed")

    (a / "source.py").write_text("def observed(): return 1\n")
    (b / "source.py").write_text("def observed(): return 1\n")
    plant("Source is observed", "s0/0.0")
    for sid in ("s0", "s1"):
        read_session(enabled, a, tmp_path, sid)
    assert once(enabled, a, "a-before") == 1
    assert once(enabled, b, "b-before") == 1

    ctx = LiveContext.build(ClaudeCode(), a, enabled)
    stock = CodeMemory.load(ctx.repo.key, ctx.mech_dir)
    (first,) = stock.facts
    learned = json.dumps(stock.facts[first].spec, sort_keys=True)
    # The second checkout moved on; what it can ground is another contract of the same mechanism.
    (b / "source.py").write_text("def observed(): return 2\n")
    plant("Source is observed", "s2/0.0", fid=first)
    for sid in ("s2", "s3"):
        read_session(enabled, b, tmp_path, sid)

    stock = CodeMemory.load(ctx.repo.key, ctx.mech_dir)
    assert len(stock.facts) == 2 and first in stock.facts
    variant = next(k for k in stock.facts if k != first)
    assert json.dumps(stock.facts[first].spec, sort_keys=True) == learned
    assert stock.facts[variant].spec["proof"] != stock.facts[first].spec["proof"]

    # Each version of the code delivers one card: the variant is masked, never merged, and the
    # first entry is masked where the code diverged.
    assert once(enabled, a, "a-after") == 1
    assert once(enabled, b, "b-differs") == 1
    stock = CodeMemory.load(ctx.repo.key, ctx.mech_dir)
    stock.workspace = b
    assert [fact.id for fact, _ in stock.covering("source.py")] == [variant]
    stock.workspace = a
    assert [fact.id for fact, _ in stock.covering("source.py")] == [first]

    # Coming back to the version the first entry proves erases nothing.
    (b / "source.py").write_text("def observed(): return 1\n")
    assert once(enabled, b, "b-back") == 1
    stock = CodeMemory.load(ctx.repo.key, ctx.mech_dir)
    stock.workspace = b
    assert [fact.id for fact, _ in stock.covering("source.py")] == [first]
    assert len(stock.facts) == 2


def test_two_checkouts_learning_at_once_lose_nothing(code_memory_on, repo, tmp_path, monkeypatch):
    """Two folds of the shared stock run at the same time and one entry is admitted in each: the
    fold lock serialises them, so each reads what the other saved, and the stock ends up holding
    both -- no unprotected write, nothing lost."""
    from tokeneconomizer.plugin import sidecall
    from tokeneconomizer.plugin.context import LiveContext
    from tokeneconomizer.plugin.hosts import ClaudeCode

    a = Path(repo)
    b = other_checkout(tmp_path)
    for root in (a, b):
        (root / "source.py").write_text("def observed(): return 1\n")
    # One session each, and one proposer answer per thread: no model is ever called.
    answers = {"variant-a": ("Alpha is observed", "s0/0.0"),
               "variant-b": ("Beta is observed", "s1/0.0")}

    def runner_for(*args, **kwargs):
        def run(*_call_args):
            claim, ref = answers[threading.current_thread().name]
            return json.dumps({"facts": [candidate(refs=(ref,), claim=claim)]}), 0
        return run
    monkeypatch.setattr(sidecall, "runner_for", runner_for)
    # Novelty off: this test pins the fold lock's serialization of the CURRENT behavior -- both
    # checkouts read identical code, and under the novelty default (spec #274) the second fold
    # would correctly suppress the declaration the first already presented. The lock guarantee
    # being tested -- no unprotected write, nothing lost -- is the same either way.
    enabled = dict(code_memory_on, TE_PROPOSE_EVERY="1", TE_CODE_MEMORY_NOVELTY="off")

    started = threading.Barrier(2)
    errors = []

    def learn(name, root, sid):
        try:
            started.wait(5)
            read_session(enabled, root, tmp_path, sid)
        except Exception as error:      # reported below, in the parent thread
            errors.append(error)

    workers = [threading.Thread(name=name, target=learn, args=(name, root, sid))
               for name, root, sid in (("variant-a", a, "s0"), ("variant-b", b, "s1"))]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(60)
    assert not errors
    assert not any(worker.is_alive() for worker in workers)

    ctx = LiveContext.build(ClaudeCode(), a, enabled)
    stock = CodeMemory.load(ctx.repo.key, ctx.mech_dir)
    assert sorted(fact.claim for fact in stock.facts.values()) == ["Alpha is observed",
                                                                  "Beta is observed"]
    assert len({fact.id for fact in stock.facts.values()}) == 2
