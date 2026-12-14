"""The Web-Bench lane in Docker (#146): the free proof, and the official evaluator in a container.

Docker-only, like #140's and #141's suites: never collected by `python -m pytest -q`, and run
through `experiments/scripts/launch/docker_native_smoke.sh`, which fails (never skips) when a
prerequisite is missing.

What is proven here, on a scripted provider and with no paid call:

* two real conversations of the lane, in two containers, one per task, each in a workspace
  bind-mounted at the path the harness attested;
* the real hooks firing -- the answer-key guard's own refusal line, written inside the agent
  container, and the plugin's `post_tool` read observation the fold matched to the journal;
* the fold (`folded.json`) and the save (the ledger row with usage) landing for each
  conversation;
* the LATER conversation's own model request carrying what the native path delivered -- once,
  with no second prefix;
* a second Series sharing no identity and no state;
* the versions attested from what ran (`vibe --version` in the image, `plugin.json`) rather than
  from the pin;
* a campaign on this multi-conversation lane staying refused (`TE_WEBBENCH_RETRY` defaults to
  2), and the harness Code Memory bridge being refused rather than run beside the plugin.

The official evaluator gets its own test: it runs in a container and announces its first attempt
for a real Web-Bench project, or the run refuses with the exact blocker. It is never replaced by
a host run and never given a verdict it did not produce.
"""
import json
import os

import pytest

pytestmark = pytest.mark.docker_native

HERE = os.path.dirname(os.path.abspath(__file__))
EXPERIMENTS = os.path.dirname(os.path.dirname(HERE))
REPO = os.path.dirname(EXPERIMENTS)
REMOTE = "https://example.invalid/te/native-webbench.git"
RUN_ROOT_ENV = "TE_NATIVE_RUN_ROOT"
DEFAULT_RUN_ROOT = os.path.join(EXPERIMENTS, ".native-runs")
MODEL = "mistral/deepseek-v4-1-flash-1017"
FIXTURE_TEXT = '"""Alpha: the file the attempt reads."""\n\nALPHA_LINE = "observed"\n'


def _run_root():
    root = os.environ.get(RUN_ROOT_ENV) or DEFAULT_RUN_ROOT
    os.makedirs(root, exist_ok=True)
    return root


@pytest.fixture(scope="module")
def lane_root():
    """A run root the daemon carries, one per module, cleaned at the end."""
    directory = os.path.join(_run_root(), f"webbench-{os.getpid()}")
    os.makedirs(directory, exist_ok=True)
    yield directory
    from te_harness.docker_native import cleanup
    cleanup(directory)


@pytest.fixture(scope="module")
def checkout(lane_root):
    """The repository the proof's Series carries: a real checkout with a real file."""
    import subprocess
    root = os.path.join(lane_root, "checkout")
    os.makedirs(os.path.join(root, "pkg"), exist_ok=True)
    with open(os.path.join(root, "pkg", "alpha.py"), "w", encoding="utf-8") as stream:
        stream.write('"""Alpha: the file the attempt reads."""\n\nALPHA_LINE = "observed"\n')
    subprocess.run(["git", "init", "-q", root], check=True)
    subprocess.run(["git", "-C", root, "remote", "add", "origin", REMOTE], check=True)
    return root


@pytest.fixture(scope="module")
def proof(pins, image, lane_root, checkout):
    """The free proof, run once: two conversations, two containers, one Series."""
    from te_harness.docker_native import webbench as lane
    run = lane.Proof.launch(lane_root, remote=REMOTE, checkout=checkout, pins=pins, model="fake")
    run.run(image=image)
    return run


@pytest.fixture(scope="module")
def document(proof):
    return proof.document()


# -- the free proof ------------------------------------------------------------------------
def test_the_proof_ran_the_benchmark_cadence_and_attested_every_conversation(document):
    from te_harness.docker_native import webbench as lane

    assert document["ticket"] == 146 and document["lane"] == "webbench"
    # Five finished conversations: the benchmark cadence, not a number chosen to be quick.
    assert document["conversations"] == lane.CADENCE == 5
    assert document["scenario"] == "webbench-native-proof"
    # The proof is not a campaign, and it says so where it is produced.
    assert document["basis"]["qualifies"] == []
    assert document["basis"]["paid_measurement"] is False
    assert document["basis"]["conversations_per_task"] == 1


def test_the_real_hooks_fired_inside_the_container(document):
    hooks = document["hooks"]
    for kind in ("session_start", "pre_agent", "post_tool", "post_agent", "session_end"):
        assert kind in hooks["registered"], hooks["registered"]
    for label, seen in hooks["fired"].items():
        assert seen["post_tool_observations"] >= 1, (label, seen)
        assert seen["folded"] is True and seen["saved"] is True, (label, seen)
    # The guard's refusal is a line the CONTAINER wrote, under the mounted $VIBE_HOME: a
    # configured hook and a fired hook are indistinguishable without it.
    assert hooks["guard"]["blocks"], hooks["guard"]
    assert sum(hooks["guard"]["blocks"].values()) >= 1, hooks["guard"]


