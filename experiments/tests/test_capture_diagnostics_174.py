"""What the harness actually has for a read-time capture, stated on the task row (#174).

#138/#190 give Code Memory one evidence path: the hook proves what a tool result showed at the
instant it returned (`code_memory.capture.record`), and the fold reads that record instead of the
disk (`observation._recovered`). #166 could not say what happened on a task, though. A row carried
the paid proposer cost, the admission ledger and the delivered characters, and nothing about the
capture or the fold -- so a task with no eligible read, a task whose captures the wiring never
took, a task whose capture was refused by name and a task whose observation the digest dropped
all read the same, and the report had to be written by hand from a grab-bag of symptoms.

The row now carries `code_memory -> capture`: the observations the lane proved (whole and assembled
apart, since a declaration read in pieces is the same evidence as one read whole), the refusals by
the product's own reason, the one state that says WHICH of those cases the task is, and the limits
of the counters it was read from. Its other half is `code_memory -> delivery` (same ticket): what the
task's CALLS were given, by case -- `delivered`, `no-mention`, `nothing-injectable`,
`allowance-spent`, `unattributable`, and N/A when no call reached the relay at all. It is deliberately separate from `code_memory -> ledger` (what
admission did) and from `cards_injected` (what delivery did after a mention): a capture that folded
into an observation is evidence, never a delivery, and the two are read apart.

Nothing here runs an agent, a container or a model: one attested Vibe attempt, the harness's own
`record_capture` seam, the product's fold, and the row it writes.
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.join(os.path.dirname(HERE), "scripts")
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)

import replay_readtime_captures as replay                            # noqa: E402

from fixtures import unified_session                                 # noqa: E402
from te_bench.arms import ARMS                                       # noqa: E402
from te_bench.code_memory_stage import CodeMemoryStage                  # noqa: E402

# Three declarations, so a window can hold exactly one of them: `beta` is lines 9 to 12.
SOURCE = ("import os\n"
          "\n"
          "\n"
          "def alpha(value):\n"
          "    \"\"\"First.\"\"\"\n"
          "    return value + 1\n"
          "\n"
          "\n"
          "def beta(value):\n"
          "    \"\"\"Second, and the one this lane learns.\"\"\"\n"
          "    total = value * 2\n"
          "    return total\n"
          "\n"
          "\n"
          "def gamma(value):\n"
          "    \"\"\"Third.\"\"\"\n"
          "    return value - 1\n")

BETA = ("def beta(value):\n"
        "    \"\"\"Second, and the one this lane learns.\"\"\"\n"
        "    total = value * 2\n"
        "    return total")

BETA_HEAD = ("def beta(value):\n"
             "    \"\"\"Second, and the one this lane learns.\"\"\"")

BETA_TAIL = ("    total = value * 2\n"
             "    return total")


# ---- the harness, without the harness ------------------------------------------------------
def _tree(tmp_path, source=SOURCE, name="source.py"):
    tree = tmp_path / "tree"
    tree.mkdir(parents=True, exist_ok=True)
    (tree / name).write_text(source)
    return tree


def _effect(call_id, command, stdout):
    """One settled shell call as the session's own projection records it."""
    return {"type": "effect", "toolCallId": call_id,
            "detail": {"kind": "tool", "toolName": "file_system.bash",
                       "input": {"command": command}},
            "state": {"status": "completed",
                      "output": {"type": "success", "content": [],
                                 "structured_content": {"command": command, "returncode": 0,
                                                         "stderr": "", "stdout": stdout,
                                                         "timed_out": False,
                                                         "was_truncated": False}}}}


def _payload(effect, sid):
    """A projection entry as the `post_tool` payload Vibe's hook receives for it -- the shape
    `tests/fixtures/vibe/post_tool.json` records, prepared by the host's own `prepare`."""
    return replay.post_tool({"name": effect["detail"]["toolName"],
                             "tool_call_id": effect["toolCallId"],
                             "input": effect["detail"]["input"],
                             "status": effect["state"]["status"],
                             "structured": effect["state"]["output"]["structured_content"]}, sid)


def _session(calls, prompt, tree, tmp_path):
    """One finished native Vibe session whose settled shell calls returned `calls`.

    `calls` pairs each call id with the command and the stdout the tool showed; the messages and
    the effects are the two shapes the host writes and `trace.vibe` reads.
    """
    entries = [{"message": {"role": "user", "content": [{"type": "text", "text": prompt}]}}]
    effects = []
    for call_id, command, stdout in calls:
        entries.append({"message": {"role": "assistant", "content": [
            {"type": "tool_call", "id": call_id, "name": "bash",
             "arguments": {"raw": json.dumps({"command": command})}}]}})
        entries.append({"message": {"role": "tool", "content": [{"type": "text", "text": ""}],
                                    "tool_call_id": call_id, "outcome": "success"}})
        effects.append(_effect(call_id, command, stdout))
    return unified_session(str(tmp_path / "session"), entries, effects, sid="s1", cwd=str(tree))


