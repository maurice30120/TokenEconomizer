"""Offline comparison of the Knowledge Digest selection variants A-I (#130, parent #122).

The digest selects twice and ranks never: `Digest.absorb` keeps the `SESSIONS` newest sessions,
and `_retain` keeps one session's observations in read order while they fit `BUDGET` characters,
breaking at the first one that does not. #122 names seven ways of selecting inside a session --
A chronology (today), B recurrence alone, C groups, D comprehension signals, E novelty, F the four
combined, G F without recurrence -- and two that are not a selection at all: H, slimming the
rendered prompt, and I, splitting a group that does not fit by symbol.

This replay answers what each would keep, lose and recover on IDENTICAL inputs: the consolidated
observations `session_unit` hands to `_retain`, at the same eight-session window and the same
16 000-character per-session cap, with selection applying only when the cap is exceeded. Every
variant is a REORDERING of those units charged by the product's own `_retain`, so no variant
invents a unit, edits one, or passes the cap, and the comparison is of selection, never of
consolidation (notes-digest-130, trap 16).

How it plugs in, and why there: `session_unit` resolves `_retain` as a module global at call time,
so installing a variant there changes what a session retains with no product edit -- which is what
`replay_vibe_digest._RetentionProbe` already does, and what production does. `Digest._shown` is
NOT a seam: `Digest.evidence` scans `session["units"]` directly, so a unit hidden there stays
citable. What governs both what is shown and what can be cited is `session["units"]`.

What is measured, per variant and per cycle: the observations, refs and symbols kept, lost and
recovered; the extract volume; and the RENDERED prompt volume, re-rendered through the product's
own `_proposal_prompt` -- never through a copy of it. Cold-start cycles are split from later ones,
F is compared with G (the marginal contribution of recurrence), and before/after examples are
kept. H is measured as the render it would remove; I is reported as blocked, with the counts that
say why, because a complete read carries no per-declaration map for a split to cite.

Two things this replay refuses to do. It will not read a corpus that is not there: the attested
Vibe traces are out of git (#129 AC4), so a run over the manifest reports a named absence -- how
many attested transcripts and roots are missing -- and stops, rather than publishing zeros that
read as work avoided. And it will not make a proof citable: every variant is checked so that a
unit it dropped is `out-of-digest` for it, and so that it resolves no symbol the digest would
refuse.

B and E were declined for the product in `docs/adr/0003`: recurrence and novelty are computed here
as an offline comparison only, with no product consequence.

Usage:
    # the committed synthetic fixtures: four edge-case cycles, no corpus needed
    python experiments/scripts/replay_digest_variants.py \
        --fixtures experiments/tests/fixtures/digest-variants-cycles.json --out /tmp/replay-130

    # the attested corpus: names what it cannot read instead of guessing
    python experiments/scripts/replay_digest_variants.py \
        --manifest docs/benchmark/vibe-20261206/manifest.json --root CORPUS --out /tmp/replay-130

Writes one JSON document (counters and examples, no transcript content) to `--out/report.json`
and prints the comparison. Diagnostic only: nothing is committed, and the corpus is only read.
"""
import argparse
import json
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, REPO)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import replay_vibe_digest as replay
import tokeneconomizer.knowledge.digest as digest_engine
from tokeneconomizer.knowledge.digest import (BUDGET, SESSIONS, Digest, _catalogue, _entry,
                                              _retain, citable, session_unit, unit_chars)
from tokeneconomizer.knowledge.distiller import (COMMENTS_HEADER, DIGEST_HEADER, EXCERPTS_HEADER,
                                                 SIGNALS_HEADER)
from tokeneconomizer.knowledge.proof import symbol_proofs_in
from tokeneconomizer.knowledge.provenance import Scope
from tokeneconomizer.knowledge.stage import Knowledge

# The seven selection variants, compared on identical inputs, in report order. A is the control:
# the product's own `_retain`, so a reader can tell what changed against today.
VARIANTS = ("A", "B", "C", "D", "E", "F", "G")
NAMES = {"A": "chronology (current)", "B": "recurrence alone", "C": "groups",
         "D": "comprehension signals", "E": "novelty", "F": "the four combined",
         "G": "the four combined, without recurrence"}
# Measured and published apart: H changes the render, I needs a product change, and neither may
# be read as an eighth member of the A-G table (#130).
SEPARATE = ("H", "I")
# What a variant can gain or lose against the control, in the counters the report publishes.
RECOVERED = ("observations", "refs", "symbols", "extract_chars")
# The four sections the product's own renderer emits, in its order.
SECTIONS = (("sessions", DIGEST_HEADER), ("excerpts", EXCERPTS_HEADER),
            ("comments", COMMENTS_HEADER), ("signals", SIGNALS_HEADER))


def _key(unit):
    """What makes two observations of one file the same code: the product's own version key, so
    recurrence and novelty are counted over the same identity `_catalogue` groups by."""
    return unit["path"], digest_engine._version(unit)


def selection_context(digest, units, shown=()):
    """What an ordering variant may know about one session at the instant it is absorbed.

    `recurrence` is the product's own count of reads and sessions per `(path, version)`, taken
    from `_entry` over the units already folded plus the ones this session would keep: it is the
    catalogue the proposer would read, not a second counting of the same material. `shown` names
    the `(path, version)` pairs an earlier cycle's prompt carried -- the harness's record of what
    the proposer has already been shown, because the product stores none (ADR-0003 declined it,
    so E and F approximate it here rather than pretending the digest knows).

    A context of `{}` is legal and says nothing: every variant then keeps read order, which is
    what the tests pin as the baseline every signal has to beat.
    """
    shadow = {"id": "", "session": "", "units": list(units)}
    pairs = [(session, unit) for session in digest.sessions
             for unit in session.get("units") or () if citable(unit)]
    pairs += [(shadow, unit) for unit in units if citable(unit)]
    return {"recurrence": recurrence_counts(pairs), "shown": set(shown)}


