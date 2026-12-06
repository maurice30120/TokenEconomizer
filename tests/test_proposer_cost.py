"""The micro-skills proposer is charged for its call even when its CLI reports no usage.

Every paid side call is charged to the ledger as overhead. The loop guard's judge and redirect
writer charge the usage their runner recovered, else an estimate (`pricing.
runner_effective_or_approx`: the prompt at 1x, the reply at 5x). The proposer charged only
recovered usage, so a call whose CLI reported none (Cursor's never does; others when the usage
block is missing) cost the ledger nothing."""
import json

from fixtures import write_claude_transcript
from tokeneconomizer import pricing
from tokeneconomizer.loopguard import judge
from tokeneconomizer.microskills import GENERIC
from tokeneconomizer.microskills import distiller as dist

import pytest

REPLY = '{"extractors": [], "facts": []}'


def _distiller(tmp_path, monkeypatch, runner):
    monkeypatch.setattr(dist, "PROPOSE_EVERY", 1)
    return dist.Distiller.load("acme/tool", str(tmp_path / "state"), runner=runner,
                               vocab=GENERIC)


def _session(tmp_path, n):
    return write_claude_transcript(str(tmp_path / f"s{n}.jsonl"), [
        ("Bash", {"command": "make build"}, "built"),
        ("Bash", {"command": "make test"}, "ok  ./... 0.01s")])


def _propose_once(tmp_path, monkeypatch, usage):
    prompts = []

    def runner(prompt, model):
        prompts.append(prompt)
        return REPLY, usage
    d = _distiller(tmp_path, monkeypatch, runner)
    d.update(_session(tmp_path, 0), iid="s0")
    assert len(prompts) == 1
    return d, prompts[0]


def test_a_call_with_no_usage_is_charged_the_estimate(tmp_path, monkeypatch):
    d, prompt = _propose_once(tmp_path, monkeypatch, None)
    want = pricing.approx_tokens(prompt) + 5 * pricing.approx_tokens(REPLY)
    assert d.opt_tokens == want > 0


def test_it_is_the_estimate_the_judge_charges_for_the_same_call(tmp_path, monkeypatch):
    d, prompt = _propose_once(tmp_path, monkeypatch, None)

    def runner(p, m):
        return REPLY, None
    assert d.opt_tokens == pricing.runner_effective_or_approx(runner, prompt, REPLY, None)
    v = judge.llm_stuck_judge("turns=30 repeated_identical_failures=4", runner)
    assert v["_tokens"] == pricing.runner_effective_or_approx(
        runner, judge.STUCK_JUDGE_SYSTEM + "\n\nRecent process digest:\n"
        "turns=30 repeated_identical_failures=4\n\nReturn the JSON verdict:", REPLY, None)


def test_recovered_usage_is_charged_as_before(tmp_path, monkeypatch):
    assert _propose_once(tmp_path, monkeypatch, 321.5)[0].opt_tokens == 321.5
    assert _propose_once(tmp_path / "local", monkeypatch, 0)[0].opt_tokens == 0   # on-device


def test_a_failed_call_is_still_not_charged(tmp_path, monkeypatch):
    def runner(prompt, model):
        raise RuntimeError("no reply")
    d = _distiller(tmp_path, monkeypatch, runner)
    d.update(_session(tmp_path, 0), iid="s0")
    assert d.opt_tokens == 0


def _propose_via_launcher(tmp_path, monkeypatch, with_session):
    """One propose tick whose runner is the real `vibe_call`, with its subprocess faked: the
    nested `vibe -p` either leaves its own session (native usage) or reports nothing."""
    import subprocess
    from pathlib import Path
    from tokeneconomizer.plugin import sidecall
    monkeypatch.setattr(sidecall, "program", lambda cli: [cli])
    monkeypatch.setenv("VIBE_HOME", str(tmp_path / "vibe"))
    unified = tmp_path / "vibe" / "logs" / "session" / "unified"
    unified.mkdir(parents=True)
    fixture = Path(__file__).parent / "fixtures" / "vibe-unified"

    def fake_run(cmd, **kw):
        if with_session:
            session = unified / "side1"
            (session / "journal").mkdir(parents=True)
            (session / "meta.json").write_text(json.dumps({"origin_directory": kw["cwd"]}))
            (session / "listing-summary.json").write_text(json.dumps(
                {"entry": {"session": {"tokenUsage":
                                       json.loads((fixture / "usage.json").read_text())}}}))
            (session / "journal" / "0001.jsonl").write_text(
                (fixture / "usage-journal.json").read_text())
        return subprocess.CompletedProcess(cmd, 0, stdout=REPLY, stderr="")

    monkeypatch.setattr(sidecall.subprocess, "run", fake_run)
    prompts = []
    runner = sidecall.vibe_call
    d = _distiller(tmp_path, monkeypatch, runner)
    inner = d.runner

    def capture(prompt, model):
        prompts.append(prompt)
        return inner(prompt, model)
    d.runner = capture
    d.update(_session(tmp_path, 0), iid="s0")
    assert len(prompts) == 1
    return d, prompts[0]


@pytest.mark.real_sidecalls
def test_a_vibe_side_call_with_no_reported_usage_is_charged_the_estimate(tmp_path, monkeypatch):
    d, prompt = _propose_via_launcher(tmp_path, monkeypatch, with_session=False)
    want = pricing.approx_tokens(prompt) + 5 * pricing.approx_tokens(REPLY)
    assert d.opt_tokens == want > 0


@pytest.mark.real_sidecalls
def test_a_vibe_side_call_is_charged_the_usage_its_own_session_reports(tmp_path, monkeypatch):
    d, prompt = _propose_via_launcher(tmp_path, monkeypatch, with_session=True)
    estimate = pricing.approx_tokens(prompt) + 5 * pricing.approx_tokens(REPLY)
    assert d.opt_tokens > 0 and d.opt_tokens != estimate


@pytest.mark.real_sidecalls
def test_vibe_side_call_does_not_charge_a_concurrent_unrelated_session(tmp_path, monkeypatch):
    import subprocess
    from tokeneconomizer.plugin import sidecall
    from tokeneconomizer.trace import vibe

    monkeypatch.setattr(sidecall, "program", lambda cli: [cli])
    monkeypatch.setenv("VIBE_HOME", str(tmp_path / "vibe"))
    unified = tmp_path / "vibe" / "logs" / "session" / "unified"
    unified.mkdir(parents=True)

    def fake_run(cmd, **kw):
        other = unified / "concurrent"
        other.mkdir()
        (other / "meta.json").write_text(json.dumps({"origin_directory": str(tmp_path / "main")}))
        return subprocess.CompletedProcess(cmd, 0, stdout=REPLY, stderr="")

    monkeypatch.setattr(sidecall.subprocess, "run", fake_run)
    usage_reads = []
    monkeypatch.setattr(vibe, "usage", lambda p: usage_reads.append(p) or {
        "input_tokens": 900000, "output_tokens": 900})
    text, eff = sidecall.vibe_call("propose facts")
    assert text == REPLY
    assert eff is None and not usage_reads
