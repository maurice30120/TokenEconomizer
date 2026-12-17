"""The qualification matrix (#148): what may run, and the refusal for everything else.

`experiments/qualification.json` is the attested answer to "may this lane be launched?", and
`te_bench/qualification.py` is the one place that answers it. Everything here is offline on
purpose: the matrix is a **document**, and a document that only a container can check is a
document nobody checks before spending money.

Guarded specifically:

* every row states the six prerequisites the ticket names (docker, plugin, volume, hooks,
  trace, parity) and the six things the matrix must attest (versions, registered hooks,
  effective configuration, Series identity, the native proof, the validated command) -- a
  row missing one is not attested, and the tests below remove each in turn and assert the
  **named** refusal, so no missing fact can ever read as "allowed";
* the facts a row states are the facts the code enforces: the versions are the pins'
  fingerprint, the hooks are the ones `hooks.toml` registers, the cadence is
  `te_bench.mechanism_arms.PROPOSE_EVERY` and not the product's default, the identity fields
  are `docker_native.IDENTITY_FIELDS`. A row that drifts from the code fails here rather
  than mis-attesting a run;
* the four chokepoints of `benchmark.md` §4.5 -- `run_experiment.load_runner`,
  `sweep_plan.resolve_arms`, the launchers, and `_env.sh:te_check_routing` -- reach the same
  verdict through that one function, so a lane cannot be refused by one and launched by
  another;
* a lane that retries its tasks stays refused: a proof that ran ONE conversation per task
  says nothing about a multi-conversation lane, and nothing here changes a protocol or a
  profile to make one fit (ADR-0006).

The container half -- the prerequisites re-measured against a real daemon, and a qualified
lane producing its grade and its exports -- lives in `experiments/docker/tests/` and runs
through `scripts/launch/docker_native_smoke.sh` (design D9).
"""
import importlib.util
import json
import os
import subprocess
import sys

import pytest

EXPERIMENTS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO = os.path.dirname(EXPERIMENTS)
if EXPERIMENTS not in sys.path:
    sys.path.insert(0, EXPERIMENTS)

from te_bench import qualification as q          # noqa: E402

DOCS = os.path.join(REPO, "docs", "benchmark", "qualification-137")
PAGE = os.path.join(DOCS, "report.md")


def _document():
    """The shipped matrix, as a document a test can move one field of."""
    with open(q.MATRIX_PATH, encoding="utf-8") as stream:
        return json.load(stream)


def _mutated(tmp_path, move):
    """The shipped matrix with one field moved, loaded as a separate matrix."""
    document = _document()
    move(document)
    path = tmp_path / "qualification.json"
    path.write_text(json.dumps(document), encoding="utf-8")
    return q.load(str(path))


def _first_attested(document):
    """The first row the document itself calls attested -- never assumed by index."""
    for row in document["rows"]:
        if row.get("qualified") and row.get("proof_strength") == "session":
            return row["lane"]
    raise AssertionError("the shipped matrix attests no session row at all")


def _row_agent(document, agent):
    for row in document["rows"]:
        if row.get("agent") == agent:
            return row["lane"]
    raise AssertionError(f"the matrix has no row for {agent!r}")


def _row(document, lane):
    """The row of one lane, by key -- never by index, so a reordered document still reads."""
    for row in document["rows"]:
        if row.get("lane") == lane:
            return row
    raise AssertionError(f"the matrix has no row for {lane!r}")


def _current_versions():
    from te_harness.docker_native import load_pins, versions_of

    return versions_of(load_pins(os.path.join(EXPERIMENTS, "docker", "pins.json")))


def _gate_fixture(tmp_path):
    """A CURRENT-pin row for gate wiring only, never evidence that a real lane qualified."""
    document = _document()
    lane = _first_attested(document)
    for row in document["rows"]:
        if row["lane"] != lane:
            continue
        row["versions"] = _current_versions()
        row["tracker"] = "test fixture"
        row["note"] = ("TEST FIXTURE (not an attestation): current-pin gate wiring only; "
                       "no CLI or container ran for this row")
        row["proof"] = {
            "tickets": [148], "documents": [],
            "attests": ["the qualification gate wiring only"],
            "does_not_attest": ["any real CLI run or lane qualification"], "tests": [],
        }
        row["prerequisites"] = {
            name: {"evidence": "TEST FIXTURE: gate wiring only, not proof"}
            for name in q.PREREQUISITES
        }
        row["command"] = "python3 -m pytest experiments/tests/test_qualification_matrix.py"
        path = tmp_path / "current-gate-fixture.json"
        path.write_text(json.dumps(document), encoding="utf-8")
        return q.load(str(path)), lane
    raise AssertionError(f"the matrix has no row for {lane!r}")


