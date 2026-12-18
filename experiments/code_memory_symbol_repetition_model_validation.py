"""Prepare and consume the real-model validation of the CM symbol-repetition study.

The study's last open question is whether a real model keeps citing the same CM symbols when the
prompt repeats them. Answering it needs real responses, and this repository's standing rule for
this study is that no new model, network or paid call happens without an explicit authorization.
This module never contacts a model, a network or a paid API; it does everything around that step:

- `capture` renders the exact prompts the witness and novelty arms send at one fold of one
  scenario, through the study's own arms, and records their hashes. Deterministic and offline:
  the scripted responder still answers, so capturing never changes the measurement.
- `export_prompts` writes those prompt texts to a file so they can be sent to a real model
  outside this process. The fixtures are synthetic and built in a temporary directory; the file
  is local working material, not a report.
- `build_artifacts` writes the artifact schema `analyze_real_model_artifact` reads, one per
  scenario. Without `--responses` it is a DRY RUN: scripted responses are stored and each
  artifact is marked `"scripted": true`, which the analyzer refuses as model evidence. With
  `--responses <file>`, a mapping of "scenario:fold" to {"witness": text, "variant": text}
  holding the real responses produced outside this process, the artifacts are marked real and
  carry the prompt hashes they were built from. Responses are keyed by target and arm, not by
  prompt hash: catalogue ids are random uuids, so prompt hashes are not stable between captures.
  Every arm that made a shared call must have a response, or the build is refused.

Usage:
    # 1. export the prompts to send (no call is made)
    python experiments/code_memory_symbol_repetition_model_validation.py \
        --scenario pure_reread:9 --scenario new_comment:9 \
        --export-prompts experiments/symbol-repetition-model-validation/prompts-to-send.json \
        --out experiments/symbol-repetition-model-validation

    # 2. after real responses exist, keyed by "scenario:fold" then arm:
    python experiments/code_memory_symbol_repetition_model_validation.py \
        --scenario pure_reread:9 --scenario new_comment:9 \
        --responses experiments/symbol-repetition-model-validation/responses.json \
        --out experiments/symbol-repetition-model-validation
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
import tempfile
from pathlib import Path

EXPERIMENTS = Path(__file__).resolve().parent
REPOSITORY = EXPERIMENTS.parent
for _path in (str(REPOSITORY), str(EXPERIMENTS)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import code_memory_symbol_repetition as S
import code_memory_symbol_repetition_scenarios as X

ARMS = (("witness", "witness"), ("novelty", "variant"))
SCHEMA = 1
# Fixed on purpose: prompts embed their fixture root, so a random temporary directory would
# change every prompt hash between captures and break a response file keyed by hash.
DEFAULT_FIXTURES_ROOT = Path(tempfile.gettempdir()) / "te-cm-symbol-repetition-validation"


def _sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def capture(scenario, fold, *, cadence=5, base=None):
    """The exact prompts both arms send at one fold, with the ticks they belong to.

    Returns `{"scenario", "fold", "cadence", "calls": [...]}` where each call names its arm, kind,
    model, prompt text, prompt sha256 and the tick fold it was measured in. Fixtures are synthetic
    and built under `base`, which defaults to a FIXED directory: the prompts embed their root, so
    a random temporary directory would change every prompt hash between two captures and a
    response file keyed by hash would no longer match. The directory is rebuilt from scratch on
    each capture, so repeated captures on this machine produce identical hashes.
    """
    spec = X.scenario_spec(scenario)
    calls = []
    root_base = Path(base) if base else DEFAULT_FIXTURES_ROOT
    if root_base.exists():
        shutil.rmtree(root_base)
    root_base.mkdir(parents=True)
    for policy, _arm in ARMS:
        root = root_base / scenario / policy / "tree"
        sessions = X.make_sessions(root, spec["initial_files"], spec["folds"],
                                   spec.get("edits"))
        captured = []

        def on_call(row, raw, _captured=captured):
            _captured.append({"kind": row["kind"], "model": row["model"],
                              "prompt": row["prompt"], "prompt_sha256": row["sha256"],
                              "chars": row["chars"], "error": row["error"],
                              "scripted_response_sha256": _sha(raw) if raw else None})

        result = S.run_arm(sessions, policy=policy, cadence=cadence,
                           responder_mode=spec.get("responder_mode", "visibility"),
                           fail_calls=spec.get("fail_calls", ()), on_call=on_call)
        by_hash = {row["prompt_sha256"]: row for row in captured}
        tick = next((row for row in result["ticks"] if row["fold"] == fold), None)
        if tick is None:
            raise S.StudyError(f"no-tick-at-fold:{scenario}:{fold}")
        for call in tick["calls"]:
            row = dict(by_hash[call["sha256"]])
            row.update({"arm": dict(ARMS)[policy], "policy": policy, "fold": fold})
            calls.append(row)
    return {"scenario": scenario, "fold": fold, "cadence": cadence, "calls": calls,
            "fixtures_root": str(root_base)}


def target_key(captured):
    """The stable key a response file uses: scenario and fold. Prompt hashes are NOT stable --
    the catalogue ids of admitted facts are random uuids -- so responses are keyed by target and
    arm, and the prompt hash is recorded inside the artifact for integrity only."""
    return f"{captured['scenario']}:{captured['fold']}"


def export_prompts(captures, path):
    """Write the prompt texts to send, keyed by target and arm, plus a response template."""
    targets, template = {}, {}
    for captured in captures:
        key = target_key(captured)
        arms, template_arms = {}, {}
        for call in captured["calls"]:
            if call["kind"] != "shared":
                continue
            arms[call["arm"]] = {"policy": call["policy"], "prompt_sha256": call["prompt_sha256"],
                                 "chars": call["chars"], "error": call["error"],
                                 "prompt": call["prompt"]}
            template_arms[call["arm"]] = ""
        targets[key] = {"scenario": captured["scenario"], "fold": captured["fold"],
                        "fixtures_root": captured["fixtures_root"], "arms": arms}
        template[key] = template_arms
    payload = {
        "note": ("synthetic fixtures rendered by the study's own arms; local working material, "
                 "not a report. Fill responses.template.json with the real response for each "
                 "target and arm, then pass it as --responses. An arm with no shared call needs "
                 "no response: the selection presented nothing at that fold."),
        "targets": targets,
    }
    write_json(path, payload)
    template_path = Path(path).with_name("responses.template.json")
    write_json(template_path, template)
    return Path(path), template_path


def build_artifact(captured, responses=None, prompt_hashes=None):
    """The artifact `analyze_real_model_artifact` reads, built from one captured scenario.

    `responses` maps "scenario:fold" to {"witness": text, "variant": text} -- the real responses
    produced outside this process. Without it the artifact is a dry run: scripted responses are
    stored and the artifact is marked scripted, so the analyzer refuses it as model evidence.
    With it, every arm that made a shared call must have a non-empty response or the build is
    refused rather than completed silently. An arm whose selection presented no proposal source
    made no shared call; that is recorded as such and needs no response.
    """
    scripted = responses is None
    supplied = (responses or {}).get(target_key(captured)) or {}
    arms = {}
    for policy, arm in ARMS:
        shared = [call for call in captured["calls"]
                  if call["policy"] == policy and call["kind"] == "shared"]
        if not shared:
            arms[arm] = {"policy": policy, "fold": captured["fold"], "shared_call": False,
                         "prompt_sha256": None, "response_sha256": None, "raw_response": None,
                         "note": ("no proposal source at this fold: the shared call was not made, "
                                  "so no CM citation can be measured here")}
            continue
        call = shared[-1]
        sent = (prompt_hashes or {}).get(target_key(captured), {}).get(arm) or {}
        if scripted:
            raw = None
            response_sha256 = call["scripted_response_sha256"]
        else:
            raw = supplied.get(arm)
            if not raw:
                raise S.StudyError(f"missing-real-response:{target_key(captured)}:{arm}")
            response_sha256 = _sha(raw)
        arms[arm] = {"policy": policy, "fold": call["fold"], "kind": call["kind"],
                     "shared_call": True, "error": call["error"],
                     "model": call["model"],
                     # The hash of the prompt actually sent wins over a fresh capture: catalogue
                     # ids are random, so a re-capture would record a different prompt.
                     "prompt_sha256": sent.get("prompt_sha256") or call["prompt_sha256"],
                     "captured_prompt_sha256": call["prompt_sha256"],
                     "prompt_chars": sent.get("prompt_chars") or call["chars"],
                     "response_sha256": response_sha256,
                     "response_sha256_matches_real_call": (
                         None if scripted or not sent.get("response_sha256")
                         else sent["response_sha256"] == response_sha256),
                     "real_call_export_dir": sent.get("export_dir"),
                     "raw_response": raw}
    return {
        "schema": SCHEMA,
        "scripted": scripted,
        "scenario": captured["scenario"],
        "fold": captured["fold"],
        "cadence": captured["cadence"],
        "arms": arms,
        "provenance": {
            "prompts": "rendered by the study's own arms; synthetic fixtures, temporary directory",
            "responses": ("scripted offline responder (dry run, not model evidence)" if scripted
                          else "real responses supplied in --responses, keyed by target and arm"),
            "model_calls_made_by_this_module": 0,
            "network_calls_made_by_this_module": 0,
        },
    }


def summarize_responses(responses):
    """What a set of real responses does and does not allow measuring.

    Only what the texts contain is counted: validity, distinctness, fact counts, native iid
    citations and CM-keyed facts. No conclusion about symbol repetition is drawn here: that needs
    qualified CM sources, and a response set without any cannot support it either way.
    """
    CM_KEYS = ("source", "sources", "dependencies")
    targets, hashes = {}, {}
    for key, arms in sorted(responses.items()):
        row = {}
        for arm, text in sorted(arms.items()):
            digest = _sha(text)
            hashes[digest] = hashes.get(digest, 0) + 1
            try:
                payload = json.loads(text)
            except ValueError:
                row[arm] = {"valid_json": False, "response_sha256": digest}
                continue
            facts = payload.get("facts") or []
            cm = [fact for fact in facts if any(k in fact for k in CM_KEYS)]
            native = [fact for fact in facts if not any(k in fact for k in CM_KEYS)]
            row[arm] = {
                "valid_json": True,
                "response_sha256": digest,
                "chars": len(text),
                "facts": len(facts),
                "extractors": len(payload.get("extractors") or []),
                "cm_facts_with_sources": len(cm),
                "qualified_symbol_sources": sum(len(fact.get("sources") or []) for fact in cm),
                "native_facts": len(native),
                "native_iid_citations": sorted({cite for fact in native
                                                for cite in (fact.get("cite") or [])}),
            }
        cited = {arm: set(row[arm].get("native_iid_citations") or ()) for arm in row
                 if row[arm].get("valid_json")}
        row["same_native_citations_across_arms"] = (len(cited) > 1
                                                    and len({frozenset(v) for v in cited.values()}) == 1)
        targets[key] = row
    return {
        "targets": targets,
        "responses": sum(len(arms) for arms in responses.values()),
        "distinct_responses": len(hashes),
        "duplicate_response_hashes": sorted(h for h, n in hashes.items() if n > 1),
        "targets_with_any_qualified_cm_source": sorted(
            key for key, row in targets.items()
            if any(arm.get("qualified_symbol_sources") for arm in row.values()
                   if isinstance(arm, dict))),
        "limits": [
            "one real response per arm and target: no repetition across calls can be measured",
            "no response carries a qualified CM source, so model symbol repetition is not measurable from them",
            "native iid citations are descriptive only; they are not CM symbol citations",
        ],
    }


def write_json(path, payload):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    return path


def parse_targets(values):
    targets = []
    for value in values:
        name, _, fold = value.partition(":")
        if name not in X.SCENARIOS:
            raise SystemExit(f"unknown-scenario:{name}")
        targets.append((name, int(fold) if fold else 9))
    return targets


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenario", action="append", default=None,
                        help="name[:fold], repeatable; default pure_reread:9")
    parser.add_argument("--cadence", type=int, default=5)
    parser.add_argument("--out", type=Path,
                        default=EXPERIMENTS / "symbol-repetition-model-validation")
    parser.add_argument("--export-prompts", type=Path, default=None,
                        help="write the prompt texts to send, plus a response template")
    parser.add_argument("--prompt-hashes", type=Path, default=None,
                        help="sidecar of the prompt hashes actually sent (from the real-call driver)")
    parser.add_argument("--responses", type=Path, default=None,
                        help='JSON mapping of "scenario:fold" to {"witness": text, "variant": text}')
    args = parser.parse_args(argv)

    out = args.out.resolve()
    try:
        out.relative_to(EXPERIMENTS.resolve())
    except ValueError as exc:
        raise SystemExit("output-must-stay-inside-experiments") from exc

    targets = parse_targets(args.scenario or ["pure_reread:9"])
    captures = [capture(name, fold, cadence=args.cadence) for name, fold in targets]

    responses = None
    if args.responses is not None:
        responses = json.loads(Path(args.responses).read_text(encoding="utf-8"))
    prompt_hashes = None
    if args.prompt_hashes is not None:
        prompt_hashes = json.loads(Path(args.prompt_hashes).read_text(encoding="utf-8"))
    exported = export_prompts(captures, args.export_prompts) if args.export_prompts else None

    summary = {"scripted": responses is None, "targets": [], "exported": None}
    if exported:
        summary["exported"] = {"prompts": str(exported[0]), "template": str(exported[1])}
    for captured in captures:
        key = target_key(captured)
        if responses is not None and key not in responses:
            # Not answered: no artifact is built and nothing is inferred. Answering a subset is
            # allowed; answering a target but omitting an arm that called is refused inside
            # build_artifact, so a missing response can never read as "no citation".
            summary["targets"].append({"scenario": captured["scenario"],
                                       "fold": captured["fold"], "status": "not-answered"})
            continue
        artifact = build_artifact(captured, responses, prompt_hashes)
        directory = out / f"{captured['scenario']}-{captured['fold']}"
        name = "artifact-scripted.json" if artifact["scripted"] else "artifact-real.json"
        path = write_json(directory / name, artifact)
        write_json(directory / "prompts.json", {
            "scenario": captured["scenario"], "fold": captured["fold"],
            "note": ("prompt texts are not persisted here: they are synthetic fixtures "
                     "regenerated by capture(), or exported with --export-prompts"),
            "calls": [{key: value for key, value in call.items() if key != "prompt"}
                      for call in captured["calls"]],
        })
        analysis = X.analyze_real_model_artifact(path)
        if responses is not None:
            write_json(out / "real-responses-summary.json", summarize_responses(responses))
        summary["targets"].append({
            "scenario": captured["scenario"], "fold": captured["fold"],
            "artifact": str(path),
            "artifact_sha256": _sha(path.read_text(encoding="utf-8")),
            "calls": [{"arm": call["arm"], "kind": call["kind"],
                       "prompt_sha256": call["prompt_sha256"], "chars": call["chars"]}
                      for call in captured["calls"]],
            "analyzer_status": analysis["model_symbol_repetition"],
            "analyzer_reason": analysis["reason"],
            "refused": analysis.get("refused"),
            "qualified_symbol_sources": {name: arm.get("qualified_symbol_sources")
                                         for name, arm in analysis["arms"].items()},
        })
    print(json.dumps(summary, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
