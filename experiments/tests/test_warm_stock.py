"""The warm-stock mode's three public seams (ticket #106, risk 2 of #107).

Pre-agreed test seams:

  1. the `run_experiment.py` CLI: cold defaults versus the explicit warm mode
     (`--warm-stock`), driven as a real subprocess with the offline stub runner -- no
     agent, no dataset, no model call;
  2. the pair launch boundary: two isolated copies of one snapshot, fingerprinted before
     each arm, a divergent starting tree refused before launch, and a divergence found
     after execution marked invalid;
  3. the restored/frozen Code Memory arm: `after_tool` still injects, `after_task` never
     proposes or learns.

Everything here is offline: synthetic trees, the stub runner, canned proposer replies.
"""

import importlib.util
import json
import os
import subprocess
import sys

import pytest

from te_bench import warm_stock
from te_bench.arms import ARMS
from te_bench.facade import Economizer
from te_bench.warm_stock import (PairLaunchError, PROTOCOL, check_launch_boundary,
                                 fingerprint_tree, reconcile_pair)

from bench_series import MATH, SeriesRunner, code_memory_candidate

_REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DRIVER = os.path.join(_REPO, "scripts", "run_experiment.py")
PAIR = os.path.join(_REPO, "scripts", "warm_pair.py")


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


WP = _load("_warm_pair_mod", PAIR)


# ---- shared fixtures -----------------------------------------------------------------------

REPO = "expressjs"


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


def _driver(results_root, tasks_file, *extra, repo=REPO, env=None):
    """One real CLI invocation of run_experiment.py, offline via the stub runner."""
    cmd = [sys.executable, DRIVER, "--arm", "code-memory-only", "--agent", "claude",
           "--repo", repo, "--seed", "0", "--adapter", "webbench",
           "--tasks-file", tasks_file, "--results-root", str(results_root),
           "--runner", "stub", *extra]
    return subprocess.run(cmd, capture_output=True, text=True, timeout=180,
                          env=_isolated_env(env))


