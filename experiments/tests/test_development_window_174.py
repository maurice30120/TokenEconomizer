"""The frozen development window #174 froze before any paid call (#174, "Décisions de test").

Four things are pinned here, and none of them needs Docker, a model or a clock:

* **the window** is `pydata/xarray` positions 12 to 21 of the TE manifest, in that order, and it
  is FROZEN: the same ten ids in another order, or a substituted id, are refused BY NAME, and a
  tasks file that would run a different order is refused before the driver is handed it;
* **the two series** are the ticket's two paired arms with their own cells, their own state and
  an EMPTY stock on the Code Memory side -- nothing restored, nothing shared;
* **the preflight** reads the state a resume would read and writes nothing there, which is the
  property `four_arm_qualification.main`'s #184 note now guarantees and which this window
  therefore relies on instead of keeping a second state root;
* **the plan is a development run**: the `--development` flag on every command, the
  `<arm>--development` directory, and `qualification=development` in the plan itself -- so no
  report can read these rows as a qualification.
"""
import json
import os
import sys

import pytest

_EXPERIMENTS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_SCRIPTS = os.path.join(_EXPERIMENTS, "scripts")
for _path in (_SCRIPTS, _EXPERIMENTS):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import aggregate                                                     # noqa: E402
import run_experiment                                                # noqa: E402
from te_harness import development_window as window                  # noqa: E402
from te_harness import four_arm_qualification as campaign            # noqa: E402


# ---- the window, and the two ways it can stop being one ------------------------------------
def test_the_frozen_window_is_the_ten_xarray_positions_in_order():
    """The ids #174 lists, taken from the manifest at positions 12 to 21 -- not recomputed, and
    not sorted: a later task has to sit after an earlier one for a mention to be 'later'."""
    assert window.WINDOW == (
        "pydata__xarray-6798", "pydata__xarray-6804", "pydata__xarray-6823",
        "pydata__xarray-6857", "pydata__xarray-6882", "pydata__xarray-6889",
        "pydata__xarray-6938", "pydata__xarray-6971", "pydata__xarray-6992",
        "pydata__xarray-6999")
    assert len(window.WINDOW) == len(set(window.WINDOW)) == 10
    # the manifest still says exactly that, in the window's own order
    assert window.window_tasks(window.MANIFEST) == window.WINDOW
    assert (window.REPO, window.FIRST, window.LAST, window.SEED) == ("pydata/xarray", 12, 21, 0)
    assert window.frozen().order == list(window.WINDOW)


def test_a_substituted_task_is_refused_by_name():
    """A window that has lost one of its tasks is not a smaller window: the tenth id is what the
    report will call 'the last task of the series', so it is refused by position and by name."""
    swapped = list(window.WINDOW)
    swapped[3] = "pydata__xarray-7001"
    with pytest.raises(window.WindowDrift) as refused:
        window.require_frozen(swapped)
    reason = str(refused.value)
    assert "substituted" in reason and "position 15" in reason
    assert "pydata__xarray-7001" in reason and "pydata__xarray-6857" in reason
    # a shorter list is refused too, and says what the window holds
    with pytest.raises(window.WindowDrift, match="10"):
        window.require_frozen(window.WINDOW[:9])


def test_a_reordered_window_is_refused_by_name():
    """The same ten ids in another order is the OTHER mistake: nothing was lost and the series
    reads differently, so the refusal says 'reordered' and names both ids."""
    reordered = list(window.WINDOW)
    reordered[0], reordered[1] = reordered[1], reordered[0]
    with pytest.raises(window.WindowDrift) as refused:
        window.require_frozen(reordered)
    reason = str(refused.value)
    assert "reordered" in reason and "position 12" in reason
    assert "pydata__xarray-6804" in reason and "pydata__xarray-6798" in reason


