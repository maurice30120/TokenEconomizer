"""The novelty and repetition measurement of #263, on the prevalidated replay of #262.

Spec #122 (decision of 18 December) asks, on the prevalidated replay, to compare three
presentation policies at constant rendering and budgets -- systematic presentation, suppression
of exact repetitions, and novelty-sensitive selection -- and to simulate the bounded
presentation history they would need. This module is that simulation. It reuses #262's
module for fixtures, the validity check and the view building (`prevalidated_view` and its
`keep` hook), and adds only what #263 simulates: the history, the novelty rules, the retry
book and the three arms. No model is called, no product module is modified, and the history
is experiment-only -- nothing is written to the product's state.

The history (`PresentationHistory`) is the bounded record #263 asks to simulate: per repository
and host, shared across checkouts, holding ONLY identities -- one per presented declaration
(`identity`: path + qualified name + the proof's sha256, never the body hash alone), per
association (the set of declaration identities co-read in one work sequence), per comment --
plus counters and the day last seen. Bounds: 90 sliding days and
10 000 declaration identities, oldest evicted; erased by reset-learning (`erase`).
Consultation from a checkout validates locally: an identity suppresses a presentation only
where its proof still verifies on that checkout's root (`verify_proof`), so a history learned
in one checkout never suppresses code another checkout holds differently.

The three arms, all on the prevalidated view (validity filter first, presentation filter
second):
- `systematic`: everything valid is presented every tick (the #262 prevalidated arm).
- `exact`: a declaration fingerprint already presented is not presented again -- exact
  repetition suppression, blind to context.
- `novelty`: an already-presented fingerprint is presented again only when novel context
  justifies it -- a new version (new fingerprint), a first joint study in a work sequence, a
  new comment tied to the observations. An identical reread alone adds no novelty and
  relaunches nothing.

Novelty signals come from the digest's structure (new reads, new sequences, new comments, new
versions), never from the simulated model's output, so the measurement does not circularly
depend on what the proposer happens to propose.

The retry book simulates #263's attempt rules, as a layer ABOVE the presentation policy: a
usable response -- including an empty facts list -- completes the attempt and closes it; a
technical failure (timeout, network error, unusable JSON) leaves the attempt incomplete and
schedules at most TWO new attempts at the following ticks for the same information. A pending
retry FORCES the re-presentation of its information at the following ticks (bypassing the
arm's suppression -- that is what a retry is); an abandoned attempt (three failures) SUPPRESSES
the information going forward, so retries stop. History records only what a usable response
actually saw: a technically failed call records nothing. Errors stay exposed in the rows and
the book's events.

`run_novelty_scenario` drives one scenario through the three arms over the product cadence and
returns per-tick rows (presented, proposed, admitted, refused, prompt chars, novelty decisions,
retry events, which call ran) plus the history's final state, so the report can count
repetitions avoided, useful sources lost and native cycles preserved.
"""
import hashlib
import json
from collections import Counter
from pathlib import Path

import code_memory_prevalidation as P
from tokeneconomizer.code_memory.digest import Digest, citable
from tokeneconomizer.code_memory.distiller import deliverable_proofs
from tokeneconomizer.code_memory.proof import (declarations_of, resolve_symbol,
                                               verify_proof)
from tokeneconomizer.code_memory.stage import CodeMemory

MAX_FINGERPRINTS = 10_000     # the bound #263 asks to test
MAX_AGE_DAYS = 90             # the sliding window #263 asks to test
MAX_RETRIES = 2               # new attempts after a technical failure, at following ticks
CADENCE = P.CADENCE


def _fp(proof):
    """The BODY fingerprint of one declaration: its proof's token hash, truncated.

    A body fingerprint answers "same text", never "same declaration": two files declaring the
    same code share it. The presentation history keys on `identity`, never on this alone.
    """
    return (proof.get("sha256") or "")[:16]


def identity(proof):
    """The identity a presentation history keys on: path + qualified name + body fingerprint.

    A body fingerprint alone conflated two declarations that happen to share their text, so a
    new discovery (`b.py::read`) inherited the fingerprint of a declaration already presented
    elsewhere (`a.py::read`) and was suppressed as a reread. The proof carries both names --
    `path`, and the qualified form `resolve_symbol` resolved -- so the identity is the
    declaration's own, never a file version, a sequence or an iid.
    """
    material = "\x00".join((proof.get("path") or "", proof.get("symbol") or "", _fp(proof)))
    return hashlib.sha256(material.encode()).hexdigest()[:16]


