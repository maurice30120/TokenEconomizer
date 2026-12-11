"""The two launch modes inside the Docker perimeter: a refusal spends nothing (#157).

#153 asks for a development mode that exercises a combination nobody has qualified yet, and for
a campaign that refuses it. `experiments/tests/test_launch_modes.py` proves the rules on the
deciders; this is the perimeter's copy, run from `docker/tests/`, where a missing prerequisite is
a failure and nothing runs without `TE_DOCKER_NATIVE=1` (`conftest.py`).

No image is built and no container is started here, deliberately: what this file needs from the
perimeter is its gate, not a container. The evidence it reads is the scripted provider's own
`requests.jsonl` -- the file `docker/provider_server.py` appends EVERY request to (design D2) --
so "before the first model call" is measured on the wire rather than asserted: a refused lane
sends nothing, a development run sends one request, and both are marked for what they are.

Free by construction: the scripted provider, a fake lane written into `tmp_path`, no key, no
network, no paid token.
"""
import importlib.util
import json
import os
import subprocess
import sys
import threading
from http.server import ThreadingHTTPServer

import pytest

pytestmark = pytest.mark.docker_native

TESTS = os.path.dirname(os.path.abspath(__file__))
DOCKER = os.path.dirname(TESTS)
EXPERIMENTS = os.path.dirname(DOCKER)
REPO = os.path.dirname(EXPERIMENTS)
DRIVER = os.path.join(EXPERIMENTS, "scripts", "run_experiment.py")
PLANNER = os.path.join(EXPERIMENTS, "scripts", "sweep_plan.py")
SHELL = os.path.join(EXPERIMENTS, "scripts", "launch", "_env.sh")
PROVIDER = os.path.join(DOCKER, "provider_server.py")
KIT = os.path.join(REPO, "tests", "drivers")


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


SERVER = _load("te_provider_server", PROVIDER)


@pytest.fixture()
def provider(tmp_path):
    """`docker/provider_server.py`'s own handler, on the loopback this perimeter does have.

    The module a container runs, reused rather than re-implemented: `make_handler` is its own,
    so the streamed chunks, the finish reasons and the usage are the container's, and the
    `requests.jsonl` it appends to is the same evidence (design D2). Loopback is the address a
    `--network none` container keeps instead of a per-run network.
    """
    script = tmp_path / "script.py"
    script.write_text("def respond(request):\n"
                      "    return {'content': 'done'}, 'stop'\n", encoding="utf-8")
    requests = tmp_path / "requests.jsonl"
    requests.write_text("", encoding="utf-8")
    handler = SERVER.make_handler(
        SERVER.load_module(os.path.join(KIT, "vibe_local.py"), "vibe_local"),
        SERVER.load_module(str(script), "te_provider_script"), str(requests))
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        yield {"url": "http://127.0.0.1:%d/v1" % httpd.server_address[1], "requests": requests}
    finally:
        httpd.shutdown()
        httpd.server_close()


LANE = '''
import os, urllib.request
from pathlib import Path

HERE = Path(__file__).parent
(HERE / "imported").touch()


class Fake:
    def run_task(self, task, *, run_dir_path, **kw):
        os.makedirs(run_dir_path, exist_ok=True)
        request = urllib.request.Request(
            os.environ["TE_SCRIPTED_PROVIDER"] + "/chat/completions", data=b'{"messages": []}',
            headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=20) as answer:
            answer.read()
        Path(run_dir_path, "transcript.jsonl").write_text('{"type": "result"}')
        return {"resolved": True}, run_dir_path


def make_runner(agent=None):
    return Fake()
'''


def _lane(tmp_path):
    """A fake lane: it writes `imported` when imported, and makes ONE real provider request.

    The marker is the order proof. `load_runner` imports the factory only after both gates have
    answered, so a marker still absent says no runner was ever built -- the ticket's requirement,
    and not the weaker claim that the run stopped somewhere.
    """
    (tmp_path / "scripted_lane.py").write_text(LANE, encoding="utf-8")
    return "scripted_lane:make_runner", tmp_path / "imported"


def _sent(path):
    """How many requests reached the provider. An absent log is zero, not unknown."""
    with open(path, encoding="utf-8") as stream:
        return len([line for line in stream if line.strip()])


