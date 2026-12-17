"""Offline comparison of the Code Memory Digest selection variants A-I (#130, parent #122).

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
kept. H is measured as the render it would remove; I compares projections of resolved declarations
without exposing another citation API.

Two things this replay refuses to do. It will not read a corpus that is not there: the attested
Vibe traces are out of git (#129 AC4), so a run over the manifest reports a named absence -- how
many attested transcripts and roots are missing -- and stops, rather than publishing zeros that
read as work avoided. And it will not make a proof citable: every variant is checked so that a
unit it dropped is `out-of-digest` for it, and so that it resolves no symbol the digest would
refuse.

B and E were declined for the product in `docs/adr/0003`: recurrence and novelty are computed here
as an offline comparison only, with no product consequence.

Usage:
    # the committed synthetic fixtures: five edge-case cycles, no corpus needed
    python experiments/scripts/replay_digest_variants.py \
        --fixtures experiments/tests/fixtures/digest-variants-cycles.json --out /tmp/replay-130

    # the attested corpus: names what it cannot read instead of guessing
    python experiments/scripts/replay_digest_variants.py \
        --manifest docs/benchmark/vibe-20261206/manifest.json --root CORPUS --out /tmp/replay-130

    # the PUBLISHED document: the one docs/benchmark/digest-variants-130/report.json holds
    python experiments/scripts/replay_digest_variants.py --publish \
        docs/benchmark/digest-variants-130 \
        --fixtures experiments/tests/fixtures/digest-variants-cycles.json \
        --manifest docs/benchmark/vibe-20261206/manifest.json

`--out` writes the diagnostic document -- counters and examples, no transcript content -- to
`--out/report.json` and prints the comparison: nothing is committed, and the corpus is only read.
`--publish` is the ONLY writer of the published shape the page ships. It gathers both halves of
that document in one invocation -- the fixture's comparison and the attested corpus's absence -- so
no second run contributes a byte to it, and it is timestamp-free and path-free (repo-relative paths,
`sha256` of the bytes git stores) so the committed file stays byte-identical across checkouts.

One block is the exception, and it is the point of #130's last criterion: `--publish` also writes
`environment`, the run's own attestation -- the container marker the process found, its interpreter
version, and the route table it read -- so the committed document states the lane it was produced in
instead of a page claiming one. That block is measurable, not settable: there is no option to claim
a lane, a host publishes `lane: host` with the route count null and the reason beside it, and
`experiments/tests/test_digest_variants_report.py` pins the committed block as a CONTAINER
attestation. It is also what `digest-variants-report/2` adds to the shape: `/1` had no top-level
`environment` key, and a `/2` document carries one, its single `state` sentence saying what it is a
projection of. Its reproduction test therefore has two lanes: in the reference environment the regenerated
file must equal the committed one byte for byte, and elsewhere every other byte must match while the
attestation is compared against the observation it records. The absence block is a measurement of
the attested corpus: `--publish` without `--manifest` exits rather than publishing an absence nobody
looked at.
"""
import argparse
import hashlib
import json
import os
import platform
import sys
import shutil
import tempfile
import time
from pathlib import Path

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, REPO)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import replay_vibe_digest as replay
from manifest_vibe_corpus import native_trace_fingerprint
from digest_selection_metrics import saturation, subgroup
# The intrasession distance #192's variant needs already exists: #209's reuse audit computes the
# minimum distance per unordered pair per session, counting a repeat or a retry at most once. It is
# imported, never re-written, and one item per READ (below) is what makes its window an event count.
from audit_reuse import proximity
import tokeneconomizer.code_memory.digest as digest_engine
from tokeneconomizer.code_memory import capture
from tokeneconomizer.code_memory.digest import (BUDGET, SESSIONS, Digest, _entry, _read_rank,
                                              _retain, citable, session_unit, unit_chars)
from tokeneconomizer.code_memory.distiller import (COMMENTS_HEADER, DIGEST_HEADER, EXCERPTS_HEADER,
                                                 SIGNALS_HEADER)
from tokeneconomizer.code_memory.proof import symbol_proofs_in, verify_file, verify_proof
from tokeneconomizer.code_memory.provenance import Scope
from tokeneconomizer.code_memory.stage import CodeMemory

# The seven selection variants, compared on identical inputs, in report order. A is the control:
# the product's own `_retain`, so a reader can tell what changed against today.
VARIANTS = ("A", "B", "C", "D", "E", "F", "G")
NAMES = {"A": "chronology (current)", "B": "recurrence alone", "C": "groups",
         "D": "comprehension signals", "E": "novelty", "F": "the four combined",
         "G": "the four combined, without recurrence",
         "J": "intrasession proximity (#192)"}
# Measured and published apart: H changes the render, I projects resolved names, and neither may
# be read as an eighth member of the A-G table (#130).
SEPARATE = ("H", "I")
# #192's intrasession proximity: a selection variant, reordered like the others and charged by the
# same `_retain`, but reported APART from the A-G table -- #130 owns that comparison, and this one
# answers a different question (do reads that happened near each other in ONE session name a group
# worth keeping together?). It needs no product change, no storage and no graph: it is one order of
# the units a session already consolidated.
PROXIMITY = ("J",)
# The three arms #192 compares, under the names its report publishes them by: the chronology
# the product runs, the comment grouping #130 already owns, and this local proximity. The
# names are the report's keys, never a second spelling of the variant letters.
ARMS = {"control": "A", "comment_groups": "C", "proximity": "J"}
# What a variant can gain or lose against the control, in the counters the report publishes.
RECOVERED = ("observations", "refs", "symbols", "extract_chars")
SCHEMA = "digest-variants/1"
# The four sections the product's own renderer emits, in its order.
SECTIONS = (("sessions", DIGEST_HEADER), ("excerpts", EXCERPTS_HEADER),
            ("comments", COMMENTS_HEADER), ("signals", SIGNALS_HEADER))

# --- The published document -------------------------------------------------
# `docs/benchmark/digest-variants-130/report.json` is a versioned derived artefact, and this module
# is its only writer (`--publish`): one shape, timestamp-free, so the committed file stays
# byte-identical -- CLAUDE.md's rule for `docs/benchmark/vibe-20261206/manifest.json`, applied to
# the #130 package. Everything below is what that shape states about itself; none of it is a
# measurement, so none of it may drift into a run. The one block that IS a measurement of the run is
# `environment`, and it is declared further down with the attestation it projects: it is the only
# key two lanes write differently, and the pin reads that split as a lane, never as a drift.
# `/2` is the version that carries that block: the shape gained a top-level key, so a reader
# re-deriving a `/1` document is told it is another shape rather than handed one silently. What
# moved inside the block since `/1` -- the three prose fields folded into one `state` -- travels
# with the same bump.
PUBLISHED = "digest-variants-report/2"
PAGE = "docs/benchmark/digest-variants-130/README.md"
PUBLISHED_SCRIPT = "experiments/scripts/replay_digest_variants.py"
PUBLISHED_SIBLINGS = {"fixture_readme": "experiments/tests/fixtures/README.md",
                      "harness_tests": "experiments/tests/test_replay_digest_variants.py",
                      "pin_tests": "experiments/tests/test_digest_variants_report.py"}
# Why a digest is not a plain `sha256` of the file: the rule, not the file's line endings.
DIGEST_RULE = ("sha256 of the bytes with CRLF folded to LF: the bytes git stores, never the "
               "checkout's line endings (core.autocrlf=true makes those a property of how the "
               "file reached the disk); equals `git cat-file blob HEAD:<path>` and needs no git "
               "to verify")
# The missing corpus, stated once, for the same reason.
MISSING_MESSAGE = ("the attested traces are not on this machine, so no variant saw an input: the "
                   "counters are absent, not zero")
MISSING_REMEDY = ("run once with TE_KEEP_WORKSPACES=1 so the attempt roots and their transcripts "
                  "survive the run (see #129 and #137)")
# The `--out` the page shows beside the absence: a reader's scratch directory, not a path of this
# machine, so the command the document quotes is the command anyone runs.
ABSENCE_OUT = "/tmp/replay-130-corpus"
NO_TOKENS = ("no model call: the fold runs no proposer, so no token count was measured anywhere "
             "in this replay")
NO_DOLLARS = ("no paid run per variant exists; the page publishes the measured characters "
              "(extraits retenus, prompt rendu) and no dollar")
COLLECTION = {"status": "proposal_only", "authorises": None,
              "authorises_reason": "prefer attested #160 traces; separate collection needs consent",
              "cost_usd_floor": None, "cost_usd_floor_reason": "no approved collection budget"}


# --- The run's own attestation ----------------------------------------------
# #130's last criterion: the report attests the Docker run that produced it. The block below is not
# a setting and has no flag: it is a projection of what the publishing process can observe about
# ITSELF -- the container marker it finds in its own root, its own interpreter, and its own route
# table -- so a host run cannot claim the container lane and an operator cannot assert one.
# Two candidate designs are refused here on purpose. An interface-NAME list would be false on this
# workstation: Docker Desktop's `--network none` still leaves `ip_vti0`, `lo`, `sit0` and `tunl0`,
# so "only lo exists" is a property of the machine, not of the isolation. And an image id is not
# observable from inside at all, which is why the pinned image is named by the page and the
# Dockerfile and never by this block; the page carries that caveat, with the corpus's, as prose.
CONTAINER_MARKERS = ("/.dockerenv", "/run/.containerenv")
ROUTE_TABLE = "/proc/net/route"
# What the block IS, in the one sentence a machine document may spend on itself. The argument --
# what the block proves, and that it cannot name an image -- is the page's, because #130 asks the
# report to attest, not to plead.
ATTESTED_STATE = ("a projection of this process's own container marker, interpreter version and "
                  "route table: measured here, never claimable by an option")


def _container_marker():
    """The first marker of `CONTAINER_MARKERS` this process can see, or `None`.

    A marker is a file the runtime leaves in the container's own root: `/.dockerenv` for Docker,
    `/run/.containerenv` for Podman. A host has neither, so this -- not a flag, not an environment
    variable an operator exports -- is what decides which lane the document attests.
    """
    for marker in CONTAINER_MARKERS:
        if os.path.exists(marker):
            return marker
    return None


def _route_rows():
    """`(rows, reason)`: how many routes `ROUTE_TABLE` lists, or `None` and why it cannot be read.

    The route table is the network evidence: under `--network none` the kernel still prints the
    header and lists no route, loopback included. A machine with no `/proc` -- macOS -- cannot
    answer, and says so instead of publishing a zero; `reason` is carried beside the null, the
    convention the page already uses for `tokens` and `cost_usd_per_variant`.
    """
    try:
        with open(ROUTE_TABLE, encoding="utf-8") as fh:
            rows = [line for line in fh.read().splitlines()
                    if line.strip() and not line.lstrip().startswith("Iface")]
    except OSError as error:
        return None, (f"{ROUTE_TABLE} cannot be read here "
                      f"({error.strerror or error}): no route count was measured")
    return len(rows), None


