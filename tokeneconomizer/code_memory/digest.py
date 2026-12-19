"""The proposer's digest of recent work: the newest finished sessions, and what each one read.

A session is one finished conversation, whatever requests and subjects it held (GLOSSARY). The
digest keeps the `SESSIONS` newest sessions by the emission time of their newest real user
message: a session folded late with older messages lands where its times put it, a session with
several requests is one unit, and a session that read nothing still takes its slot.

Inside a session, every real user message opens a work sequence (GLOSSARY) that keeps its own
bounded message and the reads that followed it, up to the next message. A sequence is a
subdivision, never a unit: it shares its session's slot and budget, and it
stays visible to the proposer with its message and its refs, empty when it retained nothing.

Each session retains the observations its reads produced, in read order across all its sequences,
while they fit its own `BUDGET` characters: the first unit that would not fit ends retention for
the rest of the session, so neither it nor anything after it can be cited, in whatever sequence
it stands, and a session keeps nothing when its first unit is already too large. Only the
observations are charged: the bounded user messages stay in the session, and in the prompt, as
context, outside the cap.

Two reads are the same code when the whole-file version they observed is the same, so they share
one catalogue unit: an identical repeat only adds its ref, an overlapping partial read widens the
unit's range, and a complete read subsumes the partial reads of that version. The unit is what the
budget charges and what a proposal cites, so repeated code is neither shown nor charged twice. A
read of another version is another unit, even when a symbol's tokens survived a line shift: an
identical symbol fingerprint is not proof of the same snapshot.

Every read has a stable `ref` naming the work sequence it belongs to and its rank there
(`s<iid>/<sequence>.<rank>`); a Code Memory proposal cites refs, never paths, so `evidence`
resolves a ref against the retained digest alone and a fragment the budget dropped (`out-of-digest`)
proves nothing. The counts of reads and sessions
are signals for the proposer: nothing in this module lets them admit anything.

A session also keeps what the agent itself wrote (GLOSSARY: Code Memory Comment), attached to the
reads of the call series it followed: a reply's text joins that series before the reply's own
calls close it, so the text Pi writes beside the next call still belongs to the results before
it, and the user message that opens the next sequence ends the window. Its characters count in
the same budget, identical comments deduplicate with their occurrences and their provenance, and
none of them is ever a proof.

Everything here is deterministic: no filesystem order, no set iteration, no wall clock.

Test code is never an observation (spec #220): a read of a test file is dropped in `session_unit`
before the candidates are built, so it is never retained, never charged to a session's budget and
never shown to the proposer. `testcode.is_test_path` is the rule, it has no option, and it applies
to the file -- a symbol never leaves its file anywhere in this pipeline, so a declaration inside a
test file goes with it.
"""
from ..trace.claude import claude_prompts, claude_replies
from ..trace.copilot import copilot_prompts, copilot_replies
from ..trace.pi import pi_prompts, pi_replies
from ..trace.vibe import vibe_prompts, vibe_replies
from .observation import reads, records
from .proof import declarations_of, outermost, resolve_symbol
from .provenance import Scope
from .testcode import is_test_path

SESSIONS = 8         # sessions in the digest, newest by their newest message emission time
BUDGET = 16_000      # characters of observations one session retains; its messages are not charged
MESSAGE_CAP = 2_000  # characters of a user message kept as its work sequence's context
VERSION_CHARS = 12   # how much of a version the proposer is shown

