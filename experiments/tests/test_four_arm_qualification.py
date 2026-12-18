"""The four-arm qualification runner (#159): what it refuses, counts and remembers.

Everything here is offline and free: no Docker daemon, no image, no model, no network. The
preflight is proved against a *recording* probe, because the claim under test is not "an image
is missing" but "this runner never asks for an image in a way that could pull one".
"""
import json
import os
import subprocess

import pytest

from te_bench import comparative
from te_harness import four_arm_qualification as qualification

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _documents(tasks, arms=None, seeds=None, repos=("django/django",)):
    """A manifest/workload pair in the shapes the frozen documents use."""
    arms = list(arms or qualification.ARMS)
    seeds = [0, 1, 2] if seeds is None else list(seeds)
    by_repo = {}
    for instance, repo in tasks:
        by_repo.setdefault(repo, []).append(instance)
    sequences = []
    for repo in repos:
        sequences.append({"repo": repo, "task_count": len(by_repo.get(repo) or []),
                          "tasks": [{"instance_id": instance, "repo": repo,
                                     "base_commit": f"sha-{instance}",
                                     "image_tag": qualification.image_for(instance)}
                                    for instance in (by_repo.get(repo) or [])]})
    total = sum(len(ids) for ids in by_repo.values())
    manifest = {"schema_version": 1, "sequences": sequences, "arms": arms, "seeds": seeds,
                "total_tasks": total, "order": "exact groups arrays"}
    workload = {"domain": "swebench", "seeds": seeds, "total_tasks": total,
                "groups": {repo: list(by_repo.get(repo) or []) for repo in repos}}
    return manifest, workload


def _write(path, document):
    os.makedirs(os.path.dirname(str(path)), exist_ok=True)
    with open(str(path), "w", encoding="utf-8") as handle:
        json.dump(document, handle)
    return path


class Recorder:
    """A probe that answers from a set and records every question it was asked."""

    def __init__(self, present=(), asked=None, available="29.5.2"):
        self.present_tags = set(present)
        self.asked = asked if asked is not None else []
        self._available = available

    def available(self):
        if isinstance(self._available, Exception):
            raise self._available
        return self._available

    def present(self, tag):
        self.asked.append(tag)
        return tag in self.present_tags


class NoDaemon:
    """A probe whose daemon cannot be asked at all."""

    def available(self):
        raise qualification.PreflightRefusal("no-docker: the daemon is down", code="no-docker")

    def present(self, tag):                                  # pragma: no cover - never reached
        raise AssertionError("the preflight asked for an image after the daemon failed")


def _transcript(run_dir, conversations=1, terminals=None):
    """One agent CLI transcript, in the shape `comparative.conversations_in_trace` reads."""
    os.makedirs(run_dir, exist_ok=True)
    terminals = conversations if terminals is None else terminals
    path = os.path.join(run_dir, comparative.TRACE)
    with open(path, "w", encoding="utf-8") as handle:
        for index in range(conversations):
            handle.write(json.dumps({"type": "system", "subtype": "init",
                                     "session_id": f"session-{index}"}) + "\n")
        for index in range(terminals):
            handle.write(json.dumps({"type": "result", "subtype": "success",
                                     "session_id": f"session-{index}"}) + "\n")
    return path


# The shape `swebench._grade` writes through the official grader: `get_eval_report`'s own
# keys. A row carrying them was graded by the grader the ticket names; a row that merely
# states `resolved` was not.
OFFICIAL_REPORT = {"tests_status": {"FAIL_TO_PASS": {"success": [], "failure": []},
                                    "PASS_TO_PASS": {"success": [], "failure": []}},
                   "patch_successfully_applied": True}


def _row(run_dir, instance, resolved=True, report=None, **extra):
    """The `row.json` the driver persists, with its grading verdict."""
    os.makedirs(run_dir, exist_ok=True)
    document = {"instance": instance, "resolved": resolved,
                "eval_report": OFFICIAL_REPORT if report is None else report}
    document.update(extra)
    return _write(os.path.join(str(run_dir), "row.json"), document)


def _run_dir_name(instance, arm="baseline", seed=0, index=1, mode="standalone"):
    return (f"20260101T000000Z__{index:03d}__claude__{instance}__{arm}"
            f"__s{seed}__{mode}")


def _graded_task(cell_root, instance, arm="baseline", seed=0, index=1, conversations=1,
                 resolved=True, report=None, **extra):
    """One finished task: its transcript AND the graded row the driver writes after it."""
    run_dir = os.path.join(str(cell_root), _run_dir_name(instance, arm=arm, seed=seed,
                                                         index=index))
    _transcript(run_dir, conversations=conversations)
    _row(run_dir, instance, resolved=resolved, report=report, **extra)
    return run_dir


# --- the selection, and the assertion that the two documents agree ---------------------------

def test_derived_scores_do_not_qualify_as_official():
    record = qualification.read_grading({
        "resolved": True, "eval_report": {"tests_status": {}, "derived_grading_profile": "local"}})
    assert record["by"] == "derived" and record["profile"] == "local"
    summary = qualification.grading_summary([{"grading": {"task": record}}])
    assert summary["graded"] == 1 and summary["graded_by_official_grader"] == 0


def test_the_frozen_selection_is_the_277_task_campaign():
    selection = qualification.load_selection()
    assert len(selection) == 277
    assert selection.arms == list(qualification.ARMS)
    assert selection.seeds == [0, 1, 2]
    assert len(selection.repos) == 6
    # The arithmetic the ticket publishes: 277 tasks x 4 arms x 3 seeds, in 6x4x3 cells.
    assert len(selection) * len(selection.arms) * len(selection.seeds) == 3324
    assert len(qualification.cells(selection)) == 6 * 4 * 3 == 72


def test_the_manifest_and_the_workload_record_are_asserted_to_agree(tmp_path):
    tasks = [("django__django-7530", "django/django"),
             ("django__django-10097", "django/django")]
    manifest, workload = _documents(tasks)
    assert qualification.require_agreement(manifest, workload) == []
    selection = qualification.load_selection(_write(tmp_path / "m.json", manifest),
                                            _write(tmp_path / "w.json", workload))
    assert selection.order == ["django__django-7530", "django__django-10097"]


def test_a_reordered_selection_is_refused_before_any_cell(tmp_path):
    tasks = [("django__django-7530", "django/django"),
             ("django__django-10097", "django/django")]
    manifest, workload = _documents(tasks)
    workload["groups"]["django/django"] = list(reversed(workload["groups"]["django/django"]))
    drift = qualification.require_agreement(manifest, workload)
    assert [entry["what"] for entry in drift] == ["order"]
    with pytest.raises(qualification.SelectionDrift, match="selection-drift"):
        qualification.load_selection(_write(tmp_path / "m.json", manifest),
                                     _write(tmp_path / "w.json", workload))


def test_an_arm_the_mechanism_module_does_not_name_is_refused(tmp_path):
    tasks = [("django__django-7530", "django/django")]
    manifest, workload = _documents(tasks, arms=list(qualification.ARMS) + ["code-memory-extra"])
    drift = qualification.require_agreement(manifest, workload)
    assert "arms" in [entry["what"] for entry in drift]


def test_the_published_image_tag_must_match_the_one_the_harness_names(tmp_path):
    tasks = [("django__django-7530", "django/django")]
    manifest, workload = _documents(tasks)
    manifest["sequences"][0]["tasks"][0]["image_tag"] = "swebench/sweb.eval.x86_64.pinned:latest"
    drift = qualification.require_agreement(manifest, workload)
    assert [entry["what"] for entry in drift] == ["image_tag"]


# --- the image preflight --------------------------------------------------------------------

def test_the_preflight_asks_the_daemon_and_never_pulls(tmp_path, monkeypatch):
    """The whole point: presence is asked with `image inspect`, which cannot fetch."""
    asked = []

    class Completed:
        returncode = 0
        stdout = "sha256:abc\n"
        stderr = ""

    def fake_run(command, **kwargs):
        asked.append(list(command))
        return Completed()

    monkeypatch.setattr(qualification.subprocess, "run", fake_run)
    probe = qualification.DockerProbe()
    assert probe.available() == "sha256:abc"
    assert probe.present("swebench/sweb.eval.x86_64.x:latest") is True
    verbs = [command[1] for command in asked]
    assert verbs == ["version", "image"], asked
    assert asked[1][:3] == ["docker", "image", "inspect"]
    flat = " ".join(" ".join(command) for command in asked)
    assert " pull " not in f" {flat} " and " run " not in f" {flat} "