def _learn_cell(tmp_path, repo=REPO, tasks=4):
    """A learning-phase cell: four tasks of `code-memory-only`, one canned proposer reply
    admitting one real Code Memory (proofs built and verified by the product itself)."""
    reply = json.dumps({"extractors": [], "facts": [code_memory_candidate("task-1/0.0")]})
    cell = tmp_path / "learn" / "code-memory-only" / f"{repo}_s0"
    runner = SeriesRunner(tmp_path / "learn", [reply])
    config = ARMS["code-memory-only"].cfg()
    config.code_memory.novelty = False  # spec #274: pin the pre-novelty learning behavior
    econ = Economizer(config, agent="claude", repo=repo,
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
            lines += [json.loads(l) for l in fh if l.strip()]
    return lines


# ---- seam 1: the CLI, cold defaults versus explicit warm mode -------------------------------

def test_cold_defaults_are_unchanged_without_the_warm_flag(tmp_path):
    """No warm flag (with or without --fresh): the historical path -- same arm subdir,
    no protocol field anywhere, learning state written as always."""
    tasks_file = _tasks_file(tmp_path)
    for extra in ([], ["--fresh"]):
        root = tmp_path / ("cold" + ("-fresh" if extra else ""))
        done = _driver(root, tasks_file, *extra)
        assert done.returncode == 0, done.stderr
        cell = os.path.join(str(root), "code-memory-only", f"{REPO}_s0")
        assert os.path.isdir(cell), "the cold cell keeps the arm's own subdir"
        assert not os.path.isdir(os.path.join(str(root), "code-memory-only--warm-stock-v1"))
        rows = _rows(cell)
        assert rows and all("protocol" not in r for r in rows)
        assert all("protocol" not in s for s in _stream_lines(cell))
        assert os.path.isfile(_stock_file(cell)), "the cold path still saves its state"
        assert "warm-stock" not in done.stdout


def test_warm_mode_restores_the_stock_freezes_and_marks_the_protocol(tmp_path):
    """`--warm-stock` is the explicit opt-in: the validated snapshot is copied under the
    measurement cell's own series key, results land under `<arm>--warm-stock/`, every row
    and stream line carries the protocol identity, and the Code Memory row says frozen."""
    learn_cell, econ, _runner = _learn_cell(tmp_path)
    assert len(econ.code_memory.code_memory.facts) == 1, "the learning phase admitted one entry"
    source_bytes = open(_stock_file(learn_cell), "rb").read()

    root = tmp_path / "warm"
    done = _driver(root, _tasks_file(tmp_path), "--warm-stock", learn_cell)
    assert done.returncode == 0, done.stderr
    assert PROTOCOL in done.stdout

    cell = os.path.join(str(root), "code-memory-only--warm-stock-v1", f"{REPO}_s0")
    assert os.path.isdir(cell), "warm results are isolated from the cold arm subdir"
    assert not os.path.isdir(os.path.join(str(root), "code-memory-only"))

    # the stock was RESTORED, not shared: a copy under this cell's own key, byte-identical
    assert open(_stock_file(cell), "rb").read() == source_bytes
    assert open(_stock_file(learn_cell), "rb").read() == source_bytes, "source untouched"
    manifest = json.load(open(os.path.join(cell, warm_stock.MANIFEST_NAME),
                              encoding="utf-8"))
    assert manifest["protocol"] == PROTOCOL and manifest["diagnosis"]["facts"] == 1

    for row in _rows(cell):
        assert row["protocol"] == PROTOCOL
    for line in _stream_lines(cell):
        assert line["protocol"] == PROTOCOL
        assert line["code_memory"]["frozen"] is True
        assert line["code_memory"]["proposer_calls"] == 0
        assert line["code_memory"]["facts"] == 1, "the restored stock, measured as it is"


def test_warm_mode_refuses_the_cold_reset_flag(tmp_path):
    """`--warm-stock` + `--fresh` is a contradiction of protocols, refused before launch."""
    learn_cell, _econ, _runner = _learn_cell(tmp_path)
    done = _driver(tmp_path / "both", _tasks_file(tmp_path),
                   "--warm-stock", learn_cell, "--fresh")
    assert done.returncode != 0
    assert "--fresh" in done.stderr
    assert not list((tmp_path / "both").rglob("row.json")) if (tmp_path / "both").exists() else True


def test_a_zero_stock_stops_the_measurement_with_a_diagnosis(tmp_path):
    """An empty stock is a result to publish, not to pad: the run stops before any task."""
    empty = tmp_path / "empty-cell"
    os.makedirs(os.path.join(str(empty), "code_memory_state"))
    with open(os.path.join(str(empty), "code_memory_state", "stock.json"), "w") as fh:
        json.dump({"repo": f"{REPO}--deadbeef", "facts": {}}, fh)
    root = tmp_path / "zero"
    done = _driver(root, _tasks_file(tmp_path), "--warm-stock", str(empty))
    assert done.returncode != 0
    assert "zero Code Memory" in done.stderr
    assert not list(root.rglob("row.json")), "no task ran"


def test_an_unrelated_stock_stops_the_measurement_with_a_diagnosis(tmp_path):
    """A stock belonging to another repository's series is unrelated: refused, not run."""
    other = tmp_path / "other-cell"
    os.makedirs(os.path.join(str(other), "code_memory_state"))
    with open(os.path.join(str(other), "code_memory_state", "stock.json"), "w") as fh:
        json.dump({"repo": "zustand--deadbeef", "facts": {
            "f1": {"spec": {"id": "f1", "claim": "x", "proof": [{"path": "a.js"}]},
                   "life": {}}}}, fh)
    root = tmp_path / "unrelated"
    done = _driver(root, _tasks_file(tmp_path), "--warm-stock", str(other))
    assert done.returncode != 0
    assert "unrelated" in done.stderr
    assert not list(root.rglob("row.json"))


# ---- the standalone --warm-stock path re-verifies contracts on the resolved tree -------------


def test_evaluation_root_prefers_the_seed_tree_over_everything_else():
    """`--seed-tree` IS the tree the agent sees, so it wins when given."""
    root, reason = warm_stock._evaluation_root("/tmp/seed", repo=REPO, adapter="webbench",
                                               environ={"TOKENECONOMIZER_WEBBENCH_PROJECTS": "/x"})
    assert root == "/tmp/seed" and "--seed-tree" in reason


def test_evaluation_root_falls_back_to_the_webbench_projects_src_init(tmp_path):
    """Without --seed-tree, the Web-Bench evaluator seeds from the project's own
    `src-init` under TOKENECONOMIZER_WEBBENCH_PROJECTS (the adapter/harness convention)."""
    projects = tmp_path / "projects"
    (projects / REPO / "src-init").mkdir(parents=True)
    root, reason = warm_stock._evaluation_root(
        None, repo=f"some-org/{REPO}", adapter="webbench",
        environ={"TOKENECONOMIZER_WEBBENCH_PROJECTS": str(projects)})
    assert root == os.path.join(str(projects), REPO, "src-init")
    assert "src-init" in reason


def test_evaluation_root_is_none_with_a_reason_when_no_tree_is_knowable():
    """No --seed-tree: another adapter's seed is not resolvable here, and neither is a
    Web-Bench one without the projects root or without the project's src-init."""
    root, reason = warm_stock._evaluation_root(None, repo=REPO, adapter="swebench", environ={})
    assert root is None and reason
    root, reason = warm_stock._evaluation_root(None, repo=REPO, adapter="webbench", environ={})
    assert root is None and "TOKENECONOMIZER_WEBBENCH_PROJECTS" in reason
    root, reason = warm_stock._evaluation_root(
        None, repo=REPO, adapter="webbench",
        environ={"TOKENECONOMIZER_WEBBENCH_PROJECTS": "/nonexistent-checkout"})
    assert root is None and "src-init" in reason


def test_warm_stock_reverification_stops_the_run_on_a_seed_tree_the_contracts_reject(tmp_path):
    """Red path: the stock's contracts do not verify against the --seed-tree this run is
    given, so the run stops with the diagnosis before any task (and before any runner)."""
    learn_cell, _econ, _runner = _learn_cell(tmp_path)
    wrong_seed = tmp_path / "wrong-seed"
    (wrong_seed / "src").mkdir(parents=True)
    (wrong_seed / "src" / "math.js").write_text(
        "export function mul(a, b) { return a - b; }\n", encoding="utf-8")

    root = tmp_path / "warm-wrong-seed"
    done = _driver(root, _tasks_file(tmp_path), "--warm-stock", learn_cell,
                   "--seed-tree", str(wrong_seed))
    assert done.returncode != 0
    assert "contracts verify against" in done.stderr
    assert not list(root.rglob("row.json")), "no task ran"


def test_warm_stock_reverification_passes_and_is_printed_when_the_seed_tree_verifies(tmp_path):
    """Green path: the stock's contract verifies against the --seed-tree, the run goes on,
    and the driver prints the manifest's contracts_valid_on_root."""
    learn_cell, _econ, _runner = _learn_cell(tmp_path)
    snap = _snapshot(tmp_path)          # holds MATH: the learned contract verifies against it

    root = tmp_path / "warm-ok-seed"
    done = _driver(root, _tasks_file(tmp_path), "--warm-stock", learn_cell,
                   "--seed-tree", str(snap))
    assert done.returncode == 0, done.stderr
    assert "contracts_valid_on_root=1" in done.stdout

    cell = os.path.join(str(root), "code-memory-only--warm-stock-v1", f"{REPO}_s0")
    manifest = json.load(open(os.path.join(cell, warm_stock.MANIFEST_NAME), encoding="utf-8"))
    assert manifest["diagnosis"]["contracts_valid_on_root"] == 1


def test_warm_stock_reverifies_on_the_projects_src_init_when_no_seed_tree_is_given(tmp_path):
    """The fallback tree at driver level: no --seed-tree, but TOKENECONOMIZER_WEBBENCH_PROJECTS
    resolves a checkout whose expressjs/src-init holds the learned contract's file."""
    learn_cell, _econ, _runner = _learn_cell(tmp_path)
    projects = tmp_path / "projects"
    src_init = projects / REPO / "src-init"
    (src_init / "src").mkdir(parents=True)
    (src_init / "src" / "math.js").write_text(MATH, encoding="utf-8")

    env = dict(os.environ)
    env["TOKENECONOMIZER_WEBBENCH_PROJECTS"] = str(projects)
    root = tmp_path / "warm-src-init"
    done = _driver(root, _tasks_file(tmp_path), "--warm-stock", learn_cell, env=env)
    assert done.returncode == 0, done.stderr
    assert "contracts_valid_on_root=1" in done.stdout


def test_warm_stock_announces_instead_of_skipping_when_no_tree_is_knowable(tmp_path):
    """Unknown root: the structure/provenance/series gate still runs and the run proceeds,
    but the missing re-verification is announced on stdout, not silent."""
    learn_cell, _econ, _runner = _learn_cell(tmp_path)
    env = dict(os.environ)
    env.pop("TOKENECONOMIZER_WEBBENCH_PROJECTS", None)

    root = tmp_path / "warm-unknown-root"
    done = _driver(root, _tasks_file(tmp_path), "--warm-stock", learn_cell, env=env)
    assert done.returncode == 0, done.stderr
    assert "contracts not re-verified on a tree:" in done.stdout
    assert "contracts_valid_on_root=None" in done.stdout

    cell = os.path.join(str(root), "code-memory-only--warm-stock-v1", f"{REPO}_s0")
    manifest = json.load(open(os.path.join(cell, warm_stock.MANIFEST_NAME), encoding="utf-8"))
    assert manifest["diagnosis"]["contracts_valid_on_root"] is None


# ---- seam 2: the pair launch boundary --------------------------------------------------------

def _snapshot(tmp_path):
    """A starting tree the learned stock's contract actually verifies against."""
    snap = tmp_path / "snapshot"
    (snap / "src").mkdir(parents=True)
    (snap / "src" / "math.js").write_text(MATH, encoding="utf-8")
    (snap / "package.json").write_text('{"name": "expressjs"}\n', encoding="utf-8")
    return snap


def test_fingerprint_covers_uncommitted_and_untracked_files_not_just_the_sha(tmp_path):
    """In a git tree the fingerprint moves on an uncommitted edit AND on an untracked
    file -- the two things `git rev-parse HEAD` alone would miss."""
    repo = tmp_path / "git-tree"
    repo.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    (repo / "a.js").write_text("v1\n", encoding="utf-8")
    subprocess.run(["git", "add", "a.js"], cwd=repo, check=True)
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "c1"],
                   cwd=repo, check=True)
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True,
                          text=True, check=True).stdout.strip()

    fp_committed = fingerprint_tree(str(repo))
    assert fingerprint_tree(str(repo)) == fp_committed, "deterministic"

    (repo / "a.js").write_text("v2 uncommitted\n", encoding="utf-8")
    fp_dirty = fingerprint_tree(str(repo))
    (repo / "new-untracked.js").write_text("untracked\n", encoding="utf-8")
    fp_untracked = fingerprint_tree(str(repo))

    assert fp_dirty != fp_committed, "an uncommitted edit must move the fingerprint"
    assert fp_untracked != fp_dirty, "an untracked file must move the fingerprint"
    assert subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True,
                          text=True).stdout.strip() == head, "the git SHA did not move at all"

    plain = tmp_path / "plain-tree"
    plain.mkdir()
    (plain / "a.js").write_text("v1\n", encoding="utf-8")
    fp1 = fingerprint_tree(str(plain))
    (plain / "a.js").write_text("v2\n", encoding="utf-8")
    assert fingerprint_tree(str(plain)) != fp1, "a plain (non-git) tree is content-hashed too"


