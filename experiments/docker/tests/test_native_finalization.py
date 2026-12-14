"""The completion gate under Docker: the fold's last write, and what a missed one costs (#152).

`plugin/fold.py::fold_locked` appends the ledger row, writes `folded.json`, and only **then**
re-reads `sessions/<session_id>.json` and marks it folded, before returning and releasing the
fold lock. The barrier used to accept the first three and remove the container -- so a container
could be destroyed with a write still to come.

These tests reproduce that window with a real container: a writer inside it lays the fold's
records down in the product's own order and holds the last write back, while the gate reads the
host's directories. Three things are asserted that a host-only test cannot see:

* the gate does not settle while the last write is outstanding, and does not return before the
  native process has made it;
* the container is **still running** when the gate returns (nothing was removed early), and the
  nominal path still removes it afterwards;
* a fold that never makes its last write is an explicit refusal whose state, diagnostics and
  container are all kept -- and a Code Memory fold that failed inside is reported as an error on a
  session that folded, never as a Code Memory that learned.

No model is called: this is the lane's free regression, and the writer stands in for the fold
rather than replacing the product's own.
"""
import json
import os
import time

import pytest

pytestmark = pytest.mark.docker_native

SESSION = "s-152"
KEY = "native-smoke-152"
# Longer than one poll of the gate (0.5 s) and long enough to observe from the host: the window
# the ticket names has to be visible, or the regression would pass by timing accident.
HOLD_S = 3.0
POLL_S = 0.1


def _json_text(document):
    return json.dumps(document, sort_keys=True)


def _session_record(session_id, repo, folded=None):
    record = {"session_id": session_id, "started": 1.0, "cwd": repo}
    if folded is not None:
        record["folded"] = folded
    return _json_text(record)


def _window_script(pins, session_id, repo, rows, folded, *, last_write=True, hold=HOLD_S):
    """A writer inside the container that follows `fold_locked`'s order, holding the last write.

    The order is the product's: the session record (the hooks write it at session start), the
    fold's ledger rows, `folded.json`, then -- after `hold` seconds -- that same record re-read
    and marked folded. That last write is the one #152 is about; `/state/fold-finished` is the
    writer's own statement that it made it.
    """
    home = f"{pins.state_home}/repos/{KEY}/vibe"
    ledger = "".join(f"cat >> {home}/ledger.jsonl <<'JSON'\n{_json_text(row)}\nJSON\n"
                     for row in rows)
    tail = (f"cat > {home}/sessions/{session_id}.json <<'JSON'\n"
            f"{_session_record(session_id, repo, folded=True)}\nJSON\n"
            f"echo done > {pins.state_home}/fold-finished\n") if last_write else ""
    return "\n".join([
        "set -e",
        f"mkdir -p {home}/sessions",
        f"cat > {home}/sessions/{session_id}.json <<'JSON'\n"
        f"{_session_record(session_id, repo, folded=False)}\nJSON",
        ledger.rstrip("\n") or "true",
        f"cat > {home}/folded.json <<'JSON'\n{_json_text(folded)}\nJSON",
        f"sleep {hold}",
        tail.rstrip("\n") or "true",
    ])


def _seed_export(run_dir, session_id=SESSION):
    """The CLI's own export, written on the host before the container starts (it exits first)."""
    root = os.path.join(run_dir, "exports", "session-1")
    os.makedirs(os.path.join(root, "session", "journal"), exist_ok=True)
    with open(os.path.join(root, "export.json"), "w", encoding="utf-8") as stream:
        stream.write(_json_text({"session_id": session_id, "outcome": "finished",
                                 "usage": {"input_tokens": 1200, "output_tokens": 300}}))


def _container(pins, run_dir, repo, image, docker_bin, slug, deadline):
    """A real session container -- the lane's own `docker run`, mounts and all -- and a session."""
    from te_harness.docker_native import NativeSession

    session = NativeSession(pins, run_dir, repo, image=image, binary=docker_bin, slug=slug,
                            deadline=deadline, log=lambda *a: None)
    for path in (session.exports_dir, session.vibe_dir, session.state_dir):
        os.makedirs(path, exist_ok=True)
    session._network_up()
    return session


