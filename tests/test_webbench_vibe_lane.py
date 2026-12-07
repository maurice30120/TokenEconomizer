"""Seam 1: the Vibe Web-Bench lane delivers a Knowledge, proven offline (#93, step 3).

The ordinary suite here checks the pilot's SCRIPTED decisions -- what the provider answers,
which ref the proposer cites, which call is meant to name nothing -- because those are what
would silently make an end-to-end "proof" vacuous. The pilot itself runs the real Vibe CLI
against that scripted provider and the real Web-Bench evaluator, so it is marked `local_vibe`
and skipped unless TE_LOCAL_VIBE=1: CI has neither the binary nor the checkout.
"""
import importlib.util
import json
import os
import subprocess
import sys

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
    assert steps[1][1]["command"] == "ls"                   # names nothing Knowledge covers
    assert steps[2][1]["path"] == "calc.js"                 # the proof stops verifying here
    assert steps[3][1]["command"] == "cat calc.js"          # a stale card must not follow it


def _call(reply):
    delta, reason = reply
    assert reason == "tool_calls", reply
    call = delta["tool_calls"][0]["function"]
    return call["name"], json.loads(call["arguments"])


def test_the_pilot_is_opt_in_and_never_runs_in_the_ordinary_suite():
    """It launches a real CLI and a real evaluator: CI does not have them, and must not try."""
    source = open(_DRIVER, encoding="utf-8").read()
    assert "TE_LOCAL_VIBE" in source
    assert os.path.basename(_DRIVER) == "webbench_vibe_local.py"


@pytest.mark.local_vibe
@pytest.mark.skipif(os.environ.get("TE_LOCAL_VIBE") != "1",
                    reason="local pilot: needs the real Vibe 3.2.1 CLI, a Web-Bench checkout "
                           "and Playwright; set TE_LOCAL_VIBE=1 to run it")
def test_the_web_bench_lane_learns_persists_and_injects_its_exact_text():
    """Read -> non-empty digest -> proposal -> admission -> state -> mention -> exact text."""
    done = subprocess.run([sys.executable, _DRIVER], capture_output=True, text=True,
                          timeout=3600, cwd=os.path.dirname(_DRIVER))
    assert done.returncode == 0, (done.stdout[-4000:], done.stderr[-4000:])
    report = json.loads(done.stdout.strip().splitlines()[-1])
    assert report["digest"]["after"]["reads"] > report["digest"]["before"]["reads"]
    assert report["admitted"] == 1 and report["proposals"] == 1
    card = report["knowledge"][0]
    assert card["state"] == "ACTIVE" and card["injection"] in card["claim"]
    delivery = report["injection"]
    assert delivery["text"] and delivery["text"] not in delivery["request_before"]
    assert delivery["text"] in delivery["request_after"]
    assert report["negatives"]["no_signal"]["cards"] == 0
    assert report["negatives"]["stale_proof"]["cards"] == 0
    assert report["attempts"]["task-1"]["verdicts"] == [False, True]
