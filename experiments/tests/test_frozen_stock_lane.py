"""The frozen stock on the historical no-plugin lane (ticket #183).

The frozen (warm) measurement phase of ticket #106 lived only on the warm-stock protocol:
`te_bench.comparative` refused every name but its own, and the driver refused `--warm-stock`
beside `--benchmark-protocol`. Together those two refusals made the frozen mode unreachable on
the one lane the tickets #125/#126 authorise, and the delivered card had to be obtained by
writing the state into the cell by hand -- which #124 excludes as a measurement path.

Two public seams, both already agreed by this harness's other tests:

1. the `run_experiment.py` CLI, driven as a real subprocess with the offline stub runner (no
   agent, no dataset, no model call) and, where a learning unit has to be attested, with a
   recording lane module;
2. the statements `te_bench.comparative` and `te_bench.warm_stock` make about a lane, a stock
   and its series.

Nothing here is a measurement: the stock is a two-task synthetic series, the trees are
directories under `tmp_path`.
"""
import json
import os
import subprocess
import sys

import pytest

from te_bench import comparative
from te_bench import warm_stock
from te_bench.arms import ARMS
from te_bench.facade import Economizer

from bench_series import SeriesRunner, code_memory_candidate

_EXPERIMENTS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DRIVER = os.path.join(_EXPERIMENTS, "scripts", "run_experiment.py")
PAIR = os.path.join(_EXPERIMENTS, "scripts", "warm_pair.py")

REPO = "expressjs"


def _snapshot(tmp_path):
    """A starting tree the learned stock's contract actually verifies against."""
    from bench_series import MATH

    snap = tmp_path / "snapshot"
    (snap / "src").mkdir(parents=True, exist_ok=True)
    (snap / "src" / "math.js").write_text(MATH, encoding="utf-8")
    (snap / "package.json").write_text('{"name": "expressjs"}\n', encoding="utf-8")
    return snap


# ---- fixtures ------------------------------------------------------------------------------

def _tasks_file(tmp_path, n=2):
    tasks = [{"instance_id": f"task-{i + 1}", "problem_statement": f"do task {i + 1}",
              "repo": REPO} for i in range(n)]
    path = tmp_path / "tasks.json"
    path.write_text(json.dumps(tasks), encoding="utf-8")
    return str(path)


def _isolated_env(overrides=None):
    """Keep the developer's env file and project checkout out of offline subprocesses."""
    env = dict(os.environ)
    env["TOKENECONOMIZER_ENV_FILE"] = os.devnull
    env.pop("TOKENECONOMIZER_WEBBENCH_PROJECTS", None)
    if overrides:
        env.update(overrides)
    return env


def _driver(results_root, tasks_file, *extra, env=None, runner="stub"):
    """One real CLI invocation of run_experiment.py, offline via the stub runner."""
    cmd = [sys.executable, DRIVER, "--arm", "code-memory-only", "--agent", "claude",
           "--repo", REPO, "--seed", "0", "--adapter", "webbench",
           "--tasks-file", tasks_file, "--results-root", str(results_root),
           "--runner", runner, *extra]
    return subprocess.run(cmd, capture_output=True, text=True, timeout=300,
                          env=_isolated_env(env))


def _learn_cell(tmp_path, repo=REPO, tasks=4):
    """A learning-phase cell: four tasks of `code-memory-only`, one canned proposer reply
    admitting one real Code Memory (proofs built and verified by the product itself)."""
    reply = json.dumps({"extractors": [], "facts": [code_memory_candidate("task-1/0.0")]})
    cell = tmp_path / "learn" / "code-memory-only" / f"{repo}_s0"
    runner = SeriesRunner(tmp_path / "learn", [reply])
    econ = Economizer(ARMS["code-memory-only"].cfg(), agent="claude", repo=repo,
                      results_root=str(cell), fresh=True, runner=runner)
    for i in range(tasks):
        task = {"instance_id": f"task-{i + 1}", "_index": i, "repo": repo}
        kwargs = econ.run_kwargs(task)
        run_dir = str(tmp_path / "learn" / "runs" / task["instance_id"])
        row, saved = runner.run_task(task, arm="code-memory-only", injected="",
                                     exclude_tools=[], run_dir_path=run_dir, **kwargs)
        srow = {"resolved": row.get("resolved"), "instance": task["instance_id"]}
        econ.after_task(task, row, saved, srow)
    return str(cell), econ, runner


