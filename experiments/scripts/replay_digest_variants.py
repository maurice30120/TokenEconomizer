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
from tokeneconomizer.knowledge.proof import symbol_proofs_in, verify_proof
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


def unit_symbols(unit, root):
    """The declarations one unit proves, by their qualified names, sorted.

    A partial read already carries them: `_fragment` is what renders them, and `evidence` refuses a
    partial read without one. A COMPLETE read carries none -- `_entry` emits the file's text and no
    symbol map, which is #130's own open question -- so they are computed here from the content the
    unit holds, through the product's own `symbol_proofs_in`: the same proofs admission would
    build, never a second notion of what a declaration is. A file whose declarations cannot be read
    (no grammar, no parser, unparseable text) proves no symbol, exactly as the catalogue renders it.
    """
    if unit.get("partial"):
        return sorted(unit.get("symbols") or {})
    content = unit.get("content")
    if not isinstance(content, str) or not content:
        return []
    return sorted(symbol_proofs_in(root, unit["path"], content.encode("utf-8"),
                                   1, content.count("\n") + 1))


def unit_figures(unit, root):
    """One unit's contribution to the counters #130 publishes: the observation itself, the refs a
    proposal can cite it by, the declarations it proves, the extract it shows and the characters it
    charges the session's budget.

    `extract_chars` is the code the proposer reads; `chars` is what the budget charges, which
    `unit_chars` also makes the path, the refs and the comments pay for. Reporting one as the
    other would credit a variant with freeing characters it never freed.
    """
    return {"observations": 1, "refs": len(unit["refs"]),
            "symbols": len(unit_symbols(unit, root)),
            "extract_chars": len(unit.get("content") or ""),
            "chars": unit_chars(unit)}


def figures(units, root):
    """The counters of a list of units, summed."""
    out = {field: 0 for field in ("observations", "refs", "symbols", "extract_chars", "chars")}
    for unit in units:
        for field, value in unit_figures(unit, root).items():
            out[field] += value
    return out


def sections(prompt):
    """The rendered prompt's volume, section by section, split on the product's own headers.

    This READS a render the product produced; it is not a second renderer, and the four sections
    plus the instructions that precede them add up to `len(prompt)` exactly. H is measured this
    way: what a slimmer rendering would remove is a section's measured volume, never an estimate.
    """
    marks = [(name, prompt.find(header)) for name, header in SECTIONS]
    if any(start < 0 for _name, start in marks):
        raise ValueError("the prompt is not the product's render: a section header is missing")
    out = {"instructions": marks[0][1]}
    for position, (name, start) in enumerate(marks):
        end = marks[position + 1][1] if position + 1 < len(marks) else len(prompt)
        out[name] = end - start
    return out


def _absorb(run_dir, attempt, variant, digest, shown, host):
    """One session through `session_unit` with one variant installed on `digest._retain`, and the
    consolidated units it was handed.

    The installation is `replay_vibe_digest._RetentionProbe`'s, resolved the same way: `_retain` is
    a module global `session_unit` looks up at call time, so replacing it for the duration of one
    absorb changes what the session keeps and nothing else -- consolidation, refs, comments and the
    budget's charge are the product's. It is restored in a finally, so a raising absorb leaves the
    module whole, and exactly one call per session is required: a second consolidation pass would
    change what the variants are compared on.
    """
    transcript = os.path.join(run_dir, attempt["transcript"])
    captured = []

    def _selected(units):
        captured.append(list(units))
        if variant is None:
            return _retain(units)
        return retained(list(units), variant, selection_context(digest, units, shown))

    original = digest_engine._retain
    digest_engine._retain = _selected
    try:
        session = session_unit(transcript, attempt["root"], attempt["id"], host=host,
                               scope=Scope(attempt["root"]))
    finally:
        digest_engine._retain = original
    if session is not None and len(captured) != 1:
        raise RuntimeError(f"{len(captured)} consolidations for one session: the probe did not "
                           f"see `_retain` once, so the variants were not compared on the same "
                           f"inputs")
    return session, (captured[0] if captured else [])


def _showing(units, root):
    """What the prompt of a cycle carried, as the `(path, version)` pairs a later cycle has to
    treat as already shown. The product keeps no such record (ADR-0003 declined it), so this is
    the harness's own bookkeeping and E ranks on it, cycle by cycle."""
    return {_key(unit) for unit in units}


