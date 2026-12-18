"""PROTOTYPE, offline only: measure repeated Code Memory symbols at fixed cadence.

Three arms share sessions and ticks: the current CM prompt, native same_as only, and the
existing prevalidation+novelty CM view. Symbol identity is path + qualified name + the symbol's
own proof hash, never only a file version or iid. Visibility, response citations and real
admission are measured separately. Scripted responses test mechanics only; they are never
 evidence of model behaviour.
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
from collections import Counter
from pathlib import Path

import code_memory_context_cleanup as C
import code_memory_novelty as N
import code_memory_prevalidation as P
from code_memory_context_cleanup import ContextCleanupDistiller
from code_memory_context_cleanup_replay import CM_MARKER
from code_memory_global_trigger import ObservedDistiller, OfflineCodeMemory
from tokeneconomizer.code_memory.distiller import (
    COMMENTS_HEADER, DIGEST_HEADER, EXCERPTS_HEADER, SIGNALS_HEADER,
)
from tokeneconomizer.code_memory.fold import SharedProposer
from tokeneconomizer.code_memory.proof import declarations_of, resolve_symbol, verify_proof
from tokeneconomizer.microskills import distiller as native_distiller

EMPTY_RESPONSE = '{"extractors":[],"facts":[]}'
SHARED_PREFIX = "One proposer call produces two distinct kinds of candidates."
TOKEN_RE = re.compile(r"\w+|[^\w\s]", re.UNICODE)
TOKEN_METHOD = "regex-v1: Unicode \\w+|[^\\w\\s] over exact prompt; reply weighted 5x"
POLICIES = ("witness", "same_as", "novelty")
CONTEXT_FLAGS = {
    "cold_start", "new_version", "unchanged_replay", "pure_reread", "new_comment",
    "common_study", "dependency_change", "retry_legitimate", "invalid_proof",
    "stale_in_current_root", "file_version_changed",
}


class StudyError(RuntimeError):
    pass


def _sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _tokens(text):
    return len(TOKEN_RE.findall(text))


def _instance(info):
    return info["key"], info.get("proof_sha256") or ""


def _decode_at(text, marker):
    start = text.index(marker) + len(marker)
    return json.JSONDecoder().raw_decode(text, start)


def parse_native_digest(prompt):
    if C.DIGEST_MARKER not in prompt:
        return []
    return _decode_at(prompt, C.DIGEST_MARKER)[0]


def _region(entry):
    return list(entry.get("fragments") or ()) or [entry]


def parse_cm_prompt(prompt):
    """Parse the actual final CM prompt and the text regions used by mention checks."""
    native_sections = []
    for digest in parse_native_digest(prompt):
        for field in ("cmd_templates", "test_invocations", "check_commands"):
            native_sections.extend(value for value in digest.get(field) or [] if isinstance(value, str))
        for failure in digest.get("failed_commands") or []:
            native_sections.extend(value for value in (failure.get("cmd"), failure.get("error"))
                                   if isinstance(value, str))
    if CM_MARKER not in prompt:
        return {"view": None, "catalogue": [], "sections": {"native_digest": native_sections},
                "cm_text": None}
    text = prompt.split(CM_MARKER, 1)[1]
    sessions = _decode_at(text, DIGEST_HEADER)[0]
    excerpts = _decode_at(text, EXCERPTS_HEADER)[0]
    comments = _decode_at(text, COMMENTS_HEADER)[0]
    counts = _decode_at(text, SIGNALS_HEADER)[0]
    catalogue_marker = "equivalent proofs are refused.\n"
    catalogue = _decode_at(text, catalogue_marker)[0] if catalogue_marker in text else []
    sections = {
        "native_digest": native_sections,
        "cm_catalogue": [value for entry in catalogue for value in
                         (entry.get("claim"), entry.get("injection")) if isinstance(value, str)],
        "cm_sessions": [sequence.get("message") for session in sessions
                        for sequence in session.get("sequences") or []
                        if isinstance(sequence.get("message"), str)],
        "cm_excerpt_text": [region.get("text") for entry in excerpts for region in _region(entry)
                            if isinstance(region.get("text"), str)],
        "cm_comments": [comment.get("text") for comment in comments
                        if isinstance(comment.get("text"), str)],
    }
    view = {"sessions": sessions, "excerpts": excerpts, "comments": comments,
            "counts": counts.get("counts", counts)}
    return {"view": view, "catalogue": catalogue, "sections": sections, "cm_text": text}


def _same_root(first, second):
    try:
        return Path(first).resolve() == Path(second).resolve()
    except (OSError, RuntimeError, TypeError, ValueError):
        return first == second


def _proof_state(origin, root, proof, reason=None):
    """Keep origin and current-root freshness separate, including invalid proofs."""
    if not proof:
        return {"proof_verified": False, "proof_verified_current": False,
                "context": {"invalid_proof"}, "reason": reason or "proof-unavailable"}
    try:
        verified = bool(verify_proof(origin or root, proof))
    except Exception:
        verified = False
    try:
        current = bool(verify_proof(root or origin, proof))
    except Exception:
        current = False
    context = set()
    if not verified:
        context.add("invalid_proof")
    if not current and not _same_root(origin or root, root or origin):
        context.add("stale_in_current_root")
    return {"proof_verified": verified, "proof_verified_current": current,
            "context": context,
            "reason": reason or (None if verified else "stale-proof")}


def _proof_info_for_unit(listed, unit, origin, root, proof, reason=None):
    state = _proof_state(origin, root, proof, reason)
    qualified = (proof or {}).get("symbol") or listed
    path = (proof or {}).get("path") or unit.get("path") or ""
    info = {"key": f"{path}::{qualified}", "path": path, "symbol": qualified,
            "proof_sha256": (proof or {}).get("sha256") or "",
            "proof_verified": state["proof_verified"],
            "proof_verified_current": state["proof_verified_current"],
            "context": set(state["context"])}
    return info, state["reason"]


def _unit_proof_rows(unit, root):
    """All declarations retained in a unit, not only those passing prevalidation."""
    origin = unit.get("origin") or root
    path = unit.get("path") or ""
    rows = []
    if unit.get("partial"):
        symbols = unit.get("symbols") or {}
        for listed, proof in symbols.items():
            info, _reason = _proof_info_for_unit(listed, unit, origin, root, proof)
            rows.append((listed, info, proof))
        content = unit.get("content")
        if isinstance(content, str):
            declarations, reason = declarations_of(path, content.encode("utf-8"))
            if reason is None:
                covered = {(proof or {}).get("symbol") or listed
                           for listed, proof in symbols.items()}
                for declaration in declarations:
                    parsed = declaration["symbol"]
                    if any(parsed == name or parsed.endswith("." + name)
                           or name.endswith("." + parsed) for name in covered):
                        continue
                    info, _reason = _proof_info_for_unit(
                        parsed, unit, origin, root, None, "proof-not-observed")
                    rows.append((parsed, info, None))
        return rows
    content = unit.get("content")
    if not isinstance(content, str):
        return rows
    data = content.encode("utf-8")
    declarations, reason = declarations_of(path, data)
    if reason is not None:
        return rows
    for declaration in declarations:
        listed = declaration["symbol"]
        proof, resolve_reason = resolve_symbol(origin, path, data, listed)
        info, _reason = _proof_info_for_unit(
            listed, unit, origin, root, proof, resolve_reason)
        rows.append((listed, info, proof))
    return rows


def _proof_info(digest, root, ref, symbol):
    try:
        evidence, session, origin, reason = digest.evidence({"ref": ref, "symbol": symbol}, root)
    except Exception as exc:
        return None, f"{type(exc).__name__}"
    if evidence is None:
        return None, reason or "out-of-digest"
    proof = dict(evidence)
    proof.pop("observed", None)
    info, _reason = _proof_info_for_unit(
        symbol, {"path": proof.get("path") or ""}, origin or root, root, proof, reason)
    info["session"] = session
    return info, None


def _known_symbols(digest, root):
    """Return path/qualified names and proof state for every retained declaration."""
    knowledge = {}
    by_path = {}
    for session in digest.sessions:
        for unit in session.get("units") or []:
            try:
                rows = _unit_proof_rows(unit, root)
            except Exception:
                continue
            for _listed, info, _proof in rows:
                instance = _instance(info)
                previous = knowledge.get(instance)
                if previous is None:
                    knowledge[instance] = info
                else:
                    previous["proof_verified"] = (previous["proof_verified"]
                                                  or info["proof_verified"])
                    previous["proof_verified_current"] = (
                        previous.get("proof_verified_current", False)
                        or info.get("proof_verified_current", False))
                    previous["context"].update(info.get("context") or ())
                by_path.setdefault(info["path"], set()).add(info["symbol"])
    return knowledge, by_path


def _merge(occurrences, info, *, location, context=None, ref=None, candidate=None, reason=None,
           version=None):
    instance = _instance(info)
    row = occurrences.setdefault(instance, {
        "key": info["key"], "path": info["path"], "symbol": info["symbol"],
        "proof_sha256": info.get("proof_sha256") or "",
        "proof_verified": bool(info.get("proof_verified")),
        "proof_verified_current": bool(info.get("proof_verified_current")), "refs": set(),
        "locations": set(), "candidate_ids": set(), "reasons": set(), "versions": set(),
        "context": set(info.get("context") or ()),
    })
    row["proof_verified"] = row["proof_verified"] or bool(info.get("proof_verified"))
    row["proof_verified_current"] = (row["proof_verified_current"]
                                     or bool(info.get("proof_verified_current")))
    row["context"].update(info.get("context") or ())
    row["locations"].add(location)
    if ref:
        row["refs"].add(ref)
    if candidate:
        row["candidate_ids"].add(candidate)
    if reason:
        row["reasons"].add(reason)
    if version:
        row["versions"].add(version)
    if context:
        row["context"].update(context)
    return instance


def _absorb_row(occurrences, row):
    """Merge one measured occurrence without losing refs from another final prompt."""
    instance = _instance(row)
    if instance not in occurrences:
        occurrences[instance] = copy.deepcopy(row)
        return
    current = occurrences[instance]
    current["proof_verified"] = current["proof_verified"] or row.get("proof_verified", False)
    current["proof_verified_current"] = (current.get("proof_verified_current", False)
                                         or row.get("proof_verified_current", False))
    for field in ("refs", "locations", "candidate_ids", "reasons", "versions", "context"):
        current[field].update(row.get(field) or ())


def measure_view(view, digest, root):
    """Measure listed symbols and declarations actually present in a rendered CM view."""
    occurrences, listed, text_instances, unresolved = {}, set(), set(), []
    listing_instances, listing_refs = [], set()
    listing_total = 0
    knowledge, by_path = _known_symbols(digest, root)
    for path, version, ref, symbol in sorted(P.presented_pairs(view, digest=digest, root=root)):
        listing_total += 1
        listing_refs.add(ref)
        info, reason = _proof_info(digest, root, ref, symbol)
        if info is None:
            unresolved.append({"path": path, "symbol": symbol, "ref": ref, "reason": reason})
            continue
        instance = _merge(occurrences, info, location="excerpt_symbols", ref=ref, version=version)
        listed.add(instance)
        listing_instances.append(instance)
    for entry in view.get("excerpts") or []:
        path = entry.get("path") or ""
        for region in _region(entry):
            text = region.get("text") or ""
            if not text:
                continue
            declarations, reason = declarations_of(path, text.encode("utf-8"))
            if reason is not None:
                unresolved.append({"path": path, "reason": reason, "region": "excerpt_text"})
                continue
            for declaration in declarations:
                parsed = declaration["symbol"]
                candidates = sorted(name for name in by_path.get(path, set())
                                    if name == parsed or name.endswith("." + parsed)
                                    or parsed.endswith("." + name))
                if len(candidates) != 1:
                    unresolved.append({"path": path, "symbol": parsed,
                                       "reason": ("ambiguous-text-declaration" if candidates
                                                  else "unknown-text-declaration")})
                    continue
                qualified = candidates[0]
                ref = P.ref_for_symbol(view, entry, region, qualified, digest=digest, root=root)
                info, reason = _proof_info(digest, root, ref, qualified) if ref else (None, "no-ref")
                if info is None:
                    unresolved.append({"path": path, "symbol": qualified, "reason": reason,
                                       "region": "excerpt_text"})
                    continue
                instance = _merge(occurrences, info, location="excerpt_text", ref=ref,
                                  version=entry.get("version"))
                text_instances.add(instance)
    return {"occurrences": occurrences, "listed": listed, "text": text_instances,
            "unresolved": unresolved, "knowledge": knowledge, "by_path": by_path,
            "listing_total": listing_total, "listing_instances": listing_instances,
            "listing_refs": listing_refs}


def _mention_scan(parsed, visible, knowledge, attributed_text_names=()):
    """Find excluded names outside text already attributed to a region's own proof."""
    sections = parsed["sections"]
    attributed_text_names = set(attributed_text_names)
    by_qualified = {}
    by_short = {}
    for instance, info in knowledge.items():
        by_qualified.setdefault(info["symbol"], set()).add(instance)
        by_short.setdefault(info["symbol"].rsplit(".", 1)[-1], set()).add(instance)
    mentions, ambiguous = [], []

    def locations(name, *, qualified):
        if qualified:
            pattern = rf"(?<![\w.]){re.escape(name)}(?![\w.])"
        else:
            pattern = rf"(?<!\w){re.escape(name)}(?!\w)"
        rx = re.compile(pattern)
        return sorted(location for location, texts in sections.items()
                      if not (location == "cm_excerpt_text" and name in attributed_text_names)
                      and any(rx.search(text or "") for text in texts))

    for name, candidates in sorted(by_qualified.items()):
        excluded = {instance for instance in candidates if instance not in visible}
        where = locations(name, qualified=True)
        if not where or not excluded:
            continue
        keys = {key for key, _fp in candidates}
        if len(keys) > 1 or len(candidates) > 1:
            ambiguous.append({"name": name,
                              "candidates": sorted(key for key, _fp in candidates),
                              "instances": [{"key": key, "proof_sha256": fp}
                                            for key, fp in sorted(candidates)],
                              "locations": where,
                              "reason": "ambiguous-path" if len(keys) > 1 else "ambiguous-proof"})
            continue
        for instance in sorted(excluded):
            info = knowledge[instance]
            mentions.append({"key": info["key"], "path": info["path"], "symbol": info["symbol"],
                             "proof_sha256": info.get("proof_sha256") or "",
                             "locations": where, "attribution": "qualified"})
    for name, candidates in sorted(by_short.items()):
        excluded = {instance for instance in candidates if instance not in visible}
        if not excluded or any("." in knowledge[instance]["symbol"] for instance in candidates):
            continue
        where = locations(name, qualified=False)
        if not where:
            continue
        if len(candidates) > 1:
            ambiguous.append({"name": name, "candidates": sorted(key for key, _fp in candidates),
                              "locations": where, "reason": "ambiguous-short-name"})
            continue
        instance = next(iter(excluded))
        info = knowledge[instance]
        mentions.append({"key": info["key"], "path": info["path"], "symbol": info["symbol"],
                         "proof_sha256": info.get("proof_sha256") or "",
                         "locations": where, "attribution": "bare"})
    return mentions, ambiguous