def test_the_pair_launches_both_arms_from_identical_attested_trees(tmp_path):
    """Green path of the boundary: one snapshot, two isolated copies, fingerprints recorded
    before each arm, both arms launched through the real CLI, pair valid."""
    learn_cell, _econ, _runner = _learn_cell(tmp_path)
    snap = _snapshot(tmp_path)
    pair_root = tmp_path / "pair"
    cmd = [sys.executable, PAIR, "--snapshot", str(snap), "--stock", learn_cell,
           "--repo", REPO, "--seed", "0", "--adapter", "webbench", "--agent", "claude",
           "--runner", "stub", "--tasks-file", _tasks_file(tmp_path, n=2),
           "--limit", "2", "--order", "AB", "--results-root", str(pair_root)]
    done = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    assert done.returncode == 0, done.stderr

    manifest = json.load(open(pair_root / "pair_manifest.json", encoding="utf-8"))
    assert manifest["protocol"] == PROTOCOL
    assert manifest["pair_valid"] is True and manifest["problems"] == []
    assert [a["label"] for a in manifest["arms"]] == ["A", "B"]
    assert manifest["arms"][0]["arm"] == "baseline"
    assert manifest["arms"][1]["arm"] == "code-memory-only"
    fps = {a["label"]: a["fingerprint"] for a in manifest["arms"]}
    assert fps["A"] == fps["B"] == manifest["snapshot"]["id"], "identical starting trees"
    assert all(a["launched"] for a in manifest["arms"])

    # each arm ran in its own isolated copy, results under its own root
    assert os.path.isdir(pair_root / "A" / "tree") and os.path.isdir(pair_root / "B" / "tree")
    # BOTH arms are isolated and identified: neither sits in a cold-named arm dir, and
    # every row of the pair carries the protocol identity.
    a_cell = pair_root / "A" / "results" / "baseline--warm-stock-v1" / f"{REPO}_s0"
    b_cell = pair_root / "B" / "results" / "code-memory-only--warm-stock-v1" / f"{REPO}_s0"
    assert os.path.isdir(str(a_cell)) and os.path.isdir(str(b_cell))
    assert not os.path.isdir(pair_root / "A" / "results" / "baseline")
    assert not os.path.isdir(pair_root / "B" / "results" / "code-memory-only")
    assert all(r["protocol"] == PROTOCOL for r in _rows(str(a_cell)))
    assert all(r["protocol"] == PROTOCOL for r in _rows(str(b_cell)))
    # the stream lines of BOTH arms carry the protocol identity too (baseline A included)
    assert all(s["protocol"] == PROTOCOL for s in _stream_lines(str(a_cell)))
    assert all(s["protocol"] == PROTOCOL for s in _stream_lines(str(b_cell)))
    # the fingerprinted arm copy is what the runner was told to seed from
    for entry in manifest["arms"]:
        assert entry["seed_tree"] == entry["copy"]
        assert os.path.isdir(entry["seed_tree"])


