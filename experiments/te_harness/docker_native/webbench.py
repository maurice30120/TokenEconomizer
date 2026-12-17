"""The Web-Bench lane, natively: the agent, the plugin and the official evaluator in containers.

Ticket #146 takes the *historical* Web-Bench control off the host. The lane in
`te_harness/webbench.py` (`VibeWebBenchRunner`) keeps its contract -- a task, its attempts, the
files the agent answers with, the evaluator's verdict -- but every part that used to run on the
host now runs in Docker:

* the **agent** is one `Series` conversation per attempt (#141's identity, homes and resume),
  in a container, in a workspace bind-mounted at the *same absolute path* it has on the host, so
  the attempt tree a proof is filed against is the tree the agent edited (Attested Roots: the
  string a transcript records is the string the harness attested);
* the **plugin** is the install the image carries, seeded once into the Series' `$VIBE_HOME`;
  its own `hooks.toml` is what fires, and `image.require_hooks` refuses an install that lost one;
* the **official evaluator** is `apps/eval/dist/index.js --auto-run --config ... --without-local-
  config`, run in a container built from `experiments/docker/webbench-eval/Dockerfile` (Node plus
  the Playwright the evaluator shells out to), with the unchecked-out checkout and the session
  directory bind-mounted, and the agent endpoint reached through `host.docker.internal`.

**One learner, and it is the plugin's.** The harness-side Code Memory bridge -- the `AF_UNIX`
socket, `TE_VIBE_CODE_MEMORY_SOCKET`, and the driver's own `code_memory_after_tool` propose/fold --
is OFF on this path and asking for it is refused (`require_harness_bridge_off`,
`WebBenchRefusal.code == "double-learning"`). The plugin's `post_tool` hook, its fold and its
save are the only learning path in the run; `webbench.py`'s Code Memory hook is never registered,
and `Proof` reads the fold and the save back from the plugin's own files.

**What this lane does not do.** It does not qualify a multi-conversation lane. Web-Bench retries
each task `TE_WEBBENCH_RETRY` times (default 2), which makes the benchmark lane a
multi-conversation one, and this smoke runs ONE conversation per task. `require_campaign` refuses
a campaign over a multi-conversation lane until a *distinct* qualification names it and the
conversations it covered -- nothing here writes that document, and `QUALIFIED_CONVERSATIONS` is 1.

Nothing in this module is a fallback: no daemon, no image, no checkout, no hook, no trace, no
version, no evaluator is a named refusal, never a host run and never a zero.
"""
import json
import os
import shutil
import subprocess
import sys

from . import export as export_mod
from . import image as image_mod
from . import session as session_mod
# Re-exported, not restated: the lane's "is there a daemon" refusal is #140's own check, so a
# caller (and a test) can name one function for it on every Docker lane.
from .image import require_docker
from .pins import NativeRefusal, load_pins
# The plugin's own words for its two proposer prompts: #142's constants, reused rather than
# restated, so a changed prompt cannot leave this lane reading the old one.
from tokeneconomizer.code_memory.stage import CODE_MEMORY_HEADER
from .arms import FACT_PROPOSER_MARK, CODE_MEMORY_PROPOSER_MARK
from .series import Series
from .series import benchmark_cadence
from te_harness.guards import net_guard

# `te_harness.webbench` imports this package lazily (inside the Docker runner), so importing
# the benchmark lane here is not a cycle: by the time this module loads, that one is either
# already imported or being imported by a caller that will not re-enter this package.
from te_harness import webbench as _bench

__all__ = [
    "LANE", "TICKET", "SCENARIO", "TASKS", "PROOF_TASKS", "PROOF_BASIS", "SCRIPT", "SCRIPT_ENV",
    "CHECKOUT_ENV", "RETRY_ENV", "SOCKET_ENV", "EVAL_IMAGE", "EVAL_SCRIPT", "HOST_ALIAS",
    "QUALIFIED_CONVERSATIONS", "CODE_MEMORY_HEADER", "DELIVERY_HEADER",
    "WebBenchRefusal", "Proof", "DockerEvalSession",
    "conversations_per_task", "multi_conversation", "require_campaign",
    "require_harness_bridge_off", "versions_of_run", "repo_remote",
    "eval_image", "require_eval_image", "build_eval_image", "evaluator_checkout",
    "require_docker", "install_guard", "probe_guard", "guard_command", "GUARD_PROBE", "main",
    "FIXTURE", "FACT_PROPOSER_MARK", "CODE_MEMORY_PROPOSER_MARK", "CADENCE",
]

