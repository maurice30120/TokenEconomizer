"""Novelty-sensitive presentation for the Code Memory proposer (spec #274).

The Code Memory fold re-presents the same declarations to the proposer every cycle, so the
proposer re-reads unchanged code and the repetitions crowd out new information. This module is
the product integration of the #262/#263 study (PR #273): a bounded presentation history and a
novelty rule that suppress an already-presented declaration unless novel context justifies
showing it again -- a new version, a first joint study in a work sequence, or a new comment tied
to the observations. An identical same-day reread alone adds no novelty and relaunches nothing;
a bounded daily review then permits late distinct mechanisms on the same proofs.

Two persistent structures live here, both serialized into the Code Memory state file under their
own keys (so `reset-learning`, which removes `code_memory_state/`, erases them):

`PresentationHistory` -- per logical repository and host, shared across checkouts: one record
per presented declaration identity (`identity`: relative path + qualified name + the proof's
fingerprint, never the body hash alone, so two files declaring the same code stay distinct), per
association (the set of declaration identities co-read in one work sequence), and per comment --
plus counters and the day last seen. NO code text, NO claims, NO secrets: identities are
truncated hashes. Bounded by `max_fingerprints` (oldest evicted) and `max_age_days` (sliding
window on the day last seen); `erase` is the reset-learning erasure. Consultation validates
locally: `presented` answers only where the proof still verifies on the consulting checkout's
root, so a history learned in one checkout never suppresses code another checkout holds
differently.

`RetryBook` -- the attempt rules above the presentation policy: a usable response (including an
empty facts list) completes the attempt and closes it; a technical failure (transport error,
timeout, unusable reply) leaves the attempt incomplete and schedules at most `max_retries` new
attempts at the following ticks for the same information. A pending retry FORCES the
re-presentation of its information (bypassing the novelty suppression -- that is what a retry
is); an abandoned attempt (failures beyond the bound) SUPPRESSES the information going forward,
so retries stop. A pending retry whose information no longer verifies anywhere lapses. Errors
stay exposed in `events`.

`NoveltySelection` combines both for one proposer tick: it precomputes the per-(unit, symbol)
keep decisions from the digest, the history and the retry book, exposes them as the `keep(unit,
symbol)` predicate `Digest.view` takes, and records what a built view actually presented -- only
when the proposer's response was usable.

The bounds (90 days, 10 000 fingerprints, 2 retries) are the experimental parameters #263
tested; the spec asks to verify them before freezing them as product defaults.
"""
import hashlib
import json
import time

from .digest import citable
from .proof import declarations_of, resolve_symbol, verify_proof

MAX_FINGERPRINTS = 10_000     # the bound #263 asked to test
MAX_AGE_DAYS = 90             # the sliding window #263 asked to test
MAX_RETRIES = 2               # new attempts after a technical failure, at following ticks
REVIEW_INTERVAL_DAYS = 1      # bounded late-mechanism review: at most one opportunity per day
VERSION_CHARS = 12            # how much of a version the proposer is shown (digest.VERSION_CHARS)
DAY_SECONDS = 86400           # the sliding window counts calendar days


