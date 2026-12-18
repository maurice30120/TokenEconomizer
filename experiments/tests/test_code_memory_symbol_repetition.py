"""Offline regression tests for the CM symbol-repetition study.

Scripted responses exercise prompt/citation/admission mechanics only. They are not evidence of
model behaviour, and these tests never contact a runner outside the process.
"""
import hashlib
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import code_memory_prevalidation as P
import code_memory_symbol_repetition as S
import code_memory_symbol_repetition_scenarios as X
from tokeneconomizer.code_memory.digest import Digest
from tokeneconomizer.code_memory.proof import resolve_symbol


def _tick(result, policy, fold):
    return next(row for row in result["arms"][policy]["ticks"] if row["fold"] == fold)


def _keys(rows):
    return {row["key"] for row in rows}


def test_same_body_in_a_new_path_is_not_a_pure_reread(tmp_path):
    result = X.run_scenario("qualified_collision", tmp_path)

    witness = _tick(result, "witness", 9)
    novelty = _tick(result, "novelty", 9)
    assert "b.py::read" in _keys(witness["visible"])
    assert "b.py::read" in _keys(witness["cited"])
    assert "b.py::read" in _keys(witness["admitted"])
    # The identity fold is path + qualified name + body fingerprint, so a declaration that only
    # SHARES ITS TEXT with one already presented stays a new discovery: novelty keeps it.
    assert "b.py::read" in _keys(novelty["visible"])
    assert "b.py::read" in _keys(novelty["cited"])
    assert "b.py::read" in _keys(novelty["admitted"])
    # The pure reread next to it is still suppressed: the fix widens identity, not repetition.
    assert "a.py::read" not in _keys(novelty["visible"])

    omitted = result["comparison"]["cycles"][1]["arms"]["novelty"]["omitted_vs_witness"]
    assert {row["symbol"]["key"] for row in omitted} == {"a.py::read"}
    row = omitted[0]
    assert "pure_reread" in row["symbol"]["context"]
    assert "new_or_contextual_omission" not in row["classifications"]


def test_repeated_set_weight_is_counted_separately_from_distinct_symbols(tmp_path):
    result = X.run_scenario("pure_reread", tmp_path)

    witness = _tick(result, "witness", 9)
    novelty = _tick(result, "novelty", 9)
    assert witness["counts"]["visible"] == 2
    assert witness["counts"]["visible_listings"] > witness["counts"]["visible"]
    assert witness["counts"]["visible_refs"] >= witness["counts"]["visible"]
    assert witness["counts"]["repeated_unchanged_listings"] == \
        witness["counts"]["visible_listings"]
    assert novelty["counts"]["visible"] == 0
    assert novelty["counts"]["visible_listings"] == 0
    assert novelty["counts"]["visible_refs"] == 0
    for fold in result["arms"]["witness"]["folds"]:
        assert fold["native_window_iids"][-1] == fold["iid"]
        assert fold["native_raw_sessions"] > 0


def test_fragment_projection_attributes_text_to_its_own_proof(tmp_path):
    result = X.run_scenario("fragment_projection", tmp_path)

    for policy in S.POLICIES:
        for tick in result["arms"][policy]["ticks"]:
            assert all(row["proof_sha256"] for row in tick["visible"])
            assert not tick["reintroduced_declarations"]
            assert not tick["reintroduced_mentions"]
            assert not tick["citation_unresolved"]
    novelty = _tick(result, "novelty", 9)
    assert novelty["ambiguous_mentions"] == []
    # The file was edited at fold 5: alpha comes back under its new identity, and beta -- whose
    # own body is unchanged -- comes back because its file changed around it. That is the
    # useful-context protection, not a repetition: an unchanged file reread stays suppressed.
    assert _keys(novelty["visible"]) == {"alpha.py::alpha", "alpha.py::beta"}
    beta = next(row for row in novelty["visible"] if row["key"] == "alpha.py::beta")
    assert "file_version_changed" in beta["context"]
    assert "pure_reread" not in beta["context"]
    alpha = next(row for row in novelty["visible"] if row["key"] == "alpha.py::alpha")
    assert alpha["proof_sha256"] != _tick(
        result, "witness", 4)["visible"][0]["proof_sha256"]


