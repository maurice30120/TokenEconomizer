"""The prevalidation simulation of #262: witness fold against per-symbol prevalidation.

Spec #122 (decision of 18 December) asks, offline and with a simulated model, what moves
when every declaration a digest shows is verified on its attested root BEFORE the proposer
prompt is rendered, instead of at admission after the call. This module is that simulation:
it folds short independent sessions with the product's own primitives, renders the prompt
two ways -- the witness (the digest as the product renders it) and the prevalidated (the
same digest with declarations whose proofs no longer verify excluded) -- lets a deterministic
simulated proposer answer what each rendering shows, and admits the answers through the
product's own admission control. No model is called, no product module is modified, and
nothing is written outside the caller's directories.

The seam is the rendering, not the fold: `prevalidated_view` recomputes, for every citable
unit, the proof each shown declaration stands on (`proof.resolve_symbol` over the observed
bytes, exactly what `Digest.evidence` builds at admission) and verifies it against the root
the observation names (`proof.verify_proof`, the check `distiller._cited_origin` runs after
the call). A declaration that no longer verifies is excluded from what the simulated model
receives; a unit with no valid declaration left is dropped with its refs. Admission is left
exactly as the product runs it, so the simulation also shows what prevalidation does NOT
change: a contract that stops verifying between rendering and admission is still refused.

The simulated proposer is deterministic: one candidate per (catalogue region, listed symbol),
citing the first ref whose local evidence covers that symbol, capped at the product's MAX_CANDS.
A disjoint partial-read fragment is its own region. It answers only what the rendering lists, so
the witness arm proposes on stale declarations (and admission refuses
them `stale-proof`, as the real cycles of 17 December did) while the prevalidated arm never
sees them. Its claims carry no file-looking text, so the uncovered-file control never fires
for a reason the simulation did not intend.

Partial-read units are crafted in the exact shape the capture lane produces
(`observation._captured_read`): building capture files would test the capture lane, not
prevalidation. Complete-read sessions go through the real fold (`digest.session_unit` on a
Claude transcript), so retention, rendering and admission are the product's own.

`run_scenario` drives one scenario through both arms over the product cadence (three folds,
`config.CodeMemoryConfig.propose_every`) and returns the per-cycle rows; `main` prints the
edit scenario. Everything is deterministic -- no clock, no randomness, no set-iteration
order; the only measured quantities are the control's own CPU time and peak memory, reported
as measurements of this process, not as product guarantees.
"""
import hashlib
import json
import time
import tracemalloc
from collections import Counter
from pathlib import Path

from tokeneconomizer.code_memory import digest as digest_module
from tokeneconomizer.code_memory.digest import Digest, citable, session_unit
from tokeneconomizer.code_memory.distiller import digest_sections, proposal_instructions
from tokeneconomizer.code_memory.proof import (declarations_of, outermost, resolve_symbol,
                                               symbol_proof, verify_proof)
from tokeneconomizer.code_memory.stage import CodeMemory
from tokeneconomizer.microskills.distiller import MAX_CANDS

# The product cadence the spec names: one proposer tick per three folds
# (config.CodeMemoryConfig.propose_every, the plugin's microskills_propose_every default).
CADENCE = 3
VERSION_CHARS = 12


class _LocalView(dict):
    """A dict view with non-serialized local context for experimental ref resolution.

    Attributes are deliberately not dict items: JSON, prompt rendering and dict equality retain
    the exact Digest.view() shape. Restored plain views can pass digest/root explicitly to the
    candidate and history helpers.
    """

    def __init__(self, value, *, digest, root):
        super().__init__(value)
        self.local_digest = digest
        self.local_root = root


# ---- fixtures: short independent sessions ------------------------------------------------

def write_tree(root, files):
    """Write `files` (relative path -> text) under `root` and return the root as a string."""
    root = Path(root)
    for name, text in files.items():
        target = root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    return str(root)


def claude_transcript(path, root, turns):
    """A Claude transcript of `turns`: per turn one real user message and a complete Read of
    each of its `reads` (paths relative to `root`), in the shape `observation._claude_reads`
    attests as a whole-file read. Mirrors the helper the product's own tests use."""
    events, number = [], 0
    for turn_number, turn in enumerate(turns):
        events.append({"type": "user", "timestamp": f"2026-12-18T10:0{turn_number}:00.000Z",
                       "message": {"role": "user", "content": [
                           {"type": "text", "text": turn.get("prompt", "work")}]}})
        uses, results = [], []
        for name in turn.get("reads", ()):
            content = (Path(root) / name).read_text(encoding="utf-8")
            lines = len(content.splitlines())
            uses.append({"type": "tool_use", "id": f"r{number}", "name": "Read",
                         "input": {"file_path": str(Path(root) / name)}})
            results.append({"type": "user", "message": {"content": [
                {"type": "tool_result", "tool_use_id": f"r{number}", "content": content}]},
                "toolUseResult": {"type": "text", "file": {
                    "filePath": str(Path(root) / name), "content": content,
                    "startLine": 1, "numLines": lines, "totalLines": lines}}})
            number += 1
        events += [{"type": "assistant", "message": {"content": uses}}, *results]
    Path(path).write_text("\n".join(map(json.dumps, events)), encoding="utf-8")
    return str(path)


