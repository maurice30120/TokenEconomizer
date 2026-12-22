"""End-to-end analysis tests on explicit simulated artifacts; never model evidence."""
import copy
import json
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import code_memory_novelty_product_real as P
import code_memory_novelty_product_real_analysis as A

SCRIPT = Path(P.__file__).resolve()


def _worker(out, fixture, arm_out, home, flag, fold):
    command = [sys.executable, str(SCRIPT), "--worker", "--simulated",
               "--out", str(out), "--scenario", "pure_reread", "--flag", flag,
               "--fold", str(fold), "--fixture", str(fixture), "--arm-out", str(arm_out),
               "--home", str(home), "--scratch", str(out / "scratch" / f"{flag}-{fold}")]
    completed = subprocess.run(command, capture_output=True, text=True, timeout=60)
    assert completed.returncode == 0, completed.stderr


@pytest.fixture(scope="module")
def simulated_run(tmp_path_factory):
    out = tmp_path_factory.mktemp("product-real-analysis") / "out"
    fixture = out / "fixtures" / "pure_reread"
    P.build_fixture("pure_reread", fixture)
    spec = P.scenario_spec("pure_reread")
    for flag in P.FLAGS:
        for fold in range(1, P.FOLDS + 1):
            P.materialize_fold(fixture / "repo", fixture, spec, fold)
            _worker(out, fixture, out / "arms" / f"pure_reread-{flag}",
                    out / "homes" / f"pure_reread-{flag}", flag, fold)
    protocol = P.protocol()
    protocol["scenarios"] = ["pure_reread"]
    protocol["expectations"] = {"pure_reread": protocol["expectations"]["pure_reread"]}
    protocol["maximum_planned_calls"] = 6
    P.write_json(out / "protocol-precall.json", protocol)
    P.write_json(out / "run-manifest.json", {
        "schema": "novelty-product-real-run/v1", "status": "completed-simulated",
        "protocol": protocol, "arms": []})
    return out


def test_analysis_separates_repetitions_admissions_readmissions_and_duplicates(simulated_run):
    analysis = A.build_analysis(simulated_run)
    off = analysis["arms"]["pure_reread-off"]
    on = analysis["arms"]["pure_reread-on"]

    assert sorted(off["prompt_repetitions"]) == [
        "a.py::alpha_value@cdc821e0980c9bc2", "a.py::read_value@2454c0142c889597"]
    assert all(folds == [2, 5, 8] for folds in off["prompt_repetitions"].values())
    assert on["prompt_repetitions"] == {}
    assert off["intra_prompt_duplicate_ref_symbol_pairs"] > 0
    assert off["intra_prompt_duplicate_text_declarations"] == 0
    assert off["reintroduced_text_identity_occurrences"] == 0

    assert off["admission_events"] == 3
    assert on["admission_events"] == 1
    assert off["readmission_identity_events"] == 4
    assert on["readmission_identity_events"] == 0
    for tick in off["ticks"]:
        reconciliation = tick["admission_reconciliation"]
        assert reconciliation["derived_candidates"] == 1
        assert reconciliation["changed_stock_facts"] == 1
        assert reconciliation["ledger_admitted"] == 1
        assert reconciliation["unmatched_changed_facts"] == []
    assert off["provenance_errors"] == []

    final_off = off["ticks"][-1]["active_duplicates"]
    final_on = on["ticks"][-1]["active_duplicates"]
    assert final_off["exact_duplicate_groups"] == 0
    assert final_off["shared_proof_identity_groups"] == 2
    assert final_on["exact_duplicate_groups"] == 0
    assert final_on["shared_proof_identity_groups"] == 0


def test_native_fallback_is_redundant_only_when_actual_stock_retains(simulated_run):
    analysis = A.build_analysis(simulated_run)
    scenario = analysis["scenarios"][0]
    on = analysis["arms"]["pure_reread-on"]

    assert [call["kind"] for tick in on["ticks"] for call in tick["calls"]] == [
        "shared", "native", "native"]
    assert scenario["losses"] == []
    assert {row["fold"] for row in scenario["redundant_omissions"]} == {5, 8}
    for tick in on["ticks"][1:]:
        assert tick["response_quality"]["primary"]["correct_answer"] is None
        assert tick["stock_quality"]["primary"]["correct_answer"] is True
        assert tick["stock_quality"]["primary"]["admission_complete"] is True