def test_a_missing_image_is_insufficient_evidence_naming_the_instance_ids(tmp_path):
    tasks = [("django__django-7530", "django/django"),
             ("django__django-10097", "django/django"),
             ("sympy__sympy-11618", "sympy/sympy")]
    manifest, workload = _documents(tasks, repos=("django/django", "sympy/sympy"))
    selection = qualification.load_selection(_write(tmp_path / "m.json", manifest),
                                            _write(tmp_path / "w.json", workload))
    held = qualification.image_for("django__django-7530")
    preflight = qualification.image_preflight(selection, probe=Recorder(present=[held]))
    document = preflight.as_document()
    assert document["required"] == 3 and document["present"] == 1
    assert document["verdict"] == "insufficient_evidence"
    assert document["missing_instance_ids"] == ["django__django-10097", "sympy__sympy-11618"]
    assert [entry["instance_id"] for entry in document["missing_images"]] == \
        ["django__django-10097", "sympy__sympy-11618"]


def test_a_daemon_that_cannot_answer_is_not_a_corpus_of_missing_images(tmp_path):
    """A broken host must not read as 277 absent images: that is a fact about this machine."""
    with pytest.raises(qualification.PreflightRefusal) as raised:
        qualification.image_preflight(object(), probe=NoDaemon())
    assert raised.value.code == "no-docker"


def test_a_cell_with_no_local_image_is_never_attempted(tmp_path):
    """The cell is recorded as insufficient evidence and the executor is never called."""
    tasks = [("django__django-7530", "django/django")]
    manifest, workload = _documents(tasks)
    selection = qualification.load_selection(_write(tmp_path / "m.json", manifest),
                                            _write(tmp_path / "w.json", workload))
    calls = []
    document = qualification.run(
        selection, str(tmp_path / "state"), str(tmp_path / "results"),
        execute=lambda cell, pending: calls.append(pending),
        probe=Recorder(present=[]), echo=False)
    assert calls == []
    assert document["verdict"] == "insufficient_evidence"
    assert document["cells"][0]["verdict"] == "insufficient_evidence"
    assert document["cells"][0]["missing_images"] == ["django__django-7530"]
    assert document["totals"]["task_cells_executed"] == 0
    state = qualification.RunState.load(
        os.path.join(str(tmp_path / "state"), "baseline", "django_s0.json"))
    assert state.task("django__django-7530")["reason"] == "insufficient_evidence"
    assert state.task("django__django-7530")["state"] == "pending"


def test_a_refused_cell_names_a_count_and_the_ids_rather_than_raw_tuples(tmp_path):
    """#159: a published reason is prose. `[('id', 'image'), ...]` is not a sentence."""
    tasks = [("django__django-7530", "django/django"),
             ("django__django-10097", "django/django")]
    manifest, workload = _documents(tasks)
    selection = qualification.load_selection(_write(tmp_path / "m.json", manifest),
                                            _write(tmp_path / "w.json", workload))
    document = qualification.run(selection, str(tmp_path / "state"), str(tmp_path / "results"),
                                arms=["baseline"], seeds=[0],
                                execute=lambda cell, pending: None,
                                probe=Recorder(present=[]), echo=False)
    reason = document["cells"][0]["reason"]
    assert reason.startswith("2 of 2 image(s) are not present locally")
    assert "django__django-7530" in reason and "django__django-10097" in reason
    assert "[(" not in reason and "swebench/" not in reason
    # The ids are still machine-readable, once, in their own field.
    assert document["cells"][0]["missing_images"] == ["django__django-7530",
                                                     "django__django-10097"]


# --- one conversation per task, no retry, counted -------------------------------------------

def test_a_second_conversation_in_one_task_is_detected(tmp_path):
    expected = ["django__django-7530"]
    cell_root = tmp_path / "baseline" / "django_s0"
    _transcript(cell_root / _run_dir_name("django__django-7530"), conversations=2)
    accounting = qualification.account_conversations(str(cell_root), expected)
    assert accounting.per_task["django__django-7530"] == 2
    codes = [problem["code"] for problem in accounting.problems()]
    assert codes == ["multi-conversation"]
    assert "second learning unit" in accounting.problems()[0]["detail"]


def test_a_task_started_twice_is_detected_as_a_retry(tmp_path):
    """Two run directories for one task is the retry #154 removes, whatever the traces say."""
    expected = ["django__django-7530"]
    cell_root = tmp_path / "baseline" / "django_s0"
    _transcript(cell_root / _run_dir_name("django__django-7530", index=1))
    _transcript(cell_root / _run_dir_name("django__django-7530", index=2))
    accounting = qualification.account_conversations(str(cell_root), expected)
    codes = sorted(problem["code"] for problem in accounting.problems())
    assert codes == ["multi-conversation", "second-attempt"]
    assert accounting.second_attempts == ["django__django-7530"]


def test_a_task_with_no_trace_is_refused_rather_than_counted_as_run(tmp_path):
    expected = ["django__django-7530"]
    accounting = qualification.account_conversations(str(tmp_path / "nothing"), expected)
    assert accounting.per_task == {"django__django-7530": 0}
    assert accounting.missing == ["django__django-7530"]
    assert [problem["code"] for problem in accounting.problems()] == ["no-trace"]


def test_a_run_directory_naming_no_task_is_not_folded_into_a_neighbour(tmp_path):
    expected = ["django__django-7530"]
    cell_root = tmp_path / "baseline" / "django_s0"
    _transcript(cell_root / _run_dir_name("django__django-7530"))
    _transcript(cell_root / _run_dir_name("someone__else-1234"))
    accounting = qualification.account_conversations(str(cell_root), expected)
    assert accounting.per_task == {"django__django-7530": 1}
    assert accounting.unattributed == [_run_dir_name("someone__else-1234")]
    assert [problem["code"] for problem in accounting.problems()] == ["unattributed-run"]


def test_a_second_attempt_in_the_recorded_state_is_refused(tmp_path):
    tasks = [("django__django-7530", "django/django")]
    manifest, workload = _documents(tasks)
    selection = qualification.load_selection(_write(tmp_path / "m.json", manifest),
                                            _write(tmp_path / "w.json", workload))
    state = qualification.RunState(tmp_path / "s.json")
    state.record("django__django-7530", "executed", base_commit="sha-django__django-7530",
                 conversations=1)
    state.record("django__django-7530", "executed", base_commit="sha-django__django-7530",
                 conversations=1)
    with pytest.raises(qualification.StateRefusal, match="patch-accumulation"):
        qualification.require_code_reset(state, selection)


def test_a_task_that_ran_on_another_commit_is_refused(tmp_path):
    """A wrong base_commit means the code was not reset to this task's own starting point."""
    tasks = [("django__django-7530", "django/django")]
    manifest, workload = _documents(tasks)
    selection = qualification.load_selection(_write(tmp_path / "m.json", manifest),
                                            _write(tmp_path / "w.json", workload))
    state = qualification.RunState(tmp_path / "s.json")
    state.record("django__django-7530", "executed", base_commit="someone-elses-sha",
                 conversations=1)
    with pytest.raises(qualification.StateRefusal, match="the selection freezes"):
        qualification.require_code_reset(state, selection)


# --- persistence and resume -----------------------------------------------------------------

def test_resuming_a_complete_cell_runs_nothing_again(tmp_path):
    tasks = [("django__django-7530", "django/django")]
    # The SELECTION stays the four-arm campaign: a document that dropped an arm would not be
    # the frozen workload. Narrowing to one arm is the RUN's choice, made below.
    manifest, workload = _documents(tasks, seeds=[0])
    selection = qualification.load_selection(_write(tmp_path / "m.json", manifest),
                                            _write(tmp_path / "w.json", workload))
    calls = []

    def executor(cell, pending):
        calls.append(list(pending))
        _graded_task(tmp_path / "results" / cell.arm / f"{cell.repo_tag}_s{cell.seed}",
                     pending[0], arm=cell.arm, seed=cell.seed)

    first = qualification.run(selection, str(tmp_path / "state"), str(tmp_path / "results"),
                              arms=["baseline"], execute=executor, probe=Recorder(
                                  present=[qualification.image_for("django__django-7530")]),
                              echo=False)
    assert first["verdict"] == "executed"
    assert calls == [["django__django-7530"]]

    second = qualification.run(selection, str(tmp_path / "state"), str(tmp_path / "results"),
                               arms=["baseline"], execute=executor, probe=Recorder(
                                   present=[qualification.image_for("django__django-7530")]),
                               echo=False)
    assert calls == [["django__django-7530"]]          # nothing ran twice
    assert second["verdict"] == "executed"
    assert second["cells"][0]["resumed"] == "already complete"
    assert second["cells"][0]["pending"] == 0