def test_a_divergent_starting_tree_is_refused_before_launch_and_marked_invalid(tmp_path):
    """Red path of the boundary: the snapshot changes after arm A's copy was made, so arm
    B's copy no longer matches the recorded snapshot identity -- the pair refuses to launch
    B, and the post-run reconciliation marks the pair invalid, traces kept."""
    learn_cell, _econ, _runner = _learn_cell(tmp_path)
    snap = _snapshot(tmp_path)
    pair_root = tmp_path / "pair"

    def mutate_snapshot(label, manifest):
        if label == "A":
            (snap / "late-arriving.js").write_text("changed between arms\n", encoding="utf-8")

    args = _pair_args(snap, learn_cell, pair_root)
    with pytest.raises(PairLaunchError, match="divergent"):
        WP.run_pair(args, between_arms=mutate_snapshot)

    manifest = json.load(open(pair_root / "pair_manifest.json", encoding="utf-8"))
    launched = {a["label"]: a["launched"] for a in manifest["arms"]}
    assert launched == {"A": True, "B": False}, "B was refused BEFORE its launch"
    assert not os.path.isdir(pair_root / "B" / "results"), "no arm-B run happened"

    manifest = reconcile_pair(manifest)
    assert manifest["pair_valid"] is False
    assert any("post-run mismatch" in p for p in manifest["problems"])


