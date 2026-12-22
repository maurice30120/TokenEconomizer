"""Measure the product-fold real campaign without making model or network calls.

The analysis reads exact runner prompts/responses, adjacent product state snapshots, the shared
ledger and Vibe exports. Prompt repetitions, admissions, readmissions and active duplicates are
separate measures. Quality uses the pre-declared fixture expectations and actual per-tick stock;
no retention is inferred from an earlier admission. Missing or invalid evidence stays explicit
and forces a conservative decision.
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
import tempfile
from collections import Counter, defaultdict
from pathlib import Path

EXPERIMENTS = Path(__file__).resolve().parent
REPOSITORY = EXPERIMENTS.parent
for _path in (str(REPOSITORY), str(EXPERIMENTS)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import code_memory_novelty_product_real as P  # noqa: E402
import code_memory_novelty_real_analysis as LEGACY  # noqa: E402
import code_memory_novelty_real_report as LEGACY_REPORT  # noqa: E402
from tokeneconomizer.code_memory.digest import Digest  # noqa: E402
from tokeneconomizer.code_memory.distiller import (COMMENTS_HEADER, DIGEST_HEADER,  # noqa: E402
                                                   EXCERPTS_HEADER, SIGNALS_HEADER,
                                                   description, proof_set)
from tokeneconomizer.microskills.distiller import parse_payload as PRODUCT_PARSE_PAYLOAD  # noqa: E402
from tokeneconomizer.code_memory.proof import (declarations_of, resolve_symbol,  # noqa: E402
                                               verify_proof)

QUALITY_FIELDS = ("correct_relation", "exact_value", "context_correct", "correct_answer",
                  "source_completeness", "admission_complete")
FROZEN_LOSS_FIELDS = frozenset(("correct_answer", "source_completeness", "admission_complete"))


def _load(path, default=None):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return default


def _calls(path):
    try:
        return [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines()
                if line.strip()]
    except OSError:
        return []


def _number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value == value


def _identity(proof):
    return f"{proof.get('path') or ''}::{proof.get('symbol') or ''}@{str(proof.get('sha256') or '')[:16]}"


def _proof_keys(proofs):
    return {f"{proof.get('path')}::{proof.get('symbol')}" for proof in proofs}


def _spec(record):
    return (record or {}).get("spec") or {}


def _facts(state):
    return ((state or {}).get("code_memory", {}).get("document") or {}).get("facts") or {}


def _digest(state):
    document = (state or {}).get("code_memory", {}).get("document") or {}
    return Digest.restore(document.get("digest") or {})


def _decode(text, marker):
    start = text.index(marker) + len(marker)
    return json.JSONDecoder().raw_decode(text, start)[0]


def parse_cm_prompt(prompt):
    if P.CM_MARKER not in prompt:
        return None
    text = prompt.split(P.CM_MARKER, 1)[1]
    return {"sessions": _decode(text, DIGEST_HEADER),
            "excerpts": _decode(text, EXCERPTS_HEADER),
            "comments": _decode(text, COMMENTS_HEADER),
            "counts": _decode(text, SIGNALS_HEADER)}


def measure_prompt(prompt, digest, repo):
    """Measure listed and text declarations as path+qualified-name+own-proof identities."""
    parsed = parse_cm_prompt(prompt)
    if parsed is None:
        return {"cm_participation": False, "listing": set(), "text": set(),
                "listing_occurrences": [], "text_occurrences": [], "unresolved": []}
    listing, text = set(), set()
    listing_occurrences, text_occurrences, unresolved = [], [], []
    for entry in parsed["excerpts"]:
        path = entry.get("path") or ""
        for region in entry.get("fragments") or [entry]:
            refs = region.get("refs") or entry.get("refs") or []
            symbols = region.get("symbols") or entry.get("symbols") or []
            for ref in refs:
                for symbol in symbols:
                    proof, _session, _origin, reason = digest.evidence(
                        {"ref": ref, "symbol": symbol}, str(repo))
                    if proof is None:
                        unresolved.append({"kind": "listing", "ref": ref, "symbol": symbol,
                                           "reason": reason})
                        continue
                    identity = _identity(proof)
                    listing.add(identity)
                    listing_occurrences.append(identity)
            observed = region.get("text") or ""
            if not observed:
                continue
            declarations, reason = declarations_of(path, observed.encode("utf-8"))
            if reason is not None:
                unresolved.append({"kind": "text", "path": path, "reason": reason})
            for declaration in declarations:
                proof, reason = resolve_symbol(str(repo), path, observed.encode("utf-8"),
                                               declaration["symbol"])
                if proof is None:
                    unresolved.append({"kind": "text", "path": path,
                                       "symbol": declaration["symbol"], "reason": reason})
                    continue
                identity = _identity(proof)
                text.add(identity)
                text_occurrences.append(identity)
    return {"cm_participation": True, "listing": listing, "text": text,
            "listing_occurrences": listing_occurrences, "text_occurrences": text_occurrences,
            "unresolved": unresolved}


def parse_response(raw, validation_mode="strict"):
    """Parse evidence with the campaign's declared validator, never silently repair it."""
    if validation_mode == "product":
        payload = P.product_payload(raw)
        return (payload, "answered") if payload is not None else (None, "invalid-response")
    if validation_mode != "strict":
        return None, "invalid-validation-mode"
    try:
        payload = json.loads(raw)
    except (TypeError, ValueError, json.JSONDecodeError):
        return None, "invalid-response"
    if not isinstance(payload, dict) or not isinstance(payload.get("extractors"), list) \
            or not isinstance(payload.get("facts"), list):
        return None, "invalid-response"
    return payload, "answered"


def _response_facts(raw, payload):
    """Apply the product's own fact shape filter after campaign validation."""
    try:
        _extractors, facts = PRODUCT_PARSE_PAYLOAD(raw)
    except (AttributeError, TypeError, ValueError, json.JSONDecodeError):
        return [], 0, "invalid-response"
    return facts, len(payload["facts"]) - len(facts), "answered"