def test_simulated_evidence_cannot_pass_and_public_summary_is_sanitized(simulated_run):
    analysis = A.build_analysis(simulated_run)
    summary = A._summary(analysis)

    assert analysis["decision"]["recommended_decision"] == "defer"
    assert analysis["decision"]["production_adoption"] is False
    assert analysis["decision"]["real_model_evidence"] is False
    assert "not-real-model-evidence" in analysis["decision"]["reasons"]
    assert "economics-unknown" in analysis["decision"]["reasons"]
    assert A.assert_sanitized(summary) is True
    assert A.assert_sanitized(A.render_markdown(summary)) is True


def test_invalid_response_is_never_converted_to_a_usable_empty_answer():
    assert A.parse_response('{"extractors":[],"facts":[]}') == (
        {"extractors": [], "facts": []}, "answered")
    payload, status = A.parse_response('{"extractors":[],"facts":[]}\n\nExplanation')
    assert payload is None
    assert status == "invalid-response"


def test_resume_marks_only_durable_folded_sessions_without_replaying(tmp_path):
    out = tmp_path / "out"
    fold = out / "arms" / "pure_reread-off" / "folds" / "fold-5"
    P.write_json(fold / "result.json", {
        "session_id": "s5", "error": "RuntimeError: post-fold-guard",
        "calls": [{"call_index": 1, "error": "InvalidResponse: invalid-response"}]})
    store = out / "homes" / "pure_reread-off" / "repos" / "widget" / "claude"
    P.write_json(store / "folded.json", {"s5": {"at": 1}})
    (store / "ledger.jsonl").write_text(
        json.dumps({"kind": "session", "session_id": "s5"}) + "\n", encoding="utf-8")
    manifest = {"arms": [{"scenario": "pure_reread", "flag": "off", "folds": [
        {"fold": 5, "status": "error"}]}]}

    reconciled = P._reconcile_completed_call_errors(out, manifest)

    assert reconciled == [{"scenario": "pure_reread", "flag": "off", "fold": 5,
                           "session_replayed": False, "evidence": "folded.json+ledger.jsonl"}]
    assert manifest["arms"][0]["folds"][0]["status"] == "completed-with-worker-error"
    assert manifest["arms"][0]["folds"][0]["worker_error"] == "RuntimeError: post-fold-guard"
    assert manifest["arms"][0]["folds"][0]["call_errors"] == ["InvalidResponse: invalid-response"]
    assert P._completed_folds(manifest["arms"][0]) == {5}


def test_resume_ledger_only_crash_window_is_not_replayed(tmp_path):
    out = tmp_path / "out"
    fold = out / "arms" / "pure_reread-off" / "folds" / "fold-5"
    P.write_json(fold / "result.json", {
        "session_id": "s5", "error": "RuntimeError: post-ledger-crash", "calls": []})
    store = out / "homes" / "pure_reread-off" / "repos" / "widget" / "claude"
    store.mkdir(parents=True)
    (store / "ledger.jsonl").write_text(
        json.dumps({"kind": "session", "session_id": "s5"}) + "\n", encoding="utf-8")
    manifest = {"arms": [{"scenario": "pure_reread", "flag": "off", "folds": [
        {"fold": 5, "status": "error"}]}]}

    reconciled = P._reconcile_completed_call_errors(out, manifest)
    assert reconciled[0]["evidence"] == "ledger.jsonl"
    assert reconciled[0]["session_replayed"] is False
    assert manifest["arms"][0]["folds"][0]["status"] == "completed-with-worker-error"
    assert P._completed_folds(manifest["arms"][0]) == {5}


def test_resume_missing_result_with_ledger_evidence_is_not_replayed(tmp_path):
    out = tmp_path / "out"
    P.write_json(out / "fixtures" / "pure_reread" / "fixture-manifest.json",
                 {"folds": [{"fold": 5, "session_id": "s5"}]})
    store = out / "homes" / "pure_reread-off" / "repos" / "widget" / "claude"
    store.mkdir(parents=True)
    (store / "ledger.jsonl").write_text(
        json.dumps({"kind": "session", "session_id": "s5"}) + "\n", encoding="utf-8")
    manifest = {"arms": [{"scenario": "pure_reread", "flag": "off", "folds": [
        {"fold": 5, "status": "missing-result"}]}]}

    reconciled = P._reconcile_completed_call_errors(out, manifest)
    assert reconciled[0]["session_replayed"] is False
    assert manifest["arms"][0]["folds"][0]["status"] == "completed-with-worker-error"
    assert manifest["arms"][0]["folds"][0]["worker_error"] == (
        "WorkerFoldNotCompleted:missing-result")