def test_reconcile_pair_accepts_identical_and_rejects_divergent_fingerprints():
    """The post-run rule in isolation: equal recorded fingerprints -> valid, any
    divergence -> invalid with the reason recorded."""
    base = {"protocol": PROTOCOL, "arms": [], "pair_valid": None, "problems": []}
    same = dict(base, arms=[{"label": "A", "fingerprint": "aa"},
                            {"label": "B", "fingerprint": "aa"}])
    assert reconcile_pair(same)["pair_valid"] is True
    divergent = dict(base, arms=[{"label": "A", "fingerprint": "aa"},
                                 {"label": "B", "fingerprint": "bb"}])
    out = reconcile_pair(divergent)
    assert out["pair_valid"] is False and any("post-run mismatch" in p for p in out["problems"])


def test_check_launch_boundary_refuses_a_mismatched_copy():
    with pytest.raises(PairLaunchError, match="divergent"):
        check_launch_boundary("expected", "actual", label="A", snapshot_id="snap")
    assert check_launch_boundary("expected", "expected", label="A",
                                 snapshot_id="snap") is None


def _pair_args(snap, stock, pair_root, order="AB"):
    import argparse
    return argparse.Namespace(
        snapshot=str(snap), stock=str(stock), repo=REPO, seed=0, adapter="webbench",
        agent="claude", model="agent", runner="stub",
        tasks_file=_tasks_file(snap.parent, n=2), workload="", limit=2, max_turns=80,
        order=order, results_root=str(pair_root), task_range="")


