"""Vibe on the HISTORICAL SWE-Bench lane (#166): the real CLI in the official image, no plugin.

This is the *free half* of #166, and it is deliberately a third thing rather than a fourth
entry in `te_harness.swebench.RUNNERS`:

    te_harness.swebench:make_runner --agent vibe   the PLUGIN lane (#143), a derived image, the
                                                   plugin's five hooks, a series volume, a
                                                   scripted provider, and it refuses a result
                                                   without that evidence
    THIS MODULE                                    the HISTORICAL cycle: the instance's own
                                                   official image, one container per task, one
                                                   `vibe -p` in it, the official grader, and
                                                   the plugin ABSENT -- no install, no hook,
                                                   no volume, no MCP server, no operator state

The lifecycle is not forked. `ClaudeSwebenchRunner.run_task` runs the whole task -- container
start and stop, the answer-key layers, the Code Memory relay's refusals, patch extraction, the
official eval script + `get_eval_report`, `run_config.json`, the row -- and this module
overrides only the seams where an agent is itself:

    __init__                    Mistral auth, the pinned model, the transport
    _start                      `docker run` the official image with the CLI and one home
    _segment                    one `vibe -p`, streamed, then the CLI's own export
    _row_from_segment           `vibe.export_usage`'s row IS the row
    _build_guard                refused: Vibe has no streaming spiral adapter yet
    _install_net_guard          `hooks.toml` in the Vibe home, not `settings.json`
    _open_code_memory_channel     `hooks.toml` again, and a probe of THAT command
    _write_run_config/run_task  what this lane is, recorded where a reader finds it

**The isolated home.** `vibe.write_config` (the transport module) is the only writer of
`config.toml`: one pinned provider, one pinned model, telemetry and update checks off, and
`disabled_plugins = ["*"]`. Nothing is copied from an operator's `$VIBE_HOME` -- no plugins,
no tools, no MCP servers -- because the home is created per task under the run directory and
bind-mounted at a fixed path inside the container. A home that already carries a plugin
install is REFUSED by name (`plugin-install`), as is any request to put one there: the whole
point of #154 is a lane where the benchmark is the only learner.

The one thing the home does carry is the BENCHMARK's own hook (the answer-key guard, and the
Code Memory relay when the arm arms it), registered in `hooks.toml` exactly as the host
Vibe lane registers it (`te_harness.webbench.VibeWebBenchRunner._write_hooks`). That is the
control the Claude, Copilot and Codex historical lanes carry too -- it is the harness's, not
the operator's and not the plugin's.

**The CLI.** The official images carry no Vibe and this lane does not build an image, so the
host install is bind-mounted READ-ONLY at its own absolute path -- the same posture as the
bind-mounted `claude` binary -- so the CLI's interpreter resolves through that path's
shebang. Only a Linux install can execute in a Linux image, so `require_container_install`
reads the interpreter's own magic bytes and refuses (`host-install`) on a Darwin tree instead
of paying for a task that dies with `exec format error`. `TE_VIBE_ROOT` names another tree.

**Accounting.** `vibe.export_usage` prices the CLI's `export.json`: the same
`input_tokens` / `cache_read_input_tokens` / `cache_creation_input_tokens` / `output_tokens`
fields the other lanes' rows carry, `cost_usd_vendor` null (dollars here are an API estimate,
never a vendor charge), and a run that left no export records UNKNOWN (null), never zero.

**The lane is NOT qualified.** `experiments/qualification.json` states that in a row of its
own (tracker #166), so a launch is refused `unqualified-lane` -- a code `--development`
converts -- instead of slipping through as `no-qualification` or being dressed as a campaign.
One container session HAS run it (#166's free proof): Vibe 3.2.1 inside the instance's own
official image, one `file_system.bash` call, a real diff, and `get_eval_report`'s report over
62 test ids. That session attempts no fix, so the `resolved: true` it produced is the pinned
row's known defect (ADR-0007), not a fix -- and no paid task has been taken on the lane, so
nothing here is attested.
"""
import glob
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path

from tokeneconomizer import api_pricing, pricing
from tokeneconomizer.trace.vibe import to_claude

from te_bench import comparative
from te_bench.code_memory_channel import (DOCKER_HOST_ALIAS, CodeMemoryChannel,
                                        CodeMemoryChannelNotArmed)

from . import swebench as base
from .diagnostic_grading import replay_control
from .grading_audit import audit_row, COHERENT
from .pinned_exports import canonical_sha256
from . import vibe
from .guards import code_memory_hook, net_guard

__all__ = [
    "AGENT", "LANE", "PROTOCOL_CONFIGURATION", "PLUGIN", "EFFORT_LEVELS", "KEY_ENV",
    "CODE_MEMORY_ENV", "VIBE_ROOT_ENV", "PLUGIN_ENV", "AGENT_HOME", "CONTAINER_HOME",
    "CONTAINER_EXPORT", "VIBE_HOME_DIR", "VIBE_EXPORT_DIR", "TESTBED", "GUARD_SCRIPT",
    "EXPORT_KEYS", "UNRUNNABLE_OUTCOMES", "RELEASE_ENV", "guard_script", "guard_script_name",
    "VibeSwebenchRefusal", "require_vibe_agent", "require_no_scaffold",
    "require_no_plugin_install", "plugin_installs", "require_pinned_model",
    "require_effort", "host_cli", "HOST_BIN_ENV", "install_root", "container_platform",
    "require_container_install",
    "paths", "install_home", "home_manifest", "hooks_written", "write_hooks", "exec_command",
    "disabled_tools", "release_requested", "missing_export_row", "require_ran", "export_line",
    "record_export",
    "assistant_text", "make_runner", "VibeHistoricalSwebenchRunner",
]

# The agent label this lane answers to. Not a WRITABLE choice: `RUNNERS` in
# `te_harness.swebench` owns the agent -> runner mapping, and "vibe" there is the plugin lane.
AGENT = "vibe"

# The lane, as `run_config.json` and the row state it. The qualification matrix keys it by
# `agent/runner/configuration`, i.e. vibe/te_harness.vibe_swebench:make_runner/<this>.
LANE = "swebench-vibe-historical"
PROTOCOL_CONFIGURATION = comparative.PROTOCOL

# What a row says about the plugin: absent, not installed-and-silenced (see comparative.PLUGIN).
PLUGIN = comparative.PLUGIN

# Vibe's `--thinking` levels, as `te_harness.webbench` has always passed them.
EFFORT_LEVELS = ("off", "low", "medium", "high", "xhigh", "max")

# The credential travels by NAME through `docker exec -e`, never in argv: the CLI's isolated
# config reads it from this variable and nothing writes it to disk.
KEY_ENV = "MISTRAL_API_KEY"

# Where the benchmark's Vibe hook finds the Code Memory relay (`guards/vibe_hook.py`). Set on
# the CLI process, so the hook the CLI spawns inherits it.
CODE_MEMORY_ENV = "TE_VIBE_CODE_MEMORY_SOCKET"

# The one hook script this lane registers, for both events. It is a LOOSE SCRIPT, not an
# importable module: it imports its two siblings by bare name because Python puts the
# executing script's own directory on `sys.path`, which is also why it is copied in beside
# them rather than imported here.
GUARD_SCRIPT = "vibe_hook.py"

# The host install this lane mounts read-only at its own absolute path.
VIBE_ROOT_ENV = "TE_VIBE_ROOT"

# A CLI THIS HOST can execute, for the between-task mechanism calls (proposer, judge, nudge
# writer). The task container runs the Linux tree `VIBE_BIN` names; the mechanisms run here,
# where that tree raises `exec format error`. One binary cannot serve both -- see `host_cli`.
HOST_BIN_ENV = "TE_VIBE_HOST_BIN"

# An operator-requested plugin install. Never set by this harness; refused by name, because a
# lane that quietly installed one would be the plugin lane wearing the historical lane's name.
PLUGIN_ENV = "TE_VIBE_PLUGIN"

# Releasing the task's official image once its row exists. A paid sequence is ten official
# images of ~4 GB each: keeping every one is nicer for a resume and impossible on a small
# disk. Removing one AFTER its task changes nothing the row measures -- the task was graded
# inside it -- so this is a disk setting, not a protocol one, and it is recorded in
# `run_config.json` for a reader who wonders why the image is gone.
RELEASE_ENV = "TE_SWEBENCH_RELEASE_IMAGE"

# -- the scripted provider (#159) ------------------------------------------------------------
#
# #136's technical qualification runs on a SCRIPTED provider: the real CLI answers, a decision
# module answers it, and no model is called. This lane's CLI runs INSIDE the official task
# image, and that image reaches neither the host nor the registry, so the provider is a
# container on the run's own network -- the same design the native lane uses (D2). Two names
# for one provider, because the two callers live on different sides of the container boundary:
#
#   the task container   http://provider:<port>/v1     the network alias
#   the host mechanisms  http://127.0.0.1:<port>/v1    the published port
#
# Every piece is named by an environment variable and refused by name when absent: a lane that
# defaulted one would either reach Mistral (`TE_VIBE_API_BASE` unset) or `docker pull` an image
# nobody attested. Nothing here pulls, builds or retags.
PROVIDER_SCRIPT_ENV = "TE_VIBE_PROVIDER_SCRIPT"
PROVIDER_IMAGE_ENV = "TE_VIBE_PROVIDER_IMAGE"
PROVIDER_EVIDENCE_ENV = "TE_VIBE_PROVIDER_EVIDENCE"
CONTAINER_BASE_ENV = "TE_VIBE_CONTAINER_API_BASE"
PROVIDER_NETWORK_ENV = "TE_VIBE_PROVIDER_NETWORK"
PROVIDER_PORT_ENV = "TE_VIBE_PROVIDER_PORT"
# The operator's own name for the container. A shared host runs several lanes at once and the
# pid form below is unique but anonymous; naming it is how a reader of `docker ps` knows which
# window a container belongs to. Unset, the pid form is used.
PROVIDER_NAME_ENV = "TE_VIBE_PROVIDER_NAME"
PROVIDER_ALIAS = "provider"
PROVIDER_PORT = 8000
PROVIDER_READY = "ready.json"
PROVIDER_REQUESTS = "requests.jsonl"
# The server is this checkout's own, mounted read-only; the kit it imports is the local
# pilot's (`tests/drivers/vibe_local.py`), never a copy.
PROVIDER_SERVER = os.path.join("experiments", "docker", "provider_server.py")
PROVIDER_KIT = os.path.join("tests", "drivers")