class PresentationHistory:
    """The bounded presentation history #263 asks to simulate -- experiment-only storage.

    Per repository and host (`key`), shared across checkouts: one record per declaration
    identity (`identity`: path + qualified name + body fingerprint), not per checkout. Holds
    only identities, association sets, comment fingerprints, counters and the day last seen --
    no code, no claims, no refs. Bounded by `max_fingerprints`
    (oldest evicted) and `max_age_days` (sliding window on the day last seen); `erase` is the
    reset-learning erasure. Consultation validates locally: `presented` answers only where the
    proof still verifies on the consulting root.
    """

    def __init__(self, key, max_fingerprints=MAX_FINGERPRINTS, max_age_days=MAX_AGE_DAYS):
        self.key = key
        self.max_fingerprints = max_fingerprints
        self.max_age_days = max_age_days
        self.day = 0
        self.declarations = {}    # fp -> {"first": day, "last": day, "count": n}
        self.associations = {}    # tuple(sorted(fps)) -> {"first","last","count"}
        self.comments = {}        # comment fp -> {"first","last","count"}
        self.pairs = {}           # (ref, symbol) -> {"first","last","count"}  (metric)
        self._order = []          # declaration fps in insertion order, for oldest eviction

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
            self._touch(self.associations, tuple(sorted(fps)))
            self._evict()

    def record_comment(self, text):
        self._touch(self.comments, hashlib.sha256(text.encode()).hexdigest()[:16])
        self._evict()

    def record_pair(self, ref, symbol):
        self._touch(self.pairs, (ref, symbol))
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
        for store in (self.associations, self.comments, self.pairs):
            for key in [key for key, entry in store.items() if entry["last"] < cutoff]:
                del store[key]
            while len(store) > self.max_fingerprints:
                del store[next(iter(store))]

    def advance(self, days=1):
        self.day += days
        self._evict()

    def erase(self):
        """Reset-learning: the whole history is erased, nothing is migrated."""
        self.declarations.clear()
        self.associations.clear()
        self.comments.clear()
        self.pairs.clear()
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

    def seen_association(self, fps):
        return tuple(sorted(fps)) in self.associations

    def seen_comment(self, text):
        return hashlib.sha256(text.encode()).hexdigest()[:16] in self.comments

    def seen_pair(self, ref, symbol):
        return (ref, symbol) in self.pairs

    def stats(self):
        return {"day": self.day, "declarations": len(self.declarations),
                "associations": len(self.associations), "comments": len(self.comments),
                "pairs": len(self.pairs)}


# ---- per-unit proofs, versions and fingerprints ---------------------------------------------


def valid_proofs(unit, root):
    """The proofs of a unit's declarations that still verify, as {symbol: proof} -- the same
    check `prevalidation.check_unit` runs, but keeping the proofs so fingerprints can be taken."""
    origin = unit.get("origin") or root
    path = unit["path"]
    out = {}
    if unit.get("partial"):
        for name, proof in (unit.get("symbols") or {}).items():
            if verify_proof(origin, proof):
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
        if proof is not None and verify_proof(origin, proof):
            out[symbol] = proof
    return out


def unit_fps(unit, root):
    """{symbol: identity} for the declarations of one unit that still verify, so an association
    is a set of declaration identities and never a set of body hashes."""
    return {symbol: identity(proof) for symbol, proof in valid_proofs(unit, root).items()}


def unit_version(unit):
    """The catalogue version of one unit, truncated as `prevalidated_view` renders it, so the
    (path, version, symbol) triples this module forces or suppresses match the view's entries."""
    version = (unit.get("version") if unit.get("partial")
               else (unit.get("proof") or {}).get("sha256")) or ""
    return version[:P.VERSION_CHARS]


def sequence_fps(session, root):
    """The declaration fingerprints of each work sequence of a session, as {index: {fps}} --
    the co-read sets the history records as associations."""
    by_ref = {}
    for unit in session["units"]:
        for symbol, fp in unit_fps(unit, root).items():
            for ref in unit["refs"]:
                by_ref.setdefault(ref, set()).add(fp)
    out = {}
    for sequence in session["sequences"]:
        fps = set()
        index = sequence["index"]
        for unit in session["units"]:
            for ref in unit["refs"]:
                if P._read_rank(ref)[0] == index:
                    fps.update(by_ref.get(ref, ()))
        out[index] = fps
    return out


