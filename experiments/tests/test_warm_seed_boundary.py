"""The warm pair's seed must be the TREE THE PAIR FINGERPRINTED -- not the project's own
`src`/`src-init` (ticket #106, risk 2 of #107).

Web-Bench's evaluator hard-wires its seed: with no init task it copies
`<projectDir>/src-init` into every task's workspace, and the mere presence of `startTask`
in the config switches it to the CALIBRATION path, seeding from the solved `<projectDir>/src`
(`tools/evaluator/src/settings/bench.ts:134-146`). A mid-stream evaluation range (tasks
17-20) therefore needs BOTH controls at once: the range must not carry `startTask`, and the
seed directory itself must be the arm's snapshot copy.

The seam under test stages a private shadow project for the seeded run: a new directory
under the checkout's `projects/` whose entries are symlinks to the real project -- except
`tasks.jsonl` (filtered to the evaluated tasks, so the range is the whole stream and no
`startTask` is emitted), `package.json` (renamed so the evaluator resolves the shadow), and
`src-init` (a content copy of the arm's snapshot). The solved `src` is deliberately ABSENT,
so the reference solution is unreachable in a seeded run. Nothing duplicates the runner or
the grader: same evaluator, same Playwright suite, same tasks.

Everything here is offline: a synthetic Web-Bench checkout, a synthetic git snapshot.
"""

import json
import os
import shutil
import subprocess

import pytest

from te_bench.warm_stock import content_digest_map, fingerprint_tree
from te_harness import webbench as webbench_mod
from te_harness.webbench import (_content_map_digest, attest_staged_seed,
                                evaluator_seed_dir, stage_seed_project, task_range_cfg)

_EXPERIMENTS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load_module(name, path):
    import importlib.util
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


RE = _load_module("_run_experiment_mod", os.path.join(_EXPERIMENTS, "scripts",
                                                       "run_experiment.py"))


def _fake_webbench(tmp_path, trailing_newline=False):
    """A minimal Web-Bench checkout: one project, 20 tasks, a src-init and a (solved) src.

    `tasks.jsonl` is written WITHOUT a trailing newline by default, because that is the
    real dataset's shape: the evaluator reads it as `split('\\n')` + `JSON.parse` per
    element with no empty-line filter, so a trailing newline leaves a final '' and kills
    the run before the first attempt. `trailing_newline=True` builds the other shape."""
    repo = tmp_path / "web-bench"
    proj = repo / "projects" / "expressjs"
    (proj / "src-init").mkdir(parents=True)
    (proj / "src-init" / "app.js").write_text("initial app\n", encoding="utf-8")
    (proj / "src").mkdir()
    (proj / "src" / "app.js").write_text("SOLVED REFERENCE -- must never seed a run\n",
                                         encoding="utf-8")
    (proj / "test").mkdir()
    (proj / "test" / "task-17.spec.js").write_text("test('t17')\n", encoding="utf-8")
    (proj / "playwright.config.js").write_text("module.exports = {}\n", encoding="utf-8")
    pkg = {"name": "@web-bench/expressjs",
           "scripts": {"build": "tsc", "init": "node scripts/init.js"},
           "eval": {"screenshot": True}}
    (proj / "package.json").write_text(json.dumps(pkg), encoding="utf-8")
    tasks = [{"id": f"task-{i}", "date": "2025-05-12", "level": "easy",
              "description": f"task {i}"} for i in range(1, 21)]
    body = "\n".join(json.dumps(t) for t in tasks)
    if trailing_newline:
        body += "\n"
    (proj / "tasks.jsonl").write_text(body, encoding="utf-8")
    return str(repo), str(proj)


def _git_snapshot(tmp_path):
    """A starting tree with a committed file, an UNCOMMITTED edit and an UNTRACKED file --
    the three things a bare `git rev-parse HEAD` cannot see."""
    snap = tmp_path / "snapshot"
    snap.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=snap, check=True)
    (snap / "src").mkdir()
    (snap / "src" / "math.js").write_text("function mul(a, b) { return a * b }\n",
                                          encoding="utf-8")
    (snap / "package.json").write_text('{"name": "expressjs"}\n', encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=snap, check=True)
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "c1"],
                   cwd=snap, check=True)
    # uncommitted edit on a tracked file
    (snap / "src" / "math.js").write_text("function mul(a, b) { return a * b } // uncommitted\n",
                                          encoding="utf-8")
    # untracked file
    (snap / "src" / "extra.js").write_text("export const extra = 1\n", encoding="utf-8")
    return str(snap)


