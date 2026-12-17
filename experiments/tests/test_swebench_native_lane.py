"""The native Vibe lane on a SWE-Bench task, offline (#143).

Everything here is answered without a container, because what these tests are about is the
lane's *shape*: which runner a `--agent vibe` selects, which prerequisites it refuses to run
without, how it derives the instance's image from the official one, what it demands of an
attestation before a row may be written, and -- the one that keeps the whole design honest --
that nothing can fall back to running the CLI on the host.

The real container run, the official grading and the native evidence live in
`experiments/docker/tests/test_vibe_swebench.py`, under `scripts/launch/docker_native_smoke.sh`.

Two things these tests pin deliberately, both from the ticket:

* a resolve is never invented. `require_attested` refuses a row that claims one without the
  official report behind it, and the lane records `resolved: false` when the grader says so;
* the native plugin is the ONE learner. A harness-side injection on this lane is refused
  before a container starts, because two proposers on one task is what design D6/D8 forbid.
"""
import json
import os
from types import SimpleNamespace

import pytest


def _lane():
    from te_harness.docker_native import swebench as lane
    return lane


def _pins():
    from te_harness.docker_native import load_pins
    return load_pins()


# -- the registry -----------------------------------------------------------------------------
def test_the_vibe_agent_selects_the_native_swebench_runner():
    """`--agent vibe` on the SWE-Bench lane is the Docker-native runner, by name."""
    from te_harness import swebench as base

    assert base.NATIVE_RUNNERS[lane_agent()].endswith(":VibeSwebenchRunner")
    assert "vibe" not in base.RUNNERS, (
        "vibe must not be one of the host-CLI runners: those lanes run the agent on the host")


def lane_agent():
    return _lane().NATIVE_AGENT


def test_an_agent_with_no_runner_still_refuses_rather_than_falling_back_to_claude(monkeypatch):
    from te_harness import swebench as base

    for name in ("TE_AGENT", "TE_SCAFFOLD"):
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(RuntimeError) as found:
        base.make_runner("pi")
    assert "no SWE-bench runner" in str(found.value)


def test_the_lane_is_registered_as_the_swebench_native_lane():
    lane = _lane()
    assert lane.TICKET == 143
    assert lane.LANE == "swebench-native"


# -- the official inputs, and their refusals --------------------------------------------------
def test_no_grader_is_refused_by_name(monkeypatch):
    lane = _lane()
    monkeypatch.delenv("TE_SWEBENCH_REPO", raising=False)
    with pytest.raises(lane.SwebenchRefusal) as found:
        lane.require_grader()
    assert found.value.code == "no-grader"
    assert "TE_SWEBENCH_REPO" in str(found.value)


def test_a_missing_grading_table_is_refused_not_defaulted(monkeypatch, tmp_path):
    lane = _lane()
    monkeypatch.delenv("TE_SWEBENCH_GRADING", raising=False)
    monkeypatch.delenv("DATA", raising=False)
    with pytest.raises(lane.SwebenchRefusal) as found:
        lane.grading_row("psf__requests-2317")
    assert found.value.code == "no-grading-table"

    monkeypatch.setenv("TE_SWEBENCH_GRADING", str(tmp_path / "absent.json"))
    with pytest.raises(lane.SwebenchRefusal) as missing:
        lane.grading_row("psf__requests-2317")
    assert missing.value.code == "no-grading-table"


def test_a_grading_table_without_the_instance_is_refused_by_instance_and_field(tmp_path):
    lane = _lane()
    path = tmp_path / "grading.json"
    path.write_text(json.dumps({"psf__requests-2317": {"repo": "psf/requests",
                                                       "base_commit": "0" * 40,
                                                       "test_patch": "", "FAIL_TO_PASS": "[]",
                                                       "PASS_TO_PASS": "[]", "version": "2.4"}}),
                    encoding="utf-8")
    row = lane.grading_row("psf__requests-2317", path=str(path))
    assert row["repo"] == "psf/requests"

    with pytest.raises(lane.SwebenchRefusal) as found:
        lane.grading_row("django__django-11099", path=str(path))
    assert found.value.code == "no-grading-row"
    assert "django__django-11099" in str(found.value)

    # A row the official grader would mis-read is refused here, naming the field, rather than
    # failing as an ImportError/KeyError deep inside a paid task.
    path.write_text(json.dumps({"psf__requests-2317": {"repo": "psf/requests"}}), encoding="utf-8")
    with pytest.raises(lane.SwebenchRefusal) as thin:
        lane.grading_row("psf__requests-2317", path=str(path))
    assert thin.value.code == "no-grading-row"
    assert "base_commit" in str(thin.value)