def session_unit(transcript, root, iid, host="claude", captures=None, scope=None,
                 recovery=None, measures=None):
    """One finished session as one digest unit, or None when it logged no real user message.

    `transcript` is what the agent logged and `root` the checkout the session runs in;
    `captures` is that session's Pi capture directory, if any; `scope` names the other roots
    the caller attests the session's reads may come from -- another checkout of the same
    logical repository, or the workspace a harness attests for one benchmark attempt -- and
    defaults to `root` alone (see `provenance.Scope`). An observation read in another attested
    root keeps that root, so its proof answers for the code of the checkout it was read in and
    admission can tell which root a citation's evidence belongs to. Every real user message
    opens a work sequence, which keeps its own bounded message and the reads that followed it,
    while all of them share one budget in read order -- two requests are never two units. A read
    before the first real message belongs to no sequence and is dropped. A comment belongs to
    the reads of the last call series that returned reads: its text is attached before that
    reply's own calls close the series, so the text a host writes beside the next call still
    belongs to the results before it (see `_attach`). A declaration the recovery lane assembled
    from several results is one read that answers at every piece's place, so a comment written
    beside a later piece is about it too, and the first piece's place is where it stands in the
    session's read order. The unit is ordered by the emission time of the session's newest
    datable message. Its refs keep the `session/sequence.rank` form
    (`s<iid>/<sequence>.<rank>`), with the rank counted inside the work sequence the read
    belongs to.

    `recovery` is handed to `reads`, which is where the additive lane reports what it recovered
    and refused; the caller that surfaces diagnostics passes a dict, every other caller passes
    nothing and the lane records nothing.

    `measures` is an optional dict a caller that measures a fold reports into (the #188
    experiment, `experiments/code_memory_variants.py`): how many reads the session made, how many
    units they became,
    how many of those the budget retained, the refs it evicted and the characters it charged.
    Retention is unchanged by it -- `_retain` keeps a prefix, and what it dropped is what follows
    the last unit it kept. It also reports the test code the exclusion of #220 took before any of
    that (`excluded_test_reads`, `excluded_test_chars`): those reads are no observation of this
    digest, so how much of a corpus they were cannot be derived from the units and has to be said
    here, where the fold still knows.
    """
    events = records(transcript, host)
    prompts = sorted(_prompts(events, host), key=lambda prompt: prompt[0])
    if not prompts:
        return None
    found = reads(events, root, host=host, captures=captures,
                  scope=scope if scope is not None else Scope(root), recovery=recovery)
    # Test code is not a subject of Code Memory (spec #220): the read is dropped HERE, where every
    # host lane and the recovery lane have converged into one ordered list, so nothing downstream
    # can see it -- `_candidates` opens no unit for it, `_retain` charges none of its characters,
    # and `_catalogue` never renders it for the proposer. The filter is a precondition of the
    # digest's own machinery and has no option, so a session that read no test code keeps exactly
    # the units, refs and charge it always did.
    observed, excluded, excluded_chars = [], 0, 0
    for read in found:
        if is_test_path(read[1]["path"]):
            excluded += 1
            excluded_chars += len((read[1]["record"] or {}).get("content") or "")
        else:
            observed.append(read)
    found = observed
    replies = sorted(_replies(events, host), key=lambda reply: reply[0])
    dated = [emitted for _position, emitted, _text in prompts if emitted is not None]
    session = {"id": f"{iid}/0", "session": iid, "emitted": max(dated, default=None),
               "sequences": [{"index": index, "message": _context(text)}
                             for index, (_position, _emitted, text) in enumerate(prompts)],
               "units": []}
    stream = ([(position, "prompt", None) for position, _emitted, _text in prompts]
              + [(position, "reply", (calls, text)) for position, calls, text in replies]
              + [(position, "read", read) for position, read in found]
              + [(span, "span", position) for position, read in found
                 for span in (read.get("positions") or ())[1:]])
    opened, upcoming, series = -1, 0, []
    observed = [[] for _sequence in session["sequences"]]
    placed = {}
    for position, kind, payload in sorted(stream, key=lambda item: item[0]):
        while upcoming < len(prompts) and prompts[upcoming][0] < position:
            opened, upcoming = upcoming, upcoming + 1
        if kind == "prompt":
            series = []
        elif opened >= 0 and kind == "reply":
            calls, text = payload
            if text.strip() and series:
                _attach(iid, session["sequences"], observed, position, text, series)
            if calls:
                series = []
        elif opened >= 0 and kind == "read":
            observed[opened].append(payload)
            placed[position] = (opened, len(observed[opened]) - 1)
            series.append(placed[position])
        elif opened >= 0 and kind == "span" and payload in placed:
            # A piece of a declaration several results assembled: the one read they became
            # already stands where its first piece was returned, and it answers here too, so
            # what the agent wrote beside this result is about that read (`_assembled` in
            # `observation`). A span whose read is not placed -- a folded one the walk dropped
            # -- is no read of this session and owns nothing.
            series.append(placed[payload])
    candidates = [unit for sequence, mine in zip(session["sequences"], observed)
                  for unit in _candidates(iid, sequence, mine)]
    units = _consolidate(candidates)
    session["units"] = _retain(units)
    if measures is not None:
        measures.update({"reads": len(candidates), "units": len(units),
                         "retained": len(session["units"]),
                         "evicted": [ref for unit in units[len(session["units"]):]
                                     for ref in unit["refs"]],
                         "charged": sum(unit_chars(unit) for unit in session["units"]),
                         "excluded_test_reads": excluded,
                         "excluded_test_chars": excluded_chars})
    return session


def unit_chars(unit):
    """What one retained unit costs its session's budget: the code it kept, the path and the refs
    it names, and the comments the reads it absorbed were followed by."""
    return (len(unit["path"]) + sum(len(ref) for ref in unit["refs"])
            + len(unit.get("content") or "")
            + sum(len(comment["text"]) for comment in unit.get("comments") or ()))