def environment_block(observation):
    """Project ONE observation into the block the published document carries.

    `observation` is what a process measured about its own run -- `marker`, `system`,
    `implementation`, `version`, `rows` and `rows_reason` -- and the lane is DERIVED from the marker
    here rather than passed in, so no caller can state a lane its markers do not support. A marker
    with no route count beside it is refused: a container run that cannot show its network evidence
    is not the attestation this document publishes, and publishing it half-measured would be worse
    than failing.

    The one prose field says what the block is a projection of, and stops there: an attestation
    states its own provenance, and what it proves or cannot prove -- that no image id is observable
    from inside, or that the fixture is the same in either lane -- is the page's to argue, in prose
    where a reader expects an argument. The observation it projects is a plain six-key dict, which
    is this module's idiom throughout rather than a type worth introducing: the primitives are
    local for the same reason, since `docker_native/attestation.py` is #121's
    plugin-validation report writer with its own schema and refusals, not a shared attestation
    library, and importing it here would couple two benchmark packages over six keys.
    """
    marker = observation["marker"]
    rows = observation["rows"]
    if marker is not None and rows is None:
        raise ValueError(f"a container marker ({marker}) was found but no route count was "
                         f"measured ({observation['rows_reason']}): a container lane is attested "
                         f"with its network evidence or not at all")
    return {"lane": "container" if marker is not None else "host",
            "container": {"detected": marker is not None, "marker": marker,
                          "markers_checked": list(CONTAINER_MARKERS)},
            "system": observation["system"],
            "interpreter": {"implementation": observation["implementation"],
                            "version": observation["version"]},
            "network": {"route_table": ROUTE_TABLE, "rows": rows,
                        "rows_reason": observation["rows_reason"]},
            "state": ATTESTED_STATE}


def observed_environment():
    """The block, from this process's own measurements and nothing else."""
    rows, reason = _route_rows()
    return environment_block({"marker": _container_marker(), "system": platform.system(),
                              "implementation": platform.python_implementation(),
                              "version": platform.python_version(), "rows": rows,
                              "rows_reason": reason})


def _key(unit):
    """A retained observation stays atomic even when it carries several declarations."""
    return unit["path"], digest_engine._version(unit)


def _declarations(unit):
    names = (unit.get("symbols") if unit.get("partial") else
             digest_engine._declared(unit["path"], unit["content"])["symbols"])
    # The catalogue also renders refs for complete reads with no declarations.
    return {(*_key(unit), name) for name in names or (None,)}


def selection_context(digest, units, shown=()):
    """What an ordering variant may know about one session at the instant it is absorbed.

    `recurrence` is the product's own count of reads and sessions per `(path, version)`, taken
    from `_entry` over the units already folded plus the ones this session would keep: it is the
    catalogue the proposer would read, not a second counting of the same material. `shown` names
    the `(path, version, symbol)` keys an earlier cycle's prompt carried -- the harness's record of what
    the proposer has already been shown, because the product stores none (ADR-0003 declined it,
    so E and F approximate it here rather than pretending the digest knows).

    A context of `{}` is legal and says nothing: every variant then keeps read order, which is
    what the tests pin as the baseline every signal has to beat.
    """
    shadow = {"id": "", "session": "", "units": list(units)}
    pairs = [(session, unit) for session in digest.sessions
             for unit in session.get("units") or () if citable(unit)]
    pairs += [(shadow, unit) for unit in units if citable(unit)]
    relations = _relations(units)
    return {"recurrence": recurrence_counts(pairs), "shown": set(shown),
            "new_relations": {id(units[i]) for relation, members in relations
                              if relation not in shown for i in members}}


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
    return (id(unit) in context.get("new_relations", ()) or
            bool(_declarations(unit).difference(context.get("shown") or ())))


def _edits(transcript, root):
    """Claude successful Edit/Write calls only. Never infer edits from prose."""
    pending, edits = {}, {}
    for position, event in enumerate(digest_engine.records(transcript, "claude")):
        blocks = (event.get("message") or {}).get("content")
        if not isinstance(blocks, list):
            continue
        for block in blocks:
            if not isinstance(block, dict):
                continue
            if (event.get("type") == "assistant" and block.get("type") == "tool_use"
                    and block.get("name") in ("Edit", "Write") and block.get("id")):
                path = (block.get("input") or {}).get("file_path")
                if isinstance(path, str):
                    pending[block["id"]] = (os.path.relpath(os.path.join(root, path), root),
                                            position)
            if event.get("type") == "user" and block.get("type") == "tool_result":
                call = pending.pop(block.get("tool_use_id"), None)
                if call and not block.get("is_error"):
                    edits[call[0]] = call[1]
    return edits


def _comprehension(unit, context):
    return context.get("signals", {}).get(id(unit), int(bool(unit.get("comments")))),


def grouped(units):
    """Each comment defines one group. Shared reads never merge two groups."""
    position = {ref: index for index, unit in enumerate(units) for ref in unit["refs"]}
    groups = []
    for unit in units:
        for comment in unit.get("comments") or ():
            members = sorted({position[ref] for ref in comment["refs"] if ref in position})
            if len(members) >= 2:
                groups.append(members)
    return groups


def _relations(units):
    for members in grouped(units):
        yield frozenset(key for i in members for key in _declarations(units[i])), members


def _by_groups(units):
    """Order by comment group, then ungrouped reads. The cap still stops at a unit."""
    groups = grouped(units)
    claimed = {index for group in groups for index in group}
    order = list(dict.fromkeys(index for group in groups for index in group))
    order += [index for index in range(len(units)) if index not in claimed]
    return [units[index] for index in order]


def _symbols(unit):
    """The production symbols one consolidated read exposes, as qualified identities.

    `_declarations` is the harness's own notion of what a unit proves, and it also names a complete
    read that declares nothing -- a `None` symbol, for which the catalogue still renders a ref.
    Proximity is about SYMBOLS, so that placeholder is dropped here: a read of a text file, of an
    unparsed file or of a comment-only module consumes a read event and names no symbol, which is
    exactly the difference the ticket draws between an observed symbol and a file read.
    """
    return {declaration for declaration in _declarations(unit) if declaration[2] is not None}


def _read_positions(units):
    """Each attested read event's place in the session's read order, read from the refs alone.

    `_read_rank` already orders a ref by the work sequence and the read's rank inside it, which is
    the order the reads were made. A unit that consolidation merged several reads into keeps every
    one of their refs, so the events survive the text's de-duplication: `A B C A D` stays five
    events even when the second `A` shares a unit with the first, and the distance between two
    symbols is counted on the reads, never on the units a selection happens to hold.
    """
    order = {}
    for ref in sorted((ref for unit in units for ref in unit.get("refs") or ()), key=_read_rank):
        if ref not in order:
            order[ref] = len(order)
    return order


def _events(units):
    """One item per READ EVENT: `(position, unit index, symbols that read exposed)`.

    Several declarations returned by the same read share one position -- no order is invented
    inside one result -- and a unit that absorbed a re-read contributes one item per ref, all
    carrying that unit's symbols, because a re-read of one version is one exploration made twice.
    """
    positions = _read_positions(units)
    events = []
    for index, unit in enumerate(units):
        symbols = tuple(sorted(_symbols(unit), key=repr))
        for ref in sorted((ref for ref in unit.get("refs") or () if ref in positions),
                          key=_read_rank):
            events.append((positions[ref], index, symbols))
    return sorted(events, key=lambda event: event[0])


def proximity_pairs(units):
    """The local pairs `audit_reuse.proximity` reports, each weighted 1/(1+d) on READ POSITIONS.

    One item per READ EVENT -- its position in the session's own read order, from the refs, with
    the set of symbols it exposed -- never one item per consolidated unit. That is what keeps `d` a
    count of read events, and it is also what stops an order being invented inside one result:
    several declarations returned by the same read share one position, so the distance between any
    two of them is 0 and no figure here distinguishes them. What the primitive contributes is its
    own semantics, not a copy of them: its local window, at most one contribution per unordered
    pair per session (so a repeat or a retry never counts twice), and pairs only -- no transitive
    closure, which the ticket forbids. A pair of units is weighted by the CLOSEST two events that
    belong to it, which is what a repeated read recovers: with `A B C A D`, the second read of `A`
    is one event from `D`, so `A` and `D` pair at 1/(1+1) even though consolidation put them three
    units apart.

    Two reads that expose no symbol earn nothing, and a read that exposes nothing the other does not
    already expose is a repeat rather than a group of distinct symbols: both are skipped, so they
    cannot inflate a score. Two reads of the SAME VERSION of a file are skipped for the same reason
    -- a repeat of one version counts once per event, so it is one file explored once, never a
    group of two -- and two events of one unit are one identity, so they never pair with each other.
    The ticket's identity rule is the other half of that sentence: a different fingerprint starts
    another identity, so a re-read of one path after an edit is two identities near each other and
    does pair; it is the `(path, version)` pair, not the path, that says the two reads are one.
    """
    events = _events(units)
    item_unit = {position: index for position, index, _symbols_ in events}
    items = [(position, symbols) for position, _index, symbols in events]
    found = {}
    for left, right in proximity([items]):
        if not left[1] or not right[1]:
            continue
        here, there = set(left[1]), set(right[1])
        if here <= there or there <= here:
            continue
        if ({declaration[:2] for declaration in here}
                & {declaration[:2] for declaration in there}):
            continue
        left_unit, right_unit = item_unit[left[0]], item_unit[right[0]]
        if left_unit == right_unit:
            continue
        key = (min(left_unit, right_unit), max(left_unit, right_unit))
        # The closest two events the pair is made of: the minimum distance observed in the session,
        # which is the LARGEST of the 1/(1+d) weights, and still one contribution per pair.
        weight = 1 / (1 + abs(left[0] - right[0]))
        found[key] = max(found.get(key, weight), weight)
    return found


def proximity_scores(units):
    """What each read's neighbourhood weighs: the sum of the 1/(1+d) of the pairs it belongs to.

    A read the primitive reports no pair for weighs nothing, and a session where nothing is near
    anything is a session every score of which is 0 -- the case the ticket calls "no signal".
    """
    scores = [0.0] * len(units)
    pairs = proximity_pairs(units)
    for (left, right), weight in pairs.items():
        scores[left] += weight
        scores[right] += weight
    return pairs, scores


def _by_proximity(units):
    """Order by the weight each read's neighbourhood carries, ties in the product's read order.

    The order is a preference between READS, never between the declarations one read returned, and
    it is no closure: a read earns only the pairs it is itself in. Ties fall back to the read order
    `_retain` would have charged, so a session with no signal at all comes back unchanged rather
    than permuted.
    """
    _pairs, scores = proximity_scores(units)
    position = {id(unit): index for index, unit in enumerate(units)}
    return sorted(units, key=lambda unit: (-scores[position[id(unit)]], position[id(unit)]))


def _signal_keys(units, context):
    """Each unit's key under each of the four signals #122 names, as the group it falls in.

    A KEY, not a position: two units with the same key are units the signal cannot separate, and
    the combination must not read the product's read order as a fifth vote (that is what a stable
    sort would do). `_average_ranks` turns these into ranks with the ties shared.
    """
    inside = {index for group in grouped(units) for index in group}
    position = {id(unit): index for index, unit in enumerate(units)}
    return {
        "recurrence": {id(unit): tuple(-value for value in _recurrence(unit, context))
                       for unit in units},
        "group": {id(unit): (0 if position[id(unit)] in inside else 1,) for unit in units},
        "comprehension": {id(unit): tuple(-value for value in _comprehension(unit, context))
                          for unit in units},
        # Novelty is a preference, never an exclusion: code an earlier proposal carried is shown
        # LAST, not dropped, so a unique discovery is never denied (story 5) and nothing leaves the
        # digest that the cap would have kept.
        "novelty": {id(unit): (0 if _novel(unit, context) else 1,) for unit in units},
    }


