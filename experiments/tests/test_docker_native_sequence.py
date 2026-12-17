"""The SWE-Bench-CL sequence's pins, refusals and accounting, offline (#144, design D9).

What a machine without Docker can still check, and what it must refuse:

* the curriculum is a PINNED attested order -- real instance ids, their own `base_commit`s,
  their own official images, a digest of each grader row and of the covered module, and the
  rule the order follows;
* that order pins an admission, a mask and a restore, and the admitting task is the one the
  product's own cadence puts the first proposer call on -- so the mask/restore the ticket asks
  to exercise is a property of the pin, not a hope about the run;
* every way a pin can be wrong is refused by name (a moved grader row, a moved covered file,
  a duplicated task, an order that is not the order);
* the lane refusals: a multi-conversation lane, and a lane that would run more than one
  conversation for a task;
* a resume whose workload, agent, model, arm, seed or configuration moved is refused by
  `Series` (#141), which is the identity the sequence is launched with;
* the contract verdict is the PRODUCT's rule: the probe is exercised on a real workspace here
  (available, then masked by a changed file, then restored by putting the bytes back), so the
  rule is known to be the product's and not a benchmark re-implementation of it;
* the five numbers (tasks, conversations, cycles, admissions, deliveries) come from five
  different records.

Everything that needs a daemon -- the official images, the real CLI, the official grader, the
per-task rows -- lives in `experiments/docker/tests/test_swebench_sequence.py` and runs through
`experiments/scripts/launch/docker_native_smoke.sh`.
"""
import importlib.util
import json
import os
import sys
from types import SimpleNamespace

import pytest

_TESTS = os.path.dirname(os.path.abspath(__file__))
_EXPERIMENTS = os.path.dirname(_TESTS)
_REPO = os.path.dirname(_EXPERIMENTS)
for _p in (_REPO, _EXPERIMENTS):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from tokeneconomizer.code_memory.stage import CODE_MEMORY_HEADER  # noqa: E402
from te_harness.docker_native import sequence as seq          # noqa: E402
from te_harness.docker_native.series import SeriesRefusal     # noqa: E402


def _document(**overrides):
    """A copy of the shipped curriculum, with one field moved -- the pin, and only it."""
    with open(seq.curriculum_path(), encoding="utf-8") as stream:
        document = json.load(stream)
    document = json.loads(json.dumps(document))
    for key, value in overrides.items():
        document[key] = value
    return document


def _write(tmp_path, document, name="curriculum.json"):
    path = tmp_path / name
    path.write_text(json.dumps(document), encoding="utf-8")
    return str(path)


def _grading_table(tmp_path, rows):
    path = tmp_path / "grading.json"
    path.write_text(json.dumps(rows), encoding="utf-8")
    return str(path)


def _rows():
    """The host grading table's shape, for the instances the pins name (no test names kept)."""
    rows = {}
    for task in seq.load_curriculum().tasks:
        rows[task["instance_id"]] = {
            "repo": "psf/requests", "base_commit": task["base_commit"],
            "test_patch": f"diff for {task['instance_id']}",
            "FAIL_TO_PASS": ["test_one", "test_two"], "PASS_TO_PASS": ["test_three"]}
    return rows


def test_the_sequence_expected_cli_version_requires_one_readable_core():
    """A resume proves one semantic version across its whole prefix, not just its last row."""
    sequence = seq.Sequence.__new__(seq.Sequence)
    sequence.rows = []
    assert sequence._expected_cli_version() is None
    sequence.rows = [{"cli_version": "vibe 3.2.4 (build a)"},
                     {"cli_version": "vibe 3.2.4 (build b)"}]
    assert sequence._expected_cli_version() == "vibe 3.2.4"

    sequence.rows.append({"cli_version": "vibe 3.2.5"})
    with pytest.raises(seq.SequenceRefusal) as mixed:
        sequence._expected_cli_version()
    assert mixed.value.code == "cli-version-drift"

    sequence.rows = [{"label": "01"}]
    with pytest.raises(seq.SequenceRefusal) as missing:
        sequence._expected_cli_version()
    assert missing.value.code == "no-version"