def resolve_candidate(candidate, digest, repo):
    """Resolve sources as product admission does, including its observed-proof cleanup."""
    proofs, unresolved = [], []
    sources = candidate.get("sources")
    if (not isinstance(sources, list) or not sources
            or not isinstance(candidate.get("claim"), str) or not candidate["claim"].strip()
            or ("injection" in candidate and not isinstance(candidate.get("injection"), str))):
        return proofs, [{"reason": "invalid-source-or-content"}]
    identities = []
    for source in sources:
        if (not isinstance(source, dict) or not isinstance(source.get("ref"), str)
                or not source["ref"] or "\0" in source["ref"]
                or ("symbol" in source and (not isinstance(source.get("symbol"), str)
                                            or not source["symbol"]))):
            return [], [{"reason": "invalid-source-or-content"}]
        identities.append((source["ref"], source.get("symbol")))
    if len(set(identities)) != len(identities):
        return [], [{"reason": "invalid-source-or-content"}]
    for source in sources:
        try:
            proof, _session, _origin, reason = digest.evidence(source, str(repo))
        except (KeyError, TypeError, ValueError, OSError) as exc:
            unresolved.append({"reason": "invalid-source-or-content", "error": type(exc).__name__})
            continue
        if proof is None:
            unresolved.append({"source": source, "reason": reason})
        else:
            proof = dict(proof)
            proof.pop("observed", None)
            proofs.append(proof)
    return proofs, unresolved


def aggregate(rows, expectation):
    terms = expectation.get("context_terms") or []
    if not rows:
        return {"correct_relation": False, "exact_value": False,
                "context_correct": False if terms else None, "correct_answer": False,
                "source_completeness": False, "admission_complete": False}
    return {
        "correct_relation": any(row["direction_correct"] for row in rows),
        "exact_value": any(row["relation_mentioned"] and row["exact_value"] for row in rows),
        "context_correct": (any(row["context_correct"] is True for row in rows)
                            if terms else None),
        "correct_answer": any(row["correct_answer"] for row in rows),
        "source_completeness": any(row["sources_complete"] for row in rows),
        "admission_complete": any(row["admitted_complete"] for row in rows),
    }


def score_candidate(candidate, expectation, cited, admitted, *, cited_identities=None,
                    admitted_identities=None):
    scored = LEGACY.score_candidate(candidate, expectation, cited, admitted)
    expected = set(expectation.get("expected_proof_identities") or [])
    if expected:
        cited_ids = set(cited_identities or [])
        admitted_ids = set(admitted_identities or [])
        scored["sources_complete"] = scored["sources_complete"] and expected <= cited_ids
        scored["admitted_complete"] = scored["admitted_complete"] and expected <= admitted_ids
        scored["correct_answer"] = scored["correct_answer"] and expected <= cited_ids
        scored["expected_proof_identities"] = sorted(expected)
        scored["cited_proof_identities"] = sorted(cited_ids)
        scored["admitted_proof_identities"] = sorted(admitted_ids)
    return scored


def _contract_valid(proofs, repo):
    return bool(proofs) and repo is not None and all(
        verify_proof(str(repo), proof) for proof in proofs)


def stock_scores(state, expectation, repo=None):
    rows = []
    for fact_id, record in _facts(state).items():
        spec = _spec(record)
        proofs = [proof for proof in spec.get("proof") or [] if isinstance(proof, dict)]
        if repo is not None and not _contract_valid(proofs, repo):
            continue
        keys = _proof_keys(proofs)
        identities = {_identity(proof) for proof in proofs}
        active = keys if (record.get("life") or {}).get("state") == "ACTIVE" else set()
        active_identities = identities if active else set()
        candidate = {"id": fact_id, "claim": spec.get("claim"),
                     "injection": spec.get("injection")}
        rows.append(score_candidate(candidate, expectation, keys, active,
                                    cited_identities=identities,
                                    admitted_identities=active_identities))
    return aggregate(rows, expectation)


def active_duplicates(state, repo=None):
    exact, shared = defaultdict(list), defaultdict(set)
    for fact_id, record in _facts(state).items():
        if (record.get("life") or {}).get("state") != "ACTIVE":
            continue
        spec = _spec(record)
        proofs = [proof for proof in spec.get("proof") or [] if isinstance(proof, dict)]
        if repo is not None and not _contract_valid(proofs, repo):
            continue
        exact[(description(spec.get("claim")), proof_set(spec))].append(fact_id)
        for proof in proofs:
            if proof.get("symbol"):
                shared[_identity(proof)].add(fact_id)
    exact_rows = [{"facts": sorted(ids)} for ids in exact.values() if len(ids) > 1]
    shared_rows = [{"identity": identity, "facts": sorted(ids)}
                   for identity, ids in shared.items() if len(ids) > 1]
    return {"exact_claim_and_proof_duplicates": exact_rows,
            "shared_proof_identities_distinct_mechanisms_allowed": shared_rows,
            "exact_duplicate_groups": len(exact_rows),
            "shared_proof_identity_groups": len(shared_rows)}


def _changed_facts(before, after):
    old, new = _facts(before), _facts(after)
    return {fact_id: record for fact_id, record in new.items()
            if fact_id not in old or _spec(old[fact_id]) != _spec(record)}


def match_admissions(candidates, before, after):
    """Match candidates to actual new/changed facts, consuming each changed fact once."""
    changed = _changed_facts(before, after)
    unconsumed = set(changed)
    matched = []
    for row in candidates:
        row["admission"] = "unresolved" if row.get("unresolved") else "not-admitted"
        row["admitted_fact"] = None
        row["admitted_keys"] = set()
        if row.get("unresolved"):
            continue
        spec = {"proof": row["proofs"]}
        for fact_id in sorted(unconsumed):
            stored = _spec(changed[fact_id])
            if (description(stored.get("claim")) == description(row["candidate"].get("claim"))
                    and proof_set(stored) == proof_set(spec)):
                row["admission"] = "admitted"
                row["admitted_fact"] = fact_id
                proofs = [proof for proof in stored.get("proof") or [] if isinstance(proof, dict)]
                row["admitted_keys"] = _proof_keys(proofs)
                row["admitted_identities"] = sorted({_identity(proof) for proof in proofs})
                unconsumed.remove(fact_id)
                matched.append(row)
                break
    return matched, changed, sorted(unconsumed)


def _snapshot(fold_dir, name):
    return _load(fold_dir / f"{name}.json")


def _adjacent_snapshot(arm_dir, fold, name):
    direct = _snapshot(arm_dir / "folds" / f"fold-{fold}", name)
    if direct is not None:
        return direct, "direct"
    if name == "before" and fold > 1:
        previous = _snapshot(arm_dir / "folds" / f"fold-{fold - 1}", "after")
        if previous is not None:
            return previous, "previous-fold-after"
    if name == "after":
        following = _snapshot(arm_dir / "folds" / f"fold-{fold + 1}", "before")
        if following is not None:
            return following, "next-fold-before"
    return None, "missing"


