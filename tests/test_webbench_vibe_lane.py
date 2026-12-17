"""Seam 1: the Vibe Web-Bench lane delivers a Code Memory, proven offline (#93, step 3).

The ordinary suite here checks the pilot's SCRIPTED decisions -- what the provider answers,
which ref the proposer cites, which call is meant to name nothing -- because those are what
would silently make an end-to-end "proof" vacuous. It also checks what the pilot READS BACK
from a run's artifacts: the digest the series started from, the product's card counter, and the
reconciliation of a row with its attempts' native exports and with the ledger's charge (#101).
Those are pure functions over files on disk, so a fixture stands a run in.

The pilot itself runs the real Vibe CLI against that scripted provider and the real Web-Bench
evaluator, so it is marked `local_vibe` and skipped unless TE_LOCAL_VIBE=1: CI has neither the
binary nor the checkout.
"""
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

_DRIVER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "drivers",
                       "webbench_vibe_local.py")


def _driver():
    spec = importlib.util.spec_from_file_location("webbench_vibe_local", _DRIVER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _request(prompt, *, results=(), tools=("file_system.bash", "file_system.read_file",
                                           "file_system.write_file")):
    messages = [{"role": "user", "content": prompt}]
    for n in range(results):
        messages.append({"role": "tool", "tool_call_id": f"call_{n + 1}", "content": "ok"})
    return {"messages": messages, "tools": [{"function": {"name": name}} for name in tools]}


def _answered(driver, prompt, *, results):
    """Run the scripted provider over a prompt with `results` tool messages already in it."""
    driver.REQUESTS.clear()
    driver.REQUESTS.append(_request(prompt, results=results))
    return driver.script(_request(prompt, results=results))


def test_the_init_turn_creates_the_stable_mechanism_before_the_page():
    driver = _driver()
    first = _answered(driver, driver.TASKS["init"], results=0)
    name, args = _call(first)
    assert name.endswith("write_file") and args["path"] == "calc.js"
    second = _answered(driver, driver.TASKS["init"], results=1)
    name, args = _call(second)
    assert name.endswith("write_file") and args["path"] == "index.html"
    assert "calc.js" in args["content"]


def test_a_failing_attempt_only_observes_so_the_retry_has_something_to_fold():
    """Attempt 1 answers no change: the evaluator grades it red, and the attempt still reads."""
    driver = _driver()
    driver.REQUESTS.clear()
    driver.REQUESTS.append(_request(driver.TASKS["task-1"], results=0))
    name, args = _call(driver.script(_request(driver.TASKS["task-1"], results=0)))
    assert name.endswith("read_file") and args["path"] == "calc.js"
    delta, reason = driver.script(_request(driver.TASKS["task-1"], results=1))
    assert reason == "stop" and not delta.get("tool_calls")


def test_the_retry_ships_the_task_with_the_card_slot_right_after_clear():
    driver = _driver()
    driver.REQUESTS.clear()
    driver.REQUESTS.append(_request(driver.TASKS["task-1"], results=0))
    driver.REQUESTS.append(_request(driver.TASKS["task-1"], results=0))
    _, args = _call(driver.script(_request(driver.TASKS["task-1"], results=1)))
    page = args["content"]
    assert args["path"] == "index.html"
    # Every Web-Bench task's spec locates its button as `button:text("Clear") + button:text(..)`.
    assert page.index("Clear") < page.index("√")


def test_the_proposer_cites_the_newest_session_whose_tree_is_still_held():
    """An older ref's workspace is already released, so citing it is refused as stale."""
    driver = _driver()
    prompt = (driver.PROPOSER + '\n{"sessions": [{"id": "task-2#attempt1/0", "units": '
              '[{"refs": ["task-2#attempt1/0.0"]}]}, {"id": "task-3#attempt1/0", "units": '
              '[{"refs": ["task-3#attempt1/0.0"]}]}]}')
    delta, reason = driver.script(_request(prompt, results=0))
    assert reason == "stop"
    payload = json.loads(delta["content"])
    facts = payload["facts"]
    assert len(facts) == 1 and facts[0]["sources"] == [{"ref": "task-3#attempt1/0.0"}]
    assert facts[0]["detector"] == {"kind": "proof"}
    # The claim stays inside the file the proof covers: naming another existing file is
    # refused as `uncovered-file`.
    assert "calc.js" in facts[0]["claim"] and "index.html" not in facts[0]["injection"]


def test_the_delivery_task_asks_for_the_card_then_invalidates_its_proof():
    """Read (the card is due), a call naming nothing, then a write that voids the proof."""
    driver = _driver()
    prompt = driver.TASKS["task-4"]
    steps = []
    for results in range(4):
        driver.REQUESTS.clear()
        for n in range(results):
            driver.REQUESTS.append(_request(prompt, results=n))
        driver.REQUESTS.append(_request(prompt, results=results))
        steps.append(_call(driver.script(_request(prompt, results=results))))
    assert steps[0][1] == {"path": "calc.js"} and steps[0][0].endswith("read_file")
    assert steps[1][1]["command"] == "ls"                   # names nothing Code Memory covers
    assert steps[2][1]["path"] == "calc.js"                 # the proof stops verifying here
    assert steps[3][1]["command"] == "cat calc.js"          # a stale card must not follow it


def _call(reply):
    delta, reason = reply
    assert reason == "tool_calls", reply
    call = delta["tool_calls"][0]["function"]
    return call["name"], json.loads(call["arguments"])


# ---- what the pilot reads back off a finished run -------------------------------------------
def _session(path, *, input_tokens, cached=0, output_tokens=0, writes=0):
    """One attempt's native Vibe session, in the shape `trace.vibe.usage` reads as complete:
    the listing summary's counters, reconciled with the journal's completion usage."""
    path = Path(path)
    (path / "journal").mkdir(parents=True, exist_ok=True)
    (path / "meta.json").write_text(json.dumps({"config": {"model_name": "fake"}}))
    (path / "listing-summary.json").write_text(json.dumps({"entry": {"session": {"tokenUsage": {
        "inputTokens": input_tokens, "cachedInputTokens": cached,
        "outputTokens": output_tokens, "totalTokens": input_tokens + output_tokens}}}}))
    usage = {"input_tokens": input_tokens, "cached_input_tokens": cached,
             "output_tokens": output_tokens, "cache_write_tokens": writes}
    rows = ({"type": "action_intent", "payload": {"kind": "completion", "action_id": "a1"}},
            {"type": "action_result", "payload": {"action_id": "a1", "result": {
                "type": "completion_succeeded", "result": {"usage": usage}}}})
    (path / "journal" / "0001.jsonl").write_text(
        "\n".join(json.dumps(row) for row in rows) + "\n")


def _row(run, **kw):
    """The row file a task leaves, with the counters and the run directory the pilot reads."""
    row = {"instance": "task-1", "run_dir": str(run), "webbench_attempts": 2,
           "input_tokens": 50, "output_tokens": 10, "cache_read_input_tokens": 0,
           "cache_creation_input_tokens": 0, "optimizer_tokens": 18.0}
    row.update(kw)
    return row


def _ledger(charge, task="task-1"):
    return {task: {"code_memory": {"ledger": {"per_task": {"proposer_tokens": charge}}}}}


def test_the_rows_tokens_are_the_sum_of_its_attempts_native_exports(tmp_path):
    """Two attempts, two exports: the row's counters are their sum, to the token."""
    driver = _driver()
    run = tmp_path / "run"
    _session(run / "vibe-export-attempt1-aaaa" / "session",
             input_tokens=20, output_tokens=4)
    _session(run / "vibe-export-attempt2-bbbb" / "session",
             input_tokens=30, output_tokens=6)
    facts = driver._reconcile({"task-1": _row(run)}, _ledger(18.0))
    assert (facts["missing_exports"], facts["token_gaps"], facts["proposer_gaps"]) == ([], [], [])
    assert facts["tokens"] == {"row": 60, "native": 60}       # (20 + 4) + (30 + 6)
    assert facts["tasks"]["task-1"]["exports"] == [1, 2]


def test_an_attempt_whose_export_is_missing_is_named(tmp_path):
    """A lost export is a lost attempt, not a task that spent nothing: name it."""
    driver = _driver()
    run = tmp_path / "run"
    _session(run / "vibe-export-attempt2-bbbb" / "session",
             input_tokens=30, output_tokens=6)
    facts = driver._reconcile({"task-1": _row(run)}, _ledger(18.0))
    assert any("task-1 attempt 1" in problem for problem in facts["missing_exports"]), facts
    assert any("input_tokens" in problem for problem in facts["token_gaps"]), facts


def test_a_single_unnative_token_breaks_the_reconciliation(tmp_path):
    """No tolerance: one token is a second charge or a lost attempt, never a rounding."""
    driver = _driver()
    run = tmp_path / "run"
    _session(run / "vibe-export-attempt1-aaaa" / "session",
             input_tokens=20, output_tokens=4)
    _session(run / "vibe-export-attempt2-bbbb" / "session",
             input_tokens=30, output_tokens=6)
    facts = driver._reconcile({"task-1": _row(run, output_tokens=11)}, _ledger(18.0))
    assert any("output_tokens=11" in problem for problem in facts["token_gaps"]), facts


def test_the_proposer_charge_is_read_from_the_ledger(tmp_path):
    """`optimizer_tokens` is the row's charge for the side call; the ledger records the same
    number, and the two must agree (the ledger rounds to a thousandth)."""
    driver = _driver()
    run = tmp_path / "run"
    _session(run / "vibe-export-attempt1-aaaa" / "session", input_tokens=20, output_tokens=4)
    _session(run / "vibe-export-attempt2-bbbb" / "session", input_tokens=30, output_tokens=6)
    ok = driver._reconcile({"task-1": _row(run)}, _ledger(18.0))
    assert ok["proposer_gaps"] == []
    assert ok["proposer"] == {"row": 18.0, "ledger": 18.0}
    wrong = driver._reconcile({"task-1": _row(run)}, _ledger(18.001))
    assert any("ledger charged" in problem for problem in wrong["proposer_gaps"]), wrong
    uncharged = driver._reconcile({"task-1": _row(run)}, {})
    assert any("no charge" in problem for problem in uncharged["proposer_gaps"]), uncharged


def test_the_digest_before_is_measured_from_the_state_the_pilot_found(tmp_path):
    """Not a literal zero: the pilot reads the digest of the state the series started from."""
    driver = _driver()
    arm = tmp_path / "calculator_s0"
    assert driver._digest_before(arm) == {"sessions": 0, "reads": 0, "files": 0}
    (arm / "code_memory_state").mkdir(parents=True)
    (arm / "code_memory_state" / "series.json").write_text(json.dumps({"digest": {"sessions": [
        {"id": "task-1#attempt1/0",
         "units": [{"path": "calc.js", "refs": ["task-1#attempt1/0.0", "task-1#attempt1/0.1"]}]}]}}))
    assert driver._digest_before(arm) == {"sessions": 1, "reads": 2, "files": 1}


def test_the_card_counter_is_read_once_and_per_task_beside_it():
    """`cards_injected` is a RUNNING TOTAL: read once, never summed, or a series bills twice."""
    driver = _driver()
    rows = {"init": {"code_memory": {"cards_injected": 1,
                                   "ledger": {"per_task": {"cards": 0}}}},
            "task-4": {"code_memory": {"cards_injected": 1,
                                     "ledger": {"per_task": {"cards": 1}}}}}
    assert driver._cards(rows) == {"injected": 1, "per_task": {"init": 0, "task-4": 1},
                                   "per_task_total": 1}


def test_the_pilot_accepts_stable_build_metadata_like_the_harness(monkeypatch, tmp_path):
    driver = _driver()
    binary = tmp_path / "vibe"
    binary.write_text("")
    index = tmp_path / "web" / "apps" / "eval" / "dist" / "index.js"
    index.parent.mkdir(parents=True)
    index.write_text("")
    monkeypatch.setenv("VIBE_BIN", str(binary))
    monkeypatch.setenv("TE_WEBBENCH_REPO", str(tmp_path / "web"))
    monkeypatch.setattr(
        driver.subprocess, "run",
        lambda *args, **kwargs: subprocess.CompletedProcess(
            args[0], 0, stdout="vibe 3.2.4 (build deadbeef)\n", stderr=""))
    assert driver._require()["version"] == "vibe 3.2.4 (build deadbeef)"


def test_the_pilot_is_opt_in_and_never_runs_in_the_ordinary_suite():
    """It launches a real CLI and a real evaluator: CI does not have them, and must not try."""
    source = open(_DRIVER, encoding="utf-8").read()
    assert "TE_LOCAL_VIBE" in source
    assert os.path.basename(_DRIVER) == "webbench_vibe_local.py"


@pytest.mark.local_vibe
@pytest.mark.skipif(os.environ.get("TE_LOCAL_VIBE") != "1",
                    reason="local pilot: needs the real latest-stable Vibe CLI, a Web-Bench checkout "
                           "and Playwright; set TE_LOCAL_VIBE=1 to run it")
def test_the_web_bench_lane_learns_persists_and_injects_its_exact_text():
    """Read -> non-empty digest -> proposal -> admission -> state -> mention -> exact text."""
    done = subprocess.run([sys.executable, _DRIVER], capture_output=True, text=True,
                          timeout=3600, cwd=os.path.dirname(_DRIVER))
    assert done.returncode == 0, (done.stdout[-4000:], done.stderr[-4000:])
    report = json.loads(done.stdout.strip().splitlines()[-1])
    assert report["digest"]["after"]["reads"] > report["digest"]["before"]["reads"]
    assert report["admitted"] == 1 and report["proposals"] == 1
    card = report["code_memory"][0]
    assert card["state"] == "ACTIVE" and card["injection"] in card["claim"]
    delivery = report["injection"]
    assert delivery["text"] and delivery["text"] not in delivery["request_before"]
    assert delivery["text"] in delivery["request_after"]
    assert report["negatives"]["no_signal"]["cards"] == 0
    assert report["negatives"]["stale_proof"]["cards"] == 0
    assert report["attempts"]["task-1"]["verdicts"] == [False, True]
