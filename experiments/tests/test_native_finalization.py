"""The completion gate waits for the fold's LAST write (#152).

`tokeneconomizer/plugin/fold.py::fold_locked` appends the ledger row, then writes
`folded.json`, and only then re-reads `sessions/<session_id>.json` and sets `folded=true` on
it. The three indicators `NativeSession.arrivals()` used to wait for -- the session id in
`folded.json`, a ledger row with positive usage, the CLI's export -- are all in place *before*
that last write, so a container could be removed inside the window while the fold still had
one write to make.

These tests reproduce the window on the host (no daemon, no model call): the four records the
fold leaves are written in the product's own order, with the last one delayed, and the gate is
asserted not to settle before it. What needs a container -- that the container is still there
when the gate returns -- is `experiments/docker/tests/test_native_finalization.py`.

The proofs are read from files, and each is bound to the session id the run was given: another
session's flag never satisfies this one's gate.
"""
import json
import os
import sys
import threading
import time
import types

import pytest

_TESTS = os.path.dirname(os.path.abspath(__file__))
_EXPERIMENTS = os.path.dirname(_TESTS)
_REPO = os.path.dirname(_EXPERIMENTS)
for _p in (_REPO, _EXPERIMENTS):
    if _p not in sys.path:
        sys.path.insert(0, _p)

SESSION = "s-152"


def _pins():
    from te_harness.docker_native import load_pins
    return load_pins(os.path.join(_EXPERIMENTS, "docker", "pins.json"))


def _write(path, document):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as stream:
        json.dump(document, stream, indent=2, sort_keys=True)


def _append(path, record):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a", encoding="utf-8") as stream:
        stream.write(json.dumps(record, sort_keys=True) + "\n")


def _home(run_dir):
    """The plugin's state for the one repository of a run: `<state>/repos/<key>/vibe`."""
    return os.path.join(run_dir, "state", "repos", "native-smoke-152", "vibe")


def _session_record(run_dir, session_id=SESSION, folded=None):
    record = {"session_id": session_id, "started": 1.0, "cwd": "/workspace/repo"}
    if folded is not None:
        record["folded"] = folded
    _write(os.path.join(_home(run_dir), "sessions", f"{session_id}.json"), record)
    return record


def _ledger_row(run_dir, session_id=SESSION, **extra):
    row = {"kind": "session", "session_id": session_id, "repo": "te/native-smoke",
           "input_tokens": 1200, "output_tokens": 300, "effective_tokens": 1500.0}
    row.update(extra)
    _append(os.path.join(_home(run_dir), "ledger.jsonl"), row)
    return row


def _folded_marker(run_dir, session_id=SESSION):
    _write(os.path.join(_home(run_dir), "folded.json"),
           {session_id: {"at": 2.0, "transcript": f"/vibe/logs/session/unified/{session_id}"}})


def _cli_export(run_dir, session_id=SESSION):
    root = os.path.join(run_dir, "exports", "session-1")
    _write(os.path.join(root, "export.json"), {"session_id": session_id, "outcome": "finished",
                                               "usage": {"input_tokens": 1200,
                                                         "output_tokens": 300}})
    os.makedirs(os.path.join(root, "session", "journal"), exist_ok=True)


def _session(run_dir, deadline=5.0):
    """A `NativeSession` for the gate alone: no container, and its docker calls are stubbed."""
    from te_harness.docker_native import NativeSession

    session = NativeSession(_pins(), str(run_dir), os.path.join(run_dir, "repo"),
                            deadline=deadline, log=lambda *a: None, slug="t152-finalization")
    # The gate's diagnostics run `docker logs`; the offline suite has no daemon, on purpose.
    session.docker = lambda *a, **k: types.SimpleNamespace(returncode=0, stdout="", stderr="")
    return session


def _window(run_dir, session_id=SESSION):
    """Everything the fold writes BEFORE its last write -- the window of #152."""
    _session_record(run_dir, session_id, folded=False)
    _ledger_row(run_dir, session_id)
    _folded_marker(run_dir, session_id)
    _cli_export(run_dir, session_id)