def _folded(tmp_path, source=SOURCE, calls=None, prompt="what does beta do?", capture=True,
            lost=False, frozen=False, stage=None):
    """One task through the stage: the attested attempt, the hook, the fold, and the row.

    Returns `(stage, srow)`. `capture=False` runs a task whose results the channel never relayed
    (`record_capture` is the seam a wiring has to call); `lost` arms the store and then removes
    it, which is the harness's own diagnostic of a capture the wiring LOST (`capture-lost`).
    """
    tree = _tree(tmp_path, source)
    calls = calls if calls is not None else [("call_1", "sed -n '9,12p' source.py", BETA + "\n")]
    session = _session(calls, prompt, tree, tmp_path)
    stage = stage or CodeMemoryStage(ARMS["code-memory-only"].cfg().code_memory, "django/django",
                                    str(tmp_path / "cell"), fresh=True, runner=None,
                                    optimizer_model="agent", agent="vibe", frozen=frozen)
    task = {"instance_id": "django__django-7530"}
    stage.run_kwargs(task)
    stage.attest_attempt(attempt_id="attempt-1", index=1, root=str(tree),
                         transcript=str(session))
    if capture:
        for effect in json.loads((tmp_path / "session" / "chunks" / "projection.json").read_text()):
            stage.record_capture(_payload(effect, "s1"))
    if lost:
        from tokeneconomizer.code_memory import capture as _capture
        _capture.discard(_capture.session_dir(stage.store, "attempt-1"))
    srow = {}
    stage.after_task(task, {}, str(tmp_path / "run"), srow)
    return stage, srow


def _capture(srow):
    return srow["code_memory"]["capture"]


# ---- the positive half: a declaration the hook proved reaches the row ----------------------
def test_a_declaration_a_shell_printed_reaches_the_row_as_an_attested_symbol(tmp_path):
    """The tracer of #174's first half: one shell result whose text the hook located at read time
    becomes ONE symbolic observation of `beta`, and the task row states it -- the symbol it was
    proved on, the unit counted, and the digest it reached.

    The capture half says nothing about admission or about delivery: those keep their own keys,
    which is what lets a report read "folded" apart from "taken" and from "given to a call".
    """
    stage, srow = _folded(tmp_path)
    capture = _capture(srow)
    assert capture["unit"] == "observation"
    assert capture["state"] == "observed"
    assert (capture["observations"], capture["whole"], capture["assembled"],
            capture["fragments"]) == (1, 1, 0, 0)
    assert capture["symbols"] == ["beta"]
    assert capture["refused"] == {} and capture["hook_refusals"] == {}
    assert capture["captures"] == 1
    assert capture["digest"]["reads"] == 1 and capture["digest"]["retained"] == 1
    assert capture["digest"]["evicted"] == 0
    # Separation: the capture half is not the admission half and not the delivery half.
    assert "admitted" not in capture and "cards" not in capture
    assert srow["code_memory"]["ledger"]["per_task"]["admitted"] == 0
    assert srow["code_memory"]["cards_injected"] == 0
    # What the fold holds is the declaration the capture stated, not the file it sits in.
    (entry,) = stage.code_memory.digest.view()["excerpts"]
    assert entry["path"] == "source.py" and entry["symbols"] == ["beta"]


def test_a_declaration_two_results_showed_in_pieces_is_reported_as_assembled(tmp_path):
    """An assembled observation is counted apart from a whole one, because the two prove the same
    declaration by different evidence: two windows of one version, weighed as pieces."""
    calls = [("call_1", "sed -n '9,10p' source.py", BETA_HEAD + "\n"),
             ("call_2", "sed -n '11,12p' source.py", BETA_TAIL + "\n")]
    _stage, srow = _folded(tmp_path, calls=calls)
    capture = _capture(srow)
    assert capture["state"] == "observed"
    assert (capture["observations"], capture["whole"], capture["assembled"],
            capture["fragments"]) == (1, 0, 1, 2)
    assert capture["symbols"] == ["beta"]
    assert capture["captures"] == 2 and capture["refused"] == {}