def _average_ranks(keys):
    """One signal's ranks, tied units sharing the average of the positions they occupy: a signal
    that cannot separate two units says nothing about them, and contributes nothing either way."""
    ordered = sorted(keys.items(), key=lambda item: item[1])
    ranks, index = {}, 0
    while index < len(ordered):
        end = index
        while end + 1 < len(ordered) and ordered[end + 1][1] == ordered[index][1]:
            end += 1
        for position in range(index, end + 1):
            ranks[ordered[position][0]] = (index + end) / 2
        index = end + 1
    return ranks


def _combined(units, context, without=()):
    """F, and G when `without` drops recurrence: the four signals of #122 combined.

    Novelty primes, on the terms story 11 sets ("la nouveauté prime sur la récurrence à intérêt
    comparable"), and the remaining signals then vote as average ranks, ties shared, so a signal
    that cannot separate two units neither wins nor loses. Read order decides only a true tie,
    which keeps the combination's answer inside the product's own order.

    `sum(ranks.values())` is what makes F and G comparable: both are the same four signals over the
    same units, and G is F with one term removed, which is exactly the marginal #130 asks for.
    """
    keys = _signal_keys(units, context)
    votes = {name: _average_ranks(key) for name, key in keys.items() if name not in without}
    position = {id(unit): index for index, unit in enumerate(units)}
    return sorted(units, key=lambda unit: (keys["novelty"][id(unit)],
                                           sum(rank[id(unit)] for rank in votes.values()),
                                           position[id(unit)]))


def _preferred(units, variant, context):
    """The order one variant prefers, of the same units: a stable sort by its own criterion, so
    units it ranks alike stay in the read order the product met them in, and a variant that sees
    nothing it recognises returns the product's order untouched."""
    if variant == "B":
        return sorted(units, key=lambda unit: tuple(-value for value in _recurrence(unit, context)))
    if variant == "C":
        return _by_groups(units)
    if variant == "D":
        return sorted(units, key=lambda unit: tuple(-value for value in _comprehension(unit, context)))
    if variant == "E":
        return sorted(units, key=lambda unit: 0 if _novel(unit, context) else 1)
    if variant == "F":
        return _combined(units, context)
    if variant == "G":
        return _combined(units, context, without=("recurrence",))
    if variant in PROXIMITY:
        return _by_proximity(units)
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

    J (#192) is the same contract: a reordering of the same units, charged by the same `_retain`, so
    it can only ever select among observations the product consolidated, and it changes nothing at
    all when the session fits the cap.
    """
    if variant not in VARIANTS + PROXIMITY:
        raise ValueError(f"unknown selection variant {variant!r}")
    context = context or {}
    if sum(unit_chars(unit) for unit in units) <= BUDGET:
        return _retain(units)
    return _retain(_preferred(list(units), variant, context))


def unit_symbols(unit, root):
    """The declarations one unit proves, by their qualified names, sorted.

    A partial read already carries them: `_fragment` is what renders them, and `evidence` refuses a
    partial read without one. For complete reads use the original bytes with the product's
    `symbol_proofs_in`: the same proofs admission would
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
        context = selection_context(digest, units, shown)
        if variant in ("D", "F", "G") and sum(map(unit_chars, units)) > BUDGET:
            edits = _edits(transcript, attempt["root"]) if host == "claude" else {}
            comments = [c for u in units for c in u.get("comments", [])]
            signals = {}
            for unit in units:
                related = [c for c in comments if set(c["refs"]).intersection(unit["refs"])]
                edited = any(edits.get(unit["path"], -1) > c["position"] for c in related)
                signals[id(unit)] = int(bool(related)) + int(edited)
            context["signals"] = signals
        return retained(list(units), variant, context)

    original = digest_engine._retain
    digest_engine._retain = _selected
    try:
        session = session_unit(transcript, attempt["root"], attempt["id"], host=host,
                               captures=attempt.get("captures"), scope=Scope(attempt["root"]))
    finally:
        digest_engine._retain = original
    if session is not None and len(captured) != 1:
        raise RuntimeError(f"{len(captured)} consolidations for one session: the probe did not "
                           f"see `_retain` once, so the variants were not compared on the same "
                           f"inputs")
    return session, (captured[0] if captured else [])


def _showing(units, root):
    """What the prompt of one cycle carried, as the `(path, version, symbol)` keys the next cycle has to
    treat as already shown: the approximation of "déjà montré" the spec names, the LAST proposal
    and not a permanent record. The product keeps none of this (ADR-0003 declined it), so it is
    the harness's own bookkeeping, and it is why E and F are an offline comparison only."""
    return ({key for unit in units for key in _declarations(unit)} |
            {relation for relation, _ in _relations(units)})


def _held_figures(sessions, roots):
    """The counters of the observations a list of digest sessions holds, each session measured
    against the root it was read in: one session's units, summed, never a re-read of the tree.
    """
    out = {field: 0 for field in ("observations", "refs", "symbols", "extract_chars",
                                 "chars")}
    for session in sessions:
        for field, value in figures(session["units"], roots.get(session["session"], "")).items():
            out[field] += value
    return out


def proposal_ticks(lines, every):
    """Zero-based task positions. A recorded call wins over the cold-start schedule."""
    if every < 1:
        raise ValueError("positive proposal cadence required")
    recorded = {i for i, line in enumerate(lines) if line.get("reply") is not None}
    # Native last_propose starts at -1, now at 0 before the first task.
    return recorded or set(range(max(0, every - 2), len(lines), every))


def fold_cycles(lines, variant, host="claude", key="replay", shown=None, ticks=None):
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

    The WINDOW is measured too, because it is the one selection no variant touches (#130): what
    it dropped this cycle (`window_dropped`, with the sessions it named and the material they
    carried) and what it then held (`in_window`, the material the prompt could actually cite).
    Without them `kept` would credit a cycle with material the proposer never sees, and a
    window that overflows would be invisible in a table of totals.
    """
    digest = Digest()
    stage = CodeMemory(key, runner=None, model="replay")
    stage.digest = digest
    already = set(shown or ())
    cold = True
    cycles, inputs, kept_units, windows, by_session = [], [], [], [], []
    # Which checkout each absorbed session was read in, so a session the window drops is measured
    # against the root it really came from and not against the cycle that evicted it.
    session_root = {}
    for index, line in enumerate(lines):
        root = line["attempts"][0]["root"] if line["attempts"] else ""
        sessions, consolidated, left = [], [], []
        for attempt in line["attempts"]:
            session, units = _absorb(line["run_dir"], attempt, variant, digest, already, host)
            consolidated += units
            by_session.append(units)
            if session is not None:
                held = list(digest.sessions)
                digest.absorb(session)
                session_root[session["session"]] = attempt["root"]
                window = {retained_session["session"] for retained_session in digest.sessions}
                left += [gone for gone in held if gone["session"] not in window]
                # A session can also leave on ARRIVAL, when its newest message is older than
                # the eight the window already holds: it is not in `held`, and it is still the
                # one the window dropped.
                if session["session"] not in window:
                    left.append(session)
                sessions.append(session)
        mine = [unit for session in sessions for unit in session["units"]]
        consolidated_units = figures(consolidated, root)
        kept = figures(mine, root)
        prompt = stage._proposal_prompt()
        tick = ticks is None or index in ticks
        cycles.append({
            "cycle": index, "name": line["task"], "cold_start": cold, "proposal_tick": tick,
            "sessions": [session["id"] for session in sessions],
            "window": len(digest.sessions),
            # The window, measured: the sessions it dropped this cycle and what they carried,
            # then what it holds and the prompt can cite. `kept` above is retention's answer;
            # these two are the window's, and they are why a cycle can keep more than it shows.
            "window_dropped": {"sessions": [gone["session"] for gone in left],
                               "material": _held_figures(left, session_root)},
            "in_window": _held_figures(digest.sessions, session_root),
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
        # Diagnostic renders between proposals never change the novelty baseline.
        if tick:
            cold = False
            already = _showing([unit for session in digest.sessions
                                for unit in session["units"] if citable(unit)], root)
    return {"variant": variant, "cycles": cycles, "digest": digest, "stage": stage,
            "inputs": inputs, "inputs_by_session": by_session, "kept": kept_units,
            "windows": windows, "roots": session_root}


def _identity(unit):
    """What makes two consolidated units the same input: the refs, the path and the code. The
    variants only ever reorder these objects, so the comparison is of what the product built."""
    return (tuple(unit["refs"]), _key(unit), unit.get("origin"), unit.get("content"),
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


def _recovered_refs(kept, control):
    """The refs one order recovers: the ones it kept that the control's digest cannot resolve.

    The same measurement `_recovered` counts, kept as refs so two orders can be compared read by
    read -- which is what says whether a local group is what a comment already named, or other
    reads beside it.
    """
    return {ref for _unit, refs in _gained(kept, control) for ref in refs}


def _recovered(kept, control, root):
    """What one variant recovered in one cycle, in the counters #130 publishes."""
    out = {field: 0 for field in RECOVERED}
    for unit, refs in _gained(kept, control):
        out["observations"] += 1
        out["refs"] += len(refs)
        out["symbols"] += len(unit_symbols(unit, root))
        out["extract_chars"] += len(unit.get("content") or "")
    return out


def compare(lines, names=VARIANTS, host="claude", key="replay", shown=None, ticks=None):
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
    folds = {}
    for name in names:
        start = time.process_time_ns()
        folds[name] = fold_cycles(lines, name, host=host, key=key, shown=shown, ticks=ticks)
        folds[name]["cpu_ns"] = time.process_time_ns() - start
    plain = fold_cycles(lines, None, host=host, key=key, shown=shown, ticks=ticks)
    differing = sum(1 for name in names
                    if [[_identity(unit) for unit in units]
                        for units in folds[name]["inputs_by_session"]]
                    != [[_identity(unit) for unit in units]
                        for units in plain["inputs_by_session"]])
    control = sum(1 for left, right in zip(folds["A"]["cycles"], plain["cycles"])
                  if left["kept"] != right["kept"] or left["lost"] != right["lost"]
                  or left["prompt"] != right["prompt"])
    roots = [line["attempts"][0]["root"] if line["attempts"] else "" for line in lines]
    for name in names:
        for index, cycle in enumerate(folds[name]["cycles"]):
            cycle["recovered"] = _recovered(folds[name]["kept"][index],
                                            folds["A"]["kept"][index], roots[index])
    return {"folds": folds, "plain": plain, "inputs_differing": differing,
            "control_differs": control,
            "inputs_checked": len(plain["inputs_by_session"])}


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


def _archive(directory, folds, lines):
    target = Path(directory).resolve()
    if target.is_relative_to(Path(REPO)):
        raise ValueError("private replay archive must be outside this checkout")
    target.mkdir(mode=0o700, parents=True, exist_ok=False)
    costs = {}
    for name, fold in folds.items():
        records = [{"digest": Digest(window).state(), "prompt": cycle["prompt"],
                    "proposal": None, "historical_task_reply": line.get("reply")}
                   for window, cycle, line in zip(fold["windows"], fold["cycles"], lines)]
        (target / f"{name}.json").write_text(json.dumps(records), encoding="utf-8")
        sizes = [len(json.dumps(r["digest"], ensure_ascii=False,
                                separators=(",", ":")).encode()) for r in records]
        costs[name] = {"cpu_ns": fold["cpu_ns"], "peak_digest_bytes": max(sizes, default=0)}
    (target / "costs.json").write_text(json.dumps(costs, indent=2), encoding="utf-8")


def report(lines, host="claude", key="replay", source=None, shown=None, archive=None):
    """The comparison as one JSON document: counters and examples, never transcript content.

    It carries no merit claim. What it states is what each order would have kept, lost and
    recovered on these inputs, what the prompt would have cost, where the cold start differs from
    the cycles after it, and what recurrence alone adds to a combination that already has the rest
    (F against G). Whether that is worth a product change is #131's question, not this script's.
    """
    ticks = proposal_ticks(lines, (source or {}).get("every", 1))
    compared = compare(lines, host=host, key=key, shown=shown, ticks=ticks,
                       names=VARIANTS + PROXIMITY)
    folds = compared["folds"]
    if archive:
        _archive(archive, folds, lines)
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
                    "sessions": cycle["sessions"], "proposal_tick": cycle["proposal_tick"],
                    "consolidated": cycle["consolidated"],
                    # The window is not a variant: what it dropped and what it holds are
                    # reported on every variant alike, so a table cannot blame an order for
                    # an eviction the product performed.
                    "window_dropped": cycle["window_dropped"],
                    "in_window": cycle["in_window"],
                    "variants": {name: folds[name]["cycles"][cycle["cycle"]] | {"prompt": None}
                                 for name in VARIANTS}}
                   for cycle in cycles],
        "totals": {name: totals(folds[name]["cycles"]) for name in VARIANTS},
        "cold_start": _block([c for c in cycles if c["cold_start"]], folds),
        "later": _block([c for c in cycles if not c["cold_start"]], folds),
    }
    document["schema"] = SCHEMA
    document["absence"] = None
    document["protocol"] = {
        "cycle": "fixture batch" if (source or {}).get("synthetic") else "historical task",
        "render": "once per batch, no proposer", "declared_cadence": (source or {}).get("every"),
        "proposals_admissions_delivery": None,
        "reason": "no proposal or admission generated during replay"}
    if (source or {}).get("every"):
        document["protocol"].update(
            render="diagnostic per task, novelty advances only at proposal ticks",
            ticks="recorded calls" if any(line.get("reply") is not None for line in lines)
            else "simulated from cold-start cadence")
    # What the rendered prompt volume is, and is not: this fold runs no proposer, so it admits
    # nothing and `proposer_catalogue()` is empty in every variant. The volume below is the DIGEST
    # the product would render, not a prompt a paid tick ever sent -- the catalogue it would also
    # carry is #95/#111's subject and is identical across variants by construction.
    document["prompt_volume"] = {
        "states": "the product's own render of the digest this variant keeps",
        "excludes": "the admitted Code Memory catalogue, empty here because no proposer runs",
        "catalogue_entries": sum(len(fold["stage"].facts) for fold in folds.values()) // len(folds),
        "read_as": "characters of prompt the digest costs, never tokens and never a saving"}
    document["recurrence_marginal"] = marginal(folds)
    document["guard"] = {name: refusal_guard(lines, folds, name) for name in VARIANTS}
    def symbols(unit):
        return [name for _, _, name in _declarations(unit) if name is not None]

    document["saturation"] = {name: saturation(folds[name], symbols) for name in VARIANTS}
    document["examples"] = examples(folds)
    # Apart from the table, never in it: H is a render and I is a projection (#130).
    document["slimming"] = slimming(folds)
    document["symbolic_split"] = symbolic_split(folds, lines)
    # Apart from the table, never in it: J answers #192's local question, and #130 keeps ownership
    # of the A-G comparison this harness publishes (`published()` does not project J at all).
    document["proximity"] = proximity_report(folds, lines, symbols)
    return document