def test_partial_keep_alpha_removes_beta_from_proof_listing_and_text(tmp_path):
    sessions = X.make_sessions(
        tmp_path / "tree", {"alpha.py": X.TWO_SYMBOLS},
        [{"turns": [X.turn(X.read("alpha.py", offset=1, lines=2)),
                    X.turn(X.read("alpha.py", offset=5, lines=2))]}])
    session = sessions[0]
    root = str(session["root"])
    digest = Digest()
    digest.absorb(session["observed"])

    view, _report = P.prevalidated_view(
        digest, root, keep=lambda _unit, symbol: symbol == "alpha")
    prompt = S.CM_MARKER + P.render_prompt(view, "synthetic/repo")
    measured = S.measure_prompt(prompt, digest, root)

    assert {row["symbol"] for row in measured["occurrences"].values()} == {"alpha"}
    assert "def alpha" in prompt
    assert "def beta" not in prompt
    assert not measured["reintroduced_declarations"]
    assert not measured["mentions"]
    assert not measured["unresolved"]


@pytest.fixture(scope="module")
def synthetic_results(tmp_path_factory):
    root = tmp_path_factory.mktemp("symbol-repetition-suite")
    return {row["name"]: row for row in X.run_synthetic(root)}


def _identities(rows):
    return {(row["key"], row["proof_sha256"]) for row in rows}


def _omission(result, policy, fold, key):
    cycle = next(row for row in result["comparison"]["cycles"] if row["fold"] == fold)
    return next(row for row in cycle["arms"][policy]["omitted_vs_witness"]
                if row["symbol"]["key"] == key)


def test_all_scenarios_keep_fixed_cadence_identities_and_citation_seams(synthetic_results):
    expected = {name: [4, 9] for name in X.SCENARIOS}
    expected["legitimate_retry"] = [4, 9, 14, 19]
    assert set(synthetic_results) == set(X.SCENARIOS)
    for name, result in synthetic_results.items():
        for policy, arm in result["arms"].items():
            summary = arm["summary"]
            assert summary["tick_folds"] == expected[name], (name, policy)
            assert summary["runner_calls"] == summary["shared_calls"] + summary["native_calls"]
            assert summary["prompt_unresolved"] == 0, (name, policy)
            assert summary["reintroduced_declarations"] == 0
            if policy == "novelty":
                # The catalogue now renders as the product renders it, so a stock claim can still
                # name a symbol the selection suppressed, or name one ambiguously. That is
                # measured, not hidden: every such mention must come from the catalogue text and
                # from nowhere else -- no excerpt text reintroduces what selection withheld.
                for tick in arm["ticks"]:
                    for mention in tick["reintroduced_mentions"]:
                        assert mention["locations"] == ["cm_catalogue"], (name, tick["fold"])
                    for mention in tick["ambiguous_mentions"]:
                        assert mention["locations"] == ["cm_catalogue"], (name, tick["fold"])
            else:
                assert summary["ambiguous_mentions"] == 0, (name, policy)
                assert summary["reintroduced_mentions"] == 0
            for fold in arm["folds"]:
                assert fold["native_window_iids"][-1] == fold["iid"], (name, policy, fold)
                assert fold["native_raw_sessions"] > 0
                assert fold["cm_digest_sessions"] > 0
            for tick in arm["ticks"]:
                assert tick["runner_calls"] == len(tick["calls"])
                assert tick["runner_calls"] == tick["shared_calls"] + tick["native_calls"]
                assert not tick["prompt_unresolved"]
                assert not tick["citation_unresolved"]
                assert not tick["cited_outside_visible"]
                assert not tick["admitted_outside_visible"]
                for field in ("visible", "cited", "admitted"):
                    for row in tick[field]:
                        assert row["key"] == f'{row["path"]}::{row["symbol"]}'
                        assert len(row["proof_sha256"]) == 64
                        assert set(row["context"]) <= S.CONTEXT_FLAGS