def _shadow_task_ids(shadow_dir):
    with open(os.path.join(shadow_dir, "tasks.jsonl"), encoding="utf-8") as fh:
        return [json.loads(l)["id"] for l in fh if l.strip()]


def _evaluator_read_tasks(path):
    """Read a tasks.jsonl EXACTLY as the evaluator's getInitProjectSetting does
    (tools/evaluator/dist/index.js): read the file, split on '\n', JSON.parse EVERY
    element -- there is no empty-line filter, so a trailing newline leaves a final ''
    and the parse dies with 'Unexpected end of JSON input' before the first attempt."""
    with open(path, encoding="utf-8") as fh:
        raw = fh.read()
    return [json.loads(line) for line in raw.split("\n")]


@pytest.mark.parametrize("trailing_newline", [False, True])
def test_staged_tasks_jsonl_survives_the_evaluators_own_parse_rule(
        tmp_path, trailing_newline):
    """Regression for the #106 pair's zero-attempt kill: the staged tasks.jsonl must be
    readable by the evaluator's own rule, and must reproduce the SOURCE file's
    trailing-newline convention exactly -- the real dataset ships without one, and a
    project that ships with one is copied faithfully rather than 'fixed'."""
    repo, proj = _fake_webbench(tmp_path, trailing_newline=trailing_newline)
    snap = _git_snapshot(tmp_path)
    want_ids = [f"task-{i}" for i in range(17, 21)]

    src_file = os.path.join(proj, "tasks.jsonl")
    with open(src_file, "rb") as fh:
        src_bytes = fh.read()
    all_tasks = [json.loads(l) for l in src_bytes.decode("utf-8").split("\n") if l]
    selected = [t for t in all_tasks if t["id"] in set(want_ids)]

    _shadow, shadow_dir = stage_seed_project(repo, "expressjs", snap, want_ids)
    staged_file = os.path.join(shadow_dir, "tasks.jsonl")
    with open(staged_file, "rb") as fh:
        staged_bytes = fh.read()

    # the evaluator's own rule over the staged file: with no trailing newline in the
    # source it must parse cleanly, exactly as the real file does
    if trailing_newline:
        # a source that itself ends with '\n' fails the rule on its final empty
        # element -- the staged copy must fail THE SAME WAY (faithful, not divergent)
        with pytest.raises(json.JSONDecodeError):
            _evaluator_read_tasks(src_file)
        with pytest.raises(json.JSONDecodeError):
            _evaluator_read_tasks(staged_file)
    else:
        parsed = _evaluator_read_tasks(staged_file)
        assert [t["id"] for t in parsed] == want_ids

    # the staged bytes reproduce the source's separator convention exactly
    expected = "\n".join(json.dumps(t) for t in selected)
    if src_bytes.endswith(b"\n"):
        expected += "\n"
    assert staged_bytes == expected.encode("utf-8")
    assert staged_bytes.endswith(b"\n") == src_bytes.endswith(b"\n")


# ---- the core control: the evaluator's seed for the target tasks IS the snapshot ----------