# ---- seam 3: the restored/frozen Code Memory arm ----------------------------------------------

def _warm_econ(tmp_path, learn_cell, frozen, replies):
    """A measurement-phase Economizer over the restored stock: fresh=False, frozen as asked."""
    warm_cell = tmp_path / "warm-cell"
    warm_stock.restore_stock_snapshot(learn_cell, str(warm_cell), REPO)
    runner = SeriesRunner(tmp_path / "warm", replies)
    config = ARMS["code-memory-only"].cfg()
    # Novelty off (spec #274): this test pins the pre-novelty warm-stock behavior -- an
    # unfrozen restored stage ticks the proposer on the cadence boundary. Under the novelty
    # default the restored history suppresses the identical reread and no tick fires.
    config.code_memory.novelty = False
    econ = Economizer(config, agent="claude", repo=REPO,
                      results_root=str(warm_cell), fresh=False, runner=runner,
                      frozen_code_memory=frozen)
    return econ, runner, str(warm_cell)


def _measure(econ, runner, tmp_path, first=5, tasks=6):
    rows = []
    for i in range(first, first + tasks):
        task = {"instance_id": f"task-{i}", "_index": i - 1, "repo": REPO}
        kwargs = econ.run_kwargs(task)
        run_dir = str(tmp_path / "warm" / "runs" / task["instance_id"])
        row, saved = runner.run_task(task, arm="code-memory-only", injected="",
                                     exclude_tools=[], run_dir_path=run_dir, **kwargs)
        srow = {"resolved": row.get("resolved"), "instance": task["instance_id"]}
        paid, reason = econ.after_task(task, row, saved, srow)
        rows.append({"paid": paid, "reason": reason, "srow": srow})
    return rows