def _stock_file(cell):
    state_dir = os.path.join(cell, "code_memory_state")
    found = [f for f in os.listdir(state_dir) if f.endswith(".json")]
    assert len(found) == 1
    return os.path.join(state_dir, found[0])


def _rows(cell):
    out = []
    for dirpath, _dirs, files in os.walk(cell):
        for f in files:
            if f == "row.json":
                with open(os.path.join(dirpath, f), encoding="utf-8") as fh:
                    out.append(json.load(fh))
    return out


def _stream_lines(cell):
    lines = []
    streams = os.path.join(cell, "_streams")
    for f in sorted(os.listdir(streams)):
        with open(os.path.join(streams, f), encoding="utf-8") as fh:
            lines += [json.loads(line) for line in fh if line.strip()]
    return lines


# ---- the launch: protocol, lane and frozen mode declared together ---------------------------

def test_the_historical_lane_launches_with_a_supplied_frozen_stock(tmp_path):
    """`--benchmark-protocol historical-no-plugin --warm-stock PATH` is the supported frozen
    launch: the stock is restored under the cell's own series key (never a shared path, never
    a hand-written file), and the run declares the protocol, the lane and the mode it applied
    -- on stdout, in the cell's manifest and on every row."""
    learn_cell, econ, _runner = _learn_cell(tmp_path)
    assert len(econ.code_memory.code_memory.facts) == 1, "the learning phase admitted one entry"
    before = open(_stock_file(learn_cell), "rb").read()

    root = tmp_path / "frozen"
    done = _driver(root, _tasks_file(tmp_path),
                   "--benchmark-protocol", comparative.PROTOCOL,
                   "--warm-stock", learn_cell)
    assert done.returncode == 0, done.stderr

    # The declaration: the protocol, the lane this launch files under, and the mode applied.
    assert f"protocol={comparative.PROTOCOL}" in done.stdout
    assert f"lane={comparative.PROTOCOL}" in done.stdout
    assert f"mode={comparative.FROZEN}" in done.stdout

    # A frozen cell is its own directory (`<arm>--<lane>`), so it can never be read as the
    # learning cell of the same arm -- and never shares that cell's stock.
    cell = os.path.join(str(root), f"code-memory-only--{comparative.PROTOCOL}", f"{REPO}_s0")
    assert os.path.isdir(cell), os.listdir(str(root))
    assert not os.path.isdir(os.path.join(str(root), "code-memory-only"))

    # The stock was RESTORED into this cell, not shared with the learning cell.
    assert open(_stock_file(cell), "rb").read() == before
    assert open(_stock_file(learn_cell), "rb").read() == before, "the source is untouched"
    manifest = json.load(open(os.path.join(cell, warm_stock.MANIFEST_NAME), encoding="utf-8"))
    assert manifest["protocol"] == comparative.PROTOCOL
    assert manifest["lane"] == comparative.PROTOCOL
    assert manifest["mode"] == comparative.FROZEN
    assert manifest["series"] != warm_stock.workspace_id(REPO, learn_cell)
    assert manifest["diagnosis"]["facts"] == 1

    # Every row and stream line states what produced it.
    rows = _rows(cell)
    assert rows and all(r["benchmark_protocol"] == comparative.PROTOCOL for r in rows)
    assert all(r["plugin"] == comparative.PLUGIN for r in rows)
    assert all(r["code_memory_frozen"] is True for r in rows)
    assert all(r["lane"] == comparative.PROTOCOL for r in rows)
    assert all(r["optimizer_tokens"] == 0 for r in rows), "the frozen stage charged nothing"
    assert all("protocol" not in r for r in rows), \
        "the warm-stock protocol's own row field is not borrowed by this lane"
    lines = _stream_lines(cell)
    assert lines and all(s["code_memory_frozen"] is True for s in lines)
    assert all(s["benchmark_protocol"] == comparative.PROTOCOL for s in lines)


