"""PROTOTYPE, offline only: a conservative global native + Code Memory trigger.

Question: can the combined proposer skip a model call when both inputs are genuinely
redundant, without losing a useful Fact, extractor, citation, CM relation or retry?

This is a backend logic prototype requested as a repository experiment, not an HTML demo and
not a product integration.  The real fold order is CodeMemory.update followed by
Distiller.update.  Only the experimental tick decision is replaced; SharedProposer.propose,
native prompt construction/admission, CM Digest.evidence and CM admission remain product code.
No network, paid runner, product state write or production policy change is used.

Native evidence that can matter includes every public digest field (iid, resolved, edited
files, command/test templates, error flags and features), private command/output blobs, the
raw (command, output) window, existing fact and extractor specs, forgotten evidence, external
facts and the rolling window membership/order.  A new distinct iid can be a second independent
citation (MIN_CITE=2), even when its command is identical.  A different output can justify an
extractor or change a detector despite an identical command.  The product's duplicate cite
list loophole is not treated as independent evidence by this prototype.

The native snapshot includes all of those fields.  It deliberately excludes now, last_propose
and opt_tokens (clock, cadence and cost, not proposal evidence), and Fact lifecycle counters
(they are updated during every update and are not shown in the proposer prompt).  No field is
inferred from CM novelty.  Unknown or unserializable state fails open to a call.

NativeBook records an input snapshot only after a usable response.  An identical snapshot with
no pending failure/review is redundant; any change is useful.  A skip advances last_propose
only as a cadence marker: it does not mark evidence presented or close a retry.  CM redundancy
is separate and requires valid retained sources suppressed by presentation history.  No CM
sources, stale/invalid sources, preparation errors and uncertainty never prove redundancy.

Actions are explicit: both useful -> shared; native only -> native; CM only -> shared in the
combined fold (the real combined path retaining CM also carries native context); both proven
redundant -> skip.  In the product, a CM-only solo call exists only when the native
micro-skills proposer is absent and Code Memory owns its runner and cadence.  Any doubt keeps
the current native fallback.  Empty valid JSON responses are usable; malformed responses are
converted to technical failures before product parsing so they are not marked treated.
"""
from __future__ import annotations

import hashlib
import json
from collections import Counter
from pathlib import Path

import code_memory_novelty as N
import code_memory_prevalidation as P
from tokeneconomizer.code_memory.fold import SharedProposer
from tokeneconomizer.code_memory.stage import CodeMemory
from tokeneconomizer.microskills import distiller as native_distiller
from tokeneconomizer.microskills.distiller import Distiller

SHARED_PREFIX = "One proposer call produces two distinct kinds of candidates."
TOKEN_METHOD = "regex-v1: Unicode \\w+|[^\\w\\s] over the exact prompt; reply weighted 5x"
SNAPSHOT_IGNORED = {
    "now": ("Clock only; existing Facts observe it before the gate and it is not "
            "prompt evidence."),
    "last_propose": ("Cadence marker handled separately; a skip advances it without "
                     "treating evidence."),
    "last_propose_failure": ("Retry metadata gated by NativeBook, not proposal evidence; "
                             "a recovered failure must not become a new proof."),
    "opt_tokens": "Cost accounting, not proposal evidence.",
    "fact_lifecycle": ("Updated on every fold and absent from the native proposer prompt; "
                       "fact specs remain included."),
    "runner_transport": ("Transport only; the model name is included and the offline "
                         "runner is fixed."),
    "derived_raw_excerpts": ("Derived from raw_window and extractor specs, both included "
                             "in the snapshot."),
    "cm_history": "Independent CM state; it is never used to infer native redundancy.",
}


def usable_payload(raw):
    """Whether a scripted response is a usable JSON object with both response lists.

    This is intentionally stricter than parse_payload's silent empty fallback.  Candidate-level
    validation and admission remain the product's job; a valid empty response is usable.
    """
    try:
        value = json.loads(raw) if isinstance(raw, str) else None
    except (TypeError, ValueError, json.JSONDecodeError):
        return False
    return (isinstance(value, dict)
            and isinstance(value.get("extractors"), list)
            and isinstance(value.get("facts"), list))


class InvalidResponse(ValueError):
    """A response that must remain a retry, not a treated presentation."""


