"""Synthetic fixtures and offline drivers for the symbol-repetition study.

No provider is contacted. Synthetic responders only make visibility/citation/admission mechanics
executable; authorized real-model artefacts are analysed separately and never replaced by them.
"""
from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

import code_memory_prevalidation as P
import code_memory_symbol_repetition as S
from tokeneconomizer.code_memory.provenance import Scope

ALPHA_V1 = "def alpha():\n    return 1\n"
ALPHA_V2 = "def alpha():\n    return 2\n"
BETA_V1 = "def beta():\n    return 1\n"
BETA_V2 = "def beta():\n    return 2\n"
TWO_SYMBOLS = P.ALPHA_V1
TWO_SYMBOLS_V2 = P.ALPHA_V2
READ_SAME_BODY = "def read():\n    return 1\n"


def read(path, *, offset=None, lines=None, comment=None):
    return {"path": path, "offset": offset, "lines": lines, "comment": comment}


def turn(*reads, prompt="inspect", command="pytest -q", output="1 passed"):
    return {"prompt": prompt, "reads": list(reads), "command": command, "output": output}


def write_transcript(path, root, turns, fold):
    """Write one simplified multi-turn Read+Bash session for the real native fold reader."""
    root = Path(root)
    events = []
    for sequence, spec in enumerate(turns):
        events.append({"type": "user", "timestamp": f"2026-12-18T10:{fold:02d}:{sequence:02d}.000Z",
                       "message": {"role": "user", "content": [
                           {"type": "text", "text": spec.get("prompt", "inspect")}]}})
        uses, results = [], []
        for rank, item in enumerate(spec.get("reads") or []):
            target = root / item["path"]
            content = target.read_text(encoding="utf-8")
            offset, lines = item.get("offset"), item.get("lines")
            call_id = f"r{sequence}-{rank}"
            if offset is None:
                observed = content
                asked = {"file_path": str(target)}
                file = {"filePath": str(target), "content": content, "startLine": 1,
                        "numLines": len(content.splitlines()), "totalLines": len(content.splitlines())}
            else:
                every = content.split("\n")
                observed = "\n".join(every[offset - 1:offset - 1 + lines])
                asked = {"file_path": str(target), "offset": offset, "limit": lines}
                file = {"filePath": str(target), "content": observed, "startLine": offset,
                        "numLines": lines, "totalLines": len(every)}
            uses.append({"type": "tool_use", "id": call_id, "name": "Read", "input": asked})
            results.append({"type": "user", "message": {"content": [
                {"type": "tool_result", "tool_use_id": call_id, "content": observed}]},
                "toolUseResult": {"type": "text", "file": file}})
        command = spec.get("command")
        if command is not None:
            call_id = f"sh{sequence}"
            uses.append({"type": "tool_use", "id": call_id, "name": "Bash",
                         "input": {"command": command}})
            results.append({"type": "user", "message": {"content": [
                {"type": "tool_result", "tool_use_id": call_id,
                 "content": spec.get("output", "passed")}]}})
        events.append({"type": "assistant", "message": {"content": uses}})
        events.extend(results)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(event) for event in events), encoding="utf-8")
    return path


def make_observed(iid, root, turns):
    """Build the CM observation with exact refs, own proofs, sequences and comments."""
    units, sequences = [], []
    for sequence, spec in enumerate(turns):
        sequences.append({"index": sequence, "message": spec.get("prompt", "inspect")})
        for rank, item in enumerate(spec.get("reads") or []):
            path, offset, lines = item["path"], item.get("offset"), item.get("lines")
            if offset is None:
                observed = P.complete_session(iid, str(root), path)
            else:
                observed = P.partial_session(iid, str(root), path, offset, lines)
            unit = copy.deepcopy(observed["units"][0])
            unit["origin"] = str(root)
            ref = f"{iid}/{sequence}.{rank}"
            unit["refs"] = [ref]
            if item.get("comment"):
                unit.setdefault("comments", []).append({"text": item["comment"], "refs": [ref],
                                                    "position": sequence})
            units.append(unit)
    return {"id": f"{iid}/0", "session": iid, "emitted": None, "seq": 0,
            "sequences": sequences, "units": units}