def test_the_markers_alone_are_not_the_end_of_the_fold(tmp_path):
    """The window reproduced: ledger, `folded.json` and the export are there, the fold is not.

    `folded.json` is written *before* the session record's own flag, so all three historical
    indicators are satisfied while the fold still has its last write to make.
    """
    _window(tmp_path)
    seen = _session(tmp_path).arrivals(SESSION)

    assert seen["fold"] is True and seen["save"] is True and seen["export"] is True, seen
    assert seen["session"] is False, seen
    assert not all(seen.values()), "the markers alone must not satisfy the gate"


def test_the_gate_returns_only_once_the_folds_last_write_has_landed(tmp_path):
    """The regression: the last native write is delayed, and the gate refuses to settle on it.

    A gate that still accepted the three markers would return before the delay elapsed; the
    ordering assertion is what makes this a regression test rather than a shape check.
    """
    _window(tmp_path)
    session = _session(tmp_path, deadline=10.0)
    delay = 1.2
    landed = []

    def writer():
        time.sleep(delay)
        _session_record(tmp_path, SESSION, folded=True)
        landed.append(time.time())

    threading.Thread(target=writer, daemon=True).start()
    started = time.time()
    seen = session._gate(SESSION)
    returned = time.time()

    assert landed, "the gate returned before the fold made its last write"
    assert landed[0] <= returned, (landed, returned)
    assert returned - started >= delay * 0.9, (returned - started, delay)
    assert all(seen.values()), seen
    assert session.incomplete is None


def test_a_fold_that_never_makes_its_last_write_is_refused_and_kept(tmp_path):
    """No last write means no completed fold: explicit refusal, state and diagnostics kept."""
    from te_harness.docker_native import NativeRefusal

    _window(tmp_path)
    session = _session(tmp_path, deadline=0.6)

    with pytest.raises(NativeRefusal) as found:
        session._gate(SESSION)
    assert found.value.code == "incomplete", str(found.value)
    assert "session" in str(found.value), str(found.value)

    with open(os.path.join(tmp_path, "incomplete.json"), encoding="utf-8") as stream:
        kept = json.load(stream)
    assert kept["session_id"] == SESSION, kept
    assert kept["arrived"]["session"] is False, kept["arrived"]
    assert kept["arrived"]["fold"] is True and kept["arrived"]["save"] is True, kept["arrived"]
    assert kept["diagnostics"]["session_id"] == SESSION, kept["diagnostics"]
    assert os.path.isdir(os.path.join(tmp_path, "state")), "state must be kept on expiry"
    # ...and the containers are kept with it: `finish` removes nothing while `incomplete` is set.
    assert session.incomplete is not None


def test_another_session_s_flag_does_not_satisfy_this_one(tmp_path):
    """A Series folds several sessions: the proof must name the one the run was given."""
    _window(tmp_path)
    _session_record(tmp_path, "s-other", folded=True)

    seen = _session(tmp_path).arrivals(SESSION)
    assert seen["session"] is False, seen
    assert not all(seen.values())
    # The same set of files answers `True` for the session the flag names: it is the id, not
    # the presence of a flag somewhere in the state, that the fourth arrival reads.
    assert _session(tmp_path).arrivals("s-other")["session"] is True


# -- the Code Memory fold's own outcome ---------------------------------------------------------
# `fold_locked` keeps going when Code Memory cannot: it records `{"error": "code_memory fold
# failed"}` on the session's ledger row, and the shared proposer records
# `counts.code_memory.error` when its own save failed. A session that legitimately proposed and
# admitted nothing is NOT an error, and a baseline row carries no Code Memory at all.
def _code_memory_fold(row):
    from te_harness.docker_native.export import code_memory_fold
    return code_memory_fold(row)