def fold_session(transcript, root, iid, digest, scope=None):
    """Fold one transcript into `digest` with the product's own session_unit and absorb."""
    unit = session_unit(transcript, root, iid, host="claude", scope=scope)
    digest.absorb(unit)
    return unit


def complete_session(iid, root, path, origin=None):
    """One session holding one complete-read unit, crafted in the exact shape
    `observation._complete` produces, from the file's bytes at read time. `origin` names the
    root the read is proved against when it is not the session's own (another checkout)."""
    from tokeneconomizer.code_memory.proof import file_proof
    base = Path(origin or root)
    data = (base / path).read_bytes()
    proof = file_proof(str(base), path, data, complete=True)
    unit = {"path": path, "refs": [f"{iid}/0.0"], "proof": proof,
            "content": data.decode("utf-8")}
    if origin:
        unit["origin"] = origin
    return {"id": f"{iid}/0", "session": iid, "emitted": None, "seq": 0,
            "sequences": [{"index": 0, "message": "read the file"}], "units": [unit]}


def partial_session(iid, root, path, offset, lines, origin=None):
    """One session holding one partial-read unit, in the exact shape `observation._captured_read`
    produces: the window's text, the proofs of the declarations the window crossed (computed
    over the file's bytes at read time, as the capture does), and the range the read states.
    `root` holds the file as it was AT READ TIME; `origin` names the root the read is proved
    against when it is not the session's own."""
    from tokeneconomizer.code_memory.proof import symbol_proofs_in
    base = Path(origin or root)
    data = (base / path).read_bytes()
    total = len(data.decode("utf-8").splitlines())
    window = "\n".join(data.decode("utf-8").split("\n")[offset - 1:offset - 1 + lines])
    unit = {"path": path, "refs": [f"{iid}/0.0"], "partial": True,
            "version": hashlib.sha256(data).hexdigest(), "content": window,
            "symbols": symbol_proofs_in(str(base), path, data, offset, offset + lines - 1),
            "observed": {"reads": [{"offset": offset, "lines": lines}], "total_lines": total}}
    if origin:
        unit["origin"] = origin
    return {"id": f"{iid}/0", "session": iid, "emitted": None, "seq": 0,
            "sequences": [{"index": 0, "message": "read a window"}], "units": [unit]}


# ---- the prevalidation control ------------------------------------------------------------

def _verify(origin, proof):
    """None when the proof still verifies on `origin`'s current bytes, else the reason.

    The decision is the product's own `verify_proof`; the reason is classified best-effort so
    errors stay visible: `unreadable` (root or file gone), the resolve reason (`symbol-absent`,
    `symbol-ambiguous`, `symbol-unresolvable`), `analyzer-changed` (same declaration fingerprint
    under other grammar/runtime versions) or `stale` (the declaration's tokens changed).
    """
    if verify_proof(origin, proof):
        return None
    try:
        base = Path(origin).resolve()
        target = (base / proof["path"]).resolve()
        target.relative_to(base)
        current = target.read_bytes()
    except (OSError, RuntimeError, ValueError, KeyError, TypeError):
        return "unreadable"
    rebuilt, reason = resolve_symbol(origin, proof["path"], current, proof["symbol"])
    if rebuilt is None:
        return reason or "symbol-unresolvable"
    if rebuilt.get("sha256") == proof.get("sha256"):
        return "analyzer-changed"
    return "stale"


def check_unit(unit, root):
    """Verify every declaration one citable unit shows, against the root it names.

    Returns `(valid, excluded)`: the qualified names whose proofs still verify, and a mapping
    of excluded name -> reason. The check is the one admission runs after the call
    (`distiller._cited_origin` -> `proof.verify_proof`), moved before the rendering: the
    observed proof is rebuilt from the unit's own observed bytes (`proof.resolve_symbol`, what
    `Digest.evidence` builds), then verified against the root's CURRENT bytes. Nothing falls
    back to the file.
    """
    origin = unit.get("origin") or root
    path = unit["path"]
    valid, excluded = [], {}
    if unit.get("partial"):
        for name, proof in (unit.get("symbols") or {}).items():
            outcome = _verify(origin, proof)
            if outcome is None:
                valid.append(name)
            else:
                excluded[name] = outcome
        return valid, excluded
    content = unit.get("content")
    if not isinstance(content, str):
        return valid, excluded
    data = content.encode("utf-8")
    declarations, _reason = declarations_of(path, data)
    for declaration in declarations:
        symbol = declaration["symbol"]
        proof, reason = resolve_symbol(origin, path, data, symbol)
        if proof is None:
            excluded[symbol] = reason or "symbol-unresolvable"
            continue
        outcome = _verify(origin, proof)
        if outcome is None:
            valid.append(symbol)
        else:
            excluded[symbol] = outcome
    return valid, excluded