def test_the_grading_table_is_host_only_and_never_mounted():
    """The answer key is the grader's, not the agent's: the lane mounts no grading path."""
    lane = _lane()
    mounts = lane.MOUNTS
    assert "/testbed" in mounts and "grading" not in " ".join(mounts)
    assert lane.ANSWER_KEY["in_container"] is False


# -- the image: derived from the official one, never a second lifecycle ------------------------
def test_the_native_image_is_derived_from_the_official_instance_image():
    lane = _lane()
    from te_harness.swebench import image_for

    pins = _pins()
    tag = lane.vibe_image_for("psf__requests-2317", pins)
    assert tag.startswith(lane.IMAGE_PREFIX)
    assert image_for("psf__requests-2317").rsplit(":", 1)[0] in tag
    assert tag.endswith(pins.fingerprint()[:12])
    # One tag per (instance, pin set): a changed pin can never inherit an old install.
    changed = pins.with_version(python="3.13")
    assert lane.vibe_image_for("psf__requests-2317", changed) != tag


def test_an_absent_official_image_is_refused_unless_pulling_was_asked_for(tmp_path):
    lane = _lane()
    fake = tmp_path / "docker"
    fake.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
    fake.chmod(0o755)
    with pytest.raises(lane.SwebenchRefusal) as found:
        lane.require_official_image("psf__requests-2317", binary=str(fake), pull=False)
    assert found.value.code == "no-official-image"
    assert "psf__requests-2317" in str(found.value)


# -- the initial code ------------------------------------------------------------------------
def test_the_initial_code_is_attested_against_the_instances_base_commit():
    """The official image carries a commit on top of base_commit; the TREE must still be base's.

    `psf__requests-2317`'s image is at `ac2af65` ("SWE-bench") whose parent is the dataset's
    `base_commit`, with every one of its 125 changed files reporting 0 insertions and 0
    deletions. So the attestation is "base is an ancestor and no content moved", not
    "HEAD == base_commit" -- which would refuse a correct image.
    """
    lane = _lane()
    assert lane.initial_code_refusal(
        instance="psf__requests-2317", base_commit="091991be0d" + "0" * 30,
        head="ac2af6596a" + "0" * 30, ancestor=True, numstat=((0, 0, "requirements.txt"),),
        dirty=()) is None

    moved = lane.initial_code_refusal(
        instance="psf__requests-2317", base_commit="091991be0d" + "0" * 30,
        head="ac2af6596a" + "0" * 30, ancestor=True, numstat=((1, 0, "requests/models.py"),),
        dirty=())
    assert moved.code == "not-at-base" and "requests/models.py" in str(moved)

    unrelated = lane.initial_code_refusal(
        instance="psf__requests-2317", base_commit="091991be0d" + "0" * 30,
        head="ffffffffffff" + "0" * 30, ancestor=False, numstat=(), dirty=())
    assert unrelated.code == "not-at-base"

    untracked = lane.initial_code_refusal(
        instance="psf__requests-2317", base_commit="091991be0d" + "0" * 30,
        head="ac2af6596a" + "0" * 30, ancestor=True, numstat=(), dirty=("M README.rst",))
    assert untracked.code == "not-at-base"


def test_the_attestation_states_what_it_measured_rather_than_what_it_assumed():
    lane = _lane()
    document = lane.initial_code(
        instance="psf__requests-2317", base_commit="091991be0d" + "0" * 30,
        head="ac2af6596a" + "0" * 30, ancestor=True, numstat=((0, 0, "setup.cfg"),), dirty=(),
        image="swebench/sweb.eval.x86_64.psf_1776_requests-2317:latest")
    assert document["base_commit"].startswith("091991be0d")
    assert document["head"].startswith("ac2af6596a")
    assert document["content_moved"] == 0
    assert document["clean"] is True
    assert document["image"].endswith("requests-2317:latest")


# -- one learner, no harness injection -------------------------------------------------------
def test_a_harness_injection_is_refused_on_the_native_lane():
    lane = _lane()
    lane.require_single_learner("")
    lane.require_single_learner(None)
    with pytest.raises(lane.SwebenchRefusal) as found:
        lane.require_single_learner("# Learned facts\n- use pytest\n")
    assert found.value.code == "second-learner"


def test_an_open_network_lane_is_refused(monkeypatch):
    lane = _lane()
    lane.require_qualified_lane({})
    with pytest.raises(lane.SwebenchRefusal) as found:
        lane.require_qualified_lane({"TE_ALLOW_NETWORK_TOOLS": "1"})
    assert found.value.code == "open-network"


