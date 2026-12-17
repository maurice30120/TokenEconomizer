"""The Web-Bench Docker lane's rules, offline (#146).

What a machine without a daemon can still check: the lane reads the Web-Bench retry rule from
the same place the host lane does (and never lowers it), a multi-conversation lane is NOT
declared qualified by this smoke and its campaign is refused, the harness-side Code Memory bridge
is refused on the native path instead of being run beside the plugin, a missing daemon is a
refusal rather than a host run, and the versions a run attests are read from what ran rather
than from the pins it was configured with.

Everything that needs a daemon -- the two real conversations on the scripted provider, the
hooks, the fold, the save, the later request, and the official evaluator in a container --
lives in `experiments/docker/tests/test_webbench_lane.py` and runs through
`experiments/scripts/launch/docker_native_smoke.sh`.
"""
import json
import os
import sys

import pytest

_TESTS = os.path.dirname(os.path.abspath(__file__))
_EXPERIMENTS = os.path.dirname(_TESTS)
_REPO = os.path.dirname(_EXPERIMENTS)
for _p in (_REPO, _EXPERIMENTS):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from te_harness import webbench  # noqa: E402
from te_harness.docker_native import pins as pins_mod  # noqa: E402
from te_harness.docker_native import webbench as lane  # noqa: E402


def _pins():
    return pins_mod.load_pins(os.path.join(_EXPERIMENTS, "docker", "pins.json"))


# -- the retry rule is the lane's own, and it makes this a multi-conversation lane ---------
def test_the_lane_reads_the_web_bench_retry_rule_and_never_lowers_it(monkeypatch):
    monkeypatch.delenv(lane.RETRY_ENV, raising=False)
    # The same default the benchmark has always had (`webbench.py:2966`), read from the same
    # variable: this lane does not introduce a second retry rule.
    assert lane.conversations_per_task() == 2
    assert lane.conversations_per_task("3") == 3
    assert lane.conversations_per_task("1") == 1
    # A configured 0 or a negative is the benchmark's `max(1, ...)`, not a free attempt.
    assert lane.conversations_per_task("0") == 1
    assert lane.conversations_per_task("-4") == 1
    assert lane.multi_conversation(2) is True
    assert lane.multi_conversation(1) is False


def test_a_multi_conversation_lane_is_not_qualified_and_its_campaign_stays_refused(monkeypatch):
    monkeypatch.delenv(lane.RETRY_ENV, raising=False)
    with pytest.raises(lane.WebBenchRefusal) as refused:
        lane.require_campaign()
    assert refused.value.code == "multi-conversation"
    text = str(refused.value)
    assert "qualification" in text
    # The smoke itself never qualifies the lane: the refusal is what it leaves behind.
    assert lane.QUALIFIED_CONVERSATIONS == 1
    # A DISTINCT qualification, naming the lane and the conversations it covered, is what
    # would lift it -- not a flag on this lane, and not a number written here.
    document = {"lane": lane.LANE, "conversations": 2, "qualified": True}
    assert lane.require_campaign(qualification=document)["conversations"] == 2
    with pytest.raises(lane.WebBenchRefusal) as thin:
        lane.require_campaign(qualification={"lane": lane.LANE, "conversations": 1})
    assert thin.value.code == "no-qualification"
    with pytest.raises(lane.WebBenchRefusal) as other:
        lane.require_campaign(qualification={"lane": "swebench", "conversations": 5})
    assert other.value.code == "no-qualification"
    # A single-conversation lane needs no separate qualification at all.
    assert lane.require_campaign(retry=1)["lane"] == lane.LANE


# -- one learner: the harness bridge is refused, not disabled silently ---------------------
def test_asking_for_the_harness_code_memory_bridge_on_the_native_path_is_refused():
    marker = object()
    with pytest.raises(lane.WebBenchRefusal) as refused:
        lane.require_harness_bridge_off(after_tool=marker)
    assert refused.value.code == "double-learning"
    assert "socket" in str(refused.value) or "Code Memory" in str(refused.value)
    with pytest.raises(lane.WebBenchRefusal) as armed:
        lane.require_harness_bridge_off(env={"TE_VIBE_CODE_MEMORY_SOCKET": "/tmp/x.sock"})
    assert armed.value.code == "double-learning"
    # The native path: no callback, no socket, nothing to refuse.
    assert lane.require_harness_bridge_off(env={}) is True


# -- no host fallback ----------------------------------------------------------------------
def test_the_lane_refuses_a_missing_daemon_instead_of_running_on_the_host(monkeypatch):
    monkeypatch.setattr(webbench.vibe, "require_install", lambda: ("vibe", "vibe 3.2.1"))
    monkeypatch.setattr(webbench.vibe, "resolve_api_key", lambda binary: "test-key")

    def no_docker(*_a, **_k):
        raise pins_mod.NativeRefusal("no docker: `docker version` failed", code="no-docker")

    monkeypatch.setattr(lane, "require_docker", no_docker)
    with pytest.raises(lane.WebBenchRefusal) as refused:
        webbench.DockerVibeWebBenchRunner(model="mistral/" + "deepseek-v4-1-flash-1017",
                                          repo=_REPO)
    assert refused.value.code == "host-fallback"
    assert "no docker" in str(refused.value)
    # And it says what it will not do, so a quiet host run cannot be mistaken for the lane.
    assert "host" in str(refused.value)


