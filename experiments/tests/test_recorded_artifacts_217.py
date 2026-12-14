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
    root = audited(tmp_path, monkeypatch, {
        "calculator-1": [],
        "calculator-2": [shell("sed -n '9,12p' test_math.py", BETA)]},
        files={"calculator-2": ("test_math.py", SOURCE)}, cadence=3)
    first, second = [json.loads(p.read_text()) for p in sorted(root.rglob("cycle.json"))]
    assert second["attempts"][0]["units"][0]["category"] == "test"
    assert first["candidates"] is None
    assert second["presented"] and second["candidates"] == []
    assert first["attempts"][0]["charged"] == 0
