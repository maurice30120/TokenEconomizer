"""The two launch modes against a scripted provider: no request on a refusal (#157).

`experiments/tests/test_launch_modes.py` proves the rules offline, on the deciders. This file
proves the thing a rule alone cannot: that a refusal happens **before a model call**, and that
a development run really runs -- answered by the scripted provider of
`experiments/docker/provider_server.py`, which appends every request it receives to a
host-visible `requests.jsonl` (design D2). That file, not a harness log, is the evidence.

Free by construction: the provider is the scripted one, the runner is a fake lane written into
`tmp_path`, and nothing here needs a key, a network or a paid token. It is meant to be run
under Docker, in the offline image:

    docker run --rm --network none --user 65534:65534 -v "$PWD:/repo:ro" -w /repo \\
        -e PYTHONPATH=/repo:/repo/experiments --entrypoint python \\
        te-148-offline-tests:latest -m pytest experiments/tests/test_launch_modes_provider.py

The three plan cases #157 names are pinned here too, through the module's own command line:
a plan otherwise complete with an infinite cap, one with an unreadable `analysis.frozen_at`
and no observation, and one with no estimate and no scope. Each must authorize nothing.
"""
import json
import os
import socket
import subprocess
import sys
import time

import pytest

EXPERIMENTS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO = os.path.dirname(EXPERIMENTS)
DRIVER = os.path.join(EXPERIMENTS, "scripts", "run_experiment.py")
PLANNER = os.path.join(EXPERIMENTS, "scripts", "sweep_plan.py")
AGGREGATE = os.path.join(EXPERIMENTS, "scripts", "aggregate.py")
PROVIDER = os.path.join(EXPERIMENTS, "docker", "provider_server.py")
KIT = os.path.join(REPO, "tests", "drivers")

for _path in (EXPERIMENTS, REPO):
    if _path not in sys.path:
        sys.path.insert(0, _path)


# ---- the scripted provider, on the loopback the container does have ---------------------

def _free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


