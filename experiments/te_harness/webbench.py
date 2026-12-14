"""Web-Bench task executor for TokenEconomizer: real Claude Code, real Playwright grade.

Web-Bench inverts SWE-bench's control flow. Its own Node evaluator owns the task loop --
copy the previous task's workspace forward, collect the current file set, ask the agent for
files, write them back, run the project's init/build, screenshot, then grade with the
project's real Playwright suite (cumulatively: `init` + `task-1..task-N`). The
economizer's driver owns ITS loop: per-task injection prefix, tool mask, spiral params, one
``run_task`` call per task.

This runner joins the two loops at the evaluator's own HTTP agent seam, so neither side is
reimplemented here. Per project it starts

  * a serialized HTTP server speaking the evaluator's agent contract
    (POST -> ``{type, task, files, error}``; reply -> ``{files, inputTokens, outputTokens}``), and
  * ``@web-bench/eval`` restricted to that one project, pointed at that server,

and then ``run_task(task)`` blocks on a rendezvous: it takes the evaluator's request for
that task, runs Claude Code over the request's files in a scratch workspace, answers with
the files that changed, and waits for the evaluator's verdict line for that task before
returning the row. The agent therefore sees exactly the files Web-Bench shows any agent,
and ``resolved`` is Web-Bench's own graded verdict.

Two consequences of the benchmark's contract are worth stating plainly, because they shape
what the economizer's mechanisms can observe:

  * The agent gets files, not an installed project. Web-Bench's own reference agent is a
    single files-in/files-out LLM call; there is no node_modules in the request and no test
    suite (the tests are the grader, and shipping them to the agent would leak the gold).
    Claude Code here is strictly more capable than the reference agent -- it can read, grep
    and write across the whole file set -- but it cannot build or run the project, so
    trajectories are shorter than SWE-bench's edit-test-fail loops. That is the benchmark,
    not a harness limitation, and it is why the `trimech-web` arm exists.
  * A Web-Bench stream is sequentially dependent and graded cumulatively, so in the
    evaluator's `sequential` task mode the project STOPS at the first task that fails every
    attempt. The driver still asks for the remaining tasks; those rows come back
    `resolved: false` with `stream_broken: true` and zero tokens -- unreached, not cheap.

Environment (all optional except the key; see the repo's .env / .env.example):
  ANTHROPIC_API_KEY      Anthropic API key. REQUIRED: the Claude lane bills
                         api.anthropic.com directly and nothing else. ANTHROPIC_BASE_URL
                         and ANTHROPIC_AUTH_TOKEN are not inputs, and are removed from the
                         agent's environment (swebench.resolve_anthropic_key,
                         swebench.agent_credential_env -- shared with that domain)
  ANTHROPIC_MODEL        agent model            (default claude-sonnet-5)
  (no optimizer-model knob: the between-task proposer/judge/nudge-writer runs on the
   AGENT'S OWN model, against the agent's own endpoint. TE_OPTIMIZER_MODEL is refused.)
  TE_CLAUDE_BIN          host claude binary     (default: resolved from `which claude`)
  TE_EFFORT_LEVEL        reasoning effort: low|medium|high|xhigh|max      (default high)
  TE_WEBBENCH_REPO       Web-Bench checkout supplying the evaluator + projects
                         (default: the parent of $TOKENECONOMIZER_WEBBENCH_PROJECTS)
  TE_NODE_BIN            node binary to run the evaluator with  (default `which node`)
  TE_WEBBENCH_RETRY      attempts per task, the evaluator's `retry`        (default 2)
                         Rows carry resolved_p1 (first attempt) AND resolved_p2 (any
                         attempt); Web-Bench's headline metric is pass@1.
  TE_WEBBENCH_MAX_WORKERS  Playwright workers per grade, MAX_TEST_WORKERS (default 4)
  TE_TASK_TIMEOUT        per-segment agent wall-clock cap, seconds  (default 280).
                         MUST stay under the evaluator's ~300s undici header timeout:
                         past it the evaluator has hung up, the answer is discarded and
                         a retry is burned -- and burning the last one ends the stream.
  TE_WEBBENCH_VERDICT_TIMEOUT  cap on one grade (build + tests), seconds  (default 1800)
  TE_WEBBENCH_START_TIMEOUT    cap on the evaluator reaching the next task (default 1800)
  TE_OPTIMIZER_MAX_TOKENS  output cap for optimizer calls (default 16384)
  TE_OPTIMIZER_LOG       where between-task optimizer calls are recorded
  TE_KEEP_WORKSPACES     '1' keeps the per-attempt agent workspaces for post-mortem
  TE_VERBOSE             '1' prints per-task progress
"""
import hashlib
import glob
import json
import os
import queue
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from te_bench import baselines as scaffolds_pkg
from te_bench import comparative
from te_bench.code_memory_channel import CodeMemoryChannel, CodeMemoryChannelNotArmed
from tokeneconomizer import pricing
from te_bench.nudge_guard import NudgeGuard

from . import copilot
from . import codex
from . import pi
from . import vibe
from te_bench import codex_spiral

from .guards import net_guard
from .swebench import (EFFORT_LEVELS, PROTECTED_TOOLS, _ANTHROPIC_DIRECT, _log,
                       answer_key_attempts,
                       _merge_usage, _row_from_result, anthropic_optimizer_call,
                       preflight_optimizer_endpoint, resolve_anthropic_key,
                       claude_bin, cli_version, guard_accepts,
                       set_optimizer_context, _cell_of, _UsageRecovery,
                       agent_credential_env)

# External tool baselines this adapter can host. Web-Bench runs the agent on the HOST with
# no per-task repo container and no Python source, so the SWE-bench set does not carry over
# wholesale:
#   rtk     -- YES. A static binary plus a PreToolUse hook; it rewrites `ls`/`find`/`grep`
#              and compresses their output before it reaches context, which needs neither a
#              container nor a language. The agent does issue those commands here.
#   repomap -- NO. Its generator walks `*.py` (tokeneconomizer/plugin/repomap_gen.py) and a Web-Bench
#              project is TypeScript/JavaScript, so the map would come back empty.
#   serena  -- NO. An MCP navigation server over a codebase; Web-Bench hands the agent a
#              file set with no installed project, and the projects are 1-140 files.
# scripts/sweep_plan.py SWEEP_ARMS_WEBBENCH_UNAVAILABLE must agree with this set;
# tests/test_sweep_arms.py asserts it.
WEBBENCH_SCAFFOLDS = frozenset({"rtk"})


class NetGuardNotArmed(RuntimeError):
    """This lane could not prove its answer-key guard would refuse a fetch.

    Raised BEFORE the agent is launched. A Web-Bench task whose guard is not armed grades an
    agent that may have read the benchmark's public spec, so the verdict is not a measurement
    -- the command is refused and the series stops rather than filing an unflagged number.
    """


class CodeMemoryMeasurementInvalid(RuntimeError):
    """A Code Memory arm's measurement cannot be attributed to the attempt it belongs to.

    A hook call that reports a tree the active attempt does not own -- or a call that arrives
    while no attempt is attested at all -- cannot be bound to an attempt, so what it observed
    is not this series' evidence (ticket #73, ADR 0005). The task's grade would be a verdict
    nobody can attribute, so the series stops here with the diagnostic rather than filing it.
    """


# Directories and files that are never part of a Web-Bench answer: build output, installed
# dependencies, the evaluator's own scratch, and the assets tree the evaluator copies in
# itself (echoing a binary asset back as text would corrupt it).
_SKIP_DIRS = frozenset({
    "node_modules", ".git", ".next", ".nuxt", ".svelte-kit", ".parcel-cache", ".turbo",
    "dist", "build", "out", "coverage", "test-results", "playwright-report", "eval",
    "assets", "__pycache__", ".pytest_cache", ".claude", ".copilot",
})
_SKIP_FILES = frozenset({
    "package-lock.json", "pnpm-lock.yaml", "yarn.lock", ".DS_Store",
})
# A Web-Bench source file is small. The cap is a guard against an agent dropping a build
# artifact or a database into the workspace, not a limit on legitimate answers.
_MAX_FILE_BYTES = 512 * 1024

# `[table] task-3 2nd Attempt ❌: Task 41.2s Request 33.1s Test 8.1s`
# The evaluator logs this line once per attempt, from a `finally`-equivalent position, so
# every attempt produces exactly one Started line and exactly one verdict line.
_ATTEMPT_RE = re.compile(
    r"^\[(?P<project>[^\]]+)\]\s+(?P<task>init|task-\d+)\s+(?P<ord>\d+)(?:st|nd|rd|th)\s+"
    r"Attempt\s+(?P<mark>Started|✅|❌)")

_MARK_OK = "✅"

# Evaluator sessions this process started and has not yet shut down. A detached launcher
# stops the run with `kill -TERM -<pid>` on the process group, but the node evaluator
# spawns Playwright and `serve` children of its own, so the handler below closes the group
# explicitly rather than leaving web servers bound to ports.
_LIVE_SESSIONS = set()


def _cleanup_sessions(*_a):
    for sess in list(_LIVE_SESSIONS):
        try:
            sess.close()
        except Exception:
            pass


def _install_signal_cleanup():
    """Shut evaluator sessions down on TERM/INT/HUP, then die of that same signal so the
    exit status stays honest. No-op off the main thread."""
    def handler(signum, frame):
        _cleanup_sessions()
        signal.signal(signum, signal.SIG_DFL)
        os.kill(os.getpid(), signum)

    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        try:
            signal.signal(sig, handler)
        except (ValueError, OSError):
            pass


def _session_log_text_host(home):
    """Claude Code's session log under a HOST-side per-task `$HOME`, or '' if unreadable.

    The Web-Bench twin of `swebench._session_log_text`: same file, same purpose, no
    container in the way. Globbed rather than composed from a slug -- the CLI derives the
    project directory from cwd and that derivation is its own business. Several session
    files can exist (the guard re-invokes the CLI per attempt); all are concatenated and
    `session_output_tokens` deduplicates by message id, so the overlap cannot double-count.

    Never raises: an unreadable log means the row keeps `output_tokens=0` and stays flagged,
    which is the pre-existing, honest behaviour.
    """
    try:
        parts = []
        for p in sorted(glob.glob(os.path.join(home, ".claude", "projects", "*", "*.jsonl"))):
            try:
                with open(p, encoding="utf-8", errors="replace") as fh:
                    parts.append(fh.read())
            except OSError:
                continue
        return "\n".join(parts)
    except Exception as e:
        _log(f"session log unreadable ({type(e).__name__}: {e})")
        return ""


def webbench_repo():
    """The Web-Bench checkout root: TE_WEBBENCH_REPO, else the parent of the projects tree
    the economizer's own adapter is already pointed at (so one env var configures both).

    Returned REALPATH-resolved, and that matters. Every path the evaluator derives comes
    from the entry script's `__dirname`, and it hands the project root to the project's own
    dev server through EVAL_PROJECT_ROOT -- while node reports `process.cwd()` already
    resolved. Reached through a symlinked home (`/home/x` -> `/srv/home/x`), the two
    disagree, and Vite then fails to resolve the entry module of the `react` project
    against a root that is not the root it thinks it is: every test fails with an app that
    never rendered, which reads as an agent that wrote nothing. Canonicalizing here keeps
    the whole chain on one spelling of the path.
    """
    explicit = os.environ.get("TE_WEBBENCH_REPO")
    if explicit:
        return os.path.realpath(explicit)
    projects = os.environ.get("TOKENECONOMIZER_WEBBENCH_PROJECTS")
    if projects:
        return os.path.realpath(os.path.dirname(projects.rstrip("/")))
    raise RuntimeError(
        "no Web-Bench checkout: set TE_WEBBENCH_REPO or "
        "TOKENECONOMIZER_WEBBENCH_PROJECTS (see the repo's .env.example)")


def node_bin():
    explicit = os.environ.get("TE_NODE_BIN")
    if explicit:
        return explicit
    found = shutil.which("node")
    if not found:
        raise RuntimeError("no `node` on PATH and TE_NODE_BIN is unset; the Web-Bench "
                           "evaluator is a Node program")
    return found


def _load_ignore_globs(repo, project_dir):
    """The ignore patterns the evaluator itself applies when it collects task context.

    Read from the same four files its IgnoreGetter reads, so the set of files we hand back
    matches the set it would have shown the agent -- an answer file the evaluator ignores is
    an answer that silently does nothing.
    """
    globs = []
    for path in (os.path.join(project_dir, ".gitignore"),
                 os.path.join(project_dir, ".npmignore"),
                 os.path.join(repo, ".gitignore"),
                 os.path.join(project_dir, ".evalignore")):
        try:
            with open(path, encoding="utf-8") as fh:
                for line in fh:
                    line = line.strip()
                    if line and not line.startswith("#"):
                        globs.append(line.rstrip("/"))
        except OSError:
            continue
    return globs


def _ancestors(rel):
    """Every directory prefix of a relative path, as forward-slash strings."""
    parts = rel.split("/")[:-1]
    return ["/".join(parts[:i + 1]) for i in range(len(parts))]


def _ignored(rel, globs):
    """A deliberately small gitignore subset: bare names and simple suffix globs, matched
    against every path segment. The hard-coded _SKIP_DIRS carry the cases that matter; this
    only adds whatever the project itself declared."""
    import fnmatch
    parts = rel.split("/")
    for pat in globs:
        pat = pat.lstrip("/")
        if not pat:
            continue
        if any(fnmatch.fnmatch(p, pat) for p in parts):
            return True
        if fnmatch.fnmatch(rel, pat):
            return True
    return False


# Tools that reach the public internet. Both benchmarks' answers are ON the public
# internet -- SWE-bench instances are GitHub issues whose fixing PR and gold patch are a
# fetch away, and Web-Bench ships every project's grading spec in `bytedance/web-bench`.
# An agent that can browse is therefore not solving the task, it is retrieving the answer,
# and the resolve verdict measures nothing.
#
# Blocked for EVERY arm, deliberately. Leaving it to the untool mechanism would be worse
# than useless: untool drops a tool only after observing DISUSE, so precisely the agents
# that browse keep the ability, and the arms would differ in whether they can cheat.
# `TE_ALLOW_NETWORK_TOOLS=1` lifts it for a run that genuinely wants a browsing agent.
#
# The evaluator's `fetch` aborts a request after undici's default 300s headersTimeout
# (on node v22.23.2: UND_ERR_HEADERS_TIMEOUT at 300.9s). Past that the
# evaluator has already hung up, so our answer lands on a closed socket, the attempt is LOST
# rather than merely slow, a retry is burned, and burning the last one ends the whole stream.
# There is therefore NO Web-Bench configuration above ~300s that can help: a larger cap does
# not buy the agent time, it only converts a slow task into a destroyed one.
#
# So this CLAMPS rather than trusting the environment. `TE_TASK_TIMEOUT` is shared with
# SWE-bench, where 3600 is correct and necessary (sympy's slowest instances need the full
# 1800 and more), and on Web-Bench that value would lose attempts and truncate the stream.
# `TE_WEBBENCH_TASK_TIMEOUT` overrides it for this domain only.
#
# The cap is COOPERATIVE -- checked between lines of the CLI's stream, so a turn already in
# flight runs to completion. The ceiling is therefore `cap + longest single turn`, measured
# at +16s and +21s on two Claude models. So the ceiling must sit well below
# 300, not just under it: the default leaves ~60s for the overshoot and the hard max ~40s.
# A 290 max would have allowed 290+21 = 311s, i.e. straight back over the wall.
# The "no configuration above ~300s can help" above is true of WEB-BENCH's config but NOT
# of Node's. `HttpAgent.request` (tools/http-agent) calls bare `fetch`, so it uses undici's
# GLOBAL dispatcher, and that dispatcher's headersTimeout is settable from outside the
# vendored benchmark via `--import` (webbench_undici_preload.mjs). Raising it is opt-in
# through `TE_WEBBENCH_UNDICI_ABORT`; unset, the stock ceiling applies (abort 300s, default
# cap 240s, max cap 260s) and the evaluator is spawned unchanged. Rows taken at different
# ceilings are NOT comparable -- a run that raised it completes tasks a 300s run would
# have destroyed.
WEBBENCH_UNDICI_ABORT_DEFAULT_S = 300
WEBBENCH_TASK_TIMEOUT_HEADROOM_S = 40      # cooperative-cap overshoot (+21s worst) + margin
WEBBENCH_TASK_TIMEOUT_DEFAULT = 240
# Names for the STOCK ceiling, kept for callers that import them: the invariant they
# encode (cap < abort) is the contract, evaluated per run by the two helpers below.
WEBBENCH_UNDICI_ABORT_S = WEBBENCH_UNDICI_ABORT_DEFAULT_S
WEBBENCH_TASK_TIMEOUT_MAX = (WEBBENCH_UNDICI_ABORT_DEFAULT_S
                             - WEBBENCH_TASK_TIMEOUT_HEADROOM_S)
UNDICI_PRELOAD = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                              "webbench_undici_preload.mjs")


def webbench_undici_abort(env=None):
    """The evaluator's request-abort ceiling in seconds (undici headersTimeout)."""
    env = os.environ if env is None else env
    try:
        value = int(env.get("TE_WEBBENCH_UNDICI_ABORT")
                    or WEBBENCH_UNDICI_ABORT_DEFAULT_S)
    except (TypeError, ValueError):
        value = WEBBENCH_UNDICI_ABORT_DEFAULT_S
    return max(60, value)


def webbench_undici_env(env=None, repo=None):
    """Env additions that make the evaluator honour a RAISED abort ceiling.

    Empty when the ceiling is the stock 300s, so the default spawn is unchanged.
    """
    env = os.environ if env is None else env
    abort = webbench_undici_abort(env)
    if abort <= WEBBENCH_UNDICI_ABORT_DEFAULT_S:
        return {}
    opt = "--import " + Path(UNDICI_PRELOAD).as_uri()
    prev = env.get("NODE_OPTIONS", "")
    return {"NODE_OPTIONS": (prev + " " + opt).strip() if prev else opt,
            "TE_WEBBENCH_UNDICI_ABORT_MS": str(abort * 1000),
            "TE_WEBBENCH_REPO": str(repo or env.get("TOKENECONOMIZER_WEBBENCH_REPO", ""))}


def _shq(s):
    """POSIX shell quoting for the one path the namespace wrapper interpolates."""
    return "'" + str(s).replace("'", "'\\''") + "'"


def webbench_task_timeout(env=None):
    """Per-segment cap for Web-Bench, clamped under the evaluator's abort. Never raises."""
    env = os.environ if env is None else env
    raw = env.get("TE_WEBBENCH_TASK_TIMEOUT") or env.get("TE_TASK_TIMEOUT")
    try:
        value = int(raw) if raw else WEBBENCH_TASK_TIMEOUT_DEFAULT
    except (TypeError, ValueError):
        value = WEBBENCH_TASK_TIMEOUT_DEFAULT
    abort = webbench_undici_abort(env)
    cap = abort - WEBBENCH_TASK_TIMEOUT_HEADROOM_S
    if value > cap:
        _log(f"webbench: TE_TASK_TIMEOUT={value}s is above the evaluator's "
             f"{abort}s request abort, which would lose whole attempts and "
             f"truncate the stream -- clamping to {cap}s. Set "
             f"TE_WEBBENCH_TASK_TIMEOUT to choose a lower value for this domain.")
        value = cap
    return max(1, value)


NETWORK_TOOLS = ("WebSearch", "WebFetch")


def network_tool_block():
    """The network tools to add to `--disallowed-tools`, or () when explicitly allowed."""
    if os.environ.get("TE_ALLOW_NETWORK_TOOLS", "").strip() in ("1", "true", "yes"):
        return ()
    return NETWORK_TOOLS


class _AgentHandler(BaseHTTPRequestHandler):
    """The evaluator's agent endpoint. One request in flight at a time: the evaluator is
    configured `sequential` with `httpLimit: 1`, and the economizer's driver is a single
    thread, so serializing here turns a concurrency bug into a visible timeout."""

    session = None                      # set by the factory below

    def do_POST(self):
        try:
            n = int(self.headers.get("content-length") or 0)
            req = json.loads(self.rfile.read(n).decode("utf-8") or "{}")
        except Exception as e:
            self.send_error(400, f"bad agent request: {e}")
            return
        reply_q = queue.Queue(maxsize=1)
        self.session.requests.put((req, reply_q))
        try:
            payload = reply_q.get(timeout=self.session.reply_timeout)
        except queue.Empty:
            # The driver never answered. Returning an empty file set lets the evaluator
            # fail this task honestly instead of hanging the whole stream.
            _log("webbench: no answer for an agent request within "
                 f"{self.session.reply_timeout}s -- replying with no files")
            payload = {"files": {}}
        body = json.dumps(payload).encode("utf-8")
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except BrokenPipeError:
            # The evaluator hung up before we answered -- it waits ~300s (undici header
            # timeout) and this segment outran it. Say so in one line: the bare socketserver
            # traceback names neither the cause nor the consequence, and the consequence is
            # severe (answer discarded, retry burned, stream possibly ended). Re-raising
            # would only reprint that traceback, so swallow it after logging.
            _log("webbench: the evaluator hung up before this answer was written "
                 "(BrokenPipeError) -- the segment outran its ~300s request budget, so this "
                 "attempt is LOST, not merely slow. Lower TE_TASK_TIMEOUT (default 280) so "
                 "the segment is cut before the evaluator gives up.")

    def log_message(self, *_a):                  # keep the evaluator's stdout readable
        pass


def task_range_cfg(ids, full):
    """The evaluator's `startTask`/`endTask` keys for this run, or none for the whole stream.

    `endTask` alone slices from the stream's first task, which is exactly what a run of the
    first N tasks asks for, so a prefix range needs nothing else. `startTask` carries a
    second meaning Web-Bench acts on: in a project with no init task, its mere presence is
    the CALIBRATION path, and the evaluator seeds every task from `src` -- the solved
    project -- instead of `src-init` (`tools/evaluator/src/settings/bench.ts`: "if startTask
    exists, it indicates a calibration process, copy from src"). A prefix range carrying one
    would hand the agent the finished application on every task, and grade its edits.
    """
    if not ids or not full or list(ids) == list(full):
        return {}
    cfg = {"endTask": ids[-1]}
    if ids[0] != full[0]:
        cfg["startTask"] = ids[0]
    return cfg


def evaluator_seed_dir(project_dir, cfg):
    """The directory the Web-Bench evaluator seeds a run's tasks from, per its own rule.

    Mirrors `tools/evaluator/src/settings/bench.ts:134-146`: with no init task in the
    run's stream, the presence of `startTask` alone selects the CALIBRATION path and the
    seed is `<projectDir>/src` (the solved reference); without it the seed is
    `<projectDir>/src-init`. This is the boundary the warm pair must control: the
    directory returned here is what the agent's first task actually sees.
    """
    if cfg.get("startTask"):
        return os.path.join(project_dir, "src")
    return os.path.join(project_dir, "src-init")