def prevalidated_view(digest, root, keep=None):
    """The digest as the proposer would receive it after per-symbol prevalidation.

    Returns `(view, report)`: `view` has exactly the shape `Digest.view()` renders (sessions,
    excerpts, comments, counts) so `distiller.digest_sections` renders both arms alike, and
    `report` names what the control excluded, per unit, with reasons, plus its own CPU time
    and peak memory. Units are grouped into catalogue entries by path and version exactly as
    `digest._catalogue` groups them; a unit whose declarations all fail is dropped with its
    refs; a unit with a valid neighbor keeps that neighbor -- its symbols list and, for
    complete reads, its rendered text carry only the declarations that still verify. Comments
    are assembled by the product's own `digest._comments` over the kept units -- one written
    comment is one entry with its occurrences and its provenance, and only the refs of
    observations still shown; counts are recomputed over what remains.

    `keep` is an optional extra filter `keep(unit, symbol) -> bool` applied to the declarations
    that still verify -- the hook #263's presentation arms use to simulate suppression and
    novelty selection ON TOP of prevalidation, without touching this module's validity check.
    It is also consulted for a declaration visible in observed text but absent from the proof
    map; that text-only decision never adds a symbol or a proof.

    The returned dict carries `local_digest` and `local_root` as non-serialized attributes for
    experimental ref resolution. Its items, JSON and equality with `Digest.view()` are unchanged.
    Restored plain views can pass `digest` and `root` explicitly to the candidate/history helpers;
    without that context, an ambiguous multi-ref partial region yields no citation.

    The citation level (the symbols list) is exact. When a declaration is suppressed or
    excluded, the experimental rendering also projects its observed text by declaration spans:
    nested declarations are filtered inside a retained class, and partial windows retain only
    lines that can be attributed safely. Suppressed partial lines become empty slots, preserving
    their original positions and `observed_lines`. If a truncated or ambiguous window cannot be
    attributed without reading bytes nobody observed, its text is withheld (fail closed), never
    re-read from disk; `text_withheld_regions` and `text_filter_reasons` report that fallback.
    With no suppression or exclusion, the original `Digest.view()` rendering is preserved byte for
    byte. Disjoint windows remain separate `fragments`, and a complete read subsumes partial
    windows of the same version, as in `Digest.view()`.
    """
    started = time.perf_counter()
    tracemalloc.start()
    report = {"units": [], "excluded_symbols": 0, "excluded_refs": 0, "dropped_units": 0,
              "suppressed_symbols": 0, "suppressed_units": 0,
              "text_filtered_regions": 0, "text_withheld_regions": 0,
              "text_filter_reasons": {}}
    groups = {}          # (path, version) -> [(session, unit, valid_names)]
    sessions_out = []
    shown_refs = {}
    shown_pairs = []     # (session, unit) kept, the pairs the product's comment dedup reads
    for session in digest.sessions:
        kept = []
        for unit in session["units"]:
            if not citable(unit):
                continue
            valid, excluded = check_unit(unit, root)
            kept_names = ([symbol for symbol in valid if keep(unit, symbol)]
                          if keep is not None else list(valid))
            report["units"].append({"path": unit["path"], "refs": list(unit["refs"]),
                                    "valid": valid, "kept": kept_names, "excluded": excluded})
            report["excluded_symbols"] += len(excluded)
            report["suppressed_symbols"] += len(valid) - len(kept_names)
            if not valid:
                report["dropped_units"] += 1
                report["excluded_refs"] += len(unit["refs"])
                continue
            if not kept_names:
                report["suppressed_units"] += 1
                continue
            kept.append((unit, kept_names))
            shown_pairs.append((session, unit))
            shown_refs.setdefault(session["id"], set()).update(unit["refs"])
            version = (unit.get("version") if unit.get("partial")
                       else (unit.get("proof") or {}).get("sha256")) or ""
            groups.setdefault((unit["path"], version), []).append((session, unit, kept_names))
        refs = sorted({ref for unit, _valid in kept for ref in unit["refs"]},
                      key=_read_rank)
        sessions_out.append({
            "id": session["id"], "session": session["session"], "refs": refs,
            "sequences": [{"index": sequence["index"], "message": sequence["message"],
                           "refs": [ref for ref in refs
                                    if _read_rank(ref)[0] == sequence["index"]]}
                          for sequence in session["sequences"]]})
    excerpts = [_entry(members, report, keep=keep) for members in groups.values()]
    # The product's own comment assembly, not a per-unit rendering: one written comment is one
    # entry with its occurrences and its provenance, so a digest difference between arms is
    # attributable to symbol selection and not to comment composition.
    comments_out = _product_comments(digest, shown_pairs)
    kept_refs = {ref for entry in excerpts for ref in entry["refs"]}
    view = {"sessions": sessions_out, "excerpts": excerpts, "comments": comments_out,
            "counts": {"reads": len(kept_refs), "sessions": len(digest.sessions)}}
    _current, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    report["cpu_seconds"] = time.perf_counter() - started
    report["peak_memory_bytes"] = peak
    return _LocalView(view, digest=digest, root=root), report


def _read_rank(ref):
    sequence, rank = ref.rsplit("/", 1)[-1].split(".", 1)
    return int(sequence), int(rank)


def _product_comments(digest, shown_pairs):
    """The product's comment assembly over the kept units, so the experimental view deduplicates
    comments exactly as `Digest.view` does -- occurrences and provenance included.

    A synthetic session may attach a comment without the `position` the capture lane always
    records; the product reads it for provenance, so it is defaulted here rather than dropping
    the comment or re-implementing the dedup. Nothing else is copied or rewritten.
    """
    sessions = []
    for session in digest.sessions:
        units = []
        for unit in session["units"]:
            comments = unit.get("comments") or ()
            if any("position" not in comment for comment in comments):
                unit = dict(unit, comments=[dict(comment, position=comment.get("position", 0))
                                           for comment in comments])
            units.append(unit)
        sessions.append(dict(session, units=units))
    return digest_module._comments(sessions, shown_pairs)