# The container paths are FIXED, not derived from the host: `<run>/vibe-home` and
# `<run>/vibe-export` are mounted here, so every artifact the CLI writes is evidence on the
# host before the container is removed (export.json, the native session journal, the warning
# trail). The Claude runner's own home is reused for the agent's `$HOME`.
AGENT_HOME = "/tmp/agent-home"
CONTAINER_HOME = "/tmp/vibe-home"
CONTAINER_EXPORT = "/tmp/vibe-export"
VIBE_HOME_DIR = "vibe-home"
VIBE_EXPORT_DIR = "vibe-export"
TESTBED = "/testbed"

# The keys `record_export` copies out of the CLI's `export.json`: one line per invocation, and
# `outcome` is the terminal `te_bench.comparative` counts for this host.
EXPORT_KEYS = ("session_id", "outcome", "exit_code", "stop_reason", "steps",
               "started_at", "ended_at")

# The outcomes that say the CLI never ran the task. They fail IDENTICALLY on every task, so
# they stop the sweep at the first one rather than filling the tree with rows that look like
# a model that tried and missed (`vibe.invoke` raises for the same three).
UNRUNNABLE_OUTCOMES = ("config_error", "usage_error", "infrastructure_failure")


def reserve_price(kind):
    """Optionally reserve the entire CLI allowance before launch, even on a crash.

    TE_VIBE_BUDGET_FILE is shared by the sequential drivers. Supply remaining_cents
    after prior spend and task_cents / optimizer_cents per invocation. Vibe checks
    --max-price between requests, so leave a margin for the final request.
    """
    path = os.environ.get("TE_VIBE_BUDGET_FILE")
    if not path:
        return None
    import fcntl

    with open(path, "r+", encoding="utf-8") as ledger:
        fcntl.flock(ledger, fcntl.LOCK_EX)
        budget = json.load(ledger)
        cents = budget[kind + "_cents"]
        left = budget["remaining_cents"]
        if type(cents) is not int or type(left) is not int or not 0 < cents <= left:
            raise VibeSwebenchRefusal("Insufficient Vibe budget", code="budget")
        budget["remaining_cents"] -= cents
        ledger.seek(0)
        json.dump(budget, ledger)
        ledger.truncate()
        ledger.flush()
        os.fsync(ledger.fileno())
    return f"{cents / 100:.2f}"


class VibeSwebenchRefusal(RuntimeError):
    """This lane cannot run as asked, and the reason has a stable name.

    `code` is one of `unknown-agent`, `scaffold`, `plugin-install`, `unknown-model`,
    `unknown-effort`, `optimizer-model`, `host-install`, `no-spiral`, `cli-refused`. Nothing
    here returns a warning, a silent fallback or a zero: a refusal is raised before the task
    it would have paid for, or (for `cli-refused`) at the first task that proves the
    configuration cannot work at all.
    """

    code = "vibe-swebench"

    def __init__(self, message, code=None):
        super().__init__(message)
        self.code = code or type(self).code

    def as_dict(self):
        return {"code": self.code, "message": str(self)}


# -- what this lane refuses to be ------------------------------------------------------------
def require_vibe_agent(agent):
    """The `vibe` label, or a refusal: a Vibe runner under another name files wrong rows."""
    label = str(agent or "").strip().lower()
    if label != AGENT:
        raise VibeSwebenchRefusal(
            f"unknown-agent: this is the Vibe lane and it answers to --agent {AGENT!r} "
            f"only; asked for {agent!r}. Running it under another label would file Vibe rows "
            f"under that agent's name, which is wrong numbers rather than an error.",
            code="unknown-agent")
    return AGENT


def require_no_scaffold(scaffold, env=None):
    """Refuse an external tool scaffold: this lane installs none, and must not pretend to.

    `rtk`, `serena` and `repomap` are wired into the OTHER historical lanes' agent
    configuration files (CLAUDE.md, `.github/copilot-instructions.md`, `AGENTS.md`,
    `config.toml`) and into their MCP wiring. None of that exists on a lane whose home is one
    `config.toml` this module writes, so accepting the name would run NATIVE while the driver
    filed the rows under the scaffold's -- the failure `run_experiment.load_runner` refuses
    out loud.
    """
    env = os.environ if env is None else env
    named = scaffold or env.get("TE_SCAFFOLD")
    if named:
        raise VibeSwebenchRefusal(
            f"scaffold: {named!r} cannot be installed on the historical Vibe lane. The "
            f"scaffolds are wired into the other agents' instruction files and MCP "
            f"configuration, and this lane's home is one isolated `config.toml` with no "
            f"plugin, no tool and no MCP server. Run the scaffold arms on the lane that "
            f"installs them, or drop the scaffold.",
            code="scaffold")
    return True


def plugin_installs(home):
    """The plugin names an existing Vibe home already carries, read from disk.

    Vibe keeps installs under `$VIBE_HOME/plugins/<name>/`, each with a `plugin.json`; the
    session LOG also records the packages a run loaded (`logs/session/plugins/packages`), and
    that is a record of what happened, not an install, so it is not read here.
    """
    root = os.path.join(str(home), "plugins")
    found = []
    for base_dir, _dirs, files in os.walk(root):
        if "plugin.json" in files:
            found.append(os.path.basename(base_dir))
    return sorted(set(found))


def require_no_plugin_install(home=None, env=None):
    """Refuse a lane that would carry a Vibe plugin install, naming the plugin.

    Two ways one can appear, and both are refused rather than ignored:

      * a caller names one (`TE_VIBE_PLUGIN`), usually by reusing a launch script written for
        the native lane;
      * the home this lane is about to use already has one installed.

    The plugin lane exists (#143) and states its own evidence; this one exists because the
    comparative benchmark needs a lane with NO plugin on it (#154/#155), so an install here is
    not a configuration choice, it is the other lane.
    """
    env = os.environ if env is None else env
    requested = str(env.get(PLUGIN_ENV) or "").strip()
    if requested:
        raise VibeSwebenchRefusal(
            f"plugin-install: {PLUGIN_ENV}={requested!r} asks this lane to carry a Vibe "
            f"plugin, and the historical lane runs with none -- no plugin install, no plugin "
            f"hook, no series volume, no MCP server. The plugin lane is `--agent vibe` on "
            f"`--runner te_harness.swebench:make_runner` (#143); this one is its ABSENCE.",
            code="plugin-install")
    found = plugin_installs(home) if home else []
    if found:
        raise VibeSwebenchRefusal(
            f"plugin-install: {home} already carries {', '.join(found)}. This lane's Vibe "
            f"home is built from `vibe.write_config` alone -- no operator plugin, no tool, no "
            f"MCP server -- so a home with an install in it is the wrong home.",
            code="plugin-install")
    return True


def require_pinned_model(model):
    """The billed model, or `unknown-model`: a tariffed Mistral id, never a router directive."""
    try:
        return vibe.normalize_model(model)
    except RuntimeError as e:
        raise VibeSwebenchRefusal(f"unknown-model: {e}", code="unknown-model")


def require_effort(effort):
    """`--thinking`'s level, validated here so a typo fails before task 0."""
    level = str(effort or "high").strip()
    if level not in EFFORT_LEVELS:
        raise VibeSwebenchRefusal(
            f"unknown-effort: TE_EFFORT_LEVEL={level!r} is not one of {list(EFFORT_LEVELS)}. "
            f"Thinking level is part of the cost basis, so it is set explicitly rather than "
            f"left to the CLI's default.", code="unknown-effort")
    return level


# -- the CLI this lane mounts ----------------------------------------------------------------
# The first four bytes of the interpreter the mounted install runs under. Read rather than
# assumed: whether a host tree can execute in a Linux container is a property of ITS bytes,
# not of the machine this process happens to run on (a Linux tree on a Mac works; a Darwin
# one never does).
_INTERPRETER_PLATFORMS = {
    b"\x7fELF": "linux",
    b"\xcf\xfa\xed\xfe": "darwin",
    b"\xce\xfa\xed\xfe": "darwin",
    b"\xca\xfe\xba\xbe": "universal",
}


def interpreter(root):
    """The python the mounted install's `bin/vibe` shebang names, or "" when it names none."""
    for name in ("python3", "python"):
        path = os.path.join(str(root), "bin", name)
        if os.path.isfile(path):
            return os.path.realpath(path)
    found = sorted(glob.glob(os.path.join(str(root), "bin", "python3.*")))
    return os.path.realpath(found[0]) if found else ""


def container_platform(root):
    """`linux` / `darwin` / `universal` for the mounted install, or "" when it will not say."""
    path = interpreter(root)
    if not path:
        return ""
    try:
        with open(path, "rb") as stream:
            head = stream.read(4)
    except OSError:
        return ""
    return _INTERPRETER_PLATFORMS.get(head, "")