def measure_prompt(prompt, digest, root, *, extra_knowledge=None):
    parsed = parse_cm_prompt(prompt)
    if parsed["view"] is None:
        measured = {"occurrences": {}, "listed": set(), "text": set(), "unresolved": [],
                    "knowledge": _known_symbols(digest, root)[0], "by_path": {},
                    "listing_total": 0, "listing_instances": [], "listing_refs": set()}
    else:
        measured = measure_view(parsed["view"], digest, root)
    knowledge = dict(measured["knowledge"])
    if extra_knowledge:
        knowledge.update(extra_knowledge)
    structural = set(measured["listed"]) | set(measured["text"])
    attributed_text_names = {row["symbol"] for row in measured["occurrences"].values()
                             if "excerpt_text" in row["locations"]}
    mentions, ambiguous = _mention_scan(parsed, structural, knowledge, attributed_text_names)
    mention_instances = set()
    for mention in mentions:
        info = dict(mention)
        mention_instances.add(_instance(info))
    return {**measured, "mentions": mentions, "mention_instances": mention_instances,
            "ambiguous_mentions": ambiguous, "structural": structural,
            "all_visible": structural | mention_instances,
            "reintroduced_declarations": set(measured["text"]) - set(measured["listed"]),
            "cm_participation": parsed["view"] is not None,
            "catalogue_entries": len(parsed["catalogue"]),
            "cm_sha256": _sha(parsed["cm_text"]) if parsed["cm_text"] is not None else None,
            "cm_digest_sha256": (_sha(parsed["cm_text"][parsed["cm_text"].index(DIGEST_HEADER):])
                                 if parsed["cm_text"] is not None else None)}