def test_same_as_preserves_cm_digest_visibility_citations_and_call_cadence(synthetic_results):
    for name, result in synthetic_results.items():
        witness = result["arms"]["witness"]["ticks"]
        variant = result["arms"]["same_as"]["ticks"]
        assert len(witness) == len(variant)
        for base, other in zip(witness, variant):
            assert base["fold"] == other["fold"]
            assert [call["kind"] for call in base["calls"]] == [
                call["kind"] for call in other["calls"]]
            assert other["prompt_chars"] <= base["prompt_chars"]
            assert other["prompt_tokens_estimated"] <= base["prompt_tokens_estimated"]
            if not base["cm_participation"]:
                continue
            assert other["cm_participation"]
            assert other["cm_digest_sha256"] == base["cm_digest_sha256"], name
            assert _identities(other["visible"]) == _identities(base["visible"]), name
            assert _identities(other["cited"]) == _identities(base["cited"]), name


def test_novelty_separates_pure_reread_new_version_and_joint_dependency(synthetic_results):
    pure = synthetic_results["pure_reread"]
    repeated = _tick(pure, "witness", 9)
    suppressed = _tick(pure, "novelty", 9)
    assert _keys(repeated["repeated_unchanged"]) == _keys(repeated["visible"])
    assert repeated["counts"]["repeated_unchanged_listings"] == \
        repeated["counts"]["visible_listings"]
    assert suppressed["gate"]["outcome"] == "declined-no-source"
    assert [call["kind"] for call in suppressed["calls"]] == ["native"]
    assert not suppressed["visible"]

    version = synthetic_results["new_version"]
    old_alpha = next(row for row in _tick(version, "witness", 4)["visible"]
                     if row["key"] == "a.py::alpha")
    new_alpha = next(row for row in _tick(version, "witness", 9)["visible"]
                     if row["key"] == "a.py::alpha"
                     and row["proof_sha256"] != old_alpha["proof_sha256"])
    novelty_version = _tick(version, "novelty", 9)
    assert _identities(novelty_version["visible"]) == {
        (new_alpha["key"], new_alpha["proof_sha256"])}
    assert "new_version" in novelty_version["visible"][0]["context"]

    joint = synthetic_results["dependency_joint"]
    joint_novelty = _tick(joint, "novelty", 9)
    assert "a.py::alpha" in _keys(joint_novelty["visible"])
    assert "a.py::alpha" in _keys(joint_novelty["cited"])
    assert "a.py::alpha" in _keys(joint_novelty["admitted"])
    alpha = next(row for row in joint_novelty["visible"] if row["key"] == "a.py::alpha")
    assert "dependency_change" in alpha["context"]
    assert "common_study" in alpha["context"]


def test_novelty_exposes_useful_unchanged_masking_and_preserves_new_comment(synthetic_results):
    for name in ("dependency_isolated", "useful_unchanged"):
        result = synthetic_results[name]
        witness = _tick(result, "witness", 9)
        novelty = _tick(result, "novelty", 9)
        key = "a.py::alpha"
        assert key in _keys(witness["cited"])
        assert key in _keys(witness["admitted"])
        assert key not in _keys(novelty["visible"])
        omitted = _omission(result, "novelty", 9, key)
        assert "useful_unchanged_masked" in omitted["classifications"]

    comment = synthetic_results["new_comment"]
    tick = _tick(comment, "novelty", 9)
    assert "a.py::alpha" in _keys(tick["visible"])
    assert "a.py::alpha" in _keys(tick["cited"])
    assert "a.py::alpha" in _keys(tick["admitted"])
    assert "new_comment" in tick["visible"][0]["context"]


def test_retry_is_forced_once_then_suppressed_without_changing_ticks(synthetic_results):
    result = synthetic_results["legitimate_retry"]
    for policy in S.POLICIES:
        assert result["arms"][policy]["summary"]["tick_folds"] == [4, 9, 14, 19]
    failed = _tick(result, "novelty", 9)
    assert failed["gate"]["outcome"] == "error"
    assert any(event["kind"] == "retry-scheduled" for event in failed["retry_events"])
    retry = _tick(result, "novelty", 14)
    assert retry["gate"]["outcome"] == "usable"
    assert "retry_legitimate" in retry["visible"][0]["context"]
    assert any(event["kind"] in {"completed", "closed-empty"}
               for event in retry["retry_events"])
    last = _tick(result, "novelty", 19)
    assert last["gate"]["outcome"] == "declined-no-source"
    assert [call["kind"] for call in last["calls"]] == ["native"]