# ---- the lane rule: a frozen stock is this lane's, and the lane is asked first -------------

def test_a_frozen_stock_is_the_comparative_lanes_only():
    """The mode is declared and refused by one function, so a lane that may not host a frozen
    stock is named rather than silently dressed in a mode it cannot apply."""
    assert comparative.frozen_fields(comparative.PROTOCOL) == {
        "code_memory_frozen": True, "lane": comparative.PROTOCOL}
    with pytest.raises(comparative.ComparativeRefusal) as refused:
        comparative.frozen_fields(comparative.HISTORICAL_CONFIGURATION)
    assert refused.value.code == "frozen-lane"
    assert comparative.HISTORICAL_CONFIGURATION in str(refused.value)
    assert comparative.PROTOCOL in str(refused.value)


def test_a_frozen_stock_on_a_lane_that_may_not_run_is_refused_naming_the_lane(tmp_path):
    """The historical lane is stated in the matrix and NOT qualified for this transport, so a
    frozen launch on it is refused naming the lane -- and refused BEFORE the stock is written:
    a lane no run may touch leaves no restored state in any cell."""
    learn_cell, _econ, _runner = _learn_cell(tmp_path)
    root = tmp_path / "refused"
    done = _driver(root, _tasks_file(tmp_path),
                   "--benchmark-protocol", comparative.PROTOCOL,
                   "--warm-stock", learn_cell,
                   runner="te_harness.webbench:make_runner")
    assert done.returncode != 0
    lane = f"claude/te_harness.webbench:make_runner/{comparative.PROTOCOL}"
    assert lane in (done.stderr + done.stdout), done.stderr
    assert "unqualified-lane" in (done.stderr + done.stdout)
    assert not list(root.rglob(warm_stock.MANIFEST_NAME)), \
        "a lane that may not run must not restore a stock into a cell"
    assert not list(root.rglob("row.json")), "no task ran"


# ---- the freeze itself: no propose, no learn, no save --------------------------------------

