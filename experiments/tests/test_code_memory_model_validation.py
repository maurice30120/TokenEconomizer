"""Offline tests for the real-model validation harness of the CM symbol-repetition study.

No model, network or paid call is made here: prompts are captured from the study's own arms and
responses are either the scripted ones (refused as evidence) or synthetic text supplied by the
test, which stands in for the file a real run would produce.
"""
import json
import shutil
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import code_memory_symbol_repetition as S
import code_memory_symbol_repetition_model_validation as V
import code_memory_symbol_repetition_scenarios as X

CM_MARKER = S.CM_MARKER


def _shared(captured, policy):
    return [call for call in captured["calls"]
            if call["policy"] == policy and call["kind"] == "shared"]


def test_capture_records_the_exact_prompts_of_both_arms():
    captured = V.capture("new_comment", 9)

    assert captured["scenario"] == "new_comment" and captured["fold"] == 9
    witness, novelty = _shared(captured, "witness"), _shared(captured, "novelty")
    assert len(witness) == len(novelty) == 1
    assert witness[0]["prompt_sha256"] != novelty[0]["prompt_sha256"]
    assert CM_MARKER in witness[0]["prompt"] and CM_MARKER in novelty[0]["prompt"]
    # The selection withholds repeated listings, so the novelty prompt carries less CM text.
    assert novelty[0]["chars"] < witness[0]["chars"]
    assert {call["arm"] for call in captured["calls"]} == {"witness", "variant"}


def test_a_suppressed_tick_is_recorded_as_no_shared_call():
    captured = V.capture("pure_reread", 9)

    assert len(_shared(captured, "witness")) == 1
    assert _shared(captured, "novelty") == []
    artifact = V.build_artifact(captured)
    assert artifact["arms"]["witness"]["shared_call"] is True
    variant = artifact["arms"]["variant"]
    assert variant["shared_call"] is False and variant["raw_response"] is None
    assert "no proposal source" in variant["note"]


def test_a_scripted_artifact_is_refused_as_model_evidence(tmp_path):
    captured = V.capture("new_comment", 9)
    path = V.write_json(tmp_path / "artifact-scripted.json", V.build_artifact(captured))

    analysis = X.analyze_real_model_artifact(path)

    assert analysis["refused"] == "scripted-artifact"
    assert analysis["model_symbol_repetition"] == "non mesurable"
    assert analysis["scripted_responses_used_for_model_conclusion"] is False
    assert analysis["arms"] == {}


def _real_responses(captured, facts_by_arm):
    """Responses keyed by target then arm, the stable key (prompt hashes are not stable)."""
    arms = {}
    for policy, arm in V.ARMS:
        if _shared(captured, policy):
            arms[arm] = json.dumps({"extractors": [], "facts": facts_by_arm[policy]})
    return {V.target_key(captured): arms}


def test_a_real_artifact_with_qualified_sources_is_measurable(tmp_path):
    captured = V.capture("new_comment", 9)
    witness_call = _shared(captured, "witness")[0]
    parsed = S.parse_cm_prompt(witness_call["prompt"])
    symbol = parsed["view"]["excerpts"][0]["symbols"][0]
    ref = parsed["view"]["excerpts"][0]["refs"][0]
    responses = _real_responses(captured, {
        "witness": [{"id": "f1", "claim": "c", "sources": [{"ref": ref, "symbol": symbol}]}],
        "novelty": [{"id": "n1", "claim": "c", "cite": ["iid-1"]}],
    })
    artifact = V.build_artifact(captured, responses)
    assert artifact["scripted"] is False
    path = V.write_json(tmp_path / "artifact-real.json", artifact)

    analysis = X.analyze_real_model_artifact(path)

    assert "refused" not in analysis
    assert analysis["model_symbol_repetition"] == "measurable"
    assert analysis["arms"]["witness"]["qualified_symbol_sources"] == 1
    assert analysis["arms"]["witness"]["response_sha256_matches_preserved_report"] is True
    assert analysis["arms"]["variant"]["native_iid_citations"] == 1
    assert analysis["arms"]["variant"]["qualified_symbol_sources"] == 0


def test_a_real_artifact_with_native_facts_only_stays_unmeasurable(tmp_path):
    captured = V.capture("new_comment", 9)
    responses = _real_responses(captured, {
        "witness": [{"id": "f1", "claim": "c", "cite": ["iid-1"]}],
        "novelty": [],
    })
    path = V.write_json(tmp_path / "artifact-real.json", V.build_artifact(captured, responses))

    analysis = X.analyze_real_model_artifact(path)

    assert analysis["model_symbol_repetition"] == "non mesurable"
    assert "no path+qualified CM symbol source" in analysis["reason"]


def test_a_missing_real_response_is_refused():
    captured = V.capture("new_comment", 9)

    with pytest.raises(S.StudyError, match="missing-real-response"):
        V.build_artifact(captured, {})
    with pytest.raises(S.StudyError, match="missing-real-response"):
        V.build_artifact(captured, {V.target_key(captured): {"witness": "{\"facts\": []}"}})