class ResponseValidator:
    """Wrap a fake runner and reject malformed payloads before product parsing."""

    def __init__(self, runner):
        self.runner = runner
        self.events = []

    def __call__(self, prompt, model="agent"):
        kind = "shared" if prompt.startswith(SHARED_PREFIX) else "native"
        try:
            raw, tokens = self.runner(prompt, model)
        except Exception as exc:
            self.events.append({"kind": kind, "usable": False,
                                "error": f"{type(exc).__name__}: {exc}"})
            raise
        usable = usable_payload(raw)
        self.events.append({"kind": kind, "usable": usable, "raw": raw,
                            "error": None if usable else "invalid-response"})
        if not usable:
            raise InvalidResponse("invalid-response")
        return raw, tokens

    def estimate_effective(self, prompt, raw):
        return self.runner.estimate_effective(prompt, raw)


class OfflineCodeMemory(CodeMemory):
    """Real CM fold/admission with persistence replaced by an in-memory observation."""

    def __init__(self, repo):
        super().__init__(repo)
        self.saved_roots = []

    def save(self, root):
        self.saved_roots.append(root)


class CMAdapter:
    """Present an experimental novelty view while admitting through real CodeMemory."""

    def __init__(self, real, repo):
        self.real = real
        self.repo = repo
        self.view = {"excerpts": []}
        self.record = None
        self.participation = None
        self.cm_prompt = None
        self.batches = []
        self.last_outcome = None
        self.save_completed = False
        self.saves = []

    @property
    def rejected(self):
        return self.real.rejected or {}

    def bind(self, view, record):
        self.view = view
        self.record = record
        self.participation = None
        self.cm_prompt = None
        self.last_outcome = None
        self.save_completed = False

    def has_proposal_sources(self):
        self.participation = bool(self.view.get("excerpts"))
        return self.participation

    def _proposal_prompt(self):
        self.cm_prompt = P.render_prompt(self.view, self.repo)
        return self.cm_prompt

    def _apply_proposals(self, extractors, facts):
        before = set(self.real.facts)
        self.batches.append({"extractors": extractors, "facts": facts})
        admitted = self.real._apply_proposals(extractors, facts)
        self.last_outcome = {
            "proposed": len(facts),
            "admitted": admitted,
            "new_ids": sorted(set(self.real.facts) - before),
            "rejected": dict(self.rejected),
        }
        return admitted

    def save(self, root):
        self.save_completed = False
        self.saves.append(root)
        if self.record is not None:
            self.record()
            self.record = None
        self.save_completed = True


def _json_default(value):
    if isinstance(value, set):
        return sorted(value)
    if hasattr(value, "to_dict"):
        return value.to_dict()
    raise TypeError(f"unserializable native state: {type(value).__name__}")


def fact_identity_fingerprint(fact, *, include_id=False):
    """Hash a fact at the current tick, optionally retaining its stable native id."""
    spec = {key: value for key, value in fact.spec.items()
            if key != "rev" and (include_id or key != "id")}
    claim = fact.claim() if callable(fact.claim) else fact.claim
    value = {"claim": claim, "spec": spec}
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                                     default=_json_default).encode("utf-8")).hexdigest()


def native_snapshot(native):
    """Canonical proposal evidence; unknown state raises and therefore fails open."""
    external = list(native.external_facts()) if native.external_facts else []
    value = {
        "window": native.window,
        "raw_window": native.raw_window,
        "facts": {fid: {"claim": fact.claim, "spec": fact.spec}
                  for fid, fact in native.facts.items()},
        "extractors": {name: ex.to_dict() for name, ex in native.extractors.items()},
        "forgotten": native.forgotten,
        "external_facts": external,
        "generic": native.generic,
        "model": native.model,
        "repo": native.repo,
    }
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=_json_default)