def _holds(outer, inner):
    """Whether one declaration span strictly contains another."""
    outer_end = outer["offset"] + outer["lines"]
    inner_end = inner["offset"] + inner["lines"]
    return (outer["offset"] <= inner["offset"] and inner_end <= outer_end
            and (outer["offset"], outer["lines"]) != (inner["offset"], inner["lines"]))


def _map_declaration_names(declarations, names):
    """Map names parsed in a window back to the capture's qualified names, or None."""
    mapped, used = [], set()
    for declaration in declarations:
        symbol = declaration["symbol"]
        candidates = [name for name in names
                      if name == symbol or name.endswith("." + symbol)
                      or symbol.endswith("." + name)]
        if len(candidates) != 1 or candidates[0] in used:
            return None
        used.add(candidates[0])
        mapped.append((declaration, candidates[0]))
    return mapped if used == set(names) else None


def _fragment_window(fragment, members):
    """The contiguous absolute window a fragment holds, or None when that is not provable."""
    observed_by_ref = {}
    for _session, unit, _names in members:
        for ref in unit.get("refs") or ():
            observed_by_ref[ref] = unit.get("observed") or {}
    reads, totals = [], set()
    for ref in fragment.get("refs") or ():
        observed = observed_by_ref.get(ref) or {}
        totals.add(observed.get("total_lines"))
        reads.extend(observed.get("reads") or ())
    if not reads or len(totals) != 1:
        return None
    total = next(iter(totals))
    if type(total) is not int or total < 1:
        return None
    intervals = []
    for read in reads:
        first, lines = read.get("offset"), read.get("lines")
        if type(first) is not int or type(lines) is not int or first < 1 or lines < 1:
            return None
        intervals.append((first, first + lines))
    intervals.sort()
    first, end = intervals[0]
    for next_first, next_end in intervals[1:]:
        if next_first > end:                 # a gap is not bytes the fragment holds
            return None
        end = max(end, next_end)
    text_lines = (fragment.get("text") or "").split("\n")
    expected = end - first
    if len(text_lines) == expected + 1 and text_lines[-1] == "":
        text_lines.pop()
    if len(text_lines) != expected:
        return None
    return first, end - 1, total


def _project_text(path, text, kept_names, all_names, *, whole=False, window=None):
    """Project observed text without the declarations outside `kept_names`.

    Returns `(text, status)`: status None means no projection was needed, True means a safe
    projection was made, and a string names a fail-closed reason for which the text was withheld.
    No disk read is done here. A partial window must have a provable contiguous range and must not
    cut a declaration at an unobserved boundary; otherwise the conservative result is empty text.
    """
    names = set(all_names)
    kept = set(kept_names) & names
    if not names - kept or not text:
        return text, None
    declarations, reason = declarations_of(path, text.encode("utf-8"))
    if reason is not None or not declarations:
        return "", reason or "no-declaration"
    mapped = _map_declaration_names(declarations, names)
    if mapped is None:
        return "", "ambiguous-declaration"
    lines = text.split("\n")
    for declaration, _name in mapped:
        if (declaration["offset"] < 1 or declaration["lines"] < 1
                or declaration["offset"] + declaration["lines"] - 1 > len(lines)):
            return "", "declaration-span"
    for index, (first, _name) in enumerate(mapped):
        for second, _other in mapped[index + 1:]:
            first_end = first["offset"] + first["lines"]
            second_end = second["offset"] + second["lines"]
            overlaps = (max(first["offset"], second["offset"])
                        < min(first_end, second_end))
            if overlaps and not (_holds(first, second) or _holds(second, first)):
                return "", "declaration-overlap"
    if not whole:
        if window is None:
            return "", "window-unknown"
        first_line, last_line, total_lines = window
        for declaration, _name in mapped:
            absolute_first = first_line + declaration["offset"] - 1
            absolute_last = absolute_first + declaration["lines"] - 1
            if ((absolute_first == first_line and first_line > 1)
                    or (absolute_last == last_line and last_line < total_lines)):
                return "", "window-boundary"

    suppressed = [declaration for declaration, name in mapped if name not in kept]
    retained = [declaration for declaration, name in mapped if name in kept]
    removed = set()
    for declaration in suppressed:
        span = set(range(declaration["offset"],
                         declaration["offset"] + declaration["lines"]))
        protected = set()
        for other in retained:
            if _holds(declaration, other):
                protected.update(range(other["offset"], other["offset"] + other["lines"]))
        removed.update(span - protected)

    if not whole:
        # Keep the observed line positions: suppress bytes, not the line slots they occupied.
        return "\n".join("" if number in removed else line
                         for number, line in enumerate(lines, 1)), True
    roots = [declaration for declaration in retained
             if not any(_holds(other, declaration) for other in retained)]
    chunks = []
    for declaration in roots:
        chunks.append("\n".join(
            lines[number - 1]
            for number in range(declaration["offset"],
                                declaration["offset"] + declaration["lines"])
            if number not in removed))
    return "\n\n".join(chunks), True


