"""One complete native Vibe session in a container (#140, design D1/D2/D4).

Every assertion below reads a file outside the container: the provider's request log, the
plugin's session record, the fold's marker, the save's ledger row, the fold's read digest, and
the CLI's own export. None of them replays the CLI's stdout, and none of them is satisfied by
the process having exited -- which is exactly the gap the ticket closes.

The read is a **real file of a real checkout** (`pkg/alpha.py`), and the proof asserted is the
one the plugin computed at read time (`sha256` of those bytes): that is what makes this a
native observation rather than a harness assertion.
"""
import hashlib
import json
import os

import pytest

pytestmark = pytest.mark.docker_native


def _read(path):
    with open(path, encoding="utf-8") as stream:
        return stream.read()


def test_one_native_session_reads_code_folds_saves_and_exports(pins, image, run_dir, repo):
    from te_harness.docker_native import NativeSession

    native = NativeSession(pins, run_dir, repo, image=image, log=lambda *a: None)
    export = native.run()
    document = export.write()

    # -- the request reached the provider, on the run's own network (design D2) -----------
    requests = export.requests()
    assert len(requests) >= 2, "the CLI made no model request"
    assert any("alpha.py" in json.dumps(r.get("messages") or []) for r in requests), \
        "the request never carried the file the session was to read"
    assert os.path.isfile(os.path.join(run_dir, "evidence", "requests.jsonl"))

    # -- the plugin's own session record, from the mount the plugin wrote it to -----------
    session = document["session"]
    assert session["vibe_home"] == pins.vibe_home, session
    assert session["cwd"] == pins.repo, session
    assert session["end_reason"] == "exit", session
    assert session["transcript"].startswith(f"{pins.vibe_home}/logs/session/unified/"), session
    assert session["transcript"].endswith(document["session_id"]), session

    # -- the fold: a marker naming the session, and the record it folded ------------------
    assert document["fold"]["folded"] is True, document["fold"]
    assert document["fold"]["entry"]["transcript"] == session["transcript"], document["fold"]
    # ...and the fold's own LAST write: `fold_locked` marks the session record folded only
    # after `folded.json`, which is the arrival the gate waits for before removing anything
    # (#152). The marker alone is written with a write still to come.
    assert document["fold"]["session_folded"] is True, document["fold"]

    # -- the save: one ledger row, with usage the fold actually counted ------------------
    row = document["save"]
    assert row and row["kind"] == "session" and row["session_id"] == document["session_id"]
    assert row["usage_status"] in ("complete", "partial"), row
    assert document["usage"]["tokens"] > 0, document["usage"]
    assert row["prompts"] == 1 and row["repo"] == "te/native-smoke", row

    # -- the read the native path observed: a proof of the real file's bytes --------------
    reads = [r for r in document["reads"] if r["path"] == "pkg/alpha.py"]
    assert reads, f"the native path observed no read: {document['reads']}"
    on_disk = hashlib.sha256(_read(os.path.join(repo, "pkg", "alpha.py")).encode()).hexdigest()
    assert reads[0]["sha256"] == on_disk, (reads[0], on_disk)
    assert reads[0]["session"] == document["session_id"], reads[0]

    # -- the export: the CLI's own account, written before removal -----------------------
    exported = document["export"]["export_json"]
    assert exported and exported["outcome"] == "finished", document["export"]
    assert exported["session_id"] == document["session_id"], exported
    assert exported["usage"]["input_tokens"] + exported["usage"]["output_tokens"] == \
        document["usage"]["tokens"], (exported["usage"], document["usage"])
    session_dir = document["export"]["session_dir"]
    assert os.path.isdir(os.path.join(session_dir, "journal")), os.listdir(session_dir)

    # -- the native trace itself, still on disk, with the CLI's checksummed journal ------
    trace = os.path.join(run_dir, "vibe", "logs", "session", "unified", document["session_id"])
    assert os.path.isfile(os.path.join(trace, "meta.json")), os.listdir(trace)
    meta = json.loads(_read(os.path.join(trace, "meta.json")))
    assert meta.get("end_time"), meta

    # -- attested configuration, read back rather than assumed (design D7) ---------------
    # `te config show` groups settings by mechanism; the values are the product's own defaults,
    # never lowered for the test (a cadence set to 1 would prove nothing about the default 3).
    config = document["plugin_config"]
    assert config["other"]["code_memory"] is True, config
    assert config["microskills"]["microskills"] == "off", config["microskills"]
    assert config["microskills"]["microskills_propose_every"] == 3, config["microskills"]
    assert config["other"]["mode"] == "auto", config["other"]
    assert not config["warnings"], config["warnings"]

    # -- the attestation itself ----------------------------------------------------------
    written = json.loads(_read(os.path.join(run_dir, "native-export.json")))
    assert written["pins_fingerprint"] == document["pins_fingerprint"]
    assert written["requests"] == len(requests)
    assert written["session_id"] == document["session_id"]

    # -- the nominal cleanup: the run's own containers are gone, and only after the export -
    on_daemon = native.docker(["ps", "-a", "--format", "{{.Names}}"],
                              check=False).stdout.split()
    assert native.name not in on_daemon, on_daemon
    assert native.provider.name not in on_daemon, on_daemon


def test_no_secret_reaches_an_image_layer_a_trace_or_an_argv(pins, image, docker_bin, run_dir):
    """Ticket #140: "sans … secret dans les images, traces ou arguments".

    The image is inspected for the environment variables a credential would arrive in, and
    the run's own trace of what it started is read back: the provider container's argv/env.
    A scripted provider needs no key, so finding one anywhere is a defect.
    """
    from te_harness.docker_native.image import docker

    inspected = json.loads(docker(["image", "inspect", image],
                                  binary=docker_bin).stdout)[0]
    env = inspected["Config"].get("Env") or []
    assert not [e for e in env if e.split("=")[0].endswith(("_API_KEY", "_TOKEN", "_SECRET"))], env
    history = json.dumps(inspected.get("History") or [])
    assert "API_KEY" not in history and "sk-" not in history, "a key reached a build step"

    from te_harness.docker_native import NativeSession
    session = NativeSession(pins, run_dir, run_dir + "/repo", image=image,
                            binary=docker_bin, log=lambda *a: None)
    started = session.container_env()
    assert not [k for k in started if k.endswith(("_API_KEY", "_TOKEN", "_SECRET"))], started
    assert all("sk-" not in v for v in started.values()), started