def triples_of(view):
    """The (path, version, symbol) triples a view presents -- the identity of the information
    a tick carries, used by the retry book to force, close or abandon attempts."""
    return {(entry["path"], entry["version"], symbol)
            for entry in view["excerpts"] for symbol in P.entry_symbols(entry)}


def info_fp(triples):
    """The fingerprint of the information a tick presents: its sorted triples."""
    return hashlib.sha256(json.dumps(sorted(triples)).encode()).hexdigest()


# ---- the three arms ------------------------------------------------------------------------


def arm_keep(arm, history, root, unit, proofs, seq_sets):
    """The keep rule of one arm for one unit, given its valid proofs {symbol: proof}.

    Returns a predicate `keep(symbol) -> bool`. `seq_sets` maps work-sequence indexes to their
    co-read identity sets (the joint-study novelty signal).
    """
    origin = unit.get("origin") or root
    fps = {symbol: identity(proof) for symbol, proof in proofs.items()}
    version = unit_version(unit)
    refs = set(unit["refs"])
    unseen_comment = any(not history.seen_comment(comment["text"])
                         and refs.intersection(comment.get("refs") or ())
                         for comment in unit.get("comments") or ())

    def keep(symbol):
        fp = fps[symbol]
        proof = proofs[symbol]
        if arm == "systematic":
            return True
        already = history.presented(fp, origin, proof)
        if arm == "exact":
            # Exact repetition suppression: an identity already presented here is not
            # presented again -- blind to any context around it.
            return not already
        # novelty: an already-presented identity comes back only with novel context -- a new
        # comment tied to the observations, a file that changed around the declaration, or a
        # first joint study in a work sequence (a hint, never a proof). An identical reread of
        # an unchanged file alone adds no novelty.
        if not already:
            return True                                   # new declaration or new version
        if unseen_comment:
            return True
        if version and not history.seen_under(fp, version):
            return True                                   # the file changed around it
        for _index, fps_in_seq in seq_sets.items():
            if fp in fps_in_seq and len(fps_in_seq) > 1 \
                    and not history.seen_association(fps_in_seq):
                return True                               # first joint study in a sequence
        return False

    return keep


def arm_decisions(digest, root, history, arm, force=(), suppress=()):
    """The per-(unit, symbol) presentation decisions of one arm, without building the view.

    Returns `(decisions, proofs_by_unit, seq_sets_by_session)`: `decisions` maps
    `(id(unit), symbol)` to whether the arm presents it, consulting the history as of the
    previous ticks; the composition hook of #265's ladder passes these decisions to another
    selection (the budget) as its base keep.
    """
    force, suppress = set(force), set(suppress)
    seq_sets_by_session = {id(session): sequence_fps(session, root)
                           for session in digest.sessions}
    proofs_by_unit = {}
    decisions = {}
    for session in digest.sessions:
        seq_sets = seq_sets_by_session[id(session)]
        for unit in session["units"]:
            if not citable(unit):
                continue
            proofs = valid_proofs(unit, root)
            proofs_by_unit[id(unit)] = proofs
            rule = arm_keep(arm, history, root, unit, proofs, seq_sets)
            version = unit_version(unit)
            for symbol in proofs:
                triple = (unit["path"], version, symbol)
                if triple in force:
                    decisions[(id(unit), symbol)] = True
                elif triple in suppress:
                    decisions[(id(unit), symbol)] = False
                else:
                    decisions[(id(unit), symbol)] = rule(symbol)
    return decisions, proofs_by_unit, seq_sets_by_session


def arm_view(digest, root, history, arm, force=(), suppress=()):
    """The view one arm presents at one tick, the report behind it, and the recording closure.

    A missing decision is fail-closed: the symbol and any proofless visible text are withheld.
    Validity first (`prevalidated_view`'s check), presentation second (the arm's keep rule),
    attempt layer last: `force` triples (pending retries) are presented even when the arm
    would suppress them, `suppress` triples (abandoned attempts) are withheld even when the
    arm would present them. The first pass decides per (unit, symbol) consulting the history
    as of the previous ticks; `record()` -- to call only when the response was usable -- records
    what was presented (declaration fingerprints, (ref, symbol) pairs, comment fingerprints,
    and the co-read association of each work sequence) so the next tick consults it. An
    identical reread alone therefore relaunches nothing.
    """
    decisions, proofs_by_unit, _ = arm_decisions(
        digest, root, history, arm, force=force, suppress=suppress)

    view, report = P.prevalidated_view(
        digest, root, keep=lambda unit, symbol: decisions.get((id(unit), symbol), False))

    def record():
        record_view(digest, root, history, view, decisions=decisions,
                    proofs_by_unit=proofs_by_unit)

    return view, report, record