def _runner_calls(arm_dir, result, records, sidecall_prefix="none", fold=None):
    fold = result.get("fold", fold)
    path = arm_dir / "folds" / f"fold-{fold}" / "runner-calls.json"
    rows = _load(path)
    if rows is not None:
        return rows
    by_index = {row.get("call_index"): row for row in records}
    rows = []
    prefix = P.SIDECALL_PREFIX if sidecall_prefix == "vibe" else ""
    for meta in result.get("calls", []):
        record = by_index.get(meta.get("call_index")) or {}
        try:
            sent = Path(record.get("prompt_file") or "").read_text(encoding="utf-8")
        except OSError:
            sent = ""
        prompt = sent[len(prefix):] if prefix and sent.startswith(prefix) else sent
        rows.append(dict(meta, prompt=prompt, raw_response=record.get("raw_response"),
                         record_status=record.get("status")))
    return rows


def _sent_prompt_errors(record, prompt, sidecall_prefix, index):
    expected = (P.SIDECALL_PREFIX if sidecall_prefix == "vibe" else "") + prompt
    errors = []
    if not record:
        return expected, errors
    if record.get("sent_prompt_sha256") != P.sha_text(expected):
        errors.append(f"sent-prompt-hash-mismatch:{index}")
    try:
        sent = Path(record.get("prompt_file") or "").read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        sent = None
    if sent is None:
        errors.append(f"sent-prompt-file-missing:{index}")
    else:
        if P.sha_text(sent) != record.get("sent_prompt_sha256"):
            errors.append(f"sent-prompt-file-hash-mismatch:{index}")
        if sent != expected:
            errors.append(f"sent-prompt-bytes-mismatch:{index}")
    return expected, errors


def _public_measure(measured):
    return {"cm_participation": measured["cm_participation"],
            "listing_identities": sorted(measured["listing"]),
            "text_identities": sorted(measured["text"]),
            "reintroduced_text_identities": sorted(measured["text"] - measured["listing"]),
            "ref_symbol_pair_occurrences": len(measured["listing_occurrences"]),
            "unique_listing_identities": len(measured["listing"]),
            "intra_prompt_duplicate_ref_symbol_pairs": (len(measured["listing_occurrences"])
                                                        - len(measured["listing"])),
            "text_declaration_occurrences": len(measured["text_occurrences"]),
            "intra_prompt_duplicate_text_declarations": (len(measured["text_occurrences"])
                                                         - len(measured["text"])),
            "unresolved": measured["unresolved"]}


def _expectations(protocol, scenario, fold, repo=None):
    row = protocol["expectations"][scenario][str(fold)]
    rows = [("primary", row["primary"])] + [("secondary", item) for item in row["secondary"]]
    if repo is None:
        return rows
    enriched = []
    for label, expectation in rows:
        item = dict(expectation)
        if item.get("new_version"):
            identities = set()
            for symbol in item["relation"]:
                path = repo / item["path"]
                try:
                    observed = path.read_bytes()
                except OSError:
                    continue
                proof, _reason = resolve_symbol(str(repo), item["path"], observed, symbol)
                if proof is not None:
                    identities.add(_identity(proof))
            item["expected_proof_identities"] = sorted(identities)
        enriched.append((label, item))
    return enriched


def analyze_tick(out, scenario, flag, fold, protocol):
    """Analyze against an isolated fold repo; never mutate the campaign fixture."""
    with tempfile.TemporaryDirectory(prefix="novelty-product-analysis-") as workspace:
        fixture = Path(workspace) / "fixture"
        repo = fixture / "repo"
        P._init_repo(repo)
        P.materialize_fold(repo, fixture, P.scenario_spec(scenario), fold)
        return _analyze_tick_at_repo(out, scenario, flag, fold, protocol, fixture, repo)