# ---- the four cases the ticket exists to tell apart ----------------------------------------
def test_a_task_with_no_eligible_read_is_not_reported_as_a_lost_capture(tmp_path):
    """A conversation that presented nothing weighable: no capture, no refusal, no observation.
    The row says so instead of leaving a zero that reads as a mechanism with nothing to say."""
    _stage, srow = _folded(tmp_path, calls=[], prompt="what does beta do?")
    capture = _capture(srow)
    assert capture["state"] == "no-eligible-read"
    assert (capture["observations"], capture["captures"]) == (0, 0)
    assert capture["refused"] == {} and capture["hook_refusals"] == {}
    assert capture["digest"]["reads"] == 0
    assert any("no result of this task was weighed" in limit for limit in capture["limits"])


def test_a_capture_the_wiring_never_took_is_absent_by_name(tmp_path):
    """The same tree and the same printed declaration, with the relay never calling the hook: the
    lane weighs the result, finds no capture, and the row states the absence by the product's own
    reason (`capture-missing`) rather than by a zero."""
    _stage, srow = _folded(tmp_path, capture=False)
    capture = _capture(srow)
    assert capture["state"] == "capture-absent"
    assert capture["refused"] == {"capture-missing": 1}
    assert (capture["observations"], capture["captures"]) == (0, 0)
    assert capture["hook_refusals"] == {}


def test_a_capture_refused_at_read_time_is_named_and_is_not_an_absence(tmp_path):
    """The hook DID run and refused: the text the shell printed is not the file's own lines, which
    is `text-not-in-file` at the instant of the read. Its reason rides both the store's own record
    and the lane's, so a refusal can never be read as a capture nobody took."""
    calls = [("call_1", "sed -n '9,12p' source.py", BETA.replace("value * 2", "value * 3") + "\n")]
    _stage, srow = _folded(tmp_path, calls=calls)
    capture = _capture(srow)
    assert capture["state"] == "capture-refused"
    assert capture["refused"] == {"text-not-in-file": 1}
    assert capture["hook_refusals"] == {"text-not-in-file": 1}
    assert (capture["observations"], capture["captures"]) == (0, 0)


def test_an_observation_the_digest_did_not_retain_is_not_reported_as_digested(tmp_path):
    """Retention is one session's 16 000 characters, and the first unit too large for it ends
    retention: the declaration is observed and never reaches the digest. The row keeps the two
    facts apart -- one observation, nothing retained, one evicted -- and names its own state."""
    body = "".join("    value_%d = '%s'\n" % (index, "x" * 90) for index in range(200))
    source = "def big():\n" + body + "    return 1\n"
    _stage, srow = _folded(tmp_path, source=source,
                           calls=[("call_1", "sed -n '1,202p' source.py", source)])
    capture = _capture(srow)
    assert capture["state"] == "not-in-digest"
    assert capture["observations"] == 1 and capture["symbols"] == ["big"]
    assert capture["digest"]["retained"] == 0 and capture["digest"]["evicted"] == 1
    assert any("8 newest sessions" in limit for limit in capture["limits"])


def test_a_capture_store_the_wiring_lost_says_lost_not_absent(tmp_path):
    """#174 reuses the harness's own loss diagnostic: a store that was armed and then removed is a
    capture LOST, not one nobody took, and the row keeps the two apart."""
    _stage, srow = _folded(tmp_path, lost=True)
    capture = _capture(srow)
    assert capture["state"] == "capture-lost"
    assert srow["code_memory"]["skipped"].startswith("capture-lost")
    assert (capture["observations"], capture["captures"]) == (0, 0)


def test_a_phase_that_folds_nothing_declares_n_a_instead_of_a_zero(tmp_path):
    """The warm-stock measurement phase folds nothing at all, so it has no capture to read: the row
    says N/A with the reason, so a report cannot take its zero for a fold that found nothing."""
    _stage, srow = _folded(tmp_path, frozen=True)
    capture = _capture(srow)
    assert capture["state"] == "n/a"
    assert capture["observations"] == 0 and capture["captures"] == 0
    assert any("frozen" in limit for limit in capture["limits"])