def test_a_tasks_file_that_would_run_another_order_is_refused(tmp_path):
    """The driver runs what its `--tasks-file` lists, so the freeze is only worth something if
    the FILE is checked: the ten ids are selected in file order and required to be the window's,
    and a file missing one of them is refused before anything is launched."""
    tasks = tmp_path / "tasks.json"
    tasks.write_text(json.dumps([{"instance_id": ident, "problem_statement": "fix"}
                                 for ident in window.WINDOW]))
    assert [task["instance_id"] for task in window.tasks_of(tasks)] == list(window.WINDOW)

    tasks.write_text(json.dumps([{"instance_id": ident} for ident in reversed(window.WINDOW)]))
    with pytest.raises(window.WindowDrift, match="reordered"):
        window.tasks_of(tasks)

    tasks.write_text(json.dumps([{"instance_id": ident} for ident in window.WINDOW[:-1]]))
    with pytest.raises(window.WindowDrift) as refused:
        window.tasks_of(tasks)
    assert "pydata__xarray-6999" in str(refused.value)


# ---- the two series ------------------------------------------------------------------------
def _tasks_file(tmp_path):
    path = tmp_path / "tasks.json"
    path.write_text(json.dumps([{"instance_id": ident, "problem_statement": "fix"}
                                for ident in window.WINDOW]))
    return path


def test_the_two_series_are_the_tickets_two_arms_with_an_empty_stock(tmp_path):
    """The paired series: baseline and Code Memory only, seed 0, on the historical no-plugin lane
    in `--development`, one conversation per task, no retry, and the cadence left alone (a forced
    first cycle would be a second cadence)."""
    planned = window.plan(_tasks_file(tmp_path), str(tmp_path / "results"))
    assert [series["arm"] for series in planned["series"]] == ["baseline", "knowledge-only"]
    assert planned["protocol"] == "historical-no-plugin"
    for series in planned["series"]:
        assert series["repo"] == "pydata/xarray" and series["seed"] == 0
        assert "--development" in series["command"]
        assert "--benchmark-protocol" in series["command"]
        assert series["command"][series["command"].index("--benchmark-protocol") + 1] \
            == "historical-no-plugin"
        assert "--seed" in series["command"] and series["command"][
            series["command"].index("--seed") + 1] == "0"
        # An EMPTY stock: nothing is restored, so what the window learns is its own reading.
        assert series["stock"] is None
        assert "--warm-stock" not in series["command"]
        assert "--seed-tree" not in series["command"]
    assert planned["cadence"] == {"forced_first_cycle": False, "conversations_per_task": 1,
                                  "retry": False}
    # no flag forces a cycle: the cadence is the arm's own
    assert not [flag for series in planned["series"] for flag in series["command"]
                if "propose" in flag or "cadence" in flag]


def test_the_two_series_states_are_isolated(tmp_path):
    """One cell per arm, so neither stock can be read by the other: different arm directories,
    different cell roots, different state files, and a stock written into one is invisible from
    the other."""
    planned = window.plan(_tasks_file(tmp_path), str(tmp_path / "results"))
    baseline, knowledge = planned["series"]
    assert baseline["cell_dir"] != knowledge["cell_dir"]
    assert baseline["state"] != knowledge["state"]
    assert not baseline["cell_dir"].startswith(knowledge["cell_dir"] + os.sep)
    assert not knowledge["cell_dir"].startswith(baseline["cell_dir"] + os.sep)
    # the arm directory is where the driver puts the cell, and it is the one the plan names
    assert knowledge["cell_dir"] == os.path.join(
        planned["results_root"], "knowledge-only--development", "xarray_s0")
    assert baseline["cell_dir"] == os.path.join(
        planned["results_root"], "baseline--development", "xarray_s0")
    # a stock in one cell is not a stock in the other
    os.makedirs(baseline["cell_dir"], exist_ok=True)
    with open(os.path.join(baseline["cell_dir"], "knowledge_state.json"), "w") as stream:
        stream.write("{}")
    assert os.path.isdir(baseline["cell_dir"])
    assert not os.path.exists(knowledge["cell_dir"])