def citable(unit):
    """Whether a proposal may cite this unit. A partial read that crossed no declaration (an
    unparsed file, no supported extension, no declaration in the lines) could only be refused,
    so the unit stays retained -- a refusal can then say exactly what is missing -- while the
    proposer is neither shown it nor allowed to cite it."""
    return not unit.get("partial") or bool(unit.get("symbols"))


def observed_lines(unit):
    """Which lines of the file a partial observation actually returned."""
    spans = ", ".join(f"{read['offset']}-{read['offset'] + read['lines'] - 1}"
                      for read in unit["observed"]["reads"])
    return f"{spans} of {unit['observed']['total_lines']}"


def _prompts(events, host):
    if host == "pi":
        return pi_prompts(events)
    if host == "copilot":
        return copilot_prompts(events)
    if host == "vibe":
        return vibe_prompts(events)
    return claude_prompts(events) if host == "claude" else []


def _replies(events, host):
    """The messages the agent itself wrote, in log order, as `(position, calls, text)`, read from
    the host's own trace: Claude Code's and Pi's `text` blocks, Copilot's `assistant.message`."""
    if host == "pi":
        return pi_replies(events)
    if host == "copilot":
        return copilot_replies(events)
    if host == "vibe":
        return vibe_replies(events)
    return claude_replies(events) if host == "claude" else []


def _context(text):
    """A user message as the digest keeps it: whitespace collapsed and bounded."""
    text = " ".join((text or "").split())
    return text if len(text) <= MESSAGE_CAP else text[:MESSAGE_CAP - 1] + "\u2026"


def _version(unit):
    """The whole-file version a unit observed: what a complete read proved, or the version a Pi
    partial read was captured on. Two units hold the same code only when these are equal."""
    return unit.get("version") if unit.get("partial") else (unit.get("proof") or {}).get("sha256")


def _span(unit):
    """The lines of the file a partial unit kept, as `(first, end)`: one read returns one
    contiguous range, and a merged unit the range that covers the reads it merged."""
    read = unit["observed"]["reads"][0]
    return read["offset"], read["offset"] + read["lines"]


def _lines(unit):
    """A partial unit's retained text by the line number it holds in the file."""
    first, _end = _span(unit)
    return dict(enumerate(unit["content"].split("\n"), first))


def _merge(existing, unit):
    """The unit two reads of one path share, or None when they observed different code.

    A complete read answers for the whole file, so it subsumes every partial read of that
    version. Two partial reads share a unit only when their ranges overlap, and then the unit
    keeps the lines either of them returned -- the same bytes, since the version is the same.
    Another version never merges, however little changed: a symbol whose tokens survived a line
    shift has the same fingerprint and is still another snapshot. A merge keeps what the agent
    said about either read: the comments travel with the unit, in read order.
    """
    if existing["path"] != unit["path"] or _version(unit) is None \
            or _version(existing) != _version(unit) \
            or existing.get("origin") != unit.get("origin"):
        return None
    refs = existing["refs"] + unit["refs"]
    if not existing.get("partial") or not unit.get("partial"):
        whole = existing if not existing.get("partial") else unit
        return dict(whole, refs=refs, **_said(existing, unit))
    first, end = _span(existing)
    start, last = _span(unit)
    if start >= end or first >= last:
        return None
    if len(existing["observed"]["reads"]) > 1 or len(unit["observed"]["reads"]) > 1:
        # A unit several fragments assembled keeps disjoint ranges, so the lines it holds are not
        # one contiguous window: it merges only with a unit carrying the same text, which is the
        # same code and adds only its ref and what was said about it. Interleaving two different
        # rangings would misreport the lines this unit keeps, and the disk fills no gap.
        if existing.get("content") != unit.get("content"):
            return None
        return dict(existing, refs=refs, **_said(existing, unit))
    kept = _lines(existing)
    for number, text in _lines(unit).items():
        kept.setdefault(number, text)
    start, end = min(first, start), max(end, last)
    merged = {"path": existing["path"], "refs": refs, "partial": True,
              "version": existing["version"],
              "content": "\n".join(kept[number] for number in range(start, end)),
              "symbols": dict(existing.get("symbols") or {}, **unit.get("symbols") or {}),
              "observed": {"reads": [{"offset": start, "lines": end - start}],
                           "total_lines": unit["observed"]["total_lines"]},
              **_said(existing, unit)}
    if existing.get("origin"):
        merged["origin"] = existing["origin"]
    return merged


def _said(first, second):
    """The comments of two reads that became one unit, in read order: merging code never drops
    what the agent said about either of the reads it absorbed."""
    comments = list(first.get("comments") or []) + list(second.get("comments") or [])
    return {"comments": comments} if comments else {}