def recurrence_counts(pairs):
    """The reads and sessions each `(path, version)` was observed by, from the product's `_entry`:
    the same `{reads, sessions}` a catalogue entry carries in the prompt, so a variant that ranks
    on recurrence ranks on what the proposer is told, and `_entry` is asked rather than copied."""
    groups = {}
    for session, unit in pairs:
        groups.setdefault(_key(unit), []).append((session, unit))
    return {key: _entry(members)["counts"] for key, members in groups.items()}


def _counts(unit, context):
    return (context.get("recurrence") or {}).get(_key(unit)) or {}


def _recurrence(unit, context):
    """How often the code a unit holds was read: `(sessions, reads)`, zero for a unit no catalogue
    entry covers -- a partial read proves nothing on its own and `_catalogue` leaves it out."""
    counts = _counts(unit, context)
    return counts.get("sessions", 0), counts.get("reads", 0)


def _novel(unit, context):
    """Whether the proposer has not been shown this code yet, as `shown` records it."""
    return _key(unit) not in (context.get("shown") or ())


def _comprehension(unit):
    """How much of a unit the session demonstrably understood, from what the product records: a
    complete read (the whole file, not a window), a **Knowledge Comment** on it, and a partial
    read whose declarations were crossed (`citable`).

    The third state #122 story 9 names -- read, commented, then modified -- has no data source:
    `observation.py` recognises read tools only, and nothing under `knowledge/` detects an Edit or
    a Write. So it scores nothing here, and the report says so rather than scoring it zero.
    """
    return (1 if citable(unit) else 0, 0 if unit.get("partial") else 1,
            1 if unit.get("comments") else 0)


def grouped(units):
    """The units each Knowledge Comment joined, as lists of positions in read order.

    A group is what ONE comment joined -- the reads its call series returned -- and never the
    closure of several: a unit two comments name stays in the first group it was named by, so no
    transitive merge can grow a group past its own evidence (#122 story 7). A comment naming fewer
    than two units joins nothing: it is a remark about one read, which the digest already shows.
    """
    position = {unit["refs"][0]: index for index, unit in enumerate(units)}
    groups, claimed = [], set()
    for unit in units:
        for comment in unit.get("comments") or ():
            members = sorted({position[ref] for ref in comment["refs"] if ref in position}
                             - claimed)
            if len(members) < 2:
                continue
            claimed.update(members)
            groups.append(members)
    return groups


def _by_groups(units):
    """The units in group order: each comment's group whole and contiguous, in the order its
    first read was made, then the units no comment joined, in read order -- so a group the budget
    cannot hold is dropped whole rather than half shown."""
    groups = grouped(units)
    claimed = {index for group in groups for index in group}
    order = [index for group in groups for index in group]
    order += [index for index in range(len(units)) if index not in claimed]
    return [units[index] for index in order]


def _signals(unit, context, in_group):
    """The four signals of #122, each 0 or 1, so the combination (F) is the sum and G is the sum
    without recurrence. Each is a SIGNAL in the product's own sense -- what the prompt tells the
    proposer is never proof -- which is why the combination ranks and `_retain` still decides."""
    sessions, reads = _recurrence(unit, context)
    return {"recurrence": 1 if sessions >= 2 or reads >= 2 else 0,
            "group": 1 if in_group else 0,
            "comprehension": 1 if all(_comprehension(unit)) else 0,
            "novelty": 1 if _novel(unit, context) else 0}


def _score(unit, context, in_group, without=()):
    signals = _signals(unit, context, in_group)
    return sum(value for name, value in signals.items() if name not in without)


def _preferred(units, variant, context):
    """The order one variant prefers, of the same units: a stable sort by its own criterion, so
    units it ranks alike stay in the read order the product met them in, and a variant that sees
    nothing it recognises returns the product's order untouched."""
    if variant == "B":
        return sorted(units, key=lambda unit: tuple(-value for value in _recurrence(unit, context)))
    if variant == "C":
        return _by_groups(units)
    if variant == "D":
        return sorted(units, key=lambda unit: tuple(-value for value in _comprehension(unit)))
    if variant == "E":
        return sorted(units, key=lambda unit: 0 if _novel(unit, context) else 1)
    if variant in ("F", "G"):
        in_group = {index for group in grouped(units) for index in group}
        positions = {id(unit): index for index, unit in enumerate(units)}
        without = ("recurrence",) if variant == "G" else ()
        return sorted(units, key=lambda unit: (-_score(unit, context, positions[id(unit)] in in_group,
                                                       without), positions[id(unit)]))
    return list(units)


def retained(units, variant, context=None):
    """The units one session keeps under one selection variant, from the same consolidated units.

    A variant is an ORDER, and the budget is the product's: every variant hands its preferred
    sequence to `_retain`, so the cap, the break at the first overflow and the characters charged
    are today's, and only what comes first changed. A session that fits `BUDGET` is returned by
    `_retain(units)` unchanged -- selection applies only on overflow (#122 story 12) -- so a short
    session is the same under every variant and cannot flatter one.

    A is the product's `_retain` itself, never a copy: the control is today's behaviour, and
    `fold_cycles` re-checks that every fold of A matches a fold with no variant installed.
    """
    if variant not in VARIANTS:
        raise ValueError(f"unknown selection variant {variant!r}")
    context = context or {}
    if sum(unit_chars(unit) for unit in units) <= BUDGET:
        return _retain(units)
    return _retain(_preferred(list(units), variant, context))
