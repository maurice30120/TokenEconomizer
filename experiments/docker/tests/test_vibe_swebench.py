"""The native Vibe lane on ONE real SWE-Bench task, in Docker (#143).

This is the attestation the ticket asks for: the real pinned Vibe CLI and the native plugin,
running inside the instance's OFFICIAL image, answered by a scripted provider on the run's own
network, with the per-Series state volume mounted, the plugin's hooks fired, the fold/save/
export taken before the container is removed, and the result graded by the OFFICIAL grader
(`get_eval_report`) -- not a resolve, and not an invented one.

Two kinds of test live here:

* the refusals, which need a daemon but no grader and no task: a missing grader, a missing
  official image. They FAIL rather than skip, like the rest of this suite (design D9);
* `test_one_task_end_to_end`, the expensive qualification. It needs a site-specific
  `$TE_SWEBENCH_REPO` (the pinned official grader), `$TE_SWEBENCH_GRADING` (the host-only
  grading table: gold patch, test patch, FAIL_TO_PASS) and `$TOKENECONOMIZER_SWEBENCH_TASKS`
  (the driver's task list, for the problem statement), so it runs when
  `$TE_SWEBENCH_QUALIFY=1` names the instance. With that opt-in set, a missing prerequisite is
  a FAILURE naming the refusal -- the qualification was asked for and could not be honoured.
  Without it, the case is not part of this run and says so.

    TE_SWEBENCH_QUALIFY=1 \
    TE_SWEBENCH_INSTANCE=psf__requests-2317 \
    TE_SWEBENCH_REPO=/path/to/site-packages TE_SWEBENCH_GRADING=/path/to/grading.json \
    TOKENECONOMIZER_SWEBENCH_TASKS=/path/to/swebench_tasks.json \
    bash experiments/scripts/launch/docker_native_smoke.sh -k swebench
"""
import json
import os

import pytest

pytestmark = pytest.mark.docker_native

QUALIFY = "TE_SWEBENCH_QUALIFY"
INSTANCE = "TE_SWEBENCH_INSTANCE"
DEFAULT_INSTANCE = "psf__requests-2317"
TASKS_ENV = "TOKENECONOMIZER_SWEBENCH_TASKS"


def _lane():
    from te_harness.docker_native import swebench as lane
    return lane


def _task(instance_id):
    """The driver's own task dict for the instance: id, repo, and the problem statement."""
    path = os.environ.get(TASKS_ENV) or ""
    if not path or not os.path.isfile(path):
        pytest.fail(f"{TASKS_ENV} does not name a readable task list ({path!r}): the lane takes "
                    f"the problem statement from there and never invents one")
    with open(path, encoding="utf-8") as stream:
        for task in json.load(stream):
            if task.get("instance_id") == instance_id:
                return dict(task)
    pytest.fail(f"{instance_id} is not in {path}: the qualification names its task explicitly")


# -- the refusals -----------------------------------------------------------------------------
def test_the_lane_refuses_without_the_official_grader(monkeypatch):
    from te_harness import swebench as base

    lane = _lane()
    monkeypatch.delenv("TE_SWEBENCH_REPO", raising=False)
    with pytest.raises(lane.SwebenchRefusal) as found:
        base.make_runner("vibe")
    assert found.value.code == "no-grader"
    assert "TE_SWEBENCH_REPO" in str(found.value)


def test_the_lane_refuses_an_official_image_it_does_not_have(docker_bin, monkeypatch):
    """No pull, no image: the lane refuses rather than substituting another image."""
    lane = _lane()
    monkeypatch.setenv(lane.PULL_ENV, "0")
    with pytest.raises(lane.SwebenchRefusal) as found:
        lane.require_official_image("django__django-11099", binary=docker_bin, pull=False)
    assert found.value.code == "no-official-image"
    assert "django__django-11099" in str(found.value)


def test_the_lane_refuses_a_scaffold_in_the_tasks_own_image():
    """No external tool baseline can be installed here, so the arm is refused, not degraded."""
    from te_harness import swebench as base

    lane = _lane()
    with pytest.raises(lane.SwebenchRefusal) as found:
        base.make_runner("vibe", scaffold="rtk")
    assert found.value.code == "unqualified-arm"
    assert "rtk" in str(found.value)


# -- the qualification ------------------------------------------------------------------------
@pytest.fixture(scope="session")
def qualify_instance():
    """The instance this session qualifies, or a skip naming the opt-in."""
    if os.environ.get(QUALIFY) != "1":
        pytest.skip(f"SWE-Bench qualification not requested: set {QUALIFY}=1 and point "
                    f"TE_SWEBENCH_REPO / TE_SWEBENCH_GRADING / {TASKS_ENV} at the official "
                    f"grader and its host-only files")
    return os.environ.get(INSTANCE) or DEFAULT_INSTANCE