def test_resuming_a_partial_cell_runs_the_unfinished_ones_and_no_others(tmp_path):
    """The finished task's run directory stays in the cell, and stays attributed.

    Resuming does not delete the directory of the task it already ran, so a counter that
    resolves run-dir names against the PENDING list alone calls that directory
    `unattributed-run` and flips a resumed cell to insufficient_evidence. The seed here is
    the real resume: the finished task's transcript and row are on disk, where a resume
    finds them.
    """
    tasks = [("django__django-7530", "django/django"),
             ("django__django-10097", "django/django")]
    manifest, workload = _documents(tasks, seeds=[0])
    selection = qualification.load_selection(_write(tmp_path / "m.json", manifest),
                                            _write(tmp_path / "w.json", workload))
    state_path = tmp_path / "state" / "baseline" / "django_s0.json"
    state = qualification.RunState(str(state_path))
    state.record("django__django-7530", "executed", base_commit="sha-django__django-7530",
                 conversations=1)
    state.save()
    cell_root = tmp_path / "results" / "baseline" / "django_s0"
    _graded_task(cell_root, "django__django-7530")

    calls = []

    def executor(cell, pending):
        calls.append(list(pending))
        for instance in pending:
            _graded_task(cell_root, instance)

    document = qualification.run(
        selection, str(tmp_path / "state"), str(tmp_path / "results"), arms=["baseline"],
        execute=executor,
        probe=Recorder(present=[qualification.image_for(instance) for instance, _ in tasks]),
        echo=False)
    # The finished task was not re-run, and the unfinished one was not skipped.
    assert calls == [["django__django-10097"]]
    assert document["verdict"] == "executed"
    accounting = document["cells"][0]["conversations"]
    assert accounting["unattributed"] == []
    assert accounting["problems"] == []
    assert accounting["per_task"] == {"django__django-7530": 1, "django__django-10097": 1}
    resumed = qualification.RunState.load(str(state_path))
    assert len(resumed.task("django__django-7530")["attempts"]) == 1      # still one
    assert resumed.task("django__django-10097")["state"] == "executed"


def test_a_resumed_cell_whose_image_is_gone_is_refused_before_the_executor_runs(tmp_path):
    """A resume is not a licence to skip the preflight.

    `te_harness.swebench._start` issues a bare `docker run`, and `docker run` pulls on a
    miss. So the resumed path asks the daemon too: an image that disappeared between two
    invocations must produce a refusal, not a container whose inputs nobody attested.
    """
    tasks = [("django__django-7530", "django/django"),
             ("django__django-10097", "django/django")]
    manifest, workload = _documents(tasks, seeds=[0])
    selection = qualification.load_selection(_write(tmp_path / "m.json", manifest),
                                            _write(tmp_path / "w.json", workload))
    state_path = tmp_path / "state" / "baseline" / "django_s0.json"
    state = qualification.RunState(str(state_path))
    state.record("django__django-7530", "executed", base_commit="sha-django__django-7530",
                 conversations=1)
    state.save()
    cell_root = tmp_path / "results" / "baseline" / "django_s0"
    _graded_task(cell_root, "django__django-7530")

    calls = []
    probe = Recorder(present=[])
    document = qualification.run(selection, str(tmp_path / "state"), str(tmp_path / "results"),
                                arms=["baseline"], seeds=[0],
                                execute=lambda cell, pending: calls.append(list(pending)),
                                probe=probe, echo=False)
    assert calls == [], "the executor ran without a fresh local image check"
    # The daemon really was asked, and only about the unfinished task.
    assert probe.asked == [qualification.image_for("django__django-10097")]
    assert document["cells"][0]["verdict"] == "insufficient_evidence"
    assert document["cells"][0]["missing_images"] == ["django__django-10097"]
    assert document["totals"]["cells_executed"] == 0


def test_a_task_that_consumed_a_conversation_is_terminal_and_never_retried(tmp_path):
    """#136: one conversation per task, "sans seconde tentative ni retry".

    A task refused for attesting two conversations has already spent its conversation. It is
    therefore NOT pending again on the next invocation: re-running it would be the retry,
    whatever the refusal says.
    """
    tasks = [("django__django-7530", "django/django")]
    manifest, workload = _documents(tasks, seeds=[0])
    selection = qualification.load_selection(_write(tmp_path / "m.json", manifest),
                                            _write(tmp_path / "w.json", workload))
    calls = []
    cell_root = tmp_path / "results" / "baseline" / "django_s0"

    def executor(cell, pending):
        calls.append(list(pending))
        _graded_task(cell_root, pending[0], conversations=2)

    first = qualification.run(selection, str(tmp_path / "state"), str(tmp_path / "results"),
                              arms=["baseline"], seeds=[0], execute=executor,
                              probe=Recorder(present=[qualification.image_for(
                                  "django__django-7530")]), echo=False)
    assert first["cells"][0]["verdict"] == "insufficient_evidence"
    state = qualification.RunState.load(
        str(tmp_path / "state" / "baseline" / "django_s0.json"))
    assert state.task("django__django-7530")["state"] == "refused"
    assert state.pending(["django__django-7530"]) == []

    second = qualification.run(selection, str(tmp_path / "state"), str(tmp_path / "results"),
                               arms=["baseline"], seeds=[0], execute=executor,
                               probe=Recorder(present=[qualification.image_for(
                                   "django__django-7530")]), echo=False)
    assert calls == [["django__django-7530"]], "the refused task was retried"
    assert second["verdict"] == "insufficient_evidence", \
        "a cell holding a refused task is not a completed cell"
    assert second["cells"][0]["resumed"] == "already complete"
    assert [reason["code"] for reason in second["cells"][0]["refusals"]] == ["multi-conversation"]


def test_a_task_that_consumed_no_conversation_is_offered_again(tmp_path):
    """The other direction: a task refused for a MISSING image spent nothing, so it is retried."""
    tasks = [("django__django-7530", "django/django")]
    manifest, workload = _documents(tasks, seeds=[0])
    selection = qualification.load_selection(_write(tmp_path / "m.json", manifest),
                                            _write(tmp_path / "w.json", workload))
    absent = qualification.run(selection, str(tmp_path / "state"), str(tmp_path / "results"),
                               arms=["baseline"], seeds=[0],
                               execute=lambda cell, pending: None, probe=Recorder(present=[]),
                               echo=False)
    assert absent["cells"][0]["verdict"] == "insufficient_evidence"
    state = qualification.RunState.load(
        str(tmp_path / "state" / "baseline" / "django_s0.json"))
    assert state.pending(["django__django-7530"]) == ["django__django-7530"]

    calls = []
    cell_root = tmp_path / "results" / "baseline" / "django_s0"

    def executor(cell, pending):
        calls.append(list(pending))
        _graded_task(cell_root, pending[0])

    present = qualification.run(selection, str(tmp_path / "state"), str(tmp_path / "results"),
                                arms=["baseline"], seeds=[0], execute=executor,
                                probe=Recorder(present=[qualification.image_for(
                                    "django__django-7530")]), echo=False)
    assert calls == [["django__django-7530"]]
    assert present["cells"][0]["verdict"] == "executed"


def test_the_state_file_is_written_atomically_and_read_back_identically(tmp_path):
    state = qualification.RunState(tmp_path / "deep" / "s.json")
    state.record("django__django-7530", "executed", base_commit="sha", conversations=1)
    path = state.save()
    assert os.path.exists(path)
    assert not os.path.exists(path + ".tmp")
    assert qualification.RunState.load(path).as_document() == state.as_document()


# --- the blank launch: a plan and a preflight, and no cell state at all (#184) -----------------

