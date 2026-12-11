"""The two launch modes (#157): one decision, announced, marked, and never a campaign.

#153 asks for a development mode that exercises a combination nobody has qualified yet, and
for a strict campaign that refuses it. Both questions are asked of the ONE place that decides
(`te_bench.qualification`), and the three entry points -- the driver, the planner and the
launchers -- have to reach the same answer. This file guards that agreement and the marking:

* **a lane refused as a campaign is exercisable as a development run**, announced before
  anything is built or imported, with the matrix's own reason and no runner substitution;
* **the same lane is refused as a campaign**, before a runner is created: no implicit bypass,
  no fallback to the host;
* **the campaign plan is a condition of a campaign**, assessed before a runner is created or
  imported, and never of a development run (which is not a campaign);
* **a development result is marked in the row and in its own arm directory**, and the
  canonical index of `aggregate.py` excludes it unless it is asked for by name.

The container half -- a real refusal observed with a scripted provider and no model call --
lives in `experiments/docker/tests/test_launch_modes.py`.
"""
import importlib.util
import json
import os
import subprocess
import sys

import pytest

EXPERIMENTS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO = os.path.dirname(EXPERIMENTS)
for _path in (EXPERIMENTS, REPO):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from te_bench import qualification as q            # noqa: E402
from te_harness import campaign_plan as plan       # noqa: E402

SCRIPTS = os.path.join(EXPERIMENTS, "scripts")
UNQUALIFIED = "claude/te_harness.swebench:make_runner/historical-no-plugin"


def _module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _driver():
    return _module("_modes_run_experiment", os.path.join(SCRIPTS, "run_experiment.py"))


def _sweep_plan():
    return _module("_modes_sweep_plan", os.path.join(SCRIPTS, "sweep_plan.py"))


def _aggregate():
    return _module("_modes_aggregate", os.path.join(SCRIPTS, "aggregate.py"))


def _plan_file(tmp_path, **moves):
    """A complete, approved plan whose scope is the pilot: four arms, the first seed."""
    document = _plan_document()
    for dotted, value in moves.items():
        node, path = document, dotted.split(".")
        for part in path[:-1]:
            node = node.setdefault(part, {})
        node[path[-1]] = value
    target = tmp_path / "plan.json"
    target.write_text(json.dumps(document), encoding="utf-8")
    return str(target)


def _plan_document():
    """Written out here rather than derived from `campaign_plan.FIELDS` on purpose.

    The fixture is an independent statement of what a complete plan is: built from the schema
    it could never disagree with it, and the driver's gate would then be tested against
    itself.
    """
    return {
        "schema": 1,
        "_status": "approved",
        "pilot": {"repository": "example/project"},
        "effective": {"provider": "example-provider", "model": "example-model-1"},
        "versions": {"plugin": plan.plugin_version(), "cli": "0.0.2",
                     "model": "example-model-1", "provider_revision": "rev-7",
                     "image_digests": ["sha256:" + "a" * 64]},
        "parameters": {"generation": {"temperature": 0.0},
                       "attempt": {"max_attempts": 1}},
        "analysis": {"resolution_margin": 0.02, "avoided_work_gain": 0.10,
                     "method": "paired per task and seed, interval reported",
                     "frozen_at": "2026-12-11"},
        "observations": {"first_at": None},
        "estimate": {"task_runs": 277, "usd": 94.18},
        "scope": {"arms": list(plan.FOUR_ARMS), "seeds": [0],
                  "conversations_per_task": 1,
                  "order": [{"arm": arm, "repository": "example/project", "seed": 0}
                            for arm in plan.FOUR_ARMS]},
        "cap": {"amount_usd": 120.0},
        "stop": {"conditions": ["stop at the cap"]},
        "resume": {"condition": "resume only if the plugin 0.0.2 is the frozen one"},
        "reference_control": {"description": "the existing digest and prompt, byte-identical",
                              "digest_unchanged": True, "prompt_unchanged": True},
    }