class NativeBook:
    """Exact input snapshots answered usably; changes and uncertainty stay callable."""

    def __init__(self):
        self.last_input = None
        self.pending = None

    def assess(self, native):
        try:
            snapshot = native_snapshot(native)
        except Exception as exc:
            return {"useful": True, "reason": "native-snapshot-unavailable",
                    "snapshot": None, "error": f"{type(exc).__name__}: {exc}"}
        if self.pending:
            return {"useful": True, "reason": f"native-retry-{self.pending}",
                    "snapshot": snapshot}
        if native.last_propose_failure:
            return {"useful": True, "reason": "native-prior-failure",
                    "snapshot": snapshot}
        if self.last_input is None:
            return {"useful": True, "reason": "native-cold-start", "snapshot": snapshot}
        if snapshot != self.last_input:
            return {"useful": True, "reason": "native-evidence-changed",
                    "snapshot": snapshot}
        return {"useful": False, "reason": "native-identical-after-usable-response",
                "snapshot": snapshot}

    def record(self, snapshot, *, usable, review=False):
        if not usable:
            self.pending = "technical-failure"
            return
        if snapshot is None:
            self.pending = "snapshot-unavailable"
            return
        if review:
            self.pending = "admission-review"
            return
        self.last_input = snapshot
        self.pending = None