def make_sessions(root, initial_files, folds, edits=None):
    """Materialize independent, immutable per-fold trees like the real attempt roots."""
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    current = dict(initial_files)
    sessions = []
    for fold, spec in enumerate(folds, 1):
        current.update((edits or {}).get(fold, {}))
        snapshot = root.parent / f"{root.name}-s{fold}"
        for name, content in current.items():
            target = snapshot / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
        turns = spec["turns"]
        iid = f"s{fold}"
        transcript = write_transcript(root.parent / f"transcript-{fold}.jsonl", snapshot, turns, fold)
        sessions.append({"root": snapshot, "transcript": transcript,
                         "observed": make_observed(iid, snapshot, turns), "iid": iid,
                         "attempt_iid": iid, "resolved": spec.get("resolved", False)})
    return sessions


def _repeated_folds(count, turns_factory):
    return [{"turns": turns_factory(fold)} for fold in range(1, count + 1)]


def scenario_spec(name):
    if name == "pure_reread":
        return {"initial_files": {"a.py": ALPHA_V1, "b.py": BETA_V1},
                "folds": _repeated_folds(10, lambda _fold: [turn(read("a.py"), read("b.py"))]),
                "responder_mode": "visibility"}
    if name == "new_version":
        return {"initial_files": {"a.py": ALPHA_V1, "b.py": BETA_V1},
                "folds": _repeated_folds(10, lambda _fold: [turn(read("a.py")), turn(read("b.py"))]),
                "edits": {5: {"a.py": ALPHA_V2}}, "responder_mode": "visibility"}
    if name in {"dependency_joint", "dependency_isolated"}:
        joint = name == "dependency_joint"

        def turns(fold):
            if joint and fold >= 5:
                return [turn(read("a.py"), read("b.py"))]
            return [turn(read("a.py")), turn(read("b.py"))]
        return {"initial_files": {"a.py": ALPHA_V1, "b.py": BETA_V1},
                "folds": _repeated_folds(10, turns), "edits": {5: {"b.py": BETA_V2}},
                "responder_mode": "relation"}
    if name == "new_comment":
        return {"initial_files": {"a.py": ALPHA_V1},
                "folds": _repeated_folds(10, lambda fold: [turn(read(
                    "a.py", comment="alpha is the entry point" if fold >= 5 else None))]),
                "responder_mode": "distinct"}
    if name == "useful_unchanged":
        return {"initial_files": {"a.py": ALPHA_V1},
                "folds": _repeated_folds(10, lambda _fold: [turn(read("a.py"))]),
                "responder_mode": "distinct"}
    if name == "fragment_projection":
        return {"initial_files": {"alpha.py": TWO_SYMBOLS},
                "folds": _repeated_folds(10, lambda _fold: [
                    turn(read("alpha.py", offset=1, lines=2)),
                    turn(read("alpha.py", offset=5, lines=2))]),
                "edits": {5: {"alpha.py": TWO_SYMBOLS_V2}}, "responder_mode": "visibility"}
    if name == "legitimate_retry":
        return {"initial_files": {"a.py": ALPHA_V1},
                "folds": _repeated_folds(19, lambda fold: [turn(read(
                    "a.py", comment="new context for retry" if fold == 5 else None))]),
                "responder_mode": "visibility", "fail_calls": {1}}
    if name == "qualified_collision":
        def turns(fold):
            reads = [read("a.py")]
            if fold >= 5:
                reads.append(read("b.py"))
            return [turn(item) for item in reads]
        return {"initial_files": {"a.py": READ_SAME_BODY},
                "folds": _repeated_folds(10, turns),
                "edits": {5: {"b.py": READ_SAME_BODY}}, "responder_mode": "distinct"}
    raise KeyError(name)


SCENARIOS = ("pure_reread", "new_version", "dependency_joint", "dependency_isolated",
             "new_comment", "useful_unchanged", "fragment_projection", "legitimate_retry",
             "qualified_collision")