def test_the_fold_and_the_save_landed_for_every_conversation(document):
    assert document["fold"]["conversations"] == 5
    for label, save in document["save"].items():
        assert save["tokens"] > 0, (label, save)
    assert document["hooks"]["fired"]["01"]["folded"] is True


def test_the_later_model_request_carries_what_the_native_path_delivered(document):
    delivery = document["delivery"]
    assert delivery["header"] == "# Code Memory from earlier sessions"
    # The fourth fold is the proposer's own tick, so it is the FIFTH conversation's request
    # that carries the admitted Code Memory -- once, with no second prefix.
    assert delivery["sessions"] == ["05"], delivery
    assert delivery["requests"] and all(r["occurrences"] == 1 for r in delivery["requests"])


def test_the_proposer_ticked_where_the_plugin_puts_it_not_where_a_shortcut_would(proof):
    """Design D7: the cadence is the benchmark's, and the tick is the plugin's own rule."""
    from te_harness.docker_native import webbench as lane

    markers = (lane.CODE_MEMORY_PROPOSER_MARK, lane.FACT_PROPOSER_MARK)
    ticked = sorted(label for label in proof.labels()
                    if any(mark in proof.series.texts(request)
                           for request in proof.series.requests(label)
                           for mark in markers))
    assert ticked == ["04"], ticked
    assert [entry["state"] for entry in proof.series.stock()] == ["ACTIVE"]
    # The cadence the hooks actually read, from the container's own configuration.
    assert proof.series.stock()[0]["proof"] == [
        {"path": "pkg/alpha.py",
         "sha256": __import__("hashlib").sha256(
             open(os.path.join(proof.workspace("01"), "pkg", "alpha.py"), "rb").read()
         ).hexdigest()}], proof.series.stock()[0]


def test_each_conversation_ran_in_the_tree_it_was_attested_against(document):
    """Attested Roots: the container's own recorded cwd IS the harness's attempt path."""
    roots = document["roots"]
    assert sorted(roots) == ["01", "02", "03", "04", "05"]
    for label, root in roots.items():
        assert root["agrees"] is True, (label, root)
        assert root["attested_root"], root


def test_the_versions_are_attested_from_what_ran(proof, document, pins):
    versions = document["versions"]
    assert versions["cli"] and "vibe" in versions["cli"].lower(), versions
    assert versions["plugin"], versions
    assert versions["pins_fingerprint"] == pins.fingerprint()
    assert "what ran" in versions["source"]
    # The plugin version is the install's own file, not a number this module knows.
    with open(os.path.join(proof.series.install, "plugin.json"), encoding="utf-8") as stream:
        assert versions["plugin"] == json.load(stream)["version"]


def test_a_second_series_shares_no_identity_and_no_state(document):
    isolation = document["isolation"]
    assert isolation["distinct_identity"] is True
    assert isolation["distinct_state_root"] is True
    assert isolation["other_stock"] == 0 and isolation["other_repo_keys"] == []


# -- the lane's rules, with a daemon present -----------------------------------------------
@pytest.fixture()
def runner(pins, docker_bin, lane_root, monkeypatch, tmp_path):
    """The Docker runner, built the way the driver builds it -- with its Series in a run root."""
    from te_harness import webbench
    from te_harness.docker_native import webbench as lane

    monkeypatch.setattr(webbench.vibe, "require_install", lambda: ("vibe", "vibe 3.2.1"))
    monkeypatch.setattr(webbench.vibe, "resolve_api_key", lambda binary: "test-key")
    monkeypatch.setenv("TE_WEBBENCH_REPO", str(tmp_path))
    os.makedirs(os.path.join(str(tmp_path), "apps", "eval"), exist_ok=True)
    return webbench.DockerVibeWebBenchRunner(
        model=MODEL, repo=str(tmp_path), results_root=os.path.join(lane_root, "runner"))


def test_a_campaign_on_this_multi_conversation_lane_stays_refused(runner):
    from te_harness.docker_native import webbench as lane

    # The retry rule is the benchmark's: TE_WEBBENCH_RETRY defaults to 2.
    assert runner.conversations == lane.RETRY_DEFAULT == 2
    assert runner.qualified is False
    with pytest.raises(lane.WebBenchRefusal) as refused:
        runner.qualify_campaign()
    assert refused.value.code == "multi-conversation"
    assert "qualification" in str(refused.value)