def test_resume_does_not_reconcile_an_error_without_durable_fold_evidence(tmp_path):
    out = tmp_path / "out"
    fold = out / "arms" / "pure_reread-off" / "folds" / "fold-5"
    P.write_json(fold / "result.json", {"session_id": "s5", "error": "RuntimeError: before-fold"})
    manifest = {"arms": [{"scenario": "pure_reread", "flag": "off", "folds": [
        {"fold": 5, "status": "error"}]}]}

    assert P._reconcile_completed_call_errors(out, manifest) == []
    assert manifest["arms"][0]["folds"][0]["status"] == "error"


def test_duplicate_proofs_inside_one_fact_are_not_active_entry_duplicates():
    proof = {"path": "a.py", "symbol": "read", "sha256": "abc123",
             "language": "python", "grammar_version": "1", "runtime_version": "1"}

    def state(facts):
        return {"code_memory": {"document": {"facts": facts}}}

    one = {"spec": {"claim": "one", "proof": [proof, proof]},
           "life": {"state": "ACTIVE"}}
    assert A.active_duplicates(state({"one": one}))["shared_proof_identity_groups"] == 0

    two = {"spec": {"claim": "two", "proof": [proof]}, "life": {"state": "ACTIVE"}}
    result = A.active_duplicates(state({"one": one, "two": two}))
    assert result["shared_proof_identity_groups"] == 1
    assert result["shared_proof_identities_distinct_mechanisms_allowed"][0]["facts"] == [
        "one", "two"]
    assert result["exact_duplicate_groups"] == 0


def test_product_mode_accepts_product_json_but_preserves_invalid_evidence():
    fenced = '```json\n{"extractors":[],"facts":[]}\n```\n\nTrailing explanation.'
    assert A.parse_response(fenced, "product") == ({"extractors": [], "facts": []}, "answered")
    assert A.parse_response(fenced, "strict")[1] == "invalid-response"
    assert A.parse_response('{"facts":[]}', "product") == ({"facts": []}, "answered")
    for raw in ("not json", '{"extractors":[],"facts":[}', '{"extractors":[]}',
                '{"extractors":null,"facts":[]}', "[]"):
        assert A.parse_response(raw, "product") == (None, "invalid-response")


def test_product_fact_filter_handles_messy_entries_without_crashing():
    raw = json.dumps({"extractors": [], "facts": [None, "source", {
        "id": "valid", "claim": "valid", "detector": {"kind": "proof"}, "sources": []}]})
    payload, status = A.parse_response(raw, "product")
    assert status == "answered"
    facts, filtered, status = A._response_facts(raw, payload)
    assert status == "answered"
    assert [fact["id"] for fact in facts] == ["valid"]
    assert filtered == 2


def test_vibe_prefix_verification_checks_the_exact_sent_bytes(tmp_path):
    prompt = "exact product prompt"
    sent = P.SIDECALL_PREFIX + prompt
    path = tmp_path / "sent.txt"
    path.write_text(sent, encoding="utf-8")
    record = {"prompt_file": str(path), "sent_prompt_sha256": P.sha_text(sent)}

    expected, errors = A._sent_prompt_errors(record, prompt, "vibe", 7)
    assert expected == sent
    assert errors == []
    _expected, errors = A._sent_prompt_errors(record, prompt, "none", 7)
    assert "sent-prompt-hash-mismatch:7" in errors
    assert "sent-prompt-bytes-mismatch:7" in errors