def drop_rendered_declarations(path, text, presented_names, dropped_names):
    """Drop whole declaration spans from an already projected whole-entry rendering.

    This is the dedup composition seam: it never goes back to the unit's unfiltered content.
    Descendants of a dropped declaration go with that declaration, while unrelated retained
    roots keep their observed lines. The return status has the same meaning as `_project_text`.
    """
    names = set(presented_names)
    dropped = set(dropped_names) & names
    if not dropped or not text:
        return text, None
    declarations, reason = declarations_of(path, text.encode("utf-8"))
    if reason is not None or not declarations:
        return "", reason or "no-declaration"
    mapped = _map_declaration_names(declarations, names)
    if mapped is None:
        return "", "ambiguous-declaration"
    lines = text.split("\n")
    for declaration, _name in mapped:
        if (declaration["offset"] < 1 or declaration["lines"] < 1
                or declaration["offset"] + declaration["lines"] - 1 > len(lines)):
            return "", "declaration-span"
    for index, (first, _name) in enumerate(mapped):
        for second, _other in mapped[index + 1:]:
            first_end = first["offset"] + first["lines"]
            second_end = second["offset"] + second["lines"]
            overlaps = (max(first["offset"], second["offset"])
                        < min(first_end, second_end))
            if overlaps and not (_holds(first, second) or _holds(second, first)):
                return "", "declaration-overlap"
    dropped_spans = [declaration for declaration, name in mapped if name in dropped]
    removed = {number for declaration in dropped_spans
               for number in range(declaration["offset"],
                                   declaration["offset"] + declaration["lines"])}
    remaining = [(declaration, name) for declaration, name in mapped
                 if name not in dropped
                 and not any(_holds(other, declaration) for other in dropped_spans)]
    roots = [declaration for declaration, _name in remaining
             if not any(_holds(other, declaration) for other, _name in remaining)]
    chunks = []
    for declaration in roots:
        chunks.append("\n".join(
            lines[number - 1]
            for number in range(declaration["offset"],
                                declaration["offset"] + declaration["lines"])
            if number not in removed))
    return "\n\n".join(chunks), True


def _project_region(region, path, kept_names, all_names, report, *, whole=False, window=None):
    """Apply and count the experimental text projection of one presented region."""
    projected, status = _project_text(path, region.get("text") or "", kept_names, all_names,
                                      whole=whole, window=window)
    region["text"] = projected
    if status is True:
        report["text_filtered_regions"] += 1
    elif isinstance(status, str):
        report["text_withheld_regions"] += 1
        reasons = report["text_filter_reasons"]
        reasons[status] = reasons.get(status, 0) + 1


def _entry(members, report=None, keep=None):
    """One catalogue entry for the kept members of one (path, version) group.

    A complete read subsumes partial windows. Otherwise the product's fragment rules keep
    every kept window, including disjoint ranges, with its own symbols, text and lines. Text
    projection is deliberately after fragment consolidation: refs, ranges and proofs therefore
    remain exactly those of the product digest.
    """
    if report is None:
        report = {"text_filtered_regions": 0, "text_withheld_regions": 0,
                  "text_filter_reasons": {}}
    first_unit = members[0][1]
    version = (first_unit.get("version") if first_unit.get("partial")
               else (first_unit.get("proof") or {}).get("sha256")) or ""
    by_session = {}
    for session, unit, _valid in members:
        by_session.setdefault(session["id"], []).extend(unit["refs"])
    refs = [ref for session_refs in by_session.values()
            for ref in sorted(session_refs, key=_read_rank)]
    entry = {"path": first_unit["path"], "version": version[:VERSION_CHARS], "refs": refs,
             "counts": {"reads": len(refs),
                        "sessions": len({s["session"] for s, _u, _v in members})}}
    whole = next((unit for _session, unit, _names in members
                  if not unit.get("partial")), None)
    if whole is not None:
        valid = set()
        for _session, _unit, names in members:
            valid.update(names)
        data = (whole.get("content") or "").encode("utf-8")
        declarations, _reason = declarations_of(whole["path"], data)
        all_names = {declaration["symbol"] for declaration in declarations}
        kept = valid & all_names
        shown = [declaration for declaration in declarations if declaration["symbol"] in kept]
        entry["symbols"] = [declaration["symbol"] for declaration in shown]
        entry["text"] = "\n\n".join(declaration["content"] for declaration in outermost(shown))
        if all_names - kept:
            # Project the observed whole, not the already filtered rendering: suppressed
            # top-level declarations must be absent from the span map as well as from symbols.
            entry["text"] = whole.get("content") or ""
            _project_region(entry, whole["path"], kept, all_names, report, whole=True)
        return entry

    names_by_ref = {}
    partial_members = []
    for session, unit, kept_names in members:
        for ref in unit.get("refs") or ():
            names_by_ref.setdefault(ref, set()).update((unit.get("symbols") or {}).keys())
        kept = set(kept_names)
        filtered = dict(unit)
        filtered["symbols"] = {
            name: proof for name, proof in (unit.get("symbols") or {}).items()
            if name in kept
        }
        partial_members.append((session, filtered))
    fragments = digest_module._fragments(partial_members)
    text_keep_cache = {}

    def text_keep(unit, symbol):
        key = (id(unit), symbol)
        if key not in text_keep_cache:
            text_keep_cache[key] = keep(unit, symbol) if keep is not None else False
        return text_keep_cache[key]

    for fragment in fragments:
        all_names = set()
        for ref in fragment.get("refs") or ():
            all_names.update(names_by_ref.get(ref, ()))
        kept = set(fragment.get("symbols") or ())
        filtering = keep is not None or bool(all_names - kept)
        if filtering:
            # A declaration can be visible in the observed bytes without a usable proof (for
            # example an ambiguous or stale neighbor). Consult keep for that text only; never
            # add it to the citable symbols or manufacture a proof for it.
            declarations, reason = declarations_of(
                first_unit["path"], (fragment.get("text") or "").encode("utf-8"))
            if reason is not None:
                fragment["text"] = ""
                report["text_withheld_regions"] += 1
                reasons = report["text_filter_reasons"]
                reasons[reason] = reasons.get(reason, 0) + 1
                continue
            for declaration in declarations:
                parsed = declaration["symbol"]
                if any(parsed == name or name.endswith("." + parsed)
                       or parsed.endswith("." + name) for name in all_names):
                    continue
                all_names.add(parsed)
                if keep is not None and all(text_keep(unit, parsed)
                                             for _session, unit, _names in members):
                    kept.add(parsed)
        if all_names - kept:
            _project_region(fragment, first_unit["path"], kept, all_names, report,
                            window=_fragment_window(fragment, members))
    if len(fragments) == 1:
        entry.update(fragments[0])
    else:
        entry["fragments"] = fragments
    return entry