# ---- the driver: one question, two modes ------------------------------------------------

def test_the_driver_refuses_an_unqualified_lane_as_a_campaign(capsys):
    with pytest.raises(SystemExit) as refused:
        _driver().require_qualified_lane("claude", "te_harness.swebench:make_runner",
                                         "historical-no-plugin")
    assert "unqualified-lane" in str(refused.value)
    assert "historical-no-plugin" in str(refused.value), "the native reason names the lane"


def test_the_driver_announces_a_development_run_and_returns_no_proof(capsys):
    """The lane is exercisable; nothing claims it is qualified, and nothing is substituted."""
    row = _driver().require_qualified_lane("claude", "te_harness.swebench:make_runner",
                                           "historical-no-plugin", development=True)
    assert row is None, "a development lane has no attested row, and no row is invented"
    announced = capsys.readouterr().err
    assert "[development]" in announced
    assert "unqualified-lane" in announced, "the announcement carries the matrix's own reason"
    assert "not a Docker qualification" in announced


def test_the_synthetic_runner_stays_synthetic_in_development_mode(capsys):
    """`stub` is not a lane in either mode: development does not make it a benchmark."""
    assert _driver().require_qualified_lane("pi", "stub", "historical-host",
                                            development=True) is None
    assert "SYNTHETIC" in capsys.readouterr().err


def test_a_development_run_does_not_consult_the_campaign_plan(capsys):
    """#157: the plan authorizes a CAMPAIGN; a development run is announced instead."""
    assert _driver().require_campaign_plan(arm="baseline", seed=0, repository="example/project",
                                           development=True) is None
    assert "campaign plan is NOT consulted" in capsys.readouterr().err


def test_the_driver_refuses_a_campaign_the_committed_plan_does_not_authorize():
    """The skeleton authorizes nothing, so a campaign stops before a runner exists."""
    with pytest.raises(SystemExit) as refused:
        _driver().require_campaign_plan(arm="baseline", seed=0, repository="django/django")
    assert "plan-" in str(refused.value)
    assert "development" in str(refused.value).lower(), "the remedy is named, not implied"


def test_the_driver_runs_a_campaign_the_plan_authorizes_and_covers(tmp_path):
    path = _plan_file(tmp_path)
    verdict = _driver().require_campaign_plan(arm="baseline", seed=0,
                                              repository="example/project", plan_path=path,
                                              protocol="historical-no-plugin")
    assert verdict.verdict == plan.APPROVED


def test_the_driver_refuses_a_campaign_cell_outside_the_authorized_scope(tmp_path):
    with pytest.raises(SystemExit) as refused:
        _driver().require_campaign_plan(arm="spiral-only", seed=0,
                                        repository="example/project",
                                        plan_path=_plan_file(tmp_path))
    assert "plan-scope-mismatch" in str(refused.value)


def _attesting_matrix(tmp_path, lane_agent="vibe", runner="unqualified_probe:factory",
                      configuration="historical-host"):
    """The shipped matrix plus one ATTESTED row for a probe lane, so the plan gate is reachable.

    The row is cloned from an attested one (same versions, so the parity check passes) and
    only re-keyed: the point is to make the qualification gate say yes, so that what stops the
    import is visibly the plan gate and not the matrix.
    """
    with open(q.MATRIX_PATH, encoding="utf-8") as stream:
        document = json.load(stream)
    source = next(row for row in document["rows"]
                  if row["qualified"] and row["proof_strength"] == "session")
    clone = json.loads(json.dumps(source))
    clone.update(agent=lane_agent, runner=runner, configuration=configuration,
                 lane=f"{lane_agent}/{runner}/{configuration}",
                 # A row flips `campaign` only with its own proof; this fixture is a
                 # stand-in for that proof, and it exists so the PLAN gate is the one that
                 # refuses -- the qualification gate has nothing left to say.
                 campaign=True)
    document["rows"].append(clone)
    target = tmp_path / "matrix.json"
    target.write_text(json.dumps(document), encoding="utf-8")
    return str(target)