def host_is_linux():
    """Whether THIS host can execute the Linux tree it mounts. Monkeypatched by the tests."""
    return sys.platform == "linux"


def install_version(root):
    """The version the mounted tree RECORDS, read from its own installed metadata.

    `vibe.require_install` answers the same question by executing the binary, and a macOS host
    cannot execute the Linux tree it has to mount: the check would refuse a tree that is
    exactly the one the container needs. The distribution's `METADATA` is the tree's own
    statement about itself, not a value the caller supplies.
    """
    pattern = os.path.join(str(root), "lib", "python*", "site-packages",
                           "mistral_vibe-*.dist-info", "METADATA")
    for path in sorted(glob.glob(pattern)):
        try:
            with open(path, encoding="utf-8") as stream:
                for line in stream:
                    if line.startswith("Version:"):
                        version = line.split(":", 1)[1].strip()
                        return f"vibe {version}" if version else ""
        except OSError:
            continue
    return ""


def attested_cli():
    """`(binary, version label)`: the host's CLI when it can run it, else the mounted tree's.

    The normal path is the CLI's own `--version`, which is the strongest answer. The fallback
    exists for one case, and only one: `VIBE_BIN` names a Linux tree while the host is not
    Linux. There the binary cannot execute HERE but is the right one THERE, so the tree is
    attested from its metadata instead of being refused for the host's platform.
    """
    try:
        return vibe.require_install()
    except (RuntimeError, OSError):
        binary = os.environ.get("VIBE_BIN") or ""
        root = install_root(binary) if binary else ""
        if not root or host_is_linux() or container_platform(root) != "linux":
            raise
        label = install_version(root)
        if not any(v in label.split() for v in vibe.VERIFIED_VERSIONS):
            raise VibeSwebenchRefusal(
                f"cli-version: {root} records {label or 'no version'}, and this lane runs "
                f"{', '.join(vibe.VERIFIED_VERSIONS)}; a tree whose own metadata cannot say "
                f"which CLI it holds is not attestable", code="cli-version")
        return binary, label


def host_cli():
    """`(binary, version label)`: a CLI THIS HOST can execute, for the between-task calls.

    One binary cannot serve both sides of this lane. The task container runs the Linux tree
    `VIBE_BIN` names, and the mechanisms call their proposer / judge / nudge-writer on the
    HOST, where that tree does not execute at all (`exec format error`). So the host side is
    resolved apart: `TE_VIBE_HOST_BIN` when set, else whatever install `vibe.require_install`
    finds for this host.

    An empty pair means no side call can be made here. That is stated, not discovered one
    swallowed tick at a time: `optimizer_call` refuses by name, and the fold records the
    refusal on the row.
    """
    binary = (os.environ.get(HOST_BIN_ENV) or "").strip()
    if binary:
        return os.path.realpath(binary), base.cli_version(binary)
    try:
        return vibe.require_install()
    except (RuntimeError, OSError):
        return "", ""


def install_root(binary, env=None):
    """The tree to mount: the one whose `bin/` holds the CLI and the interpreter it runs under.

    A uv-tool install (`~/.local/share/uv/tools/mistral-vibe/bin/vibe`) and a plain venv
    (`.venv/bin/vibe`) have the same shape, so the rule is `<binary>/../..`. `TE_VIBE_ROOT`
    names another tree for a host whose install lives where this rule does not reach.
    """
    env = os.environ if env is None else env
    named = str(env.get(VIBE_ROOT_ENV) or "").strip()
    return os.path.realpath(named or os.path.dirname(os.path.dirname(os.path.realpath(binary))))


def require_container_install(root):
    """Refuse a mounted install whose interpreter cannot execute in the task image.

    The mount is at the tree's OWN path, because Vibe's launcher is a script whose shebang
    names an absolute interpreter. That works for any Linux tree, on any host. It cannot work
    for a Darwin tree: `docker exec` answers `exec format error` on every task, after each
    container has started. So the tree is inspected here, once, at construction.
    """
    platform = container_platform(root)
    if platform and platform != "linux":
        raise VibeSwebenchRefusal(
            f"host-install: {root} is a {platform} install, and this lane bind-mounts it into "
            f"the instance's Linux image at its own path -- so the CLI cannot execute there "
            f"and every task would fail with `exec format error` after its container started. "
            f"Set {VIBE_ROOT_ENV} to a Linux install of the same Vibe version, or run this "
            f"lane on a Linux host.", code="host-install")
    return root


# -- the scripted provider container (#159) --------------------------------------------------
def scripted_provider_requested(env=None):
    """Whether this invocation asked for a scripted provider at all."""
    env = os.environ if env is None else env
    return bool((env.get(PROVIDER_SCRIPT_ENV) or "").strip())


def checkout_root():
    """The repository this package lives in: `experiments/docker/provider_server.py` is in it.

    `experiments/te_harness/vibe_swebench.py` -> three levels up is the checkout.
    """
    return os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def wait_ready(path, timeout=180.0, name="", binary=None):
    """Wait for the provider's OWN readiness file, never a probe request.

    A probe request would land in `requests.jsonl` and change the arithmetic a fold is checked
    against; the server writes the file once its port is bound, so the file is the fact.
    """
    deadline = time.time() + timeout
    while time.time() < deadline:
        if os.path.isfile(path):
            return True
        state = base._run(["docker", "inspect", "-f", "{{.State.Running}}", name])
        if (state.stdout or "").strip() != "true":
            logs = base._run(["docker", "logs", "--tail", "20", name])
            raise VibeSwebenchRefusal(
                f"no-provider: the provider container exited before it bound: "
                f"{((logs.stdout or '') + (logs.stderr or '')).strip()[-1200:]}",
                code="no-provider")
        time.sleep(0.2)
    raise VibeSwebenchRefusal(
        f"no-provider: the provider never bound {os.path.dirname(path) or path} in {timeout}s",
        code="no-provider")


class ScriptedProvider:
    """One provider container for the whole invocation, answering the real CLI (#159).

    A groove comment: it is started at the first container of the cell and stopped at process
    exit, because the mechanisms' between-task calls happen AFTER `run_task` returns and must
    reach the same `requests.jsonl` as the task's own conversation. One provider per run is
    also the design the native lane records (D2).
    """

    def __init__(self, script, image, evidence, container_base, network, port, name=""):
        self.script = os.path.abspath(script)
        self.image = image
        self.evidence = os.path.abspath(evidence)
        self.container_base = container_base.rstrip("/")
        self.network = network
        self.port = int(port)
        self.name = (name or f"te-vibe-provider-{os.getpid()}")[:63]
        self._started = False

    @classmethod
    def from_environment(cls, env=None):
        """Read every piece from the environment, or refuse naming the one that is absent."""
        env = os.environ if env is None else env

        def named(name, code, remedy):
            value = (env.get(name) or "").strip()
            if not value:
                raise VibeSwebenchRefusal(f"{code}: {name} is not set. {remedy}", code=code)
            return value

        script = named(PROVIDER_SCRIPT_ENV, "no-provider-script",
                       "This lane needs the decision module the fake provider answers with.")
        if not os.path.isfile(script):
            raise VibeSwebenchRefusal(f"no-provider-script: {script} is not a file",
                                      code="no-provider-script")
        image = named(PROVIDER_IMAGE_ENV, "no-provider-image",
                      "Name an image that is ALREADY local; this lane never pulls one.")
        evidence = named(PROVIDER_EVIDENCE_ENV, "no-provider-evidence",
                         "The provider writes `requests.jsonl` there; it is the evidence.")
        container_base = named(CONTAINER_BASE_ENV, "no-provider-base",
                               f"It must name the provider by its network alias, e.g. "
                               f"http://{PROVIDER_ALIAS}:{PROVIDER_PORT}/v1.")
        port = int((env.get(PROVIDER_PORT_ENV) or PROVIDER_PORT))
        network = (env.get(PROVIDER_NETWORK_ENV) or "").strip() or f"te-vibe-{os.getpid()}"
        host_base = f"http://127.0.0.1:{port}/v1"
        if vibe.api_base(env) != host_base:
            raise VibeSwebenchRefusal(
                f"api-base-mismatch: {vibe.api_base(env)!r} is what the host mechanisms would "
                f"call, and this provider answers on {host_base!r}. Set TE_VIBE_API_BASE to "
                f"the published port, or the fold's proposer would reach a real endpoint.",
                code="api-base-mismatch")
        return cls(script=script, image=image, evidence=evidence,
                   container_base=container_base, network=network, port=port,
                   name=(env.get(PROVIDER_NAME_ENV) or "").strip())

    @property
    def host_base(self):
        return f"http://127.0.0.1:{self.port}/v1"

    @property
    def requests_path(self):
        return os.path.join(self.evidence, PROVIDER_REQUESTS)

    @property
    def ready_path(self):
        return os.path.join(self.evidence, PROVIDER_READY)

    def start(self, timeout=180.0):
        os.makedirs(self.evidence, exist_ok=True)
        # `ready.json` is this container's own liveness and would be a lie inherited from the
        # last one. `requests.jsonl` is NOT removed: a window runs one provider per cycle and
        # per cell, and the requests they answered are the run's evidence together -- wiping
        # each predecessor's is how a delivery trail ends up empty after the last start.
        if os.path.exists(self.ready_path):
            os.remove(self.ready_path)
        # `network create` on an existing network is a no-op for our purposes: the exit code
        # is 1 and the message says "already exists". Nothing is deleted, so a second
        # invocation on the same roots does not cut a live container off.
        created = base._run(["docker", "network", "create", self.network])
        if created.returncode != 0 and "already exists" not in (
                (created.stderr or "") + (created.stdout or "")).lower():
            raise VibeSwebenchRefusal(
                f"no-provider: `docker network create {self.network}` failed: "
                f"{(created.stderr or created.stdout or '').strip()[-400:]}", code="no-provider")
        root = checkout_root()
        run = base._run([
            "docker", "run", "-d", "--name", self.name,
            "--network", self.network, "--network-alias", PROVIDER_ALIAS,
            # The host side of the SAME provider: the mechanisms' proposer is a host process
            # and cannot resolve the alias.
            "-p", f"127.0.0.1:{self.port}:{self.port}",
            "-v", f"{os.path.dirname(self.script)}:/script:ro",
            "-v", f"{root}:/te:ro",
            "-v", f"{self.evidence}:/evidence",
            "--entrypoint", "python3", self.image,
            f"/te/{PROVIDER_SERVER}",
            "--script", f"/script/{os.path.basename(self.script)}",
            "--requests", f"/evidence/{PROVIDER_REQUESTS}",
            "--ready", f"/evidence/{PROVIDER_READY}",
            "--kit", f"/te/{PROVIDER_KIT}",
            "--host", "0.0.0.0", "--port", str(self.port)])
        if run.returncode != 0:
            raise VibeSwebenchRefusal(
                f"no-provider: `docker run` failed for {self.image}: "
                f"{(run.stderr or run.stdout or '').strip()[-600:]}", code="no-provider")
        self._started = True
        wait_ready(self.ready_path, timeout=timeout, name=self.name)
        return self

    def stop(self):
        if not self._started:
            return
        try:
            base._run(["docker", "rm", "-f", self.name], timeout=300)
        except Exception:                                            # noqa: BLE001
            pass
        self._started = False