@pytest.fixture()
def provider(tmp_path):
    """`docker/provider_server.py`, serving a one-line script until the test is over.

    Design D2's provider, unchanged: the same entry point the container run uses, pointed at
    a loopback address a `--network none` container still has. `requests.jsonl` is created
    empty by the server itself, so "no file" and "an empty file" mean the same thing here.
    """
    script = tmp_path / "script.py"
    script.write_text("def respond(request):\n"
                      "    return {'content': 'done'}, 'stop'\n", encoding="utf-8")
    requests = tmp_path / "requests.jsonl"
    ready = tmp_path / "ready.json"
    port = _free_port()
    process = subprocess.Popen(
        [sys.executable, PROVIDER, "--script", str(script), "--requests", str(requests),
         "--kit", KIT, "--host", "127.0.0.1", "--port", str(port), "--ready", str(ready)],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        deadline = time.time() + 30
        while time.time() < deadline and not ready.exists():
            if process.poll() is not None:
                break
            time.sleep(0.05)
        if not ready.exists():
            raise AssertionError("the scripted provider never bound its port: "
                                 + (process.stderr.read() if process.stderr else ""))
        yield {"url": f"http://127.0.0.1:{port}/v1", "requests": requests}
    finally:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()


def _sent(path):
    """How many requests reached the provider. An absent log is zero, not unknown."""
    if not os.path.exists(path):
        return 0
    with open(path, encoding="utf-8") as stream:
        return len([line for line in stream if line.strip()])


# ---- the fake lane: it makes ONE real request, and records that it was imported ----------

def _lane(tmp_path):
    marker = tmp_path / "imported"
    source = f'''
import json, os, urllib.request
from pathlib import Path

Path({str(marker)!r}).touch()


class Fake:
    retry = 1

    def __init__(self, agent=None):
        self.agent = agent or "claude"

    def optimizer_call(self, prompt, model="agent"):
        return "{{}}", 0.0

    def run_task(self, task, *, arm, injected, exclude_tools, run_dir_path,
                 code_memory_after_tool=None, **kw):
        os.makedirs(run_dir_path, exist_ok=True)
        payload = json.dumps({{"messages": [{{"role": "user", "content": "hello"}}]}})
        request = urllib.request.Request(
            os.environ["TE_SCRIPTED_PROVIDER"] + "/chat/completions",
            data=payload.encode(), headers={{"Content-Type": "application/json"}})
        with urllib.request.urlopen(request, timeout=20) as answer:
            answer.read()
        Path(os.path.join(run_dir_path, "transcript.jsonl")).write_text(
            json.dumps({{"type": "result", "resolved": True}}))
        return {{"resolved": True, "num_turns": 1, "tokens_total": 10}}, run_dir_path


def make_runner(agent=None):
    return Fake(agent)
'''
    path = tmp_path / "scripted_lane.py"
    path.write_text(source, encoding="utf-8")
    return "scripted_lane:make_runner", marker


def _tasks(tmp_path):
    path = tmp_path / "tasks.json"
    path.write_text(json.dumps([{"instance_id": "task-1", "problem_statement": "do it",
                                 "repo": "tokeneconomizer"}]), encoding="utf-8")
    return str(path)


def _unqualified_matrix(tmp_path, runner, configuration="historical-host"):
    """One row that DESCRIBES the scripted lane and attests nothing: #153's exact case.

    `qualified: false, proof_strength: none` is a legal row (a row that claims no proof owes
    no attestation), and it is what `unqualified-lane` refuses. A lane with no row at all is
    `no-qualification`, which no mode converts -- that is `test_a_refused_lane_...` above.
    """
    document = {"schema": 1, "rows": [{
        "lane": f"claude/{runner}/{configuration}", "agent": "claude", "runner": runner,
        "configuration": configuration, "qualified": False, "proof_strength": "none",
        "conversations": 1, "campaign": False, "tracker": "test fixture",
        "note": "TEST FIXTURE: no proof, deliberately -- it exists to be exercised in "
                "development mode and refused as a campaign.",
        "versions": {}, "hooks": [], "effective": {}, "series_identity": {},
        "proof": {"tickets": [], "attests": [], "documents": [], "does_not_attest": [],
                  "tests": []},
        "command": "", "prerequisites": {},
    }]}
    path = tmp_path / "matrix.json"
    path.write_text(json.dumps(document), encoding="utf-8")
    return str(path)


def _campaign_matrix(tmp_path, runner, configuration="historical-host"):
    """One ATTESTED campaign row for the scripted lane, pinned on this checkout.

    Exists so that the plan gate is visibly the one that refuses: the matrix has nothing left
    to say. It claims no proof of anything real, and the note says so.
    """
    from te_harness.docker_native.pins import load_pins
    from te_harness.docker_native.series import versions_of

    versions = versions_of(load_pins(os.path.join(EXPERIMENTS, "docker", "pins.json")))
    document = {"schema": 1, "rows": [{
        "lane": f"claude/{runner}/{configuration}", "agent": "claude", "runner": runner,
        "configuration": configuration, "qualified": True, "proof_strength": "session",
        "conversations": 1, "campaign": True, "tracker": "test fixture",
        "note": "TEST FIXTURE: attests nothing real; it exists to reach the plan gate.",
        "versions": versions, "hooks": [],
        "effective": {"conversations_per_task": 1},
        "series_identity": {"fields": ["arm", "seed"]},
        "proof": {"tickets": [157], "attests": ["a fixture, and only that"],
                  "documents": [], "does_not_attest": ["anything measured"], "tests": []},
        "command": "python3 -m pytest experiments/tests/test_launch_modes_provider.py",
        "prerequisites": {name: {"evidence": "test fixture"} for name in
                          ("docker", "volume", "hooks", "trace", "parity")}
        | {"plugin": {"absent": True, "evidence": "test fixture: no plugin on this lane"}},
    }]}
    path = tmp_path / "campaign_matrix.json"
    path.write_text(json.dumps(document), encoding="utf-8")
    return str(path)


def _driver(tmp_path, runner, provider_url, *extra, matrix=None):
    env = {k: v for k, v in os.environ.items() if k != "TE_QUALIFICATION"}
    env["PYTHONPATH"] = os.pathsep.join([str(tmp_path), EXPERIMENTS, REPO])
    env["TE_SCRIPTED_PROVIDER"] = provider_url
    env["HOME"] = env.get("HOME", "/tmp")
    if matrix:
        env["TE_QUALIFICATION"] = matrix
    return subprocess.run(
        [sys.executable, DRIVER, "--arm", "baseline", "--agent", "claude",
         "--repo", "tokeneconomizer", "--seed", "0", "--adapter", "webbench",
         "--tasks-file", _tasks(tmp_path), "--results-root", str(tmp_path / "results"),
         "--runner", runner, *extra],
        capture_output=True, text=True, timeout=600, env=env, cwd=EXPERIMENTS)


def _rows(root):
    found = []
    for base, _dirs, files in os.walk(root):
        if "row.json" in files:
            with open(os.path.join(base, "row.json"), encoding="utf-8") as stream:
                found.append((base, json.load(stream)))
    return found


# ---- the two halves of #157 -----------------------------------------------------------------

def test_a_refused_lane_reaches_no_provider_and_never_imports_its_runner(tmp_path, provider):
    """The refusal the ticket insists on: before a runner exists, so before any model call."""
    runner, marker = _lane(tmp_path)
    done = _driver(tmp_path, runner, provider["url"])
    assert done.returncode != 0
    assert "unqualified-lane" in done.stderr or "no-qualification" in done.stderr
    assert "development" in done.stderr, "the remedy is named, not implied"
    assert not marker.exists(), "the runner module must not even be imported"
    assert _sent(provider["requests"]) == 0, "a refused lane makes no model call at all"


def test_development_mode_runs_the_lane_against_the_scripted_provider_and_marks_it(
        tmp_path, provider):
    """The other half: it runs, the provider answers, and nothing claims a qualification."""
    runner, marker = _lane(tmp_path)
    done = _driver(tmp_path, runner, provider["url"], "--development",
                   matrix=_unqualified_matrix(tmp_path, runner))
    assert done.returncode == 0, done.stdout + done.stderr
    # The announcement, before the work, carrying the matrix's own reason.
    assert "!! [development]" in done.stderr
    assert "NOT qualified" in done.stderr
    assert "not a Docker qualification" in done.stderr

    assert marker.exists(), "the lane ran"
    assert _sent(provider["requests"]) >= 1, "the scripted provider answered the lane"

    rows = _rows(tmp_path / "results")
    assert rows, "a development run still files its rows"
    for path, row in rows:
        assert row["qualification"] == "development", path
        assert "--development" in path, f"{path} is not in a development arm directory"
    root = os.path.join(str(tmp_path / "results"), "baseline--development")
    marker_file = os.path.join(root, "tokeneconomizer_s0", "_development.json")
    assert os.path.isfile(marker_file), "the cell states what authorized it"
    with open(marker_file, encoding="utf-8") as stream:
        document = json.load(stream)
    assert document["campaign_qualified"] is False
    assert document["qualification"] == "development"
    assert document["code"] in ("unqualified-lane", "no-qualification", "no-campaign")

    # ... and it has no OFFICIAL index at all: the only arms in this tree are development
    # arms, so aggregate.py refuses to write one rather than publish them.
    env = {**os.environ, "PYTHONPATH": os.pathsep.join([EXPERIMENTS, REPO])}
    refused = subprocess.run([sys.executable, AGGREGATE, str(tmp_path / "results")],
                             capture_output=True, text=True, timeout=300, cwd=EXPERIMENTS,
                             env=env)
    assert refused.returncode != 0, refused.stdout
    assert "NOT in this index" in refused.stdout
    assert "not campaign-qualified" in refused.stdout

    # Asked for by name, they are written -- apart, and marked.
    apart = str(tmp_path / "development-index")
    written = subprocess.run([sys.executable, AGGREGATE, str(tmp_path / "results"),
                              "--include-development", "--out", apart],
                             capture_output=True, text=True, timeout=300, cwd=EXPERIMENTS,
                             env=env)
    assert written.returncode == 0, written.stdout + written.stderr
    with open(os.path.join(apart, "all_rows.csv"), encoding="utf-8") as stream:
        lines = [line for line in stream.read().splitlines() if line]
    header = lines[0].split(",")
    column = header.index("qualification")
    assert [line.split(",")[column] for line in lines[1:]] \
        == ["development"] * len(lines[1:]), lines


def test_the_driver_the_planner_and_the_launcher_refuse_the_same_campaign(tmp_path):
    """One vocabulary across the three entry points, asked about the same unqualified lane."""
    runner, _marker = _lane(tmp_path)
    env = {k: v for k, v in os.environ.items() if k != "TE_QUALIFICATION"}
    env["PYTHONPATH"] = os.pathsep.join([str(tmp_path), EXPERIMENTS, REPO])

    matrix = subprocess.run(
        [sys.executable, "-m", "te_bench.qualification", "--require", "--campaign",
         "--agent", "claude", "--runner", runner, "--configuration", "historical-host"],
        capture_output=True, text=True, timeout=300, cwd=EXPERIMENTS, env=env)
    assert matrix.returncode == 2

    planner = subprocess.run(
        [sys.executable, PLANNER, "--domain", "webbench", "--arms", "baseline",
         "--agent", "claude", "--runner", runner, "--format", "cells"],
        capture_output=True, text=True, timeout=300, cwd=EXPERIMENTS,
        env={**env, "PYTHONPATH": os.pathsep.join([EXPERIMENTS, REPO])})
    assert planner.returncode != 0, planner.stdout

    launcher = subprocess.run(
        ["bash", "-c",
         'set -uo pipefail; REPO_ROOT="$1"; PY="$2"; . "$1/experiments/scripts/launch/_env.sh"; '
         'te_check_qualification claude "$3" --campaign',
         "_", REPO, sys.executable, runner],
        capture_output=True, text=True, timeout=300,
        env={**env, "PYTHONPATH": os.pathsep.join([EXPERIMENTS, REPO])})
    assert launcher.returncode == 2, launcher.stdout + launcher.stderr

    for name, done in (("matrix", matrix), ("planner", planner), ("launcher", launcher)):
        loud = done.stdout + done.stderr
        assert "no-qualification" in loud, name
        assert "development" in loud.lower(), f"{name} does not name the other mode"


# ---- the three plan cases #157 names, through the module's own command line ---------------

def _plan_document(plugin_version):
    """A complete plan that would be approved, so each case below moves exactly one fact."""
    arms = ("baseline", "inject-only", "code-memory-only", "code-memory-microskills")
    return {
        "schema": 1,
        "_status": "approved",
        "pilot": {"repository": "example/project"},
        "effective": {"provider": "example-provider", "model": "example-model-1"},
        "versions": {"plugin": plugin_version, "cli": "0.0.2", "model": "example-model-1",
                     "provider_revision": "rev-7", "image_digests": ["sha256:" + "a" * 64]},
        "parameters": {"generation": {"temperature": 0.0}, "attempt": {"max_attempts": 1}},
        "analysis": {"resolution_margin": 0.02, "avoided_work_gain": 0.10,
                     "method": "paired per task and seed", "frozen_at": "2026-12-11"},
        "observations": {"first_at": None},
        "estimate": {"task_runs": 277, "usd": 94.18},
        "scope": {"arms": list(arms), "seeds": [0], "conversations_per_task": 1,
                  "order": [{"arm": arm, "repository": "example/project", "seed": 0}
                            for arm in arms]},
        "cap": {"amount_usd": 120.0},
        "stop": {"conditions": ["stop at the cap"]},
        "resume": {"condition": "resume only if the plugin 0.0.2 is the frozen one"},
        "reference_control": {"description": "the existing digest and prompt, byte-identical",
                              "digest_unchanged": True, "prompt_unchanged": True},
    }


def _run_plan(tmp_path, raw, name="plan.json"):
    path = tmp_path / name
    path.write_text(raw, encoding="utf-8")
    return subprocess.run([sys.executable, "-m", "te_harness.campaign_plan", str(path)],
                          capture_output=True, text=True, timeout=300, cwd=EXPERIMENTS,
                          env={**os.environ, "PYTHONPATH": os.pathsep.join([EXPERIMENTS,
                                                                            REPO])})


def test_the_plan_cases_the_ticket_names_all_authorize_nothing(tmp_path):
    from te_harness import campaign_plan

    complete = _plan_document(campaign_plan.plugin_version())
    assert _run_plan(tmp_path, json.dumps(complete)).returncode == 0

    # (1) `cap.amount_usd = json.loads("1e309")` -- an infinite cap on an otherwise complete
    # plan was approved before this ticket.
    infinite = json.dumps(complete).replace('"amount_usd": 120.0', '"amount_usd": 1e309')
    done = _run_plan(tmp_path, infinite, "infinite.json")
    assert done.returncode == 1, done.stdout + done.stderr
    assert "bad-cap" in done.stdout + done.stderr

    # (2) `analysis.frozen_at = "date invalide"`, with no observation at all: the freeze
    # cannot be shown to precede anything, and an unreadable date is not a freeze.
    unreadable = _plan_document(campaign_plan.plugin_version())
    unreadable["analysis"]["frozen_at"] = "date invalide"
    done = _run_plan(tmp_path, json.dumps(unreadable), "unreadable.json")
    assert done.returncode == 1, done.stdout + done.stderr
    assert "threshold-freeze-unreadable" in done.stdout + done.stderr
    assert "threshold-recorded-after-observations" not in done.stdout + done.stderr, \
        "an unreadable date is reported under its own code, not as an ordering failure"

    # (3) the plan of #151 as it was: complete but with neither an estimate nor a scope.
    bare = _plan_document(campaign_plan.plugin_version())
    del bare["estimate"], bare["scope"]
    done = _run_plan(tmp_path, json.dumps(bare), "bare.json")
    assert done.returncode == 1, done.stdout + done.stderr
    assert "estimate" in done.stdout and "scope" in done.stdout


def test_the_committed_skeleton_authorizes_no_campaign_under_the_scripted_provider(
        tmp_path, provider):
    """The real driver, the committed plan: it stops before the provider sees anything."""
    runner, marker = _lane(tmp_path)
    plan = os.path.join(REPO, "docs", "benchmark", "campaign-plan-151", "plan.json")
    done = _driver(tmp_path, runner, provider["url"], "--campaign-plan", plan,
                   matrix=_campaign_matrix(tmp_path, runner))
    assert done.returncode != 0
    loud = done.stdout + done.stderr
    assert "plan-refused" in loud or "plan-incomplete" in loud, loud
    assert not marker.exists()
    assert _sent(provider["requests"]) == 0