def _analyze_tick_at_repo(out, scenario, flag, fold, protocol, fixture, repo):
    arm_dir = out / "arms" / f"{scenario}-{flag}"
    fold_dir = arm_dir / "folds" / f"fold-{fold}"
    result = _load(fold_dir / "result.json", {})
    protocol_mode = protocol.get("validation_mode")
    protocol_prefix = protocol.get("sidecall_prefix")
    validation_mode = result.get("validation_mode") or protocol_mode or "strict"
    sidecall_prefix = result.get("sidecall_prefix") or protocol_prefix or "none"
    records = _calls(arm_dir / "calls.jsonl")
    by_index = {row.get("call_index"): row for row in records}
    before, before_source = _adjacent_snapshot(arm_dir, fold, "before")
    after, after_source = _adjacent_snapshot(arm_dir, fold, "after")
    digest = _digest(after)
    calls = _runner_calls(arm_dir, result, records, sidecall_prefix, fold)
    call_errors = result.get("call_errors")
    if call_errors is None:
        call_errors = [call.get("error") for call in result.get("calls", []) if call.get("error")]
    worker_error = result.get("error")
    row = {"scenario": scenario, "flag": flag, "fold": fold,
           "worker_instance": result.get("worker_instance"), "worker_pid": result.get("worker_pid"),
           "fold_status": result.get("status"), "call_errors": call_errors or [],
           "worker_error": worker_error,
           "validation_mode": validation_mode, "sidecall_prefix": sidecall_prefix,
           "before_snapshot": before_source, "after_snapshot": after_source,
           "calls": [], "response_quality": {}, "stock_quality": {}, "admissions": [],
           "provenance_errors": []}
    if protocol_mode is not None and result.get("validation_mode") != protocol_mode:
        row["provenance_errors"].append("fold-protocol-validation-mode-mismatch")
    if protocol_prefix is not None and result.get("sidecall_prefix") != protocol_prefix:
        row["provenance_errors"].append("fold-protocol-sidecall-prefix-mismatch")
    if not result:
        row["provenance_errors"].append("missing-fold-result")
    elif result.get("status") == "error" or worker_error:
        row["provenance_errors"].append("fold-worker-error")
    novelty = ((after or {}).get("code_memory", {}).get("document") or {}).get("novelty") or {}
    retries = novelty.get("retries") or {}
    row["retry_events"] = [{"tick": event.get("tick"), "kind": event.get("kind"),
                            "info": event.get("info")}
                           for event in retries.get("events") or [] if isinstance(event, dict)]
    row["retry_pending_count"] = len(retries.get("pending") or {})
    row["history_declarations"] = len((novelty.get("history") or {}).get("declarations") or {})
    if before is None or after is None:
        row["provenance_errors"].append("missing-adjacent-state-snapshot")
    candidates = []
    for call in calls:
        index = call.get("call_index")
        record = by_index.get(index) or {}
        prompt = call.get("prompt") or ""
        raw = call.get("raw_response")
        call_row = {"call_index": index, "kind": call.get("kind"),
                    "prompt_sha256": P.sha_text(prompt) if prompt else None,
                    "expected_prompt_sha256": call.get("prompt_sha256"),
                    "record_status": record.get("status")}
        if call_row["prompt_sha256"] != call.get("prompt_sha256"):
            row["provenance_errors"].append(f"prompt-hash-mismatch:{index}")
        if record and record.get("prompt_sha256") != call.get("prompt_sha256"):
            row["provenance_errors"].append(f"record-prompt-hash-mismatch:{index}")
        expected_sent, sent_errors = _sent_prompt_errors(record, prompt, sidecall_prefix, index)
        row["provenance_errors"].extend(sent_errors)
        call_row["sent_prompt_sha256"] = record.get("sent_prompt_sha256")
        call_row["expected_sent_prompt_sha256"] = P.sha_text(expected_sent)
        measured = measure_prompt(prompt, digest, repo) if prompt else {
            "cm_participation": False, "listing": set(), "text": set(),
            "listing_occurrences": [], "text_occurrences": [], "unresolved": []}
        call_row["prompt_measure"] = _public_measure(measured)
        payload, status = parse_response(raw, validation_mode)
        facts = []
        filtered_invalid = 0
        if status == "answered":
            facts, filtered_invalid, status = _response_facts(raw, payload)
        call_row["response_status"] = status
        call_row["filtered_invalid_fact_entries"] = filtered_invalid
        call_row["response_quality"] = {}
        if call.get("kind") == "native":
            call_row["assessment"] = "cm-not-asked-native-fallback"
        elif status != "answered":
            call_row["assessment"] = status
        else:
            call_row["assessment"] = "scored-shared-response"
            for candidate in facts:
                if not any(key in candidate for key in ("source", "sources", "dependencies")):
                    continue
                proofs, unresolved = resolve_candidate(candidate, digest, repo)
                candidates.append({"candidate": candidate, "proofs": proofs,
                                   "unresolved": unresolved, "call_index": index})
        call_row["usage"] = record.get("usage")
        call_row["cost_usd"] = record.get("cost_usd")
        call_row["session_id_sha256"] = (P.sha_text(str(record.get("session_id")))[:16]
                                         if record.get("session_id") else None)
        row["calls"].append(call_row)
    matched, changed, unconsumed = match_admissions(candidates, before, after)
    for candidate in candidates:
        expectation_rows = []
        for label, expectation in _expectations(protocol, scenario, fold, repo):
            cited = _proof_keys(candidate["proofs"])
            scored = score_candidate(candidate["candidate"], expectation, cited,
                                     candidate.get("admitted_keys", set()),
                                     cited_identities={_identity(proof) for proof in candidate["proofs"]},
                                     admitted_identities=set(candidate.get("admitted_identities") or []))
            expectation_rows.append((label, scored))
        candidate["quality"] = {label: scored for label, scored in expectation_rows}
    for label, expectation in _expectations(protocol, scenario, fold, repo):
        rows = [score_candidate(candidate["candidate"], expectation,
                                _proof_keys(candidate["proofs"]),
                                candidate.get("admitted_keys", set()),
                                cited_identities={_identity(proof) for proof in candidate["proofs"]},
                                admitted_identities=set(candidate.get("admitted_identities") or []))
                for candidate in candidates]
        shared = [call for call in row["calls"] if call.get("kind") == "shared"]
        row["response_quality"][label] = (aggregate(rows, expectation) if shared and all(
            call["response_status"] == "answered" for call in shared) else {
                field: None for field in QUALITY_FIELDS})
        row["stock_quality"][label] = (stock_scores(after, expectation, repo) if after is not None
                                       else {field: None for field in QUALITY_FIELDS})
    ledger = ((result.get("ledger") or {}).get("injection") or {}).get("shared_proposals") or {}
    ledger_admitted = (ledger.get("code_memory") or {}).get("admitted")
    row["admission_reconciliation"] = {"derived_candidates": len(matched),
                                       "changed_stock_facts": len(changed),
                                       "ledger_admitted": ledger_admitted,
                                       "unmatched_changed_facts": unconsumed}
    if ledger_admitted is not None and (ledger_admitted != len(changed)
                                        or ledger_admitted != len(matched)):
        row["provenance_errors"].append("admission-count-mismatch")
    for candidate in matched:
        identities = set(candidate.get("admitted_identities") or [])
        row["admissions"].append({"call_index": candidate["call_index"],
                                  "identities": sorted(identities),
                                  "admitted_fact_sha256": P.sha_text(candidate["admitted_fact"])[:16]})
    row["active_duplicates"] = active_duplicates(after, repo) if after is not None else None
    row["candidate_details"] = [{"call_index": candidate["call_index"],
                                 "admission": candidate["admission"],
                                 "unresolved": candidate["unresolved"],
                                 "quality": candidate["quality"]} for candidate in candidates]
    return row


def _usage_variability(records):
    attempted = [row for row in records if not str(row.get("status", "")).startswith("not-run")]
    result = {}
    for field in ("input_tokens", "output_tokens", "total_tokens"):
        values = [(row.get("usage") or {}).get(field) for row in attempted]
        known = [value for value in values if _number(value)]
        result[field] = {"min": min(known) if known else None,
                         "max": max(known) if known else None,
                         "mean": statistics.fmean(known) if known else None,
                         "pstdev": statistics.pstdev(known) if len(known) > 1 else None,
                         "known_calls": len(known), "attempted_calls": len(attempted)}
    return result


