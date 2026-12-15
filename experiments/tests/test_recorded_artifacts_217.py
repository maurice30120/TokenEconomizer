"""Audit the recorded chain after the benchmark has discarded its capture store."""
import hashlib
import json
import uuid

from test_code_memory_chain_196 import BETA, SOURCE, recorded_series, replay, shell, wide_source


def audited(tmp_path, monkeypatch, calls=None, files=None, cadence=1):
    series, log = recorded_series(tmp_path, calls, files)
    manifest = tmp_path / "manifest.json"
    manifest.write_text('{"sha":"abc"}')
    root = tmp_path / "private"
    monkeypatch.setenv("TE_CODE_MEMORY_ARTIFACTS", str(root))
    monkeypatch.setenv("TE_CODE_MEMORY_MANIFEST", str(manifest))
    work = tmp_path / "work"
    replay.chain(series, replay.recorded_replies(log), str(work), propose_every=cadence)
    assert not list(work.rglob("index.json"))
    return root


def test_index_survives_purge_in_hook_order(tmp_path, monkeypatch):
    root = audited(tmp_path, monkeypatch, {
        "calculator-1": [shell("sed -n '1,2p' source.py", "another build\n"),
                         shell("sed -n '9,12p' source.py", BETA)]})
    index, = root.rglob("index.json")
    data = json.loads(index.read_text())
    row = json.loads(index.with_name("attempt.json").read_text())
    assert row["calls"] == ["c0", "c1"]
    assert row["root"].endswith("/tree")
    assert row["manifest_sha256"] == hashlib.sha256(b'{"sha":"abc"}').hexdigest()
    assert data["refusals"][0]["tool_use_id"] == "c0"
    assert data["captures"][0]["symbols"]["beta"]


def test_budget_and_window_are_separate_losses(tmp_path, monkeypatch):
    source, first, text = wide_source()
    calls = {f"calculator-{i}": [] for i in range(1, 10)}
    calls["calculator-1"] = [shell(f"sed -n '{first[name]},+321p' other.py", text[name])
                             for name in ("wide", "wider")]
    root = audited(tmp_path, monkeypatch, calls, {"calculator-1": ("other.py", source)}, 5)
    cycles = [json.loads(p.read_text()) for p in sorted(root.rglob("cycle.json"))]
    attempt, = cycles[0]["attempts"]
    kept, dropped = attempt["units"]
    assert kept["symbols"] == ["wide"] and kept["excluded"] is None
    assert kept["chars"] == attempt["charged"]
    assert dropped["symbols"] == ["wider"] and dropped["excluded"] == "budget-cap"
    assert cycles[0]["presented"] is None
    assert cycles[8]["window_exits"] == ["calculator-1#attempt1"]


def test_same_prompt_and_decisions_with_audit_and_delivery_link(tmp_path, monkeypatch):
    series, log = recorded_series(tmp_path)
    replies = replay.recorded_replies(log)
    reply = json.loads(replies["calculator-1"])
    reply["facts"].append(dict(reply["facts"][0], id="bad",
                               sources=[{"ref": "absent", "symbol": "beta"}]))
    replies["calculator-1"] = json.dumps(reply)
    # Card IDs appear in subsequent prompts. Hold the external UUID source constant.
    monkeypatch.setattr(uuid, "uuid4", lambda: uuid.UUID(int=42))
    runners = []
    recorded = replay.RecordedProposer

    def observe(answers):
        runners.append(recorded(answers))
        return runners[-1]

    monkeypatch.setattr(replay, "RecordedProposer", observe)
    monkeypatch.delenv("TE_CODE_MEMORY_ARTIFACTS", raising=False)
    baseline = replay.chain(series, replies, str(tmp_path / "work"))
    root = tmp_path / "audit"
    monkeypatch.setenv("TE_CODE_MEMORY_ARTIFACTS", str(root))
    result = replay.chain(series, replies, str(tmp_path / "work"))
    assert baseline == result
    assert runners[0].prompts == runners[1].prompts
    first, second = [json.loads(p.read_text()) for p in sorted(root.rglob("cycle.json"))]
    assert runners[1].prompts[0].endswith(first["presented"])
    assert "calculator-1#attempt1/0.0" in first["presented"]
    good, bad = first["candidates"]
    assert good["admitted"] and good["sources"][0]["category"] == "production"
    assert bad["reason"] and not bad["admitted"]
    assert bad["sources"][0]["category"] == "unknown"
    assert second["delivered"][0]["id"] == good["card"]