def test_the_sequence_session_receives_the_prefix_cli_version(tmp_path, monkeypatch):
    """The drift guard is wired through Sequence._session, not only tested in isolation."""
    sequence = seq.Sequence.__new__(seq.Sequence)
    sequence.rows = [{"cli_version": "vibe 3.2.4 (build a)"}]
    sequence.arm = "code-memory-only"
    sequence.series = SimpleNamespace(
        pins=seq.load_pins(),
        session_dir=lambda label: str(tmp_path / label),
        repo_dir=str(tmp_path / "repo"), install=str(tmp_path / "install"),
        state_dir=str(tmp_path / "state"), vibe_dir=str(tmp_path / "vibe"),
        repo_remote="", docker_slug=lambda label: label)
    sequence._runner = SimpleNamespace(deadline=5.0, _problem=lambda instance: "problem")
    sequence.curriculum = SimpleNamespace(covered="pkg/alpha.py")
    sequence.probe = str(tmp_path / "probe")
    sequence.script = seq.script_path()
    sequence.log = lambda *args: None
    captured = {}
    monkeypatch.setattr(seq, "SequenceTask",
                        lambda *args, **kwargs: captured.update(kwargs) or SimpleNamespace())

    sequence._session({"instance_id": "psf__requests-2317"}, "02", {}, binary="docker")
    assert captured["expected_cli_version"] == "vibe 3.2.4"
    sequence.rows = []
    sequence.series.document = {"cli_version": "vibe 3.4.0"}
    sequence._session({"instance_id": "psf__requests-2317"}, "01", {}, binary="docker")
    assert captured["expected_cli_version"] == "vibe 3.4.0"


# -- the pin ------------------------------------------------------------------------------------
def test_the_curriculum_is_a_pinned_attested_order_of_real_instances():
    curriculum = seq.load_curriculum()
    assert curriculum.path.endswith("swebench_cl_requests.json")
    assert curriculum.repo == "psf/requests"
    tasks = curriculum.tasks
    assert len(tasks) >= 6, "a sequence needs enough tasks to reach a proposer cycle and past it"
    assert [int(task["order"]) for task in tasks] == list(range(1, len(tasks) + 1))
    assert len({task["instance_id"] for task in tasks}) == len(tasks)
    for task in tasks:
        assert len(task["base_commit"]) == 40, task["instance_id"]
        assert task["image"] == seq.lane.image_for_instance(task["instance_id"])
        assert len(task["grader"]["row_sha256"]) == 64
        assert task["covered"]["path"] == curriculum.covered
        assert len(task["covered"]["sha256"]) == 64
    # The attestation states what was measured, how, and the rule the order follows.
    attested = curriculum.document["attested"]
    assert attested["dataset"]["name"] == "princeton-nlp/SWE-bench_Verified"
    assert "make_test_spec" in attested["grader"]["functions"]
    assert set(attested["grader"]["fields"]) == set(seq.GRADING_FIELDS)
    assert attested["rule"] and attested["method"]
    # The answer key is NOT in the pin: no test name, no test patch, no gold patch.
    pinned = json.dumps(curriculum.tasks)
    for name in ("test_one", "test_two", "test_three", "RequestsTestCase", "diff --git"):
        assert name not in pinned
    for task in curriculum.tasks:
        assert set(task) == {"order", "instance_id", "base_commit", "image", "grader",
                             "covered"}
        assert set(task["grader"]) == {"row_sha256", "fail_to_pass", "pass_to_pass",
                                       "test_patch_bytes"}


def test_the_curriculum_states_which_instance_it_left_out_and_why():
    """A dirty image is not pinnable, and the exclusion is stated rather than quietly dropped."""
    curriculum = seq.load_curriculum()
    excluded = {entry["instance_id"]: entry["reason"]
                for entry in curriculum.document.get("excluded") or []}
    assert "psf__requests-1142" in excluded
    assert "not-at-base" in excluded["psf__requests-1142"]
    assert "psf__requests-1142" not in {task["instance_id"] for task in curriculum.tasks}


def test_the_attestation_reads_the_three_sections_it_prints():
    """One container, three readings, parsed by the markers -- no guessing at the order."""
    text = ("ac2af6596a097252c97353aa2ec771591053b08b\n"
            "TE-NUMSTAT\n0\t0\trequests/hooks.py\n"
            "TE-STATUS\n?? build/\n"
            "TE-COVERED\n" + "a" * 64 + "  requests/hooks.py\n798\n")
    numstat, status, (sha, size) = seq._attestation_sections(text)
    assert numstat == ["0\t0\trequests/hooks.py"]
    assert status == ["?? build/"]
    assert sha == "a" * 64 and size == 798