def _consolidate(candidates):
    """The units a list of reads becomes: each takes the first existing unit it merges with
    (`_merge`), and opens its own when it merges with none."""
    merged = []
    for unit in candidates:
        for index, existing in enumerate(merged):
            combined = _merge(existing, unit)
            if combined is not None:
                merged[index] = combined
                break
        else:
            merged.append(unit)
    return merged


def _ref(session_id, sequence, rank):
    """The ref of one read: its session, the work sequence it stands in, and its rank there."""
    return f"{session_id}/{sequence['index']}.{rank}"


def _candidates(session_id, sequence, found):
    """One work sequence's reads as the candidate units of its session, in read order.

    Each read takes the ref of its own rank in the sequence -- a unit the budget drops leaves a
    gap, never a silent replacement -- and reads of one path on one version share a unit, so a
    repeated read costs its characters once and keeps its own ref and provenance. The root a
    read was proved against travels with it, and only reads of that same root share a unit: the
    same relative path in two checkouts is two files. The comments a read was followed by travel
    with it, so a unit that absorbed it keeps them (`_merge`).
    """
    candidates = []
    for rank, read in enumerate(found):
        unit = {key: value for key, value in read["record"].items() if key != "excerpt"}
        unit["path"] = read["path"]
        if read.get("origin"):
            unit["origin"] = read["origin"]
        unit["refs"] = [_ref(session_id, sequence, rank)]
        if read.get("comments"):
            unit["comments"] = list(read["comments"])
        candidates.append(unit)
    return candidates


def _attach(session_id, sequences, observed, position, text, series):
    """Attach one visible comment to the reads its call series returned.

    `series` are those reads as `(work sequence, rank there)` pairs, in the order the series met
    them, and each becomes a ref the comment is about. A pair may name an earlier or a later work
    sequence than the reply itself: a read several results assembled is one read that stands
    where its first piece was returned and answers at every piece, so the text the agent wrote
    beside a later piece is about it (`observation._assembled`). The last read of the series owns
    the record, so the budget counts the text once and `_merge` keeps it with the unit that read
    became: a comment rides on a read, not on a unit, so consolidation cannot lose it.
    """
    refs = []
    for sequence, rank in series:
        ref = _ref(session_id, sequences[sequence], rank)
        if ref not in refs:
            refs.append(ref)
    sequence, rank = series[-1]
    observed[sequence][rank].setdefault("comments", []).append(
        {"text": text, "refs": refs, "position": position})


def _retain(units):
    """The units a session keeps: the first ones in read order while they fit its budget.

    The first unit that would push the session past `BUDGET` ends retention, so it is dropped
    and so is every later one, however small. A first unit already too large therefore leaves the
    session with no retained observation, and no session borrows from another's budget. The user
    messages are context, not observations: they stay in the session and are not charged here.
    """
    kept, used = [], 0
    for unit in units:
        size = unit_chars(unit)
        if used + size > BUDGET:
            break
        used += size
        kept.append(unit)
    return kept


def _order(session):
    """Oldest first by the session's newest message time; a session whose host recorded no time
    keeps the order it was absorbed in, so the order stays deterministic AND chronological.
    The arrival number breaks ties, and a name never stands in for a clock."""
    seq = session.get("seq") if isinstance(session.get("seq"), int) else 0
    if session.get("emitted") is None:
        return (1, 0.0, seq, session["session"])
    return (0, session["emitted"], seq, session["session"])


def _fragment(fragment):
    """One contiguous region of a catalogue entry, with the lines it holds and the refs of the
    reads that returned them."""
    return {"refs": fragment["refs"], "observed_lines": observed_lines(fragment),
            "symbols": sorted(fragment.get("symbols") or {}), "text": fragment["content"]}


def _fragments(members):
    """The disjoint regions of one entry: the partial reads of one version whose ranges touch
    share a fragment, and a fragment that does not touch another stays its own."""
    return [_fragment(fragment)
            for fragment in _consolidate(dict(unit) for _session, unit in members)]


def _read_rank(ref):
    """Where a ref sits in its session's read order: the work sequence it names, then the rank of
    the read inside that sequence. The trailing rank alone is not an order -- it would put
    `s0/1.0` before `s0/0.1`."""
    sequence, rank = ref.rsplit("/", 1)[-1].split(".", 1)
    return int(sequence), int(rank)


def _refs(members):
    """Every ref an entry keeps, in read order: session by session in the digest's own order,
    and inside a session the order the reads were made."""
    by_session = {}
    for session, unit in members:
        by_session.setdefault(session["id"], []).extend(unit["refs"])
    return [ref for refs in by_session.values() for ref in sorted(refs, key=_read_rank)]


