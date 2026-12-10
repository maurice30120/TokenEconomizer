"""Qualification refusals and review regressions, executed through the Docker gate."""
import json
import os
import subprocess
from concurrent.futures import ThreadPoolExecutor

import pytest

pytestmark = pytest.mark.docker_native


def test_live_qualification_preflight(pins, docker_bin):
    from te_bench import qualification as q

    row = q.load().preflight(q.Lane("vibe", "te_harness.docker_native", "native-session"),
                             binary=docker_bin)
    assert row.qualified and not row.campaign


def test_parallel_series_launches_reserve_distinct_state(series_root, pins, monkeypatch):
    from te_harness.docker_native import series as module

    monkeypatch.setattr(module, "_stamp", lambda: "same-second")
    def launch(_):
        return module.Series.launch(series_root, workload="parallel", pins=pins, log=lambda *a: None)
    with ThreadPoolExecutor(max_workers=8) as pool:
        series = list(pool.map(launch, range(16)))
    assert len({item.run_id for item in series}) == 16
    assert len({item.state_dir for item in series}) == 16
    assert all(not item.stock() for item in series)


@pytest.mark.parametrize("kind", ["native", "swebench"])
def test_cli_timeout_keeps_containers_and_diagnostics(pins, run_dir, repo, monkeypatch, kind):
    from te_harness.docker_native import NativeRefusal, NativeSession
    from te_harness.docker_native.swebench import SwebenchSession

    cls = NativeSession if kind == "native" else SwebenchSession
    session = cls(pins, run_dir, repo, image="unused", log=lambda *a: None)
    calls = []
    def docker(args, **kwargs):
        calls.append(args)
        raise subprocess.TimeoutExpired(args, 60)
    monkeypatch.setattr(session, "docker", docker)
    monkeypatch.setattr(session, "diagnostics", lambda *a: {"retained": True})
    with pytest.raises(NativeRefusal) as found:
        session._invoke_cli(["exec", session.name, "vibe"])
    assert found.value.code == "incomplete"
    session.finish()
    assert len(calls) == 1, "finish must not remove incomplete containers or their network"
    with open(os.path.join(run_dir, "incomplete.json")) as stream:
        assert json.load(stream)["phase"] == "cli"


def test_rebuilding_same_pins_uses_changed_context(pins, run_dir, docker_bin, monkeypatch):
    from te_harness.docker_native import image as module

    tag = f"te-qualification-cache:{os.getpid()}"
    monkeypatch.setattr(module, "image_tag", lambda p: tag)
    context = os.path.join(run_dir, "changed-context")
    os.makedirs(context)
    with open(os.path.join(context, "Dockerfile"), "w") as stream:
        stream.write(f"FROM {pins.base_image}\nCOPY marker /marker\n")
    monkeypatch.setattr(module, "build_context", lambda *a, **k: context)
    try:
        for value in ("first", "changed"):
            with open(os.path.join(context, "marker"), "w") as stream:
                stream.write(value)
            module.build_image(pins, run_dir, binary=docker_bin, log=lambda *a: None)
            done = module.docker(["run", "--rm", "--entrypoint", "cat", tag, "/marker"],
                                 binary=docker_bin)
            assert done.stdout == value
    finally:
        module.docker(["image", "rm", tag], binary=docker_bin, check=False)