def test_evaluator_seed_for_target_tasks_equals_the_recorded_snapshot(tmp_path):
    repo, _proj = _fake_webbench(tmp_path)
    snap = _git_snapshot(tmp_path)
    want_ids = [f"task-{i}" for i in range(17, 21)]

    shadow, shadow_dir = stage_seed_project(repo, "expressjs", snap, want_ids)

    # the shadow carries exactly the evaluated tasks, in stream order
    assert _shadow_task_ids(shadow_dir) == want_ids

    # with the range equal to the (shadow) stream, the evaluator config carries no
    # startTask -- the calibration switch that would seed from the solved `src`
    full = _shadow_task_ids(shadow_dir)
    cfg = task_range_cfg(want_ids, full)
    assert cfg == {}, f"a seeded mid-stream range must not emit startTask, got {cfg}"

    # the seed directory the evaluator will read for these tasks (bench.ts rule)
    seed = evaluator_seed_dir(shadow_dir, cfg)
    assert os.path.basename(seed) == "src-init"

    # its contents equal the recorded snapshot -- uncommitted and untracked files included
    snap_map = content_digest_map(snap)
    seed_map = content_digest_map(seed)
    assert seed_map == snap_map
    assert "src/math.js" in seed_map and "src/extra.js" in seed_map
    assert b"uncommitted" in open(os.path.join(seed, "src", "math.js"), "rb").read()

    # the staged seed attests to the arm copy's content map -- the same working-file set,
    # the same contents -- and the offline seam records that identity as an artifact
    assert set(seed_map) == set(snap_map), "tracked + uncommitted + untracked all staged"
    att_path = os.path.join(str(tmp_path), "seed_attestation.json")
    att = attest_staged_seed(shadow_dir, cfg, snap, want_ids, att_path)
    assert att["content_maps_equal"] is True
    assert att["staged_content_map_sha256"] == att["expected_content_map_sha256"] == \
        _content_map_digest(snap_map)
    assert att["startTask"] is None and att["files_staged"] == len(snap_map)
    on_disk = json.load(open(att_path, encoding="utf-8"))
    assert on_disk["seed_fingerprint"] == fingerprint_tree(snap)
    assert on_disk["task_ids"] == want_ids
    # determinism, without a tautology: attesting twice records the same identity
    att2 = attest_staged_seed(shadow_dir, cfg, snap, want_ids, att_path)
    assert {k: v for k, v in att2.items() if k != "attested_at"} == \
        {k: v for k, v in att.items() if k != "attested_at"}


def test_the_solved_reference_src_is_unreachable_in_a_seeded_run(tmp_path):
    repo, proj = _fake_webbench(tmp_path)
    snap = _git_snapshot(tmp_path)
    shadow, shadow_dir = stage_seed_project(repo, "expressjs", snap, ["task-17"])
    assert not os.path.lexists(os.path.join(shadow_dir, "src")), \
        "the solved reference must not exist under the shadow project at all"
    # and the real project's own src/src-init are untouched
    assert open(os.path.join(proj, "src", "app.js"), encoding="utf-8").read().startswith(
        "SOLVED REFERENCE")
    assert open(os.path.join(proj, "src-init", "app.js"), encoding="utf-8").read() == \
        "initial app\n"
    # the grader and config are the SAME files, not copies
    assert os.path.islink(os.path.join(shadow_dir, "test"))
    assert os.path.realpath(os.path.join(shadow_dir, "test")) == \
        os.path.realpath(os.path.join(proj, "test"))
    pkg = json.load(open(os.path.join(shadow_dir, "package.json"), encoding="utf-8"))
    assert pkg["name"] == f"@web-bench/{shadow}"
    assert pkg["scripts"] == {"build": "tsc", "init": "node scripts/init.js"}


def test_stage_seed_project_refuses_an_unknown_task_id(tmp_path):
    repo, _proj = _fake_webbench(tmp_path)
    snap = _git_snapshot(tmp_path)
    with pytest.raises(SystemExit):
        stage_seed_project(repo, "expressjs", snap, ["task-17", "task-99"])


def test_stage_seed_project_refuses_to_overwrite_an_existing_shadow(tmp_path):
    repo, _proj = _fake_webbench(tmp_path)
    snap = _git_snapshot(tmp_path)
    shadow, shadow_dir = stage_seed_project(repo, "expressjs", snap, ["task-17"])
    with pytest.raises(SystemExit):
        stage_seed_project(repo, "expressjs", snap, ["task-17"], name=shadow)


# ---- evaluator_seed_dir mirrors the bench.ts rule ------------------------------------------

def test_evaluator_seed_dir_mirrors_the_bench_ts_rule(tmp_path):
    proj = str(tmp_path / "p")
    os.makedirs(os.path.join(proj, "src"))
    os.makedirs(os.path.join(proj, "src-init"))
    # no startTask -> src-init; startTask present -> the calibration path, src
    assert evaluator_seed_dir(proj, {}) == os.path.join(proj, "src-init")
    assert evaluator_seed_dir(proj, {"startTask": "task-17"}) == os.path.join(proj, "src")


# ---- the offline seed-attestation seam (blocks launch on any divergence) -------------------