def fold_cycles(lines, variant, host="claude", key="replay", shown=None):
    """Fold a corpus's cycles with one selection variant installed, rendering each cycle.

    One cycle is one line of the fold's own shape -- a task, the sessions it ran -- exactly as
    `replay_vibe_digest._fold` reads it, so a synthetic fixture and an attested corpus fold through
    the same loop and the same product primitives: `session_unit` per session, `Digest.absorb` for
    the eight-session window, `_proposal_prompt` for the render. What differs between two calls is
    the order `_retain` was handed, and nothing else.

    `variant=None` installs nothing: the session keeps exactly what the product keeps, which is how
    a caller checks that A is today's retention rather than a copy of it.

    Each cycle reports the consolidated material as the inputs (identical under every variant), what
    the variant's retention kept and lost of it, the window depth, the digest volume, and the
    rendered prompt with its sections. The units themselves come back beside the rows -- `inputs`
    and `kept`, one list per cycle -- because a report publishes counters, never code, and
    `compare` still needs the units to say what a variant recovered.
    """
    digest = Digest()
    stage = Knowledge(key, runner=None, model="replay")
    stage.digest = digest
    already = set(shown or ())
    cycles, inputs, kept_units, windows = [], [], [], []
    for index, line in enumerate(lines):
        root = line["attempts"][0]["root"] if line["attempts"] else ""
        sessions, consolidated = [], []
        for attempt in line["attempts"]:
            session, units = _absorb(line["run_dir"], attempt, variant, digest, already, host)
            consolidated += units
            if session is not None:
                digest.absorb(session)
                sessions.append(session)
        mine = [unit for session in sessions for unit in session["units"]]
        consolidated_units = figures(consolidated, root)
        kept = figures(mine, root)
        prompt = stage._proposal_prompt()
        cycles.append({
            "cycle": index, "name": line["task"], "cold_start": index == 0,
            "sessions": [session["id"] for session in sessions],
            "window": len(digest.sessions),
            "digest_chars": sum(unit_chars(unit) for session in digest.sessions
                                for unit in session["units"]),
            "consolidated": consolidated_units, "kept": kept,
            "lost": {field: consolidated_units[field] - kept[field] for field in kept},
            "recovered": {field: 0 for field in RECOVERED},
            "prompt": prompt, "prompt_chars": len(prompt), "sections": sections(prompt),
        })
        inputs.append(consolidated)
        kept_units.append(mine)
        windows.append(list(digest.sessions))
        already |= _showing([unit for session in digest.sessions for unit in session["units"]
                             if citable(unit)], root)
    return {"variant": variant, "cycles": cycles, "digest": digest, "stage": stage,
            "inputs": inputs, "kept": kept_units, "windows": windows}


def _identity(unit):
    """What makes two consolidated units the same input: the refs, the path and the code. The
    variants only ever reorder these objects, so the comparison is of what the product built."""
    return (tuple(unit["refs"]), unit["path"], unit.get("content"),
            bool(unit.get("partial")), tuple(sorted(unit.get("symbols") or ())),
            tuple(comment["text"] for comment in unit.get("comments") or ()))


def _gained(kept, control):
    """The units one variant kept that the control did not, and the refs of theirs the control's
    digest could not resolve: the material a variant RECOVERS, as opposed to what it merely keeps.
    A unit the control also kept carries no new ref, so it recovers nothing however it was ranked.
    """
    known = {ref for unit in control for ref in unit["refs"]}
    return [(unit, [ref for ref in unit["refs"] if ref not in known])
            for unit in kept if any(ref not in known for ref in unit["refs"])]


def _recovered(kept, control, root):
    """What one variant recovered in one cycle, in the counters #130 publishes."""
    out = {field: 0 for field in RECOVERED}
    for unit, refs in _gained(kept, control):
        out["observations"] += 1
        out["refs"] += len(refs)
        out["symbols"] += len(unit_symbols(unit, root))
        out["extract_chars"] += len(unit.get("content") or "")
    return out


def compare(lines, names=VARIANTS, host="claude", key="replay", shown=None):
    """Every variant's fold of the same cycles, and the two checks that make the table readable.

    `inputs_differing` must be 0: the consolidated observations a variant was handed are compared
    with those a fold with NO variant installed was handed, session by session, so "identical
    inputs" is checked rather than asserted. `control_differs` must be 0 too: A is compared with
    that same plain fold, so the control is the product's retention rather than a copy of it -- the
    guard #49 keeps, for the same reason.

    `recovered` is filled in per cycle from the units themselves: what this variant kept and the
    control did not. A variant can gain observations and lose symbols in one cycle, so the report
    never lets a table of totals stand in for a per-cycle reading.
    """
    folds = {name: fold_cycles(lines, name, host=host, key=key, shown=shown) for name in names}
    plain = fold_cycles(lines, None, host=host, key=key, shown=shown)
    differing = sum(1 for name in names
                    if [[_identity(unit) for unit in units] for units in folds[name]["inputs"]]
                    != [[_identity(unit) for unit in units] for units in plain["inputs"]])
    control = sum(1 for left, right in zip(folds["A"]["cycles"], plain["cycles"])
                  if left["kept"] != right["kept"] or left["lost"] != right["lost"])
    roots = [line["attempts"][0]["root"] if line["attempts"] else "" for line in lines]
    for name in names:
        for index, cycle in enumerate(folds[name]["cycles"]):
            cycle["recovered"] = _recovered(folds[name]["kept"][index],
                                            folds["A"]["kept"][index], roots[index])
    return {"folds": folds, "plain": plain, "inputs_differing": differing,
            "control_differs": control, "inputs_checked": len(plain["inputs"])}