def test_the_driver_never_builds_a_runner_before_both_gates_pass(tmp_path, monkeypatch):
    """Order, stated once: qualification, then plan, then the import. Neither is optional."""
    marker = tmp_path / "imported"
    (tmp_path / "unqualified_probe.py").write_text(
        f"from pathlib import Path\nPath({str(marker)!r}).touch()\n"
        "def factory(agent=None): raise AssertionError('must not be built')\n")
    monkeypatch.syspath_prepend(str(tmp_path))
    with pytest.raises(SystemExit, match="no-qualification"):
        _driver().load_runner("unqualified_probe:factory", "vibe")
    assert not marker.exists(), "an unqualified lane is refused before its module is imported"

    # The same factory, now ATTESTED by the matrix and asked for by a plan that authorizes
    # nothing: the plan gate runs before the factory is imported, so nothing is imported.
    monkeypatch.setenv(q.MATRIX_ENV, _attesting_matrix(tmp_path))
    with pytest.raises(SystemExit, match="plan-"):
        _driver().load_runner("unqualified_probe:factory", "vibe", arm="baseline", seed=0,
                              repo="django/django", development=False)
    assert not marker.exists(), "an unapproved plan is refused before the module is imported"


# ---- the planner asks the same question ------------------------------------------------

def test_the_planner_and_the_driver_reach_the_same_verdict():
    """One decider: the offline twin cannot answer differently from the driver."""
    planner = _sweep_plan()
    strict = planner.qualification_for(*UNQUALIFIED.split("/"))
    assert not strict.qualified and strict.code == "unqualified-lane"
    loose = planner.qualification_for(*UNQUALIFIED.split("/"), development=True)
    assert loose.development is True and not loose
    assert loose.as_dict() == q.decide(*UNQUALIFIED.split("/"), campaign=True,
                                      development=True).as_dict()


def test_the_planner_refuses_a_campaign_lane_before_enumerating_a_cell(capsys):
    with pytest.raises(SystemExit) as refused:
        _sweep_plan().resolve_arms("swebench", ["baseline"], agent="claude",
                                   runner="te_harness.swebench:make_runner",
                                   protocol="historical-no-plugin")
    assert "unqualified-lane" in str(refused.value)

    announced = _sweep_plan().resolve_arms("swebench", ["baseline"], agent="claude",
                                           runner="te_harness.swebench:make_runner",
                                           protocol="historical-no-plugin", development=True)
    assert announced == ["baseline"], "a development plan is free: no cell is run"
    assert "[development]" in capsys.readouterr().err


def test_the_planner_refuses_a_campaign_the_plan_does_not_cover(tmp_path, monkeypatch):
    """A plan of campaign cells is refused at planning time, before a cell is enumerated."""
    path = _plan_file(tmp_path)
    with pytest.raises(SystemExit) as refused:
        _sweep_plan().require_campaign_plan(arms=["spiral-only"], seeds=[0], plan_path=path)
    assert "plan-scope-mismatch" in str(refused.value)
    assert _sweep_plan().require_campaign_plan(arms=["baseline"], seeds=[0],
                                              plan_path=path).verdict == plan.APPROVED


# ---- one vocabulary across the entry points --------------------------------------------