# -- the isolated home -----------------------------------------------------------------------
def paths(run_dir):
    """`(home, export)` for one task-run: created on the host, mounted into the container."""
    root = str(run_dir)
    return os.path.join(root, VIBE_HOME_DIR), os.path.join(root, VIBE_EXPORT_DIR)


def guard_script():
    """The dispatched hook script's host path: `vibe_hook.py`, beside `net_guard`."""
    return os.path.join(os.path.dirname(net_guard.__file__), GUARD_SCRIPT)


def guard_script_name():
    """The name that script has in the container, where it is copied BESIDE the Vibe home."""
    return os.path.basename(guard_script())


def hooks_written(home):
    """The hook events a home's `hooks.toml` registers. Line-read: no TOML parser needed."""
    try:
        with open(os.path.join(str(home), "hooks.toml"), encoding="utf-8") as stream:
            text = stream.read()
    except OSError:
        return []
    return [match.group(1)
            for match in re.finditer(r'^\s*type\s*=\s*"([^"]+)"', text, re.MULTILINE)]


def home_manifest(home):
    """What the home on disk actually contains, for the row and `run_config.json`.

    Measured, not remembered: the plugin list is a directory walk, the MCP lines are a scan of
    the config the CLI will read, and the hooks are the file's own entries. A reader can then
    answer "did this lane carry anything but the benchmark's own config?" from the artifact.
    """
    home = str(home)
    config = os.path.join(home, "config.toml")
    try:
        with open(config, encoding="utf-8") as stream:
            text = stream.read()
    except OSError:
        text = ""

    def listing(name):
        path = os.path.join(home, name)
        return sorted(os.listdir(path)) if os.path.isdir(path) else []

    return {
        "path": home,
        "plugin": PLUGIN,
        "plugins": plugin_installs(home),
        "tools": listing("tools"),
        "mcp_servers": [line.strip() for line in text.splitlines() if "mcp" in line.lower()],
        "hooks": hooks_written(home),
        "config_sha256": hashlib.sha256(text.encode()).hexdigest()[:16] if text else None,
        "source": ("built from `vibe.write_config` alone: one pinned provider and model, "
                   "telemetry and update checks off, every plugin disabled, nothing copied "
                   "from an operator home"),
    }


def install_home(home, model, base_url=None):
    """Create the benchmark's Vibe home. Returns its manifest; raises on a plugin install.

    `vibe.write_config` is the ONLY writer: it pins the provider, the model and the tariff,
    disables telemetry, update checks and every plugin. Nothing else is created -- no
    `plugins/`, no `tools/`, no MCP configuration -- so the manifest can state that by
    measuring the directory rather than by claiming it. `base_url` is the endpoint the
    CONTAINER reads (#159); unset, it is the one the host processes read.
    """
    require_no_plugin_install(home)
    vibe.write_config(home, model, base_url=base_url)
    return home_manifest(home)


def write_hooks(home, *, python, container_home=CONTAINER_HOME, guard=True,
                code_memory_command=None):
    """Write the benchmark's `hooks.toml` into the Vibe home; return the events it registers.

    The shape is `te_harness.webbench.VibeWebBenchRunner._write_hooks`'s, which is the one a
    Vibe lane has actually run: `[[hooks]]` entries with a `name`, the event `type` Vibe
    spells (`pre_tool` / `post_tool`) and a `command` string. Both entries run the ONE
    dispatched script (`guards/vibe_hook.py`), so the guard and the Code Memory relay cannot
    disagree about a payload.

    `command` names the CONTAINER's interpreter and the container path of the script, because
    that is what the CLI executes; the file itself is written on the host, into the directory
    mounted at `container_home`. A lane with neither entry has no `hooks.toml` at all.
    """
    script = os.path.join(container_home, guard_script_name())
    entries = []
    if guard:
        entries.append(("pre_tool", f"{shlex.quote(python)} {shlex.quote(script)}"))
    if code_memory_command:
        entries.append(("post_tool", code_memory_command))
    path = os.path.join(str(home), "hooks.toml")
    if not entries:
        try:
            os.unlink(path)
        except OSError:
            pass
        return []
    os.makedirs(str(home), exist_ok=True)
    with open(path, "w", encoding="utf-8") as stream:
        stream.write("".join(
            f'[[hooks]]\nname = "te-benchmark-{kind}"\ntype = "{kind}"\n'
            f"command = {json.dumps(command)}\n" for kind, command in entries))
    return [kind for kind, _command in entries]


def exec_command(name, argv, *, env=None, key_name=KEY_ENV, extra=()):
    """`docker exec` for one CLI invocation. The credential travels BY NAME, never in argv.

    `docker exec -e VAR` with no `=value` reads the value from the docker CLIENT's
    environment, so the key never reaches the process table on a shared host -- the same rule
    the Claude, Copilot and Codex lanes follow.

    `extra` is more DOCKER flags (the project env's `-e` pairs, see
    `_activate_project_env`). It joins the other flags, before the container name: appended
    after it, docker hands them to the CLI, which exits on the unknown option `-e` instead of
    running -- `cli-refused`, on a task that had already started.
    """
    command = ["docker", "exec", "-i", "-w", TESTBED, "-e", key_name]
    for key, value in (env or {}).items():
        command += ["-e", f"{key}={value}"]
    command += list(extra)
    return command + [name] + list(argv)


def disabled_tools(argv):
    """The `--disabled-tools` values an argv carries, in order.

    Read off the argv rather than recomputed, so `run_config.json` states the mask the CLI was
    actually handed -- including the four network tools `vibe.build_argv` adds on every arm.
    """
    return [argv[index + 1] for index, part in enumerate(argv)
            if part == "--disabled-tools" and index + 1 < len(argv)]


def release_requested(environ=None):
    """Whether the task's official image goes once its row exists (see `RELEASE_ENV`).

    Read per task rather than cached at construction: the value is a property of the RUN, and
    `run_config.json` states what it was for every task it shaped.
    """
    raw = ((environ if environ is not None else os.environ).get(RELEASE_ENV) or "")
    return raw.strip().lower() in ("1", "true", "yes")


# -- accounting ------------------------------------------------------------------------------
def missing_export_row(reason):
    """A task whose CLI left no export: UNKNOWN, never zero.

    Same shape and same reasoning as `te_harness.codex.row_usage`'s `no_turn_event`: a killed
    or crashed run whose tokens are recorded as 0 would be averaged in as a free success, and
    a second problem is that an unflagged zero cannot be told from a task that cost nothing.
    """
    return {"input_tokens": None, "cache_read_input_tokens": None,
            "cache_creation_input_tokens": None, "output_tokens": None,
            "tokens_total": None, "num_turns": 0, "n_api_calls": 0,
            "tokens_source": "no_export", "cost_usd_vendor": None,
            "usage_incomplete": True, "output_tokens_missing": True,
            "num_turns_recovered": False, "is_error": True, "vibe_outcome": None,
            "vibe_missing_export": str(reason)[:200], "api_cost_estimate": None}


def require_ran(data, where=""):
    """The export of a run that actually happened, or a refusal naming the outcome.

    A `config_error`, `usage_error` or `infrastructure_failure` is not a model that missed: it
    is a lane that cannot run, and it fails the same way on every task. Stopping here costs one
    container; continuing would spend a whole stream on it.
    """
    outcome = (data or {}).get("outcome")
    if outcome in UNRUNNABLE_OUTCOMES:
        detail = (data or {}).get("error") or (data or {}).get("stop_reason") or ""
        raise VibeSwebenchRefusal(
            f"cli-refused: the CLI states outcome {outcome!r} for this task"
            + (f" ({detail})" if detail else "")
            + f"; its export is in {where or 'the run directory'}. That configuration fails "
              f"identically on every task, so the sweep stops here rather than repeating it.",
            code="cli-refused")
    return data