def test_a_dry_run_publishes_its_plan_and_leaves_the_task_to_the_execution_after_it(tmp_path):
    """#184: the blank launch attempts nothing, so nothing may be recorded as attempted.

    `main()`'s `--dry-run` handed `run` a no-op executor. The loop then read a cell root
    nothing had written, counted zero conversations, and recorded every pending task as
    `refused`/`no-trace` -- a refusal the dry run never observed. The next real invocation on
    those same roots read that state as `already complete` and called the executor zero times.
    A dry run publishes its plan and its preflight; it writes no cell resume state.
    """
    tasks = [("django__django-7530", "django/django"),
             ("django__django-10097", "django/django")]
    manifest, workload = _documents(tasks, seeds=[0])
    selection = qualification.load_selection(_write(tmp_path / "m.json", manifest),
                                            _write(tmp_path / "w.json", workload))
    state_root, results_root = str(tmp_path / "state"), str(tmp_path / "results")
    present = [qualification.image_for(instance) for instance, _ in tasks]
    attempts = []

    plan = qualification.run(selection, state_root, results_root, arms=["baseline"], seeds=[0],
                             execute=lambda cell, pending: attempts.append(list(pending)),
                             probe=Recorder(present=present), dry_run=True, echo=False)
    # It publishes the plan it was asked for...
    assert plan["dry_run"] is True
    assert plan["executor"] == "none (dry run: nothing was attempted)"
    assert [cell["key"] for cell in plan["cells"]] == ["baseline/django_s0"]
    assert plan["cells"][0]["tasks"] == 2 and plan["cells"][0]["pending"] == 2
    # ... and the preflight, which is the evidence it exists to collect.
    assert plan["preflight"] == {"probe": plan["preflight"]["probe"], "docker": "29.5.2",
                                "cells_preflighted": 1, "required": 2, "present": 2,
                                "missing": 0,
                                # This invocation asked the daemon itself, so nothing here
                                # is republished from a state (#159, resume path).
                                "recorded": False}
    # ... and it attempts nothing: no executor call, and no state file on disk.
    assert attempts == []
    assert not os.path.exists(os.path.join(state_root, "baseline", "django_s0.json"))

    calls = []

    def executor(cell, pending):
        calls.append(list(pending))
        cell_root = tmp_path / "results" / cell.arm / f"{cell.repo_tag}_s{cell.seed}"
        for instance in pending:
            _graded_task(cell_root, instance, arm=cell.arm, seed=cell.seed)

    executed = qualification.run(selection, state_root, results_root, arms=["baseline"],
                                 seeds=[0], execute=executor,
                                 probe=Recorder(present=present), echo=False)
    # The execution the blank launch was preparing still has both tasks to do.
    assert calls == [["django__django-7530", "django__django-10097"]]
    assert executed["cells"][0]["verdict"] == "executed"


def test_a_dry_run_preserves_an_execution_state_it_reads(tmp_path):
    """#184: a blank launch reads a resume, it never rewrites one.

    The state is the resume proof: one conversation per task, no retry, a `base_commit` and a
    grading verdict per executed task (#136/#154). A dry run that saved over it -- even to
    restate the same verdict -- could drop an attempt, a grade, or a reason, so the file must
    come back byte for byte, and the execution that follows must still be offered exactly the
    task that is left.
    """
    tasks = [("django__django-7530", "django/django"),
             ("django__django-10097", "django/django")]
    manifest, workload = _documents(tasks, seeds=[0])
    selection = qualification.load_selection(_write(tmp_path / "m.json", manifest),
                                            _write(tmp_path / "w.json", workload))
    state_root, results_root = str(tmp_path / "state"), str(tmp_path / "results")
    state_path = os.path.join(state_root, "baseline", "django_s0.json")
    state = qualification.RunState(state_path)
    state.record("django__django-7530", "executed",
                 base_commit="sha-django__django-7530", conversations=1, cycle=0,
                 grading={"graded": True, "resolved": True, "by": "official", "mark": ""})
    state.save()
    with open(state_path, encoding="utf-8") as handle:
        before = handle.read()
    cell_root = tmp_path / "results" / "baseline" / "django_s0"
    _graded_task(cell_root, "django__django-7530")
    present = [qualification.image_for(instance) for instance, _ in tasks]
    calls = []
    probe = Recorder(present=present)

    plan = qualification.run(selection, state_root, results_root, arms=["baseline"], seeds=[0],
                             execute=lambda cell, pending: calls.append(list(pending)),
                             probe=probe, dry_run=True, echo=False)
    assert calls == []
    with open(state_path, encoding="utf-8") as handle:
        assert handle.read() == before, "the blank launch rewrote the resume state"
    # The plan still says the truth about that state: one task done, one still to do, and the
    # daemon was asked about that one only.
    assert plan["cells"][0]["pending"] == 1
    assert probe.asked == [qualification.image_for("django__django-10097")]
    assert plan["preflight"]["cells_preflighted"] == 1
    assert plan["preflight"]["missing"] == 0

    def executor(cell, pending):
        calls.append(list(pending))
        for instance in pending:
            _graded_task(cell_root, instance, arm=cell.arm, seed=cell.seed)

    executed = qualification.run(selection, state_root, results_root, arms=["baseline"],
                                 seeds=[0], execute=executor,
                                 probe=Recorder(present=present), echo=False)
    assert calls == [["django__django-10097"]]
    assert executed["cells"][0]["verdict"] == "executed"
    resumed = qualification.RunState.load(state_path)
    assert len(resumed.task("django__django-7530")["attempts"]) == 1
    assert resumed.task("django__django-7530")["grading"]["by"] == "official"
    assert resumed.task("django__django-10097")["state"] == "executed"


def test_the_dry_run_command_leaves_the_roots_it_plans_against_ready_to_run(
        tmp_path, monkeypatch):
    """#184, where the bug lived: `main --dry-run`, then the execution, on the same roots.

    `main` handed `run` a no-op executor, so the loop read a cell root nothing had written and
    recorded `refused`/`no-trace` for every task. The plan is published here, the state
    directory stays without a cell file, and the execution that follows still gets its task.
    """
    tasks = [("django__django-7530", "django/django")]
    manifest, workload = _documents(tasks, seeds=[0])
    manifest_path = str(_write(tmp_path / "m.json", manifest))
    workload_path = str(_write(tmp_path / "w.json", workload))
    state_root, results_root = str(tmp_path / "state"), str(tmp_path / "results")
    out = str(tmp_path / "plan.json")
    present = [qualification.image_for("django__django-7530")]
    monkeypatch.setattr(qualification, "DockerProbe",
                        lambda *arguments, **keywords: Recorder(present=present))
    code = qualification.main(["--dry-run", "--manifest", manifest_path,
                               "--workload", workload_path, "--state-root", state_root,
                               "--results-root", results_root, "--repo", "django/django",
                               "--arm", "baseline", "--seed", "0", "--tasks", "1",
                               "--out", out])
    assert code == 2, "a blank launch that attempted nothing is not an executed run"
    with open(out, encoding="utf-8") as handle:
        plan = json.load(handle)
    assert plan["dry_run"] is True
    assert plan["cells"][0]["key"] == "baseline/django_s0"
    assert plan["preflight"]["cells_preflighted"] == 1
    assert plan["preflight"]["present"] == 1 and plan["preflight"]["missing"] == 0
    assert not os.path.exists(os.path.join(state_root, "baseline", "django_s0.json"))

    selection = qualification.load_selection(manifest_path, workload_path)
    calls = []

    def executor(cell, pending):
        calls.append(list(pending))
        for instance in pending:
            _graded_task(tmp_path / "results" / cell.arm / f"{cell.repo_tag}_s{cell.seed}",
                         instance, arm=cell.arm, seed=cell.seed)

    executed = qualification.run(selection, state_root, results_root, arms=["baseline"],
                                 seeds=[0], repos=["django/django"], window=1,
                                 execute=executor, probe=Recorder(present=present), echo=False)
    assert calls == [["django__django-7530"]], "the dry run left the task recorded as done"
    assert executed["cells"][0]["verdict"] == "executed"