def test_every_entry_point_takes_its_mode_from_the_same_flag():
    """A mode flag that exists on one surface only would be a second system."""
    driver = open(os.path.join(SCRIPTS, "run_experiment.py"), encoding="utf-8").read()
    planner = open(os.path.join(SCRIPTS, "sweep_plan.py"), encoding="utf-8").read()
    env_sh = open(os.path.join(SCRIPTS, "launch", "_env.sh"), encoding="utf-8").read()
    sweep = open(os.path.join(SCRIPTS, "launch", "main_sweep.sh"), encoding="utf-8").read()
    for name, text in (("driver", driver), ("planner", planner)):
        assert '"--development"' in text, f"{name} takes no --development"
    assert "--development" in env_sh and "te_check_qualification" in env_sh
    assert "te_check_campaign_plan" in env_sh, "the shell half has no plan gate"
    assert "--development" in sweep and "te_check_campaign_plan" in sweep
    for name, text in (("driver", driver), ("planner", planner), ("_env.sh", env_sh),
                       ("main_sweep.sh", sweep)):
        assert "te_bench.qualification" in text or "te_bench/qualification" in text, name
        assert "campaign_plan" in text, name


def test_the_driver_and_the_index_share_one_spelling_of_the_mark():
    """The mark is the same value everywhere, or a report cannot filter on it."""
    driver, aggregate = _driver(), _aggregate()
    assert driver.DEVELOPMENT == aggregate.DEVELOPMENT == "development"
    assert aggregate.is_development_arm("baseline--development")
    assert aggregate.is_development_arm("baseline--warm-stock-v1--development")
    assert not aggregate.is_development_arm("baseline")
    assert not aggregate.is_development_arm("baseline--warm-stock-v1")


# ---- the marking, and the exclusion it buys ---------------------------------------------

def _row(root, arm, cell, instance, **kw):
    """One synthetic run directory with a row.json, the shape aggregate.py walks."""
    directory = os.path.join(str(root), arm, cell, f"20260101T000000Z__000__{instance}__{arm}")
    os.makedirs(directory, exist_ok=True)
    row = {"instance": instance, "repo": "django/django", "seed": 0, "arm": arm,
           "resolved": True, "num_turns": 4, "tokens_total": 100, "input_tokens": 10,
           "output_tokens": 5, "cache_read_input_tokens": 0,
           "cache_creation_input_tokens": 0, "run_dir": directory}
    row.update(kw)
    with open(os.path.join(directory, "row.json"), "w", encoding="utf-8") as stream:
        json.dump(row, stream)
    return directory


def _aggregate_run(argv):
    module = _aggregate()
    old = sys.argv
    sys.argv = ["aggregate.py"] + argv
    try:
        module.main()
    finally:
        sys.argv = old


def _index_rows(root):
    import csv
    with open(os.path.join(str(root), "index", "all_rows.csv"), encoding="utf-8") as stream:
        return list(csv.DictReader(stream))


def test_a_development_arm_is_excluded_from_the_official_index(tmp_path, capsys):
    """`baseline--development` is a development cell: the canonical index must not hold it."""
    root = tmp_path / "results"
    _row(root, "baseline", "django_django_s0", "task-1")
    _row(root, f"baseline--{_aggregate().DEVELOPMENT}", "django_django_s0", "task-1",
         qualification=_aggregate().DEVELOPMENT)
    _aggregate_run([str(root)])
    rows = _index_rows(root)
    assert {row["arm"] for row in rows} == {"baseline"}
    assert not [row for row in rows if row["qualification"]], \
        "an official index carries no development row at all"
    assert "NOT in this index" in capsys.readouterr().out


def test_the_development_rows_can_be_indexed_by_name_and_carry_their_marker(tmp_path):
    module = _aggregate()
    root = tmp_path / "results"
    _row(root, "baseline", "django_django_s0", "task-1")
    _row(root, f"baseline--{module.DEVELOPMENT}", "django_django_s0", "task-1",
         qualification=module.DEVELOPMENT)
    _aggregate_run([str(root), "--include-development"])
    rows = _index_rows(root)
    marker = sorted((row["arm"], row["qualification"]) for row in rows)
    assert marker == [("baseline", ""), (f"baseline--{module.DEVELOPMENT}", module.DEVELOPMENT)]