# ---- what a row has to state ------------------------------------------------------------
def test_every_row_states_the_six_prerequisites_and_the_six_attestations():
    """A row that claims a proof has to carry every fact of it.

    The six prerequisites are the ticket's own list; the six attestations are what the
    acceptance criteria name. A row that dropped one would still look attested, which is
    why the tree below fails rather than the matrix printing a shorter line. A row that
    claims NO proof (`proof_strength: none`) has nothing to attest -- it is refused for
    that, and `test_a_reason_is_given_for_every_lane_that_is_not_qualified` is its test.
    """
    matrix = q.load()
    assert matrix.rows, "the matrix holds no row at all"
    claiming = [row for row in matrix.rows if row.proof_strength != "none"]
    assert claiming, "the matrix attests no lane at all"
    for row in claiming:
        missing = row.missing()
        assert missing == {}, (row.lane, missing)
        assert set(row.prerequisites) == set(q.PREREQUISITES), row.lane
        for name in q.PREREQUISITES:
            assert row.prerequisites[name].get("evidence"), (row.lane, name)
        assert row.versions and row.effective and row.series_identity
        # A lane with no install registers no plugin hook, and `missing()` already says the
        # empty list is the attestation there (#154). This line states the same rule: stricter
        # than the code would refuse the comparative lane for a hook nobody could register.
        assert row.hooks or row.prerequisites["plugin"].get("absent") is True, row.lane
        assert row.proof.get("tickets") and row.proof.get("attests"), row.lane
        assert row.command, row.lane


def test_a_reason_is_given_for_every_lane_that_is_not_qualified():
    """UNQUALIFIED is a verdict with a reason and an owner, never a blank cell."""
    for row in q.load().rows:
        if row.qualified:
            continue
        assert row.note, f"{row.lane} is unqualified without saying why"
        assert row.proof.get("does_not_attest"), row.lane


def test_the_versions_a_row_attests_are_the_pins_the_lane_builds(tmp_path):
    """Current pins pass parity; a historical row stays evidence but is refused as stale."""
    current = _current_versions()
    matrix = q.load()
    checked = 0
    for row in matrix.rows:
        if not row.versions or not row.qualified:
            continue
        decision = matrix.decide(row.lane)
        if row.versions == current:
            assert decision.qualified, (row.lane, decision.detail)
        else:
            assert decision.code == "no-parity", (row.lane, decision.detail)
        checked += 1
    assert checked, "no qualified row carries versions to compare"

    fixture, lane = _gate_fixture(tmp_path)
    assert fixture.require(lane).versions == current


def test_the_hooks_a_row_attests_are_the_ones_the_plugin_registers(tmp_path):
    """Read from the bundle the pins' build rule produces, not from a constant."""
    from te_harness.docker_native import hook_types, require_hooks

    build = subprocess.run([sys.executable, os.path.join(REPO, "scripts", "build_plugin.py"),
                            "--vibe", "--out", str(tmp_path)], capture_output=True, text=True)
    assert build.returncode == 0, build.stderr[-2000:]
    plugin = os.path.join(str(tmp_path), "tokeneconomizer")
    require_hooks(plugin)
    registered = list(hook_types(os.path.join(plugin, "ai.mistral.vibe", "hooks.toml")))
    for row in q.load().rows:
        if not row.hooks:
            continue
        assert list(row.hooks) == registered, row.lane


def test_the_cadence_a_row_attests_is_the_benchmark_cadence_not_the_product_default():
    """Design D7: the two cadences are different units and neither may be silently swapped."""
    from te_bench import mechanism_arms
    from tokeneconomizer.plugin.config import LiveConfig

    matrix = q.load()
    learning = [row for row in matrix.rows if row.effective.get("cadence")]
    assert learning, "no row attests a cadence at all"
    for row in learning:
        cadence = row.effective["cadence"]
        assert cadence["propose_every"] == mechanism_arms.PROPOSE_EVERY, row.lane
        assert cadence["product_default"] == LiveConfig.microskills_propose_every, row.lane
        assert cadence["propose_every"] != cadence["product_default"], \
            "the benchmark cadence and the product default must stay distinguishable"