# ---- the preflight, and the state it must not move ------------------------------------------
class _Probe:
    """A daemon that answers without pulling: `absent` names the images it does not hold."""

    def __init__(self, absent=()):
        self.absent = {str(ident) for ident in absent}
        self.asked = []

    def available(self):
        return "fake-daemon"

    def present(self, tag):
        self.asked.append(tag)
        return not any(ident in tag for ident in self.absent)


def _seeded(tmp_path, executed=1):
    """A window whose first cell already ran `executed` task(s): the state a resume would read."""
    tasks_file = _tasks_file(tmp_path)
    planned = window.plan(tasks_file, str(tmp_path / "results"))
    series = planned["series"][0]
    state = campaign.RunState(series["state"])
    for ident in planned["tasks"][:executed]:
        state.record(ident, "executed", resolved=True)
    state.document["task_order"] = list(planned["tasks"])
    state.save()
    return planned, series, state


def test_the_preflight_leaves_the_execution_state_intact(tmp_path):
    """#184's guarantee, relied on instead of worked around: the preflight reads the state a
    resume would read, asks the daemon about exactly the tasks that state leaves pending, and
    writes NOTHING under the state root -- so one state root is enough, and the tasks the series
    plans to run are still runnable afterwards."""
    planned, series, state = _seeded(tmp_path, executed=1)
    before = open(series["state"], "rb").read()
    state_files = sorted(os.path.join(root, name)
                         for root, _dirs, names in os.walk(planned["state_root"]) for name in names)

    probe = _Probe()
    answer = window.preflight(planned, probe=probe)

    assert answer["verdict"] == "admitted"
    assert answer["wrote"] == "nothing under state_root"
    assert open(series["state"], "rb").read() == before, "the state a resume reads is unchanged"
    assert sorted(os.path.join(root, name) for root, _dirs, names
                  in os.walk(planned["state_root"]) for name in names) == state_files
    # what it read, and what it asked about: the nine the state leaves pending, never the one
    # that already spent its conversation
    baseline = [cell for cell in answer["cells"] if cell["arm"] == "baseline"][0]
    assert baseline["recorded"] == 1 and baseline["pending"] == planned["tasks"][1:]
    assert len(probe.asked) == len(planned["tasks"][1:]) + len(planned["tasks"])
    # the state is still the state: the one executed task is still executed, the nine still run
    reread = campaign.RunState.load(series["state"])
    assert reread.pending(planned["tasks"]) == planned["tasks"][1:]
    window.require_state_kept({series["state"]: before}, answer)
    # the evidence is evidence, filed apart from the state it read
    assert os.path.isfile(os.path.join(planned["preflight_root"], "baseline.json"))
    assert not os.path.exists(os.path.join(planned["state_root"], "baseline.json"))
    assert planned["preflight_root"] != planned["state_root"]


def test_a_missing_image_is_named_and_still_moves_no_state(tmp_path):
    """The refusal direction keeps the same proof: an image the daemon does not hold is named on
    the preflight, the verdict says so, and the state behind it is untouched -- the tasks stay
    executable once the image is provisioned."""
    planned, series, _state = _seeded(tmp_path, executed=1)
    before = open(series["state"], "rb").read()
    answer = window.preflight(planned, probe=_Probe(absent={"xarray-6857"}))
    assert answer["verdict"] == "insufficient_evidence"
    missing = [cell for cell in answer["cells"] if cell["arm"] == "baseline"][0]["missing_images"]
    assert missing == ["pydata__xarray-6857"]
    assert open(series["state"], "rb").read() == before
    window.require_state_kept({series["state"]: before}, answer)


def test_a_preflight_that_moved_the_state_is_refused():
    """The check has teeth: handed a digest the file no longer matches, it refuses by name, so
    `require_state_kept` is a proof rather than a comment."""
    import tempfile
    with tempfile.TemporaryDirectory() as directory:
        path = os.path.join(directory, "state.json")
        with open(path, "w", encoding="utf-8") as stream:
            json.dump({"tasks": {}}, stream)
        before = {path: open(path, "rb").read()}
        with open(path, "w", encoding="utf-8") as stream:
            json.dump({"tasks": {"x": {"state": "executed"}}}, stream)
        with pytest.raises(window.WindowDrift, match="state-moved"):
            window.require_state_kept(before, {})
        os.unlink(path)
        with pytest.raises(window.WindowDrift, match="state-lost"):
            window.require_state_kept(before, {})