# ---- the simulated proposer and the two arms ----------------------------------------------

def entry_regions(entry):
    """The independently cited regions of one catalogue entry.

    A simple entry is its own region. An entry assembled from disjoint partial reads exposes
    one region per fragment, because each fragment carries its own refs, symbols and text.
    """
    return list(entry.get("fragments") or ()) or [entry]


def entry_symbols(entry):
    """Every symbol listed by an entry, including symbols carried by its fragments."""
    return [symbol for region in entry_regions(entry)
            for symbol in region.get("symbols") or ()]


def presented_symbols(view):
    """The number of symbol listings actually presented, across all entry regions."""
    return sum(len(entry_symbols(entry)) for entry in view.get("excerpts") or ())


def presented_symbol_names(view):
    """The distinct symbol names actually presented anywhere in a rendering."""
    return {symbol for entry in view.get("excerpts") or ()
            for symbol in entry_symbols(entry)}


def _local_context(view, digest=None, root=None):
    """The explicit or non-serialized local context of an experimental view."""
    return (digest if digest is not None else getattr(view, "local_digest", None),
            root if root is not None else getattr(view, "local_root", None))


def _ref_covers(digest, root, ref, symbol, *, verify, cache=None):
    """Whether local digest evidence covers ref/symbol, optionally verifying its proof."""
    key = (ref, symbol, verify)
    if cache is not None and key in cache:
        return cache[key]
    try:
        evidence, _session, origin, reason = digest.evidence({"ref": ref, "symbol": symbol}, root)
        covered = evidence is not None and reason is None
        if covered and verify:
            proof = dict(evidence)
            proof.pop("observed", None)       # admission removes this before verify_proof
            covered = verify_proof(origin or root, proof)
    except Exception:
        covered = False
    if cache is not None:
        cache[key] = covered
    return covered


def _covering_refs(view, entry, region, symbol, *, digest=None, root=None, verify=False,
                   cache=None):
    """Refs that can cover one symbol, failing closed when a plain view is ambiguous."""
    refs = list(region.get("refs") or entry.get("refs") or ())
    digest, root = _local_context(view, digest, root)
    if digest is not None and root is not None:
        return [ref for ref in refs
                if _ref_covers(digest, root, ref, symbol, verify=verify, cache=cache)]
    if len(refs) > 1 and ("observed_lines" in region or "fragments" in entry):
        return []                              # no proof context: never guess a merged ref
    return refs


def ref_for_symbol(view, entry, region, symbol, *, digest=None, root=None, verify=False):
    """The first ref covering symbol locally; freshness remains an admission decision."""
    refs = _covering_refs(view, entry, region, symbol, digest=digest, root=root, verify=verify)
    return refs[0] if refs else None


def presented_pairs(view, *, digest=None, root=None):
    """The `(path, version, ref, symbol)` pairs actually presented by a view.

    Refs and symbols are read from the same region and, when local context is available, from
    the digest evidence for that exact ref. This keeps a merged region from lending a sibling's
    symbol to a ref that never observed it. Structural coverage is used here, not freshness:
    history must still describe the rendering if the root changes before the response arrives.
    """
    pairs, cache = set(), {}
    for entry in view.get("excerpts") or ():
        for region in entry_regions(entry):
            for symbol in region.get("symbols") or ():
                for ref in _covering_refs(view, entry, region, symbol, digest=digest, root=root,
                                          verify=False, cache=cache):
                    pairs.add((entry["path"], entry["version"], ref, symbol))
    return pairs


def simulated_candidates(view, tick, cap=MAX_CANDS, *, digest=None, root=None):
    """What a deterministic proposer answers to one rendering: one candidate per (region,
    listed symbol), citing the first ref whose local digest evidence covers that symbol.
    Proof freshness is deliberately left to real admission, so the witness still measures
    stale-proof refusals. Without local context, an ambiguous multi-ref partial region yields
    no candidate rather than a citation that real admission would refuse. Ids and claims carry
    the tick, so a re-proposal across ticks is a new candidate rather than an exact duplicate."""
    candidates, cache = [], {}
    for entry in view["excerpts"]:
        for region in entry_regions(entry):
            for symbol in region.get("symbols") or ():
                if len(candidates) >= cap:
                    return candidates
                refs = _covering_refs(view, entry, region, symbol, digest=digest, root=root,
                                      verify=False, cache=cache)
                if not refs:
                    continue
                candidates.append({
                    "id": f"sim-{tick}-{len(candidates)}",
                    "claim": f"mechanism naming {symbol} (tick {tick})",
                    "injection": f"mechanism naming {symbol} (tick {tick})",
                    "sources": [{"ref": refs[0], "symbol": symbol}],
                    "detector": {"kind": "proof"}})
    return candidates