def test_the_series_identity_rule_a_row_attests_is_the_one_its_perimeter_enforces():
    """The identity fields and the resume rule are the same on every lane; the HOMES are the
    perimeter's. A container lane mounts `/state` and `/vibe`; a host lane runs in its own run
    directory, and a row that stated the container's paths for it would name a mount that does
    not exist -- so the check follows the runner's module, which is structural."""
    from te_harness.docker_native.series import IDENTITY_FIELDS

    for row in q.load().rows:
        identity = row.series_identity
        if not identity:
            continue
        assert tuple(identity["fields"]) == tuple(IDENTITY_FIELDS), row.lane
        assert identity["resume_refusal"] == "series-diverged", row.lane
        assert identity["state_home"] and identity["vibe_home"], row.lane
        if row.runner.startswith("te_harness.docker_native"):
            assert identity["state_home"] == "/state", row.lane
            assert identity["vibe_home"] == "/vibe", row.lane
        else:
            assert identity["state_home"] != "/state", row.lane


def test_every_row_names_a_command_that_exists_and_is_in_the_page():
    """The matrix must be reproducible from its own text: a path that is gone is not a proof."""
    page = open(PAGE, encoding="utf-8").read()
    for row in q.load().rows:
        if not row.command:
            continue
        assert row.command in page, f"{row.lane}: its command is not in {PAGE}"
        for token in row.command.split():
            if token.endswith(".sh"):
                assert os.path.exists(os.path.join(REPO, token)), \
                    f"{row.lane}: {token} does not exist"


# ---- no missing row means no launch -----------------------------------------------------
def test_a_lane_the_matrix_does_not_know_is_refused_and_not_allowed():
    with pytest.raises(q.QualificationRefusal) as found:
        q.require_qualified(agent="nobody", runner="te_harness.nowhere:make_runner")
    assert found.value.code == "no-qualification"
    assert "nobody" in str(found.value)


def test_a_row_that_is_not_qualified_refuses_its_launch_and_names_its_owner():
    """Pi is the ticket's own example: unqualified, refused, and owned by a tracker."""
    agent, runner, configuration = _row_agent(_document(), "pi").split("/")
    with pytest.raises(q.QualificationRefusal) as found:
        q.require_qualified(agent=agent, runner=runner, configuration=configuration)
    assert found.value.code in ("unqualified-lane", "no-qualification")
    assert "#123" in str(found.value) or "pi" in str(found.value).lower()


@pytest.mark.parametrize("prerequisite,code", [
    ("docker", "no-docker"),
    ("plugin", "no-plugin"),
    ("volume", "not-a-mount"),
    ("hooks", "unregistered-hooks"),
    ("trace", "no-native-trace"),
    ("parity", "no-parity"),
])
def test_each_removed_prerequisite_is_a_named_refusal(tmp_path, prerequisite, code):
    """Remove one prerequisite from the shipped row; the named refusal is the only answer.

    The codes are the Docker lanes' own (`image.py`, `session.py`, `export.py`, `pins.py`),
    reused rather than re-spelled, so a reader who knows one knows the other.
    """
    document = _document()
    lane = _first_attested(document)
    matrix = _mutated(tmp_path, lambda doc: [
        row["prerequisites"].pop(prerequisite) or None
        for row in doc["rows"] if row["lane"] == lane])
    with pytest.raises(q.QualificationRefusal) as found:
        matrix.require(lane)
    assert found.value.code == code, (prerequisite, found.value.as_dict())
    assert prerequisite in str(found.value)


def test_a_prerequisite_naming_no_evidence_is_not_an_attestation(tmp_path):
    """An empty dict is a row saying "trust me"; the evidence key is what makes it a proof."""
    document = _document()
    lane = _first_attested(document)
    for row in document["rows"]:
        if row["lane"] == lane:
            row["prerequisites"]["trace"] = {}
    path = tmp_path / "qualification.json"
    path.write_text(json.dumps(document), encoding="utf-8")
    with pytest.raises(q.QualificationRefusal) as found:
        q.load(str(path)).require(lane)
    assert found.value.code == "no-native-trace"


