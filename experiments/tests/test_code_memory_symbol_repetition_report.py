"""Tests for the sanitized symbol-repetition report driver; offline only."""
import hashlib
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import code_memory_symbol_repetition as S
import code_memory_symbol_repetition_report as R
import code_memory_symbol_repetition_scenarios as X


def test_driver_writes_rereads_and_refuses_to_overwrite(tmp_path):
    output = tmp_path / "study"
    result = R.run_study(
        output, scenario_names=("pure_reread", "qualified_collision"), include_authorized=False)

    synthetic_path = output / "synthetic" / "report.json"
    markdown_path = output / "report.md"
    synthetic = json.loads(synthetic_path.read_text(encoding="utf-8"))
    markdown = markdown_path.read_text(encoding="utf-8")
    assert [row["name"] for row in synthetic["scenarios"]] == [
        "pure_reread", "qualified_collision"]
    assert synthetic["scope"]["model_calls"] == 0
    assert synthetic["scope"]["network_calls"] == 0
    assert synthetic["real_model_artifact"]["model_symbol_repetition"] == "non mesurable"
    assert synthetic["conclusion"]["integration_decision"] == "defer"
    assert S.audit_report(synthetic)
    assert S.assert_sanitized(synthetic)
    assert result["json_reread_and_audited"] is True
    assert result["markdown_reread"] is True
    assert result["hashes"]["synthetic/report.json"] == \
        hashlib.sha256(synthetic_path.read_bytes()).hexdigest()
    assert result["hashes"]["report.md"] == hashlib.sha256(markdown_path.read_bytes()).hexdigest()
    assert "Avant (témoin)" in markdown
    assert "qualified_collision" in markdown
    assert "Aucune intégration produit" in markdown
    assert str(output) not in markdown
    assert "/var/folders/" not in markdown

    with pytest.raises(FileExistsError, match="refusing-to-overwrite"):
        R.run_study(output, scenario_names=("pure_reread",), include_authorized=False)


def test_authorized_report_is_separate_aggregated_and_hashed(tmp_path):
    run_root = R.DEFAULT_RUN
    if not run_root.is_dir():
        pytest.skip("authorized local corpus is unavailable")
    output = tmp_path / "study"
    result = R.run_study(
        output, run_root=run_root,
        scenario_names=("pure_reread", "qualified_collision"), include_authorized=True)

    authorized_path = output / "authorized-trace" / "report.json"
    authorized = json.loads(authorized_path.read_text(encoding="utf-8"))
    serialized = json.dumps(authorized, ensure_ascii=False)
    markdown = (output / "report.md").read_text(encoding="utf-8")
    scenario = authorized["scenarios"][0]
    assert result["authorized_sessions"] == 10
    assert authorized["trace_metadata"]["checkout_status_unchanged"] is True
    assert authorized["trace_metadata"]["final_root_mode"] == "attempt"
    assert authorized["trace_metadata"]["all_unresolved"] is True
    assert scenario["final_root_mode"] == "attempt"
    assert scenario["arms"]["witness"]["fold_checks"]["native_window_complete"] is True
    assert scenario["arms"]["witness"]["summary"]["repeated_unchanged"] == 3
    assert scenario["arms"]["novelty"]["summary"]["native_calls"] == 1
    assert scenario["arms"]["witness"]["ticks"][0]["visible_identity_sha256"]
    assert all(len(value) == 64 for value in
               scenario["arms"]["witness"]["ticks"][0]["visible_identity_sha256"])
    assert ".github/workflows" not in serialized
    assert "s1/0.0" not in serialized
    assert "native_window_iids" not in serialized
    assert "raw_response" not in serialized
    assert S.audit_report(authorized)
    assert S.assert_sanitized(authorized)
    assert "Replay de la trace locale autorisée" in markdown
    assert ".github/workflows" not in markdown
    assert result["hashes"]["authorized-trace/report.json"] == \
        hashlib.sha256(authorized_path.read_bytes()).hexdigest()