def test_exported_prompts_and_template_use_the_stable_key(tmp_path):
    captured = V.capture("pure_reread", 9)
    prompts_path, template_path = V.export_prompts([captured], tmp_path / "prompts.json")

    exported = json.loads(prompts_path.read_text(encoding="utf-8"))
    template = json.loads(template_path.read_text(encoding="utf-8"))
    key = V.target_key(captured)
    assert key == "pure_reread:9"
    # Only the witness arm made a shared call at this fold, so only it needs a response.
    assert set(exported["targets"][key]["arms"]) == {"witness"}
    assert set(template[key]) == {"witness"}
    assert CM_MARKER in exported["targets"][key]["arms"]["witness"]["prompt"]


def test_observing_calls_sees_every_call_without_changing_them(tmp_path):
    """The observer sees exactly the calls the arm recorded, answers included; admission ids are
    random by design, so the invariant is on the calls themselves, not on a whole re-run."""
    spec = X.scenario_spec("pure_reread")
    sessions = X.make_sessions(Path(tmp_path) / "tree", spec["initial_files"], spec["folds"],
                               spec.get("edits"))
    seen = []

    def on_call(row, raw):
        seen.append((row["sha256"], raw))

    result = S.run_arm(sessions, policy="witness", cadence=5,
                       responder_mode=spec.get("responder_mode", "visibility"), on_call=on_call)
    public = S.public_result(result)

    recorded = [call["sha256"] for tick in public["ticks"] for call in tick["calls"]]
    assert [sha for sha, _raw in seen] == recorded
    assert seen and all(raw for _sha, raw in seen)


def test_an_unanswered_target_is_reported_and_not_inferred(tmp_path):
    """Answering a subset is allowed: the unanswered target is listed as such, and no artifact is
    built for it -- while an answered target missing an arm that called is still refused."""
    answered = V.capture("new_comment", 9)
    responses = _real_responses(answered, {"witness": [], "novelty": []})
    # Outputs must stay inside experiments/, so the test uses a scratch directory there.
    out = V.EXPERIMENTS / ".tmp-test-model-validation"
    import code_memory_symbol_repetition_model_validation as harness

    argv = ["--scenario", "new_comment:9", "--scenario", "pure_reread:9",
            "--responses", str(_write(tmp_path / "responses.json", responses)),
            "--out", str(out)]
    # main() prints a JSON summary; capture it through the module's own summary builder path.
    import io
    from contextlib import redirect_stdout
    buffer = io.StringIO()
    with redirect_stdout(buffer):
        harness.main(argv)
    summary = json.loads(buffer.getvalue())
    statuses = {row["scenario"]: row.get("status", "built") for row in summary["targets"]}
    assert statuses == {"new_comment": "built", "pure_reread": "not-answered"}
    assert (out / "new_comment-9" / "artifact-real.json").exists()
    assert not (out / "pure_reread-9" / "artifact-real.json").exists()
    shutil.rmtree(out)


def _write(path, payload):
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def test_real_prompt_hash_sidecar_wins_over_a_fresh_capture(tmp_path):
    """The artifact must record the hash of the prompt actually sent, not of a re-capture."""
    captured = V.capture("new_comment", 9)
    responses = _real_responses(captured, {"witness": [], "novelty": []})
    sent = {"new_comment:9": {"witness": {"prompt_sha256": "a" * 64, "prompt_chars": 11795,
                                         "response_sha256": "b" * 64,
                                         "export_dir": "real-calls/new_comment-9-witness"},
                              "variant": {"prompt_sha256": "c" * 64, "prompt_chars": 11720,
                                          "response_sha256": "d" * 64,
                                          "export_dir": "real-calls/new_comment-9-variant"}}}
    artifact = V.build_artifact(captured, responses, sent)
    for arm in ("witness", "variant"):
        row = artifact["arms"][arm]
        assert row["prompt_sha256"] == sent["new_comment:9"][arm]["prompt_sha256"]
        assert row["captured_prompt_sha256"] != row["prompt_sha256"]
        assert row["response_sha256_matches_real_call"] is False   # stand-in text, not the real one
        assert row["real_call_export_dir"].startswith("real-calls/")


def test_combine_real_model_analyses_keeps_every_artifact_visible():
    measurable = {"artifact": "a.json", "model_symbol_repetition": "measurable", "arms": {}}
    plain = {"artifact": "b.json", "model_symbol_repetition": "non mesurable", "arms": {}}
    refused = {"artifact": "c.json", "model_symbol_repetition": "non mesurable", "refused": "scripted-artifact"}
    combined = X.combine_real_model_analyses([plain, measurable, refused])
    assert combined["model_symbol_repetition"] == "measurable"
    assert [a["artifact"] for a in combined["artifacts"]] == ["b.json", "a.json", "c.json"]
    assert combined["refused"] == ["c.json"]
    assert X.combine_real_model_analyses([plain, refused])["model_symbol_repetition"] == "non mesurable"
    assert X.combine_real_model_analyses([refused])["refused"] == ["c.json"]


def test_the_preserved_real_artifact_still_reads():
    artifact = Path(__file__).resolve().parents[1] / "context-cleanup-guarded" / "model-pilot" / "report.json"
    if not artifact.exists():
        pytest.skip("preserved real-model artifact is not checked out")

    analysis = X.analyze_real_model_artifact(artifact)

    assert "refused" not in analysis
    assert analysis["model_symbol_repetition"] == "non mesurable"
    assert set(analysis["arms"]) == {"witness", "variant"}
    assert all(arm["shared_call"] is True for arm in analysis["arms"].values())
