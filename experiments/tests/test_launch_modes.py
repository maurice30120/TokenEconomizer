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

from te_bench import comparative as protocol       # noqa: E402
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
    os.makedirs(str(tmp_path), exist_ok=True)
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
        _driver().gate_qualified_lane("claude", "te_harness.swebench:make_runner",
                                         "historical-no-plugin")
    assert "unqualified-lane" in str(refused.value)
    assert "historical-no-plugin" in str(refused.value), "the native reason names the lane"


def test_the_driver_announces_a_development_run_and_returns_no_proof(capsys):
    """The lane is exercisable; nothing claims it is qualified, and nothing is substituted."""
    row = _driver().gate_qualified_lane("claude", "te_harness.swebench:make_runner",
                                           "historical-no-plugin", development=True)
    assert row is None, "a development lane has no attested row, and no row is invented"
    announced = capsys.readouterr().err
    assert "[development]" in announced
    assert "unqualified-lane" in announced, "the announcement carries the matrix's own reason"
    assert "not a Docker qualification" in announced


def test_the_synthetic_runner_stays_synthetic_in_development_mode(capsys):
    """`stub` is not a lane in either mode: development does not make it a benchmark."""
    assert _driver().gate_qualified_lane("pi", "stub", "historical-host",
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
    # #154's lane installs no plugin, so the plan says `absent` for it: the driver compares the
    # document with the LANE, never with this checkout's manifest.
    path = _plan_file(tmp_path, **{"versions.plugin": plan.NO_PLUGIN})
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


def test_the_driver_asks_the_plan_about_the_plugin_state_of_the_LANE(tmp_path):
    """#154's lane runs "sans exiger le plugin", so a plan says so -- and only that lane may.

    The driver used to leave the plugin version to `conforms`' default, which measures this
    checkout's manifest for every lane: the historical lane was then refused for a file it
    never installs, and a plan naming a version passed for a lane that has none. The lane
    decides the answer, and the same plan is read differently by the two lanes it could
    describe.
    """
    absent = _plan_file(tmp_path / "comparative", **{"versions.plugin": plan.NO_PLUGIN})
    verdict = _driver().require_campaign_plan(arm="baseline", seed=0,
                                             repository="example/project", plan_path=absent,
                                             protocol="historical-no-plugin")
    assert verdict.verdict == plan.APPROVED
    named = _plan_file(tmp_path / "historical")
    with pytest.raises(SystemExit) as refused:
        _driver().require_campaign_plan(arm="baseline", seed=0, repository="example/project",
                                        plan_path=named, protocol="historical-no-plugin")
    assert "plan-scope-mismatch" in str(refused.value)
    assert "has no plugin" in str(refused.value)


def _attesting_matrix(tmp_path, lane_agent="vibe", runner="unqualified_probe:factory",
                      configuration="historical-host"):
    """The shipped matrix plus one ATTESTED row for a probe lane, so the plan gate is reachable.

    The row is cloned from an attested one, re-keyed and given the CURRENT static pins so the
    parity check passes. It is marked TEST FIXTURE: the point is to make the qualification gate
    say yes, so that what stops the import is visibly the plan gate and not the matrix.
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
    from te_harness.docker_native import load_pins, versions_of
    clone["versions"] = versions_of(load_pins())
    clone["note"] = ("TEST FIXTURE (not an attestation): current-pin plan-gate wiring only; "
                     "no CLI or container ran for this row")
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


def test_the_planner_asks_about_the_plugin_state_of_the_lane_it_plans(tmp_path):
    """The offline twin cannot answer differently: #154's lane has no plugin for it either.

    A plan the driver would accept for the comparative lane must not stop the enumeration that
    leads to it, and the same plan must still be refused for a lane that installs the plugin --
    otherwise the two answers would depend on which entry point a sweep happened to reach.
    """
    absent = _plan_file(tmp_path / "comparative", **{"versions.plugin": plan.NO_PLUGIN})
    verdict = _sweep_plan().require_campaign_plan(arms=["baseline"], seeds=[0],
                                                  plan_path=absent,
                                                  protocol="historical-no-plugin")
    assert verdict.verdict == plan.APPROVED
    with pytest.raises(SystemExit) as refused:
        _sweep_plan().require_campaign_plan(arms=["baseline"], seeds=[0], plan_path=absent)
    assert "plan-scope-mismatch" in str(refused.value)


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
    # The plan gate itself is shared (`te_campaign_plan_gate`); each launcher calls it.
    assert "te_campaign_plan_gate" in env_sh, "the shell half has no plan gate"
    assert "--development" in sweep and "te_campaign_plan_gate" in sweep
    codex = open(os.path.join(SCRIPTS, "launch", "codex_ab.sh"),
                 encoding="utf-8").read()
    assert "--development" in codex and "te_campaign_plan_gate" in codex, \
        "the Codex launcher runs cells too: same three modes, same gate"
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


def _index_rows(index):
    """The rows of an index DIRECTORY: the canonical `<root>/index`, or a `--out` of its own."""
    import csv
    with open(os.path.join(str(index), "all_rows.csv"), encoding="utf-8") as stream:
        return list(csv.DictReader(stream))


def test_a_development_arm_is_excluded_from_the_official_index(tmp_path, capsys):
    """`baseline--development` is a development cell: the canonical index must not hold it."""
    root = tmp_path / "results"
    _row(root, "baseline", "django_django_s0", "task-1")
    _row(root, f"baseline--{_aggregate().DEVELOPMENT}", "django_django_s0", "task-1",
         qualification=_aggregate().DEVELOPMENT)
    _aggregate_run([str(root)])
    rows = _index_rows(os.path.join(str(root), "index"))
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
    apart = tmp_path / "development-index"
    _aggregate_run([str(root), "--include-development", "--out", str(apart)])
    rows = _index_rows(apart)
    marker = sorted((row["arm"], row["qualification"]) for row in rows)
    assert marker == [("baseline", ""), (f"baseline--{module.DEVELOPMENT}", module.DEVELOPMENT)]


def test_a_development_index_needs_a_path_of_its_own(tmp_path, capsys):
    """#157 keeps development rows out of the official aggregates; `--out` is that promise.

    `--arms` has had this guard since the subset rewrite: the two CSVs are written whole every
    time, so a partial write to the canonical `<root>/index` replaces the index `compare_arms.py`
    reads under a name that says nothing about being partial. A development row is worse than a
    partial one -- it came from a combination nobody qualified -- so it is the same rule for the
    same reason, and the refusal has to land before anything is written.
    """
    module = _aggregate()
    root = tmp_path / "results"
    _row(root, "baseline", "django_django_s0", "task-1")
    _row(root, f"baseline--{module.DEVELOPMENT}", "django_django_s0", "task-1",
         qualification=module.DEVELOPMENT)
    with pytest.raises(SystemExit) as refused:
        _aggregate_run([str(root), "--include-development"])
    assert refused.value.code == 2
    said = capsys.readouterr().err
    assert "--include-development" in said and "--out" in said, said
    assert f"baseline--{module.DEVELOPMENT}" in said, "the refusal names the arms it protects"
    assert not os.path.exists(os.path.join(str(root), "index")), \
        "the canonical index must not exist: nothing was written"


def test_a_development_mark_survives_even_in_an_ordinary_arm_directory(tmp_path):
    """The row is the durable surface; the directory name is the structural one. Both count."""
    module = _aggregate()
    root = tmp_path / "results"
    _row(root, "baseline", "django_django_s0", "task-1", qualification=module.DEVELOPMENT)
    _row(root, "baseline", "django_django_s0", "task-2")
    _aggregate_run([str(root)])
    rows = _index_rows(os.path.join(str(root), "index"))
    assert len(rows) == 2
    assert sorted(row["instance"] for row in rows) == ["task-1", "task-2"], \
        "the column must not be a filter on its own: the structural exclusion is the gate"
    assert {row["instance"] for row in rows if row["qualification"] == module.DEVELOPMENT} \
        == {"task-1"}


def _check_plan(mode, *args, plan=None, **env_extra):
    """`_env.sh::te_check_campaign_plan` in a shell, exactly as a launcher calls it.

    `env_extra` is the launcher's own environment: the lane a launcher names
    (`LANE_CONFIGURATION`) is a shell variable of the same process, so a test that moves it is
    about that one thing.
    """
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join([EXPERIMENTS, REPO])
    env["PY"] = sys.executable
    if plan:
        env["CAMPAIGN_PLAN"] = plan
    env.pop("LANE_CONFIGURATION", None)
    env.update(env_extra)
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


def test_the_launcher_plan_gate_takes_the_whole_sweep_scope(tmp_path):
    """`main_sweep.sh` states every repository of its sweep, and a DRYRUN shows the answer.

    The one-repository call is the driver's; the several-repository call is the sweep's, and
    the CLI used to answer it with a usage error -- exit 2, which means "this document is not a
    plan" -- so a sweep over two repositories could never print the `plan-scope-mismatch` the
    gate exists for, and a `--report-only` dry run swallowed the code into a clean exit.
    """
    plan = _plan_file(tmp_path)
    alone = _check_plan("--campaign", "--arms", "baseline", "--seeds", "0",
                        "--repository", "example/project", plan=plan)
    assert alone.returncode == 0, alone.stderr
    assert "authorizes the execution it describes" in alone.stderr
    refused = _check_plan("--campaign", "--arms", "baseline", "--seeds", "0",
                          "--repository", "example/project", "other/project", plan=plan)
    assert refused.returncode != 0, refused.stderr
    assert "other/project" in refused.stderr
    assert "unrecognized arguments" not in refused.stderr, refused.stderr
    dry = _check_plan("--report-only", "--arms", "baseline", "--seeds", "0",
                      "--repository", "example/project", "other/project", plan=plan)
    assert dry.returncode == 0, dry.stderr
    assert "other/project" in dry.stderr, "a dry run prints the refusal it would die on"


def test_the_shell_gate_asks_the_plan_about_the_plugin_version_of_the_lane(tmp_path):
    """#157: "les lanceurs, le driver et le planificateur appliquent des règles cohérentes".

    `versions.plugin` is part of the question -- it is the versions half of "l'exécution
    correspond-elle au périmètre et aux versions réellement validés ?" -- and a gate that
    states no plugin condition makes `conforms()` skip it. A plan written for another plugin
    version was then AUTHORIZED by the launcher and refused by the driver's first cell: two
    answers to one question, which is the failure this ticket exists to prevent. The shell
    relays the LANE's statement (one rule, in `te_bench.comparative`), so the refusal here is
    the driver's own sentence, not a second one.
    """
    checkout = plan.plugin_version()
    assert protocol.plugin_statement(protocol.HISTORICAL_CONFIGURATION) == plan.PLUGIN_UNSET
    assert protocol.plugin_statement(protocol.PROTOCOL) == plan.NO_PLUGIN

    agreeing = _plan_file(tmp_path / "agreeing", **{"versions.plugin": checkout})
    approved = _check_plan("--campaign", "--arms", "baseline", "--seeds", "0",
                           "--repository", "example/project", plan=agreeing)
    assert approved.returncode == 0, approved.stderr
    assert "authorizes the execution it describes" in approved.stderr

    other = _plan_file(tmp_path / "other", **{"versions.plugin": "9.9.9"})
    refused = _check_plan("--campaign", "--arms", "baseline", "--seeds", "0",
                          "--repository", "example/project", plan=other)
    assert refused.returncode == 1, refused.stderr
    assert f"versions.plugin is '9.9.9' and this checkout builds {checkout!r}" \
        in refused.stderr, "the shell gate must give the driver's reason, not one of its own"
    assert "authorizes nothing" in refused.stderr
    with pytest.raises(SystemExit) as by_the_driver:
        _driver().require_campaign_plan(arm="baseline", seed=0, repository="example/project",
                                        plan_path=other)
    assert "plan-scope-mismatch" in str(by_the_driver.value)
    assert f"versions.plugin is '9.9.9' and this checkout builds {checkout!r}" \
        in str(by_the_driver.value), "one sentence, two surfaces"


def test_the_shell_gate_conforms_a_lane_that_has_no_plugin(tmp_path):
    """#154's lane installs none, so its plan says `absent` -- and the gate asks about IT.

    `historical-no-plugin` is a lane, not this checkout: a plan naming a version is refused
    with the lane's own reason, exactly as the driver refuses it. The reverse of the test
    above, because a gate hard-wired to the manifest would pass one and fail the other.
    """
    absent = _plan_file(tmp_path / "absent", **{"versions.plugin": plan.NO_PLUGIN})
    approved = _check_plan("--campaign", "--arms", "baseline", "--seeds", "0",
                           "--repository", "example/project", plan=absent,
                           LANE_CONFIGURATION=protocol.PROTOCOL)
    assert approved.returncode == 0, approved.stderr
    assert "authorizes the execution it describes" in approved.stderr

    named = _plan_file(tmp_path / "named")
    refused = _check_plan("--campaign", "--arms", "baseline", "--seeds", "0",
                          "--repository", "example/project", plan=named,
                          LANE_CONFIGURATION=protocol.PROTOCOL)
    assert refused.returncode == 1, refused.stderr
    assert "has no plugin" in refused.stderr, "the refusal is about the LANE, not a version"
    assert "authorizes nothing" in refused.stderr


def test_the_shell_gate_refuses_a_lane_whose_plugin_state_nobody_states(tmp_path):
    """An unknown plugin state is a refusal, never "no constraint".

    A lane this module cannot name has no `versions.plugin` to compare, and passing an empty
    statement would read as "nothing was asked" -- the same absent-versus-unreadable
    distinction the plan itself makes about a value nobody wrote. The gate refuses, and it
    refuses before the document's answer can be called an approval.
    """
    described = _plan_file(tmp_path)
    done = _check_plan("--campaign", "--arms", "baseline", "--seeds", "0",
                       "--repository", "example/project", plan=described,
                       LANE_CONFIGURATION="historical-host-but-typo")
    assert done.returncode == 2, done.stdout + done.stderr
    assert "plugin" in done.stderr, done.stderr
    assert "authorizes" not in done.stderr, done.stderr


CODEX = os.path.join(SCRIPTS, "launch", "codex_ab.sh")


def _unattested_matrix(tmp_path, runner="nobody_described_this:factory", agent="vibe",
                       configuration="historical-host"):
    """One row that DESCRIBES the lane and attests nothing: #153's exact case.

    `qualified: false, proof_strength: none` is a legal row -- a row claiming no proof owes no
    attestation -- and it is the ONE refusal a development run converts. A lane with no row at
    all is `no-qualification`, which no mode converts, so the fixture has to describe the lane
    to reach the difference this file is about.
    """
    row = {
        "lane": f"{agent}/{runner}/{configuration}", "agent": agent, "runner": runner,
        "configuration": configuration, "qualified": False, "proof_strength": "none",
        "conversations": 1, "campaign": False, "tracker": "test fixture",
        "note": "TEST FIXTURE: no proof, deliberately -- it exists to be exercised in "
                "development mode and refused as a campaign.",
        "versions": {}, "hooks": [], "effective": {}, "series_identity": {},
        "proof": {"tickets": [], "attests": [], "documents": [], "does_not_attest": [],
                  "tests": []},
        "command": "", "prerequisites": {},
    }
    path = tmp_path / "matrix.json"
    path.write_text(json.dumps({"schema": 1, "rows": [row]}), encoding="utf-8")
    return str(path)


def _routing(mode=None, matrix=None, **env_extra):
    """`_env.sh::te_check_routing` in a shell, exactly as a launcher calls it.

    `MODE` is the launcher's own switch and it is dropped from the caller's environment first,
    so "unset" means unset. No credential is set: the qualification refusal comes before the
    key demand, which is the point of the order.
    """
    env = {k: v for k, v in os.environ.items() if k != q.MATRIX_ENV}
    env.update(PYTHONPATH=os.pathsep.join([EXPERIMENTS, REPO]), PY=sys.executable, DRYRUN="0")
    env.pop("MODE", None)
    if mode:
        env["MODE"] = mode
    if matrix:
        env[q.MATRIX_ENV] = matrix
    env.update(env_extra)
    return subprocess.run(
        ["bash", "-c",
         'set -uo pipefail; . "$1/experiments/scripts/launch/_env.sh"; shift; '
         'te_check_routing "$@"', "_", REPO, "vibe"],
        capture_output=True, text=True, timeout=300, env=env)


def test_the_routing_preflight_asks_the_mode_the_launcher_runs(tmp_path):
    """#157: the preflight carries the launcher's mode, or development mode never starts.

    `te_check_routing` asked `--campaign` for every non-stub lane, so `MODE=development` --
    the way `experiments/README.md` documents exercising an unqualified combination -- was
    refused with the CAMPAIGN refusal on exactly the lane development mode exists to exercise,
    and `--development` never reached the driver. One list decides: the launcher's `MODE`
    block, which this preflight relays instead of answering for itself.
    """
    matrix = _unattested_matrix(tmp_path)
    development = _routing(mode="development", matrix=matrix,
                           RUNNER="nobody_described_this:factory")
    assert development.returncode == 0, development.stderr
    assert "!! [development]" in development.stderr
    assert "unqualified-lane" in development.stderr, \
        "the announcement carries the matrix's own reason"
    assert "development mode was selected explicitly" in development.stderr
    for mode in ("campaign", None):
        refused = _routing(mode=mode, matrix=matrix, RUNNER="nobody_described_this:factory")
        assert refused.returncode == 2, (mode, refused.stderr)
        assert "unqualified-lane" in refused.stderr, (mode, refused.stderr)
        assert "[development]" not in refused.stderr, (mode, refused.stderr)
    synthetic = _routing(mode="development", RUNNER="stub")
    assert synthetic.returncode == 0, synthetic.stderr
    assert "SYNTHETIC" in synthetic.stderr
    assert "[development]" not in synthetic.stderr, "the stub is not a lane in either mode"


def test_a_development_preflight_never_repairs_an_undeclared_lane():
    """`--development` converts three refusals, and a lane nobody described is not one of them."""
    undeclared = _routing(mode="development", RUNNER="nobody_described_this:factory")
    assert undeclared.returncode == 2, undeclared.stderr
    assert "no-qualification" in undeclared.stderr


def _codex_ab(tmp_path, **overrides):
    """`codex_ab.sh` up to its first cell: a DRYRUN on the stub, over ONE cell of scope.

    Every value the three-mode gate reads is stated here, so a test that moves one of them is
    about that one: the mode, the plan document, and the cell set whose scope the gate is
    asked with. The matrix is dropped rather than inherited, as everywhere in this file.
    """
    tasks = tmp_path / "tasks.json"
    tasks.write_text(json.dumps([{"instance_id": "task-1", "problem_statement": "do it",
                                  "repo": "tokeneconomizer"}]), encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if k != q.MATRIX_ENV}
    env.update(DRYRUN="1", RUNNER="stub", ARMS="baseline", SEEDS="0", DOMAIN="swebench",
               REPOS="example/project", TASKS_FILE=str(tasks),
               TOKENECONOMIZER_RESULTS=str(tmp_path / "results"),
               TOKENECONOMIZER_ENV_FILE=str(tmp_path / "absent.env"))
    env.pop("CAMPAIGN_PLAN", None)
    env.pop("MODE", None)
    env.update(overrides)
    return subprocess.run(["bash", CODEX], capture_output=True, text=True, timeout=300, env=env)


def test_the_codex_launcher_refuses_a_mode_that_is_not_a_launch_mode(tmp_path):
    """Two modes, no third: an unknown MODE is a launch error here too, not a quiet campaign."""
    done = _codex_ab(tmp_path, MODE="nonsense")
    assert done.returncode == 2, done.stdout + done.stderr
    assert "is not a launch mode (campaign|development)" in done.stderr


def test_the_codex_launcher_announces_a_development_run_and_consults_no_plan(tmp_path):
    """`MODE=development` is the announced mode here as on the other lanes, never a silent no-op."""
    development = _codex_ab(tmp_path, MODE="development")
    assert development.returncode == 0, development.stdout + development.stderr
    assert "!! [development]" in development.stderr
    assert "campaign plan is NOT consulted" in development.stderr
    campaign = _codex_ab(tmp_path)
    assert campaign.returncode == 0, campaign.stdout + campaign.stderr
    assert "NOT consulted" not in campaign.stderr, "the default mode is a campaign"


def test_the_codex_launcher_asks_the_plan_with_the_cells_it_is_about(tmp_path):
    """The default `campaign` asks the gate BEFORE a cell, with this lane's own cell set."""
    done = _codex_ab(tmp_path)
    assert done.returncode == 0, done.stdout + done.stderr
    assert "authorizes nothing" in done.stderr, "the campaign plan was never asked"
    assert "  baseline\texample/project\t0" in done.stdout, "the dry run still lists its cells"
    # A plan of one pilot and a lane naming a second repository: the gate names the offender,
    # which it can only do if it is asked with the cells this launcher would run.
    plan = _plan_file(tmp_path)
    scoped = _codex_ab(tmp_path, CAMPAIGN_PLAN=plan, REPOS="example/project other/project")
    assert scoped.returncode == 0, scoped.stdout + scoped.stderr
    assert "other/project" in scoped.stderr
    assert "is not the plan's pilot repository" in scoped.stderr


def test_the_launch_mode_is_decided_once_for_every_launcher():
    """A gate asked one mode while the cells ran the other would be the second answer.

    The mode is answered in ONE case arm, in `_env.sh`, and the plan gate's mode, the
    qualification relay's mode and the driver's `--development` all come out of that arm -- so
    the pair cannot drift apart without this test failing, and a launcher that ran development
    cells under a campaign gate cannot be written by moving one line.

    The three copies this replaces (`main_sweep.sh`, `codex_ab.sh`, and the relay inside
    `te_check_routing`) were three answers waiting to differ, which is what #157 forbids.
    """
    launch = os.path.join(SCRIPTS, "launch")
    source = open(os.path.join(launch, "_env.sh"), encoding="utf-8").read()
    assert source.count('case "${MODE:-campaign}" in') == 1, \
        "the mode is read in exactly one place"
    assert "te_mode_arg" in source and "te_launch_mode" in source
    # No launcher decides it a second time.
    for name in ("main_sweep.sh", "codex_ab.sh"):
        text = open(os.path.join(launch, name), encoding="utf-8").read()
        assert "te_launch_mode" in text, name
        assert 'case "$MODE" in' not in text, name
        assert "te_campaign_plan_gate" in text, name
        assert "te_check_campaign_plan --report-only" not in text, name


def test_the_shared_mode_block_answers_the_launchers_own_variables():
    """Sourced for real, not grepped: the one block produces what the launchers read back."""
    env = os.path.join(SCRIPTS, "launch", "_env.sh")
    probe = ("set -uo pipefail; source {env}; te_launch_mode; "
             "printf 'campaign:[%s][%s][%s]' \"$QUAL_MODE\" \"$PLAN_MODE\" \"${{DEVELOPMENT_ARGS[*]}}\"; "
             "MODE=development; te_launch_mode; "
             "printf ' development:[%s][%s][%s]' \"$QUAL_MODE\" \"$PLAN_MODE\" \"${{DEVELOPMENT_ARGS[*]}}\"; "
             "MODE=nonsense; ( te_launch_mode ) 2>/dev/null; printf ' refused:%s' \"$?\"")
    done = subprocess.run(["bash", "-c", probe.format(env=env)], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    assert done.stdout == ("campaign:[--campaign][--campaign][]"
                          " development:[--development][--development][--development]"
                          " refused:2"), done.stdout


def test_the_driver_gate_is_named_for_what_it_does_in_both_modes():
    """`require` cannot be the name of a function that returns None to PERMIT.

    `gate_qualified_lane` refuses as a campaign (`SystemExit`) and permits as a development
    run (`None`, announced) -- both outcomes are what a gate does. The old name claimed the
    first outcome while implementing both.
    """
    driver = _driver()
    assert hasattr(driver, "gate_qualified_lane")
    assert not hasattr(driver, "require_qualified_lane"), \
        "the name that claims a requirement while permitting is back"


def test_the_lane_configuration_reads_the_protocol_as_a_name_not_a_flag():
    """A truthy string is not a protocol: the lane it files would be one nobody wrote."""
    driver = _driver()
    assert driver.lane_configuration() == protocol.HISTORICAL_CONFIGURATION
    assert driver.lane_configuration("") == protocol.HISTORICAL_CONFIGURATION
    assert driver.lane_configuration(protocol.PROTOCOL) == protocol.PROTOCOL
    with pytest.raises(protocol.ComparativeRefusal) as refused:
        driver.lane_configuration("historical-no-plugin-but-typo")
    assert refused.value.code == "unknown-protocol"
    assert "not a protocol this module states" in str(refused.value)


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