def test_frozen_warm_stage_delivers_but_never_proposes_or_learns(tmp_path):
    """The measurement phase: the restored stock is delivered after a naming tool call
    (after_tool still injects), while after_task makes no proposer call, learns nothing
    and saves nothing -- the stock file is byte-identical afterwards."""
    learn_cell, econ, _ = _learn_cell(tmp_path)
    assert len(econ.code_memory.code_memory.facts) == 1

    econ, runner, warm_cell = _warm_econ(
        tmp_path, learn_cell, frozen=True,
        replies=[json.dumps({"extractors": [], "facts": []})])
    stock = _stock_file(warm_cell)
    before = open(stock, "rb").read()

    rows = _measure(econ, runner, tmp_path)

    assert len(runner.calls) == 0, "the frozen stage never calls the proposer"
    assert all(r["paid"] == 0 and r["reason"] == "code-memory-frozen" for r in rows)
    assert all(r["srow"]["code_memory"]["frozen"] is True for r in rows)
    assert all(r["srow"]["code_memory"]["facts"] == 1 for r in rows), "no learning"
    assert open(stock, "rb").read() == before, "the frozen stage never saves"
    # delivery is NOT frozen: every task's read of src/math.js was answered with the card
    assert all(blocks and "mul() multiplies" in blocks[0]
               for _tid, _tree, _inj, blocks in runner.tasks), "after_tool still injects"


def test_the_same_restored_stage_without_the_freeze_still_learns(tmp_path):
    """Control for the freeze: the identical restored stock with frozen=False proposes
    again on the cadence -- so the frozen test above measures the freeze, not the restore."""
    learn_cell, _econ, _runner = _learn_cell(tmp_path)
    econ, runner, _warm_cell = _warm_econ(
        tmp_path, learn_cell, frozen=False,
        replies=[json.dumps({"extractors": [], "facts": []})])
    rows = _measure(econ, runner, tmp_path)
    assert len(runner.calls) >= 1, "an unfrozen restored stage ticks the proposer again"
    assert not any(r["srow"]["code_memory"].get("frozen") for r in rows)


# ---- warm --restart ordering and the zero optimizer preflight -------------------------------


def test_warm_restart_archives_the_old_cell_before_restoring_the_stock(tmp_path):
    """`--restart` + `--warm-stock` archives the existing warm cell BEFORE the snapshot is
    restored into the fresh one: the archive holds the previous run's rows, the new cell
    holds the restore manifest and protocol-tagged rows. A reversed order would move the
    just-restored stock aside with the old trials and measure an empty cell."""
    import glob

    learn_cell, _econ, _runner = _learn_cell(tmp_path)
    tasks_file = _tasks_file(tmp_path)
    root = tmp_path / "warm-restart"

    done = _driver(root, tasks_file, "--warm-stock", learn_cell)
    assert done.returncode == 0, done.stderr
    cell = os.path.join(str(root), "code-memory-only--warm-stock-v1", f"{REPO}_s0")
    first_rows = _rows(cell)
    assert first_rows and all(r["protocol"] == PROTOCOL for r in first_rows)

    done = _driver(root, tasks_file, "--warm-stock", learn_cell, "--restart")
    assert done.returncode == 0, done.stderr
    assert "[restart]" in done.stdout

    archives = glob.glob(os.path.join(str(root), "_restarts", "*",
                                       "code-memory-only--warm-stock-v1", f"{REPO}_s0"))
    assert len(archives) == 1, "the previous warm cell was archived exactly once"
    assert len(_rows(archives[0])) == len(first_rows), \
        "the archive holds the FIRST run's rows, outside the new trajectory"

    # the restore happened AFTER the archive: the fresh cell has its own manifest and
    # fresh protocol-tagged rows (with the order reversed, the manifest would have been
    # archived away and this cell would be empty)
    assert os.path.isfile(os.path.join(cell, warm_stock.MANIFEST_NAME))
    new_rows = _rows(cell)
    assert new_rows and all(r["protocol"] == PROTOCOL for r in new_rows)