def test_an_arm_the_native_lane_cannot_express_is_refused():
    lane = _lane()
    lane.require_qualified_arm("baseline")
    lane.require_qualified_arm("code-memory-only")
    with pytest.raises(lane.SwebenchRefusal) as found:
        lane.require_qualified_arm("code-memory-only@warm")
    assert found.value.code == "unqualified-arm"


# -- the attesting gate ----------------------------------------------------------------------
def _row(**over):
    row = {"instance": "psf__requests-2317", "arm": "code-memory-only", "agent": "vibe",
           "resolved": False, "graded": True,
           "eval_report": {"resolved": False, "patch_successfully_applied": True},
           "initial_code": {"base_commit": "0" * 40, "head": "1" * 40, "content_moved": 0,
                        "clean": True},
           "native": {"plugin_installed": True, "hooks_registered": True, "hooks_fired": True,
                      "fold_completed": True, "saved": True, "exported": True,
                      "session_id": "abc", "series_volume": "/state"},
           "provider": {"requests": 2, "script_sha256": "a" * 64, "answer_key": False}}
    row.update(over)
    return row


def test_an_attested_row_passes():
    assert _lane().require_attested(_row()) is True


@pytest.mark.parametrize("field,code", [
    (("native", "plugin_installed"), "no-native-evidence"),
    (("native", "hooks_fired"), "no-native-evidence"),
    (("native", "fold_completed"), "no-native-evidence"),
    (("native", "saved"), "no-native-evidence"),
    (("native", "exported"), "no-native-evidence"),
    (("native", "session_id"), "no-native-evidence"),
    (("native", "series_volume"), "no-native-evidence"),
    (("initial_code",), "no-initial-code"),
    (("provider", "script_sha256"), "no-provider"),
    (("eval_report",), "no-grade"),
])
def test_a_row_missing_its_evidence_is_refused_naming_the_field(field, code):
    lane = _lane()
    row = _row()
    target = row
    for key in field[:-1]:
        target = target[key]
    target[field[-1]] = None
    with pytest.raises(lane.SwebenchRefusal) as found:
        lane.require_attested(row)
    assert found.value.code == code
    assert field[-1] in str(found.value)


def test_a_claimed_resolve_without_a_grade_is_refused():
    """`resolved: true` must be the grader's verdict, never the lane's opinion."""
    lane = _lane()
    row = _row(resolved=True, graded=False, eval_report={"empty_patch": True})
    with pytest.raises(lane.SwebenchRefusal) as found:
        lane.require_attested(row)
    assert found.value.code == "invented-resolve"


def test_the_lane_says_in_its_own_row_that_the_provider_is_scripted():
    lane = _lane()
    row = _row()
    assert lane.require_attested(row) is True
    assert row["provider"]["answer_key"] is False


# -- no host fallback ------------------------------------------------------------------------
def test_the_lane_cannot_run_the_cli_on_the_host(tmp_path):
    """A docker that is not a daemon is a refusal, and nothing is executed in its place."""
    lane = _lane()
    from te_harness.docker_native import NativeRefusal

    fake = tmp_path / "docker"
    fake.write_text("#!/bin/sh\necho 'Cannot connect to the Docker daemon' >&2\nexit 1\n",
                    encoding="utf-8")
    fake.chmod(0o755)
    session = lane.SwebenchSession(_pins(), str(tmp_path / "run"), str(tmp_path / "run" / "repo"),
                                   instance="psf__requests-2317", binary=str(fake))
    with pytest.raises(NativeRefusal) as found:
        session.run()
    assert found.value.code == "no-docker"


def test_the_cli_is_only_reached_through_docker_exec():
    """The CLI invocation is a `docker exec` and nothing else: no host subprocess anywhere."""
    import inspect
    import re

    lane = _lane()
    body = inspect.getsource(lane.SwebenchSession._run_cli)
    assert "self._invoke_cli(command)" in body
    invocation = inspect.getsource(lane.SwebenchSession._invoke_cli)
    assert re.search(r"self\.docker\(", invocation), "the CLI must go through session docker"
    assert "subprocess.run" not in invocation
    assert '"exec"' in body
    assert "subprocess" not in body, (
        "the CLI must not be spawned on the host: that is the fallback this lane refuses")
    # The module's one host subprocess builds the plugin bundle into the build context; the
    # CLI never goes through it, and `execute()` (preflight + CLI + gate) has none at all.
    assert "subprocess" in inspect.getsource(lane.SwebenchSession.derived_image)
    assert "subprocess" not in inspect.getsource(lane.SwebenchSession.execute)