def _attesting_lane(tmp_path):
    """A lane module whose trace attests ONE finished conversation, folds a real read, and
    whose paid proposer records every call -- so a frozen run's silence is observable."""
    calls = tmp_path / "proposer-calls.txt"
    calls.write_text("", encoding="utf-8")
    trees = tmp_path / "lane-trees"
    trees.mkdir()
    source = (
        "import json, os, pathlib\n"
        "\n"
        "from bench_series import MATH, write_task_transcript\n"
        "\n"
        "class Fake:\n"
        "    # The historical harness's own guarantee, which `require_protocol` reads.\n"
        "    refuses_broken_relay = True\n"
        "\n"
        "    def __init__(self, agent=None): self.agent = agent or 'claude'\n"
        "\n"
        "    def optimizer_call(self, prompt, model='agent'):\n"
        "        with open(os.environ['PROPOSER_CALLS'], 'a', encoding='utf-8') as fh:\n"
        "            fh.write('call\\n')\n"
        "        return '{\"extractors\": [], \"facts\": []}', 7.0\n"
        "\n"
        "    def run_task(self, task, *, arm, injected, exclude_tools, run_dir_path,\n"
        "                 code_memory_after_tool=None, **kw):\n"
        "        checkout = pathlib.Path(os.environ['LANE_TREES']) / task['instance_id']\n"
        "        (checkout / 'src').mkdir(parents=True, exist_ok=True)\n"
        "        (checkout / 'src' / 'math.js').write_text(MATH, encoding='utf-8')\n"
        "        write_task_transcript(run_dir_path, checkout)\n"
        "        # One CLI invocation, one announced end: a learning unit on this protocol.\n"
        "        with open(os.path.join(str(run_dir_path), 'transcript.jsonl'), 'a',\n"
        "                  encoding='utf-8') as fh:\n"
        "            for event in ({'type': 'system', 'subtype': 'init', 'session_id': 'a'},\n"
        "                          {'type': 'result', 'subtype': 'success'}):\n"
        "                fh.write(chr(10) + json.dumps(event))\n"
        "        blocks = []\n"
        "        if code_memory_after_tool is not None:\n"
        "            blocks.append(code_memory_after_tool(\n"
        "                'Read', {'file_path': str(checkout / 'src' / 'math.js')}, MATH,\n"
        "                workspace=str(checkout), ok=True))\n"
        "        row = {'resolved': True, 'num_turns': 4, 'tokens_total': 100,\n"
        "               'input_tokens': 10, 'output_tokens': 10,\n"
        "               'cache_read_input_tokens': 0, 'cache_creation_input_tokens': 0,\n"
        "               'instance': task['instance_id'], 'code_memory_workspace': str(checkout),\n"
        "               'code_memory_after_tool_calls': len(blocks),\n"
        "               'code_memory_injected_chars': sum(len(b or '') for b in blocks)}\n"
        "        return row, str(run_dir_path)\n"
        "\n"
        "def make_runner(agent=None): return Fake(agent)\n"
    )
    path = tmp_path / "recording_lane.py"
    path.write_text(source, encoding="utf-8")
    return "recording_lane:make_runner", str(calls), str(trees)


def _lane_matrix(tmp_path, spec, configuration=comparative.PROTOCOL):
    """A qualification document attesting ONE lane, so the wiring can be exercised.

    Not a proof and never committed: the values say so. A qualified row is pinned (ADR-0006),
    so the fixture carries THIS checkout's pins -- the driver re-reads them, and a fixture that
    disagreed would be refused for parity.
    """
    from te_bench import qualification as q
    from te_harness.docker_native.pins import load_pins
    from te_harness.docker_native.series import versions_of

    versions = versions_of(load_pins(os.path.join(_EXPERIMENTS, "docker", "pins.json")))
    document = {"schema": q.SCHEMA, "rows": [{
        "lane": f"claude/{spec}/{configuration}", "agent": "claude", "runner": spec,
        "configuration": configuration,
        "qualified": True, "proof_strength": "session", "conversations": 1, "campaign": True,
        "tracker": "test fixture", "note": "TEST FIXTURE (ticket #183): the wiring only.",
        "versions": versions, "hooks": [],
        "effective": {"conversations_per_task": 1},
        "series_identity": {"fields": ["arm", "seed"]},
        "proof": {"tickets": [183], "attests": ["the frozen mode's wiring"],
                  "documents": [], "does_not_attest": ["anything measured"], "tests": []},
        "command": "python3 -m pytest experiments/tests/test_frozen_stock_lane.py",
        "prerequisites": {name: {"evidence": "test fixture"} for name in
                          ("docker", "volume", "hooks", "trace", "parity")}
        | {"plugin": {"absent": True, "evidence": "test fixture: no plugin on this lane"}},
    }]}
    path = tmp_path / "test-qualification.json"
    path.write_text(json.dumps(document), encoding="utf-8")
    return str(path)