def marginal(folds):
    """What recurrence adds to the combination: F against G, cycle by cycle and in total.

    This is the marginal contribution #130 asks for. It is a comparison of two ORDERS on the same
    units, so it says what a recurrence term changes in what the proposer keeps, never that the
    recurrence term is right: ADR-0003 declined recurrence as a product rule, and this figure is
    the measure a later decision would have to argue against.
    """
    per_cycle = []
    for index, (combination, without) in enumerate(zip(folds["F"]["cycles"],
                                                       folds["G"]["cycles"])):
        per_cycle.append({
            "cycle": combination["cycle"], "cold_start": combination["cold_start"],
            "kept": {field: combination["kept"][field] - without["kept"][field]
                     for field in ("observations", "refs", "symbols", "extract_chars")},
            # A difference of counts is not the only difference: a term can swap WHICH observation
            # is kept without changing how many, and a table of totals would call that "no effect".
            "same_refs": _refs(folds["F"]["kept"][index]) == _refs(folds["G"]["kept"][index]),
            "prompt_chars": combination["prompt_chars"] - without["prompt_chars"],
        })
    total = {field: 0 for field in ("observations", "refs", "symbols", "extract_chars",
                                    "prompt_chars")}
    for row in per_cycle:
        for field in ("observations", "refs", "symbols", "extract_chars"):
            total[field] += row["kept"][field]
        total["prompt_chars"] += row["prompt_chars"]
    differing = sum(1 for row in per_cycle if not row["same_refs"])
    return {"delta": "F - G", "per_cycle": per_cycle, "total": total,
            "cycles_differing": differing,
            "what": "recurrence's marginal contribution: F against G on the same units. A cycle "
                    "counts as differing when the two keep different refs, whether or not the "
                    "counts move."}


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

    `dropped_validity` separately measures whether the omitted refs' original proofs still
    match the available cycle checkout. A valid omitted proof remains uncitable; validity says
    nothing about its utility. Missing roots produce an explicit unknown, never a valid zero.

    `stale_kept` counts the kept units whose proof no longer verifies in the corpus tree, and is
    `None` when the tree is not on disk: a missing root is not a stale proof, and this counter is
    never allowed to read as one (the traces are out of git, #129 AC4).
    """
    cycles = folds[variant]["cycles"]
    roots = [line["attempts"][0]["root"] if line["attempts"] else "" for line in lines]
    counts = {"cycles": len(cycles), "dropped_refs": 0, "dropped_refs_resolving": 0,
              "symbols_checked": 0, "resolved_more_than_the_digest_would": 0,
              "stale_kept": 0 if cycles else None, "roots_present": 0, "violations": [],
              "dropped_refs_valid": 0, "dropped_refs_unverifiable": 0,
              "dropped_refs_valid_fraction": None, "dropped_validity": []}
    for field in ("dropped_symbols", "dropped_symbols_valid", "dropped_symbols_resolving",
                  "dropped_symbols_unverifiable", "previous_refs_evicted"):
        counts[field] = 0
    for index, cycle in enumerate(cycles):
        here = roots[index]
        digest = Digest(folds[variant]["windows"][index])
        previous = folds[variant]["windows"][index - 1] if index else []
        evicted = [unit for session in previous if session["session"] in
                   cycle["window_dropped"]["sessions"] for unit in session["units"]]
        material = folds[variant]["inputs"][index] + evicted
        full = _session_digest(material)
        held = {ref for session in digest.sessions for unit in session["units"]
                for ref in unit["refs"]}
        validity = {"cycle": cycle["cycle"], "dropped": 0, "valid": 0, "unverifiable": 0,
                    "symbols": 0, "valid_symbols": 0, "unverifiable_symbols": 0}
        for unit in material:
            for ref in unit["refs"]:
                if ref in held:
                    continue
                proof_root = unit.get("origin") or folds[variant]["roots"].get(
                    ref.rsplit("/", 1)[0], here)
                proof_available = bool(proof_root and os.path.isdir(proof_root))
                for symbol in unit_symbols(unit, proof_root):
                    source = {"ref": ref, "symbol": symbol}
                    proof = full.evidence(source, proof_root)[0]
                    validity["symbols"] += 1
                    if not proof_available or proof is None:
                        validity["unverifiable_symbols"] += 1
                    elif verify_proof(proof_root, proof):
                        validity["valid_symbols"] += 1
                    if digest.evidence(source, proof_root)[-1] != "out-of-digest":
                        counts["dropped_symbols_resolving"] += 1
                        counts["violations"].append(dict(source, cycle=index,
                                                         what="dropped declaration visible"))
                if unit in evicted:
                    counts["previous_refs_evicted"] += 1
                    continue
                counts["dropped_refs"] += 1
                validity["dropped"] += 1
                if not proof_available:
                    validity["unverifiable"] += 1
                elif verify_file(proof_root, unit.get("proof") or {}):
                    # the unit's `proof` is the observed-version identity, whose verifier is
                    # verify_file -- not a contract proof, which verify_proof now refuses
                    validity["valid"] += 1
                reason = digest.evidence({"ref": ref}, here)[-1]
                if reason != "out-of-digest":
                    counts["dropped_refs_resolving"] += 1
                    counts["violations"].append({"cycle": cycle["cycle"], "ref": ref,
                                                 "what": "a dropped ref still resolves"})
            for ref in unit["refs"]:
                if ref not in held:
                    continue
                current = unit.get("origin") or folds[variant]["roots"].get(
                    ref.rsplit("/", 1)[0], here)
                for symbol in _candidate_symbols(unit, current):
                    counts["symbols_checked"] += 1
                    mine = digest.evidence({"ref": ref, "symbol": symbol}, current)
                    whole = full.evidence({"ref": ref, "symbol": symbol}, current)
                    if mine[0] is not None and whole[0] is None:
                        counts["resolved_more_than_the_digest_would"] += 1
                        counts["violations"].append({"cycle": cycle["cycle"], "ref": ref,
                                                     "symbol": symbol, "what": "resolves what "
                                                     "the full material refuses"})
        validity["valid_fraction"] = (validity["valid"] / validity["dropped"]
                                      if validity["dropped"] and not validity["unverifiable"]
                                      else None)
        validity["unavailable_reason"] = ("a dropped proof's checkout is absent"
                                          if validity["unverifiable"] else
                                          "no ref was dropped" if not validity["dropped"] else None)
        counts["dropped_symbols"] += validity["symbols"]
        counts["dropped_symbols_valid"] += validity["valid_symbols"]
        counts["dropped_symbols_unverifiable"] += validity["unverifiable_symbols"]
        validity["symbol_valid_fraction"] = (
            validity["valid_symbols"] / validity["symbols"]
            if validity["symbols"] and not validity["unverifiable_symbols"] else None)
        validity["symbol_na_reason"] = ("no omitted declaration" if not validity["symbols"]
                                        else "missing checkout or unresolved declaration"
                                        if validity["unverifiable_symbols"] else None)
        counts["dropped_validity"].append(validity)
        counts["dropped_refs_valid"] += validity["valid"]
        counts["dropped_refs_unverifiable"] += validity["unverifiable"]
        if here and os.path.isdir(here):
            counts["roots_present"] += 1
            if counts["stale_kept"] is not None:
                for unit in folds[variant]["kept"][index]:
                    ref = unit["refs"][0]
                    origin = unit.get("origin") or folds[variant]["roots"][ref.rsplit("/", 1)[0]]
                    proofs = [full.evidence({"ref": ref, "symbol": name}, origin)[0]
                              for name in unit_symbols(unit, origin)]
                    if any(proof and not verify_proof(origin, proof) for proof in proofs):
                        counts["stale_kept"] += 1
        else:
            # A cycle whose tree is gone cannot say whether its proofs are stale. N/A, never 0.
            counts["stale_kept"] = None
    counts["dropped_symbols_valid_fraction"] = (
        counts["dropped_symbols_valid"] / counts["dropped_symbols"]
        if counts["dropped_symbols"] and not counts["dropped_symbols_unverifiable"] else None)
    if counts["dropped_refs"] and not counts["dropped_refs_unverifiable"]:
        counts["dropped_refs_valid_fraction"] = counts["dropped_refs_valid"] / counts["dropped_refs"]
    return counts


def _indent(prompt):
    """The characters leading spaces spend on the render: what an indented render would drop without
    losing a byte of content. Measured on the render, not estimated.

    It reads ZERO on today's prompt because the product renders the proposal digest as compact
    JSON, so H has no indentation saving left to report -- the only slimming this harness can still
    render exactly is the comments section. The counter stays published rather than removed: a
    non-zero figure is the signal that the render went back to an indented form, and a reader who
    compares the page to the JSON should see that day rather than a silently missing row.
    """
    return sum(len(line) - len(line.lstrip(" ")) for line in prompt.splitlines())


def slimming(folds):
    """H, measured apart from A-G: what a slimmer rendering would remove from the prompt.

    None of this is a variant and none of it touches the digest's selection. The render is the
    product's own `_proposal_prompt`, and three things are measured on it: the volume of each of
    its four sections, the leading spaces an indented render spends (zero now that the render is
    compact JSON -- see `_indent`, the counter stays published so a return to indentation shows),
    and what the prompt costs with the comments not rendered at all -- the one slimming this
    harness can still render EXACTLY, because its seam is the digest the product renders, never the
    renderer, which no experiment may copy.
    """
    stage = CodeMemory(folds["A"]["stage"].repo, runner=None, model="replay")
    cycles = []
    previous = set()
    for index, cycle in enumerate(folds["A"]["cycles"]):
        window = folds["A"]["windows"][index]
        stage.digest = Digest([session for session in window if session["session"] not in previous])
        fresh_chars = len(stage._proposal_prompt())
        previous = {session["session"] for session in window}
        lean_digest = Digest()
        lean_digest.sessions = [
            dict(session, units=[{key: value for key, value in unit.items() if key != "comments"}
                                 for unit in session["units"]])
            for session in folds["A"]["windows"][index]]
        stage.digest = lean_digest
        lean = stage._proposal_prompt()
        cycles.append({"cycle": cycle["cycle"], "cold_start": cycle["cold_start"],
                       "prompt_chars": cycle["prompt_chars"], "sections": cycle["sections"],
                       "indent_chars": _indent(cycle["prompt"]),
                       "fresh_sessions_only": fresh_chars,
                       "comments_not_rendered": len(lean),
                       "saved_by_dropping_comments": cycle["prompt_chars"] - len(lean)})
    total = {"prompt_chars": 0, "comments_not_rendered": 0, "saved_by_dropping_comments": 0,
             "indent_chars": 0, "fresh_sessions_only": 0,
             "sections": {name: 0 for name in (cycles[0]["sections"] if cycles
                                               else [name for name, _header in SECTIONS])}}
    for cycle in cycles:
        for field in ("prompt_chars", "comments_not_rendered", "saved_by_dropping_comments",
                      "indent_chars", "fresh_sessions_only"):
            total[field] += cycle[field]
        for name in total["sections"]:
            total["sections"][name] += cycle["sections"][name]
    return {"what": "H - the rendered prompt, section by section, and what a slimmer render "
                    "would remove; never a row of the A-G comparison",
            "cycles": cycles, "total": total}


def symbolic_split(folds, lines):
    """Compare only the first overflowing whole observation per session.

    Earlier units keep their charge. Do not spend the same headroom twice.
    """
    cycles = []
    for index, cycle in enumerate(folds["A"]["cycles"]):
        here = lines[index]["attempts"][0]["root"] if lines[index]["attempts"] else ""
        held = {ref for unit in folds["A"]["kept"][index] for ref in unit["refs"]}
        dropped = [unit for unit in folds["A"]["inputs"][index]
                   if not any(ref in held for ref in unit["refs"])]
        complete = [unit for unit in dropped if not unit.get("partial")]
        groups = []
        seen = set()
        for unit in dropped:
            sid = unit["refs"][0].rsplit("/", 1)[0]
            if sid in seen:
                continue
            seen.add(sid)
            if unit.get("partial"):
                continue
            used = sum(unit_chars(u) for u in folds["A"]["kept"][index]
                       if u["refs"][0].rsplit("/", 1)[0] == sid)
            groups.append(subgroup(unit, BUDGET - used, _session_digest([unit]),
                                   folds["A"]["roots"].get(sid, here)))
        cycles.append({
            "cycle": index, "groups": groups,
            "dropped_units": len(dropped), "dropped_complete_units": len(complete),
            "dropped_extract_chars": sum(len(unit.get("content") or "") for unit in dropped),
            "dropped_declarations": sum(len(unit_symbols(unit, here)) for unit in complete),
            "no_coherent_fit": sum(group["no_coherent_fit"] for group in groups),
            "recoverable_extract_chars": sum(g["recoverable_extract_chars"] for g in groups)})
    total = {field: sum(row[field] for row in cycles)
             for field in ("dropped_units", "dropped_complete_units", "dropped_extract_chars",
                           "dropped_declarations", "no_coherent_fit", "recoverable_extract_chars")}
    return {"status": "projection", "cycles": cycles, "total": total}


def _refs(units):
    """The refs a cycle's kept units can be cited by, as a comparable tuple: the identity a
    proposal uses, never the unit dicts themselves (two variants build equal units, not the same
    objects, so `==` on the dicts would compare more than the report means)."""
    return tuple(sorted(ref for unit in units for ref in unit["refs"]))


def _brief(units):
    """One side of a before/after example: what a proposal could cite, and what it would cost.
    Paths, refs and character counts only -- never the code, which is not this report's to publish.
    """
    return [{"path": unit["path"], "refs": list(unit["refs"]), "chars": unit_chars(unit),
             "partial": bool(unit.get("partial"))} for unit in units]


def examples(folds, limit=3):
    """Before/after pairs, cycle by cycle, wherever a variant kept something else than the control
    -- the material #130 asks for so a decision can be tied to what would have changed."""
    out = []
    for name in VARIANTS[1:]:
        shown = 0
        for index, cycle in enumerate(folds[name]["cycles"]):
            control = folds["A"]["cycles"][index]
            if cycle["kept"] == control["kept"]:
                continue
            out.append({"cycle": cycle["cycle"], "variant": name,
                        "before": _brief(folds["A"]["kept"][index]),
                        "after": _brief(folds[name]["kept"][index])})
            shown += 1
            if shown >= limit:
                break
    return out


def _comment_groups(folds):
    """#192's third arm: the comment grouping, folded beside the chronology and beside proximity.

    The ticket asks for a three-way comparison on the same observations -- chronology, comment
    groups, local proximity -- and for the comments' contribution to be MEASURED separately rather
    than asserted as a baseline. C is #130's own grouping (`_by_groups`), so nothing here
    re-implements it: one comment defines one group, and the group's reads come first, in the order
    the comment names them.

    What the block reports, cycle by cycle, is `groups` (the comment groups the agent's own text
    forms, and the largest of them), `reads_with_a_comment`, each arm's `kept` counters and
    rendered `prompt_chars`, whether C and J keep the same refs, and the refs each recovers over
    the control -- shared, comment-group-only and proximity-only. The totals repeat that as counts:
    a ref is a `session/sequence.rank` name, so one spelling can stand for a read in each cycle and
    only a per-cycle list says WHICH read was recovered.

    `comment_section_chars` is the prompt volume the comments themselves take on each arm's own
    render, read off the product's sections: the one cost a comment can be charged without a model.
    """
    cycles = []
    for index, control in enumerate(folds["A"]["cycles"]):
        units = folds["J"]["inputs"][index]
        groups = grouped(units)
        from_groups = _recovered_refs(folds["C"]["kept"][index], folds["A"]["kept"][index])
        from_proximity = _recovered_refs(folds["J"]["kept"][index], folds["A"]["kept"][index])
        cycles.append({
            "cycle": control["cycle"], "cold_start": control["cold_start"],
            "groups": len(groups),
            "largest_group": max((len(group) for group in groups), default=0),
            "reads_with_a_comment": sum(1 for unit in units if unit.get("comments")),
            "control": {"kept": control["kept"], "prompt_chars": control["prompt_chars"]},
            "comment_groups": {"kept": folds["C"]["cycles"][index]["kept"],
                               "prompt_chars": folds["C"]["cycles"][index]["prompt_chars"]},
            "proximity": {"kept": folds["J"]["cycles"][index]["kept"],
                          "prompt_chars": folds["J"]["cycles"][index]["prompt_chars"]},
            "same_refs": _refs(folds["C"]["kept"][index]) == _refs(folds["J"]["kept"][index]),
            "recovered": {"comment_groups": sorted(from_groups),
                          "proximity": sorted(from_proximity),
                          "shared": sorted(from_groups & from_proximity),
                          "comment_groups_only": sorted(from_groups - from_proximity),
                          "proximity_only": sorted(from_proximity - from_groups)},
            "comment_section_chars": {name: folds[arm]["cycles"][index]["sections"]["comments"]
                                      for name, arm in ARMS.items()},
        })
    control_totals = totals(folds["A"]["cycles"])
    group_totals = totals(folds["C"]["cycles"])
    proximity_totals = totals(folds["J"]["cycles"])
    return {
        "what": "C against J against the chronology, on the SAME consolidated observations: the "
                "three-way comparison #192 asks for, with the comments' contribution measured "
                "apart",
        "variant": "C", "name": NAMES["C"],
        "against": {"variant": "J", "name": NAMES["J"]},
        "grouping": "one Code Memory Comment defines one group: the reads of the call series it "
                    "followed, in the order the comment names them (#130)",
        "cycles": cycles,
        "totals": {
            "cycles": len(cycles),
            "groups": sum(cycle["groups"] for cycle in cycles),
            "reads_with_a_comment": sum(cycle["reads_with_a_comment"] for cycle in cycles),
            "control": control_totals, "comment_groups": group_totals,
            "proximity": proximity_totals,
            "recovered": {name: sum(len(cycle["recovered"][name]) for cycle in cycles)
                          for name in ("comment_groups", "proximity", "shared",
                                       "comment_groups_only", "proximity_only")},
            "cycles_differing": sum(1 for cycle in cycles if not cycle["same_refs"]),
            "prompt_chars": {
                "comment_groups": group_totals["prompt_chars"] - control_totals["prompt_chars"],
                "proximity": proximity_totals["prompt_chars"] - control_totals["prompt_chars"]},
            "comment_section_chars": {
                name: totals(folds[arm]["cycles"])["sections"]["comments"]
                for name, arm in ARMS.items()},
        },
        "limits": "a count of recovered refs is not a claim of relevance: the comments a group "
                  "carries cost prompt characters on every arm, no proposal, admission or delivery "
                  "was generated here, and a comment group says what the agent wrote, never what "
                  "the code does.",
    }


def proximity_report(folds, lines, symbols, limit=3):
    """#192's variant, measured APART from the A-G table: the pairs, and what they keep that the
    control does not.

    The question is only the local one -- do reads that happened near each other in ONE session
    name a group worth selecting together when the cap is exceeded -- so nothing here is a claim
    about recurrence between sessions (#212 owns that), about a functional relation between two
    declarations, or about a token saved. A pair is two READS of one session: several declarations
    returned by one result share one position and are never ordered, and two close pairs do not
    make a group of three (pairs only, no transitive closure). What the control and the variant
    would each keep is reported cycle by cycle and in total, because a table of totals hides a
    variant that swaps which observation it keeps without changing how many.

    `guard` is the same `refusal_guard` the A-G table runs, asked of J: no read it dropped is
    citable, and it resolves no symbol the digest would not. `limits` states what the figures
    cannot support, so no reader takes a higher symbol count for a better Code Memory.

    `comment_groups` answers the other half of the ticket's question, on the SAME consolidated
    observations: chronology (A), the comment grouping #130 already owns (C) and this local
    proximity (J), folded side by side, with the comments' contribution measured rather than
    asserted. What each order recovers over the control is kept as refs, so the block says which of
    the reads proximity picks up a comment had already named and which ones no comment mentions --
    and it charges each arm its own rendered prompt, the comment section included.
    """
    cycles = []
    for index, control in enumerate(folds["A"]["cycles"]):
        here = folds["J"]["cycles"][index]
        root = lines[index]["attempts"][0]["root"] if lines[index]["attempts"] else ""
        pairs, scores = proximity_scores(folds["J"]["inputs"][index])
        gained = _gained(folds["J"]["kept"][index], folds["A"]["kept"][index])
        cycles.append({
            "cycle": control["cycle"], "cold_start": control["cold_start"],
            # The candidates, and how the weighting split them: 1/(1+1) for adjacent reads and
            # 1/(1+2) for the furthest pair the primitive reports.
            "pairs": len(pairs),
            "weights": {"1/(1+1)": sum(1 for weight in pairs.values() if weight == 1 / 2),
                        "1/(1+2)": sum(1 for weight in pairs.values() if weight == 1 / 3)},
            "reads_in_a_pair": sum(1 for score in scores if score),
            "control": {"kept": control["kept"], "prompt_chars": control["prompt_chars"]},
            "proximity": {"kept": here["kept"], "prompt_chars": here["prompt_chars"]},
            "gained": here["recovered"],
            "lost": _recovered(folds["A"]["kept"][index], folds["J"]["kept"][index], root),
            "before": _brief(folds["A"]["kept"][index]) if gained else [],
            "after": _brief(folds["J"]["kept"][index]) if gained else [],
        })
    pairs_total = sum(cycle["pairs"] for cycle in cycles)
    comment_groups = _comment_groups(folds)
    return {
        "what": "J - reads near each other in ONE session, as a selection variant of the same "
                "consolidated observations, at the same window and the same 16 000-character cap",
        "variant": "J", "name": NAMES["J"],
        "distance": "1/(1+d), where d counts the read events between two reads of one session; the "
                    "local window is the primitive's own, so no product threshold is introduced",
        "primitive": "audit_reuse.proximity (#209): minimum distance per unordered pair per "
                     "session, a repeat or a retry counted at most once",
        "group": {"member": "one read, whole: the declarations one result returned share one "
                            "position and are never ordered inside it",
                  "size": 2,
                  "closure": "pairs only: two close pairs do not make a group of three",
                  "same_file": "two reads of the SAME version of one path are skipped: a repeat "
                               "counts once per event and is one file explored once. A re-read at "
                               "a new fingerprint is another identity (#192) and does pair"},
        "cycles": cycles,
        "totals": {"cycles": len(cycles), "pairs": pairs_total,
                   "reads_in_a_pair": sum(cycle["reads_in_a_pair"] for cycle in cycles),
                   "control": totals(folds["A"]["cycles"]),
                   "proximity": totals(folds["J"]["cycles"]),
                   "gained": {field: sum(cycle["gained"][field] for cycle in cycles)
                              for field in RECOVERED},
                   "lost": {field: sum(cycle["lost"][field] for cycle in cycles)
                            for field in RECOVERED},
                   "prompt_chars": totals(folds["J"]["cycles"])["prompt_chars"]
                                   - totals(folds["A"]["cycles"])["prompt_chars"]},
        "selection": {"applies": "only when the session exceeds the cap, like every variant",
                      "short_session": "identical to the control, order and render both"},
        "comment_groups": comment_groups,
        "guard": refusal_guard(lines, folds, "J"),
        "saturation": saturation(folds["J"], symbols),
        "examples": [{"cycle": cycle["cycle"], "before": cycle["before"], "after": cycle["after"]}
                     for cycle in cycles if cycle["before"]][:limit],
        "limits": "a higher symbol count is not a better Code Memory: no proposal, admission or "
                  "delivery was generated, no token was measured, and the traces that would make "
                  "this representative are not in the tree. Proximity is never proof of a "
                  "functional relation, and satisfaction of the cap is not relevance.",
    }


def load_fixtures(path):
    """The committed synthetic corpus, read from its declarative document.

    It is fixture DATA, not a run output: every byte is written from the document, so nothing here
    is a transcript an agent ever produced (CLAUDE.md forbids committing those). The document names
    the spec's edge cases so a reader can see which one a cycle is for, and `materialise` turns it
    into the corpus the fold reads -- the same fold an attested corpus goes through.
    """
    with open(path, encoding="utf-8") as fh:
        document = json.load(fh)
    if not isinstance(document.get("cycles"), list) or not document["cycles"]:
        raise ValueError(f"{path} names no cycle to fold")
    return document


def _filler(chars):
    """Deterministic content of exactly `chars` characters: a comment-only file, so it proves no
    declaration and a size can be stated without a megabyte of literal in the fixture."""
    if chars < 4:
        raise ValueError("a filler read needs at least four characters")
    return "# " + "-" * (chars - 3) + "\n"


def _content(read):
    if "content" in read:
        return read["content"]
    if "chars" in read:
        return _filler(int(read["chars"]))
    raise ValueError(f"a read of {read.get('path')!r} carries neither content nor chars")


def _read_events(root, prefix, reads):
    """One call series as a Claude transcript records it: one assistant message carrying every
    read's tool_use, then each result with the file its `toolUseResult` attests."""
    events = [{"type": "assistant", "message": {"content": [
        {"type": "tool_use", "id": f"{prefix}-{position}", "name": "Read",
         "input": {"file_path": os.path.join(root, read["path"])}}
        for position, read in enumerate(reads)]}}]
    for position, read in enumerate(reads):
        content = _content(read)
        full = os.path.join(root, read["path"])
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w", encoding="utf-8") as fh:
            fh.write(content)
        lines = content.count("\n") + 1
        events.append({"type": "user", "message": {"content": [
            {"type": "tool_result", "tool_use_id": f"{prefix}-{position}", "content": content}]},
            "toolUseResult": {"type": "text", "file": {
                "filePath": full, "content": content, "startLine": 1,
                "numLines": lines, "totalLines": lines}}})
    return events


def materialise(document, workdir):
    """Turn a declarative fixture into the corpus the fold reads, under `workdir`.

    One directory per cycle (a task), one transcript per session (an attempt) and a snapshot per cycle
    holding the files the reads return -- the shape `series_lines` and `manifest_corpus` both
    project, so a fixture fold is the same loop as an attested one rather than a second mechanism.
    A session is a list of steps: a single read (`{"path", "content"|"chars"}`), a call series
    (`{"series": [...]}`) which is what a **Code Memory Comment** can join into a group, and an
    optional `comment` the digest attaches to the step before it. A session may also carry
    `at`, an ISO time: the eight-session window keeps the newest by it, so only a dated
    session can show the window ordering anything.
    """
    workdir = str(workdir)
    if (document.get("host") or "claude") != "claude":
        raise ValueError("the fixture adapter writes Claude transcripts only")
    previous_root = None
    lines = []
    for index, cycle in enumerate(document["cycles"]):
        run_dir = os.path.join(workdir, f"cycle-{index:02d}")
        os.makedirs(run_dir, exist_ok=True)
        root = os.path.join(run_dir if index else workdir, document.get("root") or "repo")
        if previous_root:
            shutil.copytree(previous_root, root, dirs_exist_ok=True)
        else:
            os.makedirs(root, exist_ok=True)
        previous_root = root
        attempts = []
        for session in cycle["sessions"]:
            prompt = {"type": "user",
                      "message": {"content": session.get("message") or "read the files"}}
            # An optional `at` dates the session. It is the one thing the eight-session window
            # orders on, so a case that exercises the window has to be able to say when its
            # sessions happened; a fixture that names no time keeps the product's own
            # fallback, which is arrival order (see `digest._order`).
            if session.get("at"):
                prompt["timestamp"] = session["at"]
            events = [prompt]
            for step, read in enumerate(session.get("reads") or ()):
                events += _read_events(root, f"c{step}", read.get("series") or [read])
                if read.get("comment"):
                    events.append({"type": "assistant", "message": {
                        "id": f"m{step}",
                        "content": [{"type": "text", "text": read["comment"]}]}})
            transcript = os.path.join(run_dir, f"{session['id']}.jsonl")
            with open(transcript, "w", encoding="utf-8") as fh:
                fh.write("\n".join(json.dumps(event) for event in events))
            attempts.append({"id": session["id"], "index": len(attempts), "root": root,
                             "transcript": os.path.basename(transcript)})
        lines.append({"task": cycle["name"], "run_dir": run_dir, "attempts": attempts,
                      "resolved": None, "reply": None})
    return lines


def corpus_presence(lines):
    """How much of the corpus the fold would read is actually on disk.

    The attested traces are out of git by design (#129 AC4) and the reference run's attempt roots
    were released, so a clean checkout holds the manifest and no bytes. Counting that here is what
    keeps the report honest: a transcript that is not there is a MISSING INPUT, never a session
    that avoided work, and `main` refuses to publish an A-G table over one.
    """
    counts = {"attempts": 0, "transcripts_present": 0, "transcripts_missing": 0,
              "roots_present": 0, "roots_missing": 0}
    for line in lines:
        for attempt in line["attempts"]:
            counts["attempts"] += 1
            path = os.path.join(line["run_dir"], attempt["transcript"] or "")
            if attempt["transcript"] and (os.path.isdir(path) if attempt.get("native")
                                          else os.path.isfile(path)):
                counts["transcripts_present"] += 1
            else:
                counts["transcripts_missing"] += 1
            if attempt["root"] and os.path.isdir(attempt["root"]):
                counts["roots_present"] += 1
            else:
                counts["roots_missing"] += 1
    return counts


def _saved_indexes(directory, manifest_sha, series):
    """Join one private #217 series to its unchanged input manifest."""
    indexes = {}
    for path in Path(directory).glob("*/*/attempt.json"):
        row = json.loads(path.read_bytes())
        if row.get("manifest_sha256") != manifest_sha or row["series"] != series:
            raise ValueError(f"manifest or series mismatch: {path}")
        key = (row["task"], row["attempt"], Path(row["root"]).resolve())
        if key in indexes:
            raise ValueError(f"duplicate archived attempt: {path}")
        index = path.with_name("index.json")
        if row.get("index_sha256") is None:
            indexes[key] = None
        elif (not index.is_file()
              or hashlib.sha256(index.read_bytes()).hexdigest() != row["index_sha256"]):
            raise ValueError(f"index integrity mismatch: {index}")
        else:
            indexes[key] = str(path.parent)
    return indexes


def _manifest_corpus(args):
    """The attested corpus behind the absence block: `--manifest`, and `--root`/`--run` if named.

    One reader for the two modes that need it, so the diagnostic run and the published one count
    the same transcripts and roots: the publish mode's absence is a measurement of this manifest,
    never a sentence about it.
    """
    raw = Path(args.manifest).read_bytes()
    manifest = json.loads(raw)
    root = args.root or os.path.dirname(os.path.abspath(args.manifest))
    corpus = replay.manifest_corpus(manifest, root, args.run)
    saved = (_saved_indexes(args.artifacts, hashlib.sha256(raw).hexdigest(), corpus["key"])
             if getattr(args, "artifacts", None) else None)
    run = next(run for run in manifest["runs"] if run["id"] == corpus["run"])
    selected = [line for line in run["lines"]
                if line["source_path"].startswith(corpus["cell"] + "/")]
    for source, line in zip(selected, corpus["lines"], strict=True):
        records = [a for a in source["attempts"] if a.get("attested")]
        for record, attempt in zip(records, line["attempts"], strict=True):
            # Vibe reads the native journal. The converted task JSONL lacks tool effects.
            trace = record.get("native_trace")
            attempt["transcript"] = ""
            if trace:
                session = Path(root, trace["path"])
                if session.is_dir():
                    pins = native_trace_fingerprint(str(session))
                    if not pins["journal_files"] or any(trace.get(k) != v for k, v in pins.items()):
                        raise ValueError(f"native trace integrity mismatch: {session}")
                    attempt["transcript"] = str(session.resolve())
                    attempt["native"] = True
            if saved is not None:
                key = (line["task"], attempt["id"], Path(attempt["root"]).resolve())
                if key not in saved:
                    raise ValueError(f"missing archived attempt or root mismatch: {key}")
                attempt["captures"] = saved.pop(key)
                continue
            path = replay.verified_file_path(root, record.get("captures"))
            attempt["captures"] = (os.path.dirname(path) if path and os.path.isfile(path)
                                   and os.path.basename(path) == "index.json" else None)
    if saved:
        raise ValueError("unmatched archived attempts")
    return corpus, root


def load_corpus(args):
    """The fold's inputs, the provenance a report may state, and the host their transcripts use.

    Two sources, one shape: a declarative fixture document `materialise` writes into a work
    directory, or the attested manifest read through `replay_vibe_digest.manifest_corpus`, which
    verifies every hash it can and reports what it cannot find. Neither calls a model and neither
    writes under the corpus.
    """
    if args.fixtures:
        document = load_fixtures(args.fixtures)
        workdir = args.workdir or tempfile.mkdtemp(prefix="te-130-")
        source = {"kind": "fixtures", "path": os.path.abspath(args.fixtures),
                  "cases": document.get("cases") or [], "cycles": len(document["cycles"]),
                  "sessions": sum(len(cycle["sessions"]) for cycle in document["cycles"]),
                  "workdir": workdir, "synthetic": True,
                  "what": "declared edge cases, written from the document; not a run output"}
        return materialise(document, workdir), source, (document.get("host") or "claude")
    corpus, root = _manifest_corpus(args)
    source = {"kind": "manifest", "path": os.path.abspath(args.manifest), "root": root,
              "run": corpus["run"], "role": corpus["role"], "cell": corpus["cell"],
              "every": corpus["every"], "series": corpus["key"], "declared": corpus["declared"],
              "calls": corpus["calls"], "replies_present": corpus["replies_present"],
              "what": "the counters the document attests; the traces themselves are out of git"}
    return corpus["lines"], source, "vibe"


def absent_document(source, presence):
    """The report a missing corpus deserves: the counts, the remedy, and no variant figure.

    Every A-G key is empty rather than zero. A zero would read as "this variant avoided no work",
    which is a measurement; nothing here was measured, because the traces a fold needs are not in
    the tree.
    """
    return {"schema": SCHEMA, "source": source, "presence": presence,
            "window": SESSIONS, "budget": BUDGET,
            "absence": {
                "attested_attempts": presence["attempts"],
                "missing_transcripts": presence["transcripts_missing"],
                "missing_roots": presence["roots_missing"],
                "message": MISSING_MESSAGE, "remedy": MISSING_REMEDY},
            "variants": {name: NAMES[name] for name in VARIANTS}, "separate": list(SEPARATE),
            "cycles": [], "totals": {}, "cold_start": None, "later": None,
            "recurrence_marginal": None, "guard": {}, "examples": [],
            "slimming": None, "symbolic_split": None, "proximity": None}


def write_document(document, out):
    """Write the one JSON document the ticket asks for: counters and examples, no transcript text.
    To `--out/report.json` when a directory is named, to stdout when it is not."""
    text = json.dumps(document, indent=1)
    if not out:
        print(text)
        return None
    os.makedirs(out, exist_ok=True)
    path = os.path.join(out, "report.json")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
    return path


def _relative(path):
    """A path as the published document states it: relative to this repository when it is inside
    one, so the same command in another clone writes the same bytes, and absolute only for an input
    that really does live outside the tree."""
    full = os.path.abspath(path)
    return (os.path.relpath(full, REPO).replace(os.sep, "/") if full.startswith(REPO + os.sep)
            else full.replace(os.sep, "/"))


def _file_digest(path):
    """The digest `DIGEST_RULE` describes: `sha256` of the bytes git stores, never the checkout's.

    `core.autocrlf=true` makes a file's line endings a property of how it reached THIS disk, so
    hashing raw bytes would record the clone instead of the content. Folding CRLF to LF is
    `git cat-file blob HEAD:<path>` and needs no git to reproduce.
    """
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read().replace(b"\r\n", b"\n")).hexdigest()