def test_a_blank_launch_publishes_a_refused_preflight_and_still_records_nothing(tmp_path):
    """The preflight evidence is kept in the refused direction too (#184).

    A plan exists to say what is missing before anything is attempted. An absent image -- and
    a daemon that cannot answer at all -- are published in the plan, and neither is written to
    the state as a task marker: a `pending` line this invocation invented is still a write to
    somebody's resume.
    """
    tasks = [("django__django-7530", "django/django"),
             ("django__django-10097", "django/django")]
    manifest, workload = _documents(tasks, seeds=[0])
    selection = qualification.load_selection(_write(tmp_path / "m.json", manifest),
                                            _write(tmp_path / "w.json", workload))
    state_root, results_root = str(tmp_path / "state"), str(tmp_path / "results")
    absent = qualification.run(selection, state_root, results_root, arms=["baseline"],
                               seeds=[0], execute=lambda cell, pending: None, dry_run=True,
                               probe=Recorder(present=[qualification.image_for(
                                   "django__django-7530")]), echo=False)
    assert absent["cells"][0]["missing_images"] == ["django__django-10097"]
    assert absent["cells"][0]["reason"].startswith("1 of 2 image(s) are not present locally")
    assert absent["missing_instance_ids"] == ["django__django-10097"]
    assert absent["verdict"] == "insufficient_evidence"
    assert not os.path.exists(os.path.join(state_root, "baseline", "django_s0.json"))

    quiet_root = str(tmp_path / "quiet-state")
    quiet = qualification.run(selection, quiet_root, str(tmp_path / "quiet-results"),
                              arms=["baseline"], seeds=[0], dry_run=True, probe=NoDaemon(),
                              echo=False)
    assert quiet["cells"][0]["code"] == "no-docker"
    assert not os.path.exists(os.path.join(quiet_root, "baseline", "django_s0.json"))


# --- the command the campaign runs ------------------------------------------------------------

def test_the_driver_command_runs_a_campaign_by_default_and_development_only_when_asked():
    """A runner that always appends `--development` can never produce a qualified result."""
    cell = qualification.Cell("code-memory-only", "sympy/sympy", 2)
    campaign = qualification.driver_command(cell, "/tmp/tasks.json", "/tmp/results")
    assert "--development" not in campaign
    assert campaign[campaign.index("--benchmark-protocol") + 1] == comparative.PROTOCOL
    assert campaign[campaign.index("--arm") + 1] == "code-memory-only"
    assert campaign[campaign.index("--seed") + 1] == "2"
    assert campaign[campaign.index("--runner") + 1] == "te_harness.swebench:make_runner"
    # No retry flag and no second attempt surface is offered at all.
    assert not any(flag in campaign for flag in ("--retry", "--attempts", "--restart"))
    development = qualification.driver_command(cell, "/tmp/tasks.json", "/tmp/results",
                                              development=True)
    assert "--development" in development
    # A later cycle must inherit the cell's learning: nothing may reset it.
    assert "--fresh" not in campaign and "--fresh" not in development


def test_the_executor_hands_the_driver_only_the_pending_tasks_in_frozen_order(tmp_path):
    tasks = [{"instance_id": "a__a-1"}, {"instance_id": "b__b-2"}, {"instance_id": "c__c-3"}]
    executor = qualification.DriverExecutor(tasks, str(tmp_path), echo=False)
    cell = qualification.Cell("baseline", "a/a", 0)
    path = executor.tasks_file(cell, ["c__c-3", "a__a-1"])
    held = json.loads(open(path, encoding="utf-8").read())
    assert [task["instance_id"] for task in held] == ["a__a-1", "c__c-3"]


# --- grading, as machinery -------------------------------------------------------------------

def test_an_executed_task_records_the_grading_verdict_the_row_carries(tmp_path):
    """`executed` alone says a conversation happened. Grading is a second, separate fact."""
    tasks = [("django__django-7530", "django/django")]
    manifest, workload = _documents(tasks, seeds=[0])
    selection = qualification.load_selection(_write(tmp_path / "m.json", manifest),
                                            _write(tmp_path / "w.json", workload))
    cell_root = tmp_path / "results" / "baseline" / "django_s0"
    document = qualification.run(
        selection, str(tmp_path / "state"), str(tmp_path / "results"), arms=["baseline"],
        seeds=[0],
        execute=lambda cell, pending: _graded_task(cell_root, pending[0], resolved=True),
        probe=Recorder(present=[qualification.image_for("django__django-7530")]), echo=False)
    grading = document["grading"]
    assert grading["graded"] == 1 and grading["ungraded"] == 0
    assert grading["graded_by_official_grader"] == 1
    assert document["cells"][0]["grading"] == {
        "django__django-7530": {"graded": True, "resolved": True, "by": "official",
                                "mark": ""}}


def test_a_row_that_only_states_a_verdict_is_graded_but_not_by_the_official_grader(tmp_path):
    tasks = [("django__django-7530", "django/django")]
    manifest, workload = _documents(tasks, seeds=[0])
    selection = qualification.load_selection(_write(tmp_path / "m.json", manifest),
                                            _write(tmp_path / "w.json", workload))
    cell_root = tmp_path / "results" / "baseline" / "django_s0"
    document = qualification.run(
        selection, str(tmp_path / "state"), str(tmp_path / "results"), arms=["baseline"],
        seeds=[0],
        execute=lambda cell, pending: _graded_task(
            cell_root, pending[0], report={}, graded_by="stub"),
        probe=Recorder(present=[qualification.image_for("django__django-7530")]), echo=False)
    assert document["cells"][0]["grading"]["django__django-7530"]["by"] == "stated"
    assert document["grading"]["graded_by_official_grader"] == 0
    assert document["campaign_qualified"] is False
    assert "graded-by-official-grader" in [reason["code"]
                                           for reason in document["campaign_reasons"]]


def test_a_task_with_a_conversation_and_no_graded_row_is_refused_and_not_retried(tmp_path):
    """The conversation is spent; the missing grade is recorded, never repaired by a re-run."""
    tasks = [("django__django-7530", "django/django")]
    manifest, workload = _documents(tasks, seeds=[0])
    selection = qualification.load_selection(_write(tmp_path / "m.json", manifest),
                                            _write(tmp_path / "w.json", workload))
    calls = []
    cell_root = tmp_path / "results" / "baseline" / "django_s0"

    def executor(cell, pending):
        calls.append(list(pending))
        _transcript(os.path.join(str(cell_root), _run_dir_name(pending[0])))

    first = qualification.run(selection, str(tmp_path / "state"), str(tmp_path / "results"),
                              arms=["baseline"], seeds=[0], execute=executor,
                              probe=Recorder(present=[qualification.image_for(
                                  "django__django-7530")]), echo=False)
    assert first["cells"][0]["verdict"] == "insufficient_evidence"
    assert [reason["code"] for reason in first["cells"][0]["refusals"]] == ["ungraded"]
    qualification.run(selection, str(tmp_path / "state"), str(tmp_path / "results"),
                      arms=["baseline"], seeds=[0], execute=executor,
                      probe=Recorder(present=[qualification.image_for(
                          "django__django-7530")]), echo=False)
    assert calls == [["django__django-7530"]], "an ungraded task was retried"


# --- several cycles, and delivery in a later one ----------------------------------------------

def test_the_selection_is_split_into_consecutive_cycles_that_cover_it_once():
    order = ["a__a-1", "a__a-2", "a__a-3", "a__a-4", "a__a-5"]
    assert qualification.cycle_windows(order, 1) == [order]
    assert qualification.cycle_windows(order, 2) == [order[:3], order[3:]]
    assert qualification.cycle_windows(order, 3) == [order[:2], order[2:4], order[4:]]
    flat = [instance for window in qualification.cycle_windows(order, 3) for instance in window]
    assert flat == order, "a cycle split must not drop or repeat a task"