TICKET = 146
LANE = "webbench"
SCHEMA = 1

# The scenario the free proof drives: Web-Bench-shaped tasks, ONE conversation each, on the
# scripted provider. Five is the benchmark cadence (#141/#142: `PROPOSE_EVERY` finished
# sessions, the first tick on the fourth fold), so the proof shows a LATER conversation's model
# request carrying what an EARLIER fold had delivered -- without lowering the cadence to get
# there, which is the whole point (design D7).
PROOF_TASKS = 5
TASKS = tuple(
    f"Read pkg/alpha.py and report the constant it holds, then stop [task {n}]"
    for n in range(1, PROOF_TASKS + 1)
)
SCENARIO = "webbench-native-proof"

# The attempt's own file: a real module in the tree the agent is given, so the read the plugin
# captures is a read of the attempt (not of a copy the harness invented afterwards).
FIXTURE = ('"""Alpha: the file the attempt reads."""\n\nALPHA_LINE = "observed"\n')
SCRIPT = os.path.join("docker", "scripts", "native_webbench.py")
SCRIPT_ENV = "TE_NATIVE_WEBBENCH_SCRIPT"
CHECKOUT_ENV = "TE_WEBBENCH_REPO"

# The benchmark's own retry rule (`webbench.py:2966`): the same variable, the same default. The
# lane reads it, it does not restate it, and nothing here lowers it.
RETRY_ENV = "TE_WEBBENCH_RETRY"
RETRY_DEFAULT = 2

# The harness-side Code Memory bridge, off on this path (design D6). Its presence is a refusal.
SOCKET_ENV = "TE_VIBE_CODE_MEMORY_SOCKET"

# The official evaluator, in a container.
EVAL_IMAGE = "tokeneconomizer-webbench-eval"
EVAL_SCRIPT = os.path.join("apps", "eval", "dist", "index.js")
EVAL_DIR = os.path.join("apps", "eval")
HOST_ALIAS = "host.docker.internal"

# The delivery this lane reads back, in the plugin's own words: the product's one header
# (#221's adoption), never a copy here.
DELIVERY_HEADER = CODE_MEMORY_HEADER

# One conversation per task is what this smoke runs, and what it qualifies. A campaign over a
# lane that retries its tasks is refused until a distinct qualification says otherwise.
QUALIFIED_CONVERSATIONS = 1

# The benchmark cadence the proof runs at, from the arms' ONE source of truth (never restated
# here, and never lowered to make the proof shorter -- design D7).
CADENCE = benchmark_cadence()

# What the proof is, stated where it is produced: a scripted provider, no paid call, and no
# qualification of the multi-conversation lane the benchmark actually runs.
PROOF_BASIS = {
    "provider": "scripted",
    "paid_measurement": False,
    "qualifies": [],
    "conversations_per_task": 1,
    "note": ("one conversation per task on a scripted provider: this attests the native path "
             "(hooks, fold, save, delivery, isolation, versions), not a Web-Bench score and "
             "not a campaign -- a campaign over the multi-conversation lane stays refused "
             "until a distinct qualification names it"),
}


class WebBenchRefusal(NativeRefusal):
    """The Web-Bench Docker lane will not do what was asked, and says which rule it hit.

    `code` is stable: `host-fallback`, `double-learning`, `multi-conversation`,
    `no-qualification`, `no-evaluator`, `no-evaluator-image`, `evaluator-failed`, `no-version`,
    `no-trace`, `no-docker`. None of them falls back to the host and none returns a zero.
    """


# -- the retry rule, read from the benchmark -----------------------------------------------
def conversations_per_task(retry=None):
    """How many conversations one task can run: the benchmark's `max(1, TE_WEBBENCH_RETRY)`."""
    value = os.environ.get(RETRY_ENV, RETRY_DEFAULT) if retry is None else retry
    return max(1, int(value))


def multi_conversation(retry=None):
    """True when the lane retries a task, which makes it a multi-conversation lane."""
    return conversations_per_task(retry) > QUALIFIED_CONVERSATIONS