def test_the_derived_image_does_not_reuse_a_stale_latest_cli_layer(tmp_path, monkeypatch):
    """The SWE-Bench build resolves the floating CLI afresh too, not from Docker's cache."""
    lane = _lane()
    from te_harness.docker_native import image as image_mod

    monkeypatch.setattr(lane, "require_official_image", lambda *args, **kwargs: "official")
    monkeypatch.setattr(lane, "vibe_image_for", lambda *args: "te-test:latest")
    monkeypatch.setattr(lane.subprocess, "run",
                        lambda *args, **kwargs: SimpleNamespace(returncode=0))
    calls = []
    monkeypatch.setattr(image_mod, "docker", lambda args, **kwargs: calls.append(args))
    session = lane.SwebenchSession(_pins(), str(tmp_path / "run"), str(tmp_path / "repo"),
                                   instance="psf__requests-2317", official_image="official",
                                   log=lambda *args: None)
    session.derived_image()
    build = next(args for args in calls if args[0] == "build")
    assert build[1] == "--no-cache"
    assert not any(arg.startswith("VIBE_SPEC=") for arg in build)
    session.expected_cli_version = "vibe 3.3.0 (build 42)"
    session.derived_image()
    assert "VIBE_SPEC=mistral-vibe==3.3.0" in calls[-1]


def test_the_pre_run_cli_config_never_invents_a_version():
    """The actual label is post-preflight evidence, not a null field in run_config.json."""
    config = _lane().cli_config(_pins())
    assert config["channel"] == "latest"
    assert "version" not in config
    assert "row.json" in config["version_source"]
    assert "native-export.json" in config["version_source"]


def test_a_cli_version_drift_is_refused_before_the_next_task_runs(tmp_path, monkeypatch):
    """One benchmark run keeps one CLI version; a new release stops it before `vibe -p`."""
    lane = _lane()
    from te_harness.docker_native import session as session_mod

    monkeypatch.setattr(session_mod.NativeSession, "_preflight", lambda self: True)

    def make(actual, expected):
        session = lane.SwebenchSession(
            _pins(), str(tmp_path / "run"), str(tmp_path / "repo"),
            instance="psf__requests-2317", official_image="official",
            expected_cli_version=expected, log=lambda *args: None)

        def docker(args, **kwargs):
            if "--version" in args:
                return SimpleNamespace(returncode=0, stdout=actual + "\n", stderr="")
            return SimpleNamespace(returncode=0, stdout="", stderr="")

        session.docker = docker
        session.read_lane_stamp = lambda: {}
        return session

    same = make("vibe 3.2.4 (build b)", "vibe 3.2.4 (build a)")
    assert same._preflight() is True, "build metadata does not change the semantic version"

    moved = make("vibe 3.2.5 (build b)", "vibe 3.2.4 (build a)")
    moved._run_cli = lambda: (_ for _ in ()).throw(AssertionError("the CLI must not start"))
    with pytest.raises(lane.SwebenchRefusal) as found:
        moved.execute()
    assert found.value.code == "cli-version-drift"


@pytest.mark.parametrize("initial,actual,code,expected", [
    (None, "vibe 3.2.4", "cli-failed", "vibe 3.2.4"),
    ("vibe 3.2.4", "vibe 3.2.5", "cli-version-drift", "vibe 3.2.4"),
])
def test_the_runner_keeps_one_cli_version_when_a_task_fails(
        tmp_path, monkeypatch, initial, actual, code, expected):
    lane = _lane()
    runner = object.__new__(lane.VibeSwebenchRunner)
    runner.model = "fake"
    runner.agent = lane.NATIVE_AGENT
    runner.cli_version = initial

    class FailedSession:
        cli_version = actual
        finished = False

        def execute(self):
            raise lane.SwebenchRefusal("stop", code=code)

        def finish(self):
            self.finished = True

    session = FailedSession()
    monkeypatch.setattr(runner, "_launch_series", lambda *args: SimpleNamespace())
    monkeypatch.setattr(runner, "_session", lambda *args: session)
    monkeypatch.setattr(runner, "_write_run_config", lambda *args: None)
    monkeypatch.setattr(runner, "_start", lambda *args: None)

    row, _ = runner.run_task({"instance_id": "x"}, arm="code-memory-only", injected="",
                             exclude_tools=[], run_dir_path=str(tmp_path))
    assert row["api_error_status"] == code
    assert runner.cli_version == expected
    assert session.finished is True