def test_a_campaign_on_a_qualified_run_stays_refused_by_its_own_gate(tmp_path):
    """A qualified RUN is not a qualified CAMPAIGN: #136, parity and the budget are separate."""
    matrix, lane = _gate_fixture(tmp_path)
    quiet = matrix.require(lane)
    assert quiet.qualified is True
    with pytest.raises(q.QualificationRefusal) as found:
        matrix.require(lane, campaign=True)
    assert found.value.code == "no-campaign"
    assert "#136" in str(found.value)


def test_a_smoke_proven_lane_is_refused_for_a_campaign(tmp_path):
    """Web-Bench's proof is one conversation per task on a scripted provider: no campaign."""
    lane = None
    for row in _document()["rows"]:
        if row.get("proof_strength") == "smoke":
            lane = row["lane"]
    assert lane, "the matrix must say which lane is smoke-proven only"
    pieces = lane.split("/")
    with pytest.raises(q.QualificationRefusal) as run:
        q.require_qualified(agent=pieces[0], runner=pieces[1], configuration=pieces[2])
    assert run.value.code in ("unqualified-lane", "smoke-only")
    with pytest.raises(q.QualificationRefusal) as campaign:
        q.require_qualified(agent=pieces[0], runner=pieces[1], configuration=pieces[2],
                            campaign=True)
    assert campaign.value.code == "smoke-only"


def test_a_matrix_that_cannot_be_read_is_a_refusal_not_an_empty_pass(tmp_path):
    path = tmp_path / "qualification.json"
    path.write_text("{not json", encoding="utf-8")
    with pytest.raises(q.QualificationRefusal) as found:
        q.load(str(path))
    assert found.value.code == "bad-matrix"
    with pytest.raises(q.QualificationRefusal) as absent:
        q.load(str(tmp_path / "nowhere.json"))
    assert absent.value.code == "bad-matrix"


def test_the_manifest_says_qualified_and_not_qualified_before_any_campaign():
    manifest = q.load().manifest()
    assert manifest["schema"] == q.SCHEMA and manifest["ticket"] == 148
    for row in manifest["rows"]:
        assert isinstance(row["qualified"], bool)
        assert row["lane"] and row["command"]
    attested = [row["lane"] for row in manifest["rows"] if row["qualified"]]
    assert attested, "the matrix attests nothing: the manifest would be an empty claim"
    assert manifest["unqualified"], "an unqualified lane must be listed, not omitted"
    assert sorted(manifest["unqualified"]) == sorted(
        row["lane"] for row in manifest["rows"] if not row["qualified"])


def test_the_committed_manifest_and_report_are_what_the_matrix_renders():
    """Byte-identical regeneration: the committed page cannot drift from the data."""
    matrix = q.load()
    for name, rendered in (("manifest.json", matrix.manifest()),
                           ("report.md", matrix.report())):
        path = os.path.join(DOCS, name)
        assert os.path.isfile(path), f"{path} is missing: run the renderer"
        committed = open(path, encoding="utf-8").read()
        assert committed == q.render(rendered), \
            f"{name} is stale: re-render it from experiments/qualification.json"