def test_report_roundtrip_recalculates_totals_and_rejects_raw_material(
        synthetic_results, tmp_path):
    report = {"scenarios": [synthetic_results["pure_reread"]]}
    path = tmp_path / "nested" / "report.json"
    digest = S.write_report(report, path)
    restored = json.loads(path.read_text(encoding="utf-8"))
    assert restored == report
    assert digest == hashlib.sha256(path.read_bytes()).hexdigest()
    assert S.audit_report(restored)
    assert S.assert_sanitized(restored)

    def keys(value):
        if isinstance(value, dict):
            for key, item in value.items():
                yield key
                yield from keys(item)
        elif isinstance(value, list):
            for item in value:
                yield from keys(item)
    assert not {"prompt", "raw_prompt", "raw_response"} & set(keys(restored))


def test_real_model_artifact_does_not_measure_cm_symbol_repetition():
    artifact = (Path(__file__).resolve().parents[1]
                / "context-cleanup-guarded" / "model-pilot" / "report.json")
    if not artifact.is_file():
        pytest.skip("preserved authorized real-model artifact is unavailable")
    analysis = X.analyze_real_model_artifact(artifact)
    assert analysis["artifact_sha256"] == \
        "48b8c26ebac84328890f548103a310fa433e702acf0575223a061508adbb55e7"
    assert analysis["model_symbol_repetition"] == "non mesurable"
    assert analysis["scripted_responses_used_for_model_conclusion"] is False
    assert all(arm["qualified_symbol_sources"] == 0 for arm in analysis["arms"].values())


def test_authorized_replay_is_read_only_and_mechanical():
    root = (Path(__file__).resolve().parents[1] / ".native-runs"
            / "te159-microskills-20261218-5346d3f")
    if not root.is_dir():
        pytest.skip("authorized local corpus is unavailable")
    scenario, metadata = X.run_authorized(root)
    assert metadata["checkout_status_unchanged"] is True
    assert metadata["sessions"] == 10
    assert metadata["original_provider"] == "scripted-loopback-not-a-real-model"
    witness = _tick(scenario, "witness", 9)
    novelty = _tick(scenario, "novelty", 9)
    assert witness["counts"]["repeated_unchanged"] == 3
    assert novelty["gate"]["outcome"] == "declined-no-source"
    assert [call["kind"] for call in novelty["calls"]] == ["native"]


def test_invalid_proof_remains_visible_and_is_flagged(tmp_path):
    root = tmp_path / "tree"
    root.mkdir()
    (root / "a.py").write_text(X.ALPHA_V1, encoding="utf-8")
    session = P.complete_session("s1", str(root), "a.py")
    session["units"][0]["origin"] = str(root)
    digest = Digest()
    digest.absorb(session)
    retained = digest.sessions[0]["units"][0]
    (root / "a.py").write_text(X.ALPHA_V2, encoding="utf-8")

    measured = S.measure_view(digest.view(), digest, str(root))
    row = next(row for row in measured["occurrences"].values()
               if row["symbol"] == "alpha")
    assert row["proof_verified"] is False
    assert row["proof_verified_current"] is False
    assert "invalid_proof" in row["context"]
    assert (row["key"], row["proof_sha256"]) in measured["text"]
    assert not any(item.get("reason") == "ambiguous-text-declaration"
                   for item in measured["unresolved"])

    tracker = S.ContextTracker()
    context, _records = tracker.evaluate([
        {"unit": retained, "session": digest.sessions[0], "root": str(root)}])
    instance = (row["key"], row["proof_sha256"])
    assert "invalid_proof" in context[instance]
    new_proof, reason = resolve_symbol(
        str(root), "a.py", (root / "a.py").read_bytes(), "alpha")
    assert reason is None
    assert new_proof["sha256"] != row["proof_sha256"]


def test_final_root_mode_is_explicit_and_changes_attempt_admission(tmp_path):
    product = X.run_scenario("new_version", tmp_path / "product", final_root_mode="product")
    attempt = X.run_scenario("new_version", tmp_path / "attempt", final_root_mode="attempt")
    old_alpha = next(row for row in _tick(product, "witness", 4)["visible"]
                     if row["key"] == "a.py::alpha")
    identity = (old_alpha["key"], old_alpha["proof_sha256"])

    product_tick = _tick(product, "witness", 9)
    attempt_tick = _tick(attempt, "witness", 9)
    assert identity in _identities(product_tick["admitted"])
    assert identity not in _identities(attempt_tick["admitted"])
    rejected = next(row for row in attempt_tick["rejected"]
                    if (row["key"], row["proof_sha256"]) == identity)
    assert "not-in-final-root" in rejected["reasons"]
    assert product["final_root_mode"] == "product"
    assert attempt["final_root_mode"] == "attempt"