def _declared(path, content):
    """What a catalogue entry shows of a complete read: the declarations it holds, under the
    qualified names they are cited by, and the source of the outermost ones -- never the file.

    A file whose declarations cannot be read shows no code at all and keeps its ref, so citing it
    is refused by name (`symbol-unresolvable` for the symbol it names, `symbol-needed` for none):
    rendering the file's text instead would invite a citation no proof ever backs.
    """
    declarations, _reason = declarations_of(path, content.encode("utf-8"))
    return {"symbols": [declaration["symbol"] for declaration in declarations],
            "text": "\n\n".join(entry["content"] for entry in outermost(declarations))}


def _entry(members):
    """One catalogue entry: the code of one path on one compatible version, however many reads
    and sessions observed it, with the refs of every one of them.

    A complete read is shown as the declarations it holds (`_declared`), never as the file it
    observed: a symbol is the unit of evidence, so the entry presents what a citation can prove
    and never which unit was retained or what its ref is.
    """
    path, version = members[0][1]["path"], _version(members[0][1])
    refs = _refs(members)
    counts = {"reads": len(refs),
              "sessions": len(dict.fromkeys(s["session"] for s, _unit in members))}
    whole = next((unit for _session, unit in members if not unit.get("partial")), None)
    if whole is not None:
        entry = {"path": path, "version": version[:VERSION_CHARS], "refs": refs,
                 "counts": counts}
        return dict(entry, **_declared(path, whole.get("content") or ""))
    fragments = _fragments(members)
    entry = {"path": path, "version": version[:VERSION_CHARS], "refs": refs, "counts": counts}
    if len(fragments) == 1:
        entry.update(fragments[0])
    else:
        entry["fragments"] = fragments
    return entry


def _catalogue(shown):
    """The retained observations as the catalogue the proposer reads: one entry per path and
    compatible version, in first-appearance order, session then read.

    The same code appears once and keeps every ref, in read order, so a proposal still names the
    read and the session it means and each ref resolves to the observation it was taken from. The
    entry is the only place what is shown is chosen: never which unit is kept.
    """
    groups = {}
    for session, unit in shown:
        groups.setdefault((unit["path"], _version(unit)), []).append((session, unit))
    return [_entry(members) for members in groups.values()]


def _unit_symbol_names(unit):
    """The qualified names one citable unit declares: parsed from a complete read's observed
    content, or the captured symbols of a partial read. This is the list a per-symbol `keep`
    filter is consulted on -- the same names `_declared` renders for a complete read and
    `_fragment` lists for a partial one."""
    if unit.get("partial"):
        return sorted((unit.get("symbols") or {}).keys())
    content = unit.get("content")
    if not isinstance(content, str):
        return []
    declarations, _reason = declarations_of(unit["path"], content.encode("utf-8"))
    return [declaration["symbol"] for declaration in declarations]


def _holds(outer, inner):
    """Whether one declaration span strictly contains another (the same containment `outermost`
    uses): a class holds its methods, never the reverse, and two spans of one range hold each
    other neither way."""
    outer_end = outer["offset"] + outer["lines"]
    inner_end = inner["offset"] + inner["lines"]
    return (outer["offset"] <= inner["offset"] and inner_end <= outer_end
            and (outer["offset"], outer["lines"]) != (inner["offset"], inner["lines"]))


def _project_text(content, declarations, kept):
    """The observed text of a complete read with the suppressed declarations projected out.

    `declarations` is every declaration the observed content holds (as `declarations_of`
    returns them) and `kept` the subset a per-symbol filter retained. A suppressed declaration's
    lines are removed, except the lines a kept declaration inside it still occupies -- so a
    masked method is not reintroduced through the class that contains it, and a kept class keeps
    its own lines when a method is masked. The kept roots render as `outermost` renders them,
    joined the same way. Nothing is re-read from disk: the projection is over the observed bytes
    alone.
    """
    kept_names = {declaration["symbol"] for declaration in kept}
    suppressed = [d for d in declarations if d["symbol"] not in kept_names]
    if not suppressed:
        return "\n\n".join(entry["content"] for entry in outermost(kept))
    lines = content.split("\n")
    removed = set()
    for declaration in suppressed:
        span = set(range(declaration["offset"], declaration["offset"] + declaration["lines"]))
        protected = set()
        for other in kept:
            if _holds(declaration, other):
                protected.update(range(other["offset"], other["offset"] + other["lines"]))
        removed.update(span - protected)
    roots = [d for d in kept if not any(_holds(other, d) for other in kept)]
    chunks = []
    for declaration in roots:
        chunks.append("\n".join(
            lines[number - 1]
            for number in range(declaration["offset"],
                                declaration["offset"] + declaration["lines"])
            if number not in removed))
    return "\n\n".join(chunks)