def measure_response(raw, digest, root):
    """Measure product-eligible response citations; admission and caps stay separate."""
    occurrences, unresolved, native_candidates = {}, [], 0
    if not raw:
        return occurrences, unresolved, native_candidates
    match = re.search(r"\{.*\}", raw, re.S)
    if not match:
        return occurrences, [{"reason": "invalid-response:no-json-object"}], native_candidates
    try:
        payload = json.loads(match.group(0))
    except (TypeError, ValueError, json.JSONDecodeError) as exc:
        return occurrences, [{"reason": f"invalid-response:{type(exc).__name__}"}], native_candidates
    if not isinstance(payload, dict):
        return occurrences, [{"reason": "invalid-response:not-an-object"}], native_candidates
    _extractors, facts = native_distiller.parse_payload(raw)
    raw_facts = payload.get("facts") or []
    if not isinstance(raw_facts, list):
        return occurrences, [{"reason": "invalid-response:facts-not-a-list"}], native_candidates
    if len(facts) != len(raw_facts):
        unresolved.append({"reason": "parse-payload-filtered",
                           "dropped": len(raw_facts) - len(facts)})
    for fact in facts:
        kind_keys = [key for key in ("source", "sources", "dependencies") if key in fact]
        if not kind_keys:
            native_candidates += 1
            continue
        sources = next((fact[key] for key in kind_keys if isinstance(fact[key], list)), None)
        if sources is None:
            unresolved.append({"reason": "invalid-source-shape", "candidate": fact.get("id")})
            continue
        for source in sources:
            if not isinstance(source, dict):
                unresolved.append({"reason": "invalid-source-shape", "candidate": fact.get("id")})
                continue
            info, reason = _proof_info(digest, root, source.get("ref"), source.get("symbol"))
            if info is None:
                unresolved.append({"ref": source.get("ref"), "symbol": source.get("symbol"),
                                   "reason": reason})
                continue
            _merge(occurrences, info, location="response", ref=source.get("ref"),
                   candidate=fact.get("id"))
    return occurrences, unresolved, native_candidates


def measure_admissions(log, digest, root):
    admitted, rejected = {}, {}
    for row in log:
        spec = row["spec"]
        target = admitted if row["admitted"] else rejected
        for source in spec.get("sources") or []:
            info, reason = _proof_info(digest, root, source.get("ref"), source.get("symbol"))
            if info is None:
                continue
            _merge(target, info, location="admitted" if row["admitted"] else "rejected",
                   ref=source.get("ref"), candidate=spec.get("id"),
                   reason=row.get("reason"))
    return admitted, rejected


def _public_occurrences(occurrences, context, *, selected=None):
    rows = []
    for instance, row in occurrences.items():
        if selected is not None and instance not in selected:
            continue
        value = {key: value for key, value in row.items()
                 if key not in {"refs", "locations", "candidate_ids", "reasons", "versions", "context"}}
        value.update({"refs": sorted(row["refs"]), "locations": sorted(row["locations"]),
                      "candidate_ids": sorted(row["candidate_ids"]),
                      "reasons": sorted(row["reasons"]), "versions": sorted(row["versions"]),
                      "context": sorted(row["context"] | set(context.get(instance, ())))})
        rows.append(value)
    return sorted(rows, key=lambda row: (row["key"], row["proof_sha256"]))


def _public_mentions(mentions):
    return sorted(mentions, key=lambda row: (row["key"], row["proof_sha256"], row["locations"]))


class ContextTracker:
    """Compare each tick's pending observations with the previous tick, not merely its iid."""

    def __init__(self):
        self.knowledge = {}
        self.keys = set()
        self.comments = set()
        self.associations = set()
        self.versions = {}      # path::symbol -> catalogue versions it was observed under

    def evaluate(self, pending):
        context, records = {}, []
        current_fp = {}
        for item in pending:
            unit, root = item["unit"], item["root"]
            session = item.get("session", unit)
            proof_rows = _unit_proof_rows(unit, root)
            for listed, info, proof in proof_rows:
                current_fp.setdefault(N.identity(proof) if proof else "", set()).add(
                    _instance(info))
            try:
                sequences = N.sequence_fps(session, root)
            except Exception:
                sequences = {}
            records.append({"unit": unit, "session": session, "root": root,
                            "proofs": proof_rows, "sequences": sequences})
        for record in records:
            unit, root = record["unit"], record["root"]
            origin = unit.get("origin") or root
            refs = set(unit.get("refs") or ())
            new_comment = any(_sha(comment.get("text") or "") not in self.comments
                              and refs.intersection(comment.get("refs") or ())
                              for comment in unit.get("comments") or ())
            sequences = record["sequences"]
            new_associations = {frozenset(fps) for fps in sequences.values()
                                if len(fps) > 1 and frozenset(fps) not in self.associations}
            for _listed, info, proof in record["proofs"]:
                instance = _instance(info)
                key = info["key"]
                cold = key not in self.keys
                new_version = not cold and instance not in self.knowledge
                unchanged = instance in self.knowledge
                # The declaration's own body is unchanged, but the file carrying it was observed
                # under a catalogue version it was never seen under: the code around it changed.
                version = N.unit_version(unit)
                file_changed = bool(key in self.versions and version
                                    and version not in self.versions[key])
                # A proofless row carries no identity: it can never match an association.
                decl_fp = N.identity(proof) if proof else ""
                common = any(decl_fp in association for association in new_associations)
                dependency = False
                if common and not cold:
                    for association in new_associations:
                        if decl_fp not in association:
                            continue
                        for other_fp in association - {decl_fp}:
                            others = current_fp.get(other_fp, set())
                            if any(other[0] != key and other not in self.knowledge
                                   for other in others):
                                dependency = True
                flags = set(info.get("context") or ())
                if cold:
                    flags.add("cold_start")
                if new_version:
                    flags.add("new_version")
                if unchanged:
                    flags.add("unchanged_replay")
                if new_comment:
                    flags.add("new_comment")
                if common:
                    flags.add("common_study")
                if dependency:
                    flags.add("dependency_change")
                if file_changed:
                    flags.add("file_version_changed")
                if unchanged and not (new_comment or common or dependency or new_version or cold
                                      or file_changed):
                    flags.add("pure_reread")
                if not info["proof_verified"]:
                    flags.add("invalid_proof")
                context.setdefault(instance, set()).update(flags)
        return context, records

    def update(self, records, cycle):
        for record in records:
            unit, root = record["unit"], record["root"]
            for comment in unit.get("comments") or []:
                self.comments.add(_sha(comment.get("text") or ""))
            try:
                self.associations.update(frozenset(fps) for fps in N.sequence_fps(
                    record["session"], root).values() if len(fps) > 1)
            except Exception:
                pass
            for _listed, info, _proof in record["proofs"]:
                instance = _instance(info)
                self.keys.add(info["key"])
                version = N.unit_version(unit)
                if version:
                    self.versions.setdefault(info["key"], set()).add(version)
                previous = self.knowledge.get(instance)
                if previous is None:
                    self.knowledge[instance] = copy.deepcopy(
                        dict(info, first_cycle=cycle, last_cycle=cycle))
                else:
                    previous["last_cycle"] = cycle
                    previous["proof_verified"] = previous["proof_verified"] or info["proof_verified"]
                    previous["proof_verified_current"] = (
                        previous.get("proof_verified_current", False)
                        or info.get("proof_verified_current", False))
                    previous["context"].update(info.get("context") or ())

    def all_knowledge(self):
        return dict(self.knowledge)