def analyze_arm(out, scenario, flag, protocol):
    arm_dir = out / "arms" / f"{scenario}-{flag}"
    records = _calls(arm_dir / "calls.jsonl")
    ticks = [analyze_tick(out, scenario, flag, fold, protocol) for fold in P.TICKS]
    previous_retry_events = Counter()
    for tick in ticks:
        current = Counter(json.dumps(event, sort_keys=True) for event in tick["retry_events"])
        new_events = current - previous_retry_events
        delta = []
        for event in tick["retry_events"]:
            key = json.dumps(event, sort_keys=True)
            if new_events[key]:
                delta.append(event)
                new_events[key] -= 1
        tick["retry_events_cumulative_count"] = sum(current.values())
        tick["retry_events"] = delta
        previous_retry_events = current
    identity_ticks = defaultdict(set)
    duplicate_ref_pairs = duplicate_text = reintroduced = 0
    for tick in ticks:
        for call in tick["calls"]:
            measured = call["prompt_measure"]
            duplicate_ref_pairs += measured["intra_prompt_duplicate_ref_symbol_pairs"]
            duplicate_text += measured["intra_prompt_duplicate_text_declarations"]
            reintroduced += len(measured["reintroduced_text_identities"])
            for identity in measured["listing_identities"]:
                identity_ticks[identity].add(tick["fold"])
    repetitions = {identity: sorted(folds) for identity, folds in identity_ticks.items()
                   if len(folds) > 1}
    previous_tick_identities = set()
    admissions = []
    for tick in ticks:
        tick_identities = {identity for event in tick["admissions"]
                           for identity in event["identities"]}
        for event in tick["admissions"]:
            identities = set(event["identities"])
            event["readmissions"] = sorted(identities & previous_tick_identities)
            event["new_identities"] = sorted(identities - previous_tick_identities)
            admissions.append(event)
        previous_tick_identities.update(tick_identities)
    readmissions = [identity for event in admissions for identity in event["readmissions"]]
    complete = all(tick.get("fold_status") == "completed" and not tick.get("worker_error")
                   and len(tick["calls"]) == 1
                   and tick["calls"][0].get("record_status") == "answered"
                   and tick["calls"][0].get("response_status") == "answered"
                   and not tick["call_errors"] for tick in ticks)
    return {"scenario": scenario, "flag": flag, "ticks": ticks, "complete_real_calls": complete,
            "prompt_repetitions": repetitions,
            "intra_prompt_duplicate_ref_symbol_pairs": duplicate_ref_pairs,
            "intra_prompt_duplicate_text_declarations": duplicate_text,
            "reintroduced_text_identity_occurrences": reintroduced,
            "admission_events": len(admissions),
            "readmission_identity_events": len(readmissions),
            "readmission_identities": sorted(set(readmissions)),
            "usage": LEGACY.usage_summary(records), "context": LEGACY.context_summary(records),
            "variability": _usage_variability(records),
            "provenance_errors": sorted({error for tick in ticks
                                         for error in tick["provenance_errors"]})}


def _quality(row, channel, label, field):
    return (row.get(channel) or {}).get(label, {}).get(field)


def _usable_paired_tick(tick):
    if (tick.get("fold_status") != "completed" or tick.get("worker_error")
            or len(tick.get("calls") or []) != 1 or tick.get("call_errors")):
        return False
    call = tick["calls"][0]
    return (call.get("response_status") == "answered"
            and call.get("record_status") in (None, "answered"))


def compare_scenario(out, scenario, off, on, protocol):
    cycles, losses, redundant, regressions = [], [], [], []
    for fold in P.TICKS:
        left = next(tick for tick in off["ticks"] if tick["fold"] == fold)
        right = next(tick for tick in on["ticks"] if tick["fold"] == fold)
        paired_usable = _usable_paired_tick(left) and _usable_paired_tick(right)
        for label, _expectation in _expectations(protocol, scenario, fold):
            for field in QUALITY_FIELDS:
                before = _quality(left, "response_quality", label, field)
                after = _quality(right, "response_quality", label, field)
                off_stock = _quality(left, "stock_quality", label, field)
                on_stock = _quality(right, "stock_quality", label, field)
                item = {"fold": fold, "expectation": label, "component": field,
                        "off_response": before, "on_response": after,
                        "off_stock": off_stock, "on_stock": on_stock,
                        "paired_evidence_usable": paired_usable,
                        "attribution": "paired-arm-cumulative-difference-not-single-variable"}
                if field in FROZEN_LOSS_FIELDS:
                    if paired_usable and before is True and after is not True and on_stock is not True:
                        losses.append(item)
                    elif paired_usable and before is True and after is not True and on_stock is True:
                        target = regressions if after is False else redundant
                        target.append(item)
                    if paired_usable and off_stock is True and on_stock is False:
                        losses.append(dict(item, mechanism="actual-stock-difference"))
                elif paired_usable and before is True and after is False and on_stock is True:
                    # Descriptive disclosure only; these fields never enter the frozen decision.
                    regressions.append(item)
        cycles.append({"fold": fold, "off": left, "on": right})
    off_usage, on_usage = off["usage"], on["usage"]
    tokens_delta = (on_usage.get("total_tokens") - off_usage.get("total_tokens")
                    if _number(on_usage.get("total_tokens")) and _number(off_usage.get("total_tokens"))
                    else None)
    cost_delta = (on_usage.get("cost_usd") - off_usage.get("cost_usd")
                  if _number(on_usage.get("cost_usd")) and _number(off_usage.get("cost_usd"))
                  else None)
    first_off = off["ticks"][0]["calls"][0] if off["ticks"][0]["calls"] else {}
    first_on = on["ticks"][0]["calls"][0] if on["ticks"][0]["calls"] else {}
    parity = (first_off.get("prompt_sha256") == first_on.get("prompt_sha256")
              if first_off and first_on else None)
    return {"scenario": scenario, "cycles": cycles, "losses": losses,
            "redundant_omissions": redundant, "response_regressions": regressions,
            "total_tokens_delta": tokens_delta, "cost_usd_delta": cost_delta,
            "initial_prompt_parity": parity,
            "off_baseline_correct": any(_quality(tick, "response_quality", "primary",
                                                 "correct_answer") is True
                                        for tick in off["ticks"])}


def decide(arms, scenarios, provenance, model, validation_mode="strict"):
    complete = all(arm["complete_real_calls"] for arm in arms.values())
    real = provenance.get("real_model_evidence") is True
    clean = not provenance.get("errors") and not model.get("mismatches")
    parity = all(scene["initial_prompt_parity"] is True for scene in scenarios)
    baseline = all(scene["off_baseline_correct"] for scene in scenarios)
    economics = all(_number(arm["usage"].get("total_tokens"))
                    and _number(arm["usage"].get("cost_usd")) for arm in arms.values())
    losses = [loss for scene in scenarios for loss in scene["losses"]]
    loss_scenarios = sorted({scene["scenario"] for scene in scenarios
                             for loss in scene["losses"]
                             if loss.get("component") in {"correct_answer", "source_completeness"}})
    invalid = sum((arm["usage"].get("call_status_counts") or {}).get("invalid-response", 0)
                  for arm in arms.values())
    reasons = []
    if not complete:
        reasons.append("missing-invalid-or-incomplete-real-calls")
    if invalid:
        reasons.append("strict-validator-product-fidelity-limit" if validation_mode == "strict"
                       else "invalid-product-response-calls")
    if not real:
        reasons.append("not-real-model-evidence")
    if not clean:
        reasons.append("provenance-or-model-settings-mismatch")
    if not parity:
        reasons.append("initial-prompt-parity-failed")
    if not baseline:
        reasons.append("off-baseline-not-established")
    if not economics:
        reasons.append("economics-unknown")
    if losses:
        reasons.append("useful-information-loss-candidates")
    evidence_valid = (complete and real and clean and parity and baseline and economics
                      and invalid == 0)
    reject = evidence_valid and len(loss_scenarios) >= 2
    if reject:
        reasons.append("reject-threshold-two-scenarios")
    decision = ("reject" if reject else
                "adopt_for_further_validation" if evidence_valid and not losses else "defer")
    return {"recommended_decision": decision, "production_adoption": False,
            "reasons": sorted(set(reasons)), "all_real_calls_complete": complete,
            "real_model_evidence": real, "provenance_clean": clean,
            "initial_prompt_parity": parity, "off_baseline_established": baseline,
            "economics_known": economics, "useful_loss_candidates": len(losses),
            "useful_loss_scenarios": loss_scenarios, "reject_threshold_met": reject,
            "invalid_response_calls": invalid,
            "strict_invalid_response_calls": invalid if validation_mode == "strict" else None,
            "validation_mode": validation_mode,
            "attribution_limit": "cumulative-arm differences do not isolate a single-variable causal effect"}