def test_a_development_mark_survives_even_in_an_ordinary_arm_directory(tmp_path):
    """The row is the durable surface; the directory name is the structural one. Both count."""
    module = _aggregate()
    root = tmp_path / "results"
    _row(root, "baseline", "django_django_s0", "task-1", qualification=module.DEVELOPMENT)
    _row(root, "baseline", "django_django_s0", "task-2")
    _aggregate_run([str(root)])
    rows = _index_rows(root)
    assert len(rows) == 2
    assert sorted(row["instance"] for row in rows) == ["task-1", "task-2"], \
        "the column must not be a filter on its own: the structural exclusion is the gate"
    assert {row["instance"] for row in rows if row["qualification"] == module.DEVELOPMENT} \
        == {"task-1"}


def _check_plan(mode, *args, plan=None):
    """`_env.sh::te_check_campaign_plan` in a shell, exactly as a launcher calls it."""
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join([EXPERIMENTS, REPO])
    env["PY"] = sys.executable
    if plan:
        env["CAMPAIGN_PLAN"] = plan
    return subprocess.run(
        ["bash", "-c",
         'set -uo pipefail; . "$1/experiments/scripts/launch/_env.sh"; shift; '
         'te_check_campaign_plan "$@"', "_", REPO, mode, *args],
        capture_output=True, text=True, timeout=300, env=env)


def test_the_launcher_has_a_plan_gate_with_three_modes(tmp_path):
    """The shell half: a DRYRUN prints, a campaign refuses, a development run says why not."""
    refused = _check_plan("--campaign")
    assert refused.returncode != 0, refused.stdout + refused.stderr
    assert "plan-" in refused.stderr

    reported = _check_plan("--report-only", "--arms", "baseline", "--seeds", "0")
    assert reported.returncode == 0, reported.stderr
    assert "authorizes nothing" in reported.stderr

    development = _check_plan("--development")
    assert development.returncode == 0
    assert "NOT consulted" in development.stderr

    approved = _check_plan("--campaign", "--arms", "baseline", "--seeds", "0",
                           "--repository", "example/project", plan=_plan_file(tmp_path))
    assert approved.returncode == 0, approved.stderr
    assert "authorizes the execution it describes" in approved.stderr


def test_a_refused_development_run_leaves_no_marker(tmp_path):
    """A marker says a cell EXECUTED. A refusal is announced, never filed as a run.

    Reproduced against the real driver: `--development` admits a lane the matrix DESCRIBES
    and does not attest; it does not admit one nobody described. That refusal happens before
    the marker is written, so nothing under the results root may claim a development run.
    """
    tasks = tmp_path / "tasks.json"
    tasks.write_text(json.dumps([{"instance_id": "task-1", "problem_statement": "do it",
                                 "repo": "tokeneconomizer"}]), encoding="utf-8")
    results = tmp_path / "results"
    env = {k: v for k, v in os.environ.items() if k != q.MATRIX_ENV}
    env["PYTHONPATH"] = os.pathsep.join([EXPERIMENTS, REPO])
    done = subprocess.run(
        [sys.executable, os.path.join(SCRIPTS, "run_experiment.py"),
         "--arm", "baseline", "--agent", "claude", "--repo", "tokeneconomizer", "--seed", "0",
         "--adapter", "webbench", "--tasks-file", str(tasks),
         "--results-root", str(results), "--runner", "nobody_described_this:factory",
         "--development"],
        capture_output=True, text=True, timeout=300, cwd=EXPERIMENTS, env=env)
    assert done.returncode != 0, done.stdout + done.stderr
    assert "no-qualification" in done.stderr
    markers = []
    for base, _dirs, files in os.walk(str(results)):
        markers += [os.path.join(base, name) for name in files if name == "_development.json"]
    assert markers == [], f"a refused development run left a marker: {markers}"

    # The other half, so this cannot pass by never writing one at all: an ADMITTED
    # development run does write it (proved end-to-end in test_launch_modes_provider.py).
    assert not os.path.exists(str(results)), \
        "a refused run must not even create its results root"