def record_view(digest, root, history, view, decisions=None, proofs_by_unit=None):
    """Record in the history what a BUILT view actually presented -- declarations, (ref, symbol)
    pairs, comments, and the co-read association of each work sequence -- so the next tick
    consults it. `decisions` optionally names an upstream selection (novelty) that suppressed
    symbols: those are never recorded, and the entry's own symbols list bounds what counts as
    presented. `proofs_by_unit` freezes the proofs used for the rendering when the root may
    change before the usable response arrives. Comments are read from the built view, so a
    comment filtered out with its refs is never learned. Used by the runners whose view is
    built outside `arm_view` (the #264 budget runner and #265's ladder).
    """
    shown = P.presented_pairs(view, digest=digest, root=root)
    for session in digest.sessions:
        seq_presented = {}
        for unit in session["units"]:
            if not citable(unit):
                continue
            proofs = (proofs_by_unit.get(id(unit), {}) if proofs_by_unit is not None
                      else valid_proofs(unit, root))
            for symbol, proof in proofs.items():
                if decisions is not None and not decisions.get((id(unit), symbol), True):
                    continue
                refs = [ref for ref in unit["refs"]
                        if (unit["path"], unit_version(unit), ref, symbol) in shown]
                if not refs:
                    continue
                fp = identity(proof)
                history.record_declaration(fp, unit_version(unit))
                for ref in refs:
                    history.record_pair(ref, symbol)
                    seq_presented.setdefault(P._read_rank(ref)[0], set()).add(fp)
        for _seq, fps in seq_presented.items():
            if len(fps) > 1:
                history.record_association(fps)
    for comment in view.get("comments") or ():
        history.record_comment(comment["text"])


# ---- the retry book ------------------------------------------------------------------------