def _probe_runner_module(tmp_path):
    """A `module:factory` runner that records TE_OPTIMIZER_PREFLIGHT at build time --
    the moment the driver has already decided it -- and otherwise behaves as the stub."""
    probe_dir = tmp_path / "probe_mod"
    probe_dir.mkdir(exist_ok=True)
    (probe_dir / "probe_runner.py").write_text(
        "import os\n"
        "def factory(agent=None):\n"
        "    with open(os.environ['PREFLIGHT_PROBE'], 'w', encoding='utf-8') as fh:\n"
        "        fh.write(os.environ.get('TE_OPTIMIZER_PREFLIGHT', '<unset>'))\n"
        "    import run_experiment\n"
        "    return run_experiment.StubRunner(agent or 'claude')\n",
        encoding="utf-8")
    return str(probe_dir)


def _driver_with_env(results_root, tasks_file, probe_file, probe_dir, *extra):
    env = _isolated_env()
    env["PREFLIGHT_PROBE"] = probe_file
    env["PYTHONPATH"] = probe_dir + os.pathsep + env.get("PYTHONPATH", "")
    # Patch the qualification seam only inside this offline probe subprocess. Production
    # must refuse unknown factories rather than keeping a bypass for this test runner.
    bootstrap = ("import sys; from unittest.mock import patch; "
                 f"sys.path.insert(0, {os.path.dirname(DRIVER)!r}); "
                 "import run_experiment as driver; "
                 "guard = patch.object(driver, 'gate_qualified_lane'); "
                 "guard.start(); driver.main()")
    cmd = [sys.executable, "-c", bootstrap, "--arm", "code-memory-only", "--agent", "claude",
           "--repo", REPO, "--seed", "0", "--adapter", "webbench",
           "--tasks-file", tasks_file, "--results-root", str(results_root),
           "--runner", "probe_runner:factory",
           # A probe runner is an unqualified lane, and since #157 a CAMPAIGN also needs the
           # pre-execution plan to authorize it. This probe is about the optimizer preflight,
           # not about a campaign, so it declares itself a development run -- and its rows are
           # marked as such.
           "--development", *extra]
    return subprocess.run(cmd, capture_output=True, text=True, timeout=180, env=env)


def test_warm_mode_pays_zero_optimizer_preflight_and_the_cold_arm_keeps_its_own(tmp_path):
    """TE_OPTIMIZER_PREFLIGHT is "0" exactly in the warm measurement -- the frozen stage
    resolves no proposer and makes no call, so not even a paid endpoint preflight may run
    for it -- while the historical cold code-memory-only arm keeps "1". Red/green: the probe
    reads the variable at runner-build time, inside the real CLI process."""
    learn_cell, _econ, _runner = _learn_cell(tmp_path)
    tasks_file = _tasks_file(tmp_path)
    probe_dir = _probe_runner_module(tmp_path)

    warm_probe = str(tmp_path / "warm_probe.txt")
    done = _driver_with_env(tmp_path / "warm", tasks_file, warm_probe, probe_dir,
                            "--warm-stock", learn_cell)
    assert done.returncode == 0, done.stderr
    assert open(warm_probe, encoding="utf-8").read() == "0", \
        "the warm measurement must not even pay the optimizer preflight"

    cold_probe = str(tmp_path / "cold_probe.txt")
    done = _driver_with_env(tmp_path / "cold", tasks_file, cold_probe, probe_dir, "--fresh")
    assert done.returncode == 0, done.stderr
    assert open(cold_probe, encoding="utf-8").read() == "1", \
        "the historical cold path keeps its preflight behaviour, unchanged"