def totals(cycles):
    """What one variant kept over a list of cycles, what it lost and recovered of the same inputs,
    and what each cycle cost to ask: the rendered prompt volume, section by section, beside the
    digest volume it spoke for.

    `kept` is what this variant's retention kept -- the window that later evicts a session is one
    mechanism the variants do not touch, so counting it here would blame the order for the window.
    """
    fields = ("observations", "refs", "symbols", "extract_chars", "chars")
    out = {field: 0 for field in fields}
    out["consolidated"] = {field: 0 for field in fields}
    out["lost"] = {field: 0 for field in RECOVERED}
    out["recovered"] = {field: 0 for field in RECOVERED}
    out["sections"] = {name: 0 for name in ("instructions",) + tuple(s[0] for s in SECTIONS)}
    out["prompt_chars"] = 0
    out["digest_chars"] = 0
    for cycle in cycles:
        for field in fields:
            out[field] += cycle["kept"][field]
            out["consolidated"][field] += cycle["consolidated"][field]
        for field in RECOVERED:
            out["lost"][field] += cycle["lost"][field]
            out["recovered"][field] += cycle["recovered"][field]
        for name in out["sections"]:
            out["sections"][name] += cycle["sections"][name]
        out["prompt_chars"] += cycle["prompt_chars"]
        out["digest_chars"] += cycle["digest_chars"]
    out["cycles"] = len(cycles)
    return out


def _block(cycles, folds):
    """One group of cycles as the report states it: how many, the control's own figures (A, the
    chronology the product runs today), and every variant's beside them."""
    block = {"cycles": len(cycles),
             "variants": {name: totals([cycle for cycle in folds[name]["cycles"]
                                        if cycle["cycle"] in [c["cycle"] for c in cycles]])
                          for name in folds}}
    block.update(block["variants"]["A"])
    return block


def report(lines, host="claude", key="replay", source=None, shown=None):
    """The comparison as one JSON document: counters and examples, never transcript content.

    It carries no merit claim. What it states is what each order would have kept, lost and
    recovered on these inputs, what the prompt would have cost, where the cold start differs from
    the cycles after it, and what recurrence alone adds to a combination that already has the rest
    (F against G). Whether that is worth a product change is #131's question, not this script's.
    """
    compared = compare(lines, host=host, key=key, shown=shown)
    folds = compared["folds"]
    cycles = folds["A"]["cycles"]
    document = {
        "window": SESSIONS, "budget": BUDGET,
        "variants": {name: NAMES[name] for name in VARIANTS},
        "separate": list(SEPARATE),
        "source": source or {},
        # The two guards that make the table readable at all: the inputs were the same, and the
        # control was the product.
        "inputs": {"checked": compared["inputs_checked"],
                   "differing": compared["inputs_differing"]},
        "control_differs_from_the_product": compared["control_differs"],
        "cycles": [{"cycle": cycle["cycle"], "name": cycle["name"],
                    "cold_start": cycle["cold_start"], "window": cycle["window"],
                    "sessions": cycle["sessions"],
                    "consolidated": cycle["consolidated"],
                    "variants": {name: folds[name]["cycles"][cycle["cycle"]] | {"prompt": None}
                                 for name in VARIANTS}}
                   for cycle in cycles],
        "totals": {name: totals(folds[name]["cycles"]) for name in VARIANTS},
        "cold_start": _block([c for c in cycles if c["cold_start"]], folds),
        "later": _block([c for c in cycles if not c["cold_start"]], folds),
    }
    document["recurrence_marginal"] = marginal(folds)
    return document


