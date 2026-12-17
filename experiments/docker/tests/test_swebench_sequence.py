"""A SWE-Bench-CL technical sequence end to end, in Docker (#144).

The attestation this ticket asks for: one Series, an ATTESTED order of real SWE-Bench instances,
each run in its OWN official image from its own `base_commit`, one `vibe -p` per task, the
plugin's hooks, fold, save and export read off the mount before each container is removed, the
official grader's answer per task, and the Series' Code Memory contracts evaluated on the code
each task presents -- so a changed covered file masks a card and a revised one brings it back.

Two kinds of test live here:

* the refusals, which need a daemon but no task: a missing grading table, an official image the
  run does not have, a multi-conversation lane, a missing native trace. They FAIL rather than
  skip, like the rest of this suite (design D9);
* the qualification, `test_the_sequence_end_to_end`. It needs a site-specific
  `$TE_SWEBENCH_REPO`, `$TE_SWEBENCH_GRADING` and `$TOKENECONOMIZER_SWEBENCH_TASKS`, so it runs
  when `$TE_SWEBENCH_CL_QUALIFY=1`. With that opt-in set, a missing prerequisite is a FAILURE
  naming the refusal. Without it, the case is not part of this run and says so.

    TE_SWEBENCH_CL_QUALIFY=1 \
    TE_SWEBENCH_REPO=/path/to/site-packages TE_SWEBENCH_GRADING=/path/to/grading.json \
    TOKENECONOMIZER_SWEBENCH_TASKS=/path/to/swebench_tasks.json \
    bash experiments/scripts/launch/docker_native_smoke.sh -k sequence
"""
import json
import os
import sys

import pytest

pytestmark = pytest.mark.docker_native

QUALIFY = "TE_SWEBENCH_CL_QUALIFY"
TASKS_ENV = "TOKENECONOMIZER_SWEBENCH_TASKS"
# How many of the pinned tasks this qualification runs. The full order is the default; a prefix
# is for a cheaper run, and it can never be larger than the curriculum (the pin refuses that).
COUNT_ENV = "TE_SWEBENCH_CL_TASKS"
PULL_ENV = "TE_SWEBENCH_PULL"


def _lane():
    from te_harness.docker_native import sequence
    return sequence


def _document(**moved):
    """The shipped curriculum, as a document a test can move one field of."""
    sequence = _lane()
    with open(sequence.curriculum_path(), encoding="utf-8") as stream:
        document = json.load(stream)
    for key, value in moved.items():
        document[key] = value
    return json.loads(json.dumps(document))


def _write(tmp_path, document, name="curriculum.json"):
    path = tmp_path / name
    path.write_text(json.dumps(document), encoding="utf-8")
    return str(path)


def _synthetic_rows(document):
    """A grading table for a synthetic curriculum: real shape, no answer key of its own."""
    return {task["instance_id"]: {"repo": "psf/requests", "base_commit": task["base_commit"],
                                  "test_patch": f"test patch of {task['instance_id']}",
                                  "FAIL_TO_PASS": ["test_a", "test_b"],
                                  "PASS_TO_PASS": ["test_c"]}
            for task in document["tasks"]}


def _pinned(document, rows):
    """Pin the document's grader rows to `rows`, so the refusal under test is the one asked."""
    sequence = _lane()
    for task in document["tasks"]:
        task["grader"] = sequence._row_pin(rows[task["instance_id"]])
    return document


def _run_root():
    return os.path.join(os.environ.get("TE_NATIVE_RUN_ROOT")
                        or os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
                            os.path.abspath(__file__)))), ".native-runs"), "swebench-cl")