def test_a_code_memory_fold_error_is_not_a_completed_fold():
    """The Code Memory step's exception is on the row, and the session is folded regardless."""
    state = _code_memory_fold({"kind": "session", "code_memory": {"error": "code_memory fold failed"},
                             "injection": {"optimizer_tokens": 0.0}})
    assert state["error"] == "code_memory fold failed", state
    assert state["proposed"] is None and state["admitted"] is None, state


def test_a_proposal_the_shared_tick_could_not_save_is_a_code_memory_error():
    """The second internal failure: the tick ran, and its Code Memory half was not saved."""
    state = _code_memory_fold({
        "kind": "session", "code_memory": {"optimizer_tokens": 0.0},
        "injection": {"optimizer_tokens": 12.5, "shared_proposals": {
            "native": {"proposed": 1, "admitted": 1, "dropped_by_cap": 0, "rejected": {}},
            "code_memory": {"proposed": 2, "admitted": 0, "dropped_by_cap": 0, "rejected": {},
                          "error": "proposal not saved"}}}})
    assert state["error"] == "proposal not saved", state
    assert state["proposed"] == 2 and state["admitted"] == 0, state


def test_a_complete_fold_with_no_proposal_or_admission_is_not_an_error():
    """A legitimate session: Code Memory folded it and proposed nothing. That is not a failure."""
    state = _code_memory_fold({
        "kind": "session", "code_memory": {"optimizer_tokens": 0.0},
        "injection": {"optimizer_tokens": 0.0, "rendered_chars": 0, "shared_proposals": {
            "native": {"proposed": 0, "admitted": 0, "dropped_by_cap": 0, "rejected": {}},
            "code_memory": {"proposed": 0, "admitted": 0, "dropped_by_cap": 0, "rejected": {}}}}})
    assert state["error"] is None, state
    assert state["proposed"] == 0 and state["admitted"] == 0, state


def test_the_baseline_row_gains_no_code_memory_claim():
    """The product leaves the key off when Code Memory folded nothing; so does this reader."""
    assert _code_memory_fold({"kind": "session", "input_tokens": 1200, "output_tokens": 300}) is None
    assert _code_memory_fold({"kind": "session",
                            "injection": {"optimizer_tokens": 0.0, "rendered_chars": 120}}) is None
    assert _code_memory_fold({}) is None
    assert _code_memory_fold(None) is None


def test_the_export_states_the_code_memory_fold_it_read(tmp_path):
    """The attestation's own view: one arm's row names the error, the other's names nothing."""
    from te_harness.docker_native import Export

    run_dir = str(tmp_path)
    _window(run_dir)
    export = Export(_pins(), run_dir, SESSION, state=os.path.join(run_dir, "state"))

    baseline = export.as_dict()
    assert "code_memory_fold" not in baseline, baseline.get("code_memory_fold")

    os.remove(os.path.join(_home(run_dir), "ledger.jsonl"))
    _ledger_row(run_dir, code_memory={"error": "code_memory fold failed"},
                injection={"optimizer_tokens": 0.0})
    errored = export.as_dict()["code_memory_fold"]
    assert errored["error"] == "code_memory fold failed", errored


def test_the_export_records_the_actual_cli_version_without_rewriting_history(tmp_path):
    """New runs carry their binary's label; old exports keep their historical shape."""
    from te_harness.docker_native import Export

    run_dir = str(tmp_path)
    _window(run_dir)
    current = Export(_pins(), run_dir, SESSION, state=os.path.join(run_dir, "state"),
                     cli_version="vibe 3.2.4").as_dict()
    assert current["cli"] == {"channel": "latest", "version": "vibe 3.2.4"}

    historical = Export(_pins(), run_dir, SESSION,
                        state=os.path.join(run_dir, "state")).as_dict()
    assert "cli" not in historical