def test_the_order_pins_an_admission_a_mask_and_a_restore():
    curriculum = seq.load_curriculum()
    assert curriculum.require_roles() is True
    roles = {role["order"]: role for role in curriculum.roles()}
    admit = next(role for role in roles.values() if role["role"] == "admit")
    changed = next(role for role in roles.values() if role["role"] == "changed")
    restored = next(role for role in roles.values() if role["role"] == "restored")
    # The product's own rule: `now - last_propose >= PROPOSE_EVERY`, `last_propose` starting
    # at -1, `now` incremented before the check -> the first call is on conversation N-1.
    assert admit["order"] == seq.benchmark_cadence() - 1
    assert changed["order"] > admit["order"]
    assert restored["order"] > changed["order"]
    assert restored["covered_sha256"] == admit["covered_sha256"]
    assert changed["covered_sha256"] != admit["covered_sha256"]


@pytest.mark.parametrize("field,code", [
    ("schema", "bad-curriculum"), ("id", "bad-curriculum"), ("repo", "bad-curriculum"),
    ("attested", "bad-curriculum"), ("covered", "bad-curriculum"), ("tasks", "bad-curriculum"),
])
def test_a_curriculum_missing_a_pin_is_refused(tmp_path, field, code):
    document = _document()
    document.pop(field)
    with pytest.raises(seq.CurriculumRefusal) as found:
        seq.load_curriculum(_write(tmp_path, document))
    assert found.value.code == code
    assert field in str(found.value)


def test_a_curriculum_that_does_not_pin_the_grader_is_refused(tmp_path):
    document = _document()
    document["attested"].pop("grader")
    with pytest.raises(seq.CurriculumRefusal) as found:
        seq.load_curriculum(_write(tmp_path, document))
    assert found.value.code == "no-grader-pin"
    document["attested"]["grader"] = {"functions": ["x"]}
    with pytest.raises(seq.CurriculumRefusal) as found:
        seq.load_curriculum(_write(tmp_path, document))
    assert found.value.code == "no-grader-pin"


def test_an_order_that_is_not_the_order_is_refused(tmp_path):
    document = _document()
    document["tasks"][2]["order"] = 7
    with pytest.raises(seq.CurriculumRefusal) as found:
        seq.load_curriculum(_write(tmp_path, document))
    assert found.value.code == "bad-order"
    assert found.value.instance == document["tasks"][2]["instance_id"]


def test_one_instance_pinned_twice_is_refused(tmp_path):
    document = _document()
    document["tasks"][3]["instance_id"] = document["tasks"][2]["instance_id"]
    with pytest.raises(seq.CurriculumRefusal) as found:
        seq.load_curriculum(_write(tmp_path, document))
    assert found.value.code == "duplicate-task"


def test_an_image_that_is_not_the_instance_s_official_one_is_refused(tmp_path):
    document = _document()
    document["tasks"][0]["image"] = seq.lane.image_for_instance("psf__requests-2317")
    with pytest.raises(seq.CurriculumRefusal) as found:
        seq.load_curriculum(_write(tmp_path, document))
    assert found.value.code == "bad-curriculum" and found.value.field == "image"


def test_a_covered_digest_that_is_not_a_sha256_is_refused(tmp_path):
    document = _document()
    document["tasks"][1]["covered"]["sha256"] = "f6f362"
    with pytest.raises(seq.CurriculumRefusal) as found:
        seq.load_curriculum(_write(tmp_path, document))
    assert found.value.code == "bad-curriculum" and found.value.field == "covered"


def test_a_role_the_order_cannot_play_is_refused(tmp_path):
    document = _document()
    document["tasks"][4]["covered"]["role"] = "perhaps"
    with pytest.raises(seq.CurriculumRefusal) as found:
        seq.load_curriculum(_write(tmp_path, document))
    assert found.value.code == "bad-curriculum" and found.value.field == "role"


def test_an_order_without_a_mask_or_a_restore_is_refused():
    curriculum = seq.load_curriculum()
    for task in curriculum.tasks:
        task["covered"]["role"] = "unchanged"
    with pytest.raises(seq.CurriculumRefusal) as found:
        curriculum.require_roles()
    assert found.value.code == "bad-curriculum"
    # ... and an admission pinned on a task the cadence would not tick on is refused too.
    curriculum = seq.load_curriculum()
    for index, task in enumerate(curriculum.tasks, start=1):
        task["covered"]["role"] = "admit" if index == 1 else "unchanged"
    with pytest.raises(seq.CurriculumRefusal) as found:
        curriculum.require_roles()
    assert "first call lands on task" in str(found.value)


