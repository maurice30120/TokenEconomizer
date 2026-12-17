"""The four-arm Docker lane's arms table, offline (#142, design D7/D8).

What a machine without Docker can still check: the arms come from the benchmark's ONE source
of truth (no second tuple, no second cadence), the native configuration of each arm is DERIVED
from that arm's own `EconomizerConfig` rather than restated, and the four host-side
double-learning sites are named. Everything that needs a daemon -- four real Series, the
configurations read back from the containers, the deliveries and the cost -- lives in
`experiments/docker/tests/test_arms.py` and runs through
`experiments/scripts/launch/docker_native_smoke.sh`.
"""
import os
import sys

import pytest

_TESTS = os.path.dirname(os.path.abspath(__file__))
_EXPERIMENTS = os.path.dirname(_TESTS)
_REPO = os.path.dirname(_EXPERIMENTS)
for _p in (_REPO, _EXPERIMENTS):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from te_harness.docker_native import arms as arms_mod  # noqa: E402
from te_bench import arms as table  # noqa: E402
from te_bench import mechanism_arms  # noqa: E402
from tokeneconomizer.config import CodeMemoryConfig, InjectionConfig  # noqa: E402


def _cfg(**kwargs):
    return table.cfg(**kwargs)


def test_the_arms_and_the_cadence_come_from_the_benchmark_s_one_source_of_truth():
    assert arms_mod.FOUR_ARMS is mechanism_arms.FOUR_ARMS
    assert arms_mod.LEARNING_ARMS is mechanism_arms.LEARNING_ARMS
    # Re-exported, never restated: there is no second cadence constant in this module.
    assert arms_mod.PROPOSE_EVERY is mechanism_arms.PROPOSE_EVERY
    assert arms_mod.PROPOSE_EVERY == 5


def test_the_native_configuration_is_derived_from_each_arm_s_own_config():
    for name in mechanism_arms.FOUR_ARMS:
        config = table.ARMS[name].cfg()
        derived = arms_mod.native_config(name)
        assert derived["code_memory"] is config.code_memory.enabled, name
        assert derived["microskills"] == ("distiller" if config.injection.paid else "off"), name
        assert derived["vibe_sidecall"] is arms_mod.has_proposer(config), name
    for name in mechanism_arms.LEARNING_ARMS:
        assert arms_mod.native_config(name)["microskills_propose_every"] == 5, name
    # The baseline has no proposer at all, so its configuration carries NO cadence: the
    # product default (3) is left alone, which is a value written by nobody (design D7).
    baseline = arms_mod.native_config("baseline")
    assert "microskills_propose_every" not in baseline, baseline
    assert baseline["microskills"] == "off" and baseline["code_memory"] is False, baseline
    assert baseline["vibe_sidecall"] is False, baseline


def test_the_cadence_is_read_not_copied(monkeypatch):
    """An arm at another cadence is derived at that cadence: the number lives in the table."""
    moved = {"probe": table.arm("manual4", lambda: _cfg(
        injection=InjectionConfig(enabled=True, propose_every=7),
        code_memory=CodeMemoryConfig(enabled=True, propose_every=7)))}
    monkeypatch.setattr(table, "ARMS", dict(table.ARMS, **moved))
    assert arms_mod.native_config("probe")["microskills_propose_every"] == 7


def test_an_arm_that_would_run_two_cadences_is_refused(monkeypatch):
    split = {"probe": table.arm("manual4", lambda: _cfg(
        injection=InjectionConfig(enabled=True, propose_every=5),
        code_memory=CodeMemoryConfig(enabled=True, propose_every=3)))}
    monkeypatch.setattr(table, "ARMS", dict(table.ARMS, **split))
    with pytest.raises(arms_mod.ArmsRefusal) as found:
        arms_mod.native_config("probe")
    assert found.value.code == "two-cadences", str(found.value)


def test_an_arm_the_table_does_not_define_is_refused():
    with pytest.raises(arms_mod.ArmsRefusal) as found:
        arms_mod.native_config("no-such-arm")
    assert found.value.code == "unknown-arm", str(found.value)


def test_every_arm_states_the_delivery_it_is_supposed_to_produce():
    assert set(arms_mod.DELIVERY) == set(mechanism_arms.FOUR_ARMS)
    assert arms_mod.DELIVERY["baseline"] == ()
    assert arms_mod.DELIVERY["inject-only"] == ("facts",)
    assert arms_mod.DELIVERY["code-memory-only"] == ("code_memory",)
    assert arms_mod.DELIVERY["code-memory-microskills"] == ("facts", "code_memory")


def test_the_four_double_learning_sites_are_named():
    """`benchmark.md` §3.4's four names, and nothing vaguer than them."""
    assert tuple(site["site"] for site in arms_mod.SITES) == (
        "facade.shared_proposer", "code_memory_stage.fold",
        "distiller.module_global_cadence", "vibe.host_invoke")
    for site in arms_mod.SITES:
        assert site["where"] and site["what"], site


def test_one_scenario_one_task_list_for_all_four_arms():
    assert arms_mod.SCENARIO == "read-and-check-the-alpha-module"
    assert len(arms_mod.TASKS) == 5
    assert len(set(arms_mod.TASKS)) == 5
    # The scripted provider of the scenario is one module, shipped in the checkout.
    script = os.path.join(_EXPERIMENTS, "docker", "scripts", "native_arms.py")
    assert os.path.isfile(script), script
    with open(script, encoding="utf-8") as stream:
        source = stream.read()
    assert "def respond(" in source, script


def test_the_four_arm_suite_stays_docker_only():
    assert os.path.isfile(os.path.join(_EXPERIMENTS, "docker", "tests", "test_arms.py"))
    import tomllib
    with open(os.path.join(_REPO, "pyproject.toml"), "rb") as stream:
        settings = tomllib.load(stream)
    joined = " ".join(settings["tool"]["pytest"]["ini_options"]["testpaths"])
    assert "docker" not in joined, joined


def test_the_report_names_cli_versions_only_when_the_records_attest_them():
    """A floating channel never turns an old record into per-run version evidence."""
    def rendered(records):
        return arms_mod.render({
            "scenario": {"workload": "w", "tasks": [], "script": "s"},
            "pins": {"base_image": "base", "vibe_channel": "latest", "python": "3.12",
                     "fingerprint": "abc"},
            "basis": {"provider": "scripted", "note": "offline"},
            "arms_order": [],
            "arms": {"a": {"records": records}},
        })

    current = rendered([{"cli": {"channel": "latest", "version": "vibe 3.2.4"}}])
    assert "CLI versions attested from the runs: `vibe 3.2.4`." in current
    historical = rendered([{}])
    assert "No per-run CLI version evidence is present in these records." in historical
    incomplete = rendered([{"cli": {"version": "vibe 3.2.4"}}, {}])
    assert "CLI version evidence is incomplete in these records." in incomplete