def test_the_native_session_reads_and_validates_the_container_s_cli_version(tmp_path):
    """The version is evidence from the binary, and a prerelease label is not stable evidence."""
    from te_harness.docker_native import NativeRefusal

    session = _session(tmp_path)
    calls = []

    def stable(args, **kwargs):
        calls.append(args)
        return types.SimpleNamespace(returncode=0, stdout="vibe 3.2.4\n", stderr="")

    session.docker = stable
    assert session.read_cli_version() == "vibe 3.2.4"
    assert calls[0][-2:] == ["vibe", "--version"]

    session.docker = lambda *args, **kwargs: types.SimpleNamespace(
        returncode=0, stdout="vibe 3.2.4-rc1\n", stderr="")
    with pytest.raises(NativeRefusal) as found:
        session.read_cli_version()
    assert found.value.code == "no-version"


# -- the benchmark's own verdict -------------------------------------------------------------
# A folded session is not a Code Memory that learned. The arm document states the Code Memory
# fold's own outcome per conversation, and the report refuses to be written as a learning
# proof while one of them failed inside.
def _arm_document(code_memory_fold=None, delivered=True):
    """The smallest arm document `require_attested` can judge, for the Code Memory-fold rule."""
    return {"arms": {"code-memory-only": {
        "configuration": {"effective": {"code_memory": True, "microskills": "off"}},
        "trace": {"sessions": [{"label": "01"}]},
        "expected_delivery": ["code_memory"],
        "delivered": {"facts": False, "code_memory": delivered},
        "cost": {"basis": {"paid_measurement": False}},
        "code_memory_fold": code_memory_fold or {},
    }}}


def test_the_arm_states_which_conversations_folded_code_memory_in_error():
    """Per arm: how many conversations folded Code Memory, and which of them failed inside."""
    from te_harness.docker_native import arms as arms_mod

    run = arms_mod.ArmRun("code-memory-only", None)
    state = run.code_memory_fold([
        {"label": "01", "save": {"code_memory": {"optimizer_tokens": 0.0},
                                 "injection": {"shared_proposals": {"code_memory": {
                                     "proposed": 0, "admitted": 0}}}}},
        {"label": "02", "save": {"code_memory": {"error": "code_memory fold failed"}}},
        {"label": "03", "save": {"input_tokens": 10, "output_tokens": 2}},
    ])
    assert state["sessions"] == 2, state
    assert state["errors"] == [{"label": "02", "error": "code_memory fold failed"}], state
    assert state["proposed"] == 0 and state["admitted"] == 0, state


def test_an_errored_code_memory_fold_is_written_and_carried_by_the_verdict():
    """AC3, and #152's own words: keep the native fallback, let the VERDICT report the error.

    `require_attested` gates what an arm cannot prove (no configuration, no trace, no expected
    delivery). A fold that died inside is not that: `fold_locked` keeps going on purpose, the
    session is folded anyway, and refusing to write the report would hide the very run that
    shows it. The report is written and the arm's verdict names the error, its conversation and
    the code -- distinctly from a fold that completed with nothing to propose.
    """
    from te_harness.docker_native.arms import ArmRun, _fold_verdict, require_attested

    errored = {"sessions": 2, "proposed": 0, "admitted": 0,
               "errors": [{"label": "02", "error": "code_memory fold failed"}]}
    document = _arm_document(errored)
    assert require_attested(document) is True, "the report is written, and the verdict speaks"
    verdict = _fold_verdict(errored)
    assert verdict["code"] == "code-memory-fold-error", verdict
    # The arm's own document carries it: read from the ledger rows, not from the caller's dict.
    run = ArmRun("code-memory-only", None)
    arm = run.code_memory_fold([
        {"label": "01", "save": {"code_memory": {"optimizer_tokens": 0.0}}},
        {"label": "02", "save": {"code_memory": {"error": "code_memory fold failed"}}},
    ])
    assert arm["verdict"] == verdict, arm["verdict"]
    assert verdict["learning_evidence"] is False
    assert verdict["outcome"] == "error", verdict
    assert "02" in verdict["detail"] and "code_memory fold failed" in verdict["detail"], verdict