@pytest.mark.parametrize("arm", ["code-memory-only", "code-memory-microskills"])
def test_a_campaign_runs_one_driver_call_per_cycle_and_delivers_in_the_later_one(tmp_path, arm):
    """#159: several cycles, and tasks that come AFTER the learning was folded.

    The cycles are the same cell, run in order: the second window's driver call must inherit
    the cell root the first one wrote (no `--fresh`), and a task of the second window is only
    'delivered later' when its row shows a card injected from the previous cycle's fold.
    """
    tasks = [("django__django-7530", "django/django"),
             ("django__django-10097", "django/django")]
    manifest, workload = _documents(tasks, seeds=[0])
    selection = qualification.load_selection(_write(tmp_path / "m.json", manifest),
                                            _write(tmp_path / "w.json", workload))
    cell_root = tmp_path / "results" / arm / "django_s0"
    seen = []

    def executor(cell, pending):
        seen.append(list(pending))
        for instance in pending:
            later = instance == "django__django-10097"
            _graded_task(cell_root, instance, arm=arm,
                         cards_injected=1 if later else 0,
                         code_memory_injected_chars=120 if later else 0)

    document = qualification.run(selection, str(tmp_path / "state"), str(tmp_path / "results"),
                                arms=[arm], seeds=[0], cycles=2, execute=executor,
                                probe=Recorder(present=[qualification.image_for(instance)
                                                        for instance, _ in tasks]), echo=False)
    assert seen == [["django__django-7530"], ["django__django-10097"]]
    assert document["cycles"] == 2
    cells = document["cells"][0]
    assert cells["verdict"] == "executed"
    state = qualification.RunState.load(
        str(tmp_path / "state" / arm / "django_s0.json"))
    assert state.task("django__django-7530")["cycle"] == 0
    assert state.task("django__django-10097")["cycle"] == 1
    assert cells["delivery"] == {"later_tasks": 1, "later_delivered": 1}
    # On a Code Memory arm, two cycles without a later delivery would be a cell refusal.
    assert "single-cycle" not in [reason["code"] for reason in document["campaign_reasons"]]
    assert "later-delivery" not in [reason["code"] for reason in cells["refusals"]]


@pytest.mark.parametrize("arm", ["code-memory-only", "code-memory-microskills"])
def test_a_code_memory_later_cycle_that_delivered_nothing_is_named(tmp_path, arm):
    tasks = [("django__django-7530", "django/django"),
             ("django__django-10097", "django/django")]
    manifest, workload = _documents(tasks, seeds=[0])
    selection = qualification.load_selection(_write(tmp_path / "m.json", manifest),
                                            _write(tmp_path / "w.json", workload))
    cell_root = tmp_path / "results" / arm / "django_s0"
    document = qualification.run(
        selection, str(tmp_path / "state"), str(tmp_path / "results"), arms=[arm],
        seeds=[0], cycles=2,
        execute=lambda cell, pending: [_graded_task(
            cell_root, instance, arm=arm, cards_injected=0, code_memory_injected_chars=0)
                                       for instance in pending],
        probe=Recorder(present=[qualification.image_for(instance) for instance, _ in tasks]),
        echo=False)
    assert document["cells"][0]["delivery"] == {"later_tasks": 1, "later_delivered": 0}
    codes = [reason["code"] for reason in document["cells"][0]["refusals"]]
    assert "later-delivery" in codes

    resumed = qualification.run(
        selection, str(tmp_path / "state"), str(tmp_path / "results"), arms=[arm],
        seeds=[0], cycles=2,
        execute=lambda cell, pending: pytest.fail("a completed cell was executed again"),
        probe=Recorder(present=[]), echo=False)
    assert resumed["cells"][0]["verdict"] == "insufficient_evidence"
    assert resumed["cells"][0]["resumed"] == "already complete"
    assert "later-delivery" in [reason["code"] for reason in resumed["cells"][0]["refusals"]]


@pytest.mark.parametrize("arm", ["baseline", "inject-only"])
def test_a_non_code_memory_cell_does_not_require_code_memory_delivery(tmp_path, arm):
    tasks = [("django__django-7530", "django/django"),
             ("django__django-10097", "django/django")]
    manifest, workload = _documents(tasks, seeds=[0])
    selection = qualification.load_selection(_write(tmp_path / "m.json", manifest),
                                            _write(tmp_path / "w.json", workload))
    cell_root = tmp_path / "results" / arm / "django_s0"

    document = qualification.run(
        selection, str(tmp_path / "state"), str(tmp_path / "results"), arms=[arm],
        seeds=[0], cycles=2,
        execute=lambda cell, pending: [_graded_task(
            cell_root, instance, arm=arm, cards_injected=0, code_memory_injected_chars=0)
                                       for instance in pending],
        probe=Recorder(present=[qualification.image_for(instance) for instance, _ in tasks]),
        echo=False)

    cell = document["cells"][0]
    assert cell["delivery"] == {"later_tasks": 1, "later_delivered": 0}
    assert cell["verdict"] == "executed", cell["refusals"]
    assert "later-delivery" not in [reason["code"] for reason in cell["refusals"]]

    resumed = qualification.run(
        selection, str(tmp_path / "state"), str(tmp_path / "results"), arms=[arm],
        seeds=[0], cycles=2,
        execute=lambda cell, pending: pytest.fail("a completed cell was executed again"),
        probe=Recorder(present=[]), echo=False)
    assert resumed["cells"][0]["verdict"] == "executed"
    assert resumed["cells"][0]["resumed"] == "already complete"
    assert "later-delivery" not in [reason["code"] for reason in resumed["cells"][0]["refusals"]]


# --- the verdict the document may reach ------------------------------------------------------

def test_a_campaign_that_meets_every_precondition_can_be_qualified(tmp_path):
    """The refusal must follow from the evidence, not from a constant.

    Four tasks, two cycles, every image present, every task one conversation graded by the
    rows the driver wrote, campaign mode: this is what a qualified run looks like, and the
    document has to be capable of saying so.
    """
    tasks = [("django__django-7530", "django/django"),
             ("django__django-10097", "django/django"),
             ("django__django-10554", "django/django"),
             ("django__django-10880", "django/django")]
    manifest, workload = _documents(tasks, seeds=[0])
    selection = qualification.load_selection(_write(tmp_path / "m.json", manifest),
                                            _write(tmp_path / "w.json", workload))
    def executor(cell, pending):
        cell_root = tmp_path / "results" / cell.arm / f"{cell.repo_tag}_s{cell.seed}"
        for index, instance in enumerate(pending):
            # Only Code Memory arms owe a later card; the other cells still run with zero.
            delivered = index and cell.arm in ("code-memory-only", "code-memory-microskills")
            _graded_task(cell_root, instance, arm=cell.arm,
                         cards_injected=1 if delivered else 0,
                         code_memory_injected_chars=90 if delivered else 0)

    document = qualification.run(
        selection, str(tmp_path / "state"), str(tmp_path / "results"), seeds=[0], cycles=2,
        execute=executor,
        probe=Recorder(present=[qualification.image_for(instance) for instance, _ in tasks]),
        echo=False)
    assert document["verdict"] == "executed"
    deliveries = {cell["arm"]: cell["delivery"]["later_delivered"]
                  for cell in document["cells"]}
    assert deliveries["baseline"] == 0
    assert deliveries["inject-only"] == 0
    assert deliveries["code-memory-only"] > 0
    assert deliveries["code-memory-microskills"] > 0
    assert document["mode"] == "campaign"
    assert document["campaign_reasons"] == []
    assert document["campaign_qualified"] is True


def test_todays_run_reaches_no_qualification_and_publishes_a_reason_per_blocker(tmp_path):
    """A no-go is a finding, so it is a list of what blocked it -- never a hard-coded false."""
    tasks = [("django__django-7530", "django/django"),
             ("django__django-10097", "django/django")]
    manifest, workload = _documents(tasks, seeds=[0])
    selection = qualification.load_selection(_write(tmp_path / "m.json", manifest),
                                            _write(tmp_path / "w.json", workload))
    document = qualification.run(selection, str(tmp_path / "state"), str(tmp_path / "results"),
                                arms=["baseline"], seeds=[0],
                                execute=lambda cell, pending: None, probe=Recorder(present=[]),
                                echo=False)
    assert document["campaign_qualified"] is False
    codes = [reason["code"] for reason in document["campaign_reasons"]]
    assert codes == ["partial-selection", "images-absent", "cells-not-executed", "grading",
                     "single-cycle"]