class StudyCodeMemory(OfflineCodeMemory):
    def __init__(self, repo):
        super().__init__(repo)
        self.admission_log = []
        self.last_outcome = None

    def _admit(self, spec):
        before = copy.deepcopy(spec)
        outcome = super()._admit(spec)
        self.admission_log.append({"spec": before, "admitted": outcome[0], "reason": outcome[1]})
        return outcome

    def _apply_proposals(self, extractors, facts):
        before = set(self.facts)
        admitted = super()._apply_proposals(extractors, facts)
        self.last_outcome = {"proposed": len(facts), "admitted": admitted,
                             "new_ids": sorted(set(self.facts) - before),
                             "rejected": dict(self.rejected or {})}
        return admitted


class StudyRunner:
    """Offline scripted runner; raw prompts/responses stay in memory and never enter reports.

    `on_call` is an optional observer `on_call(row, raw_response)` invoked after each call, the
    single seam a validation harness uses to capture the exact prompts a real model would be
    sent. It observes; it never replaces the scripted responder.
    """

    def __init__(self, responder, fail_calls=(), on_call=None):
        self.responder = responder
        self.fail_calls = set(fail_calls)
        self.on_call = on_call
        self.calls = []

    def __call__(self, prompt, model="agent"):
        index = len(self.calls)
        row = {"kind": "shared" if prompt.startswith(SHARED_PREFIX) else "native",
               "model": model, "prompt": prompt, "chars": len(prompt),
               "tokens": _tokens(prompt), "sha256": _sha(prompt), "error": None,
               "raw_response": None}
        if index in self.fail_calls:
            row["error"] = "RuntimeError: offline-timeout"
            self.calls.append(row)
            if self.on_call is not None:
                self.on_call(row, None)
            raise RuntimeError("offline-timeout")
        try:
            raw = self.responder(prompt, index)
        except Exception as exc:
            row["error"] = f"{type(exc).__name__}: {exc}"
            self.calls.append(row)
            if self.on_call is not None:
                self.on_call(row, None)
            raise
        row["raw_response"] = raw
        row["response_tokens"] = _tokens(raw)
        row["effective_tokens"] = row["tokens"] + 5 * row["response_tokens"]
        self.calls.append(row)
        if self.on_call is not None:
            self.on_call(row, raw)
        return raw, None

    def estimate_effective(self, prompt, raw):
        return _tokens(prompt) + 5 * _tokens(raw or "")


class TickObservation:
    def __init__(self, *args, **kwargs):
        self.tick_rows = []
        super().__init__(*args, **kwargs)

    def _maybe_propose(self):
        if self.runner is None or not self.window:
            return
        start = len(self.runner.calls)
        render_start = len(getattr(self, "render_reports", []))
        super()._maybe_propose()
        self.tick_rows.append({
            "fold": self.now, "start": start, "end": len(self.runner.calls),
            "native_admission": copy.deepcopy(getattr(self, "last_admission", None)),
            "render_reports": copy.deepcopy(getattr(self, "render_reports", [])[render_start:]),
        })


class StudyObservedDistiller(TickObservation, ObservedDistiller):
    pass


class StudyCleanupDistiller(TickObservation, ContextCleanupDistiller):
    pass


class NoveltyAdapter:
    """Existing novelty view/prompt with fixed-cadence retry and native fallback preserved."""

    def __init__(self, cm, repo, shared):
        self.cm, self.repo, self.shared = cm, repo, shared
        self.history = N.PresentationHistory(f"{repo}/vibe")
        self.retry = N.RetryBook()
        self.view = {"excerpts": []}
        self.record = None
        self.report = {}
        self.presented = set()
        self.info = N.info_fp(())
        self.forced = set()
        self.save_completed = False
        self.last_gate = None
        self.preparation_error = None
        self.render_error = None
        self.catalogue_at_render = []
        self.participation = None
        self.root = None

    @property
    def rejected(self):
        return self.cm.rejected or {}

    def prepare(self, root, fold):
        self.root = root
        self.view, self.record, self.report = {"excerpts": []}, None, {}
        self.presented, self.info = set(), N.info_fp(())
        self.save_completed, self.preparation_error = False, None
        self.render_error = None
        self.forced = self.retry.force_triples()
        try:
            self.view, self.report, self.record = N.arm_view(
                self.cm.digest, root, self.history, "novelty",
                force=self.forced, suppress=self.retry.suppress_triples())
            self.presented = N.triples_of(self.view)
            self.info = N.info_fp(self.presented)
            self.retry.lapse_missing(fold, self.presented)
        except Exception as exc:
            self.preparation_error = f"{type(exc).__name__}: {exc}"

    def has_proposal_sources(self):
        self.participation = bool(self.view.get("excerpts"))
        return self.participation

    def _proposal_prompt(self):
        # Harmonized with the product, then scoped to the view: the prompt carries the same
        # proposer catalogue the witness arm renders, limited to the claims whose proofs the
        # selection still shows, so the catalogue cannot reintroduce a suppressed symbol.
        try:
            self.catalogue_at_render = N.catalogue_for_view(
                self.cm, self.cm.digest, self.root, self.view)
            return P.render_prompt(self.view, self.repo, catalogue=self.catalogue_at_render)
        except Exception as exc:
            self.render_error = f"{type(exc).__name__}: {exc}"
            raise

    def _apply_proposals(self, extractors, facts):
        return self.cm._apply_proposals(extractors, facts)

    def save(self, root):
        self.save_completed = True

    def gate(self, native, root, fold):
        self.shared.counts = None
        start_calls = len(native.runner.calls)
        start_retry = len(self.retry.events)
        self.prepare(root, fold)
        if self.preparation_error:
            self.last_gate = {"outcome": "preparation-error", "error": self.preparation_error,
                              "retry_events": self.retry.events[start_retry:]}
            return False
        result = self.shared.propose(native)
        calls = native.runner.calls[start_calls:]
        failed = (bool(self.render_error) or any(call.get("error") for call in calls)
                  or (result and self.shared.counts is None))
        if failed:
            if self.presented:
                self.retry.on_failure(fold, self.info, self.presented,
                                      self.render_error or "offline-runner-error")
            outcome = "error"
        elif not result:
            outcome = "declined-no-source" if not self.presented else "declined-shared"
        elif self.save_completed:
            proposed = (self.cm.last_outcome or {}).get("proposed", 0)
            self.retry.on_usable(fold, self.presented, empty=not proposed)
            if self.record is not None:
                self.record()
                self.record = None
            outcome = "usable"
        else:
            if self.presented:
                self.retry.on_failure(fold, self.info, self.presented, "proposal-not-saved")
            outcome = "error"
        self.last_gate = {"outcome": outcome, "participation": self.participation,
                          "presented": len(self.presented), "report": copy.deepcopy(self.report),
                          "retry_events": copy.deepcopy(self.retry.events[start_retry:]),
                          "error": self.render_error or self.preparation_error}
        return result