def _catalogue_filtered(filtered):
    """The catalogue when a per-symbol `keep` filter was applied: one entry per path and
    compatible version, rendering only the kept declarations of each member unit.

    `filtered` holds `(session, unit, kept_symbols)` triples -- the units at least one kept
    declaration kept in the view, with the symbols the filter retained for each. An entry
    renders the UNION of its members' kept symbols: a declaration two sessions observed is
    shown when either session's context keeps it, and its text is projected to drop what no
    member kept. Grouping, refs, counts and version truncation are exactly `_catalogue`'s.
    """
    groups = {}
    for session, unit, kept in filtered:
        groups.setdefault((unit["path"], _version(unit)), []).append((session, unit, kept))
    return [_entry_filtered(members) for members in groups.values()]


def _entry_filtered(members):
    """One catalogue entry from `(session, unit, kept_symbols)` members, rendering only the
    declarations at least one member kept.

    A complete read subsumes partial windows, as `_entry` does; the complete read's observed
    content is re-parsed and only the kept declarations are listed and rendered, the text
    projected when any declaration was suppressed. Partial reads keep the product's fragment
    rules over units whose `symbols` are pre-filtered to the kept ones, so a masked symbol is
    neither listed nor citable through a partial window.
    """
    first_unit = members[0][1]
    path, version = first_unit["path"], _version(first_unit)
    refs = _refs([(session, unit) for session, unit, _kept in members])
    counts = {"reads": len(refs),
              "sessions": len(dict.fromkeys(s["session"] for s, _u, _k in members))}
    entry = {"path": path, "version": version[:VERSION_CHARS], "refs": refs, "counts": counts}
    whole = next((unit for _session, unit, _kept in members if not unit.get("partial")), None)
    if whole is not None:
        content = whole.get("content") or ""
        declarations, _reason = declarations_of(path, content.encode("utf-8"))
        kept_names = set()
        for _session, _unit, kept in members:
            kept_names.update(kept)
        shown = [d for d in declarations if d["symbol"] in kept_names]
        entry["symbols"] = [d["symbol"] for d in shown]
        entry["text"] = _project_text(content, declarations, shown)
        return entry
    # Partial reads: pre-filter each unit's symbols to the kept ones, then consolidate exactly
    # as `_fragments` does -- the fragment rules (overlap, disjoint ranges) are the product's.
    kept_names = set()
    for _session, _unit, kept in members:
        kept_names.update(kept)
    partial_members = []
    for session, unit, _kept in members:
        filtered_unit = dict(unit)
        filtered_unit["symbols"] = {
            name: proof for name, proof in (unit.get("symbols") or {}).items()
            if name in kept_names}
        partial_members.append((session, filtered_unit))
    fragments = _fragments(partial_members)
    if len(fragments) == 1:
        entry.update(fragments[0])
    else:
        entry["fragments"] = fragments
    return entry


def _counts(shown, sessions):
    """What the digest holds, distinguished: the reads the shown observations kept, and the
    sessions it covers (a session that read nothing is still one)."""
    return {"reads": sum(len(unit["refs"]) for _session, unit in shown),
            "sessions": len(sessions)}


def _comments(sessions, shown):
    """The agent's own comments as the proposer reads them: what it wrote, the refs of the
    shown observations it is about, how many times it wrote exactly that, and where -- the
    session, the work sequence of the reads it followed, and the position of its reply. A comment
    about no shown observation cannot be shown -- its refs would point at text the digest does
    not hold -- so it is left out, and one written twice is one entry with two occurrences.
    Nothing a comment says is a proof, and a comment owned by an observation that could not be
    shown is still kept when another ref of its series is shown.
    """
    refs_shown = {}
    for session, unit in shown:
        refs_shown.setdefault(session["id"], set()).update(unit["refs"])
    entries, found = [], {}
    for session in sessions:
        shown_refs = refs_shown.get(session["id"], set())
        for unit in session["units"]:
            for comment in unit.get("comments") or ():
                refs = [ref for ref in comment["refs"] if ref in shown_refs]
                if not refs:
                    continue
                entry = found.get(comment["text"])
                if entry is None:
                    entry = found[comment["text"]] = {"text": comment["text"], "refs": [],
                                                       "occurrences": 0, "provenance": []}
                    entries.append(entry)
                entry["occurrences"] += 1
                entry["refs"] += [ref for ref in refs if ref not in entry["refs"]]
                # A comment's refs are the reads of one call series, all in one work sequence:
                # the ref names it (`s<iid>/<sequence>.<rank>`).
                entry["provenance"].append({"session": session["session"],
                                            "sequence": f"{session['session']}/"
                                                        f"{_read_rank(refs[0])[0]}",
                                            "position": comment["position"]})
    return entries


