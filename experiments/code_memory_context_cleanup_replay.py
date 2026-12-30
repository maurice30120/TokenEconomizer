"""PROTOTYPE, offline only: replay the guarded native rendering on attested Vibe traces.

The real Code Memory absorb, native update, cadence, shared/native proposer and admission paths
are used. Only the experimental native renderer differs between arms. The default corpus loader
is pinned to the single run explicitly authorized for this experiment; it refuses paths outside
that run, ambiguous Vibe stores and partial reads whose discarded captures cannot be reconstructed.

No provider is called and no state is saved. FakeRunner-compatible runners are supplied by the
caller. Reports contain aggregate metrics and hashes, never raw prompts, responses, traces,
absolute private paths, credentials or journals.
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import subprocess
import sys
from collections import Counter
from pathlib import Path

import code_memory_context_cleanup as C
from code_memory_global_trigger import (
    CMAdapter, GlobalTrigger, ObservedDistiller, OfflineCodeMemory,
    fact_identity_fingerprint,
)
from tokeneconomizer.code_memory.distiller import EXCERPTS_HEADER
from tokeneconomizer.code_memory.fold import SharedProposer
from tokeneconomizer.code_memory.provenance import Scope
from tokeneconomizer.microskills import GENERIC
from tokeneconomizer.microskills import distiller as native_distiller
from tokeneconomizer.microskills.distiller import proposer_view

AUTHORIZED_RUN = "te159-microskills-20261218-5346d3f"
SOURCE_PIN = "5346d3fbf87c420bb6686818c2a727b4e633ea47"
CELL_RELATIVE = Path("results/code-memory-microskills--development/xarray_s0")
CM_MARKER = ("\n\nCode Memory context -- at most 4 Code Memory candidates "
             "this cycle:\n")
NATIVE_FACT_ID = "replay-workflow-observation"
CM_FACT_ID = "replay-cm-split-path"
CM_CLAIM = "Retained declaration split_path observed in the workflow"
TOKEN_METHOD = "regex-v1: Unicode \\w+|[^\\w\\s] over exact prompt; reply weighted 5x"
SOURCE_FILES = (
    "tokeneconomizer/microskills/distiller.py",
    "tokeneconomizer/microskills/observe.py",
    "tokeneconomizer/code_memory/distiller.py",
    "tokeneconomizer/code_memory/digest.py",
    "tokeneconomizer/code_memory/observation.py",
    "tokeneconomizer/code_memory/proof.py",
    "tokeneconomizer/trace/vibe.py",
    "experiments/te_bench/code_memory_stage.py",
    "experiments/te_bench/facade.py",
)


class ReplayError(RuntimeError):
    """An unsafe or unreadable replay input; never silently degrade the evidence."""


class ResponseRecorder:
    """Delegate to a FakeRunner-compatible object and retain responses for paired checks."""

    def __init__(self, delegate):
        self.delegate = delegate
        self.responses = []

    @property
    def calls(self):
        return self.delegate.calls

    def __call__(self, prompt, model="agent"):
        raw, tokens = self.delegate(prompt, model)
        self.responses.append(raw)
        return raw, tokens

    def estimate_effective(self, prompt, raw):
        return self.delegate.estimate_effective(prompt, raw)


def _sha_bytes(data):
    return hashlib.sha256(data).hexdigest()


def _sha_text(text):
    return _sha_bytes(text.encode("utf-8"))


def _json_default(value):
    if isinstance(value, set):
        return sorted(value)
    if hasattr(value, "to_dict"):
        return value.to_dict()
    raise TypeError(f"unserializable replay value: {type(value).__name__}")


def _canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                      default=_json_default)


def _fingerprint(value):
    return _sha_text(_canonical(value))


def _inside(path, root):
    try:
        Path(path).resolve().relative_to(Path(root).resolve())
        return True
    except (OSError, RuntimeError, ValueError):
        return False


def _tree_hash(root):
    root = Path(root)
    digest = hashlib.sha256()
    files = sorted(path for path in root.rglob("*") if path.is_file())
    for path in files:
        relative = path.relative_to(root).as_posix()
        digest.update(relative.encode("utf-8") + b"\0")
        digest.update(path.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


def _native_session_dir(store):
    """Return the one native Vibe session at store, refusing zero or multiple sessions."""
    store = Path(store)
    if not store.is_dir():
        raise ReplayError("native-transcript-lost")
    if (store / "meta.json").is_file():
        return store
    sessions = sorted(path for path in store.iterdir()
                      if path.is_dir() and (path / "meta.json").is_file())
    if len(sessions) != 1:
        raise ReplayError("native-transcript-ambiguous")
    return sessions[0]


def git_status(root):
    """Read git status without optional locks; raw output stays inside the replay process."""
    env = dict(os.environ, GIT_OPTIONAL_LOCKS="0")
    try:
        result = subprocess.run(
            ["git", "--no-optional-locks", "status", "--porcelain=v1",
             "--untracked-files=all"],
            cwd=str(root), env=env, capture_output=True, text=True, timeout=30, check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise ReplayError(f"git-status-unavailable:{type(exc).__name__}") from exc
    if result.returncode:
        raise ReplayError("git-status-failed")
    return result.returncode, result.stdout, result.stderr


def _status_summary(status):
    returncode, stdout, stderr = status
    return {"returncode": returncode, "lines": len(stdout.splitlines()),
            "stdout_sha256": _sha_text(stdout), "stderr_sha256": _sha_text(stderr)}


def load_corpus(run_root, *, expected_sessions=10):
    """Load only the authorized run layout and validate every attempt root and recording."""
    run_root = Path(run_root).resolve()
    if run_root.name != AUTHORIZED_RUN:
        raise ReplayError("run-not-authorized")
    cell = (run_root / CELL_RELATIVE).resolve()
    if not _inside(cell, run_root) or not cell.is_dir():
        raise ReplayError("corpus-cell-missing")
    row_paths = sorted(cell.glob("*/row.json"))
    if len(row_paths) != expected_sessions:
        raise ReplayError(f"corpus-size:{len(row_paths)}!={expected_sessions}")

    attempts = []
    repos, series, cadences = set(), set(), set()
    for position, row_path in enumerate(row_paths, 1):
        attempt_dir = row_path.parent.resolve()
        if not _inside(attempt_dir, cell):
            raise ReplayError("attempt-outside-corpus")
        row = json.loads(row_path.read_text(encoding="utf-8"))
        if (row.get("agent") != "vibe"
                or row.get("arm") != "code-memory-microskills"
                or row.get("qualification") != "development"
                or not isinstance(row.get("resolved"), bool)):
            raise ReplayError("attempt-metadata-not-replayable")
        instance = row.get("instance")
        repo = row.get("repo")
        if not isinstance(instance, str) or not instance or not isinstance(repo, str) or not repo:
            raise ReplayError("attempt-identity-missing")
        attested = row.get("code_memory_attempts") or {}
        items = attested.get("attempts") or []
        if len(items) != 1:
            raise ReplayError("attempt-count-not-one")
        item = items[0]
        attempt_iid = item.get("id")
        container_root = item.get("container_root")
        if (not isinstance(attempt_iid, str) or not attempt_iid
                or not isinstance(container_root, str) or not container_root):
            raise ReplayError("attempt-attestation-missing")

        root = (attempt_dir / "tree").resolve()
        recorded_root = Path(item.get("root") or "")
        if (not root.is_dir() or not (root / ".git").exists()
                or not _inside(root, run_root) or recorded_root.resolve() != root
                or Path(row.get("code_memory_workspace") or "").resolve() != root):
            raise ReplayError("attempt-root-mismatch")
        transcript = Path(item.get("transcript") or "")
        store = (attempt_dir / transcript).resolve() if not transcript.is_absolute() else transcript.resolve()
        if not _inside(store, attempt_dir) or not _inside(store, run_root):
            raise ReplayError("native-store-outside-attempt")
        session = _native_session_dir(store).resolve()
        meta = json.loads((session / "meta.json").read_text(encoding="utf-8"))
        origin = meta.get("origin_directory")
        accepted_origins = {os.path.realpath(root), os.path.realpath(container_root)}
        if not isinstance(origin, str) or os.path.realpath(origin) not in accepted_origins:
            raise ReplayError("native-session-origin-mismatch")
        simplified = (attempt_dir / "transcript.jsonl").resolve()
        if not simplified.is_file() or not _inside(simplified, attempt_dir):
            raise ReplayError("simplified-transcript-missing")

        status = git_status(root)
        attempt = {
            "position": position, "instance": instance, "repo": repo,
            "resolved": row["resolved"], "attempt_iid": attempt_iid,
            "container_root": container_root, "root": root, "session": session,
            "simplified": simplified, "status_before": status,
            "captures_recorded": bool(item.get("captures")),
            "transcript_sha256": _sha_bytes(simplified.read_bytes()),
            "unified_session_sha256": _tree_hash(session),
            "row_sha256": _sha_bytes(row_path.read_bytes()),
            "tree_status": _status_summary(status),
        }
        attempts.append(attempt)
        repos.add(repo)
        series.add(attested.get("series"))
        cadences.add((row.get("code_memory_config") or {}).get("propose_every"))
    if len(repos) != 1 or len(series) != 1 or not next(iter(series)):
        raise ReplayError("corpus-identity-not-uniform")
    if len(cadences) != 1 or not isinstance(next(iter(cadences)), int):
        raise ReplayError("corpus-cadence-not-uniform")
    return {"run_root": run_root, "run_id": run_root.name, "cell": cell,
            "attempts": attempts, "repo": next(iter(repos)),
            "series": next(iter(series)), "cadence": next(iter(cadences))}


def _complete_unit_or_raise(unit):
    units = (unit or {}).get("units") or []
    if not units:
        raise ReplayError("cm-unit-missing")
    for entry in units:
        if (entry.get("partial") or not isinstance(entry.get("content"), str)
                or not entry.get("refs")):
            raise ReplayError("partial-read-without-captures")
    return units


def _evidence_fingerprint(digest, commands):
    value = {key: copy.deepcopy(value) for key, value in digest.items() if key != "iid"}
    return _fingerprint({"digest": value, "raw": commands})


def run_arm(corpus, runner, *, distiller_class=ObservedDistiller, cadence=None):
    """Replay one independent in-memory arm through the real fold and fixed cadence."""
    cadence = int(cadence or corpus["cadence"])
    previous_cadence = native_distiller.PROPOSE_EVERY
    native_distiller.PROPOSE_EVERY = cadence
    recorder = ResponseRecorder(runner)
    try:
        first_root = str(corpus["attempts"][0]["root"])
        cm = OfflineCodeMemory(corpus["series"])
        cm.generic = bool(getattr(GENERIC, "generic", False))
        cm.host = "vibe"
        cm.runner = None
        cm.workspace = first_root
        cm.final_root = first_root
        adapter = CMAdapter(cm, corpus["repo"])
        shared = SharedProposer()
        shared.stage = adapter
        shared.root = "offline-no-write"
        native = distiller_class(corpus["repo"], runner=recorder, model="fake-offline")
        trigger = GlobalTrigger(cm, first_root, adapter, shared, repo=corpus["repo"])
        native.shared_propose = trigger.witness_propose
        folds, rows, status_checks = [], [], []

        for attempt in corpus["attempts"]:
            root = str(attempt["root"])
            cm.workspace = root
            cm.final_root = root
            trigger.root = root
            before_status = git_status(root)
            if before_status != attempt["status_before"]:
                raise ReplayError("checkout-changed-before-replay")
            before_calls = len(recorder.calls)
            before_responses = len(recorder.responses)
            before_rows = len(trigger.rows)
            before_renders = len(getattr(native, "render_reports", []))
            before_native_ids = set(native.facts)
            before_cm_ids = set(cm.facts)
            native.last_admission = None
            adapter.last_outcome = None

            scope = Scope(None, (root,), mounts={attempt["container_root"]: root})
            recovery = {}
            unit = cm.absorb(str(attempt["session"]), iid=attempt["attempt_iid"],
                             captures=None, scope=scope, recovery=recovery)
            units = _complete_unit_or_raise(unit)
            # The combined harness folds CM first with no runner, then the native micro-skills
            # fold owns the one shared/native tick. absorb_digest=False prevents a second unit.
            cm.update(str(attempt["simplified"]), iid=attempt["instance"],
                      resolved=attempt["resolved"], absorb_digest=False)
            native.update(str(attempt["simplified"]), iid=attempt["instance"],
                          resolved=attempt["resolved"])
            after_status = git_status(root)
            status_checks.append({"position": attempt["position"], "before": before_status,
                                  "after": after_status, "unchanged": before_status == after_status})
            if before_status != after_status:
                raise ReplayError("checkout-changed-during-replay")

            calls = list(recorder.calls[before_calls:])
            responses = list(recorder.responses[before_responses:])
            new_rows = trigger.rows[before_rows:]
            if len(new_rows) > 1:
                raise ReplayError("multiple-ticks-in-one-fold")
            digest = native.window[-1]
            commands = native.raw_window[-1]
            fold = {
                "position": attempt["position"], "instance": attempt["instance"],
                "attempt_iid": attempt["attempt_iid"], "due": bool(new_rows),
                "call_types": [call["kind"] for call in calls],
                "native_evidence_sha256": _evidence_fingerprint(digest, commands),
                "window_iids": [entry["iid"] for entry in native.window],
                "window_public": copy.deepcopy([proposer_view(entry) for entry in native.window]),
                "cm_session_ids": [entry.get("session") for entry in cm.digest.sessions],
                "cm_sessions": len(cm.digest.sessions), "cm_retained": cm.digest.retained(),
                "cm_digest_sha256": _fingerprint(cm.digest.state()),
                "complete_read_units": len(units),
            }
            folds.append(fold)
            if not new_rows:
                continue
            row = new_rows[-1]
            row = dict(row)
            cm_new_records = _cm_new_records(cm.facts, set(cm.facts) - before_cm_ids)
            row.update({
                "position": attempt["position"], "instance": attempt["instance"],
                "calls": calls, "responses": responses,
                "call_types": [call["kind"] for call in calls],
                "window_public": copy.deepcopy(fold["window_public"]),
                "window_iids": list(fold["window_iids"]),
                "render_reports": copy.deepcopy(getattr(native, "render_reports", [])[before_renders:]),
                "native_last_admission": copy.deepcopy(native.last_admission or {}),
                "cm_last_outcome": _cm_outcome(adapter.last_outcome, cm_new_records),
                "native_new_ids": sorted(set(native.facts) - before_native_ids),
                "cm_new_identities": [record["identity"] for record in cm_new_records],
                "cm_new_claims": [record["claim"] for record in cm_new_records],
                "native_facts": {fid: fact.to_dict() for fid, fact in native.facts.items()},
                "cm_fact_identities": _cm_identity_state(cm.facts),
                "cm_digest_sha256": fold["cm_digest_sha256"],
            })
            rows.append(row)
        return {"cm": cm, "native": native, "adapter": adapter, "shared": shared,
                "trigger": trigger, "runner": recorder, "folds": folds, "rows": rows,
                "status_checks": status_checks, "cadence": cadence}
    finally:
        native_distiller.PROPOSE_EVERY = previous_cadence


def rendered_digests(prompt):
    start = prompt.index(C.DIGEST_MARKER) + len(C.DIGEST_MARKER)
    return json.JSONDecoder().raw_decode(prompt, start)[0]


def reconstruct_digests(rendered):
    """Reconstruct only direct, earlier, unambiguous same_as pointers from the sent JSON."""
    positions = {}
    for index, entry in enumerate(rendered):
        iid = entry.get("iid") if isinstance(entry, dict) else None
        if isinstance(iid, str):
            positions.setdefault(iid, []).append(index)
    reconstructed, full = [], {}
    for index, entry in enumerate(rendered):
        if not isinstance(entry, dict):
            raise ReplayError("same-as-window-mismatch")
        iid = entry.get("iid")
        if not isinstance(iid, str) or not iid or len(positions.get(iid, [])) != 1:
            raise ReplayError("same-as-iid-duplicate")
        if "same_as" not in entry:
            restored = copy.deepcopy(entry)
            full[iid] = copy.deepcopy(restored)
        else:
            if set(entry) != {"iid", "same_as"}:
                raise ReplayError("same-as-window-mismatch")
            target = entry["same_as"]
            target_positions = positions.get(target) or []
            if len(target_positions) != 1 or target_positions[0] >= index or target not in full:
                raise ReplayError("same-as-target-not-direct")
            restored = copy.deepcopy(full[target])
            restored["iid"] = iid
        reconstructed.append(restored)
    return reconstructed


def cm_citation_pairs(prompt):
    if CM_MARKER not in prompt:
        return set()
    context = prompt.split(CM_MARKER, 1)[1]
    start = context.index(EXCERPTS_HEADER) + len(EXCERPTS_HEADER)
    entries = json.JSONDecoder().raw_decode(context, start)[0]
    pairs = set()
    for entry in entries:
        for region in entry.get("fragments") or [entry]:
            refs = region.get("refs") or entry.get("refs") or []
            symbols = region.get("symbols") or entry.get("symbols") or []
            pairs.update((ref, symbol) for ref in refs for symbol in symbols)
    return pairs


def _payload(native=(), cm=()):
    return json.dumps({"extractors": [], "facts": list(native) + list(cm)},
                      sort_keys=True, separators=(",", ":"))


def _native_candidate(cites):
    return {
        "id": NATIVE_FACT_ID,
        "claim": "The session inspected the TestPyPI version workflow",
        "injection": "For TestPyPI versioning, inspect the configure-testpypi workflow",
        "detector": {"scope": "^", "confirm": "configure-testpypi"},
        "cite": list(cites),
    }


def _cm_candidate(ref, symbol):
    return {
        "id": CM_FACT_ID,
        "claim": f"Retained declaration {symbol} observed in the workflow",
        "injection": f"The workflow retains {symbol}",
        "sources": [{"ref": ref, "symbol": symbol}],
        "detector": {"kind": "proof"},
    }


class TraceResponder:
    """Script a refused one-cite native fact, then a late two-cite admission and one CM fact.

    Every citation is reconstructed from the exact prompt received. The second native citation
    names the last occurrence, which is a same_as pointer in the compacted arm. Both arms thus
    receive byte-identical responses when their reconstructed evidence is identical.
    """

    def __call__(self, prompt, call):
        digests = reconstruct_digests(rendered_digests(prompt))
        iids = [entry["iid"] for entry in digests]
        if call == 0:
            pairs = cm_citation_pairs(prompt)
            preferred = sorted(pair for pair in pairs if pair[1] == "split_path")
            if not iids or not preferred:
                raise ReplayError("scripted-citation-not-reconstructible")
            return _payload(native=[_native_candidate(iids[:1])],
                            cm=[_cm_candidate(*preferred[0])])
        if call == 1:
            if len(iids) < 2:
                raise ReplayError("late-citation-window-too-small")
            return _payload(native=[_native_candidate([iids[0], iids[-1]])])
        return _payload()


def _summary(result):
    calls = result["runner"].calls
    kinds = Counter(call["kind"] for call in calls)
    return {
        "due_ticks": len(result["rows"]),
        "tick_folds": [row["position"] for row in result["rows"]],
        "runner_calls": len(calls), "shared_calls": kinds["shared"],
        "native_calls": kinds["native"], "skips": sum(
            row.get("action") == "skip" and not row["calls"] for row in result["rows"]),
        "prompt_chars": sum(call["chars"] for call in calls),
        "prompt_tokens_estimated": sum(call["tokens"] for call in calls),
        "response_tokens_estimated": sum(call["response_tokens"] for call in calls),
        "effective_tokens_estimated": sum(call["effective_tokens"] for call in calls),
        "native_admitted": sum(row["native_last_admission"].get("admitted", 0)
                               for row in result["rows"]),
        "cm_admitted": sum(row["cm_last_outcome"].get("admitted", 0)
                           for row in result["rows"]),
        "token_method": TOKEN_METHOD,
    }


def _cm_suffix(prompt):
    return prompt.split(CM_MARKER, 1)[1] if CM_MARKER in prompt else None


def _fact_state(result, kind="native"):
    facts = result["native" if kind == "native" else "cm"].facts
    return {fid: fact.to_dict() for fid, fact in facts.items()}


def _cm_identity(fact):
    """Stable CM identity and dates; fresh independent admissions intentionally use UUIDs."""
    life = {key: value for key, value in fact.life.to_dict().items() if key != "key"}
    return {"fingerprint": fact_identity_fingerprint(fact),
            "rev": fact.spec.get("rev"), "life": life}


def _cm_identity_state(facts):
    return sorted((_cm_identity(fact) for fact in facts.values()),
                  key=lambda row: row["fingerprint"])


def _cm_recorded_identity_state(facts):
    """The same stable identity for a JSON-restored recorded fact."""
    rows = []
    for record in facts.values():
        spec = record.get("spec") or {}
        life = {key: value for key, value in (record.get("life") or {}).items() if key != "key"}
        fingerprint = _fingerprint({
            "claim": spec.get("claim"),
            "spec": {key: value for key, value in spec.items() if key not in ("id", "rev")},
        })
        rows.append({"fingerprint": fingerprint, "rev": spec.get("rev"), "life": life})
    return sorted(rows, key=lambda row: row["fingerprint"])


def _cm_new_records(facts, new_ids):
    records = [{"claim": facts[fid].claim, "identity": _cm_identity(facts[fid])}
               for fid in new_ids]
    return sorted(records, key=lambda row: row["identity"]["fingerprint"])


def _cm_outcome(outcome, new_records):
    normalized = copy.deepcopy(outcome or {})
    if "new_ids" in normalized:
        normalized.pop("new_ids")
        normalized["new_identity_fingerprints"] = [
            record["identity"]["fingerprint"] for record in new_records]
    return normalized


def _history_state(trigger):
    history = trigger.history
    return {"stats": history.stats(), "declarations": history.declarations,
            "associations": [(list(key), value) for key, value in history.associations.items()],
            "comments": history.comments,
            "pairs": [(list(key), value) for key, value in history.pairs.items()]}


def _gain(before, after):
    return None if not before else 100.0 * (before - after) / before


def _candidate_rows(row, rendered):
    pointers = {entry["iid"] for entry in rendered
                if isinstance(entry, dict) and isinstance(entry.get("same_as"), str)}
    output = []
    for raw in row["responses"]:
        payload = json.loads(raw)
        for spec in payload.get("facts") or []:
            kind = "cm" if any(key in spec for key in ("source", "sources", "dependencies")) else "native"
            admitted = (spec.get("claim") in row.get("cm_new_claims", []) if kind == "cm"
                        else spec.get("id") in row["native_new_ids"])
            cites = spec.get("cite") or [source.get("ref") for source in spec.get("sources") or []]
            output.append({"kind": kind, "id": spec.get("id"),
                           "admitted_as_new": admitted,
                           "own_pointer_iids_cited": sorted(pointers.intersection(cites))})
    return output


def compare_arms(corpus, witness, variant):
    """Build the sanitized paired report from two completed independent arms."""
    witness_summary, variant_summary = _summary(witness), _summary(variant)
    ticks = []
    all_reconstruction, all_zero_growth, all_strict_gain = True, True, True
    all_call_parity, all_response_parity, all_cm_parity = True, True, True
    all_admission_parity = True
    for wrow, vrow in zip(witness["rows"], variant["rows"]):
        calls_parity = wrow["call_types"] == vrow["call_types"]
        responses_parity = ([_sha_text(raw) for raw in wrow["responses"]]
                            == [_sha_text(raw) for raw in vrow["responses"]])
        call_parity = calls_parity and len(wrow["calls"]) == len(vrow["calls"])
        all_call_parity &= call_parity
        all_response_parity &= responses_parity
        expected = wrow["window_public"]
        tick_reconstruction = vrow["window_public"] == expected
        tick_zero_growth = True
        tick_strict_gain = True
        tick_cm_parity = True
        prompt_rows = []
        for index, (wcall, vcall) in enumerate(zip(wrow["calls"], vrow["calls"])):
            wrendered = rendered_digests(wcall["prompt"])
            vrendered = rendered_digests(vcall["prompt"])
            try:
                reconstructed = reconstruct_digests(vrendered)
                reconstruction = wrendered == expected and reconstructed == expected
                error = None
            except (ReplayError, KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
                reconstruction = False
                error = str(exc)
            tick_reconstruction &= reconstruction
            zero_growth = (vcall["chars"] <= wcall["chars"]
                           and vcall["tokens"] <= wcall["tokens"])
            strict_gain = (wcall["sha256"] == vcall["sha256"]
                           or (vcall["chars"] < wcall["chars"]
                               and vcall["tokens"] < wcall["tokens"]))
            cm_parity = _cm_suffix(wcall["prompt"]) == _cm_suffix(vcall["prompt"])
            tick_zero_growth &= zero_growth
            tick_strict_gain &= strict_gain
            tick_cm_parity &= cm_parity
            render = (vrow["render_reports"][index] if index < len(vrow["render_reports"])
                      else {"status": "missing", "reason": "missing"})
            prompt_rows.append({
                "call_index": index, "kind": wcall["kind"],
                "witness_chars": wcall["chars"], "variant_chars": vcall["chars"],
                "witness_tokens_estimated": wcall["tokens"],
                "variant_tokens_estimated": vcall["tokens"],
                "witness_response_tokens_estimated": wcall["response_tokens"],
                "variant_response_tokens_estimated": vcall["response_tokens"],
                "witness_effective_tokens_estimated": wcall["effective_tokens"],
                "variant_effective_tokens_estimated": vcall["effective_tokens"],
                "chars_delta": vcall["chars"] - wcall["chars"],
                "tokens_delta_estimated": vcall["tokens"] - wcall["tokens"],
                "prompt_sha256_witness": wcall["sha256"],
                "prompt_sha256_variant": vcall["sha256"],
                "response_sha256_witness": _sha_text(wrow["responses"][index]),
                "response_sha256_variant": _sha_text(vrow["responses"][index]),
                "reconstruction_exact": reconstruction, "reconstruction_error": error,
                "zero_growth": zero_growth, "strict_gain_when_changed": strict_gain,
                "cm_context_byte_parity": cm_parity,
                "render_status": render.get("status"), "render_reason": render.get("reason"),
                "duplicate_occurrences": render.get("duplicate_occurrences", 0),
            })
        wrendered_last = rendered_digests(vrow["calls"][-1]["prompt"]) if vrow["calls"] else []
        candidates = _candidate_rows(vrow, wrendered_last)
        admission_parity = (
            wrow["native_last_admission"] == vrow["native_last_admission"]
            and wrow["cm_last_outcome"] == vrow["cm_last_outcome"]
            and wrow["native_facts"] == vrow["native_facts"]
            and wrow["cm_fact_identities"] == vrow["cm_fact_identities"]
            and wrow["native_new_ids"] == vrow["native_new_ids"]
            and wrow["cm_new_identities"] == vrow["cm_new_identities"])
        all_reconstruction &= tick_reconstruction
        all_zero_growth &= tick_zero_growth
        all_strict_gain &= tick_strict_gain
        all_cm_parity &= tick_cm_parity
        all_admission_parity &= admission_parity
        ticks.append({
            "fold": wrow["position"], "instance": wrow["instance"],
            "witness_call_types": wrow["call_types"], "variant_call_types": vrow["call_types"],
            "call_type_parity": call_parity, "response_parity": responses_parity,
            "witness_skip": wrow.get("action") == "skip" and not wrow["calls"],
            "variant_skip": vrow.get("action") == "skip" and not vrow["calls"],
            "window_iids": wrow["window_iids"], "prompts": prompt_rows,
            "reconstruction_exact": tick_reconstruction, "zero_growth": tick_zero_growth,
            "strict_gain_when_changed": tick_strict_gain,
            "cm_context_byte_parity": tick_cm_parity,
            "native_admission_witness": wrow["native_last_admission"],
            "native_admission_variant": vrow["native_last_admission"],
            "cm_admission_witness": wrow["cm_last_outcome"],
            "cm_admission_variant": vrow["cm_last_outcome"],
            "native_new_ids": wrow["native_new_ids"],
            "cm_new_identities": wrow["cm_new_identities"],
            "admission_state_parity": admission_parity,
            "scripted_candidates_variant": candidates,
            "cm_digest_sha256_witness": wrow["cm_digest_sha256"],
            "cm_digest_sha256_variant": vrow["cm_digest_sha256"],
        })

    ticks_parity = ([row["position"] for row in witness["rows"]]
                    == [row["position"] for row in variant["rows"]])
    if not ticks_parity or len(witness["rows"]) != len(variant["rows"]):
        all_call_parity = False
    native_state_parity = (
        witness["native"].window == variant["native"].window
        and witness["native"].raw_window == variant["native"].raw_window
        and _fact_state(witness, "native") == _fact_state(variant, "native")
        and {name: ex.to_dict() for name, ex in witness["native"].extractors.items()}
        == {name: ex.to_dict() for name, ex in variant["native"].extractors.items()})
    cm_state_parity = (
        witness["cm"].digest.state() == variant["cm"].digest.state()
        and witness["cm"].window == variant["cm"].window
        and witness["cm"].raw_window == variant["cm"].raw_window
        and _cm_identity_state(witness["cm"].facts) == _cm_identity_state(variant["cm"].facts)
        and _history_state(witness["trigger"]) == _history_state(variant["trigger"]))
    status_checks = witness["status_checks"] + variant["status_checks"]
    git_unchanged = (all(row["unchanged"] for row in status_checks)
                     and all(w["before"] == v["before"] and w["after"] == v["after"]
                             for w, v in zip(witness["status_checks"], variant["status_checks"])))
    late_native = all(NATIVE_FACT_ID in row["native_new_ids"]
                      for row in (witness["rows"][-1], variant["rows"][-1]))
    cm_admitted = all(row["cm_new_claims"] == [CM_CLAIM]
                      for row in (witness["rows"][0], variant["rows"][0]))
    last = variant["rows"][-1]
    rendered = rendered_digests(last["calls"][-1]["prompt"])
    candidates = _candidate_rows(last, rendered)
    pointer_admitted = any(candidate["kind"] == "native"
                           and candidate["id"] == NATIVE_FACT_ID
                           and candidate["admitted_as_new"]
                           and candidate["own_pointer_iids_cited"]
                           for candidate in candidates)

    checks = {
        "tick_parity": ticks_parity,
        "expected_ticks_4_and_9": [row["position"] for row in witness["rows"]] == [4, 9],
        "call_type_and_count_parity": all_call_parity,
        "scripted_response_parity": all_response_parity,
        "exact_prompt_reconstruction": bool(ticks) and all_reconstruction,
        "zero_prompt_growth": all_zero_growth,
        "strict_gain_when_changed": all_strict_gain,
        "cm_context_byte_parity": all_cm_parity,
        "native_admission_identity_and_date_parity": all_admission_parity and native_state_parity,
        "cm_admission_identity_and_date_parity": cm_state_parity,
        "late_native_admission_in_both_arms": late_native,
        "cm_admission_in_both_arms": cm_admitted,
        "own_pointer_citation_admitted_in_variant": pointer_admitted,
        "checkout_git_status_unchanged": git_unchanged,
    }
    comparison = {
        "prompt_chars_delta": variant_summary["prompt_chars"] - witness_summary["prompt_chars"],
        "prompt_tokens_delta_estimated": (variant_summary["prompt_tokens_estimated"]
                                          - witness_summary["prompt_tokens_estimated"]),
        "prompt_chars_gain_percent": _gain(witness_summary["prompt_chars"],
                                           variant_summary["prompt_chars"]),
        "prompt_tokens_gain_percent_estimated": _gain(
            witness_summary["prompt_tokens_estimated"], variant_summary["prompt_tokens_estimated"]),
        "native_final_state_parity": native_state_parity, "cm_final_state_parity": cm_state_parity,
        "native_fact_ids": sorted(witness["native"].facts),
        "cm_fact_count": len(witness["cm"].facts),
        "native_fact_states_sha256": _fingerprint(_fact_state(witness, "native")),
        "cm_fact_identity_states_sha256": _fingerprint(
            _cm_identity_state(witness["cm"].facts)),
        "cm_digest_sha256": _fingerprint(witness["cm"].digest.state()),
        "counterfactual_model_quality": "non mesurable avec des réponses scriptées identiques",
    }
    reasons = sorted(key for key, passed in checks.items() if not passed)
    reasons += ["real-model-quality-unresolved", "development-scripted-provider-corpus",
                "single-corpus-of-equivalent-sessions"]
    report = {
        "schema": "context-cleanup-real-trace-replay/v1",
        "source": "authorized-local-development-trace-mechanical-replay",
        "corpus": {
            "run_id": corpus["run_id"], "source_pin": SOURCE_PIN,
            "cell_relative": CELL_RELATIVE.as_posix(), "repo": corpus["repo"],
            "sessions": len(corpus["attempts"]), "cadence": witness["cadence"],
            "host": "vibe", "qualification": "development", "resolved": False,
            "provider": "scripted-loopback-in-original-run; FakeRunner-in-this-replay",
            "captures": "not used: every absorbed unit is a complete read; old capture directories were discarded",
            "attempts": [{
                "position": attempt["position"], "instance": attempt["instance"],
                "attempt_iid": attempt["attempt_iid"],
                "transcript_sha256": attempt["transcript_sha256"],
                "unified_session_sha256": attempt["unified_session_sha256"],
                "row_sha256": attempt["row_sha256"],
                "tree_status": attempt["tree_status"],
                "captures_recorded_before_discard": attempt["captures_recorded"],
            } for attempt in corpus["attempts"]],
            "corpus_sha256": _fingerprint([{
                "instance": attempt["instance"], "attempt_iid": attempt["attempt_iid"],
                "transcript_sha256": attempt["transcript_sha256"],
                "unified_session_sha256": attempt["unified_session_sha256"],
                "row_sha256": attempt["row_sha256"],
            } for attempt in corpus["attempts"]]),
        },
        "arms": {"witness": witness_summary, "variant": variant_summary},
        "ticks": ticks,
        "folds": [{key: value for key, value in fold.items() if key != "window_public"}
                  for fold in witness["folds"]],
        "comparison": comparison, "checks": checks,
        "decision": {"mechanical_validation": "pass" if all(checks.values()) else "fail",
                     "integration": "hold", "reasons": sorted(set(reasons)),
                     "note": "Mechanical parity is not evidence of equal model quality or production readiness."},
        "limits": [
            "The original provider was scripted loopback, not a real model; this replay uses identical FakeRunner responses.",
            "All rows are development qualification and unresolved; this is not official production evidence.",
            "One corpus of ten equivalent observations cannot establish generalisation or counterfactual model quality.",
            "Retries and failures are covered by synthetic suites, not exercised by this successful two-tick replay.",
            "Raw traces, prompts, responses, absolute private paths, credentials and journals are excluded from this report.",
        ],
    }
    return report


def _diff_paths(before, after, prefix=""):
    """Return differing JSON paths without copying either value into the report."""
    if type(before) is not type(after):
        return [prefix]
    if isinstance(before, dict):
        paths = []
        for key in sorted(set(before) | set(after)):
            path = f"{prefix}.{key}" if prefix else str(key)
            if key not in before or key not in after:
                paths.append(path)
            else:
                paths.extend(_diff_paths(before[key], after[key], path))
        return paths
    if isinstance(before, list):
        if len(before) != len(after):
            return [prefix + ".length"]
        return [path for index, (left, right) in enumerate(zip(before, after))
                for path in _diff_paths(left, right, f"{prefix}[{index}]")]
    return [] if before == after else [prefix]


def recorded_comparison(corpus, witness, variant):
    """Compare mechanical final state with the recorded run; keep model quality separate."""
    cell = corpus["cell"]
    cm_paths = list((cell / "code_memory_state").glob("*.json"))
    native_paths = list((cell / "manual_state").glob("*.json"))
    if len(cm_paths) != 1 or len(native_paths) != 1:
        raise ReplayError("recorded-state-files-missing")
    cm_path, native_path = cm_paths[0], native_paths[0]
    recorded_cm = json.loads(cm_path.read_text(encoding="utf-8"))
    recorded_native = json.loads(native_path.read_text(encoding="utf-8"))
    replay_native = witness["native"]
    replay_cm = witness["cm"]
    native_window_diffs = _diff_paths(recorded_native.get("window") or [], replay_native.window)
    cm_window_diffs = _diff_paths(recorded_cm.get("window") or [], replay_cm.window)
    digest_diffs = _diff_paths(recorded_cm.get("digest") or {}, replay_cm.digest.state())

    def counters(state, digest=None):
        return {"now": state.get("now"), "last_propose": state.get("last_propose"),
                "facts": len(state.get("facts") or {}),
                "extractors": len(state.get("extractors") or {}),
                "window_iids": [entry.get("iid") for entry in state.get("window") or []],
                "digest_session_ids": ([entry.get("session") for entry in (digest or {}).get("sessions") or []]
                                       if digest is not None else None)}

    replay_cm_state = {"now": replay_cm.now, "last_propose": replay_cm.last_propose,
                       "facts": replay_cm.facts, "extractors": replay_cm.extractors,
                       "window": replay_cm.window}
    replay_native_state = {"now": replay_native.now, "last_propose": replay_native.last_propose,
                           "facts": replay_native.facts, "extractors": replay_native.extractors,
                           "window": replay_native.window}
    qualification_path = corpus["run_root"] / "qualification-run.json"
    qualification = json.loads(qualification_path.read_text(encoding="utf-8"))
    return {
        "recorded_state_sha256": {"code_memory": _sha_bytes(cm_path.read_bytes()),
                                  "native": _sha_bytes(native_path.read_bytes())},
        "native_final_window_exact": not native_window_diffs,
        "native_final_window_differences": native_window_diffs,
        "cm_final_window_exact": not cm_window_diffs,
        "cm_final_window_differences": cm_window_diffs,
        "cm_final_digest_exact": not digest_diffs,
        "cm_final_digest_differences": digest_diffs,
        "variant_native_final_window_exact": not _diff_paths(
            recorded_native.get("window") or [], variant["native"].window),
        "variant_cm_final_digest_exact": not _diff_paths(
            recorded_cm.get("digest") or {}, variant["cm"].digest.state()),
        "recorded_counters": {"code_memory": counters(recorded_cm, recorded_cm.get("digest")),
                              "native": counters(recorded_native)},
        "replay_counters": {"code_memory": counters(replay_cm_state, replay_cm.digest.state()),
                            "native": counters(replay_native_state)},
        "recorded_fact_ids": {"native": sorted(recorded_native.get("facts") or {})},
        "replay_fact_ids": {"native": sorted(replay_native.facts)},
        "recorded_cm_identity_sha256": _fingerprint(
            _cm_recorded_identity_state(recorded_cm.get("facts") or {})),
        "replay_cm_identity_sha256": _fingerprint(_cm_identity_state(replay_cm.facts)),
        "fact_identity_parity": {
            "code_memory": (_cm_recorded_identity_state(recorded_cm.get("facts") or {})
                            == _cm_identity_state(replay_cm.facts)),
            "native": set(recorded_native.get("facts") or {}) == set(replay_native.facts)},
        "counterfactual_quality": "non mesurable: original scripted responses differ from this replay script",
        "qualification": {
            "sha256": _sha_bytes(qualification_path.read_bytes()),
            "mode": qualification.get("mode"), "verdict": qualification.get("verdict"),
            "window": qualification.get("window"), "cycles": qualification.get("cycles"),
            "positions": qualification.get("positions"), "totals": qualification.get("totals"),
            "grading": qualification.get("grading"),
            "campaign_qualified": qualification.get("campaign_qualified"),
            "technical_qualified": qualification.get("technical_qualified"),
        },
    }


def source_comparison(corpus):
    """Hash pinned and current working-tree sources without copying their contents."""
    run_root = corpus["run_root"]
    pinned = run_root / f"source-{SOURCE_PIN}"
    if not pinned.is_dir():
        raise ReplayError("pinned-source-missing")
    current = Path(__file__).resolve().parents[1]
    rows = []
    for relative in SOURCE_FILES:
        pinned_path, current_path = pinned / relative, current / relative
        if not pinned_path.is_file() or not current_path.is_file():
            raise ReplayError(f"source-file-missing:{relative}")
        pinned_sha = _sha_bytes(pinned_path.read_bytes())
        current_sha = _sha_bytes(current_path.read_bytes())
        rows.append({"path": relative, "pinned_sha256": pinned_sha,
                     "current_worktree_sha256": current_sha, "identical": pinned_sha == current_sha})
    pin_path = run_root / f"source-{SOURCE_PIN}.pin"
    pin_text = pin_path.read_text(encoding="utf-8") if pin_path.is_file() else ""
    return {"source_pin": SOURCE_PIN, "pin_file_present": bool(pin_text),
            "pin_file_contains_source_pin": SOURCE_PIN in pin_text,
            "current_source": "working-tree", "files": rows,
            "differing_files": [row["path"] for row in rows if not row["identical"]]}


def audit_report_totals(report):
    """Independently recompute report totals from per-tick rows or raise ReplayError."""
    for arm_name in ("witness", "variant"):
        summary = report["arms"][arm_name]
        ticks = report["ticks"]
        calls = [prompt for tick in ticks for prompt in tick["prompts"]]
        expected = {
            "due_ticks": len(ticks), "runner_calls": len(calls),
            "shared_calls": sum(prompt["kind"] == "shared" for prompt in calls),
            "native_calls": sum(prompt["kind"] == "native" for prompt in calls),
            "prompt_chars": sum(prompt[f"{arm_name}_chars"] for prompt in calls),
            "prompt_tokens_estimated": sum(
                prompt[f"{arm_name}_tokens_estimated"] for prompt in calls),
            "response_tokens_estimated": sum(
                prompt[f"{arm_name}_response_tokens_estimated"] for prompt in calls),
            "effective_tokens_estimated": sum(
                prompt[f"{arm_name}_effective_tokens_estimated"] for prompt in calls),
            "skips": sum(bool(tick[f"{arm_name}_skip"]) for tick in ticks),
            "native_admitted": sum(
                tick[f"native_admission_{arm_name}"].get("admitted", 0) for tick in ticks),
            "cm_admitted": sum(
                tick[f"cm_admission_{arm_name}"].get("admitted", 0) for tick in ticks),
        }
        for key, value in expected.items():
            if summary.get(key) != value:
                raise ReplayError(f"report-total-mismatch:{arm_name}.{key}")
        tick_folds = [tick["fold"] for tick in ticks]
        if summary.get("tick_folds") != tick_folds:
            raise ReplayError(f"report-total-mismatch:{arm_name}.tick_folds")
    comparison = report["comparison"]
    if comparison["prompt_chars_delta"] != (
            report["arms"]["variant"]["prompt_chars"] - report["arms"]["witness"]["prompt_chars"]):
        raise ReplayError("report-total-mismatch:chars-delta")
    if comparison["prompt_tokens_delta_estimated"] != (
            report["arms"]["variant"]["prompt_tokens_estimated"]
            - report["arms"]["witness"]["prompt_tokens_estimated"]):
        raise ReplayError("report-total-mismatch:tokens-delta")
    return True


def assert_sanitized(report, corpus):
    forbidden_paths = (str(corpus["run_root"]), str(Path.home()), "/Users/")
    denied_keys = {"api_key", "client_key", "origin_directory", "results_root",
                   "state_root", "tasks_file", "run_dir", "raw_prompt", "raw_response"}

    def walk(value):
        if isinstance(value, dict):
            for key, item in value.items():
                if key in denied_keys:
                    raise ReplayError(f"unsanitized-key:{key}")
                walk(item)
        elif isinstance(value, list):
            for item in value:
                walk(item)
        elif isinstance(value, str):
            if any(path and path in value for path in forbidden_paths):
                raise ReplayError("absolute-private-path-in-report")
            if any(marker in value for marker in ("vibe-home/logs", "logs/session/unified",
                                                  "journal/", "Task digests (chronological):")):
                raise ReplayError("raw-trace-material-in-report")
    walk(report)
    return True


def run_comparison(corpus, runner_factory, *, cadence=None, include_recorded=False,
                   include_sources=False):
    """Run independent witness/variant states with identical scripted responders."""
    from code_memory_context_cleanup import ContextCleanupDistiller

    witness = run_arm(corpus, runner_factory(), distiller_class=ObservedDistiller, cadence=cadence)
    variant = run_arm(corpus, runner_factory(), distiller_class=ContextCleanupDistiller,
                      cadence=cadence)
    report = compare_arms(corpus, witness, variant)
    if include_recorded:
        report["recorded_comparison"] = recorded_comparison(corpus, witness, variant)
    if include_sources:
        report["source_comparison"] = source_comparison(corpus)
    audit_report_totals(report)
    assert_sanitized(report, corpus)
    return {"report": report, "witness": witness, "variant": variant}


def write_report(report, path, corpus):
    """Write, re-read, re-total and privacy-check a sanitized aggregate JSON report."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    serialized = json.dumps(report, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
    path.write_text(serialized, encoding="utf-8")
    restored = json.loads(path.read_text(encoding="utf-8"))
    if restored != report:
        raise ReplayError("report-reread-mismatch")
    audit_report_totals(restored)
    assert_sanitized(restored, corpus)
    return _sha_bytes(path.read_bytes())