class GlobalTrigger:
    """Experimental decision layer around the real shared and native proposer paths."""

    def __init__(self, cm, root, adapter, shared, repo="repo"):
        self.cm = cm
        self.root = str(root)
        self.repo = repo
        self.adapter = adapter
        self.shared = shared
        self.history = N.PresentationHistory(f"{repo}/vibe")
        self.retry = N.RetryBook()
        self.native_book = NativeBook()
        self.rows = []
        self.native_outcome = None
        self.cm_review = False
        self.active = None

    def prepare_cm(self, native, *, retries):
        del native  # the CM assessment never derives native novelty from this object
        review = self.cm_review
        self.cm_review = False       # a review precaution lasts one assessment, not forever
        try:
            view, report, record = N.arm_view(
                self.cm.digest, self.root, self.history, "novelty",
                force=self.retry.force_triples() if retries else (),
                suppress=self.retry.suppress_triples() if retries else ())
            presented = N.triples_of(view)
            if view.get("excerpts"):
                status, reason = "useful", "cm-novelty"
            elif not self.cm.digest.retained():
                status, reason = "absent", "cm-no-retained-sources"
            elif report["excluded_symbols"] or (
                    report["dropped_units"] and not report["suppressed_symbols"]):
                status, reason = "invalid", "cm-no-valid-sources"
            elif report["suppressed_symbols"] or report["suppressed_units"]:
                status, reason = "redundant", "cm-presentation-history"
            else:
                status, reason = "uncertain", "cm-empty-without-redundancy-proof"
            if review and status == "redundant":
                status, reason = "uncertain", "cm-review-after-refusal"
            assessment = {"status": status, "reason": reason, "view": view,
                          "report": report, "record": record, "presented": presented,
                          "info": N.info_fp(presented)}
            self.adapter.bind(view, record)
            return assessment
        except Exception as exc:
            self.cm_review = True
            self.adapter.bind({"excerpts": []}, None)
            return {"status": "error", "reason": "cm-preparation-error",
                    "error": f"{type(exc).__name__}: {exc}", "view": {"excerpts": []},
                    "report": {}, "record": None, "presented": set(),
                    "info": N.info_fp(())}

    @staticmethod
    def choose(native, cm):
        """Return (action, reasons), failing open whenever redundancy is not proven."""
        reasons = [native["reason"], cm["reason"]]
        if cm["status"] == "useful":
            return "shared", reasons + ["both-useful" if native["useful"] else "cm-only"]
        if native["useful"]:
            return "native", reasons + ["native-useful"]
        if cm["status"] == "redundant":
            return "skip", reasons + ["both-proven-redundant"]
        return "native", reasons + ["cm-not-proven-redundant"]

    def _native(self, native):
        shared = native.shared_propose
        native.shared_propose = None
        try:
            Distiller._maybe_propose(native)
        finally:
            native.shared_propose = shared

    def witness_propose(self, native):
        """The old shared-then-native gate, with the same novelty CM view."""
        cm = self.prepare_cm(native, retries=False)
        row = {"decision": "shared" if cm["status"] == "useful" else "native",
               "action": "shared" if cm["status"] == "useful" else "native",
               "native_reason": "witness-not-assessed",
               "cm_reason": cm["reason"], "reasons": [cm["reason"], "witness-gate"],
               "cm_status": cm["status"], "presented": sorted(cm["presented"])}
        self.rows.append(row)
        self.active = {"row": row, "cm": cm, "event_start": 0, "witness": True}
        result = self.shared.propose(native)
        if not result:
            row["action"] = "native"
            row["reasons"].append("shared-declined-native-fallback")
        return result

    def maybe_propose(self, native):
        event_start = len(native.runner.events)
        retry_start = len(self.retry.events)
        cm = self.prepare_cm(native, retries=True)
        if self.retry.pending:
            self.retry.lapse_missing(native.now, cm["presented"])
        native_assessment = self.native_book.assess(native)
        action, reasons = self.choose(native_assessment, cm)
        if action == "skip" and self.retry.pending:
            action = "shared"
            reasons.append("cm-retry-pending")
        row = {"decision": action, "action": action,
               "native_reason": native_assessment["reason"],
               "cm_reason": cm["reason"], "reasons": reasons,
               "cm_status": cm["status"], "presented": sorted(cm["presented"]),
               "native_snapshot_sha256": (hashlib.sha256(
                   native_assessment["snapshot"].encode()).hexdigest()
                   if native_assessment["snapshot"] else None)}
        self.native_outcome = None
        self.active = {"row": row, "cm": cm, "native": native_assessment,
                       "event_start": event_start, "retry_start": retry_start,
                       "witness": False}
        if action == "skip":
            # Cadence only: no presentation history, usable snapshot or retry is closed.
            native.last_propose = native.now
        elif action == "shared":
            if not self.shared.propose(native):
                row["action"] = "native"
                row["reasons"].append("shared-declined-native-fallback")
                self._native(native)
        else:
            self._native(native)
        self._finish(native)
        self.rows.append(row)
        self.active = None
        return row

    def _finish(self, native):
        active = self.active
        row, cm = active["row"], active["cm"]
        events = native.runner.events[active["event_start"]:]
        shared_events = [event for event in events if event.get("kind") == "shared"]
        native_events = [event for event in events if event.get("kind") == "native"]
        # A shared response carries native context too.  If shared declined before its
        # runner, only the actual native fallback response can update the native book.
        book_events = shared_events or native_events
        usable_native = bool(book_events) and all(event["usable"] for event in book_events)
        error = next((event["error"] for event in events if not event["usable"]), None)
        outcome = self.native_outcome or {"proposed": 0, "admitted": 0,
                                          "extractors_proposed": 0,
                                          "extractors_admitted": 0}
        review = (outcome["proposed"] > outcome["admitted"]
                  or outcome["extractors_proposed"] > outcome["extractors_admitted"])
        if row["action"] != "skip":
            self.native_book.record(active["native"]["snapshot"], usable=usable_native,
                                    review=review)
        retry_start = active["retry_start"]
        cm_outcome = self.adapter.last_outcome
        cm_refused = bool(cm_outcome and cm_outcome["proposed"] > cm_outcome["admitted"])
        shared_runner_usable = (bool(shared_events)
                                and all(event["usable"] for event in shared_events))
        shared_usable = (shared_runner_usable and cm_outcome is not None
                         and self.adapter.save_completed)
        shared_failed = bool(shared_events) and not shared_runner_usable
        cm_save_failed = (shared_runner_usable and not shared_usable
                          and row["decision"] == "shared" and bool(cm["presented"]))
        cm_response = "not-called"
        if row["decision"] == "shared" and cm["presented"]:
            if shared_usable:
                cm_response = "usable"
                self.retry.on_usable(native.now, cm["presented"],
                                     empty=not cm_outcome or not cm_outcome["proposed"])
                self.cm_review = cm_refused
            elif shared_failed or cm_save_failed:
                cm_response = "error"
                self.retry.on_failure(native.now, cm["info"], cm["presented"],
                                      error or "proposal-not-saved")
                self.cm_review = True
            else:
                # A native fallback is not a CM response and closes no CM retry.
                self.cm_review = True
        elif row["decision"] == "shared" and row["action"] == "native":
            # A CM preparation/decline is not an absence of novelty and is not treated.
            self.cm_review = True
        if row["action"] == "skip":
            outcome_name = "skipped"
        else:
            outcome_name = "usable" if usable_native else "error"
        row.update({"outcome": outcome_name, "cm_response": cm_response,
                    "error": error if outcome_name == "error" else None,
                    "retry_events": self.retry.events[retry_start:],
                    "native_pending": self.native_book.pending,
                    "cm_pending": len(self.retry.pending),
                    "cm_review": self.cm_review})