def test_a_task_the_host_reader_answered_is_not_reported_as_having_no_read(tmp_path):
    """A result of the shape the host's own reader answers -- `file_system.read_file`, naming the
    file and returning its text -- is a read the lane never weighs, because it is already proved.
    The row says so instead of calling the task one with no eligible read, and it says why no
    capture was needed."""
    tree = _tree(tmp_path, SOURCE)
    read = {"type": "effect", "toolCallId": "call_1",
            "detail": {"kind": "tool", "toolName": "file_system.read_file",
                       "input": {"path": str(tree / "source.py")}},
            "state": {"status": "completed",
                      "output": {"type": "success", "content": [],
                                 "structured_content": {
                                     "content": SOURCE, "path": str(tree / "source.py"),
                                     "offset": 0, "lines_read": len(SOURCE.split("\n")),
                                     "total_lines": len(SOURCE.split("\n")),
                                     "file_size_bytes": len(SOURCE.encode("utf-8")),
                                     "was_truncated": False, "next_offset": None}}}}
    entries = [{"message": {"role": "user", "content": [{"type": "text", "text": "read it"}]}},
               {"message": {"role": "assistant", "content": [
                   {"type": "tool_call", "id": "call_1", "name": "read",
                    "arguments": {"raw": json.dumps({"path": str(tree / "source.py")})}}]}},
               {"message": {"role": "tool", "content": [{"type": "text", "text": ""}],
                            "tool_call_id": "call_1", "outcome": "success"}}]
    unified_session(str(tmp_path / "session"), entries, [read], sid="s1", cwd=str(tree))
    stage = CodeMemoryStage(ARMS["code-memory-only"].cfg().code_memory, "django/django",
                           str(tmp_path / "cell"), fresh=True, runner=None,
                           optimizer_model="agent", agent="vibe")
    task = {"instance_id": "django__django-7530"}
    stage.run_kwargs(task)
    stage.attest_attempt(attempt_id="attempt-1", index=1, root=str(tree),
                         transcript=str(tmp_path / "session"))
    stage.record_capture(_payload(read, "s1"))
    srow = {}
    stage.after_task(task, {}, str(tmp_path / "run"), srow)
    capture = _capture(srow)
    assert capture["state"] == "host-read"
    assert capture["digest"]["reads"] >= 1 and capture["digest"]["retained"] >= 1
    assert capture["observations"] == 0 and capture["refused"] == {}
    assert any("host's own reader" in limit for limit in capture["limits"])


def test_a_complete_vibe_read_in_a_container_is_folded_against_the_host_tree(tmp_path):
    """The native recording keeps its guest paths; the fold maps only their declared root.

    The channel localises the live payload, but the native export still names `/testbed`.
    A complete read must therefore reach the digest through the host tree attested for the
    attempt, without rewriting the recording or accepting an undeclared path.
    """
    import hashlib
    from te_bench.code_memory_channel import CodeMemoryChannel
    from tokeneconomizer.code_memory.provenance import Scope

    tree = _tree(tmp_path, SOURCE)
    guest = "/testbed"
    path = guest + "/source.py"
    size = len(SOURCE.encode("utf-8"))
    lines = len(SOURCE.splitlines())
    read = {"type": "effect", "toolCallId": "call_1",
            "detail": {"kind": "tool", "toolName": "file_system.read_file",
                       "input": {"file_path": path}},
            "state": {"status": "completed",
                      "output": {"type": "success", "content": [],
                                 "structured_content": {
                                     "content": SOURCE, "path": path,
                                     "offset": 0, "lines_read": lines,
                                     "total_lines": lines, "file_size_bytes": size,
                                     "returned_bytes": size, "was_truncated": False,
                                     "next_offset": None}}}}
    entries = [{"message": {"role": "user", "content": [{"type": "text", "text": "read it"}]}},
               {"message": {"role": "assistant", "content": [
                   {"type": "tool_call", "id": "call_1", "name": "read_file",
                    "arguments": {"raw": json.dumps({"path": path})}}]}},
               {"message": {"role": "tool", "content": [{"type": "text", "text": ""}],
                            "tool_call_id": "call_1", "outcome": "success"}}]
    session = unified_session(str(tmp_path / "session"), entries, [read], sid="s1", cwd=guest)
    before = {str(p.relative_to(session)): p.read_bytes()
              for p in session.rglob("*") if p.is_file()}
    stage = CodeMemoryStage(ARMS["code-memory-only"].cfg().code_memory, "django/django",
                           str(tmp_path / "cell"), fresh=True, runner=None,
                           optimizer_model="agent", agent="vibe")
    task = {"instance_id": "django__django-7530"}
    hook = stage.run_kwargs(task)["code_memory_after_tool"]
    stage.attest_attempt(attempt_id="attempt-1", index=1, root=str(tree),
                         transcript=str(session), container_root=guest)
    channel = CodeMemoryChannel(hook, "vibe", mounts={guest: str(tree)})
    channel.answer(dict(_payload(read, "s1"), cwd=guest))
    srow = {}
    stage.after_task(task, {}, str(tmp_path / "run"), srow)

    capture = _capture(srow)
    assert capture["state"] == "host-read", capture
    assert capture["captures"] == 1
    assert capture["digest"]["reads"] == 1 and capture["digest"]["retained"] == 1
    units = [unit for folded in stage.code_memory.digest.sessions for unit in folded["units"]]
    assert len(units) == 1
    assert units[0]["path"] == "source.py"
    assert units[0]["proof"]["sha256"] == hashlib.sha256(SOURCE.encode("utf-8")).hexdigest()
    after = {str(p.relative_to(session)): p.read_bytes()
             for p in session.rglob("*") if p.is_file()}
    assert after == before
    scope = Scope(None, (str(tree),), mounts={guest: str(tree)})
    for unmapped in ("/elsewhere/source.py", "/testbed-other/source.py",
                     "/testbed/../outside.py"):
        assert scope.origin(scope.localise(unmapped)) is None