def _public_tick(tick):
    public = {key: value for key, value in tick.items() if key not in {"candidate_details"}}
    if "call_errors" in public:
        errors = public["call_errors"] or []
        public["call_error_count"] = len(errors)
        public["call_errors"] = [P.sha_text(str(error))[:16] for error in errors]
    worker_error = public.pop("worker_error", None)
    public["worker_error_sha256"] = (P.sha_text(str(worker_error))[:16]
                                     if worker_error else None)
    worker_instance = public.pop("worker_instance", None)
    public["worker_instance_sha256"] = (P.sha_text(str(worker_instance))[:16]
                                        if worker_instance else None)
    public.pop("worker_pid", None)
    return public


def _public_arm(arm):
    public = dict(arm, ticks=[_public_tick(tick) for tick in arm["ticks"]])
    context = dict(arm.get("context") or {})
    for key in ("session_ids", "unique_session_ids"):
        if key in context:
            context[key] = [P.sha_text(str(value))[:16] for value in context[key] or []]
    public["context"] = context
    return public


def build_analysis(out):
    out = Path(out)
    manifest = _load(out / "run-manifest.json", {})
    protocol = _load(out / "protocol-precall.json") or manifest.get("protocol") or P.protocol()
    names = protocol.get("scenarios") or list(P.SCENARIOS)
    arms = {(name, flag): analyze_arm(out, name, flag, protocol)
            for name in names for flag in P.FLAGS}
    scenarios = [compare_scenario(out, name, arms[(name, "off")], arms[(name, "on")], protocol)
                 for name in names]
    records = [record for name in names for flag in P.FLAGS
               for record in _calls(out / "arms" / f"{name}-{flag}" / "calls.jsonl")]
    fold_results = [_load(path, {}) for path in sorted(out.glob("arms/*/folds/fold-*/result*.json"))]
    worker_ids = [row.get("worker_instance") for row in fold_results if row.get("worker_instance")]
    manifest_attempts = [fold for arm in manifest.get("arms", []) for fold in arm.get("folds", [])]
    attempt_count = len(manifest_attempts) if manifest_attempts else len(fold_results)
    errors = sorted({error for arm in arms.values() for error in arm["provenance_errors"]})
    declared_mode = protocol.get("validation_mode")
    declared_prefix = protocol.get("sidecall_prefix")
    observed_modes = sorted({row.get("validation_mode") for row in fold_results
                             if row.get("validation_mode")})
    observed_prefixes = sorted({row.get("sidecall_prefix") for row in fold_results
                                if row.get("sidecall_prefix")})
    validation_mode = declared_mode or (observed_modes[0] if len(observed_modes) == 1 else "strict")
    sidecall_prefix = declared_prefix or (observed_prefixes[0] if len(observed_prefixes) == 1 else "none")
    if len(observed_modes) > 1:
        errors.append("mixed-validation-modes")
        validation_mode = "mixed"
    if len(observed_prefixes) > 1:
        errors.append("mixed-sidecall-prefixes")
        sidecall_prefix = "mixed"
    if any(row.get("response_provenance") != "real-vibe-export" for row in fold_results):
        errors.append("simulated-or-unknown-response-provenance")
    if any(row.get("status") == "error" or row.get("error") or row.get("worker_error")
           for row in fold_results):
        errors.append("fold-worker-error")
    if len(worker_ids) != len(set(worker_ids)):
        errors.append("duplicate-worker-instance")
    fresh_process = (bool(worker_ids) and len(worker_ids) == len(set(worker_ids))
                     and len(worker_ids) == attempt_count)
    if fold_results and not fresh_process:
        errors.append("worker-attempt-provenance-incomplete")
    session_ids = [row.get("session_id") for row in records if row.get("session_id")]
    if len(session_ids) != len(set(session_ids)):
        errors.append("duplicate-model-session-id")
    for name in names:
        parity = next(scene["initial_prompt_parity"] for scene in scenarios if scene["scenario"] == name)
        if parity is not True:
            errors.append(f"initial-prompt-parity:{name}")
    provenance = {"errors": sorted(set(errors)),
                  "real_model_evidence": bool(fold_results) and all(
                      row.get("response_provenance") == "real-vibe-export" for row in fold_results),
                  "call_records": len(records),
                  "call_status_counts": dict(Counter(row.get("status") for row in records)),
                  "distinct_session_ids": len(set(session_ids)),
                  "worker_instances": len(worker_ids),
                  "unique_worker_instances": len(set(worker_ids)),
                  "worker_attempts": attempt_count,
                  "fresh_process_per_fold": fresh_process,
                  "validation_modes": observed_modes or [validation_mode],
                  "sidecall_prefixes": observed_prefixes or [sidecall_prefix]}
    model = LEGACY_REPORT.audit_model_settings(out)
    decision = decide(arms, scenarios, provenance, model, validation_mode)
    invalid = provenance["call_status_counts"].get("invalid-response", 0)
    product_mode = validation_mode == "product"
    validation = {
        "validation_mode": validation_mode,
        "sidecall_prefix": sidecall_prefix,
        "invalid_response_calls": invalid,
        "campaign_validator": ("product parse_payload-compatible JSON substring extraction and "
                               "usability rule (facts list required; extractors optional but "
                               "list-typed); production fact filtering is applied during analysis"
                               if product_mode else
                               "the whole raw response must be one JSON object"),
        "product_parse_payload": "extracts a JSON substring and can accept Markdown fences or trailing prose",
        "fidelity_limit": ("product-mode invalid evidence is preserved and forces defer while the "
                           "fixed product schedules its bounded retry; empty replies and non-zero "
                           "exits are conservative technical failures" if product_mode else
                           "strict-validator rejects are not proof that the product rejects the same response; "
                           "they are not counted as novelty losses or successes"),
        "sidecall_prefix_limit": ("the campaign sends the declared production Vibe sidecall prefix "
                                  "plus the exact runner prompt; absolute production tokens are not "
                                  "estimated" if sidecall_prefix == "vibe" else
                                  "the campaign sends the exact runner prompt; production Vibe adds a constant "
                                  "text-only sidecall prefix, so absolute production tokens are not estimated"),
    }
    limits = list(protocol.get("limits") or []) + [
        validation["fidelity_limit"], validation["sidecall_prefix_limit"],
        "raw prompt repetitions include legitimate new contexts and bounded retries; retry_events stay separate",
    ]
    return {"schema": "novelty-product-real-analysis/v1", "protocol": protocol,
            "manifest_status": manifest.get("status"), "amendments": manifest.get("amendments") or [],
            "arms": {f"{name}-{flag}": arm for (name, flag), arm in arms.items()},
            "scenarios": scenarios, "provenance": provenance, "validation": validation,
            "model": {"unique_settings": model["unique_settings"],
                      "mismatches": model["mismatches"], "call_count": model["call_count"]},
            "decision": decision, "limits": limits}