def _child(tmp_path, *argv, matrix=None, env=None, timeout=600):
    """One child process, on the fake lane's `PYTHONPATH` and the matrix under test.

    `TE_QUALIFICATION` is dropped rather than passed through: a matrix inherited from the caller
    would decide these tests, and they are about which document is read.
    """
    base = {k: v for k, v in os.environ.items() if k != "TE_QUALIFICATION"}
    base["PYTHONPATH"] = os.pathsep.join([str(tmp_path), EXPERIMENTS, REPO])
    base.setdefault("HOME", "/tmp")
    if matrix:
        base["TE_QUALIFICATION"] = matrix
    return subprocess.run(list(argv), capture_output=True, text=True, timeout=timeout,
                          cwd=EXPERIMENTS, env={**base, **(env or {})})


def _driver(tmp_path, runner, *extra, matrix=None, url=""):
    tasks = tmp_path / "tasks.json"
    tasks.write_text(json.dumps([{"instance_id": "task-1", "problem_statement": "do it",
                                  "repo": "tokeneconomizer"}]), encoding="utf-8")
    return _child(tmp_path, sys.executable, DRIVER, "--arm", "baseline", "--agent", "claude",
                  "--repo", "tokeneconomizer", "--seed", "0", "--adapter", "webbench",
                  "--tasks-file", str(tasks), "--results-root", str(tmp_path / "results"),
                  "--runner", runner, *extra, matrix=matrix,
                  env={"TE_SCRIPTED_PROVIDER": url})


def _launcher(tmp_path, function, *args, matrix=None):
    """`_env.sh` in a shell, exactly as a launcher calls it: no re-implementation in Python."""
    return _child(tmp_path, "bash", "-c", 'set -uo pipefail; PY="$1"; . "$2"; shift 2; '
                  f'{function} "$@"', "_", sys.executable, SHELL, *args, matrix=matrix,
                  env={"REPO_ROOT": REPO})


def _row_matrix(tmp_path, runner, qualified=False):
    """A one-row matrix for the fake lane, cloned from an attested row and re-keyed.

    `qualified=False` claims no proof at all: a legal row (a row claiming no proof owes no
    attestation), and the ONE refusal a development run converts. `qualified=True` attests a
    campaign, so the plan gate is visibly the one that refuses. The row is a fixture that
    attests nothing real, and its note says so.
    """
    from te_bench import qualification

    with open(qualification.MATRIX_PATH, encoding="utf-8") as stream:
        source = next(row for row in json.load(stream)["rows"]
                      if row["qualified"] and row["proof_strength"] == "session")
    row = json.loads(json.dumps(source))
    row.update(agent="claude", runner=runner, configuration="historical-host",
               lane=f"claude/{runner}/historical-host", qualified=qualified,
               campaign=qualified, proof_strength="session" if qualified else "none",
               note="TEST FIXTURE: attests nothing real; it exists to exercise a gate.")
    if not qualified:
        row.update(versions={}, hooks=[], effective={}, series_identity={}, proof={},
                   prerequisites={}, command="")
    path = tmp_path / "matrix.json"
    path.write_text(json.dumps({"schema": 1, "rows": [row]}), encoding="utf-8")
    return str(path)


def _walk(root, name):
    """Every file called `name` under `root`, with its directory: the cell layout decides."""
    return [(base, os.path.join(base, name))
            for base, _dirs, files in os.walk(str(root)) if name in files]


def test_a_lane_refused_as_a_campaign_reaches_no_provider_and_no_runner(tmp_path, provider):
    """The refusal the ticket insists on: before a runner exists, so before any model call."""
    runner, marker = _lane(tmp_path)
    done = _driver(tmp_path, runner, url=provider["url"])
    assert done.returncode != 0, done.stdout + done.stderr
    assert "no-qualification" in done.stderr, "the matrix's own code, not a launcher's prose"
    assert "development" in done.stderr.lower(), "the remedy is named, not implied"
    assert not marker.exists(), "the runner module must not even be imported"
    assert _sent(provider["requests"]) == 0, "a refused lane makes no model call at all"


