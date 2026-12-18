"""The compression, budget and deferral measurement of #264, on the prevalidated replay of #262.

Spec #122 (decision of 18 December) asks, on the same observations and without modifying the
selection, to compare the prevalidated rendering against compact renderings, then to isolate a
budget experiment on the rendered Code Memory context, then to simulate the priority, compact
rendering and deferral rules. This module is that simulation. It reuses #262's module for
fixtures, the validity check and the view building (`prevalidated_view` and its `keep` hook),
and #263's history for the novelty signals the priority order reads. No model is called, no
product module is modified, and everything simulated here is experiment-only.

Three experiments, isolated one variable at a time (#130's variants H and I, #191's warning
that representation changes carry fixed overhead and must be measured net):

1. `dedup_view` -- the witness rendering against a rendering that DEDUPLICATES shared excerpts:
   when two catalogue entries (distinct versions of one path) render the same outermost
   declaration under the same proof fingerprint, the later entry keeps the symbol name, its
   refs and a `shared` marker naming the entry holding the text, and drops the duplicated text.
   Order, refs, qualified names, sessions and comments are untouched; admission still resolves
   evidence from the digest, never from the prompt. Partial-read fragments are not deduplicated
   (their window text is the observation) -- the remaining overlap is measured and documented,
   as are distinct versions whose declarations changed (different fingerprints, both texts kept).

2. `budget_view` -- a second, separate experiment on the RENDERED Code Memory context: the
   witness against budgets of 4 000, 8 000 and 16 000 tokens, counted with the product's own
   `code_memory_tokens` ((chars + 3) // 4) over `digest_sections(view)` -- the CM part of the
   prompt, instructions excluded. When the CM part exceeds the budget, whole catalogue entries
   (groups) are dropped lowest-priority first, so indispensable sources stay together.

3. The priority order and the deferral book. Priority, most important first, read from the
   digest's structure and #263's history, never from the model's output: relations lighted by an
   unseen comment, unprecedented associations (first joint study), new declarations, declarations
   modified then reread (known name, new fingerprint), then old relevant context. A group that
   alone exceeds the budget gets a COMPACT rendering -- indispensable declarations, signatures
   and attested refs, bodies replaced by signature lines; no summary serves as proof: the
   symbols list and refs stay exact and admission still verifies proofs from the digest. A group
   that still does not fit is DEFERRED without being counted as presented (the history records
   only what was presented). The book holds refs, fingerprints and names only -- no second code
   stock. Each deferral raises the group's priority (boost); a new valid version reread between
   two cycles re-qualifies the declaration; a deferral whose refs all left the eight-session
   window EXPIRES, and an expired deferral never presented is a lost occasion. Deferrals,
   expirations, requalifications and lost occasions are counted per cycle.

`run_compression_scenario` drives one scenario through the arms over the product cadence and
returns per-tick rows separating cold start (first tick) from later cycles: excerpt chars, CM
part chars, total prompt chars, token estimates with their method, presented / compacted /
deferred / expired counts, simulated proposals, admissions and refusals, and reference
resolution checks.
"""
import json
from collections import Counter
from pathlib import Path

import code_memory_novelty as N
import code_memory_prevalidation as P
from tokeneconomizer.code_memory.digest import Digest, citable
from tokeneconomizer.code_memory.distiller import digest_sections
from tokeneconomizer.code_memory.proof import declarations_of, outermost
from tokeneconomizer.code_memory.stage import CodeMemory, code_memory_tokens

CADENCE = P.CADENCE
BUDGET_VARIANTS = (4_000, 8_000, 16_000)     # tokens, the arbitrage's three budgets
TOKEN_METHOD = "code_memory_tokens: (chars + 3) // 4 over digest_sections(view) (CM part)"

# Priority classes, most important first -- the arbitrage's order.
COMMENT_RELATION = 0     # relations éclairées par commentaire (an unseen comment tied to refs)
NEW_ASSOCIATION = 1      # associations inédites (first joint study in a work sequence)
NEW_DECLARATION = 2      # nouvelles déclarations (fingerprint never presented, unknown name)
MODIFIED_REREAD = 3      # déclarations modifiées puis relues (known name, new fingerprint)
OLD_CONTEXT = 4          # ancien contexte pertinent (everything already presented)
CLASS_NAMES = ("comment-relation", "new-association", "new-declaration",
               "modified-reread", "old-context")