def _counted(source, fields):
    """The named counters of a mapping, in the order the published tables read them: a projection,
    so a field the harness adds later cannot leak into a committed shape unnoticed."""
    return {field: source[field] for field in fields}


def _period(block, fields):
    """One group of cycles as the page reads it: how many, and each variant's kept material and
    rendered prompt. The harness's own block carries every section and every lost counter; the
    published one states what the split table prints, so the table and the file cannot disagree
    about what a period means."""
    return {"cycles": block["cycles"],
            "variants": {name: {"kept": _counted(block["variants"][name], fields),
                                "prompt_chars": block["variants"][name]["prompt_chars"]}
                         for name in VARIANTS}}


def published(measured, presence, fixture, manifest):
    """The published document: what `docs/benchmark/digest-variants-130/report.json` holds.

    `measured` is `report`'s diagnostic document over the declared fixture, and `presence` is
    `corpus_presence` over the attested manifest's lines -- both gathered by the caller in ONE
    invocation, because the published file carries both halves: the comparison, and the absence a
    reader must not mistake for a measurement.

    Nothing here is computed twice and nothing here is a copy of a run: every counter is a
    projection of the diagnostic document, every path is repository-relative, every digest is the
    one `DIGEST_RULE` defines, and no key is a timestamp. That is what lets the committed file stay
    byte-identical across checkouts and machines.

    The one block that is not a projection of the fold is `environment`: it is projected from what
    THIS process observed about the run it is in (`observed_environment`), so a host and a container
    publish different bytes there and every other byte is theirs to share. It carries no path of
    the machine and no timestamp -- a lane, an interpreter version, a route count and one sentence
    saying what it is a projection of -- which is why the file is still machine-free in everything a
    reader would call machine-specific. It is also what `digest-variants-report/2` adds: `/1` had no
    such top-level key.
    """
    fields = ("observations", "refs", "symbols", "extract_chars", "chars")
    material = {field: 0 for field in fields}
    for cycle in measured["cycles"]:
        for field in fields:
            material[field] += cycle["consolidated"][field]
    return {
        "schema": PUBLISHED,
        "page": PAGE,
        "harness_schema": measured["schema"],
        "paths": {"script": PUBLISHED_SCRIPT, "fixture": _relative(fixture),
                  "fixture_readme": PUBLISHED_SIBLINGS["fixture_readme"],
                  "harness_tests": PUBLISHED_SIBLINGS["harness_tests"],
                  "pin_tests": PUBLISHED_SIBLINGS["pin_tests"],
                  "manifest": _relative(manifest)},
        "digests": {"rule": DIGEST_RULE, "fixture": _file_digest(fixture),
                    "manifest": _file_digest(manifest)},
        # The run's own attestation, from this process's observations: the last criterion of #130.
        "environment": observed_environment(),
        "protocol": measured["protocol"],
        "window": measured["window"],
        "budget": measured["budget"],
        "separate": measured["separate"],
        # The provenance a reader needs and no path of this machine: what was read, not where.
        "source": _counted(measured["source"], ("kind", "synthetic", "cycles", "sessions")),
        "inputs": measured["inputs"],
        "control_differs_from_the_product": measured["control_differs_from_the_product"],
        "material": material,
        "totals": {name: {"kept": _counted(measured["totals"][name], fields),
                          "lost": _counted(measured["totals"][name]["lost"], RECOVERED),
                          "recovered": _counted(measured["totals"][name]["recovered"], RECOVERED),
                          "prompt_chars": measured["totals"][name]["prompt_chars"],
                          "digest_chars": measured["totals"][name]["digest_chars"],
                          "sections": measured["totals"][name]["sections"]}
                   for name in VARIANTS},
        "cycles": [{"cycle": cycle["cycle"], "name": cycle["name"],
                    "cold_start": cycle["cold_start"], "window": cycle["window"],
                    "sessions": cycle["sessions"], "material": cycle["consolidated"],
                    # The window, published beside the retention: what it dropped and what
                    # it holds are two counters no variant may influence.
                    "window_dropped": cycle["window_dropped"],
                    "in_window": cycle["in_window"],
                    "variants": {name: {"kept": cycle["variants"][name]["kept"],
                                        "lost": _counted(cycle["variants"][name]["lost"],
                                                         RECOVERED),
                                        "recovered": cycle["variants"][name]["recovered"],
                                        "prompt_chars": cycle["variants"][name]["prompt_chars"]}
                                 for name in VARIANTS}}
                   for cycle in measured["cycles"]],
        "cold_start": _period(measured["cold_start"], fields),
        "later": _period(measured["later"], fields),
        "recurrence_marginal": _counted(measured["recurrence_marginal"],
                                        ("delta", "per_cycle", "total", "cycles_differing")),
        "guard": measured["guard"],
        "saturation": measured["saturation"],
        "slimming": _counted(measured["slimming"], ("cycles", "total")),
        "symbolic_split": measured["symbolic_split"],
        "prompt_volume": measured["prompt_volume"],
        "examples": measured["examples"],
        # The two counters this replay could not measure, each null with the reason beside it: a
        # zero would read as "measured, and nothing", which neither is.
        "tokens": None, "tokens_reason": NO_TOKENS,
        "cost_usd_per_variant": None, "cost_usd_per_variant_reason": NO_DOLLARS,
        # The attested corpus, counted by the same invocation that folded the fixture.
        "absence": {"manifest": _relative(manifest),
                    "command": f"python {PUBLISHED_SCRIPT} --manifest {_relative(manifest)} "
                               f"--out {ABSENCE_OUT}",
                    "exit_code": 1, "presence": presence,
                    # Empty, never zero: nothing was folded here, so no variant kept anything.
                    "cycles": [], "totals": {},
                    "message": MISSING_MESSAGE, "remedy": MISSING_REMEDY,
                    "a_g_figures": None,
                    "a_g_figures_reason": f"{presence['transcripts_missing']} of "
                                          f"{presence['attempts']} attested transcripts and "
                                          f"{presence['roots_missing']} of {presence['attempts']} "
                                          f"attempt roots are missing: nothing was folded, so no "
                                          f"A-G counter exists to publish"},
        "collection": COLLECTION,
    }
    return document