def test_a_fold_that_completed_with_nothing_to_propose_is_not_an_error_either():
    """The distinction #152 asks for: an error, and a legitimate silence, are two verdicts."""
    from te_harness.docker_native.arms import _fold_verdict

    silent = _fold_verdict({"sessions": 2, "proposed": 0, "admitted": 0, "errors": []})
    failed = _fold_verdict({"sessions": 2, "proposed": 0, "admitted": 0,
                            "errors": [{"label": "02", "error": "code_memory fold failed"}]})
    assert silent["code"] == "code-memory-fold-complete-no-proposal", silent
    assert failed["code"] == "code-memory-fold-error", failed
    assert silent["code"] != failed["code"]
    assert silent["learning_evidence"] is False and failed["learning_evidence"] is False
    completed = _fold_verdict({"sessions": 2, "proposed": 4, "admitted": 1, "errors": []})
    assert completed["code"] == "code-memory-fold-complete", completed
    assert completed["learning_evidence"] is True


def test_an_arm_that_folded_no_code_memory_at_all_gains_no_claim():
    """The baseline's verdict: nothing folded, so nothing is claimed and nothing is wrong."""
    from te_harness.docker_native.arms import _fold_verdict

    verdict = _fold_verdict({"sessions": 0, "proposed": None, "admitted": None, "errors": []})
    assert verdict["code"] == "code-memory-fold-absent", verdict
    assert verdict["learning_evidence"] is False


def test_a_complete_fold_without_admission_is_still_attestable():
    """The other half of AC3: nothing proposed, nothing admitted, nothing wrong."""
    from te_harness.docker_native.arms import require_attested

    assert require_attested(_arm_document({"sessions": 2, "proposed": 0, "admitted": 0,
                                           "errors": []})) is True


def test_the_baseline_arm_is_judged_exactly_as_before():
    """AC3: an arm with no Code Memory fold at all gains no claim and no error."""
    from te_harness.docker_native.arms import require_attested

    document = _arm_document({"sessions": 0, "proposed": None, "admitted": None, "errors": []})
    assert require_attested(document) is True
    document["arms"]["code-memory-only"]["code_memory_fold"] = None
    assert require_attested(document) is True


def test_the_rendering_states_the_code_memory_fold_and_names_an_error():
    """What a reader of the report sees: the fold's outcome, and an error named as such."""
    from te_harness.docker_native.arms import render

    clean = render(_arm_document({"sessions": 2, "proposed": 4, "admitted": 1, "errors": []}))
    assert "**Code Memory fold**" in clean and "0 in error" in clean, clean[-800:]
    assert "admitted 1 of 4 proposed" in clean, clean[-800:]
    errored = render(_arm_document({"sessions": 2, "proposed": 0, "admitted": 0, "errors": [
        {"label": "02", "error": "code_memory fold failed"}]}))
    assert "1 in error" in errored, errored[-800:]
    assert "02: code_memory fold failed" in errored, errored[-800:]
    assert "NOT learning evidence" in errored, errored[-800:]


def test_the_run_book_documents_the_proof_and_what_it_cannot_show():
    """AC4: the proof and its limits are in the benchmark's run book, not only in the code.

    A reader of `experiments/README.md` has to be able to see which record the barrier waits for,
    that it is a file rather than a process, that a folded session is not a learned Code Memory, and
    that an errored Code Memory fold is reported rather than counted as learning.
    """
    readme = os.path.join(_EXPERIMENTS, "README.md")
    with open(readme, encoding="utf-8") as stream:
        text = stream.read()
    assert "the fold's last write (#152)" in text, readme
    assert "sessions/<session_id>.json` carrying `folded: true" in text, readme
    for limit in ("It is a file, not a process", "It proves finalisation, not learning",
                  "A fold that dies inside the window is a refusal, not a pass",
                  "is reported, and is not learning evidence", "code-memory-fold-error"):
        assert limit in text, (limit, readme)