def test_no_tick_is_distinct_from_an_empty_batch(tmp_path, monkeypatch):
    """A cycle whose cadence did not fire is not the row of a tick that proposed an empty batch.
    The fixture reads production code: since #220 a read of test code is no observation at all, so
    a session that read only tests retains nothing and is never proposed on -- the case
    `tests/test_code_memory_test_code.py` pins on the product itself."""
    root = audited(tmp_path, monkeypatch, {
        "calculator-1": [],
        "calculator-2": [shell("sed -n '9,12p' math.py", BETA)]},
        files={"calculator-2": ("math.py", SOURCE)}, cadence=3)
    first, second = [json.loads(p.read_text()) for p in sorted(root.rglob("cycle.json"))]
    assert second["attempts"][0]["units"][0]["category"] == "production"
    assert first["candidates"] is None
    assert second["presented"] and second["candidates"] == []
    assert first["attempts"][0]["charged"] == 0


def test_both_replays_join_verified_indexes_after_purge(tmp_path, monkeypatch):
    from pathlib import Path
    import sys
    import pytest
    import replay_comment_budget as comments
    import replay_digest_variants as variants
    from tokeneconomizer.code_memory.paths import workspace_id
    from manifest_vibe_corpus import native_trace_fingerprint

    # The fixture reads production code, so the joined indexes still have an observation to
    # carry: since #220 a read of test code is excluded from the digest before retention, and an
    # artifact can no longer report one.
    series, log = recorded_series(tmp_path, {
        "calculator-1": [shell("sed -n '9,12p' math.py", BETA)]},
        {"calculator-1": ("math.py", SOURCE)})
    work = tmp_path / "work"
    attempt, = Path(series).iterdir()
    session, = replay.unified_sessions(str(attempt))
    transcript = Path(session)
    record = dict(id="calculator-1#attempt1", index=1, attested=True, root=dict(rel="tree"),
                  native_trace=dict(path=str(transcript.relative_to(tmp_path)),
                                    rel=str(transcript.relative_to(attempt)),
                                    **native_trace_fingerprint(session)))
    line = dict(instance="calculator-1", attempts=[record],
                source_path=str(attempt.relative_to(tmp_path) / "row.json"))
    cell = dict(cell="series", series=workspace_id(replay.REPO_SLUG, str(work)),
                code_memory_config=dict(propose_every=1))
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps(dict(runs=[dict(id="r", role="fixture",
                                                   cells=[cell], lines=[line])])))
    private = tmp_path / "private"
    monkeypatch.setenv("TE_CODE_MEMORY_ARTIFACTS", str(private))
    monkeypatch.setenv("TE_CODE_MEMORY_MANIFEST", str(manifest))
    replay.chain(series, replay.recorded_replies(log), str(work))
    assert not list(work.rglob("index.json"))
    archive, = private.iterdir()
    args = ["--manifest", str(manifest), "--artifacts", str(archive), "--out", str(work)]
    variants.main(args)
    monkeypatch.setattr(sys, "argv", ["comments", *args])
    comments.main()
    window = json.loads((work / "comment_windows.json").read_text())
    assert window["cycles"][0]["current"]["kept"]["refs"] == 1
    report = json.loads((work / "report.json").read_text())
    assert report["cycles"][0]["consolidated"]["symbols"] == 1
    cycle, = report["saturation"]["A"]["cycles"]
    assert cycle["pool"]["test_symbols"] == cycle["render"]["test_symbols"] == 0
    assert json.loads(next(archive.rglob("cycle.json")).read_text())[
        "attempts"][0]["units"][0]["category"] == "production"
    index, = archive.rglob("index.json")
    index.write_bytes(index.read_bytes() + b" ")
    with pytest.raises(ValueError, match="index"):
        comments.main()
    manifest.write_bytes(manifest.read_bytes() + b" ")
    with pytest.raises(ValueError, match="manifest"):
        variants.main(args)


def test_deferred_shared_tick_preserves_prompt_and_both_verdicts(tmp_path, monkeypatch):
    from bench_series import code_memory_candidate, native_candidate, run_series

    reply = json.dumps({"extractors": [], "facts": [
        native_candidate(["calculator-1", "calculator-2"]),
        code_memory_candidate("calculator-1/0.0"),
        dict(code_memory_candidate("absent"), id="bad")]})
    monkeypatch.delenv("TE_CODE_MEMORY_ARTIFACTS", raising=False)
    _, baseline, original, _ = run_series(tmp_path, "code-memory-microskills", [reply])
    private = tmp_path / "private"
    monkeypatch.setenv("TE_CODE_MEMORY_ARTIFACTS", str(private))
    _, observed, rows, _ = run_series(tmp_path, "code-memory-microskills", [reply])
    assert observed.calls == baseline.calls
    prompt, = observed.calls
    shared = rows[-1]["srow"]["shared_proposer"]
    assert shared == original[-1]["srow"]["shared_proposer"]
    assert shared["counts"]["native"]["admitted"] == 1
    assert shared["counts"]["code_memory"]["admitted"] == 1
    cycle, = private.rglob("cycle.json")
    tick = json.loads(cycle.read_text())
    assert tick["task"] == "calculator-4"
    assert tick["presented"] in prompt
    good, bad = tick["candidates"]
    assert good["admitted"] and good["sources"][0]["ref"] == "calculator-1/0.0"
    assert not bad["admitted"] and bad["reason"]