def _session_view(session, refs):
    """One session as the proposer reads it: its identity, the refs of the observations it kept
    in read order, and its work sequences -- each with its own index, its bounded message and the
    refs of the retained reads of that sequence, none for a sequence that retained nothing. A
    unit the reads of two sequences merged into keeps both refs, and each ref stays with the
    sequence its own index names.
    """
    return {"id": session["id"], "session": session["session"], "refs": refs,
            "sequences": [{"index": sequence["index"], "message": sequence["message"],
                           "refs": [ref for ref in refs
                                    if _read_rank(ref)[0] == sequence["index"]]}
                          for sequence in session["sequences"]]}


def _readable(session):
    """Whether a saved entry can be read as one session of the current shape: the work sequences
    it was divided into, and the units it retained. A per-session state saved before the
    subdivision kept one bare `messages` list instead, so it names no work sequence a ref could
    belong to.
    """
    return (isinstance(session, dict) and isinstance(session.get("sequences"), list)
            and isinstance(session.get("units"), list))


def _production_only(session):
    """One readable saved session with the units about test code taken out of it.

    A window saved before #220 existed can hold a unit for a test file. Restoring it as it stands
    would make that unit citable again -- `_shown` and `evidence` both read the units a session
    holds, not what a fold would write today -- so the filter is re-applied here, where the
    in-memory window is rebuilt, and every reader downstream sees a clean one. Nothing is written
    back: the state file keeps its bytes until the next save rewrites the window the fold holds.
    """
    return dict(session,
                units=[unit for unit in session["units"]
                       if not (isinstance(unit, dict) and is_test_path(unit.get("path")))])


def _crossed_name(symbols, symbol):
    """The name a partial read proves for a proposal's `symbol`: the qualified one it writes, or
    the single crossed declaration a short name designates. A short name several crossed
    declarations answer to designates none: what a partial read refuses is unchanged."""
    if symbol in symbols:
        return symbol
    short = [name for name in symbols if name.rsplit(".", 1)[-1] == symbol]
    return short[0] if len(short) == 1 else None