def _summary(analysis):
    arms = {key: _public_arm(arm) for key, arm in analysis["arms"].items()}
    scenarios = []
    for scene in analysis["scenarios"]:
        scenarios.append({key: value for key, value in scene.items() if key != "cycles"})
    return {"schema": "novelty-product-real-evidence-summary/v1",
            "manifest_status": analysis["manifest_status"], "amendments": analysis["amendments"],
            "decision": analysis["decision"], "provenance": analysis["provenance"],
            "validation": analysis["validation"], "model": analysis["model"],
            "arms": arms, "scenarios": scenarios, "limits": analysis["limits"]}


def assert_sanitized(value):
    markers = ("/Users/", "/private/", "/tmp/", "/home/", "api_key", "client_key",
               "raw_response", "journal/", "logs/session")
    if isinstance(value, dict):
        for key, item in value.items():
            if key in {"prompt", "raw_response", "raw_prompt", "api_key", "client_key",
                       "session_id", "worker_instance", "worker_pid"}:
                raise ValueError(f"unsanitized-key:{key}")
            assert_sanitized(item)
    elif isinstance(value, list):
        for item in value:
            assert_sanitized(item)
    elif isinstance(value, str) and any(marker in value for marker in markers):
        raise ValueError("unsanitized-string")
    return True


