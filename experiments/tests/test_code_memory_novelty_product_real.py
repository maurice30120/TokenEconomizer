"""Offline tests for the product-faithful real-fold campaign; no paid call is made."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import code_memory_novelty_product_real as P
from code_memory_novelty_real_calls import RealResponder

SCRIPT = Path(P.__file__).resolve()


def test_protocol_pre_registers_product_flags_limits_and_new_version():
    protocol = P.protocol()

    assert protocol["flags"] == ["off", "on"]
    assert protocol["maximum_planned_calls"] == 18
    assert protocol["budget_usd"] == 2.0
    assert protocol["max_price_per_call_usd"] == 0.25
    assert protocol["official_campaign"] is False
    assert protocol["production_adoption"] is False
    assert "fresh worker OS process per fold" in protocol["process_rule"]
    assert protocol["expectations"]["qualified_collision"]["8"]["secondary"][0]["value"] == "A-99"
    assert protocol["expectations"]["new_comment"]["5"]["primary"]["comment_only"] is True


@pytest.mark.parametrize("name", P.SCENARIOS)
def test_fixture_materialization_reproduces_every_fold_byte_for_byte(name, tmp_path):
    root = tmp_path / "fixture"
    manifest = P.build_fixture(name, root)
    spec = P.scenario_spec(name)

    for row in manifest["folds"]:
        fold = row["fold"]
        files = P.materialize_fold(root / "repo", root, spec, fold)
        assert {key: P.sha_text(value) for key, value in files.items()} == row["files_sha256"]
        transcript = (root / row["transcript"]).read_text(encoding="utf-8")
        assert P.sha_bytes((root / row["transcript"]).read_bytes()) == row["transcript_sha256"]
        assert row["question"] in transcript
        for name_in_read in row["reads"]:
            assert json.dumps(files[name_in_read], ensure_ascii=False) in transcript
    comment = manifest["folds"][4]["comment"]
    assert (comment == P.PUBLIC_COMMENT) == (name == "new_comment")


def test_call_kind_refuses_to_confuse_cm_solo_with_native_fallback():
    assert P._call_kind(P.SHARED_PREFIX + "prompt") == "shared"
    assert P._call_kind("native prompt") == "native"
    assert P._call_kind("prefix" + P.CM_MARKER + "digest") == "cm-solo"
    assert P._call_kind("Mine repository-specific Code Memory:") == "cm-solo"


def test_real_responder_can_send_the_exact_product_prompt_without_a_prefix(tmp_path):
    responder = RealResponder("pure_reread", "off", tmp_path / "arm", tmp_path / "scratch",
                              deadline=10, budget_usd=2, started=0, prefix="")

    record, _workdir, _export = responder._base("exact product prompt", 0)

    assert Path(record["prompt_file"]).read_text(encoding="utf-8") == "exact product prompt"
    assert record["sent_prompt_sha256"] == record["prompt_sha256"]


def test_dry_run_writes_the_precall_protocol_without_starting_a_worker(tmp_path, monkeypatch):
    monkeypatch.setattr(P, "EXPERIMENTS", tmp_path)

    def forbidden(*_args, **_kwargs):
        raise AssertionError("dry-run must not start a worker")

    monkeypatch.setattr(P.subprocess, "run", forbidden)
    out = tmp_path / "out"
    assert P.main(["--out", str(out), "--dry-run"]) == 0

    manifest = json.loads((out / "run-manifest.json").read_text(encoding="utf-8"))
    protocol = json.loads((out / "protocol-precall.json").read_text(encoding="utf-8"))
    assert manifest["status"] == "planned-no-calls"
    assert manifest["protocol_sha256"] == P.sha_bytes((out / "protocol-precall.json").read_bytes())
    assert protocol["maximum_planned_calls"] == 18
    assert not (out / "arms").exists()


def _worker(out, fixture, arm_out, home, flag, fold, scratch, extra=()):
    command = [sys.executable, str(SCRIPT), "--worker", "--simulated",
               "--out", str(out), "--scenario", "pure_reread", "--flag", flag,
               "--fold", str(fold), "--fixture", str(fixture), "--arm-out", str(arm_out),
               "--home", str(home), "--scratch", str(scratch), *extra]
    return subprocess.run(command, capture_output=True, text=True, timeout=60)


def _fold_result(arm_out, fold):
    return json.loads((arm_out / "folds" / f"fold-{fold}" / "result.json").read_text(
        encoding="utf-8"))


def _paid_calls(arm_out):
    rows = []
    for fold in P.TICKS:
        result = _fold_result(arm_out, fold)
        rows.extend(result["calls"])
    return rows


def test_fresh_workers_drive_the_product_flag_and_persist_history(tmp_path):
    out = tmp_path / "out"
    fixture = out / "fixtures" / "pure_reread"
    P.build_fixture("pure_reread", fixture)
    spec = P.scenario_spec("pure_reread")
    results = {}
    for flag in P.FLAGS:
        arm_out = out / "arms" / f"pure_reread-{flag}"
        home = out / "homes" / f"pure_reread-{flag}"
        for fold in range(1, P.FOLDS + 1):
            P.materialize_fold(fixture / "repo", fixture, spec, fold)
            completed = _worker(out, fixture, arm_out, home, flag, fold,
                                out / "scratch" / f"{flag}-{fold}")
            assert completed.returncode == 0, completed.stderr
            result = _fold_result(arm_out, fold)
            assert result["status"] == "completed"
            assert result["response_provenance"] == "simulated-offline-test-not-model-evidence"
            assert "error" not in (result["ledger"].get("code_memory") or {})
        results[flag] = arm_out

    off_calls = _paid_calls(results["off"])
    on_calls = _paid_calls(results["on"])
    assert [row["kind"] for row in off_calls] == ["shared", "shared", "shared"]
    assert [row["kind"] for row in on_calls] == ["shared", "native", "native"]
    assert all("shared_proposals" in _fold_result(results["off"], fold)["ledger"]["injection"]
               for fold in P.TICKS)
    assert all(P._public_call(row)["kind"] != "cm-solo" for row in off_calls + on_calls)

    first_off = json.loads((results["off"] / "folds" / "fold-2" / "runner-calls.json").read_text(
        encoding="utf-8"))[0]
    first_on = json.loads((results["on"] / "folds" / "fold-2" / "runner-calls.json").read_text(
        encoding="utf-8"))[0]
    assert first_off["prompt"] == first_on["prompt"]
    assert first_off["prompt_sha256"] == first_on["prompt_sha256"]

    on_after = json.loads((results["on"] / "folds" / "fold-8" / "after.json").read_text(
        encoding="utf-8"))
    state = on_after["code_memory"]["document"]
    assert state["novelty"]["history"]["declarations"]
    worker_instances = [_fold_result(results["on"], fold)["worker_instance"]
                        for fold in range(1, P.FOLDS + 1)]
    assert len(set(worker_instances)) == P.FOLDS


def test_resume_deadline_extension_is_explicit_and_caps_cannot_increase(tmp_path):
    out = tmp_path / "out"
    manifest = {"protocol": P.protocol(), "started_utc": P.utcnow()}
    args = P.build_parser().parse_args(["--out", str(out), "--resume"])
    P._validate_resume(args, manifest)

    extended = P.build_parser().parse_args([
        "--out", str(out), "--resume", "--deadline-seconds", "3600"])
    with pytest.raises(SystemExit, match="explicit-extension"):
        P._validate_resume(extended, manifest)
    extended = P.build_parser().parse_args([
        "--out", str(out), "--resume", "--extend-deadline", "--deadline-seconds", "3600"])
    P._validate_resume(extended, manifest)

    higher_budget = P.build_parser().parse_args([
        "--out", str(out), "--resume", "--budget-usd", "3"])
    with pytest.raises(SystemExit, match="cannot-increase-budget"):
        P._validate_resume(higher_budget, manifest)
    higher_calls = P.build_parser().parse_args([
        "--out", str(out), "--resume", "--max-calls", "19"])
    with pytest.raises(SystemExit, match="cannot-increase-call-cap"):
        P._validate_resume(higher_calls, manifest)


def test_prior_fold_attempt_is_archived_before_a_retry(tmp_path):
    fold = tmp_path / "fold-5"
    P.write_json(fold / "result.json", {"status": "error"})
    P.write_json(fold / "runner-calls.json", [{"call_index": 1}])

    assert P._archive_fold_attempt(fold) == 1
    assert not (fold / "result.json").exists()
    assert (fold / "result-attempt-1.json").exists()
    assert (fold / "runner-calls-attempt-1.json").exists()
    P.write_json(fold / "result.json", {"status": "completed"})
    assert P._archive_fold_attempt(fold) == 2
    assert (fold / "result-attempt-2.json").exists()


def test_unknown_cost_is_not_zero_and_attempted_calls_are_counted(tmp_path):
    arm = tmp_path / "arms" / "pure_reread-off"
    arm.mkdir(parents=True)
    (arm / "calls.jsonl").write_text(
        '{"call_index": 0, "status": "answered", "cost_usd": 0.0}\n'
        '{"call_index": 1, "status": "invalid-response"}\n'
        '{"call_index": 2, "status": "not-run-budget"}\n', encoding="utf-8")

    records = P._all_records(tmp_path)
    spent, known = P._spending(records)
    assert spent == 0.0
    assert known is False
    assert len(P._attempted(records)) == 2


def test_product_worker_metadata_and_command_are_explicit(tmp_path):
    out = tmp_path / "out"
    fixture = out / "fixtures" / "pure_reread"
    P.build_fixture("pure_reread", fixture)
    P.materialize_fold(fixture / "repo", fixture, P.scenario_spec("pure_reread"), 1)
    arm_out = out / "arms" / "pure_reread-off"
    completed = _worker(out, fixture, arm_out, out / "homes" / "pure_reread-off", "off", 1,
                        out / "scratch" / "product", ("--validation-mode", "product",
                                                     "--sidecall-prefix", "vibe"))
    assert completed.returncode == 0, completed.stderr
    result = _fold_result(arm_out, 1)
    assert result["validation_mode"] == "product"
    assert result["sidecall_prefix"] == "vibe"

    args = P.build_parser().parse_args(["--out", str(out), "--validation-mode", "product",
                                        "--sidecall-prefix", "vibe"])
    command = P._worker_command(args, scenario="pure_reread", flag="off", fold=2,
                                fixture=fixture, arm_out=arm_out, home=out / "home",
                                scratch=out / "scratch", offset=0, spent=0, remaining=10)
    assert command[command.index("--validation-mode") + 1] == "product"
    assert command[command.index("--sidecall-prefix") + 1] == "vibe"
    assert P.protocol(args)["validation_mode"] == "product"
    assert P.protocol(args)["sidecall_prefix"] == "vibe"


def test_real_responder_records_distinct_prompt_and_vibe_sent_hashes(tmp_path):
    responder = RealResponder("pure_reread", "off", tmp_path / "arm", tmp_path / "scratch",
                              deadline=10, budget_usd=2, started=0, prefix=P.SIDECALL_PREFIX)
    record, _workdir, _export = responder._base("prompt", 0)
    sent = (tmp_path / "arm" / "prompts" / "pure_reread-off-call-00.txt").read_text(
        encoding="utf-8")
    assert sent == P.SIDECALL_PREFIX + "prompt"
    assert record["prompt_sha256"] == P.sha_text("prompt")
    assert record["sent_prompt_sha256"] == P.sha_text(sent)
    assert record["sent_prompt_sha256"] != record["prompt_sha256"]


def test_resume_cannot_change_validation_mode_or_prefix(tmp_path):
    manifest = {"protocol": P.protocol(), "started_utc": P.utcnow()}
    args = P.build_parser().parse_args(["--out", str(tmp_path), "--resume",
                                        "--validation-mode", "product"])
    with pytest.raises(SystemExit, match="resume-setting-mismatch:validation_mode"):
        P._validate_resume(args, manifest)
    args = P.build_parser().parse_args(["--out", str(tmp_path), "--resume",
                                        "--sidecall-prefix", "vibe"])
    with pytest.raises(SystemExit, match="resume-setting-mismatch:sidecall_prefix"):
        P._validate_resume(args, manifest)


def test_non_finite_or_negative_cost_is_unknown_not_a_budget_credit():
    for cost in (float("nan"), float("inf"), -0.1):
        spent, known = P._spending([{"status": "answered", "cost_usd": cost}])
        assert spent == 0.0
        assert known is False


def test_arm_completion_does_not_launder_worker_errors():
    row = {"folds": [{"fold": fold, "status": "completed"} for fold in range(1, P.FOLDS + 1)]}
    assert P._arm_status(row) == "completed"
    row["folds"][4].update({"status": "completed-with-worker-error",
                            "worker_error": "RuntimeError: guard", "call_errors": []})
    assert P._completed_folds(row) == set(range(1, P.FOLDS + 1))
    assert P._arm_status(row) == "completed-with-errors"