def test_readmissions_use_only_earlier_ticks_not_another_event_in_the_same_tick(tmp_path, monkeypatch):
    def fake_tick(_out, _scenario, _flag, fold, _protocol):
        identities = (["x", "y"], ["x"]) if fold == 2 else (("x",) if fold == 5 else ())
        identities = [list(row) for row in identities]
        return {"fold": fold, "calls": [], "call_errors": [], "provenance_errors": [],
                "admissions": [{"identities": list(row)} for row in identities],
                "retry_events": []}

    monkeypatch.setattr(A, "analyze_tick", fake_tick)
    arm = A.analyze_arm(tmp_path, "pure_reread", "off", {})
    first, second, third = arm["ticks"]
    assert [event["readmissions"] for event in first["admissions"]] == [[], []]
    assert second["admissions"][0]["readmissions"] == ["x"]
    assert third["admissions"] == []
    assert arm["readmission_identity_events"] == 1


def test_decision_implements_two_scenario_reject_and_missing_evidence_defer():
    def arm(complete=True):
        return {"complete_real_calls": complete,
                "usage": {"total_tokens": 10, "cost_usd": 0.0,
                          "call_status_counts": {"answered": 1}}}

    def scene(name, losses):
        return {"scenario": name, "initial_prompt_parity": True,
                "off_baseline_correct": True, "losses": losses}

    loss = {"component": "correct_answer"}
    provenance = {"real_model_evidence": True, "errors": []}
    model = {"mismatches": []}
    two = [scene("one", [loss]), scene("two", [loss])]
    assert A.decide({"off": arm(), "on": arm()}, two, provenance, model, "product")[
        "recommended_decision"] == "reject"
    one = [scene("one", [loss]), scene("two", [])]
    assert A.decide({"off": arm(), "on": arm()}, one, provenance, model, "product")[
        "recommended_decision"] == "defer"
    assert A.decide({"off": arm(False), "on": arm()}, two, provenance, model, "product")[
        "recommended_decision"] == "defer"
    invalid = arm()
    invalid["usage"]["call_status_counts"] = {"invalid-response": 1}
    no_losses = [scene("one", []), scene("two", [])]
    assert A.decide({"off": invalid, "on": arm()}, no_losses, provenance, model, "product")[
        "recommended_decision"] == "defer"


def test_analysis_does_not_mutate_campaign_fixture_bytes(simulated_run):
    repo = simulated_run / "fixtures" / "pure_reread" / "repo"
    before = {str(path.relative_to(repo)): path.read_bytes()
              for path in repo.rglob("*") if path.is_file()}
    A.build_analysis(simulated_run)
    after = {str(path.relative_to(repo)): path.read_bytes()
             for path in repo.rglob("*") if path.is_file()}
    assert after == before


def test_public_arm_hashes_provider_session_and_worker_ids():
    public = A._public_arm({"ticks": [{"worker_instance": "private-worker", "worker_pid": 1234}],
                            "context": {
        "session_ids": ["private-provider-session"],
        "unique_session_ids": ["private-provider-session"]}})
    serialized = json.dumps(public)
    assert "private-provider-session" not in serialized
    assert "private-worker" not in serialized
    assert public["context"]["session_ids"][0] != "private-provider-session"
    assert public["ticks"][0]["worker_instance_sha256"] != "private-worker"
    assert "worker_instance" not in public["ticks"][0]
    assert "worker_pid" not in public["ticks"][0]
    with pytest.raises(ValueError, match="unsanitized-key:worker_instance"):
        A.assert_sanitized({"worker_instance": "private-worker"})