def write_published(document, out):
    """Write the published document to `out/report.json`, with the newline a text file in a
    repository ends with, and nothing else: no timestamp, no path of this machine, no ordering that
    depends on a dict built in another order."""
    os.makedirs(out, exist_ok=True)
    path = os.path.join(out, "report.json")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(json.dumps(document, indent=1) + "\n")
    return path


def _figure(value):
    """A measured figure, or `N/A` where the corpus cannot establish one -- never a 0 that would
    read as a measurement."""
    return "N/A" if value is None else value


def _print(document, stream=None):
    """The comparison, printed: what each variant kept and cost, per cycle and in total.

    To `stream` -- `sys.stdout` when the document went to a file, `sys.stderr` when the document IS
    stdout, so a caller that pipes the JSON still gets one JSON document and nothing else.
    """
    stream = stream or sys.stdout
    source = document["source"]
    print(f"source: {source['kind']} {source['path']}", file=stream)
    if source["kind"] == "fixtures":
        print(f"  {source['cycles']} cycles, {source['sessions']} sessions, cases: "
              + "; ".join(source["cases"]), file=stream)
    else:
        print(f"  run {source['run']} ({source['role']}), cell {source['cell']}, "
              f"declared {source['declared']}", file=stream)
    print(f"window {document['window']} sessions, budget {document['budget']} chars per session",
          file=stream)
    print(f"inputs: {document['inputs']['checked']} sessions checked, "
          f"{document['inputs']['differing']} differing; "
          f"control differs from the product in {document['control_differs_from_the_product']} "
          f"cycles", file=stream)
    for cycle in document["cycles"]:
        control = cycle["variants"]["A"]
        print(f"cycle {cycle['cycle']} {cycle['name']}"
              f"{' (cold start)' if cycle['cold_start'] else ''}: "
              f"{len(cycle['sessions'])} session(s), window {cycle['window']}, "
              f"{cycle['consolidated']['observations']} consolidated obs / "
              f"{cycle['consolidated']['chars']} chars -> kept "
              f"{control['kept']['observations']} / {control['kept']['chars']}, prompt "
              f"{control['prompt_chars']} chars", file=stream)
        if cycle["window_dropped"]["sessions"]:
            gone = cycle["window_dropped"]["material"]
            print(f"  the window dropped {len(cycle['window_dropped']['sessions'])} session(s) "
                  f"({", ".join(cycle['window_dropped']['sessions'])}) carrying "
                  f"{gone['observations']} obs / {gone['chars']} chars; it holds "
                  f"{cycle['in_window']['observations']} obs / {cycle['in_window']['chars']} chars",
                  file=stream)
    print(f"{'variant':<46}{'kept':>6}{'refs':>6}{'sym':>5}{'chars':>8}{'lost':>6}"
          f"{'recov':>7}{'prompt':>8}", file=stream)
    for name in VARIANTS:
        totals = document["totals"][name]
        print(f"{name + ' ' + NAMES[name]:<46}{totals['observations']:>6}{totals['refs']:>6}"
              f"{totals['symbols']:>5}{totals['extract_chars']:>8}"
              f"{totals['lost']['observations']:>6}{totals['recovered']['observations']:>7}"
              f"{totals['prompt_chars']:>8}", file=stream)
    marginal = document["recurrence_marginal"]
    print(f"F - G (recurrence's marginal contribution): "
          f"{marginal['total']['observations']} observations, {marginal['total']['refs']} refs, "
          f"{marginal['total']['symbols']} symbols, "
          f"{marginal['total']['prompt_chars']} prompt chars, over "
          f"{marginal['cycles_differing']}/{len(marginal['per_cycle'])} cycles", file=stream)
    cold, later = document["cold_start"], document["later"]
    print(f"cold start: {cold['cycles']} cycle(s), control prompt {cold['prompt_chars']} chars; "
          f"later: {later['cycles']} cycle(s), control prompt {later['prompt_chars']} chars",
          file=stream)
    dropped = sum(document["guard"][name]["dropped_refs"] for name in VARIANTS)
    resolving = sum(document["guard"][name]["dropped_refs_resolving"] for name in VARIANTS)
    print(f"guard: {dropped} dropped refs ({resolving} still resolving), "
          f"{sum(document['guard'][n]['symbols_checked'] for n in VARIANTS)} symbols asked, "
          f"stale kept {_figure(document['guard']['A']['stale_kept'])} (A) / "
          f"{_figure(document['guard']['F']['stale_kept'])} (F)", file=stream)
    slimming = document["slimming"]
    print(f"H, apart from the table: prompt {slimming['total']['prompt_chars']} chars, "
          f"comments section {slimming['total']['sections']['comments']}, "
          f"indentation {slimming['total']['indent_chars']}, without comments "
          f"{slimming['total']['comments_not_rendered']} "
          f"({slimming['total']['saved_by_dropping_comments']} saved)", file=stream)
    split = document["symbolic_split"]
    print(f"I, apart from the table: {split['status']} -- "
          f"{split['total']['dropped_complete_units']} complete reads dropped, "
          f"{split['total']['dropped_declarations']} declarations, "
          f"{split['total']['dropped_extract_chars']} chars; recoverable "
          f"{_figure(split['total']['recoverable_extract_chars'])}", file=stream)
    near = document["proximity"]
    print(f"J, apart from the table (#192): {near['totals']['pairs']} local pairs over "
          f"{near['totals']['reads_in_a_pair']} reads; against the control J gains "
          f"{near['totals']['gained']['observations']} obs / "
          f"{near['totals']['gained']['symbols']} symbols and loses "
          f"{near['totals']['lost']['observations']} obs / "
          f"{near['totals']['lost']['symbols']} symbols, prompt "
          f"{near['totals']['control']['prompt_chars']} -> "
          f"{near['totals']['proximity']['prompt_chars']} chars", file=stream)
    print(f"examples: {len(document['examples'])} before/after pairs (paths, refs, characters)",
          file=stream)
    print(f"prompt volume: {document['prompt_volume']['states']}; "
          f"{document['prompt_volume']['excludes']}", file=stream)