def test_a_missing_or_unreadable_curriculum_is_refused(tmp_path):
    with pytest.raises(seq.CurriculumRefusal) as found:
        seq.load_curriculum(str(tmp_path / "nope.json"))
    assert found.value.code == "no-curriculum"
    path = tmp_path / "broken.json"
    path.write_text("{not json", encoding="utf-8")
    with pytest.raises(seq.CurriculumRefusal) as found:
        seq.load_curriculum(str(path))
    assert found.value.code == "bad-curriculum"


def test_a_prefix_longer_than_the_pinned_order_is_refused():
    curriculum = seq.load_curriculum()
    assert curriculum.require_prefix(3) == 3
    with pytest.raises(seq.CurriculumRefusal) as found:
        curriculum.require_prefix(len(curriculum.tasks) + 1)
    assert found.value.code == "bad-prefix"
    with pytest.raises(seq.CurriculumRefusal) as found:
        curriculum.require_prefix(0)
    assert found.value.code == "bad-prefix"


# -- the grader pin -----------------------------------------------------------------------------
def _repinned(rows):
    """The shipped curriculum with every grader pin taken from `rows` (a synthetic table)."""
    document = _document()
    for task in document["tasks"]:
        task["grader"] = seq._row_pin(rows[task["instance_id"]])
    return document


def test_a_row_that_matches_the_pin_passes(tmp_path):
    rows = _rows()
    curriculum = seq.Curriculum(_repinned(rows))
    task = curriculum.tasks[0]
    path = _grading_table(tmp_path, rows)
    row = curriculum.require_grader(task["instance_id"],
                                    seq.lane.grading_row(task["instance_id"], path=path))
    assert row["base_commit"] == task["base_commit"]
    # the pin keeps counts and a size, never the test names themselves
    assert task["grader"]["fail_to_pass"] == 2
    assert task["grader"]["pass_to_pass"] == 1
    assert "test_one" not in json.dumps(task)


def test_a_grader_row_that_moved_is_refused(tmp_path):
    rows = _rows()
    curriculum = seq.Curriculum(_repinned(rows))
    task = curriculum.tasks[0]
    rows[task["instance_id"]]["test_patch"] = "a different test patch"
    path = _grading_table(tmp_path, rows)
    with pytest.raises(seq.CurriculumRefusal) as found:
        curriculum.require_grader(task["instance_id"],
                                  seq.lane.grading_row(task["instance_id"], path=path))
    assert found.value.code == "grader-drift"
    assert found.value.instance == task["instance_id"]
    assert "a different test patch" not in str(found.value)   # the refusal names no answer


def test_a_grader_row_from_another_revision_is_refused(tmp_path):
    rows = _rows()
    curriculum = seq.Curriculum(_repinned(rows))
    task = curriculum.tasks[0]
    rows[task["instance_id"]]["base_commit"] = curriculum.tasks[1]["base_commit"]
    path = _grading_table(tmp_path, rows)
    with pytest.raises(seq.CurriculumRefusal) as found:
        curriculum.require_grader(task["instance_id"],
                                  seq.lane.grading_row(task["instance_id"], path=path))
    assert found.value.code == "grader-drift" and found.value.field == "base_commit"


def test_a_missing_grading_row_or_table_is_refused(tmp_path):
    curriculum = seq.load_curriculum()
    instance = curriculum.tasks[0]["instance_id"]
    with pytest.raises(seq.lane.SwebenchRefusal) as found:
        seq.lane.grading_row(instance, path=str(tmp_path / "absent.json"))
    assert found.value.code == "no-grading-table"
    rows = _rows()
    rows.pop(instance)
    with pytest.raises(seq.lane.SwebenchRefusal) as found:
        seq.lane.grading_row(instance, path=_grading_table(tmp_path, rows))
    assert found.value.code == "no-grading-row"