def render_prompt(view, repo="sim-repo", catalogue=()):
    """The complete proposer prompt for one rendering, as the product composes it."""
    return proposal_instructions(repo, list(catalogue)) + digest_sections(view)


def run_tick(stage, digest, root, prevalidate, tick, repo="sim-repo", between=None):
    """One proposer tick in one arm: render, simulate, admit through the product's control.

    `stage` persists across the arm's ticks, so the stock compared at the end is the arm's own.
    Admission runs on the SAME digest in both arms: prevalidation filters the rendering, never
    the evidence admission resolves. `between` runs after the rendering and the simulated
    answer, before admission -- the code evolving during the call, which the final control must
    still refuse. When the rendering has no citable entry left, the shared call is declined
    before any Code Memory prompt is built (`SharedProposer.propose` gates on
    `has_proposal_sources`), and the row says so: the native call due at this tick runs alone.
    """
    stage.workspace = str(root)
    stage.digest = digest
    if prevalidate:
        view, report = prevalidated_view(digest, root)
    else:
        view, report = digest.view(), None
    if not view["excerpts"]:
        # The product's gate: no proposal sources, no shared call, no Code Memory prompt built.
        return {"prevalidate": prevalidate, "prompt_chars": 0, "prompt": None, "view": view,
                "candidates": [], "proposed": 0, "admitted": 0, "refused": {},
                "stock": len(stage.facts), "report": report, "cm_prompt_built": False}
    prompt = render_prompt(view, repo)
    candidates = simulated_candidates(view, tick, digest=digest, root=root)
    if between is not None:
        between(view, prompt)
    outcomes = [stage._admit(spec) for spec in candidates]
    refused = Counter(reason for admitted, reason in outcomes if not admitted)
    return {"prevalidate": prevalidate, "prompt_chars": len(prompt), "prompt": prompt,
            "view": view, "candidates": [c["id"] for c in candidates],
            "proposed": len(candidates), "admitted": sum(1 for a, _r in outcomes if a),
            "refused": dict(refused), "stock": len(stage.facts), "report": report,
            "cm_prompt_built": True}


def run_scenario(root, steps, repo="sim-repo", reset=None, between=None):
    """Drive one scenario through both arms over the product cadence.

    `steps` is the fold sequence; each step is a transcript path (folded with the product's
    session_unit), a ready-made session dict (absorbed as is), or a callable taking the digest
    (an edit between folds). The proposer tick falls due exactly when the product's gate says
    it does -- `now - last_propose >= CADENCE`, last_propose starting at -1, advanced by folds --
    and each arm keeps its own stock across ticks. `reset` is called at the start of each arm
    so both arms see the same root timeline (an edit made during one arm must not leak into
    the other); the transcripts themselves are immutable evidence, read once. `between` is
    passed to every tick (the code evolving during the call).

    Returns `{"witness": {...}, "prevalidated": {...}}`, each with `rows` (one per tick due),
    `gate` (per fold: whether the tick is due, whether a Code Memory participation would ride
    the call, and which call would run) and `stock` (the arm's final stock size).
    """
    arms = {}
    for name, prevalidate in (("witness", False), ("prevalidated", True)):
        if reset is not None:
            reset()
        digest = Digest()
        stage = CodeMemory(repo)
        now, last_propose = 0, -1
        rows, gate = [], []
        for index, step in enumerate(steps, 1):
            now = index
            if callable(step):
                step(digest)
            elif isinstance(step, dict):
                digest.absorb(step)
            else:
                fold_session(step, root, f"s{index}", digest)
            due = now - last_propose >= CADENCE
            if due:
                row = run_tick(stage, digest, root, prevalidate, index, repo, between=between)
                row["fold"] = index
                rows.append(row)
                last_propose = now
                built = row["cm_prompt_built"]
                gate.append({"fold": index, "tick": "due",
                             "cm_participation": built,
                             "call": "shared" if built else "native-solo"})
            else:
                gate.append({"fold": index, "tick": "not-due", "cm_participation": None,
                             "call": None})
        arms[name] = {"rows": rows, "gate": gate, "stock": len(stage.facts)}
    return arms


# ---- scenarios ----------------------------------------------------------------------------

ALPHA_V1 = "def alpha():\n    return 1\n\n\ndef beta():\n    return alpha()\n"
ALPHA_V2 = "def alpha():\n    return 2\n\n\ndef beta():\n    return alpha()\n"