class ObservedDistiller(Distiller):
    """Observation-only subclass: preserve native behavior and record real admissions."""

    last_admission = None

    def _apply_proposals(self, extractors, facts):
        before = set(self.extractors)
        admitted = super()._apply_proposals(extractors, facts)
        self.last_admission = {
            "proposed": len(facts), "admitted": admitted,
            "extractors_proposed": len(extractors),
            "extractors_admitted": len(set(self.extractors) - before),
        }
        return admitted


class GlobalDistiller(ObservedDistiller):
    """Real native update/cadence with only the experimental tick decision replaced."""

    trigger = None

    def _maybe_propose(self):
        if self.runner is None or not self.window:
            return
        if self.trigger is None:
            return super()._maybe_propose()
        self.trigger.maybe_propose(self)

    def _apply_proposals(self, extractors, facts):
        admitted = super()._apply_proposals(extractors, facts)
        if self.trigger is not None:
            self.trigger.native_outcome = dict(self.last_admission)
        return admitted


def write_session(work, root, spec, index):
    """Write one real Claude Read+Bash transcript for the product fold readers."""
    work = Path(work)
    work.mkdir(parents=True, exist_ok=True)
    root = Path(root)
    uses, results = [], []
    for number, name in enumerate(spec.get("reads", ("a.py",))):
        target = root / name
        content = target.read_text(encoding="utf-8")
        lines = len(content.splitlines())
        rid = f"r{number}"
        uses.append({"type": "tool_use", "id": rid, "name": "Read",
                     "input": {"file_path": str(target)}})
        results.append({"type": "user", "message": {"content": [
            {"type": "tool_result", "tool_use_id": rid, "content": content}]},
            "toolUseResult": {"type": "text", "file": {
                "filePath": str(target), "content": content, "startLine": 1,
                "numLines": lines, "totalLines": lines}}})
    command = spec.get("command", "pytest")
    if command is not None:
        uses.append({"type": "tool_use", "id": "sh", "name": "Bash",
                     "input": {"command": command}})
        results.append({"type": "user", "message": {"content": [
            {"type": "tool_result", "tool_use_id": "sh",
             "content": spec.get("output", "passed")}]}})
    events = [
        {"type": "user", "timestamp": f"2026-12-18T10:{index:02d}:00.000Z",
         "message": {"role": "user", "content": [
             {"type": "text", "text": spec.get("prompt", "work")}]}},
        {"type": "assistant", "message": {"content": uses}},
        *results,
    ]
    path = work / f"session-{index:03d}.jsonl"
    path.write_text("\n".join(json.dumps(event) for event in events), encoding="utf-8")
    return str(path)


def _call_kind(prompt):
    return "shared" if prompt.startswith(SHARED_PREFIX) else "native"