def test_a_windowed_vibe_read_in_a_container_is_folded_from_its_capture(tmp_path):
    """A guest window keeps its capture proof when the fold maps it to the host tree."""
    import hashlib
    from te_bench.code_memory_channel import CodeMemoryChannel

    tree = _tree(tmp_path, SOURCE)
    guest = "/testbed"
    path = guest + "/source.py"
    offset, count = 8, 4
    content = BETA + "\n"
    total = len(SOURCE.splitlines())
    size = len(SOURCE.encode("utf-8"))
    read = {"type": "effect", "toolCallId": "call_1",
            "detail": {"kind": "tool", "toolName": "file_system.read_file",
                       "input": {"file_path": path, "offset": offset, "limit": count}},
            "state": {"status": "completed",
                      "output": {"type": "success", "content": [],
                                 "structured_content": {
                                     "content": content, "path": path,
                                     "offset": offset, "lines_read": count,
                                     "total_lines": total, "file_size_bytes": size,
                                     "returned_bytes": len(content.encode("utf-8")),
                                     "was_truncated": False,
                                     "next_offset": offset + count}}}}
    entries = [{"message": {"role": "user", "content": [{"type": "text", "text": "read beta"}]}},
               {"message": {"role": "assistant", "content": [
                   {"type": "tool_call", "id": "call_1", "name": "read_file",
                    "arguments": {"raw": json.dumps({"path": path, "offset": offset,
                                                     "limit": count})}}]}},
               {"message": {"role": "tool", "content": [{"type": "text", "text": ""}],
                            "tool_call_id": "call_1", "outcome": "success"}}]
    session = unified_session(str(tmp_path / "session"), entries, [read], sid="s1", cwd=guest)
    before = {str(p.relative_to(session)): p.read_bytes()
              for p in session.rglob("*") if p.is_file()}
    stage = CodeMemoryStage(ARMS["code-memory-only"].cfg().code_memory, "django/django",
                           str(tmp_path / "cell"), fresh=True, runner=None,
                           optimizer_model="agent", agent="vibe")
    task = {"instance_id": "django__django-7530"}
    hook = stage.run_kwargs(task)["code_memory_after_tool"]
    stage.attest_attempt(attempt_id="attempt-1", index=1, root=str(tree),
                         transcript=str(session), container_root=guest)
    channel = CodeMemoryChannel(hook, "vibe", mounts={guest: str(tree)})
    channel.answer(dict(_payload(read, "s1"), cwd=guest))
    srow = {}
    stage.after_task(task, {}, str(tmp_path / "run"), srow)

    capture = _capture(srow)
    assert capture["state"] == "host-read", capture
    assert capture["captures"] == 1
    assert capture["digest"]["reads"] == 1 and capture["digest"]["retained"] == 1
    units = [unit for folded in stage.code_memory.digest.sessions for unit in folded["units"]]
    assert len(units) == 1
    unit = units[0]
    assert unit["path"] == "source.py" and unit["partial"] is True
    assert unit["content"] == content
    assert unit["version"] == hashlib.sha256(SOURCE.encode("utf-8")).hexdigest()
    assert unit["observed"] == {"reads": [{"offset": 9, "lines": count}], "total_lines": total}
    assert sorted(unit["symbols"]) == ["beta"]
    after = {str(p.relative_to(session)): p.read_bytes()
             for p in session.rglob("*") if p.is_file()}
    assert after == before


def test_container_localisation_refuses_parent_components_before_mapping(tmp_path):
    """Lexical normalization must not turn a guest traversal into a different host file."""
    from tokeneconomizer.code_memory.provenance import Scope

    tree = _tree(tmp_path, SOURCE)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.py").write_text("outside\n")
    (tree / "secret.py").write_text("inside\n")
    (tree / "link").symlink_to(outside, target_is_directory=True)
    scope = Scope(None, (str(tree),), mounts={"/testbed": str(tree)})

    safe = scope.localise("/testbed/source.py")
    assert scope.origin(safe) == str(tree.resolve())
    escaped = scope.localise("/testbed/link/secret.py")
    assert escaped == str(tree / "link" / "secret.py")
    assert scope.origin(escaped) is None
    for target in ("/testbed/link/../secret.py", "/testbed-other/../testbed/secret.py"):
        assert scope.localise(target) == target
        assert scope.origin(scope.localise(target)) is None