# -- the refusals -------------------------------------------------------------------------------
@pytest.fixture
def stub_grader(tmp_path, monkeypatch):
    """An importable module pair with the two names the lane imports -- and nothing else.

    The refusals below are about the grading TABLE and the official IMAGE, so the grader is a
    prerequisite they build themselves instead of reading one off the host: with no
    `TE_SWEBENCH_REPO` at all the pre-flight stops at `no-grader` long before the table, which
    is a different refusal, proved on its own by the test after these two. The real grader is
    never shadowed beyond the test: `sys.modules` and `sys.path` are put back as they were.
    """
    root = tmp_path / "grader"
    spec = root / "swebench" / "harness" / "test_spec"
    spec.mkdir(parents=True)
    for package in (root / "swebench", root / "swebench" / "harness", spec):
        (package / "__init__.py").write_text("", encoding="utf-8")
    (spec / "test_spec.py").write_text(
        "def make_test_spec(*args, **kwargs):\n"
        "    raise NotImplementedError('stub grader: these tests never grade')\n",
        encoding="utf-8")
    (root / "swebench" / "harness" / "grading.py").write_text(
        "def get_eval_report(*args, **kwargs):\n"
        "    raise NotImplementedError('stub grader: these tests never grade')\n",
        encoding="utf-8")
    saved = {name: module for name, module in sys.modules.items()
             if name == "swebench" or name.startswith("swebench.")}
    for name in saved:
        del sys.modules[name]
    added = str(root)
    monkeypatch.setenv("TE_SWEBENCH_REPO", added)
    try:
        yield added
    finally:
        for name in [name for name in sys.modules
                     if name == "swebench" or name.startswith("swebench.")]:
            del sys.modules[name]
        sys.modules.update(saved)
        for entry in (added, os.path.realpath(added)):
            while entry in sys.path:
                sys.path.remove(entry)


def test_the_sequence_refuses_without_a_grader(tmp_path, monkeypatch):
    """No `TE_SWEBENCH_REPO` anywhere: the pre-flight refuses by name, before any table.

    This is the refusal the two tests below must not be measuring by accident: they hand
    themselves a grader, and this one proves that its absence is still caught.
    """
    sequence = _lane()
    monkeypatch.delenv("TE_SWEBENCH_REPO", raising=False)
    launched = sequence.Sequence.launch(str(tmp_path / "run"), tasks=1)
    with pytest.raises(sequence.lane.SwebenchRefusal) as found:
        launched.qualification_document(images=False)
    assert found.value.code == "no-grader"
    assert "TE_SWEBENCH_REPO" in str(found.value)


def test_the_sequence_refuses_without_a_grading_table(tmp_path, monkeypatch, stub_grader):
    from te_harness.docker_native import swebench as lane

    sequence = _lane()
    monkeypatch.setenv("TE_SWEBENCH_GRADING", str(tmp_path / "absent.json"))
    monkeypatch.delenv("DATA", raising=False)
    launched = sequence.Sequence.launch(str(tmp_path / "run"), tasks=1)
    with pytest.raises(lane.SwebenchRefusal) as found:
        launched.qualification_document(images=False)
    assert found.value.code == "no-grading-table"
    assert str(tmp_path / "absent.json") in str(found.value)


def test_the_sequence_refuses_an_official_image_it_does_not_have(tmp_path, monkeypatch,
                                                                 stub_grader):
    """One pinned task whose official image is absent: the qualification refuses by name.

    The curriculum is the shipped order's first six tasks with the FIRST one replaced by an
    instance whose image is not local, and the host-side files (the grading table and the
    task list) are built for exactly those six, so the only prerequisite missing when the
    qualification runs is that image.
    """
    sequence = _lane()
    document = _document()
    absent = "django__django-11099"
    document["tasks"] = document["tasks"][:6]
    document["tasks"][0] = {"order": 1, "instance_id": absent, "base_commit": "1" * 40,
                            "image": sequence.lane.image_for_instance(absent), "grader": {},
                            "covered": {"path": "requests/hooks.py", "sha256": "0" * 64,
                                        "bytes": 1, "role": document["tasks"][0]["covered"][
                                            "role"]}}
    rows = _synthetic_rows(document)
    _pinned(document, rows)
    table = tmp_path / "grading.json"
    table.write_text(json.dumps(rows), encoding="utf-8")
    tasks = tmp_path / "tasks.json"
    tasks.write_text(json.dumps([{"instance_id": task["instance_id"], "repo": "psf/requests",
                                  "problem_statement": f"the {task['instance_id']} task"}
                                 for task in document["tasks"]]), encoding="utf-8")
    monkeypatch.setenv("TE_SWEBENCH_GRADING", str(table))
    monkeypatch.setenv(TASKS_ENV, str(tasks))
    monkeypatch.setenv(PULL_ENV, "0")
    launched = sequence.Sequence.launch(str(tmp_path / "run"), path=_write(tmp_path, document))
    with pytest.raises(sequence.lane.SwebenchRefusal) as found:
        launched.qualification_document(images=True)
    assert found.value.code == "no-official-image"
    assert absent in str(found.value)