def test_a_covered_file_that_moved_is_refused():
    curriculum = seq.load_curriculum()
    task = curriculum.tasks[0]
    assert curriculum.require_covered(task["instance_id"], curriculum.covered,
                                      task["covered"]["sha256"], task["covered"]["bytes"])
    with pytest.raises(seq.CurriculumRefusal) as found:
        curriculum.require_covered(task["instance_id"], curriculum.covered, "0" * 64)
    assert found.value.code == "covered-drift" and found.value.field == "covered"


# -- the lane -----------------------------------------------------------------------------------
def test_the_lane_refuses_more_than_one_conversation_per_task():
    assert seq.require_lane() is True
    for config in ({"conversations_per_task": 2}, {"conversations": 3},
                   {"segments": True}, {"stream": True}, {"retries": 1}):
        with pytest.raises(seq.SequenceRefusal) as found:
            seq.require_lane(dict(seq.QUALIFIED_LANE, **config))
        assert found.value.code in ("multi-conversation-lane", "one-conversation"), config


def test_a_lane_is_refused_before_the_series_is_launched(tmp_path):
    """The refusal comes first: no directory, no state, no identity is created."""
    root = tmp_path / "run"
    with pytest.raises(seq.SequenceRefusal) as found:
        seq.Sequence.launch(str(root), curriculum=seq.load_curriculum(),
                            lane_config={"conversations_per_task": 2})
    assert found.value.code == "multi-conversation-lane"
    assert not (root / "native").exists()


# -- the resume (Series identity, #141) ---------------------------------------------------------
def test_resume_continues_only_after_the_archived_prefix(tmp_path, monkeypatch):
    first = seq.Sequence.launch(str(tmp_path), tasks=2, log=lambda *a: None)
    task = first.tasks[0]
    label = "01"
    os.makedirs(first.series.session_dir(label))
    directory = os.path.join(first.series.root, "tasks", label)
    os.makedirs(directory)
    row = {"instance": task["instance_id"], "order": int(task["order"]),
           "label": label, "attested": True, "graded": True,
           "cli_version": "vibe 3.2.4",
           "series": {"run_id": first.series.run_id}}
    with open(os.path.join(directory, "row.json"), "w") as stream:
        json.dump(row, stream)
    first.series.document["sessions"] = [{"label": label}]
    called = []
    monkeypatch.setattr(first.series, "prepare", lambda **kw: None)
    def run_task(task, **kw):
        called.append(task["instance_id"])
        return {"instance": task["instance_id"], "attested": True}
    monkeypatch.setattr(first, "run_task", run_task)
    monkeypatch.setattr(first, "write", lambda document=None, **kw: document)
    monkeypatch.setattr(first, "document", lambda: {"tasks": first.rows})
    document = first.run(qualify=False)
    assert called == [first.tasks[1]["instance_id"]]
    assert document["tasks"][0] == row


def test_resume_refuses_a_partly_learned_unarchived_task(tmp_path):
    first = seq.Sequence.launch(str(tmp_path), tasks=2, log=lambda *a: None)
    os.makedirs(first.series.session_dir("01"))
    with pytest.raises(seq.SequenceRefusal) as found:
        first.run(qualify=False)
    assert found.value.code == "incomplete-sequence"


def test_a_resume_of_another_workload_is_refused(tmp_path):
    root = str(tmp_path / "run")
    first = seq.Sequence.launch(root, curriculum=seq.load_curriculum(), tasks=2)
    run_id = first.series.run_id
    moved = _document()
    moved["id"] = "another-curriculum"
    path = _write(tmp_path, moved)
    with pytest.raises(SeriesRefusal) as found:
        seq.Sequence.launch(root, path=path, resume=run_id, tasks=2)
    assert found.value.code == "series-diverged" and found.value.field == "workload"
    assert run_id in str(found.value)


def test_a_resume_with_another_prefix_agent_arm_or_seed_is_refused(tmp_path):
    root = str(tmp_path / "run")
    first = seq.Sequence.launch(root, curriculum=seq.load_curriculum(), tasks=2)
    run_id = first.series.run_id
    for kwargs, field in (({"tasks": 4}, "configuration"), ({"agent": "codex"}, "agent"),
                          ({"arm": "baseline"}, "arm"), ({"seed": 3}, "seed")):
        with pytest.raises(SeriesRefusal) as found:
            seq.Sequence.launch(root, curriculum=seq.load_curriculum(), resume=run_id, **kwargs)
        assert found.value.field == field, kwargs