def _print_absence(source, presence, stream=None):
    stream = stream or sys.stdout
    print(f"source: {source['kind']} {source['path']}", file=stream)
    if source["kind"] == "manifest":
        print(f"  run {source['run']} ({source['role']}), cell {source['cell']}, "
              f"declared {source['declared']}", file=stream)
        print(f"  corpus root {source['root']}", file=stream)
    print(f"absent: {presence['transcripts_missing']} of {presence['attempts']} attested "
          f"transcripts, {presence['roots_missing']} of {presence['attempts']} attempt roots",
          file=stream)
    print("no A-G figure is published: a corpus that is not there is not a corpus that avoided "
          "work", file=stream)


def _refuse_a_void_comparison(document):
    """The two guards that make ANY reading of the comparison possible, whichever mode wrote it:
    every variant saw identical inputs, and the control is the product's own retention. A published
    document is no exception -- it is the one a reader is most likely to trust."""
    if document["inputs"]["differing"] or document["control_differs_from_the_product"]:
        raise RuntimeError("the variants did not see identical inputs, or A is not the product's "
                           "retention: the comparison is void")
    violations = {name: document["guard"][name]["violations"] for name in VARIANTS
                  if document["guard"][name]["violations"]}
    if violations:
        raise RuntimeError(f"a variant made a refused proof citable: {violations}")