def test_the_sequence_refuses_a_multi_conversation_lane(tmp_path):
    sequence = _lane()
    with pytest.raises(sequence.SequenceRefusal) as found:
        sequence.Sequence.launch(str(tmp_path / "run"),
                                 lane_config={"conversations_per_task": 2})
    assert found.value.code == "multi-conversation-lane"
    with pytest.raises(sequence.SequenceRefusal) as found:
        sequence.Sequence.launch(str(tmp_path / "run"),
                                 lane_config={"conversations_per_task": 1, "segments": True})
    assert found.value.code == "one-conversation"


def test_the_sequence_refuses_a_missing_native_trace(tmp_path, pins):
    """A task whose trace is not on the mount before removal cannot become a row.

    #143's completion gate reads the CLI's own journal and the plugin's fold off the mount;
    with no mount there is nothing to read, and both the trace check and the row gate refuse
    rather than letting a task pass for something it did not prove.
    """
    sequence = _lane()
    from te_harness.docker_native import export as export_mod

    session_id = "00000000-0000-0000-0000-000000000000"
    # export.py is #140's module and speaks the base refusal; the lane's own gates below
    # speak SwebenchRefusal. Both must refuse, and both must name the missing trace.
    with pytest.raises(sequence.lane.NativeRefusal) as found:
        export_mod.require_native_trace(pins, str(tmp_path / "run"), session_id,
                                        state=str(tmp_path / "state"),
                                        vibe=str(tmp_path / "vibe"))
    assert found.value.code == "no-native-trace"
    # An empty `native` block is refused at the first field the gate reads, so the message
    # names native.session_id -- the journal record, not the fold.
    with pytest.raises(sequence.lane.SwebenchRefusal) as found:
        sequence.lane.require_attested({
            "instance": "psf__requests-1724", "graded": True, "resolved": False,
            "eval_report": {"resolved": False}, "native": {},
            "initial_code": {"base_commit": "0" * 40, "head": "0" * 40, "clean": True,
                             "content_moved": 0},
            "provider": {"script_sha256": "0" * 64}})
    assert found.value.code == "no-native-evidence"
    assert "native.session_id" in str(found.value)


# -- the qualification --------------------------------------------------------------------------
@pytest.fixture(scope="session")
def requested():
    """This qualification was asked for, or the case is not part of this run."""
    if os.environ.get(QUALIFY) != "1":
        pytest.skip(f"SWE-Bench-CL qualification not requested: set {QUALIFY}=1 and point "
                    f"TE_SWEBENCH_REPO / TE_SWEBENCH_GRADING / {TASKS_ENV} at the official "
                    f"grader and its host-only files")
    return True


@pytest.fixture(scope="session")
def sequence_run(requested, docker_bin):
    """Run the pinned order ONCE for the whole session, in a directory the daemon carries."""
    sequence = _lane()
    root = os.path.join(_run_root(), f"qualify-{os.getpid()}")
    os.makedirs(root, exist_ok=True)
    count = int(os.environ.get(COUNT_ENV) or 0) or None
    launched = sequence.Sequence.launch(root, tasks=count)
    document = launched.qualification_document(binary=docker_bin)
    with open(os.path.join(root, "qualification.json"), "w", encoding="utf-8") as stream:
        json.dump(document, stream, indent=2, default=str, sort_keys=True)
        stream.write("\n")
    report = launched.run(binary=docker_bin)
    return {"sequence": launched, "document": report, "root": root}