def _compact(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def cm_part(view):
    """The Code Memory part of the prompt: what `digest_sections` renders of the view."""
    return digest_sections(view)


def excerpt_chars(view):
    return len(_compact(view["excerpts"]))


def prompt_tokens(view, repo="sim-repo"):
    """Token estimate of the whole prompt and of its CM part, with the method named."""
    prompt = P.render_prompt(view, repo)
    return {"prompt_chars": len(prompt), "cm_chars": len(cm_part(view)),
            "excerpt_chars": excerpt_chars(view),
            "prompt_tokens": code_memory_tokens(prompt),
            "cm_tokens": code_memory_tokens(cm_part(view)), "method": TOKEN_METHOD}


# ---- experiment 1: deduplicating shared excerpts ---------------------------------------------


def _entry_members(digest, root):
    """Citable units grouped by (path, version) as the catalogue groups them, in view order."""
    groups = {}
    for session in digest.sessions:
        for unit in session["units"]:
            if not citable(unit):
                continue
            groups.setdefault((unit["path"], N.unit_version(unit)), []).append(unit)
    return groups


def _outermost_texts(unit, proofs):
    """{outermost symbol: (text, fingerprint)} of one complete-read unit, at the granularity the
    rendering's text uses (#262 named the same limit: text is cut at outermost declarations)."""
    content = unit.get("content")
    if not isinstance(content, str):
        return {}
    declarations, _reason = declarations_of(unit["path"], content.encode("utf-8"))
    out = {}
    for declaration in outermost(declarations):
        symbol = declaration["symbol"]
        proof = proofs.get(symbol)
        if proof is not None:
            out[symbol] = (declaration["content"], N._fp(proof))
    return out


def dedup_view(digest, root, keep=None):
    """The prevalidated witness rendering (optionally filtered by `keep`), then shared excerpts
    deduplicated -- see `apply_dedup`. Kept as the #264 entry point."""
    view, witness_report = P.prevalidated_view(digest, root, keep=keep)
    view, report = apply_dedup(view, digest, root)
    report["witness_excluded_symbols"] = witness_report["excluded_symbols"]
    return view, report


def apply_dedup(view, digest, root):
    """Deduplicate shared excerpts on an ALREADY-BUILT view -- the composition hook the
    consolidation ladder of #265 uses to stack compression on any selection.

    The view keeps order, refs, qualified names, sessions, comments and counts; an entry whose
    outermost declaration was already rendered under the same fingerprint in an earlier entry
    drops that text and carries a `shared` marker (symbol, fingerprint, the entry index holding
    the text). Text removal starts from the entry's ALREADY FILTERED rendering, so a selection
    that suppressed symbols upstream (novelty, budget) is never undone here. If that rendering
    can no longer be attributed unambiguously, its text is withheld and counted rather than
    rebuilt from unfiltered bytes. Partial-read fragments are left intact -- their window text
    is the observation -- and the report measures the overlap that remains, plus the distinct-
    version texts kept because their fingerprints differ.
    """
    groups = _entry_members(digest, root)
    rendered = {}          # fp -> index of the entry holding the text
    report = {"entries": [], "shared_symbols": 0, "chars_before": 0, "chars_after": 0,
              "partial_overlap_chars": 0, "distinct_version_texts_kept": 0,
              "dedup_text_withheld": 0, "dedup_text_reasons": {}}
    path_symbols = {}      # path -> {symbol: [entry indexes rendering its text]}
    for index, entry in enumerate(view["excerpts"]):
        before = len(_compact(entry))
        members = groups.get((entry["path"], entry["version"]), [])
        whole = next((u for u in members if not u.get("partial")), None)
        shared = []
        if whole is not None:
            proofs = N.valid_proofs(whole, root)
            texts = _outermost_texts(whole, proofs)
            entry_symbols = set(P.entry_symbols(entry))
            for symbol, (text, fp) in texts.items():
                if symbol not in entry_symbols:
                    continue                    # suppressed upstream: never re-added here
                path_symbols.setdefault(entry["path"], {}).setdefault(symbol, []).append(index)
                if fp in rendered:
                    shared.append({"symbol": symbol, "fp": fp[:8],
                                   "text_in_entry": rendered[fp]})
                    report["shared_symbols"] += 1
                else:
                    rendered[fp] = index
            if shared:
                # Remove spans from the filtered rendering, never from the unfiltered unit.
                projected, status = P.drop_rendered_declarations(
                    entry["path"], entry.get("text") or "", entry_symbols,
                    {item["symbol"] for item in shared})
                entry["text"] = projected
                if isinstance(status, str):
                    report["dedup_text_withheld"] += 1
                    reasons = report["dedup_text_reasons"]
                    reasons[status] = reasons.get(status, 0) + 1
                entry["shared"] = shared
        else:
            # Partial-only entry: fragments keep their window text. Measure the overlap with
            # complete-read texts of the same path as the redundancy dedup leaves in place.
            complete_text = "".join(
                region.get("text") or ""
                for other in view["excerpts"]
                if other["path"] == entry["path"] and other is not entry
                for region in P.entry_regions(other))
            for fragment in P.entry_regions(entry):
                window = fragment.get("text") or ""
                report["partial_overlap_chars"] += sum(
                    len(line) for line in window.splitlines() if line in complete_text)
        report["chars_before"] += before
        report["chars_after"] += len(_compact(entry))
        report["entries"].append({"path": entry["path"], "version": entry["version"],
                                  "shared": [s["symbol"] for s in shared],
                                  "chars_before": before, "chars_after": len(_compact(entry))})
    # Distinct versions: a symbol rendered in two entries of one path whose fingerprints differ
    # keeps both texts -- count those, they are the redundancy dedup correctly leaves alone.
    for path, symbols in path_symbols.items():
        for symbol, indexes in symbols.items():
            if len(indexes) > 1:
                entries = [view["excerpts"][i] for i in indexes]
                if not any("shared" in e and any(s["symbol"] == symbol
                                                for s in e["shared"]) for e in entries):
                    report["distinct_version_texts_kept"] += 1
    return view, report


# ---- the priority order ----------------------------------------------------------------------


def priority_classes(digest, root, history, boosts=None):
    """The priority class of every (unit, symbol) valid declaration, from the digest's structure
    and #263's history -- consulted by declaration identity, the key that history records under.
    `boosts` maps catalogue keys (path, version) to deferral boosts: each
    deferral raises the group's priority by one class."""
    boosts = boosts or {}
    out = {}
    for session in digest.sessions:
        seq_sets = N.sequence_fps(session, root)
        for unit in session["units"]:
            if not citable(unit):
                continue
            proofs = N.valid_proofs(unit, root)
            refs = set(unit["refs"])
            unseen_comment = any(not history.seen_comment(c["text"])
                                 and refs.intersection(c.get("refs") or ())
                                 for c in unit.get("comments") or ())
            known_names = {symbol for (_ref, symbol) in history.pairs}
            for symbol, proof in proofs.items():
                fp = N.identity(proof)
                if unseen_comment:
                    cls = COMMENT_RELATION
                elif any(fp in fps and len(fps) > 1 and not history.seen_association(fps)
                         for fps in seq_sets.values()):
                    cls = NEW_ASSOCIATION
                elif fp not in history.declarations:
                    cls = MODIFIED_REREAD if symbol in known_names else NEW_DECLARATION
                else:
                    cls = OLD_CONTEXT
                boost = boosts.get((unit["path"], N.unit_version(unit)), 0)
                out[(id(unit), symbol)] = max(0, cls - boost)
    return out


# ---- the deferral book -----------------------------------------------------------------------


class DeferralBook:
    """The deferral book of the arbitrage: refs, fingerprints and names only -- no second code
    stock. Each deferral raises the group's priority (boost); a new valid version reread between
    two cycles is counted as a reread event; a deferral whose refs all left the eight-session
    window expires, and an expired deferral never presented since is a lost occasion."""

    def __init__(self):
        self.entries = {}     # (path, version) -> {refs, fps, names, deferred_at, boost, presented}
        self.counts = Counter()   # deferred / presented_after_deferral / reread / expired / lost

    def defer(self, entry, tick):
        key = (entry["path"], entry["version"])
        record = self.entries.setdefault(key, {"refs": set(), "fps": set(), "names": set(),
                                               "deferred_at": tick, "boost": 0,
                                               "presented": False})
        record["refs"].update(ref for region in P.entry_regions(entry)
                              for ref in (region.get("refs") or entry.get("refs") or ()))
        record["names"].update(P.entry_symbols(entry))
        record["boost"] += 1
        record["deferred_at"] = tick
        self.counts["deferred"] += 1
        return key

    def note_fps(self, key, fps):
        if key in self.entries:
            self.entries[key]["fps"].update(fp[:8] for fp in fps)

    def boosts(self):
        return {key: record["boost"] for key, record in self.entries.items()}

    def mark_presented(self, key):
        record = self.entries.get(key)
        if record is not None and not record["presented"]:
            record["presented"] = True
            self.counts["presented_after_deferral"] += 1

    def note_rereads(self, digest, root, tick):
        """A new valid version reread between two cycles: a deferred name observed again under a
        valid proof whose fingerprint the deferral does not hold -- a NEW version of the
        declaration -- counted once per new version; the new observation is presented under the
        normal priority rules (modified-reread)."""
        deferred = {name: record for record in self.entries.values() for name in record["names"]}
        if not deferred:
            return []
        events = []
        for session in digest.sessions:
            for unit in session["units"]:
                if not citable(unit):
                    continue
                for symbol, proof in N.valid_proofs(unit, root).items():
                    record = deferred.get(symbol)
                    if record is None:
                        continue
                    fp = N._fp(proof)[:8]
                    if fp in record["fps"] or set(unit["refs"]) <= record["refs"]:
                        continue
                    record["fps"].add(fp)
                    events.append({"tick": tick, "symbol": symbol, "path": unit["path"],
                                   "fp": fp})
                    self.counts["reread"] += 1
        return events

    def expire(self, digest, tick):
        """Expiration at the exit of the eight-session window: a deferral whose refs no longer
        appear in any retained session expires; never presented since, it is a lost occasion."""
        live_refs = {ref for session in digest.sessions for unit in session["units"]
                     for ref in unit["refs"]}
        expired = []
        for key in list(self.entries):
            record = self.entries[key]
            if record["refs"] and not (record["refs"] & live_refs):
                expired.append({"tick": tick, "path": key[0], "version": key[1],
                                "presented": record["presented"]})
                if not record["presented"]:
                    self.counts["lost_occasions"] += 1
                self.counts["expired"] += 1
                del self.entries[key]
        return expired

    def stats(self):
        return dict(self.counts)


# ---- experiment 2+3: budget, priority, compact rendering, deferral ----------------------------


def _signature(text):
    """The signature line of a declaration: its first line -- what a compact rendering shows
    instead of the body. Presentational only; no summary serves as proof."""
    return (text or "").splitlines()[0] if text else ""


def _compact_entry(entry):
    """Compact every presented region of an entry, preserving its fragment shape."""
    for region in P.entry_regions(entry):
        blocks = [block for block in (region.get("text") or "").split("\n\n") if block.strip()]
        region["text"] = "\n".join(_signature(block) for block in blocks)
    entry["compact"] = True


def budget_view(digest, root, history, book, budget_tokens, tick, repo="sim-repo",
                base_keep=None):
    """The prevalidated rendering under a token budget on the CM part, with the priority order,
    the compact rendering and the deferral book.

    Returns `(view, report)`. Entries are considered in priority order (the arbitrage's order,
    catalogue order within a class) and accepted while the CM part fits -- whole entries, so
    indispensable sources stay together and the catalogue order is preserved. An entry that does
    not fit in the remaining budget gets its COMPACT rendering tried (each region's bodies
    replaced by signature lines, symbols and refs exact -- no summary serves as proof, admission still
    verifies proofs from the digest); an entry that still does not fit is DEFERRED -- recorded in
    the book, excluded from the view, and NOT counted as presented. Comments prove nothing
    alone: they only raise priority.

    The root is constant within one tick (edits land between ticks, as steps), so the validity
    check and the proof resolution are memoized per unit for the duration of the call -- the
    greedy fill rebuilds the view once per candidate, and re-verifying every proof on every
    rebuild would measure the simulation's own cost instead of the rendering's.
    """
    check_unit_original = P.check_unit
    valid_proofs_original = N.valid_proofs
    check_cache, proofs_cache = {}, {}

    def cached_check(unit, root_):
        if id(unit) not in check_cache:
            check_cache[id(unit)] = check_unit_original(unit, root_)
        return check_cache[id(unit)]

    def cached_proofs(unit, root_):
        if id(unit) not in proofs_cache:
            proofs_cache[id(unit)] = valid_proofs_original(unit, root_)
        return proofs_cache[id(unit)]

    P.check_unit = cached_check
    N.valid_proofs = cached_proofs
    try:
        return _budget_view(digest, root, history, book, budget_tokens, tick, repo,
                            base_keep=base_keep)
    finally:
        P.check_unit = check_unit_original
        N.valid_proofs = valid_proofs_original


def _budget_view(digest, root, history, book, budget_tokens, tick, repo="sim-repo", base_keep=None):
    boosts = book.boosts()
    classes = priority_classes(digest, root, history, boosts)
    groups = _entry_members(digest, root)

    def entry_class(entry):
        best = OLD_CONTEXT
        for unit in groups.get((entry["path"], entry["version"]), []):
            for symbol in N.valid_proofs(unit, root):
                best = min(best, classes.get((id(unit), symbol), OLD_CONTEXT))
        return best

    def build(drop=(), compact=()):
        drop, compact = set(drop), set(compact)

        def keep(unit, symbol):
            if unit.get("partial") and symbol not in (unit.get("symbols") or {}):
                return False                    # visible text without a captured proof stays out
            if base_keep is not None and not base_keep(unit, symbol):
                return False                    # an upstream selection (novelty) stays applied
            return (unit["path"], N.unit_version(unit)) not in drop

        view, _base_report = P.prevalidated_view(digest, root, keep=keep)
        for entry in view["excerpts"]:
            if (entry["path"], entry["version"]) in compact:
                _compact_entry(entry)
        return view

    def fits(view):
        return code_memory_tokens(cm_part(view)) <= budget_tokens

    report = {"budget_tokens": budget_tokens, "method": TOKEN_METHOD, "deferred": [],
              "compacted": [], "rereads": [], "expired": [], "priority_order": CLASS_NAMES}
    report["rereads"] = book.note_rereads(digest, root, tick)
    report["expired"] = book.expire(digest, tick)

    full = build()
    if fits(full):
        view = full
    else:
        # Greedy fill in priority order; the view keeps catalogue order regardless.
        ordered = sorted(full["excerpts"], key=entry_class)
        accepted, compacted, deferred = [], set(), []
        all_keys = {(e["path"], e["version"]) for e in full["excerpts"]}

        def trial_view(keys, compact_keys):
            return build(drop=all_keys - set(keys), compact=compact_keys)

        for entry in ordered:
            key = (entry["path"], entry["version"])
            trial = accepted + [key]
            if fits(trial_view(trial, compacted)):
                accepted.append(key)
                continue
            if fits(trial_view(trial, compacted | {key})):
                accepted.append(key)
                compacted.add(key)
                report["compacted"].append({"path": key[0], "version": key[1],
                                            "class": CLASS_NAMES[entry_class(entry)]})
                continue
            deferred.append(key)
            book.defer(entry, tick)
            book.note_fps(key, [N._fp(p) for u in groups.get(key, [])
                               for p in N.valid_proofs(u, root).values()])
            report["deferred"].append({"path": key[0], "version": key[1], "tick": tick,
                                       "class": CLASS_NAMES[entry_class(entry)]})
        view = trial_view(accepted, compacted)
    for entry in view["excerpts"]:
        book.mark_presented((entry["path"], entry["version"]))
    report["cm_tokens"] = code_memory_tokens(cm_part(view))
    report["cm_chars"] = len(cm_part(view))
    report["excerpt_chars"] = excerpt_chars(view)
    report["presented_symbols"] = P.presented_symbols(view)
    report["book"] = book.stats()
    return view, report


# ---- the scenario runner ---------------------------------------------------------------------


def run_compression_scenario(root, steps, repo="sim-repo", reset=None, modes=None):
    """Drive one scenario through the arms over the product cadence.

    `modes` names the arms: "witness" (the prevalidated rendering), "dedup" (shared excerpts
    deduplicated), and "budget:<tokens>" (the budget experiment with priority, compact rendering
    and deferral). Each arm keeps its own history (#263's) and deferral book across ticks.
    Returns `{mode: {"rows": [...], "history": stats, "book": stats}}`; each row separates cold
    start (`"cold": true` on the first tick) from later cycles and carries excerpt chars, CM part
    chars, total prompt chars, token estimates with their method, presented / compacted /
    deferred / expired counts, simulated proposals, admissions, refusals, and the reference
    resolution check (every cited ref resolves through `digest.evidence`).
    """
    modes = modes or ["witness", "dedup"] + [f"budget:{b}" for b in BUDGET_VARIANTS]
    arms = {}
    for mode in modes:
        if reset is not None:
            reset()
        digest = Digest()
        stage = CodeMemory(repo)
        history = N.PresentationHistory(f"{repo}/vibe")
        book = DeferralBook()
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
            if now - last_propose < CADENCE:
                continue
            last_propose = now
            if mode == "witness":
                view, extra = P.prevalidated_view(digest, root)
            elif mode == "dedup":
                view, extra = dedup_view(digest, root)
            else:
                budget = int(mode.split(":", 1)[1])
                view, extra = budget_view(digest, root, history, book, budget, index, repo)
            metrics = prompt_tokens(view, repo)
            row = {"fold": index, "mode": mode, "cold": not rows,
                   "call": "shared" if view["excerpts"] else "native-solo",
                   "cm_prompt_built": bool(view["excerpts"]),
                   "presented": P.presented_symbols(view),
                   "excerpts": len(view["excerpts"]), **metrics}
            if mode == "dedup":
                row.update({"shared_symbols": extra["shared_symbols"],
                            "dedup_chars_saved": extra["chars_before"] - extra["chars_after"],
                            "partial_overlap_chars": extra["partial_overlap_chars"]})
            elif mode.startswith("budget:"):
                row.update({"compacted": len(extra["compacted"]),
                            "deferred": len(extra["deferred"]), "expired": len(extra["expired"]),
                            "rereads": len(extra["rereads"]),
                            "deferred_detail": extra["deferred"],
                            "compacted_detail": extra["compacted"], "book": extra["book"]})
            if not view["excerpts"]:
                row.update({"outcome": "declined", "proposed": 0, "admitted": 0, "refused": {},
                            "ref_resolution": "no-citations", "stock": len(stage.facts)})
                rows.append(row)
                continue
            candidates = P.simulated_candidates(view, index, digest=digest, root=root)
            stage.workspace = str(root)
            stage.digest = digest
            outcomes = [stage._admit(spec) for spec in candidates]
            refused = Counter(_r for admitted, _r in outcomes if not admitted)
            # Reference resolution: every cited (ref, symbol) resolves through the digest.
            unresolved = []
            for spec in candidates:
                for source in spec.get("sources") or ():
                    _contract, _session, _origin, reason = digest.evidence(source, str(root))
                    if reason is not None:
                        unresolved.append({"ref": source.get("ref"),
                                           "symbol": source.get("symbol"), "reason": reason})
            row.update({"outcome": "ok", "proposed": len(candidates),
                        "admitted": sum(1 for a, _r in outcomes if a),
                        "refused": dict(refused),
                        "ref_resolution": "all-resolved" if not unresolved else unresolved,
                        "stock": len(stage.facts)})
            # Record what was presented in #263's history (deferred groups are NOT recorded).
            N.record_view(digest, root, history, view)
            rows.append(row)
        arms[mode] = {"rows": rows, "history": history.stats(), "book": book.stats()}
    return arms


SMALL_V1 = "def fa():\n    return 1\n\n\ndef fb():\n    return 2\n"
SMALL_V2 = "def fa():\n    return 99\n\n\ndef fb():\n    return 2\n"
BIG_BODY = "\n".join(f"    step_{j} = compute({j})" for j in range(40))
BIG_V1 = f"def fa():\n    return 1\n\n\ndef fb():\n{BIG_BODY}\n    return step_0\n"
BIG_V2 = f"def fa():\n    return 99\n\n\ndef fb():\n{BIG_BODY}\n    return step_0\n"


# ---- the report scenarios -------------------------------------------------------------------

ROW_KEYS = ("fold", "cold", "outcome", "call", "presented", "excerpts", "excerpt_chars",
            "cm_chars", "prompt_chars", "cm_tokens", "prompt_tokens", "method", "proposed",
            "admitted", "refused", "ref_resolution", "stock", "shared_symbols",
            "dedup_chars_saved", "partial_overlap_chars", "compacted", "deferred", "expired",
            "rereads", "book", "deferred_detail", "compacted_detail")


def _slim(arms):
    return {mode: {"rows": [{k: row.get(k) for k in ROW_KEYS} for row in data["rows"]],
                   "history": data["history"], "book": data["book"]}
            for mode, data in arms.items()}


def _edit_timeline(tmp, name, v1, v2):
    """V1 read at folds 1-2, edited at fold 3, V2 read at folds 4-8 -- ticks at 2, 5, 8."""
    root = P.write_tree(Path(tmp) / "tree", {name: v1})
    first = P.claude_transcript(Path(tmp) / "s1.jsonl", root, [{"prompt": "w", "reads": [name]}])
    (Path(root) / name).write_text(v2, encoding="utf-8")
    second = P.claude_transcript(Path(tmp) / "s2.jsonl", root, [{"prompt": "w", "reads": [name]}])
    (Path(root) / name).write_text(v1, encoding="utf-8")

    def edit(_digest):
        (Path(root) / name).write_text(v2, encoding="utf-8")

    def reset():
        (Path(root) / name).write_text(v1, encoding="utf-8")

    return root, [first, first, edit] + [second] * 5, reset


def scenario_dedup_small_body(tmp):
    """Tiny shared body across two versions: the dedup marker costs more than the text saved."""
    root, steps, reset = _edit_timeline(tmp, "a.py", SMALL_V1, SMALL_V2)
    arms = _slim(run_compression_scenario(root, steps, reset=reset, modes=["witness", "dedup"]))
    digest = Digest()
    P.fold_session(steps[0], root, "s1", digest)
    P.fold_session(steps[0], root, "s2", digest)
    (Path(root) / "a.py").write_text(SMALL_V2, encoding="utf-8")
    for index in range(4, 9):
        P.fold_session(steps[3], root, f"s{index}", digest)
    _view, report = dedup_view(digest, root)
    arms["dedup_report"] = {k: report[k] for k in ("shared_symbols", "chars_before",
                                                   "chars_after", "distinct_version_texts_kept",
                                                   "partial_overlap_chars")}
    return arms


def scenario_dedup_big_body(tmp):
    """~1 Ko shared body across two versions: the same dedup saves real characters."""
    root, steps, reset = _edit_timeline(tmp, "a.py", BIG_V1, BIG_V2)
    arms = _slim(run_compression_scenario(root, steps, reset=reset, modes=["witness", "dedup"]))
    digest = Digest()
    P.fold_session(steps[0], root, "s1", digest)
    P.fold_session(steps[0], root, "s2", digest)
    (Path(root) / "a.py").write_text(BIG_V2, encoding="utf-8")
    for index in range(4, 9):
        P.fold_session(steps[3], root, f"s{index}", digest)
    _view, report = dedup_view(digest, root)
    arms["dedup_report"] = {k: report[k] for k in ("shared_symbols", "chars_before",
                                                   "chars_after", "distinct_version_texts_kept",
                                                   "partial_overlap_chars")}
    return arms


def scenario_dedup_distinct_versions(tmp):
    """Two checkouts hold different versions of one path: both texts kept, shared marker never
    merges different proofs."""
    root1 = P.write_tree(Path(tmp) / "r1", {"a.py": SMALL_V1})
    root2 = P.write_tree(Path(tmp) / "r2", {"a.py": SMALL_V2})
    digest = Digest()
    digest.absorb(P.complete_session("v1", root1, "a.py", origin=root1))
    digest.absorb(P.complete_session("v2", root2, "a.py", origin=root2))
    view, report = dedup_view(digest, root2)
    return {"entries": [{"path": e["path"], "version": e["version"],
                         "symbols": P.entry_symbols(e),
                         "shared": [s["symbol"] for s in e.get("shared") or []],
                         "text_chars": sum(len(region.get("text") or "")
                                           for region in P.entry_regions(e))}
                        for e in view["excerpts"]],
            "report": {k: report[k] for k in ("shared_symbols", "chars_before", "chars_after",
                                              "distinct_version_texts_kept")}}


def scenario_dedup_partial_reads(tmp):
    """A partial-read window proved against another checkout, beside a complete read: the window
    stays intact and the overlap is measured."""
    root1 = P.write_tree(Path(tmp) / "r1", {"a.py": SMALL_V1})
    root2 = P.write_tree(Path(tmp) / "r2", {"a.py": SMALL_V2})
    digest = Digest()
    digest.absorb(P.partial_session("p1", root1, "a.py", 5, 2, origin=root1))
    digest.absorb(P.complete_session("c2", root2, "a.py", origin=root2))
    view, report = dedup_view(digest, root2)
    return {"entries": [{"path": e["path"], "version": e["version"],
                         "symbols": P.entry_symbols(e),
                         "partial": any("observed_lines" in region
                                        for region in P.entry_regions(e)),
                         "text_chars": sum(len(region.get("text") or "")
                                           for region in P.entry_regions(e))}
                        for e in view["excerpts"]],
            "report": {k: report[k] for k in ("shared_symbols", "partial_overlap_chars",
                                              "chars_before", "chars_after")}}


def scenario_budget_variants(tmp):
    """10 big files re-read over 8 folds: the witness against 4 000 / 8 000 / 16 000 tokens."""
    files = _big_files()
    root = P.write_tree(Path(tmp) / "tree", files)
    transcript = P.claude_transcript(Path(tmp) / "s.jsonl", root,
                                     [{"prompt": "w", "reads": sorted(files)}])
    return _slim(run_compression_scenario(
        root, [transcript] * 8,
        modes=["witness", "budget:4000", "budget:8000", "budget:16000"]))


def _big_files(count=10):
    def body(i):
        return "\n".join(f"    value_{j} = {j} * {i}" for j in range(30))
    return {f"m{i}.py": f"def fa_{i}():\n{body(i)}\n    return value_0\n\n\ndef fb_{i}():\n"
            f"{body(i)}\n    return value_1\n" for i in range(count)}


def scenario_deferral_lifecycle(tmp, budget=2_500):
    """The deferral book over 20 folds: m9 edited at fold 9, reread at folds 10-11, then reading
    of m9 stops so its refs exit the eight-session window."""
    files = _big_files()
    root = P.write_tree(Path(tmp) / "tree", files)
    all_reads = sorted(files)
    t_all = P.claude_transcript(Path(tmp) / "a.jsonl", root, [{"prompt": "w", "reads": all_reads}])
    m9_v2 = files["m9.py"].replace("value_0 = 0 * 9", "value_0 = 0 * 9 * 7")
    (Path(root) / "m9.py").write_text(m9_v2, encoding="utf-8")
    t_m9v2 = P.claude_transcript(Path(tmp) / "b.jsonl", root, [{"prompt": "w", "reads": all_reads}])
    (Path(root) / "m9.py").write_text(files["m9.py"], encoding="utf-8")
    t_no9 = P.claude_transcript(Path(tmp) / "c.jsonl", root,
                                [{"prompt": "w", "reads": [f"m{i}.py" for i in range(9)]}])

    def edit9(_digest):
        (Path(root) / "m9.py").write_text(m9_v2, encoding="utf-8")

    def reset():
        (Path(root) / "m9.py").write_text(files["m9.py"], encoding="utf-8")

    steps = [t_all] * 8 + [edit9] + [t_m9v2] * 2 + [t_no9] * 9
    arms = _slim(run_compression_scenario(root, steps, reset=reset,
                                          modes=[f"budget:{budget}"]))
    return arms


def scenario_priority_order(tmp):
    """Five entries exemplifying the five priority classes under a tight budget."""
    root = P.write_tree(Path(tmp) / "tree", {
        "old.py": "def old():\n    return 1\n",
        "mod.py": "def mod():\n    return 1\n",
        "assoc_a.py": "def aa():\n    return 1\n",
        "assoc_b.py": "def ab():\n    return 2\n",
        "new.py": "def fresh():\n    return 1\n",
        "commented.py": "def com():\n    return 1\n",
    })
    first = P.claude_transcript(Path(tmp) / "s1.jsonl", root, [
        {"prompt": "w", "reads": ["old.py"]}, {"prompt": "w", "reads": ["mod.py"]},
        {"prompt": "w", "reads": ["assoc_a.py"]}, {"prompt": "w", "reads": ["assoc_b.py"]},
        {"prompt": "w", "reads": ["commented.py"]}])
    (Path(root) / "mod.py").write_text("def mod():\n    return 2\n", encoding="utf-8")
    second = P.claude_transcript(Path(tmp) / "s2.jsonl", root, [
        {"prompt": "w", "reads": ["old.py"]}, {"prompt": "w", "reads": ["mod.py"]},
        {"prompt": "w", "reads": ["assoc_a.py", "assoc_b.py"]},
        {"prompt": "w", "reads": ["new.py"]}, {"prompt": "w", "reads": ["commented.py"]}])
    (Path(root) / "mod.py").write_text("def mod():\n    return 1\n", encoding="utf-8")
    commented = P.complete_session("cm1", root, "commented.py")
    commented["units"][0]["comments"] = [
        {"text": "com is the entry point", "refs": list(commented["units"][0]["refs"])}]

    def edit_mod(_digest):
        (Path(root) / "mod.py").write_text("def mod():\n    return 2\n", encoding="utf-8")

    def reset():
        (Path(root) / "mod.py").write_text("def mod():\n    return 1\n", encoding="utf-8")

    steps = [first, first, commented, edit_mod, second, second, second, second, second]
    return _slim(run_compression_scenario(root, steps, reset=reset, modes=["budget:600"]))


def run_all(tmp):
    """Run every scenario once and return the consolidated measurements for the report."""
    tmp = Path(tmp)
    return {
        "dedup_small_body": scenario_dedup_small_body(tmp / "dedup-small"),
        "dedup_big_body": scenario_dedup_big_body(tmp / "dedup-big"),
        "dedup_distinct_versions": scenario_dedup_distinct_versions(tmp / "dedup-versions"),
        "dedup_partial_reads": scenario_dedup_partial_reads(tmp / "dedup-partial"),
        "budget_variants": scenario_budget_variants(tmp / "budgets"),
        "deferral_lifecycle": scenario_deferral_lifecycle(tmp / "deferral"),
        "priority_order": scenario_priority_order(tmp / "priority"),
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