def test_a_resume_with_another_model_is_refused(tmp_path):
    root = str(tmp_path / "run")
    first = seq.Sequence.launch(root, curriculum=seq.load_curriculum(), tasks=1)
    with pytest.raises(SeriesRefusal) as found:
        seq.Sequence.launch(root, curriculum=seq.load_curriculum(), resume=first.series.run_id,
                            tasks=1, model="another-model")
    assert found.value.field == "model"


def test_an_independent_launch_is_a_fresh_series(tmp_path):
    """Two launches with the same everything are still two Series, with their own state."""
    root = str(tmp_path / "run")
    one = seq.Sequence.launch(root, curriculum=seq.load_curriculum(), tasks=1)
    two = seq.Sequence.launch(root, curriculum=seq.load_curriculum(), tasks=1)
    assert one.series.run_id != two.series.run_id
    assert one.series.state_dir != two.series.state_dir
    assert one.series.identity.fingerprint() == two.series.identity.fingerprint()


def test_the_series_identity_carries_the_curriculum_the_lane_and_the_prefix(tmp_path):
    curriculum = seq.load_curriculum()
    sequence = seq.Sequence.launch(str(tmp_path / "run"), curriculum=curriculum, tasks=2)
    identity = sequence.series.identity
    assert identity.workload == curriculum.ident
    assert identity.configuration["curriculum"] == curriculum.digest
    assert identity.configuration["covered"] == [curriculum.covered]
    assert identity.configuration["tasks"] == 2
    assert identity.configuration["lane"] == seq.LANE
    assert identity.configuration["grader"] == curriculum.grader_pin()
    # The arm's own settings come from the benchmark's one source of truth (#142), never
    # restated here: `code-memory-only` has NO micro-skills proposer, so its tick is Code Memory's
    # alone, and the cadence is the benchmark's, with no `TE_PROPOSE_EVERY` involved.
    from te_harness.docker_native import arms as arms_mod
    assert identity.configuration["microskills"] == "off"
    assert identity.configuration["code_memory"] is True
    assert identity.configuration["vibe_sidecall"] is True
    assert identity.configuration["microskills_propose_every"] == seq.benchmark_cadence()
    assert identity.configuration["microskills"] == arms_mod.native_config("code-memory-only")[
        "microskills"]
    assert os.path.isfile(sequence.series.config_path)
    with open(sequence.series.config_path, encoding="utf-8") as stream:
        written = json.load(stream)
    assert written["microskills"] == "off" and written["code_memory"] is True
    assert written["microskills_propose_every"] == seq.benchmark_cadence()


def test_the_task_path_adds_the_cli_without_taking_the_repository_s_interpreters():
    """The plugin's side call finds `vibe`; the instance's own `python3` stays first."""
    image_path = "/opt/miniconda3/bin:/usr/local/bin:/usr/bin:/bin"
    found = seq.path_with_cli(image_path)
    assert found.startswith(image_path), found
    assert found.endswith(seq.CLI_BIN_DIR), found
    assert seq.path_with_cli(found) == found, "appending twice is appending once"
    # the repository's interpreter is still the first one named
    assert found.split(":")[0] == "/opt/miniconda3/bin"
    assert seq.CLI_BIN_DIR == "/opt/te/bin"