def test_the_sequence_end_to_end(sequence_run):
    """Every task its own container, its own conversation, its own grade, its own export."""
    sequence = _lane()
    report = sequence_run["document"]
    rows = report["tasks"]
    assert rows, "the sequence ran nothing"
    assert len(rows) == len(sequence_run["sequence"].tasks)

    for row in rows:
        assert not row.get("is_error"), f"{row['instance']} refused: {row.get('refusal')}"
        # 1. the task's OWN initial code: the instance's tree at its base_commit
        initial = row["initial_code"]
        assert initial["base_commit"] == row["base_commit"]
        assert initial["ancestor"] is True and initial["content_moved"] == 0
        assert initial["clean"] is True and initial["root"] == "/testbed"
        # 2. one task, one native conversation -- no retry, no merge, no synthetic session
        native = row["native"]
        assert native["session_id"] and native["plugin_installed"] is True
        assert native["hooks_fired"] is True, native["hook_events"]
        assert native["fold_completed"] is True and native["saved"] is True
        assert native["exported"] is True
        assert native["series_volume"] == sequence_run["sequence"].series.state_dir
        # 3. the official grader answered, and no resolve was invented
        assert row["graded"] is True, row.get("eval_report")
        assert "patch_successfully_applied" in row["eval_report"]
        assert row["resolved"] is row["eval_report"]["resolved"]
        assert row["provider"]["answer_key"] is False
        assert row["provider"]["requests"] >= 1
        # 4. its own export and its own row, on disk before the container went
        label = row["label"]
        export = os.path.join(sequence_run["sequence"].series.exports_dir, label,
                              "native-export.json")
        assert os.path.isfile(export), export
        task_dir = os.path.join(sequence_run["sequence"].series.root, "tasks", label)
        for name in ("row.json", "model_patch.diff", "eval.log", "run_config.json"):
            assert os.path.isfile(os.path.join(task_dir, name)), name
        with open(os.path.join(task_dir, "run_config.json"), encoding="utf-8") as stream:
            run_config = json.load(stream)
        assert run_config["cli"]["channel"] == "latest"
        assert "version" not in run_config["cli"], "pre-run config must not contain a null version"
        assert run_config["images"]["derived"]
        with open(export, encoding="utf-8") as stream:
            native_export = json.load(stream)
        assert row["cli_version"]
        assert native_export["cli"] == {"channel": "latest", "version": row["cli_version"]}
        # 5. the contract was read on the code this task presented, with the product's rule
        contracts = row["contracts"]
        assert contracts["covered"] == sequence_run["sequence"].curriculum.covered
        before = contracts["when"]["before"]
        assert before["workspace"] == "/testbed"
        assert before["rule"].startswith("code_memory.stage.CodeMemory.contract_valid")
        assert contracts["verdict"]["before"] in ("empty", "available", "masked")

    # 6. one conversation per task, distinct session ids, and the archive agrees
    ids = [row["native"]["session_id"] for row in rows]
    assert len(ids) == len(set(ids)), "one task-run wrote more than one conversation"
    assert [row["label"] for row in rows] == [f"{n:02d}" for n in range(1, len(rows) + 1)]

    # 7. the five numbers are separate, and each is what its record says
    counts = report["counts"]
    assert counts["tasks"] == len(rows)
    assert counts["conversations"] == len(rows)
    assert counts["proposer_cycles"] == counts["ledger_cycles"]
    assert report["cadence"]["microskills_propose_every"] == sequence.benchmark_cadence()
    assert report["cadence"]["first_call_on_finished_conversation"] == (
        sequence.benchmark_cadence() - 1)

    # 8. the tasks' containers are GONE: the export and the row were taken before removal
    import subprocess
    live = subprocess.run([os.environ.get("TE_DOCKER_BIN") or "docker", "ps", "-a",
                           "--format", "{{.Names}}"], capture_output=True, text=True).stdout
    series = sequence_run["sequence"].series
    for row in rows:
        assert series.docker_slug(row["label"]) not in live, row["label"]

    # 9. the sequence states what it is not -- and wrote its page and its document
    assert report["statements"]["freezes_value_workload"] is False
    assert report["statements"]["budget_authorization"] is False
    assert report["statements"]["paid_measurement"] is False
    for name in ("sequence.json", "sequence.md"):
        assert os.path.isfile(os.path.join(sequence_run["root"], name)), name