# ---- one verdict, four chokepoints ------------------------------------------------------
def _driver():
    spec = importlib.util.spec_from_file_location(
        "_qualification_run_experiment", os.path.join(EXPERIMENTS, "scripts", "run_experiment.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _sweep_plan():
    spec = importlib.util.spec_from_file_location(
        "_qualification_sweep_plan", os.path.join(EXPERIMENTS, "scripts", "sweep_plan.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_driver_refuses_an_unqualified_lane_before_importing_its_harness():
    """The refusal has to come before the factory: a harness is built, and may bill."""
    driver = _driver()
    with pytest.raises(SystemExit) as found:
        driver.load_runner("te_harness.webbench:make_runner", "pi")
    assert "unqualified-lane" in str(found.value) or "no-qualification" in str(found.value)
    # The synthetic runner is not a lane, and says so rather than passing for one.
    assert driver.load_runner("stub", "pi").__class__.__name__ == "StubRunner"


def test_unknown_factories_cannot_bypass_the_driver_guard(tmp_path, monkeypatch):
    marker = tmp_path / "imported"
    (tmp_path / "unqualified_probe.py").write_text(
        f"from pathlib import Path\nPath({str(marker)!r}).touch()\n"
        "def factory(agent=None): raise AssertionError('must not be built')\n")
    monkeypatch.syspath_prepend(str(tmp_path))
    with pytest.raises(SystemExit, match="no-qualification"):
        _driver().load_runner("unqualified_probe:factory", "vibe")
    assert not marker.exists(), "unqualified code must not even be imported"


def test_stub_sweeps_still_run_without_campaign_qualification(tmp_path):
    tasks = tmp_path / "tasks.json"
    tasks.write_text(json.dumps([{"instance_id": "task-1", "repo": "expressjs",
                                  "problem_statement": "synthetic task"}]))
    env = dict(os.environ, DRYRUN="0", RUNNER="stub", ARMS="baseline", SEEDS="0",
               REPOS="expressjs", TOKENECONOMIZER_RESULTS=str(tmp_path / "results"),
               DOMAIN="webbench", TASKS_FILE=str(tasks), DETACH="0", LIMIT="1",
               TOKENECONOMIZER_ENV_FILE=str(tmp_path / "absent.env"))
    done = subprocess.run(["bash", os.path.join(EXPERIMENTS, "scripts", "launch", "main_sweep.sh")],
                          env=env, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stdout + done.stderr
    assert "SYNTHETIC" in done.stderr


def test_the_planner_reports_the_verdict_of_the_lane_it_plans():
    """`sweep_plan` is the offline twin of the launcher: same lane, same verdict, no launch."""
    plan = _sweep_plan()
    decision = plan.qualification_for("claude", "te_harness.swebench:make_runner")
    assert decision.qualified is False
    assert plan.resolve_arms("swebench", ["baseline"]) == ["baseline"], \
        "planning a slice is free and must stay possible for an unqualified lane"


def test_the_launchers_ask_the_matrix_rather_than_restating_it():
    """One source of truth or two vocabularies: the shell calls the module, it does not copy it."""
    env_sh = open(os.path.join(EXPERIMENTS, "scripts", "launch", "_env.sh"),
                  encoding="utf-8").read()
    sweep = open(os.path.join(EXPERIMENTS, "scripts", "launch", "main_sweep.sh"),
                 encoding="utf-8").read()
    assert "te_check_qualification" in env_sh, "te_check_routing does not consult the matrix"
    assert "te_check_qualification" in sweep, "main_sweep.sh does not consult the matrix"
    for text in (env_sh, sweep):
        assert "te_bench.qualification" in text or "te_bench/qualification" in text


def test_the_module_command_line_refuses_with_the_code_and_exit_two():
    done = subprocess.run([sys.executable, "-m", "te_bench.qualification", "--require",
                           "--agent", "pi", "--runner", "te_harness.swebench:make_runner"],
                          cwd=EXPERIMENTS, capture_output=True, text=True, timeout=120)
    assert done.returncode == 2, (done.returncode, done.stdout, done.stderr)
    assert "unqualified-lane" in (done.stdout + done.stderr)

    quiet = subprocess.run([sys.executable, "-m", "te_bench.qualification", "--manifest"],
                           cwd=EXPERIMENTS, capture_output=True, text=True, timeout=120)
    assert quiet.returncode == 0, quiet.stderr
    assert json.loads(quiet.stdout)["schema"] == q.SCHEMA


def test_the_default_suite_stays_offline_and_the_module_imports_no_docker():
    """te_bench is the benchmark core; the Docker perimeter is te_harness (design D1)."""
    source = open(os.path.join(EXPERIMENTS, "te_bench", "qualification.py"),
                  encoding="utf-8").read()
    assert "import docker" not in source
    top_level = [line for line in source.splitlines()
                 if line.startswith(("import ", "from "))]
    assert not [line for line in top_level if "te_harness" in line], \
        f"the Docker package must be imported lazily, inside a function: {top_level}"


# ---- a passing single conversation proves nothing about a retried lane ------------------
def test_one_conversation_per_task_does_not_qualify_a_lane_that_retries():
    """ADR-0006: the first qualification is a one-conversation lane, and stays that one.

    The matrix is the document `webbench.require_campaign` reads. A single-conversation
    proof must come back allowed while the benchmark's own retry rule (2) stays refused --
    that is the whole point of asking a document rather than trusting a green suite.
    """
    from te_harness.docker_native import webbench as lane

    manifest = q.load().manifest()
    single = lane.require_campaign(retry=1, qualification=manifest)
    assert single["qualification"] == "single-conversation"
    with pytest.raises(lane.WebBenchRefusal) as refused:
        lane.require_campaign(retry=lane.RETRY_DEFAULT, qualification=manifest)
    assert refused.value.code in ("no-qualification", "multi-conversation")


def test_reading_the_matrix_changes_no_protocol_and_no_profile():
    """A matrix is a reading: no env var, no cadence and no profile may move because of it."""
    from te_bench import mechanism_arms
    from tokeneconomizer.plugin.config import LiveConfig

    before = dict(os.environ)
    q.load().manifest()
    q.load().report()
    assert dict(os.environ) == before, [k for k in set(os.environ) ^ set(before)]
    assert "TE_PROPOSE_EVERY" not in os.environ
    assert mechanism_arms.PROPOSE_EVERY == 5
    assert LiveConfig.microskills_propose_every == 3
    assert mechanism_arms.FOUR_ARMS == ("baseline", "inject-only", "code-memory-only",
                                        "code-memory-microskills")


# ---- the development mode (#157): one decision point, two questions ----------------------
# A development run exercises a combination nobody has qualified yet. It is NOT a
# qualification, so the verdict it gets stays falsy and carries the marker that says which
# run it authorizes -- and the refusals that are about the lane being unusable (a synthetic
# runner, no row at all, two rows, a missing attestation, a version that moved) are not
# converted, because a development run cannot fix any of them.
UNQUALIFIED_LANE = "claude/te_harness.swebench:make_runner/historical-no-plugin"
SMOKE_LANE = "vibe/te_harness.docker_native.webbench/webbench-single-conversation"
RUN_QUALIFIED_LANE = "vibe/te_harness.docker_native/native-session"


def test_development_mode_exercises_an_unqualified_lane_and_says_it_is_not_qualified():
    """The lane is exercisable, and the verdict still refuses to call it qualified."""
    decision = q.decide(*UNQUALIFIED_LANE.split("/"), campaign=True, development=True)
    assert decision.development is True, "a development run has to carry its own marker"
    assert decision.qualified is False and not decision
    assert decision.code == "unqualified-lane"


def test_the_same_lane_is_refused_as_a_campaign_with_its_native_reason():
    """Strict stays the default: without the marker, the pool is the matrix's own code."""
    decision = q.decide(*UNQUALIFIED_LANE.split("/"), campaign=True)
    assert decision.development is False
    assert not decision and decision.code == "unqualified-lane"
    with pytest.raises(q.QualificationRefusal) as refused:
        q.require_qualified(*UNQUALIFIED_LANE.split("/"), campaign=True)
    assert refused.value.code == "unqualified-lane"
    assert refused.value.development is False


def test_a_run_qualified_lane_that_is_not_campaign_qualified_is_development_exercisable(tmp_path):
    """`no-campaign` is convertibly development-only; stale parity never is."""
    matrix, lane = _gate_fixture(tmp_path)
    strict = matrix.decide(lane, campaign=True)
    assert strict.code == "no-campaign" and not strict
    loose = matrix.decide(lane, campaign=True, development=True)
    assert loose.development is True and loose.code == "no-campaign" and not loose


def test_a_smoke_proven_lane_is_development_exercisable_and_still_refused_as_a_campaign():
    """A weaker proof is not a stronger lane: development converts it, a campaign does not."""
    strict = q.decide(*SMOKE_LANE.split("/"), campaign=True)
    assert strict.code == "smoke-only" and not strict
    loose = q.decide(*SMOKE_LANE.split("/"), campaign=True, development=True)
    assert loose.development is True and loose.code == "smoke-only" and not loose


def test_only_the_not_qualified_refusals_are_converted_by_development():
    """The list IS the contract: widening it would turn a missing lane into a mode.

    `synthetic-runner` says no agent runs, `no-qualification` says nobody described the lane,
    `ambiguous-lane` says two rows claim it and `no-parity` says the versions moved. A
    development run can exercise none of those -- it changes WHICH question is answered, never
    whether the checks run.
    """
    assert q.DEVELOPMENT_CODES == ("smoke-only", "unqualified-lane", "no-campaign")
    for code in ("synthetic-runner", "no-qualification", "ambiguous-lane", "no-parity",
                 "bad-matrix", "no-docker", "unregistered-hooks"):
        assert code not in q.DEVELOPMENT_CODES, code


@pytest.mark.parametrize("lane, code", [
    # No row at all: a development run cannot attest a lane nobody described.
    ("noise/te_harness.swebench:make_runner/historical-no-plugin", "no-qualification"),
    # The synthetic runner runs no agent: there is nothing to develop against.
    ("pi/stub/historical-host", "synthetic-runner"),
])
def test_development_mode_does_not_rescue_a_lane_the_matrix_cannot_describe(lane, code):
    decision = q.decide(*lane.split("/"), campaign=True, development=True)
    assert decision.development is False, "development converts a missing qualification only"
    assert not decision and decision.code == code


def test_development_mode_does_not_rescue_a_missing_attestation(tmp_path):
    """An unattested row is not an unqualified lane: the facts are missing, not the proof."""
    matrix = _mutated(tmp_path,
                      lambda document: _row(document, RUN_QUALIFIED_LANE).update(hooks=[]))
    decision = matrix.decide(RUN_QUALIFIED_LANE, campaign=True, development=True)
    assert decision.development is False
    assert decision.code == "unregistered-hooks", decision.detail


def test_development_mode_does_not_rescue_versions_that_moved(tmp_path):
    """A development run exercises the lane the matrix describes, not another one."""
    def drift(document):
        _row(document, RUN_QUALIFIED_LANE)["versions"] = {"pins_fingerprint": "moved"}
    matrix = _mutated(tmp_path, drift)
    decision = matrix.decide(RUN_QUALIFIED_LANE, campaign=True, development=True)
    assert decision.development is False and decision.code == "no-parity"


def test_development_mode_does_not_pick_between_two_matching_rows(tmp_path):
    """Two rows is still an ambiguity: a development run names its lane like any other."""
    marker = "historical-no-plugin"

    def duplicate(document):
        twin = json.loads(json.dumps(_row(document, f"claude/te_harness.swebench:make_runner/"
                                                   f"{marker}")))
        twin["configuration"] = "historical-no-plugin-copy"
        twin["lane"] = q.Lane(twin["agent"], twin["runner"], twin["configuration"]).key
        document["rows"].append(twin)
    matrix = _mutated(tmp_path, duplicate)
    decision = matrix.decide(q.Lane("claude", "te_harness.swebench:make_runner", ""),
                             development=True)
    assert decision.development is False and decision.code == "ambiguous-lane"


def test_the_module_command_line_announces_development_and_exits_zero():
    """The launcher's third mode: exit 0, and the announcement carries the native reason."""
    argv = [sys.executable, "-m", "te_bench.qualification", "--development", "--require",
            "--agent", "claude", "--runner", "te_harness.swebench:make_runner",
            "--configuration", "historical-no-plugin"]
    done = subprocess.run(argv, cwd=EXPERIMENTS, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, (done.returncode, done.stdout, done.stderr)
    loud = done.stdout + done.stderr
    assert "development" in loud.lower()
    assert "unqualified-lane" in loud, "the announcement has to carry the native reason"
    assert "not qualified" in loud.lower()

    strict = [part for part in argv if part != "--development"]
    refused = subprocess.run(strict, cwd=EXPERIMENTS, capture_output=True, text=True,
                             timeout=120)
    assert refused.returncode == 2, (refused.returncode, refused.stdout, refused.stderr)


def test_the_module_command_line_refuses_development_for_a_lane_with_no_row():
    """`--development` answers one question; it does not turn the CLI into a wildcard."""
    done = subprocess.run([sys.executable, "-m", "te_bench.qualification", "--development",
                           "--require", "--agent", "noise",
                           "--runner", "te_harness.swebench:make_runner"],
                          cwd=EXPERIMENTS, capture_output=True, text=True, timeout=120)
    assert done.returncode == 2, (done.returncode, done.stdout, done.stderr)
    assert "no-qualification" in (done.stdout + done.stderr)