# ---- the unit, and the stability the ticket asks for --------------------------------------
def test_the_report_is_the_same_each_time_it_is_read_from_one_trace(tmp_path):
    """`row()` is a read: asking twice yields the same capture record, and the same trace folded
    into another cell yields the same one too -- a figure a report quotes cannot depend on how
    often it was asked for, nor on which run of the same inputs it came from."""
    stage, srow = _folded(tmp_path)
    first = stage.row()["capture"]
    second = stage.row()["capture"]
    assert first == second == _capture(srow)
    # a caller mutating what it was handed cannot move the stage's own record
    first["observations"] = 999
    first["refused"]["invented"] = 1
    assert stage.row()["capture"]["observations"] == 1
    assert stage.row()["capture"]["refused"] == {}
    # the same trace, folded again from scratch: the same record
    again = CodeMemoryStage(ARMS["code-memory-only"].cfg().code_memory, "django/django",
                           str(tmp_path / "cell2"), fresh=True, runner=None,
                           optimizer_model="agent", agent="vibe")
    _stage, other = _folded(tmp_path / "again", stage=again)
    assert _capture(other) == _capture(srow)


# ---- and the delivery half, read the same way (#174) ----------------------------------------
def _called(tmp_path, calls, stage=None, prompt="what does beta do?"):
    """One task whose calls went through the hook, and the row it produced.

    `calls` pairs a `bash` command with what it printed; each is handed to the stage the way a
    runner's relay hands one over, so what is measured is the delivery path, not a list.
    """
    tree = _tree(tmp_path)
    session = _session([(f"call_{index}", command, stdout)
                        for index, (command, stdout) in enumerate(calls, start=1)],
                       prompt, tree, tmp_path)
    stage = stage or CodeMemoryStage(ARMS["code-memory-only"].cfg().code_memory, "django/django",
                                    str(tmp_path / "cell"), fresh=True, runner=None,
                                    optimizer_model="agent", agent="vibe")
    hook = stage.run_kwargs({"instance_id": "django__django-7530"})["code_memory_after_tool"]
    stage.attest_attempt(attempt_id="attempt-1", index=1, root=str(tree),
                         transcript=str(session))
    blocks = [hook("bash", {"command": command}, stdout, workspace=str(tree))
              for command, stdout in calls]
    srow = {}
    stage.after_task({"instance_id": "django__django-7530"}, {}, str(tmp_path / "run"), srow)
    return stage, srow, blocks


def test_delivery_uses_reported_subdirectory_inside_attested_tree(tmp_path, monkeypatch):
    tree = _tree(tmp_path)
    child = tree / "db"
    child.mkdir()
    stage = CodeMemoryStage(ARMS["code-memory-only"].cfg().code_memory, "django/django",
                            str(tmp_path / "cell"), fresh=True, runner=None, agent="vibe")
    hook = stage.run_kwargs({"instance_id": "django__django-7530"})["code_memory_after_tool"]
    stage.attest_attempt(attempt_id="attempt-1", index=1, root=str(tree),
                         transcript=str(tmp_path / "session"))
    monkeypatch.setattr(stage.code_memory, "nameable",
                        lambda: [("db/base.py", "db/base.py", "file")])
    for cwd in (tree, child):
        hook("bash", {"command": "cat ./base.py"}, "ok", workspace=str(cwd))
    assert stage.row()["delivery"]["mentions"] == 1
    assert stage.row()["delivery"]["silent"]["no-mention"] == 1


def test_the_delivery_half_is_the_same_each_time_it_is_read_from_one_task(tmp_path):
    """The same rule as the capture half: `row()` is a read, so asking twice yields the same
    delivery record, a caller cannot move the stage's own record by mutating what it was handed,
    and the same trace folded in another cell reaches the same one."""
    calls = [("grep -n 'def beta' source.py", ""), ("ls -la", "")]
    stage, srow, _blocks = _called(tmp_path, calls)
    first = stage.row()["delivery"]
    assert first == stage.row()["delivery"] == srow["code_memory"]["delivery"]
    first["cards"] = 99
    first["silent"]["invented"] = 1
    assert stage.row()["delivery"]["cards"] == 0
    assert stage.row()["delivery"]["silent"] == {"no-mention": 2}
    again = CodeMemoryStage(ARMS["code-memory-only"].cfg().code_memory, "django/django",
                           str(tmp_path / "cell2"), fresh=True, runner=None,
                           optimizer_model="agent", agent="vibe")
    _stage, other, _ = _called(tmp_path / "again", calls, stage=again)
    assert other["code_memory"]["delivery"] == srow["code_memory"]["delivery"]