def test_the_run_exercises_the_mask_and_the_restore(sequence_run):
    """The covered file moves, the card goes away, the bytes come back, so does the card.

    The pin says which task admits and which two present other bytes and the first ones again
    (`Curriculum.require_roles`); this asserts the RUN agreed with it, reading only the
    verdicts the probe produced on each task's presented tree.
    """
    report = sequence_run["document"]
    curriculum = sequence_run["sequence"].curriculum
    roles = {role["order"]: role["role"] for role in curriculum.roles()}
    admit = next(order for order, role in roles.items() if role == "admit")
    changed = next(order for order, role in roles.items() if role == "changed")
    restored = next(order for order, role in roles.items() if role == "restored")
    observed = {int(row["order"]): row["contracts"]["verdict"]["before"]
                for row in report["tasks"]}
    # Before the admitting task's fold there is no stock at all: nothing is masked, nothing is
    # delivered -- an empty stock is not a mask.
    assert observed[admit] == "empty", observed
    assert observed[changed] == "masked", observed
    assert observed[restored] == "available", observed
    # and the later tasks whose bytes are not the admitted ones stay masked
    for order, verdict in observed.items():
        if order > admit and order not in (restored,):
            assert verdict in ("masked", "empty"), (order, verdict)
    # the card was admitted once, and delivered only where the contract verified
    counts = report["counts"]
    assert counts["admissions"]["active"] >= 1
    assert restored in [int(label) for label in counts["deliveries"]["sessions"]], counts
    assert changed not in [int(label) for label in counts["deliveries"]["sessions"]], counts
    # masked is not erased: the entry is still ACTIVE and injectable where the bytes moved
    entry = report["tasks"][changed - 1]["contracts"]["when"]["before"]["entries"][0]
    assert entry["state"] == "ACTIVE" and entry["injectable"] is True
    assert entry["contract_valid"] is False and entry["delivered"] is False


def test_the_run_can_be_resumed_by_name_and_refuses_a_changed_workload(sequence_run, tmp_path):
    """The Series identity #141 records is the one a later launch must reproduce."""
    from te_harness.docker_native.series import SeriesRefusal

    sequence = _lane()
    launched = sequence_run["sequence"]
    again = sequence.Sequence.launch(sequence_run["root"], resume=launched.series.run_id,
                                     tasks=len(launched.tasks))
    assert again.series.run_id == launched.series.run_id
    assert again.series.root == launched.series.root
    assert (again.series.identity.fingerprint()
            == launched.series.identity.fingerprint())
    # A resumed completed curriculum must read its durable prefix, with no new model
    # requests or duplicated tasks learned against the state of later tasks.
    requests = len(again.series.requests())
    report = again.run(qualify=False)
    assert len(again.series.requests()) == requests
    assert [row["instance"] for row in report["tasks"]] == [
        row["instance"] for row in sequence_run["document"]["tasks"]]

    moved = _document(id="another-curriculum")
    with pytest.raises(SeriesRefusal) as found:
        sequence.Sequence.launch(sequence_run["root"], path=_write(tmp_path, moved),
                                 resume=launched.series.run_id, tasks=len(launched.tasks))
    assert found.value.code == "series-diverged" and found.value.field == "workload"
    # ... and the curriculum's own pin refuses a shorter prefix than the one it ran
    with pytest.raises(SeriesRefusal) as found:
        sequence.Sequence.launch(sequence_run["root"], resume=launched.series.run_id,
                                 tasks=len(launched.tasks) - 1)
    assert found.value.field == "configuration"
