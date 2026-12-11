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


def _run_dir_name(instance, arm="baseline", seed=0, index=1, mode="standalone"):
    return (f"20260101T000000Z__{index:03d}__claude__{instance}__{arm}"
            f"__s{seed}__{mode}")


# --- the selection, and the assertion that the two documents agree ---------------------------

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
    manifest, workload = _documents(tasks, arms=list(qualification.ARMS) + ["knowledge-extra"])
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


# --- one conversation per task, no retry, counted --------------------------------------------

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
        _transcript(tmp_path / "results" / cell.arm / f"{cell.repo_tag}_s{cell.seed}"
                    / _run_dir_name(pending[0], arm=cell.arm, seed=cell.seed))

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

    calls = []

    def executor(cell, pending):
        calls.append(list(pending))
        cell_root = tmp_path / "results" / cell.arm / f"{cell.repo_tag}_s{cell.seed}"
        for instance in pending:
            _transcript(cell_root / _run_dir_name(instance, arm=cell.arm, seed=cell.seed))

    document = qualification.run(
        selection, str(tmp_path / "state"), str(tmp_path / "results"), arms=["baseline"],
        execute=executor,
        probe=Recorder(present=[qualification.image_for(instance) for instance, _ in tasks]),
        echo=False)
    # The finished task was not re-run, and the unfinished one was not skipped.
    assert calls == [["django__django-10097"]]
    assert document["verdict"] == "executed"
    resumed = qualification.RunState.load(str(state_path))
    assert resumed.task("django__django-7530")["attempts"]                             # still one
    assert len(resumed.task("django__django-7530")["attempts"]) == 1
    assert resumed.task("django__django-10097")["state"] == "executed"


def test_the_state_file_is_written_atomically_and_read_back_identically(tmp_path):
    state = qualification.RunState(tmp_path / "deep" / "s.json")
    state.record("django__django-7530", "executed", base_commit="sha", conversations=1)
    path = state.save()
    assert os.path.exists(path)
    assert not os.path.exists(path + ".tmp")
    assert qualification.RunState.load(path).as_document() == state.as_document()


# --- the command the campaign runs ------------------------------------------------------------

def test_the_driver_command_asks_for_the_development_mode_and_the_historical_lane():
    cell = qualification.Cell("knowledge-only", "sympy/sympy", 2)
    command = qualification.driver_command(cell, "/tmp/tasks.json", "/tmp/results")
    assert "--development" in command
    assert command[command.index("--benchmark-protocol") + 1] == comparative.PROTOCOL
    assert command[command.index("--arm") + 1] == "knowledge-only"
    assert command[command.index("--seed") + 1] == "2"
    assert command[command.index("--runner") + 1] == "te_harness.swebench:make_runner"
    # No retry flag and no second attempt surface is offered at all.
    assert not any(flag in command for flag in ("--retry", "--attempts", "--restart"))


def test_the_executor_hands_the_driver_only_the_pending_tasks_in_frozen_order(tmp_path):
    tasks = [{"instance_id": "a__a-1"}, {"instance_id": "b__b-2"}, {"instance_id": "c__c-3"}]
    executor = qualification.DriverExecutor(tasks, str(tmp_path), echo=False)
    cell = qualification.Cell("baseline", "a/a", 0)
    path = executor.tasks_file(cell, ["c__c-3", "a__a-1"])
    held = json.loads(open(path, encoding="utf-8").read())
    assert [task["instance_id"] for task in held] == ["a__a-1", "c__c-3"]