def test_the_harness_code_memory_bridge_is_refused_even_with_a_daemon(runner):
    from te_harness.docker_native import webbench as lane

    with pytest.raises(lane.WebBenchRefusal) as refused:
        runner._open_code_memory_channel(object(), runner.agent_home(""), "")
    assert refused.value.code == "double-learning"
    assert runner._open_code_memory_channel(None, runner.agent_home(""), "") == (None, False)


def test_the_lane_refuses_a_missing_evaluator_image_instead_of_running_it_here(runner):
    from te_harness.docker_native import webbench as lane

    with pytest.raises(lane.WebBenchRefusal) as refused:
        runner._make_eval_session("demo", os.path.join(runner.series.root, "eval"),
                                  retry=1, tasks=[], reply_timeout=60, max_workers=1)
    assert refused.value.code in ("no-evaluator-image", "no-evaluator")
    # And the checkout probe is the reason it names, so the operator knows what to build.
    assert lane.EVAL_IMAGE in str(refused.value) or "apps/eval" in str(refused.value) \
        or "TE_WEBBENCH_REPO" in str(refused.value)


def test_one_real_attempt_through_the_runner_records_the_lane_and_its_roots(runner, image,
                                                                           docker_bin, tmp_path):
    """The lane's OWN attempt path: `run_task` -> one container -> the row it files.

    The evaluator is stubbed here on purpose: this test is about the attempt (workspace mount,
    container conversation, converted trace, the row's lane/versions/roots), and the evaluator
    has its own test below. The retry loop is the inherited one, and its verdict is a pass, so
    one attempt is one conversation.
    """
    import queue

    from te_harness.docker_native import webbench as lane

    project = "demo"
    os.makedirs(os.path.join(str(tmp_path), "projects", project), exist_ok=True)
    os.makedirs(os.path.join(str(tmp_path), "apps", "eval", "dist"), exist_ok=True)
    open(os.path.join(str(tmp_path), "apps", "eval", "dist", "index.js"), "w").write("//\n")

    class FakeEval:
        finished = False

        def __init__(self):
            # A class body is not a closure: the project comes in through the instance.
            self.project = self.origin_project = project
            self.replies = queue.Queue()

        def next_event(self, kind, timeout):
            return {"kind": kind, "task": "task-1", "attempt": 1, "ok": kind == "verdict",
                    "line": "[demo] task-1 1st Attempt Started:"}

        def next_request(self, timeout):
            return {"files": {"pkg/alpha.py": FIXTURE_TEXT}}, self.replies

    # The attempt's workspace must be a directory the DAEMON carries: `tmp_path` is under the
    # system temp dir, which a colima/Desktop daemon does not mount, and the mount probe
    # refuses it (the point of the next test).
    run_dir = os.path.join(_run_root(), f"webbench-attempt-{os.getpid()}", "run")
    os.makedirs(run_dir, exist_ok=True)
    fake = FakeEval()
    # The run config names the evaluator's own files; a stub names a stub, and the row says so.
    fake.config_path = os.path.join(run_dir, "evaluator_config.stub.json")
    fake.log_path = os.path.join(run_dir, "evaluator.stub.log")
    fake.hash = "stub"
    runner.session_for = lambda label: fake
    task = {"instance_id": "task-1", "repo": f"@web-bench/{project}"}
    row, out_dir = runner.run_task(task, arm="code-memory-only", injected=None, exclude_tools=[],
                                   run_dir_path=run_dir, max_turns=6)
    assert row["webbench_lane"] == "webbench-docker-native"
    assert row["webbench_conversations"] == 2 and row["webbench_qualified"] is False
    assert row["webbench_versions"]["cli"] and row["webbench_versions"]["plugin"]
    assert row["resolved"] is True and row["webbench_attempts"] == 1
    sessions = row["webbench_native_sessions"]
    assert len(sessions) == 1, sessions
    # Attested Roots: the container ran in the attempt's own tree, recorded as such.
    assert sessions[0]["attested_root"] == os.path.join(run_dir, "ws-attempt1")
    # The transcript is the CLI's own export converted, never a harness fiction.
    assert os.path.getsize(os.path.join(run_dir, "transcript.jsonl")) > 0
    assert row["net_guard_installed"] is True
    assert row["webbench_series"]