@pytest.fixture(scope="session")
def graded_runner(qualify_instance):
    """The runner, built the way `run_experiment` builds one -- by agent label."""
    from te_harness import swebench as base

    return base.make_runner("vibe")


@pytest.fixture(scope="session")
def one_task_result(qualify_instance, graded_runner, docker_bin, image):
    """Run ONE task end to end, once per session, and return (row, run_dir, series)."""
    root = os.path.join(os.environ.get("TE_NATIVE_RUN_ROOT")
                        or os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
                            os.path.abspath(__file__)))), ".native-runs"), "swebench")
    os.makedirs(root, exist_ok=True)
    run_dir = os.path.join(root, f"qualify-{os.getpid()}")
    os.makedirs(run_dir, exist_ok=True)
    task = _task(qualify_instance)
    row, path = graded_runner.run_task(task, arm="code-memory-only", injected="",
                                       exclude_tools=(), run_dir_path=run_dir,
                                       max_turns=20)
    # The driver persists the row; so does this one, so the attestation outlives the process.
    with open(os.path.join(path, "row.json"), "w", encoding="utf-8") as stream:
        json.dump(row, stream, indent=2, default=str, sort_keys=True)
        stream.write("\n")
    return row, path


def test_one_task_end_to_end(qualify_instance, one_task_result, pins):
    """The ticket's acceptance run: one task, one conversation, official grade, full evidence.

    Everything asserted here is read from the row the lane built out of the mounts and the
    official grader's answer -- so a run that could not prove one of them fails this test
    instead of producing a row that merely looks like a result.
    """
    lane = _lane()
    row, run_dir = one_task_result
    assert row["instance"] == qualify_instance
    assert row["lane"] == lane.LANE and row["agent"] == "vibe"
    assert not row.get("is_error"), f"the run refused: {row.get('eval_report')}"

    # 1. the task's initial code was the instance's own tree
    initial = row["initial_code"]
    assert initial["base_commit"] and initial["head"]
    assert initial["content_moved"] == 0 and initial["clean"] is True
    assert initial["root"] == "/testbed"

    # 2. one task, one native conversation -- no retry was added to obtain it
    native = row["native"]
    assert native["session_id"]
    assert native["series_volume"].startswith(run_dir), native["series_volume"]
    assert native["plugin_installed"] is True
    assert set(native["hooks_registered"]) >= set(lane.REQUIRED_EVENTS) | {"session_end"}

    # 3. the hooks FIRED: the CLI's own journal records the events, not the manifest
    assert native["hooks_fired"] is True, native["hook_events"]
    assert set(native["hook_events"]["events"]) >= set(lane.REQUIRED_EVENTS)

    # 4. fold, save and export were attested before the container went
    assert native["fold_completed"] is True
    assert native["saved"] is True
    assert native["exported"] is True
    assert os.path.isdir(native["journal"]), native["journal"]
    assert native["usage"]["input_tokens"], native["usage"]

    # 5. the result came from the OFFICIAL grader, and no resolve was invented
    assert row["graded"] is True, row.get("eval_report")
    report = row["eval_report"]
    assert "patch_successfully_applied" in report, report
    assert isinstance(report.get("resolved"), bool)
    assert row["resolved"] is report["resolved"]
    assert row["attested"] is True

    # 6. the provider was scripted, and holds no answer key
    assert row["provider"]["kind"] == "scripted"
    assert row["provider"]["answer_key"] is False
    assert row["provider"]["script_sha256"]
    assert row["provider"]["requests"] >= 1
    assert row["provider"]["paid_measurement"] is False

    # 7. everything is on disk for a reader, and the evidence names the pins
    config = json.load(open(os.path.join(run_dir, "run_config.json"), encoding="utf-8"))
    assert config["pins_fingerprint"] == pins.fingerprint()
    assert config["grading"]["row"]["base_commit"] == initial["base_commit"]
    assert config["answer_key"]["in_container"] is False
    assert os.path.isfile(os.path.join(run_dir, "model_patch.diff"))
    assert os.path.isfile(os.path.join(run_dir, "row.json"))
    assert os.path.isfile(os.path.join(run_dir, "eval.log")), "the official eval log must be kept"
    assert json.load(open(os.path.join(run_dir, "row.json"), encoding="utf-8"))["instance"] \
        == qualify_instance