def run_scenario(name, base, *, cadence=5, final_root_mode="product"):
    spec = scenario_spec(name)
    results = {}
    for policy in S.POLICIES:
        root = Path(base) / name / policy / "tree"
        sessions = make_sessions(root, spec["initial_files"], spec["folds"], spec.get("edits"))
        results[policy] = S.run_arm(
            sessions, policy=policy, cadence=cadence,
            responder_mode=spec.get("responder_mode", "visibility"),
            fail_calls=spec.get("fail_calls", ()), final_root_mode=final_root_mode)
    return {"name": name, "cadence": cadence, "final_root_mode": final_root_mode,
            "responder_mode": spec.get("responder_mode", "visibility"),
            "fail_calls": sorted(spec.get("fail_calls", ())),
            "arms": {policy: S.public_result(result) for policy, result in results.items()},
            "comparison": S.compare_arms(results)}


def run_synthetic(base, *, names=SCENARIOS, cadence=5, final_root_mode="product"):
    return [run_scenario(name, Path(base) / "work", cadence=cadence,
                         final_root_mode=final_root_mode) for name in names]


def run_authorized(run_root):
    """Replay only the explicitly authorized corpus, read-only, with scripted mechanics."""
    import code_memory_context_cleanup_replay as R

    corpus = R.load_corpus(run_root)
    sessions = []
    before = {}
    for attempt in corpus["attempts"]:
        root = attempt["root"]
        before[attempt["position"]] = R.git_status(root)
        sessions.append({"root": root, "transcript": attempt["simplified"],
                         "observed": attempt["session"], "iid": attempt["instance"],
                         "attempt_iid": attempt["attempt_iid"], "resolved": attempt["resolved"],
                         "scope": Scope(None, (str(root),),
                                        mounts={attempt["container_root"]: str(root)})})
    results = {}
    for policy in S.POLICIES:
        results[policy] = S.run_arm(sessions, policy=policy, cadence=corpus["cadence"],
                                    cm_repo=corpus["series"], native_repo=corpus["repo"],
                                    generic=True, responder_mode="visibility",
                                    final_root_mode="attempt")
    unchanged = all(R.git_status(attempt["root"]) == before[attempt["position"]]
                    for attempt in corpus["attempts"])
    if not unchanged:
        raise S.StudyError("authorized-checkout-changed")
    scenario = {"name": "authorized_identical_reread", "cadence": corpus["cadence"],
                "final_root_mode": "attempt", "responder_mode": "visibility", "fail_calls": [],
                "arms": {policy: S.public_result(result) for policy, result in results.items()},
                "comparison": S.compare_arms(results)}
    metadata = {"run_id": corpus["run_id"], "source_pin": R.SOURCE_PIN,
                "sessions": len(sessions), "repo": corpus["repo"],
                "qualification": "development",
                "resolved_values": sorted({attempt["resolved"] for attempt in corpus["attempts"]}),
                "all_unresolved": all(not attempt["resolved"] for attempt in corpus["attempts"]),
                "final_root_mode": "attempt",
                "original_provider": "scripted-loopback-not-a-real-model",
                "replay_responder": "scripted-visibility-follower-not-model-behaviour",
                "checkout_status_unchanged": unchanged,
                "corpus_sha256": hashlib.sha256(json.dumps([
                    {"instance": attempt["instance"], "attempt_iid": attempt["attempt_iid"],
                     "transcript_sha256": attempt["transcript_sha256"],
                     "unified_session_sha256": attempt["unified_session_sha256"],
                     "row_sha256": attempt["row_sha256"]} for attempt in corpus["attempts"]
                ], sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()}
    return scenario, metadata


def analyze_real_model_artifact(path):
    """Use only the preserved, already authorized real-model responses; never scripted replies.

    An artifact marked `"scripted": true` -- a dry run of the validation harness -- is refused
    rather than read: its responses come from the offline responder, so counting their sources
    would fabricate model evidence. The refusal is explicit and leaves the conclusion unmeasurable.
    """
    path = Path(path)
    raw = path.read_bytes()
    report = json.loads(raw)
    try:
        artifact = str(path.resolve().relative_to(Path(__file__).resolve().parent))
    except ValueError:
        artifact = path.name
    if report.get("scripted"):
        return {
            "artifact": artifact,
            "artifact_sha256": hashlib.sha256(raw).hexdigest(),
            "source": "scripted dry-run artifact; refused as model evidence",
            "arms": {},
            "model_symbol_repetition": "non mesurable",
            "reason": ("the artifact is marked scripted: its responses come from the offline "
                       "responder, so only preserved real-model responses can be evidence"),
            "scripted_responses_used_for_model_conclusion": False,
            "refused": "scripted-artifact",
        }
    arms = {}
    for name in ("witness", "variant"):
        arm = report["arms"][name]
        response = arm.get("raw_response")
        if response is None:
            # The selection presented no proposal source at that fold, so no shared call was made:
            # there is no CM citation to measure, and the arm says so instead of inventing one.
            arms[name] = {"shared_call": False, "facts": 0, "cm_facts_with_sources": 0,
                          "qualified_symbol_sources": 0, "native_iid_citations": 0,
                          "note": arm.get("note") or "no shared call at this fold"}
            continue
        payload = json.loads(response)
        facts = payload.get("facts") or []
        cm_facts = [fact for fact in facts if any(key in fact for key in
                                                  ("source", "sources", "dependencies"))]
        sources = [source for fact in cm_facts for source in fact.get("sources") or []]
        arms[name] = {
            "shared_call": True,
            "response_sha256": hashlib.sha256(response.encode("utf-8")).hexdigest(),
            "response_sha256_matches_preserved_report": (
                hashlib.sha256(response.encode("utf-8")).hexdigest() == arm["response_sha256"]),
            "facts": len(facts), "cm_facts_with_sources": len(cm_facts),
            "qualified_symbol_sources": len(sources),
            "native_iid_citations": sum(len(fact.get("cite") or []) for fact in facts
                                        if not any(key in fact for key in
                                                   ("source", "sources", "dependencies"))),
        }
    measurable = any(arm["qualified_symbol_sources"] for arm in arms.values())
    return {
        "artifact": artifact,
        "artifact_sha256": hashlib.sha256(raw).hexdigest(),
        "source": "two previously authorized real Vibe responses; no new call",
        "arms": arms,
        "model_symbol_repetition": "measurable" if measurable else "non mesurable",
        "reason": ("qualified CM sources are available" if measurable else
                   "the authorized real responses contain only native facts and iid citations; "
                   "no path+qualified CM symbol source is available"),
        "scripted_responses_used_for_model_conclusion": False,
    }


def combine_real_model_analyses(analyses):
    """Aggregate several preserved real-model artifacts into one conclusion input.

    Each artifact is one target's pair of arms. The model behaviour is measurable when at least
    one artifact carries a qualified CM symbol source, and every artifact stays listed so a
    refused or unmeasurable one is never hidden by a measurable neighbour.
    """
    analyses = list(analyses)
    measurable = [a for a in analyses if a.get("model_symbol_repetition") == "measurable"]
    refused = [a for a in analyses if a.get("refused")]
    if measurable:
        reason = (f"qualified CM sources are available in {len(measurable)} of {len(analyses)} "
                  f"artifacts: " + ", ".join(a.get("artifact", "?") for a in measurable))
    elif refused and len(refused) == len(analyses):
        reason = "every artifact was refused as scripted; no real response was measured"
    else:
        reason = ("no artifact carries a path+qualified CM symbol source; the real responses "
                  "contain only native facts and iid citations")
    return {
        "artifacts": analyses,
        "model_symbol_repetition": "measurable" if measurable else "non mesurable",
        "reason": reason,
        "source": (f"{len(analyses)} preserved real-model artifact(s); the study made no model call"),
        "scripted_responses_used_for_model_conclusion": False,
        "refused": [a.get("artifact") for a in refused] or None,
    }


__all__ = [
    "SCENARIOS", "analyze_real_model_artifact", "combine_real_model_analyses", "make_observed", "make_sessions", "read",
    "run_authorized", "run_scenario", "run_synthetic", "scenario_spec", "turn", "write_transcript",
]