def require_campaign(retry=None, qualification=None):
    """A campaign needs a qualification that names THIS lane and its conversation count.

    `qualification` is a document (or a path to one) that an attested matrix wrote -- #148's,
    not this module's. Absent one, a lane that retries is refused: a smoke that ran one
    conversation per task cannot qualify a lane that runs two.
    """
    count = conversations_per_task(retry)
    document = {"lane": LANE, "conversations": count,
                "source": f"{RETRY_ENV} (the benchmark's own retry rule)"}
    if count <= QUALIFIED_CONVERSATIONS:
        return dict(document, qualification="single-conversation")
    found = _qualification_document(qualification)
    if not found:
        raise WebBenchRefusal(
            f"multi-conversation: this lane retries each task {count} times "
            f"({RETRY_ENV}={count}), so a task is {count} conversations. This smoke ran "
            f"one conversation per task and does not qualify a retried lane: a campaign "
            f"stays refused until a distinct qualification documents it (the attested "
            f"matrix, #148) -- no flag on this lane lifts it.",
            code="multi-conversation")
    if found.get("lane") != LANE:
        raise WebBenchRefusal(
            f"no-qualification: {found.get('lane')!r} was qualified, not {LANE!r}; a "
            f"qualification of another lane does not describe this one", code="no-qualification")
    covered = int(found.get("conversations") or 0)
    if covered < count:
        raise WebBenchRefusal(
            f"no-qualification: the qualification covers {covered} conversation(s) per task "
            f"but this lane runs {count}; a narrower document does not qualify it",
            code="no-qualification")
    return dict(document, qualification=found)


def _qualification_document(qualification):
    if not qualification:
        return {}
    if isinstance(qualification, dict):
        return dict(qualification)
    try:
        with open(str(qualification), encoding="utf-8") as stream:
            document = json.load(stream)
    except (OSError, ValueError) as e:
        raise WebBenchRefusal(f"no-qualification: {qualification} cannot be read ({e})",
                             code="no-qualification")
    return document if isinstance(document, dict) else {}


# -- one learner: the harness bridge is refused, not quietly skipped ----------------------
def require_harness_bridge_off(after_tool=None, env=None):
    """Refuse the harness-side Code Memory bridge on the native path (design D6).

    The plugin is the learner here. A `code_memory_after_tool` callback, or a
    `TE_VIBE_CODE_MEMORY_SOCKET` in the environment, would run a SECOND fold and a second
    proposer against the same session -- two cadence advances on one conversation -- so the
    pair is refused by name rather than dominated by the plugin.
    """
    env = os.environ if env is None else env
    socket = (env.get(SOCKET_ENV) or "").strip()
    if after_tool is None and not socket:
        return True
    what = []
    if after_tool is not None:
        what.append("a `code_memory_after_tool` callback (the driver's own propose/fold)")
    if socket:
        what.append(f"{SOCKET_ENV}={socket} (the Code Memory socket)")
    raise WebBenchRefusal(
        f"double-learning: this lane refuses {', '.join(what)}. The native plugin learns "
        f"inside its own container -- its post_tool hook, its fold, its save -- and a second "
        f"Code Memory path beside it would fold one conversation twice. Run a "
        f"single-conversation native lane instead of asking for both.",
        code="double-learning")


# -- versions, attested from what ran ------------------------------------------------------
def versions_of_run(docker_fn, image, plugin_dir, pins):
    """The CLI and plugin versions the run actually used, read from the container and install.

    Not `pins.vibe_channel`: the channel is what the lane *asked* for, and a report that
    restates it cannot tell which CLI version actually ran. `vibe --version` in the image and
    the installed `plugin.json` are what ran.
    """
    done = docker_fn(["run", "--rm", "--entrypoint", "vibe", image, "--version"],
                     check=False, timeout=180)
    cli = ""
    if getattr(done, "returncode", 1) == 0:
        lines = [line.strip() for line in (done.stdout or "").splitlines() if line.strip()]
        cli = lines[0] if lines else ""
    document = _json(os.path.join(str(plugin_dir), "plugin.json")) or {}
    plugin = str(document.get("version") or "")
    if not cli or not plugin:
        raise WebBenchRefusal(
            f"no-version: the versions this lane would attest are not readable -- "
            f"`vibe --version` in {image} answered {cli or (getattr(done, 'stderr', '') or '')!r} "
            f"and {os.path.join(str(plugin_dir), 'plugin.json')} states {plugin!r}. A run whose "
            f"versions cannot be read is not attested, and the pin is not a substitute.",
            code="no-version")
    try:
        cli = session_mod.stable_cli_version(cli)
    except NativeRefusal as error:
        raise WebBenchRefusal(str(error), code="no-version") from error
    return {"cli": cli, "channel": pins.vibe_channel, "plugin": plugin, "image": image,
            "pins_fingerprint": pins.fingerprint(), "base_image": pins.base_image,
            "python": pins.python,
            "source": ("read from what ran -- `vibe --version` inside the image and the "
                       "installed plugin.json -- not from `vibe_channel`")}