def test_the_frozen_historical_run_never_proposes_learns_or_saves(tmp_path):
    """A task the trace attests as one finished conversation is a learning unit, so the fold
    WOULD tick the proposer and save the stock -- the freeze is what stops it. The counters
    stay at zero and the stock's fingerprint is identical before and after the run."""
    import hashlib

    learn_cell, econ, _runner = _learn_cell(tmp_path)
    assert len(econ.code_memory.code_memory.facts) == 1
    learned = json.load(open(_stock_file(learn_cell), encoding="utf-8"))
    spec, calls, trees = _attesting_lane(tmp_path)
    matrix = _lane_matrix(tmp_path, spec)

    root = tmp_path / "frozen-recording"
    env = {**_isolated_env(), "PROPOSER_CALLS": calls, "LANE_TREES": trees,
           "TE_QUALIFICATION": matrix,
           "PYTHONPATH": os.pathsep.join(
               p for p in (str(tmp_path), _EXPERIMENTS, os.path.join(_EXPERIMENTS, "tests"),
                           os.path.dirname(_EXPERIMENTS),
                           os.environ.get("PYTHONPATH", "")) if p)}
    done = _driver(root, _tasks_file(tmp_path, n=5),
                   "--benchmark-protocol", comparative.PROTOCOL,
                   "--warm-stock", learn_cell, "--limit", "5",
                   "--development",                 # a fixture lane is not a qualification
                   env=env, runner=spec)
    assert done.returncode == 0, done.stderr

    cell = os.path.join(str(root), f"code-memory-only--{comparative.PROTOCOL}--development",
                        f"{REPO}_s0")
    stock = _stock_file(cell)
    fingerprint = hashlib.sha256(open(stock, "rb").read()).hexdigest()
    manifest = json.load(open(os.path.join(cell, warm_stock.MANIFEST_NAME), encoding="utf-8"))
    assert fingerprint == manifest["source_sha256"], "the restored stock is the snapshot itself"

    # The cadence this run WOULD have ticked: the restored stock stands at `now`, and five
    # folds reach its next proposer call (`now - last_propose >= propose_every`). The control
    # for that number is `test_the_same_restored_stage_without_the_freeze_still_learns`.
    cadence = ARMS["code-memory-only"].cfg().code_memory.propose_every
    assert (learned["now"] - learned["last_propose"]) + 5 >= cadence, \
        "the run is long enough for an unfrozen stage to propose"

    assert open(calls, encoding="utf-8").read() == "", "the frozen stage never proposes"

    rows = _rows(cell)
    assert len(rows) == 5
    assert all(r["learned"] is True for r in rows), "these ARE learning units: the freeze stops them"
    assert all(r["optimizer_tokens"] == 0 for r in rows)
    assert all(r["code_memory_frozen"] is True for r in rows)
    for line in _stream_lines(cell):
        assert line["code_memory"]["frozen"] is True
        assert line["code_memory"]["proposer_calls"] == 0
        assert line["code_memory"]["proposer_tokens"] == round(learned["opt_tokens"], 3), \
            "the series' proposer counter did not move: nothing was proposed"
        assert line["code_memory"]["facts"] == 1, "the restored stock, unchanged"
    assert hashlib.sha256(open(stock, "rb").read()).hexdigest() == fingerprint, \
        "the frozen stage never saves"
    assert open(calls, encoding="utf-8").read() == ""


# ---- the series: one cell, one stock, and a stock of another series is refused -------------

def test_a_frozen_stock_of_another_series_is_refused_naming_both_series(tmp_path):
    """A stock learned for another series is unrelated to this stream: the launch stops with a
    diagnosis naming BOTH series, so a reader knows which stock was offered and which cell it
    was offered to -- never a restore into a cell it does not belong to."""
    other = tmp_path / "other-cell"
    os.makedirs(os.path.join(str(other), "code_memory_state"))
    with open(os.path.join(str(other), "code_memory_state", "stock.json"), "w") as fh:
        json.dump({"repo": "zustand--deadbeef", "facts": {
            "f1": {"spec": {"id": "f1", "claim": "x", "proof": [{"path": "a.js"}]},
                   "life": {}}}}, fh)

    root = tmp_path / "other-series"
    done = _driver(root, _tasks_file(tmp_path),
                   "--benchmark-protocol", comparative.PROTOCOL,
                   "--warm-stock", str(other))
    assert done.returncode != 0
    message = done.stderr + done.stdout
    assert "zustand--deadbeef" in message, message
    own = warm_stock.workspace_id(
        REPO, os.path.join(str(root), f"code-memory-only--{comparative.PROTOCOL}", f"{REPO}_s0"))
    assert own in message, message
    assert "unrelated" in message
    assert not list(root.rglob("row.json")), "no task ran"
    assert not list(root.rglob(warm_stock.MANIFEST_NAME)), "nothing was restored"