def _distinct_candidates(view, tick, digest, root):
    """Script useful candidates once per path+qualified name+own proof, with fresh refs."""
    candidates, seen = [], set()
    for entry in view.get("excerpts") or []:
        for region in P.entry_regions(entry):
            for symbol in region.get("symbols") or []:
                refs = list(region.get("refs") or entry.get("refs") or ())
                for ref in refs:
                    evidence, _session, origin, _reason = digest.evidence(
                        {"ref": ref, "symbol": symbol}, root)
                    if evidence is None:
                        continue
                    proof = dict(evidence)
                    proof.pop("observed", None)
                    try:
                        if not verify_proof(origin or root, proof) or not verify_proof(root, proof):
                            continue
                    except Exception:
                        continue
                    qualified = proof.get("symbol") or symbol
                    path = proof.get("path") or entry.get("path") or ""
                    identity = (path, qualified, proof.get("sha256") or "")
                    if identity in seen:
                        break
                    seen.add(identity)
                    claim = f"mechanism number {tick} about {path}::{qualified}"
                    candidates.append({"id": f"m{tick}-{len(candidates)}", "claim": claim,
                                       "injection": claim,
                                       "sources": [{"ref": ref, "symbol": qualified}],
                                       "detector": {"kind": "proof"}})
                    break
                if len(candidates) >= P.MAX_CANDS:
                    return candidates
    return candidates


def _format_occurrence(row):
    fp = (row.get("proof_sha256") or "no-proof")[:12]
    context = ",".join(row.get("context") or ()) or "carried-window"
    refs = len(row.get("refs") or ())
    return f"{row['key']}@{fp} [{context}; refs={refs}]"


def _example(rows, limit=6):
    return [_format_occurrence(row) for row in rows[:limit]]


def _relation_candidates(view, tick, digest, root):
    """Script one admissible two-symbol relation only when both sides are visible."""
    options = []
    for entry in view.get("excerpts") or []:
        for region in P.entry_regions(entry):
            refs = list(region.get("refs") or entry.get("refs") or ())
            for symbol in region.get("symbols") or []:
                for ref in refs:
                    evidence, session, origin, _reason = digest.evidence(
                        {"ref": ref, "symbol": symbol}, root)
                    if evidence is None:
                        continue
                    proof = dict(evidence)
                    proof.pop("observed", None)
                    try:
                        if not verify_proof(origin or root, proof) or not verify_proof(root, proof):
                            continue
                    except Exception:
                        continue
                    qualified = proof.get("symbol") or symbol
                    path = proof.get("path") or entry.get("path") or ""
                    options.append({"symbol": symbol, "ref": ref, "session": session,
                                    "origin": origin, "key": f"{path}::{qualified}"})
    for index, left in enumerate(options):
        for right in options[index + 1:]:
            if (left["session"] != right["session"] or left["origin"] != right["origin"]
                    or left["key"] == right["key"]):
                continue
            names = [left["symbol"], right["symbol"]]
            claim = f"relation {names[0]} with {names[1]} at tick {tick}"
            return [{"id": f"relation-{tick}", "claim": claim, "injection": claim,
                     "sources": [{"ref": left["ref"], "symbol": left["symbol"]},
                                 {"ref": right["ref"], "symbol": right["symbol"]}],
                     "detector": {"kind": "proof"}}]
    return []


