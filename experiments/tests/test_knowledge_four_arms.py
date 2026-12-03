"""The four selectable arms of the Knowledge benchmark, and the ONE proposer they share.

Ticket #74 makes the comparison the historical protocol asks for: `baseline`, `inject-only`,
`knowledge-only` and `knowledge-microskills`, launched from the SAME launcher, differing in
nothing but which mechanism is switched on -- same tasks, order, agent, model, budgets and
seeds -- with tool pruning and the loop guard off. The three arms that learn tick at one
common cadence, which is the plugin's own `microskills_propose_every` knob set to the
historical five, and the combined arm proposes through the product's ONE `SharedProposer`
instead of paying two proposers.

What is pinned here, at the entry points the benchmark itself uses (the arm registry the
driver maps a name onto, and the launcher's planner):

  * the four arms exist, and differ ONLY in activation (plus the `manual4` mode label
    injection carries) -- an arm that also moved a budget would not be an ablation;
  * every learning arm ticks at the same cadence, from ONE constant, and that cadence is the
    historical five (the plugin's knob, still configurable; the deviation from the plugin's
    own default of 3 is recorded in experiments/README.md);
  * tool pruning and the loop guard are inert in all four, so `baseline` really is naive;
  * the launcher can select the four together, and refuses a Knowledge arm on the lane that
    cannot deliver it instead of planning cells that cannot run.
"""
import importlib.util
import os

import pytest

_REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


RX = _load("_run_experiment_four_arms", os.path.join(_REPO, "scripts", "run_experiment.py"))
SP = _load("_sweep_plan_four_arms", os.path.join(_REPO, "scripts", "sweep_plan.py"))

FOUR = ("baseline", "inject-only", "knowledge-only", "knowledge-microskills")
LEARNING = ("inject-only", "knowledge-only", "knowledge-microskills")


def _active(cfg):
    return {name for name in ("injection", "tooling", "spiral", "knowledge")
            if getattr(cfg, name).enabled}


# ---- criterion 1: four arms, one difference ---------------------------------------------
def test_the_four_arms_are_the_registrys_own_and_in_comparison_order():
    """The preset the launcher resolves is the registry's, not a copy of it: a name that does
    not resolve would plan a cell the driver refuses at `--arm`."""
    assert RX.FOUR_ARMS == FOUR
    assert RX.LEARNING_ARMS == LEARNING
    for name in FOUR:
        assert name in RX.ARMS, name


def test_the_four_arms_activate_exactly_what_their_names_say():
    active = {name: _active(RX.ARMS[name].cfg()) for name in FOUR}
    assert active == {"baseline": set(),
                      "inject-only": {"injection"},
                      "knowledge-only": {"knowledge"},
                      "knowledge-microskills": {"injection", "knowledge"}}


def test_the_four_arms_differ_only_in_activation():
    """Same tasks, order, agent, model, budgets and seeds is not a wish: it is the arms'
    CONFIG being equal everywhere the activation flags are not. A Knowledge arm that also
    retuned the Knowledge allowance, or a combined arm that moved injection's parameters,
    would measure two differences at once."""
    base = RX.ARMS["baseline"].cfg()
    inject = RX.ARMS["inject-only"].cfg()
    knowledge = RX.ARMS["knowledge-only"].cfg()
    combined = RX.ARMS["knowledge-microskills"].cfg()

    # the combined arm is `knowledge-only` plus `inject-only`, exactly
    assert combined.injection == inject.injection
    assert combined.knowledge == knowledge.knowledge
    # Knowledge's allowance is the plugin's native one, identical in both Knowledge arms
    assert (knowledge.knowledge.max_cards, knowledge.knowledge.max_tokens) == (4, 300)
    # no arm owns a harness environment overlay, so the agent/model/effort a caller passes
    # is the one every arm runs at
    assert all(RX.ARMS[name].env == {} for name in FOUR)
    assert all(RX.ARMS[name].scaffold is None for name in FOUR)
    # the mode label aggregates recover from the run-dir name is injection's, and only its
    assert {name: RX.ARMS[name].mode for name in FOUR} == {
        "baseline": "standalone", "inject-only": "manual4",
        "knowledge-only": "standalone", "knowledge-microskills": "manual4"}