def test_development_mode_runs_the_lane_and_marks_the_result_durably(tmp_path, provider):
    """The other half: it runs, the provider answers, and nothing claims a qualification."""
    runner, marker = _lane(tmp_path)
    done = _driver(tmp_path, runner, "--development", url=provider["url"],
                   matrix=_row_matrix(tmp_path, runner))
    assert done.returncode == 0, done.stdout + done.stderr
    assert "!! [development]" in done.stderr and "NOT qualified" in done.stderr
    assert "not a Docker qualification" in done.stderr
    assert marker.exists(), "the lane ran"
    assert _sent(provider["requests"]) >= 1, "the scripted provider answered it"

    rows = _walk(tmp_path / "results", "row.json")
    assert rows, "a development run still files its rows"
    for base, path in rows:
        with open(path, encoding="utf-8") as stream:
            assert json.load(stream)["qualification"] == "development", path
        assert "baseline--development" in base, f"{base} is not a development arm directory"
    cells = _walk(tmp_path / "results", "_development.json")
    assert cells, "the cell states what authorized it"
    with open(cells[0][1], encoding="utf-8") as stream:
        document = json.load(stream)
    assert document["campaign_qualified"] is False
    assert document["qualification"] == "development"
    assert document["code"] in ("unqualified-lane", "no-qualification", "no-campaign")


def _plan_code(text):
    """The plan refusal a caller printed, e.g. `plan-scope-mismatch`; '' when there is none."""
    for code in ("plan-refused", "plan-incomplete", "plan-malformed", "plan-scope-mismatch"):
        if code in text:
            return code
    return ""


def test_the_three_entry_points_reach_the_same_campaign_verdict(tmp_path):
    """One decider: a driver, a planner and a shell that answered differently would be a bug."""
    runner, marker = _lane(tmp_path)
    driver = _driver(tmp_path, runner)
    planner = _child(tmp_path, sys.executable, PLANNER, "--domain", "webbench", "--arms",
                     "baseline", "--agent", "claude", "--runner", runner, "--format", "cells")
    launcher = _launcher(tmp_path, "te_check_qualification", "claude", runner, "--campaign")
    assert driver.returncode != 0, driver.stdout
    assert planner.returncode != 0, planner.stdout
    assert launcher.returncode == 2, launcher.stdout + launcher.stderr
    for name, done in (("driver", driver), ("planner", planner), ("launcher", launcher)):
        assert "no-qualification" in done.stdout + done.stderr, name
    assert not marker.exists(), "no entry point built a runner to answer"


def test_an_unapproved_plan_stops_each_entry_point_before_a_runner(tmp_path):
    """The committed skeleton authorizes nothing: nothing is imported and nothing is spent."""
    runner, marker = _lane(tmp_path)
    matrix = _row_matrix(tmp_path, runner, qualified=True)
    skeleton = os.path.join(REPO, "docs", "benchmark", "campaign-plan-151", "plan.json")
    driver = _driver(tmp_path, runner, "--campaign-plan", skeleton, matrix=matrix)
    planner = _child(tmp_path, sys.executable, PLANNER, "--domain", "webbench", "--arms",
                     "baseline", "--agent", "claude", "--runner", runner, "--campaign-plan",
                     skeleton, "--format", "cells", matrix=matrix)
    launcher = _launcher(tmp_path, "te_check_campaign_plan", "--campaign", matrix=matrix)
    for name, done in (("driver", driver), ("planner", planner), ("launcher", launcher)):
        assert done.returncode != 0, name
        assert "authorizes nothing" in done.stdout + done.stderr, name
    # The two Python entry points file the SAME refusal. Which verdict the skeleton earns (a
    # refusal outranks a gap) is the controller's business; that both name it is this file's.
    assert _plan_code(driver.stderr) and _plan_code(driver.stderr) == _plan_code(planner.stderr), \
        (driver.stderr, planner.stderr)
    assert not marker.exists(), "an unapproved plan is refused before the factory is imported"