def run_arm(sessions, *, policy, cadence=5, cm_repo="synthetic/repo",
            native_repo="synthetic/repo", generic=False, responder_mode="visibility",
            fail_calls=(), final_root_mode="product", on_call=None, responder=None):
    """Drive real folds; product admission is default, attempt mode is explicit.

    `on_call` is forwarded to the runner as an observer of each (prompt, response) pair. The
    default responder is the offline scripted one; an explicit `responder(prompt, index)` can
    supply validated real responses through the same fold and admission path.
    """
    if policy not in POLICIES:
        raise StudyError(f"unknown-policy:{policy}")
    if final_root_mode not in {"product", "attempt"}:
        raise StudyError(f"unknown-final-root-mode:{final_root_mode}")
    previous_cadence = native_distiller.PROPOSE_EVERY
    native_distiller.PROPOSE_EVERY = int(cadence)
    state = {"root": None, "fold": 0}
    try:
        cm = StudyCodeMemory(cm_repo)
        cm.generic = bool(generic)
        cm.host = "vibe"
        cm.runner = None
        shared = SharedProposer()
        shared.root = "offline-no-write"
        adapter = NoveltyAdapter(cm, cm_repo, shared) if policy == "novelty" else None

        def respond(prompt, _index):
            if responder is not None:
                return responder(prompt, _index)
            parsed = parse_cm_prompt(prompt)
            if parsed["view"] is None:
                return EMPTY_RESPONSE
            if responder_mode == "distinct":
                candidates = _distinct_candidates(parsed["view"], state["fold"], cm.digest, state["root"])
            elif responder_mode == "relation":
                candidates = _relation_candidates(parsed["view"], state["fold"], cm.digest, state["root"])
            else:
                candidates = P.simulated_candidates(parsed["view"], state["fold"],
                                                    digest=cm.digest, root=state["root"])
            return json.dumps({"extractors": [], "facts": candidates}, sort_keys=True,
                              separators=(",", ":"))

        runner = StudyRunner(respond, fail_calls=fail_calls, on_call=on_call)
        native_class = StudyCleanupDistiller if policy == "same_as" else StudyObservedDistiller
        native = native_class(native_repo, runner=runner, model="offline-study")
        if adapter is None:
            shared.stage = cm
            native.shared_propose = shared.propose
        else:
            shared.stage = adapter
            native.shared_propose = lambda current: adapter.gate(current, state["root"], state["fold"])
        tracker = ContextTracker()
        pending, ticks, folds = [], [], []
        previous = None

        for fold, session in enumerate(sessions, 1):
            root = str(session["root"])
            state.update({"root": root, "fold": fold})
            cm.workspace = root
            cm.final_root = root if final_root_mode == "attempt" else None
            cm.admission_log = []
            cm.last_outcome = None
            native.last_admission = None
            if adapter is not None:
                adapter.last_gate = None
            observed = session["observed"]
            if isinstance(observed, dict):
                unit = copy.deepcopy(observed)
                cm.digest.absorb(unit)
            else:
                unit = cm.absorb(str(observed), iid=session["attempt_iid"], captures=None,
                                 scope=session.get("scope"), recovery={})
                if not unit or not unit.get("units"):
                    raise StudyError("cm-unit-missing")
                if any(entry.get("partial") for entry in unit["units"]):
                    raise StudyError("partial-real-trace-requires-captures")
            for entry in unit.get("units") or [unit]:
                pending.append({"fold": fold, "unit": entry, "session": unit, "root": root})
            cm.update(str(session["transcript"]), iid=session["iid"],
                      resolved=session.get("resolved"), absorb_digest=False)
            projected_due = native.now + 1 - native.last_propose >= int(cadence)
            context, records = tracker.evaluate(pending) if projected_due else ({}, [])
            retry_start = len(adapter.retry.events) if adapter is not None else 0
            tick_start = len(native.tick_rows)
            shared.counts = None
            native.update(str(session["transcript"]), iid=session["iid"],
                          resolved=session.get("resolved"))
            new_ticks = native.tick_rows[tick_start:]
            if bool(new_ticks) != projected_due:
                raise StudyError(f"cadence-mismatch:fold-{fold}")
            fold_row = {"fold": fold, "iid": session["iid"], "due": bool(new_ticks),
                        "call_types": [call["kind"] for call in runner.calls[
                            new_ticks[0]["start"]:new_ticks[0]["end"]]] if new_ticks else [],
                        "native_window_iids": [digest.get("iid") for digest in native.window],
                        "native_raw_sessions": len(native.raw_window),
                        "cm_digest_sessions": len(cm.digest.sessions)}
            folds.append(fold_row)
            if not new_ticks:
                continue
            if len(new_ticks) != 1:
                raise StudyError(f"multiple-ticks:fold-{fold}")
            tick = new_ticks[0]
            calls = copy.deepcopy(runner.calls[tick["start"]:tick["end"]])
            prompt_rows = [measure_prompt(call["prompt"], cm.digest, root,
                                          extra_knowledge=tracker.all_knowledge()) for call in calls]
            response_rows = [measure_response(call.get("raw_response"), cm.digest, root)
                             for call in calls]
            admitted, rejected = measure_admissions(cm.admission_log, cm.digest, root)
            occurrences = {}
            listed, text, mentions, all_visible = set(), set(), set(), set()
            reintroduced, ambiguous = set(), []
            listing_instances, listing_refs = [], set()
            listing_total = 0
            prompt_unresolved = []
            for measured in prompt_rows:
                for instance, row in measured["occurrences"].items():
                    _absorb_row(occurrences, row)
                listed.update(measured["listed"])
                text.update(measured["text"])
                mentions.update(measured["mention_instances"])
                all_visible.update(measured["all_visible"])
                reintroduced.update(measured["reintroduced_declarations"])
                ambiguous.extend(measured["ambiguous_mentions"])
                prompt_unresolved.extend(measured["unresolved"])
                listing_total += measured["listing_total"]
                listing_instances.extend(measured["listing_instances"])
                listing_refs.update(measured["listing_refs"])
            cited = {}
            native_candidates = 0
            citation_unresolved = []
            for response_occurrences, unresolved, native_count in response_rows:
                citation_unresolved.extend(unresolved)
                native_candidates += native_count
                for instance, row in response_occurrences.items():
                    _absorb_row(cited, row)
            structural = listed | text
            repeated = structural & (previous["visible"] if previous else set())
            new_visible = structural - (previous["visible"] if previous else set())
            removed = (previous["visible"] if previous else set()) - structural
            forced = set()
            if adapter is not None:
                for row in occurrences.values():
                    for version in row["versions"]:
                        symbol = row["symbol"]
                        if (row["path"], version, symbol) in adapter.forced:
                            forced.add(_instance(row))
            for instance in forced:
                if instance in occurrences:
                    occurrences[instance]["context"].add("retry_legitimate")
            context = dict(context)
            for instance, flags in context.items():
                if instance in occurrences:
                    occurrences[instance]["context"].update(flags)
            for instance, row in cited.items():
                row["context"].update(context.get(instance, ()))
            for instance, row in admitted.items():
                row["context"].update(context.get(instance, ()))
            for instance, row in rejected.items():
                row["context"].update(context.get(instance, ()))
            visible_rows = _public_occurrences(occurrences, context, selected=structural)
            cited_rows = _public_occurrences(cited, context)
            admitted_rows = _public_occurrences(admitted, context)
            rejected_rows = _public_occurrences(rejected, context)
            previous_rows = previous["occurrence_rows"] if previous else {}
            removed_rows = [previous_rows[instance] for instance in sorted(removed)
                            if instance in previous_rows]
            sensitivity = None
            if adapter is not None and adapter.view.get("excerpts"):
                # The prompt now carries the catalogue, as the product's does. This row measures
                # what that catalogue adds, render-only -- never a call: the mentions and
                # declarations present with it and absent from the same view without it.
                knowledge = tracker.all_knowledge()
                with_catalogue = measure_prompt(
                    CM_MARKER + P.render_prompt(adapter.view, cm_repo,
                                                catalogue=adapter.catalogue_at_render),
                    cm.digest, root, extra_knowledge=knowledge)
                without_catalogue = measure_prompt(
                    CM_MARKER + P.render_prompt(adapter.view, cm_repo),
                    cm.digest, root, extra_knowledge=knowledge)
                added_mentions = (with_catalogue["mention_instances"]
                                  - without_catalogue["mention_instances"])
                sensitivity = {"render_only_not_a_call": True,
                               "catalogue_entries": len(adapter.catalogue_at_render),
                               "reintroduced_mentions": _public_mentions(
                                   [row for row in with_catalogue["mentions"]
                                    if _instance(row) in added_mentions]),
                               "reintroduced_declarations": _public_occurrences(
                                   with_catalogue["occurrences"], context,
                                   selected=(with_catalogue["structural"]
                                             - without_catalogue["structural"]))}
            row = {
                "fold": fold, "iid": session["iid"], "calls": [
                    {key: value for key, value in call.items()
                     if key not in {"prompt", "raw_response"}} for call in calls],
                "runner_calls": len(calls),
                "shared_calls": sum(call["kind"] == "shared" for call in calls),
                "native_calls": sum(call["kind"] == "native" for call in calls),
                "prompt_chars": sum(call["chars"] for call in calls),
                "prompt_tokens_estimated": sum(call["tokens"] for call in calls),
                "response_tokens_estimated": sum(call.get("response_tokens", 0) for call in calls),
                "effective_tokens_estimated": sum(call.get("effective_tokens", 0) for call in calls),
                "call_errors": [call["error"] for call in calls if call.get("error")],
                "cm_participation": any(measured["cm_participation"] for measured in prompt_rows),
                "catalogue_entries": sum(measured["catalogue_entries"] for measured in prompt_rows),
                "cm_sha256": [measured["cm_sha256"] for measured in prompt_rows],
                "cm_digest_sha256": [measured["cm_digest_sha256"] for measured in prompt_rows],
                "visible": visible_rows, "cited": cited_rows, "admitted": admitted_rows,
                "rejected": rejected_rows,
                "repeated_unchanged": _public_occurrences(occurrences, context, selected=repeated),
                "new_visible": _public_occurrences(occurrences, context, selected=new_visible),
                "removed_since_previous": removed_rows,
                "reintroduced_declarations": _public_occurrences(
                    occurrences, context, selected=reintroduced),
                "reintroduced_mentions": _public_mentions([
                    mention for measured in prompt_rows for mention in measured["mentions"]]),
                "ambiguous_mentions": ambiguous,
                "cited_outside_visible": _public_occurrences(
                    cited, context, selected=set(cited) - (all_visible | mentions)),
                "admitted_outside_visible": _public_occurrences(
                    admitted, context, selected=set(admitted) - (all_visible | mentions)),
                "citation_unresolved": citation_unresolved,
                "prompt_unresolved": prompt_unresolved,
                "native_candidates": native_candidates,
                "native_admission": tick["native_admission"],
                "proposal_counts": copy.deepcopy(shared.counts),
                "cm_outcome": {key: value for key, value in (cm.last_outcome or {}).items()
                               if key != "new_ids"},
                "gate": copy.deepcopy(adapter.last_gate) if adapter is not None else {
                    "outcome": "current-product"},
                "retry_events": copy.deepcopy(adapter.retry.events[retry_start:])
                if adapter is not None else [],
                "render_reports": tick["render_reports"],
                "catalogue_sensitivity": sensitivity,
                "example": {
                    "visible": _example(visible_rows), "repeated_unchanged": _example(
                        _public_occurrences(occurrences, context, selected=repeated)),
                    "new_visible": _example(_public_occurrences(occurrences, context,
                                                               selected=new_visible)),
                    "removed_since_previous": _example(removed_rows),
                },
                "counts": {
                    "visible": len(structural), "all_visible": len(all_visible | mentions),
                    "visible_listings": listing_total, "visible_refs": len(listing_refs),
                    "repeated_unchanged_listings": sum(
                        instance in repeated for instance in listing_instances),
                    "new_visible_listings": sum(
                        instance in new_visible for instance in listing_instances),
                    "cited": len(cited), "admitted": len(admitted), "rejected": len(rejected),
                    "repeated_unchanged": len(repeated), "new_visible": len(new_visible),
                    "removed_since_previous": len(removed),
                    "reintroduced_declarations": len(reintroduced),
                    "reintroduced_mentions": sum(len(measured["mentions"]) for measured in prompt_rows),
                    "prompt_unresolved": len(prompt_unresolved),
                    "ambiguous_mentions": len(ambiguous),
                },
                "_internal": {"visible": structural, "all_visible": all_visible | mentions,
                              "cited": set(cited), "admitted": set(admitted),
                              "repeated": repeated, "new_visible": new_visible,
                              "occurrence_map": occurrences},
            }
            # Keep complete previous rows for removed-symbol explanations.
            row["_internal"]["occurrence_rows"] = {
                instance: next((value for value in visible_rows
                                if (value["key"], value["proof_sha256"]) == instance), None)
                for instance in structural}
            ticks.append(row)
            previous = {"visible": structural, "all_visible": all_visible | mentions,
                        "cited": set(cited), "admitted": set(admitted),
                        "occurrence_rows": row["_internal"]["occurrence_rows"]}
            tracker.update(records, fold)
            pending = []
        return {"policy": policy, "cm": cm, "native": native, "shared": shared,
                "adapter": adapter, "runner": runner, "ticks": ticks, "folds": folds,
                "tracker": tracker, "cadence": int(cadence),
                "responder_mode": responder_mode, "final_root_mode": final_root_mode,
                "response_provenance": ("external-responder" if responder is not None else
                                        "scripted-visibility-follower-not-model-behaviour")}
    finally:
        native_distiller.PROPOSE_EVERY = previous_cadence