def test_attest_staged_seed_records_the_actual_staged_seed_identity(tmp_path):
    """Green path: the staged shadow's src-init content map IS the arm copy's, the config
    carries no startTask, and the artifact records the staged seed's identity."""
    repo, _proj = _fake_webbench(tmp_path)
    snap = _git_snapshot(tmp_path)
    want_ids = [f"task-{i}" for i in range(17, 21)]
    shadow, shadow_dir = stage_seed_project(repo, "expressjs", snap, want_ids)
    cfg = task_range_cfg(want_ids, _shadow_task_ids(shadow_dir))

    att_path = os.path.join(str(tmp_path), "att", "seed_attestation.json")
    att = attest_staged_seed(shadow_dir, cfg, snap, want_ids, att_path)

    assert att["shadow_project"] == shadow
    assert att["staged_seed_dir"] == os.path.join(shadow_dir, "src-init")
    assert att["content_maps_equal"] is True
    assert att["staged_content_map_sha256"] == _content_map_digest(content_digest_map(snap))
    assert att["seed_fingerprint"] == fingerprint_tree(snap)
    assert att["task_ids"] == want_ids and att["startTask"] is None
    on_disk = json.load(open(att_path, encoding="utf-8"))
    assert on_disk == att, "the artifact records exactly what was attested"


def test_attest_staged_seed_blocks_a_seed_changed_after_staging(tmp_path):
    """Red path: the staged src-init no longer matches the arm copy (the seed changed
    after staging) -- the launch is blocked BEFORE the evaluator starts."""
    repo, _proj = _fake_webbench(tmp_path)
    snap = _git_snapshot(tmp_path)
    want_ids = ["task-17", "task-18"]
    _shadow, shadow_dir = stage_seed_project(repo, "expressjs", snap, want_ids)
    cfg = task_range_cfg(want_ids, _shadow_task_ids(shadow_dir))
    # the seed changes after staging (e.g. a late write to the arm tree)
    with open(os.path.join(snap, "src", "math.js"), "a", encoding="utf-8") as fh:
        fh.write("// late change\n")
    with pytest.raises(SystemExit, match="attestation FAILED"):
        attest_staged_seed(shadow_dir, cfg, snap, want_ids,
                           os.path.join(str(tmp_path), "att.json"))
    assert not os.path.exists(os.path.join(str(tmp_path), "att.json")), \
        "a failed attestation writes no artifact -- it fails closed"


def test_attest_staged_seed_blocks_a_starttask_config_and_a_present_src(tmp_path):
    """Red path: a config carrying startTask would seed from the solved src, and a
    shadow that still has one is refused -- both block the launch."""
    repo, _proj = _fake_webbench(tmp_path)
    snap = _git_snapshot(tmp_path)
    want_ids = ["task-17"]
    _shadow, shadow_dir = stage_seed_project(repo, "expressjs", snap, want_ids)
    with pytest.raises(SystemExit, match="startTask"):
        attest_staged_seed(shadow_dir, {"startTask": "task-17"}, snap, want_ids,
                           os.path.join(str(tmp_path), "att.json"))
    os.makedirs(os.path.join(shadow_dir, "src"))  # a solved reference sneaks back in
    with pytest.raises(SystemExit, match="src"):
        attest_staged_seed(shadow_dir, {}, snap, want_ids,
                           os.path.join(str(tmp_path), "att2.json"))


def test_attest_staged_seed_blocks_a_partial_staged_task_list(tmp_path):
    """Red path: the staged task list must be exactly this run's tasks; a partial stream
    would silently change what the evaluator runs."""
    repo, _proj = _fake_webbench(tmp_path)
    snap = _git_snapshot(tmp_path)
    _shadow, shadow_dir = stage_seed_project(repo, "expressjs", snap, ["task-17"])
    with pytest.raises(SystemExit, match="task list"):
        attest_staged_seed(shadow_dir, {}, snap, ["task-17", "task-18"],
                           os.path.join(str(tmp_path), "att.json"))


# ---- --task-range 17-20: precise selection, and no startTask once staged --------------------


def test_task_range_17_20_selects_precisely_those_ids(tmp_path):
    """The driver's --task-range 17-20 over a 20-task stream selects exactly task-17
    ..task-20, in stream order -- and refuses ids the stream does not have."""
    tasks_file = tmp_path / "tasks.json"
    tasks_file.write_text(json.dumps(
        [{"instance_id": f"task-{i}", "problem_statement": f"t{i}", "repo": "expressjs"}
         for i in range(1, 21)]), encoding="utf-8")

    selected = RE.load_tasks(str(tasks_file), "expressjs", 0, task_range="17-20")
    assert [t["instance_id"] for t in selected] == [f"task-{i}" for i in range(17, 21)]

    for bad in ("17-25", "0-4", "20-17", "x-y"):
        with pytest.raises(SystemExit):
            RE.load_tasks(str(tasks_file), "expressjs", 0, task_range=bad)