def test_render_error_is_retryable_not_a_novelty_decline(tmp_path, monkeypatch):
    root = tmp_path / "tree"
    root.mkdir()
    (root / "a.py").write_text(X.ALPHA_V1, encoding="utf-8")
    session = P.complete_session("s1", str(root), "a.py")
    session["units"][0]["origin"] = str(root)
    cm = S.StudyCodeMemory("synthetic/repo")
    cm.digest = Digest()
    cm.digest.absorb(session)
    cm.workspace = str(root)
    shared = S.SharedProposer()
    shared.root = "offline-no-write"
    adapter = S.NoveltyAdapter(cm, "synthetic/repo", shared)
    shared.stage = adapter
    native = SimpleNamespace(runner=SimpleNamespace(calls=[]))

    def fail_render(_view, _repo, catalogue=()):
        raise RuntimeError("offline-render")

    monkeypatch.setattr(P, "render_prompt", fail_render)
    result = adapter.gate(native, str(root), 4)

    assert result is False
    assert adapter.last_gate["outcome"] == "error"
    assert "offline-render" in adapter.last_gate["error"]
    assert any(event["kind"] == "retry-scheduled"
               for event in adapter.last_gate["retry_events"])


def test_report_audit_rejects_empty_error_total_mismatch_and_absolute_paths(
        synthetic_results):
    with pytest.raises(S.StudyError, match="report-empty"):
        S.audit_report({"scenarios": []})
    with pytest.raises(S.StudyError, match="unsanitized-report-string"):
        S.assert_sanitized({"error": "/var/folders/private/temp"})

    report = {"scenarios": [synthetic_results["legitimate_retry"]]}
    S.audit_report(report)
    corrupted = json.loads(json.dumps(report))
    corrupted["scenarios"][0]["arms"]["novelty"]["summary"]["call_errors"] += 1
    with pytest.raises(S.StudyError, match="report-total"):
        S.audit_report(corrupted)


def test_experimental_comment_composition_matches_product_dedup(tmp_path):
    """The experimental view now assembles comments with the product's own dedup: one written
    comment is one entry with its occurrences and its provenance, so a digest difference between
    arms is attributable to symbol selection and not to comment composition."""
    sessions = X.make_sessions(
        tmp_path / "tree", {"a.py": X.ALPHA_V1},
        [{"turns": [X.turn(X.read("a.py", comment="same comment"))]},
         {"turns": [X.turn(X.read("a.py", comment="same comment"))]}])
    digest = Digest()
    for session in sessions:
        digest.absorb(session["observed"])
    root = str(sessions[-1]["root"])

    current = digest.view()
    experimental, _report = P.prevalidated_view(digest, root)

    assert current["excerpts"] == experimental["excerpts"]
    assert current["sessions"] == experimental["sessions"]
    assert current["counts"] == experimental["counts"]
    assert current["comments"] == experimental["comments"]
    assert len(experimental["comments"]) == 1
    assert experimental["comments"][0]["occurrences"] == 2
    assert len(experimental["comments"][0]["provenance"]) == 2


def test_run_arm_accepts_an_external_responder(tmp_path):
    """A validated real responder can drive the same folds; the default stays scripted."""
    spec = X.scenario_spec("pure_reread")
    sessions = X.make_sessions(tmp_path / "tree", spec["initial_files"], spec["folds"][:4])
    seen = []

    def external(prompt, index):
        seen.append((prompt, index))
        return S.EMPTY_RESPONSE

    result = S.run_arm(sessions, policy="witness", cadence=5, responder=external)

    assert len(seen) == 1
    assert result["runner"].calls[0]["raw_response"] == S.EMPTY_RESPONSE
    assert result["runner"].calls[0]["prompt"] == seen[0][0]
    assert S.arm_summary(result)["response_provenance"] == "external-responder"