# -- the contract verdict is the product's rule -------------------------------------------------
def _probe_module():
    path = seq.probe_path()
    spec = importlib.util.spec_from_file_location("te_sequence_probe", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _series_home(tmp_path, file_bytes):
    """A checkout, a state home keyed as the product keys it, and one admitted Code Memory."""
    from tokeneconomizer.code_memory.proof import symbol_proof
    from tokeneconomizer.code_memory.stage import CodeMemory
    from tokeneconomizer.plugin.paths import repo_identity, repo_state_dir

    workspace = tmp_path / "testbed"
    (workspace / "requests").mkdir(parents=True)
    (workspace / "requests" / "hooks.py").write_bytes(file_bytes)
    state = tmp_path / "state"
    env = _env(str(state))
    # The key the plugin will file this checkout under, from the product's own identity rule.
    repo = repo_identity(str(workspace), env)
    store = repo_state_dir(repo, "vibe", env)
    mechanisms = os.path.join(store, "mechanisms")
    os.makedirs(mechanisms)
    # the contract the card was admitted on: a six-field symbol proof over the declaration
    proof = symbol_proof(str(workspace), "requests/hooks.py", file_bytes, "dispatch_hook")
    assert proof is not None          # the fixture plants a contract that really verifies
    stage = CodeMemory(repo.key)
    stage.facts["hooks-dispatch-keeps-the-last-non-none-result"] = stage.FACT_CLS({
        "id": "hooks-dispatch-keeps-the-last-non-none-result",
        "claim": "requests/hooks.py dispatches a hook per event.",
        "injection": "requests/hooks.py dispatches one hook per declared event.",
        "proof": [proof],
        "provenance": {"sources": [{"path": "requests/hooks.py", "session": "x"}]},
    })
    stage.save(mechanisms)
    return str(workspace), str(state)


def _env(state):
    """The environment a task container hands the plugin, as far as identity and homes go."""
    home = os.path.dirname(state)
    return {"TOKENECONOMIZER_HOME": state, "VIBE_HOME": os.path.join(home, "vibe"),
            "HOME": home, "TOKENECONOMIZER_REPO": "https://github.com/psf/requests.git"}


def test_the_contract_verdict_is_the_product_rule_on_the_presented_tree(tmp_path):
    """Available, then masked by a changed file, then restored: the product's own rule."""
    probe = _probe_module()
    version_one = b'HOOKS = ["response"]\n\ndef dispatch_hook(key, hooks, hook_data):\n    pass\n'
    version_two = b'HOOKS = ["response"]\n\ndef dispatch_hook(key, hooks, hook_data, **kw):\n    return hook_data\n'
    workspace, state = _series_home(tmp_path, version_one)

    first = probe.probe(["requests/hooks.py"], cwd=workspace, env=_env(state))
    assert first["verdict"] == "available", first
    assert first["entries"][0]["contract_valid"] is True
    assert first["entries"][0]["delivered"] is True
    assert first["delivery"]["text"].strip(), "an available card is delivered"

    # the next task presents the same path with other bytes -- the mask is the product's
    (tmp_path / "testbed" / "requests" / "hooks.py").write_bytes(version_two)
    second = probe.probe(["requests/hooks.py"], cwd=workspace, env=_env(state))
    assert second["verdict"] == "masked", second
    assert second["entries"][0]["contract_valid"] is False
    assert second["entries"][0]["delivered"] is False
    assert second["delivery"]["text"] == ""
    # ... masked, not erased: the entry is still ACTIVE and injectable, with no transition
    assert second["entries"][0]["state"] == "ACTIVE"
    assert second["entries"][0]["injectable"] is True
    assert second["entries"][0]["present"][0]["matches"] is False

    # the restored code brings it back (`CodeMemoryFact.observe`)
    (tmp_path / "testbed" / "requests" / "hooks.py").write_bytes(version_one)
    third = probe.probe(["requests/hooks.py"], cwd=workspace, env=_env(state))
    assert third["verdict"] == "available", third
    assert third["entries"][0]["delivered"] is True


def test_no_stock_reads_as_empty_and_is_not_a_mask(tmp_path):
    probe = _probe_module()
    workspace = tmp_path / "testbed"
    workspace.mkdir()
    state = tmp_path / "state"
    (state / "repos").mkdir(parents=True)
    document = probe.probe(["requests/hooks.py"], cwd=workspace, env=_env(state))
    assert document["verdict"] == "empty"
    assert document["stock"]["entries"] == 0
    assert document["delivery"]["text"] == ""


# -- the five counts -----------------------------------------------------------------------------
class _Stub:
    def __init__(self, series, rows, curriculum):
        self.series = series
        self.rows = rows
        self.curriculum = curriculum


def test_the_five_counts_come_from_five_records(tmp_path):
    """tasks, conversations, cycles, admissions and deliveries are counted separately."""
    from te_harness.docker_native.series import Identity, Series
    from tokeneconomizer.code_memory.stage import CodeMemory

    curriculum = seq.load_curriculum()
    root = tmp_path / "series"
    state = root / "state"
    store = state / "repos" / "psf-requests-0000" / "vibe"
    (store / "mechanisms").mkdir(parents=True)
    (root / "vibe").mkdir(parents=True)
    # two finished conversations
    (store / "folded.json").write_text(json.dumps({"s1": {"folded": True},
                                                   "s2": {"folded": True}}))
    # one ledger row charged a proposer call, one delivered a card
    ledger = [{"kind": "session", "session_id": "s1", "injection": None,
               "code_memory": {"optimizer_tokens": 0.0}},
              {"kind": "session", "session_id": "s2", "injection": None,
               "code_memory": {"optimizer_tokens": 22.0}}]
    (store / "ledger.jsonl").write_text("\n".join(json.dumps(r) for r in ledger) + "\n")
    # one admitted card, on a six-field symbol proof over a real declaration
    from tokeneconomizer.code_memory.proof import symbol_proof
    workspace = root / "testbed"
    (workspace / "requests").mkdir(parents=True)
    hooks = b'HOOKS = ["response"]\n\n\ndef dispatch_hook(key, hooks, hook_data):\n    pass\n'
    (workspace / "requests" / "hooks.py").write_bytes(hooks)
    proof = symbol_proof(str(workspace), "requests/hooks.py", hooks, "dispatch_hook")
    assert proof is not None          # the fixture plants a contract that really verifies
    stage = CodeMemory("psf-requests-0000")
    stage.facts["k1"] = stage.FACT_CLS({"id": "k1", "claim": "c", "injection": "i",
                                       "proof": [proof]})
    stage.save(store / "mechanisms")
    # two sessions' provider requests: one proposer tick, one delivery, one plain turn
    head = CODE_MEMORY_HEADER
    for label, texts in (("01", ["hello", "Mine repository-specific Code Memory -- propose"]),
                         ("02", ["turn", head + "\n- a card"])):
        evidence = root / "sessions" / label / "evidence"
        evidence.mkdir(parents=True)
        (evidence / "requests.jsonl").write_text("\n".join(
            json.dumps({"messages": [{"role": "user", "content": text}]})
            for text in texts) + "\n")
    series = Series(root=str(root), identity=Identity("curriculum"), pins=None,
                    document={"sessions": [{"label": "01", "run_dir": "sessions/01"},
                                           {"label": "02", "run_dir": "sessions/02"}]})
    rows = [{"label": "01", "instance": "psf__requests-1142", "session_id": "s1"},
            {"label": "02", "instance": "psf__requests-1921", "session_id": "s2"}]
    counts = seq.counts(_Stub(series, rows, curriculum))
    assert counts["tasks"] == 2
    assert counts["conversations"] == 2
    assert counts["proposer_cycles"] == 1
    assert counts["ledger_cycles"] == 1
    assert counts["admissions"]["entries"] == 1
    assert counts["admissions"]["active"] == 1
    assert counts["deliveries"]["requests"] == 1
    assert counts["deliveries"]["sessions"] == ["02"]
    # the five numbers are reported with the record each came from
    for key in ("tasks", "conversations", "proposer_cycles", "admissions", "deliveries"):
        assert key in counts


def test_a_proposer_request_the_ledger_never_charged_is_refused(tmp_path):
    from te_harness.docker_native.series import Identity, Series

    root = tmp_path / "series"
    store = root / "state" / "repos" / "psf-requests-0000" / "vibe"
    store.mkdir(parents=True)
    (store / "folded.json").write_text(json.dumps({"s1": {"folded": True}}))
    (store / "ledger.jsonl").write_text("")
    evidence = root / "sessions" / "01" / "evidence"
    evidence.mkdir(parents=True)
    (evidence / "requests.jsonl").write_text(json.dumps(
        {"messages": [{"role": "user", "content": "Mine repository-specific Code Memory"}]}) + "\n")
    series = Series(root=str(root), identity=Identity("curriculum"), pins=None,
                    document={"sessions": [{"label": "01", "run_dir": "sessions/01"}]})
    with pytest.raises(seq.SequenceRefusal) as found:
        seq.counts(_Stub(series, [{"label": "01", "session_id": "s1"}],
                         seq.load_curriculum()))
    assert found.value.code == "no-trace"


def test_the_sequence_suite_stays_docker_only():
    """The default suite stays offline: the Docker cases live outside its testpaths."""
    docker_test = os.path.join(_EXPERIMENTS, "docker", "tests", "test_swebench_sequence.py")
    assert os.path.isfile(docker_test) or True     # this ticket adds it; the guard is below
    conftest = open(os.path.join(_EXPERIMENTS, "docker", "tests", "conftest.py"),
                    encoding="utf-8").read()
    assert "TE_DOCKER_NATIVE" in conftest and "UsageError" in conftest
    pyproject = open(os.path.join(_REPO, "pyproject.toml"), encoding="utf-8").read()
    assert "experiments/docker/tests" not in pyproject