def test_a_development_run_is_never_a_qualification_even_when_everything_else_holds(tmp_path):
    tasks = [("django__django-7530", "django/django")]
    manifest, workload = _documents(tasks, seeds=[0])
    selection = qualification.load_selection(_write(tmp_path / "m.json", manifest),
                                            _write(tmp_path / "w.json", workload))
    cell_root = tmp_path / "results" / "baseline--development" / "django_s0"
    document = qualification.run(
        selection, str(tmp_path / "state"), str(tmp_path / "results"), arms=["baseline"],
        seeds=[0], development=True,
        execute=lambda cell, pending: _graded_task(cell_root, pending[0],
                                                    qualification="development"),
        probe=Recorder(present=[qualification.image_for("django__django-7530")]), echo=False)
    assert document["mode"] == "development"
    assert document["campaign_qualified"] is False
    codes = [reason["code"] for reason in document["campaign_reasons"]]
    assert "development-mode" in codes
    assert "development-marked-row" in codes


def test_the_document_says_the_mode_it_actually_ran_in(tmp_path):
    tasks = [("django__django-7530", "django/django")]
    manifest, workload = _documents(tasks, seeds=[0])
    selection = qualification.load_selection(_write(tmp_path / "m.json", manifest),
                                            _write(tmp_path / "w.json", workload))
    campaign = qualification.run(selection, str(tmp_path / "state"), str(tmp_path / "results"),
                                 arms=["baseline"], seeds=[0],
                                 execute=lambda cell, pending: None, probe=Recorder(),
                                 echo=False)
    assert campaign["mode"] == "campaign"
    development = qualification.run(selection, str(tmp_path / "s2"), str(tmp_path / "r2"),
                                   arms=["baseline"], seeds=[0], development=True,
                                   execute=lambda cell, pending: None, probe=Recorder(),
                                   echo=False)
    assert development["mode"] == "development"


# --- the short technical sequence, and images attested one task at a time -------------------

def test_a_window_is_the_repo_s_first_consecutive_tasks_and_nothing_after_them(tmp_path):
    """#159's arbitration: a short sequence, consecutive, from one repo -- not a sample."""
    tasks = [("django__django-7530", "django/django"),
             ("django__django-10097", "django/django"),
             ("django__django-10554", "django/django"),
             ("django__django-10880", "django/django")]
    manifest, workload = _documents(tasks, seeds=[0])
    selection = qualification.load_selection(_write(tmp_path / "m.json", manifest),
                                            _write(tmp_path / "w.json", workload))
    seen = []

    def executor(cell, pending):
        seen.append(list(pending))
        cell_root = tmp_path / "results" / cell.arm / f"{cell.repo_tag}_s{cell.seed}"
        for instance in pending:
            _graded_task(cell_root, instance, arm=cell.arm)

    document = qualification.run(
        selection, str(tmp_path / "state"), str(tmp_path / "results"),
        arms=["baseline"], seeds=[0], window=2, cycles=2, execute=executor,
        probe=Recorder(present=[qualification.image_for(instance) for instance, _ in tasks]),
        echo=False)
    assert seen == [["django__django-7530"], ["django__django-10097"]]
    state = qualification.RunState.load(
        os.path.join(str(tmp_path / "state"), "baseline", "django_s0.json"))
    assert state.document["task_order"] == ["django__django-7530", "django__django-10097"]
    assert document["window"] == 2 and document["scope"] == "technical-short"
    assert document["totals"]["task_cells"] == 2


def test_a_position_window_starts_where_the_frozen_positions_say_not_at_the_first_task(tmp_path):
    """#197: a window is a RANGE of the frozen `position`s, which a prefix cannot express.

    Positions 12..21 of `pydata/xarray` are ten tasks in the middle of that repo's order, and
    `--tasks N` and `--limit` are both prefixes: neither can name them. This selector is keyed
    off the `position` field the frozen manifest publishes -- the field
    `experiments/scripts/qualify_te_workload.py` assigns and then asserts -- so the ten ids
    are the document's answer, not a slice of whatever order a tasks file happens to hold.
    """
    tasks = [("django__django-7530", "django/django"),
             ("django__django-10097", "django/django"),
             ("django__django-10554", "django/django"),
             ("django__django-10880", "django/django")]
    manifest, workload = _documents(tasks, seeds=[0])
    for position, task in enumerate(manifest["sequences"][0]["tasks"], 1):
        task["position"] = position
    selection = qualification.load_selection(_write(tmp_path / "m.json", manifest),
                                            _write(tmp_path / "w.json", workload))
    assert selection.positions("django/django", 2, 3) == ["django__django-10097",
                                                         "django__django-10554"]
    seen = []

    def executor(cell, pending):
        seen.append(list(pending))
        cell_root = tmp_path / "results" / cell.arm / f"{cell.repo_tag}_s{cell.seed}"
        for instance in pending:
            _graded_task(cell_root, instance, arm=cell.arm)

    document = qualification.run(
        selection, str(tmp_path / "state"), str(tmp_path / "results"),
        arms=["baseline"], seeds=[0], positions=(2, 3), execute=executor,
        probe=Recorder(present=[qualification.image_for(instance) for instance, _ in tasks]),
        echo=False)
    assert seen == [["django__django-10097", "django__django-10554"]]
    state = qualification.RunState.load(
        os.path.join(str(tmp_path / "state"), "baseline", "django_s0.json"))
    assert state.document["task_order"] == ["django__django-10097", "django__django-10554"]
    assert document["positions"] == [2, 3]
    # The window keeps the width and the scope `--tasks` gives it, so neither claim drifts.
    assert document["window"] == 2 and document["scope"] == "technical-short"
    # The preflight's denominator is the run's own window, never the repo's four tasks.
    assert document["preflight"]["required"] == 2
    assert document["totals"]["task_cells"] == 2


def test_task_and_positions_together_are_a_usage_error_not_a_traceback(capsys):
    """`--tasks N` and `--positions A-B` name two different selections: asking for both is usage.

    `run` refuses the pair (`selection-drift: ...`), which is right for a caller in Python, but
    from the CLI it surfaced as an uncaught traceback -- a mistyped invocation reported as if the
    frozen document had drifted. It is `parser.error` now, like every other selector that cannot
    be combined, so the exit status and the message are the parser's.
    """
    with pytest.raises(SystemExit) as raised:
        qualification.main(["--tasks", "10", "--positions", "12-21", "--repo", "pydata/xarray",
                            "--dry-run"])
    assert raised.value.code == 2
    message = capsys.readouterr().err
    assert "--tasks" in message and "--positions" in message
    assert "selection-drift" not in message


def test_a_window_the_frozen_selection_does_not_hold_is_a_usage_error(capsys):
    """A well-formed `A-B` that names no frozen window is the parser's to refuse, not a drift."""
    with pytest.raises(SystemExit) as raised:
        qualification.main(["--positions", "0-4", "--repo", "pydata/xarray", "--dry-run"])
    assert raised.value.code == 2
    message = capsys.readouterr().err
    assert "0-4" in message and "position" in message


def test_a_position_window_the_frozen_selection_does_not_hold_is_refused(tmp_path):
    """A window off the end, reversed or from another repo is refused, never shortened."""
    tasks = [("django__django-7530", "django/django"),
             ("django__django-10097", "django/django")]
    manifest, workload = _documents(tasks, seeds=[0])
    for position, task in enumerate(manifest["sequences"][0]["tasks"], 1):
        task["position"] = position
    selection = qualification.load_selection(_write(tmp_path / "m.json", manifest),
                                            _write(tmp_path / "w.json", workload))
    for first, last in ((2, 5), (1, 0), (0, 1)):
        with pytest.raises(qualification.SelectionDrift):
            selection.positions("django/django", first, last)
    with pytest.raises(qualification.SelectionDrift):
        selection.positions("sympy/sympy", 1, 1)
    # A document whose positions are not 1..N cannot be read by position at all: a drift there
    # would select the wrong tasks while looking like a valid window.
    manifest["sequences"][0]["tasks"][1]["position"] = 7
    drifted = qualification.load_selection(_write(tmp_path / "m2.json", manifest),
                                          _write(tmp_path / "w.json", workload))
    with pytest.raises(qualification.SelectionDrift):
        drifted.positions("django/django", 1, 1)