# ---- and the report says development, never qualification ----------------------------------
def test_the_plan_is_a_development_run_and_can_be_read_as_nothing_else(tmp_path):
    """The three spellings of #157's mark agree -- the driver's, the aggregator's and this
    plan's -- because a report that read one as a campaign row would publish a development cell
    under a qualified name."""
    assert window.DEVELOPMENT == run_experiment.DEVELOPMENT == aggregate.DEVELOPMENT
    planned = window.plan(_tasks_file(tmp_path), str(tmp_path / "results"))
    assert planned["qualification"] == "development"
    assert "not a Docker qualification" in planned["counts_as"]
    assert "not a campaign row" in planned["counts_as"]
    for series in planned["series"]:
        # the structural mark: an aggregator refuses to index these rows as a campaign cell
        assert aggregate.is_development_arm(series["arm_dir"])
        assert series["arm_dir"] == f"{series['arm']}--development"
        assert series["arm_dir"] in series["cell_dir"]
    # and nothing in the plan calls itself qualified
    document = json.dumps(planned)
    assert '"qualified"' not in document and '"qualification": "qualified"' not in document
    # the paid model is NOT chosen here: a development window pins nothing it was not given
    assert planned["model"] == "agent"


def test_the_window_keys_the_arm_the_driver_would_run(tmp_path):
    """`--arm` is the ticket's arm name, so the cell is the campaign's own key: the plan and
    `four_arm_qualification.cells` name the same cells, which is what makes their rows
    comparable to a campaign's if a later approval extends this window."""
    planned = window.plan(_tasks_file(tmp_path), str(tmp_path / "results"))
    cells = campaign.cells(campaign.frozen_selection() if hasattr(campaign, "frozen_selection")
                           else _MinimalSelection(planned), arms=["baseline", "knowledge-only"],
                           repos=["pydata/xarray"], seeds=[0])
    assert [cell.key for cell in cells] == [series["cell"] for series in planned["series"]]


class _MinimalSelection:
    """The little `cells()` reads: the arms, repos and seeds of a selection."""

    def __init__(self, planned):
        self.arms = tuple(series["arm"] for series in planned["series"])
        self.repos = ("pydata/xarray",)
        self.seeds = (0,)


def test_the_operator_command_publishes_the_launch_and_asks_the_daemon_only_when_asked(
        tmp_path, monkeypatch, capsys):
    """The window is a supported launch, not a paragraph: one command prints the two
    `run_experiment.py` invocations (with `--development` on both) and, only when asked, the free
    preflight -- whose daemon seam is replaced here, because a test may not depend on a machine's
    Docker."""
    asked = []

    def fake_preflight(selection, probe=None, instances=None):
        asked.append(list(instances))
        return campaign.Preflight([(instance, "tag") for instance in instances],
                                  [(instance, "tag") for instance in instances], [], docker="fake")

    monkeypatch.setattr(window, "image_preflight", fake_preflight)
    tasks = _tasks_file(tmp_path)
    assert window.main(["--tasks-file", str(tasks), "--results-root", str(tmp_path / "r")]) == 0
    printed = capsys.readouterr().out
    assert "development" in printed and "not a campaign row" in printed
    assert printed.count("run_experiment.py") == 2
    # one flag per command line, and one more in each `--development` arm directory it names
    assert printed.count("--development") == 4
    assert "preflight not asked for" in printed and asked == []

    assert window.main(["--tasks-file", str(tasks), "--results-root", str(tmp_path / "r"),
                        "--preflight"]) == 0
    printed = capsys.readouterr().out
    assert "preflight: admitted" in printed and "nothing under state_root" in printed
    assert asked == [list(window.WINDOW), list(window.WINDOW)]   # both cells, in window order
    assert os.path.isfile(os.path.join(str(tmp_path / "r"), "preflight", "baseline.json"))
