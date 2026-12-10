"""Every way the lane must refuse instead of running (#140, design D5).

One test per prerequisite the ticket names -- no docker, no plugin install, unregistered hooks,
a state root that is not a mount, no native trace -- because each of them, left unrefused, is a
run that reports success having proved nothing. Each asserts the refusal's **code**, so the
prose can change without the guarantee drifting.
"""
import json
import os

import pytest

pytestmark = pytest.mark.docker_native


def test_no_docker_is_refused_by_name(tmp_path):
    from te_harness.docker_native import NativeRefusal, require_docker

    fake = tmp_path / "docker"
    fake.write_text("#!/bin/sh\necho 'Cannot connect to the Docker daemon' >&2\nexit 1\n")
    fake.chmod(0o755)
    with pytest.raises(NativeRefusal) as found:
        require_docker(str(fake))
    assert found.value.code == "no-docker"
    assert "no docker" in str(found.value)

    with pytest.raises(NativeRefusal) as absent:
        require_docker(str(tmp_path / "not-a-binary"))
    assert absent.value.code == "no-docker"


def test_no_plugin_install_is_refused(pins, image, run_dir, docker_bin, tmp_path):
    from te_harness.docker_native import (
        NativeRefusal,
        NativeSession,
        require_plugin_install,
        seed_plugin_install,
    )

    bare = tmp_path / "no-plugin"
    (bare / "vibe" / "plugins").mkdir(parents=True)
    with pytest.raises(NativeRefusal) as found:
        require_plugin_install(str(bare / "vibe" / "plugins" / "tokeneconomizer"))
    assert found.value.code == "no-plugin"

    # And the install the run would mount, missing its manifest: the run refuses rather than
    # starting a container Vibe would load no plugin into.
    seeded = seed_plugin_install(image, pins, str(run_dir), binary=docker_bin)
    require_plugin_install(seeded)
    os.remove(os.path.join(seeded, "plugin.json"))
    session = NativeSession(pins, str(run_dir), os.path.join(run_dir, "repo"), image=image,
                            install=seeded, binary=docker_bin, log=lambda *a: None)
    with pytest.raises(NativeRefusal) as inside:
        session.run()
    assert inside.value.code == "no-plugin", str(inside.value)


def test_unregistered_hooks_are_refused(pins, image, run_dir, docker_bin):
    from te_harness.docker_native import (
        NativeRefusal,
        hook_types,
        require_hooks,
        seed_plugin_install,
    )

    seeded = seed_plugin_install(image, pins, str(run_dir), binary=docker_bin)
    hooks = os.path.join(seeded, "ai.mistral.vibe", "hooks.toml")
    assert hook_types(hooks) == ("session_start", "pre_agent", "post_tool", "post_agent",
                                "session_end"), hook_types(hooks)
    require_hooks(seeded)

    # Remove the post_tool registration: the learning lane would go silent, so the run cannot
    # start. This is the negative the ticket names ("unregistered hooks").
    with open(hooks, encoding="utf-8") as stream:
        text = stream.read()
    kept = [block for block in text.split("[[hooks]]") if 'type = "post_tool"' not in block]
    with open(hooks, "w", encoding="utf-8") as stream:
        stream.write("[[hooks]]".join(kept))
    assert "post_tool" not in hook_types(hooks)
    with pytest.raises(NativeRefusal) as found:
        require_hooks(seeded)
    assert found.value.code == "unregistered-hooks"
    assert "post_tool" in str(found.value)

    # The same defect through the lane's own path: the run refuses and builds nothing else.
    with open(hooks, "w", encoding="utf-8") as stream:
        stream.write(text.replace('type = "post_tool"', 'type = "post_tool_disabled"'))
    from te_harness.docker_native import NativeSession
    session = NativeSession(pins, str(run_dir), os.path.join(run_dir, "repo"), image=image,
                            install=seeded, binary=docker_bin, log=lambda *a: None)
    with pytest.raises(NativeRefusal) as inside:
        session.run()
    assert inside.value.code == "unregistered-hooks", str(inside.value)