def _running(session):
    done = session.docker(["inspect", "--format", "{{.State.Running}}", session.name],
                          check=False, timeout=120)
    return (done.stdout or "").strip() == "true"


def _exec(session, script):
    session.docker(["exec", "-d", session.name, "bash", "-lc", script], timeout=300)


def _await_window(session, session_id=SESSION, timeout=120):
    """Wait until the three historical indicators are there -- the window -- and no more.

    Only the markers are waited for: the fourth arrival is the last write, which the writer is
    holding back on purpose. If the host never sees the markers the test fails here rather than
    passing on a gate that had nothing to wait for.
    """
    deadline = time.time() + timeout
    while time.time() < deadline:
        seen = session.arrivals(session_id)
        if seen["fold"] and seen["save"] and seen["export"]:
            return seen
        time.sleep(POLL_S)
    raise AssertionError(f"the three markers never arrived: {session.arrivals(session_id)}")


def _tidy(session):
    session.docker(["rm", "-f", session.name], check=False, timeout=300)
    session.docker(["network", "rm", session.network], check=False, timeout=300)


def test_a_delayed_last_write_keeps_the_container_until_the_fold_has_finished(pins, image, repo,
                                                                             run_dir, docker_bin):
    """The ticket's regression: ledger and `folded.json` visible, last native write held back.

    The container must still be there when the barrier opens, and it must not open before the
    writer has made the write: both directions are asserted, so neither a gate that settles on
    the markers nor one that waits for a timeout can pass.
    """
    session = _container(pins, run_dir, repo, image, docker_bin, "t152-delayed-last-write",
                         deadline=120.0)
    _seed_export(run_dir)
    session._start_session_container()
    try:
        _exec(session, _window_script(pins, SESSION, pins.repo,
                                      [{"kind": "session", "session_id": SESSION,
                                        "input_tokens": 1200, "output_tokens": 300}],
                                      {SESSION: {"at": 2.0}}))
        seen = _await_window(session)
        assert seen["session"] is False, seen

        started = time.time()
        arrived = session._gate(SESSION)
        waited = time.time() - started

        assert all(arrived.values()), arrived
        assert arrived["session"] is True, arrived
        # It waited for the write, and for the writer to be done with it.
        assert waited >= HOLD_S * 0.9, (waited, HOLD_S)
        assert os.path.isfile(os.path.join(session.state_dir, "fold-finished")), \
            "the gate returned before the native writer finished"
        # ...and the container was still alive at that moment: nothing was removed early.
        assert _running(session), "the container was removed before finalisation was attested"
        assert session.incomplete is None

        # The nominal path then removes it, which is what a completed run does.
        session.finish()
        assert not _running(session), "a completed run must remove its container"
        assert os.path.isfile(os.path.join(session.state_dir, "repos", KEY, "vibe",
                                          "folded.json"))
    finally:
        _tidy(session)


def test_a_fold_that_never_makes_its_last_write_is_refused_and_everything_is_kept(
        pins, image, repo, run_dir, docker_bin):
    """The incomplete case: explicit failure, and state, diagnostics and container all kept."""
    from te_harness.docker_native import NativeRefusal

    session = _container(pins, run_dir, repo, image, docker_bin, "t152-incomplete", deadline=1.0)
    _seed_export(run_dir)
    session._start_session_container()
    try:
        _exec(session, _window_script(pins, SESSION, pins.repo,
                                      [{"kind": "session", "session_id": SESSION,
                                        "input_tokens": 1200, "output_tokens": 300}],
                                      {SESSION: {"at": 2.0}}, last_write=False, hold=600))
        _await_window(session)

        with pytest.raises(NativeRefusal) as found:
            session._gate(SESSION)
        assert found.value.code == "incomplete", str(found.value)
        assert "session" in str(found.value), str(found.value)

        with open(os.path.join(run_dir, "incomplete.json"), encoding="utf-8") as stream:
            kept = json.load(stream)
        assert kept["arrived"]["session"] is False, kept["arrived"]
        assert kept["arrived"]["fold"] is True, kept["arrived"]
        assert kept["diagnostics"]["session_id"] == SESSION, kept["diagnostics"]
        assert kept["diagnostics"]["state_files"], kept["diagnostics"]
        # The state is on the host, and the container is kept with it for post-mortem.
        assert os.path.isdir(os.path.join(session.state_dir, "repos", KEY, "vibe"))
        assert _running(session), "an incomplete run must keep its container"
        session.finish()
        assert _running(session), "finish() must remove nothing while the run is incomplete"
    finally:
        _tidy(session)