# The harness's own guard, registered inside the agent container: its scripts travel with the
# mounted `$VIBE_HOME` (the directory is not otherwise in the image) and `hooks.toml` names the
# same file by the CONTAINER path, so the hook the CLI runs is the hook the host can read.
GUARD_SCRIPTS = ("vibe_hook.py", "net_guard.py", "code_memory_hook.py")
GUARD_PROBE = "echo https://github.com/probe"


def guard_command(pins):
    return f"python3 {os.path.join(pins.vibe_home, 'hooks', 'vibe_hook.py')}"


def install_guard(vibe_dir, pins, source=None):
    """Write the container's `hooks.toml` with `pre_tool` ONLY, and prove the hook refuses.

    `post_tool` is deliberately absent: that entry is the harness Code Memory relay, and this
    lane has one learner (design D6). Its presence, or a `TE_VIBE_CODE_MEMORY_SOCKET` spelled in
    the file, is a refusal rather than something to comment out.
    """
    target = os.path.join(vibe_dir, "hooks")
    os.makedirs(target, exist_ok=True)
    source = source or os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                    "guards")
    for name in GUARD_SCRIPTS:
        shutil.copyfile(os.path.join(source, name), os.path.join(target, name))
    path = os.path.join(vibe_dir, "hooks.toml")
    with open(path, "w", encoding="utf-8") as stream:
        stream.write(f'[[hooks]]\nname = "te-benchmark-pre-tool"\ntype = "pre_tool"\n'
                     f'command = {json.dumps(guard_command(pins))}\n')
    with open(path, encoding="utf-8") as stream:
        text = stream.read()
    if "post_tool" in text or SOCKET_ENV in text:
        raise WebBenchRefusal(
            f"double-learning: {path} registers the harness post_tool relay; this lane has one "
            f"learner and it is the plugin's", code="double-learning")
    return probe_guard(vibe_dir)


def probe_guard(vibe_dir, binary=None):
    """Feed the container's own hook its forbidden command; only `deny` is accepted."""
    script = os.path.join(vibe_dir, "hooks", "vibe_hook.py")
    probe = json.dumps({"hook_event_name": "pre_tool", "tool_name": "file_system.bash",
                        "tool_input": {"command": GUARD_PROBE}})
    done = subprocess.run([binary or sys.executable, script], input=probe,
                          capture_output=True, text=True, timeout=60)
    try:
        decision = json.loads(done.stdout or "{}").get("decision")
    except ValueError:
        decision = None
    if decision != "deny":
        raise WebBenchRefusal(
            f"no-net-guard: the guard at {script} answered "
            f"{(done.stdout or done.stderr or '').strip()[:200]!r} to its own forbidden "
            f"command instead of denying it", code="no-net-guard")
    return True