def test_task_range_avoids_starttask_only_because_the_shadow_makes_it_the_whole_stream(
        tmp_path):
    """The control pair: an UNSTAGED mid-stream range carries startTask (the evaluator's
    calibration switch, seeded from the solved src); the staged shadow's range IS its
    whole stream, so the config is empty and the seed stays src-init."""
    repo, _proj = _fake_webbench(tmp_path)
    snap = _git_snapshot(tmp_path)
    want_ids = [f"task-{i}" for i in range(17, 21)]
    full_stream = [f"task-{i}" for i in range(1, 21)]

    unstaged = task_range_cfg(want_ids, full_stream)
    assert unstaged == {"startTask": "task-17", "endTask": "task-20"}, \
        "without the shadow, a mid-stream range would emit startTask -> solved-src seed"
    assert evaluator_seed_dir("/p", unstaged).endswith("/src")

    _shadow, shadow_dir = stage_seed_project(repo, "expressjs", snap, want_ids)
    staged = task_range_cfg(want_ids, _shadow_task_ids(shadow_dir))
    assert staged == {}, "the staged range is the whole stream: no startTask, no slice"
    assert evaluator_seed_dir(shadow_dir, staged) == os.path.join(shadow_dir, "src-init")

    # a prefix range never needed startTask even unstaged (endTask slices from task 1)
    assert task_range_cfg(["task-1", "task-2"], full_stream) == {"endTask": "task-2"}


# ---- _EvalSession lifecycle: the shadow outlives the evaluator, and never leaks -----------


def _seeded_checkout(tmp_path):
    """A synthetic checkout that can host a real seeded _EvalSession launch: the fake
    Web-Bench tree plus the built-evaluator entry file the session checks for."""
    repo, _proj = _fake_webbench(tmp_path)
    entry_dir = os.path.join(repo, "apps", "eval", "dist")
    os.makedirs(entry_dir)
    with open(os.path.join(entry_dir, "index.js"), "w", encoding="utf-8") as fh:
        fh.write("// stub evaluator entry\n")
    snap = _git_snapshot(tmp_path)
    return repo, snap


class _StubHttpd:
    """Stands in for ThreadingHTTPServer: no socket, no server thread, nothing to leak."""

    def __init__(self, _addr, _handler):
        self.server_address = ("127.0.0.1", 0)

    def serve_forever(self, **_kw):
        return

    def shutdown(self):
        pass

    def server_close(self):
        pass


def _shadow_dirs(repo):
    return [d for d in os.listdir(os.path.join(repo, "projects"))
            if "__warmseed-" in d]


def test_close_removes_the_shadow_only_after_the_evaluator_process_exits(
        tmp_path, monkeypatch):
    """close() signals the evaluator process group FIRST and deletes the shadow project
    only once the process has exited: the evaluator and its Playwright/serve children
    still use the shadow directory until then, so removing it first would leave their
    final writes landing in a deleted tree."""
    repo, snap = _seeded_checkout(tmp_path)
    _shadow, shadow_dir = stage_seed_project(repo, "expressjs", snap,
                                             ["task-17", "task-18"])
    assert os.path.isdir(shadow_dir)

    events = []

    class _Proc:
        pid = 4242
        returncode = None

        def poll(self):
            return self.returncode

        def wait(self, timeout=None):
            events.append(("proc.wait", os.path.isdir(shadow_dir)))
            self.returncode = 0
            return 0

    proc = _Proc()
    monkeypatch.setattr(os, "getpgid", lambda pid: 4242)

    def fake_killpg(pgid, sig):
        # the moment the evaluator is signalled, the shadow must still be on disk
        events.append(("signal", sig, os.path.isdir(shadow_dir), proc.poll() is None))

    monkeypatch.setattr(os, "killpg", fake_killpg)
    real_rmtree = shutil.rmtree

    def fake_rmtree(path, **kw):
        events.append(("rmtree", path, os.path.isdir(path), proc.poll()))
        return real_rmtree(path, **kw)

    monkeypatch.setattr(shutil, "rmtree", fake_rmtree)

    sess = object.__new__(webbench_mod._EvalSession)
    sess.seed_shadow_dir = shadow_dir
    sess.httpd = _StubHttpd(None, None)
    sess.proc = proc
    sess._log_fh = open(os.devnull, "w", encoding="utf-8")
    sess.finished = False
    sess.close()

    signals = [e for e in events if e[0] == "signal"]
    rmtree = [e for e in events if e[0] == "rmtree"]
    assert signals, "the still-live evaluator must be signalled"
    assert all(e[3] for e in signals), "each signal fires while the process is alive"
    assert all(e[2] for e in signals), \
        "the shadow must still exist at the moment the process is signalled"
    assert len(rmtree) == 1 and rmtree[0][1] == shadow_dir and rmtree[0][2], \
        "close() removes exactly the shadow, while it still exists"
    assert rmtree[0][3] is not None, \
        "the shadow is removed only after the process has exited"
    assert events.index(rmtree[0]) > max(events.index(s) for s in signals), \
        "every signal precedes the shadow removal"
    assert not os.path.exists(shadow_dir)