def compare_arms(results):
    """Compare identical ticks and classify every omitted symbol instance."""
    results = {policy: results[policy] for policy in POLICIES}
    potentially_useful = results["witness"].get("responder_mode") in {"distinct", "relation"}
    due = {policy: [row["fold"] for row in result["ticks"]] for policy, result in results.items()}
    if len({tuple(value) for value in due.values()}) != 1:
        raise StudyError(f"tick-mismatch:{due}")
    comparisons = []
    for index, fold in enumerate(due["witness"]):
        base = results["witness"]["ticks"][index]
        row = {"fold": fold, "arms": {}}
        for policy in POLICIES:
            tick = results[policy]["ticks"][index]
            internal = tick["_internal"]
            omitted = base["_internal"]["visible"] - internal["visible"]
            added = internal["visible"] - base["_internal"]["visible"]
            omission_rows = []
            base_map = base["_internal"]["occurrence_map"]
            for instance in sorted(omitted):
                occurrence = base_map.get(instance)
                if occurrence is None:
                    continue
                context = set(occurrence["context"])
                cited = instance in base["_internal"]["cited"]
                admitted = instance in base["_internal"]["admitted"]
                new_context = (instance in base["_internal"]["new_visible"]
                               or bool(context.intersection(
                                   {"cold_start", "new_version", "new_comment", "common_study",
                                    "dependency_change", "retry_legitimate",
                                    "file_version_changed"})))
                repeated = (instance in base["_internal"]["repeated"]
                            or bool(context.intersection({"pure_reread", "unchanged_replay"})))
                classifications = []
                if repeated:
                    classifications.append("repeated_unchanged_removed")
                if new_context:
                    classifications.append("new_or_contextual_omission")
                if admitted and not new_context and potentially_useful:
                    classifications.append("useful_unchanged_masked")
                public = _public_occurrences({instance: occurrence}, {instance: context})[0]
                omission_rows.append({"symbol": public, "classifications": classifications,
                                      "cited_in_witness": cited, "admitted_in_witness": admitted})
            added_rows = _public_occurrences(internal["occurrence_map"], {}, selected=added)
            row["arms"][policy] = {
                "runner_calls": tick["runner_calls"], "shared_calls": tick["shared_calls"],
                "native_calls": tick["native_calls"], "call_errors": tick["call_errors"],
                "prompt_chars": tick["prompt_chars"],
                "prompt_tokens_estimated": tick["prompt_tokens_estimated"],
                "visible_count": tick["counts"]["visible"],
                "visible_listings": tick["counts"]["visible_listings"],
                "visible_refs": tick["counts"]["visible_refs"],
                "repeated_unchanged_count": tick["counts"]["repeated_unchanged"],
                "repeated_unchanged_listings": tick["counts"]["repeated_unchanged_listings"],
                "cited_count": tick["counts"]["cited"], "admitted_count": tick["counts"]["admitted"],
                "prompt_unresolved": tick["counts"]["prompt_unresolved"],
                "ambiguous_mentions": tick["counts"]["ambiguous_mentions"],
                "cm_sha256": tick["cm_sha256"],
                "cm_digest_sha256": tick["cm_digest_sha256"],
                "cm_suffix_parity_with_witness": tick["cm_sha256"] == base["cm_sha256"],
                "cm_digest_parity_with_witness": (tick["cm_digest_sha256"]
                                                  == base["cm_digest_sha256"]),
                "cm_parity_note": ("catalogue-uuid-or-composition-differs"
                                   if tick["cm_sha256"] != base["cm_sha256"]
                                   and tick["cm_digest_sha256"] == base["cm_digest_sha256"]
                                   else None),
                "omitted_vs_witness": omission_rows, "added_vs_witness": added_rows,
                "omission_classifications": dict(Counter(
                    classification for omission in omission_rows
                    for classification in omission["classifications"])),
                "example_before": base["example"]["visible"],
                "example_after": tick["example"]["visible"],
                "example_repeated_unchanged": tick["example"]["repeated_unchanged"],
                "example_omitted": [_format_occurrence(omission["symbol"])
                                    for omission in omission_rows[:6]],
            }
        comparisons.append(row)
    return {"due_ticks": due, "cycles": comparisons}