def test_a_mention_the_stock_cannot_answer_is_not_a_call_that_named_nothing(tmp_path):
    """The two silences a stock can produce, kept apart, because they mean different things: a
    call that named nothing (`no-mention`) is nothing to look up, while a call that named a file
    the stock HOLDS and whose contract no longer verifies is `nothing-injectable` -- the entry is
    there, it is simply not deliverable. #166 read both as "no delivery driven"."""
    stage, srow = _folded(tmp_path)
    (entry,) = stage.code_memory.digest.view()["excerpts"]
    held = set(stage.code_memory.facts)
    admitted, _outcome = stage.code_memory._admit({
        "id": "declaration", "claim": "beta is declared in source.py",
        "injection": "source.py's beta returns value * 2", "detector": {"kind": "proof"},
        "sources": [{"ref": entry["refs"][0], "symbol": "beta"}]})
    assert admitted is True and len(set(stage.code_memory.facts) - held) == 1
    # the checkout moves under the entry: the contract no longer verifies, so nothing it holds
    # can be handed over -- and the row says WHICH silence this is
    (tmp_path / "tree" / "source.py").write_text(SOURCE.replace("value * 2", "value * 3"))
    task = {"instance_id": "django__django-7530"}
    hook = stage.run_kwargs(task)["code_memory_after_tool"]
    stage.attest_attempt(attempt_id="attempt-2", index=2, root=str(tmp_path / "tree"),
                         transcript=str(tmp_path / "session"))
    assert hook("bash", {"command": "grep -n 'def beta' source.py"}, "",
                workspace=str(tmp_path / "tree")) == ""
    srow = {}
    stage.after_task(task, {}, str(tmp_path / "run2"), srow)
    delivery = srow["code_memory"]["delivery"]
    assert delivery["state"] == "nothing-injectable"
    assert delivery["mentions"] == 1 and delivery["cards"] == 0
    assert delivery["silent"] == {"nothing-injectable": 1}
    assert any("no admitted entry was injectable" in limit for limit in delivery["limits"])


def test_a_task_whose_relay_heard_no_call_says_n_a_instead_of_a_zero(tmp_path):
    """The one case the counters cannot settle: no call reached the relay at all. A conversation
    that made no tool call and a channel that never carried one leave the same record, so the row
    says N/A and names the limit -- a zero here would read as a delivery that found nothing."""
    _stage, srow, _blocks = _called(tmp_path, [])
    delivery = srow["code_memory"]["delivery"]
    assert delivery["state"] == "n/a"
    assert (delivery["calls"], delivery["cards"], delivery["chars"]) == (0, 0, 0)
    assert delivery["unit"] == "card"
    assert any("cannot say whether the conversation made no tool call" in limit
               for limit in delivery["limits"])


# ---- the product states none of it (#121/#152, and #174's fourth finding) ------------------
def test_the_diagnostic_that_names_a_symbol_lives_outside_the_product():
    """#121 and #152 forbid changing the product, its cadence, its digest or its contract for a
    benchmark's needs. The two figures #174 needed are therefore the benchmark's own: the
    product's `session_unit` still publishes retention and NO symbols, `Distiller.absorb` takes no
    `measures` argument at all, and the names -- including a symbol the budget evicted -- come
    from `te_bench.code_memory_measures`, which reads the two functions the product does export.
    """
    import inspect

    from tokeneconomizer.code_memory import digest as product_digest
    from tokeneconomizer.code_memory import distiller as product_distiller
    from tokeneconomizer.code_memory import observation as product_observation
    from te_bench import code_memory_measures

    assert list(inspect.signature(product_digest.session_unit).parameters)[-1] == "measures"
    assert "symbols" not in inspect.getsource(product_digest.session_unit)
    for method in (product_distiller.CodeMemoryDistiller.absorb,
                   product_distiller.CodeMemoryDistiller.update):
        assert "measures" not in inspect.signature(method).parameters, \
            "the product must not be asked to carry a benchmark's measurement (#121/#152)"
    # what the benchmark names instead: the declarations of EVERY read, pre-retention
    assert code_memory_measures.__all__ == ["declared", "fold_measures"]
    assert product_observation.reads.__doc__