def test_a_code_memory_fold_error_is_reported_on_a_session_that_folded(pins, image, repo, run_dir,
                                                                     docker_bin):
    """AC3: an errored Code Memory fold is a **completed** fold that failed inside, and says so.

    Three sessions in one state home: one whose Code Memory step recorded
    `{"error": "code_memory fold failed"}`, one that folded Code Memory and proposed nothing, and one
    baseline row with no Code Memory at all. The writer names all three in `folded.json` and writes
    the record of the session this run was given, so the barrier is asserted on that one -- the id
    the gate reads -- while the other two are read from their own ledger rows. Only the first is
    an error. The baseline's record gains no Code Memory claim, which is what leaves a baseline
    arm's report exactly what it was.
    """
    from te_harness.docker_native import Export

    errored, clean, baseline = "s-152-error", "s-152-clean", "s-152-baseline"
    session = _container(pins, run_dir, repo, image, docker_bin, "t152-code_memory-fold",
                         deadline=60.0)
    session._start_session_container()
    try:
        rows = [
            {"kind": "session", "session_id": errored, "input_tokens": 1200, "output_tokens": 300,
             "code_memory": {"error": "code_memory fold failed"},
             "injection": {"optimizer_tokens": 0.0, "rendered_chars": 0}},
            {"kind": "session", "session_id": clean, "input_tokens": 1200, "output_tokens": 300,
             "code_memory": {"optimizer_tokens": 0.0},
             "injection": {"optimizer_tokens": 0.0, "shared_proposals": {
                 "native": {"proposed": 0, "admitted": 0},
                 "code_memory": {"proposed": 0, "admitted": 0, "rejected": {}}}}},
            {"kind": "session", "session_id": baseline, "input_tokens": 1200,
             "output_tokens": 300},
        ]
        _seed_export(run_dir, errored)
        _exec(session, _window_script(pins, errored, pins.repo, rows,
                                      {sid: {"at": 2.0} for sid in (errored, clean, baseline)},
                                      hold=0))
        # The barrier is what waits here, not a sleep: all four arrivals of this session.
        arrived = session._gate(errored)
        assert all(arrived.values()), arrived
        assert arrived["session"] is True, arrived
        # The other two folds are attested too -- `folded.json` names all three conversations.
        for sid in (clean, baseline):
            assert session.arrivals(sid)["fold"] is True, sid

        document = Export(pins, run_dir, errored, state=session.state_dir,
                          vibe=session.vibe_dir).as_dict()
        assert document["fold"]["session_folded"] is True, document["fold"]
        assert document["code_memory_fold"]["error"] == "code_memory fold failed", \
            document["code_memory_fold"]

        settled = Export(pins, run_dir, clean, state=session.state_dir,
                         vibe=session.vibe_dir).as_dict()
        assert settled["code_memory_fold"] == {"error": None, "proposed": 0, "admitted": 0}, \
            settled["code_memory_fold"]
        assert "code_memory_fold" not in Export(pins, run_dir, baseline, state=session.state_dir,
                                              vibe=session.vibe_dir).as_dict()
    finally:
        _tidy(session)