def publish(args):
    """The published document, gathered by ONE invocation and written where `--publish` names.

    Two corpora, one run: `--fixtures` is folded for the comparison and `--manifest` is counted for
    the absence. That is the whole point of the mode -- a published file assembled from two runs is
    a file no command reproduces -- and it is why `--publish` without `--manifest` exits instead of
    publishing an absence nobody looked at.
    """
    lines, source, host = load_corpus(args)
    measured = report(lines, host=host, key=(source.get("series") or "replay"), source=source,
                      archive=args.archive)
    _refuse_a_void_comparison(measured)
    absence, _root = _manifest_corpus(args)
    presence = corpus_presence(absence["lines"])
    if presence["transcripts_present"] or presence["roots_present"]:
        raise SystemExit("use diagnostic mode for restored or partial corpora")
    document = published(measured, presence, args.fixtures, args.manifest)
    document["absence"]["declared_cadence"] = absence["every"]
    document["absence"]["declared"] = absence["declared"]
    path = write_published(document, args.publish)
    # Printed as well as published, because the operator who runs it should see the lane it
    # attested without opening the JSON: the block is a measurement, and a surprise is worth seeing.
    attesting = document["environment"]
    print(f"published {path}: {document['source']['cycles']} cycles folded, "
          f"{presence['transcripts_missing']} of {presence['attempts']} attested transcripts "
          f"absent (the absence block is measured, not assumed); attested lane "
          f"{attesting['lane']} (marker {attesting['container']['marker']}, "
          f"{_figure(attesting['network']['rows'])} route rows, "
          f"python {attesting['interpreter']['version']})")
    return path


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--fixtures", help="a declarative fixture document to materialise and fold")
    ap.add_argument("--artifacts", help="private #217 series directory for this manifest")
    ap.add_argument("--manifest", help="the attested corpus manifest to fold (needs its traces)")
    ap.add_argument("--root", help="where the manifest's corpus lives on this machine")
    ap.add_argument("--run", help="which run of the manifest to fold, when it names several")
    ap.add_argument("--workdir", help="where a fixture corpus is written (default: a temp dir)")
    ap.add_argument("--archive", help="new private directory outside the checkout for prompts, states and local costs")
    ap.add_argument("--out", help="directory for report.json (default: stdout)")
    ap.add_argument("--publish", metavar="DIR",
                    help="write the PUBLISHED document to DIR/report.json; needs --fixtures and "
                         "--manifest, which it gathers in one invocation")
    args = ap.parse_args(argv)
    if args.publish:
        if not (args.fixtures and args.manifest):
            raise SystemExit(
                "--publish writes the committed document, so it needs both corpora: --fixtures for "
                "the comparison and --manifest for the absence block it publishes")
        publish(args)
        return 0
    if bool(args.fixtures) == bool(args.manifest):
        raise SystemExit("name exactly one corpus: --fixtures for the declared edge cases, "
                         "--manifest for the attested one")

    lines, source, host = load_corpus(args)
    presence = corpus_presence(lines)
    if not lines or presence["transcripts_missing"] or presence["roots_missing"]:
        document = absent_document(source, presence)
        write_document(document, args.out)
        _print_absence(source, presence, stream=sys.stdout if args.out else sys.stderr)
        raise SystemExit(
            f"{presence['transcripts_missing']} of {presence['attempts']} attested transcripts "
            f"and {presence['roots_missing']} of {presence['attempts']} attempt roots are missing: "
            f"no variant saw an input, so no A-G figure is published (remedy: "
            f"TE_KEEP_WORKSPACES=1, #129 AC4)")

    if host == "vibe" and any(not a.get("captures") or not capture.load(a["captures"])
                              for line in lines for a in line["attempts"]):
        missing = absent_document(source, presence)
        missing["absence"] = "N/A: missing attested read-time capture index"
        write_document(missing, args.out)
        raise SystemExit(missing["absence"])
    document = report(lines, host=host, key=(source.get("series") or "replay"), source=source,
                      archive=args.archive)
    path = write_document(document, args.out)
    _print(document, stream=sys.stdout if args.out else sys.stderr)
    if path:
        print(f"-> {path}")
    _refuse_a_void_comparison(document)
    return 0


if __name__ == "__main__":
    main()