def test_a_pair_refuses_a_frozen_stock_on_a_lane_that_is_not_the_comparative_one(tmp_path):
    """The pair launcher states the lane too: a frozen pair named for another lane is refused
    naming that lane, before the snapshot is fingerprinted or any stock validated."""
    learn_cell, _econ, _runner = _learn_cell(tmp_path)
    done = subprocess.run(
        [sys.executable, PAIR, "--snapshot", str(_snapshot(tmp_path)), "--stock", learn_cell,
         "--repo", REPO, "--seed", "0", "--adapter", "webbench", "--agent", "claude",
         "--runner", "stub", "--tasks-file", _tasks_file(tmp_path), "--limit", "1",
         "--results-root", str(tmp_path / "pair"),
         "--benchmark-protocol", warm_stock.PROTOCOL],
        capture_output=True, text=True, timeout=300)
    assert done.returncode != 0
    assert warm_stock.PROTOCOL in (done.stderr + done.stdout)
    assert comparative.PROTOCOL in (done.stderr + done.stdout)
    assert not (tmp_path / "pair" / "pair_manifest.json").exists(), "nothing was launched"


def test_the_pair_launches_both_arms_on_the_historical_lane_with_a_frozen_stock(tmp_path):
    """The pair #125/#126 need: A (`baseline`) and B (`code-memory-only`) on the historical
    no-plugin lane, B on the supplied frozen stock, both from one attested snapshot. The
    manifest states the protocol, the lane and the mode the pair applied."""
    learn_cell, _econ, _runner = _learn_cell(tmp_path)
    pair_root = tmp_path / "pair"
    done = subprocess.run(
        [sys.executable, PAIR, "--snapshot", str(_snapshot(tmp_path)), "--stock", learn_cell,
         "--repo", REPO, "--seed", "0", "--adapter", "webbench", "--agent", "claude",
         "--runner", "stub", "--tasks-file", _tasks_file(tmp_path), "--limit", "2",
         "--order", "AB", "--results-root", str(pair_root),
         "--benchmark-protocol", comparative.PROTOCOL],
        capture_output=True, text=True, timeout=300)
    assert done.returncode == 0, done.stderr

    manifest = json.load(open(pair_root / "pair_manifest.json", encoding="utf-8"))
    assert manifest["protocol"] == comparative.PROTOCOL
    assert manifest["lane"] == comparative.PROTOCOL
    assert manifest["mode"] == comparative.FROZEN
    assert manifest["pair_valid"] is True
    assert all(entry["launched"] for entry in manifest["arms"])

    a_cell = pair_root / "A" / "results" / "baseline" / f"{REPO}_s0"
    b_cell = (pair_root / "B" / "results" / f"code-memory-only--{comparative.PROTOCOL}"
              / f"{REPO}_s0")
    assert os.path.isdir(str(a_cell)) and os.path.isdir(str(b_cell)), \
        os.listdir(str(pair_root / "B" / "results"))
    a_rows, b_rows = _rows(str(a_cell)), _rows(str(b_cell))
    assert a_rows and b_rows
    assert all(r["benchmark_protocol"] == comparative.PROTOCOL for r in a_rows + b_rows)
    # Both arms ran the protocol; only B carries the frozen mode, and only B has a stock.
    assert all("code_memory_frozen" not in r for r in a_rows)
    assert all(r["code_memory_frozen"] is True for r in b_rows)
    assert not list((pair_root / "A").rglob(warm_stock.MANIFEST_NAME))
    assert list((pair_root / "B").rglob(warm_stock.MANIFEST_NAME))