def current_day():
    """The calendar day the history's sliding window counts: a day ordinal from the wall
    clock, so a history restored after a restart ages by the time that actually passed, not
    by the ticks a process happened to run."""
    return int(time.time() // DAY_SECONDS)


def identity(proof):
    """The identity a presentation history keys on: path + qualified name + body fingerprint.

    A body fingerprint alone conflated two declarations that happen to share their text, so a
    new discovery (`b.py::read`) inherited the fingerprint of a declaration already presented
    elsewhere (`a.py::read`) and was suppressed as a reread. The proof carries both names --
    `path`, and the qualified form `resolve_symbol` resolved -- so the identity is the
    declaration's own, never a file version, a sequence or a session id.
    """
    material = "\x00".join((proof.get("path") or "", proof.get("symbol") or "",
                            (proof.get("sha256") or "")[:16]))
    return hashlib.sha256(material.encode()).hexdigest()[:16]


def _comment_fp(text):
    return hashlib.sha256(text.encode()).hexdigest()[:16]


class PresentationHistory:
    """The bounded presentation history, persisted in the Code Memory state file.

    Per repository and host (`key`), shared across checkouts: one record per declaration
    identity, not per checkout. Holds only identities, association sets, comment fingerprints,
    counters and the day last seen -- no code, no claims, no refs. Bounded by `max_fingerprints`
    (oldest evicted) and `max_age_days` (sliding window on the day last seen); `erase` is the
    reset-learning erasure. Consultation validates locally: `presented` answers only where the
    proof still verifies on the consulting root.

    `state` round-trips through `state()` / `restore()`: a missing, old or invalid state
    restores an empty history, which suppresses nothing -- an absent history never costs the
    product a presentation it would otherwise have made.
    """

    def __init__(self, key, max_fingerprints=MAX_FINGERPRINTS, max_age_days=MAX_AGE_DAYS,
                 state=None):
        self.key = key
        self.max_fingerprints = max_fingerprints
        self.max_age_days = max_age_days
        self.day = current_day()   # a fresh history starts today; a restored one takes its day
        self.declarations = {}    # identity -> {"first": day, "last": day, "count": n, "versions": {v: day}}
        self.associations = {}    # [sorted identities] -> {"first", "last", "count"}
        self.comments = {}        # comment fp -> {"first", "last", "count"}
        self._order = []          # declaration identities in insertion order, for oldest eviction
        if isinstance(state, dict):
            self._restore(state)

    def _restore(self, state):
        """Take back what `state()` wrote, failing open on any shape this version cannot read."""
        try:
            stored_day = state.get("day")
            if isinstance(stored_day, int) and stored_day > 0:
                self.day = stored_day
            # else: keep the current day from __init__ -- a state with no usable day ages from
            # today, so its entries are not instantly expired by a jump from day 0.
            declarations = state.get("declarations")
            if isinstance(declarations, dict):
                for fp, entry in declarations.items():
                    if not (isinstance(fp, str) and isinstance(entry, dict)
                            and isinstance(entry.get("last"), int)):
                        continue
                    self.declarations[fp] = {
                        "first": entry.get("first", entry["last"]),
                        "last": entry["last"],
                        "count": entry.get("count", 1) if isinstance(entry.get("count", 1), int) else 1,
                        "versions": {v: d for v, d in (entry.get("versions") or {}).items()
                                     if isinstance(v, str) and isinstance(d, int)},
                    }
                    self._order.append(fp)
            for name in ("associations", "comments"):
                store = state.get(name)
                if isinstance(store, dict):
                    target = getattr(self, name)
                    for k, entry in store.items():
                        if isinstance(entry, dict) and isinstance(entry.get("last"), int):
                            target[k] = {"first": entry.get("first", entry["last"]),
                                         "last": entry["last"],
                                         "count": entry.get("count", 1)
                                         if isinstance(entry.get("count", 1), int) else 1}
        except Exception:
            # A state this version cannot read at all restores empty: it suppresses nothing.
            self.day = current_day()
            self.declarations = {}
            self.associations = {}
            self.comments = {}
            self._order = []
        self._evict()

    def state(self):
        """The history as the state file stores it: plain JSON, identities only."""
        return {"day": self.day,
                "declarations": {fp: {"first": e["first"], "last": e["last"],
                                      "count": e["count"],
                                      **({"versions": dict(e["versions"])}
                                         if e.get("versions") else {})}
                                 for fp, e in self.declarations.items()},
                "associations": {k: dict(v) for k, v in self.associations.items()},
                "comments": {k: dict(v) for k, v in self.comments.items()}}

    @classmethod
    def restore(cls, key, state, max_fingerprints=MAX_FINGERPRINTS, max_age_days=MAX_AGE_DAYS):
        return cls(key, max_fingerprints=max_fingerprints, max_age_days=max_age_days,
                   state=state)

    # -- recording --------------------------------------------------------------------------

    def _touch(self, store, key):
        entry = store.get(key)
        if entry is None:
            store[key] = entry = {"first": self.day, "last": self.day, "count": 0}
        entry["last"] = self.day
        entry["count"] += 1
        return entry

    def record_declaration(self, fp, version=""):
        """Record one presented declaration identity, and the catalogue version it was presented
        under: a declaration whose file has changed since is useful context again, even when its
        own body is unchanged."""
        if fp not in self.declarations:
            self._order.append(fp)
        entry = self._touch(self.declarations, fp)
        if version:
            versions = entry.setdefault("versions", {})
            versions[version] = self.day
            while len(versions) > self.max_fingerprints:
                del versions[next(iter(versions))]
        self._evict()

    def record_association(self, fps):
        if len(fps) > 1:
            self._touch(self.associations, json.dumps(sorted(fps)))
            self._evict()

    def record_comment(self, text):
        self._touch(self.comments, _comment_fp(text))
        self._evict()

    def _evict(self):
        """The sliding window first, then the fingerprint cap, oldest inserted first."""
        cutoff = self.day - self.max_age_days
        for entry in self.declarations.values():
            versions = entry.get("versions", {})
            for version in [v for v, last in versions.items() if last < cutoff]:
                del versions[version]
        for fp in [fp for fp, e in self.declarations.items() if e["last"] < cutoff]:
            del self.declarations[fp]
            if fp in self._order:
                self._order.remove(fp)
        while len(self.declarations) > self.max_fingerprints and self._order:
            oldest = self._order.pop(0)
            self.declarations.pop(oldest, None)
        for store in (self.associations, self.comments):
            for key in [key for key, entry in store.items() if entry["last"] < cutoff]:
                del store[key]
            while len(store) > self.max_fingerprints:
                del store[next(iter(store))]

    def advance(self, days=1):
        self.day += days
        self._evict()

    def advance_to(self, day):
        """Move the window to the calendar day `day` (never backwards), evicting what the
        sliding window has expired. The product calls this with `current_day()` at each
        proposer tick, so a history restored after a restart ages by real time."""
        if isinstance(day, int) and day > self.day:
            self.day = day
            self._evict()

    def erase(self):
        """Reset-learning: the whole history is erased, nothing is migrated."""
        self.declarations.clear()
        self.associations.clear()
        self.comments.clear()
        self._order.clear()

    # -- consultation (local validation) -----------------------------------------------------

    def presented(self, fp, root, proof):
        """Was this declaration identity presented before -- HERE, where the proof still
        verifies? An identity learned in another checkout suppresses nothing where the code
        differs: the consultation validates locally."""
        if fp not in self.declarations:
            return False
        return verify_proof(root, proof)

    def seen_under(self, fp, version):
        """Was this identity presented under this catalogue version? A version it was never
        presented under means the file changed around the declaration."""
        entry = self.declarations.get(fp)
        return bool(entry) and version in entry.get("versions", ())

    def review_due(self, fp):
        """Whether a locally valid presented declaration gets its bounded daily late-review.

        A usable review records a new `last` day, so identical rereads are suppressed again until
        the next day. This is an opportunity to discover a distinct mechanism on the same proofs,
        not a guarantee that the proposer will author one.
        """
        entry = self.declarations.get(fp)
        return bool(entry) and self.day - entry["last"] >= REVIEW_INTERVAL_DAYS

    def seen_association(self, fps):
        return json.dumps(sorted(fps)) in self.associations

    def seen_comment(self, text):
        return _comment_fp(text) in self.comments

    def stats(self):
        return {"day": self.day, "declarations": len(self.declarations),
                "associations": len(self.associations), "comments": len(self.comments)}


class RetryBook:
    """The attempt rules, as a layer above the presentation policy, persisted in the state file.

    A usable response (even an empty facts list) completes the attempt and closes every pending
    retry whose information the tick presented. A technical failure leaves the attempt
    incomplete and schedules at most `max_retries` new attempts at the following ticks for the
    same information: pending retries FORCE their re-presentation (`force_triples`). When the
    failures exceed the bound the attempt is ABANDONED and its information is suppressed going
    forward (`suppress_triples`), so retries stop. A pending retry whose information no longer
    verifies anywhere lapses (`lapse_missing`). Errors stay exposed in `events`.

    Information is keyed by its fingerprint (`info_fp` of the presented triples); the triples
    themselves are `(path, version, symbol)` -- identities, never code text.
    """

    def __init__(self, max_retries=MAX_RETRIES, state=None):
        self.max_retries = max_retries
        self.pending = {}     # info fp -> {"failures": n, "triples": [[path, version, symbol]]}
        self.abandoned = []   # [path, version, symbol] triples whose attempt was abandoned
        self.events = []      # {"tick", "kind", "info", "detail"}
        if isinstance(state, dict):
            self._restore(state)

    def _restore(self, state):
        try:
            pending = state.get("pending")
            if isinstance(pending, dict):
                for info, entry in pending.items():
                    if not (isinstance(info, str) and isinstance(entry, dict)
                            and isinstance(entry.get("failures"), int)
                            and isinstance(entry.get("triples"), list)):
                        continue
                    self.pending[info] = {
                        "failures": entry["failures"],
                        "triples": {tuple(t) for t in entry["triples"]
                                    if isinstance(t, list) and len(t) == 3},
                    }
            abandoned = state.get("abandoned")
            if isinstance(abandoned, list):
                self.abandoned = [tuple(t) for t in abandoned
                                  if isinstance(t, list) and len(t) == 3]
            events = state.get("events")
            if isinstance(events, list):
                self.events = [dict(e) for e in events if isinstance(e, dict)][-200:]
        except Exception:
            self.pending = {}
            self.abandoned = []
            self.events = []

    def state(self):
        return {"pending": {info: {"failures": e["failures"],
                                   "triples": sorted(list(t) for t in e["triples"])}
                            for info, e in self.pending.items()},
                "abandoned": sorted(list(t) for t in self.abandoned),
                "events": list(self.events[-200:])}

    @classmethod
    def restore(cls, state, max_retries=MAX_RETRIES):
        return cls(max_retries=max_retries, state=state)

    def on_failure(self, tick, info, triples, detail):
        """A technical failure: schedule a retry, or abandon when the bound is exceeded.

        Returns True when a retry is scheduled, False when the attempt is abandoned.
        """
        entry = self.pending.setdefault(info, {"failures": 0, "triples": set()})
        entry["failures"] += 1
        entry["triples"] |= set(triples)
        if entry["failures"] > self.max_retries:
            self.events.append({"tick": tick, "kind": "abandoned", "info": info[:8],
                                "detail": detail})
            self.abandoned = list(set(self.abandoned) | entry["triples"])
            del self.pending[info]
            return False
        self.events.append({"tick": tick, "kind": "retry-scheduled", "info": info[:8],
                            "detail": detail, "retry": entry["failures"]})
        return True

    def on_usable(self, tick, presented, empty):
        """A usable response closes every pending retry whose information was presented."""
        presented = set(presented)
        for info in list(self.pending):
            if self.pending[info]["triples"] <= presented:
                del self.pending[info]
                self.events.append({"tick": tick,
                                    "kind": "closed-empty" if empty else "completed",
                                    "info": info[:8]})

    def force_triples(self):
        out = set()
        for entry in self.pending.values():
            out |= entry["triples"]
        return out

    def suppress_triples(self):
        return set(self.abandoned)

    def lapse_missing(self, tick, presented):
        """Drop pending retries whose information no longer verifies anywhere in the view."""
        presented = set(presented)
        for info in list(self.pending):
            triples = self.pending[info]["triples"]
            if triples and not (triples & presented):
                self.events.append({"tick": tick, "kind": "retry-lapsed", "info": info[:8],
                                    "detail": "no longer verifiable"})
                del self.pending[info]


# ---- per-unit proofs, versions and fingerprints ---------------------------------------------


def unit_proofs(unit, root):
    """{symbol: proof} for every declaration one citable unit shows, built from its OBSERVED
    content -- the same proofs `Digest.evidence` builds at admission, so the identity the
    history keys on is the one admission will verify. A declaration whose proof cannot be built
    (unparseable, ambiguous) is absent: it has no identity to present or suppress.

    Proofs are built from the observed bytes, never re-read from disk; whether they still
    verify against the current root is `presented`'s question, asked at consultation.
    """
    origin = unit.get("origin") or root
    path = unit["path"]
    out = {}
    if unit.get("partial"):
        for name, proof in (unit.get("symbols") or {}).items():
            if isinstance(proof, dict):
                out[name] = proof
        return out
    content = unit.get("content")
    if not isinstance(content, str):
        return out
    data = content.encode("utf-8")
    declarations, _reason = declarations_of(path, data)
    for declaration in declarations:
        symbol = declaration["symbol"]
        proof, _reason = resolve_symbol(origin, path, data, symbol)
        if proof is not None:
            out[symbol] = proof
    return out


def unit_version(unit):
    """The catalogue version of one unit, truncated as the view renders it, so the
    (path, version, symbol) triples the selection forces or suppresses match the view's
    entries."""
    version = (unit.get("version") if unit.get("partial")
               else (unit.get("proof") or {}).get("sha256")) or ""
    return version[:VERSION_CHARS]


def _read_rank(ref):
    sequence, rank = ref.rsplit("/", 1)[-1].split(".", 1)
    return int(sequence), int(rank)


def sequence_identities(session, root):
    """The declaration identities of each work sequence of a session, as {index: {identities}}
    -- the co-read sets the history records as associations (a first joint study is a novelty
    signal)."""
    by_ref = {}
    for unit in session["units"]:
        if not citable(unit):
            continue
        for symbol, proof in unit_proofs(unit, root).items():
            for ref in unit["refs"]:
                by_ref.setdefault(ref, set()).add(identity(proof))
    out = {}
    for sequence in session["sequences"]:
        fps = set()
        index = sequence["index"]
        for unit in session["units"]:
            for ref in unit.get("refs") or ():
                if _read_rank(ref)[0] == index:
                    fps.update(by_ref.get(ref, ()))
        out[index] = fps
    return out


def info_fp(triples):
    """The fingerprint of the information a tick presents: its sorted (path, version, symbol)
    triples."""
    return hashlib.sha256(json.dumps(sorted(triples)).encode()).hexdigest()


# ---- the novelty keep rule ------------------------------------------------------------------


def _make_keep(history, root, unit, proofs, seq_sets, force, suppress):
    """The keep(symbol) predicate of one unit under the novelty rule.

    An already-presented identity comes back only with novel context -- a new comment tied to
    the observations, a file that changed around the declaration (a version it was never
    presented under), or a first joint study in a work sequence (a hint, never a proof). An
    identical reread of an unchanged file alone adds no novelty within the same day; a bounded
    daily review then allows late distinct mechanisms on the same proofs. A comment is a signal,
    never a proof: it can make a context worth re-presenting, and admission still verifies proofs.

    `force` triples (pending retries) are presented even when the rule would suppress them;
    `suppress` triples (abandoned attempts) are withheld even when the rule would present them.
    A missing proof fails closed: a declaration with no identity is not presented.
    """
    fps = {symbol: identity(proof) for symbol, proof in proofs.items()}
    version = unit_version(unit)
    refs = set(unit.get("refs") or ())
    unseen_comment = any(not history.seen_comment(comment["text"])
                         and refs.intersection(comment.get("refs") or ())
                         for comment in unit.get("comments") or ()
                         if isinstance(comment, dict) and isinstance(comment.get("text"), str))

    def keep(symbol):
        proof = proofs.get(symbol)
        if proof is None:
            return False
        triple = (unit["path"], version, symbol)
        if triple in force:
            return True
        if triple in suppress:
            return False
        fp = fps[symbol]
        if not history.presented(fp, root, proof):
            return True                                   # new here, or new declaration/version
        if unseen_comment:
            return True
        if version and not history.seen_under(fp, version):
            return True                                   # the file changed around it
        for _index, fps_in_seq in seq_sets.items():
            if fp in fps_in_seq and len(fps_in_seq) > 1 \
                    and not history.seen_association(fps_in_seq):
                return True                               # first joint study in a sequence
        if history.review_due(fp):
            return True                                   # bounded daily late-mechanism review
        return False

    return keep


class NoveltySelection:
    """The novelty filter for one proposer tick.

    Precomputes the per-(unit, symbol) keep decisions from the digest, the history and the retry
    book, and exposes them as the `keep(unit, symbol)` predicate `Digest.view(keep=...)` takes.
    `record(view)` records what a built view actually presented -- declarations, co-read
    associations and comments -- and is called ONLY when the proposer's response was usable; a
    technically failed call records nothing, so a presentation the proposer never saw is never
    learned as seen.
    """

    def __init__(self, digest, root, history, retries):
        self.digest = digest
        self.root = root
        self.history = history
        self.retries = retries
        self._decisions = {}    # (id(unit), symbol) -> bool
        self._proofs = {}       # id(unit) -> {symbol: proof}
        self._versions = {}     # id(unit) -> version
        # Age the sliding window to today before any consultation: entries the window has
        # expired suppress nothing, and a history restored after a restart ages by real time.
        self.history.advance_to(current_day())
        self._compute()

    def _compute(self):
        force = self.retries.force_triples()
        suppress = self.retries.suppress_triples()
        seq_sets_by_session = {id(session): sequence_identities(session, self.root)
                               for session in self.digest.sessions}
        for session in self.digest.sessions:
            seq_sets = seq_sets_by_session[id(session)]
            for unit in session["units"]:
                if not citable(unit):
                    continue
                proofs = unit_proofs(unit, self.root)
                self._proofs[id(unit)] = proofs
                self._versions[id(unit)] = unit_version(unit)
                keep = _make_keep(self.history, self.root, unit, proofs, seq_sets,
                                  force, suppress)
                for symbol in proofs:
                    self._decisions[(id(unit), symbol)] = keep(symbol)

    def keep(self, unit, symbol):
        """The `Digest.view(keep=...)` predicate: fail-closed on a symbol with no decision."""
        return self._decisions.get((id(unit), symbol), False)

    def has_sources(self):
        """Whether the filtered view would present anything: one kept declaration does."""
        return any(self._decisions.values())

    def presented_triples(self, view):
        """The (path, version, symbol) triples a built view presents -- the identity of the
        information a tick carries, used by the retry book to force, close or abandon attempts."""
        triples = set()
        for entry in view.get("excerpts") or ():
            path = entry.get("path") or ""
            version = entry.get("version") or ""
            for region in (entry.get("fragments") or [entry]):
                for symbol in region.get("symbols") or ():
                    triples.add((path, version, symbol))
        return triples

    def record(self, view):
        """Record in the history what a BUILT view actually presented, so the next tick consults
        it. Only the symbols the view still shows are recorded -- a suppressed symbol is never
        learned as seen. Comments are read from the built view, so a comment filtered out with
        its refs is never learned."""
        shown = self.presented_triples(view)
        for session in self.digest.sessions:
            seq_presented = {}
            for unit in session["units"]:
                if not citable(unit):
                    continue
                proofs = self._proofs.get(id(unit)) or unit_proofs(unit, self.root)
                version = self._versions.get(id(unit)) or unit_version(unit)
                for symbol, proof in proofs.items():
                    if not self._decisions.get((id(unit), symbol), False):
                        continue
                    if (unit["path"], version, symbol) not in shown:
                        continue
                    fp = identity(proof)
                    self.history.record_declaration(fp, version)
                    for ref in unit.get("refs") or ():
                        seq_presented.setdefault(_read_rank(ref)[0], set()).add(fp)
            for _seq, fps in seq_presented.items():
                if len(fps) > 1:
                    self.history.record_association(fps)
        for comment in view.get("comments") or ():
            text = comment.get("text") if isinstance(comment, dict) else None
            if isinstance(text, str):
                self.history.record_comment(text)