def test_stale_active_fact_cannot_satisfy_a_new_version_expectation(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    path = repo / "a.py"
    old = P.A_COLLISION
    new = P.A_COLLISION_V2
    path.write_text(old, encoding="utf-8")
    old_proofs = [A.resolve_symbol(str(repo), "a.py", old.encode(), symbol)[0]
                  for symbol in ("read", "source_value")]
    path.write_text(new, encoding="utf-8")
    current_ids = {A._identity(A.resolve_symbol(str(repo), "a.py", new.encode(), symbol)[0])
                   for symbol in ("read", "source_value")}
    state = {"code_memory": {"document": {"facts": {"stale": {
        "spec": {"claim": "read calls source_value and source_value returns A-17",
                 "proof": old_proofs}, "life": {"state": "ACTIVE"}}}}}}
    expectation = {"path": "a.py", "relation": ("read", "source_value"), "value": "A-99",
                   "context_terms": [], "new_version": True,
                   "expected_proof_identities": sorted(current_ids)}

    score = A.stock_scores(state, expectation, repo)
    assert score["correct_answer"] is False
    assert score["admission_complete"] is False
    assert A.active_duplicates(state, repo)["exact_duplicate_groups"] == 0


def test_vibe_error_fold_recovers_prompt_once_and_never_counts_as_usable(tmp_path):
    out = tmp_path / "out"
    arm = out / "arms" / "pure_reread-off"
    fold = arm / "folds" / "fold-2"
    prompt = "exact product prompt"
    sent = P.SIDECALL_PREFIX + prompt
    prompt_file = arm / "prompts" / "call.txt"
    prompt_file.parent.mkdir(parents=True, exist_ok=True)
    prompt_file.write_text(sent, encoding="utf-8")
    raw = '```json\n{"extractors":[],"facts":[]}\n```'
    record = {"call_index": 0, "status": "answered", "prompt_sha256": P.sha_text(prompt),
              "sent_prompt_sha256": P.sha_text(sent), "prompt_file": str(prompt_file),
              "raw_response": raw}
    (arm / "calls.jsonl").write_text(json.dumps(record) + "\n", encoding="utf-8")
    P.write_json(fold / "result.json", {
        "fold": 2, "status": "error", "error": "RuntimeError: post-fold-guard",
        "worker_error": "RuntimeError: post-fold-guard",
        "validation_mode": "product", "sidecall_prefix": "vibe",
        "calls": [{"call_index": 0, "kind": "shared", "prompt_sha256": P.sha_text(prompt)}]})
    args = P.build_parser().parse_args(["--validation-mode", "product", "--sidecall-prefix", "vibe"])
    protocol = P.protocol(args)

    row = A.analyze_tick(out, "pure_reread", "off", 2, protocol)

    assert row["calls"][0]["prompt_sha256"] == P.sha_text(prompt)
    assert row["calls"][0]["response_status"] == "answered"
    assert "fold-worker-error" in row["provenance_errors"]
    assert not any(error.startswith(("prompt-hash-mismatch", "sent-prompt-"))
                   for error in row["provenance_errors"])
    assert A._usable_paired_tick(row) is False


def test_error_or_worker_error_tick_is_not_usable_evidence():
    tick = {"fold_status": "completed", "worker_error": None, "call_errors": [],
            "calls": [{"record_status": "answered", "response_status": "answered"}]}
    assert A._usable_paired_tick(tick) is True
    assert A._usable_paired_tick(dict(tick, fold_status="error")) is False
    assert A._usable_paired_tick(dict(tick, worker_error="RuntimeError: guard")) is False
    assert A._usable_paired_tick(dict(tick, call_errors=["InvalidResponse"])) is False


def test_native_fallback_with_actual_stock_loss_is_not_left_unclassified():
    def tick(fold, answer, stock):
        response = {field: None for field in A.QUALITY_FIELDS}
        stored = {field: None for field in A.QUALITY_FIELDS}
        response["correct_answer"] = answer
        stored["correct_answer"] = stock
        return {"fold": fold, "fold_status": "completed", "worker_error": None,
                "call_errors": [], "calls": [{"record_status": "answered",
                                             "response_status": "answered",
                                             "prompt_sha256": "same"}],
                "response_quality": {"primary": response},
                "stock_quality": {"primary": stored}}

    def arm(rows):
        return {"ticks": rows, "usage": {"total_tokens": 1, "cost_usd": 0.0}}

    off = arm([tick(2, True, True), tick(5, None, None), tick(8, None, None)])
    on = arm([tick(2, None, False), tick(5, None, None), tick(8, None, None)])
    scene = A.compare_scenario(None, "pure_reread", off, on, P.protocol())
    assert any(loss["fold"] == 2 and loss["component"] == "correct_answer"
               and loss["paired_evidence_usable"] is True for loss in scene["losses"])


def test_missing_result_analysis_defers_instead_of_raising(tmp_path):
    out = tmp_path / "out"
    protocol = P.protocol()
    protocol["scenarios"] = ["pure_reread"]
    protocol["expectations"] = {"pure_reread": protocol["expectations"]["pure_reread"]}
    P.write_json(out / "protocol-precall.json", protocol)
    P.write_json(out / "run-manifest.json", {
        "schema": "novelty-product-real-run/v1", "status": "completed-with-errors",
        "protocol": protocol, "arms": []})

    analysis = A.build_analysis(out)

    assert analysis["decision"]["recommended_decision"] == "defer"
    assert "missing-fold-result" in analysis["arms"]["pure_reread-off"]["provenance_errors"]


def test_stock_retained_response_regressions_are_descriptive_not_frozen_losses():
    def quality(**values):
        row = {field: None for field in A.QUALITY_FIELDS}
        row.update(values)
        return row

    def tick(fold, response, stock):
        return {"fold": fold, "fold_status": "completed", "worker_error": None,
                "call_errors": [], "calls": [{"record_status": "answered",
                                             "response_status": "answered",
                                             "prompt_sha256": "same"}],
                "response_quality": {"primary": response},
                "stock_quality": {"primary": stock}}

    def arm(rows):
        return {"ticks": rows, "complete_real_calls": True,
                "usage": {"total_tokens": 1, "cost_usd": 0.0,
                          "call_status_counts": {"answered": 3}}}

    fold2 = quality(correct_relation=True, exact_value=True, correct_answer=True,
                    source_completeness=True, admission_complete=True)
    off5 = quality(correct_relation=True, exact_value=True, context_correct=False,
                   correct_answer=False, source_completeness=True, admission_complete=True)
    on5_response = quality(correct_relation=False, exact_value=False, context_correct=False,
                           correct_answer=False, source_completeness=False,
                           admission_complete=False)
    empty = quality()
    off = arm([tick(2, fold2, fold2), tick(5, off5, off5), tick(8, empty, empty)])
    on = arm([tick(2, fold2, fold2), tick(5, on5_response, off5), tick(8, empty, empty)])

    scene = A.compare_scenario(None, "pure_reread", off, on, P.protocol())

    assert scene["losses"] == []
    assert scene["redundant_omissions"] == []
    regressions = [row for row in scene["response_regressions"] if row["fold"] == 5]
    assert {row["component"] for row in regressions} == {
        "correct_relation", "exact_value", "source_completeness", "admission_complete"}
    assert all(row["on_stock"] is True and row["paired_evidence_usable"] is True
               for row in regressions)
    assert all(row["component"] != "correct_answer" for row in regressions)
    provenance = {"real_model_evidence": True, "errors": []}
    model = {"mismatches": []}
    decision = A.decide({"off": off, "on": on}, [scene], provenance, model, "product")
    two_scenarios = A.decide({"off": off, "on": on},
                             [scene, dict(scene, scenario="other")], provenance, model, "product")
    assert decision["recommended_decision"] == "adopt_for_further_validation"
    assert decision["production_adoption"] is False
    assert decision["useful_loss_candidates"] == 0
    assert two_scenarios["recommended_decision"] == "adopt_for_further_validation"
    assert two_scenarios["reject_threshold_met"] is False


def test_markdown_labels_union_events_duplicates_and_regressions(simulated_run):
    summary = A._summary(A.build_analysis(simulated_run))
    second = copy.deepcopy(summary["scenarios"][0])
    second["scenario"] = "new_comment"
    second["response_regressions"] = [{
        "fold": 5, "expectation": "primary", "component": "correct_relation",
        "off_response": True, "on_response": False, "off_stock": True, "on_stock": True,
        "paired_evidence_usable": True,
        "attribution": "paired-arm-cumulative-difference-not-single-variable"}]
    summary["scenarios"].append(second)
    for flag in P.FLAGS:
        summary["arms"][f"new_comment-{flag}"] = copy.deepcopy(
            summary["arms"][f"pure_reread-{flag}"])

    report = A.render_markdown(summary)

    assert "Admission events off → on" in report
    assert "Readmission identity events off → on" in report
    assert "| **Total (scenario sum)** | 4 → 0 |" in report
    assert "Cross-scenario union of repetition identity keys: **2 → 0**" in report
    assert "not cross-scenario deduplicated" in report
    assert "### Active stock duplicates" in report
    assert "Exact duplicate groups off → on" in report
    assert "Shared-proof identity groups off → on" in report
    assert "### Stock-retained response regressions" in report
    assert "`new_comment` | 5 | `primary` | `correct_relation` | true | false | true | true |" in report
    assert "not frozen-rule" in report
    assert A.assert_sanitized(summary) is True
    assert A.assert_sanitized(report) is True