def marginal(folds):
    """What recurrence adds to the combination: F against G, cycle by cycle and in total.

    This is the marginal contribution #130 asks for. It is a comparison of two ORDERS on the same
    units, so it says what a recurrence term changes in what the proposer keeps, never that the
    recurrence term is right: ADR-0003 declined recurrence as a product rule, and this figure is
    the measure a later decision would have to argue against.
    """
    per_cycle = []
    for combination, without in zip(folds["F"]["cycles"], folds["G"]["cycles"]):
        per_cycle.append({
            "cycle": combination["cycle"], "cold_start": combination["cold_start"],
            "kept": {field: combination["kept"][field] - without["kept"][field]
                     for field in ("observations", "refs", "symbols", "extract_chars")},
            "prompt_chars": combination["prompt_chars"] - without["prompt_chars"],
        })
    total = {field: 0 for field in ("observations", "refs", "symbols", "extract_chars",
                                    "prompt_chars")}
    for row in per_cycle:
        for field in ("observations", "refs", "symbols", "extract_chars"):
            total[field] += row["kept"][field]
        total["prompt_chars"] += row["prompt_chars"]
    differing = sum(1 for row in per_cycle if any(row["kept"].values()) or row["prompt_chars"])
    return {"delta": "F - G", "per_cycle": per_cycle, "total": total, "cycles_differing": differing}


def _candidate_symbols(unit, root):
    """The names worth asking a unit to prove: the declarations it holds, each also in the short
    form a proposal may write (which is where `symbol-ambiguous` lives), plus one name no file
    declares. Asking only the names a unit proves would never exercise a refusal."""
    names = unit_symbols(unit, root)
    short = [name.rsplit(".", 1)[-1] for name in names]
    return sorted(set(names) | set(short) | {"not-a-declaration-anywhere"})


def _session_digest(units, session_id="window"):
    """A digest holding exactly these units, to ask `evidence` what the FULL material would prove:
    the comparison the guard needs, built from the product's own digest class."""
    return Digest([{"id": f"{session_id}/0", "session": session_id,
                    "sequences": [{"index": 0, "message": ""}], "units": list(units)}])


def refusal_guard(lines, folds, variant):
    """Whatever a variant kept or dropped, no proof it was not entitled to.

    Two things are checked, cycle by cycle, against the digest a variant actually rendered:

    * every ref its retention DROPPED is `out-of-digest` for it, so nothing it kept quiet about can
      be cited -- `Digest.evidence` is the arbiter, never `_shown`, which does not gate citation;
    * every `(ref, symbol)` it resolves is one the FULL consolidated material resolves too, so
      choosing which observations to show never turns into proving a declaration the session did
      not read. A variant can only ever resolve less than the full material -- that is what
      selection means -- and any excess is a violation.

    `stale_kept` counts the kept units whose proof no longer verifies in the corpus tree, and is
    `None` when the tree is not on disk: a missing root is not a stale proof, and this counter is
    never allowed to read as one (the traces are out of git, #129 AC4).
    """
    cycles = folds[variant]["cycles"]
    roots = [line["attempts"][0]["root"] if line["attempts"] else "" for line in lines]
    counts = {"cycles": len(cycles), "dropped_refs": 0, "dropped_refs_resolving": 0,
              "symbols_checked": 0, "resolved_more_than_the_digest_would": 0,
              "stale_kept": 0 if cycles else None, "roots_present": 0, "violations": []}
    for index, cycle in enumerate(cycles):
        here = roots[index]
        digest = Digest(folds[variant]["windows"][index])
        full = _session_digest(folds[variant]["inputs"][index])
        held = {ref for session in digest.sessions for unit in session["units"]
                for ref in unit["refs"]}
        for unit in folds[variant]["inputs"][index]:
            for ref in unit["refs"]:
                if ref in held:
                    continue
                counts["dropped_refs"] += 1
                evidence = digest.evidence({"ref": ref}, here)[0]
                if evidence is not None:
                    counts["dropped_refs_resolving"] += 1
                    counts["violations"].append({"cycle": cycle["cycle"], "ref": ref,
                                                 "what": "a dropped ref still resolves"})
            for ref in unit["refs"]:
                if ref not in held:
                    continue
                for symbol in _candidate_symbols(unit, here):
                    counts["symbols_checked"] += 1
                    mine = digest.evidence({"ref": ref, "symbol": symbol}, here)
                    whole = full.evidence({"ref": ref, "symbol": symbol}, here)
                    if mine[0] is not None and whole[0] is None:
                        counts["resolved_more_than_the_digest_would"] += 1
                        counts["violations"].append({"cycle": cycle["cycle"], "ref": ref,
                                                     "symbol": symbol, "what": "resolves what "
                                                     "the full material refuses"})
        if here and os.path.isdir(here):
            counts["roots_present"] += 1
            counts["stale_kept"] += sum(1 for unit in folds[variant]["kept"][index]
                                        if not verify_proof(unit.get("origin") or here,
                                                            unit.get("proof") or {}))
        else:
            # A cycle whose tree is gone cannot say whether its proofs are stale. N/A, never 0.
            counts["stale_kept"] = None
    return counts