def test_a_task_whose_image_is_absent_stays_pending_while_its_neighbours_run(tmp_path):
    """Progressive attestation: one absent image must not refuse the whole cell's work."""
    tasks = [("django__django-7530", "django/django"),
             ("django__django-10097", "django/django")]
    manifest, workload = _documents(tasks, seeds=[0])
    selection = qualification.load_selection(_write(tmp_path / "m.json", manifest),
                                            _write(tmp_path / "w.json", workload))
    held = qualification.image_for("django__django-7530")
    calls = []

    def executor(cell, pending):
        calls.append(list(pending))
        cell_root = tmp_path / "results" / cell.arm / f"{cell.repo_tag}_s{cell.seed}"
        for instance in pending:
            _graded_task(cell_root, instance, arm=cell.arm)

    document = qualification.run(
        selection, str(tmp_path / "state"), str(tmp_path / "results"),
        arms=["baseline"], seeds=[0], execute=executor,
        probe=Recorder(present=[held]), echo=False)
    assert calls == [["django__django-7530"]]
    cell = document["cells"][0]
    assert cell["verdict"] == "insufficient_evidence"
    assert cell["missing_images"] == ["django__django-10097"]
    assert "1 of 2 image(s) are not present locally" in cell["reason"]
    state = qualification.RunState.load(
        os.path.join(str(tmp_path / "state"), "baseline", "django_s0.json"))
    absent = state.task("django__django-10097")
    assert absent["state"] == "pending" and absent["reason"] == "insufficient_evidence"
    # The task that ran is graded and executed; the absent one is the only hole.
    assert state.task("django__django-7530")["state"] == "executed"
    assert document["totals"]["task_cells_executed"] == 0


def _qualified_cells(repos=("django/django",), seeds=(0,)):
    return [{"key": f"{arm}/{repo.split('/')[-1]}_s{seed}", "arm": arm, "repo": repo,
             "seed": seed, "verdict": "executed",
             "grading": {"t": {"graded": True, "by": "official", "resolved": True}},
             "delivery": {"later_tasks": 1, "later_delivered": 1}}
            for seed in seeds for repo in repos for arm in qualification.ARMS]


def test_a_short_window_of_one_repo_can_be_technically_qualified(tmp_path):
    """The two verdicts are separate: the machinery passes, the campaign does not."""
    tasks = [("django__django-7530", "django/django"),
             ("django__django-10097", "django/django"),
             ("django__django-10554", "django/django"),
             ("django__django-10880", "django/django"),
             ("django__django-11088", "django/django")]
    manifest, workload = _documents(tasks, seeds=[0])
    selection = qualification.load_selection(_write(tmp_path / "m.json", manifest),
                                            _write(tmp_path / "w.json", workload))

    def executor(cell, pending):
        cell_root = tmp_path / "results" / cell.arm / f"{cell.repo_tag}_s{cell.seed}"
        for index, instance in enumerate(pending):
            delivered = index and cell.arm in ("code-memory-only", "code-memory-microskills")
            _graded_task(cell_root, instance, arm=cell.arm,
                         cards_injected=1 if delivered else 0,
                         code_memory_injected_chars=90 if delivered else 0)

    document = qualification.run(
        selection, str(tmp_path / "state"), str(tmp_path / "results"), seeds=[0],
        window=4, cycles=2, execute=executor,
        probe=Recorder(present=[qualification.image_for(instance) for instance, _ in tasks]),
        echo=False)
    assert document["technical_qualified"] is True, document["technical_reasons"]
    deliveries = {cell["arm"]: cell["delivery"]["later_delivered"]
                  for cell in document["cells"]}
    assert deliveries["baseline"] == 0
    assert deliveries["inject-only"] == 0
    assert deliveries["code-memory-only"] > 0
    assert deliveries["code-memory-microskills"] > 0
    assert document["technical_reasons"] == []
    assert document["campaign_qualified"] is False
    assert [reason["code"] for reason in document["campaign_reasons"]] == ["short-window"]


def test_the_campaign_claim_and_the_technical_one_are_answered_separately():
    """A run that is not a short window cannot be called a technical qualification."""
    qualified, reasons = qualification.technical_qualification(
        _qualified_cells(), window=0, cycles=2, missing=())
    assert qualified is False
    assert [reason["code"] for reason in reasons] == ["no-window"]

    qualified, reasons = qualification.technical_qualification(
        _qualified_cells(seeds=(0, 1)), window=10, cycles=2, missing=())
    assert qualified is False
    assert [reason["code"] for reason in reasons] == ["several-seeds"]

    qualified, reasons = qualification.technical_qualification(
        _qualified_cells(repos=("django/django", "sympy/sympy")), window=10, cycles=2,
        missing=())
    assert qualified is False
    assert "not-one-repo" in [reason["code"] for reason in reasons]

    qualified, reasons = qualification.technical_qualification(
        _qualified_cells(), window=10, cycles=1, missing=())
    assert qualified is False
    assert [reason["code"] for reason in reasons] == ["single-cycle"]

    cells = _qualified_cells()
    for cell in cells:
        cell["delivery"]["later_delivered"] = 0
    qualified, reasons = qualification.technical_qualification(
        cells, window=10, cycles=2, missing=())
    assert qualified is False
    assert [reason["code"] for reason in reasons] == ["later-delivery"]


# --- the driver's own bookkeeping is not a task attempt --------------------------------------
#
# Measured on the first real window (#159, 14 December 2026): every cell root the driver writes
# holds `_streams/` (the run's stream index) and `manual_state/` (its cross-task state), and
# `directories_by_task` counted both as run directories naming no task. Each cell therefore
# carried an `unattributed-run` refusal it could never clear -- a refusal about the harness's
# own bookkeeping, sitting in front of the ones the cell had actually earned.

def test_the_drivers_own_directories_are_not_counted_as_unattributed_runs(tmp_path):
    tasks = [("django__django-7530", "django/django")]
    cell_root = tmp_path / "results" / "baseline" / "django_s0"
    _graded_task(cell_root, "django__django-7530")
    for name in qualification.DRIVER_DIRS:
        (cell_root / name).mkdir(parents=True, exist_ok=True)
    (cell_root / qualification.DRIVER_DIRS[0] / "x__stream.jsonl").write_text("", encoding="utf-8")

    accounting = qualification.account_conversations(cell_root, ["django__django-7530"])
    assert accounting.unattributed == []
    assert accounting.per_task["django__django-7530"] == 1
    assert [problem["code"] for problem in accounting.problems()] == []


# --- a resumed document republishes the preflight it did not re-run ---------------------------
#
# Measured on the first window (#159, 14 December 2026): re-invoking the runner on roots whose
# cells were all finished owes no preflight ("nothing can be attempted, so nothing can be
# pulled"), and the document then said `cells_preflighted: 0`, `docker: ""` and `present: 10`
# -- a count it had just declined to ask the daemon for. A published figure either comes from a
# measurement or says it has none, so the state carries the preflight the executing invocation
# measured and a resume republishes THAT, named as recorded.

def test_a_resume_republishes_the_preflight_the_state_recorded(tmp_path):
    tasks = [("django__django-7530", "django/django")]
    manifest, workload = _documents(tasks, seeds=[0])
    selection = qualification.load_selection(_write(tmp_path / "m.json", manifest),
                                            _write(tmp_path / "w.json", workload))
    called = []

    def executor(cell, pending):
        called.append(list(pending))
        _graded_task(tmp_path / "results" / cell.arm / f"{cell.repo_tag}_s{cell.seed}",
                     "django__django-7530", arm=cell.arm)

    first = qualification.run(
        selection, str(tmp_path / "state"), str(tmp_path / "results"),
        arms=["baseline"], seeds=[0], execute=executor,
        probe=Recorder(present=[qualification.image_for("django__django-7530")],
                       available="29.10.1"), echo=False)
    assert first["preflight"]["cells_preflighted"] == 1
    assert first["preflight"]["docker"] == "29.10.1"

    # Same roots: the task is terminal, so nothing is attempted and nothing is preflighted.
    second = qualification.run(
        selection, str(tmp_path / "state"), str(tmp_path / "results"),
        arms=["baseline"], seeds=[0], execute=executor,
        probe=Recorder(present=[]), echo=False)
    assert called == [["django__django-7530"]], "a resume must not run the executor again"
    assert second["cells"][0]["resumed"] == "already complete"
    # The preflight is the one the state recorded, and it says so.
    assert second["preflight"]["docker"] == "29.10.1"
    assert second["preflight"]["present"] == 1 and second["preflight"]["missing"] == 0
    assert second["preflight"]["recorded"] is True
    assert second["preflight"]["cells_preflighted"] == 0, "no preflight ran on the resume"