def _plan_document():
    """A complete plan, written out here rather than derived from `campaign_plan.FIELDS`.

    Derived from the schema it could never disagree with it, and the cases below would then be
    checked against themselves. Its scope is the pilot: the four arms, the first seed, one
    conversation per task.
    """
    from te_harness import campaign_plan

    arms = list(campaign_plan.FOUR_ARMS)
    return {
        "schema": 1, "_status": "approved",
        "pilot": {"repository": "example/project"},
        "effective": {"provider": "example-provider", "model": "example-model-1"},
        "versions": {"plugin": campaign_plan.plugin_version(), "cli": "0.0.2",
                     "model": "example-model-1", "provider_revision": "rev-7",
                     "image_digests": ["sha256:" + "a" * 64]},
        "parameters": {"generation": {"temperature": 0.0}, "attempt": {"max_attempts": 1}},
        "analysis": {"resolution_margin": 0.02, "avoided_work_gain": 0.10,
                     "method": "paired per task and seed", "frozen_at": "2026-12-11"},
        "observations": {"first_at": None},
        "estimate": {"task_runs": 277, "usd": 94.18},
        "scope": {"arms": arms, "seeds": [0], "conversations_per_task": 1,
                  "order": [{"arm": arm, "repository": "example/project", "seed": 0}
                            for arm in arms]},
        "cap": {"amount_usd": 120.0},
        "stop": {"conditions": ["stop at the cap"]},
        "resume": {"condition": "resume only if the plugin 0.0.2 is the frozen one"},
        "reference_control": {"description": "the existing digest and prompt, byte-identical",
                              "digest_unchanged": True, "prompt_unchanged": True},
    }


def _verdict(tmp_path, document):
    """The verdict of one plan document: what the launcher's exit code only relays."""
    from te_harness import campaign_plan

    path = tmp_path / "plan.json"
    path.write_text(json.dumps(document), encoding="utf-8")
    return campaign_plan.assess(campaign_plan.load(str(path)))


def _codes(verdict):
    return {finding.code for finding in verdict.findings}


def test_the_three_plan_cases_the_ticket_names_authorize_nothing(tmp_path):
    """Each moves one fact away from a plan that IS approved: the ticket's own reproductions."""
    from te_harness import campaign_plan as plan

    document = _plan_document()
    assert _verdict(tmp_path, document).verdict == plan.APPROVED

    # (1) `cap.amount_usd = json.loads("1e309")`: an infinite cap cannot stop anything, so it
    # authorizes nothing -- and it was `approved` before #157.
    infinite = json.loads(json.dumps(document).replace('"amount_usd": 120.0',
                                                       '"amount_usd": 1e309'))
    assert "bad-cap" in _codes(_verdict(tmp_path, infinite)), _verdict(tmp_path, infinite)

    # (2) `analysis.frozen_at = "date invalide"` with `observations.first_at` null: a date that
    # cannot be read is not a freeze, and "no observations yet" is not a licence. It is refused
    # for being unreadable, not for a comparison it never got to make.
    unreadable = {**document,
                  "analysis": {**document["analysis"], "frozen_at": "date invalide"}}
    assert unreadable["observations"]["first_at"] is None
    codes = _codes(_verdict(tmp_path, unreadable))
    assert "threshold-freeze-unreadable" in codes, codes
    assert "threshold-recorded-after-observations" not in codes, codes

    # (3) #151's own shape: complete, but with neither a consumption estimate nor a scope. A cap
    # is not an estimate, and it does not name what would be run.
    bare = {k: v for k, v in document.items() if k not in ("estimate", "scope")}
    rendered = plan.render(_verdict(tmp_path, bare))
    assert "estimate" in rendered and "scope" in rendered, rendered


def test_an_approved_plan_authorizes_only_the_scope_it_states(tmp_path):
    """`approved` alone is never enough: another pilot, arm or seed is another execution."""
    from te_harness import campaign_plan as plan

    runner, marker = _lane(tmp_path)
    approval = tmp_path / "approved.json"
    approval.write_text(json.dumps(_plan_document()), encoding="utf-8")
    assert plan.require(str(approval), arms=("baseline",), seeds=(0,),
                        repository="example/project").verdict == plan.APPROVED

    # The cell itself: it runs in `tokeneconomizer`, and the plan's pilot is `example/project`.
    driver = _driver(tmp_path, runner, "--campaign-plan", str(approval),
                     matrix=_row_matrix(tmp_path, runner, qualified=True))
    assert driver.returncode != 0, driver.stdout
    assert _plan_code(driver.stderr) == "plan-scope-mismatch", driver.stderr
    assert not marker.exists(), "a cell outside the scope builds no runner"

    # The other two axes the plan states, through the function the planner and the launcher call.
    for asked in ({"arms": ("trimech-web",)}, {"seeds": (1,)}):
        with pytest.raises(plan.PlanRefused) as refused:
            plan.require(str(approval), **asked)
        assert refused.value.code == "plan-scope-mismatch", (asked, refused.value)