def test_the_host_lane_is_still_reachable_but_is_a_different_class(monkeypatch):
    monkeypatch.setattr(webbench.vibe, "require_install", lambda: ("vibe", "vibe 3.2.1"))
    monkeypatch.setattr(webbench.vibe, "resolve_api_key", lambda binary: "test-key")
    monkeypatch.setattr(lane, "require_docker", lambda *a, **k: "29.0.0")
    runner = webbench.DockerVibeWebBenchRunner(model="mistral/" + "deepseek-v4-1-flash-1017",
                                               repo=_REPO)
    assert isinstance(runner, webbench.VibeWebBenchRunner)
    assert type(runner) is webbench.DockerVibeWebBenchRunner
    # The factory keeps handing out the historical lane; the Docker lane is asked for by name
    # so no existing caller starts launching containers.
    assert webbench.make_runner(agent="vibe", model="mistral/" + "deepseek-v4-1-flash-1017",
                                repo=_REPO).__class__ is webbench.VibeWebBenchRunner


# -- the official evaluator, in a container ------------------------------------------------
def test_the_evaluator_image_is_pinned_by_the_pin_fingerprint_and_refused_when_absent():
    pins = _pins()
    tag = lane.eval_image(pins)
    assert tag.startswith(lane.EVAL_IMAGE + ":")
    # Its OWN pin block, so a browser pin cannot rebuild the native (plugin) image.
    assert tag.endswith(pins.eval_fingerprint()[:12])
    assert pins.evaluator["playwright"] == "1.57.0"
    assert pins.eval_node_image.startswith("node:22-slim@sha256:")

    def absent(args, **_kwargs):
        class Done:
            returncode = 1
            stdout = ""
            stderr = "No such image"
        return Done()

    with pytest.raises(lane.WebBenchRefusal) as refused:
        lane.require_eval_image(absent, tag)
    assert refused.value.code == "no-evaluator-image"
    assert tag in str(refused.value)


def test_a_missing_evaluator_checkout_or_build_is_an_explicit_refusal(tmp_path):
    with pytest.raises(lane.WebBenchRefusal) as missing:
        lane.evaluator_checkout(str(tmp_path))
    assert missing.value.code == "no-evaluator"
    assert "apps/eval/dist/index.js" in str(missing.value)
    # A checkout that exists but was never built is the same refusal with its own reason.
    (tmp_path / "apps" / "eval").mkdir(parents=True)
    with pytest.raises(lane.WebBenchRefusal) as unbuilt:
        lane.evaluator_checkout(str(tmp_path))
    assert unbuilt.value.code == "no-evaluator"
    assert "rush build" in str(unbuilt.value)


# -- versions are attested from what ran --------------------------------------------------
def test_the_versions_come_from_what_ran_not_from_the_constant_that_was_asked_for(tmp_path):
    pins = _pins()
    install = tmp_path / "plugins" / "tokeneconomizer"
    install.mkdir(parents=True)
    (install / "plugin.json").write_text(json.dumps({"name": "tokeneconomizer",
                                                     "version": "9.9.9-attested"}))

    def probe(args, **_kwargs):
        assert args[:2] == ["run", "--rm"]
        assert "vibe" in args and "--version" in args

        class Done:
            returncode = 0
            stdout = "vibe 3.3.0 (build deadbeef)\n"
            stderr = ""
        return Done()

    document = lane.versions_of_run(probe, "tokeneconomizer-vibe-native:abc", install, pins)
    assert document["cli"] == "vibe 3.3.0 (build deadbeef)"
    # NOT `pins.vibe_channel` (latest): the version comes from the binary that answered.
    assert document["cli"] != pins.vibe_channel
    assert document["channel"] == pins.vibe_channel
    assert document["plugin"] == "9.9.9-attested"
    assert document["pins_fingerprint"] == pins.fingerprint()
    assert "image" in document["source"]

    # An unreadable version is a refusal, never the configured number standing in for it.
    def silent(args, **_kwargs):
        class Done:
            returncode = 1
            stdout = ""
            stderr = "exec format error"
        return Done()

    with pytest.raises(lane.WebBenchRefusal) as refused:
        lane.versions_of_run(silent, "image", install, pins)
    assert refused.value.code == "no-version"

    def prerelease(args, **_kwargs):
        class Done:
            returncode = 0
            stdout = "vibe 3.3.0-rc1\n"
            stderr = ""
        return Done()

    with pytest.raises(lane.WebBenchRefusal) as unstable:
        lane.versions_of_run(prerelease, "image", install, pins)
    assert unstable.value.code == "no-version"
    with pytest.raises(lane.WebBenchRefusal) as absent:
        lane.versions_of_run(probe, "image", tmp_path / "nowhere", pins)
    assert absent.value.code == "no-version"


# -- the free proof is not a campaign, and the smoke says so ------------------------------
def test_the_free_proof_runs_the_benchmark_cadence_and_declares_what_it_is():
    assert lane.PROOF_TASKS == lane.CADENCE
    assert lane.CADENCE == 5
    assert len(lane.TASKS) == lane.PROOF_TASKS
    document = lane.PROOF_BASIS
    assert document["paid_measurement"] is False
    assert document["qualifies"] == []
    assert "campaign" in document["note"]
    assert document["conversations_per_task"] == 1