def test_a_state_root_that_is_not_a_mount_is_refused(pins, image, run_dir, docker_bin):
    """The failure that looks like success: the plugin writes into the container's own layer."""
    from te_harness.docker_native import NativeRefusal, require_mount
    from te_harness.docker_native.image import docker

    host = os.path.join(run_dir, "not-mounted-state")
    os.makedirs(host, exist_ok=True)
    name = "te-not-a-mount"
    docker(["rm", "-f", name], binary=docker_bin, check=False)
    docker(["run", "-d", "--name", name, "--entrypoint", "bash", image, "-lc", "sleep 600"],
           binary=docker_bin)
    try:
        # The container carries no mount at all: the probe written on the host is not there.
        with pytest.raises(NativeRefusal) as found:
            require_mount(lambda args, **kw: docker(args, binary=docker_bin, **kw),
                          name, pins.state_home, host)
        assert found.value.code == "not-a-mount"
        assert "not a mount" in str(found.value)
    finally:
        docker(["rm", "-f", name], binary=docker_bin, check=False)

    # A positive control: the same probe on a real mount passes.
    docker(["rm", "-f", name], binary=docker_bin, check=False)
    docker(["run", "-d", "--name", name, "--entrypoint", "bash",
            "-v", f"{host}:/state", image, "-lc", "sleep 600"], binary=docker_bin)
    try:
        assert require_mount(lambda args, **kw: docker(args, binary=docker_bin, **kw),
                             name, "/state", host) is True
    finally:
        docker(["rm", "-f", name], binary=docker_bin, check=False)


def test_no_native_trace_is_refused(pins, run_dir):
    from te_harness.docker_native import NativeRefusal, require_native_trace

    os.makedirs(os.path.join(run_dir, "state", "repos", "native-smoke-deadbeef", "vibe",
                             "sessions"), exist_ok=True)
    record = {"session_id": "s-1", "vibe_home": "/vibe",
              "transcript": "/vibe/logs/session/unified/s-1"}
    with open(os.path.join(run_dir, "state", "repos", "native-smoke-deadbeef", "vibe",
                           "sessions", "s-1.json"), "w", encoding="utf-8") as stream:
        json.dump(record, stream)
    with pytest.raises(NativeRefusal) as found:
        require_native_trace(pins, str(run_dir), "s-1")
    assert found.value.code == "no-native-trace"
    assert "no native trace" in str(found.value)

    # The record with no transcript at all is the same refusal, for the same reason.
    record.pop("transcript")
    with open(os.path.join(run_dir, "state", "repos", "native-smoke-deadbeef", "vibe",
                           "sessions", "s-1.json"), "w", encoding="utf-8") as stream:
        json.dump(record, stream)
    with pytest.raises(NativeRefusal) as bare:
        require_native_trace(pins, str(run_dir), "s-1")
    assert bare.value.code == "no-native-trace"


def test_an_expired_deadline_keeps_state_and_writes_incomplete(pins, image, run_dir, repo,
                                                              docker_bin, monkeypatch):
    """Design D4: on expiry, keep state and diagnostics, write incomplete.json, fail."""
    from te_harness.docker_native import NativeRefusal, NativeSession

    monkeypatch.setenv("TE_NATIVE_KEEP", "1")
    session = NativeSession(pins, str(run_dir), repo, image=image, binary=docker_bin,
                            deadline=1.0, log=lambda *a: None)
    # The gate is what expires: the CLI is made to report a session it never folds.
    monkeypatch.setattr(NativeSession, "arrivals",
                        lambda self, sid: {"fold": False, "save": False, "export": False})
    with pytest.raises(NativeRefusal) as found:
        session.run()
    assert found.value.code == "incomplete", str(found.value)

    with open(os.path.join(run_dir, "incomplete.json"), encoding="utf-8") as stream:
        kept = json.load(stream)
    assert kept["arrived"] == {"fold": False, "save": False, "export": False}
    assert kept["diagnostics"]["session_id"], kept
    assert os.path.isdir(os.path.join(run_dir, "state")), "state must be kept on expiry"
    assert kept["diagnostics"]["export_files"] is not None
    # The containers were kept for post-mortem, not removed before the export.
    from te_harness.docker_native.image import docker
    alive = docker(["ps", "-a", "--format", "{{.Names}}"], binary=docker_bin).stdout.split()
    assert session.name in alive, alive
    assert session.provider.name in alive, alive
    # ...and the test leaves nothing behind: a suite that leaks containers is its own defect.
    for name in (session.name, session.provider.name):
        docker(["rm", "-f", name], binary=docker_bin, check=False)
    docker(["network", "rm", session.network], binary=docker_bin, check=False)
    assert not [n for n in docker(["ps", "-a", "--format", "{{.Names}}"],
                                  binary=docker_bin).stdout.split()
                if n.startswith(f"te-{session.run_id}")], "containers leaked"