def test_the_benchmarks_measures_name_the_symbols_of_units_the_budget_evicted(tmp_path):
    """The measurement that moved OUT of the product (#174's fourth finding, #121/#152).

    A session whose first unit already overflows its 16 000-character budget retains nothing, so
    every ref it built is evicted. The declarations it READ are still what the row has to name --
    reading them off the retained units alone would report the evicted observation as if nothing
    had been observed at all. `te_bench.code_memory_measures.fold_measures` answers that from the
    two functions the product already exports, so the product states neither the names nor the
    keyword that would carry them.
    """
    from tokeneconomizer.code_memory import capture as _capture
    from tokeneconomizer.code_memory.digest import BUDGET
    from tokeneconomizer.code_memory.provenance import Scope
    from te_bench import code_memory_measures

    body = "".join(f"    line_{number} = {number}\n" for number in range(900))
    source = f"def beta(value):\n{body}    return value\n"
    assert len(source) > BUDGET
    tree = _tree(tmp_path, source)
    session = _session([("call_1", "sed -n '1,900p' source.py", source)], "read it", tree,
                       tmp_path)
    stage = CodeMemoryStage(ARMS["code-memory-only"].cfg().code_memory, "django/django",
                           str(tmp_path / "cell"), fresh=True, runner=None,
                           optimizer_model="agent", agent="vibe")
    hook = stage.run_kwargs({"instance_id": "django__django-7530"})["code_memory_after_tool"]
    stage.attest_attempt(attempt_id="attempt-1", index=1, root=str(tree),
                         transcript=str(session))
    effect = _effect("call_1", "sed -n '1,900p' source.py", source)
    hook("bash", {"command": "sed -n '1,900p' source.py"}, source, workspace=str(tree))
    stage.record_capture(_payload(effect, "s1"))
    captures = _capture.session_dir(stage.store, "attempt-1")
    measured = code_memory_measures.fold_measures(str(session), str(tree), "s1", host="vibe",
                                                captures=captures,
                                                scope=Scope(None, (str(tree),)))
    assert measured["retained"] == 0 and measured["units"] == 1   # nothing fits the budget
    assert measured["symbols"] == ["beta"]
    assert measured["evicted"] == ["s1/0.0"]


def test_vibe_shell_container_paths_are_attested_at_read_time(tmp_path):
    from te_bench.code_memory_channel import CodeMemoryChannel

    tree = _tree(tmp_path)
    calls = [("a", "sed -n '9,10p' /testbed/source.py", BETA_HEAD + "\n"),
             ("b", "sed -n '11,12p' /testbed/source.py", BETA_TAIL + "\n"),
             ("c", "cat /elsewhere/source.py", BETA + "\n"),
             ("d", "cat /testbed-other/source.py", BETA + "\n"),
             ("e", "cat /testbed/../source.py", BETA + "\n"),
             ("f", "cat /testbed/link.py", BETA + "\n")]
    (tmp_path / "source.py").write_text(SOURCE)
    (tree / "link.py").symlink_to(tmp_path / "source.py")
    session = _session(calls, "what does beta do?", tree, tmp_path)
    stage = CodeMemoryStage(ARMS["code-memory-only"].cfg().code_memory, "django/django",
                            str(tmp_path / "cell"), fresh=True, runner=None,
                            optimizer_model="agent", agent="vibe")
    task = {"instance_id": "django__django-7530"}
    hook = stage.run_kwargs(task)["code_memory_after_tool"]
    hook.attest_attempt(attempt_id="attempt-1", index=1, root=str(tree),
                        transcript=str(session), container_root="/testbed")
    channel = CodeMemoryChannel(hook, "vibe", mounts={"/testbed": str(tree)})
    for call in calls:
        channel.answer(dict(_payload(_effect(*call), "s1"), cwd="/testbed"))
    (tree / "source.py").write_text("pass\n")
    row = {}
    stage.after_task(task, {}, str(tmp_path / "run"), row)
    result = _capture(row)
    assert result["assembled"] == 1, result
    assert result["symbols"] == ["beta"]
    assert result["digest"]["retained"] == 1
    assert result["refused"] == {"unattested-path": 4}


def test_vibe_long_session_preserves_named_refusals(tmp_path):
    calls = [(f"g{i}", "grep -n beta source.py", "9:def beta(value):\n") for i in range(13)]
    calls.append(("read", "cat source.py", SOURCE))
    _, row = _folded(tmp_path, calls=calls)
    assert _capture(row)["refused"] == {"text-not-in-file": 13}
    assert _capture(row)["observations"] > 0