def render_markdown(summary):
    decision = summary["decision"]
    lines = ["# Product novelty flag — real paired campaign", "",
             f"**Decision: `{decision['recommended_decision']}`; production adoption: no.**", "",
             "This is a new exploratory campaign of the product `code_memory_novelty` flag, not the historical experimental adapter. Raw artifacts remain local; this report contains aggregates only. `analysis.json` is local-only raw evidence; only `evidence-summary.json` and this report are sanitized for sharing.", "",
             "Regression disclosure and repetition-union labeling are post-run descriptive clarifications; the frozen loss classifier and decision rule are unchanged.", "",
             "## Integrity", "",
             f"- Call statuses: `{json.dumps(summary['provenance']['call_status_counts'], sort_keys=True)}`.",
             f"- Distinct model sessions: {summary['provenance']['distinct_session_ids']}; fresh worker instances: {summary['provenance']['unique_worker_instances']}/{summary['provenance']['worker_instances']}.",
             f"- Provenance errors: `{summary['provenance']['errors']}`.",
             f"- Effective model settings: `{json.dumps(summary['model']['unique_settings'], sort_keys=True)}`; mismatches: `{summary['model']['mismatches']}`.",
             f"- Validation fidelity ({summary['validation']['validation_mode']}, prefix {summary['validation']['sidecall_prefix']}): {summary['validation']['fidelity_limit']} ({summary['validation']['invalid_response_calls']} invalid-response records).",
             f"- Frozen gates: complete real calls={decision['all_real_calls_complete']}; clean provenance={decision['provenance_clean']}; initial parity={decision['initial_prompt_parity']}; off baseline={decision['off_baseline_established']}; economics known={decision['economics_known']}; useful-loss scenarios={len(decision['useful_loss_scenarios'])}/2 for reject; reject threshold met={decision['reject_threshold_met']}.", "",
             "## Paired results", "",
             "| Scenario | Prompt repetition identities off → on | Admission events off → on | Readmission identity events off → on | Δ total tokens | Δ cost USD | Loss candidates | Redundant omissions | Response regressions |",
             "|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for scene in summary["scenarios"]:
        name = scene["scenario"]
        off, on = summary["arms"][f"{name}-off"], summary["arms"][f"{name}-on"]
        lines.append(f"| `{name}` | {len(off['prompt_repetitions'])} → {len(on['prompt_repetitions'])} | "
                     f"{off['admission_events']} → {on['admission_events']} | "
                     f"{off['readmission_identity_events']} → {on['readmission_identity_events']} | "
                     f"{scene['total_tokens_delta']} | {scene['cost_usd_delta']} | "
                     f"{len(scene['losses'])} | {len(scene['redundant_omissions'])} | "
                     f"{len(scene['response_regressions'])} |")
    off_tokens = [summary["arms"][f"{scene['scenario']}-off"]["usage"].get("total_tokens")
                  for scene in summary["scenarios"]]
    on_tokens = [summary["arms"][f"{scene['scenario']}-on"]["usage"].get("total_tokens")
                 for scene in summary["scenarios"]]
    off_costs = [summary["arms"][f"{scene['scenario']}-off"]["usage"].get("cost_usd")
                 for scene in summary["scenarios"]]
    on_costs = [summary["arms"][f"{scene['scenario']}-on"]["usage"].get("cost_usd")
                for scene in summary["scenarios"]]
    off_total = sum(off_tokens) if all(_number(value) for value in off_tokens) else None
    on_total = sum(on_tokens) if all(_number(value) for value in on_tokens) else None
    off_cost = sum(off_costs) if all(_number(value) for value in off_costs) else None
    on_cost = sum(on_costs) if all(_number(value) for value in on_costs) else None
    delta = on_total - off_total if _number(on_total) and _number(off_total) else None
    cost_delta = on_cost - off_cost if _number(on_cost) and _number(off_cost) else None
    off_repetitions = sum(len(summary["arms"][scene["scenario"] + "-off"]["prompt_repetitions"])
                          for scene in summary["scenarios"])
    on_repetitions = sum(len(summary["arms"][scene["scenario"] + "-on"]["prompt_repetitions"])
                         for scene in summary["scenarios"])
    off_admissions = sum(summary["arms"][scene["scenario"] + "-off"]["admission_events"]
                         for scene in summary["scenarios"])
    on_admissions = sum(summary["arms"][scene["scenario"] + "-on"]["admission_events"]
                        for scene in summary["scenarios"])
    off_readmissions = sum(summary["arms"][scene["scenario"] + "-off"]["readmission_identity_events"]
                           for scene in summary["scenarios"])
    on_readmissions = sum(summary["arms"][scene["scenario"] + "-on"]["readmission_identity_events"]
                          for scene in summary["scenarios"])
    off_repetition_union = set().union(*(
        set(summary["arms"][scene["scenario"] + "-off"]["prompt_repetitions"])
        for scene in summary["scenarios"]))
    on_repetition_union = set().union(*(
        set(summary["arms"][scene["scenario"] + "-on"]["prompt_repetitions"])
        for scene in summary["scenarios"]))
    lines.append(f"| **Total (scenario sum)** | {off_repetitions} → {on_repetitions} | "
                 f"{off_admissions} → {on_admissions} | {off_readmissions} → {on_readmissions} | "
                 f"{delta} | {cost_delta} | {sum(len(scene['losses']) for scene in summary['scenarios'])} | "
                 f"{sum(len(scene['redundant_omissions']) for scene in summary['scenarios'])} | "
                 f"{sum(len(scene['response_regressions']) for scene in summary['scenarios'])} |")
    lines += ["",
              f"Cross-scenario union of repetition identity keys: **{len(off_repetition_union)} → {len(on_repetition_union)}**. "
              "The total row sums per-scenario identity counts and is not cross-scenario deduplicated; "
              "admissions and readmissions are events, not distinct facts.", "",
              "### Active stock duplicates", "",
              "Paid-tick group occurrences are summed within each arm; they are not distinct cross-tick identities.", "",
              "| Scenario | Exact duplicate groups off → on | Shared-proof identity groups off → on |",
              "|---|---:|---:|"]
    duplicate_totals = {key: {flag: 0 for flag in P.FLAGS}
                        for key in ("exact_duplicate_groups", "shared_proof_identity_groups")}
    for scene in summary["scenarios"]:
        name = scene["scenario"]
        counts = {}
        for flag in P.FLAGS:
            arm = summary["arms"][f"{name}-{flag}"]
            for key in duplicate_totals:
                value = sum(tick["active_duplicates"][key] for tick in arm["ticks"])
                counts[(key, flag)] = value
                duplicate_totals[key][flag] += value
        lines.append(f"| `{name}` | {counts[('exact_duplicate_groups', 'off')]} → "
                     f"{counts[('exact_duplicate_groups', 'on')]} | "
                     f"{counts[('shared_proof_identity_groups', 'off')]} → "
                     f"{counts[('shared_proof_identity_groups', 'on')]} |")
    lines.append(f"| **Total (scenario/tick sum)** | "
                 f"{duplicate_totals['exact_duplicate_groups']['off']} → "
                 f"{duplicate_totals['exact_duplicate_groups']['on']} | "
                 f"{duplicate_totals['shared_proof_identity_groups']['off']} → "
                 f"{duplicate_totals['shared_proof_identity_groups']['on']} |")
    regression_rows = [(scene, row) for scene in summary["scenarios"]
                       for row in scene["response_regressions"]]
    lines += ["", "### Stock-retained response regressions", ""]
    if regression_rows:
        lines += ["Each row is a usable paired off=true → on=false response transition with on-stock=true. "
                  "These stock-retained regressions are descriptive adverse evidence, not frozen-rule "
                  "useful-loss candidates; they do not count toward the two-scenario reject threshold "
                  "and do not establish single-variable attribution.", "",
                  "| Scenario | Fold | Expectation | Component | Off response | On response | Off stock | On stock |",
                  "|---|---:|---|---|---:|---:|---:|---:|"]
        for scene, row in regression_rows:
            lines.append(f"| `{scene['scenario']}` | {row['fold']} | `{row['expectation']}` | "
                         f"`{row['component']}` | {json.dumps(row['off_response'])} | "
                         f"{json.dumps(row['on_response'])} | {json.dumps(row['off_stock'])} | "
                         f"{json.dumps(row['on_stock'])} |")
    else:
        lines.append("No stock-retained response regressions were classified.")
    lines += ["", "Shared proofs may be distinct mechanisms and are not automatically duplicates. "
              "Raw repetitions include new contexts and bounded retries; `retry_events` distinguishes them.", "",
              "## Economics and variability", "",
              "Provider usage includes invalid attempts when an export exists. Unknown values stay null. "
              "Per-call min/max/mean/pstdev are in the summary; one draw per arm/tick does not estimate "
              "stochastic variance or general cost equivalence. A reported cost of 0.0 is only the export value.", "",
              "## Quality and limits", "",
              "Response quality and actual per-tick stock quality are separate. Frozen loss candidates are "
              "paired-arm differences, not proof of a single-variable causal effect. Descriptive regressions "
              "above do not alter that frozen gate. Missing or invalid calls force defer; no simulated response "
              "is used as success evidence.", ""]
    lines += [f"- {limit}" for limit in summary["limits"]]
    lines += ["", f"**Reasons:** `{', '.join(decision['reasons']) or 'none'}`.", ""]
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    out = args.out.resolve()
    out.relative_to(EXPERIMENTS.resolve())
    analysis = build_analysis(out)
    summary = _summary(analysis)
    assert_sanitized(summary)
    report = render_markdown(summary)
    assert_sanitized(report)
    (out / "analysis.json").write_text(json.dumps(analysis, ensure_ascii=False, indent=2,
                                                  sort_keys=True, default=str) + "\n", encoding="utf-8")
    (out / "evidence-summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2,
                                                          sort_keys=True, default=str) + "\n",
                                               encoding="utf-8")
    (out / "report.md").write_text(report, encoding="utf-8")
    print(json.dumps({"decision": analysis["decision"],
                      "provenance_errors": analysis["provenance"]["errors"],
                      "model_mismatches": analysis["model"]["mismatches"]}, indent=2))
    return 2 if analysis["provenance"]["errors"] or analysis["model"]["mismatches"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