class RetryBook:
    """The attempt rules of #263, as a layer above the presentation policy.

    A usable response (even an empty facts list) completes the attempt and closes every pending
    retry whose information the tick presented. A technical failure leaves the attempt
    incomplete and schedules at most `max_retries` new attempts at the following ticks for the
    same information: pending retries FORCE their re-presentation (`force_triples`). When the
    failures exceed the bound the attempt is ABANDONED and its information is suppressed going
    forward (`suppress_triples`), so retries stop. A pending retry whose information no longer
    verifies anywhere lapses (`lapse_missing`). Errors stay exposed in `events`.
    """

    def __init__(self, max_retries=MAX_RETRIES):
        self.max_retries = max_retries
        self.pending = {}     # info fp -> {"failures": n, "triples": set}
        self.abandoned = set()  # triples whose attempt was abandoned
        self.events = []      # {"tick", "kind", "info", "detail"}

    def on_failure(self, tick, info, triples, detail):
        entry = self.pending.setdefault(info, {"failures": 0, "triples": set()})
        entry["failures"] += 1
        entry["triples"] |= set(triples)
        if entry["failures"] > self.max_retries:
            self.events.append({"tick": tick, "kind": "abandoned", "info": info[:8],
                                "detail": detail})
            self.abandoned |= entry["triples"]
            del self.pending[info]
            return False                       # no more retries for this information
        self.events.append({"tick": tick, "kind": "retry-scheduled", "info": info[:8],
                            "detail": detail, "retry": entry["failures"]})
        return True

    def on_usable(self, tick, presented, empty):
        """A usable response closes every pending retry whose information was presented."""
        for info in list(self.pending):
            if self.pending[info]["triples"] <= set(presented):
                del self.pending[info]
                self.events.append({"tick": tick, "kind": "closed-empty" if empty else "completed",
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
        for info in list(self.pending):
            triples = self.pending[info]["triples"]
            if triples and not (triples & set(presented)):
                self.events.append({"tick": tick, "kind": "retry-lapsed", "info": info[:8],
                                    "detail": "no longer verifiable"})
                del self.pending[info]


# ---- the scenario runner -------------------------------------------------------------------


def run_novelty_scenario(root, steps, repo="sim-repo", reset=None, script=None, days=None):
    """Drive one scenario through the three arms over the product cadence.

    `steps` and `reset` are `prevalidation.run_scenario`'s. `script` is an optional callable
    `(tick, view, history) -> ("ok", candidates) | ("empty",) | ("fail", detail)` simulating the
    proposer's response -- default: the deterministic simulated proposer, always usable.
    `days` maps fold indexes to simulated days advanced before the tick (for the sliding
    window). The proposer tick falls due exactly when the product's gate says it does; when the
    arm's view has no citable entry left, the shared call is declined before any Code Memory
    prompt is built and the native call runs alone -- an identical reread relaunches nothing.
    Returns `{arm: {"rows": [...], "history": stats, "retries": events}}`.
    """
    arms = {}
    for arm in ("systematic", "exact", "novelty"):
        if reset is not None:
            reset()
        digest = Digest()
        stage = CodeMemory(repo)
        history = PresentationHistory(f"{repo}/vibe")
        book = RetryBook()
        now, last_propose = 0, -1
        rows = []
        for index, step in enumerate(steps, 1):
            now = index
            if callable(step):
                step(digest)
            elif isinstance(step, dict):
                digest.absorb(step)
            else:
                P.fold_session(step, root, f"s{index}", digest)
            if days and index in days:
                history.advance(days[index])
            if now - last_propose < CADENCE:
                continue
            last_propose = now
            view, report, record = arm_view(digest, root, history, arm,
                                            force=book.force_triples(),
                                            suppress=book.suppress_triples())
            presented = triples_of(view)
            book.lapse_missing(index, presented)
            row = {"fold": index, "arm": arm,
                   "presented": P.presented_symbols(view),
                   "excerpts": len(view["excerpts"]),
                   "suppressed": report["suppressed_symbols"],
                   "excluded": report["excluded_symbols"]}
            if not view["excerpts"]:
                # The product's gate: no proposal sources, no shared call, no CM prompt built.
                row.update({"outcome": "declined", "prompt_chars": 0, "cm_prompt_built": False,
                            "call": "native-solo", "proposed": 0, "admitted": 0,
                            "refused": {}, "stock": len(stage.facts)})
                rows.append(row)
                continue
            info = info_fp(presented)
            row.update({"prompt_chars": len(P.render_prompt(view, repo)),
                        "cm_prompt_built": True, "call": "shared", "info": info[:8]})
            outcome = script(index, view, history) if script is not None \
                else ("ok", P.simulated_candidates(view, index, digest=digest, root=root))
            kind = outcome[0]
            if kind == "fail":
                retry = book.on_failure(index, info, presented, outcome[1])
                row.update({"outcome": "failure", "error": outcome[1], "retry": retry,
                            "proposed": 0, "admitted": 0, "refused": {},
                            "stock": len(stage.facts)})
                rows.append(row)
                continue
            candidates = outcome[1] if kind == "ok" else []
            stage.workspace = str(root)
            stage.digest = digest
            outcomes = [stage._admit(spec) for spec in candidates]
            refused = Counter(_r for admitted, _r in outcomes if not admitted)
            book.on_usable(index, presented, empty=(kind == "empty" or not candidates))
            record()
            row.update({"outcome": kind, "proposed": len(candidates),
                        "admitted": sum(1 for a, _r in outcomes if a),
                        "refused": dict(refused), "stock": len(stage.facts)})
            rows.append(row)
        arms[arm] = {"rows": rows, "history": history.stats(), "retries": book.events,
                     "stock": len(stage.facts)}
    return arms


# ---- the report scenarios -------------------------------------------------------------------

ROW_KEYS = ("fold", "outcome", "call", "presented", "suppressed", "excluded",
            "prompt_chars", "proposed", "admitted", "refused", "stock", "error", "retry")


def _slim(arms):
    """The per-arm measurements the report keeps: rows, history counters, retry events, stock."""
    return {arm: {"rows": [{k: row.get(k) for k in ROW_KEYS} for row in data["rows"]],
                  "history": data["history"], "retries": data["retries"],
                  "stock": data["stock"]}
            for arm, data in arms.items()}


def _read(root, tmp, name, reads):
    return P.claude_transcript(Path(tmp) / name, root, [{"prompt": "work", "reads": reads}])


A_PY = "def fa():\n    return 1\n\n\ndef fb():\n    return 2\n"
A_PY_V2 = "def fa():\n    return 99\n\n\ndef fb():\n    return 2\n"
B_PY = "def fc():\n    return 3\n"
C_PY = "def fd():\n    return 4\n"
ONE_PY = "def fa():\n    return 1\n"


def scenario_identical_reread(tmp):
    """One transcript re-folded every fold: cold start identical, then the identical reread
    relaunches nothing under exact and novelty (native solo), while systematic re-presents."""
    root = P.write_tree(Path(tmp) / "tree", {"a.py": A_PY, "b.py": B_PY})
    transcript = _read(root, tmp, "s.jsonl", ["a.py", "b.py"])
    return _slim(run_novelty_scenario(root, [transcript] * 8))


def scenario_first_joint_study(tmp):
    """a.py read alone, then a.py and b.py read together for the first time: the unprecedented
    relation between already-seen symbols."""
    root = P.write_tree(Path(tmp) / "tree", {"a.py": A_PY, "b.py": B_PY})
    alone = _read(root, tmp, "s1.jsonl", ["a.py"])
    together = _read(root, tmp, "s2.jsonl", ["a.py", "b.py"])
    return _slim(run_novelty_scenario(root, [alone, alone] + [together] * 6))


def scenario_new_version(tmp):
    """fa edited between ticks and re-read: the new version presented by every arm."""
    root = P.write_tree(Path(tmp) / "tree", {"a.py": A_PY})
    first = _read(root, tmp, "s1.jsonl", ["a.py"])
    (Path(root) / "a.py").write_text(A_PY_V2, encoding="utf-8")
    second = _read(root, tmp, "s2.jsonl", ["a.py"])
    (Path(root) / "a.py").write_text(A_PY, encoding="utf-8")

    def edit(_digest):
        (Path(root) / "a.py").write_text(A_PY_V2, encoding="utf-8")

    def reset():
        (Path(root) / "a.py").write_text(A_PY, encoding="utf-8")

    return _slim(run_novelty_scenario(root, [first, first, edit] + [second] * 5,
                                        reset=reset))


def scenario_new_comment(tmp):
    """A new comment tied to the observations on an already-presented declaration."""
    root = P.write_tree(Path(tmp) / "tree", {"a.py": ONE_PY})
    first = P.complete_session("k1", root, "a.py")
    commented = P.complete_session("k2", root, "a.py")
    commented["units"][0]["comments"] = [
        {"text": "fa is the entry point", "refs": list(commented["units"][0]["refs"])}]
    return _slim(run_novelty_scenario(root, [first, first] + [commented] * 6))


def scenario_direct_vs_full_context(tmp):
    """Past association A-B, then a first joint study A-C: direct context measured separately
    from full context."""
    root = P.write_tree(Path(tmp) / "tree", {"a.py": ONE_PY, "b.py": B_PY, "c.py": C_PY})
    ab = _read(root, tmp, "s1.jsonl", ["a.py", "b.py"])
    ac = _read(root, tmp, "s2.jsonl", ["a.py", "c.py"])
    return _slim(run_novelty_scenario(root, [ab, ab] + [ac] * 6))


def _mechanism_script(tick, view, history):
    """A proposer answering a DISTINCT mechanism (description) on the same proofs each tick."""
    candidates = []
    for entry in view["excerpts"]:
        for region in P.entry_regions(entry):
            for symbol in region.get("symbols") or ():
                ref = P.ref_for_symbol(view, entry, region, symbol)
                if ref is None:
                    continue
                claim = f"mechanism number {tick} about {symbol}"
                candidate_id = f"m{tick}-{symbol}"
                if candidate_id in {candidate["id"] for candidate in candidates}:
                    candidate_id = f"{candidate_id}-{len(candidates)}"
                candidates.append({"id": candidate_id, "claim": claim, "injection": claim,
                                   "sources": [{"ref": ref, "symbol": symbol}],
                                   "detector": {"kind": "proof"}})
    return ("ok", candidates)


def scenario_distinct_mechanism(tmp):
    """A distinct mechanism on the same proofs: admitted under systematic, never proposed under
    exact/novelty on an identical reread, and riding a new comment under novelty."""
    root = P.write_tree(Path(tmp) / "tree", {"a.py": ONE_PY})
    transcript = _read(root, tmp, "s.jsonl", ["a.py"])
    out = {"identical_reread": _slim(run_novelty_scenario(
        root, [transcript] * 8, script=_mechanism_script))}
    first = P.complete_session("k1", root, "a.py")
    commented = P.complete_session("k2", root, "a.py")
    commented["units"][0]["comments"] = [
        {"text": "fa is the entry point", "refs": list(commented["units"][0]["refs"])}]
    out["new_comment"] = _slim(run_novelty_scenario(
        root, [first, first] + [commented] * 6, script=_mechanism_script))
    return out


def scenario_retries(tmp):
    """The retry book: always failing, failing then usable, usable empty, and lapsing on edit."""
    root = P.write_tree(Path(tmp) / "tree", {"a.py": ONE_PY})
    transcript = _read(root, tmp, "s.jsonl", ["a.py"])

    def always_fail(tick, view, history):
        return ("fail", "timeout")

    def fail_once(tick, view, history):
        if tick == 2:
            return ("fail", "timeout")
        return ("ok", P.simulated_candidates(view, tick))

    def always_empty(tick, view, history):
        return ("empty",)

    def edit(_digest):
        (Path(root) / "a.py").write_text("def fa():\n    return 42\n", encoding="utf-8")

    def reset():
        (Path(root) / "a.py").write_text(ONE_PY, encoding="utf-8")

    return {
        "always_fail": _slim(run_novelty_scenario(root, [transcript] * 11,
                                                    script=always_fail)),
        "fail_then_usable": _slim(run_novelty_scenario(root, [transcript] * 11,
                                                         script=fail_once)),
        "usable_empty": _slim(run_novelty_scenario(root, [transcript] * 11,
                                                     script=always_empty)),
        "lapses_on_edit": _slim(run_novelty_scenario(
            root, [transcript, transcript, edit] + [transcript] * 8,
            reset=reset, script=always_fail)),
    }


def scenario_sliding_window(tmp):
    """91 simulated days between ticks: the window forgets and repetition alone no longer
    suppresses -- the exact arm presents again."""
    root = P.write_tree(Path(tmp) / "tree", {"a.py": ONE_PY})
    transcript = _read(root, tmp, "s.jsonl", ["a.py"])
    return _slim(run_novelty_scenario(root, [transcript] * 8, days={4: 91}))


def scenario_history_bounds(tmp):
    """The bounded shared history, measured directly: cap eviction, sliding window, erase, and
    cross-checkout consultation with local validation."""
    out = {"defaults": {"max_fingerprints": MAX_FINGERPRINTS, "max_age_days": MAX_AGE_DAYS,
                        "max_retries": MAX_RETRIES}}
    history = PresentationHistory("repo/vibe", max_fingerprints=5)
    for index in range(7):
        history.record_declaration(f"fp{index}")
    out["cap_eviction"] = {"recorded": 7, "kept": sorted(history.declarations),
                           "max_fingerprints": 5}
    history = PresentationHistory("repo/vibe", max_age_days=2)
    history.record_declaration("fpA")
    history.advance(3)
    out["sliding_window"] = {"max_age_days": 2, "advanced": 3,
                             "remaining": sorted(history.declarations)}
    history.erase()
    out["erase"] = history.stats()
    # Cross-checkout: one shared history, three roots.
    root1 = P.write_tree(Path(tmp) / "r1", {"a.py": ONE_PY})
    root2 = P.write_tree(Path(tmp) / "r2", {"a.py": ONE_PY})
    root3 = P.write_tree(Path(tmp) / "r3", {"a.py": "def fa():\n    return 2\n"})
    shared = PresentationHistory("repo/vibe")
    digest = Digest()
    digest.absorb(P.complete_session("x1", root1, "a.py"))
    _v, _r, record = arm_view(digest, root1, shared, "exact")
    record()
    consulted = {}
    for name, root in (("same_bytes", root2), ("different_bytes", root3)):
        digest = Digest()
        digest.absorb(P.complete_session("x2", root, "a.py"))
        view, report, _rec = arm_view(digest, root, shared, "exact")
        consulted[name] = {"presented": sorted(P.presented_symbol_names(view)),
                           "suppressed": report["suppressed_symbols"]}
    data1 = (Path(root1) / "a.py").read_bytes()
    proof1, _reason = resolve_symbol(root1, "a.py", data1, "fa")
    fp = identity(proof1)
    consulted["direct_consultation"] = {
        "verifies_on_learned_root": shared.presented(fp, root1, proof1),
        "verifies_on_other_root": shared.presented(fp, root3, proof1)}
    out["cross_checkout"] = consulted
    return out


# ---- the catalogue, scoped to what the view shows -------------------------------------------


def catalogue_for_view(stage, digest, root, view):
    """The product's proposer catalogue, scoped to the identities `view` still shows.

    `proposer_catalogue` is a listing, not a selection: it offers every entry this checkout still
    proves, so a claim learned from code the current prompt no longer shows keeps naming its
    symbols -- a suppressed symbol comes back as a catalogue mention, sometimes ambiguously.
    Scoped to the view, an entry stays only when every proof it was admitted with is exactly what
    the prompt shows now: the same declaration identity for a symbol proof, the same file version
    for a file proof. A partial window shows the declarations it lists, so it matches on path and
    symbol alone. The product's own filters (injectable, deliverable, contract valid) still apply.
    """
    units_by_key = {}
    for session in digest.sessions:
        for unit in session["units"]:
            if citable(unit):
                units_by_key.setdefault((unit["path"], unit_version(unit)), []).append(unit)
    shown_identities, shown_files, partial_paths = {}, {}, set()
    for entry in view.get("excerpts") or ():
        path = entry.get("path") or ""
        version = entry.get("version") or ""
        if "fragments" in entry:
            partial_paths.add(path)
        else:
            shown_files.setdefault(path, set()).add(version)
        for unit in units_by_key.get((path, version), ()):
            proofs = valid_proofs(unit, root)
            for symbol in P.entry_symbols(entry):
                proof = proofs.get(symbol)
                if proof is not None:
                    shown_identities.setdefault((path, symbol), set()).add(identity(proof))
    out = []
    for fact in stage.facts.values():
        if not (fact.injectable() and deliverable_proofs(fact) and stage.contract_valid(fact)):
            continue
        proofs = fact.spec.get("proof") or []
        if any(not _proof_shown(proof, shown_identities, shown_files, partial_paths)
               for proof in proofs):
            continue
        out.append({"id": fact.id, "claim": fact.claim})
    return out


def _proof_shown(proof, shown_identities, shown_files, partial_paths):
    """Whether one admitted proof is exactly what the view shows now."""
    path = proof.get("path") or ""
    symbol = proof.get("symbol")
    if symbol is not None:
        return identity(proof) in shown_identities.get((path, symbol), set())
    if path in partial_paths:
        return True
    version = (proof.get("sha256") or "")[:P.VERSION_CHARS]
    return version in shown_files.get(path, set())


def scenario_witness_equivalence(tmp):
    """The systematic arm against #262's prevalidated witness: identical views."""
    root = P.write_tree(Path(tmp) / "tree", {"a.py": A_PY, "b.py": B_PY})
    digest = Digest()
    digest.absorb(P.complete_session("w1", root, "a.py"))
    digest.absorb(P.complete_session("w2", root, "b.py"))
    history = PresentationHistory("repo/vibe")
    view, report, _record = arm_view(digest, root, history, "systematic")
    witness, witness_report = P.prevalidated_view(digest, root)
    return {"identical_views": view == witness,
            "systematic_prompt_chars": len(P.render_prompt(view)),
            "witness_prompt_chars": len(P.render_prompt(witness)),
            "suppressed": report["suppressed_symbols"],
            "witness_suppressed": witness_report["suppressed_symbols"]}


def run_all(tmp):
    """Run every scenario once and return the consolidated measurements for the report."""
    tmp = Path(tmp)
    return {
        "identical_reread": scenario_identical_reread(tmp / "reread"),
        "first_joint_study": scenario_first_joint_study(tmp / "joint"),
        "new_version": scenario_new_version(tmp / "version"),
        "new_comment": scenario_new_comment(tmp / "comment"),
        "direct_vs_full_context": scenario_direct_vs_full_context(tmp / "context"),
        "distinct_mechanism": scenario_distinct_mechanism(tmp / "mechanism"),
        "retries": scenario_retries(tmp / "retries"),
        "sliding_window": scenario_sliding_window(tmp / "window"),
        "history_bounds": scenario_history_bounds(tmp / "bounds"),
        "witness_equivalence": scenario_witness_equivalence(tmp / "witness"),
    }


def main():
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        report = run_all(tmp)
        print(json.dumps(report, indent=1, default=str))
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(main())