class Digest:
    """The rolling window of finished sessions, kept with the Code Memory state.

    The window holds the observations a session retained and renders them as a symbols-only
    catalogue: what it shows and what `evidence` will prove are the same for every installation,
    because there is one representation and no setting selects another.
    """

    def __init__(self, sessions=()):
        self.sessions = [session for session in sessions if isinstance(session, dict)]
        # Every arrival is numbered. A host that records no time (Vibe writes none) would
        # otherwise be ordered by the session's NAME, and `task-10` sorts before `task-4` as
        # text: the window then keeps the first nine tasks for good and drops each new one as
        # it arrives (#93). A session saved before this numbering takes its place in the file,
        # which is the arrangement the old sort produced.
        for index, session in enumerate(self.sessions):
            if not isinstance(session.get("seq"), int):
                session["seq"] = index
        self._seq = max((session["seq"] for session in self.sessions), default=-1) + 1

    def absorb(self, session):
        """Fold in one finished session, then keep the `SESSIONS` newest by their newest message
        time across every session folded so far (a re-fold of one session replaces that session).
        A session with no real user message has no unit and leaves the window as it was."""
        if session is None:
            return
        session = dict(session, seq=self._seq)
        self._seq += 1
        kept = [s for s in self.sessions if s.get("session") != session.get("session")]
        self.sessions = sorted(kept + [session], key=_order)[-SESSIONS:]

    def retained(self):
        """Whether any retained observation could back a proposal."""
        return bool(self._shown())

    def _shown(self):
        """The retained observations a proposal may cite, as `(session, unit)` pairs in digest
        order: the one place `citable` is asked, so the catalogue, the comments and the counts
        all speak of the same units."""
        return [(session, unit) for session in self.sessions
                for unit in session["units"] if citable(unit)]

    def view(self, keep=None):
        """What the proposer sees: the sessions, each divided into its work sequences with the
        bounded message and the refs of the reads that sequence made, the catalogue of the code
        they read, oldest first, the agent's own comments next to the refs they are about, and
        the counts that are signals only.

        `keep` is an optional per-symbol filter `keep(unit, symbol) -> bool` (the novelty
        selection of spec #274 passes one). When None -- every caller but the novelty fold --
        the view is byte-identical to what this method has always rendered. When given, a unit
        is shown only when at least one of its declarations is kept, a catalogue entry renders
        only the kept declarations (its text projected to drop the suppressed ones, so a masked
        symbol is never reintroduced through a nested or partial read), and the sessions,
        comments and counts speak only of what remains shown.
        """
        shown = self._shown()
        if keep is not None:
            filtered = []
            for session, unit in shown:
                kept = [symbol for symbol in _unit_symbol_names(unit)
                        if keep(unit, symbol)]
                if kept:
                    filtered.append((session, unit, kept))
            shown = [(session, unit) for session, unit, _kept in filtered]
            refs = {}
            for session, unit in shown:
                refs.setdefault(session["id"], []).extend(unit["refs"])
            return {"sessions": [_session_view(session, sorted(refs.get(session["id"], ()),
                                                              key=_read_rank))
                                 for session in self.sessions],
                    "excerpts": _catalogue_filtered(filtered),
                    "comments": _comments(self.sessions, shown),
                    "counts": _counts(shown, self.sessions)}
        refs = {}
        for session, unit in shown:
            refs.setdefault(session["id"], []).extend(unit["refs"])
        return {"sessions": [_session_view(session, sorted(refs.get(session["id"], ()),
                                                          key=_read_rank))
                             for session in self.sessions],
                "excerpts": _catalogue(shown),
                "comments": _comments(self.sessions, shown),
                "counts": _counts(shown, self.sessions)}

    def evidence(self, entry, root):
        """Resolve one proposal entry (`{ref, symbol?}`) against the retained digest: the contract
        proving what the source says, the session it was observed in, the root that observation
        was proved against, or a reason it cannot back the fact.

        The root is the observation's own when it was read in another attested checkout, and
        `root` -- the session's checkout -- otherwise: a proof is relative to the root its read
        happened in, so that is where admission checks it. A ref that no citable retained
        observation carries -- unknown, dropped by a session's budget, or never shown because no
        symbol its lines crossed could prove it -- is `out-of-digest`, so a fragment the proposer
        was not shown proves nothing. A partial read proves only a declaration its lines crossed
        and never falls back to the file (`partial-needs-symbol`, `symbol-not-observed`), and a
        ref never answers through a sibling fragment of the same entry. A complete read proves
        the declaration its `symbol` designates, under the qualified form the code names it by; a
        name the file does not declare (`symbol-absent`) or several declarations answer to
        (`symbol-ambiguous`) proves nothing and falls back to nothing.

        No proof is ever a file's and none ever falls back, on any read: the granularity ADR 0004
        now fixes permanently. A declaration that cannot be read at all -- no grammar, no parser, a
        file that does not parse -- is refused `symbol-unresolvable` by its own name, and a source
        that names no symbol is `symbol-needed`. That is why a ref whose entry the catalogue could
        show no declaration of is still shown: the refusal then names what is missing instead of
        hiding it behind `out-of-digest`. The proof is returned unverified: `CodeMemory._admit`
        checks it again (`stale-proof`).

        Every proof built here is the one contract there is: exactly the six fields of the
        declaration it names, with no discriminant and no file shape. A stored proof of any other
        shape is invalid -- masked from delivery and from the catalogue, never migrated.
        """
        units = [(session["session"], unit) for session in self.sessions
                 for unit in session["units"]
                 if entry["ref"] in unit["refs"] and citable(unit)]
        if len(units) != 1:
            return None, None, None, "out-of-digest"
        session, unit = units[0]
        origin = unit.get("origin") or root
        symbol = entry.get("symbol")
        if unit.get("partial"):
            symbols = unit.get("symbols") or {}
            if symbol is None:
                return None, None, None, "partial-needs-symbol"
            name = _crossed_name(symbols, symbol)
            proof = symbols.get(name) if name is not None else None
            if proof is None:
                return None, None, None, "symbol-not-observed"
            return dict(proof, observed=dict(unit["observed"])), session, origin, None
        if symbol is not None:
            content = unit.get("content")
            proof, reason = (resolve_symbol(origin, unit["path"], content.encode("utf-8"),
                                            symbol)
                             if isinstance(content, str) else (None, "symbol-unresolvable"))
            if reason is None:
                return dict(proof), session, origin, None
            # A declaration that cannot be read at all is refused by its own name, never stood in
            # for by the file it sits in: the whole-file proof of a fallback admitted a claim about
            # a declaration the observation never showed, and it refused on any edit anywhere in
            # the file. ADR 0004's granularity is this, and it is the only one there is.
            return None, None, None, reason
        return None, None, None, "symbol-needed"

    def state(self):
        """The digest as the Code Memory state stores it, under its own key."""
        return {"sessions": list(self.sessions)}

    @classmethod
    def restore(cls, state):
        """The digest a saved state holds; empty when it holds none. A state written before the
        digest became per session holds per-prompt work sequences under `sequences`; they are
        not sessions, so they are not restored. A session entry that cannot be read as the
        current shape -- the per-session state that kept one bare `messages` list instead of the
        work sequences -- is dropped, never converted: the next fold refills the window. A
        readable session comes back without its units about test code (`_production_only`), so no
        Code Memory can be proposed on one however long it has sat in this file."""
        sessions = (state or {}).get("sessions") if isinstance(state, dict) else None
        return cls([_production_only(session) for session in sessions if _readable(session)]
                   if isinstance(sessions, list) else [])