def _inject_launch_failure(monkeypatch, failure):
    """Force a seeded launch to fail at one of the two points after staging: the
    attestation (SystemExit, as a divergent seed would) or the evaluator Popen."""
    if failure == "attestation":
        def boom(*_a, **_kw):
            raise SystemExit("webbench seed attestation FAILED, the evaluator was "
                             "NOT started: the staged seed diverges")
        monkeypatch.setattr(webbench_mod, "attest_staged_seed", boom)
        return SystemExit
    real_popen = subprocess.Popen

    def selective_boom(args, *a, **kw):
        if "--auto-run" in args:          # only the evaluator spawn fails
            raise OSError("cannot spawn the evaluator")
        return real_popen(args, *a, **kw)  # git and friends keep working

    monkeypatch.setattr(webbench_mod.subprocess, "Popen", selective_boom)
    return OSError


def _launch_seeded(repo, snap, session_dir):
    tasks = [{"instance_id": "task-17"}]
    return webbench_mod._EvalSession("expressjs", repo, session_dir, retry=2,
                                     tasks=tasks, node="node", reply_timeout=60,
                                     seed_tree=snap)


@pytest.mark.parametrize("failure", ["attestation", "launch"])
def test_a_failed_seeded_launch_removes_the_staged_shadow_and_reraises(
        tmp_path, monkeypatch, failure):
    """A seeded launch that fails after the shadow was staged must remove it -- no
    session exists, so no close() will ever run, and the next attempt with the same
    seed tree would hit 'the shadow project ... already exists' -- and re-raise the
    original exception unchanged, failing closed with the same diagnostic."""
    repo, snap = _seeded_checkout(tmp_path)
    monkeypatch.setattr(webbench_mod, "ThreadingHTTPServer", _StubHttpd)
    exc_type = _inject_launch_failure(monkeypatch, failure)
    with pytest.raises(exc_type) as exc:
        _launch_seeded(repo, snap, str(tmp_path / "session"))
    if failure == "attestation":
        assert "attestation FAILED" in str(exc.value)
    else:
        assert "cannot spawn the evaluator" in str(exc.value)
    assert _shadow_dirs(repo) == [], \
        "a failed launch must not leak the staged shadow on disk"


@pytest.mark.parametrize("failure", ["attestation", "launch"])
def test_a_failed_seeded_launch_keeps_the_shadow_under_te_keep_workspaces(
        tmp_path, monkeypatch, failure):
    """TE_KEEP_WORKSPACES=1 preserves a failed launch's shadow as evidence."""
    monkeypatch.setenv("TE_KEEP_WORKSPACES", "1")
    repo, snap = _seeded_checkout(tmp_path)
    monkeypatch.setattr(webbench_mod, "ThreadingHTTPServer", _StubHttpd)
    exc_type = _inject_launch_failure(monkeypatch, failure)
    with pytest.raises(exc_type):
        _launch_seeded(repo, snap, str(tmp_path / "session"))
    assert len(_shadow_dirs(repo)) == 1, \
        "TE_KEEP_WORKSPACES=1 keeps the failed launch's shadow on disk"