def main(argv=None):
    """Run the single authorized offline corpus with the repository's scripted FakeRunner."""
    import argparse

    experiments = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-root", type=Path,
                        default=experiments / ".native-runs" / AUTHORIZED_RUN)
    parser.add_argument("--output", type=Path,
                        default=experiments / "context-cleanup-guarded" / "real-trace-replay" / "report.json")
    args = parser.parse_args(argv)
    tests = str(experiments / "tests")
    if tests not in sys.path:
        sys.path.insert(0, tests)
    from test_code_memory_global_trigger import ScriptedRunner

    corpus = load_corpus(args.run_root)
    result = run_comparison(corpus, lambda: ScriptedRunner(TraceResponder()),
                            include_recorded=True, include_sources=True)
    report = result["report"]
    report["decision"]["reasons"] = sorted(set(
        report["decision"]["reasons"]
        + (["pinned-current-source-differences"]
           if report["source_comparison"]["differing_files"] else [])))
    sha = write_report(report, args.output, corpus)
    print(json.dumps({"report_sha256": sha,
                      "mechanical_validation": report["decision"]["mechanical_validation"],
                      "integration": report["decision"]["integration"],
                      "arms": report["arms"], "comparison": report["comparison"],
                      "checks": report["checks"]}, ensure_ascii=False, sort_keys=True))
    return 0 if report["decision"]["mechanical_validation"] == "pass" else 1


__all__ = [
    "AUTHORIZED_RUN", "CM_FACT_ID", "NATIVE_FACT_ID", "ReplayError", "TraceResponder",
    "assert_sanitized", "audit_report_totals", "cm_citation_pairs", "compare_arms",
    "load_corpus", "main", "reconstruct_digests", "recorded_comparison", "rendered_digests",
    "run_arm", "run_comparison", "source_comparison", "write_report",
]


if __name__ == "__main__":
    raise SystemExit(main())