def _read_project_tasks(project_dir):
    """The raw task objects of a project dir, in stream order (tasks.jsonl or tasks.yml)."""
    jsonl = os.path.join(project_dir, "tasks.jsonl")
    if os.path.isfile(jsonl):
        with open(jsonl, encoding="utf-8") as fh:
            return [json.loads(l) for l in fh if l.strip()]
    yml = os.path.join(project_dir, "tasks.yml")
    if os.path.isfile(yml):
        import yaml  # the evaluator reads yaml the same way; the checkout vendors it
        with open(yml, encoding="utf-8") as fh:
            return list(yaml.safe_load(fh))
    raise SystemExit(f"webbench seed: no tasks.jsonl/tasks.yml in {project_dir!r}")


def stage_seed_project(repo, project, seed_tree, task_ids, *, projects_root=None,
                       name=None):
    """Stage one private shadow project whose evaluator seed is `seed_tree` (ticket #106).

    The evaluator derives its projects root from its own location and reads the seed
    from `<projectDir>/src-init` (or the solved `src` when `startTask` is set), with no
    config override -- so the only truthful way to make a run's seed be the pair's
    attested snapshot is to give the evaluator a project directory of its own. This
    creates `<projects_root>/<project>__warmseed-<hash>/` containing:

      * `src-init`  -- a content copy of `seed_tree` (committed + uncommitted + untracked
                       working files, no `.git`), so the seed's content is exactly what
                       `warm_stock.fingerprint_tree` attested;
      * `tasks.jsonl` -- the real stream FILTERED to `task_ids`, so the evaluated range
                       IS the whole stream: the evaluator emits no `startTask` (no
                       calibration seed from `src`) and stays in production mode (a
                       startTask/endTask slice would drop Playwright to 2s timeouts);
      * `package.json` -- the real one with `name` rewritten, so the evaluator resolves
                       the shadow project by package name;
      * every other entry (test/, scripts/, configs, assets/) -- SYMLINKS to the real
                       project's files: same grader, same tasks, nothing duplicated;
      * NO `src` at all -- the solved reference is unreachable in a seeded run.

    The real project's own `src`/`src-init`/`tasks.jsonl` are never modified: the shadow
    is a NEW directory and every shared entry is a symlink, so this requires the
    checkout's `projects/` to be WRITABLE (the evaluator also writes its eval/ scratch
    inside the shadow; the shadow is removed on session close unless TE_KEEP_WORKSPACES=1).
    Returns (shadow_name, shadow_dir). Raises SystemExit on an unknown task id or an
    existing shadow of the requested name.
    """
    from te_bench.warm_stock import copy_working_tree

    projects_root = projects_root or os.path.join(repo, "projects")
    src_project = os.path.join(projects_root, project)
    if not os.path.isdir(src_project):
        raise SystemExit(f"webbench seed: no such project {src_project!r}")
    if not os.path.isdir(seed_tree):
        raise SystemExit(f"webbench seed: no seed tree at {seed_tree!r}")

    tasks = _read_project_tasks(src_project)
    wanted = list(task_ids or [])
    known = {t.get("id") for t in tasks}
    unknown = [i for i in wanted if i not in known]
    if unknown:
        raise SystemExit(
            f"webbench seed: {unknown} are not tasks of project {project!r} "
            f"({len(known)} tasks known)")
    selected = [t for t in tasks if not wanted or t.get("id") in set(wanted)]

    if name is None:
        digest = hashlib.sha256(
            (seed_tree + "\0" + "\0".join(wanted)).encode()).hexdigest()[:12]
        name = f"{project}__warmseed-{digest}"
    shadow_dir = os.path.join(projects_root, name)
    if os.path.lexists(shadow_dir):
        raise SystemExit(f"webbench seed: the shadow project {shadow_dir!r} already exists")
    os.makedirs(shadow_dir)

    pkg_path = os.path.join(src_project, "package.json")
    with open(pkg_path, encoding="utf-8") as fh:
        pkg = json.load(fh)
    pkg["name"] = f"@web-bench/{name}"
    with open(os.path.join(shadow_dir, "package.json"), "w", encoding="utf-8") as fh:
        json.dump(pkg, fh, indent=2)

    # The staged tasks.jsonl must keep the SOURCE file's separator convention exactly.
    # The evaluator reads it as split('\n') + JSON.parse per element with no empty-line
    # filter (tools/evaluator/dist/index.js, getInitProjectSetting), so a trailing
    # newline leaves a final '' and kills the run before the first attempt -- the real
    # dataset ships without one. A project whose file does end with one is reproduced
    # faithfully, so read the source's bytes once and mirror its ending.
    src_tasks_file = os.path.join(src_project, "tasks.jsonl")
    if not os.path.isfile(src_tasks_file):
        src_tasks_file = os.path.join(src_project, "tasks.yml")
    with open(src_tasks_file, "rb") as fh:
        src_ends_with_newline = fh.read().endswith(b"\n")
    with open(os.path.join(shadow_dir, "tasks.jsonl"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(json.dumps(t) for t in selected))
        if src_ends_with_newline:
            fh.write("\n")

    copy_working_tree(seed_tree, os.path.join(shadow_dir, "src-init"))

    skip = {"package.json", "tasks.jsonl", "tasks.yml", "src", "src-init", "eval"}
    for entry in sorted(os.listdir(src_project)):
        if entry in skip or entry.startswith("."):
            continue
        os.symlink(os.path.join(src_project, entry), os.path.join(shadow_dir, entry))
    return name, shadow_dir


def _content_map_digest(content_map):
    """One sha256 over a sorted {relative path: content sha256} map, so two maps compare
    as a single recorded identity."""
    digest = hashlib.sha256()
    for rel in sorted(content_map):
        digest.update(rel.encode() + b"\0" + content_map[rel].encode() + b"\n")
    return digest.hexdigest()


def attest_staged_seed(project_dir, cfg, seed_tree, task_ids, attestation_path):
    """The offline seed-attestation seam, run immediately BEFORE the evaluator starts
    (ticket #106, risk 2 of #107).

    This does not rely on `evaluator_seed_dir`'s mirror of bench.ts alone: it inspects
    the STAGED files themselves and blocks the launch (SystemExit) unless every check
    holds on what is actually on disk:

      * the written evaluator config carries no `startTask` -- its mere presence would
        switch the real evaluator to the calibration path seeded from the solved `src`;
      * the shadow project has NO `src` at all, so the solved reference is unreachable;
      * the seed directory the evaluator will copy from is `<projectDir>/src-init`, and
        its content map is EXACTLY the arm copy's (`content_digest_map(seed_tree)`) --
        a staged seed that diverges from the tree the pair fingerprinted, or a seed that
        changed after staging, blocks the launch here, before the process is spawned;
      * the shadow's task list is exactly this run's task ids, so the evaluated range
        IS the whole stream and the evaluator emits no startTask/endTask slice.

    On success the staged seed's identity -- shadow name/dir, seed tree, its fingerprint,
    the content-map digests on both sides, the task ids and the config's seed rule -- is
    recorded as JSON at `attestation_path` (inside the run's session dir, so it survives
    with the other artifacts). Returns the attestation dict.
    """
    from te_bench.warm_stock import content_digest_map, fingerprint_tree

    problems = []
    if cfg.get("startTask"):
        problems.append(
            f"the evaluator config carries startTask={cfg['startTask']!r}, which switches "
            "the real evaluator to the calibration path seeded from the solved src")
    if os.path.lexists(os.path.join(project_dir, "src")):
        problems.append("the staged project still has a src/ (the solved reference)")
    seed_dir = os.path.join(project_dir, "src-init")
    if not os.path.isdir(seed_dir):
        problems.append(f"no staged seed directory at {seed_dir!r}")
        staged_map = None
    else:
        staged_map = content_digest_map(seed_dir)
    expected_map = content_digest_map(seed_tree)
    if staged_map is not None and staged_map != expected_map:
        divergent = sorted(rel for rel in set(staged_map) | set(expected_map)
                           if staged_map.get(rel) != expected_map.get(rel))
        problems.append(
            f"the staged seed {seed_dir!r} diverges from the arm copy {seed_tree!r} "
            f"({len(divergent)} file(s) differ: {', '.join(divergent[:5])}"
            f"{'...' if len(divergent) > 5 else ''}); refusing to launch")
    try:
        staged_ids = [t.get("id") for t in _read_project_tasks(project_dir)]
    except SystemExit as exc:
        problems.append(str(exc))
        staged_ids = None
    if staged_ids is not None and staged_ids != list(task_ids):
        problems.append(
            f"the staged task list {staged_ids!r} is not this run's task ids "
            f"{list(task_ids)!r}; a partial stream would change what the evaluator runs")
    if problems:
        raise SystemExit("webbench seed attestation FAILED, the evaluator was NOT "
                         "started: " + "; ".join(problems))

    attestation = {
        "seed_tree": os.path.abspath(seed_tree),
        "seed_fingerprint": fingerprint_tree(seed_tree),
        "shadow_project": os.path.basename(os.path.normpath(project_dir)),
        "shadow_dir": os.path.abspath(project_dir),
        "staged_seed_dir": os.path.abspath(seed_dir),
        "staged_seed_rule": "src-init (no startTask in the evaluator config)",
        "startTask": cfg.get("startTask"),
        "expected_content_map_sha256": _content_map_digest(expected_map),
        "staged_content_map_sha256": _content_map_digest(staged_map),
        "content_maps_equal": staged_map == expected_map,
        "task_ids": list(task_ids),
        "files_staged": len(staged_map),
        "attested_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    os.makedirs(os.path.dirname(os.path.abspath(attestation_path)), exist_ok=True)
    with open(attestation_path, "w", encoding="utf-8") as fh:
        json.dump(attestation, fh, indent=2)
    return attestation


class _EvalSession:
    """One project's evaluator run: the agent endpoint plus the `@web-bench/eval` process.

    The session is the shared state the rendezvous needs -- a request queue fed by the HTTP
    handler and an event queue fed by a reader thread parsing the evaluator's stdout for
    its per-attempt Started/verdict lines.
    """

    def __init__(self, project, repo, session_dir, *, retry, tasks, node,
                 reply_timeout, log_level="info", max_workers=4, seed_tree=None):
        self.origin_project = project
        self.repo = repo
        self.dir = session_dir
        # The warm pair's seed boundary (ticket #106): when `seed_tree` is given, the
        # evaluator runs a private shadow project whose `src-init` is a content copy of
        # that tree and whose task list is filtered to this run's tasks -- so the seed
        # the agent sees IS the tree the pair fingerprinted, and no `startTask` is
        # emitted (which would switch the evaluator to the solved-`src` calibration).
        self.seed_tree = seed_tree
        self.seed_shadow_dir = None
        if seed_tree is not None:
            ids = [t.get("instance_id") for t in tasks]
            project, self.seed_shadow_dir = stage_seed_project(
                repo, project, seed_tree, ids)
        try:
            self._launch(project, repo, retry=retry, tasks=tasks, node=node,
                         reply_timeout=reply_timeout, log_level=log_level,
                         max_workers=max_workers, seed_tree=seed_tree)
        except BaseException:
            # A launch that fails after the shadow was staged (a divergent seed or
            # partial task list in the attestation, an evaluator that will not start)
            # must not leak it: no session exists, so no close() will ever remove it,
            # and the next attempt with the same seed tree would hit "the shadow
            # project ... already exists". Remove it -- unless TE_KEEP_WORKSPACES=1
            # keeps it as preserved evidence -- and re-raise the original exception
            # unchanged, so the run still fails closed with the same diagnostic.
            if self.seed_shadow_dir and os.environ.get("TE_KEEP_WORKSPACES") != "1":
                shutil.rmtree(self.seed_shadow_dir, ignore_errors=True)
            raise

    def _launch(self, project, repo, *, retry, tasks, node, reply_timeout,
                log_level="info", max_workers=4, seed_tree=None):
        self.project = project
        self.seed_tree_src = seed_tree
        self.retry = retry
        self.reply_timeout = reply_timeout
        self.requests = queue.Queue()
        self.events = queue.Queue()
        self.finished = False
        self.exit_code = None
        self.hash = time.strftime("%Y%m%d-%H%M%S")
        os.makedirs(self.dir, exist_ok=True)
        self.log_path = os.path.join(self.dir, "evaluator.log")

        # 1. the agent endpoint
        handler = type("_BoundAgentHandler", (_AgentHandler,), {"session": self})
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.port = self.httpd.server_address[1]
        self._http_thread = threading.Thread(target=self.httpd.serve_forever,
                                             kwargs={"poll_interval": 0.2}, daemon=True)
        self._http_thread.start()

        # 2. the evaluator config. `--without-local-config` keeps apps/eval/src/config.json5
        #    out of it, so the run is fully described by this file.
        full = self._full_task_ids()
        cfg = {
            "models": [],
            "projects": [f"@web-bench/{project}"],
            "agentMode": "http",
            "agentEndPoint": self.agent_endpoint(self.port),
            "httpLimit": 1,
            "maxdop": 1,
            "taskMode": "sequential",
            "retry": retry,
            "logLevel": log_level,
            "production": True,
            "hash": self.hash,
            "agentDir": self.dir,
        }
        # Restricting the task range flips the evaluator out of production mode, which
        # tightens Playwright's timeouts from 30s to 2s and would fail tasks for being slow
        # rather than wrong. Only narrow the range when the driver really asked for a
        # subset, and say so.
        ids = [t.get("instance_id") for t in tasks]
        if ids and full and ids != full:
            cfg.update(task_range_cfg(ids, full))
            _log(f"webbench {project}: task range {ids[0]}..{ids[-1]} is a SUBSET of the "
                 f"{len(full)}-task stream -- the evaluator drops to development mode "
                 f"(Playwright timeout 2s, not 30s), so grades are stricter than a full run")
        self.config_path = os.path.join(self.dir, "evaluator_config.json")
        with open(self.config_path, "w", encoding="utf-8") as fh:
            json.dump(cfg, fh, indent=2)

        # 2.5 the offline seed attestation (ticket #106): for a seeded run, verify the
        #     STAGED shadow project against the arm copy on disk -- not against a mirror
        #     of bench.ts -- and record the staged seed's identity as an artifact. Any
        #     divergence raises SystemExit HERE, before the evaluator process is spawned.
        self.seed_attestation = None
        if seed_tree is not None:
            self.seed_attestation = attest_staged_seed(
                self.seed_shadow_dir, cfg, seed_tree, ids,
                os.path.join(self.dir, "seed_attestation.json"))
            _log(f"webbench {project}: seed attested shadow={self.seed_shadow_dir} "
                 f"files={self.seed_attestation['files_staged']} "
                 f"map={self.seed_attestation['staged_content_map_sha256'][:12]} "
                 f"-> {os.path.join(self.dir, 'seed_attestation.json')}")

        # 3. the evaluator process, in its own group so its Playwright/serve children die
        #    with it. NO_COLOR keeps the verdict lines parseable.
        entry = os.path.join(repo, "apps", "eval", "dist", "index.js")
        if not os.path.exists(entry):
            raise RuntimeError(
                f"the Web-Bench evaluator is not built: {entry} missing. Run "
                f"`rush build --to @web-bench/eval` in {repo}.")
        env = dict(os.environ)
        env.update({"NO_COLOR": "1", "FORCE_COLOR": "0",
                    "MAX_TEST_WORKERS": str(max_workers)})
        env.update(webbench_undici_env(env, repo=repo))
        self._log_fh = open(self.log_path, "w", encoding="utf-8")
        self._node = node
        self._env = env
        self.proc = self._spawn(entry, self.config_path)
        _LIVE_SESSIONS.add(self)
        self._reader = threading.Thread(target=self._read_stdout, daemon=True)
        self._reader.start()
        _log(f"webbench {project}: evaluator pid={self.proc.pid} endpoint=:{self.port} "
             f"retry={retry} log={self.log_path}")

    # ---- the two seams a containerised evaluator moves (#146) --------------------------
    def agent_endpoint(self, port):
        """What the evaluator is told to call. On the host: the driver's own loopback port."""
        return f"http://127.0.0.1:{port}/message"

    def _spawn(self, entry, config_path):
        """The evaluator process, in its own group so its Playwright/serve children die with it.

        The default is the host invocation this lane has always used; `#146` subclasses it to
        run the SAME official command inside a container, so the verdict rules above are the
        benchmark's own on both paths and the protocol cannot drift between them.
        """
        return subprocess.Popen(
            [self._node, entry, "--auto-run", "--config", config_path,
             "--without-local-config"],
            cwd=os.path.join(self.repo, "apps", "eval"), env=self._env,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, bufsize=1, start_new_session=True)

    def _full_task_ids(self):
        """The project's whole stream, in order, as the evaluator reads it."""
        path = os.path.join(self.repo, "projects", self.project, "tasks.jsonl")
        try:
            with open(path, encoding="utf-8") as fh:
                out = []
                for line in fh:
                    line = line.strip()
                    if line:
                        out.append(json.loads(line).get("id"))
                return out
        except OSError:
            return []

    def _read_stdout(self):
        """Tee the evaluator's output to disk and lift its per-attempt lines onto the
        event queue. This is the grade channel: the evaluator prints exactly one
        `<task> <n>th Attempt ✅/❌` line per attempt."""
        for line in self.proc.stdout:
            self._log_fh.write(line)
            self._log_fh.flush()
            m = _ATTEMPT_RE.match(line.strip())
            if m:
                kind = "started" if m.group("mark") == "Started" else "verdict"
                self.events.put({
                    "kind": kind, "task": m.group("task"),
                    "attempt": int(m.group("ord")),
                    "ok": m.group("mark") == _MARK_OK,
                    "line": line.rstrip(),
                })
        self.proc.wait()
        self.exit_code = self.proc.returncode
        self.finished = True
        self.events.put({"kind": "exit", "code": self.exit_code})
        _log(f"webbench {self.project}: evaluator exited rc={self.exit_code}")

    def next_event(self, kind, timeout):
        """The next `kind` event, skipping the other kinds. Returns None when the evaluator
        exits first (a broken stream) or nothing arrives in time."""
        deadline = time.time() + timeout
        while True:
            left = deadline - time.time()
            if left <= 0:
                return None
            try:
                ev = self.events.get(timeout=min(left, 5.0))
            except queue.Empty:
                if self.finished:
                    return None
                continue
            if ev["kind"] == "exit":
                return None
            if ev["kind"] == kind:
                return ev
            # A verdict we were not waiting for means the loops have desynchronized;
            # surface it rather than silently pairing the next request with it.
            _log(f"webbench {self.project}: unexpected {ev['kind']} event "
                 f"{ev.get('task')} #{ev.get('attempt')} while waiting for {kind}")

    def next_request(self, timeout):
        deadline = time.time() + timeout
        while True:
            left = deadline - time.time()
            if left <= 0:
                return None, None
            try:
                return self.requests.get(timeout=min(left, 5.0))
            except queue.Empty:
                if self.finished:
                    return None, None

    def close(self):
        _LIVE_SESSIONS.discard(self)
        try:
            self.httpd.shutdown()
        except Exception:
            pass
        try:
            self.httpd.server_close()
        except Exception:
            pass
        if self.proc.poll() is None:
            for sig in (signal.SIGTERM, signal.SIGKILL):
                try:
                    os.killpg(os.getpgid(self.proc.pid), sig)
                except (ProcessLookupError, PermissionError):
                    break
                try:
                    self.proc.wait(timeout=20)
                    break
                except subprocess.TimeoutExpired:
                    continue
        try:
            self._log_fh.close()
        except Exception:
            pass
        # Shadow-project cleanup, explicitly (ticket #106): a seeded run's shadow lives
        # inside the Web-Bench checkout's projects/ -- that directory must be WRITABLE --
        # and the evaluator writes its own eval/ scratch INSIDE the shadow only; the
        # original project's src/src-init/tasks.jsonl are never touched (the shadow's
        # other entries are symlinks, and the evaluator only reads them). The shadow is
        # removed only AFTER the evaluator process group has exited (or the kill loop
        # above has given up): the evaluator and its Playwright/serve children still use
        # the shadow directory until then, so deleting it first would leave their final
        # writes landing in a deleted tree. On close the whole shadow directory is
        # removed so a pair leaves no seed behind, unless TE_KEEP_WORKSPACES=1, in which
        # case it stays as preserved evidence alongside the seed_attestation.json
        # artifact in the session dir. A cold run (no seed_tree) stages nothing and this
        # is a no-op.
        if self.seed_shadow_dir and os.environ.get("TE_KEEP_WORKSPACES") != "1":
            shutil.rmtree(self.seed_shadow_dir, ignore_errors=True)
        self.finished = True


class _AttemptRecord:
    """One attempt's transcript, written beside the task's aggregated one.

    A file-like object (the runner hands it to `_segment` in place of the aggregated
    transcript): every line goes to BOTH files, so the historical `transcript.jsonl` keeps
    exactly the lines it always had, in the same order, and the attempt also keeps its own.

    `session_file`, when set, is the file the agent writes its OWN session to (`pi` and
    `PI_SESSION_FILE`): the attempt's transcript IS that file, this class only remembers where
    it is, and nothing is reconstructed from the stream. Claude Code and Copilot already write
    their own session lines, so their attempt files are the lines themselves.
    """

    def __init__(self, aggregated, path, *, attempt_id, index, workspace, session_file=None,
                 native_session=None):
        self.aggregated = aggregated
        self.path = session_file or path
        self.session_file = session_file
        self.native_session = native_session
        self.attempt_id = attempt_id
        self.index = index
        self.workspace = workspace
        self.lines = []
        self.written = 0

    def write(self, line):
        self.aggregated.write(line)
        self.lines.append(line)

    def flush(self):
        self.aggregated.flush()

    def close(self):
        """Write this attempt's own transcript. Never raises: a task must not fail on it.

        With `session_file` there is nothing to write -- the agent already did, in the file it
        was told to use -- so this only counts what is there: a session the agent never wrote
        is empty, and the fold refuses the task's learning on that (`native-transcript-lost`).
        """
        if self.session_file is not None:
            try:
                with open(self.session_file, encoding="utf-8") as fh:
                    self.written = sum(1 for line in fh if line.strip())
            except OSError:
                self.written = 0
            return self.written
        try:
            with open(self.path, "w", encoding="utf-8") as fh:
                fh.writelines(self.lines)
        except OSError:
            self.written = 0
        else:
            self.written = len(self.lines)
        return self.written


class WebBenchRunner:
    """AgentRunner: Claude Code against Web-Bench, graded by Web-Bench's own evaluator."""

    #: This lane can refuse a task whose Code Memory relay could not be armed, when
    #: `te_bench.comparative.bind` has marked the run (`comparative_protocol`). Declared here
    #: because the protocol has to read the capability before the first task; the behaviour is
    #: `_open_code_memory_channel`, and `tests/test_code_memory_channel.py` asserts it. Without the
    #: binding the historical rule stands: log it, flag the row, keep the task.
    refuses_broken_relay = True

    def __init__(self, agent="claude", model=None, repo=None, scaffold=None):
        self.agent = agent
        self.model = model or os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-5")
        # The Anthropic API directly, on ANTHROPIC_API_KEY -- one resolver, shared with the
        # SWE-bench runner so the two domains cannot drift apart about what they bill.
        self.api_key = resolve_anthropic_key()
        # The mechanisms' between-task LLM calls (proposer, tool judge, spiral judge, nudge
        # writer) run on THE AGENT'S OWN MODEL, always. Their cost is charged to the same
        # ledger as the task rows and compared against a baseline that made no such calls,
        # so a cheaper proposer would understate the overhead the arm actually incurs --
        # the economized arm would look better for having billed its own thinking at a
        # discount. One model per cell is also what the cell name claims. There is no knob:
        # TE_OPTIMIZER_MODEL is refused rather than half-honoured.
        if os.environ.get("TE_OPTIMIZER_MODEL"):
            raise RuntimeError(
                "TE_OPTIMIZER_MODEL is no longer honoured: the between-task optimizer "
                "runs on the agent's own model so mechanism overhead is priced on the "
                "same basis as the task rows. Unset it.")
        self.optimizer_model = self.model
        self.effort = (os.environ.get("TE_EFFORT_LEVEL")
                       or os.environ.get("CLAUDE_CODE_EFFORT_LEVEL") or "high")
        if self.effort not in EFFORT_LEVELS:
            raise RuntimeError(f"TE_EFFORT_LEVEL={self.effort!r} is not one of "
                               f"{sorted(EFFORT_LEVELS)}")
        self.claude = claude_bin()
        # Same early pricing check the Copilot runners make: an unpriced model id otherwise
        # raises from pricing.effective_tokens at the END of run_task, after the rollout has
        # been paid for and graded. Claude ids resolve to the Claude curve, so this only
        # ever fires on a genuinely unknown id.
        pricing.weights_for({"model": self.model, "agent": self.agent})
        # Generic slots the shared lifecycle reads, so an agent subclass overrides only
        # launch + accounting rather than the whole evaluator round-trip.
        self.agent_bin = self.claude
        self.protected_tools = PROTECTED_TOOLS
        self.routing_base = _ANTHROPIC_DIRECT
        self.cli_version = cli_version(self.claude)
        self.repo = os.path.realpath(repo) if repo else webbench_repo()
        # An external tool baseline (rtk today). Resolved and preflighted HERE so a
        # misconfigured one kills the lane before task 0, exactly as on SWE-bench --
        # a lane of flagged rows is diagnosable, a lane of silently-native rows is not.
        self.scaffold_name = scaffold or None
        self.scaffold = scaffolds_pkg.get(self.scaffold_name)
        if self.scaffold is not None:
            self.scaffold.preflight(self.scaffold_profile_for("/nonexistent"))
            _log(f"scaffold: {self.scaffold.name} (external baseline)")
        self.node = node_bin()
        # Output cap for the between-task proposer / judge / nudge-writer call, same
        # default as the SWE-bench harness so mechanism overhead is comparable across
        # domains. This is the CLAUDE base class and `optimizer_call` below reads it, so
        # it must be set here; the Copilot subclass sets its own (that CLI has no output
        # cap flag of its own). The first proposer tick is task 5 of a stream, so a pilot
        # shorter than five tasks never reaches this call.
        self.optimizer_max_tokens = int(os.environ.get("TE_OPTIMIZER_MAX_TOKENS", "16384"))
        # Stated, not inferred: this harness makes mechanism calls over the Messages API,
        # the same transport the Copilot harness uses.
        self.optimizer_transport = "api"
        # MUST stay under the evaluator's ~300s undici header timeout -- the same bound
        # CopilotWebBenchRunner documents, and it binds here for the identical reason.
        # A segment that outlives it is not merely slow: the evaluator has already hung up,
        # so our reply lands on a closed socket (BrokenPipeError out of do_POST), the answer
        # is DISCARDED, and the task is scored a pass@1 miss for a plumbing reason. Worse,
        # it burns a retry -- and when it burns the LAST retry the evaluator ends the whole
        # stream, so every later task comes back UNREACHED.
        self.task_timeout = webbench_task_timeout()
        self.retry = max(1, int(os.environ.get("TE_WEBBENCH_RETRY", "2")))
        self.max_workers = int(os.environ.get("TE_WEBBENCH_MAX_WORKERS", "4"))
        self.verdict_timeout = int(os.environ.get("TE_WEBBENCH_VERDICT_TIMEOUT", "1800"))
        self._init_stream_state()
        self._preflight_optimizer_endpoint()

    def _preflight_optimizer_endpoint(self):
        """Refuse the lane if the mechanism endpoint will not answer. Same check and same
        reasoning as the SWE-bench harness -- see the shared helper."""
        preflight_optimizer_endpoint(
            api_key=self.api_key, configured_model=self.optimizer_model, label="claude",
            remedy="Check that ANTHROPIC_API_KEY is valid and can call MODEL.")

    def _init_stream_state(self):
        """Evaluator-session state, shared by every agent subclass.

        Kept in one place deliberately: a subclass that reimplements __init__ and forgets
        one of these fails later with an AttributeError deep in begin_stream, so new stream
        state must be added HERE rather than inline above.
        """
        self.start_timeout = int(os.environ.get("TE_WEBBENCH_START_TIMEOUT", "1800"))
        self.keep_workspaces = os.environ.get("TE_KEEP_WORKSPACES") == "1"
        self._session = None
        self._session_project = None
        self._stream = []
        self._stream_broken = False
        self._current_task = None
        # Attempt workspaces a Code Memory arm had to keep until its fold had taken them (see
        # `_discard_workspace`): released once that has happened, or at the end of the stream.
        self._held_workspaces = []

    # ---- the paid optimizer call the mechanisms make between tasks ---------------------
    def optimizer_call(self, prompt, model="agent"):
        """One small Messages-API request. Returns (text, effective_tokens). Same call and
        same pricing basis as the SWE-bench harness, so mechanism overhead is comparable
        across domains."""
        return anthropic_optimizer_call(
            prompt, model=model, configured_model=self.optimizer_model,
            max_tokens=self.optimizer_max_tokens, api_key=self.api_key)

    # ---- stream lifecycle (the driver's optional begin_stream/end_stream seam) ---------
    def begin_stream(self, tasks, *, results_root=None, repo=None, seed_tree=None,
                     **_info):
        """Start the project's evaluator before the first task.

        Web-Bench's evaluator owns the task loop, so it must be started once for the whole
        stream -- starting it per task would reset the workspace chain the benchmark is
        built on. Doing it here rather than lazily also means a misconfigured checkout
        fails before any task has been billed.

        `seed_tree` is the warm pair's seed boundary (ticket #106): when given, the
        evaluator runs a private shadow project seeded from a content copy of that tree
        (see `stage_seed_project`), so the agent sees exactly the attested snapshot.
        """
        self._stream = list(tasks or [])
        project = ((repo or "").split("/")[-1]
                   or (self._stream[0].get("repo", "") if self._stream else ""))
        project = project.split("/")[-1]
        if not project:
            raise RuntimeError("webbench: no project to run; pass --repo <project>")
        if not os.path.isdir(os.path.join(self.repo, "projects", project)):
            raise RuntimeError(f"webbench: no such project "
                               f"{os.path.join(self.repo, 'projects', project)}")
        self.close_session()
        self._stream_broken = False
        session_dir = os.path.join(results_root or os.getcwd(), f"_webbench_{project}")
        self._session = self._make_eval_session(
            project, session_dir, retry=self.retry, tasks=self._stream,
            node=self.node, reply_timeout=self.task_timeout * (self.retry + 2),
            max_workers=self.max_workers, seed_tree=seed_tree)
        self._session_project = project

    def _make_eval_session(self, project, session_dir, **kwargs):
        """The evaluator session of one stream, host-side. `#146` replaces it by a container."""
        return _EvalSession(project, self.repo, session_dir, **kwargs)

    def end_stream(self):
        # The last task's attempt workspaces were held for its fold, which the driver ran
        # between that task and this call: the benchmark ends here, so they go now unless the
        # operator asked to keep them (TE_KEEP_WORKSPACES=1).
        self.release_workspaces()
        self.close_session()

    def release_workspaces(self):
        """Delete the workspaces a Code Memory fold still needed. Idempotent, never raises.

        A Code Memory task cannot discard its attempts at the verdict: the fold runs after
        `run_task` returns and verifies every proof against the tree the read happened in, so
        deleting the tree first would refuse every proof and learn nothing, silently. Those
        trees are therefore HELD -- until the next task starts (its predecessor has been folded
        by then) and, for the last one, until the stream ends. `code_memory=off` arms hold
        nothing and are deleted at the verdict, exactly as before.
        """
        held = list(getattr(self, "_held_workspaces", ()))
        self._held_workspaces = []
        for path in held:
            shutil.rmtree(path, ignore_errors=True)

    def _hold_workspace(self, path):
        """Keep one attempt's tree until its fold has run (see `release_workspaces`)."""
        held = getattr(self, "_held_workspaces", None)
        if held is None:                        # a runner built without `_init_stream_state`
            held = self._held_workspaces = []
        if path and path not in held:
            held.append(path)

    def session_for(self, project):
        """The live session, checked against the project the task claims to belong to.

        A seeded run (warm pair) executes the shadow project, so the task's own project
        label maps to the shadow; both spellings are accepted, a third one is not.
        """
        if self._session is None:
            raise RuntimeError(
                "webbench: no evaluator session. The driver calls begin_stream() before "
                "the first task; a custom caller must do the same.")
        sess = self._session
        if project not in (sess.project, sess.origin_project):
            raise RuntimeError(f"webbench: session is running {sess.project!r} "
                               f"(origin {sess.origin_project!r}) "
                               f"but the task belongs to {project!r}")
        return sess

    def close_session(self):
        if self._session is not None:
            self._session.close()
            self._session = None
            self._session_project = None

    # ---- external tool scaffold (baseline arms only) ----------------------------------
    #
    # Web-Bench has NO per-task container: the agent runs on the host, in a scratch
    # workspace, under a per-task HOME. So the Docker-shaped handles the SWE-bench runner
    # hands a scaffold (`container`, `docker exec`, `docker cp`) become plain subprocess
    # and file-copy here. Everything else about a scaffold is unchanged, which is the point
    # of the seam: rtk installs the same pinned binary and registers the same PreToolUse
    # hook whether the "machine" is a container or this host.
    #
    # `read_bytes` is deliberately NOT provided. Only the repo-map baseline needs it (it
    # streams the repo out as a tar) and that baseline is Python-only, so a Web-Bench arm
    # asking for it should fail loudly rather than half-work -- ScaffoldContext.read_bytes
    # already raises a ScaffoldError saying exactly that.
    def agent_home(self, run_dir_path):
        """$HOME for the agent on THIS task-run. Per task, and never inside the workspace:
        everything under the workspace is a candidate answer file."""
        return os.path.join(run_dir_path, ".agent-home")

    def scaffold_profile_for(self, home):
        """Claude Code's profile, with the per-task HOME filled in.

        On SWE-bench this is a class attribute because the container's HOME is a fixed
        path; here it is per task-run, so it is built per call.

        `instructions_file` stays CLAUDE.md for parity, and `patch_excludes` carries it
        plus RTK.md -- on Web-Bench those names are what `_collect` must refuse to ship to
        the evaluator rather than what `git diff` must subtract. With `rtk init -g` both
        actually land under $HOME/.claude/ and never reach the workspace at all; the
        exclusion is the belt-and-braces half.
        """
        return scaffolds_pkg.AgentProfile(
            kind="claude",
            home=home,
            instructions_file="CLAUDE.md",
            nav_tools=("Read", "Grep", "Glob"),
            mcp_args=lambda cfg: ["--mcp-config", cfg],
            patch_excludes=("CLAUDE.md",),
            # No writable /usr/local on the host, so a scaffold installs into the agent's
            # own bin dir -- which _segment puts on the agent's PATH.
            bin_dir=self.scaffold_bin_dir(home))

    def _scaffold_context(self, workspace, home, task, run_dir_path):
        """The handles a scaffold may use. The host is reached only through these."""
        def _host(argv, timeout=300):
            return subprocess.run(argv, capture_output=True, text=True, timeout=timeout)

        def exec_(script, timeout=300, env=None):
            """Run a script AS THE AGENT WOULD: in the workspace, under the agent's HOME."""
            e = dict(os.environ)
            e["HOME"] = home
            e["PATH"] = os.pathsep.join([self.scaffold_bin_dir(home), e.get("PATH", "")])
            # Per-agent additions the install must see -- Copilot redirects COPILOT_HOME so
            # `copilot plugin install` cannot write into the operator's real config.
            e.update(self.scaffold_exec_env(run_dir_path))
            e.update({k: str(v) for k, v in (env or {}).items()})
            return subprocess.run(["bash", "-lc", script], cwd=workspace, env=e,
                                  capture_output=True, text=True, timeout=timeout)

        def _place(src, dst):
            """Hardlink if we can, else copy.

            A scaffold binary is staged once on the host and installed per task-run; rtk's
            is 10MB, which copied into every run dir is tens of GB across one arm and buys
            nothing, since nothing writes to it. A hardlink is the same inode, so it costs
            no space and cannot dangle the way a symlink would if the cache moved. Falls
            back to a copy across filesystems, which is the only case that can fail.
            """
            if os.path.lexists(dst):
                os.unlink(dst)
            try:
                os.link(src, dst)
            except OSError:
                shutil.copy2(src, dst)

        def copy_in(host_path, dest_path):
            """`docker cp`'s host twin.

            Scaffolds address the install directory through `profile.bin_dir`, which is
            already a writable per-run path here, so the destination normally needs no
            change. A destination outside it would be a scaffold hardcoding a container
            path: re-root rather than fail, since the alternative is an install that
            silently no-ops and a row that reads `<tool>_installed: false`.
            """
            bin_dir = self.scaffold_bin_dir(home)
            try:
                # Honour the destination as given. On the host most absolute paths a
                # scaffold names (a /tmp helper, anything under the agent's own HOME) are
                # perfectly writable, and rewriting them would break the very next command,
                # which refers to the path it asked for.
                os.makedirs(os.path.dirname(dest_path) or ".", exist_ok=True)
                _place(host_path, dest_path)
                dest = dest_path
            except OSError:
                # Not writable off-container -- /usr/local/bin on an unprivileged host is
                # the case this exists for. Re-root into the agent's own bin dir, which is
                # on its PATH, rather than letting the install silently no-op.
                dest = os.path.join(bin_dir, os.path.basename(dest_path))
                _log(f"scaffold copy_in: {dest_path} not writable; using {dest}")
                os.makedirs(bin_dir, exist_ok=True)
                _place(host_path, dest)
            os.chmod(dest, 0o755)
            return subprocess.CompletedProcess([], 0, "", "")

        return scaffolds_pkg.ScaffoldContext(
            profile=self.scaffold_profile_for(home), container=None, task=task,
            run_dir=run_dir_path, exec_=exec_, copy_in=copy_in, host_run=_host,
            read_bytes=None, log=_log)

    @staticmethod
    def scaffold_bin_dir(home):
        """Where copy_in lands executables, and what exec_/the agent get on PATH."""
        return os.path.join(home, ".local", "bin")

    def scaffold_exec_env(self, run_dir_path):
        """Extra environment a scaffold's install commands need. Empty for Claude."""
        return {}

    def prepare_agent_home(self, home):
        """Seed the per-task agent HOME before a scaffold installs into it. No-op here."""
        return

    @staticmethod
    def _net_guard_log(home):
        """Where the guard appends its refusals for this task."""
        return os.path.join(home, "net_guard_blocks.jsonl")

    def _net_guard_blocks(self, run_dir_path):
        """Count the guard's refusals for this task. Absent log = it never fired."""
        path = self._net_guard_log(self.agent_home(run_dir_path))
        try:
            with open(path, encoding="utf-8") as fh:
                return sum(1 for line in fh if line.strip())
        except OSError:
            return 0

    def net_guard_settings_path(self, home, run_dir_path):
        """Where THIS agent reads PreToolUse hooks from. Claude: `$HOME/.claude`."""
        return os.path.join(home, ".claude", "settings.json")

    def net_guard_hook_entry(self, command):
        """Claude Code's PreToolUse entry shape: nested `hooks`, matcher `Bash`."""
        return {"matcher": "Bash", "hooks": [{"type": "command", "command": command}]}

    # Claude nests its list under `PreToolUse`; Copilot under `preToolUse`.
    NET_GUARD_HOOK_KEY = "PreToolUse"

    def _install_net_guard(self, home, run_dir_path=None):
        """Register the PreToolUse guard for this task. True when it is actually armed.

        Written per task into the SAME settings file a scaffold would use, so rtk's hook
        and this one coexist -- both land in the hook list rather than overwriting each
        other. Applies to EVERY arm: an agent that can read the grading spec makes the
        resolve verdict meaningless, which is not an arm-level concern.

        **Returns a bool, and the row records it.** A successful write proves nothing: a
        Claude-shaped `.claude/settings.json` is a file the Copilot CLI never reads, so the
        write succeeds, nothing is armed, and `net_guard_blocks: 0` is indistinguishable
        from "armed and never fired". So each agent names its own settings path, hook key
        and entry shape, and the result is `_verify_net_guard`'s, not the write's.
        """
        path = self.net_guard_settings_path(home, run_dir_path)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        try:
            with open(path, encoding="utf-8") as fh:
                settings = json.load(fh)
        except Exception:
            settings = {}
        # An ABSOLUTE script path, not `-m te_harness.guards.net_guard`: the hook is executed
        # with the agent's workspace as cwd and nothing puts this repo on sys.path there, so
        # the module spelling would die with ImportError on every call. A hook that always
        # errors is worse than none -- the CLI reports a failing hook while the agent keeps
        # going, so the run looks guarded and is not. `net_guard` imports only the stdlib
        # precisely so it can be run as a loose file.
        entry = self.net_guard_hook_entry(f"{sys.executable} {net_guard.__file__}")
        hooks = settings.setdefault("hooks", {})
        pre = hooks.setdefault(self.NET_GUARD_HOOK_KEY, [])
        if not any("net_guard" in json.dumps(h) for h in pre):
            pre.append(entry)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(settings, fh, indent=2)
        return self._verify_net_guard(home)

    # One the guard MUST refuse, and which reaches no network even unguarded: `decide`
    # matches the substring `github` alone, so `echo` exercises the whole path.
    NET_GUARD_PROBE = "echo https://github.com/probe"

    def _verify_net_guard(self, home):
        """Feed the guard a payload of THIS agent's shape; True only if it refuses.

        Writing the settings file is not evidence of anything -- it succeeds on an agent
        that never reads it. What can still be wrong after a successful write is the
        payload spelling (`tool_input` vs `toolArgs`), the interpreter, or the script
        path, and all three are exercised here. What this does NOT prove is that the CLI
        invokes the hook at all; the file location, the hook key and the matcher name are
        what carry that, and each is set per agent rather than inherited.
        """
        probe = json.dumps({"tool_name": "Bash", "toolName": "bash",
                            "tool_input": {"command": self.NET_GUARD_PROBE},
                            "toolArgs": {"command": self.NET_GUARD_PROBE}})
        env = dict(os.environ)
        env[net_guard.LOG_ENV] = self._net_guard_log(home)
        try:
            r = subprocess.run([sys.executable, net_guard.__file__], input=probe,
                               capture_output=True, text=True, timeout=60, env=env)
        except Exception as e:
            _log(f"net guard verify FAILED ({type(e).__name__}: {e}) -- row runs UNGUARDED")
            return False
        if r.returncode != 2:
            _log(f"net guard installed but did NOT refuse its probe (rc={r.returncode}) "
                 "-- row runs UNGUARDED")
            return False
        # The probe's own block record is telemetry about the harness, not the agent, so
        # it must not inflate the row's `net_guard_blocks`.
        try:
            os.remove(self._net_guard_log(home))
        except OSError:
            pass
        return True

    # ---- 2c. the Code Memory channel (Code Memory arms only) --------------------------------
    # The agent runs on the HOST in this lane, so its Code Memory cannot be computed in the
    # agent's own process: the driver is what folds each finished task, holds the series'
    # state and keeps the conversation's allowance. So the lane registers a `PostToolUse`
    # hook that relays each executed call to the driver's own hook over a unix socket
    # (`te_bench.code_memory_channel`) and appends what it answers after the tool's result --
    # Code Memory's delivery rule, never a task prefix. Nothing here runs without the hook:
    # an arm that existed before this wiring writes no new field and starts no listener.
    CODE_MEMORY_HOOK_KEY = "PostToolUse"

    def code_memory_settings_path(self, home, run_dir_path):
        """The hook file THIS agent reads -- the same one the network guard writes.

        Deliberately the same seam: a path that differs by a character is a file the CLI
        never reads while the install reports success.
        """
        return self.net_guard_settings_path(home, run_dir_path)

    def code_memory_hook_entry(self, command):
        """Claude Code's `PostToolUse` entry: nested, and no matcher, so every tool call
        reaches it.

        The guard's `matcher: "Bash"` answers a different question -- which calls can fetch
        an answer key -- and reusing it here would leave every Read, Grep and Edit call
        undelivered, which is most of what Code Memory fires on. Same shape as the plugin's own
        `hooks/hooks.json`, so the lane registers what the product registers.

        The SHAPE lives on the channel (`CodeMemoryChannel.hook_entry`), beside the answer
        shape it belongs with, so the host and container lanes cannot spell it differently.
        """
        return CodeMemoryChannel.hook_entry(self.agent, command)

    def _open_code_memory_channel(self, after_tool, home, run_dir_path):
        """Start this task's channel and register the hook the agent will run.

        Returns `(channel, installed)`. A task whose registration failed still runs, by the
        historical rule -- costing the task instead of the stream is the rule everywhere else
        here -- and the row carries `code_memory_channel_installed: false`, so a Code Memory cell
        with no channel is filterable rather than a Code Memory result with nothing injected.

        The exception is a run the comparative protocol bound (`te_bench.comparative.bind`): a
        lane that delivers nothing must not be PAID for, so it raises here instead, before the
        agent's CLI starts. The switch is read from this instance, and this class declares that
        it honours it (`refuses_broken_relay`), because a harness that ignored the switch would
        look exactly like one that obeyed it.
        """
        if after_tool is None:
            return None, False
        channel = CodeMemoryChannel(after_tool, self.agent).start()
        try:
            if self._register_code_memory_hook(home, run_dir_path, channel):
                return channel, True
            _log(f"{self.agent}: Code Memory hook registered but did NOT answer its probe "
                 f"-- this task delivers nothing")
        except Exception as e:                                          # noqa: BLE001
            _log(f"Code Memory hook install FAILED ({type(e).__name__}: {e}) "
                 f"-- this task delivers nothing")
        channel.stop()
        if getattr(self, "comparative_protocol", None):
            raise CodeMemoryChannelNotArmed.for_task(self.agent, "beside the driver")
        return None, False

    def _discard_workspace(self, row, channel, workspace):
        """Delete this attempt's checkout -- unless Code Memory must fold it afterwards.

        The fold runs AFTER `run_task` returns and verifies every proof against a revision root
        (`code_memory_stage.after_task` folds each attested attempt against its own root). Deleting
        the tree at the verdict therefore leaves it verifying against a path that is gone: every
        proof is refused, the arm learns nothing for the rest of the series, and nothing on the
        row says why. So a Code Memory task HOLDS its attempts (`release_workspaces`) and states
        the LAST one, which is what the fold's final root is.
        """
        if self.keep_workspaces:
            # The operator asked for the trees to stay: held by name, and released by nobody.
            if channel is not None and workspace:
                row["code_memory_workspace"] = workspace
            return
        if channel is not None:
            if workspace:
                row["code_memory_workspace"] = workspace
                self._hold_workspace(workspace)
            return
        shutil.rmtree(workspace, ignore_errors=True)

    def _register_code_memory_hook(self, home, run_dir_path, channel):
        """Append the channel's hook to the agent's settings and prove it answers.

        APPENDED, and idempotently, so a scaffold's own `PostToolUse` entry (rtk's, say)
        coexists with it: both land in the list instead of overwriting each other.
        """
        path = self.code_memory_settings_path(home, run_dir_path)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        try:
            with open(path, encoding="utf-8") as fh:
                settings = json.load(fh)
        except Exception:                                               # noqa: BLE001
            settings = {}
        entry = self.code_memory_hook_entry(channel.hook_command(sys.executable))
        calls = settings.setdefault("hooks", {}).setdefault(self.CODE_MEMORY_HOOK_KEY, [])
        # Replaced, not appended to, when this lane already registered one: a settings file
        # written for a previous task names a socket that is gone, and two entries would run
        # two hooks, one of which always answers nothing.
        calls[:] = [existing for existing in calls
                    if "code_memory_hook" not in json.dumps(existing)]
        calls.append(entry)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(settings, fh, indent=2)
        return channel.probe(sys.executable)

    # ---- the attested attempt (Code Memory arms only) -------------------------------------
    def _attempt_record(self, run_dir_path, index, aggregated, channel, *, prompt, workspace,
                        project):
        """This attempt's own record, or None when the arm carries no Code Memory.

        Three things are true of one Web-Bench attempt and the fold needs all three: it has an
        id of its own, it ran in its own physical tree (`ws-attempt<N>`), and the events it
        emitted are what it observed. The task's aggregated `transcript.jsonl` has none of
        that -- it concatenates every attempt of every segment -- so a Code Memory arm also keeps
        each attempt's lines, in the shape the attempt's own agent records a session in, and
        the harness attests the pair to the stage before the agent runs (ADR 0005).

        `code_memory=off` arms write exactly what they wrote before: no second file, no
        conversion, no attestation.
        """
        if channel is None:
            return None
        session_file = (os.path.join(run_dir_path, f"session-attempt{index}.jsonl")
                        if self.agent == "pi" else None)
        native_session = None
        if self.agent == "vibe":
            export_dir = tempfile.mkdtemp(prefix=f"vibe-export-attempt{index}-", dir=run_dir_path)
            native_session = os.path.join(export_dir, "session")
        record = _AttemptRecord(
            aggregated, os.path.join(run_dir_path, f"transcript-attempt{index}.jsonl"),
            attempt_id=f"{self._current_task}#attempt{index}", index=index,
            workspace=workspace, session_file=session_file, native_session=native_session)
        return record

    def _attest_attempt(self, code_memory_after_tool, record):
        """Hand the stage the attempt BEFORE it runs, when the runner's wiring supports it."""
        attest = getattr(code_memory_after_tool, "attest_attempt", None)
        if callable(attest):
            attest(attempt_id=record.attempt_id, index=record.index, root=record.workspace,
                   transcript=record.native_session or record.path)

    @staticmethod
    def _unbound_reason(code_memory_after_tool):
        """Why this task's Code Memory measurement cannot be attributed, or "" when it can."""
        return str(getattr(code_memory_after_tool, "invalid", None) or "")

    def _apply_scaffold(self, workspace, home, task, run_dir_path):
        """Install the arm's scaffold for this task. Returns a notes dict.

        A scaffold that raises is recorded and the task runs NATIVE, exactly as on
        SWE-bench: one broken install must not cost the row, because a row flagged
        `scaffold_error` is diagnosable while a missing row is not.
        """
        if self.scaffold is None:
            return {}
        os.makedirs(self.scaffold_bin_dir(home), exist_ok=True)
        os.makedirs(os.path.join(home, ".claude"), exist_ok=True)
        self.prepare_agent_home(home)
        try:
            return self.scaffold.setup(
                self._scaffold_context(workspace, home, task, run_dir_path))
        except Exception as e:                                    # noqa: BLE001
            _log(f"{task['instance_id']}: scaffold {self.scaffold.name} FAILED "
                 f"({type(e).__name__}: {e}) -- task runs native, row flagged")
            return {"arm_setup": self.scaffold.name,
                    "scaffold_error": f"{type(e).__name__}: {e}"[:300]}

    def scaffold_answer_excludes(self):
        """Names `_collect` must never ship to the evaluator.

        Web-Bench's analogue of SWE-bench's `patch_excludes`: there the scaffold's files
        are subtracted from the graded diff, here they must be kept out of the answer the
        evaluator's Writer applies. With no scaffold this is empty and `_collect` drops
        nothing on its account.
        """
        if self.scaffold is None:
            return frozenset()
        names = set(getattr(self.scaffold, "patch_excludes", ()) or ())
        names |= set(self.scaffold_profile_for("/nonexistent").patch_excludes)
        return frozenset(n for n in names if "*" not in n)

    # ---- one streamed agent segment ---------------------------------------------------
    def _segment(self, workspace, prompt, transcript_fh, exclude_tools, max_turns, guard):
        """Run `claude -p` once in `workspace`, streaming stream-json. Every raw line is
        appended to the transcript (the schema `tokeneconomizer.trace` re-reads) and, when
        the spiral guard is active, folded into it live; a guard stop kills the agent,
        leaving its edits in the workspace for the next segment."""
        cmd = [self.claude, "-p", "--output-format", "stream-json", "--verbose",
               "--dangerously-skip-permissions",
               "--model", self.model, "--max-turns", str(max_turns),
               "--effort", self.effort]
        drop = [t for t in (exclude_tools or []) if t not in self.protected_tools]
        # Network tools are dropped for every arm, on top of whatever untool decided --
        # see NETWORK_TOOLS: the answers to both benchmarks are a fetch away.
        drop += [t for t in network_tool_block() if t not in drop]
        if drop:
            cmd += ["--disallowed-tools", ",".join(drop)]

        env = dict(os.environ)
        # Keep the CLI's own state OUT of the workspace: everything under the workspace is
        # a candidate answer file, and the agent's home is not part of the project. This is
        # the SAME path `agent_home` hands the scaffold, so an installed hook and the agent
        # that must fire it agree on where settings.json lives.
        home = self.agent_home(os.path.dirname(workspace))
        env.update({"HOME": home,
                    net_guard.LOG_ENV: self._net_guard_log(home),
                    "CLAUDE_CODE_EFFORT_LEVEL": self.effort,
                    "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
                    "DISABLE_TELEMETRY": "1", "DISABLE_AUTOUPDATER": "1"})
        # The agent runs on the HOST and inherits the operator's whole shell, so it gets
        # exactly one Anthropic credential and nothing that could point it at another
        # endpoint or model catalog -- see swebench.agent_credential_env.
        agent_credential_env(env, api_key=self.api_key)
        os.makedirs(env["HOME"], exist_ok=True)
        # A scaffold copies its binary here (copy_in re-roots absolute paths into it), so
        # the agent's own shell must find it. Harmless and empty when no scaffold ran.
        env["PATH"] = os.pathsep.join([self.scaffold_bin_dir(home), env.get("PATH", "")])

        proc = subprocess.Popen(cmd, cwd=workspace, env=env, stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                text=True, bufsize=1, start_new_session=True)
        proc.stdin.write(prompt)
        proc.stdin.close()

        result, stopped, deadline = {}, False, time.time() + self.task_timeout
        # Same accounting hazard as the SWE-bench runner, handled the same way: the break
        # paths below kill the CLI before its terminal `result` event, so usage is recovered
        # from what streamed (swebench._UsageRecovery). It matters more here -- the guard is
        # re-made per ATTEMPT (`guard_per_attempt`), so there are more chances to stop
        # mid-stream per task.
        recovery, stop_reason = _UsageRecovery(), None
        for line in proc.stdout:
            line = line.strip()
            if not line:
                continue
            transcript_fh.write(line + "\n")
            transcript_fh.flush()
            try:
                ev = json.loads(line)
            except Exception:
                ev = {}
            recovery.observe(ev)
            if ev.get("type") == "result":
                result = ev
            if guard is not None and guard.monitor(line):
                stopped, stop_reason = True, "spiral_guard_stop"
                break
            if time.time() > deadline:
                _log("webbench segment hit TE_TASK_TIMEOUT; stopping the agent")
                stopped, stop_reason = True, "task_timeout"
                break

        if stopped:
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
                time.sleep(2)
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
            proc.kill()
        try:
            proc.wait(timeout=60)
        except subprocess.TimeoutExpired:
            proc.kill()
        err = (proc.stderr.read() or "")[-600:]
        if err.strip() and not result:
            _log(f"webbench agent stderr: {err.strip()[:300]}")
        if not result:
            # As in the SWE-bench runner, `output_tokens` survives the kill in the CLI's
            # own session log. Here the agent runs on the HOST with $HOME relocated per
            # task, so it is a plain read rather than a `docker exec` (swebench
            # `_session_log_text`). The guard is re-made per ATTEMPT on this runner, so more
            # rows per task are stopped mid-stream and depend on this read.
            result = recovery.synthesize(stop_reason or "no_result_event",
                                         _session_log_text_host(home))
        return result

    # ---- workspace <-> file-map plumbing ----------------------------------------------
    def _materialize(self, workspace, files):
        """Write the evaluator's file map into a fresh scratch workspace."""
        if os.path.isdir(workspace):
            shutil.rmtree(workspace, ignore_errors=True)
        os.makedirs(workspace, exist_ok=True)
        for rel, content in (files or {}).items():
            if not rel or rel.startswith("/") or ".." in rel.split("/"):
                continue                       # never let a task's file map escape the ws
            path = os.path.join(workspace, rel)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(content if isinstance(content, str) else "")

    def _collect(self, workspace, request_files, project_dir):
        """The answer: every file whose content differs from what the request supplied.

        Only changed and new files are returned, which is what the evaluator's Writer
        applies. Deletion is not expressible in Web-Bench's contract (an empty answer
        leaves an existing file alone), so a file the agent removed is reported in the row
        rather than silently dropped.
        """
        globs = _load_ignore_globs(self.repo, project_dir)
        supplied = set(request_files or {})
        # A scaffold's own artifacts are never part of the agent's answer. Empty with no
        # scaffold, so nothing extra is dropped from the collected set. Only
        # files the REQUEST did not supply are dropped: if a project genuinely ships a file
        # by one of these names, it stays the agent's to edit.
        scaffold_files = self.scaffold_answer_excludes()
        # Directories the request itself populated are legitimate no matter what they are
        # called, so a project that really ships a dot-directory is not silently pruned.
        supplied_dirs = {d for rel in supplied
                         for d in _ancestors(rel)}
        out, seen, skipped = {}, set(), []
        for root, dirs, names in os.walk(workspace):
            base = os.path.relpath(root, workspace).replace(os.sep, "/")
            base = "" if base == "." else base
            def _keep_dir(d, base=base):
                rel = f"{base}/{d}" if base else d
                if rel in supplied_dirs:
                    return True
                return d not in _SKIP_DIRS and not d.startswith(".")
            dirs[:] = [d for d in dirs if _keep_dir(d)]
            for name in names:
                path = os.path.join(root, name)
                rel = os.path.relpath(path, workspace).replace(os.sep, "/")
                if rel not in supplied:
                    # New files are held to the skip rules; a dotfile the agent invented is
                    # scratch, while one the request supplied is project source.
                    if name in _SKIP_FILES or name.startswith("."):
                        continue
                    if rel in scaffold_files or name in scaffold_files:
                        skipped.append(rel)
                        continue
                    if _ignored(rel, globs):
                        # The evaluator's own ignore set would discard this answer, so
                        # sending it would be a no-op. Record it instead of dropping it
                        # silently: a project that hides its entry point from the agent
                        # (react's .evalignore hides index.html) makes an agent recreate it,
                        # and that wasted work should be visible in the row.
                        skipped.append(f"{rel} (evaluator ignores it)")
                        continue
                try:
                    size = os.path.getsize(path)
                except OSError:
                    continue
                if size > _MAX_FILE_BYTES:
                    skipped.append(f"{rel} ({size}B > cap)")
                    continue
                try:
                    with open(path, encoding="utf-8") as fh:
                        content = fh.read()
                except (OSError, UnicodeDecodeError):
                    skipped.append(f"{rel} (unreadable/binary)")
                    continue
                seen.add(rel)
                if (request_files or {}).get(rel) != content:
                    out[rel] = content
        deleted = sorted(set(request_files or {}) - seen)
        return out, deleted, skipped

    # ---- the AgentRunner entry point --------------------------------------------------
    def run_task(self, task, *, arm, injected, exclude_tools, run_dir_path,
                 code_memory_after_tool=None, **run_kwargs):
        # The previous task's attempt workspaces were held only until its fold ran, and the
        # driver's `after_task` call is what ran it: this task starts, so they go.
        self.release_workspaces()
        # The Code Memory channel this task's agent calls after each executed tool call (see
        # te_bench.code_memory_channel and `_open_code_memory_channel`). Started here, before the
        # agent, and stopped however the task ends: a task that raised must not leave a
        # listener and a socket behind in the driver.
        channel, channel_installed = self._open_code_memory_channel(
            code_memory_after_tool, self.agent_home(run_dir_path), run_dir_path)
        # Which kind of series this is: one whose runner attests its attempts, from the start
        # of the task -- a task the stream never reaches still has to say it ran none.
        declare = getattr(code_memory_after_tool, "attests_attempts", None)
        if callable(declare):
            declare()
        try:
            task_id = self._current_task = task["instance_id"]
            set_optimizer_context(arm=arm, instance_id=task_id, model=self.model,
                                  agent=self.agent, cell=_cell_of(run_dir_path),
                                  run_dir=os.path.basename(run_dir_path))
            project = (task.get("repo") or "").split("/")[-1]
            if not project:
                raise RuntimeError(f"webbench task {task_id!r} carries no project in `repo`; "
                                   f"the driver's --repo selects the Web-Bench project")
            os.makedirs(run_dir_path, exist_ok=True)
            max_turns = int(run_kwargs.get("max_turns") or os.environ.get("TE_MAX_TURNS", 80))
            t0 = time.time()
            project_dir = os.path.join(self.repo, "projects", project)

            row = {"instance": task_id, "repo": task.get("repo", ""),
                   "model": self.model, "agent": self.agent, "arm": arm,
                   "effort": self.effort, "cli_version": self.cli_version,
                   "domain": "webbench", "webbench_project": project}

            sess = self.session_for(project)

            # A Web-Bench stream is sequentially dependent: once a task has failed every
            # attempt the evaluator stops, and the tasks after it were never attempted. Return
            # that fact rather than blocking on a Started line that will never come -- and
            # rather than billing a zero-cost "failure" that reads as a cheap success.
            if self._stream_broken or sess.finished:
                with open(os.path.join(run_dir_path, "transcript.jsonl"), "w",
                          encoding="utf-8"):
                    pass                    # an empty transcript, so trace-readers find a file
                row.update(self._row_from_segment({}))
                row.update({"resolved": False, "stream_broken": True, "unreached": True,
                            # None, not False: an unreached task was never attempted, so it has
                            # no pass@1 or pass@N verdict to report.
                            "resolved_p1": None, "resolved_p2": None,
                            "webbench_attempt_results": [],
                            "webbench_attempts": 0,
                            "wall_s": round(time.time() - t0, 1),
                            "untooled_excluded": list(exclude_tools or [])})
                _log(f"{task_id} arm={arm} UNREACHED (stream stopped earlier)")
                return row, run_dir_path

            self._write_run_config(run_dir_path, task, arm, injected, exclude_tools,
                                   max_turns, run_kwargs, sess, project)
            # Installed per TASK rather than per segment: a subclass may override `_segment`
            # (webbench_smoke does), and a guard that a runner can opt out of by overriding one
            # method is not a guard.
            net_guard_installed = self._install_net_guard(
                self.agent_home(run_dir_path), run_dir_path)

            transcript = os.path.join(run_dir_path, "transcript.jsonl")
            merged, resolved, attempts = {}, False, 0
            attempt_results = []   # per-attempt verdict, for pass@1 vs pass@N
            deleted_all, skipped_all, answered = [], [], []
            scaffold_notes = {}
            # One guard per ATTEMPT, not per task: each retry is a fresh rollout with its own
            # turn envelope, and a guard that spent its nudge budget on attempt 1 would leave
            # attempt 2 unguarded -- understating the mechanism it is there to measure.
            guards = []

            with open(transcript, "w", encoding="utf-8") as tfh:
                for attempt in range(self.retry):
                    # 1. the evaluator announces the attempt it is starting ...
                    started = sess.next_event("started", self.start_timeout)
                    if started is None:
                        _log(f"{task_id}: evaluator produced no attempt "
                             f"(exited={sess.finished}) -- stream broken")
                        row["stream_broken"] = self._stream_broken = True
                        break
                    if started["task"] != task_id:
                        raise RuntimeError(
                            f"webbench loop desync: the driver is on {task_id!r} but the "
                            f"evaluator started {started['task']!r}. The driver's task order "
                            f"must match projects/{project}/tasks.jsonl.")

                    # 2. ... then asks the agent for files.
                    req, reply_q = sess.next_request(self.start_timeout)
                    if req is None:
                        _log(f"{task_id}: no agent request after the Started line")
                        row["stream_broken"] = self._stream_broken = True
                        break
                    attempts += 1
                    req_files = req.get("files") or {}
                    guard = self._make_guard(run_kwargs)
                    if guard is not None:
                        guards.append(guard)

                    workspace = os.path.join(run_dir_path, f"ws-attempt{attempt + 1}")
                    self._materialize(workspace, req_files)
                    # Install the arm's external tool baseline ONCE per task-run, before the
                    # first segment. The agent's HOME is per task-run and shared across
                    # attempts and spiral segments, so re-installing per attempt would only
                    # repeat the work; the notes from the first install describe the whole row.
                    if self.scaffold is not None and not scaffold_notes:
                        scaffold_notes = self._apply_scaffold(
                            workspace, self.agent_home(run_dir_path), task, run_dir_path)
                    prompt = build_prompt(task, injected, req, project,
                                          workspace=workspace)
                    with open(os.path.join(run_dir_path,
                                           f"agent_request_{attempt + 1}.json"), "w",
                              encoding="utf-8") as fh:
                        json.dump({"type": req.get("type"), "task": req.get("task"),
                                   "error": req.get("error"),
                                   "files": sorted(req_files)}, fh, indent=2)

                    # One ATTEMPT is one physical tree, one native transcript and its own id:
                    # the harness attests all three to Code Memory BEFORE the agent runs, so a
                    # read is folded against the tree it happened in and nothing has to be
                    # guessed from a hook's cwd, a directory name or a remote (ADR 0005).
                    record = self._attempt_record(run_dir_path, attempt + 1, tfh, channel,
                                                  prompt=prompt, workspace=workspace,
                                                  project=project)
                    if record is not None:
                        self._attest_attempt(code_memory_after_tool, record)

                    result = self._segment(workspace, prompt, record or tfh, exclude_tools,
                                           max_turns, guard)
                    # Spiral rung 1: re-invoke in the SAME workspace on top of the agent's own
                    # edits, with the leakage-safe redirect appended.
                    while guard is not None:
                        nxt = guard.continuation(prompt)
                        if not nxt:
                            break
                        _log(f"{task_id}: spiral nudge -> segment {guard.segment}")
                        seg = self._segment(workspace, nxt, record or tfh, exclude_tools,
                                            max_turns, guard)
                        result = self._merge_segments(result, seg)
                    if record is not None:
                        record.close()
                    merged = self._merge_segments(merged, result) if merged else result

                    # A Code Memory measurement whose event could not be bound to this attempt
                    # is not a measurement: stop the series with the reason instead of
                    # grading a verdict nobody can attribute (ticket #73).
                    unbound = self._unbound_reason(code_memory_after_tool)
                    if unbound:
                        raise CodeMemoryMeasurementInvalid(
                            f"{task_id} attempt {attempt + 1}: {unbound}. Stopping the "
                            f"series: a Code Memory measurement cannot be attributed to the "
                            f"attempt that produced it.")

                    # 3. answer with the files that changed, and let it grade.
                    files, deleted, skipped = self._collect(workspace, req_files, project_dir)
                    deleted_all += deleted
                    skipped_all += skipped
                    answered.append(sorted(files))
                    usage = self._segment_usage(result)
                    reply_q.put({
                        "files": files,
                        "inputTokens": (usage.get("input_tokens") or 0)
                                       + (usage.get("cache_read_input_tokens") or 0)
                                       + (usage.get("cache_creation_input_tokens") or 0),
                        "outputTokens": usage.get("output_tokens") or 0,
                        "trajectory": os.path.join(run_dir_path, "transcript.jsonl"),
                    })

                    verdict = sess.next_event("verdict", self.verdict_timeout)
                    if verdict is None:
                        _log(f"{task_id}: no verdict within {self.verdict_timeout}s "
                             f"(exited={sess.finished})")
                        row["stream_broken"] = self._stream_broken = True
                        break
                    if verdict["task"] != task_id:
                        raise RuntimeError(
                            f"webbench loop desync: verdict for {verdict['task']!r} while the "
                            f"driver is on {task_id!r}")
                    self._discard_workspace(row, channel, workspace)
                    attempt_results.append(bool(verdict["ok"]))
                    if verdict["ok"]:
                        resolved = True
                        break

            # An `init` task is the one exception: the evaluator's InitTaskRunner reports success
            # regardless and falls back to src-init, so a failed init does NOT end the stream.
            if not resolved and task_id != "init" and attempts >= self.retry:
                self._stream_broken = True
                _log(f"{task_id}: failed all {attempts} attempts -- the Web-Bench stream ends "
                     f"here, later tasks are unreached")

            row.update(self._row_from_segment(merged))
            # Web-Bench grades each task with up to TE_WEBBENCH_RETRY attempts, so a task has
            # TWO defensible resolve metrics and they differ materially (measured on prisma:
            # 1-4 tasks per arm). Record both rather than picking one:
            #   resolved_p1  the FIRST attempt passed -- Web-Bench's own headline metric
            #   resolved_p2  ANY attempt passed (pass@N at the configured retry)
            # `resolved` stays pass@N: it is what the evaluator itself acts on (a task that
            # fails every attempt ends the stream), so changing it would change the run, not
            # just the report. Quote which one you mean -- they are not interchangeable.
            row["resolved"] = resolved
            row["resolved_p1"] = attempt_results[0] if attempt_results else None
            row["resolved_p2"] = any(attempt_results) if attempt_results else None
            row["webbench_attempt_results"] = attempt_results
            row["webbench_attempts"] = attempts
            row["webbench_answered_files"] = answered
            if deleted_all:
                row["webbench_unexpressible_deletions"] = sorted(set(deleted_all))
            if skipped_all:
                row["webbench_skipped_files"] = sorted(set(skipped_all))
            row["wall_s"] = round(time.time() - t0, 1)
            row["untooled_excluded"] = list(exclude_tools or [])
            # How many times the PreToolUse guard refused a Bash command that reached for the
            # benchmark's own answers (see te_harness.guards.net_guard). Recorded on EVERY row,
            # zero included: a guard is only trustworthy if you can see it firing, and a model
            # that starts routing around it shows up here as a count that falls to zero while
            # the traces still contain fetches.
            row["net_guard_blocks"] = self._net_guard_blocks(run_dir_path)
            # Whether the guard was actually ARMED, which the block count cannot tell you: 0
            # blocks on an armed guard and 0 blocks on a guard that was never registered are
            # the same number. Recorded here for the same reason SWE-bench records it -- an
            # unguarded row must be filterable rather than silently pooled with guarded ones.
            row["net_guard_installed"] = net_guard_installed
            # The agent-independent half of the same question, counted off the trace rather
            # than off the hook: `net_guard_blocks: 0` reads identically on an armed guard that
            # never fired and on a guard that was never registered, so a row needs both. It
            # matters most on the Codex lane, where the hook is the second layer and
            # `answer_key_hosts_blocked` the first.
            row["answer_key_attempts"] = answer_key_attempts(run_dir_path)
            # Scaffold provenance (rtk_installed / rtk_hook_registered / scaffold_error / ...).
            # A failed install ran the task NATIVE, so these fields are what tells a real
            # scaffold row from a baseline row wearing a scaffold's name -- filter on them
            # before quoting a scaffold arm's mean.
            if scaffold_notes:
                row.update(scaffold_notes)
                row["scaffold"] = self.scaffold.name
            if guards:
                # Summed over the task's attempts, so the ledger sees the total the mechanism
                # actually spent rather than only the last rollout's share.
                row["aborted"] = any(g.aborted for g in guards)
                row["spiral_abort"] = row["aborted"]
                row["spiral_nudges"] = sum(g.nudges_done for g in guards)
                row["spiral_abort_suppressed"] = any(
                    getattr(g, "abort_suppressed", False) for g in guards)
                row["spiral_events"] = [e for g in guards for e in (g.events or [])]
                row["spiral_judge_tokens"] = sum(g.judge_tokens for g in guards)
                row["spiral_nudge_writer_tokens"] = sum(g.nudge_writer_tokens for g in guards)
            _log(f"{task_id} arm={arm} resolved={resolved} attempts={attempts} "
                 f"turns={row.get('num_turns')} eff_tok={pricing.effective_tokens(row):.0f} "
                 f"{row['wall_s']}s")
            if code_memory_after_tool is not None:
                # What the hook did, where both facts stay visible: a channel that never
                # answered reads as 0 calls and 0 characters, which is otherwise
                # indistinguishable from an arm that was given nothing to deliver.
                row["code_memory_after_tool_calls"] = channel.calls if channel else 0
                row["code_memory_injected_chars"] = channel.chars if channel else 0
                row["code_memory_channel_installed"] = channel_installed
                # Which attempts this task ran, in which trees, from which transcripts: the
                # attestation the fold used, on the artifact a campaign reader keeps.
                attested = getattr(code_memory_after_tool, "attempts_row", None)
                if callable(attested):
                    block = attested()
                    if block:
                        row["code_memory_attempts"] = block
            return row, run_dir_path
        finally:
            if channel is not None:
                channel.stop()

    # ---- accounting hooks (overridden per agent) ---------------------------------------
    # Claude Code reports its token breakdown in the stream's terminal `result` event.
    # Copilot reports NO tokens there and must mine its debug log instead, so these three
    # are hooks: everything else -- the evaluator session, the workspace round-trip, the
    # spiral segments -- is identical across the two agents.
    def _merge_segments(self, a, b):
        return _merge_usage(a, b)

    def _row_from_segment(self, result):
        return _row_from_result(result)

    def _segment_usage(self, result):
        """The {input_tokens, cache_read_input_tokens, output_tokens, ...} dict reported
        back to the Web-Bench evaluator for this segment."""
        return (result or {}).get("usage") or {}

    def _make_guard(self, run_kwargs):
        """The spiral guard for one rollout, or None when the arm has it switched off."""
        if not run_kwargs.get("spiral_guard"):
            return None
        guard_kwargs = dict(
            envelope=run_kwargs.get("abort_envelope"),
            judge=run_kwargs.get("spiral_judge"),
            thr=run_kwargs.get("spiral_thr"),
            nudge_budget=int(run_kwargs.get(
                "spiral_nudge_budget",
                1 if run_kwargs.get("spiral_nudge") else 0)),
            nudge_writer=run_kwargs.get("spiral_nudge_writer"),
            verbose=os.environ.get("TE_VERBOSE", "1") == "1")
        # `never_abort` is CONSERVATIVE-MODE-ONLY and absent from the vendored guard on
        # branches without trimech-safe -- see swebench.guard_accepts() for why it is
        # probed. Passed to a guard that lacks the parameter, it would raise TypeError at
        # task 0 on every guarded Web-Bench run.
        if guard_accepts("never_abort"):
            guard_kwargs["never_abort"] = bool(run_kwargs.get("spiral_never_abort"))
        return NudgeGuard(**guard_kwargs)

    def _write_run_config(self, run_dir_path, task, arm, injected, exclude_tools,
                          max_turns, run_kwargs, sess, project):
        """Record everything that shapes this run into `run_config.json`.

        Same contract as the SWE-bench harness: anything that moves cost or resolve is
        written down, because the CLI records neither the effort level nor the tool mask in
        its transcript, and the evaluator's grading settings live in a config file the run
        would otherwise not remember.
        """
        # The SAME two-step the CLI invocation performs (see `_segment`), so
        # `excluded_applied` includes the network block: recomputing only the untool half
        # would make a guarded run's provenance identical to an unguarded one's.
        drop = [t for t in (exclude_tools or []) if t not in self.protected_tools]
        drop = drop + [t for t in network_tool_block() if t not in drop]
        cfg = {
            "instance_id": task.get("instance_id"), "repo": task.get("repo"), "arm": arm,
            "domain": "webbench",
            "agent": self.agent, "model": self.model, "effort": self.effort,
            "max_turns": max_turns,
            "cli_version": self.cli_version, "agent_bin": self.agent_bin,
            "routing": {
                "base_url": self.routing_base,
                "optimizer_model": self.optimizer_model,
                "optimizer_transport": getattr(self, "optimizer_transport", "api"),
            },
            "tools": {
                "excluded_requested": list(exclude_tools or []),
                "excluded_applied": drop,
                "protected": sorted(self.protected_tools),
            },
            # What shaped the run externally. `answer_excludes` is Web-Bench's analogue of
            # SWE-bench's `scaffold.patch_excludes`: names `_collect` refuses to ship to
            # the evaluator, so a scaffold's own files cannot be graded as the agent's fix.
            "scaffold": (None if self.scaffold is None else {
                "name": self.scaffold.name,
                "answer_excludes": sorted(self.scaffold_answer_excludes()),
            }),
            "injection": {
                "present": bool(injected), "chars": len(injected or ""),
                "sha256": (hashlib.sha256(injected.encode()).hexdigest()[:16]
                           if injected else None),
            },
            "spiral": {
                "guard": bool(run_kwargs.get("spiral_guard")),
                "envelope": run_kwargs.get("abort_envelope"),
                "thresholds": run_kwargs.get("spiral_thr"),
                "judge": run_kwargs.get("spiral_judge") is not None,
                "nudge_writer_llm": run_kwargs.get("spiral_nudge_writer") is not None,
                "nudge_budget": run_kwargs.get(
                    "spiral_nudge_budget",
                    1 if run_kwargs.get("spiral_nudge") else 0),
                # applied, not requested: on a guard without the parameter the request
                # is silently inert, and recording it as true would misdescribe the run.
                "never_abort": (bool(run_kwargs.get("spiral_never_abort"))
                                if guard_accepts("never_abort") else False),
                "guard_per_attempt": True,
            },
            "webbench": {
                "project": project,
                "evaluator_repo": self.repo,
                "evaluator_config": sess.config_path,
                "evaluator_log": sess.log_path,
                "evaluator_hash": sess.hash,
                "retry": self.retry,
                "playwright_workers": self.max_workers,
                "node": self.node,
            },
            "timeouts": {"task_s": self.task_timeout,
                         "verdict_s": self.verdict_timeout,
                         "start_s": self.start_timeout},
            "grading_source": f"@web-bench/{project} playwright suite (cumulative)",
        }
        cfg.update(self._effective_agent_config())
        with open(os.path.join(run_dir_path, "run_config.json"), "w",
                  encoding="utf-8") as fh:
            json.dump(cfg, fh, indent=2, default=str)

    def _effective_agent_config(self):
        """Per-lane parameters the shared config above cannot know, keyed by agent lane.

        The shared fields say which MODEL the CLI was given, not how it was reached: a lane
        pinned to a provider (every pi invocation is) bills to a fact that must survive in
        the artifact, or a campaign cannot tell two providers' runs apart afterwards. Empty
        on a lane whose invocation the shared fields already describe.
        """
        return {}


TASK_TEMPLATE = """You are a web developer working in the project directory {cwd}.

The project is built up over a sequence of tasks; every file already present is the result
of the previous tasks and is your starting point. Implement ONLY the task below.

<task>
{description}
</task>
{error_block}
Rules:
- Work only inside {cwd}. Edit the existing files and add new ones as the task requires.
- The project's dependencies are NOT installed here and its test suite is not available,
  so do not try to install packages, start a dev server, or run tests -- read the existing
  code to infer the conventions, framework and file layout, and write code that follows
  them.
- Keep the previous tasks working: a hidden suite re-checks every earlier task as well as
  this one.
- Do not create test files, notes, or scratch files; only the project's own source.
- When the task is implemented, stop.
"""

ERROR_TEMPLATE = """
Your previous attempt at this task FAILED its checks with:

<failure>
{error}
</failure>

Fix the cause and implement the task correctly.
"""


# The evaluator appends two response-FORMAT instructions to an `init` task, because its own
# reference agent answers with a markdown code block and has no other way to name the file
# it is creating. This harness answers with a file map -- the agent writes real files -- so
# the instructions describe a transport that is not in use, and following them would put a
# filename line inside the file's contents.
_INIT_FORMAT_LINES = (
    "Add filename after code block.",
    "The filename should appear on the line following the language specifier in your code "
    "block.",
)


def strip_transport_instructions(description):
    """Remove the evaluator's code-block formatting protocol from a task description."""
    kept = [ln for ln in description.splitlines()
            if ln.strip() not in _INIT_FORMAT_LINES]
    return "\n".join(kept).strip()


def build_prompt(task, injected, request, project, workspace="."):
    """Task prompt = the economizer's learned manual (if any) + the Web-Bench task.

    The description comes from the EVALUATOR's request, not the driver's task file: the
    evaluator is the authority on what it asked for, it decorates an `init` task with the
    project's existing-file list, and on a retry it supplies the previous attempt's
    failure -- all part of Web-Bench's contract.
    """
    description = strip_transport_instructions(
        (request.get("task") or task.get("problem_statement") or "").strip())
    err = (request.get("error") or "").strip()
    body = TASK_TEMPLATE.format(
        cwd=workspace, description=description,
        error_block=ERROR_TEMPLATE.format(error=err[:8000]) if err else "")
    return (injected.rstrip() + "\n\n" + body) if injected else body


class CopilotWebBenchRunner(WebBenchRunner):
    """AgentRunner: the GitHub Copilot CLI against Web-Bench, graded by Web-Bench's own
    evaluator.

    Web-Bench runs the agent on the HOST in a scratch workspace (no container), so this
    subclass is smaller than the SWE-bench one: only construction, the launch argv, and the
    accounting change. The evaluator session, workspace round-trip, spiral segments and
    file collection are inherited unchanged.

    Three things to know before comparing arms with the Claude runner:

      * **No turn cap.** Copilot has no `--max-turns`; `max_turns` is recorded but not
        enforced. The wall-clock `timeout` is the real bound -- and it must stay UNDER the
        evaluator's ~300s undici header timeout, or the whole stream's chain breaks, not
        just this task. That is why the default here is tighter than SWE-bench's.
      * **Tokens come from the debug log**, not the JSON stream (see te_harness.copilot).
        The per-segment figure reported back to the evaluator is the mined one.
      * **Auth is on-disk GitHub auth** (or the CLI's own BYOK provider), so there is no
        ANTHROPIC_API_KEY requirement.
    """

    def __init__(self, agent="copilot", model=None, repo=None, scaffold=None):
        self.agent = agent
        # 'auto' normalises to None: it is a routing directive, not a billable model id,
        # and recording it as one makes pricing hard-fail at the END of a paid rollout.
        self.model = copilot.normalize_model(model or os.environ.get("COPILOT_MODEL"))
        copilot.validate_priceable(self.model, self.agent)
        # Same rule as the Claude path: the optimizer is the agent's own model, and it is
        # RECORDED as that model, not as the "agent" label optimizer_call substitutes it
        # for -- so run_config.json names the cost basis the run actually used.
        if os.environ.get("TE_OPTIMIZER_MODEL"):
            raise RuntimeError(
                "TE_OPTIMIZER_MODEL is no longer honoured: the between-task optimizer "
                "runs on the agent's own model so mechanism overhead is priced on the "
                "same basis as the task rows. Unset it.")
        self.optimizer_model = self.model or "auto"
        self.effort_requested = (os.environ.get("TE_EFFORT_LEVEL")
                                 or os.environ.get("COPILOT_EFFORT_LEVEL") or "high")
        if self.effort_requested not in copilot.EFFORT_LEVELS:
            raise RuntimeError(f"TE_EFFORT_LEVEL={self.effort_requested!r} is not one of "
                               f"{sorted(copilot.EFFORT_LEVELS)}")
        # The router model rejects --effort and exits, so effort is only APPLIED when a
        # model is pinned. Recorded as null otherwise, because on `auto` the effort is
        # whatever the router chose -- not a controlled part of the cost basis.
        self.effort = (self.effort_requested
                       if copilot.effort_applies(self.model) else None)
        if self.effort is None:
            why = ("the launcher probed this model and the CLI rejected --effort"
                   if os.environ.get("TE_EFFORT_APPLIES") == "0"
                   else "the 'auto' router takes no effort level; pin COPILOT_MODEL "
                        "to a served model id to control it")
            _log(f"copilot: TE_EFFORT_LEVEL={self.effort_requested} NOT applied "
                 f"(model={self.model or 'auto'}, recorded as null) -- {why}.")
        self.copilot = copilot.require_install()      # host-only: no container seed here
        self.agent_bin = self.copilot
        self.protected_tools = copilot.PROTECTED_TOOLS
        # Copilot's own BYOK bills a custom provider instead of the subscription (see
        # copilot.provider_base) -- a different cost basis, so run_config.json names it.
        self.routing_base = copilot.provider_base()
        # Mechanism-call transport, same rule and same reason as the SWE-bench harness
        # (copilot.anthropic_optimizer_endpoint): the Messages API when the lane's BYOK
        # provider speaks it and so bills what its tasks bill, else the CLI. Kept in step
        # with that harness deliberately -- two transports for the same call would make the
        # two domains' overhead incomparable.
        self.optimizer_endpoint = copilot.anthropic_optimizer_endpoint()
        self.optimizer_transport = "api" if self.optimizer_endpoint else "cli"
        if self.optimizer_endpoint:
            _log(f"copilot: mechanism calls -> {self.optimizer_endpoint[0]} "
                 "(the BYOK provider, direct Messages API)")
            self._preflight_optimizer_endpoint()
        self.cli_version = copilot.cli_version(self.copilot)
        self.repo = os.path.realpath(repo) if repo else webbench_repo()
        self.node = node_bin()
        # Same seam as the Claude runner; see WEBBENCH_SCAFFOLDS.
        self.scaffold_name = scaffold or None
        self.scaffold = scaffolds_pkg.get(self.scaffold_name)
        if self.scaffold is not None:
            self.scaffold.preflight(self.scaffold_profile_for("/nonexistent"))
            _log(f"scaffold: {self.scaffold.name} (external baseline)")
        # 16384, matching every other runner: one cap for the mechanisms' calls across
        # both agents and both domains. A lower cap here alone would be a real hazard
        # rather than a tidiness point -- a cap too low truncates a judge's per-tool JSON
        # into an unparseable answer, which reads downstream as "no verdict" while still
        # billing the call.
        self.optimizer_max_tokens = int(os.environ.get("TE_OPTIMIZER_MAX_TOKENS", "16384"))
        # Under the evaluator's ~300s undici header timeout, for the chain-integrity reason
        # documented on the Claude agent: a segment that outlives it breaks the stream.
        self.task_timeout = webbench_task_timeout()
        self.retry = max(1, int(os.environ.get("TE_WEBBENCH_RETRY", "2")))
        self.max_workers = int(os.environ.get("TE_WEBBENCH_MAX_WORKERS", "4"))
        self.verdict_timeout = int(os.environ.get("TE_WEBBENCH_VERDICT_TIMEOUT", "1800"))
        self._init_stream_state()

    def _preflight_optimizer_endpoint(self):
        """Refuse the lane if its BYOK provider will not answer a mechanism call -- the
        SWE-bench harness's check, through the same shared helper and the same
        TE_OPTIMIZER_PREFLIGHT gate. Only reached on the API transport."""
        base, key, bearer = self.optimizer_endpoint
        preflight_optimizer_endpoint(
            base_url=base, api_key=key, bearer=bearer,
            configured_model=self.optimizer_model, label="copilot",
            remedy="Check COPILOT_PROVIDER_BASE_URL and the credential that goes with it.")

    def optimizer_call(self, prompt, model="agent"):
        if self.optimizer_endpoint:
            base, key, bearer = self.optimizer_endpoint
            return anthropic_optimizer_call(
                prompt, model=model, configured_model=self.optimizer_model,
                max_tokens=self.optimizer_max_tokens,
                api_key=key, bearer=bearer, base_url=base)
        return copilot.optimizer_call(
            prompt, binary=self.copilot,
            model=(model if model not in ("agent", "copilot") else self.model))

    # ---- one streamed agent segment ----------------------------------------------------
    def scaffold_profile_for(self, home):
        """Copilot's profile. Instructions and the hook spelling differ from Claude's, and
        the scaffold branches on `kind` for exactly that reason."""
        return scaffolds_pkg.AgentProfile(
            kind="copilot",
            home=home,
            instructions_file=".github/copilot-instructions.md",
            nav_tools=("view", "grep", "glob"),
            mcp_args=lambda cfg: [],
            patch_excludes=(".github/copilot-instructions.md", ".github/hooks"),
            bin_dir=self.scaffold_bin_dir(home))

    def scaffold_exec_env(self, run_dir_path):
        """Point `copilot plugin install` at the isolated config dir, not ~/.copilot."""
        return {"COPILOT_HOME": self.scaffold_copilot_home(run_dir_path)}

    # Copilot reads hooks from `$COPILOT_HOME/settings.json` -- NOT `$HOME/.claude/`, and
    # not `hooks.json` (on CLI 1.0.83 a `hooks.json` at that level is ignored, a
    # `settings.json` fires). The inherited Claude path names a file this CLI never reads,
    # so the path, the key and the entry shape are all overridden here.
    NET_GUARD_HOOK_KEY = "preToolUse"

    def net_guard_settings_path(self, home, run_dir_path):
        # The isolated COPILOT_HOME, which is also what `_segment` exports, so the file is
        # in the dir the agent will actually read. `home` is unused on this path.
        return os.path.join(self.scaffold_copilot_home(run_dir_path), "settings.json")

    def net_guard_hook_entry(self, command):
        """Copilot's entry shape: FLAT, matcher `bash` lower-case."""
        return {"matcher": "bash", "type": "command", "command": command}

    # The same three knobs as the guard, and for the same reason: this CLI keys the event
    # camelCase and takes a FLAT entry, so the inherited Claude name and shape would register
    # a hook it never fires. Delivery is Code Memory's only channel here, so a wrong key does not
    # degrade the arm -- it empties it, while the probe still passes.
    CODE_MEMORY_HOOK_KEY = "postToolUse"

    def prepare_agent_home(self, home):
        """Link the per-task HOME's package cache to the real one before installing.

        The scaffold's install runs `copilot plugin install` under the per-task `$HOME`
        (rtk passes it explicitly), and the CLI keeps a ~143MB package cache at
        `$HOME/.cache/copilot`. Without this the cache is re-downloaded into every
        task-run's throwaway home -- measured 143MB per run dir, which over one Web-Bench
        arm is hundreds of GB and one package download per task, and fails outright on a
        host with no network to the package host. Symlinking reuses the real cache exactly
        as an unscaffolded run does, while everything else about the home stays per-task.
        """
        real = os.path.join(os.path.expanduser("~"), ".cache", "copilot")
        if not os.path.isdir(real):
            return
        cache = os.path.join(home, ".cache")
        os.makedirs(cache, exist_ok=True)
        link = os.path.join(cache, "copilot")
        if not os.path.exists(link):
            try:
                os.symlink(real, link)
            except OSError as e:                       # non-fatal: costs disk, not the run
                _log(f"could not link the copilot package cache ({e}); "
                     f"it will be re-downloaded into {cache}")

    def scaffold_copilot_home(self, run_dir_path):
        """An ISOLATED `COPILOT_HOME` for a task-run, seeded with the real auth.

        This is the one place a Web-Bench run could damage the operator's machine.
        Unlike the Claude segment, this runner deliberately does NOT relocate `$HOME` --
        Copilot keeps a ~170MB package cache under `$HOME/.cache/copilot` that a fresh HOME
        would orphan every task. But both things that register a hook write into
        `COPILOT_HOME` (default `~/.copilot`): `copilot plugin install` for rtk, and the
        net guard's `settings.json`. Run as-is, either would land in the operator's REAL
        config and stay there after the sweep.

        `COPILOT_HOME` is a separate knob from `$HOME`, so only that is pointed at a
        per-task dir, with the small auth/config files copied in (the 29MB of
        `session-state` is disposable). The package cache stays where it is.

        Used on **every** arm, not only scaffolded ones -- the net guard is unconditional,
        so there is no arm that leaves this dir untouched. (The name says scaffold, but the
        net guard writes here too.)
        """
        dest = os.path.join(run_dir_path, ".copilot-home")
        if os.path.isdir(dest):
            return dest
        os.makedirs(dest, exist_ok=True)
        src = copilot.copilot_config()
        for name in ("config.json", "settings.json", "mcp-config.json"):
            path = os.path.join(src, name)
            if os.path.isfile(path):
                shutil.copy2(path, os.path.join(dest, name))
        return dest

    def _segment(self, workspace, prompt, transcript_fh, exclude_tools, max_turns, guard):
        """Run `copilot -p` once in `workspace`. Returns a usage dict (not a Claude
        `result` event). `max_turns` is accepted and ignored -- Copilot has no turn cap."""
        # Per-segment log dir: the miner sums every *.log it finds, so segments must not
        # share one or the second segment would re-count the first's usage.
        seg = getattr(guard, "segment", 0)
        logdir = os.path.join(os.path.dirname(workspace),
                              f".copilot-runlog-{os.path.basename(workspace)}-{seg}")
        os.makedirs(logdir, exist_ok=True)

        argv = copilot.build_argv(prompt, log_dir=logdir, model=self.model,
                                  effort=self.effort, exclude_tools=exclude_tools)
        argv[0] = self.copilot
        env = dict(os.environ)
        # HOME is deliberately NOT relocated the way the Claude segment relocates it.
        # Copilot keeps its ~170MB package cache under $HOME/.cache/copilot and its auth
        # under $HOME/.copilot; a fresh HOME per task would orphan both -- re-downloading
        # the cache every task, and failing outright on a box with no network to the
        # package host. Nothing is written into the workspace either way (the CLI keeps its
        # state in $HOME, not cwd), and `.copilot` is in _SKIP_DIRS as a belt-and-braces
        # guard in case a future version drops something there.
        env.update(copilot.run_env())
        # COPILOT_HOME is redirected to a per-task dir on EVERY arm, and it must be the
        # SAME dir the installs wrote to (scaffold_exec_env, net_guard_settings_path) or
        # the agent would look for its hooks somewhere they were never registered. $HOME is
        # deliberately left alone so the ~170MB package cache under $HOME/.cache/copilot is
        # not orphaned per task.
        #
        # Unconditional, not scaffold-only: the net guard applies to every arm and needs a
        # hook in this file, and writing one into the operator's REAL ~/.copilot -- then
        # leaving it there after the sweep -- is exactly the damage this isolation exists
        # to prevent. It is also one fewer behavioural difference between the arms.
        env["COPILOT_HOME"] = self.scaffold_copilot_home(os.path.dirname(workspace))
        # A scaffold installs its binary into the per-task bin dir, and on this lane the
        # AGENT's own shell has to find it -- not just the install step. rtk's hook rewrites
        # `ls -la` into `rtk ls -la` and hands that back to the CLI to run, so a bin dir
        # missing from PATH means every rewritten call dies `rtk: command not found`. That is
        # not a silent no-op: the agent retries against the failing command, many shell
        # calls for one `ls`, and the task's cost multiplies. Harmless and empty with no
        # scaffold. $HOME is still deliberately left alone (the package cache above).
        env["PATH"] = os.pathsep.join(
            [self.scaffold_bin_dir(self.agent_home(os.path.dirname(workspace))),
             env.get("PATH", "")])

        proc = subprocess.Popen(argv, cwd=workspace, env=env, stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                text=True, bufsize=1, start_new_session=True)
        stream_lines, stopped = [], False
        deadline = time.time() + self.task_timeout
        for line in proc.stdout:
            line = line.strip()
            if not line:
                continue
            transcript_fh.write(line + "\n")
            transcript_fh.flush()
            stream_lines.append(line)
            if guard is not None and guard.monitor(line):
                stopped = True
                break
            if time.time() > deadline:
                _log("webbench copilot segment hit TE_TASK_TIMEOUT; stopping the agent")
                stopped = True
                break

        if stopped:
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
                time.sleep(2)
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
            proc.kill()
        try:
            proc.wait(timeout=60)
        except subprocess.TimeoutExpired:
            proc.kill()
        err = (proc.stderr.read() or "")[-600:]

        # Same reasoning as the SWE-bench runner: a refused configuration is not a task
        # failure, it is a launch error that happens to surface late.
        bad = copilot.fatal_config_error(err)
        if bad:
            raise RuntimeError(
                f"copilot refused this configuration: {bad}\n"
                f"  model={self.model!r} effort={self.effort!r}\n"
                "  fix COPILOT_MODEL / TE_EFFORT_LEVEL.")

        log_text = copilot.read_log_dir(logdir)
        usage = copilot.row_usage("\n".join(stream_lines), log_text)
        if err.strip() and not usage.get("num_turns"):
            _log(f"webbench copilot stderr: {err.strip()[:300]}")
        usage["_debug_log"] = log_text
        return usage

    # ---- accounting hooks ---------------------------------------------------------------
    def _merge_segments(self, a, b):
        merged = copilot.merge_usage(a, b)
        merged["_debug_log"] = (a or {}).get("_debug_log", "") + (b or {}).get("_debug_log", "")
        return merged

    def _segment_usage(self, result):
        return {k: (result or {}).get(k) or 0
                for k in ("input_tokens", "cache_read_input_tokens",
                          "cache_creation_input_tokens", "output_tokens")}

    def _row_from_segment(self, result):
        row = dict(result or {})
        row.setdefault("is_error", False)
        row.setdefault("cost_usd_vendor", None)
        # Same degradation predicate the SWE-bench Copilot runner sets, so one filter
        # covers every row this harness writes. Copilot needs no _UsageRecovery: it mines
        # its log dir AFTER the kill, so a guard stop costs it nothing.
        src = row.get("tokens_source")
        row["usage_incomplete"] = src is not None and src != "debug_log"
        row["output_tokens_missing"] = row.get("output_tokens") is None
        row["num_turns_recovered"] = False
        if row["usage_incomplete"]:
            row.setdefault("usage_incomplete_reason", f"tokens_source={src}")
        return row

    def run_task(self, task, *, arm, injected, exclude_tools, run_dir_path, **run_kwargs):
        row, out_dir = super().run_task(
            task, arm=arm, injected=injected, exclude_tools=exclude_tools,
            run_dir_path=run_dir_path, **run_kwargs)
        # Same filename SWE-bench writes, so trace.parse_catalog(run_dir, 'copilot') works
        # identically on both domains -- without it the untooling judge sees empty
        # descriptions, drops nothing, and still bills for the call.
        log_text = row.pop("_debug_log", "")
        if log_text:
            try:
                with open(os.path.join(out_dir, "copilot_debug.log"), "w",
                          encoding="utf-8") as fh:
                    fh.write(log_text)
            except OSError as e:
                _log(f"could not save copilot_debug.log: {e}")
        return row, out_dir




class PiWebBenchRunner(WebBenchRunner):
    """AgentRunner: the pi coding agent against Web-Bench, graded by Web-Bench's evaluator.

    pi runs on the HOST like the other two Web-Bench lanes, so the evaluator session,
    workspace round-trip and file collection are inherited unchanged. What this subclass
    owns is the three things that are pi's alone:

      * **The launch.** `pi -p --mode json --no-session --agent-dir <per-task>`, with the
        provider and model PINNED (a pi row's cost basis is the id the CLI billed) and
        `--thinking` carrying TE's effort knob. The Code Memory lane drops `--no-session` and
        names `PI_SESSION_FILE` per attempt, so the transcript it folds is the one pi wrote.
      * **The hooks.** pi has no settings-file hook: its seam is an EXTENSION whose
        `tool_call` can block a call and whose `tool_result` can rewrite the result. The
        harness's guard and Code Memory channel are relayed through
        `guards/pi_hooks.mjs`, so the definitions of "reads the answer key" and "what does
        this call bring" stay the ones the other lanes use.
      * **The accounting.** `--mode json` reports usage AND the vendor's own cost per turn,
        so `tokens_source` is `json_stream` and `cost_usd_vendor` is the provider's figure
        rather than an estimate from a price table.

    What this lane does NOT host yet, said plainly so an arm cannot be read as measured:
    the spiral guard (`_make_guard` refuses instead of running inert) and external
    scaffolds (`rtk`/`repomap` need a per-agent hook file pi does not have).
    """

    def __init__(self, agent="pi", model=None, repo=None, scaffold=None):
        self.agent = agent
        # Checked FIRST, before any credential, catalog or checkout work: what this lane can
        # host is not a function of its endpoint. rtk and the repository map register a
        # per-agent hook file; pi's seam is an extension, so a scaffold arm here would run
        # NATIVE and file its rows under the scaffold's name -- a wrong number, not a crash.
        if scaffold is not None or os.environ.get("TE_SCAFFOLD"):
            raise RuntimeError(
                "no pi lane hosts an external scaffold: rtk and the repository map "
                "register a per-agent hook file, and pi's seam is an extension. Pass no "
                "scaffold, or add the scaffold as an extension first.")
        self.model = pi.normalize_model(model or os.environ.get("TE_PI_MODEL")
                                        or os.environ.get("MODEL"))
        pi.validate_priceable(self.model, self.agent)
        if os.environ.get("TE_OPTIMIZER_MODEL"):
            raise RuntimeError(
                "TE_OPTIMIZER_MODEL is no longer honoured: the between-task optimizer "
                "runs on the agent's own model so mechanism overhead is priced on the "
                "same basis as the task rows. Unset it.")
        self.provider = pi.provider_for(self.model)
        self.optimizer_model = self.model
        self.effort_requested = (os.environ.get("TE_EFFORT_LEVEL")
                                 or os.environ.get("PI_THINKING_LEVEL") or "high")
        if self.effort_requested not in pi.EFFORT_LEVELS:
            raise RuntimeError(f"TE_EFFORT_LEVEL={self.effort_requested!r} is not one of "
                               f"{sorted(pi.EFFORT_LEVELS)}")
        self.effort = self.effort_requested if pi.effort_applies(self.model) else None
        self.pi = pi.require_install()
        self.agent_bin = self.pi
        self.protected_tools = pi.PROTECTED_TOOLS
        self.routing_base = f"pi:{self.provider}"
        self.optimizer_transport = "cli"
        self.cli_version = pi.cli_version(self.pi)
        self.repo = os.path.realpath(repo) if repo else webbench_repo()
        self.node = node_bin()
        self.scaffold = None
        self.scaffold_name = None
        self.optimizer_max_tokens = int(os.environ.get("TE_OPTIMIZER_MAX_TOKENS", "16384"))
        self.task_timeout = webbench_task_timeout()
        self.retry = max(1, int(os.environ.get("TE_WEBBENCH_RETRY", "2")))
        self.max_workers = int(os.environ.get("TE_WEBBENCH_MAX_WORKERS", "4"))
        self.verdict_timeout = int(os.environ.get("TE_WEBBENCH_VERDICT_TIMEOUT", "1800"))
        self._guard_path = None
        self._code_memory_socket = None
        self._init_stream_state()

    # ---- the per-task config dir ---------------------------------------------------------
    def agent_home(self, run_dir_path):
        """pi's config dir (settings, extensions, auth) for THIS task-run."""
        return pi.agent_dir(run_dir_path)

    def prepare_agent_home(self, home):
        """Seed the isolated agent dir with the operator's AUTH, and nothing else.

        `--agent-dir` means the child reads settings, extensions and credentials from this
        directory. Without the credential files every task would fail its first request,
        which reads downstream as `resolved: false` -- a run that looks like a bad model
        instead of a lane that never authenticated. Only the two small auth/config files are
        copied: the operator's settings (model preferences, extensions) must NOT travel with
        them, or the lane's pinned model and empty tool surface would be overridden.
        """
        os.makedirs(home, exist_ok=True)
        real = os.path.expanduser(os.environ.get("PI_AGENT_DIR") or "~/.pi/agent")
        for name in ("auth.json", "models.json"):
            src = os.path.join(real, name)
            dst = os.path.join(home, name)
            if os.path.isfile(src) and not os.path.exists(dst):
                shutil.copy2(src, dst)

    # ---- the network guard, as an extension ----------------------------------------------
    def _extension_path(self):
        return os.path.join(os.path.dirname(net_guard.__file__), "pi_hooks.mjs")

    def net_guard_settings_path(self, home, run_dir_path):
        """Nothing to write: the guard is the extension file, wired by `_segment`."""
        return os.path.join(home, "te_hooks.json")

    def _install_net_guard(self, home, run_dir_path=None):
        """Arm the extension, or stop the series: True only when it would block this agent.

        Three things can be wrong and all three are checked, because none is visible from a
        `net_guard_blocks: 0` row: the extension file can be missing, it can fail to parse
        (pi then loads nothing and runs on), and the guard script can stop refusing. What
        this cannot prove is that pi LOADS the extension in `-e` -- only a live call that
        attempts a fetch does, which is why the gate's own probe is a fetch-shaped command
        and not a claim.

        A failure raises `NetGuardNotArmed` rather than returning False: an unguarded row
        grades an agent that could read the benchmark's own spec, so there is nothing worth
        running. `run_task` calls this before the first attempt, so the command never
        launches and the series stops here with the reason.
        """
        self.prepare_agent_home(home)
        path = self._extension_path()
        self._guard_path = path if os.path.isfile(path) else None
        if self._guard_path is None:
            raise NetGuardNotArmed(
                f"pi: the answer-key guard extension is missing ({path}), so every task of "
                f"this series would run unguarded. Stopping the series: restore "
                f"te_harness/guards/pi_hooks.mjs before running a pi lane.")
        try:
            check = subprocess.run(["node", "--check", self._guard_path],
                                   capture_output=True, text=True, timeout=60)
        except (OSError, subprocess.TimeoutExpired) as e:
            raise NetGuardNotArmed(
                f"pi: the answer-key guard extension could not be checked "
                f"({type(e).__name__}: {e}), so this series would run unguarded. "
                f"Stopping it: check the node install the lane uses.") from e
        if check.returncode != 0:
            raise NetGuardNotArmed(
                f"pi: the answer-key guard extension does not parse "
                f"({(check.stderr or '').strip()[:200]}), so pi would load nothing and run "
                f"on. Stopping the series.")
        if not self._verify_net_guard(home):
            raise NetGuardNotArmed(
                "pi: the answer-key guard is installed but did NOT refuse its probe, so the "
                "extension is not blocking fetches. Stopping the series rather than grading "
                "tasks an agent could answer from the benchmark's own spec.")
        return True

    def _verify_net_guard(self, home):
        """Feed the guard its probe, in the payload the extension relays."""
        probe = json.dumps({"tool_name": "bash",
                            "tool_input": {"command": self.NET_GUARD_PROBE}})
        env = dict(os.environ)
        env[net_guard.LOG_ENV] = self._net_guard_log(home)
        try:
            r = subprocess.run([sys.executable, net_guard.__file__], input=probe,
                               capture_output=True, text=True, timeout=60, env=env)
        except Exception as e:                                          # noqa: BLE001
            _log(f"pi net guard verify FAILED ({type(e).__name__}: {e}) -- row runs UNGUARDED")
            return False
        try:
            os.remove(self._net_guard_log(home))
        except OSError:
            pass
        if r.returncode != 2:
            _log(f"pi net guard installed but did NOT refuse its probe (rc={r.returncode}) "
                 f"-- row runs UNGUARDED")
            return False
        return True

    # ---- the Code Memory channel, through the same extension -------------------------------
    def _open_code_memory_channel(self, after_tool, home, run_dir_path):
        """Start the channel, or stop the series when this ARM has Code Memory to deliver.

        The inherited rule -- a task whose registration failed still runs, costing the task
        instead of the stream -- is what a Code Memory arm must not do here: `injected: 0` on
        a channel that never existed and on a task where nothing applied are the same
        number, and the first is a delivery failure. So a Code Memory task with no armed
        channel raises; an arm with no Code Memory (`after_tool is None`) opens nothing and
        keeps its historical behaviour.
        """
        channel, installed = super()._open_code_memory_channel(after_tool, home, run_dir_path)
        if after_tool is not None and channel is None:
            raise CodeMemoryChannelNotArmed(
                "pi: the Code Memory channel for this series could not be armed (the hook "
                "relay did not answer its probe), so this arm would deliver nothing. This "
                "is a delivery failure, not an absence of applicable Code Memory: stopping "
                "the series.")
        return channel, installed

    def _register_code_memory_hook(self, home, run_dir_path, channel):
        """Record the socket `_segment` hands the extension, then prove the relay answers.

        No settings file on this lane: `tool_result` in `pi_hooks.mjs` is what carries the
        call, and the probe runs the very script that handler spawns -- so a channel that
        cannot answer is caught here rather than showing up as a silent `injected: 0`.
        """
        self._code_memory_socket = channel.path
        return channel.probe(sys.executable)

    # ---- one streamed agent segment ------------------------------------------------------
    def _segment(self, workspace, prompt, transcript_fh, exclude_tools, max_turns, guard):
        """Run `pi -p` once in `workspace`; returns the parsed usage dict.

        `max_turns` is accepted and ignored: pi has no turn cap on this surface, so the
        wall-clock `task_timeout` is the real bound (same rule as the Copilot lane, and it
        must stay under the evaluator's ~300 s undici header timeout).
        """
        home = self.agent_home(os.path.dirname(workspace))
        self.prepare_agent_home(home)
        extensions = [self._guard_path] if self._guard_path else []
        if self._code_memory_socket:
            # The same extension file carries both handlers; adding it twice would be two
            # relays and a doubled block count.
            if not extensions:
                extensions = [os.path.join(os.path.dirname(net_guard.__file__), "pi_hooks.mjs")]
        session_file = getattr(transcript_fh, "session_file", None)
        argv = pi.build_argv(prompt, binary=self.pi, agent_dir_path=home, model=self.model,
                             provider=self.provider, thinking=self.effort,
                             exclude_tools=[t for t in (exclude_tools or [])
                                            if t not in self.protected_tools],
                             extensions=extensions, persist=bool(session_file))
        extra = {}
        if session_file:
            # pi writes this attempt's session ITSELF, here: what the fold reads is the agent's
            # own recording of the tree it ran in, never a reconstruction of its event stream.
            extra["PI_SESSION_FILE"] = session_file
        if self._guard_path:
            extra["TE_PI_NET_GUARD"] = net_guard.__file__
            extra["TE_PI_NET_GUARD_LOG"] = self._net_guard_log(home)
        if self._code_memory_socket:
            extra["TE_PI_CODE_MEMORY"] = os.path.join(
                os.path.dirname(net_guard.__file__), "code_memory_hook.py")
            extra["TE_PI_CODE_MEMORY_SOCKET"] = self._code_memory_socket
        env = pi.run_env(extra)

        proc = subprocess.Popen(argv, cwd=workspace, env=env, stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                text=True, bufsize=1, start_new_session=True)
        stream_lines, stopped, stop_reason = [], False, ""
        deadline = time.time() + self.task_timeout
        for line in proc.stdout:
            line = line.strip()
            if not line:
                continue
            transcript_fh.write(line + "\n")
            transcript_fh.flush()
            stream_lines.append(line)
            if guard is not None and guard.monitor(line):
                stopped, stop_reason = True, "the spiral guard"
                break
            if time.time() > deadline:
                _log("webbench pi segment hit TE_TASK_TIMEOUT; stopping the agent")
                stopped, stop_reason = True, f"TE_TASK_TIMEOUT ({self.task_timeout}s)"
                break
        if stopped:
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
                time.sleep(2)
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
            proc.kill()
        try:
            proc.wait(timeout=60)
        except subprocess.TimeoutExpired:
            proc.kill()
        err = (proc.stderr.read() or "")[-600:]

        bad = pi.fatal_config_error(err)
        if bad:
            raise RuntimeError(
                f"pi refused this configuration: {bad}\n"
                f"  model={self.model!r} provider={self.provider!r} "
                f"thinking={self.effort!r}\n"
                "  fix MODEL / TE_PI_PROVIDER / TE_EFFORT_LEVEL.")
        usage = pi.parse_stream(stream_lines)
        # An interrupted segment is a LOWER BOUND, never a complete figure: this is the
        # diagnostic that rides the row instead of a silent zero (see pi.segment_diagnostic).
        reason = pi.segment_diagnostic(usage, stopped=stop_reason, returncode=proc.returncode)
        if reason:
            usage["usage_incomplete"] = True
            usage["usage_incomplete_reason"] = reason
        if err.strip() and not usage.get("num_turns"):
            _log(f"webbench pi stderr: {err.strip()[:300]}")
        return usage

    def _merge_segments(self, a, b):
        return pi.merge_usage(a, b)

    def _segment_usage(self, result):
        return {k: (result or {}).get(k) or 0
                for k in ("input_tokens", "cache_read_input_tokens",
                          "cache_creation_input_tokens", "output_tokens")}

    def _row_from_segment(self, result):
        row = dict(result or {})
        row.setdefault("is_error", False)
        row.setdefault("cost_usd_vendor", None)
        # Every other lane's row carries this, and the aggregator/compare scripts read it:
        # leaving it null on pi alone would make a pi cell drop out of any total that uses it.
        if row.get("tokens_total") is None:
            row["tokens_total"] = sum(int(row.get(k) or 0) for k in (
                "input_tokens", "cache_read_input_tokens",
                "cache_creation_input_tokens", "output_tokens"))
        # `parse_stream` and `_segment` flag a partial or interrupted accounting; OR rather
        # than overwrite, so a complete `tokens_source` cannot erase that lower-bound state.
        src = row.get("tokens_source") or "json_stream"
        row["usage_incomplete"] = bool(row.get("usage_incomplete")) or src != "json_stream"
        if row["usage_incomplete"] and not row.get("usage_incomplete_reason"):
            row["usage_incomplete_reason"] = f"tokens_source={src}"
        row["output_tokens_missing"] = row.get("output_tokens") is None
        row["num_turns_recovered"] = False
        return row

    # ---- the effective configuration, as recorded in run_config.json ----------------------
    def _effective_agent_config(self):
        """The provider and binary the CLI was ACTUALLY pinned to, plus the effort applied.

        The shared `run_config.json` fields name the model and the effort; a pi row bills to
        the provider as well, and on the DeepSeek lane the model id names no vendor, so
        nothing else in the artifact says what the run was billed to.
        """
        return {"pi": {"binary": self.pi, "cli_version": self.cli_version,
                        "provider": self.provider, "model": self.model,
                        "thinking": self.effort}}

    # ---- the mechanisms' own calls --------------------------------------------------------
    def optimizer_call(self, prompt, model="agent"):
        """One between-task proposer / judge / nudge-writer call on the lane's own model.

        Same contract as the other lanes -- `(text, effective_tokens)` -- so the mechanisms
        and the ledger need no pi special-case, and a pi cell's overhead is priced on the
        same scale as its task rows. Tool-less and context-file-less (see `pi.call`), for
        the same two reasons the Copilot path is: it must not read whatever repo the
        orchestrator sits in, and a proposer that could read the testbed would leak task
        content into the between-task manual. Never raises: a transport failure returns
        ("", None), which the mechanisms read as "no verdict".
        """
        usage_home = os.path.join(tempfile.gettempdir(), f"te-pi-optimizer-{os.getpid()}")
        self.prepare_agent_home(usage_home)
        text, usage = pi.call(prompt, binary=self.pi, agent_dir_path=usage_home,
                              model=self.model, provider=self.provider,
                              thinking=self.effort, timeout=self.verdict_timeout)
        try:
            from .swebench import _log_optimizer_call
            _log_optimizer_call(self.model, prompt, text, usage or {})
        except Exception:                                               # noqa: BLE001
            pass
        if not usage or not usage.get("num_turns"):
            # No completed turn means no measurement: `None`, the mechanisms' "unknown", and
            # never 0 -- which would enter the ledger as a free proposer call.
            return text, None
        rec = dict(usage, agent=self.agent, model=self.model)
        return text, pricing.effective_tokens(rec)


class VibeWebBenchRunner(WebBenchRunner):
    """Native Vibe on Web-Bench; baseline, micro-skills and Code Memory arms.

    Spiral and external scaffolds are refused until their Vibe seams are implemented.
    The evaluator, workspaces, grades and cross-task lifecycle are shared unchanged.
    """

    def __init__(self, agent="vibe", model=None, repo=None, scaffold=None):
        if scaffold or os.environ.get("TE_SCAFFOLD"):
            raise RuntimeError("Vibe does not support external benchmark scaffolds yet")
        if os.environ.get("TE_OPTIMIZER_MODEL"):
            raise RuntimeError("Vibe optimizer must use the task's own model; unset TE_OPTIMIZER_MODEL")
        self.agent = agent
        self.model = vibe.normalize_model(model or os.environ.get("MODEL"))
        self.provider = "mistral"
        self.optimizer_model = self.model
        self.effort = os.environ.get("TE_EFFORT_LEVEL", "high")
        if self.effort not in ("off", "low", "medium", "high", "xhigh", "max"):
            raise RuntimeError(f"Unsupported Vibe thinking level: {self.effort!r}")
        self.agent_bin, self.cli_version = vibe.require_install()
        self.api_key = vibe.resolve_api_key(self.agent_bin)
        self.protected_tools = vibe.PROTECTED_TOOLS
        # The base this lane actually WROTE into the isolated config: the pinned Mistral
        # endpoint unless the local pilot pointed Vibe at its loopback provider (#93), and
        # recorded as written so a row cannot claim a route it did not take.
        self.routing_base = vibe.api_base()
        self.optimizer_transport = "vibe-cli"
        self.source_identity = vibe.source_identity()
        self.repo = os.path.realpath(repo) if repo else webbench_repo()
        self.node = node_bin()
        self.scaffold = self.scaffold_name = None
        self.optimizer_max_tokens = int(os.environ.get("TE_OPTIMIZER_MAX_TOKENS", "16384"))
        self.task_timeout = webbench_task_timeout()
        self.retry = max(1, int(os.environ.get("TE_WEBBENCH_RETRY", "2")))
        self.max_workers = int(os.environ.get("TE_WEBBENCH_MAX_WORKERS", "4"))
        self.verdict_timeout = int(os.environ.get("TE_WEBBENCH_VERDICT_TIMEOUT", "1800"))
        self._code_memory_socket = None
        self._init_stream_state()

    def agent_home(self, run_dir_path):
        return os.path.join(run_dir_path, ".vibe-home")

    def prepare_agent_home(self, home):
        vibe.write_config(home, self.model)

    def _write_hooks(self, home):
        self.prepare_agent_home(home)
        script = os.path.join(os.path.dirname(net_guard.__file__), "vibe_hook.py")
        import shlex
        command = " ".join(shlex.quote(p) for p in (sys.executable, script))
        Path(home, "hooks.toml").write_text("".join(
            f'[[hooks]]\nname = "te-benchmark-{kind}"\ntype = "{kind}"\n'
            f'command = {json.dumps(command)}\n'
            for kind in ("pre_tool", "post_tool")), encoding="utf-8")

    def _install_net_guard(self, home, run_dir_path=None):
        self._write_hooks(home)
        script = os.path.join(os.path.dirname(net_guard.__file__), "vibe_hook.py")
        check = subprocess.run([sys.executable, script], input=json.dumps({
            "hook_event_name": "pre_tool", "tool_name": "bash",
            "tool_input": {"command": self.NET_GUARD_PROBE}}),
            capture_output=True, text=True, timeout=30)
        if check.returncode or json.loads(check.stdout).get("decision") != "deny":
            raise RuntimeError("Vibe answer-key guard failed its probe; refusing the benchmark")
        return True

    def _open_code_memory_channel(self, after_tool, home, run_dir_path):
        channel, installed = super()._open_code_memory_channel(after_tool, home, run_dir_path)
        if after_tool is not None and channel is None:
            raise CodeMemoryChannelNotArmed(
                "vibe: the Code Memory hook did not answer its probe. Stopping the series.")
        return channel, installed

    def _register_code_memory_hook(self, home, run_dir_path, channel):
        self._code_memory_socket = channel.path
        self._write_hooks(home)
        return channel.probe(sys.executable)

    def _make_guard(self, run_kwargs):
        if run_kwargs.get("spiral_guard"):
            raise RuntimeError("Vibe spiral arms need a streaming guard adapter; use baseline, "
                               "inject-only, code-memory-only or code-memory-microskills")
        return None

    def run_task(self, task, *, arm, code_memory_after_tool=None, **kwargs):
        if arm not in ("baseline", "baseline-low", "baseline-medium", "inject-only",
                       "code-memory-only", "code-memory-microskills"):
            raise RuntimeError(f"Vibe benchmark arm {arm!r} is not implemented")
        self._last_native_session = None
        row, out_dir = super().run_task(task, arm=arm, code_memory_after_tool=code_memory_after_tool,
                                       **kwargs)
        if code_memory_after_tool is not None and self._last_native_session:
            row["code_memory_observed_transcript"] = self._last_native_session
        return row, out_dir

    def _write_run_config(self, run_dir_path, task, arm, injected, exclude_tools,
                          max_turns, run_kwargs, sess, project):
        super()._write_run_config(run_dir_path, task, arm, injected, exclude_tools,
                                  max_turns, run_kwargs, sess, project)
        path = Path(run_dir_path, "run_config.json")
        cfg = json.loads(path.read_text())
        from tokeneconomizer import api_pricing
        cfg["api_pricing"] = {"provider": self.provider, "model": self.model,
                              "rates_per_million": api_pricing.MISTRAL_RATES[self.model],
                              "source": api_pricing.SOURCE, "verified_on": api_pricing.VERIFIED_ON,
                              "basis": "mistral_standard_api_reference"}
        cfg["source_code"] = self.source_identity
        # The base method records Claude's web tools; state Vibe's actual mask.
        cfg["tools"]["excluded_applied"] = list(dict.fromkeys(
            [t for t in exclude_tools or [] if t not in self.protected_tools]
            + ["web_search", "web_fetch", "task", "run_subagent"]))
        path.write_text(json.dumps(cfg, indent=2), encoding="utf-8")

    def _record_export(self, run_dir_path, data):
        """Copy the CLI's own end-of-run record beside the task's trace: one line per invocation.

        Vibe writes no `result` line into the trace it exports, so the comparative protocol's
        terminal for this lane is the `outcome` Vibe itself states in `export.json` (its closed
        `RunOutcome` taxonomy). The line is copied from that file, never synthesised: a run the
        harness had to kill leaves no export, so it attests no finished conversation.
        """
        keys = ("session_id", "outcome", "exit_code", "stop_reason", "steps",
                "started_at", "ended_at")
        line = {k: data.get(k) for k in keys if k in data}
        os.makedirs(run_dir_path, exist_ok=True)
        with open(os.path.join(run_dir_path, comparative.EXPORT_TRACE), "a",
                  encoding="utf-8") as fh:
            fh.write(json.dumps(line, ensure_ascii=False) + "\n")

    def _segment(self, workspace, prompt, transcript_fh, exclude_tools, max_turns, guard):
        home = self.agent_home(os.path.dirname(workspace))
        self.prepare_agent_home(home)
        # A record with a NATIVE export (Vibe) hands its exact attested directory here; the
        # mkdtemp below is the non-attested path, and the only one Pi and Claude take.
        native_session = getattr(transcript_fh, "native_session", None)
        output = (os.path.dirname(native_session) if native_session
                  else tempfile.mkdtemp(prefix="vibe-export-", dir=os.path.dirname(workspace)))
        # The hook gets its task socket and log through environment, not the config.
        env = vibe.run_env(home)
        env["MISTRAL_API_KEY"] = self.api_key
        env[net_guard.LOG_ENV] = self._net_guard_log(home)
        if self._code_memory_socket:
            env["TE_VIBE_CODE_MEMORY_SOCKET"] = self._code_memory_socket
        result, export = vibe.invoke(
            prompt, binary=self.agent_bin, home=home, model=self.model, workspace=workspace,
            output_dir=output, timeout=self.task_timeout, max_turns=max_turns,
            thinking=self.effort, exclude_tools=exclude_tools, env=env)
        from tokeneconomizer.trace.vibe import to_claude
        native = os.path.join(output, "session")
        self._last_native_session = native
        converted = to_claude(native, os.path.join(output, "trace.jsonl"))
        if converted is None:
            raise RuntimeError(f"Vibe exported no readable trajectory: {output}")
        transcript_fh.write(Path(converted).read_text(encoding="utf-8"))
        transcript_fh.flush()
        # The invocation ended, and Vibe said how: file that beside the trace, so the task can
        # be attested as one conversation with a terminal rather than a start with no end.
        self._record_export(os.path.dirname(workspace), export)
        return result

    def _segment_usage(self, result):
        return {k: (result or {}).get(k) or 0 for k in (
            "input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens", "output_tokens")}

    def _row_from_segment(self, result):
        return dict(result or {}, cost_usd_vendor=None)

    def _merge_segments(self, a, b):
        row = dict(b)
        for key in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens",
                    "output_tokens", "tokens_total", "num_turns", "n_api_calls"):
            row[key] = (a.get(key) or 0) + (b.get(key) or 0)
        from tokeneconomizer import api_pricing
        row["api_cost_estimate"] = api_pricing.estimate(row, self.model)
        return row

    def optimizer_call(self, prompt, model="agent"):
        from .swebench import _log_optimizer_call
        with tempfile.TemporaryDirectory(prefix="te-vibe-optimizer-") as root:
            home = os.path.join(root, "vibe")
            self.prepare_agent_home(home)
            usage, data = vibe.invoke(
                prompt, binary=self.agent_bin, home=home, model=self.model, workspace=root,
                output_dir=os.path.join(root, "export"), timeout=self.verdict_timeout,
                max_turns=1, thinking=self.effort, no_tools=True,
                env=dict(vibe.run_env(home), MISTRAL_API_KEY=self.api_key))
            from tokeneconomizer.trace.vibe import messages
            native = os.path.join(root, "export", "session")
            text = "\n".join(
                b.get("text", "") for entry in messages(native)
                if entry.get("message", {}).get("role") == "assistant"
                for b in entry["message"].get("content", []) if b.get("type") == "text")
            _log_optimizer_call(self.model, prompt, text, usage)
            return text, pricing.effective_tokens(dict(usage, model=self.model, agent=self.agent))


class DockerVibeWebBenchRunner(VibeWebBenchRunner):
    """The Web-Bench lane with its agent, its plugin and its evaluator inside Docker (#146).

    Same benchmark, same attempt rules, same evaluator protocol -- but nothing runs on the
    host. The agent is one `Series` conversation per attempt (#141: one identity, one state
    home, one `$VIBE_HOME`), its workspace is bind-mounted at the same absolute path it has
    here so the tree a proof is filed against is the tree the agent edited, the plugin is the
    install the pinned image carries, and the evaluator is the official command in its own
    container (`docker_native.webbench.DockerEvalSession`).

    Three refusals shape it, and none of them falls back:

    * **no daemon** -- `host-fallback`: this lane will not run the agent or the evaluator here;
    * **the harness bridge** -- `double-learning`: a `code_memory_after_tool` callback or a
      `TE_VIBE_CODE_MEMORY_SOCKET` is refused, because the plugin is the one learner;
    * **a campaign** -- `multi-conversation`: `TE_WEBBENCH_RETRY` (2) makes a task two
      conversations, this lane proofed ONE, and `qualify_campaign()` therefore refuses until a
      distinct attested qualification names the lane and its conversation count.

    The retry rules are the benchmark's own: `run_task` is the inherited loop, unchanged, so
    pass@1 and pass@N keep the meaning they have on the host lane.
    """

    LANE = "webbench-docker-native"
    SOCKET_ENV = "TE_VIBE_CODE_MEMORY_SOCKET"
    NETWORK_TOOLS = ("web_search", "web_fetch", "task", "run_subagent")

    def __init__(self, agent="vibe", model=None, repo=None, scaffold=None, results_root=None):
        super().__init__(agent=agent, model=model, repo=repo, scaffold=scaffold)
        from .docker_native.pins import NativeRefusal
        from .docker_native import webbench as lane
        self._lane = lane
        lane.require_harness_bridge_off(env=os.environ)
        binary = os.environ.get("TE_DOCKER_BIN") or "docker"
        try:
            lane.require_docker(binary)
        except NativeRefusal as refused:
            raise lane.WebBenchRefusal(
                f"host-fallback: {refused}. This lane runs the agent, the native plugin and "
                f"the official evaluator in Docker; it will NOT run them on the host, and it "
                f"reports no row at all rather than a host one.", code="host-fallback")
        self.docker_bin = binary
        self.results_root = results_root
        self.remote = lane.repo_remote(self.repo)
        self.conversations = lane.conversations_per_task(self.retry)
        self.qualified = self.conversations <= lane.QUALIFIED_CONVERSATIONS
        self.versions = {}
        self.session_roots = []
        self._series = None
        self._conversations = []

    # -- the Series every attempt of this lane runs in -----------------------------------
    @property
    def series(self):
        """The one Series this lane runs in: its identity, homes and repository.

        A launch is always a FRESH Series (#141, AC4), so the Series' own seed is 0: the
        driver's cell seed is on the row (`seed`), and `run_id` already carries the UTC stamp
        that makes two launches two Series even when every field matches.

        `checkout=None`: a Web-Bench attempt's tree is the workspace the evaluator's request
        materialized, bind-mounted as its own root, so the Series' `repo/` stays empty on
        purpose. What keys the state is the checkout's REAL remote (`repo_remote`), never a
        copied tree and never an invented one.
        """
        if self._series is None:
            from .docker_native import webbench as lane
            self._series = lane.Series.launch(
                self.results_root, workload=f"webbench:{os.path.basename(self.repo)}",
                agent=self.agent, model=self.model, arm="code-memory-only", seed=0,
                repo_remote=self.remote, checkout=None, log=_log)
        return self._series

    def prepare(self):
        """The pinned image and the one plugin install, proven before a task is billed."""
        from .docker_native import webbench as lane
        self.series.prepare(binary=self.docker_bin)
        if not self.versions:
            self.versions = lane.versions_of_run(
                lambda args, **kwargs: self._docker(args, **kwargs), self.series.image,
                self.series.install, self.series.pins)
        return self.series.image

    def _docker(self, args, **kwargs):
        from .docker_native.image import docker as run_docker
        return run_docker(args, binary=self.docker_bin, **kwargs)

    def qualify_campaign(self, qualification=None):
        """A campaign over this lane, or the refusal that says why it is not qualified."""
        return self._lane.require_campaign(self.retry, qualification=qualification)

    # -- the plugin's home, and the guard that coexists with its hooks --------------------
    def agent_home(self, run_dir_path):
        """`$VIBE_HOME`, the one home every container of the Series mounts at `/vibe`."""
        return self.series.vibe_dir

    def prepare_agent_home(self, home):
        """The container's `config.toml`: the scripted provider's endpoint and NOTHING disabled.

        `vibe.write_config` -- the historical lane's builder -- writes
        `disabled_plugins = ["*"]`, which is exactly what must not happen here (design D6).
        The kit's builder is reused instead, and the refusal below keeps the two apart.
        """
        from .docker_native import session as session_mod
        self.prepare()
        session_mod.write_config(self.series.pins, self.series.root, vibe=home)
        text = Path(home, "config.toml").read_text(encoding="utf-8")
        if "disabled_plugins" in text:
            raise self._lane.WebBenchRefusal(
                f"no-plugin: {home}/config.toml disables plugins, so the native plugin would "
                f"never load; this lane's configuration must not carry `disabled_plugins`",
                code="no-plugin")
        return home

    def _install_net_guard(self, home, run_dir_path=None):
        """Register the answer-key guard in the container's own `hooks.toml`, and prove it.

        The installation is the lane's (`docker_native.webbench.install_guard`), so the proof
        and the runner register the SAME hook in the same shape. Only `pre_tool` is written:
        the `post_tool` relay is the harness Code Memory bridge, which this lane refuses (design
        D6). A missing plugin hook, a configuration that disables plugins and a guard that
        admits its own probe are all explicit refusals -- never a flagged row, and never a
        quiet host run.
        """
        from .docker_native import image as image_mod
        from .docker_native import webbench as lane
        self.prepare()
        image_mod.require_hooks(self.series.install)
        self.prepare_agent_home(home)
        # The guard log is the Series' one file, so this task's count starts where the last
        # one left it: without the baseline a row would report a cumulative number as its own.
        self._guard_baseline = self._guard_lines()
        return lane.install_guard(home, self.series.pins)

    def _guard_lines(self):
        try:
            with open(self._net_guard_log(self.agent_home("")), encoding="utf-8") as stream:
                return sum(1 for line in stream if line.strip())
        except OSError:
            return 0

    def _net_guard_blocks(self, run_dir_path):
        """The refusals THIS task's attempts provoked, out of the Series' cumulative log."""
        return max(0, self._guard_lines() - getattr(self, "_guard_baseline", 0))

    def _container_path(self, host_path):
        """`<series>/vibe/x` as the container sees it: `/vibe/x`."""
        host = os.path.abspath(self.series.vibe_dir)
        path = os.path.abspath(host_path)
        if path != host and not path.startswith(host + os.sep):
            return host_path
        return os.path.join(self.series.pins.vibe_home,
                            os.path.relpath(path, host)).rstrip(os.sep)

    # -- one learner: the harness bridge is refused --------------------------------------
    def _open_code_memory_channel(self, after_tool, home, run_dir_path):
        self._lane.require_harness_bridge_off(after_tool=after_tool, env=os.environ)
        return None, False

    def _register_code_memory_hook(self, home, run_dir_path, channel):
        raise self._lane.WebBenchRefusal(
            "double-learning: this lane never registers the harness Code Memory hook; the "
            "plugin's own post_tool hook is the one learner", code="double-learning")

    # -- one attempt, one conversation, one container ------------------------------------
    def _cli_args(self, max_turns, exclude_tools):
        drop = [t for t in (exclude_tools or []) if t not in self.protected_tools]
        drop += [t for t in self.NETWORK_TOOLS if t not in drop]
        args = ["--max-turns", str(max_turns)]
        if drop:
            args += ["--disabled-tools", ",".join(drop)]
        return args

    def _settings(self):
        """What the container needs to write its guard log where the host reads it."""
        return {net_guard.LOG_ENV: self._container_path(self._net_guard_log(self.agent_home(""))),
                "TE_CODE_MEMORY": "on"}

    def _next_label(self):
        attempt = len(self._conversations) + 1
        return _slug_label(f"{self._current_task or 'task'}-a{attempt}")

    def _segment(self, workspace, prompt, transcript_fh, exclude_tools, max_turns, guard):
        """One native conversation: the real CLI in a container, its export before removal."""
        from .docker_native import webbench as lane
        if guard is not None:
            raise lane.WebBenchRefusal(
                "no-guard: this lane runs the benchmark's own attempts, not a spiral segment",
                code="no-guard")
        self.prepare()
        label = self._next_label()
        export = self.series.run_session(
            prompt, label=label, workspace=workspace, image=self.series.image,
            binary=self.docker_bin, settings=self._settings(),
            cli_args=self._cli_args(max_turns, exclude_tools), log=_log)
        document = export.write()
        document["label"] = label
        self._conversations.append(document)
        native = export.session_dir()
        self._last_native_session = native
        self.session_roots.append({"label": label, "session_id": export.session_id,
                                   "attested_root": workspace,
                                   "container_root": workspace, "export": document.get(
                                       "export", {}).get("dir", "")})
        converted = None
        if native and os.path.isdir(native):
            from tokeneconomizer.trace.vibe import to_claude
            converted = to_claude(native, os.path.join(os.path.dirname(workspace),
                                                      f"trace-{label}.jsonl"))
        if converted is None:
            raise lane.WebBenchRefusal(
                f"no-native-trace: conversation {label} exported no readable trajectory "
                f"({native or 'no session dir'}); the attempt is not attested", code="no-native-trace")
        transcript_fh.write(Path(converted).read_text(encoding="utf-8"))
        transcript_fh.flush()
        usage = document.get("usage") or {}
        return {"input_tokens": usage.get("input_tokens") or 0,
                "output_tokens": usage.get("output_tokens") or 0,
                "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0,
                "num_turns": (document.get("save") or {}).get("num_turns") or 0,
                "n_api_calls": int(document.get("requests") or 0)}

    def _make_eval_session(self, project, session_dir, **kwargs):
        """The official evaluator, in a container, on the pin's own image and command."""
        from .docker_native import webbench as lane
        lane.evaluator_checkout(self.repo)
        image = lane.require_eval_image(
            lambda args, **kw: self._docker(args, **kw), lane.eval_image(self.series.pins))
        kwargs.pop("node", None)
        return lane.DockerEvalSession(project, self.repo, session_dir, binary=self.docker_bin,
                                      image=image, log=_log, **kwargs)

    # -- what the row says ---------------------------------------------------------------
    def run_task(self, task, *, arm, code_memory_after_tool=None, **kwargs):
        self._lane.require_harness_bridge_off(after_tool=code_memory_after_tool,
                                              env=os.environ)
        row, out_dir = super().run_task(task, arm=arm, code_memory_after_tool=None, **kwargs)
        row.update({
            "webbench_lane": self.LANE,
            "webbench_conversations": self.conversations,
            "webbench_qualified": self.qualified,
            "webbench_versions": dict(self.versions),
            "webbench_series": self.series.run_id,
            "webbench_native_sessions": self.session_roots,
            "webbench_container_roots": [r["attested_root"] for r in self.session_roots],
        })
        return row, out_dir


def _slug_label(text, limit=40):
    """A docker-safe, file-system-safe session label (attempts name their own)."""
    cleaned = "".join(c if c.isalnum() or c in "-_." else "-" for c in str(text or ""))
    return cleaned.strip("-")[:limit] or "attempt"


class CodexWebBenchRunner(WebBenchRunner):
    """AgentRunner: Codex against Web-Bench, graded by Web-Bench's own evaluator.

    The Codex twin of `CopilotWebBenchRunner`, and it overrides the same seams: construction,
    the launch invocation, the accounting, and the guard. The evaluator session, workspace
    round-trip, spiral segments and file collection are inherited unchanged, so a Codex row
    and a Claude row describe the same lifecycle.

    It bills the OpenAI API directly on OPENAI_API_KEY, exactly as on SWE-bench: one resolver
    (`codex.resolve_codex_routing`) serves both domains, so the two cannot drift about which
    endpoint an environment means.

    **The answer-key guard is the part that needed new machinery, and it is the reason this
    class exists rather than a two-line registration.** Web-Bench runs the agent on the HOST
    with no per-task container, so the other two agents are guarded by a PreToolUse hook --
    which Codex runs only from its own hook file and only under
    `--dangerously-bypass-hook-trust` (see `_install_net_guard` below), so here it is the
    second layer, not the first. On SWE-bench the primary layer is the container's
    `/etc/hosts`; there is no container here, and of the two host-side ways to get the same
    block only one works:

      * **Codex's own sandbox** (`codex sandbox`) denies network exactly as wanted -- but on
        0.153.1 it also denies every write, and `sandbox_workspace_write.writable_roots` /
        `network_access` are rejected as unknown configuration both in `config.toml` under
        `--strict-config` and as `-c` overrides. An agent that cannot write cannot do a
        Web-Bench task, so this is unusable on this build.
      * **An unprivileged user+mount namespace** carrying the same `/etc/hosts` block the
        SWE-bench container gets. Inside it `github.com` resolves to 127.0.0.1 and curl
        fails, `registry.npmjs.org` still resolves, writes still work, and files created
        inside are owned by the real user outside. This is what
        the lane uses, so the Codex Web-Bench row is guarded by the same DNS layer as the
        Codex SWE-bench row -- and needs no cooperation from the CLI, which is the property
        no hook has.

    A row records both layers: `net_guard_installed` for the hook, and
    `answer_key_hosts_blocked` for the namespace block, the primary one.
    """

    # Built once: `unshare` must exist and unprivileged user namespaces must be permitted,
    # or the lane cannot be guarded and must say so rather than run unguarded.
    _NS_PROBE = "echo https://github.com/probe"

    def __init__(self, agent="codex", model=None, repo=None, scaffold=None):
        self.agent = agent
        # Checked FIRST, before any credential or catalog work: what this lane can host is
        # not a function of its endpoint. `rtk` is hostable -- in its Codex mode it is
        # instruction files under CODEX_HOME, not the hook this CLI ignores (baselines/rtk.py)
        # -- and it is the only scaffold Web-Bench hosts for any agent (WEBBENCH_SCAFFOLDS).
        if scaffold and scaffold != "rtk":
            raise RuntimeError(
                f"the {scaffold!r} baseline is not wired for the Codex Web-Bench lane "
                f"(Web-Bench hosts {sorted(WEBBENCH_SCAFFOLDS)}; on Codex that is the "
                f"instruction-mode rtk). A scaffold that installs and never takes effect "
                f"would produce native rows under the scaffold's name.")
        # The OpenAI API directly, on OPENAI_API_KEY -- see codex.resolve_codex_routing.
        self.routing = codex.resolve_codex_routing()
        self.api_key = self.routing["api_key"]
        self.model = model or os.environ.get("CODEX_MODEL", "gpt-5.6-sol")
        codex.validate_priceable(self.model, self.agent)
        codex.verify_model(self.model, self.routing)
        if os.environ.get("TE_OPTIMIZER_MODEL"):
            raise RuntimeError(
                "TE_OPTIMIZER_MODEL is no longer honoured: the between-task optimizer runs "
                "on the agent's own model so mechanism overhead is priced on the same basis "
                "as the task rows. Unset it.")
        self.optimizer_model = self.model
        self.effort = os.environ.get("TE_EFFORT_LEVEL", "high")
        if self.effort not in EFFORT_LEVELS:
            raise RuntimeError(f"TE_EFFORT_LEVEL={self.effort!r} is not one of "
                               f"{sorted(EFFORT_LEVELS)}")
        codex.require_install()
        self.codex_vendor = codex.codex_vendor()
        self.agent_bin = codex.codex_bin()
        self.cli_version = codex.cli_version(self.agent_bin)
        self.protected_tools = PROTECTED_TOOLS
        # The captured base prompt the lean-instructions package rewrites. Absent on a CLI
        # build with no capture: the package is then unavailable, stays loaded, and says so
        # -- a stale prompt is never applied to a newer CLI.
        self.base_prompt = codex.base_prompt_for(self.cli_version)
        self.system_skills = codex.bundled_system_skills(self.agent_bin) or None
        self.scaffold_name = scaffold or None
        self.scaffold = scaffolds_pkg.get(self.scaffold_name)
        if self.scaffold is not None:
            self.scaffold.preflight(self.scaffold_profile_for("/nonexistent"))
            _log(f"scaffold: {self.scaffold.name} (external baseline, instruction mode)")
        self.optimizer_max_tokens = int(os.environ.get("TE_OPTIMIZER_MAX_TOKENS", "16384"))
        self.repo = os.path.realpath(repo) if repo else webbench_repo()
        self.node = node_bin()
        self.task_timeout = webbench_task_timeout()
        self.retry = max(1, int(os.environ.get("TE_WEBBENCH_RETRY", "2")))
        self.max_workers = int(os.environ.get("TE_WEBBENCH_MAX_WORKERS", "4"))
        self.verdict_timeout = int(os.environ.get("TE_WEBBENCH_VERDICT_TIMEOUT", "1800"))
        # Fields the INHERITED lifecycle reads. They are set here rather than left to the
        # base __init__ (which this class does not call, because it resolves the Anthropic
        # key) and a test pins the whole set, since the failure mode is an AttributeError
        # raised after the evaluator has started and the first task has been paid for.
        self.routing_base = self.routing["base_url"]
        self.optimizer_transport = "api"    # codex.optimizer_call, always over /v1/responses
        self.claude = None                  # no Claude binary on this lane
        self.keep_workspaces = os.environ.get("TE_KEEP_WORKSPACES") == "1"
        self.start_timeout = int(os.environ.get("TE_WEBBENCH_START_TIMEOUT", "1800"))
        self._capabilities = ()
        self._lean_instructions_tokens = 0
        _log(f"codex: model={self.model} endpoint={self.routing_base}")
        self.answer_key_ns = self._probe_namespace_guard()
        self._preflight_optimizer_endpoint()
        self._init_stream_state()

    # ---- the answer-key layer ----------------------------------------------------------
    def _probe_namespace_guard(self):
        """Prove an unprivileged user+mount namespace can blackhole the answer-key hosts.

        Probed at CONSTRUCTION, before task 0, because the alternative is a lane that runs
        unguarded while every row reports a guard. Returns True only when the namespace was
        actually created AND the block took effect inside it.
        """
        try:
            p = subprocess.run(
                ["unshare", "--user", "--map-root-user", "--mount", "bash", "-c",
                 "getent hosts github.com | head -1"],
                capture_output=True, text=True, timeout=60)
        except (OSError, subprocess.TimeoutExpired) as e:
            _log(f"codex webbench: cannot create a user+mount namespace ({type(e).__name__})"
                 f" -- the answer-key hosts block is NOT available on this host")
            return False
        if p.returncode != 0:
            _log("codex webbench: unprivileged user namespaces are refused on this host "
                 "(check /proc/sys/kernel/unprivileged_userns_clone) -- the answer-key "
                 "hosts block is NOT available")
            return False
        _log("codex webbench: answer-key hosts block armed through a user+mount namespace "
             "(there is no container here; the PreToolUse hook is the second layer)")
        return True

    def _hosts_file(self, run_dir_path):
        """This task's doctored /etc/hosts: the real one plus the answer-key block."""
        path = os.path.join(run_dir_path, ".hosts-block")
        try:
            with open("/etc/hosts", encoding="utf-8") as fh:
                base = fh.read()
        except OSError:
            base = "127.0.0.1 localhost\n"
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(base.rstrip("\n") + "\n" + net_guard.hosts_block() + "\n")
        return path

    def net_guard_settings_path(self, home, run_dir_path):
        """Codex reads hooks from `$CODEX_HOME/hooks.json` -- and `home` IS the per-task
        CODEX_HOME here -- in Claude Code's shape: `{"hooks": {"PreToolUse": [...]}}`."""
        return os.path.join(home, "hooks.json")

    # Set per task by `_install_net_guard`; `_segment` passes the trust bypass only when it
    # is True, so an unarmed task runs without it.
    _net_guard_armed = False

    def _install_net_guard(self, home, run_dir_path=None):
        """The shared installer, pointed at Codex's hook file -- and Codex honours it.

        Verified live on codex-cli 0.153.1: with this file and
        `--dangerously-bypass-hook-trust` the guard refused a GitHub-bound command before it
        ran and logged it, while a control command ran. Without the bypass Codex skips every
        hook nobody has approved in /hooks, which an unattended run cannot do -- so arming
        here is what turns the bypass on in `_segment`. The namespace hosts block stays the
        primary layer.
        """
        self._net_guard_armed = bool(super()._install_net_guard(home, run_dir_path))
        return self._net_guard_armed

    # ---- construction-time hooks -------------------------------------------------------
    def _preflight_optimizer_endpoint(self):
        codex.preflight_optimizer(routing=self.routing, configured_model=self.model)

    def optimizer_call(self, prompt, model="agent"):
        """One mechanism call against THIS lane's endpoint, billed like the task rows."""
        return codex.optimizer_call(
            prompt, configured_model=self.model, routing=self.routing,
            max_tokens=self.optimizer_max_tokens)

    def agent_home(self, run_dir_path):
        """`CODEX_HOME` for this task-run. Never inside the workspace (everything there is a
        candidate answer file) and never under /tmp -- the CLI refuses to create its PATH
        helper binaries under a temporary dir and says so on every invocation."""
        return os.path.join(run_dir_path, ".codex-home")

    def scaffold_profile_for(self, home):
        """Codex's profile, per task-run. `home` IS the CODEX_HOME here, so the env a
        scaffold installs under points at it; instructions land in `$CODEX_HOME/AGENTS.md`,
        which the CLI loads, rather than in the workspace, which the evaluator would grade."""
        return scaffolds_pkg.AgentProfile(
            kind="codex",
            home=home,
            instructions_file="AGENTS.md",
            nav_tools=(),
            mcp_args=lambda cfg: [],
            patch_excludes=("AGENTS.md", "RTK.md"),
            bin_dir=self.scaffold_bin_dir(home),
            env={"CODEX_HOME": home})

    def scaffold_exec_env(self, run_dir_path):
        return {"CODEX_HOME": self.agent_home(run_dir_path)}

    def _write_config(self, home, workspace):
        """Write this task's request contract into the per-task CODEX_HOME.

        The same `config.toml` the SWE-bench lane installs in its container, with two host
        differences: the workspace, not `/testbed`, is the trusted project, and the lean
        instructions file is named by its host path in the per-task CODEX_HOME. Written per
        SEGMENT because the capability mask is frozen per task and the workspace path is
        only known here.
        """
        os.makedirs(home, exist_ok=True)
        lean = codex.lean_instructions(getattr(self, "base_prompt", None),
                                       self._capabilities)
        self._lean_instructions_tokens = len(lean) // 4 if lean else 0
        instr_path = os.path.join(home, "instructions.md")
        cfg = codex.config_toml(
            routing=self.routing, model=self.model, effort=self.effort,
            project=workspace, capabilities=self._capabilities,
            system_skills=self.system_skills, instructions=lean,
            instructions_path=instr_path if lean else None)
        with open(os.path.join(home, "config.toml"), "w", encoding="utf-8") as fh:
            fh.write(cfg)
        if lean:
            with open(instr_path, "w", encoding="utf-8") as fh:
                fh.write(lean)
        return cfg

    # ---- one rollout segment ------------------------------------------------------------
    def _segment(self, workspace, prompt, transcript_fh, exclude_tools, max_turns, guard):
        """Run `codex exec --json` once in `workspace` (or `codex exec resume` for a spiral
        segment), inside a user+mount namespace carrying the answer-key hosts block.

        `prompt` is a string for a fresh segment, or the resume REQUEST dict the Codex guard
        returned. `max_turns` is accepted and ignored: Codex has no turn-cap flag, exactly as
        on SWE-bench and on the Copilot lane. Returns a usage dict, not a Claude `result`
        event -- see the accounting hooks.
        """
        run_dir = os.path.dirname(workspace)
        home = self.agent_home(run_dir)
        self._write_config(home, workspace)

        resume = prompt if isinstance(prompt, dict) else None
        text = resume["prompt"] if resume else prompt
        hooked = bool(self._net_guard_armed)
        if resume:
            argv = codex.build_resume_argv(resume["session_id"],
                                           effort=resume.get("effort"), hook=hooked)
        else:
            argv = codex.build_argv(hook=hooked)
        # `build_argv` ends with `-C /testbed -`; on the host the workspace is the project.
        argv = [a if a != "/testbed" else workspace for a in argv]
        argv[0] = self.agent_bin

        env = dict(os.environ)
        env.update(codex.run_env())
        env["CODEX_HOME"] = home
        env[net_guard.LOG_ENV] = self._net_guard_log(home)    # where the hook logs refusals
        env["HOME"] = os.path.join(run_dir, ".host-home")
        os.makedirs(env["HOME"], exist_ok=True)
        # A scaffold copies its binary here (copy_in re-roots into bin_dir), so the agent's
        # own shell must find it. Harmless and empty when no scaffold ran.
        env["PATH"] = os.pathsep.join([self.scaffold_bin_dir(home), env.get("PATH", "")])
        # The key the provider block names, under that name.
        env[codex.KEY_ENV] = self.api_key

        # The answer-key layer. Everything the agent spawns inherits the namespace, so this
        # needs no cooperation from the CLI -- which is the whole point, since the CLI
        # ignores the hook the other two agents are guarded by.
        if self.answer_key_ns:
            hosts = self._hosts_file(run_dir)
            inner = "mount --bind %s /etc/hosts && exec \"$@\"" % _shq(hosts)
            cmd = ["unshare", "--user", "--map-root-user", "--mount",
                   "bash", "-c", inner, "_"] + argv
        else:
            cmd = argv

        proc = subprocess.Popen(cmd, cwd=workspace, env=env, stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                text=True, bufsize=1, start_new_session=True)
        proc.stdin.write(text)
        proc.stdin.close()

        lines, stopped, deadline = [], False, time.time() + self.task_timeout
        for line in proc.stdout:
            line = line.strip()
            if not line:
                continue
            transcript_fh.write(line + "\n")
            transcript_fh.flush()
            lines.append(line)
            if guard is not None and guard.monitor(line):
                stopped = True
                break
            if time.time() > deadline:
                _log("webbench codex segment hit TE_TASK_TIMEOUT; stopping the agent")
                stopped = True
                break
        if stopped:
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
                time.sleep(2)
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
            proc.kill()
        try:
            proc.wait(timeout=60)
        except subprocess.TimeoutExpired:
            proc.kill()
        err = (proc.stderr.read() or "")[-1200:]
        # A refused configuration is a launch error that surfaces late, not a task failure:
        # `--strict-config` rejects an unknown toggle, which is exactly what a CLI upgrade
        # that renamed one looks like. Raising keeps a renamed toggle from silently becoming
        # a no-op on every remaining task of the stream.
        if "unknown configuration" in err.lower() or "error loading config.toml" in err.lower():
            raise RuntimeError("codex refused its config at run time:\n" + err.strip()[:600])
        usage = codex.row_usage("\n".join(lines))
        if err.strip() and not usage.get("num_turns"):
            _log(f"agent stderr: {err.strip()[:300]}")
        return usage

    # ---- accounting ---------------------------------------------------------------------
    def _merge_segments(self, a, b):
        return codex.merge_usage(a, b)

    def _segment_usage(self, result):
        """What is reported back to the Web-Bench evaluator for this segment."""
        return {k: (result or {}).get(k) or 0
                for k in ("input_tokens", "cache_read_input_tokens",
                          "cache_creation_input_tokens", "output_tokens")}

    def _row_from_segment(self, result):
        row = dict(result or {})
        row.setdefault("is_error", False)
        row.setdefault("cost_usd_vendor", None)
        # Same degradation predicate as the SWE-bench Codex runner, so one filter covers
        # every row either domain writes: a stream killed before `turn.completed` takes the
        # usage block with it, and row_usage reports None (never 0) in every token field.
        src = row.get("tokens_source")
        row["usage_incomplete"] = src is not None and src != "stream_usage"
        row["output_tokens_missing"] = row.get("output_tokens") is None
        row["num_turns_recovered"] = False
        if row["usage_incomplete"]:
            row.setdefault("usage_incomplete_reason", f"tokens_source={src}")
        return row

    # ---- the spiral guard ----------------------------------------------------------------
    def _make_guard(self, run_kwargs):
        """The Codex-native resume controller, when the arm carries one.

        The generic `NudgeGuard` the base class builds reads a Claude stream and reprompts;
        the Codex controller reads `codex exec --json` and resumes the same thread. Selecting
        on `codex_spiral_policy` keeps a Codex lane from silently running the generic guard
        against a stream it cannot parse.
        """
        policy = run_kwargs.get("codex_spiral_policy")
        if policy is None:
            return None
        return codex_spiral.CodexResumeGuard(
            policy=policy, verbose=os.environ.get("TE_VERBOSE", "1") == "1")

    # ---- entry point ---------------------------------------------------------------------
    def run_task(self, task, *, arm, injected, exclude_tools, run_dir_path, **run_kwargs):
        """Same lifecycle, with the capability mask frozen before the agent starts.

        The mask reaches the runner two ways and both are needed, exactly as on SWE-bench:
        `exclude_tools` carries the relay capability ids, and `codex_config_capabilities`
        carries the logical packages that have a native config toggle. The second is not
        derivable from the first -- `collaboration` expands to no relay id at all.
        """
        self._capabilities = tuple(run_kwargs.get("codex_config_capabilities") or ())
        row, out_dir = super().run_task(
            task, arm=arm, injected=injected, exclude_tools=exclude_tools,
            run_dir_path=run_dir_path, **run_kwargs)
        row["turns_basis"] = "codex_steps"
        row["codex_config_capabilities"] = list(self._capabilities)
        row["codex_lean_instructions_tokens"] = int(self._lean_instructions_tokens or 0)
        # Both layers as they were this task: the hook (`net_guard_installed`, which the
        # shared lifecycle set from whether it armed) and the namespace hosts block.
        row["answer_key_hosts_blocked"] = bool(self.answer_key_ns)
        if self.scaffold_name == "rtk":
            row.update(codex.rtk_compliance(os.path.join(out_dir, "transcript.jsonl")))
        self._prune_agent_home(run_dir_path)
        return row, out_dir

    # Kept: the contract this task ran under, which is provenance and is ~10 KB. Dropped:
    # the CLI's own state -- sqlite dbs and their WALs, the bundled skills copy, shell
    # snapshots, session rollouts -- which is ~38 MB PER TASK-RUN and would put ~19 GB of
    # throwaway CLI state in the results tree over a five-project, five-seed sweep. The
    # SWE-bench lane has no equivalent problem because its CODEX_HOME lives inside the task
    # container and dies with it; pruning here gives the host lane the same footprint.
    # TE_KEEP_WORKSPACES=1 keeps everything, the same knob that keeps the workspace itself.
    _AGENT_HOME_KEEP = ("config.toml", "instructions.md", "AGENTS.md", "RTK.md")

    def _prune_agent_home(self, run_dir_path):
        home = self.agent_home(run_dir_path)
        if self.keep_workspaces or not os.path.isdir(home):
            return
        for name in os.listdir(home):
            if name in self._AGENT_HOME_KEEP:
                continue
            path = os.path.join(home, name)
            try:
                shutil.rmtree(path) if os.path.isdir(path) else os.remove(path)
            except OSError:
                pass          # a file the CLI still holds is not worth failing a row over
        # The host $HOME the segment made is throwaway in full.
        try:
            shutil.rmtree(os.path.join(run_dir_path, ".host-home"))
        except OSError:
            pass


RUNNERS = {
    "claude": WebBenchRunner,
    "copilot": CopilotWebBenchRunner,
    "codex": CodexWebBenchRunner,
    "pi": PiWebBenchRunner,
    "vibe": VibeWebBenchRunner,
}


def make_runner(agent=None, scaffold=None, **kwargs):
    """Factory the driver's ``--runner te_harness.webbench:make_runner`` calls.

    Called with the driver's ``--agent`` label when the driver supports it, and with no
    arguments by older callers (which then get the TE_AGENT default, or claude). An
    unknown label is an error, never a silent fallback to Claude.

    ``scaffold`` names an external tool baseline to install for every task; the driver
    derives it from the arm, so the arm registry stays the single source of truth.
    Web-Bench supports the ones that need no container and no Python symbol map -- rtk
    today. ``TE_SCAFFOLD`` is the fallback for a caller that cannot pass it.
    """
    agent = (agent or os.environ.get("TE_AGENT") or "claude").lower()
    if agent not in RUNNERS:
        # An unknown label is an error, never a silent fallback to Claude: rows filed under
        # the wrong agent are wrong numbers rather than a crash, which is the worst failure
        # a benchmark can have.
        raise RuntimeError(
            f"no Web-Bench runner for --agent {agent!r}; "
            f"available: {', '.join(sorted(RUNNERS))}")
    _install_signal_cleanup()
    scaffold = scaffold or os.environ.get("TE_SCAFFOLD") or None
    if scaffold is not None and scaffold not in WEBBENCH_SCAFFOLDS:
        raise RuntimeError(
            f"the {scaffold!r} baseline is not wired for Web-Bench "
            f"(supported: {', '.join(sorted(WEBBENCH_SCAFFOLDS))}). Web-Bench runs the "
            f"agent on the HOST with no per-task repo container, and the repo map "
            f"generates a PYTHON symbol map that a Node/TypeScript project does not have.")
    return RUNNERS[agent](agent=agent, scaffold=scaffold, **kwargs)