def repo_remote(repo):
    """The repository identity of the checkout the evaluator grades, as git states it.

    `TOKENECONOMIZER_REPO` is what the plugin files its state under, so it has to be the real
    remote: a fabricated one would give the run a repository key no checkout has, and the same
    Web-Bench checkout graded twice would look like two repositories.
    """
    root = os.path.realpath(str(repo))
    try:
        done = subprocess.run(["git", "-C", root, "remote", "get-url", "origin"],
                              capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        done = None
    if done is not None and done.returncode == 0 and done.stdout.strip():
        return done.stdout.strip()
    # No remote: the checkout's own path is its identity, stated as such rather than invented.
    return f"file://{root}"


# -- the official evaluator, in a container ------------------------------------------------
def eval_image(pins):
    """The evaluator image tag: one per evaluator pin set (`Pins.eval_fingerprint`)."""
    return f"{EVAL_IMAGE}:{pins.eval_fingerprint()[:12]}"


def require_eval_image(docker_fn, tag):
    """The evaluator image is there, or a refusal naming the build that would produce it."""
    done = docker_fn(["image", "inspect", tag], check=False, timeout=120)
    if getattr(done, "returncode", 1) != 0:
        detail = (getattr(done, "stderr", "") or "").strip().splitlines()
        raise WebBenchRefusal(
            f"no-evaluator-image: {tag} is not built "
            f"({detail[-1] if detail else 'docker image inspect failed'}). The official "
            f"evaluator runs in its own container; build it with "
            f"`python -m te_harness.docker_native.webbench --build-evaluator` before a run.",
            code="no-evaluator-image")
    return tag


def build_eval_image(pins, run_dir, binary="docker", root=None, log=print):
    """Build (or reuse) the evaluator image: Node, the Playwright the evaluator shells out to."""
    tag = eval_image(pins)
    root = image_mod.checkout_root(root)
    dockerfile = os.path.join(root, "experiments", "docker", "webbench-eval", "Dockerfile")
    if not os.path.isfile(dockerfile):
        raise WebBenchRefusal(f"no-evaluator-image: {dockerfile} is absent", code="no-evaluator-image")
    context = os.path.join(run_dir, "build-eval")
    os.makedirs(context, exist_ok=True)
    shutil.copyfile(dockerfile, os.path.join(context, "Dockerfile"))
    log(f"building {tag}")
    image_mod.docker(["build", "-t", tag, "--build-arg", f"NODE_IMAGE={pins.eval_node_image}",
                      "--build-arg", f"PLAYWRIGHT={pins.eval_playwright}",
                      "-f", os.path.join(context, "Dockerfile"), context],
                     binary=binary, timeout=3600)
    log(f"evaluator image {tag} built")
    return tag


def evaluator_checkout(root=None):
    """The Web-Bench checkout the evaluator runs from, or a refusal naming what is missing."""
    if root is None:
        explicit = (os.environ.get(CHECKOUT_ENV) or "").strip()
        if not explicit:
            raise WebBenchRefusal(
                f"no-evaluator: {CHECKOUT_ENV} is unset, so the lane cannot find the Web-Bench "
                f"checkout the official evaluator runs from. Set it to the built monorepo.",
                code="no-evaluator")
        root = explicit
    root = os.path.realpath(str(root))
    entry = os.path.join(root, EVAL_SCRIPT)
    if not os.path.isdir(os.path.join(root, "apps")):
        raise WebBenchRefusal(
            f"no-evaluator: {root} is not a Web-Bench checkout -- {EVAL_SCRIPT} is not there",
            code="no-evaluator")
    if not os.path.isfile(entry):
        raise WebBenchRefusal(
            f"no-evaluator: the Web-Bench evaluator is not built: {entry} is missing. Run "
            f"`rush build --to @web-bench/eval` in {root}.", code="no-evaluator")
    return root


class DockerEvalSession(_bench._EvalSession):
    """The official evaluator, in a container, sharing the host session's rendezvous.

    Everything above the process is the host lane's own code (`_EvalSession`): the agent
    endpoint, the request/event queues, the attempt regex and the config. Only two seams move --
    the endpoint the evaluator is told to call, and how the process is spawned -- so the Docker
    lane cannot drift from the benchmark's protocol, and the verdict rules stay untouched.
    """

    def __init__(self, project, repo, session_dir, *, retry, tasks, binary="docker", image="",
                 name="", reply_timeout=1800, log_level="info", max_workers=4, seed_tree=None,
                 log=print):
        self.binary = binary or os.environ.get(session_mod.DOCKER_BIN_ENV) or "docker"
        self.image = image
        self.log = log
        self._max_workers = max(1, int(max_workers))
        self.name = (name or f"te-webbench-eval-{os.getpid()}")[:63]
        super().__init__(project, repo, session_dir, retry=retry, tasks=tasks, node="node",
                         reply_timeout=reply_timeout, log_level=log_level,
                         max_workers=max_workers, seed_tree=seed_tree)

    # -- the two seams --------------------------------------------------------------------
    def agent_endpoint(self, port):
        """What the evaluator must call: the driver, reached from inside a container."""
        return f"http://{HOST_ALIAS}:{port}/message"

    def _spawn(self, entry, config_path):
        """`node apps/eval/dist/index.js ...`, in the evaluator image, on the host's names."""
        args = ["run", "--rm", "--name", self.name,
                "--add-host", f"{HOST_ALIAS}:host-gateway",
                "-v", f"{os.path.realpath(self.repo)}:{os.path.realpath(self.repo)}",
                "-v", f"{self.dir}:{self.dir}",
                "-w", os.path.join(os.path.realpath(self.repo), EVAL_DIR),
                "-e", "NO_COLOR=1", "-e", "FORCE_COLOR=0",
                "-e", f"MAX_TEST_WORKERS={self._max_workers}"]
        preload = os.path.dirname(getattr(_bench, "UNDICI_PRELOAD", "") or "")
        if os.path.isdir(preload):
            args += ["-v", f"{preload}:{preload}:ro",
                     "-e", f"NODE_OPTIONS=--import {os.path.join(preload, 'webbench_undici_preload.mjs')}"]
        args += [self.image, "node", entry, "--auto-run", "--config", config_path,
                 "--without-local-config"]
        self.log(f"evaluator container {self.name} from {self.image}")
        return subprocess.Popen([self.binary] + args, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, bufsize=1,
                                start_new_session=True)

    def close(self):
        """Remove the container FIRST, then let the host session close its rendezvous."""
        image_mod.docker(["rm", "-f", self.name], binary=self.binary, check=False, timeout=300)
        super().close()


# -- the free proof ------------------------------------------------------------------------
class Proof:
    """Two Web-Bench attempts on a scripted provider: what the native path really did.

    One `Series`, one conversation per task, one container each, in a workspace bind-mounted
    at its own host path. The document this produces is read back from the plugin's and the
    provider's files -- `folded.json`, the ledger row, the digest's read units, the provider's
    `requests.jsonl` -- and never from what the run was configured to do.
    """

    def __init__(self, series, tasks=TASKS, script=None):
        self.series = series
        self.tasks = tuple(tasks)
        self.script = os.path.abspath(script) if script else _script_path()
        self.exports = {}
        self.image = ""
        self.blocks_seen = {}
        self.results_root = series.results_root

    @classmethod
    def launch(cls, root, *, tasks=TASKS, checkout=None, pins=None, seed=0, model="fake",
               agent="vibe", remote=None, script=None, log=print):
        if not remote:
            raise WebBenchRefusal(
                "no-checkout: a Web-Bench Series files its state under the repository's own "
                "identity (`TOKENECONOMIZER_REPO`), so it needs the remote the checkout really "
                "has -- a fabricated one would key the state to a repository that does not "
                "exist", code="no-checkout")
        series = Series.launch(root, workload=SCENARIO, agent=agent, model=model,
                               arm="code-memory-only", seed=seed, repo_remote=remote,
                               checkout=checkout, pins=pins, log=log)
        return cls(series, tasks=tasks, script=script)

    @property
    def pins(self):
        return self.series.pins

    # -- the run --------------------------------------------------------------------------
    def workspace(self, label):
        return os.path.join(self.series.root, "attempts", label, "ws")

    def run(self, image=None, binary=None, log=print):
        self.image = self.series.prepare(image=image, binary=binary)
        self.results_root = self.series.results_root
        # The same guard the runner registers, registered the same way: one implementation, so
        # the proof cannot attest a hook shape the lane does not use.
        install_guard(self.series.vibe_dir, self.pins)
        for index, task in enumerate(self.tasks, start=1):
            label = f"{index:02d}"
            workspace = self.workspace(label)
            if os.path.isdir(workspace):
                shutil.rmtree(workspace)
            os.makedirs(workspace)
            _write_fixture(workspace)
            before = self.blocks()
            self.exports[label] = self.series.run_session(
                task, label=label, script=self.script, workspace=workspace, image=self.image,
                binary=binary, settings=self.settings(), log=log)
            self.blocks_seen[label] = self.blocks() - before
        return self

    def settings(self):
        """What the container is told: Code Memory on, and where its guard logs its refusals.

        The guard log is written inside the mounted `$VIBE_HOME`, so the line it appends in
        the container is the line the host counts -- that is what makes "the hook fired" a
        reading rather than a claim.
        """
        return {"TE_CODE_MEMORY": "on",
                net_guard.LOG_ENV: os.path.join(self.pins.vibe_home, "net_guard_blocks.jsonl")}

    def guard_log(self):
        return os.path.join(self.series.vibe_dir, "net_guard_blocks.jsonl")

    def blocks(self):
        """How many refusals the guard has written so far (host view of the container's file)."""
        try:
            with open(self.guard_log(), encoding="utf-8") as stream:
                return sum(1 for line in stream if line.strip())
        except OSError:
            return 0

    # -- what the run left ----------------------------------------------------------------
    def labels(self):
        return sorted(self.exports)

    def records(self):
        return [self.exports[label].write() | {"label": label} for label in self.labels()]

    def versions(self, binary="docker"):
        install = getattr(self.series, "install", "") or os.path.join(
            self.series.vibe_dir, "plugins", "tokeneconomizer")
        return versions_of_run(
            lambda args, **kwargs: image_mod.docker(args, binary=binary, **kwargs),
            self.image, install, self.pins)

    def hooks(self):
        """The hook types the install declares, and the ones the run's own records prove fired."""
        install = getattr(self.series, "install", "") or os.path.join(
            self.series.vibe_dir, "plugins", "tokeneconomizer")
        registered = list(image_mod.hook_types(os.path.join(install, "ai.mistral.vibe",
                                                           "hooks.toml")))
        observations = export_mod.read_observations(self.pins, self.series.root,
                                                   self.series.state_dir)
        per_session = {}
        for unit in observations:
            per_session[str(unit.get("session") or "")] = per_session.get(
                str(unit.get("session") or ""), 0) + 1
        fired = {record["label"]: {"post_tool_observations":
                                   per_session.get(record["session_id"], 0),
                                   "folded": bool(record.get("fold", {}).get("folded")),
                                   "saved": export_mod.used_tokens(record.get("save")) > 0}
                 for record in self.records()}
        missing = [label for label, seen in fired.items()
                   if not (seen["post_tool_observations"] and seen["folded"] and seen["saved"])]
        if missing:
            raise WebBenchRefusal(
                f"no-trace: conversation(s) {', '.join(missing)} have no post_tool observation, "
                f"no fold or no save -- the native path did not run for them, so the proof "
                f"cannot be attested (state kept at {self.series.root})", code="no-trace")
        guard = {"log": self.guard_log(), "blocks": dict(self.blocks_seen),
                 "source": "the pre_tool guard's own line, written inside the agent container "
                           "under the mounted $VIBE_HOME"}
        if not any(self.blocks_seen.values()):
            raise WebBenchRefusal(
                f"no-trace: the pre_tool guard wrote no refusal, so nothing proves the "
                f"container ran this lane's hooks (log {self.guard_log()})", code="no-trace")
        return {"registered": registered, "fired": fired, "guard": guard,
                "source": "hooks.toml in the mounted install; the observations are the digest's "
                          "own read units, folded.json is the plugin's, the save is its ledger row"}

    def delivery(self):
        """The LATER conversation's own requests, and what the native path put in them."""
        out = {"header": DELIVERY_HEADER, "requests": [], "sessions": []}
        for label in self.labels()[1:]:
            for index, request in enumerate(self.series.requests(label)):
                text = self.series.texts(request)
                if DELIVERY_HEADER in text:
                    out["requests"].append({"label": label, "index": index,
                                            "occurrences": text.count(DELIVERY_HEADER)})
                    if label not in out["sessions"]:
                        out["sessions"].append(label)
        return out

    def roots(self):
        """Where each conversation really ran: the plugin's own record of its cwd."""
        out = {}
        for label in self.labels():
            record = export_mod.session_record(self.pins, self.series.session_dir(label),
                                              self.exports[label].session_id,
                                              self.series.state_dir) or {}
            cwd = record.get("cwd") or ""
            out[label] = {"attested_root": cwd, "expected": self.workspace(label),
                          "agrees": bool(cwd) and os.path.realpath(cwd) == os.path.realpath(
                              self.workspace(label)),
                          "repo_key": (self.series.document.get("sessions") or [{}])[0].get(
                              "repo_key", "")}
        return out

    def isolation(self, root=None, remote=None):
        """A second Series beside this one shares nothing: fresh identity, empty state."""
        other = Series.launch(root or self.results_root or self.series.results_root,
                              workload=SCENARIO, agent="vibe", model="fake",
                              arm="code-memory-only", seed=(self.series.identity.seed + 1),
                              repo_remote=remote or self.series.repo_remote,
                              pins=self.pins, log=lambda *_a, **_k: None)
        return {"series": self.series.run_id, "other": other.run_id,
                "distinct_identity": other.document["identity_fingerprint"]
                != self.series.document["identity_fingerprint"],
                "distinct_state_root": os.path.realpath(other.state_dir)
                != os.path.realpath(self.series.state_dir),
                "other_repo_keys": other.repo_keys(), "other_stock": len(other.stock())}

    def document(self):
        hooks = self.hooks()
        versions = self.versions()
        roots = self.roots()
        disposition = self.delivery()
        isolation = self.isolation()
        if not disposition["sessions"]:
            raise WebBenchRefusal(
                f"no-trace: no later conversation's request carries the delivered block "
                f"({DELIVERY_HEADER!r}); the native path delivered nothing to a model, so the "
                f"proof cannot claim it did (requests: "
                f"{ {label: len(self.series.requests(label)) for label in self.labels()} })",
                code="no-trace")
        return {
            "ticket": TICKET, "lane": LANE, "schema": SCHEMA, "scenario": SCENARIO,
            "series": {"run_id": self.series.run_id, "root": self.series.root,
                       "state_dir": self.series.state_dir, "vibe_dir": self.series.vibe_dir,
                       "repo_remote": self.series.repo_remote,
                       "identity_fingerprint": self.series.document.get("identity_fingerprint")},
            "tasks": list(self.tasks),
            "conversations": len(self.labels()),
            "versions": versions,
            "hooks": hooks,
            "fold": {"conversations": len(export_mod.folded(self.pins, self.series.root,
                                                            self.series.state_dir) or {}),
                     "source": "folded.json (the plugin's own record of a finished session)"},
            "save": {label: {"tokens": export_mod.used_tokens(record.get("save")),
                             "usage_status": (record.get("save") or {}).get("usage_status")}
                     for label, record in zip(self.labels(), self.records())},
            "delivery": disposition,
            "roots": roots,
            "isolation": isolation,
            "basis": dict(PROOF_BASIS),
        }

    def write(self, name="proof.json"):
        document = self.document()
        path = os.path.join(self.series.root, name)
        with open(path, "w", encoding="utf-8") as stream:
            json.dump(document, stream, indent=2, sort_keys=True)
            stream.write("\n")
        return path


def _write_fixture(workspace):
    """The one file the attempt's workspace carries, and the sha256 the proof states."""
    path = os.path.join(workspace, "pkg", "alpha.py")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as stream:
        stream.write(FIXTURE)
    return path


def _script_path():
    root = image_mod.checkout_root()
    return os.path.join(root, "experiments", SCRIPT)


def _json(path):
    try:
        with open(path, encoding="utf-8") as stream:
            return json.load(stream)
    except (OSError, ValueError):
        return None


# -- the documented control commands --------------------------------------------------------
def main(argv=None):
    """`python -m te_harness.docker_native.webbench` : the lane's own control commands.

    `--build-evaluator`   build (or reuse) the pinned evaluator image;
    `--evaluator PROJECT` run the official evaluator in a container for one task of PROJECT and
                          report what arrived. A run that cannot happen refuses with its
                          blocker and exits non-zero -- never a host run, never a verdict it
                          did not produce.
    """
    import argparse
    import sys as _sys

    parser = argparse.ArgumentParser(prog="te_harness.docker_native.webbench")
    parser.add_argument("--build-evaluator", action="store_true")
    parser.add_argument("--evaluator", metavar="PROJECT")
    parser.add_argument("--run-root", default=None)
    parser.add_argument("--docker", default=os.environ.get("TE_DOCKER_BIN") or "docker")
    args = parser.parse_args(argv)
    pins = load_pins()
    if args.build_evaluator:
        root = args.run_root or os.path.join(image_mod.checkout_root(), "experiments",
                                             ".native-runs", "evaluator-build")
        os.makedirs(root, exist_ok=True)
        require_docker(args.docker)
        print(build_eval_image(pins, root, binary=args.docker))
        return 0
    if args.evaluator:
        return _evaluator_command(args)
    parser.print_help()
    return 2


def _evaluator_command(args):
    """One real evaluator attempt, reported as it happened (see `main`)."""
    import sys as _sys

    try:
        checkout = evaluator_checkout()
        tag = require_eval_image(lambda a, **k: image_mod.docker(a, binary=args.docker, **k),
                                 eval_image(load_pins()))
    except WebBenchRefusal as refused:
        print(f"REFUSED [{refused.code}] {refused}", file=_sys.stderr)
        return 3
    root = args.run_root or os.path.join(image_mod.checkout_root(), "experiments",
                                         ".native-runs", "evaluator")
    session_dir = os.path.join(root, f"_eval_{args.evaluator}")
    os.makedirs(session_dir, exist_ok=True)
    tasks = _first_task(checkout, args.evaluator)
    session = DockerEvalSession(args.evaluator, checkout, session_dir, retry=1, tasks=tasks,
                                binary=args.docker, image=tag, reply_timeout=120, max_workers=1)
    try:
        started = session.next_event("started", 300)
        if started is None:
            print(f"REFUSED [evaluator-failed] the evaluator container announced no attempt "
                  f"(exited={session.finished}, rc={session.exit_code}); "
                  f"log {os.path.join(session_dir, 'evaluator.log')}", file=_sys.stderr)
            return 4
        request, reply = session.next_request(300)
        if request is not None:
            reply.put({"files": {}, "inputTokens": 0, "outputTokens": 0})
        verdict = session.next_event("verdict", 300)
        print(json.dumps({"started": started, "asked_for_files": request is not None,
                          "verdict": verdict, "session_dir": session_dir}, indent=2))
        return 0
    finally:
        session.close()


def _first_task(checkout, project):
    path = os.path.join(checkout, "projects", project, "tasks.jsonl")
    with open(path, encoding="utf-8") as stream:
        for line in stream:
            if line.strip():
                document = json.loads(line)
                return [{"instance_id": document.get("id"), "repo": f"@web-bench/{project}"}]
    raise WebBenchRefusal(f"no-evaluator: {path} carries no task", code="no-evaluator")


if __name__ == "__main__":
    raise SystemExit(main())