def run_scenario(root, work, sessions, runner, *, prototype=False, cadence=3,
                 distiller_class=None, trigger_factory=None, captures_factory=None):
    """Fold the same real sessions through witness or prototype and return measurements.

    `runner` is a FakeRunner-compatible object.  No tick is manually invoked: the product's
    update gate and PROPOSE_EVERY determine every due fold.  The returned rows contain actual
    runner calls, prompt metrics and real admission deltas; folds between ticks are retained.
    Optional experimental subclasses leave the default witness and exact prototype unchanged.
    """
    previous_cadence = native_distiller.PROPOSE_EVERY
    native_distiller.PROPOSE_EVERY = int(cadence)
    try:
        cm = OfflineCodeMemory("repo")
        cm.workspace = str(root)
        cm.host = "claude"
        cm.runner = None
        adapter = CMAdapter(cm, "repo")
        shared = SharedProposer()
        shared.stage = adapter
        shared.root = "offline-no-write"
        validator = ResponseValidator(runner) if prototype else None
        native_class = distiller_class or (GlobalDistiller if prototype else ObservedDistiller)
        native = native_class("repo", runner=validator or runner, model="fake")
        trigger = (trigger_factory or GlobalTrigger)(cm, root, adapter, shared)
        if prototype:
            native.trigger = trigger
        else:
            native.shared_propose = trigger.witness_propose
        rows, folds = [], []
        for index, spec in enumerate(sessions, 1):
            iid = spec["iid"]
            transcript = write_session(work, root, spec, index)
            before_calls = len(runner.calls)
            native.last_admission = None
            before_rows = len(trigger.rows)
            # This is the product order: CM absorbs first, native update owns the shared tick.
            captures = (captures_factory(transcript, spec, index)
                        if captures_factory is not None else None)
            cm.update(transcript, iid=iid, resolved=spec.get("resolved", True),
                      captures=captures)
            native.update(transcript, iid=iid, resolved=spec.get("resolved", True))
            new_rows = trigger.rows[before_rows:]
            calls = runner.calls[before_calls:]
            due = bool(new_rows)
            fold = {"fold": index, "iid": iid, "due": due,
                    "runner_calls": len(calls), "last_propose": native.last_propose,
                    "window_iids": [digest["iid"] for digest in native.window],
                    "raw_sessions": len(native.raw_window)}
            folds.append(fold)
            if not due:
                continue
            row = new_rows[-1]
            row.update({
                "fold": index, "iid": iid, "due": True,
                "call": calls[-1] and _call_kind(calls[-1]["prompt"]) if calls else None,
                "path": ("SharedProposer.propose" if row["action"] == "shared"
                         else "Distiller._maybe_propose native fallback"
                         if row["action"] == "native" else "zero-call cadence marker only"),
                "call_types": [_call_kind(call["prompt"]) for call in calls],
                "runner_calls": len(calls),
                "shared_calls": sum(_call_kind(call["prompt"]) == "shared" for call in calls),
                "native_calls": sum(_call_kind(call["prompt"]) == "native" for call in calls),
                "prompt_chars": sum(call["chars"] for call in calls),
                "prompt_tokens": sum(call["tokens"] for call in calls),
                "native_admitted": (native.last_admission or {}).get("admitted", 0),
                "cm_admitted": (adapter.last_outcome or {}).get("admitted", 0),
                "native_extractors_admitted": (native.last_admission or {}).get(
                    "extractors_admitted", 0),
                "native_fact_ids": sorted(native.facts),
                "native_fact_fingerprints": sorted(
                    fact_identity_fingerprint(fact, include_id=True)
                    for fact in native.facts.values()),
                "native_extractor_ids": sorted(native.extractors),
                "cm_fact_ids": sorted(cm.facts),
                "cm_fact_fingerprints": sorted(
                    fact_identity_fingerprint(fact) for fact in cm.facts.values()),
                "cm_rejected": dict(adapter.rejected),
                "cm_record_pending": adapter.record is not None,
                "cm_save_completed": adapter.save_completed,
                "last_propose": native.last_propose,
                "window_iids": [digest["iid"] for digest in native.window],
                "raw_sessions": len(native.raw_window),
                "skip": row["action"] == "skip" and not calls,
            })
            rows.append(row)
        summary = {
            "due_ticks": len(rows),
            "shared_calls": sum(row["shared_calls"] for row in rows),
            "native_calls": sum(row["native_calls"] for row in rows),
            "runner_calls": len(runner.calls),
            "skips": sum(bool(row["skip"]) for row in rows),
            "skip_reasons": dict(Counter(";".join(row["reasons"])
                                           for row in rows if row["skip"])),
            "prompt_chars": sum(call["chars"] for call in runner.calls),
            "prompt_tokens": sum(call["tokens"] for call in runner.calls),
            "token_method": TOKEN_METHOD,
            "native_admitted": sum(row["native_admitted"] for row in rows),
            "native_extractors_admitted": sum(
                row["native_extractors_admitted"] for row in rows),
            "cm_admitted": sum(row["cm_admitted"] for row in rows),
        }
        return {"rows": rows, "folds": folds, "summary": summary, "runner": runner,
                "validator": validator, "native": native, "cm": cm, "trigger": trigger,
                "adapter": adapter}
    finally:
        native_distiller.PROPOSE_EVERY = previous_cadence


__all__ = ["GlobalDistiller", "GlobalTrigger", "NativeBook", "ObservedDistiller",
           "ResponseValidator", "SNAPSHOT_IGNORED", "TOKEN_METHOD", "native_snapshot",
           "run_scenario", "usable_payload"]