def _dropped_by_cap(ticks, kind):
    return sum(((row.get("proposal_counts") or {}).get(kind) or {}).get("dropped_by_cap", 0)
               for row in ticks)


def arm_summary(result):
    ticks = result["ticks"]
    return {
        "policy": result["policy"], "cadence": result["cadence"],
        "final_root_mode": result["final_root_mode"],
        "due_ticks": len(ticks), "tick_folds": [row["fold"] for row in ticks],
        "runner_calls": sum(row["runner_calls"] for row in ticks),
        "shared_calls": sum(row["shared_calls"] for row in ticks),
        "native_calls": sum(row["native_calls"] for row in ticks),
        "call_errors": sum(len(row["call_errors"]) for row in ticks),
        "cm_dropped_by_cap": _dropped_by_cap(ticks, "code_memory"),
        "native_dropped_by_cap": _dropped_by_cap(ticks, "native"),
        "prompt_chars": sum(row["prompt_chars"] for row in ticks),
        "prompt_tokens_estimated": sum(row["prompt_tokens_estimated"] for row in ticks),
        "response_tokens_estimated": sum(row["response_tokens_estimated"] for row in ticks),
        "effective_tokens_estimated": sum(row["effective_tokens_estimated"] for row in ticks),
        "visible": sum(row["counts"]["visible"] for row in ticks),
        "all_visible": sum(row["counts"]["all_visible"] for row in ticks),
        "visible_listings": sum(row["counts"]["visible_listings"] for row in ticks),
        "visible_refs": sum(row["counts"]["visible_refs"] for row in ticks),
        "repeated_unchanged_listings": sum(
            row["counts"]["repeated_unchanged_listings"] for row in ticks),
        "new_visible_listings": sum(row["counts"]["new_visible_listings"] for row in ticks),
        "cited": sum(row["counts"]["cited"] for row in ticks),
        "admitted": sum(row["counts"]["admitted"] for row in ticks),
        "repeated_unchanged": sum(row["counts"]["repeated_unchanged"] for row in ticks),
        "new_visible": sum(row["counts"]["new_visible"] for row in ticks),
        "reintroduced_declarations": sum(row["counts"]["reintroduced_declarations"] for row in ticks),
        "reintroduced_mentions": sum(row["counts"]["reintroduced_mentions"] for row in ticks),
        "prompt_unresolved": sum(row["counts"]["prompt_unresolved"] for row in ticks),
        "ambiguous_mentions": sum(row["counts"]["ambiguous_mentions"] for row in ticks),
        "token_method": TOKEN_METHOD,
        "response_provenance": result.get(
            "response_provenance", "scripted-visibility-follower-not-model-behaviour"),
    }


def public_result(result):
    return {"summary": arm_summary(result),
            "folds": result["folds"],
            "ticks": [{key: value for key, value in row.items() if key != "_internal"}
                      for row in result["ticks"]]}


def audit_report(report):
    scenarios = report.get("scenarios")
    if not isinstance(scenarios, list) or not scenarios:
        raise StudyError("report-empty")
    for scenario in scenarios:
        for policy in POLICIES:
            arm = scenario["arms"][policy]
            summary, ticks = arm["summary"], arm["ticks"]
            if (scenario.get("final_root_mode") is not None
                    and summary.get("final_root_mode") != scenario["final_root_mode"]):
                raise StudyError(f"report-root-mode:{scenario['name']}.{policy}")
            expected = {
                "due_ticks": len(ticks), "tick_folds": [row["fold"] for row in ticks],
                "runner_calls": sum(row["runner_calls"] for row in ticks),
                "shared_calls": sum(row["shared_calls"] for row in ticks),
                "native_calls": sum(row["native_calls"] for row in ticks),
                "call_errors": sum(len(row["call_errors"]) for row in ticks),
                "cm_dropped_by_cap": _dropped_by_cap(ticks, "code_memory"),
                "native_dropped_by_cap": _dropped_by_cap(ticks, "native"),
                "prompt_chars": sum(row["prompt_chars"] for row in ticks),
                "prompt_tokens_estimated": sum(row["prompt_tokens_estimated"] for row in ticks),
                "response_tokens_estimated": sum(row["response_tokens_estimated"] for row in ticks),
                "effective_tokens_estimated": sum(row["effective_tokens_estimated"] for row in ticks),
                "visible": sum(row["counts"]["visible"] for row in ticks),
                "all_visible": sum(row["counts"]["all_visible"] for row in ticks),
                "visible_listings": sum(row["counts"]["visible_listings"] for row in ticks),
                "visible_refs": sum(row["counts"]["visible_refs"] for row in ticks),
                "repeated_unchanged_listings": sum(
                    row["counts"]["repeated_unchanged_listings"] for row in ticks),
                "new_visible_listings": sum(row["counts"]["new_visible_listings"] for row in ticks),
                "cited": sum(row["counts"]["cited"] for row in ticks),
                "admitted": sum(row["counts"]["admitted"] for row in ticks),
                "repeated_unchanged": sum(row["counts"]["repeated_unchanged"] for row in ticks),
                "new_visible": sum(row["counts"]["new_visible"] for row in ticks),
                "reintroduced_declarations": sum(row["counts"]["reintroduced_declarations"]
                                                 for row in ticks),
                "reintroduced_mentions": sum(row["counts"]["reintroduced_mentions"] for row in ticks),
                "prompt_unresolved": sum(row["counts"]["prompt_unresolved"] for row in ticks),
                "ambiguous_mentions": sum(row["counts"]["ambiguous_mentions"] for row in ticks),
            }
            for key, value in expected.items():
                if summary.get(key) != value:
                    raise StudyError(f"report-total:{scenario['name']}.{policy}.{key}")
    return True


def assert_sanitized(report, forbidden=()):
    markers = ["/Users/", "/private/", "/var/folders/", "/tmp/", "/home/", "C:\\", "C:/",
               "raw_response", "raw_prompt", "Task digests (chronological):",
               "vibe-home/logs", "logs/session/unified", "journal/", *forbidden]

    def walk(value):
        if isinstance(value, dict):
            for key, item in value.items():
                if key in {"prompt", "raw_response", "raw_prompt", "api_key", "client_key",
                           "origin_directory"}:
                    raise StudyError(f"unsanitized-key:{key}")
                walk(item)
        elif isinstance(value, list):
            for item in value:
                walk(item)
        elif isinstance(value, str):
            if any(marker and marker in value for marker in markers):
                raise StudyError("unsanitized-report-string")
    walk(report)
    return True


def write_report(report, path, *, forbidden=()):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    audit_report(report)
    assert_sanitized(report, forbidden)
    path.write_text(json.dumps(report, ensure_ascii=False, sort_keys=True, indent=2) + "\n",
                    encoding="utf-8")
    restored = json.loads(path.read_text(encoding="utf-8"))
    audit_report(restored)
    assert_sanitized(restored, forbidden)
    if restored != report:
        raise StudyError("report-reread-mismatch")
    return _sha(path.read_text(encoding="utf-8"))


__all__ = [
    "CONTEXT_FLAGS", "POLICIES", "ContextTracker", "StudyError", "StudyRunner", "TOKEN_METHOD",
    "arm_summary", "assert_sanitized", "audit_report", "compare_arms", "measure_prompt",
    "measure_response", "parse_cm_prompt", "public_result", "run_arm", "write_report",
]