def test_the_four_arms_leave_toolpruning_and_the_loop_guard_off():
    """A baseline that pruned tools or ran the guard would not be the historical naive cell,
    and the Knowledge arms would carry two mechanisms they do not name."""
    inert = (RX.ARMS["baseline"].cfg().tooling, RX.ARMS["baseline"].cfg().spiral)
    for name in FOUR:
        cfg = RX.ARMS[name].cfg()
        assert cfg.tooling == inert[0], name
        assert cfg.spiral == inert[1], name
        assert not cfg.tooling.enabled and not cfg.spiral.enabled, name


# ---- criterion 2: one cadence, the historical five --------------------------------------
def test_every_learning_arm_ticks_at_the_same_cadence():
    """The plugin has ONE proposer cadence (`microskills_propose_every`); the benchmark's
    arms must not tick at two. One constant, read by both settings dicts."""
    from te_bench import mechanism_arms as MA

    assert MA.PROPOSE_EVERY == 5, "the historical benchmark cadence"
    assert MA.INJECT["propose_every"] == MA.PROPOSE_EVERY
    assert MA.KNOWLEDGE["propose_every"] == MA.PROPOSE_EVERY
    for name in LEARNING:
        cfg = RX.ARMS[name].cfg()
        if cfg.injection.enabled:
            assert cfg.injection.propose_every == MA.PROPOSE_EVERY, name
        if cfg.knowledge.enabled:
            assert cfg.knowledge.propose_every == MA.PROPOSE_EVERY, name


def test_a_real_proposal_event_happens_on_the_cadences_task(tmp_path):
    """`propose_every` is only a number until a tick fires. The plugin's gate is
    `now - last_propose >= PROPOSE_EVERY`, and its first proposal therefore comes one task
    early. Driven through the SAME checkout's distiller rather than restated here, so an arm
    whose cadence never reached the proposer is caught."""
    from fixtures import write_claude_transcript
    from tokeneconomizer.microskills import distiller as _distiller

    calls = []

    def runner(prompt, model="agent"):
        calls.append(prompt)
        return '{"extractors": [], "facts": []}', 7.0

    before = _distiller.PROPOSE_EVERY
    _distiller.PROPOSE_EVERY = RX.ARMS["knowledge-only"].cfg().knowledge.propose_every
    try:
        d = _distiller.Distiller("pydata/xarray", runner=runner)
        for task in range(1, 11):
            run_dir = tmp_path / f"run{task}"
            run_dir.mkdir()
            transcript = str(run_dir / "transcript.jsonl")
            write_claude_transcript(transcript, [("bash", {"command": "pytest -q"}, "1 passed")])
            d.update(transcript, iid=f"task-{task}", resolved=True)
        # one tick per five tasks, the first one on the fourth (one early, as the plugin
        # documents): 4 and 9 of a ten-task stream
        assert len(calls) == 2, len(calls)
        assert (d.now, d.last_propose) == (10, 9)
    finally:
        _distiller.PROPOSE_EVERY = before


# ---- criterion 1 (launcher): the four are selectable, and refusals are early ------------
def test_the_launcher_resolves_the_four_arm_preset():
    assert SP.resolve_arms("webbench", ["four-arms"]) == list(FOUR)
    assert SP.resolve_arms("webbench", ["baseline"]) == ["baseline"]


def test_a_knowledge_arm_is_refused_on_the_lane_that_cannot_deliver_it():
    """`te_harness.swebench` delivers no hook, so planning a Knowledge cell there would
    enumerate runs the driver refuses -- or worse, rows with nothing injected."""
    with pytest.raises(SystemExit, match="knowledge-only"):
        SP.resolve_arms("swebench", ["knowledge-only"])
    with pytest.raises(SystemExit, match="four-arms"):
        SP.resolve_arms("swebench", ["four-arms"])
    # the lane that does deliver them plans all four
    assert SP.resolve_arms("webbench", list(FOUR)) == list(FOUR)