def export_line(data):
    """One invocation's terminal, copied VERBATIM out of the CLI's own `export.json`.

    `te_bench.comparative` counts a finished conversation on this host from the `outcome`
    Vibe itself writes (`RunOutcome`); the harness never appends an outcome of its own, so a
    run it had to kill leaves no line and attests nothing.
    """
    return {key: data.get(key) for key in EXPORT_KEYS if key in (data or {})}


def record_export(run_dir, data):
    """Append this invocation's export line to `<run>/vibe-exports.jsonl`. Returns the line."""
    line = export_line(data)
    if not line:
        return None
    os.makedirs(str(run_dir), exist_ok=True)
    with open(os.path.join(str(run_dir), comparative.EXPORT_TRACE), "a",
              encoding="utf-8") as stream:
        stream.write(json.dumps(line, ensure_ascii=False) + "\n")
    return line


def assistant_text(native):
    """The assistant text of a native Vibe session, for a between-task optimizer call."""
    from tokeneconomizer.trace.vibe import messages

    return "\n".join(
        block.get("text", "") for entry in messages(native)
        if entry.get("message", {}).get("role") == "assistant"
        for block in entry["message"].get("content", []) if block.get("type") == "text")


# -- the runner ------------------------------------------------------------------------------
class VibeHistoricalSwebenchRunner(base.ClaudeSwebenchRunner):
    """AgentRunner: the real Vibe CLI in the instance's official image, no plugin (#166).

    Inherits the whole historical task cycle from `ClaudeSwebenchRunner` -- `run_task`,
    `_reap_exited`, `_activate_project_env`, `_graded_diff`, `_grade`, `_stop`,
    `_install_answer_key_hosts`, `_export_tree` -- and overrides the agent's own seams only.
    See the module docstring for the lane's identity, its isolation and what is unproven.
    """

    # Vibe reads project instructions from AGENTS.md, navigates through the shell, and takes
    # no MCP config on this lane. The profile exists so the inherited helpers have one place
    # to spell the agent's home -- the answer-key guard's script and log live there.
    scaffold_profile = base.scaffolds_pkg.AgentProfile(
        kind=AGENT, home=AGENT_HOME, instructions_file="AGENTS.md", nav_tools=(),
        mcp_args=lambda cfg: [], patch_excludes=())

    #: Stated, not inferred: no learner in the container, and the Code Memory relay refuses a
    #: task it cannot arm (the comparative protocol of #154/#155 reads both).
    plugin_learning = False
    refuses_broken_relay = True

    #: The CLI runs in the task container and records the path IT saw, `/testbed`, so this lane
    #: declares it: the Code Memory fold accepts it beside the host root the attempt really ran in
    #: (ADR-0008). Declared here, never read back from the CLI's metadata.
    container_root = TESTBED

    def attempt_transcript(self, run_dir_path):
        """The CLI's OWN session store, not the Claude-shaped `transcript.jsonl`.

        The fold reads a native Vibe session -- `meta.json`, `CURRENT`, the journal -- and ticket
        #73 forbids reconstructing one. The CLI mints the session id and writes it only at the
        end, so this lane cannot name the directory when it attests the attempt (that happens
        BEFORE the segment): it attests the store, and the fold takes the single session inside
        it. A store holding two is refused, never picked.

        `transcript.jsonl` is still written beside it, converted from that journal: it is what
        the trace readers of every other lane consume.
        """
        home, _export = self._paths(run_dir_path)
        return os.path.join(home, "logs", "session", "unified")

    def __init__(self, agent=AGENT, model=None, grading_path=None, scaffold=None):
        self.agent = require_vibe_agent(agent)
        require_no_scaffold(scaffold)
        require_no_plugin_install()
        # Same rule as the other three agents: the between-task optimizer runs on the AGENT'S
        # OWN model, so mechanism overhead is priced on the same basis as the task rows.
        if os.environ.get("TE_OPTIMIZER_MODEL"):
            raise VibeSwebenchRefusal(
                "optimizer-model: TE_OPTIMIZER_MODEL is no longer honoured: the between-task "
                "optimizer runs on the agent's own model so mechanism overhead is priced on "
                "the same basis as the task rows. Unset it.", code="optimizer-model")
        self.model = require_pinned_model(model or os.environ.get("MODEL"))
        self.optimizer_model = self.model
        # Thinking level is part of the cost basis, not a detail: it moves both the token
        # spend and the resolve rate, so it is set explicitly.
        self.effort = require_effort(os.environ.get("TE_EFFORT_LEVEL", "high"))
        self.vibe, self.cli_version = attested_cli()
        self.vibe_root = require_container_install(install_root(self.vibe))
        # The mechanisms' side calls run HERE, on a binary this host can execute: the
        # mounted tree raises `exec format error` on a non-Linux host, and a side call
        # that dies is a mechanism that silently never ran (issue #170).
        self.optimizer_bin, self.optimizer_cli_version = host_cli()
        # Resolved BEFORE the home is isolated (the CLI's own resolver answers it), and kept
        # only in memory: `resolve_api_key` never writes a credential to disk.
        self.api_key = vibe.resolve_api_key(self.vibe)
        self.agent_bin = self.vibe
        self.protected_tools = vibe.PROTECTED_TOOLS
        # The endpoint this lane actually WROTE into the isolated config: the pinned Mistral
        # endpoint, unless the local pilot pointed it at loopback (`vibe.api_base`). Recorded
        # as written, so a row cannot claim a route it did not take.
        # What the CLI in the task container actually reads. With a scripted provider (#159)
        # that is the container alias, NOT the host's `TE_VIBE_API_BASE`: the same provider
        # answers on two names, and recording the host one would state an endpoint the
        # container never resolved. The row's `run_config.json` must say what was read.
        self.routing_base = (ScriptedProvider.from_environment().container_base
                             if scripted_provider_requested() else vibe.api_base())
        self.optimizer_transport = "vibe-cli"
        self.scaffold = self.scaffold_name = None
        self.optimizer_max_tokens = int(os.environ.get("TE_OPTIMIZER_MAX_TOKENS", "16384"))
        self.task_timeout = int(os.environ.get("TE_TASK_TIMEOUT", "1800"))
        self.eval_timeout = int(os.environ.get("TE_EVAL_TIMEOUT", "1800"))
        self.keep = os.environ.get("TE_KEEP_CONTAINERS") == "1"
        self.grader = base._Grader(grading_path)
        # The sibling runners' early pricing check, for the same reason: an id with no weight
        # entry raises from `pricing.effective_tokens` at the END of `run_task`, after the
        # rollout has been paid for and graded.
        try:
            pricing.weights_for({"model": self.model, "agent": self.agent})
        except ValueError as e:
            raise VibeSwebenchRefusal(f"unknown-model: {e}", code="unknown-model")
        # Per-task state `run_task` does not thread: the run directory (the container start
        # needs it for the mounts), the relay's address and command, and what the home and
        # the container's CLI turned out to be.
        self._run_dir = ""
        self._provider = None
        self._code_memory_target = ""
        self._code_memory_command = ""
        self._home = {}
        self._last_export = {}
        self._container_cli = {}
        base._log(f"vibe: model={self.model} effort={self.effort} plugin={PLUGIN} "
                  f"cli={self.cli_version} root={self.vibe_root}")

    def begin_stream(self, tasks, **kwargs):
        """Check the actual grading table for the whole selection before any Vibe call."""
        root = Path(__file__).resolve().parents[2] / "docs/benchmark/te-workload-136"
        official = json.loads((root / "manifest.json").read_text())
        derived = json.loads((root / "manifest-derived-v1.json").read_text())
        rows = self.grader.rows
        local = canonical_sha256(rows) == derived["grading_rows_sha256"]
        manifest = derived if local else official
        expected = {t["instance_id"]: t["grader_fields_sha256"]
                    for seq in manifest["sequences"] for t in seq["tasks"]}
        fields = ("repo", "base_commit", "environment_setup_commit", "version",
                  "test_patch", "FAIL_TO_PASS", "PASS_TO_PASS")
        errors = []
        self.grading_profile = None
        self.grading_controls = {}
        controls = os.environ.get("TE_VIBE_GRADING_CONTROLS")
        if controls and local and not Path(controls).is_dir():
            raise VibeSwebenchRefusal("Missing TE_VIBE_GRADING_CONTROLS directory",
                                      code="grading-preflight")
        for task in tasks:
            key = task["instance_id"]
            if key not in expected:
                continue  # Other SWE-bench selections have no TE manifest.
            row = rows.get(key) or {}
            if canonical_sha256({f: row.get(f) for f in fields}) != expected[key]:
                errors.append(f"{key}: grading table differs from the selected manifest")
                continue
            audit = audit_row(row)
            # Only the bound local profile can use diagnostic evidence. Recheck
            # supplied controls even when a static audit found no anomaly.
            if controls and local and (Path(controls) / key).exists():
                try:
                    image = subprocess.check_output(
                        ["docker", "image", "inspect", "--format", "{{.Id}}", base.image_for(key)],
                        text=True, timeout=30).strip()
                    self.grading_controls[key] = replay_control(
                        Path(controls) / key, self.grader, key, derived, image)
                except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
                    errors.append(f"{key}: {exc}")
                continue
            if audit.verdict != COHERENT:
                missing = [item["test"] for item in audit.evidence["unscored"]]
                errors.append(f"{key}: {audit.verdict} {', '.join(missing)}".rstrip())
        if errors:
            raise VibeSwebenchRefusal("Grading preflight failed: " + "; ".join(errors),
                                      code="grading-preflight")
        # A readable table does not prove that the runner can load the grader's
        # native dependencies. Check before spending the first conversation.
        if tasks:
            try:
                self.grader.eval_script(tasks[0]["instance_id"])
            except Exception as exc:
                raise VibeSwebenchRefusal(
                    f"Grading preflight failed for {tasks[0]['instance_id']} "
                    f"(check TE_SWEBENCH_REPO against Python {sys.version.split()[0]}): {exc}",
                    code="grading-preflight") from exc
        self.grading_profile = derived["grading_profile"]["profile_id"] if local else None

    # ---- 1. the paid optimizer call the mechanisms make between tasks -------------------
    def optimizer_call(self, prompt, model="agent"):
        """One between-task proposer / judge / nudge-writer call, on this lane's own model.

        Through the HOST CLI in a throwaway home, tool-denied and workspace-isolated, for the
        same two reasons the Copilot and Pi lanes do it that way: it must not read whatever
        repository the driver sits in, and a proposer that could read the testbed would leak
        task content into the between-task manual. Priced on the same table as the task rows,
        so mechanism overhead lands in the ledger on their own scale.
        """
        import tempfile

        if not self.optimizer_bin:
            raise RuntimeError(
                f"no host-executable CLI for the between-task calls: this lane runs "
                f"{self.vibe} inside the task container, and the mechanisms call their "
                f"proposer on the host, where that tree cannot execute. Set "
                f"{HOST_BIN_ENV} to a CLI this host can run.")
        with tempfile.TemporaryDirectory(prefix="te-vibe-optimizer-") as root:
            home = os.path.join(root, "vibe-home")
            vibe.write_config(home, self.model)
            usage, _data = vibe.invoke(
                prompt, binary=self.optimizer_bin, home=home, model=self.model, workspace=root,
                output_dir=os.path.join(root, "export"), timeout=self.task_timeout,
                max_turns=1, thinking=self.effort, no_tools=True,
                max_price=reserve_price("optimizer"),
                env=dict(vibe.run_env(home), **{KEY_ENV: self.api_key}))
            text = assistant_text(os.path.join(root, "export", "session"))
            base._log_optimizer_call(self.model, prompt, text, usage)
            return text, pricing.effective_tokens(
                dict(usage, model=self.model, agent=self.agent))

    # ---- 2. container plumbing ----------------------------------------------------------
    def _paths(self, run_dir=None):
        return paths(run_dir or self._run_dir)

    def _start(self, name, instance_id):
        """`docker run` the instance's OFFICIAL image with the CLI and one isolated home.

        Three mounts and nothing else: the CLI's install tree read-only at its own path (its
        launcher is a script whose shebang names an absolute interpreter), and the task's own
        `vibe-home` / `vibe-export` from the run directory. Mounting them rather than copying
        them in makes every artifact the CLI writes -- the export, the native session journal,
        the guard's refusals -- readable on the host before the container is removed.
        """
        home, export = self._paths()
        provider = self._scripted_provider()
        self._home = install_home(home, self.model,
                                  base_url=provider.container_base if provider else None)
        os.makedirs(export, exist_ok=True)
        base._run(["docker", "rm", "-f", name])
        self._reap_exited(name)
        cmd = ["docker", "run", "-d", "--name", name, "--entrypoint", "bash",
               "-v", f"{home}:{CONTAINER_HOME}",
               "-v", f"{export}:{CONTAINER_EXPORT}",
               "-v", f"{self.vibe_root}:{self.vibe_root}:ro"]
        if provider is not None:
            # The provider's alias resolves on this network and nowhere else. It is a docker
            # flag, so it stays on docker's side of the container name.
            cmd += ["--network", provider.network]
        cmd += ["-e", f"HOME={AGENT_HOME}", "-w", TESTBED] + base._cpu_limit_args()
        base._LIVE_CONTAINERS.add(name)
        p = base._run(cmd + [base.image_for(instance_id), "-lc", "sleep infinity"],
                      timeout=int(os.environ.get("TE_DOCKER_START_TIMEOUT", "900")))
        if p.returncode != 0:
            raise RuntimeError(f"docker run failed for {instance_id}: {p.stderr[-500:]}")
        base._run(["docker", "exec", name, "mkdir", "-p", AGENT_HOME])
        self._activate_project_env(name)
        # Measured, not assumed: what the CLI in THIS image says it is.
        self._container_cli = self._probe_container_cli(name)
        return name

    def _scripted_provider(self):
        """The run's one scripted provider, started at the first container (#159).

        `None` when this invocation asked for none, which is the paid lane. The container is
        kept for the whole process because the mechanisms' between-task calls happen AFTER
        `run_task` returns and must land in the same `requests.jsonl` as the task's own
        conversation -- one provider per run, as the native lane records it (D2).
        """
        if not scripted_provider_requested():
            return None
        if self._provider is None:
            self._provider = ScriptedProvider.from_environment().start()
            import atexit
            atexit.register(self._provider.stop)
            base._log(f"vibe: scripted provider {self._provider.name} on "
                      f"{self._provider.network}, container base {self._provider.container_base}, "
                      f"host base {self._provider.host_base}")
        return self._provider

    def _probe_container_cli(self, name):
        """`<mounted vibe> --version` inside the task container, best effort and recorded.

        A failure here is the loud signal that the mounted install cannot execute in the
        image -- `require_container_install` refuses the platform mismatch it can see, and
        this catches the rest (a missing shared library, a wrong tree). It does not raise: the
        task's own row is what should say a run could not happen, and `_segment` refuses at
        the first CLI that cannot start.
        """
        script = (f"{shlex.quote(self.vibe)} --version 2>&1 | tail -c 2000; "
                  f"echo te-rc=${{PIPESTATUS[0]}}")
        try:
            done = self._exec(name, script, timeout=120)
            lines = [line for line in (done.stdout or "").strip().splitlines() if line]
            status = lines[-1] if lines and lines[-1].startswith("te-rc=") else ""
            text = "\n".join(line for line in lines if not line.startswith("te-rc="))
            ok = status == "te-rc=0"
            if not ok:
                base._log(f"vibe: the mounted CLI did not answer --version in {name} "
                          f"({text[-300:]}) -- every task will refuse until it can")
            return {"version": text.splitlines()[0] if text else "", "ok": ok}
        except Exception as e:                                          # noqa: BLE001
            return {"version": "", "ok": False, "error": f"{type(e).__name__}: {e}"}

    # ---- 2b. the benchmark's own hook (every arm) ---------------------------------------
    def _install_guard_scripts(self, home):
        """Copy the guard's loose scripts beside the CLI's home. Returns the container path.

        They are copied into the HOME directory, not imported: the CLI executes them with the
        image's interpreter and nothing puts this repository on that `sys.path`. `vibe_hook`
        imports its two siblings by name, which works because Python puts the script's own
        directory on `sys.path`.
        """
        scripts = [net_guard.__file__, code_memory_hook.__file__, guard_script()]
        for path in scripts:
            shutil.copyfile(path, os.path.join(str(home), os.path.basename(path)))
        return os.path.join(CONTAINER_HOME, guard_script_name())

    def _install_net_guard(self, name):
        """Register the answer-key guard in the Vibe home's `hooks.toml`. True when armed.

        Same control, same reason, as every other historical lane: the answers to this
        benchmark are on GitHub, in the shell as much as in a web tool. Vibe reads hooks from
        `$VIBE_HOME/hooks.toml` (not a JSON settings file), so the FILE is what differs; the
        probe below is what proves the registered command refuses.

        Never raises: a task whose guard failed to install still produces a row, and the row
        says which it is (`net_guard_installed`), so an unguarded row can be filtered rather
        than silently pooled with guarded ones.
        """
        if not base.network_tool_block():   # TE_ALLOW_NETWORK_TOOLS lifts both halves, or neither
            return False
        try:
            home, _export = self._paths()
            python = self._container_python(name)
            self._install_guard_scripts(home)
            write_hooks(home, python=python, guard=True,
                        code_memory_command=self._code_memory_command)
            self._verify_net_guard(name, python)
            return True
        except Exception as e:                                          # noqa: BLE001
            base._log(f"net guard install FAILED ({type(e).__name__}: {e}) "
                      f"-- row runs UNGUARDED")
            return False

    # The probe reaches no network even if the guard is missing: `decide` matches the
    # substring `github` alone, so `echo` exercises the whole path without a request.
    NET_GUARD_PROBE = "echo https://github.com/probe"

    def _verify_net_guard(self, name, python):
        """Run the REGISTERED Vibe hook against a payload the CLI would send; require a deny.

        Vibe's contract is a JSON answer on stdout (`{"decision": "deny"}`), not Claude's
        exit-2 convention -- so the assertion is on the answer, and it is the one
        `guards/vibe_hook.py` writes. The guard's log is deliberately NOT in this exec's
        environment: the probe must not count as a refusal the agent made.
        """
        script = os.path.join(CONTAINER_HOME, guard_script_name())
        payload = json.dumps({"hook_event_name": "pre_tool", "tool_name": "file_system.bash",
                              "tool_input": {"command": self.NET_GUARD_PROBE}})
        done = self._exec(
            name, f"printf '%s' {shlex.quote(payload)} | "
                  f"{shlex.quote(python)} {shlex.quote(script)}", timeout=60)
        answer = (done.stdout or "").strip().splitlines()[-1:] or [""]
        try:
            decision = json.loads(answer[0]).get("decision")
        except ValueError:
            decision = None
        if decision != "deny":
            raise RuntimeError(
                "guard registered but did NOT refuse its probe (expected "
                f'"decision": "deny", got {answer[0][:120]!r}) -- it would block nothing')

    # ---- 2c. the Code Memory relay (Code Memory arms only) ----------------------------------
    def _container_hook(self, name, argv, payload, timeout=60):
        """Run the registered hook command in the container, with Vibe's endpoint env.

        `vibe_hook` reads the relay's address from `TE_VIBE_CODE_MEMORY_SOCKET` (Vibe's hook
        payload carries no place for it), and the CLI passes its own environment down to the
        hook it spawns -- so the command that is probed is run exactly as the CLI runs it.
        """
        command = ["docker", "exec", "-i"]
        if self._code_memory_target:
            command += ["-e", f"{CODE_MEMORY_ENV}={self._code_memory_target}"]
        done = subprocess.run(command + [name] + list(argv), input=payload,
                              capture_output=True, text=True, timeout=timeout)
        return done.returncode, done.stdout

    def _open_code_memory_channel(self, name, after_tool, run_dir_path=None, instance_id=""):
        """Arm this task's Code Memory relay in the Vibe home. `(channel, installed)`.

        Five steps, and skipping any one fails SILENTLY, exactly as on the inherited lane:
        copy the hook scripts in, resolve an ABSOLUTE interpreter, copy the TREE out and
        attest it as this attempt's root, register the entry in the file this CLI reads, and
        prove the registered command reaches the driver.

        What differs from the Claude path is only the FILE and the SHAPE: Vibe reads
        `hooks.toml` (`[[hooks]]` with a `type`), not `settings.json`, and its hook takes the
        relay's address from the environment. A lane that wrote Claude's file would report a
        healthy probe while the CLI never fired the hook -- which is the failure this override
        exists to prevent.

        A lane the comparative protocol bound refuses the task instead of returning
        `(None, False)`: the historical rule costs the task and flags the row, but a
        comparative arm with no channel is a baseline row wearing the arm's name (#154/#155).
        """
        if after_tool is None:
            return None, False
        channel = None
        try:
            home, _export = self._paths()
            python = self._container_python(name)
            self._install_guard_scripts(home)
            # No delivery channel for this agent at all, or a step below failed: both land in
            # the one handler, because under the protocol they are the same fact.
            root = self._export_tree(name, run_dir_path) if run_dir_path else None
            script = os.path.join(CONTAINER_HOME, guard_script_name())
            channel = CodeMemoryChannel(
                after_tool, self.agent, tcp=True, script=script,
                mounts={self.CODE_MEMORY_ROOT: root} if root else None).start()
            target = channel.container_target(DOCKER_HOST_ALIAS)
            self._code_memory_target = target
            # The command that is registered is the command that is probed, byte for byte:
            # both come from the channel's own builder.
            self._code_memory_command = channel.hook_command(python, target)
            write_hooks(home, python=python, guard=bool(base.network_tool_block()),
                        code_memory_command=self._code_memory_command)
            if not channel.probe(python, target, run=lambda argv, payload:
                                 self._container_hook(name, argv, payload)):
                raise RuntimeError("the registered Vibe hook answered something other than "
                                   "the probe")
            # AFTER the proof, so a lane that cannot deliver never attests an attempt. The
            # recording attested is the CLI's OWN session store, not the converted trace, and
            # the container path is declared beside the host root (ADR-0008).
            attest = getattr(after_tool, "attest_attempt", None)
            if callable(attest) and root:
                attest(attempt_id=f"{instance_id or name}#attempt1", index=1, root=root,
                       transcript=self.attempt_transcript(run_dir_path),
                       container_root=self.container_root)
            return channel, True
        except Exception as e:                                          # noqa: BLE001
            base._log(f"Code Memory hook install FAILED ({type(e).__name__}: {e}) "
                      f"-- this task delivers nothing")
        if channel is not None:
            channel.stop()
        if getattr(self, "comparative_protocol", None):
            raise CodeMemoryChannelNotArmed.for_task(self.agent)
        return None, False

    # ---- 3. one CLI invocation ----------------------------------------------------------
    def _segment_command(self, name, prompt, exclude_tools, max_turns):
        """The `docker exec` argv for one `vibe -p`, and the argv it wraps.

        Pure: it reads this runner's state and touches nothing, so what the CLI is handed --
        the model, the thinking level, the output directory, the tool mask, the credential by
        name -- is testable without Docker. `vibe.build_argv` owns the flag spelling.
        """
        argv = vibe.build_argv(prompt, binary=self.vibe, model=self.model,
                               output_dir=CONTAINER_EXPORT, timeout=self.task_timeout,
                               max_turns=max_turns, thinking=self.effort,
                               exclude_tools=tuple(exclude_tools or ()))
        price = reserve_price("task")
        if price:
            argv += ["--max-price", price]
        env = {"HOME": AGENT_HOME, "VIBE_HOME": CONTAINER_HOME, "TE_DISABLE": "1",
               net_guard.LOG_ENV: self.NET_GUARD_LOG}
        if self._code_memory_target:
            env[CODE_MEMORY_ENV] = self._code_memory_target
        command = exec_command(name, argv, env=env,
                               extra=self._env_activation_args(name))
        return command, argv

    def _segment(self, name, prompt, transcript_fh, exclude_tools, max_turns, guard,
                 mcp_config=None):
        """Run `vibe -p` once inside the task container. Returns a usage row, not a result event.

        The CLI streams its native events to stdout, which are kept as `stdout.jsonl` beside
        the export; `transcript.jsonl` is the Claude-shaped trace converted from the CLI's own
        session journal (the same conversion `tokeneconomizer.trace.vibe.to_claude` performs
        for the host Vibe lane), so the mechanisms and the answer-key reader see the shape
        they read on every other lane.

        Three ways this ends, and they are not interchangeable:

          * an export, which `vibe.export_usage` prices;
          * `TE_TASK_TIMEOUT`, which kills the CLI inside the container and records UNKNOWN
            (`missing_export_row`) rather than a free task;
          * a non-zero exit with no export at all, which is a configuration that cannot run
            here and is refused (`cli-refused`) instead of repeating on every task.

        Stream directly to disk so the host deadline also bounds a silent CLI.
        Allow 15 seconds after Vibe's own time limit to finish its export.
        """
        if guard is not None:
            raise VibeSwebenchRefusal(
                "no-spiral: Vibe has no streaming spiral adapter on this lane, so a guard "
                "would re-invoke the agent as a second conversation; run the comparative arms "
                "with the spiral disabled (te_bench.comparative.require_single_attempt makes "
                "the same refusal).", code="no-spiral")
        _home, export = self._paths()
        os.makedirs(export, exist_ok=True)
        command, _argv = self._segment_command(name, prompt, exclude_tools, max_turns)
        stdout_path = os.path.join(export, "stdout.jsonl")
        stderr_path = os.path.join(export, "stderr.log")
        cenv = dict(os.environ)
        cenv[KEY_ENV] = self.api_key
        stopped, reason = False, ""
        with open(stdout_path, "w", encoding="utf-8") as out, \
                open(stderr_path, "w", encoding="utf-8") as err:
            proc = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=out,
                                    stderr=err, env=cenv)
            try:
                proc.wait(timeout=self.task_timeout + 15)
            except subprocess.TimeoutExpired:
                base._log("segment exceeded TE_TASK_TIMEOUT and export grace period")
                stopped, reason = True, "task_timeout"
                # Kill INSIDE the container: terminating the `docker exec` client leaves the
                # CLI running and still billing. The pattern is the mounted path, which is
                # what the container's process table carries.
                base._run(["docker", "exec", name, "pkill", "-TERM", "-f", self.vibe])
                time.sleep(2)
                base._run(["docker", "exec", name, "pkill", "-KILL", "-f", self.vibe])
                proc.kill()
            try:
                proc.wait(timeout=60)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=60)
        with open(stderr_path, encoding="utf-8", errors="replace") as err_file:
            stderr = err_file.read()
        self._convert_trace(export, transcript_fh)
        data = self._read_export(export)
        if data is None:
            why = reason or f"vibe exited {proc.returncode} without an export"
            base._log(f"vibe: {why}"
                      + (f"; stderr: {stderr.strip()[-300:]}" if stderr.strip() else ""))
            if not stopped and proc.returncode != 0:
                raise VibeSwebenchRefusal(
                    f"cli-refused: `{self.vibe}` exited {proc.returncode} inside {name} and "
                    f"left no export, so this lane cannot run in this image: "
                    f"{(stderr.strip() or '(no stderr)')[-800:]}", code="cli-refused")
            return missing_export_row(why)
        require_ran(data, export)
        row = vibe.export_usage(data, self.model)
        record_export(self._run_dir, data)
        self._last_export = data
        if stderr.strip():
            base._log(f"vibe: stderr tail: {stderr.strip()[-300:]}")
        return row

    @staticmethod
    def _read_export(export):
        """The CLI's own `export.json`, or None when the run left none."""
        path = os.path.join(export, "export.json")
        try:
            with open(path, encoding="utf-8") as stream:
                return json.load(stream)
        except (OSError, ValueError) as e:
            if os.path.exists(path):
                base._log(f"vibe: unreadable export {path} ({type(e).__name__}: {e})")
            return None

    def _convert_trace(self, export, transcript_fh):
        """Convert the CLI's native session into `transcript.jsonl`. Never fails a task."""
        native = os.path.join(export, "session")
        if not os.path.isdir(native):
            base._log(f"vibe: no native session under {export}; the transcript stays empty")
            return None
        target = os.path.join(self._run_dir, "vibe-trace.jsonl")
        try:
            converted = to_claude(native, target)
            if not converted:
                return None
            with open(converted, encoding="utf-8") as stream:
                transcript_fh.write(stream.read())
            transcript_fh.flush()
            return converted
        except Exception as e:                                          # noqa: BLE001
            base._log(f"vibe: could not convert the native session "
                      f"({type(e).__name__}: {e}) -- transcript stays empty")
            return None

    # ---- 3a. spiral hooks --------------------------------------------------------------
    def _build_guard(self, run_kwargs):
        """Refuse a spiral arm: Vibe's guard would need a streaming adapter this lane lacks.

        A nudge re-invokes the CLI on top of the agent's own edits, i.e. a SECOND conversation
        inside one task -- which the comparative protocol forbids outright
        (`te_bench.comparative.require_single_attempt`) and which a lane with no way to read
        Vibe's stream live cannot drive. Refused, never silently dropped: a `spiral-only` arm
        that ran as a baseline would be filed under the mechanism's name.
        """
        if (run_kwargs or {}).get("spiral_guard"):
            raise VibeSwebenchRefusal(
                "no-spiral: Vibe spiral arms need a streaming guard adapter, which this lane "
                "does not have; use baseline, inject-only, code-memory-only or "
                "code-memory-microskills.", code="no-spiral")
        return None

    # ---- 3b. accounting hooks -----------------------------------------------------------
    def _merge_segments(self, a, b):
        """Sum two segments' usage. Unreachable while `_build_guard` refuses every guard.

        Kept beside `_row_from_segment` so a future streaming guard cannot merge Vibe rows
        through Claude's `_merge_usage`, whose field names are a different agent's.
        """
        left, right = dict(a or {}), dict(b or {})
        out = dict(right)
        for key in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens",
                    "output_tokens", "tokens_total", "num_turns", "n_api_calls"):
            known = left.get(key) is not None and right.get(key) is not None
            out[key] = ((left.get(key) or 0) + (right.get(key) or 0)) if known else None
        out["api_cost_estimate"] = (api_pricing.estimate(out, self.model)
                                    if out.get("input_tokens") is not None else None)
        out["tokens_source"] = "vibe_export" if out.get("input_tokens") is not None else "no_export"
        return out

    def _row_from_segment(self, result):
        """The row `vibe.export_usage` built IS the accounting: keep every field it states."""
        row = dict(result or {})
        row.setdefault("cost_usd_vendor", None)          # API estimate, never a charge
        row.setdefault("tokens_source", "vibe_export")
        row.setdefault("is_error", False)
        row.setdefault("usage_incomplete", False)
        row.setdefault("output_tokens_missing", row.get("output_tokens") is None)
        row.setdefault("num_turns_recovered", False)
        return row

    # ---- 4. what this run was -----------------------------------------------------------
    def _write_run_config(self, run_dir_path, task, arm, injected, exclude_tools, max_turns,
                          run_kwargs, guard):
        """The inherited config, with the Vibe half stated where a reader looks for it.

        Two things are corrected rather than added: the tool mask is Vibe's (the inherited
        writer applies Claude's web-tool names, which this CLI never sees), and the pricing
        basis is recorded beside the row, because this lane's dollars are an API reference
        estimate and a reader has to be able to tell that from a vendor invoice.
        """
        base.ClaudeSwebenchRunner._write_run_config(
            self, run_dir_path, task, arm, injected, exclude_tools, max_turns, run_kwargs, guard)
        home, export = self._paths(run_dir_path)
        argv = vibe.build_argv("", binary=self.vibe, model=self.model,
                               output_dir=CONTAINER_EXPORT, timeout=self.task_timeout,
                               max_turns=max_turns, thinking=self.effort,
                               exclude_tools=tuple(exclude_tools or ()))
        path = os.path.join(run_dir_path, "run_config.json")
        with open(path, encoding="utf-8") as stream:
            cfg = json.load(stream)
        cfg["tools"]["excluded_applied"] = disabled_tools(argv)
        cfg["vibe"] = {
            "lane": LANE,
            "plugin": PLUGIN,
            "configuration": PROTOCOL_CONFIGURATION,
            "home": {"host": home, "container": CONTAINER_HOME,
                     "mount": f"{home}:{CONTAINER_HOME}"},
            "export": {"host": export, "container": CONTAINER_EXPORT,
                       "mount": f"{export}:{CONTAINER_EXPORT}"},
            "cli": {"binary": self.vibe, "root": self.vibe_root,
                    "mount": f"{self.vibe_root}:{self.vibe_root}:ro",
                    "version": self.cli_version},
            "argv": argv,
            "pricing": {"provider": "mistral", "model": self.model,
                        "rates_per_million": api_pricing.MISTRAL_RATES[self.model],
                        "source": api_pricing.SOURCE, "verified_on": api_pricing.VERIFIED_ON,
                        "basis": "mistral_standard_api_reference"},
        }
        provider = (self._provider if self._provider is not None
                    else (ScriptedProvider.from_environment()
                          if scripted_provider_requested() else None))
        if provider is not None:
            # What the CLI actually READ, not what a tariff says it should have read: the task
            # container reached a container on the run's own network, and the mechanisms
            # reached the same provider on the published loopback port. Both are stated, so a
            # row cannot claim to have routed to Mistral while it talked to a scripted module.
            cfg["vibe"]["scripted_provider"] = {
                "container": provider.name, "network": provider.network,
                "image": provider.image, "script": provider.script,
                "container_base": provider.container_base,
                "host_base": provider.host_base,
                "requests": provider.requests_path,
                "model_calls": "scripted -- no model was called and no vendor cost exists",
            }
            cfg.setdefault("routing", {})["base_url"] = provider.container_base
            cfg["routing"]["host_base_url"] = provider.host_base
        cfg["image_release"] = {
            "release_after_task": release_requested(),
            "env": RELEASE_ENV,
            "note": ("this instance's official image is removed once the task's row exists; "
                     "the task is graded INSIDE that image, so releasing it changes what the "
                     "host stores, not what the row measures"),
        }
        with open(path, "w", encoding="utf-8") as stream:
            json.dump(cfg, stream, indent=2, default=str)

    def _release_image(self, task):
        """Remove the task's official image once its row exists. NEVER raises.

        Same reasoning as the inherited `_stop`: this runs in `run_task`'s `finally`, after the
        row is built, so anything it raises would take the STREAM down for a disk reason. A
        leaked image costs disk, not results. A kept container (`TE_KEEP_CONTAINERS=1`) owns
        its image, so nothing is removed then.
        """
        ident = (task or {}).get("instance_id") or ""
        if not ident or not release_requested() or getattr(self, "keep", False):
            return
        image = base.image_for(ident)
        try:
            base._run(["docker", "rmi", image],
                      timeout=int(os.environ.get("TE_DOCKER_STOP_TIMEOUT", "600")))
            base._log(f"released the image of {ident} ({image})")
        except Exception as e:
            base._log(f"could not remove image {image} ({type(e).__name__}: {e}) -- leaving "
                      "it; the task's row is unaffected")

    def run_task(self, task, *, arm, injected, exclude_tools, run_dir_path,
                 code_memory_after_tool=None, **run_kwargs):
        """One official SWE-Bench task, run by the real Vibe CLI, graded by the official grader.

        The inherited lifecycle does the work; this override only hands it the per-task state
        the container start needs (the run directory, and with it the two mounts) and states on
        the row what the lane is -- `lane`, and a `vibe` block carrying the home's measured
        manifest, the CLI, and the hooks that were registered.
        """
        self._run_dir = run_dir_path
        self._code_memory_target = ""
        self._code_memory_command = ""
        self._home = {}
        self._last_export = {}
        self._container_cli = {}
        try:
            row, out_dir = super().run_task(
                task, arm=arm, injected=injected, exclude_tools=exclude_tools,
                run_dir_path=run_dir_path, code_memory_after_tool=code_memory_after_tool,
                **run_kwargs)
        finally:
            self._release_image(task)
        home, export = self._paths(run_dir_path)
        # Re-read AFTER the task: the hooks file now carries whatever the arm armed, and the
        # home may have grown a session log. Measured, not remembered.
        manifest = home_manifest(home) if os.path.isdir(home) else {}
        row["lane"] = LANE
        if getattr(self, "grading_profile", None):
            row["derived_grading_profile"] = self.grading_profile
            evidence = self.grading_controls.get(task["instance_id"])
            if evidence:
                row["diagnostic_grading_control"] = evidence
            if isinstance(row.get("eval_report"), dict):
                row["eval_report"]["derived_grading_profile"] = self.grading_profile
        row["vibe"] = {"lane": LANE, "plugin": PLUGIN,
                       "configuration": PROTOCOL_CONFIGURATION,
                       "home": manifest,
                       "export_dir": export,
                       "cli": {"version": self.cli_version, "root": self.vibe_root,
                               "container": self._container_cli},
                       "hooks": manifest.get("hooks", []),
                       "code_memory_target": self._code_memory_target or None}
        if self._last_export:
            row["vibe"]["export_keys"] = sorted(self._last_export)
        return row, out_dir


def make_runner(agent=None, model=None, scaffold=None, **kwargs):
    """Factory the driver's ``--runner te_harness.vibe_swebench:make_runner`` calls.

    `agent` must be the `vibe` label: this factory builds ONE lane, and a caller that asked for
    another agent gets a refusal rather than a Vibe run filed under that agent's name. A
    `scaffold` (or `TE_SCAFFOLD`) is refused for the same class of reason -- this lane installs
    none -- before a credential, a container or a task exists.
    """
    agent = (agent or os.environ.get("TE_AGENT") or AGENT).lower()
    base._install_signal_cleanup()
    return VibeHistoricalSwebenchRunner(agent=agent, model=model, scaffold=scaffold, **kwargs)