def scenario_edit_two_cycles(tmp):
    """A declaration edited between read and proposal, over two ticks after the edit, under the
    ceiling: ticks fall at folds 2, 5 and 8 (cadence three), the edit lands at fold 3."""
    root = write_tree(tmp / "tree", {"alpha.py": ALPHA_V1})
    transcript = claude_transcript(tmp / "s1.jsonl", root,
                                   [{"prompt": "work", "reads": ["alpha.py"]}])

    def edit(_digest):
        (Path(root) / "alpha.py").write_text(ALPHA_V2, encoding="utf-8")

    def reset():
        (Path(root) / "alpha.py").write_text(ALPHA_V1, encoding="utf-8")

    quiet = claude_transcript(tmp / "s2.jsonl", root, [{"prompt": "later"}])
    steps = [transcript, quiet, edit, quiet, quiet, quiet, quiet, quiet]
    return run_scenario(root, steps, reset=reset)


BOTH_CHANGED = "def alpha():\n    return 9\n\n\ndef beta():\n    return alpha() + 1\n"
BETA_CHANGED = "def alpha():\n    return 1\n\n\ndef beta():\n    return alpha() + 1\n"


def scenario_all_stale(tmp):
    """Every declaration stale at a due tick: the prevalidated arm declines the shared call and
    builds no Code Memory prompt; the native call due at the tick runs alone."""
    root = write_tree(tmp / "tree", {"alpha.py": ALPHA_V1})
    transcript = claude_transcript(tmp / "s1.jsonl", root,
                                   [{"prompt": "work", "reads": ["alpha.py"]}])

    def edit_all(_digest):
        (Path(root) / "alpha.py").write_text(BOTH_CHANGED, encoding="utf-8")

    def reset():
        (Path(root) / "alpha.py").write_text(ALPHA_V1, encoding="utf-8")

    quiet = claude_transcript(tmp / "s2.jsonl", root, [{"prompt": "later"}])
    return run_scenario(root, [transcript, quiet, edit_all, quiet, quiet], reset=reset)


def scenario_mid_call_edit(tmp):
    """The code evolves between rendering and admission: the final control refuses the contract
    in both arms, prevalidation notwithstanding."""
    root = write_tree(tmp / "tree", {"alpha.py": ALPHA_V1})
    transcript = claude_transcript(tmp / "s1.jsonl", root,
                                   [{"prompt": "work", "reads": ["alpha.py"]}])

    def during(_view, _prompt):
        (Path(root) / "alpha.py").write_text(ALPHA_V2, encoding="utf-8")

    def reset():
        (Path(root) / "alpha.py").write_text(ALPHA_V1, encoding="utf-8")

    quiet = claude_transcript(tmp / "s2.jsonl", root, [{"prompt": "later"}])
    return run_scenario(root, [transcript, quiet], reset=reset, between=during)


def scenario_two_origins(tmp):
    """Two checkouts, one relative path, different bytes: each observation verifies against its
    own origin, but a candidate citing both is refused -- no single root validates the contract."""
    root1 = write_tree(tmp / "r1", {"alpha.py": ALPHA_V1})
    root2 = write_tree(tmp / "r2", {"alpha.py": ALPHA_V2})
    digest = Digest()
    digest.absorb(complete_session("sA", root1, "alpha.py", origin=root1))
    digest.absorb(complete_session("sB", root2, "alpha.py", origin=root2))
    view, report = prevalidated_view(digest, root1)
    stage = CodeMemory("sim-repo")
    stage.workspace = root1
    stage.digest = digest
    refs = [entry["refs"][0] for entry in view["excerpts"]]
    admitted, reason = stage._admit({
        "id": "cross", "claim": "mechanism across two checkouts",
        "sources": [{"ref": refs[0], "symbol": "alpha"},
                    {"ref": refs[1], "symbol": "alpha"}],
        "detector": {"kind": "proof"}})
    return {"excluded_symbols": report["excluded_symbols"],
            "entries": len(view["excerpts"]), "cross_admitted": admitted,
            "cross_reason": reason}


def run_all(tmp):
    """Run every scenario once and return the consolidated measurements for the report."""
    tmp = Path(tmp)
    out = {}
    arms = scenario_edit_two_cycles(tmp / "edit")
    out["edit_two_cycles"] = {
        name: {"rows": [{k: row[k] for k in ("fold", "prompt_chars", "proposed", "admitted",
                                              "refused", "stock")} for row in arm["rows"]],
               "gate": arm["gate"], "stock": arm["stock"],
               "control": [{ "fold": row["fold"],
                             "cpu_seconds": row["report"]["cpu_seconds"],
                             "peak_memory_bytes": row["report"]["peak_memory_bytes"],
                             "excluded_symbols": row["report"]["excluded_symbols"],
                             "excluded": row["report"]["units"][0]["excluded"]}
                            for row in arm["rows"] if row["report"]]}
        for name, arm in arms.items()}
    arms = scenario_all_stale(tmp / "all-stale")
    out["all_stale"] = {name: {"gate": arm["gate"],
                               "rows": [{k: row[k] for k in ("fold", "proposed", "admitted",
                                                             "refused", "cm_prompt_built")}
                                        for row in arm["rows"]]}
                        for name, arm in arms.items()}
    arms = scenario_mid_call_edit(tmp / "mid-call")
    out["mid_call_edit"] = {name: [{k: row[k] for k in ("fold", "proposed", "admitted",
                                                        "refused")} for row in arm["rows"]]
                            for name, arm in arms.items()}
    out["two_origins"] = scenario_two_origins(tmp / "origins")
    return out


def main():
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        report = run_all(tmp)
        print(json.dumps(report, indent=1, default=str))
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(main())