def test_a_workspace_the_daemon_cannot_carry_is_refused_not_run_empty(runner, image,
                                                                      docker_bin, tmp_path):
    """D5/AC5: a missing (or uncarried) volume is an explicit refusal, never an empty tree.

    The agent would otherwise work in a container directory that is not the attempt's, answer
    with files nobody attested, and every read would prove nothing -- a silent, plausible
    failure. The probe turns it into `not-a-mount` naming both sides.
    """
    import queue

    from te_harness.docker_native import webbench as lane
    from te_harness.docker_native.pins import NativeRefusal

    project = "demo"
    os.makedirs(os.path.join(str(tmp_path), "projects", project), exist_ok=True)

    class FakeEval:
        finished = False

        def __init__(self):
            self.project = self.origin_project = project
            self.replies = queue.Queue()

        def next_event(self, kind, timeout):
            return {"kind": kind, "task": "task-1", "attempt": 1, "ok": True, "line": ""}

        def next_request(self, timeout):
            return {"files": {"pkg/alpha.py": FIXTURE_TEXT}}, self.replies

    fake = FakeEval()
    fake.config_path = fake.log_path = "stub"
    fake.hash = "stub"
    runner.session_for = lambda label: fake
    run_dir = os.path.join(str(tmp_path), "run")     # system temp: not a daemon mount
    task = {"instance_id": "task-1", "repo": f"@web-bench/{project}"}
    with pytest.raises(NativeRefusal) as refused:
        runner.run_task(task, arm="code-memory-only", injected=None, exclude_tools=[],
                        run_dir_path=run_dir, max_turns=4)
    assert refused.value.code == "not-a-mount"
    assert os.path.join(run_dir, "ws-attempt1") in str(refused.value)


# -- the official evaluator, in a container ------------------------------------------------
def test_the_official_evaluator_runs_in_a_container_and_announces_its_first_attempt(pins,
                                                                                   docker_bin):
    """A bounded real run of the official command, in a container. Or the exact blocker.

    `--config` names one task of a real project; the agent endpoint answers with no files, so
    the task is graded a miss -- the point is that the EVALUATOR ran, in its container, and
    announced the attempt it started. A host fallback would be invisible here and is exactly
    what the absence of the container's log line would say.
    """
    from te_harness.docker_native import webbench as lane

    checkout = os.environ.get(lane.CHECKOUT_ENV) or os.path.expanduser("~/te_data/web-bench")
    try:
        lane.evaluator_checkout(checkout)
    except lane.WebBenchRefusal as refused:
        pytest.fail(f"the evaluator has no checkout to run from: {refused}")
    root = os.path.join(_run_root(), f"eval-{os.getpid()}")
    os.makedirs(root, exist_ok=True)
    try:
        image = lane.require_eval_image(
            lambda args, **kwargs: __import__("te_harness.docker_native.image",
                                              fromlist=["docker"]).docker(
                args, binary=docker_bin, **kwargs),
            lane.eval_image(pins))
    except lane.WebBenchRefusal as refused:
        pytest.fail(f"the evaluator image is not built: {refused}")

    project = "demo"
    tasks = _first_task(checkout, project)
    session = lane.DockerEvalSession(project, checkout, os.path.join(root, "_eval_demo"),
                                     retry=1, tasks=tasks, binary=docker_bin, image=image,
                                     reply_timeout=60, max_workers=1)
    try:
        started = session.next_event("started", 240)
        if started is None:
            log = os.path.join(session.dir, "evaluator.log")
            tail = _tail(log)
            pytest.fail("the evaluator container produced no attempt "
                        f"(exited={session.finished}, rc={session.exit_code}); {tail}")
        assert started["task"] == tasks[0]["instance_id"]
        req, reply_q = session.next_request(240)
        assert req is not None, "the evaluator never asked the agent for files"
        reply_q.put({"files": {}, "inputTokens": 0, "outputTokens": 0})
    finally:
        session.close()


def test_no_verdict_is_fabricated_without_an_executed_evaluator(pins, tmp_path):
    """A refusal where the evaluator cannot run: the row keeps `None`, never a pass."""
    from te_harness.docker_native import webbench as lane

    def absent(args, **_kwargs):
        class Done:
            returncode = 1
            stdout = ""
            stderr = "No such image: nothing here"
        return Done()

    with pytest.raises(lane.WebBenchRefusal) as refused:
        lane.require_eval_image(absent, lane.eval_image(pins))
    assert refused.value.code == "no-evaluator-image"
    # Nothing in the refusal contains a verdict: a lane that could not grade says so.
    assert "resolved" not in str(refused.value)


def _first_task(checkout, project):
    path = os.path.join(checkout, "projects", project, "tasks.jsonl")
    with open(path, encoding="utf-8") as stream:
        for line in stream:
            if line.strip():
                document = json.loads(line)
                return [{"instance_id": document.get("id"), "repo": f"@web-bench/{project}"}]
    raise AssertionError(f"no tasks in {path}")


def _tail(path, lines=25):
    try:
        with open(path, encoding="utf-8") as stream:
            return "".join(stream.readlines()[-lines:]).strip()[-1500:]
    except OSError:
        return "(no evaluator log)"
